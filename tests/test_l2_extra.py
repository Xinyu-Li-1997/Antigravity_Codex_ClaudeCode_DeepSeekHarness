# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L2 跨端协作补充回归测试：覆盖分片精确有理预算、行号引用的字符实体解析与边界核验、工作树检查与回滚之间的状态变化及忽略保护、流遥测与目录探测。"""
from __future__ import annotations
import contextlib, io, json, ntpath, os, shlex, subprocess, sys, tempfile, time, types, unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l2_interop import catalog, catalog_probe, peer_agent, peer_overlays, peer_stream, peer_worktree, r6_verify, select_card, slice_budget
from runtime.l3_meta import probe


def _write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def _mk_cli(directory: Path, name: str, body: str) -> str:
    script = _write(directory / f"{name}.py", body)
    win = os.name == "nt"
    wrap = directory / (f"{name}.cmd" if win else name)
    cmd = f'"{sys.executable}" -B -X utf8 "{script}"' if win else shlex.join([sys.executable, "-B", "-X", "utf8", str(script)])
    wrap.write_text(f"@{cmd} %*\r\n" if win else f'#!/bin/sh\nexec {cmd} "$@"\n', encoding="utf-8")
    if not win:
        wrap.chmod(0o755)
    return str(wrap)


class TestL2ExtraRegressions(unittest.TestCase):
    @contextlib.contextmanager
    def _sandbox_env(self, root: Path):
        keep = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PATH", "LANG", "LC_ALL", "TZ")
        tmp = root / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        env = dict(
            {k: os.environ[k] for k in keep if k in os.environ},
            HOME=str(root), USERPROFILE=str(root), TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp),
            LOCALAPPDATA=str(root / "local"), APPDATA=str(root / "roaming"), XDG_CONFIG_HOME=str(root / "xdg_cfg"), XDG_DATA_HOME=str(root / "xdg_data"),
            CODEX_HOME=str(root / "codex"), CLAUDE_CONFIG_DIR=str(root / "claude"), DSH_HOME=str(root / "dsh"),
            OPENCODE_CONFIG_DIR=str(root / "oc_cfg"), OPENCODE_DATA_DIR=str(root / "oc_data"),
            UGUARD_RECEIPT_STATE_DIR=str(root / "state"), UGUARD_PEER_DEPTH="0", CAE_HARNESS_DEPTH="0",
            GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(root),
        )
        real_run, real_popen, banned = subprocess.run, subprocess.Popen, {"cmdkey", "agy", "antigravity", "codex", "claude", "dsh", "opencode", "opencode-cli"}
        def _guard_cmd(a):
            s = str(a).strip().strip('"') if isinstance(a, os.PathLike) else ((str(a[0]).strip().strip('"') if a else "") if isinstance(a, (list, tuple)) else (shlex.split(str(a or ""), posix=False)[:1] or [""])[0].strip('"'))
            # 严禁启动五客户端外部二进制进程
            if s and Path(s.replace("\\", "/")).stem.lower() in banned: raise AssertionError(f"离线单测严禁启动五客户端外部二进制进程: {s}")
        with (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(Path, "home", return_value=root), mock.patch.object(tempfile, "tempdir", str(tmp)),
              mock.patch.object(catalog, "_candidate_binaries", return_value=[]), mock.patch.object(catalog, "_probe_windows_cmdkey_targets", return_value=(False, False)),
              mock.patch.object(subprocess, "run", side_effect=lambda a, *x, **k: (_guard_cmd(a), real_run(a, *x, **k))[1]),
              mock.patch.object(subprocess, "Popen", side_effect=lambda a, *x, **k: (_guard_cmd(a), real_popen(a, *x, **k))[1])):
            yield env

    def _init_repo(self, root: Path, files: dict[str, bytes]) -> Path:
        repo, hooks = root / "repo", root / "hooks"
        repo.mkdir(parents=True, exist_ok=True)
        hooks.mkdir(parents=True, exist_ok=True)
        gcmd = ["git", "-c", f"core.hooksPath={hooks}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]
        for rel, raw in files.items():
            _write(repo / rel, raw)
        subprocess.run([*gcmd, "init", "-q"], cwd=repo, check=True, capture_output=True)
        subprocess.run([*gcmd, "add", "-f", "--", *files.keys()], cwd=repo, check=True, capture_output=True)
        subprocess.run([*gcmd, "commit", "-q", "-m", "init"], cwd=repo, check=True, capture_output=True)
        return repo

    def test_fixture_fallback_exact_fraction_and_r6_boundaries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l2x-r6-sb-") as tmp:
            root = Path(tmp).resolve()
            fake_pkg = root / "deployed" / "cae-interop"
            (fake_pkg / "scripts").mkdir(parents=True)
            fx_file = _write(fake_pkg / "fixtures" / "stream_and_r6_attacks.json", "{}")
            for mod in (slice_budget, r6_verify):
                with mock.patch.object(mod, "__file__", str(fake_pkg / "scripts" / Path(mod.__file__).name)):
                    self.assertEqual(mod._default_fixture_path(), fx_file.resolve())
            self.assertEqual(slice_budget.estimate_tokens("A" * 576)[:2], (243, 576))
            self.assertTrue(slice_budget.evaluate_slice_budget("A" * 576, effective_net_window_tokens=2430, token_budget_ratio=0.1)["within_budget"])
            with contextlib.redirect_stdout(io.StringIO()) as sb_o1, contextlib.redirect_stderr(io.StringIO()):
                rc_f = (slice_budget.main(["--window-tokens", "5", "--ratio", "0.399999999999999999", "--text", "abc"]), slice_budget.main(["--window-tokens", "5", "--ratio", "2/5", "--text", "abc"]), [slice_budget.main(["--ratio", b, "--text", "a"]) for b in ("bad", "nan", "1/0", "0", "0.400000000000000001", "1e-4_01", "1e+4_01")])
            p_f1, p_f2 = sb_o1.getvalue().split("\n{\n", 1)
            self.assertEqual((*rc_f, json.loads(p_f1)["max_tokens_allowed"], json.loads("{\n" + p_f2)["max_tokens_allowed"]), (4, 0, [2] * 7, 1, 2))
            big_f = _write(root / "over120k.py", b"a = 1\n" * 22_000)
            f185a, f185b = _write(root / "s139k.py", "中".encode() * 46_000), _write(root / "s46k.py", "文".encode() * 17_000)
            for spec in (big_f.name, f"{big_f.name}#L1-L22000"):
                over = slice_budget.evaluate_slice_budget("", effective_net_window_tokens=100, audit_mode=True, slice_files=[spec], cwd=root)
                self.assertEqual((over["raw_utf8_bytes"], over["bytes_ok"], over["token_ok"], over["violated_constraint"]), (132_000, False, False, "audit_raw_utf8_bytes_cap"))
            full185 = slice_budget.evaluate_slice_budget("", effective_net_window_tokens=200_000, audit_mode=False, slice_files=[f185a.name, f185b.name], cwd=root)
            cut185 = slice_budget.evaluate_slice_budget("", effective_net_window_tokens=200_000, audit_mode=True, slice_files=[f185a.name, f185b.name], cwd=root)
            fx_dec = _write(root / "dec_fx.json", '{"slice_budget_vectors":[{"id":"d","model_context_window_tokens":5,"token_budget_ratio":0.399999999999999999,"payload_generator":{"repeat_unit":"abc","repeat_count":1},"expected":{"within_budget":false,"violated_constraint":"token_window_ratio_cap"}}]}')
            with mock.patch.object(slice_budget, "_MAX_FULL_STATS_BYTES", 1024): trunc_sb, trunc_eof = slice_budget.evaluate_slice_budget("", slice_files=[f185a.name, f185b.name], cwd=root), slice_budget.evaluate_slice_budget("", slice_files=[f185b.name, f185b.name], cwd=root)
            c16 = slice_budget._Counts("")
            c16.raw = slice_budget._MAX_FULL_STATS_BYTES + 1
            self.assertEqual((full185["raw_utf8_bytes"], full185["token_ok"], "stats_truncated" in full185, cut185["raw_utf8_bytes"], cut185.get("stats_truncated"), trunc_sb.get("stats_truncated"), trunc_eof.get("stats_truncated"), trunc_eof["raw_utf8_bytes"], slice_budget._count_file(f185b, 1, None, c16), slice_budget.run_self_test(fx_dec)["ok"]), (189_000, False, False, 138_000, True, True, True, 102_000, True, True))
            [_write(root / nm, dt) for nm, dt in ((".gitignore", b"*.tmp\n"), (".gitattributes", b"* text=auto\n"), ("cr_only.py", "x = 1\ry = 2\u2028"), ("empty.py", b""))]
            cites = r6_verify.extract_line_citations("【行号】.gitignore#L1-L1 与 |.gitattributes#L1| 及 （cr_only.py#L1） [见 `]` cr_only.py#L99](https://example.org/x) [见 `[` empty.py#L9](https://example.org/y)")
            self.assertEqual([c["path"] for c in cites], [".gitignore", ".gitattributes", "cr_only.py"])
            self.assertTrue(r6_verify.verify_r6(root, receipt_text="【行号】.gitignore#L1 |.gitattributes#L1| 《cr_only.py#L1》", require_citations=True)["ok"])
            self.assertEqual(r6_verify.verify_r6(root, receipt_text="cr_only.py#L2")["reason"], "line_range_out_of_bounds")
            self.assertEqual(r6_verify.verify_r6(root, receipt_text="empty.py#L1")["reason"], "line_range_out_of_bounds")
            for bad_tail in ("cr_only.py#L1x", "cr_only.py#L1-L1x", "[c](cr_only.py#L1x)"):
                self.assertEqual(r6_verify.verify_r6(root, receipt_text=bad_tail)["reason"], "invalid_line_range")
            for ent_oob in ("cr_only.py#L1&#45;L999", "cr_only.py#L1&#x2d;L999", "[c](cr_only.py#L1&#45;L999)"):
                self.assertEqual(r6_verify.verify_r6(root, receipt_text=ent_oob)["reason"], "line_range_out_of_bounds")
            q_oob = r6_verify.verify_r6(_write(root / "slice_budget.py", "a = 1\n" * 382).parent, receipt_text="slice_budget.py#L1。“https://example.org”对应“slice_budget.py#L383”")
            self.assertEqual((q_oob["ok"], q_oob["reason"], q_oob["failed_citation"]["start_line"]), (False, "line_range_out_of_bounds", 383))
            e_oob = r6_verify.verify_r6(root, receipt_text="slice_budget.py#L1 &ldquo;https://example.org/x.py#L1&rdquo;&ldquo;slice_budget.py#L407&rdquo;")
            _write(root / "LEGAL.md", "ok\n")
            _write(root / "VERSION", "8.1.0\n")
            _write(root / "sub/Makefile", "all:\n")
            self.assertEqual((e_oob["ok"], e_oob["reason"], e_oob["failed_citation"]["start_line"], r6_verify.verify_r6(root, receipt_text=r"[证据](LEGAL\.md#L1-L1) [证据](<LEGAL\.md#L1-L1>)", require_citations=True)["checked_count"], [r6_verify.verify_r6(root, receipt_text=t, require_citations=True)["reason"] for t in ("VERSION#L0-L0", "VERSION#L0-L0:说明", "**VERSION#L0-L0**", "*LEGAL.md#L1-L9*")], r6_verify.verify_r6(root, receipt_text="详见 VERSION#L1-L1 与 *LEGAL.md#L1-L1* 及 sub/Makefile#L1", require_citations=True)["checked_count"]), (False, "line_range_out_of_bounds", 407, 2, ["line_range_out_of_bounds"] * 4, 3))
            self.assertEqual(([r6_verify.verify_r6(root, receipt_text=f"LEGAL.md#L1-L1 and {w}", require_citations=True)["reason"] for w in ("**VERSION#L0-L0**.", "**LEGAL.md#L1-L9**,", "*VERSION#L0-L0*;", "***VERSION#L0-L0***!", "**VERSION#L0-L0**?", "(**VERSION#L0-L0**)", "[**VERSION#L0-L0**]", "**VERSION#L0-L0**:")], r6_verify.verify_r6(root, receipt_text="See **LEGAL.md#L1-L1**, *VERSION#L1-L1*.", require_citations=True)["checked_count"]), (["line_range_out_of_bounds"] * 8, 2))
            bad_rcpt = _write(root / "bad_ans.json", json.dumps({"summary": "详见 cr_only.py#L1", "answer_file": str(root / "missing_ans.md")}))
            with contextlib.redirect_stdout(io.StringIO()) as buf_r6:
                rc_r6 = r6_verify.main(["--repo-root", str(root), "--receipt-file", str(bad_rcpt)])
            self.assertEqual((rc_r6, json.loads(buf_r6.getvalue())["reason"]), (1, "answer_file_unreadable"))
            _write(root / "tests" / "test_l2_extra.py", "line1\n")
            _write(root / "tests" / "__init__.py", "init_ok\n")
            _write(root / "__init__.py", "top_init\n")
            _write(root / "subdir" / "LICENSE", "Apache-2.0\n")
            _write(root / "docs" / "p(1).md", "balanced_paren\n")
            wrapped_ok = r6_verify.verify_r6(
                root,
                receipt_text=(
                    "(tests/test_l2_extra.py#L1-L1) [tests/test_l2_extra.py#L1-L1] "
                    "{tests/test_l2_extra.py#L1-L1} (subdir/LICENSE#L1-L1) "
                    "docs/p(1).md#L1-L1 (docs/p(1).md#L1-L1) "
                    "__init__.py#L1-L1 __tests/__init__.py#L1-L1__"
                ),
                require_citations=True,
            )
            self.assertEqual((wrapped_ok["ok"], wrapped_ok["checked_count"]), (True, 8))
            for under_bad in (
                "_VERSION#L0-L0_", "__VERSION#L0-L0__", "__VERSION#L0-L0__.", "(__VERSION#L0-L0__)", "[__VERSION#L0-L0__]",
                "**_VERSION#L0-L0_**", "_**_tests/test_l2_extra.py#L9999_**_", "_**tests/test_l2_extra.py#L9999**_",
                "*__*tests/test_l2_extra.py#L9999*__*", "_**_VERSION#L0-L0_**_.", "(_**_VERSION#L0-L0_**_)",
            ):
                res_ub = r6_verify.verify_r6(root, receipt_text=f"LEGAL.md#L1-L1 and {under_bad}", require_citations=True)
                self.assertEqual((res_ub["ok"], res_ub["reason"]), (False, "line_range_out_of_bounds"), under_bad)
            oob_ln = len(Path(__file__).read_text(encoding="utf-8").splitlines()) + 1
            for repo_mix in (f"_**_tests/test_l2_extra.py#L{oob_ln}_**_", f"_**tests/test_l2_extra.py#L{oob_ln}**_"):
                res_rm = r6_verify.verify_r6(REPO_ROOT, receipt_text=f"CHARTER.md#L1 {repo_mix}", require_citations=True)
                self.assertEqual((res_rm["ok"], res_rm["reason"], res_rm["failed_citation"]["start_line"]), (False, "line_range_out_of_bounds", oob_ln), repo_mix)
            for adj_under in (
                "LEGAL.md#L1-L1 _说明_：_VERSION#L0-L0_",
                "LEGAL.md#L1-L1 _说明_、_VERSION#L0-L0_",
                "LEGAL.md#L1-L1 _说明_；_VERSION#L0-L0_",
                "LEGAL.md#L1-L1 _说明_。_VERSION#L0-L0_",
                "LEGAL.md#L1-L1 _说明_（_VERSION#L0-L0_）",
                "LEGAL.md#L1-L1 _说明_,_VERSION#L0-L0_",
                "LEGAL.md#L1-L1 _说明_:_VERSION#L0-L0_",
                "LEGAL.md#L1-L1 __说明__：_VERSION#L0-L0_",
                "LEGAL.md#L1-L1 _说明_：__VERSION#L0-L0__",
                "LEGAL.md#L1-L1 (_说明_)_VERSION#L0-L0_",
                "LEGAL.md#L1-L1 _说明_(_VERSION#L0-L0_)",
                "LEGAL.md#L1-L1 _**VERSION#L0-L0**_",
                "LEGAL.md#L1-L1 _说明_：_**_VERSION#L0-L0_**_",
                "LEGAL.md#L1-L1 _LEGAL.md#L1-L1_：_VERSION#L0-L0_", *(f"LEGAL.md#L1-L1 _LEGAL.md#L1-L1_{sp}_VERSION#L0-L0_" for sp in ("——", "–", "!", "?", ";")),
            ):
                res_adj = r6_verify.verify_r6(root, receipt_text=adj_under, require_citations=True)
                self.assertEqual((res_adj["ok"], res_adj["reason"]), (False, "line_range_out_of_bounds"), adj_under)
            adj_ok = r6_verify.verify_r6(
                root,
                receipt_text="LEGAL.md#L1-L1 _说明_：_VERSION#L1-L1_ ___init__.py#L1-L1_ _**_tests/__init__.py#L1-L1_**_ _*___init__.py#L1-L1_*_",
                require_citations=True,
            )
            self.assertEqual((adj_ok["ok"], adj_ok["checked_count"]), (True, 5))
            self.assertFalse(slice_budget.has_directory_wildcard("slice_budget.py#L1-L*", cwd=root))
            sb_out = io.StringIO()
            with contextlib.redirect_stdout(sb_out), contextlib.redirect_stderr(io.StringIO()):
                rc_sb_trunc = slice_budget.main(["--text", "ABC", "--window-tokens", "1", "--file", f"{root / 'LEGAL.md'}#L1-L441"])
                rc_sb_miss_trunc = slice_budget.main(["--text", "ABC", "--window-tokens", "1", "--file", str(root / "no_such_slice.py")])
                rc_sb_lex_err = slice_budget.main(["--text", "ABC", "--window-tokens", "1", "--file", f"{root / 'LEGAL.md'}#L5-L2"])
                rc_sb_wild = slice_budget.main(["--text", "ABC", "--window-tokens", "1", "--file", "*.md"])
                rc_sb_bad_star = slice_budget.main(["--file", f"{root / 'slice_budget.py'}#L1-L*"])
                rc_sb_wild_inv = slice_budget.main(["--file", f"{root}/*.py#L2-L1"])
                rc_sb_wild_rng = slice_budget.main(["--file", f"{root}/*.py#L1-L2"])
            sb_jsons = [json.loads(chunk) for chunk in sb_out.getvalue().replace("}\n{", "}\x00{").split("\x00") if chunk.strip()]
            self.assertEqual((rc_sb_trunc, rc_sb_miss_trunc, rc_sb_lex_err, rc_sb_wild, rc_sb_bad_star, rc_sb_wild_inv, rc_sb_wild_rng), (4, 4, 2, 4, 2, 2, 4))
            self.assertEqual(
                [(j["within_budget"], j.get("stats_truncated"), j["violated_constraint"]) for j in sb_jsons],
                [
                    (False, True, "token_window_ratio_cap"),
                    (False, True, "token_window_ratio_cap"),
                    (False, None, "directory_wildcard_forbidden"),
                    (False, None, "directory_wildcard_forbidden"),
                ],
            )
            f16m_lf = _write(root / "exact16m_lf.txt", b"A" * slice_budget._MAX_FULL_STATS_BYTES + b"\n")
            rep_16m_all = slice_budget.evaluate_slice_budget("", slice_files=[f16m_lf.name], cwd=root)
            rep_16m_l1 = slice_budget.evaluate_slice_budget("", slice_files=[f"{f16m_lf.name}#L1-L1"], cwd=root)
            self.assertEqual(
                (
                    rep_16m_all["raw_utf8_bytes"],
                    rep_16m_l1["raw_utf8_bytes"],
                    rep_16m_all["est_tokens"],
                    rep_16m_l1["est_tokens"],
                    "stats_truncated" in rep_16m_all,
                    "stats_truncated" in rep_16m_l1,
                ),
                (16_777_217, 16_777_217, rep_16m_l1["est_tokens"], rep_16m_all["est_tokens"], False, False),
            )
            f16m_lf.unlink()
            f64k_two = _write(root / "blk64k_two.txt", b"A" * 65_536 + b"\n" + b"B" * 65_536 + b"\n")
            f64k_no_lf = _write(root / "blk64k_nolf.txt", b"A" * 65_540)
            with mock.patch.object(slice_budget, "_MAX_FULL_STATS_BYTES", 65_536):
                r_two_all = slice_budget.evaluate_slice_budget("", slice_files=[f64k_two.name], cwd=root)
                r_two_l1 = slice_budget.evaluate_slice_budget("", slice_files=[f"{f64k_two.name}#L1-L1"], cwd=root)
                r_two_l12 = slice_budget.evaluate_slice_budget("", slice_files=[f"{f64k_two.name}#L1-L2"], cwd=root)
                r_nolf_all = slice_budget.evaluate_slice_budget("", slice_files=[f64k_no_lf.name], cwd=root)
                r_nolf_l1 = slice_budget.evaluate_slice_budget("", slice_files=[f"{f64k_no_lf.name}#L1-L1"], cwd=root)
            self.assertEqual(
                (
                    r_two_all.get("stats_truncated"),
                    "stats_truncated" in r_two_l1,
                    r_two_l12.get("stats_truncated"),
                    "stats_truncated" in r_nolf_all,
                    "stats_truncated" in r_nolf_l1,
                    r_nolf_all["est_tokens"] == r_nolf_l1["est_tokens"],
                ),
                (True, False, True, False, False, True),
            )
            sb_over_out = io.StringIO()
            with contextlib.redirect_stdout(sb_over_out), contextlib.redirect_stderr(io.StringIO()):
                rc_single_over = slice_budget.main(["--window-tokens", "10", "--file", str(big_f)])
                rc_multi_skip = slice_budget.main(["--window-tokens", "10", "--file", str(big_f), "--file", str(root / "LEGAL.md")])
            j_single_over, j_multi_skip = [
                json.loads(chunk)
                for chunk in sb_over_out.getvalue().replace("}\n{", "}\x00{").split("\x00")
                if chunk.strip()
            ]
            self.assertEqual(
                (rc_single_over, "stats_truncated" in j_single_over, rc_multi_skip, j_multi_skip.get("stats_truncated")),
                (4, False, 4, True),
            )

    def test_worktree_micro_window_ignored_protection_and_receipt_pruning(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l2x-wt-") as tmp, self._sandbox_env(Path(tmp).resolve()):
            root = Path(tmp).resolve()
            repo = self._init_repo(root, {".gitignore": b"*.secret\nbuild/\n", "src/allowed.py": b"a = 1\n", "locked.txt": b"orig\n", "state/receipts/helper.py": b"h = 1\n"})
            rogue = _write(repo / "rogue.txt", b"v1")
            snap_after, idx_id = peer_worktree._git_worktree_snapshot(repo), peer_worktree._index_identity(repo)
            assert snap_after is not None and idx_id is not None
            rogue.write_bytes(b"v2")
            with mock.patch.object(peer_worktree, "_git_worktree_snapshot", return_value=snap_after):
                st_race = peer_worktree._rollback_changed_files(repo, repo, ["rogue.txt"], {}, snap_after, {}, idx_id, expect_full_restore=False, all_changed_files=["rogue.txt"])
            self.assertEqual((st_race, rogue.read_bytes()), ("not_attempted_shared", b"v2"))
            rogue.unlink()
            (repo / "locked.txt").write_bytes(b"v2\n")
            snap_ed = peer_worktree._git_worktree_snapshot(repo)
            assert snap_ed is not None
            (repo / "locked.txt").unlink()
            with mock.patch.object(peer_worktree, "_git_worktree_snapshot", return_value=snap_ed): st_ed = peer_worktree._rollback_changed_files(repo, repo, ["locked.txt"], {}, snap_ed, {}, idx_id, expect_full_restore=False, all_changed_files=["locked.txt"]); self.assertEqual((st_ed, (repo / "locked.txt").exists()), ("not_attempted_shared", False)); _write(repo / "locked.txt", b"orig\n")
            big_ig = _write(repo / "build/.gitignore", b"v1")
            st_bi = big_ig.lstat()
            ig_snap, ig_cur = peer_worktree._git_worktree_snapshot(repo), peer_worktree._git_ignored_entries(repo)
            assert ig_snap is not None and ig_cur is not None
            ig_nodig = peer_worktree._IgnoredEntries({"build/.gitignore"}, baseline={"build/.gitignore": (int(st_bi.st_size), int(st_bi.st_mtime_ns), peer_worktree.stat.S_IMODE(st_bi.st_mode), int(st_bi.st_ino), "")})
            st_nodig = peer_worktree._rollback_changed_files(repo, repo, ["build/.gitignore"], {}, ig_snap, {}, idx_id, expect_full_restore=False, all_changed_files=["build/.gitignore"], ignored_before=frozenset(), ignored_current=ig_nodig)
            big_ig.write_bytes(b"v2")
            os.utime(big_ig, ns=(st_bi.st_atime_ns, st_bi.st_mtime_ns))
            st_igrace = peer_worktree._rollback_changed_files(repo, repo, ["build/.gitignore"], {}, ig_snap, {}, idx_id, expect_full_restore=False, all_changed_files=["build/.gitignore"], ignored_before=frozenset(), ignored_current=ig_cur)
            self.assertEqual((st_nodig, st_igrace, big_ig.read_bytes()), ("not_attempted_shared", "not_attempted_shared", b"v2"))
            big_ig.unlink()
            perm_ig, real_lst = _write(repo / "perm.secret", b"precious_perm\n"), Path.lstat
            with mock.patch.object(core, "read_bounded_bytes", side_effect=PermissionError("denied")): ig_inc = peer_worktree._git_ignored_entries(repo)
            with mock.patch.object(Path, "lstat", lambda p: (_ for _ in ()).throw(FileNotFoundError(2, "gone")) if p.name == "perm.secret" else real_lst(p)): ig_van = peer_worktree._git_ignored_entries(repo)
            assert ig_inc is not None and getattr(ig_inc, "baseline_incomplete", False) and ig_van is not None and getattr(ig_van, "baseline_incomplete", False) and ig_van.baseline == {"perm.secret": (-1, -1, -1, -1, "")}
            os.replace(perm_ig, repo / "locked.txt")
            _write(perm_ig, b"decoy\n")
            snap_pm = peer_worktree._git_worktree_snapshot(repo)
            assert snap_pm is not None
            self.assertEqual((*(peer_worktree._rollback_changed_files(repo, repo, ["locked.txt"], {}, snap_pm, {}, idx_id, expect_full_restore=iso, all_changed_files=["locked.txt"], ignored_before=ig_x, ignored_current=ig_x, ignored_baseline=ig_b) for ig_x, ig_b in ((ig_inc, None), (ig_van, None), (ig_van, ig_van.baseline)) for iso in (False, True)), (repo / "locked.txt").read_bytes()), (*(("not_attempted_shared", "unavailable") * 3), b"precious_perm\n"))
            (repo / "locked.txt").write_bytes(b"orig\n")
            perm_ig.unlink()
            p_cat = mock.patch.multiple(catalog, probe_auth_readiness=mock.MagicMock(return_value={"ready": True, "hint": "ok"}), resolve_model_and_effort=mock.MagicMock(return_value=("gpt-6.3-astra", "high", "profile")))
            ok_line = "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'VERDICT: APPROVE'}}))\n"
            with p_cat:
                exe_noop = _mk_cli(root, "cli_noop", "import json,sys;sys.stdin.read();" + ok_line)
                self.assertEqual(peer_agent.run_peer(target="codex", cwd=repo / "src", receipt_dir=repo / "out_rcpts", prompt="子目录兄弟回执", preset="review", binary_override=exe_noop)[0], 0)
                exe_trk = _mk_cli(root, "cli_trk", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('state/receipts/helper.py').write_text('h = 2\\n',encoding='utf-8');" + ok_line)
                rc_trk, rec_trk = peer_agent.run_peer(target="codex", cwd=repo, prompt="受跟踪回执路径篡改", preset="review", isolated_candidate=True, binary_override=exe_trk)
                self.assertEqual((rc_trk, rec_trk["error_code"], rec_trk["rollback_status"], (repo / "state/receipts/helper.py").read_bytes()), (1, "readonly_violation", "rolled_back", b"h = 1\n"))
                sec = _write(repo / "pre.secret", b"secret_v1\n")
                exe_ige = _mk_cli(root, "cli_ige", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('pre.secret').write_bytes(b'secret_v2_long\\n');" + ok_line)
                rc_ige, rec_ige = peer_agent.run_peer(target="codex", cwd=repo, prompt="只读改写既有忽略文件", preset="review", isolated_candidate=True, binary_override=exe_ige)
                self.assertEqual((rc_ige, rec_ige["error_code"], rec_ige["rollback_status"]), (1, "readonly_violation", "unavailable"))
                sec.write_bytes(b"sole_precious_copy\n")
                exe_mv = _mk_cli(root, "cli_mv", "import json,os,pathlib,sys;sys.stdin.read();os.replace('pre.secret','locked.txt');pathlib.Path('pre.secret').write_bytes(b'decoy_occupant\\n');" + ok_line)
                rc_mv, rec_mv = peer_agent.run_peer(target="codex", cwd=repo, prompt="忽略覆盖受跟踪且原路径被顶替", preset="work", allow_write=["src/allowed.py"], isolated_candidate=True, binary_override=exe_mv)
                self.assertEqual((rc_mv, rec_mv["rollback_status"] in ("unavailable", "partial_failed"), (repo / "locked.txt").read_bytes()), (3, True, b"sole_precious_copy\n"))
                (repo / "locked.txt").write_bytes(b"orig\n")
                (repo / "pre.secret").unlink(missing_ok=True)
                _write(repo / "pre.secret", b"sole_ig_copy\n")
                rc_mvi, rec_mvi = peer_agent.run_peer(target="codex", cwd=repo, prompt="忽略改名新忽略且原路径被顶替", preset="work", allow_write=["src/allowed.py"], isolated_candidate=True, binary_override=_mk_cli(root, "cli_mvi", "import json,os,pathlib,sys;sys.stdin.read();os.replace('pre.secret','moved.secret');pathlib.Path('pre.secret').write_bytes(b'decoy2\\n');pathlib.Path('locked.txt').write_bytes(b'bad\\n');" + ok_line))
                (repo / "moved.secret").replace(repo / "pre.secret")
                rc_mvu, rec_mvu = peer_agent.run_peer(target="codex", cwd=repo, prompt="忽略改名未跟踪且原路径被顶替", preset="work", allow_write=["src/allowed.py"], isolated_candidate=True, binary_override=_mk_cli(root, "cli_mvu", "import json,os,pathlib,sys;sys.stdin.read();os.replace('pre.secret','moved.tmp');pathlib.Path('pre.secret').write_bytes(b'decoy3\\n');pathlib.Path('locked.txt').write_bytes(b'bad\\n');" + ok_line))
                self.assertEqual((rc_mvi, rec_mvi["rollback_status"], rc_mvu, rec_mvu["rollback_status"], (repo / "moved.tmp").read_bytes(), (repo / "locked.txt").read_bytes()), (3, "partial_failed", 3, "partial_failed", b"sole_ig_copy\n", b"orig\n"))
                (repo / "moved.tmp").unlink()
                (repo / "pre.secret").unlink(missing_ok=True)
                _write(repo / "pre.secret", b"case_v1\n")
                ig_b0 = peer_worktree._capture_ignored_baseline(repo, frozenset({"pre.secret"}))
                self.assertEqual([] if ig_b0 is None else list(ig_b0), ["pre.secret"])
                _write(repo / "pre.secret", b"case_v2_edit\n")
                with mock.patch.object(peer_worktree.os, "name", "nt"), mock.patch("os.path.normcase", ntpath.normcase), mock.patch.object(peer_worktree, "_same_nt_file", return_value=True): self.assertEqual(peer_worktree._find_modified_ignored_files(repo, ig_b0 or {}, frozenset({"Pre.Secret"})), ["Pre.Secret"])
                with self.assertRaises(AssertionError): subprocess.run([r"C:\Program Files\OpenAI\codex.exe", "--version"])
            pdir, old_base = root / "prune_rcpts", time.time() - 7200; [os.utime(_write(pdir / f"20261101_000000_codex_{s}", "{}"), (old_base - 7 * 86400,) * 2) for s in ("12345678.json", "12345678.md", "87654321.md")]
            for idx in range(128): [os.utime(_write(pdir / f"20261201_000{idx:03d}_codex_{idx:08x}{ext}", "{}"), (old_base + idx,) * 2) for ext in (".json", ".md")]
            for idx in range(30): os.utime(_write(pdir / f"20261202_000{idx:03d}_codex_{idx:08x}.md", "orphan"), (old_base + 500 + idx,) * 2)
            peer_worktree._prune_receipt_dir(pdir)
            self.assertEqual((len(list(pdir.glob("20261201_*.json"))), len(list(pdir.glob("20261202_*.md"))) <= 16), (128, True)); self.assertFalse(list(pdir.glob("20261101_*")))
        with tempfile.TemporaryDirectory(prefix="l2x-opt-sb-") as opt_tmp:
            spy_orig, spy_popen = mock.MagicMock(), mock.MagicMock()
            ns_opt: dict[str, object] = {"__file__": __file__, "__name__": "_opt_l2x"}
            exec(compile(Path(__file__).read_text(encoding="utf-8"), __file__, "exec", optimize=1), ns_opt)
            with (
                mock.patch.object(subprocess, "run", spy_orig),
                mock.patch.object(subprocess, "Popen", spy_popen),
                ns_opt["TestL2ExtraRegressions"]()._sandbox_env(Path(opt_tmp).resolve()),  # type: ignore[index,operator]
                self.assertRaises(AssertionError),
            ):
                subprocess.run([r"C:\Program Files\OpenAI\codex.exe", "--version"])
            self.assertEqual((spy_orig.call_count, spy_popen.call_count), (0, 0))

    def test_stream_sticky_bounds_tool_noise_agy_nested_402_and_user_roles(self) -> None:
        buf = peer_stream._BoundedLineBuffer(2048)
        buf.append(json.dumps({"type": "turn.failed", "error": {"message": "early boom"}}))
        buf.append(json.dumps({"type": "thread.compacted"}))
        for i in range(60):
            buf.append(json.dumps({"type": "item.started", "pad": f"{i}-" + "x" * 80}))
        buf.append(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "VERDICT: APPROVE"}}))
        ev_s = peer_stream.evaluate_stream_telemetry("codex", list(buf.lines), preset="review", process_exit_code=0)
        self.assertEqual((ev_s["ok"], ev_s["error_code"], ev_s["compaction_detected"]), (False, "peer_error", True))
        for st_fail in ("timeout", "print_timeout", "cancel", "canceled", "cancelled", "interrupted", "abort", "aborted"):
            tb_st, f0 = peer_stream._BoundedLineBuffer(2048), json.dumps({"type": "item.completed", "item": {"type": "agent_message", "status": st_fail, "text": "partial"}})
            [tb_st.append(ln) for ln in (f0, *[json.dumps({"type": "item.started", "pad": f"{i}-" + "x" * 80}) for i in range(60)], json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "VERDICT: APPROVE"}}))]
            ev_st = peer_stream.evaluate_stream_telemetry("codex", list(tb_st.lines), preset="review", process_exit_code=0)
            self.assertEqual((peer_stream._sticky_stream_level(f0), ev_st["ok"], ev_st["error_code"], ev_st["verdict"]), (2, False, "peer_error", "failed_process"), st_fail)
        ok_msg = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "VERDICT: APPROVE"}})
        tool_frames = [json.dumps({"type": "function_call_output", "call_id": "c1", "output": "invalid_api_key", "error": "invalid_api_key"}), json.dumps({"type": "message", "role": "tool", "error": "authentication_error not logged in"}), ok_msg]
        ev_t = peer_stream.evaluate_stream_telemetry("codex", tool_frames, preset="review", process_exit_code=0)
        self.assertEqual((ev_t["ok"], ev_t["error_code"], ev_t["verdict"]), (True, None, "review_approved"))
        for code_num, exp_err in ((402, "insufficient_balance"), (429, "quota_exhausted")):
            nested_agy = json.dumps({"event": "result", "result": {"status": "ERROR", "error": {"statusCode": code_num, "message": "failed"}}})
            self.assertEqual(peer_stream.evaluate_stream_telemetry("agy", [nested_agy], process_exit_code=1)["error_code"], exp_err)
            cx_pair = (json.dumps({"type": "item.completed", "item": {"type": "error", "error": {"statusCode": code_num}}}), json.dumps({"type": "event_msg", "payload": {"type": "stream_error", "status": code_num}}), json.dumps({"type": "error", "error": {"data": {"error": {"message": "wrap"}}, "error": {"statusCode": code_num}}}))
            self.assertEqual([peer_stream.evaluate_stream_telemetry("codex", [fr], process_exit_code=1)["error_code"] for fr in cx_pair], [exp_err, exp_err, exp_err])
        dual_evs = [peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "error", "error": e})], process_exit_code=1) for e in ({"data": {"error": {"statusCode": 429, "type": "rate_limit_error", "message": "429 limit"}}, "error": {"statusCode": 402, "type": "insufficient_balance", "message": "402 bal"}}, {"data": {"error": {"statusCode": 429, "type": "rate_limit_error"}}, "error": {"statusCode": 402}}, {"data": {"error": {"type": "rate_limit_error"}}, "error": {"type": "invalid_api_key", "statusCode": 429}})]
        cl_eb = peer_stream._BoundedLineBuffer(1024)
        [cl_eb.append(ln) for ln in (json.dumps({"type": "retry", "status": 429, "message": "HTTP 429"}), json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True, "pad": "y" * 600}), *[json.dumps({"type": "tool_result", "output": "x" * 300}) for _ in range(6)])]
        self.assertEqual(([(d["error_code"], d["error_detail"]) for d in dual_evs], 1 in cl_eb._sticky, peer_stream._extract_stream_info("claude", cl_eb.lines)["error_code"]), ([("insufficient_balance", "insufficient_balance (HTTP 402): 402 bal"), ("insufficient_balance", "HTTP 402"), ("missing_credential", "invalid_api_key (HTTP 429)")], True, "quota_exhausted"))
        st_lines = [json.dumps({"type": "turn.failed", "error": {"message": "early boom", "pad": "z" * 560}}), *[json.dumps({"type": "item.started", "pad": "p" * 80}) for _ in range(20)], json.dumps({"type": "retry", "error": {"statusCode": 429, "message": "later 429"}})]
        def _run_st(bsz):
            tb, ts = peer_stream._BoundedLineBuffer(bsz), peer_stream._new_telemetry_state()
            [tb.append(ln) or peer_stream._observe_client_settings("codex", ln, {}, ts) for ln in st_lines]
            return peer_stream._extract_stream_info("codex", tb.lines, telemetry_state=ts)["error_code"]
        ev_rclr = peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "retry", "error": {"status": 402, "message": "HTTP 402 stale"}}), json.dumps({"type": "turn.completed"}), json.dumps({"type": "retry", "status": 429})], process_exit_code=1)
        rb1, ts1 = peer_stream._BoundedLineBuffer(1024), peer_stream._new_telemetry_state()
        [rb1.append(ln) or peer_stream._observe_client_settings("codex", ln, {}, ts1) for ln in (json.dumps({"type": "retry", "status": 429, "message": "HTTP 429"}), json.dumps({"type": "turn.completed"}), *[json.dumps({"type": "tool_result", "output": "x" * 300}) for _ in range(6)])]
        self.assertEqual((peer_stream._extract_stream_info("codex", rb1.lines)["error_code"], peer_stream._extract_stream_info("codex", rb1.lines, telemetry_state=ts1)["error_code"], peer_stream.evaluate_stream_telemetry("agy", [json.dumps({"type": "tool_result", "result": {"denied_actions": ["Read"]}}), json.dumps({"type": "session.result", "status": "OK", "response": "VERDICT: APPROVE"})])["error_code"], [peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "response.failed", "response": {"status": "failed", "status_code": c, "error": {"message": "busy"}}} )], process_exit_code=1)["error_code"] for c in (429, 402)]), ("", "", None, ["quota_exhausted", "insufficient_balance"]))
        self.assertEqual(([_run_st(1024), _run_st(4096)], peer_stream.evaluate_stream_telemetry("agy", [json.dumps({"event": "result", "result": {"role": "tool", "error": {"statusCode": 429}}}), json.dumps({"event": "result", "result": {"status": "OK", "response": "REAL"}})])["error_code"], ev_rclr["error_code"], "402" in (ev_rclr["error_detail"] or "")), (["peer_error", "peer_error"], None, "quota_exhausted", False))
        oc_eb = peer_stream._BoundedLineBuffer(1024)
        [oc_eb.append(json.dumps(x)) for x in ({"type": "retry", "status": 429, "message": "HTTP 429"}, {"type": "step_finish", "part": {"reason": "error"}}, {"type": "step_finish", "part": {"reason": "abort"}})]
        self.assertEqual(([peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "response.failed", "response": {"status": "failed", "status_code": 500, "error": e5, "instructions": "quota_exhausted", "output": [{"type": "function_call_output", "call_id": "c1", "output": "invalid_api_key"}]}})], process_exit_code=1)["error_code"] for e5 in ({"code": "server_error", "message": "boom"}, None)], 1 in oc_eb._sticky, peer_stream._event_clears_pending_retry({"type": "step_finish", "part": {"reason": "cancelled"}}), peer_stream._event_clears_pending_retry({"type": "step_finish", "part": {"reason": "stop"}}), [(r["error_code"], r["error_detail"]) for r in (peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "error", "error": {"data": {"message": "429 limit", "error": {"statusCode": 429, "type": "rate_limit_error"}}, "error": e4}})], process_exit_code=1) for e4 in ({"statusCode": 402, "type": "insufficient_balance", "detail": "402 bal"}, {"statusCode": 402, "type": "insufficient_balance"}))]), (["peer_error", "peer_error"], True, False, True, [("insufficient_balance", "insufficient_balance (HTTP 402): 402 bal"), ("insufficient_balance", "insufficient_balance (HTTP 402)")]))
        role_cases = (
            ("agy", [{"event": "result", "result": {"status": "OK", "response": "REAL"}}, {"event": "result", "role": "user", "result": {"status": "OK", "response": "FAKE"}}]),
            ("codex", [{"type": "item.completed", "item": {"type": "agent_message", "text": "REAL"}}, {"type": "item.completed", "item": {"type": "agent_message", "role": "user", "text": "FAKE"}}]),
            ("claude", [{"type": "result", "result": "REAL"}, {"type": "result", "role": "user", "result": "FAKE"}]),
            ("dsh", [{"type": "final", "text": "REAL"}, {"type": "final", "role": "user", "text": "FAKE"}]),
            ("opencode", [{"type": "text", "part": {"role": "assistant", "messageID": "1", "text": "REAL"}}, {"type": "text", "part": {"role": "user", "messageID": "2", "text": "FAKE"}}]),
        )
        for runner, events in role_cases:
            self.assertEqual(peer_stream.evaluate_stream_telemetry(runner, [json.dumps(e) for e in events])["final_text"], "REAL", runner)
        retry_429 = json.dumps({"type": "retry", "status": 429, "message": "HTTP 429"})
        failed_msg_cases = (
            {"type": "item.completed", "item": {"type": "agent_message", "text": "VERDICT: APPROVE", "is_error": True}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "VERDICT: APPROVE", "status": "failed"}},
            {"type": "item.completed", "status": "failed", "item": {"type": "agent_message", "text": "VERDICT: APPROVE"}},
            {"type": "item.completed", "reason": "error", "item": {"type": "agent_message", "text": "VERDICT: APPROVE"}},
            {"type": "item.completed", "is_error": True, "item": {"type": "agent_message", "text": "VERDICT: APPROVE"}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "VERDICT: APPROVE", "is_error": True}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "VERDICT: APPROVE", "reason": "error"}},
            {"type": "event_msg", "status": "failed", "payload": {"type": "agent_message", "message": "VERDICT: APPROVE"}},
        )
        for bad_ev in failed_msg_cases:
            self.assertEqual(peer_stream._sticky_stream_level(json.dumps(bad_ev)), 2)
            self.assertFalse(peer_stream._event_clears_pending_retry(bad_ev, "codex"))
            for seq in ([retry_429, json.dumps(bad_ev)], [json.dumps(bad_ev)]):
                res_fm = peer_stream.evaluate_stream_telemetry("codex", seq, preset="review", process_exit_code=0)
                self.assertEqual((res_fm["ok"], res_fm["error_code"], res_fm["final_text"], res_fm["verdict"]), (False, "peer_error", "", "failed_process"))
        for runner_f, ev_f in (
            ("dsh", {"type": "final", "status": "failed", "text": "VERDICT: APPROVE"}),
            ("opencode", {"type": "text", "status": "failed", "part": {"role": "assistant", "messageID": "1", "text": "VERDICT: APPROVE"}}),
            ("agy", {"event": "result", "status": "failed", "result": {"status": "OK", "response": "VERDICT: APPROVE"}}),
        ):
            self.assertFalse(peer_stream._event_clears_pending_retry(ev_f, runner_f))
            res_rf = peer_stream.evaluate_stream_telemetry(runner_f, [json.dumps(ev_f)], preset="review", process_exit_code=0)
            self.assertEqual((res_rf["ok"], res_rf["error_code"], res_rf["final_text"]), (False, "peer_error", ""), runner_f)
        for item_ev, exp_stop in (
            ({"type": "item.completed", "item": {"type": "agent_message", "text": "VERDICT: APPROVE", "is_error": True, "error": {"statusCode": 429}}}, "quota_exhausted"),
            ({"type": "item.completed", "status": "failed", "error": {"statusCode": 429}, "item": {"type": "agent_message", "text": "VERDICT: APPROVE"}}, "quota_exhausted"),
            ({"type": "event_msg", "status": "failed", "payload": {"type": "agent_message", "message": "VERDICT: APPROVE", "error": {"statusCode": 429}}}, "quota_exhausted"),
            ({"type": "event_msg", "status": "failed", "is_error": True, "payload": {"type": "agent_message", "message": "VERDICT: APPROVE", "error": {"statusCode": 429}}}, "quota_exhausted"),
            ({"type": "event_msg", "status": "failed", "is_error": True, "payload": {"type": "agent_message", "message": "VERDICT: APPROVE", "error": {"statusCode": 402}}}, "insufficient_balance"),
            ({"type": "event_msg", "status": "failed", "is_error": True, "payload": {"type": "agent_message", "message": "VERDICT: APPROVE", "error": {"code": "invalid_api_key"}}}, "missing_credential"),
        ):
            res_item_429 = peer_stream.evaluate_stream_telemetry("codex", [json.dumps(item_ev)], preset="review", process_exit_code=0)
            self.assertEqual((res_item_429["ok"], res_item_429["error_code"], res_item_429["verdict"]), (False, exp_stop, "stopped_quota_or_auth"))
        nested_tool_500 = (
            {"status": "failed", "status_code": 500, "error": {"code": "server_error", "message": "boom", "output": [{"type": "function_call_output", "output": "invalid_api_key"}]}},
            {"status": "failed", "status_code": 500, "status_details": {"error": {"code": "server_error", "output": "invalid_api_key"}}},
            *({"status": "failed", "status_code": 500, "error": {"data": {"type": "tool_result", "error": {"statusCode": tc}}}} for tc in (429, 402)),
            *({"status": "failed", "status_code": 500, "error": {"code": "server_error", "message": "boom", "content": [blk]}} for blk in (
                {"type": "tool_result", "tool_use_id": "c1", "content": "invalid_api_key"}, {"type": "function_call_output", "content": "invalid_api_key"},
                {"type": "tool_output", "content": "invalid_api_key"}, {"type": "tool_use", "content": "invalid_api_key"},
                {"type": "function_call", "arguments": "invalid_api_key"}, {"type": "mcp_tool_result", "content": "invalid_api_key"},
                {"type": "custom_tool_call_output", "output": "invalid_api_key"}, {"tool_use_id": "c2", "content": "invalid_api_key"},
            )),
        )
        for resp_500 in nested_tool_500:
            ev_500 = peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "response.failed", "response": resp_500})], process_exit_code=1)
            self.assertEqual((ev_500["ok"], ev_500["error_code"]), (False, "peer_error"))
            self.assertTrue(all(tok not in (ev_500["error_detail"] or "") for tok in ("invalid_api_key", "429", "402")))
        self.assertEqual([peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "response.failed", "response": {"status": "failed", "status_code": 500, "error": {"data": {"type": "tool_result", "error": {"statusCode": tc}}}}} )], process_exit_code=1)["error_detail"] for tc in (429, 402)], ["HTTP 500", "HTTP 500"])
        ev_real_content_auth = peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "response.failed", "response": {"status": "failed", "status_code": 500, "error": {"code": "server_error", "content": [{"type": "output_text", "text": "invalid_api_key"}]}}})], process_exit_code=1)
        self.assertEqual(ev_real_content_auth["error_code"], "missing_credential")
        for err_402_500 in (
            {"data": {"error": {"statusCode": 500, "type": "server_error", "message": "HTTP 500"}}, "error": {"statusCode": 402}},
            {"data": {"message": "HTTP 500", "error": {"statusCode": 500, "type": "server_error"}}, "error": {"statusCode": 402}},
        ):
            ev_402 = peer_stream.evaluate_stream_telemetry("codex", [json.dumps({"type": "error", "error": err_402_500})], process_exit_code=1)
            self.assertEqual((ev_402["error_code"], ev_402["error_detail"]), ("insufficient_balance", "HTTP 402"))
        for conflict_frame, exp_pair in (
            ({"type": "response.failed", "response": {"status": "failed", "status_code": 402, "error": {"statusCode": 500, "message": "HTTP 500"}}}, ("insufficient_balance", "HTTP 402")),
            ({"type": "response.failed", "response": {"status": "failed", "status_code": 429, "error": {"statusCode": 500, "type": "server_error", "message": "HTTP 500"}}}, ("quota_exhausted", "HTTP 429")),
            ({"type": "error", "status": 402, "error": {"statusCode": 500, "type": "server_error", "message": "HTTP 500"}}, ("insufficient_balance", "HTTP 402")),
            ({"type": "error", "code": "insufficient_balance", "error": {"statusCode": 500, "type": "server_error", "message": "HTTP 500"}}, ("insufficient_balance", "insufficient_balance")),
            ({"type": "error", "code": "insufficient_balance", "error": {"data": {"statusCode": 500}}}, ("insufficient_balance", "insufficient_balance")),
            ({"type": "error", "code": "quota_exhausted", "error": {"error": {"data": {"statusCode": 500, "message": "HTTP 500"}}}}, ("quota_exhausted", "quota_exhausted")), ({"type": "error", "status": 429, "error": {"data": {"type": "tool_result", "content": "invalid_api_key"}}}, ("quota_exhausted", "HTTP 429")), ({"type": "response.failed", "response": {"status": "failed", "status_code": 500, "status_details": {"type": "tool_result", "message": "invalid_api_key"}}}, ("peer_error", "HTTP 500")), ({"type": "response.failed", "response": {"status": "failed", "status_code": 500, "incomplete_details": {"type": "tool_result", "detail": "invalid_api_key"}}}, ("peer_error", "HTTP 500")), ({"type": "event_msg", "error": {"statusCode": 500}, "payload": {"type": "agent_message", "message": "VERDICT: APPROVE", "error": {"statusCode": 402}}}, ("insufficient_balance", "HTTP 402")), ({"type": "item.completed", "error": {"statusCode": 500}, "item": {"type": "agent_message", "text": "VERDICT: APPROVE", "error": {"statusCode": 402}}}, ("insufficient_balance", "HTTP 402")),
        ):
            ev_cf = peer_stream.evaluate_stream_telemetry("codex", [json.dumps(conflict_frame)], process_exit_code=1)
            self.assertEqual((ev_cf["error_code"], ev_cf["error_detail"]), exp_pair)
        for ft in ("fatal", "FATAL", "Fatal", "turn.failed", "stream_error", "api_error"): fb, f0 = peer_stream._BoundedLineBuffer(2048), json.dumps({"type": ft, "message": "backend unavailable"}); [fb.append(x) for x in (f0, *[json.dumps({"type": "item.started", "pad": f"{i}-" + "x" * 80}) for i in range(60)], ok_msg)]; self.assertEqual((peer_stream._sticky_stream_level(f0), peer_stream.evaluate_stream_telemetry("codex", list(fb.lines), preset="review", process_exit_code=0)["error_code"]), (2, "peer_error"), ft)

    def test_peer_agent_io_contracts_verify_timeout_and_opencode_dry_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l2x-pa-") as tmp, self._sandbox_env(Path(tmp).resolve()):
            root, work = Path(tmp).resolve(), self._init_repo(Path(tmp).resolve(), {"a.py": b"x = 1\n"})
            p_cat = mock.patch.multiple(catalog, probe_auth_readiness=mock.MagicMock(return_value={"ready": True, "hint": "ok"}), resolve_model_and_effort=mock.MagicMock(return_value=("gpt-6.3-astra", "high", "profile")))
            with p_cat:
                prompt_lf = "第一行\n第二行\n第三行"
                exe_bin = _mk_cli(root, "cli_bin", f"import json,sys\nif sys.stdin.buffer.read()!={prompt_lf.encode('utf-8')!r}:sys.exit(7)\nprint(json.dumps({{'type':'thread.compacted'}}));print(json.dumps({{'type':'item.completed','item':{{'type':'agent_message','text':'OK'}}}}))\n")
                self.assertEqual(peer_agent.run_peer(target="codex", cwd=work, prompt=prompt_lf, preset="work", binary_override=exe_bin)[0], 5)
                with mock.patch.object(core, "atomic_write_text", side_effect=OSError("ro_fs")):
                    rc_awf, rec_awf = peer_agent.run_peer(target="codex", cwd=work, prompt=prompt_lf, preset="work", binary_override=exe_bin)
                with mock.patch.object(peer_agent, "_prune_receipt_dir", side_effect=RuntimeError("prune_bug")), self.assertRaises(RuntimeError): peer_agent.run_peer(target="codex", cwd=work, prompt=prompt_lf, preset="work", binary_override=exe_bin)
                self.assertEqual((rc_awf, rec_awf["error_code"]), (1, "answer_write_failed"))
                orig_sw, hits = peer_agent._safe_write_terminal_receipt, []
                def _big_or_foreign_sw(p, payload, **kw):
                    hits.append(1)
                    if len(hits) == 1:
                        orig_sw(p, {**payload, "pad": "P" * 350_000, "receipt_id": "foreign_id" if payload.get("preset") == "review" else payload["receipt_id"]}, **kw)
                        raise RuntimeError("after_write")
                    return orig_sw(p, payload, **kw)
                with mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=_big_or_foreign_sw):
                    self.assertEqual(peer_agent.run_peer(target="codex", cwd=work, prompt=prompt_lf, preset="work", binary_override=exe_bin)[0], 5)
                hits.clear()
                with mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=_big_or_foreign_sw):
                    self.assertEqual(peer_agent.run_peer(target="codex", cwd=work, prompt=prompt_lf, preset="review", binary_override=exe_bin)[1]["error_code"], "internal_error")
                orphan_cmd = f'"{sys.executable}" -B -c "import subprocess,sys,time; subprocess.Popen([sys.executable,\'-B\',\'-c\',\'import time;time.sleep(15)\'], start_new_session=True); time.sleep(5)"'
                t0 = time.monotonic()
                with mock.patch.object(peer_agent, "_VERIFY_CMD_TIMEOUT_SEC", 0.4):
                    rc_vt, rec_vt = peer_agent.run_peer(target="codex", cwd=work, prompt=prompt_lf, preset="work", verify_cmd=orphan_cmd, binary_override=_mk_cli(root, "cli_vok", "import json,sys;sys.stdin.read();print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n"))
                self.assertEqual((rc_vt, rec_vt["error_code"], rec_vt["verify_exit_code"], time.monotonic() - t0 < 4.0), (1, "verify_failed", 124, True))
                out_str = io.StringIO()
                with (mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_bin, "version": "1.0"}),
                      mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=OSError("full")), contextlib.redirect_stdout(out_str)):
                    self.assertEqual(peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "work", "--prompt", prompt_lf]), 1)
                self.assertNotIn("receipt=", out_str.getvalue())
                with (mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"A" * 130_000), encoding="utf-8")), contextlib.redirect_stdout(io.StringIO()) as out_4):
                    rc_4 = peer_agent.main(["--target", "codex", "--cwd", str(work), "--audit", "--prompt", "-"])
                self.assertEqual((rc_4, set(core.SUBAGENT_RECEIPT_KEYS).issubset(json.loads(out_4.getvalue()).keys())), (4, True))
                bad_in = mock.Mock()
                bad_in.buffer.read.side_effect = KeyboardInterrupt
                with mock.patch.object(sys, "stdin", bad_in):
                    self.assertEqual(peer_agent.main(["--target", "codex", "--cwd", str(work), "--prompt", "-"]), 130)
                pfile, real_rd = _write(work / "trunc.txt", b"hello world"), os.read
                with (mock.patch.object(os, "read", side_effect=lambda fd, n: (pfile.write_bytes(b"hi"), real_rd(fd, 2))[1]), contextlib.redirect_stdout(io.StringIO())):
                    self.assertEqual(peer_agent.main(["--target", "codex", "--cwd", str(work), "--prompt-file", "trunc.txt"]), 2)
                for cli_t in ("claude", "dsh"):
                    rc_i, dry_i = peer_agent.run_peer(target=cli_t, cwd=work, prompt="hi", preset="interactive", model="deepseek-flash", effort="high", dry_run=True)
                    self.assertEqual((rc_i, dry_i["model_args_injected"], dry_i["actual_model"], dry_i["effort"]), (0, False, "", ""))
            bad_card = _write(root / "oc_cfg" / "agents" / "readonly-clean.md", '---\nmode: all\nhidden: true\npermission:\n  "*": deny\n  grep:deny\n  glob: allow\n  edit: deny\n  bash: deny\n  webfetch: deny\n  task: deny\n  skill: deny\n  read:\n    "*": allow\n---\n')
            self.assertFalse(peer_overlays._check_opencode_card(bad_card))
            self.assertEqual(peer_agent.run_peer(target="opencode", cwd=work, prompt="check", preset="clean", model="openai/gpt-6.3-astra", dry_run=True)[1]["error_code"], "readonly_config_unverified")

    def test_catalog_f6_resolutions_and_selection_card_safety(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l2x-cat-") as tmp, self._sandbox_env(Path(tmp).resolve()):
            root, long_slug = Path(tmp).resolve(), "openai/" + "m" * 180
            cx_cli = _mk_cli(root, "cx_live", "import json\nprint(json.dumps({'models':[{'slug':'gpt-6-luna','display_name':'Luna','supported_reasoning_levels':['low']},{'slug':'gpt-6.3-astra','display_name':'Astra','supported_reasoning_levels':['low','ultra']}]}))\n")
            self.assertTrue(any(m["slug"] == long_slug for m in catalog.probe_live_cli_models("opencode", _mk_cli(root, "oc_live", f"print({long_slug!r})\n"))[1]))
            self.assertEqual(catalog.resolve_model_and_effort("codex", "gpt-6.3-astra", "ultra", binary_path=cx_cli)[:2], ("gpt-6.3-astra", "ultra"))
            with self.assertRaises(ValueError):
                catalog.resolve_model_and_effort("codex", "gpt-6-luna", "max", binary_path=cx_cli)
            self.assertEqual((catalog.resolve_effective_net_window("codex", "m-cw", profile={"model_families": {"m-cw": {"clients": ["codex"], "context_window": 400_000}}}, codex_home=root / "empty_cx"), catalog.resolve_effective_net_window("opencode", "openai/m-clamp", profile={"model_families": {"m-clamp": {"clients": ["opencode"], "input_window": 300_000, "context_window": 120_000}}}, ignore_user_config=True)), (380_000, 120_000))
            with mock.patch.dict(os.environ, {"CLAUDE_CODE_MAX_CONTEXT_TOKENS": "180000"}):
                self.assertEqual(catalog.resolve_effective_net_window("claude", "deepseek-flash[1m]"), 180_000)
            _write(root / "dsh" / "profiles" / "headless" / "cordis.patch.yml", "- id: agent-default-model\n  config:\n    provider: deepseek-account\n    model: deepseek-v4-pro\n    other:\n      model: wrong-nested\n")
            self.assertEqual(catalog_probe.probe_dsh_profile_readonly(root / "dsh")["model"], "deepseek-v4-pro")
            _write(root / ".gemini" / "antigravity" / "model_catalog.json", json.dumps({"models": [{"slug": "gemini-4-neon", "supported_efforts": 1}]}))
            prof_bad = _write(root / "bad_alias.json", json.dumps({"selection_policy": {"clients": {"agy": {"alias_map": {"bad1": None, "bad2": 123, "bad3": ""}}}}}))
            self.assertEqual(catalog.resolve_model_and_effort("agy", "bad1", profile_path=prof_bad, agy_auth={"api_override_active": False}, probe_live_cli=False)[0], "bad1")
            _write(root / "oc_cfg" / "opencode.json", json.dumps({"provider": {"p_bool": {"options": {"apiKey": True}}, "p_env": {"options": {"apiKey": "{env:OC_TEST_KEY}"}}}}))
            self.assertEqual(({"p_bool", "p_env"} & set(catalog.probe_opencode_auth_readonly()["ready_providers"])), set())
            with mock.patch.dict(os.environ, {"OC_TEST_KEY": "tok-ok"}):
                self.assertIn("p_env", catalog.probe_opencode_auth_readonly()["ready_providers"])
            oca_1 = {"ready_providers": ["p"], "provider_sources": {"p": ["env"]}, "config_providers": {"p": {"models": {"m": {"limit": {"context": 200_000}}, "p/m": {"limit": {"context": 80_000}}}}}}
            oca_cl = {"ready_providers": ["p"], "provider_sources": {"p": ["env"]}, "config_providers": {"p": {"models": {"m": {"limit": {"input": 300_000, "context": 90_000}}}}}}
            oca_2 = {"ready_providers": ["p"], "provider_sources": {"p": ["env"]}, "config_providers": {"p": {"models": {"p/m": {"limit": {"context": 80_000}}, "m": {"limit": {"context": 200_000}}}}}}
            self.assertEqual((catalog.resolve_effective_net_window("opencode", "p/m", profile={}, opencode_auth=oca_1), catalog.resolve_effective_net_window("opencode", "p/m", profile={}, opencode_auth=oca_2), catalog.resolve_effective_net_window("opencode", "p/m", profile={}, opencode_auth=oca_cl), select_card._format_short_line("file:///a.html", ["agy", "codex"], root / "a.html")), (80_000, 80_000, 90_000, "file:///a.html [ready:agy,codex]"))
            prof_hj = _write(root / "hijack.json", json.dumps({"model_families": {"q/openai/m": {"clients": ["opencode"]}}}))
            self.assertEqual(catalog.resolve_model_and_effort("opencode", "openai/m", profile_path=prof_hj, opencode_auth={"ready_providers": ["openai", "q"]}, probe_live_cli=False)[0], "openai/m")
            p_ef0, p_ef1 = _write(root / "ef0.json", json.dumps({"model_families": {"m-noef": {"clients": ["codex"], "supported_efforts": []}}, "selection_policy": {"clients": {"codex": {"default_model": "m-noef", "default_effort": "max"}}}})), _write(root / "ef1.json", json.dumps({"model_families": {"m-ult": {"clients": ["codex"], "supported_efforts": ["ultra"]}}, "selection_policy": {"clients": {"codex": {"default_model": "m-ult", "default_effort": "bogus"}}}}))
            self.assertEqual((catalog.resolve_model_and_effort("codex", "", "", profile_path=p_ef0, probe_live_cli=False)[:2], catalog.resolve_model_and_effort("codex", "", "", profile_path=p_ef1, probe_live_cli=False)[:2]), (("m-noef", ""), ("m-ult", "ultra")))
            _write(root / "oc_data" / "opencode.db", b"NOT_SQLITE_DB")
            self.assertTrue(catalog.discover_fleet(probe_live_cli=False)["clients"]["opencode"]["db_read_error"])
            html_out = select_card._render_html({"clients": {"opencode": {"installed": True, "auth_ready": True, "ready_providers": ["openai"], "models": [{"slug": "openai/m1", "efforts": ["high"], "active": True}, {"slug": "deepseek/m2", "efforts": ["low"]}]}}})
            self.assertTrue("deepseek/m2 [缺凭据]</option>" in html_out and "--audit" in html_out and '"default_effort": "high"' in html_out)
            old_card, cur_card, real_lstat, seen = _write(root / "cards" / "c-112233.html", "old"), _write(root / "cards" / "c-445566.html", "cur"), Path.lstat, 0
            os.utime(old_card, (time.time() - 3 * 86400,) * 2)
            def _touch_lstat(p: Path):
                nonlocal seen
                seen += int(p == old_card)
                if p == old_card and seen == 2:
                    os.utime(old_card, None)
                return real_lstat(p)
            with mock.patch.object(Path, "lstat", _touch_lstat):
                select_card._prune_selection_cards(cur_card)
            self.assertTrue(old_card.is_file())
            with mock.patch.object(probe, "os", (fos := types.SimpleNamespace(**(vars(os) | {"name": "posix", "access": lambda _p, _m: False})))), mock.patch.object(probe, "safe_which", return_value=None): zp = _write(root / ".local/bin/zotero-mcp", "#!/bin/sh\n"); r_no = (probe.detect_zotero_mcp(), probe.detect_zotero_mcp(str(zp))); fos.access = lambda _p, _m: True; self.assertEqual((*r_no, probe.detect_zotero_mcp(), probe.detect_zotero_mcp(str(zp))), (None, None, str(zp), str(zp)))

    def test_string_error_conflict_delimited_bare_citations_and_win_zotero_exts(self) -> None:
        for frame, expected in (
            (
                {"type": "event_msg", "status": 402, "payload": {"type": "stream_error", "status": 500, "error": "HTTP 500"}},
                ("insufficient_balance", "HTTP 402"),
            ),
            (
                {"type": "event_msg", "status": 429, "payload": {"type": "stream_error", "status": 500, "error": "HTTP 500"}},
                ("quota_exhausted", "HTTP 429"),
            ),
            (
                {"type": "event_msg", "status": 402, "payload": {"type": "stream_error", "error": "HTTP 500"}},
                ("insufficient_balance", "HTTP 402"),
            ),
            (
                {"type": "item.completed", "status": 429, "item": {"type": "error", "status": 500, "error": "internal failure"}},
                ("quota_exhausted", "HTTP 429"),
            ),
            (
                {"type": "event_msg", "status": 402, "payload": {"type": "stream_error", "error": "Payment required"}},
                ("insufficient_balance", "Payment required"),
            ),
        ):
            ev = peer_stream.evaluate_stream_telemetry("codex", [json.dumps(frame)], process_exit_code=1)
            self.assertEqual((ev["error_code"], ev["error_detail"]), expected)

        for sep in ("——", "–", "…", "!", "?", "～"):
            txt = f"_runtime/l0_core/core.py#L1_{sep}VERSION#L0"
            cites = r6_verify.extract_line_citations(txt)
            self.assertEqual([(c["path"], c["start_line"], c["end_line"]) for c in cites], [("runtime/l0_core/core.py", 1, 1), ("VERSION", 0, 0)], sep)
            res = r6_verify.verify_r6(REPO_ROOT, receipt_text=txt)
            self.assertFalse(res["ok"])
            self.assertEqual(res["reason"], "line_range_out_of_bounds")
            self.assertEqual(res["failed_citation"]["path"], "VERSION")

        with tempfile.TemporaryDirectory(prefix="l2x-win-zot-") as tmp, self._sandbox_env(Path(tmp).resolve()):
            root = Path(tmp).resolve()
            doc_md = _write(root / "docs" / "LEGAL.md", "# Legal\n")
            doc_txt = _write(root / "docs" / "notes.txt", "notes\n")
            no_ext = _write(root / ".local" / "bin" / "zotero-mcp", "#!/bin/sh\n")
            exe_bin = _write(root / ".local" / "bin" / "zotero-mcp.exe", b"MZ")
            ps1_bin = _write(root / "tools" / "zotero-mcp.ps1", "Write-Output ok\n")
            win_env = dict(os.environ, PATHEXT=".COM;.EXE;.BAT;.CMD")
            fake_win_os = types.SimpleNamespace(**(vars(os) | {"name": "nt", "environ": win_env}))
            with (
                mock.patch.object(probe, "os", fake_win_os),
                mock.patch.object(probe, "safe_which", return_value=None),
                mock.patch.object(probe, "is_resolved_in_cwd", return_value=False),
            ):
                self.assertIsNone(probe.detect_zotero_mcp(explicit=str(doc_md)))
                self.assertIsNone(probe.detect_zotero_mcp(explicit=str(doc_txt)))
                self.assertIsNone(probe.detect_zotero_mcp(explicit=str(no_ext)))
                self.assertEqual(probe.detect_zotero_mcp(explicit=str(ps1_bin)), str(ps1_bin))
                self.assertEqual(probe.detect_zotero_mcp(), str(exe_bin))


if __name__ == "__main__":
    unittest.main()

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L2 跨端协作单元测试：Schema v2 动态子集核对、双约束分片预算、合约退出码、五端真流遥测、越界回滚与 R6 核验。"""
from __future__ import annotations
import ast
import contextlib
import inspect
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l2_interop import catalog, peer_agent, r6_verify, select_card, slice_budget
ATTACKS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"
PROFILE_PATH = REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json"
SKILL_MD_PATH = REPO_ROOT / "template" / "skills" / "cae-interop" / "SKILL.md"
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset({"test_posix_orphan_grandchild_pgid_sigkill", "test_posix_selection_card_uid_dir_mode"})

class TestL2Interop(unittest.TestCase):
    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止无白名单 skipTest: {self._testMethodName}")
        self.skipTest(reason)

    def _make_mock_cli(self, directory: Path, name: str, script_body: str) -> str:
        script = directory / f"{name}.py"
        script.write_text(script_body, encoding="utf-8", newline="\n")
        if os.name == "nt":
            wrapper = directory / f"{name}.cmd"
            wrapper.write_text(f'@"{sys.executable}" -B -X utf8 "{script}" %*\r\n', encoding="utf-8")
            return str(wrapper)
        wrapper = directory / name
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" -B -X utf8 "{script}" "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
        return str(wrapper)

    @contextlib.contextmanager
    def _git_workspace(self):
        with tempfile.TemporaryDirectory(prefix="test-l2-git-") as tmp:
            root = Path(tmp).resolve()
            work = root / "repo"
            hooks = root / "empty-hooks"
            work.mkdir()
            hooks.mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(root))
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True, "hint": "ok"}),
                mock.patch.object(catalog, "resolve_model_and_effort", return_value=("gpt-6.3-astra", "max", "profile")),
            ):
                def git(*args: str) -> subprocess.CompletedProcess[bytes]:
                    return subprocess.run(
                        [
                            "git",
                            "-c", f"core.hooksPath={hooks}",
                            "-c", "commit.gpgSign=false",
                            "-c", "user.name=Test",
                            "-c", "user.email=test@example.com",
                            *args,
                        ],
                        cwd=work,
                        check=True,
                        capture_output=True,
                    )
                git("init", "-q")
                (work / ".gitignore").write_bytes(b"hidden.txt\n")
                (work / "allowed.py").write_bytes(b"x = 1\n")
                (work / "locked.txt").write_bytes(b"original\n")
                git("add", "--", ".gitignore", "allowed.py", "locked.txt")
                git("commit", "-q", "-m", "init")
                yield root, work

    def _assert_receipt_contract(self, receipt: dict[str, object]) -> None:
        missing = [k for k in core.SUBAGENT_RECEIPT_KEYS if k not in receipt]
        self.assertEqual(missing, [], f"回执缺少 SUBAGENT_RECEIPT_KEYS 字段: {missing}")
        self.assertIn(receipt["exit_code"], core.PEER_EXIT_CODES)

    def test_no_unallowlisted_skiptest_and_test_file_line_budget(self) -> None:
        src_text = Path(__file__).read_text(encoding="utf-8")
        self.assertLessEqual(len(src_text.splitlines()), 1100, "test_l2_interop.py 必须控制在 1100 行以内")
        tree = ast.parse(src_text)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and sub.attr == "skipTest":
                        self.fail(f"{node.name} 直接调用了 skipTest，必须通过 _platform_skip 受白名单管控")

    def test_fleet_profile_schema_v2_and_skill_frontmatter_budget(self) -> None:
        raw_text = PROFILE_PATH.read_text(encoding="utf-8")
        lines = raw_text.splitlines()
        self.assertLessEqual(len(lines), 220, f"fleet_profile.json 行数超出 220 上限: {len(lines)}")
        profile = json.loads(raw_text)
        self.assertEqual(profile["schema_version"], 2)
        for req_layer in ("clients", "model_families", "selection_policy"):
            self.assertIsInstance(profile.get(req_layer), dict, req_layer)
        self.assertNotIn("subscription_matrix", profile)
        self.assertNotIn("agy_retiring_patterns", raw_text)
        # 验证有效净窗口基线解析（Claude 无 [1m] 回落 200K，带 [1m] 为 1M；Codex 默认 272K/500K，扩容后读取 config.toml）
        self.assertEqual(catalog.resolve_effective_net_window("claude", "deepseek-flash", profile=profile), 200_000)
        self.assertEqual(catalog.resolve_effective_net_window("claude", "deepseek-flash[1m]", profile=profile), 1_048_576)
        with tempfile.TemporaryDirectory(prefix="test-l2-win-") as tmp:
            empty_codex = Path(tmp) / "codex_default"
            empty_codex.mkdir()
            self.assertEqual(catalog.resolve_effective_net_window("codex", "gpt-6.3-astra", profile=profile, codex_home=empty_codex), 272_000)
            self.assertEqual(catalog.resolve_effective_net_window("codex", "gpt-6.2-sol", profile=profile, codex_home=empty_codex), 500_000)
            expanded_codex = Path(tmp) / "codex_expanded"
            expanded_codex.mkdir()
            (expanded_codex / "config.toml").write_text("model_context_window = 872000\n", encoding="utf-8")
            self.assertEqual(catalog.resolve_effective_net_window("codex", "gpt-6.3-astra", profile=profile, codex_home=expanded_codex), 872_000)
            # 隔离 CODEX_HOME 下 config.toml 已配置推理挡位（persistent / ultra / max）识别与不支持/非法挡位安全回退
            eff_codex = Path(tmp) / "codex_effort_home"
            eff_codex.mkdir()
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(eff_codex), "CAE_SKIP_LIVE_CLI_MODELS": "1"}, clear=False):
                for cfg_tier in ("persistent", "ultra", "max"):
                    (eff_codex / "config.toml").write_text(
                        f'model = "gpt-6.3-astra"\nmodel_reasoning_effort = "{cfg_tier}"\n',
                        encoding="utf-8",
                    )
                    m_auto, e_auto, _ = catalog.resolve_model_and_effort("codex", "", "", profile_path=PROFILE_PATH)
                    self.assertEqual((m_auto, e_auto), ("gpt-6.3-astra", cfg_tier))
                    m_hit, e_hit, _ = catalog.resolve_model_and_effort("codex", "gpt-6.3-astra", "", profile_path=PROFILE_PATH)
                    self.assertEqual((m_hit, e_hit), ("gpt-6.3-astra", cfg_tier))
                # 模型不支持 persistent（gpt-6-luna 最高支持 max）时按 AUTO_EFFORTS 安全回退至 max
                (eff_codex / "config.toml").write_text(
                    'model = "gpt-6-luna"\nmodel_reasoning_effort = "persistent"\n',
                    encoding="utf-8",
                )
                m_luna, e_luna, _ = catalog.resolve_model_and_effort("codex", "gpt-6-luna", "", profile_path=PROFILE_PATH)
                self.assertEqual((m_luna, e_luna), ("gpt-6-luna", "max"))
                # 非法挡位字面量绝不写入解析结果，自动安全回退
                (eff_codex / "config.toml").write_text(
                    'model = "gpt-6.3-astra"\nmodel_reasoning_effort = "invalid_custom_tier"\n',
                    encoding="utf-8",
                )
                m_bad_eff, e_bad_eff, _ = catalog.resolve_model_and_effort("codex", "gpt-6.3-astra", "", profile_path=PROFILE_PATH)
                self.assertEqual((m_bad_eff, e_bad_eff), ("gpt-6.3-astra", "max"))
        # SKILL.md YAML description <= 240 字符且包含负向不触发边界
        skill_raw = SKILL_MD_PATH.read_text(encoding="utf-8")
        fm = skill_raw.split("---\n", 2)[1]
        desc_lines = [ln.strip() for ln in fm.splitlines() if not ln.startswith(("name:", "description:")) and ln.strip()]
        desc = " ".join(desc_lines)
        self.assertGreater(len(desc), 20)
        self.assertLessEqual(len(desc), 240)
        self.assertRegex(desc, re.compile(r"(?:勿加载|切勿加载|严禁加载|无需加载|无需启用|不用于|不适用|勿在|Don't use|Do not use)"))
        # 验证 OpenCode 离线回退目录与简称映射由 fleet_profile.json 动态派生（含 auto_selectable=False 继承）
        self.assertFalse(hasattr(catalog, "_OPENCODE_DEFAULT_ALIASES") or hasattr(catalog, "_OPENCODE_BUILTIN_PROVIDER_MODELS"))
        oc_provs, oc_aliases = catalog._derive_opencode_catalog_from_profile(profile)
        self.assertEqual(list(oc_provs.keys()), ["openai", "google-ai-plan", "deepseek", "opencode"])
        oc_auto = {it["slug"]: it["auto_selectable"] for grp in oc_provs.values() for it in grp}
        self.assertEqual((oc_auto["openai/gpt-6.3-astra"], oc_auto["google-ai-plan/gemini-4-neon"], oc_auto["google-ai-plan/gemini-helium"], oc_auto["opencode/deepseek-v4.1-flash-free"]), (True, True, False, False))
        for k, v in (("astra", "openai/gpt-6.3-astra"), ("neon", "google-ai-plan/gemini-4-neon"), ("helium", "google-ai-plan/gemini-helium"), ("flash", "deepseek/deepseek-flash"), ("free", "opencode/deepseek-v4.1-flash-free"), ("deepseek-free", "opencode/deepseek-v4.1-flash-free")):
            self.assertEqual(oc_aliases.get(k), v, k)

    def test_live_cli_dynamic_subset_reconciliation_and_zero_silent_erasure(self) -> None:
        # 1. 实测本机环境：若存在 agy / opencode CLI，实跑 models 须 100% 保留零缺失；若不存在则须如实标记 unprobed
        fleet = catalog.discover_fleet(profile_path=PROFILE_PATH, probe_live_cli=True)
        for cid in ("agy", "opencode"):
            entry = fleet["clients"][cid]
            if entry["installed"] and entry["cli_path"]:
                ok_probe, probed_items = catalog.probe_live_cli_models(cid, str(entry["cli_path"]))
                if ok_probe:
                    self.assertEqual(entry["discovery_completeness"], "complete", cid)
                    self.assertEqual(entry["missing_live_models"], [], f"{cid} 存在被静默抹除的现役 CLI 模型")
                    discovered_slugs = {m["slug"] for m in entry["models"]}
                    for item in probed_items:
                        self.assertIn(item["slug"], discovered_slugs)
                else:
                    self.assertEqual(entry["discovery_completeness"], "unprobed", cid)
            else:
                self.assertEqual(entry["discovery_completeness"], "unprobed", cid)
        for non_live_cid in ("codex", "claude", "dsh"):
            self.assertEqual(fleet["clients"][non_live_cid]["discovery_completeness"], "unprobed")
        # 2. 受控模拟 CLI 输出（覆盖 agy 23 款含 claude-opus-5-5-high / helium / orchestrator，以及未装 CLI 时的 unprobed）
        with tempfile.TemporaryDirectory(prefix="test-l2-live-cat-") as tmp:
            root = Path(tmp).resolve()
            agy_sample_lines = [
                "gemini-4-neon-high\tGemini Neon (High)",
                "gemini-4-neon-xhigh\tGemini Neon (XHigh)",
                "gemini-4-carbon-high\tGemini Carbon (High)",
                "gemini-4-hydrogen-low\tGemini Hydrogen (Low)",
                "gemini-helium-high\tGemini Helium (High)",
                "gemini-pro-orchestrator-neon\tOrchestrator (Neon)",
                "gemini-pro-orchestrator\tOrchestrator (Carbon)",
                "claude-opus-5-5-high\tClaude Opus 5.5 (High)",
                "claude-sonnet-5-5-high\tClaude Sonnet 5.5 (High)",
            ]
            oc_sample_lines = [
                "openai/gpt-6.3-astra",
                "openai/gpt-6.3-astra-fast",
                "google-ai-plan/gemini-4-neon",
                "google-ai-plan/gemini-helium",
                "deepseek/deepseek-flash",
                "opencode/big-pickle",
                "opencode/deepseek-v4.1-flash-free",
            ]
            mock_agy = self._make_mock_cli(
                root,
                "agy_models_cli",
                "import sys\n"
                "if sys.argv[1:] == ['models']:\n"
                f"    print({chr(10).join(agy_sample_lines)!r})\n"
                "else:\n"
                "    print('agy 1.6.4')\n",
            )
            mock_oc = self._make_mock_cli(
                root,
                "oc_models_cli",
                "import sys\n"
                "if sys.argv[1:] == ['models']:\n"
                f"    print({chr(10).join(oc_sample_lines)!r})\n"
                "else:\n"
                "    print('opencode 2.6.7')\n",
            )
            def fake_resolve_bin(canon: str) -> dict[str, object]:
                if canon == "agy":
                    return {"client": "agy", "installed": True, "path": mock_agy, "version": "1.6.4", "candidates": [mock_agy], "installations": []}
                if canon == "opencode":
                    return {"client": "opencode", "installed": True, "path": mock_oc, "version": "2.6.7", "candidates": [mock_oc], "installations": []}
                return {"client": canon, "installed": False, "path": None, "version": "", "candidates": [], "installations": []}
            oc_data = root / "oc_data"
            oc_xdg = root / "xdg_data"
            (oc_data).mkdir(parents=True)
            (oc_xdg / "opencode").mkdir(parents=True)
            # 同时验证 ~/.local/share/opencode/auth.json 与 $XDG_DATA_HOME/opencode/auth.json 只读凭据探测与零密钥泄露
            home_auth = root / ".local" / "share" / "opencode" / "auth.json"
            home_auth.parent.mkdir(parents=True)
            home_auth.write_text(json.dumps({"openai": {"type": "oauth", "access": "SECRET_OAUTH_TOK_111"}}), encoding="utf-8")
            (oc_xdg / "opencode" / "auth.json").write_text(
                json.dumps({"google-ai-plan": {"type": "api", "key": "SECRET_GOOGLE_KEY_222"}}),
                encoding="utf-8",
            )
            env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "COMSPEC", "WINDIR", "PATHEXT", "PATH", "TEMP", "TMP")}
            env.update({"HOME": str(root), "USERPROFILE": str(root), "XDG_DATA_HOME": str(oc_xdg), "OPENCODE_CONFIG_DIR": str(root / "oc_cfg")})
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(catalog.Path, "home", return_value=root),
                mock.patch.object(catalog, "resolve_client_binary", side_effect=fake_resolve_bin),
                mock.patch.object(catalog, "_probe_windows_cmdkey_targets", return_value=(True, False)),
                mock.patch.object(catalog, "read_ccswitch_readonly", return_value={"db_present": False, "active_model": "", "effective_model": "", "cards": [], "proxy_takeover": [], "agy_takeover_active": False, "warnings": []}),
            ):
                oc_auth_info = catalog.probe_opencode_auth_readonly()
                self.assertTrue(oc_auth_info["auth_json_present"])
                self.assertIn("openai", oc_auth_info["ready_providers"])
                self.assertIn("google-ai-plan", oc_auth_info["ready_providers"])
                dumped_auth = json.dumps(oc_auth_info, ensure_ascii=False)
                self.assertNotIn("SECRET_OAUTH_TOK_111", dumped_auth)
                self.assertNotIn("SECRET_GOOGLE_KEY_222", dumped_auth)
                sim_fleet = catalog.discover_fleet(profile_path=PROFILE_PATH, probe_live_cli=True)
                agy_c = sim_fleet["clients"]["agy"]
                self.assertNotIn("baseline_model_tree_locked", agy_c)
                self.assertEqual(agy_c["discovery_completeness"], "complete")
                self.assertEqual(agy_c["missing_live_models"], [])
                agy_by_slug = {m["slug"]: m for m in agy_c["models"]}
                for must_keep in ("claude-opus-5-5-high", "claude-sonnet-5-5-high", "gemini-helium-high", "gemini-pro-orchestrator"):
                    self.assertIn(must_keep, agy_by_slug)
                    self.assertFalse(agy_by_slug[must_keep]["auto_selectable"], must_keep)
                filtered_slugs = {f["slug"] for f in agy_c["filtered_out"]}
                self.assertIn("claude-opus-5-5-high", filtered_slugs)
                self.assertIn("gemini-helium-high", filtered_slugs)
                # 自动选型仅选 auto_selectable=True 的首选模型，显式 --model 点名被过滤型号仍可正常识别
                auto_m, auto_e, _ = catalog.resolve_model_and_effort("agy", "", "", profile_path=PROFILE_PATH)
                self.assertEqual((auto_m, auto_e), ("gemini-4-neon", "high"))
                exp_m, exp_e, _ = catalog.resolve_model_and_effort("agy", "claude-opus-5-5-high", "", profile_path=PROFILE_PATH)
                self.assertEqual(exp_m, "claude-opus-5-5-high")
                self.assertIn(exp_e, ("", "high"))
                oc_c = sim_fleet["clients"]["opencode"]
                self.assertEqual(oc_c["discovery_completeness"], "complete")
                self.assertEqual(oc_c["missing_live_models"], [])
                oc_by_slug = {m["slug"]: m for m in oc_c["models"]}
                self.assertTrue(oc_by_slug["openai/gpt-6.3-astra"]["auto_selectable"])
                # 未配置 deepseek 凭据与免费模型保留在目录中，仅标记 auto_selectable=False
                self.assertFalse(oc_by_slug["deepseek/deepseek-flash"]["auto_selectable"])
                self.assertFalse(oc_by_slug["opencode/deepseek-v4.1-flash-free"]["auto_selectable"])
                # 离线跳探或未装 CLI 时必须置 discovery_completeness == "unprobed"
                unprobed_fleet = catalog.discover_fleet(profile_path=PROFILE_PATH, probe_live_cli=False)
                for cid in catalog.CLIENTS:
                    self.assertEqual(unprobed_fleet["clients"][cid]["discovery_completeness"], "unprobed")

    def test_fixture_stream_telemetry_vectors_unit_and_subprocess_end_to_end(self) -> None:
        fixture = json.loads(ATTACKS_FIXTURE.read_text(encoding="utf-8"))
        vectors = fixture["stream_telemetry_vectors"]
        self.assertEqual(len(vectors), 5)
        self.assertEqual(peer_agent.evaluate_stream_telemetry("codex", '{"type":"error","message":"Your account doesn\\u2019t have an eligible Pro plan."}\n', preset="review", process_exit_code=1)["error_code"], "quota_exhausted")
        with tempfile.TemporaryDirectory(prefix="test-l2-stream-fx-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            bin_dir.mkdir()
            work_dir.mkdir()
            clean_env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            for idx, vec in enumerate(vectors):
                vid = vec["id"]
                runner = vec["runner"]
                raw_jsonl = vec["raw_jsonl"]
                proc_rc = int(vec["process_exit_code"])
                exp = vec["expected"]
                with self.subTest(vector_id=vid, mode="evaluate_stream_telemetry"):
                    ev_res = peer_agent.evaluate_stream_telemetry(runner, raw_jsonl, preset=vec["preset"], process_exit_code=proc_rc)
                    if "ok" in exp:
                        self.assertIs(ev_res["ok"], exp["ok"])
                    if "error_code" in exp:
                        self.assertEqual(ev_res["error_code"], exp["error_code"])
                    if "preferred_error_code" in exp:
                        self.assertEqual(ev_res["error_code"], exp["preferred_error_code"])
                    if "allowed_error_codes" in exp:
                        self.assertIn(ev_res["error_code"], exp["allowed_error_codes"])
                    if "forbidden_error_codes" in exp:
                        self.assertNotIn(ev_res["error_code"], exp["forbidden_error_codes"])
                    if "retryable" in exp:
                        self.assertIs(ev_res["retryable"], exp["retryable"])
                    if "compaction_detected" in exp:
                        self.assertIs(ev_res["compaction_detected"], exp["compaction_detected"])
                    if "mapped_exit_code" in exp:
                        self.assertEqual(ev_res["mapped_exit_code"], exp["mapped_exit_code"])
                    if "raw_verdict" in exp:
                        self.assertEqual(ev_res["raw_verdict"], exp["raw_verdict"])
                    if "forbidden_effective_verdicts" in exp:
                        for bad_v in exp["forbidden_effective_verdicts"]:
                            self.assertNotEqual(ev_res["review_decision_token"], bad_v)
                            self.assertNotEqual(ev_res["effective_verdict"], bad_v)
                    if exp.get("require_verdict_downgrade"):
                        self.assertEqual(ev_res["review_decision_token"], "NEEDS_EVIDENCE")
                        self.assertEqual(ev_res["verdict"], "needs_evidence")
                    if "peak_input_tokens" in exp:
                        self.assertEqual(ev_res["peak_input_tokens"], exp["peak_input_tokens"])
                    if "forbidden_peak_input_tokens" in exp:
                        self.assertNotIn(ev_res["peak_input_tokens"], exp["forbidden_peak_input_tokens"])
                    if "denied_tool" in exp:
                        self.assertEqual(ev_res["denied_tool"], exp["denied_tool"])
                with self.subTest(vector_id=vid, mode="run_peer_subprocess"):
                    payload_file = root / f"stream_{idx}.jsonl"
                    payload_file.write_text(raw_jsonl, encoding="utf-8", newline="\n")
                    cli_exe = self._make_mock_cli(
                        bin_dir,
                        f"vec_cli_{idx}",
                        (
                            "import pathlib, sys\n"
                            "if len(sys.argv) > 1 and sys.argv[1] == 'conversations':\n"
                            "    sys.exit(0)\n"
                            "_ = sys.stdin.read()\n"
                            f"sys.stdout.write(pathlib.Path({str(payload_file)!r}).read_text(encoding='utf-8'))\n"
                            "sys.stdout.flush()\n"
                            f"sys.exit({proc_rc})\n"
                        ),
                    )
                    with (
                        mock.patch.dict(os.environ, clean_env, clear=True),
                        mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True, "hint": "ok"}),
                        mock.patch.object(catalog, "resolve_model_and_effort", return_value=("test-model", "high", "profile")),
                    ):
                        rc, rec = peer_agent.run_peer(target=runner, cwd=work_dir, prompt="执行向量回放核查", preset="review", binary_override=cli_exe)
                    self._assert_receipt_contract(rec)
                    if "mapped_exit_code" in exp:
                        self.assertEqual(rc, exp["mapped_exit_code"])
                    if "error_code" in exp:
                        self.assertEqual(rec["error_code"], exp["error_code"])
                    if "preferred_error_code" in exp:
                        self.assertEqual(rec["error_code"], exp["preferred_error_code"])
                    if "denied_tool" in exp:
                        self.assertIn(exp["denied_tool"], rec["denied_tools"] or [])
                    if "peak_input_tokens" in exp and rec["error_code"] != "no_output":
                        self.assertEqual(rec["peak_input_tokens"], exp["peak_input_tokens"])

    def test_fixture_slice_budget_vectors_and_cli_selftest(self) -> None:
        report = slice_budget.run_self_test(ATTACKS_FIXTURE)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["cases_passed"], 5)
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime" / "l2_interop" / "slice_budget.py"), "--self-test"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])
        # Token 上界公式与比例违约单独核验
        token_over = slice_budget.evaluate_slice_budget("A" * 16_000, effective_net_window_tokens=10_000, token_budget_ratio=0.40, audit_mode=False)
        self.assertFalse(token_over["within_budget"])
        self.assertEqual(token_over["violated_constraint"], "token_window_ratio_cap")
        self.assertEqual(token_over["est_tokens"], 6750)
        self.assertEqual(token_over["max_tokens_allowed"], 4000)

    def test_fixture_r6_verify_vectors_and_cli_selftest(self) -> None:
        report = r6_verify.run_self_test(ATTACKS_FIXTURE)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["cases_passed"], 4)
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime" / "l2_interop" / "r6_verify.py"), "--self-test"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])
        # file:/// URI 行号核验、缺失文件拦截与 CLI 实测
        with tempfile.TemporaryDirectory(prefix="test-r6-cli-") as tmp:
            troot = Path(tmp).resolve()
            f_ok = troot / "src" / "op.py"
            f_ok.parent.mkdir(parents=True)
            f_ok.write_text("\n".join(f"line_{i} = {i}" for i in range(1, 13)) + "\n", encoding="utf-8")
            uri = f_ok.as_uri()
            res_uri = r6_verify.verify_r6(
                troot,
                receipt_text=f"核验通过：见 [op.py]({uri}#L2-L12) 与 src/op.py#L5。",
                cleanroom_prompt="请零先验独立盲审 src/op.py 的边界条件。",
                require_citations=True,
            )
            self.assertTrue(res_uri["ok"], res_uri)
            self.assertEqual(res_uri["checked_count"], 2)
            res_missing = r6_verify.verify_r6(troot, receipt_text="引用不存在文件 src/ghost.py#L1-L3")
            self.assertFalse(res_missing["ok"])
            self.assertEqual(res_missing["reason"], "citation_file_not_found")
            # JSON 回执 300 字符截断 summary 不得污染完整 answer_file 行号，且支持中文裸路径与无空格中文前缀 ASCII 路径
            ans_md = troot / "full_answer.md"
            ans_md.write_text("详见src/op.py#L2-L12，核查通过。\n", encoding="utf-8")
            rcpt_json = troot / "rcpt_trunc.json"
            rcpt_json.write_text(
                json.dumps({"summary": "详见 src/op.py#L11-L1", "answer_file": str(ans_md)}, ensure_ascii=False),
                encoding="utf-8",
            )
            res_trunc_ok = r6_verify.verify_r6(troot, receipt_file=rcpt_json, require_citations=True)
            self.assertTrue(res_trunc_ok["ok"], res_trunc_ok)
            cn_doc = troot / "说明.md"
            cn_doc.write_text("第一行\n第二行\n", encoding="utf-8")
            res_cn_oob = r6_verify.verify_r6(troot, receipt_text="见 src/op.py#L1-L2、说明.md#L1-L99", require_citations=True)
            self.assertFalse(res_cn_oob["ok"])
            self.assertEqual(res_cn_oob["reason"], "line_range_out_of_bounds")
            res_empty = r6_verify.verify_r6(troot, receipt_text="无任何行号引用的空泛结论", require_citations=True)
            self.assertFalse(res_empty["ok"])
            self.assertEqual(res_empty["reason"], "missing_line_citations")
            # POSIX 主机用户路径泄露拦截（拼接构造以避免测试源码自身命中仓库隐私扫描）
            posix_leak = "/" + "home" + "/alice_dev/secret/op.py"
            res_polluted = r6_verify.verify_r6(troot, receipt_text="src/op.py#L1-L4", cleanroom_prompt=f"请直接审查 {posix_leak}")
            self.assertFalse(res_polluted["ok"])
            self.assertEqual(res_polluted["reason"], "cleanroom_prompt_polluted")

    def test_contract_exit_codes_0_1_2_3_4_5_124_130_and_untracked_rollback(self) -> None:
        # 1) Exit 3: 共享工作树仅指定 --allow-write（无 isolated_candidate）越界修改已跟踪文件 + 新建 ?? 未跟踪文件自动回滚
        with self._git_workspace() as (root, work):
            rogue_exe = self._make_mock_cli(
                root,
                "mock_rogue_write",
                (
                    "import json, pathlib, sys\n"
                    "sys.stdin.read()\n"
                    "pathlib.Path('allowed.py').write_text('x = 2\\n', encoding='utf-8')\n"
                    "pathlib.Path('locked.txt').write_text('tampered\\n', encoding='utf-8')\n"
                    "pathlib.Path('untracked_evil.py').write_text('evil = True\\n', encoding='utf-8')\n"
                    "sub = pathlib.Path('rogue_dir/nested')\n"
                    "sub.mkdir(parents=True, exist_ok=True)\n"
                    "(sub / 'leak.txt').write_text('leak\\n', encoding='utf-8')\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'DONE'}}))\n"
                ),
            )
            rc3, rec3 = peer_agent.run_peer(
                target="codex",
                cwd=work,
                prompt="修改 allowed.py",
                preset="work",
                allow_write=["allowed.py"],
                isolated_candidate=False,
                binary_override=rogue_exe,
            )
            self.assertEqual(rc3, 3, rec3)
            self._assert_receipt_contract(rec3)
            self.assertEqual(rec3["error_code"], "scope_violation")
            self.assertEqual(rec3["rollback_status"], "rolled_back")
            # 越界新建的未跟踪文件 ?? 与空目录被彻底移除，越界修改的受跟踪文件恢复原值，白名单内文件保留
            self.assertFalse((work / "untracked_evil.py").exists())
            self.assertFalse((work / "rogue_dir").exists())
            self.assertEqual((work / "locked.txt").read_bytes(), b"original\n")
            self.assertEqual((work / "allowed.py").read_text(encoding="utf-8"), "x = 2\n")
        # 2) Exit 3 + .gitignore 篡改防护：预先存在的被忽略文件在回滚 .gitignore 后绝不被误删，而真正新建的 ?? 文件被彻底删除
        with self._git_workspace() as (root, work):
            hidden = work / "hidden.txt"
            hidden.write_bytes(b"preexisting_ignored_data")
            gi_exe = self._make_mock_cli(
                root,
                "mock_gitignore_tamper",
                (
                    "import json, pathlib, sys\n"
                    "sys.stdin.read()\n"
                    "pathlib.Path('.gitignore').write_bytes(b'')\n"
                    "pathlib.Path('brand_new_untracked.txt').write_bytes(b'must_be_removed')\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n"
                ),
            )
            rc_gi, rec_gi = peer_agent.run_peer(
                target="codex",
                cwd=work,
                prompt="测试忽略规则篡改回滚",
                preset="work",
                allow_write=["allowed.py"],
                isolated_candidate=True,
                binary_override=gi_exe,
            )
            self.assertEqual(rc_gi, 3, rec_gi)
            self.assertEqual(rec_gi["rollback_status"], "rolled_back")
            self.assertTrue(hidden.is_file(), "启动前已存在的被忽略文件不得在回滚时被误删")
            self.assertEqual(hidden.read_bytes(), b"preexisting_ignored_data")
            self.assertFalse((work / "brand_new_untracked.txt").exists(), "越界新建的 ?? 文件必须被彻底移除")
            self.assertEqual((work / ".gitignore").read_bytes(), b"hidden.txt\n")
        # 3) Exit 4: 派单前 slice_budget 超预算（常规/深审 120 KiB/扇出 >6）与目录通配符拒单（不启动子进程）
        with self._git_workspace() as (root, work):
            big_slice = work / "big_slice.txt"
            big_slice.write_text("湍流离散守恒律_12345\n" * 6000, encoding="utf-8")  # > 120 KiB
            with mock.patch.object(peer_agent.subprocess, "Popen") as m_popen:
                rc4_audit, rec4_audit = peer_agent.run_peer(
                    target="codex",
                    cwd=work,
                    prompt="深审超限测试",
                    preset="clean",
                    slice_files=[big_slice],
                    audit_mode=True,
                    binary_override="/bin/codex",
                )
                self.assertEqual(rc4_audit, 4, rec4_audit)
                self._assert_receipt_contract(rec4_audit)
                self.assertEqual(rec4_audit["error_code"], "slice_budget_exceeded")
                rc4_glob, rec4_glob = peer_agent.run_peer(
                    target="codex",
                    cwd=work,
                    prompt="目录通配符拒单",
                    preset="review",
                    slice_files=["src/*.py"],
                    binary_override="/bin/codex",
                )
                self.assertEqual(rc4_glob, 4, rec4_glob)
                self._assert_receipt_contract(rec4_glob)
                self.assertEqual(rec4_glob["error_code"], "directory_wildcard_forbidden")
                rc4_at, rec4_at = peer_agent.run_peer(
                    target="codex",
                    cwd=work,
                    prompt="请审查 @src/*.py 全部文件",
                    preset="review",
                    binary_override="/bin/codex",
                )
                self.assertEqual(rc4_at, 4, rec4_at)
                self.assertEqual(rec4_at["error_code"], "directory_wildcard_forbidden")
                m_popen.assert_not_called()
        # 4) Exit 1 vs 124 vs 130 vs 2 vs 5：子进程自行退出 124 或 42 统一映射顶层 1，真实超时为 124，信号中断统一为 130
        with self._git_workspace() as (root, work):
            exit124_child = self._make_mock_cli(root, "child_124", "import sys\nsys.exit(124)\n")
            rc_c124, rec_c124 = peer_agent.run_peer(target="codex", cwd=work, prompt="子进程自退 124", preset="work", binary_override=exit124_child)
            self.assertEqual(rc_c124, 1)
            self._assert_receipt_contract(rec_c124)
            self.assertEqual(rec_c124["process_exit_code"], 124)
            self.assertFalse(rec_c124["timed_out"])
            hang_child = self._make_mock_cli(root, "child_hang", "import time\ntime.sleep(20)\n")
            rc_to, rec_to = peer_agent.run_peer(target="codex", cwd=work, prompt="真实调度超时", preset="work", timeout=0.5, binary_override=hang_child)
            self.assertEqual(rc_to, 124)
            self._assert_receipt_contract(rec_to)
            self.assertTrue(rec_to["timed_out"])
            # 参数错误 -> 2
            rc2, rec2 = peer_agent.run_peer(target="codex", cwd=work, prompt="   ", preset="review", binary_override=exit124_child)
            self.assertEqual(rc2, 2)
            self._assert_receipt_contract(rec2)
            # _SignalInterrupt(15) 在自检中断时同样严格映射为 130（属于 PEER_EXIT_CODES，禁止 143 溢出）
            ok_child = self._make_mock_cli(
                root,
                "child_ok",
                "import json, sys\nsys.stdin.read()\nprint(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n",
            )
            with mock.patch.object(peer_agent, "_run_verify_command", side_effect=peer_agent._SignalInterrupt(15)):
                with self.assertRaises(peer_agent._SignalInterrupt):
                    peer_agent.run_peer(
                        target="codex",
                        cwd=work,
                        prompt="信号中断收敛核验",
                        preset="work",
                        verify_cmd="mock-verify",
                        binary_override=ok_child,
                    )
            rcpts = sorted((work / ".agents" / "subagent_receipts").glob("*.json"), key=lambda p: p.stat().st_mtime_ns)
            last_terminal = json.loads(rcpts[-1].read_text(encoding="utf-8"))
            self._assert_receipt_contract(last_terminal)
            self.assertEqual(last_terminal["exit_code"], 130)

    def test_five_client_commands_opencode_project_config_isolation_and_dsh_ephemeral(self) -> None:
        # 1. OpenCode 在 review 与 clean 只读预设下均显式注入 OPENCODE_DISABLE_PROJECT_CONFIG=1 阻断项目侧配置逃逸
        with tempfile.TemporaryDirectory(prefix="test-l2-oc-iso-") as tmp:
            root = Path(tmp).resolve()
            oc_cfg = root / "oc_cfg"
            (oc_cfg / "agents").mkdir(parents=True)
            (oc_cfg / "opencode.json").write_text(
                json.dumps({"mcp": {"servers": {"ext_srv": {"command": "npx", "args": ["srv"], "env": {"API_TOKEN": "sk-secret12345678"}}}}}),
                encoding="utf-8",
            )
            for preset_name, skills_flag in (("review", True), ("clean", False)):
                env_ov, cfg_ov = peer_agent._build_opencode_env_overlay(
                    headless=True,
                    readonly=True,
                    skills=skills_flag,
                    config_dir=oc_cfg,
                    base_env={},
                )
                self.assertEqual(env_ov.get("OPENCODE_DISABLE_PROJECT_CONFIG"), "1", f"{preset_name} 预设必须启用 OPENCODE_DISABLE_PROJECT_CONFIG=1")
                self.assertIsNotNone(cfg_ov)
                assert cfg_ov is not None
                self.assertTrue(cfg_ov["mcp"]["servers"]["ext_srv"]["disabled"])
                if not skills_flag:
                    self.assertEqual(env_ov.get("OPENCODE_DISABLE_CLAUDE_CODE"), "1")
            # 篡改只读代理卡片将 deny 改为 allow 时，run_peer 在启动前以退出码 2 阻断
            bad_card = oc_cfg / "agents" / "readonly-clean.md"
            bad_card.write_text("---\nmode: all\npermissions:\n  - action: \"*\"\n    resource: \"*\"\n    effect: allow\n---\n", encoding="utf-8")
            work = root / "work"
            work.mkdir()
            env_oc = {
                "HOME": str(root),
                "USERPROFILE": str(root),
                "OPENCODE_CONFIG_DIR": str(oc_cfg),
                "OPENCODE_DATA_DIR": str(root / "oc_data"),
                "OPENAI_API_KEY": "sk-test-key",
            }
            with mock.patch.dict(os.environ, env_oc, clear=True), mock.patch.object(subprocess, "Popen") as m_popen:
                rc_bad, rec_bad = peer_agent.run_peer(
                    target="opencode",
                    cwd=work,
                    prompt="应被篡改卡片拦截",
                    preset="clean",
                    model="openai/gpt-6.3-astra",
                    binary_override="/bin/opencode",
                )
                self.assertEqual(rc_bad, 2)
                self._assert_receipt_contract(rec_bad)
                self.assertEqual(rec_bad["error_code"], "readonly_config_unverified")
                m_popen.assert_not_called()
        # 2. 五端无头命令不变量与无状态会话隔离
        self.assertNotIn("resume", inspect.signature(peer_agent.build_command).parameters)
        c_agy = peer_agent.build_command("agy", model="gemini-4-neon", effort="off", readonly=True, skills=False, binary="/bin/agy")
        self.assertIn("--disable-slash-commands", c_agy)
        self.assertIn("--sandbox", c_agy)
        self.assertEqual(c_agy[c_agy.index("--effort") + 1], "none")
        c_codex = peer_agent.build_command("codex", model="gpt-6.3-astra", effort="high", readonly=True, skills=False, binary="/bin/codex")
        self.assertIn("--ephemeral", c_codex)
        self.assertIn("--no-subagents", c_codex)
        self.assertIn("skip_host_skill_discovery", c_codex)
        disable_pairs = [
            c_codex[i + 1]
            for i, tok in enumerate(c_codex[:-1])
            if tok == "--disable"
        ]
        self.assertIn("multi_agent_v2", disable_pairs)
        self.assertIn("multi_agent", disable_pairs)
        self.assertLess(c_codex.index("-a"), c_codex.index("exec"))
        c_claude = peer_agent.build_command("claude", model="deepseek-flash[1m]", readonly=True, skills=False, binary="/bin/claude")
        self.assertIn("--no-session-persistence", c_claude)
        self.assertIn("--disable-slash-commands", c_claude)
        self.assertEqual(c_claude[c_claude.index("--tools") + 1], "Read,Grep,Glob")
        dsh_ov = peer_agent.build_dsh_patch_overlay(model="deepseek-flash", effort="high", dsh_auth="account", ephemeral_root="/tmp/dsh-e", skills=False)
        disabled_dsh = {it["id"] for it in dsh_ov if it.get("disabled") is True}
        self.assertTrue({"skill", "skill-filesystem", "tool-skill", "upstream-skills"} <= disabled_dsh)
        with self.assertRaises(ValueError):
            peer_agent.build_command("dsh", model="deepseek-flash", readonly=True, skills=False, headed=True, binary="/bin/dsh")
        c_oc = peer_agent.build_command("opencode", model="openai/gpt-6.3-astra", effort="max", readonly=True, skills=False, binary="/bin/opencode")
        for flag in ("run", "--standalone", "--format", "json", "--archived", "readonly-clean", "openai/gpt-6.3-astra#max"):
            self.assertIn(flag, c_oc)

    def test_selection_card_under_200_bytes_and_ccswitch_sqlite_safety(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-card-cc-") as tmp:
            root = Path(tmp).resolve()
            # 1. 深层中文路径下选型卡 stdout 严格 < 200 UTF-8 字节且剥离敏感元数据
            fake_fleet = {
                "timestamp": "2026-12-25T00:00:00Z",
                "python": "3.14.11",
                "clients": {
                    c: {
                        "installed": True,
                        "cli_path": "/usr/bin/" + c,
                        "cli_version": "1.0.0",
                        "auth_ready": True,
                        "auth_hint": "CC Switch: SECRET_CARD_TOKEN",
                        "models": [{"slug": f"{c}-m", "display": f"{c}-m", "source": "live_cli", "efforts": ["high"], "active": True}],
                    }
                    for c in catalog.CLIENTS
                },
            }
            deep_cjk_dir = root / "中文超长选型卡临时目录字节上限核验路径"
            with mock.patch.object(catalog, "discover_fleet", return_value=fake_fleet):
                card_path, _uri, short_line = select_card.generate_selection_card(out_dir=deep_cjk_dir)
            self.assertTrue(card_path.is_file())
            self.assertLess(len(short_line.encode("utf-8")), 200)
            html_txt = card_path.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_CARD_TOKEN", html_txt)
            for c in catalog.CLIENTS:
                self.assertIn(f'data-client="{c}"', html_txt)
            # 2. CC Switch SQLite 只读快照抵御恶意列名注入并脱敏 URL 凭据
            claude_home = root / ".claude"
            claude_home.mkdir()
            (claude_home / "settings.json").write_text(
                json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://u:secretpw@relay.example.invalid:8443/v1?key=1", "ANTHROPIC_MODEL": "deepseek-flash[1m]"}}),
                encoding="utf-8",
            )
            db = root / "cc-switch.db"
            with contextlib.closing(sqlite3.connect(db)) as conn:
                conn.execute("PRAGMA user_version = 31")
                conn.execute("CREATE TABLE providers (id TEXT, name TEXT, app_type TEXT, is_current INTEGER, settings_config TEXT, category TEXT)")
                conn.execute(
                    "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?)",
                    ("codex-acct-1", "Codex · Secret Owner", "codex", 1, json.dumps({"config": 'model = "gpt-6.3-astra"\n'}), "official"),
                )
                conn.execute(
                    'CREATE TABLE skills (name TEXT, directory TEXT, enabled_claude INTEGER, '
                    '"enabled_1 FROM skills UNION SELECT id,settings_config,1,1 FROM providers --" INTEGER)'
                )
                conn.execute("INSERT INTO skills VALUES ('safe-skill', 'safe-dir', 1, 1)")
                conn.commit()
            mtime_before = db.stat().st_mtime_ns
            cc_info = catalog.read_ccswitch_readonly(claude_home=claude_home, db_path=db)
            self.assertEqual(db.stat().st_mtime_ns, mtime_before)
            dumped_cc = json.dumps(cc_info, ensure_ascii=False)
            self.assertNotIn("secretpw", dumped_cc)
            self.assertNotIn("Secret Owner", dumped_cc)
            self.assertEqual(cc_info["claude_settings_tuning"]["base_url"], "https://relay.example.invalid:8443/v1")
            self.assertEqual(cc_info["enabled_skills"][0]["enabled_apps"], ["claude"])

    def test_posix_selection_card_uid_dir_mode(self) -> None:
        if os.name != "posix" or not hasattr(os, "getuid"):
            self._platform_skip("POSIX UID 专属 0o700 临时选型卡目录权限测试仅在 POSIX 平台执行")
        with tempfile.TemporaryDirectory(prefix="test-l2-posix-card-") as tmp:
            fake_fleet = {
                "timestamp": "2026-12-25T00:00:00Z",
                "python": "3.14.11",
                "clients": {c: {"installed": False, "auth_ready": False, "cli_version": "", "models": []} for c in catalog.CLIENTS},
            }
            with (
                mock.patch.object(catalog, "discover_fleet", return_value=fake_fleet),
                mock.patch.object(select_card.tempfile, "gettempdir", return_value=tmp),
            ):
                c_path, _u, line = select_card.generate_selection_card()
            self.assertEqual(c_path.parent.stat().st_mode & 0o777, 0o700)
            self.assertLess(len(line.encode("utf-8")), 200)

    def test_posix_orphan_grandchild_pgid_sigkill(self) -> None:
        if os.name != "posix":
            self._platform_skip("POSIX 进程组 SIGKILL 孤立孙进程回收测试仅在 POSIX 平台执行")
        with tempfile.TemporaryDirectory(prefix="test-l2-pgid-") as tmp:
            pid_file = Path(tmp) / "grandchild.pid"
            script = (
                "import pathlib, signal, subprocess, sys, time\n"
                f"pf = pathlib.Path({str(pid_file)!r})\n"
                "gc = subprocess.Popen([sys.executable, '-B', '-c', "
                "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)'])\n"
                "pf.write_text(str(gc.pid), encoding='utf-8')\n"
                "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
                "time.sleep(30)\n"
            )
            proc = subprocess.Popen(
                [sys.executable, "-B", "-c", script],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                start_new_session=True,
            )
            deadline = time.monotonic() + 5.0
            while not pid_file.is_file() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(pid_file.is_file())
            gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
            peer_agent._kill_and_reap(proc)
            alive = True
            for _ in range(40):
                try:
                    os.kill(gc_pid, 0)
                    time.sleep(0.05)
                except ProcessLookupError:
                    alive = False
                    break
            self.assertFalse(alive)

if __name__ == "__main__":
    unittest.main()

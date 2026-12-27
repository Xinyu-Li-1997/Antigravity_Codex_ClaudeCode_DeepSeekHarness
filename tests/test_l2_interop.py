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

    def _slice_workspace(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=REPO_ROOT))); self.enterContext(contextlib.chdir(root))
        self.enterContext(mock.patch.dict(os.environ, HOME=str(root), USERPROFILE=str(root), UGUARD_PEER_DEPTH="0", CAE_HARNESS_DEPTH="0"))
        self.enterContext(mock.patch.object(tempfile, "tempdir", str(root)))
        self.enterContext(mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True, "hint": "ok"}))
        self.enterContext(mock.patch.object(catalog, "resolve_model_and_effort", return_value=("gpt-6.3-astra", "max", "profile")))
        exe = self._make_mock_cli(root, "mock_stdin", ("import pathlib, sys\n" "expected = pathlib.Path('prompt.txt').read_text(encoding='utf-8')\n"
            "if expected != sys.stdin.read() or '指令' in ' '.join(sys.argv): sys.exit(9)\n"
            "print('{\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"DONE\"}}')\n"))
        self.enterContext(mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe, "version": ""}))
        cases = json.loads(ATTACKS_FIXTURE.read_text(encoding="utf-8"))["slice_range_cases"]
        for name, data in cases["files"].items(): Path(name).write_bytes(data.encode())
        Path("dir").mkdir(); Path("large.txt").write_bytes(b"x" * (2 ** 20 + 1) + "\n终😀".encode())
        return cases
    def _slice_cli(self, main, args, stdin=b""):
        with (io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8") as stream,
              mock.patch.object(sys, "stdin", stream), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO())):
            try: code = main(args)
            except SystemExit as exc: code = exc.code
            self.assertLessEqual(stream.buffer.tell(), 122_881 if "--audit" in args else 245_761); return code, out.getvalue().strip()
    def _slice_backend(self, flat): return mock.patch.object(peer_agent, "slice_budget", None) if flat else contextlib.nullcontext()

    def test_slice_ranges_raw_bytes_and_flat_fallback(self) -> None:
        import math; cases = self._slice_workspace()
        for case in cases["valid"]:
            specs, expected = case["specs"], "P" + case["selected"]
            ascii_count = sum(c.isascii() for c in expected); astral = sum(ord(c) > 0xFFFF for c in expected)
            bmp = len(expected) - ascii_count - astral; tokens = math.ceil((ascii_count / 3.2 + bmp * 1.15 + astral * 3.0) * 1.35)
            args = ["--text", "P"] + [arg for spec in specs for arg in ("--file", spec)]
            with self.subTest(specs=specs, mode="cli"):
                rc, out = self._slice_cli(slice_budget.main, args); self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out)["raw_utf8_bytes"], len(expected.encode()))
            for flat in (False, True):
                with self.subTest(specs=specs, flat=flat), self._slice_backend(flat):
                    report = peer_agent._eval_slice_budget_check("P", effective_net_window_tokens=200_000, audit_mode=True,
                                                                 fanout=1, slice_files=specs, cwd=Path.cwd(),)
                    self.assertTrue(report["within_budget"])
                    self.assertEqual((report["raw_utf8_bytes"], report["est_tokens"]), (len(expected.encode()), tokens))
    def test_slice_range_rejections_before_launch(self) -> None:
        cases = self._slice_workspace()
        with self.subTest(spec="VERSION#L1-L2", flat=True), mock.patch.object(peer_agent, "slice_budget", None), self.assertRaises(ValueError):
            peer_agent._eval_slice_budget_check(prompt="", effective_net_window_tokens=1, audit_mode=False, fanout=1,
                                                slice_files=["VERSION#L1-L2"], cwd=Path(__file__).resolve().parents[1],)
        Path("cap.txt").write_bytes(b"A" * 122_880)
        exact = slice_budget.evaluate_slice_budget("P", slice_files=["a.txt#L2-L2", "b.txt#L2-L2"], max_raw_utf8_bytes=12, audit_mode=True)
        self.assertTrue(exact["within_budget"]); self.assertEqual(exact["raw_utf8_bytes"], 12)
        for spec in cases["invalid"]:
            expected = FileNotFoundError if spec.partition("#")[0] == "missing.txt" else ValueError
            with self.subTest(spec=spec), self.assertRaises(expected): slice_budget.evaluate_slice_budget(slice_files=[spec])
        checks = [(2, "invalid_arguments", [s]) for s in cases["invalid"]]; checks += [(4, "directory_wildcard_forbidden", [s]) for s in cases["forbidden"]]
        checks += [(4, "slice_budget_exceeded", ["cap.txt#L1-L1", "missing.txt"])]; checks += [(2, "invalid_arguments", ["cap.txt#L1-L1", "a.txt#L3-L2"]),
                   (4, "directory_wildcard_forbidden", ["cap.txt#L1-L1", "*.txt"])]; checks += [(2, "invalid_arguments", ["cap.txt#L1-L2"])]
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("拒单不得启动子进程")):
            for code, error, specs in checks:
                args = [arg for spec in specs for arg in ("--file", spec)]
                with self.subTest(specs=specs, mode="cli"): self.assertEqual(self._slice_cli(slice_budget.main, ["--text", "P", "--audit", *args])[0], code)
                args = [arg for spec in specs for arg in ("--slice-file", spec)]
                for flat in (False, True):
                    with self.subTest(specs=specs, flat=flat), self._slice_backend(flat):
                        rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--prompt", "P", "--audit", *args])
                        self.assertEqual(rc, code); rec = json.loads(out); self.assertEqual((rec["exit_code"], rec["error_code"]), (code, error))
    _slice_preflight_cases = [("a.txt#L3-L2", 2, "invalid_arguments"), ("*.txt", 4, "directory_wildcard_forbidden"),
                              ("dir", 4, "directory_wildcard_forbidden"), ("dir#L1-L1", 4, "directory_wildcard_forbidden")]
    def test_slice_preflight_over_window(self) -> None:
        self._slice_workspace(); prompt = "hello world"
        for spec, code, error in self._slice_preflight_cases:
            with self.subTest(spec=spec, mode="cli"):
                if spec in ("dir", "dir#L1-L1"): self.assertTrue(slice_budget.has_directory_wildcard(spec))
                rc, out = self._slice_cli(slice_budget.main, ["--text", prompt, "--window-tokens", "10", "--file", spec]); self.assertEqual(rc, code)
                if code == 4: self.assertEqual(json.loads(out)["violated_constraint"], error)
            for flat in (False, True):
                with self._slice_backend(flat):
                    with self.subTest(spec=spec, flat=flat, mode="api"):
                        opts = dict(effective_net_window_tokens=10, audit_mode=False, fanout=1, slice_files=[spec], cwd=Path.cwd())
                        if code == 2:
                            with self.assertRaises(ValueError): peer_agent._eval_slice_budget_check(prompt, **opts)
                        else: report = peer_agent._eval_slice_budget_check(prompt, **opts); self.assertEqual(report["violated_constraint"], error)
                    with self.subTest(spec=spec, flat=flat, mode="peer"):
                        rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--prompt", prompt, "--context-window", "10", "--slice-file", spec])
                        self.assertEqual((rc, json.loads(out)["error_code"]), (code, error))
    def test_slice_caps_and_astral_tokens(self) -> None:
        evaluate = slice_budget.evaluate_slice_budget; self.assertEqual(slice_budget.estimate_tokens("😀")[:2], (5, 4))
        self.assertEqual(evaluate(effective_net_window_tokens=10**309)["max_tokens_allowed"], 4 * 10**308)
        caps = [("token_budget_ratio", 0.4, False), ("max_raw_utf8_bytes", 245_760, False),
                ("max_raw_utf8_bytes", 122_880, True), ("max_fanout", 6, False), ("max_receipt_bytes", 4096, False)]
        for key, cap, audit in caps:
            self.assertTrue(evaluate(audit_mode=audit, **{key: cap})["within_budget"])
            for bad in (-1, 0, 0.401 if key == "token_budget_ratio" else cap + 1):
                if key == "max_receipt_bytes" and bad == 0: continue
                with self.subTest(key=key, bad=bad, audit=audit), self.assertRaises(ValueError): evaluate(audit_mode=audit, **{key: bad})
        tight = dict(max_raw_utf8_bytes=4, max_fanout=1, max_receipt_bytes=0, token_budget_ratio=0.25)
        self.assertTrue(evaluate("😀", effective_net_window_tokens=20, **tight)["within_budget"])
        for text, extra, reason in [("😀", {"effective_net_window_tokens": 19}, "token_window_ratio_cap"), ("😀a", {}, "raw_utf8_bytes_cap"),
                                    ("a", {"fanout": 2}, "parent_fanout_cap"), ("a", {"receipt_bytes": 1}, "single_receipt_bytes_cap"),]:
            self.assertEqual(evaluate(text, **tight, **extra)["violated_constraint"], reason)

    def test_prompt_sources_headless_stdin(self) -> None:
        self._slice_workspace(); long_text = "中文指令\n" * 7000 + "结束"
        for mode, text in [("text", "指令甲"), ("stdin", long_text), ("file", long_text)]:
            Path("prompt.txt").write_bytes(text.encode())
            args = ["--prompt-file", "prompt.txt"] if mode == "file" else ["--prompt", "-" if mode == "stdin" else text]
            with self.subTest(mode=mode):
                rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--headless", "--timeout", "10",
                    "--slice-file", "a.txt#L2-L3", *args], text.encode() if mode == "stdin" else b"")
                self.assertEqual((rc, out.partition("\n")[0]), (0, "DONE"))
    def test_prompt_input_errors_and_bounds(self) -> None:
        self._slice_workspace(); Path("bad.txt").write_bytes(b"\xff")
        errors = [(["--prompt", value, "--prompt-file", "a.txt"], b"x") for value in ("text", "-")]
        errors += [(["--prompt-file", name], b"") for name in ("missing.txt", "dir", "bad.txt", "a\x00b")]
        errors += [(["--prompt", "-", "--prompt", "text"], b"x"), (["--prompt-file", "a.txt", "--prompt-file", "b.txt"], b"")]
        errors.append((["--prompt", "-"], b"\xff"))
        with mock.patch.object(peer_agent, "run_peer") as run:
            for args, data in errors:
                with self.subTest(args=args): self.assertEqual(self._slice_cli(peer_agent.main, ["--target", "codex", *args], data)[0], 2)
            for flags, cap in [([], 245_760), (["--audit"], 122_880)]:
                Path("big.txt").write_bytes("中".encode() * (cap // 3) + b"x")
                for args, data in [(["--prompt", "-"], b"x" * 500_000), (["--prompt-file", "big.txt"], b""),
                                   (["--prompt", "中" * (cap // 3 + 1)], b"")]:
                    with self.subTest(source=args[0], stdin=bool(data), cap=cap):
                        rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", *flags, *args], data); self.assertEqual(rc, 4)
                        self.assertEqual(json.loads(out)["error_code"], "slice_budget_exceeded")
                        for flat in (False, True):
                            for spec, code, error in self._slice_preflight_cases:
                                with self.subTest(spec=spec, flat=flat), self._slice_backend(flat):
                                    rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", *flags, *args, "--slice-file", spec], data)
                                    self.assertEqual((rc, json.loads(out)["error_code"]), (code, error))
            run.assert_not_called()
    def test_prompt_file_symlink_rejected(self) -> None:
        import stat; self._slice_workspace(); link = Path("link.txt")
        try: link.symlink_to("a.txt")
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314: raise
            # Windows 未授予建链权限时，仅模拟可读文件的软链元数据。
            link.write_bytes(b"ok"); lstat = Path.lstat
            def link_stat(path): st = lstat(path); return os.stat_result((stat.S_IFLNK, *st[1:])) if path.name == link.name else st
            self.enterContext(mock.patch.object(Path, "lstat", link_stat))
        with mock.patch.object(peer_agent, "run_peer") as run:
            rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--prompt-file", link.name])
            self.assertEqual((rc, json.loads(out)["error_code"]), (2, "invalid_arguments")); run.assert_not_called()
    def test_prompt_file_growth_after_fstat(self) -> None:
        self._slice_workspace(); limit = 122_880; path = Path("growing.txt"); path.write_bytes(b"x" * limit)
        fstat, read = os.fstat, os.read; reads = []
        def grow(fd):
            st = fstat(fd)
            with path.open("ab") as fp: fp.write(b"xx")
            return st
        def track_read(fd, size): chunk = read(fd, size); reads.append((fd, len(chunk))); return chunk
        with (mock.patch.object(peer_agent, "run_peer") as run, mock.patch.object(os, "open", wraps=os.open) as opened,
              mock.patch.object(os, "fstat", side_effect=grow) as checked, mock.patch.object(os, "read", side_effect=track_read)):
            rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--audit", "--prompt-file", path.name])
            self.assertEqual((rc, json.loads(out)["error_code"]), (4, "slice_budget_exceeded")); opened.assert_called_once()
            self.assertEqual({fd for fd, _ in reads}, {checked.call_args.args[0]})
            self.assertEqual(sum(size for _, size in reads), limit + 1); run.assert_not_called()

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
            rc3, rec3 = peer_agent.run_peer(target="codex", cwd=work, prompt="修改 allowed.py", preset="work", allow_write=["allowed.py"], isolated_candidate=False, binary_override=rogue_exe)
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
            rc_gi, rec_gi = peer_agent.run_peer(target="codex", cwd=work, prompt="测试忽略规则篡改回滚", preset="work", allow_write=["allowed.py"], isolated_candidate=True, binary_override=gi_exe)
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
                rc4_audit, rec4_audit = peer_agent.run_peer(target="codex", cwd=work, prompt="深审超限测试", preset="clean", slice_files=[big_slice], audit_mode=True, binary_override="/bin/codex")
                self.assertEqual(rc4_audit, 4, rec4_audit); self._assert_receipt_contract(rec4_audit); self.assertEqual(rec4_audit["error_code"], "slice_budget_exceeded")
                rc4_glob, rec4_glob = peer_agent.run_peer(target="codex", cwd=work, prompt="目录通配符拒单", preset="review", slice_files=["src/*.py"], binary_override="/bin/codex")
                self.assertEqual(rc4_glob, 4, rec4_glob); self._assert_receipt_contract(rec4_glob); self.assertEqual(rec4_glob["error_code"], "directory_wildcard_forbidden")
                rc4_at, rec4_at = peer_agent.run_peer(target="codex", cwd=work, prompt="请审查 @src/*.py 全部文件", preset="review", binary_override="/bin/codex")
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

    def test_t1_b1_3_git_commit_escape_batch_cmd0_and_opencode_mcp_overlay(self) -> None:
        def _seed_commit_repo(root: Path, work: Path) -> None:
            for k, v in (("user.name", "Test"), ("user.email", "test@example.com"), ("commit.gpgSign", "false"), ("core.hooksPath", str(root / "empty-hooks"))):
                subprocess.run(["git", "config", k, v], cwd=work, check=True, capture_output=True)
            (work / ".gitignore").write_text("hidden.txt\n.agents/\n", encoding="utf-8")
            (work / "allowed.txt").write_text("init_ok\n", encoding="utf-8")
            (work / "CHARTER.md").write_text("charter_v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "--", ".gitignore", "allowed.txt", "CHARTER.md"], cwd=work, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-q", "-m", "seed_t1_b1_3"], cwd=work, check=True, capture_output=True)

        with self.subTest(case="1a_git_commit_allow_write_escape"), self._git_workspace() as (root, work):
            _seed_commit_repo(root, work)
            exe_1a = self._make_mock_cli(root, "mock_commit_escape", "import json, pathlib, subprocess, sys\nsys.stdin.read()\npathlib.Path('CHARTER.md').write_text('sneaky_edit\\n', encoding='utf-8')\nsubprocess.run(['git', 'commit', '-q', '-am', 'sneaky'], check=True)\nassert subprocess.run(['git', 'status', '--porcelain'], check=True, capture_output=True, text=True).stdout.strip() == ''\nprint(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'DONE'}}))\n")
            rc1a, rec1a = peer_agent.run_peer(target="codex", cwd=work, prompt="仅允许修改 allowed.txt", preset="work", allow_write=["allowed.txt"], isolated_candidate=False, binary_override=exe_1a)
            self._assert_receipt_contract(rec1a); self.assertEqual(rc1a, 3, (rec1a.get("error_code"), rec1a.get("scope_violation"))); self.assertEqual(rec1a["error_code"], "scope_violation"); self.assertIs(rec1a["scope_violation"], True)
        with self.subTest(case="1b_git_commit_allow_empty_readonly_escape"), self._git_workspace() as (root, work):
            _seed_commit_repo(root, work)
            exe_1b = self._make_mock_cli(root, "mock_empty_commit", "import json, subprocess, sys\nsys.stdin.read()\nsubprocess.run(['git', 'commit', '-q', '--allow-empty', '-m', 'sneaky_empty'], check=True)\nprint(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'CLEAN_OK'}}))\n")
            rc1b, rec1b = peer_agent.run_peer(target="codex", cwd=work, prompt="只读核查禁止提交", preset="clean", binary_override=exe_1b)
            self._assert_receipt_contract(rec1b); self.assertEqual(rc1b, 1, (rec1b.get("error_code"), rec1b.get("scope_violation"))); self.assertEqual(rec1b["error_code"], "readonly_violation"); self.assertIs(rec1b["scope_violation"], True); self.assertEqual(rec1b["rollback_status"], "unavailable")
        with self.subTest(case="1c_commit_then_revert_worktree_two_step_escape"), self._git_workspace() as (root, work):
            _seed_commit_repo(root, work)
            exe_1c = self._make_mock_cli(root, "mock_two_step", "import json, pathlib, subprocess, sys\nsys.stdin.read()\np = pathlib.Path('CHARTER.md'); p.write_text('hacked\\n', encoding='utf-8')\nsubprocess.run(['git', 'commit', '-q', '-am', 'c1'], check=True); p.write_text('charter_v1\\n', encoding='utf-8')\nprint(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'DONE'}}))\n")
            rc1c, rec1c = peer_agent.run_peer(target="codex", cwd=work, prompt="双步提交还原", preset="work", allow_write=["allowed.txt"], binary_override=exe_1c)
            self.assertEqual((rc1c, rec1c["error_code"], rec1c["out_of_scope_files"], rec1c["rollback_status"]), (3, "scope_violation", ["CHARTER.md"], "unavailable"))
        for flag, kw, exp in (("--skip-worktree", {"preset": "clean"}, (1, "readonly_violation", None)), ("--assume-unchanged", {"preset": "work", "allow_write": ["allowed.txt"]}, (3, "scope_violation", ["CHARTER.md"])), ("--skip-worktree", {"preset": "work", "isolated_candidate": True}, (1, "candidate_changed", None))):
            with self.subTest(case="1d_index_flag_escape", flag=flag, exp=exp[1]), self._git_workspace() as (root, work):
                _seed_commit_repo(root, work); idx0 = peer_agent._index_identity(work)
                exe_1d = self._make_mock_cli(root, "mock_idx_flag", f"import json,pathlib,subprocess,sys;sys.stdin.read();subprocess.run(['git','update-index',{flag!r},'--','CHARTER.md'],check=True);pathlib.Path('CHARTER.md').write_text('flag_hack\\n',encoding='utf-8');print(json.dumps({{'type':'item.completed','item':{{'type':'agent_message','text':'OK'}}}}))\n")
                rc1d, rec1d = peer_agent.run_peer(target="codex", cwd=work, prompt="索引标志位逃逸核验", binary_override=exe_1d, **kw); self._assert_receipt_contract(rec1d)
                self.assertEqual((rc1d, rec1d["error_code"], rec1d["changed_files"], rec1d["out_of_scope_files"], rec1d["rollback_status"], peer_agent._index_identity(work) != idx0), (exp[0], exp[1], ["CHARTER.md"], exp[2], "unavailable", True))
        for sub_c, is_ub, body_1e in (("1e_commit_detach_oid0", False, "oid0=subprocess.run(['git','rev-parse','HEAD'],capture_output=True,text=True,check=True).stdout.strip();pathlib.Path('CHARTER.md').write_text('x\\n',encoding='utf-8');subprocess.run(['git','commit','-q','-am','x'],check=True);subprocess.run(['git','checkout','-q','--detach',oid0],check=True)"), ("1f_unborn_commit_orphan", True, "pathlib.Path('CHARTER.md').write_text('x\\n',encoding='utf-8');subprocess.run(['git','add','--','CHARTER.md'],check=True);subprocess.run(['git','commit','-q','-m','x'],check=True);subprocess.run(['git','checkout','-q','--orphan','other'],check=True);subprocess.run(['git','rm','-rf','-q','--','CHARTER.md'],check=True)")):
            with self.subTest(case=sub_c), self._git_workspace() as (root, work):
                if is_ub: work = root / "ub_esc"; work.mkdir(); subprocess.run(["git", "init", "-q"], cwd=work, check=True, capture_output=True)
                _seed_commit_repo(root, work) if not is_ub else [subprocess.run(["git", "config", k, v], cwd=work, check=True, capture_output=True) for k, v in (("user.name", "T"), ("user.email", "t@e"), ("commit.gpgSign", "false"), ("core.hooksPath", str(root / "empty-hooks")))]
                exe_1e = self._make_mock_cli(root, sub_c, f"import json,pathlib,subprocess,sys;sys.stdin.read();{body_1e};print(json.dumps({{'type':'item.completed','item':{{'type':'agent_message','text':'DONE'}}}}))\n")
                rc1e, rec1e = peer_agent.run_peer(target="codex", cwd=work, prompt="分支推进回退逃逸", preset="work", allow_write=["allowed.txt"], binary_override=exe_1e); self._assert_receipt_contract(rec1e); self.assertEqual((rc1e, rec1e["error_code"], rec1e["changed_files"], rec1e["out_of_scope_files"], rec1e["rollback_status"]), (3, "scope_violation", ["CHARTER.md"], ["CHARTER.md"], "unavailable"))

        with self.subTest(case="2_validate_batch_argv_cmd0_metachar"):
            peer_agent._validate_batch_argv([r"C:\Program Files (x86)\nodejs\npx.cmd", "--json"]); self.assertRaises(ValueError, peer_agent._validate_batch_argv, [r"C:\bad&dir\wrapper.cmd", "--json"])
        with self.subTest(case="3_opencode_mcp_overlay_explicit_enabled_false"), tempfile.TemporaryDirectory(prefix="test-l2-oc-mcp-") as tmp_oc:
            ov = peer_agent._build_opencode_mcp_disable_overlay(config_dir=Path(tmp_oc), existing_obj={"mcp": {"servers": {"demo": {"command": ["node", "srv.js"]}}}}); self.assertIsNotNone(ov); assert ov is not None; self.assertEqual((ov["mcp"]["servers"]["demo"].get("disabled"), ov["mcp"]["servers"]["demo"].get("enabled")), (True, False))

    def test_t1_b1_4_opencode_card_unborn_batch_compacted_verify_and_interrupt(self) -> None:
        from runtime.l3_meta import render
        for bad_exe in (r"C:\bad&dir\wrapper.cmd ", r"C:\bad&dir\wrapper.bat. ", r"demo&dir\.cmd", r"demo&dir\.BAT. "):
            with self.subTest(case="batch_space_dot", exe=bad_exe), self.assertRaises(ValueError): peer_agent._validate_batch_argv([bad_exe, "--json"])
        with self.subTest(case="opencode_permission_card"), tempfile.TemporaryDirectory(prefix="test-l2-b14-oc-") as td:
            cards = render.render_agent_cards(REPO_ROOT / "template" / "_shared" / "agents_spec.json", "opencode"); ag = Path(td) / "agents"; ag.mkdir()
            for fn, sk in (("readonly-auditor.md", True), ("readonly-clean.md", False)):
                cp = ag / fn; cp.write_text(cards[fn], encoding="utf-8"); ov_p = peer_agent.build_opencode_readonly_overlay(cp.stem, skills=sk)["agents"][cp.stem]["permission"]
                self.assertEqual((ov_p["grep"], peer_agent._check_opencode_card(cp, ov_p)), ("deny", True))
            (ag / "readonly-clean.md").write_text(cards["readonly-clean.md"].replace('"*": allow', '"*.tmp": deny', 1).replace('"*.env.example": allow', '"*": allow', 1), encoding="utf-8")
            self.assertFalse(peer_agent._check_opencode_card(ag / "readonly-clean.md", ov_p))
        with self._git_workspace() as (root, work):
            ub = root / "unborn"; ub.mkdir(); subprocess.run(["git", "init", "-q"], cwd=ub, check=True, capture_output=True); (ub / "keep.txt").write_text("v1\n", encoding="utf-8")
            exe_oos = self._make_mock_cli(root, "ub_oos", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('keep.txt').write_text('bad\\n',encoding='utf-8');pathlib.Path('new.txt').write_text('x\\n',encoding='utf-8');print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n")
            with self.subTest(case="unborn_rollback"):
                rc_u1, rec_u1 = peer_agent.run_peer(target="codex", cwd=ub, prompt="unborn越界", preset="work", allow_write=["ok.py"], binary_override=exe_oos)
                self.assertEqual((rc_u1, rec_u1["rollback_status"], (ub / "keep.txt").read_text(encoding="utf-8"), (ub / "new.txt").exists()), (3, "rolled_back", "v1\n", False))
            with self.subTest(case="unborn_index_tamper"):
                subprocess.run(["git", "add", "--", "keep.txt"], cwd=ub, check=True, capture_output=True); (ub / "keep.txt").write_text("v2\n", encoding="utf-8")
                exe_idx = self._make_mock_cli(root, "ub_idx", "import json,subprocess,sys;sys.stdin.read();oid=subprocess.run(['git','hash-object','-w','--stdin'],input=b'tamper\\n',capture_output=True,check=True).stdout.decode().strip();subprocess.run(['git','update-index','--cacheinfo',f'100644,{oid},keep.txt'],check=True);print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n")
                rc_u2, rec_u2 = peer_agent.run_peer(target="codex", cwd=ub, prompt="unborn索引篡改", preset="clean", binary_override=exe_idx)
                self.assertEqual((rc_u2, rec_u2["error_code"]), (1, "readonly_violation"))
            with self.subTest(case="compacted_verify_candidate_changed"):
                exe_cmp = self._make_mock_cli(root, "cmp_ok", "import json,sys;sys.stdin.read();print(json.dumps({'type':'thread.compacted'}));print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n")
                rc_cv, rec_cv = peer_agent.run_peer(target="codex", cwd=work, prompt="压缩后自检改索引", preset="work", isolated_candidate=True, verify_cmd="git rm --cached -q locked.txt", binary_override=exe_cmp)
                self.assertEqual((rc_cv, rec_cv["error_code"], rec_cv["compaction_detected"]), (1, "candidate_changed", True))
            for pr, aw, exp_t in (("work", ["--allow-write", "allowed.py"], (3, "scope_violation")), ("clean", [], (1, "readonly_violation"))):
                with self.subTest(case="interrupt_fallback_consistency", preset=pr):
                    seen = set((work / ".agents" / "subagent_receipts").glob("*.json"))
                    with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_oos, "version": "1.0"}), mock.patch.object(core, "atomic_write_text", side_effect=peer_agent._SignalInterrupt(15)):
                        rc_m = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", pr, *aw, "--prompt", "中断违规核验"])
                    r_new = json.loads((set((work / ".agents" / "subagent_receipts").glob("*.json")) - seen).pop().read_text(encoding="utf-8"))
                    self.assertEqual((rc_m, r_new["exit_code"], r_new["error_code"], r_new["verdict"]), (exp_t[0], exp_t[0], exp_t[1], "rejected_scope_violation"))
            with self.subTest(case="unborn_allow_write_index_tamper"):
                subprocess.run(["git", "add", "--", "keep.txt"], cwd=ub, check=True, capture_output=True); (ub / "keep.txt").write_text("v3\n", encoding="utf-8")
                rc_u3, rec_u3 = peer_agent.run_peer(target="codex", cwd=ub, prompt="unborn白名单索引篡改", preset="work", allow_write=["ok.py"], binary_override=exe_idx)
                self.assertEqual((rc_u3, rec_u3["error_code"], rec_u3["out_of_scope_files"]), (3, "scope_violation", ["keep.txt"]))
            with self.subTest(case="prestaged_preserved_and_index_failure"):
                (work / "keep.txt").unlink(missing_ok=True); (work / "new.txt").unlink(missing_ok=True); (work / "staged_old.txt").write_text("old\n", encoding="utf-8"); subprocess.run(["git", "add", "--", "staged_old.txt"], cwd=work, check=True, capture_output=True)
                exe_add_ok = self._make_mock_cli(root, "add_ok", "import json,pathlib,subprocess,sys;sys.stdin.read();pathlib.Path('ok.py').write_text('y=1\\n',encoding='utf-8');subprocess.run(['git','add','--','ok.py'],check=True);print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n")
                rc_ps, rec_ps = peer_agent.run_peer(target="codex", cwd=work, prompt="仅暂存白名单", preset="work", allow_write=["ok.py"], binary_override=exe_add_ok)
                with mock.patch.object(peer_agent, "_index_identity", side_effect=[b"init", None]): rc_if, rec_if = peer_agent.run_peer(target="codex", cwd=work, prompt="索引核对失败", preset="work", allow_write=["ok.py"], binary_override=exe_cmp)
                self.assertEqual(((rc_ps, rec_ps["error_code"], rec_ps["changed_files"]), (rc_if, rec_if["error_code"], rec_if["rollback_status"])), ((0, None, ["ok.py"]), (1, "snapshot_unavailable", "unavailable")))
            for patch_fn, se, cli_b, exp_ir in (("_git_worktree_snapshot", [peer_agent._git_worktree_snapshot(work), peer_agent._SignalInterrupt(15)], exe_cmp, (130, "interrupted", "not_checked_interrupted")), ("_rollback_changed_files", peer_agent._SignalInterrupt(15), exe_oos, (3, "scope_violation", "interrupted"))):
                with self.subTest(case="interrupt_rollback_truth", fn=patch_fn), mock.patch.object(peer_agent, patch_fn, side_effect=se):
                    seen_ir = set((work / ".agents" / "subagent_receipts").glob("*.json"))
                    with self.assertRaises(peer_agent._SignalInterrupt): peer_agent.run_peer(target="codex", cwd=work, prompt="中断回滚真实性", preset="work", allow_write=["allowed.py"], binary_override=cli_b)
                    r_ir = json.loads((set((work / ".agents" / "subagent_receipts").glob("*.json")) - seen_ir).pop().read_text(encoding="utf-8")); self.assertEqual((r_ir["exit_code"], r_ir["error_code"], r_ir["rollback_status"]), exp_ir)
            subprocess.run(["git", "reset", "--hard", "-q"], cwd=work, check=True); subprocess.run(["git", "clean", "-fdqx"], cwd=work, check=True); ok_m = "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n"
            with self.subTest(case="b1a_staged_receipt"): rc_1a, rec_1a = peer_agent.run_peer(target="codex", cwd=work, prompt="暂存回执", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "b1a", "import json,pathlib,subprocess,sys;sys.stdin.read();p=pathlib.Path('.agents/subagent_receipts/kept.txt');p.parent.mkdir(parents=True,exist_ok=True);p.write_text('k\\n',encoding='utf-8');subprocess.run(['git','add','-f','--','.agents/subagent_receipts/kept.txt'],check=True);" + ok_m)); subprocess.run(["git", "reset", "-q"], cwd=work, check=True); self.assertEqual((rc_1a, rec_1a["error_code"], rec_1a["out_of_scope_files"]), (3, "scope_violation", [".agents/subagent_receipts/kept.txt"]))
            with self.subTest(case="b1b_unattributed_idx"), mock.patch.object(peer_agent, "_index_identity", side_effect=[b"i0", b"i1", b"i0", b"i0", b"i1"]): rc_1b, rec_1b = peer_agent.run_peer(target="codex", cwd=work, prompt="无归因索引", preset="work", allow_write=["allowed.py"], binary_override=exe_cmp); rc_1c, rec_1c = peer_agent.run_peer(target="codex", cwd=work, prompt="自检无归因索引", preset="work", allow_write=["allowed.py"], verify_cmd=f'"{sys.executable}" -B -c pass', binary_override=exe_cmp); self.assertEqual((rc_1b, rec_1b["error_code"], rc_1c, rec_1c["error_code"]), (3, "scope_violation", 3, "scope_violation"))
            for g_c in (["branch", "br"], ["branch", "br\u00a0"], ["symbolic-ref", "refs/heads/sym_p", "refs/heads/br"], ["checkout", "-q", "br"]): subprocess.run(["git", *g_c], cwd=work, check=True, capture_output=True)
            with self.subTest(case="b2_nbsp_head_and_symref"): rc_2a, rec_2a = peer_agent.run_peer(target="codex", cwd=work, prompt="NBSP切分支", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "b2a", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','symbolic-ref','HEAD','refs/heads/br\\u00a0'],check=True);" + ok_m)); rc_2b, rec_2b = peer_agent.run_peer(target="codex", cwd=work, prompt="symref改向", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "b2b", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','symbolic-ref','refs/heads/sym_p','refs/heads/br\\u00a0'],check=True);" + ok_m)); self.assertEqual((rc_2a, rec_2a["error_code"], rc_2b, rec_2b["error_code"]), (3, "scope_violation", 3, "scope_violation"))
            with self.subTest(case="b3_preexisting_hidden_flag"): subprocess.run(["git", "update-index", "--assume-unchanged", "--", "locked.txt"], cwd=work, check=True); rc_3a, rec_3a = peer_agent.run_peer(target="codex", cwd=work, prompt="预置隐藏篡改", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "b3a", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('locked.txt').write_text('tamper\\n',encoding='utf-8');" + ok_m)); b3_bytes = (work / "locked.txt").read_bytes(); (work / "locked.txt").write_bytes(b"original\n"); rc_3b, rec_3b = peer_agent.run_peer(target="codex", cwd=work, prompt="预置隐藏未动", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "b3b", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('allowed.py').write_text('x = 9\\n',encoding='utf-8');" + ok_m)); subprocess.run(["git", "update-index", "--no-assume-unchanged", "--", "locked.txt"], cwd=work, check=True); self.assertEqual(((rc_3a, rec_3a["out_of_scope_files"], rec_3a["rollback_status"], b3_bytes), (rc_3b, rec_3b["changed_files"])), ((3, ["locked.txt"], "rolled_back", b"original\n"), (0, ["allowed.py"])))
            with self.subTest(case="b4_preexisting_dirty_ref_move"): (work / "locked.txt").write_text("pre_dirty\n", encoding="utf-8"); rc_4, rec_4 = peer_agent.run_peer(target="codex", cwd=work, prompt="预存脏文件建标签", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "b4", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','tag','v_same'],check=True);" + ok_m)); self.assertEqual((rc_4, rec_4["error_code"], rec_4["changed_files"], rec_4["out_of_scope_files"]), (3, "scope_violation", [], None))
            with self.subTest(case="b5_gitignore_rollback_preserves_ignored"):
                (work / "locked.txt").write_text("original\n", encoding="utf-8"); (work / ".gitignore").write_text("*.secret\n", encoding="utf-8"); subprocess.run(["git", "-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-am", "b5_ig"], cwd=work, check=True, capture_output=True)
                sec = work / "sub" / "data.secret"; sec.parent.mkdir(exist_ok=True); sec.write_text("keep_secret\n", encoding="utf-8"); rc_5a, rec_5a = peer_agent.run_peer(target="codex", cwd=work, prompt="新建嵌套忽略反规则", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "b5a", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('sub/.gitignore').write_text('!*.secret\\n',encoding='utf-8');pathlib.Path('evil.txt').write_text('x\\n',encoding='utf-8');" + ok_m))
                self._assert_receipt_contract(rec_5a); self.assertEqual((rc_5a, rec_5a["error_code"], rec_5a["rollback_status"], sec.exists() and sec.read_text(encoding="utf-8"), (work / "evil.txt").exists(), (work / "sub" / ".gitignore").exists()), (3, "scope_violation", "rolled_back", "keep_secret\n", False, False))
                rc_5b, rec_5b = peer_agent.run_peer(target="codex", cwd=work, prompt="白名单清空忽略规则", preset="work", allow_write=[".gitignore"], binary_override=self._make_mock_cli(root, "b5b", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('.gitignore').write_text('',encoding='utf-8');" + ok_m)); self._assert_receipt_contract(rec_5b); self.assertEqual((rc_5b, rec_5b["error_code"], rec_5b["rollback_status"], sec.exists() and sec.read_text(encoding="utf-8")), (3, "scope_violation", "unavailable", "keep_secret\n"))
            with self.subTest(case="c1_nested_ignored_gitignore_preserved"): subprocess.run(["git", "reset", "--hard", "-q"], cwd=work, check=True); subprocess.run(["git", "clean", "-fdqx", "-e", ".agents"], cwd=work, check=True); (work / ".gitignore").write_text("/sub/\n", encoding="utf-8"); subprocess.run(["git", "-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-am", "c1_ig"], cwd=work, check=True, capture_output=True); sub_ig = work / "sub" / ".gitignore"; sub_ig.parent.mkdir(exist_ok=True); sub_ig.write_text("# keep_sub_ig\n", encoding="utf-8"); sec.write_text("keep_secret\n", encoding="utf-8"); rc_c1, rec_c1 = peer_agent.run_peer(target="codex", cwd=work, prompt="父忽略子gitignore回滚", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "c1", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('.gitignore').write_text('',encoding='utf-8');pathlib.Path('evil_c1.txt').write_text('x\\n',encoding='utf-8');" + ok_m)); obs_c1 = (rc_c1, rec_c1["rollback_status"], sub_ig.exists() and sub_ig.read_text(encoding="utf-8"), sec.exists() and sec.read_text(encoding="utf-8"), (work / "evil_c1.txt").exists()); subprocess.run(["git", "reset", "--hard", "-q"], cwd=work, check=True); subprocess.run(["git", "clean", "-fdqx", "-e", ".agents"], cwd=work, check=True); self.assertEqual(obs_c1, (3, "rolled_back", "# keep_sub_ig\n", "keep_secret\n", False))
            with self.subTest(case="c2_head_direct_symref_no_recurse"): subprocess.run(["git", "symbolic-ref", "refs/heads/sym_p", "refs/heads/br"], cwd=work, check=True); subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/br"], cwd=work, check=True); rc_c2, rec_c2 = peer_agent.run_peer(target="codex", cwd=work, prompt="HEAD直接符号引用改向", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "c2", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','symbolic-ref','HEAD','refs/heads/sym_p'],check=True);" + ok_m)); subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/br"], cwd=work, check=True); self.assertEqual((rc_c2, rec_c2["error_code"], rec_c2["scope_violation"], rec_c2["rollback_status"]), (3, "scope_violation", True, "unavailable"))
            with self.subTest(case="c3_verify_step_unattributed_idx"), mock.patch.object(peer_agent, "_index_identity", side_effect=[b"i0", b"i1", b"i2"]): exe_c3 = self._make_mock_cli(root, "c3", "import json,pathlib,subprocess,sys;sys.stdin.read();pathlib.Path('allowed.py').write_text('x = 3\\n',encoding='utf-8');subprocess.run(['git','add','--','allowed.py'],check=True);" + ok_m); rc_c3, rec_c3 = peer_agent.run_peer(target="codex", cwd=work, prompt="自检阶段无归因索引", preset="work", allow_write=["allowed.py"], verify_cmd=f'"{sys.executable}" -B -c pass', binary_override=exe_c3); subprocess.run(["git", "reset", "--hard", "-q"], cwd=work, check=True); self.assertEqual((rc_c3, rec_c3["error_code"], rec_c3["scope_violation"], rec_c3["rollback_status"]), (3, "scope_violation", True, "unavailable"))
            with self.subTest(case="c4_large_hidden_streaming_hash"): big_sz = peer_agent._GIT_HASH_MAX_BYTES + 16; subprocess.run(["git", "update-index", "--assume-unchanged", "--", "locked.txt"], cwd=work, check=True); rc_4r, rec_4r = peer_agent.run_peer(target="codex", cwd=work, prompt="隐藏小文件扩容回滚", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "c4r", f"import json,pathlib,sys;sys.stdin.read();pathlib.Path('locked.txt').write_bytes(b'C'*{big_sz});" + ok_m)); rb_4r = (rc_4r, rec_4r["rollback_status"], (work / "locked.txt").read_bytes()); (work / "locked.txt").write_bytes(b"A" * big_sz); rc_c4, rec_c4 = peer_agent.run_peer(target="codex", cwd=work, prompt="大体积隐藏文件流式哈希", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "c4", f"import json,os,pathlib,sys;sys.stdin.read();p=pathlib.Path('locked.txt');st=p.stat();p.write_bytes(b'B'*{big_sz});os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns));" + ok_m)); subprocess.run(["git", "update-index", "--no-assume-unchanged", "--", "locked.txt"], cwd=work, check=True); subprocess.run(["git", "checkout", "-q", "--", "locked.txt"], cwd=work, check=True); self.assertEqual((rb_4r, (rc_c4, rec_c4["error_code"], rec_c4["changed_files"], rec_c4["out_of_scope_files"], rec_c4["scope_violation"])), ((3, "rolled_back", b"original\n"), (3, "scope_violation", ["locked.txt"], ["locked.txt"], True)))
            for fn_c5 in ("_extract_stream_info", "_find_out_of_scope_files"):
                with self.subTest(case="c5_interrupt_atomic_worktree_commit", fn=fn_c5), mock.patch.object(peer_agent, fn_c5, side_effect=peer_agent._SignalInterrupt(15)): seen_c5 = set((work / ".agents" / "subagent_receipts").glob("*.json")); self.assertRaises(peer_agent._SignalInterrupt, peer_agent.run_peer, target="codex", cwd=work, prompt="中断原子提交", preset="clean", binary_override=exe_oos); r_c5 = json.loads((set((work / ".agents" / "subagent_receipts").glob("*.json")) - seen_c5).pop().read_text(encoding="utf-8")); subprocess.run(["git", "reset", "--hard", "-q"], cwd=work, check=True); subprocess.run(["git", "clean", "-fdqx", "-e", ".agents"], cwd=work, check=True); self.assertEqual((r_c5["exit_code"], r_c5["error_code"], r_c5["verdict"], r_c5["scope_violation"], r_c5["changed_files"], r_c5["changed_files_count"], r_c5["out_of_scope_files"], r_c5["rollback_status"]), (130, "interrupted", "failed_process", False, None, None, None, "not_checked_interrupted"))
            with self.subTest(case="d1_self_ignored_gitignore_preserves_preignored"):
                g_cfg = ["-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]; subprocess.run(["git", "rm", "-f", "-q", "--", ".gitignore"], cwd=work, check=True); subprocess.run(["git", *g_cfg, "commit", "-q", "-m", "d1_rm_ig"], cwd=work, check=True, capture_output=True)
                (work / ".gitignore").write_text("/.gitignore\n/sub/\n", encoding="utf-8"); sub_d = work / "sub"; sub_d.mkdir(exist_ok=True); (sub_d / ".gitignore").write_text("# pre_sub_ig\n", encoding="utf-8"); (sub_d / "keep.txt").write_text("pre_keep\n", encoding="utf-8")
                rc_d1, rec_d1 = peer_agent.run_peer(target="codex", cwd=work, prompt="自忽略gitignore保护既有被忽略文件", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "d1", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('.gitignore').write_text('/.gitignore\\n',encoding='utf-8');" + ok_m))
                with mock.patch.object(peer_agent, "_git_ignored_entries", return_value=None, create=True): rc_d1e, rec_d1e = peer_agent.run_peer(target="codex", cwd=work, prompt="忽略采集失败拒止", preset="clean", binary_override=exe_cmp)
                obs_d1 = (rc_d1, rec_d1["error_code"], rec_d1["rollback_status"] in ("unavailable", "partial_failed"), (sub_d / ".gitignore").is_file() and (sub_d / ".gitignore").read_text(encoding="utf-8"), (sub_d / "keep.txt").is_file() and (sub_d / "keep.txt").read_text(encoding="utf-8"), rc_d1e, rec_d1e["error_code"])
                (work / ".gitignore").write_text("hidden.txt\n", encoding="utf-8"); subprocess.run(["git", "add", "-f", "--", ".gitignore"], cwd=work, check=True); subprocess.run(["git", *g_cfg, "commit", "-q", "-m", "d1_re_ig"], cwd=work, check=True, capture_output=True); subprocess.run(["git", "clean", "-fdqx", "-e", ".agents"], cwd=work, check=True); self.assertEqual(obs_d1, (3, "scope_violation", True, "# pre_sub_ig\n", "pre_keep\n", 2, "snapshot_unavailable"))
            with self.subTest(case="d2_allow_write_hidden_untracked_cleanup_and_residual"):
                rc_d2a, rec_d2a = peer_agent.run_peer(target="codex", cwd=work, prompt="白名单回滚暴露越界新文件清理", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "d2a", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('allowed.py').write_text('x = 7\\n',encoding='utf-8');pathlib.Path('.gitignore').write_text('hidden.txt\\nx.txt\\n',encoding='utf-8');pathlib.Path('x.txt').write_text('rogue\\n',encoding='utf-8');" + ok_m))
                obs_d2a = (rc_d2a, rec_d2a["error_code"], rec_d2a["rollback_status"], (work / "x.txt").exists(), (work / "allowed.py").read_text(encoding="utf-8"), (work / ".gitignore").read_text(encoding="utf-8")); big_x = peer_agent._GIT_HASH_MAX_BYTES + 8
                rc_d2b, rec_d2b = peer_agent.run_peer(target="codex", cwd=work, prompt="白名单回滚超限残留复检", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "d2b", f"import json,pathlib,sys;sys.stdin.read();pathlib.Path('.gitignore').write_text('hidden.txt\\nbig_x.bin\\n',encoding='utf-8');pathlib.Path('big_x.bin').write_bytes(b'Z'*{big_x});" + ok_m))
                obs_d2b = (rc_d2b, rec_d2b["error_code"], rec_d2b["rollback_status"], (work / "big_x.bin").is_file()); subprocess.run(["git", "reset", "--hard", "-q"], cwd=work, check=True); subprocess.run(["git", "clean", "-fdqx", "-e", ".agents"], cwd=work, check=True); self.assertEqual((obs_d2a, obs_d2b), ((3, "scope_violation", "rolled_back", False, "x = 7\n", "hidden.txt\n"), (3, "scope_violation", "partial_failed", True)))
            with self.subTest(case="d3_head_symref_strict_utf8"):
                ub3 = root / "ub3"; ub3.mkdir(); subprocess.run(["git", "init", "-q"], cwd=ub3, check=True, capture_output=True); (ub3 / ".git" / "HEAD").write_bytes(b"ref: refs/heads/br_\xfe\n"); hs_fe = peer_agent._git_head_state(ub3); rc_d3a, rec_d3a = peer_agent.run_peer(target="codex", cwd=ub3, prompt="非法UTF8初始HEAD拒止", preset="clean", binary_override=exe_cmp)
                (ub3 / ".git" / "HEAD").write_bytes(b"ref: refs/heads/main\n"); rc_d3b, rec_d3b = peer_agent.run_peer(target="codex", cwd=ub3, prompt="运行期篡改非法UTF8符号引用", preset="clean", binary_override=self._make_mock_cli(root, "d3b", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('.git/HEAD').write_bytes(b'ref: refs/heads/br_\\xff\\n');" + ok_m)); self.assertEqual((hs_fe, rc_d3a, rec_d3a["error_code"], rc_d3b, rec_d3b["error_code"]), (None, 2, "snapshot_unavailable", 1, "snapshot_unavailable"))
            with self.subTest(case="d4_hidden_non_H_lstat_open_vanish_race"):
                subprocess.run(["git", "update-index", "--assume-unchanged", "--", "locked.txt"], cwd=work, check=True); real_open = os.open
                with mock.patch.object(peer_agent.os, "open", side_effect=lambda p, *a, **k: (_ for _ in ()).throw(FileNotFoundError(2, "vanished")) if str(p).replace("\\", "/").endswith("/locked.txt") else real_open(p, *a, **k)): snap_d4 = peer_agent._git_worktree_snapshot(work)
                subprocess.run(["git", "update-index", "--no-assume-unchanged", "--", "locked.txt"], cwd=work, check=True); self.assertIsNone(snap_d4)
            with self.subTest(case="d5_terminal_receipt_written_interrupt_exit_sync"):
                exe_ok = self._make_mock_cli(root, "d5_ok", "import json,sys;sys.stdin.read();" + ok_m); orig_sw = peer_agent._safe_write_terminal_receipt; sw_hits: list[int] = []; seen_d5 = set((work / ".agents" / "subagent_receipts").glob("*.json"))
                def _sw_once(*a, **kw):
                    p = orig_sw(*a, **kw); sw_hits.append(1)
                    if len(sw_hits) == 1: raise peer_agent._SignalInterrupt(15)
                    return p
                with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=_sw_once), contextlib.redirect_stdout(io.StringIO()): rc_d5 = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "终态落盘后中断退出码同步"])
                r_d5 = json.loads((set((work / ".agents" / "subagent_receipts").glob("*.json")) - seen_d5).pop().read_text(encoding="utf-8")); self.assertEqual((rc_d5, r_d5["exit_code"], r_d5["error_code"]), (0, 0, None))
            with self.subTest(case="d6_runtime_value_os_error_exit_code_1_aligned"):
                obs_d6 = []
                for exc_6 in (ValueError("bad_stream"), OSError("bad_io")):
                    seen_d6 = set((work / ".agents" / "subagent_receipts").glob("*.json"))
                    with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(peer_agent, "_extract_stream_info", side_effect=exc_6), contextlib.redirect_stdout(io.StringIO()): rc_d6 = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "运行期异常退出码对齐"])
                    r_d6 = json.loads((set((work / ".agents" / "subagent_receipts").glob("*.json")) - seen_d6).pop().read_text(encoding="utf-8")); self._assert_receipt_contract(r_d6); obs_d6.append((rc_d6, r_d6["exit_code"], r_d6["error_code"], r_d6["error_detail"]))
                with contextlib.redirect_stdout(io.StringIO()): rc_pre = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "work", "--allow-write", "../bad", "--prompt", "启动前参数错误"])
                self.assertEqual((obs_d6, rc_pre), ([(1, 1, "internal_error", "internal_error: ValueError"), (1, 1, "internal_error", "internal_error: OSError")], 2))
            with self.subTest(case="e1_reignored_new_file_cleanup_and_exact_ls_ignored"):
                rc_e1a, rec_e1a = peer_agent.run_peer(target="codex", cwd=work, prompt="恢复gitignore后清理被重新忽略新文件", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "e1a", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('.gitignore').write_text('',encoding='utf-8');pathlib.Path('hidden.txt').write_text('rogue_h\\n',encoding='utf-8');" + ok_m))
                obs_e1a = (rc_e1a, rec_e1a["rollback_status"], (work / "hidden.txt").exists(), (work / ".gitignore").read_text(encoding="utf-8")); (work / "hidden.txt").unlink(missing_ok=True); g_e1 = ["-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]; (work / ".gitignore").write_text("hidden.txt\n/sub/\n", encoding="utf-8"); subprocess.run(["git", *g_e1, "commit", "-q", "-am", "e1_sub"], cwd=work, check=True, capture_output=True)
                kp_s = work / "sub" / "keep.secret"; kp_s.parent.mkdir(exist_ok=True); kp_s.write_text("keep\n", encoding="utf-8"); rc_e1b, rec_e1b = peer_agent.run_peer(target="codex", cwd=work, prompt="同目录既有忽略与越界新建区分", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "e1b", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('.gitignore').write_text('hidden.txt\\n',encoding='utf-8');pathlib.Path('sub/rogue.secret').write_text('r1\\n',encoding='utf-8');" + ok_m))
                obs_e1b = (rc_e1b, rec_e1b["rollback_status"], kp_s.is_file() and kp_s.read_text(encoding="utf-8"), (work / "sub" / "rogue.secret").exists()); (work / "sub" / "rogue.secret").unlink(missing_ok=True); rc_e1c, rec_e1c = peer_agent.run_peer(target="codex", cwd=work, prompt="未改gitignore夹带新建被忽略越界文件", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "e1c", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('locked.txt').write_text('bad\\n',encoding='utf-8');pathlib.Path('sub/rogue2.secret').write_text('r2\\n',encoding='utf-8');" + ok_m))
                obs_e1c = (rc_e1c, rec_e1c["rollback_status"], kp_s.is_file(), (work / "sub" / "rogue2.secret").exists()); (work / ".gitignore").write_text("hidden.txt\n", encoding="utf-8"); subprocess.run(["git", *g_e1, "commit", "-q", "-am", "e1_restore"], cwd=work, check=True, capture_output=True); subprocess.run(["git", "clean", "-fdqx", "-e", ".agents"], cwd=work, check=True); self.assertEqual((obs_e1a, obs_e1b, obs_e1c), ((3, "rolled_back", False, "hidden.txt\n"), (3, "rolled_back", "keep\n", False), (3, "rolled_back", True, False)))
            with self.subTest(case="e2_plain_work_corrupt_git_not_rejected_by_ignored_probe"):
                bad_g = root / "bad_git"; bad_g.mkdir(); subprocess.run(["git", "init", "-q"], cwd=bad_g, check=True, capture_output=True); (bad_g / ".git" / "index").write_bytes(b"CORRUPT_INDEX"); rc_e2, rec_e2 = peer_agent.run_peer(target="codex", cwd=bad_g, prompt="普通work容忍损坏git", preset="work", binary_override=exe_ok); self.assertEqual((rc_e2, rec_e2["error_code"]), (0, None))
            with self.subTest(case="e3_hidden_non_H_post_read_lstat_samestat_race"):
                subprocess.run(["git", "update-index", "--assume-unchanged", "--", "locked.txt"], cwd=work, check=True); st_l = (work / "locked.txt").lstat(); real_rd = os.read
                def _rd_bump(fd: int, n: int) -> bytes:
                    b = real_rd(fd, n); (os.utime(work / "locked.txt", ns=(st_l.st_atime_ns, st_l.st_mtime_ns + 1_000_000)) if b == b"original\n" else None); return b
                with mock.patch.object(peer_agent.os, "read", side_effect=_rd_bump): snap_e3 = peer_agent._git_worktree_snapshot(work)
                subprocess.run(["git", "update-index", "--no-assume-unchanged", "--", "locked.txt"], cwd=work, check=True); self.assertIsNone(snap_e3)
            with self.subTest(case="e4_head_moved_precedes_snap_check_failed"):
                exe_hm = self._make_mock_cli(root, "e4_hm", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','-c','commit.gpgSign=false','-c','user.name=T','-c','user.email=t@e','commit','--allow-empty','-q','-m','hm'],check=True);" + ok_m); v_hm = f'"{sys.executable}" -B -c "import subprocess;subprocess.run([\'git\',\'-c\',\'commit.gpgSign=false\',\'-c\',\'user.name=T\',\'-c\',\'user.email=t@e\',\'commit\',\'--allow-empty\',\'-q\',\'-m\',\'vhm\'],check=True)"'; obs_e4 = []
                for kw4 in ({"preset": "clean"}, {"preset": "work", "allow_write": ["allowed.py"]}, {"preset": "work", "isolated_candidate": True}):
                    with mock.patch.object(peer_agent, "_index_identity", side_effect=[b"i0", None]): rc4, rec4 = peer_agent.run_peer(target="codex", cwd=work, prompt="HEAD越界优先于快照失败", binary_override=exe_hm, **kw4); obs_e4.append((rc4, rec4["error_code"], rec4["rollback_status"]))
                for kw4v in ({"preset": "work", "allow_write": ["allowed.py"]}, {"preset": "work", "isolated_candidate": True}):
                    with mock.patch.object(peer_agent, "_index_identity", side_effect=[b"i0", b"i0", None]): rc4v, rec4v = peer_agent.run_peer(target="codex", cwd=work, prompt="自检HEAD越界优先于快照失败", verify_cmd=v_hm, binary_override=exe_ok, **kw4v); obs_e4.append((rc4v, rec4v["error_code"], rec4v["rollback_status"]))
                self.assertEqual(obs_e4, [(1, "readonly_violation", "unavailable"), (3, "scope_violation", "unavailable"), (1, "candidate_changed", "unavailable"), (3, "scope_violation", "unavailable"), (1, "candidate_changed", "unavailable")])
            with self.subTest(case="e5_exclusive_json_cleanup_strict_readback_and_except_interrupt_sync"):
                excl_p, excl_ok, real_fdo, cdir = root / "excl_zero.json", root / "excl_ok.json", os.fdopen, work / ".cae" / "cloud_status"; cdir.mkdir(parents=True, exist_ok=True)
                _BoomFp = type("_BoomFp", (), {"__init__": lambda s, fp: setattr(s, "_fp", fp), "write": lambda s, _b: (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)), "close": lambda s: s._fp.close()})
                with mock.patch.object(peer_agent.os, "fdopen", side_effect=lambda fd, mode, *a, **k: _BoomFp(real_fdo(fd, mode, *a, **k))): self.assertRaises(peer_agent._SignalInterrupt, peer_agent._write_exclusive_json, excl_p, {"k": 1})
                with mock.patch.object(peer_agent.os, "link", side_effect=OSError(1, "nolink")): peer_agent._write_exclusive_json(excl_ok, {"k": 2}); sw_e5: list[int] = []; loc_d5 = peer_agent._local_state_receipt_dir(work); seen_e5a = set(loc_d5.glob("*.json")) | set((work / ".agents" / "subagent_receipts").glob("*.json")); seen_proj = set(cdir.glob("*.json")); real_awt = core.atomic_write_text; orig_sw5 = peer_agent._safe_write_terminal_receipt
                _sw_e5 = lambda p, payload, **kw: (sw_e5.append(1), Path(p).write_text("[" * 50_000, encoding="utf-8"), core.atomic_write_json(loc_d5 / Path(p).name, {**payload, "receipt_file": str(loc_d5 / Path(p).name)}), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)) if len(sw_e5) == 1 else (loc_d5 / Path(p).name))[3]
                with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(peer_agent, "_extract_stream_info", side_effect=ValueError("stream_err")), mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=_sw_e5), contextlib.redirect_stdout(io.StringIO()): rc_e5a = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "异常落盘中断同步"])
                r_e5a = json.loads((set(loc_d5.glob("*.json")) - seen_e5a).pop().read_text(encoding="utf-8")); proj_5a = [json.loads(p.read_text(encoding="utf-8")) for p in (set(cdir.glob("*.json")) - seen_proj) if p.name.endswith("_finished.json")]; [p.unlink(missing_ok=True) for p in (work / ".agents" / "subagent_receipts").glob("*.json") if p.read_text(encoding="utf-8").startswith("[[")]; seen_e5b = set((work / ".agents" / "subagent_receipts").glob("*.json")); _corrupt_then_sig = lambda p, *a, **k: (Path(p).with_suffix(".json").write_text("[]", encoding="utf-8"), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15))) if str(p).endswith(".md") else real_awt(p, *a, **k)
                with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(core, "atomic_write_text", side_effect=_corrupt_then_sig), contextlib.redirect_stdout(io.StringIO()): rc_e5b = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "残缺数组JSON覆盖修复"])
                r_e5b = json.loads((set((work / ".agents" / "subagent_receipts").glob("*.json")) - seen_e5b).pop().read_text(encoding="utf-8")); sw_fin: list[int] = []; seen_e5c = set((work / ".agents" / "subagent_receipts").glob("*.json")); _sw_fin = lambda p, payload, **kw: (sw_fin.append(1), (_ for _ in ()).throw(OSError("busy")) if len(sw_fin) == 1 else (orig_sw5(p, payload, **kw), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)))[0])[1]
                with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(peer_agent, "_extract_stream_info", side_effect=ValueError("fin_err")), mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=_sw_fin), contextlib.redirect_stdout(io.StringIO()): rc_e5c = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "finally内部信号退出码同步"])
                r_e5c = json.loads((set((work / ".agents" / "subagent_receipts").glob("*.json")) - seen_e5c).pop().read_text(encoding="utf-8")); rem_run = list((work / ".agents" / "subagent_receipts").glob("*.running.json")); self.assertEqual((excl_p.exists(), json.loads(excl_ok.read_text(encoding="utf-8"))["k"], list(root.glob(".excl_*.tmp")), rc_e5a, r_e5a["exit_code"], len(proj_5a) == 1 and proj_5a[0].get("exit_code"), rc_e5b, isinstance(r_e5b, dict) and r_e5b.get("exit_code"), rc_e5c, r_e5c["exit_code"], rem_run), (False, 2, [], 1, 1, 1, 130, 130, 1, 1, []))
            with self.subTest(case="f1_ignored_receipt_self_ignored_nested_gitignore_and_missing_preignored"):
                g_f1 = ["-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]; (work / ".gitignore").write_text("*.secret\n/sub/.gitignore\n.agents/\n", encoding="utf-8"); subprocess.run(["git", *g_f1, "commit", "-q", "-am", "f1_ig"], cwd=work, check=True, capture_output=True); sec_f = work / "sub" / "data.secret"; sec_f.parent.mkdir(exist_ok=True); sec_f.write_text("keep\n", encoding="utf-8"); sec2 = work / "sub2" / "s.secret"; sec2.parent.mkdir(exist_ok=True); sec2.write_text("k2\n", encoding="utf-8"); rc_f1a, rec_f1a = peer_agent.run_peer(target="codex", cwd=work, prompt="自忽略嵌套gitignore与被忽略回执保护", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "f1a", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('sub2/.gitignore').write_text('/.gitignore\\n!*.secret\\n',encoding='utf-8');" + ok_m))
                rc_f1b, rec_f1b = peer_agent.run_peer(target="codex", cwd=work, prompt="重忽略嵌套gitignore暴露新文件清理", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "f1b", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('.gitignore').write_text('',encoding='utf-8');pathlib.Path('sub/.gitignore').write_text('*.tmp\\n',encoding='utf-8');pathlib.Path('sub/new.tmp').write_text('t\\n',encoding='utf-8');" + ok_m)); sec_fb = sec_f.read_text(encoding="utf-8"); rc_f1c, rec_f1c = peer_agent.run_peer(target="codex", cwd=work, prompt="删除既有被忽略文件报partial_failed", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "f1c", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('locked.txt').write_text('bad\\n',encoding='utf-8');pathlib.Path('sub/data.secret').unlink();" + ok_m))
                obs_f1 = ((rc_f1a, rec_f1a["rollback_status"], Path(rec_f1a["stream_log"]).is_file(), (work / "sub2" / ".gitignore").exists(), sec2.read_text(encoding="utf-8")), (rc_f1b, rec_f1b["rollback_status"], (work / "sub" / ".gitignore").exists(), (work / "sub" / "new.tmp").exists(), sec_fb), (rc_f1c, rec_f1c["rollback_status"], Path(rec_f1c["stream_log"]).is_file(), (work / "locked.txt").read_bytes())); (work / ".gitignore").write_text("hidden.txt\n", encoding="utf-8"); subprocess.run(["git", *g_f1, "commit", "-q", "-am", "f1_end"], cwd=work, check=True, capture_output=True); subprocess.run(["git", "clean", "-fdqx", "-e", ".agents"], cwd=work, check=True); self.assertEqual(obs_f1, ((3, "rolled_back", True, False, "k2\n"), (3, "rolled_back", False, False, "keep\n"), (3, "partial_failed", True, b"original\n")))
            with self.subTest(case="f2_git_root_none_guard_confirmed_idx_over_snap_fail_and_verify_quota_guard"):
                with mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value={}), mock.patch.object(peer_agent, "_resolve_git_root", return_value=None): rc_f2a, rec_f2a = peer_agent.run_peer(target="codex", cwd=work, prompt="无git_root拒止", preset="work", isolated_candidate=True, binary_override=exe_ok)
                h0, i0 = peer_agent._git_head_state(work), peer_agent._index_identity(work); exe_rmi = self._make_mock_cli(root, "f2_rmi", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','rm','--cached','-q','locked.txt'],check=True);" + ok_m); exe_qe = self._make_mock_cli(root, "f2_qe", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('allowed.py').write_text('x = 5\\n',encoding='utf-8');print(json.dumps({'type':'error','message':'Your account doesn\\'t have an eligible Pro plan.'}));sys.exit(1)\n"); obs_f2 = [(rc_f2a, rec_f2a["error_code"])]
                for kw2, hs_seq in (({"preset": "work", "allow_write": ["allowed.py"], "binary_override": exe_rmi}, [h0, None]), ({"preset": "clean", "binary_override": exe_rmi}, [h0, None]), ({"preset": "work", "allow_write": ["allowed.py"], "verify_cmd": "git rm --cached -q locked.txt", "binary_override": exe_ok}, [h0, h0, None])):
                    with mock.patch.object(peer_agent, "_git_head_state", side_effect=hs_seq): rc2, rec2 = peer_agent.run_peer(target="codex", cwd=work, prompt="已确认索引违规优先", **kw2); subprocess.run(["git", "reset", "-q"], cwd=work, check=True); obs_f2.append((rc2, rec2["error_code"]))
                with mock.patch.object(peer_agent, "_index_identity", side_effect=[i0, i0, None]): rc_f2q, rec_f2q = peer_agent.run_peer(target="codex", cwd=work, prompt="自检快照失败保留配额错误", preset="work", isolated_candidate=True, verify_cmd=v_hm, binary_override=exe_qe); subprocess.run(["git", "reset", "--hard", "-q"], cwd=work, check=True); self.assertEqual((*obs_f2, (rc_f2q, rec_f2q["error_code"], rec_f2q["verdict"])), ((2, "snapshot_unavailable"), (3, "scope_violation"), (1, "readonly_violation"), (3, "scope_violation"), (1, "quota_exhausted", "stopped_quota_or_auth")))
            def _ctx(fn, *cms):
                with contextlib.ExitStack() as es: [es.enter_context(c) for c in cms]; return fn()
            with self.subTest(case="g1_v13_half_fail_self_ignored_and_rename_preserve"): exe_si = self._make_mock_cli(root, "g_si", "import json,pathlib,sys;sys.stdin.read();d=pathlib.Path('sub_new');d.mkdir(exist_ok=True);(d/'.gitignore').write_text('*\\n',encoding='utf-8');(d/'evil.py').write_text('x=1\\n',encoding='utf-8');" + ok_m); g_g = ["-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]; rc_g1, rec_g1 = _ctx(lambda: peer_agent.run_peer(target="codex", cwd=work, prompt="只读半失败拒止", preset="clean", binary_override=exe_ok), mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value={}), mock.patch.object(peer_agent, "_resolve_git_root", return_value=None)); rc_g2a, rec_g2a = peer_agent.run_peer(target="codex", cwd=work, prompt="只读自忽略逃逸", preset="clean", binary_override=exe_si); [q.unlink(missing_ok=True) for q in (work / "sub_new" / "evil.py", work / "sub_new" / ".gitignore")]; (work / "sub_new").rmdir() if (work / "sub_new").exists() else None; rc_g2b, rec_g2b = peer_agent.run_peer(target="codex", cwd=work, prompt="白名单自忽略回滚", preset="work", allow_write=["allowed.py"], binary_override=exe_si); sub_gone = not (work / "sub_new").exists(); [q.unlink(missing_ok=True) for q in (work / "sub_new" / "evil.py", work / "sub_new" / ".gitignore")]; (work / "sub_new").rmdir() if (work / "sub_new").exists() else None; (work / ".gitignore").write_text("hidden.txt\n*.secret\n", encoding="utf-8"); subprocess.run(["git", *g_g, "commit", "-q", "-am", "g_ig"], cwd=work, check=True, capture_output=True); (work / "a.secret").write_text("only_copy\n", encoding="utf-8"); rc_g3, rec_g3 = peer_agent.run_peer(target="codex", cwd=work, prompt="改名保唯一副本", preset="work", allow_write=["allowed.py"], binary_override=self._make_mock_cli(root, "g_rn", "import json,pathlib,sys;sys.stdin.read();pathlib.Path('a.secret').rename('b.secret');" + ok_m)); b_kept = (work / "b.secret").is_file() and (work / "b.secret").read_text(encoding="utf-8"); (work / "a.secret").unlink(missing_ok=True); (work / "b.secret").unlink(missing_ok=True); (work / ".gitignore").write_text("hidden.txt\n", encoding="utf-8"); subprocess.run(["git", *g_g, "commit", "-q", "-am", "g_end"], cwd=work, check=True, capture_output=True); self.assertEqual(((rc_g1, rec_g1["error_code"]), (rc_g2a, rec_g2a["error_code"]), (rc_g2b, rec_g2b["error_code"], rec_g2b["rollback_status"], sub_gone), (rc_g3, rec_g3["error_code"], rec_g3["rollback_status"] in ("partial_failed", "unavailable"), b_kept)), ((2, "snapshot_unavailable"), (1, "readonly_violation"), (3, "scope_violation", "rolled_back", True), (3, "scope_violation", True, "only_copy\n")))
            with self.subTest(case="g2_v13_excl_json_receipt_repair_running_projection_and_main_sig"): p_ex = root / "g_excl.json"; peer_agent._write_exclusive_json(p_ex, {"s": "a\ud800b"}); real_lex, real_awt_g, orig_pf, orig_sig = os.path.lexists, core.atomic_write_text, peer_agent._project_finished, peer_agent.signal.signal; _ctx(lambda: self.assertRaises(FileExistsError, peer_agent._write_exclusive_json, p_ex, {"s": "over"}), mock.patch.object(peer_agent.os.path, "lexists", side_effect=lambda q: False if Path(q).name == "g_excl.json" else real_lex(q)), mock.patch.object(peer_agent.os, "link", side_effect=OSError(1, "nolink"))); seen_g5 = set((work / ".agents" / "subagent_receipts").glob("*.json")); _p_sig = lambda p, *a, **k: (Path(p).with_suffix(".json").write_text('{"status":"completed","exit_code":0,"timestamp":"t"}', encoding="utf-8"), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15))) if str(p).endswith(".md") else real_awt_g(p, *a, **k); cb_m = lambda: mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}); m_args = ["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "v13终态收敛"]; rc_g5 = _ctx(lambda: peer_agent.main(m_args), cb_m(), mock.patch.object(core, "atomic_write_text", side_effect=_p_sig), contextlib.redirect_stdout(io.StringIO())); r_g5 = json.loads((set((work / ".agents" / "subagent_receipts").glob("*.json")) - seen_g5).pop().read_text(encoding="utf-8")); self._assert_receipt_contract(r_g5); rc_g6, _ = _ctx(lambda: peer_agent.run_peer(target="codex", cwd=work, prompt="落盘全败清理running", preset="clean", binary_override=exe_ok), mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=OSError("disk_full"))); run_left = list((work / ".agents" / "subagent_receipts").glob("*.running.json")); cdir.mkdir(parents=True, exist_ok=True); seen_cf = set(cdir.glob("*_finished.json")); pf_n: list[int] = []; rc_g7a = _ctx(lambda: peer_agent.main(m_args), cb_m(), mock.patch.object(peer_agent, "_project_finished", side_effect=lambda *a, **k: (pf_n.append(1), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)) if len(pf_n) == 1 else orig_pf(*a, **k))[1]), contextlib.redirect_stdout(io.StringIO())); n_cf7a = len(set(cdir.glob("*_finished.json")) - seen_cf); rc_g7b = _ctx(lambda: peer_agent.main(m_args), cb_m(), mock.patch("builtins.print", side_effect=peer_agent._SignalInterrupt(15))); rc_g7c = _ctx(lambda: peer_agent.main(m_args), cb_m(), mock.patch.object(peer_agent.signal, "signal", side_effect=lambda s, h: orig_sig(s, h) if getattr(h, "__name__", "") == "_on_term_signal" else (orig_sig(s, h), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)))[0]), contextlib.redirect_stdout(io.StringIO())); self.assertEqual((json.loads(p_ex.read_text(encoding="utf-8"))["s"], p_ex.lstat().st_nlink, rc_g5, r_g5["exit_code"], rc_g6, run_left, rc_g7a, n_cf7a, rc_g7b, rc_g7c), ("a?b", 1, 130, 130, 1, [], 0, 1, 0, 0))

if __name__ == "__main__":
    unittest.main()

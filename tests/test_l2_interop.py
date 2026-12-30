# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L2 跨端协作单元测试：Schema v2 动态子集核对、双约束分片预算、合约退出码、五端真流遥测、越界回滚与 R6 核验。"""
from __future__ import annotations
import ast, contextlib, importlib, inspect, io, json, os, re, shlex
import sqlite3, subprocess, sys, tempfile, time, unittest
from functools import cache, partial
from pathlib import Path
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path: sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l2_interop import catalog, peer_agent, r6_verify, select_card, slice_budget
ATTACKS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"
PROFILE_PATH = REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json"
SKILL_MD_PATH = REPO_ROOT / "template" / "skills" / "cae-interop" / "SKILL.md"
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset({"test_posix_orphan_grandchild_pgid_sigkill", "test_posix_selection_card_uid_dir_mode"})
def _mkdir(path: Path, *, exist_ok=False) -> Path:
    path.mkdir(parents=True, exist_ok=exist_ok)
    return path
class TestL2Interop(unittest.TestCase):
    EQUIVALENCE_CONSOLIDATED_MAP = {"TestL2Interop.test_fixture_cli_selftests": [
        "TestL2Interop.test_fixture_r6_verify_vectors_and_cli_selftest",
        "TestL2Interop.test_fixture_slice_budget_vectors_and_cli_selftest",
    ]}
    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止无白名单 skipTest: {self._testMethodName}")
        self.skipTest(reason)
    def _make_mock_cli(self, directory: Path, name: str, script_body: str) -> str:
        script = directory / f"{name}.py"
        script.write_text(script_body, encoding="utf-8", newline="\n")
        win = os.name == "nt"
        wrapper = directory / (f"{name}.cmd" if win else name)
        cmd = f'"{sys.executable}" -B -X utf8 "{script}"' if win else shlex.join([sys.executable, "-B", "-X", "utf8", str(script)])
        wrapper.write_text(f'@{cmd} %*\r\n' if win else f'#!/bin/sh\nexec {cmd} "$@"\n', encoding="utf-8")
        if not win:
            wrapper.chmod(0o755)
        return str(wrapper)
    def _peer_catalog(self, model="gpt-6.3-astra", effort="max"):
        return mock.patch.multiple(catalog, probe_auth_readiness=mock.MagicMock(return_value={"ready": True, "hint": "ok"}),
                                   resolve_model_and_effort=mock.MagicMock(return_value=(model, effort, "profile")))
    @contextlib.contextmanager
    def _isolated_home(self, root: Path):
        keys = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PATH", "LANG", "LC_ALL", "TZ")
        tmp = _mkdir(root / "tmp", exist_ok=True)
        env = dict({k: os.environ[k] for k in keys if k in os.environ}, HOME=str(root), USERPROFILE=str(root), TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp),
                   LOCALAPPDATA=str(root / "local"), APPDATA=str(root / "app"), CODEX_HOME=str(root / "codex"), CLAUDE_CONFIG_DIR=str(root / "claude"), DSH_HOME=str(root / "dsh"),
                   XDG_STATE_HOME=str(root / "state"), XDG_CONFIG_HOME=str(root / "cfg"), XDG_DATA_HOME=str(root / "data"), XDG_CACHE_HOME=str(root / "cache"),
                   OPENCODE_CONFIG_DIR=str(root / "oc_cfg"), OPENCODE_DATA_DIR=str(root / "oc_data"), UGUARD_RECEIPT_STATE_DIR=str(root / "receipts"),
                   UGUARD_PEER_DEPTH="0", CAE_HARNESS_DEPTH="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(root))
        with (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(Path, "home", return_value=root),
              mock.patch.object(tempfile, "tempdir", env["TMPDIR"])):
            yield root
    @contextlib.contextmanager
    def _git_workspace(self):
        with tempfile.TemporaryDirectory(prefix="test-l2-git-") as tmp, self._isolated_home(Path(tmp).resolve()) as root, self._peer_catalog():
            work, hooks = _mkdir(root / "repo"), _mkdir(root / "empty-hooks")
            cmd = ["git", "-c", f"core.hooksPath={hooks}", "-c", "commit.gpgSign=false", "-c", "user.name=Test", "-c", "user.email=test@example.com"]
            files = {".gitignore": b"hidden.txt\n", "allowed.py": b"x = 1\n", "locked.txt": b"original\n"}
            for name, data in files.items():
                (work / name).write_bytes(data)
            for args in (("init", "-q"), ("add", "--", *files), ("commit", "-q", "-m", "init")):
                subprocess.run([*cmd, *args], cwd=work, check=True, capture_output=True)
            yield root, work
    def _assert_receipt_contract(self, receipt: dict[str, object]) -> None:
        missing = [k for k in core.SUBAGENT_RECEIPT_KEYS if k not in receipt]
        self.assertEqual(missing, [], f"回执缺少 SUBAGENT_RECEIPT_KEYS 字段: {missing}")
        self.assertIs(type(receipt["exit_code"]), int)
        self.assertIn(receipt["exit_code"], core.PEER_EXIT_CODES)
    def _read_receipt(self, work: Path, seen=frozenset(), *, readonly=False):
        if readonly:
            self.assertFalse((work / ".agents").exists())
        paths = set(peer_agent._receipt_dir(work).glob("*.json")) - seen
        self.assertEqual(len(paths), 1, paths)
        return json.loads(paths.pop().read_text(encoding="utf-8"))
    def test_no_unallowlisted_skiptest_and_test_file_line_budget(self) -> None:
        src_text = Path(__file__).read_text(encoding="utf-8")
        self.assertLessEqual(len(src_text.splitlines()), 835, "test_l2_interop.py 必须控制在 835 行以内")
        def unique(items, label):
            if len(items) != 1: self.fail(f"{label} 必须恰好出现一次，实际为 {len(items)} 次")
            return items[0]
        def self_calls(fn, target):
            pending = fn.body.copy()
            while pending:
                match n := pending.pop():
                    case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef() | ast.Lambda(): continue
                    case ast.Call(func=ast.Attribute(value=ast.Name(id="self"), attr=name)) if name == target: yield n
                pending.extend(ast.iter_child_nodes(n))
        tree = ast.parse(src_text)
        top_cls = unique([n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "TestL2Interop"], "顶层 TestL2Interop")
        methods = [fn for fn in top_cls.body if isinstance(fn, ast.FunctionDef)]
        helper_fn = unique([fn for fn in methods if fn.name == "_platform_skip"], "直属方法 _platform_skip")
        allow_fns = [fn for fn in methods if fn.name in PLATFORM_SKIP_ALLOWLIST]
        call = unique(list(self_calls(helper_fn, "skipTest")), "辅助方法中的 self.skipTest 调用")
        allowed_ids = {id(helper_fn), id(call.func), *(id(c.func) for fn in allow_fns for c in self_calls(fn, "_platform_skip"))}
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): names = {n.name}
            elif isinstance(n, ast.alias): names = {n.name.rsplit(".", 1)[-1], n.asname}
            else: names = {getattr(n, "id", None), getattr(n, "attr", None)}
            if names & {"skip", "skipIf", "skipUnless", "SkipTest"} or (names & {"skipTest", "_platform_skip"} and id(n) not in allowed_ids):
                self.fail(f"第 {n.lineno} 行使用了未获准的跳过标识符 {names - {None}}")
    def test_fleet_profile_schema_v2_and_skill_frontmatter_budget(self) -> None:
        raw_text = PROFILE_PATH.read_text(encoding="utf-8"); lines = raw_text.splitlines()
        self.assertLessEqual(len(lines), 220, f"fleet_profile.json 行数超出 220 上限: {len(lines)}")
        profile = json.loads(raw_text)
        self.assertEqual(profile["schema_version"], 2)
        for key in ("clients", "model_families", "selection_policy"): self.assertIsInstance(profile.get(key), dict, key)
        self.assertNotIn("subscription_matrix", profile); self.assertNotIn("agy_retiring_patterns", raw_text)
        for client, model, window in (("claude", "deepseek-flash", 200_000), ("claude", "deepseek-flash[1m]", 1_048_576), ("claude", "deepseek-flash[1m]-x#low", 200_000), ("claude", "deepseek-flash[1m]#low", 1_048_576), ("agy", "gemini-3.5-flash-lite", 512_000), ("agy", "gemini-flash-lite-latest", 512_000)):
            self.assertEqual(catalog.resolve_effective_net_window(client, model, profile=profile), window)
        shadow_prof = {"model_families": {"gemini-x": {"clients": ["agy"], "effective_net_window_tokens": 125_000}, "gemini-x-high": {"clients": ["opencode"], "effective_net_window_tokens": 999_000}, "m-neg": {"clients": ["opencode"], "opencode_net_window_tokens": -1, "input_window": 100_000}}}; cl_prof = {"clients": {"claude": {"tagged_1m_net_window_tokens": 750_000, "untagged_net_window_tokens": 250_000}}, "model_families": {"m-cap[1m]": {"clients": ["claude"], "effective_net_window_tokens": 400_000}, "m-un": {"clients": ["claude"], "claude_untagged_net_window_tokens": 320_000}}}
        self.assertEqual((catalog.resolve_effective_net_window("agy", "gemini-x-high", profile=shadow_prof), catalog.resolve_effective_net_window("opencode", "google-ai-plan/gemini-x-high", profile=shadow_prof), catalog.resolve_effective_net_window("opencode", "openai/m-neg", profile=shadow_prof)), (125_000, 999_000, 100_000)); self.assertEqual(tuple(catalog.resolve_effective_net_window("claude", m, profile=cl_prof) for m in ("any[1m]", "m-cap[1m]", "any", "m-un")), (750_000, 400_000, 250_000, 320_000)); self.assertEqual((catalog.resolve_effective_net_window("claude", "", profile=cl_prof), *(catalog.resolve_effective_net_window("claude", m, profile={"clients": {"claude": {"default_net_window_tokens": 100_000}}}) for m in ("", "any")), *(catalog.resolve_model_and_effort("claude", q, "", profile_path=PROFILE_PATH, cc_snapshot={"effective_model": "deepseek-flash[1m]#none"})[:2] for q in ("", "deepseek-flash[1m]")), *(catalog.resolve_model_and_effort("opencode", q, "", profile_path=PROFILE_PATH, opencode_auth={"ready_providers": ["google-ai-plan"], "provider_sources": {"google-ai-plan": ["env:GEMINI_API_KEY"]}, "config_model": "google-ai-plan/gemini-4-carbon#xhigh"})[:2] for q in ("", "google-ai-plan/gemini-4-carbon"))), (250_000, 100_000, 100_000, ("deepseek-flash[1m]", "max"), ("deepseek-flash[1m]", "max"), ("google-ai-plan/gemini-4-carbon", "high"), ("google-ai-plan/gemini-4-carbon", "high")))
        with tempfile.TemporaryDirectory(prefix="test-l2-win-") as tmp:
            astra = "gpt-6.3-astra"
            default, expanded = (_mkdir(Path(tmp) / name) for name in ("codex_default", "codex_expanded"))
            (expanded / "config.toml").write_text("model_context_window = 872000\n", encoding="utf-8")
            codex_window = partial(catalog.resolve_effective_net_window, "codex", profile=profile)
            for home, model, window in ((default, astra, 258_400), (default, "gpt-6.2-sol", 475_000), (expanded, astra, 828_400)):
                self.assertEqual(codex_window(model, codex_home=home), window)
            self.assertEqual(codex_window(astra, codex_home=expanded, ignore_user_config=True), 258_400)
            # 合法档位分别验证自动选型与指定模型，不支持或非法的档位回退至 max。
            for model, tier, expected, requests in (*((astra, t, t, ("", astra)) for t in ("persistent", "ultra", "max")),
                ("gpt-6-luna", "persistent", "max", ("gpt-6-luna",)), (astra, "invalid_custom_tier", "max", (astra,))):
                with self.subTest(model=model, tier=tier):
                    case_root = _mkdir(Path(tmp).resolve() / f"{model}-{tier}"); home = _mkdir(case_root / "codex_cfg")
                    with self._isolated_home(case_root), mock.patch.dict(os.environ, CODEX_HOME=str(home), CAE_SKIP_LIVE_CLI_MODELS="1"):
                        (home / "config.toml").write_text(f'model = "{model}"\nmodel_reasoning_effort = "{tier}"\n', encoding="utf-8")
                        for requested in requests:
                            chosen, effort, _ = catalog.resolve_model_and_effort("codex", requested, "", profile_path=PROFILE_PATH)
                            self.assertEqual((chosen, effort), (model, expected))
        fm = SKILL_MD_PATH.read_text(encoding="utf-8").split("---\n", 2)[1]
        desc = " ".join(s.strip() for s in fm.splitlines() if s.strip() and not s.startswith(("name:", "description:")))
        self.assertGreater(len(desc), 20)
        self.assertLessEqual(len(desc), 240)
        self.assertRegex(desc, re.compile(r"(?:勿加载|切勿加载|严禁加载|无需加载|无需启用|不用于|不适用|勿在|Don't use|Do not use)"))
        self.assertFalse(hasattr(catalog, "_OPENCODE_DEFAULT_ALIASES") or hasattr(catalog, "_OPENCODE_BUILTIN_PROVIDER_MODELS"))
        oc_provs, oc_aliases = catalog._derive_opencode_catalog_from_profile(profile)
        self.assertEqual(list(oc_provs.keys()), ["openai", "google-ai-plan", "deepseek", "opencode"])
        oc_auto = {it["slug"]: it["auto_selectable"] for grp in oc_provs.values() for it in grp}
        neon, helium, free = "google-ai-plan/gemini-4-neon", "google-ai-plan/gemini-helium", "opencode/deepseek-v4.1-flash-free"
        self.assertEqual((oc_auto["openai/gpt-6.3-astra"], oc_auto[neon], oc_auto[helium], oc_auto[free]), (True, True, False, False))
        for k, v in (("astra", "openai/gpt-6.3-astra"), ("neon", neon), ("helium", helium), ("flash", "deepseek/deepseek-flash"), ("free", free), ("deepseek-free", free)): self.assertEqual(oc_aliases.get(k), v, k)
        for tok in ("latest", "best", "auto", "default", "最新", "最高"): self.assertNotIn(tok, oc_aliases)
    def test_live_cli_dynamic_subset_reconciliation_and_zero_silent_erasure(self) -> None:
        with (tempfile.TemporaryDirectory(prefix="test-l2-live-probe-") as ptmp, self._isolated_home(Path(ptmp).resolve()),
              mock.patch.object(catalog, "probe_live_cli_models", cache(catalog.probe_live_cli_models))):
            fleet = catalog.discover_fleet(profile_path=PROFILE_PATH, probe_live_cli=True)
            for cid in ("agy", "codex", "opencode"):
                entry = fleet["clients"][cid]
                ok, items = catalog.probe_live_cli_models(cid, str(entry["cli_path"])) if entry["installed"] and entry["cli_path"] else (False, ())
                self.assertEqual(entry["discovery_completeness"], "complete" if ok else "unprobed", cid)
                if ok:
                    self.assertEqual(entry["missing_live_models"], [], f"{cid} 存在被静默抹除的现役 CLI 模型")
                    discovered = {m["slug"] for m in entry["models"]}
                    for item in items: self.assertIn(item["slug"], discovered)
            for cid in ("claude", "dsh"): self.assertEqual(fleet["clients"][cid]["discovery_completeness"], "unprobed")
        with tempfile.TemporaryDirectory(prefix="test-l2-live-cat-") as tmp:
            root = Path(tmp).resolve()
            agy = ("gemini-4-neon-high\tGemini Neon (High)\ngemini-4-neon-xhigh\tGemini Neon (XHigh)\n"
                   "gemini-4-carbon-high\tGemini Carbon (High)\ngemini-4-hydrogen-low\tGemini Hydrogen (Low)\n"
                   "gemini-helium-high\tGemini Helium (High)\ngemini-pro-orchestrator-neon\tOrchestrator (Neon)\n"
                   "gemini-pro-orchestrator\tOrchestrator (Carbon)\nclaude-opus-5-5-high\tClaude Opus 5.5 (High)\n"
                   "claude-sonnet-5-5-high\tClaude Sonnet 5.5 (High)")
            oc = ("openai/gpt-6.3-astra\nopenai/gpt-6.3-astra-fast\ngoogle-ai-plan/gemini-4-neon\ngoogle-ai-plan/gemini-helium\n"
                  "deepseek/deepseek-flash\nopencode/big-pickle\nopencode/deepseek-v4.1-flash-free")
            binaries = {}
            for cid, name, version, models in (("agy", "agy_models_cli", "1.6.4", agy), ("opencode", "oc_models_cli", "2.6.7", oc)):
                script = f"import sys\nprint({models!r} if sys.argv[1:] == ['models'] else '{cid} {version}')\n"
                binaries[cid] = self._make_mock_cli(root, name, script), version
            def fake_resolve_bin(canon):
                path, version = binaries.get(canon, (None, ""))
                return dict(client=canon, installed=bool(path), path=path, version=version, candidates=[path] if path else [], installations=[])
            oc_xdg = root / "xdg_data"
            oc_data = _mkdir(root / "oc_data")
            for base, provider, auth in ((root / ".local" / "share", "openai", dict(type="oauth", access="SECRET_OAUTH_TOK_111")),
                                         (oc_xdg, "google-ai-plan", dict(type="api", key="SECRET_GOOGLE_KEY_222"))):
                path = _mkdir(base / "opencode") / "auth.json"
                path.write_text(json.dumps({provider: auth}), encoding="utf-8")
            no_db = dict(db_present=False, active_model="", effective_model="", cards=[], proxy_takeover=[], agy_takeover_active=False, warnings=[])
            with (self._isolated_home(root), mock.patch.dict(os.environ, XDG_DATA_HOME=str(oc_xdg), OPENCODE_CONFIG_DIR=str(root / "oc_cfg"), OPENCODE_DATA_DIR=str(oc_data)),
                  mock.patch.object(catalog, "resolve_client_binary", side_effect=fake_resolve_bin),
                  mock.patch.object(catalog, "_probe_windows_cmdkey_targets", return_value=(True, False)),
                  mock.patch.object(catalog, "read_ccswitch_readonly", return_value=no_db)):
                oc_auth_info = catalog.probe_opencode_auth_readonly()
                self.assertTrue(oc_auth_info["auth_json_present"])
                for provider in ("openai", "google-ai-plan"): self.assertIn(provider, oc_auth_info["ready_providers"])
                dumped_auth = json.dumps(oc_auth_info, ensure_ascii=False)
                for token in ("SECRET_OAUTH_TOK_111", "SECRET_GOOGLE_KEY_222"): self.assertNotIn(token, dumped_auth)
                clients = catalog.discover_fleet(profile_path=PROFILE_PATH, probe_live_cli=True)["clients"]
                agy_c = clients["agy"]
                self.assertNotIn("baseline_model_tree_locked", agy_c)
                for cid in ("agy", "opencode"):
                    self.assertEqual(clients[cid]["discovery_completeness"], "complete")
                    self.assertEqual(clients[cid]["missing_live_models"], [])
                agy_by_slug = {m["slug"]: m for m in agy_c["models"]}
                for must_keep in ("claude-opus-5-5-high", "claude-sonnet-5-5-high", "gemini-helium-high", "gemini-pro-orchestrator"):
                    self.assertIn(must_keep, agy_by_slug)
                    self.assertFalse(agy_by_slug[must_keep]["auto_selectable"], must_keep)
                filtered_slugs = {f["slug"] for f in agy_c["filtered_out"]}
                for slug in ("claude-opus-5-5-high", "gemini-helium-high"): self.assertIn(slug, filtered_slugs)
                auto_m, auto_e, _ = catalog.resolve_model_and_effort("agy", "", "", profile_path=PROFILE_PATH)
                self.assertEqual((auto_m, auto_e), ("gemini-4-neon", "high"))
                exp_m, exp_e, _ = catalog.resolve_model_and_effort("agy", "claude-opus-5-5-high", "", profile_path=PROFILE_PATH)
                self.assertEqual(exp_m, "claude-opus-5-5-high")
                self.assertIn(exp_e, ("", "high"))
                oc_by_slug = {m["slug"]: m for m in clients["opencode"]["models"]}
                self.assertTrue(oc_by_slug["openai/gpt-6.3-astra"]["auto_selectable"])
                self.assertEqual(catalog.resolve_model_and_effort("opencode", "latest#low", "", profile_path=PROFILE_PATH)[:2], ("openai/gpt-6.3-astra", "low")); self.assertEqual(catalog.resolve_model_and_effort("claude", "latest", "", profile_path=PROFILE_PATH, cc_snapshot={"effective_model": "deepseek-flash[1m]#low"}), ("deepseek-flash[1m]", "low", "client_config"))
                for slug in ("deepseek/deepseek-flash", "opencode/deepseek-v4.1-flash-free"): self.assertFalse(oc_by_slug[slug]["auto_selectable"])
                unprobed_fleet = catalog.discover_fleet(profile_path=PROFILE_PATH, probe_live_cli=False); prof_r7 = json.loads(PROFILE_PATH.read_text(encoding="utf-8")); mk_oca = lambda cp, rd=("openai",): {"ready_providers": list(rd), "provider_sources": {k: ["env"] for k in rd}, "config_providers": cp}; e7 = self._make_mock_cli(root, "cx_dbg_models", "import json\nprint(json.dumps({'models':[{'slug':'gpt-6-luna','display_name':'Luna','context_window':300000,'max_context_window':900000,'effective_context_window_percent':95,'supported_reasoning_levels':[{'effort':'low'},'high']}]}))\n"); c7 = catalog._build_client_catalog("codex", prof_r7, probe_live_cli=True, binary_info={"installed": True, "path": e7, "version": "0.180.0"}); cx_m = next(m for m in c7["models"] if m["slug"] == "gpt-6-luna"); l7 = catalog._build_client_catalog("claude", prof_r7, cc_snapshot={"effective_model": "deepseek-flash#low", "settings_model": "deepseek-flash#low", "active_card": "DS", "active_model": "deepseek-flash", "claude_settings_tuning": {"model": "deepseek-flash#low", "base_url": "https://api.example/v1"}, "active_card_tuning": {"model": "deepseek-flash", "base_url": "https://api.example/v1", "max_context_tokens": "400000"}, "cards": [{"name": "DS", "model": "deepseek-flash", "active": True}]}); cl_m = next(m for m in l7["models"] if m["slug"] == "deepseek-flash"); o7 = catalog._build_client_catalog("opencode", {"model_families": {"m-dual": {"clients": ["opencode"], "input_window": 100000, "context_window": 125000}}}, opencode_auth=mk_oca({"openai": {"models": {"m-dual": {"limit": {"input": 100000, "context": 125000}}}}})); oc_dm = next(m for m in o7["models"] if m["slug"] == "openai/m-dual"); self.assertEqual(((cx_m["context_window"], cx_m["max_context_window"], cx_m["window_source"], cx_m["efforts"]), (cl_m["context_window"], cl_m["window_source"], cl_m["configured_effort"]), (oc_dm["context_window"], oc_dm["max_context_window"], oc_dm["window_source"])), ((300000, 900000, "live_cli", ["low", "high"]), (400000, "provider_card", "low"), (100000, 125000, "client_config"))); cp = _mkdir(root / "codex", exist_ok=True) / "models_cache.json"; cp.write_text(json.dumps({"models": [{"slug": "m-live", "context_window": 272000, "max_context_window": 872000, "effective_context_window_percent": 95, "supported_reasoning_levels": ["high"]}, {"slug": "m-part", "context_window": 272000, "max_context_window": 872000, "effective_context_window_percent": 90, "supported_reasoning_levels": ["high"]}]}), encoding="utf-8"); e8 = self._make_mock_cli(root, "cx_r8_models", "import json\nprint(json.dumps({'models':[{'slug':'m-live','display_name':'MLive','context_window':300000,'max_context_window':900000,'effective_context_window_percent':90,'supported_reasoning_levels':['low']},{'slug':'m-part','display_name':'MPart','context_window':300000}]}))\n"); cx_r8 = {m["slug"]: m for m in catalog._build_client_catalog("codex", {}, probe_live_cli=True, binary_info={"installed": True, "path": e8, "version": "0.180.0"})["models"]}; cp.unlink(); self.assertEqual(((cx_r8["m-live"]["context_window"], cx_r8["m-live"]["max_context_window"], cx_r8["m-live"]["effective_context_window_percent"], cx_r8["m-live"]["efforts"], cx_r8["m-live"]["effective_net_window_tokens"], cx_r8["m-live"]["window_source"]), (cx_r8["m-part"]["context_window"], cx_r8["m-part"]["max_context_window"], cx_r8["m-part"]["effective_context_window_percent"], cx_r8["m-part"]["efforts"], cx_r8["m-part"]["effective_net_window_tokens"], cx_r8["m-part"]["window_source"])), ((300000, 900000, 90, ["low"], 270000, "live_cli"), (300000, 872000, 90, ["high"], 270000, "live_cli"))); gp = root / "codex" / "config.toml"; cp.write_text(json.dumps({"models": [{"slug": "gpt-6-luna", "context_window": 272000, "max_context_window": 872000, "effective_context_window_percent": 95}]}), encoding="utf-8"); gp.write_text("model_context_window = 872000\n", encoding="utf-8"); e9 = self._make_mock_cli(root, "cx_r9_luna", "import json\nprint(json.dumps({'models':[{'slug':'gpt-6-luna','display_name':'Luna','context_window':100000,'max_context_window':100000,'effective_context_window_percent':90}]}))\n"); w1 = next(m["effective_net_window_tokens"] for m in catalog._build_client_catalog("codex", prof_r7, probe_live_cli=True, binary_info={"installed": True, "path": e9, "version": "0.180.0"})["models"] if m["slug"] == "gpt-6-luna"); w2 = catalog.resolve_effective_net_window("codex", "gpt-6-luna", profile=prof_r7, ignore_user_config=False, probe_live_cli=True, binary_path=e9); w3 = catalog.resolve_effective_net_window("codex", "gpt-6-luna", profile=prof_r7, ignore_user_config=True, probe_live_cli=True, binary_path=e9); wd = _mkdir(root / "r9_peer_w", exist_ok=True); r9_res = [peer_agent.run_peer(target="codex", cwd=wd, prompt="A" * 100_000, preset=pr9, model="gpt-6-luna", effort="high", dry_run=True, binary_override=e9) for pr9 in ("review", "clean")]; c9, d9 = peer_agent.run_peer(target="codex", cwd=wd, prompt="ok", preset="review", model="gpt-6-luna", effort="high", dry_run=True, binary_override=e9); cp.unlink(); gp.unlink(); p9 = {"model_families": {"m-oc9": {"clients": ["opencode"], "opencode_net_window_tokens": 100000, "input_window": 90000, "context_window": 125000}, "m-oc9s": {"clients": ["opencode"], "opencode_net_window_tokens": 100000, "context_window": 125000}}}; s9 = next(m for m in catalog._build_client_catalog("opencode", p9, opencode_auth=mk_oca({"openai": {"models": {"m-oc9s": {"limit": {"context": 125000}}}}}))["models"] if m["slug"] == "openai/m-oc9s"); self.assertEqual((w1, w2, w3, r9_res[0][0], r9_res[0][1]["error_code"], r9_res[1][0], r9_res[1][1]["error_code"], c9, d9["effective_net_window_tokens"], catalog.resolve_effective_net_window("opencode", "openai/m-oc9", profile=p9), s9.get("context_window"), s9.get("max_context_window")), (90000, 90000, 90000, 4, "slice_budget_exceeded", 4, "slice_budget_exceeded", 0, 90000, 100000, None, 125000)); cp.write_text(json.dumps({"models": [{"slug": "gpt-6-luna", "context_window": 272000, "max_context_window": 872000, "effective_context_window_percent": 95}]}), encoding="utf-8"); e0 = self._make_mock_cli(root, "cx_r10_slow", "import json, time\ntime.sleep(0.25)\nprint(json.dumps({'models':[{'slug':'gpt-6-luna','display_name':'Luna','context_window':100000,'max_context_window':100000,'effective_context_window_percent':90}]}))\n"); x0 = [peer_agent.run_peer(target="codex", cwd=wd, prompt="A" * 100_000, preset=pr10, model="gpt-6-luna", effort="high", timeout=0, dry_run=True, binary_override=e0) for pr10 in ("review", "clean")]; cp.unlink(); cf = _mkdir(root / "oc_cfg", exist_ok=True) / "opencode.json"; cf.write_text(json.dumps({"provider": {"openai": {"models": {"gpt-6.3-astra": {"limit": {"input": 100000}}}}}}), encoding="utf-8"); w0 = catalog.resolve_effective_net_window("opencode", "openai/gpt-6.3-astra", profile=prof_r7); c0, d0 = peer_agent.run_peer(target="opencode", cwd=wd, model="openai/gpt-6.3-astra", prompt="A" * 100_000, dry_run=True); k0, m0 = peer_agent.run_peer(target="opencode", cwd=wd, model="openai/gpt-6.3-astra", prompt="ok", dry_run=True); cf.unlink(); p0 = {"model_families": {"m-oc10m": {"clients": ["opencode"], "opencode_net_window_tokens": 100000, "max_context_window": 125000}}}; s0 = next(m for m in catalog._build_client_catalog("opencode", p0, opencode_auth=mk_oca({"openai": {"models": {"m-oc10m": {"limit": {"context": 125000}}}}}))["models"] if m["slug"] == "openai/m-oc10m"); self.assertEqual((x0[0][0], x0[0][1]["error_code"], x0[1][0], x0[1][1]["error_code"], w0, c0, d0["error_code"], d0["slice_budget"]["max_tokens_allowed"], k0, m0["effective_net_window_tokens"], s0.get("context_window"), s0.get("max_context_window"), catalog.resolve_effective_net_window("opencode", "openai/m-oc10m", profile=p0, opencode_auth={"config_providers": {"openai": {"models": {"m-oc10m": {"limit": {"context": 125000}}}}}}), catalog.resolve_effective_net_window("opencode", "openai/m-oc10m", profile=p0, opencode_auth={"config_providers": {"openai": {"models": {"m-oc10m": {"limit": {"context": 80000}}}}}})), (4, "slice_budget_exceeded", 4, "slice_budget_exceeded", 100000, 4, "slice_budget_exceeded", 40000, 0, 100000, None, 125000, 100000, 80000)); oca_vm = mk_oca({"p": {"models": {"vendor/m": {"limit": {"input": 100000, "context": 125000}}}}}, ("p",)); m_vm = next(m for m in catalog._build_client_catalog("opencode", {}, opencode_auth=oca_vm)["models"] if m["slug"] == "p/vendor/m"); cf.write_text(json.dumps({"provider": {"p": {"models": {"vendor/m": {"limit": {"input": 100000}}}}}}), encoding="utf-8"); rc_vm1, rec_vm1 = peer_agent.run_peer(target="opencode", cwd=wd, model="p/vendor/m", prompt="A" * 100_000, dry_run=True); rc_vm2, rec_vm2 = peer_agent.run_peer(target="opencode", cwd=wd, model="p/vendor/m", prompt="ok", dry_run=True); cf.unlink(); qp_a = mk_oca({"q": {"models": {"p/m": {"limit": {"context": 50000}}}}, "p": {"models": {"m": {"limit": {"context": 120000}}}}}, ("p", "q")); qp_b = mk_oca({"p": {"models": {"m": {"limit": {"context": 120000}}}}, "q": {"models": {"p/m": {"limit": {"context": 50000}}}}}, ("p", "q")); self.assertEqual((m_vm["effective_net_window_tokens"], catalog.resolve_effective_net_window("opencode", "p/vendor/m", profile={}, opencode_auth=oca_vm), rc_vm1, rec_vm1["error_code"], rc_vm2, rec_vm2["effective_net_window_tokens"], *((catalog.resolve_effective_net_window("opencode", "p/m", profile={}, opencode_auth=ox), catalog.resolve_effective_net_window("opencode", "q/p/m", profile={}, opencode_auth=ox), {m["slug"]: m["effective_net_window_tokens"] for m in catalog._build_client_catalog("opencode", {}, opencode_auth=ox)["models"]}) for ox in (qp_a, qp_b))), (100000, 100000, 4, "slice_budget_exceeded", 0, 100000, (120000, 50000, {"p/m": 120000, "q/p/m": 50000}), (120000, 50000, {"p/m": 120000, "q/p/m": 50000})))
                for cid in catalog.CLIENTS: self.assertEqual(unprobed_fleet["clients"][cid]["discovery_completeness"], "unprobed")
    def _assert_stream_fields(self, result, expected):
        for key in ("error_code", "preferred_error_code"):
            if key in expected: self.assertEqual(result["error_code"], expected[key])
        if "peak_input_tokens" in expected: self.assertEqual(result["peak_input_tokens"], expected["peak_input_tokens"])
        for key, forbidden in (("error_code", "forbidden_error_codes"), ("peak_input_tokens", "forbidden_peak_input_tokens")):
            if forbidden in expected: self.assertNotIn(result[key], expected[forbidden])
    def test_fixture_stream_telemetry_vectors_unit_and_subprocess_end_to_end(self) -> None:
        vectors = json.loads(ATTACKS_FIXTURE.read_text(encoding="utf-8"))["stream_telemetry_vectors"]
        self.assertEqual(len(vectors), 5)
        msg = '{"type":"error","message":"Your account doesn\\u2019t have an eligible Pro plan."}\n'
        self.assertEqual(peer_agent.evaluate_stream_telemetry("codex", msg, preset="review", process_exit_code=1)["error_code"], "quota_exhausted")
        with tempfile.TemporaryDirectory(prefix="test-l2-stream-fx-") as tmp:
            for idx, vec in enumerate(vectors):
                vid, runner, raw, proc_rc, exp = vec["id"], vec["runner"], vec["raw_jsonl"], int(vec["process_exit_code"]), vec["expected"]
                with self.subTest(vector_id=vid, mode="evaluate_stream_telemetry"):
                    ev = peer_agent.evaluate_stream_telemetry(runner, raw, preset=vec["preset"], process_exit_code=proc_rc)
                    self._assert_stream_fields(ev, exp)
                    for key in ("ok", "retryable", "compaction_detected"):
                        if key in exp: self.assertIs(ev[key], exp[key])
                    for key in ("mapped_exit_code", "raw_verdict", "denied_tool"):
                        if key in exp: self.assertEqual(ev[key], exp[key])
                    if "allowed_error_codes" in exp: self.assertIn(ev["error_code"], exp["allowed_error_codes"])
                    for bad in exp.get("forbidden_effective_verdicts", ()):
                        self.assertNotEqual(ev["review_decision_token"], bad)
                        self.assertNotEqual(ev["effective_verdict"], bad)
                    if exp.get("require_verdict_downgrade"):
                        self.assertEqual(ev["review_decision_token"], "NEEDS_EVIDENCE")
                        self.assertEqual(ev["verdict"], "needs_evidence")
                with self.subTest(vector_id=vid, mode="run_peer_subprocess"):
                    case = Path(tmp).resolve() / str(idx); bin_dir, work_dir = _mkdir(case / "bin"), _mkdir(case / "work")
                    payload = case / f"stream_{idx}.jsonl"; payload.write_text(raw, encoding="utf-8", newline="\n")
                    script = ("import pathlib, sys\nif sys.argv[1:2] == ['conversations']: sys.exit(0)\nsys.stdin.read()\n"
                              f"sys.stdout.write(pathlib.Path({str(payload)!r}).read_text(encoding='utf-8'))\nsys.stdout.flush()\nsys.exit({proc_rc})\n")
                    cli = self._make_mock_cli(bin_dir, f"vec_cli_{idx}", script)
                    with self._isolated_home(case), self._peer_catalog("test-model", "high"):
                        rc, rec = peer_agent.run_peer(target=runner, cwd=work_dir, prompt="执行向量回放核查", preset="review", binary_override=cli)
                    self.assertFalse((work_dir / ".agents").exists())
                    self._assert_receipt_contract(rec)
                    if "mapped_exit_code" in exp: self.assertEqual(rc, exp["mapped_exit_code"])
                    self._assert_stream_fields(rec, exp)
                    if "denied_tool" in exp: self.assertIn(exp["denied_tool"], rec["denied_tools"] or [])
    def test_fixture_cli_selftests(self) -> None:
        for tool, count, check in ((r6_verify, 4, self._check_r6_citations), (slice_budget, 5, self._check_token_window)):
            with self.subTest(tool=tool.__name__):
                report = tool.run_self_test(ATTACKS_FIXTURE)
                self.assertTrue(report["ok"], report)
                self.assertEqual(report["cases_passed"], count)
                proc = subprocess.run([sys.executable, "-B", "-X", "utf8", tool.__file__, "--self-test"], cwd=REPO_ROOT,
                                      capture_output=True, text=True, encoding="utf-8", timeout=15, check=False)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertTrue(json.loads(proc.stdout)["ok"])
                check()
    def _check_token_window(self):
        token_over = slice_budget.evaluate_slice_budget("A" * 16_000, effective_net_window_tokens=10_000, token_budget_ratio=0.40, audit_mode=False)
        self.assertFalse(token_over["within_budget"])
        for key, value in (("violated_constraint", "token_window_ratio_cap"), ("est_tokens", 6750), ("max_tokens_allowed", 4000)):
            self.assertEqual(token_over[key], value)
    def _check_r6_citations(self):
        with tempfile.TemporaryDirectory(prefix="test-r6-cli-") as tmp:
            root = Path(tmp).resolve()
            op = _mkdir(root / "src") / "op.py"; op.write_text("".join(f"line_{i} = {i}\n" for i in range(1, 13)), encoding="utf-8")
            result = r6_verify.verify_r6(root, receipt_text=f"核验通过：见 [op.py]({op.as_uri()}#L2-L12) 与 src/op.py#L5。",
                                         cleanroom_prompt="请零先验独立盲审 src/op.py 的边界条件。", require_citations=True)
            res_lh = r6_verify.verify_r6(root, receipt_text=f"见 {op.as_uri().replace('file:///', 'file://localhost/', 1)}#L1-L3 及 ftp://host/op.py#L1", require_citations=True)
            self.assertTrue(result["ok"], result); self.assertTrue(res_lh["ok"], res_lh)
            self.assertEqual(result["checked_count"], 2); self.assertEqual(res_lh["checked_count"], 1); v6 = lambda t: r6_verify.verify_r6(root, receipt_text=t, require_citations=True); res_ext = v6("外链 ftp://example.org/a,README.md#L1 与 [s](s3://b/a,src/op.py#L1) 及 ssh://h/r;src/op.py#L2-L3"); self.assertEqual((res_ext["ok"], res_ext["reason"], r6_verify.extract_line_citations("ftp://example.org/a,README.md#L1 git://h/a,src/op.py#L1")), (False, "missing_line_citations", [])); res_r8_rej = v6("https://example.org/a(b(c)),README.md#L1 data:text/plain,README.md#L1 urn:example:README.md#L1-L1 [README.md#L1](https://example.org/a(b(c)),README.md#L1) (https://example.org/a(b(c)),README.md#L1)"); res_r8_ok = v6("(https://example.org/a(b(c)),README.md#L1),src/op.py#L5"); self.assertEqual((res_r8_rej["ok"], res_r8_rej["reason"], res_r8_ok["ok"], res_r8_ok["checked_count"]), (False, "missing_line_citations", True, 1)); res_r9_rej = v6("x:README.md#L1 x://example.invalid/a,README.md#L1-L1 [见 README.md#L1-L1]( https://e.org) https://example.org/a'README.md#L1 data:,a'b,README.md#L1-L1"); res_r9_q = v6("'https://e.org/a,README.md#L1',src/op.py#L5"); res_r9_w1 = v6("C:/repo/op.py#L1"); res_r9_w2 = v6(r"C:\repo\op.py#L1"); self.assertEqual((res_r9_rej["ok"], res_r9_rej["reason"], res_r9_q["ok"], res_r9_q["checked_count"], res_r9_w1["ok"], res_r9_w1["reason"], res_r9_w2["ok"], res_r9_w2["reason"]), (False, "missing_line_citations", True, 1, False, "citation_file_not_found", False, "citation_file_not_found")); res_r10_rej = v6("[见 README.md#L1-L1](\n https://e/a) [see README.md#L1-L1](https://example.org/ (title)) [x](https://e/a\\),README.md#L1-L1) 'https://e/a'b,README.md#L1-L1' 'https://example.org/O'Neil,README.md#L1-L1' 'https://example.org/it's,README.md#L1-L1'"); res_r10_q2 = v6("'https://e.org/a','src/op.py#L5'"); self.assertEqual((res_r10_rej["ok"], res_r10_rej["reason"], res_r10_q2["ok"], res_r10_q2["checked_count"]), (False, "missing_line_citations", True, 1)); (root / "VERSION").write_text("8.1.0\n", encoding="utf-8"); (root / "README.md").write_text("ok\n", encoding="utf-8"); r11_e = v6('[see README.md#L1-L1](x:a "u\nv") [see README.md#L1-L1](x:a \'u\nv\') [see README.md#L1-L1](x:a (u\nv))'); r11_b = [(x["ok"], x["reason"]) for x in map(v6, ('[bad](VERSION#L2-L2 "title")', "[bad](VERSION#L2-L2 'title')", "[bad](VERSION#L2-L2 (title))", '[bad](<VERSION#L2-L2> "u\nv")', "[bad](\n VERSION#L2-L2)"))]; r11_q = v6("'x:O'Neil',README.md#L1-L1,'x:b'"); (root / "VERSION").unlink(); (root / "README.md").unlink(); self.assertEqual(((r11_e["ok"], r11_e["reason"]), r11_b, (r11_q["ok"], r11_q["checked_count"])), ((False, "missing_line_citations"), [(False, "line_range_out_of_bounds")] * 5, (True, 1)))
            # 截断摘要中的逆序行号不得影响完整答复。
            answer, receipt = root / "full_answer.md", root / "rcpt_trunc.json"
            answer.write_text("详见src/op.py#L2-L12，核查通过。\n", encoding="utf-8")
            data = {"summary": "详见 src/op.py#L11-L1", "answer_file": str(answer)}
            receipt.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            result = r6_verify.verify_r6(root, receipt_file=receipt, require_citations=True)
            self.assertTrue(result["ok"], result)
            (root / "说明.md").write_text("第一行\n第二行\n", encoding="utf-8")
            leak = "/" + "home" + "/alice_dev/secret/op.py"
            for text, options, reason in (("引用不存在文件 src/ghost.py#L1-L3", {}, "citation_file_not_found"),
                ("见 src/op.py#L1-L2、说明.md#L1-L99", dict(require_citations=True), "line_range_out_of_bounds"),
                ("无任何行号引用的空泛结论", dict(require_citations=True), "missing_line_citations"),
                ("src/op.py#L1-L4", dict(cleanroom_prompt=f"请直接审查 {leak}"), "cleanroom_prompt_polluted")):
                result = r6_verify.verify_r6(root, receipt_text=text, **options)
                self.assertFalse(result["ok"])
                self.assertEqual(result["reason"], reason)
    def _slice_cases(self): return json.loads(ATTACKS_FIXTURE.read_text(encoding="utf-8"))["slice_range_cases"]
    @contextlib.contextmanager
    def _slice_workspace(self, flat=False, *, cap=None):
        with tempfile.TemporaryDirectory(prefix="test-l2-slice-") as tmp, self._isolated_home(Path(tmp).resolve()) as root:
            with contextlib.chdir(_mkdir(root / "work")), self._peer_catalog(), self._slice_backend(flat):
                exe = self._make_mock_cli(_mkdir(root / "bin"), "mock_stdin", ("import pathlib, sys\nexpected = pathlib.Path('prompt.txt').read_text(encoding='utf-8')\n"
                    "if expected != sys.stdin.read() or '指令' in ' '.join(sys.argv): sys.exit(9)\n"
                    "print('{\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"DONE\"}}')\n"))
                for name, data in self._slice_cases()["files"].items(): Path(name).write_bytes(data.encode())
                Path("dir").mkdir(); Path("large.txt").write_bytes(b"x" * (2 ** 20 + 1) + "\n终😀".encode())
                Path("cap.txt").write_bytes(b"A" * 122_880); Path("bad.txt").write_bytes(b"\xff")
                if cap is not None: Path("big.txt").write_bytes("中".encode() * (cap // 3) + b"x")
                with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe, "version": ""}): yield
    def _slice_cli(self, main, args, stdin=b""):
        with (io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8") as stream,
              mock.patch.object(sys, "stdin", stream), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO())):
            try: code = main(args)
            except SystemExit as exc: code = exc.code
            self.assertLessEqual(stream.buffer.tell(), 122_881 if "--audit" in args else 245_761); return code, out.getvalue().strip()
    def _slice_backend(self, flat):
        if not flat: return contextlib.nullcontext()
        with mock.patch.object(sys, "path", [str(peer_agent._SCRIPTS), *sys.path]), mock.patch.dict(sys.modules, {"runtime.l0_core": None, "core": core}):
            sys.modules.pop("slice_budget", None)
            backend = importlib.import_module("slice_budget")
        return mock.patch.multiple(peer_agent, slice_budget=backend, _evaluate_slice_budget=backend.evaluate_slice_budget, _preflight_slice_files=backend.preflight_slice_files)
    def test_slice_ranges_raw_bytes_and_flat_fallback(self) -> None:
        import math; cases = self._slice_cases()
        for case in cases["valid"]:
            specs, expected = case["specs"], "P" + case["selected"]
            ascii_count = sum(c.isascii() for c in expected); astral = sum(ord(c) > 0xFFFF for c in expected)
            bmp = len(expected) - ascii_count - astral; tokens = math.ceil((ascii_count / 3.2 + bmp * 1.15 + astral * 3.0) * 1.35)
            args = ["--text", "P"] + [arg for spec in specs for arg in ("--file", spec)]
            with self.subTest(specs=specs, mode="cli"), self._slice_workspace():
                rc, out = self._slice_cli(slice_budget.main, args); self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out)["raw_utf8_bytes"], len(expected.encode()))
            for flat in (False, True):
                with self.subTest(specs=specs, flat=flat), self._slice_workspace(flat):
                    report = peer_agent._eval_slice_budget_check("P", effective_net_window_tokens=200_000, audit_mode=True,
                                                                 fanout=1, slice_files=specs, cwd=Path.cwd(),)
                    self.assertTrue(report["within_budget"])
                    self.assertEqual((report["raw_utf8_bytes"], report["est_tokens"]), (len(expected.encode()), tokens))
    def test_slice_range_rejections_before_launch(self) -> None:
        cases = self._slice_cases()
        with self.subTest(spec="VERSION#L1-L2", flat=True), self._slice_workspace(True), self.assertRaises(ValueError):
            peer_agent._eval_slice_budget_check(prompt="", effective_net_window_tokens=1, audit_mode=False, fanout=1, slice_files=["VERSION#L1-L2"], cwd=Path(__file__).resolve().parents[1],)
        with self._slice_workspace():
            exact = slice_budget.evaluate_slice_budget("P", slice_files=["a.txt#L2-L2", "b.txt#L2-L2"], max_raw_utf8_bytes=12, audit_mode=True)
            self.assertTrue(exact["within_budget"]); self.assertEqual(exact["raw_utf8_bytes"], 12)
        for spec in cases["invalid"]:
            expected = FileNotFoundError if spec.partition("#")[0] == "missing.txt" else ValueError
            with self.subTest(spec=spec), self._slice_workspace(), self.assertRaises(expected): slice_budget.evaluate_slice_budget(slice_files=[spec])
        checks = [(2, "invalid_arguments", [s]) for s in cases["invalid"]]; checks += [(4, "directory_wildcard_forbidden", [s]) for s in cases["forbidden"]]
        checks += [(4, "slice_budget_exceeded", ["cap.txt#L1-L1", "missing.txt"])]; checks += [(2, "invalid_arguments", ["cap.txt#L1-L1", "a.txt#L3-L2"]),
                   (4, "directory_wildcard_forbidden", ["cap.txt#L1-L1", "*.txt"])]; checks += [(2, "invalid_arguments", ["cap.txt#L1-L2"])]
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("拒单不得启动子进程")):
            for code, error, specs in checks:
                args = [arg for spec in specs for arg in ("--file", spec)]
                with self.subTest(specs=specs, mode="cli"), self._slice_workspace(): self.assertEqual(self._slice_cli(slice_budget.main, ["--text", "P", "--audit", *args])[0], code)
                args = [arg for spec in specs for arg in ("--slice-file", spec)]
                for flat in (False, True):
                    with self.subTest(specs=specs, flat=flat), self._slice_workspace(flat):
                        rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--prompt", "P", "--audit", *args])
                        self.assertEqual(rc, code); rec = json.loads(out); self.assertEqual((rec["exit_code"], rec["error_code"]), (code, error))
    _slice_preflight_cases = [("a.txt#L3-L2", 2, "invalid_arguments"), ("*.txt", 4, "directory_wildcard_forbidden"),
                              ("dir", 4, "directory_wildcard_forbidden"), ("dir#L1-L1", 4, "directory_wildcard_forbidden")]
    def test_slice_preflight_over_window(self) -> None:
        prompt = "hello world"
        for spec, code, error in self._slice_preflight_cases:
            with self.subTest(spec=spec, mode="cli"), self._slice_workspace():
                if spec in ("dir", "dir#L1-L1"): self.assertTrue(slice_budget.has_directory_wildcard(spec))
                rc, out = self._slice_cli(slice_budget.main, ["--text", prompt, "--window-tokens", "10", "--file", spec]); self.assertEqual(rc, code)
                if code == 4: self.assertEqual(json.loads(out)["violated_constraint"], error)
            for flat in (False, True):
                with self.subTest(spec=spec, flat=flat, mode="api"), self._slice_workspace(flat):
                    opts = dict(effective_net_window_tokens=10, audit_mode=False, fanout=1, slice_files=[spec], cwd=Path.cwd())
                    if code == 2:
                        with self.assertRaises(ValueError): peer_agent._eval_slice_budget_check(prompt, **opts)
                    else: report = peer_agent._eval_slice_budget_check(prompt, **opts); self.assertEqual(report["violated_constraint"], error)
                with self.subTest(spec=spec, flat=flat, mode="peer"), self._slice_workspace(flat):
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
                with self.subTest(key=key, bad=bad, audit=audit), self._slice_workspace(), self.assertRaises(ValueError): evaluate(audit_mode=audit, **{key: bad})
        tight = dict(max_raw_utf8_bytes=4, max_fanout=1, max_receipt_bytes=0, token_budget_ratio=0.25)
        self.assertTrue(evaluate("😀", effective_net_window_tokens=20, **tight)["within_budget"])
        for text, extra, reason in [("😀", {"effective_net_window_tokens": 19}, "token_window_ratio_cap"), ("😀a", {}, "raw_utf8_bytes_cap"),
                                    ("a", {"fanout": 2}, "parent_fanout_cap"), ("a", {"receipt_bytes": 1}, "single_receipt_bytes_cap"),]:
            self.assertEqual(evaluate(text, **tight, **extra)["violated_constraint"], reason)
    def test_prompt_sources_headless_stdin(self) -> None:
        long_text = "中文指令\n" * 7000 + "结束"
        for mode, text in [("text", "指令甲"), ("stdin", long_text), ("file", long_text)]:
            args = ["--prompt-file", "prompt.txt"] if mode == "file" else ["--prompt", "-" if mode == "stdin" else text]
            with self.subTest(mode=mode), self._slice_workspace():
                Path("prompt.txt").write_bytes(text.encode())
                rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--headless", "--timeout", "10",
                    "--slice-file", "a.txt#L2-L3", *args], text.encode() if mode == "stdin" else b"")
                self.assertEqual((rc, out.partition("\n")[0]), (0, "DONE"))
    def test_prompt_input_errors_and_bounds(self) -> None:
        errors = [(["--prompt", value, "--prompt-file", "a.txt"], b"x") for value in ("text", "-")]
        errors += [(["--prompt-file", name], b"") for name in ("missing.txt", "dir", "bad.txt", "a\x00b")]
        errors += [(["--prompt", "-", "--prompt", "text"], b"x"), (["--prompt-file", "a.txt", "--prompt-file", "b.txt"], b""), (["--prompt", "-"], b"\xff")]
        with mock.patch.object(peer_agent, "run_peer", side_effect=AssertionError("拒单不得调用 run_peer")) as run:
            for args, data in errors:
                with self.subTest(args=args), self._slice_workspace(): self.assertEqual(self._slice_cli(peer_agent.main, ["--target", "codex", *args], data)[0], 2)
            for flags, cap in [([], 245_760), (["--audit"], 122_880)]:
                for args, data in [(["--prompt", "-"], b"x" * 500_000), (["--prompt-file", "big.txt"], b""),
                                   (["--prompt", "中" * (cap // 3 + 1)], b"")]:
                    with self.subTest(source=args[0], stdin=bool(data), cap=cap):
                        with self._slice_workspace(cap=cap):
                            rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", *flags, *args], data); self.assertEqual(rc, 4)
                            self.assertEqual(json.loads(out)["error_code"], "slice_budget_exceeded")
                        for flat in (False, True):
                            for spec, code, error in self._slice_preflight_cases:
                                with self.subTest(spec=spec, flat=flat), self._slice_workspace(flat, cap=cap):
                                    rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", *flags, *args, "--slice-file", spec], data)
                                    self.assertEqual((rc, json.loads(out)["error_code"]), (code, error))
            run.assert_not_called()
    def test_prompt_file_symlink_rejected(self) -> None:
        import stat; self.enterContext(self._slice_workspace()); link = Path("link.txt")
        try: link.symlink_to("a.txt")
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314: raise
            # Windows 未授予建链权限时，仅模拟可读文件的软链元数据。
            link.write_bytes(b"ok"); lstat = Path.lstat
            def link_stat(path): st = lstat(path); return os.stat_result((stat.S_IFLNK, *st[1:])) if path.name == link.name else st
            self.enterContext(mock.patch.object(Path, "lstat", link_stat))
        with mock.patch.object(peer_agent, "run_peer", side_effect=AssertionError("拒单不得调用 run_peer")) as run:
            rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--prompt-file", link.name])
            self.assertEqual((rc, json.loads(out)["error_code"]), (2, "invalid_arguments")); run.assert_not_called()
    def test_prompt_file_growth_after_fstat(self) -> None:
        self.enterContext(self._slice_workspace()); limit = 122_880; path = Path("growing.txt"); path.write_bytes(b"x" * limit)
        fstat, read = os.fstat, os.read; reads = []
        def grow(fd):
            st = fstat(fd)
            with path.open("ab") as fp: fp.write(b"xx")
            return st
        def track_read(fd, size): chunk = read(fd, size); reads.append((fd, len(chunk))); return chunk
        with (mock.patch.object(peer_agent, "run_peer", side_effect=AssertionError("拒单不得调用 run_peer")) as run, mock.patch.object(os, "open", wraps=os.open) as opened,
              mock.patch.object(os, "fstat", side_effect=grow) as checked, mock.patch.object(os, "read", side_effect=track_read)):
            rc, out = self._slice_cli(peer_agent.main, ["--target", "codex", "--audit", "--prompt-file", path.name])
            self.assertEqual((rc, json.loads(out)["error_code"]), (4, "slice_budget_exceeded")); opened.assert_called_once()
            self.assertEqual({fd for fd, _ in reads}, {checked.call_args.args[0]})
            self.assertEqual(sum(size for _, size in reads), limit + 1); run.assert_not_called()
    def test_contract_exit_codes_0_1_2_3_4_5_124_130_and_untracked_rollback(self) -> None:
        def agent(output, body=""):
            event = {"type": "item.completed", "item": {"type": "agent_message", "text": output}}
            return f"import json, pathlib, sys\nsys.stdin.read()\n{body}print(json.dumps({event!r}))\n"
        # 共享工作树保留白名单内改动，隔离候选还须保护已有的忽略文件。
        rogue = ("pathlib.Path('allowed.py').write_text('x = 2\\n', encoding='utf-8')\n"
                 "pathlib.Path('locked.txt').write_text('tampered\\n', encoding='utf-8')\n"
                 "pathlib.Path('untracked_evil.py').write_text('evil = True\\n', encoding='utf-8')\n"
                 "sub = pathlib.Path('rogue_dir/nested')\nsub.mkdir(parents=True, exist_ok=True)\n"
                 "(sub / 'leak.txt').write_text('leak\\n', encoding='utf-8')\n")
        tamper = "pathlib.Path('.gitignore').write_bytes(b'')\npathlib.Path('brand_new_untracked.txt').write_bytes(b'must_be_removed')\n"
        for name, prompt, isolated, script in (("mock_rogue_write", "修改 allowed.py", False, agent("DONE", rogue)),
                                                ("mock_gitignore_tamper", "测试忽略规则篡改回滚", True, agent("OK", tamper))):
            with self.subTest(case=name), self._git_workspace() as (root, work):
                hidden = work / "hidden.txt"
                if isolated: hidden.write_bytes(b"preexisting_ignored_data")
                rc, rec = peer_agent.run_peer(target="codex", cwd=work, prompt=prompt, preset="work", allow_write=["allowed.py"],
                                              isolated_candidate=isolated, binary_override=self._make_mock_cli(root, name, script))
                self.assertEqual(rc, 3, rec)
                self.assertEqual(rec["rollback_status"], "rolled_back")
                if isolated:
                    self.assertTrue(hidden.is_file(), "启动前已存在的被忽略文件不得在回滚时被误删")
                    self.assertEqual(hidden.read_bytes(), b"preexisting_ignored_data")
                    self.assertFalse((work / "brand_new_untracked.txt").exists(), "越界新建的 ?? 文件必须被彻底移除")
                    self.assertEqual((work / ".gitignore").read_bytes(), b"hidden.txt\n")
                else:
                    self._assert_receipt_contract(rec)
                    self.assertEqual(rec["error_code"], "scope_violation")
                    for path in ("untracked_evil.py", "rogue_dir"): self.assertFalse((work / path).exists())
                    self.assertEqual((work / "locked.txt").read_bytes(), b"original\n")
                    self.assertEqual((work / "allowed.py").read_text(encoding="utf-8"), "x = 2\n")
        with self._git_workspace() as (root, work), mock.patch.object(peer_agent.subprocess, "Popen", side_effect=AssertionError("拒单不得启动子进程")) as popen:
            big = work / "big_slice.txt"
            big.write_text("湍流离散守恒律_12345\n" * 6000, encoding="utf-8")
            for prompt, preset, opts, error in (
                ("深审超限测试", "clean", dict(slice_files=[big], audit_mode=True), "slice_budget_exceeded"),
                ("目录通配符拒单", "review", dict(slice_files=["src/*.py"]), "directory_wildcard_forbidden"),
                ("请审查 @src/*.py 全部文件", "review", {}, "directory_wildcard_forbidden"),
            ):
                rc, rec = peer_agent.run_peer(target="codex", cwd=work, prompt=prompt, preset=preset, binary_override="/bin/codex", **opts)
                self.assertEqual(rc, 4, rec)
                self._assert_receipt_contract(rec)
                self.assertEqual(rec["error_code"], error)
            popen.assert_not_called()
        with self._git_workspace() as (root, work):
            run = partial(peer_agent.run_peer, target="codex", cwd=work)
            child = self._make_mock_cli(root, "child_124", "import sys\nsys.exit(124)\n")
            hang = self._make_mock_cli(root, "child_hang", "import time\ntime.sleep(20)\n")
            for prompt, preset, exe, opts, code in (("子进程自退 124", "work", child, {}, 1),
                                                    ("真实调度超时", "work", hang, dict(timeout=0.5), 124), ("   ", "review", child, {}, 2)):
                rc, rec = run(prompt=prompt, preset=preset, binary_override=exe, **opts)
                self.assertEqual(rc, code)
                self._assert_receipt_contract(rec)
                if code == 1:
                    self.assertEqual(rec["process_exit_code"], 124)
                    self.assertFalse(rec["timed_out"])
                if code == 124: self.assertTrue(rec["timed_out"])
            ok = self._make_mock_cli(root, "child_ok", agent("OK"))
            seen_rcpts = set(peer_agent._receipt_dir(work).glob("*.json"))
            with (mock.patch.object(peer_agent, "_run_verify_command", side_effect=peer_agent._SignalInterrupt(15)),
                  self.assertRaises(peer_agent._SignalInterrupt)):
                run(prompt="信号中断收敛核验", preset="work", verify_cmd="mock-verify", binary_override=ok)
            last_terminal = self._read_receipt(work, seen_rcpts)
            self._assert_receipt_contract(last_terminal)
            self.assertEqual(last_terminal["exit_code"], 130); self.assertIsNone(last_terminal["answer_file"]); vf_exe = self._make_mock_cli(root, "child_vf_pad", agent("A" + " " * 1023 + "B")); rc_vf, rec_vf = run(prompt="自检失败摘录无省略号", preset="work", verify_cmd=f'"{sys.executable}" -B -c "import sys;sys.exit(1)"', binary_override=vf_exe); self.assertEqual((rc_vf, rec_vf["error_code"], rec_vf["summary"].split(" | ")[-1]), (1, "verify_failed", "A"))
    def test_five_client_commands_opencode_project_config_isolation_and_dsh_ephemeral(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-oc-iso-") as tmp:
            root = Path(tmp).resolve()
            oc_cfg = root / "oc_cfg"
            (oc_cfg / "agents").mkdir(parents=True)
            server = dict(command="npx", args=["srv"], env={"API_TOKEN": "sk-secret12345678"})
            (oc_cfg / "opencode.json").write_text(json.dumps({"mcp": {"servers": {"ext_srv": server}}}), encoding="utf-8")
            for preset, skills in (("review", True), ("clean", False)):
                env, cfg = peer_agent._build_opencode_env_overlay(headless=True, readonly=True, skills=skills, config_dir=oc_cfg, base_env={})
                self.assertEqual(env.get("OPENCODE_DISABLE_PROJECT_CONFIG"), "1", f"{preset} 预设必须启用 OPENCODE_DISABLE_PROJECT_CONFIG=1")
                self.assertIsNotNone(cfg)
                assert cfg is not None
                self.assertTrue(cfg["mcp"]["servers"]["ext_srv"]["disabled"])
                if not skills: self.assertEqual(env.get("OPENCODE_DISABLE_CLAUDE_CODE"), "1")
            (oc_cfg / "agents" / "readonly-clean.md").write_text("---\nmode: all\npermissions:\n  - action: \"*\"\n    resource: \"*\"\n    effect: allow\n---\n", encoding="utf-8")
            work = _mkdir(root / "work")
            with (self._isolated_home(root), mock.patch.dict(os.environ, OPENCODE_CONFIG_DIR=str(oc_cfg), OPENCODE_DATA_DIR=str(root / "oc_data"),
                  OPENAI_API_KEY="sk-test-key"), mock.patch.object(subprocess, "Popen") as popen):
                rc, rec = peer_agent.run_peer(target="opencode", cwd=work, prompt="应被篡改卡片拦截", preset="clean", model="openai/gpt-6.3-astra", binary_override="/bin/opencode")
                self.assertEqual(rc, 2)
                self._assert_receipt_contract(rec)
                self.assertEqual(rec["error_code"], "readonly_config_unverified")
                popen.assert_not_called()
        self.assertNotIn("resume", inspect.signature(peer_agent.build_command).parameters)
        def command(client, model, *flags, **opts):
            cmd = peer_agent.build_command(client, model=model, binary=f"/bin/{client}", readonly=True, skills=False, **opts)
            for flag in flags: self.assertIn(flag, cmd)
            return cmd
        agy = command("agy", "gemini-4-neon", "--disable-slash-commands", "--sandbox", "--no-server", effort="off"); self.assertEqual(agy[agy.index("--effort") + 1], "none")
        codex = command("codex", "gpt-6.3-astra", "--ephemeral", "--no-subagents", "skip_host_skill_discovery", effort="high")
        disabled = [codex[i + 1] for i, tok in enumerate(codex[:-1]) if tok == "--disable"]
        for name in ("multi_agent_v2", "multi_agent"): self.assertIn(name, disabled)
        self.assertLess(codex.index("-a"), codex.index("exec"))
        claude = command("claude", "deepseek-flash[1m]", "--no-session-persistence", "--disable-slash-commands", "--safe-mode"); self.assertEqual(claude[claude.index("--tools") + 1], "Read,Grep,Glob")
        self.assertNotIn("--safe-mode", peer_agent.build_command("claude", model="deepseek-flash[1m]", binary="/bin/claude", readonly=True, skills=True))
        dsh_dis = [it["id"] for it in peer_agent.build_dsh_patch_overlay(model="deepseek-flash", effort="high", dsh_auth="account", ephemeral_root="/tmp/dsh-e", skills=False) if it.get("disabled") is True]; disabled_dsh = set(dsh_dis)
        dsh_sub, dsh_clean_only = {"subagent", "agent-team", "tool-agent-team", "subagent-spawn-in-process", "subagent-fork-in-process", "tool-subagent-control", "tool-subagent", "tool-subagent-fork"}, {"skill", "skill-filesystem", "tool-skill", "upstream-skills", "web", "web-search-deepseek", "web-deepseek-api", "web-fetch-http", "tool-web", "mcp-resources"}
        self.assertTrue({"skill", "skill-filesystem", "tool-skill", "upstream-skills"} <= disabled_dsh); self.assertEqual((len(dsh_dis), disabled_dsh), (18, dsh_sub | dsh_clean_only))
        dsh_rev_ids = [it["id"] for it in peer_agent.build_dsh_patch_overlay(model="deepseek-flash", effort="high", skills=True) if it.get("disabled") is True]; dsh_rev = set(dsh_rev_ids)
        self.assertEqual((len(dsh_rev_ids), dsh_rev, dsh_rev & dsh_clean_only), (8, dsh_sub, set()))
        with self.assertRaises(ValueError): command("dsh", "deepseek-flash", headed=True)
        command("opencode", "openai/gpt-6.3-astra", "run", "--standalone", "--format", "json", "--archived", "readonly-clean", "openai/gpt-6.3-astra#max", effort="max")
    def _card_fleet(self, installed):
        clients = {c: dict(installed=True, cli_path="/usr/bin/" + c, cli_version="1.0.0", auth_ready=True,
                           auth_hint="CC Switch: SECRET_CARD_TOKEN",
                           models=[dict(slug=f"{c}-m", display=f"{c}-m", source="live_cli", efforts=["high"], active=True)])
                   if installed else dict(installed=False, auth_ready=False, cli_version="", models=[]) for c in catalog.CLIENTS}
        return dict(timestamp="2026-12-25T00:00:00Z", python="3.14.11", clients=clients)
    def test_selection_card_under_200_bytes_and_ccswitch_sqlite_safety(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-card-cc-") as tmp:
            root = Path(tmp).resolve()
            with mock.patch.object(catalog, "discover_fleet", return_value=self._card_fleet(True)), mock.patch.object(tempfile, "gettempdir", return_value=tmp):
                card_path, _uri, short_line = select_card.generate_selection_card(out_dir=root / "中文超长选型卡临时目录字节上限核验路径")
            self.assertTrue(card_path.is_file())
            self.assertLess(len(short_line.encode("utf-8")), 200)
            html_txt = card_path.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_CARD_TOKEN", html_txt)
            for c in catalog.CLIENTS: self.assertIn(f'data-client="{c}"', html_txt)
            # CC Switch 只读快照须脱敏，且不得把列名解释为 SQL。
            claude_home = _mkdir(root / ".claude")
            settings = dict(ANTHROPIC_BASE_URL="https://u:secretpw@relay.example.invalid:8443/v1?key=1", ANTHROPIC_MODEL="deepseek-flash[1m]")
            (claude_home / "settings.json").write_text(json.dumps({"env": settings}), encoding="utf-8")
            db = root / "cc-switch.db"
            with contextlib.closing(sqlite3.connect(db)) as conn:
                conn.execute("PRAGMA user_version = 31")
                conn.execute("CREATE TABLE providers (id TEXT, name TEXT, app_type TEXT, is_current INTEGER, settings_config TEXT, category TEXT)")
                provider = ("codex-acct-1", "Codex · Secret Owner", "codex", 1, json.dumps({"config": 'model = "gpt-6.3-astra"\n'}), "official")
                conn.execute("INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?)", provider)
                conn.execute('CREATE TABLE skills (name TEXT, directory TEXT, enabled_claude INTEGER, '
                             '"enabled_1 FROM skills UNION SELECT id,settings_config,1,1 FROM providers --" INTEGER)')
                conn.execute("INSERT INTO skills VALUES ('safe-skill', 'safe-dir', 1, 1)")
                conn.commit()
            mtime_before = db.stat().st_mtime_ns
            cc_info = catalog.read_ccswitch_readonly(claude_home=claude_home, db_path=db)
            self.assertEqual(db.stat().st_mtime_ns, mtime_before)
            dumped_cc = json.dumps(cc_info, ensure_ascii=False)
            for secret in ("secretpw", "Secret Owner"): self.assertNotIn(secret, dumped_cc)
            self.assertEqual(cc_info["claude_settings_tuning"]["base_url"], "https://relay.example.invalid:8443/v1")
            self.assertEqual(cc_info["enabled_skills"][0]["enabled_apps"], ["claude"])
    def test_posix_selection_card_uid_dir_mode(self) -> None:
        if os.name != "posix" or not hasattr(os, "getuid"): self._platform_skip("POSIX UID 专属 0o700 临时选型卡目录权限测试仅在 POSIX 平台执行")
        with tempfile.TemporaryDirectory(prefix="test-l2-posix-card-") as tmp:
            with (mock.patch.object(catalog, "discover_fleet", return_value=self._card_fleet(False)),
                  mock.patch.object(select_card.tempfile, "gettempdir", return_value=tmp)):
                c_path, _u, line = select_card.generate_selection_card()
            self.assertEqual(c_path.parent.stat().st_mode & 0o777, 0o700)
            self.assertLess(len(line.encode("utf-8")), 200)
    def test_posix_orphan_grandchild_pgid_sigkill(self) -> None:
        if os.name != "posix": self._platform_skip("POSIX 进程组 SIGKILL 孤立孙进程回收测试仅在 POSIX 平台执行")
        with tempfile.TemporaryDirectory(prefix="test-l2-pgid-") as tmp:
            pid_file = Path(tmp) / "grandchild.pid"
            script = ("import pathlib, signal, subprocess, sys, time\n"
                      f"pf = pathlib.Path({str(pid_file)!r})\n"
                      "gc = subprocess.Popen([sys.executable, '-B', '-c', "
                      "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)'])\n"
                      "pf.write_text(str(gc.pid), encoding='utf-8')\n"
                      "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\ntime.sleep(30)\n")
            proc = subprocess.Popen([sys.executable, "-B", "-c", script], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, text=True, start_new_session=True)
            try:
                deadline = time.monotonic() + 5.0
                while not pid_file.is_file() and time.monotonic() < deadline: time.sleep(0.05)
                self.assertTrue(pid_file.is_file())
                gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
            finally: peer_agent._kill_and_reap(proc)
            alive = True
            try:
                for _ in range(40):
                    os.kill(gc_pid, 0)
                    time.sleep(0.05)
            except ProcessLookupError:
                alive = False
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
        ok_m, py_h, mc = "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n", "import json,pathlib,sys;sys.stdin.read();", self._make_mock_cli; rp_c, rp_aw = partial(peer_agent.run_peer, target="codex"), lambda **k: peer_agent.run_peer(target="codex", preset="work", allow_write=["allowed.py"], **k)
        oos = ("ub_oos", py_h + "pathlib.Path('keep.txt').write_text('bad\\n',encoding='utf-8');pathlib.Path('new.txt').write_text('x\\n',encoding='utf-8');" + ok_m)
        idx = ("ub_idx", "import json,subprocess,sys;sys.stdin.read();oid=subprocess.run(['git','hash-object','-w','--stdin'],input=b'tamper\\n',capture_output=True,check=True).stdout.decode().strip();subprocess.run(['git','update-index','--cacheinfo',f'100644,{oid},keep.txt'],check=True);" + ok_m)
        compacted = ("cmp_ok", "import json,sys;sys.stdin.read();print(json.dumps({'type':'thread.compacted'}));" + ok_m)
        v_pass, v_rm = f'"{sys.executable}" -B -c pass', "git rm --cached -q locked.txt"
        v_hm = f'"{sys.executable}" -B -c "import subprocess;subprocess.run([\'git\',\'-c\',\'commit.gpgSign=false\',\'-c\',\'user.name=T\',\'-c\',\'user.email=t@e\',\'commit\',\'--allow-empty\',\'-q\',\'-m\',\'vhm\'],check=True)"'
        def _ctx(fn, *cms):
            with contextlib.ExitStack() as es: [es.enter_context(c) for c in cms]; return fn()
        @contextlib.contextmanager
        def sandbox(script=("d5_ok", "import json,sys;sys.stdin.read();" + ok_m), *, branches=False):
            with self._git_workspace() as (root, work):
                ub = root / "unborn"; ub.mkdir(); subprocess.run(["git", "init", "-q"], cwd=ub, check=True, capture_output=True); (ub / "keep.txt").write_text("v1\n", encoding="utf-8")
                if branches:
                    for g_c in (["branch", "br"], ["branch", "br\u00a0"], ["symbolic-ref", "refs/heads/sym_p", "refs/heads/br"], ["checkout", "-q", "br"]): subprocess.run(["git", *g_c], cwd=work, check=True, capture_output=True)
                yield root, work, ub, mc(root, *script)
        for isolated, expected in ((False, (3, "preserved_shared_dirty", "bad\n", True)), (True, (3, "rolled_back", "v1\n", False))):
            with self.subTest(case="unborn_rollback", isolated=isolated), sandbox(oos) as (root, work, ub, exe_oos):
                rc_u1, rec_u1 = rp_c(cwd=ub, prompt="unborn越界", preset="work",
                                     allow_write=["ok.py"], binary_override=exe_oos, isolated_candidate=isolated)
                self.assertEqual((rc_u1, rec_u1["rollback_status"], (ub / "keep.txt").read_text(encoding="utf-8"), (ub / "new.txt").exists()), expected)
        with self.subTest(case="unborn_index_tamper"), sandbox(idx) as (root, work, ub, exe_idx):
            subprocess.run(["git", "add", "--", "keep.txt"], cwd=ub, check=True, capture_output=True); (ub / "keep.txt").write_text("v2\n", encoding="utf-8")
            rc_u2, rec_u2 = rp_c(cwd=ub, prompt="unborn索引篡改", preset="clean", binary_override=exe_idx)
            self.assertEqual((rc_u2, rec_u2["error_code"]), (1, "readonly_violation"))
        with self.subTest(case="compacted_verify_candidate_changed"), sandbox(compacted) as (root, work, _, exe_cmp):
            rc_cv, rec_cv = rp_c(cwd=work, prompt="压缩后自检改索引", preset="work", isolated_candidate=True, verify_cmd=v_rm, binary_override=exe_cmp)
            self.assertEqual((rc_cv, rec_cv["error_code"], rec_cv["compaction_detected"]), (1, "candidate_changed", True))
        for pr, aw, exp_t in (("work", ["--allow-write", "allowed.py"], (3, "scope_violation")), ("clean", [], (1, "readonly_violation"))):
            with self.subTest(case="interrupt_fallback_consistency", preset=pr), sandbox(oos) as (root, work, _, exe_oos):
                with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_oos, "version": "1.0"}), mock.patch.object(core, "atomic_write_text", side_effect=peer_agent._SignalInterrupt(15)):
                    rc_m = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", pr, *aw, "--prompt", "中断违规核验"])
                r_new = self._read_receipt(work, readonly=pr == "clean")
                self.assertEqual((rc_m, r_new["exit_code"], r_new["error_code"], r_new["verdict"]), (exp_t[0], exp_t[0], exp_t[1], "rejected_scope_violation"))
        with self.subTest(case="unborn_allow_write_index_tamper"), sandbox(idx) as (root, work, ub, exe_idx):
            subprocess.run(["git", "add", "--", "keep.txt"], cwd=ub, check=True, capture_output=True); (ub / "keep.txt").write_text("v3\n", encoding="utf-8")
            rc_u3, rec_u3 = rp_c(cwd=ub, prompt="unborn白名单索引篡改", preset="work", allow_write=["ok.py"], binary_override=exe_idx)
            self.assertEqual((rc_u3, rec_u3["error_code"], rec_u3["out_of_scope_files"]), (3, "scope_violation", ["keep.txt"]))
        with self.subTest(case="prestaged_preserved_and_index_failure"), sandbox(compacted) as (root, work, _, exe_cmp):
            (work / "staged_old.txt").write_text("old\n", encoding="utf-8"); subprocess.run(["git", "add", "--", "staged_old.txt"], cwd=work, check=True, capture_output=True)
            exe_add_ok = mc(root, "add_ok", "import json,pathlib,subprocess,sys;sys.stdin.read();pathlib.Path('ok.py').write_text('y=1\\n',encoding='utf-8');subprocess.run(['git','add','--','ok.py'],check=True);" + ok_m)
            rc_ps, rec_ps = rp_c(cwd=work, prompt="仅暂存白名单", preset="work", allow_write=["ok.py"], binary_override=exe_add_ok)
            with mock.patch.object(peer_agent, "_index_identity", side_effect=[b"init", None]): rc_if, rec_if = rp_c(cwd=work, prompt="索引核对失败", preset="work", allow_write=["ok.py"], binary_override=exe_cmp)
            self.assertEqual(((rc_ps, rec_ps["error_code"], rec_ps["changed_files"]), (rc_if, rec_if["error_code"], rec_if["rollback_status"])), ((0, None, ["ok.py"]), (1, "snapshot_unavailable", "unavailable")))
        for patch_fn, script, exp_ir in (("_git_worktree_snapshot", compacted, (130, "interrupted", "not_checked_interrupted")), ("_rollback_changed_files", oos, (3, "scope_violation", "interrupted"))):
            with self.subTest(case="interrupt_rollback_truth", fn=patch_fn), sandbox(script) as (root, work, _, cli_b):
                se = peer_agent._SignalInterrupt(15) if patch_fn == "_rollback_changed_files" else [peer_agent._git_worktree_snapshot(work), peer_agent._SignalInterrupt(15)]
                with mock.patch.object(peer_agent, patch_fn, side_effect=se), self.assertRaises(peer_agent._SignalInterrupt): rp_aw(cwd=work, prompt="中断回滚真实性", binary_override=cli_b)
                r_ir = self._read_receipt(work); self.assertEqual((r_ir["exit_code"], r_ir["error_code"], r_ir["rollback_status"]), exp_ir)
        with self.subTest(case="b1a_staged_receipt"), sandbox() as (root, work, *_): rc_1a, rec_1a = rp_aw(cwd=work, prompt="暂存回执", binary_override=mc(root, "b1a", "import json,pathlib,subprocess,sys;sys.stdin.read();p=pathlib.Path('.agents/subagent_receipts/kept.txt');p.parent.mkdir(parents=True,exist_ok=True);p.write_text('k\\n',encoding='utf-8');subprocess.run(['git','add','-f','--','.agents/subagent_receipts/kept.txt'],check=True);" + ok_m)); self.assertEqual((rc_1a, rec_1a["error_code"], rec_1a["out_of_scope_files"]), (3, "scope_violation", [".agents/subagent_receipts/kept.txt"]))
        with self.subTest(case="b1b_unattributed_idx"), sandbox(compacted) as (root, work, _, exe_cmp), mock.patch.object(peer_agent, "_index_identity", side_effect=[b"i0", b"i1", b"i0", b"i0", b"i1"]): rc_1b, rec_1b = rp_aw(cwd=work, prompt="无归因索引", binary_override=exe_cmp); rc_1c, rec_1c = rp_aw(cwd=work, prompt="自检无归因索引", verify_cmd=v_pass, binary_override=exe_cmp); self.assertEqual((rc_1b, rec_1b["error_code"], rc_1c, rec_1c["error_code"]), (3, "scope_violation", 3, "scope_violation"))
        with self.subTest(case="b2_nbsp_head_and_symref"), sandbox(branches=True) as (root, work, *_): rc_2a, rec_2a = rp_aw(cwd=work, prompt="NBSP切分支", binary_override=mc(root, "b2a", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','symbolic-ref','HEAD','refs/heads/br\\u00a0'],check=True);" + ok_m)); rc_2b, rec_2b = rp_aw(cwd=work, prompt="symref改向", binary_override=mc(root, "b2b", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','symbolic-ref','refs/heads/sym_p','refs/heads/br\\u00a0'],check=True);" + ok_m)); self.assertEqual((rc_2a, rec_2a["error_code"], rc_2b, rec_2b["error_code"]), (3, "scope_violation", 3, "scope_violation"))
        with self.subTest(case="b3_preexisting_hidden_flag"), sandbox() as (root, work, *_): subprocess.run(["git", "update-index", "--assume-unchanged", "--", "locked.txt"], cwd=work, check=True); rc_3a, rec_3a = rp_aw(cwd=work, prompt="预置隐藏篡改", binary_override=mc(root, "b3a", py_h + "pathlib.Path('locked.txt').write_text('tamper\\n',encoding='utf-8');" + ok_m)); b3_bytes = (work / "locked.txt").read_bytes(); (work / "locked.txt").write_bytes(b"original\n"); rc_3b, rec_3b = rp_aw(cwd=work, prompt="预置隐藏未动", binary_override=mc(root, "b3b", py_h + "pathlib.Path('allowed.py').write_text('x = 9\\n',encoding='utf-8');" + ok_m)); self.assertEqual(((rc_3a, rec_3a["out_of_scope_files"], rec_3a["rollback_status"], b3_bytes), (rc_3b, rec_3b["changed_files"])), ((3, ["locked.txt"], "rolled_back", b"original\n"), (0, ["allowed.py"])))
        with self.subTest(case="b4_preexisting_dirty_ref_move"), sandbox() as (root, work, *_): (work / "locked.txt").write_text("pre_dirty\n", encoding="utf-8"); rc_4, rec_4 = rp_aw(cwd=work, prompt="预存脏文件建标签", binary_override=mc(root, "b4", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','tag','v_same'],check=True);" + ok_m)); self.assertEqual((rc_4, rec_4["error_code"], rec_4["changed_files"], rec_4["out_of_scope_files"]), (3, "scope_violation", [], None))
        with self.subTest(case="b5_gitignore_rollback_preserves_ignored"), sandbox() as (root, work, *_):
            (work / ".gitignore").write_text("*.secret\n", encoding="utf-8"); subprocess.run(["git", "-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-am", "b5_ig"], cwd=work, check=True, capture_output=True)
            sec = work / "sub" / "data.secret"; sec.parent.mkdir(exist_ok=True); sec.write_text("keep_secret\n", encoding="utf-8"); rc_5a, rec_5a = rp_aw(cwd=work, prompt="新建嵌套忽略反规则", binary_override=mc(root, "b5a", py_h + "pathlib.Path('sub/.gitignore').write_text('!*.secret\\n',encoding='utf-8');pathlib.Path('evil.txt').write_text('x\\n',encoding='utf-8');" + ok_m))
            self._assert_receipt_contract(rec_5a); self.assertEqual((rc_5a, rec_5a["error_code"], rec_5a["rollback_status"], sec.exists() and sec.read_text(encoding="utf-8"), (work / "evil.txt").exists(), (work / "sub" / ".gitignore").exists()), (3, "scope_violation", "rolled_back", "keep_secret\n", False, False))
            rc_5b, rec_5b = rp_c(cwd=work, prompt="白名单清空忽略规则", preset="work", allow_write=[".gitignore"], binary_override=mc(root, "b5b", py_h + "pathlib.Path('.gitignore').write_text('',encoding='utf-8');" + ok_m)); self._assert_receipt_contract(rec_5b); self.assertEqual((rc_5b, rec_5b["error_code"], rec_5b["rollback_status"], sec.exists() and sec.read_text(encoding="utf-8")), (3, "scope_violation", "unavailable", "keep_secret\n"))
        with self.subTest(case="c1_nested_ignored_gitignore_preserved"), sandbox() as (root, work, *_): (work / ".gitignore").write_text("/sub/\n", encoding="utf-8"); subprocess.run(["git", "-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-am", "c1_ig"], cwd=work, check=True, capture_output=True); sub_ig = work / "sub" / ".gitignore"; sub_ig.parent.mkdir(exist_ok=True); sub_ig.write_text("# keep_sub_ig\n", encoding="utf-8"); sec = work / "sub" / "data.secret"; sec.write_text("keep_secret\n", encoding="utf-8"); rc_c1, rec_c1 = rp_aw(cwd=work, prompt="父忽略子gitignore回滚", binary_override=mc(root, "c1", py_h + "pathlib.Path('.gitignore').write_text('',encoding='utf-8');pathlib.Path('evil_c1.txt').write_text('x\\n',encoding='utf-8');" + ok_m)); obs_c1 = (rc_c1, rec_c1["rollback_status"], sub_ig.exists() and sub_ig.read_text(encoding="utf-8"), sec.exists() and sec.read_text(encoding="utf-8"), (work / "evil_c1.txt").exists()); self.assertEqual(obs_c1, (3, "rolled_back", "# keep_sub_ig\n", "keep_secret\n", False))
        with self.subTest(case="c2_head_direct_symref_no_recurse"), sandbox(branches=True) as (root, work, *_): rc_c2, rec_c2 = rp_aw(cwd=work, prompt="HEAD直接符号引用改向", binary_override=mc(root, "c2", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','symbolic-ref','HEAD','refs/heads/sym_p'],check=True);" + ok_m)); self.assertEqual((rc_c2, rec_c2["error_code"], rec_c2["scope_violation"], rec_c2["rollback_status"]), (3, "scope_violation", True, "unavailable"))
        with self.subTest(case="c3_verify_step_unattributed_idx"), sandbox() as (root, work, *_), mock.patch.object(peer_agent, "_index_identity", side_effect=[b"i0", b"i1", b"i2"]): exe_c3 = mc(root, "c3", "import json,pathlib,subprocess,sys;sys.stdin.read();pathlib.Path('allowed.py').write_text('x = 3\\n',encoding='utf-8');subprocess.run(['git','add','--','allowed.py'],check=True);" + ok_m); rc_c3, rec_c3 = rp_aw(cwd=work, prompt="自检阶段无归因索引", verify_cmd=v_pass, binary_override=exe_c3); self.assertEqual((rc_c3, rec_c3["error_code"], rec_c3["scope_violation"], rec_c3["rollback_status"]), (3, "scope_violation", True, "unavailable"))
        with self.subTest(case="c4_large_hidden_streaming_hash"), sandbox() as (root, work, *_): big_sz = peer_agent._GIT_HASH_MAX_BYTES + 16; subprocess.run(["git", "update-index", "--assume-unchanged", "--", "locked.txt"], cwd=work, check=True); rc_4r, rec_4r = rp_aw(cwd=work, prompt="隐藏小文件扩容回滚", binary_override=mc(root, "c4r", py_h + f"pathlib.Path('locked.txt').write_bytes(b'C'*{big_sz});" + ok_m)); rb_4r = (rc_4r, rec_4r["rollback_status"], (work / "locked.txt").read_bytes()); (work / "locked.txt").write_bytes(b"A" * big_sz); rc_c4, rec_c4 = rp_aw(cwd=work, prompt="大体积隐藏文件流式哈希", binary_override=mc(root, "c4", f"import json,os,pathlib,sys;sys.stdin.read();p=pathlib.Path('locked.txt');st=p.stat();p.write_bytes(b'B'*{big_sz});os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns));" + ok_m)); self.assertEqual((rb_4r, (rc_c4, rec_c4["error_code"], rec_c4["changed_files"], rec_c4["out_of_scope_files"], rec_c4["scope_violation"])), ((3, "rolled_back", b"original\n"), (3, "scope_violation", ["locked.txt"], ["locked.txt"], True)))
        for fn_c5 in ("_extract_stream_info", "_find_out_of_scope_files"):
            with self.subTest(case="c5_interrupt_atomic_worktree_commit", fn=fn_c5), sandbox(oos) as (root, work, _, exe_oos), mock.patch.object(peer_agent, fn_c5, side_effect=peer_agent._SignalInterrupt(15)): self.assertRaises(peer_agent._SignalInterrupt, peer_agent.run_peer, target="codex", cwd=work, prompt="中断原子提交", preset="clean", binary_override=exe_oos); r_c5 = self._read_receipt(work, readonly=True); self.assertEqual((r_c5["exit_code"], r_c5["error_code"], r_c5["verdict"], r_c5["scope_violation"], r_c5["changed_files"], r_c5["changed_files_count"], r_c5["out_of_scope_files"], r_c5["rollback_status"]), (130, "interrupted", "failed_process", False, None, None, None, "not_checked_interrupted")); self.assertIsNone(r_c5["answer_file"])
        with self.subTest(case="d1_self_ignored_gitignore_preserves_preignored"), sandbox(compacted) as (root, work, _, exe_cmp):
            g_cfg = ["-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]; subprocess.run(["git", "rm", "-f", "-q", "--", ".gitignore"], cwd=work, check=True); subprocess.run(["git", *g_cfg, "commit", "-q", "-m", "d1_rm_ig"], cwd=work, check=True, capture_output=True)
            (work / ".gitignore").write_text("/.gitignore\n/sub/\n", encoding="utf-8"); sub_d = work / "sub"; sub_d.mkdir(exist_ok=True); (sub_d / ".gitignore").write_text("# pre_sub_ig\n", encoding="utf-8"); (sub_d / "keep.txt").write_text("pre_keep\n", encoding="utf-8")
            rc_d1, rec_d1 = rp_aw(cwd=work, prompt="自忽略gitignore保护既有被忽略文件", binary_override=mc(root, "d1", py_h + "pathlib.Path('.gitignore').write_text('/.gitignore\\n',encoding='utf-8');" + ok_m))
            with mock.patch.object(peer_agent, "_git_ignored_entries", return_value=None): rc_d1e, rec_d1e = rp_c(cwd=work, prompt="忽略采集失败拒止", preset="clean", binary_override=exe_cmp)
            obs_d1 = (rc_d1, rec_d1["error_code"], rec_d1["rollback_status"] in ("unavailable", "partial_failed"), (sub_d / ".gitignore").is_file() and (sub_d / ".gitignore").read_text(encoding="utf-8"), (sub_d / "keep.txt").is_file() and (sub_d / "keep.txt").read_text(encoding="utf-8"), rc_d1e, rec_d1e["error_code"])
            self.assertEqual(obs_d1, (3, "scope_violation", True, "# pre_sub_ig\n", "pre_keep\n", 2, "snapshot_unavailable"))
        with self.subTest(case="d2_allow_write_hidden_untracked_cleanup_and_residual"), sandbox() as (root, work, *_):
            allowed_before = (work / "allowed.py").read_bytes()
            rc_d2a, rec_d2a = rp_aw(cwd=work, prompt="白名单回滚暴露越界新文件清理", binary_override=mc(root, "d2a", py_h + "pathlib.Path('allowed.py').write_text('x = 7\\n',encoding='utf-8');pathlib.Path('.gitignore').write_text('hidden.txt\\nx.txt\\n',encoding='utf-8');pathlib.Path('x.txt').write_text('rogue\\n',encoding='utf-8');" + ok_m))
            obs_d2a = (rc_d2a, rec_d2a["error_code"], rec_d2a["rollback_status"], (work / "x.txt").exists(), (work / "allowed.py").read_text(encoding="utf-8"), (work / ".gitignore").read_text(encoding="utf-8"))
            (work / "allowed.py").write_bytes(allowed_before)
            rc_d2b, rec_d2b = rp_aw(cwd=work, prompt="白名单回滚超限残留复检", binary_override=mc(root, "d2b", py_h + f"pathlib.Path('.gitignore').write_text('hidden.txt\\nbig_x.bin\\n',encoding='utf-8');pathlib.Path('big_x.bin').write_bytes(b'Z'*{peer_agent._GIT_HASH_MAX_BYTES + 8});" + ok_m))
            obs_d2b = (rc_d2b, rec_d2b["error_code"], rec_d2b["rollback_status"], (work / "big_x.bin").is_file()); self.assertEqual((obs_d2a, obs_d2b), ((3, "scope_violation", "rolled_back", False, "x = 7\n", "hidden.txt\n"), (3, "scope_violation", "partial_failed", True)))
        with self.subTest(case="d3_head_symref_strict_utf8"), sandbox(compacted) as (root, work, _, exe_cmp):
            ub3 = root / "ub3"; ub3.mkdir(); subprocess.run(["git", "init", "-q"], cwd=ub3, check=True, capture_output=True); (ub3 / ".git" / "HEAD").write_bytes(b"ref: refs/heads/br_\xfe\n"); hs_fe = peer_agent._git_head_state(ub3); rc_d3a, rec_d3a = rp_c(cwd=ub3, prompt="非法UTF8初始HEAD拒止", preset="clean", binary_override=exe_cmp)
            (ub3 / ".git" / "HEAD").write_bytes(b"ref: refs/heads/main\n"); rc_d3b, rec_d3b = rp_c(cwd=ub3, prompt="运行期篡改非法UTF8符号引用", preset="clean", binary_override=mc(root, "d3b", py_h + "pathlib.Path('.git/HEAD').write_bytes(b'ref: refs/heads/br_\\xff\\n');" + ok_m)); self.assertEqual((hs_fe, rc_d3a, rec_d3a["error_code"], rc_d3b, rec_d3b["error_code"]), (None, 2, "snapshot_unavailable", 1, "snapshot_unavailable"))
        with self.subTest(case="d4_hidden_non_H_lstat_open_vanish_race"), sandbox() as (root, work, *_):
            subprocess.run(["git", "update-index", "--assume-unchanged", "--", "locked.txt"], cwd=work, check=True); real_open = os.open
            with mock.patch.object(peer_agent.os, "open", side_effect=lambda p, *a, **k: (_ for _ in ()).throw(FileNotFoundError(2, "vanished")) if str(p).replace("\\", "/").endswith("/locked.txt") else real_open(p, *a, **k)): snap_d4 = peer_agent._git_worktree_snapshot(work)
            self.assertIsNone(snap_d4)
        with self.subTest(case="d5_terminal_receipt_written_interrupt_exit_sync"), sandbox() as (root, work, _, exe_ok):
            orig_sw = peer_agent._safe_write_terminal_receipt; sw_hits: list[int] = []
            def _sw_once(*a, **kw):
                p = orig_sw(*a, **kw); sw_hits.append(1)
                if len(sw_hits) == 1: raise peer_agent._SignalInterrupt(15)
                return p
            with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=_sw_once), contextlib.redirect_stdout(io.StringIO()): rc_d5 = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "终态落盘后中断退出码同步"])
            r_d5 = self._read_receipt(work, readonly=True); self.assertEqual((rc_d5, r_d5["exit_code"], r_d5["error_code"]), (0, 0, None))
        with self.subTest(case="d6_runtime_value_os_error_exit_code_1_aligned"), sandbox() as (root, work, _, exe_ok):
            obs_d6 = []
            for exc_6 in (ValueError("bad_stream"), OSError("bad_io")):
                seen_d6 = set(peer_agent._receipt_dir(work).glob("*.json"))
                with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(peer_agent, "_extract_stream_info", side_effect=exc_6), contextlib.redirect_stdout(io.StringIO()): rc_d6 = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "运行期异常退出码对齐"])
                r_d6 = self._read_receipt(work, seen_d6, readonly=True); self._assert_receipt_contract(r_d6); self.assertIsNone(r_d6["answer_file"]); obs_d6.append((rc_d6, r_d6["exit_code"], r_d6["error_code"], r_d6["error_detail"]))
            with contextlib.redirect_stdout(io.StringIO()): rc_pre = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "work", "--allow-write", "../bad", "--prompt", "启动前参数错误"])
            self.assertEqual((obs_d6, rc_pre), ([(1, 1, "internal_error", "internal_error: ValueError"), (1, 1, "internal_error", "internal_error: OSError")], 2))
        with self.subTest(case="e1_reignored_new_file_cleanup_and_exact_ls_ignored"), sandbox() as (root, work, *_):
            rc_e1a, rec_e1a = rp_aw(cwd=work, prompt="恢复gitignore后清理被重新忽略新文件", binary_override=mc(root, "e1a", py_h + "pathlib.Path('.gitignore').write_text('',encoding='utf-8');pathlib.Path('hidden.txt').write_text('rogue_h\\n',encoding='utf-8');" + ok_m))
            obs_e1a = (rc_e1a, rec_e1a["rollback_status"], (work / "hidden.txt").exists(), (work / ".gitignore").read_text(encoding="utf-8")); (work / "hidden.txt").unlink(missing_ok=True); g_e1 = ["-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]; (work / ".gitignore").write_text("hidden.txt\n/sub/\n", encoding="utf-8"); subprocess.run(["git", *g_e1, "commit", "-q", "-am", "e1_sub"], cwd=work, check=True, capture_output=True)
            kp_s = work / "sub" / "keep.secret"; kp_s.parent.mkdir(exist_ok=True); kp_s.write_text("keep\n", encoding="utf-8"); rc_e1b, rec_e1b = rp_aw(cwd=work, prompt="同目录既有忽略与越界新建区分", binary_override=mc(root, "e1b", py_h + "pathlib.Path('.gitignore').write_text('hidden.txt\\n',encoding='utf-8');pathlib.Path('sub/rogue.secret').write_text('r1\\n',encoding='utf-8');" + ok_m))
            obs_e1b = (rc_e1b, rec_e1b["rollback_status"], kp_s.is_file() and kp_s.read_text(encoding="utf-8"), (work / "sub" / "rogue.secret").exists()); (work / "sub" / "rogue.secret").unlink(missing_ok=True); rc_e1c, rec_e1c = rp_aw(cwd=work, prompt="未改gitignore夹带新建被忽略越界文件", binary_override=mc(root, "e1c", py_h + "pathlib.Path('locked.txt').write_text('bad\\n',encoding='utf-8');pathlib.Path('sub/rogue2.secret').write_text('r2\\n',encoding='utf-8');" + ok_m))
            obs_e1c = (rc_e1c, rec_e1c["rollback_status"], kp_s.is_file(), (work / "sub" / "rogue2.secret").exists()); self.assertEqual((obs_e1a, obs_e1b, obs_e1c), ((3, "rolled_back", False, "hidden.txt\n"), (3, "rolled_back", "keep\n", False), (3, "rolled_back", True, False)))
        with self.subTest(case="e2_plain_work_corrupt_git_not_rejected_by_ignored_probe"), sandbox() as (root, work, _, exe_ok):
            bad_g = root / "bad_git"; bad_g.mkdir(); subprocess.run(["git", "init", "-q"], cwd=bad_g, check=True, capture_output=True); (bad_g / ".git" / "index").write_bytes(b"CORRUPT_INDEX"); rc_e2, rec_e2 = rp_c(cwd=bad_g, prompt="普通work容忍损坏git", preset="work", binary_override=exe_ok); self.assertEqual((rc_e2, rec_e2["error_code"]), (0, None))
        with self.subTest(case="e3_hidden_non_H_post_read_lstat_samestat_race"), sandbox() as (root, work, *_):
            subprocess.run(["git", "update-index", "--assume-unchanged", "--", "locked.txt"], cwd=work, check=True); st_l = (work / "locked.txt").lstat(); real_rd = os.read
            def _rd_bump(fd: int, n: int) -> bytes:
                b = real_rd(fd, n); (os.utime(work / "locked.txt", ns=(st_l.st_atime_ns, st_l.st_mtime_ns + 1_000_000)) if b == b"original\n" else None); return b
            with mock.patch.object(peer_agent.os, "read", side_effect=_rd_bump): snap_e3 = peer_agent._git_worktree_snapshot(work)
            self.assertIsNone(snap_e3)
        with self.subTest(case="e4_head_moved_precedes_snap_check_failed"), sandbox() as (root, work, _, exe_ok):
            exe_hm = mc(root, "e4_hm", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','-c','commit.gpgSign=false','-c','user.name=T','-c','user.email=t@e','commit','--allow-empty','-q','-m','hm'],check=True);" + ok_m); obs_e4 = []
            for kw4 in ({"preset": "clean"}, {"preset": "work", "allow_write": ["allowed.py"]}, {"preset": "work", "isolated_candidate": True}):
                with mock.patch.object(peer_agent, "_index_identity", side_effect=[b"i0", None]): rc4, rec4 = rp_c(cwd=work, prompt="HEAD越界优先于快照失败", binary_override=exe_hm, **kw4); obs_e4.append((rc4, rec4["error_code"], rec4["rollback_status"]))
            for kw4v in ({"preset": "work", "allow_write": ["allowed.py"]}, {"preset": "work", "isolated_candidate": True}):
                with mock.patch.object(peer_agent, "_index_identity", side_effect=[b"i0", b"i0", None]): rc4v, rec4v = rp_c(cwd=work, prompt="自检HEAD越界优先于快照失败", verify_cmd=v_hm, binary_override=exe_ok, **kw4v); obs_e4.append((rc4v, rec4v["error_code"], rec4v["rollback_status"]))
            self.assertEqual(obs_e4, [(1, "readonly_violation", "unavailable"), (3, "scope_violation", "unavailable"), (1, "candidate_changed", "unavailable"), (3, "scope_violation", "unavailable"), (1, "candidate_changed", "unavailable")])
        with self.subTest(case="e5_exclusive_json_cleanup_strict_readback_and_except_interrupt_sync"), sandbox() as (root, work, _, exe_ok):
            excl_p, excl_ok, real_fdo, cdir = root / "excl_zero.json", root / "excl_ok.json", os.fdopen, work / ".cae" / "cloud_status"; cdir.mkdir(parents=True, exist_ok=True)
            _BoomFp = type("_BoomFp", (), {"__init__": lambda s, fp: setattr(s, "_fp", fp), "write": lambda s, _b: (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)), "close": lambda s: s._fp.close()})
            with mock.patch.object(peer_agent.os, "fdopen", side_effect=lambda fd, mode, *a, **k: _BoomFp(real_fdo(fd, mode, *a, **k))): self.assertRaises(peer_agent._SignalInterrupt, peer_agent._write_exclusive_json, excl_p, {"k": 1})
            with mock.patch.object(peer_agent.os, "link", side_effect=OSError(1, "nolink")): peer_agent._write_exclusive_json(excl_ok, {"k": 2}); loc_d5 = peer_agent._receipt_dir(work); real_awt = core.atomic_write_text; orig_sw5 = peer_agent._safe_write_terminal_receipt
            for preset, expected_projection in (("clean", []), ("work", [1])):
                sw_e5, seen_e5a, seen_proj = [], set(loc_d5.glob("*.json")), set(cdir.glob("*.json"))
                _sw_e5 = lambda p, payload, **kw: (sw_e5.append(1), Path(p).write_text("[" * 50_000, encoding="utf-8"), core.atomic_write_json(loc_d5 / Path(p).name, {**payload, "receipt_file": str(loc_d5 / Path(p).name)}), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)) if len(sw_e5) == 1 else (loc_d5 / Path(p).name))[3]
                with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(peer_agent, "_extract_stream_info", side_effect=ValueError("stream_err")), mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=_sw_e5), contextlib.redirect_stdout(io.StringIO()): rc_e5a = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", preset, "--receipt-dir", str(root / "primary"), "--prompt", "异常落盘中断同步"])
                r_e5a = self._read_receipt(work, seen_e5a, readonly=preset == "clean"); proj_5a = [json.loads(p.read_text(encoding="utf-8")) for p in (set(cdir.glob("*.json")) - seen_proj) if p.name.endswith("_finished.json")]
                self.assertEqual((rc_e5a, r_e5a["exit_code"], [proj["exit_code"] for proj in proj_5a]), (1, 1, expected_projection))
                if preset == "clean": self.assertEqual(list(cdir.iterdir()), [])
            seen_e5b = set(loc_d5.glob("*.json")); _corrupt_then_sig = lambda p, *a, **k: (Path(p).with_suffix(".json").write_text("[]", encoding="utf-8"), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15))) if str(p).endswith(".md") else real_awt(p, *a, **k)
            with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(core, "atomic_write_text", side_effect=_corrupt_then_sig), contextlib.redirect_stdout(io.StringIO()): rc_e5b = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "残缺数组JSON覆盖修复"])
            r_e5b = self._read_receipt(work, seen_e5b, readonly=True); sw_fin: list[int] = []; seen_e5c = set(loc_d5.glob("*.json")); _sw_fin = lambda p, payload, **kw: (sw_fin.append(1), (_ for _ in ()).throw(OSError("busy")) if len(sw_fin) == 1 else (orig_sw5(p, payload, **kw), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)))[0])[1]
            with mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"}), mock.patch.object(peer_agent, "_extract_stream_info", side_effect=ValueError("fin_err")), mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=_sw_fin), contextlib.redirect_stdout(io.StringIO()): rc_e5c = peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", "clean", "--prompt", "finally内部信号退出码同步"])
            r_e5c = self._read_receipt(work, seen_e5c, readonly=True); rem_run = list(loc_d5.glob("*.running.json")); self.assertEqual((excl_p.exists(), json.loads(excl_ok.read_text(encoding="utf-8"))["k"], list(root.glob(".excl_*.tmp")), rc_e5b, isinstance(r_e5b, dict) and r_e5b.get("exit_code"), rc_e5c, r_e5c["exit_code"], rem_run), (False, 2, [], 130, 130, 1, 1, []))
        with self.subTest(case="f1_ignored_receipt_self_ignored_nested_gitignore_and_missing_preignored"), sandbox() as (root, work, *_):
            g_f1 = ["-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]; (work / ".gitignore").write_text("*.secret\n/sub/.gitignore\n.agents/\n", encoding="utf-8"); subprocess.run(["git", *g_f1, "commit", "-q", "-am", "f1_ig"], cwd=work, check=True, capture_output=True); sec_f = work / "sub" / "data.secret"; sec_f.parent.mkdir(exist_ok=True); sec_f.write_text("keep\n", encoding="utf-8"); sec2 = work / "sub2" / "s.secret"; sec2.parent.mkdir(exist_ok=True); sec2.write_text("k2\n", encoding="utf-8"); rc_f1a, rec_f1a = rp_aw(cwd=work, prompt="自忽略嵌套gitignore与被忽略回执保护", binary_override=mc(root, "f1a", py_h + "pathlib.Path('sub2/.gitignore').write_text('/.gitignore\\n!*.secret\\n',encoding='utf-8');" + ok_m))
            rc_f1b, rec_f1b = rp_aw(cwd=work, prompt="重忽略嵌套gitignore暴露新文件清理", binary_override=mc(root, "f1b", py_h + "pathlib.Path('.gitignore').write_text('',encoding='utf-8');pathlib.Path('sub/.gitignore').write_text('*.tmp\\n',encoding='utf-8');pathlib.Path('sub/new.tmp').write_text('t\\n',encoding='utf-8');" + ok_m)); sec_fb = sec_f.read_text(encoding="utf-8"); rc_f1c, rec_f1c = rp_aw(cwd=work, prompt="删除既有被忽略文件报partial_failed", binary_override=mc(root, "f1c", py_h + "pathlib.Path('locked.txt').write_text('bad\\n',encoding='utf-8');pathlib.Path('sub/data.secret').unlink();" + ok_m))
            obs_f1 = ((rc_f1a, rec_f1a["rollback_status"], Path(rec_f1a["stream_log"]).is_file(), (work / "sub2" / ".gitignore").exists(), sec2.read_text(encoding="utf-8")), (rc_f1b, rec_f1b["rollback_status"], (work / "sub" / ".gitignore").exists(), (work / "sub" / "new.tmp").exists(), sec_fb), (rc_f1c, rec_f1c["rollback_status"], Path(rec_f1c["stream_log"]).is_file(), (work / "locked.txt").read_bytes())); self.assertEqual(obs_f1, ((3, "rolled_back", True, False, "k2\n"), (3, "rolled_back", False, False, "keep\n"), (3, "partial_failed", True, b"original\n")))
        with self.subTest(case="f2_git_root_none_guard_confirmed_idx_over_snap_fail_and_verify_quota_guard"), sandbox() as (root, work, _, exe_ok):
            with mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value={}), mock.patch.object(peer_agent, "_resolve_git_root", return_value=None): rc_f2a, rec_f2a = rp_c(cwd=work, prompt="无git_root拒止", preset="work", isolated_candidate=True, binary_override=exe_ok)
            h0, i0 = peer_agent._git_head_state(work), peer_agent._index_identity(work); exe_rmi = mc(root, "f2_rmi", "import json,subprocess,sys;sys.stdin.read();subprocess.run(['git','rm','--cached','-q','locked.txt'],check=True);" + ok_m); exe_qe = mc(root, "f2_qe", py_h + "pathlib.Path('allowed.py').write_text('x = 5\\n',encoding='utf-8');print(json.dumps({'type':'error','message':'Your account doesn\\'t have an eligible Pro plan.'}));sys.exit(1)\n"); obs_f2 = [(rc_f2a, rec_f2a["error_code"])]
            for kw2, hs_seq in (({"preset": "work", "allow_write": ["allowed.py"], "binary_override": exe_rmi}, [h0, None]), ({"preset": "clean", "binary_override": exe_rmi}, [h0, None]), ({"preset": "work", "allow_write": ["allowed.py"], "verify_cmd": v_rm, "binary_override": exe_ok}, [h0, h0, None])):
                with mock.patch.object(peer_agent, "_git_head_state", side_effect=hs_seq): rc2, rec2 = rp_c(cwd=work, prompt="已确认索引违规优先", **kw2); subprocess.run(["git", "reset", "-q"], cwd=work, check=True); obs_f2.append((rc2, rec2["error_code"]))
            with mock.patch.object(peer_agent, "_index_identity", side_effect=[i0, i0, None]): rc_f2q, rec_f2q = rp_c(cwd=work, prompt="自检快照失败保留配额错误", preset="work", isolated_candidate=True, verify_cmd=v_hm, binary_override=exe_qe); self.assertEqual((*obs_f2, (rc_f2q, rec_f2q["error_code"], rec_f2q["verdict"])), ((2, "snapshot_unavailable"), (3, "scope_violation"), (1, "readonly_violation"), (3, "scope_violation"), (1, "quota_exhausted", "stopped_quota_or_auth")))
        with self.subTest(case="g1_v13_half_fail_self_ignored_and_rename_preserve"), sandbox() as (root, work, _, exe_ok): exe_si = mc(root, "g_si", py_h + "d=pathlib.Path('sub_new');d.mkdir(exist_ok=True);(d/'.gitignore').write_text('*\\n',encoding='utf-8');(d/'evil.py').write_text('x=1\\n',encoding='utf-8');" + ok_m); g_g = ["-c", f"core.hooksPath={root / 'empty-hooks'}", "-c", "commit.gpgSign=false", "-c", "user.name=T", "-c", "user.email=t@e"]; rc_g1, rec_g1 = _ctx(lambda: rp_c(cwd=work, prompt="只读半失败拒止", preset="clean", binary_override=exe_ok), mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value={}), mock.patch.object(peer_agent, "_resolve_git_root", return_value=None)); rc_g2a, rec_g2a = rp_c(cwd=work, prompt="只读自忽略逃逸", preset="clean", binary_override=exe_si); [q.unlink(missing_ok=True) for q in (work / "sub_new" / "evil.py", work / "sub_new" / ".gitignore")]; (work / "sub_new").rmdir() if (work / "sub_new").exists() else None; rc_g2b, rec_g2b = rp_aw(cwd=work, prompt="白名单自忽略回滚", binary_override=exe_si); sub_gone = not (work / "sub_new").exists(); [q.unlink(missing_ok=True) for q in (work / "sub_new" / "evil.py", work / "sub_new" / ".gitignore")]; (work / "sub_new").rmdir() if (work / "sub_new").exists() else None; (work / ".gitignore").write_text("hidden.txt\n*.secret\n", encoding="utf-8"); subprocess.run(["git", *g_g, "commit", "-q", "-am", "g_ig"], cwd=work, check=True, capture_output=True); (work / "a.secret").write_text("only_copy\n", encoding="utf-8"); rc_g3, rec_g3 = rp_aw(cwd=work, prompt="改名保唯一副本", binary_override=mc(root, "g_rn", py_h + "pathlib.Path('a.secret').rename('b.secret');" + ok_m)); b_kept = (work / "b.secret").is_file() and (work / "b.secret").read_text(encoding="utf-8"); self.assertEqual(((rc_g1, rec_g1["error_code"]), (rc_g2a, rec_g2a["error_code"]), (rc_g2b, rec_g2b["error_code"], rec_g2b["rollback_status"], sub_gone), (rc_g3, rec_g3["error_code"], rec_g3["rollback_status"] in ("partial_failed", "unavailable"), b_kept)), ((2, "snapshot_unavailable"), (1, "readonly_violation"), (3, "scope_violation", "rolled_back", True), (3, "scope_violation", True, "only_copy\n")))
        with self.subTest(case="g2_v13_excl_json_receipt_repair_running_projection_and_main_sig"), sandbox() as (root, work, _, exe_ok):
            p_ex = root / "g_excl.json"; peer_agent._write_exclusive_json(p_ex, {"s": "a\ud800b"}); real_lex, real_awt_g, orig_pf, orig_sig = os.path.lexists, core.atomic_write_text, peer_agent._project_finished, peer_agent.signal.signal; _ctx(lambda: self.assertRaises(FileExistsError, peer_agent._write_exclusive_json, p_ex, {"s": "over"}), mock.patch.object(peer_agent.os.path, "lexists", side_effect=lambda q: False if Path(q).name == "g_excl.json" else real_lex(q)), mock.patch.object(peer_agent.os, "link", side_effect=OSError(1, "nolink"))); _p_sig = lambda p, *a, **k: (Path(p).with_suffix(".json").write_text('{"status":"completed","exit_code":0,"timestamp":"t"}', encoding="utf-8"), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15))) if str(p).endswith(".md") else real_awt_g(p, *a, **k); cb_m = lambda: mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": True, "path": exe_ok, "version": "1.0"})
            def launch(mode="clean"):
                return peer_agent.main(["--target", "codex", "--cwd", str(work), "--preset", mode, "--prompt", "v13终态收敛"])
            rc_g5 = _ctx(launch, cb_m(), mock.patch.object(core, "atomic_write_text", side_effect=_p_sig), contextlib.redirect_stdout(io.StringIO())); r_g5 = self._read_receipt(work, readonly=True); self._assert_receipt_contract(r_g5); rc_g6, _ = _ctx(lambda: peer_agent.run_peer(target="codex", cwd=work, prompt="落盘全败清理running", preset="clean", binary_override=exe_ok), mock.patch.object(peer_agent, "_safe_write_terminal_receipt", side_effect=OSError("disk_full"))); run_left = list(peer_agent._receipt_dir(work).glob("*.running.json")); cdir = work / ".cae" / "cloud_status"; cdir.mkdir(parents=True, exist_ok=True); seen_cf = set(cdir.glob("*_finished.json")); pf_n: list[int] = []
            for preset, finished_count in (("clean", 0), ("work", 1)):
                rc_g7a = _ctx(partial(launch, preset), cb_m(), mock.patch.object(peer_agent, "_project_finished", side_effect=lambda *a, **k: (pf_n.append(1), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)) if len(pf_n) == 1 else orig_pf(*a, **k))[1]), contextlib.redirect_stdout(io.StringIO())); n_cf7a = len(set(cdir.glob("*_finished.json")) - seen_cf)
                self.assertEqual((rc_g7a, n_cf7a), (0, finished_count))
                if preset == "clean": self.assertEqual((pf_n, list(cdir.iterdir())), ([], []))
            rc_g7b = _ctx(launch, cb_m(), mock.patch("builtins.print", side_effect=peer_agent._SignalInterrupt(15))); rc_g7c = _ctx(launch, cb_m(), mock.patch.object(peer_agent.signal, "signal", side_effect=lambda s, h: orig_sig(s, h) if getattr(h, "__name__", "") == "_on_term_signal" else (orig_sig(s, h), (_ for _ in ()).throw(peer_agent._SignalInterrupt(15)))[0]), contextlib.redirect_stdout(io.StringIO())); self.assertEqual((json.loads(p_ex.read_text(encoding="utf-8"))["s"], p_ex.lstat().st_nlink, rc_g5, r_g5["exit_code"], rc_g6, run_left, rc_g7b, rc_g7c), ("a?b", 1, 130, 130, 1, [], 0, 0))
if __name__ == "__main__":
    unittest.main()

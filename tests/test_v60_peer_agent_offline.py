# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""V6.0.0 离线黑盒验收测试：四端对称互调薄驱动 (peer_agent.py)。

纯离线执行，零外部 API 计费请求，严密核验：
1. 四端 CLI 参数拼装契约 (agy, codex, claude, dsh)；
2. 真实账号登录态保护 (零伪造 CODEX_HOME / CLAUDE_CONFIG_DIR / DSH_HOME，Claude 严禁 --bare)；
3. 标准输入 (stdin) 写入与即时 EOF 关闭机制；
4. 原子结构化完工回执 (subagent_receipts/*.json) 校验 (<= 2 KB，Schema 完整性)；
5. 进程树级联终止 (Windows taskkill / POSIX killpg)。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'template' / 'user-guard' / 'skills' / 'cae-harness' / 'scripts'
PEER_AGENT_PATH = SCRIPTS_DIR / 'peer_agent.py'


def use_legacy_catalog(case, home: Path):
    """固定历史画像，使原有别名与旧版候选断言独立于当前订阅。"""
    catalog_file = home / "legacy-profile.json"
    profile = {
        "client_catalog_rules": {
            "codex": {"deep_tags":["astra"], "workhorse_families":["sol", "astra"]},
            "agy": {"family_priority":["carbon", "neon"], "code_families":["neon"]},
            "claude": {"alias_map":{"kimi":"k3.1-pro[1m]", "k3":"k3.1-pro[1m]"}},
            "dsh": {"alias_map":{"deepseek":"deepseek-v4-pro"}, "default_model":"deepseek-v4-pro"},
        },
        "native_agent_profiles": {"antigravity":{"main_model_family":"carbon", "main_tier":"high",
                                                    "coding_agent_tier":"xhigh"}},
        "subscription_matrix": {"models":{
            "gpt-6.2-astra":{"agent":"codex"}, "gpt-6.2-sol":{"agent":"codex"},
            "gemini-4-carbon":{"agent":"agy"}, "gemini-4-neon":{"agent":"agy"},
            "k3.1-pro[1m]":{"agent":"claude"}, "deepseek-v4-pro":{"agent":"dsh"},
        }},
    }
    catalog_file.write_text(json.dumps(profile),encoding="utf-8")
    case.enterContext(patch_environ( {
        "CAE_FLEET_PROFILE":str(catalog_file), "CAE_FLEET_PROFILE_LOCAL":str(home/"no-local"),
        "CODEX_HOME":str(home/".codex"), "CLAUDE_CONFIG_DIR":str(home/".claude"),
        "DSH_HOME":str(home/".dsh"),
    }))


def _load_peer_agent_module(*, mock_binary=True):
    if not PEER_AGENT_PATH.is_file():
        raise FileNotFoundError(f"peer_agent.py 尚未在目标路径落地: {PEER_AGENT_PATH}")
    spec = importlib.util.spec_from_file_location('peer_agent', PEER_AGENT_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法为 {PEER_AGENT_PATH} 创建 module spec")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if mock_binary:
        mod.resolve_target_binary = lambda name: name
    return mod


class ModelCatalogContracts(unittest.TestCase):
    def setUp(self):
        self.mod = _load_peer_agent_module()
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch_environ({
            "UGUARD_PEER_DEPTH":"0", "CODEX_HOME":str(self.home/".codex"),
            "CLAUDE_CONFIG_DIR":str(self.home/".claude"), "DSH_HOME":str(self.home/".dsh"),
        }))
        self.profile = {
            "client_catalog_rules":{
                "agy":{"family_priority":["neon","carbon"], "code_families":["neon"],
                       "blocked_auto_tokens":["orchestrator"]},
                "codex":{"deep_tags":["astra"],"workhorse_families":["sol","astra"]},
                "claude":{"alias_map":{"kimi":"old-pro"}},
                "dsh":{"default_model":"new-flash","fast_model":"new-flash",
                       "alias_map":{"deepseek":"new-flash"},
                       "builtin_models":[{"slug":"new-flash","supported_efforts":["off","low","high","max"]}]},
            },
            "subscription_matrix":{"models":{
                "gpt-6.3-astra":{"agent":"codex"}, "gpt-6.2-sol":{"agent":"codex"},
                "gpt-7.1-astra":{"agent":"codex","enabled":False},
                "old-pro":{"agent":"claude"}, "gemini-4-neon":{"agent":"agy"},
            }},
        }
        self.enterContext(mock.patch.object(self.mod, "_load_merged_fleet_profile",return_value=self.profile))

    def cache(self, relative, doc):
        path = self.home/relative
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(doc if isinstance(doc,str) else json.dumps(doc),encoding="utf-8")

    def preview(self, model, effort="", target="codex", expected=0):
        with mock.patch("subprocess.Popen",side_effect=AssertionError("预演不应启动子进程")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status, result = self.mod.run_peer_agent(target, "offline", model=model, effort=effort,
                                                     cwd=str(self.home), dry_run=True)
        self.assertEqual(status,expected,result)
        return result

    def test_latest_and_visible_cache_efforts(self):
        self.cache(".codex/models_cache.json", {"models":[
            {"slug":"gpt-6.2-sol","supported_reasoning_levels":["high", "max"]},
            {"slug":"gpt-6.3-astra","supported_reasoning_levels":[{"effort":e} for e in ("max","ultra","persistent")]},
            {"slug":"gpt-7.1-astra","supported_reasoning_levels":["high"]},
            {"slug":"gpt-7.2-astra","visibility":"hide"},
        ]})
        self.cache(".codex/config.toml",'model="gpt-6.3-astra"\nmodel_reasoning_effort="persistent"\n')
        for query in ("最新","latest","最高","astra", "ASTRA6.3"):
            result=self.preview(query)
            self.assertEqual(result["actual_model"],"gpt-6.3-astra")
            self.assertEqual(result["model_source"],"catalog_cache")
            self.assertIn('model_reasoning_effort="max"',result["cmd"])
        self.assertEqual(self.preview("gpt-6.2-sol")["actual_model"],"gpt-6.2-sol")
        for effort in ("persistent","ultra"):
            self.assertIn(f'model_reasoning_effort="{effort}"', self.preview("astra",effort)["cmd"])
        self.preview("astra","medium",expected=2)
        self.preview("gpt-7.1-astra",expected=2)
        self.preview("gpt-7.2-astra",expected=2)
        self.assertEqual(self.preview("gpt-6.3-astra-future")["actual_model"],"gpt-6.3-astra-future")

    def test_stale_cache_rejects_unconfirmed_version(self):
        self.cache(".codex/models_cache.json",{"models":[
            {"slug":"gpt-6.2-astra","supported_reasoning_levels":["high","ultra"]}]})
        self.assertEqual(self.mod.resolve_fuzzy_model("codex","最高"),("gpt-6.2-astra","high"))
        for query in ("gpt-6.3-astra","astra6.3","最新"):
            result=self.preview(query,expected=2)
            self.assertIn("6.3",result["error"])
        self.assertIn('model_reasoning_effort="high"',self.preview("最高")["cmd"])
        self.cache(".codex/models_cache.json",{"models":[{"slug":"gpt-6.3-sol"}]})
        self.preview("latest",expected=2)

    def test_delegation_levels_are_explicit_only(self):
        delegated = {"effort":"max","description":"Automatic DELEGATION to subagents"}
        limited = [delegated, "ultra", "persistent"]
        self.cache(".codex/config.toml", 'model="gpt-6.3-astra"\n')
        for levels in (["high", *limited], limited):
            self.cache(".codex/models_cache.json", {"models":[{
                "slug":"gpt-6.3-astra", "supported_reasoning_levels":levels,
            }]})
            for query in ("", "latest", "gpt-6.3-astra"):
                with self.subTest(query=query, levels=levels):
                    if "high" in levels:
                        self.assertEqual(self.preview(query)["effort"], "high")
                    else:
                        self.preview(query, expected=2)
                    for explicit in ("max", "ultra", "persistent"):
                        self.assertEqual(self.preview(query, explicit)["effort"], explicit)

    def test_latest_with_new_generation_and_reserved_models(self):
        self.cache(".codex/models_cache.json",{"models":[
            {"slug":"gpt-6.3-astra"},{"slug":"gpt-6.4-sol"},
            {"slug":"gpt-7.0-reserve"},{"slug":"gpt-8.0-astra","deprecated":True}]})
        self.assertEqual(self.preview("latest")["actual_model"],"gpt-6.4-sol")
        self.assertEqual(self.preview("最高")["actual_model"],"gpt-6.3-astra")

    def test_confirmed_mismatch_preserves_process_exit(self):
        self.cache(".codex/models_cache.json",{"models":[{"slug":"gpt-6.3-astra"}]})
        proc = MockProcess([])
        proc.stdout = io.StringIO('{"type":"system","model":"gpt-6.2-sol"}\n' + '{"type":"progress"}\n'*80)
        with mock.patch("subprocess.Popen",return_value=proc), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code,receipt = self.mod.run_peer_agent("codex","check",model="gpt-6.3-astra",cwd=str(self.home))
        self.assertEqual(code,2)
        self.assertEqual(receipt["process_exit_code"],0)
        self.assertEqual(receipt["confirmed_model"],"gpt-6.2-sol")
        self.assertFalse(receipt["model_match"])

    def test_antigravity_grouped_efforts_and_dsh_policy(self):
        self.cache(".gemini/antigravity-cli/cache/cae_models_cache.json",{"models":[
            {"slug":"gemini-4-neon-medium"},{"slug":"gemini-4-neon-high"},
            {"slug":"gemini-4-neon-xhigh"},{"slug":"gemini-pro-orchestrator-neon"}]})
        rec=self.preview("最新",target="agy")
        self.assertEqual(rec["actual_model"],"gemini-4-neon")
        self.assertIn("xhigh",rec["cmd"])
        self.assertEqual(self.mod.resolve_fuzzy_model("agy","gemini-4-neon-medium"),("gemini-4-neon","medium"))
        self.preview("neon","max","agy",2)
        self.preview("deepseek","xhigh","dsh",2)
        rec=self.preview("deepseek","max","dsh")
        self.assertEqual(rec["actual_model"],"new-flash")
        self.assertEqual(rec["model_source"],"profile")
        self.assertEqual(self.preview("最新",target="dsh")["actual_model"],"new-flash")

    def test_claude_active_card_and_settings_override_profile(self):
        import sqlite3
        db=self.home/".cc-switch/cc-switch.db"
        db.parent.mkdir()
        with contextlib.closing(sqlite3.connect(db)) as con:
            con.execute("CREATE TABLE providers (app_type TEXT,name TEXT,settings_config TEXT,is_current INTEGER)")
            con.execute("INSERT INTO providers VALUES (?,?,?,?)",("claude","Kimi",json.dumps(
                {"env":{"ANTHROPIC_MODEL":"new-pro"}}),1))
            con.commit()
        self.assertEqual(self.preview("kimi",target="claude")["actual_model"],"new-pro")
        self.cache(".claude/settings.json",{"env":{"ANTHROPIC_MODEL":"card-choice",
                                                  "ANTHROPIC_DEFAULT_SONNET_MODEL":"custom-sonnet"}})
        result = self.preview("最高",target="claude")
        self.assertEqual(result["actual_model"],"card-choice")
        self.assertNotIn("--effort",result["cmd"])
        self.assertEqual(result["effort_source"],"client_default")
        self.assertIn("high",self.preview("最高","high","claude")["cmd"])
        self.assertEqual(self.preview("sonnet",target="claude")["actual_model"],"custom-sonnet")

    def test_prefer_latest_defaults_and_launcher_boundaries(self):
        for rules in self.profile["client_catalog_rules"].values():
            rules["prefer_latest"] = True
        implicit = self.preview("")
        self.assertEqual(implicit["actual_model"],"")
        self.assertEqual(implicit["model_source"],"client_default_unverified")
        self.assertEqual(implicit["effort"],"max")
        self.preview("gpt-6.3-astra",expected=2)
        self.cache(".codex/models_cache.json",{"models":[{"slug":"gpt-6.2-astra"}]})
        self.preview("",expected=2)
        self.cache(".codex/models_cache.json",{"models":[{"slug":"gpt-6.3-astra"}]})
        self.assertEqual(self.preview("")["actual_model"],"gpt-6.3-astra")
        self.cache(".claude/settings.json",{"env":{"ANTHROPIC_MODEL":"chosen-provider"}})
        self.assertEqual(self.preview("",target="claude")["actual_model"],"chosen-provider")
        for name,flag in (("claude","--desktop"),("dsh","web")):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                result, data = self.mod.run_peer_agent(
                    name,"",preset="interactive",dry_run=True,cwd=str(self.home))
                self.assertEqual(result,0,data)
                self.assertEqual(data["cmd"],[name,flag])
                self.assertEqual(data["actual_model"],"")
                result, data = self.mod.run_peer_agent(
                    name,"",model="latest",preset="interactive",dry_run=True,cwd=str(self.home))
                self.assertEqual(result,2,data)
                self.assertNotIn("cmd",data)

    def test_binary_choice_is_shared_and_never_invoked_during_preview(self):
        live = _load_peer_agent_module(mock_binary=False)
        with mock.patch.object(sys,"path",[str(SCRIPTS_DIR),*sys.path]):
            from _harness import client_binary
            with mock.patch.object(client_binary,"resolve_client_binary",
                                   return_value={"path":"candidate","status":"partial"}) as probe:
                warning = io.StringIO()
                with contextlib.redirect_stderr(warning):
                    self.assertEqual(live.resolve_target_binary("codex"),"candidate")
                self.assertNotIn("candidate",warning.getvalue())
                self.assertIn("已核实",warning.getvalue())
                probe.assert_called_once_with("codex")
                probe.reset_mock()
                with contextlib.redirect_stdout(io.StringIO()):
                    rc,_ = live.run_peer_agent("codex","preview",cwd=str(self.home),dry_run=True)
                self.assertEqual(rc,0)
                probe.assert_not_called()
            with mock.patch.object(client_binary,"resolve_client_binary",
                                   return_value={"path":None,"status":"unverified"}):
                with self.assertRaises(FileNotFoundError):
                    live.resolve_target_binary("codex")


class MockProcess:
    """可控的子进程模拟器，提供流式读取与 stdin 状态记录。"""

    def __init__(self, args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.pid = kwargs.get('pid', 43210)
        self.returncode = 0
        self.stdin = mock.MagicMock(spec=io.RawIOBase)
        self.stdin_written = []
        self.stdin_closed = False

        def _write(data):
            self.stdin_written.append(data)
            return len(data)

        def _close():
            self.stdin_closed = True

        self.stdin.write.side_effect = _write
        self.stdin.close.side_effect = _close

        # 默认模拟一行结构化输出
        self.stdout = io.StringIO('{"type": "message", "content": "Execution finished successfully."}\n')
        self.stderr = io.StringIO('')

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def communicate(self, input=None, timeout=None):
        if input is not None:
            self.stdin.write(input)
            self.stdin.close()
        out = self.stdout.read() if hasattr(self.stdout, 'read') else ''
        err = self.stderr.read() if hasattr(self.stderr, 'read') else ''
        return (out, err)


class TestV60PeerAgentCommandLineAssembly(unittest.TestCase):
    """测试四端目标命令行参数装配规范 (纯离线装配检查)。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def _execute_cli_with_mock_popen(self, argv, stdin_text=""):
        """调用 peer_agent 的 CLI main 入口并拦截 Popen 调用，返回 (cmd_args, kwargs, mock_proc)。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        buf_in = io.StringIO(stdin_text)
        buf_out = io.StringIO()
        buf_err = io.StringIO()

        with contextlib.ExitStack() as stack:
            run_argv = list(argv)
            if '--cwd' not in run_argv:
                tmp_cwd = stack.enter_context(tempfile.TemporaryDirectory())
                run_argv.extend(['--cwd', tmp_cwd])
            stack.enter_context(mock.patch('subprocess.Popen', side_effect=_fake_popen))
            stack.enter_context(mock.patch('sys.stdin', buf_in))
            stack.enter_context(mock.patch('sys.stdout', buf_out))
            stack.enter_context(mock.patch('sys.stderr', buf_err))
            try:
                ret = self.mod.main(run_argv)
            except SystemExit as exc:
                ret = exc.code

        self.assertTrue(len(captured_popen) > 0, f"未触发 subprocess.Popen，输出: {buf_out.getvalue()}\n错误: {buf_err.getvalue()}")
        cmd_args, kwargs, proc = captured_popen[0]
        return cmd_args, kwargs, proc, ret

    def test_antigravity_default_headless_command(self):
        """核验 agy 默认无头参数契约：-p --input-format stream-json --output-format stream-json --print-timeout 0s。"""
        argv = ['--target', 'agy', '--prompt', 'Review the solver stability.']
        cmd, kwargs, proc, ret = self._execute_cli_with_mock_popen(argv)

        cmd_str = ' '.join(cmd) if isinstance(cmd, list) else str(cmd)
        self.assertIn('-p', cmd)
        self.assertIn('--input-format', cmd)
        self.assertIn('stream-json', cmd)
        self.assertIn('--output-format', cmd)
        self.assertIn('--print-timeout', cmd)
        self.assertIn('0s', cmd, "默认 timeout 应为 0s 无死超时")
        # 默认只读模式
        self.assertTrue('--mode plan --sandbox' in cmd_str or ('--mode' in cmd and 'plan' in cmd and '--sandbox' in cmd))

    def test_antigravity_timeout_override(self):
        """核验 agy 显式 --timeout > 0 时传入指定秒数 (例如 --timeout 45 -> 45s)。"""
        argv = ['--target', 'agy', '--prompt', 'Calculate eigenvalues', '--timeout', '45']
        cmd, kwargs, proc, ret = self._execute_cli_with_mock_popen(argv)
        cmd_str = ' '.join(cmd) if isinstance(cmd, list) else str(cmd)
        self.assertIn('45s', cmd_str)

    def test_antigravity_skills_and_writable_flags(self):
        """核验 agy --no-skills 传 --disable-slash-commands，--writable 传 --mode accept-edits。"""
        argv = [
            '--target', 'agy',
            '--prompt', 'Fix bug in turbulence model',
            '--no-skills',
            '--writable',
            '--resume', 'session-agy-001',
        ]
        cmd, kwargs, proc, ret = self._execute_cli_with_mock_popen(argv)
        cmd_str = ' '.join(cmd) if isinstance(cmd, list) else str(cmd)
        self.assertIn('--disable-slash-commands', cmd)
        self.assertTrue('--mode accept-edits' in cmd_str or ('--mode' in cmd and 'accept-edits' in cmd))
        self.assertIn('--resume', cmd)
        self.assertIn('session-agy-001', cmd)

    def test_codex_headless_command_and_effort(self):
        """核验 codex 无头参数：codex exec --json -s <read-only|workspace-write> -c approval_policy="never" --skip-git-repo-check -C <cwd>。"""
        with tempfile.TemporaryDirectory() as tmp_cwd:
            argv = [
                '--target', 'codex',
                '--prompt', 'Refactor boundary conditions',
                '--readonly',
                '--effort', 'high',
                '--cwd', tmp_cwd,
            ]
            cmd, kwargs, proc, ret = self._execute_cli_with_mock_popen(argv)
            cmd_str = ' '.join(cmd) if isinstance(cmd, list) else str(cmd)

            self.assertIn('exec', cmd)
            self.assertIn('--json', cmd)
            self.assertIn('-s', cmd)
            self.assertIn('read-only', cmd)
            self.assertTrue('approval_policy="never"' in cmd_str or 'approval_policy=never' in cmd_str)
            self.assertIn('--skip-git-repo-check', cmd)
            self.assertIn('-C', cmd)
            self.assertIn(str(tmp_cwd), cmd_str)
            # 校验指定 --effort high 避免 ultra 无限派生
            self.assertTrue('--effort' in cmd or 'model_reasoning_effort="high"' in cmd_str or 'high' in cmd_str)

    def test_codex_writable_and_no_skills_memory_override(self):
        """核验 codex --writable 传 -s workspace-write，--no-skills 采用 -c 内存覆盖而非创建伪造 CODEX_HOME。"""
        argv = [
            '--target', 'codex',
            '--prompt', 'Apply diff to mesh generator',
            '--writable',
            '--no-skills',
        ]
        cmd, kwargs, proc, ret = self._execute_cli_with_mock_popen(argv)
        cmd_str = ' '.join(cmd) if isinstance(cmd, list) else str(cmd)

        self.assertIn('-s', cmd)
        self.assertIn('workspace-write', cmd)
        # --no-skills 兼容 Codex 0.175.0+ (--enable skip_host_skill_discovery)，禁用已移除的 -c features.skills=false
        self.assertIn('-c', cmd)
        self.assertIn('--enable', cmd)
        self.assertIn('skip_host_skill_discovery', cmd)
        self.assertNotIn('features.skills=false', cmd)

    def test_claude_headless_command_and_strict_no_bare(self):
        """核验 claude 无头参数：claude -p --output-format stream-json --verbose，严禁附加 --bare。"""
        argv = [
            '--target', 'claude',
            '--prompt', 'Analyze conservation law proof',
            '--readonly',
            '--model', 'claude-3-5-sonnet',
            '--effort', 'medium',
        ]
        cmd, kwargs, proc, ret = self._execute_cli_with_mock_popen(argv)
        cmd_str = ' '.join(cmd) if isinstance(cmd, list) else str(cmd)

        self.assertIn('-p', cmd)
        self.assertIn('--output-format', cmd)
        self.assertIn('stream-json', cmd)
        self.assertIn('--verbose', cmd)
        # 铁律：严禁 --bare
        self.assertNotIn('--bare', cmd, "Claude CLI 绝对禁止携带 --bare 参数，以保留 OAuth/Keychain 登录态！")
        # 只读权限模式
        self.assertIn('--permission-mode', cmd)
        self.assertIn('dontAsk', cmd)
        self.assertIn('--tools', cmd)
        self.assertTrue('Read,Grep,Glob' in cmd_str or 'Read' in cmd_str)
        # 模型与 effort 映射
        self.assertIn('--model', cmd)
        self.assertIn('claude-3-5-sonnet', cmd)
        self.assertTrue('--effort' in cmd or 'medium' in cmd)

    def test_claude_writable_and_no_skills(self):
        """核验 claude --writable 传 --permission-mode acceptEdits，--no-skills 传 --disable-slash-commands。"""
        argv = [
            '--target', 'claude',
            '--prompt', 'Update test suite assertions',
            '--writable',
            '--no-skills',
        ]
        cmd, kwargs, proc, ret = self._execute_cli_with_mock_popen(argv)

        self.assertNotIn('--bare', cmd)
        self.assertIn('--permission-mode', cmd)
        self.assertIn('acceptEdits', cmd)
        self.assertIn('--disable-slash-commands', cmd)

    def test_dsh_headless_command_and_modes(self):
        """核验 dsh 无头参数：dsh --profile headless --json --permission-mode <read-only|workspace-write> --approval-policy never。"""
        argv_ro = [
            '--target', 'dsh',
            '--prompt', 'Derive Navier-Stokes entropy condition',
            '--readonly',
        ]
        cmd_ro, _, _, _ = self._execute_cli_with_mock_popen(argv_ro)
        self.assertIn('--profile', cmd_ro)
        self.assertIn('headless', cmd_ro)
        self.assertIn('--json', cmd_ro)
        self.assertIn('--permission-mode', cmd_ro)
        self.assertIn('read-only', cmd_ro)
        self.assertIn('--approval-policy', cmd_ro)
        self.assertIn('never', cmd_ro)

        argv_wr = [
            '--target', 'dsh',
            '--prompt', 'Write discretization module',
            '--writable',
        ]
        cmd_wr, _, _, _ = self._execute_cli_with_mock_popen(argv_wr)
        self.assertIn('--permission-mode', cmd_wr)
        self.assertIn('workspace-write', cmd_wr)


class TestV60PeerAgentLoginPreservation(unittest.TestCase):
    """测试真实账号登录态保护 (Zero-Fake-Home / No-Bare 规则)。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def test_no_fake_home_directories_injected(self):
        """验证执行时不向子进程环境注入伪造的临时 CODEX_HOME、CLAUDE_CONFIG_DIR 或 DSH_HOME 目录。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        with tempfile.TemporaryDirectory() as tmp_cwd, mock.patch('subprocess.Popen', side_effect=_fake_popen):
            for target in ['agy', 'codex', 'claude', 'dsh']:
                captured_popen.clear()
                argv = ['--target', target, '--prompt', 'Health check probe', '--cwd', tmp_cwd]
                try:
                    self.mod.main(argv)
                except SystemExit:
                    pass

                self.assertTrue(len(captured_popen) > 0)
                _, kwargs, _ = captured_popen[0]
                env = kwargs.get('env')

                # 若传入了自定义 env 字典，检查其中是否包含临时目录伪造
                if env is not None:
                    for var_name in ['CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'DSH_HOME']:
                        if var_name in env:
                            val = str(env[var_name])
                            self.assertFalse(
                                'tmp' in val.lower() or 'temp' in val.lower() or 'fake' in val.lower(),
                                f"目标 {target} 的环境变量 {var_name}={val} 包含临时伪造路径！"
                            )


class TestV60PeerAgentStdinEofBehavior(unittest.TestCase):
    """测试标准输入提示词写入及即时发送 EOF (stdin.close) 机制。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def test_stdin_write_and_immediate_eof_closure_via_prompt_flag(self):
        """测试通过 --prompt 传入提示词时，能够准确写入 child.stdin 并立即执行 close()。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        prompt_content = "Verify divergence-free condition: div(u) = 0."
        with tempfile.TemporaryDirectory() as tmp_cwd:
            argv = ['--target', 'agy', '--prompt', prompt_content, '--cwd', tmp_cwd]
            with mock.patch('subprocess.Popen', side_effect=_fake_popen):
                try:
                    self.mod.main(argv)
                except SystemExit:
                    pass

        self.assertTrue(len(captured_popen) > 0)
        _, kwargs, proc = captured_popen[0]

        # 验证 stdin 为 PIPE 模式
        self.assertEqual(kwargs.get('stdin'), subprocess.PIPE)
        # 验证提示词已被写入
        written_bytes_or_str = b"".join([x if isinstance(x, bytes) else x.encode('utf-8') for x in proc.stdin_written])
        self.assertIn("Verify divergence-free condition".encode('utf-8'), written_bytes_or_str)
        # 验证立即发送 EOF
        self.assertTrue(proc.stdin_closed, "子进程 stdin 未被关闭！必须调用 child.stdin.close() 发送 EOF。")

    def test_stdin_read_when_no_prompt_flag(self):
        """测试未提供 --prompt 参数时，自动从宿主 sys.stdin 读取完整提示词并正确传给子进程。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        stdin_stream_content = "Pipeline prompt from standard input stream."
        with tempfile.TemporaryDirectory() as tmp_cwd:
            argv = ['--target', 'codex', '--cwd', tmp_cwd]
            with mock.patch('subprocess.Popen', side_effect=_fake_popen), \
                 mock.patch('sys.stdin', io.StringIO(stdin_stream_content)):
                try:
                    self.mod.main(argv)
                except SystemExit:
                    pass

        self.assertTrue(len(captured_popen) > 0)
        _, kwargs, proc = captured_popen[0]

        written_bytes_or_str = b"".join([x if isinstance(x, bytes) else x.encode('utf-8') for x in proc.stdin_written])
        self.assertIn("Pipeline prompt from standard input stream".encode('utf-8'), written_bytes_or_str)
        self.assertTrue(proc.stdin_closed, "通过管道传入提示词后，必须立即关闭子进程 stdin。")


class TestV60PeerAgentAtomicReceiptGeneration(unittest.TestCase):
    """测试工兵子代理原子完工回执 (subagent_receipts/*.json) 写入。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def test_atomic_receipt_schema_and_size_budget(self):
        """核验完工回执 Schema 必需键、文件体积预算 (<= 2048 字节) 及原子落盘。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            work_dir = Path(tmp_dir)

            captured_popen = []

            def _fake_popen(cmd, *args, **kwargs):
                proc = MockProcess(cmd, **kwargs)
                captured_popen.append((cmd, kwargs, proc))
                return proc

            argv = [
                '--target', 'claude',
                '--prompt', 'Run acceptance audit on test coverage',
                '--cwd', str(work_dir),
                '--readonly',
            ]

            with mock.patch('subprocess.Popen', side_effect=_fake_popen):
                try:
                    self.mod.main(argv)
                except SystemExit:
                    pass

            receipt_dir = work_dir / '.agents' / 'subagent_receipts'
            self.assertTrue(receipt_dir.is_dir(), f"回执目录未生成: {receipt_dir}")

            receipt_files = list(receipt_dir.glob('*.json'))
            self.assertTrue(len(receipt_files) >= 1, f"未找到生成的回执 json: {receipt_files}")

            receipt_file = receipt_files[0]
            file_size = receipt_file.stat().st_size
            self.assertLessEqual(file_size, 2048, f"回执文件体积超过 2 KB 刚性预算: {file_size} bytes")

            # 校验 Schema 字段
            with open(receipt_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            required_keys = ['schema_version', 'receipt_id', 'timestamp', 'target', 'actual_model', 'exit_code', 'summary']
            for k in required_keys:
                self.assertIn(k, data, f"回执缺少必需字段: {k}")

            self.assertEqual(data['schema_version'], 1)
            self.assertIn('claude', data['target'].lower())
            self.assertIsInstance(data['exit_code'], int)
            self.assertIsInstance(data['summary'], str)
            self.assertTrue(len(data['summary']) > 0)


class TestV60PeerAgentProcessTreeTermination(unittest.TestCase):
    """测试父会话中断时的跨平台级联终止行为 (Windows taskkill / POSIX killpg)。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def test_cascade_termination_on_windows(self):
        """在 Windows 平台上应调用 taskkill /F /T /PID <pid>。"""
        captured_commands = []

        def _fake_run(cmd, *args, **kwargs):
            captured_commands.append(cmd)
            return mock.MagicMock(returncode=0)

        # 若模块提供了 terminate_process_tree 或等效终止函数
        terminate_fn = getattr(self.mod, 'terminate_process_tree', None) or \
                       getattr(self.mod, 'kill_process_tree', None)

        test_pid = 88888
        if terminate_fn is not None:
            with mock.patch('sys.platform', 'win32'), \
                 mock.patch('subprocess.run', side_effect=_fake_run):
                terminate_fn(test_pid)

            self.assertTrue(len(captured_commands) > 0, "未执行系统终止命令")
            cmd = captured_commands[0]
            cmd_str = ' '.join(cmd) if isinstance(cmd, list) else str(cmd)
            self.assertIn('taskkill', cmd_str.lower())
            self.assertIn('/F', cmd_str)
            self.assertIn('/T', cmd_str)
            self.assertIn('88888', cmd_str)
        else:
            # 若未暴露独立函数，模拟中断信号触发 main 的终止清理
            def _fake_popen(cmd, *args, **kwargs):
                proc = MockProcess(cmd, **kwargs)
                proc.pid = test_pid
                # 模拟阻塞直到被中断
                proc.wait = mock.MagicMock(side_effect=KeyboardInterrupt)
                return proc

            with tempfile.TemporaryDirectory() as tmp_cwd, \
                 mock.patch('sys.platform', 'win32'), \
                 mock.patch('subprocess.Popen', side_effect=_fake_popen), \
                 mock.patch('subprocess.run', side_effect=_fake_run):
                try:
                    self.mod.main(['--target', 'agy', '--prompt', 'Interrupt test', '--cwd', tmp_cwd])
                except (KeyboardInterrupt, SystemExit):
                    pass

            taskkill_found = any('taskkill' in (' '.join(c) if isinstance(c, list) else str(c)).lower() for c in captured_commands)
            self.assertTrue(taskkill_found, f"未触发 Windows taskkill 级联终止命令: {captured_commands}")

    def test_cascade_termination_on_posix(self):
        """在 POSIX 平台上应调用 os.killpg 发送信号。"""
        terminate_fn = getattr(self.mod, 'terminate_process_tree', None) or \
                       getattr(self.mod, 'kill_process_tree', None)

        test_pid = 77777
        if terminate_fn is not None:
            with mock.patch('sys.platform', 'linux'), \
                 mock.patch('os.getpgid', return_value=77777, create=True), \
                 mock.patch('os.killpg', create=True) as mock_killpg:
                terminate_fn(test_pid)

            mock_killpg.assert_called()
            args, _ = mock_killpg.call_args
            self.assertEqual(args[0], 77777)
            self.assertIn(args[1], (signal.SIGTERM, getattr(signal, 'SIGKILL', 9)))


class TestV60PeerAgentRealMachineProtocolHardening(unittest.TestCase):
    """测试主会话 R6 复核补齐的实机 CLI 协议细节（agy NDJSON + effort、dsh 临时补丁文件、有头模式不关 stdin）。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def test_agy_ndjson_stdin_and_effort_flag(self):
        """核验 agy 无头模式传入 --effort，且向 stream-json stdin 发送合法单行 NDJSON 事件。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        with tempfile.TemporaryDirectory() as tmp_cwd, mock.patch('subprocess.Popen', side_effect=_fake_popen):
            self.mod.main(['--target', 'agy', '--effort', 'xhigh', '--prompt', 'Line 1\nLine 2', '--cwd', tmp_cwd])

        cmd, _, proc = captured_popen[0]
        self.assertIn('--effort', cmd)
        self.assertIn('xhigh', cmd)
        written = ''.join(x.decode('utf-8') if isinstance(x, bytes) else x for x in proc.stdin_written)
        parsed = json.loads(written.strip())
        self.assertEqual(parsed.get('event'), 'user')
        self.assertEqual(parsed.get('message', {}).get('content'), 'Line 1\nLine 2')

    def test_dsh_patch_writes_temp_file_and_appends_stdin_dash(self):
        """核验 dsh 传入 --model/--effort 时生成真实临时补丁文件路径（而非裸 JSON 串）并追加 '-' 且退出后清理。"""
        captured_patch_paths = []
        patch_existed_during_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            if '--patch' in cmd:
                idx = cmd.index('--patch')
                p_val = cmd[idx + 1]
                captured_patch_paths.append(p_val)
                patch_existed_during_popen.append(os.path.isfile(p_val))
            self.assertEqual(cmd[-1], '-', "dsh 无头模式末尾应附加 '-' 以从 stdin 读取任务")
            return MockProcess(cmd, **kwargs)

        with tempfile.TemporaryDirectory() as tmp_cwd, mock.patch('subprocess.Popen', side_effect=_fake_popen):
            self.mod.main(['--target', 'dsh', '--model', 'deepseek-v4', '--effort', 'high', '--prompt', 'Check CFL', '--cwd', tmp_cwd])

        self.assertEqual(patch_existed_during_popen, [True], "Popen 启动时临时 --patch 文件必须真实存在")
        self.assertFalse(os.path.exists(captured_patch_paths[0]), "执行结束后临时 --patch 文件必须清理干净")

    def test_headed_mode_does_not_pipe_or_close_stdin(self):
        """核验 --headed 有头交互模式不将 stdin 设为 PIPE 立即发 EOF 关死。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        with tempfile.TemporaryDirectory() as tmp_cwd, mock.patch('subprocess.Popen', side_effect=_fake_popen):
            self.mod.main(['--target', 'agy', '--headed', '--prompt', 'Interactive check', '--cwd', tmp_cwd])

        cmd, kwargs, proc = captured_popen[0]
        self.assertIn('-i', cmd)
        self.assertIsNone(kwargs.get('stdin'), "有头交互模式不应强制挂载 stdin=PIPE 并关闭")
        self.assertFalse(proc.stdin_closed)


class TestV60PeerAgentFuzzyModelResolution(unittest.TestCase):
    """测试纯动态四端真实模型表与 fleet_profile(.local).json 模糊匹配器（零硬编码时期模型名）。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def test_zero_hardcoded_seasonal_model_slugs_in_peer_agent_source(self):
        """核验 peer_agent.py 源码 100% 不含硬编码时期模型名，完全由配置与四端本地缓存驱动。"""
        src = PEER_AGENT_PATH.read_text(encoding="utf-8")
        # 剥离顶部模块与函数 docstring 后扫描可执行源码行
        import ast
        tree = ast.parse(src)
        string_constants = [
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 64
        ]
        forbidden_literals = {
            "gpt-6.2-astra",
            "gpt-6.2-sol",
            "claude-3-7-sonnet",
            "gemini-4-carbon",
            "gemini-4-neon",
            "deepseek-v4-pro",
            "k3.1-pro[1m]",
        }
        leaked = forbidden_literals.intersection(string_constants)
        self.assertEqual(leaked, set(), f"peer_agent.py 残留硬编码时期模型字符串: {leaked}")

    def test_colloquial_alias_mappings_from_profile_and_local_caches(self):
        """核验基于 fleet_profile 与本机四端隔离缓存的口语简写解析（支持 CC Switch / settings.json 无缝切卡）。"""
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            use_legacy_catalog(self, fake_home)
            # 1. Codex models_cache.json
            cx_dir = fake_home / ".codex"
            cx_dir.mkdir(parents=True)
            (cx_dir / "models_cache.json").write_text(json.dumps({
                "models": [
                    {"slug": "gpt-6.2-sol", "supported_reasoning_levels": ["low", "high", "max", "ultra"]},
                    {"slug": "gpt-6.2-astra", "supported_reasoning_levels": ["medium", "high", "max", "ultra"]},
                    {"slug": "gpt-6.2-ultra", "supported_reasoning_levels": ["ultra"]},
                ]
            }), encoding="utf-8")

            # 2. Claude CC Switch SQLite (包含 Kimi 卡片与恢复订阅后的官方 Sonnet 卡片)
            cc_dir = fake_home / ".cc-switch"
            cc_dir.mkdir(parents=True)
            import sqlite3
            con = sqlite3.connect(str(cc_dir / "cc-switch.db"))
            con.execute("CREATE TABLE providers (name TEXT, app_type TEXT, settings_config TEXT, is_current INTEGER)")
            con.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?)",
                ("Kimi", "claude", json.dumps({"env": {"ANTHROPIC_MODEL": "k3.1-pro[1m]"}}), 1),
            )
            con.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?)",
                ("OfficialClaude", "claude", json.dumps({"env": {"ANTHROPIC_MODEL": "claude-4-sonnet"}}), 0),
            )
            con.commit()
            con.close()

            with mock.patch.object(Path, "home", return_value=fake_home), \
                 patch_environ( {
                     "CODEX_HOME": str(cx_dir),
                     "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                     "DSH_HOME": str(fake_home / ".dsh"),
                 }, clear=False):
                # astra / astra6.2 / sol -> 动态命中 codex 缓存
                self.assertEqual(self.mod.resolve_fuzzy_model("codex", "astra"), ("gpt-6.2-astra", "max"))
                self.assertEqual(self.mod.resolve_fuzzy_model("codex", "astra6.2"), ("gpt-6.2-astra", "max"))
                self.assertEqual(self.mod.resolve_fuzzy_model("codex", "sol"), ("gpt-6.2-sol", "max"))

                # Claude: k3 / kimi 命中当前 Kimi 卡，sonnet 命中 CC Switch 中的官方卡，最高命中 is_current 主力卡
                self.assertEqual(self.mod.resolve_fuzzy_model("claude", "k3")[0], "k3.1-pro[1m]")
                self.assertEqual(self.mod.resolve_fuzzy_model("claude", "sonnet")[0], "claude-4-sonnet")
                self.assertEqual(self.mod.resolve_fuzzy_model("claude", "最高")[0], "k3.1-pro[1m]")

                # 当用户切回官方 Claude 订阅（settings.json 变为 claude-4-sonnet）时，零改代码自动切换“最高”结果
                cl_dir = fake_home / ".claude"
                cl_dir.mkdir(parents=True)
                (cl_dir / "settings.json").write_text(
                    json.dumps({"env": {"ANTHROPIC_MODEL": "claude-4-sonnet"}}), encoding="utf-8"
                )
                self.assertEqual(self.mod.resolve_fuzzy_model("claude", "claude最高")[0], "claude-4-sonnet")

                # Antigravity & DSH 动态解析
                self.assertEqual(self.mod.resolve_fuzzy_model("agy", "carbon"), ("gemini-4-carbon", "high"))
                self.assertEqual(self.mod.resolve_fuzzy_model("agy", "gemini-carbon"), ("gemini-4-carbon", "high"))
                self.assertEqual(self.mod.resolve_fuzzy_model("dsh", "deepseek"), ("deepseek-v4-pro", "max"))
                self.assertEqual(self.mod.resolve_fuzzy_model("dsh", "v4"), ("deepseek-v4-pro", "max"))

    def test_highest_tier_resolution_excludes_codex_ultra_and_honors_local_override(self):
        """测试 '最高', 'best', 'max' 解析各端最高非 ultra 挡位，且支持 fleet_profile.local.json 覆盖未来新模型。"""
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            use_legacy_catalog(self, fake_home)
            local_override = fake_home / "fleet_profile.local.json"
            local_override.write_text(json.dumps({
                "subscription_matrix": {
                    "models": {
                        "gpt-7.0-astra": {"agent": "codex", "enabled": True, "context_window": 1000000},
                        "gpt-7.0-ultra": {"agent": "codex", "enabled": True, "context_window": 1000000},
                    }
                }
            }), encoding="utf-8")
            with mock.patch.object(Path, "home", return_value=fake_home), \
                 patch_environ( {
                     "CODEX_HOME": str(fake_home / ".codex"),
                     "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                     "DSH_HOME": str(fake_home / ".dsh"),
                     "CAE_FLEET_PROFILE_LOCAL": str(local_override),
                 }, clear=False):
                for query in ["最高", "best", "max", "codex最高"]:
                    slug, effort = self.mod.resolve_fuzzy_model("codex", query)
                    self.assertNotIn("ultra", slug.lower(), f"Codex 解析 '{query}' 时绝不能返回包含 ultra 的模型")
                    self.assertEqual(slug, "gpt-7.0-astra")
                    self.assertEqual(effort, "max")

                self.assertEqual(self.mod.resolve_fuzzy_model("agy", "最高"), ("gemini-4-carbon", "high"))
                self.assertEqual(self.mod.resolve_fuzzy_model("claude", "最高")[0], "k3.1-pro[1m]")
                self.assertEqual(self.mod.resolve_fuzzy_model("dsh", "最高"), ("deepseek-v4-pro", "max"))

    def test_explicit_ultra_preserved(self):
        """仅当显式指定包含 ultra 时才允许保留 ultra。"""
        slug, _ = self.mod.resolve_fuzzy_model("codex", "codex-ultra")
        self.assertIn("ultra", slug)

        slug, _ = self.mod.resolve_fuzzy_model("codex", "gpt-5-ultra")
        self.assertIn("ultra", slug)

    def test_unknown_model_safe_passthrough(self):
        """未收录在别名表或本地缓存的模型安全透传，绝不抛出异常。"""
        unknown_query = "claude-3-8-opus"
        slug, effort = self.mod.resolve_fuzzy_model("claude", unknown_query)
        self.assertEqual(slug, unknown_query)
        self.assertEqual(effort, "")

    def test_empty_query_passthrough(self):
        """空输入返回 ('', '')。"""
        self.assertEqual(self.mod.resolve_fuzzy_model("codex", ""), ("", ""))
        self.assertEqual(self.mod.resolve_fuzzy_model("agy", "   "), ("", ""))


class TestV60PeerAgentPresetHandling(unittest.TestCase):
    """测试四档明确唤起模式 (--preset <review|clean|work|interactive>)。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def test_apply_invocation_preset_defaults(self):
        """验证四档预设的基础行为默认值。"""
        # review: headless=True, readonly=True, skills=True
        self.assertEqual(self.mod.apply_invocation_preset("review"), (True, True, True))
        # clean: headless=True, readonly=True, skills=False
        self.assertEqual(self.mod.apply_invocation_preset("clean"), (True, True, False))
        # work: headless=True, readonly=False, skills=True
        self.assertEqual(self.mod.apply_invocation_preset("work"), (True, False, True))
        # interactive: headless=False, readonly=False, skills=True
        self.assertEqual(self.mod.apply_invocation_preset("interactive"), (False, False, True))

    def test_preset_explicit_switch_overrides(self):
        """验证当传入非 None 显式开关时能够正确覆盖预设默认值。"""
        # clean 模式下显式覆盖 writable (readonly=False)
        self.assertEqual(
            self.mod.apply_invocation_preset("clean", readonly=False),
            (True, False, False),
        )
        # review 模式下显式覆盖 headed (headless=False)
        self.assertEqual(
            self.mod.apply_invocation_preset("review", headless=False),
            (False, True, True),
        )
        # work 模式下显式覆盖 no-skills (skills=False)
        self.assertEqual(
            self.mod.apply_invocation_preset("work", skills=False),
            (True, False, False),
        )

    def test_cli_preset_clean_disables_skills(self):
        """CLI 传 --preset clean 时应关闭技能注入。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        with tempfile.TemporaryDirectory() as tmp_cwd, mock.patch('subprocess.Popen', side_effect=_fake_popen):
            self.mod.main(['--target', 'agy', '--preset', 'clean', '--prompt', 'Pure review', '--cwd', tmp_cwd])

        cmd, _, _ = captured_popen[0]
        self.assertIn('--disable-slash-commands', cmd)
        self.assertIn('--sandbox', cmd)

    def test_cli_preset_work_enables_writable(self):
        """CLI 传 --preset work 时应启用写权限。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        with tempfile.TemporaryDirectory() as tmp_cwd, mock.patch('subprocess.Popen', side_effect=_fake_popen):
            self.mod.main(['--target', 'codex', '--preset', 'work', '--prompt', 'Write implementation', '--cwd', tmp_cwd])

        cmd, _, _ = captured_popen[0]
        self.assertIn('-s', cmd)
        self.assertIn('workspace-write', cmd)


class TestV60PeerAgentRecursionDepthBlocking(unittest.TestCase):
    """测试单层防套娃隔离 (UGUARD_PEER_DEPTH)。"""

    def setUp(self):
        self.mod = _load_peer_agent_module()

    def test_env_injection_depth_1(self):
        """核验启动子进程时在环境中注入 UGUARD_PEER_DEPTH=1。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        with tempfile.TemporaryDirectory() as tmp_cwd, \
             mock.patch('subprocess.Popen', side_effect=_fake_popen), \
             patch_environ( {}, clear=False):
            os.environ.pop("UGUARD_PEER_DEPTH", None)
            self.mod.main(['--target', 'agy', '--prompt', 'Test depth injection', '--cwd', tmp_cwd])

        _, kwargs, _ = captured_popen[0]
        env = kwargs.get('env', {})
        self.assertEqual(env.get('UGUARD_PEER_DEPTH'), '1')

    def test_depth_blocking_when_already_nested(self):
        """若父进程环境变量中已存在 UGUARD_PEER_DEPTH >= 1，立即阻断并退出返回码 2。"""
        with tempfile.TemporaryDirectory() as tmp_cwd, patch_environ( {"UGUARD_PEER_DEPTH": "1"}):
            ret, receipt = self.mod.run_peer_agent(
                target="agy",
                prompt="Nested invocation attempt",
                cwd=tmp_cwd,
            )
            self.assertEqual(ret, 2, "二次嵌套调用必须返回退出码 2")
            self.assertEqual(receipt.get("exit_code"), 2)
            self.assertIn("阻断跨端嵌套调用", receipt.get("summary", ""))

    def test_zero_receipt_leak_to_repo_root(self):
        """核验离线单测套件全程使用隔离临时目录，不向仓库根目录污染 subagent_receipts。"""
        repo_root = Path(__file__).resolve().parent.parent
        for rel in ("subagent_receipts", ".agents/subagent_receipts"):
            leaked = repo_root / rel
            self.assertFalse(leaked.exists(), f"仓库根目录不应存在单测泄漏的回执目录: {leaked}")


if __name__ == '__main__':
    unittest.main()

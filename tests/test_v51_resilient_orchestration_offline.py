# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""V5.1.0 弹性多代理编排离线回归：两维执行开关、防伪净室矩阵、同端无头拦截、子模块与冒烟预检、容错工作流及批次断点补跑。"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'template' / 'user-guard' / 'skills' / 'cae-harness' / 'scripts'


def _load_script_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


CAE_HARNESS = _load_script_module('cae_harness_v51_test', SCRIPTS_DIR / 'cae_harness.py')
try:
    from _harness import config as CONFIG  # noqa: E402
    from _harness import dispatch as DISPATCH  # noqa: E402
    from _harness import drivers as DRIVERS  # noqa: E402
    from _harness import engines as ENGINES  # noqa: E402
    from _harness import grounding as GROUNDING  # noqa: E402
    from _harness import observability as OBSERVABILITY  # noqa: E402
    from _harness import read_plan as READ_PLAN  # noqa: E402
    from _harness import worktree as WORKTREE  # noqa: E402
except ImportError:
    CONFIG = DISPATCH = DRIVERS = ENGINES = GROUNDING = OBSERVABILITY = READ_PLAN = WORKTREE = None

HOOKS_DIR = (ROOT / 'template' / 'user-guard' / 'hooks').resolve()
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))
import handoff_gate as HANDOFF_GATE  # noqa: E402
import session_context_loader as SESSION_CONTEXT_LOADER  # noqa: E402
import status_guard as STATUS_GUARD  # noqa: E402
import uguard_hook as UGUARD_HOOK  # noqa: E402
import user_words as USER_WORDS  # noqa: E402

FLEET_STATE = _load_script_module(
    'fleet_state_v51_test',
    ROOT / 'template' / 'user-guard' / 'skills' / 'fleet-evolve' / 'scripts' / 'fleet_state.py',
)

TASK_OK = {
    'summary': '核查通过',
    'content': '未发现违例',
    'evidence': ['solver.py:1'],
    'unverified': [],
}
AUDIT_OK = {
    'summary': '只读审计完成',
    'findings': [],
    'read_files': ['solver.py'],
    'unread_files': [],
}

_STRIP_PREFIXES = ('ANTIGRAVITY_', 'AGY_', 'CODEX_', 'CLAUDE_', 'DSH_', 'GEMINI_', 'CAE_')
_STRIP_EXACT = frozenset({
    'CLAUDECODE', 'PLUGIN_DATA',
    'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
    'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_COMMON_DIR', 'GIT_CEILING_DIRECTORIES', 'GIT_PREFIX',
})


def _clean_test_env(base_root: Path) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items()
        if k not in _STRIP_EXACT and not k.startswith(_STRIP_PREFIXES)
    }
    env['USER_GUARD_STATE_DIR'] = str(base_root / 'state')
    env['LOCALAPPDATA'] = str(base_root / 'localappdata')
    env['CAE_DISABLE_HEAVY_COMPLETIONS'] = '1'
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['GIT_ALLOW_PROTOCOL'] = 'file'
    return subprocess.run(
        ['git', *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
        encoding='utf-8',
        timeout=20,
    )


def _init_git_repo(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, 'init')
    _git(repo, 'config', 'user.email', 'v51@example.com')
    _git(repo, 'config', 'user.name', 'V51 Tester')
    if not any(p.name != '.git' for p in repo.iterdir()):
        (repo / 'README.md').write_text('# test\n', encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-m', 'init')
    return _git(repo, 'rev-parse', 'HEAD').stdout.strip()


class _V51BaseTestCase(unittest.TestCase):
    def setUp(self):
        if DISPATCH is None:
            self.skipTest("_harness modules retired in V6.0.0")
        ENGINES._CANCELLED.clear()
        CONFIG._SESSION_QUOTA_BLOCKED.clear()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='v51-test-'))).resolve()
        self.plan_dir = self.root / 'state' / 'dispatch_plans'
        self.enterContext(patch_environ(_clean_test_env(self.root), clear=True))
        self.enterContext(mock.patch.object(CONFIG.Path, 'home', return_value=self.root))

    def tearDown(self):
        ENGINES._CANCELLED.clear()
        CONFIG._SESSION_QUOTA_BLOCKED.clear()

    def args(self, *tokens: str):
        return CAE_HARNESS.build_arg_parser().parse_args(list(tokens))

    def capture(self, fn, parsed_args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(parsed_args)
        return rc, json.loads(buf.getvalue())

    def four_backends(self) -> dict[str, dict]:
        homes = {}
        for name in ('codex', 'agy', 'claude', 'dsh'):
            h = self.root / f'{name}-home'
            h.mkdir(parents=True, exist_ok=True)
            homes[name] = h
        (homes['dsh'] / '.credentials.yaml').write_text('token: test_dsh_cred\n', encoding='utf-8')
        (homes['claude'] / '.credentials.json').write_text('{"token":"test_claude"}\n', encoding='utf-8')
        return {
            'codex': {
                'available': True,
                'binary': str(self.root / 'codex.exe'),
                'config_home': str(homes['codex']),
                'windows_interop': False,
                'execution_config_supported': True,
                'model': 'gpt-6.2-sol',
                'reasoning_effort': 'max',
                'models': [
                    {
                        'slug': 'gpt-6.2-sol',
                        'provider': 'openai',
                        'model_specialty': 'engineering',
                        'context_window': 500000,
                        'max_context_window': 872000,
                        'supported_efforts': ['low', 'medium', 'high', 'max'],
                    },
                    {
                        'slug': 'gpt-6.2-astra',
                        'provider': 'openai',
                        'model_specialty': 'reasoning',
                        'context_window': 500000,
                        'max_context_window': 872000,
                        'supported_efforts': ['low', 'medium', 'high', 'max'],
                    },
                ],
                'quota_status': 'within_quota',
                'quota_cooldown': None,
            },
            'agy': {
                'available': True,
                'binary': str(self.root / 'agy'),
                'config_home': str(homes['agy']),
                'windows_interop': False,
                'execution_config_supported': True,
                'model': 'gemini-4-carbon-high',
                'models': [
                    {'slug': 'gemini-4-carbon-high', 'display_name': 'Gemini 4 Carbon (High)'},
                    {'slug': 'gemini-4-neon-low', 'display_name': 'Gemini 4 Neon (Low)'},
                ],
                'quota_status': 'within_quota',
                'quota_cooldown': None,
            },
            'claude': {
                'available': True,
                'binary': str(self.root / 'claude'),
                'config_home': str(homes['claude']),
                'windows_interop': False,
                'execution_config_supported': True,
                'llm_configured': True,
                'llm_source': 'settings_env',
                'model': 'kimi-k3',
                'models': [{'slug': 'kimi-k3', 'provider': 'claude_configured'}],
                'quota_status': 'within_quota',
                'quota_cooldown': None,
            },
            'dsh': {
                'available': True,
                'binary': str(self.root / 'dsh'),
                'config_home': str(homes['dsh']),
                'windows_interop': False,
                'execution_config_supported': True,
                'llm_configured': True,
                'llm_source': 'api_key',
                'credential_source': 'api_key',
                'dsh_provider': 'deepseek-official',
                'model': 'deepseek-chat',
                'models': [{'slug': 'deepseek-chat', 'provider': 'deepseek'}],
                'quota_status': 'within_quota',
                'quota_cooldown': None,
            },
        }


class PlaneAndCleanRoomFailClosedTests(_V51BaseTestCase):
    def test_clean_room_fail_closed_matrix_and_plane_worktree_validation(self):
        ws = self.root / 'proj'
        ws.mkdir()
        target = ws / 'solver.py'
        target.write_text('u = 1.0\n', encoding='utf-8')
        engines = self.four_backends()

        with mock.patch.object(DISPATCH, '_args_backends', return_value=engines):
            # 1) native 平面 × clean_room 硬拒绝（含 --plane native 与各 native_* channel）
            for bad_tokens in (
                ['plan', '--caller', 'antigravity', '--plane', 'native', '--clean-room', '--target', str(target)],
                ['plan', '--caller', 'antigravity', '--channel', 'native_subagent', '--context-mode', 'clean_room', '--target', str(target)],
                ['plan', '--caller', 'antigravity', '--channel', 'native_workflow', '--clean-room', '--target', str(target)],
                ['plan', '--caller', 'antigravity', '--channel', 'native_swarm', '--clean-room', '--target', str(target)],
            ):
                with self.subTest(bad_tokens=bad_tokens), self.assertRaises(CONFIG.HarnessError) as ctx:
                    DISPATCH.cmd_plan(self.args(*bad_tokens))
                self.assertEqual(ctx.exception.status, 'clean_room_violation')

            # 2) headless(agy) × clean_room 硬拒绝（含 choose_engine 直接调用）
            with self.assertRaises(CONFIG.HarnessError) as agy_cr:
                DISPATCH.cmd_plan(self.args(
                    'plan', '--caller', 'codex', '--engine', 'agy:default',
                    '--context-mode', 'clean_room', '--target', str(target),
                ))
            self.assertEqual(agy_cr.exception.status, 'clean_room_violation')
            with self.assertRaises(CONFIG.HarnessError) as ce_cr:
                CONFIG.choose_engine(engines, 'codex', 'agy:default', isolation='clean_room')
            self.assertEqual(ce_cr.exception.status, 'clean_room_violation')

            # 3) writable (code/gate 或非空 write_scope) × clean_room 硬拒绝
            for writable_tokens in (
                ['plan', '--caller', 'antigravity', '--engine', 'codex:default', '--kind', 'code',
                 '--write-scope', 'solver.py', '--clean-room', '--target', str(target)],
                ['gate', '--caller', 'antigravity', '--worker', 'codex:default',
                 '--write-scope', 'solver.py', '--verify-cmd', 'echo ok', '--context-mode', 'clean_room',
                 '--target', str(target), '--task', '改代码'],
                ['task', '--caller', 'antigravity', '--engine', 'codex:default', '--kind', 'review',
                 '--write-scope', 'solver.py', '--clean-room', '--target', str(target), '--task', '审代码'],
            ):
                with self.subTest(writable_tokens=writable_tokens), self.assertRaises(CONFIG.HarnessError) as w_cr:
                    fn = DISPATCH.cmd_plan if writable_tokens[0] == 'plan' else (
                        DISPATCH.cmd_gate if writable_tokens[0] == 'gate' else DISPATCH.cmd_task
                    )
                    fn(self.args(*writable_tokens))
                self.assertEqual(w_cr.exception.status, 'clean_room_violation')

            # 4) --context-mode shared × --clean-room 及 --clean-room × --isolation full 冲突硬拒绝
            for conflict_tokens in (
                ['task', '--caller', 'antigravity', '--engine', 'codex:default', '--kind', 'review',
                 '--context-mode', 'shared', '--clean-room', '--target', str(target), '--task', '审'],
                ['task', '--caller', 'antigravity', '--engine', 'codex:default', '--kind', 'review',
                 '--isolation', 'full', '--clean-room', '--target', str(target), '--task', '审'],
            ):
                with self.subTest(conflict_tokens=conflict_tokens), self.assertRaises(CONFIG.HarnessError) as cf_err:
                    DISPATCH.cmd_task(self.args(*conflict_tokens))
                self.assertEqual(cf_err.exception.status, 'clean_room_violation')

            # 5) 无头命令传 --plane native 及 worktree 读写冲突抛 plane_incompatible
            for plane_tokens, handler in (
                (['task', '--kind', 'review', '--plane', 'native', '--target', str(target), '--task', '审'], DISPATCH.cmd_task),
                (['audit', '--plane', 'native', '--target', str(ws)], DISPATCH.cmd_audit),
                (['gate', '--plane', 'native', '--target', str(target), '--task', '改', '--verify-cmd', 'echo ok'], DISPATCH.cmd_gate),
                (['task', '--kind', 'review', '--worktree', 'isolated', '--target', str(target), '--task', '审'], DISPATCH.cmd_task),
                (['gate', '--worktree', 'none', '--target', str(target), '--task', '改', '--verify-cmd', 'echo ok'], DISPATCH.cmd_gate),
            ):
                with self.subTest(plane_tokens=plane_tokens), self.assertRaises(CONFIG.HarnessError) as pl_err:
                    handler(self.args(*plane_tokens))
                self.assertEqual(pl_err.exception.status, 'plane_incompatible')

            # 6) followup 续接单流与双路 audit 净室回执均硬拒绝 clean_room_violation
            cr_single_rcpt = self.root / 'cr_single.json'
            cr_single_rcpt.write_text(json.dumps({
                'status': 'ok',
                'engine': 'codex:gpt-6.2-astra',
                'readonly': True,
                'target': str(ws),
                'clean_room': True,
                'provider_session_id': 'sid-clean-1',
            }), encoding='utf-8')
            with self.assertRaises(CONFIG.HarnessError) as fu1:
                DISPATCH.cmd_followup(self.args(
                    'followup', '--caller', 'antigravity', '--receipt', str(cr_single_rcpt), '--task', '继续追问',
                ))
            self.assertEqual(fu1.exception.status, 'clean_room_violation')

            cr_dual_audit_rcpt = self.root / 'cr_dual_audit.json'
            cr_dual_audit_rcpt.write_text(json.dumps({
                'status': 'ok',
                'readonly': True,
                'target': str(ws),
                'clean_room': True,
                'isolation': 'clean_room',
                'completed_units': [
                    {'side': 'left', 'shard_id': 1, 'engine': 'codex:gpt-6.2-astra',
                     'invocation': {'provider_session_id': 'sid-left', 'target_dir': str(ws), 'readonly': True}},
                    {'side': 'right', 'shard_id': 1, 'engine': 'dsh:deepseek-chat',
                     'invocation': {'provider_session_id': 'sid-right', 'target_dir': str(ws), 'readonly': True}},
                ],
            }), encoding='utf-8')
            with self.assertRaises(CONFIG.HarnessError) as fu2:
                DISPATCH.cmd_followup(self.args(
                    'followup', '--caller', 'antigravity', '--receipt', str(cr_dual_audit_rcpt),
                    '--stream', 'left:1', '--task', '追问左路',
                ))
            self.assertEqual(fu2.exception.status, 'clean_room_violation')

    def test_clean_room_ephemeral_audit_id_dsh_staging_and_receipt_reuse_hygiene(self):
        ws = self.root / 'dsh-cr-ws'
        ws.mkdir()
        (ws / 'solver.py').write_text('k = 42\n', encoding='utf-8')
        for instr in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md'):
            (ws / instr).write_text(f'secret rule in {instr}\n', encoding='utf-8')
        ext_ref_dir = self.root / 'ext-refs'
        ext_ref_dir.mkdir()
        ext_agents = ext_ref_dir / 'AGENTS.md'
        ext_agents.write_text('external reference specification\n', encoding='utf-8')
        engines = self.four_backends()

        # 1) invoke_engine 拒绝任何净室 resume（含空字典 {} 与 timeout_salvage 嵌套标记）
        for bad_resume, cr_flag in (
            ({}, True),
            ({'provider_session_id': 'sid-old', 'clean_room': True}, False),
            ({'provider_session_id': 'sid-old', 'timeout_salvage': {'clean_room': True}}, False),
        ):
            with self.subTest(bad_resume=bad_resume, cr_flag=cr_flag), self.assertRaises(CONFIG.HarnessError) as r_err:
                ENGINES.invoke_engine(
                    'codex:gpt-6.2-astra', ws, '审查', engines, CONFIG.TASK_JSON_SCHEMA,
                    readonly=True, clean_room=cr_flag, resume=bad_resume,
                )
            self.assertEqual(r_err.exception.status, 'clean_room_violation')

        # 2) DSH clean_room 强制 staging 剥离指令文件、外部 AGENTS.md 参考中性化重命名、保留单次不可续接审计 UUID
        seen_cwds: list[Path] = []

        def fake_dsh_run(command, cwd, input_text=None, timeout_sec=60, **kwargs):
            seen_cwds.append(Path(cwd).resolve())
            if '--help' in command:
                return subprocess.CompletedProcess(command, 0, 'Usage: dsh --profile headless --permission-mode\n', '')
            # 验证暂存工作区内已剥离项目根指令文件，且外部参考 AGENTS.md 已被重命名为中性 .txt
            for instr in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md'):
                self.assertFalse((Path(cwd) / instr).exists(), f'{instr} must be stripped in clean_room stage')
            ref_box = Path(cwd) / '.cae_ref_inputs'
            if ref_box.is_dir():
                ref_names = [p.name.upper() for p in ref_box.iterdir()]
                self.assertTrue(all(n not in CONFIG._AGENT_INSTRUCTION_FILENAMES for n in ref_names))
            return subprocess.CompletedProcess(command, 0, json.dumps(TASK_OK) + '\n', '')

        ENGINES._DSH_PERMISSION_CACHE.clear()
        shared_receipt = {
            'timeout_salvage': {'resumable': True, 'provider_session_id': 'stale-sid'},
            'stall_timeout_sec': 99.0,
        }
        with mock.patch.object(ENGINES, 'run_process', side_effect=fake_dsh_run):
            out = ENGINES.invoke_engine(
                'dsh:deepseek-chat', ws, '净室审查 solver.py', engines, CONFIG.TASK_JSON_SCHEMA,
                readonly=True, clean_room=True, ref_files=[str(ext_agents)],
                stall_timeout_sec=45, receipt=shared_receipt,
            )
        self.assertEqual(out['summary'], '核查通过')
        # 所有子进程（含 --help 探测与主回合）均未在真实业务目录 ws 下启动
        self.assertTrue(all(c != ws.resolve() for c in seen_cwds), seen_cwds)
        self.assertTrue(shared_receipt['clean_room'])
        self.assertTrue(shared_receipt['clean_room_ephemeral_enforced'])
        self.assertFalse(shared_receipt['persist_session'])
        self.assertFalse(shared_receipt['resumable'])
        self.assertTrue(bool(shared_receipt['provider_session_id']))
        self.assertEqual(shared_receipt['provider_session_id_source'], 'local_ephemeral_audit_uuid')
        self.assertNotIn('timeout_salvage', shared_receipt)
        self.assertNotIn('stall_timeout_sec', shared_receipt)
        self.assertEqual(shared_receipt['stall_watchdog_skipped'], 'stall_watchdog_skipped_nonstreaming_backend')
        self.assertEqual(shared_receipt['requested_stall_timeout_sec'], 45.0)

        # 3) 若只读暂存工作区在调用期间出现意外文件篡改，直接调用 invoke_engine 也必须抛 scope_violation
        def dirty_dsh_run(command, cwd, input_text=None, timeout_sec=60, **kwargs):
            (Path(cwd) / 'solver.py').write_text('tampered = True\n', encoding='utf-8')
            return subprocess.CompletedProcess(command, 0, json.dumps(TASK_OK) + '\n', '')

        with mock.patch.object(ENGINES, 'run_process', side_effect=dirty_dsh_run):
            with self.assertRaises(CONFIG.HarnessError) as dirty_err:
                ENGINES.invoke_engine(
                    'dsh:deepseek-chat', ws, '净室审查', engines, CONFIG.TASK_JSON_SCHEMA,
                    readonly=True, clean_room=True,
                )
        self.assertEqual(dirty_err.exception.status, 'scope_violation')


class SameClientHeadlessAgyAndDriverFlagsTests(_V51BaseTestCase):
    def test_same_client_headless_agy_blocked_by_default_and_plan_mode_flags(self):
        ws = self.root / 'agy-ws'
        ws.mkdir()
        target = ws / 'solver.py'
        target.write_text('x = 1\n', encoding='utf-8')
        engines = self.four_backends()

        with mock.patch.object(DISPATCH, '_args_backends', return_value=engines):
            # 1) caller == antigravity 显式点名无头 agy 默认阻断
            for cmd_tokens, handler in (
                (['plan', '--caller', 'antigravity', '--engine', 'agy:default', '--target', str(target)], DISPATCH.cmd_plan),
                (['task', '--kind', 'review', '--caller', 'antigravity', '--engine', 'agy:default', '--target', str(target), '--task', '审'], DISPATCH.cmd_task),
                (['gate', '--caller', 'antigravity', '--worker', 'agy:default', '--target', str(target),
                  '--task', '改', '--verify-cmd', 'echo ok'], DISPATCH.cmd_gate),
                (['audit', '--caller', 'antigravity', '--single', '--left', 'agy:default', '--target', str(ws)], DISPATCH.cmd_audit),
            ):
                with self.subTest(cmd_tokens=cmd_tokens), self.assertRaises(CONFIG.HarnessError) as blk:
                    handler(self.args(*cmd_tokens))
                self.assertEqual(blk.exception.status, 'same_client_headless_nested_blocked')

            # 2) 自动选路自动跳过同端 agy；显式 --allow-nested-headless-agy 放行驱动回归测试
            rc_auto, auto_plan = self.capture(DISPATCH.cmd_plan, self.args(
                'plan', '--caller', 'antigravity', '--target', str(target), '--plan-dir', str(self.plan_dir),
            ))
            self.assertEqual(rc_auto, 0)
            self.assertNotEqual(auto_plan['streams'][0]['client'], 'agy')

            rc_allow, allow_plan = self.capture(DISPATCH.cmd_plan, self.args(
                'plan', '--caller', 'antigravity', '--engine', 'agy:default',
                '--allow-nested-headless-agy', '--target', str(target), '--plan-dir', str(self.plan_dir),
            ))
            self.assertEqual(rc_allow, 0)
            self.assertEqual(allow_plan['streams'][0]['client'], 'agy')

        # 3) AgyDriver 只读模式显式传 --mode plan，且流式看门狗能力布尔值准确
        self.assertTrue(DRIVERS.CodexDriver.supports_streaming_stall_watchdog)
        self.assertTrue(DRIVERS.ClaudeDriver.supports_streaming_stall_watchdog)
        self.assertFalse(DRIVERS.AgyDriver.supports_streaming_stall_watchdog)
        self.assertFalse(DRIVERS.DshDriver.supports_streaming_stall_watchdog)

        agy_drv = DRIVERS.AgyDriver()
        ro_built = agy_drv.build_turn_command(
            binary='agy', info=engines['agy'], model='gemini-4-carbon-high',
            profile={'capacity': {}}, schema=CONFIG.TASK_JSON_SCHEMA,
            schema_file=self.root / 's.json', turn_output_file=self.root / 'o.json',
            temp_path=self.root, exec_dir=ws, home=None, translate=str, readonly=True,
            exec_prompt='审', session_id=None, claude_id=None, persist=False,
            iso_mode='no_skills', clean_room=False, clean_claude_settings=None,
            agent='', stage_dir=None, turn_effort='high', wrapup=False, interop=False,
            env={}, wall_start=time.monotonic(), timeout_sec=60, hd={},
        )
        cmd_ro = ro_built['command']
        self.assertIn('--mode', cmd_ro)
        self.assertEqual(cmd_ro[cmd_ro.index('--mode') + 1], 'plan')
        self.assertNotIn('--agent', cmd_ro)


class WatchdogDecouplingPortabilityAndReadBudgetTests(_V51BaseTestCase):
    def test_verify_watchdog_decoupled_wall_timeout_enforced_portability_and_read_budget(self):
        repo = self.root / 'repo'
        (repo / 'src').mkdir(parents=True)
        (repo / 'tests').mkdir(parents=True)
        (repo / 'src' / 'mod.py').write_text('v = 1\n', encoding='utf-8')
        (repo / 'tests' / 'test_mod.py').write_text('assert True\n', encoding='utf-8')
        _init_git_repo(repo)
        engines = self.four_backends()

        # 1) _check_verify_cmd_portability 拦截宿主绝对路径（含子目录 target 引用主仓 tests 与 -s/path 短选项连写），放行外部解释器与 UNC
        ext_py = sys.executable
        DISPATCH._check_verify_cmd_portability(f'"{ext_py}" -m unittest discover -s tests', repo / 'src')
        DISPATCH._check_verify_cmd_portability(r'\\server\share\tool.exe --check', repo / 'src')
        for bad_cmd in (
            f'"{ext_py}" "{repo / "tests" / "test_mod.py"}"',
            f'python -m unittest discover -s{repo.as_posix()}/tests',
        ):
            with self.subTest(bad_cmd=bad_cmd), self.assertRaises(CONFIG.HarnessError) as p_err:
                DISPATCH._check_verify_cmd_portability(bad_cmd, repo / 'src')
            self.assertEqual(p_err.exception.status, 'verify_cmd_hardcoded_host_path')

        # 2) gate 验证阶段默认不透传 LLM --stall-timeout，仅透传显式 --verify-stall-timeout
        observed_verify_stalls: list[object] = []

        def fake_worker(spec_name, work_dir, *a, **kw):
            (Path(work_dir) / 'src' / 'mod.py').write_text('v = 2\n', encoding='utf-8')
            kw.get('receipt', {})['invocation_started'] = True
            return 'ok'

        def spy_verify(command, directory, *, timeout, env, observer, client, stream_id, stall_timeout=None):
            observed_verify_stalls.append(stall_timeout)
            return subprocess.CompletedProcess(command, 0, 'OK\n', '')

        with mock.patch.object(DISPATCH, '_args_backends', return_value=engines), \
             mock.patch.object(DISPATCH, '_prepare_execution', return_value=None), \
             mock.patch.object(DISPATCH, 'invoke_edit_worker', side_effect=fake_worker), \
             mock.patch.object(DISPATCH, '_run_observed_verification', side_effect=spy_verify):
            rc1, rep1 = self.capture(DISPATCH.cmd_gate, self.args(
                'gate', '--caller', 'antigravity', '--worker', 'codex:default',
                '--target', str(repo), '--write-scope', 'src/mod.py',
                '--verify-cmd', 'python -c "pass"', '--stall-timeout', '35',
                '--plan-dir', str(self.plan_dir), '--task', '修改 mod.py',
            ))
            self.assertEqual(rc1, 0, rep1)
            rc2, rep2 = self.capture(DISPATCH.cmd_gate, self.args(
                'gate', '--caller', 'antigravity', '--worker', 'codex:default',
                '--target', str(repo), '--write-scope', 'src/mod.py',
                '--verify-cmd', 'python -c "pass"', '--stall-timeout', '35',
                '--verify-stall-timeout', '18',
                '--plan-dir', str(self.plan_dir), '--task', '再次修改 mod.py',
            ))
            self.assertEqual(rc2, 0, rep2)
        self.assertEqual(observed_verify_stalls, [None, 18])

        # 3) plan 期只读流超安全输入预算默认抛 over_input_budget_requires_sharding（跨平台统一 LF 552 KiB：>180k 预算且 <200k 窗口）
        big_file = repo / 'src' / 'huge.py'
        big_file.write_text('x = 1\n' * 92000, encoding='utf-8', newline='\n')
        small_engines = self.four_backends()
        small_engines['codex']['models'][0]['context_window'] = 200000
        small_engines['codex']['models'][0]['max_context_window'] = 200000
        small_engines['codex']['models'][1]['context_window'] = 200000
        small_engines['codex']['models'][1]['max_context_window'] = 200000
        with mock.patch.object(DISPATCH, '_args_backends', return_value=small_engines):
            with self.assertRaises(CONFIG.HarnessError) as budget_err:
                DISPATCH.cmd_plan(self.args(
                    'plan', '--caller', 'antigravity', '--engine', 'codex:gpt-6.2-astra',
                    '--kind', 'review', '--target', str(repo), '--files', 'src/huge.py',
                    '--plan-dir', str(self.plan_dir),
                ))
            self.assertEqual(budget_err.exception.status, 'over_input_budget_requires_sharding')
            self.assertIn('read-plan', budget_err.exception.details.get('suggested_read_plan_cmd', ''))


class SubmoduleMirrorSmokePreflightAndNativeWorkflowTests(_V51BaseTestCase):
    def test_git_submodule_uninitialized_write_scope_mirror_and_zero_token_smoke(self):
        sub_origin = self.root / 'sub-origin'
        (sub_origin / 'include').mkdir(parents=True)
        (sub_origin / 'include' / 'eos.h').write_text('#define GAMMA 1.4\n', encoding='utf-8')
        _init_git_repo(sub_origin)

        host_repo = self.root / 'host-repo'
        (host_repo / 'src').mkdir(parents=True)
        (host_repo / 'src' / 'solver.py').write_text('gamma = 1.4\n', encoding='utf-8')
        _init_git_repo(host_repo)
        _git(host_repo, '-c', 'protocol.file.allow=always', 'submodule', 'add', str(sub_origin), 'external/eos_lib')
        _git(host_repo, 'commit', '-m', 'add submodule')

        # 1) 子模块落入 write_scope（具体前缀或 './' 全仓写域）硬拒绝 submodule_in_write_scope_unsupported
        for bad_scopes in (['external/eos_lib/include/eos.h'], ['external/*'], ['./']):
            with self.subTest(bad_scopes=bad_scopes), self.assertRaises(CONFIG.HarnessError) as sub_ws_err:
                with WORKTREE.create_isolated_worktree(host_repo, scopes=bad_scopes):
                    pass
            self.assertEqual(sub_ws_err.exception.status, 'submodule_in_write_scope_unsupported')

        # 2) 宿主子模块已检出且不在 write_scope 内：自动无链接只读镜像至隔离树并受围栏一快照保护
        with WORKTREE.create_isolated_worktree(host_repo, scopes=['src/solver.py']) as wt:
            self.assertEqual(wt.mirrored_submodules, ['external/eos_lib'])
            mirrored_header = wt.iso_root / 'external' / 'eos_lib' / 'include' / 'eos.h'
            self.assertTrue(mirrored_header.is_file())
            self.assertFalse(mirrored_header.is_symlink())
            self.assertIn('external/eos_lib/include/eos.h', wt.iso_before_snap)

            # 3) run_worktree_smoke_check：成功时自动清理只读构建缓存与日志并保持快照干净
            smoke_cache_py = (
                f'"{sys.executable}" -c "import os, pathlib; '
                'p = pathlib.Path(\'build/ro.bin\'); p.parent.mkdir(exist_ok=True); '
                'p.write_bytes(b\'cache\'); os.chmod(p, 0o444); '
                'pathlib.Path(\'smoke.log\').write_text(\'ok\')"'
            )
            smoke_res = WORKTREE.run_worktree_smoke_check(wt, smoke_cache_py, timeout_sec=30)
            self.assertTrue(smoke_res['passed'])
            self.assertFalse((wt.iso_root / 'build' / 'ro.bin').exists())
            self.assertFalse((wt.iso_root / 'smoke.log').exists())

            # 4) run_worktree_smoke_check：生成未授权锁文件或返回非零退出码均抛 preflight_smoke_failed
            smoke_lock_py = f'"{sys.executable}" -c "import pathlib; pathlib.Path(\'Cargo.lock\').write_text(\'lock\')"'
            with self.assertRaises(CONFIG.HarnessError) as lock_err:
                WORKTREE.run_worktree_smoke_check(wt, smoke_lock_py, timeout_sec=30)
            self.assertEqual(lock_err.exception.status, 'preflight_smoke_failed')

        # 5) cmd_gate 冒烟失败时零 Token 止损（绝不拉起大模型 worker）
        engines = self.four_backends()
        with mock.patch.object(DISPATCH, '_args_backends', return_value=engines), \
             mock.patch.object(DISPATCH, '_prepare_execution', return_value=None), \
             mock.patch.object(DISPATCH, 'invoke_edit_worker') as mock_worker:
            rc_fail, rep_fail = self.capture(DISPATCH.cmd_gate, self.args(
                'gate', '--caller', 'antigravity', '--worker', 'codex:default',
                '--target', str(host_repo), '--write-scope', 'src/solver.py',
                '--smoke-cmd', f'"{sys.executable}" -c "import sys; sys.exit(3)"',
                '--verify-cmd', 'echo ok', '--plan-dir', str(self.plan_dir), '--task', '修改求解器',
            ))
        self.assertEqual(rc_fail, CONFIG.EXIT_CODES['preflight_smoke_failed'])
        self.assertEqual(rep_fail['status'], 'preflight_smoke_failed')
        mock_worker.assert_not_called()

        # 6) 模拟宿主子模块未检出为空目录 -> 硬拒绝 uninitialized_git_submodule
        sub_dir = host_repo / 'external' / 'eos_lib'
        for item in list(sub_dir.iterdir()):
            if item.name == '.git':
                if item.is_dir():
                    for sub_f in sorted(item.rglob('*'), reverse=True):
                        if sub_f.is_file() or sub_f.is_symlink():
                            sub_f.unlink()
                        elif sub_f.is_dir():
                            sub_f.rmdir()
                    item.rmdir()
                else:
                    item.unlink()
            elif item.is_dir():
                for sub_f in sorted(item.rglob('*'), reverse=True):
                    if sub_f.is_file() or sub_f.is_symlink():
                        sub_f.unlink()
                    elif sub_f.is_dir():
                        sub_f.rmdir()
                item.rmdir()
            else:
                item.unlink()
        with self.assertRaises(CONFIG.HarnessError) as uninit_err:
            with WORKTREE.create_isolated_worktree(host_repo, scopes=['src/solver.py']):
                pass
        self.assertEqual(uninit_err.exception.status, 'uninitialized_git_submodule')

    def test_fault_tolerant_native_workflow_exception_isolation_and_sha256_checkpoint_resume(self):
        proj = self.root / 'wf-proj'
        proj.mkdir()
        f1 = proj / 'a.py'
        f2 = proj / 'b.py'
        f3 = proj / 'c.py'
        f1.write_text('a = 1\n' * 12000, encoding='utf-8')
        f2.write_text('b = 2\n' * 12000, encoding='utf-8')
        f3.write_text('c = 3\n' * 12000, encoding='utf-8')
        wf_path = self.root / 'emitted_wf.py'
        ckpt_dir = self.root / 'wf-ckpts'

        engines = self.four_backends()
        with mock.patch.object(READ_PLAN, 'probe_backends', return_value=engines), \
             mock.patch.object(READ_PLAN, '_headless_tunables', return_value={'default_shard_tokens': 30000}):
            rc_rp, rp_out = self.capture(READ_PLAN.cmd_read_plan, self.args(
                'read-plan', '--caller', 'antigravity', '--target', str(proj),
                '--plan-dir', str(self.plan_dir), '--emit-native-workflow', str(wf_path),
            ))
        self.assertEqual(rc_rp, 0)
        self.assertEqual(rp_out['emitted_native_workflow_file'], str(wf_path))
        script_src = wf_path.read_text(encoding='utf-8')
        self.assertGreaterEqual(rp_out['counts']['shard_count'], 2)

        async def _execute_workflow(fail_role: str | None) -> tuple[dict, list[str]]:
            called_roles: list[str] = []
            out_buf = io.StringIO()

            async def fake_agent(*, prompt, schema, role, type_name, model):
                called_roles.append(role)
                await asyncio.sleep(0.01)
                if fail_role and role == fail_role:
                    raise RuntimeError('transient shard failure')
                return {
                    'summary': f'{role} ok',
                    'read_files': ['a.py'],
                    'unread_files': [],
                    'findings': [{
                        'file': 'a.py', 'line_start': 1, 'line_end': 1,
                        'severity': 'low', 'category': 'check',
                        'description': f'checked by {role}', 'evidence': 'a = 1',
                    }],
                }

            async def fake_parallel(items, fn):
                return list(await asyncio.gather(*(fn(it) for it in items)))

            ns = {
                '__builtins__': __builtins__,
                'WORKSPACES': [str(proj)],
                'args': {'checkpoint_dir': str(ckpt_dir)},
                'phase': lambda _name: None,
                'log': lambda _msg: None,
                'agent': fake_agent,
                'parallel': fake_parallel,
            }
            wrapped = 'async def __wf_entry__():\n' + '\n'.join('    ' + ln for ln in script_src.splitlines()) + '\n'
            code_obj = compile(wrapped, str(wf_path), 'exec')
            exec(code_obj, ns, ns)  # noqa: S102 - executing locally generated workflow unit under test
            with contextlib.redirect_stdout(out_buf):
                await ns['__wf_entry__']()
            return json.loads(out_buf.getvalue()), called_roles

        # 第 1 轮：Shard 2 抛异常不连坐其余分片，成功分片原子写出检查点
        summary1, roles1 = asyncio.run(_execute_workflow('Shard 2'))
        total_shards = len(roles1)
        self.assertGreaterEqual(total_shards, 2)
        self.assertEqual(summary1['failed_count'], 1)
        self.assertEqual(summary1['ok_count'], total_shards - 1)

        # 第 2 轮：已成功分片命中 SHA-256 + spec_sig 检查点零 Token 跳过，仅重跑 Shard 2
        summary2, roles2 = asyncio.run(_execute_workflow(None))
        self.assertEqual(roles2, ['Shard 2'])
        self.assertEqual(summary2['failed_count'], 0)
        self.assertEqual(summary2['ok_count'], total_shards)

        # 第 3 轮：修改源文件字节后对应分片检查点自动失效重跑
        f1.write_text('a = 999\n' * 12000, encoding='utf-8')
        summary3, roles3 = asyncio.run(_execute_workflow(None))
        self.assertIn('Shard 1', roles3)
        self.assertEqual(summary3['failed_count'], 0)


class BatchUpstreamPrecisionAndRetryFailedTests(_V51BaseTestCase):
    def test_batch_upstream_union_and_retry_failed_anti_drift_closed_loop(self):
        repo = self.root / 'batch-repo'
        (repo / 'src').mkdir(parents=True)
        (repo / 'docs').mkdir(parents=True)
        fa = repo / 'src' / 'a.py'
        fb = repo / 'src' / 'b.py'
        fd = repo / 'docs' / 'guide.md'
        fa.write_text('a = 0\n', encoding='utf-8')
        fb.write_text('b = 0\n', encoding='utf-8')
        fd.write_text('# guide\n', encoding='utf-8')
        _init_git_repo(repo)
        engines = self.four_backends()

        # 1) 验证 _check_batch_upstream：单文件只读与子目录只读不退化全仓连坐；未声明 depends_on 时重叠写域阻断，显式 depends_on 优先
        DISPATCH._check_batch_upstream(
            {'stream_id': 'R_FILE', 'target': str(fb), 'files_explicit': False},
            repo, [], True, set(), [('W_FAIL', repo, ['src/a.py'])],
        )
        DISPATCH._check_batch_upstream(
            {'stream_id': 'R_SUBDIR', 'target': str(repo / 'docs'), 'files_explicit': False},
            repo / 'docs', [], True, set(), [('W_FAIL', repo, ['src/a.py'])],
        )
        DISPATCH._check_batch_upstream(
            {'stream_id': 'W2_EXPLICIT', 'target': str(repo), 'depends_on': ['W_OK']},
            repo, ['src/a.py'], False, {'W_OK'}, [('W_FAIL', repo, ['src/a.py'])],
        )
        with self.assertRaises(CONFIG.HarnessError) as overlap_err:
            DISPATCH._check_batch_upstream(
                {'stream_id': 'W2_IMPLICIT', 'target': str(repo)},
                repo, ['src/a.py'], False, set(), [('W_FAIL', repo, ['src/a.py'])],
            )
        self.assertEqual(overlap_err.exception.status, 'upstream_wave_failed')
        self.assertEqual(overlap_err.exception.details['failed_upstream_stream_ids'], ['W_FAIL'])

        # 2) 完整测试 batch --retry-failed 免重开票锁成功流补跑与四重防漂移硬拒绝
        spec_path = self.root / 'retry_spec.json'
        spec_path.write_text(json.dumps([
            {
                'stream_id': 'G1',
                'wave': 1,
                'kind': 'gate',
                'engine': 'codex:gpt-6.2-sol',
                'target': str(repo),
                'write_scope': ['src/a.py'],
                'verify_cmd': f'"{sys.executable}" -c "import pathlib; assert \'a = 1\' in pathlib.Path(\'src/a.py\').read_text()"',
                'subtask': '更新 a.py',
            },
            {
                'stream_id': 'G2',
                'wave': 1,
                'kind': 'gate',
                'engine': 'codex:gpt-6.2-sol',
                'target': str(repo),
                'write_scope': ['src/b.py'],
                'verify_cmd': f'"{sys.executable}" -c "import pathlib; assert \'b = 1\' in pathlib.Path(\'src/b.py\').read_text()"',
                'subtask': '更新 b.py',
            },
        ]), encoding='utf-8')

        with mock.patch.object(DISPATCH, '_args_backends', return_value=engines):
            _, ticket = self.capture(DISPATCH.cmd_plan, self.args(
                'plan', '--caller', 'antigravity', '--session-id', 'sess-v51',
                '--plan-dir', str(self.plan_dir), '--spec-file', str(spec_path), '--save-ticket',
                '--workflow-bg', 'bg', '--workflow-goal', 'goal', '--workflow-impact', 'impact',
            ))
            tid = ticket['ticket_id']
            self.capture(DISPATCH.cmd_plan, self.args(
                'plan', '--caller', 'antigravity', '--session-id', 'sess-v51',
                '--plan-dir', str(self.plan_dir), '--approve-ticket', tid,
            ))

            invoked_targets: list[str] = []
            fail_g2_once = {'active': True}

            def fake_batch_invoke(spec_name, work_dir, prompt_text, *a, receipt=None, write_scope=(), **kw):
                sc = list(write_scope)
                invoked_targets.append(sc[0])
                if receipt is not None:
                    receipt['invocation_started'] = True
                    receipt['token_usage'] = {
                        'input_tokens': 100, 'cached_input_tokens': 0,
                        'output_tokens': 50, 'total_tokens': 150, 'usage_source': 'cli_reported',
                    }
                if sc == ['src/a.py']:
                    (Path(work_dir) / 'src' / 'a.py').write_text('a = 1\n', encoding='utf-8')
                    return dict(TASK_OK)
                if fail_g2_once['active']:
                    raise CONFIG.HarnessError('G2 首次超时', 'timeout')
                (Path(work_dir) / 'src' / 'b.py').write_text('b = 1\n', encoding='utf-8')
                return dict(TASK_OK)

            with mock.patch.object(DISPATCH, 'invoke_engine', side_effect=fake_batch_invoke):
                rc1, rep1 = self.capture(DISPATCH.cmd_batch, self.args(
                    'batch', '--caller', 'antigravity', '--session-id', 'sess-v51',
                    '--plan-dir', str(self.plan_dir), '--ticket', tid,
                ))
                self.assertNotEqual(rc1, 0)
                self.assertEqual(rep1['delivery_outcome'], 'partial')
                r1_id = rep1['run_id']
                self.assertEqual(fa.read_text(encoding='utf-8'), 'a = 1\n')

                # 反例 1：篡改已成功流落盘文件 src/a.py
                fa.write_text('a = 888\n', encoding='utf-8')
                with self.assertRaises(CONFIG.HarnessError) as df_err:
                    DISPATCH.cmd_batch(self.args(
                        'batch', '--caller', 'antigravity', '--session-id', 'sess-v51',
                        '--plan-dir', str(self.plan_dir), '--ticket', tid, '--retry-failed', r1_id,
                    ))
                self.assertEqual(df_err.exception.status, 'retry_baseline_drifted')
                fa.write_text('a = 1\n', encoding='utf-8')

                # 反例 2：无 ticket_id 的伪回执拒绝用于 --retry-failed
                untrusted_rcpt = self.root / 'untrusted_receipt.json'
                untrusted_rcpt.write_text(json.dumps({
                    'run_id': 'untrusted123',
                    'streams': rep1['streams'],
                }), encoding='utf-8')
                with self.assertRaises(CONFIG.HarnessError) as ut_err:
                    DISPATCH.cmd_batch(self.args(
                        'batch', '--caller', 'antigravity', '--session-id', 'sess-v51',
                        '--plan-dir', str(self.plan_dir), '--ticket', tid, '--retry-failed', str(untrusted_rcpt),
                    ))
                self.assertEqual(ut_err.exception.status, 'ticket_invalid')

                # 正例：零漂移下仅补跑 G2，G1 零重跑复用
                invoked_targets.clear()
                fail_g2_once['active'] = False
                rc2, rep2 = self.capture(DISPATCH.cmd_batch, self.args(
                    'batch', '--caller', 'antigravity', '--session-id', 'sess-v51',
                    '--plan-dir', str(self.plan_dir), '--ticket', tid, '--retry-failed', r1_id,
                ))
                self.assertEqual(rc2, 0, rep2)
                self.assertEqual(rep2['delivery_outcome'], 'ok')
                self.assertEqual(invoked_targets, ['src/b.py'])
                self.assertEqual(rep2['reused_stream_ids'], ['G1'])
                self.assertEqual(rep2['token_usage_summary']['total_tokens'], 150)
                self.assertEqual(fb.read_text(encoding='utf-8'), 'b = 1\n')

                # 反例 3：推进 git HEAD 后拒绝旧批次 --retry-failed
                _git(repo, 'add', '.')
                _git(repo, 'commit', '-m', 'advance head')
                with self.assertRaises(CONFIG.HarnessError) as head_err:
                    DISPATCH.cmd_batch(self.args(
                        'batch', '--caller', 'antigravity', '--session-id', 'sess-v51',
                        '--plan-dir', str(self.plan_dir), '--ticket', tid, '--retry-failed', r1_id,
                    ))
                self.assertEqual(head_err.exception.status, 'retry_baseline_drifted')


class ResilientTriadAndCleanRoomWrapupTests(_V51BaseTestCase):
    def test_sliding_progress_lease_separation_and_stall_watchdog(self):
        # 1) 协议级校验：session_init 与 warning/error 不触发续租，实质进展触发续租并分层产出 board_entry
        ev_init = OBSERVABILITY.normalize_stream_line(
            'codex', 'stdout', '{"type":"thread.started","thread_id":"tid-001"}',
        )
        self.assertIsNotNone(ev_init)
        self.assertTrue(ev_init['is_progress'])
        self.assertFalse(ev_init['is_lease_progress'])
        self.assertNotIn('board_entry', ev_init)

        ev_warn = OBSERVABILITY.normalize_stream_line(
            'codex', 'stderr', '{"type":"warning","message":"temp dir notice"}',
        )
        self.assertFalse(ev_warn['is_progress'])
        self.assertFalse(ev_warn['is_lease_progress'])

        ev_asst = OBSERVABILITY.normalize_stream_line(
            'codex', 'stdout', '{"type":"item.completed","item":{"type":"agent_message","text":"定位到通量边界不守恒"}}',
        )
        self.assertTrue(ev_asst['is_lease_progress'])
        self.assertEqual(ev_asst['board_entry']['evidence_tier'], 'assistant_finding')

        ev_tool = OBSERVABILITY.normalize_stream_line(
            'codex', 'stdout', '{"type":"item.completed","item":{"type":"command_execution","command":"cat solver.py"}}',
        )
        self.assertTrue(ev_tool['is_lease_progress'])
        self.assertEqual(ev_tool['board_entry']['evidence_tier'], 'tool_verified')

        # 2) 正例：主回合初始预算 0.35s，子进程持续产出实质进展共约 0.70s -> 自动滑动续租正常跑完
        py_progress_script = (
            'import json, sys, time\n'
            'for i in range(5):\n'
            '    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":f"step-{i}"}}), flush=True)\n'
            '    time.sleep(0.14)\n'
        )
        cb_ok = OBSERVABILITY._progress_callback('codex')
        lease_stats_ok: dict = {}
        proc_ok = ENGINES.run_process(
            [sys.executable, '-B', '-X', 'utf8', '-c', py_progress_script],
            cwd=self.root,
            timeout_sec=0.35,
            on_line=cb_ok,
            stall_timeout_sec=1.5,
            progress_lease_sec=0.60,
            max_wall_cap_sec=3.0,
            lease_stats=lease_stats_ok,
        )
        self.assertEqual(proc_ok.returncode, 0)
        self.assertGreaterEqual(lease_stats_ok.get('lease_extensions_count', 0), 1)
        self.assertGreater(lease_stats_ok.get('extended_wall_sec', 0.0), 0.0)

        # 3) 反例 A：仅持续吐出 session_init 与 warning 日志绝不触发虚假续租
        py_noise_script = (
            'import json, sys, time\n'
            'for i in range(8):\n'
            '    print(json.dumps({"type":"thread.started","thread_id":"t1"}), flush=True)\n'
            '    print(json.dumps({"type":"warning","message":"noise"}), file=sys.stderr, flush=True)\n'
            '    time.sleep(0.10)\n'
        )
        cb_noise = OBSERVABILITY._progress_callback('codex')
        lease_stats_noise: dict = {}
        with self.assertRaises(CONFIG.HarnessError) as noise_err:
            ENGINES.run_process(
                [sys.executable, '-B', '-X', 'utf8', '-c', py_noise_script],
                cwd=self.root,
                timeout_sec=0.35,
                on_line=cb_noise,
                stall_timeout_sec=1.5,
                progress_lease_sec=0.60,
                max_wall_cap_sec=3.0,
                lease_stats=lease_stats_noise,
            )
        self.assertEqual(noise_err.exception.status, 'timeout')
        self.assertEqual(lease_stats_noise.get('lease_extensions_count', 0), 0)

        # 4) 反例 B：连续无实质进展立即按 stall_no_progress 熔断
        py_stall_script = (
            'import json, time\n'
            'print(json.dumps({"type":"thread.started","thread_id":"t1"}), flush=True)\n'
            'time.sleep(2.0)\n'
        )
        cb_stall = OBSERVABILITY._progress_callback('codex')
        with self.assertRaises(CONFIG.HarnessError) as stall_err:
            ENGINES.run_process(
                [sys.executable, '-B', '-X', 'utf8', '-c', py_stall_script],
                cwd=self.root,
                timeout_sec=3.0,
                on_line=cb_stall,
                stall_timeout_sec=0.35,
                progress_lease_sec=1.0,
                max_wall_cap_sec=5.0,
            )
        self.assertEqual(stall_err.exception.status, 'timeout')
        self.assertEqual(stall_err.exception.details.get('timeout_kind'), 'stall_no_progress')

    def test_clean_room_driver_isolation_intra_call_wrapup_and_readonly_parent_cache_unlock(self):
        engines = self.four_backends()
        codex_home = Path(engines['codex']['config_home'])
        claude_home = Path(engines['claude']['config_home'])
        dsh_home = Path(engines['dsh']['config_home'])
        (codex_home / 'AGENTS.md').write_text('host rule\n', encoding='utf-8')
        (codex_home / 'config.toml').write_text('model = "gpt-6.2-sol"\n', encoding='utf-8')
        (codex_home / 'hooks').mkdir(exist_ok=True)
        (codex_home / 'hooks' / 'hooks.json').write_text('{}\n', encoding='utf-8')
        (claude_home / 'CLAUDE.md').write_text('host claude rule\n', encoding='utf-8')
        (dsh_home / 'AGENTS.md').write_text('host dsh rule\n', encoding='utf-8')

        # 1) 三端驱动 clean_room=True 叠加任意 iso_mode 绝不复制宿主机指令文件、config.toml 或 hooks
        iso_tmp = self.root / 'iso-check'
        iso_tmp.mkdir()
        for idx_m, mode_val in enumerate(('no_skills', 'hooks_only', 'clean_room')):
            sub_t = iso_tmp / f'm{idx_m}'
            sub_t.mkdir()
            cx = DRIVERS.CodexDriver().prepare_isolation(
                info=engines['codex'], temp_path=sub_t, iso_mode=mode_val, clean_room=True,
                persist=True, interop=False, readonly=True, env={},
            )
            cx_dir = Path(cx['effective_home'])
            self.assertFalse((cx_dir / 'AGENTS.md').exists())
            self.assertFalse((cx_dir / 'config.toml').exists())
            self.assertFalse((cx_dir / 'hooks').exists())

            cl = DRIVERS.ClaudeDriver().prepare_isolation(
                info=engines['claude'], temp_path=sub_t, iso_mode=mode_val, clean_room=True,
                persist=True, interop=False, readonly=True, env={},
            )
            cl_dir = Path(cl['effective_home'])
            self.assertFalse((cl_dir / 'CLAUDE.md').exists())

            if mode_val == 'hooks_only':
                with self.assertRaises(CONFIG.HarnessError):
                    DRIVERS.DshDriver().prepare_isolation(
                        info=engines['dsh'], temp_path=sub_t, iso_mode=mode_val, clean_room=True,
                        persist=True, interop=False, readonly=True, env={},
                    )
            else:
                ds = DRIVERS.DshDriver().prepare_isolation(
                    info=engines['dsh'], temp_path=sub_t, iso_mode=mode_val, clean_room=True,
                    persist=True, interop=False, readonly=True, env={},
                )
                ds_dir = Path(ds['effective_home'])
                self.assertFalse((ds_dir / 'AGENTS.md').exists())
                self.assertTrue((ds_dir / '.credentials.yaml').is_file())

        # 2) CodexDriver.build_turn_command：resume 与 --ephemeral 严格互斥
        built_resume = DRIVERS.CodexDriver().build_turn_command(
            binary='codex', info=engines['codex'], model='gpt-6.2-astra',
            profile={'capacity': {'cli_context_window_tokens': 500000}}, schema=CONFIG.AUDIT_JSON_SCHEMA,
            schema_file=self.root / 'sc.json', turn_output_file=self.root / 'out.json',
            temp_path=self.root, exec_dir=self.root, home=codex_home, translate=str,
            readonly=True, exec_prompt='催收', session_id='real-thread-123', claude_id=None,
            persist=False, iso_mode='clean_room', clean_room=True, clean_claude_settings=None,
            agent='', stage_dir=None, turn_effort='low', wrapup=True, interop=False,
            env={}, wall_start=time.monotonic(), timeout_sec=60, hd={},
        )
        self.assertIn('resume', built_resume['command'])
        self.assertNotIn('--ephemeral', built_resume['command'])

        # 3) clean_room 同次调用内 85% soft_timeout_wrapup 生效，退出即销毁瞬态目录且零外部持久化
        ws = self.root / 'cr-wrapup-ws'
        ws.mkdir()
        (ws / 'solver.py').write_text('u = 1.0\n', encoding='utf-8')
        observed_codex_homes: list[Path] = []
        turn_commands: list[list[str]] = []

        def fake_codex_clean_wrapup(command, cwd=None, input_text=None, timeout_sec=60, env=None, on_line=None, **kw):
            turn_commands.append(list(command))
            ch = Path(env['CODEX_HOME'])
            observed_codex_homes.append(ch)
            if 'resume' not in command:
                self.assertNotIn('--ephemeral', command)
                line_init = json.dumps({'type': 'thread.started', 'thread_id': '0199-real-codex-tid'}) + '\n'
                if on_line:
                    on_line('stdout', line_init)
                sess_f = ch / 'sessions' / '2026' / '12' / '08' / 'rollout-0199-real-codex-tid.jsonl'
                sess_f.parent.mkdir(parents=True, exist_ok=True)
                sess_f.write_text(line_init, encoding='utf-8')
                raise CONFIG.HarnessError(
                    '主回合预算耗尽', 'timeout', timeout_sec=timeout_sec,
                    partial_stdout=line_init, process_started=True,
                )
            self.assertIn('0199-real-codex-tid', command)
            out_idx = command.index('-o') + 1
            Path(command[out_idx]).write_text(json.dumps(AUDIT_OK), encoding='utf-8')
            return subprocess.CompletedProcess(command, 0, '', '')

        rcpt_ok: dict = {}
        with mock.patch.object(DISPATCH, '_prepare_execution', return_value=None), \
             mock.patch.object(ENGINES, 'run_process', side_effect=fake_codex_clean_wrapup):
            res_ok = ENGINES.invoke_engine(
                'codex:gpt-6.2-astra', ws, '净室审查 solver.py', engines, CONFIG.AUDIT_JSON_SCHEMA,
                readonly=True, timeout_sec=140, stage_files=['solver.py'], clean_room=True,
                ephemeral=True, plan_dir=str(self.plan_dir), receipt=rcpt_ok,
            )
        self.assertEqual(res_ok['summary'], '只读审计完成')
        self.assertEqual(len(turn_commands), 2)
        self.assertTrue(rcpt_ok.get('soft_timeout_wrapup'))
        self.assertTrue(rcpt_ok['clean_room'])
        self.assertFalse(rcpt_ok['persist_session'])
        self.assertFalse(rcpt_ok['resumable'])
        self.assertFalse((self.plan_dir / 'headless_sessions').exists())
        self.assertTrue(all(not p.exists() for p in observed_codex_homes))

        # 4) 反例：CLI 未上报真实 thread_id（生成 local_ephemeral_audit_uuid 假 ID）时严禁拿假 ID 发起 resume
        fake_uuid_turns: list[list[str]] = []

        def fake_codex_no_tid(command, cwd=None, input_text=None, timeout_sec=60, env=None, **kw):
            fake_uuid_turns.append(list(command))
            raise CONFIG.HarnessError('无会话ID即超时', 'timeout', timeout_sec=timeout_sec, process_started=True)

        rcpt_notid: dict = {}
        with mock.patch.object(DISPATCH, '_prepare_execution', return_value=None), \
             mock.patch.object(ENGINES, 'run_process', side_effect=fake_codex_no_tid):
            with self.assertRaises(CONFIG.HarnessError) as notid_err:
                ENGINES.invoke_engine(
                    'codex:gpt-6.2-astra', ws, '净室审查', engines, CONFIG.AUDIT_JSON_SCHEMA,
                    readonly=True, timeout_sec=140, stage_files=['solver.py'], clean_room=True,
                    ephemeral=True, plan_dir=str(self.plan_dir), receipt=rcpt_notid,
                )
        self.assertEqual(notid_err.exception.status, 'timeout')
        self.assertEqual(len(fake_uuid_turns), 1)
        self.assertEqual(rcpt_notid.get('provider_session_id_source'), 'local_ephemeral_audit_uuid')

        # 5) POSIX / WSL2 0o555 只读缓存父目录在 --smoke-cmd 清理时自动解锁不抛 PermissionError
        smoke_repo = self.root / 'smoke-ro-parent-repo'
        (smoke_repo / 'src').mkdir(parents=True)
        (smoke_repo / 'src' / 'k.py').write_text('x = 1\n', encoding='utf-8')
        _init_git_repo(smoke_repo)
        with WORKTREE.create_isolated_worktree(smoke_repo, scopes=['src/k.py']) as wt:
            ro_parent_cmd = (
                f'"{sys.executable}" -c "import os, pathlib; '
                'd = pathlib.Path(\'build/ro_parent\'); d.mkdir(parents=True, exist_ok=True); '
                'f = d / \'obj.bin\'; f.write_bytes(b\'123\'); '
                'os.chmod(f, 0o444); os.chmod(d, 0o555)"'
            )
            smoke_out = WORKTREE.run_worktree_smoke_check(wt, ro_parent_cmd, timeout_sec=30)
            self.assertTrue(smoke_out['passed'])
            self.assertFalse((wt.iso_root / 'build' / 'ro_parent' / 'obj.bin').exists())

    def test_codex_clean_room_successor_uses_verified_reads_after_wrapup_timeout(self):
        workspace = self.root / 'codex-relay'
        workspace.mkdir()
        (workspace / 'solver.py').write_text('flux = 0.5\n', encoding='utf-8')
        (workspace / 'mesh.py').write_text('cells = 16\n', encoding='utf-8')
        task = '核对离散通量系数，列出尚未核实的文件。'
        finding = 'solver.py:1 的通量系数为 0.5。'
        thread_id = 'codex-primary-test-thread'
        result = {
            'summary': finding,
            'findings': [{'file': 'solver.py', 'line_start': 1, 'line_end': 1, 'severity': 'low',
                          'category': 'flux', 'description': finding, 'evidence': 'solver.py:1 flux = 0.5'}],
            'read_files': ['solver.py'],
            'unread_files': [{'file': 'mesh.py', 'reason': 'not_reached_before_relay'}],
        }
        outputs = []
        homes = []

        reported_result = result

        def run_codex(command, cwd, input_text, timeout_sec, *, env, on_line, **kwargs):
            home = Path(env['CODEX_HOME'])
            output = Path(command[command.index('-o') + 1])
            homes.append(home)
            outputs.append(output)
            self.assertEqual(command[command.index('-s') + 1], 'read-only')
            self.assertEqual(json.loads(Path(command[command.index('--output-schema') + 1]).read_text(
                encoding='utf-8')), CONFIG.AUDIT_JSON_SCHEMA)
            if len(outputs) == 1:
                self.assertNotIn('resume', command)
                self.assertNotIn('--ephemeral', command)
                self.assertIn(task, input_text)
                started = json.dumps({'type': 'thread.started', 'thread_id': thread_id})
                progress = json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': finding}})
                on_line('stdout', started)
                on_line('stdout', progress)
                # 文件读取证据仅保存在 CLI 日志。一次读取成功，一次失败。
                trace = home / 'sessions' / f'rollout-{thread_id}.jsonl'
                trace.parent.mkdir(parents=True, exist_ok=True)
                rows = [{'type': 'session_meta', 'payload': {'id': thread_id}}]
                for name, code in [('solver.py', 0), ('mesh.py', 1)]:
                    rows.append({'type': 'item.completed', 'item': {
                        'type': 'command_execution', 'command': f'cat {name}', 'exit_code': code}})
                trace.write_text('\n'.join(map(json.dumps, rows)) + '\n', encoding='utf-8')
                raise CONFIG.HarnessError('主回合超时', 'timeout', process_started=True,
                                          partial_stdout=f'{started}\n{progress}\n')
            if len(outputs) == 2:
                self.assertEqual(command[command.index('resume') + 1], thread_id)
                self.assertNotIn('--ephemeral', command)
                raise CONFIG.HarnessError('同会话催收超时', 'timeout', process_started=True)
            self.assertEqual(len(outputs), 3)
            self.assertIn('--ephemeral', command)
            self.assertNotIn('resume', command)
            self.assertNotIn(thread_id, command)
            self.assertIn(task, input_text)
            self.assertIn(finding, input_text)
            # 继任回合在输出结果前已经拿到正确的两份清单。
            file_lists = [json.loads(line.rsplit('：', 1)[1]) for line in input_text.splitlines()
                          if line.startswith(('1. 已核实可读', '2. 未读完'))]
            self.assertEqual(file_lists, [['solver.py'], ['mesh.py']])
            output.write_text(json.dumps(reported_result), encoding='utf-8')
            return subprocess.CompletedProcess(command, 0, '', '')

        receipt = {}
        self.enterContext(mock.patch.object(DISPATCH, '_prepare_execution', return_value=None))
        self.enterContext(mock.patch.object(ENGINES, 'run_process', side_effect=run_codex))
        backends = self.four_backends()

        def invoke():
            return ENGINES.invoke_engine(
                'codex:gpt-6.2-astra', workspace, task, backends, CONFIG.AUDIT_JSON_SCHEMA,
                readonly=True, timeout_sec=150, stage_files=['solver.py', 'mesh.py'], inline_readonly=False,
                clean_room=True, plan_dir=str(self.plan_dir), receipt=receipt,
            )
        self.assertEqual(invoke(), result)
        self.assertEqual(receipt['delivery_mode'], 'successor_relay')
        audit = receipt['citation_audit']
        self.assertEqual(audit['actual_files_read'], ['solver.py'])
        for field in ('inlined_files', 'missing_files', 'out_of_range_lines', 'unopened_cited_files'):
            self.assertEqual(audit[field], [], field)
        self.assertFalse(receipt['resumable'])
        self.assertFalse(receipt['persist_session'])
        self.assertEqual(len(set(homes)), 1)
        self.assertEqual(len(set(outputs)), 3)
        self.assertFalse(homes[0].exists())
        self.assertTrue(all(not output.parent.exists() for output in outputs))
        self.assertFalse((self.plan_dir / 'headless_sessions').exists())

        for bad_coverage in [
            {'read_files': ['solver.py', 'mesh.py'], 'unread_files': []},
            {'read_files': ['solver.py'], 'unread_files': []},
            {'unread_files': [*result['unread_files'], {'file': 'solver.py', 'reason': 'unreviewed'}]},
            {'findings': [{**result['findings'][0], 'file': 'mesh.py'}]},
        ]:
            with self.subTest(bad_coverage=bad_coverage):
                outputs.clear()
                homes.clear()
                reported_result = {**result, **bad_coverage}
                with self.assertRaises(CONFIG.HarnessError) as caught:
                    invoke()
                self.assertEqual(caught.exception.details.get('successor_relay_status'), 'invalid_output')
                self.assertNotIn('delivery_mode', receipt)
                self.assertFalse(receipt['resumable'])
                self.assertFalse(homes[0].exists())

    def test_realtime_board_and_fresh_successor_relay_for_claude_and_dsh(self):
        ws = self.root / 'relay-ws'
        ws.mkdir()
        (ws / 'solver.py').write_text('flux = 0.5\n', encoding='utf-8')
        (ws / 'mesh.py').write_text('cells = 16\n', encoding='utf-8')
        engines = self.four_backends()

        # 1) Claude clean_room：主回合与同会话软催收双超时，但实时黑板已有发现 -> 启动零碰撞 Fresh Successor Synthesis Turn
        obs = OBSERVABILITY.RunObserver(
            'relayrun01', self.plan_dir, subcommand='task',
            streams_meta=[{'stream_id': 'S1', 'client': 'claude', 'model': 'kimi-k3', 'kind': 'review'}],
        )
        claude_calls: list[list[str]] = []

        def fake_claude_relay(command, cwd=None, input_text=None, timeout_sec=60, env=None, on_line=None, **kw):
            claude_calls.append(list(command))
            call_no = len(claude_calls)
            if call_no == 1:
                # 主回合：有 --session-id，上报真实 session_id 并产出实质进展写入 board/ 后触顶超时
                self.assertIn('--session-id', command)
                cmd_sid = command[command.index('--session-id') + 1]
                ev_init = json.dumps({'type': 'system', 'subtype': 'init', 'session_id': cmd_sid}) + '\n'
                ev_read = json.dumps({
                    'type': 'assistant',
                    'message': {'content': [{'type': 'tool_use', 'id': 'call-rd-1', 'name': 'Read', 'input': {'file_path': str(Path(cwd) / 'solver.py')}}]},
                }) + '\n'
                ev_read_res = json.dumps({
                    'type': 'user',
                    'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'call-rd-1', 'content': 'flux = 0.5\n'}]},
                }) + '\n'
                ev_find = json.dumps({
                    'type': 'assistant',
                    'message': {'content': [{'type': 'text', 'text': 'solver.py:1 通量系数缺少守恒修正项'}]},
                }) + '\n'
                if on_line:
                    on_line('stdout', ev_init)
                    on_line('stdout', ev_read)
                    on_line('stdout', ev_read_res)
                    on_line('stdout', ev_find)
                raise CONFIG.HarnessError(
                    '主回合触顶超时', 'timeout', timeout_sec=timeout_sec,
                    partial_stdout=ev_init + ev_read + ev_read_res + ev_find, process_started=True,
                )
            if call_no == 2:
                # 同会话软催收也超时
                raise CONFIG.HarnessError('同会话软催收超时', 'timeout', timeout_sec=timeout_sec, process_started=True)
            # 第 3 次调用必须是零碰撞独立预算 Fresh Successor Synthesis Turn
            self.assertIn('--no-session-persistence', command)
            self.assertNotIn('--session-id', command)
            self.assertNotIn('--resume', command)
            self.assertGreaterEqual(int(timeout_sec), 60)
            self.assertIn('新鲜继任接力收口模式', input_text or '')
            relayed_obj = {
                'summary': '继任接力收口完成',
                'findings': [{
                    'file': 'solver.py', 'line_start': 1, 'line_end': 1,
                    'severity': 'high', 'category': 'flux',
                    'description': '通量系数缺少守恒修正项', 'evidence': 'solver.py:1 flux = 0.5',
                }],
                'read_files': ['solver.py'],
                'unread_files': [{'file': 'mesh.py', 'reason': 'not_reached_before_relay'}],
            }
            return subprocess.CompletedProcess(command, 0, json.dumps({'type': 'result', 'result': json.dumps(relayed_obj)}) + '\n', '')

        rcpt_claude: dict = {}
        try:
            with mock.patch.object(ENGINES, 'run_process', side_effect=fake_claude_relay):
                out_claude = ENGINES.invoke_engine(
                    'claude:kimi-k3', ws, '净室审查 solver.py 与 mesh.py', engines, CONFIG.AUDIT_JSON_SCHEMA,
                    readonly=True, timeout_sec=150, stage_files=['solver.py', 'mesh.py'],
                    inline_readonly=False, clean_room=True, plan_dir=str(self.plan_dir),
                    observer=obs, stream_id='S1', receipt=rcpt_claude,
                )
        finally:
            obs.close()

        self.assertEqual(out_claude['summary'], '继任接力收口完成')
        self.assertEqual(rcpt_claude.get('delivery_mode'), 'successor_relay')
        self.assertTrue(rcpt_claude.get('successor_relay_used'))
        self.assertEqual(rcpt_claude['citation_audit']['missing_files'], [])
        self.assertEqual(rcpt_claude['citation_audit']['out_of_range_lines'], [])
        self.assertEqual(rcpt_claude['citation_audit']['unopened_cited_files'], [])
        self.assertFalse(rcpt_claude['resumable'])
        board_fp = self.plan_dir / 'board' / 'relayrun01_S1.jsonl'
        self.assertTrue(board_fp.is_file())
        board_rows = [json.loads(ln) for ln in board_fp.read_text(encoding='utf-8').splitlines() if ln.strip()]
        self.assertTrue(any(r.get('evidence_tier') == 'assistant_finding' for r in board_rows))

        # 2) DSH clean_room：无真实 provider_session_id 时跳过假 UUID 同会话续接，直接成功走 successor_relay（不报错 dsh 历史缺失）
        ENGINES._DSH_PERMISSION_CACHE.clear()
        dsh_calls: list[list[str]] = []

        def fake_dsh_relay(command, cwd=None, input_text=None, timeout_sec=60, env=None, on_line=None, **kw):
            if '--help' in command:
                return subprocess.CompletedProcess(command, 0, 'Usage: dsh --profile headless --permission-mode\n', '')
            dsh_calls.append(list(command))
            if len(dsh_calls) == 1:
                finding_ln = '已核实 solver.py:1 系数为 0.5\n'
                if on_line:
                    on_line('stdout', finding_ln)
                raise CONFIG.HarnessError(
                    'DSH 主回合超时', 'timeout', timeout_sec=timeout_sec,
                    partial_stdout=finding_ln, process_started=True,
                )
            # 第 2 次即 successor_relay（无 --continue / 无 session_id）
            self.assertNotIn('--continue', command)
            return subprocess.CompletedProcess(command, 0, json.dumps(TASK_OK) + '\n', '')

        rcpt_dsh: dict = {}
        with mock.patch.object(ENGINES, 'run_process', side_effect=fake_dsh_relay):
            out_dsh = ENGINES.invoke_engine(
                'dsh:deepseek-chat', ws, '审查 solver.py', engines, CONFIG.TASK_JSON_SCHEMA,
                readonly=True, timeout_sec=150, stage_files=['solver.py'],
                clean_room=True, plan_dir=str(self.plan_dir), receipt=rcpt_dsh,
            )
        self.assertEqual(out_dsh['summary'], '核查通过')
        self.assertEqual(len(dsh_calls), 2)
        self.assertEqual(rcpt_dsh.get('delivery_mode'), 'successor_relay')


class AutoMicroShardingCheckpointAndHeterogeneousBoostTests(_V51BaseTestCase):
    def test_auto_micro_sharding_per_shard_sha256_checkpoint_and_heterogeneous_boost_ast(self):
        repo = self.root / 'shard-repo'
        repo.mkdir()
        mono_py = repo / 'monolith.py'
        mono_lines = []
        for blk in range(16):
            mono_lines.append(f'def solver_block_{blk}(u):\n')
            mono_lines.extend(['    u = u + 1.0 # padding line for realistic token weight\n'] * 199)
        mono_py.write_text(''.join(mono_lines), encoding='utf-8')
        _init_git_repo(repo)
        engines = self.four_backends()

        with mock.patch.object(DISPATCH, '_args_backends', return_value=engines):
            # 1) 默认自动微片化：3200 行单文件自动切为 S1_p1, S1_p2... 且每片 file_line_ranges 为扁平 [ls, le]
            rc_p, ticket = self.capture(DISPATCH.cmd_plan, self.args(
                'plan', '--caller', 'antigravity', '--session-id', 'sess-shard',
                '--engine', 'codex:gpt-6.2-sol', '--kind', 'review',
                '--target', str(repo), '--files', 'monolith.py',
                '--plan-dir', str(self.plan_dir), '--save-ticket',
                '--workflow-bg', 'bg', '--workflow-goal', 'goal', '--workflow-impact', 'impact',
            ))
            self.assertEqual(rc_p, 0)
            self.assertGreaterEqual(len(ticket['streams']), 2)
            covered_spans = []
            for st in ticket['streams']:
                self.assertTrue(st['stream_id'].startswith('S1_p'))
                self.assertEqual(st['micro_shard_parent'], 'S1')
                rng = st['file_line_ranges']['monolith.py']
                self.assertEqual(len(rng), 2)
                self.assertIsInstance(rng[0], int)
                self.assertIsInstance(rng[1], int)
                covered_spans.append((rng[0], rng[1]))
            covered_spans.sort()
            self.assertEqual(covered_spans[0][0], 1)
            self.assertEqual(covered_spans[-1][1], 3200)

            # 2) --allow-monolith 显式关闭自动微片化
            _, mono_plan = self.capture(DISPATCH.cmd_plan, self.args(
                'plan', '--caller', 'antigravity', '--engine', 'codex:gpt-6.2-sol',
                '--kind', 'review', '--allow-monolith', '--target', str(repo),
                '--files', 'monolith.py', '--plan-dir', str(self.plan_dir),
            ))
            self.assertEqual(len(mono_plan['streams']), 1)
            self.assertEqual(mono_plan['streams'][0]['stream_id'], 'S1')

            # 3) batch 逐片 SHA-256 检查点原子落盘与重跑零 Token 跳过（源文件修改后自动失效）
            tid = ticket['ticket_id']
            self.capture(DISPATCH.cmd_plan, self.args(
                'plan', '--caller', 'antigravity', '--session-id', 'sess-shard',
                '--plan-dir', str(self.plan_dir), '--approve-ticket', tid,
            ))
            called_sids: list[str] = []
            fail_last_once = {'active': True}
            last_sid = ticket['streams'][-1]['stream_id']

            def fake_shard_invoke(spec_name, work_dir, prompt_text, *a, receipt=None, stream_id='S1', **kw):
                called_sids.append(stream_id)
                if receipt is not None:
                    receipt['invocation_started'] = True
                if fail_last_once['active'] and stream_id == last_sid:
                    raise CONFIG.HarnessError('尾片首次超时', 'timeout')
                return {
                    'summary': f'{stream_id} ok',
                    'content': '已核查本微片行段',
                    'evidence': ['monolith.py:1'],
                    'unverified': [],
                }

            with mock.patch.object(DISPATCH, 'invoke_engine', side_effect=fake_shard_invoke):
                rc_b1, rep_b1 = self.capture(DISPATCH.cmd_batch, self.args(
                    'batch', '--caller', 'antigravity', '--session-id', 'sess-shard',
                    '--plan-dir', str(self.plan_dir), '--ticket', tid,
                ))
                self.assertNotEqual(rc_b1, 0)
                self.assertEqual(rep_b1['delivery_outcome'], 'partial')

                # 第二次重跑：前序成功微片直接命中 ticket 作用域 SHA-256 检查点零调用跳过，仅调尾片！
                called_sids.clear()
                fail_last_once['active'] = False
                rc_b2, rep_b2 = self.capture(DISPATCH.cmd_batch, self.args(
                    'batch', '--caller', 'antigravity', '--session-id', 'sess-shard',
                    '--plan-dir', str(self.plan_dir), '--ticket', tid,
                ))
                self.assertEqual(rc_b2, 0, rep_b2)
                self.assertEqual(called_sids, [last_sid])
                reused_flags = [
                    s.get('checkpoint_resumed') or s.get('invocation', {}).get('checkpoint_resumed')
                    for s in rep_b2['streams'][:-1]
                ]
                self.assertTrue(all(reused_flags))

            # 修改源文件字节后，对应微片 SHA-256 检查点立即失效
            first_stream = ticket['streams'][0]
            ckpt_file = self.plan_dir / 'checkpoints' / tid / f"{first_stream['stream_id']}.json"
            self.assertTrue(ckpt_file.is_file())
            saved_ckpt = json.loads(ckpt_file.read_text(encoding='utf-8'))
            self.assertIsNotNone(
                DISPATCH._load_shard_checkpoint(ckpt_file, saved_ckpt['input_sha256'], saved_ckpt['spec_sig']),
            )
            mono_py.write_text(mono_py.read_text(encoding='utf-8') + '# modified\n', encoding='utf-8')
            new_key = DISPATCH._compute_shard_checkpoint_key(
                repo, ['monolith.py'], first_stream['file_line_ranges'], {'engine': first_stream['engine']},
            )
            self.assertIsNotNone(new_key)
            new_hashes, new_sig = new_key
            self.assertNotEqual(new_hashes, saved_ckpt['input_sha256'])
            self.assertIsNone(DISPATCH._load_shard_checkpoint(ckpt_file, new_hashes, new_sig))

        # 4) read-plan --emit-native-workflow --workflow-mode heterogeneous-boost 双阶段脚本导出 + status_guard AST 校验
        # 导出脚本的 cross-check 命令须指向与当前加载的 status_guard 同源的可信技能根（仓内模板或安装态插件目录）。
        loaded_harness = Path(STATUS_GUARD.HOOKS_DIR).parent / 'skills' / 'cae-harness' / 'scripts' / 'cae_harness.py'
        trusted_harness = loaded_harness if loaded_harness.is_file() else SCRIPTS_DIR / 'cae_harness.py'
        (repo / '.cae').mkdir(exist_ok=True)
        wf_p1 = repo / '.cae' / 'boost_p1.py'
        wf_p2 = repo / '.cae' / 'boost_p2.py'
        ext_rcpt = self.root / 'codex_ext_receipt.json'
        ext_rcpt.write_text(json.dumps({
            'status': 'ok',
            'streams': [{
                'stream_id': 'B1',
                'status': 'ok',
                'result': {
                    'summary': 'Codex 深究完成',
                    'read_files': ['monolith.py'],
                    'unread_files': [],
                    'findings': [{
                        'file': 'monolith.py', 'line_start': 1, 'line_end': 5,
                        'severity': 'high', 'category': 'flux',
                        'description': 'Codex 确认通量分支缺陷', 'evidence': 'def solver_block_0(u):',
                    }],
                },
            }],
        }) + '\n', encoding='utf-8')
        with mock.patch.object(READ_PLAN, 'probe_backends', return_value=engines), \
             mock.patch.object(READ_PLAN, '_headless_tunables', return_value={'default_shard_tokens': 20000}), \
             mock.patch.object(READ_PLAN, '__file__', str(trusted_harness.parent / '_harness' / 'read_plan.py')):
            rc1, out1 = self.capture(READ_PLAN.cmd_read_plan, self.args(
                'read-plan', '--caller', 'antigravity', '--target', str(repo),
                '--plan-dir', str(self.plan_dir), '--workflow-mode', 'heterogeneous-boost',
                '--emit-native-workflow', str(wf_p1),
            ))
            rc2, out2 = self.capture(READ_PLAN.cmd_read_plan, self.args(
                'read-plan', '--caller', 'antigravity', '--target', str(repo),
                '--plan-dir', str(self.plan_dir), '--workflow-mode', 'heterogeneous-boost',
                '--external-receipt', str(ext_rcpt), '--emit-native-workflow', str(wf_p2),
            ))
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(out1['workflow_mode'], 'heterogeneous-boost')
        self.assertEqual(out2['workflow_mode'], 'heterogeneous-boost')

        norm_repo = STATUS_GUARD._normalize_cross_env_lexical(str(repo), from_shell=False)
        res_repo = STATUS_GUARD._normalize_cross_env_lexical(str(repo.resolve()), from_shell=False)
        for wf_file in (wf_p1, wf_p2):
            hit = STATUS_GUARD._detect_workflow_external_mutation(
                {'Cwd': str(repo), 'ScriptPath': str(wf_file)},
                str(repo), str(repo), [], [norm_repo], [res_repo], True,
            )
            self.assertIsNone(hit, f'{wf_file.name} must pass status_guard AST check cleanly, got {hit}')
        # 反例：通过 Args 传入项目外非临时 checkpoint_dir 时必须被 status_guard 静态拦截
        outside_ckpt = self.root.parent / 'unauthorized_outside_ckpt_dir'
        bad_arg_hit = STATUS_GUARD._detect_workflow_external_mutation(
            {'Cwd': str(repo), 'ScriptPath': str(wf_p1), 'Args': {'checkpoint_dir': str(outside_ckpt)}},
            str(repo), str(repo), [], [norm_repo], [res_repo], True,
        )
        self.assertIsNotNone(bad_arg_hit)

        # 验证 status_guard 对只读 manage_task(Action="status" / "list") 无 Input 参数零误拦，而动态 send_input 仍拦截
        ro_mt_code = (
            'await call_tool("manage_task", Action="list")\n'
            'await call_tool("manage_task", Action="status", TaskId="t-1")\n'
        )
        self.assertIsNone(STATUS_GUARD._detect_workflow_external_mutation(
            {'Cwd': str(repo), 'Script': ro_mt_code},
            str(repo), str(repo), [], [norm_repo], [res_repo], True,
        ))
        dyn_mt_code = 'await call_tool("manage_task", Action="send_input", TaskId="t-1", Input=dyn_cmd)\n'
        dyn_hit = STATUS_GUARD._detect_workflow_external_mutation(
            {'Cwd': str(repo), 'Script': dyn_mt_code},
            str(repo), str(repo), [], [norm_repo], [res_repo], True,
        )
        self.assertIsNotNone(dyn_hit)

        # 实跑 Phase 1 与 Phase 2/3 生成脚本：核验 boost_external_spec.json 产出、检查点零重跑与 Phase 3 对抗复核
        boost_ckpts = self.root / 'boost-ckpts'
        p1_src = wf_p1.read_text(encoding='utf-8')
        p2_src = wf_p2.read_text(encoding='utf-8')

        async def _run_boost_script(src: str, extra_tools: bool):
            agent_roles: list[str] = []
            tool_calls: list[tuple[str, dict]] = []
            buf = io.StringIO()

            async def fake_agent(*, prompt, schema, role, type_name, model):
                agent_roles.append(role)
                if role.startswith('Verify #'):
                    return {
                        'summary': '原文行号与缺陷成立',
                        'read_files': ['monolith.py'],
                        'unread_files': [],
                        'findings': [{
                            'file': 'monolith.py', 'line_start': 1, 'line_end': 5,
                            'severity': 'high', 'category': 'flux',
                            'description': '经对抗复核确认成立', 'evidence': 'def solver_block_0(u):',
                        }],
                    }
                return {
                    'summary': f'{role} triaged',
                    'read_files': ['monolith.py'],
                    'unread_files': [],
                    'findings': [{
                        'file': 'monolith.py', 'line_start': 1, 'line_end': 5,
                        'severity': 'high', 'category': 'flux',
                        'description': '高危通量分支需外部深究', 'evidence': 'def solver_block_0(u):',
                    }],
                }

            async def fake_parallel(items, fn):
                return list(await asyncio.gather(*(fn(it) for it in items)))

            async def fake_call_tool(name, **kwargs):
                tool_calls.append((name, kwargs))
                return json.dumps({
                    'status': 'ok',
                    'discrepancies': [{
                        'file': 'monolith.py', 'line_start': 1, 'line_end': 5,
                        'reason': 'polarity_conflict',
                    }],
                    'merged_findings': [],
                })

            ns = {
                '__builtins__': __builtins__,
                'WORKSPACES': [str(repo)],
                'args': {'checkpoint_dir': str(boost_ckpts)},
                'phase': lambda _n: None,
                'log': lambda _m: None,
                'agent': fake_agent,
                'parallel': fake_parallel,
            }
            if extra_tools:
                ns['call_tool'] = fake_call_tool
            wrapped = 'async def __entry__():\n' + '\n'.join('    ' + ln for ln in src.splitlines()) + '\n'
            exec(compile(wrapped, '<boost_wf>', 'exec'), ns, ns)  # noqa: S102
            with contextlib.redirect_stdout(buf):
                await ns['__entry__']()
            return json.loads(buf.getvalue()), agent_roles, tool_calls

        p1_res, p1_roles, _ = asyncio.run(_run_boost_script(p1_src, False))
        self.assertEqual(p1_res['workflow_mode'], 'heterogeneous-boost')
        spec_fp = Path(p1_res['boost_external_spec_file'])
        self.assertTrue(spec_fp.is_file())
        ext_streams = json.loads(spec_fp.read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(ext_streams), 1)
        self.assertGreaterEqual(len(p1_roles), 2)

        # clean-room 导出：顶层隔离字段、CLEAN_ROOM 常量与外部深究流都必须携带净室语义
        wf_clean = repo / '.cae' / 'boost_clean.py'
        with mock.patch.object(READ_PLAN, 'probe_backends', return_value=engines), \
             mock.patch.object(READ_PLAN, '_headless_tunables', return_value={'default_shard_tokens': 20000}), \
             mock.patch.object(READ_PLAN, '__file__', str(trusted_harness.parent / '_harness' / 'read_plan.py')):
            rc_clean, _ = self.capture(READ_PLAN.cmd_read_plan, self.args(
                'read-plan', '--caller', 'antigravity', '--target', str(repo),
                '--plan-dir', str(self.plan_dir), '--clean-room',
                '--engines', 'codex:@review',
                '--workflow-mode', 'heterogeneous-boost',
                '--emit-native-workflow', str(wf_clean),
            ))
        self.assertEqual(rc_clean, 0)
        clean_src = wf_clean.read_text(encoding='utf-8')
        self.assertIn('CLEAN_ROOM = True', clean_src)
        clean_res, _, _ = asyncio.run(_run_boost_script(clean_src, False))
        clean_spec = json.loads(Path(clean_res['boost_external_spec_file']).read_text(encoding='utf-8'))
        self.assertTrue(clean_spec)
        self.assertTrue(all(stream.get('clean_room') is True for stream in clean_spec), clean_spec)

        p2_res, p2_roles, p2_tools = asyncio.run(_run_boost_script(p2_src, True))
        self.assertTrue(p2_res.get('r6_host_verification_required'))
        # Phase 1 全量命中检查点零重跑，仅运行 Phase 3 对抗复核代理！
        self.assertTrue(p2_roles and all(r.startswith('Verify #') for r in p2_roles), p2_roles)
        self.assertEqual(len(p2_tools), 1)
        self.assertEqual(p2_tools[0][0], 'run_command')
        self.assertGreaterEqual(len(p2_res.get('adversarial_verifications', [])), 1)


class HooksFirstSecondAnchorsAndTeamworkSwarmSynergyTests(_V51BaseTestCase):
    def test_first_second_idempotent_project_anchors_across_antigravity_codex_and_claude(self):
        plugin_data = self.root / 'plugin_data'
        codex_state = self.root / 'codex_state'
        claude_state = self.root / 'claude_state'
        ws = self.root / 'cfd_project'
        (ws / '.cae').mkdir(parents=True)
        anchor_text = '1. 核心总纲：严格动能守恒\n2. 已否决路线：显式人工黏性\n3. 现役批次：B20261208\n'
        (ws / '.cae' / 'project_anchors.md').write_text(anchor_text, encoding='utf-8')

        hook_env = {
            **_clean_test_env(self.root),
            'HOME': str(self.root),
            'USERPROFILE': str(self.root),
            'PLUGIN_DATA': str(plugin_data),
            'USER_GUARD_DISABLE_TICKET_GATE': '1',
        }
        with patch_environ(hook_env, clear=True):
            # 1) Antigravity 主会话 startup 首秒单次幂等注入 + 第二次零重复注入
            cid_main = str(uuid.UUID(int=101))
            p_start = {
                'conversationId': cid_main,
                'source': 'startup',
                'cwd': str(ws),
                'workspacePaths': [str(ws)],
            }
            r_ag1 = SESSION_CONTEXT_LOADER.handle_session_start(p_start)
            self.assertEqual(len(r_ag1['injectSteps']), 1)
            self.assertIn('B20261208', r_ag1['injectSteps'][0]['systemMessage']['systemMessage'])
            r_ag2 = SESSION_CONTEXT_LOADER.handle_pre_invocation({**p_start, 'source': ''})
            self.assertEqual(r_ag2, {'injectSteps': []})

            # 2) Antigravity 无 USER_INPUT 空白上下文子代理（如 /swarm 或 invoke_subagent Worker）首秒注入
            cid_sub = str(uuid.UUID(int=102))
            sub_tr = self.root / 'brain' / cid_sub / '.system_generated' / 'logs' / 'transcript.jsonl'
            sub_tr.parent.mkdir(parents=True, exist_ok=True)
            sub_tr.write_text(
                json.dumps({'step_index': 0, 'source': 'SYSTEM', 'type': 'SYSTEM_MESSAGE', 'content': 'Worker brief'}) + '\n',
                encoding='utf-8',
            )
            p_sub = {
                'conversationId': cid_sub,
                'transcriptPath': str(sub_tr),
                'cwd': str(ws / 'src'),
                'workspacePaths': [str(ws)],
            }
            (ws / 'src').mkdir(exist_ok=True)
            r_sub1 = SESSION_CONTEXT_LOADER.handle_pre_invocation(p_sub)
            self.assertEqual(len(r_sub1['injectSteps']), 1)
            self.assertIn('严格动能守恒', r_sub1['injectSteps'][0]['systemMessage']['systemMessage'])
            r_sub2 = SESSION_CONTEXT_LOADER.handle_pre_invocation(p_sub)
            self.assertEqual(r_sub2, {'injectSteps': []})

            # 3) CAE_HARNESS_DEPTH=1 净室/外部无头调用严守零注入
            with patch_environ({'CAE_HARNESS_DEPTH': '1'}):
                cid_cr = str(uuid.UUID(int=103))
                self.assertEqual(
                    SESSION_CONTEXT_LOADER.handle_session_start({**p_start, 'conversationId': cid_cr}),
                    {'injectSteps': []},
                )
                self.assertEqual(
                    UGUARD_HOOK.dispatch_hook_event(
                        'codex', 'UserPromptSubmit',
                        {'session_id': 'codex-cr-sess-01', 'cwd': str(ws)},
                        state_dir_str=str(codex_state), handoff_mode='off',
                    ),
                    {},
                )

            # 4) Codex 与 Claude 首轮 UserPromptSubmit（无 transcript_path 且 handoff_mode="off"，含真实全新子进程冷启动校验）
            codex_payload = {'session_id': 'codex-first-turn-01', 'cwd': str(ws)}
            proc_cx = subprocess.run(
                [
                    sys.executable, '-B', '-X', 'utf8',
                    str(HOOKS_DIR / 'uguard_hook.py'),
                    '--client', 'codex', '--event', 'UserPromptSubmit',
                    '--state-dir', str(codex_state), '--handoff-mode', 'off',
                ],
                input=json.dumps(codex_payload),
                env=hook_env,
                capture_output=True,
                text=True,
                encoding='utf-8',
                timeout=15,
                check=True,
            )
            cx_out1 = json.loads(proc_cx.stdout)
            self.assertIn('B20261208', cx_out1['hookSpecificOutput']['additionalContext'])
            cx_out2 = UGUARD_HOOK.dispatch_hook_event(
                'codex', 'UserPromptSubmit', codex_payload,
                state_dir_str=str(codex_state), handoff_mode='off',
            )
            self.assertEqual(cx_out2, {})

            claude_payload = {'session_id': 'claude-first-turn-01', 'cwd': str(ws)}
            cl_out1 = UGUARD_HOOK.dispatch_hook_event(
                'claude', 'UserPromptSubmit', claude_payload,
                state_dir_str=str(claude_state), handoff_mode='off',
            )
            self.assertIn('严格动能守恒', cl_out1['hookSpecificOutput']['additionalContext'])
            cl_out2 = UGUARD_HOOK.dispatch_hook_event(
                'claude', 'UserPromptSubmit', claude_payload,
                state_dir_str=str(claude_state), handoff_mode='off',
            )
            self.assertEqual(cl_out2, {})

    def test_teamwork_protected_binding_anchor_inheritance_cwd_lease_and_swarm_handoff(self):
        plugin_data = self.root / 'plugin_data'
        ws = self.root / 'navier_stokes_proj'
        (ws / '.cae').mkdir(parents=True)
        (ws / '.cae' / 'project_anchors.md').write_text('1. NS 总纲\n2. 禁路\n3. 批次 NS-01\n', encoding='utf-8')
        tw_root = self.root / 'teamwork_projects'
        tw_bound = tw_root / 'navier_stokes_proj'
        tw_sibling = tw_root / 'other_secret_proj'
        tw_bound.mkdir(parents=True)
        tw_sibling.mkdir(parents=True)

        hook_env = {
            **_clean_test_env(self.root),
            'HOME': str(self.root),
            'USERPROFILE': str(self.root),
            'PLUGIN_DATA': str(plugin_data),
            'USER_GUARD_DISABLE_TICKET_GATE': '1',
        }
        with patch_environ(hook_env, clear=True):
            # 1) 父会话真实人类 USER_INPUT 敲击 /teamwork -> 自动登记单一 ~/teamwork_projects/navier_stokes_proj 绑定并放行
            parent_cid = str(uuid.UUID(int=104))
            parent_tr = self.root / 'brain' / parent_cid / '.system_generated' / 'logs' / 'transcript.jsonl'
            parent_tr.parent.mkdir(parents=True, exist_ok=True)
            parent_tr.write_text(
                json.dumps({
                    'step_index': 0, 'source': 'USER', 'type': 'USER_INPUT',
                    'user_input': {'items': [{'text': '/teamwork 重构通量求解器'}]},
                }) + '\n',
                encoding='utf-8',
            )
            parent_write = STATUS_GUARD.handle_pre_tool_use({
                'conversationId': parent_cid,
                'transcriptPath': str(parent_tr),
                'cwd': str(ws),
                'workspacePaths': [str(ws)],
                'toolCall': {'name': 'write_file', 'args': {'Path': str(tw_bound / 'milestone1.md'), 'Content': 'ok'}},
            })
            self.assertEqual(parent_write.get('decision'), 'allow', parent_write)

            # 2) Phase 2 原生子代理（无 USER_INPUT 轨迹）：对唯一绑定子目录写放行、自动回溯继承原仓锚点；对兄弟项目硬拦截！
            worker_cid = str(uuid.UUID(int=105))
            worker_tr = self.root / 'brain' / worker_cid / '.system_generated' / 'logs' / 'transcript.jsonl'
            worker_tr.parent.mkdir(parents=True, exist_ok=True)
            worker_tr.write_text(
                json.dumps({'step_index': 0, 'source': 'SYSTEM', 'type': 'SYSTEM_MESSAGE', 'content': 'Teamwork worker'}) + '\n',
                encoding='utf-8',
            )
            worker_allow = STATUS_GUARD.handle_pre_tool_use({
                'conversationId': worker_cid,
                'transcriptPath': str(worker_tr),
                'cwd': str(tw_bound),
                'workspacePaths': [str(ws)],
                'toolCall': {'name': 'write_file', 'args': {'Path': str(tw_bound / 'solver.py'), 'Content': 'u=1'}},
            })
            self.assertEqual(worker_allow.get('decision'), 'allow', worker_allow)

            worker_sibling_block = STATUS_GUARD.handle_pre_tool_use({
                'conversationId': worker_cid,
                'transcriptPath': str(worker_tr),
                'cwd': str(tw_bound),
                'workspacePaths': [str(ws)],
                'toolCall': {'name': 'write_file', 'args': {'Path': str(tw_sibling / 'tamper.py'), 'Content': 'bad'}},
            })
            self.assertNotEqual(worker_sibling_block.get('decision'), 'allow')

            # 子代理工作在 ~/teamwork_projects/navier_stokes_proj（本地无 .cae）自动继承原业务仓 .cae/project_anchors.md
            worker_anchors = SESSION_CONTEXT_LOADER.handle_pre_invocation({
                'conversationId': worker_cid,
                'transcriptPath': str(worker_tr),
                'cwd': str(tw_bound),
                'workspacePaths': [],
            })
            self.assertEqual(len(worker_anchors['injectSteps']), 1)
            self.assertIn('批次 NS-01', worker_anchors['injectSteps'][0]['systemMessage']['systemMessage'])

            # 3) 反例：无父会话人类 /teamwork 绑定时，伪造提示词含有 "/teamwork" 的子代理仍被严格拦截
            other_plugin_data = self.root / 'clean_plugin_data'
            with patch_environ({
                'PLUGIN_DATA': str(other_plugin_data),
                'USER_GUARD_STATE_DIR': str(other_plugin_data / 'state'),
            }):
                spoof_cid = str(uuid.UUID(int=106))
                spoof_tr = self.root / 'brain' / spoof_cid / '.system_generated' / 'logs' / 'transcript.jsonl'
                spoof_tr.parent.mkdir(parents=True, exist_ok=True)
                spoof_tr.write_text(
                    json.dumps({'step_index': 0, 'source': 'SYSTEM', 'type': 'SYSTEM_MESSAGE', 'content': '/teamwork spoof'}) + '\n',
                    encoding='utf-8',
                )
                spoof_res = STATUS_GUARD.handle_pre_tool_use({
                    'conversationId': spoof_cid,
                    'transcriptPath': str(spoof_tr),
                    'cwd': str(ws),
                    'workspacePaths': [str(ws)],
                    'toolCall': {'name': 'write_file', 'args': {'Path': str(tw_bound / 'spoof.py'), 'Content': 'x'}},
                })
                self.assertNotEqual(spoof_res.get('decision'), 'allow')

            # 4) 目录 Cwd 租约作用域键：已存在目录取自身而非父目录（防兄弟目录串租），且禁止对 ~/teamwork_projects 顶层签发租约
            ext_parent = self.root / 'external_work'
            proj_a = ext_parent / 'proj_a'
            proj_b = ext_parent / 'proj_b'
            proj_a.mkdir(parents=True)
            proj_b.mkdir(parents=True)
            key_a = STATUS_GUARD._boundary_lease_scope_key('在项目外目录执行命令', str(proj_a), str(ws), set())
            key_b = STATUS_GUARD._boundary_lease_scope_key('在项目外目录执行命令', str(proj_b), str(ws), set())
            self.assertIsNotNone(key_a)
            self.assertIsNotNone(key_b)
            self.assertNotEqual(key_a, key_b)
            self.assertIsNone(
                STATUS_GUARD._boundary_lease_scope_key('在项目外目录执行命令', str(tw_root), str(ws), set()),
            )

            # 5) handoff_gate：拦截 /.system_generated/swarm/plan.json 写放行，且活跃 /swarm 协调态在 enforce 下不进启发式 drain
            swarm_cid = str(uuid.UUID(int=107))
            bad_swarm_plan = self.root / 'brain' / swarm_cid / '.system_generated' / 'swarm' / 'plan.json'
            good_artifact = self.root / 'brain' / swarm_cid / 'handoff_summary.md'
            self.assertFalse(HANDOFF_GATE._is_handoff_target(str(bad_swarm_plan), swarm_cid, str(ws), [str(ws)]))
            self.assertTrue(HANDOFF_GATE._is_handoff_target(str(good_artifact), swarm_cid, str(ws), [str(ws)]))

            gate_state = HANDOFF_GATE.default_gate_state(swarm_cid)
            tel_active_swarm = {
                'cpCount': 4,
                'recentAvgInterval': 18.0,
                'transcriptBytes': 900_000,
                'fullTranscriptBytes': 900_000,
                'mediaStepCount': 0,
                'imageCallCount': 0,
                'imageAttemptCount': 0,
                'imageResultCount': 0,
                'totalImageBytes': 0,
                'latestStep': 220,
                'latestContextTokens': 100_000,
                'isGoalActive': False,
                'isNativeOrchestratorActive': True,
                'hostBannerStep': -1,
            }
            with mock.patch.object(HANDOFF_GATE, 'DEFAULT_AGY_HANDOFF_MODE', 'enforce'):
                HANDOFF_GATE._refresh_phase_from_telemetry(
                    gate_state, tel_active_swarm, '/swarm 并行核查', swarm_cid,
                    decrement_invocation=False,
                )
            self.assertEqual(gate_state['phase'], 'advisory')
            self.assertTrue(gate_state['isNativeOrchestratorActive'])


class PaperCompactSchemaDiffConservationAndFleetDualCoreTests(_V51BaseTestCase):
    def test_paper_compact_schema_maxlength_followup_inheritance_and_tex_conservation_gate(self):
        # 1) _validate_schema maxLength 硬校验与根键兼容
        valid_compact = {
            'summary': '发现 1 处离散守恒条件缺失',
            'findings': [{
                'file': 'paper.tex',
                'line_start': 12,
                'line_end': 14,
                'severity': 'high',
                'category': 'conservation_or_order_claim',
                'description': '定理 1 未声明周期边界条件，分部积分边界项无法消去。',
                'evidence': 'L12: \\int_\\Omega u_t dx = 0',
            }],
            'read_files': ['paper.tex'],
            'unread_files': [],
        }
        ENGINES._validate_schema(valid_compact, CONFIG.PAPER_COMPACT_AUDIT_SCHEMA)
        self.assertEqual(
            set(CONFIG.PAPER_COMPACT_AUDIT_SCHEMA['required']),
            {'summary', 'findings', 'read_files', 'unread_files'},
        )

        for bad_mut in (
            {**valid_compact, 'summary': '长' * 245},
            {**valid_compact, 'findings': [{**valid_compact['findings'][0], 'description': '代写散文' * 45}]},
            {**valid_compact, 'findings': [{**valid_compact['findings'][0], 'evidence': 'x' * 205}]},
            {**valid_compact, 'findings': [{**valid_compact['findings'][0], 'category': 'rewrite_suggestion'}]},
        ):
            with self.subTest(bad_mut=bad_mut), self.assertRaises(CONFIG.OutputParseError):
                ENGINES._validate_schema(bad_mut, CONFIG.PAPER_COMPACT_AUDIT_SCHEMA)

        # 2) task --kind review 针对 .tex 默认启用紧凑 Schema（含无原生 --json-schema 的 dsh），且 followup 自动继承
        paper_ws = self.root / 'paper-ws'
        paper_ws.mkdir()
        tex_fp = paper_ws / 'manuscript.tex'
        tex_fp.write_text('\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n', encoding='utf-8')
        engines = self.four_backends()

        seen_schemas: list[dict] = []

        def fake_tex_invoke(spec_name, work_dir, prompt_text, bk, schema, *a, receipt=None, **kw):
            seen_schemas.append(schema)
            self.assertIn('[论文防文风污染紧凑回执契约]', prompt_text)
            if receipt is not None:
                receipt['invocation_started'] = True
                receipt['provider_session_id'] = 'sid-tex-01'
                receipt['resumable'] = True
            return dict(valid_compact, findings=[], read_files=['manuscript.tex'])

        rcpt_out = self.root / 'tex_task_rcpt.json'
        with mock.patch.object(DISPATCH, '_args_backends', return_value=engines), \
             mock.patch.object(DISPATCH, '_prepare_execution', return_value=None), \
             mock.patch.object(DISPATCH, 'invoke_engine', side_effect=fake_tex_invoke):
            rc_t, rep_t = self.capture(DISPATCH.cmd_task, self.args(
                'task', '--caller', 'antigravity', '--kind', 'review',
                '--engine', 'dsh:deepseek-chat', '--target', str(tex_fp),
                '--plan-dir', str(self.plan_dir), '--output', str(rcpt_out), '--task', '审阅手稿',
            ))
            self.assertEqual(rc_t, 0, rep_t)
            self.assertIs(seen_schemas[-1], CONFIG.PAPER_COMPACT_TASK_SCHEMA)
            self.assertTrue(rep_t['compact_findings'])
            self.assertTrue(rep_t['invocation']['compact_findings'])

            rc_fu, rep_fu = self.capture(DISPATCH.cmd_followup, self.args(
                'followup', '--caller', 'antigravity', '--receipt', str(rcpt_out),
                '--plan-dir', str(self.plan_dir), '--task', '核查第 2 节',
            ))
            self.assertEqual(rc_fu, 0, rep_fu)
            self.assertIs(seen_schemas[-1], CONFIG.PAPER_COMPACT_TASK_SCHEMA)



class TestScientificDelivery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch_environ(_clean_test_env(self.root), clear=True))

    args = _V51BaseTestCase.args
    capture = _V51BaseTestCase.capture

    def test_proofs_signs_exponents_and_theorem_premises(self):
        from _harness import grounding as GROUNDING
        # 3) grounding.py：同行空证明块 \begin{theorem}x\end{theorem}\begin{proof}\end{proof} 零漏检
        empty_proof_ws = self.root / 'empty-proof-ws'
        empty_proof_ws.mkdir()
        ep_tex = empty_proof_ws / 'inline_empty.tex'
        ep_tex.write_text(
            '\\documentclass{article}\n\\begin{document}\n'
            '\\begin{theorem}$u > 0$\\end{theorem}\\begin{proof}\\end{proof}\n'
            '\\end{document}\n',
            encoding='utf-8',
        )
        rc_ep, rep_ep = self.capture(GROUNDING.cmd_check_grounding, self.args(
            'check-grounding', '--target', str(ep_tex), '--root', str(empty_proof_ws),
            '--mode', 'paper', '--doc-hygiene', '--strict',
        ))
        self.assertNotEqual(rc_ep, 0)
        self.assertTrue(any(f['category'] == 'empty_formal_environment' for f in rep_ep['findings']), rep_ep)

        # 4) check-grounding --before / --diff-ref --strict 科学数值与定理环境守恒硬门禁
        diff_repo = self.root / 'tex-diff-repo'
        diff_repo.mkdir()
        (diff_repo / 'data.csv').write_text('err,rate\n1.23e-4,2.05\n-0.75,5.0e-3\n', encoding='utf-8')
        main_tex = diff_repo / 'paper.tex'
        before_tex_content = (
            '\\documentclass{article}\n'
            '\\newtheorem{prop}{Proposition}\n'
            '\\begin{document}\n'
            '% comment number 9999 should be ignored\n'
            '\\vspace{12pt}\n'
            'Error is $1.23\\times 10^{-4}$ with order $2.05$, flux $-0.75$, and viscosity \\num{5.0e-3} in \\ref{eq:1}.\n'
            '\\begin{prop}\\label{p:1}For $\\Delta t \\le 0.5$, energy $E \\le 1.0$.\\end{prop}\n'
            '\\begin{proof}By summation by parts, $E \\le 1.0$.\\end{proof}\n'
            '\\end{document}\n'
        )
        main_tex.write_text(before_tex_content, encoding='utf-8')
        _init_git_repo(diff_repo)

        # 4a) 正例：等价科学记数改写（1.23\times 10^{-4} -> 1.23e-4）、修改注释数字、版式 pt 与 \ref 标签 -> 完全守恒通过！
        conserved_tex = (
            '\\documentclass{article}\n'
            '\\newtheorem{prop}{Proposition}\n'
            '\\begin{document}\n'
            '% updated comment 1111\n'
            '\\vspace{8pt}\n'
            'The measured error equals $1.23\\mathrm{e}{-4}$? No: $1.23e-4$ at rate $2.05$, flux $-0.75$, and $5.0\\times 10^{-3}$ (see \\ref{eq:9}).\n'
            '\\begin{prop}\\label{p:1}Whenever $\\Delta t \\le 0.5$, discrete energy satisfies $E \\le 1.0$.\\end{prop}\n'
            '\\begin{proof}Using discrete integration by parts gives $E \\le 1.0$.\\end{proof}\n'
            '\\end{document}\n'
        ).replace('$1.23\\mathrm{e}{-4}$? No: ', '')
        main_tex.write_text(conserved_tex, encoding='utf-8')
        rc_ok, rep_ok = self.capture(GROUNDING.cmd_check_grounding, self.args(
            'check-grounding', '--target', str(main_tex), '--root', str(diff_repo),
            '--diff-ref', 'HEAD', '--strict',
        ))
        self.assertEqual(rc_ok, 0, rep_ok)
        self.assertTrue(rep_ok['conservation_diff'][0]['numbers_conserved'])
        self.assertTrue(rep_ok['conservation_diff'][0]['theorems_conserved'])

        # 4b) 反例 1：正负号翻转（-0.75 -> +0.75）硬阻断
        main_tex.write_text(conserved_tex.replace('-0.75', '+0.75'), encoding='utf-8')
        rc_sf, rep_sf = self.capture(GROUNDING.cmd_check_grounding, self.args(
            'check-grounding', '--target', str(main_tex), '--root', str(diff_repo),
            '--diff-ref', 'HEAD', '--strict',
        ))
        self.assertNotEqual(rc_sf, 0)
        self.assertTrue(any(f['category'] == 'scientific_number_sign_flip' for f in rep_sf['findings']), rep_sf)

        # 4c) 反例 2：数量级指数篡改（1.23e-4 -> 1.23e-3）硬阻断
        main_tex.write_text(conserved_tex.replace('1.23e-4', '1.23e-3'), encoding='utf-8')
        rc_es, rep_es = self.capture(GROUNDING.cmd_check_grounding, self.args(
            'check-grounding', '--target', str(main_tex), '--root', str(diff_repo),
            '--diff-ref', 'HEAD', '--strict',
        ))
        self.assertNotEqual(rc_es, 0)
        self.assertTrue(any(f['category'] == 'scientific_number_exponent_shift' for f in rep_es['findings']), rep_es)

        # 4d) 反例 3：自定义定理 \newtheorem{prop} 前提公式篡改硬阻断，传 --allow-diff-updates 显式放行
        main_tex.write_text(conserved_tex.replace('\\Delta t \\le 0.5', '\\Delta t < 0.5'), encoding='utf-8')
        rc_td, rep_td = self.capture(GROUNDING.cmd_check_grounding, self.args(
            'check-grounding', '--target', str(main_tex), '--root', str(diff_repo),
            '--diff-ref', 'HEAD', '--strict',
        ))
        self.assertNotEqual(rc_td, 0)
        self.assertTrue(any(f['category'] == 'theorem_conservation_drift' for f in rep_td['findings']), rep_td)

        rc_allow, rep_allow = self.capture(GROUNDING.cmd_check_grounding, self.args(
            'check-grounding', '--target', str(main_tex), '--root', str(diff_repo),
            '--diff-ref', 'HEAD', '--strict', '--allow-diff-updates',
        ))
        self.assertEqual(rc_allow, 0, rep_allow)
        self.assertFalse(rep_allow['conservation_diff'][0]['theorems_conserved'])


    def test_theorem_prose_quantifiers_follow_binders_and_order(self):
        repo = self.root / 'quantified-paper'
        repo.mkdir()
        previous, current = repo / 'previous.tex', repo / 'paper.tex'
        template = (
            '\\begin{document}\n\\begin{theorem}\\label{thm:flux}\n'
            '%s\n\\end{theorem}\n'
            '\\begin{proof}The result follows by substitution.\\end{proof}\n\\end{document}\n'
        )
        def compare(before_doc, after_doc, *flags):
            previous.write_text(before_doc, encoding='utf-8')
            current.write_text(after_doc, encoding='utf-8')
            cli = subprocess.run(
                [sys.executable, '-B', '-X', 'utf8', str(SCRIPTS_DIR / 'cae_harness.py'),
                 'check-grounding', '--target', str(current), '--root', str(repo),
                 '--before', str(previous), '--strict', '--mode', 'paper', *flags],
                capture_output=True, text=True, encoding='utf-8', timeout=30,
            )
            report = json.loads(cli.stdout)
            return cli.returncode, report['conservation_diff'][0], report['findings']

        for before, after, conserved in [
            ('For every $x$, $P(x)$ holds.', 'There exists $x$ such that $P(x)$ holds.', False),
            ('For all $x$, $P(x)$ holds.', 'For some $x$, $P(x)$ holds.', False),
            ('任意 $x$ 均满足 $P(x)$。', '至少有一个 $x$ 满足 $P(x)$。', False),
            ('对每个 $x$，$P(x)$ 成立。', '存在 $x$ 使 $P(x)$ 成立。', False),
            ('There exists $x$ such that $P(x)$.', 'There does not exist $x$ such that $P(x)$.', False),
            ('存在 $x$ 使 $P(x)$ 成立。', '不存在 $x$ 使 $P(x)$ 成立。', False),
            ('对任意 $x$，$P(x)$ 成立。', '几乎处处 $x$ 满足 $P(x)$。', False),
            ('For every $x$, $P(x)$ holds.', 'For almost every $x$, $P(x)$ holds.', False),
            ('For every $x$, $P(x)$ holds.', 'Not for every $x$ does $P(x)$ hold.', False),
            ('并非对任意 $x$，$P(x)$ 成立。', '不是所有 $x$ 都满足 $P(x)$。', True),
            ('There exists a unique $x$ satisfying $P(x)$.', 'There exists $x$ satisfying $P(x)$.', False),
            ('For every x there exists y such that $P(x,y)$.',
             'For every y there exists x such that $P(x,y)$.', False),
            ('For every $x$ there exists $y$ such that $P(x,y)$.',
             'There exists $x$ such that for every $y$, $P(x,y)$.', False),
            ('For all $x$, fix $y$ so that $P(x,y)$.',
             'Fix $x$; for all $y$, $P(x,y)$ holds.', False),
            ('For every $x$ there exists $y$ such that $P(x,y)$.',
             'For all $x$, at least one $y$ satisfies $P(x,y)$.', True),
            ('对于每一个 $x$，存在一个 $y$ 使 $P(x,y)$ 成立。',
             '对任意 $x$，至少存在一个 $y$ 满足 $P(x,y)$。', True),
            ('For every x the flux is bounded.', 'For all x the flux is bounded.', True),
            ('There exists $x$ satisfying $P(x)$.', 'Some $x$ satisfies $P(x)$.', True),
            ('There exists a $v$ satisfying $P(v)$.', 'There is a $v$ satisfying $P(v)$.', True),
            ('We collect all terms in $E$ and explain the estimate in some detail.',
             'Collecting the terms in $E$ gives the stated estimate.', True),
            ('If $q>0$, then $P(q)$.', 'Whenever $q>0$, $P(q)$ holds.', True),
            ('For every $x$, diameter is 12 mm.', 'For all $x$, diameter is 1.2 cm.', True),
            (r'For all $x$,\hskip 2mm $x=x$.', r'For all $x$,\hskip 3mm $x=x$.', True),
            (r'For all $x$,\hskip 2mm $L=12\,\mathrm{mm}$.',
             r'For all $x$,\hskip 3mm $L=13\,\mathrm{mm}$.', False),
            (r'For all $x$,\hskip 2mm $y=x*{2}$.',
             r'For all $x$,\hskip 3mm $y=x*{3}$.', False),
            (r'For every $x$, $L=12\,\mathrm{mm}$.', r'For all $x$, $L=1.2\,\mathrm{cm}$.', True),
            (r'For every $x$, $L=12\,\mathrm{mm}$.', r'For all $x$, $L=1.3\,\mathrm{cm}$.', False),
            (r'For every $x$, $L=12\,\mathrm{mm}$.', r'For all $x$, $L>1.2\,\mathrm{cm}$.', False),
            (r'For every $x$, $L=12\,\mathrm{mm}$.', r'For some $x$, $L=1.2\,\mathrm{cm}$.', False),
        ]:
            with self.subTest(before=before, after=after):
                rc, diff, findings = compare(template % before, template % after)
                self.assertEqual(rc, 0 if conserved else 2, findings)
                self.assertEqual(diff['theorems_conserved'], conserved, diff)
                if not conserved:
                    self.assertIn('theorem_conservation_drift', [f['category'] for f in findings])

        claim = template % 'For every $x$, $P(x)$ holds.'
        rc, diff, findings = compare(claim, claim.replace('For every', 'For some'), '--allow-diff-updates')
        self.assertEqual(rc, 0, findings)
        self.assertFalse(diff['theorems_conserved'])
        self.assertEqual(diff['theorem_drifts'][0]['kind'], 'theorem_quantifier_changed')
        revised_proof = claim.replace('The result follows by substitution.', 'For every $x$, substitute $x$.')
        self.assertNotEqual(claim, revised_proof)
        rc, diff, findings = compare(claim, revised_proof)
        self.assertEqual(rc, 0, findings)
        self.assertTrue(diff['theorems_conserved'])

    def test_fleet_state_governance_manifest_and_dual_core_axioms_static_gate(self):
        # 1) 核心清单包含根级开源治理文件，且真实冻结 cae-axioms 静态门禁子进程自检通过
        manifest_rels = FLEET_STATE._collect_core_manifest_paths(ROOT)
        for gov_doc in ('LEGAL.md', 'SECURITY.md', 'CONTRIBUTING.md', 'CODE_OF_CONDUCT.md'):
            self.assertIn(gov_doc, manifest_rels)

        real_ax_gate = FLEET_STATE._run_repo_axioms_static_gate(ROOT)
        self.assertTrue(real_ax_gate.get('ok'), real_ax_gate)

        # 2) clear --verified --readback-done 在公理静态自检失败时按退出码 2 拒绝结案，双核全过时返回 0
        mock_up = self.root / 'mock-upstream'
        (mock_up / 'template' / 'user-guard' / 'skills' / 'cae-harness').mkdir(parents=True)
        (mock_up / 'template' / 'user-guard' / 'skills' / 'cae-axioms').mkdir(parents=True)
        (mock_up / 'install.py').write_text('# installer\n', encoding='utf-8')
        (mock_up / 'template' / 'user-guard' / 'plugin.json').write_text('{"name":"user-guard","version":"5.1.0"}\n', encoding='utf-8')
        (mock_up / 'template' / 'user-guard' / 'skills' / 'cae-harness' / 'fleet_profile.json').write_text('{}\n', encoding='utf-8')
        for req_doc in ('README.md', 'AGENTS.md', 'CHANGELOG.md', 'LEGAL.md', 'SECURITY.md', 'CONTRIBUTING.md', 'CODE_OF_CONDUCT.md'):
            (mock_up / req_doc).write_text(f'# {req_doc}\n', encoding='utf-8')
        def _invoke_fleet_clear():
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = FLEET_STATE.main(['--repo', str(mock_up), 'clear', '--verified', '--readback-done'])
            return code, json.loads(buf.getvalue())

        with mock.patch.object(FLEET_STATE, '_run_repo_grounding_gate', return_value={'ok': True}), \
             mock.patch.object(FLEET_STATE, '_run_repo_axioms_static_gate', return_value={
                 'ok': False, 'failed_check': 'axiom_kernel_check_lean', 'error': 'golden hash mismatch',
             }):
            rc_fail, out_fail = _invoke_fleet_clear()
        self.assertEqual(rc_fail, 2)
        self.assertEqual(out_fail['reason'], 'axioms_static_check_failed')

        with mock.patch.object(FLEET_STATE, '_run_repo_grounding_gate', return_value={'ok': True}), \
             mock.patch.object(FLEET_STATE, '_run_repo_axioms_static_gate', return_value={'ok': True}):
            rc_pass, out_pass = _invoke_fleet_clear()
        self.assertEqual(rc_pass, 0, out_pass)
        self.assertTrue(out_pass['ok'])


if __name__ == '__main__':
    unittest.main()

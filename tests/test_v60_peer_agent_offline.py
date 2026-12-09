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


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'template' / 'user-guard' / 'skills' / 'cae-harness' / 'scripts'
PEER_AGENT_PATH = SCRIPTS_DIR / 'peer_agent.py'


def _load_peer_agent_module():
    if not PEER_AGENT_PATH.is_file():
        raise unittest.SkipTest(f"peer_agent.py 尚未在目标路径落地: {PEER_AGENT_PATH}")
    spec = importlib.util.spec_from_file_location('peer_agent', PEER_AGENT_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法为 {PEER_AGENT_PATH} 创建 module spec")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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

        with mock.patch('subprocess.Popen', side_effect=_fake_popen), \
             mock.patch('sys.stdin', buf_in), \
             mock.patch('sys.stdout', buf_out), \
             mock.patch('sys.stderr', buf_err):
            try:
                ret = self.mod.main(argv)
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
        # --no-skills 采用 -c 覆盖
        self.assertIn('-c', cmd)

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

        with mock.patch('subprocess.Popen', side_effect=_fake_popen):
            for target in ['agy', 'codex', 'claude', 'dsh']:
                captured_popen.clear()
                argv = ['--target', target, '--prompt', 'Health check probe']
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
        argv = ['--target', 'agy', '--prompt', prompt_content]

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
        argv = ['--target', 'codex']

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

            receipt_dir = work_dir / 'subagent_receipts'
            self.assertTrue(receipt_dir.is_dir(), f"回执目录未生成: {receipt_dir}")

            receipt_files = list(receipt_dir.glob('*.json'))
            self.assertTrue(len(receipt_files) >= 1, f"未找到生成的回执 json: {receipt_files}")

            receipt_file = receipt_files[0]
            file_size = receipt_file.stat().st_size
            self.assertLessEqual(file_size, 2048, f"回执文件体积超过 2 KB 刚性预算: {file_size} bytes")

            # 校验 Schema 字段
            with open(receipt_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            required_keys = ['schema_version', 'receipt_id', 'timestamp', 'target', 'exit_code', 'summary']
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

            with mock.patch('sys.platform', 'win32'), \
                 mock.patch('subprocess.Popen', side_effect=_fake_popen), \
                 mock.patch('subprocess.run', side_effect=_fake_run):
                try:
                    self.mod.main(['--target', 'agy', '--prompt', 'Interrupt test'])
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

        with mock.patch('subprocess.Popen', side_effect=_fake_popen):
            self.mod.main(['--target', 'agy', '--effort', 'xhigh', '--prompt', 'Line 1\nLine 2'])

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

        with mock.patch('subprocess.Popen', side_effect=_fake_popen):
            self.mod.main(['--target', 'dsh', '--model', 'deepseek-v4', '--effort', 'high', '--prompt', 'Check CFL'])

        self.assertEqual(patch_existed_during_popen, [True], "Popen 启动时临时 --patch 文件必须真实存在")
        self.assertFalse(os.path.exists(captured_patch_paths[0]), "执行结束后临时 --patch 文件必须清理干净")

    def test_headed_mode_does_not_pipe_or_close_stdin(self):
        """核验 --headed 有头交互模式不将 stdin 设为 PIPE 立即发 EOF 关死。"""
        captured_popen = []

        def _fake_popen(cmd, *args, **kwargs):
            proc = MockProcess(cmd, **kwargs)
            captured_popen.append((cmd, kwargs, proc))
            return proc

        with mock.patch('subprocess.Popen', side_effect=_fake_popen):
            self.mod.main(['--target', 'agy', '--headed', '--prompt', 'Interactive check'])

        cmd, kwargs, proc = captured_popen[0]
        self.assertIn('-i', cmd)
        self.assertIsNone(kwargs.get('stdin'), "有头交互模式不应强制挂载 stdin=PIPE 并关闭")
        self.assertFalse(proc.stdin_closed)


if __name__ == '__main__':
    unittest.main()

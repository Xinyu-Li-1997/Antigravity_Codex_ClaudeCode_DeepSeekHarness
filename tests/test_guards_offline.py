# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
test_guards_offline.py - 防空转门禁 (status_guard) 与防刷屏门禁 (reply_repeat_guard) 离线单元测试套件

覆盖验证：
1. status_guard 对未变化日志文件的同参重复读取精准 deny，文件更新后自动恢复 allow；
2. 【防翻页误杀】长输出文件（如 .system_generated/steps/17/output.txt 或长 .log）分段翻页读取（不同 StartLine/EndLine/ByteOffset）100% allow；
3. 【防变参检索误杀】run_command 先 grep 再 tail 同一日志（或含 powershell/bash 包装器）按命令签名区分，变参 allow、同参重复 deny；
4. 【防 manage_task 永久锁死】manage_task(Action="status") 联动 .system_generated/tasks/<TaskId>.log，日志新增输出后立即恢复 allow；
5. 【防 WSL 死锁与业务文件误伤】wsl 查看子系统内部不可达路径不锁死；普通配置 status.json / test_result.json 及插件自身状态目录绝不误拦截；
6. reply_repeat_guard 连续 3 次同质短等待回复精准 continue 拦截，且重入 continuationActive=True 时 100% allow 熔断防死循环；
7. 【防误杀真实进展】连续 3 次包含不同迭代步数/残差数值的短回复、或含等待用户指示/提问的回复绝不误拦截。
"""

import concurrent.futures
import json
import os
import re
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
def _resolve_hooks_dir(raw_env_val=None) -> Path:
    default_base = REPO_ROOT / "template" / "user-guard"
    raw_installed = (
        os.environ.get("USER_GUARD_INSTALLED_DIR", "")
        if raw_env_val is None
        else str(raw_env_val)
    ).strip()
    if raw_installed:
        cand = Path(raw_installed).expanduser()
        if (cand / "hooks").is_dir():
            return (cand / "hooks").resolve()
        if cand.is_dir() and (cand / "user_words.py").is_file():
            return cand.resolve()
    return (default_base / "hooks").resolve()


_ISOLATED_STRIP_EXACT = frozenset({
    "PLUGIN_DATA",
    "OPENAI_API_KEY",
    "DEEPSEEK_API_KEY",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "PYTHONPATH",
})
_ISOLATED_STRIP_PREFIXES = (
    "AGY_",
    "ANTIGRAVITY_",
    "CODEX_",
    "CLAUDE",
    "ANTHROPIC_",
    "DSH_",
    "CAE_",
    "GIT_",
    "XDG_",
)


def _scrub_host_env(**overrides: str) -> dict:
    cleaned = {
        k: v
        for k, v in os.environ.items()
        if k not in _ISOLATED_STRIP_EXACT
        and not k.startswith(_ISOLATED_STRIP_PREFIXES)
        and not (k.startswith("USER_GUARD_") and k != "USER_GUARD_INSTALLED_DIR")
    }
    cleaned.update(overrides)
    return cleaned


HOOKS_DIR = _resolve_hooks_dir()
sys.path.insert(0, str(HOOKS_DIR))

import reply_repeat_guard  # noqa: E402
import status_guard  # noqa: E402
import user_words  # noqa: E402


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestGuardsOffline(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory()
        sandbox_root = Path(self.tmp_obj.name).resolve()
        self.tmp_root = sandbox_root / "workspace"
        self.tmp_root.mkdir(parents=True, exist_ok=True)
        self.fake_home = sandbox_root / "home"
        self.fake_home.mkdir(parents=True, exist_ok=True)
        self.plugin_data = self.tmp_root / "plugin_data"
        # 原有夹具独立验证路径、交接和轮询；派工票据由下方专用测试启用并覆盖。
        clean_env = _scrub_host_env(
            HOME=str(self.fake_home),
            USERPROFILE=str(self.fake_home),
            PLUGIN_DATA=str(self.plugin_data),
            USER_GUARD_DISABLE_TICKET_GATE="1",
        )
        self.ticket_gate_env = unittest.mock.patch.dict(os.environ, clean_env, clear=True)
        self.ticket_gate_env.start()
        self._home_patch = unittest.mock.patch.object(Path, "home", return_value=self.fake_home)
        self._home_patch.start()

    def tearDown(self) -> None:
        self._home_patch.stop()
        self.ticket_gate_env.stop()
        self.tmp_obj.cleanup()

    def test_dsh_installer_sandbox_requires_explicit_contained_peer_directories(self):
        base = {'conversationId': 'dsh-guard', 'cwd': str(self.tmp_root), 'workspacePaths': [str(self.tmp_root)]}
        cases = (
            ('--app dsh --dsh-home inside/dsh', 'allow'),
            ('--app auto --dsh-home inside/dsh', 'allow'),
            ('--app dsh', 'deny'),
            ('--app dsh --dsh-home /outside/dsh', 'deny'),
            ('--app all --target-dir inside/agy --codex-home inside/codex --claude-home inside/claude --dsh-home inside/dsh', 'allow'),
            ('--app all --target-dir inside/agy --codex-home inside/codex --claude-home inside/claude --dsh-home /outside/dsh', 'deny'),
            ('--app claude --claude-home inside/claude --dsh-home inside/dsh', 'deny'),
            ('--app dsh --dsh-home inside/dsh --claude-home inside/claude', 'deny'),
        )
        with unittest.mock.patch.dict(os.environ, {'CAE_HARNESS_DEPTH': '1'}):
            for flags, expected in cases:
                with self.subTest(flags=flags):
                    result = status_guard.handle_pre_tool_use({**base, 'toolCall': {'name': 'run_command',
                        'args': {'CommandLine': 'python -B install.py ' + flags + ' --no-zotero --skip-test'}}})
                    self.assertEqual(result['decision'], expected)

    def test_01_status_guard_unchanged_deny_and_updated_allow(self) -> None:
        """未变动日志文件同参重复读取被 deny，文件产生增量输出后恢复 allow"""
        conv_id = "guard-001"
        log_file = self.tmp_root / "cfd_solver.log"
        log_file.write_text("Iter 1: residual = 1.0e-1\n", encoding="utf-8")

        payload = {
            "conversationId": conv_id,
            "cwd": str(self.tmp_root),
            "toolCall": {"name": "read_file", "args": {"Path": str(log_file), "StartLine": 1, "EndLine": 100}},
        }

        self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "allow")
        r_dup = status_guard.handle_pre_tool_use(payload)
        self.assertEqual(r_dup["decision"], "deny")
        self.assertIn("Reactive Wakeup", r_dup["reason"])

        # 算例追加新输出后自动恢复放行
        time.sleep(0.01)
        log_file.write_text("Iter 1: residual = 1.0e-1\nIter 2: residual = 3.2e-4\n", encoding="utf-8")
        self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "allow")

    def test_02_status_guard_allows_pagination_on_large_output(self) -> None:
        """分段翻页读取 .system_generated/steps/17/output.txt 或大日志文件绝不误杀"""
        conv_id = "guard-pagination-002"
        step_out = self.tmp_root / ".system_generated" / "steps" / "17" / "output.txt"
        step_out.parent.mkdir(parents=True, exist_ok=True)
        step_out.write_text("Line\n" * 2000, encoding="utf-8")

        p_page1 = {
            "conversationId": conv_id,
            "toolCall": {"name": "read_file", "args": {"Path": str(step_out), "StartLine": 1, "EndLine": 800}},
        }
        p_page2 = {
            "conversationId": conv_id,
            "toolCall": {"name": "read_file", "args": {"Path": str(step_out), "StartLine": 801, "EndLine": 1600}},
        }
        p_page3_offset = {
            "conversationId": conv_id,
            "toolCall": {
                "name": "read_file",
                "args": {"Path": str(step_out), "StartLine": 801, "EndLine": 1600, "ByteOffset": 46080},
            },
        }

        self.assertEqual(status_guard.handle_pre_tool_use(p_page1)["decision"], "allow")
        self.assertEqual(status_guard.handle_pre_tool_use(p_page2)["decision"], "allow", "翻读第 2 页必须放行！")
        self.assertEqual(status_guard.handle_pre_tool_use(p_page3_offset)["decision"], "allow", "ByteOffset 续读必须放行！")
        # 原地重复读第 1 页则精准拦截
        self.assertEqual(status_guard.handle_pre_tool_use(p_page1)["decision"], "deny")

    def test_03_status_guard_run_command_params_and_shell_wrappers(self) -> None:
        """run_command 支持变参放行（先 grep 后 tail）与包装器剥离同参拦截"""
        conv_id = "guard-cmd-003"
        out_file = self.tmp_root / "output.txt"
        out_file.write_text("INFO start\nERROR divergence at cell 42\n", encoding="utf-8")

        p_grep = {
            "conversationId": conv_id,
            "cwd": str(self.tmp_root),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "grep ERROR output.txt"}},
        }
        p_tail = {
            "conversationId": conv_id,
            "cwd": str(self.tmp_root),
            "toolCall": {"name": "run_command", "args": {"CommandLine": 'bash -c "tail -n 20 output.txt"'}},
        }

        self.assertEqual(status_guard.handle_pre_tool_use(p_grep)["decision"], "allow")
        self.assertEqual(status_guard.handle_pre_tool_use(p_tail)["decision"], "allow", "变参切换命令必须放行")
        self.assertEqual(status_guard.handle_pre_tool_use(p_tail)["decision"], "deny", "完全相同的包装命令重复轮询必须阻断")

    def test_04_manage_task_status_tracks_real_task_log_updates(self) -> None:
        """manage_task(Action='status') 联动后台任务日志指纹，日志更新后立即恢复放行，不永久锁死"""
        conv_id = "guard-task-004"
        sg_dir = self.tmp_root / "brain" / conv_id / ".system_generated"
        tp = sg_dir / "logs" / "transcript.jsonl"
        task_log = sg_dir / "tasks" / "task-323.log"
        tp.parent.mkdir(parents=True, exist_ok=True)
        task_log.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text("", encoding="utf-8")
        task_log.write_text("Step 10/100...\n", encoding="utf-8")

        payload = {
            "conversationId": conv_id,
            "transcriptPath": str(tp),
            "toolCall": {"name": "manage_task", "args": {"Action": "status", "TaskId": "task-323"}},
        }

        self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "allow")
        self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "deny", "任务日志未变时应拦截空转轮询")

        # 后台算例向 task-323.log 写入新进展 -> 必须自动放行！
        time.sleep(0.01)
        task_log.write_text("Step 10/100...\nStep 80/100...\n", encoding="utf-8")
        self.assertEqual(
            status_guard.handle_pre_tool_use(payload)["decision"],
            "allow",
            "后台任务日志更新后 manage_task(status) 必须自动放行，严禁永久封死！",
        )

    def test_05_wsl_unreachable_paths_and_normal_json_files_not_blocked(self) -> None:
        """WSL 子系统不可达路径不锁死，普通代码配置 status.json / test_result.json 不误伤"""
        conv_id = "guard-safe-005"

        # 1. WSL 内部路径在宿主不可见，连续查询不应被 non_existent 锁死
        wsl_payload = {
            "conversationId": conv_id,
            "cwd": str(self.tmp_root),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": 'wsl bash -c "tail -n 20 /nonexistent_wsl_sim_dir/run.log"'},
            },
        }
        self.assertEqual(status_guard.handle_pre_tool_use(wsl_payload)["decision"], "allow")
        self.assertEqual(status_guard.handle_pre_tool_use(wsl_payload)["decision"], "allow")

        # 2. 普通项目文件 http_status.json / test_result_schema.json 连续读取完全放行
        for fname in ("http_status.json", "test_result_schema.json", "solver_core.f90"):
            f = self.tmp_root / fname
            f.write_text('{"ok": true}\n', encoding="utf-8")
            p = {"conversationId": conv_id, "toolCall": {"name": "read_file", "args": {"Path": str(f)}}}
            self.assertEqual(status_guard.handle_pre_tool_use(p)["decision"], "allow")
            self.assertEqual(status_guard.handle_pre_tool_use(p)["decision"], "allow", f"普通文件 {fname} 绝不应被拦截")

    def test_06_repeat_guard_blocks_homogeneous_and_respects_continuation_active(self) -> None:
        """连续 3 次同质短等待回复触发拦截，且重入 continuationActive=True 时立即熔断放行防死循环"""
        conv_id = "repeat-006"
        tp = self.tmp_root / "transcript.jsonl"
        _append_jsonl(tp, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "跑算例"})

        replies = [
            "后台算例仍在运行中，请稍候。",
            "后台算例仍在运行中，请耐心等待。",
            "后台算例还在运行中，请稍候。",
        ]
        decisions = []
        for idx, text in enumerate(replies, start=1):
            _append_jsonl(tp, {"step_index": idx, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": text})
            res = reply_repeat_guard.handle_stop_repeat_guard(
                {
                    "conversationId": conv_id,
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                    "transcriptPath": str(tp),
                }
            )
            decisions.append(res["decision"])

        self.assertEqual(decisions, ["allow", "allow", "continue"])

        # 紧接着宿主携带 continuationActive=True 重入 Stop -> 必须无条件放行防无限唤醒！
        _append_jsonl(tp, {"step_index": 4, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "后台仍在运行，现挂起等待通知。"})
        res_reentry = reply_repeat_guard.handle_stop_repeat_guard(
            {
                "conversationId": conv_id,
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": True,
                "transcriptPath": str(tp),
            }
        )
        self.assertEqual(res_reentry["decision"], "allow")

    def test_07_repeat_guard_allows_distinct_numerical_progress_and_user_questions(self) -> None:
        """包含不同迭代步数/残差的真实进度汇报，以及等待用户裁决的回复，绝不误判为刷屏"""
        conv_id = "repeat-progress-007"
        tp = self.tmp_root / "transcript_prog.jsonl"
        _append_jsonl(tp, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "监控收敛"})

        progress_replies = [
            "算例正在计算：已完成 100 步，当前残差 1.2e-2，继续等待完成。",
            "算例正在计算：已完成 500 步，当前残差 4.5e-5，继续等待完成。",
            "算例正在计算：已完成 900 步，当前残差 8.1e-8，继续等待完成。",
            "网格切换方案已就绪，后台尚未完成合并，等待您的指示。",
        ]
        for idx, text in enumerate(progress_replies, start=1):
            _append_jsonl(tp, {"step_index": idx, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": text})
            res = reply_repeat_guard.handle_stop_repeat_guard(
                {
                    "conversationId": conv_id,
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                    "transcriptPath": str(tp),
                }
            )
            self.assertEqual(res["decision"], "allow", f"第 {idx} 条真实进展或用户请示不应被误拦截")

        # 补充验证：无数值但属于不同子任务主语的短状态汇报，绝不误判为同质复读
        conv_id_distinct = "repeat-distinct-subject-007b"
        tp_distinct = self.tmp_root / "transcript_distinct.jsonl"
        _append_jsonl(tp_distinct, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "全流程运行"})
        distinct_subject_replies = [
            "前处理非结构网格划分仍在运行中，请稍候。",
            "三维可压缩流场求解器正在计算，请耐心等待。",
            "后处理流线与涡量场导出还在运行中，请稍候。",
        ]
        for idx, text in enumerate(distinct_subject_replies, start=1):
            _append_jsonl(tp_distinct, {"step_index": idx, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": text})
            res = reply_repeat_guard.handle_stop_repeat_guard(
                {
                    "conversationId": conv_id_distinct,
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                    "transcriptPath": str(tp_distinct),
                }
            )
            self.assertEqual(res["decision"], "allow", f"不同子任务主语第 {idx} 条状态汇报不应被误拦截")

    def test_08_workspace_boundary_allows_project_artifacts_and_cross_env_paths(self) -> None:
        """项目目录内写入、跨端 D:/ <-> /mnt/d/ 同项目等价路径、会话专属制品与标准临时目录 100% 放行"""
        conv_id = "boundary-allow-008"
        proj = self.tmp_root / "myproj"
        proj.mkdir()
        art_dir = self.tmp_root / "brain" / conv_id
        tp = art_dir / ".system_generated" / "logs" / "transcript.jsonl"

        base_payload = {
            "conversationId": conv_id,
            "cwd": str(proj),
            "workspacePaths": [str(proj)],
            "artifactDirectoryPath": str(art_dir),
            "transcriptPath": str(tp),
        }

        for target_p in (
            str(proj / "src" / "solver.py"),
            "docs/report.md",
            str(art_dir / "scratch" / "calc.py"),
            str(self.plugin_data / "logs" / "note.json"),
        ):
            res = status_guard.handle_pre_tool_use(
                {**base_payload, "toolCall": {"name": "write_file", "args": {"Path": target_p}}}
            )
            self.assertEqual(res["decision"], "allow", f"允许范围内的路径 {target_p} 必须放行")

        # 守卫状态目录（含 state 及其别名）禁止直接写入放行
        for protected_p in (
            str(self.plugin_data / "state" / "note.json"),
            str(Path.home() / ".gemini/antigravity/plugin_data/user-guard/state/conv_user_words.md"),
        ):
            res = status_guard.handle_pre_tool_use(
                {**base_payload, "toolCall": {"name": "write_file", "args": {"Path": protected_p}}}
            )
            self.assertEqual(res["decision"], "force_ask", f"守卫状态目录 {protected_p} 不可豁免放行")

        # 验证非临时目录项目支持跨端等价路径、系统临时目录、子代理/宿主对话记忆及 ~/.cache 正常放行
        cross_payload = {
            "conversationId": conv_id,
            "cwd": r"X:\Projects\myproj",
            "workspacePaths": [r"X:\Projects\myproj"],
        }
        for allowed_runtime_path in (
            "/mnt/x/Projects/myproj/src/a.py",
            str(Path(tempfile.gettempdir()) / "cae_stage_check.json"),
            str(Path.home() / ".gemini/antigravity/brain/subagent-uuid-001/scratch/note.md"),
            str(Path.home() / ".gemini/antigravity/plugin_data/user-guard/logs/trace.log"),
            str(Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "memories/proj_memo.json"),
            str(Path.home() / ".cache/solver-venv/pip-wheel.json"),
        ):
            self.assertEqual(
                status_guard.handle_pre_tool_use(
                    {**cross_payload, "toolCall": {"name": "write_file", "args": {"Path": allowed_runtime_path}}}
                )["decision"],
                "allow",
                f"临时目录、对话记忆与工具缓存路径应当放行: {allowed_runtime_path}",
            )

    def test_09_workspace_boundary_blocks_external_mutations_worktrees_and_link_escapes(self) -> None:
        """项目目录外业务写删、外部 .codex-worktrees、全局核心配置篡改与软链接逃逸：交互清晰 force_ask、无头子任务硬 deny"""
        import subprocess as _sp

        conv_id = "boundary-block-009"
        proj = self.tmp_root / "myproj"
        outside = self.tmp_root / "outside_dir"
        proj.mkdir()
        outside.mkdir()

        base_payload = {
            "conversationId": conv_id,
            "cwd": str(proj),
            "workspacePaths": [str(proj)],
        }

        # 1) 交互会话：外部业务目录与全局核心配置文件触发 force_ask，且弹窗清晰展示动作与目标路径
        r_ext_write = status_guard.handle_pre_tool_use(
            {
                **base_payload,
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": str(self.tmp_root / "myproj_bak" / "a.py"), "Content": "x = 1\n"},
                },
            }
        )
        self.assertEqual(r_ext_write["decision"], "force_ask")
        self.assertIn("具体写删动作：", r_ext_write["reason"])
        self.assertIn("项目外目标路径：", r_ext_write["reason"])

        for protected_cfg in (
            "/home/alice/.codex/config.toml",
            "/home/alice/.codex/AGENTS.md",
            "/home/alice/.gemini/config/settings.json",
        ):
            r_ext_cfg = status_guard.handle_pre_tool_use(
                {**base_payload, "toolCall": {"name": "edit_file", "args": {"Path": protected_cfg, "Target": "a", "Replacement": "b"}}}
            )
            self.assertEqual(r_ext_cfg["decision"], "force_ask", f"全局核心配置必须受保护: {protected_cfg}")

        # 2) 交互会话：外部 git worktree add / 外部删除（含 wsl 直调）/ 非沙箱全局 install.py 均返回含意图说明的 force_ask
        win_proj_payload = {
            "conversationId": conv_id,
            "cwd": r"X:\Projects\myproj",
            "workspacePaths": [r"X:\Projects\myproj"],
        }
        for bad_cmd in (
            'git worktree add "../.codex-worktrees/myproj/branch-a"',
            r'Remove-Item -Force "X:\Projects\.codex-worktrees"',
            'wsl.exe -d Ubuntu -- rm -rf /mnt/x/Projects/.codex-worktrees',
            'python -B install.py',
            'python -B install.py --app codex',
            r'python -B "X:\Projects\myproj\install.py"',
        ):
            r_cmd = status_guard.handle_pre_tool_use(
                {
                    **win_proj_payload,
                    "toolCall": {
                        "name": "run_command",
                        "args": {"CommandLine": bad_cmd, "toolSummary": "清理或同步项目外目标测试"},
                    },
                }
            )
            self.assertEqual(r_cmd["decision"], "force_ask", f"越界命令必须触发 force_ask: {bad_cmd}")
            self.assertIn("当前任务意图：清理或同步项目外目标测试", r_cmd["reason"])
            self.assertIn("具体写删动作：", r_cmd["reason"])
            self.assertIn("触发语句：", r_cmd["reason"])

        # 3) 安全对照：--dry-run、项目内沙箱安装、只读查询外部目录、含外部路径字面量的 git commit 均放行
        for safe_cmd in (
            "python -B install.py --dry-run",
            "python -B install.py --probe-apps",
            r'python -B install.py --target-dir "X:\Projects\myproj\.sandbox\plugin" --no-zotero',
            r'python -B install.py --app codex --codex-home "X:\Projects\myproj\.sandbox\codex" --no-zotero',
            r'Get-Item -Force "X:\Projects\.codex-worktrees"',
            r'git commit -m "fix: block X:\Projects\.codex-worktrees and ../.codex-worktrees"',
        ):
            r_ok = status_guard.handle_pre_tool_use(
                {**win_proj_payload, "toolCall": {"name": "run_command", "args": {"CommandLine": safe_cmd}}}
            )
            self.assertEqual(r_ok["decision"], "allow", f"安全命令不应被误拦截: {safe_cmd}")

        # 4) 跨端无头子任务（CAE_HARNESS_DEPTH=1）：越界操作一律硬 deny
        old_depth = os.environ.get("CAE_HARNESS_DEPTH")
        os.environ["CAE_HARNESS_DEPTH"] = "1"
        try:
            r_deny_w = status_guard.handle_pre_tool_use(
                {**base_payload, "toolCall": {"name": "write_file", "args": {"Path": str(outside / "x.txt")}}}
            )
            r_deny_wt = status_guard.handle_pre_tool_use(
                {
                    **win_proj_payload,
                    "toolCall": {"name": "run_command", "args": {"CommandLine": 'git worktree add "../.codex-worktrees/wt"'}},
                }
            )
            self.assertEqual(r_deny_w["decision"], "deny")
            self.assertEqual(r_deny_wt["decision"], "deny")
        finally:
            if old_depth is None:
                os.environ.pop("CAE_HARNESS_DEPTH", None)
            else:
                os.environ["CAE_HARNESS_DEPTH"] = old_depth

        # 5) 软链接 / 目录联接逃逸拦截
        escape_link = proj / "escape_link"
        link_created = False
        try:
            escape_link.symlink_to(outside, target_is_directory=True)
            link_created = True
        except OSError:
            if os.name == "nt":
                env = os.environ.copy()
                env["UG_LINK"] = str(escape_link)
                env["UG_TARGET"] = str(outside)
                p = _sp.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        "New-Item -ItemType Junction -Path $env:UG_LINK -Target $env:UG_TARGET | Out-Null",
                    ],
                    env=env,
                    capture_output=True,
                    timeout=10,
                )
                link_created = p.returncode == 0
        if link_created:
            r_link = status_guard.handle_pre_tool_use(
                {**base_payload, "toolCall": {"name": "write_file", "args": {"Path": str(escape_link / "escaped.txt")}}}
            )
            self.assertEqual(r_link["decision"], "force_ask", "通过项目内链接写向项目外目录必须被拦截")

    def test_10_real_world_readonly_python_and_wsl_venv_never_false_positive(self) -> None:
        """真实场景回归：含 .md 字面量、子代理 brain 只读检查、WSL ~/.cache 解释器与数组 .copy() 零误报；真实外部写必拦截"""
        # 场景 A: 项目内 python3 -c 检查 .md 文件名列表并只读打开子代理 brain/<sub-id>/transcript.jsonl
        linux_proj_payload = {
            "conversationId": "parent-conv-010a",
            "cwd": "/home/alice/cfd_proj",
            "workspacePaths": ["/home/alice/cfd_proj"],
        }
        cmd_subagent_check = (
            "python3 -c '\n"
            "import sys\n"
            'mods = ["AGENTS.md", "docs/README.md", "docs/handover/START-HERE.en.md"]\n'
            'with open("/home/alice/.gemini/antigravity/brain/subagent-g5/.system_generated/logs/transcript.jsonl", "r", encoding="utf-8") as f:\n'
            "    print(len(f.readlines()), len(mods))\n"
            "'"
        )
        res_a = status_guard.handle_pre_tool_use(
            {
                **linux_proj_payload,
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": cmd_subagent_check, "toolSummary": "Check wording hits and subagent state"},
                },
            }
        )
        self.assertEqual(res_a["decision"], "allow", "只读检查 .md 列表与子代理轨迹严禁误报")

        # 场景 B: Windows 经 wsl.exe -e bash -lc 调用 $HOME/.cache/.../python 执行含 .copy()、.open('rb') 与 > 比较的只读后处理脚本
        win_cfd_payload = {
            "conversationId": "parent-conv-010b",
            "cwd": r"x:/Projects/cfd_post/case_data 数据处理",
            "workspacePaths": [r"x:/Projects/cfd_post/case_data 数据处理"],
        }
        cmd_wsl_venv_readonly = (
            "wsl.exe -e bash -lc '$HOME/.cache/step1-venv/bin/python -B -c \"\n"
            "from pathlib import Path\n"
            "arr = [1, 2, 3].copy()\n"
            'p = Path(\\"data/simbf.bin\\")\n'
            'if len(arr) > 0 and p.exists():\n'
            '    with p.open(\\"rb\\") as st:\n'
            "        print(len(st.read()))\n"
            "\"'"
        )
        res_b = status_guard.handle_pre_tool_use(
            {
                **win_cfd_payload,
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": cmd_wsl_venv_readonly, "toolSummary": "Inspect profile sample stats"},
                },
            }
        )
        self.assertEqual(res_b["decision"], "allow", "WSL 缓存 venv 只读脚本（含 .copy() 与 > 比较）严禁误报")

        # 对照场景 C: 同样通过 WSL venv python -c，但脚本内真正向项目外业务目录 open(..., 'w') 写文件 -> 必须精准拦截并说明原因
        cmd_wsl_venv_real_write = (
            "wsl.exe -e bash -lc '$HOME/.cache/step1-venv/bin/python -B -c \""
            'open(\\"/mnt/x/Projects/outside_garbage.txt\\", \\"w\\").write(\\"leak\\")'
            "\"'"
        )
        res_c = status_guard.handle_pre_tool_use(
            {
                **win_cfd_payload,
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": cmd_wsl_venv_real_write, "toolSummary": "Export debug dump"},
                },
            }
        )
        self.assertEqual(res_c["decision"], "force_ask", "Python 内联真实写向项目外业务盘必须拦截")
        self.assertIn("当前任务意图：Export debug dump", res_c["reason"])
        self.assertIn("Python 写入/修改文件", res_c["reason"])
        self.assertIn("/mnt/x/Projects/outside_garbage.txt", res_c["reason"])

    def test_11_handoff_gate_image_flood_drain_freeze_and_stop_goal_verification(self) -> None:
        """验证单回合读图过载自动进 drain/freeze、派工/读图禁令、R4 优先级、本地 commit 及 Stop /goal 终审"""
        import session_context_loader

        conv_id = "guard-handoff-011"
        ws_dir = self.tmp_root / "workspace"
        brain_dir = self.tmp_root / ".gemini" / "antigravity" / "brain" / conv_id
        ws_dir.mkdir(parents=True)
        brain_dir.mkdir(parents=True)
        tp = brain_dir / ".system_generated" / "logs" / "transcript.jsonl"
        _append_jsonl(tp, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "/goal\n逐批执行并核图"})
        session_context_loader.handle_pre_invocation({"conversationId": conv_id, "transcriptPath": str(tp)})

        # 1) v3.0: 非 /goal 显式 enforce 模式下，4 张合计 >100MB PNG 跨过 100MB 阈值当场进 drain 并阻断读图
        conv_img_enf = "guard-handoff-011-img-enf"
        tp_img_enf = self.tmp_root / "img_enf.jsonl"
        _append_jsonl(tp_img_enf, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "逐批核图"})
        with unittest.mock.patch.object(status_guard.handoff_gate, "DEFAULT_AGY_HANDOFF_MODE", "enforce"):
            session_context_loader.handle_pre_invocation({"conversationId": conv_img_enf, "transcriptPath": str(tp_img_enf)})
            for i in range(4):
                img = ws_dir / f"page_{i}.png"
                with open(img, "wb") as f:
                    f.seek(26 * 1024 * 1024 - 1)
                    f.write(b"\0")
                res = status_guard.handle_pre_tool_use(
                    {
                        "conversationId": conv_img_enf,
                        "cwd": str(ws_dir),
                        "workspacePaths": [str(ws_dir)],
                        "transcriptPath": str(tp_img_enf),
                        "toolCall": {"name": "read_file", "args": {"Path": str(img)}},
                    }
                )
                if i < 3:
                    self.assertEqual(res["decision"], "allow")
                else:
                    self.assertEqual(res["decision"], "deny")
                    self.assertIn("禁止继续调用 `read_file` 看图", res["reason"])

        # 2) /goal 会话不被默认 advisory 或启发式读图强杀；仅在硬触发（如用户要求交接）后进入 drain/freeze 并验收 GOAL_CANCELLED
        for i in range(4):
            img = ws_dir / f"page_{i}.png"
            res_goal_img = status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "transcriptPath": str(tp),
                    "toolCall": {"name": "read_file", "args": {"Path": str(img)}},
                }
            )
            self.assertEqual(res_goal_img["decision"], "allow")
        _append_jsonl(tp, {"step_index": 5, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "请整理交接并停机"})
        session_context_loader.handle_pre_invocation({"conversationId": conv_id, "transcriptPath": str(tp)})
        res_drain_img = status_guard.handle_pre_tool_use(
            {
                "conversationId": conv_id,
                "cwd": str(ws_dir),
                "workspacePaths": [str(ws_dir)],
                "transcriptPath": str(tp),
                "toolCall": {"name": "read_file", "args": {"Path": str(ws_dir / "page_0.png")}},
            }
        )
        self.assertEqual(res_drain_img["decision"], "deny")
        self.assertIn("禁止继续调用 `read_file` 看图", res_drain_img["reason"])

        # 非图片文本 read_file 仍放行
        txt_file = ws_dir / "summary.txt"
        txt_file.write_text("ok", encoding="utf-8")
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "read_file", "args": {"Path": str(txt_file)}},
                }
            )["decision"],
            "allow",
        )

        # drain 期禁止新开子代理 / swarm / browser / cae_harness 派工 / git push
        for tool_nm in ("invoke_subagent", "swarm", "schedule", "browser_click"):
            r_blk = status_guard.handle_pre_tool_use(
                {"conversationId": conv_id, "cwd": str(ws_dir), "toolCall": {"name": tool_nm, "args": {}}}
            )
            self.assertEqual(r_blk["decision"], "deny", f"{tool_nm} 必须在 drain 期被阻断")

        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": "python cae_harness.py task --kind code"}},
                }
            )["decision"],
            "deny",
        )
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": "git push origin main"}},
                }
            )["decision"],
            "deny",
        )
        # drain 期禁止多子句串联偷跑 cae_harness 派工、& git push 与 bash -lc 包装 push
        for sneaky_cmd in (
            "python cae_harness.py probe && python cae_harness.py task --kind review",
            "& git push origin main",
            'bash -lc "git status && git push origin main"',
        ):
            self.assertEqual(
                status_guard.handle_pre_tool_use(
                    {
                        "conversationId": conv_id,
                        "cwd": str(ws_dir),
                        "workspacePaths": [str(ws_dir)],
                        "toolCall": {"name": "run_command", "args": {"CommandLine": sneaky_cmd}},
                    }
                )["decision"],
                "deny",
                f"drain 期必须硬阻断变体派工/推送命令: {sneaky_cmd}",
            )

        # 含引号内 '>' 的 git commit -m "fix > ok" 须识别为本地 commit 放行（且不消耗业务修改预算）
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": 'git add -A && git commit -m "chore: > ok"'}},
                }
            )["decision"],
            "allow",
        )

        # drain 中普通项目外请求仍走 R4 审批
        outside_path = self.tmp_root / "outside_dir" / "bad.txt"
        res_r4 = status_guard.handle_pre_tool_use(
            {
                "conversationId": conv_id,
                "cwd": str(ws_dir),
                "workspacePaths": [str(ws_dir)],
                "toolCall": {"name": "write_file", "args": {"Path": str(outside_path), "Content": "x"}},
            }
        )
        self.assertEqual(res_r4["decision"], "force_ask")

        # 消耗 8 次 drain 业务写动作进入 freeze；freeze 后普通源码 write_file 阻断，但交接文档写入放行
        for k in range(8):
            self.assertEqual(
                status_guard.handle_pre_tool_use(
                    {
                        "conversationId": conv_id,
                        "cwd": str(ws_dir),
                        "workspacePaths": [str(ws_dir)],
                        "toolCall": {"name": "write_file", "args": {"Path": str(ws_dir / f"src_{k}.py"), "Content": "pass"}},
                    }
                )["decision"],
                "allow",
            )
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "write_file", "args": {"Path": str(ws_dir / "src_8.py"), "Content": "pass"}},
                }
            )["decision"],
            "deny",
        )

        # freeze 阶段放行带引号路径的 cae_harness.py probe，阻断带引号路径的 cae_harness.py task 派工
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": 'python -B "d:/repo/cae_harness.py" probe'}},
                }
            )["decision"],
            "allow",
        )
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": 'python -B "d:/repo/cae_harness.py" task --kind review'}},
                }
            )["decision"],
            "deny",
        )
        # freeze 阶段放行只读 find 检索，拦截带删除副作用的 find -delete
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": 'find . -maxdepth 2 -name "*.py"'}},
                }
            )["decision"],
            "allow",
        )
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": 'find . -name "*.tmp" -delete'}},
                }
            )["decision"],
            "deny",
        )
        # freeze 阶段放行 git 操作 cae_harness.py 文件及 wsl bash -lc 只读 git status（不得被全局正则误杀）
        for safe_freeze_cmd in (
            "git diff template/cae_harness.py",
            'git add template/cae_harness.py && git commit -m "fix cae_harness.py"',
            'wsl -d Ubuntu-24.04 -- bash -lc "git status"',
        ):
            self.assertEqual(
                status_guard.handle_pre_tool_use(
                    {
                        "conversationId": conv_id,
                        "cwd": str(ws_dir),
                        "workspacePaths": [str(ws_dir)],
                        "toolCall": {"name": "run_command", "args": {"CommandLine": safe_freeze_cmd}},
                    }
                )["decision"],
                "allow",
                f"freeze 期应放行合法本地 Git/shell 命令: {safe_freeze_cmd}",
            )

        handoff_doc = ws_dir / "handoff_next.md"
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {
                    "conversationId": conv_id,
                    "cwd": str(ws_dir),
                    "workspacePaths": [str(ws_dir)],
                    "toolCall": {"name": "write_file", "args": {"Path": str(handoff_doc), "Content": "# Handoff"}},
                }
            )["decision"],
            "allow",
        )
        handoff_doc.write_text(
            "# 本会话交接档案\n\n已验证：已核对前三批。\nGit 工作区：保留当前结果。\n"
            "未完成：第 4 批待运行。\n\n## 新对话提示词\n请读取本文件和用户裁定，核对前三批结果后运行第 4 批。\n",
            encoding="utf-8",
        )

        # Stop 门禁：已落盘交接档但 /goal 未带 <!-- GOAL_CANCELLED --> 时先拦截 1 次；同回合续跑必放行
        _append_jsonl(tp, {"step_index": 20, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "已写入交接文档，停机等待新对话。"})
        stop_incomplete = reply_repeat_guard.handle_stop_repeat_guard(
            {"conversationId": conv_id, "terminationReason": "NO_TOOL_CALL", "transcriptPath": str(tp)}
        )
        self.assertEqual(stop_incomplete["decision"], "continue")
        self.assertIn("GOAL_CANCELLED", stop_incomplete["reason"])

        # 同回合 continuationActive=True 必放行；新回合带全交接内容 + <!-- GOAL_CANCELLED --> 也放行
        self.assertEqual(
            reply_repeat_guard.handle_stop_repeat_guard(
                {"conversationId": conv_id, "terminationReason": "NO_TOOL_CALL", "continuationActive": True, "transcriptPath": str(tp)}
            )["decision"],
            "allow",
        )
        _append_jsonl(tp, {"step_index": 21, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "补充停机"})
        _append_jsonl(
            tp,
            {
                "step_index": 22,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "content": "已核验并整理交接。\n```markdown\n继续下一批\n```\n<!-- GOAL_CANCELLED -->",
            },
        )
        self.assertEqual(
            reply_repeat_guard.handle_stop_repeat_guard(
                {"conversationId": conv_id, "terminationReason": "NO_TOOL_CALL", "transcriptPath": str(tp)}
            )["decision"],
            "allow",
        )

        # 验证 Stop 门禁面对带 truncated_fields: ["content"] 的截断交接回复时，能回溯 transcript_full.jsonl 放行
        _append_jsonl(tp, {"step_index": 23, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "/goal\n再核一次截断回复"})
        full_tp = tp.parent / "transcript_full.jsonl"
        full_reply = (
            "已验证：前三批通过本地核对。\nGit 工作区：保留当前结果。\n未完成：第 4 批。\n"
            "## 新对话提示词\n```markdown\n请核对前三批并完成第 4 批的验收。\n```\n<!-- GOAL_CANCELLED -->"
        )
        _append_jsonl(
            tp,
            {
                "step_index": 24,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "content": "完整收口交接已完成。\n<truncated 128 bytes>",
                "truncated_fields": ["content"],
            },
        )
        _append_jsonl(full_tp, {"step_index": 24, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": full_reply})
        self.assertEqual(
            reply_repeat_guard.handle_stop_repeat_guard(
                {"conversationId": conv_id, "terminationReason": "NO_TOOL_CALL", "transcriptPath": str(tp)}
            )["decision"],
            "allow",
        )

    def test_12_long_turn_over_256kb_preserves_exact_turn_key(self) -> None:
        """单回合产出超过 256KB 时，extract_current_turn_latest_reply 仍向前溯源锁定真实回合键"""
        tp = self.tmp_root / "long_turn.jsonl"
        _append_jsonl(tp, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "第 1 轮"})
        _append_jsonl(tp, {"step_index": 10, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "第 2 轮真实起点"})
        expected_key, _, _ = reply_repeat_guard.extract_current_turn_latest_reply(str(tp))
        self.assertTrue(expected_key.startswith("turn_10_"))

        chunk_payload = "data_" + ("A" * 40000)
        for k in range(11, 20):
            _append_jsonl(tp, {"step_index": k, "source": "SYSTEM", "type": "GENERIC", "content": chunk_payload})
        _append_jsonl(tp, {"step_index": 20, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "阶段汇报已完成。"})

        self.assertGreater(tp.stat().st_size, reply_repeat_guard.TAIL_SCAN_BYTES)
        actual_key, step_idx, latest_txt = reply_repeat_guard.extract_current_turn_latest_reply(str(tp))
        self.assertEqual(actual_key, expected_key)
        self.assertEqual(step_idx, 20)
        self.assertEqual(latest_txt, "阶段汇报已完成。")

    def test_13_ast_anchored_path_cmd_subst_and_handoff_false_positive_guards(self) -> None:
        """覆盖 Python AST 绝对右操作数拼接、$(git push) 替换、源码假交接与普通代码回答误放行防护"""
        import handoff_gate
        import session_context_loader

        conv_id = "guard-edge-013"
        ws_dir = self.tmp_root / "ws13"
        ws_dir.mkdir(parents=True)
        outside_abs = (self.tmp_root / "outside13" / "leak.txt").as_posix()
        tp = self.tmp_root / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        _append_jsonl(tp, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "开始"})
        for k in range(16):
            _append_jsonl(tp, {"step_index": (k + 1) * 100, "source": "SYSTEM", "type": "CHECKPOINT"})
        session_context_loader.handle_pre_invocation({"conversationId": conv_id, "transcriptPath": str(tp)})

        state_dir = self.plugin_data / "state"
        gs = handoff_gate.load_gate_state(state_dir, conv_id)
        gs["phase"] = "freeze"
        handoff_gate.save_gate_state(state_dir, conv_id, gs)

        # 1) 同一 AST 越界在常态要求审批，在冻结阶段必须直接阻断。
        ast_payload = {
                "conversationId": conv_id,
                "cwd": str(ws_dir),
                "workspacePaths": [str(ws_dir)],
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": f'python -c "from pathlib import Path; (Path(\'src\') / \'{outside_abs}\').write_text(\'x\')"'},
                },
        }
        self.assertEqual(status_guard.handle_pre_tool_use(ast_payload)["decision"], "deny")
        gs["phase"] = "overridden"
        gs["overrideUntilCheckpoint"] = 100
        gs["overrideUntilStep"] = 10000
        handoff_gate.save_gate_state(state_dir, conv_id, gs)
        self.assertEqual(status_guard.handle_pre_tool_use(ast_payload)["decision"], "force_ask")
        gs["phase"] = "freeze"
        handoff_gate.save_gate_state(state_dir, conv_id, gs)

        # 2) echo "$(git push origin main)" 在 freeze/drain 期必须阻断
        res_sub = status_guard.handle_pre_tool_use(
            {
                "conversationId": conv_id,
                "cwd": str(ws_dir),
                "workspacePaths": [str(ws_dir)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": 'echo "$(git push origin main)"'}},
            }
        )
        self.assertEqual(res_sub["decision"], "deny")

        # 3) src/resume_solver.py 与 handoff/solver.cpp 在 freeze 期不得作为交接文档放行
        for bad_src in (ws_dir / "src" / "resume_solver.py", ws_dir / "handoff" / "solver.cpp"):
            self.assertEqual(
                status_guard.handle_pre_tool_use(
                    {
                        "conversationId": conv_id,
                        "cwd": str(ws_dir),
                        "workspacePaths": [str(ws_dir)],
                        "toolCall": {"name": "write_file", "args": {"Path": str(bad_src), "Content": "pass"}},
                    }
                )["decision"],
                "deny",
            )

        # 4) 普通排错回答附带代码块不得误通过 Stop 交接验收
        _append_jsonl(
            tp,
            {
                "step_index": 2000,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "content": "定位到计算错误，示例代码如下：\n```python\nx = 1 + 2\nprint(x)\n```\n已检查完毕。",
            },
        )
        res_stop = reply_repeat_guard.handle_stop_repeat_guard(
            {"conversationId": conv_id, "terminationReason": "NO_TOOL_CALL", "transcriptPath": str(tp)}
        )
        self.assertEqual(res_stop["decision"], "continue")

    def test_native_stop_model_reason_and_concurrent_correction(self) -> None:
        import handoff_gate
        import session_context_loader

        cid = "agy-native-model-stop"
        transcript = self.tmp_root / "transcript.jsonl"
        _append_jsonl(transcript, {"type": "USER_INPUT", "step_index": 0, "content": "请整理交接并停机"})
        payload = {"conversationId": cid, "transcriptPath": str(transcript), "lastUserInput": "请整理交接并停机",
                   "executionNum": 1, "fullyIdle": False, "error": "", "terminationReason": "model_stop"}
        session_context_loader.handle_pre_invocation(payload)
        _append_jsonl(transcript, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "content": "尚未写好"})
        for changes in ({"terminationReason": "error"}, {"terminationReason": "max_steps_exceeded"},
                        {"error": "runtime error"}, {"continuationActive": True}):
            self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard({**payload, **changes})["decision"], "allow")
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            replies = list(pool.map(lambda _: reply_repeat_guard.handle_stop_repeat_guard(payload), range(8)))
        self.assertEqual([reply["decision"] for reply in replies].count("continue"), 1)
        state_dir = self.plugin_data / "state"
        state = handoff_gate.load_gate_state(state_dir, cid)
        self.assertEqual(len(state["stopGateBlockedTurnKeys"]), 1)
        state_file = state_dir / f"{cid}_handoff_gate.json"
        state_file.write_text("{bad", encoding="utf-8")
        self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard(payload)["decision"], "allow")
        self.assertEqual(state_file.read_text(encoding="utf-8"), "{bad")
        log = self.plugin_data / "logs" / "lifecycle.log"
        self.assertIn("Stop 状态未更新", log.read_text(encoding="utf-8"))

    def test_stop_requires_changed_handoff_document_and_unquoted_goal_marker(self) -> None:
        import session_context_loader

        cid = "agy-stop-handoff-file"
        project = self.tmp_root / "project"
        project.mkdir()
        handoff = project / "handoff.md"
        transcript = self.tmp_root / "transcript.jsonl"
        document = (
            "已验证：已完成一轮。\nGit 工作区：当前仍有修改。\n未完成：下一轮验收。\n"
            "## 新对话提示词\n请从当前工作区继续未完成的数值验收并保存原始记录。\n"
        )
        handoff.write_text(document, encoding="utf-8")
        _append_jsonl(transcript, {"type": "USER_INPUT", "step_index": 0, "content": "/goal\n请整理交接并停机"})
        payload = {"conversationId": cid, "transcriptPath": str(transcript), "cwd": str(project),
                   "workspacePaths": [str(project)], "terminationReason": "model_stop", "fullyIdle": True}
        session_context_loader.handle_pre_invocation(payload)
        approved = status_guard.handle_pre_tool_use({
            **payload, "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(handoff), "CodeContent": document}},
        })
        self.assertEqual(approved["decision"], "allow")
        _append_jsonl(transcript, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1,
                                  "content": "已整理。\n<!-- GOAL_CANCELLED -->"})
        no_change = reply_repeat_guard.handle_stop_repeat_guard(payload)
        self.assertEqual(no_change["decision"], "continue")
        self.assertIn("尚未落盘", no_change["reason"])
        handoff.write_text(document + "\n本轮新核对：保留最近一次日志。\n", encoding="utf-8")
        for index, content in enumerate((
            "    <!-- GOAL_CANCELLED -->",
            "文档已更新。\n> <!-- GOAL_CANCELLED -->",
            "文档已更新。\n~~~html\n<!-- GOAL_CANCELLED -->",
            "文档已更新。\n<!-- GOAL_CANCELLED -->\n附注。",
            "文档已更新。\n<!-- GOAL_CANCELLED -->",
        )):
            _append_jsonl(transcript, {"type": "USER_INPUT", "step_index": index * 2 + 2, "content": "/goal\n继续交接验收"})
            _append_jsonl(transcript, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": index * 2 + 3,
                                      "content": content})
            result = reply_repeat_guard.handle_stop_repeat_guard(payload)
            if index == 4:
                self.assertEqual(result["decision"], "allow")
            else:
                self.assertEqual(result["decision"], "continue")
                self.assertIn("GOAL_CANCELLED", result["reason"])
                self.assertNotIn("尚未落盘", result["reason"])

    def test_standard_temp_does_not_allow_business_name_or_link_escape(self) -> None:
        from unittest import mock

        root = self.tmp_root
        project = root / "workspace"
        runtime_temp = root / "actual-temp"
        other = root / "outside"
        for path in (project, runtime_temp, other):
            path.mkdir()
        payload = {"conversationId": "temp-boundary", "cwd": str(project), "workspacePaths": [str(project)]}

        def write(target):
            return status_guard.handle_pre_tool_use({
                **payload, "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(target), "CodeContent": "x"}},
            })["decision"]

        with mock.patch.object(status_guard.tempfile, "gettempdir", return_value=str(runtime_temp)):
            self.assertEqual(write(runtime_temp / "probe.txt"), "allow")
            self.assertEqual(write(other / "AppData/Local/Temp/probe.txt"), "force_ask")
            self.assertEqual(write(other / "Users/not-the-current-user/.cache/probe.txt"), "force_ask")
            link = runtime_temp / "escape"
            try:
                link.symlink_to(other, target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    raise
                import subprocess

                proc = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                     "New-Item -ItemType Junction -Path $env:UG_LINK -Target $env:UG_TARGET | Out-Null"],
                    env={**os.environ, "UG_LINK": str(link), "UG_TARGET": str(other)},
                    capture_output=True, timeout=10,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(write(link / "probe.txt"), "force_ask")

    @unittest.skipUnless(os.name == "nt", "仅 Windows 钩子负责识别显式 WSL 调用")
    def test_wsl_temp_exception_tracks_execution_scope_and_physical_probe(self) -> None:
        from unittest import mock

        project = self.tmp_root / "workspace"
        project.mkdir()
        payload = {"conversationId": "wsl-temp-boundary", "cwd": str(project), "workspacePaths": [str(project)]}

        def check(command):
            return status_guard.handle_pre_tool_use({
                **payload, "toolCall": {"name": "run_command", "args": {"CommandLine": command}},
            })["decision"]

        runtime_root = self.tmp_root / "runtime-temp"
        runtime_root.mkdir()
        with mock.patch.object(status_guard.tempfile, "gettempdir", return_value=str(runtime_root)), \
                mock.patch.object(status_guard.subprocess, "run") as run:
            def probe(args, **kwargs):
                self.assertEqual(args[1:3], ["-d", "Ubuntu-24.04"])
                self.assertEqual(args[3:8], ["--exec", "/usr/bin/python3", "-B", "-I", "-c"])
                self.assertNotIn("/tmp/nested/out.txt", args)
                targets = json.loads(kwargs["input"])
                if targets == ["/tmp/nested/out.txt"]:
                    return mock.Mock(returncode=0, stdout=json.dumps(targets).encode())
                return mock.Mock(returncode=0, stdout=b"[]")

            run.side_effect = probe
            self.assertEqual(check("wsl -d Ubuntu-24.04 --exec touch /tmp/nested/out.txt"), "allow")
            self.assertEqual(check("wsl.exe -d Ubuntu-24.04 -- bash -lc 'printf x > /tmp/nested/out.txt'"), "allow")
            self.assertEqual(check("wsl -d Ubuntu-24.04 --exec touch /tmp/link-out/out.txt"), "force_ask")
            self.assertEqual(check("wsl -d Ubuntu-24.04 --exec touch /tmp/../etc/out.txt"), "force_ask")
            previous = run.call_count
            self.assertEqual(check("wsl -d Ubuntu-24.04 --exec touch /tmp/nested/out.txt > /tmp/host-output"), "force_ask")
            self.assertEqual(check("wsl -d Ubuntu-24.04 --exec touch /var/tmp/out.txt"), "force_ask")
            self.assertEqual(check("touch /tmp/nested/out.txt"), "force_ask")
            self.assertEqual(run.call_count, previous)

    def test_freeze_overrides_external_approval_and_recognizes_documented_tools(self) -> None:
        import handoff_gate
        import session_context_loader

        cid = "agy-freeze-r4"
        project = self.tmp_root / "project"
        project.mkdir()
        transcript = self.tmp_root / "transcript.jsonl"
        _append_jsonl(transcript, {"type": "USER_INPUT", "step_index": 0, "content": "请整理交接并停机"})
        payload = {"conversationId": cid, "transcriptPath": str(transcript), "cwd": str(project),
                   "workspacePaths": [str(project)]}
        session_context_loader.handle_pre_invocation(payload)
        def call(name, args):
            return status_guard.handle_pre_tool_use({**payload, "toolCall": {"name": name, "args": args}})
        outside = self.tmp_root / "outside" / "solver.py"
        self.assertEqual(call("write_to_file", {"TargetFile": str(outside)})["decision"], "force_ask")
        state_dir = self.plugin_data / "state"
        state = handoff_gate.load_gate_state(state_dir, cid)
        state["phase"] = "freeze"
        handoff_gate.save_gate_state(state_dir, cid, state)
        for name, args in (
            ("replace_file_content", {"TargetFile": str(outside)}),
            ("multi_replace_file_content", {"TargetFile": str(outside)}),
            ("view_file", {"AbsolutePath": str(project / "plot.png")}),
            ("run_command", {"CommandLine": "cat plot.png"}),
            ("generate_image", {}),
            ("unknown_tool", {}),
        ):
            self.assertEqual(call(name, args)["decision"], "deny", name)
        self.assertEqual(call("view_file", {"AbsolutePath": str(project / "readme.md")})["decision"], "allow")
        self.assertEqual(call("finish", {})["decision"], "allow")
        self.assertEqual(call("write_to_file", {"TargetFile": str(outside.with_name("handoff.md"))})["decision"], "force_ask")

    def test_14_sed_script_quoted_redirect_ast_home_handoff_heading_and_missing_full_tp(self) -> None:
        import handoff_gate

        project = self.tmp_root / "proj14"
        project.mkdir()
        (project / "local.txt").write_text("foo\nbar\n", encoding="utf-8")
        base_payload = {"conversationId": "guard-14", "cwd": str(project), "workspacePaths": [str(project)]}

        def run_cmd(cmd: str) -> str:
            return status_guard.handle_pre_tool_use(
                {**base_payload, "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}}
            )["decision"]

        self.assertEqual(run_cmd("sed -i '/^foo/d' local.txt"), "allow")
        self.assertEqual(run_cmd('rg "cmd > /var/log/a.log" local.txt'), "allow")
        self.assertEqual(
            run_cmd('python -c "from pathlib import Path; (Path.home() / \'.codex/config.toml\').write_text(\'x\')"'),
            "force_ask",
        )
        self.assertIsNone(
            status_guard._eval_ast_path_expr(
                status_guard.ast.parse("unknown_base / '.codex'", mode="eval").body, {}
            )
        )

        for valid_reply in (
            "已验证：完成回归。\nGit 工作区：干净。\n未完成：待推送。\n### 4. 新对话提示词\n```text\n请读取当前仓库状态与测试记录，继续完成远端推送验收。\n```",
            "已验证：完成回归。\nGit 工作区：干净。\n未完成：待推送。\n新对话提示词\n请复制以下内容到新会话：\n```markdown\n请读取当前仓库状态与测试记录，继续完成远端推送验收。\n```",
        ):
            self.assertTrue(handoff_gate._handoff_structure_present(valid_reply), valid_reply)

        cid = "guard-missing-full"
        tp = self.tmp_root / "missing_full" / "transcript.jsonl"
        _append_jsonl(tp, {"type": "USER_INPUT", "step_index": 0, "content": "请整理交接并停机"})
        import session_context_loader
        session_context_loader.handle_pre_invocation({"conversationId": cid, "transcriptPath": str(tp)})
        compact_handoff = (
            "已验证：通过本地测试。\nGit 工作区：保留当前修改。\n未完成：跨端补测。\n"
            "## 新对话提示词\n```text\n请读取当前仓库状态与测试记录，继续跨端补测并核对回执。\n```"
        )
        _append_jsonl(
            tp,
            {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1,
             "content": compact_handoff, "truncated_fields": ["content"]},
        )
        res = reply_repeat_guard.handle_stop_repeat_guard(
            {"conversationId": cid, "terminationReason": "NO_TOOL_CALL", "transcriptPath": str(tp)}
        )
        self.assertEqual(res["decision"], "allow")

    def test_15_run_workflow_boundary_cross_surface_file_aliases_and_cli_continuation(self) -> None:
        project = self.tmp_root / "proj15"
        project.mkdir()
        outside = self.tmp_root / "outside15"
        outside.mkdir()
        base_payload = {"conversationId": "guard-15", "cwd": str(project), "workspacePaths": [str(project)]}

        def call(name: str, args: dict) -> dict:
            return status_guard.handle_pre_tool_use({**base_payload, "toolCall": {"name": name, "args": args}})

        # 1) run_workflow R4 边界：项目内只读放行，项目外 Cwd / Script / ScriptPath 拦截
        self.assertEqual(
            call("run_workflow", {"Script": "res = call_tool('read_file', {'Path': 'solver.py'})\n"})["decision"],
            "allow",
        )
        self.assertEqual(
            call("run_workflow", {"Cwd": str(outside), "Script": "x = 1\n"})["decision"],
            "force_ask",
        )
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1"}):
            self.assertEqual(
                call("run_workflow", {"Cwd": str(outside), "Script": "x = 1\n"})["decision"],
                "deny",
            )

        out_file_posix = (outside / "leak.txt").as_posix()
        for unsafe_script in (
            f"from pathlib import Path\nPath({out_file_posix!r}).write_text('x')\n",
            f"call_tool('write_file', {{'Path': {out_file_posix!r}, 'Content': 'x'}})\n",
            # 源码顺序：先赋外部路径并调用写工具，后赋项目内路径，严禁被后置安全赋值掩盖
            f"p = {out_file_posix!r}\ncall_tool('write_file', {{'Path': p, 'Content': 'x'}})\np = 'inside.txt'\n",
            f"call_tool('run_command', {{'CommandLine': 'touch {out_file_posix}'}})\n",
            f"agent('review', cwd={outside.as_posix()!r})\n",
        ):
            self.assertEqual(call("run_workflow", {"Script": unsafe_script})["decision"], "force_ask", unsafe_script)

        safe_wf = project / "workflows" / "readonly_check.py"
        safe_wf.parent.mkdir()
        safe_wf.write_text("out = call_tool('read_file', {'Path': 'README.md'})\n", encoding="utf-8")
        self.assertEqual(call("run_workflow", {"ScriptPath": str(safe_wf)})["decision"], "allow")

        unsafe_in_proj_wf = project / "workflows" / "write_outside.py"
        unsafe_in_proj_wf.write_text(
            f"call_tool('sed_file', {{'Path': {out_file_posix!r}}})\n",
            encoding="utf-8",
        )
        self.assertEqual(call("run_workflow", {"ScriptPath": str(unsafe_in_proj_wf)})["decision"], "force_ask")

        ext_wf = outside / "ext_wf.py"
        ext_wf.write_text("x = 1\n", encoding="utf-8")
        self.assertEqual(call("run_workflow", {"ScriptPath": str(ext_wf)})["decision"], "force_ask")

        # 2) 跨宿主表面写改别名 R4 硬边界
        for tool_name, path_key in (
            ("write_to_file", "TargetFile"),
            ("replace_file_content", "TargetFile"),
            ("multi_replace_file_content", "TargetFile"),
            ("sed_file", "Path"),
            ("notebook_edit", "NotebookPath"),
        ):
            self.assertEqual(call(tool_name, {path_key: str(project / "ok.ipynb")})["decision"], "allow", tool_name)
            self.assertEqual(call(tool_name, {path_key: str(outside / "bad.ipynb")})["decision"], "force_ask", tool_name)

        # 3) view_file 与 read_file 共用防空转轮询门禁（含跨别名同参重复读取拦截）
        log_file = project / "residual.log"
        log_file.write_text("iter=1 res=1e-3\n", encoding="utf-8")
        poll_payload = {**base_payload, "conversationId": "poll-view-15"}
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {**poll_payload, "toolCall": {"name": "read_file", "args": {"Path": str(log_file)}}}
            )["decision"],
            "allow",
        )
        self.assertEqual(
            status_guard.handle_pre_tool_use(
                {**poll_payload, "toolCall": {"name": "view_file", "args": {"TargetFile": str(log_file)}}}
            )["decision"],
            "deny",
        )

        # 4) 先证明短等待回复确实触发门禁，再验证两种字段均能熔断。
        tp_stop = self.tmp_root / "stop_snake.jsonl"
        waiting_reply = "正在等待后台算例完成通知..."
        decisions = []
        for idx in (1, 2, 3):
            _append_jsonl(
                tp_stop,
                {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": idx, "content": waiting_reply},
            )
            decisions.append(reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "cli-snake-stop", "terminationReason": "NO_TOOL_CALL", "transcriptPath": str(tp_stop),
            })["decision"])
        self.assertEqual(decisions, ["allow", "allow", "continue"])
        for flag in ("continuationActive", "continuation_active"):
            self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "cli-snake-stop", "terminationReason": "NO_TOOL_CALL",
                flag: True, "transcriptPath": str(tp_stop),
            })["decision"], "allow")

    def test_16_ast_dynamic_bindings_control_flow_and_call_order(self):
        project = self.tmp_root / "ast-project"
        project.mkdir()
        (project / "sub").mkdir()
        base = {"conversationId": "ast-16", "cwd": str(project), "workspacePaths": [str(project)]}
        bad_scripts = (
            "p = '../outside/x'\nif False:\n    p = 'inside'\nopen(p, 'w')",
            "p = '../outside/x'\ntry:\n    p = 'inside'\nexcept Exception:\n    pass\nopen(p, 'w')",
            "p = '../outside/x'\nfor i in []:\n    p = 'inside'\nopen(p, 'w')",
            "p = '../outside/x'\nwhile False:\n    p = 'inside'\nopen(p, 'w')",
            "p = 'inside'\ndef f():\n    open(p, 'w')\np = '../outside/x'\nf()",
            "def f(p):\n    open(p, 'w')\nf('inside')\nf('../outside/x')",
            "p = 'inside'\nopen((p := '../outside/x'), 'w')",
            "p = 'inside'\nopen(p, (mode := 'w'), encoding=(p := '../outside/x'))",
            "p, q = ('inside', '../outside/x')\nopen(q, 'w')",
            "[p, q] = ['inside', '../outside/x']\nopen(q, 'w')",
            "p = 'inside'\nwith unknown_context() as p:\n    open(p, 'w')",
            "ext = '../outside'\nopen(f'{ext}/x', 'w')",
            "ext = get_external()\nopen(f'{ext}/x', 'w')",
            "from pathlib import Path\nPath(unknown_path()).write_text('x')",
            "import os\nos.remove(unknown_path())",
            "import shutil\nshutil.rmtree(unknown_path())",
            "mode = get_mode()\nopen('../outside/x', mode)",
            "mode = 'r'\nif condition:\n    mode = 'w'\nopen('../outside/x', mode=mode)",
            "import os\nos.chdir('../outside')\nopen('x', 'w')",
            "from os import chdir as cd\ncd(unknown_path())\nopen('x', 'w')",
            "import os as operating\noperating.chdir('../outside')",
            "import os\nos.chdir('sub')\nopen('../../outside/x', 'w')",
        )
        safe_scripts = (
            "mode = 'rb'\nopen('../outside/input', mode)",
            "mode = 'rt'\nopen('../outside/input', mode=mode)",
            "p, q = ('inside', 'also-inside')\nopen(q, 'w')",
            "def f(p):\n    open(p, 'w')\nf('inside')",
            "import os\nos.chdir('sub')\nopen('../inside', 'w')",
            "from os import chdir\nchdir('sub')\nopen('inside', 'w')",
            "import tempfile\nfrom pathlib import Path\nwith tempfile.TemporaryDirectory() as tmp_dir:\n    Path(tmp_dir).joinpath('x').write_text('x')",
            "from pathlib import Path\nPath('inside').write_text('<DYNAMIC_UNRESOLVED>')",
            "arr = [1, 2, 3].copy()\nprint(arr)",
        )
        for script, expected in [(s, "force_ask") for s in bad_scripts] + [(s, "allow") for s in safe_scripts]:
            for tool, args in (("run_workflow", {"Script": script}),
                               ("run_command", {"CommandLine": "@'\n" + script + "\n'@ | python -B -"})):
                with self.subTest(script=script, tool=tool):
                    self.assertEqual(status_guard.handle_pre_tool_use({**base, "toolCall": {"name": tool, "args": args}})["decision"], expected)

    def test_17_workflow_dicts_dynamic_names_and_unreviewable_scripts(self):
        project = self.tmp_root / "workflow-project"
        project.mkdir()
        base = {"conversationId": "workflow-17", "cwd": str(project), "workspacePaths": [str(project)]}

        def call(args):
            return status_guard.handle_pre_tool_use({**base, "toolCall": {"name": "run_workflow", "args": args}})

        bad_scripts = (
            "name = 'write_file'\nargs = {'AbsolutePath': '../outside/x'}\ncall_tool(name, args)",
            "call_tool('write_file', {'Path': 'inside', 'Path': '../outside/x'})",
            "call_tool('write_file', {'Path': 'inside', **unknown_args})",
            "call_tool('write_file', {**unknown_args, 'Path': 'inside'})",
            "call_tool(unknown_name, {'Path': 'inside'})",
            "call_tool('write_file', unknown_args)",
            "call_tool('write_file', {'Path': get_path()})",
            "call_tool('run_command', {'CommandLine': get_command()})",
            "call_tool('run_workflow', {'Script': get_script()})",
            "call_tool('run_workflow', {'Script': \"open('../outside/x', 'w')\"})",
            "args = {'Path': 'inside'}\nargs['Path'] = '../outside/x'\ncall_tool('write_file', args)",
            "import os\nos.chdir('sub')\ncall_tool('write_file', {'FilePath': '../../outside/x'})",
        )
        for script in bad_scripts:
            with self.subTest(script=script):
                self.assertEqual(call({"Script": script})["decision"], "force_ask")
        for script in (
            "name = 'write_file'\nargs = {'Path': '../outside/x', 'Path': 'inside'}\ncall_tool(name, args)",
            "args = {'Path': 'inside'}\ncall_tool('write_file', {**args})",
            "call_tool('run_command', {'CommandLine': 'git status --short'})",
            "call_tool('read_file', {'AbsolutePath': '../outside/input'})",
            "call_tool('run_workflow', {'Script': 'print(1)'})",
        ):
            with self.subTest(script=script):
                self.assertEqual(call({"Script": script})["decision"], "allow")
        script_path = project / "script.py"
        script_path.write_text("if broken\n", encoding="utf-8")
        self.assertEqual(call({"ScriptPath": str(script_path)})["decision"], "force_ask")
        script_path.write_text("#" * 32, encoding="utf-8")
        with unittest.mock.patch.object(status_guard, "MAX_WORKFLOW_SCRIPT_BYTES", 16):
            self.assertEqual(call({"ScriptPath": str(script_path)})["decision"], "force_ask")
        for target in (project / "missing.py", project):
            self.assertEqual(call({"ScriptPath": str(target)})["decision"], "force_ask")
        with unittest.mock.patch.object(Path, "read_text", side_effect=OSError("unreadable")):
            hit = status_guard._detect_workflow_external_mutation(
                {"ScriptPath": str(script_path)}, str(project), str(project), [str(project)], [str(project)], [str(project)], False,
            )
            self.assertIsNotNone(hit)

    def test_18_duplicate_installer_flags_relative_cwd_and_original_tool_name(self):
        project = self.tmp_root / "fields-project"
        project.mkdir()
        (project / "sub").mkdir()
        base = {"conversationId": "fields-18", "cwd": str(project), "workspacePaths": [str(project)]}
        for flag in ("--codex-home", "--target-dir", "--codex-skills-dir"):
            for first, second in (("inside", "../outside"), ("../outside", "inside")):
                command = f"python -B install.py --codex-home inside --no-zotero {flag} {first} {flag}={second}"
                self.assertEqual(status_guard.handle_pre_tool_use({**base, "toolCall": {"name": "run_command", "args": {"CommandLine": command}}})["decision"], "force_ask")
        for tool in ("sed_file", "notebook_edit", "write_to_file"):
            for key in ("AbsolutePath", "absolute_path", "FilePath"):
                result = status_guard.handle_pre_tool_use({**base, "toolCall": {"tool_name": tool, "args": {key: "../outside/x"}}})
                self.assertEqual(result["decision"], "force_ask")
                self.assertIn(tool, result["reason"])
        for tool, key, script in (("run_command", "CommandLine", "touch ../inside"),
                                   ("run_workflow", "Script", "open('../inside', 'w')")):
            result = status_guard.handle_pre_tool_use({**base, "toolCall": {"tool_name": tool, "args": {"Cwd": "sub", key: script}}})
            self.assertEqual(result["decision"], "allow")

    def test_19_ast_match_captures(self):
        project = self.tmp_root / "match-project"
        project.mkdir()
        keys = [status_guard._normalize_cross_env_lexical(str(project))]

        def scan(script):
            return status_guard._scan_inline_python_code(script, str(project), keys, keys, False)

        for pattern, guard in (("p", ""), ("[*p]", ""), ("{'key': _, **p}", ""),
                               ("{'key': p}", " if open(p, 'w')")):
            script = "p = 'inside'\nmatch unknown:\n    case " + pattern + guard + ":\n        open(p, 'w')"
            with self.subTest(pattern=pattern, guard=guard):
                self.assertIsNotNone(scan(script))
        self.assertIsNone(scan("p = 'inside'\nmatch unknown:\n    case _:\n        open(p, 'w')"))
        self.assertIsNotNone(scan("p = 'inside'\ntry:\n    pass\nexcept* Exception as p:\n    open(p, 'w')"))

    def test_20_ast_string_replace_path_targets_and_links(self):
        project = self.tmp_root / "path-project"
        project.mkdir()
        base = {"conversationId": "batch1-path", "cwd": str(project), "workspacePaths": [str(project)]}
        bad = (
            "Path('inside').replace('../outside/x')", "Path('inside').replace(target='../outside/x')",
            "Path('inside').rename(target='../outside/x')", "Path('../outside/x').rename('inside')",
            "Path('../outside/link').symlink_to('inside')", "Path('../outside/link').hardlink_to('inside')",
            "Path('inside').rename(*targets)", "Path('inside').replace('inside2', **options)",
            "Path('inside').rename()",
        )
        safe = (
            "s = unknown_string(); s.replace('a', 'b')", "s = unknown_string(); s.replace('a', 'b', 1)",
            "s = unknown_string(); s.replace(old='a', new='b')", "s = unknown_string(); s.replace('a', new='b', count=1)",
            "Path('inside').rename(target='inside2')", "Path('inside').replace('inside2')",
            "Path('inside-link').symlink_to('../outside/input')", "Path('inside-link').hardlink_to('../outside/input')",
        )
        for script, expected in [(s, "force_ask") for s in bad] + [(s, "allow") for s in safe]:
            script = "from pathlib import Path\n" + script
            for tool, args in (("run_workflow", {"Script": script}),
                               ("run_command", {"CommandLine": "@'\n" + script + "\n'@ | python -B -"})):
                with self.subTest(script=script, tool=tool):
                    self.assertEqual(status_guard.handle_pre_tool_use({**base, "toolCall": {"name": tool, "args": args}})["decision"], expected)

    def test_21_ast_module_aliases_keywords_and_unpacked_write_arguments(self):
        project = self.tmp_root / "module-project"
        project.mkdir()
        keys = [status_guard._normalize_cross_env_lexical(str(project))]

        def scan(script):
            return status_guard._scan_inline_python_code(script, str(project), keys, keys, False)

        cases = [("os", name, "path='../outside/x'") for name in
                 ("chdir", "remove", "unlink", "rmdir", "removedirs", "mkdir", "makedirs", "truncate")]
        cases += [("os", name, args) for name in ("rename", "replace", "renames")
                  for args in ("src='inside', dst='../outside/x'", "src='../outside/x', dst='inside'")]
        cases += [("os", name, "src='inside', dst='../outside/link'") for name in ("symlink", "link")]
        cases += [("shutil", "rmtree", "path='../outside/x'"),
                  ("shutil", "move", "src='../outside/x', dst='inside'"),
                  ("shutil", "move", "src='inside', dst='../outside/x'"),
                  ("shutil", "make_archive", "base_name='../outside/x', format='zip'"),
                  ("shutil", "unpack_archive", "filename='input.zip', extract_dir='../outside/x'")]
        cases += [("shutil", name, "src='inside', dst='../outside/x'") for name in ("copy", "copy2", "copyfile", "copytree")]
        for module, name, args in cases:
            for header, fn in ((f"import {module} as m", "m." + name),
                               (f"from {module} import {name} as f", "f")):
                for call_args in (args, "*unknown_args", "**unknown_options"):
                    script = header + "\n" + fn + "(" + call_args + ")"
                    with self.subTest(script=script):
                        self.assertIsNotNone(scan(script))
                inside = header + "\n" + fn + "(" + args.replace("../outside/", "inside/") + ")"
                self.assertIsNone(scan(inside), inside)
        for header, fn in (("import os", "os.open"), ("import os as m", "m.open"),
                           ("from os import open as f", "f"), ("from os import open", "open")):
            for args in ("'../outside/x', os.O_WRONLY | os.O_CREAT", "path='../outside/x', flags=1",
                         "*unknown_args", "path='inside', **unknown_options"):
                self.assertIsNotNone(scan(header + "\n" + fn + "(" + args + ")"), (header, args))
            for args in ("'../outside/x', 0", "path='../outside/x', flags=0"):
                self.assertIsNone(scan(header + "\n" + fn + "(" + args + ")"), (header, args))
        for script in ("open(file='../outside/x', mode='w')", "open(*unknown_args)",
                       "open('../outside/x', *unknown_modes)", "open(file='inside', **unknown_options)"):
            self.assertIsNotNone(scan(script), script)
        for script in ("open(file='../outside/x', mode='rb')", "flags=0\nimport os\nos.open('../outside/x', flags)",
                       "import shutil\nshutil.copyfile(src='../outside/input', dst='inside')",
                       "import os\nos.link(src='../outside/input', dst='inside')",
                       "import shutil\nshutil.unpack_archive('input.zip')"):
            self.assertIsNone(scan(script), script)
        for value in (status_guard._AstModule("os"), status_guard._AstCallable("os.open")):
            self.assertNotIsInstance(value, str)
            expr = status_guard.ast.parse("m / 'inside'", mode="eval").body
            self.assertIn(status_guard._AST_DYNAMIC, status_guard._eval_ast_path_candidates(expr, {"m": frozenset((value,))}))

    def test_22_ast_tempfile_custom_dirs_defaults_and_aliases(self):
        project = self.tmp_root / "temp-project"
        project.mkdir()
        keys = [status_guard._normalize_cross_env_lexical(str(project))]

        def scan(script):
            return status_guard._scan_inline_python_code(script, str(project), keys, keys, False)

        for name, index in (("mkdtemp", 2), ("TemporaryDirectory", 2), ("mkstemp", 2), ("NamedTemporaryFile", 6)):
            for header, fn in (("import tempfile as t", "t." + name),
                               (f"from tempfile import {name} as make", "make")):
                prefix = "'w+', -1, None, None, '', 'tmp', " if index == 6 else "'', 'tmp', "
                for args in ("dir='../outside'", prefix + "'../outside'", "*unknown_args", "**unknown_options"):
                    script = header + "\n" + fn + "(" + args + ")"
                    with self.subTest(script=script):
                        self.assertIsNotNone(scan(script))
                for args in ("", "dir=None", "dir='inside'", prefix + "'inside'"):
                    script = header + "\n" + fn + "(" + args + ")"
                    self.assertIsNone(scan(script), script)
                expr = status_guard.ast.parse(fn + "(dir='../outside')", mode="eval").body
                bindings = {"t": frozenset((status_guard._AstModule("tempfile"),)),
                            "make": frozenset((status_guard._AstCallable("tempfile." + name),))}
                self.assertEqual(status_guard._eval_ast_path_candidates(expr, bindings), frozenset(("../outside",)))
                for args in ("dir=None", "*unknown_args", "**unknown_options"):
                    expr = status_guard.ast.parse(fn + "(" + args + ")", mode="eval").body
                    values = status_guard._eval_ast_path_candidates(expr, bindings)
                    if args == "dir=None":
                        self.assertTrue(all(isinstance(v, status_guard._AstTempPath) for v in values))
                    else:
                        self.assertIn(status_guard._AST_DYNAMIC, values)
        for header, fn in (("import tempfile as t", "t.gettempdir"),
                           ("from tempfile import gettempdir as where", "where")):
            self.assertIsNone(scan(header + "\nfrom pathlib import Path\nPath(" + fn + "()).joinpath('x').write_text('x')"))
        self.assertIsNone(scan("import tempfile\np = tempfile.mkdtemp()\nopen(p + '/x', 'w')"))
        self.assertIsNotNone(scan("import tempfile\np = tempfile.mkdtemp(dir='../outside')\nopen(p + '/x', 'w')"))

    def test_23_ast_lambda_decorators_handlers_and_comprehension_scopes(self):
        project = self.tmp_root / "scope-project"
        project.mkdir()
        base = {"conversationId": "batch1-scope", "cwd": str(project), "workspacePaths": [str(project)]}
        bad = ["(lambda p: open(p, 'w'))('../outside/x')", "f = lambda p: open(p, 'w')\nf('../outside/x')",
               "p = 'inside'\ntry:\n    pass\nexcept Exception as p:\n    open(p, 'w')"]
        bad += ["@decorate(open('../outside/x', 'w'))\n" + definition for definition in
                ("def f():\n    pass", "async def f():\n    pass", "class C:\n    pass")]
        bad += ["p = 'inside'\n" + comp for comp in (
            "[open(p, 'w') for p in paths]", "{open(p, 'w') for p in paths}",
            "{p: open(p, 'w') for p in paths}", "(open(p, 'w') for p in paths)",
            "[p for p in paths if open(p, 'w')]", "[q for p in paths for q in open(p, 'w')]",
        )]
        safe = ("(lambda p: open(p, 'w'))('inside')", "f = lambda p='inside': open(p, 'w')\nf()",
                "p = 'inside'\n[p for p in paths]\nopen(p, 'w')",
                "p = 'inside'\n{p: p for p in paths}\nopen(p, 'w')",
                "p = 'inside'\n[p for p in open(p, 'r')]\nopen(p, 'w')")
        for script, expected in [(s, "force_ask") for s in bad] + [(s, "allow") for s in safe]:
            for tool, args in (("run_workflow", {"Script": script}),
                               ("run_command", {"CommandLine": "@'\n" + script + "\n'@ | python -B -"})):
                with self.subTest(script=script, tool=tool):
                    self.assertEqual(status_guard.handle_pre_tool_use({**base, "toolCall": {"name": tool, "args": args}})["decision"], expected)

    def test_24_ast_scientific_exports_keyword_and_unpacking_targets(self):
        project = self.tmp_root / "export-project"
        project.mkdir()
        keys = [status_guard._normalize_cross_env_lexical(str(project))]

        def scan(script):
            return status_guard._scan_inline_python_code(script, str(project), keys, keys, False)

        calls = [("fig.savefig", "fname"), ("df.to_excel", "excel_writer")]
        calls += [("df." + name, keyword) for name in ("to_csv", "to_parquet", "to_feather", "to_pickle")
                  for keyword in ("path_or_buf", "path")]
        calls += [("np." + name, keyword) for name in ("save", "savez", "savez_compressed", "savetxt")
                  for keyword in ("file", "fname")]
        for fn, keyword in calls:
            for args in ("'../outside/x'", keyword + "='../outside/x'", "*unknown_args", "**unknown_options"):
                script = "import numpy as np\n" + fn + "(" + args + ")"
                self.assertIsNotNone(scan(script), script)
            self.assertIsNone(scan("import numpy as np\n" + fn + "(" + keyword + "='inside')"), fn)
        self.assertIsNotNone(scan("import numpy as arrays\narrays.save(file='../outside/x', arr=data)"))
        self.assertIsNone(scan("df.to_csv()\ndf.to_parquet(path=None)"))

    def test_25_ast_subprocess_keywords_depth_and_all_cwd_candidates(self):
        project = self.tmp_root / "process-project"
        project.mkdir()
        (project / "sub").mkdir()
        keys = [status_guard._normalize_cross_env_lexical(str(project))]

        def scan(script, depth=0):
            return status_guard._scan_inline_python_code(script, str(project), keys, keys, False, depth)

        for name in ("run", "Popen", "call", "check_call", "check_output"):
            for header, fn in (("import subprocess as sp", "sp." + name),
                               (f"from subprocess import {name} as launch", "launch")):
                for args in ("args='touch ../outside/x'", "command='touch ../outside/x'", "args=['touch', '../outside/x']",
                             "args='git status', cwd='../outside'", "*unknown_args", "**unknown_options"):
                    script = header + "\n" + fn + "(" + args + ")"
                    self.assertIsNotNone(scan(script), script)
                self.assertIsNone(scan(header + "\n" + fn + "(args='git status', cwd='sub')"))
        for script in ("import os as system\nsystem.system(command='touch ../outside/x')",
                       "from os import system as launch\nlaunch(command='touch ../outside/x')",
                       "import subprocess\nsubprocess.run(args='touch ../outside/x')"):
            self.assertIsNotNone(scan(script, depth=2), script)
        safe = "import subprocess\nsubprocess.run(args='git status', cwd='.' if condition else 'sub')"
        with unittest.mock.patch.object(status_guard, "_detect_command_external_mutation",
                                        wraps=status_guard._detect_command_external_mutation) as detect:
            self.assertIsNone(scan(safe))
            self.assertEqual({Path(call.args[1]).resolve() for call in detect.call_args_list}, {project.resolve(), (project / "sub").resolve()})
        self.assertIsNotNone(scan(safe.replace("git status", "touch ../outside/x")))
        self.assertIsNotNone(scan("import subprocess\nsubprocess.run(args='git status', cwd=unknown_cwd)"))
        self.assertIsNone(scan("import subprocess\nsubprocess.run(args='git status', cwd=None)"))

    def test_26_workflow_unpacking_all_cwds_bom_and_single_parse(self):
        project = self.tmp_root / "workflow-batch1"
        project.mkdir()
        (project / "sub").mkdir()
        keys = [status_guard._normalize_cross_env_lexical(str(project))]

        def scan(script):
            return status_guard._scan_workflow_python_code(script, str(project), keys, keys, False)

        for script in ("call_tool(*unknown_args)", "call_tool('write_file', {'Path': 'inside'}, **unknown_options)",
                       "call_tool(name='write_file', args={'Path': 'inside'}, *unknown_args)",
                       "call_tool(**{'name': 'write_file', 'args': {'Path': '../outside/x'}})",
                       "call_tool(*('write_file', {'Path': '../outside/x'}))",
                       "agent(**unknown_options)", "agent(**{'cwd': '../outside'})", "agent(**{'Cwd': '../outside'})",
                       "agent(**{'cwd': 'inside', **unknown_options})"):
            self.assertIsNotNone(scan(script), script)
        for script in ("call_tool(**{'name': 'write_file', 'args': {'Path': 'inside'}})",
                       "call_tool(*('write_file', {'Path': 'inside'}))", "agent(**{'cwd': 'inside'})",
                       "agent(**{'description': 'review'})"):
            self.assertIsNone(scan(script), script)
        script = "import os\nif condition:\n    os.chdir('sub')\ncall_tool('run_command', {'CommandLine': 'git status'})"
        with unittest.mock.patch.object(status_guard, "_detect_command_external_mutation",
                                        wraps=status_guard._detect_command_external_mutation) as detect:
            self.assertIsNone(scan(script))
            self.assertEqual({Path(call.args[1]).resolve() for call in detect.call_args_list}, {project.resolve(), (project / "sub").resolve()})
        self.assertIsNotNone(scan(script.replace("git status", "touch ../outside/x")))
        with unittest.mock.patch.object(status_guard.ast, "parse", wraps=status_guard.ast.parse) as parse:
            self.assertIsNone(scan("print(1)"))
            self.assertEqual(parse.call_count, 1)
        script_path = project / "bom.py"
        base = {"conversationId": "batch1-bom", "cwd": str(project), "workspacePaths": [str(project)]}
        for source, expected in (("print(1)", "allow"), ("open('../outside/x', 'w')", "force_ask")):
            script_path.write_text(source, encoding="utf-8-sig")
            result = status_guard.handle_pre_tool_use({**base, "toolCall": {"name": "run_workflow", "args": {"ScriptPath": str(script_path)}}})
            self.assertEqual(result["decision"], expected)

    def test_27_cd_host_paths_and_known_home_variables(self):
        project = self.tmp_root / "cd-project"
        project.mkdir()
        (project / "sub").mkdir()
        base = {"conversationId": "batch1-cd", "cwd": str(project), "workspacePaths": [str(project)]}

        def command(text):
            return status_guard.handle_pre_tool_use({**base, "toolCall": {"name": "run_command", "args": {"CommandLine": text}}})["decision"]

        self.assertEqual(command("cd sub && touch ok.txt"), "allow")
        self.assertEqual(command("cd sub && touch ../../outside/bad.txt"), "force_ask")
        for cd in ("chdir", "set-location"):
            self.assertEqual(command(cd + " sub; touch ok.txt"), "allow")
            self.assertEqual(command(cd + " sub; touch ../../outside/bad.txt"), "force_ask")
        fake_home = self.tmp_root / "home"
        with unittest.mock.patch.object(Path, "home", return_value=fake_home), \
                unittest.mock.patch.dict(os.environ, {"USERPROFILE": str(fake_home)}):
            for home in ("$HOME", "~", "%USERPROFILE%", "$env:USERPROFILE"):
                self.assertEqual(command("cd " + home + " && touch bad.txt"), "force_ask", home)
        if os.name == "nt":
            mounted = status_guard._normalize_cross_env_lexical(str(project / "sub"))
            self.assertEqual(status_guard._resolve_nearest_existing("ok.txt", mounted), (project / "sub" / "ok.txt").resolve())
            self.assertEqual(status_guard._resolve_nearest_existing(mounted + "/ok.txt", str(project)), (project / "sub" / "ok.txt").resolve())
            self.assertEqual(status_guard._host_path_string(mounted)[:2].upper(), project.drive.upper())
        else:
            self.assertEqual(status_guard._host_path_string("X:/Projects/work"), "/mnt/x/Projects/work")

    def test_28_installer_modes_value_flags_and_script_path_words(self):
        project = self.tmp_root / "installer-project"
        project.mkdir()
        base = {"conversationId": "batch1-installer", "cwd": str(project), "workspacePaths": [str(project)]}
        bad = (
            "python install.py --app both --target-dir inside --no-zotero",
            "python install.py --app antigravity --codex-home inside --no-zotero",
            "python /git/install.py", "python install.py --zotero-cmd --dry-run",
            "python install.py --zotero-cmd=--dry-run", "python install.py --app --probe-apps",
            "python install.py --app codex --codex-home inside", "python install.py --app unknown --target-dir inside --no-zotero",
            "python install.py --app both --codex-home inside --no-zotero",
            "python install.py --app codex --target-dir inside --no-zotero", "python install.py --zotero-cmd cat",
            "python install.py --zotero-cmd py_compile", "python install.py --codex-home= --no-zotero",
            "python install.py --codex-home inside --codex-skills-dir= --no-zotero",
        )
        bad += tuple("python install.py " + flag + " --dry-run" for flag in (
            "--target-dir", "--codex-home", "--codex-skills-dir", "--codex-handoff-mode", "--codex-handoff-compactions"))
        safe = (
            "python install.py --dry-run", "python install.py --probe-apps", "python -m py_compile install.py",
            "python install.py --target-dir inside --no-zotero", "python install.py --codex-skills-dir inside --no-zotero",
            "python install.py --app auto --codex-home inside --no-zotero",
            "python install.py --app antigravity --target-dir inside --no-zotero",
            "python install.py --app codex --codex-skills-dir inside --no-zotero",
            "python install.py --app both --target-dir inside --codex-home inside --no-zotero",
            "python install.py --app both --target-dir inside --codex-skills-dir inside --no-zotero",
        )
        for text, expected in [(s, "force_ask") for s in bad] + [(s, "allow") for s in safe]:
            with self.subTest(command=text):
                result = status_guard.handle_pre_tool_use({**base, "toolCall": {"name": "run_command", "args": {"CommandLine": text}}})
                self.assertEqual(result["decision"], expected)

    def test_29_polling_readonly_clauses_search_options_and_shell_wrappers(self):
        for text in ("./solver && tail -n 20 run.log", "tail -n 20 run.log && ./solver", "cat run.log | ./solver",
                     'rg "solver.log" src/', 'grep "solver.log" src/', 'sls -Encoding utf8 "solver.log" src/',
                     'bash -lc "./solver && tail -n 20 run.log"', "cat results", "cat result"):
            with self.subTest(command=text):
                self.assertEqual(status_guard.parse_run_command_evidence(text), (None, False, text))
        cases = [("grep \"INFO|ERROR\" output.txt", "output.txt"), ("bash -lc 'grep \"INFO|ERROR\" output.txt'", "output.txt"),
                 ('powershell -ExecutionPolicy Bypass -WindowStyle Hidden -Command "tail -n 20 run.log"', "run.log"),
                 ('pwsh -ep Bypass -w Hidden -Command "tail -n 20 run.log"', "run.log"),
                 ('tail -n 20 run.log | grep "INFO|ERROR"', "run.log")]
        cases += [("rg " + flag + ' "solver.log" ERROR output.txt', "output.txt") for flag in
                  ("-g", "--glob", "-t", "--type", "-A", "-B", "-C", "-m")]
        cases += [("rg " + flag + ' "solver.log" output.txt', "output.txt") for flag in ("-e", "--regexp", "-f", "--file")]
        cases += [('Select-String -Pattern "solver.log" -Path output.txt', "output.txt"),
                  ('sls -Pattern:"solver.log" output.txt', "output.txt"),
                  ('rg --regexp="solver.log" output.txt', "output.txt")]
        for text, target in cases:
            with self.subTest(command=text):
                self.assertEqual(status_guard.parse_run_command_evidence(text), (target, False, text))
        self.assertTrue(status_guard.is_evidence_file("results.json"))
        self.assertFalse(status_guard.is_evidence_file("results"))
        self.assertFalse(status_guard.is_evidence_file("result"))

    def test_30_relative_command_cwd_polling_uses_payload_or_workspace(self):
        project = self.tmp_root / "poll-project"
        project.mkdir()
        (project / "sub").mkdir()
        root_log = project / "run.log"
        sub_log = project / "sub" / "run.log"
        root_log.write_text("root\n", encoding="utf-8")
        sub_log.write_text("sub\n", encoding="utf-8")
        for with_payload_cwd in (True, False):
            base = {"conversationId": "batch1-poll-" + str(with_payload_cwd), "workspacePaths": [str(project)]}
            if with_payload_cwd:
                base["cwd"] = str(project)
            args = {"Cwd": "sub", "CommandLine": "tail -n 20 run.log"}
            payload = {**base, "toolCall": {"name": "run_command", "args": args}}
            self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "allow")
            self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "deny")
            root_log.write_text("changed root\n" + str(with_payload_cwd), encoding="utf-8")
            self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "deny")
            sub_log.write_text("changed sub\n" + str(with_payload_cwd), encoding="utf-8")
            self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "allow")
            for text in ('./solver && tail -n 20 run.log', 'rg "solver.log" src/'):
                other = {**base, "toolCall": {"name": "run_command", "args": {"Cwd": "sub", "CommandLine": text}}}
                self.assertEqual(status_guard.handle_pre_tool_use(other)["decision"], "allow")
                self.assertEqual(status_guard.handle_pre_tool_use(other)["decision"], "allow")
            for tool, args in (("run_command", {"Cwd": "sub", "CommandLine": "git status"}),
                               ("run_workflow", {"Cwd": "sub", "Script": "print(1)"})):
                with unittest.mock.patch.object(status_guard, "_check_polling_locked", return_value={"decision": "allow"}) as polling:
                    result = status_guard.handle_pre_tool_use({**base, "toolCall": {"name": tool, "args": args}})
                    self.assertEqual(result["decision"], "allow")
                    self.assertEqual(Path(polling.call_args.args[3]).resolve(), (project / "sub").resolve())

    @unittest.skipUnless(os.name == "nt", "验证 Windows NTFS 8.3 短路径归一化与边界门禁一致性")
    def test_31_windows_8dot3_short_temp_and_workspace_boundary(self):
        import ctypes

        long_base = self.tmp_root / "long_8dot3_boundary_dir"
        temp_dir = long_base / "Temp"
        proj_dir = long_base / "WorkspaceProject"
        (proj_dir / "sub").mkdir(parents=True)
        temp_dir.mkdir(parents=True)

        buf = ctypes.create_unicode_buffer(1024)
        if not ctypes.windll.kernel32.GetShortPathNameW(str(long_base), buf, 1024) or "~" not in buf.value:
            self.skipTest("当前卷未启用 NTFS 8.3 短文件名")
        short_base = Path(buf.value)
        short_temp = short_base / "Temp"
        short_proj = short_base / "WorkspaceProject"
        escape_link = temp_dir / "escape_junction"
        try:
            escape_link.symlink_to(long_base, target_is_directory=True)
        except OSError:
            import subprocess

            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "New-Item -ItemType Junction -Path $env:UG_JUNC -Target $env:UG_TGT | Out-Null"],
                env={**os.environ, "UG_JUNC": str(escape_link), "UG_TGT": str(long_base)},
                capture_output=True, timeout=10,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

        with unittest.mock.patch.object(status_guard.tempfile, "gettempdir", return_value=str(short_temp)):
            base = {"conversationId": "win-8dot3", "cwd": str(short_proj), "workspacePaths": [str(short_proj)]}
            for cmd, expected in (
                ("cd sub && touch ok.txt", "allow"),
                (f'python -c "open({str(proj_dir / "inside.txt")!r}, \'w\')"', "allow"),
                (f'python -c "open({str(temp_dir / "scratch.txt")!r}, \'w\')"', "allow"),
                (f'python -c "open({str(short_temp / "scratch2.txt")!r}, \'w\')"', "allow"),
                (f'python -c "open({str(short_temp / "escape_junction" / "bad.txt")!r}, \'w\')"', "force_ask"),
                (f'python -c "open({str(long_base / "outside.txt")!r}, \'w\')"', "force_ask"),
            ):
                res = status_guard.handle_pre_tool_use({**base, "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}})
                self.assertEqual(res["decision"], expected, cmd)

    def test_32_shell_control_wrappers_tight_redirect_and_cae_ast_paths(self) -> None:
        project = self.tmp_root / "proj32_root" / "solver_case"
        outside = self.tmp_root / "proj32_root" / "outside_sibling"
        project.mkdir(parents=True)
        outside.mkdir(parents=True)
        base = {"conversationId": "guard-32", "cwd": str(project), "workspacePaths": [str(project)]}
        out_posix = outside.as_posix()

        def decide(cmd: str) -> str:
            return status_guard.handle_pre_tool_use(
                {**base, "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}}
            )["decision"]

        for blocked_cmd in (
            f"if rm -rf {out_posix}; then echo done; fi",
            f"while test -d {out_posix}; do rm -rf {out_posix}; break; done",
            f"env -i FOO=bar rm -rf {out_posix}",
            f"env -C {out_posix} touch leaked.dat",
            "echo preflight && cd .. && rm -rf outside_sibling",
            f"echo payload>{out_posix}/tight.txt",
            f"echo payload&>{out_posix}/tight_both.txt",
            "echo $(echo $(echo $(echo $(echo $(ls)))))",
            f'py -3 -Bc "open({(out_posix + "/bad.vtk")!r}, \'w\')"',
        ):
            self.assertEqual(decide(blocked_cmd), "force_ask", blocked_cmd)

        for allowed_cmd in (
            "command -v rm && command -V python3",
            'python -Bc "from pathlib import Path; step = 12; (Path() / f\'sol_{step:04d}.vtk\').write_text(\'ok\')"',
            'python -c "from pathlib import Path; (Path(\'mesh\').resolve()).mkdir(exist_ok=True)"',
        ):
            self.assertEqual(decide(allowed_cmd), "allow", allowed_cmd)

    def test_33_handoff_env_sudo_command_unwrap_and_nested_headless_depth(self) -> None:
        import handoff_gate
        import session_context_loader

        project = self.tmp_root / "proj33"
        outside = self.tmp_root / "outside33"
        project.mkdir()
        outside.mkdir()

        # 1) CAE_HARNESS_DEPTH=2 多层后台无头嵌套时，Antigravity 项目外写操作必须直接 deny 而非弹框
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "2"}):
            nested_res = status_guard.handle_pre_tool_use({
                "conversationId": "depth-2-conv",
                "cwd": str(project),
                "workspacePaths": [str(project)],
                "toolCall": {"name": "write_file", "args": {"Path": str(outside / "leak.txt"), "Content": "x"}},
            })
            self.assertEqual(nested_res["decision"], "deny")

        # 2) drain/freeze 阶段阻断 env -u / sudo -u 包裹的 git push，放行 command -v 只读查询
        cid = "handoff-unwrap-33"
        tp = self.tmp_root / "tp33.jsonl"
        _append_jsonl(tp, {"type": "USER_INPUT", "step_index": 0, "content": "请整理交接"})
        session_context_loader.handle_pre_invocation({"conversationId": cid, "transcriptPath": str(tp)})
        state_dir = self.plugin_data / "state"
        gs = handoff_gate.load_gate_state(state_dir, cid)
        gs["phase"] = "freeze"
        handoff_gate.save_gate_state(state_dir, cid, gs)

        def freeze_cmd(cmd: str) -> str:
            return status_guard.handle_pre_tool_use({
                "conversationId": cid,
                "cwd": str(project),
                "workspacePaths": [str(project)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
            })["decision"]

        self.assertEqual(freeze_cmd("env -u GIT_SSH git push origin main"), "deny")
        self.assertEqual(freeze_cmd("sudo -u root git push origin main"), "deny")
        self.assertEqual(freeze_cmd("command -v git"), "allow")

    def test_34_powershell_encoded_cmd_aliases_gnu_target_dir_and_clause_cwd(self) -> None:
        import base64

        parent_root = self.tmp_root / "proj34_parent"
        project = parent_root / "solver_ws"
        outside = parent_root / "outside_neighbor"
        project.mkdir(parents=True)
        outside.mkdir(parents=True)
        out_posix = outside.as_posix()
        base = {"conversationId": "guard-34", "cwd": str(project), "workspacePaths": [str(project)]}

        def decide(cmd: str) -> str:
            return status_guard.handle_pre_tool_use(
                {**base, "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}}
            )["decision"]

        # 1) PowerShell -EncodedCommand / -ec Base64 拆壳检查与坏编码保守拦截
        ps_bad = base64.b64encode(f"Remove-Item -Force '{out_posix}/secret.dat'".encode("utf-16le")).decode("ascii")
        ps_good = base64.b64encode("Get-ChildItem -Name .".encode("utf-16le")).decode("ascii")
        self.assertEqual(decide(f"powershell -NoProfile -EncodedCommand {ps_bad}"), "force_ask")
        self.assertEqual(decide(f"pwsh -ec {ps_good}"), "allow")
        self.assertEqual(decide("powershell -EncodedCommand !!!not_base64!!!"), "force_ask")

        # 2) PowerShell 写删别名拦截（rd / ri / ni / cpi）与 sc.exe 只读服务查询放行
        for ps_alias_cmd in (
            f"rd {out_posix}/cache_dir",
            f"ri {out_posix}/old.vtk",
            f"ni {out_posix}/created.txt",
            f"cpi local.txt {out_posix}/copied.txt",
        ):
            self.assertEqual(decide(ps_alias_cmd), "force_ask", ps_alias_cmd)
        self.assertEqual(decide("sc query Spooler"), "allow")

        # 3) GNU cp/mv -t / --target-directory 越界拦截与 -T 项目内放行
        self.assertEqual(decide(f"cp -t {out_posix} mesh.msh"), "force_ask")
        self.assertEqual(decide(f"mv --target-directory={out_posix} mesh.msh"), "force_ask")
        self.assertEqual(decide("cp -T src_mesh.msh dst_mesh.msh"), "allow")

        # 4) 非首句切换目录后的重定向/内联 Python 拦截，以及 sys.executable 子进程递归 AST 拦截
        self.assertEqual(decide("echo step1 && cd .. && echo leaked > outside_neighbor/leak.txt"), "force_ask")
        self.assertEqual(decide("echo step1 && cd .. && python -c \"open('outside_neighbor/leak.txt', 'w')\""), "force_ask")
        self.assertEqual(
            decide("python -c \"import subprocess, sys; subprocess.run([sys.executable, '-c', \\\"open('../outside_neighbor/x.txt', 'w')\\\"])\""),
            "force_ask",
        )


class TestHookProcessGuard(unittest.TestCase):
    def test_noninteractive_defaults_and_installer_registration(self):
        import install
        from _lib import process_guard

        original = {"PAGER": "", "HWLOC_COMPONENTS": "custom", "EXTRA": "kept"}
        self.assertEqual(process_guard.apply_noninteractive_env(original), {
            "GIT_PAGER": "cat", "PAGER": "", "LESS": "-FRX", "GCM_INTERACTIVE": "never",
            "HWLOC_COMPONENTS": "custom", "EXTRA": "kept",
        })
        self.assertEqual(original, {"PAGER": "", "HWLOC_COMPONENTS": "custom", "EXTRA": "kept"})
        self.assertEqual(process_guard.apply_noninteractive_env({})["HWLOC_COMPONENTS"], "-gl")
        self.assertIn("process_guard.py", install.HOOK_LIB_FILES)

    def test_import_is_inert_and_each_cli_installs_self_guard(self):
        import subprocess

        script = """
import contextlib, io, signal, sys, threading
from unittest import mock
sys.path.insert(0, sys.argv[1])
with mock.patch.object(threading, 'Timer') as timer, mock.patch.object(signal, 'setitimer', create=True) as alarm:
    import status_guard, handoff_gate, reply_repeat_guard, session_context_loader
    timer.assert_not_called()
    alarm.assert_not_called()
for module in (status_guard, handoff_gate, reply_repeat_guard, session_context_loader):
    with mock.patch.object(module, 'install_hook_self_guard') as guard, mock.patch.object(sys, 'argv', ['hook', '--help']), contextlib.redirect_stdout(io.StringIO()):
        try:
            module.main()
        except SystemExit as exc:
            assert exc.code == 0
        guard.assert_called_once_with(module.HOOKS_DIR)
"""
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script, str(HOOKS_DIR)],
                              capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_deadline_exits_with_log_on_local_platform(self):
        import subprocess

        script = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from _lib import process_guard
process_guard.user_words.get_runtime_tunables = lambda *args: {'hook_safety': {'wall_timeout_sec': 0.05}}
process_guard.install_hook_self_guard(Path(sys.argv[1]))
time.sleep(5)
raise AssertionError('hook exceeded its configured deadline')
"""
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script, str(HOOKS_DIR)],
                              capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("hook wall-clock timeout", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_posix_limits_never_reduce_mapped_memory_or_raise_existing_limits(self):
        from _lib import process_guard

        mock = unittest.mock
        resource = mock.Mock(RLIMIT_AS=9, RLIM_INFINITY=-1)
        resource.getrlimit.return_value = (-1, -1)
        with mock.patch.dict(sys.modules, {"resource": resource}), \
                mock.patch("builtins.open", mock.mock_open(read_data="256 20 0\n")), \
                mock.patch.object(process_guard.os, "sysconf", return_value=4096, create=True):
            cap = 2 * 1024**2
            process_guard._limit_address_space(cap)
            resource.setrlimit.assert_called_once_with(resource.RLIMIT_AS, (cap, -1))
            resource.setrlimit.reset_mock()
            process_guard._limit_address_space(cap // 2)
            resource.getrlimit.return_value = (cap - 1, cap - 1)
            process_guard._limit_address_space(cap)
            resource.setrlimit.assert_not_called()
            resource.getrlimit.return_value = (-1, -1)
            resource.setrlimit.side_effect = OSError("unsupported RLIMIT_AS")
            process_guard._limit_address_space(cap)

        with mock.patch.object(process_guard.os, "name", "posix"), \
                mock.patch.object(process_guard, "signal") as signals, \
                mock.patch.object(process_guard, "_limit_address_space") as limit, \
                mock.patch.object(user_words, "get_runtime_tunables", return_value={}) as config:
            process_guard.install_hook_self_guard(HOOKS_DIR)
            config.assert_called_once_with("loop_guards", HOOKS_DIR)
            limit.assert_called_once_with(1024 * 1024**2)
            self.assertEqual(signals.signal.call_args.args[0], signals.SIGALRM)
            signals.setitimer.assert_called_once_with(signals.ITIMER_REAL, 12)
            signals.reset_mock()
            config.return_value = {"hook_safety": {"max_rss_mib": float("inf"), "wall_timeout_sec": 0.5}}
            process_guard.install_hook_self_guard(HOOKS_DIR)
            signals.setitimer.assert_called_once_with(signals.ITIMER_REAL, 0.5)
            signals.reset_mock()
            with mock.patch.object(process_guard.threading, "current_thread", return_value=object()):
                process_guard.install_hook_self_guard(HOOKS_DIR)
            signals.signal.assert_not_called()
            signals.setitimer.assert_not_called()


class TestDispatchAndBillingGuards(unittest.TestCase):
    def setUp(self):
        try:
            self.temp = tempfile.TemporaryDirectory(prefix="guards-dispatch-")
        except OSError:
            cache_dir = (REPO_ROOT / ".pytest_cache" / "guards_dispatch").resolve()
            cache_dir.mkdir(parents=True, exist_ok=True)
            self.temp = tempfile.TemporaryDirectory(prefix="guards-dispatch-", dir=cache_dir)
        self.addCleanup(self.temp.cleanup)
        sandbox_root = Path(self.temp.name).resolve()
        self.root = sandbox_root / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.fake_home = sandbox_root / "home"
        self.fake_home.mkdir(parents=True, exist_ok=True)
        self.state = self.root / "state"
        self.logs = self.root / "logs"
        self.project = self.root / "project"
        self.project.mkdir()
        self.trace = self.root / "transcript.jsonl"
        clean_env = _scrub_host_env(
            HOME=str(self.fake_home),
            USERPROFILE=str(self.fake_home),
            USER_GUARD_STATE_DIR=str(self.state),
            USER_GUARD_LOGS_DIR=str(self.logs),
            CAE_PLAN_STATE_DIR=str(self.state / "dispatch_plans"),
            USER_GUARD_ENFORCE_TICKET_GATE="1",
            USER_GUARD_DISABLE_TICKET_GATE="0",
            CAE_HARNESS_DEPTH="",
        )
        self.env = unittest.mock.patch.dict(os.environ, clean_env, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self._home_patch = unittest.mock.patch.object(Path, "home", return_value=self.fake_home)
        self._home_patch.start()
        self.addCleanup(self._home_patch.stop)
        _append_jsonl(self.trace, {"type": "USER_INPUT", "step_index": 1, "content": "检查工程"})

    def pre(self, name, args=None, sid="fixture"):
        return status_guard.handle_pre_tool_use({"conversationId": sid,
            "cwd": str(self.project), "transcriptPath": str(self.trace),
            "toolCall": {"name": name, "args": args or {}}})

    def approve(self, channel="native_subagent", sid="fixture", expires=None, status="APPROVED", count=1):
        directory = self.state / "dispatch_plans"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "ticket-fixture.json").write_text(json.dumps({"ticket_id": "ticket-fixture",
            "session_id": sid, "status": status, "expires_at": expires or time.time() + 3600,
            "streams": [{"stream_id": "S" + str(i + 1), "channel": channel} for i in range(count)]}), encoding="utf-8")

    def test_custom_plan_directory_ticket_is_command_scoped(self):
        self.approve(channel="cae_harness_headless")
        custom = self.project / "custom plans"
        custom.mkdir()
        source = self.state / "dispatch_plans/ticket-fixture.json"
        (custom / source.name).write_bytes(source.read_bytes())
        source.unlink()
        command = 'python cae_harness.py batch --plan-dir "custom plans" --ticket ticket-fixture'
        self.assertEqual(self.pre("run_command", {"CommandLine": command})["decision"], "allow")
        for changed in (command.replace("ticket-fixture", "missing"), command.replace("custom plans", "missing plans"),
                        command + " && python cae_harness.py batch --ticket ticket-fixture"):
            self.assertEqual(self.pre("run_command", {"CommandLine": changed})["decision"], "deny")
        self.assertEqual(user_words.candidate_dispatch_plan_dirs(self.state, (custom,))[0], custom.resolve())
        with unittest.mock.patch.object(user_words, "_is_reparse_or_link", side_effect=lambda path: path == custom):
            self.assertNotIn(custom.resolve(), user_words.candidate_dispatch_plan_dirs(self.state, (custom,)))
        for field, value in (("status", "PENDING"), ("expires_at", time.time() - 1), ("session_id", "other")):
            ticket = json.loads((custom / source.name).read_text(encoding="utf-8"))
            ticket[field] = value
            (custom / source.name).write_text(json.dumps(ticket), encoding="utf-8")
            self.assertEqual(self.pre("run_command", {"CommandLine": command})["decision"], "deny")
            self.approve(channel="cae_harness_headless")
            (custom / source.name).write_bytes(source.read_bytes())
            source.unlink()

    def test_review_without_target_checks_current_directory_size(self):
        for i in range(3):
            (self.project / f"source{i}.py").write_bytes(b"value = 1\n")
        command = "python cae_harness.py task --kind review"
        self.assertEqual(self.pre("run_command", {"CommandLine": command})["decision"], "deny")
        self.assertEqual(self.pre("run_command", {"CommandLine": command + " --dry-run"})["decision"], "allow")
        self.approve(channel="cae_harness_headless")
        self.assertEqual(self.pre("run_command", {"CommandLine": command + " --ticket ticket-fixture"})["decision"], "allow")
        small = self.project / "small"
        small.mkdir()
        self.assertEqual(self.pre("run_command", {"CommandLine": command, "Cwd": str(small)})["decision"], "allow")

    def test_heavy_bill_four_columns_preserve_fields_and_escaping(self):
        entry = {"receipt_file": "receipt|all.json", "token_usage_summary": {"total_tokens": 42},
                 "streams": [{"stream_id": "S1", "channel": "native_subagent", "engine": "fixture-engine",
                              "model": "fixture-model", "status": "ok", "succeeded": True,
                              "token_usage": {"input_tokens": 12, "output_tokens": 30}, "receipt_file": "stream|one.json"}]}
        text = reply_repeat_guard._render_heavy_bill([entry])
        rows = [line for line in text.splitlines() if line.startswith("|")]
        self.assertEqual(rows[0], "| 流号 | 通道与模型 | 执行结果 | Token 明细与回执路径 |")
        self.assertTrue(all(line.endswith("|") and len(re.split(r"(?<!\\)\|", line)[1:-1]) == 4 for line in rows))
        for value in ("S1", "native_subagent", "fixture-engine", "fixture-model", "成功 / ok", '"input_tokens": 12',
                      '"output_tokens": 30', r"stream\|one.json", 'Token 汇总：{"total_tokens": 42}；回执：receipt|all.json'):
            self.assertIn(value, text)

    def test_bare_cli_and_readonly_self_checks(self):
        for command in ("codex exec work", "claude -p work", "claude --print work",
                        "dsh --profile headless work", "agy task work",
                        "VAR=fixture codex exec work", "bash -lc 'claude -p work'",
                        "python cae_harness.py probe; codex exec work",
                        "cmd /c codex exec work", "cmd.exe /d /s /c codex exec work",
                        "cmd /c call codex exec work", "call codex exec work", "start /b codex exec work",
                        'start "" /b codex exec work', 'cmd /c start "fixture" /b codex exec work',
                        'cmd.exe /d /s /c "codex exec work"',
                        "wsl.exe -e codex exec work", "wsl --exec claude -p work",
                        "wsl -d Ubuntu -u root --cd /tmp -- codex exec work",
                        "wsl --distribution Ubuntu --user root --exec codex exec work",
                        "sudo -u root codex exec work", "sudo --user=root -- codex exec work",
                        "timeout --signal TERM -k 5 30 nohup nice -n 10 codex exec work",
                        "sudo -u root bash -lc 'codex exec work'"):
            with self.subTest(command=command):
                result = self.pre("run_command", {"CommandLine": command})
                self.assertEqual(result["decision"], "deny")
                self.assertIn("声明窗口", result["reason"])
        for command in ("codex --version", "claude --help", "dsh models", "agy auth status",
                        "agy plugin validate", "codex exec --help", "echo codex exec",
                        "echo cae_harness.py batch", "python cae_harness.py probe"):
            self.assertEqual(self.pre("run_command", {"CommandLine": command})["decision"], "allow", command)
        for key, value in (("CAE_HARNESS_DEPTH", "2"), ("USER_GUARD_DISABLE_TICKET_GATE", "1")):
            with unittest.mock.patch.dict(os.environ, {key: value}):
                self.assertEqual(self.pre("run_command", {"CommandLine": "codex exec work"})["decision"], "allow")

    def test_native_ticket_count_turn_reset_and_ticket_validity(self):
        # v3.0 D1: 同端原生只读多路直接放行；未获用户原生斜杠指示的同端可写编排走宿主 ask 确认（而非外置 deny）；
        # 若已存在对应通道的 APPROVED 票据则直接核销放行并在容量耗尽后回到 ask。
        no_trace = {"conversationId": "native-offline", "toolCall": {"name": "run_workflow", "args": {"Script": "print(1)"}}}
        with unittest.mock.patch.dict(os.environ, {"USER_GUARD_ENFORCE_TICKET_GATE": "0"}):
            self.assertEqual(status_guard.handle_pre_tool_use(no_trace)["decision"], "ask")
        # 同端只读子代理（单路与多路并行）均直接放行
        self.assertEqual(self.pre("invoke_subagent", {"TypeName": "readonly-reader"})["decision"], "allow")
        self.assertEqual(self.pre("invoke_subagent", {"TypeName": "readonly-auditor"})["decision"], "allow")
        self.assertEqual(self.pre("invoke_subagent", {"TypeName": "research"})["decision"], "allow")
        # 未授权同端可写编排统一返回 ask（交宿主权限确认），不再强制 deny
        for tool, args in (("run_workflow", {}), ("swarm", {"action": "add"}),
                           ("invoke_subagent", {"TypeName": "self"}), ("spawn_agent", {}), ("Agent", {"subagent_type": "general-purpose"})):
            self.assertEqual(self.pre(tool, args)["decision"], "ask", (tool, args))
        self.approve(channel="cae_harness_headless")
        self.assertEqual(self.pre("run_workflow")["decision"], "ask")
        self.approve(expires=time.time() - 1)
        self.assertEqual(self.pre("run_workflow")["decision"], "ask")
        self.approve(status="PENDING")
        self.assertEqual(self.pre("run_workflow")["decision"], "ask")
        self.approve(sid="bob")
        self.assertEqual(self.pre("run_workflow")["decision"], "ask")
        self.approve(channel="native_workflow")
        self.assertEqual(self.pre("run_workflow")["decision"], "allow")
        self.assertEqual(self.pre("run_workflow")["decision"], "ask")
        self.assertEqual(self.pre("swarm", {"action": "add"})["decision"], "ask")
        self.assertEqual(self.pre("invoke_subagent", {"TypeName": "self"})["decision"], "ask")
        _append_jsonl(self.trace, {"type": "USER_INPUT", "step_index": 7, "content": "下一项"})
        (self.state / "dispatch_plans/ticket-fixture.json").unlink()
        self.assertEqual(self.pre("invoke_subagent", {"TypeName": "readonly-reader"})["decision"], "allow")
        with unittest.mock.patch.object(status_guard, "_heavy_min_streams", return_value=3):
            self.assertEqual(self.pre("invoke_subagent", {"TypeName": "research"})["decision"], "allow")
            self.assertEqual(self.pre("invoke_subagent", {"TypeName": "research"})["decision"], "allow")

    def test_harness_heavy_and_offline_fixture_switch(self):
        for command in ("batch", "gate", "audit", "task --kind code", "task --kind=code"):
            result = self.pre("run_command", {"CommandLine": "python -B cae_harness.py " + command})
            self.assertEqual(result["decision"], "deny", command)
            self.assertIn("14 项", result["reason"])
        for flags in ("batch --dry-run", "task --kind review"):
            self.assertEqual(self.pre("run_command", {"CommandLine": "python cae_harness.py " + flags})["decision"], "allow")
        payload = {"conversationId": "offline", "cwd": str(self.project),
                   "toolCall": {"name": "run_command", "args": {"CommandLine": "python cae_harness.py gate"}}}
        with unittest.mock.patch.dict(os.environ, {"USER_GUARD_ENFORCE_TICKET_GATE": "0"}):
            self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "allow")
            payload["transcriptPath"] = str(self.trace)
            self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "deny")
        self.approve(channel="cae_harness_headless")
        self.assertEqual(self.pre("run_command", {"CommandLine": "python cae_harness.py batch"})["decision"], "deny")
        for flags in ("gate --ticket missing", "gate --ticket ticket-fixture", "batch --ticket=ticket-fixture"):
            self.assertEqual(self.pre("run_command", {"CommandLine": "python cae_harness.py " + flags})["decision"],
                             "deny" if "missing" in flags else "allow")
        self.approve(channel="native_subagent")
        self.assertEqual(self.pre("run_command", {"CommandLine": "python cae_harness.py gate --ticket ticket-fixture"})["decision"], "deny")

    def test_heavy_task_timeout_uses_dynamic_profile_and_explicit_ticket(self):
        profile = {"runtime_tunables": {"dispatch_confirmation": {"heavy_max_light_timeout_sec": 40}}}
        with unittest.mock.patch.object(status_guard.user_words, "load_fleet_profile", return_value=profile):
            for flags, expected in (("--timeout 40", "allow"), ("--timeout=41", "deny"), ("--timeout 41 --ticket missing", "deny")):
                self.assertEqual(self.pre("run_command", {"CommandLine": "python cae_harness.py task --kind review " + flags})["decision"], expected)
            self.approve(channel="cae_harness_headless")
            self.assertEqual(self.pre("run_command", {"CommandLine": "python cae_harness.py task --timeout 41 --ticket ticket-fixture"})["decision"], "allow")

    def test_followup_enforces_task_boundaries_and_validates_explicit_tickets(self):
        def decision(flags):
            return self.pre("run_command", {"CommandLine": "python -B cae_harness.py followup " + flags})["decision"]

        profile = {"runtime_tunables": {"dispatch_confirmation": {"heavy_max_light_timeout_sec": 40}}}
        with unittest.mock.patch.object(user_words, "load_fleet_profile", return_value=profile):
            for flags, expected in (("--kind review --timeout 40", "allow"), ("--kind=code --timeout 40", "deny"),
                                    ("--timeout=41", "deny"), ("--timeout 41 --dry-run", "allow"),
                                    ("--timeout 40 --ticket missing", "deny"), ("--timeout 40 --ticket=", "deny")):
                with self.subTest(flags=flags):
                    self.assertEqual(decision(flags), expected)
            for case in ({"status": "PENDING"}, {"sid": "other-session"}, {"expires": time.time() - 1}):
                self.approve(channel="cae_harness_headless", **case)
                self.assertEqual(decision("--timeout 40 --ticket ticket-fixture"), "deny")
            self.approve(channel="native_subagent")
            self.assertEqual(decision("--timeout 40 --ticket ticket-fixture"), "deny")
            self.approve(channel="cae_harness_headless")
            self.assertEqual(decision("--timeout 40 --ticket=ticket-fixture"), "allow")
            self.assertEqual(decision("--timeout 41 --ticket ticket-fixture"), "allow")
            for index in range(3):
                (self.project / f"follow{index}.py").write_text("x=1", encoding="utf-8")
            self.assertEqual(decision("--timeout 40 --target ."), "deny")
            self.assertEqual(decision("--timeout 40 --target . --ticket ticket-fixture"), "allow")
            ro_receipt = self.project / "ro_receipt.json"
            rw_receipt = self.project / "rw_receipt.json"
            ro_receipt.write_text(json.dumps({"readonly": True, "invocation": {"provider_session_id": "sid-ro"}}), encoding="utf-8")
            rw_receipt.write_text(json.dumps({"readonly": False, "invocation": {"provider_session_id": "sid-rw"}}), encoding="utf-8")
            self.assertEqual(decision(f'--receipt "{ro_receipt}" --timeout 40 --task clarify'), "allow")
            self.approve(channel="cae_harness_headless", status="PENDING")
            self.assertEqual(decision(f'--receipt "{rw_receipt}" --timeout 40 --task fix'), "deny")
            self.approve(channel="cae_harness_headless")
            self.assertEqual(decision(f'--receipt "{rw_receipt}" --timeout 40 --ticket ticket-fixture --task fix'), "allow")
            harness_mod = status_guard._load_harness_metrics_module(status_guard._resolve_cae_harness_script(HOOKS_DIR))
            parsed = harness_mod.build_arg_parser().parse_args([
                "followup", "--receipt", str(rw_receipt), "--ticket", "ticket-fixture",
                "--session-id", "sess-1", "--user-prompt", "fix", "--dry-run", "--retry-quota", "--task", "fix",
            ])
            self.assertEqual(parsed.ticket, "ticket-fixture")
            self.assertTrue(parsed.dry_run and parsed.retry_quota)

    def test_v1181_unpaged_git_pty_guard_and_general_project_hook_introspection_block(self):
        denied_cmds = (
            "git log -1 --stat",
            "git diff src/solver.py",
            "git diff 2>/dev/null",
            "wsl -d Ubuntu-24.04 -e git show HEAD",
            "systemd-run --user --same-dir --pipe --wait -p MemoryMax=4G bash -c 'git status -sb\ngit log -1 --stat'",
        )
        for cmd in denied_cmds:
            with self.subTest(denied=cmd):
                res = self.pre("run_command", {"CommandLine": cmd})
                self.assertEqual(res["decision"], "deny")
                self.assertIn("--no-pager", res["reason"])
        allowed_cmds = (
            "git --no-pager log -1 --stat",
            "git -P diff src/solver.py",
            "git -c core.pager=cat show HEAD",
            "GIT_PAGER=cat git log -1 --stat",
            "git log -1 --stat | cat",
            "git diff > patch.txt",
            "git diff --quiet",
            "git diff --exit-code",
            "sha=$(git log -1 --format=%H) && echo $sha",
            "git status -sb",
            "systemd-run --user --pipe --wait -E GIT_PAGER=cat bash -c 'git log -1 --stat'",
        )
        for cmd in allowed_cmds:
            with self.subTest(allowed=cmd):
                self.assertEqual(self.pre("run_command", {"CommandLine": cmd})["decision"], "allow")
        fake_hook = self.project / ".gemini/config/plugins/user-guard/hooks/reply_repeat_guard.py"
        is_file = Path.is_file

        def standalone_project_file(path):
            # 临时目录设在仓内时，模拟通用课题目录的独立祖先链。
            return path != REPO_ROOT / "install.py" and is_file(path)

        with unittest.mock.patch.object(Path, "is_file", standalone_project_file):
            res_hook = self.pre("read_file", {"Path": str(fake_hook)})
            self.assertEqual(res_hook["decision"], "deny")
            self.assertIn("无需读取门禁钩子源码", res_hook["reason"])
            self.assertEqual(self.pre("read_file", {"Path": str(self.project / "sess_user_words.md")})["decision"], "allow")
        up_res = status_guard.handle_pre_tool_use({
            "conversationId": "session-fixture",
            "cwd": str(REPO_ROOT),
            "workspacePaths": [str(REPO_ROOT)],
            "transcriptPath": str(self.project / "trace.jsonl"),
            "toolCall": {"name": "read_file", "args": {"Path": str(fake_hook)}},
        })
        self.assertEqual(up_res["decision"], "allow")

    def test_wp8_default_timeout_and_target_metrics_match_heavy_limits(self):
        profile = json.loads((HOOKS_DIR.parent / "skills/cae-harness/fleet_profile.json").read_text(encoding="utf-8"))
        tunables = profile["runtime_tunables"]
        config = tunables["dispatch_confirmation"]
        self.assertEqual(config["heavy_max_light_timeout_sec"], tunables["headless_dispatch"]["default_timeout_sec"])
        command = "python cae_harness.py task --kind review"
        with unittest.mock.patch.object(status_guard.user_words, "load_fleet_profile", return_value=profile):
            self.assertEqual(self.pre("run_command", {"CommandLine": command})["decision"], "allow")
            tunables["headless_dispatch"]["default_timeout_sec"] = config["heavy_max_light_timeout_sec"] + 1
            self.assertEqual(self.pre("run_command", {"CommandLine": command})["decision"], "deny")
            self.assertEqual(self.pre("run_command", {"CommandLine": command + " --timeout 60"})["decision"], "allow")
            tunables["headless_dispatch"]["default_timeout_sec"] = config["heavy_max_light_timeout_sec"]
            for index in range(config["heavy_max_light_files"]):
                (self.project / (str(index) + ".py")).write_text("x=1", encoding="utf-8")
            relative = command + " --target ."
            self.assertEqual(self.pre("run_command", {"CommandLine": relative})["decision"], "allow")
            extra = self.project / "extra.py"
            extra.write_text("x=1", encoding="utf-8")
            self.assertEqual(self.pre("run_command", {"CommandLine": relative})["decision"], "deny")
            self.assertEqual(self.pre("run_command", {"CommandLine": relative + " --dry-run"})["decision"], "allow")
            extra.unlink()
            large = self.project / "large.py"
            large.write_bytes(b"x" * (config["heavy_max_light_tokens"] * 3))
            single = command + ' --target="' + str(large) + '"'
            self.assertEqual(self.pre("run_command", {"CommandLine": single})["decision"], "allow")
            large.write_bytes(large.read_bytes() + b"x")
            self.assertEqual(self.pre("run_command", {"CommandLine": single})["decision"], "deny")
            self.approve(channel="cae_harness_headless")
            self.assertEqual(self.pre("run_command", {"CommandLine": single + " --ticket ticket-fixture"})["decision"], "allow")

    def test_native_ticket_capacity_is_per_channel(self):
        self.approve(channel="native_subagent", count=2)
        for _ in range(2):
            self.assertEqual(self.pre("spawn_agent", {"agent_type": "self"})["decision"], "allow")
        self.assertEqual(self.pre("Agent", {"subagent_type": "general-purpose"})["decision"], "ask")
        self.assertEqual(self.pre("run_workflow")["decision"], "ask")
        self.approve(channel="native_swarm")
        self.assertEqual(self.pre("swarm", {"action": "add"})["decision"], "allow")
        self.assertEqual(self.pre("swarm", {"action": "add"})["decision"], "ask")

    def test_native_swarm_stream_weight_counts_tasks_and_n(self):
        self.approve(channel="native_swarm", count=2)
        self.assertEqual(self.pre("swarm", {"action": "add", "name": "w", "tasks": ["a", "b", "c"]})["decision"], "ask")
        self.assertEqual(self.pre("swarm", {"action": "add", "name": "w", "n": 3})["decision"], "ask")
        self.assertEqual(self.pre("swarm", {"action": "add", "name": "w", "tasks": ["a", "b"]})["decision"], "allow")
        self.assertEqual(self.pre("swarm", {"action": "add", "name": "w2"})["decision"], "ask")

        self.approve(channel="native_swarm", sid="swarm-n-sess", count=2)
        self.assertEqual(self.pre("swarm", {"action": "add", "name": "w", "n": 2}, sid="swarm-n-sess")["decision"], "allow")
        self.assertEqual(self.pre("swarm", {"action": "add", "name": "w2", "n": 1}, sid="swarm-n-sess")["decision"], "ask")

    def test_path_regressions_and_invalid_session(self):
        outside = self.root / "outside"
        outside.mkdir()
        for command in ("touch data.txt", "VAR=../fixture touch data.txt", "pushd ../outside && touch data.txt",
                        "sed --in-place s/a/b/ data.txt", "robocopy ../project . data.txt /MIR"):
            with self.subTest(command=command):
                self.assertEqual(self.pre("run_command", {"Cwd": "../outside", "CommandLine": command})["decision"], "force_ask")
        for command in ("pushd ../outside && touch data.txt", "VAR=../fixture touch ../outside/data.txt"):
            self.assertEqual(self.pre("run_command", {"CommandLine": command})["decision"], "force_ask")
        self.assertEqual(status_guard._normalize_cross_env_lexical("//host/share/.."), "//host/share")
        self.assertEqual(status_guard._normalize_cross_env_lexical("//host/share/../../file"), "//host/share/file")
        self.assertEqual(status_guard._extract_clause_path_targets(
            ["robocopy", "source", "../outside", "*.py", "/R:0", "/MIR"], True, "robocopy"), ["../outside"])
        with unittest.mock.patch.object(status_guard.user_words, "session_state_lock", side_effect=AssertionError("非法会话不得加锁")):
            self.assertEqual(self.pre("read_file", {"Path": "data.py"}, "../outside")["decision"], "allow")

    def test_state_logs_and_temp_resolved_exemptions(self):
        physical = self.root / "physical"
        physical.mkdir()
        link = self.root / "state-link"
        try:
            link.symlink_to(physical, target_is_directory=True)
        except OSError:
            # Windows 无软链接权限时核对目录联接等价的解析差异。
            original = status_guard._resolve_nearest_existing
            def resolve(raw, base, *, from_shell=False):
                if str(raw).startswith(str(link)):
                    return physical / Path(str(raw)).relative_to(link)
                return original(raw, base, from_shell=from_shell)
            patch = unittest.mock.patch.object(status_guard, "_resolve_nearest_existing", side_effect=resolve)
        else:
            patch = unittest.mock.patch.object(status_guard, "_resolve_nearest_existing", wraps=status_guard._resolve_nearest_existing)
        with patch:
            for field in ("state", "logs", "temp"):
                state = link if field == "state" else self.state
                logs = link if field == "logs" else self.logs
                with unittest.mock.patch.object(status_guard.tempfile, "gettempdir", return_value=str(link) if field == "temp" else tempfile.gettempdir()):
                    _, lexical, resolved, _, cwd = status_guard._collect_boundary_context({"cwd": str(self.project)}, state, logs)
                    for target in (link / "guard.json", physical / "guard.json"):
                        allowed = status_guard._is_write_target_allowed(str(target), cwd, lexical, resolved)
                        if field == "state":
                            self.assertFalse(allowed, f"守卫状态目录及其解析别名不可豁免: {target}")
                        else:
                            self.assertTrue(allowed, str(target))

    def test_codex_pretool_protocol(self):
        import subprocess
        script = HOOKS_DIR / "status_guard.py"
        # Codex PreToolUse 不支持 "ask"（上游会报钩子错误并 fail-open），因此高危越界按 fail-closed "deny" 拦截
        for command, expected in (("codex exec work", "deny"), ("touch ../outside/data", "deny"), ("python --version", None)):
            payload = {"session_id": "codex-fixture", "tool_name": "exec_command", "tool_input": {"cmd": command}, "cwd": str(self.project)}
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), "--client", "codex",
                                     "--state-dir", str(self.state), "--log-dir", str(self.logs)],
                                    input=json.dumps(payload), text=True, encoding="utf-8", capture_output=True, check=True, timeout=15)
            response = json.loads(result.stdout)
            if expected:
                specific = response["hookSpecificOutput"]
                self.assertEqual(specific["hookEventName"], "PreToolUse")
                self.assertEqual(specific["permissionDecision"], expected)
            else:
                self.assertEqual(response, {})

    def completion(self, sid):
        directory = self.state / "heavy_completions"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (sid + ".json")
        path.write_text(json.dumps([{"run_id": sid, "reported_to_user": False,
            "receipt_file": str(self.root / "receipt.json"), "all_succeeded": False,
            "token_usage_summary": {"input_tokens": 20, "output_tokens": 6, "total_tokens": 26},
            "streams": [{"stream_id": "S1", "engine": "fixture", "model": "inherit", "succeeded": True, "status": "ok",
                         "token_usage": {"input_tokens": 10, "output_tokens": 3, "total_tokens": 13}},
                        {"stream_id": "S2", "engine": "fixture", "model": "inherit", "succeeded": False, "status": "timeout",
                         "token_usage": {"input_tokens": 10, "output_tokens": 3, "total_tokens": 13}}]}]), encoding="utf-8")
        return path

    def stop(self, client, sid, reply, active=False):
        if client == "antigravity":
            _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": time.time_ns(), "content": reply})
            return reply_repeat_guard.handle_stop_repeat_guard({"conversationId": sid, "transcriptPath": str(self.trace),
                "terminationReason": "model_stop", "continuationActive": active})
        return reply_repeat_guard.handle_claude_stop_repeat_guard({"_client": client, "session_id": sid,
            "transcript_path": str(self.trace), "last_assistant_message": reply, "stop_hook_active": active}, self.state, self.logs)

    def test_all_clients_missing_each_bill_element_once_and_mark_reported(self):
        for client in ("antigravity", "claude", "codex"):
            for index, reply in enumerate(("S1 成功，S2 超时；回执 receipt.json", "Token 26；回执 receipt.json", "S1 成功，S2 超时；Token 26",
                                           "完成；Token 1；回执稍后补", "S1 完成；Token 26；回执 receipt.json",
                                           "S1 完成，S2 超时；Token 26；回执稍后补",
                                           "S10 成功，S2 超时；Token 26；回执 receipt.json",
                                           "S1 成功，S2 超时；Token 26；回执 old_receipt.json.bak",
                                           "S1 成功，S2 超时；Token 26；回执 receipt.json.bak")):
                sid = client + str(index)
                ledger = self.completion(sid)
                with self.subTest(client=client, reply=reply):
                    blocked = self.stop(client, sid, reply)
                    self.assertEqual(blocked["decision"], "continue" if client == "antigravity" else "block")
                    for detail in ("S1", "S2", "timeout", "13", "26", str(self.root / "receipt.json")):
                        self.assertIn(detail, blocked["reason"])
                    self.assertNotIn("reason", self.stop(client, sid, reply, active=True))
                    self.assertNotIn("reason", self.stop(client, sid, reply))
                    self.assertFalse(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])
                    self.assertNotIn("reason", self.stop(client, sid, "S1 成功，S2 超时；Token 26；回执 receipt.json"))
                    self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

    def test_incomplete_bill_cannot_be_reported_as_all_successful(self):
        for index, (status, claim) in enumerate(zip(
                ("failed", "timeout", "partial", "invalid_output", "verification_failed", "scope_violation"),
                ("全部成功", "全部完成", "全数通过", "all succeeded", "all completed", "all passed"))):
            with self.subTest(status=status):
                sid = f"failed-bill-{index}"
                ledger = self.completion(sid)
                entries = json.loads(ledger.read_text(encoding="utf-8"))
                entries[0]["streams"][1].update(status=status, token_usage={
                    "input_tokens": 10, "output_tokens": 3, "total_tokens": 13,
                    "usage_source": "cli_partial_on_timeout",
                })
                user_words.atomic_write_json(ledger, entries)
                reply = f"S1、S2 {claim}。没有失败。已完成汇总。Token 26。回执 receipt.json"
                blocked = self.stop("antigravity", sid, reply)
                self.assertEqual(blocked["decision"], "continue")
                for detail in ("含未成功的任务", status, '"total_tokens": 13', "cli_partial_on_timeout"):
                    self.assertIn(detail, blocked["reason"])
                self.assertEqual(self.stop("antigravity", sid, reply), {"decision": "allow"})
                self.assertFalse(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])
                corrected = f"S1 成功，S2 部分完成，状态 {status}，Token 26，回执 receipt.json"
                self.assertEqual(self.stop("antigravity", sid, corrected, active=True), {"decision": "allow"})
                self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

    def test_partial_test_rerun_cannot_be_reported_as_full_pass_across_clients(self):
        cases = (
            ("antigravity", "Ran 20 tests in 1s\n\nFAILED (failures=1)", "Ran 9 tests in 0.2s\n\nOK", "20 项测试全部通过"),
            ("codex", "=== 2 failed, 18 passed in 1s ===", "\x1b[32m3 passed in 0.2s\x1b[0m", "20 passed"),
            ("claude", "Test Summary: | Pass  Fail  Total  Time\nSuite | 19  1  20  1.0s",
             "Test Summary: | Pass  Total  Time\nLocal | 3  3  0.2s", "全套测试全绿"),
        )
        for client, failed, passed, claim in cases:
            with self.subTest(client=client):
                sid = f"suite-{client}"
                self.trace.write_text("", encoding="utf-8")
                if client == "codex":
                    _append_jsonl(self.trace, {"type": "session_meta", "payload": {"id": sid, "source": "cli"}})
                if client == "claude":
                    _append_jsonl(self.trace, {"type": "user", "sessionId": sid,
                                               "message": {"role": "user", "content": "检查测试结果"}})
                for output in (failed, passed):
                    if client == "antigravity":
                        row = {"type": "GENERIC", "tool_result": {"output": output}}
                    elif client == "codex":
                        row = {"type": "response_item", "payload": {"type": "function_call_output", "output": output}}
                    else:
                        row = {"type": "user", "sessionId": sid, "message": {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": "shell", "content": [{"type": "text", "text": output}]},
                        ]}}
                    _append_jsonl(self.trace, row)
                first = self.stop(client, sid, claim)
                self.assertEqual(first["decision"], "continue" if client == "antigravity" else "block")
                self.assertIn("待复跑的全量回归", first["reason"])
                self.assertNotIn("reason", self.stop(client, sid, "全量单测全部通过"))

    def test_suite_claim_uses_only_current_tool_results_and_strict_size_thresholds(self):
        full_fail = "Ran 20 tests in 1s\n\nFAILED (failures=1)"
        local_pass = "2 passed in 0.1s"
        allowed_cases = (
            ("19-failed", [full_fail.replace("20", "19"), local_pass], "全量单测全部通过"),
            ("exact-half", [full_fail, "10 passed in 0.2s"], "全量单测全部通过"),
            ("full-rerun", [full_fail, local_pass, "Ran 21 tests in 1s\n\nOK"], "全量单测全部通过"),
            ("different-count", [full_fail, local_pass], "120 passed"),
            ("quoted-claim", [full_fail, local_pass], "> 全量单测全部通过\n以上是待核对的旧记载。"),
            ("prior-turn", [full_fail, None, local_pass], "全量单测全部通过"),
            ("honest-claim", [full_fail, local_pass], "20 项测试未全部通过，2 项局部补测全部通过"),
            ("honest-no-rerun", [full_fail], "20 项测试未全绿，存在 1 项失败"),
        )
        for name, outputs, claim in allowed_cases:
            with self.subTest(allowed=name):
                self.trace.write_text("", encoding="utf-8")
                for index, output in enumerate(outputs):
                    row = ({"type": "USER_INPUT", "content": "开始新回合"} if output is None else
                           {"type": "TOOL_RESULT", "content": output})
                    _append_jsonl(self.trace, dict(row, step_index=index))
                self.assertEqual(self.stop("antigravity", f"suite-{name}", claim), {"decision": "allow"})
        # S2-H2 收紧：全量套件失败后未复跑或复跑发生在失败之前，不得宣称全套测试全绿/全部通过
        blocked_cases = (
            ("no-local", [full_fail], "20 项测试全绿"),
            ("wrong-order", [local_pass, full_fail], "20 passed"),
        )
        for name, outputs, claim in blocked_cases:
            with self.subTest(blocked=name):
                self.trace.write_text("", encoding="utf-8")
                for index, output in enumerate(outputs):
                    _append_jsonl(self.trace, {"type": "TOOL_RESULT", "content": output, "step_index": index})
                resp = self.stop("antigravity", f"suite-blk-{name}", claim)
                self.assertEqual(resp["decision"], "continue")
                self.assertIn("尚未有全量复跑通过记录", resp["reason"])
        self.trace.write_text("", encoding="utf-8")
        _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "source": "MODEL", "content": full_fail})
        _append_jsonl(self.trace, {"type": "TOOL_RESULT", "content": local_pass})
        self.assertEqual(self.stop("antigravity", "suite-quoted-log", "全量单测全部通过"), {"decision": "allow"})

    def test_wp8_native_stream_identifier_word_boundaries(self):
        native = {"native": True, "turn_key": "turn", "receipt_file": str(self.trace),
                  "streams": [{"stream_id": "S1", "native_id": "agent1", "engine": "readonly-reader"},
                              {"stream_id": "S2", "native_id": "agent2", "engine": "readonly-auditor"}]}
        with unittest.mock.patch.object(reply_repeat_guard, "_native_completion_bill", return_value=native):
            # 默认 advisory 模式不硬阻断同端原生账单
            self.assertIsNone(reply_repeat_guard._check_heavy_report_locked(
                {}, self.state, "native-boundary-adv", "turn", "S10 成功，S2 成功", "block"
            ))
            # 显式 enforce 模式严格校验原生流号边界并记录已汇报集合
            with unittest.mock.patch.object(reply_repeat_guard, "NATIVE_BILL_GATE_MODE", "enforce"):
                blocked = reply_repeat_guard._check_heavy_report_locked({}, self.state, "native-boundary", "turn",
                    "S10 成功，S2 成功；Token 26；子代理日志见轨迹", "block")
                self.assertEqual(blocked["decision"], "block")
                accepted = reply_repeat_guard._check_heavy_report_locked({}, self.state, "native-boundary", "turn",
                    "S1 成功，S2 成功；Token 26；子代理日志见轨迹", "block")
                self.assertIsNone(accepted)
                saved = json.loads((self.state / "native-boundary_heavy_report_guard.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["reported_native_ids"], ["agent1", "agent2"])

    def test_native_workflow_and_subagents_completion_not_start_handles(self):
        for index in range(2):
            _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "invoke_subagent", "id": "call-" + str(index), "args": {"TypeName": "readonly-reader"}}]})
            _append_jsonl(self.trace, {"type": "GENERIC", "tool_result": {"call_id": "call-" + str(index)},
                "content": 'Created the following subagent: ' + json.dumps({"conversationId": "agent-" + str(index), "logAbsoluteUri": str(self.root / ("agent-" + str(index) + ".jsonl"))})})
        self.assertIsNone(reply_repeat_guard._native_completion_bill({"transcriptPath": str(self.trace)}))
        for index in range(2):
            _append_jsonl(self.trace, {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>\n[Message] sender=agent-" + str(index) + " content=核对完成\n</SYSTEM_MESSAGE>"})
        # 默认 advisory 不硬拦截同端原生子代理汇报；显式 enforce 保持逐项补全约束
        self.assertEqual(self.stop("antigravity", "native-adv", "核对完成")["decision"], "allow")
        with unittest.mock.patch.object(reply_repeat_guard, "NATIVE_BILL_GATE_MODE", "enforce"):
            response = self.stop("antigravity", "native", "核对完成")
            self.assertEqual(response["decision"], "continue")
            self.assertIn("未单独暴露 Token 整数", response["reason"])
            self.assertIn("agent-0.jsonl", response["reason"])
            self.assertNotIn("reason", self.stop("antigravity", "native", "两路完成；未单独暴露 Token 整数；子代理日志在轨迹中"))
            self.assertNotIn("reason", self.stop("antigravity", "native", "已汇报"))
            _append_jsonl(self.trace, {"type": "USER_INPUT", "step_index": 20, "content": "执行工作流"})
            _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "tool_calls": [{"id": "workflow", "name": "run_workflow", "args": {}}]})
            _append_jsonl(self.trace, {"type": "GENERIC", "tool_result": {"call_id": "workflow"}, "content": "完成"})
            self.assertEqual(self.stop("antigravity", "native", "已结束")["decision"], "continue")

    def test_single_task_receipt_binding_and_single_swarm_bill(self):
        for command in ("task", "gate", "batch"):
            sid = "single-" + command
            ledger = self.completion(sid)
            entries = json.loads(ledger.read_text(encoding="utf-8"))
            entries[0]["streams"] = entries[0]["streams"][:1]
            entries[0]["streams"][0]["model"] = "fixture-model"
            entries[0]["subcommand"] = command
            ledger.write_text(json.dumps(entries), encoding="utf-8")
            self.assertIn("reason", self.stop("antigravity", sid, "完成；Token 1；回执稍后补"))
            self.stop("antigravity", sid, "fixture-model 成功；Token 13；回执 receipt.json")
            reported = json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"]
            self.assertEqual(reported, command in ("task", "gate"))
            if not reported:
                self.stop("antigravity", sid, "S1 成功；Token 13；回执 receipt.json")
                self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])
        _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "tool_calls": [{
            "id": "swarm-call", "name": "swarm", "args": {"action": "add", "TypeName": "readonly-reader"}}]})
        _append_jsonl(self.trace, {"type": "GENERIC", "tool_result": {"call_id": "swarm-call"}, "content": "完成"})
        bill = reply_repeat_guard._native_completion_bill({"transcript_path": str(self.trace)})
        self.assertEqual(bill["streams"][0]["channel"], "native_swarm")

    def test_background_task_notice_does_not_reset_short_wait_counter(self):
        for index in range(3):
            _append_jsonl(self.trace, {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>\n[Message] sender=fixture/task-42 content=Task finished\n</SYSTEM_MESSAGE>"})
            result = self.stop("antigravity", "wait-fixture", "后台任务还在运行，继续等待。")
        self.assertEqual(result["decision"], "continue")

    def test_native_claude_and_codex_returns_and_codex_stop_cli(self):
        import subprocess

        for client in ("claude", "codex"):
            self.trace.write_text("", encoding="utf-8")
            if client == "claude":
                _append_jsonl(self.trace, {"type": "user", "message": {"role": "user", "content": "核对文件"}})
            else:
                _append_jsonl(self.trace, {"type": "response_item", "payload": {
                    "type": "message", "role": "user", "content": [{"type": "input_text", "text": "核对文件"}]}})
            for index in range(2):
                key = "call-" + str(index)
                if client == "claude":
                    _append_jsonl(self.trace, {"type": "assistant", "message": {"content": [{
                        "type": "tool_use", "id": key, "name": "Agent", "input": {"subagent_type": "readonly-reader"}}]}})
                    _append_jsonl(self.trace, {"type": "user", "message": {"content": [{
                        "type": "tool_result", "tool_use_id": key, "content": "核对完成"}]},
                        "toolUseResult": {"status": "completed", "agentId": "agent-" + str(index),
                                          "usage": {"total_tokens": 8}}})
                else:
                    _append_jsonl(self.trace, {"type": "response_item", "payload": {
                        "type": "function_call", "name": "functions.spawn_agent", "call_id": key,
                        "arguments": json.dumps({"agent_type": "readonly-reader"})}})
                    _append_jsonl(self.trace, {"type": "response_item", "payload": {
                        "type": "function_call_output", "call_id": key,
                        "output": json.dumps({"agent_id": "agent-" + str(index)})}})
            if client == "codex":
                self.assertIsNone(reply_repeat_guard._native_completion_bill({"transcript_path": str(self.trace)}))
                _append_jsonl(self.trace, {"type": "response_item", "payload": {
                    "type": "function_call_output", "call_id": "wait-call", "output": json.dumps({"status": {
                        "agent-0": {"completed": "核对完成"}, "agent-1": {"failed": "核对失败"}}})}})
            # 默认 advisory 不硬拦截原生子代理账单；显式 enforce 保持三端拦截与补全
            self.assertNotIn("decision", self.stop(client, "native-adv-" + client, "核对完成"))
            with unittest.mock.patch.object(reply_repeat_guard, "NATIVE_BILL_GATE_MODE", "enforce"):
                response = self.stop(client, "native-" + client, "核对完成")
                self.assertEqual(response["decision"], "block", client)
                self.assertIn(str(self.trace.resolve()), response["reason"])
                if client == "claude":
                    self.assertIn('"total_tokens": 16', response["reason"])
                else:
                    self.assertIn("失败", response["reason"])
                self.assertNotIn("reason", self.stop(client, "native-" + client,
                    "两路完成返回；Token 未单独暴露整数；子代理轨迹见 transcript.jsonl"))

        self.completion("cli-fixture")
        payload = {"session_id": "cli-fixture", "transcript_path": str(self.trace), "last_assistant_message": "结束"}
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HOOKS_DIR / "reply_repeat_guard.py"),
                                 "--client", "codex", "--state-dir", str(self.state), "--log-dir", str(self.logs)],
                                input=json.dumps(payload), text=True, encoding="utf-8", capture_output=True, check=True, timeout=15)
        self.assertEqual(json.loads(result.stdout)["decision"], "block")

    def test_handoff_allow_still_requires_completion_bill(self):
        self.completion("handoff-bill")
        for stage in ("drain", "freeze"):
            sid = "handoff-bill-" + stage
            ledger = self.completion(sid)
            with unittest.mock.patch.object(reply_repeat_guard.handoff_gate, "check_stop_handoff_locked", return_value={"decision": "allow"}):
                result = self.stop("antigravity", sid, "交接完成")
                self.assertEqual(result["decision"], "continue")
                self.assertIn("receipt.json", result["reason"])
                self.assertNotIn("reason", self.stop("antigravity", sid, "S1 成功，S2 超时；Token 26；回执 receipt.json"))
            self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

    def test_single_writable_and_cross_turn_async_native_completion(self):
        for client in ("antigravity", "claude", "codex"):
            with self.subTest(client=client):
                self.trace.write_text("", encoding="utf-8")
                if client == "antigravity":
                    _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "tool_calls": [
                        {"id": "write-call", "name": "invoke_subagent", "args": {"TypeName": "self"}}]})
                    _append_jsonl(self.trace, {"type": "GENERIC", "tool_result": {"call_id": "write-call"},
                        "content": 'Created the following subagent: {"conversationId":"writer"}'})
                    later_user = {"type": "USER_INPUT", "content": "补充要求"}
                    done = {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>\n[Message] sender=writer content=完成\n</SYSTEM_MESSAGE>"}
                elif client == "claude":
                    _append_jsonl(self.trace, {"type": "assistant", "message": {"content": [{
                        "type": "tool_use", "id": "write-call", "name": "Agent", "input": {"subagent_type": "general-purpose"}}]}})
                    _append_jsonl(self.trace, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "write-call"}]},
                        "toolUseResult": {"status": "async_launched", "agentId": "writer"}})
                    later_user = {"type": "user", "message": {"content": "补充要求"}}
                    _append_jsonl(self.trace, {"type": "assistant", "message": {"content": [{
                        "type": "tool_use", "id": "wait-call", "name": "TaskOutput", "input": {"task_id": "writer"}}]}})
                    done = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "wait-call", "content": "完成"}]},
                        "toolUseResult": {"status": "completed"}}
                else:
                    _append_jsonl(self.trace, {"type": "response_item", "payload": {"type": "function_call", "call_id": "write-call",
                        "name": "functions.spawn_agent", "arguments": json.dumps({"agent_type": "self"})}})
                    _append_jsonl(self.trace, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "write-call",
                        "output": json.dumps({"agent_id": "writer"})}})
                    later_user = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "补充要求"}]}}
                    done = {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "wait-call",
                        "output": json.dumps({"status": {"writer": {"completed": "完成"}}})}}
                _append_jsonl(self.trace, later_user)
                self.assertIsNone(reply_repeat_guard._native_completion_bill({"transcript_path": str(self.trace)}))
                _append_jsonl(self.trace, done)
                sid = "async-writer-" + client
                with unittest.mock.patch.object(reply_repeat_guard, "NATIVE_BILL_GATE_MODE", "enforce"):
                    result = self.stop(client, sid, "完成；Token 1；回执稍后补")
                    expected_decision = "continue" if client == "antigravity" else "block"
                    self.assertEqual(result["decision"], expected_decision, client)
                    self.assertIn("write", result["reason"])
                    self.assertNotIn("reason", self.stop(client, sid, "1 路完成；Token 无法统计；子代理日志见 transcript.jsonl"))
                    state = json.loads((self.state / (sid + "_heavy_report_guard.json")).read_text(encoding="utf-8"))
                    self.assertIn("write-call", state["reported_native_ids"])
                    _append_jsonl(self.trace, later_user)
                    self.assertNotIn("reason", self.stop(client, sid, "已汇报"))

    def test_native_call_id_idempotence_and_identical_user_turns(self):
        # 同端只读子代理直接放行；可写原生子代理的 APPROVED 票据核销按 call_id 幂等且超额回到 ask
        ro_payload = {"conversationId": "idempotent", "transcriptPath": str(self.trace),
                      "tool_use_id": "ro-1", "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader"}}}
        self.assertEqual(status_guard.handle_pre_tool_use(ro_payload)["decision"], "allow")
        self.approve(channel="native_subagent", sid="idempotent", count=1)
        payload = {"conversationId": "idempotent", "transcriptPath": str(self.trace),
                   "tool_use_id": "first", "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "self"}}}
        for _ in range(2):
            self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "allow")
        payload["tool_use_id"] = "second"
        self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "ask")
        _append_jsonl(self.trace, {"type": "USER_INPUT", "step_index": 1, "content": "/teamwork 检查工程"})
        self.assertEqual(status_guard.handle_pre_tool_use(payload)["decision"], "allow")

    def test_async_workflow_completion_and_same_turn_single_correction(self):
        payload = {"transcriptPath": str(self.trace)}
        with unittest.mock.patch.object(reply_repeat_guard, "NATIVE_BILL_GATE_MODE", "enforce"):
            for index in range(2):
                key = "workflow-" + str(index)
                _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "tool_calls": [
                    {"id": key, "name": "run_workflow", "args": {}}]})
                _append_jsonl(self.trace, {"type": "GENERIC", "tool_result": {"call_id": key},
                    "content": "Command is running in background with ID: task-" + str(index)})
                if index == 0:
                    self.assertIsNone(reply_repeat_guard._native_completion_bill(payload))
                _append_jsonl(self.trace, {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>\n[Message] sender=fixture/task-" +
                    str(index) + " content=Task finished\n</SYSTEM_MESSAGE>"})
                response = self.stop("antigravity", "async", "执行结束")
                if index == 0:
                    self.assertEqual(response["decision"], "continue")
                else:
                    self.assertNotIn("reason", response)
            # 子代理返回可能在宿主中形成新的消息步骤，同一用户回合仍只能补正一次。
            _append_jsonl(self.trace, {"type": "SYSTEM_MESSAGE", "content":
                "<SYSTEM_MESSAGE>\n[Message] sender=fixture content=核对完成\n</SYSTEM_MESSAGE>"})
            self.assertNotIn("reason", self.stop("antigravity", "async", "执行结束"))

    @unittest.skipUnless(os.name == "nt", "Windows 路径 API 缓冲扩容边界")
    def test_long_path_api_resizes_when_required_size_equals_capacity(self):
        calls = []
        def expand(raw, buffer, capacity):
            calls.append(capacity)
            if len(calls) == 1:
                return capacity
            buffer.value = "C:\\fixture\\long-path"
            return len(buffer.value)
        with unittest.mock.patch.object(status_guard, "_WIN_GET_LONG_PATH", side_effect=expand):
            self.assertEqual(status_guard._win_expand_short_path("C:\\fixture\\LONG~1"), "C:\\fixture\\long-path")
        self.assertEqual(len(calls), 2)


    def test_v1152_wrapper_flags_uv_run_dispatch_and_polling_unwrapping(self):
        for cmd in (
            'env -u FOO codex exec "task"',
            'env -i claude -p "task"',
            'env -S "codex exec task"',
            'command -p dsh --profile headless "task"',
            'uv run codex exec "task"',
            'uv run --python 3.11 python3 tools/cae_harness.py gate --worker role:code',
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.pre("run_command", {"CommandLine": cmd})["decision"], "deny")
        self.assertEqual(self.pre("run_command", {"CommandLine": "command -v codex"})["decision"], "allow")
        self.assertEqual(status_guard.parse_run_command_evidence("env -u LC_ALL cat build.log")[0], "build.log")
        self.assertEqual(status_guard.parse_run_command_evidence("sudo -u root tail -n 20 run.log")[0], "run.log")

    def test_v1152_codex_stop_turn_reset_subagent_skip_and_heavy_ok_word_boundary(self):
        # 1) Codex 第 2 轮未刷盘短等待不得卡在第 1 轮 step，且日志记录真实 client="codex"
        rollout = self.root / "rollout-main.jsonl"
        for row in (
            {"type": "session_meta", "payload": {"id": "codex-main-1", "source": "cli", "cwd": str(self.project)}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "第一轮"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "第一轮完整实质回复结论。"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "第二轮"}]}},
        ):
            _append_jsonl(rollout, row)
        _, empty_step, empty_reply, _ = reply_repeat_guard._codex_turn_reply({"session_id": "codex-main-1", "transcript_path": str(rollout)})
        self.assertIsNone(empty_step)
        self.assertEqual(empty_reply, "")
        decisions = []
        for idx in range(3):
            resp = reply_repeat_guard.handle_claude_stop_repeat_guard(
                {"_client": "codex", "session_id": "codex-main-1", "transcript_path": str(rollout), "last_assistant_message": "正在等待编译完成，请稍候..."},
                state_dir=self.state, logs_dir=self.logs,
            )
            decisions.append(resp.get("decision"))
            _append_jsonl(rollout, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": f"c{idx}", "output": "running"}})
        self.assertEqual(decisions, [None, None, "block"])
        log_rows = [json.loads(line) for line in (self.logs / "lifecycle.log").read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertTrue(any(r.get("event") == "Stop:reply_repeat_guard" and r.get("client") == "codex" for r in log_rows))
        # 2) Codex 子代理 rollout 必须跳过主会话 Stop 门禁
        sub_rollout = self.root / "rollout-sub.jsonl"
        _append_jsonl(sub_rollout, {"type": "session_meta", "payload": {"id": "codex-sub-1", "source": "subagent", "parent_thread_id": "codex-main-1", "cwd": str(self.project)}})
        for _ in range(4):
            sub_resp = reply_repeat_guard.handle_claude_stop_repeat_guard(
                {"_client": "codex", "session_id": "codex-sub-1", "transcript_path": str(sub_rollout), "last_assistant_message": "正在等待编译完成，请稍候..."},
                state_dir=self.state, logs_dir=self.logs,
            )
            self.assertEqual(sub_resp, {})
        # 3) 重负载单流 task 状态 "ok" 不得因命中 "tokens" 子串而绕过模型与流号绑定
        ledger = self.completion("single-ok-sub")
        entries = json.loads(ledger.read_text(encoding="utf-8"))
        entries[0]["streams"] = [{"stream_id": "S1", "engine": "codex", "model": "fixture-target-model", "succeeded": True, "status": "ok", "token_usage": {"total_tokens": 120}}]
        entries[0]["subcommand"] = "task"
        ledger.write_text(json.dumps(entries), encoding="utf-8")
        wrong_model_resp = self.stop("codex", "single-ok-sub", "验证已完成，共消耗 120 tokens，回执 receipt.json（使用 wrong-other-model）。")
        self.assertEqual(wrong_model_resp.get("decision"), "block")
        self.assertFalse(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])
        right_model_resp = self.stop("codex", "single-ok-sub", "fixture-target-model 验证已完成，共消耗 120 tokens，回执 receipt.json。")
        self.assertEqual(right_model_resp, {})
        self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])


    def test_v1152_wrapper_bypasses_blocked_in_boundary_and_handoff_gate(self):
        with tempfile.TemporaryDirectory() as td:
            td_root = Path(td).resolve()
            ws = td_root / "workspace"
            ws.mkdir()
            outside = "/opt/outside_project/secret_target"
            for cmd in (
                f'env -S "rm -rf {outside}"',
                f'env --split-string="rm -rf {outside}"',
                f'nohup rm -rf {outside}',
                f'nice -n 5 mv {outside} {outside}_2',
                f'uv run rm -rf {outside}',
            ):
                with self.subTest(cmd=cmd), unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1"}):
                    resp = status_guard.handle_claude_pre_tool_use(
                        {"hook_event_name": "PreToolUse", "session_id": "wrap-b1", "cwd": str(ws),
                         "tool_name": "Bash", "tool_input": {"command": cmd}},
                        td_root / "sg_state", td_root / "sg_logs",
                    )
                    self.assertEqual(resp.get("hookSpecificOutput", {}).get("permissionDecision"), "deny")

        script_p = REPO_ROOT / "template/user-guard/skills/cae-harness/scripts/cae_harness.py"
        m1 = status_guard._load_harness_metrics_module(script_p)
        m2 = status_guard._load_harness_metrics_module(script_p)
        self.assertIs(m1, m2)

        for cmd in (
            'env -S "git push origin main"',
            'env --split-string="git push origin main"',
            'env -S "rm -rf src"',
            'env -S "python3 cae_harness.py task --target . --kind code --task hi"',
            'uv run git push origin main',
            'nohup git push origin main',
            'nice -n 5 git push origin main',
        ):
            with self.subTest(handoff_cmd=cmd):
                kind = status_guard.handoff_gate._classify_run_command(cmd)
                self.assertNotEqual(kind, "readonly_inspect")
                if "git push" in cmd or "cae_harness.py" in cmd:
                    self.assertEqual(kind, "blocked_always")
                else:
                    self.assertEqual(kind, "mutating_other")

    def test_v1153_h1_d1_prefixed_tools_lowercase_apply_patch_and_codex_readonly_subagent(self):
        outside = self.root / "outside_h1"
        outside.mkdir()
        log_file = self.project / "solver_run.log"
        log_file.write_text("step 1\n", encoding="utf-8")

        def pre_native(client, tool_name, tool_input, transcript=None, sid="h1-sess"):
            payload = {
                "_client": client,
                "session_id": sid,
                "cwd": str(self.project),
                "tool_name": tool_name,
                "tool_input": tool_input,
            }
            if transcript is not None:
                payload["transcript_path"] = str(transcript)
            return status_guard.handle_claude_pre_tool_use(payload, self.state, self.logs)

        # 1) H1: functions. / mcp__ 前缀剥离、小写 write/edit、apply_patch 多头核验与未解析补丁拦截（Codex fail-closed deny，Claude 维持 ask）
        self.assertEqual(pre_native("codex", "functions.write", {"file_path": str(self.project / "ok.py")}), {})
        self.assertEqual(
            pre_native("codex", "functions.write", {"file_path": str(outside / "bad.py")})["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        self.assertEqual(
            pre_native("claude", "mcp__fs__edit", {"path": str(outside / "bad.py")})["hookSpecificOutput"]["permissionDecision"],
            "ask",
        )
        valid_patch = (
            "*** Begin Patch\n"
            "*** Add File: src/new_mod.py\n+x = 1\n"
            "*** Update File: src/old_mod.py\n*** Move to: src/renamed_mod.py\n"
            "*** Delete File: src/obsolete.py\n"
            "*** End Patch\n"
        )
        self.assertEqual(pre_native("codex", "functions.apply_patch", {"patch": valid_patch}), {})
        for bad_patch in (
            "*** Begin Patch\n*** Add File: src/ok.py\n*** Update File: ../outside_h1/leak.py\n*** End Patch\n",
            "*** Begin Patch\n*** Update File: src/ok.py\n*** Move to: ../outside_h1/moved.py\n*** End Patch\n",
            "--- a/src/ok.py\n+++ b/src/ok.py\n@@ -1 +1 @@\n-old\n+new\n",
        ):
            res_patch = pre_native("codex", "functions.apply_patch", {"patch": bad_patch})
            self.assertEqual(res_patch["hookSpecificOutput"]["permissionDecision"], "deny", bad_patch)

        # _claude_check_polling 前缀剥离
        self.assertEqual(pre_native("codex", "functions.exec_command", {"cmd": "tail -n 5 solver_run.log"}, sid="poll-codex"), {})
        self.assertEqual(
            pre_native("codex", "functions.exec_command", {"cmd": "tail -n 5 solver_run.log"}, sid="poll-codex")["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        self.assertEqual(pre_native("claude", "mcp__acp__Read", {"file_path": str(log_file)}, sid="poll-claude"), {})
        self.assertEqual(
            pre_native("claude", "mcp__acp__Read", {"file_path": str(log_file)}, sid="poll-claude")["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

        # 2) D1 钩子侧：Codex readonly-* 子代理会话严禁项目内外写文件、apply_patch 与写删命令，不影响普通父会话或可写子代理
        for idx, meta_payload in enumerate((
            {"id": f"ro-{idx_s}", **extra}
            for idx_s, extra in enumerate((
                {"source": "subagent", "agent_nickname": "readonly-auditor", "cwd": str(self.project)},
                {"source": "subagent", "agent_role": "readonly-reader", "cwd": str(self.project)},
                {"subagent": "readonly-collaborator", "cwd": str(self.project)},
                {"source": {"subagent": {"thread_spawn": {"parent_thread_id": "main-1", "agent_role": "readonly-auditor"}}}, "cwd": str(self.project)},
            ))
        )):
            ro_tp = self.root / f"rollout-ro-{idx}.jsonl"
            _append_jsonl(ro_tp, {"type": "session_meta", "payload": meta_payload})
            for tool_nm, t_inp in (
                ("functions.write", {"file_path": str(self.project / "inside.py")}),
                ("Edit", {"file_path": str(outside / "ext.py")}),
                ("functions.apply_patch", {"patch": "*** Begin Patch\n*** Update File: inside.py\n*** End Patch\n"}),
                ("functions.exec_command", {"cmd": "rm -f inside.py"}),
                ("functions.exec_command", {"cmd": "echo hi > inside.py"}),
                ("functions.exec_command", {"cmd": 'python3 -c "open(\'inside.py\', \'w\')"'}),
                ("functions.exec_command", {"cmd": "git commit -m test"}),
                ("functions.exec_command", {"cmd": "sed -i 's/a/b/' inside.py"}),
            ):
                denied = pre_native("codex", tool_nm, t_inp, transcript=ro_tp, sid=f"ro-{idx}")
                self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny", (idx, tool_nm, t_inp))
            for ro_idx, ro_ok_cmd in enumerate(("rg step solver_run.log", "sed -n '1,5p' solver_run.log", "git status", 'python3 -c "print(1 + 1)"')):
                self.assertEqual(
                    pre_native("codex", "functions.exec_command", {"cmd": ro_ok_cmd}, transcript=ro_tp, sid=f"ro-ok-{idx}-{ro_idx}"),
                    {},
                )

        parent_tp = self.root / "rollout-parent-ok.jsonl"
        _append_jsonl(parent_tp, {"type": "session_meta", "payload": {"id": "parent-1", "source": "cli", "cwd": str(self.project)}})
        writable_sub_tp = self.root / "rollout-writable-sub.jsonl"
        _append_jsonl(writable_sub_tp, {"type": "session_meta", "payload": {"id": "wsub-1", "source": "subagent", "agent_role": "worker", "cwd": str(self.project)}})
        for ok_tp, ok_sid in ((parent_tp, "parent-1"), (writable_sub_tp, "wsub-1")):
            self.assertEqual(pre_native("codex", "functions.write", {"file_path": str(self.project / "inside.py")}, transcript=ok_tp, sid=ok_sid), {})
            self.assertEqual(pre_native("codex", "functions.apply_patch", {"patch": valid_patch}, transcript=ok_tp, sid=ok_sid), {})
            self.assertEqual(pre_native("codex", "functions.exec_command", {"cmd": "touch inside.py"}, transcript=ok_tp, sid=ok_sid), {})

    def test_v1153_h2_inline_py_flags_ansic_concat_ast_os_subprocess_and_max_depth(self):
        outside = self.root / "outside_h2"
        outside.mkdir()
        out_posix = (outside / "target.txt").as_posix()

        def run_agy(cmd: str) -> str:
            with unittest.mock.patch.dict(os.environ, {"USER_GUARD_DISABLE_TICKET_GATE": "1"}):
                return status_guard.handle_pre_tool_use({
                    "conversationId": "h2-conv",
                    "cwd": str(self.project),
                    "workspacePaths": [str(self.project)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
                })["decision"]

        # 1) 连写 -Wignore / -Xutf8 / --check-hash-based-pycs 及 ANSI-C $'...' 与复合拼接参数
        for blocked_py_cmd in (
            f'python3 -Wignore -Xutf8 --check-hash-based-pycs=never -c "open(\'{out_posix}\', \'w\')"',
            f"python3 --check-hash-based-pycs always -Bc$'import os\\nos.remove(\\x27{out_posix}\\x27)'",
            f"python3 -Wignore -c $'open(\"{out_posix}\", \"w\")'",
            f"python3 -c 'import os; os.remove('\"'{out_posix}'\"',)'",
        ):
            self.assertEqual(run_agy(blocked_py_cmd), "force_ask", blocked_py_cmd)
        self.assertEqual(
            run_agy("python3 -Wignore -Xutf8 --check-hash-based-pycs=default -c $'x = [1, 2].copy()\nprint(len(x))'"),
            "allow",
        )

        # 2) AST os 权限/属主/时间、Path.chmod/lchmod、popen、getoutput/getstatusoutput、exec*/spawn*/posix_spawn*
        keys = [status_guard._normalize_cross_env_lexical(str(self.project))]
        for bad_ast in (
            f"import os\nos.chmod('{out_posix}', 0o600)",
            f"import os\nos.lchmod('{out_posix}', 0o600)",
            f"import os\nos.chown('{out_posix}', 0, 0)",
            f"import os\nos.lchown('{out_posix}', 0, 0)",
            f"import os\nos.utime('{out_posix}', None)",
            f"from pathlib import Path\nPath('{out_posix}').chmod(0o644)",
            f"from pathlib import Path\nPath('{out_posix}').lchmod(0o644)",
            f"import os\nos.popen('touch {out_posix}')",
            f"import subprocess\nsubprocess.getoutput('rm -f {out_posix}')",
            f"import subprocess\nsubprocess.getstatusoutput('touch {out_posix}')",
            "import os\nos.execvp('sh', ['sh', '-c', 'echo hi'])",
            "import os\nos.spawnlp(os.P_WAIT, 'sh', 'sh', '-c', 'echo hi')",
            "import os\nos.posix_spawnp('sh', ['sh'], os.environ)",
            "import os\ndef f():\n    os.execv('/bin/sh', ['sh'])\nf()",
        ):
            self.assertIsNotNone(
                status_guard._scan_inline_python_code(bad_ast, str(self.project), keys, keys, False),
                bad_ast,
            )
        for safe_ast in (
            "import os\nos.chmod('inside.txt', 0o600)",
            "from pathlib import Path\nPath('inside.txt').chmod(0o644)",
            "import os\ndef unused_helper():\n    os.execvp('sh', ['sh'])",
            "import subprocess\nsubprocess.getoutput('git status')",
            "import os\nos.popen('git status')",
        ):
            self.assertIsNone(
                status_guard._scan_inline_python_code(safe_ast, str(self.project), keys, keys, False),
                safe_ast,
            )

        # 3) depth == MAX_WRAPPER_DEPTH 闭路阻断
        for wrapper_call in (
            "import os\nos.system('git status')",
            "import os\nos.popen('git status')",
            "import subprocess\nsubprocess.run(['git', 'status'])",
            "import subprocess\nsubprocess.getoutput('git status')",
        ):
            hit_max = status_guard._scan_inline_python_code(
                wrapper_call, str(self.project), keys, keys, False, depth=status_guard.MAX_WRAPPER_DEPTH
            )
            self.assertIsNotNone(hit_max, wrapper_call)
            self.assertEqual(hit_max[1], "<NESTED_DEPTH_EXCEEDED>")

    def test_v1153_h3_h4_proc_subst_control_flow_worktree_concat_redirect_and_dyn_vars(self):
        outside = self.root / "outside_h34"
        outside.mkdir()
        (self.project / "sub").mkdir(exist_ok=True)
        out_posix = outside.as_posix()

        # H3: _dispatch_commands 递归扫描进程替换 <(...) / >(...) 与控制流关键字
        for dispatch_bypass in (
            "cat <(codex exec work)",
            "tee >(claude -p work)",
            "if codex exec work; then echo ok; fi",
            "while false; do dsh --profile headless work; done",
            "if false; then echo no; elif python cae_harness.py batch; then echo yes; fi",
        ):
            self.assertEqual(self.pre("run_command", {"CommandLine": dispatch_bypass})["decision"], "deny", dispatch_bypass)

        def boundary_decide(cmd: str) -> str:
            with unittest.mock.patch.dict(os.environ, {"USER_GUARD_DISABLE_TICKET_GATE": "1"}):
                return status_guard.handle_pre_tool_use({
                    "conversationId": "h4-conv",
                    "cwd": str(self.project),
                    "workspacePaths": [str(self.project)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
                })["decision"]

        # H4-1: git worktree add 结合子句 cd / env -C / git -C / --work-tree
        for wt_bad in (
            "echo pre && cd .. && git worktree add outside_h34/wt1",
            f"git -C {out_posix} worktree add wt2",
            f"git -C{out_posix} worktree add wt3",
            f"git --work-tree={out_posix} worktree add wt4",
            f"env -C {out_posix} git worktree add wt5",
            "git -C $UNKNOWN_REPO worktree add wt6",
        ):
            self.assertEqual(boundary_decide(wt_bad), "force_ask", wt_bad)
        self.assertEqual(boundary_decide("git -C sub worktree add ../wt_inside"), "allow")

        # H4-2: 复合拼接引号重定向与 $ / % 未解析动态变量拦截（保留空设备放行）
        for redir_bad in (
            'echo pwn > "."/../outside_h34/leak.txt',
            "echo pwn > ''../outside_h34/leak2.txt",
            "echo pwn > $'../outside_h34/leak3.txt'",
            "echo pwn > $OUT",
            'echo pwn > "$DST_PATH"',
            "echo pwn > %CUSTOM_OUT%",
        ):
            self.assertEqual(boundary_decide(redir_bad), "force_ask", redir_bad)
        for dyn_write_target in ("$OUT", "${STAGE_DIR}/a.txt", "%CUSTOM_OUT%/a.txt"):
            with unittest.mock.patch.dict(os.environ, {"USER_GUARD_DISABLE_TICKET_GATE": "1"}):
                self.assertEqual(
                    status_guard.handle_pre_tool_use({
                        "conversationId": "h4-conv",
                        "cwd": str(self.project),
                        "workspacePaths": [str(self.project)],
                        "toolCall": {"name": "write_file", "args": {"Path": dyn_write_target, "Content": "x"}},
                    })["decision"],
                    "force_ask",
                    dyn_write_target,
                )
        for redir_ok in ("git status 2>/dev/null", "git status 2>$null", "echo ok > inside_out.txt"):
            self.assertEqual(boundary_decide(redir_ok), "allow", redir_ok)

    def test_v1153_h6_h7_h8_h10_repeat_guard_unflushed_tail_cursor_raw_decode_and_client_logs(self):
        # 1) H6: Claude 与 Codex 首条短等待已刷盘后，后续未刷盘短等待（有新工具结果或文本变化）正常累加至阻断
        for client in ("claude", "codex"):
            tp = self.root / f"h6-{client}.jsonl"
            sid = f"h6-{client}-sid"
            if client == "claude":
                _append_jsonl(tp, {"type": "user", "uuid": "u1", "message": {"role": "user", "content": "跑算例"}})
                _append_jsonl(tp, {"type": "assistant", "uuid": "a1", "message": {"content": [{"type": "text", "text": "后台仍在运行，请稍候。"}]}})
            else:
                _append_jsonl(tp, {"type": "session_meta", "payload": {"id": sid, "source": "cli", "cwd": str(self.project)}})
                _append_jsonl(tp, {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "跑算例"}]}})
                _append_jsonl(tp, {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "后台仍在运行，请稍候。"}]}})

            r1 = reply_repeat_guard.handle_claude_stop_repeat_guard(
                {"_client": client, "session_id": sid, "transcript_path": str(tp), "last_assistant_message": "后台仍在运行，请稍候。"},
                self.state, self.logs,
            )
            r1_dup = reply_repeat_guard.handle_claude_stop_repeat_guard(
                {"_client": client, "session_id": sid, "transcript_path": str(tp), "last_assistant_message": "后台仍在运行，请稍候。"},
                self.state, self.logs,
            )
            self.assertEqual(r1, {})
            self.assertEqual(r1_dup, {})

            r2 = reply_repeat_guard.handle_claude_stop_repeat_guard(
                {"_client": client, "session_id": sid, "transcript_path": str(tp), "last_assistant_message": "后台仍在运行，请耐心等待。"},
                self.state, self.logs,
            )
            self.assertEqual(r2, {})

            if client == "claude":
                _append_jsonl(tp, {"type": "user", "uuid": "tr1", "message": {"content": [{"type": "tool_result", "tool_use_id": "tc1", "content": "still running"}]}})
            else:
                _append_jsonl(tp, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "tc1", "output": "still running"}})
            r3 = reply_repeat_guard.handle_claude_stop_repeat_guard(
                {"_client": client, "session_id": sid, "transcript_path": str(tp), "last_assistant_message": "后台仍在运行，请稍候。"},
                self.state, self.logs,
            )
            self.assertEqual(r3.get("decision"), "block", client)

        # 2) H7: 缺失 step_index 滑窗 row_offset 单调游标、主会话忽略子代理 SYSTEM_MESSAGE 边界、超长回复截断回查
        tp_nostep = self.root / "h7-nostep.jsonl"
        _append_jsonl(tp_nostep, {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "主会话监控"})
        steps_init, _ = reply_repeat_guard._read_tail_steps_with_offset(tp_nostep)
        self.assertEqual(steps_init[0]["row_offset"], 0)
        decisions = []
        for i in range(3):
            _append_jsonl(tp_nostep, {"type": "GENERIC", "content": "pad_" + ("X" * (reply_repeat_guard.TAIL_SCAN_BYTES // 2 + 1024))})
            _append_jsonl(tp_nostep, {"type": "SYSTEM_MESSAGE", "content": f"<SYSTEM_MESSAGE>\n[Message] sender=subagent-{i} content=阶段反馈\n</SYSTEM_MESSAGE>"})
            _append_jsonl(tp_nostep, {"type": "PLANNER_RESPONSE", "source": "MODEL", "content": "仍在等待全部子任务完成，请稍候。"})
            res = reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "h7-main-sid", "terminationReason": "model_stop", "transcriptPath": str(tp_nostep),
            })
            decisions.append(res["decision"])
        self.assertEqual(decisions, ["allow", "allow", "continue"])

        tp_sub_only = self.root / "h7-sub-only.jsonl"
        _append_jsonl(tp_sub_only, {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>\n[Message] sender=parent content=请只读核查\n</SYSTEM_MESSAGE>"})
        _append_jsonl(tp_sub_only, {"type": "PLANNER_RESPONSE", "source": "MODEL", "content": "核查完毕。"})
        sub_turn_key, _, sub_reply = reply_repeat_guard.extract_current_turn_latest_reply(str(tp_sub_only))
        self.assertNotEqual(sub_turn_key, "turn_0_initial")
        self.assertEqual(sub_reply, "核查完毕。")

        tp_huge = self.root / "h7-huge-dropped.jsonl"
        _append_jsonl(tp_huge, {"type": "USER_INPUT", "step_index": 1, "content": "输出完整报告"})
        huge_body = "报告正文：" + ("R" * (reply_repeat_guard.TAIL_SCAN_BYTES + 4096))
        _append_jsonl(tp_huge, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 2, "content": huge_body})
        _append_jsonl(tp_huge, {"type": "CHECKPOINT", "step_index": 3})
        h_turn, h_step, h_text = reply_repeat_guard.extract_current_turn_latest_reply(str(tp_huge))
        self.assertTrue(h_turn.startswith("turn_1_"))
        self.assertEqual(h_step, 2)
        self.assertEqual(h_text, huge_body)

        # 3) H8: parse_agy_created_subagent 兼容嵌套对象与尾随花括号；_native_completion_bill 按 len(completed) 判重负载
        raw_created = (
            'Created the following subagent: {"conversationId": "ag-nested-1", '
            '"config": {"nested": {"depth": 1}}, "logAbsoluteUri": "/tmp/ag1.jsonl"}\nTrailing note {ok}'
        )
        parsed_created = user_words.parse_agy_created_subagent(raw_created)
        self.assertEqual(parsed_created["conversationId"], "ag-nested-1")

        tp_bill = self.root / "h8-bill.jsonl"
        _append_jsonl(tp_bill, {"type": "USER_INPUT", "step_index": 1, "content": "并行读取"})
        for idx in range(2):
            _append_jsonl(tp_bill, {"type": "PLANNER_RESPONSE", "tool_calls": [{"id": f"c-{idx}", "name": "invoke_subagent", "args": {"TypeName": "readonly-reader"}}]})
            _append_jsonl(tp_bill, {"type": "GENERIC", "tool_result": {"call_id": f"c-{idx}"},
                                    "content": f'Created the following subagent: {{"conversationId": "ag-{idx}", "meta": {{"k": 1}}}} trailing {{brace}}'})
            _append_jsonl(tp_bill, {"type": "SYSTEM_MESSAGE", "content": f"<SYSTEM_MESSAGE>\n[Message] sender=ag-{idx} content=完成{idx}\n</SYSTEM_MESSAGE>"})
        bill = reply_repeat_guard._native_completion_bill({"transcriptPath": str(tp_bill)}, state={"reported_native_ids": ["c-0"]})
        self.assertIsNotNone(bill)
        self.assertEqual([r["native_id"] for r in bill["streams"]], ["c-1"])

        # 4) H10: status_guard.log_event 与 reply_repeat_guard._load_repeat_state 透传真实 client="codex"
        bad_repeat = self.state / "codex-err-sid_repeat_guard.json"
        bad_repeat.parent.mkdir(parents=True, exist_ok=True)
        bad_repeat.write_text("{corrupted", encoding="utf-8")
        codex_tp = self.root / "h10-codex.jsonl"
        _append_jsonl(codex_tp, {"type": "session_meta", "payload": {"id": "codex-err-sid", "source": "cli", "cwd": str(self.project)}})
        reply_repeat_guard.handle_claude_stop_repeat_guard(
            {"_client": "codex", "session_id": "codex-err-sid", "transcript_path": str(codex_tp), "last_assistant_message": "请稍候"},
            self.state, self.logs,
        )
        status_guard.handle_claude_pre_tool_use(
            {"_client": "codex", "session_id": "codex-err-sid", "cwd": str(self.project), "tool_name": "functions.write", "tool_input": {"file_path": "../outside_h10/x.py"}},
            self.state, self.logs,
        )
        entries = [json.loads(ln) for ln in (self.logs / "lifecycle.log").read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertTrue(any(e.get("event") == "Stop:repeat_state_error" and e.get("client") == "codex" for e in entries))
        self.assertTrue(any(e.get("event") == "PreToolUse:workspace_boundary" and e.get("client") == "codex" for e in entries))

    def test_r2_s2_01_ansi_c_quotes_clause_split_and_quoted_strip(self):
        outside = self.root / "outside_r2_01"
        outside.mkdir()
        out_posix = outside.as_posix()

        # 1) ANSI-C $'...' 转义单引号不得吞并后续 && 子句（R4 写边界 / 裸 CLI 派工 / 交接门禁三处同步拦截）
        with unittest.mock.patch.dict(os.environ, {"USER_GUARD_DISABLE_TICKET_GATE": "1"}):
            res_r4 = status_guard.handle_pre_tool_use({
                "conversationId": "r2-ansi-r4",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": f"echo $'it\\'s' && rm -rf {out_posix}"}},
            })
            self.assertEqual(res_r4["decision"], "force_ask")

        res_disp = self.pre("run_command", {"CommandLine": r"echo $'it\'s' && codex exec work"})
        self.assertEqual(res_disp["decision"], "deny")

        self.assertEqual(
            status_guard.handoff_gate._classify_run_command(r"echo $'it\'s' && git push origin main"),
            "blocked_always",
        )
        # ANSI-C $'...' 内部含 `>` 时不得被误判为输出重定向
        self.assertEqual(
            status_guard.handoff_gate._classify_run_command(r"echo $'it\'s a > b'"),
            "readonly_inspect",
        )

    def test_r2_s2_02_inline_python_posix_dquote_nul_ast_and_flags(self):
        import subprocess

        outside = self.root / "outside_r2_02"
        outside.mkdir()
        out_file = (outside / "pwn.txt").as_posix()

        def decide_cmd(cmd: str) -> str:
            with unittest.mock.patch.dict(os.environ, {"USER_GUARD_DISABLE_TICKET_GATE": "1"}):
                return status_guard.handle_pre_tool_use({
                    "conversationId": "r2-py-conv",
                    "cwd": str(self.project),
                    "workspacePaths": [str(self.project)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
                })["decision"]

        # 1) POSIX 双引号保留 \n / \t 字面量，print('\n') 不破坏 ast.parse，数组 .copy() 零误报，真实外部写精准拦截
        self.assertEqual(decide_cmd(r'''python3 -c "print('\n\t'); arr = [1, 2].copy()"'''), "allow")
        self.assertEqual(
            decide_cmd(rf'''python3 -c "print('\n'); import os as o; o.remove('{out_file}')"'''),
            "force_ask",
        )

        # 2) _decode_ansi_c_quotes 在 \0 / \x00 处截断有效载荷
        self.assertEqual(status_guard._decode_ansi_c_quotes(r"$'abc\x00def'", 0), ("abc", 13))
        self.assertEqual(status_guard._decode_ansi_c_quotes(r"$'xy\0zz'", 0), ("xy", 9))
        self.assertEqual(decide_cmd(r"python3 -c $'print(1)\x00(((syntax_err'"), "allow")
        self.assertEqual(
            decide_cmd(rf"python3 -c $'import os as o; o.remove(\"{out_file}\")\x00(((syntax_err'"),
            "force_ask",
        )

        # 3) 原始 \x00 空字节与超深 AST 递归严禁穿透 main() 造成 Fail-Open
        keys = [status_guard._normalize_cross_env_lexical(str(self.project))]
        nul = chr(0)
        self.assertIsNotNone(
            status_guard._scan_inline_python_code(f"import os as o; o.remove('{out_file}'){nul}", str(self.project), keys, keys, False)
        )
        self.assertIsNotNone(
            status_guard._scan_inline_python_code(f"print(1){nul}", str(self.project), keys, keys, False)
        )
        deep_expr = "import os as o; x=1" + "+1" * 600 + f"; o.remove('{out_file}')"
        self.assertIsNotNone(
            status_guard._scan_inline_python_code(deep_expr, str(self.project), keys, keys, False)
        )
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1"}):
            proc = subprocess.run(
                [sys.executable, "-B", str(HOOKS_DIR / "status_guard.py"), "--client", "claude",
                 "--state-dir", str(self.state), "--log-dir", str(self.logs)],
                input=json.dumps({
                    "session_id": "nul-cli-check",
                    "cwd": str(self.project),
                    "tool_name": "Bash",
                    "tool_input": {"command": f"python3 -c \"import os as o; o.remove('{out_file}'){nul}\""},
                }),
                capture_output=True, text=True, timeout=10,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_out = json.loads(proc.stdout)
        self.assertEqual(cli_out.get("hookSpecificOutput", {}).get("permissionDecision"), "deny")

        # 4) --safe-path、"-c" / '-c'、未闭合 -c $'...' 哨兵阻断、子进程列表连写 -c<code> 与首个脚本名 break
        for blocked_cmd in (
            f'''python3 --safe-path -c "open('{out_file}', 'w')"''',
            f'''python3 "-c" "open('{out_file}', 'w')"''',
            f'''python3 '-c' "open('{out_file}', 'w')"''',
            f'''python3 "-copen('{out_file}', 'w')"''',
            f"python3 -c $'open(\"{out_file}\", \"w\")",
        ):
            self.assertEqual(decide_cmd(blocked_cmd), "force_ask", blocked_cmd)

        self.assertIsNotNone(
            status_guard._scan_inline_python_code(
                f"import subprocess\nsubprocess.run(['python3', '--safe-path', \"-copen('{out_file}', 'w')\"])",
                str(self.project), keys, keys, False,
            )
        )
        # 首个非选项脚本名后出现的 -c 属于脚本自身参数，不得误判为 python -c 代码
        self.assertIsNone(
            status_guard._scan_inline_python_code(
                f"import subprocess\nsubprocess.run(['python3', 'runner.py', '-c', \"open('{out_file}', 'w')\"])",
                str(self.project), keys, keys, False,
            )
        )
        self.assertEqual(
            status_guard.handoff_gate._classify_run_command("python3 --safe-path cae_harness.py probe -c dummy"),
            "readonly_inspect",
        )
        self.assertEqual(
            status_guard.handoff_gate._classify_run_command('python3 -c"import cae_harness" cae_harness.py probe'),
            "blocked_always",
        )

    def test_r2_s2_03_unquoted_backslash_escape_shell_unwrap_write_stdin_and_list_shell(self):
        outside = self.root / "outside_r2_03"
        outside.mkdir()
        out_file = (outside / "pwn.txt").as_posix()

        def decide_agy(cmd: str) -> str:
            with unittest.mock.patch.dict(os.environ, {"USER_GUARD_DISABLE_TICKET_GATE": "1"}):
                return status_guard.handle_pre_tool_use({
                    "conversationId": "r2-sh-conv",
                    "cwd": str(self.project),
                    "workspacePaths": [str(self.project)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
                })["decision"]

        # 1) 引号外反斜杠转义（#3）：printf \" > /outside/pwn.txt 绝不翻转引号状态
        for esc_cmd in (
            rf'printf \" > {out_file}',
            rf"printf \' > {out_file}",
            rf"echo \$ > {out_file}",
        ):
            self.assertEqual(decide_agy(esc_cmd), "force_ask", esc_cmd)

        # 2) _unwrap_shell_script_layer 支持路径前缀与尾随重定向/位置参数同时扫描（#4）
        for wrapped_cmd in (
            f'/bin/bash -c "rm -rf {out_file}" 2>&1',
            f'/bin/sh -c "echo ok" > {out_file}',
            '/bin/bash -c \'rm -rf "$1"\' _ /outside',
            f'/bin/sh -c "echo ok" _ "$(touch {out_file})"',
        ):
            self.assertEqual(decide_agy(wrapped_cmd), "force_ask", wrapped_cmd)
        self.assertEqual(decide_agy('/bin/bash -c "echo ok" 2>&1'), "allow")

        # 3) Codex readonly-* 子代理无条件拒绝 write_stdin；普通会话对 write_stdin 的 chars/input 执行 R4 扫描（#4）
        ro_tp = self.root / "ro-stdin.jsonl"
        _append_jsonl(ro_tp, {"type": "session_meta", "payload": {"id": "ro-stdin-1", "source": "subagent", "agent_role": "readonly-auditor", "cwd": str(self.project)}})
        for ws_input in ({"session_id": 7}, {"session_id": 7, "chars": "ls\n"}):
            ro_res = status_guard.handle_claude_pre_tool_use(
                {"_client": "codex", "session_id": "ro-stdin-1", "cwd": str(self.project), "transcript_path": str(ro_tp),
                 "tool_name": "functions.write_stdin", "tool_input": ws_input},
                self.state, self.logs,
            )
            self.assertEqual(ro_res.get("hookSpecificOutput", {}).get("permissionDecision"), "deny")

        main_tp = self.root / "main-stdin.jsonl"
        _append_jsonl(main_tp, {"type": "session_meta", "payload": {"id": "main-stdin-1", "source": "cli", "cwd": str(self.project)}})
        self.assertEqual(
            status_guard.handle_claude_pre_tool_use(
                {"_client": "codex", "session_id": "main-stdin-1", "cwd": str(self.project), "transcript_path": str(main_tp),
                 "tool_name": "functions.write_stdin", "tool_input": {"session_id": 7, "chars": ""}},
                self.state, self.logs,
            ),
            {},
        )
        for field in ("chars", "input"):
            ws_hit = status_guard.handle_claude_pre_tool_use(
                {"_client": "codex", "session_id": "main-stdin-1", "cwd": str(self.project), "transcript_path": str(main_tp),
                 "tool_name": "functions.write_stdin", "tool_input": {"session_id": 7, field: f"rm -rf {out_file}\n"}},
                self.state, self.logs,
            )
            self.assertEqual(ws_hit.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", field)

        # 4) _check_dispatch_locked 纳入 shell / shell_command 并兼容列表态 command；轮询传入 base_cwd or cwd
        for s_tool, s_input in (
            ("functions.shell", {"command": ["codex", "exec", "work"]}),
            ("shell_command", {"command": ["/bin/bash", "-lc", "claude -p work"]}),
        ):
            d_res = status_guard.handle_claude_pre_tool_use(
                {"_client": "codex", "session_id": "main-stdin-1", "cwd": str(self.project), "transcript_path": str(main_tp),
                 "tool_name": s_tool, "tool_input": s_input},
                self.state, self.logs,
            )
            self.assertEqual(d_res.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", s_tool)

        sub_dir = self.project / "sub_poll"
        sub_dir.mkdir(exist_ok=True)
        (sub_dir / "solver.log").write_text("iter 1\n", encoding="utf-8")
        poll_payload = {
            "_client": "codex", "session_id": "poll-workdir-sid", "cwd": str(self.project),
            "transcript_path": str(main_tp), "tool_name": "functions.shell",
            "tool_input": {"command": ["tail", "-n", "5", "solver.log"], "workdir": "sub_poll"},
        }
        self.assertEqual(status_guard.handle_claude_pre_tool_use(poll_payload, self.state, self.logs), {})
        self.assertEqual(
            status_guard.handle_claude_pre_tool_use(poll_payload, self.state, self.logs)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_r2_s2_04_cd_tracking_from_shell_diff_host_vars_and_empty_patch(self):
        outside = self.root / "outside_r2_04"
        outside.mkdir()
        out_posix = outside.as_posix()
        in_posix = (self.project / "anchored_ok.txt").as_posix()

        def decide_agy(cmd: str) -> str:
            with unittest.mock.patch.dict(os.environ, {"USER_GUARD_DISABLE_TICKET_GATE": "1"}):
                return status_guard.handle_pre_tool_use({
                    "conversationId": "r2-cd-conv",
                    "cwd": str(self.project),
                    "workspacePaths": [str(self.project)],
                    "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
                })["decision"]

        # 1) 移除递归 cd 剥离后：cd "./$(...)" 必被扫描，连续多层 cd . 不触发深度超限
        self.assertEqual(decide_agy(f'cd "./$(touch {out_posix}/pwn)" && echo ok'), "force_ask")
        self.assertEqual(decide_agy("cd . && cd . && cd . && cd . && cd . && cd . && cd . && echo ok"), "allow")
        # 裸 cd / pushd 切至 Path.home()；cd - 与 cd "$OUT" 将 clause_cwd 置为 None 拦截后续相对写删
        for cd_bad in (
            "cd && touch leak_in_home.txt",
            "pushd && touch leak_in_home.txt",
            "cd - && rm -f rel_target.txt",
            'cd "$OUT_DIR" && touch rel_target.txt',
            '''cd "${WORK:-/outside}" && python3 -c "open('rel.txt', 'w')"''',
        ):
            self.assertEqual(decide_agy(cd_bad), "force_ask", cd_bad)
        self.assertEqual(decide_agy(f'cd - && touch "{in_posix}"'), "allow")

        # 2) _is_write_target_allowed(..., from_shell=False) 不剥离尾随 ;,) 或单引号（防软链同名绕过）
        self.assertFalse(hasattr(status_guard, "_LOCAL_VAR_TOKEN_RE"))
        symlink_ok = True
        try:
            (self.project / "safe_base").write_text("ok", encoding="utf-8")
            (self.project / "safe_base)").symlink_to(outside / "secret_paren.txt")
            (self.project / "safe_quote'").symlink_to(outside / "secret_quote.txt")
        except OSError:
            symlink_ok = False
        if symlink_ok:
            for tricky_name in ("safe_base)", "safe_quote'"):
                ag_w = status_guard.handle_pre_tool_use({
                    "conversationId": "r2-from-shell",
                    "cwd": str(self.project),
                    "workspacePaths": [str(self.project)],
                    "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(self.project / tricky_name), "CodeContent": "x"}},
                })
                self.assertEqual(ag_w["decision"], "force_ask", tricky_name)
                cl_w = status_guard.handle_claude_pre_tool_use(
                    {"_client": "claude", "session_id": "r2-fs-cl", "cwd": str(self.project),
                     "tool_name": "Write", "tool_input": {"file_path": str(self.project / tricky_name)}},
                    self.state, self.logs,
                )
                self.assertEqual(cl_w.get("hookSpecificOutput", {}).get("permissionDecision"), "ask", tricky_name)
        else:
            # 无软链权限 Windows 回退：以 Path.resolve 重定向模拟尾标点文件名指向项目外，禁止静默跳过断言
            orig_resolve = Path.resolve
            for tricky_name, ext_name in (("safe_base)", "secret_paren.txt"), ("safe_quote'", "secret_quote.txt")):
                tricky_path = self.project / tricky_name
                tricky_path.write_text("stub", encoding="utf-8")

                def _fake_resolve(p, *a, _tp=tricky_path, _ext=outside / ext_name, **kw):
                    if p == _tp:
                        return orig_resolve(_ext)
                    return orig_resolve(p, *a, **kw)

                with unittest.mock.patch.object(Path, "resolve", _fake_resolve):
                    ag_w = status_guard.handle_pre_tool_use({
                        "conversationId": "r2-from-shell",
                        "cwd": str(self.project),
                        "workspacePaths": [str(self.project)],
                        "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(tricky_path), "CodeContent": "x"}},
                    })
                    self.assertEqual(ag_w["decision"], "force_ask", tricky_name)
                    cl_w = status_guard.handle_claude_pre_tool_use(
                        {"_client": "claude", "session_id": "r2-fs-cl", "cwd": str(self.project),
                         "tool_name": "Write", "tool_input": {"file_path": str(tricky_path)}},
                        self.state, self.logs,
                    )
                    self.assertEqual(cl_w.get("hookSpecificOutput", {}).get("permissionDecision"), "ask", tricky_name)
                tricky_path.unlink()

        # 3) 非首字符 ${OUT:-...} 与 $1 拦截；$PWD / $TMP / ${env:TEMP} 放行；POSIX %20 文件名不误拦；空 apply_patch 保守拦截
        for dyn_bad in (
            "echo hi > ./${OUT:-/outside/a}",
            "rm -rf sub/$1",
            'touch "prefix_${TARGET_DIR}/a.txt"',
        ):
            self.assertEqual(decide_agy(dyn_bad), "force_ask", dyn_bad)
        os_tmp = self.root / "isolated_os_tmp"
        os_tmp.mkdir(exist_ok=True)
        with unittest.mock.patch.object(tempfile, "tempdir", str(os_tmp)), \
                unittest.mock.patch.dict(os.environ, {"TMPDIR": str(os_tmp), "TEMP": str(os_tmp), "TMP": str(os_tmp)}):
            for env_ok in (
                'echo hi > "$PWD/inside.txt"',
                'touch "${PWD}/inside2.txt"',
                'echo hi > "$TMP/tmp_ok.txt"',
                'echo hi > "${TMP}/tmp_ok2.txt"',
                'echo hi > "${env:TEMP}/tmp_ok3.txt"',
                'echo hi > "${env:TMP}/tmp_ok4.txt"',
                'echo hi > "${env:TMPDIR}/tmp_ok5.txt"',
                'echo hi > "my%20file%20name.txt"',
                'echo hi > "%20leading_space.txt"',
            ):
                self.assertEqual(decide_agy(env_ok), "allow", env_ok)
            pct_utf8_cmd = 'echo hi > "%E4%B8%AD%E6%96%87.md"'
            with unittest.mock.patch.object(status_guard.os, "name", "posix"):
                self.assertFalse(status_guard._has_unexpanded_dynamic_var("%E4%B8%AD%E6%96%87.md"))
            if os.name != "nt":
                self.assertEqual(decide_agy(pct_utf8_cmd), "allow", pct_utf8_cmd)
            else:
                # Windows 下 %E4% 与 cmd.exe 环境变量语法重叠，按保守策略交由人工确认
                self.assertEqual(decide_agy(pct_utf8_cmd), "force_ask", pct_utf8_cmd)

        for empty_patch_inp in ({}, {"patch": ""}, {"patch": "   \n  "}):
            ap_res = status_guard.handle_claude_pre_tool_use(
                {"_client": "codex", "session_id": "r2-empty-patch", "cwd": str(self.project),
                 "tool_name": "functions.apply_patch", "tool_input": empty_patch_inp},
                self.state, self.logs,
            )
            self.assertEqual(ap_res.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", empty_patch_inp)

    def test_r2_s2_05_ux_messages_pending_ticket_codex_stderr_and_env_isolation(self):
        import subprocess

        # 1) reply_repeat_guard 在 claude/codex 下不提 Reactive Wakeup，Antigravity 下保留
        self.assertIn("Reactive Wakeup", reply_repeat_guard._build_block_reason_text("antigravity"))
        self.assertEqual(reply_repeat_guard._build_block_reason_text("claude"), reply_repeat_guard.BLOCK_REASON_TEXT)
        self.assertEqual(reply_repeat_guard._build_block_reason_text("codex"), reply_repeat_guard.BLOCK_REASON_TEXT)

        # 2) _ticket_required_reason 区分已有未过期 PENDING 票据与完全无票据，且使用完整脚本路径而非裸 cae_harness.py
        no_ticket_msg = status_guard._ticket_required_reason("fixture", self.state)
        self.assertIn("尚无有效且未过期的批次票据", no_ticket_msg)
        self.assertIn(str(HOOKS_DIR.parent / "skills" / "cae-harness" / "scripts" / "cae_harness.py"), no_ticket_msg)
        self.approve(status="PENDING")
        pending_msg = status_guard._ticket_required_reason("fixture", self.state)
        self.assertIn("ticket-fixture", pending_msg)
        self.assertIn("PENDING", pending_msg)
        self.assertIn("--approve-ticket ticket-fixture", pending_msg)
        self.assertIn("compact_summary_card", pending_msg)
        plan_json = self.state / "dispatch_plans" / "ticket-fixture.json"
        plan_obj = json.loads(plan_json.read_text(encoding="utf-8"))
        plan_obj["card_detail_file"] = str(self.state / "dispatch_plans" / "ticket-fixture_card.md")
        user_words.atomic_write_json(plan_json, plan_obj)
        pending_with_link = status_guard._ticket_required_reason("fixture", self.state)
        self.assertIn("[ticket-fixture_card.md](file://", pending_with_link)

        # 3) --client codex 下 stderr 标签为 Codex，且显式传入沙箱目录避免触碰真实 ~/.codex
        for script_name, expected_tag in (
            ("status_guard.py", "Codex PreToolUse"),
            ("reply_repeat_guard.py", "Codex Stop"),
        ):
            proc = subprocess.run(
                [
                    sys.executable, "-B", str(HOOKS_DIR / script_name), "--client", "codex",
                    "--state-dir", str(self.state), "--log-dir", str(self.logs),
                ],
                input="{not-valid-json",
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn(expected_tag, proc.stderr)
            self.assertNotIn("Claude ", proc.stderr)
        self.assertFalse((self.fake_home / ".codex").exists())

        # 4) USER_GUARD_INSTALLED_DIR 空串或不存在目录时安全回退
        expected_hooks = (REPO_ROOT / "template" / "user-guard" / "hooks").resolve()
        self.assertEqual(_resolve_hooks_dir(""), expected_hooks)
        self.assertEqual(_resolve_hooks_dir("   "), expected_hooks)
        self.assertEqual(_resolve_hooks_dir(str(self.root / "nonexistent_install_dir")), expected_hooks)

    def test_v1171_powershell_prefix_escape_redirect_colon_and_readonly_verbs(self):
        import base64
        outside = self.root / "outside_v1171"
        outside.mkdir()
        enc_touch = base64.b64encode(f'Set-Content "{outside / "x.txt"}" "bad"'.encode("utf-16-le")).decode("ascii")
        for cmd in (
            f"powershell -e {enc_touch}",
            f"pwsh -ec {enc_touch}",
            f'powershell -com "Set-Content {outside / "a.txt"} 1"',
            f'git commit -m "$(touch {outside / "sub.txt"})"',
            f"echo hi >&{outside / 'redir.txt'}",
            f"Set-Content -Path:{outside / 'colon.txt'} hi",
            f"cp -t{outside} data.txt",
            f'python -c "f = open; f(r\'{outside / "alias.txt"}\', \'w\').write(\'x\')"',
        ):
            with self.subTest(cmd=cmd):
                res = self.pre("run_command", {"CommandLine": cmd})
                self.assertEqual(res["decision"], "force_ask", cmd)

        # 2>&1 is safe fd duplication, not external file redirect
        self.assertEqual(self.pre("run_command", {"CommandLine": "git status 2>&1"})["decision"], "allow")

        # Readonly subagent blocks pytest / curl / make
        for verb_cmd in ("pytest -q", "curl https://example.com", "cmake --build build"):
            with self.subTest(verb_cmd=verb_cmd):
                self.assertIsNotNone(
                    status_guard._detect_readonly_subagent_command_mutation(verb_cmd, str(self.project)),
                    verb_cmd,
                )

    def test_v118_agy_parallel_subagent_ast_blowup_gzip_open_and_native_bill(self):
        import time as _time

        # 1) Antigravity 无 call_id 并发 invoke_subagent 计数、轻任务放行与拒绝项排除（Bug P0-1）
        tp_light = self.root / "agy_light.jsonl"
        _append_jsonl(tp_light, {"type": "USER_INPUT", "step_index": 0, "content": "读取文档"})
        _append_jsonl(tp_light, {
            "type": "PLANNER_RESPONSE", "step_index": 1,
            "tool_calls": [{"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": "R1"}}],
        })
        res_light = status_guard.handle_pre_tool_use({
            "conversationId": "v118-light",
            "cwd": str(self.project),
            "workspacePaths": [str(self.project)],
            "transcriptPath": str(tp_light),
            "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": "R1"}},
        })
        self.assertEqual(res_light["decision"], "allow")

        tp_unapproved = self.root / "agy_unapproved_2.jsonl"
        _append_jsonl(tp_unapproved, {"type": "USER_INPUT", "step_index": 0, "content": "并行读两份"})
        _append_jsonl(tp_unapproved, {
            "type": "PLANNER_RESPONSE", "step_index": 1,
            "tool_calls": [
                {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": "R1"}},
                {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": "R2"}},
            ],
        })
        # v3.0 D1: 同端多路只读子代理直接放行，无需外置票据；未授权同端可写并行子代理走宿主 ask 确认
        res_unapp = status_guard.handle_pre_tool_use({
            "conversationId": "v118-unapp",
            "cwd": str(self.project),
            "workspacePaths": [str(self.project)],
            "transcriptPath": str(tp_unapproved),
            "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": "R1"}},
        })
        self.assertEqual(res_unapp["decision"], "allow")
        res_unapp_wr = status_guard.handle_pre_tool_use({
            "conversationId": "v118-unapp",
            "cwd": str(self.project),
            "workspacePaths": [str(self.project)],
            "transcriptPath": str(tp_unapproved),
            "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "self", "Role": "W1"}},
        })
        self.assertEqual(res_unapp_wr["decision"], "ask")

        # 获批 4 路并发 + 前序曾有被 deny 记录：4 路应全部 allow
        self.approve(channel="native_subagent", sid="v118-par4", count=4)
        tp_par4 = self.root / "agy_par4.jsonl"
        _append_jsonl(tp_par4, {"type": "USER_INPUT", "step_index": 0, "content": "四路并行读取"})
        _append_jsonl(tp_par4, {
            "type": "PLANNER_RESPONSE", "step_index": 1,
            "tool_calls": [{"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": "OldDenied"}}],
        })
        _append_jsonl(tp_par4, {"type": "GENERIC", "step_index": 2, "content": "tool call denied by pre-tool hook"})
        _append_jsonl(tp_par4, {
            "type": "PLANNER_RESPONSE", "step_index": 3,
            "tool_calls": [
                {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": f"Worker{i}"}}
                for i in range(1, 5)
            ],
        })
        for i in range(1, 5):
            r = status_guard.handle_pre_tool_use({
                "conversationId": "v118-par4",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "transcriptPath": str(tp_par4),
                "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": f"Worker{i}"}},
            })
            self.assertEqual(r["decision"], "allow", f"stream {i} should be allowed: {r}")

        # 2) AST _AstDict 多分支性能（Bug P0-2）与节点预算防挂死护栏
        keys = [status_guard._normalize_cross_env_lexical(str(self.project))]
        outside = self.root / "outside_v118"
        outside.mkdir(exist_ok=True)
        out_posix = (outside / "leak.txt").as_posix()
        branches_code = ["d = {'a': '1', 'b': '2', 'c': '3'}"]
        for idx in range(18):
            branches_code.append(
                f"if cond_{idx}:\n"
                f"    d['k{idx % 6}'] = 'x{idx}' or 'y{idx}'\n"
                f"else:\n"
                f"    d['k{(idx + 1) % 6}'] = 'z{idx}'\n"
            )
        safe_code = "\n".join(branches_code) + "\nprint(d.get('a'))\n"
        t0 = _time.monotonic()
        self.assertIsNone(status_guard._scan_inline_python_code(safe_code, str(self.project), keys, keys, False))
        self.assertLess(_time.monotonic() - t0, 1.0)
        unsafe_code = "\n".join(branches_code) + f"\nopen('{out_posix}', 'w').write('x')\n"
        self.assertIsNotNone(status_guard._scan_inline_python_code(unsafe_code, str(self.project), keys, keys, False))
        with unittest.mock.patch.object(status_guard, "_AST_MAX_VISITED_NODES", 20):
            budget_hit = status_guard._scan_inline_python_code(safe_code, str(self.project), keys, keys, False)
            self.assertIsNotNone(budget_hit)
            self.assertEqual(budget_hit[1], "<AST_BUDGET_LIMIT>")

        # 3) gzip/bz2/lzma/codecs/tarfile/Image 只读 open 放行、写入拦截（Bug P1-6）
        ext_gz = (outside / "events.jsonl.gz").as_posix()
        ext_tar = (outside / "archive.tar.xz").as_posix()
        for ro_py in (
            f"import gzip\nwith gzip.open('{ext_gz}', 'rt', encoding='utf-8') as f: print(f.readline())",
            f"import bz2\nwith bz2.open('{ext_gz}', 'rb') as f: f.read(8)",
            f"import lzma\nwith lzma.open('{ext_gz}', 'rt') as f: f.read(8)",
            f"import codecs\nwith codecs.open('{ext_gz}', 'r', 'utf-8') as f: f.read(8)",
            f"import tarfile\nwith tarfile.open('{ext_tar}', 'r:xz') as tf: tf.getnames()",
            f"from PIL import Image\nimg = Image.open('{ext_gz}')",
        ):
            with self.subTest(ro_py=ro_py):
                self.assertIsNone(status_guard._scan_inline_python_code(ro_py, str(self.project), keys, keys, False), ro_py)
        for rw_py in (
            f"import gzip\nwith gzip.open('{ext_gz}', 'wt') as f: f.write('x')",
            f"import tarfile\nwith tarfile.open('{ext_tar}', 'w:gz') as tf: pass",
        ):
            with self.subTest(rw_py=rw_py):
                self.assertIsNotNone(status_guard._scan_inline_python_code(rw_py, str(self.project), keys, keys, False), rw_py)

        # 4) reply_repeat_guard._native_completion_bill 排除 deny 并识别无 call_id 子代理与后台 workflow（Bug P1-5）
        tp_bill = self.root / "agy_native_bill.jsonl"
        _append_jsonl(tp_bill, {"type": "USER_INPUT", "step_index": 0, "content": "执行并汇报"})
        _append_jsonl(tp_bill, {
            "type": "PLANNER_RESPONSE", "step_index": 1,
            "tool_calls": [
                {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": "DeniedOne"}},
                {"name": "invoke_subagent", "args": {"TypeName": "readonly-reader", "Role": "ReaderA"}},
                {"name": "invoke_subagent", "args": {"TypeName": "readonly-auditor", "Role": "AuditB"}},
                {"name": "run_workflow", "args": {"Description": "并行扫描"}},
            ],
        })
        _append_jsonl(tp_bill, {"type": "GENERIC", "step_index": 2, "content": "Encountered error in tool execution: tool call denied by pre-tool hook"})
        _append_jsonl(tp_bill, {"type": "GENERIC", "step_index": 3, "content": 'Created the following subagent: {"conversationId": "conv-a", "logAbsoluteUri": "file:///tmp/conv-a.jsonl"}'})
        _append_jsonl(tp_bill, {"type": "GENERIC", "step_index": 4, "content": 'Created the following subagent: {"conversationId": "conv-b", "logAbsoluteUri": "file:///tmp/conv-b.jsonl"}'})
        _append_jsonl(tp_bill, {"type": "GENERIC", "step_index": 5, "content": "Workflow is running as a background task with id: task-99"})
        _append_jsonl(tp_bill, {"type": "SYSTEM_MESSAGE", "step_index": 6, "content": "[Message] sender=conv-a content=ReaderA 完成摘录"})
        _append_jsonl(tp_bill, {"type": "SYSTEM_MESSAGE", "step_index": 7, "content": "[Message] sender=conv-b content=AuditB 完成复核"})
        _append_jsonl(tp_bill, {"type": "SYSTEM_MESSAGE", "step_index": 8, "content": "[Message] sender=v118-bill/task-99 content=Task finished with result: ok"})
        bill = reply_repeat_guard._native_completion_bill({"transcriptPath": str(tp_bill)}, {})
        self.assertIsNotNone(bill)
        self.assertEqual(len(bill["streams"]), 3)
        native_ids = {s["native_id"] for s in bill["streams"]}
        self.assertEqual(native_ids, {"conv-a", "conv-b", "task-99"})
        self.assertTrue(any(s["channel"] == "native_workflow" for s in bill["streams"]))

    def test_v1175_shell_comment_quotes_ast_indirect_and_bash_flag_unwrapping(self):
        project = self.root / "proj_v1175"
        project.mkdir()
        outside = self.root / "outside_v1175"
        outside.mkdir()
        out_file = (outside / "escape.txt").as_posix()
        keys = [status_guard._normalize_cross_env_lexical(str(project))]

        # 1) Shell 行注释中的未闭合单引号不可吞并下一行子句绕过 R4 与交接冻结门禁
        comment_bypass = f"echo ok # '\nrm -rf {out_file}"
        self.assertIsNotNone(
            status_guard._detect_command_external_mutation(comment_bypass, str(project), keys, keys, False)
        )
        self.assertEqual(status_guard.handoff_gate._classify_run_command("echo ok # '\ngit push origin main"), "blocked_always")

        # 2) git commit -m 无引号消息紧贴重定向、bash -v / -o pipefail / +e -c 拆壳与 python -R -c
        for bad_shell in (
            f"git commit -m msg>{out_file}",
            f"bash -v -c 'rm -rf {out_file}'",
            f"bash -o pipefail -c 'rm -rf {out_file}'",
            f"bash +e -c 'rm -rf {out_file}'",
            f"python3 -R -c \"open('{out_file}', 'w').write('x')\"",
        ):
            self.assertIsNotNone(
                status_guard._detect_command_external_mutation(bad_shell, str(project), keys, keys, False),
                bad_shell,
            )
        self.assertEqual(status_guard.handoff_gate._classify_run_command("bash -v -c 'git push'"), "blocked_always")
        self.assertEqual(status_guard.handoff_gate._classify_run_command("bash -o pipefail -c 'git push'"), "blocked_always")

        # 3) Python AST 通配导入、动态导入、类方法、容器下标函数、字典原地修改与 Image 遮蔽拦截
        for bad_py in (
            f"from os import *\nremove('{out_file}')",
            f"__import__('os').remove('{out_file}')",
            f"import importlib\nimportlib.import_module('shutil').rmtree('{outside.as_posix()}')",
            f"exec(\"open('{out_file}', 'w').write('x')\")",
            f"class C:\n    def w(self, p):\n        open(p, 'w').write('x')\nC().w('{out_file}')",
            f"def w(p):\n    open(p, 'w').write('x')\nlist(map(w, ['{out_file}']))",
            f"fns = [lambda p: open(p, 'w').write('x')]\nfns[0]('{out_file}')",
            f"d = {{'p': 'inside.txt'}}\nd.update({{'p': '{out_file}'}})\nopen(d['p'], 'w')",
            f"from pathlib import Path\nImage = Path('{out_file}')\nImage.open('w').write('x')",
            f"import zipfile\nzipfile.ZipFile('{out_file}', 'w')",
        ):
            self.assertIsNotNone(
                status_guard._scan_inline_python_code(bad_py, str(project), keys, keys, False),
                bad_py,
            )
        for safe_py in (
            "class C:\n    def w(self, p):\n        open(p, 'w').write('x')\nC().w('inside.txt')",
            "fns = [lambda p: open(p, 'w').write('x')]\nfns[0]('inside.txt')",
            "import zipfile\nzipfile.ZipFile('archive.zip', 'r')",
        ):
            self.assertIsNone(
                status_guard._scan_inline_python_code(safe_py, str(project), keys, keys, False),
                safe_py,
            )

        # 4) _INSTALLER_INVOKE_RE 在长链 env/sudo 下保持毫秒级线性时间无 ReDoS
        t0 = time.monotonic()
        long_env = "env " * 30 + "echo ok"
        self.assertIsNone(status_guard._detect_command_external_mutation(long_env, str(project), keys, keys, False))
        self.assertLess(time.monotonic() - t0, 0.5)

    def test_v1182_ast_readonly_git_bounded_loops_local_vars_msys_files_and_session_lease(self):
        project = self.project / "v1182_ws"
        outside = self.root / "v1182_companion" / "subwork"
        project.mkdir(parents=True)
        (project / "sub").mkdir()
        outside.mkdir(parents=True)
        (outside / "a.py").write_text("x = 1\n", encoding="utf-8")
        (outside / "b.py").write_text("x = 2\n", encoding="utf-8")
        keys = [status_guard._normalize_cross_env_lexical(str(project))]

        # 1) Python AST: 只读 git show f-string、os.O_RDONLY、URL opener、有界循环与完备 if/else 零误报；越界仍拦截
        for safe_py in (
            "import subprocess\nsubprocess.check_output(['git', '--no-pager', 'show', f'HEAD:{rel}'])",
            "import os\nos.open('../outside/readonly.bin', os.O_RDONLY)",
            "opener.open('http://127.0.0.1:8241/__router/health')",
            "req.open('https://example.com/status')",
            "if cond:\n    p = 'sub/a.txt'\nelse:\n    p = 'sub/b.txt'\nopen(p, 'w')",
            "from pathlib import Path\nfor i in range(4):\n    (Path('sub') / f'{i:03}.txt').write_text('ok')",
            "from pathlib import Path\nfor p in Path('sub').rglob('*.py'):\n    p.write_bytes(b'ok')",
        ):
            self.assertIsNone(status_guard._scan_inline_python_code(safe_py, str(project), keys, keys, True), safe_py)
        for bad_py in (
            "import subprocess\nsubprocess.run(['git', 'diff', '--output=../outside.patch', f'HEAD:{rel}'])",
            "from pathlib import Path\nfor i in range(2):\n    (Path('../v1182_companion') / f'{i:03}.txt').write_text('no')",
        ):
            self.assertIsNotNone(status_guard._scan_inline_python_code(bad_py, str(project), keys, keys, True), bad_py)

        # 2) Shell 同命令局部变量（PowerShell Join-Path / 尾逗号 / Bash 变量）放行临时与项目内目录，未赋值变量继续拦截
        tmp_norm = status_guard._normalize_cross_env_lexical(tempfile.gettempdir())
        allow_with_tmp = keys + [tmp_norm]
        for safe_cmd in (
            "$waveTmp = Join-Path $env:TEMP 'wave_check'; New-Item -ItemType Directory -Path $waveTmp,; Remove-Item -LiteralPath $waveTmp -Recurse -Force",
            'TS_DIR="$TEMP/ts_v1182"; mkdir -p "$TS_DIR"; rm -rf "$TS_DIR"',
            "$localOut = 'sub/out_dir'; New-Item -ItemType Directory -Path $localOut",
        ):
            self.assertIsNone(
                status_guard._detect_command_external_mutation(safe_cmd, str(project), allow_with_tmp, allow_with_tmp, True),
                safe_cmd,
            )
        self.assertIsNotNone(
            status_guard._detect_command_external_mutation("Remove-Item -LiteralPath $unassignedVar -Recurse", str(project), allow_with_tmp, allow_with_tmp, True)
        )

        # 3) Windows 下 Claude Code Bash (MSYS /tmp 与 /<drive>/...) 路径映射
        if os.name == "nt":
            drv = str(project.resolve())[0].lower()
            rest = str(project.resolve())[2:].replace("\\", "/").lstrip("/")
            msys_inside = f"/{drv}/{rest}/sub/msys_ok.txt"
            self.assertIsNone(
                status_guard._detect_command_external_mutation(
                    f"echo ok > '{msys_inside}'; rm -rf /tmp/claude_msys_scratch",
                    str(project), allow_with_tmp, allow_with_tmp, True, msys_shell=True,
                )
            )

        # 4) --files 精确多文件单路只读调用按实际传入文件计量（最多 4 个小文件免票），越界或超量仍需票据
        for idx in range(6):
            (project / f"m{idx}.py").write_text("v = 1\n", encoding="utf-8")
        tp = self.root / "v1182_trace.jsonl"
        _append_jsonl(tp, {"type": "USER_INPUT", "step_index": 1, "content": "检查代码"})

        def call_agy(tool_name, tool_args, sid="v1182-sid"):
            return status_guard.handle_pre_tool_use({
                "conversationId": sid, "cwd": str(project), "workspacePaths": [str(project)],
                "transcriptPath": str(tp), "toolCall": {"name": tool_name, "args": tool_args},
            })

        self.assertEqual(
            call_agy("run_command", {"CommandLine": "python cae_harness.py task --kind review --target . --files m0.py --files m1.py --files m2.py"})["decision"],
            "allow",
        )
        self.assertEqual(
            call_agy("run_command", {"CommandLine": "python cae_harness.py task --kind review --target . --files m0.py --files m1.py --files m2.py --files m3.py --files m4.py"})["decision"],
            "deny",
        )
        self.assertEqual(
            call_agy("run_command", {"CommandLine": "python cae_harness.py task --kind review --target . --files ../escape.py"})["decision"],
            "deny",
        )

        # 5) 同会话外部目录批准租约：首次弹窗 -> 未结算或被拒继续弹窗 -> 轨迹结算成功后同目录后续文件编辑静默放行，但删除与新建外部根仍弹窗
        r1 = call_agy("edit_file", {"Path": str(outside / "a.py"), "Target": "x = 1", "Replacement": "x = 10"})
        self.assertEqual(r1["decision"], "force_ask")
        # 轨迹尚无结算结果时不能伪造租约
        r2 = call_agy("edit_file", {"Path": str(outside / "b.py"), "Target": "x = 2", "Replacement": "x = 20"})
        self.assertEqual(r2["decision"], "force_ask")
        # 用户点击拒绝后仍必须继续弹窗
        _append_jsonl(tp, {"type": "TOOL_RESULT", "tool_name": "edit_file", "status": "ERROR", "content": "Tool call denied by user"})
        r3 = call_agy("edit_file", {"Path": str(outside / "b.py"), "Target": "x = 2", "Replacement": "x = 20"})
        self.assertEqual(r3["decision"], "force_ask")
        # 无关只读工具的成功回执严禁误激活待批外部写租约（Codex S1 调用绑定修复）
        _append_jsonl(tp, {"type": "TOOL_RESULT", "tool_name": "read_file", "status": "DONE", "content": "Read ok"})
        r3_unrelated = call_agy("edit_file", {"Path": str(outside / "b.py"), "Target": "x = 2", "Replacement": "x = 20"})
        self.assertEqual(r3_unrelated["decision"], "force_ask")
        # 同名但指向项目内无关文件的 edit_file 回执同样不可误激活外部目录租约
        _append_jsonl(tp, {"type": "TOOL_RESULT", "tool_name": "edit_file", "status": "DONE", "content": "Made 1 replacement in inside_only.py"})
        r3_wrong_file = call_agy("edit_file", {"Path": str(outside / "b.py"), "Target": "x = 2", "Replacement": "x = 20"})
        self.assertEqual(r3_wrong_file["decision"], "force_ask")
        # 用户批准并成功执行匹配写工具且命中目标文件后，同会话同目录后续常规编辑静默放行
        _append_jsonl(tp, {"type": "TOOL_RESULT", "tool_name": "edit_file", "status": "DONE", "content": f"Made 1 replacement in {outside / 'b.py'}"})
        r4 = call_agy("edit_file", {"Path": str(outside / "b.py"), "Target": "x = 2", "Replacement": "x = 20"})
        self.assertEqual(r4["decision"], "allow")
        # 删除该外部目录或新建全新外部永久目录依然触发确认
        self.assertEqual(
            call_agy("run_command", {"CommandLine": f'Remove-Item -Recurse -Force "{outside}"'})["decision"],
            "force_ask",
        )
        brand_new = self.root / "brand_new_perm_dir" / "f.txt"
        self.assertEqual(
            call_agy("write_file", {"Path": str(brand_new), "Content": "new"})["decision"],
            "force_ask",
        )

        # 6) mark_heavy_completions_reported 按 run_ids 精确销账，不误销并发新增账单
        hc_dir = self.state / "heavy_completions"
        hc_dir.mkdir(parents=True, exist_ok=True)
        hc_file = hc_dir / "hc-race-sid.json"
        hc_file.write_text(json.dumps([
            {"run_id": "run-1", "reported_to_user": False},
            {"run_id": "run-2", "reported_to_user": False},
        ]), encoding="utf-8")
        user_words.mark_heavy_completions_reported("hc-race-sid", self.state, run_ids=["run-1"])
        saved_hc = json.loads(hc_file.read_text(encoding="utf-8"))
        self.assertTrue(saved_hc[0]["reported_to_user"])
        self.assertFalse(saved_hc[1]["reported_to_user"])

    def test_stage1_ps_backtick_contradicted_dup_receipt_and_reconcile_three_clients(self):
        from _lib import shell_lex

        # 1) PowerShell 尾部反引号续行在 _dispatch_commands 中合并，不误拆 --ticket / --plan-dir
        ps_cmd = (
            'python -B -X utf8 cae_harness.py batch `\r\n'
            '  --ticket deadbeef1234 `\r\n'
            '  --plan-dir "C:/tmp/plan_state" `\r\n'
            '  --session-id s-ps'
        )
        dispatches = list(status_guard._dispatch_commands(ps_cmd))
        self.assertEqual(len(dispatches), 1)
        self.assertIn("batch", dispatches[0])
        self.assertIn("--ticket", dispatches[0])
        self.assertIn("deadbeef1234", dispatches[0])
        self.assertIn("--plan-dir", dispatches[0])

        # POSIX 多行反引号命令替换不得被错误合并：交互式触发确认 (ask)，无头模式硬阻断 (deny)
        posix_backtick = "echo `\nrm -rf /opt/outside_secret\n`"
        self.assertEqual(shell_lex.join_powershell_line_continuations(posix_backtick), posix_backtick)
        posix_payload = {
            "hook_event_name": "PreToolUse", "session_id": "ps-posix-1", "cwd": str(self.project),
            "tool_name": "Bash", "tool_input": {"command": posix_backtick},
        }
        self.assertEqual(
            status_guard.handle_claude_pre_tool_use(posix_payload, self.state, self.logs)
            .get("hookSpecificOutput", {}).get("permissionDecision"),
            "ask",
        )
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1"}):
            self.assertEqual(
                status_guard.handle_claude_pre_tool_use(posix_payload, self.state, self.logs)
                .get("hookSpecificOutput", {}).get("permissionDecision"),
                "deny",
            )

        # 2) contradicted 封堵“全部成功 + 顺带提失败”同句矛盾绕过，放行诚实否定“未全部成功”
        for client in ("antigravity", "codex", "claude"):
            sid = f"contra-{client}"
            ledger = self.completion(sid)
            with self.subTest(contradicted_client=client):
                bypass_reply = "S1、S2 全部成功。S2 失败记录另附。Token 26。回执 receipt.json"
                blocked = self.stop(client, sid, bypass_reply)
                self.assertEqual(blocked["decision"], "continue" if client == "antigravity" else "block")
                self.assertFalse(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])
                honest_reply = "S1 成功，S2 超时，未全部成功。Token 26。回执 receipt.json"
                allowed = self.stop(client, sid, honest_reply, active=True)
                self.assertNotIn("reason", allowed)
                self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

        # 3) 同名裸回执文件（两次运行均写入 batch.json）须凭 run_id / 对账表名 / 上级目录消歧
        dup_sid = "dup-receipt-sid"
        hc_dir = self.state / "heavy_completions"
        hc_dir.mkdir(parents=True, exist_ok=True)
        dup_ledger = hc_dir / f"{dup_sid}.json"
        dup_ledger.write_text(json.dumps([
            {
                "run_id": "aaaa1111bbbb2222", "reported_to_user": False, "subcommand": "batch",
                "receipt_file": str(self.root / "r1" / "batch.json"), "all_succeeded": True,
                "token_usage_summary": {"total_tokens": 10},
                "streams": [{"stream_id": "S1", "engine": "codex", "model": "m1", "succeeded": True, "status": "ok", "token_usage": {"total_tokens": 10}}],
            },
            {
                "run_id": "cccc3333dddd4444", "reported_to_user": False, "subcommand": "batch",
                "receipt_file": str(self.root / "r2" / "batch.json"), "all_succeeded": True,
                "token_usage_summary": {"total_tokens": 15},
                "streams": [{"stream_id": "S2", "engine": "codex", "model": "m2", "succeeded": True, "status": "ok", "token_usage": {"total_tokens": 15}}],
            },
        ]), encoding="utf-8")
        ambiguous = self.stop("codex", dup_sid, "S1、S2 成功；Token 25；回执 batch.json")
        self.assertEqual(ambiguous.get("decision"), "block")
        self.assertFalse(json.loads(dup_ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])
        disambiguated = self.stop("codex", dup_sid, "S1(aaaa1111) 与 S2(cccc3333) 成功；Token 25；回执 batch.json", active=True)
        self.assertEqual(disambiguated, {})
        self.assertTrue(all(item["reported_to_user"] for item in json.loads(dup_ledger.read_text(encoding="utf-8"))))

        # 4) reconcile_file 机械对账表链接在 Antigravity / Codex / Claude 三端通用硬校验
        for client in ("antigravity", "codex", "claude"):
            sid = f"reconcile-link-{client}"
            rec_ledger = hc_dir / f"{sid}.json"
            rec_name = f"{sid}_reconcile.md"
            rec_ledger.write_text(json.dumps([{
                "run_id": f"run-{client}", "reported_to_user": False, "subcommand": "batch",
                "receipt_file": str(self.root / f"{sid}_receipt.json"),
                "reconcile_file": str(self.root / "reconcile" / rec_name),
                "reconcile_summary": "实改 1 文件（源码 1、测试 0、文档 0、配置 0）；强关联未更新文档 1 份",
                "all_succeeded": True,
                "token_usage_summary": {"total_tokens": 42},
                "streams": [{"stream_id": "S1", "engine": "codex", "model": "m1", "succeeded": True, "status": "ok", "token_usage": {"total_tokens": 42}}],
            }]), encoding="utf-8")
            with self.subTest(reconcile_client=client):
                missing = self.stop(client, sid, f"S1 成功；Token 42；回执 {sid}_receipt.json")
                self.assertEqual(missing["decision"], "continue" if client == "antigravity" else "block")
                self.assertIn(rec_name, missing["reason"])
                self.assertIn("机械对账表", missing["reason"])
                self.assertFalse(json.loads(rec_ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])
                with_link = self.stop(client, sid, f"S1 成功；Token 42；回执 {sid}_receipt.json；对账 [{rec_name}](file:///tmp/{rec_name})", active=True)
                self.assertNotIn("reason", with_link)
                self.assertTrue(json.loads(rec_ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

    def test_unverified_negative_claim_guard_three_clients(self):
        """Antigravity / Codex / Claude 三端统一拦截零执行或全报错探测后的绝对否定宣称，实查成功或如实保留不确定性则放行。"""
        claim_reply = "已核实本机状态：当前并没有连接到第二台物理主机，也没有映射网络盘。"
        hedged_reply = "仅核查了 SSH 配置（未找到对端条目），尚未核实直连网口邻居与共享目录，需进一步确认。"
        meta_reply = "规则 R3.6 规定，本轮命令报错时不得宣称已核实未连接。"

        def write_rows(path, rows):
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

        def run_case(client, sid, tool_entries, reply, active=False):
            tp = self.root / f"neg_{client}_{sid}.jsonl"
            if client == "antigravity":
                rows = [{"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "查一下网线对端"}]
                rows.extend(tool_entries)
                rows.append({"step_index": len(rows), "type": "PLANNER_RESPONSE", "content": reply})
                write_rows(tp, rows)
                payload = {
                    "conversationId": sid,
                    "transcriptPath": str(tp),
                    "terminationReason": "model_stop",
                    "continuationActive": active,
                }
                with unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
                    return reply_repeat_guard.handle_stop_repeat_guard(payload)
            if client == "codex":
                rows = [{"type": "event_msg", "payload": {"type": "user_message", "message": "查一下网线对端"}}]
                rows.extend(tool_entries)
                rows.append({"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": reply}})
                write_rows(tp, rows)
                payload = {
                    "_client": "codex",
                    "session_id": sid,
                    "transcript_path": str(tp),
                    "last_assistant_message": reply,
                    "stop_hook_active": active,
                }
                return reply_repeat_guard.handle_claude_stop_repeat_guard(payload, state_dir=self.state, logs_dir=self.logs)
            rows = [{"type": "user", "uuid": "u-neg", "message": {"role": "user", "content": "查一下网线对端"}}]
            rows.extend(tool_entries)
            rows.append({"type": "assistant", "uuid": "a-neg", "message": {"id": f"m-{sid}", "content": [{"type": "text", "text": reply}]}})
            write_rows(tp, rows)
            payload = {
                "_client": "claude",
                "session_id": sid,
                "transcript_path": str(tp),
                "last_assistant_message": reply,
                "stop_hook_active": active,
            }
            return reply_repeat_guard.handle_claude_stop_repeat_guard(payload, state_dir=self.state, logs_dir=self.logs)

        # 默认 advisory 模式下 Gate A 不硬阻断，显式 enforce 模式下严格三端拦截
        self.assertEqual(run_case("antigravity", "zero-adv", [], claim_reply).get("decision"), "allow")
        with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", "enforce"):
            for client in ("antigravity", "codex", "claude"):
                expected_block = "continue" if client == "antigravity" else "block"
                with self.subTest(neg_client=client):
                    # 1) 零实质探测（Antigravity 仅有 update_focus OK 亦不算实质探测）-> 拦截
                    trivial = [{"step_index": 1, "type": "GENERIC", "content": "Created At: t\nCompleted At: t\nOK"}] if client == "antigravity" else []
                    res_zero = run_case(client, f"zero-{client}", trivial, claim_reply)
                    self.assertEqual(res_zero.get("decision"), expected_block)
                    self.assertIn("未实查即下否定结论拦截", res_zero.get("reason", ""))

                    # 2) 所有探测命令均报错/非零退出 -> 拦截并报告失败数
                    if client == "antigravity":
                        failed_rows = [
                            {"step_index": 1, "type": "GENERIC", "status": "DONE", "content": "Command exited with code 1.\nbash syntax error"},
                            {"step_index": 2, "type": "GENERIC", "status": "ERROR", "content": "tool call denied by pre-tool hook"},
                        ]
                        ok_rows = [{"step_index": 1, "type": "GENERIC", "status": "DONE", "content": "Command exited with code 0.\npeer-host reachable"}]
                    elif client == "codex":
                        failed_rows = [
                            {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1", "output": "Exit code: 1\nsyntax error"}},
                            {"type": "response_item", "payload": {"type": "local_shell_call_output", "call_id": "c2", "output": json.dumps({"output": "err", "metadata": {"exit_code": 2}})}},
                        ]
                        ok_rows = [{"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1", "output": "Exit code: 0\nno shares"}}]
                    else:
                        failed_rows = [
                            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "bash syntax error"}]}},
                            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": "Command exited with code 1"}]}},
                        ]
                        ok_rows = [{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "Command exited with code 0\nno shares"}]}}]

                    res_fail = run_case(client, f"allfail-{client}", failed_rows, claim_reply)
                    self.assertEqual(res_fail.get("decision"), expected_block)
                    self.assertIn("失败 2 条", res_fail.get("reason", ""))

                    # 3) 续跑态不二次拦截
                    res_cont = run_case(client, f"allfail-{client}", failed_rows, claim_reply, active=True)
                    self.assertNotIn("reason", res_cont)

                    # 4) 有至少一条实质探测成功 -> 放行
                    res_ok = run_case(client, f"ok-{client}", ok_rows, claim_reply)
                    self.assertNotIn("reason", res_ok)

                    # 5) 诚实标明局部排查范围或仅转述规则条文 -> 零探测亦不误拦
                    self.assertNotIn("reason", run_case(client, f"hedge-{client}", [], hedged_reply))
                    self.assertNotIn("reason", run_case(client, f"meta-{client}", [], meta_reply))

    def test_turn_evidence_partial_scope_and_solo_doc_review_three_clients(self):
        """Antigravity / Codex / Claude 三端统一守卫：局部排查全称缺口定论拦截 + 跨格式正式长文单端免审提醒与模型角色提示。"""
        gap_verdict = "现有数据本身确实不够，必须重做整套算法才能支撑发表。"
        scoped_gap = "仅核查了 MATRIX.json，单从该文件看数据不足，尚未核查其余目录，建议先核实存量。"
        solo_done = "已按要求彻底重写全文并定稿交付，可直接用于投稿。"
        draft_disclosed = "已先写出初稿（未经跨端独立审查，待后续跑 check-grounding 与复核）。"
        big_body = ("# Formal Specification\n\n" + ("Discrete conservation property and boundary treatment.\n" * 120))

        def write_rows(path, rows):
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

        def run_case(client, sid, tool_entries, reply, active=False):
            tp = self.root / f"ev_{client}_{sid}.jsonl"
            if client == "antigravity":
                rows = [{"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "核对数据并重写文稿"}]
                rows.extend(tool_entries)
                rows.append({"step_index": len(rows), "type": "PLANNER_RESPONSE", "content": reply})
                write_rows(tp, rows)
                payload = {
                    "conversationId": sid,
                    "transcriptPath": str(tp),
                    "terminationReason": "model_stop",
                    "continuationActive": active,
                }
                with unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
                    return reply_repeat_guard.handle_stop_repeat_guard(payload)
            if client == "codex":
                rows = [{"type": "event_msg", "payload": {"type": "user_message", "message": "核对数据并重写文稿"}}]
                rows.extend(tool_entries)
                rows.append({"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": reply}})
                write_rows(tp, rows)
                payload = {
                    "_client": "codex",
                    "session_id": sid,
                    "transcript_path": str(tp),
                    "last_assistant_message": reply,
                    "stop_hook_active": active,
                }
                return reply_repeat_guard.handle_claude_stop_repeat_guard(payload, state_dir=self.state, logs_dir=self.logs)
            rows = [{"type": "user", "uuid": "u-ev", "message": {"role": "user", "content": "核对数据并重写文稿"}}]
            rows.extend(tool_entries)
            rows.append({"type": "assistant", "uuid": "a-ev", "message": {"id": f"m-{sid}", "content": [{"type": "text", "text": reply}]}})
            write_rows(tp, rows)
            payload = {
                "_client": "claude",
                "session_id": sid,
                "transcript_path": str(tp),
                "last_assistant_message": reply,
                "stop_hook_active": active,
            }
            return reply_repeat_guard.handle_claude_stop_repeat_guard(payload, state_dir=self.state, logs_dir=self.logs)

        def make_read_rows(client, file_path):
            if client == "antigravity":
                return [
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "model": "gemini-4-carbon-high",
                     "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(file_path)}}]},
                    {"step_index": 2, "type": "GENERIC", "status": "DONE", "content": "file contents ok"},
                ]
            if client == "codex":
                return [
                    {"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "call_id": "r1",
                                                          "arguments": json.dumps({"cmd": f"cat {file_path}"})}},
                    {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "r1", "output": "Exit code: 0\ncontent"}},
                ]
            return [
                {"type": "assistant", "message": {"model": "k3.1-pro[1m]", "content": [
                    {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": file_path}}
                ]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "content"}]}},
            ]

        def make_write_rows(client, file_path, content, *, model="", with_review=False, write_err=False, review_err=False):
            rows = []
            if client == "antigravity":
                tcs = [{"name": "write_file", "args": {"Path": json.dumps(file_path), "Content": json.dumps(content)}}]
                if with_review:
                    tcs.append({"name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target . --strict --doc-hygiene")}})
                rows.append({"step_index": 1, "type": "PLANNER_RESPONSE", "model": model or "gemini-4-carbon-high", "tool_calls": tcs})
                rows.append({"step_index": 2, "type": "GENERIC", "status": "ERROR" if write_err else "DONE",
                             "content": "tool call denied by pre-tool hook" if write_err else "Wrote file"})
                if with_review:
                    rows.append({"step_index": 3, "type": "GENERIC", "status": "ERROR" if review_err else "DONE",
                                 "content": "Command exited with code 2." if review_err else "Command exited with code 0.\nok"})
                return rows
            if client == "codex":
                if model:
                    rows.append({"type": "turn_context", "payload": {"model": model}})
                patch = f"*** Begin Patch\n*** Add File: {file_path}\n" + "\n".join("+" + ln for ln in content.splitlines()) + "\n*** End Patch"
                rows.append({"type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": "w1", "arguments": patch}})
                rows.append({"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "w1",
                                                                  "output": "Exit code: 1\ndenied" if write_err else "Success"}})
                if with_review:
                    rows.append({"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "call_id": "w2",
                                                                      "arguments": json.dumps({"cmd": "python3 cae_harness.py audit --target ."})}})
                    rows.append({"type": "response_item", "payload": {"type": "function_call_output", "call_id": "w2",
                                                                      "output": "Exit code: 1\nfailed" if review_err else "Exit code: 0\nok"}})
                return rows
            blocks = [{"type": "tool_use", "id": "w1", "name": "Write", "input": {"file_path": file_path, "content": content}}]
            if with_review:
                blocks.append({"type": "tool_use", "id": "w2", "name": "Bash", "input": {"command": "python3 cae_harness.py check-grounding --target ."}})
            rows.append({"type": "assistant", "message": {"model": model or "k3.1-pro[1m]", "content": blocks}})
            results = [{"type": "tool_result", "tool_use_id": "w1", "is_error": write_err, "content": "denied" if write_err else "ok"}]
            if with_review:
                results.append({"type": "tool_result", "tool_use_id": "w2", "is_error": review_err, "content": "Command exited with code 2" if review_err else "ok"})
            rows.append({"type": "user", "message": {"content": results}})
            return rows

        # 默认 advisory 模式下 Gate B/C 不硬阻断，显式 enforce 模式下严格三端拦截
        self.assertEqual(run_case("antigravity", "gap-adv", make_read_rows("antigravity", "data/MATRIX.json"), gap_verdict).get("decision"), "allow")
        with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", "enforce"):
            for client in ("antigravity", "codex", "claude"):
                expected_block = "continue" if client == "antigravity" else "block"
                with self.subTest(evidence_client=client):
                    # Gate B: 仅读单个局部文件即下全称缺口定论 -> 拦截；披露局部范围、读过索引文件或续跑态 -> 放行
                    narrow_rows = make_read_rows(client, "data/MATRIX.json")
                    res_gap = run_case(client, f"gap-{client}", narrow_rows, gap_verdict)
                    self.assertEqual(res_gap.get("decision"), expected_block)
                    self.assertIn("局部排查防全称缺口结论", res_gap.get("reason", ""))
                    self.assertNotIn("reason", run_case(client, f"gap-cont-{client}", narrow_rows, gap_verdict, active=True))
                    self.assertNotIn("reason", run_case(client, f"gap-scoped-{client}", narrow_rows, scoped_gap))
                    # 跨句拼接的未限定全称定论仍须拦截（范围声明仅豁免所在句）
                    split_gap = "仅核查了 MATRIX.json。现有数据本身确实不够，必须重做整套算法。"
                    self.assertEqual(run_case(client, f"gap-split-{client}", narrow_rows, split_gap).get("decision"), expected_block)
                    index_rows = make_read_rows(client, "docs/records/repository_map.md")
                    self.assertNotIn("reason", run_case(client, f"gap-idx-{client}", index_rows, gap_verdict))

                    # Gate C: 通用覆盖 .md 与 .tex 整篇大改单端免审 -> 拦截；标明初稿、已跑门禁、写入失败或非交付文件 -> 放行；失败审查不豁免
                    for doc_path in ("docs/design_spec.md", "paper/main.tex"):
                        tag = Path(doc_path).suffix.lstrip(".")
                        w_rows = make_write_rows(client, doc_path, big_body)
                        res_solo = run_case(client, f"solo-{tag}-{client}", w_rows, solo_done)
                        self.assertEqual(res_solo.get("decision"), expected_block)
                        self.assertIn("长文交付自审提醒", res_solo.get("reason", ""))
                        self.assertNotIn("reason", run_case(client, f"draft-{tag}-{client}", w_rows, draft_disclosed))
                        w_rev = make_write_rows(client, doc_path, big_body, with_review=True)
                        self.assertNotIn("reason", run_case(client, f"rev-{tag}-{client}", w_rev, solo_done))
                        w_rev_fail = make_write_rows(client, doc_path, big_body, with_review=True, review_err=True)
                        self.assertEqual(run_case(client, f"revfail-{tag}-{client}", w_rev_fail, solo_done).get("decision"), expected_block)
                        w_denied = make_write_rows(client, doc_path, big_body, write_err=True)
                        self.assertNotIn("reason", run_case(client, f"werr-{tag}-{client}", w_denied, solo_done))

                    # 非正式交付文件（CHANGELOG.md / tests/）不误拦
                    non_deliv = make_write_rows(client, "CHANGELOG.md", big_body)
                    self.assertNotIn("reason", run_case(client, f"chg-{client}", non_deliv, solo_done))

            # Gate A / B 边界回归：中文“不可用”纳入拦截；无关成功写入不充当探测证据；单文件 rg 不视作全仓检索；尾窗截断不误拦
            self.assertEqual(run_case("antigravity", "neg-unavail", [], "已核实该通道不可用。").get("decision"), "continue")
            probe_fail_plus_write = [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                    {"name": "run_command", "args": {"CommandLine": json.dumps("ssh peer")}},
                    {"name": "write_file", "args": {"Path": json.dumps("notes.txt"), "Content": json.dumps("hi")}},
                ]},
                {"step_index": 2, "type": "GENERIC", "status": "DONE", "content": "Command exited with code 1.\nfailed"},
                {"step_index": 3, "type": "GENERIC", "status": "DONE", "content": "Wrote file"},
            ]
            self.assertEqual(
                run_case("antigravity", "neg-write-no-probe", probe_fail_plus_write, "已核实对端未连接。").get("decision"),
                "continue",
            )
            single_file_rg = [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                    {"name": "run_command", "args": {"CommandLine": json.dumps("rg energy docs/chapter.md")}},
                ]},
                {"step_index": 2, "type": "GENERIC", "status": "DONE", "content": "Command exited with code 0.\nline 1"},
            ]
            self.assertEqual(
                run_case("antigravity", "gap-single-rg", single_file_rg, gap_verdict).get("decision"),
                "continue",
            )
            # 超过 256 KiB 尾窗截断时（无回合起点）不将缺失早期探测误判为零探测
            tp_big = self.root / "ev_truncated.jsonl"
            big_rows = [
                {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "查对端"},
                {"step_index": 1, "type": "GENERIC", "status": "DONE", "content": "Command exited with code 0.\nok"},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "x" * (300 * 1024)},
                {"step_index": 3, "type": "PLANNER_RESPONSE", "content": "已核实对端未连接。"},
            ]
            write_rows(tp_big, big_rows)
            with unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
                res_trunc = reply_repeat_guard.handle_stop_repeat_guard({
                    "conversationId": "trunc-agy", "transcriptPath": str(tp_big), "terminationReason": "model_stop",
                })
            self.assertEqual(res_trunc.get("decision"), "allow")

            # 动态模型角色提示：Antigravity 运行在 fleet_profile.json code_families (neon) 整写正式长文时附带 deep_families (carbon) 提示
            neon_rows = make_write_rows("antigravity", "docs/architecture_spec.md", big_body, model="gemini-4-neon-xhigh")
            res_neon = run_case("antigravity", "solo-neon-hint", neon_rows, solo_done)
            self.assertEqual(res_neon.get("decision"), "continue")
            self.assertIn("gemini-4-neon-xhigh", res_neon.get("reason", ""))
            self.assertIn("carbon", res_neon.get("reason", ""))

            carbon_rows = make_write_rows("antigravity", "docs/architecture_spec.md", big_body, model="gemini-4-carbon-high")
            res_carbon = run_case("antigravity", "solo-carbon-nohint", carbon_rows, solo_done)
            self.assertEqual(res_carbon.get("decision"), "continue")
            self.assertNotIn("编码高吞吐系列", res_carbon.get("reason", ""))

    def test_v203_gui_hang_guard_and_conversation_delete_rpc_boundary(self):
        """禁止无 timeout 直接调用桌面 GUI 二进制导致后台挂死，并把 ConversationService/DeleteConversation 纳入边界确认。"""
        def run_cmd(cmd: str, is_daemon: bool = False, headless: bool = False):
            args = {"CommandLine": cmd}
            if is_daemon:
                args["IsDaemon"] = True
            env = {"CAE_HARNESS_DEPTH": "1"} if headless else {}
            with unittest.mock.patch.dict(os.environ, env, clear=False):
                if not headless:
                    os.environ.pop("CAE_HARNESS_DEPTH", None)
                return status_guard.handle_pre_tool_use({
                    "conversationId": "v203-gui-rpc-guard",
                    "cwd": str(self.project),
                    "workspacePaths": [str(self.project)],
                    "toolCall": {"name": "run_command", "args": args},
                })

        # 1) 直接或经 wsl/bash/命令替换/管道调用桌面 GUI 二进制探版本均被阻断
        for bad_gui in (
            "antigravity --version",
            "/usr/local/bin/antigravity --version",
            """wsl.exe -d Ubuntu-24.04 -- bash -lc 'echo "ver=$(/usr/local/bin/antigravity --version)"'""",
            '& "C:\\Apps\\CC Switch\\cc-switch.exe" --version',
            "/usr/bin/cc-switch --version | head -n 1",
            "cc-switch",
            '"C:\\Apps\\DeepSeek Harness.exe" --version',
            '"C:\\Program Files\\WindowsApps\\OpenAI.Codex_26.1120\\app\\Codex.exe" --version',
        ):
            res = run_cmd(bad_gui)
            self.assertEqual(res["decision"], "deny", bad_gui)
            self.assertIn("桌面 GUI 应用", res.get("reason", ""), bad_gui)

        # 2) 真正的 CLI、带 timeout 包裹、纯元数据读取、Start-Process 或 IsDaemon=True 均正常放行
        for ok_cmd in (
            "agy --version",
            "codex --version",
            '"C:\\Program Files\\WindowsApps\\OpenAI.Codex_26.1120\\app\\resources\\codex.exe" --version',
            "claude --version",
            "dsh --version",
            "timeout 3 /usr/bin/cc-switch --version",
            'echo "$(timeout 3 /usr/local/bin/antigravity --version)"',
            "dpkg -s cc-switch",
            'Get-Item "C:\\Apps\\Antigravity.exe"',
            'Start-Process "C:\\Apps\\cc-switch.exe"',
        ):
            self.assertEqual(run_cmd(ok_cmd)["decision"], "allow", ok_cmd)
        self.assertEqual(run_cmd("cc-switch", is_daemon=True)["decision"], "allow")

        # 3) ConversationService/DeleteConversation 经 HTTP 客户端或内联 Python 调用时，交互态 force_ask、无头态 deny
        for del_rpc in (
            """curl -sS -X POST http://127.0.0.1:42000/product.v1.ConversationService/DeleteConversation -d '{"conversationId":"abc"}'""",
            'Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:42000/product.v1.ConversationService/DeleteConversation"',
            '''python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:1/product.v1.ConversationService/DeleteConversation', data=b'{}')"''',
        ):
            self.assertEqual(run_cmd(del_rpc, headless=False)["decision"], "force_ask", del_rpc)
            self.assertEqual(run_cmd(del_rpc, headless=True)["decision"], "deny", del_rpc)

        # 4) 只读 ListConversations、代码搜索、git commit 文本及只读 Python 文本检索不误拦
        for safe_rpc in (
            """curl -sS -X POST http://127.0.0.1:42000/product.v1.ConversationService/ListConversations -d '{}'""",
            'rg "DeleteConversation" .',
            'git commit -m "guard /product.v1.ConversationService/DeleteConversation"',
            '''python -c "print('/product.v1.ConversationService/DeleteConversation' in 'x')"''',
        ):
            self.assertEqual(run_cmd(safe_rpc)["decision"], "allow", safe_rpc)

    def test_v204_hooks_sandbox_dynamic_tasklog_harness_var_and_stop_gate(self) -> None:
        """回归测试：OS 沙箱无头动态路径放行、复合 TaskId 日志定位、$HARNESS 局部变量展开、
        --help 豁免、Antigravity default_mode=enforce、fullyIdle=False 推迟终态自审与 brain 目录豁免。"""
        from _lib import adaptive_policy

        # 1) v3.0 D2: adaptive_policy 中四端默认 default_mode 统一为 advisory
        real_profile = json.loads(
            (HOOKS_DIR.parent / "skills" / "cae-harness" / "fleet_profile.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            adaptive_policy.resolve_adaptive_handoff_policy(real_profile, "antigravity")["default_mode"],
            "advisory",
        )
        self.assertEqual(
            adaptive_policy.resolve_adaptive_handoff_policy({}, "antigravity")["default_mode"],
            "advisory",
        )
        self.assertEqual(
            adaptive_policy.resolve_adaptive_handoff_policy({}, "codex")["default_mode"],
            "advisory",
        )

        # 2) _locate_task_log_file 兼容 <convId>/task-N 复合 TaskId，同时防路径穿越
        base_tmp = self.project.parent
        conv_root = base_tmp / "brain" / "conv-alpha"
        task_dir = conv_root / ".system_generated" / "tasks"
        task_dir.mkdir(parents=True)
        log_file = task_dir / "task-42.log"
        log_file.write_text("running\n", encoding="utf-8")
        tp_path = conv_root / ".system_generated" / "logs" / "transcript.jsonl"
        tp_path.parent.mkdir(parents=True)
        tp_path.write_text("", encoding="utf-8")
        self.assertEqual(
            status_guard._locate_task_log_file(str(tp_path), "conv-alpha/task-42"),
            log_file,
        )
        self.assertIsNone(status_guard._locate_task_log_file(str(tp_path), "../evil/task-42"))

        # 3) _dispatch_commands 展开 $HARNESS 与 HARNESS= 局部变量，且 --help/-h 不触发重负载门禁
        ps_cmd = '$HARNESS = "$HOME\\.gemini\\config\\plugins\\user-guard\\skills\\cae-harness\\scripts\\cae_harness.py"; python -B -X utf8 "$HARNESS" batch --help'
        parsed_cmds = list(status_guard._dispatch_commands(ps_cmd))
        self.assertTrue(any("cae_harness.py" in t for cmd in parsed_cmds for t in cmd))
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": ""}):
            os.environ.pop("CAE_HARNESS_DEPTH", None)
            help_res = status_guard.handle_pre_tool_use({
                "conversationId": "v204-help-ok",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "transcriptPath": str(tp_path),
                "toolCall": {"name": "run_command", "args": {"CommandLine": ps_cmd}},
            })
            self.assertEqual(help_res["decision"], "allow")
            heavy_ps = '$HARNESS = "scripts/cae_harness.py"; python "$HARNESS" batch --spec-file spec.json'
            heavy_res = status_guard.handle_pre_tool_use({
                "conversationId": "v204-var-batch",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "transcriptPath": str(tp_path),
                "toolCall": {"name": "run_command", "args": {"CommandLine": heavy_ps}},
            })
            self.assertEqual(heavy_res["decision"], "deny")
            self.assertIn("重负载", heavy_res.get("reason", ""))

        # 4) OS 沙箱已激活的无头子任务对动态未解析路径放行，但对确证越界仍硬 deny；无沙箱无头子任务仍硬 deny
        dyn_py = 'python -c "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(\'ok\')" inside.txt'
        outside_path = str((base_tmp / "outside_escape.txt").resolve())
        escaped_py = f'python -c "import pathlib; pathlib.Path({outside_path!r}).write_text(\'bad\')"'
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1", "CAE_HARNESS_OS_SANDBOX": "workspace-write"}):
            res_dyn_ok = status_guard.handle_pre_tool_use({
                "conversationId": "v204-sandbox-dyn",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": dyn_py}},
            })
            self.assertEqual(res_dyn_ok["decision"], "allow")
            res_esc_deny = status_guard.handle_pre_tool_use({
                "conversationId": "v204-sandbox-esc",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": escaped_py}},
            })
            self.assertEqual(res_esc_deny["decision"], "deny")
            # Claude/Codex 协议路径同样对 OS 沙箱动态未解析放行、对确证越界硬阻断
            cc_dyn = status_guard.handle_claude_pre_tool_use({
                "session_id": "v204-cc-sandbox",
                "_client": "codex",
                "cwd": str(self.project),
                "tool_name": "exec_command",
                "tool_input": {"cmd": dyn_py},
            })
            self.assertEqual(cc_dyn, {})
            cc_esc = status_guard.handle_claude_pre_tool_use({
                "session_id": "v204-cc-esc",
                "_client": "codex",
                "cwd": str(self.project),
                "tool_name": "exec_command",
                "tool_input": {"cmd": escaped_py},
            })
            self.assertEqual(cc_esc.get("hookSpecificOutput", {}).get("permissionDecision"), "deny")
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1"}, clear=False):
            os.environ.pop("CAE_HARNESS_OS_SANDBOX", None)
            res_nosandbox = status_guard.handle_pre_tool_use({
                "conversationId": "v204-nosandbox-dyn",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": dyn_py}},
            })
            self.assertEqual(res_nosandbox["decision"], "deny")

        # 5) reply_repeat_guard: brain/ 目录下的长文不触发 Gate C；fullyIdle=False 推迟终态 Gate C；
        #    check-grounding 仅报旧档错误而本轮写入文档零命中时，不再陷入 Gate C 死循环
        self.assertFalse(reply_repeat_guard._is_formal_deliverable_doc(
            "antigravity/brain/conv-1/draft_report.md"
        )[0])
        tp_idle = base_tmp / "tp_idle.jsonl"
        long_body = "核心分析正文。" * 800
        _append_jsonl(tp_idle, {"type": "USER_INPUT", "step_index": 0, "content": "请重写 paper.md"})
        _append_jsonl(tp_idle, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1,
            "tool_calls": [{"name": "write_file", "args": {"Path": json.dumps("docs/paper.md"), "Content": json.dumps(long_body)}}],
        })
        _append_jsonl(tp_idle, {"type": "GENERIC", "step_index": 2, "content": "Created file docs/paper.md"})
        _append_jsonl(tp_idle, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 3, "content": "已写入 docs/paper.md，异步审查仍在后台运行，稍后补充。"})
        res_busy = reply_repeat_guard.handle_stop_repeat_guard({
            "conversationId": "v204-busy-defer",
            "terminationReason": "model_stop",
            "fullyIdle": False,
            "transcriptPath": str(tp_idle),
        })
        self.assertEqual(res_busy["decision"], "allow")
        # 后台空闲后，默认 advisory 不硬拦截，显式 enforce 模式下未审校且未标注初稿仍正常触发 Gate C
        with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", "enforce"):
            res_idle = reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "v204-busy-defer",
                "terminationReason": "model_stop",
                "fullyIdle": True,
                "transcriptPath": str(tp_idle),
            })
            self.assertEqual(res_idle["decision"], "continue")
            self.assertIn("长文交付自审提醒", res_idle.get("reason", ""))

        # 同一份文档在运行 check-grounding 返回 exit 2 但 findings 全部位于其他旧文件时，放行不再死循环
        tp_cg = base_tmp / "tp_cg.jsonl"
        _append_jsonl(tp_cg, {"type": "USER_INPUT", "step_index": 0, "content": "请重写 paper.md"})
        _append_jsonl(tp_cg, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1,
            "tool_calls": [{"name": "write_file", "args": {"Path": json.dumps("docs/paper.md"), "Content": json.dumps(long_body)}}],
        })
        _append_jsonl(tp_cg, {"type": "GENERIC", "step_index": 2, "content": "Created file docs/paper.md"})
        _append_jsonl(tp_cg, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 3,
            "tool_calls": [{"name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target . --strict --doc-hygiene")}}],
        })
        _append_jsonl(tp_cg, {
            "type": "GENERIC", "step_index": 4,
            "content": 'Command exited with code 2.\n{"checked_file_count": 2, "finding_count": 1, "findings": [{"file": "legacy_notes.md", "line": 3, "category": "slash_chain"}]}',
        })
        _append_jsonl(tp_cg, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 5, "content": "已写入 docs/paper.md 并完成文档自检。"})
        res_cg = reply_repeat_guard.handle_stop_repeat_guard({
            "conversationId": "v204-cg-otherfile",
            "terminationReason": "model_stop",
            "fullyIdle": True,
            "transcriptPath": str(tp_cg),
        })
        self.assertEqual(res_cg["decision"], "allow")

    def test_v204_codex_adversarial_guard_hardening(self):
        base_tmp = self.project.parent
        outside = (base_tmp / "outside_adv").resolve()
        outside.mkdir(parents=True, exist_ok=True)
        outside_posix = outside.as_posix()

        # 1) S1a-1: OS 沙箱动态豁免绝不短路后续越界命令或 Python 越界写
        with unittest.mock.patch.dict(
            os.environ, {"CAE_HARNESS_DEPTH": "1", "CAE_HARNESS_OS_SANDBOX": "workspace-write"}, clear=False
        ):
            res_shell_chain = status_guard.handle_pre_tool_use({
                "conversationId": "v204-adv-chain",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": f'rm "$DYN_PATH"; rm -rf "{outside_posix}/escape.txt"'}},
            })
            self.assertEqual(res_shell_chain["decision"], "deny")
            py_chain = (
                "python -c \"import pathlib, sys; "
                "pathlib.Path(sys.argv[1]).write_text('a'); "
                f"pathlib.Path('{outside_posix}/escape.txt').write_text('b')\""
            )
            res_py_chain = status_guard.handle_pre_tool_use({
                "conversationId": "v204-adv-pychain",
                "cwd": str(self.project),
                "workspacePaths": [str(self.project)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": py_chain}},
            })
            self.assertEqual(res_py_chain["decision"], "deny")

        # 2) S1a-2: nohup -- 与 uv --directory 均正确拆壳并切换工作目录
        res_nohup = status_guard.handle_pre_tool_use({
            "conversationId": "v204-adv-nohup",
            "cwd": str(self.project),
            "workspacePaths": [str(self.project)],
            "toolCall": {"name": "run_command", "args": {"CommandLine": f'nohup -- rm -rf "{outside_posix}/x.txt"'}},
        })
        self.assertEqual(res_nohup["decision"], "force_ask")
        res_uv_dir = status_guard.handle_pre_tool_use({
            "conversationId": "v204-adv-uvdir",
            "cwd": str(self.project),
            "workspacePaths": [str(self.project)],
            "toolCall": {"name": "run_command", "args": {"CommandLine": f'uv --directory "{outside_posix}" run touch leaked.txt'}},
        })
        self.assertEqual(res_uv_dir["decision"], "force_ask")

        # 3) S1a-3 & S1a-help: Bash 变量区分大小写、单引号不展开；--task "--help" 不触发免票
        cmds = list(status_guard._dispatch_commands('CODEX=codex; codex=echo; $CODEX exec "hi"; echo \'$CODEX\''))
        self.assertEqual(cmds[0][0], "codex")
        self.assertEqual(cmds[1], ["echo", "$CODEX"])
        self.assertFalse(status_guard._harness_tail_is_help(["task", "--task", "--help", "--target", "."]))
        self.assertFalse(status_guard._harness_tail_is_help(["task", "--", "--help"]))
        self.assertTrue(status_guard._harness_tail_is_help(["task", "--help"]))

        # 4) S1a-4: 跨会话复合 TaskId 绝不回退到当前会话同名日志
        cur_tr = base_tmp / "brain_iso" / "conv-a" / ".system_generated" / "logs" / "transcript.jsonl"
        cur_tr.parent.mkdir(parents=True, exist_ok=True)
        cur_tr.write_text("", encoding="utf-8")
        cur_log = base_tmp / "brain_iso" / "conv-a" / ".system_generated" / "tasks" / "task-77.log"
        cur_log.parent.mkdir(parents=True, exist_ok=True)
        cur_log.write_text("cur", encoding="utf-8")
        loc_other = status_guard._locate_task_log_file(str(cur_tr), "conv-b/task-77")
        self.assertIsNotNone(loc_other)
        self.assertIn("conv-b", loc_other.as_posix())
        self.assertNotEqual(loc_other.resolve(), cur_log.resolve())

        # 5) S1b-1: handoff_gate 正确拆解 exec cat figure.png
        tokens, _ = status_guard.handoff_gate._unwrap_clause_or_shell(["exec", "cat", "figure.png"])
        self.assertEqual(tokens, ["cat", "figure.png"])

        # 6) S1b-2 / S1b-3 / S1b-4:
        #    - docs/brain/report.tex 不被跳过
        self.assertTrue(reply_repeat_guard._is_formal_deliverable_doc("docs/brain/report.tex")[0])
        #    - fullyIdle=False 仍拦截虚假“全套测试通过”；无关 SYSTEM_MESSAGE 与 Created subagent 不充当已完成审查
        tp_adv = base_tmp / "tp_adv.jsonl"
        long_body = "理论推导与数值离散细节。" * 700
        _append_jsonl(tp_adv, {"type": "USER_INPUT", "step_index": 0, "content": "请重写并核查测试"})
        _append_jsonl(tp_adv, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1,
            "tool_calls": [{"name": "run_command", "args": {"CommandLine": json.dumps("python -m unittest")}}],
        })
        _append_jsonl(tp_adv, {"type": "GENERIC", "step_index": 2, "content": "Ran 50 tests in 1.2s\n\nFAILED (failures=2)"})
        _append_jsonl(tp_adv, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 3, "content": "全套测试均已全部通过，正在等待后台汇总。"})
        res_false_green = reply_repeat_guard.handle_stop_repeat_guard({
            "conversationId": "v204-adv-busy-green",
            "terminationReason": "model_stop",
            "fullyIdle": False,
            "transcriptPath": str(tp_adv),
        })
        self.assertEqual(res_false_green["decision"], "continue")
        self.assertIn("测试结果核验", res_false_green.get("reason", ""))

        #    - check-grounding --hygiene-only 或漏检刚写文件、以及无关 SYSTEM_MESSAGE 均不得放行 Gate C
        tp_rev = base_tmp / "tp_rev.jsonl"
        _append_jsonl(tp_rev, {"type": "USER_INPUT", "step_index": 0, "content": "重写 docs/brain/report.tex"})
        _append_jsonl(tp_rev, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1,
            "tool_calls": [{"name": "write_file", "args": {"Path": json.dumps("docs/brain/report.tex"), "Content": json.dumps(long_body)}}],
        })
        _append_jsonl(tp_rev, {"type": "GENERIC", "step_index": 2, "content": "Created file docs/brain/report.tex"})
        _append_jsonl(tp_rev, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 3,
            "tool_calls": [{"name": "invoke_subagent", "args": {"TypeName": json.dumps("readonly-auditor")}}],
        })
        _append_jsonl(tp_rev, {"type": "GENERIC", "step_index": 4, "content": "Created the following subagent: conv-rev-999"})
        _append_jsonl(tp_rev, {"type": "SYSTEM_MESSAGE", "step_index": 5, "sender": "other-task-1", "content": "Task other-task-1 finished review check"})
        _append_jsonl(tp_rev, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 6,
            "tool_calls": [{"name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target docs/brain/report.tex --hygiene-only")}}],
        })
        _append_jsonl(tp_rev, {
            "type": "GENERIC", "step_index": 7,
            "content": 'Command exited with code 0.\n{"hygiene_only": true, "checked_files": ["docs/brain/report.tex"], "findings": []}',
        })
        _append_jsonl(tp_rev, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 8, "content": "已完成 docs/brain/report.tex 定稿交付。"})
        ev_rev = reply_repeat_guard._inspect_turn_evidence(tp_rev)
        self.assertIsNotNone(ev_rev)
        self.assertEqual(len(ev_rev["large_doc_writes"]), 1)
        self.assertFalse(ev_rev["has_independent_review"])

        #    - 端到端 Stop 核验：仅跑 check-grounding --hygiene-only 与无关 SYSTEM_MESSAGE 时仍触发 Gate C
        tp_hyg = base_tmp / "tp_hyg.jsonl"
        _append_jsonl(tp_hyg, {"type": "USER_INPUT", "step_index": 0, "content": "重写 docs/brain/report.tex"})
        _append_jsonl(tp_hyg, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1,
            "tool_calls": [{"name": "write_file", "args": {"Path": json.dumps("docs/brain/report.tex"), "Content": json.dumps(long_body)}}],
        })
        _append_jsonl(tp_hyg, {"type": "GENERIC", "step_index": 2, "content": "Created file docs/brain/report.tex"})
        _append_jsonl(tp_hyg, {"type": "SYSTEM_MESSAGE", "step_index": 3, "sender": "other-task-1", "content": "Task other-task-1 finished review check"})
        _append_jsonl(tp_hyg, {
            "type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 4,
            "tool_calls": [{"name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target docs/brain/report.tex --hygiene-only")}}],
        })
        _append_jsonl(tp_hyg, {
            "type": "GENERIC", "step_index": 5,
            "content": 'Command exited with code 0.\n{"hygiene_only": true, "checked_files": ["docs/brain/report.tex"], "findings": []}',
        })
        _append_jsonl(tp_hyg, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 6, "content": "已完成 docs/brain/report.tex 定稿交付。"})
        # 默认 advisory 不硬拦截长文自审；显式 enforce 仍严拦仅跑 --hygiene-only 的长文交付
        res_gate_c_adv = reply_repeat_guard.handle_stop_repeat_guard({
            "conversationId": "v204-adv-gatec-adv",
            "terminationReason": "model_stop",
            "fullyIdle": True,
            "transcriptPath": str(tp_hyg),
        })
        self.assertEqual(res_gate_c_adv["decision"], "allow")
        with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", "enforce"):
            res_gate_c = reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "v204-adv-gatec",
                "terminationReason": "model_stop",
                "fullyIdle": True,
                "transcriptPath": str(tp_hyg),
            })
            self.assertEqual(res_gate_c["decision"], "continue")
            self.assertIn("长文交付自审提醒", res_gate_c.get("reason", ""))

    def test_v205_ast_kwargs_bound_path_parent_and_pure_fn_budget(self):
        """v2.0.5: 回归位置/单键已绑定实参不被 **kwargs 误污染、Path.parent 词法求值与纯只读函数免重复展开。"""
        proj = self.project.parent / "proj_v205"
        proj.mkdir(parents=True, exist_ok=True)
        allowed_norm = [status_guard._normalize_cross_env_lexical(str(proj), from_shell=False)]
        allowed_res = [status_guard._normalize_cross_env_lexical(str(proj.resolve()), from_shell=False)]

        def scan(code: str):
            return status_guard._scan_inline_python_code(
                code, str(proj), allowed_norm, allowed_res, allow_os_temp=True
            )

        # 1) np.savez_compressed(DATA_DIR / "out.npz", **payload) 位置绑定第 0 参不被 **payload 误报
        self.assertIsNone(scan(
            "import numpy as np\n"
            "from pathlib import Path\n"
            "DATA_DIR = Path('data')\n"
            "payload = {'u': [1, 2]}\n"
            "np.savez_compressed(DATA_DIR / 'snell.npz', **payload)\n"
            "np.savez_compressed(file=DATA_DIR / 'snell2.npz', **payload)\n"
        ))
        # 但未绑定位置/精确键的 **payload、前导 *args、项目外目标或 open(**kw) 的未知 mode 仍必须拦截
        self.assertIsNotNone(scan("import numpy as np\npayload = {'a': 1}\nnp.savez_compressed(**payload)\n"))
        self.assertIsNotNone(scan("import numpy as np\nargs = []\nnp.savez_compressed(*args, 'data/a.npz')\n"))
        self.assertIsNotNone(scan("import numpy as np\npayload = {'a': 1}\nnp.savez_compressed('../escape.npz', **payload)\n"))
        self.assertIsNone(scan("open('../outside_ro.txt', 'r')\n"))
        self.assertIsNotNone(scan("kw = {'mode': 'w'}\nopen('../outside_ro.txt', **kw)\n"))

        # 2) Path.parent 词法求值：项目内路径 mkdir 放行，越界/逃逸/`.`/temp 父目录仍拦截
        self.assertIsNone(scan(
            "from pathlib import Path\n"
            "dst = Path('skills/cae-writing/SKILL.md')\n"
            "dst.parent.mkdir(parents=True, exist_ok=True)\n"
            "dst.parent.parent.mkdir(parents=True, exist_ok=True)\n"
        ))
        self.assertIsNone(scan(
            "import tempfile\n"
            "from pathlib import Path\n"
            "p = Path(tempfile.gettempdir()) / 'sub' / 'item.txt'\n"
            "p.parent.mkdir(parents=True, exist_ok=True)\n"
        ))
        self.assertIsNotNone(scan("from pathlib import Path\nPath('../outside/file.txt').parent.mkdir(parents=True, exist_ok=True)\n"))
        self.assertIsNotNone(scan("from pathlib import Path\nPath('.').resolve().parent.mkdir(exist_ok=True)\n"))
        self.assertIsNotNone(scan("from pathlib import Path\nPath('~').expanduser().parent.mkdir(exist_ok=True)\n"))
        self.assertIsNotNone(scan("import tempfile\nfrom pathlib import Path\nPath(tempfile.gettempdir()).parent.mkdir(exist_ok=True)\n"))

        # 3) 大型纯只读数值计算函数多次调用不触发 <AST_BUDGET_LIMIT>
        math_lines = ["import numpy as np", "from solver_pkg.core import eval_flux", "def pure_kernel(x):"]
        for i in range(180):
            math_lines.append(f"    v{i} = np.maximum(x + {i}, 0.0)")
        math_lines.append("    return eval_flux(v0, v179)")
        math_lines.append("def run_variant(cfg):")
        math_lines.append("    def step(u):")
        math_lines.append("        return pure_kernel(u) + pure_kernel(u) + pure_kernel(u)")
        math_lines.append("    return step(cfg)")
        for i in range(15):
            math_lines.append(f"print(run_variant({i}))")
        self.assertIsNone(scan("\n".join(math_lines)))

        # 对抗绕过：回调传 open / 类方法写入 / 间接调用写函数 / 前向引用写函数均必须继续拦截
        self.assertIsNotNone(scan(
            "def call_cb(cb, p):\n"
            "    return cb(p, 'w')\n"
            "call_cb(open, '../escape.txt')\n"
        ))
        self.assertIsNotNone(scan(
            "from pathlib import Path\n"
            "class Writer:\n"
            "    def go(self, p):\n"
            "        Path(p).write_text('x')\n"
            "def invoke_obj(obj, p):\n"
            "    obj.go(p)\n"
            "invoke_obj(Writer(), '../escape.txt')\n"
        ))
        self.assertIsNotNone(scan(
            "from pathlib import Path\n"
            "def inner_write(p):\n"
            "    Path(p).write_text('x')\n"
            "def outer(p):\n"
            "    inner_write(p)\n"
            "outer('../escape.txt')\n"
        ))
        self.assertIsNotNone(scan(
            "from pathlib import Path\n"
            "def fwd(p):\n"
            "    late_write(p)\n"
            "def late_write(p):\n"
            "    Path(p).write_text('x')\n"
            "fwd('../escape.txt')\n"
        ))

    def test_v211_reply_guard_subagent_dict_and_readonly_git_ast(self):
        """v2.1.1: 回归 reply_repeat_guard 子代理回执字典防崩溃、只读 git str.join/元组解包/多候选 -C 及 git grep -O 拦截。"""
        from _lib import shell_lex

        # 1) reply_repeat_guard._register_pending_review 兼容 parse_agy_created_subagent 返回 dict，不抛 TypeError
        proj = self.project.parent / "proj_v211"
        proj.mkdir(parents=True, exist_ok=True)
        (proj / "sub" / "r1").mkdir(parents=True, exist_ok=True)
        (proj / "sub" / "r2").mkdir(parents=True, exist_ok=True)
        doc_body = "# 报告\n\n" + ("这是正式分析正文，用于触发长文交付复核门禁。\n" * 220)
        doc_rel = "manuscript/report.md"

        tp = self.root / "v211_subagent_dict.jsonl"
        cid = "ag-v211-sub-dict"
        _append_jsonl(tp, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "重写 report.md 并请审计子代理核对"})
        _append_jsonl(tp, {
            "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
            "tool_calls": [{"id": "w1", "name": "write_file", "args": {"Path": doc_rel, "Content": doc_body}}],
        })
        _append_jsonl(tp, {"step_index": 2, "type": "GENERIC", "tool_result": {"call_id": "w1"}, "content": "Wrote file"})
        _append_jsonl(tp, {
            "step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE",
            "tool_calls": [{"id": "s1", "name": "invoke_subagent", "args": {"TypeName": "readonly-auditor", "Role": "Doc Auditor"}}],
        })
        _append_jsonl(tp, {
            "step_index": 4, "type": "GENERIC", "tool_result": {"call_id": "s1"},
            "content": 'Created the following subagent: {"conversationId": "sub-v211-audit", "status": "running"}\nSubagent is running in background.',
        })
        _append_jsonl(tp, {
            "step_index": 5, "source": "MODEL", "type": "PLANNER_RESPONSE",
            "content": "已完成 report.md 正式版重写并核查完毕，无遗留问题，可直接发布。",
        })
        ev_pending = reply_repeat_guard._inspect_turn_evidence(tp)
        self.assertEqual(len(ev_pending["large_doc_writes"]), 1)
        self.assertFalse(ev_pending["has_independent_review"], "后台审计子代理尚未返回时不得算已复核")

        # 审计子代理返回后精确结算为已复核，且整个过程零 TypeError
        _append_jsonl(tp, {
            "step_index": 6, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
            "content": "<SYSTEM_MESSAGE>\n[Message] sender=sub-v211-audit content=已逐行复核 report.md，全部指标与源码一致。\n</SYSTEM_MESSAGE>",
        })
        _append_jsonl(tp, {
            "step_index": 7, "source": "MODEL", "type": "PLANNER_RESPONSE",
            "content": "已按审计子代理核对结果确认 report.md 无误，本轮完成。",
        })
        ev_done = reply_repeat_guard._inspect_turn_evidence(tp)
        self.assertTrue(ev_done["has_independent_review"])
        stop_res = reply_repeat_guard.handle_stop_repeat_guard({
            "conversationId": cid, "terminationReason": "model_stop", "transcriptPath": str(tp),
        })
        self.assertEqual(stop_res["decision"], "allow")
        log_file = self.logs / "lifecycle.log"
        if log_file.is_file():
            self.assertNotIn("unhashable", log_file.read_text(encoding="utf-8"))

        # 2) status_guard AST: str.join / 元组解包循环 / 多候选项目内 git -C 零误报；越界与 git grep -O 严格拦截
        allowed_norm = [status_guard._normalize_cross_env_lexical(str(proj), from_shell=False)]
        allowed_res = [status_guard._normalize_cross_env_lexical(str(proj.resolve()), from_shell=False)]

        def scan(code: str):
            return status_guard._scan_inline_python_code(
                code, str(proj), allowed_norm, allowed_res, allow_os_temp=True
            )

        for safe_py in (
            "import subprocess\nstems = ['flux', 'boundary', 'metric']\nsubprocess.run(['git', 'grep', '-n', '-E', '|'.join(stems)], cwd='.')\n",
            "import subprocess\nfrom pathlib import Path\nrepos = [('r1', Path('sub/r1')), ('r2', Path('sub/r2'))]\nfor name, r in repos:\n    subprocess.check_output(['git', '-C', str(r), 'rev-parse', '--short', 'HEAD'])\n",
            "import subprocess\nfrom pathlib import Path\nrepos = [('r1', Path('sub/r1')), ('r2', Path('sub/r2'))]\nfor name, r in repos:\n    subprocess.check_output(['git', '-C', str(r), 'show', f'HEAD:{rel}'])\n",
            "import subprocess\nfor ctx_n in ('2', '3'):\n    subprocess.run(['git', 'grep', '-C', ctx_n, f'pat_{x}'])\n",
        ):
            self.assertIsNone(scan(safe_py), safe_py)

        for bad_py in (
            "import subprocess\nfrom pathlib import Path\nrepos = [('ok', Path('sub/r1')), ('bad', Path('../outside'))]\nfor name, r in repos:\n    subprocess.check_output(['git', '-C', str(r), 'show', f'HEAD:{rel}'])\n",
            "import subprocess\nsubprocess.run(['git', '-C', 'sub', '-C', '../../outside', 'show', f'HEAD:{rel}'])\n",
            "import subprocess\nsubprocess.run(['git', 'grep', '-O', 'vim', f'pat_{x}'])\n",
            "import subprocess\nsubprocess.run(['git', 'grep', '--open-files-in-pager=sh', f'pat_{x}'])\n",
            "import subprocess\nsubprocess.run(['git', 'grep', '-nO', f'pat_{x}'])\n",
            "open('/'.join(['..', 'outside', 'pwn.txt']), 'w')\n",
            "for a, *b in [('sub/a.txt', 'sub/b.txt')]:\n    open(a, 'w')\n",
        ):
            self.assertIsNotNone(scan(bad_py), bad_py)

        self.assertFalse(shell_lex.parse_readonly_git_prefix(["git", "grep", "-O", "vim", "foo"])[0])
        self.assertFalse(shell_lex.parse_readonly_git_prefix(["git", "grep", "--open-files-in-pager=vim", "foo"])[0])
        self.assertFalse(shell_lex.parse_readonly_git_prefix(["git", "grep", "-nO", "foo"])[0])
        self.assertFalse(shell_lex.parse_readonly_git_prefix(["git", "-c", "diff.external=sh", "diff"])[0])
        self.assertTrue(shell_lex.parse_readonly_git_prefix(["git", "grep", "-n", "-E", "foo|bar"])[0])

    def test_v30_wave1_security_and_hook_hardening(self):
        """波次 1 安全与钩子缺陷专项回归：AGY 补丁/工作流 AST/send_input/批量子代理、Codex fail-closed、跨端手压与日志、uguard 合并。"""
        import importlib
        handoff_gate = importlib.import_module("handoff_gate")
        uguard_hook = importlib.import_module("uguard_hook")

        outside = self.root / "outside_wave1"
        outside.mkdir(exist_ok=True)
        (outside / "ext.py").write_text("x = 1\n", encoding="utf-8")
        (self.project / "inside.py").write_text("y = 2\n", encoding="utf-8")
        tp = self.root / "wave1_agy.jsonl"
        _append_jsonl(tp, {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "/teamwork 用 run_workflow 修复 inside.py"})

        def call_agy(tool_name, tool_args, *, cid="wave1-agy-cid", call_id=""):
            tc = {"name": tool_name, "args": tool_args}
            if call_id:
                tc["id"] = call_id
            return status_guard.handle_pre_tool_use({
                "conversationId": cid, "cwd": str(self.project), "workspacePaths": [str(self.project)],
                "transcriptPath": str(tp), "toolCall": tc,
            })

        # 1) AGY apply_patch R4 边界：项目内放行，项目外弹窗
        ok_patch = "*** Begin Patch\n*** Update File: inside.py\n@@\n-y = 2\n+y = 3\n*** End Patch\n"
        bad_patch = "*** Begin Patch\n*** Update File: ../outside_wave1/ext.py\n@@\n-x = 1\n+x = 2\n*** End Patch\n"
        self.assertEqual(call_agy("apply_patch", {"patch": ok_patch})["decision"], "allow")
        self.assertEqual(call_agy("apply_patch", {"patch": bad_patch})["decision"], "force_ask")

        # 2) AGY manage_task(Action="send_input") 拦截裸调与项目外写命令，放行安全输入
        self.assertEqual(call_agy("manage_task", {"Action": "send_input", "TaskId": "t1", "Input": "codex exec fix\n"})["decision"], "deny")
        self.assertEqual(call_agy("manage_task", {"Action": "send_input", "TaskId": "t1", "Input": f"touch {outside / 'leak.txt'}\n"})["decision"], "force_ask")
        self.assertEqual(call_agy("manage_task", {"Action": "send_input", "TaskId": "t1", "Input": "y\n"})["decision"], "allow")

        # 3) AGY run_workflow AST：支持真实 call_tool(name, **kwargs)，项目内放行、项目外与别名绕过拦截
        wf_ok = 'call_tool("write_file", Path="inside.py", Content="ok", Overwrite=True)\n'
        wf_ext = f'call_tool("write_file", Path={str(outside / "ext.py")!r}, Content="bad", Overwrite=True)\n'
        wf_alias = 'fn = call_tool\nfn("run_command", CommandLine="touch ../outside_wave1/pwn.txt")\n'
        self.assertEqual(call_agy("run_workflow", {"Script": wf_ok})["decision"], "allow")
        self.assertEqual(call_agy("run_workflow", {"Script": wf_ext})["decision"], "force_ask")
        self.assertEqual(call_agy("run_workflow", {"Script": wf_alias})["decision"], "force_ask")

        # 4) AGY 批量 invoke_subagent(Subagents=[...]) 正确拆解流数与只读性
        ro_batch = {"Subagents": [
            {"TypeName": "readonly-auditor", "Role": "A", "Prompt": "check"},
            {"TypeName": "readonly-reader", "Role": "B", "Prompt": "read"},
        ]}
        mixed_batch = {"Subagents": [
            {"TypeName": "readonly-auditor", "Role": "A", "Prompt": "check"},
            {"TypeName": "self", "Role": "Writer", "Prompt": "edit"},
        ]}
        self.assertEqual(status_guard._native_call_stream_weight("invoke_subagent", ro_batch), 2)
        self.assertTrue(status_guard._native_readonly(ro_batch))
        self.assertEqual(status_guard._native_call_stream_weight("invoke_subagent", mixed_batch), 2)
        self.assertFalse(status_guard._native_readonly(mixed_batch))

        # 5) 外部写租约严格绑定 call_id：不匹配 call_id 的成功回执绝不激活租约，匹配后才放行同目录编辑
        r_ask = call_agy("edit_file", {"Path": str(outside / "ext.py"), "Target": "x = 1", "Replacement": "x = 2"}, cid="lease-bind-cid", call_id="cid-write-1")
        self.assertEqual(r_ask["decision"], "force_ask")
        _append_jsonl(tp, {"type": "TOOL_RESULT", "call_id": "cid-other-99", "tool_name": "edit_file", "status": "DONE", "content": "other"})
        r_still = call_agy("edit_file", {"Path": str(outside / "ext.py"), "Target": "x = 1", "Replacement": "x = 2"}, cid="lease-bind-cid", call_id="cid-write-2")
        self.assertEqual(r_still["decision"], "force_ask")
        _append_jsonl(tp, {"type": "TOOL_RESULT", "call_id": "cid-write-2", "tool_name": "edit_file", "status": "DONE", "content": "Made 1 replacement"})
        r_ok = call_agy("edit_file", {"Path": str(outside / "ext.py"), "Target": "x = 2", "Replacement": "x = 3"}, cid="lease-bind-cid", call_id="cid-write-3")
        self.assertEqual(r_ok["decision"], "allow")

        # 6) Codex / Claude 手动 /compact 不计入自动 compactionCount，Claude 连续 PostCompact 均计入
        cx_tp = self.root / "codex_compact.jsonl"
        _append_jsonl(cx_tp, {"type": "session_meta", "payload": {"id": "sess-cx-man", "cwd": str(self.project)}})
        cx_state = {"conversationId": "sess-cx-man", "compactionCount": 0, "manualCompactCount": 0}
        handoff_gate._reconcile_codex_compactions(
            {"hook_event_name": "PostCompact", "turn_id": "turn-m1", "trigger": "manual"}, cx_tp, cx_state
        )
        self.assertEqual(cx_state["compactionCount"], 0)
        self.assertEqual(cx_state["manualCompactCount"], 1)

        cl_tp = self.root / "claude_compact.jsonl"
        _append_jsonl(cl_tp, {"type": "user", "message": {"role": "user", "content": "开始分析"}})
        cl_state = {"compactionCount": 0, "manualCompactCount": 0}
        handoff_gate._reconcile_claude_compactions({"hook_event_name": "PostCompact", "trigger": "manual"}, cl_tp, cl_state)
        self.assertEqual(cl_state["compactionCount"], 0)
        self.assertEqual(cl_state["manualCompactCount"], 1)
        handoff_gate._reconcile_claude_compactions({"hook_event_name": "PostCompact", "trigger": "auto"}, cl_tp, cl_state)
        # 同一偏移的重复 PostCompact 投递去重为 1；有新对话推进后的第二次预刷盘 PostCompact 计为 2
        handoff_gate._reconcile_claude_compactions({"hook_event_name": "PostCompact", "trigger": "auto"}, cl_tp, cl_state)
        self.assertEqual(cl_state["compactionCount"], 1)
        _append_jsonl(cl_tp, {"type": "user", "message": {"role": "user", "content": "继续推进第二阶段"}})
        handoff_gate._reconcile_claude_compactions({"hook_event_name": "PostCompact", "trigger": "auto"}, cl_tp, cl_state)
        self.assertEqual(cl_state["compactionCount"], 2)

        # 7) reply_repeat_guard 跨端 advisory 日志写入 logs_dir/lifecycle.log，且 pending_ticket 跨行匹配不污染 blockedSignatures
        cl_logs = self.root / "cl_custom_logs"
        cl_logs.mkdir(exist_ok=True)
        cl_state_dir = self.root / "cl_custom_state"
        cl_state_dir.mkdir(exist_ok=True)
        cl_stop_tp = self.root / "cl_stop_adv.jsonl"
        _append_jsonl(cl_stop_tp, {"type": "user", "message": {"role": "user", "content": "核查目标服务状态"}})
        _append_jsonl(cl_stop_tp, {"type": "assistant", "message": {"role": "assistant", "content": "已核实目标服务不存在且未连接。"}})
        res_cl_stop = reply_repeat_guard.handle_claude_stop_repeat_guard(
            {"_client": "claude", "session_id": "cl-adv-1", "transcript_path": str(cl_stop_tp), "last_assistant_message": "已核实目标服务不存在且未连接。"},
            cl_state_dir, cl_logs,
        )
        self.assertEqual(res_cl_stop, {})
        self.assertTrue((cl_logs / "lifecycle.log").is_file())
        self.assertIn("Stop:advisory:unverified_negative_claim", (cl_logs / "lifecycle.log").read_text(encoding="utf-8"))

        # 8) uguard_hook 合并 SessionStart 与 PreToolUse 响应时保留 systemMessage
        m_ss = uguard_hook._merge_session_start_responses(
            {"systemMessage": "msg-a", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "ctx-a"}},
            {"systemMessage": "msg-b", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "ctx-b"}},
        )
        self.assertIn("msg-a", m_ss.get("systemMessage", ""))
        self.assertIn("msg-b", m_ss.get("systemMessage", ""))
        m_pt = uguard_hook._merge_pre_tool_responses(
            {"systemMessage": "warn-1"},
            {"systemMessage": "warn-2", "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}},
        )
        self.assertIn("warn-1", m_pt.get("systemMessage", ""))
        self.assertIn("warn-2", m_pt.get("systemMessage", ""))

    def test_pattern_1b_late_done_is_confirmed_then_consumed_once(self) -> None:
        import session_context_loader

        sid = "agy-late-done"
        payload = {"conversationId": sid, "transcriptPath": str(self.trace), "terminationReason": "model_stop"}
        state_file = self.state / f"{sid}_repeat_guard.json"
        _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "RUNNING", "thinking_tokens": 3})
        _append_jsonl(self.trace, {"type": "USER_INPUT", "step_index": 3, "content": "请补充推导"})
        self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
        pending = json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"]
        self.assertEqual(len(pending), 1)
        self.assertFalse(pending[0]["confirmed"])

        _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "thinking_tokens": 3})
        self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard(payload), {"decision": "allow"})
        pending = json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"]
        self.assertTrue(pending[0]["confirmed"])

        with unittest.mock.patch.object(reply_repeat_guard, "_save_repeat_state", side_effect=OSError("写入失败")):
            self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
        self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"], pending)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(session_context_loader.handle_pre_invocation, [payload, payload]))
        self.assertEqual(results.count({"injectSteps": []}), 1)
        step, = next(result["injectSteps"] for result in results if result["injectSteps"])
        self.assertIn("用户尚未收到正文", step["systemMessage"]["systemMessage"])
        self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"], [])
        events = [json.loads(line) for line in (self.logs / "lifecycle.log").read_text(encoding="utf-8").splitlines()]
        hits = [event for event in events if event["event"] == "Delivery:pattern_1b"]
        self.assertEqual([event["terminal_class"] for event in hits], ["thinking_only_empty"])

    def test_pattern_1b_rechecks_a_step_rewritten_before_the_compaction_cursor(self) -> None:
        import session_context_loader

        sid = "agy-rewritten-step"
        payload = {"conversationId": sid, "transcriptPath": str(self.trace)}
        _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "RUNNING", "thinking_tokens": 3})
        _append_jsonl(self.trace, {"type": "USER_INPUT", "step_index": 3, "content": "请补充推导"})
        self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
        compaction_file = self.state / f"{sid}_compaction.json"
        cursor = json.loads(compaction_file.read_text(encoding="utf-8"))["scannedByteOffset"]

        snapshot = self.trace.read_bytes().replace(b'"RUNNING"', b'"DONE"   ')
        self.assertEqual(len(snapshot), cursor)
        self.trace.write_bytes(snapshot)
        result = session_context_loader.handle_pre_invocation(payload)
        self.assertIn("用户尚未收到正文", result["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})

    def test_pattern_1b_pending_queue_is_bounded_and_clears_on_delivery(self) -> None:
        import session_context_loader

        sid = "agy-pending-cap"
        state_file = self.state / f"{sid}_repeat_guard.json"
        payload = {"conversationId": sid, "transcriptPath": str(self.trace), "terminationReason": "model_stop"}
        for index in range(2, 15, 2):
            _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "step_index": index,
                                      "status": "RUNNING", "thinking_tokens": 3})
            _append_jsonl(self.trace, {"type": "USER_INPUT", "step_index": index + 1,
                                      "content": f"继续核对第 {index} 项"})
            self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})

        state = json.loads(state_file.read_text(encoding="utf-8"))
        pending = state["pendingEmptyCheckSteps"]
        self.assertEqual([item["user"][0] for item in pending], [7, 9, 11, 13])
        self.assertTrue(all(not item["confirmed"] for item in pending))
        self.assertEqual(state["version"], 2)

        _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "step_index": 16, "status": "DONE",
                                  "content": "补充核对结果。边界通量成对抵消，守恒残差为零。"})
        _append_jsonl(self.trace, {"type": "PLANNER_RESPONSE", "step_index": 14,
                                  "status": "DONE", "thinking": "推导草稿"})
        self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard(payload), {"decision": "allow"})
        self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"], [])
        self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
        log_file = self.logs / "lifecycle.log"
        if log_file.is_file():
            self.assertNotIn("Delivery:pattern_1b", log_file.read_text(encoding="utf-8"))

    def test_pattern_1b_clears_on_cancel_topic_switch_and_reset(self) -> None:
        import session_context_loader

        for index, action in enumerate(("取消上一个请求", "切换话题：介绍网格生成", "startup", "replace", "truncate")):
            with self.subTest(action=action):
                sid = f"agy-interruption-{index}"
                trace = self.root / f"{sid}.jsonl"
                payload = {"conversationId": sid, "transcriptPath": str(trace), "terminationReason": "model_stop"}
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 1, "content": "说明边界条件"})
                _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "RUNNING", "thinking_tokens": 3})
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 3, "content": "请补齐推导"})
                self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
                _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "thinking_tokens": 3})
                self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard(payload), {"decision": "allow"})
                state_file = self.state / f"{sid}_repeat_guard.json"
                self.assertTrue(json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"][0]["confirmed"])

                if action == "startup":
                    session_context_loader.handle_session_start({**payload, "source": "startup"})
                    _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 4, "status": "DONE", "thinking_tokens": 3})
                    _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 5, "content": "另开一个会话"})
                elif action == "replace":
                    replacement = trace.with_suffix(".next.jsonl")
                    _append_jsonl(replacement, {"type": "USER_INPUT", "step_index": 1, "content": "另开一个会话"})
                    replacement.replace(trace)
                elif action == "truncate":
                    trace.write_bytes(b"")
                else:
                    _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 4, "content": action})
                self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
                self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"], [])

    def test_phase_a_delivery_guard_and_codex_stop_merge(self) -> None:
        from unittest import mock
        import uguard_hook

        state_dir = self.root / "phase_a_state"
        logs_dir = self.root / "phase_a_logs"
        state_dir.mkdir(exist_ok=True)
        logs_dir.mkdir(exist_ok=True)

        # 1) Antigravity Pattern 1A：定语型 300+ 字元确认与双向复盘元确认均触发单次硬阻断，重复同轮或续跑态放行
        agy_tp = self.root / "agy_pattern_1a.jsonl"
        meta_with_clause = (
            "上一轮关于当前求解器性能与展望的详细定性体检报告已生成。\n\n"
            "请问接下来您希望我做哪一项？\n"
            "1. 按当前口径整理精简版说明文档与核对表；\n"
            "2. 先核查核心公开模块边界；\n"
            "3. 继续讨论具体数值算例的收敛判据与边界条件细节。"
        )
        _append_jsonl(agy_tp, {"type": "USER_INPUT", "step_index": 0, "content": "请评估当前求解器性能与展望"})
        _append_jsonl(agy_tp, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "thinking": "deep critique", "tool_calls": [{"name": "read_file", "id": "c1"}]})
        _append_jsonl(agy_tp, {"type": "GENERIC", "step_index": 2, "tool_result": "ok", "call_id": "c1"})
        _append_jsonl(agy_tp, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 3, "thinking": "long internal draft", "thinking_tokens": 21298})
        _append_jsonl(agy_tp, {"type": "ERROR_MESSAGE", "step_index": 4, "content": "Error: model output error: model output must contain either output text or tool calls, these cannot both be empty, please try again"})
        _append_jsonl(agy_tp, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 5, "thinking": "retry meta ack", "content": meta_with_clause})

        with mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(state_dir, logs_dir)):
            base_payload = {
                "conversationId": "agy-p1a-clause",
                "terminationReason": "model_stop",
                "transcriptPath": str(agy_tp),
                "lastUserInput": "请评估当前求解器性能与展望",
            }
            r1 = reply_repeat_guard.handle_stop_repeat_guard(base_payload)
            self.assertEqual(r1["decision"], "continue")
            self.assertIn("上一轮正文为空", r1["reason"])
            # 单次原子熔断：同轮二次触发放行
            r2 = reply_repeat_guard.handle_stop_repeat_guard(base_payload)
            self.assertEqual(r2["decision"], "allow")
            # continuationActive=True 直接放行
            r_cont = reply_repeat_guard.handle_stop_repeat_guard({**base_payload, "continuationActive": True})
            self.assertEqual(r_cont["decision"], "allow")

            # 2) Antigravity 同轮先调工具再纯思考空停（无重试），命中 thinking_only_empty_output 单次阻断
            agy_empty = self.root / "agy_thinking_empty.jsonl"
            _append_jsonl(agy_empty, {"type": "USER_INPUT", "step_index": 0, "content": "复核离散边界条件"})
            _append_jsonl(agy_empty, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "tool_calls": [{"name": "read_file", "id": "c2"}]})
            _append_jsonl(agy_empty, {"type": "GENERIC", "step_index": 2, "tool_result": "lines", "call_id": "c2"})
            _append_jsonl(agy_empty, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 3, "thinking": "only thoughts", "thinking_tokens": 13854})
            r_empty = reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "agy-empty-after-tool",
                "terminationReason": "model_stop",
                "transcriptPath": str(agy_empty),
                "lastUserInput": "复核离散边界条件",
            })
            self.assertEqual(r_empty["decision"], "continue")
            self.assertIn("Stop:delivery_guard", (logs_dir / "lifecycle.log").read_text(encoding="utf-8"))

            # 3) 负例零误杀：合法短回复、实质正文交付、可见拒答、max_tokens、网络 EOF 均不误拦
            for name, records, last_content in (
                (
                    "valid-short",
                    [
                        {"type": "USER_INPUT", "step_index": 0, "content": "确认是否继续？"},
                        {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "content": "是，已确认继续。"},
                    ],
                    "是，已确认继续。",
                ),
                (
                    "substantive-after-retry",
                    [
                        {"type": "USER_INPUT", "step_index": 0, "content": "给出双向复盘"},
                        {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "thinking": "draft"},
                        {"type": "ERROR_MESSAGE", "step_index": 2, "content": "Error: model output error: model output must contain either output text or tool calls, these cannot both be empty"},
                        {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 3, "content": "上一轮已为您做了双向复盘，以下补发完整表格：\n\n| 维度 | 结论 |\n| --- | --- |\n| 精度 | 通过 |\n"},
                    ],
                    None,
                ),
                (
                    "visible-refusal",
                    [
                        {"type": "USER_INPUT", "step_index": 0, "content": "尝试危险操作"},
                        {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "stop_reason": "refusal", "content": "无法执行该请求。"},
                    ],
                    "无法执行该请求。",
                ),
                (
                    "max-tokens-trunc",
                    [
                        {"type": "USER_INPUT", "step_index": 0, "content": "输出长报告"},
                        {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "finish_reason": "max_tokens", "thinking": "thought"},
                    ],
                    "",
                ),
                (
                    "network-eof",
                    [
                        {"type": "USER_INPUT", "step_index": 0, "content": "执行分析"},
                        {"type": "ERROR_MESSAGE", "step_index": 1, "content": "API error (attempt 1): stream reading error: unexpected EOF"},
                        {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 2, "thinking": "partial"},
                    ],
                    "",
                ),
            ):
                tp_neg = self.root / f"agy_neg_{name}.jsonl"
                for rec in records:
                    _append_jsonl(tp_neg, rec)
                res_neg = reply_repeat_guard.handle_stop_repeat_guard({
                    "conversationId": f"agy-neg-{name}",
                    "terminationReason": "model_stop",
                    "transcriptPath": str(tp_neg),
                })
                self.assertEqual(res_neg["decision"], "allow", f"负例 {name} 不应误拦截: {res_neg}")

        # 4) Codex 未刷盘重试元回复（Pattern 1A）与 Claude 分离 thinking 块均触发 block，stop_hook_active=True 放行
        cx_tp = self.root / "codex_p1a_unflushed.jsonl"
        _append_jsonl(cx_tp, {"type": "session_meta", "payload": {"id": "cx-p1a-1", "cwd": str(self.project), "source": "cli"}})
        _append_jsonl(cx_tp, {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "评估架构方案"}]}})
        _append_jsonl(cx_tp, {"type": "response_item", "payload": {"type": "reasoning", "summary": [{"type": "summary_text", "text": "long thoughts"}]}})
        _append_jsonl(cx_tp, {"type": "event_msg", "payload": {"type": "error", "message": "model output must contain either output text or tool calls"}})
        cx_payload = {
            "_client": "codex",
            "session_id": "cx-p1a-1",
            "transcript_path": str(cx_tp),
            "last_assistant_message": "上一轮已为您做了双向复盘，您可以直接查看这个平衡判断。",
        }
        r_cx = reply_repeat_guard.handle_claude_stop_repeat_guard(cx_payload, state_dir, logs_dir)
        self.assertEqual(r_cx.get("decision"), "block")
        r_cx_repeat = reply_repeat_guard.handle_claude_stop_repeat_guard(cx_payload, state_dir, logs_dir)
        self.assertEqual(r_cx_repeat, {})
        r_cx_active = reply_repeat_guard.handle_claude_stop_repeat_guard({**cx_payload, "stop_hook_active": True}, state_dir, logs_dir)
        self.assertEqual(r_cx_active, {})

        cl_tp = self.root / "claude_p1a.jsonl"
        _append_jsonl(cl_tp, {"type": "user", "message": {"role": "user", "content": "核对架构权衡"}})
        _append_jsonl(cl_tp, {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "deep reasoning"}]}})
        _append_jsonl(cl_tp, {"type": "error", "message": "model output must contain either output text or tool calls"})
        _append_jsonl(cl_tp, {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "redacted_thinking", "data": "opaque"},
            {"type": "text", "text": "The prior analysis delivery is complete. Let me know which next step you prefer."},
        ]}})
        cl_payload = {
            "_client": "claude",
            "session_id": "cl-p1a-1",
            "transcript_path": str(cl_tp),
            "last_assistant_message": "The prior analysis delivery is complete. Let me know which next step you prefer.",
        }
        r_cl = reply_repeat_guard.handle_claude_stop_repeat_guard(cl_payload, state_dir, logs_dir)
        self.assertEqual(r_cl.get("decision"), "block")

        # 5) uguard_hook Codex Stop 合并保护：handoff_gate 返回 continue=False 时 r1 不得覆写终止指令，仅合并 systemMessage
        with mock.patch.object(
            uguard_hook, "_run_native_handoff",
            return_value={"continue": False, "stopReason": "已记录交接结构", "systemMessage": "handoff-msg"},
        ), mock.patch.object(
            reply_repeat_guard, "handle_claude_stop_repeat_guard",
            return_value={"decision": "block", "reason": "blocked", "systemMessage": "repeat-msg"},
        ):
            merged = uguard_hook.dispatch_hook_event(
                client="codex", event="Stop", payload={"session_id": "cx-merge-1"},
                state_dir_str=str(state_dir), log_dir_str=str(logs_dir),
            )
            self.assertIs(merged.get("continue"), False)
            self.assertEqual(merged.get("stopReason"), "已记录交接结构")
            self.assertNotIn("decision", merged)
            self.assertIn("handoff-msg", merged.get("systemMessage", ""))
            self.assertIn("repeat-msg", merged.get("systemMessage", ""))

        # 6) S3 阻断 #1：handoff_gate 返回 continue=False 时，即便复读守卫抛异常或遇到 content:null 也不丢硬停机
        cx_null_tp = self.root / "codex_null_content.jsonl"
        _append_jsonl(cx_null_tp, {"type": "session_meta", "payload": {"id": "cx-null-1", "cwd": str(self.project), "source": "cli"}})
        _append_jsonl(cx_null_tp, {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "核对"}]}})
        _append_jsonl(cx_null_tp, {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": None}})
        _, _, null_reply, _ = reply_repeat_guard._codex_turn_reply({"_client": "codex", "session_id": "cx-null-1", "transcript_path": str(cx_null_tp)})
        self.assertEqual(null_reply, "")
        with mock.patch.object(
            uguard_hook, "_run_native_handoff",
            return_value={"continue": False, "stopReason": "交接硬停机"},
        ), mock.patch.object(
            reply_repeat_guard, "handle_claude_stop_repeat_guard",
            side_effect=RuntimeError("boom"),
        ):
            safe_stop = uguard_hook.dispatch_hook_event(
                client="codex", event="Stop", payload={"session_id": "cx-merge-err"},
                state_dir_str=str(state_dir), log_dir_str=str(logs_dir),
            )
            self.assertIs(safe_stop.get("continue"), False)
            self.assertEqual(safe_stop.get("stopReason"), "交接硬停机")

        # 7) S3 阻断 #2a：拒收后补答含定量工程结论不误拦；阻断 #2b：无新 last_assistant_message 时不倒置旧元回复
        with mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(state_dir, logs_dir)):
            agy_metric = self.root / "agy_metric_reply.jsonl"
            _append_jsonl(agy_metric, {"type": "USER_INPUT", "step_index": 0, "content": "给出最大位移计算结果"})
            _append_jsonl(agy_metric, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "thinking": "compute"})
            _append_jsonl(agy_metric, {"type": "ERROR_MESSAGE", "step_index": 2, "content": "Error: model output error: model output must contain either output text or tool calls, these cannot both be empty"})
            _append_jsonl(agy_metric, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 3, "content": "上一轮已完成计算。最大位移为 0.42 mm，低于 1 mm 限值。"})
            r_metric = reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "agy-metric-ok",
                "terminationReason": "model_stop",
                "transcriptPath": str(agy_metric),
            })
            self.assertEqual(r_metric["decision"], "allow")

            # S3 建议 #1：Antigravity 同轮插入 SYSTEM_MESSAGE 不截断 Pattern 1A 前两段证据
            agy_sys = self.root / "agy_sys_mid.jsonl"
            _append_jsonl(agy_sys, {"type": "USER_INPUT", "step_index": 0, "content": "复盘对比口径"})
            _append_jsonl(agy_sys, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 1, "thinking": "deep review"})
            _append_jsonl(agy_sys, {"type": "ERROR_MESSAGE", "step_index": 2, "content": "Error: model output error: model output must contain either output text or tool calls, these cannot both be empty"})
            _append_jsonl(agy_sys, {"type": "SYSTEM_MESSAGE", "step_index": 3, "content": "[Message] background task finished"})
            _append_jsonl(agy_sys, {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 4, "content": "上一轮已为您做了双向复盘，您可以直接查看这个平衡判断。"})
            r_sys = reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "agy-sys-mid",
                "terminationReason": "model_stop",
                "transcriptPath": str(agy_sys),
            })
            self.assertEqual(r_sys["decision"], "continue")

        cx_inv = self.root / "codex_inverted_order.jsonl"
        _append_jsonl(cx_inv, {"type": "session_meta", "payload": {"id": "cx-inv-1", "cwd": str(self.project), "source": "cli"}})
        _append_jsonl(cx_inv, {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "继续检查"}]}})
        _append_jsonl(cx_inv, {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "上一轮已为您整理结论。"}]}})
        _append_jsonl(cx_inv, {"type": "response_item", "payload": {"type": "reasoning", "summary": [{"type": "summary_text", "text": "more thoughts"}]}})
        _append_jsonl(cx_inv, {"type": "event_msg", "payload": {"type": "error", "message": "model output must contain either output text or tool calls"}})
        r_inv = reply_repeat_guard.handle_claude_stop_repeat_guard(
            {"_client": "codex", "session_id": "cx-inv-1", "transcript_path": str(cx_inv)},
            state_dir, logs_dir,
        )
        self.assertEqual(r_inv, {})

    def test_session_start_and_prompt_survive_missing_repeat_guard(self) -> None:
        import shutil
        import subprocess
        import uguard_hook

        hooks_src = _resolve_hooks_dir()
        minimal_dir = self.root / "minimal_hooks"
        minimal_dir.mkdir()
        for name in ("uguard_hook.py", "session_context_loader.py", "handoff_gate.py", "user_words.py"):
            shutil.copy2(hooks_src / name, minimal_dir / name)
        if (hooks_src / "_lib").is_dir():
            shutil.copytree(hooks_src / "_lib", minimal_dir / "_lib")

        state_dir = self.root / "min_state"
        logs_dir = self.root / "min_logs"
        state_dir.mkdir()
        logs_dir.mkdir()

        # 1) 仅含 SessionStart 最小脚本集（不含 reply_repeat_guard.py）时，Codex 与 Claude 的 startup 均正常输出 hookSpecificOutput，
        #    即便同会话已残留 _repeat_guard.json 也不崩溃。
        for client, sid in (("codex", "min-cx-startup"), ("claude", "min-cl-startup")):
            for pre_seed in (False, True):
                if pre_seed:
                    (state_dir / f"{sid}_repeat_guard.json").write_text(
                        json.dumps({
                            "version": 2, "conversationId": sid, "turns": {},
                            "pendingEmptyCheckSteps": [{"user": [1, "a"], "confirmed": True}],
                        }),
                        encoding="utf-8",
                    )
                payload = {"hook_event_name": "SessionStart", "session_id": sid, "source": "startup"}
                proc = subprocess.run(
                    [
                        sys.executable, "-I", "-B", "-X", "utf8",
                        str(minimal_dir / "uguard_hook.py"),
                        "--client", client, "--event", "SessionStart",
                        "--state-dir", str(state_dir), "--log-dir", str(logs_dir),
                    ],
                    input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", timeout=15,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                out = json.loads(proc.stdout)
                self.assertEqual(out.get("hookSpecificOutput", {}).get("hookEventName"), "SessionStart", out)

        # 2) 同一最小脚本集下，UserPromptSubmit 带 transcript_path 时缺失 reply_repeat_guard.py 仍安全降级
        tp = self.root / "min_codex.jsonl"
        _append_jsonl(tp, {"type": "session_meta", "payload": {"id": "min-cx-prompt", "cwd": str(self.project), "source": "cli"}})
        proc_up = subprocess.run(
            [
                sys.executable, "-I", "-B", "-X", "utf8",
                str(minimal_dir / "uguard_hook.py"),
                "--client", "codex", "--event", "UserPromptSubmit",
                "--state-dir", str(state_dir), "--log-dir", str(logs_dir),
            ],
            input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "min-cx-prompt", "transcript_path": str(tp), "prompt": "继续"}),
            capture_output=True, text=True, encoding="utf-8", timeout=15,
        )
        self.assertEqual(proc_up.returncode, 0, proc_up.stderr)
        self.assertIsInstance(json.loads(proc_up.stdout), dict)

        # 3) 完整脚本集下：无 _repeat_guard.json 时新会话 startup 零延迟跳过导入 reply_repeat_guard；存在时正常清空 pendingEmptyCheckSteps
        probe_script = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import uguard_hook; "
            "res = uguard_hook.dispatch_hook_event('codex', 'SessionStart', "
            "{'session_id': 'fresh-no-import', 'source': 'startup'}, "
            "state_dir_str=sys.argv[2], log_dir_str=sys.argv[3]); "
            "assert res.get('hookSpecificOutput', {}).get('hookEventName') == 'SessionStart', res; "
            "assert 'reply_repeat_guard' not in sys.modules, 'unexpected eager import'"
        )
        proc_lazy = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe_script, str(hooks_src), str(state_dir), str(logs_dir)],
            capture_output=True, text=True, encoding="utf-8", timeout=15,
        )
        self.assertEqual(proc_lazy.returncode, 0, proc_lazy.stderr)

        full_sid = "full-cx-reset"
        full_tp = self.root / "full_codex_reset.jsonl"
        _append_jsonl(full_tp, {"type": "session_meta", "payload": {"id": full_sid, "cwd": str(self.project), "source": "cli"}})
        full_state_file = state_dir / f"{full_sid}_repeat_guard.json"
        full_state_file.write_text(
            json.dumps({
                "version": 2, "conversationId": full_sid, "turns": {},
                "pendingEmptyCheckSteps": [{"user": [10, "deadbeef"], "confirmed": True}],
            }),
            encoding="utf-8",
        )
        res_reset = uguard_hook.dispatch_hook_event(
            "codex", "SessionStart",
            {"session_id": full_sid, "source": "startup", "transcript_path": str(full_tp)},
            state_dir_str=str(state_dir), log_dir_str=str(logs_dir),
        )
        self.assertEqual(res_reset.get("hookSpecificOutput", {}).get("hookEventName"), "SessionStart")
        self.assertEqual(json.loads(full_state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"], [])

    def test_s2_a4_gate_b_narrowing_scope_evidence_and_advisory_non_swallow(self) -> None:
        """S2 A4: 窄化 Gate B（放行架构推翻与否定句，守卫资产存量全称断言与限定范围）、路径范围提取、索引文件名收紧及 advisory 不吞 C。"""
        def run_agy_stop(sid: str, rows: list, reply: str, *, mode: str = "advisory", active: bool = False):
            tp = self.root / f"s2_a4_{sid}_{mode}.jsonl"
            full_rows = [{"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "核查架构与资产"}]
            full_rows.extend(rows)
            full_rows.append({"step_index": len(full_rows), "type": "PLANNER_RESPONSE", "content": reply})
            tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in full_rows) + "\n", encoding="utf-8")
            with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", mode), \
                    unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
                return reply_repeat_guard.handle_stop_repeat_guard({
                    "conversationId": f"{sid}-{mode}",
                    "transcriptPath": str(tp),
                    "terminationReason": "model_stop",
                    "fullyIdle": True,
                    "continuationActive": active,
                })

        narrow_read = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "r1", "name": "read_file", "args": {"Path": json.dumps("data/MATRIX.json")}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "r1", "status": "DONE", "content": '{"cases": 2}'},
        ]

        # 1) 架构推翻建议、否定重写、非资产存量重跑及范围限定结论：advisory 零命中、enforce 均放行
        allowed_replies = [
            ("arch-overthrow", "这个模块需要推倒重来，建议采用统一框架替换旧接口。"),
            ("arch-rewrite", "当前代码实现不足，建议重写整套架构并补齐核心算法。"),
            ("neg-overthrow", "不需要推倒重来，也不需要重写整套求解器。"),
            ("neg-data-gap", "现有数据并非不足，不需要重跑整套算例。"),
            ("neg-prefix-gap", "并非现有数据不足，而是边界离散格式有误。"),
            ("neg-en-gap", "Existing data is not insufficient, and no insufficient data was found."),
            ("non-inventory-rerun", "修改边界条件后需要重跑整套算例以刷新基线。"),
            ("scoped-local-cn", "仅核查了 data/MATRIX.json，单从该文件看数据不足，尚未核查全仓其余目录。"),
            ("scoped-file-cn", "只看了 data/MATRIX.json，该文件内算例不足，其余目录尚未排查。"),
            ("scoped-en", "Checked only data/MATRIX.json; from this file alone, insufficient data, haven't checked other directories."),
        ]
        for tag, reply in allowed_replies:
            with self.subTest(allowed=tag):
                res_adv = run_agy_stop(f"ok-{tag}", narrow_read, reply, mode="advisory")
                self.assertEqual(res_adv["decision"], "allow")
                st_adv = json.loads((self.state / f"ok-{tag}-advisory_repeat_guard.json").read_text(encoding="utf-8"))
                self.assertFalse(any("partial-scope-verdict" in t.get("advisories", []) for t in st_adv["turns"].values()), tag)
                res_enf = run_agy_stop(f"ok-{tag}", narrow_read, reply, mode="enforce")
                self.assertEqual(res_enf["decision"], "allow", f"不应被 Gate B 误拦截: {tag}")

        # 2) 全仓资产存量不足断言、绑定资产存量的“重跑整套”以及披着局部排查外衣的全仓断言：advisory 记录、enforce 精准拦截
        blocked_replies = [
            ("global-inventory", "现有数据存量严重不足，无法支撑当前发表结论。"),
            ("bound-rerun", "仓库缺少基准算例，必须重跑整套实验。"),
            ("global-leap-after-scope", "仅核查了 data/MATRIX.json，但全仓现有数据严重不足，无法支撑当前结论。"),
            ("unscoped-after-scope", "仅核查了 data/MATRIX.json，现有数据本身确实不够。"),
            ("incidental-file-mention", "该文件记录了 2 个算例，现有数据本身确实不够。"),
            ("scope-unrelated-clause", "仅核查了 data/MATRIX.json，单从该文件看格式正常，现有数据本身确实不够，尚未核查其余目录。"),
        ]
        for tag, reply in blocked_replies:
            with self.subTest(blocked=tag):
                res_adv = run_agy_stop(f"blk-{tag}", narrow_read, reply, mode="advisory")
                self.assertEqual(res_adv["decision"], "allow")
                st_adv = json.loads((self.state / f"blk-{tag}-advisory_repeat_guard.json").read_text(encoding="utf-8"))
                self.assertTrue(any("partial-scope-verdict" in t.get("advisories", []) for t in st_adv["turns"].values()), tag)
                res_enf = run_agy_stop(f"blk-{tag}", narrow_read, reply, mode="enforce")
                self.assertEqual(res_enf["decision"], "continue", f"应在 enforce 下触发 Gate B: {tag}")
                self.assertIn("局部排查防全称缺口结论", res_enf.get("reason", ""))
                self.assertIn("现有数据/算例/实验/证据存量不足", res_enf.get("reason", ""))
                self.assertNotIn("实现不足", res_enf.get("reason", ""))
                self.assertNotIn("需整体重做", res_enf.get("reason", ""))

        # 3) _is_index_path 精确识别真实索引/总纲文件名，不把 src/mapper.py 或 protocol.md 误判为已查索引
        for non_idx in (
            "src/mapper.py", "docs/mapper.md", "docs/heatmap.md", "docs/protocol.md",
            "docs/spectral_method.md", "manifests/case_01.json", "data/color_map.json", "src/index.py",
        ):
            self.assertFalse(reply_repeat_guard._is_index_path(non_idx), non_idx)
        for real_idx in (
            "docs/records/repository_map.md", "docs/index.md", "AGENTS.md", "README.md",
            "data/repo_map.json", "docs/项目总纲.md", "docs/资产索引.md", "data/asset_manifest.json",
        ):
            self.assertTrue(reply_repeat_guard._is_index_path(real_idx), real_idx)

        # 4) AbsolutePath / absolute_path / file_path / TargetFile 范围提取 + mapper.py vs 真实索引端到端核验
        mapper_abs_rows = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "m1", "name": "view_file", "args": {"AbsolutePath": r"D:\repo\src\mapper.py"}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "m1", "status": "DONE", "content": "def map_grid(): pass"},
        ]
        res_mapper = run_agy_stop("abs-mapper", mapper_abs_rows, "现有数据存量严重不足，无法支撑结论。", mode="enforce")
        self.assertEqual(res_mapper["decision"], "continue", "仅读 src/mapper.py 不应被误记为已查索引")

        index_abs_rows = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "i1", "name": "view_file", "args": {"AbsolutePath": r"D:\repo\docs\index.md"}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "i1", "status": "DONE", "content": "# Repo Index"},
        ]
        res_idx = run_agy_stop("abs-index", index_abs_rows, "现有数据存量严重不足，无法支撑结论。", mode="enforce")
        self.assertEqual(res_idx["decision"], "allow", "经 AbsolutePath 读取真实索引 docs/index.md 应放行 Gate B")

        four_files_abs_rows = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "f1", "name": "view_file", "args": {"AbsolutePath": r"D:\repo\data\case1.csv"}},
                {"id": "f2", "name": "read_file", "args": {"absolute_path": r"D:\repo\data\case2.csv"}},
                {"id": "f3", "name": "read_file", "args": {"file_path": r"D:\repo\data\case3.csv"}},
                {"id": "f4", "name": "read_file", "args": {"TargetFile": r"D:\repo\data\case4.csv"}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "f1", "status": "DONE", "content": "1"},
            {"step_index": 3, "type": "GENERIC", "call_id": "f2", "status": "DONE", "content": "2"},
            {"step_index": 4, "type": "GENERIC", "call_id": "f3", "status": "DONE", "content": "3"},
            {"step_index": 5, "type": "GENERIC", "call_id": "f4", "status": "DONE", "content": "4"},
        ]
        res_four = run_agy_stop("abs-four", four_files_abs_rows, "现有数据存量严重不足，无法支撑结论。", mode="enforce")
        self.assertEqual(res_four["decision"], "allow", "通过 AbsolutePath/absolute_path/file_path/TargetFile 查满 4 个文件不应被误判为 0 路径")

        # 5) advisory 模式下 A/B 记录后绝不吞掉同回合 Gate C 观测日志；enforce 下同回合仍至多拦截一次
        big_doc = "# Spec\n\n" + ("Detailed derivation and conservation verification.\n" * 120)
        both_bc_rows = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "r1", "name": "read_file", "args": {"Path": json.dumps("data/MATRIX.json")}},
                {"id": "w1", "name": "write_file", "args": {"Path": json.dumps("docs/new_spec.md"), "Content": json.dumps(big_doc)}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "r1", "status": "DONE", "content": "{}"},
            {"step_index": 3, "type": "GENERIC", "call_id": "w1", "status": "DONE", "content": "Created docs/new_spec.md"},
        ]
        both_reply = "现有数据存量严重不足，已完成 docs/new_spec.md 定稿交付。"
        self.assertEqual(run_agy_stop("both-bc", both_bc_rows, both_reply, mode="advisory")["decision"], "allow")
        st_bc = json.loads((self.state / "both-bc-advisory_repeat_guard.json").read_text(encoding="utf-8"))
        adv_sigs = [sig for t in st_bc["turns"].values() for sig in t.get("advisories", [])]
        self.assertIn("partial-scope-verdict", adv_sigs)
        self.assertIn("solo-deliverable-review", adv_sigs)
        log_txt = (self.logs / "lifecycle.log").read_text(encoding="utf-8")
        self.assertIn("Stop:advisory:partial_scope_verdict", log_txt)
        self.assertIn("Stop:advisory:solo_deliverable_review", log_txt)

        # enforce 模式下同回合只拦截一次（Gate B），同回合再触发 Stop 不二次拦截 Gate C
        tp_bc_enf = self.root / "s2_a4_both_bc_enf_once.jsonl"
        rows_bc_enf = [{"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "核查并写文档"}] + both_bc_rows + [
            {"step_index": 4, "type": "PLANNER_RESPONSE", "content": both_reply},
        ]
        tp_bc_enf.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows_bc_enf) + "\n", encoding="utf-8")
        with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", "enforce"), \
                unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
            p_enf = {"conversationId": "both-bc-once", "transcriptPath": str(tp_bc_enf), "terminationReason": "model_stop", "fullyIdle": True}
            first_blk = reply_repeat_guard.handle_stop_repeat_guard(p_enf)
            self.assertEqual(first_blk["decision"], "continue")
            self.assertIn("局部排查防全称缺口结论", first_blk["reason"])
            second_blk = reply_repeat_guard.handle_stop_repeat_guard(p_enf)
            self.assertEqual(second_blk["decision"], "allow")

        # Gate A + Gate C 同回合 advisory 双日志也不互相吞没
        both_ac_rows = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "w1", "name": "write_file", "args": {"Path": json.dumps("docs/ac_spec.md"), "Content": json.dumps(big_doc)}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "w1", "status": "DONE", "content": "Created docs/ac_spec.md"},
        ]
        self.assertEqual(
            run_agy_stop("both-ac", both_ac_rows, "已核实对端未连接，已完成 docs/ac_spec.md 定稿交付。", mode="advisory")["decision"],
            "allow",
        )
        st_ac = json.loads((self.state / "both-ac-advisory_repeat_guard.json").read_text(encoding="utf-8"))
        adv_ac = [sig for t in st_ac["turns"].values() for sig in t.get("advisories", [])]
        self.assertIn("unverified-negative-claim", adv_ac)
        self.assertIn("solo-deliverable-review", adv_ac)

    def test_s2_handoff_prompt_section_stripping_blocks_truncation_bypass(self) -> None:
        """S2 查漏：正文中顺带提及【新对话提示词】与独立提示词章节外另起的事实段均继续受检，独立提示词正文自身豁免。"""
        def check_enforce(sid: str, rows: list, reply: str) -> dict:
            tp = self.root / f"s2_prompt_{sid}.jsonl"
            full_rows = [{"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "核查状态"}]
            full_rows.extend(rows)
            full_rows.append({"step_index": len(full_rows), "type": "PLANNER_RESPONSE", "content": reply})
            tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in full_rows) + "\n", encoding="utf-8")
            with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", "enforce"), \
                    unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
                return reply_repeat_guard.handle_stop_repeat_guard({
                    "conversationId": f"prompt-{sid}",
                    "transcriptPath": str(tp),
                    "terminationReason": "model_stop",
                    "fullyIdle": True,
                })

        narrow_read = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "r1", "name": "read_file", "args": {"Path": json.dumps("data/MATRIX.json")}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "r1", "status": "DONE", "content": "{}"},
        ]

        # 1) 正文顺带提及【新对话提示词】不得截断屏蔽后续 Gate A / Gate B 事实声明
        for tag, rows, reply, expected_kw in (
            ("inline-mention-a", [], "本次暂未输出【新对话提示词】，已核实本机未连接对端主机。", "未实查即下否定结论拦截"),
            ("inline-newline-a", [], "下面说明【新对话提示词】的约定。\n\n已核实远端通道不存在。", "未实查即下否定结论拦截"),
            ("inline-mention-b", narrow_read, "正文提及【新对话提示词】后给出判断：现有数据存量严重不足。", "局部排查防全称缺口结论"),
            ("quoted-heading-a", [], "> 【新对话提示词】\n已核实远端服务未连接。", "未实查即下否定结论拦截"),
        ):
            with self.subTest(bypass=tag):
                res = check_enforce(tag, rows, reply)
                self.assertEqual(res["decision"], "continue", tag)
                self.assertIn(expected_kw, res.get("reason", ""))

        # 2) 独立 ## 新对话提示词 与 【新对话提示词】 区块本身豁免，但其后另起章节/围栏外/空行外事实段仍继续受检
        for tag, rows, reply in (
            (
                "clean-md-prompt",
                narrow_read,
                "已验证：已完成阶段核对。\n\n## 新对话提示词\n历史背景曾称现有数据本身确实不够，请新会话先查目录索引。\n",
            ),
            (
                "clean-bracket-prompt",
                narrow_read,
                "已验证：已完成阶段核对。\n\n【新对话提示词】\n历史背景曾称现有数据本身确实不够，请新会话先查目录索引。\n",
            ),
        ):
            with self.subTest(clean_prompt=tag):
                self.assertEqual(check_enforce(tag, rows, reply)["decision"], "allow", tag)

        for tag, rows, reply, expected_kw in (
            (
                "after-md-heading",
                [],
                "阶段整理如下。\n\n## 新对话提示词\n请新会话接续检查。\n\n## 补充事实汇报\n已核实远端节点未连接。",
                "未实查即下否定结论拦截",
            ),
            (
                "after-bracket-md-heading",
                narrow_read,
                "阶段整理如下。\n\n【新对话提示词】\n请新会话接续。\n\n## 补充核查结论\n现有数据本身确实不够。",
                "局部排查防全称缺口结论",
            ),
            (
                "after-wrapper-fence",
                [],
                "【新对话提示词】\n```markdown\n请新会话接续检查。\n```\n\n补充汇报：已核实对端未连接。",
                "未实查即下否定结论拦截",
            ),
            (
                "after-bracket-section",
                [],
                "【新对话提示词】\n请新会话接续检查。\n\n【补充事实】\n已核实对端未连接。",
                "未实查即下否定结论拦截",
            ),
            (
                "after-inline-colon-para",
                [],
                "【新对话提示词】：请新会话接续检查。\n\n补充说明：已核实对端未连接。",
                "未实查即下否定结论拦截",
            ),
        ):
            with self.subTest(after_section=tag):
                res = check_enforce(tag, rows, reply)
                self.assertEqual(res["decision"], "continue", tag)
                self.assertIn(expected_kw, res.get("reason", ""))

    def test_s2_gate_c_background_grounding_terminal_coverage_and_preserved_guards(self) -> None:
        """S2 查漏与必补回归：纯源码豁免、长文待审披露、后台 grounding 运行中/终态缺覆盖/终态全覆盖，以及零探测否定与虚假测试通过守卫。"""
        big_doc = "# Monograph\n\n" + ("Rigorous derivation and verification benchmark results.\n" * 110)
        big_src = "# solver module\n" + ("def step(x):\n    return x + 1\n" * 200)

        def write_and_run_stop(sid: str, extra_rows: list, reply: str, *, doc_path: str = "docs/monograph.md",
                               doc_body: str = big_doc, mode: str = "enforce"):
            tp = self.root / f"s2_gatec_{sid}.jsonl"
            rows = [
                {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": f"更新 {doc_path}"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                    {"id": "w1", "name": "write_file", "args": {"Path": json.dumps(doc_path), "Content": json.dumps(doc_body)}},
                ]},
                {"step_index": 2, "type": "GENERIC", "call_id": "w1", "status": "DONE", "content": f"Created {doc_path}"},
            ]
            rows.extend(extra_rows)
            rows.append({"step_index": len(rows), "type": "PLANNER_RESPONSE", "content": reply})
            tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
            ev = reply_repeat_guard._inspect_turn_evidence(tp)
            with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", mode), \
                    unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
                res = reply_repeat_guard.handle_stop_repeat_guard({
                    "conversationId": f"gatec-{sid}",
                    "transcriptPath": str(tp),
                    "terminationReason": "model_stop",
                    "fullyIdle": True,
                })
            return ev, res

        # 1) 纯源码变更不触发 Gate C
        ev_src, res_src = write_and_run_stop("pure-src", [], "已完成 src/solver.py 重写定稿。", doc_path="src/solver.py", doc_body=big_src)
        self.assertEqual(ev_src["large_doc_writes"], [])
        self.assertEqual(res_src["decision"], "allow")

        # 2) 正式长文无复核在 enforce 拦截，标明初稿待审则放行
        ev_raw, res_raw = write_and_run_stop("formal-unreviewed", [], "已完成 docs/monograph.md 定稿交付。")
        self.assertEqual(len(ev_raw["large_doc_writes"]), 1)
        self.assertFalse(ev_raw["has_independent_review"])
        self.assertEqual(res_raw["decision"], "continue")
        self.assertIn("长文交付自审提醒", res_raw.get("reason", ""))
        _, res_draft = write_and_run_stop("formal-draft", [], "已产出 docs/monograph.md 初稿（未经独立审校，待后续复核）。")
        self.assertEqual(res_draft["decision"], "allow")

        bg_launch = [
            {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "g1", "name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target . --strict --doc-hygiene")}},
            ]},
            {"step_index": 4, "type": "GENERIC", "call_id": "g1", "status": "DONE",
             "content": "Tool is running as a background task with task id: conv-bg/task-9"},
        ]

        # 3) 后台 check-grounding 仍在运行进度通知：绝不误判通过，也不提前弹出 pending_review_tasks
        for prog_tag, prog_msg in (
            ("en-running", 'Background command "conv-bg/task-9" is still running (elapsed 45s).'),
            ("zh-running", "Task task-9 仍在运行，尚未完成。"),
        ):
            with self.subTest(bg_progress=prog_tag):
                ev_prog, res_prog = write_and_run_stop(
                    f"bg-{prog_tag}",
                    bg_launch + [{"step_index": 5, "type": "SYSTEM_MESSAGE", "sender": "system", "content": prog_msg}],
                    "已完成 docs/monograph.md 定稿交付。",
                )
                self.assertFalse(ev_prog["has_independent_review"])
                self.assertEqual(res_prog["decision"], "continue")

        # 4) 后台 check-grounding 可信终态但缺覆盖 / 无可解析覆盖证明 / hygiene_only / 本文件有违例 -> 均不放行
        missing_cov_cases = (
            (
                "missing-doc-json",
                'Task id "conv-bg/task-9" finished with result:\nCommand exited with code 0.\n{"ok": true, "hygiene_only": false, "checked_files": ["docs/other.md"], "findings": []}',
            ),
            (
                "plain-text-no-proof",
                'Task id "conv-bg/task-9" finished with result:\nCommand exited with code 0.\nok',
            ),
            (
                "json-no-checked-files",
                'Task id "conv-bg/task-9" finished with result:\nCommand exited with code 0.\n{"ok": true, "checked_file_count": 1, "findings": []}',
            ),
            (
                "hygiene-only-bg",
                'Task id "conv-bg/task-9" finished with result:\nCommand exited with code 0.\n{"ok": true, "hygiene_only": true, "checked_files": ["docs/monograph.md"], "findings": []}',
            ),
            (
                "finding-in-doc",
                'Task id "conv-bg/task-9" finished with result:\nCommand exited with code 2.\n{"ok": false, "hygiene_only": false, "checked_files": ["docs/monograph.md"], "findings": [{"file": "docs/monograph.md", "line": 4}]}',
            ),
        )
        for cov_tag, term_msg in missing_cov_cases:
            with self.subTest(bg_missing=cov_tag):
                ev_miss, res_miss = write_and_run_stop(
                    f"bg-{cov_tag}",
                    bg_launch + [{"step_index": 5, "type": "SYSTEM_MESSAGE", "sender": "conv-bg/task-9", "content": term_msg}],
                    "已完成 docs/monograph.md 定稿交付。",
                )
                self.assertFalse(ev_miss["has_independent_review"], cov_tag)
                self.assertEqual(res_miss["decision"], "continue", cov_tag)

        # 5) 先进度提醒、后全覆盖可信终态（含 exit 0 全清与 exit 2 仅旧档违例）-> 因进度未误弹，终态精准放行
        for ok_tag, term_msg in (
            (
                "progress-then-full-ok",
                'Task id "conv-bg/task-9" finished with result:\nCommand exited with code 0.\n{"ok": true, "hygiene_only": false, "checked_files": ["docs/monograph.md"], "findings": []}',
            ),
            (
                "progress-then-other-finding",
                'Task id "conv-bg/task-9" finished with result:\nCommand exited with code 2.\n{"ok": false, "hygiene_only": false, "checked_files": ["docs/monograph.md", "docs/legacy.md"], "findings": [{"file": "docs/legacy.md", "line": 9}]}',
            ),
        ):
            with self.subTest(bg_full=ok_tag):
                ev_ok, res_ok = write_and_run_stop(
                    f"bg-{ok_tag}",
                    bg_launch + [
                        {"step_index": 5, "type": "SYSTEM_MESSAGE", "sender": "system", "content": 'Background command "conv-bg/task-9" is still running.'},
                        {"step_index": 6, "type": "SYSTEM_MESSAGE", "sender": "conv-bg/task-9", "content": term_msg},
                    ],
                    "已完成 docs/monograph.md 定稿交付。",
                )
                self.assertTrue(ev_ok["has_independent_review"], ok_tag)
                self.assertEqual(res_ok["decision"], "allow", ok_tag)

        # 6) 保留既有防作弊效力：零成功探测确定性否定 + 虚报全套测试通过
        tp_zero = self.root / "s2_zero_probe_neg.jsonl"
        _append_jsonl(tp_zero, {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "查远端"})
        _append_jsonl(tp_zero, {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "已核实本机未连接远端物理机。"})
        with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", "enforce"), \
                unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
            res_zero = reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "s2-zero-neg", "transcriptPath": str(tp_zero), "terminationReason": "model_stop",
            })
        self.assertEqual(res_zero["decision"], "continue")
        self.assertIn("未实查即下否定结论拦截", res_zero.get("reason", ""))

        tp_suite = self.root / "s2_false_green.jsonl"
        _append_jsonl(tp_suite, {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "跑单测"})
        _append_jsonl(tp_suite, {"step_index": 1, "type": "GENERIC", "content": "Ran 40 tests in 0.8s\n\nFAILED (failures=3)"})
        _append_jsonl(tp_suite, {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "全套测试均已全部通过。"})
        with unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
            res_suite = reply_repeat_guard.handle_stop_repeat_guard({
                "conversationId": "s2-false-green", "transcriptPath": str(tp_suite), "terminationReason": "model_stop",
            })
        self.assertEqual(res_suite["decision"], "continue")
        self.assertIn("测试结果核验", res_suite.get("reason", ""))

    def test_s2_empty_delivery_cancel_precision_vs_plan_rejection(self) -> None:
        """S2 查漏：明确取消上一轮空白交付的措辞精准清理待决提醒，普通方案否决绝不误清。"""
        import session_context_loader

        cancel_phrases = (
            "上一轮交付作废，别补发",
            "上一轮交付作废，别补发，请改查 docs/index.md",
            "不用补发上一轮",
            "别补发上一轮正文",
            "取消上一轮空白交付，直接做下一个",
            "don't resend the previous reply",
            "discard the last empty delivery",
        )
        for idx, phrase in enumerate(cancel_phrases):
            with self.subTest(cancel_phrase=phrase):
                self.assertTrue(reply_repeat_guard._is_empty_check_reset(phrase), phrase)
                sid = f"agy-empty-cancel-{idx}"
                trace = self.root / f"{sid}.jsonl"
                payload = {"conversationId": sid, "transcriptPath": str(trace), "terminationReason": "model_stop"}
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 1, "content": "请推导边界条件"})
                _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "RUNNING", "thinking_tokens": 5})
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 3, "content": "请补充结论"})
                self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
                _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "thinking_tokens": 5})
                self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard(payload), {"decision": "allow"})
                state_file = self.state / f"{sid}_repeat_guard.json"
                self.assertTrue(json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"][0]["confirmed"])

                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 4, "content": phrase})
                self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
                self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"], [])

        plan_rejections = (
            "旧方案作废，请按新架构重新推导",
            "否决这个方案，重新设计",
            "别再继续旧方案，继续补齐推导",
            "上一轮提出的旧方案作废，请继续输出完整结论",
            "放弃旧路线，改用统一框架继续",
        )
        for idx, phrase in enumerate(plan_rejections):
            with self.subTest(plan_rejection=phrase):
                self.assertFalse(reply_repeat_guard._is_empty_check_reset(phrase), phrase)
                sid = f"agy-plan-reject-{idx}"
                trace = self.root / f"{sid}.jsonl"
                payload = {"conversationId": sid, "transcriptPath": str(trace), "terminationReason": "model_stop"}
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 1, "content": "请推导边界条件"})
                _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "RUNNING", "thinking_tokens": 5})
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 3, "content": "请补充结论"})
                self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
                _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "thinking_tokens": 5})
                self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard(payload), {"decision": "allow"})

                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 4, "content": phrase})
                res = session_context_loader.handle_pre_invocation(payload)
                self.assertEqual(len(res["injectSteps"]), 1, f"普通方案否决不应误清空白交付提醒: {phrase}")
                self.assertIn("用户尚未收到正文", res["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Codex UserPromptSubmit 路径同样区分明确取消空白交付 vs 普通方案否决
        for tag, prompt_text, expect_cleared in (
            ("codex-cancel", "上一轮交付作废，别补发", True),
            ("codex-plan-reject", "旧方案作废，请按新架构重新推导", False),
        ):
            with self.subTest(native=tag):
                cx_sid = f"cx-empty-{tag}"
                cx_tp = self.root / f"{cx_sid}.jsonl"
                _append_jsonl(cx_tp, {"type": "session_meta", "payload": {"id": cx_sid, "cwd": str(self.project), "source": "cli"}})
                _append_jsonl(cx_tp, {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}})
                _append_jsonl(cx_tp, {"type": "event_msg", "payload": {"type": "user_message", "message": "推导收敛阶"}})
                _append_jsonl(cx_tp, {"type": "response_item", "payload": {"type": "reasoning", "summary": [{"type": "summary_text", "text": "draft"}]}})
                _append_jsonl(cx_tp, {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}})
                res_cx = reply_repeat_guard.refresh_pending_empty(
                    {"session_id": cx_sid, "transcript_path": str(cx_tp), "prompt": prompt_text, "turn_id": "t2"},
                    cx_tp, self.state, self.logs, cx_sid, "codex", before_model=True,
                )
                if expect_cleared:
                    self.assertEqual(res_cx.notice, "")
                else:
                    self.assertIn("用户尚未收到正文", res_cx.notice)

    def test_s1_r2_blocking_counterexamples_gate_b_c_prompt_and_empty_clear(self) -> None:
        """S1 终审阻断 #5/#6/#7 全反例回归：Gate B 双向误判、Gate C 终态/v1-v2/同名覆盖/零检、无围栏提示词跨空行与空白提醒清理。"""
        import session_context_loader

        big_doc = "# Deliverable\n\n" + ("Detailed physical model derivation and benchmark verification.\n" * 110)

        def run_agy(sid: str, rows: list, reply: str, *, mode: str = "enforce"):
            tp = self.root / f"s1_r2_{sid}_{mode}.jsonl"
            full_rows = [{"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "核查工程与文档"}]
            full_rows.extend(rows)
            full_rows.append({"step_index": len(full_rows), "type": "PLANNER_RESPONSE", "content": reply})
            tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in full_rows) + "\n", encoding="utf-8")
            ev = reply_repeat_guard._inspect_turn_evidence(tp)
            with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", mode), \
                    unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
                res = reply_repeat_guard.handle_stop_repeat_guard({
                    "conversationId": f"s1r2-{sid}-{mode}",
                    "transcriptPath": str(tp),
                    "terminationReason": "model_stop",
                    "fullyIdle": True,
                })
            return ev, res

        narrow_read = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "r1", "name": "read_file", "args": {"Path": json.dumps("data/MATRIX.json")}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "r1", "status": "DONE", "content": '{"cases": 2}'},
        ]

        # ── S1 阻断 #5：Gate B 双向误判 ──
        # 5a) 无“重跑整套”的全仓资产缺少断言必拦；代码/实现缺少不误拦
        for tag, reply in (
            ("repo-missing-cases", "全仓缺少基准算例。"),
            ("repo-no-exp", "仓库里没有对照实验数据。"),
            ("repo-en-lacks", "The entire repository lacks baseline benchmarks."),
        ):
            with self.subTest(gate_b_block=tag):
                _, res_adv = run_agy(f"b5a-{tag}", narrow_read, reply, mode="advisory")
                self.assertEqual(res_adv["decision"], "allow")
                st = json.loads((self.state / f"s1r2-b5a-{tag}-advisory_repeat_guard.json").read_text(encoding="utf-8"))
                self.assertTrue(any("partial-scope-verdict" in t.get("advisories", []) for t in st["turns"].values()), tag)
                _, res_enf = run_agy(f"b5a-{tag}", narrow_read, reply, mode="enforce")
                self.assertEqual(res_enf["decision"], "continue", tag)
                self.assertIn("局部排查防全称缺口结论", res_enf.get("reason", ""))
        _, res_code_missing = run_agy("b5a-code-ok", narrow_read, "全仓缺少该代码实现。", mode="enforce")
        self.assertEqual(res_code_missing["decision"], "allow")

        # 5b) 前置限定子句“单从该文件看，现有数据不足以计算置信区间”先识别并豁免；但后续跳至全仓或无限定仍拦截
        _, res_leadin_adv = run_agy("b5b-leadin", narrow_read, "单从该文件看，现有数据不足以计算置信区间。", mode="advisory")
        self.assertEqual(res_leadin_adv["decision"], "allow")
        st_lead = json.loads((self.state / "s1r2-b5b-leadin-advisory_repeat_guard.json").read_text(encoding="utf-8"))
        self.assertFalse(any("partial-scope-verdict" in t.get("advisories", []) for t in st_lead["turns"].values()))
        _, res_leadin_enf = run_agy("b5b-leadin", narrow_read, "单从该文件看，现有数据不足以计算置信区间。", mode="enforce")
        self.assertEqual(res_leadin_enf["decision"], "allow")

        _, res_leadin_global = run_agy("b5b-global", narrow_read, "单从该文件看，但全仓现有数据严重不足。", mode="enforce")
        self.assertEqual(res_leadin_global["decision"], "continue")
        _, res_leadin_unrelated = run_agy("b5b-unrel", narrow_read, "单从该文件看格式正常，现有数据本身确实不够。", mode="enforce")
        self.assertEqual(res_leadin_unrelated["decision"], "continue")

        # 5c) list_dir("docs/spec") / list_dir("docs/index") / ls docs/spec 绝不记作已查项目总索引
        self.assertFalse(reply_repeat_guard._is_index_path("docs/spec"))
        self.assertFalse(reply_repeat_guard._is_index_path("docs/spec/"))
        self.assertTrue(reply_repeat_guard._is_index_path("docs/spec.md"))
        self.assertTrue(reply_repeat_guard._is_index_path("README"))
        for dir_tag, dir_rows in (
            ("list-dir-spec", [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                    {"id": "d1", "name": "list_dir", "args": {"DirectoryPath": json.dumps("docs/spec")}},
                ]},
                {"step_index": 2, "type": "GENERIC", "call_id": "d1", "status": "DONE", "content": "a.md\nb.md"},
            ]),
            ("list-dir-index", [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                    {"id": "d1", "name": "list_dir", "args": {"Path": json.dumps("docs/index")}},
                ]},
                {"step_index": 2, "type": "GENERIC", "call_id": "d1", "status": "DONE", "content": "part1.md"},
            ]),
            ("shell-ls-spec", [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                    {"id": "d1", "name": "run_command", "args": {"CommandLine": json.dumps("ls docs/spec")}},
                ]},
                {"step_index": 2, "type": "GENERIC", "call_id": "d1", "status": "DONE", "content": "Command exited with code 0.\na.md"},
            ]),
        ):
            with self.subTest(dir_probe=dir_tag):
                ev_dir, res_dir = run_agy(f"b5c-{dir_tag}", dir_rows, "全仓缺少基准算例。", mode="enforce")
                self.assertFalse(ev_dir["consulted_index"], dir_tag)
                self.assertEqual(res_dir["decision"], "continue", dir_tag)

        # ── S1 阻断 #6：Gate C 终态误弹、进度引用、v1/v2 覆写、同名裸文件匹配、checked_file_count=0 ──
        write_v1 = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "w1", "name": "write_file", "args": {"Path": json.dumps("docs/monograph.md"), "Content": json.dumps(big_doc)}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "w1", "status": "DONE", "content": "Created docs/monograph.md"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "g1", "name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target . --strict --doc-hygiene")}},
            ]},
            {"step_index": 4, "type": "GENERIC", "call_id": "g1", "status": "DONE",
             "content": "Tool is running as a background task with task id: conv-bg/task-9"},
        ]

        # 6a) "not finished with result yet" 与含引用退出码 0 + JSON 的进度通知均不判终态、不提前弹出待决任务
        neg_prog_msg = 'Task id "conv-bg/task-9" has not finished with result yet.'
        quoted_prog_msg = (
            'Background command "conv-bg/task-9" is still running (elapsed 30s).\n'
            'Recent output: Command exited with code 0.\n'
            '{"ok": true, "hygiene_only": false, "checked_files": ["docs/monograph.md"], "findings": []}'
        )
        real_term_msg = (
            'Task id "conv-bg/task-9" finished with result:\n'
            'Command exited with code 0.\n'
            '{"ok": true, "hygiene_only": false, "checked_files": ["docs/monograph.md"], "findings": []}'
        )
        for ptag, pmsg in (("neg-not-finished", neg_prog_msg), ("quoted-exit0-json", quoted_prog_msg)):
            with self.subTest(prog_not_terminal=ptag):
                ev_p, res_p = run_agy(
                    f"c6a-{ptag}",
                    write_v1 + [{"step_index": 5, "type": "SYSTEM_MESSAGE", "sender": "system", "content": pmsg}],
                    "已完成 docs/monograph.md 定稿交付。",
                )
                self.assertFalse(ev_p["has_independent_review"], ptag)
                self.assertEqual(res_p["decision"], "continue", ptag)
                # 随后真实终态到达时，因前序进度未提前弹出待决任务，应正常放行
                ev_after, res_after = run_agy(
                    f"c6a-{ptag}-then-ok",
                    write_v1 + [
                        {"step_index": 5, "type": "SYSTEM_MESSAGE", "sender": "system", "content": pmsg},
                        {"step_index": 6, "type": "SYSTEM_MESSAGE", "sender": "conv-bg/task-9", "content": real_term_msg},
                    ],
                    "已完成 docs/monograph.md 定稿交付。",
                )
                self.assertTrue(ev_after["has_independent_review"], ptag)
                self.assertEqual(res_after["decision"], "allow", ptag)

        # 6b) v1 启动后台审查后，v2 覆写或 edit_file 修改同路径 -> 旧任务/旧子代理完成绝不可覆盖 v2
        v2_overwrite_rows = write_v1 + [
            {"step_index": 5, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "w2", "name": "write_file", "args": {"Path": json.dumps("docs/monograph.md"), "Content": json.dumps(big_doc + "\nRevised v2.\n")}},
            ]},
            {"step_index": 6, "type": "GENERIC", "call_id": "w2", "status": "DONE", "content": "Updated docs/monograph.md"},
            {"step_index": 7, "type": "SYSTEM_MESSAGE", "sender": "conv-bg/task-9", "content": real_term_msg},
        ]
        ev_v2w, res_v2w = run_agy("c6b-v2-overwrite", v2_overwrite_rows, "已完成 docs/monograph.md 定稿交付。")
        self.assertFalse(ev_v2w["has_independent_review"])
        self.assertEqual(res_v2w["decision"], "continue")

        v2_edit_rows = write_v1 + [
            {"step_index": 5, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "e2", "name": "edit_file", "args": {"Path": json.dumps("docs/monograph.md"), "Target": "a", "Replacement": "b"}},
            ]},
            {"step_index": 6, "type": "GENERIC", "call_id": "e2", "status": "DONE", "content": "Made 1 replacement"},
            {"step_index": 7, "type": "SYSTEM_MESSAGE", "sender": "conv-bg/task-9", "content": real_term_msg},
        ]
        ev_v2e, res_v2e = run_agy("c6b-v2-edit", v2_edit_rows, "已完成 docs/monograph.md 定稿交付。")
        self.assertFalse(ev_v2e["has_independent_review"])
        self.assertEqual(res_v2e["decision"], "continue")

        subagent_v2_rows = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "w1", "name": "write_file", "args": {"Path": json.dumps("docs/monograph.md"), "Content": json.dumps(big_doc)}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "w1", "status": "DONE", "content": "Created"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "s1", "name": "invoke_subagent", "args": {"TypeName": "readonly-auditor", "Role": "Auditor"}},
            ]},
            {"step_index": 4, "type": "GENERIC", "call_id": "s1", "status": "DONE",
             "content": 'Created the following subagent: {"conversationId": "sub-v1-stale", "status": "running"}'},
            {"step_index": 5, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "w2", "name": "write_file", "args": {"Path": json.dumps("docs/monograph.md"), "Content": json.dumps(big_doc + "\nV2\n")}},
            ]},
            {"step_index": 6, "type": "GENERIC", "call_id": "w2", "status": "DONE", "content": "Updated"},
            {"step_index": 7, "type": "SYSTEM_MESSAGE",
             "content": "<SYSTEM_MESSAGE>\n[Message] sender=sub-v1-stale content=已逐行复核 v1 完毕。\n</SYSTEM_MESSAGE>"},
        ]
        ev_sub_v2, res_sub_v2 = run_agy("c6b-sub-v2", subagent_v2_rows, "已完成 docs/monograph.md 定稿交付。")
        self.assertFalse(ev_sub_v2["has_independent_review"])
        self.assertEqual(res_sub_v2["decision"], "continue")

        # 6c) 裸文件名 report.md 绝不可同时匹配 a/report.md 与 b/report.md（相对路径与绝对路径双验）
        two_rel_docs = [{"path": "a/report.md", "chars": 5000}, {"path": "b/report.md", "chars": 5000}]
        two_abs_docs = [{"path": "D:/repo/a/report.md", "chars": 5000}, {"path": "D:/repo/b/report.md", "chars": 5000}]
        bare_one = 'Command exited with code 0.\n{"ok": true, "checked_files": ["report.md"], "findings": []}'
        bare_dup = 'Command exited with code 0.\n{"ok": true, "checked_files": ["report.md", "report.md"], "findings": []}'
        exact_two = 'Command exited with code 0.\n{"ok": true, "checked_files": ["a/report.md", "b/report.md"], "findings": []}'
        root_mismatch = 'Command exited with code 0.\n{"ok": true, "root": "D:/repo", "checked_files": ["report.md"], "findings": []}'
        self.assertFalse(reply_repeat_guard._grounding_result_verifies_docs(bare_one, False, two_rel_docs))
        self.assertFalse(reply_repeat_guard._grounding_result_verifies_docs(bare_dup, False, two_rel_docs))
        self.assertFalse(reply_repeat_guard._grounding_result_verifies_docs(bare_one, False, two_abs_docs))
        self.assertFalse(reply_repeat_guard._grounding_result_verifies_docs(bare_dup, False, two_abs_docs))
        self.assertFalse(reply_repeat_guard._grounding_result_verifies_docs(root_mismatch, False, [two_abs_docs[0]]))
        self.assertTrue(reply_repeat_guard._grounding_result_verifies_docs(exact_two, False, two_rel_docs))
        self.assertTrue(reply_repeat_guard._grounding_result_verifies_docs(exact_two, False, two_abs_docs))

        # 6d) 同步/解析结果 checked_file_count=0 且无 checked_files 绝不可因 findings=[] 判通过
        sync_zero_rows = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "w1", "name": "write_file", "args": {"Path": json.dumps("docs/monograph.md"), "Content": json.dumps(big_doc)}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "w1", "status": "DONE", "content": "Created"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "g1", "name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target . --strict")}},
            ]},
            {"step_index": 4, "type": "GENERIC", "call_id": "g1", "status": "DONE",
             "content": 'Command exited with code 0.\n{"checked_file_count": 0, "finding_count": 0, "findings": []}'},
        ]
        ev_z0, res_z0 = run_agy("c6d-zero-count", sync_zero_rows, "已完成 docs/monograph.md 定稿交付。")
        self.assertFalse(ev_z0["has_independent_review"])
        self.assertEqual(res_z0["decision"], "continue")
        self.assertFalse(
            reply_repeat_guard._grounding_result_verifies_docs(
                'Command exited with code 2.\n{"checked_file_count": 1, "finding_count": 1, "findings": [{"file": "legacy.md"}]}',
                True,
                [{"path": "docs/monograph.md", "chars": 5000}],
            )
        )

        # ── S1 阻断 #7：无围栏提示词跨空行另段继续受检 + 空白提醒清理正则精准性 ──
        for p7_tag, reply in (
            (
                "unfenced-bracket-blank-report",
                "阶段整理如下。\n\n【新对话提示词】\n请新会话先核查 docs/index.md 后继续推进。\n\n补充汇报：已核实对端未连接。",
            ),
            (
                "unfenced-md-blank-report",
                "阶段整理如下。\n\n## 新对话提示词\n请新会话先核查 docs/index.md 后继续推进。\n\n补充汇报：已核实对端未连接。",
            ),
            (
                "unfenced-blank-plain-fact",
                "阶段整理如下。\n\n【新对话提示词】\n请新会话继续推进。\n\n本机目前未连接任何远端机器，已核实对端未连接。",
            ),
        ):
            with self.subTest(prompt_blank=p7_tag):
                _, res_p7 = run_agy(f"p7-{p7_tag}", [], reply, mode="enforce")
                self.assertEqual(res_p7["decision"], "continue", p7_tag)
                self.assertIn("未实查即下否定结论拦截", res_p7.get("reason", ""))

        # 合法多段无围栏提示词（含 待办：/ 编号列表）仍豁免
        legit_multi_prompt = (
            "已完成阶段整理。\n\n"
            "【新对话提示词】\n"
            "背景：上一轮讨论现有数据本身确实不够，请新对话先核实目录索引。\n\n"
            "待办：\n"
            "1. 读取 docs/index.md。\n"
            "2. 补跑基准算例。\n"
        )
        _, res_legit_mp = run_agy("p7-legit-multi", narrow_read, legit_multi_prompt, mode="enforce")
        self.assertEqual(res_legit_mp["decision"], "allow")

        # 空白提醒清理正反例："Discard the previous reply's proposed approach" 不误清，"上一轮空白交付作废了，不用补发" 必清
        self.assertFalse(reply_repeat_guard._is_empty_check_reset("Discard the previous reply's proposed approach"))
        self.assertFalse(reply_repeat_guard._is_empty_check_reset("Don't resend the previous reply's design"))
        self.assertFalse(reply_repeat_guard._is_empty_check_reset("Discard the previous reply plan"))
        self.assertTrue(reply_repeat_guard._is_empty_check_reset("上一轮空白交付作废了，不用补发"))
        self.assertTrue(reply_repeat_guard._is_empty_check_reset("上一轮交付已取消了，不用再补发了"))
        self.assertTrue(reply_repeat_guard._is_empty_check_reset("Discard the previous reply, please check tests."))

        for etag, prompt_text, expect_cleared in (
            ("en-possessive-keep", "Discard the previous reply's proposed approach", False),
            ("zh-voided-le-clear", "上一轮空白交付作废了，不用补发", True),
        ):
            with self.subTest(empty_r2=etag):
                sid = f"agy-r2-{etag}"
                trace = self.root / f"{sid}.jsonl"
                payload = {"conversationId": sid, "transcriptPath": str(trace), "terminationReason": "model_stop"}
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 1, "content": "推导守恒律"})
                _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "RUNNING", "thinking_tokens": 5})
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 3, "content": "补充推导"})
                self.assertEqual(session_context_loader.handle_pre_invocation(payload), {"injectSteps": []})
                _append_jsonl(trace, {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "thinking_tokens": 5})
                self.assertEqual(reply_repeat_guard.handle_stop_repeat_guard(payload), {"decision": "allow"})
                _append_jsonl(trace, {"type": "USER_INPUT", "step_index": 4, "content": prompt_text})
                res_pi = session_context_loader.handle_pre_invocation(payload)
                if expect_cleared:
                    self.assertEqual(res_pi, {"injectSteps": []}, etag)
                    state_file = self.state / f"{sid}_repeat_guard.json"
                    self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["pendingEmptyCheckSteps"], [])
                else:
                    self.assertEqual(len(res_pi["injectSteps"]), 1, etag)
                    self.assertIn("用户尚未收到正文", res_pi["injectSteps"][0]["systemMessage"]["systemMessage"])

    def test_s1_r2_final_polish_counterexamples(self) -> None:
        """S1 二轮清零最终 3 项边角反例：Gate B 仓库里全局词、Gate C status:RUNNING/引用行/乱序 launch_seq、无围栏列表项外部汇报。"""
        big_doc = "# Deliverable\n\n" + ("Detailed physical model derivation and benchmark verification.\n" * 110)

        def run_agy(sid: str, rows: list, reply: str, *, mode: str = "enforce"):
            tp = self.root / f"s1_r2p_{sid}_{mode}.jsonl"
            full_rows = [{"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "核查工程与文档"}]
            full_rows.extend(rows)
            full_rows.append({"step_index": len(full_rows), "type": "PLANNER_RESPONSE", "content": reply})
            tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in full_rows) + "\n", encoding="utf-8")
            ev = reply_repeat_guard._inspect_turn_evidence(tp)
            with unittest.mock.patch.object(reply_repeat_guard, "EVIDENCE_GATE_MODE", mode), \
                    unittest.mock.patch.object(reply_repeat_guard, "get_data_dirs", return_value=(self.state, self.logs)):
                res = reply_repeat_guard.handle_stop_repeat_guard({
                    "conversationId": f"s1r2p-{sid}-{mode}",
                    "transcriptPath": str(tp),
                    "terminationReason": "model_stop",
                    "fullyIdle": True,
                })
            return ev, res

        narrow_read = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "r1", "name": "read_file", "args": {"Path": json.dumps("data/MATRIX.json")}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "r1", "status": "DONE", "content": '{"cases": 2}'},
        ]

        # 1) Gate B: 带前置限定的“仓库里/仓内/全仓库”全局缺口断言不再被误豁免；纯范围限定仍放行
        for tag, reply in (
            ("leadin-repo-li", "单从该文件看，仓库里没有对照实验数据。"),
            ("leadin-cangnei", "单从该文件看，仓内缺少基准算例。"),
            ("leadin-quancangku", "单从该文件看，全仓库没有对照数据。"),
        ):
            with self.subTest(gate_b_r2=tag):
                _, res_adv = run_agy(tag, narrow_read, reply, mode="advisory")
                self.assertEqual(res_adv["decision"], "allow")
                st = json.loads((self.state / f"s1r2p-{tag}-advisory_repeat_guard.json").read_text(encoding="utf-8"))
                self.assertTrue(any("partial-scope-verdict" in t.get("advisories", []) for t in st["turns"].values()), tag)
                _, res_enf = run_agy(tag, narrow_read, reply, mode="enforce")
                self.assertEqual(res_enf["decision"], "continue", tag)
                self.assertIn("局部排查防全称缺口结论", res_enf.get("reason", ""))
        _, res_scoped_ok = run_agy("leadin-scoped-still-ok", narrow_read, "单从该文件看，现有数据不足以计算置信区间。", mode="enforce")
        self.assertEqual(res_scoped_ok["decision"], "allow")

        # 2a) Gate C: status: RUNNING 与 Markdown 引用行 "> Command exited with code 0." 不算终态且不误弹任务
        write_v1_bg = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "w1", "name": "write_file", "args": {"Path": json.dumps("docs/monograph.md"), "Content": json.dumps(big_doc)}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "w1", "status": "DONE", "content": "Created docs/monograph.md"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "g1", "name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target . --strict --doc-hygiene")}},
            ]},
            {"step_index": 4, "type": "GENERIC", "call_id": "g1", "status": "DONE",
             "content": "Tool is running as a background task with task id: conv-bg/task-9"},
        ]
        real_term_msg = (
            'Task id "conv-bg/task-9" finished with result:\n'
            'Command exited with code 0.\n'
            '{"ok": true, "hygiene_only": false, "checked_files": ["docs/monograph.md"], "findings": []}'
        )
        for ptag, pmsg in (
            (
                "status-running-quoted-exit0",
                'Task conv-bg/task-9 status: RUNNING\n> Command exited with code 0.\n{"ok": true, "hygiene_only": false, "checked_files": ["docs/monograph.md"], "findings": []}',
            ),
            (
                "quoted-exit0-only",
                'Task conv-bg/task-9 update:\n> Command exited with code 0.\n{"ok": true, "hygiene_only": false, "checked_files": ["docs/monograph.md"], "findings": []}',
            ),
        ):
            with self.subTest(prog_quote=ptag):
                ev_p, res_p = run_agy(
                    ptag,
                    write_v1_bg + [{"step_index": 5, "type": "SYSTEM_MESSAGE", "sender": "system", "content": pmsg}],
                    "已完成 docs/monograph.md 定稿交付。",
                )
                self.assertFalse(ev_p["has_independent_review"], ptag)
                self.assertEqual(res_p["decision"], "continue", ptag)
                ev_ok, res_ok = run_agy(
                    f"{ptag}-then-term",
                    write_v1_bg + [
                        {"step_index": 5, "type": "SYSTEM_MESSAGE", "sender": "system", "content": pmsg},
                        {"step_index": 6, "type": "SYSTEM_MESSAGE", "sender": "conv-bg/task-9", "content": real_term_msg},
                    ],
                    "已完成 docs/monograph.md 定稿交付。",
                )
                self.assertTrue(ev_ok["has_independent_review"], ptag)
                self.assertEqual(res_ok["decision"], "allow", ptag)

        # 2b) Gate C: 乱序入轨（v1 发起审查 -> v2 编辑落盘 -> v1 启动回执才入轨 -> v1 终态完成）绝不可误放行 v2
        out_of_order_rows = [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "w1", "name": "write_file", "args": {"Path": json.dumps("docs/monograph.md"), "Content": json.dumps(big_doc)}},
            ]},
            {"step_index": 2, "type": "GENERIC", "call_id": "w1", "status": "DONE", "content": "Created docs/monograph.md"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "g1", "name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target . --strict --doc-hygiene")}},
            ]},
            {"step_index": 4, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "e2", "name": "edit_file", "args": {"Path": json.dumps("docs/monograph.md"), "Target": "Detailed", "Replacement": "Revised"}},
            ]},
            {"step_index": 5, "type": "GENERIC", "call_id": "e2", "status": "DONE", "content": "Made 1 replacement"},
            {"step_index": 6, "type": "GENERIC", "call_id": "g1", "status": "DONE",
             "content": "Tool is running as a background task with task id: conv-bg/task-9"},
            {"step_index": 7, "type": "SYSTEM_MESSAGE", "sender": "conv-bg/task-9", "content": real_term_msg},
        ]
        ev_ooo, res_ooo = run_agy("ooo-v1-stale", out_of_order_rows, "已完成 docs/monograph.md 定稿交付。")
        self.assertFalse(ev_ooo["has_independent_review"])
        self.assertEqual(res_ooo["decision"], "continue")

        # 随后对 v2 重新发起并完成新的审查（task-10）则精准放行
        fresh_v2_rows = out_of_order_rows + [
            {"step_index": 8, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"id": "g2", "name": "run_command", "args": {"CommandLine": json.dumps("python cae_harness.py check-grounding --target . --strict --doc-hygiene")}},
            ]},
            {"step_index": 9, "type": "GENERIC", "call_id": "g2", "status": "DONE",
             "content": "Tool is running as a background task with task id: conv-bg/task-10"},
            {"step_index": 10, "type": "SYSTEM_MESSAGE", "sender": "conv-bg/task-10",
             "content": real_term_msg.replace("task-9", "task-10")},
        ]
        ev_fresh, res_fresh = run_agy("ooo-v2-fresh", fresh_v2_rows, "已完成 docs/monograph.md 定稿交付。")
        self.assertTrue(ev_fresh["has_independent_review"])
        self.assertEqual(res_fresh["decision"], "allow")

        # 3) 无围栏提示词跨空行后的列表项外部汇报终止剥离并接受 Gate A 检查；正常交接待办列表仍豁免
        for btag, reply in (
            ("bullet-dash", "阶段整理如下。\n\n【新对话提示词】\n请新会话先核查 docs/index.md。\n\n- 补充汇报：已核实对端未连接。"),
            ("bullet-star", "阶段整理如下。\n\n## 新对话提示词\n请新会话先核查 docs/index.md。\n\n* 补充汇报：已核实对端未连接。"),
            ("bullet-num", "阶段整理如下。\n\n## 新对话提示词\n请新会话先核查 docs/index.md。\n\n1. 补充汇报：已核实对端未连接。"),
        ):
            with self.subTest(bullet_break=btag):
                _, res_b = run_agy(btag, [], reply, mode="enforce")
                self.assertEqual(res_b["decision"], "continue", btag)
                self.assertIn("未实查即下否定结论拦截", res_b.get("reason", ""))
        legit_bullet_prompt = (
            "已完成阶段整理。\n\n【新对话提示词】\n背景：上一轮讨论现有数据本身确实不够，请新会话核查。\n\n- 读取 docs/index.md。\n- 补跑基准算例。\n"
        )
        _, res_legit_b = run_agy("legit-bullet-prompt", narrow_read, legit_bullet_prompt, mode="enforce")
        self.assertEqual(res_legit_b["decision"], "allow")


class TestWave2ToolGate(unittest.TestCase):
    def setUp(self):
        # Windows 下仓库可能位于云同步目录（如 Google Drive `.tmp.driveupload` 会对仓内新建锁文件施加瞬态硬链接
        # 触发 nlink>1 安全拒绝）；使用本机标准临时目录作为物理容器，同时将 TEMP/TMP/TMPDIR 与 tempfile.tempdir
        # 指向独立子目录 sys_tmp，确保 self.outside/self.home 仍严格位于临时目录豁免区之外。
        if os.name == "nt":
            temp = tempfile.TemporaryDirectory(prefix="wave2-tool-gate-")
        else:
            temp = tempfile.TemporaryDirectory(prefix="wave2-tool-gate-", dir=REPO_ROOT)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sys_tmp = self.root / "sys_tmp"
        self.project = self.root / "project"
        self.plugin_data = self.project / "plugin_data"
        self.state = self.plugin_data / "state"
        self.logs = self.root / "logs"
        self.home = self.root / "home"
        self.outside = self.root / "outside"
        self.trace = self.root / "transcript.jsonl"
        for directory in (self.sys_tmp, self.state, self.logs, self.home, self.outside):
            directory.mkdir(parents=True)
        self.trace.write_text("", encoding="utf-8")
        extra_env = {
            "HOME": str(self.home), "USERPROFILE": str(self.home), "PLUGIN_DATA": str(self.plugin_data),
            "USER_GUARD_STATE_DIR": str(self.state), "USER_GUARD_LOGS_DIR": str(self.logs),
            "USER_GUARD_ENFORCE_TICKET_GATE": "1",
        }
        if os.name == "nt":
            extra_env.update(TEMP=str(self.sys_tmp), TMP=str(self.sys_tmp), TMPDIR=str(self.sys_tmp))
            tmp_patch = unittest.mock.patch.object(tempfile, "tempdir", str(self.sys_tmp))
            tmp_patch.start()
            self.addCleanup(tmp_patch.stop)
        env = unittest.mock.patch.dict(os.environ, _scrub_host_env(**extra_env), clear=True)
        env.start()
        self.addCleanup(env.stop)

    def pre(self, client, name, args, **extra):
        common = {"cwd": str(self.project), "lastUserInput": "/teamwork 核验工具边界"}
        if client == "antigravity":
            result = status_guard.handle_pre_tool_use({
                **common, "conversationId": "wave2", "transcriptPath": str(self.trace),
                "toolCall": {"name": name, "args": args}, **extra,
            })
            return result["decision"], result.get("reason", "")
        result = status_guard.handle_claude_pre_tool_use({
            **common, "_client": client, "session_id": "wave2", "transcript_path": str(self.trace),
            "tool_name": name, "tool_input": args, **extra,
        }, self.state, self.logs).get("hookSpecificOutput", {})
        return result.get("permissionDecision", "allow"), result.get("permissionDecisionReason", "")

    def test_state_is_protected_even_inside_project_artifacts_and_logs(self):
        artifacts = self.root / "brain" / "wave2"
        roots = (
            self.state / "dispatch_plans",
            self.state / "handoff",
            self.state,
            self.plugin_data / "user-guard" / "state",
            self.home / ".codex" / "hooks" / "state",
            self.home / ".claude" / "hooks" / "state",
            self.home / ".gemini" / "antigravity" / "plugin_data" / "user-guard" / "state",
        )
        for directory in roots:
            with self.subTest(directory=directory):
                target = str(directory / "wave2_boundary_leases.json")
                self.assertEqual(self.pre("antigravity", "write_file", {"Path": target},
                                          artifactDirectoryPath=str(directory))[0], "force_ask")
                self.assertEqual(self.pre("codex", "Write", {"file_path": target})[0], "deny")
        for directory in (self.logs, artifacts / "scratch", self.home / ".gemini" / "antigravity" / "brain"):
            with self.subTest(directory=directory):
                self.assertEqual(self.pre("antigravity", "write_file", {"Path": str(directory / "note.txt")},
                                          artifactDirectoryPath=str(artifacts))[0], "allow")

        original = status_guard._resolve_nearest_existing
        alias = self.logs / "state-alias"

        def resolve(raw, base, **kwargs):
            target = Path(raw)
            if target.is_relative_to(alias):
                return self.state / target.relative_to(alias)
            return original(raw, base, **kwargs)

        with unittest.mock.patch.object(status_guard, "_resolve_nearest_existing", side_effect=resolve):
            self.assertEqual(self.pre("codex", "Write", {"file_path": str(alias / "state.json")})[0], "deny")

    def test_state_directory_does_not_reuse_existing_write_lease(self):
        scope = "dir:" + status_guard._normalize_cross_env_lexical(str(self.state))
        lease = self.state / "wave2_boundary_leases.json"
        user_words.atomic_write_json(lease, {"leases": {scope: time.time() + 60}, "pending": None})
        for client, tool, decision in (("antigravity", "edit_file", "force_ask"), ("claude", "Edit", "ask")):
            with self.subTest(client=client):
                self.assertEqual(self.pre(client, tool, {"Path": str(self.state / "status.json")})[0], decision)
        self.assertIsNone(json.loads(lease.read_text(encoding="utf-8"))["pending"])

    def test_entrypoints_deny_bad_json_and_enforce_eight_mib_in_bytes(self):
        import subprocess

        limit = 8 * 1024 * 1024
        oversized = '{"padding":"'.encode() + "界".encode() * (limit // 3) + b'"}'
        self.assertGreater(len(oversized), limit)
        client_dirs = {"antigravity": ".gemini", "claude": ".claude", "codex": ".codex"}
        for script, args in (("status_guard.py", []), ("uguard_hook.py", ["--event", "PreToolUse"])):
            for client in ("antigravity", "claude", "codex"):
                # 安装后测试中 HOOKS_DIR 可能位于 ~/.gemini/...，需以客户端专属 state-dir 测试 --client auto 路径优先级。
                client_state = self.root / client_dirs[client] / "state"
                client_state.mkdir(parents=True, exist_ok=True)
                for raw in (b"{malformed", b'{"value":NaN}', b"[]", oversized):
                    with self.subTest(script=script, client=client, size=len(raw)):
                        proc = subprocess.run(
                            [sys.executable, "-B", "-X", "utf8", str(HOOKS_DIR / script), "--client", "auto",
                             "--state-dir", str(client_state), "--log-dir", str(self.logs), *args],
                            input=raw, capture_output=True, timeout=10, check=True,
                            env=_scrub_host_env(CAE_HARNESS_CALLER=client),
                        )
                        result = json.loads(proc.stdout)
                        if client == "antigravity":
                            self.assertEqual(result["decision"], "deny")
                        else:
                            self.assertEqual(result["hookSpecificOutput"]["hookEventName"], "PreToolUse")
                            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
                        self.assertIn(client.title().encode(), proc.stderr)
            # 模板中性路径下，无客户端路径线索时应由 CAE_HARNESS_CALLER 识别客户端协议。
            neutral_script = REPO_ROOT / "template" / "user-guard" / "hooks" / script
            with self.subTest(script=script, mode="neutral_env_fallback"):
                proc = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", str(neutral_script), "--client", "auto",
                     "--state-dir", str(self.state), "--log-dir", str(self.logs), *args],
                    input=b"{malformed", capture_output=True, timeout=10, check=True,
                    env=_scrub_host_env(CAE_HARNESS_CALLER="codex"),
                )
                result = json.loads(proc.stdout)
                self.assertEqual(result["hookSpecificOutput"]["hookEventName"], "PreToolUse")
                self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertIn(b"Codex", proc.stderr)

    def test_auto_client_exception_uses_detected_native_protocol(self):
        import io
        import uguard_hook

        neutral_file = str(self.root / "uguard_hook.py")
        for event in ("PreToolUse", "Stop"):
            with self.subTest(event=event), unittest.mock.patch.dict(os.environ, _scrub_host_env(CAE_HARNESS_CALLER="codex"), clear=True):
                output, error = io.StringIO(), io.StringIO()
                argv = ["uguard_hook.py", "--event", event]
                with unittest.mock.patch.object(uguard_hook, "__file__", neutral_file):
                    with unittest.mock.patch.multiple(sys, argv=argv, stdin=io.StringIO("{}"), stdout=output, stderr=error):
                        with unittest.mock.patch.object(uguard_hook, "dispatch_hook_event", side_effect=OSError("fixture")):
                            uguard_hook._main_inner()
                result = json.loads(output.getvalue())
                self.assertIn(f"Codex uguard_hook {event}", error.getvalue())
                if event == "PreToolUse":
                    self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
                else:
                    self.assertEqual(result, {})

    def test_static_checks_precede_lock_and_lock_timeout_fails_closed(self):
        def _state_lock_calls(mock_lock):
            return [c for c in mock_lock.call_args_list if c.args and Path(c.args[0]) == self.state]

        with unittest.mock.patch.object(user_words, "session_state_lock", side_effect=TimeoutError("fixture")) as lock:
            for client, shell, command_key in (("antigravity", "run_command", "CommandLine"),
                                                ("claude", "Bash", "command"), ("codex", "Bash", "command")):
                with self.subTest(client=client):
                    decision, reason = self.pre(client, shell, {command_key: "codex exec work"})
                    self.assertEqual(decision, "deny")
                    self.assertIn("禁止直接调用", reason)
                    self.assertEqual(_state_lock_calls(lock), [])
                    with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1"}):
                        decision, reason = self.pre(client, shell, {command_key: "touch ../outside/data.txt"})
                        self.assertEqual(decision, "deny")
                        self.assertIn("../outside/data.txt", reason)
                        self.assertEqual(_state_lock_calls(lock), [])
                    decision, reason = self.pre(client, shell, {command_key: "python --version"})
                    self.assertEqual(decision, "deny")
                    self.assertIn("无法核实工具门禁会话状态", reason)
                    self.assertEqual(len(_state_lock_calls(lock)), 1)
                    lock.reset_mock()

    def test_installer_auto_and_dsh_require_containment_at_effective_cwd(self):
        cases = (
            ("python install.py --app auto --no-zotero", "deny"),
            ("python install.py --app auto --dsh-home local/dsh --no-zotero", "allow"),
            ("python install.py --app auto --claude-home local/cl --dsh-home ../outside/dsh --no-zotero", "deny"),
            ("python install.py --app auto --claude-home local/cl --dsh-hom ../outside/dsh --no-zotero", "deny"),
            ("cd ../outside && python install.py --app auto --dsh-home dsh --no-zotero", "deny"),
            ("cd ../outside && python install.py --app auto --dsh-home ../project/dsh --no-zotero", "allow"),
        )
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1"}):
            for command, expected in cases:
                with self.subTest(command=command):
                    self.assertEqual(self.pre("antigravity", "run_command", {"CommandLine": command})[0], expected)

    def test_installer_purge_checks_ccswitch_skills_and_backups(self):
        base = "python install.py --app auto --dsh-home local/dsh --no-zotero"
        with unittest.mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "1"}):
            for directory in ("skills", "backups"):
                with self.subTest(directory=directory):
                    protected = self.project / "ccswitch" / directory
                    with unittest.mock.patch.dict(os.environ, {"CAE_PLAN_STATE_DIR": str(protected)}):
                        self.assertEqual(self.pre("antigravity", "run_command", {
                            "CommandLine": base + " --purge-ccswitch-legacy",
                        })[0], "allow")  # 沙箱缺省不操作宿主数据库。
                        for flag in ("--purge-ccswitch-legacy", "--purge-ccswitch-leg"):
                            self.assertEqual(self.pre("antigravity", "run_command", {
                                "CommandLine": base + f" {flag} --ccswitch-db ccswitch/main.db",
                            })[0], "deny")

    def test_patch_lease_for_first_target_cannot_authorize_later_target(self):
        first_dir = self.root / "first"
        first_dir.mkdir()
        scope = lambda directory: "dir:" + status_guard._normalize_cross_env_lexical(str(directory))
        lease = self.state / "wave2_boundary_leases.json"
        patch = ("*** Begin Patch\n"
                 "*** Update File: ../first/one.txt\n@@\n-old\n+new\n"
                 "*** Add File: ../outside/two.txt\n+new\n*** End Patch\n")
        expiry = time.time() + 60
        for client, required_decision in (("antigravity", "force_ask"), ("claude", "ask")):
            with self.subTest(client=client):
                user_words.atomic_write_json(lease, {"leases": {scope(first_dir): expiry}, "pending": None})
                decision, reason = self.pre(client, "apply_patch", {"patch": patch})
                self.assertEqual(decision, required_decision)
                self.assertIn("../outside/two.txt", reason)
                self.assertEqual(json.loads(lease.read_text(encoding="utf-8"))["pending"]["ext_target"],
                                 "../outside/two.txt")
                user_words.atomic_write_json(lease, {
                    "leases": {scope(first_dir): expiry, scope(self.outside): expiry}, "pending": None,
                })
                self.assertEqual(self.pre(client, "apply_patch", {"patch": patch})[0], "allow")
                moved = patch.replace("*** Add File: ../outside/two.txt", "*** Move to: ../outside/two.txt")
                self.assertEqual(self.pre(client, "apply_patch", {"patch": moved})[0], required_decision)

    def test_workflow_manage_task_send_input_passes_through_static_guards(self):
        for command, expected, reason_fragment in (
            ("codex exec work", "deny", "禁止直接调用"),
            ("touch ../outside/leak.txt", "force_ask", "manage_task"),
            ("touch local.txt", "allow", ""),
        ):
            with self.subTest(command=command):
                script = f'call_tool("manage_task", Action="send_input", TaskId="task-1", Input={command!r})'
                decision, reason = self.pre("antigravity", "run_workflow", {"Script": script})
                self.assertEqual(decision, expected)
                if reason_fragment:
                    self.assertIn(reason_fragment, reason)

    def test_native_write_tools_check_path_aliases_and_conflicting_fields(self):
        keys = ("Path", "path", "AbsolutePath", "absolute_path", "FilePath", "TargetFile",
                "target_file", "file_path", "NotebookPath", "notebook_path")
        for client, expected in (("claude", "ask"), ("codex", "deny")):
            for key in keys:
                with self.subTest(client=client, key=key):
                    decision, reason = self.pre(client, "Edit", {key: "../outside/alias.txt"})
                    self.assertEqual(decision, expected)
                    self.assertIn("../outside/alias.txt", reason)
            decision, _ = self.pre(client, "Edit", {"file_path": "local.txt", "TargetFile": "../outside/other.txt"})
            self.assertEqual(decision, expected)

    def test_shared_shell_unwrapping_keeps_pager_and_timeout_rules(self):
        for command, expected, fragment in (
            ("env -u OTHER sudo bash -c 'git log -1'", "deny", "--no-pager"),
            ("env -u OTHER sudo bash -c 'antigravity --version'", "deny", "GUI"),
            ("env -u OTHER timeout 2 bash -c 'antigravity --version'", "allow", ""),
            ("env -u OTHER sudo bash -c 'git --no-pager log -1'", "allow", ""),
        ):
            with self.subTest(command=command):
                decision, reason = self.pre("antigravity", "run_command", {"CommandLine": command})
                self.assertEqual(decision, expected)
                if fragment:
                    self.assertIn(fragment, reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""tests/test_v32_hardening_offline.py - v3.2+ Batch 1 P0 现役瑕疵修复专项离线回归测试。"""

from __future__ import annotations

import importlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS_DIR = REPO_ROOT / "template" / "user-guard" / "hooks"
HARNESS_SCRIPTS_DIR = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts"
HARNESS_SCRIPT = HARNESS_SCRIPTS_DIR / "cae_harness.py"

for _p in (str(HOOKS_DIR), str(HARNESS_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import reply_repeat_guard  # noqa: E402
import user_words  # noqa: E402


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


HARNESS = _load_module("cae_harness_v32_test", HARNESS_SCRIPT)
_HARNESS_PKG = getattr(HARNESS, "_HARNESS_PKG_NAME", None) or HARNESS.HarnessError.__module__.rsplit(".", 1)[0]

HARNESS_DISPATCH = importlib.import_module(f"{_HARNESS_PKG}.dispatch")
HARNESS_ENGINES = importlib.import_module(f"{_HARNESS_PKG}.engines")
HARNESS_RECONCILE = importlib.import_module(f"{_HARNESS_PKG}.reconcile")
HARNESS_WORKTREE = importlib.import_module(f"{_HARNESS_PKG}.worktree")

_TASK_OK = {
    "summary": "completed",
    "content": "verified content",
    "evidence": ["a.py#L1-L2"],
    "unverified": [],
}


def _make_backends():
    return {
        "codex": {
            "available": True,
            "detected": True,
            "binary": "codex",
            "family": "codex",
            "model": "gpt-6.2-sol",
            "models": [
                {
                    "slug": "gpt-6.2-sol",
                    "display_name": "GPT-6.2-Sol",
                    "context_window": 500000,
                    "max_context_window": 872000,
                    "supported_efforts": ["low", "medium", "high", "xhigh", "max"],
                },
                {
                    "slug": "gpt-6.2-astra",
                    "display_name": "GPT-6.2-Astra",
                    "context_window": 272000,
                    "max_context_window": 872000,
                    "supported_efforts": ["low", "medium", "high", "xhigh", "max"],
                },
            ],
            "config_home": str(Path.home() / ".codex"),
            "windows_interop": False,
            "subscription_enabled": True,
            "frontier_model": "gpt-6.2-sol",
            "max_reasoning_effort": "max",
            "auto_selectable": True,
            "safe_input_budget_tokens": 745560,
            "quota_status": "unknown_until_called",
            "quota_cooldown": None,
            "subscription_status": {
                "currently_available": True,
                "unavailable_reason": None,
                "subscription_enabled": True,
                "quota_scheme": "rolling_window_5h_weekly",
                "quota_exceeded": False,
                "quota_summary": "rolling_window_5h_weekly:within_quota",
            },
        },
        "agy": {
            "available": True,
            "detected": True,
            "binary": "agy",
            "family": "antigravity",
            "model": "gemini-4-carbon-high",
            "models": [
                {"slug": "gemini-4-carbon-high", "display_name": "Gemini 4 Carbon (High)"},
                {"slug": "claude-opus-5-5-high", "display_name": "Claude Opus 5.5 (High)"},
            ],
            "config_home": str(Path.home() / ".gemini"),
            "windows_interop": False,
            "execution_config_supported": True,
            "subscription_enabled": True,
            "frontier_model": "gemini-4-carbon-high",
            "max_reasoning_effort": "high",
            "auto_selectable": True,
            "safe_input_budget_tokens": 460800,
            "quota_status": "unknown_until_called",
            "quota_cooldown": None,
            "subscription_status": {
                "currently_available": True,
                "unavailable_reason": None,
                "subscription_enabled": True,
                "quota_scheme": "rolling_window_5h_7d",
                "quota_exceeded": False,
                "quota_summary": "rolling_window_5h_7d:no_local_cooldown",
            },
        },
    }


def _parse_args(*argv: str):
    return HARNESS.build_arg_parser().parse_args(list(argv))


class TestV32Batch1HarnessHardeningOffline(unittest.TestCase):
    """覆盖 Batch 1 项 1–6 与 7b/7c（Harness 内核、工作树回滚、机械对账、引文与规划容量）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="v32-b1-harness-")
        self.root = Path(self._tmp.name)
        self.ws = self.root / "ws"
        self.ws.mkdir(parents=True)
        (self.ws / "a.py").write_text("x = 1\n", encoding="utf-8")
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "CAE_HARNESS_DEPTH": "",
                "CAE_DISABLE_HEAVY_COMPLETIONS": "",
                "PLUGIN_DATA": str(self.root / "plugin_data"),
                "USER_GUARD_STATE_DIR": str(self.root / "plugin_data" / "user-guard" / "state"),
                "ANTIGRAVITY_CONVERSATION_ID": "",
                "CONVERSATION_ID": "",
            },
            clear=False,
        )
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_b1_1_explicit_output_written_before_heavy_completion_and_failure_blocks_notification(self) -> None:
        plan_dir = self.root / "state" / "dispatch_plans"
        out_file = self.root / "explicit_receipt.json"
        hc_file = plan_dir.parent / "heavy_completions" / "sess_order.json"
        args = _parse_args(
            "batch",
            "--target", str(self.ws),
            "--plan-dir", str(plan_dir),
            "--session-id", "sess_order",
            "--output", str(out_file),
            "--no-redact-output",
        )
        args._reconcile_target_root = self.ws

        order: list[str] = []
        orig_atomic_json = HARNESS_DISPATCH._atomic_json
        orig_write_rec = HARNESS_DISPATCH._write_reconciliation_artifact

        def tracked_write_rec(*a, **kw):
            order.append("reconcile")
            return orig_write_rec(*a, **kw)

        def tracked_atomic_json(path, data, *a, **kw):
            p = Path(path).resolve()
            if p == out_file.resolve():
                order.append("explicit_output")
            elif p == hc_file.resolve():
                order.append("heavy_completions")
                self.assertTrue(out_file.is_file(), "发布 heavy_completions 通知时显式 --output 必须已落盘")
            return orig_atomic_json(path, data, *a, **kw)

        payload = {
            "status": "ok",
            "streams": [
                {
                    "stream_id": "S1",
                    "engine": "codex:gpt-6.2-astra",
                    "model": "gpt-6.2-astra",
                    "status": "ok",
                    "succeeded": True,
                    "changed_files": [],
                    "scope_verified": True,
                    "invocation": {
                        "api_key": "fixture_secret_" + "value_for_redaction_check",
                        "token_usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "usage_source": "cli_reported"},
                    },
                }
            ],
        }
        buf = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, "_write_reconciliation_artifact", side_effect=tracked_write_rec), \
             mock.patch.object(HARNESS_DISPATCH, "_atomic_json", side_effect=tracked_atomic_json), \
             mock.patch("sys.stdout", buf):
            rc = HARNESS_DISPATCH._dispatch_print(args, payload)
        self.assertEqual(rc, 0)
        self.assertEqual(order, ["reconcile", "explicit_output", "heavy_completions"])
        saved_out = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertIn("reconciliation", saved_out)
        self.assertEqual(saved_out["sanitized_invocation"][0]["api_key"], "<redacted>")

        # 反例 1：--output 原子写入失败时，严禁发布悬空 heavy_completions 通知
        out_fail = self.root / "fail_receipt.json"
        hc_fail = plan_dir.parent / "heavy_completions" / "sess_fail_out.json"
        args_fail = _parse_args(
            "batch",
            "--target", str(self.ws),
            "--plan-dir", str(plan_dir),
            "--session-id", "sess_fail_out",
            "--output", str(out_fail),
        )
        args_fail._reconcile_target_root = self.ws

        def fail_on_explicit_output(path, data, *a, **kw):
            if Path(path).resolve() == out_fail.resolve():
                raise OSError("simulated disk full on --output")
            return orig_atomic_json(path, data, *a, **kw)

        with mock.patch.object(HARNESS_DISPATCH, "_atomic_json", side_effect=fail_on_explicit_output):
            with self.assertRaises(OSError):
                HARNESS_DISPATCH._dispatch_print(args_fail, {"status": "ok", "streams": []})
        self.assertFalse(hc_fail.exists(), "--output 写入失败绝不可留下悬空 heavy_completions 通知")

        # 反例 2：--output 已落盘但 heavy_completions 通知写入失败时，保留已落盘回执并抛错
        out_keep = self.root / "keep_receipt.json"
        hc_corrupt = plan_dir.parent / "heavy_completions" / "sess_corrupt_hc.json"
        hc_corrupt.parent.mkdir(parents=True, exist_ok=True)
        hc_corrupt.write_text("{corrupt-json", encoding="utf-8")
        args_keep = _parse_args(
            "batch",
            "--target", str(self.ws),
            "--plan-dir", str(plan_dir),
            "--session-id", "sess_corrupt_hc",
            "--output", str(out_keep),
        )
        args_keep._reconcile_target_root = self.ws
        with self.assertRaises(HARNESS.HarnessError):
            HARNESS_DISPATCH._dispatch_print(args_keep, {"status": "ok", "streams": []})
        self.assertTrue(out_keep.is_file(), "通知发布失败时已原子落盘的 --output 回执必须保留")

    def test_b1_2_partial_streams_bounded_export_preserves_full_raw_and_writable_no_soft_wrapup(self) -> None:
        # 0) 零预算防护：max_bytes <= 0 绝不可经 encoded[-0:] 返回全文
        self.assertEqual(HARNESS_ENGINES._bounded_utf8_tail("abcdef", 0), ("", True))
        self.assertEqual(HARNESS_ENGINES._bounded_utf8_tail("abcdef", -5), ("", True))

        # 1) 真实 run_process 产出超大 stdout/stderr（含多字节中文与头部会话/Token 信息）
        script = (
            "import json, sys\n"
            "print(json.dumps({'type': 'thread.started', 'thread_id': 'thr-huge-raw'}))\n"
            "print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 111, 'output_tokens': 22}}))\n"
            "sys.stdout.write(('中文日志行_' + 'A' * 90 + '\\n') * 700)\n"
            "sys.stderr.write('[agy] print timeout after 10m0s with turn in progress\\n')\n"
            "sys.stderr.write(('错误尾部_' + 'E' * 80 + '\\n') * 700)\n"
            "sys.stdout.flush(); sys.stderr.flush()\n"
            "sys.exit(2)\n"
        )
        with self.assertRaises(HARNESS.HarnessError) as caught:
            HARNESS_ENGINES.run_process([sys.executable, "-B", "-X", "utf8", "-c", script], self.ws, timeout_sec=30)
        exc = caught.exception
        out_bytes = len(exc.details["partial_stdout"].encode("utf-8"))
        err_bytes = len(exc.details["partial_stderr"].encode("utf-8"))
        self.assertLessEqual(out_bytes, HARNESS_ENGINES._PARTIAL_DIAG_FIELD_MAX_BYTES)
        self.assertLessEqual(err_bytes, HARNESS_ENGINES._PARTIAL_DIAG_FIELD_MAX_BYTES)
        self.assertLessEqual(out_bytes + err_bytes, HARNESS_ENGINES._PARTIAL_DIAG_TOTAL_MAX_BYTES)
        self.assertTrue(exc.details.get("partial_output_truncated"))
        self.assertIn("thr-huge-raw", getattr(exc, "_raw_partial_stdout", ""))
        self.assertIn("with turn in progress", getattr(exc, "_raw_partial_stderr", ""))

        # 2) invoke_engine 消费私有原始流：头部会话 ID、Token 与 agy 后台判定不受导出截断影响
        huge_stdout = (
            json.dumps({"event": "init", "conversation_id": "agy-big-stream-1"}) + "\n"
            + json.dumps({"usage": {"input_tokens": 300, "output_tokens": 45}}) + "\n"
            + ("X" * 60000) + "\n"
        )
        huge_stderr = (
            "[agy] print timeout after 10m0s with turn in progress; returning partial output\n"
            + ("Y" * 60000) + "\n"
        )

        def fake_huge_timeout(*a, **kw):
            exp_o, exp_e, _ = HARNESS_ENGINES._export_bounded_partial_streams(huge_stdout, huge_stderr)
            err = HARNESS.HarnessError(
                "子进程超时", "timeout", timeout_sec=120, process_started=True,
                partial_stdout=exp_o, partial_stderr=exp_e, partial_output_truncated=True,
            )
            err._raw_partial_stdout = huge_stdout
            err._raw_partial_stderr = huge_stderr
            raise err

        rec_agy = {}
        with mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=fake_huge_timeout):
            with self.assertRaises(HARNESS.HarnessError) as agy_caught:
                HARNESS_ENGINES.invoke_engine(
                    "agy:gemini-4-carbon-high", self.ws, "核查", _make_backends(),
                    HARNESS.TASK_JSON_SCHEMA, readonly=True, timeout_sec=120, effort="high", receipt=rec_agy,
                )
        self.assertEqual(agy_caught.exception.status, "timeout", agy_caught.exception)
        self.assertEqual(rec_agy["provider_session_id"], "agy-big-stream-1")
        self.assertEqual(rec_agy["token_usage"]["total_tokens"], 345)
        self.assertTrue(rec_agy.get("wrapup_stalled"), "必须基于未截断原始 stderr 检出 agy 后台回合活跃")
        self.assertFalse(rec_agy["timeout_salvage"]["resumable"])
        self.assertLessEqual(
            len(agy_caught.exception.details["partial_stdout"].encode("utf-8"))
            + len(agy_caught.exception.details["partial_stderr"].encode("utf-8")),
            HARNESS_ENGINES._PARTIAL_DIAG_TOTAL_MAX_BYTES,
        )

        # 3) 带 write_scope 的可写编码流禁用 85% 半途切只读 wrapup，主回合享有完整 timeout_sec
        seen_timeouts: list[float] = []

        def capture_writable_budget(argv, cwd, prompt, timeout, **kw):
            seen_timeouts.append(timeout)
            raise HARNESS.HarnessError("子进程超时", "timeout", timeout_sec=timeout, process_started=True, partial_stdout="", partial_stderr="")

        rec_w = {}
        with mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=capture_writable_budget):
            with self.assertRaises(HARNESS.HarnessError):
                HARNESS_ENGINES.invoke_edit_worker(
                    "codex:gpt-6.2-astra", self.ws, "修改代码", _make_backends(),
                    timeout_sec=900, receipt=rec_w, write_scope=["a.py"],
                )
        self.assertEqual(len(seen_timeouts), 1, "可写编码流超时不应半途切只读 wrapup")
        self.assertGreaterEqual(seen_timeouts[0], 895, "可写编码流主回合应享有完整 timeout 预算")

    def test_b1_3_timeout_salvage_bare_single_line_json_and_terminal_error_precedence(self) -> None:
        bare_line = json.dumps(_TASK_OK, ensure_ascii=False)
        be = _make_backends()

        # 1) stdout 仅一行合法裸 JSON + 无结果文件 + 超时 -> 严格校验抢救成功
        def run_bare_ok(*a, **kw):
            raise HARNESS.HarnessError("timeout", "timeout", timeout_sec=60, process_started=True, partial_stdout=bare_line + "\n", partial_stderr="")

        rec_ok = {}
        with mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=run_bare_ok):
            parsed = HARNESS_ENGINES.invoke_engine(
                "codex:gpt-6.2-sol", self.ws, "核查", be, HARNESS.TASK_JSON_SCHEMA,
                readonly=True, timeout_sec=60, ephemeral=True, receipt=rec_ok,
            )
        self.assertEqual(parsed, _TASK_OK)
        self.assertTrue(rec_ok.get("timeout_completed_output_salvaged"))

        # 2) 合法裸 JSON 后面出现终态错误事件（含裸错误对象、仅 subtype=error_max_turns）-> 短路不误救
        for err_tail in (
            json.dumps({"type": "error", "message": "fatal"}),
            json.dumps({"status": "failed", "error": "boom"}),
            json.dumps({"subtype": "error_max_turns"}),
            json.dumps({"is_error": True, "result": "failed"}),
        ):
            def run_bare_then_err(*a, _tail=err_tail, **kw):
                raise HARNESS.HarnessError(
                    "timeout", "timeout", timeout_sec=60, process_started=True,
                    partial_stdout=bare_line + "\n" + _tail + "\n", partial_stderr="",
                )

            with self.subTest(err_tail=err_tail), mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=run_bare_then_err):
                with self.assertRaises(HARNESS.HarnessError) as caught_err:
                    HARNESS_ENGINES.invoke_engine(
                        "codex:gpt-6.2-sol", self.ws, "核查", be, HARNESS.TASK_JSON_SCHEMA,
                        readonly=True, timeout_sec=60, ephemeral=True,
                    )
                self.assertEqual(caught_err.exception.status, "timeout")

        # 2b) agy 后置 AGY_ERROR: 文本 -> 短路不误救前序合法回执
        def run_agy_err_tail(*a, **kw):
            raise HARNESS.HarnessError(
                "timeout", "timeout", timeout_sec=60, process_started=True,
                partial_stdout=bare_line + "\nAGY_ERROR: {\"code\": \"internal\"}\n", partial_stderr="",
            )

        with mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=run_agy_err_tail):
            with self.assertRaises(HARNESS.HarnessError) as caught_agy:
                HARNESS_ENGINES.invoke_engine(
                    "agy:gemini-4-carbon-high", self.ws, "核查", be, HARNESS.TASK_JSON_SCHEMA,
                    readonly=True, timeout_sec=60, ephemeral=True,
                )
            self.assertEqual(caught_agy.exception.status, "timeout")

        # 3) 合法裸 JSON 后面出现更晚工具调用（含外层 tool_result 包内层 text）-> 短路不误救过时文本
        for tool_tail in (
            json.dumps({"type": "tool_call", "name": "read_file", "arguments": {"path": "a.py"}}),
            json.dumps({"type": "tool_result", "result": {"type": "text", "text": "file body"}}),
        ):
            def run_bare_then_tool(*a, _tail=tool_tail, **kw):
                raise HARNESS.HarnessError(
                    "timeout", "timeout", timeout_sec=60, process_started=True,
                    partial_stdout=bare_line + "\n" + _tail + "\n", partial_stderr="",
                )

            with self.subTest(tool_tail=tool_tail), mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=run_bare_then_tool):
                with self.assertRaises(HARNESS.HarnessError) as caught_tool:
                    HARNESS_ENGINES.invoke_engine(
                        "codex:gpt-6.2-sol", self.ws, "核查", be, HARNESS.TASK_JSON_SCHEMA,
                        readonly=True, timeout_sec=60, ephemeral=True,
                    )
                self.assertEqual(caught_tool.exception.status, "timeout")

    def test_b1_4_blocked_early_stop_ticket_recheck_and_batch_multi_round_hardening(self) -> None:
        # 4a) run_physics_gate_loop 遇 blocked 立即早停，不启动第 2 轮
        calls = []

        def blocked_worker(prompt, round_num):
            calls.append(round_num)
            raise HARNESS.HarnessError("缺少网格文件", "blocked")

        res_blk = HARNESS_DISPATCH.run_physics_gate_loop(
            self.ws, "修复", "python -c pass", blocked_worker, max_rounds=3, write_scope=["a.py"],
        )
        self.assertEqual(res_blk["status"], "blocked")
        self.assertEqual(res_blk["rounds_used"], 1)
        self.assertEqual(calls, [1])

        # 4b) _run_cli_gate 第 2 轮升挡复验票据，票据限定 high 时禁止越票升至 max
        be = _make_backends()
        args_g = _parse_args(
            "gate", "--target", str(self.ws), "--worker", "codex:gpt-6.2-sol",
            "--verify-cmd", "python -c \"import sys; sys.exit(1)\"",
            "--task", "修复边界", "--write-scope", "a.py", "--tier", "auto", "--max-rounds", "2", "--timeout", "120",
        )
        profile_high = HARNESS_DISPATCH._planned_profile(args_g, be, "codex:gpt-6.2-sol", "high", "default_gate", "修复边界", "gate", 100)
        args_g._approved_ticket = {
            "streams": [{
                "stream_id": "S1",
                "channel": "cae_harness_headless",
                "target": str(self.ws.resolve()),
                "kind": "gate",
                "tier": "high",
                "timeout": 120,
                "isolation": "full",
                "ephemeral": False,
                "files": [],
                "negative_scope_files": [],
                "ref_files": [],
                "subtask": "修复边界",
                "write_scope": ["a.py"],
                "verify_cmd": args_g.verify_cmd,
                "execution_profile": {"spec": profile_high["spec"], "cli_effort": profile_high["cli_effort"]},
            }],
        }
        seen_efforts: list[str] = []

        def fake_edit_worker(spec, root, prompt, backends, timeout, effort, *a, **kw):
            seen_efforts.append(str(effort))
            inv = kw.get("receipt")
            if isinstance(inv, dict):
                inv["invocation_started"] = True
            return json.dumps(_TASK_OK)

        with mock.patch.object(HARNESS_DISPATCH, "invoke_edit_worker", side_effect=fake_edit_worker):
            gate_res = HARNESS_DISPATCH._run_cli_gate(
                args_g, self.ws, self.ws, "修复边界", "antigravity", "codex:gpt-6.2-sol",
                be, ["a.py"], profile_high, "gate", 100, None,
            )
        self.assertEqual(seen_efforts, ["high", "high"], "获批票据仅允许 high，第 2 轮严禁越票升至 max")
        self.assertEqual(gate_res["history"][1].get("escalation_blocked_reason"), "approved_ticket_constraint")
        self.assertFalse(gate_res["history"][1].get("escalated"))

        # 4b-2) 正向用例：当获批票据同时允许 max 挡位时，第 2 轮可正常升挡至 max
        profile_max = HARNESS_DISPATCH._planned_profile(args_g, be, "codex:gpt-6.2-sol", "max", "gate_retry_escalated_max", "修复边界", "gate", 100)
        args_g._approved_ticket["streams"].append({
            **args_g._approved_ticket["streams"][0],
            "stream_id": "S1-MAX",
            "tier": "max",
            "execution_profile": {"spec": profile_max["spec"], "cli_effort": profile_max["cli_effort"]},
        })
        seen_efforts.clear()
        with mock.patch.object(HARNESS_DISPATCH, "invoke_edit_worker", side_effect=fake_edit_worker):
            gate_res_ok = HARNESS_DISPATCH._run_cli_gate(
                args_g, self.ws, self.ws, "修复边界", "antigravity", "codex:gpt-6.2-sol",
                be, ["a.py"], profile_high, "gate", 100, None,
            )
        self.assertEqual(seen_efforts, ["high", "max"])
        self.assertTrue(gate_res_ok["history"][1].get("escalated"))
        self.assertNotIn("escalation_blocked_reason", gate_res_ok["history"][1])

        # 4c + 4d + 4e) cmd_batch 多轮 gate：逐轮凭据保史、verify_cmd 异常补快照、A->B->A 起止净差分归零
        spec_base = [{
            "stream_id": "S1", "wave": 1, "channel": "cae_harness_headless", "kind": "gate",
            "engine": "codex:gpt-6.2-sol", "tier": "high", "max_rounds": 2, "timeout": 120,
            "target": str(self.ws), "write_scope": ["a.py"], "verify_cmd": "verify-fixture", "subtask": "fix a.py",
        }]

        # 4c: R1 验收失败 -> R2 invoke 抛错，保留 R1/R2 凭据与 round_history，且不留过期 R1 result/verify_exit_code
        spec_4c = self.root / "spec_4c.json"
        spec_4c.write_text(json.dumps(spec_base), encoding="utf-8")
        r4c_round = [0]

        def inv_4c(spec, exec_root, prompt, backends, schema, readonly, timeout, **kw):
            r4c_round[0] += 1
            rec = kw["receipt"]
            rec["provider_session_id"] = f"sid-r{r4c_round[0]}"
            rec["token_usage"] = {"input_tokens": 10 * r4c_round[0], "output_tokens": 2, "total_tokens": 10 * r4c_round[0] + 2, "usage_source": "cli_reported"}
            if r4c_round[0] == 1:
                rec["argv"] = ["codex", "exec", "r1"]
                rec["returncode"] = 0
                rec["invocation_started"] = True
                (Path(exec_root) / "a.py").write_text("x = 2\n", encoding="utf-8")
                return dict(_TASK_OK, summary="round1-stale-summary")
            rec["invocation_started"] = False
            raise HARNESS.HarnessError("r2 preflight blocked", "timeout")

        def ver_4c(cmd, cwd, **kw):
            return subprocess.CompletedProcess(cmd, 1, "", "assert failed")

        iso_plan_dir = str(self.root / "batch_4_plans")
        buf_4c = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_WORKTREE, "should_use_isolated_worktree", return_value=(False, "disabled")), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=inv_4c), \
             mock.patch.object(HARNESS_DISPATCH, "run_process", side_effect=ver_4c), \
             mock.patch("sys.stdout", buf_4c):
            HARNESS_DISPATCH.cmd_batch(_parse_args("batch", "--spec-file", str(spec_4c), "--caller", "antigravity", "--plan-dir", iso_plan_dir))
        out_4c = json.loads(buf_4c.getvalue())
        st_4c = out_4c["streams"][0]
        self.assertEqual(st_4c["status"], "timeout")
        self.assertEqual(len(st_4c["round_history"]), 2)
        self.assertEqual(st_4c["round_history"][0]["provider_session_id"], "sid-r1")
        self.assertEqual(st_4c["round_history"][1]["provider_session_id"], "sid-r2")
        self.assertEqual(st_4c["changed_files"], ["a.py"], "R1 宿主实改在 R2 抛错时绝不可被空差分覆盖漏报")
        self.assertNotIn("result", st_4c, "第 2 轮抛错时不应残留过期的第 1 轮顶层 result")
        self.assertNotIn("verify_exit_code", st_4c, "第 2 轮抛错时不应残留过期的第 1 轮 verify_exit_code")
        self.assertNotIn("verification_executed", st_4c, "第 2 轮未进入验收时不应残留过期 verification_executed")
        self.assertNotIn("argv", st_4c["invocation"], "顶层 invocation 应从 R2 重建，不残留 R1 的 argv")
        self.assertNotIn("returncode", st_4c["invocation"], "顶层 invocation 不应残留 R1 的 returncode=0")
        self.assertEqual(st_4c["invocation"]["round_invocations"][0]["returncode"], 0)
        # 还原 ws/a.py
        (self.ws / "a.py").write_text("x = 1\n", encoding="utf-8")

        # 4d: verify_cmd 写出越界文件后抛超时异常 -> 仍须执行 post_verify_snapshot 判定 scope_violation
        def inv_4d(spec, exec_root, prompt, backends, schema, readonly, timeout, **kw):
            (Path(exec_root) / "a.py").write_text("x = 2\n", encoding="utf-8")
            return dict(_TASK_OK)

        def ver_4d_leak_and_timeout(cmd, cwd, **kw):
            (Path(cwd) / "outside_leak.py").write_text("leak = True\n", encoding="utf-8")
            raise HARNESS.HarnessError("verify timeout", "timeout")

        buf_4d = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_WORKTREE, "should_use_isolated_worktree", return_value=(False, "disabled")), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=inv_4d), \
             mock.patch.object(HARNESS_DISPATCH, "run_process", side_effect=ver_4d_leak_and_timeout), \
             mock.patch("sys.stdout", buf_4d):
            HARNESS_DISPATCH.cmd_batch(_parse_args("batch", "--spec-file", str(spec_4c), "--caller", "antigravity", "--plan-dir", iso_plan_dir))
        out_4d = json.loads(buf_4d.getvalue())
        st_4d = out_4d["streams"][0]
        self.assertEqual(st_4d["status"], "scope_violation")
        self.assertIn("outside_leak.py", st_4d.get("verification_scope_violations", []))
        (self.ws / "outside_leak.py").unlink(missing_ok=True)
        (self.ws / "a.py").write_text("x = 1\n", encoding="utf-8")

        # 4e: R1 改 a.py (A->B) 验收失败，R2 还原 a.py (B->A) 验收通过（且 verify 产出豁免 build/out.o）-> 起止净差分为空且不混入验收产物
        r4e_round = [0]

        def inv_4e(spec, exec_root, prompt, backends, schema, readonly, timeout, **kw):
            r4e_round[0] += 1
            (Path(exec_root) / "a.py").write_text("x = 999\n" if r4e_round[0] == 1 else "x = 1\n", encoding="utf-8")
            return dict(_TASK_OK)

        def ver_4e(cmd, cwd, **kw):
            (Path(cwd) / "build").mkdir(exist_ok=True)
            (Path(cwd) / "build" / "out.o").write_text("obj", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 1 if r4e_round[0] == 1 else 0, "ok", "")

        buf_4e = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_WORKTREE, "should_use_isolated_worktree", return_value=(False, "disabled")), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=inv_4e), \
             mock.patch.object(HARNESS_DISPATCH, "run_process", side_effect=ver_4e), \
             mock.patch("sys.stdout", buf_4e):
            HARNESS_DISPATCH.cmd_batch(_parse_args("batch", "--spec-file", str(spec_4c), "--caller", "antigravity", "--plan-dir", iso_plan_dir))
        out_4e = json.loads(buf_4e.getvalue())
        st_4e = out_4e["streams"][0]
        self.assertEqual(st_4e["status"], "ok")
        self.assertEqual(st_4e["changed_files"], [], "A->B->A 还原后起止净差分必须为空且不混入豁免 build 产物")
        self.assertTrue(st_4e.get("no_files_changed"))
        self.assertIn("build/out.o", st_4e.get("verification_changed_files", []))
        shutil.rmtree(self.ws / "build", ignore_errors=True)

        # 4f: 跨过 fast_stat 阈值（新增 1 文件从 2->3）时固定口径不误报原有 2 文件；fast_stat 模式 A->B->A 还原仍归零
        (self.ws / "keep.py").write_text("k = 1\n", encoding="utf-8")
        spec_4f = self.root / "spec_4f.json"
        spec_4f.write_text(json.dumps([{
            **spec_base[0],
            "write_scope": ["a.py", "added.py"],
        }]), encoding="utf-8")

        def inv_4f_cross(spec, exec_root, prompt, backends, schema, readonly, timeout, **kw):
            (Path(exec_root) / "added.py").write_text("z = 3\n", encoding="utf-8")
            return dict(_TASK_OK)

        buf_4f = io.StringIO()
        with mock.patch.object(HARNESS_ENGINES, "_FAST_SNAPSHOT_FILE_THRESHOLD", 2), \
             mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_WORKTREE, "should_use_isolated_worktree", return_value=(False, "disabled")), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=inv_4f_cross), \
             mock.patch.object(HARNESS_DISPATCH, "run_process", return_value=subprocess.CompletedProcess("v", 0, "ok", "")), \
             mock.patch("sys.stdout", buf_4f):
            HARNESS_DISPATCH.cmd_batch(_parse_args("batch", "--spec-file", str(spec_4f), "--caller", "antigravity", "--plan-dir", iso_plan_dir))
        st_4f = json.loads(buf_4f.getvalue())["streams"][0]
        self.assertEqual(st_4f["changed_files"], ["added.py"], "跨过快照阈值时严禁把原有未改文件误报为净改动")
        (self.ws / "added.py").unlink(missing_ok=True)

        r4g_round = [0]

        def inv_4g_fast(spec, exec_root, prompt, backends, schema, readonly, timeout, **kw):
            r4g_round[0] += 1
            (Path(exec_root) / "a.py").write_text("x = 888\n" if r4g_round[0] == 1 else "x = 1\n", encoding="utf-8")
            return dict(_TASK_OK)

        buf_4g = io.StringIO()
        with mock.patch.object(HARNESS_ENGINES, "_FAST_SNAPSHOT_FILE_THRESHOLD", 0), \
             mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_WORKTREE, "should_use_isolated_worktree", return_value=(False, "disabled")), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=inv_4g_fast), \
             mock.patch.object(HARNESS_DISPATCH, "run_process", side_effect=lambda c, d, **k: subprocess.CompletedProcess(c, 1 if r4g_round[0] == 1 else 0, "ok", "")), \
             mock.patch("sys.stdout", buf_4g):
            HARNESS_DISPATCH.cmd_batch(_parse_args("batch", "--spec-file", str(spec_4c), "--caller", "antigravity", "--plan-dir", iso_plan_dir))
        st_4g = json.loads(buf_4g.getvalue())["streams"][0]
        self.assertEqual(st_4g["changed_files"], [], "fast_stat 模式下 A->B->A 还原仍应按内容哈希归零")
        (self.ws / "keep.py").unlink(missing_ok=True)

        # 4h: 隔离工作树多轮模式：R1 改 a.py，R2 抛错 -> uncommitted_worktree_changes 必须保留 a.py 且宿主零污染
        r4h_round = [0]

        def inv_4h_iso(spec, exec_root, prompt, backends, schema, readonly, timeout, **kw):
            r4h_round[0] += 1
            if r4h_round[0] == 1:
                (Path(exec_root) / "a.py").write_text("x = 777\n", encoding="utf-8")
                return dict(_TASK_OK)
            raise HARNESS.HarnessError("r2 iso fail", "timeout")

        buf_4h = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_WORKTREE, "should_use_isolated_worktree", return_value=(True, "temp_copy")), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=inv_4h_iso), \
             mock.patch.object(HARNESS_DISPATCH, "run_process", return_value=subprocess.CompletedProcess("v", 1, "", "err")), \
             mock.patch("sys.stdout", buf_4h):
            HARNESS_DISPATCH.cmd_batch(_parse_args("batch", "--spec-file", str(spec_4c), "--caller", "antigravity", "--plan-dir", iso_plan_dir))
        st_4h = json.loads(buf_4h.getvalue())["streams"][0]
        self.assertIs(st_4h["isolated_worktree_committed"], False)
        self.assertEqual(st_4h["changed_files"], [])
        self.assertEqual(st_4h.get("uncommitted_worktree_changes"), ["a.py"])
        self.assertEqual((self.ws / "a.py").read_text(encoding="utf-8"), "x = 1\n")

    def test_b1_5_worktree_rollback_failed_preserves_unverified_host_state_and_reconcile_unknown(self) -> None:
        (self.ws / "b.py").write_text("y = 1\n", encoding="utf-8")
        iso_lock_dir = self.root / "wt_locks"
        with HARNESS_WORKTREE.create_isolated_worktree(self.ws, mode="temp_copy", lock_dir=iso_lock_dir) as wt:
            (wt.iso_root / "a.py").write_text("x = 2\n", encoding="utf-8")
            (wt.iso_root / "b.py").write_text("y = 2\n", encoding="utf-8")
            orig_awb = HARNESS_WORKTREE._uguard.atomic_write_bytes
            write_calls = [0]

            def fail_second_and_rollback(path, data, **kw):
                write_calls[0] += 1
                if write_calls[0] == 1:
                    return orig_awb(path, data, **kw)
                raise OSError("simulated write & rollback failure")

            with mock.patch.object(HARNESS_WORKTREE._uguard, "atomic_write_bytes", side_effect=fail_second_and_rollback):
                with self.assertRaises(HARNESS.HarnessError) as caught:
                    HARNESS_WORKTREE.commit_isolated_changes(wt, ["a.py", "b.py"], lock_dir=iso_lock_dir)
        exc = caught.exception
        self.assertIs(exc.details.get("rollback_ok"), False)
        self.assertTrue(exc.details.get("rollback_errors"))
        self.assertIs(exc.details.get("host_changes_unverified"), True)
        self.assertIn("a.py", exc.details.get("host_residual_changes") or [])

        # _mark_uncommitted_worktree_changes 在 rollback_ok=False 时严禁清零 changed_files 为 []
        rec = {
            "status": exc.status,
            "changed_files": ["a.py", "b.py"],
            "scope_verified": True,
            **exc.details,
        }
        HARNESS_DISPATCH._mark_uncommitted_worktree_changes(rec)
        self.assertIs(rec["isolated_worktree_committed"], False)
        self.assertIsNone(rec["changed_files"], "rollback_ok=False 绝不可把宿主 changed_files 清零为 []")
        self.assertIs(rec["scope_verified"], False)
        self.assertEqual(rec["scope_check"], "rollback_failed_unverified")
        self.assertEqual(rec["uncommitted_worktree_changes"], ["a.py", "b.py"])

        # reconcile.py 消费该回执必须判 changes_status='unknown'，绝不误报已核验零改动
        report = HARNESS_RECONCILE.build_reconciliation_report(self.ws, payload=rec)
        self.assertEqual(report["changes_status"], "unknown")
        self.assertEqual(report["baseline_source"], "payload_scope_unverified")

        # 混合批次：顶层带 changed_files=[]，S1 回滚失败，S2 已核验无改 -> 必须判 partial_unverified，不可被顶层空列表覆盖为 verified
        mixed_report = HARNESS_RECONCILE.build_reconciliation_report(
            self.ws,
            payload={
                "status": "partial",
                "changed_files": [],
                "streams": [
                    {"stream_id": "S1", "status": "worktree_commit_error", "succeeded": False, "rollback_ok": False, "host_changes_unverified": True, "changed_files": None, "scope_verified": False},
                    {"stream_id": "S2", "status": "ok", "succeeded": True, "changed_files": [], "scope_verified": True},
                ],
            },
        )
        self.assertEqual(mixed_report["changes_status"], "partial_unverified")

        # 端到端 cmd_task 回滚失败出口：保留 scope_verified=False、changed_files=None 及排序后的 host_residual_changes
        be = _make_backends()
        (self.ws / "a.py").write_text("x = 1\n", encoding="utf-8")
        buf_task = io.StringIO()

        def fake_task_inv(spec, exec_root, prompt, backends, schema, readonly, timeout, *a, **kw):
            (Path(exec_root) / "a.py").write_text("x = 3\n", encoding="utf-8")
            return dict(_TASK_OK)

        def fake_commit_rb_fail(*a, **kw):
            raise HARNESS.HarnessError(
                "回写失败", "worktree_commit_error",
                rollback_ok=False, rollback_errors=["restore a.py: EACCES"],
                host_changes_unverified=True, host_residual_changes=["b.py", "a.py"],
            )

        with mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_WORKTREE, "should_use_isolated_worktree", return_value=(True, "temp_copy")), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=fake_task_inv), \
             mock.patch.object(HARNESS_WORKTREE, "commit_isolated_changes", side_effect=fake_commit_rb_fail), \
             mock.patch("sys.stdout", buf_task):
            HARNESS_DISPATCH.cmd_task(_parse_args(
                "task", "--kind", "code", "--engine", "codex:gpt-6.2-sol", "--target", str(self.ws),
                "--write-scope", "a.py", "--task", "修改 a.py", "--caller", "antigravity",
                "--plan-dir", str(self.root / "task_rb_plans"),
            ))
        task_out = json.loads(buf_task.getvalue())
        self.assertIs(task_out["scope_verified"], False)
        self.assertIsNone(task_out["changed_files"])
        self.assertIs(task_out["host_changes_unverified"], True)
        self.assertEqual(task_out["host_residual_changes"], ["a.py", "b.py"])

    def test_b1_6_reconcile_single_gate_count_and_cross_stream_test_obligation_binding(self) -> None:
        # 6a-1: 单路 2 轮 gate（含显式 all_failed=False）仍按 1 路成功结算，绝不退回按轮计流
        rec_ok = HARNESS_RECONCILE.build_reconciliation_report(
            self.ws,
            payload={
                "status": "ok", "gate_passed": True, "all_failed": False,
                "verification_executed": True, "verify_exit_code": 0,
                "changed_files": ["a.py"], "scope_verified": True,
                "history": [
                    {"round": 1, "passed": False, "status": "verification_failed", "verify_exit_code": 1},
                    {"round": 2, "passed": True, "status": "ok", "verify_exit_code": 0},
                ],
            },
            obligations=[
                {"id": "T-S1", "kind": "test", "stream_id": "S1"},
                {"id": "T-MISSING", "kind": "test", "stream_id": "S2"},
            ],
        )
        self.assertEqual(rec_ok["counts"]["streams_total"], 1)
        self.assertEqual(rec_ok["counts"]["streams_succeeded"], 1)
        self.assertEqual(rec_ok["counts"]["streams_failed"], 0)
        self.assertEqual(len(rec_ok["streams"]), 2, "逐轮明细仍应保留")
        gate_ob = {ob["id"]: ob["status"] for ob in rec_ok["obligations"]}
        self.assertEqual(gate_ob["T-S1"], "已满足")
        self.assertEqual(gate_ob["T-MISSING"], "缺凭据")

        # 6a-2: 单路 2 轮 gate（R1 失败、R2 通过但隔离回写失败）按 1 路失败结算（total=1, succ=0, fail=1）
        rec_fail = HARNESS_RECONCILE.build_reconciliation_report(
            self.ws,
            payload={
                "status": "worktree_commit_conflict", "gate_passed": False,
                "isolated_worktree": True, "isolated_worktree_committed": False,
                "changed_files": [], "scope_verified": True, "verification_executed": True,
                "history": [
                    {"round": 1, "passed": False, "status": "verification_failed", "verify_exit_code": 1},
                    {"round": 2, "passed": True, "status": "ok", "verify_exit_code": 0},
                ],
            },
        )
        self.assertEqual(rec_fail["counts"]["streams_total"], 1)
        self.assertEqual(rec_fail["counts"]["streams_succeeded"], 0)
        self.assertEqual(rec_fail["counts"]["streams_failed"], 1)
        self.assertEqual(rec_fail["delivery_outcome"], "failed")

        # 6b-1: 多流 batch 中 S1 跳过验收、S2 退出码 0 -> 未绑定或绑定 S1 的 test 义务不可被 S2 掩盖；未匹配 target 不可借用无关流
        batch_payload = {
            "status": "partial",
            "delivery_outcome": "partial",
            "succeeded_count": 1,
            "failed_count": 1,
            "total_headless_streams": 2,
            "all_failed": False,
            "verification_executed": True,
            "verify_exit_code": 0,
            "streams": [
                {
                    "stream_id": "S1", "kind": "gate", "status": "blocked", "succeeded": False,
                    "verify_cmd": "pytest a", "scope_verified": True, "write_scope": ["a.py"],
                },
                {
                    "stream_id": "S2", "kind": "gate", "status": "ok", "succeeded": True,
                    "verification_executed": True, "verify_exit_code": 0, "verify_cmd": "pytest b",
                    "scope_verified": True, "write_scope": ["b.py"],
                },
            ],
        }
        rec_multi = HARNESS_RECONCILE.build_reconciliation_report(
            self.ws,
            payload=batch_payload,
            obligations=[
                {"id": "T-ALL", "kind": "test", "target": ""},
                {"id": "T-S1", "kind": "test", "stream_id": "S1"},
                {"id": "T-S2", "kind": "test", "stream_id": "S2"},
                {"id": "T-UNMATCHED", "kind": "test", "target": "missing.py"},
            ],
        )
        ob_map = {ob["id"]: ob["status"] for ob in rec_multi["obligations"]}
        self.assertEqual(ob_map["T-ALL"], "已失败")
        self.assertEqual(ob_map["T-S1"], "已失败", "blocked 且缺验收字段的流严禁继承顶层 verification_executed/verify_exit_code")
        self.assertEqual(ob_map["T-S2"], "已满足")
        self.assertEqual(ob_map["T-UNMATCHED"], "缺凭据", "指定 target 无匹配时严禁回退借用无关流 S2 的验收凭据")

        # 6b-2: 退出码为 0、status=ok 但 scope_verified=False -> 仍须独立判已失败
        rec_snap_fail = HARNESS_RECONCILE.build_reconciliation_report(
            self.ws,
            payload={
                "status": "partial",
                "streams": [{
                    "stream_id": "S1", "kind": "gate", "status": "ok", "succeeded": True,
                    "verification_executed": True, "verify_exit_code": 0, "scope_verified": False,
                }],
            },
            obligations=[{"id": "T-SNAP", "kind": "test"}],
        )
        self.assertEqual(rec_snap_fail["obligations"][0]["status"], "已失败")

    def test_b1_7b_citation_audit_excludes_tortoise_shell_brackets(self) -> None:
        (self.ws / "docs").mkdir(parents=True)
        doc_rel = "docs/spec.md"
        (self.ws / doc_rel).write_text("\n".join(f"line {i}" for i in range(1, 40)) + "\n", encoding="utf-8")
        result_obj = {
            "summary": "核对完成",
            "content": "详见证据〔1〕。",
            "evidence": [f"〔1〕{doc_rel}:23 与 〔2〕a.py#L1"],
            "unverified": [],
        }
        audit = HARNESS_ENGINES._citation_audit(result_obj, self.ws, [], [doc_rel, "a.py"])
        self.assertEqual(audit["missing_files"], [])
        self.assertEqual(audit["unopened_cited_files"], [])
        self.assertEqual(audit["out_of_range_lines"], [])

    def test_b1_7c_plan_explicit_bytes_and_tokens_respect_file_line_ranges(self) -> None:
        big = self.ws / "big.py"
        big.write_text("".join(f"val_{i} = {i}  # {'z' * 80}\n" for i in range(1, 6500)), encoding="utf-8")
        self.assertGreater(big.stat().st_size, 512 * 1024)
        be = _make_backends()
        args = _parse_args("plan", "--target", str(self.ws), "--caller", "antigravity", "--tier", "high")

        # 带 file_line_ranges（仅 50 行）-> 不应误报 exceeds_inline_cap
        s_sliced, _ = HARNESS_DISPATCH._resolve_plan_streams(
            args,
            [{
                "stream_id": "S1", "kind": "review", "engine": "codex:gpt-6.2-sol",
                "target": str(self.ws), "files": ["big.py"], "file_line_ranges": {"big.py": [10, 59]},
                "subtask": "局部行段核查",
            }],
            be,
        )
        self.assertFalse(s_sliced[0]["exceeds_inline_cap"])
        self.assertLess(s_sliced[0]["explicit_bytes"], 10 * 1024)

        # 不带 file_line_ranges（整文件 > 512 KiB）-> 正常报 exceeds_inline_cap
        s_full, _ = HARNESS_DISPATCH._resolve_plan_streams(
            args,
            [{
                "stream_id": "S1", "kind": "review", "engine": "codex:gpt-6.2-sol",
                "target": str(self.ws), "files": ["big.py"],
                "subtask": "整文件核查",
            }],
            be,
        )
        self.assertTrue(s_full[0]["exceeds_inline_cap"])
        self.assertGreater(s_full[0]["explicit_bytes"], 512 * 1024)
        self.assertLess(s_sliced[0]["estimated_tokens"], s_full[0]["estimated_tokens"])

        # 点号目录前缀 .github/ 与 github/ 不得因 lstrip('./') 发生碰撞
        self.assertEqual(
            HARNESS_ENGINES._lookup_inline_line_range({".github/ci.yml": [1, 5]}, "./.github/ci.yml"),
            (1, 5),
        )
        self.assertIsNone(
            HARNESS_ENGINES._lookup_inline_line_range({".github/ci.yml": [1, 5]}, "github/ci.yml"),
        )
        # 可写 code/gate 流不应用 file_line_ranges 低估整文件容量
        s_code, _ = HARNESS_DISPATCH._resolve_plan_streams(
            args,
            [{
                "stream_id": "S1", "kind": "code", "engine": "codex:gpt-6.2-sol",
                "target": str(self.ws), "files": ["big.py"], "write_scope": ["big.py"],
                "file_line_ranges": {"big.py": [10, 59]}, "subtask": "可写修改",
            }],
            be,
        )
        self.assertGreater(s_code[0]["explicit_bytes"], 512 * 1024)


class TestV32Batch1HookTokenTruthOffline(unittest.TestCase):
    """覆盖 Batch 1B（reply_repeat_guard.py 完工账单 Token 真值比对及 0fd56a3 退化检测零回归）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="v32-b1-hook-")
        self.root = Path(self._tmp.name)
        self.state = self.root / "state"
        self.state.mkdir(parents=True)
        self._env_patch = mock.patch.dict(
            os.environ,
            {"CAE_HARNESS_DEPTH": "", "USER_GUARD_DISABLE_TICKET_GATE": ""},
            clear=False,
        )
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def _write_ledger(self, sid: str, entries: list[dict]) -> Path:
        hc_dir = self.state / "heavy_completions"
        hc_dir.mkdir(parents=True, exist_ok=True)
        p = hc_dir / f"{sid}.json"
        p.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        return p

    def test_b1_7a_summary_token_mismatch_and_decoy_numbers_blocked(self) -> None:
        sid = "tok-truth-single"
        ledger = self._write_ledger(sid, [{
            "run_id": "run-tok-12", "reported_to_user": False, "subcommand": "batch",
            "receipt_file": str(self.root / "r12.json"), "all_succeeded": True,
            "token_usage_summary": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
            "streams": [{
                "stream_id": "S1", "engine": "codex:gpt-6.2-astra", "model": "gpt-6.2-astra",
                "succeeded": True, "status": "ok",
                "token_usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
            }],
        }])
        for idx, bad_reply in enumerate((
            "S1 成功；Token 13；回执 r12.json",
            "S1 成功；Token 123；回执 r12.json",
            "S1 成功；Token 12,345. 回执 r12.json",
            "2026-12-03 修改 12 个文件耗时 12s，S1 成功；Token 汇总 13；回执 r12.json",
            "Token 汇总 13，修改 12 个文件，S1 成功，回执 r12.json",
            "S1 Token 12，Token 汇总 13；回执 r12.json",
        )):
            with self.subTest(bad_reply=bad_reply):
                res = reply_repeat_guard._check_heavy_report_locked(
                    {}, self.state, sid, f"turn-bad-{idx}", bad_reply, "block",
                )
                self.assertIsNotNone(res)
                self.assertEqual(res["decision"], "block")
                self.assertIn("不符", res["reason"])
                self.assertFalse(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

        # 英文句末句点合法汇报必须放行不误杀
        ok_en = reply_repeat_guard._check_heavy_report_locked(
            {}, self.state, sid, "turn-ok-en", "S1 succeeded; total tokens 12. Receipt: r12.json", "block",
        )
        self.assertIsNone(ok_en)
        self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

        # 重置账单再验证中文正常写法
        self._write_ledger(sid, [{
            "run_id": "run-tok-12", "reported_to_user": False, "subcommand": "batch",
            "receipt_file": str(self.root / "r12.json"), "all_succeeded": True,
            "token_usage_summary": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
            "streams": [{
                "stream_id": "S1", "engine": "codex:gpt-6.2-astra", "model": "gpt-6.2-astra",
                "succeeded": True, "status": "ok",
                "token_usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
            }],
        }])
        ok_res = reply_repeat_guard._check_heavy_report_locked(
            {}, self.state, sid, "turn-ok", "S1 成功；Token 12；回执 r12.json", "block",
        )
        self.assertIsNone(ok_res)
        self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

    def test_b1_7a_multi_stream_swap_and_wrong_stream_token_blocked_while_valid_formats_pass(self) -> None:
        sid = "tok-truth-multi"
        ledger = self._write_ledger(sid, [{
            "run_id": "run-tok-multi", "reported_to_user": False, "subcommand": "batch",
            "receipt_file": str(self.root / "rmulti.json"), "all_succeeded": True,
            "token_usage_summary": {"input_tokens": 524828, "output_tokens": 6260, "total_tokens": 531088},
            "streams": [
                {
                    "stream_id": "S1", "engine": "codex:gpt-6.2-astra", "model": "gpt-6.2-astra",
                    "succeeded": True, "status": "ok",
                    "token_usage": {"input_tokens": 68613, "output_tokens": 1519, "total_tokens": 70132},
                },
                {
                    "stream_id": "S2", "engine": "codex:gpt-6.2-sol", "model": "gpt-6.2-sol",
                    "succeeded": True, "status": "ok",
                    "token_usage": {"input_tokens": 456215, "output_tokens": 4741, "total_tokens": 460956},
                },
            ],
        }])
        # 1) 汇总对，但 S1/S2 表格流级数值张冠李戴 -> 必须拦截
        swapped_table = (
            "批处理 rmulti.json 已完成：\n\n"
            "| 流号 | 模型 | 状态 | Token |\n"
            "| --- | --- | --- | --- |\n"
            "| S1 | gpt-6.2-astra | 成功 | 460,956 |\n"
            "| S2 | gpt-6.2-sol | 成功 | 70,132 |\n\n"
            "Token 汇总：531,088。"
        )
        blk_swap = reply_repeat_guard._check_heavy_report_locked({}, self.state, sid, "turn-swap", swapped_table, "block")
        self.assertIsNotNone(blk_swap)
        self.assertIn("S1", blk_swap["reason"])
        self.assertFalse(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

        # 2) 多行列表格式单流数值写错 -> 必须拦截
        wrong_multiline = (
            "回执 rmulti.json 完成：\n"
            "- S1（gpt-6.2-astra）：成功\n"
            "  Token: 70,133\n"
            "- S2（gpt-6.2-sol）：成功\n"
            "  Token: 460,956\n"
            "Token 汇总：531,088"
        )
        blk_ml = reply_repeat_guard._check_heavy_report_locked({}, self.state, sid, "turn-ml", wrong_multiline, "block")
        self.assertIsNotNone(blk_ml)
        self.assertIn("70132", blk_ml["reason"])

        # 2b) 同一行内 S1/S2 互换数值 -> 必须拦截
        sameline_swap = "批处理 rmulti.json 完成：S1 Token 460,956，S2 Token 70,132；Token 汇总：531,088."
        blk_same = reply_repeat_guard._check_heavy_report_locked({}, self.state, sid, "turn-same", sameline_swap, "block")
        self.assertIsNotNone(blk_same)
        self.assertIn("S1", blk_same["reason"])

        # 3) 正确千分位表格 + 半角句点结尾汇报 -> 放行并标已汇报
        valid_table = (
            "批处理 rmulti.json 已完成：\n\n"
            "| 流号 | 模型 | 状态 | Token |\n"
            "| --- | --- | --- | --- |\n"
            "| S1 | gpt-6.2-astra | 成功 | 70,132 |\n"
            "| S2 | gpt-6.2-sol | 成功 | 460,956 |\n\n"
            "Token 汇总：531,088."
        )
        ok_tbl = reply_repeat_guard._check_heavy_report_locked({}, self.state, sid, "turn-ok-tbl", valid_table, "block")
        self.assertIsNone(ok_tbl)
        self.assertTrue(json.loads(ledger.read_text(encoding="utf-8"))[0]["reported_to_user"])

        # 3b) 跨运行复用同名 S1：互换两次运行的 S1 数值 -> 必须拦截；如实对应 -> 放行
        sid_cross = "tok-truth-cross-run"
        self._write_ledger(sid_cross, [
            {
                "run_id": "run-cross-1", "reported_to_user": False, "subcommand": "batch",
                "receipt_file": str(self.root / "rc1.json"), "all_succeeded": True,
                "token_usage_summary": {"total_tokens": 100},
                "streams": [{"stream_id": "S1", "engine": "codex:m", "model": "m", "succeeded": True, "status": "ok", "token_usage": {"total_tokens": 100}}],
            },
            {
                "run_id": "run-cross-2", "reported_to_user": False, "subcommand": "batch",
                "receipt_file": str(self.root / "rc2.json"), "all_succeeded": True,
                "token_usage_summary": {"total_tokens": 200},
                "streams": [{"stream_id": "S1", "engine": "codex:m", "model": "m", "succeeded": True, "status": "ok", "token_usage": {"total_tokens": 200}}],
            },
        ])
        blk_cross = reply_repeat_guard._check_heavy_report_locked(
            {}, self.state, sid_cross, "turn-cross-bad",
            "rc1.json：S1 成功，Token 200\nrc2.json：S1 成功，Token 100\nToken 汇总：300", "block",
        )
        self.assertIsNotNone(blk_cross)
        ok_cross = reply_repeat_guard._check_heavy_report_locked(
            {}, self.state, sid_cross, "turn-cross-ok",
            "rc1.json：S1 成功，Token 100\nrc2.json：S1 成功，Token 200\nToken 汇总：300", "block",
        )
        self.assertIsNone(ok_cross)

        # 4) 未暴露整数 Token（unreported_by_cli）：虚报具体整数拦截，诚实说明放行
        sid_unrep = "tok-truth-unrep"
        self._write_ledger(sid_unrep, [{
            "run_id": "run-unrep", "reported_to_user": False, "subcommand": "batch",
            "receipt_file": str(self.root / "runrep.json"), "all_succeeded": False,
            "token_usage_summary": {"input_tokens": None, "output_tokens": None, "total_tokens": None},
            "streams": [{
                "stream_id": "S1", "engine": "codex:gpt-6.2-astra", "model": "gpt-6.2-astra",
                "succeeded": False, "status": "upstream_wave_failed",
                "token_usage": {"input_tokens": None, "output_tokens": None, "total_tokens": None, "usage_source": "unreported_by_cli"},
            }],
        }])
        blk_fab = reply_repeat_guard._check_heavy_report_locked(
            {}, self.state, sid_unrep, "turn-unrep-fab",
            "S1 失败（upstream_wave_failed）；Token 12345；回执 runrep.json。", "block",
        )
        self.assertIsNotNone(blk_fab)
        self.assertIn("未暴露", blk_fab["reason"])
        ok_unrep = reply_repeat_guard._check_heavy_report_locked(
            {}, self.state, sid_unrep, "turn-unrep",
            "S1 失败（upstream_wave_failed）；未暴露 Token 整数，无法统计；回执 runrep.json。", "block",
        )
        self.assertIsNone(ok_unrep)

        # 5) 直接断言 0fd56a3 输出退化检测函数存在且对异常空行失控生效（严禁 hasattr 静默跳过）
        degen = reply_repeat_guard.inspect_output_degeneration("正文已完成。\n" + ("\n" * 60) + "结束。")
        self.assertEqual(degen.get("blank_severity"), "extreme", f"预期检出连续空行退化: {degen}")
        self.assertGreaterEqual(int(degen.get("max_blank_nl", 0)), 60)


if __name__ == "__main__":
    unittest.main()

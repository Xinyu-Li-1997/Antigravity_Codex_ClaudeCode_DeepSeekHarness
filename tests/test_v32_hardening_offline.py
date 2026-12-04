# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""tests/test_v32_hardening_offline.py - v3.2+ 硬化批次专项离线回归测试（Batch 1–5）。"""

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
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS_DIR = REPO_ROOT / "template" / "user-guard" / "hooks"
HARNESS_SCRIPTS_DIR = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts"
HARNESS_SCRIPT = HARNESS_SCRIPTS_DIR / "cae_harness.py"

for _p in (str(HOOKS_DIR), str(HARNESS_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import handoff_gate  # noqa: E402
import reply_repeat_guard  # noqa: E402
import status_guard  # noqa: E402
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
HARNESS_OBS = importlib.import_module(f"{_HARNESS_PKG}.observability")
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
            "model_catalog": {
                "source": "codex_client_cache",
                "model_count": 2,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "freshness": "within_assessment_window",
            },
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

    def test_b4_verified_block_is_an_unsuccessful_delivery_in_stop_bill(self):
        sid = "blocked-bill"
        row = {"stream_id": "S1", "status": "blocked", "succeeded": False,
               "blockage": {"reason": "missing_premise"}, "token_usage": {"total_tokens": 12}}
        entry = {"run_id": "fixture-b4", "receipt_file": "block-fixture.json", "all_succeeded": False, "reported_to_user": False,
                 "subcommand": "batch", "token_usage_summary": {"total_tokens": 12}, "streams": [row]}
        self.assertIn("已阻断 / blocked / missing_premise", reply_repeat_guard._render_heavy_bill([entry]))
        for number, (words, accepted) in enumerate((("全部成功", False), ("没有被阻断", False), ("已阻断", True))):
            self._write_ledger(sid, [entry])
            reply = f"S1 {words}，Token 汇总 12，回执 block-fixture.json"
            answer = reply_repeat_guard._check_heavy_report_locked({}, self.state, sid, f"t-{number}", reply, "block")
            self.assertEqual(answer is None, accepted)
        entry["streams"].append({**row, "stream_id": "S2", "status": "timeout", "token_usage": {"total_tokens": 3}})
        entry["token_usage_summary"]["total_tokens"] = 15
        self._write_ledger(sid, [entry])
        wrong = "S1 已阻断 Token 12，S2 已阻断 Token 3，Token 汇总 15，回执 block-fixture.json"
        self.assertIsNotNone(reply_repeat_guard._check_heavy_report_locked({}, self.state, sid, "mixed", wrong, "block"))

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


class TestV32Batch2ObservabilityOffline(unittest.TestCase):
    """覆盖 Batch 2（四端通用旁路 trace、双时间戳心跳、进展看门狗、离线 status/trace/wait、可写粒度提示与防空转钩子）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="v32-b2-obs-")
        self.root = Path(self._tmp.name)
        self.ws = self.root / "ws"
        self.ws.mkdir(parents=True)
        (self.ws / "a.py").write_text("x = 1\n", encoding="utf-8")
        self.plan_dir = self.root / "plans"
        self.plan_dir.mkdir(parents=True)
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "CAE_HARNESS_DEPTH": "",
                "CAE_DISABLE_HEAVY_COMPLETIONS": "1",
                "CAE_DISABLE_OBSERVABILITY": "",
                "USER_GUARD_DISABLE_TICKET_GATE": "",
            },
            clear=False,
        )
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_b2_1_observability_submodule_independently_importable_and_facade_exports(self) -> None:
        code = (
            "import importlib, sys\n"
            f"sys.path.insert(0, {str(HARNESS_SCRIPTS_DIR)!r})\n"
            "mod = importlib.import_module('_harness.observability')\n"
            "assert hasattr(mod, 'RunObserver') and hasattr(mod, 'read_trace_page')\n"
            "print('OBS_IMPORT_OK')\n"
        )
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"独立导入失败: {proc.stderr}")
        self.assertIn("OBS_IMPORT_OK", proc.stdout)
        for sym in ("RunObserver", "normalize_stream_line", "read_live_run", "list_live_runs", "read_trace_page", "wait_for_run", "cmd_status", "cmd_trace", "cmd_wait"):
            self.assertTrue(hasattr(HARNESS, sym), f"门面 cae_harness 缺少导出符号: {sym}")

    def test_b2_2_normalize_four_clients_soft_denying_and_redaction(self) -> None:
        # Codex: init / reasoning / tool / usage / error
        ev_init = HARNESS_OBS.normalize_stream_line("codex", "stdout", '{"type":"thread.started","thread_id":"t1"}')
        self.assertEqual(ev_init["event_type"], "session_init")
        self.assertTrue(ev_init["is_progress"])

        private_address = ".".join(map(str, (192, 168, 10, 55)))
        ev_reason = HARNESS_OBS.normalize_stream_line("codex", "stdout", json.dumps({
            "type": "item.completed", "item": {"type": "reasoning", "text": f"checking {private_address}"},
        }))
        self.assertEqual(ev_reason["event_type"], "reasoning")
        self.assertTrue(ev_reason["is_progress"])
        self.assertNotIn(private_address, ev_reason["summary"])
        self.assertIn("<PRIVATE_IP>", ev_reason["summary"])

        # Claude: assistant content block with tool_use + error_max_turns
        ev_claude_tool = HARNESS_OBS.normalize_stream_line(
            "claude", "stdout",
            '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read"}]}}',
        )
        self.assertEqual(ev_claude_tool["event_type"], "tool_call")
        self.assertTrue(ev_claude_tool["is_progress"])

        ev_claude_err = HARNESS_OBS.normalize_stream_line("claude", "stdout", '{"type":"result","subtype":"error_max_turns"}')
        self.assertEqual(ev_claude_err["event_type"], "error")
        self.assertFalse(ev_claude_err["is_progress"])

        # AGY: AGY_ERROR + soft-denying warning (must NOT count as progress!)
        fixture_key = "-".join(("sk", "ant", "api03", "secretTokenValue1234567890"))
        ev_agy_err = HARNESS_OBS.normalize_stream_line("agy", "stderr", f"AGY_ERROR: model unavailable {fixture_key}")
        self.assertEqual(ev_agy_err["event_type"], "error")
        self.assertFalse(ev_agy_err["is_progress"])
        self.assertNotIn("secretTokenValue", ev_agy_err["summary"])

        ev_soft = HARNESS_OBS.normalize_stream_line("codex", "stderr", "Warning: soft-denying write outside sandbox")
        self.assertEqual(ev_soft["event_type"], "warning")
        self.assertEqual(ev_soft["warning_code"], "soft_denying")
        self.assertFalse(ev_soft["is_progress"], "soft-denying 严禁冒充实质进展")

        # DSH: plain text stdout = progress; stderr = heartbeat
        ev_dsh_out = HARNESS_OBS.normalize_stream_line("dsh", "stdout", "Analyzing convergence order...")
        self.assertTrue(ev_dsh_out["is_progress"])
        ev_dsh_err = HARNESS_OBS.normalize_stream_line("dsh", "stderr", "connected")
        self.assertFalse(ev_dsh_err["is_progress"])

        # verify_cmd: normal output = progress; soft-denying = warning non-progress
        ev_ver = HARNESS_OBS.normalize_stream_line("codex", "stdout", "Ran 12 tests in 0.4s", is_verify=True)
        self.assertEqual(ev_ver["event_type"], "verify_output")
        self.assertTrue(ev_ver["is_progress"])
        ev_ver_sd = HARNESS_OBS.normalize_stream_line("codex", "stderr", "soft-denying access", is_verify=True)
        self.assertFalse(ev_ver_sd["is_progress"])
        self.assertEqual(ev_ver_sd["warning_code"], "soft_denying")

    def test_b2_progress_decodes_protocol_fields_before_diagnostic_text(self) -> None:
        samples = (
            ("agy", {"step_update": {"step_type": "tool", "name": "read"}}, "tool_call"),
            ("claude", {"type": "stream_event", "event": {"type": "content_block_delta",
                         "delta": {"type": "text_delta", "text": "more output"}}}, "assistant"),
            ("dsh", {"role": "assistant", "content": "working"}, "assistant"),
            ("codex", {"type": "item.completed", "item": {"type": "agent_message",
                        "text": "The soft-denying warning was reproduced"}}, "assistant"),
        )
        for client, payload, expected in samples:
            with self.subTest(client=client):
                event = HARNESS_OBS.normalize_stream_line(client, "stdout", json.dumps(payload))
                self.assertEqual(event["event_type"], expected)
                self.assertTrue(event["is_progress"])
        retry = HARNESS_OBS.normalize_stream_line("codex", "stderr", "retrying", is_verify=True)
        self.assertFalse(retry["is_progress"])
        self.assertEqual(retry["warning_code"], "transient_retry")
        address = ".".join(map(str, (192, 168, 33, 5)))
        error = HARNESS_OBS.normalize_stream_line("claude", "stdout", json.dumps({
            "type": "result", "subtype": f"error {address}",
        }))
        self.assertNotIn(address, json.dumps(error))

    def test_b2_3_run_observer_dual_timestamps_throttle_and_nonblocking_drop(self) -> None:
        obs = HARNESS_OBS.RunObserver(
            "run_dual_ts", self.plan_dir, subcommand="batch",
            streams_meta=[{"stream_id": "S1", "engine": "codex:gpt-6.2-astra", "kind": "code", "readonly": False}],
            heartbeat_interval_sec=0.3,
        )
        try:
            live0 = HARNESS_OBS.read_live_run(self.plan_dir, "run_dual_ts")
            self.assertIsNotNone(live0)
            self.assertEqual(live0["status"], "running")
            self.assertEqual(live0["state_version"], 1)

            obs.mark_stream_started("S1", engine="codex:gpt-6.2-astra", kind="code", readonly=False, pid=4321)
            time.sleep(0.05)
            st_before = dict(obs._stream_states["S1"])
            prev_progress_ep = st_before["last_progress_epoch"]

            # soft-denying 仅推进 heartbeat 与告警计数，绝不推进 last_progress_epoch
            is_prog_sd = obs.on_process_line("S1", "codex", "stderr", "Warning: soft-denying tool call")
            self.assertFalse(is_prog_sd)
            st_after_sd = dict(obs._stream_states["S1"])
            self.assertEqual(st_after_sd["last_progress_epoch"], prev_progress_ep)
            self.assertGreaterEqual(st_after_sd["last_heartbeat_epoch"], prev_progress_ep)
            self.assertEqual(st_after_sd["soft_deny_count"], 1)
            self.assertIn("soft_denying", obs._warnings)

            # 实质进展事件推进 last_progress_epoch 并递增 state_version
            time.sleep(0.05)
            is_prog_ok = obs.on_process_line("S1", "codex", "stdout", '{"type":"item.completed","item":{"type":"reasoning","text":"done"}}')
            self.assertTrue(is_prog_ok)
            st_after_ok = dict(obs._stream_states["S1"])
            self.assertGreater(st_after_ok["last_progress_epoch"], prev_progress_ep)
            self.assertEqual(st_after_ok["progress_event_count"], 1)

            obs.mark_stream_finished("S1", "ok")
            obs.finish("ok")
        finally:
            obs.close()

        live_end = HARNESS_OBS.read_live_run(self.plan_dir, "run_dual_ts")
        self.assertEqual(live_end["status"], "ok")
        self.assertFalse(live_end["still_running"])
        self.assertEqual(live_end["streams"]["S1"]["soft_deny_count"], 1)
        self.assertIn("soft_denying", live_end["warnings"])

        # 队列满时非阻塞丢弃并记 dropped_events，绝不阻塞主管道线程
        obs_drop = HARNESS_OBS.RunObserver(
            "run_drop_test", self.plan_dir, subcommand="task",
            streams_meta=[{"stream_id": "S1", "engine": "codex:m", "kind": "review", "readonly": True}],
            enabled=True, queue_maxsize=16,
        )
        try:
            with mock.patch.object(obs_drop, "_enqueue", return_value=False):
                obs_drop.on_process_line("S1", "codex", "stdout", '{"type":"item.completed","item":{"type":"reasoning","text":"x"}}')
            self.assertEqual(obs_drop._stream_states["S1"]["dropped_events"], 1)
            self.assertIn("dropped_trace_events", obs_drop._warnings)
        finally:
            obs_drop.close()

    def test_b2_live_flushes_progress_after_quiet_interval(self) -> None:
        run_id = "run_quiet_progress"
        obs = HARNESS_OBS.RunObserver(run_id, self.plan_dir, heartbeat_interval_sec=0.8)
        try:
            self.assertTrue(obs.on_process_line(
                "S1", "codex", "stdout", '{"type":"item.completed","item":{"type":"agent_message","text":"done"}}',
            ))
            deadline = time.monotonic() + 3.0
            while True:
                live = HARNESS_OBS.read_live_run(self.plan_dir, run_id)
                stream = live["streams"].get("S1", {}) if live is not None else {}
                if stream.get("progress_event_count") == 1 or time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
            self.assertIsNotNone(live)
            self.assertEqual(live["status"], "running")
            self.assertEqual(stream.get("progress_event_count"), 1, "子进程静默后仍应发布最后一次进展")
        finally:
            obs.close()

    def test_b2_terminal_snapshot_follows_trace_drain(self) -> None:
        run_id = "run_drain_before_terminal"
        trace_file = self.plan_dir / "traces" / f"{run_id}_S1.jsonl"
        trace_started = threading.Event()
        release_trace = threading.Event()
        terminal_writes = []
        open_trace = HARNESS_OBS._open_append_no_link
        atomic_json = HARNESS_OBS._atomic_json

        def pause_first_append(path):
            if not trace_started.is_set():
                trace_started.set()
                if not release_trace.wait(5):
                    raise OSError("测试未释放轨迹写入")
            return open_trace(path)

        def record_terminal(path, doc):
            if doc["status"] == "ok":
                text = trace_file.read_text(encoding="utf-8") if trace_file.is_file() else ""
                messages = [json.loads(line)["summary"] for line in text.splitlines()]
                terminal_writes.append((threading.current_thread(), messages))
            return atomic_json(path, doc)

        queued = [f"event {index}" for index in range(16)]
        with (
            mock.patch.object(HARNESS_OBS, "_open_append_no_link", side_effect=pause_first_append),
            mock.patch.object(HARNESS_OBS, "_atomic_json", side_effect=record_terminal),
            HARNESS_OBS.RunObserver(run_id, self.plan_dir, queue_maxsize=16) as obs,
        ):
            try:
                obs.on_process_line("S1", "dsh", "stdout", "first")
                self.assertTrue(trace_started.wait(3))
                for message in queued:
                    obs.on_process_line("S1", "dsh", "stdout", message)
                obs.on_process_line("S1", "dsh", "stdout", "overflow")
                obs.finish("ok")
                obs.on_process_line("late", "dsh", "stdout", "event after finish")
                self.assertEqual(HARNESS_OBS.read_live_run(self.plan_dir, run_id)["status"], "running")
            finally:
                release_trace.set()

        self.assertEqual(terminal_writes, [(obs._writer_thread, ["first", *queued])])
        live = HARNESS_OBS.read_live_run(self.plan_dir, run_id)
        self.assertEqual(live["status"], "ok")
        self.assertEqual(set(live["streams"]), {"S1"})
        self.assertEqual(live["streams"]["S1"]["dropped_events"], 1)

    def test_b2_slow_close_keeps_terminal_publication_on_writer(self) -> None:
        append_started = threading.Event()
        release_append = threading.Event()
        open_trace = HARNESS_OBS._open_append_no_link

        def pause_append(path):
            append_started.set()
            if not release_append.wait(6):
                raise OSError("测试未释放轨迹写入")
            return open_trace(path)

        with (
            mock.patch.object(HARNESS_OBS, "_open_append_no_link", side_effect=pause_append),
            HARNESS_OBS.RunObserver("run_slow_close", self.plan_dir) as obs,
        ):
            try:
                obs.on_process_line("S1", "dsh", "stdout", "pending")
                self.assertTrue(append_started.wait(3))
                obs.finish("ok")
                obs.close()
                self.assertTrue(obs.metadata()["degraded"])
                live = HARNESS_OBS.read_live_run(self.plan_dir, obs.run_id)
                self.assertEqual(live["status"], "running")
            finally:
                release_append.set()

        live = HARNESS_OBS.read_live_run(self.plan_dir, obs.run_id)
        self.assertEqual(live["status"], "ok")
        self.assertIn("writer_close_timeout", live["warnings"])
        page = HARNESS_OBS.read_trace_page(self.plan_dir, obs.run_id, stream_id="S1")
        self.assertEqual([event["summary"] for event in page["events"]], ["pending"])

    def test_b2_trace_append_failure_keeps_live_and_later_events(self) -> None:
        with (
            mock.patch.object(
                HARNESS_OBS, "_open_append_no_link", wraps=HARNESS_OBS._open_append_no_link,
                side_effect=[OSError("轨迹追加失败"), mock.DEFAULT, mock.DEFAULT],
            ),
            HARNESS_OBS.RunObserver("run_trace_retry", self.plan_dir) as obs,
        ):
            obs.on_process_line("S1", "dsh", "stdout", "failed append")
            obs.on_process_line("S2", "dsh", "stdout", "other stream")
            obs.on_process_line("S1", "dsh", "stdout", "later event")
            obs.finish("ok")

        live = HARNESS_OBS.read_live_run(self.plan_dir, obs.run_id)
        self.assertEqual(live["status"], "ok")
        self.assertEqual(live["streams"]["S1"]["dropped_events"], 1)
        for stream_id, expected in (("S1", "later event"), ("S2", "other stream")):
            page = HARNESS_OBS.read_trace_page(self.plan_dir, obs.run_id, stream_id=stream_id)
            self.assertEqual([event["summary"] for event in page["events"]], [expected])

    def test_b2_live_retries_without_waiting_for_another_event(self) -> None:
        progress_written = threading.Event()
        failures = set()
        atomic_json = HARNESS_OBS._atomic_json

        def fail_first_write(path, doc):
            phase = doc["status"] if doc["streams"] else "initial"
            if phase not in failures:
                failures.add(phase)
                if phase == "running":
                    raise HARNESS.HarnessError("进展快照暂不可写")
                raise OSError(f"{phase} 快照暂不可写")
            atomic_json(path, doc)
            if phase == "running":
                progress_written.set()

        with (
            mock.patch.object(HARNESS_OBS, "_atomic_json", side_effect=fail_first_write),
            HARNESS_OBS.RunObserver("run_live_retry", self.plan_dir, heartbeat_interval_sec=0.05) as obs,
        ):
            obs.on_process_line("S1", "dsh", "stdout", "progress")
            self.assertTrue(progress_written.wait(3))
            live = HARNESS_OBS.read_live_run(self.plan_dir, obs.run_id)
            self.assertEqual(live["streams"]["S1"]["progress_event_count"], 1)
            obs.finish("ok")

        self.assertEqual(failures, {"initial", "running", "ok"})
        live = HARNESS_OBS.read_live_run(self.plan_dir, obs.run_id)
        self.assertEqual(live["status"], "ok")
        page = HARNESS_OBS.read_trace_page(self.plan_dir, obs.run_id, stream_id="S1")
        self.assertEqual([event["summary"] for event in page["events"]], ["progress"])

    def test_b2_4_run_process_progress_watchdog_vs_hard_ceiling(self) -> None:
        # 1) 持续产生实质进展的子进程：总耗时超过 stall_timeout_sec，仍正常完成（仅受硬上限约束）
        active_code = (
            "import json, time\n"
            "for i in range(6):\n"
            "    print(json.dumps({'type': 'item.completed', 'item': {'type': 'reasoning', 'text': f'step {i}'}}), flush=True)\n"
            "    time.sleep(0.14)\n"
        )
        prog_cb = lambda sn, ln: bool(HARNESS_OBS.normalize_stream_line("codex", sn, ln)["is_progress"]) if ln.strip() else False
        proc = HARNESS_ENGINES.run_process(
            [sys.executable, "-B", "-X", "utf8", "-c", active_code],
            self.ws, timeout_sec=5, check=True, on_line=prog_cb, stall_timeout_sec=0.45,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("step 5", proc.stdout)

        # 2) 静默假死子进程：在 stall_timeout_sec 处快速终止并回报 stall_no_progress
        silent_code = (
            "import json, time\n"
            "print(json.dumps({'type': 'thread.started'}), flush=True)\n"
            "time.sleep(6)\n"
        )
        t0 = time.monotonic()
        with self.assertRaises(HARNESS.HarnessError) as caught_silent:
            HARNESS_ENGINES.run_process(
                [sys.executable, "-B", "-X", "utf8", "-c", silent_code],
                self.ws, timeout_sec=6, check=True, on_line=prog_cb, stall_timeout_sec=0.45,
            )
        elapsed_silent = time.monotonic() - t0
        self.assertEqual(caught_silent.exception.status, "timeout")
        self.assertEqual(caught_silent.exception.details.get("timeout_kind"), "stall_no_progress")
        self.assertLess(elapsed_silent, 3.5, "静默停滞应在 stall_timeout_sec 后及时终止，而非拖满硬超时")

        # 3) 仅刷 soft-denying 告警的假活子进程：不得刷新 last_progress，必须在 stall_timeout_sec 处终止
        spam_code = (
            "import sys, time\n"
            "for _ in range(40):\n"
            "    print('Warning: soft-denying repeated probe', file=sys.stderr, flush=True)\n"
            "    time.sleep(0.12)\n"
        )
        t1 = time.monotonic()
        with self.assertRaises(HARNESS.HarnessError) as caught_spam:
            HARNESS_ENGINES.run_process(
                [sys.executable, "-B", "-X", "utf8", "-c", spam_code],
                self.ws, timeout_sec=6, check=True, on_line=prog_cb, stall_timeout_sec=0.45,
            )
        self.assertEqual(caught_spam.exception.status, "timeout")
        self.assertEqual(caught_spam.exception.details.get("timeout_kind"), "stall_no_progress")
        self.assertLess(time.monotonic() - t1, 3.5, "soft-denying 刷屏严禁欺骗进展看门狗")

    def test_b2_5_offline_cli_status_trace_pagination_and_wait_never_kills(self) -> None:
        run_id = "run_cli_obs_01"
        live_dir = self.plan_dir / "live"
        traces_dir = self.plan_dir / "traces"
        live_dir.mkdir(parents=True, exist_ok=True)
        traces_dir.mkdir(parents=True, exist_ok=True)

        live_doc = {
            "schema_version": 1, "run_id": run_id, "subcommand": "batch",
            "status": "running", "state_version": 3,
            "started_epoch": time.time() - 5.0,
            "last_heartbeat_epoch": time.time() - 0.5,
            "last_progress_epoch": time.time() - 1.0,
            "active_streams": 1, "completed_streams": 1, "total_streams": 2,
            "warnings": [],
            "streams": {
                "S1": {"stream_id": "S1", "status": "ok"},
                "S2": {"stream_id": "S2", "status": "running"},
            },
        }
        (live_dir / f"{run_id}.json").write_text(json.dumps(live_doc, ensure_ascii=False), encoding="utf-8")

        # 构造 > 80 KiB 轨迹以验证 64 KiB 单页上限、字节游标翻页、--types 过滤与尾部半行保护
        trace_file = traces_dir / f"{run_id}_S1.jsonl"
        written_events = []
        with trace_file.open("wb") as fh:
            for idx in range(220):
                ev = {
                    "ts": "2026-12-03T10:00:00+00:00",
                    "epoch": 1700000000.0 + idx,
                    "channel": "stdout",
                    "client": "codex",
                    "event_type": "warning" if idx % 10 == 0 else "reasoning",
                    "is_progress": idx % 10 != 0,
                    "summary": f"ev-{idx:03d}-" + ("a" * 380),
                }
                written_events.append(ev)
                fh.write((json.dumps(ev, separators=(",", ":")) + "\n").encode("utf-8"))
            # 追加半行未落盘换行 JSON
            fh.write(b'{"ts":"2026-12-03T10:05:00+00:00","event_type":"reasoning","summary":"half-line')

        # 1) trace 翻页：严格 <= 64 KiB 且完整读完 220 条，绝不吞掉尾部半行
        collected = []
        offset = 0
        pages = 0
        while pages < 10:
            page = HARNESS_OBS.read_trace_page(self.plan_dir, run_id, stream_id="S1", offset=offset, limit=500)
            self.assertEqual(page["status"], "ok")
            self.assertLessEqual(page["page_bytes"], HARNESS_OBS.TRACE_PAGE_MAX_BYTES)
            collected.extend(page["events"])
            pages += 1
            if page["next_offset"] == offset:
                break
            offset = page["next_offset"]
        self.assertGreaterEqual(pages, 2, "超过 64 KiB 的轨迹必须分多页返回")
        self.assertEqual(len(collected), 220, "分页读取必须精确还原全部完整行且不解析尾部半行")
        self.assertLess(offset, trace_file.stat().st_size, "游标必须停在尾部半行之前")

        # 2) --types 过滤 + CLI cmd_trace / cmd_status
        buf_tr = io.StringIO()
        with mock.patch("sys.stdout", buf_tr):
            HARNESS_OBS.cmd_trace(_parse_args(
                "trace", "--run-id", run_id, "--stream", "S1", "--types", "warning",
                "--plan-dir", str(self.plan_dir),
            ))
        tr_out = json.loads(buf_tr.getvalue())
        self.assertEqual(tr_out["status"], "ok")
        self.assertEqual(len(tr_out["events"]), 22)
        self.assertTrue(all(ev["event_type"] == "warning" for ev in tr_out["events"]))

        buf_st = io.StringIO()
        with mock.patch("sys.stdout", buf_st):
            HARNESS_OBS.cmd_status(_parse_args("status", "--run-id", run_id, "--plan-dir", str(self.plan_dir)))
        st_out = json.loads(buf_st.getvalue())
        self.assertEqual(st_out["status"], "ok")
        self.assertEqual(st_out["live"]["state_version"], 3)
        self.assertTrue(st_out["live"]["still_running"])

        buf_list = io.StringIO()
        with mock.patch("sys.stdout", buf_list):
            HARNESS_OBS.cmd_status(_parse_args("status", "--plan-dir", str(self.plan_dir)))
        list_out = json.loads(buf_list.getvalue())
        self.assertEqual(list_out["count"], 1)
        self.assertEqual(list_out["runs"][0]["run_id"], run_id)

        # 3) 超大单行（> 64 KiB）保护：单页字节仍受 64 KiB 上限约束
        big_trace = traces_dir / f"{run_id}_BIG.jsonl"
        big_trace.write_text(json.dumps({"event_type": "assistant", "summary": "Z" * (80 * 1024)}) + "\n", encoding="utf-8")
        big_page = HARNESS_OBS.read_trace_page(self.plan_dir, run_id, stream_id="BIG")
        self.assertLessEqual(big_page["page_bytes"], HARNESS_OBS.TRACE_PAGE_MAX_BYTES)
        self.assertTrue(big_page["events"][0].get("truncated"))

        # 4) wait --mode any 立即命中已完成的 S1
        res_any = HARNESS_OBS.wait_for_run(self.plan_dir, run_id, mode="any", timeout_sec=1.0, poll_interval=0.05)
        self.assertEqual(res_any["wait_outcome"], "stream_completed")
        self.assertEqual(res_any["completed_stream_ids"], ["S1"])
        self.assertFalse(res_any["killed_any_process"])

        # 5) wait --mode all 超时仅结束观察，绝不杀任务且不改运行态
        res_to = HARNESS_OBS.wait_for_run(self.plan_dir, run_id, mode="all", timeout_sec=0.15, poll_interval=0.05)
        self.assertEqual(res_to["wait_outcome"], "observation_timeout")
        self.assertTrue(res_to["timed_out"])
        self.assertTrue(res_to["still_running"])
        self.assertFalse(res_to["killed_any_process"])

        # 最后一条流已结束时，批次仍可能正在验收或落盘。
        finalizing_doc = dict(live_doc)
        finalizing_doc["streams"] = {
            "S1": {"stream_id": "S1", "status": "ok"},
            "S2": {"stream_id": "S2", "status": "ok"},
        }
        (live_dir / f"{run_id}.json").write_text(json.dumps(finalizing_doc, ensure_ascii=False), encoding="utf-8")
        res_finalizing = HARNESS_OBS.wait_for_run(self.plan_dir, run_id, mode="all", timeout_sec=0)
        self.assertEqual(res_finalizing["wait_outcome"], "observation_timeout")
        self.assertTrue(res_finalizing["still_running"])

        # 6) wait --mode all 随后台状态转为终态后立即返回 completed
        def _mark_done():
            time.sleep(0.12)
            done_doc = dict(live_doc)
            done_doc["status"] = "ok"
            done_doc["state_version"] = 4
            done_doc["streams"] = {"S1": {"stream_id": "S1", "status": "ok"}, "S2": {"stream_id": "S2", "status": "ok"}}
            (live_dir / f"{run_id}.json").write_text(json.dumps(done_doc, ensure_ascii=False), encoding="utf-8")

        t = threading.Thread(target=_mark_done, daemon=True)
        t.start()
        res_all = HARNESS_OBS.wait_for_run(self.plan_dir, run_id, mode="all", timeout_sec=2.0, poll_interval=0.05)
        t.join(timeout=2.0)
        self.assertEqual(res_all["wait_outcome"], "completed")
        self.assertFalse(res_all["still_running"])
        self.assertEqual(res_all["live"]["state_version"], 4)

    def test_b2_trace_compaction_enforces_byte_cap_for_all_fields(self) -> None:
        run_id = "run_wide_fields"
        folder = self.plan_dir / "traces"
        folder.mkdir()
        path = folder / f"{run_id}_S1.jsonl"
        event = {"event_type": "测" * 800, "ts": "x" * 2048, "summary": "末" * 250}
        path.write_text(json.dumps(event, ensure_ascii=False) + "\n", encoding="utf-8")
        page = HARNESS_OBS.read_trace_page(self.plan_dir, run_id, max_bytes=1024)
        self.assertTrue(page["events"][0]["truncated"])
        self.assertLessEqual(page["page_bytes"], 1024)
        self.assertEqual(page["next_offset"], path.stat().st_size)
        self.assertLessEqual(len(HARNESS_OBS._truncate_utf8("甲乙𠀀", 5).encode("utf-8")), 5)
        self.assertEqual(HARNESS_OBS._truncate_utf8("甲乙𠀀", 6), "甲...")

    def test_b2_trace_cursor_keeps_partial_record_when_file_grows(self) -> None:
        folder = self.plan_dir / "traces"
        folder.mkdir()
        path = folder / "run_append_S1.jsonl"
        head = b'{"event_type":"assistant","summary":"first"}\n'
        path.write_bytes(head + b'{"event_type":"assistant","summary":"sec')
        info = path.stat()
        old_fstat = os.fstat
        file_reads = 0

        def append_after_snapshot(fd):
            nonlocal file_reads
            opened = old_fstat(fd)
            if os.path.samestat(info, opened):
                file_reads += 1
                if file_reads == 2:
                    with path.open("ab") as stream:
                        stream.write(b'ond"}\n')
            return opened

        with mock.patch.object(HARNESS_OBS.os, "fstat", side_effect=append_after_snapshot):
            first = HARNESS_OBS.read_trace_page(self.plan_dir, "run_append")
        self.assertEqual(first["next_offset"], len(head))
        self.assertEqual([event["summary"] for event in first["events"]], ["first"])
        second = HARNESS_OBS.read_trace_page(self.plan_dir, "run_append", offset=first["next_offset"])
        self.assertEqual([event["summary"] for event in second["events"]], ["second"])
        self.assertTrue(second["eof"])

    def test_b2_observation_recovers_receipt_or_reports_stale_without_asserting_death(self) -> None:
        rid = "run_stale"
        live_dir = self.plan_dir / "live"
        live_dir.mkdir()
        now = time.time()
        live_dir.joinpath(rid + ".json").write_text(json.dumps({
            "run_id": rid, "status": "running", "state_version": 1, "observer_expires_epoch": now - 1,
        }), encoding="utf-8")
        stale = HARNESS_OBS.wait_for_run(self.plan_dir, rid, timeout_sec=0)
        self.assertEqual(stale["wait_outcome"], "stale")
        self.assertIsNone(stale["still_running"])
        self.assertFalse(stale["killed_any_process"])

        receipt = self.plan_dir / "receipts" / f"{rid}_receipt.json"
        receipt.parent.mkdir()
        receipt.write_text(json.dumps({"run_id": rid, "status": "ok"}), encoding="utf-8")
        finished = HARNESS_OBS.wait_for_run(self.plan_dir, rid, timeout_sec=0)
        self.assertEqual(finished["wait_outcome"], "completed")
        self.assertEqual(finished["live"]["receipt_file"], str(receipt))
        self.assertFalse(finished["live"]["observation_stale"])

    def test_b2_trace_rejects_same_inode_shared_with_another_path(self) -> None:
        folder = self.plan_dir / "traces"
        folder.mkdir()
        source = self.root / "fixture.jsonl"
        source.write_text('{"event_type":"assistant","summary":"fixture"}\n', encoding="utf-8")
        trace = folder / "run_linked_S1.jsonl"
        os.link(source, trace)
        self.assertEqual(HARNESS_OBS.read_trace_page(self.plan_dir, "run_linked")["status"], "not_found")
        with self.assertRaises(OSError):
            HARNESS_OBS._open_append_no_link(trace)

    def test_b2_watchdog_without_observer_has_the_same_progress_rule(self) -> None:
        seen = []

        def stalled(command, cwd, input_text, timeout, **kwargs):
            seen.append(kwargs["stall_timeout_sec"])
            on_line = kwargs["on_line"]
            self.assertFalse(on_line("stderr", "Warning: soft-denying read"))
            self.assertTrue(on_line("stdout", '{"type":"item.completed","item":{"type":"agent_message","text":"answer"}}'))
            raise HARNESS.HarnessError(
                "stall", "timeout", timeout_kind="stall_no_progress", timeout_sec=2,
                stall_timeout_sec=2, process_started=True, partial_stdout='{"type":"thread.started","thread_id":"fixture"}',
            )

        with mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=stalled), self.assertRaises(HARNESS.HarnessError) as caught:
            HARNESS_ENGINES.invoke_engine(
                "codex:gpt-6.2-sol", self.ws, "核对", _make_backends(), HARNESS.TASK_JSON_SCHEMA,
                timeout_sec=180, stall_timeout_sec=2,
            )
        self.assertEqual(seen, [2], "无进展超时不启动新一轮收尾调用")
        self.assertEqual(caught.exception.details["timeout_kind"], "stall_no_progress")
        self.assertEqual(caught.exception.details["timeout_sec"], 2)
        self.assertEqual(caught.exception.details["hard_timeout_sec"], 180)

    def test_b2_verification_watchdog_ignores_retry_output(self) -> None:
        with mock.patch.object(HARNESS_DISPATCH, "run_process") as process:
            HARNESS_DISPATCH._run_observed_verification(
                "verify", self.ws, timeout=10, env={}, observer=None,
                client="codex", stream_id="S1", stall_timeout=2,
            )
        self.assertEqual(process.call_args.kwargs["stall_timeout_sec"], 2)
        on_line = process.call_args.kwargs["on_line"]
        self.assertFalse(on_line("stderr", "retrying after transient error"))
        self.assertTrue(on_line("stdout", "Ran 15 tests"))

        script = "import time\nfor _ in range(16):\n print('retrying', flush=True)\n time.sleep(0.08)"
        with self.assertRaises(HARNESS.HarnessError) as caught:
            HARNESS_ENGINES.run_process(
                [sys.executable, "-B", "-X", "utf8", "-c", script], self.ws,
                timeout_sec=3, stall_timeout_sec=0.5,
            )
        self.assertEqual(caught.exception.details["timeout_kind"], "stall_no_progress")

    def test_b2_6_end_to_end_batch_live_trace_and_plan_writable_granularity_warning(self) -> None:
        be = _make_backends()
        # 1) plan 可写粒度软提示：单文件 > 128 KiB 触发 writable_granularity_warning，不阻断建票
        big_w = self.ws / "huge_code.py"
        big_w.write_text("# " + ("x" * 100) + "\n" * 1 + ("a = 1  # " + ("y" * 90) + "\n") * 1500, encoding="utf-8")
        self.assertGreater(big_w.stat().st_size, 128 * 1024)
        p_args = _parse_args("plan", "--target", str(self.ws), "--caller", "antigravity", "--tier", "high", "--stall-timeout", "180")
        s_big, _ = HARNESS_DISPATCH._resolve_plan_streams(
            p_args,
            [{
                "stream_id": "S1", "kind": "code", "engine": "codex:gpt-6.2-astra",
                "target": str(self.ws), "write_scope": ["huge_code.py"], "subtask": "改动超大文件",
            }],
            be,
        )
        self.assertTrue(s_big[0]["writable_granularity_warning"])
        self.assertEqual(s_big[0].get("stall_timeout"), 180)
        self.assertTrue(any("粒度偏大" in w for w in s_big[0]["capacity_warnings"]))

        s_small, _ = HARNESS_DISPATCH._resolve_plan_streams(
            p_args,
            [{
                "stream_id": "S1", "kind": "code", "engine": "codex:gpt-6.2-astra",
                "target": str(self.ws), "write_scope": ["a.py"], "subtask": "改动小文件",
            }],
            be,
        )
        self.assertFalse(s_small[0]["writable_granularity_warning"])

        # 2) 端到端 cmd_batch 自动写出 live/<run_id>.json 与 traces/<run_id>_S1.jsonl 并共用 run_id
        spec_file = self.root / "b2_spec.json"
        spec_file.write_text(json.dumps([{
            "stream_id": "S1", "kind": "review", "engine": "codex:gpt-6.2-astra",
            "target": str(self.ws), "files": ["a.py"], "subtask": "只读复核",
        }]), encoding="utf-8")

        def fake_inv(spec, exec_root, prompt, backends, schema, readonly, timeout, *a, **kw):
            obs = kw.get("observer")
            if obs is not None:
                obs.mark_stream_started(kw.get("stream_id", "S1"), engine=spec, kind="review", readonly=True)
                obs.on_process_line(kw.get("stream_id", "S1"), "codex", "stdout", '{"type":"item.completed","item":{"type":"reasoning","text":"audited a.py"}}')
            return dict(_TASK_OK)

        explicit_receipt = self.root / "batch_result.json"
        atomic_json = HARNESS_OBS._atomic_json
        terminal_receipts = []

        def record_publication(path, snapshot):
            if snapshot["status"] == "ok":
                recorded = json.loads(explicit_receipt.read_text(encoding="utf-8")) if explicit_receipt.is_file() else {}
                terminal_receipts.append(recorded.get("run_id"))
            return atomic_json(path, snapshot)

        buf = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=fake_inv), \
             mock.patch.object(HARNESS_OBS, "_atomic_json", side_effect=record_publication), \
             mock.patch("sys.stdout", buf):
            HARNESS_DISPATCH.cmd_batch(_parse_args(
                "batch", "--spec-file", str(spec_file), "--caller", "antigravity",
                "--plan-dir", str(self.plan_dir), "--stall-timeout", "120", "--output", str(explicit_receipt),
            ))
        out = json.loads(buf.getvalue())
        self.assertEqual(out["status"], "ok")
        rid = out["run_id"]
        self.assertTrue(rid)
        self.assertIn("observability", out)
        live = HARNESS_OBS.read_live_run(self.plan_dir, rid)
        self.assertIsNotNone(live)
        self.assertEqual(live["status"], "ok")
        self.assertEqual(terminal_receipts, [rid], "终态发布时显式回执必须已存在并关联同一运行")
        self.assertEqual(live["receipt_file"], str(explicit_receipt))
        self.assertTrue(live["receipt_exists"])
        self.assertEqual(live["streams"]["S1"]["status"], "ok")
        page = HARNESS_OBS.read_trace_page(self.plan_dir, rid, stream_id="S1")
        self.assertEqual(page["status"], "ok")
        self.assertTrue(any(ev["event_type"] == "reasoning" for ev in page["events"]))

        # 3) 当 --plan-dir 位于目标工作区内部时，RunObserver 必须自动停写以免污染目标快照并触发误报 scope_violation
        nested_plan = self.ws / ".nested_plans"
        buf_nested = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_DISPATCH, "invoke_engine", side_effect=fake_inv), \
             mock.patch("sys.stdout", buf_nested):
            HARNESS_DISPATCH.cmd_batch(_parse_args(
                "batch", "--spec-file", str(spec_file), "--caller", "antigravity",
                "--plan-dir", str(nested_plan),
            ))
        out_nested = json.loads(buf_nested.getvalue())
        self.assertEqual(out_nested["status"], "ok")
        self.assertEqual(out_nested["streams"][0]["scope_violations"], [])
        self.assertFalse(nested_plan.exists(), "plan_dir 位于目标目录内部时不得向目标目录写 live/traces")

    def test_b2_batch_preflight_error_closes_allocated_run(self) -> None:
        spec_file = self.root / "failing_batch.json"
        spec_file.write_text(json.dumps([{
            "stream_id": "S1", "kind": "review", "engine": "codex:gpt-6.2-astra",
            "target": str(self.ws), "files": ["a.py"], "subtask": "核对",
        }]), encoding="utf-8")
        args = _parse_args("batch", "--spec-file", str(spec_file), "--plan-dir", str(self.plan_dir))
        with (
            mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=_make_backends()),
            mock.patch.object(HARNESS_DISPATCH, "capture_reconcile_baseline", side_effect=OSError("baseline unavailable")),
            mock.patch.object(HARNESS_DISPATCH, "invoke_engine") as invoke,
            self.assertRaises(OSError),
        ):
            HARNESS_DISPATCH.cmd_batch(args)
        invoke.assert_not_called()
        self.assertEqual(HARNESS_OBS.read_live_run(self.plan_dir, args._run_id)["status"], "failed")

    def test_b2_observation_guard_commits_only_allowed_compound_queries(self) -> None:
        state_dir, logs_dir = self.root / "status_state", self.root / "status_logs"
        state_dir.mkdir()
        logs_dir.mkdir()
        plan = self.root / "active_plan"
        folder = plan / "live"
        folder.mkdir(parents=True)
        for rid in ("new", "old"):
            (folder / f"{rid}.json").write_text(json.dumps({
                "run_id": rid, "status": "running", "state_version": 1,
                "streams": {"S1": {"status": "ok"}, "S2": {"status": "running"}},
            }), encoding="utf-8")
        head = f'python -B -X utf8 "{HARNESS_SCRIPT}"'

        def decision(query, client="codex"):
            return status_guard._check_harness_obs_polling_locked(
                query, f"{client}-compound", str(self.ws), state_dir, logs_dir, client=client,
            )[0]

        old = head + " status --run-id old"
        new = head + " status --run-id new"
        with mock.patch.dict(os.environ, {"CAE_PLAN_STATE_DIR": str(plan)}):
            for client in ("antigravity", "claude", "codex"):
                with self.subTest(client=client):
                    self.assertIsNone(decision(old, client))
                    self.assertEqual(decision(f"{new} && {old}", client)[0], "deny")
                    self.assertIsNone(decision(new, client))
                    wait = head + " wait --run-id old --mode any"
                    self.assertIsNone(decision(wait, client))
                    self.assertEqual(decision(wait, client)[0], "deny")
            old_live = folder / "old.json"
            old_live.write_text(json.dumps({"run_id": "old", "status": "running", "state_version": 2}), encoding="utf-8")
            self.assertIsNone(decision(old))

    def test_b2_7_handoff_gate_and_status_guard_anti_spin_polling_across_clients(self) -> None:
        # 1) handoff_gate 分类：纯只读查询归 readonly_inspect，带 --output 归 mutating_other
        for sub in ("status", "trace --run-id r1", "wait --run-id r1 --timeout 5"):
            cmd = f"python -B -X utf8 {HARNESS_SCRIPT} {sub}"
            self.assertEqual(handoff_gate._classify_run_command(cmd), "readonly_inspect", f"应放行只读子命令: {sub}")
        self.assertEqual(
            handoff_gate._classify_run_command(f"python {HARNESS_SCRIPT} status --output out.json"),
            "mutating_other",
        )
        for subcommand, run_args in (("status", ()), ("trace", ("--run-id", "r1")), ("wait", ("--run-id", "r1"))):
            with self.subTest(subcommand=subcommand):
                cmd = f'python "{HARNESS_SCRIPT}" {subcommand} {" ".join(run_args)} --out=out.json'
                self.assertEqual(handoff_gate._classify_run_command(cmd), "mutating_other")
                with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                    _parse_args(subcommand, *run_args, "--out=out.json")
        self.assertEqual(status_guard._HARNESS_TERMINAL_LIVE_STATUSES, HARNESS_OBS.TERMINAL_LIVE_STATUSES)

        # 2) status_guard 在 Antigravity / Claude / Codex 下放行常规离线查询（零重票）并按 (run_id, cursor, state_version) 防空转
        state_dir = self.root / "guard_state"
        logs_dir = self.root / "guard_logs"
        state_dir.mkdir(parents=True)
        logs_dir.mkdir(parents=True)
        obs_plan = state_dir / "dispatch_plans"
        live_dir = obs_plan / "live"
        traces_dir = obs_plan / "traces"
        live_dir.mkdir(parents=True)
        traces_dir.mkdir(parents=True)
        rid = "run_guard_01"
        live_file = live_dir / f"{rid}.json"
        trace_file = traces_dir / f"{rid}_S1.jsonl"
        live_file.write_text(json.dumps({"run_id": rid, "status": "running", "state_version": 1}), encoding="utf-8")
        trace_file.write_text('{"event_type":"reasoning","summary":"line1"}\n', encoding="utf-8")

        status_cmd = f"python -B -X utf8 {HARNESS_SCRIPT} status --run-id {rid} --plan-dir {obs_plan}"
        trace_cmd_0 = f"python -B -X utf8 {HARNESS_SCRIPT} trace --run-id {rid} --stream S1 --offset 0 --plan-dir {obs_plan}"
        trace_cmd_next = f"python -B -X utf8 {HARNESS_SCRIPT} trace --run-id {rid} --stream S1 --offset 44 --plan-dir {obs_plan}"
        wait_cmd = f"python -B -X utf8 {HARNESS_SCRIPT} wait --run-id {rid} --timeout 2 --plan-dir {obs_plan}"

        # 确认 _screen_dispatch 对 status/trace/wait 不要求重负载票据
        for cmd in (status_cmd, trace_cmd_0, wait_cmd):
            dec, tickets = status_guard._screen_dispatch({"cwd": str(self.ws)}, "run_command", {"CommandLine": cmd}, cmd)
            self.assertIsNone(dec)
            self.assertEqual(tickets, [], f"离线查询不应触发重负载票据: {cmd}")

        # Antigravity (run_command) 完整验证
        sid_agy = "agy-obs-guard-01"
        r1 = status_guard._check_polling_locked("run_command", {"CommandLine": status_cmd}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(r1["decision"], "allow")
        r2 = status_guard._check_polling_locked("run_command", {"CommandLine": status_cmd}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(r2["decision"], "deny", "state_version 未变时连续 status 必须被防空转拦截")
        # state_version 推进后立即放行
        live_file.write_text(json.dumps({"run_id": rid, "status": "running", "state_version": 2}), encoding="utf-8")
        r3 = status_guard._check_polling_locked("run_command", {"CommandLine": status_cmd}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(r3["decision"], "allow")

        # trace 游标防空转：同 offset+sv+size 拦截，推进 offset 或文件增量后立即放行
        t1 = status_guard._check_polling_locked("run_command", {"CommandLine": trace_cmd_0}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(t1["decision"], "allow")
        t2 = status_guard._check_polling_locked("run_command", {"CommandLine": trace_cmd_0}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(t2["decision"], "deny")
        t3 = status_guard._check_polling_locked("run_command", {"CommandLine": trace_cmd_next}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(t3["decision"], "allow")
        t4 = status_guard._check_polling_locked("run_command", {"CommandLine": trace_cmd_next}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(t4["decision"], "deny")
        with trace_file.open("a", encoding="utf-8") as fh:
            fh.write('{"event_type":"reasoning","summary":"line2"}\n')
        t5 = status_guard._check_polling_locked("run_command", {"CommandLine": trace_cmd_next}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(t5["decision"], "allow")

        # wait 在 running 期允许重复等待；进入终态后禁止无意义空转
        w1 = status_guard._check_polling_locked("run_command", {"CommandLine": wait_cmd}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        w2 = status_guard._check_polling_locked("run_command", {"CommandLine": wait_cmd}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(w1["decision"], "allow")
        self.assertEqual(w2["decision"], "allow")
        live_file.write_text(json.dumps({"run_id": rid, "status": "ok", "state_version": 3}), encoding="utf-8")
        w3 = status_guard._check_polling_locked("run_command", {"CommandLine": wait_cmd}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        w4 = status_guard._check_polling_locked("run_command", {"CommandLine": wait_cmd}, sid_agy, str(self.ws), [str(self.ws)], None, state_dir, logs_dir)
        self.assertEqual(w3["decision"], "allow")
        self.assertEqual(w4["decision"], "deny")

        # Claude (Bash) 与 Codex (exec_command) 同口径生效
        for cli_name, tool_nm, arg_key in (("claude", "Bash", "command"), ("codex", "exec_command", "cmd")):
            sid_cli = f"{cli_name}-obs-guard-01"
            c1 = status_guard._claude_check_polling(tool_nm, {arg_key: status_cmd}, sid_cli, str(self.ws), state_dir, logs_dir, client=cli_name)
            self.assertEqual(c1, {}, f"{cli_name} 首次 status 应放行")
            c2 = status_guard._claude_check_polling(tool_nm, {arg_key: status_cmd}, sid_cli, str(self.ws), state_dir, logs_dir, client=cli_name)
            self.assertEqual(c2.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", f"{cli_name} 重复无进展 status 应拦截")


class TestV32Batch3GateContinuationOffline(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="v32-b3-gate-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = self.root / "work"
        self.ws.mkdir()
        (self.ws / "a.py").write_text("x = 1\n", encoding="utf-8")
        self.plans = self.root / "plans"
        self.backends = _make_backends()
        for name, info in self.backends.items():
            info["config_home"] = str(self.root / name)
        env = mock.patch.dict(os.environ, {"CAE_HARNESS_DEPTH": "", "CAE_DISABLE_HEAVY_COMPLETIONS": "1",
                                         "CAE_DISABLE_OBSERVABILITY": "1"})
        env.start()
        self.addCleanup(env.stop)

    @staticmethod
    def _rollout_event(input_tokens, cached_tokens, output_tokens, *, increment=None):
        usage = {"input_tokens": input_tokens, "cached_input_tokens": cached_tokens, "output_tokens": output_tokens}
        info = {"total_token_usage": usage}
        if increment is not None:
            info["last_token_usage"] = dict(zip(usage, increment))
        return {"type": "event_msg", "payload": {"type": "token_count", "info": info}}

    def _dispatch_codex(self, mode, rounds, *, lose_archive=False, reset_usage=False, wrong_identity=False):
        ref = self.root / "reference.bin"
        ref.write_bytes(b"reference\0fixture")
        engine = "codex:gpt-6.2-sol"
        verify_cmd = "verify-fixture"
        launches, checks = [], []
        totals = {}
        mirror_root = None

        def run(argv, cwd, prompt=None, timeout_sec=None, *, env=None, **_):
            nonlocal mirror_root
            if argv == verify_cmd:
                checks.append(Path(cwd))
                if lose_archive and len(checks) == 1:
                    archive = next((self.plans / "headless_sessions" / "codex").glob("*/sessions/rollout-*.jsonl"))
                    archive.unlink()
                return subprocess.CompletedProcess(argv, int(len(checks) < rounds), "verification fixture", "")
            number = len(launches) + 1
            warm = "resume" in argv
            sid = argv[argv.index("resume") + 1] if warm else f"fixture-session-{number}"
            log = Path(env["CODEX_HOME"]) / "sessions" / f"rollout-{sid}.jsonl"
            old = totals.get(sid, (0, 0, 0))
            increment = (min(number, 3) * 10, min(number, 3) * 2, min(number, 3) * 3)
            if warm:
                self.assertTrue(log.is_file())
                self.assertNotIn("--add-dir", argv)
                self.assertTrue(next(mirror_root.glob("reference.bin")).is_file())
                self.assertIn(str(mirror_root), prompt)
            else:
                self.assertIn("--add-dir", argv)
                mirror_root = Path(argv[argv.index("--add-dir") + 1])
                self.assertEqual((mirror_root / "reference.bin").read_bytes(), ref.read_bytes())
                log.parent.mkdir(parents=True)
                log.write_text(json.dumps({"type": "session_meta", "payload": {"id": sid}}) + "\n", encoding="utf-8")
            launches.append((Path(cwd), sid, warm, mirror_root))
            totals[sid] = tuple(a + b for a, b in zip(old, increment))
            with log.open("a", encoding="utf-8", newline="\n") as stream:
                if reset_usage and warm:
                    # New meter is bigger than the old one but did not adopt it.
                    stream.write(json.dumps(self._rollout_event(35, 8, 11, increment=(35, 8, 11))) + "\n")
                else:
                    stream.write(json.dumps(self._rollout_event(*totals[sid], increment=increment)) + "\n")
            Path(argv[argv.index("-o") + 1]).write_text(json.dumps(_TASK_OK), encoding="utf-8")
            (Path(cwd) / "a.py").write_text(f"x = {number + 1}\n", encoding="utf-8")
            output = [{"type": "thread.started", "thread_id": "other-session" if wrong_identity and warm else sid}]
            if not warm or number == 3:
                output.append({
                    "type": "turn.completed",
                    "usage": dict(zip(("input_tokens", "cached_input_tokens", "output_tokens"), increment)),
                })
            return subprocess.CompletedProcess(argv, 0, "\n".join(map(json.dumps, output)), "")

        common = ("--caller", "codex", "--plan-dir", str(self.plans))
        if mode == "gate":
            argv = ("gate", *common, "--worker", engine, "--target", str(self.ws), "--task", "fix a.py",
                    "--tier", "high", "--isolation", "no_skills", "--max-rounds", str(rounds),
                    "--verify-cmd", verify_cmd, "--write-scope", "a.py", "--ref-files", str(ref))
            entry = HARNESS_DISPATCH.cmd_gate
        else:
            spec = self.root / "batch.json"
            spec.write_text(json.dumps([{
                "kind": "gate", "engine": engine, "target": str(self.ws), "subtask": "fix a.py",
                "tier": "high", "isolation": "no_skills", "max_rounds": rounds, "timeout": 60,
                "verify_cmd": verify_cmd, "write_scope": ["a.py"], "ref_files": [str(ref)],
            }]), encoding="utf-8")
            argv = ("batch", *common, "--spec-file", str(spec))
            entry = HARNESS_DISPATCH.cmd_batch
        buf = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, "_args_backends", return_value=self.backends), \
             mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_WORKTREE, "should_use_isolated_worktree", return_value=(True, "temp_copy")), \
             mock.patch.object(HARNESS_DISPATCH, "run_process", side_effect=run), \
             mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=run), mock.patch("sys.stdout", buf):
            entry(_parse_args(*argv))
        output = json.loads(buf.getvalue())
        result = output if mode == "gate" else output["streams"][0]
        history = result["history" if mode == "gate" else "round_history"]
        self.assertTrue(all(cwd == launches[0][0] for cwd in checks))
        self.assertTrue(all(cwd == launches[0][0] and cwd != self.ws for cwd, *_ in launches))
        self.assertTrue(all(not mirror.exists() for *_, mirror in launches))
        return output, result, history, launches, checks

    def test_gate_same_archive_two_warm_rounds_and_token_deltas(self) -> None:
        output, result, history, launches, _ = self._dispatch_codex("gate", 4)
        self.assertTrue(result["gate_passed"], result)
        self.assertEqual([warm for _, _, warm, _ in launches], [False, True, True, False])
        self.assertEqual([entry["invocation"]["session_start"] for entry in history], ["cold", "warm", "warm", "cold"])
        stores = [entry["invocation"]["session_store_id"] for entry in history]
        self.assertEqual(stores[:3], [stores[0]] * 3)
        self.assertNotEqual(stores[0], stores[3])
        self.assertEqual(history[3]["invocation"]["resume_skip_reason"], "automatic_resume_limit")
        self.assertEqual([entry["token_usage"]["total_tokens"] for entry in history], [13, 26, 39, 39])
        self.assertEqual(output["token_usage_summary"]["total_tokens"], 117)
        self.assertTrue(result["isolated_worktree_committed"])
        self.assertEqual((self.ws / "a.py").read_text(encoding="utf-8"), "x = 5\n")

    def test_batch_same_session_and_needed_cold_fallback(self) -> None:
        for lose_archive in (False, True):
            with self.subTest(lose_archive=lose_archive):
                self.plans = self.root / f"plans-{lose_archive}"
                output, result, history, launches, checks = self._dispatch_codex("batch", 2, lose_archive=lose_archive)
                self.assertEqual(result["status"], "ok", result)
                self.assertEqual(len(checks), 2)
                self.assertEqual([warm for _, _, warm, _ in launches], [False, not lose_archive])
                self.assertEqual(output["token_usage_summary"]["total_tokens"], 39)
                self.assertEqual(result["invocation"]["token_usage"]["reported_rounds"], 2)
                second = history[1]["invocation"]
                if lose_archive:
                    self.assertEqual(second["resume_fallback_reason"], "session_history_missing_or_invalid")
                    self.assertNotEqual(second["session_store_id"], history[0]["invocation"]["session_store_id"])
                else:
                    self.assertEqual(second["provider_session_id"], history[0]["provider_session_id"])

    def test_resumed_meter_reset_is_unknown_and_identity_mismatch_stops(self) -> None:
        output, result, history, _, _ = self._dispatch_codex("batch", 2, reset_usage=True)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(history[1]["token_usage"]["usage_source"], "unreported_by_cli")
        self.assertEqual(result["invocation"]["token_usage"]["unreported_rounds"], 1)
        self.assertEqual(output["token_usage_summary"]["total_tokens"], 13)
        self.plans = self.root / "other-plans"
        (self.ws / "a.py").write_text("x = 1\n", encoding="utf-8")
        _, result, history, launches, checks = self._dispatch_codex("gate", 2, wrong_identity=True)
        self.assertEqual(result["status"], "session_not_resumable")
        self.assertEqual(history[1]["resume_blocked_reason"], "session_identity_unconfirmed")
        self.assertEqual(len(launches), 2)
        self.assertEqual(len(checks), 1)
        self.assertFalse(result["isolated_worktree_committed"])
        self.assertEqual((self.ws / "a.py").read_text(encoding="utf-8"), "x = 1\n")

    def test_round_policy_requires_completed_verification_scope_and_unchanged_profile(self) -> None:
        previous = {"status": "verification_failed", "verification_executed": True, "verify_exit_code": 1,
                    "scope_verified": True, "scope_violations": [], "invocation": {
                        "persist_session": True, "resumable": True, "invocation_started": True,
                        "provider_session_id": "fixture-id", "session_store_id": "store-id",
                    }}
        cases = [({}, {}, None), ({"verification_executed": False}, {}, "verification_failure_unconfirmed"),
                 ({"verify_exit_code": 127}, {}, "verification_failure_unconfirmed"),
                 ({"scope_verified": False}, {}, "isolated_scope_unconfirmed"),
                 ({"scope_violations": ["a.py"]}, {}, "isolated_scope_unconfirmed"),
                 ({}, {"isolated": False}, "isolated_scope_unconfirmed"),
                 ({}, {"variant_changed": True}, "execution_variant_changed"),
                 ({}, {"ephemeral": True}, "session_persistence_disabled")]
        for prior, options, skip in cases:
            with self.subTest(skip=skip):
                worker, invocation = mock.Mock(), {}
                kwargs = {"round_number": 2, "isolated": True, **options}
                HARNESS_DISPATCH._invoke_gate_round(worker, previous={**previous, **prior}, receipt=invocation, **kwargs)
                self.assertEqual(worker.call_count, 1)
                self.assertEqual(invocation.get("resume_skip_reason"), skip)
                self.assertEqual(worker.call_args.kwargs.get("resume"), previous["invocation"] if skip is None else None)

    def test_active_agy_session_is_rejected_at_engine_entry(self) -> None:
        resume = {"provider_session_id": "fixture-id", "timeout_salvage": {
            "resumable": True, "resume_blocked_reason": "agy_background_turn_in_progress",
        }}
        with mock.patch.object(HARNESS_ENGINES, "run_process") as process:
            with self.assertRaises(HARNESS.HarnessError) as caught:
                HARNESS_ENGINES.invoke_engine("agy:default", self.ws, "reply", self.backends,
                                              HARNESS.TASK_JSON_SCHEMA, resume=resume)
        self.assertEqual(caught.exception.status, "session_not_resumable")
        self.assertEqual(caught.exception.details["resume_blocked_reason"], "agy_background_turn_in_progress")
        process.assert_not_called()

    def test_explicit_files_and_discovery_paths_stay_outside_write_scope(self) -> None:
        tests = self.ws / "tests"
        tests.mkdir()
        (tests / "test_flux.py").write_text("assert True\n", encoding="utf-8")
        (tests / "test spaces.py").write_text("assert True\n", encoding="utf-8")
        (self.ws / "kinetics.toml").write_text("rtol = 1e-6\n", encoding="utf-8")
        cases = [
            ("python -m pytest tests/test_flux.py::test_flux", ["tests/*.py"]),
            ('pytest "tests/test spaces.py"', ["tests/**"]),
            ("python -m unittest tests.test_flux.TestFlux", ["tests/test_flux.py"]),
            ("python -m unittest discover -s tests", ["tests/test_flux.py"]),
            ("verify-fixture --tolerance-file=kinetics.toml", ["kinetics.toml"]),
            ("cd tests && pytest test_flux.py", ["tests/test_flux.py"]),
        ]
        for command, scope in cases:
            with self.subTest(command=command):
                worker, verify = mock.Mock(), mock.Mock()
                with self.assertRaises(HARNESS.HarnessError) as caught:
                    HARNESS_DISPATCH.run_physics_gate_loop(self.ws, "fix", command, worker, verify, write_scope=scope)
                self.assertEqual(caught.exception.status, "scope_violation")
                self.assertTrue(caught.exception.details["preflight_blocked"])
                self.assertTrue(caught.exception.details["verification_protected_paths"])
                worker.assert_not_called()
                verify.assert_not_called()
        for command in ("python -m py_compile a.py", "pytest tests/test_flux.py"):
            worker = mock.Mock(return_value="done")
            result = HARNESS_DISPATCH.run_physics_gate_loop(
                self.ws, "fix", command, worker, mock.Mock(return_value=(0, "")), write_scope=["a.py"],
            )
            self.assertTrue(result["gate_passed"])
            worker.assert_called_once()

    def test_dsh_add_dir_and_exact_persisted_session_required(self) -> None:
        home = self.root / "dsh"
        info = {**self.backends["codex"], "binary": "dsh", "family": "dsh", "config_home": str(home),
                "llm_configured": True, "llm_source": "api_key", "dsh_provider": "deepseek-official",
                "model": "deepseek-v4-pro", "models": [{"slug": "deepseek-v4-pro"}]}
        be = {**self.backends, "dsh": info}
        ref = self.root / "reference.md"
        ref.write_text("reference fixture", encoding="utf-8")
        log = home / "headless-sessions" / "workspace" / "session-fixture" / "session.v4.jsonl"
        receipt = {}
        commands = []

        def run(argv, cwd, *_args, **_kwargs):
            mirror = Path(argv[argv.index("--add-dir") + 1])
            self.assertEqual((mirror / ref.name).read_bytes(), ref.read_bytes())
            commands.append(list(argv))
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(json.dumps({"type": "session", "id": "session-fixture", "cwd": str(cwd)}) + "\n",
                           encoding="utf-8")
            output = [
                {"type": "session", "sessionId": "session-fixture"},
                {"type": "status", "phase": "step_end", "turn": len(commands), "step": 1,
                 "usage": {"inputTokens": 7, "cacheReadTokens": 4, "outputTokens": 2, "totalTokens": 13}},
                {"type": "final", "sessionId": "session-fixture", "reason": {"kind": "completed"}, "text": json.dumps(_TASK_OK)},
            ]
            return subprocess.CompletedProcess(argv, 0, "\n".join(map(json.dumps, output)), "")

        params = {"readonly": False, "plan_dir": self.plans, "ref_files": [str(ref)]}
        with mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_ENGINES, "_dsh_supports_cli_permission_flags", return_value=True), \
             mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=run) as process:
            HARNESS_ENGINES.invoke_engine("dsh:default", self.ws, "edit", be, HARNESS.TASK_JSON_SCHEMA,
                                          receipt=receipt, **params)
            self.assertTrue(receipt["resumable"], receipt)
            followup = {}
            HARNESS_ENGINES.invoke_engine("dsh:default", self.ws, "repair", be, HARNESS.TASK_JSON_SCHEMA,
                                          resume=receipt, receipt=followup, **params)
            self.assertEqual(commands[1][commands[1].index("--session-id") + 1], "session-fixture")
            self.assertEqual(followup["token_usage"]["total_tokens"], 13)
            for header in ({"id": "another-session", "cwd": str(self.ws)}, {"id": "session-fixture", "cwd": str(self.root)}):
                log.write_text(json.dumps({"type": "session", **header}) + "\n", encoding="utf-8")
                with self.assertRaises(HARNESS.HarnessError) as caught:
                    HARNESS_ENGINES.invoke_engine("dsh:default", self.ws, "repair", be, HARNESS.TASK_JSON_SCHEMA,
                                                  resume=receipt, **params)
                self.assertEqual(caught.exception.details["resume_blocked_reason"], "session_history_missing_or_invalid")
            self.assertEqual(process.call_count, 2)

    def test_claude_summary_and_dsh_step_reports_are_not_double_counted(self) -> None:
        usage = {"input_tokens": 5, "cache_read_input_tokens": 7, "output_tokens": 3}
        accumulated = {"fixture": {"inputTokens": 50, "cacheReadInputTokens": 70, "outputTokens": 30}}
        summary = {"type": "result", "modelUsage": accumulated, "usage": usage}
        self.assertIsNone(HARNESS_ENGINES.extract_cli_token_usage("claude", json.dumps(summary), resumed=True)["total_tokens"])
        increments = {"fixture": {"inputTokens": 5, "cacheReadInputTokens": 7, "outputTokens": 3}}
        result = {**summary, "model_usage_since_last_result": increments}
        rows = [dict(result, result_index=i) for i in (0, 1)]
        stream = "\n".join(map(json.dumps, rows + rows))
        self.assertEqual(HARNESS_ENGINES.extract_cli_token_usage("claude", stream, resumed=True)["total_tokens"], 30)
        self.assertIsNone(HARNESS_ENGINES.extract_cli_token_usage("claude", json.dumps(rows[1]),
                                                                 resumed=True)["total_tokens"])
        steps = [
            {"type": "status", "phase": "step_end", "turn": 2, "step": i,
             "usage": {"inputTokens": i, "outputTokens": 1, "totalTokens": i + 1}}
            for i in (1, 2)
        ]
        stream = "\n".join(map(json.dumps, steps * 2))
        self.assertEqual(HARNESS_ENGINES.extract_cli_token_usage("dsh", stream, resumed=True)["total_tokens"], 5)
        stream += "\n" + json.dumps({"type": "status", "phase": "step_end", "turn": 2, "step": 3})
        self.assertIsNone(HARNESS_ENGINES.extract_cli_token_usage("dsh", stream, resumed=True)["total_tokens"])

    def test_agy_resumed_usage_is_bounded_by_new_user_input(self) -> None:
        home = Path(self.backends["agy"]["config_home"])
        log = home / "antigravity-cli" / "brain" / "agy-fixture" / ".system_generated" / "logs" / "transcript_full.jsonl"
        receipt, resumed_receipt = {}, {}
        sid = "agy-fixture"
        engine = "agy:claude-opus-5-5-high"

        def row(step, kind, **values):
            return {"type": kind, "step_index": step, **values}

        def run(argv, *_args, **_kwargs):
            resumed = "--conversation" in argv
            if resumed:
                self.assertEqual(argv[argv.index("--conversation") + 1], sid)
            log.parent.mkdir(parents=True, exist_ok=True)
            before = json.loads(log.read_text(encoding="utf-8").splitlines()[1]) if resumed else None
            if before:
                self.assertEqual(before["input_tokens"], 30)
            index = 4 if resumed else 0
            counts = {"input_tokens": 9, "cache_read_tokens": 7, "output_tokens": 2} if resumed else {
                "input_tokens": 30, "cache_read_tokens": 12, "output_tokens": 5,
            }
            with log.open("a", encoding="utf-8") as stream:
                for event in (row(index, "USER_INPUT"), row(index + 1, "PLANNER_RESPONSE", **counts)):
                    stream.write(json.dumps(event) + "\n")
            usage = {"input_tokens": 39, "cache_read_tokens": 19, "output_tokens": 7} if resumed else counts
            output = [
                {"event": "init", "conversation_id": sid},
                {"event": "result", "result": {"structured_output": _TASK_OK, "usage": usage}},
            ]
            return subprocess.CompletedProcess(argv, 0, "\n".join(map(json.dumps, output)), "")

        params = {"readonly": False, "plan_dir": self.plans}
        with mock.patch.object(HARNESS_DISPATCH, "_prepare_execution"), \
             mock.patch.object(HARNESS_ENGINES, "run_process", side_effect=run):
            HARNESS_ENGINES.invoke_engine(engine, self.ws, "edit", self.backends, HARNESS.TASK_JSON_SCHEMA,
                                          receipt=receipt, **params)
            HARNESS_ENGINES.invoke_engine(engine, self.ws, "repair", self.backends, HARNESS.TASK_JSON_SCHEMA,
                                          receipt=resumed_receipt, resume=receipt, **params)
        self.assertEqual(receipt["token_usage"]["total_tokens"], 47)
        self.assertEqual(resumed_receipt["token_usage"]["total_tokens"], 18)


class TestV32Batch4BlockedOffline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='v32-blocked-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = self.root / 'work'
        self.ws.mkdir()
        (self.ws / 'work.py').write_text('original', encoding='utf-8')
        self.be = _make_backends()
        self.be['codex']['config_home'] = str(self.root / 'backend')
        patch = mock.patch.dict(os.environ, {'CAE_HARNESS_DEPTH': '', 'CAE_DISABLE_HEAVY_COMPLETIONS': '1',
                                             'CAE_DISABLE_OBSERVABILITY': '1'})
        patch.start()
        self.addCleanup(patch.stop)

    def _run(self, mode, text, claim, *, edit=None, scope_failure=False):
        calls = []
        def backend(argv, cwd, *_args, **_kwargs):
            calls.append(argv)
            self.assertIsInstance(argv, list, 'unexpected verifier')
            if edit:
                edit(Path(cwd))
            packet = json.loads(Path(argv[argv.index('--output-schema') + 1]).read_text(encoding='utf-8'))
            self.assertEqual(packet['properties']['result']['anyOf'][0], HARNESS.TASK_JSON_SCHEMA)
            Path(argv[argv.index('-o') + 1]).write_text(json.dumps({'result': claim}), encoding='utf-8')
            return subprocess.CompletedProcess(argv, 0, json.dumps({'type': 'turn.completed',
                                                                    'usage': {'input_tokens': 7, 'output_tokens': 3}}), '')

        common = ('--plan-dir', str(self.root / 'plans'), '--caller', 'codex')
        engine = 'codex:gpt-6.2-sol'
        if mode == 'gate':
            argv = ('gate', *common, '--task', text, '--target', str(self.ws), '--worker', engine,
                    '--tier', 'auto', '--max-rounds', '3', '--verify-cmd', 'verify-fixture', '--write-scope', 'work.py')
        elif mode == 'task':
            argv = ('task', *common, '--task', text, '--target', str(self.ws), '--engine', engine,
                    '--kind', 'code', '--write-scope', 'work.py')
        else:
            spec = self.root / 'spec.json'
            spec.write_text(json.dumps([{'engine': engine, 'kind': 'gate', 'target': str(self.ws),
                                         'subtask': text, 'write_scope': ['work.py'], 'max_rounds': 3,
                                         'verify_cmd': 'verify-fixture', 'tier': 'high'}]), encoding='utf-8')
            argv = ('batch', *common, '--spec-file', str(spec))
        output = io.StringIO()
        snapshot = HARNESS_DISPATCH.snapshot_files
        changes = HARNESS_DISPATCH._safe_changes_report

        def take_snapshot(*args, **kwargs):
            if scope_failure and calls:
                raise OSError('scope check unavailable')
            return snapshot(*args, **kwargs)

        def check_changes(*args, **kwargs):
            result = changes(*args, **kwargs)
            if scope_failure and calls:
                result.update(scope_verified=False, scope_error='scope check unavailable')
            return result

        with mock.patch.object(HARNESS_DISPATCH, '_args_backends', return_value=self.be), \
             mock.patch.object(HARNESS_DISPATCH, '_prepare_execution'), \
             mock.patch.object(HARNESS_DISPATCH, 'snapshot_files', side_effect=take_snapshot), \
             mock.patch.object(HARNESS_DISPATCH, '_safe_changes_report', side_effect=check_changes), \
             mock.patch.object(HARNESS_WORKTREE, 'should_use_isolated_worktree', return_value=(True, 'temp_copy')), \
             mock.patch.object(HARNESS_ENGINES, 'run_process', side_effect=backend), \
             mock.patch.object(HARNESS_DISPATCH, 'run_process', side_effect=AssertionError('verification launched')) as verifier, \
             mock.patch('sys.stdout', output):
            rc = getattr(HARNESS_DISPATCH, 'cmd_' + mode)(_parse_args(*argv))
        verifier.assert_not_called()
        self.assertNotEqual(rc, 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual((self.ws / 'work.py').read_text(encoding='utf-8'), 'original')
        report = json.loads(output.getvalue())
        return report, report['streams'][0] if mode == 'batch' else report

    def test_blocked_gate_batch_and_task_receipts(self):
        for mode, reason, item in [('gate', 'missing_premise', 'grid.dat'),
                                   ('batch', 'insufficient_write_scope', 'other.py'),
                                   ('task', 'missing_premise', 'grid.dat')]:
            with self.subTest(mode=mode):
                claim = {'status': 'blocked', 'reason': reason, 'items': [item], 'evidence': 'required by the task'}
                report, stream = self._run(mode, '必需输入: grid.dat\n必须修改: other.py', claim,
                                           edit=lambda root: (root / 'work.py').write_text('partial', encoding='utf-8'))
                self.assertEqual(stream['status'], 'blocked', stream)
                self.assertFalse(stream['succeeded'])
                self.assertTrue(stream['scope_verified'])
                self.assertFalse(stream['isolated_worktree_committed'])
                self.assertEqual(stream['blockage']['reason'], reason)
                self.assertEqual(stream['blockage']['evidence'][0]['item'], item)
                self.assertEqual(report['token_usage_summary']['total_tokens'], 10)
                if mode == 'batch':
                    self.assertEqual(report['status'], 'blocked')
                    self.assertEqual((report['delivery_outcome'], report['failed_count'], report['blocked_count']),
                                     ('failed', 1, 1))
                if mode != 'task':
                    self.assertEqual(stream['rounds_used'], 1)
                    self.assertFalse(stream.get('verification_executed', False))
                reconciliation = HARNESS_RECONCILE.build_reconciliation_report(self.ws, payload=report)
                self.assertEqual(reconciliation['blocked_count'], 1)
                self.assertEqual(reconciliation['delivery_outcome'], 'failed')
                self.assertIn('已阻断', HARNESS_RECONCILE.render_reconciliation_markdown(reconciliation))

    def test_missing_input_requires_original_absence_and_scope_check_has_priority(self):
        task = '必需输入: grid.dat\n必需输入: work.py'
        for mode in ('gate', 'batch', 'task'):
            with self.subTest(mode=mode, issue='deleted input'):
                _, stream = self._run(mode, task, {'status': 'blocked', 'reason': 'missing_premise',
                                                   'items': ['work.py'], 'evidence': 'now absent'},
                                      edit=lambda root: (root / 'work.py').unlink())
                self.assertEqual(stream['status'], 'invalid_output', stream)
            with self.subTest(mode=mode, issue='outside scope'):
                _, stream = self._run(mode, task, {'status': 'blocked', 'reason': 'missing_premise',
                                                   'items': ['grid.dat'], 'evidence': 'absent'},
                                      edit=lambda root: (root / 'other.py').write_text('outside', encoding='utf-8'))
                self.assertEqual(stream['status'], 'scope_violation', stream)
                self.assertFalse((self.ws / 'other.py').exists())
            with self.subTest(mode=mode, issue='unverified scope'):
                _, stream = self._run(mode, task, {'status': 'blocked', 'reason': 'missing_premise',
                                                   'items': ['grid.dat'], 'evidence': 'absent'}, scope_failure=True)
                self.assertEqual(stream['status'], 'failed', stream)
                self.assertNotIn('blockage', stream)

    def test_mixed_batch_keeps_blocked_rows_unsuccessful(self):
        receipt = {'status': 'partial', 'delivery_outcome': 'partial', 'failed_count': 1, 'succeeded_count': 1,
                   'streams': [{'stream_id': 'S1', 'status': 'ok', 'succeeded': True},
                               {'stream_id': 'S2', 'status': 'blocked', 'succeeded': False}]}
        report = HARNESS_RECONCILE.build_reconciliation_report(self.ws, payload=receipt)
        self.assertEqual((report['delivery_outcome'], report['blocked_count'], report['succeeded_count']),
                         ('partial', 1, 1))
        receipt.update(delivery_outcome='ok', failed_count=0, succeeded_count=2, all_failed=False)
        receipt['streams'][1]['succeeded'] = True
        report = HARNESS_RECONCILE.build_reconciliation_report(self.ws, payload=receipt)
        self.assertEqual((report['delivery_outcome'], report['blocked_count'], report['succeeded_count']),
                         ('partial', 1, 1))

    def test_contract_is_bound_to_real_requirements_and_verified_state(self):
        (self.ws / 'src').mkdir()
        nested_grant = HARNESS_ENGINES._block_contract(
            'required write: src\nrequired write: ../outside.py\nrequired write: ../work/work.py',
            self.ws, ['src/file.py', 'work.py'], False,
        )
        self.assertEqual(nested_grant, {('insufficient_write_scope', '../outside.py'): 'required_write_outside_target'})
        task = ('must edit work.py\nrequired input: a.dat\nrequired input: ../outside\n'
                '必需环境变量: SOLVER_INPUT\nrequired write: src/new.py\n'
                '```text\nrequired input: example.dat\n```\n> required input: quoted.dat')
        contract = HARNESS_ENGINES._block_contract(task, self.ws, ['work.py'], False)
        self.assertEqual(set(contract), {('insufficient_write_scope', 'src/new.py'),
                                         ('missing_premise', 'a.dat'), ('missing_premise', 'env:SOLVER_INPUT')})
        claim = {'status': 'blocked', 'reason': 'missing_premise', 'items': ['env:SOLVER_INPUT'], 'evidence': 'unset'}
        proof = HARNESS_ENGINES._verify_blocked_claim(claim, contract, [self.ws], {}, False)
        self.assertEqual(proof['evidence'][0]['fact'], 'required_environment_unset')
        for env, interop in (({'SOLVER_INPUT': 'provided'}, False), ({}, True)):
            with self.assertRaises(HARNESS.OutputParseError):
                HARNESS_ENGINES._verify_blocked_claim(claim, contract, [self.ws], env, interop)
        (self.ws / 'a.dat').touch()
        for items in (['a.dat'], ['random.dat'], ['../outside'], ['work.py']):
            with self.assertRaises(HARNESS.OutputParseError):
                HARNESS_ENGINES._verify_blocked_claim({**claim, 'items': items}, contract, [self.ws], {}, False)

    def test_protocol_preserves_old_success_and_rejects_invalid_claims(self):
        schema = HARNESS.TASK_JSON_SCHEMA
        claim = {'status': 'blocked', 'reason': 'missing_premise', 'items': ['a.dat'], 'evidence': 'absent'}
        parse = HARNESS_ENGINES._extract_json_object
        for body in (_TASK_OK, {'result': _TASK_OK}):
            self.assertEqual(parse(json.dumps(body), schema), _TASK_OK)
        for outer in (claim, {'result': claim}, {'type': 'result', 'structured_output': {'result': claim}},
                      {'type': 'final', 'reason': {'kind': 'completed'}, 'text': json.dumps({'result': claim})}):
            with self.assertRaises(HARNESS_ENGINES._BlockedClaim):
                parse(json.dumps(outer), schema)
        for invalid in ({**claim, 'reason': 'hard_problem'}, {**claim, 'evidence': ' '},
                        {**claim, 'items': []}, {**claim, 'extra': True}, {**claim, **_TASK_OK}):
            with self.assertRaises(HARNESS.OutputParseError) as caught:
                parse(json.dumps(invalid), schema)
            self.assertNotIsInstance(caught.exception, HARNESS_ENGINES._BlockedClaim)


class TestV32Batch5HumanLocksOffline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='v32-human-policy-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = self.root / 'work'
        self.ws.mkdir()
        self.path = self.root / 'administrator' / 'human_locks.json'
        self.state = self.root / 'state'
        self.core = HARNESS_DISPATCH._uguard.get_uguard_core()
        self.real_path = self.core.human_locks_path
        self.real_authority = self.core._check_policy_authority
        for module in {self.core, status_guard._core}:
            for name, value in [('human_locks_path', self.path), ('_check_policy_authority', None)]:
                patch = mock.patch.object(module, name, return_value=value)
                patch.start()
                self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ, {'CAE_HARNESS_DEPTH': '', 'CAE_DISABLE_HEAVY_COMPLETIONS': '1',
                                           'CAE_PLAN_STATE_DIR': str(self.state / 'dispatch_plans')})
        env.start()
        self.addCleanup(env.stop)

    def policy(self, **values):
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_text(json.dumps(values), encoding='utf-8')
        return self.core.read_human_locks()

    def test_absent_and_malformed_policy_have_distinct_outcomes(self):
        self.assertIsNone(self.core.read_human_locks())
        self.assertFalse(self.core.human_lock_observation(self.state, 'A', action='notify')['notify'])
        self.assertFalse(self.state.exists())
        self.policy(force_readonly=True)
        for data in ('', '[]', '{"force_readonly":0}', '{"force_readonly":true,"force_readonly":false}',
                     '{"max_rounds":true}', '{"max_rounds":0}', '{"disabled_backends":["unknown"]}',
                     '{"disabled_writable_channels":"all"}', '{"typo":true}', ' ' * 65537):
            with self.subTest(data=data[:32]):
                self.path.write_text(data, encoding='utf-8')
                with self.assertRaises(HARNESS.HarnessError) as caught:
                    HARNESS_DISPATCH._enforce_human_locks('codex:model')
                self.assertEqual(caught.exception.details['human_lock_reason'], 'invalid_policy')
        self.policy()
        with mock.patch.object(self.core, '_check_policy_authority', side_effect=PermissionError('denied')):
            with self.assertRaises(HARNESS.HarnessError):
                HARNESS_DISPATCH._enforce_human_locks('agy:model')
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(ValueError):
            self.core.read_human_locks()

    def test_effective_permissions_for_all_backends_and_channels(self):
        p = self.policy(disabled_backends=['dsh'], disabled_writable_channels=['native_workflow', 'cae_harness_headless'],
                        max_rounds=2)
        for backend in ('agy', 'claude', 'codex', 'dsh'):
            for channel in ('native_subagent', 'native_workflow', 'native_swarm', 'cae_harness_headless'):
                with self.subTest(backend=backend, channel=channel):
                    self.assertEqual(self.core.human_lock_denial(p, backend, channel, False),
                                     'backend_disabled' if backend == 'dsh' else None)
                    self.assertEqual(self.core.human_lock_denial(p, backend, channel, True),
                                     'backend_disabled' if backend == 'dsh' else
                                     'writable_channel_disabled' if channel in p['disabled_writable_channels'] else None)
        self.assertEqual(self.core.human_lock_denial(p, 'codex', 'native_swarm', False, 3), 'round_limit')
        with mock.patch.object(HARNESS_ENGINES, 'run_process') as process:
            for resume in (None, {'provider_session_id': 'prior'}):
                with self.assertRaises(HARNESS.HarnessError) as caught:
                    HARNESS_ENGINES.invoke_engine('dsh:default', self.ws, 'task', {}, HARNESS.TASK_JSON_SCHEMA, resume=resume)
                self.assertEqual(caught.exception.details['human_lock_reason'], 'backend_disabled')
            process.assert_not_called()

    def test_fixed_path_and_os_authority(self):
        fixed = self.real_path()
        with mock.patch.dict(os.environ, {key: str(self.root) for key in (
            'HOME', 'USERPROFILE', 'ProgramData', 'XDG_CONFIG_HOME', 'CAE_PLAN_STATE_DIR',
            'CAE_FLEET_PROFILE_LOCAL', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'DSH_HOME',
        )}):
            self.real_path.cache_clear()
            self.assertEqual(self.real_path(), fixed)
        self.policy(force_readonly=True)
        with self.assertRaises((ValueError, OSError)):
            self.real_authority(self.path)
        other = self.path.with_name('second-link')
        os.link(self.path, other)
        with self.assertRaises(ValueError):
            self.core.read_human_locks()

    def test_persisted_ticket_and_quota_fallback_cannot_override_policy(self):
        plans = self.state / 'dispatch_plans'
        be = _make_backends()
        for info in be.values():
            info['config_home'] = str(self.root / 'client')
        spec = self.root / 'gate.json'
        spec.write_text(json.dumps([{'kind': 'gate', 'engine': 'codex:gpt-6.2-sol', 'target': str(self.ws),
                                     'subtask': 'fix a.py', 'write_scope': ['a.py'], 'verify_cmd': 'verify',
                                     'tier': 'high', 'max_rounds': 3}]), encoding='utf-8')
        common = ('--caller', 'codex', '--plan-dir', str(plans), '--session-id', 'policy-fixture')

        def call(fn, *argv):
            buf = io.StringIO()
            with mock.patch('sys.stdout', buf):
                rc = fn(_parse_args(*argv, *common))
            return rc, json.loads(buf.getvalue())

        with mock.patch.object(HARNESS_DISPATCH, '_args_backends', return_value=be), \
             mock.patch.object(HARNESS_ENGINES, 'run_process') as child:
            rc, ticket = call(HARNESS_DISPATCH.cmd_plan, 'plan', '--spec-file', str(spec), '--save-ticket')
            self.assertEqual(rc, 0)
            rc, _ = call(HARNESS_DISPATCH.cmd_plan, 'plan', '--approve-ticket', ticket['ticket_id'])
            self.assertEqual(rc, 0)
            self.policy(disabled_writable_channels=['cae_harness_headless'])
            rc, blocked = call(HARNESS_DISPATCH.cmd_batch, 'batch', '--ticket', ticket['ticket_id'])
            self.assertNotEqual(rc, 0)
            self.assertEqual(blocked['streams'][0]['human_lock_reason'], 'writable_channel_disabled')
            self.assertEqual(blocked['blocked_count'], 1)
            self.policy(disabled_backends=['agy'])
            with mock.patch.object(HARNESS_DISPATCH, '_prepare_execution',
                                   side_effect=HARNESS.HarnessError('quota', 'quota_exhausted')) as prepare, \
                 mock.patch.object(HARNESS_DISPATCH, '_local_fallback_engine', return_value='agy:default'):
                rc, blocked = call(HARNESS_DISPATCH.cmd_gate, 'gate', '--worker', 'codex:gpt-6.2-sol',
                                   '--task', 'fix a.py', '--target', str(self.ws), '--write-scope', 'a.py',
                                   '--verify-cmd', 'verify', '--fallback-on-quota')
            self.assertNotEqual(rc, 0)
            self.assertEqual(blocked['human_lock_reason'], 'backend_disabled')
            self.assertEqual(prepare.call_count, 1)
            child.assert_not_called()

    def test_notify_once_sync_explicit_and_generation_change(self):
        p = self.policy(force_readonly=True)
        observe = self.core.human_lock_observation
        self.assertTrue(observe(self.state, 'A')['sync_required'])
        self.assertFalse(self.state.exists(), 'inspection must be read-only')
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(4) as pool:
            notices = list(pool.map(lambda _: observe(self.state, 'A', action='notify'), range(4)))
        self.assertEqual(sum(note['notify'] for note in notices), 1)
        self.assertTrue(observe(self.state, 'A')['sync_required'])
        self.assertTrue(observe(self.state, 'B', action='notify')['notify'])
        synced = observe(self.state, 'A', action='sync', expected=p['generation'])
        self.assertFalse(synced['sync_required'])
        updated = self.policy(force_readonly=True, disabled_backends=['claude', 'dsh'])
        self.assertNotEqual(p['generation'], updated['generation'])
        with self.assertRaises(ValueError):
            observe(self.state, 'A', action='sync', expected=p['generation'])
        self.assertTrue(observe(self.state, 'A', action='notify')['notify'])
        self.assertTrue(observe(self.state, 'A')['sync_required'])
        self.path.unlink()
        self.assertTrue(observe(self.state, 'A', action='notify')['notify'])
        self.assertFalse(observe(self.state, 'A', action='notify')['notify'])
        self.assertFalse(observe(self.state, 'A', action='sync', expected='absent')['sync_required'])

    def test_gate_cap_and_change_between_worker_and_verifier(self):
        self.policy(max_rounds=1)
        worker = mock.Mock(return_value='done')
        verifier = mock.Mock(return_value=(1, 'failed assertion'))
        gate = HARNESS_DISPATCH.run_physics_gate_loop
        result = gate(self.ws, 'fix', 'verify', worker, verifier, max_rounds=4, engine='codex:model')
        self.assertEqual(result['rounds_used'], 1)
        self.assertEqual(result['status'], 'verification_failed')
        verifier.reset_mock()
        def tighten(*_):
            self.policy(force_readonly=True)
            return 'done'
        result = gate(self.ws, 'fix', 'verify', tighten, verifier, max_rounds=4, engine='codex:model')
        self.assertEqual(result['status'], 'blocked')
        self.assertFalse(result['verification_executed'])
        self.assertEqual(result['history'][0]['human_lock_reason'], 'readonly_required')
        verifier.assert_not_called()

    def test_writeback_rechecks_after_acquiring_repository_lock(self):
        import contextlib
        self.policy(max_rounds=3)
        source = self.ws / 'a.py'
        source.write_text('old', encoding='utf-8')
        with HARNESS_WORKTREE.create_isolated_worktree(self.ws, mode='temp_copy') as wt:
            (wt.iso_root / 'a.py').write_text('new', encoding='utf-8')
            real_lock = HARNESS_WORKTREE.worktree_commit_lock
            @contextlib.contextmanager
            def tighten_in_lock(*args, **kwargs):
                with real_lock(*args, **kwargs):
                    self.policy(disabled_backends=['codex'])
                    yield
            with mock.patch.object(HARNESS_WORKTREE, 'worktree_commit_lock', tighten_in_lock):
                with self.assertRaises(HARNESS.HarnessError) as caught:
                    HARNESS_WORKTREE.commit_isolated_changes(wt, ['a.py'], engine='codex:model')
            self.assertEqual(caught.exception.details['human_lock_reason'], 'backend_disabled')
            self.assertEqual(source.read_text(encoding='utf-8'), 'old')

    def test_cli_inspection_and_sync_never_write_the_policy(self):
        self.policy(disabled_backends=['agy'])
        original = self.path.read_bytes()
        common = ('human-locks', '--session-id', 'cli-fixture', '--plan-dir', str(self.state))
        def query(*options):
            out = io.StringIO()
            with mock.patch('sys.stdout', out):
                rc = HARNESS_DISPATCH.cmd_human_locks(_parse_args(*common, *options))
            return rc, json.loads(out.getvalue())
        rc, doc = query()
        self.assertEqual(rc, 0)
        self.assertEqual(doc['path'], str(self.path))
        self.assertFalse(doc['dsh_native_hooks'])
        self.assertTrue(doc['sync_required'])
        self.assertFalse(self.state.exists())
        self.assertNotEqual(query('--sync-generation', 'outdated')[0], 0)
        self.assertFalse(query('--sync-generation', doc['generation'])[1]['sync_required'])
        with self.assertRaises(HARNESS.HarnessError) as caught:
            HARNESS._atomic_json(self.path, {})
        self.assertEqual(caught.exception.details['human_lock_reason'], 'protected_policy')
        self.assertEqual(self.path.read_bytes(), original)

    def test_verified_gate_preserves_host_when_policy_changes_before_commit(self):
        src = self.ws / 'a.py'
        src.write_text('old', encoding='utf-8')
        be = _make_backends()
        def worker(spec, root, *args, **kwargs):
            (Path(root) / 'a.py').write_text('new', encoding='utf-8')
            kwargs['receipt']['invocation_started'] = True
            return 'edited'
        def verifier(cmd, cwd, **kwargs):
            self.assertEqual((Path(cwd) / 'a.py').read_text(encoding='utf-8'), 'new')
            self.policy(force_readonly=True)
            return subprocess.CompletedProcess(cmd, 0, 'pass', '')
        output = io.StringIO()
        with mock.patch.object(HARNESS_DISPATCH, '_args_backends', return_value=be), \
             mock.patch.object(HARNESS_DISPATCH, '_prepare_execution'), \
             mock.patch.object(HARNESS_DISPATCH, 'invoke_edit_worker', side_effect=worker), \
             mock.patch.object(HARNESS_DISPATCH, 'run_process', side_effect=verifier), \
             mock.patch.object(HARNESS_WORKTREE, 'should_use_isolated_worktree', return_value=(True, 'temp_copy')), \
             mock.patch('sys.stdout', output):
            rc = HARNESS_DISPATCH.cmd_gate(_parse_args('gate', '--caller', 'codex', '--worker', 'codex:gpt-6.2-sol',
                '--task', 'edit', '--tier', 'high', '--target', str(self.ws), '--write-scope', 'a.py',
                '--verify-cmd', 'verify', '--max-rounds', '1', '--plan-dir', str(self.state / 'dispatch_plans')))
        result = json.loads(output.getvalue())
        self.assertNotEqual(rc, 0)
        self.assertEqual(result['status'], 'blocked')
        self.assertFalse(result['isolated_worktree_committed'])
        self.assertTrue(result['history'][0]['passed'])
        self.assertFalse(result['history'][0]['succeeded'])
        self.assertEqual(result['human_lock_reason'], 'readonly_required')
        self.assertEqual(result['changed_files'], [])
        self.assertEqual(result['uncommitted_worktree_changes'], ['a.py'])
        self.assertEqual(src.read_text(encoding='utf-8'), 'old')

    def test_hook_protects_policy_parent_and_enforces_readonly(self):
        def check(client, tool, args):
            payload = {'cwd': str(self.root), 'workspacePaths': [str(self.root)], 'session_id': 's1', 'conversationId': 's1'}
            result = status_guard._pre_tool_use(payload, payload, client, tool, tool, args, self.state, self.root / 'logs')
            return result.get('decision') or result.get('hookSpecificOutput', {}).get('permissionDecision', 'allow')
        self.assertEqual(check('claude', 'Write', {'file_path': str(self.path)}), 'deny')
        self.assertEqual(check('antigravity', 'write_file', {'Path': str(self.path)}), 'deny')
        self.assertEqual(check('codex', 'Bash', {'command': f'rmdir "{self.path.parent}"'}), 'deny')
        self.policy(force_readonly=True)
        self.assertEqual(check('claude', 'Write', {'file_path': str(self.ws / 'out')}), 'deny')
        self.assertEqual(check('codex', 'Bash', {'command': 'git status --short'}), 'allow')
        self.assertEqual(check('codex', 'spawn_agent', {'agent_type': 'worker'}), 'deny')
        self.assertEqual(check('antigravity', 'run_workflow', {}), 'deny')
        self.assertEqual(check('claude', 'Bash', {'command': 'unknown-program'}), 'deny')
        self.policy(disabled_writable_channels=['native_subagent'])
        self.assertEqual(check('codex', 'followup_task', {}), 'deny')
        self.assertEqual(check('claude', 'Read', {'file_path': str(self.ws / 'code.py')}), 'allow')


class TestInteropSupervisorCompletion(unittest.TestCase):
    def test_early_wrapper_exit_requires_native_completion_and_reaps_its_job(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / ('native-' + '1' * 32 + '.pid')
            marker.write_text('12345', encoding='ascii')
            with mock.patch.object(HARNESS_ENGINES.subprocess, 'run',
                                   return_value=subprocess.CompletedProcess([], 0, b'', b'')) as reap:
                with self.assertRaises(HARNESS.HarnessError) as caught:
                    HARNESS_ENGINES.run_process([sys.executable, '-B', '-c', 'pass'], root,
                                                native_pid_file=marker, timeout_sec=5)
            self.assertIs(caught.exception.details['native_completion_verified'], False)
            self.assertNotIn('cleanup_errors', caught.exception.details)
            native_calls = [call for call in reap.call_args_list if call.args[0][0] == 'powershell.exe']
            self.assertEqual(len(native_calls), 1)
            import base64
            script = base64.b64decode(native_calls[0].args[0][-1]).decode('utf-16le')
            self.assertIn("[CaeInteropJob]::Reap('Local\\cae-harness-" + marker.stem + "')", script)
            self.assertNotIn('12345', script)
            self.assertTrue(marker.with_suffix('.cancel').is_file())
            marker.with_suffix('.done').write_text('3', encoding='ascii')
            self.assertFalse(HARNESS_ENGINES._interop_completed(marker, 0))
            self.assertTrue(HARNESS_ENGINES._interop_completed(marker, 3))

    def test_invalid_job_identity_cannot_select_a_pid_for_cleanup(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(HARNESS_ENGINES.subprocess, 'run') as native:
            legacy = Path(directory) / 'native.pid'
            legacy.write_text('12345', encoding='ascii')
            proc = mock.Mock()
            proc._cae_native_tree_terminated = False
            proc.poll.return_value = 0
            errors = HARNESS_ENGINES._reap_interop_job(proc, legacy)
            self.assertTrue(errors)
            native.assert_not_called()


if __name__ == "__main__":
    unittest.main()

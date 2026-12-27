# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L1 零阻断连续性钩子、三端真实 Wire Schema 对齐、四节结构化保活锚点与回执置顶告警单元测试。"""
from __future__ import annotations
import ast
import copy
import errno
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from compression import zstd
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l1_continuity import recovery, transcript, uguard_hook
WIRE_ATTACKS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "l1" / "wire_attacks.json"
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset({"test_posix_live_fs_script_ownership"})

def _substitute_workspace(obj: Any, workspace_str: str) -> Any:
    if isinstance(obj, str):
        return obj.replace("<WORKSPACE>", workspace_str)
    if isinstance(obj, list):
        return [_substitute_workspace(x, workspace_str) for x in obj]
    if isinstance(obj, dict):
        return {k: _substitute_workspace(v, workspace_str) for k, v in obj.items()}
    return obj

def _invoke_hook_main(client: str, event: str, payload: dict[str, Any], state_dir: Path, extra_argv: list[str] | None=None) -> tuple[int, str]:
    raw_in = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    fake_stdin = SimpleNamespace(buffer=io.BytesIO(raw_in), isatty=lambda: False)
    out_buf = io.StringIO()
    argv = ["--client", client, "--event", event, "--state-dir", str(state_dir)]
    if extra_argv:
        argv.extend(extra_argv)
    with (mock.patch.object(sys, "stdin", fake_stdin), mock.patch.object(sys, "stdout", out_buf)):
        rc = uguard_hook.main(argv)
    return rc, out_buf.getvalue()

class TestL1Continuity(unittest.TestCase):
    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止无白名单 skipTest: {self._testMethodName}")
        self.skipTest(reason)

    def test_no_unallowlisted_skiptest_in_module(self) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and sub.attr == "skipTest":
                        self.fail(f"{node.name} 直接调用了 skipTest，须经 _platform_skip 受白名单约束")

    def test_l1_module_purity_and_deleted_dead_code(self) -> None:
        l1_dir = REPO_ROOT / "runtime" / "l1_continuity"
        self.assertFalse((l1_dir / "handoff.py").exists(), "handoff.py 已退役，严禁重建")
        forbidden_tokens = (
            "handoff",
            "latestAssistantText",
            "lastAssistantMessage",
            "last_checklist_completed_seq",
            "last_plan_review_step",
            "last_injected_tool_steps",
            "--log-dir",
            "_merge_user_words",
            "两处同文",
            "order_uncertain",
            "recovery-context",
        )
        for py_file in sorted(l1_dir.glob("*.py")):
            src = py_file.read_text(encoding="utf-8")
            for tok in forbidden_tokens:
                if tok in ("latestAssistantText", "lastAssistantMessage"):
                    tree = ast.parse(src, filename=str(py_file))
                    literals = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and tok in n.value]
                    self.assertEqual(literals, [], f"{py_file.name} 代码字面量中不得读取诱捕旧键 {tok}")
                elif tok == "handoff" and py_file.name == "recovery.py":
                    # 仅允许只读兼容用户遗留 policy.json 路径，禁止导入 handoff 模块
                    tree = ast.parse(src, filename=str(py_file))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Import):
                            self.assertNotIn("handoff", [a.name for a in node.names])
                        elif isinstance(node, ast.ImportFrom):
                            self.assertNotEqual(node.module, "handoff")
                            self.assertNotIn("handoff", [a.name for a in node.names])
                else:
                    self.assertNotIn(tok, src, f"{py_file.name} 残留已删除死代码标识: {tok}")
        probe = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-c",
                (
                    "import sys, runtime.l1_continuity.uguard_hook; "
                    "forbidden = ('runtime.history', 'runtime.l2_interop', 'runtime.axioms', 'runtime.l3_meta'); "
                    "assert not any(m in sys.modules for m in forbidden)"
                ),
            ],
            cwd=REPO_ROOT,
            check=True,
        )
        self.assertEqual(probe.returncode, 0)

    def test_wire_attacks_fixture_all_six_scenarios(self) -> None:
        fixture = json.loads(WIRE_ATTACKS_FIXTURE.read_text(encoding="utf-8"))
        cases = fixture["cases"]
        self.assertEqual(
            [c["id"] for c in cases],
            [
                "agy_stop_final_model_output_zero_block",
                "agy_stop_injected_response_skip",
                "agy_stop_user_canceled_archive",
                "agy_preinvocation_async_wakeup_no_bleed",
                "multi_question_card_answers",
                "compact_anchor_four_sections_and_polluted_receipt",
            ],
        )
        with tempfile.TemporaryDirectory(prefix="test-l1-wire-fx-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            hist_dir = root / "hist-state"
            hist_dir.mkdir(parents=True)
            (hist_dir / "config.json").write_text('{"enabled": true}\n', encoding="utf-8")
            rcpt_root = root / "receipt-state"
            gem_home = root / "gemini-home"
            fake_cli = root / "cae_history.py"
            fake_cli.write_text("# stub\n", encoding="utf-8")
            if os.name != "nt":
                os.chmod(root, 0o755)
                os.chmod(fake_cli, 0o755)
            env_iso = {
                "UGUARD_PEER_DEPTH": "0",
                "CAE_HARNESS_DEPTH": "0",
                "UGUARD_HISTORY_STATE_DIR": str(hist_dir),
                "UGUARD_RECEIPT_STATE_DIR": str(rcpt_root),
                "GEMINI_HOME": str(gem_home),
            }
            with mock.patch.dict(os.environ, env_iso, clear=False):
                # 场景 1..3：Stop 零阻断、finalModelOutput 真实提取与 INJECTED_RESPONSE / USER_CANCELED 归档分流
                for case in cases[:3]:
                    ws_dir = root / f"ws_{case['id']}"
                    ws_dir.mkdir(parents=True, exist_ok=True)
                    payload = _substitute_workspace(copy.deepcopy(case["payload"]), str(ws_dir))
                    with (
                        self.subTest(case_id=case["id"]),
                        mock.patch.object(uguard_hook, "_find_history_cli", return_value=fake_cli),
                        mock.patch.object(uguard_hook.subprocess, "Popen") as mock_popen,
                    ):
                        mock_popen.return_value.pid = 0
                        rc, out = _invoke_hook_main(case["client"], case["hook_event"], payload, state_dir)
                        self.assertEqual(rc, case["expected_exit_code"])
                        self.assertEqual(out, case["expected_hook_stdout"])
                        for bad_out in case.get("forbidden_hook_stdout", []):
                            self.assertNotEqual(out, bad_out)
                        if "expected_min_stdout_bytes" in case:
                            self.assertGreaterEqual(len(out.encode("utf-8")), case["expected_min_stdout_bytes"])
                        parsed_out = json.loads(out)
                        is_blocking = parsed_out.get("decision") in ("block", "continue", "deny")
                        self.assertIs(is_blocking, case["expected_block_decision"])
                        self.assertIs(mock_popen.called, case["expected_trigger_on_stop"])
                        if case["expected_trigger_on_stop"]:
                            spawned_argv = mock_popen.call_args.args[0]
                            self.assertIn(core.ON_STOP_CLI_ARGS[0], spawned_argv)
                            self.assertIn(f"{core.ON_STOP_CLI_ARGS[1]}={case['client']}", spawned_argv)
                            self.assertIn(f"{core.ON_STOP_CLI_ARGS[2]}={payload['sessionId']}", spawned_argv)
                            self.assertIn(f"{core.ON_STOP_CLI_ARGS[3]}={ws_dir}", spawned_argv)
                        extracted = transcript.extract_assistant_output(payload, client=case["client"])
                        if "expected_extracted_assistant_output" in case:
                            self.assertEqual(extracted, case["expected_extracted_assistant_output"])
                        for forbidden_sub in case.get("forbidden_extracted_substrings", []):
                            self.assertNotIn(forbidden_sub, extracted)
                # 场景 4：PreInvocation 连续帧异步唤醒防旧 lastUserInput 穿透
                c4 = cases[3]
                ws4 = root / f"ws_{c4['id']}"
                ws4.mkdir(parents=True, exist_ok=True)
                sid4 = c4["frames"][0]["payload"]["sessionId"]
                prev_count = 0
                for frame in c4["frames"]:
                    f_payload = _substitute_workspace(copy.deepcopy(frame["payload"]), str(ws4))
                    rc, out = _invoke_hook_main(c4["client"], c4["hook_event"], f_payload, state_dir)
                    self.assertEqual(rc, 0)
                    self.assertEqual(out, frame["expected_hook_stdout"])
                    cur_words = recovery.load_recorded_user_words(state_dir, sid4)
                    appended = len(cur_words) > prev_count
                    self.assertIs(appended, frame["expected_append_new_user_turn"])
                    prev_count = len(cur_words)
                final_words4 = recovery.load_recorded_user_words(state_dir, sid4)
                self.assertEqual(len(final_words4), c4["expected_total_recorded_user_turns"])
                self.assertEqual([w["content"] for w in final_words4], c4["expected_recorded_user_inputs"])
                # 额外验证 invocationNum==0 的异步子代理唤醒同样不重复追加旧 lastUserInput
                rc_w0, out_w0 = _invoke_hook_main(
                    "antigravity",
                    "PreInvocation",
                    {
                        "hookEventName": "PreInvocation",
                        "sessionId": sid4,
                        "workspacePaths": [str(ws4)],
                        "invocationNum": 0,
                        "isAsyncWakeup": True,
                        "wakeupReason": "SUBAGENT_COMPLETED",
                        "lastUserInput": "初始用户指令",
                    },
                    state_dir,
                )
                self.assertEqual((rc_w0, out_w0), (0, "{}\n"))
                self.assertEqual(len(recovery.load_recorded_user_words(state_dir, sid4)), 1)
                # 场景 5：PostToolUse 多题 ask_question 全部 3 题选项与备注完整保留
                c5 = cases[4]
                ws5 = root / f"ws_{c5['id']}"
                ws5.mkdir(parents=True, exist_ok=True)
                p5 = _substitute_workspace(copy.deepcopy(c5["payload"]), str(ws5))
                extracted_q = transcript.extract_question_card_answers(p5)
                self.assertEqual(len(extracted_q), c5["expected_preserved_question_count"])
                rc5, out5 = _invoke_hook_main(c5["client"], c5["hook_event"], p5, state_dir)
                self.assertEqual((rc5, out5), (0, c5["expected_hook_stdout"]))
                sid5 = p5["sessionId"]
                saved5 = recovery.load_recorded_user_words(state_dir, sid5)
                self.assertEqual(len(saved5), 1)
                merged5 = saved5[0]["content"]
                for req_sub in c5["expected_required_substrings"]:
                    self.assertIn(req_sub, merged5)
                for ans_item in p5["toolOutput"]["answers"]:
                    self.assertIn(ans_item["question"], merged5)
                    self.assertIn(ans_item["notes"], merged5)
                # 会话流 JSONL 中的结构化多题 ask_question 与 Q1..Q3 文本提问卡均完整保留
                card_tp = root / "multi_card_stream.jsonl"
                card_tp.write_text(
                    "\n".join([
                        json.dumps(p5, ensure_ascii=False),
                        json.dumps({"type": "ASK_QUESTION", "sessionId": sid5, "call_id": "mc-2"}),
                        json.dumps({
                            "type": "CORTEX_STEP_TYPE_GENERIC",
                            "sessionId": sid5,
                            "call_id": "mc-2",
                            "status": "done",
                            "content": "Q1: 网格阶数？\nA1: P2\nQ2: 通量格式？\nA2: Ismail-Roe",
                        }, ensure_ascii=False),
                    ]) + "\n",
                    encoding="utf-8",
                )
                stream_cards = transcript.extract_user_words_from_jsonl(card_tp, sid5)
                self.assertEqual(len(stream_cards), 2)
                for req_sub in c5["expected_required_substrings"]:
                    self.assertIn(req_sub, stream_cards[0]["content"])
                self.assertIn("Ismail-Roe", stream_cards[1]["content"])
                # 场景 6：超长四节活档案结构化保活与有损压缩/REJECT 回执置顶告警
                c6 = cases[5]
                ws6 = root / f"ws_{c6['id']}"
                anc_path6 = ws6 / c6["project_anchors_path"]
                anc_path6.parent.mkdir(parents=True, exist_ok=True)
                self.assertGreaterEqual(len(c6["project_anchors_md"]), c6["expected_min_source_anchor_chars"])
                anc_path6.write_text(c6["project_anchors_md"], encoding="utf-8")
                rdir6 = core.local_state_receipt_dir(ws6, create=True)
                self.assertIsNotNone(rdir6)
                assert rdir6 is not None
                for idx, rcpt_obj in enumerate(c6["recent_subagent_receipts"], start=1):
                    (rdir6 / f"20261225_09150{idx}_{rcpt_obj['receipt_id']}.final.json").write_text(
                        json.dumps(rcpt_obj, ensure_ascii=False),
                        encoding="utf-8",
                    )
                p6 = {
                    "hookEventName": c6["hook_event"],
                    "sessionId": "agy-sess-2026-w2-006",
                    "workspacePaths": [str(ws6)],
                    "injection_budget_chars": c6["injection_budget_chars"],
                }
                rc6, out6 = _invoke_hook_main(c6["client"], c6["hook_event"], p6, state_dir)
                self.assertEqual(rc6, 0)
                resp6 = json.loads(out6)
                ctx6 = resp6["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertLessEqual(len(ctx6), c6["injection_budget_chars"])
                self.assertNotIn("中段已折叠", ctx6)
                if c6["expected_must_preserve_all_four_sections"]:
                    for heading_prefix in ("## 1.", "## 2.", "## 3.", "## 4."):
                        self.assertIn(heading_prefix, ctx6)
                self.assertRegex(ctx6, r"\.cae/project_anchors\.md#L\d+-L\d+")
                for req_sub in c6["expected_required_substrings"]:
                    self.assertIn(req_sub, ctx6)
                if c6["expected_top_alert_pinned"]:
                    self.assertTrue(ctx6.startswith(recovery.RECEIPT_ALERT_MARKER))
                anchor_pos = ctx6.index("### 课题基准声明")
                alert_segment = ctx6[:anchor_pos]
                if c6["expected_top_alert_must_precede_anchor_body"]:
                    self.assertGreater(anchor_pos, 0)
                for indicator in c6["expected_top_alert_required_indicators"]:
                    self.assertIn(indicator, alert_segment)
                self.assertIn("[COMPACTED]", alert_segment)
                self.assertIn("磁盘原文件", alert_segment)
                self.assertIn("优先级高于自动压缩摘要", alert_segment)
                # 真实子进程端到端验证 CLI 标准输入/输出（确保绝不输出 0 字节空串）
                proc_stop = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-X",
                        "utf8",
                        str(REPO_ROOT / "runtime" / "l1_continuity" / "uguard_hook.py"),
                        "--client",
                        "antigravity",
                        "--event",
                        "Stop",
                        "--state-dir",
                        str(state_dir),
                    ],
                    input=json.dumps(_substitute_workspace(copy.deepcopy(cases[1]["payload"]), str(ws_dir))),
                    text=True,
                    encoding="utf-8",
                    capture_output=True,
                    env={**os.environ, **env_iso},
                    check=True,
                )
                self.assertEqual(proc_stop.stdout, "{}\n")

    def test_chinese_four_section_headings_and_exact_2048_boundary(self) -> None:
        for h_tuple in (core.REQUIRED_ANCHOR_HEADINGS, core.LEGACY_ANCHOR_HEADINGS):
            with self.subTest(h0=h_tuple[0]):
                sec_head = (
                    "---\nactive_batch_id: BATCH-CN-2026\nlast_reorganized_at: 2026-12-25T08:00:00Z\n---\n\n"
                    "# 课题基准文件\n\n"
                    f"## {h_tuple[0]}\n"
                )
                sec2_body = "\n".join(
                    [
                        "- 活跃批次：`BATCH-CN-2026`，主规范见 `docs/spec.md#L10-L48`。",
                        *[f"- 基准索引条目 {k:02d}：指向工作区核心模块 `src/module_{k:02d}.py` 与验证配置 `docs/case_{k:02d}.md`。" for k in range(1, 14)],
                    ]
                )
                sec3_body = "- 内部工作表示与回退约定：试算步拒绝时原子回退状态缓冲区，待定系数 `alpha_param = TBD_CALIB`。"
                sec4_body = "- [已否决] 支线 `BRANCH-UNSAFE-V1`：无回退原位覆盖污染已提交状态，记录见 `docs/rejected-v1.md`。"
                sec_tail = (
                    f"\n\n## {h_tuple[1]}\n{sec2_body}\n\n"
                    f"## {h_tuple[2]}\n{sec3_body}\n\n"
                    f"## {h_tuple[3]}\n{sec4_body}"
                )
                self.assertGreater(len(sec2_body), 600, "第 2 节长度超过 2048//4，用于检验两步保底后三节优先分配")
                exact_pad = 2048 - len(sec_head) - len(sec_tail)
                exact_md = sec_head + "- " + ("原问题定义与未缩放独立终验条件\n- " * 200)[: exact_pad - 2] + sec_tail
                self.assertEqual(len(exact_md), 2048)
                rendered_exact = recovery.format_project_anchors(exact_md, max_chars=2048)
                self.assertEqual(len(rendered_exact), 2048)
                self.assertNotIn("尾部已截断", rendered_exact)

                huge_md = (
                    sec_head
                    + ("\n".join(f"- 前提约束条目 {i:03d}：在给定输入信息权限下直接回到未缩放原问题定义核验可行性与残差上界。" for i in range(1, 110)))
                    + sec_tail
                )
                self.assertGreater(len(huge_md), 5000)
                rendered_huge = recovery.format_project_anchors(huge_md, max_chars=2048)
                self.assertLessEqual(len(rendered_huge), 2048)
                # 第 2、3、4 节必须 100% 完整保活（含第 2 节最末尾第 13 条链接），仅截断第 1 节尾部
                self.assertIn(f"## {h_tuple[0]}", rendered_huge)
                self.assertIn(f"## {h_tuple[1]}\n{sec2_body}", rendered_huge)
                self.assertIn(f"## {h_tuple[2]}\n{sec3_body}", rendered_huge)
                self.assertIn(f"## {h_tuple[3]}\n{sec4_body}", rendered_huge)
                self.assertRegex(rendered_huge, r"\.cae/project_anchors\.md#L\d+-L\d+")

                # 短预算测试：四个二级标题行必须 100% 完整保留，严禁被截断注释切碎为半截标题
                for short_budget in (120, 175):
                    rendered_short = recovery.format_project_anchors(huge_md, max_chars=short_budget)
                    self.assertLessEqual(len(rendered_short), short_budget)
                    for h_item in h_tuple:
                        self.assertIn(f"## {h_item}", rendered_short)

                # 首行带前导空格缩进的短第 2 节：配额计算与截断器不得因 strip() 差 1 字符而误裁整行
                indented_sec2 = " - B1 [x](test_axioms.py)"
                indented_md = (
                    f"# 基准\n\n## {h_tuple[0]}\n"
                    + ("- 超长前提项内容用于填满第 1 节预算。\n" * 130)
                    + f"\n## {h_tuple[1]}\n{indented_sec2}\n\n## {h_tuple[2]}\n- 表示\n\n## {h_tuple[3]}\n- 反例\n"
                )
                rendered_indented = recovery.format_project_anchors(indented_md, max_chars=2048)
                self.assertIn(f"## {h_tuple[1]}\n{indented_sec2}\n\n## {h_tuple[2]}", rendered_indented)

    def test_three_client_wire_schema_and_postcompact_retirement(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-schema-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text(
                "# 基准\n\n## 1. 假设\n- 守恒格式\n\n## 2. 批次\n- `B-1`\n\n## 3. 参数\n- `c = TBD`\n\n## 4. 否决\n- `OLD-1`\n",
                encoding="utf-8",
            )
            rcpt_root = root / "rcpts"
            hist_dir = root / "no-hist"
            env_iso = {
                "UGUARD_PEER_DEPTH": "0",
                "CAE_HARNESS_DEPTH": "0",
                "UGUARD_RECEIPT_STATE_DIR": str(rcpt_root),
                "UGUARD_HISTORY_STATE_DIR": str(hist_dir),
            }
            with mock.patch.dict(os.environ, env_iso, clear=False):
                # 1. PostCompact 在三端全部静默输出 {}\n，不弹任何 systemMessage 横幅
                for cli in ("antigravity", "codex", "claude"):
                    rc, out = _invoke_hook_main(cli, "PostCompact", {"session_id": f"{cli}-pc"}, state_dir)
                    self.assertEqual((rc, out), (0, "{}\n"))
                # 2. Codex 与 Claude SessionStart (startup / compact / resume) 协议键集校验且不写孤儿 recovery-context/*.md
                recovery.append_user_prompt(state_dir, "codex-s1", "保持二阶迎风能量稳定")
                recovery.append_user_prompt(state_dir, "claude-s1", "核查奇异雅可比单元")
                for cli, sid in (("codex", "codex-s1"), ("claude", "claude-s1")):
                    for src in ("startup", "compact", "resume"):
                        rc, out = _invoke_hook_main(cli, "SessionStart", {"session_id": sid, "source": src, "cwd": str(cwd)}, state_dir)
                        self.assertEqual(rc, 0)
                        obj = json.loads(out)
                        self.assertEqual(set(obj.keys()), {"hookSpecificOutput"})
                        hso = obj["hookSpecificOutput"]
                        self.assertEqual(set(hso.keys()), {"hookEventName", "additionalContext"})
                        self.assertEqual(hso["hookEventName"], "SessionStart")
                        self.assertIn("`B-1`", hso["additionalContext"])
                        if src in ("compact", "resume"):
                            self.assertIn("本会话用户原话", hso["additionalContext"])
                    self.assertFalse((state_dir / "recovery-context").exists())
                # 3. Antigravity SessionStart / PreInvocation / Stop 协议键集校验（满 28 步工具回合 Stop 仍 100% 零阻断输出 {}\n）
                tp = root / "agy_28.jsonl"
                rows = [json.dumps({"type": "USER_INPUT", "content": "第1轮：检查网格正交性"})]
                rows.extend(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": f"t_{i}"}]}) for i in range(28))
                rows.append(json.dumps({"type": "PLANNER_RESPONSE", "response": "请确认下一步："}))
                tp.write_text("\n".join(rows) + "\n", encoding="utf-8")
                rc_pi, out_pi = _invoke_hook_main(
                    "antigravity",
                    "PreInvocation",
                    {
                        "conversationId": "agy-p1",
                        "workspacePaths": [str(cwd)],
                        "transcriptPath": str(tp),
                        "invocationNum": 0,
                        "lastUserInput": "检查网格正交性",
                    },
                    state_dir,
                )
                self.assertEqual(rc_pi, 0)
                obj_pi = json.loads(out_pi)
                self.assertEqual(set(obj_pi.keys()), {"injectSteps"})
                self.assertIn("`B-1`", obj_pi["injectSteps"][0]["systemMessage"]["systemMessage"])
                # 第二次常规 PreInvocation 无新 CHECKPOINT，保护缓存输出 {}\n
                rc_pi2, out_pi2 = _invoke_hook_main(
                    "antigravity",
                    "PreInvocation",
                    {
                        "conversationId": "agy-p1",
                        "workspacePaths": [str(cwd)],
                        "transcriptPath": str(tp),
                        "invocationNum": 0,
                        "lastUserInput": "继续核查边界层",
                    },
                    state_dir,
                )
                self.assertEqual((rc_pi2, out_pi2), (0, "{}\n"))
                # 28 步工具且末尾带冒号仍 100% 零阻断放行
                rc_st, out_st = _invoke_hook_main(
                    "antigravity",
                    "Stop",
                    {
                        "conversationId": "agy-p1",
                        "workspacePaths": [str(cwd)],
                        "transcriptPath": str(tp),
                        "stepCount": 28,
                        "finalModelOutput": "请确认下一步：",
                    },
                    state_dir,
                )
                self.assertEqual((rc_st, out_st), (0, "{}\n"))
                # 追加新 CHECKPOINT 后触发恢复且置顶 REJECT 告警
                rdir = core.local_state_receipt_dir(cwd, create=True)
                assert rdir is not None
                (rdir / "20261225_100000_rcpt-veto-99.final.json").write_text(
                    json.dumps({"receipt_id": "rcpt-veto-99", "review_decision_token": "REJECT", "exit_code": 2, "summary": "发现通量雅可比符号反转。"}),
                    encoding="utf-8",
                )
                with tp.open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps({"type": "CHECKPOINT", "step_index": 64}) + "\n")
                rc_cp, out_cp = _invoke_hook_main(
                    "antigravity",
                    "PreInvocation",
                    {"conversationId": "agy-p1", "workspacePaths": [str(cwd)], "transcriptPath": str(tp), "invocationNum": 1},
                    state_dir,
                )
                self.assertEqual(rc_cp, 0)
                cp_txt = json.loads(out_cp)["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertTrue(cp_txt.startswith(recovery.RECEIPT_ALERT_MARKER))
                self.assertLess(cp_txt.index("rcpt-veto-99"), cp_txt.index("### 课题基准声明"))
                self.assertIn("继续核查边界层", cp_txt)

    def test_windows_breakaway_job_fallback_and_single_instance_on_stop(self) -> None:
        cmd = ["python.exe", "-I", "-B", "-X", "utf8", "cae_history.py", "on-stop"]
        primary_expected = (
            uguard_hook._WIN_CREATE_BREAKAWAY_FROM_JOB
            | uguard_hook._WIN_CREATE_NEW_PROCESS_GROUP
            | uguard_hook._WIN_DETACHED_PROCESS
        )
        fallback_expected = uguard_hook._WIN_CREATE_NEW_PROCESS_GROUP | uguard_hook._WIN_DETACHED_PROCESS
        # 1. Windows 首选带 CREATE_BREAKAWAY_FROM_JOB 启动成功
        with (mock.patch.object(uguard_hook.os, "name", "nt"), mock.patch.object(uguard_hook.subprocess, "Popen") as mp_ok):
            mp_ok.return_value = SimpleNamespace(pid=43210)
            proc = uguard_hook._spawn_detached_on_stop(cmd)
            self.assertIsNotNone(proc)
            mp_ok.assert_called_once_with(
                cmd,
                creationflags=primary_expected,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        # 2. 宿主 Job Object 禁止 breakaway 抛出 winerror=5 / PermissionError 时自动回退脱离控制台启动
        win_err5 = PermissionError(errno.EACCES, "Access is denied")
        win_err5.winerror = 5  # type: ignore[attr-defined]
        fallback_proc = SimpleNamespace(pid=43211)
        with (
            mock.patch.object(uguard_hook.os, "name", "nt"),
            mock.patch.object(uguard_hook.subprocess, "Popen", side_effect=[win_err5, fallback_proc]) as mp_fb,
        ):
            proc = uguard_hook._spawn_detached_on_stop(cmd)
            self.assertIs(proc, fallback_proc)
            self.assertEqual(mp_fb.call_count, 2)
            self.assertEqual(mp_fb.call_args_list[0].kwargs["creationflags"], primary_expected)
            self.assertEqual(mp_fb.call_args_list[1].kwargs["creationflags"], fallback_expected)
        # 3. 单实例存活 PID 互斥、重复风暴节流与插件安装目录工作区隔离
        with tempfile.TemporaryDirectory(prefix="test-l1-onstop-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            ws = root / "workspace"
            ws.mkdir()
            hist_dir = root / "hist"
            hist_dir.mkdir()
            (hist_dir / "config.json").write_text('{"enabled": true}\n', encoding="utf-8")
            fake_cli = root / "cae_history.py"
            fake_cli.write_text("# stub\n", encoding="utf-8")
            if os.name != "nt":
                os.chmod(root, 0o755)
                os.chmod(fake_cli, 0o755)
            plugin_root = uguard_hook.HOOKS_DIR.parent
            env_iso = {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "UGUARD_HISTORY_STATE_DIR": str(hist_dir)}
            with (
                mock.patch.dict(os.environ, env_iso, clear=False),
                mock.patch.object(uguard_hook, "_find_history_cli", return_value=fake_cli),
                mock.patch.object(uguard_hook.os, "getcwd", return_value=str(plugin_root)),
                mock.patch.object(uguard_hook, "_spawn_detached_on_stop") as mock_spawn,
            ):
                # 无 workspacePaths 且无转录路径时拒绝把插件安装目录传给 on-stop
                self.assertFalse(uguard_hook._trigger_history_stop("antigravity", {"sessionId": "agy-plug"}, state_dir=state_dir))
                mock_spawn.assert_not_called()
                # workspacePaths 含不安全或不存在首项及插件目录时，自动选取首个有效安全本地工作区目录
                picked_ws = transcript.resolve_workspace_cwd(
                    {"workspacePaths": ["../unsafe", str(root / "missing_ws"), str(plugin_root), str(ws)]},
                    plugin_root=plugin_root,
                )
                self.assertEqual(picked_ws, ws)
                # 提供 workspacePaths 时优先提取真实工作区并单实例去重
                mock_spawn.return_value = SimpleNamespace(pid=os.getpid())
                p_stop = {"sessionId": "agy-live", "workspacePaths": [str(ws)], "stepCount": 4, "finalModelOutput": "完成"}
                self.assertTrue(uguard_hook._trigger_history_stop("antigravity", p_stop, state_dir=state_dir))
                self.assertEqual(mock_spawn.call_count, 1)
                # 同一会话前序后台 PID 仍存活时，并发或紧随其后的 Stop 立即非阻塞跳过
                p_stop_next = {**p_stop, "stepCount": 5}
                self.assertFalse(uguard_hook._trigger_history_stop("antigravity", p_stop_next, state_dir=state_dir))
                self.assertEqual(mock_spawn.call_count, 1)

    def test_posix_uid_zero_privilege_escalation_blocked(self) -> None:
        script = Path("/opt/uguard/skills/cae-history/scripts/cae_history.py")
        def _fake_stat(uid: int, mode: int) -> SimpleNamespace:
            return SimpleNamespace(st_uid=uid, st_mode=mode)
        cases = (
            # (euid, file_uid, file_mode, dir_uid, dir_mode, expected_ok)
            (0, 1000, stat.S_IFREG | 0o755, 0, stat.S_IFDIR | 0o755, False),
            (0, 0, stat.S_IFREG | 0o775, 0, stat.S_IFDIR | 0o755, False),
            (0, 0, stat.S_IFREG | 0o757, 0, stat.S_IFDIR | 0o755, False),
            (0, 0, stat.S_IFREG | 0o755, 1000, stat.S_IFDIR | 0o755, False),
            (0, 0, stat.S_IFREG | 0o755, 0, stat.S_IFDIR | 0o777, False),
            (0, 0, stat.S_IFREG | 0o755, 0, stat.S_IFDIR | 0o755, True),
            (1000, 1000, stat.S_IFREG | 0o755, 1000, stat.S_IFDIR | 0o700, True),
            (1000, 0, stat.S_IFREG | 0o755, 0, stat.S_IFDIR | 0o755, True),
            (1000, 1001, stat.S_IFREG | 0o755, 1000, stat.S_IFDIR | 0o755, False),
            (1000, 1000, stat.S_IFLNK | 0o755, 1000, stat.S_IFDIR | 0o755, False),
        )
        for euid, f_uid, f_mode, d_uid, d_mode, expected in cases:
            with self.subTest(euid=euid, f_uid=f_uid, f_mode=oct(f_mode), d_uid=d_uid, d_mode=oct(d_mode)):
                stats = [_fake_stat(f_uid, f_mode), _fake_stat(d_uid, d_mode)]
                with (
                    mock.patch.object(uguard_hook.os, "name", "posix"),
                    mock.patch.object(uguard_hook.os, "geteuid", create=True, return_value=euid),
                    mock.patch.object(Path, "lstat", side_effect=stats),
                ):
                    self.assertIs(uguard_hook._verify_posix_script_ownership(script), expected)

    def test_posix_live_fs_script_ownership(self) -> None:
        if os.name == "nt":
            self._platform_skip("Windows NTFS 不具备 POSIX uid/0o022 权限位语义")
        with tempfile.TemporaryDirectory(prefix="test-l1-posix-own-") as tmp:
            pdir = Path(tmp) / "scripts"
            pdir.mkdir(mode=0o755)
            os.chmod(pdir, 0o755)
            script = pdir / "cae_history.py"
            script.write_text("# ok\n", encoding="utf-8")
            os.chmod(script, 0o755)
            self.assertTrue(uguard_hook._verify_posix_script_ownership(script))
            os.chmod(script, 0o777)
            self.assertFalse(uguard_hook._verify_posix_script_ownership(script))
            os.chmod(script, 0o755)
            os.chmod(pdir, 0o777)
            self.assertFalse(uguard_hook._verify_posix_script_ownership(script))

    def test_antigravity_product_log_dirs_subagent_and_session_isolation(self) -> None:
        for prod in ("antigravity", "antigravity-cli", "antigravity-ide"):
            sample = f"/workspace/.gemini/{prod}/brain/sess-101/.system_generated/logs/transcript.jsonl"
            self.assertTrue(transcript.is_antigravity_session_log_path(sample), prod)
        with tempfile.TemporaryDirectory(prefix="test-l1-agy-dirs-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            gem_home = root / ".gemini"
            for idx, prod in enumerate(("antigravity", "antigravity-cli", "antigravity-ide"), start=1):
                sid = f"agy-prod-{idx}"
                tp = gem_home / prod / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl"
                tp.parent.mkdir(parents=True, exist_ok=True)
                tp.write_text(json.dumps({"type": "USER_INPUT", "sessionId": sid, "content": f"来自 {prod} 的指令"}) + "\n", encoding="utf-8")
                found = transcript.resolve_payload_transcript_path(
                    {"sessionId": sid, "hookEventName": "SessionStart"},
                    client="antigravity",
                    gemini_home=gem_home,
                )
                self.assertEqual(found, tp)
            # 子代理与嵌套深度在顶层一刀短路为 {} / {}\n
            with mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "1"}, clear=False):
                self.assertEqual(_invoke_hook_main("codex", "UserPromptSubmit", {"session_id": "s1", "prompt": "x"}, state_dir), (0, "{}\n"))
            sub_pay = {"conversationId": "sub-1", "rootConversationId": "root-1", "lastUserInput": "内部子任务"}
            with mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0"}, clear=False):
                self.assertEqual(uguard_hook.dispatch("antigravity", "PreInvocation", sub_pay, state_dir), {})
                self.assertEqual(uguard_hook.dispatch("antigravity", "Stop", sub_pay, state_dir), {})
            # 会话状态严格按 session_id 隔离（含 Windows 大小写敏感碰撞隔离）
            for sid, text, cp_step in (("sess_alpha", "仅处理甲分区", 7), ("SESS_ALPHA", "仅处理乙分区", 19)):
                self.assertTrue(recovery.append_user_prompt(state_dir, sid, text))
                recovery.save_phase_anchor_state(state_dir, sid, {"last_checkpoint_step": cp_step})
            for sid, text, cp_step in (("sess_alpha", "仅处理甲分区", 7), ("SESS_ALPHA", "仅处理乙分区", 19)):
                self.assertEqual([r["content"] for r in recovery.load_recorded_user_words(state_dir, sid)], [text])
                st = recovery.load_phase_anchor_state(state_dir, sid)
                self.assertEqual(st["session_id"], sid)
                self.assertEqual(st["last_checkpoint_step"], cp_step)

    def test_codex_zstd_sqlite_shards_cursor_and_credential_masking(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-codex-zst-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            codex_home = root / ".codex"
            sess_dir = codex_home / "sessions" / "2026" / "12"
            sess_dir.mkdir(parents=True)
            # 1. Codex .jsonl.zst 流式读取与 <sid>_<epoch> 续接分片去重合并
            s1 = sess_dir / "rollout-2026-12-25T08-00-00-thr-zst.jsonl.zst"
            s2 = sess_dir / "rollout-2026-12-25T09-00-00-thr-zst_ep2.jsonl"
            with zstd.open(s1, "wb") as zfp:
                zfp.write(
                    (
                        json.dumps({"type": "event_msg", "thread_id": "thr-zst", "payload": {"type": "user_message", "message": "第一轮：核对离散质量守恒"}})
                        + "\n"
                    ).encode("utf-8")
                )
            s2.write_text(
                "\n".join([
                    json.dumps({"type": "event_msg", "thread_id": "thr-zst", "payload": {"type": "user_message", "message": "第一轮：核对离散质量守恒"}}),
                    json.dumps({"type": "event_msg", "thread_id": "thr-zst_ep2", "payload": {"type": "user_message", "message": "第二轮：检查高马赫数激波正性"}}),
                ]) + "\n",
                encoding="utf-8",
            )
            merged_words = recovery.resolve_user_words({"session_id": "thr-zst", "transcript_path": str(s2)}, client="codex", state_dir=state_dir)
            self.assertEqual([w["content"] for w in merged_words], ["第一轮：核对离散质量守恒", "第二轮：检查高马赫数激波正性"])
            for w in merged_words:
                self.assertNotEqual(w.get("source"), "两处同文")
                self.assertNotIn("order_uncertain", w)
            # 2. Codex SQLite 只读快照恢复（不改动原库时间戳）
            db = codex_home / "thread_history_1.sqlite"
            conn = sqlite3.connect(db)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE thread_items (thread_id TEXT, rollout_ordinal INTEGER, item_json TEXT)")
            conn.execute(
                "INSERT INTO thread_items VALUES (?, ?, ?)",
                ("thr-sql", 1, json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "验证网格加密二阶收敛"}})),
            )
            conn.commit()
            conn.close()
            mtime_before = db.stat().st_mtime_ns
            sql_words = transcript.extract_codex_sqlite_user_words("thr-sql", codex_home=codex_home)
            self.assertEqual([w["content"] for w in sql_words], ["验证网格加密二阶收敛"])
            self.assertEqual(db.stat().st_mtime_ns, mtime_before)
            # 3. 增量游标 O(1) 复用与截断重置
            inc_tp = root / "inc.jsonl"
            inc_tp.write_text(
                "\n".join([json.dumps({"type": "USER_INPUT", "content": "核对通量"}), json.dumps({"type": "CHECKPOINT", "step_index": 12})]) + "\n",
                encoding="utf-8",
            )
            a1 = transcript.inspect_turn_activity(inc_tp)
            self.assertEqual((a1["user_turn_count"], a1["latest_checkpoint_step"]), (1, 12))
            with mock.patch.object(Path, "open", side_effect=AssertionError("未变化文件不应重读")):
                a_cached = transcript.inspect_turn_activity(inc_tp, prev_cursor=a1)
            self.assertEqual(a_cached["latest_checkpoint_step"], 12)
            inc_tp.write_text(json.dumps({"type": "USER_INPUT", "content": "重置后首轮"}) + "\n", encoding="utf-8")
            a_reset = transcript.inspect_turn_activity(inc_tp, prev_cursor=a1)
            self.assertTrue(a_reset["cursor_reset"])
            self.assertEqual(a_reset["latest_checkpoint_step"], -1)
            # 4. 窄域高置信凭据掩码与零误伤（不硬编码触发静态隐私扫描的令牌字面量）
            fake_sk = "sk-" + ("A9b8" * 7)
            fake_ghp = "ghp_" + ("K7m2" * 9)
            fake_pem = "-----BEGIN" + " RSA PRIVATE KEY-----\nMIIBOgIBAAJBA\n-----END" + " RSA PRIVATE KEY-----"
            raw_sec = (
                f"令牌 {fake_sk} 与 {fake_ghp}，私钥 {fake_pem}，"
                "连接 https://solver:MyS3cret!@db.internal:5432/cfd --api-key SuperTok99 "
                "同时保留类型注解 password: str 与公式 p_inf = 1e5。"
            )
            masked = recovery.mask_sensitive_user_text(raw_sec)
            self.assertNotIn(fake_sk, masked)
            self.assertNotIn(fake_ghp, masked)
            self.assertNotIn("MIIBOgIBAAJBA", masked)
            self.assertNotIn("MyS3cret!", masked)
            self.assertNotIn("SuperTok99", masked)
            self.assertIn("password: str", masked)
            self.assertIn("p_inf = 1e5", masked)
            # 5. append_user_prompt 落盘前强制脱敏校验（直接检查磁盘 .jsonl 原始字节零明文凭据残留）
            fake_proj_sk = "sk-proj-" + ("M8n7" * 6)
            sid_mask = "sess_prompt_disk_mask"
            self.assertTrue(recovery.append_user_prompt(state_dir, sid_mask, f"请排查密钥{fake_proj_sk}在配置中的引用"))
            disk_jsonl = state_dir / "user-words" / f"{sid_mask}.jsonl"
            self.assertTrue(disk_jsonl.is_file())
            raw_disk_bytes = disk_jsonl.read_bytes()
            self.assertNotIn(fake_proj_sk.encode("utf-8"), raw_disk_bytes)
            self.assertIn(recovery.REDACTED_SECRET_TOKEN.encode("utf-8"), raw_disk_bytes)

    def test_private_key_masking_per_record(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        for label in ("openssh private key", "PGP PRIVATE KEY BLOCK", "RSA-PSS SHA-256 PRIVATE KEY"):
            block = f"-----begin {label}-----\nhidden\n-----end {label.upper()}-----"
            self.assertEqual(mask(f"前文{block}后文"), f"前文{tag}后文")
        broken = "-----BEGIN" + " RSA PRIVATE KEY-----\nhidden\n-----END EC PRIVATE KEY-----\nhidden-tail"
        marker = tag + "[UNCLOSED_PRIVATE_KEY]"
        self.assertEqual(mask(broken + "\n-----END RSA PRIVATE KEY-----"), tag)
        window = recovery._format_user_window([
            {"source": "--token=hidden", "question": broken, "content": "首轮" + broken},
            {"content": "独立后轮"},
        ], 1024)
        self.assertIn("首轮" + marker, window)
        self.assertEqual(window.count(marker), 2)
        self.assertIn("独立后轮", window)
        self.assertNotIn("hidden", window)
        receipts = [{"receipt_id": broken, "target": "--secret=hidden", "exit_code": 5, "summary": "保留摘要"}]
        for text in (recovery.build_top_receipt_alert(receipts), recovery._format_receipts_section(receipts, [broken])):
            self.assertIn(marker, text)
            self.assertIn("保留摘要", text)
            self.assertNotIn("hidden", text)

    def test_credential_masking_and_python_annotations(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        for prefix in ("Authorization: Bearer ", "Bearer "):
            self.assertEqual(mask(prefix + "Ab9-" * 4), prefix + tag)
        short = "Bearer " + "x" * 15
        self.assertEqual(mask(short), short)
        options = ("api-key", "token", "password", "secret", "client-secret", "access-token")
        for name in options:
            for sep in ("=", " "):
                prefix = f"--{name}{sep}"
                self.assertEqual(mask(prefix + "demo"), prefix + tag)
        query = "?token=demo&api_key=demo&password=demo&secret=demo&access_token=demo&client_secret=demo&keep=1#ok"
        self.assertEqual(mask(query), query.replace("demo", tag))
        hints = ("password: typing.Optional[str]", "password: tuple[str, int]", "password: str | None",
                 "passwd: Annotated[str, ...]", "password: Sequence[str]")
        for hint in hints:
            self.assertEqual(mask(hint), hint)
            self.assertEqual(mask(f"`{hint}`"), f"`{hint}`")
        for pair in ('"password": "MySecret"', "password=MySecret", "password: MyS3cret!99"):
            self.assertEqual(mask(pair), pair.replace("MySecret", tag).replace("MyS3cret!99", tag))

    def test_password_annotation_boundaries_and_sshpass(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        for value in (
            "pass:S3cret!99", "str=MyS3cret!99", "str = 'MyS3cret!99'",
            "int|MyS3cret!99", "pass`S3cret!99",
        ):
            with self.subTest(value=value):
                self.assertEqual(mask("password: " + value), "password: " + tag)
        self.assertEqual(mask("执行sshpass -p Secret"), "执行sshpass -p " + tag)
        signature = "def f(password: typing.Optional[str] = None, passwd: tuple[str, int] | None = None)"
        self.assertEqual(mask(signature), signature)

    def test_password_quoted_token_boundaries(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        for text in (
            "password: Optional[str]`S3cret!99",
            "`password: str | None`S3cret!99",
            "password: int | pass`S3cret!99",
            "password: str = `S3cret!99",
            'password: str = "S3cret!99',
        ):
            with self.subTest(text=text):
                masked = mask(text)
                self.assertNotIn("S3cret", masked)
                self.assertEqual(masked, text[:text.index(": ") + 2] + tag)
        for quote in ("'", '"', "`"):
            with self.subTest(quote=quote):
                self.assertEqual(mask(f"password: str = {quote}a b{quote}S3cret!99)， 后文"), f"password: {tag})， 后文")
                self.assertEqual(mask(f"password: str = {quote}a b S3cret!99\r\n下行"), f"password: {tag}\r\n下行")
                self.assertEqual(mask(f"password={quote}a b{quote}S3cret!99 后文"), f"password={tag} 后文")
                self.assertEqual(mask(f"password: {quote}a b S3cret!99\n下行"), f"password: {tag}\n下行")
        self.assertEqual(mask('password="a",passwd="b"'), f'password="{tag}",passwd="{tag}"')
        example = "保留 `password: str | None` 与 def f(password: Optional[str] = None):"
        self.assertEqual(mask(example), example)
        for sep in ",.;:!?，。；：！？、)]}":
            hint = f"`password: str`{sep}后文"
            self.assertEqual(mask(hint), hint)

    def test_credentials_after_chinese_text(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        self.assertEqual(mask("请求Bearer Tok_Abcdef1234567890"), "请求Bearer " + tag)
        self.assertEqual(mask("参数--api-key=Key_9876543210abcdef"), "参数--api-key=" + tag)
        self.assertEqual(mask("地址https://api.local/run?token=UrlTok_123456789"), "地址https://api.local/run?token=" + tag)

    def test_compaction_and_saturation_recovery_coordinator_duty_reminder(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-coord-duty-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text(
                "# 基准\n\n## 一、研究命题与前提假设\n- 守恒检验\n\n## 二、当前数据批次与基准文件索引\n- `B-2026`\n\n## 三、工作表示、实现约定与适用边界\n- 状态回退\n\n## 四、已否决方案与待抽提反例\n- `OLD-X`\n",
                encoding="utf-8",
            )
            env_iso = {
                "UGUARD_PEER_DEPTH": "0",
                "CAE_HARNESS_DEPTH": "0",
                "UGUARD_RECEIPT_STATE_DIR": str(root / "rcpts"),
                "UGUARD_HISTORY_STATE_DIR": str(root / "no-hist"),
            }
            with mock.patch.dict(os.environ, env_iso, clear=False):
                # 1. 日常未压缩轮次（startup 与普通提交）不注入压缩恢复职责提醒，保持零额外开销
                rc_st, out_st = _invoke_hook_main(
                    "codex",
                    "SessionStart",
                    {"session_id": "codex-coord-1", "source": "startup", "cwd": str(cwd)},
                    state_dir,
                )
                self.assertEqual(rc_st, 0)
                startup_ctx = json.loads(out_st)["hookSpecificOutput"]["additionalContext"]
                self.assertIn("`B-2026`", startup_ctx)
                self.assertNotIn("禁止亲自循环编辑大文件", startup_ctx)

                rc_u1, out_u1 = _invoke_hook_main(
                    "codex",
                    "UserPromptSubmit",
                    {"session_id": "codex-coord-1", "cwd": str(cwd), "prompt": "核查通量模块行号"},
                    state_dir,
                )
                self.assertEqual((rc_u1, out_u1), (0, "{}\n"))

                # 2. 压缩后恢复（compact / resume 与 SessionRestoreAfterCompaction）必须包含主会话统筹职责保持提醒
                for src in ("compact", "resume"):
                    rc_cp, out_cp = _invoke_hook_main(
                        "codex",
                        "SessionStart",
                        {"session_id": "codex-coord-1", "source": src, "cwd": str(cwd)},
                        state_dir,
                    )
                    self.assertEqual(rc_cp, 0)
                    cp_ctx = json.loads(out_cp)["hookSpecificOutput"]["additionalContext"]
                    self.assertIn("禁止亲自循环编辑大文件", cp_ctx)
                    self.assertIn("短分片委派子代理", cp_ctx)

                # 3. Antigravity 未发生新 CHECKPOINT 的高水位轮次：systemMessage 保持空串，仅渲染 metadata.user_markdown
                agy_tp = root / "agy_sat.jsonl"
                agy_sid = "agy-coord-sat"
                recovery.save_phase_anchor_state(state_dir, agy_sid, {"anchors_injected": True})
                sat_rows = [json.dumps({"type": "USER_INPUT", "sessionId": agy_sid, "content": "首轮现场核查"})]
                sat_rows.append(json.dumps({"type": "PLANNER_RESPONSE", "sessionId": agy_sid, "inputTokens": 380000, "tool_calls": [{"name": "read_file"}]}))
                agy_tp.write_text("\n".join(sat_rows) + "\n", encoding="utf-8")
                rc_a0, out_a0 = _invoke_hook_main(
                    "antigravity",
                    "PreInvocation",
                    {"conversationId": agy_sid, "workspacePaths": [str(cwd)], "transcriptPath": str(agy_tp), "invocationNum": 0, "lastUserInput": "首轮现场核查"},
                    state_dir,
                )
                self.assertEqual(rc_a0, 0)
                msg_a0 = json.loads(out_a0)["injectSteps"][0]["systemMessage"]
                self.assertEqual(msg_a0["systemMessage"], "")
                self.assertIn("user-guard 会话提醒", msg_a0["metadata"]["user_markdown"])

                # 4. Antigravity 新 CHECKPOINT 压缩恢复（含第 2 次压缩同步触发 metadata.user_markdown）：契约完整保留且注入职责提醒
                with agy_tp.open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps({"type": "CHECKPOINT", "sessionId": agy_sid, "step_index": 10}) + "\n")
                    fp.write(json.dumps({"type": "CHECKPOINT", "sessionId": agy_sid, "step_index": 20}) + "\n")
                rc_acp, out_acp = _invoke_hook_main(
                    "antigravity",
                    "PreInvocation",
                    {"conversationId": agy_sid, "workspacePaths": [str(cwd)], "transcriptPath": str(agy_tp), "invocationNum": 1},
                    state_dir,
                )
                self.assertEqual(rc_acp, 0)
                msg_acp = json.loads(out_acp)["injectSteps"][0]["systemMessage"]
                self.assertIn("禁止亲自循环编辑大文件", msg_acp["systemMessage"])
                self.assertIn("短分片委派子代理", msg_acp["systemMessage"])
                self.assertIn("已压缩 2 次", msg_acp["metadata"]["user_markdown"])

                # 5. Codex / Claude 高水位饱和提醒同样包含主会话统筹调度提醒
                codex_tp = root / "codex_sat.jsonl"
                codex_sid = "codex-sat-1"
                codex_tp.write_text(
                    "\n".join([
                        json.dumps({"type": "USER_INPUT", "session_id": codex_sid, "content": "执行长回归检查"}),
                        json.dumps({"type": "event_msg", "thread_id": codex_sid, "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": 370000}}}}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                recovery.save_phase_anchor_state(state_dir, codex_sid, {"anchors_injected": True})
                rc_cs, out_cs = _invoke_hook_main(
                    "codex",
                    "UserPromptSubmit",
                    {"session_id": codex_sid, "cwd": str(cwd), "transcript_path": str(codex_tp), "prompt": "继续排查"},
                    state_dir,
                )
                self.assertEqual(rc_cs, 0)
                sat_ctx = json.loads(out_cs)["hookSpecificOutput"]["additionalContext"]
                self.assertIn(recovery.SESSION_HEALTH_MARKER, sat_ctx)
                self.assertIn("禁止亲自循环编辑大文件", sat_ctx)

if __name__ == "__main__":
    unittest.main()

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""session_context_loader.py - 三端统一会话上下文注入与三源压缩回看微内核 (user-guard)。

职责：
1. SessionStart(compact/resume) 与 PostCompact 事件触发时执行三源压缩记忆置顶回看：
   - 用户对话源 (历轮用户原话，预算 ~4,000 字符)
   - 主对话源 (主会话决策与课题锚点 .cae/project_anchors.md，预算 ~1,500 字符)
   - 子代理源 (工兵回执 subagent_receipts/*.json 容错解析，预算 ~2,000 字符)
   - 刚性总字符上限 <= 8,000 字符；
2. Antigravity / Codex / Claude Code 三端统一生命周期注入；
3. 微内核文件尺寸刚性限制 <= 45 KB (46,080 字节)，纯 Python 3.11+ 标准库。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

import user_words

user_words.ensure_utf8_stdio()

# 字符预算定义 (刚性总字符上限 <= 8,000)
MAX_TOTAL_BUDGET = 8000
BUDGET_USER_WORDS = 4000
BUDGET_ANCHORS = 1500
BUDGET_RECEIPTS = 2000


def _resolve_loader_policy(client: str = "") -> Dict[str, Any]:
    """返回当前会话加载器的字符配额策略。"""
    return {
        "inline_total_chars": MAX_TOTAL_BUDGET,
        "user_words_chars": BUDGET_USER_WORDS,
        "anchors_chars": BUDGET_ANCHORS,
        "receipts_chars": BUDGET_RECEIPTS,
    }


def _collect_subagent_receipt_summaries(work_dir: Path) -> List[str]:
    """从 subagent_receipts/ 目录读取有效回执，损坏文件安全容错跳过。"""
    receipts_dir = work_dir / "subagent_receipts"
    if not receipts_dir.is_dir():
        return []

    summaries: List[str] = []
    # 扫描目录下所有 .json 文件
    try:
        json_files = sorted(
            [f for f in receipts_dir.iterdir() if f.is_file() and f.suffix.lower() == ".json"],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return []

    for fpath in json_files[:12]:
        try:
            content = fpath.read_text(encoding="utf-8").strip()
            if not content:
                continue
            data = json.loads(content)
            if not isinstance(data, dict):
                continue
            rcpt_id = data.get("receipt_id") or fpath.stem
            target = data.get("target") or "subagent"
            code = data.get("exit_code", 0)
            summary = str(data.get("summary") or "").strip()
            status = "成功" if code == 0 else f"异常(退出码 {code})"
            summaries.append(f"- [{target}] {rcpt_id} ({status}): {summary}")
        except Exception:
            # 容错跳过损坏或无法解析的文件
            continue

    return summaries


def build_compaction_context(work_dir: Path, payload: Dict[str, Any]) -> str:
    """构建三源压缩记忆恢复置顶注入内容，总长 <= 8,000 字符。"""
    sections: List[str] = []

    # 1. 用户对话源 (~4,000 字符)
    user_words_section = _extract_user_words_section(work_dir, payload, max_chars=BUDGET_USER_WORDS)
    sections.append(user_words_section)

    # 2. 主对话源与课题锚点 (~1,500 字符)
    anchors_section = user_words.load_project_anchors_block(work_dir)
    if len(anchors_section) > BUDGET_ANCHORS:
        anchors_section = anchors_section[:BUDGET_ANCHORS - 20] + "\n... [课题锚点内容已折叠]"
    sections.append(anchors_section)

    # 3. 子代理源 (~2,000 字符)
    receipt_summaries = _collect_subagent_receipt_summaries(work_dir)
    if receipt_summaries:
        receipt_body = "\n".join(receipt_summaries)
        if len(receipt_body) > BUDGET_RECEIPTS:
            receipt_body = receipt_body[:BUDGET_RECEIPTS - 20] + "\n... [部分回执已折叠]"
        receipts_section = f"### 子代理执行摘要\n{receipt_body}"
    else:
        receipts_section = user_words.load_subagent_receipts_summary(work_dir, max_chars=BUDGET_RECEIPTS)
    sections.append(receipts_section)

    # 组合并确保总预算约束
    header = "【user-guard 三源压缩记忆恢复】\n本轮处于压缩后会话恢复阶段，以下为经过验证的真实历史上下文："
    full_context = header + "\n\n" + "\n\n---\n\n".join(sections)

    if len(full_context) > MAX_TOTAL_BUDGET:
        full_context = full_context[:MAX_TOTAL_BUDGET - 30] + "\n\n... [超长上下文截断]"

    return full_context


def _extract_user_words_section(work_dir: Path, payload: Dict[str, Any], max_chars: int = BUDGET_USER_WORDS) -> str:
    """提取历轮用户原话板块。"""
    transcript_path = payload.get("transcript_path") or payload.get("transcript")
    records: List[Dict[str, Any]] = []

    if transcript_path:
        p = Path(transcript_path)
        if p.is_file():
            records = user_words.extract_user_words(p)

    if not records:
        # 尝试从状态目录已有 *_user_words.md 读取
        sid = str(payload.get("session_id") or payload.get("conversationId") or "")
        state_dir_str = str(payload.get("stateDir") or os.environ.get("USER_GUARD_STATE_DIR") or "")
        if sid and state_dir_str:
            uw_md = Path(state_dir_str) / f"{sid}_user_words.md"
            if uw_md.is_file():
                try:
                    content = uw_md.read_text(encoding="utf-8").strip()
                    if content:
                        return content[:max_chars]
                except OSError:
                    pass

    if records:
        formatted = user_words.format_user_words_markdown(records)
        if len(formatted) > max_chars:
            formatted = formatted[-max_chars:]
            formatted = "### 用户对话历史\n... [较早轮次已折叠]\n" + formatted
        return formatted

    # 若未找到历史记录，输出规范占位
    return "### 用户对话历史\n（会话历轮原话已完成压缩，当前处于首轮恢复或暂无外置记录）"


def handle_context_check(payload: Dict[str, Any], event_name: str = "SessionStart") -> Dict[str, Any]:
    """统一生命周期上下文注入处理器 (支持 Antigravity / Claude / Codex)。"""
    source = str(payload.get("source") or "").strip().lower()
    cwd_str = str(payload.get("cwd") or os.getcwd())
    work_dir = Path(cwd_str)

    is_compact = source in ("compact", "resume", "postcompact", "restore") or event_name == "PostCompact"

    if is_compact:
        context_text = build_compaction_context(work_dir, payload)
        return {
            "hookSpecificOutput": {
                "hookEventName": event_name,
                "additionalContext": context_text,
            },
            "systemMessage": context_text,
        }

    # 首次启动或正常轮次：轻量注入课题锚点
    anchors = user_words.load_project_anchors_block(work_dir)
    if "（当前工作区暂无" in anchors:
        return {}

    return {
        "hookSpecificOutput": {
            "hookEventName": event_name,
            "additionalContext": anchors,
        },
        "systemMessage": anchors,
    }


def handle_session_start(payload: Dict[str, Any]) -> Dict[str, Any]:
    """SessionStart 入口封装。"""
    return handle_context_check(payload, event_name="SessionStart")


def handle_codex_session_start(
    payload: Dict[str, Any],
    state_dir_str: str = "",
    log_path_str: str = "",
) -> Dict[str, Any]:
    """Codex SessionStart 专注入库。"""
    res = handle_context_check({**payload, "stateDir": state_dir_str, "_client": "codex"}, event_name="SessionStart")
    return res


def handle_claude_session_start(
    payload: Dict[str, Any],
    state_dir_str: str = "",
    log_path_str: str = "",
) -> Dict[str, Any]:
    """Claude Code SessionStart 专注入库。"""
    res = handle_context_check({**payload, "stateDir": state_dir_str, "_client": "claude"}, event_name="SessionStart")
    return res


def consume_native_initial_anchors_once(
    payload: Dict[str, Any],
    state_dir: Optional[Path] = None,
    client: str = "",
) -> str:
    """在 UserPromptSubmit 时仅注入一次课题锚点，避免后续多轮重复堆砌。"""
    sid = str(payload.get("session_id") or payload.get("conversationId") or "")
    if not sid:
        return ""
    st_dir = state_dir or (HOOKS_DIR / "state")
    flag_file = st_dir / f"{sid}_anchors_injected.flag"
    if flag_file.is_file():
        return ""

    cwd = Path(str(payload.get("cwd") or os.getcwd()))
    anchors = user_words.load_project_anchors_block(cwd)
    if "（当前工作区暂无" in anchors:
        return ""

    try:
        st_dir.mkdir(parents=True, exist_ok=True)
        flag_file.write_text("1", encoding="utf-8")
    except OSError:
        pass
    return anchors

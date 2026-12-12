# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""session_context_loader.py - 三端统一会话上下文注入与三源压缩回看微内核 (user-guard)。

职责：
1. SessionStart(compact/resume) 注入三源恢复内容，PostCompact 不重复投递正文：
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
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

import user_words

user_words.ensure_utf8_stdio()


def get_data_dirs() -> Tuple[Path, Path]:
    return user_words.resolve_data_dirs(HOOKS_DIR)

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
    """从 .agents/subagent_receipts/ 及 subagent_receipts/ 读取有效回执，损坏文件安全容错跳过。"""
    candidate_files: List[Path] = []
    seen_names: set[str] = set()
    for rel in (".agents/subagent_receipts", "subagent_receipts"):
        rdir = work_dir / rel
        if rdir.is_dir():
            try:
                for f in rdir.iterdir():
                    if f.is_file() and f.suffix.lower() == ".json" and f.name not in seen_names:
                        seen_names.add(f.name)
                        candidate_files.append(f)
            except OSError:
                continue
    if not candidate_files:
        return []

    summaries: List[str] = []
    try:
        json_files = sorted(candidate_files, key=lambda p: p.stat().st_mtime, reverse=True)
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
            code = data.get("exit_code")
            summary = str(data.get("summary") or "").strip()
            status = "未知" if type(code) is not int else ("成功" if code == 0 else f"异常(退出码 {code})")
            summaries.append(f"- [{target}] {rcpt_id} ({status}): {summary}")
        except Exception:
            # 容错跳过损坏或无法解析的文件
            continue

    return summaries


def build_compaction_system_message(
    words: List[Dict[str, Any]],
    saved_md_path: Optional[Path] = None,
    trigger_reason: str = "",
    *,
    client: str = "",
    project_anchors_block: str = "",
    subagent_returns: Optional[List[Dict[str, Any]]] = None,
    **kwargs: Any,
) -> str:
    """构造带动态预算上限保护、课题顶层三行锚点置顶与归档文件指针的原话回溯消息。"""
    parts: List[str] = []
    if project_anchors_block and project_anchors_block.strip():
        parts.append(project_anchors_block.strip())
    words_parts = []
    for w in (words or []):
        turn = w.get("turn", 1)
        cnt = w.get("content", "")
        words_parts.append(f"【第 {turn} 轮指令】\n{cnt}")
    if words_parts:
        parts.append("\n\n".join(words_parts))
    return "\n\n".join(parts)


def build_compaction_context(work_dir: Path, payload: Dict[str, Any]) -> str:
    """构建三源压缩记忆恢复置顶注入内容（用户对话 + 主对话/锚点 + 同端与跨端子代理），总长 <= 8,000 字符。"""
    sections: List[str] = []
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    tp_path = Path(str(tp_raw)) if tp_raw else None

    # 1. 用户对话源 (~4,000 字符)
    user_words_section = _extract_user_words_section(work_dir, payload, max_chars=BUDGET_USER_WORDS)
    sections.append(user_words_section)

    # 2. 主对话源与课题锚点 (~1,500 字符)
    anchors_section = user_words.load_project_anchors_block(work_dir)
    main_highlights = user_words.extract_main_dialogue_highlights(tp_path) if (tp_path and tp_path.is_file()) else []
    if main_highlights:
        anchors_section = anchors_section + "\n\n#### 主对话近期进展要点\n" + "\n".join(main_highlights)
    if len(anchors_section) > BUDGET_ANCHORS:
        anchors_section = anchors_section[:BUDGET_ANCHORS - 20] + "\n... [主对话与锚点已折叠]"
    sections.append(anchors_section)

    # 3. 子代理源：跨端 peer_agent 原子回执 + 同端原生子代理返回 (~2,000 字符)
    receipt_summaries = _collect_subagent_receipt_summaries(work_dir)
    native_sub_summaries = user_words.extract_native_subagent_highlights(tp_path) if (tp_path and tp_path.is_file()) else []
    merged_sub = receipt_summaries + [s for s in native_sub_summaries if s not in receipt_summaries]
    if merged_sub:
        receipt_body = "\n".join(merged_sub)
        if len(receipt_body) > BUDGET_RECEIPTS:
            receipt_body = receipt_body[:BUDGET_RECEIPTS - 20] + "\n... [部分回执已折叠]"
        receipts_section = f"### 子代理执行摘要\n{receipt_body}"
    else:
        receipts_section = user_words.load_subagent_receipts_summary(work_dir, max_chars=BUDGET_RECEIPTS)
    sections.append(receipts_section)

    # 组合并确保总预算约束
    header = "【user-guard 三源压缩记忆恢复】\n本轮处于压缩后会话恢复阶段，以下包含用户指令、课题资料和待核实的执行摘要："
    full_context = header + "\n\n" + "\n\n---\n\n".join(sections)

    if len(full_context) > MAX_TOTAL_BUDGET:
        full_context = full_context[:MAX_TOTAL_BUDGET - 30] + "\n\n... [超长上下文截断]"

    return full_context


def _extract_user_words_section(work_dir: Path, payload: Dict[str, Any],
                                max_chars: int = BUDGET_USER_WORDS, *, placeholder: bool = True) -> str:
    """提取历轮用户原话板块。"""
    transcript_path = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    records: List[Dict[str, Any]] = []

    if transcript_path:
        p = Path(transcript_path)
        if p.is_file():
            if p.suffix.lower() in (".sqlite", ".db"):
                sid = str(payload.get("session_id") or payload.get("conversationId") or "")
                try:
                    from _lib import transcript_adapter
                    records = transcript_adapter.read_codex_sqlite_user_words(p, sid)
                except Exception:
                    records = []
            else:
                records = user_words.extract_user_words(p)

    sid = str(payload.get("session_id") or payload.get("conversationId") or "")
    state_dir_str = str(payload.get("stateDir") or os.environ.get("USER_GUARD_STATE_DIR") or os.environ.get("PLUGIN_DATA") or "")
    state_dir = Path(state_dir_str) if state_dir_str else None

    if not user_words.valid_session_id(sid):
        sid = ""
    if not records and sid and payload.get("_client", "codex") == "codex":
        # 1. 仅允许 Codex 从本端 SQLite 或 sessions/rollout 恢复
        try:
            from _lib import transcript_adapter
            records = transcript_adapter.recover_codex_session_user_words(sid)
        except Exception:
            pass

    if not records and sid and state_dir:
        # 2. 尝试从 UserPromptSubmit 增量记录恢复
        try:
            from _lib import transcript_adapter
            records = transcript_adapter.read_incremental_user_prompts(state_dir, sid)
        except Exception:
            pass

    if not records and sid and state_dir:
        # 3. 尝试从状态目录已有 *_user_words.md 读取
        for cand_f in (state_dir / f"{sid}_user_words.md", state_dir / "user-words" / f"{sid}.md"):
            if cand_f.is_file():
                try:
                    content = cand_f.read_text(encoding="utf-8").strip()
                    if content and not content.startswith("【user-guard 三源压缩记忆恢复】"):
                        return content[:max_chars]
                except OSError:
                    pass

    if records:
        formatted = user_words.format_user_words_markdown(records)
        if len(formatted) > max_chars:
            formatted = formatted[-max_chars:]
            formatted = "### 用户对话历史\n... [较早轮次已折叠]\n" + formatted
        return formatted

    if not placeholder:
        return ""
    # 若未找到历史记录，输出规范占位
    return "### 用户对话历史\n（会话历轮原话已完成压缩，当前处于首轮恢复或暂无外置记录）"


def handle_context_check(payload: Dict[str, Any], event_name: str = "SessionStart") -> Dict[str, Any]:
    """统一生命周期上下文注入处理器 (支持 Antigravity / Claude / Codex)。"""
    source = str(payload.get("source") or "").strip().lower()
    cwd_str = str(payload.get("cwd") or os.getcwd())
    work_dir = Path(cwd_str)
    client = str(payload.get("_client") or "")
    if not client:
        client = "codex" if payload.get("session_id") and not payload.get("conversationId") else "antigravity"

    is_compact = source in ("compact", "resume", "postcompact", "restore") or event_name == "PostCompact"

    if client == "antigravity":
        conv_id = str(payload.get("conversationId") or payload.get("session_id") or "unknown_session").strip()
        state_dir_str = os.environ.get("PLUGIN_DATA") or os.environ.get("USER_GUARD_STATE_DIR") or ""
        state_dir = Path(state_dir_str) if state_dir_str else Path.home() / ".gemini" / "antigravity" / "hooks" / "state"
        if not user_words.valid_session_id(conv_id):
            return {"injectSteps": [{"systemMessage": {"systemMessage": "【user-guard】会话标识无效，未恢复交接记录。"}}]}
        state_file = state_dir / f"{conv_id}_compaction.json"
        st: Dict[str, Any] = {}
        if state_file.is_file():
            try:
                st = json.loads(state_file.read_text(encoding="utf-8"))
            except Exception:
                st = {}

        last_injected_cp = int(st.get("lastInjectedCheckpointStep", -1))
        latest_cp = -1
        checkpoints: List[int] = []
        has_banner = False

        tp_str = payload.get("transcriptPath") or payload.get("transcript_path")
        if tp_str and Path(tp_str).is_file():
            try:
                with open(tp_str, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            item = json.loads(line)
                            if not isinstance(item, dict):
                                continue
                            if item.get("type") == "CHECKPOINT":
                                step = int(item.get("step_index", 0))
                                checkpoints.append(step)
                                latest_cp = max(latest_cp, step)
                            c_str = str(item.get("content") or "")
                            src_up = str(item.get("source") or "").upper()
                            if src_up.startswith("SYSTEM") and "this conversation grew too large" in c_str.lower():
                                has_banner = True
                        except Exception:
                            continue
            except OSError:
                pass

        def _save_st() -> None:
            from _lib import uguard_core
            uguard_core.atomic_write_json(state_file, st, reject_hardlink=True)
            gate_f = state_dir / f"{conv_id}_handoff_gate.json"
            if has_banner or st.get("drainActive"):
                uguard_core.atomic_write_json(gate_f, {"phase": "drain", "drainActive": True}, reject_hardlink=True)
            elif not gate_f.is_file():
                uguard_core.atomic_write_json(gate_f, {"phase": "active"}, reject_hardlink=True)

        if has_banner:
            st["drainActive"] = True
            st["lastInjectedCheckpointStep"] = max(latest_cp, 999999)
            _save_st()
            drain_msg = "【user-guard】Stage-2 drain: 检测到宿主长度告警，进入排空停机阶段，禁止拉起子代理，请在停机时附带 GOAL_CANCELLED。"
            return {"injectSteps": [{"systemMessage": {"systemMessage": drain_msg}}]}

        if len(checkpoints) >= 16 and latest_cp > last_injected_cp:
            st["lastInjectedCheckpointStep"] = latest_cp
            _save_st()
            adv_msg = "【user-guard】Stage-1 advisory: 当前长会话活跃，建议适时整理交接。"
            return {"injectSteps": [{"systemMessage": {"systemMessage": adv_msg}}]}

        if latest_cp > last_injected_cp and latest_cp >= 0:
            st["lastInjectedCheckpointStep"] = latest_cp
            _save_st()
            ctx_text = build_compaction_context(work_dir, payload)
            return {"injectSteps": [{"systemMessage": {"systemMessage": ctx_text}}]}

        if is_compact:
            ctx_text = build_compaction_context(work_dir, payload)
            return {"injectSteps": [{"systemMessage": {"systemMessage": ctx_text}}]}

        if not st.get("initialAnchorsInjected", False):
            anchors = user_words.load_project_anchors_block(work_dir)
            if "（当前工作区暂无" not in anchors:
                st["initialAnchorsInjected"] = True
                _save_st()
                return {"injectSteps": [{"systemMessage": {"systemMessage": anchors}}]}

        return {"injectSteps": []}

    # PostCompact 不支持 additionalContext。只在 Codex 没有可用原话时给出短告警。
    # 不向警告字段（包括 stderr）复制转录、文件路径或异常文本。
    if event_name == "PostCompact":
        if client == "codex" and not _extract_user_words_section(work_dir, payload, placeholder=False):
            return {"systemMessage": "【user-guard】Codex 长会话未找到可恢复的用户原话，请核对近期指令。"}
        return {}

    # Codex 和 Claude 的 SessionStart 通过模型上下文字段恢复，界面无需显示正文。
    if is_compact:
        context_text = build_compaction_context(work_dir, payload)
        return {
            "hookSpecificOutput": {
                "hookEventName": event_name,
                "additionalContext": context_text,
            },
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
    }


def handle_session_start(payload: Dict[str, Any]) -> Dict[str, Any]:
    """SessionStart 入口封装。"""
    return handle_context_check(payload, event_name="SessionStart")


def handle_pre_invocation(payload: Dict[str, Any]) -> Dict[str, Any]:
    """PreInvocation 入口封装。"""
    return handle_context_check(payload, event_name="PreInvocation")


def _append_session_context_log(
    log_path_str: str,
    client: str,
    payload: Dict[str, Any],
    response: Dict[str, Any],
) -> None:
    if not log_path_str:
        return
    try:
        lp = Path(log_path_str).expanduser()
        lp.parent.mkdir(parents=True, exist_ok=True)
        hso = response.get("hookSpecificOutput") if isinstance(response.get("hookSpecificOutput"), dict) else {}
        entry = {
            "ts": int(time.time()),
            "client": client,
            "session_id": str(payload.get("session_id") or ""),
            "source": str(payload.get("source") or ""),
            "injected_chars": len(str(hso.get("additionalContext") or "")),
        }
        with open(lp, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def handle_codex_session_start(
    payload: Dict[str, Any],
    state_dir_str: str = "",
    log_path_str: str = "",
) -> Dict[str, Any]:
    """Codex SessionStart 专注入库。"""
    sid = str(payload.get("session_id") or "")
    state_dir = Path(state_dir_str) if state_dir_str else Path.home() / ".codex" / "hooks" / "state"
    res = handle_context_check({**payload, "stateDir": str(state_dir), "_client": "codex"}, event_name="SessionStart")
    if user_words.valid_session_id(sid):
        from _lib import uguard_core
        ctx = res.get("hookSpecificOutput", {}).get("additionalContext") or ""
        try:
            if ctx:
                uguard_core.atomic_write_text(state_dir / "recovery-context" / f"{sid}.md", ctx, reject_hardlink=True)
            transcript = payload.get("transcript_path")
            if transcript and Path(transcript).is_file() and Path(transcript).suffix == ".jsonl":
                records = user_words.extract_user_words(Path(transcript))
                if records:
                    root = state_dir.parent if state_dir.name == "session-context" else state_dir
                    uguard_core.atomic_write_text(root / "user-words" / f"{sid}.md",
                        user_words.format_user_words_markdown(records), reject_hardlink=True)
        except (OSError, ValueError):
            res["systemMessage"] = "【user-guard】Codex 恢复记录保存失败，请检查状态目录。"

    _append_session_context_log(log_path_str, "codex", payload, res)
    return res


def handle_claude_session_start(
    payload: Dict[str, Any],
    state_dir_str: str = "",
    log_path_str: str = "",
) -> Dict[str, Any]:
    """Claude Code SessionStart 专注入库。"""
    res = handle_context_check({**payload, "stateDir": state_dir_str, "_client": "claude"}, event_name="SessionStart")
    _append_session_context_log(log_path_str, "claude", payload, res)
    return res


def consume_native_initial_anchors_once(
    payload: Dict[str, Any],
    state_dir: Optional[Path] = None,
    client: str = "",
) -> str:
    """在 UserPromptSubmit 时仅注入一次课题锚点，避免后续多轮重复堆砌，并增量记录用户提问。"""
    sid = str(payload.get("session_id") or payload.get("conversationId") or "")
    st_dir = state_dir or (HOOKS_DIR / "state")

    # 增量记录用户提问
    prompt_str = str(payload.get("prompt") or payload.get("userPrompt") or payload.get("user_prompt") or "")
    if not user_words.valid_session_id(sid):
        return ""
    if prompt_str.strip():
        try:
            from _lib import transcript_adapter
            transcript_adapter.append_incremental_user_prompt(st_dir, sid, prompt_str.strip())
        except Exception:
            pass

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

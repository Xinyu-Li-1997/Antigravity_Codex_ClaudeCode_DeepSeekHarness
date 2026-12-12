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
import re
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


def _resolve_loader_policy(client: str = "", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    data = payload or {}
    model = data.get("model") or data.get("model_name") or data.get("modelName") or ""
    effort = data.get("effort") or data.get("reasoning_effort") or data.get("reasoningEffort") or ""
    window = data.get("context_window") or data.get("contextWindow")
    return user_words.get_compaction_tunables(
        client, HOOKS_DIR,
        model_name=model if isinstance(model, str) else "",
        effort=effort if isinstance(effort, str) else "",
        explicit_window=window if type(window) is int and window > 0 else None,
    )


def _clip(text: str, limit: int, ratio: float = 0.5) -> str:
    """保留首尾和明确的省略标记，避免把不相邻的原话拼为连续句子。"""
    if len(text) <= limit:
        return text
    marker = " …[中段已折叠]… "
    if limit <= len(marker) + 1:
        return text[:max(0, limit - 1)] + ("…" if limit > 0 else "")
    room = limit - len(marker)
    head = max(1, min(room - 1, int(room * ratio)))
    return text[:head] + marker + text[-(room - head):]


def _format_user_window(records: List[Dict[str, Any]], policy: Dict[str, Any], limit: int) -> str:
    """先给最初若干轮和最新一轮各留空间，再从末尾补齐其余可容纳的轮次。"""
    title = "### 用户对话历史\n"
    gap = "\n…[中间轮次已折叠]…\n"
    n = len(records)
    room = limit - len(title) - len(gap)
    per_item = policy["inline_user_item_chars"]
    head_count = min(n - 1, policy["inline_guaranteed_head_turns"])
    # 极端紧缩配置下优先保留最新一轮，不让标题或外部时间戳耗尽整段预算。
    head_count = min(head_count, max(0, room // (len(f"#### 轮次 {n}\n\n") + 1) - 1))
    reserved = list(range(head_count)) + [n - 1]
    quota = max(1, room // len(reserved))

    def render(i: int, chars: int) -> str:
        header = f"\n#### 轮次 {i+1}\n"
        content = str(records[i].get("content") or records[i].get("text") or "")
        return header + _clip(content, min(per_item, max(0, chars - len(header))))

    selected = {i:render(i,quota) for i in reserved}
    remaining = room - sum(map(len,selected.values()))
    start = n - 1
    while start > head_count and remaining > 0:
        block = render(start - 1, remaining)
        if len(block) > remaining or block.endswith("\n"):
            break
        start -= 1
        selected[start] = block
        remaining -= len(block)
    result = title + "".join(selected[i] for i in range(head_count))
    if start > head_count:
        result += gap
    return (result + "".join(selected[i] for i in range(start,n)))[:limit]


def _collect_subagent_receipt_summaries(work_dir: Path, window: int = 12) -> List[str]:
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

    for fpath in json_files[:window]:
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


def _subagent_context(work_dir: Path, tp_path: Optional[Path], policy: Dict[str, Any], limit: int, session_id: str) -> str:
    title = "### 子代理执行摘要\n"
    count = policy["recent_subagent_returns"]
    window = max(count, policy["recent_subagent_window"])
    if not count:
        return (title + "（按配置关闭回执注入）")[:limit]
    external = _collect_subagent_receipt_summaries(work_dir, window)
    native = user_words.extract_native_subagent_highlights(tp_path, max_items=window, session_id=session_id) if tp_path else []
    # 两种来源缺少统一时钟，分别保留各自的最近项，再按证据长度与角色优先级筛选。
    native = [item for item in reversed(native) if item not in external]
    recent = external[:1] + native[:1]
    others = external[1:] + native[1:]
    keywords = policy["priority_subagent_keywords"]
    min_length = policy["min_substantive_subagent_chars"]

    def priority(item: str) -> tuple:
        label, _, body = item.partition(": ")
        return (len(body) >= min_length, any(key in label.lower() for key in keywords))

    candidates = (recent + sorted(others, key=priority, reverse=True))[:count]
    if not candidates:
        return (title + "（暂无工兵执行回执）")[:limit]
    room = max(0, min(policy["inline_subagent_total_chars"], limit - len(title)))
    item_limit = min(policy["inline_subagent_item_chars"], max(0, (room+1)//len(candidates)-1))
    body = "\n".join(_clip(s, item_limit, policy["subagent_head_ratio"]) for s in candidates)
    return (title + body[:room])[:limit]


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
    return _clip("\n\n".join(parts), _resolve_loader_policy(client)["inline_total_chars"])


def build_compaction_context(work_dir: Path, payload: Dict[str, Any], *,
                             policy: Optional[Dict[str, Any]] = None) -> str:
    """构建三源压缩记忆恢复置顶注入内容（用户对话 + 主对话/锚点 + 同端与跨端子代理），总长 <= 8,000 字符。"""
    client = payload.get("_client") or ("codex" if payload.get("session_id") and not payload.get("conversationId") else "antigravity")
    payload = {**payload, "_client":client}
    policy = policy or _resolve_loader_policy(client, payload)
    total = min(MAX_TOTAL_BUDGET, policy["inline_total_chars"])
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    tp_path = Path(str(tp_raw)) if tp_raw else None
    if tp_path and (not tp_path.is_file() or tp_path.suffix.lower() in (".sqlite", ".db") or tp_path.is_symlink()):
        tp_path = None
    header = "【user-guard 三源压缩记忆恢复】\n本轮处于压缩后会话恢复阶段，以下包含用户指令、课题资料和待核实的执行摘要：\n\n"
    separator = "\n\n---\n\n"
    # 为本段标题和分隔符留空间。预算缩小时同步缩减三种来源，避免整段截掉末尾证据。
    available = max(0, total - len(header) - 2 * len(separator))
    scale = min(1.0, available / (BUDGET_USER_WORDS + BUDGET_ANCHORS + BUDGET_RECEIPTS))
    users = _extract_user_words_section(work_dir, payload, max_chars=int(scale*BUDGET_USER_WORDS), policy=policy)
    anchors = user_words.load_project_anchors_block(work_dir)
    sid = str(payload.get("session_id") or payload.get("conversationId") or "")
    highlights = user_words.extract_main_dialogue_highlights(tp_path, session_id=sid) if tp_path else []
    if highlights:
        anchors += "\n\n#### 主对话近期进展要点\n" + "\n".join(highlights)
    anchors = _clip(anchors, int(scale*BUDGET_ANCHORS))
    agents = _subagent_context(work_dir, tp_path, policy, int(scale*BUDGET_RECEIPTS), sid)
    return (header + separator.join((users, anchors, agents)))[:total]


def _extract_user_words_section(work_dir: Path, payload: Dict[str, Any],
                                max_chars: int = BUDGET_USER_WORDS, *, placeholder: bool = True,
                                policy: Optional[Dict[str, Any]] = None) -> str:
    """提取历轮用户原话板块。"""
    transcript_path = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    records: List[Dict[str, Any]] = []

    sid = str(payload.get("session_id") or payload.get("conversationId") or "")
    if not user_words.valid_session_id(sid):
        sid = ""
    state_dir_str = str(payload.get("stateDir") or os.environ.get("USER_GUARD_STATE_DIR") or os.environ.get("PLUGIN_DATA") or "")
    state_dir = Path(state_dir_str) if state_dir_str else None

    if transcript_path:
        p = Path(transcript_path)
        if p.suffix.lower() not in (".sqlite", ".db") or (sid and payload.get("_client", "codex") == "codex"):
            records = user_words.extract_user_words(p, sid)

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
        archives = [state_dir / f"{sid}_user_words.md", state_dir / "user-words" / f"{sid}.md"]
        if payload.get("_client") == "codex" and state_dir.name == "session-context":
            archives.append(state_dir.parent / "user-words" / f"{sid}.md")
        for cand_f in archives:
            if cand_f.is_file() and not cand_f.is_symlink() and not cand_f.parent.is_symlink():
                try:
                    content = cand_f.read_text(encoding="utf-8").strip()
                except (OSError, UnicodeError):
                    continue
                if not content or content.startswith("【user-guard 三源压缩记忆恢复】"):
                    continue
                # 只解析本脚本的归档格式，旧纯文本也保留首尾。
                if content.startswith("### 用户对话历史\n"):
                    parts = re.split(r"(?m)^#### 轮次 [0-9]+(?: \([^\n]*\))?\n", content)
                    records = [{"content":text.strip()} for text in parts[1:] if text.strip()]
                if records:
                    break
                return _clip(content, max_chars)

    if records:
        cfg = policy or _resolve_loader_policy(payload.get("_client", ""), payload)
        return _format_user_window(records, cfg, max_chars)

    if not placeholder:
        return ""
    # 若未找到历史记录，输出规范占位
    return "### 用户对话历史\n（会话历轮原话已完成压缩，当前处于首轮恢复或暂无外置记录）"[:max_chars]


def handle_context_check(payload: Dict[str, Any], event_name: str = "SessionStart", *,
                         policy: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """统一生命周期上下文注入处理器 (支持 Antigravity / Claude / Codex)。"""
    source = str(payload.get("source") or "").strip().lower()
    cwd_str = str(payload.get("cwd") or os.getcwd())
    work_dir = Path(cwd_str)
    client = str(payload.get("_client") or "")
    if not client:
        client = "codex" if payload.get("session_id") and not payload.get("conversationId") else "antigravity"

    is_compact = source in ("compact", "resume", "postcompact", "restore") or event_name == "PostCompact"

    payload = {**payload, "_client":client}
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
            ctx_text = build_compaction_context(work_dir, payload, policy=policy)
            return {"injectSteps": [{"systemMessage": {"systemMessage": ctx_text}}]}

        if is_compact:
            ctx_text = build_compaction_context(work_dir, payload, policy=policy)
            return {"injectSteps": [{"systemMessage": {"systemMessage": ctx_text}}]}

        if not st.get("initialAnchorsInjected", False):
            anchors = user_words.load_project_anchors_block(work_dir)
            if "（当前工作区暂无" not in anchors:
                st["initialAnchorsInjected"] = True
                _save_st()
                limit = (policy or _resolve_loader_policy(client,payload))["inline_total_chars"]
                return {"injectSteps": [{"systemMessage": {"systemMessage": _clip(anchors, limit)}}]}

        return {"injectSteps": []}

    # PostCompact 不支持 additionalContext。只在 Codex 没有可用原话时给出短告警。
    # 不向警告字段（包括 stderr）复制转录、文件路径或异常文本。
    if event_name == "PostCompact":
        if client == "codex" and not _extract_user_words_section(work_dir, payload, placeholder=False):
            return {"systemMessage": "【user-guard】Codex 长会话未找到可恢复的用户原话，请核对近期指令。"}
        return {}

    # Codex 和 Claude 的 SessionStart 通过模型上下文字段恢复，界面无需显示正文。
    if is_compact:
        context_text = build_compaction_context(work_dir, payload, policy=policy)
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
            "additionalContext": _clip(anchors, (policy or _resolve_loader_policy(client,payload))["inline_total_chars"]),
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
    *,
    policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Codex SessionStart 专注入库。"""
    sid = str(payload.get("session_id") or "")
    state_dir = Path(state_dir_str) if state_dir_str else Path.home() / ".codex" / "hooks" / "state"
    res = handle_context_check({**payload, "stateDir": str(state_dir), "_client": "codex"},
                               event_name="SessionStart", policy=policy)
    if user_words.valid_session_id(sid):
        from _lib import uguard_core
        ctx = res.get("hookSpecificOutput", {}).get("additionalContext") or ""
        try:
            if ctx:
                uguard_core.atomic_write_text(state_dir / "recovery-context" / f"{sid}.md", ctx, reject_hardlink=True)
            transcript = payload.get("transcript_path")
            if transcript and Path(transcript).is_file() and Path(transcript).suffix == ".jsonl":
                records = user_words.extract_user_words(Path(transcript), sid)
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
    *,
    policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Claude Code SessionStart 专注入库。"""
    res = handle_context_check({**payload, "stateDir": state_dir_str, "_client": "claude"},
                               event_name="SessionStart", policy=policy)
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
    if not user_words.valid_session_id(sid):
        return ""
    raw = payload.get("prompt") or payload.get("userPrompt") or payload.get("user_prompt")
    if raw:
        try:
            from _lib import transcript_adapter
            prompt = transcript_adapter.human_record_text({
                "content": raw, "role": payload.get("role", "user"),
                "isSidechain": payload.get("isSidechain"), "isMeta": payload.get("isMeta"),
                "isCompactSummary": payload.get("isCompactSummary"),
            })
            if prompt:
                transcript_adapter.append_incremental_user_prompt(st_dir, sid, prompt)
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

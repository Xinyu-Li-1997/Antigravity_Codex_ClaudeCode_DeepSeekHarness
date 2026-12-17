# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""会话原话增量记录、课题基准加载与压缩后静默上下文恢复。"""

from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path
from typing import Any

try:
    from runtime.l0_core import core
    from runtime.l1_continuity import transcript
except ImportError:
    from _lib import core, transcript  # type: ignore[no-redef]

DEFAULT_TOTAL_BUDGET = 8000
DEFAULT_ITEM_BUDGET = 1400
DEFAULT_HEAD_TURNS = 2
STOP_RECONCILE_TOOL_THRESHOLD = 20
PHASE_REANCHOR_TOOL_THRESHOLD = STOP_RECONCILE_TOOL_THRESHOLD
_CURSOR_PERSIST_STRIDE = 16384
_CONSTRAINT_HINT_RE = re.compile(r"(?:不要|严禁|禁止|必须|务必|别|注意|一并|所有|全部|不是|不能|不得|？|\?)")


def _clip(text: str, limit: int, ratio: float = 0.55) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    marker = " …[中段已折叠]… "
    if limit <= len(marker) + 2:
        return text[: max(0, limit - 1)] + "…"
    room = limit - len(marker)
    head = max(1, min(room - 1, int(room * ratio)))
    return text[:head] + marker + text[-(room - head) :]


def _user_words_file(state_dir: Path, session_id: str) -> Path:
    return state_dir / "user-words" / f"{session_id}.jsonl"


def append_user_prompt(state_dir: Path, session_id: str, text: str) -> bool:
    """带锁增量记录本会话用户原话，连续重复内容自动去重。"""
    cleaned = transcript.clean_user_text(text)
    if not cleaned or not transcript.valid_session_id(session_id):
        return False
    target = _user_words_file(state_dir, session_id)
    lock_file = state_dir / "user-words" / f".{session_id}.lock"
    with core.advisory_file_lock(lock_file, timeout_sec=1.5, dir_mode=0o700):
        existing = load_recorded_user_words(state_dir, session_id)
        if existing and existing[-1].get("content") == cleaned:
            return False
        existing.append({
            "content": cleaned,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        })
        lines = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in existing)
        core.atomic_write_text(target, lines, reject_hardlink=True, dir_mode=0o700)
    return True


def load_recorded_user_words(state_dir: Path, session_id: str) -> list[dict[str, str]]:
    if not transcript.valid_session_id(session_id):
        return []
    path = _user_words_file(state_dir, session_id)
    if not path.is_file() or not core.is_safe_local_path(path):
        return []
    records: list[dict[str, str]] = []
    try:
        with path.open("rb") as fp:
            for _s, _e, raw, _c in core.iter_jsonl_lf_lines(fp):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("content"), str) and row["content"].strip():
                    records.append({"content": row["content"], "timestamp": str(row.get("timestamp") or "")})
    except OSError:
        return []
    return records


def load_project_anchors(cwd: Path, max_chars: int = 1600) -> str:
    """读取课题基准声明 `.cae/project_anchors.md` 或根目录 `project_anchors.md`。"""
    for rel in (".cae/project_anchors.md", "project_anchors.md"):
        cand = cwd / rel
        if cand.is_file() and core.is_safe_local_path(cand):
            try:
                text = core.read_bounded_bytes(cand, 262144).decode("utf-8-sig", errors="replace").strip()
                if text:
                    return "### 课题基准声明\n" + _clip(text, max_chars - 16)
            except (OSError, ValueError):
                continue
    return ""


def collect_recent_receipts(cwd: Path, max_items: int = 5, max_chars: int = 1600) -> str:
    """读取最近子代理回执摘要（.agents/subagent_receipts 或 state/receipts）。"""
    files: list[Path] = []
    seen: set[str] = set()
    for rel in (".agents/subagent_receipts", "state/receipts"):
        rdir = cwd / rel
        if not rdir.is_dir() or not core.is_safe_local_path(rdir):
            continue
        try:
            for entry in rdir.iterdir():
                if entry.suffix.lower() == ".json" and entry.name not in seen and entry.is_file() and core.is_safe_local_path(entry):
                    seen.add(entry.name)
                    files.append(entry)
        except OSError:
            continue
    if not files:
        return ""
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    lines: list[str] = ["### 近期子代理回执"]
    used = len(lines[0])
    for fp in files[:max_items]:
        try:
            data = json.loads(core.read_bounded_bytes(fp, 65536).decode("utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        target = str(data.get("target") or "subagent")
        rid = str(data.get("receipt_id") or fp.stem)
        code = data.get("exit_code")
        status = "成功" if code == 0 else (f"退出码 {code}" if isinstance(code, int) else "未知")
        summary = _clip(str(data.get("summary") or "").strip().replace("\n", " "), 240)
        item = f"- [{target}] {rid} ({status}): {summary}"
        if used + len(item) + 1 > max_chars:
            break
        lines.append(item)
        used += len(item) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


def _format_user_window(records: list[dict[str, str]], limit: int, head_turns: int = DEFAULT_HEAD_TURNS) -> str:
    """高信噪比历轮用户原话窗口：先折叠长转贴、跳过低信号短句抢占，优先完整保留全部实质指令与否定约束。"""
    if not records:
        return ""
    title = "### 本会话用户原话\n"
    gap = "\n…[已略过低信号短句或超长历史]…\n"
    n = len(records)
    condensed = [transcript.condense_user_instruction(str(r.get("content") or "")) for r in records]
    substantive = [i for i in range(n) if (condensed[i] and not transcript.is_low_signal_ping(condensed[i])) or i == n - 1]
    if not substantive:
        substantive = list(range(n))

    room = max(96, limit - len(title) - len(gap) * 2)
    must_keep: list[int] = [substantive[0]]
    if substantive[-1] != substantive[0]:
        must_keep.append(substantive[-1])

    middle = [i for i in reversed(substantive) if i not in must_keep]
    constraint_mid = [i for i in middle if _CONSTRAINT_HINT_RE.search(condensed[i])]
    other_mid = [i for i in middle if i not in constraint_mid]
    low_pings = [i for i in reversed(range(n)) if i not in substantive]
    priority_order = must_keep + constraint_mid + other_mid + low_pings

    per_item_cap = min(DEFAULT_ITEM_BUDGET, max(120, room // max(1, min(len(substantive), 14))))

    def _render_turn(idx: int, cap: int) -> str:
        hdr = f"\n#### 轮次 {idx + 1}\n"
        body_cap = max(24, cap - len(hdr))
        return hdr + _clip(condensed[idx], body_cap)

    chosen: dict[int, str] = {}
    used = 0
    for idx in priority_order:
        blk = _render_turn(idx, per_item_cap)
        if idx in must_keep or used + len(blk) <= room:
            chosen[idx] = blk
            used += len(blk)
        elif room - used >= 48 and idx in substantive:
            # 对关键实质轮次宁可紧缩展示，也避免因预算紧缩而被整段省略
            shrunk = _render_turn(idx, room - used)
            if used + len(shrunk) <= room:
                chosen[idx] = shrunk
                used += len(shrunk)

    ordered = sorted(chosen.keys())
    parts: list[str] = [title]
    prev = -1
    for idx in ordered:
        if prev >= 0 and idx > prev + 1:
            parts.append(gap)
        parts.append(chosen[idx])
        prev = idx
    return "".join(parts)[:limit]


def resolve_user_words(payload: dict[str, Any], *, client: str, state_dir: Path) -> list[dict[str, str]]:
    """按优先级收集本会话用户原话：转录文件 → 本地增量记录 → Codex 只读 SQLite 快照，并补齐尚未刷入转录的当轮原话。"""
    sid = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or payload.get("thread_id") or "").strip()
    tp_raw = payload.get("transcript_path") or payload.get("transcriptPath") or payload.get("transcript")
    records: list[dict[str, str]] = []
    if isinstance(tp_raw, str) and tp_raw.strip():
        records = transcript.extract_user_words_from_jsonl(Path(tp_raw), sid)
    recorded = load_recorded_user_words(state_dir, sid) if sid else []
    if not records and recorded:
        records = list(recorded)
    if not records and client == "codex" and sid:
        records = transcript.extract_codex_sqlite_user_words(sid)

    submitted = transcript.clean_user_text(transcript.submitted_user_text(payload))
    if submitted:
        ts = recorded[-1].get("timestamp", "") if recorded and recorded[-1].get("content") == submitted else ""
        if not records or records[-1].get("content") != submitted:
            records = [*records, {"content": submitted, "timestamp": ts}]
    elif recorded and records:
        latest = recorded[-1]
        if latest["content"] not in {r.get("content") for r in records}:
            records = [*records, latest]
    return records


def build_recovery_context(
    cwd: Path,
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    max_total_chars: int = DEFAULT_TOTAL_BUDGET,
) -> str:
    """拼装压缩或续接恢复上下文（总长度刚性受限）。"""
    records = resolve_user_words(payload, client=client, state_dir=state_dir)
    anchors = load_project_anchors(cwd, max_chars=min(1600, max_total_chars // 4))
    receipts = collect_recent_receipts(cwd, max_chars=min(1600, max_total_chars // 4))
    used = len(anchors) + len(receipts) + 64
    words_block = _format_user_window(records, max(512, max_total_chars - used)) if records else ""
    sections = [s for s in (anchors, words_block, receipts) if s]
    if not sections:
        return ""
    header = "<!-- user-guard:recovery -->\n以下为自动恢复的本会话上下文摘要（关键决定与代码仍以原文件为准）：\n\n"
    return (header + "\n\n".join(sections))[:max_total_chars]


def _resolve_cwd(payload: dict[str, Any]) -> Path:
    raw = payload.get("cwd") or payload.get("workspace") or os.getcwd()
    return Path(str(raw)).expanduser()


def _agy_inject(text: str) -> dict[str, Any]:
    if not text:
        return {"injectSteps": []}
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}


def _phase_anchor_file(state_dir: Path, sid: str) -> Path:
    return state_dir / "phase_anchor" / f"{transcript.safe_session_key(sid)}.json"


def load_phase_anchor_state(state_dir: Path, sid: str) -> dict[str, Any]:
    """读取本会话阶段收尾注入与增量游标状态（缺省或损坏时返回安全初值）。"""
    default: dict[str, Any] = {
        "last_checkpoint_step": -1,
        "last_plan_review_step": -1,
        "last_checklist_completed_seq": -1,
        "last_injected_user_turn": 0,
        "last_injected_tool_steps": 0,
        "last_injected_bytes": 0,
        "anchors_injected": False,
        "cursor": None,
    }
    if not sid:
        return default
    path = _phase_anchor_file(state_dir, sid)
    if path.is_file() and core.is_safe_local_path(path):
        try:
            saved = json.loads(core.read_bounded_bytes(path, 32768).decode("utf-8-sig"))
            if isinstance(saved, dict):
                return {**default, **saved}
        except (OSError, ValueError):
            pass
    # 兼容读取旧版 compaction/{sid}.json 以防升级首轮重复注入同一 CHECKPOINT
    legacy_cp = state_dir / "compaction" / f"{transcript.safe_session_key(sid)}.json"
    if legacy_cp.is_file() and core.is_safe_local_path(legacy_cp):
        try:
            saved = json.loads(core.read_bounded_bytes(legacy_cp, 16384).decode("utf-8-sig"))
            if isinstance(saved, dict) and isinstance(saved.get("lastInjectedCheckpointStep"), int):
                default["last_checkpoint_step"] = saved["lastInjectedCheckpointStep"]
        except (OSError, ValueError):
            pass
    return default


def _cursor_snapshot(act: dict[str, Any]) -> dict[str, Any]:
    return {
        "scan_offset": int(act.get("scan_offset", 0)),
        "user_turn_count": int(act.get("user_turn_count", 0)),
        "substantive_user_turns": int(act.get("substantive_user_turns", 0)),
        "turn_tool_steps": int(act.get("turn_tool_steps", 0)),
        "latest_plan_review_step": int(act.get("latest_plan_review_step", -1)),
        "latest_checkpoint_step": int(act.get("latest_checkpoint_step", -1)),
        "checklist_seen_in_turn": bool(act.get("checklist_seen_in_turn", False)),
        "checklist_in_progress": bool(act.get("checklist_in_progress", False)),
        "checklist_completed_seq": int(act.get("checklist_completed_seq", -1)),
        "plan_mode_requested": bool(act.get("plan_mode_requested", False)),
        "turn_has_write_or_exit": bool(act.get("turn_has_write_or_exit", False)),
        "turn_is_readonly_plan": bool(act.get("turn_is_readonly_plan", False)),
        "last_user_digest": str(act.get("last_user_digest") or ""),
        "file_id": str(act.get("file_id") or ""),
        "mtime_ns": int(act.get("mtime_ns", 0)),
        "ctime_ns": int(act.get("ctime_ns", 0)),
        "boundary_digest": str(act.get("boundary_digest") or ""),
    }


def save_phase_anchor_state(state_dir: Path, sid: str, state: dict[str, Any]) -> None:
    if not sid:
        return
    try:
        core.atomic_write_json(_phase_anchor_file(state_dir, sid), state, reject_hardlink=True, dir_mode=0o700)
    except (OSError, ValueError):
        pass


_save_phase_anchor_state = save_phase_anchor_state


def build_phase_reconcile_context(
    cwd: Path,
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    max_total_chars: int = 1800,
) -> str:
    """构造清单完成或收尾前的紧凑用户历轮指令与课题基准核对清单。"""
    records = resolve_user_words(payload, client=client, state_dir=state_dir)
    anchors = load_project_anchors(cwd, max_chars=min(450, max_total_chars // 4))
    footer = (
        "当前阶段清单或工具执行已收尾。输出最终汇报或提请决策前，须逐条回对上方本会话用户历轮指令与约束"
        "（含已采集的子代理审查要点），确认无曲解、无漏项。"
    )
    header = "<!-- user-guard:phase-reanchor -->\n"
    reserved = len(header) + len(anchors) + len(footer) + 16
    words_block = _format_user_window(records, max(256, max_total_chars - reserved)) if records else ""
    sections = [s for s in (anchors, words_block, footer) if s]
    if not words_block and not anchors:
        return ""
    return (header + "\n\n".join(sections))[:max_total_chars]


def handle_prompt_submit(payload: dict[str, Any], *, client: str, state_dir: Path) -> dict[str, Any]:
    """记录用户输入；Antigravity 仅在压缩恢复、清单全部完成或规划审查时单次注入，Codex 与 Claude 仅首轮注入课题基准。"""
    if transcript.is_subagent_payload(payload):
        return _agy_inject("") if client == "antigravity" else {}
    sid = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or payload.get("thread_id") or "").strip()
    prompt = transcript.submitted_user_text(payload)
    if sid and prompt:
        append_user_prompt(state_dir, sid, prompt)

    cwd = _resolve_cwd(payload)
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    tp_path = Path(tp_raw) if isinstance(tp_raw, str) and tp_raw.strip() else None

    st = load_phase_anchor_state(state_dir, sid) if sid else {
        "last_checkpoint_step": -1,
        "last_plan_review_step": -1,
        "last_checklist_completed_seq": -1,
        "last_injected_user_turn": 0,
        "last_injected_tool_steps": 0,
        "last_injected_bytes": 0,
        "anchors_injected": False,
        "cursor": None,
    }
    prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
    prev_offset = int(prev_cursor.get("scan_offset", 0)) if prev_cursor else 0
    prev_turn = int(prev_cursor.get("user_turn_count", 0)) if prev_cursor else 0
    truncated = False

    if tp_path is not None and tp_path.is_file() and core.is_safe_local_path(tp_path):
        act = transcript.inspect_turn_activity(tp_path, sid, prev_cursor=prev_cursor)
        if act.get("cursor_reset"):
            truncated = True
            st["last_checkpoint_step"] = -1
            st["last_plan_review_step"] = -1
            st["last_checklist_completed_seq"] = -1
            st["last_injected_user_turn"] = 0
            st["last_injected_tool_steps"] = 0
        st["cursor"] = _cursor_snapshot(act)
    else:
        act = {
            "user_turn_count": 0,
            "substantive_user_turns": 0,
            "turn_tool_steps": 0,
            "latest_plan_review_step": -1,
            "latest_checkpoint_step": -1,
            "checklist_seen_in_turn": False,
            "checklist_in_progress": False,
            "checklist_completed_seq": -1,
            "file_size": 0,
            "scan_offset": 0,
            "last_user_digest": "",
        }
        if sid:
            uw_path = _user_words_file(state_dir, sid)
            if uw_path.is_file() and core.is_safe_local_path(uw_path):
                recorded = load_recorded_user_words(state_dir, sid)
                try:
                    uw_size = uw_path.stat().st_size
                except OSError:
                    uw_size = 0
                act["user_turn_count"] = len(recorded)
                act["substantive_user_turns"] = sum(
                    1
                    for r in recorded
                    if (c := transcript.condense_user_instruction(str(r.get("content") or "")))
                    and not transcript.is_low_signal_ping(c)
                )
                act["file_size"] = uw_size

    # 1. Antigravity 新压缩 CHECKPOINT：完整恢复上下文
    if client == "antigravity" and tp_path is not None:
        latest_cp = int(act.get("latest_checkpoint_step", -1))
        if latest_cp > int(st.get("last_checkpoint_step", -1)):
            ctx = build_recovery_context(cwd, payload, client=client, state_dir=state_dir, max_total_chars=7600)
            st.update({
                "last_checkpoint_step": latest_cp,
                "last_plan_review_step": max(int(st.get("last_plan_review_step", -1)), int(act["latest_plan_review_step"])),
                "last_checklist_completed_seq": max(
                    int(st.get("last_checklist_completed_seq", -1)),
                    int(act["checklist_completed_seq"]),
                ),
                "last_injected_user_turn": act["user_turn_count"],
                "last_injected_tool_steps": act["turn_tool_steps"],
                "last_injected_bytes": act["file_size"],
                "anchors_injected": True,
            })
            _save_phase_anchor_state(state_dir, sid, st)
            return _agy_inject(ctx)

    # 2. Antigravity 任务清单全部完成或 [plan review] 回到规划审查：收尾前单次核对注入（执行中途不打扰）
    if client == "antigravity" and act["substantive_user_turns"] >= 1:
        new_checklist_done = (
            not act["checklist_in_progress"]
            and int(act["checklist_completed_seq"]) > int(st.get("last_checklist_completed_seq", -1))
        )
        new_review = int(act["latest_plan_review_step"]) > int(st.get("last_plan_review_step", -1))
        if new_checklist_done or new_review:
            digest = build_phase_reconcile_context(cwd, payload, client=client, state_dir=state_dir, max_total_chars=1800)
            if digest:
                st.update({
                    "last_plan_review_step": max(int(st.get("last_plan_review_step", -1)), int(act["latest_plan_review_step"])),
                    "last_checklist_completed_seq": max(
                        int(st.get("last_checklist_completed_seq", -1)),
                        int(act["checklist_completed_seq"]),
                    ),
                    "last_injected_user_turn": act["user_turn_count"],
                    "last_injected_tool_steps": act["turn_tool_steps"],
                    "last_injected_bytes": act["file_size"],
                    "anchors_injected": True,
                })
                _save_phase_anchor_state(state_dir, sid, st)
                return _agy_inject(digest)

    # 3. 首次注入课题基准声明（Codex 与 Claude 常规轮次保持零额外注入以保护前缀缓存）
    anchors = load_project_anchors(cwd)
    if anchors and not st.get("anchors_injected"):
        st["anchors_injected"] = True
        st["last_injected_bytes"] = act["file_size"]
        _save_phase_anchor_state(state_dir, sid, st)
        if client == "antigravity":
            return _agy_inject(anchors)
        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": anchors}}

    # 增量推进游标状态（大文件按步长或轮次变化持久化，避免每步重复全量扫描）
    if sid and tp_path is not None and (
        truncated
        or act["user_turn_count"] != prev_turn
        or int(act["scan_offset"]) - prev_offset >= _CURSOR_PERSIST_STRIDE
    ):
        _save_phase_anchor_state(state_dir, sid, st)

    return _agy_inject("") if client == "antigravity" else {}


def handle_session_start(payload: dict[str, Any], *, client: str, state_dir: Path) -> dict[str, Any]:
    """SessionStart：压缩或续接时静默恢复原话与课题基准，正常恢复绝不写 UI systemMessage。"""
    if transcript.is_subagent_payload(payload):
        return _agy_inject("") if client == "antigravity" else {}
    cwd = _resolve_cwd(payload)
    source = str(payload.get("source") or "").casefold()
    is_recovery = source in ("compact", "resume", "compaction", "restore") or bool(payload.get("isCompaction"))
    budget = 7600 if client == "antigravity" else DEFAULT_TOTAL_BUDGET
    ctx = build_recovery_context(cwd, payload, client=client, state_dir=state_dir, max_total_chars=budget) if is_recovery else load_project_anchors(cwd)
    if not ctx:
        return _agy_inject("") if client == "antigravity" else {}

    sid = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or payload.get("thread_id") or "").strip()
    if client == "codex" and is_recovery and transcript.valid_session_id(sid):
        try:
            core.atomic_write_text(state_dir / "recovery-context" / f"{sid}.md", ctx, reject_hardlink=True, dir_mode=0o700)
        except (OSError, ValueError):
            pass

    if client == "antigravity":
        return _agy_inject(ctx)
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ctx}}

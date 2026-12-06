# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
reply_repeat_guard.py - Stop 阶段长会话交接核查与重复等待回复拦截钩子 (user-guard)

在模型准备结束当前回合时执行以下检查：
1. 长会话收尾阶段（drain / freeze）交接核查（配合 handoff_gate.py）：
   - 检查是否已写入非空交接文档，或在回复中给出可直接复制的【新对话提示词】；开启 /goal 时同步检查末尾是否包含 `<!-- GOAL_CANCELLED -->` 标记（每个用户回合最多提醒补齐一次）。
2. 连续重复空等回复拦截：
   - 读取会话轨迹末尾窗口（文件超过 256 KB 时仅扫描尾部窗口，单回合超长时向前分块定位回合起点）；
   - 判断最新回复是否属于无实质进展的短等待提示（不超过 300 字符、含后台运行等待词、不含向用户提问或请用户决定的词）；
   - 相邻回复按保留数字的归一化文本比对（保留迭代步数与残差数值），仅当同一回合连续三次输出内容相近的无增量短等待回复时触发一次拦截提醒。
3. 核实空白交付与空输出拒收后的误报，按回合记录补正并至多阻断一次；跨轮抢占仅在下次调用前提醒。
"""

# ① 常量、阈值与宿主依赖

import argparse
import copy
import difflib
import hashlib
import json
import os
import re
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOKS_DIR))
import handoff_gate  # noqa: E402
import user_words  # noqa: E402
from _lib import adaptive_policy as _adaptive_policy  # noqa: E402
from _lib.process_guard import install_hook_self_guard  # noqa: E402

user_words.ensure_utf8_stdio()

MAX_SHORT_REPLY_CHARS = 300
TAIL_SCAN_BYTES = 256 * 1024  # 256 KB
SIMILARITY_THRESHOLD = 0.80
CORE_SIMILARITY_THRESHOLD = 0.75
CONSECUTIVE_WAIT_LIMIT = 3
EVIDENCE_GATE_MODE = "advisory"
NATIVE_BILL_GATE_MODE = "advisory"
TRAILING_NEWLINES_ADVISORY_MIN = 8
TRAILING_NEWLINES_SEVERE_MIN = 16
TRAILING_NEWLINES_EXTREME_MIN = 40
DEGENERATION_SESSION_BLOCK_LIMIT = 3

_REPEAT_BUILTINS: Dict[str, Any] = {
    "MAX_SHORT_REPLY_CHARS": MAX_SHORT_REPLY_CHARS,
    "TAIL_SCAN_BYTES": TAIL_SCAN_BYTES,
    "SIMILARITY_THRESHOLD": SIMILARITY_THRESHOLD,
    "CORE_SIMILARITY_THRESHOLD": CORE_SIMILARITY_THRESHOLD,
    "CONSECUTIVE_WAIT_LIMIT": CONSECUTIVE_WAIT_LIMIT,
    "EVIDENCE_GATE_MODE": EVIDENCE_GATE_MODE,
    "NATIVE_BILL_GATE_MODE": NATIVE_BILL_GATE_MODE,
}
_ACTIVE_REPEAT_BASELINE: Dict[str, Any] = dict(_REPEAT_BUILTINS)
_LAST_REPEAT_PROFILE_TOKEN: Optional[Tuple[Any, ...]] = None


def _sync_repeat_tunables() -> None:
    """从 fleet_profile.json 同步重复等待门禁参数，同时兼容单测属性覆盖。"""
    global _LAST_REPEAT_PROFILE_TOKEN
    cache_token = user_words.get_fleet_profile_cache_token(HOOKS_DIR)
    if _LAST_REPEAT_PROFILE_TOKEN == cache_token:
        return
    _LAST_REPEAT_PROFILE_TOKEN = cache_token
    lg = user_words.get_runtime_tunables("loop_guards", HOOKS_DIR)
    cfg = lg.get("reply_repeat") if isinstance(lg.get("reply_repeat"), dict) else {}
    raw_ev_mode = str(cfg.get("evidence_gate_mode") or _REPEAT_BUILTINS["EVIDENCE_GATE_MODE"]).strip().lower()
    if raw_ev_mode not in ("advisory", "enforce", "off"):
        raw_ev_mode = _REPEAT_BUILTINS["EVIDENCE_GATE_MODE"]
    raw_native_mode = str(cfg.get("native_bill_gate_mode") or _REPEAT_BUILTINS["NATIVE_BILL_GATE_MODE"]).strip().lower()
    if raw_native_mode not in ("advisory", "enforce", "off"):
        raw_native_mode = _REPEAT_BUILTINS["NATIVE_BILL_GATE_MODE"]
    resolved: Dict[str, Any] = {
        "MAX_SHORT_REPLY_CHARS": user_words._coerce_pos_int(cfg.get("max_short_reply_chars"), 300, minimum=50),
        "TAIL_SCAN_BYTES": user_words._coerce_pos_int(cfg.get("tail_scan_kib"), 256, minimum=16) * 1024,
        "SIMILARITY_THRESHOLD": user_words._coerce_ratio(cfg.get("similarity_threshold"), 0.80, low=0.50, high=0.98),
        "CORE_SIMILARITY_THRESHOLD": user_words._coerce_ratio(cfg.get("core_similarity_threshold"), 0.75, low=0.45, high=0.98),
        "CONSECUTIVE_WAIT_LIMIT": user_words._coerce_pos_int(cfg.get("consecutive_wait_limit"), 3, minimum=2),
        "EVIDENCE_GATE_MODE": raw_ev_mode,
        "NATIVE_BILL_GATE_MODE": raw_native_mode,
    }
    mod_globals = globals()
    for name, new_val in resolved.items():
        was_unpatched = (mod_globals[name] == _ACTIVE_REPEAT_BASELINE[name])
        _ACTIVE_REPEAT_BASELINE[name] = new_val
        if was_unpatched:
            mod_globals[name] = new_val


_sync_repeat_tunables()

WAIT_KEYWORDS = (
    "仍在运行",
    "还在运行",
    "正在运行",
    "继续运行",
    "后台运行",
    "仍在计算",
    "正在计算",
    "继续等待",
    "等待完成",
    "等待结果",
    "等待后台",
    "耐心等待",
    "请稍候",
    "稍后汇报",
    "尚未完成",
    "还未完成",
    "still running",
    "waiting for",
)

WAIT_BOILERPLATE_TOKENS = sorted(
    set(WAIT_KEYWORDS)
    | {
        "请耐心",
        "in the background",
        "currently",
        "please",
        "wait",
        "still",
        "目前",
        "当前",
        "现在",
        "后台",
        "仍在",
        "还在",
        "正在",
        "继续",
        "依然",
        "仍然",
        "稍候",
        "等待",
        "运行中",
        "计算中",
        "请",
        "中",
        "的",
        "了",
        "呢",
        "吧",
    },
    key=len,
    reverse=True,
)

# 向用户提问或等待用户拍板裁决的标记（命中则豁免，绝不拦截正常的等待用户回复）
USER_DECISION_OR_QUESTION_MARKERS = (
    "?",
    "？",
    "请问",
    "是否需要",
    "是否继续",
    "请确认",
    "请告知",
    "由您决定",
    "由你决定",
    "请拍板",
    "等你",
    "等待你",
    "等待您",
    "用户裁决",
    "你的指示",
    "您的指示",
)

BLOCK_REASON_TEXT = (
    "【user-guard 重复空等拦截】当前已连续三次输出内容相近、无实质进展的短状态等待回复。"
    "请停止重复汇报；后台任务尚未完成时，请直接结束本轮并等待系统 Reactive Wakeup 通知。"
)

def _build_block_reason_text(client: str = "antigravity") -> str:
    _ = client
    base = BLOCK_REASON_TEXT
    if CONSECUTIVE_WAIT_LIMIT == 3:
        return base
    return base.replace("连续三次", f"连续 {CONSECUTIVE_WAIT_LIMIT} 次")


# ② 目录、日志与防重复状态读写

def get_data_dirs() -> Tuple[Path, Path]:
    return user_words.resolve_data_dirs(HOOKS_DIR)


def get_current_iso_time() -> str:
    return user_words.current_iso_time()


def log_event(event_name: str, conversation_id: str, message: str) -> None:
    user_words.append_lifecycle_log(HOOKS_DIR, event_name, conversation_id, message)


def _load_repeat_state(
    state_file: Path,
    conversation_id: str,
    logs_dir: Optional[Path] = None,
    client: str = "claude",
) -> Dict[str, Any]:
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8-sig"))
            if (isinstance(data, dict) and data.get("version") == 2
                    and data.get("conversationId") == conversation_id and isinstance(data.get("turns"), dict)):
                delivery_turns = data.get("deliveryGuardBlockedTurns", [])
                if not isinstance(delivery_turns, list) or any(not isinstance(key, str) or not key for key in delivery_turns):
                    raise ValueError("空白交付补正记录格式错误")
                for record in data["turns"].values():
                    if (not isinstance(record, dict)
                            or type(record.get("consecutiveShortWaitCount")) is not int
                            or record["consecutiveShortWaitCount"] < 0
                            or not isinstance(record.get("lastNormalizedReply"), str)
                            or not isinstance(record.get("blockedSignatures"), list)
                            or (record.get("lastStepIndex") is not None and type(record["lastStepIndex"]) is not int)
                            or ("shownPendingTickets" in record and not isinstance(record["shownPendingTickets"], dict))):
                        raise ValueError("回合复读记录格式错误")
                return data
            raise ValueError("状态格式或会话身份不符")
        except (OSError, ValueError, RecursionError) as exc:
            if logs_dir is None:
                log_event("Stop:repeat_state_error", conversation_id, f"防重复状态读取失败（{exc}），保留原文件")
            else:
                user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                    "event": "Stop:repeat_state_error", "client": client, "session_id": conversation_id,
                    "message": f"防重复状态读取失败（{exc}），保留原文件",
                })
            raise
    return {"version": 2, "conversationId": conversation_id, "turns": {}}


def _load_or_reset_repeat_state(
    state_file: Path,
    conversation_id: str,
    logs_dir: Optional[Path] = None,
    client: str = "claude",
) -> Dict[str, Any]:
    """加载防复读状态；若旧文件版本不兼容或损坏，记录日志并备份为 .corrupt 后内存自愈重置为 v2 空状态，防止会话永久失守。"""
    try:
        return _load_repeat_state(state_file, conversation_id, logs_dir=logs_dir, client=client)
    except (OSError, ValueError, RecursionError):
        try:
            if not state_file.is_symlink() and state_file.is_file():
                bak = state_file.with_name(state_file.name + ".corrupt")
                os.replace(state_file, bak)
        except OSError:
            pass
        return {"version": 2, "conversationId": conversation_id, "turns": {}}


def _save_repeat_state(state_file: Path, state: Dict[str, Any], conversation_id: str) -> None:
    state["version"] = 2
    state["conversationId"] = conversation_id
    state["updatedAt"] = get_current_iso_time()
    user_words.atomic_write_json(state_file, state)


# ③ 尾部窗口、逆序回合定位与截断回复回查

def _read_tail_steps_with_offset(transcript_path: Path) -> Tuple[List[Dict[str, Any]], int]:
    """读取 transcript.jsonl 末尾窗口并解析步骤列表，同时返回窗口起始字节偏移"""
    try:
        start_offset = 0
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            fsize = f.tell()
            if fsize > TAIL_SCAN_BYTES:
                seek_pos = fsize - TAIL_SCAN_BYTES
                f.seek(seek_pos - 1)
                at_line_start = f.read(1) == b"\n"
                raw = f.read(TAIL_SCAN_BYTES)
                if at_line_start:
                    start_offset = seek_pos
                else:
                    first_nl = raw.find(b"\n")
                    if first_nl != -1 and raw[first_nl + 1 :].strip():
                        start_offset = seek_pos + first_nl + 1
                        raw = raw[first_nl + 1 :]
                    else:
                        # 尾行可能独占整个窗口（包括仅有末尾换行的 JSONL）。
                        # 有界逆向寻找行首，避免丢弃超长的最终交接回复。
                        search_pos = seek_pos
                        lower_bound = max(0, fsize - user_words.MAX_HOOK_INPUT_CHARS)
                        while search_pos > lower_bound:
                            chunk_start = max(lower_bound, search_pos - TAIL_SCAN_BYTES)
                            f.seek(chunk_start)
                            prefix = f.read(search_pos - chunk_start)
                            last_nl = prefix.rfind(b"\n")
                            if last_nl != -1:
                                search_pos = chunk_start + last_nl + 1
                                break
                            search_pos = chunk_start
                        else:
                            if search_pos:
                                return [], fsize
                        start_offset = search_pos
                        f.seek(start_offset)
                        raw = f.read(fsize - start_offset)
            else:
                f.seek(0)
                raw = f.read(fsize)
    except OSError:
        return [], 0

    steps: List[Dict[str, Any]] = []
    # JSON 字符串允许含 U+2028 等字符，只能按真实换行字节分行，并记录精确行首字节偏移 row_offset。
    parts = raw.split(b"\n")
    cur_offset = start_offset
    for idx_part, line in enumerate(parts):
        row_offset = cur_offset
        cur_offset += len(line) + (1 if idx_part < len(parts) - 1 else 0)
        if not line.strip():
            continue
        try:
            obj = json.loads(user_words.decode_jsonl_line(line))
            if isinstance(obj, dict):
                obj["row_offset"] = row_offset
                steps.append(obj)
        except (ValueError, RecursionError):
            continue
    return steps, start_offset


class _TranscriptTailCache:
    """单次 Stop 锁内复用已读取的轨迹尾窗视图；命中前校验 (st_mtime_ns, st_size)，防同次 Stop 迟到落盘被旧缓存放过。"""

    __slots__ = ("_entries",)

    def __init__(self) -> None:
        self._entries: Dict[str, Tuple[Tuple[int, int], Tuple[List[Dict[str, Any]], int]]] = {}

    def get(self, transcript_path: Path) -> Tuple[List[Dict[str, Any]], int]:
        key = str(transcript_path)
        try:
            st = transcript_path.stat()
            sig: Optional[Tuple[int, int]] = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        cached = self._entries.get(key)
        if cached is not None and sig is not None and cached[0] == sig:
            return cached[1]
        data = _read_tail_steps_with_offset(transcript_path)
        if sig is not None:
            try:
                st_after = transcript_path.stat()
                sig_after: Optional[Tuple[int, int]] = (st_after.st_mtime_ns, st_after.st_size)
            except OSError:
                sig_after = None
            if sig_after == sig:
                self._entries[key] = (sig_after, data)
            else:
                self._entries.pop(key, None)
        else:
            self._entries.pop(key, None)
        return data


def _coerce_output_text(raw: Any) -> str:
    """将轨迹工具输出（str / list / dict / 标量 / None）安全归一化为文本，杜绝非字符串交给 re.sub 触发 TypeError；空 dict/list 归为空文本。"""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        if not raw:
            return ""
        converted = user_words._codex_output_to_text(raw)
        if converted:
            return converted
        parts = [_coerce_output_text(item) for item in raw]
        return "\n".join(p for p in parts if p)
    if isinstance(raw, dict):
        if not raw:
            return ""
        parts: List[str] = []
        text_keys = ("stdout", "stderr", "output", "text", "output_text", "content", "error")
        for key in text_keys:
            val = raw.get(key)
            if val is not None:
                sub = _coerce_output_text(val)
                if sub.strip() and sub not in parts:
                    parts.append(sub)
        if parts:
            return "\n".join(parts)
        if all(k in text_keys for k in raw):
            return ""
        try:
            return json.dumps(raw, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(raw)
    return str(raw)


def _is_explicit_user_step(step: Dict[str, Any]) -> bool:
    return step.get("type") == "USER_INPUT" or step.get("source") == "USER_EXPLICIT"


def _is_turn_boundary_step(step: Dict[str, Any], allow_system_message: bool = True) -> bool:
    """识别回合起点：人类显式 USER_INPUT；仅当无显式人类输入（纯子代理会话）时允许 SYSTEM_MESSAGE"""
    if _is_explicit_user_step(step):
        return True
    if allow_system_message and step.get("type") == "SYSTEM_MESSAGE":
        return bool(user_words.clean_user_content(step.get("content"), "SYSTEM_MESSAGE"))
    return False


def _step_cursor_value(step: Dict[str, Any], fallback_offset: int) -> int:
    raw_idx = step.get("step_index")
    return raw_idx if type(raw_idx) is int else fallback_offset


def _iter_located_lines_before_offset(
    transcript_path: Path,
    end_offset: int,
    lower_bound: int = 0,
    *,
    chunk_bytes: Optional[int] = None,
):
    pos = end_offset
    carry = b""
    block_size = chunk_bytes or TAIL_SCAN_BYTES
    with open(transcript_path, "rb") as f:
        while pos > lower_bound:
            chunk_start = max(lower_bound, pos - block_size)
            f.seek(chunk_start)
            chunk = f.read(pos - chunk_start)
            buf = chunk + carry
            lines = buf.split(b"\n")
            if chunk_start > lower_bound:
                carry = lines[0]
                candidate_lines = lines[1:]
                offset = chunk_start + len(carry) + 1
            elif chunk_start > 0:
                # 触及非文件头下界时，首段可能是半行，跳过半行并精确对齐其后行首偏移。
                dropped = lines[0]
                carry = b""
                candidate_lines = lines[1:]
                offset = chunk_start + len(dropped) + 1
            else:
                carry = b""
                candidate_lines = lines
                offset = 0
            located: List[Tuple[int, bytes]] = []
            for idx_l, raw_line in enumerate(candidate_lines):
                located.append((offset, raw_line))
                offset += len(raw_line) + (1 if idx_l < len(candidate_lines) - 1 else 0)
            for row_offset, raw_line in reversed(located):
                yield row_offset, raw_line
            pos = chunk_start


def _find_turn_key_before_offset(
    transcript_path: Path,
    end_offset: int,
    allow_system_message: bool = True,
) -> str:
    """当单回合轨迹超过尾部 256KB 窗口时，向前分块逆序定位最近一次回合起点并返回 turn_<cursor>_<hash>"""
    if end_offset <= 0:
        return "turn_0_initial"
    fallback_sys_key: Optional[str] = None
    try:
        for row_offset, raw_line in _iter_located_lines_before_offset(transcript_path, end_offset, 0):
            stripped = raw_line.strip()
            if not stripped:
                continue
            if (
                b'"USER_INPUT"' not in stripped
                and b'"USER_EXPLICIT"' not in stripped
                and (not allow_system_message or b"[Message]" not in stripped)
            ):
                continue
            try:
                st = json.loads(user_words.decode_jsonl_line(stripped))
            except (ValueError, RecursionError):
                continue
            if not isinstance(st, dict):
                continue
            if _is_explicit_user_step(st):
                s_idx = _step_cursor_value(st, row_offset)
                c_hash = hashlib.sha256(str(st.get("content", "")).encode("utf-8", errors="replace")).hexdigest()[:12]
                return f"turn_{s_idx}_{c_hash}"
            if allow_system_message and fallback_sys_key is None and _is_turn_boundary_step(st, allow_system_message=True):
                s_idx = _step_cursor_value(st, row_offset)
                c_hash = hashlib.sha256(str(st.get("content", "")).encode("utf-8", errors="replace")).hexdigest()[:12]
                fallback_sys_key = f"turn_{s_idx}_{c_hash}"
    except OSError:
        pass
    return fallback_sys_key or "turn_0_initial"


def _has_explicit_user_before_offset(transcript_path: Path, end_offset: int) -> bool:
    if end_offset <= 0:
        return False
    try:
        for _, raw_line in _iter_located_lines_before_offset(transcript_path, end_offset, 0):
            stripped = raw_line.strip()
            if not stripped or (b'"USER_INPUT"' not in stripped and b'"USER_EXPLICIT"' not in stripped):
                continue
            try:
                st = json.loads(user_words.decode_jsonl_line(stripped))
            except (ValueError, RecursionError):
                continue
            if isinstance(st, dict) and _is_explicit_user_step(st):
                return True
    except OSError:
        pass
    return False


def extract_current_turn_latest_reply(
    transcript_path_str: Optional[str],
    *,
    tail_cache: Optional[_TranscriptTailCache] = None,
) -> Tuple[str, Optional[int], str]:
    """
    提取当前回合键 turn_key、最新一条模型文本回复的游标（step_index 或 row_offset）及其内容。
    """
    if not transcript_path_str:
        return "turn_0_initial", None, ""

    tp = user_words.resolve_compact_transcript_path(Path(transcript_path_str).expanduser())
    if not tp.exists() or not tp.is_file():
        return "turn_0_initial", None, ""

    steps, window_start_offset = tail_cache.get(tp) if tail_cache is not None else _read_tail_steps_with_offset(tp)
    if not steps and window_start_offset <= 0:
        return "turn_0_initial", None, ""

    has_explicit_user = any(_is_explicit_user_step(st) for st in steps)
    if not has_explicit_user and window_start_offset > 0:
        has_explicit_user = _has_explicit_user_before_offset(tp, window_start_offset)
    allow_sys_boundary = not has_explicit_user

    turn_key = "turn_0_initial"
    turn_start_pos = 0
    turn_start_step = None

    for i in range(len(steps) - 1, -1, -1):
        st = steps[i]
        if _is_turn_boundary_step(st, allow_system_message=allow_sys_boundary):
            s_idx = _step_cursor_value(st, int(st.get("row_offset", i)))
            c_hash = hashlib.sha256(str(st.get("content", "")).encode("utf-8", errors="replace")).hexdigest()[:12]
            turn_key = f"turn_{s_idx}_{c_hash}"
            turn_start_pos = i + 1
            turn_start_step = st.get("step_index")
            break

    if turn_key == "turn_0_initial" and window_start_offset > 0:
        turn_key = _find_turn_key_before_offset(tp, window_start_offset, allow_system_message=allow_sys_boundary)

    latest_step_idx: Optional[int] = None
    latest_text = ""
    latest_is_truncated = False

    for pos, st in enumerate(steps[turn_start_pos:], start=turn_start_pos):
        if type(turn_start_step) is int and type(st.get("step_index")) is int and st["step_index"] < turn_start_step:
            continue
        if st.get("type") == "PLANNER_RESPONSE" or st.get("source") == "MODEL":
            # 排除工具输出 GENERIC 步骤
            if st.get("type") == "GENERIC":
                continue
            content = st.get("content")
            if isinstance(content, str) and content.strip():
                latest_step_idx = _step_cursor_value(st, int(st.get("row_offset", pos)))
                latest_text = content
                trunc_fields = st.get("truncated_fields") or []
                latest_is_truncated = isinstance(trunc_fields, list) and "content" in trunc_fields

    # 当尾部窗口首部截断丢弃了超长 PLANNER_RESPONSE（其后又有短步骤追加）时，有界向前读取找回本回合回复。
    if latest_step_idx is None and turn_start_pos == 0 and window_start_offset > 0:
        lower_bound = max(0, window_start_offset - user_words.MAX_HOOK_INPUT_CHARS)
        try:
            for row_offset, raw_line in _iter_located_lines_before_offset(tp, window_start_offset, lower_bound):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    st = json.loads(user_words.decode_jsonl_line(stripped))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(st, dict):
                    continue
                if _is_turn_boundary_step(st, allow_system_message=allow_sys_boundary):
                    break
                if (st.get("type") == "PLANNER_RESPONSE" or st.get("source") == "MODEL") and st.get("type") != "GENERIC":
                    content = st.get("content")
                    if isinstance(content, str) and content.strip():
                        latest_step_idx = _step_cursor_value(st, row_offset)
                        latest_text = content
                        trunc_fields = st.get("truncated_fields") or []
                        latest_is_truncated = isinstance(trunc_fields, list) and "content" in trunc_fields
                        break
        except OSError:
            pass

    if latest_is_truncated and latest_step_idx is not None:
        full_map = user_words._load_truncated_contents_map(
            tp.parent / "transcript_full.jsonl",
            {latest_step_idx},
        )
        latest_text = full_map.get(latest_step_idx) or latest_text

    return turn_key, latest_step_idx, latest_text


_DELIVERY_STOP_FIELDS = ("terminationReason", "termination_reason", "stop_reason", "stopReason",
                         "finish_reason", "finishReason", "finished_reason")
_DELIVERY_NORMAL_STOPS = {"model_stop", "no_tool_call", "end_turn", "stop", "stop_sequence", "completed"}
_DELIVERY_DONE_STATES = {"done", "success", "completed"}
_DELIVERY_OPEN_STATES = {"queued", "pending", "running", "in_progress", "streaming", "started"}
_DELIVERY_TOKEN_LIMITS = {"max_tokens", "max_output_tokens", "max_completion_tokens", "length", "token_limit"}
_DELIVERY_NETWORK_ENDS = {"eof", "unexpected_eof", "network_eof", "network_error", "stream_error",
                          "connection_reset", "connection_closed"}
_DELIVERY_TOOL_TYPES = {"tool_call", "tool_use", "tool_result", "tool_response", "function_call",
                        "function_call_output", "custom_tool_call", "custom_tool_call_output", "local_shell_call",
                        "local_shell_call_output", "web_search_call", "web_search_call_output"}
_EMPTY_OUTPUT_ERROR_RE = re.compile(r"\bmodel output must contain either (?:an? )?output text or tool calls\b", re.I)
_NETWORK_END_RE = re.compile(r"\b(?:eof|(?:connection|stream) (?:reset|closed|disconnected))\b", re.I)
_META_DELIVERY_RE = re.compile(
    r"(?:(?:在)?(?:上一轮|前一轮|上一次|刚才)(?:回复|答复|对话)?(?:中|里)?[^。！？!?\n]{0,48}"
    r"已(?:经)?(?:为(?:您|你))?(?:完整|详细)?(?:生成|做|输出|完成|提交|交付|整理|给出|提供|复盘|分析|汇报|总结)"
    r"|(?:I\s+(?:have\s+)?(?:already\s+)?|as\s+)?(?:previously|already)\s+(?:delivered|generated|provided|completed|written|summarized)"
    r"|(?:the\s+)?prior\s+(?:analysis|review|report|turn|response)\s+delivery)",
    re.I,
)
_SUBSTANTIVE_MARKDOWN_RE = re.compile(r"(?m)(?:^```|^\s*\|(?:\s*:?-+:?\s*\|)+)")
_HEADING_LINE_RE = re.compile(r"(?m)^\s*#{2,4}\s+\S")
_SUBSTANTIVE_METRIC_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?[eE][+-]?\d+\b"
    r"|\b\d+(?:\.\d+)?\s*(?:mm|cm|m|km|ms|us|ns|Hz|kHz|MHz|GHz|Pa|kPa|MPa|GPa|K|deg|rad|GiB|MiB|GB|MB|KB|B|s|%|‰)\b"
    r"|(?:<=|>=|==|!=|<|>|≈|≤|≥|=)\s*-?\d+(?:\.\d+)?"
    r"|(?:误差|残差|位移|应力|压力|温度|收敛|速度|耗时|吞吐|峰值|限值|阈值|阶数|精度)[^。！？!?\n]{0,16}-?\d+(?:\.\d+)?)",
    re.I,
)


class _DeliveryChannels(NamedTuple):
    has_reasoning: bool = False
    visible_text: str = ""
    has_tool_activity: bool = False
    terminal_class: str = ""

    @property
    def has_visible_text(self) -> bool:
        return bool(self.visible_text)


def _delivery_word(value: Any) -> str:
    return re.sub(r"[\s-]+", "_", value.strip().casefold()) if isinstance(value, str) else ""


def _delivery_terminal(entry: Dict[str, Any], node: Dict[str, Any], kind: str) -> str:
    reasons = {_delivery_word(row.get(field)) for row in (entry, node) for field in _DELIVERY_STOP_FIELDS}
    if kind in ("task_complete", "turn_aborted", "error_message", "error", "api_error"):
        reasons.add(_delivery_word(node.get("reason")))
    incomplete = node.get("incomplete_details")
    if isinstance(incomplete, dict):
        reasons.add(_delivery_word(incomplete.get("reason")))
    if kind in _DELIVERY_TOKEN_LIMITS or reasons & _DELIVERY_TOKEN_LIMITS:
        return "max_tokens"
    if kind in _DELIVERY_NETWORK_ENDS or reasons & _DELIVERY_NETWORK_ENDS:
        return "network_eof"
    if kind in ("error_message", "error", "api_error", "turn_aborted", "turn.failed") or entry.get("isApiErrorMessage") is True:
        diagnostics = []
        for key in ("content", "message", "error", "short_error", "reason"):
            value = node.get(key)
            if isinstance(value, dict):
                value = value.get("message") or value.get("reason")
            if isinstance(value, str):
                diagnostics.append(value)
        detail = " ".join(" ".join(diagnostics).split())
        if _NETWORK_END_RE.search(detail):
            return "network_eof"
        if _EMPTY_OUTPUT_ERROR_RE.search(detail):
            return "empty_output_rejected"
        return "error"
    return ""


def _delivery_node(entry: Dict[str, Any], client: str) -> Dict[str, Any]:
    if client == "codex" and entry.get("type") in ("response_item", "event_msg") and isinstance(entry.get("payload"), dict):
        return entry["payload"]
    if client == "claude" and isinstance(entry.get("message"), dict):
        return entry["message"]
    return entry


def _extract_delivery_channels(entry: Dict[str, Any], client: str) -> _DeliveryChannels:
    outer_kind = entry.get("type")
    node = _delivery_node(entry, client)
    kind = _delivery_word(node.get("type") if client == "codex" else outer_kind)
    is_assistant = (kind == "planner_response" if client == "antigravity" else
                    kind == "assistant" if client == "claude" else kind == "message" and node.get("role") == "assistant")
    content = node.get("content")
    text_parts = [content.strip()] if is_assistant and isinstance(content, str) and content.strip() else []
    has_reasoning = client == "codex" and kind == "reasoning"
    has_tool = kind in _DELIVERY_TOOL_TYPES
    explicit_refusal = False

    if client == "antigravity" and is_assistant:
        thinking, tokens = node.get("thinking"), node.get("thinking_tokens")
        has_reasoning = (isinstance(thinking, str) and bool(thinking.strip())) or (type(tokens) is int and tokens > 0)
        calls = node.get("tool_calls")
        has_tool = isinstance(calls, list) and any(
            isinstance(call, dict) and (call.get("name") or user_words._tool_call_id(call, is_call=True))
            for call in calls
        )
    if client == "antigravity" and kind == "generic":
        has_tool = bool(node.get("tool_result") or user_words._tool_call_id(node))
    if client == "claude" and outer_kind == "user":
        has_tool = bool(user_words._claude_tool_result_ids(entry) or entry.get("toolUseResult"))
    if is_assistant and isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            has_reasoning |= block_type in ("thinking", "redacted_thinking", "reasoning")
            has_tool |= block_type in ("tool_use", "tool_call")
            if block_type in ("text", "output_text", "refusal"):
                text = block.get("text")
                if block_type == "refusal":
                    text = block.get("refusal") or text
                if isinstance(text, str) and text.strip():
                    text_parts.append(text.strip())
                    explicit_refusal |= block_type == "refusal"

    terminal = _delivery_terminal(entry, node, kind)
    truncated = node.get("truncated_fields")
    if not terminal and isinstance(truncated, list) and "content" in truncated:
        terminal = "truncated"
    if not terminal:
        if text_parts:
            refusal = explicit_refusal or any(_delivery_word(node.get(field)) in ("refusal", "safety", "content_filter")
                                              for field in _DELIVERY_STOP_FIELDS)
            terminal = "visible_refusal" if refusal else "visible_text"
        elif has_tool:
            terminal = "tool_activity"
        elif has_reasoning:
            terminal = "thinking_only_empty"
        elif client == "antigravity" and is_assistant:
            terminal = "empty_output"
    return _DeliveryChannels(has_reasoning, "\n".join(text_parts), has_tool, terminal)


def _is_meta_delivery(text: str) -> bool:
    # 仅在前置三段铁证（前序纯思考空步 + 空输出拒收报错）成立时生效；
    # 覆盖真实重试中“首句宣称上一轮已交付 + 简短后续询问”的元回复，同时排除实质正文与定量结论补答。
    cleaned = text.strip()
    if not cleaned or len(cleaned) > 800:
        return False
    if (_SUBSTANTIVE_MARKDOWN_RE.search(cleaned)
            or len(_HEADING_LINE_RE.findall(cleaned)) >= 2
            or _SUBSTANTIVE_METRIC_RE.search(cleaned)):
        return False
    lead = re.sub(r"[*`]+", "", cleaned[:240])
    return bool(_META_DELIVERY_RE.search(lead))


def _delivery_anomaly(path: Path, client: str, reply: str,
                      prior_turn_offsets: frozenset[int] = frozenset(),
                      reply_from_payload: bool = False) -> Optional[Tuple[str, _DeliveryChannels]]:
    end = path.stat().st_size
    lower_bound = max(0, end - user_words.MAX_HOOK_INPUT_CHARS)
    steps = []
    for offset, raw in _iter_located_lines_before_offset(path, end, lower_bound):
        if offset in prior_turn_offsets or not raw.strip():
            continue
        try:
            entry = json.loads(user_words.decode_jsonl_line(raw))
        except (ValueError, RecursionError):
            return None
        if not isinstance(entry, dict):
            return None
        if client == "claude" and (entry.get("isSidechain") is True or entry.get("isMeta") is True):
            continue
        if (_is_turn_boundary_step(entry, allow_system_message=False) if client == "antigravity" else
                _is_explicit_user_step(entry) or _empty_check_user_text(entry, path, client)):
            boundary = entry.get("step_index")
            if client == "antigravity" and type(boundary) is int:
                steps = [(index, channels) for index, channels in steps if type(index) is not int or index > boundary]
            break
        if _delivery_word(_delivery_node(entry, client).get("status")) in _DELIVERY_OPEN_STATES:
            continue
        channels = _extract_delivery_channels(entry, client)
        if channels.terminal_class:
            steps.append((entry.get("step_index"), channels))
    else:
        if lower_bound:
            return None
    if not steps:
        return None

    steps = [channels for _, channels in steps]
    latest = steps[0]
    if not reply and latest.terminal_class == "thinking_only_empty":
        # 允许同轮前序先调工具（如 read_file/run_command）后末步纯思考空停；
        # 仅当末段连续空思考之前直接遇到网络/长度/显式报错，或最新工具之后已有可见正文时放行。
        blocked_tail_ok = True
        for step in steps[1:]:
            if step.terminal_class in ("thinking_only_empty", "empty_output"):
                continue
            if step.terminal_class == "tool_activity":
                break
            if step.terminal_class in ("visible_text", "visible_refusal", "max_tokens", "network_eof", "error", "truncated"):
                blocked_tail_ok = False
                break
            break
        if blocked_tail_ok:
            return "thinking_only_empty_output", latest
        return None

    reply_stripped = reply.strip() if isinstance(reply, str) else ""
    if not reply_stripped or not _is_meta_delivery(reply_stripped):
        return None

    # 兼容两种落盘时序：
    # 1) 重试回复已落盘为 steps[0]（visible_text 或 truncated 且无工具调用）；
    # 2) 仅当宿主通过 last_assistant_message 显式传入未刷盘新回复时，允许 steps[0] 仍为 empty_output_rejected 或其后紧邻的分离 reasoning，
    #    避免无新正文时把轨迹里拒收前的旧元回复倒置误判为拒收后补答。
    if latest.terminal_class in ("visible_text", "truncated"):
        if latest.has_tool_activity:
            return None
        if latest.terminal_class == "visible_text" and reply_stripped != latest.visible_text:
            return None
        preceding = 1
        meta_channels = latest if latest.has_visible_text else _DeliveryChannels(latest.has_reasoning, reply_stripped, False, "visible_text")
    elif client != "antigravity" and reply_from_payload and latest.terminal_class in ("empty_output_rejected", "thinking_only_empty"):
        preceding = 0
        meta_channels = _DeliveryChannels(latest.has_reasoning, reply_stripped, False, "visible_text")
    else:
        return None

    # Codex 与 Claude 可以把同一轮回复的推理和正文分开写入。
    if client != "antigravity":
        while preceding < len(steps) and steps[preceding].terminal_class == "thinking_only_empty":
            preceding += 1
    if (preceding + 1 < len(steps) and steps[preceding].terminal_class == "empty_output_rejected"
            and steps[preceding + 1].terminal_class == "thinking_only_empty"):
        return "pattern_1a", meta_channels
    return None


def _check_delivery_locked(payload, path, reply, state_dir, logs_dir, sid, turn_key, client, prior_turn_offsets=()):
    if path is None or payload.get("error") or (reply and not _is_meta_delivery(reply)):
        return None
    stop_reasons = {_delivery_word(payload.get(field)) for field in _DELIVERY_STOP_FIELDS} - {""}
    if stop_reasons - _DELIVERY_NORMAL_STOPS:
        return None
    raw_supplied = payload.get("last_assistant_message")
    reply_from_payload = isinstance(raw_supplied, str) and bool(raw_supplied.strip())
    finding = _delivery_anomaly(path, client, reply, prior_turn_offsets, reply_from_payload=reply_from_payload)
    if finding is None:
        return None
    anomaly, channels = finding
    state_file = state_dir / f"{sid}_repeat_guard.json"
    state = _load_or_reset_repeat_state(state_file, sid, logs_dir, client=client)
    blocked_turns = state.setdefault("deliveryGuardBlockedTurns", [])
    if turn_key in blocked_turns:
        return {"decision": "allow"} if client == "antigravity" else {}
    blocked_turns.append(turn_key)
    _save_repeat_state(state_file, state, sid)
    try:
        user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
            "timestamp": get_current_iso_time(), "event": "Stop:delivery_guard", "client": client,
            "session_id": sid, "turn_key": turn_key, "delivery_anomaly": anomaly,
            "has_reasoning": channels.has_reasoning, "has_visible_text": channels.has_visible_text,
            "has_tool_activity": channels.has_tool_activity, "terminal_class": channels.terminal_class,
        })
    except OSError:
        pass
    return {
        "decision": "continue" if client == "antigravity" else "block",
        "reason": "【user-guard 空白交付补正】上一轮正文为空，用户完全未看到该正文。请立即在当前回复中完整输出所需正文。",
    }


_PENDING_EMPTY_LIMIT = 4
_EMPTY_CHECK_BYTES = 256 * 1024
_EMPTY_CHECK_READ_BYTES = 8 * 1024
_EMPTY_CHECK_TERMINALS = {"task_complete", "turn_complete"}
_EMPTY_CHECK_ABORTS = {"turn_aborted", "turn_failed", "turn_cancelled", "turn_canceled", "turn.failed"}
_EMPTY_CHECK_CLEAR_RE = re.compile(
    r"(?:/(?:cancel|stop|clear|reset|new|new-topic)(?:\s|$)"
    r"|(?:请)?(?:切换|换|改)(?:到|个|一个|另一(?:个)?)?(?:新)?(?:话题|主题|问题)(?:[：:，,。.!！\s]|$)"
    r"|(?:新话题|新主题|另一个话题|聊点别的)(?:[：:，,。.!！\s]|$)"
    r"|(?:请)?(?:先)?(?:取消|停止|放弃)(?:(?:上一轮|上一个|之前的|刚才的|当前的)?(?:任务|请求|回答|交付|操作))?[。.!！\s]*$"
    r"|(?:算了|到此为止|不用补发了|不用回答上一轮了)[。.!！\s]*$"
    r"|(?:请)?(?:上一轮|上轮|前序|刚才|之前)(?:的)?(?:空白)?(?:交付|回复|回答|正文|输出)"
    r"(?:(?:已|已经)?(?:作废|取消|废止)了?|不要了)(?:[，,；;\s]*(?:请)?(?:别|不要|不用|无需|不必)(?:再)?(?:补发|重发|回复|输出)了?)?(?:[：:，,；;。.!！\s]|$)"
    r"|(?:请)?(?:上一轮|上轮|前序|刚才|之前)(?:的)?(?:空白)?(?:交付|回复|回答|正文|输出)"
    r"(?:请)?(?:别|不要|不用|无需|不必)(?:再)?(?:补发|重发|回复|输出)了?(?:[：:，,；;。.!！\s]|$)"
    r"|(?:请)?(?:先)?(?:取消|作废|放弃)(?:上一轮|上轮|前序|刚才|之前)(?:的)?(?:空白)?(?:交付|回复|回答|正文|输出)(?:了)?(?:[：:，,；;。.!！\s]|$)"
    r"|(?:请)?(?:上一轮|上轮)(?:先)?(?:别|不要|不用|无需|不必)(?:再)?(?:补发|重发|回答|回复)(?:了)?(?:[：:，,；;。.!！\s]|$)"
    r"|(?:请)?(?:别|不要|不用|无需|不必)(?:再)?(?:补发|重发)(?:(?:上一轮|上轮|前序|刚才|之前)(?:的)?(?:空白)?(?:交付|回复|回答|正文|输出|内容)?)?(?:了)?(?:[：:，,；;。.!！\s]|$)"
    r"|(?:(?:please )?switch topics?|(?:a )?new topic|forget (?:it|my previous request))(?:\b|$)"
    r"|(?:please )?(?:cancel|stop)(?: (?:it|that|(?:the |my )?(?:previous |last )?(?:request|task)))?[.!\s]*$"
    r"|(?:please )?(?:do not|don't|no need to|skip)\s+(?:resend|re-?send|re-?deliver|deliver)\s+(?:the\s+)?(?:previous|last|prior)\s+(?:empty\s+)?(?:reply|response|delivery|output|turn)(?![’']s\b)(?:[.,;!?]|$|\s+(?:and|then|please|just|instead|directly|switch|move|now|check|focus|work)\b)"
    r"|(?:please )?(?:discard|cancel|drop)\s+(?:the\s+)?(?:previous|last|prior)\s+(?:empty\s+)?(?:delivery|reply|response|output)(?![’']s\b)(?:[.,;!?]|$|\s+(?:and|then|please|just|instead|directly|switch|move|now|check|focus|work)\b))",
    re.I,
)
_EMPTY_CHECK_NOTICE = (
    "【user-guard 空白交付提醒】前序轮次仅有内部思考，用户尚未收到正文。"
    "请勿假定用户已看过该轮内容，并按当前指令补发仍需交付的正文。"
)


@dataclass
class _EmptyCheckTurn:
    position: int
    row_offset: int
    user_text: str
    anchor: str
    turn_id: str = ""
    tail: str = "open"
    delivered: bool = False
    completed_without_text: bool = False
    delivered_hashes: Set[str] = field(default_factory=set)

    @property
    def key(self) -> List[Any]:
        return [self.position, self.anchor]


class _EmptyCheckResult(NamedTuple):
    notice: str = ""
    prior_turn_offsets: frozenset[int] = frozenset()


def _is_empty_check_reset(text: str) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return bool(_EMPTY_CHECK_CLEAR_RE.match(cleaned)) or user_words.agy_goal_command(cleaned) is False


def _is_delivery_body(text: str) -> bool:
    return bool(text.strip()) and not (_is_meta_delivery(text) or is_short_status_reply(text))


def _observe_empty_check_step(turn: _EmptyCheckTurn, entry: Dict[str, Any], client: str) -> None:
    node = _delivery_node(entry, client)
    kind = _delivery_word(node.get("type") if client == "codex" else entry.get("type"))
    channels = _extract_delivery_channels(entry, client)
    reason_values = {_delivery_word(item.get(field)) for item in (node, entry) for field in _DELIVERY_STOP_FIELDS} - {""}
    status = _delivery_word(node.get("status") or entry.get("status"))
    terminal_event = kind in _EMPTY_CHECK_TERMINALS
    if terminal_event and (reason := _delivery_word(node.get("reason"))):
        reason_values.add(reason)
    unexpected_stop = reason_values - _DELIVERY_NORMAL_STOPS
    streaming = status in _DELIVERY_OPEN_STATES
    done = not streaming and (terminal_event or status in _DELIVERY_DONE_STATES or bool(reason_values & _DELIVERY_NORMAL_STOPS))
    body = channels.visible_text
    if terminal_event and isinstance(node.get("last_agent_message"), str):
        body = node["last_agent_message"].strip() or body
    if (entry.get("error") or node.get("error") or status in ("error", "failed", "cancelled", "canceled", "aborted", "interrupted")
            or kind in _EMPTY_CHECK_ABORTS
            or channels.terminal_class in ("error", "max_tokens", "network_eof", "empty_output_rejected", "truncated")):
        turn.tail = "closed"
        turn.completed_without_text = False
        return
    if body and not (streaming or node.get("phase") == "commentary" or channels.has_tool_activity):
        if _is_delivery_body(body):
            turn.delivered = True
            if len(turn.delivered_hashes) < 8:
                turn.delivered_hashes.add(hashlib.sha256(body.strip().encode("utf-8", errors="surrogatepass")).hexdigest()[:16])
        if turn.delivered or turn.tail != "empty":
            turn.tail = "closed"
    elif body or channels.has_tool_activity:
        turn.tail = "open"
        turn.completed_without_text = False
    elif unexpected_stop:
        turn.tail = "closed"
        turn.completed_without_text = False
    elif channels.has_reasoning:
        # 原生轨迹可以分笔写入思考与结束标记，AGY 的 DONE 属于单个步骤。
        turn.tail = "empty" if not streaming and (done or turn.completed_without_text) else "thinking"
    elif done and (terminal_event or (client == "claude" and kind == "assistant")):
        if turn.tail == "thinking":
            turn.tail = "empty"
        turn.completed_without_text = True
    elif done and (kind == "planner_response" or kind == "assistant"):
        turn.tail = "closed"
    elif streaming and kind in ("planner_response", "assistant"):
        turn.tail = "open"


def _empty_check_user_text(entry: Dict[str, Any], path: Path, client: str) -> str:
    if client == "codex" and entry.get("type") == "event_msg":
        node = _delivery_node(entry, client)
        if node.get("type") == "user_message":
            return user_words.clean_user_content(node.get("message"))
    return user_words.transcript_user_text(entry, path)


def _empty_check_turns(
    path: Path, end: int, client: str, *, recent_only: bool = False,
) -> Tuple[List[_EmptyCheckTurn], frozenset[int]]:
    """回查固定大小的轨迹尾部。AGY 按逻辑步骤排序，同一步以最后写入的记录为准。"""
    rows = []
    remaining_users = _PENDING_EMPTY_LIMIT + 2
    newer_user = ""
    for offset, raw in _iter_located_lines_before_offset(
        path, end, max(0, end - _EMPTY_CHECK_BYTES), chunk_bytes=_EMPTY_CHECK_READ_BYTES,
    ):
        if not raw.strip():
            continue
        try:
            entry = json.loads(user_words.decode_jsonl_line(raw))
        except (ValueError, RecursionError):
            continue
        if not isinstance(entry, dict) or entry.get("isSidechain"):
            continue
        is_agy_user = client == "antigravity" and _is_explicit_user_step(entry)
        text = ""
        if not entry.get("isMeta") and (is_agy_user or client != "antigravity"):
            text = _empty_check_user_text(entry, path, client)
        if recent_only and text and text != newer_user:
            remaining_users -= 1
            if not remaining_users:
                break
            newer_user = text
        rows.append((offset, entry, text))
    rows.reverse()
    if client == "antigravity":
        latest = {entry["step_index"]: (offset, entry, text) for offset, entry, text in rows
                  if type(entry.get("step_index")) is int}
        rows = [latest[index] for index in sorted(latest)]

    turns: List[_EmptyCheckTurn] = []
    owners: Dict[str, _EmptyCheckTurn] = {}
    prior_rows: List[Tuple[int, _EmptyCheckTurn]] = []
    unowned_offsets: Set[int] = set()
    active_id = ""
    last_user_kind = ""
    for offset, entry, text in rows:
        outer_kind = entry.get("type")
        node = _delivery_node(entry, client)
        if client == "codex" and outer_kind == "turn_context" and isinstance(entry.get("payload"), dict):
            node = entry["payload"]
        kind = _delivery_word(node.get("type"))
        native_id = str(node.get("turn_id") or entry.get("turn_id") or "") if client != "antigravity" else ""
        row_id = str(entry.get("uuid") or "") if client == "claude" else ""
        if client == "codex" and (kind in ("task_started", "turn_started") or outer_kind == "turn_context"):
            known_owner = owners.get(native_id)
            if native_id and (known_owner is None or known_owner is turns[-1]):
                active_id = native_id
            if (outer_kind == "turn_context" and last_user_kind and turns and native_id
                    and known_owner is None and not turns[-1].turn_id):
                turns[-1].turn_id = native_id
                owners[native_id] = turns[-1]
            continue
        if text or (client == "antigravity" and not entry.get("isMeta") and _is_explicit_user_step(entry)):
            position = entry["step_index"] if client == "antigravity" else offset
            turn_id = native_id or active_id
            # Codex 可以相邻记录同一条原生输入的两种表示。
            if (client == "codex" and turns and {last_user_kind, outer_kind} == {"event_msg", "response_item"}
                    and text == turns[-1].user_text and (not turn_id or not turns[-1].turn_id or turn_id == turns[-1].turn_id)):
                if turn_id and not turns[-1].turn_id:
                    turns[-1].turn_id = turn_id
                    owners[turn_id] = turns[-1]
                last_user_kind = ""
                continue
            anchor = hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()[:16]
            turns.append(_EmptyCheckTurn(position, offset, text, anchor, turn_id))
            last_user_kind = outer_kind if isinstance(outer_kind, str) else ""
            if turn_id:
                owners[turn_id] = turns[-1]
            if row_id:
                owners[row_id] = turns[-1]
            continue
        if not turns:
            continue

        parent = str(entry.get("parentUuid") or "") if client == "claude" else ""
        message_id = str(node.get("id") or "") if client == "claude" and outer_kind == "assistant" else ""
        owner = owners.get(native_id) or owners.get(parent) or owners.get(message_id)
        if owner is None and (native_id or parent):
            unowned_offsets.add(offset)
            continue
        owner = owner or turns[-1]
        if row_id:
            owners[row_id] = owner
        if message_id:
            owners[message_id] = owner
        if not entry.get("isMeta"):
            _observe_empty_check_step(owner, entry, client)
        if client == "codex" and owner is turns[-1] and (
            kind in _EMPTY_CHECK_TERMINALS | _EMPTY_CHECK_ABORTS | _DELIVERY_TOOL_TYPES | {"message", "reasoning"}
            or (outer_kind == "event_msg" and kind == "agent_message")
        ):
            last_user_kind = ""
        prior_rows.append((offset, owner))
        if client == "codex" and owner.turn_id == active_id and kind in _EMPTY_CHECK_TERMINALS | _EMPTY_CHECK_ABORTS:
            active_id = ""

    if not turns:
        return [], frozenset()
    current = turns[-1]
    # 迟到记录虽然追加在新输入之后，仍属于旧回合，Stop 的同轮拦截必须跳过。
    unowned_offsets.update(offset for offset, owner in prior_rows if owner is not current)
    return turns, frozenset(offset for offset in unowned_offsets if offset > current.row_offset)


def _empty_check_user_key(value: Any) -> bool:
    return (isinstance(value, list) and len(value) == 2 and type(value[0]) is int and value[0] >= 0
            and isinstance(value[1], str) and len(value[1]) == 16)


def _empty_check_stat_key(stat: os.stat_result) -> Tuple[int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _empty_check_source(path: Path, stat: os.stat_result) -> List[Any]:
    path_hash = hashlib.sha256(os.path.normcase(os.path.abspath(path)).encode("utf-8", errors="replace")).hexdigest()[:16]
    return [path_hash, stat.st_dev, stat.st_ino]


def refresh_pending_empty(
    payload: Dict[str, Any], path: Optional[Path], state_dir: Path, logs_dir: Path, sid: str, client: str,
    *, before_model: bool = False, lock_on_change: bool = False,
) -> _EmptyCheckResult:
    """默认由调用方持锁。原生提交无状态变化时只读，需写入时取锁复核。"""
    if path is None:
        return _EmptyCheckResult()
    prior_offsets = frozenset()
    try:
        state_file = state_dir / f"{sid}_repeat_guard.json"
        state = _load_or_reset_repeat_state(state_file, sid, logs_dir, client=client)
        previous = state.get("pendingEmptyCheckSteps", [])
        cursor = state.get("pendingEmptyCheckCursor")
        stat = path.stat()
        recent_only = before_model and client != "antigravity" and not previous
        turns, prior_offsets = _empty_check_turns(path, stat.st_size, client, recent_only=recent_only)
        if _empty_check_stat_key(stat) != _empty_check_stat_key(path.stat()):
            return _EmptyCheckResult()
        if (not isinstance(previous, list) or len(previous) > _PENDING_EMPTY_LIMIT
                or any(not isinstance(record, dict) or not _empty_check_user_key(record.get("user"))
                       or type(record.get("confirmed")) is not bool for record in previous)):
            return _EmptyCheckResult(prior_turn_offsets=prior_offsets)
        if cursor is not None and (not isinstance(cursor, dict) or not _empty_check_user_key(cursor.get("user"))
                                   or type(cursor.get("size", 0)) is not int):
            return _EmptyCheckResult(prior_turn_offsets=prior_offsets)

        client_prompt = user_words.clean_user_content(payload.get("prompt")) if before_model and client != "antigravity" else ""
        prompt_reset = _is_empty_check_reset(client_prompt)
        current = turns[-1] if turns else None
        frontier = cursor["user"][0] if cursor else -1
        by_position = {turn.position: turn for turn in turns}
        identity = _empty_check_source(path, stat)
        stale = cursor is not None and (
            cursor.get("source") != identity
            or (current is None and (stat.st_size == 0 or stat.st_size < cursor.get("size", 0)))
            or (current is not None and (
                current.position < frontier or (frontier >= turns[0].position and (
                    frontier not in by_position or by_position[frontier].key != cursor["user"]
                ))
            ))
        )
        # 尾部缺少用户边界时保留待决记录，直到可复核或收到明确的清理信号。
        if current is None and not (stale or prompt_reset):
            return _EmptyCheckResult(prior_turn_offsets=prior_offsets)

        previous_by_position = {record["user"][0]: record for record in previous}
        queue: List[Dict[str, Any]] = []
        ready: List[Dict[str, Any]] = []
        latest_crossed = None
        retire = None
        if current is not None and not stale:
            hook_turn = str(payload.get("turn_id") or "")
            prompt_not_written = bool(client_prompt and (client_prompt != current.user_text or (
                hook_turn and current.turn_id and hook_turn != current.turn_id
            )))
            crossed = turns if prompt_not_written else turns[:-1]
            latest_crossed = crossed[-1] if crossed else None
            supplied = payload.get("last_assistant_message")
            if not before_model and isinstance(supplied, str) and _is_delivery_body(supplied):
                # Stop 可早于正文刷盘。带回合 ID 的迟到 Stop 按其所属回合结算；
                # 缺少回合 ID 时绝不将已在更早回合落盘的正文或迟到正文错记到已空终态的新回合上。
                if hook_turn:
                    target = next((turn for turn in reversed(turns) if turn.turn_id == hook_turn), None)
                else:
                    supplied_hash = hashlib.sha256(supplied.strip().encode("utf-8", errors="surrogatepass")).hexdigest()[:16]
                    belongs_to_prior = any(supplied_hash in turn.delivered_hashes for turn in turns[:-1])
                    target = None if (belongs_to_prior or current.tail == "empty") else current
                if target is not None and not target.delivered:
                    target.delivered = True
                    if target.tail in ("thinking", "empty"):
                        retire = target
            clear_through = max((turn.position for turn in turns
                                 if turn.delivered or _is_empty_check_reset(turn.user_text)), default=-1)
            if prompt_reset:
                clear_through = max(clear_through, current.position)
                if prompt_not_written and (previous or current.tail in ("thinking", "empty")):
                    retire = current
            queue.extend(record for record in previous if clear_through < record["user"][0] < turns[0].position)
            last_crossed = latest_crossed.position if latest_crossed else -1
            for turn in turns:
                record = previous_by_position.get(turn.position)
                if record is None and not frontier < turn.position <= last_crossed:
                    continue
                if (turn.position <= clear_through or turn.tail == "closed"
                        or (record is not None and record["user"] != turn.key)):
                    continue
                queue.append({"user": turn.key, "confirmed": turn.tail == "empty"})
            queue = queue[-_PENDING_EMPTY_LIMIT:]
            ready = [record for record in queue if record["confirmed"] and record["user"][0] in by_position]

        notice = _EMPTY_CHECK_NOTICE if before_model and ready else ""
        if notice:
            queue = [record for record in queue if record not in ready]
        if stale or queue != previous or notice or (retire is not None and retire.position > frontier):
            if lock_on_change:
                with user_words.session_state_lock(state_dir, sid):
                    return refresh_pending_empty(payload, path, state_dir, logs_dir, sid, client, before_model=before_model)
            if stale:
                state.pop("pendingEmptyCheckCursor", None)
                cursor_turn = current
            else:
                cursor_turn = latest_crossed
                if retire is not None and (cursor_turn is None or retire.position > cursor_turn.position):
                    cursor_turn = retire
                if cursor_turn is not None and cursor_turn.position <= frontier:
                    cursor_turn = None
            if cursor_turn is not None:
                state["pendingEmptyCheckCursor"] = {"source": identity, "size": stat.st_size, "user": cursor_turn.key}
            state["pendingEmptyCheckSteps"] = queue
            _save_repeat_state(state_file, state, sid)

        for record in ready:
            if previous_by_position.get(record["user"][0], {}).get("confirmed"):
                continue
            try:
                user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                    "timestamp": get_current_iso_time(), "event": "Delivery:pattern_1b", "client": client,
                    "session_id": sid, "turn_cursor": record["user"][0], "delivery_anomaly": "pattern_1b",
                    "terminal_class": "thinking_only_empty",
                })
            except OSError:
                pass
        return _EmptyCheckResult(notice, prior_offsets)
    except (OSError, ValueError, TypeError, RecursionError):
        return _EmptyCheckResult(prior_turn_offsets=prior_offsets)


def clear_pending_empty_checks(state_dir: Path, logs_dir: Path, sid: str, client: str,
                               path: Optional[Path] = None) -> None:
    """新会话清掉旧待决步，防止随后重播旧回合。"""
    try:
        state_file = state_dir / f"{sid}_repeat_guard.json"
        if not user_words.valid_session_id(sid) or not state_file.is_file():
            return
        with user_words.session_state_lock(state_dir, sid):
            state = _load_or_reset_repeat_state(state_file, sid, logs_dir, client=client)
            if not state.get("pendingEmptyCheckSteps") and "pendingEmptyCheckCursor" not in state:
                return
            if path is not None:
                try:
                    stat = path.stat()
                    turns, _ = _empty_check_turns(path, stat.st_size, client)
                    if turns and _empty_check_stat_key(stat) == _empty_check_stat_key(path.stat()):
                        state["pendingEmptyCheckCursor"] = {
                            "source": _empty_check_source(path, stat), "size": stat.st_size, "user": turns[-1].key,
                        }
                except (OSError, ValueError, TypeError, RecursionError):
                    pass
            state["pendingEmptyCheckSteps"] = []
            _save_repeat_state(state_file, state, sid)
    except (OSError, ValueError, TypeError, RecursionError):
        pass


def check_native_pending_empty(payload: Dict[str, Any], state_dir: Path, logs_dir: Path,
                               client: str, *, before_model: bool) -> str:
    """原生事件按显式主轨迹尾部检查待决回合。"""
    if not payload.get("transcript_path") or os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0"):
        return ""
    try:
        resolve = user_words.codex_hook_session if client == "codex" else user_words.claude_hook_session
        sid, path, _, skip = resolve(payload)
        if skip or path is None:
            return ""
        return refresh_pending_empty(payload, path, state_dir, logs_dir, sid, client,
                                     before_model=before_model, lock_on_change=True).notice
    except (OSError, ValueError, TypeError, RecursionError):
        return ""


def clear_native_pending_empty(payload: Dict[str, Any], state_dir: Path, logs_dir: Path, client: str) -> None:
    try:
        sid = str(payload.get("session_id") or "").strip()
        if not user_words.valid_session_id(sid) or not (state_dir / f"{sid}_repeat_guard.json").is_file():
            return
        resolve = user_words.codex_hook_session if client == "codex" else user_words.claude_hook_session
        _, path, _, skip = resolve(payload)
        if not skip:
            clear_pending_empty_checks(state_dir, logs_dir, sid, client, path)
    except (OSError, ValueError, TypeError, RecursionError):
        pass


# ④ 短等待识别、数值标记与相邻回复相似度

def is_short_status_reply(text: str) -> bool:
    """判定回复是否属于无提问的短状态等待回复"""
    if not text:
        return False
    stripped = text.strip()
    if not stripped or len(stripped) > MAX_SHORT_REPLY_CHARS:
        return False

    low = stripped.lower()
    for qm in USER_DECISION_OR_QUESTION_MARKERS:
        if qm in low:
            return False

    return any(kw in low for kw in WAIT_KEYWORDS)


def normalize_reply_text(text: str) -> str:
    """归一化回复文本（去除标点与多余空白，但保留字母、汉字与数字以敏感识别迭代步数/残差变化）"""
    low = text.strip().lower()
    # 移除常见 ISO 时间戳如 2026-11-12T06:00:00 或 06:12:34，保留业务数值（步数、残差、百分比）
    low = re.sub(r"(?<!\d)\d{4}-\d{2}-\d{2}[t\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:z|[+-]\d{2}:\d{2})?(?![0-9a-z])", "", low)
    low = re.sub(r"(?<!\d)\d{2}:\d{2}:\d{2}(?!\d)", "", low)
    # 仅保留中英文字符、数字与科学计数法符号
    cleaned = re.sub(r"[^\w\u4e00-\u9fff.+-]+", " ", low)
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_number_tokens(norm_text: str) -> List[str]:
    """提取归一化文本中的数值标记（如迭代步数 100、残差 1e-5、进度 45）"""
    return re.findall(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?", norm_text)


def _strip_wait_boilerplate(norm_text: str) -> str:
    """剥离通用等待套话词汇，提取短状态回复的核心任务主语"""
    s = norm_text
    for tok in WAIT_BOILERPLATE_TOKENS:
        s = s.replace(tok, " ")
    return re.sub(r"\s+", "", s).strip()


def are_replies_homogeneous(prev_norm: str, curr_norm: str) -> bool:
    """
    严格比对相邻两条短等待回复是否同质：
    1. 归一化文本完全一致 -> 同质；
    2. 若包含数值指标（如迭代步数、残差、完成度）且数值发生变化 -> 属于真实进展汇报，绝不判为复读；
    3. 数值序列相同（或均无数值）时：
       - 整句序列相似度 >= SIMILARITY_THRESHOLD，或
        - 剥离通用等待套话后的核心主语一致 / 高度相似 -> 判为同质等待复读。
    这里比较相邻短句的字符序列，不对长篇技术报告执行 N-gram 或段落去重。
    """
    if not prev_norm or not curr_norm:
        return False
    if prev_norm == curr_norm:
        return True

    prev_nums = _extract_number_tokens(prev_norm)
    curr_nums = _extract_number_tokens(curr_norm)
    if prev_nums != curr_nums:
        return False

    if difflib.SequenceMatcher(None, prev_norm, curr_norm).ratio() >= SIMILARITY_THRESHOLD:
        return True

    core_prev = _strip_wait_boilerplate(prev_norm)
    core_curr = _strip_wait_boilerplate(curr_norm)
    if core_prev == core_curr:
        return True
    if core_prev and core_curr:
        return difflib.SequenceMatcher(None, core_prev, core_curr).ratio() >= CORE_SIMILARITY_THRESHOLD
    return False


# ④.5 可见正文输出退化检测（尾随/末段空行失控与内部思考/自检通道泄露）

_THOUGHT_LEAK_CHANNEL_RE = re.compile(
    r"(?:"
    r"why\s+did\s+my\s+thought\s+slip|"
    r"thought\s+slip(?:ped)?\s+out|"
    r"didn['’]t\s+close\s+(?:my\s+)?thought|"
    r"i(?:'m|’m|\s+am)\s+inside\s+<?thought>?|"
    r"emitted\s+it\s+in\s+(?:the\s+)?output\s+(?:channel|again)|"
    r"already\s+wrote\b.{0,48}\bin\s+the\s+output\s+channel|"
    r"in\s+the\s+output\s+channel\s+and\s+then\s+kept\s+typing|"
    r"</thought>"
    r")",
    re.IGNORECASE,
)
_THOUGHT_SELFCHECK_PREFIX_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?失[误誤]\s*(?:check|检查|檢查)?\s*(?:[:：\-—→>？?]|$)",
    re.IGNORECASE,
)
_THOUGHT_SELFCHECK_PANIC_RE = re.compile(
    r"(?:"
    r"wait\s+a\s+second|"
    r"stop\s+immediately|"
    r"zero\s+stray\s+(?:lines|text)|"
    r"clean\s+output\s+(?:ready|only)|"
    r"just\s+clean\s+chinese\s+text|"
    r"delete\s+that\s+before\s+typing|"
    r"never\s+put\s+that\s+in\s+output|"
    r"no\s+more\s+tokens|"
    r"inside\s+<?thought>?|"
    r"output\s+channel|"
    r"\bno\s*!"
    r")",
    re.IGNORECASE,
)


def _measure_unquoted_blank_runs(text: str) -> Tuple[int, int]:
    """统计原始可见正文的真实尾随换行数与围栏代码块之外的最大连续换行数。"""
    if not text:
        return 0, 0
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    true_trailing_nl = len(norm) - len(norm.rstrip("\n"))
    max_blank_nl = true_trailing_nl
    fence = ""
    blank_lines = 0
    saw_content = False
    for line in norm.split("\n"):
        match = user_words.MARKDOWN_FENCE_RE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = ""
                saw_content = True
            blank_lines = 0
            continue
        if match:
            if blank_lines > 0:
                gap_nl = blank_lines + (1 if saw_content else 0)
                if gap_nl > max_blank_nl:
                    max_blank_nl = gap_nl
            fence = match[1]
            blank_lines = 0
            continue
        if not line.strip():
            blank_lines += 1
            if blank_lines > max_blank_nl:
                max_blank_nl = blank_lines
        else:
            if blank_lines > 0:
                gap_nl = blank_lines + (1 if saw_content else 0)
                if gap_nl > max_blank_nl:
                    max_blank_nl = gap_nl
            blank_lines = 0
            saw_content = True
    return true_trailing_nl, max_blank_nl


def _detect_visible_thought_leak(text: str) -> Optional[str]:
    """检测剥离围栏代码、引用块与行内代码后，可见正文中是否混入内部思考/自检通道泄露。"""
    if not text:
        return None
    unquoted = [_strip_inline_code_spans(line) for line in user_words.markdown_unquoted_lines(text)]
    for idx, line in enumerate(unquoted):
        seg = line.strip()
        if not seg:
            continue
        if _THOUGHT_LEAK_CHANNEL_RE.search(seg):
            return "thought_channel_leak"
        if _THOUGHT_SELFCHECK_PREFIX_RE.match(seg):
            window = seg
            if idx + 1 < len(unquoted) and unquoted[idx + 1].strip():
                window = seg + " " + unquoted[idx + 1].strip()
            if _THOUGHT_SELFCHECK_PANIC_RE.search(window):
                return "thought_selfcheck_leak"
    return None


def inspect_output_degeneration(text: str) -> Dict[str, Any]:
    """在任何 strip/归一化前检查可见正文的尾随空行失控与思考通道泄露。"""
    true_trailing_nl, max_blank_nl = _measure_unquoted_blank_runs(text)
    leak_kind = _detect_visible_thought_leak(text)
    blank_severity = "none"
    if max_blank_nl >= TRAILING_NEWLINES_EXTREME_MIN:
        blank_severity = "extreme"
    elif max_blank_nl >= TRAILING_NEWLINES_SEVERE_MIN:
        blank_severity = "severe"
    elif max_blank_nl >= TRAILING_NEWLINES_ADVISORY_MIN:
        blank_severity = "advisory"
    return {
        "true_trailing_nl": true_trailing_nl,
        "max_blank_nl": max_blank_nl,
        "blank_severity": blank_severity,
        "leak_kind": leak_kind,
    }


def _build_degeneration_block_reason() -> str:
    return (
        "【user-guard 输出退化守卫】检测到上一条可见正文末尾混入异常连续空行或内部自检/思考片段。"
        "请仅重新输出面向用户的简洁干净正文并立即结束，不要在句末追加多余空行，也不要复述、引用或解释本提醒。"
    )


def _check_output_degeneration_locked(
    payload: Dict[str, Any],
    reply: str,
    state_file: Path,
    state: Dict[str, Any],
    record: Dict[str, Any],
    state_dir: Path,
    logs_dir: Optional[Path],
    sid: str,
    turn_key: str,
    step_idx: Optional[int],
    decision: str,
    *,
    client: str,
    message_id: str = "",
) -> Optional[Dict[str, Any]]:
    """对可见正文的尾随空行失控与思考通道泄露执行软告警与受上限约束的硬阻断。"""
    diag = inspect_output_degeneration(reply)
    leak_kind = diag["leak_kind"]
    blank_sev = diag["blank_severity"]
    max_blank = int(diag["max_blank_nl"])
    if not leak_kind and blank_sev == "none":
        return None

    prev_severe_hits = int(record.get("severeBlankLineHits", 0))
    new_severe_hits = prev_severe_hits + 1 if blank_sev in ("severe", "extreme") else prev_severe_hits
    blocked_sigs: List[str] = record.setdefault("blockedSignatures", [])
    session_blocks = int(state.get("degenerationBlockCount", 0))

    should_block = bool(
        leak_kind
        or blank_sev == "extreme"
        or (blank_sev == "severe" and new_severe_hits >= 2)
    )
    can_block = (
        should_block
        and "degen:turn" not in blocked_sigs
        and session_blocks < DEGENERATION_SESSION_BLOCK_LIMIT
        and not _heavy_report_blocked(state_dir, sid, turn_key, payload)
    )

    candidate_state = copy.deepcopy(state)
    cand_rec = candidate_state["turns"][turn_key]
    cand_rec["severeBlankLineHits"] = new_severe_hits
    if can_block:
        cand_rec["lastStepIndex"] = step_idx
        if client != "antigravity":
            cand_rec["lastMessageId"] = message_id
        cand_rec.setdefault("blockedSignatures", []).append("degen:turn")
        candidate_state["degenerationBlockCount"] = session_blocks + 1
    _save_repeat_state(state_file, candidate_state, sid)
    record["severeBlankLineHits"] = new_severe_hits
    if can_block:
        record["lastStepIndex"] = step_idx
        if client != "antigravity":
            record["lastMessageId"] = message_id
        blocked_sigs.append("degen:turn")
        state["degenerationBlockCount"] = session_blocks + 1

    kind_label = leak_kind or f"blank_lines_{blank_sev}"
    try:
        if can_block:
            if logs_dir is not None and client != "antigravity":
                user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                    "event": "Stop:output_degeneration", "client": client, "session_id": sid,
                    "turn_key": turn_key, "kind": kind_label, "max_blank_nl": max_blank,
                })
            else:
                log_event(
                    "Stop:reply_repeat_guard",
                    sid,
                    f"BLOCKED output degeneration ({kind_label}, max_blank_nl={max_blank}) in {turn_key}",
                )
        else:
            if logs_dir is not None and client != "antigravity":
                user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                    "event": "Stop:advisory:output_degeneration", "client": client, "session_id": sid,
                    "turn_key": turn_key, "kind": kind_label, "max_blank_nl": max_blank,
                    "severe_hits": new_severe_hits, "session_blocks": session_blocks,
                })
            else:
                log_event(
                    "Stop:advisory:output_degeneration",
                    sid,
                    f"OBSERVED output degeneration ({kind_label}, max_blank_nl={max_blank}, "
                    f"severe_hits={new_severe_hits}, session_blocks={session_blocks}) in {turn_key}",
                )
    except OSError:
        pass

    if can_block:
        return {
            "decision": decision,
            "reason": _build_degeneration_block_reason(),
        }
    return None


# ⑤ Stop 交接终审与每回合一次的防重复提醒

def _native_completion_bill(payload, state=None):
    import status_guard

    path = status_guard._dispatch_transcript(payload)
    native_turn, all_calls = status_guard._native_turn_snapshot(payload, all_turns=True)
    calls = [c for c in all_calls if not c.get("denied")]
    if path is None or not calls:
        return None
    pending = {str(c["call_id"]): c for c in calls if c["call_id"]}
    unidentified_by_index: Dict[int, List[Dict[str, Any]]] = {}
    for c in all_calls:
        if not c["call_id"]:
            unidentified_by_index.setdefault(int(c["index"]), []).append(c)
    agy_batch_slots: List[Optional[Dict[str, Any]]] = []
    agents, tasks, wait_calls, completed = {}, {}, {}, {}
    first_call = min(c["index"] for c in all_calls)

    def finish(key, call, raw, failed=False, log=""):
        parsed = user_words._parse_codex_json_maybe(raw) if isinstance(raw, str) else raw
        parsed = parsed if isinstance(parsed, dict) else {}
        status = str(parsed.get("status") or "").lower()
        if status in ("running", "pending", "in_progress", "async_launched", "queued"):
            return
        args = call["args"]
        usage = parsed.get("token_usage") or parsed.get("usage") or {}
        channel = {"run_workflow": "native_workflow", "swarm": "native_swarm"}.get(call["name"], "native_subagent")
        completed[key] = {"stream_id": key, "channel": channel,
                          "native_id": str(call["call_id"] or key), "readonly": status_guard._native_readonly(args),
                          "engine": args.get("TypeName") or args.get("typeName") or args.get("agent_type") or args.get("subagent_type") or call["name"],
                          "model": args.get("model") or "继承主会话",
                          "status": "失败" if failed or parsed.get("error") or status in ("failed", "errored", "timeout", "timed_out") else "完成返回",
                          "token_usage": usage if isinstance(usage, dict) else {},
                          "receipt_file": log or str(path.resolve()) + "#" + key}
    try:
        with path.open("rb") as source:
            for index, line in enumerate(source):
                if index < first_call:
                    continue
                try:
                    entry = json.loads(user_words.decode_jsonl_line(line))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(entry, dict):
                    continue
                typ = entry.get("type")
                explicit_turn = typ == "USER_INPUT" or entry.get("source") == "USER_EXPLICIT"
                if typ == "user":
                    u_text, u_kind = user_words.claude_user_content(entry)
                    explicit_turn = bool(u_text and u_kind in ("user_input", "queued_command"))
                elif typ == "response_item":
                    rec_u = entry.get("payload")
                    if isinstance(rec_u, dict) and rec_u.get("type") == "message" and rec_u.get("role") == "user":
                        _, word = user_words._extract_codex_record(entry, index)
                        if word:
                            word["source_path"] = str(path)
                        explicit_turn = bool(word and user_words._codex_word_from_record(word))
                if explicit_turn:
                    completed.clear()
                    agy_batch_slots.clear()
                if typ == "PLANNER_RESPONSE":
                    raw_tcs = entry.get("tool_calls")
                    if isinstance(raw_tcs, list) and raw_tcs:
                        agy_batch_slots.clear()
                        step_native_queue = list(unidentified_by_index.get(index, []))
                        for tc in raw_tcs:
                            if not isinstance(tc, dict):
                                continue
                            if tc.get("call_id") or tc.get("id"):
                                continue
                            tc_name = status_guard._native_tool_name(str(tc.get("name") or ""))
                            tc_args = tc.get("args", tc.get("arguments", tc.get("input", {})))
                            if isinstance(tc_args, str):
                                try:
                                    tc_args = json.loads(tc_args)
                                except (ValueError, RecursionError):
                                    tc_args = {}
                            if isinstance(tc_args, dict) and status_guard._native_dispatch(tc_name, tc_args):
                                matched_c = next((item for item in step_native_queue if item["name"] == tc_name), None)
                                if matched_c is not None:
                                    step_native_queue.remove(matched_c)
                                    agy_batch_slots.append(matched_c)
                                else:
                                    agy_batch_slots.append(None)
                            else:
                                agy_batch_slots.append(None)
                    continue
                if typ in ("GENERIC", "TOOL_RESULT", "TOOL_RESPONSE"):
                    result = entry.get("tool_result") or entry
                    if not isinstance(result, dict):
                        continue
                    key = user_words._tool_call_id(result) or user_words._tool_call_id(entry)
                    raw = entry.get("content") or result.get("output") or ""
                    call = pending.get(key)
                    if call is None and not key and agy_batch_slots:
                        raw_str = str(raw)
                        if "tool call denied by pre-tool hook" in raw_str.lower():
                            matched_pos = next(
                                (i for i, s in enumerate(agy_batch_slots) if s is not None and s.get("denied")),
                                next((i for i, s in enumerate(agy_batch_slots) if s is not None), 0),
                            )
                            agy_batch_slots.pop(matched_pos)
                            continue
                        if user_words.parse_agy_created_subagent(raw_str) is not None:
                            matched_pos = next(
                                (i for i, s in enumerate(agy_batch_slots)
                                 if s is not None and not s.get("denied") and s["name"] == "invoke_subagent"),
                                next((i for i, s in enumerate(agy_batch_slots) if s is not None and not s.get("denied")), 0),
                            )
                        elif (
                            re.search(r"running (?:in (?:the )?background|as a background task)", raw_str, re.I)
                            and not re.search(r"Task Description:[^\n]*(?:cae_harness\.py|python|git|\$)", raw_str, re.I)
                            and any(s is not None and not s.get("denied") and s["name"] == "run_workflow" for s in agy_batch_slots)
                        ):
                            matched_pos = next(
                                (i for i, s in enumerate(agy_batch_slots)
                                 if s is not None and not s.get("denied") and s["name"] == "run_workflow"),
                                0,
                            )
                        elif None in agy_batch_slots and re.search(
                            r"(?:Showing lines|Partial read|Command exited|Created file|Made \d+ replacement|Task Description:[^\n]*(?:cae_harness\.py|python|git|\$))",
                            raw_str,
                        ):
                            matched_pos = agy_batch_slots.index(None)
                        else:
                            matched_pos = 0
                        call = agy_batch_slots.pop(matched_pos)
                        if call is not None and not call.get("denied"):
                            key = f"agy-step-{call['index']}-{call['name']}-{index}"
                    if call is None or call.get("denied"):
                        continue
                    if call["name"] == "run_workflow":
                        task = re.search(r"running (?:in (?:the )?background|as a background task).*?(task-[A-Za-z0-9_-]+)", str(raw), re.I | re.S)
                        if task:
                            tasks[task.group(1)] = call
                        elif not re.search(r"running (?:in (?:the )?background|as a background task)|Created the following|in_progress", str(raw), re.I):
                            finish(key, call, raw, bool(entry.get("error") or result.get("error")))
                    else:
                        meta = user_words.parse_agy_created_subagent(str(raw))
                        if meta is not None:
                            if meta.get("conversationId"):
                                agents[str(meta["conversationId"])] = (call, str(meta.get("logAbsoluteUri") or ""))
                        elif not re.search(r"running|pending|spawned", str(raw), re.I):
                            finish(key, call, raw, bool(entry.get("error") or result.get("error")))
                elif typ == "SYSTEM_MESSAGE":
                    content = str(entry.get("content") or "")
                    sender, body = user_words._extract_agy_subagent_return_body(content)
                    if sender in agents and body:
                        # 跳过多轮交互子代理（如 /teamwork）的访谈准备/中间询问/待批子票据消息，不误判为最终完工
                        is_intermediate = bool(re.search(
                            r"Your Teamwork run is being prepared|putting together a short task interview|"
                            r"运行正在准备中|【待确认派工|状态[：:]\s*`*PENDING`*",
                            body,
                            re.I,
                        ))
                        if not is_intermediate:
                            call, log = agents[sender]
                            finish(sender, call, body, log=log)
                    notice = re.search(r"\[Message\][^\n]*\bsender=([^\s]+)[^\n]*\bcontent=(.*)", content, re.S)
                    if notice:
                        task_id = notice.group(1).rsplit("/", 1)[-1]
                        if task_id in tasks and re.search(r"finished|completed|failed|timed out|完成|失败|超时", notice.group(2), re.I):
                            finish(task_id, tasks[task_id], notice.group(2), bool(re.search(
                                r"failed|timed out|失败|超时", notice.group(2), re.I)))
                elif typ == "user":
                    raw_msg = entry.get("message")
                    msg = raw_msg if isinstance(raw_msg, dict) else {}
                    result = entry.get("toolUseResult") or {}
                    if not isinstance(result, dict):
                        result = {}
                    if result.get("status") in ("async_launched", "running", "pending", "in_progress"):
                        aid = str(result.get("agentId") or result.get("agent_id") or result.get("task_id") or "")
                        for block in msg.get("content", []) if isinstance(msg.get("content"), list) else []:
                            if not isinstance(block, dict):
                                continue
                            key = str(block.get("tool_use_id") or "")
                            if aid and key in pending:
                                agents[aid] = (pending[key], result.get("agent_transcript_path") or result.get("transcript_path") or "")
                        continue
                    for block in msg.get("content", []) if isinstance(msg.get("content"), list) else []:
                        if not isinstance(block, dict):
                            continue
                        key = str(block.get("tool_use_id") or "")
                        if block.get("type") == "tool_result" and key in pending:
                            finish(key, pending[key], result or block.get("content"), bool(block.get("is_error")),
                                   result.get("agent_transcript_path") or result.get("transcript_path") or "")
                        elif block.get("type") == "tool_result" and wait_calls.get(key) in agents:
                            aid = wait_calls[key]
                            call, log = agents[aid]
                            finish(aid, call, result or block.get("content"), bool(block.get("is_error")), log)
                elif typ == "assistant":
                    raw_msg = entry.get("message")
                    msg = raw_msg if isinstance(raw_msg, dict) else {}
                    for block in msg.get("content", []) if isinstance(msg.get("content"), list) else []:
                        if not isinstance(block, dict) or block.get("name") != "TaskOutput":
                            continue
                        args = block.get("input") or {}
                        if isinstance(args, dict):
                            wait_calls[str(block.get("id") or "")] = str(args.get("task_id") or "")
                elif typ == "response_item":
                    raw_rec = entry.get("payload")
                    rec = raw_rec if isinstance(raw_rec, dict) else {}
                    if rec.get("type") != "function_call_output":
                        continue
                    key = str(rec.get("call_id") or "")
                    raw = user_words._parse_codex_json_maybe(rec.get("output"))
                    if not isinstance(raw, dict):
                        continue
                    if key in pending and raw.get("agent_id"):
                        agents[str(raw["agent_id"])] = (pending[key], raw.get("log_path") or "")
                    states = raw.get("status")
                    if isinstance(states, dict):
                        for aid, result in states.items():
                            if aid not in agents:
                                continue
                            terminal = isinstance(result, dict) and any(k in result for k in ("completed", "failed", "errored"))
                            if terminal:
                                call, log = agents[aid]
                                finish(aid, call, result, "failed" in result or "errored" in result, log)
                    elif key in pending and (raw.get("completed") or raw.get("status") in ("completed", "failed", "errored")):
                        finish(key, pending[key], raw)
    except OSError:
        return None
    reported = set((state or {}).get("reported_native_ids", []))
    rows = [row for row in completed.values() if row["native_id"] not in reported]
    if not rows or not (len(completed) >= status_guard._heavy_min_streams() or any(
            r["channel"] in ("native_workflow", "native_swarm") or not r["readonly"] for r in rows)):
        return None
    token_keys = ("input_tokens", "cached_input_tokens", "output_tokens", "total_tokens")
    summary = {key: sum(row["token_usage"][key] for row in rows
                        if type(row["token_usage"].get(key)) is int)
               for key in token_keys if any(type(row["token_usage"].get(key)) is int for row in rows)}
    return {"streams": rows, "receipt_file": str(path.resolve()), "token_usage_summary": summary,
            "native": True, "turn_key": native_turn, "all_succeeded": all(row["status"] != "失败" for row in rows)}


def _render_heavy_bill(entries):
    lines = ["| 流号 | 通道与模型 | 执行结果 | Token 明细与回执路径 |",
             "| --- | --- | --- | --- |"]
    def usage_text(usage):
        if not isinstance(usage, dict):
            usage = {}
        numbers = {k: v for k, v in usage.items() if k.endswith("tokens") and type(v) is int}
        if not numbers:
            return "该通道未单独暴露 Token 整数，无法统计"
        source = "（超时前部分用量，cli_partial_on_timeout）" if usage.get("usage_source") == "cli_partial_on_timeout" else ""
        return json.dumps(numbers, ensure_ascii=False, sort_keys=True) + source
    for entry in entries:
        for row in entry.get("streams", []):
            outcome = row.get("status") or ("成功" if row.get("succeeded") else "失败")
            if outcome == "blocked":
                outcome = "已阻断 / blocked"
                if isinstance(row.get("blockage"), dict) and row["blockage"].get("reason"):
                    outcome += " / " + str(row["blockage"]["reason"])
            elif "succeeded" in row:
                outcome = ("成功" if row["succeeded"] else "失败") + " / " + str(outcome)
            lines.append("| " + " | ".join(str(v).replace("\r\n", "\n").replace("\r", " ").replace("\n", " ").replace("|", "\\|") for v in (
                row.get("stream_id", "未提供流号"), str(row.get("channel") or "cae_harness_headless") + " " +
                str(row.get("engine") or "未提供 agent") + " / " + str(row.get("model") or "未提供模型"),
                outcome, usage_text(row.get("token_usage")) + "；" + str(row.get("receipt_file") or entry.get("receipt_file") or "未提供回执路径"))) + " |")
        lines.append("Token 汇总：" + usage_text(entry.get("token_usage_summary")) + "；回执：" + str(entry.get("receipt_file") or "未提供").replace("\r\n", "\n").replace("\r", " ").replace("\n", " "))
        rec_file = str(entry.get("reconcile_file") or "").strip()
        if rec_file:
            rec_sum = str(entry.get("reconcile_summary") or "").strip()
            suffix = f"（{rec_sum}）" if rec_sum else ""
            lines.append("机械对账表：" + rec_file.replace("\r\n", "\n").replace("\r", " ").replace("\n", " ") + suffix)
    return "\n".join(lines)


def _heavy_report_blocked(state_dir, sid, turn_key, payload):
    state = user_words._read_state_json(state_dir / (sid + "_heavy_report_guard.json")) or {}
    if state.get("native_turn"):
        import status_guard
        native_turn, calls = status_guard._native_turn_snapshot(payload)
        if calls and state["native_turn"] == native_turn:
            return state.get("blocked") is True
    return state.get("turn") == turn_key and state.get("blocked") is True


def _has_token_report(reply: str) -> bool:
    if re.search(
        r"tokens?[^\n。；]*\d|\d[\d, ]*[`*_]*\s*[`*_]*tokens?"
        r"|tokens?[^\n。；]*(?:未.*(?:暴露|提供|统计)|无法|不.*(?:暴露|提供))"
        r"|未[^\n。；]*(?:暴露|提供)[^\n。；]*tokens?",
        reply,
        re.I,
    ):
        return True
    # 兼容 Markdown 表格账单：表头含 Token 列、紧随分隔线且对应 Token 列单元格含数字或未上报说明。
    lines = reply.splitlines()
    for idx in range(len(lines) - 2):
        hdr = lines[idx]
        sep = lines[idx + 1]
        if (
            "|" in hdr
            and re.search(r"tokens?", hdr, re.I)
            and re.match(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$", sep)
        ):
            hdr_cells = [c.strip() for c in hdr.strip().strip("|").split("|")]
            token_cols = [c_idx for c_idx, cell in enumerate(hdr_cells) if re.search(r"tokens?", cell, re.I)]
            if not token_cols:
                continue
            for row in lines[idx + 2:]:
                if "|" not in row:
                    break
                row_cells = [c.strip() for c in row.strip().strip("|").split("|")]
                for c_idx in token_cols:
                    if c_idx < len(row_cells) and re.search(r"\d|无法统计|未暴露|未提供|未上报|不暴露|不提供", row_cells[c_idx]):
                        return True
    return False


_TOKEN_INT_RE = re.compile(r"(?<![A-Za-z0-9_])(?<!\d\.)(?<!\d,)(\d{1,3}(?:,\d{3})+|\d+)(?![A-Za-z0-9_]|,\d|\.[A-Za-z0-9_])")
_TOKEN_NOISE_STRIP_RE = re.compile(
    r"\]\([^)\n]+\)"
    r"|(?:file|https?)://\S+"
    r"|(?<![A-Za-z0-9_])\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?Z?)?(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])\d+(?:\.\d+)?\s*(?:(?:ms|sec|s|KiB|MiB|GiB|KB|MB|GB)(?![A-Za-z0-9_])|秒|分钟|小时)"
    r"|(?<![A-Za-z0-9_])\d+\s*(?:个|份|路|轮|条|次|项|行|处|页|文件|测试|字节)",
    re.I,
)
_TOKEN_CONTEXT_LINE_RE = re.compile(
    r"tokens?|total_tokens|input_tokens|output_tokens|cached_input_tokens|reasoning_tokens|用量|汇总|总计",
    re.I,
)
_TOKEN_EXPLICIT_SUMMARY_RE = re.compile(
    r"(?:token\s*(?:汇总|总计|合计)|总\s*tokens?|汇总|总计|合计)\s*[:：=]?\s*(?:共\s*)?[`*_]*(\d{1,3}(?:,\d{3})+|\d+)(?![A-Za-z0-9_]|,\d|\.[A-Za-z0-9_])",
    re.I,
)
_TOKEN_TOTAL_KEY_RE = re.compile(
    r"\btotal_tokens\s*[:：=]\s*[`*_]*(\d{1,3}(?:,\d{3})+|\d+)(?![A-Za-z0-9_]|,\d|\.[A-Za-z0-9_])",
    re.I,
)
_TOKEN_SUMMARY_MARKER_RE = re.compile(r"汇总|总计|合计|token_usage_summary", re.I)
_TOKEN_UNREPORTED_RE = re.compile(r"无法统计|未暴露|未提供|未上报|不暴露|不提供|unreported|unknown|N/?A", re.I)
_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")


def _strip_token_noise(text: str, run_ids: Sequence[str] = ()) -> str:
    cleaned = _TOKEN_NOISE_STRIP_RE.sub(" ", text)
    for rid in run_ids:
        if not rid:
            continue
        cleaned = re.sub(re.escape(rid), " ", cleaned, flags=re.I)
        if len(rid) >= 8:
            cleaned = re.sub(re.escape(rid[:8]), " ", cleaned, flags=re.I)
    return cleaned


def _extract_reply_ints(text: str, run_ids: Sequence[str] = ()) -> set:
    cleaned = _strip_token_noise(text, run_ids)
    values = set()
    for match in _TOKEN_INT_RE.finditer(cleaned):
        try:
            values.add(int(match.group(1).replace(",", "")))
        except ValueError:
            continue
    return values


def _collect_token_context_ints_and_table_rows(reply: str, run_ids: Sequence[str] = ()) -> Tuple[set, Dict[int, set]]:
    """提取回复中 Token 语境下的规范化整数集合，以及 Markdown 表格每行 Token 列的整数集合。"""
    lines = reply.splitlines()
    context_ints: set = set()
    table_token_ints_by_line: Dict[int, set] = {}
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if (
            idx + 2 < len(lines)
            and "|" in line
            and re.search(r"tokens?|用量", line, re.I)
            and _MD_TABLE_SEP_RE.match(lines[idx + 1])
        ):
            hdr_cells = [c.strip() for c in line.strip().strip("|").split("|")]
            token_cols = [c_idx for c_idx, cell in enumerate(hdr_cells) if re.search(r"tokens?|用量", cell, re.I)]
            if token_cols:
                r_idx = idx + 2
                while r_idx < len(lines) and "|" in lines[r_idx]:
                    row_cells = [c.strip() for c in lines[r_idx].strip().strip("|").split("|")]
                    row_ints: set = set()
                    for c_idx in token_cols:
                        if c_idx < len(row_cells):
                            row_ints.update(_extract_reply_ints(row_cells[c_idx], run_ids))
                    if row_ints:
                        table_token_ints_by_line[r_idx] = row_ints
                        context_ints.update(row_ints)
                    r_idx += 1
                idx = r_idx
                continue
        if _TOKEN_CONTEXT_LINE_RE.search(line):
            # 按句号/分号/换行分句，仅从命中 Token/用量/汇总语境的分句收集数字，避免正文“修改 12 个文件”偶然冒充 total_tokens=12。
            for clause in re.split(r"[。；;\n]", line):
                if _TOKEN_CONTEXT_LINE_RE.search(clause):
                    context_ints.update(_extract_reply_ints(clause, run_ids))
        idx += 1
    return context_ints, table_token_ints_by_line


def _verify_heavy_token_truth(reply: str, entries: Sequence[Dict[str, Any]]) -> Tuple[bool, str]:
    """核验回复中汇报的 Token 整数是否与磁盘重负载账单真实暴露值一致。

    同时兼容单行汇总写法、多条目合并总计、Markdown 表格、千分位逗号、英文句末句点及
    unreported_by_cli 诚实说明，并拦截汇总错报/自相矛盾、子串冒充（123 冒充 12）、
    同句噪声诱饵、同流多行/同行张冠李戴、跨运行同名流混淆以及全未暴露时的虚报整数。
    """
    ext_entries = [e for e in entries if isinstance(e, dict) and not e.get("native")]
    if not ext_entries:
        return True, ""

    run_ids = [str(e.get("run_id") or "") for e in ext_entries if e.get("run_id")]
    context_ints, table_token_ints_by_line = _collect_token_context_ints_and_table_rows(reply, run_ids)
    lines = reply.splitlines()

    def _int_or_none(val: Any) -> Optional[int]:
        return val if type(val) is int else None

    def _sid_pattern(sid_tok: str) -> str:
        return rf"(?<![A-Za-z0-9_.-]){re.escape(sid_tok)}(?!(?:[A-Za-z0-9_-]|\.[A-Za-z0-9_-]))"

    def _line_has_sid(line_text: str, sid_tok: str) -> bool:
        if not sid_tok:
            return False
        return bool(re.search(_sid_pattern(sid_tok), line_text, re.I))

    def _row_matches_ints(r_total: Optional[int], r_in: Optional[int], r_out: Optional[int], vals: set) -> bool:
        total_hit = (r_total is not None and r_total in vals)
        parts_hit = (r_in is not None and r_out is not None and r_in in vals and r_out in vals)
        single_part_hit = (
            r_total is None
            and any(v is not None for v in (r_in, r_out))
            and all(v in vals for v in (r_in, r_out) if v is not None)
        )
        return bool(total_hit or parts_hit or single_part_hit)

    exposed_entry_totals: List[int] = []
    exposed_entry_parts: List[Tuple[Optional[int], Optional[int]]] = []
    all_ext_sids: List[str] = []
    exposed_rows_by_sid: Dict[str, List[Dict[str, Any]]] = {}
    any_exposed_row_int = False

    # 为每个外部条目预构建唯一标识线索（用于跨运行复用同名 S1 时按 run_id/回执/对账文件名归属）。
    receipt_fname_counts: Dict[str, int] = {}
    for entry in ext_entries:
        rf = str(entry.get("receipt_file") or "").replace("\\", "/").rsplit("/", 1)[-1].casefold()
        if rf:
            receipt_fname_counts[rf] = receipt_fname_counts.get(rf, 0) + 1

    entry_markers: List[List[str]] = []
    for e_idx, entry in enumerate(ext_entries):
        markers: List[str] = []
        rid = str(entry.get("run_id") or "").strip()
        if rid:
            markers.append(rid)
            if len(rid) >= 8:
                markers.append(rid[:8])
        rf_name = str(entry.get("receipt_file") or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if rf_name and receipt_fname_counts.get(rf_name.casefold(), 0) == 1:
            markers.append(rf_name)
        rec_name = str(entry.get("reconcile_file") or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if rec_name:
            markers.append(rec_name)
        entry_markers.append(markers)

        summary = entry.get("token_usage_summary") if isinstance(entry.get("token_usage_summary"), dict) else {}
        s_total = _int_or_none(summary.get("total_tokens"))
        s_in = _int_or_none(summary.get("input_tokens"))
        s_out = _int_or_none(summary.get("output_tokens"))
        rows = [r for r in (entry.get("streams") or []) if isinstance(r, dict)]
        for r in rows:
            rsid = str(r.get("stream_id") or "").strip()
            if rsid:
                all_ext_sids.append(rsid)
            tu = r.get("token_usage") if isinstance(r.get("token_usage"), dict) else {}
            r_total = _int_or_none(tu.get("total_tokens"))
            r_in = _int_or_none(tu.get("input_tokens"))
            r_out = _int_or_none(tu.get("output_tokens"))
            if r_total is not None or r_in is not None or r_out is not None:
                any_exposed_row_int = True
                if rsid:
                    exposed_rows_by_sid.setdefault(rsid.casefold(), []).append({
                        "entry_idx": e_idx,
                        "stream_id": rsid,
                        "r_total": r_total,
                        "r_in": r_in,
                        "r_out": r_out,
                    })
        row_totals = [_int_or_none((r.get("token_usage") or {}).get("total_tokens")) for r in rows]
        if rows and all(v is not None for v in row_totals):
            # 全部流均暴露 total_tokens 时，以流算术和作为权威汇总真值（防旧 summary 残留不一致）。
            s_total = sum(v for v in row_totals if v is not None)
        elif s_total is None and rows:
            valid_totals = [v for v in row_totals if v is not None]
            if valid_totals:
                s_total = sum(valid_totals)
        if s_total is not None:
            exposed_entry_totals.append(s_total)
        elif s_in is not None or s_out is not None:
            exposed_entry_parts.append((s_in, s_out))

    # 0) 全部外部账单均未暴露任何整数 Token 时，严禁凭空虚报具体整数 Token。
    if not exposed_entry_totals and not exposed_entry_parts and not any_exposed_row_int:
        if context_ints and not _TOKEN_UNREPORTED_RE.search(reply):
            return False, "磁盘账单未暴露整数 Token（unreported_by_cli），回复须如实说明未暴露或无法统计，不可虚报整数 Token。"
        return True, ""

    unique_sids = list(dict.fromkeys(all_ext_sids))

    # 1) 汇总层真值校验：暴露了整数 total_tokens 时，回复 Token 语境下必须出现真实汇总值（多条目支持各条汇总或合并总和），
    #    且任何显式声明的汇总数字均不得与真值矛盾（阻断“S1 明细 12 + 显式汇总 13”绕过）。
    if exposed_entry_totals:
        grand_total = sum(exposed_entry_totals)
        allowed_summary_totals = set(exposed_entry_totals) | {grand_total}
        if len(exposed_entry_totals) == 1:
            expected_total = exposed_entry_totals[0]
            expected_desc = f"total_tokens={expected_total}"
            if expected_total not in context_ints:
                return False, f"回复中的 Token 汇总数值与磁盘账单真值（{expected_desc}）不符。"
        else:
            expected_desc = f"各次汇总 {exposed_entry_totals}，合并总计 {grand_total}"
            all_each_present = all(val in context_ints for val in exposed_entry_totals)
            grand_present = grand_total in context_ints
            if not (all_each_present or grand_present):
                return False, f"回复中的 Token 汇总数值与磁盘账单真值不符（{expected_desc}）。"

        for l_idx, line in enumerate(lines):
            if l_idx in table_token_ints_by_line:
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                first_cell = cells[0] if cells else ""
                if (
                    first_cell
                    and re.search(r"^(?:token\s*)?(?:汇总|总计|合计|total|summary)$|汇总|总计|合计", first_cell, re.I)
                    and not any(_line_has_sid(first_cell, s) for s in unique_sids)
                ):
                    row_vals = table_token_ints_by_line[l_idx]
                    if row_vals and not (row_vals & allowed_summary_totals):
                        return False, f"表格汇总行 Token 数值（{sorted(row_vals)}）与磁盘账单真值（{expected_desc}）不符。"
                continue
            line_has_any_sid = any(_line_has_sid(line, s) for s in unique_sids)
            for clause in re.split(r"[。；;\n]", line):
                if not clause.strip():
                    continue
                cleaned_clause = _strip_token_noise(clause, run_ids)
                for m in _TOKEN_EXPLICIT_SUMMARY_RE.finditer(cleaned_clause):
                    val = int(m.group(1).replace(",", ""))
                    if val not in allowed_summary_totals:
                        return False, f"回复中显式声明的 Token 汇总数值（{val}）与磁盘账单真值（{expected_desc}）不符。"
                clause_has_summary = bool(_TOKEN_SUMMARY_MARKER_RE.search(clause))
                if clause_has_summary or not line_has_any_sid:
                    for m in _TOKEN_TOTAL_KEY_RE.finditer(cleaned_clause):
                        val = int(m.group(1).replace(",", ""))
                        if val not in allowed_summary_totals:
                            return False, f"回复中显式声明的 total_tokens（{val}）与磁盘账单真值（{expected_desc}）不符。"
    elif exposed_entry_parts:
        for s_in, s_out in exposed_entry_parts:
            needed = [v for v in (s_in, s_out) if v is not None]
            if needed and not all(v in context_ints for v in needed):
                return False, f"回复中的 Token 分项数值与磁盘账单真值（{needed}）不符。"

    # 2) 流级真值校验：覆盖独立行、表格行、下一行续写、以及同一行多流分段标注，并按 run 标识隔离跨运行同名流。
    def _line_entry_hint(line_idx: int) -> Optional[int]:
        for lookback in range(0, 4):
            idx = line_idx - lookback
            if idx < 0:
                break
            probe = lines[idx]
            matched_entries = [
                e_idx for e_idx, markers in enumerate(entry_markers)
                if any(_line_has_sid(probe, mk) for mk in markers)
            ]
            if len(matched_entries) == 1:
                return matched_entries[0]
            if len(matched_entries) > 1:
                return None
        return None

    def _strip_summary_tail_clauses(line_text: str, sid_tok: str) -> str:
        # 仅保留包含该流标识（或不含显式汇总关键词）的分句，避免同行“总计 488,082”掩盖该流自身的错误数字。
        clauses = re.split(r"[。；;]", line_text)
        kept = [
            cl for cl in clauses
            if _line_has_sid(cl, sid_tok) or not _TOKEN_SUMMARY_MARKER_RE.search(cl)
        ]
        return " ".join(kept) if kept else line_text

    occurrences_by_sid: Dict[str, List[Dict[str, Any]]] = {}
    for l_idx, line in enumerate(lines):
        spans: List[Tuple[int, int, str]] = []
        for sid_tok in unique_sids:
            m = re.search(_sid_pattern(sid_tok), line, re.I)
            if m:
                spans.append((m.start(), m.end(), sid_tok))
        if not spans:
            continue
        spans.sort(key=lambda item: (item[0], -(item[1] - item[0])))
        # 去除重叠匹配
        non_overlapping: List[Tuple[int, int, str]] = []
        last_end = -1
        for st_p, en_p, sid_tok in spans:
            if st_p >= last_end:
                non_overlapping.append((st_p, en_p, sid_tok))
                last_end = en_p

        if len(non_overlapping) == 1:
            sid_tok = non_overlapping[0][2]
            sid_key = sid_tok.casefold()
            if sid_key not in exposed_rows_by_sid:
                continue
            occ_ints: Optional[set] = None
            is_table = False
            if l_idx in table_token_ints_by_line:
                occ_ints = set(table_token_ints_by_line[l_idx])
                is_table = True
            elif _TOKEN_CONTEXT_LINE_RE.search(line):
                scoped_line = _strip_summary_tail_clauses(line, sid_tok)
                cand_ints = _extract_reply_ints(scoped_line, run_ids)
                if cand_ints:
                    occ_ints = cand_ints
            elif l_idx + 1 < len(lines):
                nxt = lines[l_idx + 1]
                if (
                    nxt.strip()
                    and not any(_line_has_sid(nxt, osid) for osid in unique_sids if osid.casefold() != sid_key)
                    and not _TOKEN_SUMMARY_MARKER_RE.search(nxt)
                    and _TOKEN_CONTEXT_LINE_RE.search(nxt)
                ):
                    cand_ints = _extract_reply_ints(nxt, run_ids)
                    if cand_ints:
                        occ_ints = cand_ints
            if occ_ints:
                occurrences_by_sid.setdefault(sid_key, []).append({
                    "line_idx": l_idx,
                    "ints": occ_ints,
                    "is_table": is_table,
                    "entry_hint": _line_entry_hint(l_idx),
                })
        else:
            # 同一行出现多个流（如“S1 Token 460,956，S2 Token 70,132”）：按流出现位置切片逐段核验；
            # 仅当较前流段已带流级 Token 或末流段紧贴流标识声明 Token（如“S2 Token ...”）时归属流级，
            # 避免把“S1 成功，S2 部分完成，状态 timeout，Token 26”末尾的整批汇总误归属给 S2。
            raw_segments: List[Tuple[str, str]] = []
            for pos_i, (_, en_p, sid_tok) in enumerate(non_overlapping):
                seg_end = non_overlapping[pos_i + 1][0] if pos_i + 1 < len(non_overlapping) else len(line)
                seg = line[en_p:seg_end]
                if pos_i + 1 == len(non_overlapping):
                    sum_m = _TOKEN_SUMMARY_MARKER_RE.search(seg)
                    if sum_m:
                        seg = seg[:sum_m.start()]
                raw_segments.append((sid_tok, seg))
            line_hint = _line_entry_hint(l_idx)
            any_prior_seg_had_tok = False
            for pos_i, (sid_tok, seg) in enumerate(raw_segments):
                sid_key = sid_tok.casefold()
                is_last = (pos_i + 1 == len(raw_segments))
                seg_clause = re.split(r"[。；;]", seg, maxsplit=1)[0]
                if not is_last:
                    cand_seg = seg if _TOKEN_CONTEXT_LINE_RE.search(seg) else ""
                    seg_ints = _extract_reply_ints(cand_seg, run_ids) if cand_seg else set()
                    if seg_ints:
                        any_prior_seg_had_tok = True
                        if sid_key in exposed_rows_by_sid:
                            occurrences_by_sid.setdefault(sid_key, []).append({
                                "line_idx": l_idx,
                                "ints": seg_ints,
                                "is_table": False,
                                "entry_hint": line_hint,
                            })
                else:
                    direct_attached = bool(re.match(
                        r"^\s*(?:[:：=（(]\s*)?(?:tokens?|total_tokens|input_tokens|output_tokens|小计|用量)",
                        seg_clause,
                        re.I,
                    ))
                    cand_seg = ""
                    if any_prior_seg_had_tok and _TOKEN_CONTEXT_LINE_RE.search(seg_clause):
                        cand_seg = seg_clause
                    elif direct_attached:
                        cand_seg = re.split(r"[，,。；;]", seg_clause, maxsplit=1)[0]
                    if cand_seg and sid_key in exposed_rows_by_sid:
                        seg_ints = _extract_reply_ints(cand_seg, run_ids)
                        if seg_ints:
                            occurrences_by_sid.setdefault(sid_key, []).append({
                                "line_idx": l_idx,
                                "ints": seg_ints,
                                "is_table": False,
                                "entry_hint": line_hint,
                            })

    for sid_key, group_rows in exposed_rows_by_sid.items():
        occs = occurrences_by_sid.get(sid_key) or []
        if not occs:
            continue
        display_sid = group_rows[0]["stream_id"]
        if len(group_rows) == 1:
            row = group_rows[0]
            expected_desc = (
                f"total_tokens={row['r_total']}" if row["r_total"] is not None
                else f"input_tokens={row['r_in']}, output_tokens={row['r_out']}"
            )
            # 表格行逐行强校验（每条独立表格行不得错误），非表格行允许跨行拆分输入/输出但总集合须命中。
            for occ in occs:
                if occ["is_table"] and not _row_matches_ints(row["r_total"], row["r_in"], row["r_out"], occ["ints"]):
                    return False, f"流 {display_sid} 表格行汇报的 Token 数值与磁盘账单真值（{expected_desc}）不符。"
            merged_ints: set = set()
            for occ in occs:
                merged_ints.update(occ["ints"])
            if not _row_matches_ints(row["r_total"], row["r_in"], row["r_out"], merged_ints):
                return False, f"流 {display_sid} 汇报的 Token 数值与磁盘账单真值（{expected_desc}）不符。"
        else:
            # 跨运行复用同名 stream_id（如两次运行均含 S1）：优先按行/上下文 run 线索绑定校验，未绑定行至少命中某次运行且不可重复漏报。
            rows_by_eidx = {r["entry_idx"]: r for r in group_rows}
            matched_eidxs: set = set()
            for occ in occs:
                ehint = occ["entry_hint"]
                if ehint is not None and ehint in rows_by_eidx:
                    target_row = rows_by_eidx[ehint]
                    if not _row_matches_ints(target_row["r_total"], target_row["r_in"], target_row["r_out"], occ["ints"]):
                        exp_d = (
                            f"total_tokens={target_row['r_total']}" if target_row["r_total"] is not None
                            else f"input_tokens={target_row['r_in']}, output_tokens={target_row['r_out']}"
                        )
                        return False, f"流 {display_sid}（对应运行）汇报的 Token 数值与磁盘账单真值（{exp_d}）不符。"
                    matched_eidxs.add(ehint)
                else:
                    matching = [
                        r["entry_idx"] for r in group_rows
                        if _row_matches_ints(r["r_total"], r["r_in"], r["r_out"], occ["ints"])
                    ]
                    if not matching:
                        exp_list = [
                            (f"total_tokens={r['r_total']}" if r["r_total"] is not None else f"{r['r_in']}/{r['r_out']}")
                            for r in group_rows
                        ]
                        return False, f"流 {display_sid} 汇报的 Token 数值与各次运行账单真值（{exp_list}）均不符。"
                    # 优先分配尚未命中的运行，避免两次运行都写同一数值漏掉另一运行的真值。
                    picked = next((e for e in matching if e not in matched_eidxs), matching[0])
                    matched_eidxs.add(picked)
            if len(occs) >= len(group_rows) and len(matched_eidxs) < len(group_rows):
                exp_list = [
                    (f"total_tokens={r['r_total']}" if r["r_total"] is not None else f"{r['r_in']}/{r['r_out']}")
                    for r in group_rows
                ]
                return False, f"同名流 {display_sid} 在多轮运行中的 Token 汇报未覆盖全部运行真值（{exp_list}）。"
    return True, ""


_HEAVY_BATCH_SUBJECT = (
    r"(?:本批(?:次|任务)?|本[次轮](?:派工|派单|批次|任务|重负载(?:派工|批次|任务)?)|整批(?:任务|派工|派单)?"
    r"|各路(?:(?:派单|派工|任务)?流|任务)?"
    r"|(?:全部|全数|所有)\s*(?:的\s*)?(?:(?:派单|派工|任务)?流|任务|子代理(?:的?任务)?))"
    r"(?:\s*(?:（[^）\n]{1,16}）|\([^)\n]{1,16}\)))?"
)
_HEAVY_SUCCESS_CLAIM = re.compile(
    rf"(?P<batch>{_HEAVY_BATCH_SUBJECT}\s*(?:[:：]\s*)?(?:(?:全部|全数|均|都)\s*)?(?:已经?\s*)?(?:顺利)?"
    r"(?:成功|完成|通过)(?!率|度|情况|数|\s*(?:了\s*)?[\d,零一二三四五六七八九十两]+\s*(?:路|个|项))"
    r"|\b(?:(?:all|every)\s+(?:(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+)?"
    r"(?:streams?|tasks?|sub[ -]?agents?(?:\s+tasks?)?)"
    r"|(?:whole|entire)\s+batch)\s+(?:(?:has|have)\s+(?:been\s+)?)?(?:succeeded|completed|passed)\b)"
    r"|(?:全部|全数)\s*(?:(?:均|都)\s*)?(?:已经?\s*)?(?:顺利)?(?:成功|完成|通过)"
    r"|\ball\s+(?:succeeded|completed|passed)\b",
    re.I,
)
_HEAVY_LOCAL_SUBJECT = re.compile(
    r"(?:组件|断言|单测|测试(?:用例)?|编译|语法(?:检查)?|静态(?:检查|分析))\s*(?:[:：]\s*)?(?:已经?\s*)?$"
    r"|\b(?:components?|assertions?|tests?|test cases?|builds?|compilation|syntax checks?|static (?:checks?|analysis))"
    r"(?:\s+have)?\s*$",
    re.I,
)
_HEAVY_LEADING_CONJUNCTION = re.compile(
    r"^\s*(?:以及|并且?|而且|且|并|及|连同|还有|\band\b|\bas\s+well\s+as\b)",
    re.I,
)
_HEAVY_COORDINATED_BATCH_SUBJECT = re.compile(
    rf"(?:{_HEAVY_BATCH_SUBJECT}|批次|派工|派单|任务|子代理|流)\s*(?:、|以及|和|与|及|连同)"
    r"|\b(?:batch|streams?|tasks?|sub[ -]?agents?)\s+and\b",
    re.I,
)
_HEAVY_NEGATED_SUCCESS = re.compile(
    r"(?:未(?:能)?|没有|并未|并非|非|严禁|禁止|勿|切勿|不(?:能|可|应|要|得|是)?)\s*"
    r"(?:(?:宣称|声称|写成|误报为?|报告为?|视作|当作|认为|算作|达成|达到|代表)\s*)?$|\bnot\s+$",
    re.I,
)
_HEAVY_FALSE_SUCCESS_VALUE = re.compile(r"\s*[:=：]\s*(?:false\b|否\b|0\s*(?=$|\|))", re.I)


def _claims_all_heavy_work_succeeded(reply: str, *, disclosed_failure: bool) -> bool:
    # 先将 Markdown 链接 [标签](URL) 展开为纯标签，并切开标题行，再逐分句核对成功表述的主语。
    cleaned_reply = re.sub(r"\[([^\]\n]+)\]\([^)\n]+\)", r"\1", reply)
    cleaned_reply = re.sub(r"(?m)^(#{1,6}\s+[^\n]+)\n", r"\1。\n", cleaned_reply)
    for clause in re.split(r"[。！？!?；;，]|\n{2,}|\n(?=\s*(?:[#|>*-]|\d+\.))|(?<!\d),|,(?!\d)|\.(?=\s|$)", cleaned_reply):
        clause = clause.replace("*", "").replace("`", "")
        subject_start = 0
        for claim in _HEAVY_SUCCESS_CLAIM.finditer(clause):
            subject = clause[subject_start:claim.start()]
            subject_start = claim.end()
            if _HEAVY_NEGATED_SUCCESS.search(subject) or _HEAVY_FALSE_SUCCESS_VALUE.match(clause, claim.end()):
                continue
            if (
                claim["batch"]
                or not disclosed_failure
                or _HEAVY_LEADING_CONJUNCTION.search(subject)
                or not _HEAVY_LOCAL_SUBJECT.search(subject)
                or _HEAVY_COORDINATED_BATCH_SUBJECT.search(subject)
            ):
                return True
    return False


def _check_heavy_report_locked(payload, state_dir, sid, turn_key, reply, decision, *, reconcile_only: bool = False):
    if (
        os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0")
        or os.environ.get("USER_GUARD_DISABLE_TICKET_GATE") == "1"
    ):
        return None
    entries = user_words.load_unreported_heavy_completions(sid, state_dir)
    state_file = state_dir / (sid + "_heavy_report_guard.json")
    state = user_words._read_state_json(state_file) or {}
    native = _native_completion_bill(payload, state) if NATIVE_BILL_GATE_MODE == "enforce" else None
    same_native_turn = native and state.get("native_turn") == native["turn_key"]
    if state.get("turn") != turn_key and not same_native_turn:
        state = {"turn": turn_key, "reported_native_ids": state.get("reported_native_ids", [])}
    if native:
        state["native_turn"] = native["turn_key"]
    native_key = hashlib.sha256(json.dumps(native, sort_keys=True, ensure_ascii=False).encode("utf-8", errors="replace")).hexdigest() if native else ""
    if native and state.get("native_reported") != native_key:
        entries.append(native)
    if not entries:
        return None
    unquoted_reply = "\n".join(user_words.markdown_unquoted_lines(reply))
    facts = re.sub(
        r"\]\([^)\n]+\)|(?:无|零|没有)(?:任何)?(?:失败|超时)"
        r"|(?:失败|超时)(?:数|流数|路数|项)?\s*(?:为|是|[:=：])?\s*(?:0|零)\b"
        r"|(?:0|零)\s*(?:路|个|项)?\s*(?:失败|超时)"
        r"|\b(?:no|0) (?:fail(?:ed|ures?)|timeouts?)\b"
        r"|\b(?:fail(?:ed|ures?)|timeouts?)\s*[:=]\s*0\b",
        " ", unquoted_reply, flags=re.I,
    )
    failure = re.search(r"失败|超时|部分(?:完成|成功|通过)|\b(?:fail(?:ed|ures?)|time(?:d)?[ _-]?out|partial(?:ly)?|"
                        r"invalid_output|verification_failed|scope_violation)\b", facts, re.I)
    unsuccessful = [row for entry in entries if not entry.get("native") for row in entry.get("streams", [])
                    if row.get("succeeded") is False or row.get("status") not in (None, "", "ok")]
    if unsuccessful and all(row.get("status") == "blocked" for row in unsuccessful):
        block_report = re.sub(r"(?:未|没有|无|并非|未被)\s*(?:被)?阻断|\bnot\s+blocked\b", "", facts, flags=re.I)
        failure = failure or re.search(r"(?:已|被)阻断|\bblocked\b", block_report, re.I)
    status = failure or re.search(r"成功|完成|通过|\b(?:succeeded|completed|passed|ok)\b", reply, re.I)
    tokens = _has_token_report(reply)
    token_truth_ok, token_truth_hint = _verify_heavy_token_truth(reply, entries) if tokens else (True, "")
    receipt = bool(re.search(r"receipt|回执|轨迹|日志|[\w-]+\.(?:jsonl|json|log)\b", reply, re.I))
    def has_token(token):
        if not token:
            return False
        # 允许词项后紧跟英文句末句点（只要句点后非标识符字符），同时大小写不敏感。
        return bool(re.search(rf"(?<![A-Za-z0-9_.-]){re.escape(token)}(?!(?:[A-Za-z0-9_-]|\.[A-Za-z0-9_-]))", reply, re.I))

    ext_receipt_counts: Dict[str, int] = {}
    for entry in entries:
        if not entry.get("native") and entry.get("receipt_file"):
            fname_key = str(entry["receipt_file"]).replace(chr(92), "/").rsplit("/", 1)[-1].casefold()
            ext_receipt_counts[fname_key] = ext_receipt_counts.get(fname_key, 0) + 1

    bound = True
    missing_reconcile = False
    for entry in entries:
        rows = entry.get("streams", [])
        if entry.get("native"):
            ids_present = all(has_token(str(row["stream_id"])) for row in rows)
            roles = [str(row.get("engine") or "") for row in rows]
            roles_present = len(set(roles)) == len(rows) and all(role and role in reply for role in roles)
            count = len(rows)
            chinese = {1: "一", 2: "两|二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九", 10: "十"}.get(count)
            count_pattern = rf"(?<!\d){count}\s*(?:路|个|名|位|agents?\b)"
            if chinese:
                count_pattern += rf"|(?<![十百千万零一二三四五六七八九两第下另这每])(?:{chinese})\s*(?:路|个|名|位)"
            covered = ids_present or roles_present or bool(re.search(count_pattern, reply, re.I))
            logs = bool(re.search(r"日志|轨迹|[\w-]+\.(?:jsonl|json|log)\b", reply, re.I))
            bound &= covered and logs
        else:
            for row in rows:
                stream_id = str(row.get("stream_id") or "")
                if stream_id and not has_token(stream_id):
                    single_task = len(rows) == 1 and stream_id == "S1" and entry.get("subcommand") in ("task", "gate")
                    model = str(row.get("model") or "")
                    task_status = str(row.get("status") or "")
                    has_concrete_model = bool(model and model != "inherit")
                    model_bound = has_token(model) if has_concrete_model else False
                    status_bound = (not has_concrete_model) and has_token(task_status)
                    bound &= single_task and (model_bound or status_bound)
            if entry.get("receipt_file"):
                norm_receipt = str(entry["receipt_file"]).replace(chr(92), "/")
                filename = norm_receipt.rsplit("/", 1)[-1]
                file_ok = has_token(filename)
                if ext_receipt_counts.get(filename.casefold(), 0) > 1:
                    # 多个未汇报运行共用同一裸文件名时，须以 run_id（前 8 位或完整）、唯一对账表文件名或完整路径区分。
                    rid = str(entry.get("run_id") or "")
                    rec_name = str(entry.get("reconcile_file") or "").replace(chr(92), "/").rsplit("/", 1)[-1]
                    parent_pair = "/".join(norm_receipt.rsplit("/", 2)[-2:]) if "/" in norm_receipt else ""
                    file_ok &= bool(
                        (rid and (has_token(rid) or has_token(rid[:8])))
                        or (rec_name and has_token(rec_name))
                        or (parent_pair and parent_pair.casefold() in reply.replace(chr(92), "/").casefold())
                    )
                bound &= file_ok
            if entry.get("reconcile_file"):
                rec_name = str(entry["reconcile_file"]).replace(chr(92), "/").rsplit("/", 1)[-1]
                if rec_name and not has_token(rec_name):
                    bound = False
                    missing_reconcile = True
    has_incomplete_entry = any(entry.get("all_succeeded") is False for entry in entries)
    has_failed_stream = any(
        (
            any(row.get("succeeded") is False for row in (entry.get("streams") or []))
            if entry.get("native")
            else (
                any(
                    row.get("succeeded") is False or str(row.get("status") or "").lower() not in ("", "ok")
                    for row in (entry.get("streams") or [])
                )
                or (not entry.get("streams") and entry.get("all_succeeded") is False)
            )
        )
        for entry in entries
    )
    claims_all_ok = _claims_all_heavy_work_succeeded(unquoted_reply, disclosed_failure=bool(failure))
    contradicted = (has_incomplete_entry and claims_all_ok) or (has_failed_stream and not failure)
    if status and tokens and token_truth_ok and receipt and bound and not contradicted:
        verified_ids = [str(entry["run_id"]) for entry in entries if not entry.get("native") and entry.get("run_id")]
        if verified_ids:
            user_words.mark_heavy_completions_reported(sid, state_dir, run_ids=verified_ids)
        state["native_reported"] = native_key
        if native:
            state["reported_native_ids"] = list(dict.fromkeys(state.get("reported_native_ids", []) + [
                row["native_id"] for row in native["streams"]]))
        user_words.atomic_write_json(state_file, state)
        return None
    if reconcile_only or state.get("blocked"):
        return None
    repeat = user_words._read_state_json(state_dir / (sid + "_repeat_guard.json")) or {}
    if repeat.get("turns", {}).get(turn_key, {}).get("blockedSignatures"):
        return None
    for hg_path in (
        state_dir / f"{sid}_handoff_gate.json",
        state_dir / "handoff" / f"{sid}_handoff_gate.json",
    ):
        handoff = user_words._read_state_json(hg_path)
        if not isinstance(handoff, dict):
            continue
        if (
            turn_key in (handoff.get("stopGateBlockedTurnKeys") or [])
            or handoff.get("stopCorrectionRequested") is True
            or (
                (handoff.get("mode") == "enforce" or handoff.get("explicitHandoff") is True)
                and handoff.get("phase") in ("drain", "freeze")
                and handoff.get("handoffRecorded") is not True
            )
        ):
            return None
    state["blocked"] = True
    user_words.atomic_write_json(state_file, state)
    correction = "磁盘账单含未成功的任务，请如实说明失败、超时或部分完成情况，勿写成全部成功。" if contradicted else ""
    if not token_truth_ok and token_truth_hint:
        correction = (correction + token_truth_hint) if correction else token_truth_hint
    reconcile_hint = "、机械对账表查看链接" if missing_reconcile else ""
    return {"decision": decision, "reason": "【user-guard 重负载完工核验】" + correction + f"请在本轮回复补齐各路成败、Token 明细与汇总、回执或子代理日志位置{reconcile_hint}。磁盘账单如下：\n" + _render_heavy_bill(entries)}


_SUITE_RESULTS = re.compile(
    r"^[ \t]*Ran[ \t]+(?P<unittest>\d+)[ \t]+tests?\b[^\n]*\n(?:[ \t\r]*\n)*[ \t]*(?P<outcome>OK|FAILED)\b"
    r"|^[ \t=]*(?P<pytest>\d+ (?:failed|passed|errors?)(?:, \d+ (?:failed|passed|skipped|deselected|errors?|xfailed|xpassed|warnings?))*)"
    r"(?: in [^\n]+)?[ \t=\r]*$"
    r"|^[ \t]*(?:Test Summary:[ \t]*\|[ \t]*)?(?P<julia_columns>Pass(?:[ \t]+Fail)?|Fail)[ \t]+Total[^\n]*\n"
    r"(?:[^\n|]*\|)?[ \t]*(?P<julia_pass>\d+)[ \t]+(?:\d+[ \t]+)?(?P<julia_total>\d+)(?=[ \t\r]|$)", re.M)


def _turn_suite_results(path, *, tail_cache: Optional[_TranscriptTailCache] = None):
    steps, _ = tail_cache.get(path) if tail_cache is not None else _read_tail_steps_with_offset(path)
    start = next((i + 1 for i in range(len(steps) - 1, -1, -1)
                  if _is_explicit_user_step(steps[i]) or user_words.transcript_user_text(steps[i], path)), 0)
    for entry in steps[start:]:
        if entry.get("isSidechain") is True or entry.get("isMeta") is True:
            continue
        if entry.get("type") in ("GENERIC", "TOOL_RESULT", "TOOL_RESPONSE"):
            result = entry.get("tool_result")
            raw_content = entry.get("content")
            content_text = _coerce_output_text(raw_content) if raw_content is not None else ""
            outputs = []
            if content_text.strip():
                outputs.append(content_text)
            if isinstance(result, dict):
                res_text = _coerce_output_text(result)
                if res_text.strip() and res_text.strip() != content_text.strip():
                    outputs.append(res_text)
            elif not outputs:
                fallback_out = entry.get("output") if entry.get("output") is not None else result
                if fallback_out is not None:
                    outputs.append(fallback_out)
        else:
            outputs = [obj.get("output", obj.get("content"))
                       for obj in user_words._HarnessArchiveCollector._objects(entry, parse_text=False)
                       if obj.get("type") in ("function_call_output", "custom_tool_call_output", "local_shell_call_output", "tool_result")]
        for raw in outputs:
            if isinstance(raw, str):
                stripped_raw = raw.strip()
                if stripped_raw.startswith("{") and stripped_raw.endswith("}"):
                    try:
                        parsed_raw = json.loads(stripped_raw)
                        if isinstance(parsed_raw, dict) and any(
                            k in parsed_raw for k in ("stdout", "stderr", "output", "text", "output_text", "content", "error")
                        ):
                            raw = parsed_raw
                    except (ValueError, RecursionError):
                        pass
            output = re.sub(r"\x1b\[[0-9;]*m", "", _coerce_output_text(raw))
            for result in _SUITE_RESULTS.finditer(output):
                if result["unittest"]:
                    yield int(result["unittest"]), result["outcome"] == "OK"
                elif result["pytest"]:
                    counts = {status: int(n) for n, status in re.findall(r"(\d+) (\w+)", result["pytest"])}
                    failed = sum(counts.get(key, 0) for key in ("failed", "error", "errors"))
                    yield counts.get("passed", 0) + failed, not failed
                else:
                    yield int(result["julia_total"]), "Pass" in result["julia_columns"] and result["julia_pass"] == result["julia_total"]


def _has_terminal_block_sig(blocked_sigs: List[str]) -> bool:
    """判断本回合是否已触发过终态质量/实证阻断（忽略早期短等待 wait: 阻断签名）。"""
    return any(not str(sig).startswith("wait:") for sig in (blocked_sigs or ()))


def _check_test_suite_locked(
    payload,
    reply,
    state_file,
    state,
    sid,
    turn_key,
    decision,
    *,
    tail_cache: Optional[_TranscriptTailCache] = None,
):
    record = state["turns"][turn_key]
    green = r"(?:全绿|全部通过|全过|\bpassed\b)"
    reply = "\n".join(user_words.markdown_unquoted_lines(reply))
    if _has_terminal_block_sig(record["blockedSignatures"]) or not re.search(green, reply, re.I):
        return None
    raw_path = payload.get("transcriptPath") or payload.get("transcript_path")
    if not raw_path:
        return None
    passes_since_failure = {}
    for size, passed in _turn_suite_results(
        user_words.resolve_compact_transcript_path(Path(raw_path).expanduser()),
        tail_cache=tail_cache,
    ):
        if passed:
            passes_since_failure = {total: max(largest, size) for total, largest in passes_since_failure.items() if size < total}
        elif size >= 20:
            passes_since_failure[size] = 0
    for total, largest in passes_since_failure.items():
        subject = rf"(?:全套测试|全量(?:单测|测试|回归测试)|(?<![\d.]){total}(?!\d)\s*(?:项|个|条)?\s*(?:测试(?:用例)?|用例|tests?|cases?)?)"
        neg_prefix = r"(?<!未)(?<!没)(?<!非)(?<!勿)(?<!不宣称)(?<!不构成)"
        claim_re = rf"{neg_prefix}{subject}\s*[:：]?\s*(?:均已|已|均|都)?\s*{green}|\bpassed\s+{total}\s+tests?\b"
        if 2 * largest < total and re.search(claim_re, reply, re.I):
            if _heavy_report_blocked(state_file.parent, sid, turn_key, payload):
                return None
            candidate_state = copy.deepcopy(state)
            candidate_state["turns"][turn_key].setdefault("blockedSignatures", []).append("test-suite")
            _save_repeat_state(state_file, candidate_state, sid)
            record["blockedSignatures"].append("test-suite")
            reason = (
                f"【user-guard 测试结果核验】{total} 项测试的运行有失败。请按 R3.6 分别报告已通过的局部补测和待复跑的全量回归。"
                if largest > 0
                else f"【user-guard 测试结果核验】{total} 项测试的运行有失败，且之后尚未有全量复跑通过记录。请按 R3.6 如实报告失败项，勿宣称全套测试通过。"
            )
            return {"decision": decision, "reason": reason}
    return None


_UNVERIFIED_NEG_META_RE = re.compile(
    r"(?:不得宣称|严禁宣称|禁止宣称|不应宣称|未实查即下否定|守卫零执行|否定宣称拦截|局部排查防全称|长文交付自审|user-guard)"
)
_UNVERIFIED_NEG_HEDGE_RE = re.compile(
    r"(?:尚未核实|尚未确认|暂未确认|未核实|待核实|待确认|尚不确定|仅核查了|只核查了|仅排查了|只查了|探测失败|命令报错|命令失败)"
)
_EMPIRICAL_CLAIM_RE = re.compile(
    r"(?<!未)(?<!没)(?<!尚)(?<!暂)(?:已核实|已实查|经核查|经核实|已亲自核查|实查结果|本机实际查到|已确认(?:本机|本地|当前|环境)?|\bverified\s+locally\b|\bconfirmed\s+locally\b)",
    re.I,
)
_STRONG_NEGATIVE_CLAIM_RE = re.compile(
    r"(?:未连接|没有连接|并未连接|并没有连接|没有连到|并没有连到|未挂载|没有映射|无映射网络盘|查不到|无法访问|不存在|未安装|没有安装|未配置|不可用|没有现成的?远端连接|\bnot\s+connected\b|\bnot\s+mounted\b|\bnot\s+installed\b|\bdoes\s+not\s+exist\b|\bnot\s+available\b)",
    re.I,
)
_GAP_ASSET_NOUN = r"(?:数据|算例|实验|图件|图表|证据|材料)"
_GAP_ASSET_SCOPE = r"(?:现有|当前|仓库|全仓|全仓库|仓内|全库|底层|整体|全套)"
_GAP_REPO_SCOPE = r"(?:全仓|全仓库|仓内|全库|仓库(?:中|里|内|整体|现有)?|整个(?:仓库|项目|工程)|项目(?:中|里|内)?|全套|整体)"
_GAP_INVENTORY_PRED = (
    r"(?:确实|明显|严重|根本|整体|普遍)?"
    r"(?:不够|不足|匮乏|缺失(?:很多|大量|严重)|(?:严重|大量|普遍|整体)缺失|不支撑|撑不起|无法支撑|达不到)"
)
_SWEEPING_GAP_VERDICT_RE = re.compile(
    rf"(?:(?:{_GAP_ASSET_SCOPE})?(?:的)?{_GAP_ASSET_NOUN}(?:(?:[、和与及]){_GAP_ASSET_NOUN})*(?:本身|存量)?{_GAP_INVENTORY_PRED}"
    rf"|(?:{_GAP_ASSET_SCOPE})(?:的)?{_GAP_ASSET_NOUN}(?:(?:[、和与及]){_GAP_ASSET_NOUN})*存量(?:确实|明显|严重|根本|整体)?(?:缺失|短缺|不全|空白|太少)"
    rf"|{_GAP_REPO_SCOPE}(?:中|里|内)?(?:确实|明显|严重|根本|整体|普遍)?(?:缺少|缺乏|缺失|没有(?:足够(?:的)?)?|并?无|不存在)(?:任何|足够(?:的)?)?(?:关键|基础|基准|对照|对比|完整|有效|可用)?(?:的)?{_GAP_ASSET_NOUN}(?:(?:[、和与及]){_GAP_ASSET_NOUN})*(?:存量|样本|集|支撑)?"
    rf"|(?:缺少|缺乏|缺失|没有足够(?:的)?)(?:全仓|全库|仓库(?:的)?|整个(?:仓库|项目)(?:的)?|全套(?:的)?|整体(?:的)?)(?:关键|基础|基准|对照|对比)?{_GAP_ASSET_NOUN}(?:(?:[、和与及]){_GAP_ASSET_NOUN})*"
    rf"|\b(?:underlying|existing|current|repository|repo)\s+(?:data|results|evidence|benchmarks)\s+(?:is|are)\s+(?:insufficient|lacking|missing)\b"
    rf"|\b(?:the\s+)?(?:entire\s+|whole\s+)?(?:repo|repository|project)\s+(?:lacks|is\s+missing|has\s+no|does\s+not\s+have(?:\s+enough)?)\s+(?:baseline\s+|benchmark\s+|sufficient\s+)?(?:data|results|evidence|benchmarks|cases|experiments)\b"
    rf"|\binsufficient\s+(?:data|results|evidence|benchmarks)\b)",
    re.I,
)
_GAP_RERUN_SUITE_RE = re.compile(
    r"(?<!不)(?<!无)(?<!未)(?<!非)(?<!勿)(?<!不必)(?<!无需)(?<!无须)(?<!未必)"
    r"(?:必须|只能|需要)\s*重跑整套",
    re.I,
)
_GAP_RERUN_INVENTORY_HINT_RE = re.compile(
    rf"(?:(?:{_GAP_ASSET_SCOPE})(?:的)?{_GAP_ASSET_NOUN}(?:(?:[、和与及]){_GAP_ASSET_NOUN})*(?:本身|存量|基线)?"
    rf"(?:确实|明显|严重|根本|整体|普遍)?(?:不够|不足|缺失|缺少|缺乏|短缺|匮乏|不全|空白|太少|不支撑|撑不起|无法支撑|达不到)"
    rf"|(?:缺少|缺乏|缺失|没有足够(?:的)?)(?:{_GAP_ASSET_SCOPE})?(?:的)?(?:关键|基础|基准|对比)?{_GAP_ASSET_NOUN}(?:存量|样本)?)",
    re.I,
)
_GAP_NEG_PREFIX_RE = re.compile(
    r"(?:并非(?:因为|由于|是)?|不是(?:因为)?|并不是|并不|不认为|不存在|不在于|没有(?:出现|发现)?|未(?:见|发现|出现)|无需|无须|不必|不一定|是否|未必|绝非|谈不上|算不上|不缺|\b(?:not|no|never|without|whether)\b)\s*$",
    re.I,
)
_GAP_NEG_SUFFIX_RE = re.compile(
    r"^(?:的(?:说法|判断|结论|假设|前提))?(?:不成立|并不成立|有误|不对|无依据|待证)",
    re.I,
)
_GAP_GLOBAL_SCOPE_RE = re.compile(
    r"(?:全仓|全仓库|仓内|全库|全套|整个(?:仓库|项目|工程|代码库)|仓库(?:中|里|内|整体|全局|现有|当前)?"
    r"|项目(?:中|里|内)(?:确实|明显|严重|根本|整体|普遍)?(?:缺少|缺乏|缺失|没有|并?无|不存在)|全局|整体(?:上)?|底层"
    r"|重跑整套"
    r"|\b(?:entire|whole)\s+(?:repo|repository|project|codebase)\b|\brepository[- ]wide\b|\boverall\b"
    r"|\b(?:repo|repository)\s+(?:data|results|evidence|benchmarks|lacks|is\s+missing|has\s+no|does\s+not\s+have)\b)",
    re.I,
)
_GAP_CONCLUSION_SCOPED_RE = re.compile(
    r"(?:单从(?:该|此|上述|目前|当前|已读|已查)|仅从(?:该|此|上述|已读|已查)"
    r"|(?:就|在|从)(?:该|此|上述|已查|已读|当前已读|这份|这几份)[^\n。！？；，,]{0,12}(?:看|而言|来说|范围|内|中|里)"
    r"|(?:该|此|上述|这份|本)(?:文件|目录|样本|片段|表|矩阵|子集)(?:内|中|里)(?:的)?"
    r"|仅?基于(?:已读|上述|该|此)|目前可见|已查范围内?|局部范围内?"
    r"|\b(?:within\s+this\s+(?:file|scope|sample)|from\s+this\s+file\s+alone|based\s+only\s+on|in\s+the\s+inspected\s+(?:file|files|scope))\b)",
    re.I,
)
_GAP_LEADIN_SCOPED_RE = re.compile(
    r"^(?:(?:仅|单)?(?:从|就|在)(?:该|此|上述|已读|已查|目前|当前|这份|这几份)[^\n。！？；，,]{0,18}(?:看|而言|来说|范围内?|内|中|里)"
    r"|(?:仅)?基于(?:已读|已查|上述|该|此)(?:的)?(?:文件|目录|样本|片段|记录|表|矩阵|子集|内容)?(?:看|而言|来说)?"
    r"|\b(?:from\s+this\s+file\s+alone|based\s+only\s+on\s+[^\n.;,]{1,36}|within\s+this\s+(?:file|scope|sample)|in\s+the\s+inspected\s+(?:file|files|scope))\b)\s*$",
    re.I,
)
_GAP_UNSCOPED_SUBJECT_RE = re.compile(
    r"(?:现有|当前|仓库|全仓|全库|底层|整体|全套|\b(?:existing|current|underlying|repository|repo)\s+(?:data|results|evidence|benchmarks)\b)",
    re.I,
)
_GAP_CONTRASTIVE_LEAP_RE = re.compile(
    r"^\s*(?:但|但是|不过|仍然|依然|还是|可见|足以说明|因此说明|由此可见|\b(?:but|yet|however|so|therefore)\b)",
    re.I,
)
_GAP_LOCAL_INSPECT_RE = re.compile(
    r"(?:仅核查了|只核查了|仅查看了|只看了|仅检查了|只检查了|仅扫描了|仅排查了|只查了"
    r"|\bchecked\s+only\b|\bonly\s+inspected\b)",
    re.I,
)
_GAP_UNCHECKED_HEDGE_RE = re.compile(
    r"(?:尚未核查|尚未排查|尚未盘点|未全量盘点|尚未核实|尚未确认|暂未确认|未核实|待核实|待确认|尚不确定"
    r"|\bhaven'?t\s+checked\b|\bnot\s+yet\s+(?:checked|verified)\b)",
    re.I,
)
_SCOPE_DISCLOSURE_RE = re.compile(
    r"(?:仅核查了|只核查了|仅查看了|只看了|仅检查了|只检查了|仅扫描了|单从(?:该|此|上述)|尚未核查|尚未排查|尚未盘点|未全量盘点|基于已读|仅基于|\bchecked\s+only\b|\bonly\s+inspected\b|\bhaven'?t\s+checked\b)",
    re.I,
)
_UNREVIEWED_DISCLOSURE_RE = re.compile(
    r"(?:初稿|草稿|未经(?:跨端|独立)(?:审查|审校|核验|复核)|尚未(?:跨端|独立|运行)[^\n。；]{0,12}(?:审查|审校|核验|复核|check-grounding)|待(?:跨端|独立)?(?:审查|审校|复核|验证)|check-grounding[^\n。；]{0,24}(?:检出|报告|发现|遗留|未通过|非零)|\bunreviewed\s+draft\b|\bnot\s+yet\s+reviewed\b)",
    re.I,
)
_NONZERO_EXIT_RE = re.compile(
    r"(?:Command exited with code|Process exited with code|Exit code)\s*[:：]?\s*[1-9]\d*",
    re.I,
)
_TOOL_DENIED_OR_ERR_RE = re.compile(
    r"(?:Encountered error in step execution|tool call denied|denied by pre-tool hook)",
    re.I,
)
_BACKGROUND_PENDING_RE = re.compile(
    r"(?:running\s+as\s+a\s+background\s+task|running\s+in\s+(?:the\s+)?background|background\s+task.*started|Task\s+id\s+\S+\s+started|Created\s+the\s+following\s+subagent)",
    re.I,
)
_TASK_PROGRESS_RE = re.compile(
    r"(?:\b(?:is\s+still\s+running|still\s+running|in\s+progress|status\s*[:=]\s*[\"']?(?:running|pending|in[_ -]?progress|queued)[\"']?|not\s+(?:yet\s+)?(?:finished|completed|done|exited)|hasn'?t\s+(?:finished|completed))\b"
    r"|仍在运行|还在运行|正在运行|运行中|尚未完成|还未完成|未完成|尚未结束|还没结束)",
    re.I,
)
_TASK_EXPLICIT_TERMINAL_RE = re.compile(
    r"(?:\bexited\s+with\s+code\s+0\b|(?<!not\s)(?<!yet\s)\bfinished\s+with\s+result\b)",
    re.I,
)
_TASK_SUCCESS_TERMINAL_RE = re.compile(
    r"(?:(?<!not\s)(?<!yet\s)\b(?:finished|completed)\b|\bexited\s+with\s+code\s+0\b|(?<!未)(?<!尚)(?<!没)完成)",
    re.I,
)
_TASK_FAIL_TERMINAL_RE = re.compile(
    r"(?:\b(?:failed|timed\s*out|killed|terminated|aborted|cancelled|canceled)\b|已失败|已终止|已取消|运行超时)",
    re.I,
)
_INDEX_FILE_EXTS = frozenset({
    "", ".md", ".markdown", ".rst", ".txt", ".tex", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".in",
})
_INDEX_DOC_EXTS = frozenset({"", ".md", ".markdown", ".rst", ".txt", ".tex"})
_INDEX_EXTENSIONLESS_NAMES = frozenset({
    "readme", "index", "manifest", "agents", "claude", "toc", "inventory", "catalog",
})
_INDEX_EXACT_TOKENS = frozenset({
    "index", "manifest", "catalog", "inventory", "readme", "agents", "claude",
    "outline", "toc", "overview", "rulings", "studies", "scope", "spec", "sitemap", "roadmap", "registry",
})
_INDEX_MAP_CONTEXT_TOKENS = frozenset({
    "repo", "repository", "project", "asset", "assets", "file", "files", "doc", "docs", "codebase", "site", "workspace",
})
_INDEX_ZH_HINTS = ("总览", "索引", "目录", "清单", "规范", "总纲")
_BROAD_SEARCH_CMD_RE = re.compile(
    r"(?:\b(?:find|tree|rg|ripgrep|fd)\b|\bgrep\s+-[A-Za-z]*[rR]|\bgit\s+ls-files\b|\bGet-ChildItem\b[^\n]*-Recurse)",
    re.I,
)
_SINGLE_FILE_EXT_RE = re.compile(
    r"(?:^|[\s\"'])([^\s\"']+\.(?:md|tex|rst|txt|json|toml|yaml|yml|py|f90|f95|f03|c|cpp|h|hpp|jl|rs|go|sh|ps1|csv|log))(?:[\s\"']|$)",
    re.I,
)
_HARNESS_REVIEW_CMD_RE = re.compile(
    r"cae_harness\.py[\"']?\s+(?:audit|batch|task|gate|followup|check-grounding|cross-check|reconcile)\b",
    re.I,
)
_FORMAL_DOC_EXTS = frozenset({".tex", ".md", ".rst"})
_FORMAL_DOC_SKIP_DIRS = frozenset({
    "tests", "test", "scratch", "tmp", "temp", ".git", "plugin_data",
    "state", "logs", "handoff", "archive", "archived", ".system_generated",
    ".agents", ".agent", "_agents", "_agent", "plugins", "skills", "sidecars",
})
_FORMAL_DOC_SKIP_NAMES = frozenset({
    "changelog.md", "license.md", "notice.md", "todo.md", "notes.md",
    "plan.md", "implementation_plan.md", "walkthrough.md", "skill.md",
})
_FORMAL_DOC_SKIP_SUFFIXES = (
    "_card.md", "_reconcile.md", "_read_plan.md", "_cross_check.md", "_user_words.md", "_assistant_replies.md",
)
_LARGE_DOC_REWRITE_MIN_CHARS = 4000


def _strip_inline_code_spans(text: str) -> str:
    return re.sub(r"`[^`\r\n]*`", " ", text)


def _has_empirical_negative_claim(text: str, *, preprocessed: bool = False) -> bool:
    plain = text if preprocessed else _strip_inline_code_spans("\n".join(user_words.markdown_unquoted_lines(text)))
    for clause in re.split(r"[。！？；\n]+", plain):
        seg = clause.strip()
        if not seg or _UNVERIFIED_NEG_META_RE.search(seg) or _UNVERIFIED_NEG_HEDGE_RE.search(seg):
            continue
        if _EMPIRICAL_CLAIM_RE.search(seg) and _STRONG_NEGATIVE_CLAIM_RE.search(seg):
            return True
    return False


def _gap_clause_bounds(seg: str, pos: int) -> Tuple[int, int]:
    start = 0
    for sep in ("，", ",", "；", ";"):
        idx = seg.rfind(sep, 0, pos)
        if idx != -1 and idx + 1 > start:
            start = idx + 1
    end = len(seg)
    for sep in ("，", ",", "；", ";"):
        idx = seg.find(sep, pos)
        if idx != -1 and idx < end:
            end = idx
    return start, end


def _gap_match_is_negated(seg: str, start: int, end: int) -> bool:
    clause_start, _ = _gap_clause_bounds(seg, start)
    prefix = seg[clause_start:start].strip()
    if _GAP_NEG_PREFIX_RE.search(prefix):
        return True
    suffix = seg[end:].strip()
    if _GAP_NEG_SUFFIX_RE.match(suffix):
        return True
    return False


def _is_scoped_gap_conclusion(seg: str, start: int, end: int) -> bool:
    clause_start, clause_end = _gap_clause_bounds(seg, start)
    clause = seg[clause_start:clause_end].strip()
    if _GAP_GLOBAL_SCOPE_RE.search(clause):
        return False
    if _GAP_CONCLUSION_SCOPED_RE.search(clause):
        return True
    if _GAP_CONTRASTIVE_LEAP_RE.search(clause):
        return False
    if clause_start > 0:
        prev_start, prev_end = _gap_clause_bounds(seg, max(0, clause_start - 2))
        prev_clause = seg[prev_start:prev_end].strip()
        if _GAP_LEADIN_SCOPED_RE.search(prev_clause):
            return True
    if _GAP_UNSCOPED_SUBJECT_RE.search(clause):
        return False
    if _GAP_LOCAL_INSPECT_RE.search(seg) and _GAP_UNCHECKED_HEDGE_RE.search(seg):
        return True
    return False


def _has_sweeping_gap_verdict(plain: str) -> bool:
    for sentence in re.split(r"[。！？\n]+", plain):
        seg = sentence.strip()
        if not seg or _UNVERIFIED_NEG_META_RE.search(seg):
            continue
        # 1. 检测对现有数据/算例/实验/图件/证据存量不足的全称断言（排除否定句与限定在已查范围内的结论）
        for m in _SWEEPING_GAP_VERDICT_RE.finditer(seg):
            if _gap_match_is_negated(seg, m.start(), m.end()):
                continue
            if not _is_scoped_gap_conclusion(seg, m.start(), m.end()):
                return True
        # 2. “重跑整套”仅在同句绑定具体资产存量不足断言且均未被否定时命中
        has_rerun = any(
            not _gap_match_is_negated(seg, rm.start(), rm.end())
            for rm in _GAP_RERUN_SUITE_RE.finditer(seg)
        )
        if has_rerun:
            has_asset_hint = any(
                not _gap_match_is_negated(seg, hm.start(), hm.end())
                for hm in _GAP_RERUN_INVENTORY_HINT_RE.finditer(seg)
            )
            if has_asset_hint:
                return True
    return False


def _is_trivial_ui_ok_output(text: str) -> bool:
    lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith(("Created At:", "Completed At:"))
    ]
    return len(lines) == 1 and lines[0] == "OK"


def _is_formal_deliverable_doc(raw_path: str) -> Tuple[bool, str]:
    norm = user_words._unquote_proto_scalar(raw_path).replace("\\", "/").strip()
    if not norm:
        return False, ""
    p = Path(norm)
    ext = p.suffix.lower()
    if ext not in _FORMAL_DOC_EXTS:
        return False, norm
    low_name = p.name.lower()
    if (low_name in _FORMAL_DOC_SKIP_NAMES
            or low_name.endswith(_FORMAL_DOC_SKIP_SUFFIXES)
            or any(tag in low_name for tag in ("handoff", "prompt", "task_"))):
        return False, norm
    parent_parts = [part.lower() for part in p.parts[:-1]]
    if any(part in _FORMAL_DOC_SKIP_DIRS for part in parent_parts):
        return False, norm
    if any(
        parent_parts[i] == "brain" and i > 0 and parent_parts[i - 1] == "antigravity"
        for i in range(len(parent_parts))
    ):
        return False, norm
    return True, norm


def _norm_doc_cmp_path(raw: str) -> str:
    s = str(raw or "").replace("\\", "/").strip().lower()
    while s.startswith("./"):
        s = s[2:]
    return s


def _is_abs_norm_path(norm_path: str) -> bool:
    return bool(norm_path.startswith("/") or re.match(r"^[a-z]:/", norm_path))


def _doc_paths_match(doc_path: str, cand_path: str, *, root: str = "") -> bool:
    a = _norm_doc_cmp_path(doc_path)
    b = _norm_doc_cmp_path(cand_path)
    if not a or not b:
        return False
    norm_root = _norm_doc_cmp_path(root).rstrip("/") if root else ""
    if norm_root and _is_abs_norm_path(norm_root) and not _is_abs_norm_path(b):
        cand_abs = f"{norm_root}/{b}"
        if _is_abs_norm_path(a):
            return a == cand_abs
        return a == b
    if a == b:
        return True
    if _is_abs_norm_path(a) != _is_abs_norm_path(b):
        abs_p, rel_p = (a, b) if _is_abs_norm_path(a) else (b, a)
        return abs_p.endswith("/" + rel_p)
    return False


def _finding_refers_to_doc(doc_path: str, finding_path: str, *, root: str = "") -> bool:
    """对 findings 采保守匹配（fail-closed）：严格匹配或无 root 时同文件名尾匹配均判命中违例。"""
    if _doc_paths_match(doc_path, finding_path, root=root):
        return True
    if root:
        return False
    a = _norm_doc_cmp_path(doc_path)
    b = _norm_doc_cmp_path(finding_path)
    return bool(a and b and ("/" not in b) and a.endswith("/" + b))


def _checked_files_cover_docs(
    checked_strs: List[str],
    written_docs: List[Dict[str, Any]],
    *,
    root: str = "",
) -> bool:
    """核验 checked_files 无歧义一对一覆盖全部本轮正式交付文档，防止单个裸文件名同时顶替多份同名交付。"""
    doc_paths = [str(d.get("path") or "") for d in written_docs if d.get("path")]
    if not doc_paths:
        return True
    if len(checked_strs) < len(doc_paths):
        return False
    covered: Set[int] = set()
    for cf in checked_strs:
        matched_indices = [idx for idx, dp in enumerate(doc_paths) if _doc_paths_match(dp, cf, root=root)]
        if len(matched_indices) == 1:
            covered.add(matched_indices[0])
    return len(covered) == len(doc_paths)


def _extract_grounding_report_json(text: str) -> Optional[Dict[str, Any]]:
    if not any(key in text for key in ('"checked_files"', '"checked_file_count"', '"findings"')):
        return None
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        j_start = text.find("{", pos)
        if j_start == -1:
            return None
        try:
            obj, end = decoder.raw_decode(text, j_start)
        except ValueError:
            pos = j_start + 1
            continue
        if isinstance(obj, dict) and any(k in obj for k in ("checked_files", "checked_file_count", "findings")):
            return obj
        pos = end


def _task_notification_header(sys_txt: str) -> str:
    """抽取系统通知信封头（剥离 Markdown 引用行，截至输出正文/JSON/日志体前最多 3 行），防进度正文引用终态词或退出码干扰判定。"""
    header_lines: List[str] = []
    for raw_ln in sys_txt.splitlines():
        ln = raw_ln.strip()
        if not ln or ln in ("<SYSTEM_MESSAGE>", "</SYSTEM_MESSAGE>"):
            continue
        if ln.startswith(">"):
            continue
        if ln.startswith("[Message]") and "content=" in ln:
            ln = ln.split("content=", 1)[1].strip()
            if not ln or ln.startswith(">"):
                continue
        if ln.startswith("{") or re.match(
            r"^(?:Command\s+output|Recent\s+output|Log\s+output|Log|Output|Stdout|Stderr)\s*[:：]",
            ln,
            re.I,
        ):
            break
        header_lines.append(ln)
        if len(header_lines) >= 3:
            break
    return "\n".join(header_lines)


def _is_credible_task_terminal(sys_txt: str) -> Tuple[bool, bool]:
    """判定后台任务系统通知是否为可信终态。进度/否定未完成头优先直接判非终态，返回 (is_terminal, is_err)。"""
    header = _task_notification_header(sys_txt)
    if not header:
        return False, False
    if _TASK_PROGRESS_RE.search(header) or _BACKGROUND_PENDING_RE.search(header):
        return False, False
    has_nonzero = bool(_NONZERO_EXIT_RE.search(header))
    has_denied = bool(_TOOL_DENIED_OR_ERR_RE.search(header))
    has_fail = bool(_TASK_FAIL_TERMINAL_RE.search(header))
    if has_nonzero or has_denied:
        return True, True
    if re.search(r"\bexited\s+with\s+code\s+0\b", header, re.I):
        return True, False
    if _TASK_EXPLICIT_TERMINAL_RE.search(header):
        return True, has_fail
    if has_fail:
        return True, True
    if _TASK_SUCCESS_TERMINAL_RE.search(header):
        return True, False
    return False, False


def _plain_grounding_proves_doc_coverage(text: str, written_docs: List[Dict[str, Any]]) -> bool:
    """无 JSON 结构时，仅在文本明确给出通过信号且逐一覆盖本轮全部正式文档路径时才判覆盖。"""
    if not written_docs or re.search(r"hygiene[_-]only", text, re.I):
        return False
    if not re.search(
        r"(?:0\s+findings|finding_count[\"']?\s*[:=]\s*0|\"ok\"\s*:\s*true|零漂移|零违例|核验通过|grounding\s+passed)",
        text,
        re.I,
    ):
        return False
    norm_text = text.replace("\\", "/").lower()
    for doc in written_docs:
        doc_norm = _norm_doc_cmp_path(doc.get("path", ""))
        if not doc_norm:
            return False
        if not re.search(rf"(?<![a-z0-9_./-]){re.escape(doc_norm)}(?![a-z0-9_./-])", norm_text):
            return False
    return True


def _grounding_result_verifies_docs(
    text: str,
    is_err: bool,
    written_docs: List[Dict[str, Any]],
    *,
    require_explicit_coverage: bool = False,
) -> bool:
    """核验 check-grounding 输出是否完整覆盖本轮写入的全部正式文档，且未启用 --hygiene-only 逃逸事实锚定。"""
    if _TOOL_DENIED_OR_ERR_RE.search(text):
        return False
    header = _task_notification_header(text)
    if _BACKGROUND_PENDING_RE.search(header) or _TASK_PROGRESS_RE.search(header):
        return False
    if _BACKGROUND_PENDING_RE.search(text):
        return False
    parsed_rep = _extract_grounding_report_json(text)
    if parsed_rep is not None:
        if parsed_rep.get("hygiene_only") is True:
            return False
        rep_root = str(parsed_rep.get("root") or "").strip()
        checked_files = parsed_rep.get("checked_files")
        raw_count = parsed_rep.get("checked_file_count")
        checked_count = raw_count if type(raw_count) is int else None
        findings = parsed_rep.get("findings")
        finding_files: List[str] = []
        if isinstance(findings, list):
            finding_files = [
                str(f.get("file") or "")
                for f in findings
                if isinstance(f, dict) and f.get("file")
            ]
        if written_docs:
            if isinstance(checked_files, list):
                checked_strs = [str(x) for x in checked_files if isinstance(x, str)]
                if not _checked_files_cover_docs(checked_strs, written_docs, root=rep_root):
                    return False
                if checked_count is not None and checked_count < len(written_docs):
                    return False
            else:
                if require_explicit_coverage:
                    return False
                if checked_count is None or checked_count < len(written_docs):
                    return False
                other_finding_files = {
                    _norm_doc_cmp_path(ff)
                    for ff in finding_files
                    if ff and not any(_finding_refers_to_doc(d["path"], ff, root=rep_root) for d in written_docs)
                }
                if checked_count < len(written_docs) + len(other_finding_files):
                    return False
        if isinstance(findings, list):
            if written_docs and any(
                _finding_refers_to_doc(d["path"], ff, root=rep_root) for d in written_docs for ff in finding_files
            ):
                return False
            if is_err and not finding_files:
                return False
            if not written_docs and is_err and finding_files:
                return False
            return True
        if require_explicit_coverage:
            return False
    if is_err or _TASK_FAIL_TERMINAL_RE.search(header):
        return False
    if require_explicit_coverage and written_docs:
        return _plain_grounding_proves_doc_coverage(text, written_docs)
    return True


def _is_index_path(path_str: str) -> bool:
    norm = path_str.replace("\\", "/").strip()
    if not norm or norm.endswith("/"):
        return False
    p = Path(norm)
    ext = p.suffix.lower()
    if ext not in _INDEX_FILE_EXTS:
        return False
    stem = p.stem.lower()
    if not stem:
        return False
    if ext == "":
        return stem in _INDEX_EXTENSIONLESS_NAMES or any(hint in stem for hint in _INDEX_ZH_HINTS)
    if any(hint in stem for hint in _INDEX_ZH_HINTS):
        return True
    tokens = [tok for tok in re.split(r"[^a-z0-9]+", stem) if tok]
    if not tokens:
        return False
    token_set = set(tokens)
    if token_set & _INDEX_EXACT_TOKENS:
        return True
    if "map" in token_set and (ext in _INDEX_DOC_EXTS or bool(token_set & _INDEX_MAP_CONTEXT_TOKENS)):
        return True
    return False


def _is_broad_shell_search(cmd_str: str) -> bool:
    if not _BROAD_SEARCH_CMD_RE.search(cmd_str):
        return False
    # 针对单文件的 rg/grep 命令不视为全仓检索
    file_args = _SINGLE_FILE_EXT_RE.findall(cmd_str)
    if file_args and not re.search(r"\b(?:git\s+ls-files|tree|find)\b|-[A-Za-z]*[rR]|-Recurse|\*", cmd_str, re.I):
        return False
    return True


def _extract_entry_model(entry: Dict[str, Any]) -> str:
    if isinstance(entry.get("model"), str) and entry["model"].strip():
        return entry["model"].strip()
    payload = entry.get("payload")
    if isinstance(payload, dict) and isinstance(payload.get("model"), str) and payload["model"].strip():
        return payload["model"].strip()
    msg = entry.get("message")
    if isinstance(msg, dict) and isinstance(msg.get("model"), str) and msg["model"].strip():
        return msg["model"].strip()
    return ""


def _iter_entry_tool_calls(entry: Dict[str, Any]):
    """统一抽取 Antigravity / Codex / Claude 单条轨迹记录中的工具调用 (call_id, tool_name, parsed_args, raw_text)。"""
    for obj in user_words._HarnessArchiveCollector._objects(entry, parse_text=False):
        kind = obj.get("type")
        is_call = kind in ("function_call", "custom_tool_call", "local_shell_call", "tool_use") or (
            obj.get("name") and any(key in obj for key in ("args", "arguments", "input"))
        )
        if not is_call:
            continue
        call_id = user_words._tool_call_id(obj, is_call=True)
        name = str(obj.get("name") or ("shell" if kind == "local_shell_call" else "")).strip()
        raw_args = obj.get("arguments", obj.get("args", obj.get("input", {})))
        if kind == "local_shell_call" and isinstance(obj.get("action"), dict):
            raw_args = obj["action"]
        parsed = user_words._parse_codex_json_maybe(raw_args)
        parsed_dict = parsed if isinstance(parsed, dict) else {}
        raw_text = raw_args if isinstance(raw_args, str) else json.dumps(raw_args, ensure_ascii=False)
        yield call_id, name, parsed_dict, raw_text


def _inspect_turn_evidence(
    path: Path,
    *,
    tail_cache: Optional[_TranscriptTailCache] = None,
) -> Optional[Dict[str, Any]]:
    """单次扫描跨三端轨迹窗口，绑定工具调用与终态结果，汇总本回合探测、范围、长文整写与审查证据。"""
    if not path.is_file():
        return None
    steps, start_offset = tail_cache.get(path) if tail_cache is not None else _read_tail_steps_with_offset(path)
    user_boundary = next(
        (
            i
            for i in range(len(steps) - 1, -1, -1)
            if _is_explicit_user_step(steps[i]) or user_words.transcript_user_text(steps[i], path)
        ),
        None,
    )
    start = (user_boundary + 1) if user_boundary is not None else 0
    turn_truncated = bool(start_offset > 0 and user_boundary is None)

    active_model = ""
    total = 0
    succeeded = 0
    failed = 0
    checked_paths: Set[str] = set()
    consulted_index = False
    large_doc_writes: List[Dict[str, Any]] = []
    seen_writes: Set[str] = set()
    event_seq = 0
    latest_write_call_seq = -1
    latest_write_settle_seq = -1
    verified_reviews: List[Tuple[int, int]] = []

    pending_by_id: Dict[str, Dict[str, Any]] = {}
    pending_unid: List[Dict[str, Any]] = []
    pending_review_agents: Dict[str, int] = {}
    pending_review_tasks: Dict[str, Dict[str, Any]] = {}

    def _register_pending_review(text: str, is_grounding: bool, launch_seq: int) -> None:
        parsed_sub = user_words.parse_agy_created_subagent(text)
        sub_cid = ""
        if isinstance(parsed_sub, dict):
            sub_cid = str(
                parsed_sub.get("conversationId")
                or parsed_sub.get("conversation_id")
                or parsed_sub.get("id")
                or ""
            ).strip()
        elif isinstance(parsed_sub, str):
            sub_cid = parsed_sub.strip()
        if sub_cid:
            pending_review_agents[sub_cid] = launch_seq
        for m_tid in re.finditer(
            r"\b(?:Task\s+id|task_id|Command\s+id)\s*[:：]?\s*[\"']?([A-Za-z0-9_/-]+)|\b(task-\d+)\b",
            text,
            re.I,
        ):
            tid = (m_tid.group(1) or m_tid.group(2) or "").strip()
            if tid:
                entry_info = {"is_grounding": is_grounding, "launch_seq": launch_seq}
                pending_review_tasks[tid] = entry_info
                if "/" in tid:
                    pending_review_tasks[tid.rsplit("/", 1)[-1]] = entry_info

    def _settle_result(call_id: str, text: str, is_err: bool) -> None:
        nonlocal total, succeeded, failed, consulted_index, event_seq, latest_write_call_seq, latest_write_settle_seq
        event_seq += 1
        meta = pending_by_id.pop(call_id, None) if call_id else None
        if meta is None and not call_id and pending_unid:
            meta = pending_unid.pop(0)

        if meta is not None:
            kind = meta["kind"]
            meta_call_seq = int(meta.get("call_seq", event_seq))
            if kind == "ui":
                return
            if is_err:
                if kind == "probe":
                    total += 1
                    failed += 1
                elif kind == "review" and meta.get("is_grounding") and not meta.get("grounding_hygiene_only"):
                    if _grounding_result_verifies_docs(text, True, large_doc_writes):
                        verified_reviews.append((meta_call_seq, event_seq))
                return
            if kind == "write_doc":
                for doc_info in meta.get("doc_infos") or ():
                    if doc_info and doc_info["path"] not in seen_writes:
                        seen_writes.add(doc_info["path"])
                        large_doc_writes.append(doc_info)
                latest_write_call_seq = max(latest_write_call_seq, meta_call_seq)
                latest_write_settle_seq = event_seq
                return
            if kind == "edit_doc":
                edit_paths = meta.get("edit_paths") or ()
                if large_doc_writes and any(
                    _doc_paths_match(d["path"], ep) for d in large_doc_writes for ep in edit_paths
                ):
                    latest_write_call_seq = max(latest_write_call_seq, meta_call_seq)
                    latest_write_settle_seq = event_seq
                return
            if kind == "review":
                if meta.get("grounding_hygiene_only"):
                    return
                if _BACKGROUND_PENDING_RE.search(text):
                    _register_pending_review(text, bool(meta.get("is_grounding")), meta_call_seq)
                elif meta.get("is_grounding"):
                    if _grounding_result_verifies_docs(text, False, large_doc_writes):
                        verified_reviews.append((meta_call_seq, event_seq))
                else:
                    verified_reviews.append((meta_call_seq, event_seq))
                return
            if kind == "probe":
                total += 1
                succeeded += 1
                allow_index = bool(meta.get("check_index", True))
                for p in meta["paths"]:
                    checked_paths.add(p)
                    if allow_index and _is_index_path(p):
                        consulted_index = True
                if meta["broad_search"]:
                    consulted_index = True
                return
            # kind == "other"（非探测性成功写入/编辑等）不充当 Gate A 只读探测成功证据
            return

        # 无对应调用记录的纯输出条目（兼容精简轨迹或单测夹具）
        total += 1
        if is_err:
            failed += 1
        else:
            succeeded += 1

    for idx, entry in enumerate(steps):
        if entry.get("isSidechain") is True or entry.get("isMeta") is True:
            continue
        m_name = _extract_entry_model(entry)
        if m_name:
            active_model = m_name
        if idx < start:
            continue

        for call_id, tool_name, parsed, raw_text in _iter_entry_tool_calls(entry):
            event_seq += 1
            tlow = tool_name.lower()
            raw_cmd = parsed.get("CommandLine") or parsed.get("command") or parsed.get("cmd") or ""
            cmd_str = (
                " ".join(str(x) for x in raw_cmd)
                if isinstance(raw_cmd, list)
                else user_words._unquote_proto_scalar(raw_cmd)
            )
            meta: Dict[str, Any] = {
                "kind": "other",
                "call_seq": event_seq,
                "paths": [],
                "broad_search": False,
                "check_index": True,
                "doc_infos": [],
                "edit_paths": [],
                "is_grounding": False,
                "grounding_hygiene_only": False,
            }
            if tlow in ("update_focus", "update_steps"):
                meta["kind"] = "ui"
            elif _HARNESS_REVIEW_CMD_RE.search(cmd_str or raw_text):
                meta["kind"] = "review"
                meta["is_grounding"] = bool(re.search(r"\bcheck-grounding\b", cmd_str or raw_text, re.I))
                meta["grounding_hygiene_only"] = bool(
                    meta["is_grounding"] and re.search(r"--hygiene-only\b", cmd_str or raw_text, re.I)
                )
            elif tlow in ("invoke_subagent", "spawn_agent", "agent", "task", "subagent", "dispatch_agent", "run_workflow", "swarm"):
                if re.search(r"(?:audit|review|collaborator|verifier|readonly-auditor|readonly-collaborator)", raw_text, re.I):
                    meta["kind"] = "review"
            elif tlow in ("read_file", "read", "view_file", "list_dir", "list_directory", "ls"):
                meta["kind"] = "probe"
                meta["check_index"] = tlow in ("read_file", "read", "view_file")
                p_val = user_words._unquote_proto_scalar(
                    parsed.get("AbsolutePath")
                    or parsed.get("absolute_path")
                    or parsed.get("FilePath")
                    or parsed.get("file_path")
                    or parsed.get("Path")
                    or parsed.get("path")
                    or parsed.get("TargetFile")
                    or parsed.get("target_file")
                    or parsed.get("DirectoryPath")
                    or parsed.get("directory_path")
                    or ""
                )
                if p_val:
                    meta["paths"].append(p_val.replace("\\", "/").lower())
            elif tlow in ("grep_search", "grep", "find_by_name", "glob", "search_files"):
                meta["kind"] = "probe"
                p_val = user_words._unquote_proto_scalar(
                    parsed.get("SearchPath")
                    or parsed.get("search_path")
                    or parsed.get("SearchDirectory")
                    or parsed.get("search_directory")
                    or parsed.get("AbsolutePath")
                    or parsed.get("absolute_path")
                    or parsed.get("Path")
                    or parsed.get("path")
                    or ""
                )
                if p_val:
                    meta["paths"].append(p_val.replace("\\", "/").lower())
                # 仅当目标不是单个明确扩展名文件时才视为目录/全仓级检索
                meta["broad_search"] = not (p_val and Path(p_val).suffix and "*" not in p_val)
            elif tlow in ("run_command", "bash", "exec_command", "shell", "local_shell_call"):
                meta["kind"] = "probe"
                meta["broad_search"] = _is_broad_shell_search(cmd_str)
                if not meta["broad_search"] and re.match(r"^\s*(?:ls|dir|gci|get-childitem)\b", cmd_str, re.I):
                    meta["check_index"] = False
                for tok in re.findall(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+(?:\.[A-Za-z0-9]+)?|\b[A-Za-z0-9_.-]+\.(?:md|tex|rst|json|toml|yaml|yml|py|f90|cpp|c|h)\b", cmd_str):
                    meta["paths"].append(tok.replace("\\", "/").lower())
            elif tlow in ("edit_file", "replace_file_content", "multi_replace_file_content", "sed_file", "edit"):
                raw_target = (
                    parsed.get("AbsolutePath")
                    or parsed.get("absolute_path")
                    or parsed.get("FilePath")
                    or parsed.get("Path")
                    or parsed.get("file_path")
                    or parsed.get("TargetFile")
                    or parsed.get("target_file")
                    or parsed.get("path")
                    or ""
                )
                ok_doc, norm_doc = _is_formal_deliverable_doc(str(raw_target))
                if ok_doc and norm_doc:
                    meta["kind"] = "edit_doc"
                    meta["edit_paths"] = [norm_doc]
            elif tlow in ("write_file", "write_to_file", "write", "create_file"):
                raw_target = (
                    parsed.get("AbsolutePath")
                    or parsed.get("absolute_path")
                    or parsed.get("FilePath")
                    or parsed.get("Path")
                    or parsed.get("file_path")
                    or parsed.get("TargetFile")
                    or parsed.get("target_file")
                    or parsed.get("path")
                    or ""
                )
                is_append = str(parsed.get("Append") or parsed.get("append") or "").strip().lower() == "true"
                ok_doc, norm_doc = _is_formal_deliverable_doc(str(raw_target))
                if ok_doc and not is_append:
                    content = user_words._unquote_proto_scalar(
                        parsed.get("Content") or parsed.get("content") or parsed.get("CodeContent") or ""
                    )
                    size_chars = len(content)
                    if size_chars < _LARGE_DOC_REWRITE_MIN_CHARS:
                        try:
                            disk_p = Path(norm_doc)
                            if disk_p.is_file():
                                size_chars = max(size_chars, disk_p.stat().st_size)
                        except OSError:
                            pass
                    if size_chars >= _LARGE_DOC_REWRITE_MIN_CHARS:
                        meta["kind"] = "write_doc"
                        meta["doc_infos"] = [{"path": norm_doc, "chars": size_chars}]
                    else:
                        meta["kind"] = "edit_doc"
                        meta["edit_paths"] = [norm_doc]
                elif ok_doc and norm_doc:
                    meta["kind"] = "edit_doc"
                    meta["edit_paths"] = [norm_doc]
            elif tlow == "apply_patch":
                patch_text = str(parsed.get("input") or parsed.get("patch") or raw_text or "")
                cur_doc = ""
                cur_added = 0
                doc_infos: List[Dict[str, Any]] = []
                touched_docs: List[str] = []
                for pline in patch_text.splitlines():
                    pm = re.match(r"^\*\*\*\s+(?:Add|Update)\s+File:\s+(.+)$", pline.strip())
                    if pm:
                        if cur_doc and cur_added >= _LARGE_DOC_REWRITE_MIN_CHARS:
                            doc_infos.append({"path": cur_doc, "chars": cur_added})
                        ok_doc, norm_doc = _is_formal_deliverable_doc(pm.group(1))
                        cur_doc = norm_doc if ok_doc else ""
                        if cur_doc:
                            touched_docs.append(cur_doc)
                        cur_added = 0
                    elif cur_doc and pline.startswith("+") and not pline.startswith("+++"):
                        cur_added += len(pline)
                if cur_doc and cur_added >= _LARGE_DOC_REWRITE_MIN_CHARS:
                    doc_infos.append({"path": cur_doc, "chars": cur_added})
                if doc_infos:
                    meta["kind"] = "write_doc"
                    meta["doc_infos"] = doc_infos
                elif touched_docs:
                    meta["kind"] = "edit_doc"
                    meta["edit_paths"] = touched_docs

            if call_id:
                pending_by_id[call_id] = meta
            else:
                pending_unid.append(meta)

        if entry.get("type") == "SYSTEM_MESSAGE":
            sys_txt = str(entry.get("content") or "")
            sender = str(entry.get("sender") or entry.get("from") or "").strip()
            matched_agent = next(
                (aid for aid in pending_review_agents if aid == sender or aid in sys_txt),
                None,
            )
            if matched_agent is not None:
                has_return_body = bool(user_words._extract_agy_subagent_return_body(sys_txt)[1])
                agent_terminal, agent_err = _is_credible_task_terminal(sys_txt)
                if not has_return_body and not agent_terminal:
                    continue
                agent_launch_seq = pending_review_agents.pop(matched_agent)
                if (
                    not _NONZERO_EXIT_RE.search(sys_txt)
                    and not _TOOL_DENIED_OR_ERR_RE.search(sys_txt)
                    and (has_return_body or (agent_terminal and not agent_err))
                ):
                    event_seq += 1
                    verified_reviews.append((agent_launch_seq, event_seq))
                continue
            matched_task = next(
                (
                    tid
                    for tid in pending_review_tasks
                    if tid == sender
                    or re.search(rf"(?<![A-Za-z0-9_-]){re.escape(tid)}(?![A-Za-z0-9_-])", sys_txt)
                ),
                None,
            )
            if matched_task is not None:
                is_terminal, is_err = _is_credible_task_terminal(sys_txt)
                if not is_terminal:
                    continue
                task_info = pending_review_tasks.pop(matched_task)
                is_g_task = bool(task_info.get("is_grounding"))
                task_launch_seq = int(task_info.get("launch_seq", -1))
                if "/" in matched_task:
                    pending_review_tasks.pop(matched_task.rsplit("/", 1)[-1], None)
                else:
                    for alias_tid in [k for k in pending_review_tasks if k.endswith("/" + matched_task)]:
                        pending_review_tasks.pop(alias_tid, None)
                if is_g_task:
                    if _grounding_result_verifies_docs(
                        sys_txt, is_err, large_doc_writes, require_explicit_coverage=True
                    ):
                        event_seq += 1
                        verified_reviews.append((task_launch_seq, event_seq))
                elif not is_err:
                    event_seq += 1
                    verified_reviews.append((task_launch_seq, event_seq))
            continue

        if entry.get("type") in ("GENERIC", "TOOL_RESULT", "TOOL_RESPONSE"):
            result = entry.get("tool_result")
            raw = entry.get("content")
            content_text = _coerce_output_text(raw) if raw is not None else ""
            if not content_text.strip():
                if isinstance(result, dict):
                    content_text = _coerce_output_text(result)
                elif entry.get("output") is not None:
                    content_text = _coerce_output_text(entry.get("output"))
                elif result is not None:
                    content_text = _coerce_output_text(result)
            text = re.sub(r"\x1b\[[0-9;]*m", "", content_text)
            status_err = str(entry.get("status") or "").strip().upper() == "ERROR"
            if not status_err and isinstance(result, dict):
                meta_res = result.get("metadata")
                ec_res = meta_res.get("exit_code") if isinstance(meta_res, dict) else result.get("exit_code")
                if isinstance(ec_res, int) and not isinstance(ec_res, bool) and ec_res != 0:
                    status_err = True
            res_cid = user_words._tool_call_id(entry) or (
                user_words._tool_call_id(result) if isinstance(result, dict) else ""
            )
            if not status_err and (not text.strip() or _is_trivial_ui_ok_output(text)):
                # 同步弹出对应的 ui/空回执调用，避免队列错位
                if res_cid:
                    pending_by_id.pop(res_cid, None)
                elif pending_unid:
                    pending_unid.pop(0)
                continue
            is_err = bool(status_err or _NONZERO_EXIT_RE.search(text) or _TOOL_DENIED_OR_ERR_RE.search(text))
            _settle_result(res_cid, text, is_err)
        else:
            for obj in user_words._HarnessArchiveCollector._objects(entry, parse_text=False):
                if obj.get("type") not in ("function_call_output", "custom_tool_call_output", "local_shell_call_output", "tool_result"):
                    continue
                res_cid = user_words._tool_call_id(obj) or str(obj.get("tool_use_id") or "")
                raw = obj.get("output", obj.get("content"))
                is_err = obj.get("is_error") is True
                if isinstance(raw, dict):
                    meta_obj = raw.get("metadata")
                    ec_raw = meta_obj.get("exit_code") if isinstance(meta_obj, dict) else raw.get("exit_code")
                    if isinstance(ec_raw, int) and not isinstance(ec_raw, bool) and ec_raw != 0:
                        is_err = True
                    raw_text = _coerce_output_text(raw)
                else:
                    raw_text = _coerce_output_text(raw)
                text = re.sub(r"\x1b\[[0-9;]*m", "", raw_text)
                if not is_err and text.strip().startswith("{"):
                    try:
                        parsed_out = json.loads(text)
                        if isinstance(parsed_out, dict):
                            meta_p = parsed_out.get("metadata")
                            ec = meta_p.get("exit_code") if isinstance(meta_p, dict) else parsed_out.get("exit_code")
                            if isinstance(ec, int) and ec != 0:
                                is_err = True
                    except ValueError:
                        pass
                if not is_err and (not text.strip() or _is_trivial_ui_ok_output(text)):
                    if res_cid:
                        pending_by_id.pop(res_cid, None)
                    elif pending_unid:
                        pending_unid.pop(0)
                    continue
                is_err = bool(is_err or _NONZERO_EXIT_RE.search(text) or _TOOL_DENIED_OR_ERR_RE.search(text))
                _settle_result(res_cid, text, is_err)

    return {
        "total": total,
        "succeeded": succeeded,
        "failed": failed,
        "turn_truncated": turn_truncated,
        "checked_paths": checked_paths,
        "consulted_index": consulted_index,
        "large_doc_writes": large_doc_writes,
        "has_independent_review": bool(
            latest_write_call_seq >= 0
            and any(
                cs > latest_write_call_seq and fs > latest_write_settle_seq
                for cs, fs in verified_reviews
            )
        ),
        "active_model": active_model,
    }


def _code_family_mismatch_hint(client: str, active_model: str, payload: Dict[str, Any]) -> str:
    """按 fleet_profile.json 的 code_families / deep_families 判断当前主会话是否以编码高吞吐系列承担长文定稿。"""
    model = active_model or _adaptive_policy.extract_runtime_model_and_effort(client, payload)[0]
    if not model:
        return ""
    profile = user_words.load_fleet_profile(HOOKS_DIR)
    rules = profile.get("client_catalog_rules") if isinstance(profile.get("client_catalog_rules"), dict) else {}
    agent_key = "agy" if client == "antigravity" else client
    c_rule = rules.get(agent_key) if isinstance(rules.get(agent_key), dict) else {}
    code_fams = [str(x).strip().lower() for x in (c_rule.get("code_families") or []) if str(x).strip()]
    deep_fams = [str(x).strip().lower() for x in (c_rule.get("deep_families") or []) if str(x).strip()]
    if not code_fams or not deep_fams:
        return ""
    m_low = model.lower()
    in_code = any(re.search(rf"(?<![a-z0-9]){re.escape(fam)}(?![a-z0-9])", m_low) for fam in code_fams)
    in_deep = any(re.search(rf"(?<![a-z0-9]){re.escape(fam)}(?![a-z0-9])", m_low) for fam in deep_fams)
    if in_code and not in_deep:
        return (
            f"另检测到当前主会话运行在编码高吞吐系列（`{model}`），"
            f"正式长文、证明与技术规格定稿建议切用审慎推理系列（如 {'/'.join(deep_fams)}）或交由跨端独立审查把关。"
        )
    return ""


_PROMPT_SUBBLOCK_RE = re.compile(
    r"^(?:新对话待选重负载工作流|未决重负载工作流|待确认派工|已否决|作废路线|新对话提示词|下一对话提示词|"
    r"接续提示词|交接提示词|新会话提示词|待(?:用户)?拍板|待确认|请在此填入)",
    re.I,
)
_PROMPT_CONT_PARA_RE = re.compile(
    r"^(?:\*{0,2}(?:(?:工作流)?背景|要做什么(?:与后续计划)?|预计后果(?:与边界影响)?|已验证(?:进展)?|已完成|Git[^\n：:]{0,12}|工作区[^\n：:]{0,12}"
    r"|未完成(?:事项)?|待办(?:事项)?|下一步(?:待办)?|剩余(?:事项)?|已否决[^\n：:]{0,12}|作废路线|替代路线|已拍板|作者决定|用户已确认"
    r"|待(?:用户)?拍板|待确认|票据|状态|当前状态|恢复命令|选项卡|离线性能[^\n：:]{0,12}|完整\s*14\s*项[^\n：:]{0,12}"
    r"|历史(?:背景|来源)|注意事项?|验收(?:要求|命令|标准)|执行(?:要求|步骤|范围)|约束|前提|目标|入口)\*{0,2}\s*[:：]"
    r"|请(?:新对话|新会话|在?新(?:对话|会话)中?|读取|先|继续|核对|核查|按|基于|从当前|勿|不要)"
    r"|\b(?:please\s+(?:read|continue|check|verify|resume|start|do\s+not)|(?:next\s+steps?|remaining|background|context|status|git|todo|verified|obsolete\s+routes?|superseded)\s*:))",
    re.I,
)
_PROMPT_EXTERNAL_BREAK_RE = re.compile(
    r"^\s*(?:(?:[-*•+]|(?:\(?[0-9一二三四五六七八九十]+[.)、．]|[①②③④⑤⑥⑦⑧⑨⑩]))\s*)?"
    r"(?:\*{0,2}(?:补充(?:汇报|说明|核查|结论)?|另外|顺便|附注|本轮(?:补充|汇报|核查)?|总结|结论)\*{0,2}(?:[：:，,]|$)|(?:已核实|已实查|经核查|经核实|现有数据|全仓))",
    re.I,
)


def _match_handoff_prompt_heading(raw_line: str, plain_line: str) -> Optional[Tuple[int, str, bool]]:
    """复用 handoff_gate.PROMPT_MARKER_RE 识别独立起行的交接提示词标题。返回 (md_level, inline_body, is_bullet)。"""
    if not plain_line:
        return None
    heading, *tail = re.split(r"[:：]", plain_line, maxsplit=1)
    cleaned = heading.strip("#*【】[] \t")
    is_bullet = bool(re.match(r"^\s*(?:[-*+]\s+|\(?[0-9一二三四五六七八九十]+[.)、．]\s*)", raw_line))
    cleaned = re.sub(
        r"^(?:[-*+]\s+|\(?[0-9一二三四五六七八九十]+[.)、．]\s*)",
        "",
        cleaned,
    ).strip("#*【】[] \t")
    if not handoff_gate.PROMPT_MARKER_RE.fullmatch(cleaned):
        return None
    md_match = re.match(r"^\s*(#{1,6})\s+", raw_line)
    md_level = len(md_match.group(1)) if md_match else 0
    inline_body = tail[0].strip() if tail else ""
    return md_level, inline_body, is_bullet


def _is_prompt_continuation_line(raw_line: str, stripped: str) -> bool:
    """判定无围栏交接提示词在空行之后的新起行是否仍属提示词结构延续，避免吞掉跨空行外部汇报段。"""
    if _PROMPT_EXTERNAL_BREAK_RE.search(stripped):
        return False
    if stripped.startswith("|"):
        return True
    if re.match(r"^\s*(?:[-*+]\s+|\(?[0-9一二三四五六七八九十]+[.)、．]\s*|[①②③④⑤⑥⑦⑧⑨⑩]\s*)", raw_line):
        return True
    if re.match(r"^\s*#{1,6}\s+", raw_line):
        return True
    if br_m := re.match(r"^\s*\*{0,2}【([^】\n]{2,36})】", raw_line):
        if _PROMPT_SUBBLOCK_RE.search(br_m.group(1).strip()):
            return True
    if _PROMPT_CONT_PARA_RE.search(stripped):
        return True
    return False


def _strip_handoff_prompt_sections(reply: str) -> str:
    """按真实标题与区块界限剥离交接提示词区块，仅豁免提示词正文，保留正文提及与区块外事实汇报继续受检。"""
    raw_lines = reply.splitlines()
    plain_lines = list(user_words.markdown_unquoted_lines(reply))
    kept: List[str] = []

    in_prompt = False
    prompt_md_level = 0
    prompt_inline_para = False
    prompt_inline_bullet = False
    prompt_wait_fence = False
    prompt_has_content = False
    saw_blank_in_prompt = False
    prompt_in_wrapper_fence = False
    prompt_wrapper_fence_ch = ""
    prompt_wrapper_fence_len = 0
    prompt_intro_lines = 0
    fence_ch = ""
    fence_len = 0

    for raw_line, plain_line in zip(raw_lines, plain_lines):
        stripped = raw_line.strip()
        fmatch = user_words.MARKDOWN_FENCE_RE.match(raw_line)
        if not in_prompt:
            if fence_ch:
                if fmatch and fmatch[1][0] == fence_ch and len(fmatch[1]) >= fence_len and not fmatch[2].strip():
                    fence_ch = ""
                    fence_len = 0
                kept.append("")
                continue
            if fmatch:
                fence_ch = fmatch[1][0]
                fence_len = len(fmatch[1])
                kept.append("")
                continue
            hm = _match_handoff_prompt_heading(raw_line, plain_line)
            if hm is not None:
                md_level, inline_body, is_bullet = hm
                in_prompt = True
                prompt_md_level = md_level
                prompt_inline_para = bool(inline_body) and not inline_body.endswith((":", "："))
                prompt_inline_bullet = is_bullet and prompt_inline_para
                prompt_wait_fence = not prompt_inline_para
                prompt_has_content = prompt_inline_para
                saw_blank_in_prompt = False
                prompt_in_wrapper_fence = False
                prompt_wrapper_fence_ch = ""
                prompt_wrapper_fence_len = 0
                prompt_intro_lines = 0
                continue
            kept.append(plain_line)
            continue

        if prompt_in_wrapper_fence:
            if (
                fmatch
                and fmatch[1][0] == prompt_wrapper_fence_ch
                and len(fmatch[1]) >= prompt_wrapper_fence_len
                and not fmatch[2].strip()
            ):
                in_prompt = False
                prompt_in_wrapper_fence = False
                prompt_wrapper_fence_ch = ""
                prompt_wrapper_fence_len = 0
                prompt_has_content = False
                saw_blank_in_prompt = False
            continue

        if fence_ch:
            if fmatch and fmatch[1][0] == fence_ch and len(fmatch[1]) >= fence_len and not fmatch[2].strip():
                fence_ch = ""
                fence_len = 0
            continue

        if fmatch:
            saw_blank_in_prompt = False
            prompt_has_content = True
            if prompt_wait_fence:
                prompt_wait_fence = False
                prompt_in_wrapper_fence = True
                prompt_wrapper_fence_ch = fmatch[1][0]
                prompt_wrapper_fence_len = len(fmatch[1])
            else:
                fence_ch = fmatch[1][0]
                fence_len = len(fmatch[1])
            continue

        if not stripped:
            if prompt_inline_para:
                in_prompt = False
                prompt_inline_para = False
                prompt_has_content = False
                saw_blank_in_prompt = False
            elif prompt_has_content:
                saw_blank_in_prompt = True
            continue

        new_section = False
        if prompt_inline_bullet and re.match(r"^\s*(?:[-*+]\s+|\(?[0-9一二三四五六七八九十]+[.)、．]\s*)", raw_line):
            new_section = True
        elif re.match(r"^\s*(?:[-*_]\s*){3,}$", raw_line):
            new_section = True
        elif md_h := re.match(r"^\s*(#{1,6})\s+", raw_line):
            if not re.match(r"^\s*####\s+流\s+.+（14\s*项完整参数明细）\s*$", raw_line):
                if prompt_md_level == 0 or len(md_h.group(1)) <= prompt_md_level:
                    new_section = True
        elif br_h := re.match(r"^\s*\*{0,2}【([^】\n]{2,24})】\*{0,2}\s*$", raw_line):
            if not _PROMPT_SUBBLOCK_RE.search(br_h.group(1).strip()):
                new_section = True
        elif saw_blank_in_prompt and not _is_prompt_continuation_line(raw_line, stripped):
            new_section = True

        if new_section:
            in_prompt = False
            prompt_inline_para = False
            prompt_wait_fence = False
            prompt_has_content = False
            saw_blank_in_prompt = False
            hm2 = _match_handoff_prompt_heading(raw_line, plain_line)
            if hm2 is not None:
                md_level, inline_body, is_bullet = hm2
                in_prompt = True
                prompt_md_level = md_level
                prompt_inline_para = bool(inline_body) and not inline_body.endswith((":", "："))
                prompt_inline_bullet = is_bullet and prompt_inline_para
                prompt_wait_fence = not prompt_inline_para
                prompt_has_content = prompt_inline_para
                saw_blank_in_prompt = False
                prompt_intro_lines = 0
                continue
            kept.append(plain_line)
            continue

        saw_blank_in_prompt = False
        if re.match(r"^\s*#{1,6}\s+", raw_line):
            prompt_has_content = False
        else:
            prompt_has_content = True
        if prompt_wait_fence:
            if prompt_intro_lines < 2 and stripped.endswith((":", "：")) and len(stripped) <= 60:
                prompt_intro_lines += 1
            else:
                prompt_wait_fence = False

    return "\n".join(kept).strip()


def _check_turn_evidence_locked(
    payload: Dict[str, Any],
    reply: str,
    state_file: Path,
    state: Dict[str, Any],
    sid: str,
    turn_key: str,
    decision: str,
    *,
    client: str = "antigravity",
    defer_deliverable_review: bool = False,
    logs_dir: Optional[Path] = None,
    tail_cache: Optional[_TranscriptTailCache] = None,
) -> Optional[Tuple[str, Dict[str, Any]]]:
    """统一执行三端回合实证核验（单次扫描，enforce 下每回合至多拦截一次，advisory 下独立记录各门禁观测）。"""
    # Gate A/B/C 属于基于回复措辞的启发式实证检查（D3 决策：默认 advisory 记录日志不硬阻断，enforce 模式才阻断；off 时直接早退）
    ev_mode = str(EVIDENCE_GATE_MODE or "advisory").strip().lower()
    if ev_mode == "off":
        return None
    record = state["turns"][turn_key]
    if _has_terminal_block_sig(record["blockedSignatures"]):
        return None
    raw_path = payload.get("transcriptPath") or payload.get("transcript_path")
    if not raw_path:
        return None
    # 按真实交接提示词标题与章节界限仅剥离提示词区块，保留正文顺带提及与章节外事实汇报继续受检
    body_for_check = _strip_handoff_prompt_sections(reply)
    if not body_for_check:
        return None
    plain = _strip_inline_code_spans(body_for_check)
    has_emp_neg = _has_empirical_negative_claim(plain, preprocessed=True)
    has_gap_verdict = _has_sweeping_gap_verdict(plain)
    ev = _inspect_turn_evidence(
        user_words.resolve_compact_transcript_path(Path(raw_path).expanduser()),
        tail_cache=tail_cache,
    )
    if ev is None:
        return None

    def _emit_evidence_hit(ev_kind: str, sig: str, reason: str) -> Optional[Tuple[str, Dict[str, Any]]]:
        if ev_mode != "enforce":
            advisories = record.get("advisories")
            if not isinstance(advisories, list):
                advisories = []
            if sig not in advisories:
                candidate_state = copy.deepcopy(state)
                cand_rec = candidate_state["turns"][turn_key]
                cand_adv = cand_rec.get("advisories")
                if not isinstance(cand_adv, list):
                    cand_adv = []
                    cand_rec["advisories"] = cand_adv
                cand_adv.append(sig)
                _save_repeat_state(state_file, candidate_state, sid)
                record.setdefault("advisories", []).append(sig)
            try:
                if logs_dir is not None:
                    user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                        "event": f"Stop:advisory:{ev_kind}", "client": client, "session_id": sid, "reason": reason,
                    })
                else:
                    log_event(f"Stop:advisory:{ev_kind}", sid, reason)
            except OSError:
                pass
            return None
        if _heavy_report_blocked(state_file.parent, sid, turn_key, payload):
            return None
        candidate_state = copy.deepcopy(state)
        candidate_state["turns"][turn_key].setdefault("blockedSignatures", []).append(sig)
        _save_repeat_state(state_file, candidate_state, sid)
        record["blockedSignatures"].append(sig)
        return ev_kind, {"decision": decision, "reason": reason}

    # Gate A: 零成功探测或全报错探测却宣称“已核实未连接/不存在/不可用”（尾窗截断时不误拦）
    if has_emp_neg and ev["succeeded"] == 0 and not ev["turn_truncated"]:
        if ev["failed"] > 0:
            reason = (
                f"【user-guard 未实查即下否定结论拦截】本轮探测命令均报错或被拦截（成功 0 条、失败 {ev['failed']} 条），"
                "尚无有效只读成功输出，不得宣称“已核实未连接/不存在/不可用”。"
                "请按 R3.6 先修复命令完成只读查证，或如实说明探测失败与尚未核实的范围。"
            )
        else:
            reason = (
                "【user-guard 未实查即下否定结论拦截】本轮尚未执行任何实质只读或命令核查（成功 0 条），"
                "不得直接宣称“已核实未连接/不存在/不可用”。"
                "请按 R3.6/R4 先对本机已连渠道执行只读核实，或如实标明尚未核查。"
            )
        if hit := _emit_evidence_hit("unverified_negative_claim", "unverified-negative-claim", reason):
            return hit

    # Gate B: 仅核查少量局部路径（未读索引/清单且未做全仓检索）却下“现有数据/算例/实验/证据存量不足”的全称缺口定论
    if (has_gap_verdict and ev["succeeded"] > 0 and not ev["turn_truncated"]
            and not ev["consulted_index"] and len(ev["checked_paths"]) <= 3):
        reason = (
            "【user-guard 局部排查防全称缺口结论】本轮仅核查了少量局部路径（未读取项目总览/资产索引，也未执行全仓检索），"
            "却直接给出了“现有数据/算例/实验/证据存量不足”的全称定论。"
            "请按 R3.6 先补查项目索引、资产目录或全仓检索核实存量，或将结论明确限定在已查路径范围内并标明尚未核查其余目录。"
        )
        if hit := _emit_evidence_hit("partial_scope_verdict", "partial-scope-verdict", reason):
            return hit

    # Gate C: 单端整篇写入正式长文（.tex / .md / .rst）却无覆盖当前交付的独立复核记录且未标明初稿待审
    if (not defer_deliverable_review and ev["large_doc_writes"] and not ev["has_independent_review"]
            and not _UNREVIEWED_DISCLOSURE_RE.search(plain)):
        doc_names = "、".join(Path(item["path"]).name for item in ev["large_doc_writes"][:3])
        model_hint = _code_family_mismatch_hint(client, ev["active_model"], payload)
        reason = (
            f"【user-guard 长文交付自审提醒】本轮单端整篇写入了正式文档（{doc_names}），"
            "尚未见覆盖当前版本的独立复核或 `check-grounding --doc-hygiene` 核验记录，且回复未标明“未经独立审校的初稿”。"
            "请先运行 `check-grounding --strict --doc-hygiene` 或按 R3.1 发起跨端独立审查；"
            "若确为阶段初稿，请如实标明“初稿待独立审校”及未核验范围。"
            + (f" {model_hint}" if model_hint else "")
        )
        if hit := _emit_evidence_hit("solo_deliverable_review", "solo-deliverable-review", reason):
            return hit

    return None


_PENDING_TICKET_STATUS_RE = re.compile(
    r"票据(?:[：:]|\s+)\s*`*([0-9a-fA-F_-]{8,64})`*(?:[^\n]*\n?[^\n]*?)状态[：:]\s*`*PENDING`*\b",
    re.I,
)


def _extract_full_pending_ticket_id(reply: str) -> Optional[str]:
    """仅当回复包含完整多行待批确认块或总览表（且非交接提示词）时提取票据标识；单行简短待办提醒不命中。"""
    unquoted = "\n".join(user_words.markdown_unquoted_lines(reply))
    if not unquoted or "【新对话提示词】" in unquoted:
        return None
    m = _PENDING_TICKET_STATUS_RE.search(unquoted)
    if not m:
        return None
    has_full_card = bool(
        re.search(r"^\s*\|\s*流号\s*\|", unquoted, re.M)
        or "【待确认派工" in unquoted
        or ("工作流背景" in unquoted and "选项" in unquoted)
    )
    return m.group(1).lower() if has_full_card else None


def _check_repeated_pending_ticket_locked(
    reply: str,
    state_file: Path,
    state: Dict[str, Any],
    record: Dict[str, Any],
    checkpoint_step: int,
    state_dir: Path,
    sid: str,
    turn_key: str,
    payload: Dict[str, Any],
    step_idx: Optional[int],
    decision: str,
    message_id: str = "",
) -> Optional[Dict[str, Any]]:
    tid = _extract_full_pending_ticket_id(reply)
    if not tid:
        return None
    shown = record.setdefault("shownPendingTickets", {})
    if shown.get(tid) != checkpoint_step:
        shown[tid] = checkpoint_step
        return None
    ticket_sig = f"pending_ticket:{tid}:{checkpoint_step}"
    blocked_sigs = record.setdefault("blockedSignatures", [])
    blocked_tickets = record.setdefault("blockedPendingTickets", [])
    if ticket_sig in blocked_tickets or ticket_sig in blocked_sigs or _has_terminal_block_sig(blocked_sigs) or _heavy_report_blocked(state_dir, sid, turn_key, payload):
        return None
    candidate_state = copy.deepcopy(state)
    cand_rec = candidate_state["turns"][turn_key]
    cand_rec.setdefault("blockedPendingTickets", []).append(ticket_sig)
    cand_rec["lastStepIndex"] = step_idx
    if message_id:
        cand_rec["lastMessageId"] = message_id
    _save_repeat_state(state_file, candidate_state, sid)
    blocked_tickets.append(ticket_sig)
    record["lastStepIndex"] = step_idx
    if message_id:
        record["lastMessageId"] = message_id
    short_tid = tid[:8]
    return {
        "decision": decision,
        "reason": (
            f"【user-guard 待批票据防刷屏】票据 `{tid}` 的确认信息在本回合已展示过，且期间未发生新的上下文压缩。"
            f"后台任务被动唤醒汇报进展时，请删去重复的多行确认块或总览表（若需附带提醒，至多保留单行说明“票据 `{short_tid}` 仍候回复『批准』启动，不影响当前后台任务”）。"
        ),
    }


def _run_soft_evidence_gate_isolated(
    payload: Dict[str, Any],
    reply: str,
    state_file: Path,
    state: Dict[str, Any],
    sid: str,
    turn_key: str,
    decision: str,
    *,
    client: str,
    defer_deliverable_review: bool = False,
    logs_dir: Optional[Path] = None,
    tail_cache: Optional[_TranscriptTailCache] = None,
) -> Optional[Dict[str, Any]]:
    """软语义启发式层（Gate A/B/C）：与确定性硬门禁隔离，任何解析异常仅记日志并降级放行，绝不中断后续硬不变量。"""
    try:
        ev_hit = _check_turn_evidence_locked(
            payload,
            reply,
            state_file,
            state,
            sid,
            turn_key,
            decision,
            client=client,
            defer_deliverable_review=defer_deliverable_review,
            logs_dir=logs_dir,
            tail_cache=tail_cache,
        )
    except Exception as exc:
        try:
            if logs_dir is not None and client != "antigravity":
                user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                    "event": "Stop:evidence_gate_error", "client": client, "session_id": sid,
                    "turn_key": turn_key, "message": str(exc),
                })
            else:
                log_event("Stop:evidence_gate_error", sid, f"启发式实证核验异常已隔离（{exc}）")
        except Exception:
            pass
        return None
    if not ev_hit:
        return None
    ev_kind, ev_resp = ev_hit
    try:
        if logs_dir is not None and client != "antigravity":
            user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                "event": f"Stop:{ev_kind}", "client": client, "session_id": sid, "turn_key": turn_key,
            })
        else:
            log_event("Stop:reply_repeat_guard", sid, f"BLOCKED {ev_kind} in {turn_key}")
    except OSError:
        pass
    return ev_resp


def _run_deterministic_repeat_and_ticket_guards_locked(
    payload: Dict[str, Any],
    reply: str,
    state_file: Path,
    state: Dict[str, Any],
    record: Dict[str, Any],
    checkpoint_step: int,
    state_dir: Path,
    logs_dir: Optional[Path],
    sid: str,
    turn_key: str,
    step_idx: Optional[int],
    decision: str,
    *,
    client: str,
    message_id: str = "",
) -> Dict[str, Any]:
    """确定性硬不变量层（步序幂等、重复贴待批票据卡与连续同质短空等阻断）。"""
    allow_resp: Dict[str, Any] = {"decision": "allow"} if client == "antigravity" else {}
    last_step = record.get("lastStepIndex")
    if client == "antigravity":
        if step_idx is not None and isinstance(last_step, int) and step_idx <= last_step:
            return allow_resp
    else:
        if (step_idx is not None and step_idx == last_step) or (
            message_id and message_id == record.get("lastMessageId")
        ):
            return allow_resp

    if degen_block := _check_output_degeneration_locked(
        payload,
        reply,
        state_file,
        state,
        record,
        state_dir,
        logs_dir,
        sid,
        turn_key,
        step_idx,
        decision,
        client=client,
        message_id=message_id,
    ):
        return degen_block

    if ticket_block := _check_repeated_pending_ticket_locked(
        reply,
        state_file,
        state,
        record,
        checkpoint_step,
        state_dir,
        sid,
        turn_key,
        payload,
        step_idx,
        decision,
        message_id=message_id,
    ):
        try:
            if logs_dir is not None and client != "antigravity":
                user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                    "event": "Stop:repeated_pending_ticket", "client": client, "session_id": sid, "turn_key": turn_key,
                })
            else:
                log_event("Stop:reply_repeat_guard", sid, f"BLOCKED repeated pending ticket card in {turn_key}")
        except OSError:
            pass
        return ticket_block

    if not is_short_status_reply(reply):
        record["consecutiveShortWaitCount"] = 0
        record["lastNormalizedReply"] = ""
        record["lastStepIndex"] = step_idx
        if client != "antigravity":
            record["lastMessageId"] = message_id
        _save_repeat_state(state_file, state, sid)
        return allow_resp

    curr_norm = normalize_reply_text(reply)
    prev_norm = str(record.get("lastNormalizedReply") or "")
    prev_count = int(record.get("consecutiveShortWaitCount", 0))
    if prev_count > 0 and are_replies_homogeneous(prev_norm, curr_norm):
        count = prev_count + 1
    else:
        # 首次出现短等待回复，或本条包含新的迭代步数/实质进展信息 -> 从 1 重新计数
        count = 1

    blocked_sigs: List[str] = record.setdefault("blockedSignatures", [])
    sig = hashlib.sha256(curr_norm.encode("utf-8", errors="replace")).hexdigest()[:16]
    block = (
        count >= CONSECUTIVE_WAIT_LIMIT
        and not blocked_sigs
        and not _heavy_report_blocked(state_dir, sid, turn_key, payload)
    )
    candidate_state = copy.deepcopy(state)
    cand_rec = candidate_state["turns"][turn_key]
    cand_rec["consecutiveShortWaitCount"] = count
    cand_rec["lastNormalizedReply"] = curr_norm
    cand_rec["lastStepIndex"] = step_idx
    if client != "antigravity":
        cand_rec["lastMessageId"] = message_id
    if block:
        cand_rec.setdefault("blockedSignatures", []).append(f"wait:{sig}")
    _save_repeat_state(state_file, candidate_state, sid)
    record["consecutiveShortWaitCount"] = count
    record["lastNormalizedReply"] = curr_norm
    record["lastStepIndex"] = step_idx
    if client != "antigravity":
        record["lastMessageId"] = message_id
    if block:
        blocked_sigs.append(f"wait:{sig}")
    if block:
        try:
            if logs_dir is not None and client != "antigravity":
                user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                    "event": "Stop:reply_repeat_guard", "client": client, "session_id": sid,
                    "turn_key": turn_key, "count": count,
                })
            else:
                log_event(
                    "Stop:reply_repeat_guard",
                    sid,
                    f"BLOCKED homogeneous short wait reply (count={count}) in {turn_key}",
                )
        except OSError:
            pass
        return {
            "decision": decision,
            "reason": _build_block_reason_text(client=client),
        }

    if client == "antigravity":
        try:
            log_event(
                "Stop:reply_repeat_guard",
                sid,
                f"ALLOWED short wait reply (count={count}/{CONSECUTIVE_WAIT_LIMIT}) in {turn_key}",
            )
        except OSError:
            pass
    return allow_resp


def _handle_stop_locked(payload: Dict[str, Any], state_dir: Path, logs_dir: Path, conversation_id: str,
                        path: Optional[Path]) -> Dict[str, Any]:
    raw_path = payload.get("transcriptPath")
    tail_cache = _TranscriptTailCache()
    turn_key, step_idx, latest_reply = extract_current_turn_latest_reply(raw_path, tail_cache=tail_cache)

    # 1) 确定性硬不变量前段：交接硬门禁、重负载账单核验与空白交付追回
    last_input = user_words.clean_user_content(payload.get("lastUserInput"))
    goal_active = user_words.agy_goal_command(last_input)
    compaction_cp = -1
    compaction_file = state_dir / f"{conversation_id}_compaction.json"
    try:
        compaction_state = json.loads(compaction_file.read_text(encoding="utf-8-sig"))
        if isinstance(compaction_state, dict) and compaction_state.get("conversationId") == conversation_id:
            if isinstance(compaction_state.get("latestCheckpointStep"), int):
                compaction_cp = compaction_state["latestCheckpointStep"]
            if compaction_state.get("hasExplicitUserInput") is True:
                # 已按步骤对账的用户输入及后续取消标记优先于 Stop 中的旧首轮输入。
                goal_active = None
    except (OSError, ValueError, RecursionError):
        pass
    handoff_resp = handoff_gate.check_stop_handoff_locked(
        payload, state_dir, turn_key, latest_reply, goal_active=goal_active,
    )
    if handoff_resp is not None and handoff_resp.get("decision") != "allow":
        return handoff_resp

    heavy = _check_heavy_report_locked(payload, state_dir, conversation_id, turn_key, latest_reply, "continue")
    if heavy:
        return heavy
    delivery = _check_delivery_locked(payload, path, latest_reply, state_dir, logs_dir,
                                      conversation_id, turn_key, "antigravity")
    if delivery is not None:
        return delivery
    if not latest_reply:
        return {"decision": "allow"}

    state_file = state_dir / f"{conversation_id}_repeat_guard.json"
    state = _load_or_reset_repeat_state(state_file, conversation_id)
    turns = state.setdefault("turns", {})
    turn_rec = turns.setdefault(
        turn_key,
        {
            "consecutiveShortWaitCount": 0,
            "lastNormalizedReply": "",
            "lastStepIndex": None,
            "blockedSignatures": [],
        },
    )

    # 2) 确定性硬不变量：测试失败谎报拦截（复用单次尾窗缓存）
    if correction := _check_test_suite_locked(
        payload, latest_reply, state_file, state, conversation_id, turn_key, "continue", tail_cache=tail_cache
    ):
        return correction

    # 3) 软语义启发式层（Gate A/B/C，独立异常隔离，绝不中断后续确定性硬不变量）
    if ev_resp := _run_soft_evidence_gate_isolated(
        payload,
        latest_reply,
        state_file,
        state,
        conversation_id,
        turn_key,
        "continue",
        client="antigravity",
        defer_deliverable_review=(payload.get("fullyIdle") is False),
        tail_cache=tail_cache,
    ):
        return ev_resp

    # 4) 确定性硬不变量后段：步序幂等、重复贴票防刷屏与连续同质短空等拦截
    return _run_deterministic_repeat_and_ticket_guards_locked(
        payload,
        latest_reply,
        state_file,
        state,
        turn_rec,
        compaction_cp,
        state_dir,
        None,
        conversation_id,
        turn_key,
        step_idx,
        "continue",
        client="antigravity",
    )


def handle_stop_repeat_guard(payload: Dict[str, Any]) -> Dict[str, Any]:
    """处理 Stop 事件防复读刷屏检测"""
    if os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0"):
        return {"decision": "allow"}
    _sync_repeat_tunables()
    conversation_id = str(payload.get("conversationId") or "unknown_session").strip()
    termination_reason = str(payload.get("terminationReason") or "").strip().casefold()

    if not user_words.valid_session_id(conversation_id):
        return {"decision": "allow"}

    normal_stop = termination_reason in ("model_stop", "no_tool_call") and not payload.get("error")
    continuation = any(payload.get(key) is True for key in ("continuationActive", "continuation_active", "stop_hook_active"))
    raw_path = payload.get("transcriptPath")
    if not normal_stop and not raw_path:
        return {"decision": "allow"}
    state_dir, logs_dir = get_data_dirs()
    try:
        with user_words.session_state_lock(state_dir, conversation_id):
            path = user_words.resolve_compact_transcript_path(Path(raw_path).expanduser()) if isinstance(raw_path, str) else None
            refresh_pending_empty(payload, path, state_dir, logs_dir, conversation_id, "antigravity")
            if not normal_stop:
                return {"decision": "allow"}
            if continuation:
                # 续跑先核销已补齐的完工账单，再放行。
                turn_key, _, latest_reply = extract_current_turn_latest_reply(raw_path)
                _check_heavy_report_locked(payload, state_dir, conversation_id, turn_key, latest_reply, "continue", reconcile_only=True)
                return {"decision": "allow"}
            return _handle_stop_locked(payload, state_dir, logs_dir, conversation_id, path)
    except (OSError, ValueError, RecursionError) as exc:
        try:
            log_event("Stop:state_error", conversation_id, f"Stop 状态未更新（{exc}）")
        except OSError:
            pass
        return {"decision": "allow"}


def _claude_reverse_entries(path: Path):
    """从末尾分块读取，保留行首字节偏移，回合超出尾部窗口时继续向前找。"""
    with path.open("rb") as stream:
        position = stream.seek(0, 2)
        carry = b""
        while position:
            start = max(0, position - TAIL_SCAN_BYTES)
            stream.seek(start)
            data = stream.read(position - start) + carry
            lines = data.split(b"\n")
            carry = lines.pop(0) if start else b""
            offset = start + len(carry) + 1 if start else 0
            located = []
            for line in lines:
                located.append((offset, line))
                offset += len(line) + 1
            for row_offset, raw in reversed(located):
                if not raw.strip():
                    continue
                try:
                    entry = json.loads(user_words.decode_jsonl_line(raw))
                except (ValueError, RecursionError):
                    continue
                if isinstance(entry, dict):
                    yield row_offset, entry
            position = start


def _claude_turn_reply(payload: Dict[str, Any]) -> Tuple[str, Optional[int], str, str]:
    supplied = payload.get("last_assistant_message")
    supplied_text = supplied.strip() if isinstance(supplied, str) else ""
    latest_reply = supplied_text
    _, transcript, _, skip = user_words.claude_hook_session(payload)
    if skip or transcript is None:
        return "turn_0_initial", None, latest_reply, ""
    step: Optional[int] = None
    message_id = ""
    turn_key = "turn_0_initial"
    pending_question: Optional[Tuple[int, Dict[str, Any], Set[str]]] = None
    assistant_checked = False
    saw_newer_tool_activity = False
    try:
        for offset, entry in _claude_reverse_entries(transcript):
            if entry.get("isSidechain") is True or entry.get("isMeta") is True:
                continue
            if pending_question is not None and entry.get("type") == "assistant":
                cand_offset, cand_entry, cand_ids = pending_question
                q_ids = user_words._claude_question_ids_from_assistant(entry)
                if q_ids & cand_ids:
                    q_text, _ = user_words.claude_user_content(cand_entry, question_ids=q_ids)
                    if q_text:
                        identity = str(cand_entry.get("uuid") or cand_entry.get("id") or cand_offset)
                        turn_key = "turn_" + hashlib.sha256((identity + ":" + q_text).encode("utf-8", errors="replace")).hexdigest()[:24]
                        break
                msg = entry.get("message")
                content = msg.get("content") if isinstance(msg, dict) else None
                tool_ids = {
                    str(block["id"]) for block in (content if isinstance(content, list) else [])
                    if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("id")
                }
                if cand_ids & tool_ids:
                    pending_question = None
            text, kind = user_words.claude_user_content(entry)
            if text and kind in ("user_input", "queued_command"):
                identity = str(entry.get("uuid") or entry.get("id") or offset)
                turn_key = "turn_" + hashlib.sha256((identity + ":" + text).encode("utf-8", errors="replace")).hexdigest()[:24]
                break
            if text and kind == "ask_question_answer":
                r_ids = user_words._claude_tool_result_ids(entry)
                if r_ids and pending_question is None:
                    pending_question = (offset, entry, r_ids)
                continue
            if not assistant_checked and entry.get("type") == "user":
                if user_words._claude_tool_result_ids(entry) or isinstance(entry.get("toolUseResult"), dict):
                    saw_newer_tool_activity = True
                continue
            if entry.get("type") != "assistant" or assistant_checked:
                continue
            msg = entry.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            has_tool_use = False
            if isinstance(content, list):
                has_tool_use = any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content)
                text = "\n".join(block["text"] for block in content if isinstance(block, dict)
                                 and block.get("type") == "text" and isinstance(block.get("text"), str))
            else:
                text = content if isinstance(content, str) else ""
            flushed_text = text.strip()
            if not flushed_text:
                if has_tool_use:
                    saw_newer_tool_activity = True
                continue
            assistant_checked = True
            if saw_newer_tool_activity or has_tool_use or (supplied_text and supplied_text != flushed_text):
                # 落盘助手文本之后已有更新的工具活动，或显式传入的新回复尚未刷盘：不复用旧落盘游标/message_id。
                step = None
                message_id = ""
            else:
                step = offset
                message_id = str(entry.get("uuid") or entry.get("id") or "")
                if not latest_reply:
                    latest_reply = flushed_text
        if step is None and latest_reply:
            # 宿主可能在助手记录刷盘前调用 Stop；以负偏移区分未刷盘 EOF 快照与已落盘记录偏移，防游标碰撞。
            step = -(transcript.stat().st_size + 1)
            message_id = ""
    except OSError:
        return turn_key, None, latest_reply, ""
    return turn_key, step, latest_reply, message_id


def _codex_turn_reply(payload):
    import status_guard

    turn, _ = status_guard._native_turn_snapshot(payload)
    raw_supplied = payload.get("last_assistant_message")
    supplied_raw = str(raw_supplied) if isinstance(raw_supplied, str) else ""
    supplied = supplied_raw.strip()
    reply = supplied_raw if supplied else ""
    path = status_guard._dispatch_transcript(payload)
    step = None
    if path:
        try:
            offset = 0
            flushed_step = None
            flushed_reply = ""
            saw_tool_after_assistant = False
            with path.open("rb") as source:
                for line in source:
                    row_offset = offset
                    offset += len(line)
                    try:
                        entry = json.loads(user_words.decode_jsonl_line(line))
                    except (ValueError, RecursionError):
                        continue
                    if not isinstance(entry, dict):
                        continue
                    typ = entry.get("type")
                    rec = entry.get("payload") if typ == "response_item" else None
                    if _is_explicit_user_step(entry) or _empty_check_user_text(entry, path, "codex"):
                        flushed_step = None
                        flushed_reply = ""
                        saw_tool_after_assistant = False
                        continue
                    if (
                        isinstance(rec, dict)
                        and rec.get("type") == "message"
                        and rec.get("role") == "assistant"
                        and rec.get("phase") != "commentary"
                    ):
                        raw_content = rec.get("content")
                        if isinstance(raw_content, list):
                            c_parts: List[str] = []
                            for b in raw_content:
                                if isinstance(b, str) and b:
                                    c_parts.append(b)
                                elif isinstance(b, dict):
                                    val = b.get("text")
                                    if not isinstance(val, str):
                                        val = b.get("output_text")
                                    if isinstance(val, str) and val:
                                        c_parts.append(val)
                            text = "\n".join(c_parts)
                        elif isinstance(raw_content, str):
                            text = raw_content
                        elif isinstance(raw_content, dict):
                            val = raw_content.get("text")
                            if not isinstance(val, str):
                                val = raw_content.get("output_text")
                            text = val if isinstance(val, str) else ""
                        else:
                            text = ""
                        if text.strip():
                            flushed_step = row_offset
                            flushed_reply = text
                            saw_tool_after_assistant = False
                        continue
                    if flushed_step is not None and (
                        (isinstance(rec, dict) and rec.get("type") in (
                            "function_call", "function_call_output", "custom_tool_call", "custom_tool_call_output",
                            "local_shell_call", "local_shell_call_output", "web_search_call", "web_search_call_output",
                        ))
                        or typ in ("TOOL_CALL", "TOOL_RESULT", "TOOL_RESPONSE", "GENERIC")
                    ):
                        saw_tool_after_assistant = True
            if flushed_step is not None:
                if saw_tool_after_assistant:
                    if supplied:
                        step = -(offset + 1)
                    else:
                        step = None
                        reply = ""
                elif supplied and supplied != flushed_reply.strip():
                    step = -(offset + 1)
                else:
                    step = flushed_step
                    if not supplied:
                        reply = flushed_reply
            elif reply:
                step = -(offset + 1)
        except OSError:
            pass
    return turn, step, reply, ""


def handle_claude_stop_repeat_guard(payload: Dict[str, Any], state_dir: Optional[Path] = None,
                                   logs_dir: Optional[Path] = None) -> Dict[str, Any]:
    if os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0"):
        return {}
    _sync_repeat_tunables()
    continuation = (
        payload.get("stop_hook_active") is True
        or payload.get("continuationActive") is True
        or payload.get("continuation_active") is True
    )
    client = payload.get("_client", "claude")
    home = Path(os.environ.get("CODEX_HOME" if client == "codex" else "CLAUDE_CONFIG_DIR") or Path.home() / (".codex" if client == "codex" else ".claude")).expanduser()
    resolved_state_dir = Path(state_dir).expanduser() if state_dir is not None else home / "hooks" / "state"
    logs_dir = Path(logs_dir).expanduser() if logs_dir is not None else home / "hooks" / "logs"
    if continuation:
        check_native_pending_empty(payload, resolved_state_dir, logs_dir, client, before_model=False)
        if not resolved_state_dir.is_dir():
            return {}
        raw_sid = str(payload.get("session_id") or payload.get("sessionId") or "").strip()
        if not user_words.valid_session_id(raw_sid):
            return {}
        has_heavy_state = (resolved_state_dir / f"{raw_sid}_heavy_report_guard.json").is_file() or bool(
            user_words.load_unreported_heavy_completions(raw_sid, resolved_state_dir)
        )
        if not has_heavy_state:
            return {}
        turn_key, _, reply, _ = (_codex_turn_reply(payload) if client == "codex" else _claude_turn_reply(payload))
        try:
            with user_words.session_state_lock(resolved_state_dir, raw_sid):
                _check_heavy_report_locked(payload, resolved_state_dir, raw_sid, turn_key, reply, "block", reconcile_only=True)
        except (OSError, ValueError):
            pass
        return {}
    sid, transcript, _, skip = (
        user_words.codex_hook_session(payload)
        if client == "codex"
        else user_words.claude_hook_session(payload)
    )
    if skip or not user_words.valid_session_id(sid):
        return {}
    state_dir = resolved_state_dir
    turn_key, step, reply, message_id = (_codex_turn_reply(payload) if client == "codex" else _claude_turn_reply(payload))
    tail_cache = _TranscriptTailCache()
    try:
        with user_words.session_state_lock(state_dir, sid):
            # 1) 确定性硬不变量前段：跨轮空白交付刷新、重负载账单核验与本轮空白交付追回
            cross_turn = refresh_pending_empty(payload, transcript, state_dir, logs_dir, sid, client)
            heavy = _check_heavy_report_locked(payload, state_dir, sid, turn_key, reply, "block")
            if heavy:
                return heavy
            delivery = _check_delivery_locked(payload, transcript, reply, state_dir, logs_dir, sid, turn_key, client,
                                              cross_turn.prior_turn_offsets)
            if delivery is not None:
                return delivery
            if not reply:
                return {}
            state_file = state_dir / f"{sid}_repeat_guard.json"
            state = _load_or_reset_repeat_state(state_file, sid, logs_dir, client=client)
            record = state["turns"].setdefault(turn_key, {
                "consecutiveShortWaitCount": 0, "lastNormalizedReply": "", "lastStepIndex": None,
                "blockedSignatures": [],
            })

            # 2) 确定性硬不变量：测试失败谎报拦截（复用单次尾窗缓存）
            if correction := _check_test_suite_locked(
                payload, reply, state_file, state, sid, turn_key, "block", tail_cache=tail_cache
            ):
                return correction

            # 3) 软语义启发式层（Gate A/B/C，独立异常隔离，绝不中断后续确定性硬不变量）
            if ev_resp := _run_soft_evidence_gate_isolated(
                payload,
                reply,
                state_file,
                state,
                sid,
                turn_key,
                "block",
                client=client,
                logs_dir=logs_dir,
                tail_cache=tail_cache,
            ):
                return ev_resp

            # 4) 确定性硬不变量后段：步序幂等、重复贴票防刷屏与连续同质短空等拦截
            native_compact_cp = -1
            for h_cand in (state_dir / "handoff" / f"{sid}_handoff_gate.json", state_dir / f"{sid}_handoff_gate.json"):
                h_state = user_words._read_state_json(h_cand)
                if isinstance(h_state, dict):
                    cc = h_state.get("compactionCount")
                    mc = h_state.get("manualCompactCount")
                    if type(cc) is int or type(mc) is int:
                        native_compact_cp = (cc if type(cc) is int else 0) + (mc if type(mc) is int else 0)
                        break
            return _run_deterministic_repeat_and_ticket_guards_locked(
                payload,
                reply,
                state_file,
                state,
                record,
                native_compact_cp,
                state_dir,
                logs_dir,
                sid,
                turn_key,
                step,
                "block",
                client=client,
                message_id=message_id,
            )
    except (OSError, ValueError, RecursionError) as exc:
        try:
            user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                "event": "Stop:state_error", "client": client, "session_id": sid, "message": str(exc),
            })
        except OSError:
            pass
    return {}


# ⑥ 命令行主入口

def main() -> None:
    with install_hook_self_guard(HOOKS_DIR):
        _main_inner()


def _main_inner() -> None:
    parser = argparse.ArgumentParser(description="Stop 短状态等待回复门禁")
    parser.add_argument("--client", choices=("auto", "antigravity", "claude", "codex"), default="auto")
    parser.add_argument("--state-dir", default="")
    parser.add_argument("--log-dir", default="")
    args, _ = parser.parse_known_args()
    args.client = user_words.detect_hook_client(args.client, __file__, args.state_dir)
    payload: Dict[str, Any] = {}
    try:
        payload = user_words.read_hook_payload()
    except (OSError, ValueError) as e:
        if args.client in ("claude", "codex"):
            client_label = "Codex" if args.client == "codex" else "Claude"
            sys.stderr.write(f"{client_label} Stop JSON parse error: {e}\n")
        else:
            log_event("Stop:reply_repeat_guard", "unknown", f"Failed to parse stdin JSON: {e}")
    args.client = user_words.detect_hook_client(args.client, __file__, args.state_dir, payload)

    try:
        response = (handle_claude_stop_repeat_guard({**payload, "_client": args.client}, Path(args.state_dir) if args.state_dir else None,
                                                  Path(args.log_dir) if args.log_dir else None)
                    if args.client in ("claude", "codex") else handle_stop_repeat_guard(payload))
    except Exception as e:
        stack_str = traceback.format_exc()
        if args.client in ("claude", "codex"):
            client_label = "Codex" if args.client == "codex" else "Claude"
            sys.stderr.write(f"{client_label} Stop: {e}\n")
            response = {}
        else:
            log_event("Stop:reply_repeat_guard", str(payload.get("conversationId", "unknown")), f"Exception: {e}\n{stack_str}")
            response = {"decision": "allow"}

    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()

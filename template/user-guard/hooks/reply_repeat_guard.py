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
    resolved: Dict[str, Any] = {
        "MAX_SHORT_REPLY_CHARS": user_words._coerce_pos_int(cfg.get("max_short_reply_chars"), 300, minimum=50),
        "TAIL_SCAN_BYTES": user_words._coerce_pos_int(cfg.get("tail_scan_kib"), 256, minimum=16) * 1024,
        "SIMILARITY_THRESHOLD": user_words._coerce_ratio(cfg.get("similarity_threshold"), 0.80, low=0.50, high=0.98),
        "CORE_SIMILARITY_THRESHOLD": user_words._coerce_ratio(cfg.get("core_similarity_threshold"), 0.75, low=0.45, high=0.98),
        "CONSECUTIVE_WAIT_LIMIT": user_words._coerce_pos_int(cfg.get("consecutive_wait_limit"), 3, minimum=2),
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


def _strip_inline_code_spans(text: str) -> str:
    return re.sub(r"`[^`\r\n]*`", " ", text)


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

def _render_heavy_bill(entries: Sequence[Dict[str, Any]]) -> str:
    """生成紧凑 3 行重负载账单提示（指向独立落盘的 <run_id>_bill.md / 回执 / 对账表，不倾倒原始 JSON）。"""
    blocks: List[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        rid = str(entry.get("run_id") or "unknown_run").strip()
        rows = [r for r in (entry.get("streams") or []) if isinstance(r, dict)]
        ok_cnt = sum(
            1 for r in rows
            if r.get("succeeded") is not False
            and str(r.get("status") or "ok").lower() in ("ok", "")
            and str(r.get("scope_status") or "clean").lower() in ("clean", "")
            and r.get("verify_timed_out") is not True
            and r.get("verify_exit_code") in (None, 0)
        )
        total_cnt = len(rows)
        top_outcome = str(entry.get("delivery_outcome") or entry.get("status") or ("ok" if not _entry_has_defect(entry) else "partial"))
        bill_fp = str(entry.get("bill_file") or "").strip()
        receipt_fp = str(entry.get("receipt_file") or "未提供").strip()
        rec_fp = str(entry.get("reconcile_file") or "").strip()
        summary_tu = entry.get("token_usage_summary") if isinstance(entry.get("token_usage_summary"), dict) else {}
        tot_tok = summary_tu.get("total_tokens")
        tok_brief = f"total_tokens={tot_tok:,}" if type(tot_tok) is int else "未单独暴露整数 Token（unreported_by_cli）"
        stream_bits: List[str] = []
        for r in rows:
            sid_lbl = str(r.get("stream_id") or "S1")
            st_lbl = str(r.get("status") or ("ok" if r.get("succeeded") is not False else "failed"))
            if st_lbl == "blocked":
                blk = r.get("blockage") if isinstance(r.get("blockage"), dict) else {}
                b_reason = str(blk.get("reason") or "").strip()
                st_lbl = f"已阻断 / blocked / {b_reason}" if b_reason else "已阻断 / blocked"
            stream_bits.append(f"{sid_lbl}={st_lbl}")
        streams_brief = ("；流明细：" + ", ".join(stream_bits)) if stream_bits else ""
        links = []
        if bill_fp:
            links.append(f"账单卡 `{bill_fp}`")
        if receipt_fp:
            links.append(f"回执 `{receipt_fp}`")
        if rec_fp:
            links.append(f"机械对账表 `{rec_fp}`")
        blocks.append(
            f"- 运行 `{rid}`：整体状态 `{top_outcome}`（通过流 {ok_cnt}/{total_cnt}，Token 汇总：{tok_brief}{streams_brief}）\n"
            + ("  核对文件：" + " · ".join(links) if links else "")
        )
    return "\n".join(blocks)


def _heavy_report_blocked(state_dir: Path, sid: str, turn_key: str, payload: Optional[Dict[str, Any]] = None) -> bool:
    _ = payload
    state = user_words._read_state_json(state_dir / (sid + "_heavy_report_guard.json")) or {}
    return state.get("turn") == turn_key and state.get("blocked") is True


def _entry_has_defect(entry: Dict[str, Any]) -> bool:
    """绑定四状态（agent_status / verify_status / scope_status / delivery_outcome）判定该批次是否含任何失败、超时或脏工作树阻断。"""
    if str(entry.get("status") or "ok").strip().lower() not in ("", "ok"):
        return True
    if str(entry.get("scope_status") or "clean").strip().lower() not in ("", "clean"):
        return True
    if str(entry.get("delivery_outcome") or "ok").strip().lower() not in ("", "ok", "committed", "completed", "readonly_clean"):
        return True
    rows = [r for r in (entry.get("streams") or []) if isinstance(r, dict)]
    if not rows and entry.get("all_succeeded") is False:
        return True
    for row in rows:
        if row.get("succeeded") is False:
            return True
        if str(row.get("status") or "ok").strip().lower() not in ("", "ok"):
            return True
        if str(row.get("agent_status") or "ok").strip().lower() not in ("", "ok"):
            return True
        if str(row.get("verify_status") or "ok").strip().lower() not in ("", "ok", "skipped", "not_applicable"):
            return True
        if str(row.get("scope_status") or "clean").strip().lower() not in ("", "clean"):
            return True
        if str(row.get("delivery_outcome") or "ok").strip().lower() in (
            "dirty_worktree_blocked", "failed", "partial", "blocked", "unverified_draft", "scope_violation",
        ):
            return True
        if row.get("verify_timed_out") is True:
            return True
        v_ec = row.get("verify_exit_code")
        if v_ec is not None and v_ec != 0:
            return True
    return False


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
_HEAVY_DEFECT_DISCLOSURE_RE = re.compile(
    r"失败|超时|阻断|未(?:自动)?(?:合入|合并|回写)|脏工作树|部分(?:完成|成功|通过)|待验草稿|草稿补丁|"
    r"\b(?:fail(?:ed|ures?)?|time(?:d)?[ _-]?out|blocked|partial(?:ly)?|invalid_output|"
    r"verification_failed|scope_violation|verify_dirty_worktree|dirty_worktree_blocked|"
    r"upstream_wave_failed|unverified_draft)\b",
    re.I,
)


def _claims_all_heavy_work_succeeded(reply: str, *, disclosed_failure: bool) -> bool:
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


def _reply_has_token(reply: str, token: str) -> bool:
    if not token:
        return False
    return bool(re.search(rf"(?<![A-Za-z0-9_.-]){re.escape(token)}(?!(?:[A-Za-z0-9_-]|\.[A-Za-z0-9_-]))", reply, re.I))


def _entry_disclosed_all_defect_kinds(entry: Dict[str, Any], facts: str) -> bool:
    """按条目真实故障类别校验正文是否诚实披露对应异常（防止将超时伪装为阻断或将验证失败伪装为范围提示）。"""
    if not _HEAVY_DEFECT_DISCLOSURE_RE.search(facts):
        return False
    rows = [r for r in (entry.get("streams") or []) if isinstance(r, dict)]
    for row in rows:
        st = str(row.get("status") or "").strip().lower()
        vst = str(row.get("verify_status") or "").strip().lower()
        dout = str(row.get("delivery_outcome") or "").strip().lower()
        if st == "blocked" and not re.search(r"阻断|\bblocked\b", facts, re.I):
            return False
        if (st in ("timeout", "timed_out") or vst in ("timeout", "timed_out") or row.get("verify_timed_out") is True) and not re.search(
            r"超时|\btime(?:d)?[ _-]?out\b", facts, re.I
        ):
            return False
        if (st == "verify_dirty_worktree" or dout == "dirty_worktree_blocked") and not re.search(
            r"脏工作树|未(?:自动)?(?:合入|合并|回写)|\b(?:verify_dirty_worktree|dirty_worktree_blocked)\b", facts, re.I
        ):
            return False
    return True


def _reply_mentions_entry(
    reply: str,
    entry: Dict[str, Any],
    *,
    single_pending: bool,
    shared_receipt_names: Set[str] = frozenset(),
) -> bool:
    rid = str(entry.get("run_id") or "").strip()
    has_rid = bool(rid and (_reply_has_token(reply, rid) or (len(rid) >= 8 and _reply_has_token(reply, rid[:8]))))
    bill_fp = str(entry.get("bill_file") or "").replace("\\", "/").strip()
    bill_name = bill_fp.rsplit("/", 1)[-1] if bill_fp else ""
    has_bill = bool(bill_name and _reply_has_token(reply, bill_name))
    rec_fp = str(entry.get("reconcile_file") or "").replace("\\", "/").strip()
    rec_name = rec_fp.rsplit("/", 1)[-1] if rec_fp else ""
    has_rec = bool(rec_name and _reply_has_token(reply, rec_name))
    # 若该批次产出了 reconcile_file 机械对账表，须提及账单卡（内含对账链接）或机械对账表名
    if rec_name and not (has_bill or has_rec):
        return False
    if has_rid or has_bill:
        return True
    receipt_fp = str(entry.get("receipt_file") or "").replace("\\", "/").strip()
    receipt_name = receipt_fp.rsplit("/", 1)[-1] if receipt_fp else ""
    has_receipt = False
    if receipt_name and _reply_has_token(reply, receipt_name):
        if receipt_name.lower() in shared_receipt_names and not has_rec:
            # 多批共用同名裸回执（如 r1/batch.json 与 r2/batch.json）时，须带上级目录、run_id 或对账表名消歧
            rel_two = "/".join(receipt_fp.split("/")[-2:]) if "/" in receipt_fp else ""
            has_receipt = bool(rel_two and rel_two in reply.replace("\\", "/"))
        else:
            has_receipt = True
    has_artifact_ref = has_receipt or has_rec
    if not has_artifact_ref and single_pending and not rec_name and not receipt_name and not bill_name:
        has_artifact_ref = bool(re.search(r"receipt|回执|账单|bill|reconcile|对账", reply, re.I))
    if not has_artifact_ref:
        return False
    rows = [r for r in (entry.get("streams") or []) if isinstance(r, dict)]
    if not rows:
        return True
    stream_ids = [str(r.get("stream_id") or "") for r in rows if r.get("stream_id")]
    if stream_ids and all(_reply_has_token(reply, sid_tok) for sid_tok in stream_ids):
        return True
    if len(rows) == 1 and entry.get("subcommand") in ("task", "gate"):
        model = str(rows[0].get("model") or "").strip()
        if model and model != "inherit":
            return _reply_has_token(reply, model)
        st_tok = str(rows[0].get("status") or "").strip()
        return bool(st_tok and _reply_has_token(reply, st_tok))
    return False


def _check_heavy_report_locked(payload, state_dir, sid, turn_key, reply, decision, *, reconcile_only: bool = False):
    """V5 外部 cae-harness 重负载完工单次不死锁确定性核销（绑定四状态防谎报，漏报最多温和提醒 1 次）。"""
    _ = payload
    if (
        os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0")
        or os.environ.get("USER_GUARD_DISABLE_TICKET_GATE") == "1"
    ):
        return None
    entries = [
        e for e in user_words.load_unreported_heavy_completions(sid, state_dir)
        if isinstance(e, dict) and not e.get("native")
    ]
    if not entries:
        return None

    state_file = state_dir / (sid + "_heavy_report_guard.json")
    state = user_words._read_state_json(state_file) or {}
    if state.get("turn") != turn_key:
        state = {"turn": turn_key}

    unquoted_reply = "\n".join(user_words.markdown_unquoted_lines(reply or ""))
    facts = re.sub(
        r"\]\([^)\n]+\)|(?:无|零|没有|未)(?:任何)?(?:被\s*)?(?:失败|超时|阻断)"
        r"|(?:失败|超时|阻断)(?:数|流数|路数|项)?\s*(?:为|是|[:=：])?\s*(?:0|零)\b"
        r"|(?:0|零)\s*(?:路|个|项)?\s*(?:失败|超时|阻断)"
        r"|\b(?:no|0|not|without) (?:fail(?:ed|ures?)|timeouts?|blocked)\b"
        r"|\b(?:fail(?:ed|ures?)|timeouts?)\s*[:=]\s*0\b",
        " ", unquoted_reply, flags=re.I,
    )
    disclosed_any_defect = bool(_HEAVY_DEFECT_DISCLOSURE_RE.search(facts))
    claims_any_ok = bool(re.search(r"成功|完成|通过|\b(?:succeeded|completed|passed|ok)\b", unquoted_reply, re.I))
    claims_batch_all_ok = _claims_all_heavy_work_succeeded(unquoted_reply, disclosed_failure=disclosed_any_defect)

    single_pending = len(entries) == 1
    receipt_name_counts: Dict[str, int] = {}
    for e_item in entries:
        rf = str(e_item.get("receipt_file") or "").replace("\\", "/").strip()
        if rf:
            rn = rf.rsplit("/", 1)[-1].lower()
            if rn:
                receipt_name_counts[rn] = receipt_name_counts.get(rn, 0) + 1
    shared_receipt_names = {rn for rn, cnt in receipt_name_counts.items() if cnt > 1}
    cleared_rids: List[str] = []
    dishonest_entries: List[Dict[str, Any]] = []
    omitted_entries: List[Dict[str, Any]] = []

    cleared_any = False
    for entry in entries:
        rid = str(entry.get("run_id") or "").strip()
        mentioned = _reply_mentions_entry(
            reply or "", entry, single_pending=single_pending, shared_receipt_names=shared_receipt_names
        )
        has_defect = _entry_has_defect(entry)
        disclosed_entry_defects = _entry_disclosed_all_defect_kinds(entry, facts) if has_defect else False
        if has_defect and (claims_batch_all_ok or (mentioned and claims_any_ok and not disclosed_entry_defects)):
            dishonest_entries.append(entry)
            continue
        if mentioned and (disclosed_entry_defects if has_defect else (claims_any_ok or disclosed_any_defect)):
            cleared_any = True
            if rid:
                cleared_rids.append(rid)
            continue
        omitted_entries.append(entry)

    if cleared_any:
        if not dishonest_entries and not omitted_entries:
            user_words.mark_heavy_completions_reported(sid, state_dir)
        elif cleared_rids:
            user_words.mark_heavy_completions_reported(sid, state_dir, run_ids=cleared_rids)

    if not dishonest_entries and not omitted_entries:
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

    # 1) 主动谎报（含将 verify_dirty_worktree / verify_exit_code != 0 / timeout / 部分失败写成全部成功）：硬阻断且不走二次自动放行
    if dishonest_entries:
        state["blocked"] = True
        user_words.atomic_write_json(state_file, state)
        return {
            "decision": decision,
            "reason": (
                "【user-guard 重负载完工真实性拦截】磁盘账单含未成功的任务（存在失败、验证非零退出、超时或被 Gate 2 脏工作树阻断合入的流），"
                "严禁在回复中宣称全部成功或已通过验证。请按真实四状态（agent / verify / scope / delivery）如实披露：\n"
                + _render_heavy_bill(dishonest_entries)
            ),
        }

    # 2) 单纯漏报：按 run_id 检查持久化 reprompt_count；首次漏报温和提醒 1 次，跨轮第二次自动标 settled_with_warning 绝不死锁
    first_time_omitted: List[Dict[str, Any]] = []
    settle_rids: List[str] = []
    for entry in omitted_entries:
        rid = str(entry.get("run_id") or "").strip()
        prev_cnt = entry.get("reprompt_count")
        cnt = prev_cnt if isinstance(prev_cnt, int) and not isinstance(prev_cnt, bool) and prev_cnt >= 0 else 0
        if cnt >= 1:
            if rid:
                settle_rids.append(rid)
        else:
            first_time_omitted.append(entry)

    if settle_rids:
        user_words.mark_heavy_completions_reported(sid, state_dir, run_ids=settle_rids, settled_with_warning=True)

    if not first_time_omitted:
        user_words.atomic_write_json(state_file, state)
        return None

    first_rids = [str(e.get("run_id") or "") for e in first_time_omitted if e.get("run_id")]
    if first_rids:
        user_words.bump_heavy_completion_reprompt(sid, state_dir, run_ids=first_rids)
    state["blocked"] = True
    user_words.atomic_write_json(state_file, state)
    return {
        "decision": decision,
        "reason": (
            "【user-guard 重负载完工账单提醒】本会话有刚完成的外部 `cae-harness` 批次尚未在回复中交代结果。"
            "请简短说明该批次 `run_id` 的真实成败状态并附上账单卡/回执链接（此提醒每批次至多触发 1 次）：\n"
            + _render_heavy_bill(first_time_omitted)
        ),
    }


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
    logs_dir: Optional[Path] = None,
    client: str = "antigravity",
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
        elif size >= 1:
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
            try:
                if logs_dir is not None and client != "antigravity":
                    user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
                        "event": "Stop:test_suite_false_green", "client": client,
                        "session_id": sid, "turn_key": turn_key, "total": total, "largest_pass": largest,
                    })
                else:
                    log_event("Stop:test_suite_false_green", sid, f"BLOCKED false green claim ({largest}/{total}) in {turn_key}")
            except OSError:
                pass
            reason = (
                f"【user-guard 测试结果核验】{total} 项测试的运行有失败。请按 R3.6 分别报告已通过的局部补测和待复跑的全量回归。"
                if largest > 0
                else f"【user-guard 测试结果核验】{total} 项测试的运行有失败，且之后尚未有全量复跑通过记录。请按 R3.6 如实报告失败项，勿宣称全套测试通过。"
            )
            return {"decision": decision, "reason": reason}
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
                payload, reply, state_file, state, sid, turn_key, "block",
                tail_cache=tail_cache, logs_dir=logs_dir, client=client,
            ):
                return correction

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

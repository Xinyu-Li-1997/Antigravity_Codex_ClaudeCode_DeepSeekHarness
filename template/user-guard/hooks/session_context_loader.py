# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
session_context_loader.py - Antigravity、Codex 与 Claude Code 压缩后原话及最近子代理返回恢复钩子 (user-guard)

挂载事件：
- Antigravity（--client antigravity，默认）：
  * SessionStart：会话启动或重载时同步检查点游标，若存在尚未注入的压缩检查点则补发一次恢复提醒；
  * PreInvocation：每轮调用模型前按文件字节偏移增量检查新增 CHECKPOINT；未发生压缩时不额外读全盘、不注入上下文；发生压缩后提取全部用户原话与最近子代理返回摘要写入归档文件，并向本轮有界注入归档路径、原话摘要及最近子代理返回摘要，同时配合 handoff_gate.py 发送长会话提醒。
- Codex 与 Claude Code（--client codex / claude）：
  * SessionStart（触发源 compact 或 resume）：在上下文压缩或会话恢复时刷新 hooks/state/user-words/<session_id>.md，并通过 hookSpecificOutput.additionalContext 注入原话归档路径、历史指令摘要与最近子代理返回摘要。
"""

# ① 常量、阈值与宿主依赖

import argparse
import hashlib
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOKS_DIR))
import user_words  # noqa: E402
from _lib import adaptive_policy as _adaptive_policy  # noqa: E402
from _lib import transcript_adapter as _transcript_adapter  # noqa: E402
from _lib.process_guard import install_hook_self_guard  # noqa: E402

user_words.ensure_utf8_stdio()

_DEFAULT_MAX_INLINE_TOTAL_CHARS = 8000
_DEFAULT_MAX_INLINE_ITEM_CHARS = 1200
_DEFAULT_MAX_INLINE_SUBAGENT_TOTAL_CHARS = 1400
_DEFAULT_MAX_INLINE_SUBAGENT_ITEM_CHARS = 280
_DEFAULT_MAX_TRANSCRIPT_TRACKED_IMAGES = 2000
_DEFAULT_ARCHIVE_RETRY_INTERVAL_SEC = 30

MAX_INLINE_TOTAL_CHARS = _DEFAULT_MAX_INLINE_TOTAL_CHARS
MAX_INLINE_ITEM_CHARS = _DEFAULT_MAX_INLINE_ITEM_CHARS
MAX_INLINE_SUBAGENT_TOTAL_CHARS = _DEFAULT_MAX_INLINE_SUBAGENT_TOTAL_CHARS
MAX_INLINE_SUBAGENT_ITEM_CHARS = _DEFAULT_MAX_INLINE_SUBAGENT_ITEM_CHARS
MAX_TRANSCRIPT_TRACKED_IMAGES = _DEFAULT_MAX_TRANSCRIPT_TRACKED_IMAGES
ARCHIVE_RETRY_INTERVAL_SEC = _DEFAULT_ARCHIVE_RETRY_INTERVAL_SEC


_extract_runtime_model_and_effort = _adaptive_policy.extract_runtime_model_and_effort


def _resolve_loader_policy(client: str = "", model_name: str = "", effort: str = "") -> Dict[str, Any]:
    """合并 fleet_profile.json 中按主会话客户端与模型校准的恢复参数，并兼容单测模块级常量覆盖。"""
    policy = user_words.get_compaction_tunables(client, HOOKS_DIR, model_name=model_name, effort=effort)
    if MAX_INLINE_TOTAL_CHARS != _DEFAULT_MAX_INLINE_TOTAL_CHARS:
        policy["inline_total_chars"] = max(400, int(MAX_INLINE_TOTAL_CHARS))
    if MAX_INLINE_ITEM_CHARS != _DEFAULT_MAX_INLINE_ITEM_CHARS:
        policy["inline_user_item_chars"] = max(200, int(MAX_INLINE_ITEM_CHARS))
    if MAX_INLINE_SUBAGENT_TOTAL_CHARS != _DEFAULT_MAX_INLINE_SUBAGENT_TOTAL_CHARS:
        policy["inline_subagent_total_chars"] = max(120, int(MAX_INLINE_SUBAGENT_TOTAL_CHARS))
    if MAX_INLINE_SUBAGENT_ITEM_CHARS != _DEFAULT_MAX_INLINE_SUBAGENT_ITEM_CHARS:
        policy["inline_subagent_item_chars"] = max(120, int(MAX_INLINE_SUBAGENT_ITEM_CHARS))
    if MAX_TRANSCRIPT_TRACKED_IMAGES != _DEFAULT_MAX_TRANSCRIPT_TRACKED_IMAGES:
        policy["max_tracked_images"] = max(10, int(MAX_TRANSCRIPT_TRACKED_IMAGES))
    if ARCHIVE_RETRY_INTERVAL_SEC != _DEFAULT_ARCHIVE_RETRY_INTERVAL_SEC:
        policy["archive_retry_interval_sec"] = max(1, int(ARCHIVE_RETRY_INTERVAL_SEC))
    return policy

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
UI_BANNER_PHRASE = "this conversation grew too large, so the history before this point may be missing or incomplete"
MANUAL_COMPACT_RE = re.compile(r"^/compact(?:\s|$)", re.IGNORECASE)

# ② 目录、日志与压缩状态读写

def get_data_dirs() -> Tuple[Path, Path]:
    return user_words.resolve_data_dirs(HOOKS_DIR)


def get_current_iso_time() -> str:
    return user_words.current_iso_time()


def log_event(
    event_name: str,
    conversation_id: str,
    message: str,
    payload_summary: Optional[Dict[str, Any]] = None,
) -> None:
    """追加结构化日志到 logs/lifecycle.log，附带 2MB 自动滚动裁剪防无限膨胀"""
    user_words.append_lifecycle_log(HOOKS_DIR, event_name, conversation_id, message, payload_summary)


def _default_compaction_state(conversation_id: str) -> Dict[str, Any]:
    return {
        "version": 1,
        "telemetryVersion": 6,
        "conversationId": conversation_id,
        "scannedByteOffset": 0,
        "scannedTranscriptName": "",
        "scannedTranscriptIdentity": [],
        "scannedTranscriptAnchor": "",
        "scannedTranscriptMtimeNs": -1,
        "latestCheckpointStep": -1,
        "lastInjectedCheckpointStep": -1,
        "priorInjectedCheckpointStep": -1,
        "lastArchivedCheckpointStep": -1,
        "lastExplicitResume": [],
        "archiveComplete": False,
        "archiveCoverage": {},
        "lastExplicitCompact": [],
        "hasExplicitUserInput": False,
        "checkpointSteps": [],
        "manualCompactSteps": [],
        "pendingManualCompact": False,
        "mediaStepCount": 0,
        "transcriptImageSizes": {},
        "transcriptImageCallCount": 0,
        "transcriptImageResultCount": 0,
        "transcriptImageAttemptSizes": {},
        "hostBannerStep": -1,
        "latestStepIndex": -1,
        "latestContextTokens": 0,
        "latestContextStep": -1,
        "latestUserStepIndex": -1,
        "latestUserInputHash": "",
        "latestUserInputPreview": "",
        "latestUserHandoffIntent": "",
        "latestHandoffStepIndex": -1,
        "latestHandoffInputHash": "",
        "latestUserBannerReport": False,
        "isGoalActive": False,
        "latestGoalStepIndex": -1,
        "initialAnchorsInjected": False,
        "hasNativeOrchestratorCommand": False,
        "latestOrchestratorToolStep": -1,
        "isNativeOrchestratorActive": False,
        "pendingControlSteps": {},
        "controlFullSignature": [],
        "controlFullCheckedAt": 0.0,
        "updatedAt": get_current_iso_time(),
    }


def _load_compaction_state(state_file: Path, conversation_id: str) -> Dict[str, Any]:
    default = _default_compaction_state(conversation_id)
    if not state_file.exists():
        return default
    try:
        data = json.loads(state_file.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and data.get("version") == 1 and data.get("conversationId") == conversation_id:
            merged = dict(default)
            merged.update(data)
            if int(data.get("telemetryVersion", 1)) < default["telemetryVersion"]:
                for key in default.keys() - {
                    "lastInjectedCheckpointStep", "priorInjectedCheckpointStep",
                    "lastArchivedCheckpointStep", "lastExplicitResume", "initialAnchorsInjected",
                }:
                    merged[key] = default[key]
            for key in ("scannedTranscriptIdentity", "scannedTranscriptAnchor", "scannedTranscriptMtimeNs",
                        "priorInjectedCheckpointStep", "lastArchivedCheckpointStep", "archiveComplete", "archiveCoverage", "lastExplicitCompact"):
                if merged[key] is None:
                    merged[key] = default[key]
            for key in default:
                if type(merged[key]) is not type(default[key]):
                    raise ValueError(f"字段 {key} 格式错误")
            if (merged["scannedByteOffset"] < 0
                    or merged["latestContextTokens"] < 0
                    or any(type(value) is not int or value < 0 for value in merged["checkpointSteps"])
                    or any(type(value) is not int or value < 0
                           for key in ("transcriptImageSizes", "transcriptImageAttemptSizes")
                           for value in merged[key].values())
                    or any(not key.isdecimal() or value not in ("user", "reply")
                           for key, value in merged["pendingControlSteps"].items())):
                raise ValueError("上下文状态含无效游标或遥测记录")
            return merged
        raise ValueError("会话状态格式或身份错误")
    except (ValueError, OSError, TypeError, RecursionError) as exc:
        log_event("Context:state_error", conversation_id, f"无法读取上下文状态（{exc}），从轨迹重建")
    return default


def _agy_source_signatures(transcript_path: Path) -> List[List[int]]:
    return [
        _transcript_adapter.stat_signature_list(path)
        for path in (transcript_path, transcript_path.parent / "transcript_full.jsonl")
    ]


def _append_codex_log(log_path: Path, entry: Dict[str, Any]) -> None:
    """向 Codex 钩子日志文件写入仅含元数据的 JSONL 记录（附带 2MB 自动滚动裁剪）"""
    user_words.append_jsonl_log(log_path, entry)


# ③ 增量轨迹解析、遥测与迟到控制指令对账

def _decode_proto_str(raw: Any) -> str:
    """还原 protojson 参数里带外层引号与转义反斜杠的字符串值。"""
    return user_words._unquote_proto_scalar(raw).strip("\"'")


def _reconcile_agy_controls(transcript_path: Path, state: Dict[str, Any], steps: List[Dict[str, Any]]) -> bool:
    """仅用完整控制事件更新权限。迟到全文按步骤顺序补入，较新已核实命令优先。"""
    pending = state["pendingControlSteps"]
    events: Dict[int, Tuple[str, Any]] = {}
    new_pending = False
    changed = False
    for step in steps:
        step_index = step.get("step_index")
        if not isinstance(step_index, int):
            continue
        if step.get("type") == "USER_INPUT" or step.get("source") == "USER_EXPLICIT":
            event_kind = "user"
        elif step.get("type") == "PLANNER_RESPONSE":
            event_kind = "reply"
        else:
            continue
        truncated_fields = step.get("truncated_fields")
        if isinstance(truncated_fields, list) and "content" in truncated_fields:
            pending[str(step_index)] = event_kind
            new_pending = True
            if event_kind == "user" and step_index >= state["latestUserStepIndex"]:
                state.update(latestUserStepIndex=step_index, latestUserInputHash="", latestUserInputPreview="",
                             latestUserBannerReport=False)
        else:
            events[step_index] = (event_kind, step.get("content"))
            pending.pop(str(step_index), None)
    if pending:
        signature = _agy_source_signatures(transcript_path)[1]
        now = time.time()
        retry_sec = int(_resolve_loader_policy("antigravity")["archive_retry_interval_sec"])
        if (new_pending or signature != state["controlFullSignature"]
                or now - state["controlFullCheckedAt"] >= retry_sec):
            full = user_words._load_truncated_contents_map(
                transcript_path.parent / "transcript_full.jsonl", {int(index) for index in pending},
            )
            for index, content in full.items():
                events[index] = (pending.pop(str(index)), content)
            state.update(controlFullSignature=signature, controlFullCheckedAt=now)
            changed = True
    if not events:
        return changed

    import handoff_gate

    for index, (kind, content) in sorted(events.items()):
        if kind == "user":
            cleaned = user_words.clean_user_content(content)
            text_hash = hashlib.sha256(cleaned.encode("utf-8", errors="replace")).hexdigest()[:16]
            if index >= state["latestUserStepIndex"]:
                preview = cleaned if len(cleaned) <= 4000 else cleaned[:2500] + "\n...\n" + cleaned[-1500:]
                state.update(latestUserStepIndex=index, latestUserInputPreview=preview,
                             latestUserInputHash=text_hash,
                             latestUserBannerReport=handoff_gate.agy_banner_report(cleaned))
            intent = handoff_gate.agy_handoff_intent(cleaned)
            if intent and index >= state["latestHandoffStepIndex"]:
                state.update(latestUserHandoffIntent=intent, latestHandoffStepIndex=index,
                             latestHandoffInputHash=text_hash)
            command = user_words.agy_goal_command(cleaned)
        else:
            command = False if isinstance(content, str) and user_words.has_goal_cancel_marker(content) else None
        if command is not None and index >= state["latestGoalStepIndex"]:
            state.update(latestGoalStepIndex=index, isGoalActive=command)
    return True


def _reset_compaction_state_preserving_archive(
    state: Dict[str, Any],
    *,
    last_injected_cp: int,
    prior_injected_cp: int,
) -> None:
    """重置轨迹扫描态，但严格保留归档覆盖基线、待复核上下文与跨重置待对账注入游标；轨迹换 inode/重写时重置归档重试计数。"""
    preserved_archived_cp = int(state.get("lastArchivedCheckpointStep", -1))
    preserved_complete = bool(state.get("archiveComplete", False))
    preserved_coverage = state.get("archiveCoverage") if isinstance(state.get("archiveCoverage"), dict) else {}
    preserved_pending = state.get("pendingArchive") if isinstance(state.get("pendingArchive"), dict) else None
    preserved_init_anchors = bool(state.get("initialAnchorsInjected", False))
    state.update(_default_compaction_state(state["conversationId"]))
    state["initialAnchorsInjected"] = preserved_init_anchors
    state["lastInjectedCheckpointStep"] = last_injected_cp
    state["priorInjectedCheckpointStep"] = prior_injected_cp
    state["lastArchivedCheckpointStep"] = preserved_archived_cp
    state["archiveComplete"] = preserved_complete
    state["archiveCoverage"] = preserved_coverage
    if preserved_pending is not None:
        reset_pending = dict(preserved_pending)
        reset_pending["retryCount"] = 0
        reset_pending["checkedAt"] = 0.0
        reset_pending["sourceReset"] = True
        state["pendingArchive"] = reset_pending


def _scan_transcript_incrementally(
    transcript_path: Path,
    state: Dict[str, Any],
) -> bool:
    """
    从上次 scannedByteOffset 起以二进制模式仅扫描新增尾部字节，
    识别新增的 CHECKPOINT 步骤与 USER_INPUT 标记。
    返回 state 是否发生变更。
    """
    try:
        file_stat = transcript_path.stat()
    except OSError:
        return _reconcile_agy_controls(transcript_path, state, [])

    file_size = file_stat.st_size
    offset = int(state.get("scannedByteOffset", 0))
    prev_name = str(state.get("scannedTranscriptName") or "")
    prev_id = state.get("scannedTranscriptIdentity")
    identity = [file_stat.st_dev, file_stat.st_ino]
    prior_injected = max(
        int(state.get("lastInjectedCheckpointStep", -1)),
        int(state.get("priorInjectedCheckpointStep", -1)),
    )

    is_name_switch = bool(prev_name and prev_name != transcript_path.name)
    is_inode_replace = bool(prev_id and prev_id != identity)
    needs_reset = is_name_switch or file_size < offset or is_inode_replace

    parsed_steps: List[Dict[str, Any]] = []
    latest_scanned_step = -1
    will_reset = needs_reset
    scan_offset = 0 if needs_reset else offset
    new_offset = scan_offset
    scanned_tail = b""
    try:
        with open(transcript_path, "rb") as stream:
            # 用打开后的文件身份确定快照，避免轨迹替换时把旧游标或空白重置写回磁盘。
            opened = os.fstat(stream.fileno())
            if [opened.st_dev, opened.st_ino] != identity:
                return _reconcile_agy_controls(transcript_path, state, [])
            file_size = opened.st_size
            if not needs_reset:
                if file_size < offset:
                    will_reset = True
                    scan_offset = 0
                else:
                    stream.seek(max(0, offset - 128))
                    scanned_tail = stream.read(min(128, offset))
                    anchor = hashlib.sha256(scanned_tail).hexdigest()
                    if offset and state.get("scannedTranscriptAnchor") not in (None, "", anchor):
                        will_reset = True
                        scan_offset = 0
                        scanned_tail = b""
            new_offset = scan_offset

            if file_size == scan_offset:
                changed = False
                if will_reset:
                    # 瞬时 0 字节重置时保留 priorInjectedCheckpointStep 供后续新内容对账，防旧检查点重复注入
                    _reset_compaction_state_preserving_archive(
                        state,
                        last_injected_cp=(prior_injected if is_name_switch else -1),
                        prior_injected_cp=(-1 if is_name_switch else prior_injected),
                    )
                    changed = True
                tail_anchor = hashlib.sha256(scanned_tail).hexdigest()
                core_same = (
                    state.get("scannedTranscriptName") == transcript_path.name
                    and state.get("scannedTranscriptIdentity") == identity
                    and state.get("scannedTranscriptAnchor") == tail_anchor
                    and state.get("scannedTranscriptMtimeNs") not in (None, -1)
                )
                if not core_same:
                    state.update(
                        {
                            "scannedTranscriptName": transcript_path.name,
                            "scannedTranscriptIdentity": identity,
                            "scannedTranscriptAnchor": tail_anchor,
                            "scannedTranscriptMtimeNs": opened.st_mtime_ns,
                        }
                    )
                    changed = True
                return _reconcile_agy_controls(transcript_path, state, []) or changed

            stream.seek(scan_offset)
            # 逐行读取固定大小的文件快照。保留未完成尾行的起点，下轮从原位置重读；
            # 不能仅靠末尾的右花括号判断 JSON 完整，也不能按 Unicode 行分隔符拆正文。
            while stream.tell() < file_size:
                row_offset = stream.tell()
                raw_line = stream.readline(file_size - row_offset)
                if not raw_line:
                    break
                try:
                    step = json.loads(user_words.decode_jsonl_line(raw_line)) if raw_line.strip() else None
                except (ValueError, RecursionError):
                    if not raw_line.endswith(b"\n"):
                        break
                    step = None
                new_offset = stream.tell()
                scanned_tail = (scanned_tail + raw_line)[-128:]
                if not isinstance(step, dict):
                    continue
                step_index = step.get("step_index")
                if type(step_index) is int:
                    latest_scanned_step = max(latest_scanned_step, step_index)
                if (step.get("type") in ("USER_INPUT", "CHECKPOINT", "PLANNER_RESPONSE", "SYSTEM_MESSAGE")
                        or step.get("source") == "USER_EXPLICIT" or step.get("media") or step.get("tool_calls")):
                    parsed_steps.append(step)
    except OSError:
        return _reconcile_agy_controls(transcript_path, state, parsed_steps)
    if new_offset == scan_offset:
        # 新 inode 或同 inode 重写首行半写未落盘时，绝不提前清空 lastInjectedCheckpointStep 或覆盖旧身份
        return _reconcile_agy_controls(transcript_path, state, parsed_steps)

    if will_reset:
        _reset_compaction_state_preserving_archive(
            state,
            last_injected_cp=(prior_injected if is_name_switch else -1),
            prior_injected_cp=(-1 if is_name_switch else prior_injected),
        )

    latest_cp = int(state.get("latestCheckpointStep", -1))
    has_user = bool(state.get("hasExplicitUserInput", False))
    cp_steps: List[int] = [int(x) for x in (state.get("checkpointSteps") or []) if isinstance(x, int)]
    cp_seen = set(cp_steps)
    manual_cp_seen = {int(x) for x in (state.get("manualCompactSteps") or []) if isinstance(x, int)}
    pending_manual_compact = bool(state.get("pendingManualCompact", False))
    media_step_count = int(state.get("mediaStepCount", 0))
    img_sizes: Dict[str, int] = dict(state.get("transcriptImageSizes") or {})
    attempt_sizes: Dict[str, int] = dict(state.get("transcriptImageAttemptSizes") or {})
    img_call_count = int(state.get("transcriptImageCallCount", 0))
    img_result_count = int(state.get("transcriptImageResultCount", 0))
    host_banner_step = int(state.get("hostBannerStep", -1))
    latest_step = max(int(state.get("latestStepIndex", -1)), latest_scanned_step)
    latest_ctx_tokens = max(0, int(state.get("latestContextTokens", 0)))
    latest_ctx_step = int(state.get("latestContextStep", -1))
    has_orch_cmd = bool(state.get("hasNativeOrchestratorCommand", False))
    latest_orch_tool_step = int(state.get("latestOrchestratorToolStep", -1))

    max_tracked_images = int(_resolve_loader_policy("antigravity")["max_tracked_images"])

    def _stat_image_uri(raw_uri: str, image_map: Dict[str, int], is_image_media: bool = False) -> None:
        if not raw_uri or len(image_map) >= max_tracked_images:
            return
        cleaned = _decode_proto_str(raw_uri)
        if cleaned.startswith("file://"):
            cleaned = cleaned[7:]
            if os.name == "nt" and cleaned.startswith("/") and len(cleaned) > 2 and cleaned[2] == ":":
                cleaned = cleaned[1:]
        suffix = Path(cleaned.replace("\\", "/")).suffix.lower()
        if suffix not in IMAGE_EXTS and not is_image_media:
            return
        try:
            p = Path(cleaned)
            key_str = str(p.resolve()) if p.exists() else cleaned
        except OSError:
            key_str = cleaned
        key = key_str.casefold() if os.name == "nt" else key_str
        if key not in image_map:
            sz = 0
            try:
                p_obj = Path(cleaned)
                if p_obj.exists() and p_obj.is_file():
                    sz = int(p_obj.stat().st_size)
            except OSError:
                sz = 0
            image_map[key] = sz
        elif image_map[key] == 0:
            try:
                p_obj = Path(cleaned)
                if p_obj.exists() and p_obj.is_file():
                    image_map[key] = int(p_obj.stat().st_size)
            except OSError:
                pass

    for step in parsed_steps:
        s_type = step.get("type", "")
        s_source = step.get("source", "")
        step_idx = step.get("step_index")
        if isinstance(step_idx, int) and step_idx > latest_step:
            latest_step = step_idx

        if s_type == "CHECKPOINT":
            cp_num = int(step_idx) if isinstance(step_idx, int) else max(latest_cp + 1, 0)
            if cp_num > latest_cp:
                latest_cp = cp_num
            if cp_num not in cp_seen:
                cp_seen.add(cp_num)
                cp_steps.append(cp_num)
            if pending_manual_compact:
                manual_cp_seen.add(cp_num)
                pending_manual_compact = False
            if cp_num > latest_ctx_step:
                latest_ctx_tokens = 0
                latest_ctx_step = cp_num

        if s_type == "PLANNER_RESPONSE":
            raw_in = step.get("input_tokens")
            raw_cache = step.get("cache_read_tokens")
            in_tok = raw_in if (type(raw_in) is int and raw_in >= 0) else 0
            cache_tok = raw_cache if (type(raw_cache) is int and raw_cache >= 0) else 0
            ctx_tok = in_tok + cache_tok
            if ctx_tok > 0:
                if type(step_idx) is int:
                    if step_idx >= latest_ctx_step:
                        latest_ctx_tokens = ctx_tok
                        latest_ctx_step = step_idx
                else:
                    latest_ctx_tokens = ctx_tok

        if s_type == "USER_INPUT" or s_source == "USER_EXPLICIT":
            has_user = True
            raw_cand = step.get("content") or step.get("text")
            if not isinstance(raw_cand, str) or not raw_cand.strip():
                ui_obj = step.get("user_input")
                if isinstance(ui_obj, str):
                    raw_cand = ui_obj
                elif isinstance(ui_obj, dict) and isinstance(ui_obj.get("items"), list):
                    raw_cand = "\n".join(
                        str(it.get("text") or "") for it in ui_obj["items"] if isinstance(it, dict)
                    )
            raw_u = user_words.clean_user_content(raw_cand or "")
            pending_manual_compact = bool(MANUAL_COMPACT_RE.match(raw_u))
            if re.match(r"^\s*(?:@\[[^\]]+\]\s*)*/(?:swarm|teamwork)(?:\s|$)", raw_u, re.I):
                has_orch_cmd = True

        if s_type == "SYSTEM_MESSAGE" and s_source in ("SYSTEM", "SYSTEM_SDK"):
            text = str(step.get("content") or "").strip()
            for tag in ("SYSTEM_MESSAGE", "EPHEMERAL_MESSAGE"):
                if text.startswith(f"<{tag}>") and text.endswith(f"</{tag}>"):
                    text = text[len(tag) + 2:-(len(tag) + 3)].strip()
            if text.casefold().rstrip(".") == UI_BANNER_PHRASE and isinstance(step_idx, int):
                host_banner_step = max(host_banner_step, step_idx)

        media_list = step.get("media")
        if isinstance(media_list, list) and media_list and not step.get("error"):
            if s_type != "CHECKPOINT":
                media_step_count += 1
            has_image_result = False
            for m_item in media_list:
                if isinstance(m_item, dict):
                    uri_val = str(m_item.get("uri") or m_item.get("path") or "")
                    is_image = str(m_item.get("mime_type") or "").startswith("image/")
                    if s_type != "CHECKPOINT":
                        _stat_image_uri(uri_val, img_sizes, is_image)
                    has_image_result |= is_image or Path(uri_val).suffix.lower() in IMAGE_EXTS
            if has_image_result and s_type in ("GENERIC", "TOOL_RESULT", "TOOL_RESPONSE") and step.get("status") in (
                "DONE", "SUCCESS", "COMPLETED",
            ):
                img_result_count += 1

        tool_calls = step.get("tool_calls")
        if isinstance(tool_calls, list):
            for tc in tool_calls:
                if not isinstance(tc, dict):
                    continue
                tc_name = str(tc.get("name") or tc.get("tool_name") or "").strip()
                if tc_name in ("swarm", "post_message", "swarm_wait", "read_board", "invoke_subagent") and isinstance(step_idx, int):
                    latest_orch_tool_step = max(latest_orch_tool_step, step_idx)
                if tc_name not in ("read_file", "view_file"):
                    continue
                tc_args = tc.get("args") or tc.get("arguments")
                if isinstance(tc_args, str):
                    try:
                        tc_args = json.loads(tc_args)
                    except (ValueError, RecursionError):
                        tc_args = {}
                if isinstance(tc_args, dict):
                    f_path = _decode_proto_str(tc_args.get("AbsolutePath") or tc_args.get("Path") or tc_args.get("path"))
                    if Path(f_path.replace("\\", "/")).suffix.lower() in IMAGE_EXTS:
                        img_call_count += 1
                        _stat_image_uri(f_path, attempt_sizes)

    state["scannedByteOffset"] = new_offset
    state["scannedTranscriptName"] = transcript_path.name
    state["scannedTranscriptIdentity"] = identity
    state["scannedTranscriptAnchor"] = hashlib.sha256(scanned_tail).hexdigest()
    state["scannedTranscriptMtimeNs"] = opened.st_mtime_ns
    state["latestCheckpointStep"] = latest_cp
    state["hasExplicitUserInput"] = has_user
    state["checkpointSteps"] = sorted(cp_seen)
    active_prior_injected = int(state.get("priorInjectedCheckpointStep", -1))
    if (
        active_prior_injected >= 0
        and active_prior_injected in cp_seen
        and latest_cp >= active_prior_injected
    ):
        state["lastInjectedCheckpointStep"] = max(
            int(state.get("lastInjectedCheckpointStep", -1)),
            active_prior_injected,
        )
        state["priorInjectedCheckpointStep"] = -1
    state["manualCompactSteps"] = sorted(manual_cp_seen)
    state["pendingManualCompact"] = pending_manual_compact
    state["mediaStepCount"] = media_step_count
    state["transcriptImageSizes"] = img_sizes
    state["transcriptImageCallCount"] = img_call_count
    state["transcriptImageResultCount"] = img_result_count
    state["transcriptImageAttemptSizes"] = attempt_sizes
    state["hostBannerStep"] = host_banner_step
    state["latestStepIndex"] = latest_step
    state["latestContextTokens"] = latest_ctx_tokens
    state["latestContextStep"] = latest_ctx_step
    state["hasNativeOrchestratorCommand"] = has_orch_cmd
    state["latestOrchestratorToolStep"] = latest_orch_tool_step
    state["isNativeOrchestratorActive"] = bool(
        has_orch_cmd
        and (
            latest_orch_tool_step < 0
            or (latest_step >= 0 and (latest_step - latest_orch_tool_step) <= 40)
        )
    )
    _reconcile_agy_controls(transcript_path, state, parsed_steps)
    state["updatedAt"] = get_current_iso_time()
    return True


# ④ 原话内联摘要与字符预算

def _unclosed_markdown_fence(text: str) -> str:
    fence = ""
    for line in text.splitlines():
        match = user_words.MARKDOWN_FENCE_RE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = ""
        elif match:
            fence = match[1]
    return fence


def _close_unbalanced_fence(text: str, max_len: Optional[int] = None) -> str:
    if max_len is not None:
        limit: Optional[int] = max(0, int(max_len))
        if len(text) > limit:
            text = text[:limit]
    else:
        limit = None
    fence = _unclosed_markdown_fence(text)
    if not fence:
        return text
    if limit is None:
        closing = ("\n" if text and not text.endswith("\n") else "") + fence
        return text + closing
    while True:
        closing = ("\n" if text and not text.endswith("\n") else "") + fence
        if len(text) + len(closing) <= limit:
            return text + closing
        keep = limit - len(closing)
        if keep <= 0:
            return ""
        text = text[:keep]
        fence = _unclosed_markdown_fence(text)
        if not fence:
            return text


def _truncate_single_item(content: str, turn: int, max_chars: int = MAX_INLINE_ITEM_CHARS) -> str:
    limit = max(0, int(max_chars))
    if limit <= 0:
        return ""
    if len(content) <= limit:
        return _close_unbalanced_fence(content, limit)
    marker = f"\n...[第 {turn} 条记录的中间部分省略]...\n"
    if limit <= len(marker) + 20:
        return _close_unbalanced_fence(content, limit)
    usable = limit - len(marker)
    tail_len = min(120, max(usable // 3, 10))
    head_len = max(1, usable - tail_len)
    head_part = _close_unbalanced_fence(content[:head_len].rstrip(), head_len)
    tail_raw = content[-tail_len:].lstrip()
    rem_tail = max(0, limit - len(head_part) - len(marker))
    tail_part = _close_unbalanced_fence(tail_raw, rem_tail)
    combined = f"{head_part}{marker}{tail_part}"
    return _close_unbalanced_fence(combined, limit)


def _format_inline_subagent_section(
    subagent_returns: List[Dict[str, Any]],
    policy: Optional[Dict[str, Any]] = None,
    *,
    max_total_chars: Optional[int] = None,
) -> str:
    if not subagent_returns:
        return ""
    cfg = policy if isinstance(policy, dict) else _resolve_loader_policy("")
    sub_total_cap = int(cfg["inline_subagent_total_chars"])
    if max_total_chars is not None:
        sub_total_cap = min(sub_total_cap, max(0, int(max_total_chars)))
    sub_item_cap = int(cfg["inline_subagent_item_chars"])
    sub_head_ratio = float(cfg.get("subagent_head_ratio", 0.58))
    title = "【最近子代理返回摘要（采纳前须按 R6 核对原文件或子代理日志）】"
    if sub_total_cap <= len(title) + 20:
        return ""
    chosen_blocks: List[str] = []
    used = len(title) + 3
    for item in reversed(subagent_returns):
        label = str(item.get("label") or item.get("agent_id") or "subagent").strip()
        trunc_tag = " | 轨迹截断" if item.get("truncated") else ""
        log_hint = f"\n原始日志：{item['log_path']}" if item.get("log_path") else ""
        raw_sub_text = item.get("raw_body") if isinstance(item.get("raw_body"), str) and item.get("raw_body") else item.get("content", "")
        collapsed_sub_text = user_words.collapse_historical_cards(raw_sub_text)
        body = _close_unbalanced_fence(user_words.summarize_subagent_return(collapsed_sub_text, sub_item_cap, sub_head_ratio))
        blk = f"· [{label} | Step {item['step_index']}{trunc_tag}]{log_hint}\n{body}"
        sep_cost = 2 if chosen_blocks else 0
        if used + sep_cost + len(blk) > sub_total_cap:
            break
        chosen_blocks.append(blk)
        used += sep_cost + len(blk)
    if not chosen_blocks:
        return ""
    chosen_blocks.reverse()
    return "\n\n" + title + "\n" + "\n\n".join(chosen_blocks)


_INLINE_CODE_SPAN_RE = re.compile(r"`[^`\r\n]*`")
_CITED_STEP_RE = re.compile(r"(?i)(?:\bstep\s*#?\s*(\d+)\b|第\s*(\d+)\s*步)")
_ACTION_BOUND_STEP_RE = re.compile(
    r"(?:批准|同意|采纳|采用|确认|按|照|执行|实施|遵循|approve|proceed\s+with|follow|adopt|use)"
    r"[^\n，,。；;]{0,16}?(?:\bstep\s*#?\s*(\d+)\b|第\s*(\d+)\s*步)",
    re.I,
)
_REF_ONLY_STEP_RE = re.compile(
    r"(?:\bstep\s*#?\s*\d+\b|第\s*\d+\s*步)[^\n，,。；;]{0,10}"
    r"(?:仅供参考|仅作参考|仅作背景|不用管|忽略即可|作为参考|\bfor\s+reference\s+only\b|\bfyi\b)",
    re.I,
)

_TURN_OVERTURN_OR_REJECT_RE = re.compile(
    r"(?:推翻|否决|作废|废弃|废止|撤回|推倒重来|重写整套|彻底重写|全盘推翻|另起炉灶|"
    r"(?:别|不要|不要再|别再|不再|停止|禁止|切勿|勿|拒绝)(?:继续|按|采纳|采用|批准|同意|确认|执行|实施|使用|保留|照此|沿用)|"
    r"别再|不要再|拒绝|不同意|不批准|不认可|不采纳|不采用|不接受|驳回|打回|"
    r"不对|全错了|搞错了|方案错了|方向错了|路线错了|旧方案错|旧路线错|"
    r"\b(?:do\s+not|don't|cannot|can't|won't|never|stop)\s+(?:proceed|approve|continue|follow|use|keep|adopt|apply)\b|"
    r"\b(?:not\s+(?:ok|okay|approved|agreed)|reject(?:ed)?|overturn(?:ed)?|revert|scrap|discard|cancel\s+previous|withdraw)\b)",
    re.I,
)
_TURN_NEGATED_CONFIRM_RE = re.compile(
    r"(?:先别|先不要|暂不|暂缓|暂停|别急着|未批准|没批准|尚未批准|不是批准|并非同意|纠正|更正|改一下|修改一下|不是这样|不行|不可以|"
    r"\bno\b[,，!！.\s]*(?:stop|wait|don't|do\s+not|not\b|thanks?\b)|"
    r"\b(?:hold\s+off|wait|not\s+yet|disagree|incorrect|wrong)\b)",
    re.I,
)
_NEGATIVE_OPTION_RE = re.compile(
    r"^(?:(?:no|nope|nah|cancel(?:led|ed)?|reject(?:ed)?|decline(?:d)?|deny|denied|abort|stop|skip|none)\b"
    r"(?:[\s,，.;；:：!！\-—/]|$)"
    r"|(?:否|不是|不要|不用|不需要|取消|拒绝|放弃|暂不|跳过|均不选|都不选|不执行|不采纳|不同意|不批准)"
    r"(?:[\s,，。.;；:：!！\-—/、]|$))",
    re.I,
)
_PURE_SHORT_CONFIRM_RE = re.compile(
    r"^(?:(?:好的|好|行|嗯|可以|没问题|收到)[，,、\s]*)?"
    r"(?:批准|同意|确认|采纳|照此(?:执行|办理|处理)?|就这么(?:办|做|定)|全按(?:此|上面|上述|推荐|建议)?(?:执行|做)?|一并做|"
    r"按(?:你|上述|上面|前述|这个|该|原|推荐)?(?:建议|方案|计划|提案|第\s*\d+\s*步|step\s*#?\s*\d+)|"
    r"ok|okay|yes|approve(?:d)?|proceed|lgtm|go\s+ahead)"
    r"(?:[，,、\s]*(?:继续|执行|开始|做吧|处理|实施|推进|落盘|吧|了|即可|proceed|go\s+ahead))?[。！!.～~]*$",
    re.I,
)
_PROPOSAL_REFERENTIAL_CONFIRM_RE = re.compile(
    r"(?:按你建议|按推荐|按\s*(?:该|此|上述|上面|刚才|前文|原|第\s*\d+\s*步|step\s*#?\s*\d+)?方案|"
    r"按\s*(?:此|上述|上面|该)计划|按\s*(?:step\s*#?\s*\d+|第\s*\d+\s*步)|照此|就这么|全按|"
    r"采纳\s*(?:上述|该|此|方案|建议|提案|第\s*\d+\s*步|step\s*#?\s*\d+)|"
    r"批准\s*(?:上述|该|此|方案|计划|提案|执行|第\s*\d+\s*步|step\s*#?\s*\d+)|"
    r"同意\s*(?:上述|该|此|方案|计划|提案|建议|第\s*\d+\s*步|step\s*#?\s*\d+)|"
    r"\b(?:approve|proceed\s+with|go\s+ahead\s+with|follow)\s+(?:this|that|the\s+plan|the\s+proposal|step\s*#?\s*\d+)\b)",
    re.I,
)
_EXPLICIT_RULING_LANDMARK_RE = re.compile(
    r"(?:\[R8\]|【(?:新定论|最新定论|最终定论|拍板|裁定|推翻旧路线|作废旧路线|路线变更|方向变更)】|"
    r"(?:推翻|废止|作废|废弃|取消|否定)(?:此前|之前|前面|第\s*\d+\s*轮|原|旧)(?:路线|方案|分类|假设|架构|分支|结论|计划)|"
    r"(?:路线|方向|方案|架构)(?:切换|变更|推翻|重构)为|"
    r"(?:最终|正式|明确)(?:拍板|定论|裁定|决定)|"
    r"(?:以本轮|从现在起|自此)(?:为准|统一|改为))",
    re.I,
)

_MAX_HISTORICAL_HEAD_BODY_CHARS = 500
_MAX_PINNED_RULINGS = 3


def _extract_unquoted_prose(content: Any) -> str:
    if not isinstance(content, str) or not content.strip():
        return ""
    lines = [
        _INLINE_CODE_SPAN_RE.sub(" ", ln).strip()
        for ln in user_words.markdown_unquoted_lines(content)
    ]
    return "\n".join(ln for ln in lines if ln).strip()


_CODEX_OPTION_REPLY_RE = re.compile(
    r"^<send_user_message_question_reply>([\s\S]+?)</send_user_message_question_reply>$",
    re.I,
)
_CLAUDE_QUOTED_QA_PAIR_RE = re.compile(r'"(?:[^"\\]|\\.)*"\s*=\s*"((?:[^"\\]|\\.)*)"')
_OPTION_ANSWER_PREFIX_RE = re.compile(r"^(?:回答|答案|选择|user\s+selected|answer|selected)\s*[:：]\s*(.+)$", re.I)
_OPTION_QUESTION_PREFIX_RE = re.compile(r"^(?:问题|question)\s*[:：]", re.I)
_OPTION_QMARK_KV_RE = re.compile(r"^.+?[?？]\s*[:：]\s*(.+)$")


def _extract_ask_option_answers(plain: str) -> List[str]:
    """兼容 AGY / Codex / Claude 真实 ask_question_answer 格式，抽取非空回答值列表。"""
    text = plain.strip()
    if not text:
        return []
    m_cx = _CODEX_OPTION_REPLY_RE.fullmatch(text)
    if m_cx:
        text = m_cx.group(1).strip()
        if not text:
            return []
    raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if raw_lines and raw_lines[0].startswith("【选项框回答") and raw_lines[0].endswith("】"):
        raw_lines = raw_lines[1:]
    body = "\n".join(raw_lines).strip()
    if not body:
        return []

    # 兼容 Claude 字符串格式：'"Proceed?"="No"' 或 '"Q1"="No", "Q2"="Cancel".'
    qa_matches = list(_CLAUDE_QUOTED_QA_PAIR_RE.finditer(body))
    if qa_matches:
        residual = _CLAUDE_QUOTED_QA_PAIR_RE.sub("", body)
        if not residual.strip(" ,，;；.。"):
            vals = [m.group(1).replace('\\"', '"').strip() for m in qa_matches]
            return [v for v in vals if v]

    # 若正文包含显式“回答/Answer：”行，则跳过单独的“问题/Question：”引导行
    has_explicit_answer_line = any(_OPTION_ANSWER_PREFIX_RE.match(ln) for ln in raw_lines)
    answers: List[str] = []
    for ln in raw_lines:
        item = re.sub(r"^(?:[-*+]\s+|\d+[.)、]\s*)", "", ln).strip()
        if not item:
            continue
        if has_explicit_answer_line and _OPTION_QUESTION_PREFIX_RE.match(item):
            continue
        m_ans = _OPTION_ANSWER_PREFIX_RE.match(item)
        if m_ans:
            val = m_ans.group(1).strip()
            if val:
                answers.append(val)
            continue
        m_qkv = _OPTION_QMARK_KV_RE.match(item)
        if m_qkv:
            val = m_qkv.group(1).strip()
            if val:
                answers.append(val)
            continue
        if "：" in item:
            _, _, rhs = item.partition("：")
            val = rhs.strip()
            if val:
                answers.append(val)
                continue
        answers.append(item)
    return answers


def _extract_cited_step(plain: str) -> Optional[int]:
    if not plain:
        return None
    action_matches = list(_ACTION_BOUND_STEP_RE.finditer(plain))
    if action_matches:
        raw = action_matches[-1].group(1) or action_matches[-1].group(2)
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    cleaned = _REF_ONLY_STEP_RE.sub(" ", plain)
    matches = list(_CITED_STEP_RE.finditer(cleaned))
    if not matches:
        matches = list(_CITED_STEP_RE.finditer(plain))
    if not matches:
        return None
    raw = matches[-1].group(1) or matches[-1].group(2)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _classify_latest_user_turn(words: List[Dict[str, Any]]) -> Tuple[str, Optional[int]]:
    """对最新用户轮次做来源与语义分级：返回 (stance, cited_step)，stance 为 confirm/reject/neutral。"""
    if not words:
        return "neutral", None
    latest_item = words[-1]
    if not isinstance(latest_item, dict):
        return "neutral", None
    if latest_item.get("truncated") or latest_item.get("provenance_verified") is False:
        return "neutral", None
    plain = _extract_unquoted_prose(latest_item.get("content"))
    if not plain:
        return "neutral", None
    is_option = latest_item.get("kind") == "ask_question_answer"
    option_answers = _extract_ask_option_answers(plain) if is_option else []
    eval_text = ("\n".join(option_answers).strip() or plain) if is_option else plain
    cited_step = _extract_cited_step(eval_text)
    if _TURN_OVERTURN_OR_REJECT_RE.search(eval_text):
        return "reject", cited_step
    if is_option and option_answers and all(_NEGATIVE_OPTION_RE.match(ans.strip()) for ans in option_answers):
        return "neutral", cited_step
    if _NEGATIVE_OPTION_RE.match(eval_text.strip()):
        return "neutral", cited_step
    if _TURN_NEGATED_CONFIRM_RE.search(eval_text):
        return "neutral", cited_step
    if eval_text.rstrip().endswith(("?", "？")):
        return "neutral", cited_step
    if is_option:
        if len(plain) <= 240:
            return "confirm", cited_step
        return "neutral", cited_step
    if len(plain) <= 200 and (
        _PURE_SHORT_CONFIRM_RE.fullmatch(plain) or _PROPOSAL_REFERENTIAL_CONFIRM_RE.search(plain)
    ):
        return "confirm", cited_step
    return "neutral", cited_step


def _is_short_referential_user_turn(words: List[Dict[str, Any]]) -> bool:
    return _classify_latest_user_turn(words)[0] == "confirm"


def _is_verified_ruling_turn(word: Dict[str, Any]) -> bool:
    if not isinstance(word, dict):
        return False
    if word.get("truncated") or word.get("provenance_verified") is False:
        return False
    if word.get("kind") == "ask_question_answer":
        return True
    plain = _extract_unquoted_prose(word.get("content"))
    if not plain:
        return False
    return bool(_EXPLICIT_RULING_LANDMARK_RE.search(plain))


def _format_inline_assistant_anchor_section(
    assistant_archive_path: Optional[Path],
    assistant_window: Optional[Dict[str, Any]],
    words: List[Dict[str, Any]],
    max_chars: int = 520,
) -> str:
    if not assistant_archive_path or not isinstance(assistant_window, dict):
        return ""
    replies = [r for r in (assistant_window.get("replies") or []) if isinstance(r, dict)]
    if not replies or max_chars < 140:
        return ""
    w_start = int(assistant_window.get("window_start_step", 0))
    w_end = int(assistant_window.get("window_end_step", 0))
    fb_tag = "，回退前窗口末条" if assistant_window.get("fallback_prior_window") else ""
    stance, cited_step = _classify_latest_user_turn(words)

    if stance == "reject":
        lines = [
            "【本压缩窗口助手回复归档（历史留痕指针；最新用户指令已否决/纠正旧方案，旧大纲已折叠）】",
            f"文件：{assistant_archive_path}（窗口 Step {w_start}→{w_end}，共 {len(replies)} 条{fb_tag}；严禁视作现行指令）",
        ]
        rendered = "\n\n" + "\n".join(lines)
        if len(rendered) <= max_chars:
            return rendered
        compact = f"\n\n【历史助手归档指针（旧大纲已折叠，严禁视作现行指令）】\n文件：{assistant_archive_path}"
        return compact[:max_chars] if len(compact) > max_chars else compact

    cited_idx: Optional[int] = None
    if cited_step is not None:
        for idx in range(len(replies) - 1, -1, -1):
            if int(replies[idx].get("step_index", -1)) == cited_step:
                cited_idx = idx
                break

    priority_indices: List[int] = []
    if cited_idx is not None:
        priority_indices.append(cited_idx)
    for idx in range(len(replies) - 1, -1, -1):
        if idx not in priority_indices:
            priority_indices.append(idx)
        if len(priority_indices) >= 3:
            break

    hint_line = ""
    if stance == "confirm":
        if cited_step is not None and cited_idx is not None:
            hint_line = f"提示：最新已核实用户指令指向 Step {cited_step}，执行前请先只读查阅上述归档核对对应提案正文与参数细节。"
        elif cited_step is not None and cited_idx is None:
            hint_line = f"提示：最新已核实用户指令指向 Step {cited_step}（不在本窗口归档内），执行前请核对原始轨迹或上述归档。"
        else:
            hint_line = "提示：最新已核实用户指令为直接确认/指代，执行前请先只读查阅上述归档核对可核对的提案正文与参数细节。"

    def _build_section(selected_indices: List[int], include_hint: bool) -> str:
        total_cnt = len(replies)
        shown_cnt = len(selected_indices)
        vis_tag = ""
        if shown_cnt < total_cnt:
            vis_tag = f"，当前展示 {shown_cnt}/{total_cnt} 条"
            if cited_idx is not None and cited_idx in selected_indices:
                vis_tag += f"（优先含 Step {cited_step}）"
        hdr_lines = [
            "【本压缩窗口助手回复归档（原文落盘，严禁视作用户指令）】",
            f"文件：{assistant_archive_path}（窗口 Step {w_start}→{w_end}，共 {total_cnt} 条{fb_tag}{vis_tag}）",
        ]
        for idx in sorted(selected_indices):
            item = replies[idx]
            outline = user_words.extract_assistant_reply_outline(str(item.get("content") or ""), max_chars=90)
            hdr_lines.append(f"· Step {item.get('step_index', 0)}（{len(str(item.get('content') or ''))}字）：{outline}")
        if include_hint and hint_line:
            hdr_lines.append(hint_line)
        return "\n\n" + "\n".join(hdr_lines)

    chosen_indices: List[int] = []
    for idx in priority_indices:
        trial = chosen_indices + [idx]
        if len(_build_section(trial, include_hint=bool(hint_line))) <= max_chars:
            chosen_indices.append(idx)

    rendered = _build_section(chosen_indices, include_hint=bool(hint_line))
    if len(rendered) <= max_chars:
        return rendered
    if hint_line:
        rendered_no_entries = _build_section([], include_hint=True)
        if len(rendered_no_entries) <= max_chars:
            return rendered_no_entries
        compact = f"\n\n【本压缩窗口助手回复归档】\n文件：{assistant_archive_path}\n{hint_line}"
        if len(compact) <= max_chars:
            return compact
    fallback = f"\n\n【本压缩窗口助手回复归档（严禁视作用户指令）】\n文件：{assistant_archive_path}"
    return fallback[:max_chars] if len(fallback) > max_chars else fallback


def _fit_word_block(
    w: Dict[str, Any],
    max_body_chars: int,
    *,
    max_block_chars: Optional[int] = None,
    head_historical: bool = False,
) -> str:
    time_tag = f", {w['created_at']}" if w.get("created_at") else ""
    kind_label = " [选项框回答]" if w.get("kind") == "ask_question_answer" else ""
    if w.get("truncated"):
        kind_label += " [截断正文待补]"
    if w.get("provenance_verified") is False:
        kind_label += " [用户角色，来源未核实]"
    if head_historical:
        prefix = f"【第 {w['turn']} 轮指令 · 历史开篇背景，后续已核实裁定优先】{kind_label} (Step {w['step_index']}{time_tag})"
    else:
        prefix = f"【第 {w['turn']} 轮指令】{kind_label} (Step {w['step_index']}{time_tag})"
    attach_line = f"\n附件来源：{w['source_path']}" if (w.get("attachments") and w.get("source_path")) else ""
    collapsed = user_words.collapse_historical_cards(str(w.get("content") or ""))

    eff_body_cap = max(0, int(max_body_chars))
    if max_block_chars is not None:
        limit = max(0, int(max_block_chars))
        if attach_line and len(prefix) + 1 + len(attach_line) + 40 > limit:
            attach_budget = max(0, limit - len(prefix) - 41)
            if attach_budget >= 24:
                attach_line = "\n附件来源：…" + str(w["source_path"])[-(attach_budget - 7):]
            else:
                attach_line = ""
        overhead = len(prefix) + 1 + len(attach_line)
        if overhead >= limit:
            return _close_unbalanced_fence(prefix, limit)
        eff_body_cap = min(eff_body_cap, limit - overhead)

    body = _truncate_single_item(collapsed, w["turn"], eff_body_cap)
    block = f"{prefix}\n{body}{attach_line}"
    if max_block_chars is not None and len(block) > max_block_chars:
        return _close_unbalanced_fence(block, max_block_chars)
    return block


def _format_omitted_interval(
    words: List[Dict[str, Any]],
    start_idx: int,
    end_idx: int,
    *,
    compact: bool = False,
) -> str:
    count = end_idx - start_idx + 1
    start_turn = words[start_idx]["turn"]
    end_turn = words[end_idx]["turn"]
    if compact:
        if count == 1:
            return f"...（省第 {start_turn} 轮）..."
        return f"...（省第 {start_turn}～{end_turn} 轮）..."
    if count == 1:
        return f"...（第 {start_turn} 轮共 1 条历史指令因上下文预算省略内联；请按 R9 查阅归档）..."
    return f"...（第 {start_turn}～{end_turn} 轮共 {count} 条历史指令因上下文预算省略内联；请按 R9 查阅归档）..."


def _render_selected_words(
    header_text: str,
    words: List[Dict[str, Any]],
    selected_map: Dict[int, str],
    *,
    compact_omit: bool = False,
) -> str:
    if not words:
        return header_text
    ordered = sorted(selected_map)
    if not ordered:
        return header_text + _format_omitted_interval(words, 0, len(words) - 1, compact=compact_omit)
    parts: List[str] = []
    cursor = 0
    for idx in ordered:
        if idx > cursor:
            parts.append(_format_omitted_interval(words, cursor, idx - 1, compact=compact_omit))
        parts.append(selected_map[idx])
        cursor = idx + 1
    if cursor < len(words):
        parts.append(_format_omitted_interval(words, cursor, len(words) - 1, compact=compact_omit))
    return header_text + "\n\n".join(parts)


def _trim_header_to_budget(header_lines: List[str], max_chars: int) -> str:
    full = "\n".join(header_lines) + "\n\n"
    if len(full) <= max_chars:
        return full
    if max_chars <= 16:
        return full[:max(0, max_chars)]
    archive_idx = next(
        (i for i, ln in enumerate(header_lines) if ln.startswith(("归档位置：", "本会话用户原话文件："))),
        None,
    )
    # 归档路径行最高优先：放得下则完整保留再附标题/R9；单行超限时优先保留尾部路径（含文件名），绝不让标题/R9 挤掉归档入口
    if archive_idx is not None:
        raw_arch = header_lines[archive_idx]
        if len(raw_arch) + 2 <= max_chars:
            chosen_indices = [archive_idx]
            for cand_idx in (0, len(header_lines) - 1):
                if cand_idx < 0 or cand_idx >= len(header_lines) or cand_idx in chosen_indices:
                    continue
                trial = sorted(chosen_indices + [cand_idx])
                if len("\n".join(header_lines[i] for i in trial)) + 2 <= max_chars:
                    chosen_indices = trial
            return "\n".join(header_lines[i] for i in sorted(chosen_indices)) + "\n\n"
        prefix, sep, path_part = raw_arch.partition("：")
        if sep and max_chars > len(prefix) + 6:
            title_line = header_lines[0] if archive_idx != 0 and header_lines else ""
            if title_line and len(title_line) + 1 + len(prefix) + 30 + 2 <= max_chars:
                tail_room = max_chars - len(title_line) - 1 - len(prefix) - 4
                return f"{title_line}\n{prefix}：…{path_part[-tail_room:]}\n\n"
            tail_room = max_chars - len(prefix) - 4
            return f"{prefix}：…{path_part[-tail_room:]}\n\n"
    chosen_indices = []
    for cand_idx in (0, len(header_lines) - 1):
        if cand_idx < 0 or cand_idx >= len(header_lines) or cand_idx in chosen_indices:
            continue
        trial = sorted(chosen_indices + [cand_idx])
        if len("\n".join(header_lines[i] for i in trial)) + 2 <= max_chars:
            chosen_indices = trial
    if chosen_indices:
        return "\n".join(header_lines[i] for i in sorted(chosen_indices)) + "\n\n"
    return full[: max_chars - 3] + "…\n\n"


def build_compaction_system_message(
    words: List[Dict[str, Any]],
    saved_md_path: Optional[Path],
    trigger_reason: str,
    *,
    archive_status: str = "已保存可提取记录",
    issues: Optional[List[str]] = None,
    source_paths: Optional[List[str]] = None,
    header: str = "",
    subagent_returns: Optional[List[Dict[str, Any]]] = None,
    assistant_archive_path: Optional[Path] = None,
    assistant_window: Optional[Dict[str, Any]] = None,
    client: str = "",
    policy: Optional[Dict[str, Any]] = None,
    project_anchors_block: str = "",
) -> str:
    """构造带动态预算上限保护、课题顶层三行锚点置顶与归档文件指针的原话回溯消息"""
    cfg = policy if isinstance(policy, dict) else _resolve_loader_policy(client)
    raw_total_cap = int(cfg["inline_total_chars"])
    anchor_prefix = ""
    if project_anchors_block and project_anchors_block.strip():
        max_anchor_chars = max(200, min(1400, raw_total_cap // 3))
        closed_anchor = _close_unbalanced_fence(project_anchors_block.strip(), max_anchor_chars)
        if len(closed_anchor) + 120 <= raw_total_cap:
            anchor_prefix = closed_anchor + "\n\n"
    total_cap = max(80, raw_total_cap - len(anchor_prefix))
    user_item_cap = int(cfg["inline_user_item_chars"])
    archive_str = str(saved_md_path) if saved_md_path else "未保存归档文件"
    total_turns = len(words)
    recent_returns = list(subagent_returns or [])

    if header:
        header_lines = header.splitlines()
        if recent_returns:
            header_lines.append(f"最近子代理返回摘要：{len(recent_returns)} 条（已附于归档末尾）")
    else:
        sub_note = f"，附最近 {len(recent_returns)} 条子代理返回摘要" if recent_returns else ""
        header_lines = [
            f"【系统原话回溯】会话经过压缩或恢复（触发源：{trigger_reason}）。",
            f"归档位置：{archive_str}",
            f"归档状态：{archive_status}。本次提取 {total_turns} 条记录{sub_note}。",
        ]
    if source_paths:
        header_lines.append("原始轨迹：" + "、".join(source_paths[:2]))
        if len(source_paths) > 2:
            header_lines.append(f"另有 {len(source_paths) - 2} 个分段，参见校验清单。")
    if issues:
        detail = "、".join(issues)
        header_lines.append(f"缺口信息：{detail[:1100]}" + ("…（其余缺口见日志或归档）" if len(detail) > 1100 else ""))
    header_lines.append("请按全局规则 R9 核对原始轨迹、归档状态及用户最新裁定，汇报现状后继续。")

    # 有用户原话时，先按总预算比例为主消息（含归档入口与最新用户指令）保留底线预算，
    # 严防子代理或助手尾部区块在紧预算下把最新用户轮挤空成省略提示。
    archive_line_len = next(
        (len(ln) + 2 for ln in header_lines if ln.startswith(("归档位置：", "本会话用户原话文件："))),
        0,
    )
    if words:
        min_primary_budget = min(total_cap, max(220, int(total_cap * 0.55), min(total_cap, archive_line_len + 120)))
        trailing_budget = max(0, total_cap - min_primary_budget)
    else:
        trailing_budget = total_cap

    subagent_section = _format_inline_subagent_section(recent_returns, cfg, max_total_chars=trailing_budget)
    rem_trailing = max(0, trailing_budget - len(subagent_section))
    asst_cap = min(560, max(0, total_cap // 4), rem_trailing)
    assistant_section = _format_inline_assistant_anchor_section(
        assistant_archive_path, assistant_window, words, max_chars=asst_cap
    )
    trailing_section = subagent_section + assistant_section
    words_total_budget = max(0, total_cap - len(trailing_section))

    if words:
        min_latest_slot = min(max(96, words_total_budget // 2), max(0, words_total_budget - 40))
        desired_header_budget = max(60, words_total_budget - min_latest_slot)
        if archive_line_len and archive_line_len <= max(0, words_total_budget - 80):
            desired_header_budget = max(desired_header_budget, archive_line_len + 2)
        header_budget = min(words_total_budget, desired_header_budget)
    else:
        header_budget = words_total_budget
    header_text = _trim_header_to_budget(header_lines, header_budget)

    def _merge_preserving_subagents(words_part: str) -> str:
        if len(words_part) + len(trailing_section) <= total_cap:
            merged = words_part + trailing_section
            body = _close_unbalanced_fence(merged, total_cap) if _unclosed_markdown_fence(merged) else merged
            return anchor_prefix + body
        if trailing_section and words_total_budget >= 80:
            compressed_words = _close_unbalanced_fence(words_part, words_total_budget)
            merged = compressed_words + trailing_section
            body = _close_unbalanced_fence(merged, total_cap) if (len(merged) > total_cap or _unclosed_markdown_fence(merged)) else merged
            return anchor_prefix + body
        return anchor_prefix + _close_unbalanced_fence(words_part + trailing_section, total_cap)

    if not words:
        return _merge_preserving_subagents(header_text)

    normal_blocks = [_fit_word_block(w, user_item_cap) for w in words]
    joined_all = "\n\n".join(normal_blocks)
    if len(header_text) + len(joined_all) <= words_total_budget:
        return _merge_preserving_subagents(header_text + joined_all)

    # 超出总预算时（三端共用）：
    # 1. 优先确保最新用户指令必留（即使极紧预算或单条超预算也按实拟合，绝不被挤成纯省略提示）；
    # 2. 其次保留少量最新已核实裁定轮次（含选项框回答与显式路标）；
    # 3. 再纳入压缩至 ≤500 字的第 1 轮历史开篇背景（加注后续已核实裁定优先）；
    # 4. 最后按逆序回填近期上下文，所有跨区间省略均按实列示，严守字符上限与围栏闭合。
    n = len(words)
    selected: Dict[int, str] = {}
    compact_omit = False

    def _fits(cand_map: Dict[int, str], *, use_compact: Optional[bool] = None) -> bool:
        flag = compact_omit if use_compact is None else use_compact
        return len(_render_selected_words(header_text, words, cand_map, compact_omit=flag)) <= words_total_budget

    # 1) 最新用户指令（idx = n - 1）
    last_idx = n - 1
    trial_last = {last_idx: normal_blocks[last_idx]}
    if _fits(trial_last):
        selected[last_idx] = normal_blocks[last_idx]
    else:
        empty_len = len(_render_selected_words(header_text, words, {last_idx: ""}, compact_omit=False))
        avail_last = max(0, words_total_budget - empty_len)
        if avail_last < 64 and n > 1:
            compact_omit = True
            empty_len = len(_render_selected_words(header_text, words, {last_idx: ""}, compact_omit=True))
            avail_last = max(0, words_total_budget - empty_len)
        if avail_last > 0:
            selected[last_idx] = _fit_word_block(words[last_idx], user_item_cap, max_block_chars=avail_last)

    # 2) 少量已核实裁定轮次（最新优先，排除已选末轮与历史第 1 轮）
    ruling_indices = [i for i in range(1, last_idx) if _is_verified_ruling_turn(words[i])]
    pinned_rulings = 0
    for r_idx in reversed(ruling_indices):
        if pinned_rulings >= _MAX_PINNED_RULINGS:
            break
        trial = dict(selected)
        trial[r_idx] = normal_blocks[r_idx]
        if _fits(trial):
            selected[r_idx] = normal_blocks[r_idx]
            pinned_rulings += 1
            continue
        probe = dict(selected)
        probe[r_idx] = ""
        avail_ruling = words_total_budget - len(_render_selected_words(header_text, words, probe, compact_omit=compact_omit))
        if avail_ruling >= 200:
            fitted_ruling = _fit_word_block(words[r_idx], user_item_cap, max_block_chars=avail_ruling)
            trial_fit = dict(selected)
            trial_fit[r_idx] = fitted_ruling
            if _fits(trial_fit):
                selected[r_idx] = fitted_ruling
                pinned_rulings += 1

    # 3) 仅作历史背景的第 1 轮（压缩至 ≤500 字正文并标注后续已核实裁定优先）
    if n >= 2 and 0 not in selected:
        head_body_cap = min(user_item_cap, _MAX_HISTORICAL_HEAD_BODY_CHARS)
        head_block = _fit_word_block(words[0], head_body_cap, head_historical=True)
        trial_head = dict(selected)
        trial_head[0] = head_block
        if _fits(trial_head):
            selected[0] = head_block
        else:
            probe_head = dict(selected)
            probe_head[0] = ""
            avail_head = words_total_budget - len(_render_selected_words(header_text, words, probe_head, compact_omit=compact_omit))
            if avail_head >= 160:
                fitted_head = _fit_word_block(words[0], head_body_cap, max_block_chars=avail_head, head_historical=True)
                trial_head_fit = dict(selected)
                trial_head_fit[0] = fitted_head
                if _fits(trial_head_fit):
                    selected[0] = fitted_head

    # 4) 逆序回填近期轮次（跳过已入选的裁定轮次）
    for idx in range(last_idx - 1, 0, -1):
        if idx in selected:
            continue
        trial = dict(selected)
        trial[idx] = normal_blocks[idx]
        if _fits(trial):
            selected[idx] = normal_blocks[idx]
        else:
            break

    words_rendered = _render_selected_words(header_text, words, selected, compact_omit=compact_omit)
    return _merge_preserving_subagents(words_rendered)


# ⑤ Antigravity 恢复流程与兼容入口

_WORKFLOW_RECOVERY_MAX_CHARS = 4800


def _load_session_read_plan_pointer(session_id: str, state_dir: Path) -> Optional[Dict[str, Any]]:
    """跨三端（Antigravity / Codex / Claude）统一查找绑定本会话的轻量阅读分片计划指针。"""
    if not session_id or not user_words.valid_session_id(session_id):
        return None
    safe_sid = re.sub(r"[^A-Za-z0-9._-]+", "_", session_id.strip())
    if not safe_sid:
        return None
    bases = [state_dir]
    if state_dir.name == "session-context":
        bases.append(state_dir.parent)
    for base in bases:
        ptr = base / "dispatch_plans" / "read_plans" / f"session_{safe_sid}_latest.json"
        if not ptr.is_file() or ptr.is_symlink():
            continue
        data = user_words._read_state_json(ptr)
        if isinstance(data, dict) and data.get("report_file"):
            return data
    return None


def _render_heavy_completions_block(completions: List[Dict[str, Any]], *, compact: bool = False) -> str:
    lines = ["【待汇报重负载完工账单】"]
    for entry in completions:
        head = (
            "运行：" + str(entry.get("run_id"))
            + "；全部成功：" + str(entry.get("all_succeeded"))
            + "；回执：" + str(entry.get("receipt_file") or "未记录")
        )
        if entry.get("reconcile_file"):
            rec_sum = str(entry.get("reconcile_summary") or "").strip()
            head += "；机械对账：" + str(entry["reconcile_file"]) + (f"（{rec_sum}）" if rec_sum else "")
        lines.append(head)
        if not compact:
            for stream in entry.get("streams", []):
                lines.append("流：" + str(stream.get("stream_id")) + "；引擎：" + str(stream.get("engine"))
                             + "；模型：" + str(stream.get("model")) + "；成功：" + str(stream.get("succeeded"))
                             + "；状态：" + str(stream.get("status")) + "；Token："
                             + json.dumps(stream.get("token_usage"), ensure_ascii=False, sort_keys=True))
        lines.append("Token 汇总：" + json.dumps(entry.get("token_usage_summary"), ensure_ascii=False, sort_keys=True))
    return "\n".join(lines)


def _workflow_recovery_blocks(session_id: str, state_dir: Path, ticket=None, *, max_chars: int = _WORKFLOW_RECOVERY_MAX_CHARS) -> List[str]:
    """专项待批票据按 R9 独立完整保留；完工账单（含机械对账链接）与活跃阅读计划指针受确定性字符上限保护防膨胀。"""
    ticket_blocks: List[str] = []
    if isinstance(ticket, list):
        pending_tickets = [item for item in ticket if isinstance(item, dict)]
    elif isinstance(ticket, dict):
        pending_tickets = [ticket]
    else:
        pending_tickets = user_words.find_session_pending_tickets(session_id, state_dir)
    for pending_ticket in pending_tickets:
        ticket_blocks.append(user_words.render_pending_workflow_block(pending_ticket))

    completions = user_words.load_unreported_heavy_completions(session_id, state_dir)
    comp_block = _render_heavy_completions_block(completions, compact=False) if completions else ""

    read_ptr_block = ""
    read_ptr = _load_session_read_plan_pointer(session_id, state_dir)
    if read_ptr:
        summary_short = str(read_ptr.get("summary_line") or "").strip()[:140]
        read_ptr_block = (
            f"【活跃读前分片计划】{summary_short}；清单：{read_ptr['report_file']}"
            + (f"（计划 JSON：{read_ptr['plan_json_file']}）" if read_ptr.get("plan_json_file") else "")
        )

    aux_blocks: List[str] = []
    if comp_block:
        aux_blocks.append(comp_block)
    if read_ptr_block:
        aux_blocks.append(read_ptr_block)

    cap = max(1200, int(max_chars or _WORKFLOW_RECOVERY_MAX_CHARS))
    if aux_blocks and sum(len(b) for b in aux_blocks) > cap:
        # 完工账单与阅读指针超上限时先折叠逐路冗余 JSON，仅保留运行号、成败、回执与机械对账链接
        compact_aux: List[str] = []
        if completions:
            compact_aux.append(_render_heavy_completions_block(completions, compact=True))
        if read_ptr_block:
            compact_aux.append(read_ptr_block)
        if sum(len(b) for b in compact_aux) <= cap:
            aux_blocks = compact_aux
        else:
            trimmed: List[str] = []
            used = 0
            for blk in compact_aux:
                rem = cap - used
                if rem <= 120:
                    break
                if len(blk) <= rem:
                    trimmed.append(blk)
                    used += len(blk)
                else:
                    suffix = "\n…（完工账单与阅读指针已按安全上限折叠，完整明细请直接查阅上述磁盘回执/对账表文件）"
                    trimmed.append(blk[: max(0, rem - len(suffix))] + suffix)
                    used = cap
                    break
            aux_blocks = trimmed

    return ticket_blocks + aux_blocks


MAX_TRANSIENT_ARCHIVE_RETRIES = 3

_ARCHIVE_CID_RE = re.compile(r"^- \*\*Conversation ID\*\*:\s*`([^`]+)`\s*$", re.M)
_ARCHIVE_COUNT_RE = re.compile(r"^- \*\*累计指令轮数\*\*:\s*(\d+)\s*$", re.M)
_ARCHIVE_SUBAGENT_COUNT_RE = re.compile(r"^- \*\*最近子代理返回摘要数\*\*:\s*(\d+)\s*$", re.M)
_ARCHIVE_TURN_HDR_RE = re.compile(r"^## 第 (\d+) 轮指令 \[Step (-?\d+)\](.*)$")


def _build_archive_coverage(
    conversation_id: str,
    words: List[Dict[str, Any]],
    *,
    source_identity: Optional[List[int]] = None,
    has_issues: bool = False,
    file_sha256: str = "",
) -> Dict[str, Any]:
    """为提取出的用户原话构建按稳定步骤/类型/正文指纹对账的覆盖基线。"""
    records: List[Dict[str, Any]] = []
    occ_counts: Dict[Tuple[int, str], int] = {}
    for w in words:
        step_idx = int(w.get("step_index", -1))
        kind = str(w.get("kind") or "user_input")
        occ = occ_counts.get((step_idx, kind), 0)
        occ_counts[(step_idx, kind)] = occ + 1
        body = "\n".join(str(w.get("content") or "").splitlines()).strip()
        sha = hashlib.sha256(body.encode("utf-8", errors="replace")).hexdigest()[:16]
        records.append(
            {
                "id": f"{step_idx}:{kind}:{occ}",
                "step": step_idx,
                "kind": kind,
                "sha": sha,
                "complete": not bool(w.get("truncated")),
                "verified": bool(body) and (w.get("provenance_verified") is not False),
            }
        )
    return {
        "version": 1,
        "conversationId": conversation_id,
        "fileSha256": file_sha256,
        "sourceIdentity": list(source_identity) if isinstance(source_identity, list) else [],
        "hasIssues": bool(has_issues),
        "records": records,
    }


_VALID_ARCHIVE_RECORD_KINDS = frozenset({"user_input", "ask_question_answer", "subagent_message"})
_HEX16_RE = re.compile(r"^[0-9a-f]{16}$")


def _is_valid_cached_coverage(
    saved_cov: Any,
    conversation_id: str,
    disk_sha: str,
    *,
    expected_count: Optional[int] = None,
) -> bool:
    """严格校验缓存的 archiveCoverage 结构；拒绝空/缺项/字段类型非法的缓存。"""
    if not isinstance(saved_cov, dict):
        return False
    if saved_cov.get("conversationId") != conversation_id or saved_cov.get("fileSha256") != disk_sha:
        return False
    src_id = saved_cov.get("sourceIdentity", [])
    if not isinstance(src_id, list) or len(src_id) not in (0, 2) or any(type(v) is not int for v in src_id):
        return False
    records = saved_cov.get("records")
    if not isinstance(records, list) or not records:
        return False
    if expected_count is not None and (expected_count <= 0 or len(records) != expected_count):
        return False
    occ_counts: Dict[Tuple[int, str], int] = {}
    for rec in records:
        if not isinstance(rec, dict):
            return False
        rid = rec.get("id")
        step = rec.get("step")
        kind = rec.get("kind")
        sha = rec.get("sha")
        if (
            not isinstance(rid, str)
            or not rid
            or type(step) is not int
            or not isinstance(kind, str)
            or kind not in _VALID_ARCHIVE_RECORD_KINDS
            or not isinstance(sha, str)
            or not _HEX16_RE.fullmatch(sha)
            or type(rec.get("complete")) is not bool
            or type(rec.get("verified")) is not bool
        ):
            return False
        occ = occ_counts.get((step, kind), 0)
        occ_counts[(step, kind)] = occ + 1
        if rid != f"{step}:{kind}:{occ}":
            return False
    return True


def _has_archive_separator_before(lines: List[str], idx: int) -> bool:
    return idx >= 3 and lines[idx - 3] == "" and lines[idx - 2] == "---" and lines[idx - 1] == ""


def _has_archive_turn_body_after(lines: List[str], idx: int) -> bool:
    if idx + 1 >= len(lines):
        return False
    nxt = lines[idx + 1]
    if nxt == "":
        return True
    return nxt.startswith("来源分段：`") and idx + 2 < len(lines) and lines[idx + 2] == ""


def _records_from_archive_chain(
    lines: List[str],
    chain: List[Tuple[int, int, int, str]],
    end_idx: int,
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    occ_counts: Dict[Tuple[int, str], int] = {}
    for pos, (line_idx, _turn_num, step_idx, rest) in enumerate(chain):
        next_idx = chain[pos + 1][0] if pos + 1 < len(chain) else end_idx
        if "[选项框回答]" in rest:
            kind = "ask_question_answer"
        elif "[父代理任务]" in rest:
            kind = "subagent_message"
        else:
            kind = "user_input"
        complete = "[截断正文待补]" not in rest
        verified_tag = "[用户角色，来源未核实]" not in rest

        body_lines = list(lines[line_idx + 1 : next_idx])
        if body_lines and body_lines[0].startswith("来源分段："):
            body_lines.pop(0)
        if body_lines and body_lines[0] == "":
            body_lines.pop(0)
        if body_lines and body_lines[-1] == "":
            body_lines.pop()
        if body_lines and body_lines[-1] == "---":
            body_lines.pop()
            if body_lines and body_lines[-1] == "":
                body_lines.pop()
        body = "\n".join(body_lines).strip()
        occ = occ_counts.get((step_idx, kind), 0)
        occ_counts[(step_idx, kind)] = occ + 1
        records.append(
            {
                "id": f"{step_idx}:{kind}:{occ}",
                "step": step_idx,
                "kind": kind,
                "sha": hashlib.sha256(body.encode("utf-8", errors="replace")).hexdigest()[:16],
                "complete": complete,
                "verified": bool(body) and verified_tag,
            }
        )
    return records


_STRICT_ARCHIVE_TURN_REST_RE = re.compile(
    r"^(?: \[选项框回答\]| \[父代理任务\])?(?: \[截断正文待补\])?(?: \[用户角色，来源未核实\])?(?: \([^()\n]+\))?$"
)
_ARCHIVE_TURN_TS_RE = re.compile(r" \([^()\n]+\)$")


def _parse_archive_turn_meta(rest: str) -> Tuple[str, bool, bool]:
    if "[选项框回答]" in rest:
        kind = "ask_question_answer"
    elif "[父代理任务]" in rest:
        kind = "subagent_message"
    else:
        kind = "user_input"
    complete = "[截断正文待补]" not in rest
    verified_tag = "[用户角色，来源未核实]" not in rest
    return kind, complete, verified_tag


def _record_from_archive_segment(
    lines: List[str],
    line_idx: int,
    next_idx: int,
    step_idx: int,
    rest: str,
    occ: int,
) -> Dict[str, Any]:
    kind, complete, verified_tag = _parse_archive_turn_meta(rest)
    body = _extract_archive_turn_body(lines, line_idx, next_idx)
    return {
        "id": f"{step_idx}:{kind}:{occ}",
        "step": step_idx,
        "kind": kind,
        "sha": hashlib.sha256(body.encode("utf-8", errors="replace")).hexdigest()[:16],
        "complete": complete,
        "verified": bool(body) and verified_tag,
    }


def _record_compatible_with_cand_cov(
    rec: Dict[str, Any],
    cand_by_id: Dict[str, Dict[str, Any]],
    *,
    allow_unverified_skip: bool = True,
    allow_unverified_records: bool = True,
) -> bool:
    if not rec.get("verified", True):
        if not allow_unverified_records:
            return False
        if allow_unverified_skip:
            return True
        cand_rec = cand_by_id.get(rec["id"])
        return bool(cand_rec is not None and cand_rec.get("sha") == rec.get("sha"))
    cand_rec = cand_by_id.get(rec["id"])
    if cand_rec is None or not cand_rec.get("verified", True):
        return False
    if rec.get("complete", True):
        return bool(cand_rec.get("complete", True) and cand_rec.get("sha") == rec.get("sha"))
    return bool(cand_rec.get("complete", True) or cand_rec.get("sha") == rec.get("sha"))


def _sort_turn_candidates(
    cands: List[Tuple[int, int, int, str]],
    first_has_ts: bool,
) -> List[Tuple[int, int, int, str]]:
    """按严格外层格式与时间戳特征排序候选，并优先尝试较后行号（防正文内早出现的伪造头挤占配额）。"""
    strict_cands = [c for c in cands if _STRICT_ARCHIVE_TURN_REST_RE.fullmatch(c[3])]
    pool = strict_cands if strict_cands else list(cands)
    return sorted(
        pool,
        key=lambda c: (
            0 if _STRICT_ARCHIVE_TURN_REST_RE.fullmatch(c[3]) else 1,
            0 if (bool(_ARCHIVE_TURN_TS_RE.search(c[3])) == first_has_ts) else 1,
            -c[0],
        ),
    )


def _collect_archive_chains(
    by_turn: Dict[int, List[Tuple[int, int, int, str]]],
    first_cand: Tuple[int, int, int, str],
    declared_count: int,
    *,
    max_chains: int = 16,
) -> Tuple[List[List[Tuple[int, int, int, str]]], bool]:
    """迭代式有界回溯收集行号严格递增且 step_index 非递减的外层轮次链，彻底消除长会话 RecursionError。"""
    if declared_count <= 1:
        return [[first_cand]], False
    first_has_ts = bool(_ARCHIVE_TURN_TS_RE.search(first_cand[3]))
    sorted_by_turn: Dict[int, List[Tuple[int, int, int, str]]] = {
        t: _sort_turn_candidates(cands, first_has_ts)
        for t, cands in by_turn.items()
    }
    valid_chains: List[List[Tuple[int, int, int, str]]] = []
    acc: List[Tuple[int, int, int, str]] = [first_cand]
    stack: List[Tuple[int, int]] = [(2, 0)]
    visits = 0
    max_visits = max(declared_count * 16, 4096)
    budget_exceeded = False
    while stack and len(valid_chains) < max_chains:
        if visits >= max_visits:
            budget_exceeded = True
            break
        turn_num, cand_pos = stack[-1]
        cands = sorted_by_turn.get(turn_num) or ()
        prev_line, _, prev_step, _ = acc[-1]
        descended = False
        while cand_pos < len(cands):
            cand = cands[cand_pos]
            cand_pos += 1
            visits += 1
            if visits > max_visits:
                budget_exceeded = True
                break
            if cand[0] > prev_line and cand[2] >= prev_step:
                stack[-1] = (turn_num, cand_pos)
                if turn_num == declared_count:
                    valid_chains.append(acc + [cand])
                    if len(valid_chains) >= max_chains:
                        break
                else:
                    acc.append(cand)
                    stack.append((turn_num + 1, 0))
                    descended = True
                    break
        if budget_exceeded:
            break
        if not descended:
            stack.pop()
            if stack:
                acc.pop()
    return valid_chains, budget_exceeded


def _collect_archive_chains_guided(
    lines: List[str],
    by_turn: Dict[int, List[Tuple[int, int, int, str]]],
    first_cand: Tuple[int, int, int, str],
    declared_count: int,
    cand_cov: Dict[str, Any],
    end_candidates_fn: Any,
    *,
    require_unclosed_fence: bool = False,
    allow_unverified_records: bool = True,
    max_matches: int = 2,
) -> Tuple[List[List[Dict[str, Any]]], bool]:
    """基于 cand_cov 逐段实时剪枝的迭代式链匹配：以 O(N) 消除多轮伪造头引发的 2^k 组合爆炸。"""
    cand_records = cand_cov.get("records") or []
    cand_by_id = {r["id"]: r for r in cand_records if isinstance(r, dict) and r.get("id")}
    cand_step_kinds = {
        (r["step"], r["kind"])
        for r in cand_records
        if isinstance(r, dict) and r.get("verified", True)
    }
    cand_all_step_kinds = {
        (r["step"], r["kind"])
        for r in cand_records
        if isinstance(r, dict) and r.get("step") is not None and r.get("kind")
    }

    def _try_finalize(
        chain_cands: List[Tuple[int, int, int, str]],
        prefix_recs: List[Dict[str, Any]],
        occ_counts: Dict[Tuple[int, str], int],
    ) -> Optional[List[Dict[str, Any]]]:
        last_line, _lt, last_step, last_rest = chain_cands[-1]
        last_kind, _, _ = _parse_archive_turn_meta(last_rest)
        last_occ = occ_counts.get((last_step, last_kind), 0)
        for end_idx in end_candidates_fn(chain_cands):
            if require_unclosed_fence and not _chain_has_unclosed_fence(lines, chain_cands, end_idx):
                continue
            last_rec = _record_from_archive_segment(lines, last_line, end_idx, last_step, last_rest, last_occ)
            if _record_compatible_with_cand_cov(
                last_rec,
                cand_by_id,
                allow_unverified_skip=False,
                allow_unverified_records=allow_unverified_records,
            ):
                return prefix_recs + [last_rec]
        return None

    if declared_count <= 1:
        hit = _try_finalize([first_cand], [], {})
        return ([hit] if hit is not None else []), False

    first_has_ts = bool(_ARCHIVE_TURN_TS_RE.search(first_cand[3]))
    pruned_by_turn: Dict[int, List[Tuple[int, int, int, str]]] = {}
    for t in range(2, declared_count + 1):
        raw_cands = by_turn.get(t) or []
        kept: List[Tuple[int, int, int, str]] = []
        for c in raw_cands:
            c_kind, _, c_vtag = _parse_archive_turn_meta(c[3])
            if c_vtag:
                if (c[2], c_kind) in cand_step_kinds:
                    kept.append(c)
            elif allow_unverified_records and (c[2], c_kind) in cand_all_step_kinds:
                kept.append(c)
        if not kept:
            return [], False
        pruned_by_turn[t] = _sort_turn_candidates(kept, first_has_ts)

    matched_records: List[List[Dict[str, Any]]] = []
    acc_cands: List[Tuple[int, int, int, str]] = [first_cand]
    acc_recs: List[Dict[str, Any]] = []
    occ_counts: Dict[Tuple[int, str], int] = {}
    occ_history: List[Tuple[int, str]] = []
    stack: List[Tuple[int, int]] = [(2, 0)]
    visits = 0
    max_visits = max(declared_count * 64, 8192)
    budget_exceeded = False

    while stack and len(matched_records) < max_matches:
        if visits >= max_visits:
            budget_exceeded = True
            break
        turn_num, cand_pos = stack[-1]
        cands = pruned_by_turn.get(turn_num) or ()
        prev_line, _, prev_step, prev_rest = acc_cands[-1]
        prev_kind, _, _ = _parse_archive_turn_meta(prev_rest)
        prev_occ = occ_counts.get((prev_step, prev_kind), 0)
        descended = False
        while cand_pos < len(cands):
            cand = cands[cand_pos]
            cand_pos += 1
            visits += 1
            if visits > max_visits:
                budget_exceeded = True
                break
            if not (cand[0] > prev_line and cand[2] >= prev_step):
                continue
            prev_rec = _record_from_archive_segment(lines, prev_line, cand[0], prev_step, prev_rest, prev_occ)
            if not _record_compatible_with_cand_cov(
                prev_rec,
                cand_by_id,
                allow_unverified_skip=False,
                allow_unverified_records=allow_unverified_records,
            ):
                continue
            stack[-1] = (turn_num, cand_pos)
            occ_key = (prev_step, prev_kind)
            occ_counts[occ_key] = prev_occ + 1
            if turn_num == declared_count:
                hit = _try_finalize(acc_cands + [cand], acc_recs + [prev_rec], occ_counts)
                occ_counts[occ_key] = prev_occ
                if hit is not None:
                    matched_records.append(hit)
                    if len(matched_records) >= max_matches:
                        break
            else:
                acc_cands.append(cand)
                acc_recs.append(prev_rec)
                occ_history.append(occ_key)
                stack.append((turn_num + 1, 0))
                descended = True
                break
        if budget_exceeded:
            break
        if not descended:
            stack.pop()
            if stack:
                acc_cands.pop()
                acc_recs.pop()
                popped_key = occ_history.pop()
                occ_counts[popped_key] = occ_counts.get(popped_key, 1) - 1
                if occ_counts[popped_key] <= 0:
                    occ_counts.pop(popped_key, None)
    return matched_records, budget_exceeded


def _extract_archive_turn_body(lines: List[str], line_idx: int, next_idx: int) -> str:
    body_lines = list(lines[line_idx + 1 : next_idx])
    if body_lines and body_lines[0].startswith("来源分段："):
        body_lines.pop(0)
    if body_lines and body_lines[0] == "":
        body_lines.pop(0)
    if body_lines and body_lines[-1] == "":
        body_lines.pop()
    if body_lines and body_lines[-1] == "---":
        body_lines.pop()
        if body_lines and body_lines[-1] == "":
            body_lines.pop()
    return "\n".join(body_lines).strip()


def _chain_has_unclosed_fence(
    lines: List[str],
    chain: List[Tuple[int, int, int, str]],
    end_idx: int,
) -> bool:
    for pos, (line_idx, _t, _s, _r) in enumerate(chain):
        next_idx = chain[pos + 1][0] if pos + 1 < len(chain) else end_idx
        if _unclosed_markdown_fence(_extract_archive_turn_body(lines, line_idx, next_idx)):
            return True
    return False


def _is_structural_subagent_appendix_header(
    lines: List[str],
    idx: int,
    declared_subagent_count: int,
) -> bool:
    expected_prefix = f"## 附：最近子代理返回摘要（最近 {declared_subagent_count} 条"
    return (
        lines[idx].startswith(expected_prefix)
        and lines[idx].endswith("采纳前须按 R6 核对原文件或子代理日志）")
        and idx + 2 < len(lines)
        and lines[idx + 1] == ""
        and lines[idx + 2].startswith("### 1. ")
    )


def _resolve_fallback_end_idx(
    lines: List[str],
    subagent_hdrs: List[int],
    last_turn_line: int,
    declared_subagent_count: Optional[int],
) -> int:
    if declared_subagent_count is None or declared_subagent_count <= 0:
        return len(lines)
    after_last = [idx for idx in subagent_hdrs if idx > last_turn_line]
    if not after_last:
        return len(lines)
    structural = [idx for idx in after_last if _is_structural_subagent_appendix_header(lines, idx, declared_subagent_count)]
    if structural:
        return structural[-1]
    expected_prefix = f"## 附：最近子代理返回摘要（最近 {declared_subagent_count} 条"
    exact = [idx for idx in after_last if lines[idx].startswith(expected_prefix)]
    return exact[-1] if exact else after_last[-1]


def _candidate_end_indices(
    lines: List[str],
    subagent_hdrs: List[int],
    last_turn_line: int,
    declared_subagent_count: Optional[int],
) -> List[int]:
    if declared_subagent_count is None or declared_subagent_count <= 0:
        return [len(lines)]
    after_last = [idx for idx in subagent_hdrs if idx > last_turn_line]
    if not after_last:
        return [len(lines)]
    primary = _resolve_fallback_end_idx(lines, subagent_hdrs, last_turn_line, declared_subagent_count)
    ordered = [primary]
    for idx in reversed(after_last):
        if idx not in ordered:
            ordered.append(idx)
    return ordered


def _is_blocked_by_closed_fence(
    lines: List[str],
    closed_fences: List[Tuple[int, int]],
    idx: int,
) -> bool:
    """判断行号 idx 是否严格落在一个已闭合代码围栏内部且切分会孤立该围栏闭合行（制造伪未闭合围栏）。"""
    for open_idx, close_idx in closed_fences:
        if not (open_idx < idx < close_idx):
            continue
        inner_fence = ""
        for j in range(idx + 1, close_idx):
            fm = user_words.MARKDOWN_FENCE_RE.match(lines[j])
            if inner_fence:
                if fm and fm[1][0] == inner_fence[0] and len(fm[1]) >= len(inner_fence) and not fm[2].strip():
                    inner_fence = ""
            elif fm:
                inner_fence = fm[1]
        close_m = user_words.MARKDOWN_FENCE_RE.match(lines[close_idx])
        closed_by_inner = bool(
            inner_fence
            and close_m
            and close_m[1][0] == inner_fence[0]
            and len(close_m[1]) >= len(inner_fence)
            and not close_m[2].strip()
        )
        if not closed_by_inner:
            return True
    return False


def _scan_archive_turn_candidates(
    lines: List[str],
    first_turn_idx: int,
    declared_count: int,
    *,
    respect_fences: bool,
    blocked_closed_fences: Optional[List[Tuple[int, int]]] = None,
) -> Tuple[Dict[int, List[Tuple[int, int, int, str]]], int, bool, List[int], bool, List[Tuple[int, int]]]:
    by_turn: Dict[int, List[Tuple[int, int, int, str]]] = {}
    end_idx = len(lines)
    subagent_hdrs: List[int] = []
    fence = ""
    fence_open_idx = -1
    any_fence_seen = False
    closed_fences: List[Tuple[int, int]] = []
    for idx in range(first_turn_idx, len(lines)):
        line = lines[idx]
        if respect_fences:
            f_match = user_words.MARKDOWN_FENCE_RE.match(line)
            if fence:
                if f_match and f_match[1][0] == fence[0] and len(f_match[1]) >= len(fence) and not f_match[2].strip():
                    closed_fences.append((fence_open_idx, idx))
                    fence = ""
                    fence_open_idx = -1
                continue
            if f_match:
                any_fence_seen = True
                fence = f_match[1]
                fence_open_idx = idx
                continue
        elif blocked_closed_fences and _is_blocked_by_closed_fence(lines, blocked_closed_fences, idx):
            continue
        if line.startswith("## 附：最近子代理返回摘要（") and _has_archive_separator_before(lines, idx):
            # 不在此提前 break：若用户正文引用了同名子代理附录标题，后续合法外层轮次头仍须被扫描识别。
            subagent_hdrs.append(idx)
            continue
        hdr_m = _ARCHIVE_TURN_HDR_RE.match(line)
        if (
            hdr_m
            and _has_archive_separator_before(lines, idx)
            and _has_archive_turn_body_after(lines, idx)
        ):
            t_num = int(hdr_m.group(1))
            if 1 <= t_num <= declared_count:
                by_turn.setdefault(t_num, []).append((idx, t_num, int(hdr_m.group(2)), hdr_m.group(3)))
    return by_turn, end_idx, any_fence_seen, subagent_hdrs, bool(fence), closed_fences


def _parse_existing_archive_coverage(
    existing_path: Path,
    conversation_id: str,
    disk_sha: str,
    *,
    raw_bytes: Optional[bytes] = None,
    cand_cov: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """从磁盘已有 *_user_words.md 重建可对账覆盖基线；结合外层格式帧、迭代回溯与未闭合围栏回退防正文粘贴碰撞。"""
    try:
        text = raw_bytes.decode("utf-8-sig") if raw_bytes is not None else existing_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return {"unreconcilable": True, "transientReadError": True, "readError": str(exc), "fileSha256": disk_sha}
    except UnicodeError:
        return {"unreconcilable": True, "fileSha256": disk_sha}
    lines = text.splitlines()
    # 先定位第 1 轮结构性起行，提取头部 Conversation ID 与声明轮数
    first_turn_idx: Optional[int] = None
    for idx, line in enumerate(lines):
        hdr_m = _ARCHIVE_TURN_HDR_RE.match(line)
        if hdr_m and int(hdr_m.group(1)) == 1 and _has_archive_separator_before(lines, idx) and _has_archive_turn_body_after(lines, idx):
            first_turn_idx = idx
            break
    if first_turn_idx is None:
        return {"unreconcilable": True, "fileSha256": disk_sha}

    header_text = "\n".join(lines[:first_turn_idx])
    cid_m = _ARCHIVE_CID_RE.search(header_text)
    cnt_m = _ARCHIVE_COUNT_RE.search(header_text)
    if not cid_m or not cnt_m or cid_m.group(1) != conversation_id:
        return {"unreconcilable": True, "fileSha256": disk_sha}
    declared_count = int(cnt_m.group(1))
    if declared_count <= 0:
        return {"unreconcilable": True, "fileSha256": disk_sha}
    sub_cnt_m = _ARCHIVE_SUBAGENT_COUNT_RE.search(header_text)
    declared_sub_cnt = int(sub_cnt_m.group(1)) if sub_cnt_m else None
    has_issues = "- 归档状态：存在缺口，未核实完整性" in header_text

    def _build_ok(recs: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "version": 1,
            "conversationId": conversation_id,
            "fileSha256": disk_sha,
            "sourceIdentity": [],
            "hasIssues": has_issues,
            "records": recs,
            "reconciledFromDisk": True,
        }

    # Pass 1：严格围栏扫描（围栏正常闭合时完全屏蔽代码块内伪造轮次头，且不在正文引用子代理附录处误截断）
    by_turn, _, any_fence_seen, pass1_sub_hdrs, ended_in_fence, pass1_closed_fences = _scan_archive_turn_candidates(
        lines, first_turn_idx, declared_count, respect_fences=True
    )
    # 末轮未闭合代码围栏吞掉子代理附录时，独立采集所有带外层分隔线的子代理附录头供 Pass 1 链定位附录边界
    raw_sub_hdrs: List[int] = []
    if declared_sub_cnt and declared_sub_cnt > 0 and ended_in_fence:
        raw_sub_hdrs = [
            idx
            for idx in range(first_turn_idx, len(lines))
            if lines[idx].startswith("## 附：最近子代理返回摘要（")
            and _has_archive_separator_before(lines, idx)
            and not _is_blocked_by_closed_fence(lines, pass1_closed_fences, idx)
        ]

    def _pass1_end_candidates(chain: List[Tuple[int, int, int, str]]) -> List[int]:
        last_line = chain[-1][0]
        cands = _candidate_end_indices(lines, pass1_sub_hdrs, last_line, declared_sub_cnt)
        if (
            declared_sub_cnt
            and declared_sub_cnt > 0
            and cands == [len(lines)]
            and raw_sub_hdrs
            and _chain_has_unclosed_fence(lines, chain, len(lines))
        ):
            return _candidate_end_indices(lines, raw_sub_hdrs, last_line, declared_sub_cnt)
        return cands

    def _pass1_primary_end(chain: List[Tuple[int, int, int, str]]) -> int:
        return _pass1_end_candidates(chain)[0]

    pass1_has_all = not any(t not in by_turn for t in range(1, declared_count + 1))
    pass1_first = [c for c in by_turn.get(1, []) if c[0] == first_turn_idx] if pass1_has_all else []

    # 优先在 cand_cov 存在时走线性剪枝引导匹配，根治 2^k 多轮伪造头挤占 max_chains 配额
    if isinstance(cand_cov, dict) and pass1_first:
        guided_hits, guided_exceeded = _collect_archive_chains_guided(
            lines,
            by_turn,
            pass1_first[0],
            declared_count,
            cand_cov,
            _pass1_end_candidates,
            allow_unverified_records=has_issues,
        )
        if not guided_exceeded and len(guided_hits) == 1:
            return _build_ok(guided_hits[0])
        if len(guided_hits) >= 2:
            return {"unreconcilable": True, "fileSha256": disk_sha}

    used_unclosed_fence_fallback = False
    fallback_subagent_hdrs: List[int] = []
    valid_chains: List[List[Tuple[int, int, int, str]]] = []
    budget_exceeded = False

    if pass1_first:
        valid_chains, budget_exceeded = _collect_archive_chains(by_turn, pass1_first[0], declared_count)

    # Pass 2：仅当严格围栏扫描实际因未闭合围栏吞掉后续轮次头或附录而无唯一闭合链时，才做有界回退；
    # 严禁在 Pass 1 已找到唯一合法外层链且无未闭合围栏时仅因短候选不匹配就退回 Pass 2 拆开闭合围栏内部示例。
    pass1_has_unverified = any(
        not _parse_archive_turn_meta(c[3])[2]
        for ch in valid_chains
        for c in ch
    )
    need_pass2 = (
        any_fence_seen
        and (
            not valid_chains
            or budget_exceeded
            or (
                declared_sub_cnt is not None
                and declared_sub_cnt > 0
                and ended_in_fence
                and all(_pass1_primary_end(ch) == len(lines) for ch in valid_chains)
            )
            or (
                ended_in_fence
                and (
                    pass1_has_unverified
                    or (len(valid_chains) >= 2 and isinstance(cand_cov, dict))
                )
            )
        )
    )
    if need_pass2:
        fb_by_turn, _, _, fallback_subagent_hdrs, _, _ = _scan_archive_turn_candidates(
            lines,
            first_turn_idx,
            declared_count,
            respect_fences=False,
            blocked_closed_fences=pass1_closed_fences,
        )
        if not any(t not in fb_by_turn for t in range(1, declared_count + 1)):
            fb_first_cands = [c for c in fb_by_turn[1] if c[0] == first_turn_idx]
            if fb_first_cands:
                def _pass2_end_candidates(chain: List[Tuple[int, int, int, str]]) -> List[int]:
                    return _candidate_end_indices(lines, fallback_subagent_hdrs, chain[-1][0], declared_sub_cnt)

                if isinstance(cand_cov, dict):
                    fb_guided, fb_g_exceeded = _collect_archive_chains_guided(
                        lines,
                        fb_by_turn,
                        fb_first_cands[0],
                        declared_count,
                        cand_cov,
                        _pass2_end_candidates,
                        require_unclosed_fence=True,
                        allow_unverified_records=has_issues,
                    )
                    if not fb_g_exceeded and len(fb_guided) == 1:
                        return _build_ok(fb_guided[0])
                    if len(fb_guided) >= 2:
                        return {"unreconcilable": True, "fileSha256": disk_sha}

                fb_chains, fb_exceeded = _collect_archive_chains(fb_by_turn, fb_first_cands[0], declared_count)
                if fb_chains and not fb_exceeded:
                    # 仅保留确实包含未闭合代码围栏的轮次链，防止正常闭合围栏内的伪造头绕过保护
                    filtered_chains = [
                        chain
                        for chain in fb_chains
                        if _chain_has_unclosed_fence(
                            lines,
                            chain,
                            _resolve_fallback_end_idx(lines, fallback_subagent_hdrs, chain[-1][0], declared_sub_cnt),
                        )
                    ]
                    if filtered_chains:
                        valid_chains = filtered_chains
                        budget_exceeded = False
                        used_unclosed_fence_fallback = True

    if budget_exceeded or not valid_chains:
        return {"unreconcilable": True, "fileSha256": disk_sha}

    def _chain_end(chain: List[Tuple[int, int, int, str]]) -> int:
        if used_unclosed_fence_fallback:
            return _resolve_fallback_end_idx(lines, fallback_subagent_hdrs, chain[-1][0], declared_sub_cnt)
        return _pass1_primary_end(chain)

    if len(valid_chains) == 1:
        chosen_records = _records_from_archive_chain(lines, valid_chains[0], _chain_end(valid_chains[0]))
    elif isinstance(cand_cov, dict):
        # 存在多条合法链（如第 1 轮正文粘贴了完整 5 行伪分节帧）时，仅当唯一一条链的全部记录（禁止未核实标签免检）均与候选指纹逐条匹配时才确认
        cand_records_mc = cand_cov.get("records") or []
        cand_by_id_mc = {r["id"]: r for r in cand_records_mc if isinstance(r, dict) and r.get("id")}
        matched_records: List[List[Dict[str, Any]]] = []
        for chain in valid_chains:
            recs = _records_from_archive_chain(lines, chain, _chain_end(chain))
            if all(
                _record_compatible_with_cand_cov(
                    r, cand_by_id_mc, allow_unverified_skip=False, allow_unverified_records=has_issues
                )
                for r in recs
            ):
                matched_records.append(recs)
        if len(matched_records) != 1:
            return {"unreconcilable": True, "fileSha256": disk_sha}
        chosen_records = matched_records[0]
    else:
        return {"unreconcilable": True, "fileSha256": disk_sha}

    return _build_ok(chosen_records)


def _resolve_existing_archive_coverage(
    existing_path: Path,
    conversation_id: str,
    state: Dict[str, Any],
    *,
    cand_cov: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    if not existing_path.is_file():
        return None
    try:
        raw_bytes = existing_path.read_bytes()
    except OSError as exc:
        return {"unreconcilable": True, "transientReadError": True, "readError": str(exc), "fileSha256": ""}
    disk_sha = hashlib.sha256(raw_bytes).hexdigest()
    head_preview = raw_bytes[:4096].decode("utf-8-sig", errors="replace")
    cnt_m = _ARCHIVE_COUNT_RE.search(head_preview)
    disk_declared_count = int(cnt_m.group(1)) if cnt_m else None
    saved_cov = state.get("archiveCoverage")
    if (
        disk_declared_count is not None
        and _is_valid_cached_coverage(saved_cov, conversation_id, disk_sha, expected_count=disk_declared_count)
    ):
        return saved_cov
    return _parse_existing_archive_coverage(
        existing_path, conversation_id, disk_sha, raw_bytes=raw_bytes, cand_cov=cand_cov
    )


def _compare_archive_coverage(
    existing_cov: Dict[str, Any],
    cand_cov: Dict[str, Any],
) -> Tuple[bool, bool, str]:
    """核验候选记录是否逐条保留旧归档中的已核实记录，并返回 (covers, improved, reason)。"""
    if existing_cov.get("unreconcilable"):
        return False, False, "旧归档无法对账"
    old_records = existing_cov.get("records") or []
    cand_records = cand_cov.get("records") or []
    cand_by_id = {r["id"]: r for r in cand_records}
    old_verified_ids = set()
    old_complete_ids = set()
    for old_rec in old_records:
        if not old_rec.get("verified", True):
            continue
        rid = old_rec["id"]
        old_verified_ids.add(rid)
        if old_rec.get("complete", True):
            old_complete_ids.add(rid)
        cand_rec = cand_by_id.get(rid)
        if cand_rec is None:
            return False, False, f"候选遗漏旧已核实记录 {rid}"
        if not cand_rec.get("verified", True):
            return False, False, f"候选降级旧已核实记录 {rid}"
        if old_rec.get("complete", True):
            if not cand_rec.get("complete", True) or cand_rec.get("sha") != old_rec.get("sha"):
                return False, False, f"旧已核实完整记录 {rid} 被截断或正文变化"
        elif not cand_rec.get("complete", True) and cand_rec.get("sha") != old_rec.get("sha"):
            return False, False, f"旧截断记录 {rid} 指纹异常变化"

    cand_verified_ids = {r["id"] for r in cand_records if r.get("verified", True)}
    cand_complete_ids = {r["id"] for r in cand_records if r.get("verified", True) and r.get("complete", True)}
    added_verified = len(cand_verified_ids - old_verified_ids)
    completed_truncated = len(cand_complete_ids - old_complete_ids)
    improved = (added_verified > 0) or (completed_truncated > 0)
    return True, improved, ""


def _describe_preserved_archive_status(existing_cov: Optional[Dict[str, Any]], reason: str) -> str:
    if not existing_cov or existing_cov.get("unreconcilable"):
        return f"保留已有归档（范围无法对账），本次未覆盖（{reason}）"
    count = len(existing_cov.get("records") or [])
    scope = f"第 1～{count} 轮" if count > 0 else "0 轮"
    return f"保留已有归档（已保存 {scope}），本次未覆盖（{reason}）"


def _pending_source_change_flags(
    pending: Dict[str, Any],
    signatures: List[List[int]],
) -> Tuple[bool, bool, bool, bool, bool, bool]:
    """计算 pendingArchive 相对当前源签名的变更特征：(tp_changed, full_changed, tp_identity_changed, tp_shrunk, tp_grew, is_save_failure)。"""
    old_signatures = pending.get("sources")
    old_tp_sig = old_signatures[0] if isinstance(old_signatures, list) and len(old_signatures) >= 1 else None
    old_full_sig = old_signatures[1] if isinstance(old_signatures, list) and len(old_signatures) >= 2 else None
    full_changed = old_full_sig is not None and old_full_sig != signatures[1]
    tp_changed = old_tp_sig is not None and old_tp_sig != signatures[0]
    tp_identity_changed = bool(
        isinstance(old_tp_sig, list)
        and len(old_tp_sig) >= 2
        and isinstance(signatures[0], list)
        and len(signatures[0]) >= 2
        and old_tp_sig[:2] != signatures[0][:2]
    )
    tp_shrunk = bool(
        isinstance(old_tp_sig, list)
        and len(old_tp_sig) >= 3
        and isinstance(signatures[0], list)
        and len(signatures[0]) >= 3
        and signatures[0][2] < old_tp_sig[2]
    )
    tp_grew = bool(
        isinstance(old_tp_sig, list)
        and len(old_tp_sig) >= 3
        and isinstance(signatures[0], list)
        and len(signatures[0]) >= 3
        and signatures[0][2] > old_tp_sig[2]
    )
    raw_issues = pending.get("issues") if isinstance(pending.get("issues"), list) else []
    if "saveFailure" in pending:
        is_save_failure = bool(pending.get("saveFailure"))
    else:
        is_save_failure = any(
            ("保存原话归档失败" in str(item) or "读取已有原话归档暂时失败" in str(item))
            for item in raw_issues
        )
    return tp_changed, full_changed, tp_identity_changed, tp_shrunk, tp_grew, is_save_failure


def _should_retry_pending_archive(
    pending: Dict[str, Any],
    signatures: List[List[int]],
    retry_interval_sec: int,
) -> bool:
    """静止缺口不周期性空转；仅在物理源换 inode/重写/修复、全文变化或瞬态失败有界退避窗口内触发复核。"""
    if not pending:
        return False
    tp_changed, full_changed, tp_identity_changed, tp_shrunk, tp_grew, is_save_failure = (
        _pending_source_change_flags(pending, signatures)
    )
    raw_issues = pending.get("issues") if isinstance(pending.get("issues"), list) else []
    if "unresolvedSteps" in pending:
        has_unresolved = bool(pending.get("unresolvedSteps"))
    else:
        has_unresolved = any("截断正文待补" in str(item) for item in raw_issues)
    has_preserved_gap = bool(pending.get("preservedReason"))
    if "transientFailure" in pending:
        has_transient = bool(pending.get("transientFailure"))
    else:
        has_transient = any(
            any(kw in str(item) for kw in ("提取时轨迹发生变化", "读取", "保存原话归档失败", "未能解析", "缺少步骤对象"))
            for item in raw_issues
        )

    if pending.get("sourceReset"):
        return True
    if has_unresolved and (full_changed or tp_identity_changed):
        return True
    if has_preserved_gap and (tp_identity_changed or tp_changed or full_changed):
        return True
    if has_transient:
        if tp_identity_changed or full_changed or tp_shrunk:
            return True
        if (not is_save_failure) and tp_grew:
            return True
        retry_count = pending.get("retryCount", 0)
        retry_count = retry_count if isinstance(retry_count, int) and retry_count >= 0 else 0
        last_scan = pending.get("checkedAt", 0)
        last_scan = last_scan if isinstance(last_scan, (float, int)) else 0
        if retry_count < MAX_TRANSIENT_ARCHIVE_RETRIES and (time.time() - last_scan >= retry_interval_sec):
            return True
    return False


def _handle_context_locked(conversation_id: str, event_name: str, explicit_source: str,
                           transcript_path: Path, state_dir: Path, logs_dir: Path,
                           payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    state_file = state_dir / f"{conversation_id}_compaction.json"
    state = _load_compaction_state(state_file, conversation_id)

    state_changed = _scan_transcript_incrementally(transcript_path, state)

    latest_cp = int(state.get("latestCheckpointStep", -1))
    last_injected_cp = int(state.get("lastInjectedCheckpointStep", -1))
    has_user_input = bool(state.get("hasExplicitUserInput", False))

    # 子代理会话（无显式人类 USER_INPUT）不执行主会话原话注入与长会话交接门禁，但首轮单次注入课题三行锚点
    if not has_user_input:
        sub_injected_steps: List[Dict[str, Any]] = []
        if not state.get("initialAnchorsInjected", False):
            sub_ws = _extract_payload_workspace_roots(payload)
            sub_anchors = user_words.load_project_anchors_block(sub_ws, state_dir, conversation_id)
            if sub_anchors:
                state["initialAnchorsInjected"] = True
                state_changed = True
                sub_injected_steps.append({"systemMessage": {"systemMessage": sub_anchors}})
        if state_changed:
            user_words.atomic_write_json(state_file, state)
        if event_name == "PreInvocation" and (state_dir / f"{conversation_id}_repeat_guard.json").is_file():
            try:
                import reply_repeat_guard  # noqa: E402

                # 轨迹重置后可能还没有新用户行，仍需清理旧轨迹的待决记录。
                reply_repeat_guard.refresh_pending_empty(
                    payload or {}, transcript_path, state_dir, logs_dir, conversation_id, "antigravity",
                )
            except ImportError:
                pass
        return {"injectSteps": sub_injected_steps}

    pending_tickets = user_words.find_session_pending_tickets(conversation_id, state_dir)
    # Antigravity 专属长会话“原子收口 + 交接停机”硬门禁评估（懒加载以保持 --client codex 零依赖隔离）
    _agy_m, _agy_e = _extract_runtime_model_and_effort("antigravity", payload)
    import handoff_gate  # noqa: E402

    try:
        gate_res = handoff_gate.evaluate_pre_invocation_locked(
            conversation_id=conversation_id,
            event_name=event_name,
            state_dir=state_dir,
            compaction_state=state,
            transcript_path=transcript_path,
            payload=payload,
            model_name=_agy_m,
            effort=_agy_e,
        )
    except (ValueError, TypeError, OSError) as exc:
        log_event(f"{event_name}:handoff_gate_error", conversation_id, f"交接门禁状态异常，继续原话恢复（{exc}）")
        gate_res = {"phase": "normal", "advisoryNotice": None, "mandateMessage": None}
    agy_policy = _resolve_loader_policy("antigravity", _agy_m, _agy_e)
    trigger_reason: Optional[str] = None
    pending = state.get("pendingArchive")
    pending = pending if isinstance(pending, dict) else {}
    signatures = _agy_source_signatures(transcript_path)
    if latest_cp > last_injected_cp:
        trigger_reason = f"CHECKPOINT step #{latest_cp}"
    elif explicit_source in ("compact", "compaction") and state.get("lastExplicitCompact") != signatures[0]:
        trigger_reason = f"explicit {explicit_source}"
    elif explicit_source == "resume" and state.get("lastExplicitResume") != signatures[0]:
        trigger_reason = "explicit resume"
    elif pending and _should_retry_pending_archive(pending, signatures, int(agy_policy["archive_retry_interval_sec"])):
        trigger_reason = "原话归档缺口复核"

    injected_blocks: List[str] = []

    if trigger_reason:
        _, pend_full_changed, pend_id_changed, pend_tp_shrunk, pend_tp_grew, pend_was_save_failure = (
            _pending_source_change_flags(pending, signatures)
            if pending
            else (False, False, False, False, False, False)
        )
        retry_reset_source = bool(
            pending.get("sourceReset")
            or pend_id_changed
            or pend_full_changed
            or pend_tp_shrunk
            or ((not pend_was_save_failure) and pend_tp_grew)
        )

        session_binding = _transcript_adapter.verify_agy_transcript_session(transcript_path, conversation_id)
        agy_session_mismatch = bool(session_binding.mismatch)
        cur_identity = signatures[0][:2] if signatures and len(signatures[0]) >= 2 else []
        existing = state_dir / f"{conversation_id}_user_words.md"

        if agy_session_mismatch:
            archive = {"words": [], "subagent_returns": [], "assistant_window": None,
                       "unresolved_steps": [], "unverified_answers": [], "issues": []}
            words = []
            subagent_returns = []
            unresolved_steps = []
            unverified_answers = []
            raw_extract_issues = []
            preserve_reason = session_binding.reason or "轨迹会话标识不匹配"
            issues = [preserve_reason]
            after_signatures = _agy_source_signatures(transcript_path)
            signatures_stable = after_signatures == signatures
            transient_failure = False
            cand_cov = _build_archive_coverage(
                conversation_id, [], source_identity=cur_identity, has_issues=True
            )
            existing_cov = _resolve_existing_archive_coverage(existing, conversation_id, state)
            should_save = False
            archive_identity_refresh_only = False
        else:
            # 确证发生新的上下文压缩或可修复缺口复核：提取纯净用户原话与最近子代理返回摘要（严格与人类原话分区）
            archive = user_words.extract_agy_archive(str(transcript_path), include_subagent_msgs=False, policy=agy_policy)
            words = archive["words"]
            subagent_returns = archive.get("subagent_returns") or []
            unresolved_steps = list(archive["unresolved_steps"])
            unverified_answers = list(archive["unverified_answers"])
            raw_extract_issues = list(archive["issues"])
            issues = list(raw_extract_issues)
            if unresolved_steps:
                issues.append(f"以下步骤的截断正文待补：{unresolved_steps}")
            for step_idx in unverified_answers:
                issues.append(f"步骤 {step_idx} 的选项回答来源未核实")
            after_signatures = _agy_source_signatures(transcript_path)
            signatures_stable = after_signatures == signatures
            if not signatures_stable:
                after_binding = _transcript_adapter.verify_agy_transcript_session(
                    transcript_path, conversation_id, use_cache=False
                )
                if after_binding.mismatch:
                    session_binding = after_binding
                    agy_session_mismatch = True
                    archive = {"words": [], "subagent_returns": [], "assistant_window": None,
                               "unresolved_steps": [], "unverified_answers": [], "issues": []}
                    words = []
                    subagent_returns = []
                    unresolved_steps = []
                    unverified_answers = []
                    raw_extract_issues = []
                    preserve_reason = after_binding.reason or "轨迹会话标识不匹配"
                    issues = [preserve_reason]
                    transient_failure = False
                    cand_cov = _build_archive_coverage(
                        conversation_id, [], source_identity=cur_identity, has_issues=True
                    )
                    existing_cov = _resolve_existing_archive_coverage(existing, conversation_id, state)
                    should_save = False
                    archive_identity_refresh_only = False
                else:
                    issues.append("提取时轨迹发生变化，待再次核对")
            if not agy_session_mismatch:
                if not words:
                    issues.append("未提取到可归档的用户输入")

                transient_failure = (not signatures_stable) or bool(raw_extract_issues)
                cand_cov = _build_archive_coverage(
                    conversation_id, words, source_identity=cur_identity, has_issues=bool(issues)
                )
                existing_cov = _resolve_existing_archive_coverage(existing, conversation_id, state, cand_cov=cand_cov)
                if isinstance(existing_cov, dict) and existing_cov.get("transientReadError"):
                    transient_failure = True
                    read_err = str(existing_cov.get("readError") or "OSError")
                    issues.append(f"读取已有原话归档暂时失败（{read_err}），待重试")

                # 落盘判断与是否重复提示严格解耦：
                # 1) 已有归档时，须满足签名前后一致、旧档可对账且逐条保留旧已核实记录；
                #    物理文件身份变化时，核实会话绑定后改以逐条来源覆盖证明连续性（未证实绑定或会话不匹配时仍保守留旧档）；
                # 2) 有缺口时，只要候选新增已核实记录或同条数补全迟到正文，即使本次属同缺口复核也必须更新磁盘归档；
                # 3) 仅在磁盘写入成功后才提交 archiveCoverage（含文件摘要）、archiveComplete 与 lastArchivedCheckpointStep。
                should_save = False
                preserve_reason = ""
                archive_identity_refresh_only = False
                if not words:
                    preserve_reason = "本次未提取到可归档记录"
                elif not existing.is_file():
                    should_save = True
                else:
                    old_identity = existing_cov.get("sourceIdentity") if isinstance(existing_cov, dict) else []
                    transcript_replaced = bool(old_identity and cur_identity and old_identity != cur_identity)
                    if not signatures_stable:
                        preserve_reason = "提取时轨迹发生变化"
                    elif transcript_replaced and (session_binding is None or not session_binding.bound):
                        preserve_reason = (
                            session_binding.reason
                            if (session_binding is not None and session_binding.reason)
                            else "轨迹文件已替换"
                        )
                    else:
                        covers, improved, cover_reason = _compare_archive_coverage(existing_cov or {"unreconcilable": True}, cand_cov)
                        if not covers:
                            preserve_reason = cover_reason
                        elif not issues:
                            should_save = (
                                improved
                                or bool(existing_cov and existing_cov.get("hasIssues"))
                                or trigger_reason != "原话归档缺口复核"
                                or bool(existing_cov and existing_cov.get("reconciledFromDisk"))
                                or transcript_replaced
                                or latest_cp > int(state.get("lastArchivedCheckpointStep", -1))
                            )
                            if not should_save:
                                preserve_reason = "已有归档已是最新完整版本"
                        else:
                            should_save = improved
                            if not should_save:
                                preserve_reason = "本次提取存在缺口且未新增或补全已核实记录"
                                if transcript_replaced and isinstance(existing_cov, dict) and not existing_cov.get("unreconcilable"):
                                    archive_identity_refresh_only = True

        saved_md_path: Optional[Path] = existing if existing.is_file() else None
        save_error = ""
        archive_updated_or_current = False
        if should_save and not agy_session_mismatch:
            try:
                written_path = user_words.save_user_words_markdown(
                    state_dir, conversation_id, words, issues, subagent_returns=subagent_returns, policy=agy_policy
                )
                if written_path and written_path.is_file():
                    cand_cov["fileSha256"] = hashlib.sha256(written_path.read_bytes()).hexdigest()
                    state["archiveCoverage"] = cand_cov
                    state["archiveComplete"] = not bool(issues)
                    saved_md_path = written_path
                    archive_updated_or_current = True
                    archive_status = "已保存部分记录" if issues else "本次可见轨迹中的原话已归档"
                else:
                    save_error = "归档文件未生成"
            except (OSError, UnicodeError) as exc:
                save_error = str(exc)
            if save_error:
                transient_failure = True
                issues.append(f"保存原话归档失败（{save_error}）")
                archive_status = (
                    _describe_preserved_archive_status(existing_cov, f"写入失败：{save_error}")
                    if existing.is_file()
                    else f"归档写入失败（{save_error}）"
                )
        else:
            if existing.is_file():
                if (
                    not agy_session_mismatch
                    and isinstance(existing_cov, dict)
                    and not existing_cov.get("unreconcilable")
                    and existing_cov.get("reconciledFromDisk")
                ):
                    reconciled_meta = {k: v for k, v in existing_cov.items() if k != "reconciledFromDisk"}
                    if archive_identity_refresh_only and cur_identity:
                        reconciled_meta["sourceIdentity"] = list(cur_identity)
                    state["archiveCoverage"] = reconciled_meta
                    state["archiveComplete"] = not bool(existing_cov.get("hasIssues"))
                elif (
                    not agy_session_mismatch
                    and archive_identity_refresh_only
                    and isinstance(state.get("archiveCoverage"), dict)
                    and cur_identity
                ):
                    refreshed_cov = dict(state["archiveCoverage"])
                    refreshed_cov["sourceIdentity"] = list(cur_identity)
                    state["archiveCoverage"] = refreshed_cov
                if preserve_reason == "已有归档已是最新完整版本":
                    archive_updated_or_current = True
                archive_status = _describe_preserved_archive_status(existing_cov, preserve_reason or "无需覆写")
            else:
                archive_status = f"未保存归档文件（{preserve_reason}）" if agy_session_mismatch else "未保存归档文件"

        previous_issues = pending.get("issues")
        update_notice = (not agy_session_mismatch) and (
            trigger_reason != "原话归档缺口复核" or issues != previous_issues
        )
        save_failure = bool(save_error) or bool(
            isinstance(existing_cov, dict) and existing_cov.get("transientReadError")
        )

        if issues:
            prev_retry = pending.get("retryCount", 0)
            prev_retry = prev_retry if isinstance(prev_retry, int) and prev_retry >= 0 else 0
            if trigger_reason == "原话归档缺口复核" and transient_failure and not retry_reset_source:
                next_retry = prev_retry + 1
            else:
                next_retry = 0
            state["pendingArchive"] = {
                "sources": after_signatures if not signatures_stable else signatures,
                "checkedAt": time.time(),
                "issues": issues,
                "unresolvedSteps": unresolved_steps,
                "unverifiedAnswers": unverified_answers,
                "transientFailure": bool(transient_failure),
                "saveFailure": bool(save_failure),
                "sourceReset": False,
                "retryCount": next_retry,
                "preservedReason": preserve_reason if not archive_updated_or_current else "",
            }
        elif archive_updated_or_current:
            state.pop("pendingArchive", None)
        else:
            # 归档未实际更新时绝不误清 pendingArchive，保留待对账上下文（transientFailure=False 避免静止空转）
            state["pendingArchive"] = {
                "sources": after_signatures if not signatures_stable else signatures,
                "checkedAt": time.time(),
                "issues": list(pending.get("issues") or []) if isinstance(pending.get("issues"), list) else [],
                "unresolvedSteps": list(pending.get("unresolvedSteps") or []) if isinstance(pending.get("unresolvedSteps"), list) else [],
                "unverifiedAnswers": list(pending.get("unverifiedAnswers") or []) if isinstance(pending.get("unverifiedAnswers"), list) else [],
                "transientFailure": False,
                "saveFailure": False,
                "sourceReset": False,
                "retryCount": 0,
                "preservedReason": preserve_reason or "归档未更新",
            }
        if latest_cp > last_injected_cp and update_notice and not agy_session_mismatch:
            state["lastInjectedCheckpointStep"] = latest_cp
            state["priorInjectedCheckpointStep"] = -1
        if archive_updated_or_current and not issues and not agy_session_mismatch and latest_cp > int(state.get("lastArchivedCheckpointStep", -1)):
            state["lastArchivedCheckpointStep"] = latest_cp
        # 显式恢复按稳定轨迹快照去重。已披露的缺口仍由 pendingArchive 跟踪修复。
        if update_notice and signatures_stable and not agy_session_mismatch:
            if explicit_source == "resume":
                state["lastExplicitResume"] = signatures[0]
            elif explicit_source in ("compact", "compaction"):
                state["lastExplicitCompact"] = signatures[0]
        state_changed = True
        if update_notice and not agy_session_mismatch:
            assistant_window = archive.get("assistant_window")
            assistant_archive_path: Optional[Path] = None
            if isinstance(assistant_window, dict) and assistant_window.get("replies"):
                try:
                    assistant_archive_path = user_words.save_assistant_replies_markdown(
                        state_dir, conversation_id, assistant_window
                    )
                except OSError:
                    assistant_archive_path = None
            raw_ws_list = (payload or {}).get("workspacePaths")
            agy_ws_roots = [str(w) for w in raw_ws_list if w] if isinstance(raw_ws_list, list) else []
            if not agy_ws_roots and isinstance(payload, dict) and payload.get("cwd"):
                agy_ws_roots = [str(payload["cwd"])]
            agy_anchors = user_words.load_project_anchors_block(agy_ws_roots, state_dir, conversation_id)
            if agy_anchors and not state.get("initialAnchorsInjected", False):
                state["initialAnchorsInjected"] = True
                state_changed = True
            injected_blocks.append(build_compaction_system_message(
                words, saved_md_path, trigger_reason, archive_status=archive_status, issues=issues,
                source_paths=[str(transcript_path), str(transcript_path.parent / "transcript_full.jsonl")],
                subagent_returns=subagent_returns,
                assistant_archive_path=assistant_archive_path,
                assistant_window=assistant_window,
                client="antigravity", policy=agy_policy,
                project_anchors_block=agy_anchors,
            ))
            # 同一步骤若 handoff_gate 已随 mandateMessage 输出完整未决工作流交接块，
            # 跳过重复的 pending_tickets 恢复块（仍保留未汇报的 heavy_completions 完工账单）。
            recovery_pending = [] if gate_res.get("workflowNoticeFull") else pending_tickets
            injected_blocks.extend(_workflow_recovery_blocks(conversation_id, state_dir, recovery_pending))
            state["lastInjectedAt"] = get_current_iso_time()
            state["lastInjectedWordCount"] = len(words)
        log_event(
            event_name, conversation_id, f"原话归档检查：{trigger_reason}（{archive_status}）",
            {"wordCount": len(words), "subagentReturnCount": len(subagent_returns),
             "latestCheckpointStep": latest_cp, "unresolvedSteps": unresolved_steps,
             "unverifiedAnswers": unverified_answers, "issues": issues,
             "sessionMismatch": agy_session_mismatch},
        )

    if not trigger_reason and not state.get("initialAnchorsInjected", False):
        init_ws = _extract_payload_workspace_roots(payload)
        init_anchors = user_words.load_project_anchors_block(init_ws, state_dir, conversation_id)
        if init_anchors:
            state["initialAnchorsInjected"] = True
            state_changed = True
            injected_blocks.insert(0, init_anchors)

    if gate_res.get("advisoryNotice") and not gate_res.get("mandateMessage"):
        injected_blocks.append(str(gate_res["advisoryNotice"]))
    if gate_res.get("mandateMessage"):
        injected_blocks.append(str(gate_res["mandateMessage"]))

    if state_changed:
        user_words.atomic_write_json(state_file, state)

    if event_name == "PreInvocation":
        try:
            import reply_repeat_guard  # noqa: E402

            reminder = reply_repeat_guard.refresh_pending_empty(
                payload or {}, transcript_path, state_dir, logs_dir, conversation_id, "antigravity", before_model=True,
            ).notice
            if reminder:
                injected_blocks.append(reminder)
        except ImportError:
            pass

    if not injected_blocks:
        return {"injectSteps": []}

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "\n\n---\n\n".join(injected_blocks),
                }
            }
        ]
    }


def _extract_payload_workspace_roots(payload: Optional[Dict[str, Any]]) -> List[str]:
    if not isinstance(payload, dict):
        return []
    raw_ws = payload.get("workspacePaths")
    roots = [str(w).strip() for w in raw_ws if w and str(w).strip()] if isinstance(raw_ws, list) else []
    cwd_val = str(payload.get("cwd") or "").strip()
    if cwd_val and cwd_val not in roots:
        roots.append(cwd_val)
    return roots


def _try_inject_early_agy_anchors(conversation_id: str, payload: Dict[str, Any], state_dir: Path) -> Dict[str, Any]:
    if not user_words.valid_session_id(conversation_id):
        return {"injectSteps": []}
    ws_roots = _extract_payload_workspace_roots(payload)
    if not ws_roots:
        return {"injectSteps": []}
    try:
        with user_words.session_state_lock(state_dir, conversation_id):
            state_file = state_dir / f"{conversation_id}_compaction.json"
            state = _load_compaction_state(state_file, conversation_id)
            if state.get("initialAnchorsInjected", False):
                return {"injectSteps": []}
            anchors = user_words.load_project_anchors_block(ws_roots, state_dir, conversation_id)
            if not anchors:
                return {"injectSteps": []}
            state["initialAnchorsInjected"] = True
            state["updatedAt"] = get_current_iso_time()
            user_words.atomic_write_json(state_file, state)
            return {"injectSteps": [{"systemMessage": {"systemMessage": anchors}}]}
    except (TimeoutError, OSError):
        return {"injectSteps": []}


def handle_context_check(payload: Dict[str, Any], event_name: str = "PreInvocation") -> Dict[str, Any]:
    """
    统一处理 SessionStart 与 PreInvocation 事件：
    1. 日常无新增 CHECKPOINT：按增量字节游标直接返回 {"injectSteps": []}（首轮若存在 .cae/project_anchors.md 则幂等单次注入）；
    2. 捕获新增 CHECKPOINT（或显式 compact/resume 信号）：提取全量用户原话落盘并精确注入 1 次。
    """
    if os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0"):
        return {"injectSteps": []}
    conversation_id = str(payload.get("conversationId") or "unknown_session").strip()
    transcript_path_str = payload.get("transcriptPath")
    explicit_source = str(payload.get("source") or payload.get("eventSource") or "").strip().lower()

    if explicit_source in ("startup", "fresh", "new", "clear", "reset"):
        state_dir, logs_dir = get_data_dirs()
        if event_name == "SessionStart":
            user_words.sweep_stale_lock_files(state_dir, HOOKS_DIR)
            if (
                user_words.valid_session_id(conversation_id)
                and (state_dir / f"{conversation_id}_repeat_guard.json").is_file()
            ):
                try:
                    import reply_repeat_guard  # noqa: E402

                    reset_path = None
                    if isinstance(transcript_path_str, str) and transcript_path_str:
                        try:
                            reset_path = user_words.resolve_compact_transcript_path(Path(transcript_path_str).expanduser())
                        except (OSError, ValueError, RuntimeError):
                            pass
                    reply_repeat_guard.clear_pending_empty_checks(state_dir, logs_dir, conversation_id, "antigravity", reset_path)
                except ImportError:
                    pass
        if explicit_source in ("clear", "reset") and user_words.valid_session_id(conversation_id):
            with contextlib.suppress(TimeoutError, OSError):
                with user_words.session_state_lock(state_dir, conversation_id):
                    sf_rst = state_dir / f"{conversation_id}_compaction.json"
                    if sf_rst.is_file():
                        st_rst = _load_compaction_state(sf_rst, conversation_id)
                        st_rst["initialAnchorsInjected"] = False
                        user_words.atomic_write_json(sf_rst, st_rst)
        early_res = _try_inject_early_agy_anchors(conversation_id, payload, state_dir)
        log_event(event_name, conversation_id, f"Explicit {explicit_source} start.")
        return early_res

    if not user_words.valid_session_id(conversation_id):
        return {"injectSteps": []}
    if not transcript_path_str:
        state_dir, _ = get_data_dirs()
        return _try_inject_early_agy_anchors(conversation_id, payload, state_dir)

    transcript_path = user_words.resolve_compact_transcript_path(Path(transcript_path_str).expanduser())
    if not transcript_path.exists() or not transcript_path.is_file():
        state_dir, _ = get_data_dirs()
        return _try_inject_early_agy_anchors(conversation_id, payload, state_dir)

    state_dir, logs_dir = get_data_dirs()
    if event_name == "SessionStart":
        user_words.sweep_stale_lock_files(state_dir, HOOKS_DIR)
    try:
        with user_words.session_state_lock(state_dir, conversation_id):
            return _handle_context_locked(
                conversation_id, event_name, explicit_source, transcript_path, state_dir, logs_dir, payload=payload
            )
    except (TimeoutError, OSError) as exc:
        log_event(event_name, conversation_id, f"上下文状态未更新（{exc}）")
        return {"injectSteps": []}


def handle_session_start(payload: Dict[str, Any]) -> Dict[str, Any]:
    return handle_context_check(payload, event_name="SessionStart")


def handle_pre_invocation(payload: Dict[str, Any]) -> Dict[str, Any]:
    return handle_context_check(payload, event_name="PreInvocation")


# ⑥ Codex 与 Claude Code 恢复协议适配

def _native_initial_anchor_marker(state_dir: Path, client: str, session_id: str) -> Path:
    safe_c = "claude" if client == "claude" else "codex"
    return state_dir / f"{safe_c}_{session_id}_initial_anchors.json"


def mark_native_initial_anchors_injected(state_dir: Path, client: str, session_id: str) -> None:
    if not user_words.valid_session_id(session_id):
        return
    base_st = state_dir.parent if state_dir.name == "session-context" else state_dir
    marker = _native_initial_anchor_marker(state_dir, client, session_id)
    with contextlib.suppress(OSError, TimeoutError):
        state_dir.mkdir(parents=True, exist_ok=True)
        with user_words.session_state_lock(base_st, f"init_anchor_{client}_{session_id}"):
            if not (os.path.lexists(marker) and user_words._is_reparse_or_link(marker)):
                user_words.atomic_write_json(marker, {"injected": True, "ts": get_current_iso_time()})


def consume_native_initial_anchors_once(
    payload: Dict[str, Any], *, state_dir: Path, client: str,
) -> str:
    """Codex 与 Claude 首轮 UserPromptSubmit 幂等单次注入课题三行锚点（无需改 hooks.json，独立于 transcript_path 与 handoff_mode）。"""
    if os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0"):
        return ""
    sid = str(payload.get("session_id") or payload.get("conversation_id") or "").strip()
    if not user_words.valid_session_id(sid):
        return ""
    roots = _extract_payload_workspace_roots(payload)
    if not roots:
        return ""
    base_st = state_dir.parent if state_dir.name == "session-context" else state_dir
    marker = _native_initial_anchor_marker(state_dir, client, sid)
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        with user_words.session_state_lock(base_st, f"init_anchor_{client}_{sid}"):
            if os.path.lexists(marker):
                if user_words._is_reparse_or_link(marker):
                    return ""
                prev = user_words._read_state_json(marker)
                if isinstance(prev, dict) and prev.get("injected") is True:
                    return ""
            anchors = user_words.load_project_anchors_block(roots, state_dir, sid)
            if not anchors:
                return ""
            user_words.atomic_write_json(marker, {"injected": True, "ts": get_current_iso_time()})
            return anchors
    except (OSError, TimeoutError):
        return ""


def handle_codex_session_start(
    payload: Dict[str, Any],
    state_dir_str: str = "",
    log_path_str: str = "",
) -> Dict[str, Any]:
    """
    处理 Codex SessionStart (compact / resume) 事件：
    提取同 ID 主会话 rollout 原话并落盘至 user-words/<session_id>.md，返回 hookSpecificOutput.additionalContext。
    """
    if os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0"):
        return {}
    codex_home_env = os.environ.get("CODEX_HOME", "").strip()
    default_codex_home = Path(codex_home_env).expanduser() if codex_home_env else (Path.home() / ".codex")

    state_dir = Path(os.path.expanduser(state_dir_str)) if state_dir_str else (default_codex_home / "hooks" / "state" / "session-context")
    user_words_dir = (state_dir.parent / "user-words") if state_dir.name == "session-context" else (state_dir / "user-words")
    log_path = Path(os.path.expanduser(log_path_str)) if log_path_str else (default_codex_home / "hooks" / "logs" / "session-context.jsonl")
    user_words.sweep_stale_lock_files(state_dir.parent if state_dir.name == "session-context" else state_dir, HOOKS_DIR)

    source = str(payload.get("source") or "unknown").strip()
    session_id, transcript, identity_error, skip = user_words.codex_hook_session(payload)
    if skip:
        return {}
    cwd_str = str(payload.get("cwd") or os.getcwd())

    _cx_m, _cx_e = _extract_runtime_model_and_effort("codex", payload)
    codex_policy = _resolve_loader_policy("codex", _cx_m, _cx_e)
    result = user_words.refresh_codex_session_archive(
        str(transcript) if transcript else "", user_words_dir, session_id, identity_error=identity_error, policy=codex_policy,
    )

    saved = result.get("saved") or {}
    complete = bool(result.get("complete"))
    count = saved.get("count")
    words = result.get("words") or []

    lines: List[str] = ["【系统原话回溯】", f"恢复来源：{source}",
                        "提取状态：成功（已合并可见的同 ID 主会话记录）" if complete else "提取状态：存在缺口"]
    if saved.get("available"):
        lines.append(f"本会话用户原话文件：{saved['file']}")
        if isinstance(count, int) and count > 0:
            scope = f"第 1～{count} 条"
        elif count == 0:
            scope = "0 条"
        else:
            scope = "尚未核实"
        lines.append(f"已保存记录范围：{scope}。最后一条时间：{saved.get('last_time') or '未记录'}。")
        if saved.get("preserved"):
            lines.append("文件状态：保留上次已验证文档，本次因读取缺口未覆盖")
        elif saved.get("verified"):
            lines.append("文件状态：归档正文哈希与清单一致，本次可见记录已归档")
        elif saved.get("legacy_manifest"):
            lines.append("文件状态：旧版归档正文哈希与清单一致，完整性未验证")
        elif saved.get("manifest_verified"):
            lines.append("文件状态：归档正文哈希与清单一致，记录范围存在缺口")
        else:
            lines.append("文件状态：正文可读，完整性未验证")
        sources = saved.get("sources") or []
        if sources:
            lines.append(f"已保存记录来源：{len(sources)} 段。校验清单：{result['meta_path']}")
    else:
        lines.append("本会话用户原话文件：尚无已确认可读的归档文档")
        lines.append("已保存记录范围：尚未核实")

    codex_cap = int(codex_policy["inline_total_chars"])
    source_paths = result["segments"] or [item["path"] for item in saved.get("sources") or []]
    codex_asst_file = str(result.get("assistant_archive_file") or "").strip()
    codex_anchors = user_words.load_project_anchors_block([cwd_str] if cwd_str else [], state_dir, session_id or "")
    if codex_anchors and session_id:
        mark_native_initial_anchors_injected(state_dir, "codex", session_id)
    full_context = build_compaction_system_message(
        words, Path(saved["file"]) if saved.get("available") else None, f"Codex {source}",
        header="\n".join(lines), issues=result.get("issues"), source_paths=source_paths,
        subagent_returns=result.get("subagent_returns"),
        assistant_archive_path=Path(codex_asst_file) if codex_asst_file else None,
        assistant_window=result.get("assistant_window"),
        client="codex", policy=codex_policy,
        project_anchors_block=codex_anchors,
    )
    if len(full_context) > codex_cap:
        suffix = "\n（内联内容已截断，请查阅原话档案。）"
        full_context = _close_unbalanced_fence(full_context, codex_cap - len(suffix)) + suffix
    blocks = _workflow_recovery_blocks(session_id, state_dir)
    if blocks:
        full_context += "\n\n---\n\n" + "\n\n---\n\n".join(blocks)

    _append_codex_log(
        log_path,
        {
            "ts": get_current_iso_time(),
            "event": "SessionStart",
            "session_id": session_id or "unknown",
            "cwd": cwd_str,
            "source": source,
            "pid": os.getpid(),
            "client": "codex",
            "outcome": "saved" if complete else "gap",
            "saved": saved,
            "issues": result.get("issues") or [],
        },
    )

    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": full_context,
        }
    }


def handle_claude_session_start(
    payload: Dict[str, Any], state_dir_str: str = "", log_path_str: str = "",
) -> Dict[str, Any]:
    """Claude SessionStart：恢复原话并按宿主协议注入有界上下文。"""
    if os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0"):
        return {}
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    state_dir = Path(state_dir_str).expanduser() if state_dir_str else home / "hooks" / "state" / "session-context"
    user_words.sweep_stale_lock_files(state_dir.parent if state_dir.name == "session-context" else state_dir, HOOKS_DIR)
    _cl_m, _cl_e = _extract_runtime_model_and_effort("claude", payload)
    claude_policy = _resolve_loader_policy("claude", _cl_m, _cl_e)
    result = user_words.archive_claude_session_words(payload, state_dir, policy=claude_policy)
    if result.get("skipped"):
        return {}
    saved = result["saved"]
    source = str(payload.get("source") or "unknown").strip()
    count = saved.get("count")
    scope = f"第 1～{count} 条" if isinstance(count, int) and count > 0 else "0 条" if count == 0 else "尚未核实"
    lines = ["【系统原话回溯】", f"恢复来源：Claude {source}",
             "提取状态：成功（本次可见主轨迹中的原话已归档）" if result["complete"] else "提取状态：存在缺口",
             f"本会话用户原话文件：{saved['file']}" if saved.get("available") else "本会话用户原话文件：尚无已确认可读的归档文档",
             f"已保存记录范围：{scope}。最后一条时间：{saved.get('last_time') or '未记录'}。"]
    if saved.get("preserved"):
        lines.append("文件状态：保留上次已验证文档，本次因读取缺口未覆盖")
    elif saved.get("manifest_verified"):
        lines.append("文件状态：归档正文 SHA-256 与校验清单一致" + ("，本次可见记录已归档" if saved.get("verified") else "，记录范围存在缺口"))
    else:
        lines.append("文件状态：归档完整性未验证")
    if saved.get("available"):
        lines.append(f"校验清单：{result['meta_path']}")
    claude_cap = int(claude_policy["inline_total_chars"])
    session_mismatch = bool(result.get("session_mismatch"))
    words_for_ctx = [] if session_mismatch else result["words"]
    segments_for_ctx = [] if session_mismatch else result["segments"]
    subagents_for_ctx = [] if session_mismatch else result.get("subagent_returns")
    claude_asst_file = "" if session_mismatch else str(result.get("assistant_archive_file") or "").strip()
    asst_win_for_ctx = None if session_mismatch else result.get("assistant_window")
    claude_cwd = str(payload.get("cwd") or "").strip()
    claude_sid = str(payload.get("session_id") or "").strip()
    claude_anchors = "" if session_mismatch else user_words.load_project_anchors_block(
        [claude_cwd] if claude_cwd else [], state_dir, claude_sid
    )
    if claude_anchors and claude_sid:
        mark_native_initial_anchors_injected(state_dir, "claude", claude_sid)
    full_context = build_compaction_system_message(
        words_for_ctx, Path(saved["file"]) if saved.get("available") else None, f"Claude {source}",
        header="\n".join(lines), issues=result["issues"], source_paths=segments_for_ctx,
        subagent_returns=subagents_for_ctx,
        assistant_archive_path=Path(claude_asst_file) if claude_asst_file else None,
        assistant_window=asst_win_for_ctx,
        client="claude", policy=claude_policy,
        project_anchors_block=claude_anchors,
    )
    # 路径、来源和时间戳也可能很长，最终输出仍须遵守 SessionStart 字符预算。
    if len(full_context) > claude_cap:
        suffix = "\n（内联内容已截断，请查阅原话档案。）"
        full_context = _close_unbalanced_fence(full_context, claude_cap - len(suffix)) + suffix
    blocks = _workflow_recovery_blocks(str(payload.get("session_id") or ""), state_dir)
    if blocks:
        full_context += "\n\n---\n\n" + "\n\n---\n\n".join(blocks)
    if log_path_str:
        user_words.append_jsonl_log(Path(log_path_str).expanduser(), {
            "ts": get_current_iso_time(), "event": "SessionStart", "client": "claude",
            "session_id": str(payload.get("session_id") or "unknown"), "source": source,
            "cwd": str(payload.get("cwd") or ""), "outcome": "saved" if result["complete"] else "gap",
            "saved": saved, "issues": result["issues"],
        })
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": full_context}}


# ⑦ 命令行主入口

def main() -> None:
    with install_hook_self_guard(HOOKS_DIR):
        _main_inner()


def _main_inner() -> None:
    parser = argparse.ArgumentParser(description="Antigravity, Codex & Claude Code Compaction Context Loader Hook")
    parser.add_argument("--client", type=str, default="auto", choices=("auto", "antigravity", "codex", "claude"), help="Host client type")
    parser.add_argument("--event", type=str, default="", help="Hook event name: SessionStart or PreInvocation")
    parser.add_argument("--state-dir", type=str, default="", help="Optional state directory override (used by Codex and Claude hooks)")
    parser.add_argument("--log", type=str, default="", help="Optional JSONL log file path override (used by Codex and Claude hooks)")
    args, _ = parser.parse_known_args()
    args.client = user_words.detect_hook_client(args.client, __file__, args.state_dir)

    payload: Dict[str, Any] = {}
    try:
        payload = user_words.read_hook_payload()
    except (OSError, ValueError) as e:
        if args.client in ("codex", "claude"):
            client_label = "Codex" if args.client == "codex" else "Claude"
            sys.stderr.write(f"{client_label} session_context_loader JSON parse error: {e}\n")
            sys.exit(2)
        log_event(args.event or "Unknown", "unknown", f"Failed to parse stdin JSON: {e}")
    args.client = user_words.detect_hook_client(args.client, __file__, args.state_dir, payload)

    if args.client in ("codex", "claude"):
        try:
            handler = handle_claude_session_start if args.client == "claude" else handle_codex_session_start
            response = handler(payload, state_dir_str=args.state_dir, log_path_str=args.log)
        except Exception as e:
            err_cap = int(_resolve_loader_policy(args.client)["inline_total_chars"])
            err_text = f"恢复来源：{'Claude ' if args.client == 'claude' else 'Codex '}{payload.get('source', 'unknown')}\n提取状态：异常（{e}）"
            response = {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": err_text[:err_cap],
                }
            }
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return

    event_name = args.event or str(payload.get("hookEventName") or payload.get("eventName") or "PreInvocation")

    try:
        if event_name in ("SessionStart", "PreInvocation"):
            response = handle_context_check(payload, event_name=event_name)
        else:
            response = {}
    except Exception as e:
        stack_str = traceback.format_exc()
        log_event(event_name, str(payload.get("conversationId", "unknown")), f"Unhandled exception: {e}\n{stack_str}")
        response = {"injectSteps": []} if event_name in ("SessionStart", "PreInvocation") else {}

    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()

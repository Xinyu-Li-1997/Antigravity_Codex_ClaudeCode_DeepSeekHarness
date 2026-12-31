# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""会话原话增量记录、两阶段预写提交、四节课题基准的结构化保留、有损压缩与审查否决回执置顶告警及压缩后静默上下文恢复。"""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import re
import stat
import sys
import time
from pathlib import Path
from typing import Any, Iterable

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.l1_continuity import session_store, transcript
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core, session_store, transcript  # type: ignore[no-redef]

DEFAULT_ANCHOR_BUDGET = session_store.DEFAULT_ANCHOR_BUDGET
RECEIPT_ALERT_MARKER = session_store.RECEIPT_ALERT_MARKER
REDACTED_SECRET_TOKEN = session_store.REDACTED_SECRET_TOKEN
_ANCHOR_PREFIX = session_store._ANCHOR_PREFIX
_CURSOR_PERSIST_STRIDE = session_store._CURSOR_PERSIST_STRIDE
_HEX16_RE = session_store._HEX16_RE
_MAX_ALERTED_KEYS = session_store._MAX_ALERTED_KEYS
_NON_TERMINAL_RECEIPT_TOKENS = session_store._NON_TERMINAL_RECEIPT_TOKENS
_PHASE_STATE_BYTES = session_store._PHASE_STATE_BYTES
_REJECT_VERDICT_TOKENS = session_store._REJECT_VERDICT_TOKENS
_alert_item_key = session_store._alert_item_key
_anchor_prefix = session_store._anchor_prefix
_anon_receipt_hex = session_store._anon_receipt_hex
_classify_anchor_section_role = session_store._classify_anchor_section_role
_clean_receipt_summary = session_store._clean_receipt_summary
_extract_explicit_receipts = session_store._extract_explicit_receipts
_has_receipt_body_text = session_store._has_receipt_body_text
_is_terminal_receipt = session_store._is_terminal_receipt
_load_phase_anchor_state_with_status = session_store._load_phase_anchor_state_with_status
_mask_user_records = session_store._mask_user_records
_normalize_alerted_keys = session_store._normalize_alerted_keys
_normalize_receipt_dict = session_store._normalize_receipt_dict
_password_colon_value = session_store._password_colon_value
_password_token_end = session_store._password_token_end
_phase_anchor_file = session_store._phase_anchor_file
_phase_anchor_lock_file = session_store._phase_anchor_lock_file
_prevent_frontmatter_setext_h2 = session_store._prevent_frontmatter_setext_h2
_receipt_alert_badges = session_store._receipt_alert_badges
_receipt_rank = session_store._receipt_rank
_resolve_phase_anchor_file = session_store._resolve_phase_anchor_file
_resolve_session_file = session_store._resolve_session_file
_resolve_user_words_file = session_store._resolve_user_words_file
_session_file = session_store._session_file
_short_receipt_id = session_store._short_receipt_id
_tail_clip = session_store._tail_clip
_truncate_section_tail_with_lines = session_store._truncate_section_tail_with_lines
_user_words_file = session_store._user_words_file
_user_words_lock_file = session_store._user_words_lock_file
build_top_receipt_alert = session_store.build_top_receipt_alert
format_project_anchors = session_store.format_project_anchors
load_phase_anchor_state = session_store.load_phase_anchor_state
load_project_anchors = session_store.load_project_anchors
load_recent_receipt_objects = session_store.load_recent_receipt_objects
mask_sensitive_user_text = session_store.mask_sensitive_user_text
phase_anchor_lock = session_store.phase_anchor_lock
save_phase_anchor_state = session_store.save_phase_anchor_state

DEFAULT_TOTAL_BUDGET = 8000
DEFAULT_ITEM_BUDGET = 1400
CONTEXT_TOKEN_ADVISORY_THRESHOLD = 360_000
TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD = 400
SESSION_HEALTH_MARKER = "<!-- user-guard:session-health -->"
COORDINATOR_DUTY_REMINDER = (
    "压缩后主会话须保持统筹调度与原文件行号复核职责，禁止亲自循环编辑大文件或执行重型回归测试，优先拆为 <= 40% 净窗口短分片委派子代理。"
)
_UNSET: Any = object()
_CONSTRAINT_HINT_RE = re.compile(r"(?:不要|严禁|禁止|必须|务必|别|注意|一并|所有|全部|不是|不能|不得|？|\?)")
_TURN_KEY_RE = re.compile(r"(?:[0-9a-f]{64}|step:[0-9a-f]{59})")
_LEGACY_VETO_SUMMARY_RE = re.compile(r"(?:暂不建议封版|不建议封版|审查否决|阻断放行|未通过审查)")
_LEGACY_NEEDS_EVIDENCE_RE = re.compile(r"待补证据")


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


def _is_pid_alive(pid: Any) -> bool:
    """跨平台只读检测进程 PID 是否仍在运行（不向目标进程发送控制信号）。"""
    if type(pid) is not int or pid <= 0 or pid > 0x7FFFFFFF:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_proc, wait, close_h = kernel32.OpenProcess, kernel32.WaitForSingleObject, kernel32.CloseHandle
        open_proc.argtypes, open_proc.restype = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), wintypes.HANDLE
        wait.argtypes, wait.restype = (wintypes.HANDLE, wintypes.DWORD), wintypes.DWORD
        close_h.argtypes, close_h.restype = (wintypes.HANDLE,), wintypes.BOOL
        handle = open_proc(0x00100000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            return wait(handle, 0) == 258
        finally:
            close_h(handle)

    with contextlib.suppress(OSError):
        for ln in Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("State:"):
                return "\tZ" not in ln and " Z " not in ln
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _classify_receipt_status(data: dict[str, Any], raw_summary: str) -> str:
    """分列调用失败、技术裁定、自检和回滚，不从退出码推定采用结果。"""
    verdict = str(data.get("verdict") or "").strip().lower()
    rev_tok = str(data.get("review_decision_token") or "").strip().upper()
    error, code, process_code, vcode = (
        data.get("error_code"), data.get("exit_code"), data.get("process_exit_code"), data.get("verify_exit_code"),
    )
    states: list[str] = []
    if verdict == "rejected_scope_violation" or data.get("scope_violation"):
        states.append("越界已拒绝")
    if (
        data.get("timed_out") is True
        or verdict in ("rejected_timeout_dirty", "rejected_timeout")
        or error == "timeout"
        or ("timed_out" not in data and code == 124)
    ):
        states.append("超时")
    if type(code) is not int:
        states.append("退出码未知")
    elif code:
        states.append(f"退出码 {code}")
    elif process_code is not None and (type(process_code) is not int or process_code != 0):
        states.append("进程异常")
    elif error or verdict in ("failed_process", "stopped_quota_or_auth"):
        states.append("调用失败")
    if data.get("cleanup_status") in ("failed", "missing_conversation_id", "missing_session_id", "pending"):
        states.append("清理未确认")
    if type(vcode) is int and vcode != 0:
        states.append(f"自检失败 rc={vcode}")
    elif verdict == "rejected_verify_failed":
        states.append("自检失败")
    elif (data.get("verify_cmd") or vcode is not None) and type(vcode) is not int:
        states.append("自检结果未知")
    rollback = data.get("rollback_status")
    if rollback == "rolled_back":
        states.append("已回滚")
    elif rollback == "not_attempted_shared":
        states.append("共享目录未回滚")
    elif rollback == "partial_failed":
        states.append("回滚未完成")
    elif rollback not in ("not_required", None):
        states.append("回滚未确认")

    verdict_u = str(data.get("verdict") or "").strip().upper()
    text = str(data.get("final_text") or data.get("summary") or raw_summary)
    parsed_tok = core.parse_terminal_verdict(text)
    explicit = data.get("review_decision_explicit")
    if explicit is None:
        if parsed_tok is not None and not rev_tok:
            rev_tok = parsed_tok
        explicit = parsed_tok == "APPROVE" if rev_tok == "APPROVE" else (parsed_tok is not None)
    use_legacy_summary = (
        "review_decision_explicit" not in data
        and parsed_tok is None
        and not verdict
        and rev_tok not in ("APPROVE", "REJECT", "NEEDS_EVIDENCE")
    )
    if (
        verdict_u in _REJECT_VERDICT_TOKENS
        or rev_tok == "REJECT"
        or parsed_tok == "REJECT"
        or (use_legacy_summary and _LEGACY_VETO_SUMMARY_RE.search(raw_summary))
    ):
        states.append("审查否决")
    elif (
        verdict == "needs_evidence"
        or rev_tok == "NEEDS_EVIDENCE"
        or parsed_tok == "NEEDS_EVIDENCE"
        or (use_legacy_summary and _LEGACY_NEEDS_EVIDENCE_RE.search(raw_summary))
    ):
        states.append("待补证据")
    if states:
        base_status = "，".join(states)
    elif rev_tok == "APPROVE" and explicit is True and verdict in ("", "review_approved"):
        base_status = "审查通过"
    elif verdict in ("verified_pending_review", "accepted_verified") and vcode == 0:
        base_status = "自检通过，待审查"
    elif verdict in ("pending_review", "accepted_pending_review"):
        base_status = "待审查"
    else:
        base_status = "调用完成，未裁定"
    if bool(data.get("compaction_detected", False)) and not raw_summary.lstrip().startswith("[COMPACTED"):
        return f"{base_status}，含内部有损压缩"
    return base_status


def _format_receipts_section(
    receipts: list[dict[str, Any]], orphan_lines: list[str], *, max_items: int = 5, max_chars: int = 1600,
) -> str:
    if max_chars <= 0 or max_items <= 0:
        return ""
    rendered_items: list[str] = []
    for data in receipts:
        target = mask_sensitive_user_text(str(data.get("target") or data.get("client") or data.get("preset") or "subagent"))
        rid = _short_receipt_id(mask_sensitive_user_text(str(data.get("receipt_id") or "unknown-receipt")))
        raw_status = str(data.get("status") or "").strip().lower()
        if raw_status in ("running", "started"):
            pid = data.get("pid")
            status = "运行中" if _is_pid_alive(pid) else "中断未完成"
            raw_summary = str(data.get("summary") or "").strip() or (f"pid={pid}" if type(pid) is int else "未写入终态回执")
        else:
            raw_summary = str(data.get("summary") or data.get("error_detail") or data.get("final_text") or "").strip()
            status = _classify_receipt_status(data, raw_summary)
        summary = _tail_clip(mask_sensitive_user_text(raw_summary).replace("\n", " "), 240)
        rendered_items.append(f"- [{target}] {rid} ({status}): {summary}")
    for orphan in orphan_lines:
        masked_orp = mask_sensitive_user_text(orphan)
        m_orp = re.match(r"^(- \[[^\]]*\] )(.+?)( \([^)]*\): 流日志 )(\S+)$", masked_orp)
        if m_orp:
            masked_orp = f"{m_orp.group(1)}{_short_receipt_id(m_orp.group(2))}{m_orp.group(3)}{_short_receipt_id(m_orp.group(4))}"
        rendered_items.append(masked_orp)
    if not rendered_items:
        return ""
    lines, used = ["### 近期子代理回执"], len("### 近期子代理回执")
    for item in rendered_items:
        if len(lines) - 1 >= max_items:
            break
        if used + len(item) + 1 > max_chars:
            continue
        lines.append(item)
        used += len(item) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


def _cursor_snapshot(act: dict[str, Any]) -> dict[str, Any]:
    return {
        "scan_offset": int(act.get("scan_offset", 0)),
        "file_size": int(act.get("file_size", 0)),
        "user_turn_count": int(act.get("user_turn_count", 0)),
        "substantive_user_turns": int(act.get("substantive_user_turns", 0)),
        "turn_tool_steps": int(act.get("turn_tool_steps", 0)),
        "total_tool_steps": int(act.get("total_tool_steps", 0)),
        "checkpoint_count": int(act.get("checkpoint_count", 0)),
        "latest_context_tokens": int(act.get("latest_context_tokens", 0)),
        "latest_checkpoint_step": int(act.get("latest_checkpoint_step", -1)),
        "last_user_digest": str(act.get("last_user_digest") or ""),
        "seen_user_step_keys": list(act.get("seen_user_step_keys") or []),
        "latest_user_step": int(act.get("latest_user_step", -1)),
        "unindexed_user_input": bool(act.get("unindexed_user_input")),
        "pending_cards": list(act.get("pending_cards") or []),
        "pending_card_session": act.get("pending_card_session", ""),
        "file_id": str(act.get("file_id") or ""),
        "mtime_ns": int(act.get("mtime_ns", 0)),
        "ctime_ns": int(act.get("ctime_ns", 0)),
        "boundary_digest": str(act.get("boundary_digest") or ""),
        "chain_digest": str(act.get("chain_digest") or ""),
        **(
            {
                "partial_line_offset": int(act.get("partial_line_offset", -1)),
                "partial_line_digest": str(act.get("partial_line_digest") or ""),
            }
            if act.get("partial_line_digest")
            else {}
        ),
        **({"seen_trimmed": True} if act.get("seen_trimmed") else {}),
    }


def _pending_user_words_path(target: Path) -> Path:
    return Path(f"{target}.pending")


def _read_verified_regular_bytes(path: Path, *, use_path_open: bool = False) -> bytes | None:
    """安全读取单链接普通文件完整字节；文件缺失返回 None，任何符号链接、硬链接或读写错误均抛 OSError。"""
    fs_path = core.win_fs_path(path)
    try:
        st = fs_path.lstat()
    except OSError as exc:
        if transcript._is_missing_path_error(exc):
            return None
        raise
    if transcript._is_unsafe_link_or_reparse_stat(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise OSError("非独立安全普通文件")
    if use_path_open:
        with fs_path.open("rb") as fp:
            opened = os.fstat(fp.fileno())
            if not os.path.samestat(st, opened) or not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
                raise OSError("文件身份校验失败")
            return fp.read()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with transcript._open_binary(fs_path, flags) as fp:
        opened = os.fstat(fp.fileno())
        if not os.path.samestat(st, opened) or not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
            raise OSError("文件身份校验失败")
        return fp.read()


def _inspect_pending_user_words(state_dir: Path, session_id: str, target: Path) -> tuple[str, bytes]:
    """核查 <target>.pending 与 phase_anchor.committed_uw_sha256 的两阶段提交一致性。"""
    pending_path = _pending_user_words_path(target)
    fs_pend = core.win_fs_path(pending_path)
    if os.path.lexists(fs_pend):
        with contextlib.suppress(FileNotFoundError):
            if fs_pend.resolve(strict=True).name != pending_path.name:
                return "none", b""
    pending_bytes = _read_verified_regular_bytes(pending_path)
    if pending_bytes is None:
        return "none", b""
    st_pa, state_ok = _load_phase_anchor_state_with_status(state_dir, session_id)
    if not state_ok:
        raise OSError("存在暂存原话文件但阶段状态无法读取")
    committed_sha = str(st_pa.get("committed_uw_sha256") or "")
    if committed_sha and hashlib.sha256(pending_bytes).hexdigest() == committed_sha:
        return "committed", pending_bytes
    return "orphan", b""


def _promote_pending_file(pending_path: Path, target: Path) -> None:
    """在会话锁内将已确证提交的 .pending 暂存文件原子晋升至正式原话文件。"""
    fs_target = core.win_fs_path(target)
    try:
        st_t: os.stat_result | None = fs_target.lstat()
    except OSError as exc:
        if not transcript._is_missing_path_error(exc):
            raise
        st_t = None
    if st_t is not None and (
        transcript._is_unsafe_link_or_reparse_stat(st_t) or not stat.S_ISREG(st_t.st_mode) or st_t.st_nlink != 1
    ):
        raise OSError("正式原话目标非安全普通文件")
    os.replace(core.win_fs_path(pending_path), fs_target)


def _read_last_recorded_user_word(path: Path, turn_key: str = "") -> str | None:
    """在文件锁内读取原话文件末尾最后一条记录；单行超 16KB 或结构异常时返回 None 触发全量回退。"""
    try:
        fs_path = core.win_fs_path(core.strip_win_extended_drive(path).expanduser().absolute())
        st = fs_path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            return None
        if st.st_size == 0:
            return ""
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with transcript._open_binary(fs_path, flags) as fp:
            if not os.path.samestat(os.fstat(fp.fileno()), st):
                return None
            tail_len = min(st.st_size, 16384)
            fp.seek(st.st_size - tail_len)
            chunk = fp.read(tail_len)
            if turn_key and tail_len < st.st_size and turn_key.encode() not in chunk:
                fp.seek(0)
                key_bytes = turn_key.encode()
                last = ""
                for _, _, raw, _ in core.iter_jsonl_lf_lines(fp):
                    if key_bytes in raw:
                        item = json.loads(raw)
                        if isinstance(item, dict) and item.get("turn_key") == turn_key:
                            last = item.get("content")
                return last
        lines = [ln for ln in chunk.split(b"\n") if ln.strip()]
        if not lines:
            return ""
        if tail_len < st.st_size and len(lines) == 1 and not chunk.startswith(b"\n"):
            return None
        if turn_key:
            for raw in reversed(lines):
                if turn_key.encode() not in raw:
                    continue
                item = json.loads(raw)
                if isinstance(item, dict) and item.get("turn_key") == turn_key:
                    return item.get("content")
            return None if tail_len < st.st_size else ""
        row = json.loads(lines[-1].decode("utf-8", errors="replace"))
        if isinstance(row, dict) and isinstance(row.get("content"), str):
            return row["content"]
    except (OSError, ValueError, RecursionError):
        return None
    return None


def _parse_user_word_lines(raw_lines: Iterable[bytes]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw in raw_lines:
        if not raw.strip():
            continue
        try:
            row = json.loads(raw.decode("utf-8", errors="replace"))
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict) and isinstance(row.get("content"), str) and row["content"].strip():
            item: dict[str, Any] = {"content": row["content"], "timestamp": str(row.get("timestamp") or "")}
            tk = row.get("turn_key")
            if isinstance(tk, str) and _TURN_KEY_RE.fullmatch(tk):
                item["turn_key"] = tk
                ident = (tk, item["content"])
                if ident in seen:
                    continue
                seen.add(ident)
            if row.get("fallback") is True:
                item["fallback"] = True
            records.append(item)
    return records


def _encode_user_word_record(rec: dict[str, Any], default_ts: str) -> bytes:
    entry: dict[str, Any] = {
        "content": str(rec.get("content") or ""),
        "timestamp": str(rec.get("timestamp") or default_ts),
    }
    tk = str(rec.get("turn_key") or "")
    if tk:
        entry["turn_key"] = tk
    if rec.get("fallback") is True:
        entry["fallback"] = True
    line = core.sanitize_surrogates(json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
    if len(line) > core.CODEX_META_MAX_LINE_BYTES:
        raise ValueError("本轮原话超出可读记录上限")
    return line


def _is_duplicate_prompt_record(records: list[dict[str, Any]], cleaned: str, turn_key: str) -> bool:
    if turn_key:
        return any(r.get("turn_key") == turn_key and r.get("content") == cleaned for r in records)
    return bool(records and records[-1].get("content") == cleaned)


def _can_upgrade_fallback_record(local_rec: dict[str, Any], tx_text: str, tx_key: str) -> bool:
    """判断本机尚未对齐的 fallback 原话能否原位升级为后续正式转录事件（防换档间隙同文双记）。"""
    if local_rec.get("fallback") is not True or local_rec.get("content") != tx_text:
        return False
    lk = str(local_rec.get("turn_key") or "")
    tk = str(tx_key or "")
    if not lk or not tk or lk == tk:
        return True
    return lk.startswith("step:") != tk.startswith("step:")


def _unpack_prompt_item(item: tuple[Any, ...]) -> tuple[str, str, bool]:
    if len(item) >= 3:
        return str(item[0]), str(item[1]), bool(item[2])
    return str(item[0]), str(item[1]), False


def _merge_prompt_records(
    records: list[dict[str, Any]],
    prepared: list[tuple[str, str, bool]],
    now_iso: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """按转录真实先后顺序对齐升级本地 fallback 记录与去重追加，返回 (merged_records, tail_only_added, reordered_or_upgraded)。"""
    tx_items = [(c, tk) for c, tk, is_fb in prepared if not is_fb]
    fb_items = [(c, tk) for c, tk, is_fb in prepared if is_fb]
    reordered = False
    tail_added: list[dict[str, Any]] = []

    if tx_items:
        tx_to_local: dict[int, int] = {}
        local_to_tx: dict[int, int] = {}
        for j, (c, tk) in enumerate(tx_items):
            if not tk:
                continue
            for i, rec in enumerate(records):
                if i not in local_to_tx and rec.get("turn_key") == tk and rec.get("content") == c:
                    tx_to_local[j] = i
                    local_to_tx[i] = j
                    break
        floor = 0
        for j, (c, tk) in enumerate(tx_items):
            if j in tx_to_local:
                floor = max(floor, tx_to_local[j] + 1)
                continue
            hit_idx: int | None = None
            for idx_range in (range(floor, len(records)), range(0, min(floor, len(records)))):
                for i in idx_range:
                    if i not in local_to_tx and _can_upgrade_fallback_record(records[i], c, tk):
                        hit_idx = i
                        break
                if hit_idx is not None:
                    break
            if hit_idx is None and not tk and j == 0 and records and (len(records) - 1) not in local_to_tx:
                if records[-1].get("content") == c:
                    hit_idx = len(records) - 1
            if hit_idx is not None:
                tx_to_local[j] = hit_idx
                local_to_tx[hit_idx] = j
                if hit_idx >= floor:
                    floor = hit_idx + 1

        if not tx_to_local:
            cur_list = list(records)
            for c, tk in tx_items:
                if _is_duplicate_prompt_record(cur_list, c, tk):
                    continue
                entry: dict[str, Any] = {"content": c, "timestamp": now_iso}
                if tk:
                    entry["turn_key"] = tk
                cur_list.append(entry)
                tail_added.append(entry)
            records = cur_list
        else:
            reordered = True
            buckets: dict[int, list[dict[str, Any]]] = {}
            last_bound = -1
            for i, rec in enumerate(records):
                if i in local_to_tx:
                    last_bound = max(last_bound, local_to_tx[i])
                else:
                    buckets.setdefault(last_bound, []).append(dict(rec))
            merged: list[dict[str, Any]] = list(buckets.get(-1, ()))
            for j, (c, tk) in enumerate(tx_items):
                if j in tx_to_local:
                    upgraded_rec = dict(records[tx_to_local[j]])
                    upgraded_rec.pop("fallback", None)
                    if tk:
                        upgraded_rec["turn_key"] = tk
                    if not upgraded_rec.get("timestamp") and now_iso:
                        upgraded_rec["timestamp"] = now_iso
                    merged.append(upgraded_rec)
                elif not _is_duplicate_prompt_record(merged, c, tk):
                    new_rec: dict[str, Any] = {"content": c, "timestamp": now_iso}
                    if tk:
                        new_rec["turn_key"] = tk
                    merged.append(new_rec)
                merged.extend(buckets.get(j, ()))
            records = merged

    for c, tk in fb_items:
        if _is_duplicate_prompt_record(records, c, tk):
            continue
        fb_entry: dict[str, Any] = {"content": c, "timestamp": now_iso, "fallback": True}
        if tk:
            fb_entry["turn_key"] = tk
        records = [*records, fb_entry]
        tail_added.append(fb_entry)

    return records, tail_added, reordered


def _merge_prepared_prompts(
    existing_bytes: bytes,
    records: list[dict[str, Any]],
    prepared: list[tuple[str, str, bool]],
    now_iso: str,
) -> tuple[bytes, bool]:
    """合并待提交原话列表（支持 fallback 按转录真实先后顺序升级与去重追加），返回 (new_bytes, changed)。"""
    merged_records, tail_added, reordered = _merge_prompt_records(records, prepared, now_iso)
    records[:] = merged_records
    if reordered:
        encoded_all = b"".join(_encode_user_word_record(r, now_iso) for r in records)
        return encoded_all, encoded_all != existing_bytes
    if not tail_added:
        return existing_bytes, False
    added_lines = [_encode_user_word_record(r, now_iso) for r in tail_added]
    prefix = existing_bytes + (b"" if not existing_bytes or existing_bytes.endswith(b"\n") else b"\n")
    return prefix + b"".join(added_lines), True


def append_user_prompts_batch(
    state_dir: Path,
    session_id: str,
    items: list[tuple[Any, ...]],
    *,
    _rollback_token: list[tuple[bool, bytes]] | None = None,
) -> bool:
    """在单次文件锁与原子替换事务内批量去重追加用户原话，写入失败保证零部分提交。"""
    if not items:
        return True
    if not transcript.valid_session_id(session_id):
        return False
    prepared = [
        (c, tk, is_fb)
        for raw_item in items
        for raw_txt, tk, is_fb in (_unpack_prompt_item(raw_item),)
        if (c := mask_sensitive_user_text(transcript.clean_user_text(raw_txt)))
    ]
    if not prepared:
        return True
    try:
        with phase_anchor_lock(state_dir, session_id):
            with core.advisory_file_lock(_user_words_lock_file(state_dir, session_id), timeout_sec=1.5, dir_mode=0o700):
                target = _resolve_user_words_file(state_dir, session_id)
                if target is None:
                    return False
                pending_path = _pending_user_words_path(target)
                p_kind, p_bytes = _inspect_pending_user_words(state_dir, session_id, target)
                if p_kind == "committed":
                    _promote_pending_file(pending_path, target)
                    raw_existing: bytes | None = p_bytes
                else:
                    if p_kind == "orphan":
                        core.win_fs_path(pending_path).unlink(missing_ok=True)
                    raw_existing = _read_verified_regular_bytes(target, use_path_open=True)
                existed = raw_existing is not None
                existing_bytes = raw_existing or b""
                records = _parse_user_word_lines(existing_bytes.split(b"\n"))
                now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
                new_bytes, changed = _merge_prepared_prompts(existing_bytes, records, prepared, now_iso)
                if not changed:
                    return True
                core.atomic_write_bytes(target, new_bytes, reject_hardlink=True, dir_mode=0o700)
                if _rollback_token is not None:
                    _rollback_token.append((existed, existing_bytes))
                return True
    except (TimeoutError, OSError, ValueError):
        return False


def _commit_session_turn(
    state_dir: Path,
    sid: str,
    pending_prompts: list[tuple[str, str, bool]],
    st: dict[str, Any],
    *,
    need_state_save: bool,
) -> bool:
    """执行两阶段 .pending 预写与 phase_anchor 提交：状态写失败时本轮新增内容不写入正式文件（若存在上一轮已提交未晋升的合法暂存则按序恢复晋升）。"""
    if not pending_prompts:
        return save_phase_anchor_state(state_dir, sid, st) if need_state_save else True
    if not transcript.valid_session_id(sid):
        return False
    prepared = [
        (c, tk, is_fb)
        for text, tk, is_fb in pending_prompts
        if (c := mask_sensitive_user_text(transcript.clean_user_text(text)))
    ]
    if not prepared:
        pending_prompts.clear()
        return save_phase_anchor_state(state_dir, sid, st) if need_state_save else True
    try:
        with phase_anchor_lock(state_dir, sid):
            with core.advisory_file_lock(_user_words_lock_file(state_dir, sid), timeout_sec=1.5, dir_mode=0o700):
                target = _resolve_user_words_file(state_dir, sid)
                if target is None:
                    return False
                pending_path = _pending_user_words_path(target)
                p_kind, p_bytes = _inspect_pending_user_words(state_dir, sid, target)
                if p_kind == "committed":
                    _promote_pending_file(pending_path, target)
                    existing_bytes = p_bytes
                else:
                    if p_kind == "orphan":
                        with contextlib.suppress(OSError):
                            core.win_fs_path(pending_path).unlink(missing_ok=True)
                    existing_bytes = _read_verified_regular_bytes(target, use_path_open=True) or b""
                records = _parse_user_word_lines(existing_bytes.split(b"\n"))
                now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
                new_bytes, changed = _merge_prepared_prompts(existing_bytes, records, prepared, now_iso)
                if not changed:
                    pending_prompts.clear()
                    return save_phase_anchor_state(state_dir, sid, st) if need_state_save else True

                core.atomic_write_bytes(pending_path, new_bytes, reject_hardlink=True, dir_mode=0o700)
                uw_sha = hashlib.sha256(new_bytes).hexdigest()
                prev_sha = st.get("committed_uw_sha256", "")
                st["committed_uw_sha256"] = uw_sha

                if not save_phase_anchor_state(state_dir, sid, st):
                    st["committed_uw_sha256"] = prev_sha
                    with contextlib.suppress(OSError):
                        core.win_fs_path(pending_path).unlink(missing_ok=True)
                    return False

                with contextlib.suppress(OSError):
                    _promote_pending_file(pending_path, target)
                pending_prompts.clear()
                return True
    except (TimeoutError, OSError, ValueError):
        return False


def append_user_prompt(state_dir: Path, session_id: str, text: str, *, turn_key: str = "") -> bool:
    """首次独占创建，已有日志只追加；不同轮次同文凭 turn_key 保留。"""
    cleaned = mask_sensitive_user_text(transcript.clean_user_text(text))
    if not cleaned or not transcript.valid_session_id(session_id):
        return False
    try:
        with phase_anchor_lock(state_dir, session_id):
            with core.advisory_file_lock(_user_words_lock_file(state_dir, session_id), timeout_sec=1.5, dir_mode=0o700):
                target = _resolve_user_words_file(state_dir, session_id)
                if target is None:
                    return False
                pending_path = _pending_user_words_path(target)
                p_kind, _ = _inspect_pending_user_words(state_dir, session_id, target)
                if p_kind == "committed":
                    _promote_pending_file(pending_path, target)
                elif p_kind == "orphan":
                    core.win_fs_path(pending_path).unlink(missing_ok=True)
                fs_target = core.win_fs_path(target)
                entry: dict[str, str] = {
                    "content": cleaned,
                    "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                }
                if turn_key:
                    entry["turn_key"] = turn_key
                line = core.sanitize_surrogates(json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
                if len(line) > core.CODEX_META_MAX_LINE_BYTES:
                    return False
                try:
                    st = fs_target.lstat()
                except OSError as exc:
                    if not transcript._is_missing_path_error(exc):
                        return False
                    core.write_new_bytes(target, line, dir_mode=0o700)
                    return True
                if transcript._is_unsafe_link_or_reparse_stat(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    return False
                last = _read_last_recorded_user_word(target, turn_key)
                if last is None:
                    uw_st: dict[str, Any] = {}
                    records = load_recorded_user_words(state_dir, session_id, _status=uw_st)
                    if uw_st.get("read_failed"):
                        return False
                    last = next(
                        (item["content"] for item in reversed(records) if not turn_key or item.get("turn_key") == turn_key),
                        "",
                    )
                if last == cleaned:
                    return False
                flags = os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                with transcript._open_binary(fs_target, flags, "r+b") as fp:
                    opened = os.fstat(fp.fileno())
                    if not os.path.samestat(st, opened) or opened.st_nlink != 1 or opened.st_size != st.st_size:
                        return False
                    if st.st_size:
                        fp.seek(-1, os.SEEK_END)
                        if fp.read(1) != b"\n":
                            line = b"\n" + line
                    if fp.write(line) != len(line):
                        return False
                    fp.flush()
                return True
    except (TimeoutError, OSError, ValueError):
        return False


def load_recorded_user_words(
    state_dir: Path, session_id: str, *, _status: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    def _fail() -> list[dict[str, Any]]:
        if _status is not None:
            _status["read_failed"] = True
        return []

    if not transcript.valid_session_id(session_id):
        return []
    path = _resolve_user_words_file(state_dir, session_id, _status=_status)
    if path is None:
        return []
    pending_path = _pending_user_words_path(path)
    try:
        p_kind, p_bytes = _inspect_pending_user_words(state_dir, session_id, path)
    except OSError:
        return _fail()
    if p_kind in ("committed", "orphan"):
        rechecked_committed: bytes | None = None
        lock_acquired = False
        try:
            with phase_anchor_lock(state_dir, session_id, timeout_sec=0.0):
                with core.advisory_file_lock(_user_words_lock_file(state_dir, session_id), timeout_sec=0.0, dir_mode=0o700):
                    lock_acquired = True
                    re_kind, re_bytes = _inspect_pending_user_words(state_dir, session_id, path)
                    if re_kind == "committed":
                        rechecked_committed = re_bytes
                        with contextlib.suppress(OSError):
                            _promote_pending_file(pending_path, path)
                    elif re_kind == "orphan":
                        with contextlib.suppress(OSError):
                            core.win_fs_path(pending_path).unlink(missing_ok=True)
        except (TimeoutError, ValueError):
            pass
        except OSError:
            return _fail()
        if rechecked_committed is not None:
            return _parse_user_word_lines(rechecked_committed.split(b"\n"))
        if not lock_acquired and p_kind == "committed":
            return _parse_user_word_lines(p_bytes.split(b"\n"))
    try:
        raw_bytes = _read_verified_regular_bytes(path, use_path_open=True)
    except OSError:
        return _fail()
    if raw_bytes is None:
        return []
    return _parse_user_word_lines(raw_bytes.split(b"\n"))


def _format_user_window(records: list[dict[str, Any]], limit: int) -> str:
    """预算足够时保留原文；预算不足时优先保留最后一轮与关键约束。"""
    if not records or limit <= 0:
        return ""
    title = "### 本会话用户原话\n"
    records = _mask_user_records(records)
    bodies = [str(r["content"]) for r in records]
    headers: list[str] = []
    questions: dict[int, str] = {}
    for i, row in enumerate(records, 1):
        source = str(row.get("source") or "")
        headers.append(f"\n#### 轮次 {i}" + (f"（{source}）" if source else "") + "\n")
        if row.get("question"):
            questions[i - 1] = "题目（仅供核对） " + str(row["question"]) + "\n"
    room = limit - len(title)
    if sum(map(len, headers)) + sum(map(len, bodies)) + sum(map(len, questions.values())) <= room:
        return title + "".join(h + questions.get(i, "") + bodies[i] for i, h in enumerate(headers))

    for i, question in questions.items():
        if len(question) > room // 3:
            question = _clip(question, room // 4) + "（题干不完整，须回查）\n"
        headers[i] += question
    note = "原话有省略，请回查完整记录。\n"
    if room < len(note) + len(headers[-1]) + 16:
        return ""
    room -= len(note)
    gap = "\n…[已省略]…\n"
    last = len(records) - 1
    main = [i for i, b in enumerate(bodies) if i != last and not transcript.is_low_signal_ping(b)]
    priority = [last, *main[:1]]
    priority.extend(
        i for i in reversed(main[1:]) if _CONSTRAINT_HINT_RE.search(bodies[i]) or records[i].get("source") == "提问卡"
    )
    priority.extend(reversed(main[1:]))
    priority.extend(reversed(range(last)))
    cap = min(DEFAULT_ITEM_BUDGET, max(120, room // min(14, len(main) + 1)))
    chosen: dict[int, str] = {}
    for i in dict.fromkeys(priority):
        available = room - len(headers[i]) - (len(gap) if chosen else 0)
        if available < 16:
            continue
        size = min(available, cap)
        if i == last:
            size = available if len(bodies[i]) <= available else max(size, available // 2)
        body = bodies[i]
        if len(body) > size:
            body = transcript.condense_user_instruction(body)
        chosen[i] = headers[i] + _clip(body, size)
        room -= len(chosen[i]) + (len(gap) if len(chosen) > 1 else 0)
    if not chosen:
        return ""

    parts = [title, note]
    prev = -1
    for i in sorted(chosen):
        if prev >= 0 and i > prev + 1:
            parts.append(gap)
        parts.append(chosen[i])
        prev = i
    return "".join(parts)


def _is_async_wakeup(payload: dict[str, Any]) -> bool:
    for key in ("isAsyncWakeup", "is_async_wakeup"):
        val = payload.get(key)
        if (
            val is True
            or (type(val) is int and val != 0)
            or (isinstance(val, str) and val.strip().casefold() in ("true", "1", "yes"))
        ):
            return True
    return False


def _is_initial_prompt_submission_event(payload: dict[str, Any]) -> bool:
    """仅将用户提交或非异步唤醒的首轮调用视为候选提交事件。"""
    if _is_async_wakeup(payload):
        return False
    raw_inv = payload.get("invocationNum", 0)
    if isinstance(raw_inv, bool):
        inv_num = 1
    else:
        try:
            inv_num = int(raw_inv or 0)
        except (TypeError, ValueError, OverflowError):
            inv_num = 1
    event = str(payload.get("hook_event_name") or payload.get("hookEventName") or payload.get("event") or "").strip()
    if event == "UserPromptSubmit":
        return True
    if event == "PreInvocation":
        return inv_num == 0
    if event:
        return False
    if any(k in payload for k in ("source", "terminationReason", "stopReason", "stop_hook_active", "continuationActive")):
        return False
    return ("prompt" in payload or "lastUserInput" in payload) and inv_num == 0


def _reconcile_transcript_and_local_words(
    transcript_rows: list[dict[str, Any]],
    local_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """以会话转录真实先后顺序为主序对齐本机增量记录，补入压缩前历史前缀与尚未刷入转录的尾部新记录。"""
    if not local_rows:
        return [dict(r) for r in transcript_rows]
    if not transcript_rows:
        out_local = [dict(r) for r in local_rows]
        for r in out_local:
            r.pop("fallback", None)
        return out_local

    def identity(row: dict[str, Any]) -> str:
        if key := row.get("turn_key"):
            return str(key)
        if row.get("timestamp") and transcript.is_low_signal_ping(str(row["content"])):
            return "time:" + str(row["timestamp"])
        return ""

    def compatible(local: dict[str, Any], tx: dict[str, Any]) -> bool:
        if str(local["content"]) != str(tx["content"]):
            return False
        if not (
            transcript._shard_word_matches(local, tx)
            or _can_upgrade_fallback_record(local, str(tx["content"]), str(tx.get("turn_key") or ""))
        ):
            return False
        id_l, id_t = identity(local), identity(tx)
        if not (local.get("turn_key") or tx.get("turn_key")) and id_l and id_t not in ("", id_l):
            return False
        return True

    tx_to_local: dict[int, int] = {}
    local_to_tx: dict[int, int] = {}
    for j, tx in enumerate(transcript_rows):
        id_t = identity(tx)
        if not id_t:
            continue
        for i, local in enumerate(local_rows):
            if i not in local_to_tx and identity(local) == id_t and compatible(local, tx):
                tx_to_local[j] = i
                local_to_tx[i] = j
                break

    floor = 0
    for j, tx in enumerate(transcript_rows):
        if j in tx_to_local:
            floor = max(floor, tx_to_local[j] + 1)
            continue
        hit_i: int | None = None
        for idx_range in (range(floor, len(local_rows)), range(0, min(floor, len(local_rows)))):
            for i in idx_range:
                if i not in local_to_tx and compatible(local_rows[i], tx):
                    hit_i = i
                    break
            if hit_i is not None:
                break
        if hit_i is not None:
            tx_to_local[j] = hit_i
            local_to_tx[hit_i] = j
            if hit_i >= floor:
                floor = hit_i + 1

    buckets: dict[int, list[dict[str, Any]]] = {}
    last_bound = -1
    for i, local in enumerate(local_rows):
        if i in local_to_tx:
            last_bound = max(last_bound, local_to_tx[i])
        else:
            kept = dict(local)
            kept.pop("fallback", None)
            buckets.setdefault(last_bound, []).append(kept)

    merged: list[dict[str, Any]] = list(buckets.get(-1, ()))
    for j, tx in enumerate(transcript_rows):
        if j in tx_to_local:
            combined = {**local_rows[tx_to_local[j]], **tx}
            combined.pop("fallback", None)
            if not combined.get("timestamp") and local_rows[tx_to_local[j]].get("timestamp"):
                combined["timestamp"] = local_rows[tx_to_local[j]]["timestamp"]
            merged.append(combined)
        else:
            merged.append(dict(tx))
        merged.extend(buckets.get(j, ()))
    return merged


def resolve_user_words(
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    submitted: str | None = None,
    workspace: Path | None = None,
    _status: dict[str, Any] | None = None,
    _pending_prompts: list[tuple[Any, ...]] | None = None,
    _transcript_path: Any = _UNSET,
    _expected_activity: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """按单源优先级整合会话转录、本机增量日志与 Codex 只读快照，仅补入已确证的当前用户提交。"""
    def _fail() -> list[dict[str, Any]]:
        if _status is not None:
            _status["read_failed"] = True
        return []

    sid = transcript._declared_session(payload)
    if sid is None:
        return []
    tp_status: dict[str, Any] = {}
    if _transcript_path is _UNSET:
        tp_path = transcript.resolve_payload_transcript_path(
            payload, client=client, workspace=workspace, _status=tp_status
        )
        if tp_status.get("read_failed"):
            return _fail()
    else:
        tp_path = _transcript_path
    records: list[dict[str, Any]] = []
    if tp_path is not None:
        records = _mask_user_records(
            transcript.extract_user_words_from_jsonl(
                tp_path, sid, _status=tp_status, _expect_exists=True, _expected_activity=_expected_activity,
            )
        )
        if tp_status.get("read_failed"):
            return _fail()
    raw_recorded = [dict(r) for r in (load_recorded_user_words(state_dir, sid, _status=tp_status) if sid else [])]
    if tp_status.get("read_failed"):
        return _fail()
    if _pending_prompts and sid:
        unpacked_pending = [_unpack_prompt_item(raw_item) for raw_item in _pending_prompts]
        raw_recorded, _, _ = _merge_prompt_records(raw_recorded, unpacked_pending, "")
    recorded = _mask_user_records(raw_recorded)
    if client == "codex" and tp_path is not None and sid:
        prior_raw = transcript.extract_codex_prior_shard_user_words(
            tp_path, sid, _status=tp_status, _expect_exists=True
        )
        if tp_status.get("read_failed"):
            return _fail()
        if prior_raw:
            prior_masked = _mask_user_records(prior_raw)
            rec_iter = iter(recorded)
            prior_covered = all(any(transcript._shard_word_matches(p, x) for x in rec_iter) for p in prior_masked)
            if not prior_covered:
                records = transcript.merge_codex_shard_user_words(prior_masked, records)

    if submitted is None:
        use_payload = not (client == "antigravity" and tp_path is not None)
        submitted = transcript.submitted_user_text(payload) if use_payload and _is_initial_prompt_submission_event(payload) else ""
    submitted = mask_sensitive_user_text(submitted)
    turn_key = transcript.user_turn_key(payload) if submitted else ""

    def current(item: dict[str, Any]) -> bool:
        return item["content"] == submitted and (not turn_key or item.get("turn_key") == turn_key)

    if not records and not recorded and client == "codex" and sid:
        rollout_words = transcript.extract_codex_rollout_user_words(sid, _status=tp_status)
        if tp_status.get("read_failed"):
            return _fail()
        records = _mask_user_records(rollout_words or transcript.extract_codex_sqlite_user_words(sid))

    stamp = ""
    if turn_key and (any(map(current, recorded[:-1])) or any(map(current, records[:-1]))):
        submitted = ""
    if submitted and recorded and current(recorded[-1]):
        if any(r["content"] == submitted and (not turn_key or not r.get("turn_key")) for r in records[:-1]):
            submitted = ""
        elif turn_key:
            stamp = str(recorded.pop().get("timestamp") or "")

    records = _reconcile_transcript_and_local_words(records, recorded)

    if submitted:
        if records and current(records[-1]):
            records[-1]["source"] = "本轮提交"
        else:
            entry: dict[str, Any] = {"content": submitted, "timestamp": stamp, "source": "本轮提交"}
            if turn_key:
                entry["turn_key"] = turn_key
            records.append(entry)
    return records


def _extract_session_id(payload: dict[str, Any]) -> str:
    return transcript._declared_session(payload) or ""


def _resolve_cwd(
    payload: dict[str, Any], *, plugin_root: Path | None = None, _status: dict[str, Any] | None = None,
) -> Path | None:
    resolved = transcript.resolve_workspace_cwd(payload, plugin_root=plugin_root, _status=_status)
    if resolved is not None or (_status is not None and _status.get("read_failed")):
        return resolved
    try:
        return core.strip_win_extended_drive(Path(os.getcwd())).expanduser().absolute()
    except OSError:
        if _status is not None:
            _status["read_failed"] = True
        return None


def _load_health_policy(state_dir: Path) -> tuple[str, int]:
    """读取用户可选保留的会话健康提示阈值配置（缺省返回 ('advisory', 2)）。"""
    for sub in ("policy.json", "handoff/policy.json"):
        cand = core.strip_win_extended_drive(state_dir / sub).expanduser().absolute()
        if core.is_safe_local_path(cand) and core.win_fs_path(cand).is_file():
            try:
                obj = json.loads(core.read_bounded_bytes(cand, 16384).decode("utf-8-sig"))
                if isinstance(obj, dict):
                    mode = "off" if str(obj.get("mode") or "").strip().lower() == "off" else "advisory"
                    raw_lim = obj.get("compact_limit", 0)
                    lim = raw_lim if type(raw_lim) is int and raw_lim >= 0 else 0
                    return mode, lim
            except (OSError, ValueError):
                pass
    return "advisory", 2


def _resolve_session_activity(
    payload: dict[str, Any],
    state_dir: Path,
    _activity: dict[str, Any] | None = None,
    *,
    client: str = "",
    workspace: Path | None = None,
    _state: dict[str, Any] | None = None,
    _new_user_events: list[tuple[str, str, bool]] | None = None,
    _transcript_path: Any = _UNSET,
    _expected_stat: os.stat_result | None = None,
    _verify_content: bool = False,
) -> dict[str, Any]:
    if isinstance(_activity, dict):
        return _activity
    sid = _extract_session_id(payload)
    tp_status: dict[str, Any] = {}
    if _transcript_path is _UNSET:
        tp_path = transcript.resolve_payload_transcript_path(
            payload, client=client, workspace=workspace, _status=tp_status
        )
    else:
        tp_path = _transcript_path
    st = _state if _state is not None else (load_phase_anchor_state(state_dir, sid) if sid else {})
    prev_cursor = (st.get("cursor") if isinstance(st.get("cursor"), dict) else None) if sid else None
    if tp_path is None:
        return transcript.failed_turn_activity(prev_cursor) if tp_status.get("read_failed") else {}
    return transcript.inspect_turn_activity(
        tp_path, sid, prev_cursor=prev_cursor, _path_verified=True, new_user_events=_new_user_events,
        _expected_stat=_expected_stat, _verify_content=_verify_content,
    )


def _build_session_health_advisory(
    state_dir: Path,
    sid: str,
    act: dict[str, Any],
    *,
    include_compactions: bool,
    compaction_count: int = 0,
    st: dict[str, Any] | None = None,
    _hits: set[str] | None = None,
) -> str:
    del sid
    mode, compact_limit = _load_health_policy(state_dir)
    if mode == "off":
        return ""
    tokens = int(act.get("latest_context_tokens", 0))
    total_steps = int(act.get("total_tool_steps", 0))
    sat_emitted = bool(st.get("saturation_advisory_emitted", False)) if isinstance(st, dict) else False
    prev_adv_cp = int(st.get("last_health_advisory_compaction", 0)) if isinstance(st, dict) else 0
    compactions = max(compaction_count, int(act.get("checkpoint_count", 0)))
    saturation_trigger = not sat_emitted and (
        tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD or total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD
    )
    compaction_trigger = (
        include_compactions and compact_limit > 0 and compactions >= compact_limit and compactions > prev_adv_cp
    )
    if not (saturation_trigger or compaction_trigger):
        return ""
    if _hits is not None:
        if saturation_trigger:
            _hits.add("health_saturation")
        if compaction_trigger:
            _hits.add("health_compaction")
    reasons: list[str] = []
    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD:
        reasons.append(f"单步上下文占用 {tokens} tokens（阈值 {CONTEXT_TOKEN_ADVISORY_THRESHOLD}）")
    if total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        reasons.append(f"累计工具步数 {total_steps} 步（阈值 {TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD}）")
    if include_compactions and compact_limit > 0 and compactions >= compact_limit:
        reasons.append(f"已压缩 {compactions} 次（阈值 {compact_limit}）")
    if not reasons:
        return ""
    return (
        f"{SESSION_HEALTH_MARKER}\n"
        f"【user-guard 会话提醒】当前会话{'、'.join(reasons)}，上下文较长时后段注意力可能下降；"
        "主会话请保持统筹调度职责（禁止亲自循环编辑大文件或执行重型回归测试，优先拆短分片委派子代理），"
        "建议本阶段结束后将已确认结论与已否决方案更新至 `.cae/project_anchors.md`，再整理摘要开启新会话。"
    )


def _build_agy_user_markdown_health(state_dir: Path, act: dict[str, Any], st: dict[str, Any]) -> str:
    """生成仅面向人类 UI 渲染的 Antigravity 分级健康提醒（模型上下文 0 Token 消耗）。"""
    mode, compact_limit = _load_health_policy(state_dir)
    if mode == "off":
        return ""
    tokens = int(act.get("latest_context_tokens", 0))
    total_steps = int(act.get("total_tool_steps", 0))
    compactions = max(int(st.get("compaction_count", 0)), int(act.get("checkpoint_count", 0)))
    prev_compacted_adv = int(st.get("last_health_advisory_compaction", 0))

    compaction_trigger = compact_limit > 0 and compactions >= compact_limit and compactions > prev_compacted_adv
    saturation_trigger = (
        not bool(st.get("saturation_advisory_emitted", False))
        and (tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD or total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD)
    )
    if not (compaction_trigger or saturation_trigger):
        return ""

    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD or total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        st["saturation_advisory_emitted"] = True
    if compaction_trigger:
        st["last_health_advisory_compaction"] = compactions

    reasons: list[str] = []
    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD:
        reasons.append(f"单步上下文占用 {tokens} tokens（阈值 {CONTEXT_TOKEN_ADVISORY_THRESHOLD}）")
    if total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        reasons.append(f"累计工具步数 {total_steps} 步（阈值 {TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD}）")
    if compact_limit > 0 and compactions >= compact_limit:
        reasons.append(f"已压缩 {compactions} 次（阈值 {compact_limit}）")

    if compact_limit > 0 and compactions >= compact_limit + 2:
        prefix = "**【user-guard 会话提醒（高频压缩）】**"
        advice = "早期多轮推理细节已历经多次有损压缩，建议尽快将定稿结论写入 `.cae/project_anchors.md` 并开启新会话。"
    elif compact_limit > 0 and compactions == compact_limit + 1:
        prefix = "**【user-guard 会话提醒（多次压缩）】**"
        advice = "上下文已连续多次压缩，早期细节保持度下降，建议尽快收尾当前任务、更新 `.cae/project_anchors.md` 并开启新会话。"
    else:
        prefix = "**【user-guard 会话提醒】**"
        advice = "上下文较长时后段注意力可能下降，建议本阶段结束后将已确认结论与已否决方案更新至 `.cae/project_anchors.md`，再整理摘要开启新会话。"
    return f"{prefix} 当前会话{'、'.join(reasons)}；{advice}"


def _ensure_session_start(st: dict[str, Any]) -> bool:
    if session_store._session_start_timestamp(st) is not None:
        return False
    st["session_started_at"] = time.time()
    return True


def _session_receipts(
    cwd: Path, st: dict[str, Any], explicit: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    head = session_store._git_head_commit_timestamp(cwd)
    return load_recent_receipt_objects(
        cwd, explicit, max_items=64,
        min_timestamp=max(head, time.time() - 7 * 86400) if head is not None else None,
        session_started_at=session_store._session_start_timestamp(st),
        exclude_alert_keys=set(st.get("alerted_receipt_keys") or ()),
    )


def build_recovery_context(
    cwd: Path,
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    max_total_chars: int = DEFAULT_TOTAL_BUDGET,
    recent_receipts: list[dict[str, Any]] | None = None,
    _activity: dict[str, Any] | None = None,
    _state: dict[str, Any] | None = None,
    _suppress_health: bool | None = None,
    _submitted: str | None = None,
    _included: set[str] | None = None,
    _alert_keys: list[str] | None = None,
    _meta: dict[str, Any] | None = None,
    _pending_prompts: list[tuple[Any, ...]] | None = None,
    _transcript_path: Any = _UNSET,
    _expected_stat: os.stat_result | None = None,
    _verify_content: bool = False,
) -> str:
    """拼装压缩或续接恢复上下文：置顶有损压缩或否决回执告警 + 四节结构化维护基准档案 + 用户原话 + 近期回执。"""
    raw_budget = payload.get("injection_budget_chars") or payload.get("injectionBudgetChars")
    if type(raw_budget) is int and raw_budget > 0:
        limit = min(max_total_chars, raw_budget) if max_total_chars != DEFAULT_TOTAL_BUDGET else raw_budget
    else:
        limit = max_total_chars
    if limit <= 0:
        if _meta is not None:
            _meta["budget_starved"] = True
        return ""

    sid = _extract_session_id(payload)
    st = _state if _state is not None else (load_phase_anchor_state(state_dir, sid) if sid else {})
    receipt_objs, orphan_lines = _session_receipts(cwd, st, _extract_explicit_receipts(payload, recent_receipts))
    orphan_lines = orphan_lines[:8]
    tp_status: dict[str, Any] = {}
    if _transcript_path is _UNSET:
        tp_path = transcript.resolve_payload_transcript_path(
            payload, client=client, workspace=cwd, _status=tp_status
        )
        if tp_status.get("read_failed"):
            if _meta is not None:
                _meta["read_failed"] = True
            return ""
    else:
        tp_path = _transcript_path
    act = _resolve_session_activity(
        payload, state_dir, _activity, client=client, workspace=cwd, _state=_state,
        _transcript_path=tp_path, _expected_stat=_expected_stat, _verify_content=_verify_content,
    )
    uw_status: dict[str, Any] = {}
    exp_act = (
        act
        if (tp_path is not None and isinstance(act, dict) and not act.get("read_failed") and "_opened_stat" in act)
        else None
    )
    records = (
        []
        if act.get("read_failed")
        else resolve_user_words(
            payload, client=client, state_dir=state_dir, submitted=_submitted, workspace=cwd,
            _status=uw_status, _pending_prompts=_pending_prompts, _transcript_path=tp_path,
            _expected_activity=exp_act,
        )
    )
    if _meta is not None and (act.get("read_failed") or uw_status.get("read_failed")):
        _meta["read_failed"] = True
    if client == "antigravity":
        _suppress_health = True
    health_hits: set[str] = set()
    health_note = (
        ""
        if _suppress_health
        else _build_session_health_advisory(
            state_dir, sid, act, include_compactions=True,
            compaction_count=int(st.get("compaction_count", 0)), st=st, _hits=health_hits,
        )
    )
    has_alert_source = any(
        _is_terminal_receipt(r) and bool(_receipt_alert_badges(r)) for r in receipt_objs if isinstance(r, dict)
    )
    if limit < 96:
        if _meta is not None:
            _meta["budget_starved"] = bool(
                has_alert_source
                or load_project_anchors(cwd, max_bytes=256)
                or load_project_anchors(cwd)
                or records
                or receipt_objs
                or orphan_lines
                or health_note
            )
        return ""

    shown: set[int] = set()
    local_alert_keys: list[str] = []
    top_alert = build_top_receipt_alert(
        receipt_objs, max_chars=min(limit, 900, max(240, limit * 2 // 5)),
        _shown=shown, _alert_keys=local_alert_keys,
    )
    header = (
        "<!-- user-guard:recovery -->\n"
        "以下为恢复记录。请核对原话、适用范围及后续撤销，摘要和回执不产生新授权。\n"
        f"{COORDINATOR_DUTY_REMINDER}"
    )

    used = 0
    top_blocks: list[str] = []
    if top_alert:
        top_blocks.append(top_alert)
        used += len(top_alert)

    if used + len(header) + (2 if top_blocks else 0) + 96 <= limit:
        used += len(header) + (2 if top_blocks else 0)
        include_header = True
    else:
        include_header = False

    remaining = max(0, limit - used)
    user_reserve = min(max(256, remaining // 3), 1200) if records else 0
    anchor_cap = min(DEFAULT_ANCHOR_BUDGET, remaining - user_reserve - 2)
    anchors = load_project_anchors(cwd, max_bytes=anchor_cap) if anchor_cap >= 64 else ""

    remaining_receipts = [r for i, r in enumerate(receipt_objs) if i not in shown]
    remaining_receipts.sort(key=lambda r: not (_is_terminal_receipt(r) and bool(_receipt_alert_badges(r))))
    has_raw_anchors = bool(anchors) or bool(load_project_anchors(cwd, max_bytes=256)) or (
        anchor_cap < DEFAULT_ANCHOR_BUDGET and bool(load_project_anchors(cwd))
    )
    has_substantive_source = bool(
        top_alert or has_alert_source or has_raw_anchors or records or receipt_objs or orphan_lines or health_note
    )
    if not has_substantive_source:
        if _meta is not None:
            _meta["budget_starved"] = False
        return ""

    blocks: list[str] = list(top_blocks)
    substantive_added = bool(top_alert)
    if top_alert:
        if _included is not None:
            _included.add("alert")
        if _alert_keys is not None:
            _alert_keys.extend(local_alert_keys)
    if include_header:
        blocks.append(header)

    def _current_len() -> int:
        return sum(len(b) for b in blocks) + (2 * max(0, len(blocks) - 1))

    if anchors:
        sep = 2 if blocks else 0
        if _current_len() + sep + len(anchors) <= limit:
            blocks.append(anchors)
            substantive_added = True
            if _included is not None:
                _included.add("anchors")

    if records:
        sep = 2 if blocks else 0
        avail_user = limit - _current_len() - sep
        if avail_user >= 48:
            u_win = _format_user_window(records, avail_user)
            if u_win and _current_len() + sep + len(u_win) <= limit:
                blocks.append(u_win)
                substantive_added = True

    if remaining_receipts or orphan_lines:
        sep = 2 if blocks else 0
        avail_rcpt = min(1600, limit - _current_len() - sep)
        if avail_rcpt >= 80:
            rcpt_sec = _format_receipts_section(remaining_receipts, orphan_lines, max_chars=avail_rcpt)
            if rcpt_sec and _current_len() + sep + len(rcpt_sec) <= limit:
                blocks.append(rcpt_sec)
                substantive_added = True

    if health_note:
        sep = 2 if blocks else 0
        if _current_len() + sep + len(health_note) <= limit:
            blocks.append(health_note)
            substantive_added = True
            if _included is not None:
                _included.add("health")
                _included.update(health_hits)

    if not substantive_added or (has_alert_source and not top_alert):
        if _meta is not None:
            _meta["budget_starved"] = has_substantive_source
        return ""

    out = "\n\n".join(b for b in blocks if b)
    res = out[:limit] if len(out) > limit else out
    if _meta is not None:
        _meta["budget_starved"] = not bool(res)
    return res


def _agy_inject(text: str, *, user_markdown: str = "") -> dict[str, Any]:
    """组装 Antigravity injectSteps；无注入文本且无用户侧提醒时返回空字典 {}。"""
    if not text and not user_markdown:
        return {}
    msg: dict[str, Any] = {"systemMessage": text}
    if user_markdown:
        msg["metadata"] = {"user_markdown": mask_sensitive_user_text(user_markdown)}
    return {"injectSteps": [{"systemMessage": msg}]}


def _resolve_last_recorded_digest(
    state_dir: Path, sid: str, st: dict[str, Any], *, _status: dict[str, Any] | None = None
) -> str:
    prev_digest = str(st.get("last_recorded_prompt_digest") or "")
    if prev_digest or not sid or not transcript.valid_session_id(sid):
        return prev_digest
    ex_words = load_recorded_user_words(state_dir, sid, _status=_status)
    if ex_words and (last_disk := str(ex_words[-1].get("content") or "")):
        return hashlib.sha256(mask_sensitive_user_text(last_disk).encode("utf-8", errors="replace")).hexdigest()
    return ""


def handle_post_tool_use(
    payload: dict[str, Any], *, client: str, state_dir: Path, plugin_root: Path | None = None
) -> dict[str, Any]:
    """处理 PostToolUse 提问卡用户答复，在统一外层会话锁内完整记录全部多题答案与备注并静默返回 {}。"""
    sub_st: dict[str, Any] = {}
    cwd = _resolve_cwd(payload, plugin_root=plugin_root, _status=sub_st)
    if (
        cwd is None
        or sub_st.get("read_failed")
        or transcript.is_subagent_payload(payload, client=client, workspace=cwd, _status=sub_st)
        or sub_st.get("read_failed")
    ):
        return {}
    sid = _extract_session_id(payload)
    if not sid or not transcript.valid_session_id(sid):
        return {}
    tool_call = payload.get("toolCall")
    names = transcript._card_entry_names(payload)
    if isinstance(tool_call, dict):
        names.extend(transcript._card_entry_names(tool_call))
    if not names or len(set(names)) != 1 or names[0] not in transcript._QUESTION_CARD_NAMES:
        return {}
    items = transcript.extract_question_card_answers(payload)
    if not items:
        return {}
    formatted = transcript.format_question_card_answers(items, include_single_question=True)
    if not formatted:
        return {}
    call_id = transcript._card_call_id(payload, tool_call if isinstance(tool_call, dict) else {})
    if call_id is None:
        return {}
    turn_key = hashlib.sha256(f"card:{call_id}".encode("utf-8", "surrogatepass")).hexdigest() if call_id else ""
    with contextlib.suppress(TimeoutError, OSError, ValueError):
        with phase_anchor_lock(state_dir, sid):
            _st, state_ok = _load_phase_anchor_state_with_status(state_dir, sid)
            if not state_ok:
                return {}
            append_user_prompt(state_dir, sid, formatted, turn_key=turn_key)
    return {}


def _is_unadvanced_cursor(cursor: dict[str, Any] | None) -> bool:
    return not cursor or (int(cursor.get("scan_offset", 0)) <= 0 and int(cursor.get("user_turn_count", 0)) == 0)


def _is_lossless_cursor_rollover(
    prev_cursor: dict[str, Any] | None, act: dict[str, Any], prev_cp: int
) -> bool:
    if not isinstance(prev_cursor, dict):
        return False
    if not (
        int(act.get("user_turn_count", 0)) >= int(prev_cursor.get("user_turn_count", 0))
        and int(act.get("checkpoint_count", 0)) >= int(prev_cursor.get("checkpoint_count", 0))
        and int(act.get("latest_checkpoint_step", -1)) >= prev_cp
    ):
        return False
    prev_chain = str(prev_cursor.get("chain_digest") or "")
    if prev_chain and int(prev_cursor.get("scan_offset", 0)) > 0:
        return bool(act.get("prefix_chain_matched"))
    prev_seen = list(prev_cursor.get("seen_user_step_keys") or [])
    act_seen = list(act.get("seen_user_step_keys") or [])
    if not prev_seen or len(prev_seen) > len(act_seen):
        return False
    n = len(prev_seen)
    return any(act_seen[i : i + n] == prev_seen for i in range(len(act_seen) - n + 1))


def _event_matches_saved(saved: dict[str, Any], event: tuple[str, str, bool]) -> bool:
    text, key, is_card = event
    masked = mask_sensitive_user_text(text)
    sk, ek = str(saved.get("turn_key") or ""), str(key or "")
    if is_card:
        return sk == ek and saved["content"] == masked
    if saved["content"] != masked:
        return False
    return not (sk and ek and sk != ek and (sk.startswith("step:") == ek.startswith("step:")))


def _strip_recorded_event_prefix(
    state_dir: Path, sid: str, events: list[tuple[str, str, bool]], *, _status: dict[str, Any] | None = None
) -> None:
    """剔除已记录原话尾部与待追加事件前缀的最大重叠序列；保留匹配到 fallback 记录的事件以便原位升级清除标记。"""
    saved_list = load_recorded_user_words(state_dir, sid, _status=_status)
    if _status and _status.get("read_failed"):
        return
    max_k = min(len(saved_list), len(events))
    for k in range(max_k, 0, -1):
        tail_saved = saved_list[len(saved_list) - k :]
        if all(_event_matches_saved(s, e) for s, e in zip(tail_saved, events[:k])):
            events[:k] = [e for s, e in zip(tail_saved, events[:k]) if s.get("fallback") is True]
            return


def handle_prompt_submit(
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    plugin_root: Path | None = None,
) -> dict[str, Any]:
    """记录真实用户输入（防后台异步唤醒重复记录旧 `lastUserInput`），按需执行首次课题基准注入或新 CHECKPOINT 恢复。"""
    sub_st: dict[str, Any] = {}
    sub_tp: list[tuple[Path, os.stat_result]] = []
    cwd = _resolve_cwd(payload, plugin_root=plugin_root, _status=sub_st)
    if (
        cwd is None
        or sub_st.get("read_failed")
        or transcript.is_subagent_payload(payload, client=client, workspace=cwd, _status=sub_st, _resolved_tp=sub_tp)
        or sub_st.get("read_failed")
    ):
        return {}
    sid = _extract_session_id(payload)
    if not sid:
        return {}
    raw_inv = payload.get("invocationNum", 0)
    if isinstance(raw_inv, bool):
        inv_num = 1
    else:
        try:
            inv_num = int(raw_inv or 0)
        except (TypeError, ValueError, OverflowError):
            inv_num = 1

    is_agy_followup = client == "antigravity" and inv_num != 0
    tp_path, tp_stat = sub_tp[0] if sub_tp else (None, None)
    tp_verified = tp_path is not None

    try:
        with phase_anchor_lock(state_dir, sid):
            st, state_ok = _load_phase_anchor_state_with_status(state_dir, sid)
            if not state_ok:
                return {}
            uw_st: dict[str, Any] = {}
            state_changed = _ensure_session_start(st)
            tx_events: list[tuple[str, str, bool]] = []
            prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
            cursor_migrated = isinstance(prev_cursor, dict) and not all(
                k in prev_cursor
                for k in ("total_tool_steps", "checkpoint_count", "latest_context_tokens", "chain_digest")
            )
            prev_offset = int(prev_cursor.get("scan_offset", 0)) if prev_cursor else 0
            prev_turn = int(prev_cursor.get("user_turn_count", 0)) if prev_cursor else 0
            truncated = False

            if tp_path is not None:
                act = transcript.inspect_turn_activity(
                    tp_path, sid, prev_cursor=prev_cursor, _path_verified=True, _expected_stat=tp_stat,
                    _verify_content=True, new_user_events=tx_events if client == "antigravity" else None,
                )
                if not act.get("read_failed"):
                    if act.get("cursor_reset"):
                        truncated = True
                        if not _is_lossless_cursor_rollover(
                            prev_cursor, act, int(st.get("last_checkpoint_step", -1))
                        ):
                            st["last_checkpoint_step"] = -1
                    st["cursor"] = _cursor_snapshot(act)
                    if (
                        tx_events
                        and not act.get("prefix_chain_matched")
                        and (bool(act.get("cursor_reset")) or _is_unadvanced_cursor(prev_cursor))
                        and _resolve_last_recorded_digest(state_dir, sid, st, _status=uw_st)
                    ):
                        _strip_recorded_event_prefix(state_dir, sid, tx_events, _status=uw_st)
                    if uw_st.get("read_failed"):
                        return {}
            else:
                act = {
                    "user_turn_count": 0, "substantive_user_turns": 0, "turn_tool_steps": 0, "total_tool_steps": 0,
                    "checkpoint_count": 0, "latest_context_tokens": 0, "latest_checkpoint_step": -1,
                    "file_size": 0, "scan_offset": 0, "last_user_digest": "",
                }

            if tp_verified and bool(act.get("read_failed")):
                return {}

            events: list[tuple[str, str, bool, bool]] = [(t, k, is_c, False) for t, k, is_c in tx_events]
            submitted = ""
            async_wakeup = _is_async_wakeup(payload)
            named_event = payload.get("hook_event_name") or payload.get("hookEventName") or payload.get("event")
            fallback = (not async_wakeup) and bool(
                (not tp_verified and (not named_event or _is_initial_prompt_submission_event(payload)))
                or (
                    inv_num == 0
                    and not act.get("read_failed")
                    and act.get("unindexed_user_input")
                    and act["latest_user_step"] < 0
                )
            )
            if (client != "antigravity" and not async_wakeup) or fallback:
                candidate = transcript.submitted_user_text(payload)
                if candidate:
                    events.append((candidate, transcript.user_turn_key(payload), False, bool(client == "antigravity" and fallback)))

            pending_prompts: list[tuple[str, str, bool]] = []
            for text, turn_key, is_card, is_fb in events:
                masked = mask_sensitive_user_text(text)
                if not masked or not transcript.valid_session_id(sid):
                    continue
                digest = hashlib.sha256(masked.encode("utf-8", errors="replace")).hexdigest()
                prev_key = st.get("last_recorded_turn_key")
                if client == "antigravity" and is_fb and not is_card:
                    prev_digest = _resolve_last_recorded_digest(state_dir, sid, st, _status=uw_st)
                    if uw_st.get("read_failed"):
                        return {}
                    if prev_digest == digest and not (turn_key and prev_key and turn_key != prev_key):
                        continue
                    if is_agy_followup:
                        rec_words = load_recorded_user_words(state_dir, sid, _status=uw_st)
                        if uw_st.get("read_failed"):
                            return {}
                        if any(
                            item["content"] == masked and (not turn_key or item.get("turn_key") == turn_key)
                            for item in [*rec_words, *({"content": m, "turn_key": tk} for m, tk, _ in pending_prompts)]
                        ):
                            continue
                pending_prompts.append((masked, turn_key, is_fb))
                if not is_card:
                    if client != "antigravity" or (not tp_verified and not is_agy_followup):
                        submitted = masked
                    if digest != st.get("last_recorded_prompt_digest") or turn_key != prev_key:
                        st["last_recorded_prompt_digest"] = digest
                        st["last_recorded_turn_key"] = turn_key
                        state_changed = True

            cursor_changed = tp_verified and client == "antigravity" and st["cursor"] != prev_cursor

            if client == "antigravity" and tp_verified and not act.get("read_failed"):
                latest_cp = int(act.get("latest_checkpoint_step", -1))
                if latest_cp > int(st.get("last_checkpoint_step", -1)):
                    included: set[str] = set()
                    cur_alert_keys: list[str] = []
                    rec_meta: dict[str, Any] = {}
                    ctx = build_recovery_context(
                        cwd, payload, client=client, state_dir=state_dir, max_total_chars=7600,
                        _activity=act, _state=st, _suppress_health=True, _submitted=submitted,
                        _included=included, _alert_keys=cur_alert_keys, _meta=rec_meta,
                        _pending_prompts=pending_prompts, _transcript_path=tp_path, _expected_stat=tp_stat,
                    )
                    if bool(rec_meta.get("read_failed")):
                        return {}
                    if bool(rec_meta.get("budget_starved")) and not ctx:
                        _commit_session_turn(
                            state_dir, sid, pending_prompts, st,
                            need_state_save=bool(state_changed or cursor_changed),
                        )
                        return {}
                    st["compaction_count"] = max(
                        int(st.get("compaction_count", 0)) + 1,
                        int(act.get("checkpoint_count", 0)),
                    )
                    health_md = _build_agy_user_markdown_health(state_dir, act, st)
                    st["last_checkpoint_step"] = latest_cp
                    if "anchors" in included:
                        st["anchors_injected"] = True
                    st["alerted_receipt_keys"] = _normalize_alerted_keys(cur_alert_keys)
                    if not _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=True):
                        return {}
                    return _agy_inject(ctx, user_markdown=health_md)

            if is_agy_followup:
                _commit_session_turn(
                    state_dir, sid, pending_prompts, st,
                    need_state_save=bool(state_changed or cursor_changed),
                )
                return {}

            receipt_objs, _orphans = _session_receipts(cwd, st, _extract_explicit_receipts(payload))
            seen_keys = set(st.get("alerted_receipt_keys") or ())
            cur_keys: list[str] = []
            top_alert = build_top_receipt_alert(
                receipt_objs, max_chars=900, _alert_keys=cur_keys, _exclude_keys=seen_keys,
            )
            anchors = load_project_anchors(cwd)
            need_anchors = bool(anchors) and not st.get("anchors_injected")
            need_alert = bool(top_alert) and bool(cur_keys) and any(k not in seen_keys for k in cur_keys)
            if need_anchors or need_alert:
                if need_anchors:
                    st["anchors_injected"] = True
                if need_alert:
                    st["alerted_receipt_keys"] = _normalize_alerted_keys(st.get("alerted_receipt_keys"), cur_keys)
                if client == "antigravity":
                    health_md = _build_agy_user_markdown_health(state_dir, act, st)
                    if not _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=True):
                        return {}
                    first_ctx = "\n\n".join(
                        b for b, ok in ((top_alert, need_alert), (anchors, need_anchors)) if ok and b
                    )
                    return _agy_inject(first_ctx, user_markdown=health_md)
                sat_hits: set[str] = set()
                saturation_note = _build_session_health_advisory(
                    state_dir, sid, act, include_compactions=False,
                    compaction_count=int(st.get("compaction_count", 0)), st=st, _hits=sat_hits,
                )
                if "health_saturation" in sat_hits:
                    st["saturation_advisory_emitted"] = True
                if not _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=True):
                    return {}
                first_ctx = "\n\n".join(
                    b for b, ok in ((top_alert, need_alert), (anchors, need_anchors)) if ok and b
                )
                if not first_ctx:
                    return {}
                injected_text = f"{first_ctx}\n\n{saturation_note}" if saturation_note else first_ctx
                return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": injected_text}}

            if client == "antigravity":
                health_md = _build_agy_user_markdown_health(state_dir, act, st)
                if health_md:
                    if not _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=True):
                        return {}
                    return _agy_inject("", user_markdown=health_md)
            else:
                sat_hits = set()
                saturation_note = _build_session_health_advisory(
                    state_dir, sid, act, include_compactions=False,
                    compaction_count=int(st.get("compaction_count", 0)), st=st, _hits=sat_hits,
                )
                if saturation_note and "health_saturation" in sat_hits:
                    st["saturation_advisory_emitted"] = True
                    if not _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=True):
                        return {}
                    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": saturation_note}}

            need_save = bool(
                state_changed
                or cursor_changed
                or (
                    tp_verified
                    and not act.get("read_failed")
                    and (
                        truncated
                        or cursor_migrated
                        or act["user_turn_count"] != prev_turn
                        or int(act["scan_offset"]) - prev_offset >= _CURSOR_PERSIST_STRIDE
                    )
                )
            )
            _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=need_save)
    except (TimeoutError, OSError, ValueError):
        return {}

    return {}


def handle_session_start(
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    hook_event: str = "SessionStart",
    force_recovery: bool = False,
    plugin_root: Path | None = None,
) -> dict[str, Any]:
    """SessionStart 与 SessionRestoreAfterCompaction：置顶有损压缩与审查否决告警，恢复四节结构化课题基准与用户原话。"""
    sub_st: dict[str, Any] = {}
    sub_tp: list[tuple[Path, os.stat_result]] = []
    cwd = _resolve_cwd(payload, plugin_root=plugin_root, _status=sub_st)
    if (
        cwd is None
        or sub_st.get("read_failed")
        or transcript.is_subagent_payload(payload, client=client, workspace=cwd, _status=sub_st, _resolved_tp=sub_tp)
        or sub_st.get("read_failed")
    ):
        return {}
    source = str(payload.get("source") or "").casefold()
    is_compaction = (
        force_recovery
        or hook_event == "SessionRestoreAfterCompaction"
        or source in ("compact", "compaction", "restore")
        or str(payload.get("isCompaction")).strip().casefold() in ("true", "1")
    )
    is_recovery = is_compaction or source == "resume"
    default_budget = 7600 if client == "antigravity" else DEFAULT_TOTAL_BUDGET
    raw_budget = payload.get("injection_budget_chars") or payload.get("injectionBudgetChars")
    budget = raw_budget if (type(raw_budget) is int and raw_budget > 0) else default_budget

    sid = _extract_session_id(payload)
    agy_health_md = ""
    ctx = ""
    with contextlib.ExitStack() as stack:
        lock_held = False
        if sid:
            try:
                stack.enter_context(phase_anchor_lock(state_dir, sid))
                lock_held = True
            except (TimeoutError, OSError, ValueError):
                pass

        if sid and lock_held:
            st, state_ok = _load_phase_anchor_state_with_status(state_dir, sid)
        else:
            st, state_ok = ({}, not bool(sid))
        can_persist = bool(sid) and lock_held and state_ok
        if sid and not can_persist:
            return {}
        act: dict[str, Any] | None = None
        dirty = can_persist and _ensure_session_start(st)
        orig_compactions = int(st.get("compaction_count", 0))
        orig_sat = bool(st.get("saturation_advisory_emitted", False))
        orig_adv_cp = int(st.get("last_health_advisory_compaction", 0))
        prev_cp = int(st.get("last_checkpoint_step", -1))
        latest_cp = -1
        tp_verified = False
        tp_path: Any = sub_tp[0][0] if (is_recovery and sub_tp) else (None if is_recovery else _UNSET)
        tp_stat: os.stat_result | None = sub_tp[0][1] if (is_recovery and sub_tp) else None
        pending_prompts: list[tuple[str, str, bool]] = []

        if can_persist:
            if client == "antigravity" and is_recovery:
                tp_verified = tp_path is not None
                new_events: list[tuple[str, str, bool]] = []
                prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
                act = (
                    transcript.inspect_turn_activity(
                        tp_path, sid, prev_cursor=prev_cursor, _path_verified=True,
                        _expected_stat=tp_stat, _verify_content=True, new_user_events=new_events,
                    )
                    if tp_path is not None
                    else {}
                )
                if tp_verified and act.get("read_failed"):
                    return {}
                elif tp_verified:
                    if act.get("cursor_reset"):
                        if not _is_lossless_cursor_rollover(prev_cursor, act, prev_cp):
                            st["last_checkpoint_step"] = -1
                            prev_cp = -1
                        dirty = True
                    uw_st: dict[str, Any] = {}
                    if (
                        new_events
                        and not act.get("prefix_chain_matched")
                        and (bool(act.get("cursor_reset")) or _is_unadvanced_cursor(prev_cursor))
                        and _resolve_last_recorded_digest(state_dir, sid, st, _status=uw_st)
                    ):
                        _strip_recorded_event_prefix(state_dir, sid, new_events, _status=uw_st)
                    if uw_st.get("read_failed"):
                        return {}
                    if new_events and transcript.valid_session_id(sid):
                        for text, turn_key, is_card in new_events:
                            masked = mask_sensitive_user_text(text)
                            if not masked:
                                continue
                            digest = hashlib.sha256(masked.encode("utf-8", errors="replace")).hexdigest()
                            prev_key = st.get("last_recorded_turn_key")
                            pending_prompts.append((masked, turn_key, False))
                            if not is_card and (digest != st.get("last_recorded_prompt_digest") or turn_key != prev_key):
                                st["last_recorded_prompt_digest"] = digest
                                st["last_recorded_turn_key"] = turn_key
                                dirty = True
                    snap = _cursor_snapshot(act)
                    if st.get("cursor") != snap:
                        st["cursor"] = snap
                        dirty = True
                    latest_cp = int(act.get("latest_checkpoint_step", -1))
                if tp_verified and not act.get("read_failed") and latest_cp >= 0 and latest_cp <= prev_cp:
                    synced_cp = max(orig_compactions, int(act.get("checkpoint_count", 0)))
                    if synced_cp != orig_compactions:
                        st["compaction_count"] = synced_cp
                        dirty = True
                    if is_compaction and not force_recovery and source != "resume":
                        _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=dirty)
                        return {}
                elif is_compaction and not (tp_verified and act.get("read_failed")):
                    st["compaction_count"] = max(orig_compactions + 1, int(act.get("checkpoint_count", 0)))
            elif is_compaction:
                st["compaction_count"] = orig_compactions + 1

        included: set[str] = set()
        cur_alert_keys: list[str] = []
        rec_read_failed = False
        if is_recovery:
            rec_meta: dict[str, Any] = {}
            ctx = build_recovery_context(
                cwd, payload, client=client, state_dir=state_dir, max_total_chars=budget,
                _activity=act, _state=st if can_persist else None, _submitted="",
                _included=included, _alert_keys=cur_alert_keys, _meta=rec_meta,
                _pending_prompts=pending_prompts, _transcript_path=tp_path,
                _expected_stat=tp_stat, _verify_content=True,
            )
            rec_read_failed = bool(rec_meta.get("read_failed"))
            if rec_read_failed or bool(act and act.get("read_failed")):
                return {}
            if bool(rec_meta.get("budget_starved")) and not ctx:
                if can_persist:
                    st["compaction_count"] = orig_compactions
                    st["saturation_advisory_emitted"] = orig_sat
                    st["last_health_advisory_compaction"] = orig_adv_cp
                    _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=dirty)
                return {}
            if can_persist:
                if int(st.get("compaction_count", 0)) != orig_compactions:
                    dirty = True
                if client == "antigravity" and act is not None and not act.get("read_failed"):
                    if latest_cp > prev_cp:
                        st["last_checkpoint_step"] = latest_cp
                        dirty = True
                    prev_adv = int(st.get("last_health_advisory_compaction", 0))
                    prev_sat = bool(st.get("saturation_advisory_emitted", False))
                    agy_health_md = _build_agy_user_markdown_health(state_dir, act, st)
                    if (
                        int(st.get("last_health_advisory_compaction", 0)) != prev_adv
                        or bool(st.get("saturation_advisory_emitted", False)) != prev_sat
                    ):
                        dirty = True
        else:
            receipt_objs, _orphans = _session_receipts(cwd, st, _extract_explicit_receipts(payload))
            seen_keys = set(st.get("alerted_receipt_keys") or ()) if can_persist else set()
            top_alert = build_top_receipt_alert(
                receipt_objs, max_chars=min(budget, 900, max(240, budget * 2 // 5)),
                _alert_keys=cur_alert_keys, _exclude_keys=seen_keys,
            )
            anchor_room = max(0, budget - (len(top_alert) + 2 if top_alert else 0))
            anchors = (
                ""
                if anchor_room < 64 or (can_persist and st.get("anchors_injected"))
                else load_project_anchors(cwd, max_bytes=min(DEFAULT_ANCHOR_BUDGET, anchor_room))
            )
            ctx = "\n\n".join(b for b in (top_alert, anchors) if b)
            if top_alert:
                included.add("alert")
            if anchors:
                included.add("anchors")

        if can_persist:
            if "anchors" in included and not st.get("anchors_injected"):
                st["anchors_injected"] = True
                dirty = True
            if "health_saturation" in included and not st.get("saturation_advisory_emitted"):
                st["saturation_advisory_emitted"] = True
                dirty = True
            if "health_compaction" in included:
                eff_cp = max(
                    int(st.get("compaction_count", 0)),
                    int(act.get("checkpoint_count", 0)) if isinstance(act, dict) else 0,
                )
                if eff_cp > int(st.get("last_health_advisory_compaction", 0)):
                    st["last_health_advisory_compaction"] = eff_cp
                    dirty = True
            if is_recovery:
                if not rec_read_failed:
                    target_keys = _normalize_alerted_keys(cur_alert_keys)
                    if st.get("alerted_receipt_keys") != target_keys:
                        st["alerted_receipt_keys"] = target_keys
                        dirty = True
            elif cur_alert_keys:
                merged_keys = _normalize_alerted_keys(st.get("alerted_receipt_keys"), cur_alert_keys)
                if st.get("alerted_receipt_keys") != merged_keys:
                    st["alerted_receipt_keys"] = merged_keys
                    dirty = True
            if not _commit_session_turn(state_dir, sid, pending_prompts, st, need_state_save=dirty):
                return {}

    if not ctx and not agy_health_md:
        return {}
    if client == "antigravity":
        return _agy_inject(ctx, user_markdown=agy_health_md)
    return {"hookSpecificOutput": {"hookEventName": hook_event, "additionalContext": ctx}}

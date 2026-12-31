# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""历史归档兼容入口、配置、同步调度与云盘交付。"""
from __future__ import annotations

import collections
import contextlib
import datetime as dt
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.history import history_store as store
    from runtime.history import history_sanitize as sanitize
    from runtime.history import history_sources as session_sources
    from runtime.history import history_query as query
    from runtime.history import history_collect as collect
    from runtime.history import transcript_events as card_events
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    _here = str(Path(__file__).resolve().parent)
    if _here not in sys.path:
        sys.path.insert(0, _here)
    import core
    import history_store as store
    import history_sanitize as sanitize
    import history_sources as session_sources
    import history_query as query
    import history_collect as collect
    import transcript_events as card_events


# 旧调用方从本模块取得会话解析与采集符号。下层模块不依赖本入口。
_text = sanitize._text
_time = sanitize._time
_PRIVATE_KEY_BEGIN_RE = sanitize._PRIVATE_KEY_BEGIN_RE
_PRIVATE_KEY_END_RE = sanitize._PRIVATE_KEY_END_RE
_safe_message = sanitize.safe_message
_closed_fence_pattern = sanitize._closed_fence_pattern
_HOST_TAG_NAMES = sanitize._HOST_TAG_NAMES
_OPEN_TAG_ATTRS_PAT = sanitize._OPEN_TAG_ATTRS_PAT
_ATX_HEADING_RE = sanitize._ATX_HEADING_RE
_ANY_TAG_TOKEN_RE = sanitize._ANY_TAG_TOKEN_RE
_BRIDGE_TAG_TOKEN_RE = sanitize._BRIDGE_TAG_TOKEN_RE
_BRIDGE_TAG_NAMES_CF = sanitize._BRIDGE_TAG_NAMES_CF
_HOST_BLOCK = sanitize._HOST_BLOCK
_CLOSED_FENCE_RE = sanitize._CLOSED_FENCE_RE
_FENCED_OR_HOST_TOKEN_RE = sanitize._FENCED_OR_HOST_TOKEN_RE
_METADATA = sanitize._METADATA
_FENCED_OR_SKILL_BLOCK_RE = sanitize._FENCED_OR_SKILL_BLOCK_RE
_unpack_any_tag = sanitize._unpack_any_tag
_FENCED_OR_CODEX_REPLY_RE = sanitize._FENCED_OR_CODEX_REPLY_RE
_parse_fence_line = sanitize._parse_fence_line
_inner_has_same_open_fence = sanitize._inner_has_same_open_fence
_has_unclosed_fence_in_tail = sanitize._has_unclosed_fence_in_tail
_collect_simple_closed_fence_spans = sanitize._collect_simple_closed_fence_spans
_mask_closed_fences_and_inline_code = sanitize._mask_closed_fences_and_inline_code
_is_valid_fenced_block = sanitize._is_valid_fenced_block
_sub_outside_valid_fences = sanitize._sub_outside_valid_fences
_scan_valid_fence_spans = sanitize._scan_valid_fence_spans
_mask_valid_fences = sanitize._mask_valid_fences
_format_codex_question_reply = sanitize._format_codex_question_reply
_scan_cm_code_spans = sanitize._scan_cm_code_spans
_inline_code_spans_in_line = sanitize._inline_code_spans_in_line
_inline_code_spans_in_region = sanitize._inline_code_spans_in_region
_top_single_line_inline_spans = sanitize._top_single_line_inline_spans
_code_span_inner = sanitize._code_span_inner
_cm_normalize_code_inner = sanitize._cm_normalize_code_inner
_has_tight_word_bridge = sanitize._has_tight_word_bridge
_is_safe_top_inline_open_tag = sanitize._is_safe_top_inline_open_tag
_scan_raw_closed_fences = sanitize._scan_raw_closed_fences
_is_struct_broken_fence = sanitize._is_struct_broken_fence
_sub_fences_in_broken = sanitize._sub_fences_in_broken
_strip_stolen_crossline_bt = sanitize._strip_stolen_crossline_bt
_find_host_close_span = sanitize._find_host_close_span
_strip_host_outside_valid_fences = sanitize._strip_host_outside_valid_fences
_clean = sanitize.clean
_FINISH_INTERNAL_KEYS = sanitize._FINISH_INTERNAL_KEYS
_FINISH_META_KEYS = sanitize._FINISH_META_KEYS
_FINISH_HIDDEN_TRUTHY_KEYS = sanitize._FINISH_HIDDEN_TRUTHY_KEYS
_FINISH_POTENTIAL_HIDDEN_KEYS = sanitize._FINISH_POTENTIAL_HIDDEN_KEYS
_FINISH_WS_RE = sanitize._FINISH_WS_RE
_FINISH_JSON_KEY_COLON_RE = sanitize._FINISH_JSON_KEY_COLON_RE
_FINISH_JSON_STR_VAL_RE = sanitize._FINISH_JSON_STR_VAL_RE
_FINISH_SINGLE_STR_VAL_RE = sanitize._FINISH_SINGLE_STR_VAL_RE
_FINISH_JSON_SCALAR_VAL_RE = sanitize._FINISH_JSON_SCALAR_VAL_RE
_FINISH_VALID_SCALAR_RE = sanitize._FINISH_VALID_SCALAR_RE
_FINISH_TRUNC_SCALAR_RE = sanitize._FINISH_TRUNC_SCALAR_RE
_HIDDEN_NUM_PREFIX_RE = sanitize._HIDDEN_NUM_PREFIX_RE
_QUOTED_HIDDEN_NUM_CLOSED_RE = sanitize._QUOTED_HIDDEN_NUM_CLOSED_RE
_QUOTED_HIDDEN_NUM_TRUNC_RE = sanitize._QUOTED_HIDDEN_NUM_TRUNC_RE
_FINISH_OBJ_TAIL_AFTER_VAL_RE = sanitize._FINISH_OBJ_TAIL_AFTER_VAL_RE
_FINISH_ALT_KEY_COLON_RE = sanitize._FINISH_ALT_KEY_COLON_RE
_FINISH_ESCAPED_KEY_COLON_RE = sanitize._FINISH_ESCAPED_KEY_COLON_RE
_FINISH_INTER_GAP_RE = sanitize._FINISH_INTER_GAP_RE
_FINISH_OBJ_END_GAP_RE = sanitize._FINISH_OBJ_END_GAP_RE
_FINISH_ARR_END_GAP_RE = sanitize._FINISH_ARR_END_GAP_RE
_LENIENT_ESC_TOKEN_RE = sanitize._LENIENT_ESC_TOKEN_RE
_JSON_CTRL_ESCAPES = sanitize._JSON_CTRL_ESCAPES
_CTRL_FOLD_RE = sanitize._CTRL_FOLD_RE
_classify_mantissa = sanitize._classify_mantissa
_classify_hidden_num_prefix = sanitize._classify_hidden_num_prefix
_classify_quoted_hidden_num = sanitize._classify_quoted_hidden_num
_decode_lenient_escape_body = sanitize.decode_lenient_escape_body
_decode_lenient_json_str = sanitize.decode_lenient_json_str
_match_hidden_str_words = sanitize._match_hidden_str_words
_is_hidden_kv = sanitize.is_hidden_kv
_is_sensitive_or_internal_key = sanitize.is_sensitive_or_internal_key
_FINISH_STR_OVERRIDE_HIDDEN_KEYS = sanitize._FINISH_STR_OVERRIDE_HIDDEN_KEYS
_check_escaped_fragment_keys = sanitize.check_escaped_fragment_keys
_check_alt_keys_in_gap = sanitize.check_alt_keys_in_gap
_safe_redact_finish_str = sanitize.safe_redact_finish_str
_FINISH_HIDDEN_FRAG_KEY_RE = sanitize._FINISH_HIDDEN_FRAG_KEY_RE
_FRAG_QUOTE_PREFIX_RE = sanitize._FRAG_QUOTE_PREFIX_RE
_FRAG_VAL_TOK_RE = sanitize._FRAG_VAL_TOK_RE
_FRAG_VAL_CLOSE_RE = sanitize._FRAG_VAL_CLOSE_RE
_scan_cand_hidden_kv_fragment = sanitize._scan_cand_hidden_kv_fragment
_has_hidden_kv_fragment = sanitize.has_hidden_kv_fragment
_has_mismatched_brackets = sanitize.has_mismatched_brackets
_is_self_contained_subslice = sanitize.is_self_contained_subslice
_scan_json_container_span = sanitize.scan_json_container_span
_scan_balanced_json_container = sanitize._scan_balanced_json_container
_apply_merged_spans = sanitize._apply_merged_spans
_redact_ctrl_fold_strict = sanitize._redact_ctrl_fold_strict
_redact_with_ctrl_fold = sanitize.redact_with_ctrl_fold
_scrub_finish_obj = sanitize.scrub_finish_obj
_decode_lenient_with_map = sanitize._decode_lenient_with_map
_parse_meta_float = sanitize.parse_meta_float
_redacted_body_spans_for_path = sanitize._redacted_body_spans_for_path
_redact_lenient_finish_val = sanitize.redact_lenient_finish_val

_CLIENTS = session_sources._CLIENTS
_EXTENSIONS = session_sources._EXTENSIONS
_hidden = session_sources._hidden
_DSH_TRANSCRIPT = session_sources._DSH_TRANSCRIPT
_DSH_VISIBLE = session_sources._DSH_VISIBLE
_DSH_HUMAN_USER_SOURCES = session_sources._DSH_HUMAN_USER_SOURCES
_DSH_RECEIPT_SOURCES = session_sources._DSH_RECEIPT_SOURCES
_AGY_DELEGATED_SYS_RE = session_sources._AGY_DELEGATED_SYS_RE
_SAFE_FAILURES = session_sources._SAFE_FAILURES
_mapping = session_sources._mapping
_is_hidden_finish_meta_obj = session_sources._is_hidden_finish_meta_obj
_obj_has_sensitive_or_internal_key = session_sources._obj_has_sensitive_or_internal_key
_scrub_finish_inner = session_sources._scrub_finish_inner
_scrub_malformed_finish_json = session_sources._scrub_malformed_finish_json
_visible_finish_payload = session_sources._visible_finish_payload
_visible_finish_with_meta = session_sources._visible_finish_with_meta
_extract_finish_text = session_sources._extract_finish_text
_filter_user_content_blocks = session_sources._filter_user_content_blocks
_blocks = session_sources._blocks
_decode = session_sources._decode
_denied_cwd = session_sources._denied_cwd
_AGY_TOOL_PATH_KEYS = session_sources._AGY_TOOL_PATH_KEYS
_decode_file_uri_path = session_sources._decode_file_uri_path
_agy_tool_paths = session_sources._agy_tool_paths
_event_directories = session_sources._event_directories
parse = session_sources.parse
_visible_events = session_sources._visible_events
read_events = session_sources.read_events
_dsh_home = session_sources._dsh_home
_opencode_data_dir = session_sources._opencode_data_dir
roots = session_sources.roots
private_session_tree = session_sources.private_session_tree
_walk = session_sources._walk
_git_project = session_sources._git_project
_match_project = session_sources._match_project
project = session_sources.project
_item = session_sources._item
session_doc = session_sources.session_doc
_sql_seen = session_sources._sql_seen
_sql_merge = session_sources._sql_merge
_restricted_sql = session_sources._restricted_sql
_sql_directory = session_sources._sql_directory
_sql_origin_valid = session_sources._sql_origin_valid
_sql_message_fields = session_sources._sql_message_fields
_SQL_ROLES = session_sources._SQL_ROLES
_SQL_ROLES_CF = session_sources._SQL_ROLES_CF
_SQL_VISIBLE_CF = session_sources._SQL_VISIBLE_CF
_sql_role_for = session_sources._sql_role_for
_sql_is_visible_tag = session_sources._sql_is_visible_tag
_sql_rows = session_sources._sql_rows
_sql_group = session_sources._sql_group
_classify_external_sqlite_issue = session_sources._classify_external_sqlite_issue
_opencode_is_archived = session_sources._opencode_is_archived
_opencode_flag_true = session_sources._opencode_flag_true
_opencode_parse_json_dict = session_sources._opencode_parse_json_dict
_opencode_visible_part = session_sources._opencode_visible_part
_opencode_inline_blocks = session_sources._opencode_inline_blocks
_opencode_has_text = session_sources._opencode_has_text
_opencode_extract_session_events = session_sources._opencode_extract_session_events
_space_failure = session_sources._space_failure
_overlap = session_sources._overlap

_CODEX_ROLLOUT_NAME_RE = query._CODEX_ROLLOUT_NAME_RE
_CODEX_ROLLOUT_SUFFIXES = query._CODEX_ROLLOUT_SUFFIXES
_CODEX_SID_TOKEN_RE = query._CODEX_SID_TOKEN_RE
_CODEX_STATE_DB_RE = query._CODEX_STATE_DB_RE
_CODEX_HISTORY_DB_RE = query._CODEX_HISTORY_DB_RE
_strip_rollout_suffix = query._strip_rollout_suffix
_parse_codex_rollout_stem = query._parse_codex_rollout_stem
_extract_epoch_for_sid = query._extract_epoch_for_sid
_clean_db_fs_path_str = query._clean_db_fs_path_str
_discover_codex_sqlite_files = query._discover_codex_sqlite_files
_read_threads_table_into = query._read_threads_table_into
_sql_table_indexed_lead_cols = query._sql_table_indexed_lead_cols
_sql_layouts = query._sql_layouts
_iter_distinct_sql_sids = query._iter_distinct_sql_sids

_legacy = collect._legacy
_receipt_facts = session_sources._receipt_facts
_project_docs = session_sources._project_docs
_load_codex_threads_index = collect._load_codex_threads_index
_sql_documents = collect._sql_documents
_sql_sessions = collect._sql_sessions
_opencode_sessions = collect._opencode_sessions
_is_valid_agy_full_transcript = collect._is_valid_agy_full_transcript
_transcripts = collect._transcripts
_session = collect._session
_project_moves = collect._project_moves
_agy_brain_session_dir = collect._agy_brain_session_dir
_agy_brain_plan_stat_sig = collect._agy_brain_plan_stat_sig
_agy_brain_plan_docs = collect._agy_brain_plan_docs
_probe_codex_rollout_header = collect._probe_codex_rollout_header
_group_codex_rollout_shards = collect._group_codex_rollout_shards
_rewrite_codex_epoch_row_ids = collect._rewrite_codex_epoch_row_ids
_codex_merged_session = collect._codex_merged_session
_find_codex_sibling_shards_for_stop = collect._find_codex_sibling_shards_for_stop
_NEGATIVE_STAT_ISSUE_CODES = collect._NEGATIVE_STAT_ISSUE_CODES
_mark_excluded_file = collect._mark_excluded_file
_stop_documents = collect._stop_documents
_documents = collect._documents


def _next_order(state):
    """在历史库写锁内分配序号，避免时钟回拨、文件时间精度和重复内容改变交付顺序。"""
    clock = sanitize.safe_path(state / "pending-order.json")
    if core.win_fs_path(clock).exists():
        previous = store.read_json(clock)["order"]
        if type(previous) is not int or previous < 0:
            raise ValueError("invalid_pending_order")
    else:
        previous = 0
        for file in store._pending_files(state):
            try:
                order = store.read_json(file, max_bytes=store.MAX_PENDING_PACKET).get("order", core.win_fs_path(file).lstat().st_mtime_ns)
                if type(order) is int:
                    previous = max(previous, order)
            except (OSError, ValueError, TypeError, RecursionError):
                continue
    order = max(time.time_ns(), previous + 1)
    store.save(clock, {"order": order})
    return order


def _pending_origins(packet):
    """旧记录只区分首个源文件，合并后的其余路径可能是源文件或工作目录。"""
    origins = packet.get("origins", [])
    files = packet.get("source_files", origins[:1] if isinstance(origins, list) else [])
    if (not isinstance(origins, list) or not isinstance(files, list)
            or not all(isinstance(p, str) and p for p in origins)
            or files[:1] != origins[:1] or not all(p in origins for p in files)):
        raise ValueError("damaged_pending")
    return origins, files


def _scratch_source(paths):
    return any(sanitize.is_antigravity_scratch(Path(os.path.normpath(p))) for p in paths)


def _permitted_origins(packet, exclude, blocked_dsh_home, cfg=None):
    """入队与交付共用同一判据。当前正文相同不能补足旧件缺失的来源证据。"""
    eff_excl = tuple(dict.fromkeys([*(exclude or ()), *sanitize.effective_exclusions(cfg)]))
    raw, files = _pending_origins(packet)
    if (_scratch_source(files)
            or ("source_files" not in packet and _scratch_source(raw[1:]))
            or (not raw and (eff_excl or blocked_dsh_home is not None
                             or packet["item"]["client"] in ("antigravity", "dsh")))
            or (packet.get("origins_format") != 2 and (eff_excl or blocked_dsh_home is not None))):
        return None
    origins = [Path(os.path.normpath(value)) for value in raw]
    if any(sanitize.is_excluded_path(p, eff_excl) for p in origins) or any(sanitize.is_excluded_path(v, eff_excl) for v in raw):
        return None
    # 离线入队后才可能收到 Stop，交付不能只依赖本轮枚举出的原件。
    if eff_excl and cfg and any(sanitize.is_excluded_path(cwd, eff_excl)
                                for p in origins for cwd in store.stop_directories(p, cfg)):
        return None
    dsh_files = set()
    if packet["item"]["client"] == "dsh":
        dsh_files.update(files if "source_files" in packet else raw)
    if blocked_dsh_home is not None and any(
            sanitize.is_dsh_headless(p, blocked_dsh_home, dsh_source=source in dsh_files)
            for p, source in zip(origins, raw)):
        return None
    return origins


def purge_excluded_pending(
    state: Path,
    exclude=(),
    blocked_dsh_home=None,
    cfg: dict | None = None,
    issues: list[str] | None = None,
) -> int:
    """立即删除 pending/ 下任何命中排除规则或被拒来源的暂存包，确保 pending/ 零正文残留。"""
    eff_excl = tuple(dict.fromkeys([*(exclude or ()), *sanitize.effective_exclusions(cfg)]))
    denied_sources = (cfg or {}).get("_denied_sources") or ()
    removed = 0
    for pfile in list(store._pending_files(state)):
        should_remove = False
        src_files: list[str] = []
        try:
            pkt = store.read_json(pfile, max_bytes=store.MAX_PENDING_PACKET)
            if isinstance(pkt.get("item"), dict):
                raw_origins, src_files = _pending_origins(pkt)
                origins = _permitted_origins(pkt, eff_excl, blocked_dsh_home, cfg)
                if origins is None or any(p in denied_sources for p in origins):
                    should_remove = True
                elif any(sanitize.is_excluded_path(o, eff_excl) for o in raw_origins):
                    should_remove = True
            else:
                raw_cands = [
                    v
                    for k in ("workspace_path", "workspacePath", "cwd", "project_path", "transcript_path", "path", "file")
                    for v in (pkt.get(k),)
                    if isinstance(v, str) and v.strip()
                ]
                if any(sanitize.is_excluded_path(v, eff_excl) for v in raw_cands):
                    should_remove = True
                    hint = pkt.get("transcript_path") or pkt.get("file") or pkt.get("path")
                    if isinstance(hint, str) and hint.strip():
                        src_files = [hint.strip()]
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            continue
        if should_remove:
            pstat = None
            with contextlib.suppress(OSError, ValueError):
                pstat = store.regular(pfile)
            if src_files:
                excl_map = (cfg or {}).get("_excluded_seen_map")
                for sf in src_files:
                    with contextlib.suppress(OSError, ValueError):
                        rec = collect.record_excluded_seen(state, sf)
                        if isinstance(excl_map, dict):
                            excl_map[rec["path_sha256"]] = rec
            elif pstat is not None:
                with contextlib.suppress(OSError, ValueError):
                    collect.record_excluded_seen(state, pfile, st=pstat)
            try:
                if pstat is None or not os.path.samestat(pstat, store.regular(pfile)):
                    raise ValueError("pending_changed")
                core.win_fs_path(pfile).unlink()
                removed += 1
            except (OSError, ValueError):
                if issues is None:
                    raise
                issues.append("pending_excluded_delete_failed")
    return removed


def _pending_bytes(state: Path) -> int:
    return sum(store.regular(path).st_size for path in store._pending_files(state))


def _save_pending_packet(target: Path, packet: dict, cfg: dict | None, *, side=None, scheduled=False, warnings_out=None):
    """入队和记录追加前缀共用预算。交付线程串行复检空间、写入并更新本轮累计值。"""
    state = target.parent.parent
    encoded = json.dumps(packet, ensure_ascii=False).encode("utf8")
    if len(encoded) > store.MAX_PENDING_PACKET:
        raise ValueError("document_oversize")
    with store._JSON_WRITE_LOCK:
        used = None
        if cfg is not None or side is not None:
            bound = store.check_storage_budget(state, cfg, side=side, required_bytes=len(encoded),
                                         scheduled=scheduled, warnings_out=warnings_out)
            if not bound:
                # 未确认宿主卷时，存量只盘点一次。原子替换期间新旧文件并存，重写也计入本轮预算。
                used = (cfg or {}).get("_unbound_pending_bytes")
                if used is None:
                    try:
                        used = _pending_bytes(state)
                    except (OSError, ValueError) as exc:
                        raise store.StorageBudgetError("host_disk_unknown", "unknown_pending_size") from exc
                    if cfg is not None:
                        cfg["_unbound_pending_bytes"] = used
                if used + len(encoded) > store._WSL_SMALL_WRITE_BYTES:
                    raise store.StorageBudgetError("host_disk_unknown", "pending_write_limit")
        store._save_local_bytes(target, encoded, state=state)
        if used is not None and cfg is not None:
            cfg["_unbound_pending_bytes"] = used + len(encoded)


def queue(
    state,
    item,
    text,
    dry,
    *,
    exclude=(),
    blocked_dsh_home=None,
    cfg: dict | None = None,
    side: str | None = None,
    scheduled: bool = False,
    warnings_out: list[str] | None = None,
):
    data = text.encode("utf8")
    if len(data) > sanitize.MAX_DOCUMENT:
        raise ValueError("document_oversize")
    info = {k: v for k, v in item.items() if k not in ("_sources", "_source_files", "_cwd_candidates")}
    info.update(path=store.make_path(item), sha256=store.fingerprint(data))
    origins = item.get("_sources", [])
    raw_source_files = item.get("_source_files")
    source_files = (
        list(raw_source_files)
        if isinstance(raw_source_files, (list, tuple)) and raw_source_files
        else origins[:1]
    )
    packet = {"item": info, "body": text, "origins": origins, "source_files": source_files, "origins_format": 2}
    if _permitted_origins(packet, exclude, blocked_dsh_home, cfg) is None:
        raise ValueError("excluded_source")
    if not dry:
        # 不同来源或工作目录需要独立核对。旧式文件名仍由 flush 遍历，原件不改写。
        pkt_key = sanitize.digest(info["path"], info["sha256"], origins)
        target = sanitize.safe_path(state / "pending" / (pkt_key + ".json"))
        old = store.read_json(target, max_bytes=store.MAX_PENDING_PACKET) if core.win_fs_path(target).exists() else None
        if old is not None:
            if (old["body"] != text or old["item"] != info or old.get("origins_format") != 2
                    or _pending_origins(old) != (origins, source_files)):
                raise ValueError("damaged_pending")
            if "append_base_bytes" in old:
                packet["append_base_bytes"] = old["append_base_bytes"]
        packet["order"] = _next_order(state)
        _save_pending_packet(target, packet, cfg, side=side, scheduled=scheduled, warnings_out=warnings_out)
    return info


class _UnconfirmedDocument(ValueError):
    """正文与清单不符，仅允许后续同路径、同摘要的暂存项回证此次交付。"""

    def __init__(self, rel, sha256):
        super().__init__("destination_changed")
        self.document = (rel, sha256)


def _pending_body(packet: dict) -> bytes:
    if not isinstance(packet.get("body"), str):
        raise ValueError("damaged_pending")
    return packet["body"].encode("utf8")


def _deliver_pending_doc(cfg: dict, root: Path, docs: dict, file: Path, packet: dict, rel: str,
                         *, confirm_only=False) -> tuple[Path, dict, int]:
    """向云盘目标交付单份暂存文档；仅并发不同目标路径，清单状态由主线程汇总更新。"""
    row = packet["item"]
    raw = _pending_body(packet)
    changes = {}
    content = sanitize.safe_path(root / rel)
    prev = docs.get(rel)
    if confirm_only or core.win_fs_path(content).exists():
        previous = store.read_bytes(content, cloud=True)
        if previous == raw:
            # 上次可能在正文写入后、清单发布前中断。须能回证旧正文。
            if prev and prev["sha256"] != row["sha256"]:
                size = packet.get("append_base_bytes")
                if not (type(size) is int and 0 <= size < len(raw)
                        and store.fingerprint(raw[:size]) == prev["sha256"]):
                    archived = {**prev, "revision": True}
                    version = store.make_path(archived)
                    old = sanitize.safe_path(root / version)
                    if not core.win_fs_path(old).exists():
                        raise ValueError("missing_previous_document")
                    if store.fingerprint(store.read_bytes(old, cloud=True)) != prev["sha256"]:
                        raise ValueError("revision_changed")
                    changes[version] = {**archived, "path": version}
            return file, {**changes, rel: row}, 0
        if confirm_only:
            raise ValueError("destination_changed")
        previous_sha = store.fingerprint(previous)
        if not prev or previous_sha != prev["sha256"]:
            raise _UnconfirmedDocument(rel, previous_sha)
        if raw.startswith(previous):
            # 仅在本机记录追加前的长度，恢复时仍须用旧清单摘要核实前缀。
            _save_pending_packet(file, {**packet, "append_base_bytes": len(previous)}, cfg,
                                 side=cfg.get("_sync_side"), scheduled=bool(cfg.get("_scheduled")),
                                 warnings_out=cfg.get("_storage_warnings"))
        else:
            old_record = {**prev, "revision": True}
            version = store.make_path(old_record)
            old = sanitize.safe_path(root / version)
            if not core.win_fs_path(old).exists():
                query.checked_write(cfg, version, previous)
            if store.read_bytes(old, cloud=True) != previous:
                raise ValueError("revision_changed")
            changes[version] = {**old_record, "path": version}
    elif prev and prev["sha256"] != row["sha256"]:
        # 云端原件暂缺时，不能把改写或可能的追加当作首次写入。
        raise ValueError("missing_previous_document")
    query.checked_write(cfg, rel, raw)
    if store.read_bytes(content, cloud=True) != raw:
        raise ValueError("destination_changed")
    changes[rel] = row
    return file, changes, 1


def _apply_project_reclassifications(
    docs: dict,
    moves: dict,
    verified_sources: dict | None,
    observations,
) -> None:
    """仅在本端来源已重新核对且新旧清单摘要均吻合时声明课题归属变更，旧文件原位保留。"""
    for old, move in moves.items():
        row = docs.get(old)
        if not row:
            continue
        if move is None:
            if "reclassified_to" in row:
                docs[old] = {k: v for k, v in row.items() if k != "reclassified_to"}
            continue
        target, proof = move
        if row.get("reclassified_to") == target:
            continue
        if (proof == row["sha256"] and verified_sources and target in verified_sources
                and docs.get(target, {}).get("sha256") == verified_sources[target]):
            docs[old] = {**row, "reclassified_to": target}
            if observations is not None:
                observations["project_reclassified"] += 1
        elif observations is not None:
            observations["project_reclassification_unverified"] += 1


def flush(state, cfg, issues, *, selected=None, verified_sql=None, verified_sources=None, rebuild=False,
          blocked_dsh_home=None, observations=None):
    """先保存本地副本，再向已核实的设备目录写入。任何失败均保留待补数据。"""
    root = sanitize.safe_path(Path(cfg["dest"]) / store.LIBRARY)
    src = store.owner(cfg)
    ledger = store.load_ledger(cfg, src)
    if not store._can_publish(state, cfg, ledger, issues, rebuild_from=verified_sources if rebuild else None):
        return 0
    original = {**ledger, "docs": ledger["docs"].copy()}
    docs = ledger["docs"]
    dirty = []
    written = 0
    invalid = (ValueError, KeyError, OSError, TypeError, RecursionError)
    superseded_sql = []
    files = []
    for file in store._pending_files(state):
        try:
            header_pkt = store.read_json(file, max_bytes=store.MAX_PENDING_PACKET)
            order = header_pkt.get("order", core.win_fs_path(file).lstat().st_mtime_ns)
            if type(order) is not int or order < 0:
                raise ValueError("invalid_pending_order")
            files.append((order, str(file), file))
            del header_pkt
        except invalid:
            issues.append("pending_or_destination_invalid")
    files.sort(key=lambda entry: (entry[0], entry[1]))

    batch = {}
    failed_groups = set()
    unconfirmed = set()
    staged = set()
    rebuilding = rebuild and "updated" not in original

    def finish():
        count = 0
        for group, pending_write in batch.items():
            try:
                path, changes, n = pending_write.result()
                docs.update(changes)
                staged.update(changes)
                dirty.append(path)
                count += n
            except invalid as exc:
                failed_groups.add(group)
                if isinstance(exc, _UnconfirmedDocument):
                    unconfirmed.add(exc.document)
                if isinstance(exc, store.StorageBudgetError):
                    issues.append(exc.reason)
                else:
                    issues.append("missing_previous_document" if str(exc) == "missing_previous_document"
                                  else "pending_or_destination_invalid")
        batch.clear()
        return count

    def commit():
        nonlocal original
        if (written and dirty) or ledger != original or "updated" not in original:
            query._publish(state, cfg, ledger, original)
            original = {**ledger, "docs": docs.copy()}
        # 写入返回后，云盘仍可能暂时丢失正文或清单。核实本批正文、修订与清单后再移除暂存。
        for rel in staged:
            if store.fingerprint(store.read_bytes(root / rel, cloud=True)) != docs[rel]["sha256"]:
                raise ValueError("destination_changed")
        if (dirty or superseded_sql) and (not store.check_destination(cfg) or store.load_ledger(cfg, src) != ledger):
            raise ValueError("owner_manifest_unconfirmed")
        for file in dirty:
            store.regular(file)
            core.win_fs_path(file).unlink()
        dirty.clear()
        staged.clear()

    def _drop_excluded_pending_file(pfile: Path, src_files: list[str] | tuple[str, ...] = ()) -> None:
        excl_map = cfg.get("_excluded_seen_map")
        for sf in src_files:
            with contextlib.suppress(OSError, ValueError):
                rec = collect.record_excluded_seen(state, sf)
                if isinstance(excl_map, dict):
                    excl_map[rec["path_sha256"]] = rec
        try:
            store.regular(pfile)
            core.win_fs_path(pfile).unlink()
        except (OSError, ValueError):
            issues.append("pending_excluded_delete_failed")

    eff_exclusions = sanitize.effective_exclusions(cfg)
    with ThreadPoolExecutor(max_workers=6) as pool:
        volume = 0
        for order, _fname, file in files:
            try:
                packet = store.read_json(file, max_bytes=store.MAX_PENDING_PACKET)
                row = packet["item"]
                if not isinstance(row, dict):
                    raise ValueError("damaged_pending")
                raw = _pending_body(packet)
                if len(raw) > sanitize.MAX_DOCUMENT:
                    raise ValueError("document_oversize")
                rel = store.make_path(row)
                raw_origins, pkt_src_files = _pending_origins(packet)
                origins = _permitted_origins(packet, eff_exclusions, blocked_dsh_home, cfg)
                if origins is None or any(p in cfg.get("_denied_sources", ()) for p in origins):
                    _drop_excluded_pending_file(file, pkt_src_files)
                    continue
                if selected is not None and rel not in selected:
                    continue
                if cfg.get("_require_origin") and row["client"] in (
                    "antigravity", "codex", "claude", "dsh", "generic", "交接",
                ):
                    if not any(p not in pkt_src_files and Path(p).is_absolute() for p in raw_origins):
                        _drop_excluded_pending_file(file, pkt_src_files)
                        continue
                if cfg.get("_stop_masks") and any(
                        collect.mask_stop_ids(packet["body"], p, cfg) != packet["body"]
                        for p in pkt_src_files):
                    _drop_excluded_pending_file(file, pkt_src_files)
                    continue
                if (row["path"] != rel or store.owner(row) != src or row["sha256"] != store.fingerprint(raw)
                        or packet.get("order", core.win_fs_path(file).lstat().st_mtime_ns) != order):
                    raise ValueError("damaged_pending")
                # 转录缺失后，旧暂存的项目归属也须由本次补录独立核实。
                if (row["client"] == "codex" and row["key"].partition("sql-")[2] in cfg.get("_missing_sql_sessions", ())
                        and (verified_sources or {}).get(rel) != row["sha256"]):
                    _drop_excluded_pending_file(file, pkt_src_files)
                    continue
                if (verified_sql is not None and row["client"] == "codex"
                        and any(query.is_codex_sqlite_name(p.name) for p in origins)
                        and verified_sql.get(rel) != row["sha256"]):
                    if rel in verified_sql:
                        superseded_sql.append((file, rel, row["sha256"]))
                    else:
                        _drop_excluded_pending_file(file, pkt_src_files)
                    continue
                # 同名原件和修订按入队顺序处理。限制在途文档数量和正文总量。
                group = store.make_path({**row, "revision": False}).casefold()
                if group in batch or rel in staged or len(batch) >= 12 or volume + len(raw) > sanitize.MAX_DOCUMENT:
                    written += finish()
                    volume = 0
                # 旧版交付失败时保留该路径后续版本，避免下次重试倒退到较早内容。
                if group in failed_groups:
                    if not rebuilding and (rel, row["sha256"]) in unconfirmed:
                        _, changes, _ = _deliver_pending_doc(cfg, root, docs, file, packet, rel,
                                                            confirm_only=True)
                        docs.update(changes)
                        staged.update(changes)
                        unconfirmed.remove((rel, row["sha256"]))
                    continue
            except invalid:
                issues.append("pending_or_destination_invalid")
                continue
            if rel in staged and not rebuilding:
                commit()
            batch[group] = pool.submit(_deliver_pending_doc, cfg, root, docs, file, packet, rel)
            volume += len(raw)
        written += finish()
    if rebuilding and (issues or any(docs.get(path, {}).get("sha256") != sha
                                     for path, sha in (verified_sources or {}).items())):
        issues.append("owner_manifest_incomplete")
        return written
    _apply_project_reclassifications(docs, cfg.get("_moves", {}), verified_sources, observations)
    commit()
    for file, rel, expected in superseded_sql:
        try:
            old = _pending_body(store.read_json(file, max_bytes=store.MAX_PENDING_PACKET))
            latest = store.read_bytes(root / rel, cloud=True)
            if (not old or store.fingerprint(old) != expected or not latest.startswith(old)
                    or docs.get(rel, {}).get("sha256") != verified_sql[rel]
                    or store.fingerprint(latest) != verified_sql[rel]):
                raise ValueError("destination_changed")
            store.regular(file)
            core.win_fs_path(file).unlink()
        except invalid:
            issues.append("pending_or_destination_invalid")
    return written


def _source_cache(path, issues):
    """损坏的增量索引不能决定采集范围，重新检查来源。文件归属错误仍须停止。"""
    store.regular(path)
    try:
        cache = store.read_json(path)
        for key, item in cache.items():
            if not store._HEX.fullmatch(key) or not isinstance(item, dict):
                raise ValueError("bad_cache_row")
            docs = item["documents"]
            if not isinstance(docs, dict) or not all(isinstance(v, str) for v in docs.values()):
                raise ValueError("bad_cache_documents")
            stat_val = item.get("stat")
            if stat_val is not None and (
                not isinstance(stat_val, list)
                or len(stat_val) != 3
                or not all(type(n) is int for n in stat_val)
            ):
                raise ValueError("bad_cache_stat")
            sql = item.get("sql_seen")
            if sql is not None:
                scope, counts = sql["scope"], sql["counts"]
                suppressed = sql.get("suppressed", [])
                if (not isinstance(suppressed, list) or not all(store._HEX.fullmatch(k) for k in suppressed)
                        or not store._HEX.fullmatch(sql["id"]) or not isinstance(scope, list)
                        or len(scope) != 2 or not all(isinstance(x, str) for x in scope)
                        or not isinstance(counts, dict) or not all(
                            store._HEX.fullmatch(k) and type(v) is int and v > 0 for k, v in counts.items())):
                    raise ValueError("bad_cache_sql")
        return cache
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        issues.append("invalid_source_cache")
        return {}


_SCHEDULER_STATE_FILE = "scheduler_state.json"


def _parse_utc_iso(raw: object) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        return parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def _validate_scheduled_params(interval_minutes: int | None, daily: str | None) -> tuple[int, str | None]:
    if daily is not None:
        if interval_minutes is not None or not isinstance(daily, str) or not re.fullmatch(
            r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", daily
        ):
            raise ValueError("invalid_schedule_timing")
        return 300, daily
    if interval_minutes is None:
        return 300, None
    if type(interval_minutes) is not int or not (1 <= interval_minutes <= 1439):
        raise ValueError("invalid_schedule_timing")
    return interval_minutes, None


def _read_schedule_state(path: Path) -> dict:
    sched = store.read_json(path, max_bytes=65536)
    attempt_id = sched.get("attempt_id")
    if (
        sched.get("schema") != 1
        or type(sched.get("running", False)) is not bool
        or ((sched.get("running") or attempt_id is not None) and not _text(attempt_id).strip())
        or type(sched.get("consecutive_failures", 0)) is not int
        or sched.get("consecutive_failures", 0) < 0
        or any(sched.get(k) is not None and _parse_utc_iso(sched[k]) is None
               for k in ("next_allowed_at", "last_success_at"))
    ):
        raise ValueError("corrupt_scheduler_state")
    return sched


def _schedule_issue(result: dict, reason: str) -> None:
    result.setdefault("issues", {})[reason] = 1
    if result["status"] == "ok":
        result["status"] = "partial"


def _save_schedule_result(path: Path, sched: dict, result: dict) -> None:
    try:
        store.save(path, sched)
    except (OSError, ValueError, TypeError, RecursionError):
        _schedule_issue(result, "schedule_state_save_failed")


def _begin_scheduled_sync(
    state: Path,
    cfg: dict,
    *,
    side: str,
    interval_minutes: int | None,
    daily: str | None,
) -> tuple[str | None, dict | None]:
    """定时补扫间隔冷却判定（无 24 小时指数退避锁死；仅在完整成功后的基础间隔窗口内跳过重复触发）。"""
    base_interval, daily_slot = _validate_scheduled_params(interval_minutes, daily)
    now_dt = dt.datetime.now(dt.timezone.utc)
    sched_path = sanitize.safe_path(state / _SCHEDULER_STATE_FILE)
    fs_sched = core.win_fs_path(sched_path)
    sched: dict = {
        "schema": 1,
        "last_success_at": None,
        "last_attempt_at": None,
        "attempt_id": None,
        "running": False,
        "consecutive_failures": 0,
        "next_allowed_at": None,
        "last_failure": None,
        "last_daily_slot": None,
    }
    if os.path.lexists(fs_sched):
        try:
            sched.update(_read_schedule_state(sched_path))
        except (OSError, ValueError, TypeError, RecursionError):
            return None, {"status": "skipped", "reason": "schedule_state_corrupt"}

    last_success_dt = _parse_utc_iso(sched.get("last_success_at"))
    if not sched["running"] and int(sched.get("consecutive_failures", 0)) == 0:
        if daily_slot is not None:
            today_local = dt.datetime.now().astimezone().date().isoformat()
            if sched.get("last_daily_slot") == today_local:
                return None, {"status": "skipped", "reason": "schedule_cooldown"}
        elif last_success_dt is not None:
            elapsed = (now_dt - last_success_dt).total_seconds()
            cooldown_sec = max(0, base_interval * 60 - 15)
            if 0 <= elapsed < cooldown_sec:
                return None, {"status": "skipped", "reason": "schedule_cooldown"}

    cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
    online = store.check_destination(cfg) if cloud_configured else False
    try:
        store.check_storage_budget(
            state, cfg, side=side, required_bytes=16 * 1024 * 1024, is_rebuild=False, scheduled=True
        )
    except store.StorageBudgetError as exc:
        sched.update(
            running=False,
            consecutive_failures=int(sched.get("consecutive_failures", 0)) + 1,
            last_failure=exc.reason,
            next_allowed_at=None,
            last_attempt_at=now_dt.isoformat(timespec="seconds"),
        )
        pending_issues: list[str] = []
        pending = store.pending_count(state, pending_issues)
        early_payload = {
            "status": "partial",
            "local_capture_ok": False,
            "local_index_ok": False,
            "cloud_sync_status": store.compute_cloud_sync_status(
                cfg, online=online, pending_cnt=pending, cloud_issues=pending_issues
            ),
            "pending": pending,
            "observations": {},
            "dry_run": False,
            "discovered": 0,
            "written": 0,
            "issues": {exc.reason: 1},
            "archive": {"status": "skipped", "confirmed": False, "written": 0},
            "index": {"status": "deferred", "reason": exc.reason, "current": False},
        }
        _save_schedule_result(sched_path, sched, early_payload)
        early_payload["issues"].update(dict.fromkeys(pending_issues, 1))
        early_payload["cloud_visible"] = online
        if cloud_configured and not online:
            early_payload["offline_reason"] = store.diagnose_offline_reason(cfg)
        return None, early_payload

    attempt_id = secrets.token_hex(8)
    sched.update(
        running=True,
        attempt_id=attempt_id,
        next_allowed_at=None,
        last_attempt_at=now_dt.isoformat(timespec="seconds"),
    )
    store.save(sched_path, sched)
    return attempt_id, None


def _finish_scheduled_sync(
    state: Path,
    attempt_id: str,
    result: dict,
    *,
    interval_minutes: int | None,
    daily: str | None,
) -> None:
    base_interval, daily_slot = _validate_scheduled_params(interval_minutes, daily)
    now_dt = dt.datetime.now(dt.timezone.utc)
    try:
        sched_path = sanitize.safe_path(state / _SCHEDULER_STATE_FILE)
        sched = _read_schedule_state(sched_path)
    except (OSError, ValueError, TypeError, RecursionError):
        _schedule_issue(result, "schedule_state_corrupt")
        return
    if not sched.get("running") or sched.get("attempt_id") != attempt_id:
        _schedule_issue(result, "schedule_state_conflict")
        return
    full_ok = (
        result.get("local_capture_ok") is True
        and result.get("local_index_ok") is True
        and result.get("status") == "ok"
    )
    if full_ok:
        next_dt = now_dt + dt.timedelta(seconds=max(0, base_interval * 60 - 15))
        sched.update(
            running=False,
            last_success_at=now_dt.isoformat(timespec="seconds"),
            consecutive_failures=0,
            last_failure=None,
            next_allowed_at=next_dt.isoformat(timespec="seconds"),
        )
        if daily_slot is not None:
            sched["last_daily_slot"] = dt.datetime.now().astimezone().date().isoformat()
    else:
        sched.update(
            running=False,
            consecutive_failures=int(sched.get("consecutive_failures", 0)) + 1,
            last_failure=str(result.get("status") or "partial"),
            next_allowed_at=None,
        )
    _save_schedule_result(sched_path, sched, result)


def _filter_confirmed_source_cache(cache: dict, confirmed_docs: dict) -> dict:
    filtered: dict = {}
    for key, entry in cache.items():
        if not isinstance(entry, dict):
            continue
        docs_map = entry.get("documents")
        if isinstance(docs_map, dict) and docs_map and all(
            confirmed_docs.get(rel, {}).get("sha256") == sha for rel, sha in docs_map.items()
        ):
            filtered[key] = entry
    return filtered


def _commit_index(state, cfg, issues, *, force, side, scheduled=False, warnings_out=None):
    """以索引事务实际核验的清单代次记录进度。缺件、清单回退及状态保存失败时不发回执。"""
    index_issues = []
    count, generations, document_counts, document_bytes = query.reindex(
        state, cfg, index_issues, force=force, side=side, scheduled=scheduled, warnings_out=warnings_out,
    )
    if index_issues:
        issues.extend(index_issues)
        return {"status": "partial", "reason": "index_incomplete", "current": False, "indexed": count}, None
    query.mark_index_current(
        state, generations=generations, document_counts=document_counts, document_bytes=document_bytes,
    )
    remote = {key: value for key, value in generations.items() if key != store.owner(cfg)}
    return {"status": "ok", "current": True, "indexed": count}, remote


def _save_last_sync(state: Path, result: dict) -> None:
    try:
        store.save(state / 'last.json', {**result, 'at': store.now()})
    except (OSError, ValueError, TypeError, RecursionError):
        _schedule_issue(result, "last_sync_save_failed")


def _sync(state, cfg, decompress, *, dry=False, legacy=None, stop=None, full=False, side=None, scheduled=False):
    issues: list[str] = []
    cloud_issues: list[str] = []
    storage_warnings: list[str] = []
    candidates = 0
    written = 0
    local_written = 0
    pending = 0
    eff_side = side or cfg.get("side")
    eff_excl = sanitize.effective_exclusions(cfg)
    cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
    storage_aborted = False
    if not dry:
        try:
            store.check_storage_budget(
                state,
                cfg,
                side=eff_side,
                required_bytes=query._INDEX_CONTROL_BYTES,
                is_rebuild=False,
                scheduled=scheduled,
                warnings_out=storage_warnings,
            )
            if stop is None and os.path.lexists(core.win_fs_path(state)):
                query.recover_index_state(state, cfg, issues, side=eff_side, scheduled=scheduled, strict_staging=False)
            query.ensure_state_layout(state)
        except store.StorageBudgetError as exc:
            if exc.reason not in issues:
                issues.append(exc.reason)
            storage_aborted = True
    online = store.check_destination(cfg) if cloud_configured else False
    masks = sanitize.safe_path(state / "redactions/stop-masks.json")
    stop_cwds = sanitize.safe_path(state / "redactions/stop-cwds.json")
    excluded_evicted = False
    try:
        bound_dirs, excluded_evicted = store.load_stop_cwds_state(stop_cwds)
        cwd_issue = (
            "stop_cwds_full"
            if bool(eff_excl)
            and (
                excluded_evicted
                or (
                    len(bound_dirs) >= store.STOP_CWD_LIMIT
                    and all(_denied_cwd([v], eff_excl) for v in bound_dirs.values())
                )
            )
            else None
        )
    except (OSError, ValueError, RecursionError):
        bound_dirs = {}
        excluded_evicted = False
        cwd_issue = "invalid_stop_cwds"
    if cwd_issue and stop is None and legacy is None:
        issues.append(cwd_issue)
    blocked_dsh_home = None if cfg.get("include_dsh_headless") else _dsh_home()
    excluded_seen_map = store.load_excluded_seen(state) if os.path.lexists(core.win_fs_path(state)) else {}
    stat_cache = store.load_source_stat_cache(state) if os.path.lexists(core.win_fs_path(state)) else {}
    local_docs_map = store.load_local_docs(state) if os.path.lexists(core.win_fs_path(state)) else {}
    cfg = {
        **cfg,
        "_state_dir": state,
        "_stop_masks": collect.load_stop_masks(masks),
        "_mask_path": masks if stop is not None and not dry else None,
        "_stop_cwds": bound_dirs,
        "_stop_cwds_excluded_evicted": excluded_evicted,
        "_stop_cwd_issue": cwd_issue,
        "_pending_stop_keys": set(),
        "_require_origin": bool(cwd_issue and eff_excl),
        "_cwd_map_path": stop_cwds if not dry else None,
        "_ext_snap_state": state if (not dry and stop is None) else None,
        "_ext_dry": bool(dry),
        "_sync_side": eff_side,
        "_unbound_pending_bytes": None,
        "_unbound_local_bytes": 0,
        "_scheduled": bool(scheduled),
        "_storage_warnings": storage_warnings,
        "_excluded_seen_map": excluded_seen_map,
        "_source_stat_cache": stat_cache,
        "_stat_cache_dirty": False,
        "_local_docs_map": local_docs_map,
        "_full_scan": bool(full),
        "_cloud_online": bool(online),
        "_saw_excluded": False,
    }
    if not dry and not storage_aborted:
        purged = purge_excluded_pending(state, exclude=eff_excl, blocked_dsh_home=blocked_dsh_home, cfg=cfg, issues=issues)
        if purged > 0:
            cfg["_saw_excluded"] = True
    if stop is not None and not dry and not storage_aborted and len(bound_dirs) >= store.STOP_CWD_LIMIT:
        pending_stop_keys: set[str] = set()
        with contextlib.suppress(OSError, ValueError, TypeError, KeyError, RecursionError):
            for pfile in store._pending_files(state):
                pkt = store.read_json(pfile, max_bytes=store.MAX_PENDING_PACKET)
                for orig in pkt.get("origins") or ():
                    if isinstance(orig, str) and orig:
                        pending_stop_keys.add(store.stop_mask_key(orig))
        cfg["_pending_stop_keys"] = pending_stop_keys

    seen = {}
    cache_path = sanitize.safe_path(state / 'sources.json')
    cache = {}
    available = {}
    cloud_manifest_broken = False
    upsert_attempted = False
    upsert_failed_reason = ""
    if online and stop is None and legacy is None and not storage_aborted:
        if len(cfg["projects"]) > 1:
            cfg["_moves"] = {}
        if core.win_fs_path(cache_path).exists():
            previous = _source_cache(cache_path, issues)
            try:
                ledger_docs = dict(store.load_ledger(cfg, store.owner(cfg))['docs'])
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                issues.append("invalid_manifest")
                cloud_issues.append("invalid_manifest")
                cloud_manifest_broken = True
                ledger_docs = {}
            if not cloud_manifest_broken:
                # 离线期间出现 A→B→A 时，云端旧 A 不能替代暂存 B 后的当前快照。
                try:
                    for rel in store.pending_paths(state):
                        ledger_docs[rel] = {}
                except (OSError, ValueError):
                    # 无法核对待交付记录时停止云端增量缓存跳过，但本机采集照常推进。
                    issues.append("pending_unreadable")
                    cloud_issues.append("pending_unreadable")
                    cloud_manifest_broken = True
            if not cloud_manifest_broken:
                if full:
                    # 回填仍须重读所有现存原件，旧摘要仅用于证明归属变更和缺源 SQL 去重。
                    cfg.update(_prior_cache=previous, _prior_docs=ledger_docs)
                else:
                    cache, available = previous, ledger_docs
    try:
        for item, text in (() if storage_aborted else _documents(
            cfg, issues, decompress, legacy, stop, cache=cache, available=available,
        )):
            rel = store.make_path(item)
            checksum = store.fingerprint(text.encode("utf-8"))
            if rel in seen:
                if seen[rel] != checksum:
                    issues.append("duplicate_source_conflict")
                continue
            item_origins = item.get("_sources") or ()
            if eff_excl and any(sanitize.is_excluded_path(orig, eff_excl) for orig in item_origins):
                for orig in item.get("_source_files") or item_origins[:1]:
                    _mark_excluded_file(cfg, Path(orig))
                continue
            try:
                if cloud_configured and available.get(rel, {}).get('sha256') != checksum:
                    queue(
                        state,
                        item,
                        text,
                        dry,
                        exclude=eff_excl,
                        blocked_dsh_home=blocked_dsh_home,
                        cfg=cfg,
                        side=eff_side,
                        scheduled=scheduled,
                        warnings_out=storage_warnings,
                    )
                if not dry:
                    upsert_attempted = True
                    wm_res = store.record_capture_and_upsert(state, cfg, rel, item, text)
                    if wm_res.get("changed"):
                        local_written += 1
                    if not wm_res.get("local_index_ok", True):
                        upsert_failed_reason = str(wm_res.get("index_error") or "index_busy")
                        if upsert_failed_reason not in issues:
                            issues.append(upsert_failed_reason)
            except _SAFE_FAILURES as exc:
                if reason := _space_failure(exc):
                    if reason not in issues:
                        issues.append(reason)
                    storage_aborted = True
                    break
                if str(exc) == "excluded_source":
                    for orig in item.get("_source_files") or item_origins[:1]:
                        _mark_excluded_file(cfg, Path(orig))
                    continue
                issues.append("unreadable_document")
                continue
            # 只有通过当前来源核对的记录才可用于补建清单或确认旧 SQL 暂存。
            seen[rel] = checksum
            candidates += 1
    except store.StorageBudgetError as exc:
        if exc.reason not in issues:
            issues.append(exc.reason)
        storage_aborted = True

    if not dry and cfg.get("_stat_cache_dirty") and not storage_aborted:
        try:
            store.save_source_stat_cache(state, stat_cache)
        except (OSError, ValueError, TypeError, RecursionError):
            issues.append("source_stat_cache_save_failed")
    if not dry and not storage_aborted:
        purged_after = purge_excluded_pending(state, exclude=eff_excl, blocked_dsh_home=blocked_dsh_home, cfg=cfg, issues=issues)
        if purged_after > 0:
            cfg["_saw_excluded"] = True
        need_backfill_local = bool(full and (not cloud_configured or not online))
        if need_backfill_local or not upsert_attempted:
            drain_res = store.drain_dirty_index_docs(state, cfg, backfill_missing=need_backfill_local)
            if not drain_res.get("local_index_ok", True):
                upsert_failed_reason = str(drain_res.get("index_error") or "index_busy")
                if upsert_failed_reason not in issues:
                    issues.append(upsert_failed_reason)

    notes = {"masked_message", "invalid_source_cache", "binary_with_transcript", "no_visible_turns", "dsh_headless_not_selected",
             "sql_unmapped_omitted", "sql_project_unconfirmed"}
    observations = collections.Counter(x for x in issues if x in notes)
    for w in storage_warnings:
        observations[w] += 1
    issues = [x for x in issues if x not in notes]

    archive_status: dict = {
        "status": "skipped" if dry else ("ok" if not cloud_configured else ("offline" if not online else "pending")),
        "confirmed": (not dry and not cloud_configured),
        "written": local_written if not cloud_configured else 0,
    }
    index_status: dict = {
        "status": "skipped" if dry else "ok",
        "current": not dry,
    }
    cache_status: dict = {"status": "skipped"}
    readback_status: dict = {"status": "skipped"}

    if dry:
        if os.path.lexists(core.win_fs_path(state)):
            pending = store.pending_count(state, issues)
    else:
        if storage_aborted:
            archive_status["status"] = "deferred"
            archive_status["confirmed"] = False
            index_status = {"status": "deferred", "current": False}
        elif online:
            manifest_ok = False
            archive_clean = False
            pre_flush_idx = len(issues)
            try:
                written = flush(state, cfg, issues, selected=set(seen) if stop or legacy is not None else None,
                                      blocked_dsh_home=blocked_dsh_home,
                                      verified_sql=seen if eff_excl else None,
                                      verified_sources=seen, rebuild=full and not issues, observations=observations)
                flush_issues = issues[pre_flush_idx:]
                cloud_issues.extend(flush_issues)
                manifest_ok = not cloud_manifest_broken and not any(issue.startswith("owner_manifest_") or issue in (
                    "index_recovery_required", "pending_or_destination_invalid", "pending_unreadable",
                    "pending_excluded_delete_failed", "invalid_manifest",
                ) for issue in flush_issues)
                archive_clean = manifest_ok and not flush_issues
                archive_status = {
                    "status": "ok" if archive_clean else "partial",
                    "confirmed": archive_clean,
                    "written": written,
                }
            except _SAFE_FAILURES:
                issues.append("sync_incomplete")
                cloud_issues.append("sync_incomplete")
                online = store.check_destination(cfg)
                archive_status = {"status": "offline" if not online else "partial", "confirmed": False, "written": written}

            if manifest_ok and stop is None and legacy is None:
                try:
                    confirmed_docs = store.load_ledger(cfg, store.owner(cfg))["docs"]
                    confirmed_cache = _filter_confirmed_source_cache(cache, confirmed_docs)
                    store.save(cache_path, confirmed_cache, storage=cfg)
                    cache_status = {"status": "ok"}
                except _SAFE_FAILURES as exc:
                    issues.append("source_cache_save_failed")
                    cache_status = {"status": "deferred"}
                    if reason := _space_failure(exc):
                        cache_status["reason"] = reason
                        if reason not in issues:
                            issues.append(reason)

            if manifest_ok and stop is None:
                ack_to_publish = None
                try:
                    index_status, ack_to_publish = _commit_index(
                        state, cfg, issues, force=full, side=eff_side, scheduled=scheduled, warnings_out=storage_warnings,
                    )
                except _SAFE_FAILURES as exc:
                    idx_reason = store.classify_index_failure(exc)
                    if idx_reason not in issues:
                        issues.append(idx_reason)
                    online = store.check_destination(cfg)
                    index_status = {"status": "deferred", "reason": idx_reason, "current": False}

                if ack_to_publish is not None:
                    before_publish = len(issues)
                    try:
                        query.publish_readback(state, cfg, ack_to_publish, issues)
                    except _SAFE_FAILURES:
                        if "readback_publish_failed" not in issues:
                            issues.append("readback_publish_failed")
                        cloud_issues.append("readback_publish_failed")
                        online = store.check_destination(cfg)
                    readback_status = {"status": "ok" if len(issues) == before_publish else "deferred"}
                else:
                    readback_status = {"status": "deferred"}
            elif stop is None:
                index_status = {"status": "deferred", "reason": "archive_incomplete", "current": False}
                if legacy is None:
                    readback_status = {"status": "deferred"}
            if stop is None and legacy is None and readback_status.get("status") == "deferred":
                cloud_issues.append("readback_deferred")
            for w in storage_warnings:
                if w not in observations:
                    observations[w] += 1
        pending = store.pending_count(state, issues)
        if "pending_excluded_delete_failed" in issues:
            archive_status.update(status="partial", confirmed=False)
            cloud_issues.append("pending_excluded_delete_failed")

    if dry:
        wm_now = store.load_watermarks(state) if os.path.lexists(core.win_fs_path(state)) else {
            "capture_gen": 0, "index_gen": 0, "dirty_doc_ids": [],
        }
        local_index_ok = store.is_local_index_ok(wm_now)
    else:
        local_index_ok, idx_health_issue, wm_now = store._inspect_local_index_health_readonly(state)
        if not local_index_ok:
            reason_lbl = upsert_failed_reason or idx_health_issue or "index_watermark_behind"
            index_status = {"status": "deferred", "reason": reason_lbl, "current": False}
            if reason_lbl not in issues:
                issues.append(reason_lbl)
        elif stop is not None or not cloud_configured:
            index_status = {"status": "ok", "current": True}
        elif not online and index_status.get("status") not in ("deferred", "partial"):
            index_status = {"status": "ok", "current": True}

    capture_fail_codes = (
        "pending_unreadable",
        "insufficient_disk_space",
        "host_disk_low",
        "host_disk_unknown",
        "unreadable_document",
        "unreadable_transcript",
        "unreadable_compressed",
        "unreadable_directory",
        "unreadable_legacy",
        "unreadable_project_document",
    )
    local_capture_ok = not storage_aborted and not any(x in issues for x in capture_fail_codes)
    if not dry and not cloud_configured and not storage_aborted and not local_capture_ok:
        archive_status = {"status": "partial", "confirmed": False, "written": local_written}
    cloud_sync_status = store.compute_cloud_sync_status(
        cfg,
        online=online,
        pending_cnt=pending,
        cloud_issues=[*cloud_issues, *issues],
    )
    eff_written = written if (cloud_configured and online) else local_written
    if not local_capture_ok or not local_index_ok or issues:
        top_status = "partial"
    elif cloud_configured and not online and not dry:
        top_status = "offline"
    else:
        top_status = "ok"

    result = {
        "status": top_status,
        "local_capture_ok": local_capture_ok,
        "local_index_ok": local_index_ok,
        "cloud_sync_status": cloud_sync_status,
        "watermarks": {
            "capture_gen": wm_now["capture_gen"],
            "index_gen": wm_now["index_gen"],
            "dirty_doc_ids": list(wm_now["dirty_doc_ids"]),
        },
        "is_excluded": bool(cfg.get("_saw_excluded") and candidates == 0),
        "observations": dict(observations),
        "dry_run": dry,
        "discovered": candidates,
        "written": eff_written,
        "local_written": local_written,
        "pending": pending,
        "cloud_visible": online,
        "issues": dict(collections.Counter(issues)),
        "archive": archive_status,
        "source_cache": cache_status,
        "index": index_status,
        "readback": readback_status,
    }
    if cloud_configured and not online:
        result["offline_reason"] = store.diagnose_offline_reason(cfg)
    if not dry and stop is None and not scheduled:
        _save_last_sync(state, result)
    return result


def _config(state):
    path = sanitize.safe_path(state / 'config.json')
    if not core.win_fs_path(path).exists():
        return None
    cfg = store.read_json(path)
    raw_exclude = cfg.get("exclude", [])
    raw_globs = cfg.get("exclude_globs", [])
    raw_dest = cfg.get("dest", "")
    raw_lib = cfg.get("library", "")
    if (cfg.get("schema") != 1 or type(cfg.get("enabled")) is not bool or
            not isinstance(cfg.get("projects"), dict) or
            not isinstance(raw_exclude, list) or not isinstance(raw_globs, list) or
            type(cfg.get("include_dsh_headless", False)) is not bool or
            not isinstance(cfg.get("device"), str) or not isinstance(cfg.get("side"), str) or
            ("library_sha256" in cfg and not (isinstance(cfg["library_sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", cfg["library_sha256"]))) or
            ("wsl_host_mount" in cfg and not (isinstance(cfg["wsl_host_mount"], str) and cfg["wsl_host_mount"].strip() and "\x00" not in cfg["wsl_host_mount"] and ".." not in Path(cfg["wsl_host_mount"]).parts)) or
            not isinstance(raw_dest, str) or "\x00" in raw_dest or
            (bool(raw_dest.strip()) and not Path(raw_dest).is_absolute()) or
            not isinstance(raw_lib, str) or
            (bool(raw_dest.strip()) and not store._HEX.fullmatch(raw_lib)) or
            (bool(raw_lib) and not store._HEX.fullmatch(raw_lib)) or
            any(not isinstance(x, str) or not x.strip() or "\x00" in x for x in (*raw_exclude, *raw_globs)) or
            any(not isinstance(k, str) or not k.strip() or "\x00" in k or not isinstance(v, str) or not v.strip()
                for k, v in cfg["projects"].items())):
        raise ValueError("invalid_config")
    store.owner(cfg)
    for alias in cfg["projects"].values():
        sanitize.label(alias)
        if alias.casefold() == "unassigned":
            raise ValueError("invalid_config")
    dest_clean = raw_dest.strip()
    if ((dest_clean and _overlap(state, Path(dest_clean))) or
            _overlap(state, _opencode_data_dir()) or
            _overlap(state, _dsh_home() / "headless-sessions") or
            any(_overlap(state, x) for _, x in roots()) or
            any(not Path(p).is_absolute() or _overlap(Path(p), state) or (dest_clean and _overlap(Path(p), Path(dest_clean)))
                for p in cfg['projects'])):
        raise ValueError("unsafe_configuration")
    cfg['dest'] = dest_clean
    cfg['library'] = raw_lib
    cfg['exclude'] = sorted({sanitize.normalize_exclude_rule(x) for x in raw_exclude})
    if raw_globs:
        cfg['exclude_globs'] = sorted({sanitize.normalize_exclude_rule(x) for x in raw_globs})
    return cfg


def _enable(state, args, prev, side):
    raw_arg_dest = _text(getattr(args, "dest", "")).strip()
    prev_dest = _text((prev or {}).get("dest", "")).strip()
    eff_dest_raw = raw_arg_dest or prev_dest
    dest = sanitize.safe_path(sanitize.policy_path(eff_dest_raw)) if eff_dest_raw else None
    headless = _dsh_home() / "headless-sessions"
    opencode_data = _opencode_data_dir()
    include = getattr(args, "include_dsh_headless", None)
    if include is None:
        include = (prev or {}).get("include_dsh_headless", False)
    if type(include) is not bool:
        raise ValueError("invalid_headless_selection")
    expected = (prev or {}).get("library_sha256")
    requested = getattr(args, "expect_library_sha256", None)
    if requested is not None:
        if dest is None:
            raise ValueError("missing_destination")
        if not re.fullmatch(r"[0-9A-Fa-f]{64}", _text(requested)):
            raise ValueError("invalid_library_digest")
        if expected and requested.lower() != expected:
            raise ValueError("wrong_library")
        expected = requested.lower()
    if (_overlap(state, headless) or _overlap(state, opencode_data) or any(_overlap(state, x) for _, x in roots())):
        raise ValueError("unsafe_configuration")
    if dest is not None and (
            _overlap(dest, state) or dest == Path.home() or dest == Path(dest.anchor)
            or {p.casefold() for p in dest.parts}.intersection({".codex", ".claude", ".gemini", ".dsh", ".opencode", ".git"})
            or _overlap(dest, headless) or _overlap(dest, opencode_data) or any(_overlap(dest, x) for _, x in roots())):
        raise ValueError("unsafe_destination")
    dev_label = sanitize.label(args.device)
    if len(dev_label) > 28:
        raise ValueError('long_device_label')
    probe_dev = f"{dev_label}-{'0' * 16}"
    if sanitize.redact(probe_dev) != probe_dev:
        raise ValueError("invalid_label")
    if prev and ((prev.get('alias') or prev['device'].rpartition('-')[0]) != dev_label or prev['side'] != side):
        raise ValueError("different_device")
    projects = prev['projects'].copy() if prev else {}
    for item in args.project:
        name, sep, folder = item.partition('=')
        if not sep or not folder or len(name) > 28:
            raise ValueError("bad_project")
        proj_alias = sanitize.label(name)
        if proj_alias.casefold() == "unassigned":
            raise ValueError("bad_project")
        root = sanitize.safe_path(sanitize.policy_path(folder))
        if (not core.win_fs_path(root).is_dir() or root == Path.home() or root == Path(root.anchor)
                or _overlap(root, state) or (dest is not None and _overlap(root, dest)) or _overlap(root, headless)
                or _overlap(root, opencode_data)
                or any(_overlap(root, p) for _, p in roots())):
            raise ValueError("unsafe_project")
        projects[str(root)] = proj_alias
    if dest is not None and any(_overlap(dest, Path(p)) for p in projects):
        raise ValueError("overlapping_destination")
    merged_exclude = sorted(
        {sanitize.normalize_exclude_rule(x) for x in (prev or {}).get('exclude', [])}
        | {sanitize.normalize_exclude_rule(x) for x in getattr(args, 'exclude', ())}
    )
    merged_globs = (
        sorted({sanitize.normalize_exclude_rule(x) for x in prev["exclude_globs"]})
        if (prev and prev.get("exclude_globs"))
        else None
    )
    if dest is not None:
        prev_lib = prev.get("library") if (prev and prev.get("library")) else None
        if prev and prev_dest:
            enroll_expected = prev_lib
            seed_lib = None
        elif prev and not prev_dest:
            if requested is not None:
                enroll_expected = None
                seed_lib = None
            elif core.win_fs_path(dest / store.LIBRARY / store.MARKER).exists():
                enroll_expected = prev_lib
                seed_lib = None
            else:
                enroll_expected = None
                seed_lib = prev_lib
        else:
            enroll_expected = None
            seed_lib = None
        library = store.enroll(
            dest,
            enroll_expected,
            args.dry_run,
            expected_sha256=expected,
            seed_library=seed_lib,
        )
        if not args.dry_run and prev and prev_lib and library != prev_lib and os.path.lexists(core.win_fs_path(state)):
            with contextlib.suppress(OSError, ValueError):
                query._recover_or_prepare_staging(state, prev, prepare=False)
    else:
        library = (prev.get('library') if (prev and prev.get('library')) else None) or secrets.token_hex(12)
    cfg = {'schema': 1, 'enabled': True, 'device': prev['device'] if prev else dev_label + '-' + secrets.token_hex(8),
         'alias': dev_label, 'side': side, 'dest': str(dest) if dest is not None else "", 'projects': projects,
         'library': library, 'include_dsh_headless': include, 'exclude': merged_exclude}
    if merged_globs:
        cfg["exclude_globs"] = merged_globs
    if prev and isinstance(prev.get("wsl_host_mount"), str) and prev["wsl_host_mount"].strip():
        cfg["wsl_host_mount"] = prev["wsl_host_mount"].strip()
    if expected and dest is not None:
        cfg["library_sha256"] = expected
        if not store.check_destination(cfg):
            raise ValueError("wrong_library")
    if not args.dry_run:
        query.ensure_state_layout(state)
        store.save(state / 'config.json', cfg)
    return cfg


def _state_override(value: str | Path) -> str | Path:
    raw = str(value).lstrip()
    if raw.startswith("\\\\?\\"):
        if not core.is_safe_path_string(raw):
            raise ValueError("invalid_state_dir")
    else:
        raw = raw.rstrip()
    if not raw:
        raise ValueError("invalid_state_dir")
    return Path(raw) if isinstance(value, Path) else raw


def _checked_state(state_dir: str | Path | None = None) -> Path:
    override = _state_override(state_dir) if state_dir is not None else None
    return sanitize.safe_path(store.state_path(override))


def run(args, side, decompress, *, state_dir: str | Path | None = None):
    if args.action == "schedule":
        raise ValueError("invalid_state_dir")
    if args.action == "since":
        query.validate_since_args(args)
    if args.action == "search":
        query.validate_search_args(args)
    if args.action == "import-legacy":
        raw_legacy_src = getattr(args, "source", None)
        if not isinstance(raw_legacy_src, str) or not raw_legacy_src.strip() or "\x00" in raw_legacy_src:
            raise ValueError("invalid_legacy_source")
    scheduled = bool(getattr(args, "scheduled", False))
    dry = bool(getattr(args, 'dry_run', False))
    sched_interval = getattr(args, "interval_minutes", None)
    sched_daily = getattr(args, "daily", None)
    if args.action == "sync":
        if scheduled:
            if dry:
                raise ValueError("scheduled_cannot_dry_run")
            _validate_scheduled_params(sched_interval, sched_daily)
        elif sched_interval is not None or sched_daily is not None:
            raise ValueError("timing_options_require_scheduled")

    def _norm_state_items(src) -> list[str | Path]:
        items = list(src) if isinstance(src, (list, tuple)) else [src]
        return [_state_override(item) for item in items]

    arg_ov: list[str | Path] = []
    for attr_name in ("state_dir", "_sub_state_dir"):
        av = getattr(args, attr_name, None)
        if av is not None:
            arg_ov.extend(_norm_state_items(av))
    kw_ov = _norm_state_items(state_dir) if state_dir is not None else []
    eff_override: str | Path | None = kw_ov[-1] if kw_ov else (arg_ov[-1] if arg_ov else None)
    state = _checked_state(eff_override)
    if args.action != "init" and not core.win_fs_path(sanitize.safe_path(state / "config.json")).is_file():
        return {"status": "skipped", "reason": "not_enabled"}
    readonly_action = args.action in ("since", "status", "search")

    def execute():
        cfg = _config(state)
        inherited_dest = False
        if args.action == 'init':
            prev_dest = _text((cfg or {}).get("dest", "")).strip()
            raw_arg_dest = _text(getattr(args, "dest", "")).strip()
            inherited_dest = bool(not raw_arg_dest and prev_dest)
            cfg = _enable(state, args, cfg, side)
        if args.action == 'disable' and cfg:
            store.save(state / 'config.json', {**cfg, 'enabled': False})
            return {"status": "disabled"}
        if not cfg:
            return {"status": "skipped", "reason": "not_enabled"}
        if args.action == 'status':
            return store.status(state, cfg)
        if args.action == 'since':
            return query.since(state, cfg, args)
        if args.action == 'search':
            cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
            online = store.check_destination(cfg) if cloud_configured else False
            index_path = store.resolve_readonly_index_path(state)
            fs_index = core.win_fs_path(index_path)
            has_any_index = os.path.lexists(fs_index) or any(
                os.path.lexists(fs_index.with_name(fs_index.name + ext)) for ext in ("-wal", "-shm", "-journal")
            )
            local_index_ok, _, wm = store._inspect_local_index_health_readonly(state)
            pending_issues: list[str] = []
            pending_cnt = store.pending_count(state, pending_issues)
            local_capture_ok = len(pending_issues) == 0
            cloud_st = store.compute_cloud_sync_status(
                cfg, online=online, pending_cnt=pending_cnt, cloud_issues=pending_issues,
            )
            if not has_any_index:
                miss_issues = (['index_missing'] if (online or not cloud_configured) else []) + pending_issues
                return {
                    'status': 'partial' if (online or not cloud_configured or pending_issues) else 'offline',
                    'local_capture_ok': local_capture_ok,
                    'local_index_ok': False,
                    'cloud_sync_status': cloud_st,
                    'reason': 'index_missing',
                    'count': 0,
                    'items': [],
                    'issues': list(dict.fromkeys(miss_issues)),
                    'source': 'local_index',
                }
            try:
                data = query.search(state, args)
            except sqlite3.Error as exc:
                code = store._classify_sqlite_error(exc) if isinstance(exc, sqlite3.OperationalError) else 'index_unreadable'
                return {
                    'status': code,
                    'local_capture_ok': local_capture_ok,
                    'local_index_ok': False,
                    'cloud_sync_status': cloud_st,
                    'reason': code,
                    'count': 0,
                    'items': [],
                    'issues': list(pending_issues),
                    'source': 'local_index',
                }
            top_st = 'partial' if pending_issues else ('ok' if (online or not cloud_configured) else 'offline')
            return {
                'status': top_st,
                'local_capture_ok': local_capture_ok,
                'local_index_ok': local_index_ok,
                'cloud_sync_status': cloud_st,
                'watermarks': wm,
                'count': len(data),
                'items': data,
                'issues': list(pending_issues),
                'source': 'local_index',
            }
        if not cfg["enabled"]:
            return {"status": "skipped", "reason": "disabled"}
        if args.action == 'reindex':
            issues: list[str] = []
            cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
            online = store.check_destination(cfg) if cloud_configured else False
            if cloud_configured and not online:
                drain_res = store.drain_dirty_index_docs(state, cfg)
                inspected_ok, health_issue, wm_after = store._inspect_local_index_health_readonly(state)
                pending_issues = []
                store.pending_count(state, pending_issues)
                if not drain_res["local_index_ok"] and drain_res.get("index_error"):
                    issues.append(str(drain_res["index_error"]))
                if health_issue and health_issue not in issues:
                    issues.append(health_issue)
                for pi in pending_issues:
                    if pi not in issues:
                        issues.append(pi)
                eff_idx_ok = bool(drain_res["local_index_ok"] and inspected_ok)
                return {
                    'status': 'partial' if (not eff_idx_ok or issues) else 'offline',
                    'local_capture_ok': len(pending_issues) == 0,
                    'local_index_ok': eff_idx_ok,
                    'cloud_sync_status': 'pending',
                    'watermarks': {
                        'capture_gen': wm_after['capture_gen'],
                        'index_gen': wm_after['index_gen'],
                        'dirty_doc_ids': list(wm_after['dirty_doc_ids']),
                    },
                    'indexed': 0,
                    'issues': issues,
                    'offline_reason': store.diagnose_offline_reason(cfg),
                }
            index_status, _ = _commit_index(state, cfg, issues, force=True, side=side)
            local_index_ok, health_issue2, wm = store._inspect_local_index_health_readonly(state)
            if health_issue2 and health_issue2 not in issues:
                issues.append(health_issue2)
            pending_issues2: list[str] = []
            pending_cnt2 = store.pending_count(state, pending_issues2)
            for pi in pending_issues2:
                if pi not in issues:
                    issues.append(pi)
            return {
                'status': 'partial' if (issues or not local_index_ok) else 'ok',
                'local_capture_ok': len(pending_issues2) == 0,
                'local_index_ok': local_index_ok,
                'cloud_sync_status': store.compute_cloud_sync_status(
                    cfg, online=online, pending_cnt=pending_cnt2, cloud_issues=issues,
                ),
                'watermarks': wm,
                'indexed': index_status["indexed"],
                'index': index_status,
                'issues': issues,
            }
        if scheduled and args.action == 'sync':
            attempt_id, early_res = _begin_scheduled_sync(
                state, cfg, side=side, interval_minutes=sched_interval, daily=sched_daily
            )
            if early_res is not None:
                return early_res
            assert attempt_id is not None
            try:
                res = _sync(state, cfg, decompress, dry=False, legacy=None, full=False, side=side, scheduled=True)
            except BaseException as exc:
                failure = {"status": store.classify_index_failure(exc) or "error"}
                _finish_scheduled_sync(state, attempt_id, failure, interval_minutes=sched_interval, daily=sched_daily)
                if failure.get("issues"):
                    _save_last_sync(state, failure)
                raise
            _finish_scheduled_sync(state, attempt_id, res, interval_minutes=sched_interval, daily=sched_daily)
            _save_last_sync(state, res)
            return res
        legacy = Path(args.source) if args.action == 'import-legacy' else None
        sync_res = _sync(
            state,
            cfg,
            decompress,
            dry=dry,
            legacy=legacy,
            full=args.action in ("init", "backfill"),
            side=side,
            scheduled=False,
        )
        if inherited_dest:
            sync_res["inherited_dest"] = True
        return sync_res

    if dry or readonly_action or (not core.win_fs_path(state).exists() and args.action != 'init'):
        return execute()
    with core.advisory_file_lock(state / 'history.lock', dir_mode=0o700):
        return execute()


def on_stop(path, cwd, client, sid, decompress, *, state_dir: str | Path | None = None):
    state = _checked_state(state_dir)
    if not core.win_fs_path(state).is_dir():
        return None
    if client not in _CLIENTS:
        client = 'generic'
    with contextlib.ExitStack() as locks:
        try:
            locks.enter_context(core.advisory_file_lock(state / 'history.lock', dir_mode=0o700, timeout_sec=0.05))
        except TimeoutError:
            warnings: list[str] = []
            with contextlib.suppress(OSError, ValueError, RecursionError):
                cfg_ro = _config(state)
                if cfg_ro and cfg_ro.get("enabled"):
                    eff_excl = sanitize.effective_exclusions(cfg_ro)
                    p_pol = sanitize.policy_path(path) if (path is not None and str(path).strip()) else None
                    c_pol = sanitize.policy_path(cwd) if (cwd is not None and str(cwd).strip()) else None
                    if p_pol is not None and eff_excl:
                        denied_cwd = (
                            str(c_pol)
                            if (c_pol is not None and session_sources._denied_cwd([str(c_pol)], eff_excl))
                            else (
                                str(p_pol.absolute())
                                if sanitize.is_excluded_path(p_pol.absolute(), eff_excl)
                                else None
                            )
                        )
                        if denied_cwd is not None:
                            try:
                                cwd_map = sanitize.safe_path(state / "redactions/stop-cwds.json")
                                store.record_stop_cwd(p_pol, {**cfg_ro, "_cwd_map_path": cwd_map}, denied_cwd)
                            except (OSError, ValueError):
                                warnings.append("stop_cwd_persist_failed")
                            try:
                                collect.record_excluded_seen(state, p_pol)
                            except (OSError, ValueError):
                                warnings.append("excluded_state_persist_failed")
            res: dict[str, object] = {"status": "skipped", "reason": "lock_busy", "total_exported": 0}
            if warnings:
                res["warnings"] = warnings
            return res
        # 等锁期间可能已经停用采集或新增排除目录。
        cfg = _config(state)
        if cfg is None:
            return None
        if not cfg['enabled']:
            return {'status': 'skipped', 'reason': 'disabled', 'total_exported': 0}
        data = _sync(state, cfg, decompress, stop=(path, cwd, client, sid))
        return {**data, "total_exported": data["written"]}

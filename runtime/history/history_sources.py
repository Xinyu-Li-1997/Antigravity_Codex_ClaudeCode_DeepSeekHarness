# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五端消息解析、可见性核对与会话文档生成。"""
from __future__ import annotations

import collections
import errno
import json
import math
import os
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.history import history_store as store
    from runtime.history import history_sanitize as sanitize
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
    import transcript_events as card_events


_CLIENTS = ("codex", "claude", "antigravity", "dsh", "opencode")


_EXTENSIONS = (".jsonl", ".jsonl.zstd", ".zstd", ".zst", ".json")


_hidden = card_events.hidden


_DSH_TRANSCRIPT = re.compile(r"session(?:\.v[0-9]+)?\.jsonl(?:\.zstd?)?", re.I)


_DSH_VISIBLE = {"user/message", "assistant/message", "tool/call"}


_DSH_HUMAN_USER_SOURCES = frozenset({"", "user", "user-question-reply"})


_DSH_RECEIPT_SOURCES = frozenset({"subagent-settled", "agent-message", "team-message"})


_AGY_DELEGATED_SYS_RE = re.compile(
    r"\[Message\]\s+timestamp=\S+\s+sender=([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})\b"
)


_SAFE_FAILURES = (ValueError, OSError, TypeError, KeyError, RecursionError, sqlite3.Error)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _is_hidden_finish_meta_obj(obj, _depth: int = 0) -> bool:
    if not isinstance(obj, dict):
        return False
    if _depth > 64:
        raise RecursionError("meta_depth_exceeded")
    filtered_for_card: dict | None = None
    for k, v in obj.items():
        k_cf = str(k).casefold()
        if isinstance(v, str) and k_cf in sanitize._FINISH_STR_OVERRIDE_HIDDEN_KEYS:
            if sanitize.is_hidden_kv(k_cf, json.dumps(v, ensure_ascii=False)):
                return True
            if filtered_for_card is None:
                filtered_for_card = dict(obj)
            filtered_for_card.pop(k, None)
        elif isinstance(v, dict) and k_cf in sanitize._FINISH_META_KEYS:
            if _is_hidden_finish_meta_obj(v, _depth + 1):
                return True
            if filtered_for_card is None:
                filtered_for_card = dict(obj)
            filtered_for_card.pop(k, None)
    if _hidden(obj if filtered_for_card is None else filtered_for_card):
        return True
    for k, v in obj.items():
        k_cf = str(k).casefold()
        if k_cf in sanitize._FINISH_POTENTIAL_HIDDEN_KEYS:
            if isinstance(v, bool):
                if (k_cf == "visible" and not v) or ((k_cf in sanitize._FINISH_HIDDEN_TRUTHY_KEYS or k_cf == "thought") and v):
                    return True
            elif isinstance(v, (int, float)):
                if k_cf in sanitize._FINISH_HIDDEN_TRUTHY_KEYS or k_cf == "thought":
                    if (isinstance(v, float) and math.isnan(v)) or v != 0:
                        return True
                elif k_cf == "visible":
                    if v == 0:
                        return True
            elif isinstance(v, str) and k_cf not in sanitize._FINISH_STR_OVERRIDE_HIDDEN_KEYS:
                if sanitize.is_hidden_kv(k_cf, json.dumps(v, ensure_ascii=False)):
                    return True
    return False


def _obj_has_sensitive_or_internal_key(obj) -> bool:
    if isinstance(obj, dict):
        return _is_hidden_finish_meta_obj(obj) or any(
            sanitize.is_sensitive_or_internal_key(str(k)) or _obj_has_sensitive_or_internal_key(v)
            for k, v in obj.items()
        )
    if isinstance(obj, list):
        return any(_obj_has_sensitive_or_internal_key(v) for v in obj)
    return False


def _scrub_finish_inner(work: str, _depth: int = 0) -> tuple[str, bool, bool]:
    if _depth > 16 or len(work) > sanitize.MAX_DOCUMENT:
        return "[REDACTED]", True, True
    stripped_head = work.lstrip()
    if stripped_head.startswith("["):
        n = len(work)
        pos = len(work) - len(stripped_head) + 1
        kept_elems: list[str] = []
        arr_masked_spans: list[tuple[int, int]] = []
        saw_sensitive = False
        saw_hidden_elem = False
        arr_closed = False
        bad_syntax = False
        need_comma = False
        while True:
            pos = sanitize._FINISH_WS_RE.match(work, pos).end()
            if pos >= n:
                break
            if work[pos] == "]":
                arr_closed = True
                if sanitize._FINISH_WS_RE.match(work, pos + 1).end() < n:
                    bad_syntax = True
                break
            if need_comma:
                if work[pos] != ",":
                    bad_syntax = True
                    break
                pos = sanitize._FINISH_WS_RE.match(work, pos + 1).end()
                if pos >= n:
                    break
                if work[pos] in ",]":
                    bad_syntax = True
                    break
            elif work[pos] == ",":
                bad_syntax = True
                break
            first = work[pos]
            if first in "{[":
                elem_end, sub_mismatched = sanitize.scan_json_container_span(work, pos)
                if sub_mismatched:
                    bad_syntax = True
                    break
                elem_slice = work[pos:elem_end]
                if sanitize.is_self_contained_subslice(elem_slice):
                    arr_masked_spans.append((pos, elem_end))
                handled = False
                if elem_slice and elem_slice[-1] in "}]":
                    try:
                        sub_obj = json.loads(elem_slice)
                        sub_meta = json.loads(elem_slice, parse_float=sanitize.parse_meta_float)
                        if _obj_has_sensitive_or_internal_key(sub_meta):
                            saw_sensitive = True
                        if isinstance(sub_meta, dict) and _is_hidden_finish_meta_obj(sub_meta):
                            saw_hidden_elem = True
                            saw_sensitive = True
                        else:
                            kept_elems.append(
                                json.dumps(
                                    sanitize.scrub_finish_obj(_visible_finish_with_meta(sub_obj, sub_meta)),
                                    ensure_ascii=False,
                                )
                            )
                        handled = True
                    except ValueError as exc:
                        if str(exc) == "unsafe_text":
                            return "[REDACTED]", True, True
                    except RecursionError:
                        return "[REDACTED]", True, True
                if not handled:
                    sub_res, sub_sens, sub_corrupt = _scrub_finish_inner(elem_slice, _depth + 1)
                    if sub_sens:
                        saw_sensitive = True
                    if sub_res == "[REDACTED]" or (sub_corrupt and sub_sens):
                        return "[REDACTED]", True, True
                    if sub_res == "" and elem_slice.strip():
                        if not sub_corrupt or sanitize.has_hidden_kv_fragment(elem_slice):
                            saw_hidden_elem = True
                        else:
                            bad_syntax = True
                            break
                    else:
                        if sub_corrupt:
                            bad_syntax = True
                            break
                        kept_elems.append(sub_res)
                pos = elem_end
                need_comma = True
            elif first == '"':
                sm = sanitize._FINISH_JSON_STR_VAL_RE.match(work, pos)
                if sm is None:
                    bad_syntax = True
                    break
                elem_end = sm.end()
                raw_tok = work[pos:elem_end]
                val_clean = True
                try:
                    decoded_val = json.loads(raw_tok)
                    is_closed = True
                except ValueError:
                    decoded_val, is_closed = sanitize.decode_lenient_json_str(raw_tok)
                    if not is_closed and elem_end == n:
                        cand_body = re.sub(r"(?<!\\)((?:\\\\)*)\\(?:u[0-9a-fA-F]{0,3})?\Z", r"\1", raw_tok)
                        try:
                            decoded_val = json.loads(cand_body + '"')
                            val_clean = True
                        except ValueError:
                            val_clean = False
                    else:
                        val_clean = False
                if not (is_closed or (elem_end == n and val_clean)) or not val_clean:
                    bad_syntax = True
                    break
                ns_after = sanitize._FINISH_WS_RE.match(work, elem_end).end()
                if ns_after < n and work[ns_after] not in ",]":
                    bad_syntax = True
                    break
                red_val = sanitize.redact_lenient_finish_val(raw_tok, decoded_val, is_closed, val_clean)
                dumped = json.dumps(red_val, ensure_ascii=False)
                kept_elems.append(dumped if is_closed else dumped[:-1])
                pos = elem_end
                need_comma = True
            else:
                if first in ("'", "`"):
                    bad_syntax = True
                    break
                vm = sanitize._FINISH_JSON_SCALAR_VAL_RE.match(work, pos)
                if vm is None:
                    bad_syntax = True
                    break
                elem_end = vm.end()
                raw_sc = vm.group(0)
                val_clean = bool(
                    sanitize._FINISH_VALID_SCALAR_RE.match(raw_sc)
                    if elem_end < n
                    else (raw_sc and sanitize._FINISH_TRUNC_SCALAR_RE.match(raw_sc))
                )
                if not val_clean:
                    bad_syntax = True
                    break
                ns_after = sanitize._FINISH_WS_RE.match(work, elem_end).end()
                if ns_after < n and work[ns_after] not in ",]":
                    bad_syntax = True
                    break
                kept_elems.append(raw_sc)
                pos = elem_end
                need_comma = True
        if bad_syntax or sanitize.has_mismatched_brackets(work):
            if arr_masked_spans:
                arr_parts: list[str] = []
                cur_ap = 0
                for ms, me in arr_masked_spans:
                    arr_parts.append(work[cur_ap:ms])
                    arr_parts.append("{}" if work[ms] == "{" else "[]")
                    cur_ap = me
                arr_parts.append(work[cur_ap:])
                scan_arr = "".join(arr_parts)
            else:
                scan_arr = work
            if sanitize.has_hidden_kv_fragment(scan_arr) or sanitize.has_hidden_kv_fragment(re.sub(r"[\x00-\x1f]+", "", scan_arr)):
                return "", saw_sensitive, True
            return "[REDACTED]", True, True
        if not kept_elems and saw_hidden_elem:
            return "", saw_sensitive, False
        res_arr = "[" + ", ".join(kept_elems) + ("]" if arr_closed else "")
        scrubbed_arr = sanitize.safe_redact_finish_str(res_arr).strip()
        return (scrubbed_arr[:65536] if scrubbed_arr else ""), saw_sensitive, False
    is_obj_like = stripped_head.startswith("{")
    is_container_like = is_obj_like or stripped_head.startswith("[")
    if not is_container_like:
        esc_outer = sanitize.check_escaped_fragment_keys(work)
        if esc_outer == "hidden":
            return "", False, True
        if esc_outer == "redact":
            return "[REDACTED]", True, True
    allowed_next = ",}" if is_obj_like else ",}]"
    end_gap_re = sanitize._FINISH_OBJ_END_GAP_RE if is_obj_like else sanitize._FINISH_ARR_END_GAP_RE
    out: list[str] = []
    masked_sub_spans: list[tuple[int, int]] = []
    brace_stack: list[str] = []
    root_closed = False
    pos = 0
    n = len(work)
    saw_sensitive = False
    saw_bad_gap = False
    lock_redact = False

    def _scan_gap(gap: str, gap_re: re.Pattern[str]) -> bool:
        nonlocal lock_redact, saw_bad_gap, root_closed
        alt = sanitize.check_alt_keys_in_gap(gap)
        if alt == "hidden":
            return True
        if alt == "redact":
            lock_redact = True
        if not gap_re.fullmatch(gap) or re.search(r"[\{\[]\s*,|,\s*[,}\]]|\}\s*[\{\"]", gap):
            saw_bad_gap = True
        for ch_g in gap:
            if ch_g == "{":
                if root_closed or (brace_stack and brace_stack[-1] == "}"):
                    saw_bad_gap = True
                brace_stack.append("}")
            elif ch_g == "[":
                if root_closed or (brace_stack and brace_stack[-1] == "}"):
                    saw_bad_gap = True
                brace_stack.append("]")
            elif ch_g in "}]":
                if not brace_stack or brace_stack[-1] != ch_g:
                    saw_bad_gap = True
                else:
                    brace_stack.pop()
                    if not brace_stack:
                        root_closed = True
            elif root_closed and not ch_g.isspace():
                saw_bad_gap = True
        return False

    while pos < n:
        m = sanitize._FINISH_JSON_KEY_COLON_RE.search(work, pos)
        if m is None:
            tail_gap = work[pos:]
            if _scan_gap(tail_gap, end_gap_re):
                return "", saw_sensitive, bool(lock_redact or saw_bad_gap or sanitize.has_mismatched_brackets(work))
            out.append(tail_gap)
            break
        if m.start() > pos and _scan_gap(work[pos:m.start()], sanitize._FINISH_INTER_GAP_RE):
            return "", saw_sensitive, bool(lock_redact or saw_bad_gap or sanitize.has_mismatched_brackets(work))
        if not is_container_like or root_closed or not brace_stack or brace_stack[-1] != "}":
            saw_bad_gap = True
        raw_key = m.group(1)
        key_bad_esc = False
        try:
            decoded_key = norm_key = json.loads(f'"{raw_key}"')
        except ValueError:
            key_bad_esc = True
            decoded_key = sanitize.decode_lenient_escape_body(raw_key, drop_unknown_bs=False)
            norm_key = sanitize.decode_lenient_escape_body(raw_key, drop_unknown_bs=True)
        v_start = m.end()
        key_cf, norm_cf = decoded_key.casefold(), norm_key.casefold()
        if sanitize.is_hidden_kv(key_cf, work, v_start) or (norm_cf != key_cf and sanitize.is_hidden_kv(norm_cf, work, v_start)):
            return "", saw_sensitive, bool(lock_redact or saw_bad_gap or sanitize.has_mismatched_brackets(work))
        is_sens = sanitize.is_sensitive_or_internal_key(decoded_key) or (
            norm_key != decoded_key and sanitize.is_sensitive_or_internal_key(norm_key)
        )
        if is_sens:
            saw_sensitive = True
            if key_bad_esc:
                lock_redact = True
        elif key_bad_esc:
            saw_bad_gap = True
        key_prefix = (
            work[pos:m.start()]
            + json.dumps(sanitize.redact_lenient_finish_val(f'"{raw_key}"', decoded_key, True, not key_bad_esc), ensure_ascii=False)
            + work[m.end(1) + 1 : v_start]
            if "\\" in raw_key
            else work[pos:v_start]
        )
        if v_start >= n:
            out.append(key_prefix)
            if is_sens:
                out.append('"[REDACTED]"')
            break
        first = work[v_start]
        if first == '"':
            sm = sanitize._FINISH_JSON_STR_VAL_RE.match(work, v_start)
            if sm is None:
                lock_redact = True
                pos = v_start + 1
                continue
            val_end = sm.end()
            raw_tok = work[v_start:val_end]
            val_clean = True
            decoded_val = ""
            try:
                decoded_val = json.loads(raw_tok)
                is_closed = True
            except ValueError:
                decoded_val, is_closed = sanitize.decode_lenient_json_str(raw_tok)
                if not is_closed and val_end == n:
                    cand_body = re.sub(r"(?<!\\)((?:\\\\)*)\\(?:u[0-9a-fA-F]{0,3})?\Z", r"\1", raw_tok)
                    try:
                        decoded_val = json.loads(cand_body + '"')
                        val_clean = True
                    except ValueError:
                        val_clean = False
                else:
                    val_clean = False
            val_struct_ok = is_closed or (val_end == n and val_clean)
            out.append(key_prefix)
            if is_sens:
                out.append('"[REDACTED]"')
            else:
                red_val = sanitize.redact_lenient_finish_val(raw_tok, decoded_val, is_closed, val_clean)
                dumped = json.dumps(red_val, ensure_ascii=False)
                out.append(dumped if is_closed else dumped[:-1])
        elif first in "{[":
            val_end, sub_mismatched = sanitize.scan_json_container_span(work, v_start)
            if sub_mismatched:
                saw_bad_gap = True
            sub_slice = work[v_start:val_end]
            val_clean = False
            out.append(key_prefix)
            if is_sens:
                out.append('"[REDACTED]"')
                if val_end <= n and sub_slice and sub_slice[-1] in "}]":
                    try:
                        json.loads(sub_slice)
                        val_clean = True
                    except (ValueError, RecursionError):
                        pass
            else:
                is_meta_key = (
                    key_cf in sanitize._FINISH_META_KEYS
                    or norm_cf in sanitize._FINISH_META_KEYS
                    or key_cf in ("payload", "message", "userinput", "plannerresponse")
                    or norm_cf in ("payload", "message", "userinput", "plannerresponse")
                )
                if not is_meta_key and not saw_bad_gap and not lock_redact and sanitize.is_self_contained_subslice(sub_slice):
                    masked_sub_spans.append((v_start, val_end))
                handled = False
                if val_end <= n and sub_slice and sub_slice[-1] in "}]":
                    try:
                        sub_obj = json.loads(sub_slice)
                        sub_meta = json.loads(sub_slice, parse_float=sanitize.parse_meta_float)
                        val_clean = True
                        if _obj_has_sensitive_or_internal_key(sub_meta):
                            saw_sensitive = True
                        if isinstance(sub_meta, dict) and _is_hidden_finish_meta_obj(sub_meta):
                            if is_meta_key:
                                return "", saw_sensitive, bool(lock_redact or saw_bad_gap or sanitize.has_mismatched_brackets(work))
                            saw_sensitive = True
                            out.append("{}")
                        else:
                            out.append(
                                json.dumps(
                                    sanitize.scrub_finish_obj(_visible_finish_with_meta(sub_obj, sub_meta)),
                                    ensure_ascii=False,
                                )
                            )
                        handled = True
                    except ValueError as exc:
                        if str(exc) == "unsafe_text":
                            lock_redact = True
                            handled = True
                    except RecursionError:
                        lock_redact = True
                        handled = True
                if not handled:
                    sub_res, sub_sens, sub_corrupt = _scrub_finish_inner(sub_slice, _depth + 1)
                    if sub_sens:
                        saw_sensitive = True
                    if sub_corrupt:
                        saw_bad_gap = True
                    if sub_res == "" and sub_slice.strip():
                        if is_meta_key:
                            return "", saw_sensitive, bool(lock_redact or saw_bad_gap or sanitize.has_mismatched_brackets(work))
                        saw_sensitive = True
                        sub_res = "[]" if first == "[" else "{}"
                    elif sub_res == "[REDACTED]":
                        lock_redact = True
                    out.append(sub_res)
            val_struct_ok = val_clean
        else:
            vm = None if first in ("'", "`") else sanitize._FINISH_JSON_SCALAR_VAL_RE.match(work, v_start)
            if vm is None:
                if is_sens:
                    lock_redact = True
                else:
                    saw_bad_gap = True
                    out.append(key_prefix)
                pos = v_start + 1
                continue
            val_end = vm.end()
            raw_sc = vm.group(0)
            val_clean = bool(
                sanitize._FINISH_VALID_SCALAR_RE.match(raw_sc)
                if val_end < n
                else (raw_sc and sanitize._FINISH_TRUNC_SCALAR_RE.match(raw_sc))
            )
            val_struct_ok = val_clean
            out.append(key_prefix)
            out.append('"[REDACTED]"' if is_sens else work[v_start:val_end])
        if val_end < n:
            ns_after = sanitize._FINISH_WS_RE.match(work, val_end).end()
            if is_sens:
                if not val_clean or not sanitize._FINISH_OBJ_TAIL_AFTER_VAL_RE.match(work, ns_after):
                    lock_redact = True
            elif not val_struct_ok or (ns_after < n and work[ns_after] not in allowed_next):
                saw_bad_gap = True
        elif not val_struct_ok:
            if is_sens:
                lock_redact = True
            elif first not in ("{", "["):
                saw_bad_gap = True
        pos = val_end
    if not lock_redact and not saw_bad_gap and sanitize.has_mismatched_brackets(work):
        saw_bad_gap = True
    if lock_redact or saw_bad_gap:
        if masked_sub_spans:
            parts: list[str] = []
            cur_p = 0
            for ms, me in masked_sub_spans:
                parts.append(work[cur_p:ms])
                parts.append("{}" if work[ms] == "{" else "[]")
                cur_p = me
            parts.append(work[cur_p:])
            scan_work = "".join(parts)
        else:
            scan_work = work
        if sanitize.has_hidden_kv_fragment(scan_work) or sanitize.has_hidden_kv_fragment(re.sub(r"[\x00-\x1f]+", "", scan_work)):
            return "", saw_sensitive, True
        return "[REDACTED]", True, True
    scrubbed_text = sanitize.safe_redact_finish_str("".join(out)).strip()
    return (scrubbed_text[:65536] if scrubbed_text else ""), saw_sensitive, False


def _scrub_malformed_finish_json(s: str, _depth: int = 0) -> str:
    return _scrub_finish_inner(s, _depth)[0]


def _visible_finish_payload(value):
    """工作流的结构化交付可能同时含可见结论与标为内部的子记录。"""
    if isinstance(value, dict):
        return {
            k: _visible_finish_payload(v) for k, v in value.items()
            if k.casefold() not in sanitize._FINISH_INTERNAL_KEYS
            and not (isinstance(v, dict) and _is_hidden_finish_meta_obj(v))
        }
    if isinstance(value, list):
        return [_visible_finish_payload(v) for v in value if not (isinstance(v, dict) and _is_hidden_finish_meta_obj(v))]
    return value


def _visible_finish_with_meta(val, meta_val):
    if isinstance(val, dict) and isinstance(meta_val, dict):
        return {
            k: _visible_finish_with_meta(v, meta_val.get(k, v))
            for k, v in val.items()
            if k.casefold() not in sanitize._FINISH_INTERNAL_KEYS
            and not (isinstance(mv := meta_val.get(k, v), dict) and _is_hidden_finish_meta_obj(mv))
        }
    if isinstance(val, list) and isinstance(meta_val, list) and len(val) == len(meta_val):
        return [
            _visible_finish_with_meta(v, mv)
            for v, mv in zip(val, meta_val)
            if not (isinstance(mv, dict) and _is_hidden_finish_meta_obj(mv))
        ]
    return _visible_finish_payload(val)


def _extract_finish_text(tool_map: dict) -> str:
    """提取子代理显式终态交付工具 finish 的结构化结论（经键值脱敏，不触碰普通文件或命令工具参数）。"""
    fn = _mapping(tool_map.get("function"))
    tname = sanitize._text(
        tool_map.get("name") or tool_map.get("tool") or tool_map.get("toolName") or tool_map.get("tool_name") or fn.get("name")
    ).strip().casefold()
    try:
        if tname != "finish" or _is_hidden_finish_meta_obj(tool_map) or _is_hidden_finish_meta_obj(fn):
            return ""
    except RecursionError:
        return "[REDACTED]"
    raw_args = None
    for container in (tool_map, fn):
        for key in ("args", "arguments", "input"):
            if container.get(key) is not None:
                raw_args = container[key]
                break
        if raw_args is not None:
            break
    if raw_args is None:
        return ""
    parsed_obj = raw_args
    meta_obj = raw_args
    if isinstance(raw_args, str):
        s = raw_args.strip()
        if not s:
            return ""
        try:
            parsed_obj = json.loads(s)
            meta_obj = json.loads(s, parse_float=sanitize.parse_meta_float)
        except (ValueError, RecursionError):
            return _scrub_malformed_finish_json(s)
    if isinstance(parsed_obj, (dict, list)):
        try:
            if isinstance(meta_obj, dict) and _is_hidden_finish_meta_obj(meta_obj):
                return ""
            parsed_obj = _visible_finish_with_meta(parsed_obj, meta_obj)
            if not parsed_obj:
                return ""
            if isinstance(parsed_obj, dict) and set(parsed_obj.keys()) <= {"response", "result", "summary"} and len(parsed_obj) == 1:
                only_val = next(iter(parsed_obj.values()))
                if isinstance(only_val, str) and only_val.strip():
                    return sanitize.redact_with_ctrl_fold(only_val.strip())[:65536]
            scrubbed = sanitize.scrub_finish_obj(parsed_obj)
            return json.dumps(scrubbed, ensure_ascii=False, indent=2)[:65536]
        except (ValueError, RecursionError):
            return "[REDACTED]"
    if isinstance(parsed_obj, str) and parsed_obj.strip():
        return sanitize.redact_with_ctrl_fold(parsed_obj.strip())[:65536]
    return ""


def _filter_user_content_blocks(raw, *records):
    """正文和原生用户输入共用按位置核验的分块来源。"""
    return card_events.user_blocks(raw, *records)


def _blocks(raw, *user_records):
    if user_records:
        raw = _filter_user_content_blocks(raw, *user_records)
    if isinstance(raw, str):
        return [("text", raw)]
    if not isinstance(raw, list):
        return []
    parts = []
    for item in raw:
        if isinstance(item, str):
            parts.append(("text", item))
            continue
        block = _mapping(item)
        kind = block.get("type", "text")
        if block.get("thought") or _hidden(block):
            continue
        if "functionCall" in block or kind in ("tool_use", "tool_call", "function_call", "custom_tool_call"):
            ref = _mapping(block.get("functionCall")) or block
            parts.append(("tool", sanitize._text(ref.get("name") or ref.get("tool") or ref.get("toolName"))))
            if not user_records:
                fin_txt = _extract_finish_text(ref)
                if fin_txt:
                    parts.append(("text", fin_txt))
        elif kind in ("tool_result", "function_response", "function_call_output", "custom_tool_call_output"):
            parts.append(("tool", ""))
        elif user_records:
            parts.extend(("text", text) for text in card_events.user_texts([block]))
        elif kind in ("text", "input_text", "output_text") and isinstance(block.get("text"), str):
            parts.append(("text", block["text"]))
    return parts


def _decode(rec, *envelopes):
    """拆分原始记录为有序的可见文本和工具名，未知类型不猜测内容。"""
    kind = sanitize._text(rec.get('type'))
    if _hidden(rec):
        return []
    role = sanitize._text(rec.get('role') or rec.get('author')).lower()
    raw = rec.get('content', rec.get('parts'))
    msg = _mapping(rec.get('message'))
    if card_events.kind(rec) == "generic":
        # 只有遍历同一转录时才能核实提问调用。孤立的工具返回不得当作真人发言。
        return []
    request = card_events.agy_input(rec)
    if request is not None:
        return [(request.role, request.text)] if request.role else []
    if kind in ("response_item", "event_msg"):
        payload = _mapping(rec.get("payload"))
        if _hidden(payload):
            return []
        if kind == "event_msg":
            if payload.get("type") == "agent_message" and sanitize._text(payload.get("message")):
                return [("assistant", payload["message"])]
            if payload.get("type") == "user_message":
                raw = _filter_user_content_blocks(payload.get("message"), rec, payload)
                return [("user", text) for text in card_events.user_texts(raw)]
            return []
        if payload.get('type') in ('function_call', 'custom_tool_call', 'function_call_output', 'custom_tool_call_output'):
            return [("assistant" if typ == "text" else typ, txt) for typ, txt in _blocks([payload])]
        return _decode(payload, rec) if payload.get('type') in ('message', None) else []
    if card_events.kind(rec) in ("tool_use", "tool_call", "function_call", "custom_tool_call"):
        return [("assistant" if typ == "text" else typ, txt) for typ, txt in _blocks([rec])]
    if msg and card_events.kind(rec) in ("", "user", "assistant", "human", "model", "agent", "message"):
        raw = msg.get("content")
        role = sanitize._text(msg.get("role") or kind).lower()
        if _hidden(msg):
            return []
    elif card_events.kind(rec) in ("planner_response", "model_response") or rec.get("plannerResponse"):
        pr = _mapping(rec.get("plannerResponse"))
        if _hidden(pr):
            return []
        parts = [("assistant", sanitize._text(pr.get("response") or pr.get("text") or pr.get("content") or raw or rec.get("text")))]
        raw_tools = next(
            (
                val
                for val in (pr.get("toolCalls"), pr.get("tool_calls"), rec.get("toolCalls"), rec.get("tool_calls"))
                if isinstance(val, list) and val
            ),
            [],
        )
        tool_list = list(raw_tools)
        if not tool_list and isinstance(pr.get("toolCall") or rec.get("toolCall"), dict):
            tool_list = [pr.get("toolCall") or rec.get("toolCall")]
        finish_chunks = []
        for tool in tool_list:
            tmap = _mapping(tool)
            fn = _mapping(tmap.get("function"))
            if _hidden(tmap) or _hidden(fn):
                continue
            parts.append(("tool", sanitize._text(tmap.get("name") or tmap.get("toolName") or tmap.get("tool_name") or fn.get("name"))))
            fin_txt = _extract_finish_text(tmap)
            if fin_txt:
                finish_chunks.append(fin_txt)
        if finish_chunks:
            joined_fin = "\n\n".join(finish_chunks)
            if parts and parts[0][0] == "assistant" and not parts[0][1].strip():
                parts[0] = ("assistant", joined_fin)
            else:
                parts.append(("assistant", joined_fin))
        return parts
    elif kind in _DSH_VISIBLE:
        obj = _mapping(rec.get("data"))
        if _hidden(obj) or _hidden(_mapping(obj.get("message"))):
            return []
        if kind == "tool/call":
            return [("tool", sanitize._text(obj.get("name")))]
        role = kind.split("/")[0]
        if kind == "user/message":
            src_kind = sanitize._text(_mapping(obj.get("source")).get("kind")).strip().casefold()
            if src_kind in _DSH_RECEIPT_SOURCES:
                role = "receipt"
            elif src_kind not in _DSH_HUMAN_USER_SOURCES:
                return []
        msg = _mapping(obj.get("message"))
        envelopes = (*envelopes, obj)
        raw = msg.get("content")
        if raw is None:
            raw = obj.get("content")
        if raw is None and not isinstance(obj.get("message"), dict):
            raw = obj.get("message")
        if raw is None and role == "receipt":
            raw = obj.get("summary")
    elif "user_prompt" in rec:
        role, raw = "user", rec["user_prompt"]
    elif "assistant_response" in rec:
        role, raw = "assistant", rec["assistant_response"]
    elif not role and kind in ("user", "assistant", "human"):
        role = kind
    role = {"human": "user", "model": "assistant", "agent": "assistant"}.get(role, role)
    if role not in ("user", "assistant", "receipt"):
        return []
    parts = []
    sources = (*envelopes, rec, msg) if role == "user" else ()
    for typ, text in _blocks(raw, *sources):
        if typ == 'tool':
            parts.append((typ, text))
        elif parts and parts[-1][0] == role:
            parts[-1] = (role, parts[-1][1] + '\n' + text)
        else:
            parts.append((role, text))
    return parts


def _denied_cwd(paths, exclusions):
    # 路径来自会话元数据，只作词法与段落 glob 比较。不得跟随链接或打开记录中提到的目录。
    return bool(exclusions) and any(
        sanitize.is_excluded_path(p, exclusions)
        for p in paths if sanitize._text(p))


_AGY_TOOL_PATH_KEYS = (
    "Cwd",
    "cwd",
    "DirectoryPath",
    "SearchDirectory",
    "SearchPath",
    "AbsolutePath",
    "TargetFile",
    "FilePath",
    "Path",
    "ScriptPath",
    "workspacePath",
    "workspace_path",
)


def _decode_file_uri_path(raw: str) -> str:
    s = raw.strip()
    if "\x00" in s:
        return ""
    if re.match(r"^[\\/]{2}[.?][\\/][A-Za-z]:[\\/]", s):
        return s[4:]
    if not s.lower().startswith("file:"):
        return s
    try:
        from urllib.parse import unquote
        parsed = urlsplit(s)
        host = unquote(parsed.netloc)
        p = unquote(parsed.path)
        if "\x00" in host or "\x00" in p:
            return ""
        if re.fullmatch(r"[A-Za-z]:", host):
            return host + p
        if host and host.casefold() != "localhost":
            return f"//{host}{p}"
        if re.match(r"^/[A-Za-z]:/", p):
            p = p[1:]
        return p
    except ValueError:
        return ""


def _agy_tool_paths(row) -> list[str]:
    out: list[str] = []

    def add_path(raw):
        if isinstance(raw, str) and raw.strip() and "\x00" not in raw:
            cand = _decode_file_uri_path(raw)
            if cand.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", cand) or Path(cand).is_absolute():
                out.append(cand)

    pr = _mapping(row.get("plannerResponse"))
    tool_objs: list[dict] = []
    if card_events.kind(row) in ("tool_call", "tool_use", "function_call"):
        tool_objs.append(row)
    for container in (row, pr):
        if isinstance(container.get("toolCall"), dict):
            tool_objs.append(container["toolCall"])
        for key in ("toolCalls", "tool_calls"):
            if isinstance(container.get(key), list):
                tool_objs.extend(t for t in container[key] if isinstance(t, dict))
    for tmap in tool_objs:
        fn = _mapping(tmap.get("function"))
        for src in (tmap, fn):
            for akey in ("args", "arguments", "input"):
                aval = src.get(akey)
                if isinstance(aval, str) and aval.strip().startswith("{"):
                    try:
                        aval = json.loads(aval)
                    except (ValueError, RecursionError):
                        aval = None
                if isinstance(aval, dict):
                    for pkey in _AGY_TOOL_PATH_KEYS:
                        add_path(aval.get(pkey))
    for container in (row, _mapping(row.get("metadata")), _mapping(row.get("userInput")), pr):
        for ukey in ("workspaceUris", "workspace_uris", "corpusNames"):
            uval = container.get(ukey)
            if isinstance(uval, list):
                for item in uval:
                    add_path(item)
        for skey in ("workspacePath", "workspace_path", "workspaceUri", "workspace_uri"):
            sval = container.get(skey)
            if isinstance(sval, str):
                add_path(sval)
            elif isinstance(sval, list):
                for item in sval:
                    add_path(item)
    return out


def _normalize_dir_field(raw):
    if isinstance(raw, str) and raw.lstrip().lower().startswith("file:"):
        if "\x00" in raw or "%00" in raw.lower():
            return "\x00"
        decoded = _decode_file_uri_path(raw)
        return decoded if decoded else raw
    return raw


def _event_directories(row):
    """转录与数据库均须核对外层、元数据与消息载荷中的显式工作目录（兼容 `file://` URI）。"""
    detail = _mapping(row.get("data"))
    return tuple(
        _normalize_dir_field(obj[key])
        for record in (*card_events.carriers(row), detail, _mapping(detail.get("message")))
        for obj in card_events._metadata(record)
        for key in ("cwd", "project_path", "workspacePath", "workspace_path")
        if key in obj
    )


def parse(records, meta, issues, *, exclusions=(), echoes=None, with_origin=False):
    """同一轮以带来源的用户消息为准，保留仅有事件的旧记录和连续相同发言。"""
    echoes = echoes or card_events.UserEchoes()
    pending = []
    size = 0
    for fallback, event in _visible_events(records, meta, issues, exclusions, echoes, with_origin):
        if not echoes.accepts(fallback):
            meta.setdefault("_echoes", set()).add(sanitize.digest(*event[:2]))
            continue
        if fallback is None and not pending:
            yield event
            continue
        # 前置回显须等待其来源。只保留已筛选的可见事件，不缓存原转录或工具数据。
        size += len(event[1].encode("utf8")) + 128
        if size > sanitize.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        pending.append((fallback, event))
    for fallback, event in pending:
        if echoes.accepts(fallback):
            yield event
        else:
            meta.setdefault("_echoes", set()).add(sanitize.digest(*event[:2]))


def _codex_parent(header):
    source = _mapping(header.get("source"))
    spawn = _mapping(_mapping(source.get("subagent")).get("thread_spawn"))
    return sanitize._text(header.get("parent_thread_id") or header.get("forked_from_id")
                          or spawn.get("parent_thread_id"))


def _is_subagent_notification_row(row: dict, row_tag: str, row_pay: dict) -> bool:
    if _hidden(row) or _hidden(row_pay):
        return False
    if row_tag == "response_item":
        role = sanitize._text(row_pay.get("role") or row_pay.get("author")).lower()
        if row_pay.get("type") not in ("message", None) or role not in ("user", "human"):
            return False
        raw = _filter_user_content_blocks(row_pay.get("content", row_pay.get("parts")), row, row_pay)
    elif row_tag == "event_msg" and card_events.kind(row_pay) == "user_message":
        raw = _filter_user_content_blocks(row_pay.get("message"), row, row_pay)
    else:
        return False
    cleaned = [c for txt in card_events.user_texts(raw) if (c := sanitize.clean(txt))]
    return bool(cleaned) and all(c.startswith("<subagent_notification>") for c in cleaned)


def _bind_obs_row_turn(row: dict, row_turn: str) -> dict:
    def _sync_dict(d: dict, depth: int = 0) -> dict:
        if depth > 16:
            return d
        out: dict | None = None
        for k in ("turn_id", "turnId"):
            if k in d and d[k] != row_turn:
                if out is None:
                    out = dict(d)
                out[k] = row_turn
        for mk in ("metadata", "internal_chat_message_metadata_passthrough"):
            mv = d.get(mk)
            if isinstance(mv, dict):
                nmv = _sync_dict(mv, depth + 1)
                if nmv is not mv:
                    if out is None:
                        out = dict(d)
                    out[mk] = nmv
        return out if out is not None else d

    obs = _sync_dict(row)
    pay = obs.get("payload")
    if isinstance(pay, dict):
        npay = _sync_dict(pay)
        if npay is not pay:
            if obs is row:
                obs = dict(row)
            obs["payload"] = npay
    ecol = obs.get("_echo_columns")
    if isinstance(ecol, dict):
        necol = _sync_dict(ecol)
        if necol is not ecol:
            if obs is row:
                obs = dict(row)
            obs["_echo_columns"] = necol
    pay_after = obs.get("payload")
    if not any(isinstance(o, dict) and any(k in o for k in ("turn_id", "turnId")) for o in (obs, pay_after)):
        obs = {**obs, "turn_id": row_turn}
    return obs


def _visible_events(records, meta, issues, exclusions, echoes, with_origin):
    """只投影可见文本、工具名和记录归属，用户事件能否采用由上层统一裁定。"""
    previous = None
    last_raw_echo = None
    carry_role = ""
    carry_open_tags: list[str] = []
    inherited = None
    foreign = False
    saw_human_user = False
    non_subagent_fork = False
    cards = card_events.CardTracker(meta.get("sid", ""))
    seen_inputs = {}
    issue_count = len(issues)
    turn_seq = 0
    explicit_ctx_turn = ""
    active_turn = "\x00turn:0"
    turn_has_event = False
    turn_has_reply = False
    turn_saw_unnumbered_env = False

    def _reset_turn(new_explicit: str = "") -> None:
        nonlocal turn_seq, explicit_ctx_turn, active_turn, turn_has_event, turn_has_reply, turn_saw_unnumbered_env
        nonlocal previous, last_raw_echo
        if new_explicit:
            explicit_ctx_turn = new_explicit
            active_turn = new_explicit
        else:
            turn_seq += 1
            explicit_ctx_turn = ""
            active_turn = f"\x00turn:{turn_seq}"
        turn_has_event = False
        turn_has_reply = False
        turn_saw_unnumbered_env = False
        previous = None
        last_raw_echo = None

    for row in records:
        # 行读取器遇到损坏或过大的记录时会跳过该行并登记问题，不能再假定两行相邻。
        if len(issues) != issue_count:
            cards.reset()
            carry_role = ""
            carry_open_tags = []
            _reset_turn()
            issue_count = len(issues)
        if not isinstance(row, dict):
            cards.reset()
            carry_role = ""
            carry_open_tags = []
            _reset_turn()
            issues.append("invalid_event")
            issue_count = len(issues)
            continue
        kind = row.get("type")
        header = _mapping(row.get("payload")) if kind == "session_meta" else {}
        detail = _mapping(row.get("data"))
        directories = (_normalize_dir_field(header.get("cwd")), *_event_directories(row))
        if _denied_cwd(directories, exclusions):
            meta["_denied"] = True
        try:
            sid = card_events.declared_session_id(row)
        except ValueError:
            cards.reset()
            carry_role = ""
            carry_open_tags = []
            _reset_turn()
            issues.append("mixed_session")
            issue_count = len(issues)
            inherited = None
            if kind == "session_meta":
                foreign = True
            continue
        if foreign and (not sid or kind != "session_meta"):
            continue
        if sid and meta.setdefault("sid", sid) != sid:
            cards.reset()
            carry_role = ""
            carry_open_tags = []
            _reset_turn()
            # 父会话头记录须与原始会话目录一致。登记的项目根和 Stop 事件目录都不能充当父链证据。
            meta_cwd = _normalize_dir_field(meta.get("cwd"))
            if (kind == "session_meta" and sid == inherited and any(directories)
                    and all(sanitize._text(value) and sanitize._text(meta_cwd)
                            and Path(os.path.normpath(_normalize_dir_field(value))) == Path(os.path.normpath(meta_cwd))
                            for value in directories if value)):
                inherited = _codex_parent(header)
                continue
            issues.append("mixed_session")
            issue_count = len(issues)
            inherited = None
            if kind == "session_meta":
                foreign = True
            continue
        foreign = False
        inherited = _codex_parent(header) if kind == "session_meta" else None
        # 首个工作目录供父链和全局转录归属核对。交付时复查所有后续目录。
        for directory in directories:
            if sanitize._text(directory):
                meta.setdefault("_directories", {})[os.path.normpath(directory)] = None
        t_paths = _agy_tool_paths(row)
        if t_paths:
            if _denied_cwd(t_paths, exclusions):
                meta["_denied"] = True
            else:
                meta.setdefault("_tool_sources", {}).update(dict.fromkeys(t_paths))
                seen_tp = meta.setdefault("_tool_paths", [])
                if len(seen_tp) < 128:
                    seen_tp.extend(t_paths[: 128 - len(seen_tp)])
        origin = {} if with_origin else None
        for key, values in {
            "cwd": directories,
            "remote": [_mapping(header.get("git")).get("repository_url"), row.get("repository_url")],
            "branch": [_mapping(header.get("git")).get("branch"), row.get("gitBranch"), row.get("branch")],
            "parent": [
                _codex_parent(header),
                row.get("parentSessionId"),
                row.get("parent_session_id"),
                row.get("parentSession"),
            ],
        }.items():
            value = next((sanitize._text(x) for x in values if sanitize._text(x)), None)
            if value:
                if with_origin and key in ("cwd", "remote"):
                    origin[key] = value
                if key == "branch":
                    meta[key] = value
                else:
                    meta.setdefault(key, value)
        dsh_origin = sanitize._text(row.get("origin")).strip().casefold() if kind == "session" else ""
        dsh_depth = row.get("delegationDepth") if kind == "session" else 0
        dsh_is_subagent = (
            dsh_origin == "subagent"
            or (isinstance(dsh_depth, int) and not isinstance(dsh_depth, bool) and dsh_depth > 0)
        )
        if kind == "session" and dsh_origin in ("side", "rewind") and not dsh_is_subagent:
            non_subagent_fork = True
        parent_implies_subagent = bool(meta.get("parent")) and not non_subagent_fork
        if (
            card_events._is_truthy_flag(row.get("isSidechain"))
            or card_events._is_truthy_flag(row.get("is_sidechain"))
            or row.get("agentId")
            or row.get("agent_id")
            or dsh_is_subagent
            or parent_implies_subagent
            or card_events.agent_source(header.get("source"))
        ):
            meta["subagent"] = True
        if not saw_human_user and card_events.kind(row) == "system_message":
            sys_txt = sanitize._text(row.get("content") or row.get("message") or row.get("text"))
            if "<SYSTEM_MESSAGE>" in sys_txt or "You have just started. Your assignment" in sys_txt or row.get("step_index", 0) in (0, "0"):
                m_sys = _AGY_DELEGATED_SYS_RE.search(sys_txt)
                if m_sys:
                    meta["subagent"] = True
                    meta.setdefault("parent", m_sys.group(1))
        stamp = sanitize._time(
            row.get("timestamp")
            or row.get("time")
            or row.get("createdAt")
            or header.get("timestamp")
            or row.get("created_at_ms")
            or row.get("created_at")
            or detail.get("timestamp")
        )
        if stamp:
            meta.setdefault("stamp", stamp)
        branch = card_events.sidechain(row) or card_events.subagent(row)
        # 先核对会话和排除目录，再跳过同一步重发。重发行不能清除待答的提问。
        step = row.get("step_index")
        if isinstance(step, str) and step.strip().isascii() and step.strip().isdigit():
            step = step.strip().lstrip("0") or "0"
        elif type(step) is int and step >= 0:
            step = str(step)
        else:
            step = None
        if step is not None and not branch and (request := card_events.agy_input(row)) and request.role == "user":
            key = sanitize.digest(step, request.text)
            if key in seen_inputs:
                continue
            if len(seen_inputs) >= 4096:
                seen_inputs.pop(next(iter(seen_inputs)))
            seen_inputs[key] = None
        row_tag = card_events.kind(row)
        row_pay = _mapping(row.get("payload"))
        turn_sources = (
            row,
            row_pay,
            *card_events._metadata(row),
            *card_events._metadata(row_pay),
            _mapping(row.get("_echo_columns")),
        )
        has_turn_key = any(
            isinstance(obj, dict) and any(k in obj for k in ("turn_id", "turnId"))
            for obj in turn_sources
        )
        turn_raw_vals = [
            obj[k]
            for obj in turn_sources
            if isinstance(obj, dict)
            for k in ("turn_id", "turnId")
            if k in obj and obj[k] is not None
        ]
        turn_vals = [
            s
            for v in turn_raw_vals
            if not isinstance(v, bool) and (s := str(v).strip())
        ]
        row_turn = (
            turn_vals[0]
            if (turn_vals and len(turn_vals) == len(turn_raw_vals) and all(t == turn_vals[0] for t in turn_vals))
            else ""
        )
        is_subagent_notif = not branch and _is_subagent_notification_row(row, row_tag, row_pay)
        if row_tag == "turn_context":
            if row_turn:
                if row_turn != active_turn:
                    _reset_turn(row_turn)
            elif turn_has_event or explicit_ctx_turn:
                _reset_turn()
        elif not branch:
            if row_turn and row_turn != active_turn:
                _reset_turn(row_turn)
            elif not has_turn_key and turn_has_reply and not is_subagent_notif and (
                (row_tag == "response_item" and row_pay.get("role") in ("user", "human"))
                or (row_tag == "event_msg" and card_events.kind(row_pay) == "user_message")
            ):
                _reset_turn()
        obs_row = row
        is_pure_env = False
        if not branch and not is_subagent_notif and row_tag in ("response_item", "event_msg"):
            if not has_turn_key:
                if (
                    row_tag == "response_item"
                    and row_pay.get("role") in ("user", "human")
                    and card_events.kind(row_pay) in ("", "message")
                ):
                    env_txt = echoes._single_text(row, row_pay, "content")
                    env_m = echoes._environment.match(env_txt) if env_txt else None
                    is_pure_env = bool(env_m and env_m.end() == len(env_txt))
                if is_pure_env:
                    turn_saw_unnumbered_env = True
                elif row_tag == "response_item" or explicit_ctx_turn or not turn_saw_unnumbered_env:
                    obs_row = {**row, "turn_id": active_turn}
            elif row_turn:
                obs_row = _bind_obs_row_turn(row, row_turn)
        fallback = None if (branch or is_subagent_notif) else echoes.observe(obs_row)
        if not branch and not is_subagent_notif and (
            fallback is not None
            or (row_tag == "response_item" and row_pay.get("role") in ("user", "human") and not is_pure_env)
        ):
            turn_has_event = True
        try:
            reply = cards.observe(row)
            if reply and reply.answer:
                carry_role = ""
                carry_open_tags = []
                last_raw_echo = None
                prefix = "" if re.match(r"^Q1[ \t]*[:：]", reply.answer) else "A1: "
                events = [("user", "【提问卡选择】\n" + prefix + reply.answer)]
            else:
                events = _decode(row)
        except (TypeError, ValueError, RecursionError):
            carry_role = ""
            carry_open_tags = []
            _reset_turn()
            issues.append("invalid_event")
            issue_count = len(issues)
            continue
        cur_turn = row_turn or active_turn
        for role, text in events:
            role = "assistant" if role == "text" else role
            if role == "user" and branch:
                role = "agent_input"
            if role == "user" and not branch and not has_turn_key and turn_has_reply and not is_subagent_notif:
                _reset_turn()
                cur_turn = active_turn
            if not branch:
                turn_has_event = True
                if role in ("assistant", "tool", "receipt"):
                    turn_has_reply = True
            if role == "tool":
                carry_role = ""
                carry_open_tags = []
                last_raw_echo = None
                body = sanitize.safe_message(sanitize.clean(text, issues), issues)
                if not body:
                    body = "工具返回结果"
                else:
                    tool = body if re.fullmatch(r"[\w.-]{1,100}", body) else "工具"
                    body = "调用工具: " + tool
            else:
                if (
                    role == "assistant"
                    and kind in ("event_msg", "response_item")
                    and last_raw_echo is not None
                    and last_raw_echo[0] in ("event_msg", "response_item")
                    and last_raw_echo[0] != kind
                    and not (last_raw_echo[1] and cur_turn and last_raw_echo[1] != cur_turn)
                    and last_raw_echo[2:] == (role, text)
                ):
                    last_raw_echo = None
                    previous = None
                    continue
                last_raw_echo = (kind, cur_turn, role, text)
                if role != carry_role:
                    carry_role = role
                    carry_open_tags = []
                cleaned, carry_open_tags = sanitize.clean_stateful(text, carry_open_tags, issues)
                body = sanitize.safe_message(cleaned, issues)
                if not body:
                    continue
            if role == "user" and body.startswith("<subagent_notification>"):
                role = "receipt"
            if role == "user":
                saw_human_user = True
            if (
                role == "assistant"
                and kind in ("event_msg", "response_item")
                and previous is not None
                and previous[0] in ("event_msg", "response_item")
                and previous[0] != kind
                and not (previous[1] and cur_turn and previous[1] != cur_turn)
                and previous[2:] == (role, body)
            ):
                previous = None
                last_raw_echo = None
                continue
            previous = (kind, cur_turn, role, body)
            event = (role, body, stamp, meta.get("branch", ""))
            issue_count = len(issues)
            yield fallback, (*event, origin) if with_origin else event
        issue_count = len(issues)


def _open_binary(path, flags):
    """底层打开成功后，若流未能接管描述符，先关闭再传播原异常。"""
    fd = os.open(path, flags)
    try:
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def read_events(path, decompress, issues):
    target = sanitize.safe_path(path)
    fs_target = core.win_fs_path(target)
    before = store.regular(target)
    suffix = target.suffix.casefold()
    if suffix == ".json":
        doc = json.loads(store.read_bytes(target).decode("utf-8-sig"))
        if isinstance(doc, dict):
            yield doc
            for field in ("messages", "steps", "events"):
                if isinstance(doc.get(field), list):
                    yield from doc[field]
                    break
        elif isinstance(doc, list):
            yield from doc
        else:
            issues.append("invalid_transcript")
        return
    issue_mark = len(issues)
    if suffix in (".zstd", ".zst"):
        lines = decompress(target, issues)
    else:
        lines = None
    def decode(lines):
        for line in lines:
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except (ValueError, UnicodeError, RecursionError):
                issues.append("malformed_record")
    if lines is None:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with _open_binary(fs_target, flags) as stream:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise ValueError("source_changed")
            yield from decode(store.stream_bounded_lines(stream, issues, max_total_bytes=sanitize.MAX_DOCUMENT))
    else:
        yield from decode(lines)
    new_issues = issues[issue_mark:]
    if "oversize_session" in new_issues:
        raise ValueError("oversize_session")
    if "unreadable_compressed" in new_issues:
        raise ValueError("unreadable_compressed")
    after = store.regular(target)
    if not os.path.samestat(before, after) or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("source_changed")


def _dsh_home():
    return sanitize.policy_path(os.environ.get('DSH_HOME') or Path.home() / '.dsh')


def _opencode_data_dir():
    override = os.environ.get("OPENCODE_DATA_DIR", "").strip()
    if override:
        return sanitize.policy_path(override)
    if os.name != "nt":
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        if xdg:
            return sanitize.policy_path(Path(xdg) / "opencode")
    return sanitize.policy_path(Path.home() / ".local/share/opencode")


def roots():
    home = sanitize.policy_path(Path.home())
    codex = sanitize.policy_path(os.environ.get('CODEX_HOME') or home / '.codex')
    claude = sanitize.policy_path(os.environ.get("CLAUDE_CONFIG_DIR") or home / '.claude')
    folders = [('codex', codex / 'sessions'), ('codex', codex / 'archived_sessions'),
              ('claude', claude / 'projects'), ('dsh', _dsh_home() / 'sessions')]
    for product in sanitize.ANTIGRAVITY_PRODUCTS:
        folders.extend(('antigravity', home / '.gemini' / product / k) for k in ('brain', 'conversations'))
    folders.append(('antigravity', home / '.gemini/conversations'))
    return folders


def private_session_tree(path, *, allow_headless=False):
    """按实际来源剪枝。只对当前 DSH 主目录下明确选择的后台来源放行。"""
    if sanitize.is_antigravity_scratch(path):
        return True
    home = _dsh_home()
    if allow_headless and sanitize.path_is_relative_to(path.absolute(), home / "headless-sessions"):
        return False
    return sanitize.is_dsh_headless(path, home)


def _walk(root, cfg, issues, *, allow_headless=False):
    root = sanitize.policy_path(root)
    eff_excl = sanitize.effective_exclusions(cfg)
    sys_paths = [cfg.get("_state_dir") or store.state_path()]
    if isinstance(cfg.get("dest"), str) and cfg["dest"].strip():
        sys_paths.append(sanitize.policy_path(cfg["dest"]) / store.LIBRARY)

    def excluded(p):
        absolute = p.absolute()
        return (private_session_tree(absolute, allow_headless=allow_headless)
                or sanitize.is_excluded_path(absolute, eff_excl)
                or any(sanitize.path_is_relative_to(absolute, x) for x in sys_paths))
    if excluded(root):
        return
    try:
        safe_root = sanitize.safe_path(root)
        fs_root = core.win_fs_path(safe_root)
        if not fs_root.is_dir():
            return
        walk_root = fs_root
        if os.name == "nt":
            norm_root = os.path.normpath(str(safe_root))
            if core._WIN_NORMAL_DRIVE_RE.match(norm_root) and ".." not in Path(norm_root).parts:
                walk_root = Path("\\\\?\\" + norm_root)
        for folder, dirs, names in os.walk(walk_root, onerror=lambda _: issues.append("unreadable_directory")):
            p = core.strip_win_extended_drive(Path(folder))
            dirs[:] = sorted(n for n in dirs if n.casefold() not in {'.git', 'node_modules', 'hooks', '__pycache__'}
                           and not excluded(p / n) and not core.is_reparse_or_link(p / n))
            for name in sorted(names):
                if not excluded(p / name):
                    yield p / name
    except (OSError, ValueError):
        issues.append("unreadable_directory")


def _git_project(remote):
    if not remote:
        return ''
    try:
        uri = urlsplit(re.sub(r'^([\w.-]+@[\w.-]+):', r'ssh://\1/', remote))
        if uri.scheme not in ('http', 'https', 'ssh', 'git') or not uri.hostname or not uri.path.strip('/'):
            return ''
        return (uri.hostname.lower() + (f':{uri.port}' if uri.port else '') + '/' +
                uri.path.strip('/').removesuffix('.git'))
    except ValueError:
        return ''


def _match_project(target, projects):
    norm = sanitize.policy_path(target)
    for directory in sorted(projects, key=len, reverse=True):
        if sanitize.path_is_relative_to(norm, directory):
            return directory
    return None


def project(meta, cfg):
    cwd = meta.get("_project_root") or meta.get("cwd", "")
    if not cwd:
        directories = meta.get("_directories") or {}
        abs_dirs = [p for p in directories if sanitize._text(p) and Path(os.path.normpath(p)).is_absolute()]
        matched_dirs = [m for m in (_match_project(p, cfg["projects"]) for p in abs_dirs) if m is not None]
        if len(set(matched_dirs)) == 1:
            cwd = matched_dirs[0]
        elif not matched_dirs and len(abs_dirs) == 1:
            cwd = abs_dirs[0]
    if not cwd:
        tool_paths = meta.get("_tool_paths") or ()
        if tool_paths:
            counts = collections.Counter(
                m
                for p in tool_paths
                if sanitize._text(p) and Path(os.path.normpath(p)).is_absolute()
                for m in (_match_project(p, cfg["projects"]),)
                if m is not None
            )
            if len(counts) == 1:
                cwd = next(iter(counts))
            elif len(counts) > 1:
                top2 = counts.most_common(2)
                if top2[0][1] > top2[1][1]:
                    cwd = top2[0][0]
    path = Path(os.path.normpath(cwd)) if cwd else None
    # 转录中的路径只用于比对，不能据此打开任意本机目录。
    if path and path.is_absolute():
        for directory, alias in sorted(cfg['projects'].items(), key=lambda kv: -len(kv[0])):
            if sanitize.path_is_relative_to(path, directory):
                return '项目', alias + '-' + sanitize.digest("alias", alias)
    remote = _git_project(meta.get('remote'))
    if remote:
        return '项目', 'git-' + sanitize.digest('origin', remote)
    if cwd:
        return '待确认项目', 'case-' + sanitize.digest(cfg['device'], cfg['side'], sanitize.lexical_path_key(path))
    return '独立对话', 'unassigned'


def _item(cfg, meta, client, key):
    bucket, project_id = project(meta, cfg)
    stamp = meta.get('stamp', '')
    source_files = list(
        dict.fromkeys(
            x for x in (meta.get('_files') or ([meta['file']] if meta.get('file') else ())) if x
        )
    )
    cwd_candidates = list(
        dict.fromkeys(
            x
            for x in (
                meta.get('_project_root'),
                meta.get('cwd'),
                *meta.get('_directories', ()),
                *(meta.get('_tool_paths') or ()),
            )
            if sanitize._text(x) and not str(x).startswith("legacy:")
        )
    )
    row = {'kind': bucket, 'project': project_id, 'device': cfg['device'], 'side': cfg['side'],
            '_sources': list(dict.fromkeys(x for x in (
                *source_files, meta.get('_project_root'), meta.get('cwd'), *meta.get('_directories', ()),
                *meta.get('_source_directories', ()), *meta.get('_tool_sources', ()),
                *(meta.get('_tool_paths') or ())) if x)),
            '_cwd_candidates': cwd_candidates,
            'client': client, 'stamp': stamp, 'month': stamp[:7] or '未知时间', 'key': key}
    if len(source_files) > 1:
        row['_source_files'] = source_files
    return row


def session_doc(cfg, meta, client, events, fallback, *, extra_ids=()):
    sid = meta.get('sid', '')
    identity = sid or fallback
    key = sanitize.digest('session', client, identity, meta.get('child', ''))
    row = _item(cfg, meta, client, key)
    redact_ids = [sid, meta.get("parent"), fallback, *extra_ids]
    who = "子代理会话" if meta.get('subagent') else "会话"
    body = [f"# {client} {who} {key}", f"\n项目 `{row['project']}`　设备 `{cfg['device']}`　环境 `{cfg['side']}`"]
    if meta.get("parent"):
        body.append("父会话 `" + sanitize.digest('session', client, meta['parent'], '') + "`")
    for typ, text, stamp, branch in events:
        label = {"user": "用户", "assistant": "助手", "text": "助手", "receipt": "子代理回执",
                 "agent_input": "子代理输入", "tool": "执行摘要"}[typ]
        time_label = stamp or row['stamp'] or '时间未知'
        body.extend(("", f"## {time_label}　{label}", ""))
        if branch:
            clean_branch = re.sub(
                r"[`\r\n\u2028\u2029\x85\x00-\x1f\x7f-\x9f]+",
                " ",
                sanitize.redact(branch, redact_ids),
            ).strip()[:160]
            if clean_branch:
                body.extend((f"分支 `{clean_branch}`", ""))
        body.append(sanitize.escape_turn_text(sanitize.redact(text, redact_ids)))
    if not events:
        raise ValueError('empty_session')
    return row, '\n'.join(body) + '\n'


def _sql_seen(meta, cfg, sessions):
    """缓存按会话分组的发言摘要和次数，不写出数据库标识、工作目录或原文。"""
    counts = collections.Counter(
        sanitize.digest(role, text) for group in sessions.values() for role, text, _, _ in group
        if role in ("user", "assistant", "receipt"))
    # 同一条正常消息的回显仍按次数扣减。没有对应可见原文的回显不能再由数据库补回。
    suppressed = sorted(set(meta.get("_echoes", ())).difference(counts))
    return {"id": sanitize.digest("codex", meta["sid"]), "scope": list(project(meta, cfg)) if sessions else None,
            "counts": dict(counts), "suppressed": suppressed}


def _sql_merge(seen, record):
    if not record:
        return
    key = record["id"]
    if key not in seen:
        seen[key] = {**record, "counts": collections.Counter(record["counts"]),
                     "suppressed": set(record.get("suppressed", ()))}
    elif seen[key] is not None:
        if seen[key]["scope"] != record["scope"]:
            # 同一标识存在多个项目归属时不把数据库中无路径的消息归入任意一方。
            seen[key] = None
        else:
            # 主目录与归档目录可能含同一文件的多个快照，按最多出现次数计。
            seen[key]["counts"] |= collections.Counter(record["counts"])
            seen[key]["suppressed"].update(record.get("suppressed", ()))


def _restricted_sql(cfg):
    """被排除的转录可能在数据库另有一份。不可打开禁读转录来求会话标识。"""
    if cfg.get("_unmapped_exclusion"):
        return True
    eff_excl = sanitize.effective_exclusions(cfg)
    if not eff_excl:
        return False
    global_sources = [p.absolute() for client, p in roots() if client == "codex"]
    local_sources = [Path(p) / ".codex" for p in cfg["projects"]]
    local_sessions = [src / sub for src in local_sources for sub in ("sessions", "archived_sessions")]
    # 排除整个课题时仍允许保留无课题信息的独立会话，并单列归属未核实的数量。
    for rule in eff_excl:
        if sanitize.has_glob_magic(rule):
            if any(sanitize.glob_overlaps_tree(rule, src) for src in (*global_sources, *local_sessions)):
                return True
        elif (any(sanitize.is_excluded_path(src, (rule,)) for src in global_sources)
              or any(sanitize.is_excluded_path(rule, (str(src),)) for src in (*global_sources, *local_sessions))
              or any(Path(rule) == src for src in local_sources)):
            return True
    return False


def _sql_directory(*records):
    """先核对同一行的全部目录证据。不同消息之间允许切换目录。"""
    paths = {}
    for row in records:
        for path in _event_directories(row):
            if path is None or path == "":
                continue
            if not isinstance(path, str) or not path.strip() or "\x00" in path:
                raise ValueError("invalid_directory")
            paths.setdefault(os.path.normcase(os.path.normpath(path)), path)
    if len(paths) > 1:
        # _sql_group 在遍历结束后才会交付，抛出异常可以拦住同会话已读的行。
        raise ValueError("project_mismatch")
    return next(iter(paths.values()), "")


def _sql_origin_valid(value, expected):
    """列、消息及其元数据的角色必须相容。正文完整也不能免除来源核对。"""
    allowed = ("user", "human", "user_explicit") if expected == "user" else ("assistant", "model")
    pending = [*card_events.carriers(value), _mapping(value.get("_echo_columns"))]
    while pending:
        origin = pending.pop()
        if (not isinstance(origin, dict) or _hidden(origin) or card_events.subagent(origin)
                or any(origin.get(k) is not None and sanitize._text(origin[k]).casefold() not in allowed
                       and not (expected == "user" and k == "source" and sanitize._text(origin[k]).casefold() == "cli")
                       for k in ("source", "author", "role", "sender"))
                or any(k in origin for k in ("tool_result", "toolResult", "functionCall", "tool_calls"))
                or (expected != "user" and any(origin.get(k) for k in card_events.UserEchoes._attachments))):
            return False
        if "provenance" in origin:
            provenance = _mapping(origin["provenance"])
            if provenance.get("type") != expected:
                return False
            pending.append(provenance)
        pending.extend(origin[k] for k in ("metadata", "internal_chat_message_metadata_passthrough") if k in origin)
    return True


def _sql_message_fields(value, default_role=None):
    """仅按已知表或原生消息类型补足 NULL。不同来源或多个候选正文不作推断。"""
    tag = value.get("type")
    payload = _mapping(value.get("payload"))
    nested = _mapping(value.get("message"))
    if tag == "event_msg":
        role = {"user_message":"user", "agent_message":"assistant"}.get(sanitize._text(payload.get("type")))
    elif tag == "response_item":
        if payload.get("type") in ("function_call", "custom_tool_call", "function_call_output", "custom_tool_call_output"):
            return default_role is None
        role = payload.get("role")
    else:
        role = value.get("role")
        if role is None:
            role = value.get("sender") or nested.get("role") or default_role
    if role in ("user", "human"):
        expected = "user"
    elif role in ("assistant", "model"):
        expected = "assistant"
    else:
        return False
    if (default_role and expected != default_role) or not _sql_origin_valid(value, expected):
        return False
    if tag in ("response_item", "event_msg"):
        return True
    value["role"] = role
    if nested:
        # 显式内层消息仍由正文读取器按角色与可见性解释。
        return nested.get("role") in ("user", "human", "assistant", "model")
    if value.get("content") is None:
        if "parts" in value:
            value["content"] = value["parts"]
            return True
        fields = ("prompt", "text", "message", "body") if expected == "user" else ("text", "message", "body")
        texts = [value[k] for k in fields if value.get(k) is not None]
        if not texts or any(not sanitize._text(t).strip() or t != texts[0] for t in texts):
            return False
        value["content"] = texts[0]
    return True


_SQL_ROLES = {"userMessage": "user", "agentMessage": "assistant", "user": "user", "human": "user",
              "user_message": "user", "usermessage": "user", "user_input": "user",
              "assistant": "assistant", "model": "assistant", "agent_message": "assistant"}


_SQL_ROLES_CF = {k.casefold(): v for k, v in _SQL_ROLES.items()}


_SQL_VISIBLE_CF = frozenset({*_SQL_ROLES_CF, "message", "response_item", "event_msg"})


def _sql_role_for(tag) -> str | None:
    return _SQL_ROLES_CF.get(tag.casefold()) if isinstance(tag, str) and tag else None


def _sql_is_visible_tag(tag) -> bool:
    return isinstance(tag, str) and tag.casefold() in _SQL_VISIBLE_CF


def _sql_rows(
    con,
    table,
    keys,
    sid_col,
    order,
    sid,
    issues,
    *,
    echoes=None,
    logical_sid=None,
    is_oversize=False,
    journal_path: Path | None = None,
):
    q = core.quote_sqlite_ident
    fields = ",".join(map(card_events.UserEchoes.sql_column, keys))
    where = f" WHERE {q(sid_col)} COLLATE BINARY=?" if sid_col else ""
    query = f"SELECT {fields} FROM {q(table)}{where} ORDER BY {order}"
    echoes = echoes or card_events.UserEchoes()
    eff_logical_sid = logical_sid or sid

    def visible_row(value, kind, parsed, has_json, directory):
        if _hidden(value) or card_events.sidechain(value):
            echoes.mask_sql(kind or value.get("role"))
            return None
        if kind and not _sql_is_visible_tag(kind):
            return None
        if has_json:
            if not isinstance(parsed, dict):
                echoes.mask_sql(kind)
                issues.append("invalid_sqlite_message")
                return None
            if _hidden(parsed) or card_events.sidechain(parsed):
                echoes.mask_sql(kind or parsed.get("type") or parsed.get("role"))
                return None
            echoes.bind_sql_origin(parsed, value)
            if value.get("sender") is not None:
                parsed["_echo_columns"]["sender"] = value["sender"]
            for key in echoes.sql_fields:
                if key not in ("role", "source", "author") or value.get(key) is None:
                    value.pop(key, None)
            value.update(parsed)
        if value.get("type") is None:
            value["type"] = kind
        tag = value["type"]
        if tag and not _sql_is_visible_tag(tag):
            echoes.mask_sql(kind)
            return None
        expected = "user" if table in ("user_prompts", "prompts") else _sql_role_for(kind)
        typed = _sql_role_for(tag)
        if (expected and typed and expected != typed) or not _sql_message_fields(value, expected or typed):
            echoes.mask_sql(kind or tag or value.get("role"))
            return None
        if directory:
            value["cwd"] = directory
        try:
            declared = card_events.declared_session_id(value)
        except ValueError:
            issues.append("mixed_session")
            return None
        if sid and declared and declared not in (sid, eff_logical_sid):
            issues.append("mixed_session")
            return None
        if eff_logical_sid and eff_logical_sid != sid:
            value = card_events.rewrite_session_aliases(value, (sid,), eff_logical_sid)
        return value

    cursor = con.execute(query, (sid,) if sid_col else ())
    while True:
        batch = cursor.fetchmany(256) if is_oversize else cursor.fetchall()
        if not batch:
            break
        if is_oversize and journal_path is not None:
            core._check_sqlite_journal(journal_path, allow_zero_nlink=False)
        for row in batch:
            value = dict(zip(keys, row))
            kind = value.get("item_type")
            parsed = {}
            has_json = "item_json" in value
            if has_json:
                try:
                    parsed = json.loads(value.pop("item_json"))
                except (ValueError, TypeError, RecursionError):
                    parsed = None
            directory = _sql_directory(value, _mapping(parsed))
            visible = visible_row(value, kind, parsed, has_json, directory)
            if visible is not None:
                yield visible
            elif directory:
                # 仅传递被过滤行的目录，供会话排除与交付复查，不用于项目归属。
                yield {"hidden": True, "cwd": directory}


def _sql_group(rows, sid, db, cfg, issues, reference, *, echoes=None, thread_hint: dict | None = None):
    counts = collections.Counter(reference["counts"]) if reference else collections.Counter()
    suppressed = set(reference.get("suppressed", ())) if reference else set()
    meta = {"sid": sid, "file": str(db)}
    missing = bool(reference and "_previous_scope" in reference)
    if not missing and thread_hint:
        for hkey in ("cwd", "branch", "remote"):
            hval = sanitize._text(thread_hint.get(hkey)).strip()
            if hval:
                meta.setdefault(hkey, hval)
                if hkey == "cwd":
                    meta.setdefault("_directories", {})[os.path.normpath(hval)] = None
        if thread_hint.get("subagent"):
            meta["subagent"] = True
    data, size, day = {}, 0, ""
    if missing:
        cfg.setdefault("_missing_sql_sessions", set()).add(sanitize.digest("session", "codex", sid, ""))
    origin = None
    eff_excl = sanitize.effective_exclusions(cfg)

    def visible_rows():
        for row in rows:
            if _hidden(row):
                paths = _event_directories(row)
                if _denied_cwd(paths, eff_excl):
                    meta["_denied"] = True
                meta.setdefault("_source_directories", {}).update(dict.fromkeys(p for p in paths if sanitize._text(p)))
                continue
            yield row

    for event in parse(visible_rows(), meta, issues, exclusions=eff_excl, echoes=echoes, with_origin=missing):
        day = event[2][:10] or day or meta.get("stamp", "")[:10]
        signature = sanitize.digest(*event[:2])
        if signature in suppressed:
            continue
        if counts[signature] > 0:
            counts[signature] -= 1
            continue
        if missing:
            # 被去重的旧行即使带有目录，也不能作为新增发言的归属依据。
            current = event[4]
            event = event[:4]
            if origin is None:
                origin = current
            elif current != origin and project(current, cfg) != project(origin, cfg):
                raise ValueError("project_mismatch")
        size += len(event[1].encode("utf8")) + 128
        if size > sanitize.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        data.setdefault(day, []).append(event)
    if not data or meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
        return
    if missing:
        for key in ("cwd", "remote", "_directories", "_tool_paths", "_tool_sources"):
            meta.pop(key, None)
        meta.update(origin)
    scope = reference.get("scope") if reference else None
    if scope and meta.get("cwd") and list(project(meta, cfg)) != scope:
        issues.append("sqlite_project_mismatch")
        return
    if eff_excl and not scope and not meta.get("cwd"):
        issues.append("sql_project_unconfirmed")
    for day, events in data.items():
        item, doc = session_doc(cfg, {**meta, "stamp": events[0][2] or day}, "codex", events, sid)
        if scope:
            previous = item["project"]
            item["kind"], item["project"] = scope
            sanitize.label(item["project"])
            doc = doc.replace(f"项目 `{previous}`", f"项目 `{item['project']}`", 1)
        # 数据库可能只有可见消息，没有分支和工具摘要。即使本次找不到原转录，
        # 也不得用数据库记录替换历史库中已有的完整转录。
        item["key"] = "sql-" + item["key"]
        if day:
            item["key"] = day + "-" + item["key"]
        if missing and item["kind"] == "独立对话":
            kind, name = reference["_previous_scope"]
            if kind != item["kind"]:
                # 缺源后仅用旧路径与摘要判断是否已交付过同一补录，不向旧项目追加。
                prior = store.make_path({**item, "kind": kind, "project": name})
                previous = reference["_previous_docs"].get(prior)
                if previous is not None:
                    original = doc.replace("项目 `unassigned`", f"项目 `{name}`", 1)
                    if store.fingerprint(original.encode("utf8")) != previous.get("sha256"):
                        issues.append("sqlite_project_mismatch")
                    continue
        yield item, doc


def _classify_external_sqlite_issue(error: Exception) -> str:
    if reason := _space_failure(error):
        raise store.StorageBudgetError(reason) from error
    if isinstance(error, sqlite3.OperationalError) and store._classify_sqlite_error(error) == "index_busy":
        return "sqlite_busy"
    code = str(error)
    if "超出体积上限" in code:
        return "sqlite_oversize"
    if "身份变化" in code:
        return "sqlite_source_changed"
    if "回滚日志" in code:
        return "sqlite_pending_journal"
    if code in {"sqlite_source_changed", "sqlite_oversize", "sqlite_pending_journal", "sqlite_invalid_wal",
                "sqlite_integrity", "sqlite_preview_requires_snapshot", "sqlite_busy"}:
        return code
    return "unreadable_sqlite"


def _opencode_is_archived(raw) -> bool:
    if raw is None or raw is False or raw == 0:
        return False
    if isinstance(raw, str):
        s = raw.strip()
        return bool(s) and s != "0"
    return bool(raw)


def _opencode_flag_true(raw) -> bool:
    if raw is None or raw is False or raw == 0:
        return False
    if isinstance(raw, str):
        return raw.strip().casefold() not in ("", "0", "false", "no", "off")
    return bool(raw)


def _opencode_parse_json_dict(raw, issues=None) -> dict | None:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            if issues is not None:
                issues.append("invalid_sqlite_message")
            return None
    if not isinstance(raw, str):
        if issues is not None:
            issues.append("invalid_sqlite_message")
        return None
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, RecursionError):
        parsed = None
    if not isinstance(parsed, dict):
        if issues is not None:
            issues.append("invalid_sqlite_message")
        return None
    return parsed


def _opencode_visible_part(prec: dict, issues) -> tuple[str, dict] | None:
    """按分段列和载荷的可见性标记筛选正文与工具调用。"""
    if (
        card_events.opencode_hidden({"type": prec.get("type")})
        or _opencode_flag_true(prec.get("synthetic"))
        or _opencode_flag_true(prec.get("ignored"))
        or _opencode_flag_true(prec.get("hidden"))
        or _opencode_flag_true(prec.get("isSidechain"))
        or _opencode_flag_true(prec.get("is_sidechain"))
    ):
        return None
    pdata = _opencode_parse_json_dict(prec.get("data"), issues)
    ptype = (sanitize._text((pdata or {}).get("type")).strip() or sanitize._text(prec.get("type")).strip()).casefold()
    is_text = ptype in ("text", "input_text", "output_text")
    if pdata is None:
        # 载荷损坏且列中没有分段类型时，无法确认正文完整性。
        return ("unresolved", {}) if is_text or not ptype else None
    is_tool = ptype in ("tool", "tool-invocation", "tool_call", "tool_use")
    if ptype and not is_tool and not is_text:
        return None
    merged = pdata if "type" in pdata else {"type": ptype, **pdata}
    if card_events.opencode_hidden(merged, allow_tool_role=is_tool):
        return None
    if not ptype or (is_text and not isinstance(pdata.get("text"), str)):
        return "unresolved", {}
    return ("tool" if is_tool else "text"), pdata


def _opencode_inline_blocks(mdata, issues=None):
    """无独立分段时，内联分段统一复用 _opencode_visible_part 的可见性与工具名提取规则。"""
    if card_events.opencode_hidden(mdata):
        return
    if "text" not in mdata and "content" not in mdata:
        return
    text = mdata.get("text")
    raw = mdata.get("content") if text is None else text
    if isinstance(raw, str):
        yield "text", raw
    elif text is not None or not isinstance(raw, list):
        yield "unresolved", ""
    else:
        for item in raw:
            if isinstance(item, str):
                yield "text", item
                continue
            if not isinstance(item, dict):
                yield "unresolved", ""
                continue
            if card_events.opencode_hidden(item, allow_tool_role=True):
                continue
            ptype = sanitize._text(item.get("type")).strip().casefold()
            prec = {"data": item, "type": ptype or ("text" if "text" in item else "")}
            visible = _opencode_visible_part(prec, issues)
            if visible is None:
                continue
            vkind, pdata = visible
            if vkind == "unresolved":
                yield "unresolved", ""
            elif vkind == "tool":
                yield "tool", card_events.opencode_tool_name(pdata) or "工具"
            else:
                yield "text", pdata.get("text", "")


def _opencode_has_text(parts, mdata=None) -> bool:
    if not parts and mdata:
        return any(kind == "unresolved" or (kind == "text" and sanitize.clean(body))
                   for kind, body in _opencode_inline_blocks(mdata))
    for prec in parts:
        visible = _opencode_visible_part(prec, None)
        if visible and (visible[0] == "unresolved" or (visible[0] == "text" and sanitize.clean(visible[1]["text"]))):
            return True
    return False


def _opencode_extract_session_events(con, sid, msg_cols, part_cols, sess_stamp, issues, *, meta=None, exclusions=()):
    """按 time_created ASC, seq ASC 与 ordinal ASC 提取单条 OpenCode 会话的可见事件。"""
    q = core.quote_sqlite_ident
    msg_want = [
        c
        for c in (
            "id", "role", "type", "seq", "synthetic", "ignored", "hidden",
            "isSidechain", "is_sidechain", "time_created", "time_updated", "data",
        )
        if c in msg_cols
    ]
    msg_order_parts = []
    if "time_created" in msg_cols:
        msg_order_parts.append(f"COALESCE({q('time_created')}, 0) ASC")
    if "seq" in msg_cols:
        msg_order_parts.append(f"COALESCE({q('seq')}, 0) ASC")
    msg_order_parts.append("rowid ASC")
    msg_sql = (
        f"SELECT {','.join(q(c) for c in msg_want)} FROM {q('session_message')} "
        f"WHERE {q('session_id')} COLLATE BINARY=? ORDER BY {', '.join(msg_order_parts)}"
    )
    msg_rows = con.execute(msg_sql, (sid,)).fetchall()

    part_want = [
        c
        for c in (
            "message_id",
            "seq",
            "ordinal",
            "type",
            "synthetic",
            "ignored",
            "hidden",
            "isSidechain",
            "is_sidechain",
            "call_id",
            "time_created",
            "time_updated",
            "data",
        )
        if c in part_cols
    ]
    part_order_parts = []
    if "ordinal" in part_cols:
        part_order_parts.append(f"COALESCE({q('ordinal')}, 0) ASC")
    if "seq" in part_cols:
        part_order_parts.append(f"COALESCE({q('seq')}, 0) ASC")
    if "time_created" in part_cols:
        part_order_parts.append(f"COALESCE({q('time_created')}, 0) ASC")
    part_order_parts.append("rowid ASC")
    part_sql = (
        f"SELECT {','.join(q(c) for c in part_want)} FROM {q('session_part')} "
        f"WHERE {q('session_id')} COLLATE BINARY=? ORDER BY {', '.join(part_order_parts)}"
    )
    parts_by_msg: dict[str, list[dict]] = {}
    for prow in con.execute(part_sql, (sid,)):
        prec = dict(zip(part_want, prow))
        mid = sanitize._text(prec.get("message_id"))
        parts_by_msg.setdefault(mid, []).append(prec)

    events = []
    unresolved_text = False
    carry_role = ""
    carry_open_tags: list[str] = []
    for mrow in msg_rows:
        mrec = dict(zip(msg_want, mrow))
        mid = sanitize._text(mrec.get("id"))
        # 隐藏消息也能证明分段归属，须先匹配，再按可见性筛选消息。
        msg_parts = parts_by_msg.pop(mid, ()) if mid else ()
        mdata = _opencode_parse_json_dict(mrec.get("data"), issues)
        invalid_data = mdata is None
        if mdata is None:
            mdata = {}
        mpath = _mapping(mdata.get("path"))
        raw_msg_dirs = (
            _normalize_dir_field(mpath.get("cwd")),
            _normalize_dir_field(mpath.get("root")),
            *_event_directories(mdata),
        )
        if any(isinstance(d, str) and "\x00" in d for d in raw_msg_dirs):
            raise ValueError("invalid_directory")
        clean_msg_dirs = [
            d.strip()
            for d in raw_msg_dirs
            if isinstance(d, str) and d.strip() and d.strip() not in ("/", "\\")
        ]
        if clean_msg_dirs:
            if _denied_cwd(clean_msg_dirs, exclusions):
                if isinstance(meta, dict):
                    meta["_denied"] = True
                return []
            if isinstance(meta, dict):
                dir_map = meta.setdefault("_directories", {})
                for d_item in clean_msg_dirs:
                    norm_d = os.path.normpath(d_item)
                    dir_map[norm_d] = None
                    if Path(norm_d).is_absolute():
                        meta.setdefault("cwd", d_item)
        if (
            card_events.opencode_hidden({"type": mrec.get("type"), "role": mrec.get("role")})
            or _opencode_flag_true(mrec.get("synthetic"))
            or _opencode_flag_true(mrec.get("ignored"))
            or _opencode_flag_true(mrec.get("hidden"))
            or _opencode_flag_true(mrec.get("isSidechain"))
            or _opencode_flag_true(mrec.get("is_sidechain"))
        ):
            continue
        if card_events.opencode_hidden(mdata) or mdata.get("summary") is True:
            continue
        col_role = sanitize._text(mrec.get("role")).strip().casefold()
        raw_role = col_role or sanitize._text(mdata.get("role") or mrec.get("type") or mdata.get("type")).strip().casefold()
        role = {"human": "user", "model": "assistant", "agent": "assistant"}.get(raw_role, raw_role)
        if role in ("", "message") or (invalid_data and role in ("user", "assistant")):
            # 先完成其余消息的目录排除检查。没有可见正文的无效消息不阻止保留同一会话有效消息。
            carry_role = ""
            carry_open_tags = []
            unresolved_text = unresolved_text or _opencode_has_text(msg_parts, mdata)
            continue
        if role not in ("user", "assistant"):
            continue
        if role != carry_role:
            carry_role = role
            carry_open_tags = []
        mtime_obj = _mapping(mdata.get("time"))
        msg_stamp = sanitize._time(
            mrec.get("time_created")
            or mtime_obj.get("created")
            or mrec.get("time_updated")
            or sess_stamp
        ) or sess_stamp

        emitted: list[tuple[str, str, str, str]] = []
        if msg_parts:
            for prec in msg_parts:
                visible = _opencode_visible_part(prec, issues)
                if visible is None:
                    continue
                kind, pdata = visible
                if kind == "unresolved":
                    unresolved_text = True
                    continue
                ptime_obj = _mapping(pdata.get("time"))
                part_stamp = sanitize._time(
                    prec.get("time_created")
                    or ptime_obj.get("start")
                    or ptime_obj.get("created")
                    or prec.get("time_updated")
                ) or msg_stamp
                if kind == "text":
                    cleaned_raw, carry_open_tags = sanitize.clean_stateful(pdata["text"], carry_open_tags, issues)
                    cleaned = sanitize.safe_message(cleaned_raw, issues)
                    if not cleaned:
                        continue
                    if emitted and emitted[-1][0] == role:
                        prev_role, prev_body, prev_stamp, prev_branch = emitted[-1]
                        emitted[-1] = (prev_role, prev_body + "\n" + cleaned, prev_stamp, prev_branch)
                    else:
                        emitted.append((role, cleaned, part_stamp, ""))
                else:
                    carry_open_tags = []
                    tname = card_events.opencode_tool_name(pdata)
                    clean_tool = sanitize.safe_message(sanitize.clean(tname, issues), issues) if tname else ""
                    tool_label = clean_tool if re.fullmatch(r"[\w.-]{1,100}", clean_tool) else "工具"
                    emitted.append(("tool", "调用工具: " + tool_label, part_stamp, ""))
        else:
            for btype, btext in _opencode_inline_blocks(mdata, issues):
                if btype == "unresolved":
                    unresolved_text = True
                    continue
                if btype == "tool":
                    carry_open_tags = []
                    cleaned = sanitize.safe_message(sanitize.clean(btext, issues), issues)
                    tool_label = cleaned if re.fullmatch(r"[\w.-]{1,100}", cleaned) else "工具"
                    emitted.append(("tool", "调用工具: " + tool_label if cleaned else "工具返回结果", msg_stamp, ""))
                else:
                    cleaned_raw, carry_open_tags = sanitize.clean_stateful(btext, carry_open_tags, issues)
                    cleaned = sanitize.safe_message(cleaned_raw, issues)
                    if cleaned:
                        if emitted and emitted[-1][0] == role:
                            prev_role, prev_body, prev_stamp, prev_branch = emitted[-1]
                            emitted[-1] = (prev_role, prev_body + "\n" + cleaned, prev_stamp, prev_branch)
                        else:
                            emitted.append((role, cleaned, msg_stamp, ""))
        events.extend(emitted)
    if unresolved_text:
        raise ValueError("unresolved_message")
    if any(_opencode_has_text(group) for group in parts_by_msg.values()):
        raise ValueError("orphan_text_part")
    return events


def _space_failure(exc: Exception) -> str | None:
    if isinstance(exc, store.StorageBudgetError):
        return exc.reason
    if isinstance(exc, OSError) and (exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112)):
        return "insufficient_disk_space"
    return None


def _overlap(a, b):
    a, b = sanitize.policy_path(a), sanitize.policy_path(b)
    return sanitize.path_is_relative_to(a, b) or sanitize.path_is_relative_to(b, a)


def _receipt_facts(doc: dict) -> list[str]:
    """分列原始、解析及客户端确认的参数。旧回执的默认批准缺少明确裁定依据。"""
    explicit = doc.get("review_decision_explicit")
    if explicit is None:
        body = sanitize._text(doc.get("final_text") or doc.get("summary"))
        parsed_verdict = core.parse_terminal_verdict(body)
        expected_tok = sanitize._text(doc.get("review_decision_token")).strip().upper()
        explicit = bool(parsed_verdict and (not expected_tok or parsed_verdict == expected_tok))
    approved = (
        explicit is True and doc.get("review_decision_token") == "APPROVE"
        and not doc.get("error_code") and not doc.get("scope_violation") and not doc.get("timed_out")
        and all(type(rc) is int and rc == 0 for rc in
                (doc.get("exit_code"), doc.get("process_exit_code", 0)))
        and (doc.get("verify_exit_code") is None
             or type(doc["verify_exit_code"]) is int and doc["verify_exit_code"] == 0)
        and doc.get("rollback_status") in (None, "not_required")
        and doc.get("cleanup_status") not in ("failed", "missing_conversation_id", "missing_session_id", "pending")
    )
    facts = []
    if doc.get("timed_out") is True:
        facts.append("任务超时")
    if doc.get("scope_violation") is True:
        facts.append("写入越界")
    for label, key in (
        ("目标", "target"), ("预设", "preset"), ("结论", "verdict"),
        ("审查意见", "review_decision_token"), ("错误", "error_code"), ("清理状态", "cleanup_status"),
        ("回滚状态", "rollback_status"),
        ("请求模型", "requested_model"), ("请求挡位", "requested_effort"),
        ("解析模型" if "requested_model" in doc else "请求模型", "actual_model"),
        ("解析挡位", "effort"), ("确认模型", "confirmed_model"), ("确认挡位", "confirmed_effort"),
    ):
        value = sanitize._text(doc.get(key)).strip()
        if not value:
            continue
        if key == "review_decision_token" and value == "APPROVE" and explicit is not True:
            continue
        if key == "verdict" and value == "review_approved" and not approved:
            value = "review_unresolved"
        if key == "verdict" and value in ("accepted_verified", "accepted_pending_review"):
            verify_rc = doc.get("verify_exit_code")
            verified = value == "accepted_verified" and type(verify_rc) is int and verify_rc == 0
            value = "verified_pending_review" if verified else "pending_review"
        facts.append(f"{label} `{value}`")
    for label, key in (("进程退出码", "process_exit_code"), ("自检退出码", "verify_exit_code")):
        if type(doc.get(key)) is int:
            facts.append(f"{label} `{doc[key]}`")
    return facts


def _project_docs(root, cfg, issues, *, small=False):
    eff_excl = sanitize.effective_exclusions(cfg)
    if private_session_tree(root) or sanitize.is_excluded_path(root, eff_excl):
        return
    try:
        root = sanitize.safe_path(root)
        is_dir = core.win_fs_path(root).is_dir()
    except (OSError, ValueError):
        issues.append("unreadable_directory")
        return
    if not is_dir:
        issues.append("project_unavailable")
        return
    sources = [root / '.cae/project_anchors.md', root / 'project_anchors.md']
    receipt_dirs = [root / '.agents/subagent_receipts', root / 'state/receipts']
    local = None
    if not small:
        sources.extend(_walk(root / 'handoff', cfg, issues))
        local = core.local_state_receipt_dir(root)
        if local is not None and local not in receipt_dirs:
            receipt_dirs.insert(0, local)
        for directory in receipt_dirs:
            # 同一基名先检查备用终态文件。不可读的终态必须报告，并继续尝试原文件。
            sources.extend(sorted(_walk(directory, cfg, issues),
                                  key=lambda p: not p.name.lower().endswith(".final.json")))
    terminal = set()
    for p in sources:
        if sanitize.is_excluded_path(p, eff_excl):
            continue
        is_receipt = any(p.is_relative_to(d) for d in receipt_dirs)
        logical_path = p
        if is_receipt:
            if p.suffix.lower() != '.json' or p.name.lower().endswith(".running.json"):
                continue
            if p.name.lower().endswith(".final.json"):
                logical_path = p.with_suffix("").with_suffix(".json")
            if logical_path in terminal:
                continue
        elif p.suffix.lower() not in ('.md', '.txt', '.json', '.csv', '.diff', '.patch'):
            continue
        try:
            if not core.win_fs_path(sanitize.safe_path(p)).is_file():
                continue
            identifier = ''
            text = store.read_bytes(p, core.CODEX_META_MAX_LINE_BYTES).decode('utf-8-sig')
            if is_receipt:
                doc = json.loads(text)
                if isinstance(doc, dict) and sanitize._text(doc.get("status")).casefold() in ("running", "started"):
                    continue
                if not isinstance(doc, dict) or not isinstance(doc.get('summary'), str):
                    issues.append('unrecognized_receipt')
                    continue
                identifier = sanitize._text(doc.get("receipt_id"))
                code = doc.get("exit_code")
                meta_bits = _receipt_facts(doc)
                detail_body = doc["summary"]
                inline_final = doc.get("final_text")
                if isinstance(inline_final, str):
                    clean_final = inline_final.strip()
                    if clean_final and clean_final != detail_body.strip() and len(clean_final) > len(detail_body):
                        detail_body = detail_body + "\n\n### 完整回复摘录\n\n" + clean_final[:16384]
                meta_header = ("\n\n" + "　".join(meta_bits)) if meta_bits else ""
                text = (
                    "## 子代理回执"
                    + meta_header
                    + "\n\n"
                    + detail_body
                    + "\n\n退出码 "
                    + (str(code) if type(code) == int else "未知")
                )
                stamp = sanitize._time(doc.get("timestamp") or doc.get("started_at_utc") or doc.get("finished_at_utc"))
            else:
                if p.suffix.lower() == '.json':
                    text = json.dumps(sanitize.scrub(json.loads(text)), ensure_ascii=False, indent=2)
                stamp = ''
            section = '回执' if is_receipt else '交接'
            if local is not None and logical_path.is_relative_to(local):
                key = sanitize.digest(section, "local-state", local.name, str(logical_path.relative_to(local)))
            else:
                key = sanitize.digest(section, str(logical_path.relative_to(root)))
            item = _item(cfg, {"cwd": str(root), "stamp": stamp, "file": str(p)}, section, key)
            body = f"# {section} {key}\n\n{text}\n"
            # JSON 的键和值已逐项脱敏。对序列化结果再替换整段键值会破坏对象结构。
            yield item, body if not is_receipt and p.suffix.lower() == ".json" else sanitize.redact(body, [identifier])
            if is_receipt:
                terminal.add(logical_path)
        except _SAFE_FAILURES:
            issues.append("unreadable_project_document")

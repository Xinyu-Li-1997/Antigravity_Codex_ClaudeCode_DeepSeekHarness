# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""私人历史库。只处理登记的材料来源，不复制客户端目录、凭据或原始工具输出。"""
from __future__ import annotations

import collections
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True

try:
    from runtime.history import history_store as store, transcript_events as card_events
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import history_store as store  # type: ignore[no-redef]
    import transcript_events as card_events  # type: ignore[no-redef]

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


def _text(value):
    return value if isinstance(value, str) else ""


def _time(value):
    try:
        if isinstance(value, (float, int)) and not isinstance(value, bool):
            stamp = dt.datetime.fromtimestamp(value / 1000 if value > 10**11 else value, dt.timezone.utc)
        else:
            stamp = dt.datetime.fromisoformat(_text(value))
        return stamp.isoformat()
    except (OSError, ValueError, OverflowError):
        return ""


def _safe_message(text, issues):
    """保留可核实的正文。私钥和示例中残缺的分隔符都不作为正文导出。"""
    if "PRIVATE KEY-----" not in text and "\x00" not in text:
        return text
    stripped = store.PRIVATE_KEY_RE.sub("[REDACTED]", text)
    if re.search(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", stripped, re.I):
        # 未闭合的密钥可能跨越多轮，后续内容也不能放行。
        raise ValueError("unsafe_text")
    issues.append("masked_message")
    if "\x00" in stripped or re.search(r"-----END [A-Z0-9 ]*PRIVATE KEY-----", stripped, re.I):
        return "[REDACTED]"
    return "\n".join("[REDACTED]" if "PRIVATE KEY-----" in line else line
                     for line in stripped.split("\n"))


_HOST_BLOCK = re.compile(
    r"<(think|thinking|analysis|reasoning|ide_opened_file|ide_selection|ide_diagnostics|"
    r"local-command-(?:stdout|stderr|caveat)|system-reminder|task-notification|"
    r"codex_internal_context|turn_aborted|developer_instructions|ADDITIONAL_METADATA|"
    r"USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|environment_context)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)
_METADATA = re.compile(r"(?i)<(?:system_message|environment_context|user_settings_change|additional_metadata)>")


def _clean(text, issues=None):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.lstrip().startswith(("# AGENTS.md instructions", "<!-- user-guard:managed:start -->")):
        return ""
    envelope = text.lstrip().startswith("<USER_REQUEST>") and "</USER_REQUEST>" in text
    if envelope:
        text = text.split("<USER_REQUEST>", 1)[1].rsplit("</USER_REQUEST>", 1)[0]
    def strip_host(m):
        if not re.search(r"</" + re.escape(m[1]) + r"\s*>\Z", m[0], re.I) and issues is not None:
            issues.append("masked_message")
        return ""
    text = _HOST_BLOCK.sub(strip_host, text)
    if text.lstrip().startswith(("# AGENTS.md instructions", "<!-- user-guard:managed:start -->")):
        return ""
    unmatched = _METADATA.search(text)
    if unmatched:
        if not envelope or not text[:unmatched.start()].strip():
            return ""
        # 在客户端明确标出的用户正文中保留首个未知边界之前的文字。
        text = text[:unmatched.start()] + "[REDACTED]"
        if issues is not None:
            issues.append("masked_message")
    return text.strip("\n") if text.strip() else ""


def _blocks(raw, *user_records):
    if user_records:
        raw = card_events.user_blocks(raw, *user_records)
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
            parts.append(("tool", _text(ref.get("name") or ref.get("tool") or ref.get("toolName"))))
        elif kind in ("tool_result", "function_response", "function_call_output", "custom_tool_call_output"):
            parts.append(("tool", ""))
        elif user_records:
            parts.extend(("text", text) for text in card_events.user_texts([block]))
        elif kind in ("text", "input_text", "output_text") and isinstance(block.get("text"), str):
            parts.append(("text", block["text"]))
    return parts


def _decode(rec, *envelopes):
    """拆分原始记录为有序的可见文本和工具名，未知类型不猜测内容。"""
    kind = _text(rec.get('type'))
    if _hidden(rec):
        return []
    role = _text(rec.get('role') or rec.get('author')).lower()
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
            if payload.get("type") == "agent_message" and _text(payload.get("message")):
                return [("assistant", payload["message"])]
            if payload.get("type") == "user_message":
                raw = card_events.user_blocks(payload.get("message"), rec, payload)
                return [("user", text) for text in card_events.user_texts(raw)]
            return []
        if payload.get('type') in ('function_call', 'custom_tool_call', 'function_call_output', 'custom_tool_call_output'):
            return _blocks([payload])
        return _decode(payload, rec) if payload.get('type') in ('message', None) else []
    if msg and card_events.kind(rec) in ("", "user", "assistant", "human", "model", "agent", "message"):
        raw = msg.get("content")
        role = _text(msg.get("role") or kind).lower()
        if _hidden(msg):
            return []
    elif card_events.kind(rec) in ("planner_response", "model_response") or rec.get("plannerResponse"):
        pr = _mapping(rec.get("plannerResponse"))
        if _hidden(pr):
            return []
        parts = [("assistant", _text(pr.get("response") or pr.get("text") or pr.get("content") or raw or rec.get("text")))]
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
        for tool in tool_list:
            tmap = _mapping(tool)
            fn = _mapping(tmap.get("function"))
            parts.append(("tool", _text(tmap.get("name") or tmap.get("toolName") or tmap.get("tool_name") or fn.get("name"))))
        return parts
    elif kind in _DSH_VISIBLE:
        obj = _mapping(rec.get("data"))
        if _hidden(obj) or _hidden(_mapping(obj.get("message"))):
            return []
        if kind == "tool/call":
            return [("tool", _text(obj.get("name")))]
        role = kind.split("/")[0]
        if kind == "user/message":
            src_kind = _text(_mapping(obj.get("source")).get("kind")).strip().casefold()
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
    # 路径来自会话元数据，只作词法比较。不得跟随链接或打开记录中提到的目录。
    return bool(exclusions) and any(
        store.path_is_relative_to(p, blocked)
        for p in paths if _text(p) for blocked in exclusions)


def _event_directories(row):
    """转录与数据库均须核对外层和两种消息载荷中的工作目录。"""
    detail, payload = _mapping(row.get("data")), _mapping(row.get("payload"))
    return (row.get("cwd"), detail.get("cwd"), row.get("project_path"), row.get("workspacePath"),
            payload.get("cwd"), detail.get("project_path"), detail.get("workspacePath"),
            payload.get("project_path"), payload.get("workspacePath"))


def parse(records, meta, issues, *, exclusions=(), echoes=None, with_origin=False):
    """同一轮以带来源的用户消息为准，保留仅有事件的旧记录和连续相同发言。"""
    echoes = echoes or card_events.UserEchoes()
    pending = []
    size = 0
    for fallback, event in _visible_events(records, meta, issues, exclusions, echoes, with_origin):
        if not echoes.accepts(fallback):
            meta.setdefault("_echoes", set()).add(store.digest(*event[:2]))
            continue
        if fallback is None and not pending:
            yield event
            continue
        # 前置回显须等待其来源。只保留已筛选的可见事件，不缓存原转录或工具数据。
        size += len(event[1].encode("utf8")) + 128
        if size > store.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        pending.append((fallback, event))
    for fallback, event in pending:
        if echoes.accepts(fallback):
            yield event
        else:
            meta.setdefault("_echoes", set()).add(store.digest(*event[:2]))


def _visible_events(records, meta, issues, exclusions, echoes, with_origin):
    """只投影可见文本、工具名和记录归属，用户事件能否采用由上层统一裁定。"""
    previous = None
    inherited = None
    foreign = False
    saw_human_user = False
    non_subagent_fork = False
    cards = card_events.CardTracker(meta.get("sid", ""))
    issue_count = len(issues)
    for row in records:
        # 行读取器遇到损坏或过大的记录时会跳过该行并登记问题，不能再假定两行相邻。
        if len(issues) != issue_count:
            cards.reset()
            issue_count = len(issues)
        if not isinstance(row, dict):
            cards.reset()
            issues.append("invalid_event")
            continue
        kind = row.get("type")
        header = _mapping(row.get("payload")) if kind == "session_meta" else {}
        detail = _mapping(row.get("data"))
        directories = (header.get("cwd"), *_event_directories(row))
        if _denied_cwd(directories, exclusions):
            meta["_denied"] = True
        try:
            sid = card_events.declared_session_id(row)
        except ValueError:
            cards.reset()
            issues.append("mixed_session")
            inherited = None
            if kind == "session_meta":
                foreign = True
            continue
        if foreign and (not sid or kind != "session_meta"):
            continue
        if sid and meta.setdefault("sid", sid) != sid:
            cards.reset()
            # 父头须与原始会话目录一致。登记的项目根和 Stop 事件目录都不能充当父链证据。
            if (kind == "session_meta" and sid == inherited
                    and all(_text(value) and meta.get("cwd") and Path(value) == Path(meta["cwd"])
                            for value in directories if value)):
                inherited = _text(header.get("forked_from_id") or header.get("parent_thread_id"))
                continue
            issues.append("mixed_session")
            inherited = None
            if kind == "session_meta":
                foreign = True
            continue
        foreign = False
        inherited = (_text(header.get("forked_from_id") or header.get("parent_thread_id"))
                     if kind == "session_meta" else None)
        # 首个工作目录供父链和全局转录归属核对。交付时复查所有后续目录。
        for directory in directories:
            if _text(directory):
                meta.setdefault("_directories", {})[os.path.normpath(directory)] = None
        origin = {} if with_origin else None
        for key, values in {
            "cwd": directories,
            "remote": [_mapping(header.get("git")).get("repository_url"), row.get("repository_url")],
            "branch": [_mapping(header.get("git")).get("branch"), row.get("gitBranch"), row.get("branch")],
            "parent": [
                header.get("parent_thread_id"),
                header.get("forked_from_id"),
                row.get("parentSessionId"),
                row.get("parent_session_id"),
                row.get("parentSession"),
            ],
        }.items():
            value = next((_text(x) for x in values if _text(x)), None)
            if value:
                if with_origin and key in ("cwd", "remote"):
                    origin[key] = value
                if key == "branch":
                    meta[key] = value
                else:
                    meta.setdefault(key, value)
        dsh_origin = _text(row.get("origin")).strip().casefold() if kind == "session" else ""
        dsh_depth = row.get("delegationDepth") if kind == "session" else 0
        dsh_is_subagent = (
            dsh_origin == "subagent"
            or (isinstance(dsh_depth, int) and not isinstance(dsh_depth, bool) and dsh_depth > 0)
        )
        if kind == "session" and dsh_origin in ("side", "rewind") and not dsh_is_subagent:
            non_subagent_fork = True
        parent_implies_subagent = bool(meta.get("parent")) and not non_subagent_fork
        if (
            row.get("isSidechain")
            or row.get("agentId")
            or row.get("agent_id")
            or dsh_is_subagent
            or parent_implies_subagent
            or _mapping(header.get("source")).get("subagent")
        ):
            meta["subagent"] = True
        if not saw_human_user and card_events.kind(row) == "system_message":
            sys_txt = _text(row.get("content") or row.get("message") or row.get("text"))
            if "<SYSTEM_MESSAGE>" in sys_txt or "You have just started. Your assignment" in sys_txt or row.get("step_index", 0) in (0, "0"):
                m_sys = _AGY_DELEGATED_SYS_RE.search(sys_txt)
                if m_sys:
                    meta["subagent"] = True
                    meta.setdefault("parent", m_sys.group(1))
        stamp = _time(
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
        fallback = None if branch else echoes.observe(row)
        try:
            reply = cards.observe(row)
            if reply and reply.answer:
                events = [("user", "【提问卡选择】\nA1: " + reply.answer)]
            else:
                events = _decode(row)
        except (TypeError, ValueError, RecursionError):
            issues.append("invalid_event")
            continue
        for role, text in events:
            body = _safe_message(_clean(text, issues), issues)
            if role == "tool":
                if not body:
                    body = "工具返回结果"
                else:
                    tool = body if re.fullmatch(r"[\w.-]{1,100}", body) else "工具"
                    body = "调用工具: " + tool
            elif not body:
                continue
            if role == "user" and branch:
                role = "agent_input"
            if role == "user" and body.startswith("<subagent_notification>"):
                role = "receipt"
            if role == "user":
                saw_human_user = True
            if (role == "assistant" and kind in ("event_msg", "response_item") and previous and
                    previous[0] in ("event_msg", "response_item") and previous[0] != kind and previous[1:] == (role, body)):
                previous = None
                continue
            previous = (kind, role, body)
            event = (role, body, stamp, meta.get("branch", ""))
            yield fallback, (*event, origin) if with_origin else event


def read_events(path, decompress, issues):
    target = store.safe_path(path)
    fs_target = store.core.win_fs_path(target)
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
        with os.fdopen(os.open(fs_target, flags), "rb") as stream:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise ValueError("source_changed")
            yield from decode(store.stream_bounded_lines(stream, issues, max_total_bytes=store.MAX_DOCUMENT))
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
    return store.policy_path(os.environ.get('DSH_HOME') or Path.home() / '.dsh')


def _opencode_data_dir():
    override = os.environ.get("OPENCODE_DATA_DIR", "").strip()
    if override:
        return store.policy_path(override)
    if os.name != "nt":
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        if xdg:
            return store.policy_path(Path(xdg) / "opencode")
    return store.policy_path(Path.home() / ".local/share/opencode")


def roots():
    home = store.policy_path(Path.home())
    codex = store.policy_path(os.environ.get('CODEX_HOME') or home / '.codex')
    claude = store.policy_path(os.environ.get("CLAUDE_CONFIG_DIR") or home / '.claude')
    folders = [('codex', codex / 'sessions'), ('codex', codex / 'archived_sessions'),
              ('claude', claude / 'projects'), ('dsh', _dsh_home() / 'sessions')]
    for product in store.ANTIGRAVITY_PRODUCTS:
        folders.extend(('antigravity', home / '.gemini' / product / k) for k in ('brain', 'conversations'))
    folders.append(('antigravity', home / '.gemini/conversations'))
    return folders


def private_session_tree(path, *, allow_headless=False):
    """按实际来源剪枝。只对当前 DSH 主目录下明确选择的后台来源放行。"""
    if store.is_antigravity_scratch(path):
        return True
    home = _dsh_home()
    if allow_headless and store.path_is_relative_to(path.absolute(), home / "headless-sessions"):
        return False
    return store.is_dsh_headless(path, home)


def _walk(root, cfg, issues, *, allow_headless=False):
    root = store.policy_path(root)
    paths = [store.policy_path(x) for x in cfg['exclude']] + [store.policy_path(cfg['dest']) / store.LIBRARY,
                                                             store.state_path()]
    def excluded(p):
        absolute = p.absolute()
        return (private_session_tree(absolute, allow_headless=allow_headless)
                or any(store.path_is_relative_to(absolute, x) for x in paths))
    if excluded(root):
        return
    try:
        safe_root = store.safe_path(root)
        fs_root = store.core.win_fs_path(safe_root)
        if not fs_root.is_dir():
            return
        walk_root = fs_root
        if os.name == "nt":
            norm_root = os.path.normpath(str(safe_root))
            if store.core._WIN_NORMAL_DRIVE_RE.match(norm_root) and ".." not in Path(norm_root).parts:
                walk_root = Path("\\\\?\\" + norm_root)
        for folder, dirs, names in os.walk(walk_root, onerror=lambda _: issues.append("unreadable_directory")):
            p = store.core.strip_win_extended_drive(Path(folder))
            dirs[:] = sorted(n for n in dirs if n.casefold() not in {'.git', 'node_modules', 'hooks', '__pycache__'}
                           and not excluded(p / n) and not store.core.is_reparse_or_link(p / n))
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
    norm = store.policy_path(target)
    for directory in sorted(projects, key=len, reverse=True):
        if store.path_is_relative_to(norm, directory):
            return directory
    return None


def project(meta, cfg):
    cwd = meta.get("_project_root") or meta.get("cwd", "")
    path = Path(os.path.normpath(cwd)) if cwd else None
    # 转录中的路径只用于比对，不能据此打开任意本机目录。
    if path and path.is_absolute():
        for directory, alias in sorted(cfg['projects'].items(), key=lambda kv: -len(kv[0])):
            if store.path_is_relative_to(path, directory):
                return '项目', alias + '-' + store.digest("alias", alias)
    remote = _git_project(meta.get('remote'))
    if remote:
        return '项目', 'git-' + store.digest('origin', remote)
    if cwd:
        return '待确认项目', 'case-' + store.digest(cfg['device'], cfg['side'], store.lexical_path_key(path))
    return '独立对话', 'unassigned'


def _item(cfg, meta, client, key):
    bucket, project_id = project(meta, cfg)
    stamp = meta.get('stamp', '')
    return {'kind': bucket, 'project': project_id, 'device': cfg['device'], 'side': cfg['side'],
            '_sources': list(dict.fromkeys(x for x in (
                meta.get('file'), meta.get('_project_root'), meta.get('cwd'), *meta.get('_directories', ())) if x)),
            'client': client, 'stamp': stamp, 'month': stamp[:7] or '未知时间', 'key': key}


def session_doc(cfg, meta, client, events, fallback, *, extra_ids=()):
    sid = meta.get('sid', '')
    identity = sid or fallback
    key = store.digest('session', client, identity, meta.get('child', ''))
    row = _item(cfg, meta, client, key)
    redact_ids = [sid, meta.get("parent"), fallback, *extra_ids]
    who = "子代理会话" if meta.get('subagent') else "会话"
    body = [f"# {client} {who} {key}", f"\n项目 `{row['project']}`　设备 `{cfg['device']}`　环境 `{cfg['side']}`"]
    if meta.get("parent"):
        body.append("父会话 `" + store.digest('session', client, meta['parent'], '') + "`")
    for typ, text, stamp, branch in events:
        label = {"user": "用户", "assistant": "助手", "receipt": "子代理回执",
                 "agent_input": "子代理输入", "tool": "执行摘要"}[typ]
        time_label = stamp or row['stamp'] or '时间未知'
        body.extend(("", f"## {time_label}　{label}", ""))
        if branch:
            clean_branch = re.sub(
                r"[`\r\n\u2028\u2029\x85\x00-\x1f\x7f-\x9f]+",
                " ",
                store.redact(branch, redact_ids),
            ).strip()[:160]
            if clean_branch:
                body.extend((f"分支 `{clean_branch}`", ""))
        body.append(store.escape_turn_text(store.redact(text, redact_ids)))
    if not events:
        raise ValueError('empty_session')
    return row, '\n'.join(body) + '\n'


def _legacy(src, cfg, issues):
    src = store.policy_path(src)
    if private_session_tree(src) or any(store.path_is_relative_to(src, p) for p in cfg['exclude']):
        raise ValueError("excluded_source")
    source = store.safe_path(src)
    if not store.core.win_fs_path(source).is_dir():
        raise ValueError("missing_legacy")
    for path in _walk(source, cfg, issues):
        if path.parent.name.lower() != 'conversations' or path.suffix.lower() != '.md':
            continue
        try:
            original = store.read_bytes(path, cloud=True).decode("utf-8-sig")
            title = original.splitlines()[0] if original else ""
            if not title.startswith(("# 会话对话提纯:", "# 会话记录 ")):
                issues.append('unknown_legacy')
                continue
            sid = title.split(':', 1)[-1].strip()
            key = store.digest("legacy", str(path.relative_to(source)), sid, store.digest(str(source)))
            item = _item(cfg, {"cwd": "legacy:" + store.digest(str(source)), "file": str(path)}, "legacy", key)
            text = "# 旧版会话（来源与项目待确认）\n\n" + '\n'.join(original.splitlines()[1:]) + '\n'
            yield item, store.redact(_safe_message(text, issues), [sid, path.stem])
        except _SAFE_FAILURES:
            issues.append("unreadable_legacy")



def _project_docs(root, cfg, issues, *, small=False):
    if private_session_tree(root) or any(store.path_is_relative_to(root, p) for p in cfg['exclude']):
        return
    root = store.safe_path(root)
    if not store.core.win_fs_path(root).is_dir():
        issues.append("project_unavailable")
        return
    sources = [root / '.cae/project_anchors.md', root / 'project_anchors.md']
    if not small:
        sources.extend(_walk(root / 'handoff', cfg, issues))
        sources.extend(_walk(root / '.agents/subagent_receipts', cfg, issues))
        sources.extend(_walk(root / 'state/receipts', cfg, issues))
    for p in sources:
        if any(store.path_is_relative_to(p, x) for x in cfg['exclude']):
            continue
        is_receipt = p.is_relative_to(root / '.agents') or p.is_relative_to(root / 'state/receipts')
        if is_receipt:
            if p.suffix.lower() != '.json':
                continue
        elif p.suffix.lower() not in ('.md', '.txt', '.json', '.csv', '.diff', '.patch'):
            continue
        try:
            if not store.core.win_fs_path(store.safe_path(p)).is_file():
                continue
            identifier = ''
            text = store.read_bytes(p, store.core.CODEX_META_MAX_LINE_BYTES).decode('utf-8-sig')
            if is_receipt:
                doc = json.loads(text)
                if not isinstance(doc, dict) or not isinstance(doc.get('summary'), str):
                    issues.append('unrecognized_receipt')
                    continue
                identifier = _text(doc.get("receipt_id"))
                code = doc.get("exit_code")
                text = ("## 子代理回执\n\n" + doc['summary'] + "\n\n退出码 " + (str(code) if type(code) == int else "未知"))
                stamp = _time(doc.get("timestamp"))
            else:
                if p.suffix.lower() == '.json':
                    text = json.dumps(store.scrub(json.loads(text)), ensure_ascii=False, indent=2)
                stamp = ''
            section = '回执' if is_receipt else '交接'
            key = store.digest(section, str(p.relative_to(root)))
            item = _item(cfg, {"cwd": str(root), "stamp": stamp, "file": str(p)}, section, key)
            body = f"# {section} {key}\n\n{text}\n"
            # JSON 的键和值已逐项脱敏。对序列化结果再替换整段键值会破坏对象结构。
            yield item, body if not is_receipt and p.suffix.lower() == ".json" else store.redact(body, [identifier])
        except _SAFE_FAILURES:
            issues.append("unreadable_project_document")


def _sql_seen(meta, cfg, sessions):
    """缓存按会话分组的发言摘要和次数，不写出数据库标识、工作目录或原文。"""
    counts = collections.Counter(
        store.digest(role, text) for group in sessions.values() for role, text, _, _ in group
        if role in ("user", "assistant", "receipt"))
    # 同一条正常消息的回显仍按次数扣减。没有对应可见原文的回显不能再由数据库补回。
    suppressed = sorted(set(meta.get("_echoes", ())).difference(counts))
    return {"id": store.digest("codex", meta["sid"]), "scope": list(project(meta, cfg)) if sessions else None,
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
    if not cfg["exclude"]:
        return False
    global_sources = [p.absolute() for client, p in roots() if client == "codex"]
    local_sources = [Path(p) / ".codex" for p in cfg["projects"]]
    # 排除整个课题时仍允许保留无课题信息的独立会话，并单列归属未核实的数量。
    return any(any(_overlap(Path(x), src) for src in global_sources)
               or any(Path(x) == src or any(Path(x).is_relative_to(src / sub)
                                            for sub in ("sessions", "archived_sessions"))
                      for src in local_sources)
               for x in cfg["exclude"])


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
                or any(origin.get(k) is not None and _text(origin[k]).casefold() not in allowed
                       for k in ("source", "author", "role", "sender"))
                or any(k in origin for k in ("tool_result", "toolResult", "functionCall", "tool_calls"))
                or any(origin.get(k) for k in ("attachment", "attachments", "images", "local_images", "files"))):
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
        role = {"user_message":"user", "agent_message":"assistant"}.get(_text(payload.get("type")))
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
        if not texts or any(not _text(t).strip() or t != texts[0] for t in texts):
            return False
        value["content"] = texts[0]
    return True


_SQL_ROLES = {"userMessage":"user", "agentMessage":"assistant", "user":"user", "human":"user",
              "user_message":"user", "usermessage":"user", "user_input":"user"}
_SQL_VISIBLE = (*_SQL_ROLES, "message", "response_item", "event_msg")


def _sql_rows(con, table, keys, sid_col, order, sid, issues, *, echoes=None):
    q = store.core.quote_sqlite_ident
    fields = ",".join(map(card_events.UserEchoes.sql_column, keys))
    where = f" WHERE {q(sid_col)} COLLATE BINARY=?" if sid_col else ""
    query = f"SELECT {fields} FROM {q(table)}{where} ORDER BY {order}"
    echoes = echoes or card_events.UserEchoes()
    for row in con.execute(query, (sid,) if sid_col else ()):
        value = dict(zip(keys, row))
        kind = value.get("item_type")
        if _hidden(value) or card_events.sidechain(value):
            echoes.mask_sql(kind or value.get("role"))
            continue
        if kind and kind not in _SQL_VISIBLE:
            continue
        if "item_json" in value:
            try:
                parsed = json.loads(value.pop("item_json"))
            except (ValueError, TypeError, RecursionError):
                parsed = None
            if not isinstance(parsed, dict):
                echoes.mask_sql(kind)
                issues.append("invalid_sqlite_message")
                continue
            if _hidden(parsed) or card_events.sidechain(parsed):
                echoes.mask_sql(kind or parsed.get("type") or parsed.get("role"))
                continue
            directory = _sql_directory(value, parsed)
            echoes.bind_sql_origin(parsed, value)
            if value.get("sender") is not None:
                parsed["_echo_columns"]["sender"] = value["sender"]
            for key in echoes.sql_fields:
                if key not in ("role", "source", "author") or value.get(key) is None:
                    value.pop(key, None)
            value.update(parsed)
        else:
            directory = _sql_directory(value)
        if value.get("type") is None:
            value["type"] = kind
        tag = value["type"]
        if tag and tag not in _SQL_VISIBLE:
            echoes.mask_sql(kind)
            continue
        expected = "user" if table in ("user_prompts", "prompts") else _SQL_ROLES.get(kind)
        typed = _SQL_ROLES.get(tag)
        if (expected and typed and expected != typed) or not _sql_message_fields(value, expected or typed):
            echoes.mask_sql(kind or tag or value.get("role"))
            continue
        if directory:
            value["cwd"] = directory
        try:
            declared = card_events.declared_session_id(value)
        except ValueError:
            issues.append("mixed_session")
            continue
        if sid and declared and declared != sid:
            issues.append("mixed_session")
            continue
        yield value


def _sql_group(rows, sid, db, cfg, issues, reference, *, echoes=None):
    counts = collections.Counter(reference["counts"]) if reference else collections.Counter()
    suppressed = set(reference.get("suppressed", ())) if reference else set()
    meta = {"sid": sid, "file": str(db)}
    data, size, day = {}, 0, ""
    missing = bool(reference and "_previous_scope" in reference)
    if missing:
        cfg.setdefault("_missing_sql_sessions", set()).add(store.digest("session", "codex", sid, ""))
    origin = None
    for event in parse(rows, meta, issues, exclusions=cfg["exclude"], echoes=echoes, with_origin=missing):
        day = event[2][:10] or day or meta.get("stamp", "")[:10]
        signature = store.digest(*event[:2])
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
        if size > store.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        data.setdefault(day, []).append(event)
    if not data or meta.get("_denied"):
        return
    if missing:
        meta.pop("cwd", None)
        meta.pop("remote", None)
        meta.update(origin)
    scope = reference.get("scope") if reference else None
    if scope and meta.get("cwd") and list(project(meta, cfg)) != scope:
        issues.append("sqlite_project_mismatch")
        return
    if cfg["exclude"] and not scope and not meta.get("cwd"):
        issues.append("sql_project_unconfirmed")
    for day, events in data.items():
        item, doc = session_doc(cfg, {**meta, "stamp": events[0][2] or day}, "codex", events, sid)
        if scope:
            previous = item["project"]
            item["kind"], item["project"] = scope
            store.label(item["project"])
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


def _sql_layouts(con, db, issues):
    """恢复与归档共用表优先级、会话键和列白名单。不从视图或虚拟表取正文。"""
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")}
    candidates = ("thread_items", "messages", "user_prompts", "prompts")
    if not tables.intersection(candidates) and db.name != "state_5.sqlite":
        issues.append("unsupported_sqlite")
    q = store.core.quote_sqlite_ident
    for table in candidates:
        if table not in tables:
            continue
        columns = {r[1] for r in con.execute(f"PRAGMA table_info({q(table)})")}
        sid_col = next((x for x in ("thread_id", "session_id") if x in columns), None)
        has_prompt = table in ("user_prompts", "prompts") and columns.intersection({"prompt", "content", "text"})
        plain = columns.intersection({"role", "sender"}) and columns.intersection({"content", "text", "body"})
        if not sid_col or not ("item_json" in columns or plain or has_prompt):
            issues.append("unsupported_sqlite")
            continue
        keys = [k for k in ("item_json", "item_type", "role", "sender", "content", "prompt", "text", "body",
                            "cwd", "project_path", "workspacePath", "created_at_ms", "timestamp", "session_id", "thread_id",
                            "hidden", "isHidden", "isMeta", "isCompactSummary", "isSidechain", "thought", "visible",
                            "visibility", "channel", "source", "author") if k in columns]
        keys.extend(k for k in card_events.UserEchoes.sql_fields if k in columns and k not in keys)
        order = ",".join(q(k) for k in ("rollout_ordinal", "created_at_ms", "timestamp") if k in columns) or "rowid"
        yield table, keys, sid_col, order


def _sql_documents(con, db, cfg, issues, seen):
    q = store.core.quote_sqlite_ident
    restricted = _restricted_sql(cfg)
    claimed = set()
    for table, keys, sid_col, order in _sql_layouts(con, db, issues):
        for (sid,) in con.execute(f"SELECT DISTINCT {q(sid_col)} COLLATE BINARY FROM {q(table)}"):
            if not _text(sid):
                issues.append("invalid_sqlite_session")
                continue
            # 按会话选择最高优先级的表。已屏蔽或读取失败的会话不能由旧表补回。
            if sid in claimed:
                continue
            claimed.add(sid)
            identity = store.digest("codex", sid)
            if identity in seen and seen[identity] is None:
                continue
            reference = seen.get(identity)
            # 仅有已屏蔽回显的转录不提供课题归属，不能扩大有排除规则时的可读范围。
            if restricted and (reference is None or not reference.get("scope")):
                issues.append("sql_unmapped_omitted")
                continue
            echoes = card_events.UserEchoes()
            rows = _sql_rows(con, table, keys, sid_col, order, sid, issues, echoes=echoes)
            try:
                yield from _sql_group(rows, sid, db, cfg, issues, reference, echoes=echoes)
            except _SAFE_FAILURES as error:
                # 局部异常不能中断其他会话，也不在公开报告中附带敏感的 SQLite 内容。
                cause = str(error)
                issues.append("sqlite_" + cause if cause in {"unsafe_text", "oversize_session",
                                                           "invalid_directory", "project_mismatch"} else
                              "unreadable_sqlite_session")


def _classify_external_sqlite_issue(error: Exception) -> str:
    code = str(error)
    if "超出体积上限" in code:
        return "sqlite_oversize"
    if "身份变化" in code:
        return "sqlite_source_changed"
    if code in {"sqlite_source_changed", "sqlite_oversize", "sqlite_pending_journal", "sqlite_invalid_wal", "sqlite_integrity"}:
        return code
    return "unreadable_sqlite"


def _sql_sessions(codex, cfg, issues, seen=None):
    """经 L0 只读快照原语在私有临时副本读取 Codex 已提交消息，不在源库创建日志、索引或锁。"""
    codex = store.policy_path(codex)
    if private_session_tree(codex):
        return
    for name in ("thread_history_1.sqlite", "codex.db", "state_5.sqlite"):
        db = codex / name
        paths = [db.with_name(name + ext) for ext in ("", "-wal", "-shm", "-journal")]
        if any(store.path_is_relative_to(p, x) for p in paths for x in cfg["exclude"]):
            continue
        try:
            if not os.path.lexists(store.core.win_fs_path(store.safe_path(db))):
                continue
            with store.open_external_sqlite(db) as con:
                yield from _sql_documents(con, db, cfg, issues, seen or {})
        except _SAFE_FAILURES as error:
            issues.append(_classify_external_sqlite_issue(error))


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


def _opencode_extract_session_events(con, sid, msg_cols, part_cols, sess_stamp, issues, *, meta=None, exclusions=()):
    """按 time_created ASC, seq ASC 与 ordinal ASC 提取单条 OpenCode 会话的可见事件。"""
    q = store.core.quote_sqlite_ident
    msg_want = [
        c
        for c in ("id", "role", "type", "seq", "synthetic", "ignored", "hidden", "time_created", "time_updated", "data")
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
    if not msg_rows:
        return []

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
        mid = _text(prec.get("message_id")).strip()
        if mid:
            parts_by_msg.setdefault(mid, []).append(prec)

    events = []
    for mrow in msg_rows:
        mrec = dict(zip(msg_want, mrow))
        mid = _text(mrec.get("id")).strip()
        mdata = _opencode_parse_json_dict(mrec.get("data"), issues)
        if mdata is None:
            continue
        mpath = _mapping(mdata.get("path"))
        raw_msg_dirs = (mpath.get("cwd"), mpath.get("root"), *_event_directories(mdata))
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
            _opencode_flag_true(mrec.get("synthetic"))
            or _opencode_flag_true(mrec.get("ignored"))
            or _opencode_flag_true(mrec.get("hidden"))
        ):
            continue
        merged_mdata = {
            **{k: mrec[k] for k in ("role", "type") if mrec.get(k) is not None and k not in mdata},
            **mdata,
        }
        if card_events.opencode_hidden(merged_mdata) or mdata.get("summary") is True:
            continue
        raw_role = _text(mdata.get("role") or mrec.get("role") or mrec.get("type") or mdata.get("type")).strip().casefold()
        role = {"human": "user", "model": "assistant", "agent": "assistant"}.get(raw_role, raw_role)
        if role not in ("user", "assistant"):
            continue
        mtime_obj = _mapping(mdata.get("time"))
        msg_stamp = _time(
            mrec.get("time_created")
            or mtime_obj.get("created")
            or mrec.get("time_updated")
            or sess_stamp
        ) or sess_stamp

        msg_parts = parts_by_msg.get(mid, [])
        emitted: list[tuple[str, str, str, str]] = []
        if msg_parts:
            for prec in msg_parts:
                if (
                    _opencode_flag_true(prec.get("synthetic"))
                    or _opencode_flag_true(prec.get("ignored"))
                    or _opencode_flag_true(prec.get("hidden"))
                ):
                    continue
                pdata = _opencode_parse_json_dict(prec.get("data"), issues)
                if pdata is None:
                    continue
                ptype = _text(pdata.get("type") or prec.get("type")).strip().casefold()
                is_tool = ptype in ("tool", "tool-invocation", "tool_call", "tool_use")
                merged_pdata = {**({"type": ptype} if ptype and "type" not in pdata else {}), **pdata}
                if card_events.opencode_hidden(merged_pdata, allow_tool_role=is_tool):
                    continue
                ptime_obj = _mapping(pdata.get("time"))
                part_stamp = _time(
                    prec.get("time_created")
                    or ptime_obj.get("start")
                    or ptime_obj.get("created")
                    or prec.get("time_updated")
                ) or msg_stamp
                if ptype in ("text", "input_text", "output_text"):
                    raw_txt = _text(pdata.get("text"))
                    cleaned = _safe_message(_clean(raw_txt, issues), issues)
                    if not cleaned:
                        continue
                    if emitted and emitted[-1][0] == role:
                        prev_role, prev_body, prev_stamp, prev_branch = emitted[-1]
                        emitted[-1] = (prev_role, prev_body + "\n" + cleaned, prev_stamp, prev_branch)
                    else:
                        emitted.append((role, cleaned, part_stamp, ""))
                elif is_tool:
                    tname = card_events.opencode_tool_name(pdata)
                    clean_tool = _safe_message(_clean(tname, issues), issues) if tname else ""
                    tool_label = clean_tool if re.fullmatch(r"[\w.-]{1,100}", clean_tool) else "工具"
                    emitted.append(("tool", "调用工具: " + tool_label, part_stamp, ""))
        else:
            raw_fallback = mdata.get("text")
            if raw_fallback is None:
                raw_fallback = mdata.get("content")
            for btype, btext in _blocks(raw_fallback):
                cleaned = _safe_message(_clean(btext, issues), issues)
                if btype == "tool":
                    tool_label = cleaned if re.fullmatch(r"[\w.-]{1,100}", cleaned) else "工具"
                    emitted.append(("tool", "调用工具: " + tool_label if cleaned else "工具返回结果", msg_stamp, ""))
                elif cleaned:
                    if emitted and emitted[-1][0] == role:
                        prev_role, prev_body, prev_stamp, prev_branch = emitted[-1]
                        emitted[-1] = (prev_role, prev_body + "\n" + cleaned, prev_stamp, prev_branch)
                    else:
                        emitted.append((role, cleaned, msg_stamp, ""))
        events.extend(emitted)
    return events


def _opencode_sessions(data_dir, cfg, issues, *, include_meta: bool = False):
    """经 L0 只读快照原语增量读取 OpenCode v2.6.5 会话库（opencode.db）。"""
    data_dir = store.policy_path(data_dir)
    if private_session_tree(data_dir):
        return
    db = data_dir / "opencode.db"
    paths = [db.with_name(db.name + ext) for ext in ("", "-wal", "-shm", "-journal")]
    if any(store.path_is_relative_to(p, x) for p in paths for x in cfg["exclude"]):
        return
    try:
        if not os.path.lexists(store.core.win_fs_path(store.safe_path(db))):
            return
        with store.open_external_sqlite(db) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")}
            if not {"session_v2", "session_message", "session_part"}.issubset(tables):
                return
            q = store.core.quote_sqlite_ident
            project_worktrees: dict[str, str] = {}
            if "project" in tables:
                proj_cols = {r[1] for r in con.execute(f"PRAGMA table_info({q('project')})")}
                if {"id", "worktree"}.issubset(proj_cols):
                    for pid, wt in con.execute(f"SELECT {q('id')}, {q('worktree')} FROM {q('project')}"):
                        pid_s = _text(pid).strip()
                        wt_s = _text(wt).strip()
                        if pid_s and wt_s:
                            project_worktrees[pid_s] = wt_s

            scols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_v2')})")}
            mcols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_message')})")}
            pcols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_part')})")}
            if (
                "id" not in scols
                or not {"id", "session_id", "data"}.issubset(mcols)
                or not {"message_id", "session_id", "data"}.issubset(pcols)
            ):
                issues.append("unsupported_sqlite")
                return

            sess_want = [
                c for c in ("id", "project_id", "parent_id", "directory", "time_created", "time_updated", "time_archived")
                if c in scols
            ]
            sess_order = (
                f"COALESCE({q('time_created')}, 0) ASC, rowid ASC"
                if "time_created" in scols
                else "rowid ASC"
            )
            sess_rows = con.execute(
                f"SELECT {','.join(q(c) for c in sess_want)} FROM {q('session_v2')} ORDER BY {sess_order}"
            ).fetchall()

            for srow in sess_rows:
                srec = dict(zip(sess_want, srow))
                sid = _text(srec.get("id")).strip()
                if not sid:
                    continue
                if _text(srec.get("parent_id")).strip():
                    continue
                if _opencode_is_archived(srec.get("time_archived")):
                    continue
                proj_id = _text(srec.get("project_id")).strip()
                raw_dir = _text(srec.get("directory")).strip()
                worktree = project_worktrees.get(proj_id, "")
                if "\x00" in raw_dir or "\x00" in worktree:
                    issues.append("sqlite_invalid_directory")
                    continue
                if raw_dir in ("/", "\\"):
                    raw_dir = ""
                if worktree in ("/", "\\"):
                    worktree = ""
                candidate_dirs = [d for d in (raw_dir, worktree) if d]
                if _denied_cwd(candidate_dirs, cfg["exclude"]):
                    continue
                chosen_dir = raw_dir or worktree
                sess_stamp = _time(srec.get("time_created") or srec.get("time_updated"))
                meta = {"sid": sid, "file": str(db)}
                if sess_stamp:
                    meta["stamp"] = sess_stamp
                if chosen_dir:
                    meta["cwd"] = chosen_dir
                    meta["_directories"] = {os.path.normpath(d): None for d in candidate_dirs}
                    chosen_norm = Path(os.path.normpath(chosen_dir))
                    if chosen_norm.is_absolute():
                        matched_root = _match_project(chosen_norm, cfg["projects"])
                        if matched_root is not None:
                            meta["_project_root"] = matched_root
                sess_issue_start = len(issues)
                try:
                    events = _opencode_extract_session_events(
                        con, sid, mcols, pcols, sess_stamp, issues, meta=meta, exclusions=cfg["exclude"]
                    )
                    if meta.get("_denied") or _denied_cwd([meta.get("cwd")], cfg["exclude"]):
                        continue
                    if not meta.get("_project_root") and meta.get("cwd"):
                        cwd_norm = Path(os.path.normpath(meta["cwd"]))
                        if cwd_norm.is_absolute():
                            matched_root = _match_project(cwd_norm, cfg["projects"])
                            if matched_root is not None:
                                meta["_project_root"] = matched_root
                    if not events:
                        issues.append("no_visible_turns")
                        continue
                    data: dict[str, list[tuple[str, str, str, str]]] = {}
                    size = 0
                    day = ""
                    for ev in events:
                        size += len(ev[1].encode("utf8")) + 128
                        if size > store.MAX_DOCUMENT:
                            raise ValueError("oversize_session")
                        day = ev[2][:10] or day or sess_stamp[:10]
                        data.setdefault(day, []).append(ev)
                    extra_ids = (proj_id,) if len(proj_id) >= 12 else ()
                    meta["_clean"] = len(issues) == sess_issue_start
                    for ev_day, day_events in data.items():
                        item, doc = session_doc(
                            cfg,
                            {**meta, "stamp": day_events[0][2] or ev_day or sess_stamp},
                            "opencode",
                            day_events,
                            sid,
                            extra_ids=extra_ids,
                        )
                        if ev_day:
                            item["key"] = ev_day + "-" + item["key"]
                        if include_meta:
                            yield item, doc, meta
                        else:
                            yield item, doc
                except _SAFE_FAILURES as error:
                    cause = str(error)
                    issues.append(
                        "sqlite_" + cause
                        if cause in {"unsafe_text", "oversize_session", "invalid_directory", "project_mismatch"}
                        else "unreadable_sqlite_session"
                    )
    except _SAFE_FAILURES as error:
        issues.append(_classify_external_sqlite_issue(error))


def _is_valid_agy_full_transcript(full_path: Path) -> bool:
    """校验 Antigravity transcript_full.jsonl 为非空安全普通文件、首行合法 JSON 且不含超 8 MiB 单行。"""
    if not store.core.is_safe_local_path(full_path):
        return False
    try:
        target = store.safe_path(full_path)
        fs_target = store.core.win_fs_path(target)
        st = store.regular(target)
        if st.st_size <= 0:
            return False
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        max_line = store.core.CODEX_META_MAX_LINE_BYTES
        with os.fdopen(os.open(fs_target, flags), "rb") as fp:
            if not os.path.samestat(st, os.fstat(fp.fileno())):
                return False
            saw_json = False
            while True:
                chunk = fp.readline(max_line + 1)
                if not chunk:
                    break
                if len(chunk) > max_line:
                    return False
                if not saw_json and chunk.strip():
                    obj = json.loads(chunk.decode("utf-8", errors="replace"))
                    if not isinstance(obj, dict):
                        return False
                    saw_json = True
                    if st.st_size <= max_line:
                        break
        return saw_json
    except (OSError, ValueError, UnicodeError, RecursionError):
        return False


def _transcripts(cfg, issues):
    folders = roots()
    headless = next((p.parent / "headless-sessions" for client, p in folders
                     if client == "dsh" and p.name == "sessions"), None)
    if headless and cfg.get("include_dsh_headless"):
        folders.append(("dsh", headless))
    elif headless and not any(store.path_is_relative_to(headless, x) for x in cfg["exclude"]):
        try:
            if store.core.win_fs_path(store.safe_path(headless)).is_dir():
                issues.append("dsh_headless_not_selected")
        except (OSError, ValueError):
            issues.append("dsh_headless_not_selected")
    for p in cfg['projects']:
        project_root = Path(p)
        for name, sub in [('generic', 'sessions'), ('generic', 'transcripts'), ('codex', '.codex/sessions'),
                         ('codex', '.codex/archived_sessions'), ('claude', '.claude/projects'),
                         ('dsh', '.dsh/sessions'), ('antigravity', '.gemini/antigravity/brain')]:
            folders.append((name, project_root / sub))
    seen = set()
    for client, root in folders:
        selected = client == "dsh" and root == headless and cfg.get("include_dsh_headless")
        for path in _walk(root, cfg, issues, allow_headless=selected):
            if path in seen:
                continue
            seen.add(path)
            fname = path.name.casefold()
            if root == headless and not _DSH_TRANSCRIPT.fullmatch(fname):
                continue
            if fname.endswith(('.pb', '.bin')):
                # 部分历史安装同时保留二进制和可见文本。两者内容不作等价断言。
                alternate = False
                if (client == 'antigravity' and root.name == 'conversations'
                        and re.fullmatch(r'[A-Za-z0-9_-]+', path.stem)):
                    directory = root.parent / "brain" / path.stem / ".system_generated"
                    if not any(store.path_is_relative_to(directory, p) for p in cfg["exclude"]):
                        alternate = any(
                            f.name.casefold() in ("transcript.jsonl", "transcript_full.jsonl")
                            and store.core.win_fs_path(f).is_file()
                            and not store.core.is_reparse_or_link(f)
                            for f in _walk(directory, cfg, issues)
                        )
                issues.append("binary_with_transcript" if alternate else "unsupported_binary")
                continue
            if not fname.endswith(_EXTENSIONS) or fname.endswith("_user_prompts.jsonl") or fname == "journal.jsonl":
                continue
            if client == 'antigravity' and '/brain/' in root.as_posix().casefold() + '/':
                if not fname.startswith('transcript'):
                    continue
                if fname == 'transcript.jsonl':
                    sibling_full = path.with_name('transcript_full.jsonl')
                    if (
                        not any(store.path_is_relative_to(sibling_full.absolute(), p) for p in cfg["exclude"])
                        and _is_valid_agy_full_transcript(sibling_full)
                    ):
                        continue
                elif fname == 'transcript_full.jsonl':
                    sibling_compact = path.with_name('transcript.jsonl')
                    if (
                        store.core.is_safe_local_path(sibling_compact)
                        and store.core.win_fs_path(sibling_compact).is_file()
                        and not _is_valid_agy_full_transcript(path)
                    ):
                        continue
            if fname.endswith('.json') and not (fname.startswith(('session', 'conversation', 'transcript'))
                    or root.name == 'conversations'):
                continue
            yield client, path, {}


def _session(path, cfg, client, decompress, meta, issues, expected_sid=''):
    meta["file"] = str(path)
    meta["_project_root"] = _match_project(path, cfg["projects"])
    headless = store.path_is_relative_to(path.absolute(), _dsh_home() / "headless-sessions")
    if headless and (not cfg.get("include_dsh_headless") or client != "dsh"
                     or not _DSH_TRANSCRIPT.fullmatch(path.name)):
        return
    if path.name.lower().startswith('agent-') or 'subagents' in path.parts:
        meta.update(subagent=True, child=store.digest(path.stem))
    if '.system_generated' in path.parts:
        meta.setdefault('sid', path.parts[path.parts.index('.system_generated')-1])
    elif client == 'dsh' and path.name.startswith('session.') and path.parent.name not in ('sessions', 'headless-sessions'):
        meta.setdefault('sid', path.parent.name)
    sessions = {}
    day = ""
    size = 0
    observed = set()

    def records():
        for row in read_events(path, decompress, issues):
            # 只区分已知的运行记录和未知结构，不保存原文。
            if isinstance(row, dict):
                kind = _text(row.get("type"))
                if headless:
                    # 仅采集 DSH 持久化事件，不从命令行输出、工具返回值或推理块推断发言。
                    if kind == "session":
                        header_id = _text(row.get("id"))
                        if header_id and meta.setdefault("sid", header_id) != header_id:
                            raise ValueError("mixed_session")
                    elif kind not in _DSH_VISIBLE:
                        continue
                if len(observed) < 128:
                    observed.add(kind)
            yield row

    for event in parse(records(), meta, issues, exclusions=cfg["exclude"]):
        size += len(event[1].encode('utf8')) + 128
        if size > store.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        day = event[2][:10] or day or meta.get('stamp', '')[:10]
        sessions.setdefault(day, []).append(event)
    if meta.get("_denied"):
        # 旧暂存可能没有记录嵌套的目录字段，按本次复查的原件路径补充排除。
        cfg.setdefault("_denied_sources", set()).add(Path(os.path.normpath(path)))
    if client == "codex" and meta.get("sid") and (sessions or meta.get("_echoes")):
        meta["_sql_seen"] = _sql_seen(meta, cfg, sessions)
    if not sessions:
        if expected_sid and not meta.get("sid") and not meta.get("_denied"):
            store.mask_stop_ids("", path, cfg, expected_sid)
        known = {
            "claude": {
                "started", "launched", "result", "failed", "ai-title", "api-request",
                "api-request-blob", "api-request-route", "api-request-shape", "atis-latch",
                "attachment", "call-started", "cost-state", "file-history-delta",
                "file-history-snapshot", "last-prompt", "mode", "queue-operation",
                "summary", "system", "tools-used",
            },
            "antigravity": {"SYSTEM_MESSAGE", "PLANNER_RESPONSE", "GENERIC", "CHECKPOINT", "ERROR_MESSAGE"},
            "dsh": {
                "session", "action-cards/decision", "agent-preset/selected", "agent/inbox/spliced",
                "approval/asked", "approval/decided", "approval/policy", "assistant/attempt",
                "assistant/message", "command/done", "command/run", "compaction/end",
                "compaction/prune", "compaction/start", "compaction/summary", "deliverables/presented",
                "developer/message", "feedback/message-delete", "feedback/message-put", "feedback/record",
                "goal/change", "hook/invoked", "hook/result", "image/offload",
                "job/registered", "job/settled", "llm/retry", "llm/retry-started",
                "model/selection", "permission/preset", "plan/mode", "request/context",
                "request/header", "sandbox/mode", "schedule/change", "session-log-deepseek/delivery-accepted",
                "session/end-seed", "session/title", "session/title-llm-request", "step/end",
                "step/start", "subagent/catalog", "subagent/descriptor", "subagent/model-selection-policy",
                "system/message", "team/member", "team/message/delivered", "team/message/queued",
                "team/mode", "team/task", "todo/write", "tool-workflow/agent-end",
                "tool-workflow/agent-start", "tool-workflow/run-end", "tool-workflow/run-start", "tool/call",
                "tool/ptc-dispatch", "tool/ptc-dispatch-start", "tool/result", "turn/end",
                "turn/start", "user/message", "web/deepseek-search-llm-request", "working-directory/change",
                "workspace-root/change", "workspace/changes",
            },
            "codex": {
                "session_meta", "response_item", "event_msg", "turn_context",
                "compacted", "token_usage_record", "world_state", "inter_agent_communication_metadata",
            },
        }
        if observed and observed <= known.get(client, set()):
            issues.append("no_visible_turns")
        else:
            issues.append('empty_or_unrecognized')
        return None
    if expected_sid and meta.get('sid') and expected_sid != meta['sid']:
        issues.append('session_mismatch')
        return None
    if meta.get("_denied") or _denied_cwd([meta.get('cwd')], cfg["exclude"]):
        return None
    fallback = store.digest(os.path.normcase(str(path)))
    if client == 'codex' and path.name.startswith('rollout-'):
        fallback = path.name
    raw_stem = path.stem
    stem_id = (
        raw_stem
        if len(raw_stem) >= 12
        and raw_stem.casefold() not in ("transcript", "transcript_full")
        and not _DSH_TRANSCRIPT.fullmatch(path.name)
        and not _DSH_TRANSCRIPT.fullmatch(raw_stem)
        else ""
    )
    for day, events in sessions.items():
        metadata = {**meta, "stamp": events[0][2] or day}
        item, doc = session_doc(cfg, metadata, client, events, fallback, extra_ids=(stem_id,) if stem_id else ())
        if day:
            item["key"] = day + "-" + item["key"]
        yield item, store.mask_stop_ids(doc, path, cfg, expected_sid if not meta.get("sid") else "")


def _project_moves(cfg, meta, item, text, previous):
    """仅同一路径的旧缓存能证明归属变更。按旧项目重算整份正文摘要，不能只看会话键。"""
    if item.get("revision") or item.get("kind") != "项目" or "_moves" not in cfg:
        return
    root = meta.get("_project_root")
    if not root:
        # 全局转录的存放路径不能证明课题归属。须有明确会话和一致的绝对工作目录证据。
        directories = meta.get("_directories") or {}
        if not meta.get("sid") or not directories or any(not Path(p).is_absolute() for p in directories):
            return
        matches = {_match_project(p, cfg["projects"]) for p in directories}
        if len(matches) != 1 or None in matches:
            return
        root = matches.pop()
        alias = cfg["projects"][root]
        if item["project"] != alias + "-" + store.digest("alias", alias):
            return
    for parent, name in cfg["projects"].items():
        if parent == root or not store.path_is_relative_to(root, parent):
            continue
        old_project = name + "-" + store.digest("alias", name)
        if old_project == item["project"]:
            continue
        old = store.make_path({**item, "project": old_project})
        proof = previous.get(old)
        if proof:
            body = text.replace(f"项目 `{item['project']}`", f"项目 `{old_project}`", 1)
            if store.fingerprint(body.encode("utf8")) != proof:
                proof = None
        proposal = (store.make_path(item), proof)
        moves = cfg["_moves"]
        moves[old] = proposal if moves.get(old, proposal) == proposal else None


def _stop_documents(cfg: dict, issues: list[str], decompress, stop: tuple):
    """处理 on-stop 钩子触发的单会话快速增量采集与同项目轻量文档更新。"""
    path, cwd, client, sid = stop
    path = store.policy_path(path) if path else None
    cwd = store.policy_path(cwd)
    selected = (path and client == "dsh" and cfg.get("include_dsh_headless")
                and _DSH_TRANSCRIPT.fullmatch(path.name))
    if (path and not private_session_tree(path, allow_headless=selected)
            and not any(store.path_is_relative_to(path.absolute(), x) or store.path_is_relative_to(cwd.absolute(), x) for x in cfg["exclude"])):
        if client == "antigravity" and path.name.casefold() == "transcript.jsonl":
            sibling_full = path.with_name("transcript_full.jsonl")
            if (
                not any(store.path_is_relative_to(sibling_full.absolute(), x) for x in cfg["exclude"])
                and _is_valid_agy_full_transcript(sibling_full)
                and store.regular(sibling_full).st_size <= store.core.CODEX_META_MAX_LINE_BYTES
            ):
                path = sibling_full
        allowed = any(store.path_is_relative_to(path.absolute(), r.absolute()) for _, r in roots())
        if selected:
            allowed = allowed or store.path_is_relative_to(path.absolute(), _dsh_home() / "headless-sessions")
        allowed = allowed or any(store.path_is_relative_to(path.absolute(), Path(x) / sub)
                                 for x in cfg["projects"] for sub in
                                 ("sessions", "transcripts", ".codex/sessions", ".codex/archived_sessions",
                                  ".claude/projects", ".dsh/sessions", ".gemini/antigravity/brain"))
        if not allowed or not path.name.casefold().endswith(_EXTENSIONS):
            issues.append("unregistered_source")
        elif store.regular(path).st_size > store.core.CODEX_META_MAX_LINE_BYTES:
            store.mask_stop_ids("", path, cfg, sid)
            issues.append("deferred_to_sync")
        else:
            try:
                meta = {"_directories": {str(cwd): None}}
                yield from _session(path, cfg, client, decompress, meta, issues, sid)
            except _SAFE_FAILURES:
                issues.append("unreadable_transcript")
    matched_cwd = _match_project(cwd, cfg["projects"])
    if matched_cwd is not None:
        yield from _project_docs(Path(matched_cwd), cfg, issues, small=True)


def _documents(cfg, issues, decompress, legacy=None, stop=None, *, cache, available):
    if legacy is not None:
        yield from _legacy(legacy, cfg, issues)
        return
    if stop is not None:
        yield from _stop_documents(cfg, issues, decompress, stop)
        return
    # 数量较大的会话依次处理，不将整台设备的原文汇集在内存中。
    claimed = {}
    sql_seen = {}
    inputs = sorted(cfg["projects"].items()), sorted(cfg["exclude"])
    policy = store.digest("visibility-v12", *inputs)
    prior = cfg.get("_prior_cache", cache)
    present = set()
    for client, path, meta in _transcripts(cfg, issues):
        try:
            key = store.digest(client, os.path.normcase(str(path.absolute())))
            present.add(key)
            before = store.regular(path)
            stat_sig = [before.st_size, before.st_mtime_ns, before.st_ctime_ns]
            prev = cache.get(key, {})
            if prev.get("stat") == stat_sig and isinstance(prev.get("sha256"), str):
                fingerprint = prev["sha256"]
            else:
                flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                with os.fdopen(os.open(store.core.win_fs_path(path), flags), "rb") as raw:
                    if not os.path.samestat(before, os.fstat(raw.fileno())):
                        raise ValueError("source_changed")
                    fingerprint = hashlib.file_digest(raw, "sha256").hexdigest()
            masking = cfg.get("_stop_masks", {}).get(store.stop_mask_key(path))
            visible = policy
            if masking is not None:
                visible = store.digest(visible, masking)
            if (prev.get("sha256") == fingerprint and prev.get("documents")
                    and prev.get("policy") == visible and (client != "codex" or "sql_seen" in prev)
                    and all(available.get(k, {}).get("sha256") == v for k, v in prev["documents"].items())):
                if prev.get("stat") != stat_sig:
                    cache[key] = {**prev, "stat": stat_sig}
                claimed.update(prev["documents"])
                if client == "codex":
                    _sql_merge(sql_seen, prev["sql_seen"])
                continue
            start = len(issues)
            documents = {}
            for doc in _session(path, cfg, client, decompress, meta, issues):
                after = store.regular(path)
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise ValueError("source_changed")
                item, text = doc
                rel = store.make_path(item)
                checksum = store.fingerprint(text.encode("utf8"))
                if rel in claimed:
                    if checksum == claimed[rel]:
                        documents[rel] = checksum
                        continue
                    # 当前目录优先。已有同标识不同正文时，保留后读到的归档副本。
                    item = {**item, "revision": True, "sha256": checksum}
                    rel = store.make_path(item)
                documents[rel] = checksum
                claimed[rel] = checksum
                old = prior.get(key, {})
                if len(issues) == start:
                    _project_moves(cfg, meta, item, text,
                                   old.get("documents", {}) if old.get("sha256") == fingerprint else {})
                yield item, text
            if client == "codex" and meta.get("sid"):
                if meta.get("_denied") or _denied_cwd([meta.get("cwd")], cfg["exclude"]):
                    sql_seen[store.digest("codex", meta["sid"])] = None
                else:
                    _sql_merge(sql_seen, meta.get("_sql_seen"))
            if documents and len(issues) == start:
                cache[key] = {"sha256": fingerprint, "stat": stat_sig, "documents": documents, "policy": visible}
                if client == "codex":
                    cache[key]["sql_seen"] = meta.get("_sql_seen")
        except _SAFE_FAILURES:
            issues.append("unreadable_transcript")
    oc_sessions_docs: dict[str, dict[str, str]] = {}
    for item, text, oc_meta in _opencode_sessions(_opencode_data_dir(), cfg, issues, include_meta=True):
        rel = store.make_path(item)
        checksum = store.fingerprint(text.encode("utf8"))
        sid = oc_meta.get("sid", "")
        oc_key = store.digest("opencode-db", sid) if sid else ""
        if oc_key:
            present.add(oc_key)
        if rel in claimed:
            if checksum == claimed[rel]:
                if oc_key and oc_meta.get("_clean"):
                    oc_sessions_docs.setdefault(oc_key, {})[rel] = checksum
                continue
            item = {**item, "revision": True, "sha256": checksum}
            rel = store.make_path(item)
        claimed[rel] = checksum
        if oc_key and oc_meta.get("_clean"):
            oc_sessions_docs.setdefault(oc_key, {})[rel] = checksum
            old_docs = prior.get(oc_key, {}).get("documents", {})
            _project_moves(cfg, oc_meta, item, text, old_docs)
        yield item, text
    for oc_key, docs_map in oc_sessions_docs.items():
        if docs_map:
            cache[oc_key] = {"documents": docs_map, "policy": policy}
    # 仍有独立现役来源的父项目文档不能按旧副本处理。
    if "_moves" in cfg:
        for old in claimed:
            if old in cfg["_moves"] or "reclassified_to" in available.get(old, {}):
                cfg["_moves"][old] = None
    # 已删除本地转录时，仍可用本机先前验证过的发言摘要去重，不读取已排除的来源。
    if not cfg["exclude"]:
        old_policies = {
            store.digest(label, *inputs)
            for label in (
                "visibility-v6",
                "visibility-v7",
                "visibility-v8",
                "visibility-v9",
                "visibility-v10",
                "visibility-v11",
            )
        }
        previous_docs = cfg.get("_prior_docs", available)
        for key, saved in prior.items():
            old = saved.get("sql_seen")
            if (key not in present and old and old["id"] not in sql_seen
                    and (saved.get("policy") == policy or saved.get("policy") in old_policies)
                    and saved.get("documents")
                    and all(previous_docs.get(k, {}).get("sha256") == v for k, v in saved["documents"].items())):
                # 旧归属不再可靠，只使用可回证的发言计数。新增数据库消息自行判定归属。
                _sql_merge(sql_seen, {**old, "scope": None, "_previous_scope": old["scope"],
                                      "_previous_docs": previous_docs})
                cache[key] = saved
    for item, text in _sql_sessions(roots()[0][1].parent, cfg, issues, sql_seen):
        rel = store.make_path(item)
        legacy = store.make_path({**item, "key": item["key"].replace("sql-", "", 1)})
        if (rel not in available and available.get(legacy, {}).get("sha256") == store.fingerprint(text.encode())):
            continue
        if rel not in claimed:
            yield item, text
    for root in cfg["projects"]:
        yield from _project_docs(Path(root), cfg, issues)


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
    except (ValueError, TypeError, KeyError, RecursionError):
        issues.append("invalid_source_cache")
        return {}


def _sync(state, cfg, decompress, *, dry=False, legacy=None, stop=None, full=False):
    issues = []
    candidates = 0
    written = 0
    pending = 0
    online = store.check_destination(cfg)
    masks = store.safe_path(state / "redactions/stop-masks.json")
    cfg = {**cfg, "_stop_masks": store.load_stop_masks(masks),
           "_mask_path": masks if stop is not None and not dry else None}
    blocked_dsh_home = None if cfg.get("include_dsh_headless") else _dsh_home()
    seen = {}
    cache_path = store.safe_path(state / 'sources.json')
    cache = {}
    available = {}
    if online and stop is None and legacy is None:
        if len(cfg["projects"]) > 1:
            cfg["_moves"] = {}
        if store.core.win_fs_path(cache_path).exists():
            previous = _source_cache(cache_path, issues)
            ledger_docs = dict(store.load_ledger(cfg, store.owner(cfg))['docs'])
            # 离线期间出现 A→B→A 时，云端旧 A 不能替代暂存 B 后的当前快照。
            for rel in store.pending_paths(state):
                ledger_docs[rel] = {}
            if full:
                # 回填仍须重读所有现存原件，旧摘要仅用于证明归属变更和缺源 SQL 去重。
                cfg.update(_prior_cache=previous, _prior_docs=ledger_docs)
            else:
                cache, available = previous, ledger_docs
    for item, text in _documents(cfg, issues, decompress, legacy, stop, cache=cache, available=available):
        rel = store.make_path(item)
        checksum = store.fingerprint(text.encode())
        if rel in seen:
            if seen[rel] != checksum:
                issues.append("duplicate_source_conflict")
            continue
        try:
            if available.get(rel, {}).get('sha256') != checksum:
                store.queue(state, item, text, dry, exclude=cfg["exclude"], blocked_dsh_home=blocked_dsh_home)
        except _SAFE_FAILURES as exc:
            issues.append("pending_excluded" if str(exc) == "excluded_source" else "unreadable_document")
            continue
        # 只有通过当前来源核对的记录才可用于补建清单或确认旧 SQL 暂存。
        seen[rel] = checksum
        candidates += 1
    notes = {"masked_message", "invalid_source_cache", "binary_with_transcript", "no_visible_turns", "dsh_headless_not_selected",
             "sql_unmapped_omitted", "sql_project_unconfirmed"}
    observations = collections.Counter(x for x in issues if x in notes)
    issues = [x for x in issues if x not in notes]
    if not dry:
        if online:
            try:
                written = store.flush(state, cfg, issues, selected=set(seen) if stop or legacy is not None else None,
                                      blocked_dsh_home=blocked_dsh_home,
                                      verified_sql=seen if cfg["exclude"] else None,
                                      verified_sources=seen, rebuild=full and not issues, observations=observations)
                if stop is None and not any(issue.startswith("owner_manifest_") for issue in issues):
                    store.reindex(state, cfg, issues, acknowledge=True, force=full)
                    if legacy is None:
                        # 单份失败不应使其他已校验的会话丢失缓存。下次仍逐项比对来源和清单。
                        store.save(cache_path, cache)
            except _SAFE_FAILURES:
                issues.append("sync_incomplete")
                online = store.check_destination(cfg)
        pending = len(list(store.core.win_fs_path(store.safe_path(state / 'pending')).glob('*.json')))
    result = {"status": 'offline' if not online and not dry else 'partial' if issues else 'ok',
            "observations": dict(observations),
            "dry_run": dry, "discovered": candidates, "written": written, "pending": pending,
            "cloud_visible": online, "issues": dict(collections.Counter(issues))}
    if not online:
        result["offline_reason"] = store.diagnose_offline_reason(cfg)
    if not dry and stop is None:
        store.save(state / 'last.json', {**result, 'at': store.now()})
    return result


def _config(state):
    path = store.safe_path(state / 'config.json')
    if not store.core.win_fs_path(path).exists():
        return None
    cfg = store.read_json(path)
    if (cfg.get("schema") != 1 or type(cfg.get("enabled")) is not bool or
            not isinstance(cfg.get("projects"), dict) or not isinstance(cfg.get("exclude"), list) or
            type(cfg.get("include_dsh_headless", False)) is not bool or
            not isinstance(cfg.get("device"), str) or not isinstance(cfg.get("side"), str) or
            ("library_sha256" in cfg and not (isinstance(cfg["library_sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", cfg["library_sha256"]))) or
            not isinstance(cfg.get("dest"), str) or not cfg["dest"].strip() or "\x00" in cfg["dest"] or
            not Path(cfg["dest"]).is_absolute() or
            not isinstance(cfg.get("library"), str) or not store._HEX.fullmatch(cfg["library"]) or
            any(not isinstance(x, str) or not x.strip() or "\x00" in x for x in cfg["exclude"]) or
            any(not isinstance(k, str) or not k.strip() or "\x00" in k or not isinstance(v, str) or not v.strip()
                for k, v in cfg["projects"].items())):
        raise ValueError("invalid_config")
    store.owner(cfg)
    for alias in cfg["projects"].values():
        store.label(alias)
    if (_overlap(state, Path(cfg['dest'])) or
            any(not Path(p).is_absolute() or _overlap(Path(p), state) or _overlap(Path(p), Path(cfg['dest']))
                for p in cfg['projects'])):
        raise ValueError("unsafe_configuration")
    cfg['exclude'] = sorted({str(store.policy_path(x)) for x in cfg['exclude']})
    return cfg


def _overlap(a, b):
    a, b = store.policy_path(a), store.policy_path(b)
    return store.path_is_relative_to(a, b) or store.path_is_relative_to(b, a)


def _enable(state, args, prev, side):
    dest = store.safe_path(store.policy_path(args.dest))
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
        if not re.fullmatch(r"[0-9A-Fa-f]{64}", _text(requested)):
            raise ValueError("invalid_library_digest")
        if expected and requested.lower() != expected:
            raise ValueError("wrong_library")
        expected = requested.lower()
    if (_overlap(dest, state) or dest == Path.home() or dest == Path(dest.anchor)
            or {p.casefold() for p in dest.parts}.intersection({".codex", ".claude", ".gemini", ".dsh", ".opencode", ".git"})
            or _overlap(dest, headless) or _overlap(dest, opencode_data) or any(_overlap(dest, x) for _, x in roots())):
        raise ValueError("unsafe_destination")
    label = store.label(args.device)
    if len(label) > 28:
        raise ValueError('long_device_label')
    if prev and (prev['alias'] != label or prev['side'] != side):
        raise ValueError("different_device")
    projects = prev['projects'].copy() if prev else {}
    for item in args.project:
        name, sep, folder = item.partition('=')
        if not sep or not folder or len(name) > 28:
            raise ValueError("bad_project")
        root = store.safe_path(store.policy_path(folder))
        if (not store.core.win_fs_path(root).is_dir() or root == Path.home() or root == Path(root.anchor)
                or _overlap(root, state) or _overlap(root, dest) or _overlap(root, headless)
                or _overlap(root, opencode_data)
                or any(_overlap(root, p) for _, p in roots())):
            raise ValueError("unsafe_project")
        projects[str(root)] = store.label(name)
    if any(_overlap(dest, Path(p)) for p in projects):
        raise ValueError("overlapping_destination")
    library = store.enroll(dest, prev.get('library') if prev else None, args.dry_run,
                           expected_sha256=expected)
    cfg = {'schema': 1, 'enabled': True, 'device': prev['device'] if prev else label + '-' + secrets.token_hex(8),
         'alias': label, 'side': side, 'dest': str(dest), 'projects': projects, 'library': library,
         'include_dsh_headless': include,
         'exclude': sorted(set((prev or {}).get('exclude', [])) | {str(store.policy_path(x)) for x in args.exclude})}
    if expected:
        cfg["library_sha256"] = expected
        if not store.check_destination(cfg):
            raise ValueError("wrong_library")
    if not args.dry_run:
        store.save(state / 'config.json', cfg)
    return cfg


def _checked_state() -> Path:
    return store.safe_path(store.state_path())


def run(args, side, decompress):
    if args.action == "since":
        store.validate_since_args(args)
    state = _checked_state()
    if args.action != "init" and not store.core.win_fs_path(store.safe_path(state / "config.json")).is_file():
        return {"status": "skipped", "reason": "not_enabled"}
    dry = bool(getattr(args, 'dry_run', False))
    readonly_action = args.action in ("since", "status")
    def execute():
        cfg = _config(state)
        if args.action == 'init':
            cfg = _enable(state, args, cfg, side)
        if args.action == 'disable' and cfg:
            store.save(state / 'config.json', {**cfg, 'enabled': False})
            return {"status": "disabled"}
        if args.action == 'status' and cfg:
            return store.status(state, cfg)
        if not cfg or not cfg["enabled"]:
            return {"status": "skipped", "reason": "not_enabled"}
        if args.action == 'since':
            return store.since(state, cfg, args)
        if args.action in ('reindex', 'search'):
            issues = []
            online = store.check_destination(cfg)
            initialize = args.action == 'reindex' or not store.core.win_fs_path(state / 'index.sqlite3').is_file()
            count = store.reindex(state, cfg, issues, force=True) if online and initialize else 0
            if args.action == 'search':
                try:
                    data = store.search(state, args)
                except sqlite3.Error:
                    return {
                        'status': 'index_unreadable',
                        'reason': 'index_unreadable',
                        'count': 0,
                        'items': [],
                        'issues': issues,
                        'source': 'local_index',
                    }
                return {'status': 'partial' if issues else 'ok' if online else 'offline',
                        'count': len(data), 'items': data, 'issues': issues, 'source': 'local_index'}
            return {'status': 'partial' if issues else 'ok' if online else 'offline',
                    'indexed': count, 'issues': issues}
        legacy = Path(args.source) if args.action == 'import-legacy' else None
        return _sync(state, cfg, decompress, dry=dry, legacy=legacy, full=args.action in ("init", "backfill"))
    if dry or readonly_action or (not store.core.win_fs_path(state).exists() and args.action != 'init'):
        return execute()
    with store.core.advisory_file_lock(state / 'history.lock', dir_mode=0o700):
        return execute()


def on_stop(path, cwd, client, sid, decompress):
    state = _checked_state()
    if not store.core.win_fs_path(state).is_dir():
        return None
    if client not in _CLIENTS:
        client = 'generic'
    try:
        with store.core.advisory_file_lock(state / 'history.lock', dir_mode=0o700, timeout_sec=0.05):
            # 等锁期间可能已经停用采集或新增排除目录。
            cfg = _config(state)
            if cfg is None:
                return None
            if not cfg['enabled']:
                return {'status': 'skipped', 'total_exported': 0}
            data = _sync(state, cfg, decompress, stop=(path, cwd, client, sid))
            return {**data, "total_exported": data["written"]}
    except TimeoutError:
        return {"status": "skipped", "reason": "lock_busy", "total_exported": 0}

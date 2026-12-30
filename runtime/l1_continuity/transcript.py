# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""三端连续性钩子会话转录与 Codex 只读 SQLite 快照解析。"""
from __future__ import annotations
import collections, contextlib, errno, hashlib, json, ntpath, os, re, stat, sys
from compression import zstd
from pathlib import Path
from typing import Any, Iterable, Iterator
sys.dont_write_bytecode = True
try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core  # type: ignore[no-redef]
ANTIGRAVITY_PRODUCTS: tuple[str, ...] = ("antigravity", "antigravity-ide", "antigravity-cli")
_AGY_PRODUCT_LOG_RE = re.compile(
    r"(?:^|/)\.gemini/(?:antigravity|antigravity-cli|antigravity-ide)/(?:brain|sessions|logs|transcript)(?:/|$)", re.I,
)
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_WIN_RESERVED_SESSION_STEMS = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"{p}{n}" for p in ("COM", "LPT") for n in (*"0123456789", "\u00b9", "\u00b2", "\u00b3")),
})
_AGY_SYSTEM_WRAPPER_RE = re.compile(
    r"The following is a\s*<SYSTEM_MESSAGE>\s*not actually sent by the user\.[^\n]*\n*"
    r"(?:<SYSTEM_MESSAGE\b[^>]*>.*?(?:</SYSTEM_MESSAGE\s*>|\Z))?",
    re.I | re.S,
)
_AGY_SYSTEM_PREFIX_RE = re.compile(
    r"^The following is a\s+not actually sent by the user\.\s*"
    r"It is provided by the system as important information to pay attention to\.?\s*$",
    re.I | re.S,
)
_HOST_BLOCK_RE = re.compile(
    r"""(?!(?<=["'“‘\x60])<[^>\n]*>["'”’\x60])"""
    r"<(think|thinking|analysis|reasoning|ide_opened_file|ide_selection|ide_diagnostics|"
    r"local-command-(?:stdout|stderr|caveat)|system-reminder|task-notification|"
    r"codex_internal_context|turn_aborted|developer_instructions|ADDITIONAL_METADATA|"
    r"USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|environment_context|permissions instructions|"
    r"collaboration_mode|app-context|subagent_notification)\b[^>]*>.*?(?:(</\1\s*>)|\Z)",
    re.I | re.S,
)
_SKILL_BLOCK_RE = re.compile(
    r"(?m)^[ \t]*<skill\b[^>]*>(?:\s*<(?:name|path)\b[\s\S]*?(?:</skill\s*>|\Z)|[\s\S]*?</skill\s*>)", re.I,
)
_CODEX_QUESTION_REPLY_RE = re.compile(
    r"(?m)^[ \t]*<send_user_message_question_reply>\s*([\s\S]*?)\s*</send_user_message_question_reply>[ \t]*$", re.I,
)
_USER_REQ_ENVELOPE_RE = re.compile(r"\A\s*<USER_REQUEST>([\s\S]*)</USER_REQUEST>\s*\Z", re.I)
_USER_REQ_TAG_RE = re.compile(r"<(/?)USER_REQUEST\b[^>]*>", re.I)
_LOW_SIGNAL_PING_RE = re.compile(r"^(?:继续|好|好的|可以|行|收到|没卡死吧|在吗|嗯|ok|yes|go|continue)[!！?？。，,\s]*$", re.I)
_FENCED_BLOCK_RE = re.compile(r"```[^\n]*\n[\s\S]*?```")
_CN_QUOTE_BLOCK_RE = re.compile(r"“([^”]{280,})”")
_EN_QUOTE_BLOCK_RE = re.compile(r'"([^"\n]{280,})"')
_INTERRUPTED_STATUSES = frozenset({
    "aborted", "canceled", "cancelled", "user_canceled", "user_cancelled",
    "interrupted", "failed", "error", "max_tokens", "max_token_budget_exceeded",
    "length", "running", "in_progress", "streaming", "tool_use", "tool_calls",
})
_DELEGATED_AGY_MSG_RE = re.compile(
    r"\[Message\]\s+timestamp=\S+\s+sender=[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b"
)
_REACTIVE_WAKEUP_RE = re.compile(r"\[Message\]\s+timestamp=\S+")
_AGENT_RECEIPT_RE = re.compile(r"\A\s*\[Message\][^\n]*?\bsender=\S+[^\n]*?\bcontent=", re.I)
_SQLITE_MAX_BYTES = 1024 * 1024 * 1024
_ZSTD_MAX_DECOMPRESSED_BYTES = 128 * 1024 * 1024
_MAX_SEEN_STEP_KEYS = 65536
_CODEX_THREAD_SCOPED_TAGS = frozenset({
    "token_usage_record", "turn_context", "world_state", "compacted", "inter_agent_communication_metadata",
})

def valid_session_id(session_id: Any) -> bool:
    if not isinstance(session_id, str): return False
    sid = session_id.strip()
    if not sid or '..' in sid or sid.endswith('.') or (not _SESSION_ID_RE.fullmatch(sid)): return False
    if sid.split('.', 1)[0].upper() in _WIN_RESERVED_SESSION_STEMS: return False
    isreserved = getattr(ntpath, 'isreserved', None); return not (isreserved and isreserved(sid))

def _sha256_utf8(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8', 'surrogatepass')).hexdigest()

def safe_session_key(session_id: Any, transcript_path: Any='') -> str:
    """将会话标识规范化为安全文件名键；缺省时按转录路径取摘要。"""
    sid = str(session_id or '').strip()
    if valid_session_id(sid): return sid
    if sid: return _sha256_utf8(sid)[:16]
    if (tp := str(transcript_path or '').strip()):
        norm_tp = os.path.normcase(os.path.normpath(str(core.strip_win_extended_drive(Path(tp)))))
        return 'tp_' + _sha256_utf8(norm_tp)[:16]
    return 'default'

def is_low_signal_ping(text: str) -> bool:
    s = (text or '').strip(); return bool(s) and len(s) <= 12 and bool(_LOW_SIGNAL_PING_RE.match(s))

def condense_user_instruction(text: str, quote_threshold: int=280) -> str:
    if not isinstance(text, str) or not (out := text.strip()): return ''
    cn_re = _CN_QUOTE_BLOCK_RE if quote_threshold == 280 else re.compile(f'“([^”]{{{max(1, quote_threshold)},}})”')
    en_re = _EN_QUOTE_BLOCK_RE if quote_threshold == 280 else re.compile(f'"([^"\\n]{{{max(1, quote_threshold)},}})"')
    out = _FENCED_BLOCK_RE.sub(lambda m: m[0] if len(m[0]) <= quote_threshold else f'[代码块 {len(m[0])} 字已折叠]', out)
    out = cn_re.sub(lambda m: m[0] if len(m[1]) <= quote_threshold else f'“{m[1][:40]} …[转贴 {len(m[1])} 字已折叠]… {m[1][-30:]}”', out)
    return en_re.sub(lambda m: m[0] if len(m[1]) <= quote_threshold else f'"{m[1][:40]} …[转贴 {len(m[1])} 字已折叠]… {m[1][-30:]}"', out)

@contextlib.contextmanager

def _open_binary(path: Path, flags: int, mode: str='rb') -> Iterator[Any]:
    fd = os.open(path, flags)
    try:
        with os.fdopen(fd, mode, closefd=False) as fp:
            yield fp
    finally: os.close(fd)

def _explicit_transcript_str(payload: dict[str, Any]) -> str:
    return next((s for k in ('transcriptPath', 'transcript_path', 'transcript') if isinstance((v := payload.get(k)), str) and (s := v.strip())), '')

def _is_agy_hint_payload(payload: dict[str, Any], client: str='') -> bool:
    return client == 'antigravity' or any((payload.get(k) for k in ('hookEventName', 'workspacePaths', 'artifactDirectoryPath', 'artifact_directory_path')))

def _system_row_text(row: dict[str, Any]) -> str:
    msg = row.get('message'); pay = row.get('payload'); sys_msg = row.get('systemMessage')
    parts = [_all_raw_text(row.get('content')), _all_raw_text(msg), _all_raw_text(row.get('text')), _all_raw_text(sys_msg), _all_raw_text(pay)]
    return '\n'.join((p for p in parts if p))

def _is_delegated_first_row(row: Any) -> bool:
    if not isinstance(row, dict) or row.get('step_index', 0) not in (0, '0'): return False
    msg = row.get('message') if isinstance(row.get('message'), dict) else {}
    kind = str(row.get('type') or msg.get('type') or '').strip().upper()
    if kind not in ('SYSTEM_MESSAGE', 'CORTEX_STEP_TYPE_SYSTEM_MESSAGE'): return False
    return bool(_DELEGATED_AGY_MSG_RE.search(_system_row_text(row)))
_OVERSIZED_FIRST_LINE = b'\x00'

def _check_first_stream_line_not_delegated(start: int, end: int, raw_line: bytes, *, first_unseen: bool=False) -> None:
    if start != 0 and (not first_unseen): return
    if not raw_line and end > start: raise OSError('oversized first transcript row')
    if raw_line.strip():
        with contextlib.suppress(ValueError, RecursionError):
            if _is_delegated_first_row(json.loads(raw_line.decode('utf-8', errors='replace'))): raise OSError('delegated transcript')

def is_delegated_agy_transcript(path: Path | None, *, _status: dict[str, Any] | None=None, _expect_exists: bool=False, _verified_out: list[tuple[Path, os.stat_result]] | None=None) -> bool:
    """读取首行判定 Antigravity 转录是否为委托子会话。"""
    if path is None: return False
    lstat_box: list[os.stat_result] = []
    target = resolve_transcript_target(path, _status=_status, _expect_exists=_expect_exists, _lstat_out=lstat_box)
    if target is None or not lstat_box: return False
    st, fs_target = (lstat_box[0], core.win_fs_path(target))
    def _non_delegated() -> bool:
        if _verified_out is not None: _verified_out.append((target, opened))
        return False
    try:
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        with _open_binary(fs_target, flags) as raw, contextlib.ExitStack() as stack:
            opened = os.fstat(raw.fileno())
            if not os.path.samestat(opened, st) or not stat.S_ISREG(opened.st_mode):
                if _status is not None: _status['read_failed'] = True
                return False
            fp = stack.enter_context(zstd.open(raw, 'rb')) if _is_zstd_transcript(target) else raw
            while (line := fp.readline(core.CODEX_META_HEAD_BYTES + 1)):
                if len(line) > core.CODEX_META_HEAD_BYTES and (not line.endswith(b'\n')):
                    if _status is not None: _status['read_failed'] = True
                    return False
                if line.strip(): break
            else: return _non_delegated()
    except (OSError, EOFError, zstd.ZstdError):
        if _status is not None: _status['read_failed'] = True
        return False
    try:
        row = json.loads(line.decode('utf-8', errors='replace'))
    except (ValueError, RecursionError): return _non_delegated()
    return True if _is_delegated_first_row(row) else _non_delegated()

def _is_reactive_wakeup_row(row: dict[str, Any]) -> bool:
    msg = row.get('message') if isinstance(row.get('message'), dict) else {}
    if str(row.get('type') or msg.get('type') or '').strip().upper() not in ('SYSTEM_MESSAGE', 'CORTEX_STEP_TYPE_SYSTEM_MESSAGE'):
        return False
    return bool(_REACTIVE_WAKEUP_RE.search(_system_row_text(row)))

def is_subagent_payload(payload: dict[str, Any], *, client: str='', workspace: Path | None=None, gemini_home: Path | None=None, _status: dict[str, Any] | None=None, _resolved_tp: list[tuple[Path, os.stat_result]] | None=None) -> bool:
    path_raw = _explicit_transcript_str(payload); source = payload.get('source')
    conv_id, root_id = (str(payload.get('conversationId') or '').strip(), str(payload.get('rootConversationId') or '').strip())
    if conv_id and root_id and (conv_id != root_id) or any((payload.get(k) for k in ('agent_id', 'agentId', 'parentConversationId', 'workflowId', 'swarmId', 'isSidechain', 'is_sidechain'))) or (isinstance(source, dict) and bool(source.get('subagent'))) or ('subagents' in re.split('[\\\\/]', path_raw.casefold())):
        return True
    if path_raw: return is_delegated_agy_transcript(Path(path_raw), _status=_status, _verified_out=_resolved_tp)
    if _is_agy_hint_payload(payload, client):
        tp = resolve_payload_transcript_path(payload, client='antigravity', workspace=workspace, gemini_home=gemini_home, _status=_status)
        if tp is not None: return is_delegated_agy_transcript(tp, _status=_status, _expect_exists=True, _verified_out=_resolved_tp)
    return False

def _is_single_user_request_envelope(inner: str) -> bool:
    depth = min_depth = 0
    for m in _USER_REQ_TAG_RE.finditer(inner):
        depth += -1 if m.group(1) else 1; min_depth = min(min_depth, depth)
    return not (min_depth < 0 and depth == 0)

def _strip_host_block(match: re.Match[str]) -> str:
    if match[1].casefold() == 'system_message' and (not match[2]):
        start = match.string.rfind('\n', 0, match.start()) + 1; prefix = match.string[start:match.start()]
        if prefix.strip() and (not _CARD_LABEL_RE.fullmatch(prefix)): return match[0]
    return ''

def _format_codex_question_reply(match: re.Match[str]) -> str:
    if not (inner := match.group(1).strip()): return ''
    try:
        parsed = json.loads(inner)
    except (ValueError, RecursionError): return inner
    items = [parsed] if isinstance(parsed, dict) else parsed if isinstance(parsed, list) else []; lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict): continue
        q = str(item.get('question') or item.get('header') or item.get('prompt') or '').strip()
        raw = item.get('answer') if 'answer' in item else item.get('answers')
        ans = '；'.join((str(x).strip() for x in raw if x is not None and str(x).strip())) if isinstance(raw, list) else str(raw if raw is not None else '').strip()
        if ans: lines.append(f'Q{idx}: {q}\nA{idx}: {ans}' if q else f'A{idx}: {ans}')
    return '\n'.join(lines)

def clean_user_text(raw: Any) -> str:
    """提取用户输入文本，剥离宿主注入块与答复信封。"""
    if not isinstance(raw, str): return ''
    text = raw.replace('\r\n', '\n').replace('\r', '\n')
    text = _HOST_BLOCK_RE.sub(_strip_host_block, _SKILL_BLOCK_RE.sub('', _AGY_SYSTEM_WRAPPER_RE.sub('', text))).strip()
    m = _USER_REQ_ENVELOPE_RE.match(text)
    if m and _is_single_user_request_envelope(m.group(1)):
        text = _HOST_BLOCK_RE.sub(_strip_host_block, _SKILL_BLOCK_RE.sub('', m.group(1))).strip()
    text = _CODEX_QUESTION_REPLY_RE.sub(_format_codex_question_reply, text).strip()
    if not text or _AGY_SYSTEM_PREFIX_RE.fullmatch(text) or _AGENT_RECEIPT_RE.match(text): return ''
    if text.startswith(('# AGENTS.md instructions', '<!-- user-guard:managed:start -->', 'Side conversation boundary.')): return ''
    return text

def _blocks_to_text(content: Any) -> str:
    if isinstance(content, str): return content
    if not isinstance(content, list): return ''
    parts: list[str] = []
    for item in content:
        if isinstance(item, str): parts.append(item)
        elif isinstance(item, dict) and (not (item.get('thought') or item.get('hidden') or item.get('isHidden') or item.get('is_hidden'))):
            if str(item.get('type') or 'text').lower() in ('text', 'input_text', 'output_text') and isinstance(item.get('text'), str):
                parts.append(item['text'])
    return '\n'.join(parts)

def _message_records(row: dict[str, Any]):
    for obj in (row, row.get('payload'), row.get('message'), row.get('userInput'), row.get('plannerResponse')):
        if isinstance(obj, dict):
            yield obj
            for key in ('metadata', 'internal_chat_message_metadata_passthrough'):
                if isinstance(obj.get(key), dict):
                    yield obj[key]; nested = obj[key].get('internal_chat_message_metadata_passthrough')
                    if key == 'metadata' and isinstance(nested, dict): yield nested

def _hidden_or_delegated(obj: dict[str, Any]) -> bool:
    source = obj.get('source')
    return any((obj.get(k) for k in ('isMeta', 'is_meta', 'isSidechain', 'is_sidechain', 'isCompactSummary', 'is_compact_summary', 'hidden', 'is_hidden', 'isHidden', 'agent_id', 'agentId', 'parentConversationId', 'workflowId', 'swarmId'))) or (isinstance(source, dict) and source.get('subagent') not in (None, False, '')) or str(obj.get('visible')).strip().casefold() in {'0', 'false', 'off', 'no'} or (str(obj.get('visibility')).strip().casefold() in {'hidden', 'internal', 'private'}) or (str(obj.get('channel')).strip().casefold() in {'analysis', 'thinking', 'reasoning', 'internal'}) or (str(obj.get('thought')).strip().casefold() in {'true', '1'})
_EXCLUDED_ORIGIN_TOKENS = frozenset({'agent', 'subagent', 'assistant', 'model', 'system', 'developer', 'tool', 'hook', 'reasoning', 'thinking', 'analysis', 'system_message', 'tool_result', 'output_text', 'tool_response', 'tool_call', 'function_call_output', 'custom_tool_call_output', 'planner_response', 'model_response', 'generic', 'server_tool_result', 'agent_message', 'agentmessage', 'agent_reasoning', 'agentreasoning', 'commandexecution', 'mcptoolcall', 'subagentactivity'})

def _user_origin(obj: dict[str, Any]) -> bool:
    if _hidden_or_delegated(obj) or str(obj.get('role') or '').strip().casefold() not in ('', 'user', 'human'): return False
    if any((k in obj for k in ('functionCall', 'toolResult', 'tool_result', 'toolResponse', 'tool_response'))): return False
    for key in ('source', 'author', 'type', 'sender'):
        value = obj.get(key); values = (value.get('type'), value.get('role')) if isinstance(value, dict) else (value,)
        if any((str(v or '').strip().casefold().removeprefix('cortex_step_type_') in _EXCLUDED_ORIGIN_TOKENS for v in values)):
            return False
    return True

def _user_body(raw: Any, row: dict[str, Any], session_id: str | frozenset[str]='') -> str:
    sid = _declared_session(row)
    if sid is None or not _same_session(row, session_id): return ''
    sub_scope: str | frozenset[str] = session_id if session_id and (not isinstance(session_id, str)) else sid or session_id
    origins: list[list[Any]] = []; kind_lists: list[list[Any]] = []
    for obj in _message_records(row):
        if not _user_origin(obj): return ''
        for meta_k, bucket in (('content_item_metadata', origins), ('content_item_kinds', kind_lists)):
            if meta_k in obj:
                entries = obj[meta_k]
                if not isinstance(raw, list) or not isinstance(entries, list) or len(raw) != len(entries): return ''
                bucket.append(entries)
    parts: list[str] = []
    for i, block in enumerate(raw if isinstance(raw, list) else [raw]):
        if isinstance(block, dict):
            if block.get('type') not in (None, 'input_text', 'text') or block.get('thought') or (not _same_session(block, sub_scope)) or (not all((_user_origin(obj) for obj in _message_records(block)))):
                continue
            block = block.get('text', block.get('content'))
        if not isinstance(block, str) or any((not str(kinds[i] or '').startswith('user') for kinds in kind_lists)): continue
        for entries in origins:
            entry = entries[i]; origin = entry.get('provenance') if isinstance(entry, dict) else None
            if not isinstance(origin, dict) or origin.get('type') != 'user' or (not all((_same_session(item, sub_scope) and all((_user_origin(obj) for obj in _message_records(item))) for item in (entry, origin)))):
                break
        else: parts.append(block)
    return '\n'.join(parts)

def submitted_user_text(payload: dict[str, Any]) -> str:
    for ui in (payload.get('userInput'), payload.get('message')):
        if isinstance(ui, dict):
            return clean_user_text(_user_body(ui.get('items') or ui.get('content') or ui.get('text') or ui.get('prompt'), payload))
    for key in ('prompt', 'user_prompt', 'userPrompt', 'message', 'text', 'lastUserInput'):
        val = payload.get(key)
        if isinstance(val, (str, list)) and val and (cleaned := clean_user_text(_user_body(val, payload))): return cleaned
    return ''
_AUXILIARY_STEP_TYPES = frozenset({'checkpoint', 'cortex_step_type_checkpoint', 'system_message', 'cortex_step_type_system_message'})

def _is_auxiliary_row(row: dict[str, Any], *, include_host_steps: bool=True) -> bool:
    if any((_hidden_or_delegated(obj) for obj in _message_records(row))): return True
    kind = str(row.get('type') or '').strip().casefold()
    return kind.startswith('api-request') or (include_host_steps and kind in _AUXILIARY_STEP_TYPES)
_QUESTION_CARD_NAMES = frozenset({'ask_question', 'askuserquestion', 'request_user_input', 'request_user_input_async', 'ask_user', 'askuser', 'ask_user_question', 'ask_followup_question', 'askfollowupquestion', 'request_user_decision', 'question'})
_CARD_CANCEL_TOKENS = frozenset({'cancelled', 'canceled', 'user_canceled', 'user_cancelled', 'skipped'})
_CARD_INCOMPLETE_TOKENS = _CARD_CANCEL_TOKENS | {'failed', 'error', 'aborted', 'interrupted'}
_CARD_LABEL_RE = re.compile('(?mi)^[ \\t]*([QA])([1-9][0-9]*)[ \\t]*[:：][ \\t]*')

def is_antigravity_session_log_path(raw_path: Path | str) -> bool:
    norm = str(raw_path or '').strip().replace('\\', '/')
    if not norm or '..' in norm.split('/'): return False
    if _AGY_PRODUCT_LOG_RE.search(norm): return True
    low = norm.casefold()
    return False if '/.gemini/' in '/' + low else any((f'/{prod}/' in low and low.endswith(('/transcript.jsonl', '/transcript_full.jsonl')) for prod in ANTIGRAVITY_PRODUCTS))

def resolve_workspace_cwd(payload: dict[str, Any], *, plugin_root: Path | None=None, _status: dict[str, Any] | None=None) -> Path | None:
    """解析安全本地工作区目录。"""
    def _fail() -> None:
        if _status is not None: _status['read_failed'] = True
    excluded: set[str] = set()
    if plugin_root is not None:
        for p in (plugin_root, plugin_root / 'hooks'):
            with contextlib.suppress(OSError, RuntimeError, ValueError):
                excluded.add(os.path.normcase(str(core.strip_win_extended_drive(Path(p)).expanduser().resolve())))
    def _is_plugin_dir(cand: Path) -> bool:
        if not excluded: return False
        with contextlib.suppress(OSError, RuntimeError, ValueError):
            return os.path.normcase(str(core.strip_win_extended_drive(cand).resolve())) in excluded
        return os.path.normcase(str(cand)) in excluded
    def _parse_cand(raw_val: Any) -> tuple[Path | None, bool]:
        if not isinstance(raw_val, str) or not (s := raw_val.strip()) or (not core.is_safe_path_string(s)): return (None, False)
        try:
            cand = core.strip_win_extended_drive(Path(s)).expanduser().absolute()
        except OSError:
            _fail(); return (None, True)
        except (RuntimeError, ValueError): return (None, False)
        if not core.is_safe_local_path(cand) or _is_plugin_dir(cand): return (None, False)
        return (cand, False)
    for list_key in ('workspacePaths', 'workspace_paths', 'workspaceRoots', 'workspace_roots'):
        for item in payload.get(list_key) if isinstance(payload.get(list_key), list) else ():
            cand, aborted = _parse_cand(item)
            if aborted: return None
            if cand is not None and core.win_fs_path(cand).is_dir(): return cand
    fallback_nonexistent: Path | None = None
    for scalar_key in ('cwd', 'workspace', 'projectDir'):
        cand, aborted = _parse_cand(payload.get(scalar_key))
        if aborted: return None
        if cand is None: continue
        if core.win_fs_path(cand).is_dir(): return cand
        if fallback_nonexistent is None and (not os.path.lexists(core.win_fs_path(cand))): fallback_nonexistent = cand
    if fallback_nonexistent is not None: return fallback_nonexistent
    try:
        cur = core.strip_win_extended_drive(Path(os.getcwd())).expanduser().absolute()
        if core.is_safe_local_path(cur) and (not _is_plugin_dir(cur)): return cur
    except OSError: _fail()
    except (RuntimeError, ValueError): pass
    return None

def _clean_candidate_root(raw_path: str | Path | None, *, _status: dict[str, Any] | None=None) -> Path | None:
    if not raw_path or not core.is_safe_path_string(raw_path): return None
    is_rel = True
    try:
        clean = core.strip_win_extended_drive(Path(raw_path))
        if not core.is_safe_path_string(clean) or '..' in clean.parts: return None
        exp = clean.expanduser()
        if os.name != 'nt' and core._WIN_DRIVE_ABS_RE.match(str(exp)): return None
        is_rel = not exp.is_absolute(); target = exp.absolute()
    except OSError as exc:
        if (is_rel or not _is_missing_path_error(exc)) and _status is not None: _status['read_failed'] = True
        return None
    except (RuntimeError, ValueError): return None
    if not core.is_safe_path_string(target) or str(target).startswith(('//', '\\\\')) or '..' in target.parts: return None
    return target

def _resolve_default_dot_home(explicit: str | Path | None, env_key: str, dot_name: str, _status: dict[str, Any] | None) -> Path | None:
    src: str | Path | None = explicit if explicit is not None else os.environ.get(env_key, '').strip()
    if src: return _clean_candidate_root(src, _status=_status)
    try:
        return _clean_candidate_root(Path.home() / dot_name, _status=_status)
    except OSError as exc:
        if not _is_missing_path_error(exc) and _status is not None: _status['read_failed'] = True
    except (RuntimeError, ValueError): pass
    return None

def discover_antigravity_transcript(session_id: str, *, artifact_dir: str='', workspace: Path | None=None, gemini_home: Path | None=None, _status: dict[str, Any] | None=None) -> Path | None:
    """按产品目录定位会话转录文件。"""
    def _fail() -> None:
        if _status is not None: _status['read_failed'] = True
    def _probe_list(cands: Iterable[Path]) -> tuple[Path | None, bool]:
        for cand in cands:
            cand_status: dict[str, Any] = {}
            if (resolved := resolve_transcript_target(cand, _status=cand_status)) is not None: return (resolved, False)
            if cand_status.get('read_failed'):
                _fail(); return (None, True)
        return (None, False)
    root_status: dict[str, Any] = {}
    adir = _clean_candidate_root(artifact_dir.strip(), _status=root_status) if artifact_dir else None
    if root_status.get('read_failed'):
        _fail(); return None
    if adir is not None:
        adir_rels = ('.system_generated/logs/transcript_full.jsonl', '.system_generated/logs/transcript.jsonl', '.system_generated/transcript_full.jsonl', '.system_generated/transcript.jsonl', 'transcript_full.jsonl', 'transcript.jsonl')
        hit, aborted = _probe_list([*(adir / r for r in adir_rels), adir.parent / 'transcript.jsonl'])
        if hit is not None or aborted: return hit
    if not valid_session_id(session_id): return None
    roots: list[Path] = []; ws_clean = _clean_candidate_root(workspace, _status=root_status) if workspace is not None else None
    if root_status.get('read_failed'):
        _fail(); return None
    if ws_clean is not None: roots.append(ws_clean / '.gemini')
    clean_gh = _resolve_default_dot_home(gemini_home, 'GEMINI_HOME', '.gemini', root_status)
    if root_status.get('read_failed'):
        _fail(); return None
    if clean_gh is not None: roots.append(clean_gh)
    prod_rels = (f'brain/{session_id}/.system_generated/logs/transcript_full.jsonl', f'brain/{session_id}/.system_generated/logs/transcript.jsonl', f'brain/{session_id}/transcript.jsonl', f'sessions/{session_id}.jsonl', f'logs/{session_id}.jsonl', f'{session_id}/transcript.jsonl')
    return _probe_list((g_root / prod / rel for g_root in roots for prod in ANTIGRAVITY_PRODUCTS for rel in prod_rels))[0]

def resolve_payload_transcript_path(payload: dict[str, Any], *, client: str='', workspace: Path | None=None, gemini_home: Path | None=None, _status: dict[str, Any] | None=None) -> Path | None:
    if (tp_raw := _explicit_transcript_str(payload)): return resolve_transcript_target(Path(tp_raw), _status=_status)
    if not _is_agy_hint_payload(payload, client): return None
    sid = _declared_session(payload) or ''
    adir = str(payload.get('artifactDirectoryPath') or payload.get('artifact_directory_path') or '').strip()
    if not sid and (not adir): return None
    return discover_antigravity_transcript(sid, artifact_dir=adir, workspace=workspace, gemini_home=gemini_home, _status=_status)

def extract_assistant_output(payload: dict[str, Any], *, client: str='antigravity') -> str:
    for raw in (payload.get('finalModelOutput'), payload.get('last_assistant_message') if client in ('codex', 'claude') else None):
        if isinstance(raw, str) and raw.strip(): return raw.strip()
        if isinstance(raw, list) and raw and (txt := _blocks_to_text(raw).strip()): return txt
    if (tp := resolve_payload_transcript_path(payload, client=client)) is not None:
        return inspect_last_assistant_turn(tp, _declared_session(payload) or '', _path_verified=True)[0]
    return ''

def _extract_row_step_index(row: dict[str, Any]) -> int | None:
    raw = row.get('step_index')
    if type(raw) is int and raw >= 0: return raw
    if isinstance(raw, str) and len((s := raw.strip())) <= 20 and s.isascii() and s.isdigit(): return int(s, 10)
    return None
_CARD_RUNNING_TOKENS = frozenset({'running', 'in_progress', 'pending', 'started', 'streaming'})

def _card_row_running(obj: dict[str, Any]) -> bool:
    return any((str(obj.get(k) or '').strip().casefold() in _CARD_RUNNING_TOKENS for k in ('status', 'state')))

def _card_row_failed(obj: dict[str, Any]) -> bool:
    return any((obj.get(k) for k in ('isError', 'is_error', 'error', 'cancelled', 'canceled', 'aborted'))) or obj.get('success') is False or any((str(obj.get(k) or '').strip().casefold() in _CARD_INCOMPLETE_TOKENS for k in ('status', 'state')))

def _card_call_id(*objs: dict[str, Any], allow_id: bool=False) -> str | None:
    fields = ('tool_call_id', 'toolCallId', 'call_id', 'callId', 'tool_use_id')
    vals = [obj[k] for obj in objs if isinstance(obj, dict) for k in fields if k in obj]
    if allow_id and objs and isinstance(objs[-1], dict) and ('id' in objs[-1]): vals.append(objs[-1]['id'])
    if not vals: return ''
    return vals[0] if all((isinstance(v, str) and v and (v.strip() == v == vals[0]) for v in vals)) else None

def _card_entry_names(obj: dict[str, Any]) -> list[str]:
    fn = obj.get('function'); raw_names = [obj[k] for k in ('name', 'toolName', 'tool_name', 'tool') if k in obj]
    if isinstance(fn, dict) and 'name' in fn: raw_names.append(fn['name'])
    return [item.strip().rsplit(':', 1)[-1].rsplit('.', 1)[-1].casefold() if isinstance(item, str) and item.strip() else '' for item in raw_names]
_ASCII_QID_RE = re.compile('^[A-Za-z0-9_.-]+$')
_CARD_RES_KEYS = ('toolOutput', 'tool_output', 'toolResponse', 'tool_response', 'toolResult', 'tool_result')
_CARD_ALL_OUT_KEYS = (*_CARD_RES_KEYS, 'output', 'result')

def _norm_qstem(text: str) -> str:
    return ' '.join(text.split()).casefold()

def _parse_text_card_items(raw_content: Any, _sig_meta: list[tuple[str, str]] | None=None, _q_metas: tuple[dict[str, str], ...] | list[dict[str, str]]=()) -> list[dict[str, Any]]:
    if not isinstance(raw_content, str): return []
    body = clean_user_text(raw_content)
    for label in ('Created At:', 'Completed At:', 'Duration:'):
        if body.startswith(label): body = body.partition('\n')[2].lstrip()
    labels = list(_CARD_LABEL_RE.finditer(body))
    if not labels or labels[0].start() != 0: return []
    items: list[dict[str, Any]] = []; metas: list[tuple[str, str]] = []; idx, expected_num, n_labels = (0, 1, len(labels))
    while idx < n_labels:
        kind = labels[idx].group(1).upper()
        if labels[idx].group(2) != str(expected_num): return []
        question = ''
        if kind == 'Q':
            if idx + 1 >= n_labels or labels[idx + 1].group(1).upper() != 'A' or labels[idx + 1].group(2) != str(expected_num):
                return []
            question = body[labels[idx].end():labels[idx + 1].start()].strip()
            if not question: return []
            idx += 1
        elif kind != 'A': return []
        answer = body[labels[idx].end():labels[idx + 1].start() if idx + 1 < n_labels else len(body)].rstrip()
        if not answer or answer[0].isspace() or answer.casefold() in _CARD_INCOMPLETE_TOKENS: return []
        meta = _q_metas[expected_num - 1] if expected_num - 1 < len(_q_metas) else {}
        m_q = meta.get('question', ''); same_q = not (question and m_q and (_norm_qstem(question) != _norm_qstem(m_q)))
        q_s = question or m_q; hdr_s = meta.get('header', '') if same_q else ''; sig_id = meta.get('id', '') if same_q else ''
        qid = sig_id or f'q{expected_num}'
        items.append({'id': qid, 'header': hdr_s, 'question': q_s, 'selected': [answer], 'notes': ''})
        metas.append((sig_id, _norm_qstem(q_s or hdr_s))); expected_num += 1; idx += 1
    if _sig_meta is not None: _sig_meta.extend(metas)
    return items

def _normalize_selected_list(raw_sel: Any) -> list[str]:
    if isinstance(raw_sel, list): return [str(x).strip() for x in raw_sel if x is not None and str(x).strip()]
    return [raw_sel.strip()] if isinstance(raw_sel, str) and raw_sel.strip() else []

def _valid_card_item(qid: str, header: str, question: str, selected: list[str], notes: str) -> dict[str, Any] | None:
    if any((s.casefold() in _CARD_INCOMPLETE_TOKENS for s in selected)) or (not selected and (not notes)): return None
    return {'id': qid, 'header': header, 'question': question, 'selected': selected, 'notes': notes}

def _parse_qlist(q_list: list[Any]) -> list[dict[str, str]]:
    return [{'id': (rid := str(q.get('id') or '').strip()) or f'q{i}', 'raw_id': rid, 'header': str(q.get('header') or '').strip(), 'question': str(q.get('question') or q.get('prompt') or '').strip()} if isinstance(q, dict) else {'id': '', 'raw_id': '', 'header': '', 'question': ''} for i, q in enumerate(q_list, 1)]

def _extract_card_input_metas(*objs: Any) -> list[dict[str, str]]:
    srcs: list[Any] = []
    for o in objs:
        if isinstance(o, dict):
            srcs.extend((o.get('toolInput'), o.get('tool_input'), o.get('input'), o.get('askQuestion'), _tool_call_entry_args(o)))
            for k in ('toolCall', 'tool_call'):
                if isinstance((tc := o.get(k)), dict): srcs.extend((_tool_call_entry_args(tc), tc))
            if isinstance(o.get('questions'), list) or (not any((k in o for k in _CARD_ALL_OUT_KEYS)) and any((o.get(k) for k in ('question', 'prompt', 'header')))): srcs.append(o)
    for s in srcs:
        if isinstance(s, str) and s.lstrip().startswith('{'):
            with contextlib.suppress(ValueError, RecursionError): s = json.loads(s)
        if isinstance(s, dict) and (ql := (s['questions'] if isinstance(s.get('questions'), list) else ([s] if any((s.get(k) for k in ('question', 'prompt', 'header'))) else []))):
            return _parse_qlist(ql)
    return []

def _match_list_qmeta(qm: list[dict[str, str]], idx: int, eq: str, eh: str, used: set[int]) -> dict[str, str]:
    cm = qm[idx] if idx < len(qm) else {}
    if not (eq or eh): return cm
    nq, nh, oi = _norm_qstem(eq), _norm_qstem(eh), (*([idx] if idx < len(qm) else ()), *(j for j in range(len(qm)) if j != idx))
    stems = [(_norm_qstem(m.get('question', '')), _norm_qstem(m.get('header', ''))) for m in qm]
    for st, uo in ((1, 1), (1, 0), (0, 1), (0, 0)):
        for j in oi:
            if uo and j in used: continue
            mq, mh = stems[j]
            if (not nq or mq == nq or (not st and not mq)) and (not nh or mh == nh or (not st and not mh)) and ((nq and nq in ((mq,) if st else (mq, mh))) or (nh and nh in ((mh,) if st else (mq, mh)))):
                used.add(j); return qm[j]
    return {} if idx in used or str(cm.get('question') or cm.get('header') or '').strip() else cm

def extract_question_card_answers(obj: dict[str, Any], _sig_meta: list[tuple[str, str]] | None=None, _q_inputs: Iterable[dict[str, str]]=()) -> list[dict[str, Any]]:
    """提取结构化与多题提问卡用户答复。"""
    if not isinstance(obj, dict) or _card_row_failed(obj) or _card_row_running(obj): return []
    own_m = _extract_card_input_metas(obj); base_m = own_m or [dict(m) for m in _q_inputs if isinstance(m, dict)]
    for out_src in (*(obj.get(k) for k in _CARD_ALL_OUT_KEYS), obj):
        if isinstance(out_src, str) and out_src.lstrip().startswith(('{', '[')):
            try: out_src = json.loads(out_src)
            except (ValueError, RecursionError): continue
        if isinstance(out_src, list): out_src = {'answers': out_src}
        if isinstance(out_src, str):
            txt_meta: list[tuple[str, str]] = []
            if (parsed_txt := _parse_text_card_items(out_src, txt_meta, base_m)):
                if _sig_meta is not None: _sig_meta.extend(txt_meta)
                return parsed_txt
            continue
        if not isinstance(out_src, dict): continue
        if out_src is not obj and (_card_row_failed(out_src) or _card_row_running(out_src)): return []
        q_meta_by_idx = own_m or (_parse_qlist(out_src['questions']) if isinstance(out_src.get('questions'), list) and out_src['questions'] else base_m)
        q_meta_by_id = {m['id']: m for m in q_meta_by_idx if m.get('id')}
        raw_amap = out_src.get('answerMap') if isinstance(out_src.get('answerMap'), dict) else out_src.get('answer_map')
        ans_map = raw_amap if isinstance(raw_amap, dict) else {}; raw_answers = out_src.get('answers')
        bad_qids: set[str] = set(); saw_cancel = False
        if isinstance(raw_answers, list) and raw_answers:
            extracted: list[dict[str, Any]] = []; ext_meta: list[tuple[str, str]] = []; used_m: set[int] = set()
            for idx, entry in enumerate(raw_answers):
                if not isinstance(entry, dict): continue
                eid = str(entry.get('id') or '').strip()
                e_q = str(entry.get('question') or entry.get('prompt') or '').strip(); e_h = str(entry.get('header') or '').strip()
                meta = q_meta_by_id.get(eid, {}) if eid else _match_list_qmeta(q_meta_by_idx, idx, e_q, e_h, used_m)
                if eid and meta in q_meta_by_idx: used_m.add(q_meta_by_idx.index(meta))
                qid = eid or str(meta.get('id') or f'q{idx + 1}')
                if _card_row_failed(entry) or _card_row_running(entry):
                    saw_cancel = True; (bad_qids.add(qid) if qid else None); continue
                direct_sel = _normalize_selected_list(entry.get('selected', entry.get('answer', entry.get('answers'))))
                if any((s.casefold() in _CARD_INCOMPLETE_TOKENS for s in direct_sel)):
                    saw_cancel = True; (bad_qids.add(qid) if qid else None); continue
                selected = direct_sel or (_normalize_selected_list(ans_map.get(qid)) if qid in ans_map and qid not in bad_qids else [])
                notes = str(entry.get('notes') or entry.get('note') or entry.get('comment') or '').strip()
                hdr_s, q_s = (str(e_h or meta.get('header') or '').strip(), str(e_q or meta.get('question') or '').strip())
                if (item := _valid_card_item(qid, hdr_s, q_s, selected, notes)):
                    extracted.append(item); ext_meta.append((eid or meta.get('id', ''), _norm_qstem(str(meta.get('question') or q_s or hdr_s))))
            if extracted: (_sig_meta.extend(ext_meta) if _sig_meta is not None else None); return extracted
            if saw_cancel: return []
        dict_map = raw_answers if isinstance(raw_answers, dict) else ans_map if not bad_qids else {k: v for k, v in ans_map.items() if k not in bad_qids}
        if isinstance(dict_map, dict) and dict_map:
            ext_map: list[dict[str, Any]] = []; map_meta: list[tuple[str, str]] = []; d_cancel = False
            ordered: dict[str, dict[str, str]] = {}
            for meta in q_meta_by_idx:
                for cand in (meta['id'], meta['question'], meta['header']):
                    if not cand: continue
                    cn = _norm_qstem(cand)
                    hit = cand if cand in dict_map else next((dk for dk in dict_map if isinstance(dk, str) and (dk.strip() == cand if cand == meta['id'] else cn and _norm_qstem(dk) == cn)), '')
                    if hit and (hit not in ordered) and (q_meta_by_id.get(hit.strip(), meta) is meta): ordered[hit] = meta; break
            for k in dict_map:
                if isinstance(k, str): ordered.setdefault(k, {})
            for k, meta in ordered.items():
                val, notes = (dict_map[k], '')
                if isinstance(val, dict):
                    if _card_row_failed(val) or _card_row_running(val): d_cancel = True; continue
                    selected = _normalize_selected_list(val.get('selected', val.get('answer', val.get('answers'))))
                    notes = str(val.get('notes') or val.get('note') or '').strip()
                else: selected = _normalize_selected_list(val)
                if any((s.casefold() in _CARD_INCOMPLETE_TOKENS for s in selected)): d_cancel = True; continue
                if (item := _valid_card_item(meta.get('id') or k, meta.get('header', ''), meta.get('question') or ('' if meta else k), selected, notes)):
                    ext_map.append(item); k_clean = k.strip(); is_qid = bool(_ASCII_QID_RE.fullmatch(k_clean))
                    q_s = str(meta.get('question') or meta.get('header') or ('' if is_qid else k_clean)).strip()
                    map_meta.append((str(meta.get('id') or (k_clean if is_qid else '')).strip(), _norm_qstem(q_s)))
            if ext_map: (_sig_meta.extend(map_meta) if _sig_meta is not None else None); return ext_map
            if d_cancel and isinstance(raw_answers, dict): return []
    return _parse_text_card_items(obj.get('content'), _sig_meta, base_m)

def format_question_card_answers(items: list[dict[str, Any]], *, include_single_question: bool=True) -> str:
    if not items: return ''
    if len(items) == 1 and (not include_single_question) and (not items[0].get('notes')):
        sel = '；'.join((s for s in items[0].get('selected', []) if s)); return f'【提问卡选择】\nA1: {sel}' if sel else ''
    lines = ['【提问卡选择】']
    for idx, item in enumerate(items, start=1):
        hdr, q_txt = (str(item.get('header') or '').strip(), str(item.get('question') or '').strip())
        if hdr and q_txt and (hdr not in q_txt): lines.append(f'Q{idx} [{hdr}]: {q_txt}')
        elif q_txt or hdr: lines.append(f'Q{idx}: {q_txt or hdr}')
        sel_txt = '；'.join((s for s in item.get('selected', []) if s)); notes_txt = str(item.get('notes') or '').strip()
        if sel_txt and notes_txt: lines.append(f'A{idx}: {sel_txt}（备注：{notes_txt}）')
        elif sel_txt or notes_txt: lines.append(f"A{idx}: {sel_txt or '备注：' + notes_txt}")
    return '\n'.join(lines) if len(lines) > 1 else ''

def _card_fields(row: dict[str, Any], _q_inputs: Iterable[dict[str, str]]=()) -> tuple[str, str]:
    items = extract_question_card_answers(row, _q_inputs=_q_inputs)
    if not items: return ('', '')
    if len(items) == 1 and (not items[0].get('notes')):
        return ('；'.join((s for s in items[0].get('selected', []) if s)), str(items[0].get('question') or ''))
    return (format_question_card_answers(items, include_single_question=True).removeprefix('【提问卡选择】\n'), '')

def _pop_cancelled_pending_card(pending: list[tuple[str, str]], cid: str | None, names: list[str], q_slots: list[Any] | None=None) -> None:
    if not pending or cid is None or any((not n or n not in _QUESTION_CARD_NAMES for n in names)) or (len(set(names)) > 1): return
    for i, (p_name, p_cid) in enumerate(pending):
        if cid == p_cid and (not names or names[0] == p_name):
            pending.pop(i); (q_slots.pop(i) if q_slots is not None and i < len(q_slots) else None); return

def _result_subdicts(row: dict[str, Any]) -> list[dict[str, Any]]:
    objs: list[dict[str, Any]] = [row]
    for k in _CARD_ALL_OUT_KEYS:
        v = row.get(k)
        if isinstance(v, str) and v.lstrip().startswith(('{', '[')):
            with contextlib.suppress(ValueError, RecursionError):
                v = json.loads(v)
        if isinstance(v, dict): objs.append(v)
        elif isinstance(v, list): objs.append({'answers': v})
    return objs

def _collect_card_names(tag: str, row: dict[str, Any], objs: Iterable[dict[str, Any]]) -> list[str]:
    roots = (row, *(o for o in objs if o is not row))
    extra = [o[k] for o in roots for k in ('toolCall', 'tool_call', 'askQuestion') if isinstance(o.get(k), dict)]
    return [*([tag] if tag in _QUESTION_CARD_NAMES else []), *(['ask_question'] if any((isinstance(o.get('askQuestion'), dict) for o in roots)) else []), *(n for o in (*objs, *extra) for n in _card_entry_names(o))]

def _card_items_sig(items: list[dict[str, Any]], metas: list[tuple[str, str]] | None=None) -> list[tuple[int, list[str], str, str, str]]:
    return [(i, list(it.get('selected') or ()), str(it.get('notes') or ''), metas[i - 1][0] if metas is not None and i - 1 < len(metas) else str(it.get('id') or '').strip(), metas[i - 1][1] if metas is not None and i - 1 < len(metas) else _norm_qstem(str(it.get('question') or it.get('header') or ''))) for i, it in enumerate(items, 1)]

def _card_sig_pairs(a: list[Any], b: list[Any]) -> list[tuple[int, int]]:
    n = len(a)
    if n != len(b): return []
    _ok = lambda x, y, r: (r or x[0] == y[0]) and x[1] == y[1] and x[2] == y[2] and not (x[3] and y[3] and x[3] != y[3]) and not (x[4] and y[4] and x[4] != y[4])
    if all(_ok(a[i], b[i], 0) for i in range(n)): return [(i, i) for i in range(n)]
    if n <= 1: return []
    _u = lambda s, k: {e[k]: j for j, e in enumerate(s) if e[k] and sum(x[k] == e[k] for x in s) == 1}
    ai, aq, bi, bq = _u(a, 3), _u(a, 4), _u(b, 3), _u(b, 4)
    if not (all(e[3] in ai or e[4] in aq for e in a) and all(e[3] in bi or e[4] in bq for e in b)): return []
    ps = [(i, bi[e[3]] if e[3] in ai and e[3] in bi else bq.get(e[4], -1) if e[4] in aq else -1) for i, e in enumerate(a)]
    return ps if len({j for _, j in ps if j >= 0}) == n and all(_ok(a[i], b[j], 1) for i, j in ps) else []

def _card_sigs_match(a: list[Any], b: list[Any]) -> bool:
    return bool(_card_sig_pairs(a, b))

def _is_valid_card_call_row(row: dict[str, Any]) -> bool:
    if any((k in row for k in _CARD_RES_KEYS)): return False
    tag = str(row.get('type') or '').strip().casefold().removeprefix('cortex_step_type_')
    if tag in ('generic', 'system_message') or not (tag in _QUESTION_CARD_NAMES or isinstance(row.get('askQuestion'), dict)):
        return False
    parts = (row, *(row[k] for k in ('askQuestion', 'toolCall') if isinstance(row.get(k), dict)))
    cnames = _collect_card_names(tag, row, (row,))
    if len(set(cnames)) != 1 or cnames[0] not in _QUESTION_CARD_NAMES or any((_card_row_failed(p) or _is_auxiliary_row(p) for p in parts)):
        return False
    return _card_call_id(*parts, allow_id=True) is not None

def _has_cancelled_card_payload(objs: list[dict[str, Any]], raw_content: Any) -> bool:
    if any((_card_row_failed(o) for o in objs)): return True
    if isinstance(raw_content, str) and clean_user_text(raw_content).strip().casefold() in _CARD_INCOMPLETE_TOKENS: return True
    for o in objs:
        for key in ('answers', 'answerMap', 'answer_map'):
            raw_ans = o.get(key)
            if isinstance(raw_ans, list) and raw_ans:
                if all((not isinstance(e, dict) or _card_row_failed(e) or any((s.casefold() in _CARD_INCOMPLETE_TOKENS for s in _normalize_selected_list(e.get('selected', e.get('answer', e.get('answers')))))) for e in raw_ans)):
                    return True
            elif isinstance(raw_ans, dict) and raw_ans:
                if all(((_card_row_failed(v) if isinstance(v, dict) else False) or any((s.casefold() in _CARD_INCOMPLETE_TOKENS for s in _normalize_selected_list(v.get('selected', v.get('answer', v.get('answers'))) if isinstance(v, dict) else v))) for v in raw_ans.values())):
                    return True
    return False

def _push_pending_qcard(pending: list[tuple[str, str]], cname: str, cid: str, q_in: list[dict[str, str]], qc: dict[str, Any] | None) -> None:
    slots, by_id = ((qc['s'], qc['m']) if qc else (None, None))
    if cid and by_id is not None:
        if q_in:
            if cid not in by_id and len(by_id) >= 1024: by_id.pop(next(iter(by_id)))
            by_id[cid] = q_in
        elif (cname, cid) not in pending: by_id.pop(cid, None)
    if not cid or (cname, cid) not in pending:
        pending.append((cname, cid)); (slots.append(q_in) if slots is not None else None)
    elif q_in and slots is not None and (pi := pending.index((cname, cid))) < len(slots) and (not slots[pi]): slots[pi] = q_in

def _observe_question_card(row: dict[str, Any], pending: list[tuple[str, str]], _sig_out: list[Any] | None=None, _qc: dict[str, Any] | None=None) -> tuple[str, str]:
    if _is_auxiliary_row(row, include_host_steps=False): return ('', '')
    tag = str(row.get('type') or '').strip().casefold().removeprefix('cortex_step_type_')
    if tag == 'system_message': return ('', '')
    slots, by_id = ((_qc['s'], _qc['m']) if _qc else (None, None))
    has_res_field = any((k in row for k in _CARD_RES_KEYS)); entry_names = _card_entry_names(row)
    has_qcard_hint = tag in _QUESTION_CARD_NAMES or isinstance(row.get('askQuestion'), dict) or (bool(entry_names) and all((n in _QUESTION_CARD_NAMES for n in entry_names)))
    if tag != 'generic' and has_qcard_hint and has_res_field:
        res_objs = _result_subdicts(row)
        if any((_card_row_running(o) or _is_auxiliary_row(o, include_host_steps=False) for o in res_objs)): return ('', '')
        eff_names = _collect_card_names(tag, row, res_objs)
        if not eff_names or len(set(eff_names)) != 1 or eff_names[0] not in _QUESTION_CARD_NAMES: return ('', '')
        cid = _card_call_id(*res_objs)
        if cid == '' and (tag in _QUESTION_CARD_NAMES or _card_row_failed(row)): cid = _card_call_id(row, allow_id=True)
        if _has_cancelled_card_payload(res_objs, row.get('content')):
            _pop_cancelled_pending_card(pending, cid, eff_names, slots); return ('', '')
        pi = next((i for i, (pn, pc) in enumerate(pending) if pn == eff_names[0] and pc == cid), -1) if cid is not None else -1
        fb_q = (slots[pi] if slots is not None and 0 <= pi < len(slots) else []) or (by_id.get(cid, []) if by_id is not None and cid else [])
        sig_meta: list[tuple[str, str]] = []; direct_items = extract_question_card_answers(row, sig_meta, _q_inputs=fb_q)
        if direct_items and cid is not None:
            if pi >= 0: pending.pop(pi); (slots.pop(pi) if slots is not None and pi < len(slots) else None)
            if _qc is not None and fb_q: _qc['l'] = fb_q
            if _sig_out is not None: _sig_out.extend(_card_items_sig(direct_items, sig_meta))
            return (format_question_card_answers(direct_items, include_single_question=True), cid)
        return ('', '')
    if tag != 'generic':
        if _card_row_failed(row):
            if has_qcard_hint:
                res_objs = _result_subdicts(row)
                if not any((_is_auxiliary_row(o, include_host_steps=False) for o in res_objs)):
                    _pop_cancelled_pending_card(pending, _card_call_id(*res_objs, row, allow_id=True), _collect_card_names(tag, row, res_objs), slots)
            return ('', '')
        if tag == 'user_input' and _AGENT_RECEIPT_RE.match(_agy_user_body(row)): return ('', '')
        if tag == 'user_input' or 'userInput' in row or any((str(obj.get('type') or '').strip().casefold().removeprefix('cortex_step_type_') in ('user_input', 'user', 'human', 'usermessage', 'user_message') or any((str(obj.get(k) or '').strip().casefold() in ('user', 'human', 'agent', 'subagent', 'system', 'developer') for k in ('role', 'source', 'author'))) for obj in _session_records(row))):
            pending.clear(); (slots.clear() if slots is not None else None); return ('', '')
        if tag in _QUESTION_CARD_NAMES or isinstance(row.get('askQuestion'), dict):
            parts = (row, *(row[k] for k in ('askQuestion', 'toolCall') if isinstance(row.get(k), dict)))
            cnames = _collect_card_names(tag, row, (row,))
            if len(set(cnames)) != 1 or cnames[0] not in _QUESTION_CARD_NAMES or any((_card_row_failed(p) or _is_auxiliary_row(p) for p in parts)):
                return ('', '')
            if (cid := _card_call_id(*parts, allow_id=True)) is not None: _push_pending_qcard(pending, cnames[0], cid, _extract_card_input_metas(*parts), _qc)
            return ('', '')
        owners = [row, *([row['plannerResponse']] if isinstance(row.get('plannerResponse'), dict) else [])]; calls: list[Any] = []
        for container in owners:
            if _card_row_failed(container) or _is_auxiliary_row(container): return ('', '')
            if 'toolCall' in container: calls.append(container['toolCall'])
            for key in ('tool_calls', 'toolCalls'):
                if isinstance(container.get(key), list): calls.extend(container[key])
        if tag == 'tool_call' and (not calls): calls.append(row)
        for call in calls:
            if not isinstance(call, dict) or any((_is_auxiliary_row(p) or _card_row_failed(p) for p in (call, call.get('function')) if isinstance(p, dict))):
                continue
            names = _card_entry_names(call)
            if not names or names[0] not in _QUESTION_CARD_NAMES or len(set(names)) != 1 or any((n != names[0] for owner in owners for n in _card_entry_names(owner))):
                continue
            if (cid := _card_call_id(*owners, call, allow_id=True)) is not None:
                _push_pending_qcard(pending, names[0], cid, _extract_card_input_metas(call, *(owners if len(calls) == 1 else ())), _qc)
        return ('', '')
    if not pending or 'userInput' in row or str(row.get('source') or '').casefold() not in ('', 'model'): return ('', '')
    parts_g = [row, *(row[k] for k in ('tool_result', 'toolResult') if k in row)]
    if any((not isinstance(obj, dict) for obj in parts_g)): return ('', '')
    res_g = _result_subdicts(row)
    for obj in res_g:
        if _is_auxiliary_row(obj) or any((str(part.get('source') or '').casefold() not in ('', 'model') or any((str(part.get(k) or '').casefold() not in ('', 'model', 'tool') for k in ('role', 'author', 'sender'))) for part in _message_records(obj))):
            return ('', '')
    if any((_card_row_running(o) for o in res_g)): return ('', '')
    nested_g = [o[k] for o in res_g for k in ('toolCall', 'tool_call', 'askQuestion') if isinstance(o.get(k), dict)]
    if any((_is_auxiliary_row(o) or _card_row_running(o) for o in nested_g)): return ('', '')
    cid = _card_call_id(*res_g, *nested_g); names = _collect_card_names(tag, row, res_g)
    if _has_cancelled_card_payload(res_g, row.get('content')):
        _pop_cancelled_pending_card(pending, cid, names, slots); return ('', '')
    if cid is None or any((not n or n not in _QUESTION_CARD_NAMES for n in names)) or len(set(names)) > 1 or {str(r[k]).casefold() for r in parts_g for k in ('status', 'state') if k in r} != {'done'}: return ('', '')
    for i, (name, expected_id) in enumerate(pending):
        if cid != expected_id or any((n != name for n in names)): continue
        fb_g = (slots[i] if slots is not None and i < len(slots) else []) or (by_id.get(cid, []) if by_id is not None and cid else [])
        sig_meta_g: list[tuple[str, str]] = []
        if (items := extract_question_card_answers(row, sig_meta_g, _q_inputs=fb_g)):
            pending.pop(i); (slots.pop(i) if slots is not None and i < len(slots) else None)
            if _qc is not None and fb_g: _qc['l'] = fb_g
            if _sig_out is not None: _sig_out.extend(_card_items_sig(items, sig_meta_g))
            return (format_question_card_answers(items, include_single_question=False), cid)
        break
    return ('', '')

def _agy_user_body(row: dict[str, Any], session_id: str | frozenset[str]='') -> str:
    ui = row.get('userInput') if isinstance(row.get('userInput'), dict) else row
    return _user_body(ui.get('items') or ui.get('content') or ui.get('text'), row, session_id)

def _record_user_text(row: dict[str, Any], session_id: str | frozenset[str]='') -> str:
    if _is_auxiliary_row(row, include_host_steps=True): return ''
    kind = str(row.get('type') or '').casefold()
    if kind in ('cortex_step_type_user_input', 'user_input'): return clean_user_text(_agy_user_body(row, session_id))
    if kind == 'event_msg':
        pay = row.get('payload')
        return clean_user_text(_user_body(pay.get('message'), row, session_id)) if isinstance(pay, dict) and pay.get('type') == 'user_message' else ''
    if kind == 'response_item':
        pay = row.get('payload')
        return clean_user_text(_user_body(pay.get('content'), row, session_id)) if isinstance(pay, dict) and pay.get('type') == 'message' and (str(pay.get('role') or '').lower() in ('user', 'human')) else ''
    msg = row.get('message')
    if isinstance(msg, dict):
        return clean_user_text(_user_body(msg.get('content') or msg.get('text'), row, session_id)) if str(msg.get('role') or row.get('role') or kind).lower() in ('user', 'human') else ''
    return clean_user_text(_user_body(row.get('content') or row.get('text'), row, session_id)) if str(row.get('role') or kind).lower() in ('user', 'human', 'usermessage', 'user_message') else ''

def user_turn_key(row: dict[str, Any]) -> str:
    for keys in (('turn_id', 'turnId'), ('message_id', 'messageId')):
        if not (values := [obj[k] for obj in _message_records(row) for k in keys if k in obj]): continue
        value = values[0]
        if not isinstance(value, str) or not value or (not value.isprintable()) or (value.strip() != value) or any((other != value for other in values)):
            return ''
        return _sha256_utf8(f'{keys[0]}:{value}')
    return ''

def _session_records(row: dict[str, Any]):
    for obj in _message_records(row):
        yield obj
        for key in ('askQuestion', 'toolCall', 'toolOutput', 'tool_output', 'toolResult', 'tool_result', 'tool_response', 'toolResponse', 'output', 'result'):
            val = obj.get(key)
            if isinstance(val, str) and len(val) <= core.CODEX_META_MAX_LINE_BYTES and val.lstrip().startswith(('{', '[')):
                with contextlib.suppress(ValueError, RecursionError):
                    val = json.loads(val)
            if isinstance(val, dict): yield from _message_records(val)
            elif isinstance(val, list):
                for entry in val:
                    if isinstance(entry, dict): yield from _message_records(entry)
        for key in ('toolCalls', 'tool_calls'):
            if isinstance(obj.get(key), list):
                for call in obj[key]:
                    if isinstance(call, dict): yield from _message_records(call)
_SESSION_FIELDS = ('thread_id', 'session_id', 'conversation_id', 'threadId', 'sessionId', 'conversationId')

def _declared_session(row: dict[str, Any]) -> str | None:
    tag = str(row.get('type') or '').casefold().removeprefix('cortex_step_type_')
    pay = row.get('payload') if isinstance(row.get('payload'), dict) else None
    codex_thread_scoped = pay is not None and (tag == 'session_meta' and bool(pay.get('id')) or (tag in _CODEX_THREAD_SCOPED_TAGS and bool(pay.get('thread_id') or pay.get('threadId'))))
    sid = ''
    for obj in _session_records(row):
        for key in _SESSION_FIELDS:
            if codex_thread_scoped and obj is pay and (key in ('session_id', 'sessionId')): continue
            value = obj.get(key)
            if value in (None, ''): continue
            if not isinstance(value, str) or value.strip() != value or (sid and value != sid): return None
            sid = value
    if codex_thread_scoped and pay is not None and (tag == 'session_meta'):
        meta_id = pay.get('id')
        if meta_id not in (None, ''):
            if not isinstance(meta_id, str) or meta_id.strip() != meta_id or (sid and meta_id != sid): return None
            sid = meta_id
    if not sid and isinstance((traj := row.get('trajectoryId')), str) and traj and (traj.strip() == traj): sid = traj
    return sid

def _same_session(row: dict[str, Any], session_id: str | frozenset[str]) -> bool:
    sid = _declared_session(row)
    if sid is None: return False
    if not sid or not session_id: return True
    return sid == session_id if isinstance(session_id, str) else sid in session_id

def _turn_digest(row: dict[str, Any], text: str) -> str:
    key = user_turn_key(row)
    return hashlib.sha256((f'{key}:{text}' if key else text).encode('utf-8', errors='replace')).hexdigest()

def _seen_before(key: str, seen: dict[str, None]) -> bool:
    if key in seen: return True
    if len(seen) >= _MAX_SEEN_STEP_KEYS: seen.pop(next(iter(seen)))
    seen[key] = None; return False

def _repeated_step(row: dict[str, Any], digest: str, seen: dict[str, None]) -> bool:
    identified = bool(user_turn_key(row)); step = _extract_row_step_index(row)
    return False if step is None and (not identified) else _seen_before(digest if identified else f'{step}:{digest}', seen)

def _is_mismatched_session_meta(row: Any, allowed_sessions: frozenset[str]) -> bool:
    if not isinstance(row, dict) or not allowed_sessions: return False
    if str(row.get('type') or '').strip().casefold() != 'session_meta': return False
    sid = _declared_session(row); return sid is None or (bool(sid) and sid not in allowed_sessions)

class _UserFrames:
    def __init__(self, session_id: str, allowed_session_ids: frozenset[str] | None=None):
        self.session_id = session_id
        self.allowed_sessions: frozenset[str] = allowed_session_ids if allowed_session_ids is not None else frozenset({session_id}) if session_id else frozenset()
        self.pending: list[tuple[str, str]] = []; self.qc: dict[str, Any] = {'s': [], 'm': {}, 'l': []}
        self.pending_session = ''; self.card_id = ''; self.latest_user_step = -1
        self.unindexed_user_input = False; self.seen: dict[str, None] = {}; self.card_sigs: dict[str, list[list[Any]]] = {}
        self.last_digest = ''; self.saw_first_row = False; self.file_rejected = False
    def _clr(self, full: bool=False) -> None:
        self.pending.clear(); self.qc['s'].clear(); self.pending_session = ''
        if full: self.qc['m'].clear()
    def consume(self, raw_line: bytes) -> tuple[dict[str, Any] | None, str, str]:
        self.qc['l'] = []
        if self.file_rejected: return (None, '', '')
        if raw_line == b'':
            if not self.saw_first_row:
                self.saw_first_row = True; self.file_rejected = True; self._clr(True)
            return (None, '', '')
        if not raw_line.strip(): return (None, '', '')
        try: row = json.loads(raw_line.decode('utf-8', errors='replace'))
        except (ValueError, RecursionError): row = None
        if not self.saw_first_row:
            self.saw_first_row = True
            if _is_delegated_first_row(row) or _is_mismatched_session_meta(row, self.allowed_sessions):
                self.file_rejected = True; self._clr(True); return (None, '', '')
        sid = _declared_session(row) if isinstance(row, dict) else None
        if isinstance(row, dict) and (_card_row_failed(row) or _is_auxiliary_row(row, include_host_steps=False)):
            if sid is None or (sid and self.pending_session and (sid != self.pending_session)): return (None, '', '')
        if sid is None or not isinstance(row, dict) or (sid and self.allowed_sessions and (sid not in self.allowed_sessions)):
            self._clr(True); return (None, '', '')
        if self.pending_session and sid and (self.pending_session != sid) and (len(self.allowed_sessions) <= 1): self._clr(True)
        scope: str | frozenset[str] = self.allowed_sessions if len(self.allowed_sessions) > 1 else self.session_id
        text = _record_user_text(row, scope)
        if text:
            digest = _turn_digest(row, text)
            if _repeated_step(row, digest, self.seen): return (None, '', '')
            step = _extract_row_step_index(row)
            is_agy_ui = str(row.get('type') or '').casefold() in ('user_input', 'cortex_step_type_user_input')
            if is_agy_ui and step is not None and (step <= self.latest_user_step): return (None, '', '')
            if self.pending: self._clr(); self.last_digest = ''
            if is_agy_ui:
                if step is None: self.unindexed_user_input = True
                else: self.latest_user_step = step
            elif step is None and digest == self.last_digest: return (None, '', '')
            self.last_digest = digest
        card_sig: list[Any] = []; answer, self.card_id = _observe_question_card(row, self.pending, card_sig, self.qc)
        self.pending_session = sid or self.pending_session or self.session_id if self.pending else ''
        if answer and self.card_id:
            bucket = self.card_sigs.setdefault(self.card_id, [])
            for prev_sig in bucket:
                if (pairs := _card_sig_pairs(prev_sig, card_sig)):
                    for i, j in pairs:
                        a0, a1, a2, a3, a4 = prev_sig[i]; prev_sig[i] = (a0, a1, a2, a3 or card_sig[j][3], a4 or card_sig[j][4])
                    return (None, '', '')
            bucket.append(list(card_sig)); token = json.dumps([self.card_id, card_sig], ensure_ascii=True)
            if _seen_before('card:' + _sha256_utf8(token), self.seen): return (None, '', '')
        if _is_auxiliary_row(row, include_host_steps=False): return (None, '', '')
        if answer or _row_dispatches_tool(row) or _row_is_assistant_step(row) or _is_tool_response_row(row): self.last_digest = ''
        return (row, text, answer)

def _is_zstd_transcript(path: Path) -> bool:
    return path.suffix.lower() in ('.zst', '.zstd')

def _is_missing_path_error(exc: OSError) -> bool:
    return isinstance(exc, (FileNotFoundError, NotADirectoryError)) or exc.errno in (errno.ENOENT, errno.ENOTDIR)

def _is_unsafe_link_or_reparse_stat(st: os.stat_result) -> bool:
    if stat.S_ISLNK(st.st_mode): return True
    reparse_flag = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 1024)
    if (getattr(st, 'st_file_attributes', 0) or 0) & reparse_flag:
        tag = getattr(st, 'st_reparse_tag', None)
        if not isinstance(tag, int) or isinstance(tag, bool) or tag not in core._WIN_SAFE_NONLINK_REPARSE_TAGS: return True
    return False

def _probe_safe_transcript_file(path: Path, *, _status: dict[str, Any] | None=None, _expect_exists: bool=False, _lstat_out: list[os.stat_result] | None=None) -> tuple[bool, bool]:
    def _tfail() -> tuple[bool, bool]:
        if _status is not None: _status['read_failed'] = True
        return (False, True)
    clean_st: dict[str, Any] = {}; target = _clean_candidate_root(path, _status=clean_st)
    if target is None: return _tfail() if clean_st.get('read_failed') else (False, False)
    for anc in reversed(target.parents):
        try:
            st_anc = core.win_fs_path(anc).lstat()
        except OSError as exc: return (False, False) if not _expect_exists and _is_missing_path_error(exc) else _tfail()
        if _is_unsafe_link_or_reparse_stat(st_anc) or not stat.S_ISDIR(st_anc.st_mode): return (False, False)
    fs_target = core.win_fs_path(target)
    try:
        st_l = fs_target.lstat()
    except OSError as exc: return (False, False) if not _expect_exists and _is_missing_path_error(exc) else _tfail()
    if _is_unsafe_link_or_reparse_stat(st_l): return (False, False)
    try:
        st_s = fs_target.stat()
    except OSError: return _tfail()
    ok = stat.S_ISREG(st_l.st_mode) and stat.S_ISREG(st_s.st_mode)
    if ok and _lstat_out is not None: _lstat_out.append(st_l)
    return (ok, False)

def resolve_transcript_target(path: Path | None, *, verified: bool=False, _status: dict[str, Any] | None=None, _expect_exists: bool=False, _lstat_out: list[os.stat_result] | None=None) -> Path | None:
    target = _clean_candidate_root(path, _status=_status)
    if target is None: return None
    if verified: return target
    ok, transient = _probe_safe_transcript_file(target, _status=_status, _expect_exists=_expect_exists, _lstat_out=_lstat_out)
    if ok or transient: return target if ok else None
    if target.suffix.lower() == '.jsonl':
        for ext in ('.zst', '.zstd'):
            alt = Path(str(target) + ext)
            alt_ok, alt_transient = _probe_safe_transcript_file(alt, _status=_status, _lstat_out=_lstat_out)
            if alt_ok or alt_transient: return alt if alt_ok else None
    return None

def _iter_zstd_lf_lines(target: Path, *, max_line_bytes: int | None=None, tail_bytes: int=0, _expected_stat: os.stat_result | None=None, _opened_out: list[os.stat_result] | None=None, _first_line_out: list[bytes] | None=None) -> Iterator[tuple[int, int, bytes, bool]]:
    if max_line_bytes is None: max_line_bytes = core.CODEX_META_MAX_LINE_BYTES
    err_msg = 'zstd transcript incomplete or identity mismatch'; fs_target = core.win_fs_path(target); st = fs_target.lstat()
    if _is_unsafe_link_or_reparse_stat(st) or not stat.S_ISREG(st.st_mode): raise OSError(err_msg)
    if _expected_stat is not None and (not os.path.samestat(st, _expected_stat) or st.st_size != _expected_stat.st_size or st.st_mtime_ns != _expected_stat.st_mtime_ns):
        raise OSError('zstd stat identity changed')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    total_decompressed, max_total = (0, _ZSTD_MAX_DECOMPRESSED_BYTES)
    window: collections.deque[tuple[int, int, bytes, bool]] | None = collections.deque() if tail_bytes > 0 else None
    with _open_binary(fs_target, flags) as raw_fp:
        opened = os.fstat(raw_fp.fileno())
        if not os.path.samestat(st, opened) or not stat.S_ISREG(opened.st_mode) or opened.st_size != st.st_size or (opened.st_mtime_ns != st.st_mtime_ns):
            raise OSError(err_msg)
        if _opened_out is not None: _opened_out.append(opened)
        with zstd.open(raw_fp, 'rb') as stream:
            def _read_part() -> bytes:
                nonlocal total_decompressed; part = stream.readline(min(max_line_bytes, max_total - total_decompressed) + 1)
                total_decompressed += len(part)
                if total_decompressed > max_total: raise OSError(err_msg)
                return part
            offset = 0
            while (chunk := _read_part()):
                line_start = offset
                if len(chunk) > max_line_bytes:
                    skipped = len(chunk)
                    while chunk and (not chunk.endswith(b'\n')):
                        chunk = _read_part(); skipped += len(chunk)
                    offset = line_start + skipped; item = (line_start, offset, b'', bool(chunk.endswith(b'\n')))
                else:
                    end = offset + len(chunk); item, offset = ((offset, end, chunk, chunk.endswith(b'\n')), end)
                if _first_line_out is not None and (not _first_line_out):
                    if not item[2] and item[1] > item[0]: _first_line_out.append(_OVERSIZED_FIRST_LINE)
                    elif item[2].strip(): _first_line_out.append(item[2])
                if window is not None:
                    window.append(item)
                    while window and offset - window[0][0] > tail_bytes: window.popleft()
                else: yield item
    if window is not None: yield from window

def _transcript_sessions(target: Path, session_id: str) -> frozenset[str]:
    if (shard := (_parse_codex_rollout_shard(target.name, session_id) if session_id else None)):
        return frozenset({shard[0], shard[1], f'{shard[0]}_{shard[1]}'})
    return frozenset({session_id}) if session_id else frozenset()

def _chain_step(chain: str, offset: int, raw: bytes) -> str:
    return hashlib.sha256(f'{chain}:{offset}:'.encode() + raw).hexdigest()[:16]

def _update_hasher_span(hasher: Any, fp: Any, start: int, end: int, raw_line: bytes) -> None:
    span = end - start
    if len(raw_line) == span:
        hasher.update(raw_line); return
    saved_pos = fp.tell(); fp.seek(start); rem = span
    while rem > 0:
        if not (chunk := fp.read(min(65536, rem))): raise OSError('transcript truncated during span hash')
        hasher.update(chunk); rem -= len(chunk)
    fp.seek(saved_pos)

@contextlib.contextmanager

def _open_transcript_stream(target: Path, st_l: os.stat_result | None, exp_st: os.stat_result | None=None) -> Iterator[tuple[Iterator[tuple[int, int, bytes, bool]], Any, list[os.stat_result]]]:
    if _is_zstd_transcript(target):
        opened_box: list[os.stat_result] = []; base_st = exp_st or st_l or core.win_fs_path(target).lstat()
        yield (_iter_zstd_lf_lines(target, _expected_stat=base_st, _opened_out=opened_box), None, opened_box); return
    fs_target = core.win_fs_path(target); cur_l = st_l or fs_target.lstat()
    if _is_unsafe_link_or_reparse_stat(cur_l) or not stat.S_ISREG(cur_l.st_mode): raise OSError('unsafe transcript')
    with fs_target.open('rb') as fp:
        opened = os.fstat(fp.fileno())
        if not os.path.samestat(opened, cur_l) or not stat.S_ISREG(opened.st_mode): raise OSError('transcript identity changed')
        if exp_st is not None and (not os.path.samestat(opened, exp_st)): raise OSError('transcript activity mismatch')
        yield (core.iter_jsonl_lf_lines(fp, start_offset=0), fp, [opened])

def extract_user_words_from_jsonl(path: Path, session_id: str='', *, allowed_session_ids: frozenset[str] | None=None, _status: dict[str, Any] | None=None, _expect_exists: bool=False, _expected_activity: dict[str, Any] | None=None) -> list[dict[str, str]]:
    """按 LF 分帧扫描转录，提取用户发言与提问卡答复。"""
    lstat_box: list[os.stat_result] = []
    target = resolve_transcript_target(path, _status=_status, _expect_exists=_expect_exists, _lstat_out=lstat_box)
    if target is None: return []
    records: list[dict[str, str]] = []
    frames = _UserFrames(session_id, allowed_session_ids or _transcript_sessions(target, session_id))
    exp_st: os.stat_result | None = None; exp_off: int | None = None; exp_chain, exp_zst = ('', None)
    if isinstance(_expected_activity, dict) and '_opened_stat' in _expected_activity:
        exp_st = _expected_activity['_opened_stat']; exp_off = int(_expected_activity.get('scan_offset', 0))
        exp_chain = str(_expected_activity.get('chain_digest') or ''); exp_zst = _expected_activity.get('_is_zst')
    is_zst = _is_zstd_transcript(target)
    try:
        if exp_zst is not None and is_zst != exp_zst: raise OSError('transcript format changed')
        with _open_transcript_stream(target, lstat_box[0] if lstat_box else None, exp_st) as (line_iter, _fp, obox):
            if not is_zst and exp_st is not None and (exp_off is not None) and (obox[0].st_size < exp_off):
                raise OSError('transcript activity mismatch')
            chain, boundary_ok = ('', exp_off is None or exp_off == 0)
            for _start, _end, raw_line, complete in line_iter:
                _check_first_stream_line_not_delegated(_start, _end, raw_line, first_unseen=not frames.saw_first_row)
                if complete and exp_off is not None:
                    if exp_off == 0 and is_zst: raise OSError('zstd prefix changed')
                    if not boundary_ok:
                        chain = _chain_step(chain, _start, raw_line)
                        if _end == exp_off and chain == exp_chain: boundary_ok = True
                        elif _end >= exp_off: raise OSError('transcript prefix mismatch')
                row, raw_utext, card_ans = frames.consume(raw_line)
                if frames.file_rejected:
                    if not boundary_ok:
                        for _rs, _re, r_ln, r_comp in line_iter:
                            if r_comp and exp_off is not None and (not boundary_ok):
                                chain = _chain_step(chain, _rs, r_ln)
                                if _re == exp_off and chain == exp_chain: boundary_ok = True
                                elif _re >= exp_off: raise OSError('transcript prefix mismatch')
                    break
                if row is None or not (raw_utext or card_ans): continue
                record: dict[str, str] = {'content': card_ans or raw_utext, 'timestamp': str(row.get('timestamp') or '')}
                if card_ans:
                    record['source'] = '提问卡'
                    if (question := _card_fields(row, frames.qc['l'])[1]): record['question'] = question
                    if frames.card_id: record['turn_key'] = _sha256_utf8(f'card:{frames.card_id}')
                    elif (key := user_turn_key(row)): record['turn_key'] = key
                elif (key := user_turn_key(row)): record['turn_key'] = key
                records.append(record)
            if not boundary_ok: raise OSError('transcript truncated')
    except (OSError, ValueError, EOFError, zstd.ZstdError):
        if _status is not None: _status['read_failed'] = True
        return []
    return records
_ROLLOUT_TS_RE = re.compile('^rollout-(\\d{4}-\\d{2}-\\d{2}T\\d{2}-\\d{2}-\\d{2})-', re.I)

def _strip_rollout_suffix(name: str) -> str:
    low = name.lower()
    return next((name[:-len(sfx)] for sfx in ('.jsonl.zst', '.jsonl.zstd', '.jsonl', '.zst', '.zstd') if low.endswith(sfx)), '')

def _extract_epoch_from_rollout_name(name: str, base_sid: str) -> str:
    if not (stem := _strip_rollout_suffix(name)): return ''
    marker = f'-{base_sid}_'; pos = stem.find(marker)
    ep = (stem[len(base_sid) + 1:] if stem.startswith(f'{base_sid}_') else '') if pos < 0 else stem[pos + len(marker):]
    return ep if valid_session_id(ep) else ''

def _codex_base_sid(session_id: str) -> str:
    if '_' in session_id:
        cand_base, tail_ep = session_id.split('_', 1)
        if valid_session_id(cand_base) and valid_session_id(tail_ep): return cand_base
    return session_id

def _parse_codex_rollout_shard(name: str, session_id: str) -> tuple[str, str] | None:
    if not valid_session_id(session_id): return None
    if (ep_direct := _extract_epoch_from_rollout_name(name, session_id)): return (session_id, ep_direct)
    if '_' in session_id:
        cand_base, cand_ep = session_id.split('_', 1)
        if valid_session_id(cand_base) and valid_session_id(cand_ep) and (_extract_epoch_from_rollout_name(name, cand_base) == cand_ep):
            return (cand_base, cand_ep)
    stem, tail_sep = (_strip_rollout_suffix(name), f'_{session_id}')
    if stem.endswith(tail_sep):
        head = stem[:-len(tail_sep)]; m = _ROLLOUT_TS_RE.match(head + '-')
        cand_base = (head[m.end() - 1:] if m else head).removeprefix('-')
        if valid_session_id(cand_base) and _extract_epoch_from_rollout_name(name, cand_base) == session_id:
            return (cand_base, session_id)
    return None

def _codex_rollout_sort_key(path: Path, base_sid: str) -> tuple[str, int, str]:
    name = path.name; m = _ROLLOUT_TS_RE.match(name)
    return (m.group(1) if m else '', 1 if _extract_epoch_from_rollout_name(name, base_sid) else 0, name)

def _scan_codex_shard_dir(root: Path, base_sid: str, *, recursive: bool, _status: dict[str, Any] | None=None) -> list[Path]:
    if (safe_root := _check_safe_dir(root, _status)) is None: return []
    found: list[Path] = []; stack = [core.win_fs_path(safe_root)]
    while stack:
        cur = stack.pop()
        try:
            entries = list(cur.iterdir())
        except OSError:
            if _status is not None: _status['read_failed'] = True
            return []
        for cand in entries:
            try:
                st_c = cand.lstat()
            except OSError as exc:
                if not _is_missing_path_error(exc) or base_sid in cand.name:
                    if _status is not None: _status['read_failed'] = True
                    return []
                continue
            if _is_unsafe_link_or_reparse_stat(st_c): continue
            clean_c = core.strip_win_extended_drive(cand)
            if stat.S_ISDIR(st_c.st_mode):
                if recursive:
                    if _check_safe_dir(clean_c, _status) is not None: stack.append(cand)
                    elif _status is not None and _status.get('read_failed'): return []
                continue
            if not stat.S_ISREG(st_c.st_mode): continue
            name = clean_c.name
            if base_sid not in name or not name.lower().endswith(('.jsonl', '.jsonl.zst', '.jsonl.zstd')): continue
            exact = any((name.endswith(f'-{base_sid}{sfx}') or name == f'{base_sid}{sfx}' for sfx in ('.jsonl', '.jsonl.zst', '.jsonl.zstd')))
            if not (exact or _extract_epoch_from_rollout_name(name, base_sid)): continue
            ok, transient = _probe_safe_transcript_file(clean_c, _status=_status, _expect_exists=True)
            if transient or (_status is not None and _status.get('read_failed')): return []
            if ok: found.append(clean_c)
    return found

def _find_codex_rollout_files(base_sid: str, home: Path, *, _status: dict[str, Any] | None=None) -> tuple[list[Path], list[str]]:
    matched_files: list[Path] = []
    for sub in ('sessions', 'archived_sessions'):
        matched_files.extend(_scan_codex_shard_dir(home / sub, base_sid, recursive=True, _status=_status))
        if _status is not None and _status.get('read_failed'): return ([], [])
    matched_files.sort(key=lambda p: _codex_rollout_sort_key(p, base_sid)); epochs: list[str] = []
    for p in matched_files:
        if (ep := _extract_epoch_from_rollout_name(p.name, base_sid)) and ep not in epochs: epochs.append(ep)
    return (matched_files, epochs)

def _shard_word_matches(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get('content') != b.get('content'): return False
    qa, qb = (str(a.get('question') or ''), str(b.get('question') or ''))
    tk_a, tk_b = (str(a.get('turn_key') or ''), str(b.get('turn_key') or ''))
    if qa and qb and (qa != qb) and (not (tk_a and tk_a == tk_b)): return False
    if tk_a.startswith('step:') or tk_b.startswith('step:'):
        return not (tk_a.startswith('step:') and tk_b.startswith('step:')) or tk_a == tk_b
    return not tk_a or not tk_b or tk_a == tk_b

def merge_codex_shard_user_words(*shard_batches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    acc: list[dict[str, Any]] = []; seen_keys: set[tuple[str, str]] = set()
    def _slot_matches(dst: dict[str, Any], src: dict[str, Any]) -> bool:
        if dst.get('content') != src.get('content'): return False
        qa, qb = (str(dst.get('question') or ''), str(src.get('question') or ''))
        tk_a, tk_b = (str(dst.get('turn_key') or ''), str(src.get('turn_key') or ''))
        if qa and qb and (qa != qb) and (not (tk_a and tk_a == tk_b)): return False
        if tk_a and tk_b: return tk_a == tk_b
        if not tk_a and tk_b and ((tk_b, str(src['content'])) in seen_keys): return False
        return True
    def _push(item: dict[str, Any]) -> None:
        if (tk := str(item.get('turn_key') or '')):
            ident = (tk, str(item['content']))
            if ident in seen_keys: return
            seen_keys.add(ident)
        acc.append(dict(item))
    def _backfill_key(dst: dict[str, Any], src: dict[str, Any]) -> None:
        tk = str(src.get('turn_key') or '')
        if tk and (not dst.get('turn_key')):
            ident = (tk, str(src['content']))
            if ident not in seen_keys:
                dst['turn_key'] = tk; seen_keys.add(ident)
    for batch in shard_batches:
        if not batch: continue
        if not acc:
            for item in batch: _push(item)
            continue
        b_len, a_len = (len(batch), len(acc))
        if b_len <= a_len:
            hit_pos = next((s for exact_first in (True, False) for s in range(a_len - b_len + 1) if all((_slot_matches(acc[s + j], batch[j]) for j in range(b_len))) and (not exact_first or all((not batch[j].get('turn_key') or acc[s + j].get('turn_key') == batch[j].get('turn_key') for j in range(b_len))))), -1)
            if hit_pos >= 0:
                for j, item in enumerate(batch): _backfill_key(acc[hit_pos + j], item)
                continue
        overlap = next((k for k in range(min(a_len, b_len), 0, -1) if all((_slot_matches(acc[a_len - k + j], batch[j]) for j in range(k)))), 0)
        for j in range(overlap): _backfill_key(acc[a_len - overlap + j], batch[j])
        for item in batch[overlap:]: _push(item)
    return acc

def _check_safe_dir(cand: Path | None, _status: dict[str, Any] | None=None) -> Path | None:
    if (target := _clean_candidate_root(cand, _status=_status)) is None: return None
    for part in (*reversed(target.parents), target):
        try:
            st_d = core.win_fs_path(part).lstat()
        except OSError as exc:
            if not _is_missing_path_error(exc) and _status is not None: _status['read_failed'] = True
            return None
        if _is_unsafe_link_or_reparse_stat(st_d) or not stat.S_ISDIR(st_d.st_mode): return None
    return target

def _infer_codex_home_from_rollout(target: Path, codex_home: Path | None=None, *, _status: dict[str, Any] | None=None) -> Path | None:
    if codex_home is not None:
        clean_h = _check_safe_dir(_clean_candidate_root(codex_home, _status=_status), _status)
        if clean_h is not None or (_status and _status.get('read_failed')): return clean_h
    for anc in target.parents:
        if anc.name.lower() in ('sessions', 'archived_sessions'):
            cand_home = _check_safe_dir(anc.parent, _status)
            if cand_home is not None or (_status and _status.get('read_failed')): return cand_home
    env_home = os.environ.get('CODEX_HOME', '').strip()
    return _check_safe_dir(_clean_candidate_root(env_home, _status=_status), _status) if env_home else None

def _extract_codex_shard_batches(files: Iterable[Path], base_sid: str, _status: dict[str, Any] | None) -> list[dict[str, Any]]:
    batches: list[list[dict[str, str]]] = []
    for fp in files:
        ep = _extract_epoch_from_rollout_name(fp.name, base_sid)
        allowed = frozenset({base_sid, ep, f'{base_sid}_{ep}'}) if ep else frozenset({base_sid})
        batches.append(extract_user_words_from_jsonl(fp, base_sid, allowed_session_ids=allowed, _status=_status, _expect_exists=True))
        if _status and _status.get('read_failed'): return []
    return merge_codex_shard_user_words(*batches)

def extract_codex_prior_shard_user_words(tp_path: Path, session_id: str, codex_home: Path | None=None, *, _status: dict[str, Any] | None=None, _expect_exists: bool=False) -> list[dict[str, Any]]:
    target = resolve_transcript_target(tp_path, _status=_status, _expect_exists=_expect_exists)
    if target is None or not session_id or (_status and _status.get('read_failed')): return []
    if (shard_info := _parse_codex_rollout_shard(target.name, session_id)) is None: return []
    base_sid, _ = shard_info; home = _infer_codex_home_from_rollout(target, codex_home, _status=_status)
    if _status and _status.get('read_failed'): return []
    files = _find_codex_rollout_files(base_sid, home, _status=_status)[0] if home is not None else []
    if _status and _status.get('read_failed'): return []
    if not files:
        files = _scan_codex_shard_dir(target.parent, base_sid, recursive=False, _status=_status)
        if _status and _status.get('read_failed'): return []
        files.sort(key=lambda p: _codex_rollout_sort_key(p, base_sid))
    target_nc, target_key = (os.path.normcase(str(target)), _codex_rollout_sort_key(target, base_sid)); prior_files: list[Path] = []
    for fp in files:
        if os.path.normcase(str(fp)) == target_nc or _codex_rollout_sort_key(fp, base_sid) >= target_key: break
        prior_files.append(fp)
    return _extract_codex_shard_batches(prior_files, base_sid, _status)

def extract_codex_rollout_user_words(session_id: str, codex_home: Path | None=None, *, _status: dict[str, Any] | None=None) -> list[dict[str, Any]]:
    if not valid_session_id(session_id): return []
    base_sid = _codex_base_sid(session_id)
    home = _check_safe_dir(_resolve_default_dot_home(codex_home, 'CODEX_HOME', '.codex', _status), _status)
    if home is None or (_status and _status.get('read_failed')): return []
    files, _ = _find_codex_rollout_files(base_sid, home, _status=_status)
    return [] if _status and _status.get('read_failed') else _extract_codex_shard_batches(files, base_sid, _status)

@contextlib.contextmanager

def _open_codex_sqlite_readonly(db_path: Path) -> Iterator[tuple[Any, bool]]:
    import sqlite3; clean = core.strip_win_extended_drive(db_path).expanduser().absolute()
    if not core.is_safe_local_path(clean): raise ValueError(f'SQLite 路径不安全: {db_path}')
    fs_clean = core.win_fs_path(clean); st = fs_clean.lstat()
    if not core._valid_regular_nlink(st, allow_zero_nlink=False): raise ValueError(f'SQLite 目标须为无硬链接的普通文件: {db_path}')
    journal_src, wal_src, shm_src = (Path(f'{clean}-journal'), Path(f'{clean}-wal'), Path(f'{clean}-shm'))
    core._check_sqlite_journal(journal_src, allow_zero_nlink=False); wal_bytes = shm_bytes = 0; has_shm = False
    for idx, sidecar in enumerate((wal_src, shm_src)):
        fs_sc = core.win_fs_path(sidecar)
        if os.path.lexists(fs_sc):
            if not core.is_safe_local_path(sidecar) or not core._valid_regular_nlink((sc_st := fs_sc.lstat()), allow_zero_nlink=False):
                raise ValueError(f'SQLite 旁文件不安全: {sidecar}')
            if idx == 0: wal_bytes = sc_st.st_size
            else: shm_bytes, has_shm = (sc_st.st_size, True)
    if st.st_size + wal_bytes + shm_bytes <= _SQLITE_MAX_BYTES:
        with core.readonly_sqlite_snapshot(clean, max_bytes=_SQLITE_MAX_BYTES) as conn:
            yield (conn, False)
        return
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    with _open_binary(fs_clean, flags) as fp_hdr:
        opened = os.fstat(fp_hdr.fileno())
        if not os.path.samestat(st, opened) or not core._valid_regular_nlink(opened, allow_zero_nlink=False):
            raise ValueError(f'SQLite 文件身份异常: {db_path}')
        hdr = fp_hdr.read(20)
    if wal_bytes > 0 and (not has_shm): raise ValueError(f'SQLite 存在非空 WAL 但缺少 -shm 共享索引: {db_path}')
    use_immutable = (len(hdr) >= 20 and 2 in hdr[18:20]) and (not has_shm) or wal_bytes == 0
    uri = clean.as_uri() + ('?mode=ro&immutable=1' if use_immutable else '?mode=ro')
    def _validate_ro_conn(target_uri: str) -> sqlite3.Connection:
        c = sqlite3.connect(target_uri, uri=True)
        try:
            for stmt in ('PRAGMA trusted_schema = OFF', 'PRAGMA query_only = ON', 'PRAGMA temp_store = MEMORY', 'SELECT 1 FROM sqlite_master LIMIT 1'):
                c.execute(stmt).fetchall()
            core._check_sqlite_journal(journal_src, allow_zero_nlink=False)
        except BaseException:
            with contextlib.suppress(sqlite3.Error, OSError):
                c.close()
            raise
        return c
    conn: sqlite3.Connection | None = None
    try:
        try:
            conn = _validate_ro_conn(uri)
        except sqlite3.OperationalError:
            if use_immutable or core.win_fs_path(wal_src).exists(): raise
            core._check_sqlite_journal(journal_src, allow_zero_nlink=False)
            conn = _validate_ro_conn(clean.as_uri() + '?mode=ro&immutable=1')
        yield (conn, True)
    finally:
        if conn is not None:
            with contextlib.suppress(sqlite3.Error, OSError):
                conn.close()

def _discover_codex_db_files(home: Path, prefix: str) -> list[Path]:
    pattern = re.compile(f'^{re.escape(prefix)}_(\\d+)\\.sqlite$', re.I); numbered: list[tuple[int, Path]] = []
    try:
        for entry in core.win_fs_path(home).iterdir():
            clean_e = core.strip_win_extended_drive(entry)
            if (m := pattern.match(clean_e.name)) and core.is_safe_local_path(clean_e) and core.win_fs_path(clean_e).is_file():
                numbered.append((int(m.group(1), 10), clean_e))
    except OSError: return []
    numbered.sort(key=lambda item: item[0], reverse=True); return [p for _ver, p in numbered]

def _table_indexed_lead_cols(conn: Any, q_table: str, info: list[Any]) -> set[str]:
    indexes = list(conn.execute(f'PRAGMA index_list({q_table})'))
    indexed: set[str] = {r[1] for r in info if r[5] == 1 and r[2].upper() == 'INTEGER'} if not any((idx[3] == 'pk' for idx in indexes)) else set()
    for idx_row in indexes:
        if len(idx_row) >= 5 and idx_row[4] or not isinstance((idx_name := idx_row[1]), str) or (not idx_name): continue
        idx_cols = list(conn.execute(f'PRAGMA index_xinfo({core.quote_sqlite_ident(idx_name)})'))
        if idx_cols and isinstance(idx_cols[0][2], str) and (str(idx_cols[0][4]).upper() == 'BINARY'): indexed.add(idx_cols[0][2])
    return indexed
_SQLITE_WANT_COLS = (*_SESSION_FIELDS, 'item_json', 'role', 'sender', 'source', 'author', 'type', 'item_type', 'agent_id', 'agentId', 'hidden', 'is_hidden', 'isHidden', 'isSidechain', 'is_sidechain', 'isMeta', 'is_meta', 'isCompactSummary', 'is_compact_summary', 'thought', 'parentConversationId', 'workflowId', 'swarmId', 'visible', 'visibility', 'channel', 'turn_id', 'turnId', 'message_id', 'messageId', 'step_index', 'content', 'prompt', 'text', 'body', 'timestamp', 'created_at_ms', 'created_at')

def extract_codex_sqlite_user_words(session_id: str, codex_home: Path | None=None) -> list[dict[str, Any]]:
    """从 Codex SQLite 快照只读恢复用户原话。"""
    try:
        from runtime.l1_continuity import session_store
    except ModuleNotFoundError as _exc:
        if not (_exc.name == 'runtime' or (_exc.name or '').startswith('runtime.')): raise
        from _lib import session_store  # type: ignore[no-redef]
    return session_store._query_codex_sqlite_words(sys.modules[__name__], session_id, codex_home)

def _has_reasoning(node: dict[str, Any]) -> bool:
    if any((isinstance((v := node.get(k)), str) and v.strip() for k in ('thinking', 'thought', 'reasoning_content', 'encrypted_content'))):
        return True
    if str(node.get('type') or '').lower() in ('thinking', 'reasoning'): return True
    return isinstance((s := node.get('summary')), list) and any((isinstance(x, dict) and str(x.get('text') or '').strip() for x in s))

def _row_interrupted(row: dict[str, Any]) -> bool:
    kind = str(row.get('type') or '').casefold()
    return kind in ('turn_aborted', 'turn_failed', 'turn_cancelled', 'turn_canceled', 'error', 'error_message') or any((row.get(k) for k in ('error', 'is_error', 'cancelled', 'canceled', 'aborted'))) or any((str(row.get(k) or '').casefold() in _INTERRUPTED_STATUSES for k in ('status', 'terminationReason', 'stop_reason', 'finish_reason', 'reason')))

def _has_tool_calls_field(node: dict[str, Any]) -> bool:
    return bool(node.get('tool_calls') or node.get('toolCalls') or isinstance(node.get('toolCall'), dict))

def _row_kind_pay_msg(row: dict[str, Any]) -> tuple[str, dict[str, Any] | None, dict[str, Any]]:
    return (str(row.get('type') or '').casefold(), row['payload'] if isinstance(row.get('payload'), dict) else None, row['message'] if isinstance(row.get('message'), dict) else row)

def _row_is_assistant_step(row: dict[str, Any]) -> bool:
    kind, pay, msg = _row_kind_pay_msg(row)
    if kind.startswith('api-request'): return False
    if kind == 'event_msg' and pay: return str(pay.get('type') or '').lower() in ('agent_message', 'agent_reasoning')
    if kind == 'response_item' and pay:
        pt = str(pay.get('type') or '').lower()
        return pt == 'reasoning' or (pt == 'message' and str(pay.get('role') or '').lower() in ('assistant', 'model', 'agent'))
    if kind in ('cortex_step_type_planner_response', 'planner_response', 'model_response', 'agentmessage', 'agent_message', 'agentreasoning', 'agent_reasoning') or isinstance(row.get('plannerResponse'), dict):
        return True
    return str(msg.get('role') or kind).lower() in ('assistant', 'model', 'agent')

def _is_tool_response_row(row: dict[str, Any]) -> bool:
    kind, pay, msg = _row_kind_pay_msg(row)
    if kind in ('tool_response', 'cortex_step_type_tool_response', 'tool_result', 'cortex_step_type_tool_result', 'function_call_output', 'custom_tool_call_output') or isinstance(row.get('toolResponse'), dict):
        return True
    if kind == 'response_item' and pay:
        pt = str(pay.get('type') or '').lower()
        if pt in ('function_call_output', 'custom_tool_call_output', 'local_shell_call_output', 'web_search_call_output', 'tool_search_output') or pt.endswith('_call_output'):
            return True
    if str(msg.get('role') or kind).lower() == 'tool': return True
    return isinstance((c := msg.get('content')), list) and any((isinstance(b, dict) and str(b.get('type') or '').lower() in ('tool_result', 'server_tool_result') for b in c))

def _row_dispatches_tool(row: dict[str, Any]) -> bool:
    kind, pay, msg = _row_kind_pay_msg(row)
    if kind.startswith('api-request'): return False
    if kind in ('cortex_step_type_tool_call', 'tool_call', 'commandexecution', 'mcptoolcall', 'subagentactivity') or _is_valid_card_call_row(row):
        return True
    if kind == 'response_item' and pay:
        return str(pay.get('type') or '').lower() in ('function_call', 'custom_tool_call', 'local_shell_call', 'web_search_call')
    if kind in ('cortex_step_type_planner_response', 'planner_response', 'model_response') or isinstance(row.get('plannerResponse'), dict):
        pr = row['plannerResponse'] if isinstance(row.get('plannerResponse'), dict) else row
        return _has_tool_calls_field(pr) or isinstance(row.get('toolCall'), dict)
    if str(msg.get('role') or kind).lower() in ('assistant', 'model', 'agent'):
        return _has_tool_calls_field(msg) or (isinstance((c := msg.get('content')), list) and any((isinstance(b, dict) and str(b.get('type') or '').lower() in ('tool_use', 'server_tool_use') for b in c)))
    return False

def _tool_call_entry_args(tc: Any) -> dict[str, Any] | None:
    if not isinstance(tc, dict): return None
    raw_args = next((tc[k] for k in ('args', 'arguments', 'input') if tc.get(k) is not None), None)
    if raw_args is None and isinstance((fn := tc.get('function')), dict): raw_args = fn.get('arguments')
    if isinstance(raw_args, str):
        try:
            raw_args = json.loads(raw_args)
        except (ValueError, RecursionError): return None
    return raw_args if isinstance(raw_args, dict) else None

def _nonneg_int(val: Any) -> int:
    return val if type(val) is int and val >= 0 else 0

def _extract_row_context_tokens(row: dict[str, Any]) -> int | None:
    kind = str(row.get('type') or '').strip().casefold(); pay = row.get('payload') if isinstance(row.get('payload'), dict) else None
    if kind == 'token_count' or (kind == 'event_msg' and pay and (str(pay.get('type') or '').strip().casefold() == 'token_count')):
        node = pay if kind == 'event_msg' and pay else row
        if isinstance((info := node.get('info')), dict) and isinstance((last_u := info.get('last_token_usage')), dict):
            if type(last_u.get('input_tokens')) is int and last_u['input_tokens'] >= 0: return last_u['input_tokens']
        return None
    if isinstance((msg := row.get('message')), dict) and isinstance((u := msg.get('usage')), dict):
        cc_keys = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')
        if any((type(u.get(k)) is int and u[k] >= 0 for k in cc_keys)): return sum((_nonneg_int(u.get(k)) for k in cc_keys))
    pr = row.get('plannerResponse') if isinstance(row.get('plannerResponse'), dict) else None
    agy_sources = (row, pr) if pr is not None else (row,)
    if any((type(src.get(k)) is int and src[k] >= 0 for src in agy_sources for k in ('input_tokens', 'cache_read_tokens', 'inputTokens', 'cacheReadTokens'))):
        inp = max((_nonneg_int(src.get(k)) for src in agy_sources for k in ('input_tokens', 'inputTokens')), default=0)
        cache_r = max((_nonneg_int(src.get(k)) for src in agy_sources for k in ('cache_read_tokens', 'cacheReadTokens')), default=0)
        return inp + cache_r
    return None
_CURSOR_COUNT_MINS: tuple[tuple[str, int], ...] = (('file_size', 0), ('scan_offset', 0), ('user_turn_count', 0), ('substantive_user_turns', 0), ('turn_tool_steps', 0), ('total_tool_steps', 0), ('checkpoint_count', 0), ('latest_context_tokens', 0), ('latest_checkpoint_step', -1), ('latest_user_step', -1))

def _valid_cursor_counts(cursor: dict[str, Any]) -> bool:
    return all((type((v := cursor.get(k, m))) is int and v >= m for k, m in _CURSOR_COUNT_MINS))

def _empty_turn_activity() -> dict[str, Any]:
    return {**dict(_CURSOR_COUNT_MINS), 'unindexed_user_input': False, 'pending_cards': [], 'last_user_digest': '', 'seen_user_step_keys': [], 'chain_digest': ''}

def failed_turn_activity(prev_cursor: dict[str, Any] | None=None) -> dict[str, Any]:
    empty = _empty_turn_activity()
    if isinstance(prev_cursor, dict) and _valid_cursor_counts(prev_cursor):
        return {**empty, **{k: prev_cursor[k] for k in empty if k in prev_cursor}, 'read_failed': True}
    return {**empty, 'read_failed': True}

def inspect_turn_activity(path: Path, session_id: str='', prev_cursor: dict[str, Any] | None=None, *, _path_verified: bool=False, new_user_events: list[tuple[str, str, bool]] | None=None, _expected_stat: os.stat_result | None=None, _verify_content: bool=False) -> dict[str, Any]:
    """单描述符单遍扫描会话轮次、压缩步号与摘要链。"""
    empty = _empty_turn_activity()
    if not path: return empty
    orig_events_len = len(new_user_events) if new_user_events is not None else 0
    def _read_failed() -> dict[str, Any]:
        if new_user_events is not None: del new_user_events[orig_events_len:]
        return failed_turn_activity(prev_cursor)
    probe_status: dict[str, Any] = {}; lstat_box: list[os.stat_result] = []
    target = resolve_transcript_target(Path(path), verified=_path_verified or _expected_stat is not None, _status=probe_status, _lstat_out=lstat_box)
    if target is None: return _read_failed() if probe_status.get('read_failed') else empty
    fs_target, is_zst = (core.win_fs_path(target), _is_zstd_transcript(target))
    def _stat_ok(cur: os.stat_result) -> bool:
        if _expected_stat is None: return True
        if not os.path.samestat(cur, _expected_stat): return False
        return cur.st_size == _expected_stat.st_size and cur.st_mtime_ns == _expected_stat.st_mtime_ns if is_zst else cur.st_size >= _expected_stat.st_size
    try:
        st_info = lstat_box[0] if lstat_box else fs_target.lstat()
        if _is_unsafe_link_or_reparse_stat(st_info) or not stat.S_ISREG(st_info.st_mode) or (not _stat_ok(st_info)):
            return _read_failed()
        if not lstat_box and (not stat.S_ISREG(fs_target.stat().st_mode)): return _read_failed()
        file_size = st_info.st_size
    except OSError: return _read_failed()
    user_turn_count = substantive_user_turns = turn_tool_steps = total_tool_steps = checkpoint_count = latest_context_tokens = 0
    latest_checkpoint_step = -1; frames = _UserFrames(session_id, _transcript_sessions(target, session_id))
    file_id = hashlib.sha256(os.fsencode(os.path.normcase(str(target))) + f':{st_info.st_dev}:{st_info.st_ino}:{session_id}'.encode('utf-8', 'surrogatepass')).hexdigest()
    identity = {'file_id': file_id, 'mtime_ns': st_info.st_mtime_ns, 'ctime_ns': st_info.st_ctime_ns}
    prev_off_int, prev_fsize, prev_chain, prev_boundary, chain, prev_poff, prev_pdig = (0, 0, '', '', '', -1, '')
    has_prev_off = has_prev_fsize = has_ppart = bad_shape = same_ts = False; opened_stat = st_info
    def _result(off: int, bnd: str, rst: bool, pfx: bool, ost: os.stat_result, trimmed: bool=False, p_off: int=-1, p_dig: str='') -> dict[str, Any]:
        return {'user_turn_count': user_turn_count, 'substantive_user_turns': substantive_user_turns, 'turn_tool_steps': turn_tool_steps, 'total_tool_steps': total_tool_steps, 'checkpoint_count': checkpoint_count, 'latest_context_tokens': latest_context_tokens, 'latest_checkpoint_step': latest_checkpoint_step, 'file_size': file_size, 'scan_offset': off, 'last_user_digest': frames.last_digest, 'seen_user_step_keys': list(frames.seen), 'latest_user_step': frames.latest_user_step, 'unindexed_user_input': frames.unindexed_user_input, 'pending_cards': [list(c) for c in frames.pending], 'pending_card_session': frames.pending_session, 'boundary_digest': bnd, 'chain_digest': chain, 'prefix_chain_matched': pfx, 'cursor_reset': rst, '_opened_stat': ost, '_is_zst': is_zst, **({'partial_line_offset': p_off, 'partial_line_digest': p_dig} if p_dig else {}), **({'seen_trimmed': True} if trimmed else {}), **identity}
    if isinstance(prev_cursor, dict):
        prev_off = prev_cursor.get('scan_offset'); has_prev_off = bool(prev_off)
        if type(prev_off) is int and prev_off > 0: prev_off_int = prev_off
        raw_pfs = prev_cursor.get('file_size')
        if type(raw_pfs) is int and raw_pfs >= 0: prev_fsize, has_prev_fsize = (raw_pfs, True)
        if isinstance(prev_cursor.get('chain_digest'), str): prev_chain = prev_cursor['chain_digest']
        if isinstance(prev_cursor.get('boundary_digest'), str): prev_boundary = prev_cursor['boundary_digest']
        has_pkeys = 'partial_line_offset' in prev_cursor or 'partial_line_digest' in prev_cursor
        r_po, r_pd = (prev_cursor.get('partial_line_offset'), prev_cursor.get('partial_line_digest'))
        bad_part = has_pkeys and (not (type(r_po) is int and r_po == prev_off_int and isinstance(r_pd, str) and (len(r_pd) == 64)))
        if has_pkeys and (not bad_part): prev_poff, prev_pdig, has_ppart = (r_po, r_pd, True)
        has_cursor_keys = all((k in prev_cursor for k in ('total_tool_steps', 'checkpoint_count', 'latest_context_tokens', 'seen_user_step_keys')))
        bad_shape = not has_cursor_keys or not _valid_cursor_counts(prev_cursor) or bad_part or ((prev_cursor.get('pending_cards') or prev_cursor.get('pending_card')) and (not isinstance(prev_cursor.get('pending_card_session'), str)))
        same_ts = prev_cursor.get('mtime_ns') == st_info.st_mtime_ns and prev_cursor.get('ctime_ns') == st_info.st_ctime_ns
        size_same = has_prev_fsize and prev_fsize == st_info.st_size and (file_size == prev_fsize)
        if not _verify_content and (not bad_shape) and prev_chain and (prev_off_int > 0) and (prev_cursor.get('file_id') == file_id) and same_ts and size_same and (is_zst or prev_off_int == file_size):
            chain = prev_chain
            user_turn_count, substantive_user_turns, turn_tool_steps, total_tool_steps, checkpoint_count, latest_context_tokens, latest_checkpoint_step, frames.latest_user_step = (int(prev_cursor.get(k, m)) for k, m in _CURSOR_COUNT_MINS[2:])
            frames.unindexed_user_input = prev_cursor.get('unindexed_user_input') is True
            frames.last_digest = str(prev_cursor.get('last_user_digest') or '')
            if isinstance((raw_seen := prev_cursor.get('seen_user_step_keys')), list):
                frames.seen = dict.fromkeys((s for s in raw_seen[-_MAX_SEEN_STEP_KEYS:] if isinstance(s, str) and s))
            raw_cards = prev_cursor.get('pending_cards', [prev_cursor.get('pending_card')])
            card_session = prev_cursor.get('pending_card_session')
            if isinstance(raw_cards, list) and isinstance(card_session, str) and (not frames.allowed_sessions or card_session in frames.allowed_sessions):
                frames.pending = [(c[0], c[1]) for c in raw_cards if isinstance(c, list) and len(c) == 2 and all((isinstance(x, str) for x in c)) and (c[0] in _QUESTION_CARD_NAMES)]
                frames.pending_session = card_session if frames.pending else ''
            return _result(prev_off_int, prev_boundary, False, True, opened_stat, bool(prev_cursor.get('seen_trimmed')), prev_poff, prev_pdig)
    scan_offset, boundary, poff, pdig = (0, '', -1, '')
    same_file = isinstance(prev_cursor, dict) and prev_cursor.get('file_id') == file_id
    prefix_chain_matched = hit_prev_off = boundary_matched = hit_ppart = force_reset = False
    pre_ev: list[tuple[str, str, bool]] = []; post_ev: list[tuple[str, str, bool]] = []
    def _pdig(raw: bytes) -> str:
        return hashlib.sha256(raw.rstrip(b'\r\n')).hexdigest()
    def _same_part(s: int, raw: bytes) -> bool:
        ok_pfx = prev_off_int == 0 or (hit_prev_off and prefix_chain_matched and (is_zst or boundary_matched))
        return not force_reset and has_ppart and (not bad_shape) and same_file and (s == prev_poff) and ok_pfx and (_pdig(raw) == prev_pdig)
    def _count_utext(row: dict[str, Any], kind_u: str, raw_utext: str, card_ans: str, start_off: int, to_pre: bool) -> bool:
        nonlocal user_turn_count, substantive_user_turns, turn_tool_steps
        if not (utext := (card_ans or raw_utext)): return False
        step = _extract_row_step_index(row)
        if new_user_events is not None and (card_ans or (kind_u in ('USER_INPUT', 'CORTEX_STEP_TYPE_USER_INPUT') and step is not None)):
            step_tag = step if step is not None else f'offset:{start_off}'
            key = _sha256_utf8(f'card:{frames.card_id}') if card_ans and frames.card_id else user_turn_key(row) or f"step:{_sha256_utf8(f'{kind_u}:{step_tag}')[:59]}"
            (pre_ev if to_pre else post_ev).append((utext, key, bool(card_ans)))
        user_turn_count += 1
        if card_ans or not is_low_signal_ping(utext): substantive_user_turns += 1
        turn_tool_steps = 0; return True
    try:
        for _attempt in range(2):
            scan_offset = consumed_end = user_turn_count = substantive_user_turns = turn_tool_steps = 0
            total_tool_steps = checkpoint_count = latest_context_tokens = 0
            latest_checkpoint_step, chain, poff, pdig = (-1, '', -1, '')
            frames = _UserFrames(session_id, _transcript_sessions(target, session_id)); boundary_hasher = hashlib.sha256()
            prefix_chain_matched = hit_prev_off = boundary_matched = hit_ppart = False; pre_ev.clear(); post_ev.clear()
            truncated_mid_scan = False
            with _open_transcript_stream(target, st_info, _expected_stat) as (line_iter, fp, obox):
                if not is_zst:
                    opened_stat = obox[0]
                    if not _stat_ok(opened_stat): raise OSError('transcript identity changed')
                    file_size = opened_stat.st_size
                for _s, line_end, raw_line, complete in line_iter:
                    _check_first_stream_line_not_delegated(_s, line_end, raw_line, first_unseen=not frames.saw_first_row)
                    if not complete:
                        consumed_end, sp = (max(scan_offset, line_end), _same_part(_s, raw_line)); hit_ppart = hit_ppart or sp
                        row, raw_utext, card_ans = frames.consume(raw_line)
                        if not frames.file_rejected and row is not None and _count_utext(row, str(row.get('type') or '').strip().upper(), raw_utext, card_ans, _s, sp):
                            poff, pdig = (_s, _pdig(raw_line))
                        break
                    scan_offset = consumed_end = line_end
                    if not is_zst: _update_hasher_span(boundary_hasher, fp, _s, line_end, raw_line)
                    chain = _chain_step(chain, _s, raw_line)
                    if not force_reset and prev_off_int > 0 and (line_end == prev_off_int):
                        hit_prev_off = True
                        if prev_chain: prefix_chain_matched = chain == prev_chain
                        if not is_zst: boundary_matched = boundary_hasher.hexdigest() == prev_boundary
                    sp = _same_part(_s, raw_line); row, raw_utext, card_ans = frames.consume(raw_line)
                    if frames.file_rejected: break
                    hit_ppart = hit_ppart or sp
                    if row is None: continue
                    kind_u = str(row.get('type') or '').strip().upper()
                    if kind_u in ('CHECKPOINT', 'CORTEX_STEP_TYPE_CHECKPOINT'):
                        cp_step = _extract_row_step_index(row)
                        if cp_step is None:
                            if 'step_index' in row: continue
                            cp_step = -1
                        if cp_step < 0 or cp_step > latest_checkpoint_step: checkpoint_count += 1
                        if cp_step > latest_checkpoint_step: latest_checkpoint_step = cp_step
                        continue
                    if (ctx_tok := _extract_row_context_tokens(row)) is not None and ctx_tok > 0: latest_context_tokens = ctx_tok
                    if _count_utext(row, kind_u, raw_utext, card_ans, _s, not force_reset and prev_off_int > 0 and (line_end <= prev_off_int) or sp):
                        continue
                    if kind_u not in ('SYSTEM_MESSAGE', 'CORTEX_STEP_TYPE_SYSTEM_MESSAGE') and _row_dispatches_tool(row):
                        turn_tool_steps += 1; total_tool_steps += 1
                if not is_zst and fp is not None:
                    live_st = os.fstat(fp.fileno())
                    if live_st.st_size < consumed_end or not _stat_ok(live_st):
                        if _attempt == 0 and _expected_stat is None:
                            force_reset = truncated_mid_scan = True; st_info = live_st
                            identity = {'file_id': file_id, 'mtime_ns': live_st.st_mtime_ns, 'ctime_ns': live_st.st_ctime_ns}
                        else: raise OSError('transcript truncated during scan')
                    else: opened_stat, file_size = (live_st, live_st.st_size)
                elif is_zst and obox: opened_stat = obox[0]
                boundary = '' if is_zst else boundary_hasher.hexdigest() if scan_offset > 0 else ''
            if not truncated_mid_scan: break
    except (OSError, ValueError, EOFError, zstd.ZstdError): return _read_failed()
    def _prev_cnt(k: str, lo: int=0) -> int:
        v = prev_cursor.get(k) if isinstance(prev_cursor, dict) else lo; return v if type(v) is int and v >= lo else lo
    prev_cp_cnt, prev_cp_stp, prev_ustp = (_prev_cnt('checkpoint_count'), _prev_cnt('latest_checkpoint_step', -1), _prev_cnt('latest_user_step', -1))
    missed_cp = checkpoint_count < prev_cp_cnt or (prev_cp_stp >= 0 and latest_checkpoint_step < prev_cp_stp)
    part_mut = has_ppart and (not hit_ppart)
    shrunk_counts = user_turn_count < _prev_cnt('user_turn_count') or substantive_user_turns < _prev_cnt('substantive_user_turns') or total_tool_steps < _prev_cnt('total_tool_steps') or (prev_ustp >= 0 and frames.latest_user_step < prev_ustp)
    shrunk_prev = same_file and (shrunk_counts or (has_prev_fsize and file_size < prev_fsize) or (not is_zst and prev_off_int > 0 and (file_size < prev_off_int)))
    bad_cur = force_reset or missed_cp or shrunk_prev or part_mut or frames.file_rejected
    if bad_cur: prefix_chain_matched = False
    elif hit_ppart and prev_off_int == 0: prefix_chain_matched = True
    zst_same = same_ts and has_prev_fsize and (file_size == prev_fsize)
    continued = bool(not bad_cur and (not bad_shape) and same_file and (prev_off_int > 0 and prev_chain and hit_prev_off and prefix_chain_matched and (zst_same and scan_offset == prev_off_int if is_zst else boundary_matched) or (prev_off_int == 0 and hit_ppart and (zst_same if is_zst else True))))
    reset = bool(force_reset or missed_cp or shrunk_prev or part_mut or ((has_prev_off or has_ppart) and (not continued)))
    if new_user_events is not None:
        if not (continued or prefix_chain_matched): new_user_events.extend(pre_ev)
        new_user_events.extend(post_ev)
    return _result(scan_offset, boundary, reset, prefix_chain_matched, opened_stat, False, poff, pdig)

def _reject_first_assistant_scan_line(raw_line: bytes, sessions: frozenset[str]) -> bool:
    if raw_line == _OVERSIZED_FIRST_LINE: return True
    if not raw_line.strip(): return False
    try:
        first_row = json.loads(raw_line.decode('utf-8', errors='replace'))
    except (ValueError, RecursionError): return False
    return _is_delegated_first_row(first_row) or _is_mismatched_session_meta(first_row, sessions)

def inspect_last_assistant_turn(path: Path, session_id: str='', *, _path_verified: bool=False) -> tuple[str, bool, bool, bool]:
    """检查末轮助手回复文本、推理、工具调用与中断状态。"""
    target = resolve_transcript_target(Path(path) if path else None, verified=_path_verified)
    if target is None: return ('', False, False, False)
    fs_target, sessions = (core.win_fs_path(target), _transcript_sessions(target, session_id)); visible_parts: list[str] = []
    seen: dict[str, None] = {}; has_thought = has_tool_call = interrupted = False; first_box: list[bytes] = []
    def _reset_after_tool() -> None:
        nonlocal has_thought, has_tool_call; visible_parts.clear(); has_thought = has_tool_call = False
    def _commit_step(txt: str, step_tool: bool, row_intr: bool, thought: bool=False) -> None:
        nonlocal has_thought, has_tool_call, interrupted
        if has_tool_call: _reset_after_tool()
        has_thought = has_thought or thought
        if txt: visible_parts.append(txt)
        has_tool_call, interrupted = (step_tool, interrupted and row_intr)
    try:
        if _is_zstd_transcript(target):
            line_iter: Iterable[tuple[int, int, bytes, bool]] = list(_iter_zstd_lf_lines(target, tail_bytes=262144, _first_line_out=first_box))
            if first_box and _reject_first_assistant_scan_line(first_box[0], sessions): return ('', False, False, False)
            ctx_mgr: Any = contextlib.nullcontext()
        else:
            st_l = fs_target.lstat()
            if _is_unsafe_link_or_reparse_stat(st_l) or not stat.S_ISREG(st_l.st_mode): return ('', False, False, False)
            ctx_mgr = fp = fs_target.open('rb'); opened = os.fstat(fp.fileno())
            if not os.path.samestat(st_l, opened) or not stat.S_ISREG(opened.st_mode):
                fp.close(); return ('', False, False, False)
            while (head_ln := fp.readline(core.CODEX_META_HEAD_BYTES + 1)):
                if len(head_ln) > core.CODEX_META_HEAD_BYTES and (not head_ln.endswith(b'\n')):
                    fp.close(); return ('', False, False, False)
                if head_ln.strip():
                    if _reject_first_assistant_scan_line(head_ln, sessions):
                        fp.close(); return ('', False, False, False)
                    break
            start = max(0, opened.st_size - 262144)
            if start > 0:
                fp.seek(start - 1); fp.readline()
            else: fp.seek(0)
            line_iter = core.iter_jsonl_lf_lines(fp, start_offset=fp.tell())
        with ctx_mgr:
            for _s, _e, raw_line, _c in line_iter:
                if not raw_line.strip(): continue
                try:
                    row = json.loads(raw_line.decode('utf-8', errors='replace'))
                except (ValueError, RecursionError): continue
                if not isinstance(row, dict) or not _same_session(row, sessions) or _is_auxiliary_row(row, include_host_steps=False):
                    continue
                text = _record_user_text(row, sessions)
                if text and _repeated_step(row, _turn_digest(row, text), seen): continue
                if text or _is_reactive_wakeup_row(row):
                    _reset_after_tool(); interrupted = False; continue
                if _is_auxiliary_row(row, include_host_steps=True): continue
                kind, row_intr = (str(row.get('type') or '').casefold(), any((_row_interrupted(obj) for obj in _message_records(row))))
                if row_intr: interrupted = True
                if _is_tool_response_row(row):
                    _reset_after_tool(); interrupted = interrupted and row_intr; continue
                pay = row.get('payload') if isinstance(row.get('payload'), dict) else None
                if kind in ('cortex_step_type_tool_call', 'tool_call'): has_tool_call, interrupted = (True, interrupted and row_intr)
                elif kind == 'event_msg' and pay:
                    pk = str(pay.get('type') or '').lower()
                    if pk == 'agent_message' and isinstance(pay.get('message'), str) and pay['message'].strip():
                        _commit_step(pay['message'].strip(), False, row_intr)
                    elif pk == 'agent_reasoning': _commit_step('', False, row_intr, True)
                    elif pk == 'turn_aborted': interrupted = True
                elif kind == 'response_item' and pay:
                    pt = str(pay.get('type') or '').lower()
                    if pt in ('function_call', 'custom_tool_call', 'local_shell_call', 'web_search_call'):
                        has_thought = has_thought or _has_reasoning(pay)
                        has_tool_call, interrupted = (True, interrupted and row_intr)
                    elif pt == 'message' and str(pay.get('role') or '').lower() == 'assistant':
                        _commit_step(_blocks_to_text(pay.get('content')).strip(), False, row_intr, _has_reasoning(pay))
                    elif pt == 'reasoning' or _has_reasoning(pay): _commit_step('', False, row_intr, True)
                elif kind in ('cortex_step_type_planner_response', 'planner_response', 'model_response') or isinstance(row.get('plannerResponse'), dict):
                    pr = row['plannerResponse'] if isinstance(row.get('plannerResponse'), dict) else row
                    step_tool = _has_tool_calls_field(pr) or isinstance(row.get('toolCall'), dict)
                    txt = str(pr.get('response') or pr.get('text') or _blocks_to_text(pr.get('content')) or '').strip()
                    _commit_step(txt, step_tool, row_intr, _has_reasoning(pr) or (pr is not row and _has_reasoning(row)))
                else:
                    msg = row['message'] if isinstance(row.get('message'), dict) else row
                    if str(msg.get('role') or kind).lower() in ('assistant', 'model', 'agent'):
                        thought = _has_reasoning(msg) or (msg is not row and _has_reasoning(row))
                        step_has_tool, content = (_has_tool_calls_field(msg), msg.get('content'))
                        for blk in content if isinstance(content, list) else ():
                            if isinstance(blk, dict):
                                thought = thought or _has_reasoning(blk)
                                step_has_tool = step_has_tool or str(blk.get('type') or '').lower() in ('tool_use', 'server_tool_use')
                        _commit_step(_blocks_to_text(content).strip(), step_has_tool, row_intr, thought)
    except (OSError, ValueError, EOFError, zstd.ZstdError): return ('', False, False, False)
    return ('\n'.join(visible_parts).strip(), has_thought, has_tool_call, interrupted)

def _all_raw_text(content: Any) -> str:
    if isinstance(content, str): return content
    if isinstance(content, dict):
        parts_d = [_all_raw_text(content.get(k)) for k in ('content', 'text', 'message') if content.get(k) is not None]
        return '\n'.join((p for p in parts_d if p))
    if not isinstance(content, list): return ''
    parts = [item if isinstance(item, str) else _all_raw_text(item) for item in content if isinstance(item, (str, dict))]
    return '\n'.join((p for p in parts if p))

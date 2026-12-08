# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.observability - 四端通用旁路事件流、双时间戳心跳与纯离线只读观察引擎。

严格遵循纯 Python 3.11+ 标准库、四端对等（Antigravity / Codex / Claude Code / DSH）、
零自研界面、不做 --detach；运行中通过有界非阻塞队列 + 单写者线程将脱敏事件落盘至
`<plan_dir>/traces/<run_id>_<stream_id>.jsonl`，并按 <= 1 次/2 秒节流（起止必写）
原子刷新 `<plan_dir>/live/<run_id>.json`（分离 last_heartbeat_at 与 last_progress_at）。
"""

from __future__ import annotations

import atexit
import contextlib
import datetime
import json
import math
import os
import re
import stat
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import _facade
from .catalog import _redact_runtime_secret
from .config import (
    HarnessError,
    _atomic_json,
    _headless_tunables,
    _is_link,
    _positive_int,
    _safe_state_id,
)
from .engines import _load_stream_event, _stream_event_parts, _stream_output_channels

LIVE_SCHEMA_VERSION = 1
TRACE_PAGE_MAX_BYTES = 64 * 1024
TRACE_LINE_MAX_BYTES = 8 * 1024
TRACE_QUEUE_MAXSIZE = 2048
HEARTBEAT_INTERVAL_SEC = 2.0
_SUMMARY_MAX_BYTES = 512
BOARD_ENTRY_MAX_BYTES = 4096
BOARD_LINE_MAX_BYTES = 6 * 1024
BOARD_MAX_ENTRIES_PER_STREAM = 128
_MIN_OBSERVER_LEASE_SEC = 30.0
_LEASE_PROGRESS_EVENT_TYPES = frozenset({
    'reasoning', 'assistant', 'tool_call', 'tool_result', 'turn_completed', 'verify_output',
})

TERMINAL_LIVE_STATUSES = frozenset({
    'ok', 'partial', 'failed', 'timeout', 'cancelled', 'scope_violation',
    'quota_exhausted', 'blocked', 'worktree_commit_conflict', 'worktree_commit_error',
    'verification_failed', 'invalid_output', 'not_found', 'upstream_wave_failed',
    'ticket_invalid', 'session_not_resumable', 'not_ready',
})

_TOOL_RESULT_TYPES = frozenset({
    'tool_result', 'tool/result', 'function_call_output', 'custom_tool_call_output',
    'local_shell_call_output', 'exec_command_end', 'web_search_call_output',
})
_INIT_TYPES = frozenset({'init', 'thread.started', 'session', 'session_meta', 'turn.started'})
_ERROR_TYPES = frozenset({'error', 'turn.failed', 'thread.failed', 'stream.error', 'fatal'})
_USAGE_TYPES = frozenset({'turn.completed', 'usage', 'metrics', 'token_count'})

_SOFT_DENY_RE = re.compile(r'soft-denying|permission\s+soft[- ]?den', re.I)
_RETRY_WARN_RE = re.compile(r'\bretrying\b|\brate[- ]?limit\b|429\b|transient\s+error', re.I)


def _dispatch_attr(name: str) -> Any:
    override = _facade.resolve(name, None)
    if override is not None:
        return override
    try:
        from . import dispatch as _dispatch
        return getattr(_dispatch, name)
    except (ImportError, AttributeError):
        return None


def _safe_stream_segment(stream_id: str) -> str:
    text = str(stream_id or '').strip().replace(':', '-colon-')
    cleaned = re.sub(r'[^A-Za-z0-9_.-]+', '_', text)
    while '..' in cleaned:
        cleaned = cleaned.replace('..', '_')
    cleaned = cleaned.strip('._')
    return (cleaned[:128] if cleaned else 'S1')


def _trace_path_join(traces_dir: Path, run_id: str, stream_id: str) -> Path:
    return traces_dir / f'{run_id}_{_safe_stream_segment(stream_id)}.jsonl'


def _board_tier_for_event(event_type: str) -> Optional[str]:
    if event_type == 'assistant':
        return 'assistant_finding'
    if event_type in ('tool_call', 'tool_result', 'verify_output'):
        return 'tool_verified'
    if event_type == 'reasoning':
        return 'reasoning_note'
    return None


def _utc_iso(epoch: Optional[float] = None) -> str:
    ts = time.time() if epoch is None else float(epoch)
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).isoformat()


def _truncate_utf8(text: str, max_bytes: int) -> str:
    raw = str(text or '')
    if max_bytes <= 0 or not raw:
        return ''
    encoded = raw.encode('utf-8', errors='replace')
    if len(encoded) <= max_bytes:
        return encoded.decode('utf-8')
    suffix = '.' * min(3, max_bytes)
    return encoded[:max_bytes - len(suffix)].decode('utf-8', errors='ignore') + suffix


def _redact_obs_value(value: Any) -> Any:
    redact_fn = _dispatch_attr('_redact_public')
    if callable(redact_fn):
        try:
            return redact_fn(value)
        except Exception:
            pass
    if isinstance(value, str):
        return _redact_runtime_secret(value)
    if isinstance(value, dict):
        return {k: _redact_obs_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_obs_value(v) for v in value]
    return value


def _path_has_unsafe_link(path: Path, stop_at: Optional[Path] = None) -> bool:
    try:
        cur = path.absolute()
        stop = stop_at.absolute() if stop_at is not None else None
    except (OSError, ValueError):
        return True
    while True:
        if os.path.lexists(cur) and _is_link(cur):
            return True
        if stop is not None and cur == stop:
            break
        if cur.parent == cur:
            break
        cur = cur.parent
    return False


def _extract_event_summary(obj: Dict[str, Any], raw_line: str) -> str:
    for node in (obj, obj.get('item'), obj.get('payload'), obj.get('data'), obj.get('result')):
        if not isinstance(node, dict):
            continue
        for key in ('summary', 'name', 'tool', 'command', 'message', 'text', 'delta', 'status', 'subtype'):
            val = node.get(key)
            if isinstance(val, str) and val.strip():
                return val
    return raw_line


def _diagnostic_warning(text: str) -> Optional[str]:
    if _SOFT_DENY_RE.search(text):
        return 'soft_denying'
    if _RETRY_WARN_RE.search(text):
        return 'transient_retry'
    return None


def normalize_stream_line(
    prefix: str,
    stream_name: str,
    line: str,
    *,
    is_verify: bool = False,
    now_epoch: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """按结构化协议识别进展。告警与心跳只更新存活时间。"""
    stripped = str(line or '').strip().lstrip('\ufeff')
    if not stripped:
        return None
    epoch = time.time() if now_epoch is None else float(now_epoch)
    client = str(prefix or '').strip().lower()
    parsed = None
    if stripped.startswith('{') and stripped.endswith('}'):
        with contextlib.suppress(ValueError, RecursionError):
            parsed = _load_stream_event(stripped)

    bounded_raw = stripped if len(stripped) <= 16384 else (stripped[:12288] + ' ... ' + stripped[-2048:])
    summary, raw_type, warning = bounded_raw, None, None
    event_type = 'heartbeat'
    if isinstance(parsed, dict):
        outer = str(parsed.get('type') or parsed.get('event') or '').strip().lower()
        kind, node, blocks = _stream_event_parts(parsed)
        raw_type = outer or kind or None
        subtype = str(parsed.get('subtype') or node.get('subtype') or '').strip().lower()
        status = str(parsed.get('status') or node.get('status') or '').strip().lower()
        summary = _extract_event_summary(node, bounded_raw)
        assistant, reasoning, has_reasoning, has_tool = _stream_output_channels(kind, node, blocks)
        is_tool_event = bool(
            outer in _TOOL_RESULT_TYPES
            or kind in _TOOL_RESULT_TYPES
            or (outer in ('item.completed', 'item.updated') and kind in ('command_execution', 'mcp_tool_call', 'tool_result'))
        )
        if is_tool_event:
            event_type = 'tool_result'
        elif has_tool and outer not in _ERROR_TYPES and kind not in _ERROR_TYPES and not subtype.startswith('error'):
            event_type = 'tool_call'
        elif outer in _INIT_TYPES or kind in _INIT_TYPES or (outer == 'system' and subtype == 'init'):
            event_type = 'session_init'
        elif (outer in _ERROR_TYPES or kind in _ERROR_TYPES or parsed.get('is_error') is True
                or node.get('is_error') is True or subtype.startswith('error')
                or status in ('error', 'failed') or bool(parsed.get('error'))
                or any(
                    isinstance(rv, int) and not isinstance(rv, bool) and rv != 0
                    for rv in (parsed.get('returncode'), parsed.get('exit_code'), node.get('returncode'), node.get('exit_code'))
                )):
            _rc_err = next(
                (
                    rv for rv in (parsed.get('returncode'), parsed.get('exit_code'), node.get('returncode'), node.get('exit_code'))
                    if isinstance(rv, int) and not isinstance(rv, bool) and rv != 0
                ),
                None,
            )
            _rc_warn = (f'signal_{-_rc_err}' if _rc_err < 0 else f'nonzero_exit_{_rc_err}') if _rc_err is not None else ''
            event_type, warning = 'error', _rc_warn or subtype or status or 'stream_error'
        elif outer in ('warning', 'diagnostic', 'notice') or kind in ('warning', 'diagnostic', 'notice'):
            warning = _diagnostic_warning(summary) or 'stream_warning'
            event_type = 'warning'
        elif outer in _USAGE_TYPES or kind in _USAGE_TYPES or isinstance(parsed.get('usage'), dict):
            event_type = 'turn_completed'
        elif has_reasoning:
            event_type = 'reasoning'
            if reasoning:
                summary = reasoning[0]
        elif assistant:
            event_type, summary = 'assistant', assistant[0]
        elif is_verify and (outer or kind) not in ('keepalive', 'ping', 'heartbeat', 'status'):
            event_type = 'verify_output'
    elif bounded_raw.startswith('AGY_ERROR:'):
        event_type, warning = 'error', 'agy_error'
    else:
        warning = _diagnostic_warning(bounded_raw)
        if warning:
            event_type = 'warning'
        elif is_verify:
            event_type = 'verify_output'
        elif client == 'dsh' and stream_name == 'stdout':
            event_type = 'assistant'

    pre_summary = summary.strip().replace('\r', ' ').replace('\n', ' ')
    if len(pre_summary) > 4096:
        pre_summary = pre_summary[:4096]
    board_tier = _board_tier_for_event(event_type)
    redacted_full_summary = _truncate_utf8(str(_redact_obs_value(pre_summary) or ''), BOARD_ENTRY_MAX_BYTES)
    event = _redact_obs_value({
        'ts': _utc_iso(epoch),
        'epoch': round(epoch, 6),
        'channel': stream_name,
        'client': client or ('verify' if is_verify else ''),
        'event_type': event_type,
        'raw_type': raw_type,
        'is_progress': event_type not in ('heartbeat', 'warning', 'error'),
        'is_lease_progress': event_type in _LEASE_PROGRESS_EVENT_TYPES,
        'warning_code': warning,
        'summary': pre_summary,
    })
    event['summary'] = _truncate_utf8(event['summary'], _SUMMARY_MAX_BYTES)
    if board_tier and redacted_full_summary:
        event['board_entry'] = {
            'ts': event['ts'],
            'epoch': event['epoch'],
            'evidence_tier': board_tier,
            'event_type': event_type,
            'text': redacted_full_summary,
        }
    for key in ('client', 'channel', 'raw_type', 'warning_code'):
        if event[key] is not None:
            event[key] = _truncate_utf8(event[key], 128)
    return event


def _progress_callback(
    prefix: str,
    *,
    observer=None,
    stream_id: str = 'S1',
    is_verify: bool = False,
    on_lease_progress: Optional[Callable[[], None]] = None,
    board_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
):
    lease_holder = [on_lease_progress]

    def on_line(stream_name, line):
        if observer is not None:
            ev = observer.on_process_line(
                stream_id, prefix, stream_name, line, is_verify=is_verify, return_event=True,
            )
            if not isinstance(ev, dict):
                return bool(ev)
        else:
            ev = normalize_stream_line(prefix, stream_name, line, is_verify=is_verify)
            if ev is None:
                return False
        lease_cb = lease_holder[0]
        if ev.get('is_lease_progress') and callable(lease_cb):
            with contextlib.suppress(Exception):
                lease_cb()
        b_entry = ev.get('board_entry')
        if isinstance(b_entry, dict) and callable(board_sink):
            with contextlib.suppress(Exception):
                board_sink(dict(b_entry))
        return bool(ev.get('is_progress'))

    def _bind_lease(cb: Callable[[], None]) -> None:
        lease_holder[0] = cb

    on_line._bind_lease_callback = _bind_lease  # type: ignore[attr-defined]
    return on_line


def _open_regular_no_link(path: Path, flags: int) -> int:
    if _path_has_unsafe_link(path):
        raise OSError(f'拒绝通过链接打开观测文件: {path}')
    parent_stat = path.parent.stat()
    with contextlib.suppress(FileNotFoundError):
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise OSError(f'观测文件须为单链接普通文件: {path}')
    flags |= getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
    directory_fd = fd = None
    try:
        if os.open in os.supports_dir_fd:
            directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0))
            if not os.path.samestat(parent_stat, os.fstat(directory_fd)):
                raise OSError(f'观测目录在打开期间发生变化: {path.parent}')
            fd = os.open(path.name, flags, 0o600, dir_fd=directory_fd)
        else:
            fd = os.open(path, flags, 0o600)
        opened = os.fstat(fd)
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or _path_has_unsafe_link(path)
                or not os.path.samestat(opened, path.lstat())
                or not os.path.samestat(parent_stat, path.parent.stat())):
            raise OSError(f'观测文件在打开期间发生变化: {path}')
        return fd
    except BaseException:
        if fd is not None:
            os.close(fd)
        raise
    finally:
        if directory_fd is not None:
            os.close(directory_fd)


def _open_append_no_link(path: Path) -> int:
    return _open_regular_no_link(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND)


def _trace_json_bytes(event: Dict[str, Any]) -> bytes:
    return json.dumps(event, ensure_ascii=False, separators=(',', ':')).encode('utf-8', errors='replace')


def _compact_trace_event(event: Dict[str, Any], cap: int) -> Dict[str, Any]:
    compact = {
        'ts': _truncate_utf8(str(event.get('ts') or ''), 64) or None,
        'event_type': _truncate_utf8(str(event.get('event_type') or 'unknown'), 64),
        'is_progress': bool(event.get('is_progress')),
        'truncated': True,
        'summary': _truncate_utf8(str(event.get('summary') or ''), 256),
    }
    if len(_trace_json_bytes(compact)) + 2 > cap:
        return {'event_type': 'truncated', 'truncated': True}
    return compact


class RunObserver:
    """无阻塞单写者旁路可观测器：负责 `<plan_dir>/traces/` 与 `<plan_dir>/live/<run_id>.json`。"""

    def __init__(
        self,
        run_id: str,
        plan_dir: Optional[Path],
        *,
        subcommand: str = 'task',
        streams_meta: Optional[Sequence[Dict[str, Any]]] = None,
        ticket_id: Optional[str] = None,
        session_id: Optional[str] = None,
        enabled: bool = True,
        enable_board: Optional[bool] = None,
        heartbeat_interval_sec: Optional[float] = None,
        queue_maxsize: int = TRACE_QUEUE_MAXSIZE,
    ):
        hd = _headless_tunables()
        self.run_id = _safe_state_id(run_id or 'run')
        self.subcommand = str(subcommand or 'task')
        self.enabled = bool(enabled and plan_dir is not None)
        self.enable_board = bool(streams_meta) if enable_board is None else bool(enable_board)
        self.plan_dir = Path(plan_dir).expanduser().absolute() if self.enabled else None
        self.live_dir = (self.plan_dir / 'live') if self.plan_dir is not None else None
        self.traces_dir = (self.plan_dir / 'traces') if self.plan_dir is not None else None
        self.board_dir = (self.plan_dir / 'board') if (self.plan_dir is not None and self.enable_board) else None
        self.live_file = (self.live_dir / f'{self.run_id}.json') if self.live_dir is not None else None
        raw_hb = heartbeat_interval_sec if heartbeat_interval_sec is not None else hd.get('heartbeat_interval_sec', HEARTBEAT_INTERVAL_SEC)
        try:
            interval = float(raw_hb)
            self.heartbeat_interval_sec = max(0.05, interval) if math.isfinite(interval) else HEARTBEAT_INTERVAL_SEC
        except (TypeError, ValueError):
            self.heartbeat_interval_sec = HEARTBEAT_INTERVAL_SEC

        now = time.time()
        now_iso = _utc_iso(now)
        self._lock = threading.Lock()
        self._events_ready = threading.Condition(self._lock)
        self._state_version = 1
        self._finish_status: Optional[str] = None
        self._io_degraded = False
        self._terminal_persisted_on_disk = False
        self._atexit_registered = False
        self._warnings: List[str] = []
        self._stream_states: Dict[str, Dict[str, Any]] = {}
        self._trace_files: Dict[str, str] = {}
        self._board_files: Dict[str, str] = {}
        self._board_counts: Dict[str, int] = {}

        for idx, meta in enumerate(streams_meta or (), 1):
            if not isinstance(meta, dict):
                continue
            sid = str(meta.get('stream_id') or f'S{idx}')
            self._init_stream_entry_locked(sid, meta, now, now_iso)

        self._live_meta: Dict[str, Any] = {
            'schema_version': LIVE_SCHEMA_VERSION,
            'run_id': self.run_id,
            'subcommand': self.subcommand,
            'ticket_id': ticket_id or None,
            'session_id': session_id or None,
            'status': 'running',
            'state_version': self._state_version,
            'started_at': now_iso,
            'started_epoch': round(now, 6),
            'updated_at': now_iso,
            'completed_at': None,
            'last_heartbeat_at': now_iso,
            'last_heartbeat_epoch': round(now, 6),
            'last_progress_at': now_iso,
            'last_progress_epoch': round(now, 6),
        }

        self._queue_limit = max(16, int(queue_maxsize))
        self._queue: deque[Tuple[str, Dict[str, Any], bool]] = deque()
        self._flush_lock = threading.Lock()
        self._trace_fds: Dict[str, int] = {}
        self._board_fds: Dict[str, int] = {}
        self._writer_thread: Optional[threading.Thread] = None

        if self.enabled and self.plan_dir is not None:
            try:
                assert self.live_dir is not None and self.traces_dir is not None
                if (
                    _path_has_unsafe_link(self.plan_dir)
                    or _path_has_unsafe_link(self.live_dir, self.plan_dir)
                    or _path_has_unsafe_link(self.traces_dir, self.plan_dir)
                    or (self.board_dir is not None and _path_has_unsafe_link(self.board_dir, self.plan_dir))
                ):
                    self._io_degraded = True
                    self.enabled = False
                else:
                    self.live_dir.mkdir(parents=True, exist_ok=True)
                    self.traces_dir.mkdir(parents=True, exist_ok=True)
                    if self.board_dir is not None:
                        self.board_dir.mkdir(parents=True, exist_ok=True)
                    if not self._atexit_registered:
                        self._atexit_registered = True
                        atexit.register(self._atexit_finalize)
                    self._flush_live_snapshot()
                    self._writer_thread = threading.Thread(
                        target=self._writer_loop,
                        name=f'cae-obs-{self.run_id[:8]}',
                        daemon=True,
                    )
                    self._writer_thread.start()
            except (OSError, RuntimeError):
                self._io_degraded = True
                self.enabled = False

    def _trace_path_for(self, stream_id: str) -> Optional[Path]:
        if self.traces_dir is None:
            return None
        return _trace_path_join(self.traces_dir, self.run_id, stream_id or 'S1')

    def _board_path_for(self, stream_id: str) -> Optional[Path]:
        if self.board_dir is None:
            return None
        return _trace_path_join(self.board_dir, self.run_id, stream_id or 'S1')

    def _init_stream_entry_locked(self, stream_id: str, meta: Dict[str, Any], now: float, now_iso: str) -> Dict[str, Any]:
        sid = str(stream_id or 'S1')
        tpath = self._trace_path_for(sid)
        tpath_str = str(tpath) if tpath is not None else None
        if tpath_str:
            self._trace_files[sid] = tpath_str
        bpath = self._board_path_for(sid)
        bpath_str = str(bpath) if bpath is not None else None
        if bpath_str:
            self._board_files[sid] = bpath_str
        entry = self._stream_states.get(sid)
        if entry is None:
            entry = {
                'stream_id': sid,
                'engine': str(meta.get('engine') or ''),
                'model': str(meta.get('model') or ''),
                'kind': str(meta.get('kind') or ''),
                'readonly': bool(meta.get('readonly', True)),
                'status': 'queued',
                'phase': 'queued',
                'round': int(meta.get('round') or 1),
                'pid': None,
                'started_at': None,
                'completed_at': None,
                'last_heartbeat_at': now_iso,
                'last_heartbeat_epoch': round(now, 6),
                'last_progress_at': now_iso,
                'last_progress_epoch': round(now, 6),
                'last_event_type': 'queued',
                'event_count': 0,
                'progress_event_count': 0,
                'dropped_events': 0,
                'soft_deny_count': 0,
                'stalled': False,
                'stall_timeout_sec': meta.get('stall_timeout_sec'),
                'hard_timeout_sec': meta.get('timeout') or meta.get('hard_timeout_sec'),
                'trace_file': tpath_str,
                'board_file': bpath_str,
            }
            self._stream_states[sid] = entry
        else:
            for k in ('engine', 'model', 'kind'):
                val = meta.get(k)
                if not val:
                    continue
                if k == 'kind' and entry.get('kind') and str(val) in ('readonly', 'writable') and entry['kind'] not in ('readonly', 'writable'):
                    continue
                entry[k] = str(val)
            if 'readonly' in meta:
                entry['readonly'] = bool(meta['readonly'])
            if meta.get('stall_timeout_sec') is not None:
                entry['stall_timeout_sec'] = meta['stall_timeout_sec']
            if meta.get('timeout') is not None or meta.get('hard_timeout_sec') is not None:
                entry['hard_timeout_sec'] = meta.get('timeout') or meta.get('hard_timeout_sec')
        return entry

    def _add_warning_locked(self, code: str) -> None:
        if code and code not in self._warnings and len(self._warnings) < 32:
            self._warnings.append(code)

    def _record_trace_drop_locked(self, stream_id: str, count: int = 1) -> None:
        self._stream_states[str(stream_id or 'S1')]['dropped_events'] += count
        self._add_warning_locked('dropped_trace_events')

    def _snapshot_payload_locked(self) -> Dict[str, Any]:
        streams_copy = {sid: dict(st) for sid, st in self._stream_states.items()}
        total = len(streams_copy)
        completed = sum(1 for st in streams_copy.values() if _terminal_status(st.get('status')))
        active = sum(1 for st in streams_copy.values() if st.get('status') == 'running')
        return {
            **self._live_meta,
            'state_version': self._state_version,
            'active_streams': active,
            'completed_streams': completed,
            'total_streams': total,
            'warnings': list(self._warnings),
            'streams': streams_copy,
        }

    def _flush_live_snapshot(self) -> bool:
        if self.live_file is None:
            return False
        with self._flush_lock:
            with self._lock:
                if not self._atexit_registered:
                    self._atexit_registered = True
                    atexit.register(self._atexit_finalize)
                payload = self._snapshot_payload_locked()
                if self._terminal_persisted_on_disk and payload.get('status') not in TERMINAL_LIVE_STATUSES:
                    return True
            if payload['status'] == 'running':
                # 写入心跳独立于模型事件。过期只说明观测记录已陈旧。
                payload['observer_expires_epoch'] = time.time() + max(
                    _MIN_OBSERVER_LEASE_SEC, 3 * self.heartbeat_interval_sec,
                )
            try:
                if os.path.lexists(self.live_file) and _is_link(self.live_file):
                    raise OSError(f'拒绝写入符号链接快照: {self.live_file}')
                local_snapshot = _redact_obs_value(payload)
                if 'receipt_file' in payload:
                    local_snapshot['receipt_file'] = payload['receipt_file']
                _atomic_json(self.live_file, local_snapshot)
            except (OSError, HarnessError):
                with self._lock:
                    self._io_degraded = True
                    self._add_warning_locked('live_write_failed')
                return False
            if payload.get('status') in TERMINAL_LIVE_STATUSES:
                with self._lock:
                    self._terminal_persisted_on_disk = True
            return True

    def _close_trace_fds(self) -> None:
        for fd_map in (self._trace_fds, self._board_fds):
            for sid_key in list(fd_map):
                fd = fd_map.pop(sid_key, None)
                if fd is not None:
                    with contextlib.suppress(OSError):
                        os.close(fd)

    def _append_board_entries(self, stream_id: str, entries: Sequence[Dict[str, Any]]) -> None:
        if not entries:
            return
        sid_key = str(stream_id or 'S1')
        bpath = self._board_path_for(sid_key)
        if bpath is None:
            return
        idx = 0
        total = len(entries)
        while idx < total and self._board_fds.get(sid_key) is None:
            try:
                self._board_fds[sid_key] = _open_append_no_link(bpath)
            except OSError:
                with self._lock:
                    self._io_degraded = True
                    self._add_warning_locked('board_write_failed')
                idx += 1
        if idx >= total:
            return
        entries = entries[idx:]
        try:
            batch = bytearray()
            for item in entries:
                safe_item = _redact_obs_value(item)
                raw = _trace_json_bytes(safe_item)
                if len(raw) + 1 > BOARD_LINE_MAX_BYTES:
                    safe_item = {
                        **safe_item,
                        'truncated': True,
                        'text': _truncate_utf8(str(safe_item.get('text') or ''), 1024),
                    }
                    raw = _trace_json_bytes(safe_item)
                batch.extend(raw)
                batch.extend(b'\n')
            fd = self._board_fds[sid_key]
            try:
                offset = os.fstat(fd).st_size
                written = os.write(fd, batch)
                if written != len(batch):
                    if os.fstat(fd).st_size == offset + written:
                        os.ftruncate(fd, offset)
                    raise OSError('进度黑板记录未完整写入')
            except BaseException:
                stale_fd = self._board_fds.pop(sid_key, None)
                if stale_fd is not None:
                    with contextlib.suppress(OSError):
                        os.close(stale_fd)
                raise
        except OSError:
            with self._lock:
                self._io_degraded = True
                self._add_warning_locked('board_write_failed')

    def _append_trace_events(self, stream_id: str, events: Sequence[Dict[str, Any]]) -> None:
        if not events:
            return
        sid_key = str(stream_id or 'S1')
        tpath = self._trace_path_for(sid_key)
        if tpath is None:
            return
        idx = 0
        total = len(events)
        while idx < total and self._trace_fds.get(sid_key) is None:
            try:
                self._trace_fds[sid_key] = _open_append_no_link(tpath)
            except OSError:
                with self._lock:
                    self._io_degraded = True
                    self._record_trace_drop_locked(sid_key, 1)
                idx += 1
        if idx >= total:
            return
        events = events[idx:]
        try:
            batch = bytearray()
            for event in events:
                safe_event = _redact_obs_value(event)
                raw = _trace_json_bytes(safe_event)
                if len(raw) + 1 > TRACE_LINE_MAX_BYTES:
                    raw = _trace_json_bytes(_compact_trace_event(safe_event, TRACE_LINE_MAX_BYTES))
                batch.extend(raw)
                batch.extend(b'\n')
            fd = self._trace_fds[sid_key]
            try:
                offset = os.fstat(fd).st_size
                written = os.write(fd, batch)
                if written != len(batch):
                    if os.fstat(fd).st_size == offset + written:
                        os.ftruncate(fd, offset)
                    raise OSError('轨迹记录未完整写入')
            except BaseException:
                stale_fd = self._trace_fds.pop(sid_key, None)
                if stale_fd is not None:
                    with contextlib.suppress(OSError):
                        os.close(stale_fd)
                raise
        except OSError:
            with self._lock:
                self._io_degraded = True
                self._record_trace_drop_locked(sid_key, len(events))

    def _append_trace_event(self, stream_id: str, event: Dict[str, Any]) -> None:
        self._append_trace_events(stream_id, (event,))

    def _enqueue(self, item: Tuple[str, Dict[str, Any], bool]) -> bool:
        # 生产者持有状态锁，生命周期事件（force=True）享有额外预留容量以免被普通日志洪峰挤丢。
        cap = self._queue_limit + (64 if item[2] else 0)
        if len(self._queue) >= cap:
            return False
        self._queue.append(item)
        self._events_ready.notify()
        return True

    def _queue_trace_locked(self, stream_id: str, event: Dict[str, Any], *, force: bool = False) -> None:
        if self.enabled and not self._enqueue((stream_id, event, force)):
            self._record_trace_drop_locked(stream_id)

    def _writer_loop(self) -> None:
        next_flush = time.monotonic() + self.heartbeat_interval_sec
        try:
            while True:
                with self._events_ready:
                    while not self._queue and self._finish_status is None:
                        remaining = next_flush - time.monotonic()
                        if remaining <= 0:
                            break
                        self._events_ready.wait(min(remaining, threading.TIMEOUT_MAX))
                    if not self._queue and self._finish_status is not None:
                        self._mark_finished_locked(self._finish_status)
                        break
                    pending, self._queue = self._queue, deque()

                force = False
                streams: Dict[str, List[Dict[str, Any]]] = {}
                boards: Dict[str, List[Dict[str, Any]]] = {}
                for stream_id, event, flush_now in pending:
                    event_copy = dict(event)
                    b_entry = event_copy.pop('_board_persist', None)
                    event_copy.pop('board_entry', None)
                    streams.setdefault(stream_id, []).append(event_copy)
                    if self.board_dir is not None and isinstance(b_entry, dict):
                        boards.setdefault(stream_id, []).append(b_entry)
                    force |= flush_now
                for stream_id, events in streams.items():
                    self._append_trace_events(stream_id, events)
                for stream_id, b_items in boards.items():
                    self._append_board_entries(stream_id, b_items)
                if force or time.monotonic() >= next_flush:
                    self._flush_live_snapshot()
                    next_flush = time.monotonic() + self.heartbeat_interval_sec
        finally:
            self._close_trace_fds()
        if not self._flush_live_snapshot():
            # 活跃期按刷新间隔重试。收尾只补试一次。
            self._flush_live_snapshot()

    def mark_stream_started(
        self,
        stream_id: str,
        *,
        engine: str = '',
        model: str = '',
        kind: str = '',
        readonly: bool = True,
        round_num: int = 1,
        pid: Optional[int] = None,
        stall_timeout_sec: Optional[float] = None,
        hard_timeout_sec: Optional[float] = None,
    ) -> None:
        now = time.time()
        now_iso = _utc_iso(now)
        with self._lock:
            if self._finish_status is not None:
                return
            entry = self._init_stream_entry_locked(
                stream_id,
                {
                    'engine': engine, 'model': model, 'kind': kind, 'readonly': readonly,
                    'round': round_num, 'stall_timeout_sec': stall_timeout_sec,
                    'hard_timeout_sec': hard_timeout_sec,
                },
                now, now_iso,
            )
            entry['status'] = 'running'
            entry['phase'] = 'running'
            entry['round'] = int(round_num or 1)
            if pid is not None:
                entry['pid'] = pid
            if entry['started_at'] is None:
                entry['started_at'] = now_iso
            entry['last_heartbeat_at'] = now_iso
            entry['last_heartbeat_epoch'] = round(now, 6)
            entry['last_progress_at'] = now_iso
            entry['last_progress_epoch'] = round(now, 6)
            entry['last_event_type'] = 'stream_started'
            self._live_meta['updated_at'] = now_iso
            self._live_meta['last_heartbeat_at'] = now_iso
            self._live_meta['last_heartbeat_epoch'] = round(now, 6)
            self._live_meta['last_progress_at'] = now_iso
            self._live_meta['last_progress_epoch'] = round(now, 6)
            self._state_version += 1
            self._queue_trace_locked(stream_id, {
                'ts': now_iso, 'epoch': round(now, 6), 'channel': 'lifecycle',
                'client': str(engine).split(':', 1)[0] if engine else '',
                'event_type': 'stream_started', 'is_progress': True, 'warning_code': None,
                'round': int(round_num or 1),
                'summary': _redact_obs_value(f'{stream_id} started round={round_num} engine={engine}'),
            }, force=True)

    def mark_stream_phase(
        self,
        stream_id: str,
        phase: str,
        *,
        round_num: Optional[int] = None,
        pid: Optional[int] = None,
        summary: str = '',
    ) -> None:
        now = time.time()
        now_iso = _utc_iso(now)
        with self._lock:
            if self._finish_status is not None:
                return
            entry = self._init_stream_entry_locked(stream_id, {}, now, now_iso)
            entry['phase'] = str(phase or 'running')
            if round_num is not None:
                entry['round'] = int(round_num)
            if pid is not None:
                entry['pid'] = pid
            entry['last_heartbeat_at'] = now_iso
            entry['last_heartbeat_epoch'] = round(now, 6)
            entry['last_progress_at'] = now_iso
            entry['last_progress_epoch'] = round(now, 6)
            entry['last_event_type'] = f'phase:{phase}'
            self._live_meta['updated_at'] = now_iso
            self._live_meta['last_heartbeat_at'] = now_iso
            self._live_meta['last_heartbeat_epoch'] = round(now, 6)
            self._live_meta['last_progress_at'] = now_iso
            self._live_meta['last_progress_epoch'] = round(now, 6)
            self._state_version += 1
            self._queue_trace_locked(stream_id, {
                'ts': now_iso, 'epoch': round(now, 6), 'channel': 'lifecycle',
                'client': str(entry.get('engine') or '').split(':', 1)[0],
                'event_type': f'phase:{phase}', 'is_progress': True, 'warning_code': None,
                'summary': _redact_obs_value(summary or f'{stream_id} phase={phase}'),
            }, force=True)

    def on_process_line(
        self,
        stream_id: str,
        prefix: str,
        stream_name: str,
        line: str,
        *,
        is_verify: bool = False,
        return_event: bool = False,
    ) -> Any:
        """在 run_process 读线程中调用：非阻塞归类、更新双时间戳并投递旁路轨迹队列。默认返回是否实质进展。"""
        ev = normalize_stream_line(prefix, stream_name, line, is_verify=is_verify)
        if ev is None:
            return None if return_event else False
        now = ev['epoch']
        now_iso = ev['ts']
        is_prog = bool(ev['is_progress'])
        warn_code = ev.get('warning_code')
        queued_ev = dict(ev)
        b_entry = queued_ev.pop('board_entry', None)
        with self._lock:
            if self._finish_status is not None:
                return ev if return_event else is_prog
            entry = self._init_stream_entry_locked(stream_id, {}, now, now_iso)
            if entry.get('status') == 'queued':
                entry['status'] = 'running'
                entry['phase'] = 'verifying' if is_verify else 'running'
            entry['last_heartbeat_at'] = now_iso
            entry['last_heartbeat_epoch'] = now
            entry['last_event_type'] = ev['event_type']
            entry['event_count'] = int(entry.get('event_count') or 0) + 1
            self._live_meta['updated_at'] = now_iso
            self._live_meta['last_heartbeat_at'] = now_iso
            self._live_meta['last_heartbeat_epoch'] = now
            if is_prog:
                entry['last_progress_at'] = now_iso
                entry['last_progress_epoch'] = now
                entry['progress_event_count'] = int(entry.get('progress_event_count') or 0) + 1
                self._live_meta['last_progress_at'] = now_iso
                self._live_meta['last_progress_epoch'] = now
                self._state_version += 1
            if warn_code == 'soft_denying':
                entry['soft_deny_count'] = int(entry.get('soft_deny_count') or 0) + 1
                self._add_warning_locked('soft_denying')
                self._state_version += 1
            elif warn_code:
                self._add_warning_locked(str(warn_code))
            if isinstance(b_entry, dict):
                sid_norm = str(stream_id or 'S1')
                cur_cnt = int(self._board_counts.get(sid_norm) or 0)
                if cur_cnt < BOARD_MAX_ENTRIES_PER_STREAM:
                    self._board_counts[sid_norm] = cur_cnt + 1
                    queued_ev['_board_persist'] = b_entry
            self._queue_trace_locked(stream_id, queued_ev)
        return ev if return_event else is_prog

    def mark_stream_finished(
        self,
        stream_id: str,
        status: str,
        *,
        stalled: bool = False,
        summary: str = '',
    ) -> None:
        now = time.time()
        now_iso = _utc_iso(now)
        norm_status = str(status or 'failed')
        with self._lock:
            if self._finish_status is not None:
                return
            entry = self._init_stream_entry_locked(stream_id, {}, now, now_iso)
            entry['status'] = norm_status
            entry['phase'] = 'completed' if norm_status == 'ok' else norm_status
            entry['completed_at'] = now_iso
            entry['last_heartbeat_at'] = now_iso
            entry['last_heartbeat_epoch'] = round(now, 6)
            entry['last_event_type'] = f'stream_finished:{norm_status}'
            if stalled:
                entry['stalled'] = True
                self._add_warning_locked('stall_timeout')
            self._live_meta['updated_at'] = now_iso
            self._live_meta['last_heartbeat_at'] = now_iso
            self._live_meta['last_heartbeat_epoch'] = round(now, 6)
            self._state_version += 1
            self._queue_trace_locked(stream_id, {
                'ts': now_iso, 'epoch': round(now, 6), 'channel': 'lifecycle',
                'client': str(entry.get('engine') or '').split(':', 1)[0],
                'event_type': 'stream_finished', 'is_progress': False,
                'warning_code': 'stall_timeout' if stalled else None,
                'status': norm_status,
                'summary': _redact_obs_value(summary or f'{stream_id} finished status={norm_status}'),
            }, force=True)

    def set_stream_pid(self, stream_id: str, pid: Any) -> None:
        if pid is None or isinstance(pid, bool):
            return
        parsed_pid: Optional[int] = None
        if isinstance(pid, int):
            parsed_pid = pid
        else:
            m_pid = re.search(r'\d+', str(pid))
            if m_pid:
                try:
                    parsed_pid = int(m_pid.group(0))
                except ValueError:
                    parsed_pid = None
        if parsed_pid is None or parsed_pid <= 0:
            return
        with self._lock:
            if self._finish_status is not None:
                return
            sid = str(stream_id or 'S1')
            entry = self._stream_states.get(sid)
            if entry is not None:
                entry['pid'] = parsed_pid
                self._state_version += 1

    def _mark_finished_locked(self, status: str) -> None:
        now = time.time()
        now_iso = _utc_iso(now)
        self._live_meta['status'] = status
        self._live_meta['updated_at'] = now_iso
        self._live_meta['completed_at'] = now_iso
        self._live_meta['last_heartbeat_at'] = now_iso
        self._live_meta['last_heartbeat_epoch'] = round(now, 6)
        for st in self._stream_states.values():
            if st.get('status') in ('queued', 'running'):
                st['status'] = status if status != 'ok' else 'completed'
                st['phase'] = st['status']
                st['completed_at'] = now_iso
        self._state_version += 1

    def finish(self, final_status: str = 'ok', *, receipt_file: Optional[str] = None) -> None:
        with self._events_ready:
            if self._finish_status is not None:
                return
            status = str(final_status or 'ok')
            self._finish_status = status if status in TERMINAL_LIVE_STATUSES else 'failed'
            if receipt_file:
                self._live_meta['receipt_file'] = receipt_file
            if self._writer_thread is None:
                self._mark_finished_locked(self._finish_status)
            self._events_ready.notify()

    def metadata(self) -> Dict[str, Any]:
        with self._lock:
            return {
                'run_id': self.run_id,
                'live_file': str(self.live_file) if (self.enabled and self.live_file is not None) else None,
                'trace_files': dict(self._trace_files) if self.enabled else {},
                'board_files': dict(self._board_files) if self.enabled else {},
                'state_version': self._state_version,
                'degraded': self._io_degraded,
            }

    def _atexit_finalize(self) -> None:
        wt = self._writer_thread
        if wt is not None and wt.is_alive():
            wt.join(timeout=1.5)
        if wt is None or not wt.is_alive():
            self._close_trace_fds()
        with self._lock:
            if not self.enabled or self.live_file is None:
                return
            target_term = self._finish_status or 'failed'
            need_emergency_flush = not self._terminal_persisted_on_disk
            if need_emergency_flush and self._live_meta.get('status') not in TERMINAL_LIVE_STATUSES:
                self._mark_finished_locked(target_term)
        if need_emergency_flush:
            self._flush_live_snapshot()

    def close(self) -> None:
        self.finish('failed')
        if self._writer_thread is not None:
            self._writer_thread.join(timeout=2.0)
            if self._writer_thread.is_alive():
                with self._lock:
                    self._io_degraded = True
                    self._add_warning_locked('writer_close_timeout')
                if not self._atexit_registered:
                    self._atexit_registered = True
                    atexit.register(self._atexit_finalize)
        elif self.enabled and not self._terminal_persisted_on_disk:
            self._close_trace_fds()
            self._flush_live_snapshot()
        else:
            self._close_trace_fds()

    def __enter__(self) -> 'RunObserver':
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc is not None:
            self.finish(getattr(exc, 'status', 'failed'))
        self.close()


# ════════════════════════════════════════════════════════════════════════════
# 纯离线只读查询与观察引擎（status / trace / wait）
# ════════════════════════════════════════════════════════════════════════════


def _resolve_plan_dir(plan_dir: Any = None, caller: Any = None) -> Path:
    resolver = _dispatch_attr('resolve_dispatch_plan_dir')
    if callable(resolver):
        return Path(resolver(plan_dir, caller=caller))
    if plan_dir:
        return Path(str(plan_dir)).expanduser().absolute()
    return Path.cwd() / '.cae_plans'


def _read_json_no_link(path: Path) -> Optional[Dict[str, Any]]:
    try:
        with os.fdopen(_open_regular_no_link(path, os.O_RDONLY), encoding='utf-8-sig') as source:
            parsed = json.load(source)
        return parsed if isinstance(parsed, dict) else None
    except (OSError, ValueError, RecursionError):
        return None


def _observation_stale(doc: Dict[str, Any], now: float) -> bool:
    expires = doc.get('observer_expires_epoch')
    return not _terminal_status(doc.get('status')) and type(expires) in (int, float) and math.isfinite(expires) and 0 < expires <= now


def _terminal_status(value: Any) -> bool:
    return isinstance(value, str) and value in TERMINAL_LIVE_STATUSES


def _local_receipt_path(value: str) -> Path:
    restore_path = _dispatch_attr('_unredact_local_path')
    raw = str(restore_path(value)) if callable(restore_path) else str(value)
    if os.name != 'nt':
        m = re.match(r'^([A-Za-z]):[\\/](.*)$', raw)
        if m:
            return Path(f'/mnt/{m.group(1).lower()}/{m.group(2).replace(chr(92), "/")}')
    else:
        m = re.match(r'^/mnt/([a-zA-Z])/(.*)$', raw.replace('\\', '/'))
        if m:
            return Path(f'{m.group(1).upper()}:/{m.group(2)}')
    return Path(raw)


def read_live_run(plan_dir: Path, run_id: str, *, now_epoch: Optional[float] = None) -> Optional[Dict[str, Any]]:
    safe_id = _safe_state_id(run_id)
    plan = Path(plan_dir).expanduser().absolute()
    live_dir = plan / 'live'
    if _path_has_unsafe_link(live_dir):
        return None
    live_file = live_dir / f'{safe_id}.json'
    doc = _read_json_no_link(live_file)
    if doc is None or doc.get('run_id') not in (None, safe_id):
        return None
    now = time.time() if now_epoch is None else float(now_epoch)
    hb_ep = doc.get('last_heartbeat_epoch')
    pr_ep = doc.get('last_progress_epoch')
    hb_age = round(max(0.0, now - float(hb_ep)), 3) if isinstance(hb_ep, (int, float)) else None
    pr_age = round(max(0.0, now - float(pr_ep)), 3) if isinstance(pr_ep, (int, float)) else None
    runs_receipt = plan / 'receipts' / f'{safe_id}_receipt.json'
    enriched = dict(doc)
    enriched['live_file'] = str(live_file)
    enriched['heartbeat_age_sec'] = hb_age
    enriched['progress_age_sec'] = pr_age
    receipt_path = runs_receipt
    if isinstance(doc.get('receipt_file'), str) and doc['receipt_file']:
        receipt_path = _local_receipt_path(doc['receipt_file'])
    receipt_exists = receipt_path.is_absolute() and not _path_has_unsafe_link(receipt_path) and receipt_path.is_file()
    enriched['receipt_exists'] = receipt_exists
    if receipt_exists and receipt_path == runs_receipt:
        enriched['default_receipt_file'] = str(runs_receipt)
    if receipt_exists:
        enriched['receipt_file'] = str(receipt_path)
        if not _terminal_status(enriched.get('status')):
            receipt = _read_json_no_link(receipt_path)
            if receipt and receipt.get('run_id') == safe_id and _terminal_status(receipt.get('status')):
                enriched['status'] = receipt['status']
    stale = _observation_stale(enriched, now)
    enriched['observation_stale'] = stale
    enriched['still_running'] = None if stale else not _terminal_status(enriched.get('status'))
    return enriched


def list_live_runs(plan_dir: Path, *, limit: int = 20, now_epoch: Optional[float] = None) -> List[Dict[str, Any]]:
    live_dir = Path(plan_dir).expanduser().absolute() / 'live'
    if not live_dir.is_dir() or _path_has_unsafe_link(live_dir):
        return []
    now = time.time() if now_epoch is None else float(now_epoch)
    items: List[Tuple[float, Dict[str, Any]]] = []
    for cand in live_dir.glob('*.json'):
        if _is_link(cand) or not cand.is_file():
            continue
        doc = _read_json_no_link(cand)
        if not isinstance(doc, dict) or not doc.get('run_id'):
            continue
        rid_val = str(doc.get('run_id') or '')
        if not _terminal_status(doc.get('status')) and rid_val:
            live_enriched = read_live_run(plan_dir, rid_val, now_epoch=now)
            if isinstance(live_enriched, dict):
                doc = live_enriched
        hb_ep = doc.get('last_heartbeat_epoch')
        pr_ep = doc.get('last_progress_epoch')
        sort_key = hb_ep if isinstance(hb_ep, (int, float)) else doc.get('started_epoch')
        if not isinstance(sort_key, (int, float)) or not math.isfinite(sort_key):
            sort_key = 0.0
        stale = _observation_stale(doc, now)
        items.append((sort_key, {
            'run_id': doc.get('run_id'),
            'subcommand': doc.get('subcommand'),
            'status': doc.get('status'),
            'still_running': None if stale else not _terminal_status(doc.get('status')),
            'observation_stale': stale,
            'state_version': doc.get('state_version'),
            'active_streams': doc.get('active_streams'),
            'completed_streams': doc.get('completed_streams'),
            'total_streams': doc.get('total_streams'),
            'last_heartbeat_at': doc.get('last_heartbeat_at'),
            'last_progress_at': doc.get('last_progress_at'),
            'heartbeat_age_sec': round(max(0.0, now - float(hb_ep)), 3) if isinstance(hb_ep, (int, float)) else None,
            'progress_age_sec': round(max(0.0, now - float(pr_ep)), 3) if isinstance(pr_ep, (int, float)) else None,
            'warnings': list(doc.get('warnings') or ()),
            'live_file': str(cand),
        }))
    items.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in items[:max(1, int(limit or 20))]]


def read_trace_page(
    plan_dir: Path,
    run_id: str,
    *,
    stream_id: str = '',
    types: Optional[Sequence[str]] = None,
    offset: int = 0,
    limit: int = 100,
    max_bytes: int = TRACE_PAGE_MAX_BYTES,
) -> Dict[str, Any]:
    """按字节游标分页读取脱敏 JSONL 轨迹，严格遵守 64 KiB 单页字节上限。"""
    safe_rid = _safe_state_id(run_id)
    if offset < 0:
        raise HarnessError('--offset 不能为负数')
    cap_bytes = min(TRACE_PAGE_MAX_BYTES, max(1024, int(max_bytes or TRACE_PAGE_MAX_BYTES)))
    max_events = max(1, min(1000, int(limit or 100)))
    resolved_plan = Path(plan_dir).expanduser().absolute()
    traces_dir = resolved_plan / 'traces'
    if _path_has_unsafe_link(traces_dir):
        raise HarnessError(f'拒绝读取符号链接轨迹目录: {traces_dir}')

    live_doc = read_live_run(resolved_plan, safe_rid)
    state_version = live_doc.get('state_version') if isinstance(live_doc, dict) else None
    live_streams = live_doc.get('streams') if isinstance(live_doc, dict) and isinstance(live_doc.get('streams'), dict) else {}

    chosen_stream = str(stream_id or '').strip()
    if chosen_stream:
        trace_path = _trace_path_join(traces_dir, safe_rid, chosen_stream)
    elif live_streams:
        chosen_stream = sorted(live_streams.keys())[0]
        trace_path = _trace_path_join(traces_dir, safe_rid, chosen_stream)
    else:
        # 仅精确匹配不含额外下划线运行后缀的流轨迹，防止 r1 误命中 r1_2_S1.jsonl
        other_rids = {
            p.stem for p in ((resolved_plan / 'live').glob(f'{safe_rid}_*.json') if (resolved_plan / 'live').is_dir() else ())
        }
        candidates = sorted(
            p for p in (traces_dir.glob(f'{safe_rid}_*.jsonl') if traces_dir.is_dir() else ())
            if p.is_file() and not _is_link(p)
            and not any(p.stem.startswith(f'{other_rid}_') for other_rid in other_rids)
        )
        if not candidates:
            trace_path = traces_dir / f'{safe_rid}_S1.jsonl'
            chosen_stream = 'S1'
        else:
            trace_path = candidates[0]
            chosen_stream = trace_path.stem[len(safe_rid) + 1:]

    try:
        fd = _open_regular_no_link(trace_path, os.O_RDONLY)
    except OSError:
        st_entry = live_streams.get(chosen_stream) if isinstance(live_streams, dict) else None
        is_queued = isinstance(st_entry, dict) and st_entry.get('status') in ('queued', 'running')
        return {
            'status': 'ok' if is_queued else 'not_found',
            'run_id': safe_rid,
            'stream_id': chosen_stream,
            'stream_status': st_entry.get('status') if isinstance(st_entry, dict) else None,
            'trace_file': str(trace_path),
            'offset': offset,
            'next_offset': offset,
            'total_bytes': 0,
            'page_bytes': 0,
            'eof': True,
            'truncated_by_page_cap': False,
            'state_version': state_version,
            'events': [],
        }

    type_filter: Set[str] = set()
    for raw_t in (types or ()):
        for part in str(raw_t or '').split(','):
            tok = part.strip().lower()
            if tok:
                type_filter.add(tok)

    events: List[Dict[str, Any]] = []
    page_bytes = 0
    truncated_by_cap = False
    with os.fdopen(fd, 'rb') as fh:
        total_bytes = os.fstat(fh.fileno()).st_size
        start_offset = cursor = min(offset, total_bytes)
        fh.seek(start_offset)
        while cursor < total_bytes and len(events) < max_events:
            line_start = fh.tell()
            raw_line = fh.readline(min(TRACE_PAGE_MAX_BYTES, total_bytes - line_start))
            oversized = not raw_line.endswith(b'\n') and fh.tell() < total_bytes
            if oversized:
                # 老轨迹可能有超长记录。分块找换行，保持单条读取内存有界。
                while raw_line and not raw_line.endswith(b'\n') and fh.tell() < total_bytes:
                    raw_line = fh.readline(min(TRACE_LINE_MAX_BYTES, total_bytes - fh.tell()))
            if not raw_line.endswith(b'\n'):
                break  # 文件增长也不会改变本页记录边界，尾部半行留给下次读取。
            line_end = fh.tell()
            if oversized:
                ev = {'event_type': 'truncated', 'truncated': True}
            else:
                try:
                    ev = json.loads(raw_line.decode('utf-8', errors='replace'))
                except (ValueError, RecursionError):
                    cursor = line_end
                    continue
            if not isinstance(ev, dict):
                cursor = line_end
                continue
            ev_t = str(ev.get('event_type') or '').strip().lower()
            if type_filter and ev_t not in type_filter:
                cursor = line_end
                continue
            ev = _redact_obs_value(ev)
            record_bytes = _trace_json_bytes(ev)
            serialized_len = len(record_bytes) + 2
            if not events and serialized_len > cap_bytes:
                record_bytes = _trace_json_bytes(_compact_trace_event(ev, cap_bytes))
                serialized_len = len(record_bytes) + 2
                truncated_by_cap = True
            if page_bytes + serialized_len > cap_bytes:
                truncated_by_cap = True
                cursor = line_start
                break
            events.append(json.loads(record_bytes))
            truncated_by_cap |= oversized
            page_bytes += serialized_len
            cursor = line_end
            if page_bytes >= cap_bytes:
                if cursor < total_bytes:
                    truncated_by_cap = True
                break

    eof = cursor >= total_bytes
    return {
        'status': 'ok',
        'run_id': safe_rid,
        'stream_id': chosen_stream,
        'trace_file': str(trace_path),
        'offset': start_offset,
        'next_offset': cursor,
        'total_bytes': total_bytes,
        'page_bytes': page_bytes,
        'page_cap_bytes': cap_bytes,
        'eof': eof,
        'truncated_by_page_cap': truncated_by_cap,
        'state_version': state_version,
        'event_count': len(events),
        'events': events,
    }


def wait_for_run(
    plan_dir: Path,
    run_id: str,
    *,
    mode: str = 'all',
    timeout_sec: float = 30.0,
    poll_interval: float = 0.5,
) -> Dict[str, Any]:
    """纯只读观察等待指定 run_id 推进至目标终态（兼容 WSL2 `/mnt/*`），超时仅结束观察绝不杀进程。"""
    safe_rid = _safe_state_id(run_id)
    wait_mode = str(mode or 'all').strip().lower()
    if wait_mode not in ('all', 'any'):
        raise HarnessError('--mode 仅支持 all 或 any')
    from . import engines as _engines
    timeout = float(timeout_sec)
    interval = float(poll_interval if poll_interval is not None else 0.5)
    if not (math.isfinite(timeout) and math.isfinite(interval)):
        raise HarnessError('观察时限和间隔须为有限数')
    if timeout < 0:
        raise HarnessError('--timeout 不能为负数')
    if interval <= 0:
        raise HarnessError('--poll-interval 必须大于 0')
    interval = max(0.05, min(5.0, interval))
    resolved_plan = Path(plan_dir).expanduser().absolute()
    started = time.monotonic()
    deadline = started + timeout

    latest = None
    while True:
        if _engines._CANCELLED.is_set():
            return {
                'status': 'cancelled',
                'run_id': safe_rid,
                'mode': wait_mode,
                'wait_outcome': 'cancelled',
                'still_running': True if latest is None else (not _terminal_status(latest.get('status'))),
                'timed_out': False,
                'killed_any_process': False,
                'elapsed_sec': round(time.monotonic() - started, 3),
                'live': latest,
            }
        snapshot = read_live_run(resolved_plan, safe_rid)
        if snapshot is not None:
            latest = snapshot
            top_terminal = _terminal_status(latest.get('status'))
            streams = latest.get('streams') if isinstance(latest.get('streams'), dict) else {}
            completed_sids = [
                sid for sid, st in streams.items()
                if isinstance(st, dict) and _terminal_status(st.get('status'))
            ]
            stale = latest.get('observation_stale', False)
            if top_terminal or stale:
                return {
                    'status': 'ok',
                    'run_id': safe_rid,
                    'mode': wait_mode,
                    'wait_outcome': 'stale' if stale else 'completed',
                    'still_running': None if stale else False,
                    'timed_out': False,
                    'killed_any_process': False,
                    'elapsed_sec': round(time.monotonic() - started, 3),
                    'completed_stream_ids': sorted(completed_sids),
                    'live': latest,
                }
            if wait_mode == 'any' and completed_sids:
                return {
                    'status': 'ok',
                    'run_id': safe_rid,
                    'mode': wait_mode,
                    'wait_outcome': 'stream_completed',
                    'still_running': not top_terminal,
                    'timed_out': False,
                    'killed_any_process': False,
                    'elapsed_sec': round(time.monotonic() - started, 3),
                    'completed_stream_ids': sorted(completed_sids),
                    'live': latest,
                }
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if _engines._CANCELLED.wait(min(interval, remaining)):
            return {
                'status': 'cancelled',
                'run_id': safe_rid,
                'mode': wait_mode,
                'wait_outcome': 'cancelled',
                'still_running': True if latest is None else (not _terminal_status(latest.get('status'))),
                'timed_out': False,
                'killed_any_process': False,
                'elapsed_sec': round(time.monotonic() - started, 3),
                'live': latest,
            }

    if latest is None:
        return {
            'status': 'not_found',
            'run_id': safe_rid,
            'mode': wait_mode,
            'wait_outcome': 'not_found',
            'still_running': False,
            'timed_out': timeout > 0,
            'killed_any_process': False,
            'elapsed_sec': round(time.monotonic() - started, 3),
            'live': None,
        }
    return {
        'status': 'ok',
        'run_id': safe_rid,
        'mode': wait_mode,
        'wait_outcome': 'observation_timeout',
        'still_running': not _terminal_status(latest.get('status')),
        'timed_out': True,
        'killed_any_process': False,
        'elapsed_sec': round(time.monotonic() - started, 3),
        'live': latest,
    }


def cmd_status(args) -> int:
    plan_dir = _resolve_plan_dir(getattr(args, 'plan_dir', ''), caller=getattr(args, 'caller', None))
    run_id = str(getattr(args, 'run_id', '') or '').strip()
    printer = _dispatch_attr('_inspection_print')
    if run_id:
        live = read_live_run(plan_dir, run_id)
        if live is None:
            payload = {
                'status': 'not_found',
                'run_id': _safe_state_id(run_id),
                'plan_dir': str(plan_dir),
                'error': f'未找到运行态记录: {run_id}',
            }
            return printer(args, payload) if callable(printer) else 1
        return printer(args, {'status': 'ok', 'plan_dir': str(plan_dir), 'live': live})
    runs = list_live_runs(plan_dir, limit=int(getattr(args, 'limit', 20) or 20))
    return printer(args, {'status': 'ok', 'plan_dir': str(plan_dir), 'count': len(runs), 'runs': runs})


def cmd_trace(args) -> int:
    plan_dir = _resolve_plan_dir(getattr(args, 'plan_dir', ''), caller=getattr(args, 'caller', None))
    run_id = str(getattr(args, 'run_id', '') or '').strip()
    if not run_id:
        raise HarnessError('trace 子命令必须指定 --run-id')
    result = read_trace_page(
        plan_dir,
        run_id,
        stream_id=str(getattr(args, 'stream', '') or '').strip(),
        types=getattr(args, 'types', None) or (),
        offset=int(getattr(args, 'offset', 0) or 0),
        limit=int(getattr(args, 'limit', 100) or 100),
    )
    printer = _dispatch_attr('_inspection_print')
    return printer(args, result)


def cmd_wait(args) -> int:
    plan_dir = _resolve_plan_dir(getattr(args, 'plan_dir', ''), caller=getattr(args, 'caller', None))
    run_id = str(getattr(args, 'run_id', '') or '').strip()
    if not run_id:
        raise HarnessError('wait 子命令必须指定 --run-id')
    result = wait_for_run(
        plan_dir,
        run_id,
        mode=str(getattr(args, 'mode', 'all') or 'all'),
        timeout_sec=float(getattr(args, 'timeout', 30) if getattr(args, 'timeout', None) is not None else 30.0),
        poll_interval=float(getattr(args, 'poll_interval', 0.5) if getattr(args, 'poll_interval', None) is not None else 0.5),
    )
    printer = _dispatch_attr('_inspection_print')
    return printer(args, result)


_facade.wrap_module_functions(globals())

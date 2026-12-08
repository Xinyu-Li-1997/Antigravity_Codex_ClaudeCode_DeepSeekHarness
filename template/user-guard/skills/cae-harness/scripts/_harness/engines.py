# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.engines - 进程树监督、JSON 流解析、轨迹与引用审计、无头执行与工作区快照。"""

from __future__ import annotations

import base64
import collections
import contextlib
import datetime
import errno
import fnmatch
import hashlib
import itertools
import json
import ntpath
import os
import posixpath
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

_REAL_SLEEP = time.sleep
import tomllib
import uuid
from pathlib import Path

from . import _facade, drivers
from .catalog import (
    _QuotaBatch,
    _agy_slug_tier,
    _credential_scalar,
    _enforce_preflight_quota,
    _exact_model_record,
    _execution_environment,
    _extract_negated_backends,
    _extract_prompt_backend_hint,
    _extract_prompt_model_hint,
    _is_quota_exhausted,
    _mark_quota_success,
    _quota_user_choices,
    _record_quota_exhausted,
    _redact_runtime_secret,
    _require_execution_profile,
    _tokens_lower,
    _usable_credential,
    _verify_claude_router_card_key,
    resolve_execution_profile,
    select_task_tier,
)
from .config import (
    AUDIT_JSON_SCHEMA,
    BLOCKED_JSON_SCHEMA,
    HarnessError,
    IGNORED_DIRS,
    ISOLATION_CHOICES,
    NAMED_TEXT_FILES,
    OutputParseError,
    PAPER_COMPACT_AUDIT_SCHEMA,
    PAPER_COMPACT_TASK_OUTCOME_SCHEMA,
    PAPER_COMPACT_TASK_SCHEMA,
    SOURCE_EXTENSIONS,
    STAGED_PROMPT_SUFFIX,
    TASK_JSON_SCHEMA,
    TASK_OUTCOME_SCHEMA,
    _INTEROP_JOB_API,
    _interop_job_name,
    _AGENT_INSTRUCTION_FILENAMES,
    _CANCELLED,
    _CHILD_SCRUB_SESSION_ENV_VARS,
    _CLEAN_ROOM_ONLY_INSTR_ERROR,
    _NONINTERACTIVE_ENV,
    _STAGED_NEUTRAL_PREFIX,
    _STAGED_NEUTRAL_SUFFIX,
    _SYNC_STAGING_DIRS,
    _atomic_text,
    _catalog_rules,
    _clean_git_env,
    _directory_file_lock,
    _engine_parts,
    _enforce_human_locks,
    _headless_tunables,
    _interop_command,
    _is_link,
    _is_posix,
    _isolation_supports_backend,
    _literal_input_path,
    _managed_temp_dir,
    _optional_text,
    _peer_auto_ready,
    _positive_int,
    _read_json,
    _require_subscription,
    _rmtree_retry,
    _safe_state_id,
    _stage_wsl_readonly_workspace,
    _windows_env,
    _wsl_path,
    choose_engine,
    emit_event,
)
from .drivers import (
    SOFT_TIMEOUT_WRAPUP_PROMPT,
    THINKING_ONLY_WRAPUP_PROMPT,
    _copy_tree_no_links,
    _is_appcontainer_or_interop_codex,
    get_driver,
)


def _dispatch_attr(name):
    override = _facade.resolve(name, None)
    if override is not None:
        return override
    from . import dispatch as _dispatch
    return getattr(_dispatch, name)


# ════════════════════════════════════════════════════════════════════════════
# ⑤ 进程树监督、JSON 流解析、App-Server RPC 与无头执行
# ════════════════════════════════════════════════════════════════════════════


class _WindowsJob:
    """单独创建带 JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE 的 Windows Job 对象，
    在 Popen 启动后立即绑定进程句柄，异常或不可用时回退 taskkill /T /F。
    """

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class IoCounters(ctypes.Structure):
            _fields_ = [
                ('ReadOperationCount', ctypes.c_ulonglong),
                ('WriteOperationCount', ctypes.c_ulonglong),
                ('OtherOperationCount', ctypes.c_ulonglong),
                ('ReadTransferCount', ctypes.c_ulonglong),
                ('WriteTransferCount', ctypes.c_ulonglong),
                ('OtherTransferCount', ctypes.c_ulonglong),
            ]

        class BasicLimitInfo(ctypes.Structure):
            _fields_ = [
                ('PerProcessUserTimeLimit', ctypes.c_longlong),
                ('PerJobUserTimeLimit', ctypes.c_longlong),
                ('LimitFlags', wintypes.DWORD),
                ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t),
                ('ActiveProcessLimit', wintypes.DWORD),
                ('Affinity', ctypes.c_size_t),
                ('PriorityClass', wintypes.DWORD),
                ('SchedulingClass', wintypes.DWORD),
            ]

        class ExtendedLimitInfo(ctypes.Structure):
            _fields_ = [
                ('BasicLimitInformation', BasicLimitInfo),
                ('IoInfo', IoCounters),
                ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t),
                ('PeakJobMemoryUsed', ctypes.c_size_t),
            ]

        self.ctypes = ctypes
        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        signatures = (
            ('CreateJobObjectW', wintypes.HANDLE, (ctypes.c_void_p, wintypes.LPCWSTR)),
            ('SetInformationJobObject', wintypes.BOOL, (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)),
            ('AssignProcessToJobObject', wintypes.BOOL, (wintypes.HANDLE, wintypes.HANDLE)),
            ('TerminateJobObject', wintypes.BOOL, (wintypes.HANDLE, wintypes.UINT)),
            ('CloseHandle', wintypes.BOOL, (wintypes.HANDLE,)),
        )
        for name, result, arguments in signatures:
            function = getattr(self.api, name)
            function.restype, function.argtypes = result, arguments
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        ext_info = ExtendedLimitInfo()
        ext_info.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(ext_info), ctypes.sizeof(ext_info)):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def attach(self, proc):
        # Popen 保留的句柄具有创建时的权限，受限令牌重新 OpenProcess 可能被拒绝。
        if not self.api.AssignProcessToJobObject(self.handle, int(proc._handle)):
            raise self.ctypes.WinError(self.ctypes.get_last_error())

    def terminate(self):
        if self.handle and not self.api.TerminateJobObject(self.handle, 1):
            raise self.ctypes.WinError(self.ctypes.get_last_error())

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


def _process_options():
    if os.name == 'nt':
        return {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {'start_new_session': True}


def _note_cleanup_errors(failure, errors):
    if isinstance(failure, HarnessError):
        failure.details.setdefault('cleanup_errors', []).extend(errors)
    elif hasattr(failure, 'add_note'):
        failure.add_note('资源回收未验证: ' + '; '.join(errors))
    else:
        failure.cleanup_errors = list(errors)


def _close_process_streams(proc):
    errors = []
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None and not stream.closed:
            try:
                stream.close()
            except (OSError, ValueError) as exc:
                errors.append('Pipe close failed: ' + str(exc))
    if os.name == 'nt' and proc.returncode is not None:
        proc._handle.Close()
    return errors


def _start_process(command, cwd=None, env=None, shell=False):
    job = None
    if os.name == 'nt':
        try:
            job = _WindowsJob()
        except OSError as exc:
            emit_event('windows_job_unavailable', error=str(exc), cleanup='taskkill /T /F')
    proc = None
    try:
        proc = subprocess.Popen(command, cwd=str(cwd) if cwd is not None else None, env=env, shell=shell,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding='utf-8', errors='replace', **_process_options())
        if job is not None:
            try:
                job.attach(proc)
                proc._cae_job = job
            except OSError as exc:
                job.close()
                job = None
                emit_event('windows_job_attach_failed', error=str(exc), cleanup='taskkill /T /F')
        return proc
    except BaseException as exc:
        # 即使事件输出或绑定 Job 失败，也必须清理已启动的进程。
        cleanup_errors = []
        try:
            if proc is not None:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired) as cleanup_error:
                    cleanup_errors.append(str(cleanup_error))
                finally:
                    cleanup_errors.extend(_close_process_streams(proc))
        finally:
            if job is not None:
                job.close()
        if cleanup_errors:
            if isinstance(exc, Exception):
                raise HarnessError('子进程启动失败且资源回收未完成', stderr=str(exc), cleanup_errors=cleanup_errors) from exc
            _note_cleanup_errors(exc, cleanup_errors)
        raise


def _interop_completed(pid_file, returncode):
    if returncode is None:
        return False
    from .observability import _open_regular_no_link
    try:
        _interop_job_name(pid_file)
        with os.fdopen(_open_regular_no_link(pid_file.with_suffix('.done'), os.O_RDONLY), 'rb') as marker:
            return marker.read(32) == str(returncode).encode('ascii')
    except (OSError, ValueError):
        return False


def _reap_interop_job(proc, pid_file):
    if getattr(proc, '_cae_native_tree_terminated', False) or _interop_completed(pid_file, proc.poll()):
        return []
    try:
        name = _interop_job_name(pid_file)
        # The supervisor publishes readiness before starting the worker. A late
        # supervisor sees cancellation even if cleanup raced its startup.
        _atomic_text(pid_file.with_suffix('.cancel'), 'cancel')
        deadline = time.monotonic() + 2
        while not pid_file.exists() and time.monotonic() < deadline:
            _REAL_SLEEP(0.05)
        if not pid_file.is_file():
            return ['Windows job registration not observed; native cleanup unverified']
        script = "$ErrorActionPreference='Stop'\n" + _INTEROP_JOB_API + "\n[CaeInteropJob]::Reap('" + name + "')"
        encoded = base64.b64encode(script.encode('utf-16le')).decode('ascii')
        cleanup = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                                 capture_output=True, timeout=10)
        if cleanup.returncode:
            return ['Windows job termination or active-process check failed']
        proc._cae_native_tree_terminated = True
        return []
    except (HarnessError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return ['Windows job cleanup unverified: ' + str(exc)]


def _terminate_tree(proc, native_pid_file=None):
    errors = []
    if native_pid_file:
        errors.extend(_reap_interop_job(proc, native_pid_file))
    try:
        if getattr(proc, '_cae_job', None) is not None:
            proc._cae_job.terminate()
        elif os.name == 'nt':
            cleanup = subprocess.run(['taskkill.exe', '/T', '/F', '/PID', str(proc.pid)], capture_output=True,
                                     timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            if cleanup.returncode and proc.poll() is None:
                errors.append('Local process tree termination returned nonzero')
        else:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                grace_deadline = time.monotonic() + 1.5
                while proc.poll() is None and time.monotonic() < grace_deadline:
                    _REAL_SLEEP(0.05)
            os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except (OSError, subprocess.TimeoutExpired) as exc:
        errors.append('Local process tree cleanup unverified: ' + str(exc))
    return errors


def _reap_process(proc, native_pid_file=None):
    """先清本次进程树，再 wait 回收直接子进程；最后一次 kill 后也必须 wait。"""
    errors = _terminate_tree(proc, native_pid_file)
    try:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        errors.append('Child process reaping unverified: ' + str(exc))
    finally:
        job = getattr(proc, '_cae_job', None)
        if job is not None:
            job.close()
    return errors


_PARTIAL_DIAG_FIELD_MAX_BYTES = 32 * 1024
_PARTIAL_DIAG_TOTAL_MAX_BYTES = 48 * 1024
_PARTIAL_DIAG_TRUNCATED_PREFIX = '...[truncated_head]...\n'


def _bounded_utf8_tail(text, max_bytes):
    """按 UTF-8 字节上限截断保留尾部诊断文本，避免破坏多字节字符边界。"""
    if not text:
        return '', False
    raw = str(text)
    encoded = raw.encode('utf-8', errors='replace')
    if max_bytes <= 0:
        return '', bool(encoded)
    if len(encoded) <= max_bytes:
        return raw, False
    prefix_bytes = _PARTIAL_DIAG_TRUNCATED_PREFIX.encode('utf-8')
    if max_bytes <= len(prefix_bytes):
        sliced = encoded[-max_bytes:]
        while sliced and (sliced[0] & 0xC0) == 0x80:
            sliced = sliced[1:]
        return sliced.decode('utf-8', errors='replace'), True
    budget = max_bytes - len(prefix_bytes)
    sliced = encoded[-budget:]
    while sliced and (sliced[0] & 0xC0) == 0x80:
        sliced = sliced[1:]
    return _PARTIAL_DIAG_TRUNCATED_PREFIX + sliced.decode('utf-8', errors='replace'), True


def _export_bounded_partial_streams(stdout_text, stderr_text, *, redact=False,
                                    field_cap=_PARTIAL_DIAG_FIELD_MAX_BYTES,
                                    total_cap=_PARTIAL_DIAG_TOTAL_MAX_BYTES):
    """对外导出有界 partial_stdout/partial_stderr：可选先脱敏，再按单字段与总字节上限保留尾部。"""
    out_s = _redact_runtime_secret(stdout_text or '') if redact else str(stdout_text or '')
    err_s = _redact_runtime_secret(stderr_text or '') if redact else str(stderr_text or '')
    out_len = len(out_s.encode('utf-8', errors='replace'))
    err_len = len(err_s.encode('utf-8', errors='replace'))
    if out_len <= field_cap and err_len <= field_cap and (out_len + err_len) <= total_cap:
        return out_s, err_s, False
    half = total_cap // 2
    if err_len <= half:
        err_budget = min(field_cap, err_len)
        out_budget = min(field_cap, max(0, total_cap - err_budget))
    elif out_len <= half:
        out_budget = min(field_cap, out_len)
        err_budget = min(field_cap, max(0, total_cap - out_budget))
    else:
        err_budget = min(field_cap, half)
        out_budget = min(field_cap, max(0, total_cap - err_budget))
    bounded_out, trunc_out = _bounded_utf8_tail(out_s, out_budget)
    bounded_err, trunc_err = _bounded_utf8_tail(err_s, err_budget)
    return bounded_out, bounded_err, bool(trunc_out or trunc_err)


def run_process(command, cwd, input_text=None, timeout_sec=600, env=None, shell=False, native_pid_file=None,
                *, check=True, on_line=None, stall_timeout_sec=None, on_pid=None,
                progress_lease_sec=None, max_wall_cap_sec=None, lease_stats=None):
    if _CANCELLED.is_set():
        raise HarnessError('任务已取消', 'cancelled', partial_stdout='', partial_stderr='')
    started_mono = time.monotonic()
    deadline = started_mono + timeout_sec
    eff_stall = float(stall_timeout_sec) if (stall_timeout_sec is not None and not isinstance(stall_timeout_sec, bool) and float(stall_timeout_sec) > 0) else None
    eff_lease = float(progress_lease_sec) if (progress_lease_sec is not None and not isinstance(progress_lease_sec, bool) and float(progress_lease_sec) > 0) else None
    eff_max_cap = float(max_wall_cap_sec) if (max_wall_cap_sec is not None and not isinstance(max_wall_cap_sec, bool) and float(max_wall_cap_sec) > 0) else None
    hard_cap_deadline = (
        started_mono + max(float(timeout_sec), eff_max_cap)
        if eff_max_cap is not None
        else (started_mono + max(float(timeout_sec), 1800.0, float(timeout_sec) * 3.0) if eff_lease is not None else deadline)
    )
    last_progress_mono = started_mono
    lease_extensions = 0
    progress_lock = threading.Lock()

    def _slide_lease():
        nonlocal deadline, last_progress_mono, lease_extensions
        now_p = time.monotonic()
        with progress_lock:
            last_progress_mono = now_p
            if eff_lease is not None:
                cand = min(hard_cap_deadline, now_p + eff_lease)
                if cand > deadline:
                    deadline = cand
                    lease_extensions += 1

    if (eff_stall is not None or eff_lease is not None) and on_line is None:
        from .observability import _progress_callback
        on_line = _progress_callback('', is_verify=True)
    has_dedicated_lease_hook = callable(getattr(on_line, '_bind_lease_callback', None))
    if has_dedicated_lease_hook and eff_lease is not None:
        on_line._bind_lease_callback(_slide_lease)
    proc = _start_process(command, cwd, {**(os.environ if env is None else env), **_NONINTERACTIVE_ENV}, shell)
    stdout, stderr, io_errors = [], [], []
    failure = None

    def read_lines(pipe, chunks, stream_name):
        nonlocal last_progress_mono
        try:
            for line in pipe:
                chunks.append(line)
                if on_line is not None:
                    try:
                        progressed = bool(on_line(stream_name, line))
                    except Exception:
                        progressed = False
                    if progressed:
                        if eff_lease is not None and not has_dedicated_lease_hook:
                            _slide_lease()
                        elif eff_stall is not None:
                            with progress_lock:
                                last_progress_mono = time.monotonic()
        except (OSError, ValueError) as exc:
            io_errors.append(str(exc))

    def write_input():
        try:
            with proc.stdin:
                if input_text:
                    proc.stdin.write(input_text)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, ValueError) as exc:
            io_errors.append(str(exc))

    threads = [threading.Thread(target=read_lines, args=(pipe, chunks, sname), daemon=True)
               for pipe, chunks, sname in ((proc.stdout, stdout, 'stdout'), (proc.stderr, stderr, 'stderr'))]
    threads.append(threading.Thread(target=write_input, daemon=True))
    try:
        emit_event('process_started', pid=proc.pid)
        if callable(on_pid):
            with contextlib.suppress(Exception):
                on_pid(proc.pid)
        for thread in threads:
            thread.start()
        reaping = False
        while proc.poll() is None or any(t.is_alive() for t in threads):
            if _CANCELLED.is_set():
                raise HarnessError('任务已取消', 'cancelled')
            now_mono = time.monotonic()
            with progress_lock:
                cur_deadline = deadline
            remaining = cur_deadline - now_mono
            if remaining <= 0:
                eff_hard_sec = round(cur_deadline - started_mono, 3)
                raise HarnessError(
                    '子进程超时', 'timeout',
                    timeout_sec=timeout_sec, hard_timeout_sec=eff_hard_sec, timeout_kind='hard_wall_timeout',
                    lease_extensions_count=lease_extensions,
                )
            wait_budget = remaining
            if eff_stall is not None:
                with progress_lock:
                    idle_sec = time.monotonic() - last_progress_mono
                stall_remaining = eff_stall - idle_sec
                if stall_remaining <= 0:
                    raise HarnessError(
                        f'子进程连续 {int(idle_sec)}s 无实质进展，触发停滞看门狗超时',
                        'timeout',
                        timeout_sec=eff_stall,
                        hard_timeout_sec=round(cur_deadline - started_mono, 3),
                        stall_timeout_sec=eff_stall,
                        idle_sec=round(idle_sec, 3),
                        timeout_kind='stall_no_progress',
                        lease_extensions_count=lease_extensions,
                    )
                wait_budget = min(wait_budget, stall_remaining)
            if proc.returncode is not None and not reaping:
                # 父进程退出后，后代仍可能持有管道写端。
                reaping = True
                cleanup_errors = _terminate_tree(proc, native_pid_file)
                if cleanup_errors:
                    raise HarnessError('父进程退出后无法核实后代清理', cleanup_errors=cleanup_errors)
            _CANCELLED.wait(min(wait_budget, 0.05))
        if _CANCELLED.is_set():
            raise HarnessError('任务已取消', 'cancelled')
        if native_pid_file and proc.returncode == 0 and not _interop_completed(native_pid_file, proc.returncode):
            raise HarnessError('WSL 包装进程已退出，Windows 监督进程未确认正常完成', native_completion_verified=False)
        emit_event('process_finished', pid=proc.pid, returncode=proc.returncode)
        if check and proc.returncode:
            raise HarnessError(f'子进程退出码 {proc.returncode}', returncode=proc.returncode)
        if io_errors and not proc.returncode:
            raise HarnessError('子进程管道读写失败', pipe_errors=io_errors)
        return subprocess.CompletedProcess(command, proc.returncode, ''.join(stdout), ''.join(stderr))
    except BaseException as exc:
        failure = exc
        raise
    finally:
        if isinstance(lease_stats, dict):
            with progress_lock:
                eff_dl_sec = round(deadline - started_mono, 3)
                lease_stats['lease_extensions_count'] = lease_extensions
                lease_stats['effective_deadline_sec'] = eff_dl_sec
                lease_stats['extended_wall_sec'] = round(max(0.0, (deadline - started_mono) - float(timeout_sec)), 3)
        cleanup_errors = _reap_process(proc, native_pid_file)
        for thread in threads:
            if thread.ident is not None:
                thread.join(timeout=1)
        if any(t.is_alive() for t in threads):
            cleanup_errors.append('Child pipe reader/writer did not stop')
        else:
            cleanup_errors.extend(_close_process_streams(proc))
        if isinstance(failure, HarnessError) or cleanup_errors:
            raw_out = ''.join(stdout)
            raw_err = ''.join(stderr)
            exp_out, exp_err, exp_trunc = _export_bounded_partial_streams(raw_out, raw_err, redact=False)
            if isinstance(failure, HarnessError):
                failure._raw_partial_stdout = raw_out
                failure._raw_partial_stderr = raw_err
                failure.details.update(process_started=True, partial_stdout=exp_out, partial_stderr=exp_err)
                if exp_trunc:
                    failure.details['partial_output_truncated'] = True
            if cleanup_errors:
                if failure is None:
                    cleanup_exc = HarnessError(
                        '子进程资源回收未完成', cleanup_errors=cleanup_errors,
                        partial_stdout=exp_out, partial_stderr=exp_err,
                        **({'partial_output_truncated': True} if exp_trunc else {}),
                    )
                    cleanup_exc._raw_partial_stdout = raw_out
                    cleanup_exc._raw_partial_stderr = raw_err
                    raise cleanup_exc
                else:
                    _note_cleanup_errors(failure, cleanup_errors)


def _cancel_signal(_signum, _frame):
    _CANCELLED.set()


def _validate_schema(value, schema, location='result'):
    expected = schema.get('type')
    valid = {'object': isinstance(value, dict), 'array': isinstance(value, list), 'string': isinstance(value, str),
             'integer': isinstance(value, int) and not isinstance(value, bool)}
    if expected and not valid.get(expected, False):
        raise OutputParseError(f'{location} 类型不符合 {expected}')
    if 'enum' in schema and value not in schema['enum']:
        raise OutputParseError(f'{location} 取值不合法')
    if expected == 'integer' and value < schema.get('minimum', value):
        raise OutputParseError(f'{location} 超出下界')
    if expected == 'string' and 'maxLength' in schema and len(value) > int(schema['maxLength']):
        raise OutputParseError(f'{location} 长度 {len(value)} 超出上限 {schema["maxLength"]}')
    if expected == 'object':
        properties = schema.get('properties', {})
        if any(key not in value for key in schema.get('required', [])):
            raise OutputParseError(f'{location} 缺少必需字段')
        if schema.get('additionalProperties') is False and set(value) - set(properties):
            raise OutputParseError(f'{location} 含未定义字段')
        for key, item in value.items():
            if key in properties:
                _validate_schema(item, properties[key], location + '.' + key)
    if expected == 'array':
        for index, item in enumerate(value):
            _validate_schema(item, schema['items'], f'{location}[{index}]')


def _is_agy_print_timeout_text(text):
    sample = str(text or '')
    low = sample.lower()
    if 'print timeout after' in low:
        return True
    if re.search(r'"(?:finished_reason|reason)"\s*:\s*"print_timeout"', sample):
        return True
    return False


def _parse_agy_error_line(line):
    stripped = line.strip()
    if not stripped.startswith('AGY_ERROR:'):
        return None
    body = stripped[len('AGY_ERROR:'):].strip()
    try:
        parsed = json.loads(body)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, RecursionError):
        return None


def _extract_errors_text(value):
    if not isinstance(value, list) or not value:
        return ''
    parts = []
    for item in value:
        if isinstance(item, str) and item.strip():
            parts.append(item.strip())
        elif isinstance(item, dict):
            msg = item.get('message') or item.get('error') or item.get('detail') or json.dumps(item, ensure_ascii=False)
            if str(msg).strip():
                parts.append(str(msg).strip())
        elif item is not None and str(item).strip():
            parts.append(str(item).strip())
    return '; '.join(parts)


def _missing_input(root, item):
    path = Path(root) / item
    try:
        if _has_unsafe_ancestor_or_link(path):
            return False
        path.stat()
    except FileNotFoundError:
        return True
    except OSError:
        pass
    return False


def _block_contract(task, root, scopes, readonly, negative=()):
    """Bind evidence to explicit requirements before the first worker can edit."""
    facts = {}
    root = Path(root).resolve()
    fold = os.name == 'nt' or root.as_posix().startswith('/mnt/')
    fence = ''
    for line in task.splitlines():
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})', line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = ''
            continue
        if fence:
            continue
        match = re.fullmatch(
            r'(?:请)?(必需输入|(?:必须)?读取|(?:必须)?修改|修复|必需环境变量|required input|required write|'
            r'required env|(?:must )?edit|(?:must )?read|fix|update)(?:\s*[:：]\s*|\s+|(?=[`"\']))(.+?)\s*', line, re.I,
        )
        if not match:
            continue
        role, item = match[1].lower(), match[2].removesuffix('。')
        if not item:
            continue
        if item[0] in ('"', "'", '`') and item[-1] == item[0]:
            if item.count(item[0]) != 2:
                continue
            item = item[1:-1]
        elif any(c.isspace() for c in item):
            continue
        if role in ('required env', '必需环境变量'):
            if re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', item):
                facts['missing_premise', 'env:' + item] = 'required_environment_unset'
            continue
        if not item or any(c in item for c in '*?[]<>"|\x00') or len(item) > 512:
            continue
        spelling = item.replace('\\', '/')
        drive, tail = ntpath.splitdrive(spelling)
        if ':' in tail or spelling.endswith('/') or spelling.startswith('//') or (drive and os.name != 'nt'):
            continue
        if drive and not ntpath.isabs(spelling):
            continue
        path = Path(os.path.abspath(root / spelling))
        write = role in ('必须修改', '修改', '修复', 'required write', 'must edit', 'edit', 'fix', 'update')
        if not path.is_relative_to(root):
            if write:
                facts['insufficient_write_scope', item] = 'required_write_outside_target'
            continue
        rel = path.relative_to(root).as_posix()
        if rel == '.' or _has_unsafe_ancestor_or_link(path):
            continue
        if write:
            # Naming a directory does not prove that a narrower grant for a
            # file inside it prevents the requested edit.
            if not path.is_dir() and (
                readonly or (scopes and not _scope_matches(rel, scopes, fold)) or _scope_matches(rel, negative, fold)
            ):
                facts['insufficient_write_scope', item] = 'required_write_not_authorized'
        elif _missing_input(root, rel):
            facts['missing_premise', rel] = 'required_input_absent'
    return facts


def _verify_blocked_claim(claim, contract, roots, env, interop):
    reason = claim['reason']
    evidence = []
    fold = bool(roots) and (os.name == 'nt' or Path(roots[0]).as_posix().startswith('/mnt/'))
    folded_contract = (
        {(k_reason, str(k_item).replace('\\', '/').casefold()): val for (k_reason, k_item), val in (contract or {}).items()}
        if fold and contract else {}
    )
    for item in claim['items']:
        fact = (contract or {}).get((reason, item))
        if fact is None and folded_contract and not str(item).startswith('env:'):
            fact = folded_contract.get((reason, str(item).replace('\\', '/').casefold()))
        if fact == 'required_input_absent' and not all(_missing_input(root, item) for root in roots):
            fact = None
        if fact == 'required_environment_unset' and (interop or item[4:] in env):
            fact = None
        if not fact:
            raise OutputParseError('阻断声明缺少可复核的任务要求或与实际状态不符', unverified_block_item=item)
        evidence.append({'item': item, 'fact': fact})
    return {'reason': reason, 'items': claim['items'], 'reported_evidence': claim['evidence'], 'evidence': evidence}


class _BlockedClaim(OutputParseError):
    """A protocol claim remains invalid until the caller's requirements prove it."""


def _check_output_status(parsed, *, task_result=False):
    """只解释协议错误，不把工具读出的额度说明或中间工具调用异常当作后端终止错误。"""
    if parsed.get('event', parsed.get('type')) in ('tool_call', 'tool_result'):
        return
    if parsed.get('type') == 'final' and not (isinstance(parsed.get('reason'), dict) and parsed['reason'].get('kind') == 'completed'):
        raise HarnessError('后端返回未完成状态', 'failed', reason=parsed.get('reason'))
    finished_reason = str(parsed.get('finished_reason', '')).lower()
    if finished_reason == 'print_timeout':
        raise HarnessError('后端输出因超时截断', 'timeout', finished_reason=finished_reason)
    if finished_reason in ('interrupted', 'cancelled', 'canceled'):
        raise HarnessError('后端执行被中断', 'cancelled', finished_reason=finished_reason)
    status = str(parsed.get('status', '')).lower()
    if status == 'blocked':
        if not task_result:
            raise OutputParseError('该协议位置不接受 blocked 回执', invalid_blockage=True)
        try:
            _validate_schema(parsed, BLOCKED_JSON_SCHEMA)
        except OutputParseError as exc:
            exc.details['invalid_blockage'] = True
            raise
        items = parsed['items']
        if (not 1 <= len(items) <= 64 or len(set(items)) != len(items)
                or any(not item.strip() or len(item) > 512 for item in items)
                or not parsed['evidence'].strip() or len(parsed['evidence']) > 2000):
            raise OutputParseError('阻断项或举证无效', invalid_blockage=True)
        raise _BlockedClaim('任务阻断声明待复核', claim=parsed)
    if status == 'timeout':
        raise HarnessError('后端返回超时回执', 'timeout', backend_status=status)
    if status in ('cancelled', 'canceled', 'interrupted'):
        raise HarnessError('后端返回取消回执', 'cancelled', backend_status=status)
    errors_text = _extract_errors_text(parsed.get('errors'))
    event_error = parsed.get('event', parsed.get('type')) == 'error'
    subtype_error = str(parsed.get('subtype', '')).lower().startswith('error')
    if (event_error or subtype_error or finished_reason == 'error' or parsed.get('is_error')
            or parsed.get('error') or errors_text
            or status in ('error', 'failed', 'partial', 'incomplete', 'invalid', 'waiting', 'running')):
        result_err = parsed.get('result') if isinstance(parsed.get('result'), str) else ''
        err_parts = [
            str(v).strip() for v in (parsed.get('error'), errors_text, parsed.get('message'), result_err)
            if v is not None and str(v).strip()
        ]
        error = '\n'.join(dict.fromkeys(err_parts))[-2000:]
        error_status = 'quota_exhausted' if _is_quota_exhausted(error) else 'failed'
        raise HarnessError('后端返回错误回执', error_status, backend_status=status or 'error',
                           finished_reason=finished_reason, error=error)


DSML_TAIL_RE = re.compile(r'(?:\s*</?[｜|]+DSML[｜|]+[^>]*>)+\s*$')


def _strip_dsml_tail(text):
    return DSML_TAIL_RE.sub('', text).strip()


_HEX4_CHARS = frozenset('0123456789abcdefABCDEF')
_VALID_JSON_ESCAPES = frozenset('"\\/bfnrt')
_LATEX_CONTROL_ESCAPE_RE = re.compile(
    r'^(?:[bf][A-Za-z]'
    r'|(?:nabla|notin|nmid|noindent|nonumber|norm|ni|nleq|ngeq'
    r'|rho|rightarrow|Rightarrow|rightharpoonup|rbrace|rangle|rceil|rfloor|rvert|rVert|rm'
    r'|tau|theta|Theta|vartheta|times|tilde|widetilde|triangle|triangleq|tfrac'
    r'|tanh|tan|top|to|therefore|textstyle)(?![A-Za-z])'
    r'|(?:neq|ne)(?![A-Za-z]|\s*=)'
    r'|nu(?=_(?=\{)|[\^\\{]|(?:\s*[,.;:)\]}\$]))'
    r'|(?:text(?:bf|it|tt|rm|sf|sc|normal)?|tag)(?=\s*\{)'
    r'|right(?=\s*[)\]\\|.]))'
)
_LINE_NUM_PREFIX_RE = re.compile(r':\d+$')
_WIN_SPACE_CONT_RE = re.compile(r'^ [A-Za-z0-9_.-]+\\')


def _starts_unescaped_win_drive(text, str_start, idx):
    return (
        idx - str_start >= 2
        and text[idx - 1] == ':'
        and text[idx - 2].isalpha()
        and (idx - str_start == 2 or not (text[idx - 3].isalnum() or text[idx - 3] in ('_', '/', '\\')))
        and idx + 1 < len(text)
        and text[idx + 1] not in ('\\', '"', '/')
    )


def _win_path_continues_at_char(text, idx, ch):
    if ch in ',;()[]{}<>|?*:\r\n\t':
        return False
    if ch.isspace():
        return ch == ' ' and bool(_WIN_SPACE_CONT_RE.match(text[idx:idx + 64]))
    return True


def _is_unescaped_control_collision(text, str_start, idx, win_path_active):
    nxt = text[idx + 1]
    if nxt not in 'bfnrt':
        return False
    if win_path_active:
        return True
    if nxt in 'nt' and _LINE_NUM_PREFIX_RE.search(text[max(str_start, idx - 16):idx]):
        return False
    return bool(_LATEX_CONTROL_ESCAPE_RE.match(text[idx + 1:idx + 32]))


def _repair_json_string_escapes(text):
    """在标准 json.loads 失败后，仅修复双引号字符串字面量内部的非法单反斜杠转义（如 Windows 路径与 LaTeX 命令）。"""
    if '\\' not in text:
        return text
    out = []
    in_string = False
    str_start = 0
    win_path_active = False
    idx = 0
    length = len(text)
    while idx < length:
        ch = text[idx]
        if not in_string:
            if ch == '"':
                in_string = True
                str_start = idx + 1
                win_path_active = False
            out.append(ch)
            idx += 1
            continue
        if ch == '"':
            in_string = False
            win_path_active = False
            out.append(ch)
            idx += 1
            continue
        if ch != '\\':
            if win_path_active and not _win_path_continues_at_char(text, idx, ch):
                win_path_active = False
            out.append(ch)
            idx += 1
            continue
        if idx + 1 >= length:
            out.append('\\\\')
            idx += 1
            continue
        if not win_path_active and _starts_unescaped_win_drive(text, str_start, idx):
            win_path_active = True
        nxt = text[idx + 1]
        if nxt == '"':
            win_path_active = False
            out.append('\\"')
            idx += 2
            continue
        if nxt == '\\':
            out.append('\\\\')
            idx += 2
            continue
        if nxt in _VALID_JSON_ESCAPES and not _is_unescaped_control_collision(text, str_start, idx, win_path_active):
            out.append('\\')
            out.append(nxt)
            idx += 2
            continue
        if nxt == 'u' and idx + 6 <= length and all(c in _HEX4_CHARS for c in text[idx + 2:idx + 6]):
            out.append(text[idx:idx + 6])
            idx += 6
            continue
        out.append('\\\\')
        idx += 1
    return ''.join(out)


def _has_unrepaired_latex_escape(text):
    if '\\' not in text:
        return False
    in_string = False
    str_start = 0
    win_path_active = False
    idx = 0
    length = len(text)
    while idx < length:
        ch = text[idx]
        if not in_string:
            if ch == '"':
                in_string = True
                str_start = idx + 1
                win_path_active = False
            idx += 1
            continue
        if ch == '"':
            in_string = False
            win_path_active = False
            idx += 1
            continue
        if ch != '\\':
            if win_path_active and not _win_path_continues_at_char(text, idx, ch):
                win_path_active = False
            idx += 1
            continue
        if idx + 1 >= length:
            return False
        if not win_path_active and _starts_unescaped_win_drive(text, str_start, idx):
            win_path_active = True
        nxt = text[idx + 1]
        if nxt == '"':
            win_path_active = False
            idx += 2
            continue
        if nxt in ('\\', '/'):
            idx += 2
            continue
        if _is_unescaped_control_collision(text, str_start, idx, win_path_active):
            return True
        if nxt == 'u' and idx + 6 <= length and all(c in _HEX4_CHARS for c in text[idx + 2:idx + 6]):
            idx += 6
            continue
        idx += (1 if win_path_active else 2)
    return False


def _repair_unclosed_json_tail(text):
    """保守修补模型在长数组尾部漏写 1~2 个闭合括号（如 `["..."}` 缺 `]`）的情况。"""
    s = str(text or '').strip()
    if not s.startswith('{'):
        return None
    out = []
    stack = []
    in_string = False
    escaped = False
    repairs = 0
    for ch in s:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            continue
        if ch in ('{', '['):
            stack.append(ch)
            out.append(ch)
            continue
        if ch == '}':
            if not stack:
                return None
            if stack[-1] == '[':
                if '{' not in stack:
                    return None
                while stack and stack[-1] == '[':
                    stack.pop()
                    out.append(']')
                    repairs += 1
                    if repairs > 2:
                        return None
            if not stack or stack[-1] != '{':
                return None
            stack.pop()
            out.append(ch)
            continue
        if ch == ']':
            if not stack:
                return None
            if stack[-1] == '{':
                if '[' not in stack:
                    return None
                while stack and stack[-1] == '{':
                    stack.pop()
                    out.append('}')
                    repairs += 1
                    if repairs > 2:
                        return None
            if not stack or stack[-1] != '[':
                return None
            stack.pop()
            out.append(ch)
            continue
        out.append(ch)
    if in_string:
        return None
    if stack:
        if len(stack) + repairs > 2:
            return None
        while stack:
            opener = stack.pop()
            out.append('}' if opener == '{' else ']')
            repairs += 1
    if repairs == 0:
        return None
    return ''.join(out)


def _loads_relaxed_dict(candidate):
    try:
        parsed = json.loads(candidate, strict=False)
    except ValueError:
        repaired = _repair_json_string_escapes(candidate)
    except RecursionError:
        return None
    else:
        return parsed if isinstance(parsed, dict) else None
    if repaired != candidate:
        try:
            parsed = json.loads(repaired, strict=False)
            if isinstance(parsed, dict):
                return parsed
        except (ValueError, RecursionError):
            pass
    for attempt in dict.fromkeys((repaired, candidate)):
        repaired_tail = _repair_unclosed_json_tail(attempt)
        if not repaired_tail:
            continue
        try:
            parsed = json.loads(repaired_tail, strict=False)
            if isinstance(parsed, dict):
                return parsed
        except (ValueError, RecursionError):
            continue
    return None


def _load_stream_event(text):
    try:
        return json.loads(text)
    except ValueError:
        repaired = _repair_json_string_escapes(text)
        if repaired == text:
            raise
        return json.loads(repaired)


def _decode_output_json(raw_text):
    raw = _strip_dsml_tail(raw_text.strip().lstrip('\ufeff'))
    if not raw:
        raise OutputParseError('子任务输出为空')
    try:
        return json.loads(raw)
    except RecursionError as exc:
        raise OutputParseError('JSON 嵌套过深') from exc
    except ValueError as exc:
        relaxed_top = _loads_relaxed_dict(raw)
        if relaxed_top is not None:
            return relaxed_top

        def _raise_if_stream_error_lines(text):
            err_items = []
            saw_timeout = False
            for raw_line in text.splitlines():
                stripped_line = _strip_dsml_tail(raw_line.strip())
                if not stripped_line:
                    continue
                parsed_err = _parse_agy_error_line(stripped_line)
                if parsed_err is not None:
                    err_items.append(parsed_err)
                    continue
                if re.match(r'^(?:\[agy\]\s+print timeout after\b|error:\s+print timeout after\b)', stripped_line, re.I):
                    saw_timeout = True
            for item in err_items:
                reason = str(item.get('reason') or '').lower()
                short_err = str(item.get('short_error') or item.get('message') or '')
                if reason == 'print_timeout' or 'print timeout after' in short_err.lower():
                    raise HarnessError('后端输出因超时截断', 'timeout', finished_reason='print_timeout')
                if _is_quota_exhausted(short_err):
                    raise HarnessError('后端返回错误回执', 'quota_exhausted', error=short_err[-2000:])
            if saw_timeout:
                raise HarnessError('后端输出因超时截断', 'timeout', finished_reason='print_timeout')
            if err_items:
                short_err = str(err_items[-1].get('short_error') or err_items[-1])[-2000:]
                raise HarnessError('后端返回错误回执', 'failed', error=short_err)

        _raise_if_stream_error_lines(raw)
        fence = re.fullmatch(r'```(?:json)?\s*(\{[\s\S]*\})\s*```', raw)
        if fence:
            fenced_dict = _loads_relaxed_dict(_strip_dsml_tail(fence.group(1)))
            if fenced_dict is not None:
                return fenced_dict
        try:
            events = []
            for line in raw.splitlines():
                stripped = _strip_dsml_tail(line.strip())
                if not stripped or stripped.startswith('[llm-'):
                    continue
                events.append(_load_stream_event(stripped))
        except (ValueError, RecursionError) as decode_error:
            # 兼容 CLI wrapper（如 Windows .CMD / 插件提示行）混入少量非 JSON 诊断行的 JSONL 事件流
            tolerant_events = []
            for line in raw.splitlines():
                stripped = _strip_dsml_tail(line.strip())
                if not stripped or not (stripped.startswith('{') and stripped.endswith('}')):
                    continue
                try:
                    ev_obj = _load_stream_event(stripped)
                except (ValueError, RecursionError):
                    continue
                if isinstance(ev_obj, dict):
                    _check_output_status(ev_obj)
                    tolerant_events.append(ev_obj)
            tolerant_results = [
                ev for ev in tolerant_events
                if ev.get('event') == 'result' or ev.get('type') in ('final', 'result')
            ]
            if len(tolerant_results) == 1:
                return tolerant_results[0]

            for pattern in (r'```(?:json)?\s*(\{[\s\S]*\})\s*```', r'```(?:json)?\s*(\{[\s\S]*?\})\s*```'):
                fence = re.search(pattern, raw)
                if fence:
                    fenced_dict = _loads_relaxed_dict(_strip_dsml_tail(fence.group(1)))
                    if fenced_dict is not None:
                        return fenced_dict
            decoder = json.JSONDecoder(strict=False)
            schema_candidates = []
            search_pos = 0
            for _ in range(64):
                brace_idx = raw.find('{', search_pos)
                if brace_idx < 0:
                    break
                search_pos = brace_idx + 1
                slice_used = raw[brace_idx:]
                was_repaired = False
                try:
                    candidate_obj, rel_end = decoder.raw_decode(slice_used)
                except ValueError:
                    repaired_slice = _repair_json_string_escapes(slice_used)
                    if repaired_slice == slice_used:
                        continue
                    try:
                        candidate_obj, rel_end = decoder.raw_decode(repaired_slice)
                    except (ValueError, RecursionError):
                        continue
                    slice_used, was_repaired = repaired_slice, True
                except RecursionError:
                    continue
                if isinstance(candidate_obj, dict) and candidate_obj:
                    tail_rest = _strip_dsml_tail(slice_used[rel_end:]).strip()
                    if not tail_rest or re.fullmatch(r'```+', tail_rest):
                        return candidate_obj
                    if 'summary' in candidate_obj and ('content' in candidate_obj or 'findings' in candidate_obj):
                        schema_candidates.append(candidate_obj)
                        adv_end = brace_idx + (1 if was_repaired else rel_end)
                        search_pos = max(search_pos, adv_end)
            if len(schema_candidates) == 1:
                return schema_candidates[0]
            first_brace = raw.find('{')
            if first_brace >= 0:
                tail_repaired = _loads_relaxed_dict(raw[first_brace:])
                if tail_repaired is not None:
                    return tail_repaired
            raise OutputParseError('子任务输出不是合法 JSON') from decode_error
        results = []
        for event in events:
            if not isinstance(event, dict):
                raise OutputParseError('输出流事件必须为对象') from exc
            _check_output_status(event)
            if event.get('event') == 'result' or event.get('type') in ('final', 'result'):
                results.append(event)
        if len(results) != 1:
            raise OutputParseError('输出流必须包含一个最终 result 回执') from exc
        return results[0]


def _extract_json_object(raw_text, schema=None, *, strict=False):
    schema = schema or AUDIT_JSON_SCHEMA
    decode = json.loads if strict else _decode_output_json
    parsed = decode(raw_text)
    # 字典和字符串包装共用深度上限，字符串解包不能递归重置计数。
    for _ in range(8):
        if not isinstance(parsed, dict):
            raise OutputParseError('最终回执必须为对象')
        _check_output_status(parsed, task_result=schema in (TASK_JSON_SCHEMA, PAPER_COMPACT_TASK_SCHEMA))
        if all(key in parsed for key in schema['required']):
            _validate_schema(parsed, schema)
            if not parsed['summary'].strip():
                raise OutputParseError('summary 为空')
            if 'content' in schema['properties'] and not parsed['content'].strip():
                raise OutputParseError('任务正文 content 为空')
            for finding in parsed.get('findings', []):
                if finding['line_end'] < finding['line_start']:
                    raise OutputParseError('发现项的行号范围倒置')
            return parsed
        if parsed.get('event', parsed.get('type')) in ('tool_call', 'tool_result'):
            raise OutputParseError('中间工具事件不能充当最终回执')
        next_value = None
        for key in ('structured_output', 'result', 'response', 'output', 'text', 'content'):
            if key in parsed and isinstance(parsed[key], (dict, str)):
                next_value = parsed[key]
                break
        if isinstance(next_value, str):
            next_value = decode(next_value)
        if next_value is None:
            break
        parsed = next_value
    raise OutputParseError('回执缺少符合指定结构的结果')


def _read_rpc_lines(stream, inbox, stopped=None):
    def publish(line):
        while stopped is None or not stopped.is_set():
            try:
                inbox.put(line, timeout=0.05)
                return
            except queue.Full:
                continue

    try:
        for line in stream:
            if stopped is not None and stopped.is_set():
                break
            publish(line)
    except (OSError, ValueError):
        pass
    finally:
        publish(None)


def _codex_rate_limit_snapshot(response):
    buckets = response.get('rateLimitsByLimitId')
    rate = buckets.get('codex') if isinstance(buckets, dict) else None
    if not isinstance(rate, dict):
        rate = response.get('rateLimits')
    if not isinstance(rate, dict) or rate.get('limitId') not in (None, 'codex'):
        return {}
    windows = {}
    labels = {300: '5h_window', 10080: 'weekly_window'}
    for name in ('primary', 'secondary'):
        window = rate.get(name)
        if not isinstance(window, dict):
            continue
        minutes, used = window.get('windowDurationMins'), window.get('usedPercent')
        if type(minutes) is not int or minutes not in labels or type(used) not in (int, float) or not 0 <= used <= 100:
            continue
        reset = window.get('resetsAt')
        windows[labels[minutes]] = {
            'used_pct': f'{used:g}%',
            'resets_at': reset if type(reset) is int and reset > 0 else None,
        }
    if not windows:
        return {}
    return {'source': 'codex_app_server_account_rate_limits',
            'fetched_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'windows': windows}


def _query_codex_stdio(command, cwd, env, native_pid_file, timeout_sec, *, quota_snapshot=None):
    if _CANCELLED.is_set():
        raise HarnessError('任务已取消', 'cancelled')
    deadline = time.monotonic() + timeout_sec
    try:
        proc = _start_process(command, cwd, env)
    except OSError as exc:
        raise HarnessError('无法启动 Codex 模型目录查询', stderr=str(exc)) from exc
    inbox = queue.Queue(maxsize=128)
    outbox = queue.Queue()
    writer_errors = queue.Queue(maxsize=1)
    stopped = threading.Event()
    errors = collections.deque(maxlen=8)
    stdout_reader = threading.Thread(target=_read_rpc_lines, args=(proc.stdout, inbox, stopped),
                                     name='cae-rpc-stdout', daemon=True)

    def drain_stderr():
        try:
            for line in proc.stderr:
                errors.append(line[-2000:])
        except (OSError, ValueError):
            pass

    stderr_reader = threading.Thread(target=drain_stderr, name='cae-rpc-stderr', daemon=True)

    def write_requests():
        try:
            while True:
                message = outbox.get()
                if message is None:
                    break
                proc.stdin.write(message)
                proc.stdin.flush()
        except (OSError, ValueError) as exc:
            writer_errors.put(exc)
        finally:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass

    stdin_writer = threading.Thread(target=write_requests, name='cae-rpc-stdin', daemon=True)
    failure = None

    def send(message):
        outbox.put(json.dumps(message) + '\n')

    def rpc(number, method, params=None, *, rpc_deadline=deadline):
        message = {'id': number, 'method': method}
        if params is not None:
            message['params'] = params
        send(message)
        while True:
            if _CANCELLED.is_set():
                raise HarnessError('任务已取消', 'cancelled')
            remaining = rpc_deadline - time.monotonic()
            if remaining <= 0:
                raise HarnessError('Codex 模型目录查询超时', 'timeout')
            try:
                write_error = writer_errors.get_nowait()
            except queue.Empty:
                pass
            else:
                raise HarnessError('Codex 模型目录通信失败', stderr=str(write_error)) from write_error
            try:
                line = inbox.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                continue
            if line is None:
                raise HarnessError('Codex app-server 在返回模型目录前退出')
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(event, dict) or event.get('id') != number or 'method' in event:
                continue
            if event.get('error'):
                raise HarnessError(f'Codex {method} 返回错误', stderr=str(event['error'])[-2000:])
            if not isinstance(event.get('result'), dict):
                raise HarnessError(f'Codex {method} 回执结构无效')
            return event['result']

    try:
        stdout_reader.start()
        stderr_reader.start()
        stdin_writer.start()
        rpc(1, 'initialize', {'clientInfo': {'name': 'cae_harness', 'version': '1.0'},
                              'capabilities': {'experimentalApi': True}})
        send({'method': 'initialized'})
        listing = {}
        params = {'includeHidden': False, 'limit': 100}
        cursors = set()
        for number in range(2, 12):
            response = rpc(number, 'model/list', params)
            data = response.get('data')
            if not isinstance(data, list):
                raise HarnessError('Codex 模型列表结构无效')
            for model in data:
                slug = model.get('model') if isinstance(model, dict) else None
                if isinstance(slug, str) and slug and not model.get('hidden'):
                    listing[slug] = model
            cursor = response.get('nextCursor')
            if cursor is None:
                break
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                raise HarnessError('Codex 模型列表分页游标无效')
            cursors.add(cursor)
            params['cursor'] = cursor
        else:
            raise HarnessError('Codex 模型目录超出查询页数上限')
        if not listing:
            raise HarnessError('Codex 模型目录为空，停止派工')
        now = time.monotonic()
        if quota_snapshot is not None and now < deadline:
            # One optional request on the existing server after model pagination.
            try:
                response = rpc(12, 'account/rateLimits/read', rpc_deadline=min(deadline, now + 2))
            except HarnessError as exc:
                if exc.status == 'cancelled':
                    raise
            else:
                quota_snapshot.update(_codex_rate_limit_snapshot(response))
        return listing
    except HarnessError as exc:
        failure = exc
        raise
    except OSError as exc:
        failure = HarnessError('Codex 模型目录通信失败', stderr=str(exc))
        raise failure from exc
    except BaseException as exc:
        failure = exc
        raise
    finally:
        # 写线程独占 stdin；控制线程不能 close 一个正被阻塞写入的文本管道。
        outbox.put(None)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        # 正常退出也回收后代，避免后代继承管道让读取线程永久等 EOF。
        stopped.set()
        premature_exit = native_pid_file and proc.poll() == 0 and not _interop_completed(native_pid_file, 0)
        cleanup_errors = _reap_process(proc, native_pid_file)
        if premature_exit:
            cleanup_errors.append('Windows supervisor completion unverified')
        for reader in (stdout_reader, stderr_reader, stdin_writer):
            if reader.ident is not None:
                reader.join(timeout=5)
            if reader.is_alive():
                cleanup_errors.append(reader.name + ' did not stop')
        if not any(reader.is_alive() for reader in (stdout_reader, stderr_reader, stdin_writer)):
            cleanup_errors.extend(_close_process_streams(proc))
        if isinstance(failure, HarnessError) and errors:
            failure.details['stderr'] = (str(failure.details.get('stderr') or '') + '\n' + ''.join(errors))[-3000:]
        if cleanup_errors:
            if failure is not None:
                if isinstance(failure, Exception) and not isinstance(failure, HarnessError):
                    raise HarnessError(str(failure), cleanup_errors=cleanup_errors) from failure
                _note_cleanup_errors(failure, cleanup_errors)
            elif sys.exc_info()[0] is None:
                raise HarnessError('Codex 模型查询资源回收未完成', cleanup_errors=cleanup_errors)


def _query_codex_listing(info, timeout_sec=30):
    if _CANCELLED.is_set():
        raise HarnessError('任务已取消', 'cancelled')
    home = info.get('config_home')
    binary = info.get('binary')
    if not home or not binary:
        raise HarnessError('未发现 Codex 或其配置目录，无法刷新模型列表')
    command = [binary, 'app-server', '--stdio']
    quota_snapshot = {}
    if info.get('windows_interop'):
        if not shutil.which('powershell.exe'):
            raise HarnessError('WSL 跨端查询需要 powershell.exe 进行进程监督')
        windows_temp = _wsl_path(Path(_windows_env('TEMP')), windows=False)
        with _managed_temp_dir(prefix='cae-harness-', dir=windows_temp) as cwd:
            command, pid_file = _interop_command(command, cwd, cwd, None, home)
            listing = _query_codex_stdio(command, cwd, None, pid_file, timeout_sec, quota_snapshot=quota_snapshot)
    else:
        env = os.environ.copy()
        env.update(CODEX_HOME=home, CAE_HARNESS_DEPTH='1')
        listing = _query_codex_stdio(command, None, env, None, timeout_sec, quota_snapshot=quota_snapshot)
    info.pop('online_quota_snapshot', None)
    if quota_snapshot:
        info['online_quota_snapshot'] = quota_snapshot
    return listing


def _quota_startup_only(stdout):
    """只有空输出或明确启动/错误事件才证明尚未执行任务；未知事件按已执行处理。"""
    for line in (stdout or '').splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            return False
        if not isinstance(event, dict):
            return False
        kind = event.get('event', event.get('type'))
        if kind in ('init', 'session', 'thread.started', 'turn.started', 'turn.failed', 'error'):
            continue
        if kind == 'status' and event.get('phase') in ('turn_start', 'step_start'):
            continue
        if kind == 'final' and not event.get('text'):
            continue
        if kind == 'system' and event.get('subtype') == 'init':
            continue
        if kind == 'result':
            result = event.get('result', event)
            if (isinstance(result, dict) and type(result.get('num_turns')) is int and result['num_turns'] == 0
                    and not any(result.get(key) for key in ('structured_output', 'response', 'output', 'content', 'text'))):
                continue
        return False
    return True


def _backend_diagnostics(result, *, structured_only=False):
    parts = [] if structured_only else [result.stderr or '']

    def error_details(event, depth=0):
        details = {key: event[key] for key in (
            'event', 'type', 'subtype', 'status', 'finished_reason', 'is_error', 'error', 'message',
            'code', 'reason', 'short_error', 'detail', 'details') if key in event}
        errors_text = _extract_errors_text(event.get('errors'))
        if errors_text:
            details['errors'] = event['errors']
            details['errors_joined'] = errors_text
        is_error = bool(
            event.get('is_error') or event.get('error') or errors_text
            or str(event.get('subtype', '')).lower().startswith('error')
            or str(event.get('status', '')).lower() in (
                'error', 'failed', 'partial', 'incomplete', 'invalid', 'waiting', 'running',
                'timeout', 'cancelled', 'canceled', 'interrupted')
            or str(event.get('finished_reason', '')).lower() in (
                'error', 'print_timeout', 'interrupted', 'cancelled', 'canceled')
        )
        nested = event.get('result')
        if isinstance(nested, dict) and depth < 8:
            nested_details, nested_error = error_details(nested, depth + 1)
            if nested_details:
                details['result'] = nested_details
            is_error = is_error or nested_error
        elif isinstance(nested, str) and is_error and nested.strip():
            details['result'] = nested[-2000:]
        return details, is_error

    for line in (result.stdout or '').splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            if not structured_only:
                parts.append(line)
            continue
        if isinstance(event, dict):
            kind = event.get('event', event.get('type'))
            if kind in ('error', 'result', 'turn.failed'):
                details, is_error = error_details(event)
                if kind != 'result' or is_error:
                    parts.append(json.dumps(details, ensure_ascii=False))
    return '\n'.join(part for part in parts if part).strip()


def _dsh_dotenv_key(home):
    for line in _optional_text(Path(home) / '.env').splitlines():
        if line.lstrip().startswith('#'):
            continue
        key, eq, value = line.partition('=')
        if eq and re.sub(r'^export\s+', '', key.strip()) == 'DEEPSEEK_API_KEY':
            value = _credential_scalar(value)
            return value if _usable_credential(value) else None
    return None


_DSH_PERMISSION_CACHE = {}
_DSH_PERMISSION_LOCK = threading.Lock()


def _dsh_supports_cli_permission_flags(binary, env=None, *, interop=False, probe_cwd=None):
    try:
        stamp = Path(binary).stat().st_mtime_ns
    except OSError:
        return False
    key = (str(binary), stamp, bool(interop))
    cache = _facade.resolve('_DSH_PERMISSION_CACHE', _DSH_PERMISSION_CACHE)
    with _DSH_PERMISSION_LOCK:
        if key in cache:
            return cache[key]
        try:
            probe_cmd = [binary, '--profile', 'headless', '--help']
            if interop and _is_posix() and str(binary).lower().endswith(('.cmd', '.bat')):
                probe_cmd = ['cmd.exe', '/c', _wsl_path(Path(binary)), '--profile', 'headless', '--help']
            safe_cwd = Path(probe_cwd) if probe_cwd is not None else Path(tempfile.gettempdir())
            result = run_process(probe_cmd, safe_cwd,
                                 timeout_sec=8.0 if interop else 5.0, env=env)
            output = (result.stdout or '') + (result.stderr or '')
            is_help = bool(re.search(r'(?im)(?:usage:|options:|--help|--profile)', output))
            if result.returncode != 0 or not is_help:
                return False
            supported = '--permission-mode' in output
        except (OSError, HarnessError, subprocess.TimeoutExpired):
            return False
        cache[key] = supported
        return supported


_INLINE_OMITTED_LIST_MAX_ITEMS = 80
_INLINE_OMITTED_LIST_MAX_BYTES = 8 * 1024
_INLINE_OMITTED_RECEIPT_MAX_ITEMS = 200
_CODEX_MAX_PROMPT_CHARS = 950_000


def _inline_readonly_cap_bytes(prefix=''):
    hd = _headless_tunables()
    default_kib = _positive_int(hd.get('inline_readonly_max_kib')) or 512
    if str(prefix or '').strip().lower() == 'agy':
        agy_kib = _positive_int(hd.get('agy_inline_readonly_max_kib'))
        if agy_kib is None:
            agy_kib = min(default_kib, 128)
        return agy_kib * 1024
    return default_kib * 1024


def _format_omitted_list_suffix(omitted):
    if not omitted:
        return ''
    prefix_text = '\n未内联清单：'
    shown = []
    used = len(prefix_text.encode('utf-8'))
    for rel in omitted:
        if len(shown) >= _INLINE_OMITTED_LIST_MAX_ITEMS:
            break
        sep = ', ' if shown else ''
        piece = sep + rel
        piece_bytes = len(piece.encode('utf-8'))
        if shown and used + piece_bytes > _INLINE_OMITTED_LIST_MAX_BYTES:
            break
        shown.append(rel)
        used += piece_bytes
    rest = len(omitted) - len(shown)
    tail = f' ...（其余 {rest} 个文件已省略，请按需定向读取）' if rest > 0 else ''
    return prefix_text + ', '.join(shown) + tail


def _strip_leading_dot_slash(path_str):
    s = str(path_str or '').replace('\\', '/')
    while s.startswith('./'):
        s = s[2:]
    return s


def _lookup_inline_line_range(file_line_ranges, rel):
    if not isinstance(file_line_ranges, dict) or not rel:
        return None
    norm = _strip_leading_dot_slash(rel)
    raw = file_line_ranges.get(norm)
    if raw is None:
        for k, v in file_line_ranges.items():
            if _strip_leading_dot_slash(k) == norm:
                raw = v
                break
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        s, e = raw[0], raw[1]
        if type(s) is int and type(e) is int and s >= 1 and e >= s:
            return (s, e)
    return None


def _inline_readonly_prompt(prompt, root, rel_files=None, *, exclude_agent_instructions=False, included=None, summary=None, prefix='', file_line_ranges=None):
    root = Path(root).resolve()
    norm_rels = [_literal_input_path(rel) for rel in rel_files] if rel_files is not None else None
    explicit_single = norm_rels is not None and len(norm_rels) == 1
    if norm_rels is None:
        raw_records = collect_target_files(root)
        if exclude_agent_instructions:
            records = [
                item for item in raw_records
                if Path(item['rel_path']).name.upper() not in _AGENT_INSTRUCTION_FILENAMES
            ]
            if raw_records and not records:
                raise HarnessError(_CLEAN_ROOM_ONLY_INSTR_ERROR)
        else:
            records = raw_records
    else:
        records = [{'rel_path': rel, 'path': root / rel} for rel in norm_rels]
        excluded_instructions = []
        if exclude_agent_instructions and not explicit_single:
            filtered = []
            for item in records:
                if posixpath.basename(item['rel_path']).upper() in _AGENT_INSTRUCTION_FILENAMES:
                    excluded_instructions.append(item['rel_path'])
                else:
                    filtered.append(item)
            if records and not filtered:
                raise HarnessError(_CLEAN_ROOM_ONLY_INSTR_ERROR)
            records = filtered
    cap = _inline_readonly_cap_bytes(prefix)
    header_full = '\n\n所需目标文件原文已附带精确行号内联在下方，请勿再重复调用文件读取工具遍历工作区。\n'
    header_partial = '\n\n以下已内联文件附带精确行号，对已内联文件请勿再重复调用文件读取工具；未内联清单中的非敏感文本文件可按需单次读取。\n'
    blocks, block_rels, omitted, cap_omitted_count = [], [], list(excluded_instructions if norm_rels is not None else []), 0
    size = max(len(header_full.encode('utf-8')), len(header_partial.encode('utf-8')))
    for item in records:
        path, rel = Path(item['path']), item['rel_path']
        if (path.name.startswith('.env') or re.search(r'(?i)(credential|secret|auth\.json|private.?key|\.pem$|\.key$)', path.name)):
            omitted.append(rel)
            continue
        if explicit_single and exclude_agent_instructions and not path.exists():
            neutral_candidate = path.with_name(f'{_STAGED_NEUTRAL_PREFIX}{path.name}{_STAGED_NEUTRAL_SUFFIX}')
            if neutral_candidate.exists():
                path = neutral_candidate
        try:
            path.resolve().relative_to(root)
            if _is_link(path) or any(_is_link(parent) for parent in path.parents if parent != root and root in parent.parents):
                raise ValueError('linked source')
            line_range = _lookup_inline_line_range(file_line_ranges, rel)
            if line_range is not None:
                start_ln, end_ln = line_range
                sliced_lines = []
                with path.open('r', encoding='utf-8') as fh:
                    for lineno, raw_line in enumerate(fh, 1):
                        if '\0' in raw_line:
                            raise ValueError('binary source')
                        if lineno > end_ln:
                            break
                        if lineno >= start_ln:
                            sliced_lines.append(f'{lineno}: {raw_line.rstrip(chr(10)).rstrip(chr(13))}')
                numbered = '\n'.join(sliced_lines)
                block = f'=== FILE: {rel} (lines {start_ln}-{end_ln}) ===\n{numbered}\n\n'
            else:
                if path.stat().st_size > cap:
                    omitted.append(rel)
                    cap_omitted_count += 1
                    continue
                text = path.read_text(encoding='utf-8')
                if '\0' in text:
                    raise ValueError('binary source')
                numbered = '\n'.join(f'{index}: {line}' for index, line in enumerate(text.splitlines(), 1))
                block = f'=== FILE: {rel} ===\n{numbered}\n\n'
            block_size = len(block.encode('utf-8'))
            if size + block_size > cap:
                omitted.append(rel)
                cap_omitted_count += 1
                continue
            size += block_size
            blocks.append(block)
            block_rels.append(rel)
        except (OSError, ValueError):
            omitted.append(rel)
    if str(prefix or '').strip().lower() == 'codex':
        # Codex CLI 单条输入协议硬上限约 1,048,576 字符；预留安全余量防止 input_too_large。
        codex_max_chars = _facade.resolve('_CODEX_MAX_PROMPT_CHARS', _CODEX_MAX_PROMPT_CHARS)
        while blocks:
            candidate_suffix = _format_omitted_list_suffix(omitted)
            candidate_header = header_partial if omitted else header_full
            total_chars = len(prompt) + len(candidate_header) + sum(len(b) for b in blocks) + len(candidate_suffix)
            if total_chars <= codex_max_chars:
                break
            dropped_block = blocks.pop()
            dropped_rel = block_rels.pop()
            size -= len(dropped_block.encode('utf-8'))
            omitted.insert(0, dropped_rel)
            cap_omitted_count += 1
    if included is not None:
        included.extend(block_rels)
    if isinstance(summary, dict):
        omitted_cap = _facade.resolve('_INLINE_OMITTED_RECEIPT_MAX_ITEMS', _INLINE_OMITTED_RECEIPT_MAX_ITEMS)
        summary.update(
            inlined_count=len(blocks),
            omitted_count=len(omitted),
            cap_omitted_count=cap_omitted_count,
            inlined_bytes=size if blocks else 0,
            cap_bytes=cap,
            omitted_files=list(omitted[:omitted_cap]),
            omitted_files_truncated=len(omitted) > omitted_cap,
        )
        if norm_rels is not None and excluded_instructions:
            summary['excluded_instruction_files'] = list(excluded_instructions)
    header = header_partial if omitted else header_full
    suffix = _format_omitted_list_suffix(omitted)
    return prompt + (header + ''.join(blocks) if blocks else '') + suffix


def extract_cli_token_usage(prefix, raw_stdout, raw_stderr='', *, resumed=False):
    unknown = {'input_tokens': None, 'cached_input_tokens': None, 'output_tokens': None,
               'total_tokens': None, 'usage_source': 'unreported_by_cli'}
    reports = []
    dsh_steps = {}
    claude_results = {}

    def model_counts(models):
        fields = (('inputTokens', 'input_tokens'), ('outputTokens', 'output_tokens'),
                  ('cacheReadInputTokens', 'cache_read_input_tokens'),
                  ('cacheCreationInputTokens', 'cache_creation_input_tokens'))
        counts = {}
        for source, target in fields:
            values = [integer(usage.get(source)) for usage in models.values() if isinstance(usage, dict)]
            if values and all(value is not None for value in values):
                counts[target] = sum(values)
        return counts

    def visit(value, terminal=False):
        if not isinstance(value, dict):
            return
        terminal = terminal or value.get('type') in ('final', 'result', 'turn.completed') or value.get('event') in ('final', 'result')
        if prefix == 'claude' and value.get('type') == 'result':
            increments = value.get('model_usage_since_last_result')
            index = integer(value.get('result_index'))
            if index is None:
                index = len(claude_results)
            increment = normalize(model_counts(increments)) if isinstance(increments, dict) else None
            if index in claude_results and claude_results[index] != increment:
                increment = None
            claude_results[index] = increment
        # Claude result.usage and modelUsage can both restore historic totals.
        # Per-message counters on a resumed stream cover individual calls only.
        if (prefix == 'claude' or prefix == 'agy') and resumed:
            return
        if prefix == 'dsh' and value.get('type') == 'status' and value.get('phase') == 'step_end':
            turn, step = value.get('turn'), value.get('step')
            if type(turn) is int and type(step) is int:
                usage = normalize(value.get('usage') or {}) if isinstance(value.get('usage'), dict) else None
                key = (turn, step)
                if key in dsh_steps and dsh_steps[key] != usage:
                    usage = None
                dsh_steps[key] = usage
                return
        for key in ('usage', 'tokenUsage', 'tokens'):
            usage = value.get(key)
            if isinstance(usage, dict):
                reports.append((usage, terminal))
        if prefix == 'claude' and isinstance(value.get('modelUsage'), dict) and not any(
                isinstance(value.get(key), dict) and any(v is not None for v in normalize(value[key]).values())
                for key in ('usage', 'tokenUsage', 'tokens')):
            reports.append((model_counts(value['modelUsage']), terminal))
        # Only structured envelopes are examined; generated result text is never treated as telemetry.
        for key in ('payload', 'data', 'message', 'info', 'result', 'step_update'):
            if isinstance(value.get(key), dict):
                visit(value[key], terminal)
    def integer(value):
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    def normalize(usage):
        def first(*names):
            return next((integer(usage[name]) for name in names if integer(usage.get(name)) is not None), None)
        inp = first('input_tokens', 'prompt_tokens', 'inputTokens', 'promptTokens', 'uncachedInputTokens')
        out = first('output_tokens', 'completion_tokens', 'outputTokens', 'completionTokens')
        cached = first(
            'cached_input_tokens', 'cache_hit_tokens', 'cached_tokens',
            'cache_read_input_tokens', 'cachedInputTokens',
            'cacheReadTokens', 'cache_read_tokens', 'prompt_cache_hit_tokens',
        )
        details = usage.get('prompt_tokens_details') or usage.get('input_tokens_details') or {}
        if cached is None and isinstance(details, dict):
            cached = integer(details.get('cached_tokens'))
        total = first('total_tokens', 'totalTokens')
        if prefix == 'claude':
            creation = first('cache_creation_input_tokens', 'cacheCreationInputTokens')
            # Claude's input_tokens excludes both cache categories.
            if inp is not None:
                inp += (cached or 0) + (creation or 0)
        elif prefix == 'dsh':
            creation = first('cacheWriteTokens', 'cache_write_tokens', 'cache_creation_input_tokens')
            extra_cache = (cached or 0) + (creation or 0)
            if inp is not None and extra_cache > 0:
                # DSH 的 inputTokens 仅计未命中缓存输入；当 totalTokens 与之吻合（或缺失）时再计入总输入，避免未来重复计数。
                if total is None or (out is not None and inp + out + extra_cache == total):
                    inp += extra_cache
                elif total is not None and out is None and inp + extra_cache <= total:
                    inp += extra_cache
        elif prefix == 'agy':
            if inp is not None and cached:
                # agy CLI 的 input_tokens 与 total_tokens 均不含 cache_read_tokens；仅在口径未含缓存时补入总输入防重复计数。
                if total is None or (out is not None and inp + out == total):
                    orig_inp = inp
                    inp += cached
                    if total is not None and out is not None and total == orig_inp + out:
                        total = inp + out
        if total is None and inp is not None and out is not None:
            total = inp + out
        return {'input_tokens': inp, 'cached_input_tokens': cached, 'output_tokens': out, 'total_tokens': total}
    for raw in (raw_stdout, raw_stderr):
        try:
            visit(json.loads(raw))
        except (TypeError, ValueError):
            for line in (raw or '').splitlines():
                try:
                    visit(json.loads(line))
                except ValueError:
                    continue
    usable = [(normalize(usage), terminal) for usage, terminal in reports]
    usable = [(usage, terminal) for usage, terminal in usable if any(v is not None for v in usage.values())]
    finals = [usage for usage, terminal in usable if terminal]
    complete_reports = dsh_steps.values() if dsh_steps and not finals else ()
    if claude_results and sorted(claude_results) == list(range(len(claude_results))) and all(claude_results.values()):
        complete_reports = claude_results.values()
    if complete_reports:
        result = {
            key: sum(usage[key] for usage in complete_reports)
            if all(usage is not None and usage.get(key) is not None for usage in complete_reports) else None
            for key in unknown if key != 'usage_source'
        }
        if not any(value is not None for value in result.values()) and finals:
            result = finals[-1]
    elif finals:
        result = finals[-1]
    elif not usable:
        return unknown
    elif prefix in ('codex', 'claude'):
        result = usable[-1][0]
    else:
        result = {key: (sum(usage[key] for usage, _ in usable if usage[key] is not None)
                        if any(usage[key] is not None for usage, _ in usable) else None) for key in unknown if key != 'usage_source'}
    return {**result, 'usage_source': 'cli_reported'} if any(v is not None for v in result.values()) else unknown


def _json_events(lines):
    for line in lines:
        with contextlib.suppress(ValueError, RecursionError):
            event = json.loads(line.lstrip('\ufeff'))
            if isinstance(event, dict):
                yield event


def _provider_id(event):
    keys = ('thread_id', 'session_id', 'sessionId', 'conversation_id')
    if event.get('type') in ('session_meta', 'session'):
        keys += ('id',)
    for node in (event, event.get('init'), event.get('result'), event.get('payload')):
        if isinstance(node, dict):
            for key in keys:
                value = node.get(key)
                if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
                    return value
    return None


def _session_logs(prefix, home, sid, isolated):
    if not (home and (sid or isolated)):
        return []

    def candidates(subdir, pattern):
        return sorted(p for p in (home / subdir).glob(pattern)
                      if not _has_unsafe_ancestor_or_link(p) and p.is_file())

    if prefix == 'dsh':
        pat = f'**/{sid or "*"}/session*.jsonl*'
        for sub in ('headless-sessions', 'sessions'):
            found = candidates(sub, pat)
            if found:
                return found
        return []
    subdir = {'codex': 'sessions', 'claude': 'projects', 'agy': 'antigravity-cli/brain'}[prefix]
    patterns = {'codex': f'**/rollout-*{sid or ""}.jsonl', 'claude': f'**/{sid or "*"}.jsonl',
                'agy': f'{sid}/.system_generated/logs/transcript*.jsonl'}
    return candidates(subdir, patterns[prefix])


def _resume_log_exists(prefix, paths, sid, work_dir):
    for path in paths:
        if path.suffix != '.jsonl' or _has_unsafe_ancestor_or_link(path):
            continue
        try:
            with path.open(encoding='utf-8-sig', errors='replace') as stream:
                header = next(_json_events([stream.readline(64 * 1024)]), {})
        except OSError:
            continue
        if not header:
            continue
        if prefix != 'dsh':
            header_sid = _provider_id(header)
            if header_sid is None or header_sid == sid:
                return True
            continue
        # DSH opens the persisted session for the exact physical cwd.
        cwd = header.get('cwd')
        def normpath(value):
            return ntpath.normcase(ntpath.normpath(value)) if ntpath.splitdrive(work_dir)[0] else posixpath.normpath(value)
        if (header.get('type') == 'session' and _provider_id(header) == sid
                and isinstance(cwd, str) and normpath(cwd) == normpath(work_dir)):
            return True
    return False


_CLEAN_ROOM_RESUME_ERROR = 'clean_room 净室会话强制单次无状态隔离，严禁续接旧会话'


def _resume_blocker(receipt):
    salvage = receipt.get('timeout_salvage')
    sources = (receipt, salvage) if isinstance(salvage, dict) else (receipt,)
    for source in sources:
        if source.get('clean_room') is True or source.get('isolation') == 'clean_room':
            return 'clean_room_ephemeral', _CLEAN_ROOM_RESUME_ERROR
    for source in sources:
        if source.get('resume_blocked_reason') == 'agy_background_turn_in_progress':
            return 'agy_background_turn_in_progress', source.get('resume_warning')
    for source in sources:
        if source.get('resumable') is False:
            return source.get('resume_blocked_reason') or 'marked_not_resumable', source.get('resume_warning')
    return None, None


def _reject_resume(sid, reason, warning=None, *, cold_allowed=False):
    status = 'clean_room_violation' if reason == 'clean_room_ephemeral' else 'session_not_resumable'
    raise HarnessError(
        warning or '原会话无法续接，请核对会话归档、隔离目录及回执',
        status, provider_session_id=sid, resume_blocked_reason=reason,
        resume_preflight_cold_allowed=cold_allowed,
    )


def _session_token_checkpoint(prefix, paths, *, previous=None):
    """Read a cumulative counter only from one unambiguous native log."""
    if prefix not in ('codex', 'claude') or len(paths) != 1 or paths[0].suffix != '.jsonl':
        return None
    path = paths[0]
    try:
        with path.open('rb') as stream:
            current = os.fstat(stream.fileno())
            marker = None
            last = None
            if previous:
                old_path, old_stat, last, marker = previous
                if (old_path != path or not os.path.samestat(old_stat, current) or current.st_size <= old_stat.st_size):
                    return None
                stream.seek(old_stat.st_size - 1)
                if stream.read(1) != b'\n':
                    return None
            changed = False
            for event in _json_events(line.decode('utf-8-sig', errors='replace') for line in stream):
                if prefix == 'codex' and event.get('type') == 'event_msg':
                    payload = event.get('payload')
                    info = payload.get('info') if isinstance(payload, dict) and payload.get('type') == 'token_count' else None
                    if not isinstance(info, dict) or not isinstance(info.get('total_token_usage'), dict):
                        continue
                    current_usage = extract_cli_token_usage(prefix, json.dumps({'usage': info['total_token_usage']}))
                    if previous:
                        # A resumed rollout can restart its counters. Only an
                        # unchanged sample or one that adds the last request
                        # to the old totals proves continuity.
                        increment = extract_cli_token_usage(prefix, json.dumps({'usage': info.get('last_token_usage')}))
                        for key in ('input_tokens', 'output_tokens', 'total_tokens'):
                            old, new = last.get(key), current_usage.get(key)
                            if old is None or new is None or (new != old and new - old != increment.get(key)):
                                return None
                elif prefix == 'claude' and event.get('type') == 'cost-state' and isinstance(event.get('modelUsage'), dict):
                    session_start = event.get('startTime')
                    if previous and (marker is None or marker != session_start):
                        return None
                    marker = session_start
                    current_usage = extract_cli_token_usage(prefix, json.dumps({'modelUsage': event['modelUsage']}))
                else:
                    continue
                last = current_usage
                changed = True
            if not changed or stream.tell() != current.st_size:
                return None
    except OSError:
        return None
    return path, current, last, marker


def _session_usage_delta(before, after):
    if not before or not after:
        return None
    _, _, old_usage, _ = before
    _, _, new_usage, _ = after
    delta = {}
    for key, new in new_usage.items():
        if key == 'usage_source':
            continue
        old = old_usage.get(key)
        if old is not None and new is not None and new < old:
            return None
        delta[key] = new - old if new is not None and old is not None else None
    # Rate-limit events can repeat old counters without any new billable call.
    if not any(value for value in delta.values()):
        return None
    return {**delta, 'usage_source': 'cli_reported'}


def _agy_usage_checkpoint(paths, *, previous=None):
    """Separate new planner calls from the historical steps replayed on resume."""
    path = next((p for p in paths if p.name == 'transcript_full.jsonl'), None)
    path = path or next((p for p in paths if p.name == 'transcript.jsonl'), None)
    if path is None or (previous and path != previous[0]):
        return None
    digest = hashlib.sha256()
    pos = replies = user_steps = 0
    last_step = -1
    totals = [0, 0, 0]
    try:
        with path.open(encoding='utf-8-sig', errors='replace') as stream:
            for event in _json_events(stream):
                kind = event.get('type')
                if kind not in ('USER_INPUT', 'PLANNER_RESPONSE'):
                    continue
                step = event.get('step_index')
                if type(step) is not int or step <= last_step:
                    return None
                last_step = step
                counters = [event.get(key) for key in ('input_tokens', 'cache_read_tokens', 'output_tokens')]
                digest.update(json.dumps([kind, step, event.get('created_at'), counters]).encode('utf-8') + b'\n')
                pos += 1
                if not previous or pos <= previous[1]:
                    if previous and pos == previous[1] and digest.hexdigest() != previous[2]:
                        return None
                    continue
                if kind == 'USER_INPUT':
                    user_steps += 1
                elif user_steps == 1 and all(type(value) is int and value >= 0 for value in counters):
                    totals = [old + new for old, new in zip(totals, counters)]
                    replies += 1
                else:
                    return None
    except OSError:
        return None
    if not previous:
        return (path, pos, digest.hexdigest()) if pos else None
    if user_steps != 1 or not replies:
        return None
    inp, cached, out = totals
    return {'input_tokens': inp + cached, 'cached_input_tokens': cached, 'output_tokens': out,
            'total_tokens': inp + cached + out, 'usage_source': 'cli_reported'}


def _is_resolved_within(candidate, base_dir):
    try:
        return Path(candidate).resolve().is_relative_to(Path(base_dir).resolve())
    except (OSError, RuntimeError, ValueError):
        return False


_SHELL_READ_BOUNDARY = r'''(?:^|[\s'";&|=(])'''
_SHELL_READ_WORD = r'''(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s"'|;&()<>$]+)'''
_SHELL_READ_POS_RE = re.compile(
    _SHELL_READ_BOUNDARY
    + r'''(?:(?:cat|Get-Content)[ \t]+|sed[ \t]+-n[ \t]+(?:"[^"\r\n]+"|'[^'\r\n]+')[ \t]*)'''
    + rf'''(?:<[ \t]*|-(?:LiteralPath|Path)[ \t]+|--[ \t]+)?({_SHELL_READ_WORD})''',
    re.I,
)
_SHELL_READ_ARGS_RE = re.compile(
    _SHELL_READ_BOUNDARY + rf'''(nl|head|tail|rg|grep)((?:[ \t]+{_SHELL_READ_WORD})+)''', re.I,
)
_SHELL_READ_WORD_RE = re.compile(_SHELL_READ_WORD)
_SHELL_SEARCH_PATTERN_OPTIONS = frozenset({'-e', '-f', '--regexp', '--file'})
_SHELL_SEARCH_VALUE_OPTIONS = _SHELL_SEARCH_PATTERN_OPTIONS | {
    '-A', '-B', '-C', '-d', '-D', '-m', '--after-context', '--before-context', '--context',
    '--directories', '--devices', '--max-count', '--color', '--exclude', '--include', '--exclude-dir',
}
_SHELL_READ_VALUE_OPTIONS = {
    'nl': {
        '-b', '-d', '-f', '-h', '-i', '-l', '-n', '-s', '-v', '-w',
        '--body-numbering', '--section-delimiter', '--footer-numbering', '--header-numbering',
        '--line-increment', '--join-blank-lines', '--number-format', '--number-separator',
        '--starting-line-number', '--number-width',
    },
    'head': {'-n', '-c', '--lines', '--bytes'},
    'tail': {'-n', '-c', '-s', '--lines', '--bytes', '--sleep-interval', '--pid'},
    'grep': _SHELL_SEARCH_VALUE_OPTIONS,
    'rg': _SHELL_SEARCH_VALUE_OPTIONS | {
        '-g', '-j', '-r', '-t', '-T', '--glob', '--iglob', '--ignore-file', '--threads',
        '--replace', '--type', '--type-not', '--max-depth',
    },
}
_SHELL_READ_PS_NAMED_RE = re.compile(
    r'''(?:^|[\s'";&|=(])(?:Get-Content|gc|Select-String|sls|type)\b[^;|&()\r\n]*?\s-(?:LiteralPath|Path)\s+(?:"([^"]+)"|'([^']+)'|([^\s"'|;&)$]+))''',
    re.I,
)
_SHELL_READ_DOTNET_OR_PY_RE = re.compile(
    r'''(?:\[(?:System\.)?IO\.File\]::Read(?:AllText|AllLines|AllBytes)|Path\(|open\()\s*(?:"([^"\r\n]+)"|'([^'\r\n]+)')''',
    re.I,
)
_JS_EXEC_CMD_RE = re.compile(
    r'''\b(?:cmd|command)\s*:\s*(?:"((?:\\.|[^"\\])*)"|'((?:\\.|[^'\\])*)')''',
    re.I,
)
_JS_READ_FILE_RE = re.compile(
    r'''\b(?:read_file|view_file|read_text_file)\s*\(\s*\{[^}]*?\b(?:path|file_path|filepath)\s*:\s*(?:"((?:\\.|[^"\\])*)"|'((?:\\.|[^'\\])*)')''',
    re.I | re.S,
)


_JS_SIMPLE_ESCAPES = {'\\': '\\', '"': '"', "'": "'", 'n': '\n', 'r': '\r', 't': '\t'}


def _unescape_js_literal(raw):
    if not isinstance(raw, str) or '\\' not in raw:
        return raw or ''
    return re.sub(r'\\(.)', lambda m: _JS_SIMPLE_ESCAPES.get(m.group(1), m.group(0)), raw)


def _unquote_shell_read_word(word):
    return word[1:-1] if word.startswith(('"', "'")) else word


def _extract_shell_read_paths(command):
    if not isinstance(command, str) or not command:
        return []
    # 兼容 Windows Codex 经 powershell.exe -Command 单引号嵌套转义生成的 '"'path' 形式。
    normalized = command.replace("'\"'", "'")
    paths = [_unquote_shell_read_word(match[1]) for match in _SHELL_READ_POS_RE.finditer(normalized)]
    for pattern in (_SHELL_READ_PS_NAMED_RE, _SHELL_READ_DOTNET_OR_PY_RE):
        for match in pattern.finditer(normalized):
            paths.append(next((g for g in match.groups() if g), ''))
    for match in _SHELL_READ_ARGS_RE.finditer(normalized):
        tool = match[1].lower()
        value_options = _SHELL_READ_VALUE_OPTIONS[tool]
        searching = tool in ('rg', 'grep')
        has_pattern = not searching
        options = True
        words = iter(_SHELL_READ_WORD_RE.findall(match[2]))
        for raw in words:
            if options and raw == '--':
                options = False
            elif options and raw.startswith('-') and raw != '-':
                flag, sep, _ = raw.partition('=')
                if flag in value_options:
                    has_pattern |= searching and flag in _SHELL_SEARCH_PATTERN_OPTIONS
                    if not sep:
                        next(words, None)
                elif searching and raw.startswith(('-e', '-f')):
                    has_pattern = True
            elif has_pattern:
                paths.append(_unquote_shell_read_word(raw))
            else:
                has_pattern = True
    return [p for p in paths if p and not p.startswith(('-', '$')) and '$' not in p]


def _extract_js_exec_read_paths(script):
    """提取 Codex 0.171+ custom_tool_call('exec') JS 编排脚本中通过 tools.exec_command / tools.read_file 读取的路径。"""
    if not isinstance(script, str) or not script:
        return []
    paths = []
    for m in _JS_READ_FILE_RE.finditer(script):
        cand = _unescape_js_literal(m.group(1) or m.group(2) or '')
        if cand:
            paths.append(cand)
    for m in _JS_EXEC_CMD_RE.finditer(script):
        cmd_text = _unescape_js_literal(m.group(1) or m.group(2) or '')
        if cmd_text:
            paths.extend(_extract_shell_read_paths(cmd_text))
    return paths


def _output_block_has_error(block):
    if block.get('is_error') or block.get('isError') or block.get('error') or block.get('status') == 'error':
        return True
    out = block.get('output')
    if isinstance(out, dict):
        meta = out.get('metadata') if isinstance(out.get('metadata'), dict) else out
        ec = meta.get('exit_code')
        if isinstance(ec, int) and ec != 0:
            return True
    elif isinstance(out, list):
        texts = [str(item.get('text') or '') for item in out if isinstance(item, dict)]
        joined = '\n'.join(texts)
        if re.search(r'(?:Script failed|Uncaught|ReferenceError|SyntaxError|TypeError:)', joined):
            return True
        codes = [int(c) for c in re.findall(r'"exit_code"\s*:\s*(-?\d+)', joined)]
        if codes and any(c != 0 for c in codes):
            return True
    elif isinstance(out, str):
        if out.strip().startswith('{'):
            parsed = next(_json_events([out]), None)
            if isinstance(parsed, dict):
                meta = parsed.get('metadata') if isinstance(parsed.get('metadata'), dict) else parsed
                ec = meta.get('exit_code')
                if isinstance(ec, int) and ec != 0:
                    return True
    return False


_STREAM_REASONING_TYPES = frozenset({
    'reasoning', 'agent_reasoning', 'thinking', 'redacted_thinking', 'thinking_delta',
    'reasoning_text', 'summary_text',
})
_STREAM_ASSISTANT_TYPES = frozenset({
    'agent_message', 'agent_response', 'assistant', 'assistant/message', 'planner_response',
    'text', 'text_delta', 'output_text', 'final', 'result',
})
_STREAM_TOOL_TYPES = frozenset({
    'tool', 'tool_call', 'tool_use', 'tool_result', 'tool/result', 'function_call', 'function_call_output',
    'custom_tool_call', 'custom_tool_call_output', 'local_shell_call', 'local_shell_call_output',
    'command_execution', 'exec_command_end', 'mcp_tool_call', 'dynamic_tool_call', 'web_search_call', 'web_search_call_output',
    'input_json_delta',
})


def _stream_event_parts(event):
    if event.get('type') == 'stream_event' and isinstance(event.get('event'), dict):
        event = event['event']
        node = next((event[k] for k in ('delta', 'content_block') if isinstance(event.get(k), dict)), event)
        if node is not event:
            return str(node.get('type') or event.get('type') or '').lower(), node, []
    node = next((event[k] for k in ('item', 'step_update', 'payload', 'data', 'result')
                 if isinstance(event.get(k), dict)), event)
    kind = str(node.get('type') or node.get('step_type') or event.get('type') or event.get('event') or '').lower()
    if isinstance(node.get('message'), dict):
        node = node['message']
    blocks = node.get('content')
    return kind.strip(), node, blocks if isinstance(blocks, list) else []


def _stream_output_channels(kind, node, blocks):
    assistant, reasoning = [], []
    reasoning_fields = ('thinking', 'reasoning', 'reasoning_content')
    text_fields = ('text', 'text_delta', 'message', 'response', 'result', 'content', 'refusal')
    is_reasoning = kind in _STREAM_REASONING_TYPES or str(node.get('type') or '').lower() in _STREAM_REASONING_TYPES
    has_reasoning = is_reasoning or (type(node.get('thinking_tokens')) is int and node['thinking_tokens'] > 0)
    is_assistant = (kind in _STREAM_ASSISTANT_TYPES or node.get('role') == 'assistant'
                    or (not kind and isinstance(node.get('summary'), str) and ('content' in node or 'findings' in node)))
    has_tool = False
    summary = node.get('summary')
    summary_blocks = summary if is_reasoning and isinstance(summary, list) else []
    for block in (node, *blocks, *summary_blocks):
        if not isinstance(block, dict):
            continue
        block_type = str(block.get('type') or (kind if block is node else '')).lower()
        explicit_reasoning = is_reasoning or block_type in _STREAM_REASONING_TYPES
        if explicit_reasoning:
            has_reasoning = True
        fields = (*reasoning_fields, *text_fields, 'summary') if explicit_reasoning else reasoning_fields
        thought = next((block[k] for k in fields if isinstance(block.get(k), str) and block[k].strip()), '')
        if thought:
            reasoning.append(thought)
            has_reasoning = True
        if explicit_reasoning:
            continue
        calls = block.get('tool_calls')
        if isinstance(calls, list) and any(isinstance(call, dict) and (call.get('name') or call.get('id')) for call in calls):
            has_tool = True
        if (block_type in _STREAM_TOOL_TYPES or block.get('role') == 'tool'
                or (block is node and kind in _STREAM_TOOL_TYPES)):
            has_tool = True
            continue
        if is_assistant and (block is node or block_type in ('text', 'output_text', 'refusal')):
            msg = next((block[k] for k in text_fields if isinstance(block.get(k), str) and block[k].strip()), '')
            if msg:
                assistant.append(msg)
            elif block is node and kind in ('final', 'result') and node.get('structured_output'):
                assistant.append(json.dumps(node['structured_output'], ensure_ascii=False))
    return assistant, reasoning, has_reasoning, has_tool


def _stream_thinking_only(events):
    has_reasoning = False
    for event in events:
        kind, node, blocks = _stream_event_parts(event)
        assistant, _, reasoning, has_tool = _stream_output_channels(kind, node, blocks)
        if assistant or has_tool or kind in ('error', 'error_message', 'turn.failed', 'turn_aborted'):
            return False
        has_reasoning |= reasoning
    return has_reasoning


def _bounded_message_tail(messages):
    remaining, tail = 2500, []
    for msg in reversed(messages):
        if not remaining:
            break
        tail.append(msg[-remaining:])
        remaining -= len(tail[-1])
    return tail[::-1]


_STAGING_SEG_CH = r'[^\s/\\:`"\'<>|()\[\]{}*?：,，;；。、！？【】「」『』（）]'
_STAGING_SEG = rf'{_STAGING_SEG_CH}+(?: +{_STAGING_SEG_CH}+)*'
_STAGED_WORKSPACE_PREFIX_RE = re.compile(
    r'(?i)'
    r'(?:file:///(?=[A-Za-z]:|<HOME>|<TEMP>)|file://(?=/))?'
    r'(?:'
    r'(?:(?:\\\\\?\\(?:UNC\\)?|//\?/(?:UNC/)?)(?:[A-Za-z]:[/\\]|[^/\\\s:`"\'<>|()\[\]{}]+[/\\])'
    r'|(?:\\\\|//)[^/\\\s:`"\'<>|()\[\]{}]+[/\\]'
    r'|(?:<HOME>|<TEMP>|[A-Za-z]:)[/\\]'
    r'|/)'
    rf'(?:{_STAGING_SEG}[/\\])*'
    r')?'
    r'(?:<STAGING>|cae-harness-[A-Za-z0-9_-]+)[/\\]workspace[/\\]'
)


def _stage_dir_prefixes(stage_dir):
    if stage_dir is None:
        return []
    sp = Path(stage_dir)
    prefixes = [
        (str(sp).replace('\\', '/').rstrip('/') + '/', os.name == 'nt'),
        (str(sp.resolve()).replace('\\', '/').rstrip('/') + '/', os.name == 'nt'),
    ]
    if _is_posix() and shutil.which('wslpath'):
        try:
            prefixes.append((_wsl_path(sp, windows=True).replace('\\', '/').rstrip('/') + '/', True))
        except HarnessError:
            pass
    return prefixes


def _strip_redacted_or_concrete_staging_prefix(raw_path, stage_dir=None):
    """剥离实际暂存目录前缀及脱敏占位前缀（如 <HOME>/AppData/Local/Temp/<STAGING>/workspace/、`<STAGING>/workspace/`），还原仓库相对路径。"""
    if not isinstance(raw_path, str):
        return raw_path
    norm = raw_path.strip().replace('\\', '/')
    for prefix, ci in _stage_dir_prefixes(stage_dir):
        v = norm.casefold() if ci else norm
        b = prefix.casefold() if ci else prefix
        if v.startswith(b):
            return posixpath.normpath(norm[len(prefix):])
    m = _STAGED_WORKSPACE_PREFIX_RE.match(norm)
    if m:
        stripped = norm[m.end():].lstrip('/')
        return posixpath.normpath(stripped) if stripped else raw_path
    return raw_path


def _rewrite_staged_paths(parsed, stage_dir):
    # Windows 可改变回执中的大小写；使用镜像里保留的原拼写还原 ext4 路径，并同步剥离脱敏或真实暂存前缀。
    original_paths = {}
    neutral_map = {}
    neutral_basename_targets = collections.defaultdict(list)
    stage_path = Path(stage_dir) if stage_dir is not None else None
    if stage_path is not None and stage_path.is_dir():
        for directory, _dirs, files in os.walk(stage_path):
            rel_dir = Path(directory).relative_to(stage_path)
            for name in files:
                relative = (rel_dir / name).as_posix()
                if name.startswith(_STAGED_NEUTRAL_PREFIX) and name.endswith(_STAGED_NEUTRAL_SUFFIX):
                    orig_name = name[len(_STAGED_NEUTRAL_PREFIX):-len(_STAGED_NEUTRAL_SUFFIX)]
                    orig_rel = (rel_dir / orig_name).as_posix()
                    original_paths[relative.casefold()] = orig_rel
                    original_paths[orig_rel.casefold()] = orig_rel
                    neutral_map[relative] = orig_rel
                    neutral_basename_targets[name.casefold()].append((name, orig_rel))
                else:
                    original_paths[relative.casefold()] = relative

    unique_neutral_basenames = {}
    for base_key, entries in neutral_basename_targets.items():
        if len(entries) == 1:
            base_name, orig_rel = entries[0]
            original_paths.setdefault(base_key, orig_rel)
            unique_neutral_basenames[base_name] = orig_rel

    prefixes = _stage_dir_prefixes(stage_path)

    def _clean(raw_path):
        if not isinstance(raw_path, str):
            return raw_path
        norm = raw_path.strip().replace('\\', '/')
        stripped = _strip_redacted_or_concrete_staging_prefix(norm, stage_path)
        if stripped != norm:
            return original_paths.get(stripped.casefold(), stripped)
        return original_paths.get(posixpath.normpath(norm).casefold(), raw_path)

    text_replacements = []
    if neutral_map:
        for staged_rel, orig_rel in sorted(neutral_map.items(), key=lambda kv: -len(kv[0])):
            staged_bs = staged_rel.replace('/', '\\')
            for prefix, _ in prefixes:
                prefix_bs = prefix.replace('/', '\\')
                text_replacements.append((prefix + staged_rel, orig_rel))
                if prefix_bs != prefix or staged_bs != staged_rel:
                    text_replacements.append((prefix_bs + staged_bs, orig_rel))
            text_replacements.append((staged_rel, orig_rel))
            if staged_bs != staged_rel:
                text_replacements.append((staged_bs, orig_rel))
        for base_name, orig_rel in sorted(unique_neutral_basenames.items(), key=lambda kv: -len(kv[0])):
            if base_name not in neutral_map:
                text_replacements.append((base_name, orig_rel))
    seen_prefixes = set()
    for prefix, _ in sorted(prefixes, key=lambda item: -len(item[0])):
        for variant in (prefix, prefix.replace('/', '\\')):
            low_v = variant.casefold()
            if low_v not in seen_prefixes:
                seen_prefixes.add(low_v)
                text_replacements.append((variant, ''))

    def _rewrite_text(val):
        if not isinstance(val, str):
            return val
        for pat_str, repl_str in text_replacements:
            if pat_str:
                val = re.sub(re.escape(pat_str), lambda _, r=repl_str: r, val, flags=re.I)
        val = _STAGED_WORKSPACE_PREFIX_RE.sub('', val)
        return val

    if 'read_files' in parsed:
        parsed['read_files'] = [_clean(item) for item in parsed['read_files']]
    if 'unread_files' in parsed:
        parsed['unread_files'] = [
            {**item, 'file': _clean(item['file']),
             **({'reason': _rewrite_text(item['reason'])} if isinstance(item.get('reason'), str) else {})}
            for item in parsed['unread_files']
        ]
    if isinstance(parsed.get('summary'), str):
        parsed['summary'] = _rewrite_text(parsed['summary'])
    if isinstance(parsed.get('content'), str):
        parsed['content'] = _rewrite_text(parsed['content'])
    if isinstance(parsed.get('evidence'), list):
        parsed['evidence'] = [_rewrite_text(item) for item in parsed['evidence']]
    if isinstance(parsed.get('unverified'), list):
        parsed['unverified'] = [_rewrite_text(item) for item in parsed['unverified']]
    if 'findings' in parsed:
        parsed['findings'] = [
            {
                k: (_clean(v) if k == 'file' else _rewrite_text(v) if isinstance(v, str) else v)
                for k, v in item.items()
            }
            for item in parsed['findings']
        ]
    return parsed


def _build_ref_file_lookup(ref_files):
    """构建本次有效跨工作区参考文件的多别名查找表（映射逻辑路径/镜像路径/相对路径/唯一文件名 -> (规范标识, 磁盘路径)）。"""
    lookup = {}
    name_counts = collections.Counter()
    parsed_entries = []
    fold = os.name == 'nt'
    for item in (ref_files or ()):
        if isinstance(item, dict):
            logical = str(item.get('logical_path') or item.get('path') or '').strip()
            mirror_p = str(item.get('mirror_path') or '').strip()
            mirror_rel = str(item.get('mirror_rel_path') or '').strip()
            mirror_disp = str(item.get('mirror_display') or '').strip()
            name = str(item.get('name') or (Path(logical).name if logical else '')).strip()
        elif isinstance(item, (str, Path)):
            logical = str(item).strip()
            mirror_p = ''
            mirror_rel = ''
            mirror_disp = ''
            name = Path(logical).name if logical else ''
        else:
            continue
        disk_path = None
        for cand_str in (mirror_p, logical):
            if not cand_str:
                continue
            cand_p = Path(cand_str)
            with contextlib.suppress(OSError):
                if os.path.lexists(cand_p) and not _is_link(cand_p) and cand_p.is_file():
                    disk_path = cand_p.resolve()
                    break
        if disk_path is None:
            continue
        canon = (mirror_rel or name or logical).replace('\\', '/')
        while canon.startswith('./'):
            canon = canon[2:]
        if name:
            name_counts[name.casefold() if fold else name] += 1
        parsed_entries.append((canon, disk_path, (mirror_rel, mirror_p, mirror_disp, logical), name))

    def _norm_key(raw_key):
        text = str(raw_key or '').strip().replace('\\', '/')
        while text.startswith('./'):
            text = text[2:]
        return text.casefold() if fold else text

    for canon, disk_path, keys, name in parsed_entries:
        val = (canon, disk_path)
        lookup[_norm_key(canon)] = val
        lookup[_norm_key(str(disk_path))] = val
        for raw_k in keys:
            if raw_k:
                lookup[_norm_key(raw_k)] = val
        if name:
            nk = name.casefold() if fold else name
            if name_counts[nk] == 1 and nk not in lookup:
                lookup[nk] = val
    return lookup


def _lookup_ref_file(raw_path, ref_lookup):
    if not ref_lookup or not isinstance(raw_path, str) or not raw_path.strip():
        return None
    fold = os.name == 'nt'
    norm = raw_path.strip().replace('\\', '/')
    while norm.startswith('./'):
        norm = norm[2:]
    key = norm.casefold() if fold else norm
    hit = ref_lookup.get(key)
    if hit is not None:
        return hit
    with contextlib.suppress(OSError, ValueError):
        p = Path(raw_path.strip())
        if p.is_absolute() and os.path.lexists(p) and not _is_link(p):
            rkey = str(p.resolve()).replace('\\', '/')
            hit = ref_lookup.get(rkey.casefold() if fold else rkey)
            if hit is not None:
                return hit
    return None


def _session_trace(events, root, stage_dir, *, ref_files=None):
    reads, pending, totals = set(), {}, {}
    current = Path(stage_dir or root)
    with contextlib.suppress(OSError, RuntimeError):
        current = current.resolve()
    ref_lookup = _build_ref_file_lookup(ref_files)
    assistant_msgs, reasoning_msgs = collections.deque(maxlen=3), collections.deque(maxlen=3)
    for event in events:
        kind, node, blocks = _stream_event_parts(event)
        assistant, reasoning, _, _ = _stream_output_channels(kind, node, blocks)
        for messages, channel in ((assistant, assistant_msgs), (reasoning, reasoning_msgs)):
            for msg in messages:
                clipped = msg[-2500:]
                if clipped not in channel:
                    channel.append(clipped)
        for block in (node, *blocks):
            if not isinstance(block, dict):
                continue
            tool = block.get('tool_info')
            tool = tool if isinstance(tool, dict) else block
            btype = block.get('type') or ''
            name = str(tool.get('name') or tool.get('tool') or block.get('tool_name') or '').lower()
            raw_args = tool.get('input') if tool.get('input') is not None else (
                tool.get('parameters') if tool.get('parameters') is not None else tool.get('arguments')
            )
            args = raw_args if isinstance(raw_args, dict) else {}
            if isinstance(raw_args, str):
                parsed_args = next(_json_events([raw_args]), None)
                if isinstance(parsed_args, dict):
                    args = parsed_args
            call = next((block[k] for k in ('tool_use_id', 'callId', 'call_id', 'toolCallId', 'id')
                         if isinstance(block.get(k), str)), None)
            paths = []
            if name in ('read', 'read_file', 'view_file', 'read_text_file') and isinstance(args, dict):
                paths = [v for k, v in args.items() if k.lower() in ('path', 'file_path', 'filepath', 'absolutepath')]
                if call and kind != 'tool' and block.get('status') != 'completed':
                    pending[call], paths = paths, []
                elif (block.get('state') != 'DONE' and block.get('status') != 'completed') or tool.get('error'):
                    paths = []
            elif (
                btype in ('custom_tool_call', 'function_call', 'local_shell_call', 'tool_use')
                and name in ('exec', 'exec_command', 'shell', 'shell_command', 'bash', 'run_command', 'js_repl')
            ):
                cmd_paths = []
                if isinstance(args, dict):
                    cmd_val = args.get('cmd') or args.get('command') or args.get('CommandLine')
                    if isinstance(cmd_val, list):
                        cmd_val = ' '.join(str(x) for x in cmd_val)
                    if isinstance(cmd_val, str) and cmd_val:
                        cmd_paths.extend(_extract_shell_read_paths(cmd_val))
                if not cmd_paths and isinstance(raw_args, str) and raw_args:
                    cmd_paths.extend(_extract_js_exec_read_paths(raw_args))
                    if not cmd_paths:
                        cmd_paths.extend(_extract_shell_read_paths(raw_args))
                if cmd_paths and call:
                    pending[call] = cmd_paths
            if (
                btype in ('tool_result', 'function_call_output', 'custom_tool_call_output', 'local_shell_call_output')
                or kind in ('tool_result', 'tool/result', 'custom_tool_call_output', 'local_shell_call_output')
            ):
                paths = pending.pop(call, []) if not _output_block_has_error(block) else []
            if kind in ('command_execution', 'exec_command_end') and node.get('exit_code') == 0:
                paths = [cmd.get('path') for cmd in (node.get('parsed_cmd') or ()) if isinstance(cmd, dict) and cmd.get('type') == 'read']
                paths.extend(_extract_shell_read_paths(node.get('command')))
            for path in paths:
                if isinstance(path, str):
                    cleaned_path = _strip_redacted_or_concrete_staging_prefix(path, stage_dir)
                    rel = _normalize_rel_file(cleaned_path, current)
                    if not ntpath.isabs(rel) and '\0' not in rel and _is_resolved_within(current / rel, current):
                        with contextlib.suppress(OSError):
                            if (current / rel).is_file():
                                reads.add(rel)
                    elif ref_lookup:
                        ref_hit = _lookup_ref_file(path, ref_lookup) or _lookup_ref_file(cleaned_path, ref_lookup)
                        if ref_hit is not None:
                            reads.add(ref_hit[0])
        if kind == 'token_count' and isinstance(node.get('info'), dict):
            totals = node['info'].get('total_token_usage') or totals
    if stage_dir and reads:
        reads = _rewrite_staged_paths({'read_files': sorted(reads)}, stage_dir)['read_files']
    return sorted(reads), _bounded_message_tail(assistant_msgs), _bounded_message_tail(reasoning_msgs), totals


_CITATION_SPAN_RE = re.compile(
    r'\x60([^\x60\r\n]+?)(?:#L|:)(\d+)(?:(?:[-–]L?)(\d+))?\x60'
    r'|\x60([^\x60\r\n]+?)\x60(?:#L|:)(\d+)(?:(?:[-–]L?)(\d+))?'
    r'|([^\s\x60<>()\[\]"\'：,，;；。、！？【】「」『』（）〔〕｜–—]+?)(?:#L|:)(\d+)(?:(?:[-–]L?)(\d+))?'
)

_CITATION_NOISE_CHARS_RE = re.compile(r'[\s｜、，；：！？【】「」『』（）〔〕{}\*\?<>"]')
_CITATION_PURE_EXT_RE = re.compile(r'^(?:\.[A-Za-z0-9_-]+)+$')


def _is_plausible_citation_candidate(candidate, root):
    if not candidate or candidate.startswith('#') or re.match(r'^\w+://', candidate):
        return False
    if candidate.isdigit() or _CITATION_NOISE_CHARS_RE.search(candidate):
        return False
    if candidate.strip('.,;:/\\-_~') == '':
        return False
    with contextlib.suppress(OSError):
        if (root / candidate).is_file():
            return True
    if _CITATION_PURE_EXT_RE.match(candidate) or re.fullmatch(r'[\d/\\._-]+', candidate):
        return False
    if '/' in candidate or '\\' in candidate:
        return True
    if '.' in candidate and not candidate.startswith('.') and not candidate.endswith('.'):
        return True
    return False


def _citation_audit(result, root, reads, inlined, stage_dir=None, *, ref_files=None):
    root = Path(root)
    stage_path = Path(stage_dir) if stage_dir is not None else None
    stage_prefixes = _stage_dir_prefixes(stage_path)
    ref_lookup = _build_ref_file_lookup(ref_files)

    def _strip_body_staging(text):
        if not isinstance(text, str) or not text:
            return ''
        val = text
        for prefix, _ in sorted(stage_prefixes, key=lambda item: -len(item[0])):
            for variant in (prefix, prefix.replace('/', '\\')):
                if variant:
                    val = re.sub(re.escape(variant), '', val, flags=re.I)
        val = _STAGED_WORKSPACE_PREFIX_RE.sub('', val)
        return val

    def _clean_ref_path(raw):
        if not isinstance(raw, str):
            return ''
        stripped = _strip_redacted_or_concrete_staging_prefix(raw, stage_path)
        norm = stripped.replace('\\', '/')
        base = posixpath.basename(norm)
        if base.startswith(_STAGED_NEUTRAL_PREFIX) and base.endswith(_STAGED_NEUTRAL_SUFFIX):
            orig_base = base[len(_STAGED_NEUTRAL_PREFIX):-len(_STAGED_NEUTRAL_SUFFIX)]
            parent = posixpath.dirname(norm)
            norm = posixpath.join(parent, orig_base) if parent and parent != '.' else orig_base
        return norm

    clean_reads = [_clean_ref_path(p) for p in reads]
    clean_inlined = [_clean_ref_path(p) for p in inlined]
    findings = result.get('findings', [])
    refs = {(_clean_ref_path(f['file']), f['line_start'], f['line_end']) for f in findings}
    for body in (result.get('content', ''), *result.get('evidence', []), *(f['evidence'] for f in findings)):
        clean_body = _strip_body_staging(body)
        for match in _CITATION_SPAN_RE.finditer(clean_body):
            g = match.groups()
            quoted = g[0] or g[3]
            bare = g[6]
            pos = match.start()
            if bare and pos >= 2 and clean_body[pos - 1] in '–—' and clean_body[pos - 2].isascii() and clean_body[pos - 2].isalnum():
                continue
            start = g[1] or g[4] or g[7]
            end = g[2] or g[5] or g[8]
            candidate = _clean_ref_path((quoted or bare).strip().lstrip('[').rstrip('.,;:'))
            if _is_plausible_citation_candidate(candidate, root) and (
                quoted or re.search(r'[./\\]|#L', match[0]) or (root / candidate).is_file()
            ):
                refs.add((candidate, int(start), int(end or start)))
    audit = dict(actual_files_read=clean_reads, inlined_files=clean_inlined, missing_files=[], out_of_range_lines=[], unopened_cited_files=[])
    lengths, opened = {}, set(clean_reads) | set(clean_inlined)
    if ref_lookup:
        for item_p in list(opened):
            ref_hit = _lookup_ref_file(item_p, ref_lookup)
            if ref_hit is not None:
                opened.add(ref_hit[0])

    def _resolve_opened_alias(rel_cand):
        if rel_cand in opened:
            return rel_cand
        if ntpath.isabs(rel_cand) or rel_cand.startswith('/'):
            return rel_cand
        norm = rel_cand
        while norm.startswith('./'):
            norm = norm[2:]
        if not norm or '..' in norm.split('/'):
            return rel_cand
        # 模型常以文件名或子路径简写引用已内联/已读文件（如 manuscript.md 对应 src/paper/manuscript.md）
        suffix = '/' + norm
        matches = [o for o in opened if o == norm or o.endswith(suffix)]
        if len(matches) == 1:
            return matches[0]
        if os.name == 'nt':
            low_cand = norm.casefold()
            low_suf = suffix.casefold()
            ci_matches = [o for o in opened if o.casefold() == low_cand or o.casefold().endswith(low_suf)]
            if len(ci_matches) == 1:
                return ci_matches[0]
        return rel_cand

    for path, start, end in sorted(refs):
        cleaned = _clean_ref_path(path)
        rel = _normalize_rel_file(cleaned, root)
        direct_exists = (
            not ntpath.isabs(rel) and not rel.startswith('/')
            and (
                (stage_path is not None and _is_resolved_within(stage_path / rel, stage_path) and (stage_path / rel).is_file())
                or (_is_resolved_within(root / rel, root) and (root / rel).is_file())
            )
        )
        if not direct_exists:
            aliased = _resolve_opened_alias(rel)
            if aliased != rel:
                rel = aliased
                direct_exists = (
                    not ntpath.isabs(rel) and not rel.startswith('/')
                    and (
                        (stage_path is not None and _is_resolved_within(stage_path / rel, stage_path) and (stage_path / rel).is_file())
                        or (_is_resolved_within(root / rel, root) and (root / rel).is_file())
                    )
                )
        ref_hit = None
        if not direct_exists and ref_lookup:
            ref_hit = (
                _lookup_ref_file(cleaned, ref_lookup)
                or _lookup_ref_file(rel, ref_lookup)
            )
            if ref_hit is not None:
                rel = ref_hit[0]
        if ref_hit is not None:
            ref_disk_path = ref_hit[1]
            if rel not in lengths:
                lengths[rel] = None
                if os.path.lexists(ref_disk_path) and not _is_link(ref_disk_path) and ref_disk_path.is_file():
                    with contextlib.suppress(OSError):
                        with ref_disk_path.open(encoding='utf-8-sig', errors='replace') as stream:
                            lengths[rel] = sum(1 for _ in stream)
        else:
            base_dir = stage_path if stage_path and (stage_path / rel).is_file() else root
            file = base_dir / rel
            if rel not in lengths:
                lengths[rel] = None
                if not ntpath.isabs(rel) and not rel.startswith('/') and _is_resolved_within(file, base_dir) and file.is_file():
                    with contextlib.suppress(OSError):
                        with file.open(encoding='utf-8-sig', errors='replace') as stream:
                            lengths[rel] = sum(1 for _ in stream)
        count = lengths[rel]
        if count is None:
            audit['missing_files'].append(rel)
        elif not 1 <= start <= end <= count:
            audit['out_of_range_lines'].append({'file': rel, 'line_start': start, 'line_end': end, 'line_count': count})
        if rel not in opened:
            audit['unopened_cited_files'].append(rel)
    for name in ('missing_files', 'unopened_cited_files'):
        audit[name] = sorted(set(audit[name]))
    return audit


def _validate_relay_file_coverage(result, target_dir, verified_files, planned_files):
    """核对继任审查的覆盖声明，只使用前序回合实际交给继任的证据。"""
    root = Path(target_dir).absolute()

    def file_key(path):
        # 相对名与本机绝对名按路径比较，避免访问回执自行声明的目录。
        return root / path.strip().replace('\\', '/')

    verified = {file_key(p) for p in verified_files}
    planned = {file_key(p) for p in planned_files}
    read = {file_key(p) for p in result['read_files']}
    unread = {file_key(item['file']) for item in result['unread_files']}
    cited = {file_key(item['file']) for item in result['findings']}
    if read - verified or planned - read - unread or read & unread or cited - read:
        raise OutputParseError('继任回执的已读、未读或引用文件与前序读取证据不一致')


def _normalize_isolation(raw_isolation='', *, clean_room=False):
    raw = str(raw_isolation or '').strip().lower()
    if raw and raw not in ISOLATION_CHOICES:
        raise HarnessError(f'不支持的隔离模式: {raw!r}（可选：{", ".join(ISOLATION_CHOICES)}）')
    if clean_room:
        if raw and raw != 'clean_room':
            raise HarnessError(f'--clean-room 与 --isolation {raw} 冲突，请仅指定其一')
        return 'clean_room'
    return raw


def _effective_isolation(prefix, raw_isolation='', *, clean_room=False):
    norm = _normalize_isolation(raw_isolation, clean_room=clean_room)
    if norm:
        return norm, True
    return ('no_skills' if prefix == 'agy' else 'full'), False


def _validate_isolation(prefix, mode, readonly):
    if mode == 'clean_room':
        if not readonly:
            raise HarnessError('--clean-room 仅支持只读任务，写入任务必须保留安全钩子或原生文件沙箱',
                               'clean_room_violation')
        if prefix == 'agy':
            raise HarnessError('agy 后端不支持剥离全局插件目录，--clean-room 请选用 codex、claude 或 dsh',
                               'clean_room_violation')
    elif mode == 'hooks_only':
        if prefix == 'agy':
            raise HarnessError('agy 后端不支持仅保留钩子并剥离全局规则/技能的 hooks_only 模式，请选用 codex 或 claude')
        if prefix == 'dsh':
            raise HarnessError('dsh 当前无原生生命周期硬钩子（no_lifecycle_hooks，仅原生文件沙箱），不支持 hooks_only 隔离，请选用 no_skills、clean_room 或改用 codex/claude')


def _check_writable_transport(target, info, readonly):
    if not readonly and info.get('windows_interop') and _wsl_path(target).startswith('\\\\'):
        raise HarnessError(f'WSL 纯 Linux 文件系统路径无法在 Windows {Path(info["binary"]).name} 沙箱内直接写入',
                           'wsl_interop_write_unsupported')


def _check_readonly_inline_transport(prefix, info, readonly, inline_readonly, *, is_resume=False):
    if prefix == 'codex' and readonly and not is_resume and inline_readonly is False and _is_appcontainer_or_interop_codex(info):
        raise HarnessError(
            'Windows AppContainer 或 WSL 跨子系统 codex.exe 在 -s read-only 沙箱下会拦截子进程读盘（blocked by policy），'
            '禁止传入 --no-inline-readonly；请开启默认内联只读，超长输入请分片或改用支持直接读盘的本地引擎',
            'inline_readonly_required',
        )


_AGY_NON_PROGRESS_EVENTS = frozenset({
    'init', 'user_input', 'system_message', 'system', 'notice', 'heartbeat', 'ping',
})

_REF_INPUTS_DIRNAME = '.cae_ref_inputs'
_REF_INLINE_MAX_BYTES = 128 * 1024
_REF_STAGE_MAX_BYTES = 32 * 1024 * 1024
_REF_SECRET_NAME_RE = re.compile(r'(?i)^(?:\.env(?:\..*)?|auth\.json|\.credentials(?:\..*)?|.*\.pem|.*\.key|.*private[_-]?key.*)$')
_WIN_FORBIDDEN_NAME_RE = re.compile(r'[<>:"|?*\x00-\x1f]')
_WIN_RESERVED_NAME_RE = re.compile(r'^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$', re.I)
_PROMPT_ABS_PATH_RE = re.compile(
    r'(?<![A-Za-z0-9_:/\\])'
    r'(?:'
    r'([A-Za-z]:[/\\][^\s`"\'<>|()\[\]{}：,，;；。、！？【】「」『』（）]{3,260})'
    r'|(/(?:home|Users|mnt/[a-z]|tmp|var/tmp|root|opt)/[^\s`"\'<>|()\[\]{}：,，;；。、！？【】「」『』（）]{2,260})'
    r')'
)
_PROMPT_TEMP_COMPONENT_RE = re.compile(r'(?:[^/]*\.X{6,}|cae-harness-[^/]+|cae_(?:[^/]*_)?verify[^/]*)', re.I)
_PROMPT_WINDOWS_TEMP_RE = re.compile(r'^(?:[a-z]:|/mnt/[a-z])/.*?/appdata/local/temp/|^[a-z]:/windows/temp/')


def _has_unsafe_ancestor_or_link(path):
    abs_p = Path(os.path.abspath(str(path)))
    return any(_is_link(part) for part in (*reversed(abs_p.parents), abs_p))


def validate_reference_files(ref_files, *, target_dir=None, unredact=False):
    """校验跨工作区只读参考文件：存在性、普通文件、拒绝符号链接/重解析点与敏感凭据文件。"""
    if not ref_files:
        return []
    if isinstance(ref_files, (str, Path, dict)):
        raw_items = [ref_files]
    elif isinstance(ref_files, (list, tuple)):
        raw_items = list(ref_files)
    else:
        raise HarnessError(f'ref_files 必须为文件路径列表: {ref_files!r}', 'invalid_ref_file')
    base_dir = Path(target_dir).expanduser().resolve() if target_dir is not None else Path.cwd().resolve()
    if base_dir.is_file():
        base_dir = base_dir.parent
    validated = []
    seen = set()
    for raw in raw_items:
        if isinstance(raw, dict):
            raw = raw.get('logical_path') or raw.get('path') or raw.get('raw')
        if not isinstance(raw, (str, Path)):
            raise HarnessError(f'ref_files 元素必须为路径字符串: {raw!r}', 'invalid_ref_file')
        text = str(raw).strip()
        if not text:
            continue
        if '\0' in text:
            raise HarnessError(f'ref_files 路径含非法空字符: {text!r}', 'invalid_ref_file')
        if unredact:
            text = text.replace('<HOME>', str(Path.home())).replace('<TEMP>', tempfile.gettempdir())
        norm_text = text
        if _is_posix() and re.match(r'^[A-Za-z]:[/\\]', text) and shutil.which('wslpath'):
            try:
                norm_text = _wsl_path(text, windows=False)
            except HarnessError:
                pass
        cand = Path(norm_text).expanduser()
        if not cand.is_absolute():
            cand = base_dir / cand
        abs_cand = Path(os.path.abspath(str(cand)))
        if _has_unsafe_ancestor_or_link(abs_cand):
            raise HarnessError(f'只读参考文件或其父目录不可为符号链接或重解析点: {text}', 'invalid_ref_file')
        if not os.path.lexists(abs_cand):
            raise HarnessError(f'只读参考文件不存在: {text}', 'invalid_ref_file')
        try:
            resolved = abs_cand.resolve(strict=True)
            st = resolved.lstat()
        except OSError as exc:
            raise HarnessError(f'无法访问只读参考文件 {text}: {exc}', 'invalid_ref_file') from exc
        if _is_link(resolved, st=st) or not stat.S_ISREG(st.st_mode):
            raise HarnessError(f'只读参考文件必须为普通文件且不可为链接: {text}', 'invalid_ref_file')
        if _REF_SECRET_NAME_RE.match(resolved.name):
            raise HarnessError(f'拒绝引入敏感凭据或私钥文件作为只读参考文件: {resolved.name}', 'invalid_ref_file')
        dedup_key = str(resolved).casefold() if os.name == 'nt' else str(resolved)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        try:
            with resolved.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        except OSError as exc:
            raise HarnessError(f'无法读取只读参考文件 {text}: {exc}', 'invalid_ref_file') from exc
        validated.append({
            'raw': text,
            'path': resolved,
            'logical_path': str(resolved),
            'name': resolved.name,
            'bytes': int(st.st_size),
            'sha256': digest,
        })
    return validated


def _safe_ref_filename(name, idx, digest, used_names, *, neutralize_instructions=False):
    cleaned = _WIN_FORBIDDEN_NAME_RE.sub('_', str(name or 'ref.txt')).strip(' .') or f'ref_{idx}.txt'
    if _WIN_RESERVED_NAME_RE.match(cleaned):
        cleaned = f'ref_{cleaned}'
    if neutralize_instructions and cleaned.upper() in _AGENT_INSTRUCTION_FILENAMES:
        cleaned = f'{idx:02d}_{digest[:8]}_reference.txt'
    key = cleaned.casefold()
    if key not in used_names:
        used_names.add(key)
        return cleaned
    candidate = f'{idx:02d}_{digest[:8]}_{cleaned}'
    used_names.add(candidate.casefold())
    return candidate


def stage_reference_files(
    ref_files,
    stage_root,
    *,
    target_dir=None,
    inline_cap_bytes=None,
    mirror_to_dir=True,
    subdir='',
    prefix='',
    dirname=_REF_INPUTS_DIRNAME,
    external_mirror=False,
    translate=None,
    neutralize_instructions=False,
):
    """校验并将跨工作区只读参考文件安全内联或镜像至独占临时/暂存只读目录（严禁污染真实业务仓）。"""
    records = validate_reference_files(ref_files, target_dir=target_dir)
    if not records:
        return {
            'staged_dir': None,
            'outer_dir': None,
            'created_outer': False,
            'created_staged': False,
            'created_files': [],
            'external_mirror': bool(external_mirror),
            'files': [],
            'inlined_files': [],
            'mirrored_files': [],
            'prompt_section': '',
            'total_bytes': 0,
        }
    total_bytes = sum(r['bytes'] for r in records)
    if total_bytes > _REF_STAGE_MAX_BYTES:
        limit_mib = max(1, _REF_STAGE_MAX_BYTES // (1024 * 1024))
        raise HarnessError(f'只读参考文件总体积超出 {limit_mib} MiB 上限，请精简 --ref-files 清单', 'invalid_ref_file')
    eff_inline_cap = (
        int(inline_cap_bytes)
        if isinstance(inline_cap_bytes, int) and inline_cap_bytes >= 0
        else min(_inline_readonly_cap_bytes(prefix) // 2, _REF_INLINE_MAX_BYTES)
    )
    path_fmt = translate or str
    dir_token = str(dirname or _REF_INPUTS_DIRNAME).strip('/\\') or _REF_INPUTS_DIRNAME
    outer_dir = None
    staged_dir = None
    created_outer = False
    created_staged = False
    created_files = []
    try:
        if mirror_to_dir and stage_root is not None:
            root_p = Path(stage_root)
            if root_p.is_file():
                root_p = root_p.parent
            if _has_unsafe_ancestor_or_link(root_p):
                raise HarnessError(f'拒绝在符号链接目录下创建参考文件镜像: {root_p}', 'invalid_ref_file')
            outer_dir = root_p / dir_token
            if os.path.lexists(outer_dir) and _is_link(outer_dir):
                raise HarnessError(f'拒绝使用符号链接作为参考文件镜像目录: {outer_dir}', 'invalid_ref_file')
            created_outer = not outer_dir.exists()
            staged_dir = (outer_dir / _safe_state_id(subdir)) if subdir else outer_dir
            if os.path.lexists(staged_dir) and _is_link(staged_dir):
                raise HarnessError(f'拒绝使用符号链接作为参考文件镜像目录: {staged_dir}', 'invalid_ref_file')
            created_staged = not staged_dir.exists()
            staged_dir.mkdir(parents=True, exist_ok=True)
            staged_resolved = staged_dir.resolve()
        else:
            staged_resolved = None
        used_names = set()
        staged_entries = []
        inlined_files = []
        mirrored_files = []
        inlined_blocks = []
        used_inline_bytes = 0
        for idx, rec in enumerate(records, 1):
            fname = _safe_ref_filename(
                rec['name'], idx, rec['sha256'], used_names,
                neutralize_instructions=neutralize_instructions,
            )
            mirror_rel = (
                posixpath.join(dir_token, subdir, fname) if subdir
                else posixpath.join(dir_token, fname)
            )
            mirrored_path = None
            if staged_dir is not None and staged_resolved is not None:
                dst = staged_dir / fname
                if os.path.lexists(dst) and _is_link(dst):
                    raise HarnessError(f'拒绝向符号链接路径写入只读参考镜像: {dst}', 'invalid_ref_file')
                if os.path.lexists(dst):
                    raise HarnessError(f'只读参考镜像目标已存在冲突: {dst}', 'invalid_ref_file')
                if not Path(os.path.abspath(str(dst))).resolve().is_relative_to(staged_resolved):
                    raise HarnessError(f'只读参考镜像目标越界: {dst}', 'invalid_ref_file')
                shutil.copy2(rec['path'], dst)
                created_files.append(dst)
                with contextlib.suppress(OSError):
                    os.chmod(dst, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
                mirrored_path = dst
                mirrored_files.append(path_fmt(dst) if external_mirror else mirror_rel)
            is_inlined = False
            if eff_inline_cap > 0 and rec['bytes'] <= eff_inline_cap:
                try:
                    raw_bytes = rec['path'].read_bytes()
                    if b'\x00' not in raw_bytes:
                        text = raw_bytes.decode('utf-8-sig')
                        numbered = '\n'.join(f'{ln}: {line}' for ln, line in enumerate(text.splitlines(), 1))
                        block = f'=== REF_FILE: {mirror_rel} (source: {rec["name"]}, sha256: {rec["sha256"][:12]}) ===\n{numbered}\n\n'
                        bsize = len(block.encode('utf-8'))
                        if used_inline_bytes + bsize <= eff_inline_cap:
                            inlined_blocks.append(block)
                            used_inline_bytes += bsize
                            inlined_files.append(mirror_rel)
                            is_inlined = True
                except (OSError, UnicodeDecodeError):
                    pass
            entry_display = (
                path_fmt(mirrored_path)
                if (external_mirror and mirrored_path is not None)
                else (mirror_rel if mirrored_path is not None else rec['name'])
            )
            staged_entries.append({
                'logical_path': rec['logical_path'],
                'name': rec['name'],
                'mirror_rel_path': mirror_rel if mirrored_path is not None else rec['name'],
                'mirror_path': str(mirrored_path) if mirrored_path is not None else None,
                'mirror_display': entry_display,
                'bytes': rec['bytes'],
                'sha256': rec['sha256'],
                'inlined': is_inlined,
                'mirrored': mirrored_path is not None,
            })
    except Exception:
        cleanup_staged_reference_files({
            'staged_dir': staged_dir,
            'outer_dir': outer_dir,
            'created_staged': created_staged,
            'created_outer': created_outer,
            'created_files': [str(p) for p in created_files],
        })
        raise
    lines = ['\n\n[跨工作区只读参考文件说明] 以下工作区外只读参考文件已安全校验并引入（严禁修改，仅作只读参考）：']
    for item in staged_entries:
        mode_tag = '已内联且镜像' if (item['inlined'] and item['mirrored']) else ('已内联' if item['inlined'] else '已只读镜像')
        lines.append(
            f"- `{item['mirror_display']}`（原文件名 `{item['name']}`，{item['bytes']} B，sha256 `{item['sha256'][:12]}`，{mode_tag}）"
        )
    mirror_hint = (
        f'独占临时只读目录 `{path_fmt(staged_dir)}` 下只读查看'
        if (external_mirror and staged_dir is not None)
        else f'工作区相对路径 `{dir_token}/...` 下只读查看'
    )
    if inlined_blocks:
        lines.append(f'\n以下已内联参考文件附带精确行号，请优先直接基于内联原文引用；未内联镜像文件可在{mirror_hint}：\n')
        lines.append(''.join(inlined_blocks).rstrip())
    elif mirrored_files:
        lines.append(f'上述参考文件已只读镜像至{mirror_hint}。')
    return {
        'staged_dir': staged_dir,
        'outer_dir': outer_dir,
        'created_outer': created_outer,
        'created_staged': created_staged,
        'created_files': [str(p) for p in created_files],
        'external_mirror': bool(external_mirror),
        'files': staged_entries,
        'inlined_files': inlined_files,
        'mirrored_files': mirrored_files,
        'prompt_section': '\n'.join(lines),
        'total_bytes': total_bytes,
    }


def cleanup_staged_reference_files(staged_info):
    """仅精确清理本次 stage_reference_files 实际创建的镜像文件与空目录，绝不误删已有目录中的非本次文件。"""
    if not isinstance(staged_info, dict):
        return
    raw_staged = staged_info.get('staged_dir')
    raw_outer = staged_info.get('outer_dir')
    staged_dir = Path(raw_staged) if raw_staged is not None else None
    outer_dir = Path(raw_outer) if raw_outer is not None else None
    staged_resolved = None
    if staged_dir is not None and os.path.lexists(staged_dir) and not _is_link(staged_dir) and staged_dir.is_dir():
        with contextlib.suppress(OSError):
            staged_resolved = staged_dir.resolve()
    raw_created = staged_info.get('created_files')
    if isinstance(raw_created, (list, tuple)):
        file_targets = [Path(p) for p in raw_created if p]
    else:
        file_targets = [
            Path(entry['mirror_path'])
            for entry in (staged_info.get('files') or ())
            if isinstance(entry, dict) and entry.get('mirrored') and entry.get('mirror_path')
        ]
    for fp in file_targets:
        if not os.path.lexists(fp) or _is_link(fp) or not fp.is_file():
            continue
        if staged_resolved is not None:
            try:
                if not fp.resolve().is_relative_to(staged_resolved):
                    continue
            except OSError:
                continue
        with contextlib.suppress(OSError):
            os.chmod(fp, stat.S_IWRITE | stat.S_IREAD)
        with contextlib.suppress(OSError):
            fp.unlink()
    if (
        staged_dir is not None
        and staged_info.get('created_staged', False) is True
        and os.path.lexists(staged_dir)
        and not _is_link(staged_dir)
        and staged_dir.is_dir()
    ):
        with contextlib.suppress(OSError):
            os.chmod(staged_dir, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
        with contextlib.suppress(OSError):
            staged_dir.rmdir()
    if (
        outer_dir is not None
        and outer_dir != staged_dir
        and staged_info.get('created_outer', False) is True
        and os.path.lexists(outer_dir)
        and not _is_link(outer_dir)
        and outer_dir.is_dir()
    ):
        with contextlib.suppress(OSError):
            outer_dir.rmdir()


def _detect_undeclared_cross_workspace_paths(prompt, target_dir, ref_files=None, *, interop=False):
    """检测提示词中明显的未声明跨工作区绝对路径（如 brain/scratch 路径或 Win interop 下的 WSL /home 路径）。"""
    if not isinstance(prompt, str) or not prompt:
        return [], []
    root = Path(target_dir).expanduser().resolve() if target_dir is not None else None
    if root is not None and root.is_file():
        root = root.parent
    declared = set()
    for item in (ref_files or ()):
        raw = str(item.get('logical_path') if isinstance(item, dict) else item).strip().replace('\\', '/')
        if raw:
            norm_decl = posixpath.normpath(raw)
            declared.add(norm_decl.casefold() if (os.name == 'nt' or interop) else norm_decl)
    scrubbed = re.sub(r'https?://\S+|file://\S+', ' ', prompt)
    temp_roots = ['/tmp/', '/var/tmp/']
    for key in ('TEMP', 'TMP'):
        temp = os.environ.get(key, '').replace('\\', '/')
        if temp and ntpath.isabs(temp) and temp.rstrip('/'):
            temp_roots.append(posixpath.normpath(temp).lower().rstrip('/') + '/')
    undeclared = []
    seen = set()
    has_wsl_home_in_interop = False
    for match in _PROMPT_ABS_PATH_RE.finditer(scrubbed):
        cand = (match.group(1) or match.group(2) or '').rstrip('.,;:!?')
        if not cand or '<' in cand or '>' in cand or scrubbed[max(0, match.start() - 6):match.start()].lower() == '<temp>':
            continue
        norm = cand.replace('\\', '/')
        low = norm.lower()
        checked = posixpath.normpath(low)
        tail = next((checked[len(base):] for base in temp_roots if checked.startswith(base)), '')
        if not tail and (win_temp := _PROMPT_WINDOWS_TEMP_RE.match(checked)):
            tail = checked[win_temp.end():]
        if tail and any(_PROMPT_TEMP_COMPONENT_RE.fullmatch(part) for part in tail.split('/')):
            continue
        # 仅关注明显的跨工作区文档/草稿/外部文件绝对路径，避免误报普通路径片段
        looks_file_or_ext = bool(
            re.search(r'/(?:brain|scratch|appdata|\.gemini|\.codex|\.claude|\.dsh)/', low)
            or re.search(r'\.[a-z0-9]{1,8}$', low)
        )
        if not looks_file_or_ext:
            continue
        norm_cand = posixpath.normpath(norm)
        key = norm_cand.casefold() if (os.name == 'nt' or interop) else norm_cand
        if key in declared:
            continue
        if root is not None:
            try:
                p_obj = Path(cand)
                if p_obj.is_absolute() and p_obj.resolve().is_relative_to(root):
                    continue
            except (OSError, RuntimeError, ValueError):
                pass
            root_norm = str(root).replace('\\', '/').rstrip('/') + '/'
            if (norm.casefold().startswith(root_norm.casefold()) if (os.name == 'nt' or interop) else norm.startswith(root_norm)):
                continue
        if key not in seen:
            seen.add(key)
            undeclared.append(cand)
            if interop and norm.startswith(('/home/', '/root/', '/tmp/', '/var/tmp/')):
                has_wsl_home_in_interop = True
    hints = []
    if undeclared:
        sample = ', '.join(undeclared[:5]) + (f' 等 {len(undeclared)} 处' if len(undeclared) > 5 else '')
        hint = f'检测到提示词引用了未通过 --ref-files 声明的工作区外绝对路径（{sample}）；建议经 --ref-files 通道安全传入，防止只读沙箱或跨侧无法访问。'
        if has_wsl_home_in_interop:
            hint += ' 当前为 Windows 跨侧互操作（windows_interop），Windows 子进程无法直接读取 WSL Linux 绝对路径（如 <WSL_HOME>/...），请务必改由 --ref-files 镜像引入。'
        hints.append(hint)
    return undeclared, hints


def _turn_made_model_progress(prefix, raw_out, events, raw_file_text=''):
    """判断本回合是否实际进入模型推理或工具阶段（对 agy 解包 step_update 与 result，避免被累计 usage 误导）。"""
    if prefix != 'agy':
        return True
    if (raw_file_text or '').strip():
        return True
    saw_structured_agy = False
    for ev in events or ():
        if not isinstance(ev, dict):
            continue
        ev_name = str(ev.get('event') or ev.get('type') or '').strip().lower()
        if not ev_name:
            continue
        if ev_name == 'step_update':
            saw_structured_agy = True
            su = ev.get('step_update')
            if isinstance(su, dict):
                step_type = str(su.get('step_type') or '').strip().lower()
                if step_type and step_type not in _AGY_NON_PROGRESS_EVENTS:
                    return True
            continue
        if ev_name == 'result':
            saw_structured_agy = True
            res = ev.get('result')
            if isinstance(res, dict):
                if str(res.get('response') or '').strip() or res.get('structured_output') is not None:
                    return True
                finished_reason = str(res.get('finished_reason') or '').strip().lower()
                if finished_reason and finished_reason not in ('print_timeout', 'timeout', 'error', 'cancelled', 'canceled'):
                    return True
            continue
        if ev_name not in _AGY_NON_PROGRESS_EVENTS:
            return True
    if not saw_structured_agy:
        usage = extract_cli_token_usage(prefix, raw_out, '')
        if usage.get('usage_source') != 'unreported_by_cli' and (usage.get('total_tokens') or 0) > 0:
            return True
    return False


def _codex_home_has_mcp_servers(effective_home):
    """保守检查隔离 CODEX_HOME 的 config.toml 是否配置了外部 MCP 服务（存在或无法解析时返回 True）。"""
    if not effective_home:
        return False
    cfg_path = Path(effective_home) / 'config.toml'
    if not os.path.lexists(cfg_path):
        return False
    if _is_link(cfg_path) or not cfg_path.is_file():
        return True
    try:
        doc = tomllib.loads(cfg_path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, tomllib.TOMLDecodeError):
        return True
    if not isinstance(doc, dict):
        return True
    return bool(doc.get('mcp_servers'))


def _is_os_readonly_enforced(prefix, readonly, iso_mode, effective_home):
    """仅当确认处于无外部可写 MCP 的只读隔离沙箱（非 iso_mode='full'）时返回 True。"""
    if not readonly:
        return False
    if prefix == 'codex':
        if iso_mode == 'clean_room':
            return True
        if iso_mode == 'no_skills':
            return not _codex_home_has_mcp_servers(effective_home)
        return False
    if prefix == 'claude':
        # Claude clean_room 使用 --bare --permission-mode dontAsk --tools Read,Grep,Glob --permission-prompts none
        return iso_mode == 'clean_room'
    return False


_TERMINAL_ERROR_EVENT_TYPES = frozenset({
    'turn.failed', 'turn_failed', 'error', 'error_message',
    'turn_aborted', 'cancelled', 'canceled', 'session.error', 'stream_error',
    'response.failed', 'response.incomplete', 'response.cancelled', 'run.failed', 'run.cancelled',
})

_TERMINAL_ERROR_FINISH_REASONS = frozenset({
    'error', 'failed', 'cancelled', 'canceled', 'interrupted', 'print_timeout',
})

_TERMINAL_ERROR_SUBTYPES = frozenset({
    'error', 'error_during_execution', 'error_max_turns', 'cancelled', 'canceled',
})

_TERMINAL_ERROR_STATUSES = frozenset({
    'failed', 'error', 'cancelled', 'canceled', 'interrupted', 'timeout',
    'partial', 'incomplete', 'invalid', 'blocked',
})


def _call_run_process(command, cwd, input_text=None, timeout_sec=600, *, env=None, shell=False,
                      native_pid_file=None, check=True, on_line=None, stall_timeout_sec=None, on_pid=None,
                      progress_lease_sec=None, max_wall_cap_sec=None, lease_stats=None):
    """兼容旧单测对 run_process 的固定签名 mock，同时向真实 run_process 透传旁路事件与停滞看门狗参数。"""
    kwargs = {'env': env, 'native_pid_file': native_pid_file}
    if shell:
        kwargs['shell'] = shell
    if check is not True:
        kwargs['check'] = check
    if any(x is not None for x in (on_line, stall_timeout_sec, on_pid, progress_lease_sec, max_wall_cap_sec, lease_stats)):
        import inspect
        target_fn = _facade.resolve('run_process', run_process)
        sig_target = target_fn
        se = getattr(target_fn, 'side_effect', None)
        if callable(se) and not isinstance(se, type):
            sig_target = se
        try:
            sig = inspect.signature(sig_target)
            params = sig.parameters
            has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        except (TypeError, ValueError):
            params, has_varkw = {}, True
        for k_opt, v_opt in (
            ('on_line', on_line),
            ('stall_timeout_sec', stall_timeout_sec),
            ('on_pid', on_pid),
            ('progress_lease_sec', progress_lease_sec),
            ('max_wall_cap_sec', max_wall_cap_sec),
            ('lease_stats', lease_stats),
        ):
            if v_opt is not None and (has_varkw or k_opt in params):
                kwargs[k_opt] = v_opt
    return run_process(command, cwd, input_text, timeout_sec, **kwargs)


def invoke_engine(spec, target_dir, prompt, backends, schema, readonly=True, timeout_sec=600,
                  agent='readonly-collaborator', stage_files=None, effort=None, retry_quota=False,
                  *, profile=None, batch=None, receipt=None, clean_room=False, isolation='', inline_readonly=None,
                  ephemeral=False, plan_dir=None, resume=None, write_scope=(), file_line_ranges=None, caller=None,
                  ref_files=None, extra_env=None, logical_target_dir=None, soft_timeout_wrapup=None,
                  observer=None, stream_id='S1', stall_timeout_sec=None, round_num=1,
                  gate_resume=False, gate_references=None, block_contract=None, max_wall_cap_sec=None):
    wall_start = time.monotonic()
    wall_deadline = wall_start + timeout_sec
    prefix, _ = _engine_parts(spec)
    iso_mode, _ = _effective_isolation(prefix, isolation, clean_room=clean_room)
    clean_room = iso_mode == 'clean_room'
    if resume is not None:
        resume_dict = resume if isinstance(resume, dict) else {}
        if clean_room or _resume_blocker(resume_dict)[0] == 'clean_room_ephemeral':
            raise HarnessError(_CLEAN_ROOM_RESUME_ERROR, 'clean_room_violation',
                               provider_session_id=resume_dict.get('provider_session_id'))
    hd = _headless_tunables()
    driver = get_driver(prefix)
    _enforce_human_locks(spec, writable=not readonly, round_number=round_num)
    if resume is not None:
        if not isinstance(resume, dict) or not resume.get('provider_session_id'):
            _reject_resume(None, 'missing_provider_session_id')
        blocked, warning = _resume_blocker(resume)
        if blocked:
            _reject_resume(resume.get('provider_session_id'), blocked, warning)
    external_persist = not clean_room and (bool(resume) or (not ephemeral and hd.get('persist_sessions_by_default', True)))
    in_call_wrapup_persist = external_persist or (clean_room and readonly and prefix in ('codex', 'claude', 'dsh'))
    # agy --print-timeout 超时时后台回合仍在执行（with turn in progress），同会话 wrapup 必然跳过或阻塞；
    # 带 write_scope 的可写编码流在 85% 强杀切只读 wrapup 会直接腰斩编辑并可能引发 Windows 文件锁；
    # 因此上述场景均把完整 timeout_sec 交给主回合（底层无 write_scope 调用保留兼容默认值）。
    allow_soft = bool(soft_timeout_wrapup) if soft_timeout_wrapup is not None else (readonly or not write_scope)
    soft = allow_soft and in_call_wrapup_persist and timeout_sec >= 120 and prefix != 'agy'
    primary_budget = (min(timeout_sec - hd.get('wrapup_min_sec', 30),
                          max(timeout_sec - hd.get('wrapup_max_sec', 150), int(timeout_sec * hd.get('soft_timeout_ratio', .85))))
                      if soft else timeout_sec)
    wrapup_reserve_sec = max(0, timeout_sec - primary_budget) if soft else 0
    streaming_elastic = bool(driver.supports_streaming_stall_watchdog and prefix in ('codex', 'claude'))
    explicit_max_wall_cap = (
        float(max_wall_cap_sec)
        if (max_wall_cap_sec is not None and not isinstance(max_wall_cap_sec, bool) and float(max_wall_cap_sec) > 0)
        else None
    )
    if streaming_elastic and timeout_sec >= 60:
        raw_lease_cfg = _positive_int(hd.get('sliding_progress_lease_sec')) or 300
        eff_progress_lease = float(min(timeout_sec, raw_lease_cfg))
        default_cap_cfg = _positive_int(hd.get('sliding_max_wall_cap_sec')) or max(1800, int(timeout_sec) * 3)
        outer_wall_cap = (
            max(float(timeout_sec), explicit_max_wall_cap)
            if explicit_max_wall_cap is not None
            else float(max(timeout_sec, default_cap_cfg))
        )
        primary_max_cap = max(float(primary_budget), outer_wall_cap - wrapup_reserve_sec)
    else:
        eff_progress_lease = None
        outer_wall_cap = max(float(timeout_sec), explicit_max_wall_cap) if explicit_max_wall_cap is not None else float(timeout_sec)
        primary_max_cap = float(primary_budget)
    successor_relay_budget_sec = max(45, min(120, int(_positive_int(hd.get('successor_relay_budget_sec')) or 90)))
    batch = batch or _QuotaBatch(retry_quota)
    _validate_isolation(prefix, iso_mode, readonly)
    info = backends.get(prefix, {})
    if not info.get('available'):
        raise HarnessError(f'未发现所选后端 {prefix}')
    if profile is None:
        _dispatch_attr('_prepare_execution')(backends, (spec,), batch)
        info = backends[prefix]
        profile = resolve_execution_profile(backends, spec, effort or 'max')
    _require_execution_profile(profile)
    _require_subscription(prefix, profile.get('model'))
    _, model = _engine_parts(profile['spec'])
    effort = profile['cli_effort']
    recorded_target_dir = logical_target_dir if logical_target_dir is not None else target_dir
    receipt = {} if receipt is None else receipt
    for _stale_key in (
        'timeout_salvage', 'stall_timeout_sec', 'stall_watchdog_skipped', 'requested_stall_timeout_sec',
        'clean_room_ephemeral_enforced', 'staged_scope', 'session_store_id', 'session_plan_dir',
        'session_history_archived', 'wrapup_stalled', 'thinking_only_wrapup', 'soft_timeout_wrapup',
        'citation_audit', 'provider_session_id_source', 'delivery_mode', 'successor_relay_used',
        'board_file', 'board_entries_count', 'lease_extensions_count', 'extended_wall_sec',
    ):
        receipt.pop(_stale_key, None)
    receipt.update(requested_engine=profile['requested_engine'], execution_environment=_execution_environment(info),
                   model_requested_to_cli=model or None, actual_model=None, effective_effort=None,
                   declared_effort=profile['declared_effort'], launch_attempted=False, invocation_started=False,
                   provider_session_id=None, target_dir=str(recorded_target_dir), engine=profile['spec'], readonly=readonly,
                   write_scope=list(write_scope), files=stage_files, agent_type=agent, tier=profile['tier'],
                   persist_session=external_persist, resumable=False, cli_effort=effort, clean_room=clean_room, isolation=iso_mode,
                   cli_context_window_tokens=profile['capacity']['cli_context_window_tokens'])
    if clean_room:
        receipt['clean_room_ephemeral_enforced'] = True
    if logical_target_dir is not None:
        try:
            if Path(logical_target_dir).resolve() != Path(target_dir).resolve():
                receipt['worktree_exec_dir'] = str(target_dir)
        except OSError:
            if str(logical_target_dir) != str(target_dir):
                receipt['worktree_exec_dir'] = str(target_dir)
    validated_refs = validate_reference_files(ref_files, target_dir=recorded_target_dir) if ref_files else []
    _enforce_preflight_quota(backends, (spec,), batch=batch)
    binary = info['binary']
    if prefix == 'agy' and not info.get('execution_config_supported', True):
        raise HarnessError('CAE_AGY_HOME 仅用于离线配置探测，执行请使用当前 CLI 的真实用户配置')
    if prefix in ('codex', 'agy', 'claude') and Path(binary).suffix.lower() in ('.cmd', '.bat'):
        raise HarnessError('请通过 CAE_CODEX_BINARY / CAE_AGY_BINARY / CAE_CLAUDE_BINARY 指定原生可执行文件')
    if prefix == 'claude' and info.get('llm_source') == 'local_router':
        _verify_claude_router_card_key(info, model)
    interop = info.get('windows_interop', False)
    _check_writable_transport(target_dir, info, readonly)
    _check_readonly_inline_transport(prefix, info, readonly, inline_readonly, is_resume=bool(resume))
    undeclared_refs, preflight_diags = _detect_undeclared_cross_workspace_paths(
        prompt, recorded_target_dir, validated_refs, interop=interop,
    )
    if undeclared_refs:
        receipt['undeclared_ref_paths'] = undeclared_refs
        receipt.setdefault('preflight_diagnostics', []).extend(preflight_diags)
    translate = _wsl_path if interop else str
    needs_stage = clean_room or (interop and translate(target_dir).startswith('\\\\'))
    temp_parent = None
    if interop:
        if not shutil.which('powershell.exe'):
            raise HarnessError('WSL 跨端调用需要 powershell.exe 进行进程监督')
        windows_temp = _windows_env('TEMP')
        temp_parent = _wsl_path(Path(windows_temp), windows=False)
    with contextlib.ExitStack() as cleanup:
        resume_id = _safe_state_id(resume['provider_session_id']) if resume else None
        store_id = _safe_state_id(resume['session_store_id']) if resume and resume.get('session_store_id') else uuid.uuid4().hex
        resolved_plan = _dispatch_attr('resolve_dispatch_plan_dir')(plan_dir, caller=caller) if external_persist else None
        if gate_resume:
            expected = {
                key: receipt[key] for key in ('engine', 'model_requested_to_cli', 'tier', 'cli_effort',
                                              'cli_context_window_tokens', 'execution_environment', 'target_dir',
                                              'worktree_exec_dir', 'write_scope') if key in receipt
            }
            expected.update(work_dir=str(target_dir), isolation=iso_mode, readonly=False,
                            session_plan_dir=str(resolved_plan))
            if (not resume_id or not resume.get('session_store_id') or not receipt.get('worktree_exec_dir')
                    or not all(resume.get(key) == value for key, value in expected.items())):
                _reject_resume(resume_id, 'session_context_changed', cold_allowed=True)
            reference_keys = ('logical_path', 'sha256')
            previous_refs = resume.get('ref_files') or []
            if [tuple(r.get(k) for k in reference_keys) for r in previous_refs] != [
                tuple(r[k] for k in reference_keys) for r in validated_refs
            ]:
                _reject_resume(resume_id, 'reference_inputs_changed', cold_allowed=True)
            if prefix == 'codex' and validated_refs:
                retained = gate_references and gate_references.get('staged')
                if not retained or retained['files'] != previous_refs:
                    _reject_resume(resume_id, 'reference_mirror_missing', cold_allowed=True)
                try:
                    mirrored = validate_reference_files([r['mirror_path'] for r in previous_refs])
                except HarnessError:
                    _reject_resume(resume_id, 'reference_mirror_unavailable', cold_allowed=True)
                if [r['sha256'] for r in mirrored] != [r['sha256'] for r in validated_refs]:
                    _reject_resume(resume_id, 'reference_mirror_changed', cold_allowed=True)
        if external_persist:
            receipt.update(session_store_id=store_id, session_plan_dir=str(resolved_plan))
        if needs_stage and external_persist:
            # 续接时先持会话锁再重建同一路径，满足会话对工作目录的校验并防并发冲突。
            cleanup.enter_context(_directory_file_lock(resolved_plan / 'headless_sessions', f'stage_{store_id}', '无头会话暂存'))
            fixed_temp = Path(temp_parent or tempfile.gettempdir()) / f'cae-harness-{store_id}'
            temp_path = cleanup.enter_context(_managed_temp_dir(fixed_path=fixed_temp))
        else:
            temp_path = cleanup.enter_context(_managed_temp_dir(prefix='cae-harness-', dir=temp_parent))
        if block_contract and schema == TASK_JSON_SCHEMA:
            wire_schema = TASK_OUTCOME_SCHEMA
        elif block_contract and schema == PAPER_COMPACT_TASK_SCHEMA:
            wire_schema = PAPER_COMPACT_TASK_OUTCOME_SCHEMA
        else:
            wire_schema = schema
        if wire_schema in (TASK_OUTCOME_SCHEMA, PAPER_COMPACT_TASK_OUTCOME_SCHEMA):
            prompt += ('\n返回 result 对象。完成时填写正文、证据和未验证事项。'
                       '只有明确必需的输入缺失或必改文件不在写范围时，才可返回 status=blocked、reason、'
                       'items（逐项填写项目相对路径或 env:变量名）和 evidence（具体事实，不含环境变量值）。')
        schema_file = temp_path / 'schema.json'
        schema_file.write_text(json.dumps(wire_schema, ensure_ascii=False), encoding='utf-8')
        output_file = temp_path / 'result.json'
        env = os.environ.copy()
        if isinstance(extra_env, dict):
            for ek, ev in extra_env.items():
                if isinstance(ek, str) and isinstance(ev, str):
                    env[ek] = ev
        for _scrub_k in _CHILD_SCRUB_SESSION_ENV_VARS:
            env.pop(_scrub_k, None)
        env['CAE_HARNESS_DEPTH'] = '1'
        iso_ctx = driver.prepare_isolation(
            info=info, temp_path=temp_path, iso_mode=iso_mode, clean_room=clean_room,
            persist=in_call_wrapup_persist, interop=interop, readonly=readonly, env=env,
        )
        effective_home = iso_ctx['effective_home']
        clean_claude_settings = iso_ctx['clean_claude_settings']
        exec_dir = target_dir
        stage_dir = stage_before = failure = parsed = ref_add_dir = ref_staged = None
        inlined, outputs, board_entries = [], [], []
        board_lock = threading.Lock()
        primary_lease_stats = {}
        last_primary_end_mono = wall_start

        def _append_board_entry(item):
            if not isinstance(item, dict) or not item.get('text'):
                return
            with board_lock:
                if len(board_entries) < 128:
                    board_entries.append(item)

        home = str(temp_path) if (prefix == 'dsh' and not in_call_wrapup_persist) else effective_home
        home = Path(home) if home else None
        isolated = home is not None and home.is_relative_to(temp_path)
        archive = None
        if isolated and external_persist:
            archive = resolved_plan / 'headless_sessions' / prefix / store_id
            if any(os.path.lexists(p) and _is_link(p) for p in (archive, *archive.parents)):
                raise HarnessError('会话归档路径不能经过链接')
            cleanup.enter_context(_directory_file_lock(archive.parent, store_id, '无头会话归档'))
            if resume and resume.get('session_store_id'):
                if not archive.is_dir():
                    _reject_resume(resume_id, 'session_archive_missing', cold_allowed=gate_resume)
                _copy_tree_no_links(archive, home)
        elif resume_id and resume.get('session_store_id'):
            cleanup.enter_context(_directory_file_lock(
                resolved_plan / 'headless_sessions' / prefix, store_id, '无头会话续接',
            ))
        if external_persist:
            receipt['session_history_archived'] = archive is not None
        if gate_resume and resume.get('session_history_archived') is not (archive is not None):
            _reject_resume(resume_id, 'session_archive_changed', cold_allowed=True)
        claude_id = str(uuid.uuid4()) if prefix == 'claude' and in_call_wrapup_persist else None
        clean_fallback_id = None
        usage_before = None
        identity_rejected = False
        provider_session_id = None

        def session_logs():
            nonlocal provider_session_id, clean_fallback_id
            sid = resume_id or next((sid for _, _, events, _ in outputs for e in events if (sid := _provider_id(e))), None)
            try:
                paths = _session_logs(prefix, home, sid or claude_id, isolated)
                if not sid and len(paths) == 1 and paths[0].suffix == '.jsonl':
                    with paths[0].open(encoding='utf-8-sig', errors='replace') as stream:
                        sid = _provider_id(next(_json_events([stream.readline()]), {})) or claude_id
                if external_persist:
                    provider_session_id = receipt['provider_session_id'] = sid
                return paths
            finally:
                if clean_room:
                    provider_session_id = sid
                    if not sid and receipt.get('invocation_started'):
                        if clean_fallback_id is None:
                            clean_fallback_id = str(uuid.uuid4())
                        receipt['provider_session_id'] = clean_fallback_id
                        receipt['provider_session_id_source'] = 'local_ephemeral_audit_uuid'
                    else:
                        receipt['provider_session_id'] = sid
                        if sid:
                            receipt['provider_session_id_source'] = 'cli_reported'

        def turn(readonly, exec_prompt, budget, session_id, wrapup=False, *, successor_relay=False):
            nonlocal identity_rejected, last_primary_end_mono
            if wrapup and session_id and not successor_relay and prefix == 'dsh' and not _resume_log_exists(
                prefix, _session_logs(prefix, home, session_id, isolated), session_id, translate(exec_dir),
            ):
                _reject_resume(session_id, 'session_history_missing_or_invalid')
            native_pid_file = None
            turn_output_file = (
                (temp_path / 'result_successor.json')
                if successor_relay
                else ((temp_path / 'result_wrapup.json') if wrapup else output_file)
            )
            turn_effort = driver.wrapup_effort(info, model) if wrapup else effort
            if wrapup:
                receipt['wrapup_effort'] = turn_effort
            eff_turn_sid = None if successor_relay else session_id
            eff_turn_claude_id = None if successor_relay else claude_id
            eff_turn_persist = False if successor_relay else in_call_wrapup_persist
            built = driver.build_turn_command(
                binary=binary, info=info, model=model, profile=profile, schema=wire_schema,
                schema_file=schema_file, turn_output_file=turn_output_file, temp_path=temp_path,
                exec_dir=exec_dir, home=home, translate=translate, readonly=readonly,
                exec_prompt=exec_prompt, session_id=eff_turn_sid, claude_id=eff_turn_claude_id,
                persist=eff_turn_persist, iso_mode=iso_mode, clean_room=clean_room,
                clean_claude_settings=clean_claude_settings, agent=agent, stage_dir=stage_dir,
                turn_effort=turn_effort, wrapup=wrapup, interop=interop, env=env,
                wall_start=wall_start, timeout_sec=timeout_sec, hd=hd, ref_add_dir=ref_add_dir,
            )
            command = built['command']
            input_text = built['input_text']
            agy_print_sec = built['agy_print_sec']
            agy_grace_used = built['agy_grace_used']
            if not receipt['launch_attempted']:
                receipt.update(argv=list(command), work_dir=str(exec_dir), staged_readonly_workspace=stage_dir is not None,
                               os_readonly_enforced=_is_os_readonly_enforced(prefix, readonly, iso_mode, effective_home),
                               inline_readonly=bool(readonly and (inline_readonly is True or (inline_readonly is None and clean_room))),
                               command_transport='windows_interop' if interop else 'native')
            if interop:
                interop_env = driver.interop_extra_env(env, effective_home)
                command, native_pid_file = _interop_command(command, exec_dir, temp_path, input_text,
                                                            driver.interop_codex_home(effective_home),
                                                            extra_env=interop_env)
                input_text = None
            # Queued units must recheck after staging. A success already in flight
            # cannot clear a failure recorded by another unit in this same batch.
            _enforce_preflight_quota(backends, (spec,), batch=batch)
            elapsed = time.monotonic() - wall_start
            if prefix == 'agy':
                if elapsed >= timeout_sec:
                    raise HarnessError('前置暂存或处理已耗尽墙钟超时预算', 'timeout')
                proc_timeout = agy_print_sec + agy_grace_used
            elif successor_relay:
                if explicit_max_wall_cap is not None:
                    rem_cap = explicit_max_wall_cap - elapsed
                    if rem_cap <= 0:
                        raise HarnessError('前置暂存或处理已耗尽墙钟超时预算', 'timeout')
                    proc_timeout = max(1, min(int(budget), int(rem_cap)))
                else:
                    proc_timeout = max(1, int(budget))
            elif wrapup:
                if primary_lease_stats.get('lease_extensions_count', 0) > 0:
                    primary_elapsed = max(0.0, last_primary_end_mono - wall_start)
                    eff_wrap_limit = max(float(timeout_sec), primary_elapsed + float(wrapup_reserve_sec))
                    if explicit_max_wall_cap is not None:
                        eff_wrap_limit = min(eff_wrap_limit, explicit_max_wall_cap)
                    rem_wrap = eff_wrap_limit - elapsed
                else:
                    rem_wrap = timeout_sec - elapsed
                if rem_wrap <= 0:
                    raise HarnessError('前置暂存或处理已耗尽墙钟超时预算', 'timeout')
                proc_timeout = max(1, min(int(budget), int(rem_wrap)))
            else:
                proc_timeout = budget - (elapsed if soft else int(elapsed))
                if elapsed >= timeout_sec or proc_timeout <= 0:
                    raise HarnessError('前置暂存或处理已耗尽墙钟超时预算', 'timeout')
            process_failure = None
            eff_stall = (
                stall_timeout_sec
                if (isinstance(stall_timeout_sec, (int, float)) and not isinstance(stall_timeout_sec, bool) and stall_timeout_sec > 0)
                else None
            )
            if eff_stall is not None and not driver.supports_streaming_stall_watchdog:
                receipt.update(stall_watchdog_skipped='stall_watchdog_skipped_nonstreaming_backend',
                               requested_stall_timeout_sec=eff_stall)
                if not wrapup:
                    receipt.setdefault('preflight_diagnostics', []).append(
                        f'{prefix} 后端缺少可用于判断停滞的流式进展，已跳过停滞看门狗，保留墙钟超时。'
                    )
                eff_stall = None
            if eff_stall is not None:
                receipt['stall_timeout_sec'] = eff_stall
            run_stall_sec = eff_stall
            if run_stall_sec is None and not wrapup and eff_progress_lease is not None and timeout_sec >= 300:
                run_stall_sec = float(_positive_int(hd.get('default_streaming_stall_timeout_sec')) or 240)
            if observer is not None:
                if not wrapup:
                    observer.mark_stream_started(
                        stream_id,
                        engine=profile['spec'],
                        model=model or '',
                        kind='readonly' if readonly else 'writable',
                        readonly=readonly,
                        round_num=round_num,
                        stall_timeout_sec=eff_stall,
                        hard_timeout_sec=timeout_sec,
                    )
                else:
                    phase_name = 'successor_relay' if successor_relay else 'wrapup'
                    observer.mark_stream_phase(
                        stream_id, phase_name, round_num=round_num,
                        summary=f'{stream_id} {phase_name}',
                    )
                obs_meta = observer.metadata()
                if obs_meta.get('live_file'):
                    receipt['run_id'] = obs_meta['run_id']
                    if obs_meta['trace_files'].get(stream_id):
                        receipt['trace_file'] = obs_meta['trace_files'][stream_id]
                    if obs_meta.get('board_files', {}).get(stream_id):
                        receipt['board_file'] = obs_meta['board_files'][stream_id]
            obs_on_line = None
            if observer is not None or run_stall_sec is not None or eff_progress_lease is not None or readonly:
                from .observability import _progress_callback
                obs_on_line = _progress_callback(
                    prefix,
                    observer=observer,
                    stream_id=stream_id,
                    board_sink=_append_board_entry if not wrapup else None,
                )
            policy = _enforce_human_locks(spec, writable=not readonly, round_number=round_num)
            if policy:
                receipt['human_lock_generation'] = policy['generation']
            receipt['launch_attempted'] = True
            turn_lease = eff_progress_lease if not wrapup else None
            turn_max_cap = max(float(proc_timeout), primary_max_cap - elapsed) if (turn_lease is not None) else None
            try:
                result = _call_run_process(
                    command, exec_dir, input_text, proc_timeout,
                    env=env, native_pid_file=native_pid_file,
                    on_line=obs_on_line,
                    stall_timeout_sec=run_stall_sec,
                    on_pid=(lambda pid: observer.set_stream_pid(stream_id, pid)) if (observer is not None and hasattr(observer, 'set_stream_pid')) else None,
                    progress_lease_sec=turn_lease,
                    max_wall_cap_sec=turn_max_cap,
                    lease_stats=primary_lease_stats if not wrapup else None,
                )
            except HarnessError as exc:
                process_failure = exc
                if exc.details.get('timeout_kind') == 'stall_no_progress':
                    receipt['stalled'] = True
                    receipt['timeout_kind'] = 'stall_no_progress'
                raw_partial_out = getattr(exc, '_raw_partial_stdout', None)
                if raw_partial_out is None:
                    raw_partial_out = exc.details.get('partial_stdout', '')
                raw_partial_err = getattr(exc, '_raw_partial_stderr', None)
                if raw_partial_err is None:
                    raw_partial_err = exc.details.get('partial_stderr', '')
                result = subprocess.CompletedProcess(command, exc.details.get('returncode'),
                                                     raw_partial_out, raw_partial_err)
            finally:
                if not wrapup:
                    last_primary_end_mono = time.monotonic()
                    if primary_lease_stats.get('lease_extensions_count', 0) > 0:
                        receipt['lease_extensions_count'] = int(primary_lease_stats['lease_extensions_count'])
                        receipt['extended_wall_sec'] = float(primary_lease_stats.get('effective_deadline_sec') or proc_timeout)
            receipt['invocation_started'] |= process_failure is None or bool(process_failure.details.get('process_started'))
            raw_file = _optional_text(turn_output_file)
            events = list(_json_events(result.stdout.splitlines()))
            outputs.append((result.stdout, result.stderr, events, raw_file))
            receipt['returncode'] = result.returncode
            if process_failure is not None and (result.returncode is None or process_failure.details.get('cleanup_errors')):
                raise process_failure
            startup_stderr = all(not line.strip() or _is_quota_exhausted(line)
                                 for line in (result.stderr or '').splitlines())
            receipt['startup_only'] = (_quota_startup_only(result.stdout) and startup_stderr
                                       and not (turn_output_file.exists() and turn_output_file.stat().st_size))
            if result.returncode == 0:
                driver.check_zero_exit_diagnostics(result, info=info, batch=batch, agy_print_sec=agy_print_sec)
            if result.returncode:
                detail = _backend_diagnostics(result)
                structured = _backend_diagnostics(result, structured_only=True)
                redacted_stderr = _redact_runtime_secret(result.stderr or '')[-2000:]
                if _is_quota_exhausted(structured or detail):
                    cooldown = _record_quota_exhausted(prefix, info, detail, batch=batch)
                    raise HarnessError(f'{prefix} 额度不足或已达用量上限，已停止并记录冷却状态',
                                       'quota_exhausted', preflight_blocked=False, returncode=result.returncode,
                                       stderr=redacted_stderr, **_quota_user_choices(prefix, cooldown))
                if prefix == 'agy' and _is_agy_print_timeout_text(detail):
                    raise HarnessError('agy 执行触发 --print-timeout 超时', 'timeout',
                                       timeout_sec=agy_print_sec, returncode=result.returncode,
                                       finished_reason='print_timeout', stderr=redacted_stderr)
                # A worker may already have written files. Authentication fallback
                # is allowed only in model listing before planning and execution.
                raise HarnessError(f'{prefix} 执行失败，退出码 {result.returncode}', returncode=result.returncode,
                                   stderr=redacted_stderr)
            if session_id:
                returned_ids = {
                    sid for event in events
                    if (event.get('type') or event.get('event')) in
                    ('thread.started', 'system', 'init', 'session', 'session_meta', 'result', 'final')
                    and (sid := _provider_id(event))
                }
                if returned_ids - {session_id} or ((gate_resume or prefix == 'dsh') and not returned_ids):
                    identity_rejected = True
                    _reject_resume(session_id, 'session_identity_unconfirmed')
            raw = raw_file or result.stdout
            try:
                parsed = _extract_json_object(raw, schema)
            except _BlockedClaim as exc:
                blockage = _verify_blocked_claim(exc.details['claim'], block_contract,
                                                (recorded_target_dir, target_dir), env, interop)
                driver.extract_actual_model(events, receipt)
                _mark_quota_success(prefix, info, batch)
                raise HarnessError('任务必需条件已核实，当前流已阻断', 'blocked', blockage=blockage) from exc
            except HarnessError as exc:
                if exc.status == 'quota_exhausted':
                    detail = str(exc.details.get('error') or raw)[-1000:]
                    cooldown = _record_quota_exhausted(prefix, info, detail, batch=batch)
                    raise HarnessError(f'{prefix} 额度不足或已达用量上限，已停止并记录冷却状态',
                                       'quota_exhausted', preflight_blocked=False,
                                       **_quota_user_choices(prefix, cooldown)) from exc
                if exc.status in ('invalid_output', 'timeout'):
                    redacted_stderr = _redact_runtime_secret(result.stderr or '')[-2000:]
                    redacted_raw = _redact_runtime_secret(raw or '')[-1500:]
                    if redacted_stderr and 'stderr' not in exc.details:
                        exc.details['stderr'] = redacted_stderr
                    if exc.status == 'invalid_output' and redacted_raw and 'raw_output_excerpt' not in exc.details:
                        exc.details['raw_output_excerpt'] = redacted_raw
                    if exc.status == 'invalid_output' and prefix == 'agy' and 'soft-denying' in (result.stderr or '').lower():
                        exc.details.setdefault(
                            'diagnostic_hint',
                            'agy 无头只读模式下触发了工具权限软拒绝（soft-denying），通常因尝试读取工作目录外文件所致，请检查目标目录或 --add-dir 范围。',
                        )
                    if (exc.status == 'invalid_output' and result.returncode == 0 and not raw_file.strip()
                            and _stream_thinking_only(events)):
                        exc.details['delivery_anomaly'] = 'thinking_only_empty_output'
                        exc.details.setdefault(
                            'diagnostic_hint',
                            '本次回合仅产生内部思考，用户未收到正文，也没有有效工具活动。续接时请完整输出正文及所需的 JSON 回执。',
                        )
                raise
            _mark_quota_success(prefix, info, batch)
            driver.extract_actual_model(events, receipt)
            return parsed

        def completed_output():
            out, err, events, raw = outputs[-1]
            if prefix == 'agy':
                for raw_line in itertools.chain((out or '').splitlines(), (err or '').splitlines()):
                    if raw_line.strip().startswith('AGY_ERROR:'):
                        return None
            if raw:
                with contextlib.suppress(ValueError, RecursionError):
                    raw_obj = json.loads(raw.lstrip('\ufeff'))
                    if isinstance(raw_obj, dict):
                        try:
                            _check_output_status(raw_obj)
                        except HarnessError:
                            return None
                        try:
                            _extract_json_object(raw, schema, strict=True)
                        except _BlockedClaim:
                            return None
                        except HarnessError as exc:
                            if exc.details.get('invalid_blockage'):
                                return None
            candidates = []
            for e in reversed(events):
                if not isinstance(e, dict):
                    continue
                ev_type = str(e.get('type') or e.get('event') or '').strip().lower()
                kind, node, blocks = _stream_event_parts(e)
                if (
                    ev_type in _TERMINAL_ERROR_EVENT_TYPES
                    or kind in _TERMINAL_ERROR_EVENT_TYPES
                    or e.get('is_error') is True
                    or (isinstance(node, dict) and node.get('is_error') is True)
                ):
                    return None
                if ev_type in ('result', 'final') or kind in ('result', 'final'):
                    try:
                        _extract_json_object(json.dumps(e), schema, strict=True)
                    except _BlockedClaim:
                        return None
                    except HarnessError as exc:
                        if exc.details.get('invalid_blockage'):
                            return None
                    except (ValueError, RecursionError):
                        pass
                    if e.get('type') == 'final' and not (
                        isinstance(e.get('reason'), dict)
                        and str(e['reason'].get('kind') or '').strip().lower() == 'completed'
                    ):
                        return None
                    for check_dict in (e, node):
                        if not isinstance(check_dict, dict):
                            continue
                        st_val = str(check_dict.get('status') or '').strip().lower()
                        fin = str(check_dict.get('finished_reason') or '').strip().lower()
                        sub = str(check_dict.get('subtype') or '').strip().lower()
                        if (
                            st_val in _TERMINAL_ERROR_STATUSES
                            or fin in _TERMINAL_ERROR_FINISH_REASONS
                            or sub in _TERMINAL_ERROR_SUBTYPES
                            or sub.startswith('error')
                            or check_dict.get('is_error') is True
                            or bool(check_dict.get('error'))
                            or bool(_extract_errors_text(check_dict.get('errors')))
                        ):
                            return None
                assistant_parts, _, is_reason, has_tool = _stream_output_channels(kind, node, blocks)
                step_type = str(node.get('step_type') or '').strip().lower() if isinstance(node, dict) else ''
                if (
                    has_tool
                    or ev_type in _STREAM_TOOL_TYPES
                    or kind in _STREAM_TOOL_TYPES
                    or step_type in _STREAM_TOOL_TYPES
                ):
                    # 更晚的工具活动说明前序 item.completed 已过时，立即停止逆扫绝不误捞旧文本。
                    break
                if not (e.get('type') in ('item.completed', 'final', 'result') or e.get('event') == 'result'):
                    # 裸单行独立 JSON 对象（无事件包装 type/event）先检终态错误短路，再纳入严格 Schema 校验候选，
                    # 同时严格受上方终态错误事件与更晚工具活动短路逻辑约束，绝不误救过时或报错输出。
                    if not e.get('type') and not e.get('event'):
                        bare_st = str(e.get('status') or '').strip().lower()
                        bare_fin = str(e.get('finished_reason') or '').strip().lower()
                        bare_sub = str(e.get('subtype') or '').strip().lower()
                        if (
                            bare_st in _TERMINAL_ERROR_STATUSES
                            or bare_fin in _TERMINAL_ERROR_FINISH_REASONS
                            or bare_sub in _TERMINAL_ERROR_SUBTYPES
                            or bare_sub.startswith('error')
                            or e.get('is_error') is True
                            or bool(e.get('error'))
                            or bool(_extract_errors_text(e.get('errors')))
                        ):
                            return None
                        candidates.append(json.dumps(e, ensure_ascii=False))
                    continue
                if is_reason and not assistant_parts:
                    continue
                candidates.append(json.dumps(e.get('item') or e))
            primary = (raw,) if events else (raw, out)
            for candidate in itertools.chain(primary, candidates):
                if not candidate:
                    continue
                try:
                    return _extract_json_object(candidate, schema, strict=True)
                except _BlockedClaim:
                    return None
                except HarnessError as exc:
                    if exc.details.get('invalid_blockage'):
                        return None
                except (ValueError, RecursionError):
                    continue
            return None

        def output_events():
            for _, _, stream, raw in outputs:
                yield from stream
                if raw.strip():
                    yield {'type': 'agent_message', 'text': raw}

        def collect_trace_snapshot():
            active_refs = ref_staged.get('files') if isinstance(ref_staged, dict) else None
            snap_paths = []
            try:
                snap_paths = session_logs()
                with contextlib.ExitStack() as logs:
                    evs = (
                        e for path in snap_paths if path.suffix == '.jsonl' and not _is_link(path)
                        for e in _json_events(logs.enter_context(path.open(encoding='utf-8-sig', errors='replace')))
                    )
                    s_reads, s_msgs, s_reason, s_tot = _session_trace(
                        itertools.chain(evs, output_events()), target_dir, stage_dir, ref_files=active_refs,
                    )
            except OSError as log_exc:
                receipt['session_log_error'] = str(log_exc)
                s_reads, s_msgs, s_reason, s_tot = _session_trace(
                    output_events(), target_dir, stage_dir, ref_files=active_refs,
                )
            return snap_paths, s_reads, s_msgs, s_reason, s_tot

        try:
            if needs_stage:
                stage_dir = _stage_wsl_readonly_workspace(target_dir, temp_path, stage_files, exclude_agent_instructions=clean_room)
                stage_ignore_patterns = read_agentignore_patterns(stage_dir)
                stage_before = snapshot_files(stage_dir, ignore_patterns=stage_ignore_patterns)
                exec_dir, prompt = stage_dir, prompt + STAGED_PROMPT_SUFFIX
                if clean_room and stage_files and len(stage_files) == 1 and Path(stage_files[0]).name.upper() in _AGENT_INSTRUCTION_FILENAMES:
                    rel = Path(stage_files[0])
                    neutral = rel.with_name(f'{_STAGED_NEUTRAL_PREFIX}{rel.name}{_STAGED_NEUTRAL_SUFFIX}').as_posix()
                    prompt += f'\n[净室单文件映射] 目标文件 {rel.as_posix()} 在当前镜像目录中暂存为 {neutral}。'
            if readonly and (inline_readonly is True or (inline_readonly is None and clean_room)):
                inline_summary = {}
                prompt = _inline_readonly_prompt(prompt, exec_dir, stage_files, exclude_agent_instructions=clean_room,
                                                 included=inlined, summary=inline_summary, prefix=prefix,
                                                 file_line_ranges=file_line_ranges)
                receipt['inline_readonly_summary'] = inline_summary
                if isinstance(file_line_ranges, dict) and file_line_ranges:
                    receipt['file_line_ranges'] = {str(k): list(v) for k, v in file_line_ranges.items()}
            if resume_id:
                resume_paths = _session_logs(prefix, home, resume_id, isolated)
                if (gate_resume or prefix == 'dsh' or archive is not None) and not _resume_log_exists(
                    prefix, resume_paths, resume_id, translate(exec_dir),
                ):
                    _reject_resume(resume_id, 'session_history_missing_or_invalid', cold_allowed=gate_resume)
                usage_before = (_agy_usage_checkpoint(resume_paths) if prefix == 'agy'
                                else _session_token_checkpoint(prefix, resume_paths))
            if validated_refs:
                retain_refs = prefix == 'codex' and gate_references is not None and external_persist and stage_dir is None
                # 严禁在真实业务仓下创建 .cae_ref_inputs/：仅在暂存只读工作区或本次调用独占 temp_path 下镜像，零污染用户目录。
                if stage_dir is not None:
                    ref_staged = stage_reference_files(
                        [r['path'] for r in validated_refs],
                        stage_dir,
                        target_dir=recorded_target_dir,
                        mirror_to_dir=True,
                        subdir='',
                        prefix=prefix,
                        dirname=_REF_INPUTS_DIRNAME,
                        external_mirror=False,
                        translate=translate,
                        neutralize_instructions=clean_room,
                    )
                else:
                    if retain_refs and gate_resume:
                        ref_staged = gate_references['staged']
                    else:
                        ref_root = temp_path
                        if retain_refs:
                            ref_scope = gate_references['cleanup']
                            ref_scope.close()
                            ref_root = ref_scope.enter_context(_managed_temp_dir(dir=temp_parent))
                        ref_staged = stage_reference_files(
                            [r['path'] for r in validated_refs],
                            ref_root,
                            target_dir=recorded_target_dir,
                            mirror_to_dir=True,
                            subdir='',
                            prefix=prefix,
                            dirname='cae_ref_inputs',
                            external_mirror=True,
                            translate=translate,
                            neutralize_instructions=clean_room,
                        )
                        if retain_refs:
                            gate_references['staged'] = ref_staged
                    ref_add_dir = ref_staged['staged_dir']
                if ref_staged['staged_dir'] is not None and not retain_refs:
                    cleanup.callback(cleanup_staged_reference_files, ref_staged)
                if ref_staged['prompt_section']:
                    prompt += ref_staged['prompt_section']
                receipt['ref_files'] = ref_staged['files']
                receipt['ref_files_summary'] = {
                    'count': len(ref_staged['files']),
                    'inlined_count': len(ref_staged['inlined_files']),
                    'mirrored_count': len(ref_staged['mirrored_files']),
                    'total_bytes': ref_staged['total_bytes'],
                }
                for entry in ref_staged['files']:
                    if entry.get('inlined') and entry.get('mirror_rel_path'):
                        inlined.append(entry['mirror_rel_path'])

            def _effective_wrapup_remaining():
                if primary_lease_stats.get('lease_extensions_count', 0) > 0:
                    eff_wrap_deadline = max(wall_deadline, last_primary_end_mono + float(wrapup_reserve_sec))
                    if explicit_max_wall_cap is not None:
                        eff_wrap_deadline = min(eff_wrap_deadline, wall_start + explicit_max_wall_cap)
                    return eff_wrap_deadline - time.monotonic()
                return wall_deadline - time.monotonic()

            def _try_fresh_successor_relay(primary_exc):
                if (
                    not readonly
                    or prefix == 'agy'
                    or _CANCELLED.is_set()
                    or not receipt.get('invocation_started')
                    or primary_exc.details.get('cleanup_errors')
                ):
                    return None
                _, cur_reads, cur_msgs, _, _ = collect_trace_snapshot()
                with board_lock:
                    cur_board = list(board_entries)
                substantive = [
                    b for b in cur_board
                    if b.get('evidence_tier') in ('assistant_finding', 'tool_verified') and str(b.get('text') or '').strip()
                ]
                if not any(b.get('evidence_tier') == 'assistant_finding' for b in substantive) and cur_msgs:
                    for msg_txt in cur_msgs[-8:]:
                        clean_msg = _redact_runtime_secret(str(msg_txt or '').strip())
                        if clean_msg:
                            substantive.append({
                                'evidence_tier': 'assistant_finding',
                                'event_type': 'assistant',
                                'text': clean_msg[:4096],
                            })
                if not substantive:
                    return None
                verified_files = sorted(dict.fromkeys([*(inlined or ()), *(cur_reads or ())]))
                planned_rel = list(stage_files or ())
                unreached = [f for f in planned_rel if f not in set(verified_files)]
                board_lines = []
                total_board_bytes = 0
                for idx_b, b_item in enumerate(substantive, 1):
                    line_b = f"[{idx_b}] ({b_item.get('evidence_tier')}) {b_item.get('text')}"
                    enc_len = len(line_b.encode('utf-8', errors='replace'))
                    if total_board_bytes + enc_len > 24576:
                        break
                    board_lines.append(line_b)
                    total_board_bytes += enc_len
                if not board_lines:
                    return None
                orig_head = str(prompt or '').split('\n[内联只读文件', 1)[0][:4000]
                relay_prompt = '\n'.join([
                    '[新鲜继任接力收口模式 - 禁调用任何工具，仅基于以下已核实进度黑板汇总结构化 JSON]',
                    '前序审查回合因耗时触顶未完成最终 JSON 封装。请严格仅依据下方进度黑板中已核实的发现与证据生成符合输出 Schema 的最终 JSON 对象：',
                    f'1. 已核实可读/已内联文件清单（仅允许引用此清单内的文件路径）：{json.dumps(verified_files, ensure_ascii=False)}',
                    f'2. 未读完或未覆盖的计划文件清单（若 Schema 含 unread_files 请逐一列入并填 reason="not_reached_before_relay"；若含 unverified 请列入）：{json.dumps(unreached, ensure_ascii=False)}',
                    '3. 严禁凭空猜测未读文件内容，严禁调用任何工具或命令，直接输出合法 JSON。',
                    '--- 原始任务摘要 ---',
                    orig_head,
                    '--- 已核实实时进度黑板 ---',
                    *board_lines,
                ])
                try:
                    relayed = turn(
                        True, relay_prompt, successor_relay_budget_sec, None,
                        wrapup=True, successor_relay=True,
                    )
                    if stage_dir is not None:
                        relayed = _rewrite_staged_paths(relayed, stage_dir)
                    if schema in (AUDIT_JSON_SCHEMA, PAPER_COMPACT_AUDIT_SCHEMA):
                        _validate_relay_file_coverage(relayed, target_dir, verified_files, planned_rel)
                except HarnessError as relay_exc:
                    if relay_exc.status in ('cancelled', 'quota_exhausted'):
                        relay_exc.details['primary_status'] = primary_exc.status
                        raise
                    primary_exc.details['successor_relay_status'] = relay_exc.status
                    if relay_exc.details.get('cleanup_errors'):
                        primary_exc.details['cleanup_errors'] = relay_exc.details['cleanup_errors']
                    return None
                receipt['delivery_mode'] = 'successor_relay'
                receipt['successor_relay_used'] = True
                receipt['board_entries_count'] = len(board_lines)
                _mark_quota_success(prefix, info, batch)
                driver.extract_actual_model(outputs[-1][2], receipt)
                return relayed

            prompt = driver.decorate_prompt(prompt, info=info, readonly=readonly, clean_room=clean_room, resume=resume)
            try:
                parsed = turn(readonly, prompt, primary_budget, resume_id)
            except HarnessError as exc:
                if exc.status == 'timeout' and not exc.details.get('cleanup_errors'):
                    if driver.is_background_turn_active(exc, outputs[-1][1] if outputs else ''):
                        raise
                    stalled = exc.details.get('timeout_kind') == 'stall_no_progress'
                    if stalled:
                        exc.details['hard_timeout_sec'] = timeout_sec
                    elif soft and 'timeout_sec' in exc.details:
                        exc.details.setdefault('primary_timeout_sec', exc.details['timeout_sec'])
                        exc.details['timeout_sec'] = timeout_sec
                    is_agy_zero_exit_diag_timeout = (
                        prefix == 'agy'
                        and exc.details.get('returncode') == 0
                        and exc.details.get('finished_reason') == 'print_timeout'
                    )
                    # B11-1: 无论是否启用 soft timeout（含 agy），超时时先抢救已发出的合法终态 JSON 回执
                    # （显式零退出码 stderr 终态诊断覆盖契约除外）。
                    parsed = completed_output() if (outputs and not is_agy_zero_exit_diag_timeout) else None
                    if parsed is not None:
                        receipt['timeout_completed_output_salvaged'] = True
                        _mark_quota_success(prefix, info, batch)
                        driver.extract_actual_model(outputs[-1][2], receipt)
                    else:
                        if soft and not stalled:
                            with contextlib.suppress(OSError):
                                session_logs()
                            sid = receipt['provider_session_id']
                            has_real_sid = bool(
                                sid and receipt.get('provider_session_id_source') != 'local_ephemeral_audit_uuid'
                            )
                            remaining = _effective_wrapup_remaining()
                            if has_real_sid and receipt['invocation_started'] and remaining >= 20 and not _CANCELLED.is_set():
                                try:
                                    parsed = turn(True, SOFT_TIMEOUT_WRAPUP_PROMPT, int(remaining), sid, wrapup=True)
                                    receipt['soft_timeout_wrapup'] = True
                                except HarnessError as wrapup:
                                    if wrapup.status in ('cancelled', 'quota_exhausted'):
                                        wrapup.details['primary_status'] = exc.status
                                        raise
                                    parsed = (
                                        completed_output()
                                        if wrapup.status == 'timeout'
                                        and not wrapup.details.get('cleanup_errors')
                                        and len(outputs) > 1
                                        else None
                                    )
                                    if parsed is not None:
                                        receipt['timeout_completed_output_salvaged'] = True
                                        receipt['soft_timeout_wrapup'] = True
                                        _mark_quota_success(prefix, info, batch)
                                        driver.extract_actual_model(outputs[-1][2], receipt)
                                    else:
                                        exc.details['wrapup_status'] = wrapup.status
                                        if wrapup.status == 'timeout' and 'timeout_sec' in wrapup.details:
                                            exc.details['wrapup_timeout_sec'] = wrapup.details['timeout_sec']
                                        if wrapup.details.get('cleanup_errors'):
                                            exc.details['cleanup_errors'] = wrapup.details['cleanup_errors']
                        if parsed is None and not stalled:
                            parsed = _try_fresh_successor_relay(exc)
                        if parsed is None:
                            raise
                elif (
                    readonly
                    and exc.status == 'invalid_output'
                    and exc.details.get('delivery_anomaly') == 'thinking_only_empty_output'
                    and not exc.details.get('cleanup_errors')
                    and prefix != 'agy'
                    and not _CANCELLED.is_set()
                ):
                    # B11-2: 仅对只读任务的纯思考空输出在具备可续接会话与足够剩余时间时发起最多 1 次禁工具紧凑 wrapup，失败可回退黑板继任收口。
                    if in_call_wrapup_persist:
                        with contextlib.suppress(OSError):
                            session_logs()
                        sid = receipt['provider_session_id']
                        has_real_sid = bool(
                            sid and receipt.get('provider_session_id_source') != 'local_ephemeral_audit_uuid'
                        )
                        remaining = _effective_wrapup_remaining()
                        if has_real_sid and receipt['invocation_started'] and remaining >= 20 and not _CANCELLED.is_set():
                            try:
                                parsed = turn(True, THINKING_ONLY_WRAPUP_PROMPT, int(remaining), sid, wrapup=True)
                                receipt['thinking_only_wrapup'] = True
                            except HarnessError as wrapup:
                                if wrapup.status in ('cancelled', 'quota_exhausted'):
                                    wrapup.details['primary_status'] = exc.status
                                    raise
                                parsed = (
                                    completed_output()
                                    if wrapup.status == 'timeout'
                                    and not wrapup.details.get('cleanup_errors')
                                    and len(outputs) > 1
                                    else None
                                )
                                if parsed is not None:
                                    receipt['timeout_completed_output_salvaged'] = True
                                    receipt['thinking_only_wrapup'] = True
                                    _mark_quota_success(prefix, info, batch)
                                    driver.extract_actual_model(outputs[-1][2], receipt)
                                else:
                                    exc.details['wrapup_status'] = wrapup.status
                                    if wrapup.status == 'timeout' and 'timeout_sec' in wrapup.details:
                                        exc.details['wrapup_timeout_sec'] = wrapup.details['timeout_sec']
                                    if wrapup.details.get('cleanup_errors'):
                                        exc.details['cleanup_errors'] = wrapup.details['cleanup_errors']
                    if parsed is None:
                        parsed = _try_fresh_successor_relay(exc)
                    if parsed is None:
                        raise
                else:
                    raise
            if stage_dir is not None:
                if not receipt.get('successor_relay_used'):
                    parsed = _rewrite_staged_paths(parsed, stage_dir)
                if stage_before is not None:
                    staged_rep = _safe_changes_report(
                        stage_before, stage_dir, [], readonly, ignore_patterns=stage_ignore_patterns,
                        allow_external_receipts=False,
                    )
                    receipt['staged_scope'] = staged_rep
                    if readonly and (not staged_rep.get('scope_verified', True) or staged_rep.get('scope_violations')):
                        raise HarnessError(
                            '只读暂存工作区检测到越界改动或快照核验失败',
                            'scope_violation' if staged_rep.get('scope_violations') else 'failed',
                            staged_scope=staged_rep,
                        )
            return parsed
        except HarnessError as exc:
            failure = exc
            raise
        finally:
            if stage_dir is not None and stage_before is not None and 'staged_scope' not in receipt:
                receipt['staged_scope'] = _safe_changes_report(
                    stage_before, stage_dir, [], readonly, ignore_patterns=stage_ignore_patterns,
                    allow_external_receipts=False,
                )
            active_ref_entries = ref_staged.get('files') if isinstance(ref_staged, dict) else None
            paths, reads, messages, reasoning, totals = collect_trace_snapshot()
            if archive and paths and receipt['invocation_started'] and not identity_rejected and not receipt.get('session_log_error'):
                try:
                    for path in paths:
                        if path.suffix == '.jsonl' and not _has_unsafe_ancestor_or_link(path) and path.is_file():
                            _atomic_text(archive / path.relative_to(home), path.read_text(encoding='utf-8-sig', errors='replace'))
                except (OSError, HarnessError) as exc:
                    receipt['session_log_error'] = str(exc)
            timed_out = failure is not None and failure.status == 'timeout'
            usages = [extract_cli_token_usage(prefix, out, err, resumed=bool(resume_id) or index > 0)
                      for index, (out, err, _, _) in enumerate(outputs)]
            usage = _dispatch_attr('_usage_summary')([{'token_usage': u} for u in usages])
            reported = usage.pop('reported_streams')
            usage.pop('unreported_streams')
            if not identity_rejected and (reported < len(outputs) or timed_out):
                if resume_id and not usage_before:
                    rollup = None
                elif resume_id and prefix == 'agy':
                    rollup = _agy_usage_checkpoint(paths, previous=usage_before)
                elif resume_id:
                    rollup = _session_usage_delta(usage_before, _session_token_checkpoint(prefix, paths, previous=usage_before))
                else:
                    rollup = extract_cli_token_usage(prefix, json.dumps({'usage': totals}))
                if rollup and rollup['usage_source'] == 'cli_reported' and all(
                    value is None or (rollup.get(key) is not None and rollup[key] >= value)
                    for key, value in usage.items()
                ):
                    usage, reported = rollup, int(rollup['usage_source'] == 'cli_reported') * max(1, len(outputs))
            partial = timed_out or (0 < reported < len(outputs))
            usage['usage_source'] = ('cli_partial_on_timeout' if partial else 'cli_reported') if reported else 'unreported_by_cli'
            receipt['token_usage'] = usage
            sid = provider_session_id
            durable_session = bool(external_persist and sid and not receipt.get('session_log_error')
                                   and _resume_log_exists(prefix, paths, sid, translate(exec_dir)))
            # Native Codex, AGY and Claude can resolve an explicit followup by
            # ID even when the local transcript has not arrived. Automatic
            # gate resumes still require a verified log at launch.
            can_lookup_native = not isolated and prefix != 'dsh'
            receipt['resumable'] = bool(external_persist and sid and not identity_rejected and failure is None
                                        and (durable_session or can_lookup_native))
            partial_stderr = ''
            if failure is not None:
                full_stdout = '\n'.join(out for out, _, _, _ in outputs)
                partial_stderr = '\n'.join(err for _, err, _, _ in outputs)
                failure._raw_partial_stdout = full_stdout
                failure._raw_partial_stderr = partial_stderr
                exp_out, exp_err, exp_trunc = _export_bounded_partial_streams(full_stdout, partial_stderr, redact=True)
                failure.details.update(
                    partial_stdout=exp_out,
                    partial_stderr=exp_err,
                )
                if exp_trunc:
                    failure.details['partial_output_truncated'] = True
            if timed_out:
                agy_background_turn = driver.is_background_turn_active(failure, partial_stderr)
                if agy_background_turn:
                    receipt['wrapup_stalled'] = True
                    failure.details['wrapup_stalled'] = True
                    failure.details['wrapup_status'] = 'skipped_background_turn_active'
                can_resume = bool(external_persist and not agy_background_turn and sid and not failure.details.get('cleanup_errors')
                                  and (durable_session or can_lookup_native))
                salvage = dict(provider_session_id=receipt['provider_session_id'], resumable=can_resume,
                               actual_files_read=reads, changed_files_on_disk=None,
                               last_messages=[_redact_runtime_secret(item) for item in messages],
                               reasoning_excerpt=[_redact_runtime_secret(item) for item in reasoning])
                if clean_room:
                    salvage['clean_room'] = True
                    salvage['isolation'] = 'clean_room'
                if agy_background_turn:
                    salvage['resume_blocked_reason'] = 'agy_background_turn_in_progress'
                    salvage['resume_warning'] = (
                        'agy 主回合触发 --print-timeout 时后台回合仍在执行且 CLI 未取消该回合，'
                        '同会话续接会继续阻塞。请缩减分片输入后新开会话。'
                    )
                elif clean_room:
                    salvage['resume_blocked_reason'] = 'clean_room_ephemeral'
                    salvage['resume_warning'] = _CLEAN_ROOM_RESUME_ERROR
                elif not external_persist:
                    salvage['resume_blocked_reason'] = 'ephemeral_session'
                receipt['timeout_salvage'] = failure.details['timeout_salvage'] = salvage
                receipt['resumable'] = can_resume
            if readonly and parsed is not None:
                receipt['citation_audit'] = _citation_audit(
                    parsed, target_dir, reads, inlined, stage_dir=stage_dir, ref_files=active_ref_entries,
                )
            receipt['elapsed_sec'] = round(time.monotonic() - wall_start, 6)


def invoke_readonly_engine(spec, target_dir, prompt, backends, timeout_sec=600, stage_files=None, effort=None, retry_quota=False,
                           *, profile=None, batch=None, receipt=None, inline_readonly=True, isolation='', clean_room=False,
                           schema=AUDIT_JSON_SCHEMA, **session):
    return invoke_engine(spec, target_dir, prompt, backends, schema, True, timeout_sec,
                         'readonly-auditor', stage_files, effort, retry_quota, profile=profile, batch=batch, receipt=receipt,
                         clean_room=clean_room, isolation=isolation, inline_readonly=inline_readonly, **session)


def invoke_edit_worker(spec, target_dir, prompt, backends, timeout_sec=600, effort=None, retry_quota=False,
                       *, profile=None, batch=None, receipt=None, isolation='', stage_files=None, **session):
    session.setdefault('soft_timeout_wrapup', False)
    result = invoke_engine(spec, target_dir, prompt, backends, TASK_JSON_SCHEMA, False, timeout_sec,
                           None, stage_files, effort, retry_quota, profile=profile, batch=batch, receipt=receipt,
                           isolation=isolation, **session)
    return json.dumps(result, ensure_ascii=False)


# ════════════════════════════════════════════════════════════════════════════
# ⑥ 工作区快照、分片审计规划与双盲归并
# ════════════════════════════════════════════════════════════════════════════


def _snapshot_ignored_dirs():
    ignored = set(_headless_tunables().get('snapshot_ignored_dirs',
                  ['.git', '.venv', 'venv', 'build', 'dist', 'runs', '__pycache__', 'node_modules',
                   '.cache', '.pytest_cache', '.mypy_cache', '.ruff_cache', 'target', '.julia']))
    ignored.add(_REF_INPUTS_DIRNAME)
    ignored.update(_SYNC_STAGING_DIRS)
    return ignored


def read_agentignore_patterns(root):
    root = Path(root)
    ignore_file = root / '.agentignore'
    try:
        ignore_text = _optional_text(ignore_file) if ignore_file.is_file() and not _is_link(ignore_file) else ''
    except OSError:
        ignore_text = ''
    patterns = []
    for raw_line in ignore_text.lstrip('\ufeff').splitlines():
        line = raw_line.lstrip('\ufeff').strip()
        if not line or line.startswith('#'):
            continue
        line = line.replace('\\', '/')
        while line.startswith('./'):
            line = line[2:]
        line = line.rstrip('/')
        if line and line != '.':
            patterns.append(line)
    return patterns


_FAST_SNAPSHOT_FILE_THRESHOLD = 500
_FAST_SNAPSHOT_BYTES_THRESHOLD = 32 * 1024 * 1024
_FAST_SNAPSHOT_DIRTY_HASH_LIMIT = 2 * 1024 * 1024
_HARNESS_RECEIPT_MAX_BYTES = 16 * 1024 * 1024


class _FileSnapshot(dict):
    """文件指纹映射。Git 元数据独立于路径键，供零改动核验使用。"""

    git_state = None


def _stat_file_fingerprint(st):
    return f'stat:{st.st_size}:{st.st_mtime_ns}:{st.st_ctime_ns}:{stat.S_IMODE(st.st_mode)}'


def _unreadable_file_fingerprint(exc, st):
    if isinstance(exc, PermissionError) and exc.errno in (errno.EACCES, errno.EPERM):
        return f'unreadable:{exc.errno}:{st.st_size}:{st.st_mtime_ns}'
    return None


def _is_unreadable_snapshot(value):
    return isinstance(value, str) and value.startswith('unreadable:')


def _snapshot_git(root, *, include_dirty):
    try:
        root = root.resolve()
        for git_root in (root, *root.parents):
            marker = git_root / '.git'
            if os.path.lexists(marker):
                if _is_link(marker):
                    return False, set()
                break
        else:
            return None, set()

        env = _clean_git_env()

        def git(cwd, *args, check=True):
            return subprocess.run(
                ['git', '--no-optional-locks', '-c', 'core.quotepath=false', '-c', 'core.fsmonitor=false',
                 '-C', str(cwd), *args],
                env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=check,
            )

        head = git(git_root, 'rev-parse', '--verify', '--quiet', 'HEAD', check=False)
        if head.returncode and (head.returncode != 1 or head.stderr):
            return False, set()
        index = git(git_root, 'ls-files', '--stage', '-v', '-z').stdout
        git_state = (head.stdout.strip(), hashlib.sha256(index).hexdigest())
        dirty = set()
        if include_dirty:
            prefix = root.relative_to(git_root).as_posix() + '/' if root != git_root else ''
            if os.name == 'nt':
                prefix = prefix.casefold()
            status = git(root, 'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all', '--', '.')
            for entry in status.stdout.split(b'\0'):
                if not entry:
                    continue
                path = os.fsdecode(entry[3:])
                if os.name == 'nt':
                    path = path.casefold()
                if path.startswith(prefix):
                    dirty.add(path[len(prefix):])
        return git_state, dirty
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return False, set()


def snapshot_files(root, ignore_dirs=None, ignore_patterns=None, *, fast_stat=None, allow_unreadable=False):
    """对独立任务目录作事后核对，排除 Git 元数据，不撤销文件。大目录自动切换元数据快快照避免全盘哈希耗时。"""
    root = Path(root)
    ignored = set(ignore_dirs) if ignore_dirs is not None else _snapshot_ignored_dirs()
    patterns = list(ignore_patterns) if ignore_patterns is not None else read_agentignore_patterns(root)
    def excluded(path):
        rel = path.relative_to(root).as_posix()
        if rel == '.agentignore':
            return False
        return any(fnmatch.fnmatchcase(rel, pattern) or rel.split('/')[0] == pattern for pattern in patterns)

    def traversal_failed(exc):
        directory = Path(exc.filename) if exc.filename else root
        try:
            location = directory.relative_to(root).as_posix()
        except ValueError:
            location = str(directory)
        raise HarnessError(f'无法遍历目录 {location}: {exc}', snapshot_path=location) from exc

    try:
        result = _FileSnapshot({'.': 'directory:' + str(stat.S_IMODE(root.stat().st_mode))})
    except OSError as exc:
        raise HarnessError(f'无法核对目标目录: {exc}', snapshot_path='.') from exc
    regular_files = []
    total_regular_bytes = 0
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=traversal_failed):
        current = Path(directory)
        ignored_here = ignored if current == root else ignored - _SYNC_STAGING_DIRS
        dirs[:] = sorted(d for d in dirs if d not in ignored_here and not excluded(current / d))
        for name in list(dirs):
            link = Path(directory) / name
            rel = link.relative_to(root).as_posix()
            try:
                if _is_link(link):
                    result[rel] = 'symlink:' + os.readlink(link)
                    dirs.remove(name)
                else:
                    result[rel + '/'] = 'directory:' + str(stat.S_IMODE(link.stat().st_mode))
            except OSError as exc:
                raise HarnessError(f'无法核对目录 {rel}: {exc}', snapshot_path=rel) from exc
        for name in files:
            path = Path(directory) / name
            if path == root / '.git' or excluded(path):
                continue
            rel = path.relative_to(root).as_posix()
            try:
                st = path.lstat()
                if _is_link(path, st=st):
                    result[rel] = 'symlink:' + os.readlink(path)
                elif not stat.S_ISREG(st.st_mode):
                    raise HarnessError(f'工作区包含非常规特殊文件，无法安全快照: {rel}', snapshot_path=rel)
                else:
                    regular_files.append((rel, path, st))
                    raw_size = getattr(st, 'st_size', 0)
                    if isinstance(raw_size, int) and not isinstance(raw_size, bool):
                        total_regular_bytes += raw_size
            except OSError as exc:
                raise HarnessError(f'无法核对文件 {rel}: {exc}', snapshot_path=rel) from exc
    fast_file_threshold = _facade.resolve('_FAST_SNAPSHOT_FILE_THRESHOLD', _FAST_SNAPSHOT_FILE_THRESHOLD)
    fast_bytes_threshold = _facade.resolve('_FAST_SNAPSHOT_BYTES_THRESHOLD', _FAST_SNAPSHOT_BYTES_THRESHOLD)
    fast_dirty_limit = _facade.resolve('_FAST_SNAPSHOT_DIRTY_HASH_LIMIT', _FAST_SNAPSHOT_DIRTY_HASH_LIMIT)
    use_fast_stat = (
        bool(fast_stat)
        if fast_stat is not None
        else (len(regular_files) > fast_file_threshold or total_regular_bytes > fast_bytes_threshold)
    )
    result.git_state, dirty = _snapshot_git(root, include_dirty=use_fast_stat)
    for rel, path, st in regular_files:
        mode = stat.S_IMODE(st.st_mode)
        if use_fast_stat:
            result[rel] = _stat_file_fingerprint(st)
            key = rel.casefold() if os.name == 'nt' else rel
            if st.st_size > fast_dirty_limit or key not in dirty:
                continue
        try:
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        except OSError as exc:
            is_perm_unreadable = _unreadable_file_fingerprint(exc, st)
            unreadable = is_perm_unreadable if allow_unreadable else None
            if unreadable is None:
                raise HarnessError(
                    f'无法核对文件 {rel}: {exc}',
                    snapshot_path=rel,
                    unreadable_file=bool(is_perm_unreadable),
                ) from exc
            result[rel] = unreadable
            continue
        result[rel] = f'{result[rel]}:{digest}' if use_fast_stat else f'{digest}:{mode}'
    return result


def _scope_patterns(patterns):
    if patterns is None:
        return []
    if isinstance(patterns, str):
        patterns = [patterns]
    elif not isinstance(patterns, (list, tuple, set, frozenset)):
        raise HarnessError('--write-scope 必须为字符串或字符串列表')
    result = []
    for raw in patterns:
        if not isinstance(raw, str):
            raise HarnessError('--write-scope 元素必须为字符串')
        items = [part.strip() for part in raw.split(',')] if ',' in raw else [raw]
        for pattern in items:
            raw_norm = pattern.strip().replace('\\', '/')
            had_trailing_slash = raw_norm.endswith('/') and raw_norm != '/'
            if not raw_norm or raw_norm.startswith('/') or ':' in raw_norm or '..' in raw_norm.split('/'):
                raise HarnessError('--write-scope 必须使用目标目录内的相对路径或通配符')
            normalized = posixpath.normpath(raw_norm)
            if normalized == '.':
                raise HarnessError('--write-scope 不可为空路径')
            result.append(normalized + '/*' if had_trailing_slash else normalized)
    return result


def _expand_globstar_variants(pat):
    variants = {pat}
    pending = [pat]
    while pending:
        cur = pending.pop()
        nexts = set()
        idx = 0
        while True:
            pos = cur.find('/**/', idx)
            if pos < 0:
                break
            nexts.add(cur[:pos] + '/' + cur[pos + 4:])
            idx = pos + 1
        if cur.startswith('**/'):
            nexts.add(cur[3:])
        if cur.endswith('/**'):
            nexts.add(cur[:-3])
            nexts.add(cur[:-2] + '*')
        for cand in nexts - variants:
            variants.add(cand)
            pending.append(cand)
    return variants


def _scope_matches(path, scopes, casefold=False, *, file_only_scopes=None):
    def key(value):
        return value.casefold() if (casefold or os.name == 'nt') else value

    target = key(path.rstrip('/'))
    for pattern in scopes:
        pat = key(pattern)
        variants = _expand_globstar_variants(pat)
        if any(fnmatch.fnmatchcase(target, cand) for cand in variants):
            return True
        if pat.endswith('/*') and target == pat[:-2]:
            return True
        if (not any(ch in pattern for ch in '*?[]')
                and not (file_only_scopes and pat in file_only_scopes)
                and target.startswith(pat + '/')):
            return True
    return False


def _scope_subset_of(req_scopes, allowed_scopes, target_root=None):
    reqs = _scope_patterns(req_scopes)
    allows = _scope_patterns(allowed_scopes)
    if not reqs and not allows:
        return True
    if not reqs or not allows:
        return False
    root_path = Path(target_root) if target_root is not None else None

    def key(value):
        return value.casefold() if os.name == 'nt' else value

    def existing_type(pattern):
        if root_path is None:
            return None
        path = root_path
        try:
            for part in pattern.split('/'):
                path /= part
                attrs = path.lstat()
                if _is_link(path, st=attrs):
                    return None
        except OSError:
            return None
        return stat.S_IFMT(attrs.st_mode)

    def single_covered(req_pat, allow_pat):
        rk, ak = key(req_pat), key(allow_pat)
        if rk == ak or ak in ('*', '**'):
            return True
        if not any(ch in allow_pat for ch in '*?[]'):
            return rk.startswith(ak + '/') and existing_type(allow_pat) == stat.S_IFDIR
        subtree, _, tail = ak.rpartition('/')
        if tail in ('*', '**') and not any(ch in subtree for ch in '*?[]'):
            return rk == subtree or rk.startswith(subtree + '/')
        # 仅以现存普通文件匹配复合通配符。目录和缺失路径都可能产生子路径。
        return (not any(ch in req_pat for ch in '*?[]')
                and existing_type(req_pat) == stat.S_IFREG
                and _scope_matches(req_pat, [allow_pat]))

    return all(any(single_covered(r, a) for a in allows) for r in reqs)


def changed_files(before, after):
    changed = {path for path in set(before) | set(after) if before.get(path) != after.get(path)}
    # 文件变化已能代表其新建/删除的父目录；单独保留空目录或目录权限变化。
    return sorted(path for path in changed if not path.endswith('/')
                  or (path in before and path in after)
                  or not any(other != path and other.startswith(path) for other in changed))


def _snapshot_ignore_dirs_for(scopes=(), *, include_build=False):
    heads = [scope.split('/')[0] for scope in (scopes or ()) if scope]
    ignored = {
        d for d in _snapshot_ignored_dirs()
        if not any(
            d == h or (d != '.git' and (
                fnmatch.fnmatchcase(d.casefold(), h.casefold()) if os.name == 'nt' else fnmatch.fnmatchcase(d, h)
            ))
            for h in heads
        )
    }
    if include_build:
        ignored.discard('build')
    return ignored


def _is_external_harness_receipt(root, rel, state):
    from .observability import _open_regular_no_link

    if not isinstance(state, str) or state.startswith(('symlink:', 'unreadable:')):
        return False
    try:
        if _literal_input_path(rel) != rel:
            return False
        with os.fdopen(_open_regular_no_link(root / rel, os.O_RDONLY), 'rb') as source:
            opened = os.fstat(source.fileno())
            if opened.st_size > _HARNESS_RECEIPT_MAX_BYTES:
                return False
            data = source.read(_HARNESS_RECEIPT_MAX_BYTES + 1)
            current = os.fstat(source.fileno())
        current_stat = _stat_file_fingerprint(current)
        if len(data) != opened.st_size or current_stat != _stat_file_fingerprint(opened):
            return False
        # 只豁免事后快照所见的版本，防止把随后替换的回执用于解释先前文件。
        if state != current_stat:
            digest = hashlib.sha256(data).hexdigest()
            fingerprint = (
                f'{current_stat}:{digest}' if state.startswith('stat:')
                else f'{digest}:{stat.S_IMODE(current.st_mode)}'
            )
            if state != fingerprint:
                return False
        document = json.loads(data.decode('utf-8-sig'))
    except (HarnessError, OSError, ValueError, RecursionError):
        return False
    return (
        isinstance(document, dict)
        and isinstance(document.get('status'), str)
        and (
            isinstance(document.get('invocation'), dict)
            or isinstance(document.get('sanitized_invocation'), dict)
            or isinstance(document.get('streams'), list)
            or isinstance(document.get('completed_units'), list)
            or isinstance(document.get('history'), list)
        )
        and (
            (isinstance(document.get('schema_version'), int) and not isinstance(document.get('schema_version'), bool))
            or isinstance(document.get('delivery_outcome'), str)
            or isinstance(document.get('token_usage'), dict)
            or isinstance(document.get('token_usage_summary'), dict)
        )
    )


def _changes_report(
    before, root, scopes, readonly, *, ignore_dirs=None, ignore_patterns=None,
    check_git=False, out_after=None, allow_external_receipts=True, allow_unreadable=False,
):
    before_uses_stat = any(
        isinstance(val, str) and val.startswith('stat:')
        for key, val in (before or {}).items()
        if key != '.' and not key.endswith('/')
    )
    after = snapshot_files(
        root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns,
        fast_stat=before_uses_stat, allow_unreadable=allow_unreadable,
    )
    if out_after is not None:
        out_after.clear()
        out_after.update(after)
    if check_git:
        previous_git_state = getattr(before, 'git_state', None)
        if previous_git_state is False or previous_git_state != getattr(after, 'git_state', None):
            raise HarnessError('工作区 Git HEAD 或索引发生变化或无法核对')
    changes = changed_files(before, after)
    unreadable_changes = [
        path for path in changes
        if _is_unreadable_snapshot(before.get(path)) or _is_unreadable_snapshot(after.get(path))
    ]
    external_receipts = []
    if readonly:
        if allow_external_receipts and changes:
            root_path = Path(root)
            fold = os.name == 'nt' or root_path.as_posix().startswith('/mnt/')
            before_paths = {(key.casefold() if fold else key).rstrip('/') for key in before}
            external_receipts = [
                path for path in changes
                if path.endswith('.json')
                and (path.casefold() if fold else path) not in before_paths
                and _is_external_harness_receipt(root_path, path, after.get(path))
            ]
        receipt_paths = set(external_receipts)
        violations = [path for path in changes if path not in receipt_paths]
    elif not scopes:
        # 缺少显式写范围时，无法确认不可读变更已获授权。
        violations = list(unreadable_changes)
    else:
        before_files = {
            (k.casefold() if os.name == 'nt' else k)
            for k in (before or {})
            if k != '.' and not k.endswith('/')
        }
        before_dirs = {
            (k[:-1].casefold() if os.name == 'nt' else k[:-1])
            for k in (before or {})
            if k != '.' and k.endswith('/')
        }
        file_only_scopes = before_files - before_dirs
        violations = [path for path in changes if not _scope_matches(path, scopes, file_only_scopes=file_only_scopes)]
    report = {
        'changed_files': changes,
        'scope_violations': violations,
        'scope_check': 'post_execution_snapshot',
        'scope_notice': '需使用独立任务目录，快照无法区分并发写入来源，检查不自动回滚。',
    }
    if unreadable_changes:
        report['unreadable_changed_files'] = unreadable_changes
    if external_receipts:
        report['external_harness_receipts'] = external_receipts
    return report


def _safe_changes_report(
    before, root, scopes, readonly, *, ignore_dirs=None, ignore_patterns=None,
    check_git=False, out_after=None, allow_external_receipts=True, allow_unreadable=False,
):
    try:
        report = _changes_report(
            before, root, scopes, readonly, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns, check_git=check_git,
            out_after=out_after, allow_external_receipts=allow_external_receipts, allow_unreadable=allow_unreadable,
        )
        report['scope_verified'] = True
        return report
    except (HarnessError, OSError) as exc:
        details = getattr(exc, 'details', {}) or {}
        return {
            'changed_files': None,
            'scope_violations': [],
            'scope_check': 'unverified',
            'scope_verified': False,
            'scope_error': str(exc),
            'scope_error_path': details.get('snapshot_path'),
            **({'scope_error_unreadable': True} if details.get('unreadable_file') else {}),
        }


def _workspace_unchanged(before, root, ignore_dirs=None, ignore_patterns=None):
    if before is None:
        return False
    scope = _safe_changes_report(
        before, root, [], True, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns, check_git=True,
        allow_external_receipts=False,
    )
    return scope['scope_verified'] and not scope['changed_files']


def _enclosing_git_root(path):
    """若 path 位于某 Git 仓库子目录内，返回严格上级仓库根目录；否则返回 None。"""
    try:
        resolved = Path(path).expanduser().resolve()
    except OSError:
        return None
    cur = resolved.parent
    while cur and cur != cur.parent:
        if _is_link(cur):
            return None
        git_marker = cur / '.git'
        try:
            if git_marker.exists() and not _is_link(git_marker):
                return cur
        except OSError:
            return None
        cur = cur.parent
    return None


def estimate_tokens_from_bytes(num_bytes):
    return max(1, (num_bytes + 2) // 3) if num_bytes else 0


_TARGET_METRICS_MAX_FILES = 20000


def collect_target_files(target, skipped_files=None, *, verify_readable=True, respect_agentignore=False, max_files=None):
    target = target.resolve()
    skipped = skipped_files if skipped_files is not None else []
    patterns = read_agentignore_patterns(target) if (respect_agentignore and target.is_dir()) else []

    def _excluded_by_agentignore(path):
        if not patterns:
            return False
        rel = path.relative_to(target).as_posix()
        if rel == '.agentignore':
            return False
        return any(fnmatch.fnmatchcase(rel, pat) or rel.split('/')[0] == pat for pat in patterns)

    candidates = [target] if target.is_file() else []
    blobs_dir = target / 'blobs'
    manifest_file = target / 'manifest.json'
    is_replay_packet = (
        target.is_dir()
        and manifest_file.is_file()
        and not _is_link(manifest_file)
        and blobs_dir.is_dir()
        and not _is_link(blobs_dir)
    )
    resolved_blobs_dir = blobs_dir.resolve() if is_replay_packet else None
    if target.is_dir():
        for root, dirs, files in os.walk(target):
            dirs[:] = sorted(
                d for d in dirs
                if d not in IGNORED_DIRS
                and (d == '.github' or not d.startswith('.'))
                and not _excluded_by_agentignore(Path(root) / d)
            )
            for name in list(dirs):
                directory = Path(root) / name
                if _is_link(directory):
                    skipped.append({'file': directory.relative_to(target).as_posix(), 'reason': 'directory_link'})
                    dirs.remove(name)
            in_packet_blobs = resolved_blobs_dir is not None and Path(root).resolve() == resolved_blobs_dir
            for name in sorted(files):
                is_packet_blob = in_packet_blobs and bool(re.fullmatch(r'[0-9a-f]{64}', name))
                if not is_packet_blob and Path(name).suffix.lower() not in SOURCE_EXTENSIONS and name not in NAMED_TEXT_FILES:
                    continue
                cand = Path(root) / name
                if _excluded_by_agentignore(cand):
                    continue
                candidates.append(cand)
                if max_files is not None and len(candidates) >= max_files:
                    break
            if max_files is not None and len(candidates) >= max_files:
                break
    records = []
    for path in candidates:
        rel = path.name if target.is_file() else path.relative_to(target).as_posix()
        if _is_link(path):
            skipped.append({'file': rel, 'reason': 'symbolic_link'})
            continue
        try:
            st = path.lstat()
            if not stat.S_ISREG(st.st_mode):
                skipped.append({'file': rel, 'reason': 'special_file'})
                continue
            size = st.st_size
            if verify_readable:
                with path.open('rb') as stream:
                    stream.read(1)
        except OSError as exc:
            skipped.append({'file': rel, 'reason': 'unreadable', 'detail': str(exc)})
            continue
        if not size:
            skipped.append({'file': rel, 'reason': 'empty_file'})
            continue
        records.append({'path': path, 'rel_path': rel, 'bytes': size, 'tokens': estimate_tokens_from_bytes(size)})
    return records


def _normalize_rel_file(file_str, target_dir):
    cleaned = file_str.strip().replace('\\', '/')
    if _is_posix() and re.match(r'^(?:[A-Za-z]:/|//)', cleaned) and shutil.which('wslpath'):
        try:
            cleaned = _wsl_path(cleaned, windows=False)
        except HarnessError:
            pass
    candidate = Path(cleaned)
    # 无法映射的 Windows 绝对路径必须原样交给范围核对，不能伪装成相对路径。
    if not candidate.is_absolute() and ntpath.isabs(cleaned):
        return cleaned
    try:
        root = target_dir.resolve()
        absolute = candidate if candidate.is_absolute() else root / candidate
        return absolute.resolve().relative_to(root).as_posix()
    except (OSError, RuntimeError, ValueError):
        return posixpath.normpath(cleaned)


def _build_audit_prompt(unit, focus):
    files = '\n'.join('- ' + path for path in unit['files'])
    return ('在当前目录按指定范围只读审查，给出文件和真实行号。不要修改文件，严禁在目标工作目录外创建或改动任何文件或目录（含严禁 git worktree add），且不要另行调用本编排器。\n重点: '
            + (focus or '物理守恒、边界条件、数值稳定性及代码一致性')
            + '\n分级标准: 仅将具有明确触发或复现链路的实质缺陷标为 critical/high（阻断级），其余细节与风格建议标为 medium/low（参考级），不借极端假想反复打回。\n计划文件清单:\n'
            + files
            + '\n按 JSON Schema 返回发现，read_files 列出已读取文件，unread_files 逐文件说明未完成的原因。')


def _audit_estimate(files, file_tokens, focus, interop=False):
    prompt = _build_audit_prompt({'files': files}, focus)
    schema_bytes = len(json.dumps(AUDIT_JSON_SCHEMA, ensure_ascii=False).encode('utf-8'))
    interop_bytes = len(STAGED_PROMPT_SUFFIX.encode('utf-8')) if interop else 0
    overhead = estimate_tokens_from_bytes(len(prompt.encode('utf-8')) + schema_bytes + interop_bytes)
    return {'estimated_file_tokens': file_tokens, 'estimated_prompt_tokens': overhead,
            'estimated_tokens': file_tokens + overhead}


def build_shards(file_records, max_shard_tokens, *, input_budget=None, focus='', interop=False):
    if max_shard_tokens <= 0:
        raise HarnessError('分片预算必须为正数')
    budget = input_budget if input_budget is not None else max_shard_tokens
    soft = min(max_shard_tokens, budget)
    shards, files, file_tokens = [], [], 0
    base_bytes = len(_build_audit_prompt({'files': []}, focus).encode('utf-8'))
    base_bytes += len(json.dumps(AUDIT_JSON_SCHEMA, ensure_ascii=False).encode('utf-8'))
    if interop:
        base_bytes += len(STAGED_PROMPT_SUFFIX.encode('utf-8'))
    path_bytes = 0
    for record in file_records:
        name = record['rel_path']
        size = len(('- ' + name).encode('utf-8'))
        if record['tokens'] + estimate_tokens_from_bytes(base_bytes + size) > budget:
            raise HarnessError(f'单文件与审查提示词超出输入预算: {name}')
        combined = file_tokens + record['tokens'] + estimate_tokens_from_bytes(base_bytes + path_bytes + size + bool(files))
        if files and combined > soft:
            shards.append({'shard_id': len(shards) + 1, 'files': files, **_audit_estimate(files, file_tokens, focus, interop)})
            files, file_tokens, path_bytes = [], 0, 0
        path_bytes += size + bool(files)
        files.append(name)
        file_tokens += record['tokens']
    if files:
        shards.append({'shard_id': len(shards) + 1, 'files': files, **_audit_estimate(files, file_tokens, focus, interop)})
    return shards


def _budget_for_spec(backends, spec):
    return resolve_execution_profile(backends, spec, kind='audit')['capacity']['input_budget_tokens']


def _same_backend_heterogeneous_right(prefix, left_spec, backends, prompt_text='', *, ignore_cooldown=False):
    if prefix != 'agy' or _extract_prompt_model_hint(prompt_text):
        return None
    if not _peer_auto_ready(backends, 'agy', ignore_cooldown=ignore_cooldown):
        return None
    agy_rules = _catalog_rules('agy')
    pair_tags = list(dict.fromkeys([
        *(str(t).strip().lower() for t in (agy_rules.get('deep_families') or ()) if str(t).strip()),
        *(str(t).strip().lower() for t in (agy_rules.get('code_families') or ()) if str(t).strip()),
    ]))
    if len(pair_tags) < 2:
        return None
    try:
        left_prof = resolve_execution_profile(backends, left_spec, 'max', prompt_text, 'audit')
    except HarnessError:
        return None
    left_slug = str(left_prof.get('model') or '')
    if not left_slug or left_prof.get('execution_blocked_reason'):
        return None
    left_tokens = _tokens_lower(left_slug)
    for tag in pair_tags:
        if tag in left_tokens:
            continue
        alt_spec = f'agy:{tag}'
        try:
            alt_prof = resolve_execution_profile(backends, alt_spec, 'max', '', 'audit')
        except HarnessError:
            continue
        if (alt_prof.get('model') and not alt_prof.get('execution_blocked_reason')
                and alt_prof.get('spec') != left_prof.get('spec')):
            return alt_spec
    return None


def _audit_engines(backends, dual_blind, left_override, right_override, allow_unconfigured, caller, prompt_text='', *,
                   ignore_cooldown=False, isolation=''):
    negated = set(_extract_negated_backends(prompt_text))
    pos_backend = _extract_prompt_backend_hint(prompt_text)
    if pos_backend and pos_backend not in negated:
        negated.update(peer for peer in ('agy', 'codex', 'claude', 'dsh') if peer != pos_backend)
    if not left_override and caller == 'caller' and not pos_backend:
        available = [name for name in ('codex', 'agy', 'claude', 'dsh')
                     if name not in negated
                     and _isolation_supports_backend(name, isolation)
                     and _peer_auto_ready(backends, name, ignore_cooldown=ignore_cooldown)]
        if not available:
            if allow_unconfigured:
                return None, None
            if isolation:
                raise HarnessError(f'隔离模式 {isolation} 下未发现兼容且已就绪的后端')
            raise HarnessError('未发现已就绪的 agy、codex、claude 或 dsh 后端')
        left_override = available[0] + ':default'
    left = choose_engine(backends, caller, left_override, prompt_text, ignore_cooldown=ignore_cooldown, isolation=isolation)
    right = None
    if dual_blind:
        name, _ = _engine_parts(left)
        candidates = [peer for peer in ('agy', 'codex', 'claude', 'dsh')
                      if peer != name and peer not in negated and _isolation_supports_backend(peer, isolation)]
        ready_other = next((peer for peer in candidates if _peer_auto_ready(backends, peer, ignore_cooldown=ignore_cooldown)), None)
        if not right_override and ready_other is None:
            same_het = _same_backend_heterogeneous_right(
                name, left, backends, prompt_text, ignore_cooldown=ignore_cooldown,
            )
            if same_het:
                return left, same_het
        if not right_override and not candidates:
            if isolation:
                raise HarnessError(f'隔离模式 {isolation} 下仅有单一兼容后端且无同端异构双模型，请加 --single 或调整 --isolation')
            raise HarnessError('提示词已限定单一候选后端且该端无异构双模型，请加 --single 或允许跨端双路审查')
        other = ready_other or (candidates[0] if candidates else ('agy' if name == 'codex' else 'codex'))
        right_prompt = prompt_text if (right_override or '').strip().lower().startswith('role:') else ''
        right = choose_engine(backends, caller, right_override or other + ':default', right_prompt,
                              ignore_cooldown=ignore_cooldown, isolation=isolation)
        if left == right:
            raise HarnessError('双路审查需要两个不同引擎或显式模型')
    return left, right


def select_audit_plan(total_tokens, file_records, backends, strategy='auto', dual_blind=True,
                      left_override='', right_override='', shard_tokens=None, allow_unconfigured=False, caller='caller',
                      *, focus='', profiles=None, engines=None):
    if shard_tokens is None:
        shard_tokens = _positive_int(_headless_tunables().get('default_shard_tokens')) or 120_000
    requested_strategy = strategy
    if strategy == 'whole-1m':
        strategy = 'single-pass'
    left, right = engines if engines is not None else _audit_engines(
        backends, dual_blind, left_override, right_override, allow_unconfigured, caller, focus)
    if not left:
        return {'mode': 'unconfigured', 'caller': caller, 'handoff_to_caller': True,
                'total_files': len(file_records), 'total_estimated_tokens': total_tokens,
                'left_engine': None, 'right_engine': None, 'left_units': [], 'right_units': [],
                'skipped_files': [], 'execution_profiles': {}, 'notice': '未发现已就绪的四端后端，当前只提供未就绪计划。'}
    if profiles is None:
        tier, _ = select_task_tier(kind='audit', text=focus)
        paths = [record['rel_path'] for record in file_records]
        estimated = _audit_estimate(paths, total_tokens, focus)['estimated_tokens']
        profiles = {}
        for side, spec in (('left', left), ('right', right)):
            if spec:
                profiles[side] = resolve_execution_profile(backends, spec, tier, focus, 'audit', estimated)
    if right and profiles['left']['model'] and profiles['left']['spec'] == profiles['right']['spec']:
        raise HarnessError('双路选路最终指向同一个模型；请为其中一路指定其他模型。')
    plan = {'mode': strategy, 'requested_strategy': requested_strategy, 'caller': caller, 'handoff_to_caller': True,
            'total_files': len(file_records), 'total_estimated_tokens': total_tokens,
            'dual_blind': bool(right), 'left_engine': left, 'right_engine': right, 'skipped_files': [],
            'execution_profiles': profiles, 'soft_shard_target_tokens': shard_tokens,
            'coverage_notice': '清单是计划覆盖范围，实际读取完整性仍由回执与证据核实。',
            'budget_notice': '按每 3 字节约 1 token 估算文件、审查提示词、清单与 JSON Schema，另保留策略余量；不表示分词器实测容量。',
            'independence_notice': '不同进程独立审查，模型家族及错误独立性尚未验证。'}
    all_files = [record['rel_path'] for record in file_records]
    whole = strategy != 'sharded'
    for side, spec in (('left', left), ('right', right)):
        units_key = side + '_units'
        plan[units_key] = []
        if not spec:
            continue
        profile = profiles[side]
        cap = profile['capacity']['input_budget_tokens']
        interop = profile['execution_environment']['windows_interop']
        all_estimate = _audit_estimate(all_files, total_tokens, focus, interop)
        if strategy != 'sharded' and all_estimate['estimated_tokens'] <= cap:
            plan[units_key] = [{'shard_id': 1, 'files': all_files, **all_estimate, 'single_pass_planned': True}]
            continue
        whole = False
        if strategy == 'single-pass':
            raise HarnessError(f'{spec} 文件与提示词超出单次预算，请选择 sharded 或调整有依据的预算。',
                               execution_profile=profile, **all_estimate)
        usable = []
        for record in file_records:
            estimate = _audit_estimate([record['rel_path']], record['tokens'], focus, interop)
            if estimate['estimated_tokens'] > cap:
                plan['skipped_files'].append({'file': record['rel_path'], 'engine': spec, 'side': side,
                                             'reason': 'over_input_budget', **estimate, 'budget_tokens': cap})
            else:
                usable.append(record)
        plan[units_key] = [{**unit, 'single_pass_planned': False,
                            'exceeds_soft_shard_target': unit['estimated_tokens'] > shard_tokens}
                           for unit in build_shards(usable, shard_tokens, input_budget=cap, focus=focus, interop=interop)]
    plan['mode'] = 'single-pass' if whole else 'sharded'
    if not whole:
        plan['coverage_notice'] += ' 跨分片依赖未在同一个上下文内联合核查。'
    if requested_strategy == 'whole-1m':
        plan['deprecation_notice'] = 'whole-1m 兼容映射至 single-pass，不表示百万 token 或无压缩能力。'
    return plan


def merge_blind_findings(left_findings, right_findings, left_engine, right_engine, target_dir, line_tolerance=None):
    """按相近行号组织候选发现，同一位置的意见仍需当前总控核实。"""
    if line_tolerance is None:
        line_tolerance = _positive_int(_headless_tunables().get('consensus_line_tolerance')) or 8
    ranks = {'critical': 4, 'high': 3, 'medium': 2, 'low': 1}
    left = [{**item, 'file': _normalize_rel_file(item['file'], target_dir)} for item in left_findings]
    right = [{**item, 'file': _normalize_rel_file(item['file'], target_dir)} for item in right_findings]
    matched = set()
    consensus, singles = [], []
    for item in left:
        hit = None
        if right_engine:
            for index, other in enumerate(right):
                if (index not in matched and item['file'] == other['file']
                        and item['line_start'] - line_tolerance <= other['line_end']
                        and other['line_start'] - line_tolerance <= item['line_end']):
                    hit = index
                    break
        if hit is None:
            singles.append({**item, 'reported_by': [left_engine], 'independently_verified': False})
            continue
        matched.add(hit)
        other = right[hit]
        consensus.append({**item, 'line_start': min(item['line_start'], other['line_start']),
                          'line_end': max(item['line_end'], other['line_end']),
                          'severity': max((item['severity'], other['severity']), key=lambda level: ranks[level]),
                          'severity_divergent': item['severity'] != other['severity'],
                          'r6_verification_required': True,
                          'reported_by': [left_engine, right_engine], 'left_description': item['description'],
                          'right_description': other['description'], 'left_finding': item, 'right_finding': other,
                          'match_basis': 'location_overlap_only', 'independently_verified': False})
    singles.extend({**item, 'reported_by': [right_engine], 'independently_verified': False,
                    'r6_verification_required': True}
                   for i, item in enumerate(right) if i not in matched)
    for item in singles:
        item.setdefault('r6_verification_required', True)
    key = lambda item: (-ranks[item['severity']], item['file'], item['line_start'])
    return {'consensus_findings': sorted(consensus, key=key), 'single_source_findings': sorted(singles, key=key)}


_facade.wrap_module_functions(globals())



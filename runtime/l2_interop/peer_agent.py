#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五端跨端协作命令行入口（Python 3.14 标准库）。

核心行为：
1. --card 生成零上下文离线临时 HTML 选型卡，stdout 严格小于 200 字节；
2. 单层防递归（UGUARD_PEER_DEPTH=1），启动前预检可执行文件、工作目录与凭据就绪态；
3. 子进程原始 stream-json 写入独立日志，不向调用方 stdout 输出原始流，最终答复完整保存不截断；
4. 超时或中断时跨平台级联回收进程树；遇配额耗尽或凭据缺失立即终止子进程；
5. 后台调用使用各端的临时会话机制，DSH、Antigravity 与 OpenCode 的清理结果单独记入回执。
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import datetime
import errno
import json
import math
import os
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
import uuid
from pathlib import Path
from typing import Any, Sequence

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if not __package__ and (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file():
    if str(_SCRIPTS.parent.parent) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l2_interop import catalog, select_card, slice_budget
    from runtime.l2_interop.peer_overlays import (
        _CMD_META_RE, _DSH_CLEAN_ISOLATION_PLUGINS, _DSH_SKILL_PLUGINS, _DSH_SUBAGENT_PLUGINS,
        _FORBIDDEN_YAML_BREAK_CHARS, _NPM_SHIM_ALLOWED_SET_RE,
        _NPM_SHIM_SCRIPT_RE, _NPM_SHIM_SET_LINE_RE, _OPENCODE_ALLOWED_READ_ALLOWS, _OPENCODE_CLEAN_ENV_FLAGS,
        _OPENCODE_PERMISSION_KEYS, _OPENCODE_PERMISSION_TOP_DENIES, _OPENCODE_READONLY_ENV_FLAGS,
        _OPENCODE_REQUIRED_READ_DENIES, _SAFE_CODEX_EFFORT_ARG_RE, _build_opencode_env_overlay,
        _build_opencode_mcp_disable_overlay, _check_opencode_card, _is_batch_wrapper,
        _opencode_agent_card_present, _parse_opencode_frontmatter, _parse_yaml_scalar, _prepare_stdin_payload,
        _resolve_npm_cmd_shim, _split_yaml_mapping_line, _strip_yaml_comment, _validate_batch_argv,
        build_command, build_dsh_patch_overlay, build_opencode_readonly_overlay, format_opencode_model_selector,
    )
    from runtime.l2_interop.peer_stream import (
        PRESETS, _AGY_COMPACT_TOKENS, _AGY_TERMINAL_ALL_STATUSES, _AGY_TERMINAL_ERR_STATUSES,
        _AGY_TERMINAL_OK_STATUSES, _BoundedLineBuffer, _CLAUDE_COMPACT_SUBTYPES, _CODEX_BENIGN_ERROR_PREFIXES,
        _CODEX_ITEM_COMPACT_TYPES, _CODEX_PAYLOAD_COMPACT_TYPES, _CODEX_TOOL_ITEM_TYPES,
        _CODEX_TOOL_PAYLOAD_TYPES, _CODEX_TOP_COMPACT_TYPES, _CURLY_QUOTE_TRANSLATION, _DIAG_CLI_SECRET_ARG_RE,
        _DIAG_EXPECT_SEND_RE, _DIAG_PASSWD_KV_RE, _DIAG_URL_CREDS_RE, _DIAG_YA29_RE, _DSH_COMPACT_TYPES,
        _EXPLICIT_BALANCE_RE, _MAX_BUFFERED_STDERR_BYTES, _MAX_BUFFERED_STDOUT_BYTES,
        _NESTED_TOOL_OUTPUT_BLOCK_TYPES, _NON_RETRYABLE_ERROR_CODES, _OPENCODE_SESSION_ID_RE,
        _OPENCODE_TOP_COMPACT_TYPES, _POLLUTED_EVENT_KINDS, _POLLUTED_ROLES, _QUOTA_AUTH_ERROR_CODES,
        _STOP_ERROR_PATTERNS, _TOOL_ONLY_EVENT_KINDS, _UUID_RE, _classify_error_object_stop_code,
        _classify_structured_error_type, _client_records, _collect_denied_actions, _compute_receipt_verdict,
        _confirmed_settings, _detect_stop_error, _ensure_receipt_contract, _extract_agy_conversation_id,
        _extract_error_detail_from_obj, _extract_http_status_code, _extract_opencode_session_id,
        _extract_stream_info, _failed_client_record, _finalize_stream_telemetry, _is_agy_flat_terminal_obj,
        _is_benign_codex_error, _is_non_terminal_retry_event, _mask_quoted_or_plain_kv, _match_stop_error_text,
        _new_telemetry_state, _nonneg_int, _normalize_contract_exit_code, _normalize_quotes,
        _observe_client_settings, _observe_stream_telemetry, _parse_http_code, _record_step_tokens,
        _record_terminal_fallback_tokens, _redact_diagnostic_text, apply_preset, evaluate_stream_telemetry,
    )
    from runtime.l2_interop.peer_worktree import (
        _GIT_HASH_MAX_BYTES, _GIT_HIDDEN_HASH_MAX_BYTES, _GIT_IGNORED_EXACT_MAX_BYTES, _GitHeadState,
        _GitIndexEntries, _GitSnapshot, _IgnoredBaseline, _build_own_receipt_exclusions,
        _capture_dirty_file_backups, _capture_ignored_baseline, _cleanup_empty_ancestors, _directory_baseline,
        _diff_git_ignored, _exec_verify_subprocess, _find_modified_ignored_files, _find_out_of_scope_files,
        _git_head_state, _git_ignored_entries, _git_index_entries, _git_paths_changed_since_head, _git_refs_map,
        _git_worktree_snapshot, _index_identity, _is_excluded_receipt_relpath, _is_gitignore_relpath,
        _local_state_receipt_dir, _normalize_allow_write_globs, _normalize_git_relpath, _prune_receipt_dir,
        _receipt_dir, _resolve_git_root, _rollback_changed_files, _same_nt_file,
    )
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    if _exc.__traceback__.tb_next is not None:
        raise
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import core  # type: ignore[no-redef]
    import catalog
    import select_card
    import slice_budget
    from peer_overlays import (
        _CMD_META_RE, _DSH_CLEAN_ISOLATION_PLUGINS, _DSH_SKILL_PLUGINS, _DSH_SUBAGENT_PLUGINS,
        _FORBIDDEN_YAML_BREAK_CHARS, _NPM_SHIM_ALLOWED_SET_RE,
        _NPM_SHIM_SCRIPT_RE, _NPM_SHIM_SET_LINE_RE, _OPENCODE_ALLOWED_READ_ALLOWS, _OPENCODE_CLEAN_ENV_FLAGS,
        _OPENCODE_PERMISSION_KEYS, _OPENCODE_PERMISSION_TOP_DENIES, _OPENCODE_READONLY_ENV_FLAGS,
        _OPENCODE_REQUIRED_READ_DENIES, _SAFE_CODEX_EFFORT_ARG_RE, _build_opencode_env_overlay,
        _build_opencode_mcp_disable_overlay, _check_opencode_card, _is_batch_wrapper,
        _opencode_agent_card_present, _parse_opencode_frontmatter, _parse_yaml_scalar, _prepare_stdin_payload,
        _resolve_npm_cmd_shim, _split_yaml_mapping_line, _strip_yaml_comment, _validate_batch_argv,
        build_command, build_dsh_patch_overlay, build_opencode_readonly_overlay, format_opencode_model_selector,
    )
    from peer_stream import (
        PRESETS, _AGY_COMPACT_TOKENS, _AGY_TERMINAL_ALL_STATUSES, _AGY_TERMINAL_ERR_STATUSES,
        _AGY_TERMINAL_OK_STATUSES, _BoundedLineBuffer, _CLAUDE_COMPACT_SUBTYPES, _CODEX_BENIGN_ERROR_PREFIXES,
        _CODEX_ITEM_COMPACT_TYPES, _CODEX_PAYLOAD_COMPACT_TYPES, _CODEX_TOOL_ITEM_TYPES,
        _CODEX_TOOL_PAYLOAD_TYPES, _CODEX_TOP_COMPACT_TYPES, _CURLY_QUOTE_TRANSLATION, _DIAG_CLI_SECRET_ARG_RE,
        _DIAG_EXPECT_SEND_RE, _DIAG_PASSWD_KV_RE, _DIAG_URL_CREDS_RE, _DIAG_YA29_RE, _DSH_COMPACT_TYPES,
        _EXPLICIT_BALANCE_RE, _MAX_BUFFERED_STDERR_BYTES, _MAX_BUFFERED_STDOUT_BYTES,
        _NESTED_TOOL_OUTPUT_BLOCK_TYPES, _NON_RETRYABLE_ERROR_CODES, _OPENCODE_SESSION_ID_RE,
        _OPENCODE_TOP_COMPACT_TYPES, _POLLUTED_EVENT_KINDS, _POLLUTED_ROLES, _QUOTA_AUTH_ERROR_CODES,
        _STOP_ERROR_PATTERNS, _TOOL_ONLY_EVENT_KINDS, _UUID_RE, _classify_error_object_stop_code,
        _classify_structured_error_type, _client_records, _collect_denied_actions, _compute_receipt_verdict,
        _confirmed_settings, _detect_stop_error, _ensure_receipt_contract, _extract_agy_conversation_id,
        _extract_error_detail_from_obj, _extract_http_status_code, _extract_opencode_session_id,
        _extract_stream_info, _failed_client_record, _finalize_stream_telemetry, _is_agy_flat_terminal_obj,
        _is_benign_codex_error, _is_non_terminal_retry_event, _mask_quoted_or_plain_kv, _match_stop_error_text,
        _new_telemetry_state, _nonneg_int, _normalize_contract_exit_code, _normalize_quotes,
        _observe_client_settings, _observe_stream_telemetry, _parse_http_code, _record_step_tokens,
        _record_terminal_fallback_tokens, _redact_diagnostic_text, apply_preset, evaluate_stream_telemetry,
    )
    from peer_worktree import (
        _GIT_HASH_MAX_BYTES, _GIT_HIDDEN_HASH_MAX_BYTES, _GIT_IGNORED_EXACT_MAX_BYTES, _GitHeadState,
        _GitIndexEntries, _GitSnapshot, _IgnoredBaseline, _build_own_receipt_exclusions,
        _capture_dirty_file_backups, _capture_ignored_baseline, _cleanup_empty_ancestors, _directory_baseline,
        _diff_git_ignored, _exec_verify_subprocess, _find_modified_ignored_files, _find_out_of_scope_files,
        _git_head_state, _git_ignored_entries, _git_index_entries, _git_paths_changed_since_head, _git_refs_map,
        _git_worktree_snapshot, _index_identity, _is_excluded_receipt_relpath, _is_gitignore_relpath,
        _local_state_receipt_dir, _normalize_allow_write_globs, _normalize_git_relpath, _prune_receipt_dir,
        _receipt_dir, _resolve_git_root, _rollback_changed_files, _same_nt_file,
    )

core.ensure_utf8_stdio()

_preflight_slice_files = slice_budget.preflight_slice_files
_evaluate_slice_budget = slice_budget.evaluate_slice_budget
_DEFAULT_SLICE_LIMIT = slice_budget.DEFAULT_MAX_RAW_UTF8_BYTES
_AUDIT_SLICE_LIMIT = slice_budget.AUDIT_MAX_RAW_UTF8_BYTES


def _eval_slice_budget_check(
    prompt: str,
    *,
    effective_net_window_tokens: int,
    audit_mode: bool,
    fanout: int,
    slice_files: Sequence[str | Path] | None,
    cwd: Path,
) -> dict[str, Any]:
    return _evaluate_slice_budget(
        prompt, effective_net_window_tokens=effective_net_window_tokens, audit_mode=audit_mode,
        fanout=fanout, slice_files=slice_files, cwd=cwd,
    )


_MAX_VERIFY_OUTPUT_BYTES = 64 * 1024

_VERIFY_CMD_TIMEOUT_SEC = 120.0


class _SignalInterrupt(BaseException):
    """捕获外层温和终止信号（SIGTERM 或 SIGBREAK），确保走完 finally 会话清理与终态回执写入。"""

    def __init__(self, signum: int) -> None:
        super().__init__(f"terminated by signal {signum}")
        self.signum = signum


def _parse_peer_depth(raw: str | None) -> int:
    """Fail-closed 解析跨端调用嵌套深度：空值或 0 返回 0，正整数返回原值，非法或负值按 1 阻断。"""
    val = (raw or "").strip()
    if not val:
        return 0
    try:
        num = int(val, 10)
    except ValueError:
        return 1
    if num == 0:
        return 0
    return num if num > 0 else 1


def _win_taskkill_exe() -> str:
    sys_root = Path(os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows")
    cand = sys_root / "System32" / "taskkill.exe"
    return str(cand) if cand.is_file() else "taskkill.exe"


def terminate_process_tree(pid: int) -> None:
    if not isinstance(pid, int) or pid <= 0:
        return
    if sys.platform == "win32":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                [_win_taskkill_exe(), "/F", "/T", "/PID", str(pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5.0,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    else:
        try:
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGTERM) if pgid == pid else os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(pid, signal.SIGTERM)
        except OSError:
            pass


def _attach_win_job(proc: subprocess.Popen[Any]) -> None:
    """尝试把 Windows 子进程加入作业对象。系统拒绝挂载时保留进程树清理路径。"""
    if sys.platform != "win32":
        return
    raw_h = getattr(proc, "_handle", None)
    if raw_h is None:
        return
    try:
        import ctypes
        from ctypes import wintypes

        class _IoCounters(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_job = k32.CreateJobObjectW
        create_job.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        create_job.restype = wintypes.HANDLE
        set_info = k32.SetInformationJobObject
        set_info.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        set_info.restype = wintypes.BOOL
        assign_job = k32.AssignProcessToJobObject
        assign_job.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        assign_job.restype = wintypes.BOOL
        close_h = k32.CloseHandle
        close_h.argtypes = (wintypes.HANDLE,)
        close_h.restype = wintypes.BOOL

        h_job = create_job(None, None)
        if not h_job:
            return
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not set_info(h_job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            close_h(h_job)
            return
        if not assign_job(h_job, wintypes.HANDLE(int(raw_h))):
            close_h(h_job)
            return
        setattr(proc, "_uguard_win_job", int(h_job))
    except Exception:
        return


def _close_win_job(proc: subprocess.Popen[Any] | None, *, terminate: bool = False) -> None:
    if sys.platform != "win32" or proc is None:
        return
    h_val = getattr(proc, "_uguard_win_job", None)
    if not h_val:
        return
    setattr(proc, "_uguard_win_job", None)
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        term_job = k32.TerminateJobObject
        term_job.argtypes = (wintypes.HANDLE, wintypes.UINT)
        term_job.restype = wintypes.BOOL
        close_h = k32.CloseHandle
        close_h.argtypes = (wintypes.HANDLE,)
        close_h.restype = wintypes.BOOL
        h_job = wintypes.HANDLE(int(h_val))
        if terminate:
            term_job(h_job, 1)
        close_h(h_job)
    except Exception:
        return


def _kill_and_reap(proc: subprocess.Popen[str]) -> None:
    pgid: int | None = None
    if os.name == "posix":
        try:
            pgid = os.getpgid(proc.pid)
        except (OSError, ProcessLookupError):
            pgid = proc.pid
    # Windows 包装器可能在加入作业对象前派生子进程。先沿仍存活的父进程回收整棵树，
    # 再关闭作业对象，否则会失去查找早期子进程的入口，遗留的管道写端也会阻塞读取。
    try:
        terminate_process_tree(proc.pid)
    finally:
        _close_win_job(proc, terminate=True)
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            proc.kill()
        if os.name == "posix" and pgid == proc.pid:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(pgid, signal.SIGKILL)
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            proc.wait(timeout=2.0)
    else:
        if os.name == "posix" and pgid == proc.pid:
            # 即使首进程已响应 SIGTERM 退出，仍向进程组补发 SIGKILL 回收滞留孙进程
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(pgid, signal.SIGKILL)


def _close_process_io(proc: subprocess.Popen[str] | None, *threads: threading.Thread | None) -> None:
    """线程启动中断时仍须释放全部管道。未启动的线程不能调用 join。"""
    if proc is None:
        return
    try:
        if proc.poll() is None:
            _kill_and_reap(proc)
    finally:
        _close_win_job(proc, terminate=True)
        try:
            for thread in threads:
                if thread is not None and thread.ident is not None:
                    thread.join(timeout=1.0)
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    with contextlib.suppress(OSError, ValueError, RuntimeError, BufferError):
                        stream.close()


def _run_cleanup_command(
    clean_cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
) -> bool:
    """以独立会话启动临时会话清理子进程，超时或异常时级联回收整个清理进程树。"""
    cproc: subprocess.Popen[str] | None = None
    try:
        _validate_batch_argv(clean_cmd, allow_dry_placeholder=False)
        cproc = subprocess.Popen(
            clean_cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=(os.name != "nt"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
        _attach_win_job(cproc)
        rc = cproc.wait(timeout=timeout)
        return rc == 0
    except subprocess.TimeoutExpired:
        if cproc is not None:
            _kill_and_reap(cproc)
        return False
    except (OSError, ValueError, subprocess.SubprocessError):
        if cproc is not None and cproc.poll() is None:
            _kill_and_reap(cproc)
        return False
    finally:
        if cproc is not None and cproc.poll() is None:
            _kill_and_reap(cproc)
        _close_win_job(cproc, terminate=True)


def _sanitize_mcp_display_value(key: str, val: Any) -> Any:
    k_low = key.strip().lower()
    if k_low in ("environment", "env", "headers", "auth", "credentials", "oauth"):
        if isinstance(val, dict):
            return {str(ek): "<REDACTED>" for ek in val}
        return "<REDACTED>"
    if any(tok in k_low for tok in ("secret", "token", "password", "passwd", "apikey", "api_key", "authorization")):
        return "<REDACTED_KEY>"
    if k_low in ("url", "baseurl", "base_url", "endpoint") and isinstance(val, str):
        return _redact_diagnostic_text(catalog._redact_url(val), max_chars=512)
    if isinstance(val, str):
        s = catalog._CC_WSL_UNC_HOME_RE.sub("<USER_HOME>", val)
        s = catalog._CC_WIN_HOME_RE.sub("<USER_HOME>", s)
        s = catalog._CC_UNIX_HOME_RE.sub("<USER_HOME>", s)
        return _redact_diagnostic_text(s, max_chars=512) if s.strip() else s
    if isinstance(val, list):
        return [_sanitize_mcp_display_value(key, item) for item in val]
    if isinstance(val, dict):
        return {str(sk): _sanitize_mcp_display_value(str(sk), sv) for sk, sv in val.items()}
    return val


def _sanitize_opencode_overlay_for_display(overlay: dict[str, Any] | None) -> dict[str, Any] | None:
    """对 --dry-run 回显的 opencode_config_overlay 中 mcp.servers 字段执行敏感信息脱敏。"""
    if not isinstance(overlay, dict):
        return overlay
    out = copy.deepcopy(overlay)
    mcp_obj = out.get("mcp")
    if isinstance(mcp_obj, dict) and isinstance(mcp_obj.get("servers"), dict):
        sanitized_servers: dict[str, Any] = {}
        for sname, scfg in mcp_obj["servers"].items():
            if isinstance(scfg, dict):
                sanitized_servers[str(sname)] = {
                    str(k): _sanitize_mcp_display_value(str(k), v) for k, v in scfg.items()
                }
            else:
                sanitized_servers[str(sname)] = scfg
        out["mcp"] = {**mcp_obj, "servers": sanitized_servers}
    return out


def _run_verify_command(
    verify_cmd: str, *, cwd: Path, env: dict[str, str], timeout: float,
) -> tuple[int, str]:
    """在工作目录执行完工确定性自检命令，有界采集输出并脱敏，超时或中断时级联回收进程树且不阻塞于遗留孙进程。"""
    out_buf = _BoundedLineBuffer(_MAX_VERIFY_OUTPUT_BYTES)
    rc = _exec_verify_subprocess(
        verify_cmd, cwd=cwd, env=env, timeout=timeout, out_buf=out_buf,
        attach_job=_attach_win_job, close_job=lambda p: _close_win_job(p, terminate=True), kill_tree=_kill_and_reap,
    )
    non_empty = [ln.strip() for ln in out_buf.lines if ln.strip()]
    return rc, _redact_diagnostic_text(" | ".join(non_empty[-6:]) if non_empty else "", max_chars=240)


def _write_exclusive_json(target: Path, payload: dict[str, Any]) -> None:
    clean_target = core._ensure_safe_parent(target)
    if core.is_reparse_or_link(clean_target):
        raise ValueError(f"拒绝写入链接或重解析点目标: {clean_target}")
    clean_text = core.sanitize_surrogates(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    raw = clean_text.encode("utf-8")
    fs_target = core.win_fs_path(clean_target)
    fs_parent = core.win_fs_path(clean_target.parent)
    if os.path.lexists(fs_target):
        raise FileExistsError(errno.EEXIST, "目标文件已存在", str(clean_target))
    fs_tmp = fs_parent / f".excl_{uuid.uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    mode = 0o600 if os.name != "nt" else 0o666
    fd = os.open(fs_tmp, flags, mode)
    fp = None
    try:
        try:
            fp = os.fdopen(fd, "wb")
            try:
                fp.write(raw)
                fp.flush()
            finally:
                fp.close()
        except BaseException:
            if fp is None:
                with contextlib.suppress(OSError):
                    os.close(fd)
            raise
        if os.name == "nt":
            os.rename(fs_tmp, fs_target)
        else:
            linked = False
            try:
                os.link(fs_tmp, fs_target)
                linked = True
            except OSError as exc:
                if isinstance(exc, FileExistsError) or exc.errno == errno.EEXIST or os.path.lexists(fs_target):
                    raise FileExistsError(errno.EEXIST, "目标文件已存在", str(clean_target)) from exc
                try:
                    os.lstat(fs_target)
                except FileNotFoundError:
                    pass
                else:
                    raise FileExistsError(errno.EEXIST, "目标文件已存在", str(clean_target)) from exc
            if linked:
                deferred_sig: BaseException | None = None
                for _ in range(3):
                    try:
                        fs_tmp.unlink(missing_ok=True)
                        break
                    except (KeyboardInterrupt, _SignalInterrupt) as sig_exc:
                        deferred_sig = sig_exc
                    except OSError:
                        break
                if deferred_sig is not None:
                    raise deferred_sig
            else:
                os.replace(fs_tmp, fs_target)
    finally:
        fin_deferred: BaseException | None = None
        for _ in range(3):
            try:
                fs_tmp.unlink(missing_ok=True)
                break
            except (KeyboardInterrupt, _SignalInterrupt) as sig_exc:
                fin_deferred = sig_exc
            except OSError:
                break
        if fin_deferred is not None:
            raise fin_deferred


def _safe_write_terminal_receipt(primary_json: Path, payload: dict[str, Any], *, work_dir: Path) -> Path:
    """写入终态 JSON 回执；遇云盘同步瞬态硬链接 (st_nlink>=2) 时自动退避至不可变 .final.json 或本机状态目录。"""
    try:
        if not os.path.lexists(core.win_fs_path(primary_json)):
            _write_exclusive_json(primary_json, payload)
            return primary_json
        core.atomic_write_json(primary_json, payload, reject_hardlink=True)
        return primary_json
    except (OSError, ValueError):
        final_alt = primary_json.with_name(primary_json.stem + ".final.json")
        with contextlib.suppress(OSError, ValueError):
            if not os.path.lexists(core.win_fs_path(final_alt)):
                alt_payload = {**payload, "receipt_file": str(final_alt)}
                _write_exclusive_json(final_alt, alt_payload)
                return final_alt
        local_dir = _local_state_receipt_dir(work_dir)
        local_target = local_dir / primary_json.name
        loc_payload = {**payload, "receipt_file": str(local_target)}
        core.atomic_write_json(local_target, loc_payload, reject_hardlink=True)
        return local_target


def _emit_cloud_status_projection(work_dir: Path, filename: str, payload: dict[str, Any]) -> None:
    """若课题启用 .cae/cloud_status 目录，以零守护进程单次新建方式投射脱敏轻量状态供移动端离线查阅。"""
    cdir = work_dir / ".cae" / "cloud_status"
    if not (core.is_safe_local_path(cdir) and core.win_fs_path(cdir).is_dir()):
        return
    with contextlib.suppress(OSError, ValueError):
        _write_exclusive_json(cdir / filename, payload)


def _project_finished(work_dir: Path, filename: str, receipt: dict[str, Any]) -> None:
    """正常和异常出口共享相同的状态字段，不投射主机路径、命令行或原始正文。"""
    fields = (
        "schema_version", "receipt_id", "status", "client", "target", "model", "preset", "verdict",
        "review_decision_token", "review_decision_explicit", "actual_model", "effort", "confirmed_model",
        "confirmed_effort", "duration_sec", "exit_code", "process_exit_code", "error_code", "cleanup_status",
        "verify_exit_code", "scope_violation", "timed_out", "changed_files_count", "rollback_status",
        "isolated_candidate", "peak_input_tokens", "cumulative_input_tokens", "peak_is_upper_bound",
        "confirmation_status", "compaction_detected",
    )
    payload = {key: receipt.get(key) for key in fields}
    payload["finished_at_utc"] = receipt["timestamp"]
    _emit_cloud_status_projection(work_dir, filename, payload)


def _slice_byte_limit(audit_mode: bool) -> int:
    return _AUDIT_SLICE_LIMIT if audit_mode else _DEFAULT_SLICE_LIMIT


_PROMPT_AT_WILDCARD_RE = re.compile(r"""(?:^|[\s"'`(])@[^\s"'`]*?(?:[*?]|\[[^\]\s]+\])""")


def _expand_workdir(path: Path) -> Path:
    try:
        return path.expanduser()
    except RuntimeError as exc:
        raise ValueError("无法解析工作目录中的用户主目录") from exc


def run_peer(
    *,
    target: str,
    cwd: Path,
    prompt: str,
    preset: str = "review",
    model: str = "",
    effort: str = "",
    headless: bool | None = None,
    readonly: bool | None = None,
    skills: bool | None = None,
    timeout: float = 0,
    dsh_auth: str = "auto",
    dry_run: bool = False,
    binary_override: str = "",
    receipt_dir: Path | str | None = None,
    verify_cmd: str = "",
    allow_write: list[str] | tuple[str, ...] | None = None,
    isolated_candidate: bool = False,
    slice_files: Sequence[str | Path] | None = None,
    audit_mode: bool = False,
    fanout: int = 1,
    context_window_override: int = 0,
) -> tuple[int, dict[str, Any]]:
    """执行跨端调用，将原始流与完整答复写入回执目录，返回严格枚举化的 (exit_code, receipt_dict)。"""
    if "\x00" in (verify_cmd or ""):
        raise ValueError("无效的 --verify-cmd 参数")
    allow_write_globs = _normalize_allow_write_globs(allow_write)
    clean_verify_cmd = (verify_cmd or "").strip()
    display_verify_cmd = _redact_diagnostic_text(clean_verify_cmd, max_chars=512) if clean_verify_cmd else None
    canon = catalog.canonical_target(target)
    eff_headless, eff_readonly, eff_skills = apply_preset(preset, headless=headless, readonly=readonly, skills=skills)

    def _reject_early(code: int, err_code: str, reason: str, extra: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        body: dict[str, Any] = {
            "ok": False,
            "error": err_code,
            "reason": reason,
            **(extra or {}),
        }
        verdict = "rejected_budget_exceeded" if code == 4 else "rejected_preflight"
        return code, _ensure_receipt_contract(
            body,
            client=canon,
            model=str((extra or {}).get("actual_model") or model or ""),
            preset=preset,
            status="rejected",
            verdict=verdict,
            exit_code=code,
            process_exit_code=None,
            error_code=err_code,
        )

    if not math.isfinite(timeout):
        return _reject_early(2, "invalid_arguments", "--timeout 必须为有限数")
    if (isolated_candidate or allow_write_globs) and not eff_headless:
        raise ValueError("候选回滚与写入范围核验仅支持后台任务")
    if allow_write_globs and eff_readonly:
        return _reject_early(2, "invalid_arguments", "只读模式不允许指定 --allow-write 写入白名单")
    if clean_verify_cmd and (eff_readonly or not eff_headless):
        msg = "前台交互模式不允许附加 --verify-cmd 自检命令" if not eff_headless else "只读模式不允许附加 --verify-cmd 自检命令"
        return _reject_early(2, "invalid_arguments", msg)
    work_dir = core.strip_win_extended_drive(core.win_fs_path(_expand_workdir(cwd)).resolve())
    if not core.is_safe_local_path(work_dir) or not core.win_fs_path(work_dir).is_dir():
        raise ValueError(f"工作目录不可用或不安全: {cwd}")

    depth = max(
        _parse_peer_depth(os.environ.get("UGUARD_PEER_DEPTH")),
        _parse_peer_depth(os.environ.get("CAE_HARNESS_DEPTH")),
    )
    if depth >= 1 and not dry_run:
        return _reject_early(2, "nested_peer_blocked", "跨端调用限单层，禁止嵌套递归")

    cli_installed = True
    if binary_override:
        exe = binary_override
        cli_ver = ""
    else:
        binfo = catalog.resolve_client_binary(canon)
        if not binfo["installed"] or not binfo["path"]:
            if not dry_run:
                return _reject_early(2, "binary_not_found", f"未发现本机 {canon} 可执行文件")
            cli_installed = False
            exe = canon
            cli_ver = ""
        else:
            exe = binfo["path"]
            cli_ver = binfo["version"]

    if canon == "opencode" and eff_headless and eff_readonly and (
        not catalog.resolve_opencode_config_dir().is_absolute() or os.environ.get("OPENCODE_CONFIG")
    ):
        return _reject_early(2, "readonly_config_unverified", "只读模式无法核对相对配置目录或额外配置来源")

    cc_snap = catalog.read_ccswitch_readonly() if canon in ("claude", "agy") else None
    auth_info = catalog.probe_auth_readiness(canon, cc_snapshot=cc_snap)
    resolved_model, resolved_effort, model_source = catalog.resolve_model_and_effort(
        canon,
        model,
        effort,
        cc_snapshot=cc_snap,
        agy_auth=auth_info if canon == "agy" else None,
        opencode_auth=auth_info if canon == "opencode" else None,
        binary_path=exe if cli_installed else "",
    )
    opencode_provider = ""
    opencode_provider_ready = True
    oc_selector = ""
    guard_issues: list[str] = []
    oc_extra_env: dict[str, str] = {}
    oc_overlay: dict[str, Any] | None = None
    if canon == "opencode":
        opencode_provider = resolved_model.split("/", 1)[0].strip().lower() if "/" in resolved_model else ""
        opencode_provider_ready = catalog.is_opencode_provider_ready(opencode_provider, auth_info)
        oc_selector = format_opencode_model_selector(resolved_model, resolved_effort)
        oc_extra_env, oc_overlay = _build_opencode_env_overlay(
            headless=eff_headless,
            readonly=eff_readonly,
            skills=eff_skills,
            model_selector=oc_selector if not eff_headless else "",
            issues=guard_issues,
        )
    if canon == "dsh":
        if (dsh_auth or "auto").strip().lower() == "auto":
            effective_dsh_auth = str(auth_info.get("auth_mode") or catalog.resolve_dsh_auth_mode(dsh_auth))
        else:
            effective_dsh_auth = catalog.resolve_dsh_auth_mode(dsh_auth)
    else:
        effective_dsh_auth = dsh_auth
    dsh_overlay = (
        build_dsh_patch_overlay(
            model=resolved_model,
            effort=resolved_effort,
            dsh_auth=effective_dsh_auth,
            ephemeral_root="<temp_dsh_ephemeral_dir>",
            skills=eff_skills,
        )
        if (canon == "dsh" and eff_headless)
        else []
    )

    headed_no_model_inject = (not eff_headless) and canon in ("claude", "dsh")
    effective_model_label = "" if headed_no_model_inject else resolved_model
    model_info: dict[str, Any] = {
        "requested_model": model or None,
        "requested_effort": effort or None,
        "actual_model": effective_model_label,
        "effort": None if headed_no_model_inject else (resolved_effort or None),
        "model_source": "interactive_client_ui" if headed_no_model_inject else model_source,
        "confirmed_model": None,
        "confirmed_effort": None,
        "confirmation_status": "unconfirmed_by_stream",
    }
    if not eff_headless:
        model_info["model_args_injected"] = not headed_no_model_inject
        if headed_no_model_inject:
            model_info["interactive_model_note"] = (
                f"{canon} 前台交互模式不转发命令行提示词、`--model` 与 `--effort` 参数，沿用客户端界面当前配置"
            )
    cmd = build_command(
        canon,
        prompt if not eff_headless else "",
        binary=exe,
        model=resolved_model,
        effort=resolved_effort,
        headed=not eff_headless,
        skills=eff_skills,
        readonly=eff_readonly,
        cwd=str(work_dir),
        timeout=timeout,
        dsh_auth=effective_dsh_auth,
    )

    if _PROMPT_AT_WILDCARD_RE.search(prompt):
        return _reject_early(
            4,
            "directory_wildcard_forbidden",
            "禁止在派单指令中使用目录或文件通配符注入，请显式列举目标文件白名单",
            model_info,
        )
    exp_cwd = _expand_workdir(cwd)
    ignore_uc = canon == "codex" and eff_headless and not eff_skills
    has_win_ov = type(context_window_override) is int and context_window_override > 0
    probe_codex_win = not has_win_ov and canon == "codex" and cli_installed
    if probe_codex_win:
        try:
            probe_codex_win = _eval_slice_budget_check(
                prompt,
                effective_net_window_tokens=sys.maxsize,
                audit_mode=bool(audit_mode),
                fanout=int(fanout),
                slice_files=slice_files,
                cwd=exp_cwd,
            )["within_budget"]
        except (OSError, ValueError) as exc:
            return _reject_early(2, "invalid_arguments", str(exc), model_info)

    eff_net_window = (
        int(context_window_override)
        if has_win_ov
        else catalog.resolve_effective_net_window(
            canon,
            resolved_model,
            ignore_user_config=ignore_uc,
            probe_live_cli=probe_codex_win,
            binary_path=exe if probe_codex_win else "",
            probe_timeout=(2.0 if float(timeout) <= 0 else min(2.0, max(0.2, float(timeout) * 0.5))),
            opencode_auth=(auth_info if canon == "opencode" else None),
            cc_snapshot=(cc_snap if canon == "claude" else None),
        )
    )
    try:
        budget_check = _eval_slice_budget_check(
            prompt,
            effective_net_window_tokens=eff_net_window,
            audit_mode=bool(audit_mode),
            fanout=int(fanout),
            slice_files=slice_files,
            cwd=exp_cwd,
        )
    except (OSError, ValueError) as exc:
        return _reject_early(2, "invalid_arguments", str(exc), model_info)
    if not budget_check["within_budget"]:
        viol_kind = str(budget_check.get("violated_constraint") or "slice_budget_exceeded")
        b_err = "directory_wildcard_forbidden" if viol_kind == "directory_wildcard_forbidden" else "slice_budget_exceeded"
        return _reject_early(
            4,
            b_err,
            f"分片预检未通过 ({viol_kind}): est_tokens={budget_check['est_tokens']}/{budget_check['max_tokens_allowed']}, "
            f"raw_utf8_bytes={budget_check['raw_utf8_bytes']}/{budget_check['max_raw_utf8_bytes']}",
            {**model_info, "slice_budget": budget_check},
        )

    if canon == "opencode" and eff_headless and eff_readonly and guard_issues:
        return _reject_early(
            2,
            "readonly_config_unverified",
            "无法确认只读代理权限或外部工具停用配置，任务未启动",
            {"readonly_config_issues": guard_issues, **({"dry_run": True} if dry_run else {}), **model_info},
        )

    if dry_run:
        dry_res: dict[str, Any] = {
            "ok": True,
            "dry_run": True,
            "client": canon,
            "target": canon,
            "model": effective_model_label,
            "cli_installed": cli_installed,
            "cli_version": cli_ver,
            "preset": preset,
            "headless": eff_headless,
            "readonly": eff_readonly,
            "skills": eff_skills,
            **model_info,
            "effort": "" if headed_no_model_inject else resolved_effort,
            "effective_net_window_tokens": eff_net_window,
            "auth_ready": auth_info["ready"] if canon != "opencode" else opencode_provider_ready,
            "auth_hint": auth_info["hint"],
            "verify_cmd": display_verify_cmd,
            "allow_write": allow_write_globs or None,
            "isolated_candidate": isolated_candidate,
            "cmd": cmd,
        }
        if canon == "dsh":
            dry_res["resolved_dsh_auth"] = effective_dsh_auth
            dry_res["auth_source"] = auth_info.get("auth_source", "none")
            dry_res["auth_verified"] = False
            dry_res["dsh_patch_overlay"] = dsh_overlay
        elif canon == "opencode":
            dry_res["provider"] = opencode_provider
            dry_res["provider_ready"] = opencode_provider_ready
            dry_res["ready_providers"] = list(auth_info.get("ready_providers") or [])
            dry_res["model_selector"] = oc_selector
            dry_res["opencode_agent"] = (
                ("readonly-auditor" if eff_skills else "readonly-clean")
                if (eff_headless and eff_readonly)
                else ("build" if eff_headless else "")
            )
            dry_res["opencode_env_overlay_keys"] = sorted(oc_extra_env.keys())
            dry_res["opencode_config_overlay"] = _sanitize_opencode_overlay_for_display(oc_overlay)
            dry_res["opencode_readonly_overlay"] = (
                {"agents": oc_overlay["agents"]}
                if (eff_headless and eff_readonly and isinstance(oc_overlay, dict) and "agents" in oc_overlay)
                else None
            )
        return 0, dry_res

    if canon == "opencode" and not opencode_provider_ready:
        prov_label = opencode_provider or "default"
        return _reject_early(
            2,
            "missing_credential",
            f"OpenCode 供应商 {prov_label} 凭据未就绪（{auth_info['hint']}）",
            {"provider": opencode_provider or None, **model_info},
        )

    if not eff_headless:
        _validate_batch_argv(cmd, allow_dry_placeholder=False)
        env = dict(os.environ)
        env.update({"UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1", **oc_extra_env})
        subprocess.Popen(cmd, cwd=work_dir, env=env, start_new_session=(os.name != "nt"))
        inter_res: dict[str, Any] = {
            "ok": True,
            "client": canon,
            "target": canon,
            "model": effective_model_label,
            "preset": preset,
            "launched_interactive": True,
            "cmd": cmd,
            **model_info,
        }
        if canon == "opencode":
            inter_res["model_selector"] = oc_selector
            inter_res["opencode_env_overlay_keys"] = sorted(oc_extra_env.keys())
        return 0, inter_res

    if not prompt.strip():
        return _reject_early(2, "empty_prompt", "后台跨端调用必须提供非空指令", model_info)

    tmp_dsh_dir: Path | None = None
    rid = uuid.uuid4().hex[:8]
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    if eff_readonly:
        # 在 mkdir 之前检查显式目录以及异常出口可能使用的本机回退目录。
        candidates = [core.local_state_receipt_dir(work_dir)]
        if receipt_dir:
            target_dir = core.strip_win_extended_drive(Path(receipt_dir))
            if not core.is_safe_local_path(target_dir):
                raise ValueError(f"不安全的回执目录路径: {target_dir}")
            candidates.append(target_dir.expanduser())
        if any(p is not None and p.resolve().is_relative_to(work_dir) for p in candidates):
            return _reject_early(2, "invalid_arguments", "只读任务的回执目录必须位于工作目录之外")
    rdir = _receipt_dir(work_dir, receipt_dir)
    with contextlib.suppress(OSError):
        _prune_receipt_dir(rdir, shared=bool(receipt_dir))
    own_stem = f"{ts}_{canon}_{rid}"
    stream_path = rdir / f"{own_stem}.stream.jsonl"
    answer_path = rdir / f"{own_stem}.md"
    running_json_path = rdir / f"{own_stem}.running.json"
    json_path = rdir / f"{own_stem}.json"

    env = dict(os.environ)
    env.update({"UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1", **oc_extra_env})
    git_root = _resolve_git_root(work_dir)
    own_rcpt_excl = _build_own_receipt_exclusions(git_root, rdir, own_stem)
    snap_kw = {"excluded_untracked": own_rcpt_excl} if own_rcpt_excl else {}
    snap_before = _git_worktree_snapshot(work_dir, **snap_kw)
    if ((allow_write_globs or isolated_candidate) and (snap_before is None or git_root is None)) or (
        eff_readonly and ((snap_before is None) != (git_root is None))
    ):
        return _reject_early(2, "snapshot_unavailable", "无法核对初始 Git 工作区，任务未启动", model_info)
    git_work_rel = ""
    if git_root is not None and work_dir != git_root:
        with contextlib.suppress(ValueError):
            git_work_rel = work_dir.relative_to(git_root).as_posix()
    head_before: _GitHeadState | None = None
    index_identity: bytes | None = None
    idx_entries_before: _GitIndexEntries | None = None
    ignored_before: frozenset[str] | None = None
    ignored_baseline: _IgnoredBaseline | None = None
    directories_before = None
    pre_dirty_backups: dict[str, tuple[bytes, int] | None] | None = {}
    if git_root is not None and snap_before is not None and (eff_readonly or allow_write_globs or isolated_candidate):
        if isolated_candidate or allow_write_globs:
            directories_before = _directory_baseline(git_root)
        ignored_before = _git_ignored_entries(git_root, git_work_rel, **snap_kw)
        if ignored_before is None:
            return _reject_early(2, "snapshot_unavailable", "无法核对初始 Git 忽略条目状态，任务未启动", model_info)
        ignored_baseline = _capture_ignored_baseline(git_root, ignored_before)
        if ignored_baseline is None:
            return _reject_early(2, "snapshot_unavailable", "无法核对初始 Git 忽略条目签名，任务未启动", model_info)
        head_before = _git_head_state(git_root)
        index_identity = _index_identity(git_root)
        idx_entries_before = _git_index_entries(git_root, git_work_rel)
        if head_before is None or index_identity is None or idx_entries_before is None:
            return _reject_early(2, "snapshot_unavailable", "无法核对初始 Git HEAD 或索引状态，任务未启动", model_info)
        if isolated_candidate or (allow_write_globs and snap_before and all(s[0].startswith("~") for s in snap_before.values())):
            pre_dirty_backups = _capture_dirty_file_backups(git_root, snap_before)
        if isolated_candidate and (index_identity is None or pre_dirty_backups is None):
            return _reject_early(2, "backup_unavailable", "无法确认候选版本、索引或完整备份，任务未启动", model_info)

    def _merge_head_changed_paths(
        worktree_diff: set[str],
        cur_head: _GitHeadState,
        idx_changed: set[str],
        *,
        h_moved: bool,
    ) -> tuple[list[str], bool]:
        assert snap_before is not None and git_root is not None and head_before is not None
        cset = set(worktree_diff) | idx_changed
        if not h_moved:
            return sorted(cset), False
        extra = _git_paths_changed_since_head(git_root, head_before, cur_head, git_work_rel)
        if extra is None:
            return sorted(cset), True
        cset.update(extra)
        return sorted(cset), False

    def rollback_changes(
        all_changes: list[str], oos_changes: list[str], current: _GitSnapshot, ignored_current: frozenset[str] | None,
    ) -> str:
        if not isolated_candidate and not (allow_write_globs and oos_changes):
            return "not_attempted_shared"
        if not isolated_candidate and pre_dirty_backups is None:
            return "preserved_shared_dirty"
        assert git_root is not None and snap_before is not None and pre_dirty_backups is not None
        assert index_identity is not None and head_before is not None
        rb_extra: dict[str, Any] = {}
        if ignored_baseline:
            rb_extra["ignored_baseline"] = ignored_baseline
        if own_rcpt_excl:
            rb_extra["excluded_untracked"] = own_rcpt_excl
        return _rollback_changed_files(
            work_dir, git_root, all_changes if isolated_candidate else oos_changes,
            snap_before, current, pre_dirty_backups, index_identity,
            directories_before=directories_before,
            expect_full_restore=isolated_candidate, all_changed_files=all_changes, work_rel=git_work_rel,
            ignored_before=ignored_before, ignored_current=ignored_current, head_before=head_before,
            allow_write_globs=allow_write_globs, index_before=idx_entries_before, **rb_extra,
        )

    start_t = time.monotonic()
    supervisor_pid = os.getpid()
    raw_buf = _BoundedLineBuffer(_MAX_BUFFERED_STDOUT_BYTES)
    stderr_buf = _BoundedLineBuffer(_MAX_BUFFERED_STDERR_BYTES)
    telemetry_state = _new_telemetry_state()
    early_stop_error = ""
    early_stop_detail = ""
    proc_code = 1
    timed_out = False
    stopped_early = False
    agy_conv_id = ""
    opencode_session_id = ""

    proc: subprocess.Popen[str] | None = None
    log_fp = None
    err_thread: threading.Thread | None = None
    out_thread: threading.Thread | None = None
    in_thread: threading.Thread | None = None
    ev_queue: queue.Queue[tuple[str, str | None]] | None = None
    cleanup_status = "not_required"
    failure = ""
    running_receipt_written = False
    terminal_receipt_written = False
    aborted_by_interrupt = False
    aborted_sig_code: int | None = None
    running_receipt: dict[str, Any] = {"workspace_cwd": str(work_dir)}
    receipt: dict[str, Any] = {}
    changed_files: list[str] | None = None
    changed_files_count: int | None = None
    out_of_scope_files: list[str] = []
    rollback_status = "not_required"
    worktree_checked = False
    verify_exit_code: int | None = None
    final_text = ""
    error_code = ""
    error_detail = ""
    exit_code: int | None = None
    committed_exit_code: int | None = None
    caught_interrupt: BaseException | None = None
    finished_projected = False
    projection_name = f"receipt_{ts}_{canon}_{rid}_finished.json"
    _receipt_contract_keys = frozenset(core.SUBAGENT_RECEIPT_KEYS)

    def _is_valid_terminal_receipt_obj(obj: Any) -> bool:
        if not (
            isinstance(obj, dict)
            and obj.get("status") == "completed"
            and obj.get("receipt_id") == rid
            and type(obj.get("exit_code")) is int
            and obj["exit_code"] in core.PEER_EXIT_CODES
            and _receipt_contract_keys.issubset(obj.keys())
            and isinstance(obj.get("client"), str)
            and bool(obj["client"])
            and isinstance(obj.get("timestamp"), str)
            and bool(obj["timestamp"])
        ):
            return False
        if "target" in obj and (not isinstance(obj["target"], str) or not obj["target"]):
            return False
        obj.setdefault("target", obj["client"])
        return True

    def _safe_project_finished(rec_obj: Any) -> None:
        nonlocal finished_projected
        if eff_readonly or finished_projected or not isinstance(rec_obj, dict):
            return
        if not (_receipt_contract_keys.issubset(rec_obj.keys()) and isinstance(rec_obj.get("timestamp"), str) and bool(rec_obj["timestamp"])):
            return
        _project_finished(work_dir, projection_name, rec_obj)
        finished_projected = True

    def _read_existing_terminal_receipt() -> tuple[int, dict[str, Any]] | None:
        cands = [json_path, json_path.with_name(json_path.stem + ".final.json")]
        with contextlib.suppress(OSError, ValueError):
            cands.append(_local_state_receipt_dir(work_dir) / json_path.name)
        for cand in cands:
            try:
                if not os.path.lexists(core.win_fs_path(cand)):
                    continue
                obj = json.loads(core.read_bounded_bytes(cand, 2 * 1024 * 1024).decode("utf-8"))
            except (OSError, ValueError, RecursionError):
                continue
            if _is_valid_terminal_receipt_obj(obj):
                return obj["exit_code"], obj
        return None

    def _build_fallback_receipt(fb_err: str, fb_rc: int, fb_verdict: str, fb_detail: str) -> dict[str, Any]:
        fb_peak, fb_compacted = _finalize_stream_telemetry(telemetry_state)
        _, token = _compute_receipt_verdict(
            eff_readonly=eff_readonly,
            exit_code=fb_rc,
            error_code=fb_err,
            verify_exit_code=verify_exit_code,
            final_text=final_text,
            compaction_detected=fb_compacted,
        )
        fb_summary = (
            f"[{fb_err} | cleanup={cleanup_status}]"
            if fb_detail == fb_err
            else f"[{fb_err} | cleanup={cleanup_status}] {fb_detail[:260]}"
        )
        fb_scope_violation = (
            False
            if not worktree_checked
            else bool(
                out_of_scope_files
                or (eff_readonly and changed_files)
                or error_code in ("scope_violation", "readonly_violation")
            )
        )
        fallback_body: dict[str, Any] = {
            **running_receipt,
            **model_info,
            "receipt_file": None,
            "ok": False,
            "review_decision_explicit": token is not None,
            "changed_files": changed_files,
            "changed_files_count": changed_files_count,
            "out_of_scope_files": out_of_scope_files or None,
            "scope_violation": fb_scope_violation,
            "rollback_status": rollback_status,
            "verify_exit_code": verify_exit_code,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "duration_sec": round(time.monotonic() - start_t, 2),
            "cleanup_status": cleanup_status,
            "stderr_line_count": stderr_buf.total_count,
            "timed_out": timed_out,
            "cumulative_input_tokens": telemetry_state.get("cumulative_input_tokens"),
            "peak_is_upper_bound": telemetry_state.get("step_peak") is None and telemetry_state.get("turn_upper_bound") is not None,
            "error_detail": fb_detail,
            "summary": fb_summary,
        }
        return _ensure_receipt_contract(
            fallback_body,
            client=canon,
            model=resolved_model,
            preset=preset,
            status="completed",
            verdict=fb_verdict,
            exit_code=fb_rc,
            process_exit_code=proc.returncode if proc is not None else None,
            error_code=fb_err,
            review_decision_token=token,
            compaction_detected=fb_compacted,
            peak_input_tokens=fb_peak,
        )

    try:
        try:
            if not core.is_safe_local_path(stream_path.parent) or os.path.lexists(core.win_fs_path(stream_path)):
                raise ValueError(f"不安全或已存在的流日志路径: {stream_path}")
            stream_flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_BINARY", 0)
            )
            stream_fd = os.open(core.win_fs_path(stream_path), stream_flags, 0o600 if os.name != "nt" else 0o666)
            try:
                log_fp = os.fdopen(stream_fd, "w", buffering=1, encoding="utf-8", newline="\n")
            except BaseException:
                with contextlib.suppress(OSError):
                    os.close(stream_fd)
                raise
            started_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            running_receipt = {
                **running_receipt,
                "schema_version": 3,
                "client": canon,
                "target": canon,
                "model": resolved_model,
                "preset": preset,
                "status": "running",
                "verdict": "running",
                "review_decision_token": None,
                "pid": supervisor_pid,
                "receipt_id": rid,
                "timestamp": started_iso,
                **model_info,
                "isolated_candidate": isolated_candidate,
                "duration_sec": None,
                "exit_code": None,
                "process_exit_code": None,
                "cleanup_status": "pending",
                "stderr_line_count": 0,
                "error_code": None,
                "error_detail": None,
                "peak_input_tokens": None,
                "compaction_detected": False,
                "allow_write": allow_write_globs or None,
                "changed_files": None,
                "changed_files_count": None,
                "out_of_scope_files": None,
                "rollback_status": "not_required",
                "verify_cmd": display_verify_cmd,
                "verify_exit_code": None,
                "summary": f"[running | target={canon} | preset={preset}]",
                "answer_file": None,
                "stream_log": str(stream_path),
                "receipt_file": str(json_path),
            }
            _write_exclusive_json(running_json_path, running_receipt)
            running_receipt_written = True
            if not eff_readonly:
                _emit_cloud_status_projection(
                    work_dir,
                    f"receipt_{ts}_{canon}_{rid}_started.json",
                    {
                        "receipt_id": rid,
                        "status": "running",
                        "target": canon,
                        "preset": preset,
                        **model_info,
                        "started_at_utc": started_iso,
                        "timeout_sec": timeout,
                        "allow_write": allow_write_globs or None,
                    },
                )
            if canon == "dsh":
                tmp_dsh_dir = Path(tempfile.mkdtemp(prefix="dsh-peer-ephemeral-"))
                (tmp_dsh_dir / "sessions").mkdir(parents=True, exist_ok=True)
                (tmp_dsh_dir / "spills").mkdir(parents=True, exist_ok=True)
                (tmp_dsh_dir / "storages").mkdir(parents=True, exist_ok=True)
                dsh_overlay = build_dsh_patch_overlay(
                    model=resolved_model,
                    effort=resolved_effort,
                    dsh_auth=effective_dsh_auth,
                    ephemeral_root=tmp_dsh_dir,
                    skills=eff_skills,
                )
                tmp_patch_file = tmp_dsh_dir / "overlay.dsh-patch.json"
                core.atomic_write_json(tmp_patch_file, dsh_overlay, reject_hardlink=True)
                cmd = build_command(
                    canon,
                    "",
                    binary=exe,
                    model=resolved_model,
                    effort=resolved_effort,
                    headed=False,
                    skills=eff_skills,
                    readonly=eff_readonly,
                    cwd=str(work_dir),
                    timeout=timeout,
                    dsh_auth=effective_dsh_auth,
                    dsh_patch_path=str(tmp_patch_file),
                    dsh_ephemeral_root=str(tmp_dsh_dir),
                )

            _validate_batch_argv(cmd, allow_dry_placeholder=False)
            proc = subprocess.Popen(
                cmd,
                cwd=work_dir,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=(os.name != "nt"),
            )
            _attach_win_job(proc)

            ev_queue = queue.Queue()

            def _drain_stderr() -> None:
                assert proc is not None and proc.stderr is not None
                try:
                    for ln in proc.stderr:
                        ev_queue.put(("stderr", ln))
                finally:
                    ev_queue.put(("stderr", None))

            def _drain_stdout() -> None:
                assert proc is not None and proc.stdout is not None
                try:
                    for ln in proc.stdout:
                        ev_queue.put(("stdout", ln))
                finally:
                    ev_queue.put(("stdout", None))

            def _feed_stdin() -> None:
                assert proc is not None and proc.stdin is not None
                payload = _prepare_stdin_payload(canon, prompt)
                with contextlib.suppress(BrokenPipeError, OSError, ValueError):
                    raw_in = getattr(proc.stdin, "buffer", None)
                    if raw_in is not None:
                        raw_in.write(core.sanitize_surrogates(payload).encode("utf-8"))
                        raw_in.flush()
                    else:
                        proc.stdin.write(payload)
                    proc.stdin.close()

            err_thread = threading.Thread(target=_drain_stderr, daemon=True)
            out_thread = threading.Thread(target=_drain_stdout, daemon=True)
            in_thread = threading.Thread(target=_feed_stdin, daemon=True)
            err_thread.start()
            out_thread.start()
            in_thread.start()

            deadline = (start_t + timeout) if timeout > 0 else None
            stdout_done = False
            stderr_done = False
            while not (stdout_done and stderr_done):
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                    _kill_and_reap(proc)
                    proc_code = 124
                    break
                wait_slice = 0.05 if deadline is None else min(0.05, max(0.005, deadline - time.monotonic()))
                try:
                    src, line = ev_queue.get(timeout=wait_slice)
                except queue.Empty:
                    continue
                if line is None:
                    if src == "stdout":
                        stdout_done = True
                    else:
                        stderr_done = True
                    continue
                if src == "stdout":
                    log_fp.write(line)
                    raw_buf.append(line)
                    _observe_client_settings(canon, line, model_info, telemetry_state)
                    if canon == "agy" and not agy_conv_id:
                        agy_conv_id = _extract_agy_conversation_id(line)
                        if agy_conv_id:
                            with contextlib.suppress(OSError):
                                log_fp.flush()
                    elif canon == "opencode" and not opencode_session_id:
                        opencode_session_id = _extract_opencode_session_id(line)
                        if opencode_session_id:
                            with contextlib.suppress(OSError):
                                log_fp.flush()
                else:
                    stderr_buf.append(line)
                # 实时检查结构化错误事件（stdout）与诊断行（stderr），命中配额或凭据失败立即干净停机
                stop_hit = _detect_stop_error(line, from_stderr=(src == "stderr"))
                if stop_hit:
                    early_stop_error = stop_hit
                    if src == "stderr":
                        early_stop_detail = _redact_diagnostic_text(line)
                    else:
                        try:
                            stop_obj = json.loads(line)
                        except (ValueError, RecursionError):
                            stop_obj = None
                        early_stop_detail = (
                            (_extract_error_detail_from_obj(stop_obj) if isinstance(stop_obj, dict) else "")
                            or _redact_diagnostic_text(line)
                        )
                    stopped_early = True
                    _kill_and_reap(proc)
                    proc_code = proc.returncode if proc.returncode not in (None, 0) else 2
                    break
            if not timed_out and not stopped_early:
                if proc.poll() is None:
                    try:
                        wait_rem = None if deadline is None else max(0.05, deadline - time.monotonic())
                        proc_code = proc.wait(timeout=wait_rem)
                    except subprocess.TimeoutExpired:
                        timed_out = True
                        _kill_and_reap(proc)
                        proc_code = 124
                else:
                    proc_code = proc.returncode if proc.returncode is not None else 1
        except (OSError, ValueError, subprocess.SubprocessError):
            if proc is not None:
                _kill_and_reap(proc)
            failure = "launch_failed" if proc is None else "stream_failed"
            proc_code = 1
        except (KeyboardInterrupt, _SignalInterrupt):
            if proc is not None:
                _kill_and_reap(proc)
            failure = "interrupted"
            proc_code = 130
        finally:
            try:
                _close_process_io(proc, in_thread, out_thread, err_thread)
                if ev_queue is not None:
                    for _ in range(4096):
                        try:
                            src, line = ev_queue.get_nowait()
                        except queue.Empty:
                            break
                        if line is None:
                            continue
                        if src == "stdout":
                            if log_fp is not None:
                                with contextlib.suppress(OSError):
                                    log_fp.write(line)
                            raw_buf.append(line)
                            _observe_client_settings(canon, line, model_info, telemetry_state)
                            if canon == "agy" and not agy_conv_id:
                                agy_conv_id = _extract_agy_conversation_id(line)
                            elif canon == "opencode" and not opencode_session_id:
                                opencode_session_id = _extract_opencode_session_id(line)
                        else:
                            stderr_buf.append(line)
            except (KeyboardInterrupt, _SignalInterrupt):
                failure = "interrupted"
                proc_code = 130
                _close_process_io(proc, in_thread, out_thread, err_thread)
            finally:
                try:
                    if log_fp is not None:
                        with contextlib.suppress(OSError):
                            log_fp.close()
                except (KeyboardInterrupt, _SignalInterrupt):
                    failure = "interrupted"
                    proc_code = 130
                    if log_fp is not None:
                        log_fp.close()

                def _cleanup_client() -> str:
                    if tmp_dsh_dir is not None:
                        try:
                            shutil.rmtree(tmp_dsh_dir)
                        except FileNotFoundError:
                            if os.path.lexists(tmp_dsh_dir):
                                return "failed"
                        except OSError:
                            return "failed"
                        return "removed"
                    if canon == "agy" and proc is not None:
                        if not agy_conv_id:
                            return "missing_conversation_id"
                        clean_prefix = _resolve_npm_cmd_shim(exe) or [exe]
                        clean_cmd = [*clean_prefix, "conversations", "clean", "--yes", agy_conv_id]
                        ok_clean = _run_cleanup_command(clean_cmd, cwd=work_dir, env=env, timeout=10.0)
                        return "removed" if ok_clean else "failed"
                    if canon == "opencode" and proc is not None:
                        if not opencode_session_id:
                            return "missing_session_id"
                        clean_prefix = _resolve_npm_cmd_shim(exe) or [exe]
                        clean_cmd = [*clean_prefix, "--standalone", "session", "delete", opencode_session_id]
                        ok_clean = _run_cleanup_command(clean_cmd, cwd=work_dir, env=env, timeout=15.0)
                        return "removed" if ok_clean else "failed"
                    return "not_required"

                for _ in range(2):
                    try:
                        cleanup_status = _cleanup_client()
                        break
                    except (KeyboardInterrupt, _SignalInterrupt):
                        failure = "interrupted"
                        proc_code = 130
                        cleanup_status = "failed"
                        if tmp_dsh_dir is None:
                            break

        parsed = _extract_stream_info(
            canon,
            raw_buf.lines,
            stderr_lines=stderr_buf.lines,
            telemetry_state=telemetry_state,
            process_exit_code=proc_code,
        )
        if parsed["timed_out"]:
            timed_out = True
        elif parsed["error_code"] == "interrupted" and not failure:
            failure = "interrupted"
        final_text = "" if raw_buf.dropped_oversize else parsed["final_text"]
        if canon == "agy" and (timed_out or failure == "interrupted"):
            final_text = ""
        peak_input_tokens = parsed.get("peak_input_tokens")
        compaction_detected = bool(parsed.get("compaction_detected", False))
        base_quota_err = (
            early_stop_error
            if early_stop_error in _QUOTA_AUTH_ERROR_CODES
            else (parsed["error_code"] if parsed["error_code"] in _QUOTA_AUTH_ERROR_CODES else "")
        )
        if canon == "codex" and parsed["error_code"] == "peer_error":
            early_stop_error = ""
        used_early_stop = bool(not timed_out and not failure and early_stop_error)
        error_code = "timeout" if timed_out else (failure or early_stop_error or parsed["error_code"])
        error_detail = (early_stop_detail or parsed["error_detail"]) if used_early_stop else parsed["error_detail"]
        if not error_detail and error_code and stderr_buf.lines:
            stderr_tail = " ".join(ln.strip() for ln in list(stderr_buf.lines)[-4:] if ln.strip())
            if stderr_tail:
                error_detail = _redact_diagnostic_text(stderr_tail)
        stream_error_detail = error_detail

        snap_mid = _git_worktree_snapshot(work_dir, **snap_kw) if snap_before is not None else None
        head_after = _git_head_state(git_root) if (git_root is not None and head_before is not None) else None
        idx_after = _index_identity(git_root) if (git_root is not None and head_before is not None) else None
        idx_entries_after = (
            _git_index_entries(git_root, git_work_rel)
            if (git_root is not None and idx_entries_before is not None)
            else None
        )
        ignored_mid = (
            _git_ignored_entries(git_root, git_work_rel, **snap_kw)
            if (git_root is not None and ignored_before is not None)
            else None
        )
        ig_modified_mid: list[str] | None = []
        if eff_readonly and git_root is not None and ignored_baseline and ignored_mid is not None:
            ig_modified_mid = _find_modified_ignored_files(git_root, ignored_baseline, ignored_mid)
        snap_check_failed = bool(
            (snap_before is not None and snap_mid is None)
            or (
                head_before is not None
                and (head_after is None or idx_after is None or idx_entries_after is None)
            )
            or (ignored_before is not None and ignored_mid is None)
            or ig_modified_mid is None
        )
        idx_changed_paths = (
            {
                p
                for p in (set(idx_entries_before) | set(idx_entries_after))
                if idx_entries_before.get(p) != idx_entries_after.get(p)
            }
            if (idx_entries_before is not None and idx_entries_after is not None)
            else set()
        )
        head_moved = bool(head_before is not None and head_after is not None and head_after != head_before)
        index_moved = bool(
            bool(idx_changed_paths)
            or (
                not snap_check_failed
                and head_before is not None
                and head_after is not None
                and (
                    (index_identity is not None and idx_after != index_identity)
                    or (index_identity is None and idx_after is not None)
                )
            )
        )
        head_diff_failed = False
        _cand_changed: list[str] | None = None
        _cand_count: int | None = None
        _worktree_diff = (
            {p for p in (set(snap_before) | set(snap_mid)) if snap_before.get(p) != snap_mid.get(p)}
            if (snap_before is not None and snap_mid is not None)
            else set()
        )
        if git_root is not None and ignored_before is not None and ignored_mid is not None:
            ig_added_mid, ig_missing_mid = _diff_git_ignored(git_root, ignored_before, ignored_mid)
            _worktree_diff.update(ig_added_mid)
            _worktree_diff.update(ig_missing_mid)
            if ig_modified_mid:
                _worktree_diff.update(ig_modified_mid)
        if snap_before is not None and snap_mid is not None and not snap_check_failed:
            if head_before is not None and head_after is not None and (head_moved or index_moved):
                _cand_changed, head_diff_failed = _merge_head_changed_paths(
                    _worktree_diff, head_after, idx_changed_paths, h_moved=head_moved
                )
            else:
                _cand_changed = sorted(_worktree_diff | idx_changed_paths)
            _cand_count = len(_cand_changed)
        elif _worktree_diff or idx_changed_paths:
            _cand_changed = sorted(_worktree_diff | idx_changed_paths)
            _cand_count = len(_cand_changed)

        _cand_oos = _find_out_of_scope_files(_cand_changed, allow_write_globs)
        _next_err = error_code
        _next_detail = error_detail
        _next_rb = rollback_status
        _pending_rb: tuple[list[str], list[str], _GitSnapshot] | None = None
        if eff_readonly and (_cand_changed or head_moved or index_moved):
            _next_err = "readonly_violation"
            if _cand_changed:
                ro_note = f"只读预设下检测到工作区文件变更 ({len(_cand_changed)}): {', '.join(_cand_changed[:6])}"
            else:
                ro_note = "只读预设下检测到未授权的 Git HEAD 或索引变更"
            _next_detail = f"{_next_detail} | {ro_note}" if _next_detail else ro_note
            if head_moved or index_moved or snap_mid is None or snap_check_failed:
                _next_rb = "unavailable"
            else:
                _next_rb = "interrupted"
                _pending_rb = (_cand_changed or [], _cand_changed or [], snap_mid)
        elif _cand_oos or (allow_write_globs and (head_moved or (index_moved and not idx_changed_paths))):
            _next_err = "scope_violation"
            if _cand_oos:
                sc_note = f"检测到超出 --allow-write 白名单的文件变更 ({len(_cand_oos)}): {', '.join(_cand_oos[:6])}"
            elif head_moved:
                sc_note = "检测到未授权的 Git HEAD 提交变更（越出 --allow-write 工作树白名单）"
            else:
                sc_note = "检测到无法归因至 --allow-write 白名单路径的 Git 索引变更"
            _next_detail = f"{_next_detail} | {sc_note}" if _next_detail else sc_note
            if head_moved or index_moved or snap_mid is None or snap_check_failed:
                _next_rb = "unavailable"
            else:
                _next_rb = "interrupted"
                _pending_rb = (_cand_changed or _cand_oos, _cand_oos, snap_mid)
        elif isolated_candidate and (head_moved or index_moved):
            if not _next_err or _next_err not in ("timeout", "interrupted", *_QUOTA_AUTH_ERROR_CODES):
                _next_err = "candidate_changed"
            _next_rb = "unavailable"
            _next_detail = f"{_next_detail} 候选版本或 Git 索引发生变化".strip()
        elif snap_check_failed:
            _next_err = _next_err or "snapshot_unavailable"
            _next_rb = "unavailable"
            _next_detail = f"{_next_detail} 工作区差异核对失败".strip()
            _cand_changed = _cand_count = None
        elif head_diff_failed:
            _next_err = _next_err or "snapshot_unavailable"
            _next_rb = "unavailable"
            _next_detail = f"{_next_detail} Git 提交或索引差异核对失败".strip()
        elif (timed_out or failure == "interrupted") and not eff_readonly and _cand_changed and (allow_write_globs or isolated_candidate):
            if head_moved or index_moved or snap_mid is None:
                _next_rb = "unavailable"
            else:
                _next_rb = "interrupted"
                _pending_rb = (_cand_changed, _cand_oos, snap_mid)

        error_code = _next_err
        error_detail = _next_detail
        rollback_status = _next_rb
        changed_files = _cand_changed
        changed_files_count = _cand_count
        out_of_scope_files = _cand_oos
        worktree_checked = True
        if _pending_rb is not None:
            rollback_status = rollback_changes(*_pending_rb, ignored_mid)

        if not error_code:
            if proc_code:
                error_code = "process_failed"
            elif raw_buf.dropped_oversize:
                error_code = "output_line_oversize"
            elif not final_text:
                error_code = "no_output"
            elif cleanup_status in ("failed", "missing_conversation_id", "missing_session_id"):
                error_code = "cleanup_incomplete"
        if base_quota_err and not error_code:
            error_code = base_quota_err

        raw_rev_token = core.parse_terminal_verdict(final_text) if (eff_readonly and final_text) else None
        if not error_code and compaction_detected:
            error_code = "compaction_degraded" if (eff_readonly and raw_rev_token == "APPROVE") else "compaction_detected"

        exit_code = _normalize_contract_exit_code(
            timed_out=timed_out,
            interrupted=(failure == "interrupted"),
            error_code=error_code,
            compaction_detected=compaction_detected,
        )

        verify_fail_note = ""
        if (
            clean_verify_cmd
            and not eff_readonly
            and not timed_out
            and failure != "interrupted"
            and proc_code != 130
            and error_code not in ("readonly_violation", "scope_violation")
            and rollback_status == "not_required"
            and ((exit_code in (0, 5) and error_code in ("", "compaction_detected")) or (bool(changed_files) and not allow_write_globs))
        ):
            verify_env = dict(os.environ)
            verify_env.update({"UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1"})
            worktree_checked = False
            try:
                verify_exit_code, verify_out = _run_verify_command(
                    clean_verify_cmd,
                    cwd=work_dir,
                    env=verify_env,
                    timeout=_VERIFY_CMD_TIMEOUT_SEC,
                )
            finally:
                # 自检中断也可能留下修改。异常继续向上传播，由终态回执保留原中断码。
                if snap_before is not None:
                    snap_post_verify = _git_worktree_snapshot(work_dir, **snap_kw)
                    head_post = _git_head_state(git_root) if (git_root is not None and head_before is not None) else None
                    idx_post = _index_identity(git_root) if (git_root is not None and head_before is not None) else None
                    idx_entries_post = (
                        _git_index_entries(git_root, git_work_rel)
                        if (git_root is not None and idx_entries_before is not None)
                        else None
                    )
                    ignored_post = (
                        _git_ignored_entries(git_root, git_work_rel, **snap_kw)
                        if (git_root is not None and ignored_before is not None)
                        else None
                    )
                    post_head_moved = bool(head_before is not None and head_post is not None and head_post != head_before)
                    post_idx_changed = (
                        {
                            p
                            for p in (set(idx_entries_before) | set(idx_entries_post))
                            if idx_entries_before.get(p) != idx_entries_post.get(p)
                        }
                        if (idx_entries_before is not None and idx_entries_post is not None)
                        else set()
                    )
                    step_idx_changed = (
                        {
                            p
                            for p in (set(idx_entries_after) | set(idx_entries_post))
                            if idx_entries_after.get(p) != idx_entries_post.get(p)
                        }
                        if (idx_entries_after is not None and idx_entries_post is not None)
                        else set()
                    )
                    post_worktree_diff = (
                        {
                            p
                            for p in (set(snap_before) | set(snap_post_verify))
                            if snap_before.get(p) != snap_post_verify.get(p)
                        }
                        if snap_post_verify is not None
                        else set()
                    )
                    if git_root is not None and ignored_before is not None and ignored_post is not None:
                        ig_added_post, ig_missing_post = _diff_git_ignored(git_root, ignored_before, ignored_post)
                        post_worktree_diff.update(ig_added_post)
                        post_worktree_diff.update(ig_missing_post)
                    step_ig_changed: set[str] = set()
                    if git_root is not None and ignored_mid is not None and ignored_post is not None:
                        step_ig_add, step_ig_miss = _diff_git_ignored(git_root, ignored_mid, ignored_post)
                        step_ig_changed.update(step_ig_add)
                        step_ig_changed.update(step_ig_miss)
                    if (
                        snap_post_verify is not None
                        and (ignored_before is None or ignored_post is not None)
                        and not (
                            head_before is not None
                            and (head_post is None or idx_post is None or idx_entries_post is None)
                        )
                    ):
                        post_index_moved = bool(
                            bool(post_idx_changed)
                            or (
                                head_before is not None
                                and head_post is not None
                                and (
                                    (index_identity is not None and idx_post != index_identity)
                                    or (index_identity is None and idx_post is not None)
                                )
                            )
                        )
                        step_index_moved = bool(
                            bool(step_idx_changed)
                            or (
                                head_before is not None
                                and head_post is not None
                                and (
                                    (idx_after is not None and idx_post != idx_after)
                                    or (idx_after is None and idx_post is not None)
                                )
                            )
                        )
                        post_diff_failed = False
                        if head_before is not None and head_post is not None and (post_head_moved or post_index_moved or step_index_moved):
                            _post_changed, post_diff_failed = _merge_head_changed_paths(
                                post_worktree_diff,
                                head_post,
                                post_idx_changed,
                                h_moved=post_head_moved,
                            )
                        else:
                            _post_changed = sorted(post_worktree_diff | post_idx_changed)
                        _post_count = len(_post_changed)
                        post_oos = _find_out_of_scope_files(_post_changed, allow_write_globs)
                        _v_err = error_code
                        _v_rc = exit_code
                        _v_detail = error_detail
                        _v_rb = rollback_status
                        _v_oos = out_of_scope_files
                        _v_pending_rb: tuple[list[str], list[str], _GitSnapshot] | None = None
                        if post_oos or (
                            allow_write_globs
                            and (
                                post_head_moved
                                or (post_index_moved and not post_idx_changed)
                                or (step_index_moved and not step_idx_changed)
                            )
                        ):
                            _v_oos = post_oos
                            _v_err = "scope_violation"
                            _v_rc = 3
                            if post_oos:
                                pv_note = f"自检命令产生了超出 --allow-write 白名单的变更 ({len(post_oos)}): {', '.join(post_oos[:6])}"
                            elif post_head_moved:
                                pv_note = "自检命令产生了未授权的 Git HEAD 提交变更（越出 --allow-write 工作树白名单）"
                            else:
                                pv_note = "自检命令产生了无法归因至 --allow-write 白名单路径的 Git 索引变更"
                            _v_detail = f"{_v_detail} | {pv_note}" if _v_detail else pv_note
                            if post_head_moved or post_index_moved or step_index_moved:
                                _v_rb = "unavailable"
                            else:
                                _v_rb = "interrupted"
                                _v_pending_rb = (_post_changed, post_oos, snap_post_verify)
                        elif isolated_candidate and (post_head_moved or post_index_moved or step_index_moved):
                            if not _v_err or _v_err in ("compaction_detected", "compaction_degraded"):
                                _v_err = "candidate_changed"
                            _v_rc = _normalize_contract_exit_code(
                                timed_out=timed_out,
                                interrupted=(failure == "interrupted"),
                                error_code=_v_err,
                                compaction_detected=compaction_detected,
                            )
                            _v_rb = "unavailable"
                            _v_detail = f"{_v_detail} 自检后候选版本或 Git 索引发生变化".strip()
                        elif post_diff_failed:
                            if not _v_err or _v_err in ("compaction_detected", "compaction_degraded"):
                                _v_err = "snapshot_unavailable"
                            _v_rc = _normalize_contract_exit_code(
                                timed_out=timed_out,
                                interrupted=(failure == "interrupted"),
                                error_code=_v_err,
                                compaction_detected=compaction_detected,
                            )
                            _v_rb = "unavailable"
                            _v_detail = f"{_v_detail} 自检后 Git 提交或索引差异核对失败".strip()
                        elif verify_exit_code is None and _post_changed and (allow_write_globs or isolated_candidate):
                            if post_head_moved or post_index_moved or step_index_moved:
                                _v_rb = "unavailable"
                            else:
                                _v_rb = "interrupted"
                                _v_pending_rb = (_post_changed, post_oos, snap_post_verify)
                        error_code = _v_err
                        exit_code = _v_rc
                        error_detail = _v_detail
                        rollback_status = _v_rb
                        changed_files = _post_changed
                        changed_files_count = _post_count
                        out_of_scope_files = _v_oos
                        worktree_checked = True
                        if _v_pending_rb is not None:
                            rollback_status = rollback_changes(*_v_pending_rb, ignored_post)
                    else:
                        _known_post_changed = sorted(
                            post_worktree_diff | post_idx_changed | step_idx_changed | step_ig_changed
                        )
                        _known_post_oos = _find_out_of_scope_files(_known_post_changed, allow_write_globs)
                        if _known_post_oos or (post_head_moved and allow_write_globs):
                            error_code = "scope_violation"
                            exit_code = 3
                            if _known_post_oos:
                                pv_note = f"自检命令产生了超出 --allow-write 白名单的变更 ({len(_known_post_oos)}): {', '.join(_known_post_oos[:6])}"
                            else:
                                pv_note = "自检命令产生了未授权的 Git HEAD 提交变更（越出 --allow-write 工作树白名单）"
                            error_detail = f"{error_detail} | {pv_note}" if error_detail else pv_note
                            changed_files = _known_post_changed or None
                            changed_files_count = len(_known_post_changed) if _known_post_changed else None
                            out_of_scope_files = _known_post_oos
                        elif isolated_candidate and (post_head_moved or bool(post_idx_changed) or bool(step_idx_changed)):
                            if not error_code or error_code in ("compaction_detected", "compaction_degraded"):
                                error_code = "candidate_changed"
                            exit_code = _normalize_contract_exit_code(
                                timed_out=timed_out,
                                interrupted=(failure == "interrupted"),
                                error_code=error_code,
                                compaction_detected=compaction_detected,
                            )
                            error_detail = f"{error_detail} 自检后候选版本或 Git 索引发生变化".strip()
                            changed_files = _known_post_changed or None
                            changed_files_count = len(_known_post_changed) if _known_post_changed else None
                            out_of_scope_files = []
                        else:
                            _v_err = (
                                "snapshot_unavailable"
                                if (not error_code or error_code in ("compaction_detected", "compaction_degraded"))
                                else error_code
                            )
                            _v_rc = _normalize_contract_exit_code(
                                timed_out=timed_out,
                                interrupted=(failure == "interrupted"),
                                error_code=_v_err,
                                compaction_detected=compaction_detected,
                            )
                            error_code = _v_err
                            exit_code = _v_rc
                            error_detail = f"{error_detail} 自检后工作区差异核对失败".strip()
                            changed_files = changed_files_count = None
                            out_of_scope_files = []
                        rollback_status = "unavailable"
                        worktree_checked = True
                else:
                    worktree_checked = True
            if verify_exit_code != 0:
                v_tag = f"[verify_failed rc={verify_exit_code}]"
                v_note = f"{v_tag} {verify_out}".strip() if verify_out else v_tag
                verify_fail_note = _redact_diagnostic_text(v_note, max_chars=260)
                if exit_code in (0, 5) and error_code in ("", "compaction_detected"):
                    exit_code = 1
                    error_code = "verify_failed"
                    error_detail = verify_fail_note
                else:
                    error_detail = f"{verify_fail_note} | {error_detail}" if error_detail else verify_fail_note

        if error_detail:
            error_detail = _redact_diagnostic_text(error_detail, max_chars=560)

        duration = round(time.monotonic() - start_t, 2)
        running_receipt["answer_file"] = None
        try:
            core.atomic_write_text(answer_path, (final_text or "（目标端未返回可见正文）") + "\n", reject_hardlink=True)
            running_receipt["answer_file"] = str(answer_path)
        except (OSError, ValueError) as exc:
            if exit_code in (0, 5):
                exit_code = 1
                error_code = "answer_write_failed"
            error_detail = f"{error_detail} 答复写入失败 ({type(exc).__name__})".strip()
        if final_text:
            redacted_head = _redact_diagnostic_text(final_text[:1024], max_chars=1024)
            body_summary = redacted_head[:300] + ("..." if (len(redacted_head) > 300 or len(final_text) > 1024) else "")
            if verify_fail_note:
                summary_text = f"[{error_code} | cleanup={cleanup_status}] {verify_fail_note[:220]} | {redacted_head[:160]}"
            elif error_code and error_code not in ("compaction_detected", "compaction_degraded"):
                summary_text = f"[{error_code} | cleanup={cleanup_status}] {body_summary}"
            else:
                summary_text = body_summary
        else:
            err_tag = error_code or "no_output"
            if verify_fail_note:
                summary_text = f"[{err_tag} | cleanup={cleanup_status}] {verify_fail_note[:220]}"
                if stream_error_detail:
                    summary_text += f" | {_redact_diagnostic_text(stream_error_detail, max_chars=100)}"
            elif error_detail:
                summary_text = f"[{err_tag} | cleanup={cleanup_status}] {error_detail[:260]}"
            else:
                summary_text = f"[{err_tag} | cleanup={cleanup_status}]"

        verdict, rev_token = _compute_receipt_verdict(
            eff_readonly=eff_readonly,
            exit_code=exit_code,
            error_code=error_code,
            verify_exit_code=verify_exit_code,
            final_text=final_text,
            compaction_detected=compaction_detected,
        )
        if eff_readonly and compaction_detected:
            if verdict == "review_approved":
                verdict = "needs_evidence"
            peak_tag = str(peak_input_tokens) if type(peak_input_tokens) is int else "unknown"
            compact_head = f"[COMPACTED peak_in={peak_tag} | 发生上下文压缩:须主会话核对源码原文件行号或缩小分片重新审查]"
            summary_text = f"{compact_head} {summary_text}".strip()
        finished_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        raw_proc_rc = proc.returncode if proc is not None else None
        receipt_body: dict[str, Any] = {
            **running_receipt,
            **model_info,
            "ok": exit_code == 0,
            "raw_review_decision_token": raw_rev_token,
            "review_decision_explicit": raw_rev_token is not None,
            "timestamp": finished_iso,
            "duration_sec": duration,
            "cleanup_status": cleanup_status,
            "stderr_line_count": stderr_buf.total_count,
            "timed_out": timed_out,
            "cumulative_input_tokens": parsed["cumulative_input_tokens"],
            "peak_is_upper_bound": parsed["peak_is_upper_bound"],
            "error_detail": error_detail or None,
            "denied_actions": parsed["denied_actions"] or None,
            "denied_tools": parsed["denied_tools"] or None,
            "changed_files": changed_files,
            "changed_files_count": changed_files_count,
            "out_of_scope_files": out_of_scope_files or None,
            "scope_violation": bool(
                out_of_scope_files
                or (eff_readonly and changed_files)
                or error_code in ("scope_violation", "readonly_violation")
            ),
            "snapshot_timing": "before_primary_and_after_verify",
            "rollback_status": rollback_status,
            "verify_exit_code": verify_exit_code,
            "summary": summary_text,
        }
        receipt = _ensure_receipt_contract(
            receipt_body,
            client=canon,
            model=resolved_model,
            preset=preset,
            status="completed",
            verdict=verdict,
            exit_code=exit_code,
            process_exit_code=raw_proc_rc,
            error_code=error_code or None,
            review_decision_token=rev_token,
            compaction_detected=compaction_detected,
            peak_input_tokens=peak_input_tokens,
        )
        written_rcpt_path = _safe_write_terminal_receipt(json_path, receipt, work_dir=work_dir)
        committed_exit_code = exit_code
        terminal_receipt_written = True
        receipt["receipt_file"] = str(written_rcpt_path)
        with contextlib.suppress(OSError):
            core.win_fs_path(running_json_path).unlink(missing_ok=True)
        _safe_project_finished(receipt)
        return exit_code, {**receipt, "final_text": final_text}
    except (KeyboardInterrupt, _SignalInterrupt) as exc:
        aborted_by_interrupt = True
        aborted_sig_code = 130
        caught_interrupt = exc
        raise
    except Exception as exc:
        disk_hit = _read_existing_terminal_receipt()
        if terminal_receipt_written or disk_hit is not None:
            terminal_receipt_written = True
            disk_rc, disk_obj = disk_hit if disk_hit is not None else (None, None)
            eff_rc = (
                disk_rc
                if disk_rc is not None
                else (committed_exit_code if committed_exit_code in core.PEER_EXIT_CODES else 1)
            )
            committed_exit_code = eff_rc
            eff_obj = disk_obj if disk_obj is not None else receipt
            if running_receipt_written:
                with contextlib.suppress(OSError):
                    core.win_fs_path(running_json_path).unlink(missing_ok=True)
            if eff_obj:
                with contextlib.suppress(OSError, ValueError):
                    _safe_project_finished(eff_obj)
            return eff_rc, {**eff_obj, "final_text": final_text}
        if running_receipt_written:
            if not worktree_checked:
                changed_files = None
                changed_files_count = None
                out_of_scope_files = []
                rollback_status = "not_checked_interrupted"
            err_note = _redact_diagnostic_text(f"internal_error: {type(exc).__name__}")
            if worktree_checked and error_code in ("scope_violation", "readonly_violation"):
                fb_err = error_code
                fb_rc = 3 if error_code == "scope_violation" else 1
                fb_verdict = "rejected_scope_violation"
                base_det = _redact_diagnostic_text(error_detail, max_chars=500) if error_detail else fb_err
                fb_detail = _redact_diagnostic_text(f"{base_det} | {err_note}", max_chars=560)
            else:
                fb_err = "internal_error"
                fb_rc = 1
                fb_verdict = "failed_process"
                fb_detail = err_note
            fallback_receipt = _build_fallback_receipt(fb_err, fb_rc, fb_verdict, fb_detail)
            committed_exit_code = fb_rc
            with contextlib.suppress(OSError, ValueError):
                written_fb = _safe_write_terminal_receipt(json_path, fallback_receipt, work_dir=work_dir)
                terminal_receipt_written = True
                fallback_receipt["receipt_file"] = str(written_fb)
            if running_receipt_written:
                with contextlib.suppress(OSError):
                    core.win_fs_path(running_json_path).unlink(missing_ok=True)
            with contextlib.suppress(OSError, ValueError):
                _safe_project_finished(fallback_receipt)
            return fb_rc, {**fallback_receipt, "final_text": final_text}
        raise
    finally:
        try:
            active_exc = sys.exc_info()[1]
            intr_exc = active_exc if isinstance(active_exc, (KeyboardInterrupt, _SignalInterrupt)) else caught_interrupt
            if running_receipt_written and not terminal_receipt_written:
                disk_hit = _read_existing_terminal_receipt()
                if disk_hit is not None:
                    disk_rc, disk_obj = disk_hit
                    terminal_receipt_written = True
                    committed_exit_code = disk_rc
                    if running_receipt_written:
                        with contextlib.suppress(OSError):
                            core.win_fs_path(running_json_path).unlink(missing_ok=True)
                    with contextlib.suppress(OSError, ValueError):
                        _safe_project_finished(disk_obj)
                    if intr_exc is not None:
                        with contextlib.suppress(AttributeError, TypeError):
                            setattr(intr_exc, "terminal_exit_code", disk_rc)
                else:
                    if not worktree_checked:
                        changed_files = None
                        changed_files_count = None
                        out_of_scope_files = []
                        rollback_status = "not_checked_interrupted"
                    if worktree_checked and error_code in ("scope_violation", "readonly_violation"):
                        fb_err = error_code
                        fb_rc = 3 if error_code == "scope_violation" else 1
                        fb_verdict = "rejected_scope_violation"
                        fb_detail = _redact_diagnostic_text(error_detail, max_chars=560) if error_detail else fb_err
                    else:
                        fb_err = (
                            "interrupted"
                            if (aborted_by_interrupt or failure == "interrupted" or intr_exc is not None)
                            else "internal_error"
                        )
                        fb_rc = 130 if fb_err == "interrupted" else 1
                        fb_verdict = "failed_process"
                        fb_detail = fb_err
                    fallback_receipt = _build_fallback_receipt(fb_err, fb_rc, fb_verdict, fb_detail)
                    with contextlib.suppress(OSError, ValueError):
                        written_fb = _safe_write_terminal_receipt(json_path, fallback_receipt, work_dir=work_dir)
                        committed_exit_code = fb_rc
                        terminal_receipt_written = True
                        fallback_receipt["receipt_file"] = str(written_fb)
                    if running_receipt_written:
                        with contextlib.suppress(OSError):
                            core.win_fs_path(running_json_path).unlink(missing_ok=True)
                    with contextlib.suppress(OSError, ValueError):
                        _safe_project_finished(fallback_receipt)
                    after_hit = _read_existing_terminal_receipt()
                    final_sig_rc = after_hit[0] if after_hit is not None else fb_rc
                    if intr_exc is not None:
                        with contextlib.suppress(AttributeError, TypeError):
                            setattr(intr_exc, "terminal_exit_code", final_sig_rc)
            elif terminal_receipt_written:
                if running_receipt_written:
                    with contextlib.suppress(OSError):
                        core.win_fs_path(running_json_path).unlink(missing_ok=True)
                if not finished_projected:
                    proj_cand = (_read_existing_terminal_receipt() or (None, receipt))[1]
                    with contextlib.suppress(OSError, ValueError):
                        _safe_project_finished(proj_cand)
                if intr_exc is not None:
                    sync_rc = committed_exit_code if committed_exit_code in core.PEER_EXIT_CODES else exit_code
                    if sync_rc in core.PEER_EXIT_CODES:
                        with contextlib.suppress(AttributeError, TypeError):
                            setattr(intr_exc, "terminal_exit_code", sync_rc)
            if running_receipt_written:
                with contextlib.suppress(OSError):
                    core.win_fs_path(running_json_path).unlink(missing_ok=True)
        except (KeyboardInterrupt, _SignalInterrupt) as fin_sig:
            fin_hit = _read_existing_terminal_receipt()
            if fin_hit is not None:
                fin_rc: int | None = fin_hit[0]
            else:
                fin_rc = committed_exit_code if committed_exit_code in core.PEER_EXIT_CODES else None
            if not finished_projected:
                fin_cand = fin_hit[1] if fin_hit is not None else receipt
                with contextlib.suppress(OSError, ValueError):
                    _safe_project_finished(fin_cand)
            if running_receipt_written:
                with contextlib.suppress(OSError):
                    core.win_fs_path(running_json_path).unlink(missing_ok=True)
            if fin_rc in core.PEER_EXIT_CODES:
                with contextlib.suppress(AttributeError, TypeError):
                    setattr(fin_sig, "terminal_exit_code", fin_rc)
            raise


class _PromptOnce(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            raise argparse.ArgumentError(self, "提示词来源只能指定一次")
        setattr(namespace, self.dest, values)


class _PromptTooLarge(ValueError):
    """提示词本身已超出分片字节上限。"""


def _read_peer_prompt(args: argparse.Namespace, headless: bool) -> str:
    limit = _slice_byte_limit(args.audit)
    if args.prompt_file is not None:
        base_cwd = core.strip_win_extended_drive(_expand_workdir(Path(args.cwd)).absolute())
        try:
            pf_exp = Path(args.prompt_file).expanduser()
        except RuntimeError as exc:
            raise ValueError(f"无法解析输入文件路径中的用户主目录: {args.prompt_file}") from exc
        path = core.strip_win_extended_drive((pf_exp if pf_exp.is_absolute() else (base_cwd / pf_exp)).absolute())
        if not core.is_safe_local_path(base_cwd) or not core.is_safe_local_path(path):
            raise ValueError(f"输入文件路径不安全: {path}")
        target = core.win_fs_path(path)
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        # 无 O_NOFOLLOW 时，用不跟随软链的路径身份核对打开的句柄。
        anchor = None if nofollow else target.lstat()
        if anchor is not None and (not stat.S_ISREG(anchor.st_mode) or anchor.st_nlink != 1):
            raise ValueError(f"输入须为无硬链接的普通文件: {path}")
        flags = os.O_RDONLY | nofollow | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(target, flags)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise ValueError(f"输入须为无硬链接的普通文件: {path}")
            if anchor is not None and not os.path.samestat(st, anchor):
                raise ValueError(f"输入文件打开时身份发生变化: {path}")
            if st.st_size > limit:
                raise _PromptTooLarge
            raw = bytearray()
            while chunk := os.read(fd, min(16 * 1024, limit + 1 - len(raw))):
                raw.extend(chunk)
                if len(raw) > limit:
                    raise _PromptTooLarge
            st_after = os.fstat(fd)
            if (
                not os.path.samestat(st_after, st)
                or st_after.st_nlink != 1
                or len(raw) != st.st_size
                or st_after.st_size != len(raw)
            ):
                raise ValueError(f"输入文件读取期间被截短或发生变化: {path}")
        finally:
            os.close(fd)
        return raw.decode("utf-8")
    if args.prompt is None:
        if args.dry_run or not headless or sys.stdin is None or sys.stdin.isatty():
            return ""
    elif args.prompt != "-":
        if len(args.prompt) > limit or len(args.prompt.encode("utf-8")) > limit:
            raise _PromptTooLarge
        return args.prompt

    if sys.stdin is None:
        raise ValueError("标准输入不可用")
    stream = getattr(sys.stdin, "buffer", sys.stdin)
    raw = bytearray()
    while chunk := stream.read(min(16 * 1024, limit + 1 - len(raw))):
        raw.extend(chunk.encode("utf-8") if isinstance(chunk, str) else chunk)
        if len(raw) > limit:
            raise _PromptTooLarge
    return raw.decode("utf-8")


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="五客户端跨端调用与离线临时选型卡")
    p.add_argument("--discover", action="store_true", help="探测五端 CLI、模型目录与只读凭据状态")
    p.add_argument("--json", action="store_true", help="以 JSON 输出 --discover 结果")
    p.add_argument("--card", action="store_true", help="生成离线临时 HTML 选型卡（标准输出小于 200 字节）")
    p.add_argument("--target", default="", help="目标端: agy | codex | claude | dsh | opencode")
    p.add_argument("--cwd", default=".", help="任务工作目录")
    p.add_argument("--receipt-dir", default="", help="回执目录，默认使用工作区对应的本机状态目录")
    p.add_argument("--preset", default="review", choices=tuple(PRESETS.keys()))
    p.add_argument("--model", default="")
    p.add_argument("--effort", default="")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--prompt", action=_PromptOnce, help="指令文本，传入 - 时从标准输入读取 UTF-8")
    source.add_argument("--prompt-file", action=_PromptOnce, metavar="PATH", help="相对于 --cwd 的 UTF-8 指令文件")
    p.add_argument("--timeout", type=float, default=0)
    p.add_argument("--dsh-auth", default="auto", choices=("auto", "native", "saved", "account"))
    p.add_argument("--verify-cmd", default="", help="可写跨端任务结束后在工作目录执行的确定性自检命令")
    p.add_argument("--allow-write", action="append", default=[], help="可写模式下允许修改的相对路径通配模式（可重复指定），越界拒绝并回滚")
    p.add_argument("--isolated-candidate", action="store_true", help="调用方确认独占隔离候选目录，允许在检测到违规时回滚全部工作树改动")
    p.add_argument("--slice-file", dest="slice_files", action="append", default=[], help="分片文件 path 或 path#L起行-L止行（可重复，禁目录与通配符）")
    p.add_argument("--audit", action="store_true", help="启用独立审查体积上限模式（UTF-8 原始字节上限收紧至 120 KiB）")
    p.add_argument("--fanout", type=int, default=1, help="主会话单轮并发子任务数（上限 6）")
    p.add_argument("--context-window", type=int, default=0, help="可选显式指定目标模型净上下文窗口 Token 数")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--headless", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--readonly", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--skills", action=argparse.BooleanOptionalAction, default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.card:
        _path, _uri, short_line = select_card.generate_selection_card()
        print(short_line)
        return 0
    if args.discover:
        data = catalog.discover_fleet()
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            for c, info in data["clients"].items():
                ver = info["cli_version"] or ("已安装" if info["installed"] else "未发现")
                auth = "就绪" if info["auth_ready"] else "待认证"
                mnames = ", ".join(m["slug"] for m in info["models"][:5]) or "默认"
                print(f"- {c}: {ver} | 认证:{auth} | 模型:{mnames}")
        return 0
    if not args.target:
        print("请指定 --target <agy|codex|claude|dsh|opencode>，或使用 --card 或 --discover", file=sys.stderr)
        return 2
    eff_headless, _, _ = apply_preset(args.preset, headless=args.headless, readonly=args.readonly, skills=args.skills)
    try:
        prompt = _read_peer_prompt(args, eff_headless)
    except (KeyboardInterrupt, _SignalInterrupt):
        return 130
    except (OSError, ValueError) as exc:
        if isinstance(exc, _PromptTooLarge):
            rc, error, reason = 4, "slice_budget_exceeded", f"提示词超过 {_slice_byte_limit(args.audit)} 字节"
            if args.slice_files:
                try:
                    files = _preflight_slice_files(args.slice_files, cwd=_expand_workdir(Path(args.cwd)))
                except (OSError, ValueError) as invalid:
                    rc, error, reason = 2, "invalid_arguments", str(invalid)
                else:
                    if files is None:
                        error, reason = "directory_wildcard_forbidden", "分片文件白名单不得含目录或通配符"
        else:
            rc, error, reason = 2, "invalid_arguments", str(exc)
        try:
            canon_t = catalog.canonical_target(args.target)
        except ValueError:
            canon_t = str(args.target or "")
        failure = _ensure_receipt_contract(
            {"ok": False, "error": error, "reason": reason},
            client=canon_t,
            model=str(args.model or ""),
            preset=str(args.preset or "review"),
            status="rejected",
            verdict="rejected_budget_exceeded" if rc == 4 else "rejected_preflight",
            exit_code=rc,
            process_exit_code=None,
            error_code=error,
        )
        print(json.dumps(failure, ensure_ascii=False))
        return rc
    code: int | None = None
    committed_sig_rc: int | None = None
    prev_signals: dict[int, Any] = {}
    try:
        try:
            if threading.current_thread() is threading.main_thread() and not args.dry_run:
                signal_handled = False

                def _on_term_signal(signum: int, _frame: Any) -> None:
                    nonlocal signal_handled
                    if not signal_handled:
                        signal_handled = True
                        raise _SignalInterrupt(signum)

                for sig_name in ("SIGTERM", "SIGBREAK"):
                    sig_obj = getattr(signal, sig_name, None)
                    if sig_obj is not None:
                        with contextlib.suppress(ValueError, OSError):
                            prev_h = signal.getsignal(sig_obj)
                            signal.signal(sig_obj, _on_term_signal)
                            prev_signals[sig_obj] = prev_h
            code, result = run_peer(
                target=args.target,
                cwd=Path(args.cwd),
                prompt=prompt,
                preset=args.preset,
                model=args.model,
                effort=args.effort,
                headless=args.headless,
                readonly=args.readonly,
                skills=args.skills,
                timeout=args.timeout,
                dsh_auth=args.dsh_auth,
                dry_run=args.dry_run,
                receipt_dir=args.receipt_dir,
                verify_cmd=args.verify_cmd,
                allow_write=args.allow_write,
                isolated_candidate=args.isolated_candidate,
                slice_files=args.slice_files or None,
                audit_mode=args.audit,
                fanout=args.fanout,
                context_window_override=args.context_window,
            )
        except (ValueError, OSError) as exc:
            code = 2
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        except (KeyboardInterrupt, _SignalInterrupt) as exc:
            raw_sig_rc = getattr(exc, "terminal_exit_code", 130)
            committed_sig_rc = raw_sig_rc if (type(raw_sig_rc) is int and raw_sig_rc in core.PEER_EXIT_CODES) else 130
            return committed_sig_rc
        finally:
            deferred_fin_sig: BaseException | None = None
            for sig_obj, prev_h in prev_signals.items():
                if callable(prev_h) or prev_h in (signal.SIG_DFL, signal.SIG_IGN):
                    try:
                        signal.signal(sig_obj, prev_h)
                    except (ValueError, OSError):
                        pass
                    except (KeyboardInterrupt, _SignalInterrupt) as sig_exc:
                        deferred_fin_sig = sig_exc
            if deferred_fin_sig is not None:
                raise deferred_fin_sig

        if args.dry_run or result.get("launched_interactive") or (code != 0 and not result.get("final_text")):
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(result.get("final_text") or "")
            tail = (
                f"\n[peer_agent] target={result.get('target') or result.get('client')} exit={code} "
                f"resolved_model={result.get('actual_model')} confirmed_model={result.get('confirmed_model')} "
                f"verdict={result.get('verdict')} rollback={result.get('rollback_status')} "
                f"cleanup={result.get('cleanup_status') or 'not_required'}"
            )
            if result.get("peak_input_tokens") is not None:
                tail += f" peak_in={result['peak_input_tokens']}"
            if result.get("compaction_detected"):
                tail += " compacted=true"
            if result.get("error_code"):
                tail += f" error={result['error_code']}"
            if result.get("verify_exit_code") is not None:
                tail += f" verify_rc={result['verify_exit_code']}"
            if result.get("receipt_file"):
                tail += f" receipt={result['receipt_file']}"
            print(tail)
        return code
    except (KeyboardInterrupt, _SignalInterrupt) as exc:
        if type(code) is int and code in core.PEER_EXIT_CODES:
            return code
        if type(committed_sig_rc) is int and committed_sig_rc in core.PEER_EXIT_CODES:
            return committed_sig_rc
        sig_rc = getattr(exc, "terminal_exit_code", 130)
        return sig_rc if (type(sig_rc) is int and sig_rc in core.PEER_EXIT_CODES) else 130


if __name__ == "__main__":
    raise SystemExit(main())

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
import hashlib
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
from collections import deque
from pathlib import Path
from typing import Any, Sequence

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file() and str(_SCRIPTS.parent.parent) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l2_interop import catalog, select_card, slice_budget
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import catalog  # type: ignore[no-redef]
    import core  # type: ignore[no-redef]
    import select_card  # type: ignore[no-redef]
    try:
        import slice_budget  # type: ignore[no-redef]
    except ModuleNotFoundError:
        slice_budget = None  # type: ignore[assignment]

core.ensure_utf8_stdio()

PRESETS: dict[str, tuple[bool, bool, bool]] = {
    # preset -> (headless, readonly, skills)
    "review": (True, True, True),
    "clean": (True, True, False),
    "work": (True, False, True),
    "interactive": (False, False, True),
}

_CURLY_QUOTE_TRANSLATION = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u02bc": "'",
    "\uff07": "'",
    "\u201c": '"',
    "\u201d": '"',
})


def _normalize_quotes(text: str) -> str:
    """将弯单引号与弯双引号折叠为标准 ASCII 引号，防止错误模式因排版引号漏判。"""
    return (text or "").translate(_CURLY_QUOTE_TRANSLATION)


_STOP_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "insufficient_balance",
        re.compile(
            r"\b(?:insufficient_balance|insufficient[ _]+(?:credit[ _]+)?balance|balance[ _]+insufficient"
            r"|credit\s+balance\s+is\s+too\s+low|http[ \t]*402\b|payment\s+required)\b",
            re.I,
        ),
    ),
    (
        "missing_credential",
        re.compile(
            r"\b(?:missing_credential|provider\.auth|authentication_error|invalid_api_key"
            r"|not\s+logged\s+in|account_sign_in_required|authentication\s+fails)\b",
            re.I,
        ),
    ),
    (
        "quota_exhausted",
        re.compile(
            r"\b(?:quota_exhausted|provider\.quota|provider\.rate[-_]limit|rate_limit_exceeded|rate_limit_error"
            r"|insufficient_quota|usage\s+limit(?:\s+reached|\s+exceeded)?|hit\s+your\s+usage\s+limit"
            r"|you've\s+hit\s+your\s+usage\s+limit|spend(?:ing)?\s+cap(?:\s+reached)?"
            r"|quota\s+exceeded|exceeded\s+your\s+current\s+quota)\b"
            r"|(?:doesn't|does\s+not)\s+have\s+an\s+eligible\s+[^\r\n\"]{1,80}\s+plan\b",
            re.I,
        ),
    ),
)
_NON_RETRYABLE_ERROR_CODES: frozenset[str] = frozenset({
    "quota_exhausted",
    "insufficient_balance",
    "missing_credential",
    "action_denied",
    "scope_violation",
    "readonly_violation",
    "slice_budget_exceeded",
    "directory_wildcard_forbidden",
    "invalid_arguments",
    "nested_peer_blocked",
    "binary_not_found",
    "readonly_config_unverified",
})
_DSH_SKILL_PLUGINS: tuple[str, ...] = ("skill", "skill-filesystem", "tool-skill", "upstream-skills")
_OPENCODE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")
_OPENCODE_READONLY_ENV_FLAGS: dict[str, str] = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
}
_OPENCODE_CLEAN_ENV_FLAGS: dict[str, str] = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE_SKILLS": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE_PROMPT": "1",
}
_AGY_TERMINAL_OK_STATUSES: frozenset[str] = frozenset({"SUCCESS", "OK", "COMPLETED"})
_AGY_TERMINAL_ERR_STATUSES: frozenset[str] = frozenset({"ERROR", "CANCELED", "CANCELLED", "INTERRUPTED", "INVALID", "WAITING", "RUNNING"})
_AGY_TERMINAL_ALL_STATUSES: frozenset[str] = _AGY_TERMINAL_OK_STATUSES | _AGY_TERMINAL_ERR_STATUSES
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_CODEX_BENIGN_ERROR_PREFIXES: tuple[str, ...] = (
    "Codex is ignoring ",
    "`[features].codex_hooks` is deprecated",
    "Under-development features enabled:",
)
_CMD_META_RE = re.compile(r'[&|<>^%"!\r\n\x00]')
_SAFE_CODEX_EFFORT_ARG_RE = re.compile(r'model_reasoning_effort="[a-z]+"')
_NPM_SHIM_SCRIPT_RE = re.compile(
    r'(?:"%_prog%"|"(?:%~dp0|%dp0%)[\\/]*node\.exe"|\bnode(?:\.exe)?)\s+'
    r'"(?:%~dp0|%dp0%)[\\/]*([^"\r\n]+\.(?:js|mjs|cjs))"\s+%\*',
    re.I,
)
_NPM_SHIM_SET_LINE_RE = re.compile(r"^\s*@?set\s+", re.I)
_NPM_SHIM_ALLOWED_SET_RE = re.compile(r'^\s*@?set\s+"?(?:dp0|_prog|pathext)=', re.I)
_MAX_BUFFERED_STDOUT_BYTES = 16 * 1024 * 1024
_MAX_BUFFERED_STDERR_BYTES = 2 * 1024 * 1024
_MAX_VERIFY_OUTPUT_BYTES = 64 * 1024
_GIT_HASH_MAX_BYTES = 4 * 1024 * 1024
_VERIFY_CMD_TIMEOUT_SEC = 120.0
_QUOTA_AUTH_ERROR_CODES: frozenset[str] = frozenset({"quota_exhausted", "insufficient_balance", "missing_credential"})
_DIAG_YA29_RE = re.compile(r"ya29\.[0-9A-Za-z._-]{7,}[0-9A-Za-z_-]")
_DIAG_URL_CREDS_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)([^/\s@]+)@")
_DIAG_PASSWD_KV_RE = re.compile(
    r"""(?i)(["']?(?:password|passwd|密码|口令)["']?\s*[:=：]\s*)(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s"',;})\]>]+)"""
)
_DIAG_CLI_SECRET_ARG_RE = re.compile(
    r"""(?i)((?:\bsshpass[ \t]+-p|--(?:password|passwd|api[-_]?key|access[-_]?token|auth[-_]?token|secret|token))(?:=|\s+))(?:"[^"\r\n]*"|'[^'\r\n]*'|\S+)"""
)
_DIAG_EXPECT_SEND_RE = re.compile(
    r"""(?i)(\bsend(?:[ \t]+--)?[ \t]+)(?:"[^"\r\n]*\\r"|'[^'\r\n]*\\r')"""
)
_EXPLICIT_BALANCE_RE = re.compile(
    r"\b(?:insufficient[_ ]+(?:credit[_ ]+)?balance|balance[_ ]+insufficient|credit\s+balance\s+is\s+too\s+low|http[ \t]*402)\b",
    re.I,
)
_FORBIDDEN_YAML_BREAK_CHARS: tuple[str, ...] = ("\x85", "\u2028", "\u2029", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x00")
_POLLUTED_EVENT_KINDS: frozenset[str] = frozenset({
    "tool_result",
    "tool_use",
    "user",
    "function_call_output",
    "custom_tool_call_output",
})
_POLLUTED_ROLES: frozenset[str] = frozenset({"user", "human", "tool"})
_TOOL_ONLY_EVENT_KINDS: frozenset[str] = frozenset({
    "tool_result",
    "tool_use",
    "function_call_output",
    "custom_tool_call_output",
})
_NESTED_TOOL_OUTPUT_BLOCK_TYPES: frozenset[str] = frozenset({
    "tool_result",
    "function_call_output",
    "custom_tool_call_output",
})
_CLAUDE_COMPACT_SUBTYPES: frozenset[str] = frozenset({
    "compact_boundary",
    "microcompact_boundary",
    "compact",
    "compacted",
    "auto_compact",
})
_CODEX_TOP_COMPACT_TYPES: frozenset[str] = frozenset({
    "compacted",
    "context_compacted",
    "thread.compacted",
    "turn.compacted",
})
_CODEX_ITEM_COMPACT_TYPES: frozenset[str] = frozenset({"compaction", "context_compaction"})
_CODEX_PAYLOAD_COMPACT_TYPES: frozenset[str] = frozenset({
    "compacted",
    "context_compacted",
    "thread_compacted",
    "auto_compact",
})
_CODEX_TOOL_ITEM_TYPES: frozenset[str] = frozenset({
    "command_execution",
    "mcp_tool_call",
    "tool_call",
    "function_call",
    "custom_tool_call",
    "file_change",
    "web_search",
    "web_search_call",
    "local_shell_call",
    "collab_tool_call",
})
_CODEX_TOOL_PAYLOAD_TYPES: frozenset[str] = frozenset({
    "exec_command_begin",
    "exec_command_end",
    "mcp_tool_call_begin",
    "mcp_tool_call_end",
    "patch_apply_begin",
    "patch_apply_end",
    "function_call",
    "custom_tool_call",
})
_AGY_COMPACT_TOKENS: frozenset[str] = frozenset({
    "compact",
    "compacted",
    "compaction",
    "post_compact",
    "context_compacted",
})
_DSH_COMPACT_TYPES: frozenset[str] = frozenset({
    "compact",
    "compacted",
    "compaction",
    "session/compacted",
    "context/compacted",
})
_OPENCODE_TOP_COMPACT_TYPES: frozenset[str] = frozenset({"compaction", "session.compacted"})


class _SignalInterrupt(BaseException):
    """捕获外层温和终止信号（SIGTERM / SIGBREAK），确保走完 finally 会话清理与终态回执写入。"""

    def __init__(self, signum: int) -> None:
        super().__init__(f"terminated by signal {signum}")
        self.signum = signum


def _mask_quoted_or_plain_kv(match: re.Match[str]) -> str:
    prefix = match.group(1)
    val = match.group(0)[len(prefix):]
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        return f"{prefix}{val[0]}<REDACTED_KEY>{val[0]}"
    return f"{prefix}<REDACTED_KEY>"


def _redact_diagnostic_text(text: str, *, max_chars: int = 320) -> str:
    """对错误详情、摘要与自检命令展示串脱敏（擦除令牌、密钥、邮箱、手机号、SSH 命令行口令与口令字段）。"""
    raw = core.sanitize_surrogates(str(text or "")).strip()
    if not raw:
        return ""
    out = _DIAG_YA29_RE.sub("<REDACTED_KEY>", raw)
    out = catalog._CC_SECRET_RE.sub("<REDACTED_KEY>", out)
    out = _DIAG_URL_CREDS_RE.sub(r"\1<REDACTED>@", out)
    out = _DIAG_CLI_SECRET_ARG_RE.sub(_mask_quoted_or_plain_kv, out)
    out = _DIAG_EXPECT_SEND_RE.sub(r'\1"<REDACTED_KEY>\\r"', out)
    out = _DIAG_PASSWD_KV_RE.sub(_mask_quoted_or_plain_kv, out)
    out = catalog._CC_EMAIL_RE.sub("<EMAIL>", out)
    out = catalog._CC_PHONE_RE.sub("<PHONE>", out)
    out = re.sub(r"\s+", " ", out).strip()
    if len(out) > max_chars:
        return out[: max(16, max_chars - 3)].rstrip() + "..."
    return out


class _BoundedLineBuffer:
    """有界内存行缓冲（超预算时淘汰最旧行，保留完整磁盘日志与精确行计数）。"""

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max(1024, max_bytes)
        self.lines: deque[str] = deque()
        self._sizes: deque[int] = deque()
        self.total_bytes = 0
        self.total_count = 0
        self.dropped_oversize = False

    def append(self, line: str) -> None:
        self.total_count += 1
        sz = len(line.encode("utf-8", errors="replace"))
        if sz > self.max_bytes:
            self.dropped_oversize = True
            return
        while self.lines and (self.total_bytes + sz) > self.max_bytes:
            self.lines.popleft()
            self.total_bytes -= self._sizes.popleft()
        self.lines.append(line)
        self._sizes.append(sz)
        self.total_bytes += sz


def _is_batch_wrapper(exe: str) -> bool:
    return Path(exe).suffix.lower() in (".cmd", ".bat")


def _resolve_npm_cmd_shim(exe: str) -> list[str] | None:
    """将标准 npm `.cmd` 包装脚本直接解析为 [node_exe, entry_js]，绕开 cmd.exe 解释层。"""
    if not exe or not _is_batch_wrapper(exe):
        return None
    cmd_path = Path(exe)
    if not core.is_safe_local_path(cmd_path) or not cmd_path.is_file():
        return None
    try:
        text = core.read_bounded_bytes(cmd_path, 64 * 1024).decode("utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return None
    if re.search(r"(?i)ELECTRON_RUN_AS_NODE", text):
        return None
    for ln in text.splitlines():
        if _NPM_SHIM_SET_LINE_RE.match(ln) and not _NPM_SHIM_ALLOWED_SET_RE.match(ln):
            return None
    m = _NPM_SHIM_SCRIPT_RE.search(text)
    if not m:
        return None
    rel_script = m.group(1).strip().replace("\\", "/")
    if not rel_script or "\x00" in rel_script:
        return None
    try:
        entry_js = (cmd_path.parent / rel_script).resolve()
    except OSError:
        return None
    if not core.is_safe_local_path(entry_js) or not entry_js.is_file():
        return None
    node_candidates: list[Path] = [cmd_path.parent / "node.exe"]
    if os.name != "nt":
        node_candidates.append(cmd_path.parent / "node")
    for name in (("node.exe", "node") if os.name == "nt" else ("node", "node.exe")):
        found = shutil.which(name)
        if found:
            node_candidates.append(Path(found))
    for cand in node_candidates:
        if core.is_safe_local_path(cand) and cand.is_file() and not _is_batch_wrapper(str(cand)):
            return [str(cand), str(entry_js)]
    return None


def _validate_batch_argv(cmd: list[str], *, allow_dry_placeholder: bool = False) -> None:
    """调用 Windows `.cmd` 或 `.bat` 包装器时拦截一切含 cmd.exe 元字符的非白名单参数。"""
    if not cmd or not _is_batch_wrapper(cmd[0]):
        return
    for arg in cmd[1:]:
        if _SAFE_CODEX_EFFORT_ARG_RE.fullmatch(arg):
            continue
        if allow_dry_placeholder and arg == "<temp_dsh_overlay.json>":
            continue
        if _CMD_META_RE.search(arg):
            raise ValueError(f"Windows 批处理包装器拒绝包含 cmd.exe 元字符的参数: {arg!r}")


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


def _is_benign_codex_error(message: str) -> bool:
    """Codex 0.178 启动时以 item.completed/error 输出配置告警，不能当作失败事件。"""
    return any(message.lstrip().startswith(prefix) for prefix in _CODEX_BENIGN_ERROR_PREFIXES)


def apply_preset(
    preset: str,
    *,
    headless: bool | None = None,
    readonly: bool | None = None,
    skills: bool | None = None,
) -> tuple[bool, bool, bool]:
    p = (preset or "review").strip().lower()
    if p not in PRESETS:
        raise ValueError(f"无效的 preset: {preset}")
    h, r, s = PRESETS[p]
    return (h if headless is None else headless, r if readonly is None else readonly, s if skills is None else skills)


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


def build_dsh_patch_overlay(
    *,
    model: str = "",
    effort: str = "",
    dsh_auth: str = "native",
    ephemeral_root: str | Path = "",
    skills: bool = True,
) -> list[dict[str, Any]]:
    """构造供 DSH `0.2.2+` 与 `0.3.0+` `--patch <file.json>` 使用的覆盖层数组。"""
    model_clean = catalog.validate_model_name(model)
    effort_clean = catalog.validate_effort(effort, "dsh")
    overlay: list[dict[str, Any]] = []
    patch_cfg: dict[str, Any] = {}
    if dsh_auth == "account":
        overlay.extend({"id": name, "disabled": False} for name in ("credentials", "authorization", "deepseek-account"))
        patch_cfg["provider"] = "deepseek-account"
    elif dsh_auth == "saved":
        overlay.extend({"id": name, "disabled": False} for name in ("credentials", "authorization"))
        patch_cfg["provider"] = "deepseek-official"
    if model_clean:
        patch_cfg["model"] = model_clean
    if effort_clean:
        patch_cfg["reasoningEffort"] = effort_clean
    if patch_cfg:
        if ("reasoningEffort" in patch_cfg or "provider" in patch_cfg) and not model_clean:
            raise ValueError("DSH 指定推理挡位或认证覆盖时必须同时指定 --model")
        if "provider" not in patch_cfg:
            patch_cfg["provider"] = "deepseek-official"
        overlay.append({"id": "agent-default-model", "config": patch_cfg})
    if not skills:
        overlay.extend({"id": name, "disabled": True} for name in _DSH_SKILL_PLUGINS)
    root_text = str(ephemeral_root).strip()
    if root_text:
        base_root = Path(root_text)
        overlay.append({"id": "session-persistence-jsonl", "config": {"root": str(base_root / "sessions")}})
        overlay.append({"id": "spill-local", "config": {"root": str(base_root / "spills")}})
        overlay.append({"id": "storage-json", "config": {"root": str(base_root / "storages")}})
    return overlay


def format_opencode_model_selector(model: str, effort: str = "") -> str:
    """组装 OpenCode `<provider>/<model>` 与可选 `#<effort>` 选择器，冲突、无供应商前缀或非法字符直接报错拒绝。"""
    base, inline_var = catalog.split_model_and_variant(model, "opencode")
    eff_clean = catalog.validate_effort(effort, "opencode")
    if inline_var and eff_clean and inline_var != eff_clean:
        raise ValueError(f"OpenCode 模型内联挡位 #{inline_var} 与显式 --effort {eff_clean} 冲突")
    eff = eff_clean or inline_var
    if not base:
        return ""
    prov_part, sep, mod_part = base.partition("/")
    if not sep or not prov_part.strip() or not mod_part.strip():
        raise ValueError(f"OpenCode 模型选择器必须包含 <provider>/<model>: {model!r}")
    return f"{base}#{eff}" if eff else base


def build_opencode_readonly_overlay(agent_name: str, *, skills: bool = True) -> dict[str, Any]:
    """构造 OpenCode V2 `OPENCODE_CONFIG_CONTENT` 只读代理覆盖配置（采用 Permission.Ruleset 列表格式）。"""
    permissions: list[dict[str, str]] = [
        {"action": "*", "resource": "*", "effect": "deny"},
        {"action": "read", "resource": "*", "effect": "allow"},
        {"action": "read", "resource": "*.env", "effect": "deny"},
        {"action": "read", "resource": "*.env.*", "effect": "deny"},
        {"action": "read", "resource": "*.env.example", "effect": "allow"},
        {"action": "grep", "resource": "*", "effect": "allow"},
        {"action": "glob", "resource": "*", "effect": "allow"},
        {"action": "edit", "resource": "*", "effect": "deny"},
        {"action": "subagent", "resource": "*", "effect": "deny"},
        {"action": "shell", "resource": "*", "effect": "deny"},
        {"action": "skill", "resource": "*", "effect": "allow" if skills else "deny"},
    ]
    desc = (
        "Temporary read-only auditor overlay (skills enabled)"
        if skills
        else "Temporary cleanroom read-only auditor overlay (skills disabled)"
    )
    return {
        "agents": {
            agent_name: {
                "description": desc,
                "mode": "all",
                "hidden": True,
                "permissions": permissions,
            }
        }
    }


def _opencode_agent_card_present(agent_name: str, config_dir: Path | None = None) -> bool:
    cdir = catalog.resolve_opencode_config_dir(config_dir)
    card = cdir / "agents" / f"{agent_name}.md"
    return catalog._nonempty_safe_file(card, min_bytes=1)


def _strip_yaml_comment(text: str) -> str:
    in_sq = False
    in_dq = False
    esc = False
    for idx, ch in enumerate(text):
        if esc:
            esc = False
            continue
        if in_dq:
            if ch == "\\":
                esc = True
            elif ch == '"':
                in_dq = False
            continue
        if in_sq:
            if ch == "'":
                in_sq = False
            continue
        if ch == '"':
            in_dq = True
        elif ch == "'":
            in_sq = True
        elif ch == "#" and (idx == 0 or text[idx - 1] in (" ", "\t")):
            return text[:idx].rstrip()
    return text.rstrip()


def _parse_yaml_scalar(raw: str) -> Any:
    val = _strip_yaml_comment(raw).strip()
    if not val:
        return ""
    if val[0] == '"':
        if len(val) < 2 or val[-1] != '"':
            raise ValueError("未闭合的 YAML 双引号标量")
        parsed = json.loads(val)
        if isinstance(parsed, (dict, list)):
            raise ValueError("标量不应为复合对象")
        return parsed
    if val[0] == "'":
        if len(val) < 2 or val[-1] != "'":
            raise ValueError("未闭合的 YAML 单引号标量")
        inner = val[1:-1]
        if "'" in inner.replace("''", ""):
            raise ValueError("YAML 单引号转义非法")
        return inner.replace("''", "'")
    if any(ch in val for ch in ('"', "'", "{", "}", "[", "]")):
        raise ValueError("未加引号的 YAML 标量包含引号或括号")
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    return val


def _parse_opencode_frontmatter(text: str) -> dict[str, Any] | None:
    if any(ch in text for ch in _FORBIDDEN_YAML_BREAK_CHARS):
        return None
    norm = text.replace("\r\n", "\n")
    if "\r" in norm:
        return None
    lines = norm.split("\n")
    if not lines or not re.fullmatch(r"---[ \t]*", lines[0]):
        return None
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if re.fullmatch(r"---[ \t]*", lines[idx]):
            end_idx = idx
            break
    if end_idx is None:
        return None
    meta: dict[str, Any] = {}
    cur_list_key: str | None = None
    cur_item: dict[str, Any] | None = None
    cur_dash_indent = -1
    cur_item_key_indent = -1
    for raw_ln in lines[1:end_idx]:
        if "\t" in raw_ln[: len(raw_ln) - len(raw_ln.lstrip(" \t"))]:
            return None
        stripped_comment = _strip_yaml_comment(raw_ln)
        if not stripped_comment.strip():
            continue
        indent = len(stripped_comment) - len(stripped_comment.lstrip(" "))
        content = stripped_comment.lstrip(" ")
        if indent == 0:
            cur_list_key = None
            cur_item = None
            cur_dash_indent = -1
            cur_item_key_indent = -1
            m_top = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:(.*)$", content)
            if not m_top:
                return None
            key, rest = m_top.group(1), m_top.group(2).strip()
            if key in meta:
                return None
            if not rest:
                meta[key] = []
                cur_list_key = key
            elif rest.startswith("["):
                parsed_list = json.loads(rest)
                if not isinstance(parsed_list, list):
                    return None
                meta[key] = parsed_list
            else:
                meta[key] = _parse_yaml_scalar(rest)
        else:
            if cur_list_key is None or not isinstance(meta.get(cur_list_key), list):
                return None
            if content.startswith("-"):
                after_dash = content[1:]
                if after_dash and not after_dash[0].isspace():
                    return None
                if "\t" in after_dash[: len(after_dash) - len(after_dash.lstrip(" \t"))]:
                    return None
                if cur_dash_indent >= 0 and indent != cur_dash_indent:
                    return None
                cur_dash_indent = indent
                cur_item = {}
                cur_item_key_indent = -1
                meta[cur_list_key].append(cur_item)
                item_rest = after_dash.lstrip(" ")
                if item_rest:
                    cur_item_key_indent = indent + 1 + (len(after_dash) - len(item_rest))
                    m_kv = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:(.*)$", item_rest)
                    if not m_kv:
                        return None
                    ik, iv = m_kv.group(1), m_kv.group(2).strip()
                    if not iv or ik in cur_item:
                        return None
                    cur_item[ik] = _parse_yaml_scalar(iv)
            else:
                if cur_item is None or indent <= cur_dash_indent:
                    return None
                if cur_item_key_indent < 0:
                    cur_item_key_indent = indent
                elif indent != cur_item_key_indent:
                    return None
                m_kv = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:(.*)$", content)
                if not m_kv:
                    return None
                ik, iv = m_kv.group(1), m_kv.group(2).strip()
                if not iv or ik in cur_item:
                    return None
                cur_item[ik] = _parse_yaml_scalar(iv)
    return meta


def _check_opencode_card(card: Path, permissions: list[dict[str, str]]) -> bool:
    """按标准 frontmatter 键值结构校验 OpenCode 受管只读代理卡片，允许 YAML 注释、空白行与键顺序变化。"""
    if not core.is_safe_local_path(card):
        return False
    try:
        raw_text = core.read_bounded_bytes(card, 256 * 1024).decode("utf-8-sig")
        meta = _parse_opencode_frontmatter(raw_text)
    except (OSError, ValueError, RecursionError):
        return False
    if not isinstance(meta, dict):
        return False
    allowed_top_keys = {"name", "description", "mode", "hidden", "permissions"}
    if set(meta.keys()) - allowed_top_keys:
        return False
    if meta.get("mode") != "all":
        return False
    if "description" in meta and not isinstance(meta["description"], str):
        return False
    if "name" in meta and (not isinstance(meta["name"], str) or meta["name"] != card.stem):
        return False
    if "hidden" in meta and type(meta["hidden"]) is not bool:
        return False
    if card.stem == "readonly-clean" and "hidden" in meta and meta["hidden"] is not True:
        return False
    raw_perms = meta.get("permissions")
    if not isinstance(raw_perms, list) or not raw_perms:
        return False
    normalized: list[dict[str, str]] = []
    for item in raw_perms:
        if not isinstance(item, dict) or set(item.keys()) != {"action", "resource", "effect"}:
            return False
        act, res, eff = item.get("action"), item.get("resource"), item.get("effect")
        if not (isinstance(act, str) and isinstance(res, str) and isinstance(eff, str)):
            return False
        if eff not in ("allow", "deny") or not act or not res:
            return False
        normalized.append({"action": act, "resource": res, "effect": eff})
    if normalized == permissions:
        return True
    if normalized[0] != {"action": "*", "resource": "*", "effect": "deny"}:
        return False
    expected_allows = {(r["action"], r["resource"]) for r in permissions if r.get("effect") == "allow"}
    expected_denies = {(r["action"], r["resource"]) for r in permissions if r.get("effect") == "deny"}
    seen_pairs: dict[tuple[str, str], tuple[int, str]] = {}
    last_read_star_allow = -1
    for idx, rule in enumerate(normalized):
        pair = (rule["action"], rule["resource"])
        if rule["effect"] == "allow":
            if pair not in expected_allows:
                return False
            if pair == ("read", "*"):
                last_read_star_allow = idx
        seen_pairs[pair] = (idx, rule["effect"])
    for req_deny in expected_denies:
        rec = seen_pairs.get(req_deny)
        if rec is None or rec[1] != "deny":
            return False
    for env_pair in (("read", "*.env"), ("read", "*.env.*")):
        if env_pair in seen_pairs and seen_pairs[env_pair][0] < last_read_star_allow:
            return False
    for req_allow in expected_allows:
        rec = seen_pairs.get(req_allow)
        if rec is None or rec[1] != "allow":
            return False
    return True


def _build_opencode_mcp_disable_overlay(
    config_dir: Path | None = None,
    *,
    existing_obj: dict[str, Any] | None = None,
    agent_name: str = "",
    issues: list[str] | None = None,
) -> dict[str, Any] | None:
    """合并磁盘 opencode.json 与输入环境变量 OPENCODE_CONFIG_CONTENT 中的 mcp.servers，对未停用服务生成停用覆盖字典。"""
    problems = issues if issues is not None else []
    cdir = catalog.resolve_opencode_config_dir(config_dir)
    cfg_file = cdir / "opencode.json"
    disk: Any = {}
    try:
        if not core.is_safe_local_path(cfg_file):
            raise ValueError("不安全的 OpenCode 配置文件路径")
        if os.path.lexists(core.win_fs_path(cfg_file)):
            disk = json.loads(core.read_bounded_bytes(cfg_file, 2 * 1024 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        problems.append("unreadable_config")
    merged_servers: dict[str, dict[str, Any]] = {}
    for obj in (disk, existing_obj if existing_obj is not None else {}):
        if not isinstance(obj, dict):
            problems.append("invalid_config")
            continue
        if agent_name:
            for key in ("agents", "agent"):
                agents_cfg = obj.get(key, {})
                if not isinstance(agents_cfg, dict) or agent_name in agents_cfg:
                    problems.append("agent_override")
        mcp_obj = obj.get("mcp", {})
        if not isinstance(mcp_obj, dict) or (set(mcp_obj.keys()) - {"servers"}):
            problems.append("invalid_mcp")
            continue
        servers = mcp_obj.get("servers", {})
        if not isinstance(servers, dict):
            problems.append("invalid_mcp")
            continue
        for name, srv_cfg in servers.items():
            if not isinstance(name, str) or not name.strip() or not isinstance(srv_cfg, dict) or any(
                k in srv_cfg and type(srv_cfg[k]) is not bool for k in ("enabled", "disabled")
            ):
                problems.append("invalid_mcp_server")
                continue
            prev = merged_servers.get(name)
            merged_servers[name] = core.deep_merge_dict(prev, srv_cfg) if isinstance(prev, dict) else copy.deepcopy(srv_cfg)
    if not merged_servers:
        return None
    disabled_servers: dict[str, dict[str, Any]] = {}
    for name, srv_cfg in merged_servers.items():
        already_disabled = (srv_cfg.get("disabled") is True and srv_cfg.get("enabled") is not True) or (
            srv_cfg.get("enabled") is False and srv_cfg.get("disabled") is not False
        )
        if already_disabled:
            continue
        patched = {**srv_cfg, "disabled": True}
        if "enabled" in patched:
            patched["enabled"] = False
        disabled_servers[name] = patched
    if not disabled_servers:
        return None
    return {"mcp": {"servers": disabled_servers}}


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


def _build_opencode_env_overlay(
    *,
    headless: bool,
    readonly: bool,
    skills: bool,
    model_selector: str = "",
    config_dir: Path | None = None,
    base_env: dict[str, str] | None = None,
    issues: list[str] | None = None,
) -> tuple[dict[str, str], dict[str, Any] | None]:
    """生成 OpenCode 子进程隔离环境变量，按需写入只读代理覆盖、只读预设外部 MCP 停用覆盖及交互模式模型选择。"""
    extra_env: dict[str, str] = {}
    overlay: dict[str, Any] | None = None
    eff_cfg_dir = config_dir
    if eff_cfg_dir is None and base_env is not None:
        env_cdir = str(base_env.get("OPENCODE_CONFIG_DIR") or "").strip()
        if env_cdir:
            eff_cfg_dir = Path(env_cdir)
    existing_raw = str((base_env if base_env is not None else os.environ).get("OPENCODE_CONFIG_CONTENT") or "").strip()
    existing_obj: dict[str, Any] | None = None
    if existing_raw:
        try:
            parsed_existing = json.loads(existing_raw)
        except (ValueError, RecursionError) as exc:
            raise ValueError("OPENCODE_CONFIG_CONTENT 必须为合法 JSON 对象") from exc
        if not isinstance(parsed_existing, dict):
            raise ValueError("OPENCODE_CONFIG_CONTENT 必须为 JSON 对象")
        existing_obj = parsed_existing
    if readonly:
        extra_env.update(_OPENCODE_READONLY_ENV_FLAGS)
    if not skills:
        extra_env.update(_OPENCODE_CLEAN_ENV_FLAGS)
    if headless and readonly:
        agent_name = "readonly-auditor" if skills else "readonly-clean"
        card = catalog.resolve_opencode_config_dir(eff_cfg_dir) / "agents" / f"{agent_name}.md"
        rules = build_opencode_readonly_overlay(agent_name, skills=skills)
        if not _opencode_agent_card_present(agent_name, config_dir=eff_cfg_dir):
            overlay = rules
            if issues is not None and (not core.is_safe_local_path(card) or os.path.lexists(core.win_fs_path(card))):
                issues.append("unreadable_card")
        elif issues is not None and not _check_opencode_card(card, rules["agents"][agent_name]["permissions"]):
            issues.append("unverified_card")
        mcp_overlay = _build_opencode_mcp_disable_overlay(
            config_dir=eff_cfg_dir,
            existing_obj=existing_obj,
            agent_name=agent_name,
            issues=issues,
        )
        if mcp_overlay is not None:
            overlay = core.deep_merge_dict(overlay, mcp_overlay) if overlay is not None else mcp_overlay
    elif not headless and model_selector:
        overlay = {"model": model_selector}
    if overlay is not None:
        merged_overlay = core.deep_merge_dict(existing_obj, overlay) if existing_obj is not None else overlay
        extra_env["OPENCODE_CONFIG_CONTENT"] = json.dumps(merged_overlay, ensure_ascii=False, separators=(",", ":"))
    return extra_env, overlay


def build_command(
    target: str,
    prompt: str = "",
    *,
    binary: str = "",
    model: str = "",
    effort: str = "",
    headed: bool = False,
    skills: bool = True,
    readonly: bool | None = None,
    cwd: str = ".",
    timeout: float = 0,
    dsh_auth: str = "native",
    dsh_patch_path: str = "",
    dsh_ephemeral_root: str = "",
) -> list[str]:
    canon = catalog.canonical_target(target)
    eff_readonly = (not headed) if readonly is None else bool(readonly)
    model_clean = catalog.validate_model_name(model)
    effort_clean = catalog.validate_effort(effort, canon)
    exe = binary or canon
    resolved_prefix = _resolve_npm_cmd_shim(exe)
    cmd: list[str] = list(resolved_prefix) if resolved_prefix else [exe]

    if canon == "agy":
        if headed:
            if not skills:
                raise ValueError("Antigravity 交互窗口模式不支持禁用技能（--disable-slash-commands 仅限无头打印模式），请改用后台 --preset clean 或保留技能启动交互模式。")
        else:
            cmd.extend(["--input-format", "stream-json", "--output-format", "stream-json", "--print-timeout", f"{int(timeout)}s" if timeout > 0 else "0s"])
            if not skills:
                cmd.append("--disable-slash-commands")
        cmd.extend(["--mode", "plan", "--sandbox"] if eff_readonly else ["--mode", "accept-edits"])
        if model_clean:
            cmd.extend(["--model", model_clean])
        if effort_clean:
            cmd.extend(["--effort", effort_clean])
        if headed and prompt:
            cmd.extend(["-i=" + prompt] if prompt.startswith("-") else ["-i", prompt])

    elif canon == "codex":
        if headed:
            cmd.extend(["-C", str(cwd), "-s", "read-only" if eff_readonly else "workspace-write"])
            if not skills:
                cmd.extend(["--enable", "skip_host_skill_discovery"])
            if model_clean:
                cmd.extend(["-m", model_clean])
            if effort_clean:
                cmd.extend(["-c", f'model_reasoning_effort="{effort_clean}"'])
            if prompt:
                cmd.extend(["--", prompt])
        else:
            codex_sb = "read-only" if eff_readonly else "workspace-write"
            cmd.extend([
                "-a", "never", "exec", "--json", "-s", codex_sb,
                "--skip-git-repo-check", "-C", str(cwd),
                "--no-subagents", "--disable", "multi_agent_v2", "--disable", "multi_agent",
            ])
            if effort_clean:
                cmd.extend(["--effort", effort_clean])
            if model_clean:
                cmd.extend(["-m", model_clean])
            if not skills:
                cmd.extend(["--enable", "skip_host_skill_discovery"])
            cmd.append("--ephemeral")

    elif canon == "claude":
        if headed:
            if eff_readonly or not skills:
                raise ValueError("Claude Code 桌面交互模式（--desktop）不支持强制只读或禁用技能，请改用后台无头模式或使用默认 --preset interactive。")
            cmd.append("--desktop")
        else:
            cmd.extend(["-p", "--output-format", "stream-json", "--verbose", "--permission-prompts", "none"])
            if not skills:
                cmd.append("--disable-slash-commands")
            if eff_readonly:
                cmd.extend(["--permission-mode", "dontAsk", "--tools", "Read,Grep,Glob"])
            else:
                cmd.extend(["--permission-mode", "acceptEdits"])
            if model_clean:
                cmd.extend(["--model", model_clean])
            if effort_clean:
                cmd.extend(["--effort", effort_clean])
            cmd.append("--no-session-persistence")

    elif canon == "dsh":
        if headed:
            if eff_readonly or not skills:
                raise ValueError("DSH 交互窗口模式（dsh web）不支持强制只读或禁用技能，请改用后台无头模式或使用默认 --preset interactive。")
            cmd.append("web")
        else:
            cmd.extend(["--profile", "headless"])
            overlay = build_dsh_patch_overlay(
                model=model_clean,
                effort=effort_clean,
                dsh_auth=dsh_auth,
                ephemeral_root=dsh_ephemeral_root or "<temp_dsh_ephemeral_dir>",
                skills=skills,
            )
            if overlay:
                cmd.extend(["--patch", dsh_patch_path or "<temp_dsh_overlay.json>"])
            cmd.extend(["--json", "--permission-mode", "read-only" if eff_readonly else "workspace-write", "--approval-policy", "never"])
            cmd.append("-")

    elif canon == "opencode":
        selector = format_opencode_model_selector(model_clean, effort_clean)
        if headed:
            if eff_readonly or not skills:
                raise ValueError("OpenCode 交互窗口模式不支持强制只读或禁用技能，请改用后台无头模式或使用默认 --preset interactive。")
            # OpenCode v2.6.5 顶层交互命令不接受 --model，模型与挡位经 OPENCODE_CONFIG_CONTENT 传入
            if prompt:
                cmd.extend(["--prompt=" + prompt] if prompt.startswith("-") else ["--prompt", prompt])
        else:
            cmd.extend(["run", "--standalone", "--format", "json", "--archived"])
            if eff_readonly:
                cmd.extend(["--agent", "readonly-auditor" if skills else "readonly-clean"])
            else:
                cmd.extend(["--agent", "build", "--auto"])
            if selector:
                cmd.extend(["--model", selector])

    if _is_batch_wrapper(cmd[0]):
        if _CMD_META_RE.search(str(cwd)):
            raise ValueError(f"Windows 批处理包装器拒绝包含 cmd.exe 元字符的工作目录: {cwd!r}")
        _validate_batch_argv(cmd, allow_dry_placeholder=(not dsh_patch_path))

    return cmd


def _prepare_stdin_payload(canon: str, prompt: str) -> str:
    if canon == "agy":
        return json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    return prompt


def _match_stop_error_text(text: str) -> str:
    if not text:
        return ""
    norm = _normalize_quotes(text)
    for code, pat in _STOP_ERROR_PATTERNS:
        if pat.search(norm):
            return code
    return ""


def _is_non_terminal_retry_event(obj: dict[str, Any]) -> bool:
    """判定是否为非终态自动重试事件（若同时携带明确终态错误标记则不予豁免）。"""
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if kind != "retry" and ev != "retry":
        return False
    return (
        kind not in ("error", "fatal", "turn.failed", "stream_error", "api_error")
        and ev not in ("error", "failed")
        and not sub.startswith("error")
        and obj.get("is_error") is not True
    )


def _parse_http_code(val: Any) -> int | None:
    if type(val) is int and 100 <= val <= 599:
        return val
    if isinstance(val, str):
        s = val.strip()
        if len(s) == 3 and s.isascii() and s.isdigit():
            num = int(s, 10)
            if 100 <= num <= 599:
                return num
    return None


def _extract_http_status_code(
    obj: dict[str, Any],
    err_val: Any = None,
    *,
    extra_container: dict[str, Any] | None = None,
) -> int | None:
    err_dict = err_val if isinstance(err_val, dict) else {}
    err_data = err_dict.get("data") if isinstance(err_dict.get("data"), dict) else {}
    nested_err = (
        err_data.get("error")
        if isinstance(err_data.get("error"), dict)
        else (err_dict.get("error") if isinstance(err_dict.get("error"), dict) else {})
    )
    for container in (err_dict, err_data, nested_err, extra_container, obj):
        if not isinstance(container, dict):
            continue
        for key in ("status", "statusCode", "status_code", "httpStatus", "http_status"):
            code = _parse_http_code(container.get(key))
            if code is not None:
                return code
    return None


def _classify_structured_error_type(
    obj: dict[str, Any],
    err_val: Any = None,
    *,
    extra_container: dict[str, Any] | None = None,
) -> str:
    err_dict = err_val if isinstance(err_val, dict) else {}
    err_data = err_dict.get("data") if isinstance(err_dict.get("data"), dict) else {}
    nested_err = (
        err_data.get("error")
        if isinstance(err_data.get("error"), dict)
        else (err_dict.get("error") if isinstance(err_dict.get("error"), dict) else {})
    )
    for container in (err_dict, err_data, nested_err, extra_container, obj):
        if not isinstance(container, dict):
            continue
        for key in ("type", "code", "error_code"):
            raw = container.get(key)
            if not isinstance(raw, str):
                continue
            t = raw.strip().lower()
            if t in (
                "provider.quota",
                "provider.rate-limit",
                "provider.rate_limit",
                "quota_exhausted",
                "rate_limit_exceeded",
                "rate_limit_error",
                "insufficient_quota",
            ):
                return "quota_exhausted"
            if t in ("insufficient_balance", "balance_insufficient"):
                return "insufficient_balance"
            if t in ("provider.auth", "missing_credential", "authentication_error", "invalid_api_key", "account_sign_in_required"):
                return "missing_credential"
    return ""


def _is_agy_flat_terminal_obj(obj: dict[str, Any]) -> bool:
    return bool(
        not obj.get("event")
        and not obj.get("type")
        and isinstance(obj.get("status"), str)
        and (
            obj["status"].strip().upper() in _AGY_TERMINAL_ALL_STATUSES
            or "response" in obj
            or "error" in obj
            or "conversation_id" in obj
        )
    )


def _classify_error_object_stop_code(obj: dict[str, Any], *, treat_retry_as_terminal: bool = False) -> str:
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if (
        kind in ("tool_result", "tool_use", "user", "item.started", "item.updated", "reasoning", "step_start", "background_wait")
        or (not treat_retry_as_terminal and _is_non_terminal_retry_event(obj))
        or obj.get("tool_use_id") is not None
    ):
        return ""
    if kind == "item.completed" and isinstance(obj.get("item"), dict):
        item_type = str(obj["item"].get("type") or "").lower()
        if item_type != "error":
            return ""
        return _match_stop_error_text(json.dumps(obj["item"], ensure_ascii=False))
    resp_obj = obj.get("response") if isinstance(obj.get("response"), dict) else None
    resp_failed = bool(
        resp_obj is not None
        and (kind == "response.failed" or str(resp_obj.get("status") or "").strip().lower() == "failed")
    )
    part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
    allow_part_err = bool(
        treat_retry_as_terminal
        or kind in ("error", "fatal", "turn.failed", "response.failed", "stream_error", "api_error")
        or ev in ("error", "failed")
        or sub.startswith("error")
        or obj.get("is_error") is True
    )
    err_val = obj.get("error")
    if err_val is None and resp_failed and resp_obj is not None:
        err_val = resp_obj.get("error")
    if err_val is None and allow_part_err and part_obj is not None:
        err_val = part_obj.get("error")
    extra_c = part_obj if allow_part_err else None
    if err_val:
        structured = _classify_structured_error_type(obj, err_val, extra_container=extra_c)
        if structured:
            return structured
        err_txt = _normalize_quotes(err_val if isinstance(err_val, str) else json.dumps(err_val, ensure_ascii=False))
        code = _match_stop_error_text(err_txt)
        http_code = _extract_http_status_code(obj, err_val, extra_container=extra_c)
        if http_code == 402 or _EXPLICIT_BALANCE_RE.search(err_txt):
            return "insufficient_balance"
        if code == "missing_credential":
            return "missing_credential"
        if http_code == 429:
            return "quota_exhausted"
        if code:
            return code
    is_err_event = (
        allow_part_err
        or resp_failed
        or (kind == "result" and (obj.get("is_error") is True or sub == "error"))
    )
    if is_err_event:
        structured = _classify_structured_error_type(obj, err_val, extra_container=extra_c)
        if structured:
            return structured
        candidates: list[str] = []
        for k in ("code", "error_code", "type", "message", "result", "detail", "reason", "text"):
            v = obj.get(k)
            if isinstance(v, str) and v:
                candidates.append(v)
            elif isinstance(v, dict):
                candidates.append(json.dumps(v, ensure_ascii=False))
        if part_obj is not None:
            candidates.append(json.dumps(part_obj, ensure_ascii=False))
        joined_cand = _normalize_quotes("\n".join(candidates))
        matched = _match_stop_error_text(joined_cand)
        http_code = _extract_http_status_code(obj, err_val, extra_container=extra_c)
        if http_code == 402 or _EXPLICIT_BALANCE_RE.search(joined_cand):
            return "insufficient_balance"
        if matched == "missing_credential":
            return "missing_credential"
        if http_code == 429:
            return "quota_exhausted"
        if matched:
            return matched
        return ""
    if ev == "result" and isinstance(obj.get("result"), dict):
        res_obj = obj["result"]
        if str(res_obj.get("status") or "").strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
            return _match_stop_error_text(json.dumps(res_obj, ensure_ascii=False))
    if not ev and not kind and isinstance(obj.get("status"), str):
        if obj["status"].strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
            return _match_stop_error_text(json.dumps(obj, ensure_ascii=False))
    if kind == "event_msg" and isinstance(obj.get("payload"), dict):
        pay = obj["payload"]
        if str(pay.get("type") or "").lower() in ("error", "turn_aborted", "stream_error"):
            return _match_stop_error_text(json.dumps(pay, ensure_ascii=False))
    return ""


def _detect_stop_error(line: str, *, from_stderr: bool = False) -> str:
    """仅从标准错误诊断行或结构化协议错误事件中识别停机错误码，严禁误匹配普通 stdout、tool_result 正文或正常答复。"""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        obj = json.loads(s)
    except (ValueError, RecursionError):
        return _match_stop_error_text(s) if from_stderr else ""
    if not isinstance(obj, dict):
        return ""
    return _classify_error_object_stop_code(obj, treat_retry_as_terminal=False)


def _extract_agy_conversation_id(line: str) -> str:
    """从 agy stream-json 行提取合法 UUID 格式的 conversation_id，用于结束后精确清理本次无头临时会话。"""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        obj = json.loads(s)
    except ValueError:
        return ""
    if not isinstance(obj, dict):
        return ""
    candidates: list[Any] = [obj.get("conversation_id")]
    for subkey in ("init", "step_update", "result"):
        sub = obj.get(subkey)
        if isinstance(sub, dict):
            candidates.append(sub.get("conversation_id"))
    for cand in candidates:
        if isinstance(cand, str):
            val = cand.strip()
            if _UUID_RE.match(val):
                return val
    return ""


def _extract_opencode_session_id(line: str) -> str:
    """从 OpenCode `--format json` 事件行提取安全格式的 sessionID，用于结束后执行 `--standalone session delete` 清理。"""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        obj = json.loads(s)
    except ValueError:
        return ""
    if not isinstance(obj, dict):
        return ""
    part = obj.get("part") if isinstance(obj.get("part"), dict) else {}
    for cand in (obj.get("sessionID"), obj.get("session_id"), part.get("sessionID"), part.get("session_id")):
        if isinstance(cand, str):
            val = cand.strip()
            if _OPENCODE_SESSION_ID_RE.fullmatch(val):
                return val
    return ""


def _client_records(canon: str, obj: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    """统一定位客户端状态和模型记录，排除工具输出及无来源的参数。"""
    kind = obj.get("type") or obj.get("event")
    if kind == "init" or (kind == "system" and obj.get("subtype") == "init"):
        detail = obj.get("init")
    elif canon == "agy" and (
        kind == "result" or (
            not kind and obj.get("conversation_id") and isinstance(obj.get("response"), str)
            and str(obj.get("status")).upper() in _AGY_TERMINAL_OK_STATUSES
        )
    ):
        detail = obj.get("result")
    elif canon == "opencode" and kind in ("step_start", "step_finish", "text"):
        detail = obj.get("part")
    elif canon == "claude" and kind in ("assistant", "result"):
        detail = obj.get("message")
    elif canon == "codex" and kind in ("response.created", "response.completed", "turn.started", "turn.completed"):
        detail = obj.get("response")
    elif canon == "dsh" and kind == "final":
        detail = None
    else:
        return ()
    return (obj, detail) if isinstance(detail, dict) else (obj,)


def _failed_client_record(record: dict[str, Any]) -> bool:
    if record.get("is_error") or record.get("error") or str(record.get("subtype") or "").startswith("error"):
        return True
    for key in ("status", "reason", "finish_reason"):
        value = record.get(key)
        if isinstance(value, dict):
            value = value.get("kind")
        if str(value or "").strip().lower() in (
            "failed", "failure", "error", "canceled", "cancelled", "aborted", "interrupted", "timeout", "incomplete",
        ):
            return True
    return False


def _confirmed_settings(canon: str, obj: dict[str, Any]) -> tuple[str, str]:
    """只从客户端事件的模型字段取值，挡位和型号须来自同一条记录。"""
    records = _client_records(canon, obj)
    if any(record.get("role") not in (None, "assistant", "model", "system")
           or _failed_client_record(record) for record in records):
        return "", ""
    for record in records:
        model = record.get("model") or record.get("modelID")
        if not isinstance(model, str) or not model.strip():
            continue
        try:
            model = catalog.validate_model_name(model)
        except ValueError:
            continue
        for key in ("reasoning_effort", "reasoningEffort", "model_reasoning_effort"):
            level = record.get(key)
            if isinstance(level, str) and level.strip().lower() in catalog.ALL_EFFORTS:
                return model, level.strip().lower()
        return model, ""
    return "", ""


def _nonneg_int(val: Any) -> int | None:
    return val if (type(val) is int and val >= 0) else None


def _new_telemetry_state() -> dict[str, Any]:
    return {
        "step_peak": None,
        "terminal_fallback": None,
        "step_count": 0,
        "turn_count": 0,
        "compaction_detected": False,
    }


def _record_step_tokens(state: dict[str, Any], tokens: int | None) -> None:
    if type(tokens) is int and tokens >= 0:
        cur = state.get("step_peak")
        if cur is None or tokens > cur:
            state["step_peak"] = tokens


def _record_terminal_fallback_tokens(state: dict[str, Any], tokens: int | None) -> None:
    if type(tokens) is int and tokens >= 0:
        cur = state.get("terminal_fallback")
        if cur is None or tokens > cur:
            state["terminal_fallback"] = tokens


def _finalize_stream_telemetry(state: dict[str, Any]) -> tuple[int | None, bool]:
    step_peak = state.get("step_peak")
    fb = state.get("terminal_fallback")
    allow_fb = type(fb) is int and fb >= 0 and state.get("step_count", 0) <= 1
    if type(step_peak) is int and step_peak > 0:
        peak: int | None = step_peak
    elif step_peak == 0:
        peak = fb if (allow_fb and fb > 0) else 0
    else:
        peak = fb if allow_fb else None
    return peak, bool(state.get("compaction_detected", False))


def _observe_stream_telemetry(canon: str, obj: dict[str, Any], telemetry_state: dict[str, Any]) -> None:
    """按五端流协议以 O(1) 状态增量更新峰值输入水位与内部上下文压缩标记。"""
    if not isinstance(obj, dict):
        return
    raw_type = str(obj.get("type") or "").strip().lower()
    raw_event = str(obj.get("event") or "").strip().lower()
    kind = raw_type or raw_event
    sub = str(obj.get("subtype") or "").strip().lower()
    msg_obj = obj.get("message") if isinstance(obj.get("message"), dict) else None
    role = str(obj.get("role") or (msg_obj.get("role") if msg_obj is not None else "") or "").strip().lower()

    # 在过滤 role == "user" 之前先行检查 Claude 结构化压缩续接标志，避免 type="user" 短路漏判
    if canon == "claude":
        if (
            (raw_type == "system" and sub in _CLAUDE_COMPACT_SUBTYPES)
            or obj.get("isCompactSummary") is True
            or obj.get("is_compact_summary") is True
            or (
                msg_obj is not None
                and (msg_obj.get("isCompactSummary") is True or msg_obj.get("is_compact_summary") is True)
            )
        ):
            telemetry_state["compaction_detected"] = True

    content_blocks = msg_obj.get("content") if (msg_obj is not None and isinstance(msg_obj.get("content"), list)) else None
    has_nested_tool_result = bool(
        content_blocks is not None
        and any(
            isinstance(c, dict) and str(c.get("type") or "").strip().lower() in _NESTED_TOOL_OUTPUT_BLOCK_TYPES
            for c in content_blocks
        )
    )
    has_nested_tool_use = bool(
        content_blocks is not None
        and any(
            isinstance(c, dict) and str(c.get("type") or "").strip().lower() == "tool_use"
            for c in content_blocks
        )
    )
    if (
        raw_type in _TOOL_ONLY_EVENT_KINDS
        or raw_event in _TOOL_ONLY_EVENT_KINDS
        or role == "tool"
        or obj.get("tool_use_id") is not None
        or has_nested_tool_result
    ):
        telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)
        return
    if (
        raw_type in _POLLUTED_EVENT_KINDS
        or raw_event in _POLLUTED_EVENT_KINDS
        or role in _POLLUTED_ROLES
    ):
        return
    for sub_key in ("item", "part", "result", "payload", "step_update", "step", "response"):
        sub_rec = obj.get(sub_key)
        if isinstance(sub_rec, dict):
            sub_role = str(sub_rec.get("role") or "").strip().lower()
            if sub_role in _POLLUTED_ROLES or sub_rec.get("tool_use_id") is not None:
                if sub_role == "tool" or sub_rec.get("tool_use_id") is not None:
                    telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)
                return
    if has_nested_tool_use:
        telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)

    if canon == "claude":
        if raw_type == "assistant":
            telemetry_state["step_count"] = telemetry_state.get("step_count", 0) + 1
            u = msg_obj.get("usage") if msg_obj is not None else None
            if not isinstance(u, dict) and isinstance(obj.get("usage"), dict):
                u = obj["usage"]
            if isinstance(u, dict):
                inp = _nonneg_int(u.get("input_tokens"))
                cread = _nonneg_int(u.get("cache_read_input_tokens"))
                ccreate = _nonneg_int(u.get("cache_creation_input_tokens"))
                if inp is not None or cread is not None or ccreate is not None:
                    _record_step_tokens(telemetry_state, (inp or 0) + (cread or 0) + (ccreate or 0))
        elif raw_type == "result":
            num_turns = obj.get("num_turns")
            if type(num_turns) is int and num_turns > 1:
                telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), num_turns)
            elif (num_turns is None or (type(num_turns) is int and num_turns == 1)) and isinstance(obj.get("usage"), dict):
                u = obj["usage"]
                inp = _nonneg_int(u.get("input_tokens"))
                cread = _nonneg_int(u.get("cache_read_input_tokens"))
                ccreate = _nonneg_int(u.get("cache_creation_input_tokens"))
                if inp is not None or cread is not None or ccreate is not None:
                    _record_terminal_fallback_tokens(telemetry_state, (inp or 0) + (cread or 0) + (ccreate or 0))

    elif canon == "codex":
        item_obj = obj.get("item") if isinstance(obj.get("item"), dict) else None
        pay_obj = obj.get("payload") if isinstance(obj.get("payload"), dict) else None
        item_type = str(item_obj.get("type") or "").strip().lower() if item_obj is not None else ""
        pay_type = str(pay_obj.get("type") or "").strip().lower() if pay_obj is not None else ""
        if (
            raw_type in _CODEX_TOP_COMPACT_TYPES
            or item_type in _CODEX_ITEM_COMPACT_TYPES
            or (raw_type == "event_msg" and pay_type in _CODEX_PAYLOAD_COMPACT_TYPES)
        ):
            telemetry_state["compaction_detected"] = True
        if item_type in _CODEX_TOOL_ITEM_TYPES or (raw_type == "event_msg" and pay_type in _CODEX_TOOL_PAYLOAD_TYPES):
            telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)
        if raw_type == "turn.started":
            telemetry_state["turn_count"] = telemetry_state.get("turn_count", 0) + 1
            if telemetry_state["turn_count"] > 1:
                telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)
        elif raw_type == "token_count" or (raw_type == "event_msg" and pay_type == "token_count"):
            tc_src = pay_obj if (raw_type == "event_msg" and pay_obj is not None) else obj
            info_obj = tc_src.get("info") if isinstance(tc_src.get("info"), dict) else tc_src
            last_u = info_obj.get("last_token_usage") if isinstance(info_obj, dict) else None
            if isinstance(last_u, dict):
                _record_step_tokens(telemetry_state, _nonneg_int(last_u.get("input_tokens")))
        elif raw_type == "response.completed":
            telemetry_state["step_count"] = telemetry_state.get("step_count", 0) + 1
            resp_obj = obj.get("response") if isinstance(obj.get("response"), dict) else None
            u = resp_obj.get("usage") if resp_obj is not None else None
            if isinstance(u, dict):
                _record_step_tokens(telemetry_state, _nonneg_int(u.get("input_tokens")))
        elif raw_type == "turn.completed":
            telemetry_state["step_count"] = telemetry_state.get("step_count", 0) + 1
            u = obj.get("usage")
            if isinstance(u, dict):
                _record_step_tokens(telemetry_state, _nonneg_int(u.get("input_tokens")))

    elif canon == "agy":
        step_obj = (
            obj.get("step_update")
            if isinstance(obj.get("step_update"), dict)
            else (obj.get("step") if isinstance(obj.get("step"), dict) else None)
        )
        agy_ctrl_tokens = [raw_type, raw_event, sub]
        if step_obj is not None:
            for sk in ("type", "event", "subtype", "step_type", "stepType"):
                sv = step_obj.get(sk)
                if isinstance(sv, str) and sv.strip():
                    agy_ctrl_tokens.append(sv.strip().lower())
        for tok in agy_ctrl_tokens:
            if not tok:
                continue
            norm_tok = tok.removeprefix("cortex_step_type_")
            if norm_tok in _AGY_COMPACT_TOKENS:
                telemetry_state["compaction_detected"] = True
                break
        is_agy_terminal = raw_event == "result" or raw_type == "result" or _is_agy_flat_terminal_obj(obj)
        if not is_agy_terminal:
            for container in (step_obj, msg_obj, obj):
                if not isinstance(container, dict):
                    continue
                um = container.get("usageMetadata")
                if not isinstance(um, dict):
                    um = container.get("usage_metadata")
                if isinstance(um, dict):
                    ptc = _nonneg_int(um.get("promptTokenCount"))
                    if ptc is None:
                        ptc = _nonneg_int(um.get("prompt_token_count"))
                    if ptc is not None:
                        _record_step_tokens(telemetry_state, ptc)
                        break
                u_cand = container.get("usage") if isinstance(container.get("usage"), dict) else container
                ptc_inline = _nonneg_int(u_cand.get("promptTokenCount"))
                if ptc_inline is None:
                    ptc_inline = _nonneg_int(u_cand.get("prompt_token_count"))
                if ptc_inline is not None:
                    _record_step_tokens(telemetry_state, ptc_inline)
                    break
                inp = _nonneg_int(u_cand.get("input_tokens"))
                if inp is None:
                    inp = _nonneg_int(u_cand.get("inputTokens"))
                cread = None
                for rk in ("cache_read_tokens", "cacheReadTokens", "cache_read_input_tokens", "cacheReadInputTokens"):
                    cread = _nonneg_int(u_cand.get(rk))
                    if cread is not None:
                        break
                cwrite = None
                for wk in ("cache_creation_tokens", "cacheCreationTokens", "cache_creation_input_tokens", "cacheCreationInputTokens"):
                    cwrite = _nonneg_int(u_cand.get(wk))
                    if cwrite is not None:
                        break
                if inp is not None or cread is not None or cwrite is not None:
                    _record_step_tokens(telemetry_state, (inp or 0) + (cread or 0) + (cwrite or 0))
                    break

    elif canon == "dsh":
        method_tok = str(obj.get("method") or "").strip().lower()
        if (
            kind in _DSH_COMPACT_TYPES
            or method_tok in _DSH_COMPACT_TYPES
            or (raw_type == "system" and sub in _DSH_COMPACT_TYPES)
        ):
            telemetry_state["compaction_detected"] = True
        u = (
            obj.get("usage")
            if isinstance(obj.get("usage"), dict)
            else (msg_obj.get("usage") if (msg_obj is not None and isinstance(msg_obj.get("usage"), dict)) else None)
        )
        dsh_toks: int | None = None
        if isinstance(u, dict):
            pt = _nonneg_int(u.get("prompt_tokens"))
            if pt is not None:
                dsh_toks = pt
            else:
                hit = _nonneg_int(u.get("prompt_cache_hit_tokens"))
                miss = _nonneg_int(u.get("prompt_cache_miss_tokens"))
                if hit is not None or miss is not None:
                    dsh_toks = (hit or 0) + (miss or 0)
        if kind == "final":
            _record_terminal_fallback_tokens(telemetry_state, dsh_toks)
        else:
            if kind in ("assistant", "step", "step_finish", "message", "turn", "model") or dsh_toks is not None:
                telemetry_state["step_count"] = telemetry_state.get("step_count", 0) + 1
            _record_step_tokens(telemetry_state, dsh_toks)

    elif canon == "opencode":
        part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
        part_type = str(part_obj.get("type") or "").strip().lower() if part_obj is not None else ""
        if raw_type in _OPENCODE_TOP_COMPACT_TYPES or (
            raw_type not in ("text", "reasoning", "tool", "tool_use", "tool_result")
            and part_type == "compaction"
        ):
            telemetry_state["compaction_detected"] = True
        if raw_type == "step_finish":
            tok = (
                part_obj.get("tokens")
                if (part_obj is not None and isinstance(part_obj.get("tokens"), dict))
                else (obj.get("tokens") if isinstance(obj.get("tokens"), dict) else None)
            )
            if isinstance(tok, dict):
                inp = _nonneg_int(tok.get("input"))
                cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                cread = _nonneg_int(cache.get("read"))
                cwrite = _nonneg_int(cache.get("write"))
                if inp is not None or cread is not None or cwrite is not None:
                    out_t = _nonneg_int(tok.get("output")) or 0
                    reas_t = _nonneg_int(tok.get("reasoning")) or 0
                    cache_sum = (cread or 0) + (cwrite or 0)
                    raw_in = (inp or 0) + cache_sum
                    total = _nonneg_int(tok.get("total"))
                    if total is not None and (
                        raw_in > total - out_t or (cache_sum > 0 and total == (inp or 0) + out_t + reas_t)
                    ):
                        raw_in = max(inp or 0, total - out_t - reas_t)
                    _record_step_tokens(telemetry_state, raw_in)


def _observe_client_settings(
    canon: str,
    line: str,
    info: dict[str, Any],
    telemetry_state: dict[str, Any] | None = None,
) -> None:
    """在有界缓冲区淘汰早期事件前记录已确认的型号与流式水位压缩遥测。"""
    try:
        obj = json.loads(line)
    except (ValueError, RecursionError):
        return
    if isinstance(obj, dict):
        if telemetry_state is not None:
            _observe_stream_telemetry(canon, obj, telemetry_state)
        model, effort = _confirmed_settings(canon, obj)
        if model:
            if model != info["confirmed_model"] or effort:
                info["confirmed_effort"] = effort or None
            info["confirmed_model"] = model


def _extract_error_detail_from_obj(obj: dict[str, Any], *, allow_retry: bool = False) -> str:
    """从错误 JSON 对象提取可读错误原因并执行隐私脱敏，默认忽略非终态事件与良性配置提示。"""
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if (
        kind in ("tool_result", "tool_use", "user", "item.started", "item.updated", "reasoning", "step_start", "background_wait")
        or (not allow_retry and _is_non_terminal_retry_event(obj))
        or obj.get("tool_use_id") is not None
    ):
        return ""
    if kind == "item.completed" and isinstance(obj.get("item"), dict):
        item = obj["item"]
        if str(item.get("type") or "").strip().lower() != "error":
            return ""
        msg = str(item.get("message") or "").strip()
        return "" if _is_benign_codex_error(msg) else _redact_diagnostic_text(msg)
    resp_obj = obj.get("response") if isinstance(obj.get("response"), dict) else None
    resp_failed = bool(
        resp_obj is not None
        and (kind == "response.failed" or str(resp_obj.get("status") or "").strip().lower() == "failed")
    )
    part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
    allow_part_err = bool(allow_retry or kind in ("error", "retry") or ev in ("error", "retry"))
    err_val = obj.get("error")
    if err_val is None and resp_failed and resp_obj is not None:
        err_val = resp_obj.get("error")
    if err_val is None and allow_part_err and part_obj is not None:
        err_val = part_obj.get("error")
        if err_val is None and isinstance(part_obj.get("message"), str) and part_obj["message"].strip():
            err_val = part_obj["message"]
    if err_val:
        if isinstance(err_val, str):
            return _redact_diagnostic_text(err_val)
        if isinstance(err_val, dict):
            err_data = err_val.get("data") if isinstance(err_val.get("data"), dict) else {}
            nested_err = (
                err_data.get("error")
                if isinstance(err_data.get("error"), dict)
                else (err_val.get("error") if isinstance(err_val.get("error"), dict) else {})
            )
            etype = str(
                err_val.get("type")
                or err_val.get("code")
                or err_val.get("name")
                or nested_err.get("type")
                or nested_err.get("code")
                or ""
            ).strip()
            http_code = _extract_http_status_code(
                obj,
                err_val,
                extra_container=(part_obj if allow_part_err else None),
            )
            st_tag = f"HTTP {http_code}" if http_code is not None else ""
            emsg = str(
                err_val.get("message")
                or err_data.get("message")
                or nested_err.get("message")
                or err_val.get("detail")
                or ""
            ).strip()
            head = f"{etype} ({st_tag})" if (etype and st_tag) else (etype or st_tag)
            combined = f"{head}: {emsg}" if (head and emsg) else (emsg or head or json.dumps(err_val, ensure_ascii=False))
            return _redact_diagnostic_text(combined)
    if kind in ("error", "fatal", "turn.failed", "stream_error", "api_error") or ev in ("error", "failed") or obj.get("is_error") is True or (
        kind == "result" and (obj.get("is_error") is True or sub.startswith("error"))
    ):
        for key in ("message", "result", "detail", "reason", "text", "code"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                return _redact_diagnostic_text(val)
    if ev == "result" and isinstance(obj.get("result"), dict):
        res_obj = obj["result"]
        if str(res_obj.get("status") or "").strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
            raw_e = res_obj.get("error") or res_obj.get("message") or res_obj.get("response") or res_obj.get("status")
            if raw_e:
                return _redact_diagnostic_text(raw_e if isinstance(raw_e, str) else json.dumps(raw_e, ensure_ascii=False))
    if not ev and not kind and isinstance(obj.get("status"), str) and obj["status"].strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
        raw_e = obj.get("error") or obj.get("message") or obj.get("response") or obj.get("status")
        if raw_e:
            return _redact_diagnostic_text(raw_e if isinstance(raw_e, str) else json.dumps(raw_e, ensure_ascii=False))
    if kind == "event_msg" and isinstance(obj.get("payload"), dict):
        pay = obj["payload"]
        if str(pay.get("type") or "").strip().lower() in ("error", "turn_aborted", "stream_error", "failed"):
            raw_e = pay.get("message") or pay.get("reason") or pay.get("type")
            if raw_e:
                return _redact_diagnostic_text(str(raw_e))
    return ""


def _collect_denied_actions(obj: dict[str, Any]) -> list[dict[str, str]]:
    """提取事件帧中非空的 denied_actions 列表并脱敏拒绝原因。"""
    found: list[dict[str, str]] = []
    containers: list[dict[str, Any]] = [obj]
    for sub_k in ("result", "step_update", "step"):
        sub_obj = obj.get(sub_k)
        if isinstance(sub_obj, dict):
            containers.append(sub_obj)
    for container in containers:
        raw_da = container.get("denied_actions")
        if not isinstance(raw_da, list) or not raw_da:
            continue
        for item in raw_da:
            if isinstance(item, dict):
                tname = str(item.get("tool") or item.get("action") or item.get("name") or "").strip()
                reason = _redact_diagnostic_text(str(item.get("reason") or item.get("message") or ""), max_chars=200)
                if tname or reason:
                    found.append({"tool": tname or "unknown", "reason": reason})
            elif isinstance(item, str) and item.strip():
                found.append({"tool": item.strip(), "reason": ""})
    return found


def _extract_stream_info(
    canon: str,
    raw_lines: list[str] | deque[str],
    *,
    stderr_lines: list[str] | deque[str] | None = None,
    telemetry_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """解析五端 stream-json 日志，提取最终可见答复、确认型号、峰值水位、压缩标记、被拒动作、终态错误码与脱敏错误详情。"""
    confirmed_model = ""
    answers: list[str] = []
    oc_msg_order: list[str] = []
    oc_msg_chunks: dict[str, list[str]] = {}
    denied_actions: list[dict[str, str]] = []
    error_code = ""
    error_detail = ""
    terminal_error = False
    pending_retry = False
    pending_retry_detail = ""
    pending_retry_obj: dict[str, Any] | None = None
    local_telemetry = _new_telemetry_state() if telemetry_state is None else None

    tagged: list[tuple[bool, str]] = [(False, ln) for ln in raw_lines]
    if stderr_lines:
        tagged.extend((True, ln) for ln in stderr_lines)

    for is_stderr, line in tagged:
        s = line.strip()
        if not s:
            continue
        hit_code = _detect_stop_error(s, from_stderr=is_stderr)
        first_stop_hit = bool(hit_code and not error_code)
        if first_stop_hit:
            error_code = hit_code
        if is_stderr:
            if first_stop_hit:
                error_detail = _redact_diagnostic_text(s)
            elif hit_code and not error_detail:
                error_detail = _redact_diagnostic_text(s)
            continue
        try:
            obj = json.loads(s)
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict):
            continue
        if local_telemetry is not None:
            _observe_stream_telemetry(canon, obj, local_telemetry)
        if canon == "agy":
            da_hits = _collect_denied_actions(obj)
            if da_hits:
                denied_actions.extend(da_hits)
        if first_stop_hit:
            error_detail = _extract_error_detail_from_obj(obj) or _redact_diagnostic_text(s)
        elif hit_code and not error_detail:
            error_detail = _extract_error_detail_from_obj(obj)

        # 提取最终文本
        ev = obj.get("event")
        kind = obj.get("type")
        if _is_non_terminal_retry_event(obj):
            pending_retry = True
            pending_retry_obj = obj
            r_det = _extract_error_detail_from_obj(obj, allow_retry=True)
            if r_det:
                pending_retry_detail = r_det
            continue
        if (
            kind in ("turn.failed", "response.failed", "response.incomplete", "fatal", "stream_error", "api_error", "error")
            or ev in ("error", "failed")
            or (obj.get("is_error") is True and kind != "result")
            or any(_failed_client_record(record) for record in _client_records(canon, obj))
        ):
            terminal_error = True
            if not error_detail:
                error_detail = _extract_error_detail_from_obj(obj)
            continue
        confirmed_model = _confirmed_settings(canon, obj)[0] or confirmed_model
        if canon == "agy":
            agy_res: dict[str, Any] | None = None
            if ev == "result" and isinstance(obj.get("result"), dict):
                agy_res = obj["result"]
            elif kind == "session.result":
                agy_res = obj
            elif _is_agy_flat_terminal_obj(obj):
                agy_res = obj
            if agy_res is not None:
                status = str(agy_res.get("status") or "").strip().upper()
                if status and status not in _AGY_TERMINAL_OK_STATUSES:
                    terminal_error = True
                    continue
                if agy_res.get("error") and not status:
                    terminal_error = True
                    continue
                if type(agy_res.get("exit_code")) is int and agy_res["exit_code"] != 0:
                    terminal_error = True
                    continue
                pending_retry = False
                pending_retry_obj = None
                resp = agy_res.get("response") if isinstance(agy_res.get("response"), str) else agy_res.get("output")
                if isinstance(resp, str) and resp.strip():
                    answers.append(resp.strip())
        elif canon == "codex":
            if kind == "turn.completed":
                pending_retry = False
                pending_retry_obj = None
            elif kind == "item.completed" and isinstance(obj.get("item"), dict):
                item = obj["item"]
                itype = item.get("type")
                if itype == "error":
                    if not _is_benign_codex_error(str(item.get("message") or "")):
                        terminal_error = True
                    continue
                if itype == "agent_message":
                    if item.get("phase") == "commentary":
                        continue
                    txt = item.get("text")
                    if isinstance(txt, str) and txt.strip():
                        pending_retry = False
                        pending_retry_obj = None
                        answers.append(txt.strip())
            elif kind == "event_msg" and isinstance(obj.get("payload"), dict):
                payload = obj["payload"]
                ptype = str(payload.get("type") or "").strip().lower()
                if ptype in ("error", "turn_aborted", "stream_error", "failed"):
                    terminal_error = True
                    continue
                if ptype == "agent_message":
                    if payload.get("phase") == "commentary":
                        continue
                    txt = payload.get("message")
                    if isinstance(txt, str) and txt.strip():
                        pending_retry = False
                        pending_retry_obj = None
                        answers.append(txt.strip())
        elif canon == "claude":
            if kind == "result":
                if obj.get("is_error") is True or str(obj.get("subtype") or "").startswith("error"):
                    terminal_error = True
                else:
                    pending_retry = False
                    pending_retry_obj = None
                    if isinstance(obj.get("result"), str) and obj["result"].strip():
                        answers.append(obj["result"].strip())
        elif canon == "dsh" and kind == "final":
            txt = obj.get("text")
            if isinstance(txt, str) and txt.strip():
                pending_retry = False
                pending_retry_obj = None
                answers.append(txt.strip())
        elif canon == "opencode":
            part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else {}
            if kind == "text":
                txt = part_obj.get("text") if isinstance(part_obj.get("text"), str) else (obj.get("text") if isinstance(obj.get("text"), str) else "")
                if txt:
                    if txt.strip():
                        pending_retry = False
                        pending_retry_obj = None
                    mid = str(part_obj.get("messageID") or obj.get("messageID") or "")
                    if mid not in oc_msg_chunks:
                        oc_msg_order.append(mid)
                        oc_msg_chunks[mid] = []
                    oc_msg_chunks[mid].append(txt)
            elif kind == "step_finish":
                pending_retry = False
                pending_retry_obj = None

    if pending_retry:
        terminal_error = True
        if not error_code and pending_retry_obj is not None:
            retry_stop = _classify_error_object_stop_code(pending_retry_obj, treat_retry_as_terminal=True)
            if retry_stop:
                error_code = retry_stop
        if not error_detail and pending_retry_detail:
            error_detail = pending_retry_detail

    if canon == "opencode":
        oc_answers = [
            "".join(oc_msg_chunks[mid]).strip()
            for mid in oc_msg_order
            if "".join(oc_msg_chunks[mid]).strip()
        ]
        final_text = oc_answers[-1] if oc_answers else ""
    else:
        final_text = answers[-1] if answers else ""
    denied_tools = list(dict.fromkeys(d["tool"] for d in denied_actions if d.get("tool")))
    if denied_actions and not error_code:
        error_code = "action_denied"
        if not error_detail:
            first_reason = next((d["reason"] for d in denied_actions if d.get("reason")), "")
            t_summary = ", ".join(denied_tools) if denied_tools else "unknown"
            error_detail = f"denied_actions ({t_summary}): {first_reason}" if first_reason else f"denied_actions ({t_summary})"
    if not error_code and terminal_error:
        error_code = "peer_error"
    eff_telemetry = telemetry_state if telemetry_state is not None else local_telemetry
    assert eff_telemetry is not None
    peak_input_tokens, compaction_detected = _finalize_stream_telemetry(eff_telemetry)
    return {
        "confirmed_model": confirmed_model,
        "final_text": final_text,
        "error_code": error_code,
        "error_detail": error_detail,
        "retryable": False if error_code in _NON_RETRYABLE_ERROR_CODES else (not bool(error_code)),
        "denied_actions": denied_actions,
        "denied_tools": denied_tools,
        "denied_tool": denied_tools[0] if denied_tools else "",
        "peak_input_tokens": peak_input_tokens,
        "compaction_detected": compaction_detected,
    }


def evaluate_stream_telemetry(
    runner: str,
    raw_jsonl_or_lines: str | Sequence[str],
    *,
    preset: str = "review",
    process_exit_code: int = 0,
) -> dict[str, Any]:
    """按统一五端流解析、有损压缩降级与合约退出码映射规则评估一段 JSONL 事件流。"""
    canon = catalog.canonical_target(runner)
    norm_preset = "review" if (preset or "").strip().lower() == "readonly_audit" else (preset or "review").strip().lower()
    _eff_headless, eff_readonly, _eff_skills = apply_preset(norm_preset)
    lines = (
        raw_jsonl_or_lines.splitlines()
        if isinstance(raw_jsonl_or_lines, str)
        else [str(x) for x in raw_jsonl_or_lines]
    )
    parsed = _extract_stream_info(canon, lines)
    final_text = parsed["final_text"]
    error_code = parsed["error_code"]
    compaction_detected = bool(parsed["compaction_detected"])
    raw_verdict = core.parse_terminal_verdict(final_text) if (eff_readonly and final_text) else None

    if not error_code:
        if process_exit_code != 0:
            error_code = "process_failed"
        elif not final_text and not parsed["denied_actions"] and parsed["peak_input_tokens"] is None:
            error_code = "no_output"

    if error_code:
        mapped_exit_code = 1
    elif compaction_detected:
        mapped_exit_code = 5
        error_code = "compaction_degraded" if (eff_readonly and raw_verdict == "APPROVE") else "compaction_detected"
    else:
        mapped_exit_code = 0

    verdict, rev_token = _compute_receipt_verdict(
        eff_readonly=eff_readonly,
        exit_code=mapped_exit_code,
        error_code=error_code,
        verify_exit_code=None,
        final_text=final_text,
        compaction_detected=compaction_detected,
    )
    return {
        "ok": mapped_exit_code == 0,
        "client": canon,
        "preset": norm_preset,
        "process_exit_code": process_exit_code,
        "mapped_exit_code": mapped_exit_code,
        "error_code": error_code or None,
        "error_detail": parsed["error_detail"] or None,
        "retryable": False if (error_code in _NON_RETRYABLE_ERROR_CODES or process_exit_code != 0 and error_code in _NON_RETRYABLE_ERROR_CODES) else (mapped_exit_code == 0),
        "compaction_detected": compaction_detected,
        "peak_input_tokens": parsed["peak_input_tokens"],
        "raw_verdict": raw_verdict,
        "review_decision_token": rev_token,
        "effective_verdict": rev_token or verdict,
        "verdict": verdict,
        "denied_actions": parsed["denied_actions"],
        "denied_tools": parsed["denied_tools"],
        "denied_tool": parsed["denied_tool"],
        "final_text": final_text,
    }


def _normalize_git_relpath(raw: str) -> str:
    clean = core.sanitize_surrogates(raw)
    return clean.replace("\\", "/") if os.name == "nt" else clean


def _is_excluded_receipt_relpath(rel_path: str, work_rel_prefix: str = "") -> bool:
    p = rel_path.replace("\\", "/") if os.name == "nt" else rel_path
    while p.startswith("./"):
        p = p[2:]
    if os.name == "nt":
        p = p.lower()
    prefixes = [".agents/subagent_receipts", "state/receipts", ".cae/cloud_status"]
    if work_rel_prefix:
        wp = (work_rel_prefix.replace("\\", "/").lower() if os.name == "nt" else work_rel_prefix).strip("/")
        if wp:
            prefixes.extend((f"{wp}/.agents/subagent_receipts", f"{wp}/state/receipts", f"{wp}/.cae/cloud_status"))
    return any(p == pref or p.startswith(pref + "/") for pref in prefixes)


def _resolve_git_root(cwd: Path) -> Path | None:
    base_cwd = core.strip_win_extended_drive(cwd)
    cand = next(
        (p for p in (base_cwd, *base_cwd.parents) if os.path.lexists(core.win_fs_path(p / ".git"))),
        None,
    )
    if cand is not None:
        return cand
    try:
        top = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_cwd), "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
        if top.returncode == 0 and (top.stdout or "").strip():
            return core.strip_win_extended_drive(Path(top.stdout.strip()).resolve())
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _normalize_allow_write_globs(patterns: list[str] | tuple[str, ...] | None) -> list[str]:
    if not patterns:
        return []
    out: list[str] = []
    for raw in patterns:
        for item in str(raw or "").split(","):
            s = item.strip().replace("\\", "/")
            while s.startswith("./"):
                s = s[2:]
            if not s:
                raise ValueError("--allow-write 不能为空")
            if "\x00" in s or s.startswith("/") or re.match(r"^[A-Za-z]:", s) or ".." in s.split("/"):
                raise ValueError(f"无效的 --allow-write 相对路径白名单模式: {item!r}")
            if s not in out:
                out.append(s)
    return out


def _find_out_of_scope_files(changed_files: list[str] | None, allow_globs: list[str]) -> list[str]:
    if not changed_files or not allow_globs:
        return []
    import fnmatch

    violated: list[str] = []
    for rel in changed_files:
        norm_rel = rel.removeprefix("./")
        cmp_rel = norm_rel.casefold() if os.name == "nt" else norm_rel
        matched = False
        for pat in allow_globs:
            cmp_pat = pat.casefold() if os.name == "nt" else pat
            if fnmatch.fnmatchcase(cmp_rel, cmp_pat) or (cmp_pat.endswith("/**") and cmp_rel.startswith(cmp_pat[:-2])):
                matched = True
                break
        if not matched:
            violated.append(rel)
    return violated


_GitSnapshot = dict[str, tuple[str, int, int, str]]


def _index_identity(root: Path) -> bytes | None:
    """核对候选提交与索引中的受跟踪内容，不生成 Git 对象。"""
    try:
        results = []
        for args in (["rev-parse", "--verify", "HEAD"], ["diff", "--cached", "--raw", "--no-abbrev", "-z"]):
            proc = subprocess.run(
                ["git", "--no-optional-locks", "-C", str(root), *args],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode:
                return None
            results.append(hashlib.sha256(proc.stdout).digest())
        return b"".join(results)
    except (OSError, subprocess.SubprocessError):
        return None


def _capture_dirty_file_backups(
    root: Path,
    snap_before: _GitSnapshot,
) -> dict[str, tuple[bytes, int] | None] | None:
    """只为调用方独占的候选备份。任何已有变更无法复核时，在启动前停止。"""
    backups: dict[str, tuple[bytes, int] | None] = {}
    for rel, (_xy, size, mtime, digest) in snap_before.items():
        path = root / rel
        if not core.is_safe_local_path(path):
            return None
        try:
            st = core.win_fs_path(path).lstat()
            if st.st_size != size or st.st_mtime_ns != mtime or not digest:
                return None
            raw = core.read_bounded_bytes(path, _GIT_HASH_MAX_BYTES)
            if hashlib.sha256(raw).hexdigest() != digest:
                return None
            backups[rel] = raw, stat.S_IMODE(st.st_mode)
        except FileNotFoundError:
            if size != -1 or mtime != -1:
                return None
            backups[rel] = None
        except (OSError, ValueError):
            return None
    return backups


def _is_gitignore_relpath(rel: str) -> bool:
    norm = rel.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm == ".gitignore" or norm.endswith("/.gitignore")


def _cleanup_empty_ancestors(path: Path, stop_root: Path) -> None:
    cur = path.parent
    stop_clean = core.strip_win_extended_drive(stop_root).resolve()
    while True:
        try:
            cur_clean = core.strip_win_extended_drive(cur).resolve()
        except OSError:
            break
        if cur_clean == stop_clean or not cur_clean.is_relative_to(stop_clean):
            break
        fs_cur = core.win_fs_path(cur_clean)
        try:
            if fs_cur.is_dir() and not any(fs_cur.iterdir()):
                fs_cur.rmdir()
                cur = cur.parent
                continue
        except OSError:
            pass
        break


def _rollback_changed_files(
    cwd: Path,
    root: Path,
    target_files: list[str],
    before: _GitSnapshot,
    after: _GitSnapshot,
    backups: dict[str, tuple[bytes, int] | None],
    index_identity: bytes,
    *,
    expect_full_restore: bool = True,
) -> str:
    """回滚越界或违规变更（含彻底清理新建未跟踪文件 ??，同时保护因 .gitignore 被改而显露的既有文件）。"""
    if _index_identity(root) != index_identity or _git_worktree_snapshot(cwd) != after:
        return "unavailable"
    try:
        for rel in target_files:
            path = root / rel
            if not core.is_safe_local_path(path):
                return "unavailable"
            fs_path = core.win_fs_path(path)
            if os.path.lexists(fs_path):
                st = fs_path.lstat()
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    return "unavailable"
                if rel in after and not after[rel][3]:
                    return "unavailable"

        # 第一阶段：先恢复已有备份文件与受跟踪文件（尤其是被篡改的 .gitignore）
        untracked_candidates: list[str] = []
        restored_gitignore = False
        for rel in target_files:
            path = root / rel
            fs_path = core.win_fs_path(path)
            if rel in backups and backups[rel] is not None:
                raw, mode = backups[rel]
                core.atomic_write_bytes(path, raw, reject_hardlink=True)
                fs_path.chmod(mode)
                if _is_gitignore_relpath(rel):
                    restored_gitignore = True
            elif rel in backups:
                fs_path.unlink(missing_ok=True)
                _cleanup_empty_ancestors(path, root)
                if _is_gitignore_relpath(rel):
                    restored_gitignore = True
            elif rel in after and after[rel][0] == "??":
                untracked_candidates.append(rel)
            else:
                subprocess.run(
                    ["git", "--no-optional-locks", "--literal-pathspecs", "-C", str(root),
                     "restore", "--worktree", "--", rel],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if _is_gitignore_relpath(rel):
                    restored_gitignore = True

        # 第二阶段：彻底删除本次新建的未跟踪文件 ??（若恢复过 .gitignore，先重拍快照以排除重新被忽略的既有文件）
        if untracked_candidates:
            post_ignore_snap = _git_worktree_snapshot(cwd) if restored_gitignore else after
            if post_ignore_snap is None:
                return "partial_failed"
            for rel in untracked_candidates:
                if rel not in before and rel in post_ignore_snap and post_ignore_snap[rel][0] == "??":
                    path = root / rel
                    core.win_fs_path(path).unlink(missing_ok=True)
                    _cleanup_empty_ancestors(path, root)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "partial_failed"

    restored = _git_worktree_snapshot(cwd)
    if restored is None or _index_identity(root) != index_identity:
        return "partial_failed"
    if expect_full_restore:
        if restored.keys() != before.keys():
            return "partial_failed"
        check_keys = list(before.keys())
    else:
        for rel in target_files:
            if rel not in before and rel in restored:
                return "partial_failed"
            if rel in before and rel not in restored:
                return "partial_failed"
        check_keys = [rel for rel in target_files if rel in before]

    for rel in check_keys:
        xy, size, _, digest = before[rel]
        state = restored[rel]
        if (state[0], state[1], state[3]) != (xy, size, digest):
            return "partial_failed"
        if rel in backups and backups[rel] is not None:
            try:
                if stat.S_IMODE(core.win_fs_path(root / rel).lstat().st_mode) != backups[rel][1]:
                    return "partial_failed"
            except OSError:
                return "partial_failed"
    return "rolled_back"


def _git_worktree_snapshot(cwd: Path) -> _GitSnapshot | None:
    """只读采集 Git 工作树变更指纹 (xy_status, size, mtime_ns, sha256_if_le_4mib)，非 Git 目录返回 None。"""
    base_cwd = core.strip_win_extended_drive(cwd)
    try:
        proc = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-C",
                str(base_cwd),
                "status",
                "--porcelain=v1",
                "--no-renames",
                "-z",
                "--untracked-files=all",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None

    git_root = _resolve_git_root(base_cwd)
    if git_root is None:
        return None
    work_rel = ""
    if base_cwd != git_root:
        with contextlib.suppress(ValueError):
            work_rel = base_cwd.relative_to(git_root).as_posix()

    snap: _GitSnapshot = {}
    # 禁用重命名合并，使源路径的删除和目标路径的新增均接受范围检查。
    for tok in (proc.stdout or b"").split(b"\x00"):
        if not tok:
            continue
        if len(tok) < 4 or tok[2:3] != b" ":
            return None
        xy_status = tok[:2].decode("ascii", errors="replace")
        try:
            raw_rel = _normalize_git_relpath(tok[3:].decode("utf-8"))
        except UnicodeError:
            return None
        if not raw_rel or Path(raw_rel).anchor or ".." in Path(raw_rel).parts:
            return None
        if _is_excluded_receipt_relpath(raw_rel, work_rel):
            continue
        file_path = git_root / raw_rel
        fs_file = core.win_fs_path(file_path)
        size = -1
        mtime_ns = -1
        sha256_hex = ""
        try:
            st = fs_file.lstat()
            size = int(st.st_size)
            mtime_ns = int(st.st_mtime_ns)
            if (
                stat.S_ISREG(st.st_mode)
                and not core.is_reparse_or_link(file_path)
                and 0 <= size <= _GIT_HASH_MAX_BYTES
            ):
                sha256_hex = hashlib.sha256(core.read_bounded_bytes(file_path, _GIT_HASH_MAX_BYTES)).hexdigest()
        except FileNotFoundError:
            if "D" not in xy_status:
                return None
        except (OSError, ValueError):
            return None
        snap[raw_rel] = (xy_status, size, mtime_ns, sha256_hex)
    return snap


def _run_verify_command(
    verify_cmd: str,
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
) -> tuple[int, str]:
    """在工作目录执行完工确定性自检命令，有界采集输出并做隐私脱敏，超时或中断时级联回收进程树。"""
    vproc: subprocess.Popen[str] | None = None
    out_buf = _BoundedLineBuffer(_MAX_VERIFY_OUTPUT_BYTES)
    reader: threading.Thread | None = None
    try:
        vproc = subprocess.Popen(
            verify_cmd,
            shell=True,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=(os.name != "nt"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
        _attach_win_job(vproc)

        def _drain() -> None:
            assert vproc is not None and vproc.stdout is not None
            for ln in vproc.stdout:
                out_buf.append(ln)

        reader = threading.Thread(target=_drain, daemon=True)
        reader.start()
        rc = vproc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if vproc is not None:
            _kill_and_reap(vproc)
        rc = 124
        out_buf.append("verify_cmd timed out\n")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        if vproc is not None and vproc.poll() is None:
            _kill_and_reap(vproc)
        rc = 1
        out_buf.append(f"{type(exc).__name__}: {exc}\n")
    finally:
        _close_process_io(vproc, reader)
    non_empty = [ln.strip() for ln in out_buf.lines if ln.strip()]
    joined = " | ".join(non_empty[-6:]) if non_empty else ""
    return rc, _redact_diagnostic_text(joined, max_chars=240)


def _local_state_receipt_dir(cwd: Path) -> Path:
    resolved = core.local_state_receipt_dir(cwd, create=True)
    if resolved is None:
        raise ValueError(f"不安全的本机状态回执目录: {cwd}")
    return resolved


def _write_exclusive_json(target: Path, payload: dict[str, Any]) -> None:
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fs_target = core.win_fs_path(target)
    core.win_fs_path(target.parent).mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(fs_target, flags, 0o600 if os.name != "nt" else 0o666)
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(raw)
            fp.flush()
    except Exception:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise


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
        "isolated_candidate", "peak_input_tokens", "compaction_detected",
    )
    payload = {key: receipt.get(key) for key in fields}
    payload["finished_at_utc"] = receipt["timestamp"]
    _emit_cloud_status_projection(work_dir, filename, payload)


def _normalize_contract_exit_code(
    *,
    timed_out: bool,
    interrupted: bool,
    error_code: str,
    compaction_detected: bool,
) -> int:
    """将顶层退出码严格收敛至 core.PEER_EXIT_CODES = {0, 1, 2, 3, 4, 5, 124, 130}。"""
    if error_code == "scope_violation":
        rc = 3
    elif error_code in ("slice_budget_exceeded", "directory_wildcard_forbidden"):
        rc = 4
    elif interrupted or error_code == "interrupted":
        rc = 130
    elif timed_out or error_code == "timeout":
        rc = 124
    elif compaction_detected and error_code in ("", "compaction_detected", "compaction_degraded"):
        rc = 5
    elif error_code:
        rc = 1
    else:
        rc = 0
    assert rc in core.PEER_EXIT_CODES, f"非法合约退出码: {rc}"
    return rc


def _ensure_receipt_contract(
    payload: dict[str, Any],
    *,
    client: str,
    model: str,
    preset: str,
    status: str,
    verdict: str,
    exit_code: int | None,
    process_exit_code: int | None,
    error_code: str | None,
    review_decision_token: str | None = None,
    compaction_detected: bool = False,
    peak_input_tokens: int | None = None,
) -> dict[str, Any]:
    """确保回执完整包含 core.SUBAGENT_RECEIPT_KEYS 全部字段且退出码合法。"""
    if exit_code is not None and exit_code not in core.PEER_EXIT_CODES:
        raise ValueError(f"顶层退出码不在 PEER_EXIT_CODES 枚举内: {exit_code}")
    out: dict[str, Any] = {
        "schema_version": 3,
        "client": client,
        "target": client,
        "model": model,
        "preset": preset,
        "status": status,
        "verdict": verdict,
        "review_decision_token": review_decision_token,
        "compaction_detected": bool(compaction_detected),
        "peak_input_tokens": peak_input_tokens,
        "exit_code": exit_code,
        "process_exit_code": process_exit_code,
        "error_code": error_code,
        **payload,
    }
    out["client"] = client
    out["model"] = model
    out["preset"] = preset
    out["status"] = status
    out["verdict"] = verdict
    out["review_decision_token"] = review_decision_token
    out["compaction_detected"] = bool(compaction_detected)
    out["peak_input_tokens"] = peak_input_tokens
    out["exit_code"] = exit_code
    out["process_exit_code"] = process_exit_code
    out["error_code"] = error_code
    out["retryable"] = False if (error_code in _NON_RETRYABLE_ERROR_CODES) else (exit_code == 0)
    return out


def _eval_slice_budget_check(
    prompt: str,
    *,
    effective_net_window_tokens: int,
    audit_mode: bool,
    fanout: int,
    slice_files: Sequence[str | Path] | None,
    cwd: Path,
) -> dict[str, Any]:
    """调用 slice_budget 执行派单前双约束预算与目录通配符预检（带平铺部署回退保护）。"""
    if slice_budget is not None:
        return slice_budget.evaluate_slice_budget(
            prompt,
            effective_net_window_tokens=effective_net_window_tokens,
            audit_mode=audit_mode,
            fanout=fanout,
            slice_files=slice_files,
            cwd=cwd,
        )
    max_b = 122_880 if audit_mode else 245_760
    max_tok = int(0.40 * effective_net_window_tokens)
    wildcard_bad = False
    chunks = [prompt] if prompt else []
    for item in (slice_files or ()):
        s = str(item or "").strip()
        if not s or "*" in s or "?" in s or s.endswith(("/", "\\")):
            wildcard_bad = True
            break
        p = Path(s)
        rp = core.strip_win_extended_drive((p if p.is_absolute() else (cwd / p)).resolve())
        if core.win_fs_path(rp).is_dir():
            wildcard_bad = True
            break
        chunks.append(core.read_bounded_bytes(rp, max_b * 2).decode("utf-8", errors="replace"))
    combined = core.sanitize_surrogates("\n".join(chunks))
    raw_b = len(combined.encode("utf-8"))
    asc_b = sum(1 for ch in combined if ord(ch) < 128)
    est_tok = math.ceil((asc_b / 3.2 + (len(combined) - asc_b) * 1.15) * 1.35)
    viol: str | None = None
    if wildcard_bad:
        viol = "directory_wildcard_forbidden"
    elif raw_b > max_b:
        viol = "audit_raw_utf8_bytes_cap" if audit_mode else "raw_utf8_bytes_cap"
    elif est_tok > max_tok:
        viol = "token_window_ratio_cap"
    elif not (1 <= fanout <= 6):
        viol = "parent_fanout_cap"
    return {
        "within_budget": viol is None,
        "est_tokens": est_tok,
        "raw_utf8_bytes": raw_b,
        "max_tokens_allowed": max_tok,
        "max_raw_utf8_bytes": max_b,
        "fanout_ok": 1 <= fanout <= 6,
        "receipt_bytes_ok": True,
        "violated_constraint": viol,
    }


def _compute_receipt_verdict(
    *,
    eff_readonly: bool,
    exit_code: int,
    error_code: str,
    verify_exit_code: int | None,
    final_text: str,
    compaction_detected: bool = False,
) -> tuple[str, str | None]:
    rev_token: str | None = core.parse_terminal_verdict(final_text) if (eff_readonly and final_text) else None
    if eff_readonly and compaction_detected and rev_token == "APPROVE":
        rev_token = "NEEDS_EVIDENCE"
    if error_code in ("readonly_violation", "scope_violation"):
        return "rejected_scope_violation", rev_token
    if error_code in ("slice_budget_exceeded", "directory_wildcard_forbidden"):
        return "rejected_budget_exceeded", rev_token
    if error_code == "timeout":
        return "rejected_timeout", rev_token
    if error_code == "verify_failed" or (type(verify_exit_code) is int and verify_exit_code != 0):
        return "rejected_verify_failed", rev_token
    if error_code in _QUOTA_AUTH_ERROR_CODES:
        return "stopped_quota_or_auth", rev_token
    if compaction_detected and exit_code == 5 and error_code in ("compaction_detected", "compaction_degraded", ""):
        if eff_readonly:
            if rev_token == "REJECT":
                return "review_rejected", rev_token
            return "needs_evidence", (rev_token or "NEEDS_EVIDENCE")
        if verify_exit_code == 0:
            return "verified_pending_review", None
        return "pending_review", None
    if type(exit_code) is not int or exit_code != 0 or error_code:
        return "failed_process", rev_token
    if eff_readonly:
        if rev_token == "REJECT":
            return "review_rejected", rev_token
        if rev_token == "NEEDS_EVIDENCE":
            return "needs_evidence", rev_token
        if rev_token == "APPROVE":
            return "review_approved", rev_token
        return "review_unresolved", None
    if verify_exit_code == 0:
        return "verified_pending_review", None
    return "pending_review", None


def _receipt_dir(cwd: Path) -> Path:
    base_cwd = core.strip_win_extended_drive(cwd)
    primary = base_cwd / ".agents" / "subagent_receipts"
    try:
        if core.is_safe_local_path(primary):
            core.win_fs_path(primary).mkdir(parents=True, exist_ok=True)
            return primary
    except OSError:
        pass
    fallback = base_cwd / "state" / "receipts"
    if not core.is_safe_local_path(fallback):
        raise ValueError(f"不安全的回执目录路径: {fallback}")
    core.win_fs_path(fallback).mkdir(parents=True, exist_ok=True)
    return fallback


_PROMPT_AT_WILDCARD_RE = re.compile(r"(?:^|[\s\"'`(])@[A-Za-z0-9_./\\-]*[*?][A-Za-z0-9_./\\*?\[\]-]*")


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

    if (isolated_candidate or allow_write_globs) and not eff_headless:
        raise ValueError("候选回滚与写入范围核验仅支持后台任务")
    if allow_write_globs and eff_readonly:
        return _reject_early(2, "invalid_arguments", "只读模式不允许指定 --allow-write 写入白名单")
    if clean_verify_cmd and (eff_readonly or not eff_headless):
        msg = "前台交互模式不允许附加 --verify-cmd 自检命令" if not eff_headless else "只读模式不允许附加 --verify-cmd 自检命令"
        return _reject_early(2, "invalid_arguments", msg)
    work_dir = core.strip_win_extended_drive(core.win_fs_path(cwd.expanduser()).resolve())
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

    model_info = {
        "requested_model": model or None,
        "requested_effort": effort or None,
        "actual_model": resolved_model,
        "effort": resolved_effort or None,
        "model_source": model_source,
        "confirmed_model": None,
        "confirmed_effort": None,
    }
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

    eff_net_window = (
        int(context_window_override)
        if (type(context_window_override) is int and context_window_override > 0)
        else catalog.resolve_effective_net_window(canon, resolved_model)
    )

    if dry_run:
        dry_res: dict[str, Any] = {
            "ok": True,
            "dry_run": True,
            "client": canon,
            "target": canon,
            "model": resolved_model,
            "cli_installed": cli_installed,
            "cli_version": cli_ver,
            "preset": preset,
            "headless": eff_headless,
            "readonly": eff_readonly,
            "skills": eff_skills,
            **model_info,
            "effort": resolved_effort,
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
    if canon == "opencode" and eff_headless and eff_readonly and guard_issues:
        return _reject_early(
            2,
            "readonly_config_unverified",
            "无法确认只读代理权限或外部工具停用配置，任务未启动",
            {"readonly_config_issues": guard_issues, **model_info},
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
            "model": resolved_model,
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

    if _PROMPT_AT_WILDCARD_RE.search(prompt):
        return _reject_early(
            4,
            "directory_wildcard_forbidden",
            "禁止在派单指令中使用目录或文件通配符注入，请显式列举目标文件白名单",
            model_info,
        )
    try:
        budget_check = _eval_slice_budget_check(
            prompt,
            effective_net_window_tokens=eff_net_window,
            audit_mode=bool(audit_mode),
            fanout=int(fanout),
            slice_files=slice_files,
            cwd=work_dir,
        )
    except (FileNotFoundError, ValueError) as exc:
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

    tmp_dsh_dir: Path | None = None
    rid = uuid.uuid4().hex[:8]
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    rdir = _receipt_dir(work_dir)
    stream_path = rdir / f"{ts}_{canon}_{rid}.stream.jsonl"
    answer_path = rdir / f"{ts}_{canon}_{rid}.md"
    running_json_path = rdir / f"{ts}_{canon}_{rid}.running.json"
    json_path = rdir / f"{ts}_{canon}_{rid}.json"

    env = dict(os.environ)
    env.update({"UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1", **oc_extra_env})
    snap_before = _git_worktree_snapshot(work_dir)
    git_root = _resolve_git_root(work_dir)
    if snap_before is None and (allow_write_globs or isolated_candidate or (eff_readonly and git_root is not None)):
        return _reject_early(2, "snapshot_unavailable", "无法核对初始 Git 工作区，任务未启动", model_info)
    index_identity = None
    pre_dirty_backups = None
    if git_root is not None and snap_before is not None and (isolated_candidate or allow_write_globs):
        index_identity = _index_identity(git_root)
        pre_dirty_backups = _capture_dirty_file_backups(git_root, snap_before)
        if isolated_candidate and (index_identity is None or pre_dirty_backups is None):
            return _reject_early(2, "backup_unavailable", "无法确认候选版本、索引或完整备份，任务未启动", model_info)

    def rollback_changes(all_changes: list[str], oos_changes: list[str], current: _GitSnapshot) -> str:
        if isolated_candidate:
            assert git_root is not None and snap_before is not None and pre_dirty_backups is not None
            assert index_identity is not None
            return _rollback_changed_files(
                work_dir, git_root, all_changes, snap_before, current, pre_dirty_backups, index_identity,
                expect_full_restore=True,
            )
        if allow_write_globs and oos_changes and git_root is not None and snap_before is not None and pre_dirty_backups is not None and index_identity is not None:
            return _rollback_changed_files(
                work_dir, git_root, oos_changes, snap_before, current, pre_dirty_backups, index_identity,
                expect_full_restore=False,
            )
        return "not_attempted_shared"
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
    running_receipt: dict[str, Any] = {}
    changed_files: list[str] | None = None
    changed_files_count: int | None = None
    out_of_scope_files: list[str] = []
    rollback_status = "not_required"
    verify_exit_code: int | None = None
    final_text = ""
    projection_name = f"receipt_{ts}_{canon}_{rid}_finished.json"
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
            except Exception:
                with contextlib.suppress(OSError):
                    os.close(stream_fd)
                raise
            started_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            running_receipt = {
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
                "answer_file": str(answer_path),
                "stream_log": str(stream_path),
                "receipt_file": str(json_path),
            }
            _write_exclusive_json(running_json_path, running_receipt)
            running_receipt_written = True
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
                with contextlib.suppress(BrokenPipeError, OSError, ValueError):
                    proc.stdin.write(_prepare_stdin_payload(canon, prompt))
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
                        wait_rem = 5.0 if deadline is None else max(0.05, deadline - time.monotonic())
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
            finally:
                try:
                    if log_fp is not None:
                        with contextlib.suppress(OSError):
                            log_fp.close()
                finally:
                    if tmp_dsh_dir is not None:
                        try:
                            shutil.rmtree(tmp_dsh_dir)
                            cleanup_status = "removed"
                        except OSError:
                            cleanup_status = "failed"
            if canon == "agy" and proc is not None:
                cleanup_status = "missing_conversation_id"
            if canon == "agy" and eff_headless and agy_conv_id:
                clean_prefix = _resolve_npm_cmd_shim(exe) or [exe]
                clean_cmd = [*clean_prefix, "conversations", "clean", "--yes", agy_conv_id]
                ok_clean = _run_cleanup_command(clean_cmd, cwd=work_dir, env=env, timeout=10.0)
                cleanup_status = "removed" if ok_clean else "failed"
            if canon == "opencode" and proc is not None:
                cleanup_status = "missing_session_id"
            if canon == "opencode" and eff_headless and opencode_session_id:
                clean_prefix = _resolve_npm_cmd_shim(exe) or [exe]
                clean_cmd = [*clean_prefix, "--standalone", "session", "delete", opencode_session_id]
                ok_clean = _run_cleanup_command(clean_cmd, cwd=work_dir, env=env, timeout=15.0)
                cleanup_status = "removed" if ok_clean else "failed"

        snap_mid = _git_worktree_snapshot(work_dir) if snap_before is not None else None
        if snap_before is not None and snap_mid is not None:
            changed_files = sorted(
                p for p in (set(snap_before) | set(snap_mid)) if snap_before.get(p) != snap_mid.get(p)
            )
            changed_files_count = len(changed_files)

        parsed = _extract_stream_info(
            canon,
            raw_buf.lines,
            stderr_lines=stderr_buf.lines,
            telemetry_state=telemetry_state,
        )
        final_text = "" if raw_buf.dropped_oversize else parsed["final_text"]
        peak_input_tokens = parsed.get("peak_input_tokens")
        compaction_detected = bool(parsed.get("compaction_detected", False))
        base_quota_err = (
            early_stop_error
            if early_stop_error in _QUOTA_AUTH_ERROR_CODES
            else (parsed["error_code"] if parsed["error_code"] in _QUOTA_AUTH_ERROR_CODES else "")
        )
        used_early_stop = bool(not timed_out and not failure and early_stop_error)
        error_code = "timeout" if timed_out else (failure or early_stop_error or parsed["error_code"])
        error_detail = (early_stop_detail or parsed["error_detail"]) if used_early_stop else parsed["error_detail"]
        if not error_detail and error_code and stderr_buf.lines:
            stderr_tail = " ".join(ln.strip() for ln in list(stderr_buf.lines)[-4:] if ln.strip())
            if stderr_tail:
                error_detail = _redact_diagnostic_text(stderr_tail)
        stream_error_detail = error_detail

        out_of_scope_files = _find_out_of_scope_files(changed_files, allow_write_globs)
        if snap_before is not None and snap_mid is None:
            error_code = error_code or "snapshot_unavailable"
            rollback_status = "unavailable"
            error_detail = f"{error_detail} 工作区差异核对失败".strip()
        elif eff_readonly and changed_files:
            error_code = "readonly_violation"
            rollback_status = rollback_changes(changed_files, changed_files, snap_mid)
            ro_note = f"只读预设下检测到工作区文件变更 ({len(changed_files)}): {', '.join(changed_files[:6])}"
            error_detail = f"{error_detail} | {ro_note}" if error_detail else ro_note
        elif out_of_scope_files:
            error_code = "scope_violation"
            rollback_status = rollback_changes(changed_files or out_of_scope_files, out_of_scope_files, snap_mid)
            sc_note = f"检测到超出 --allow-write 白名单的文件变更 ({len(out_of_scope_files)}): {', '.join(out_of_scope_files[:6])}"
            error_detail = f"{error_detail} | {sc_note}" if error_detail else sc_note
        elif isolated_candidate and _index_identity(git_root) != index_identity:
            error_code = error_code or "candidate_changed"
            rollback_status = "unavailable"
            error_detail = f"{error_detail} 候选版本或 Git 索引发生变化".strip()
        elif (timed_out or failure == "interrupted") and not eff_readonly and changed_files and (allow_write_globs or isolated_candidate):
            rollback_status = rollback_changes(changed_files, out_of_scope_files, snap_mid)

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
            and failure != "interrupted"
            and proc_code != 130
            and error_code not in ("readonly_violation", "scope_violation")
            and rollback_status == "not_required"
            and ((exit_code in (0, 5) and error_code in ("", "compaction_detected")) or (bool(changed_files) and not allow_write_globs))
        ):
            verify_env = dict(os.environ)
            verify_env.update({"UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1"})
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
                    snap_post_verify = _git_worktree_snapshot(work_dir)
                    if snap_post_verify is not None:
                        changed_files = sorted(
                            p for p in (set(snap_before) | set(snap_post_verify)) if snap_before.get(p) != snap_post_verify.get(p)
                        )
                        changed_files_count = len(changed_files)
                        post_oos = _find_out_of_scope_files(changed_files, allow_write_globs)
                        if post_oos:
                            out_of_scope_files = post_oos
                            rollback_status = rollback_changes(changed_files, post_oos, snap_post_verify)
                            error_code = "scope_violation"
                            exit_code = 3
                            pv_note = f"自检命令产生了超出 --allow-write 白名单的变更 ({len(post_oos)}): {', '.join(post_oos[:6])}"
                            error_detail = f"{error_detail} | {pv_note}" if error_detail else pv_note
                        elif isolated_candidate and _index_identity(git_root) != index_identity:
                            error_code = error_code or "candidate_changed"
                            exit_code = _normalize_contract_exit_code(
                                timed_out=timed_out,
                                interrupted=(failure == "interrupted"),
                                error_code=error_code,
                                compaction_detected=compaction_detected,
                            )
                            rollback_status = "unavailable"
                            error_detail = f"{error_detail} 自检后候选版本或 Git 索引发生变化".strip()
                        elif verify_exit_code is None and changed_files and (allow_write_globs or isolated_candidate):
                            rollback_status = rollback_changes(changed_files, post_oos, snap_post_verify)
                    else:
                        changed_files = changed_files_count = None
                        error_code = error_code or "snapshot_unavailable"
                        exit_code = _normalize_contract_exit_code(
                            timed_out=timed_out,
                            interrupted=(failure == "interrupted"),
                            error_code=error_code,
                            compaction_detected=compaction_detected,
                        )
                        rollback_status = "unavailable"
                        error_detail = f"{error_detail} 自检后工作区差异核对失败".strip()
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
        with contextlib.suppress(OSError, ValueError):
            core.atomic_write_text(answer_path, (final_text or "（目标端未返回可见正文）") + "\n", reject_hardlink=True)
        if final_text:
            redacted_head = _redact_diagnostic_text(final_text[:1024], max_chars=1024)
            body_summary = redacted_head[:300] + ("..." if (len(redacted_head) > 300 or len(final_text) > 1024) else "")
            if verify_fail_note:
                summary_text = f"[{error_code} | cleanup={cleanup_status}] {verify_fail_note[:220]} | {body_summary[:160]}"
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
            "error_detail": error_detail or None,
            "denied_actions": parsed["denied_actions"] or None,
            "denied_tools": parsed["denied_tools"] or None,
            "changed_files": changed_files,
            "changed_files_count": changed_files_count,
            "out_of_scope_files": out_of_scope_files or None,
            "scope_violation": bool(out_of_scope_files or (eff_readonly and changed_files)),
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
        receipt["receipt_file"] = str(written_rcpt_path)
        terminal_receipt_written = True
        with contextlib.suppress(OSError):
            core.win_fs_path(running_json_path).unlink(missing_ok=True)
        _project_finished(work_dir, projection_name, receipt)
        return exit_code, {**receipt, "final_text": final_text}
    except (KeyboardInterrupt, _SignalInterrupt):
        aborted_by_interrupt = True
        aborted_sig_code = 130
        raise
    finally:
        if running_receipt_written and not terminal_receipt_written:
            fb_err = "interrupted" if (aborted_by_interrupt or failure == "interrupted") else "internal_error"
            fb_rc = 130 if fb_err == "interrupted" else 1
            if error_code == "scope_violation":
                fb_rc = 3
            fb_peak, fb_compacted = _finalize_stream_telemetry(telemetry_state)
            _, token = _compute_receipt_verdict(
                eff_readonly=eff_readonly, exit_code=fb_rc, error_code=fb_err,
                verify_exit_code=verify_exit_code, final_text=final_text,
                compaction_detected=fb_compacted,
            )
            fallback_body: dict[str, Any] = {
                **running_receipt,
                **model_info,
                "ok": False,
                "review_decision_explicit": token is not None,
                "changed_files": changed_files,
                "changed_files_count": changed_files_count,
                "out_of_scope_files": out_of_scope_files or None,
                "scope_violation": bool(out_of_scope_files or (eff_readonly and changed_files)),
                "rollback_status": rollback_status,
                "verify_exit_code": verify_exit_code,
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                "duration_sec": round(time.monotonic() - start_t, 2),
                "cleanup_status": cleanup_status,
                "stderr_line_count": stderr_buf.total_count,
                "timed_out": timed_out,
                "error_detail": fb_err,
                "summary": f"[{fb_err} | cleanup={cleanup_status}]",
            }
            fallback_receipt = _ensure_receipt_contract(
                fallback_body,
                client=canon,
                model=resolved_model,
                preset=preset,
                status="completed",
                verdict="rejected_scope_violation" if error_code == "scope_violation" else "failed_process",
                exit_code=fb_rc,
                process_exit_code=proc.returncode if proc is not None else None,
                error_code=error_code if error_code == "scope_violation" else fb_err,
                review_decision_token=token,
                compaction_detected=fb_compacted,
                peak_input_tokens=fb_peak,
            )
            with contextlib.suppress(OSError, ValueError):
                _safe_write_terminal_receipt(json_path, fallback_receipt, work_dir=work_dir)
                _project_finished(work_dir, projection_name, fallback_receipt)
                with contextlib.suppress(OSError):
                    core.win_fs_path(running_json_path).unlink(missing_ok=True)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="五客户端跨端调用与离线临时选型卡")
    p.add_argument("--discover", action="store_true", help="探测五端 CLI、模型目录与只读凭据状态")
    p.add_argument("--json", action="store_true", help="以 JSON 输出 --discover 结果")
    p.add_argument("--card", action="store_true", help="生成离线临时 HTML 选型卡（标准输出小于 200 字节）")
    p.add_argument("--target", default="", help="目标端: agy | codex | claude | dsh | opencode")
    p.add_argument("--cwd", default=".", help="任务工作目录")
    p.add_argument("--preset", default="review", choices=tuple(PRESETS.keys()))
    p.add_argument("--model", default="")
    p.add_argument("--effort", default="")
    p.add_argument("--prompt", default=None)
    p.add_argument("--timeout", type=float, default=0)
    p.add_argument("--dsh-auth", default="auto", choices=("auto", "native", "saved", "account"))
    p.add_argument("--verify-cmd", default="", help="可写跨端任务结束后在工作目录执行的确定性自检命令")
    p.add_argument("--allow-write", action="append", default=[], help="可写模式下允许修改的相对路径通配模式（可重复指定），越界拒绝并回滚")
    p.add_argument("--isolated-candidate", action="store_true", help="调用方确认独占隔离候选目录，允许在检测到违规时回滚全部工作树改动")
    p.add_argument("--slice-file", dest="slice_files", action="append", default=[], help="待纳入窗口比例与字节上限预检的分片文件路径（禁目录与通配符）")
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
        print("请指定 --target <agy|codex|claude|dsh|opencode>，或使用 --card / --discover", file=sys.stderr)
        return 2
    eff_headless, _, _ = apply_preset(args.preset, headless=args.headless, readonly=args.readonly, skills=args.skills)
    if args.prompt is not None:
        prompt = args.prompt
    elif args.dry_run or not eff_headless:
        prompt = ""
    elif sys.stdin is not None and not sys.stdin.isatty():
        prompt = sys.stdin.read()
    else:
        prompt = ""
    prev_signals: dict[int, Any] = {}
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
            verify_cmd=args.verify_cmd,
            allow_write=args.allow_write,
            isolated_candidate=args.isolated_candidate,
            slice_files=args.slice_files or None,
            audit_mode=args.audit,
            fanout=args.fanout,
            context_window_override=args.context_window,
        )
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    except (KeyboardInterrupt, _SignalInterrupt):
        return 130
    finally:
        for sig_obj, prev_h in prev_signals.items():
            if callable(prev_h) or prev_h in (signal.SIG_DFL, signal.SIG_IGN):
                with contextlib.suppress(ValueError, OSError):
                    signal.signal(sig_obj, prev_h)

    if args.dry_run or result.get("launched_interactive") or (code != 0 and not result.get("final_text")):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result.get("final_text") or "")
        tail = (
            f"\n[peer_agent] target={result['target']} exit={code} "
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
        tail += f" receipt={result.get('receipt_file')}"
        print(tail)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

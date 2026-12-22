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
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file() and str(_SCRIPTS.parent.parent) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l2_interop import catalog, select_card
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import catalog  # type: ignore[no-redef]
    import core  # type: ignore[no-redef]
    import select_card  # type: ignore[no-redef]

core.ensure_utf8_stdio()

PRESETS: dict[str, tuple[bool, bool, bool]] = {
    # preset -> (headless, readonly, skills)
    "review": (True, True, True),
    "clean": (True, True, False),
    "work": (True, False, True),
    "interactive": (False, False, True),
}

_STOP_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "quota_exhausted",
        re.compile(
            r"\b(?:quota_exhausted|provider\.quota|provider\.rate[-_]limit|rate_limit_exceeded|insufficient_quota|usage limit reached|quota exceeded|exceeded your current quota)\b"
            r"|(?:doesn't|does not)\s+have\s+an\s+eligible\s+[^\r\n\"]{1,80}\s+plan\b",
            re.I,
        ),
    ),
    ("insufficient_balance", re.compile(r"\b(?:insufficient_balance|balance_insufficient|payment required)\b", re.I)),
    (
        "missing_credential",
        re.compile(
            r"\b(?:missing_credential|provider\.auth|authentication_error|invalid_api_key|not logged in|account_sign_in_required|authentication fails)\b",
            re.I,
        ),
    ),
)
_DSH_SKILL_PLUGINS: tuple[str, ...] = ("skill", "skill-filesystem", "tool-skill", "upstream-skills")
_OPENCODE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")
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
_OUTER_SANDBOX_MODES: tuple[str, ...] = ("none", "gemini-task")
_REVIEW_VETO_RE = re.compile(r"(?:暂不建议封版|不建议封版|审查否决|阻断放行|VERDICT:\s*REJECT\b|未通过审查)", re.I)
_REVIEW_APPROVE_RE = re.compile(r"(?:VERDICT:\s*APPROVE\b)", re.I)
_REVIEW_NEEDS_EVIDENCE_RE = re.compile(r"(?:VERDICT:\s*NEEDS_EVIDENCE\b)", re.I)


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
    """在 Windows 下将子进程挂载至内核作业对象（Job Object），确保受限沙盒内亦可同步级联终止整棵子孙进程树。"""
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
        info.BasicLimitInformation.LimitFlags = 0x2800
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
    _close_win_job(proc, terminate=True)
    terminate_process_tree(proc.pid)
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


def _read_opencode_disk_mcp_servers(config_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """只读读取磁盘 opencode.json 中的 mcp.servers 字典映射。"""
    cdir = catalog.resolve_opencode_config_dir(config_dir)
    cfg_file = cdir / "opencode.json"
    if not core.is_safe_local_path(cfg_file) or not core.win_fs_path(cfg_file).is_file():
        return {}
    try:
        parsed = json.loads(core.read_bounded_bytes(cfg_file, 2 * 1024 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    mcp_obj = parsed.get("mcp")
    if not isinstance(mcp_obj, dict):
        return {}
    servers = mcp_obj.get("servers")
    if not isinstance(servers, dict):
        return {}
    return {
        k: copy.deepcopy(v)
        for k, v in servers.items()
        if isinstance(k, str) and k.strip() and isinstance(v, dict)
    }


def _build_opencode_mcp_disable_overlay(
    config_dir: Path | None = None,
    *,
    existing_obj: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """合并磁盘 opencode.json 与输入环境变量 OPENCODE_CONFIG_CONTENT 中的 mcp.servers，对未停用服务生成停用覆盖字典。"""
    merged_servers = _read_opencode_disk_mcp_servers(config_dir)
    if isinstance(existing_obj, dict):
        env_mcp = existing_obj.get("mcp")
        env_servers = env_mcp.get("servers") if isinstance(env_mcp, dict) else None
        if isinstance(env_servers, dict):
            for name, srv_cfg in env_servers.items():
                if not isinstance(name, str) or not name.strip() or not isinstance(srv_cfg, dict):
                    continue
                prev = merged_servers.get(name)
                merged_servers[name] = (
                    core.deep_merge_dict(prev, srv_cfg) if isinstance(prev, dict) else copy.deepcopy(srv_cfg)
                )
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
    if not skills:
        extra_env.update(_OPENCODE_CLEAN_ENV_FLAGS)
    if headless and readonly:
        agent_name = "readonly-auditor" if skills else "readonly-clean"
        if not _opencode_agent_card_present(agent_name, config_dir=eff_cfg_dir):
            overlay = build_opencode_readonly_overlay(agent_name, skills=skills)
        mcp_overlay = _build_opencode_mcp_disable_overlay(config_dir=eff_cfg_dir, existing_obj=existing_obj)
        if mcp_overlay is not None:
            overlay = core.deep_merge_dict(overlay, mcp_overlay) if overlay is not None else mcp_overlay
    elif not headless and model_selector:
        overlay = {"model": model_selector}
    if overlay is not None:
        merged_overlay = core.deep_merge_dict(existing_obj, overlay) if existing_obj is not None else overlay
        extra_env["OPENCODE_CONFIG_CONTENT"] = json.dumps(merged_overlay, ensure_ascii=False, separators=(",", ":"))
    return extra_env, overlay


def _infer_real_user_home(cur_home: Path, exe_path: str = "") -> Path | None:
    env_codex = str(os.environ.get("CODEX_HOME") or "").strip()
    if env_codex:
        cand_ch = core.strip_win_extended_drive(Path(env_codex).expanduser()).absolute()
        if cand_ch.name.casefold() == ".codex":
            return cand_ch.parent
    parts = cur_home.parts
    low_parts = [p.casefold() for p in parts]
    if ".gemini" in low_parts:
        idx = low_parts.index(".gemini")
        if idx >= 2:
            return Path(*parts[:idx])
    if exe_path:
        ep = core.strip_win_extended_drive(Path(exe_path).expanduser()).absolute()
        ep_low = [p.casefold() for p in ep.parts]
        if ".local" in ep_low:
            idx = ep_low.index(".local")
            if idx >= 2:
                return Path(*ep.parts[:idx])
    return None


def _attest_gemini_task_outer_sandbox(
    *,
    exe_path: str = "",
    sentinel_path: str = "",
) -> dict[str, Any]:
    """执行三因子失败即阻断的外层沙盒运行期自检：隔离主目录特征 + 未授权宿主机哨兵路径拒绝访问实测。"""
    cur_home = core.strip_win_extended_drive(Path.home()).absolute()
    cur_up_raw = str(os.environ.get("USERPROFILE") or os.environ.get("HOME") or str(cur_home)).strip()
    cur_up = core.strip_win_extended_drive(Path(cur_up_raw)).absolute()
    real_home = _infer_real_user_home(cur_home, exe_path=exe_path)
    if sentinel_path:
        sp_clean = core.strip_win_extended_drive(Path(sentinel_path).expanduser()).absolute()
        if real_home is None:
            real_home = sp_clean.parent
    if real_home is None:
        raise PermissionError("outer_sandbox_attestation_failed: 无法定位真实宿主机主目录，拒绝启用内层沙盒绕过")
    norm_cur_home = os.path.normcase(os.path.normpath(str(cur_home)))
    norm_cur_up = os.path.normcase(os.path.normpath(str(cur_up)))
    norm_real_home = os.path.normcase(os.path.normpath(str(real_home)))
    if norm_cur_home == norm_real_home or norm_cur_up == norm_real_home:
        raise PermissionError("outer_sandbox_attestation_failed: 当前进程主目录与真实用户目录一致，处于无外层隔离裸机环境")

    probes = (
        [core.strip_win_extended_drive(Path(sentinel_path).expanduser()).absolute()]
        if sentinel_path
        else [real_home / "Desktop", real_home / "Documents", real_home / "Downloads"]
    )
    last_errno: int | None = None
    for p_cand in probes:
        fs_p = core.win_fs_path(p_cand)
        try:
            if os.path.isdir(fs_p):
                os.listdir(fs_p)
                raise PermissionError(
                    f"outer_sandbox_attestation_failed: 未授权宿主机目录 {p_cand.name} 仍可枚举访问，拒绝降级内层沙盒"
                )
            with open(fs_p, "rb") as fp:
                fp.read(1)
            raise PermissionError(
                f"outer_sandbox_attestation_failed: 未授权宿主机哨兵路径 {p_cand.name} 仍可读取，拒绝降级内层沙盒"
            )
        except PermissionError as p_exc:
            if str(p_exc).startswith("outer_sandbox_attestation_failed:"):
                raise
            last_errno = int(getattr(p_exc, "winerror", None) or getattr(p_exc, "errno", None) or 13)
        except OSError as os_exc:
            last_errno = int(getattr(os_exc, "winerror", None) or getattr(os_exc, "errno", None) or 2)
    return {
        "attested": True,
        "outer_sandbox": "gemini-task",
        "real_codex_home": str(real_home / ".codex"),
        "sentinel_errno": last_errno,
    }


def _prepare_ephemeral_codex_home(real_codex_home: Path, *, model: str = "", effort: str = "") -> Path:
    """构建一次性只读凭据投射 CODEX_HOME，仅复制鉴权与模型缓存文件并锁定最高档模型参数，物理隔离真实 ~/.codex 写风险。"""
    tmp_home = Path(tempfile.mkdtemp(prefix="codex-peer-home-"))
    src_home = core.strip_win_extended_drive(real_codex_home.expanduser()).absolute()
    if core.is_safe_local_path(src_home) and core.win_fs_path(src_home).is_dir():
        for fname in ("auth.json", "models_cache.json"):
            src_f = src_home / fname
            fs_src = core.win_fs_path(src_f)
            with contextlib.suppress(OSError, ValueError):
                if core.is_safe_local_path(src_f) and not core.is_reparse_or_link(src_f) and fs_src.is_file():
                    raw_b = core.read_bounded_bytes(src_f, 4 * 1024 * 1024)
                    core.atomic_write_bytes(tmp_home / fname, raw_b, reject_hardlink=True, dir_mode=0o700)
    eff_model = catalog.validate_model_name(model) or "gpt-6.3-astra"
    eff_effort = catalog.validate_effort(effort, "codex") or "max"
    clean_toml = (
        f'model = "{eff_model}"\n'
        f'model_reasoning_effort = "{eff_effort}"\n'
        'approval_policy = "never"\n\n'
        "[features]\n"
        "hooks = false\n"
        "memories = false\n"
        "chronicle = false\n"
    )
    core.atomic_write_text(tmp_home / "config.toml", clean_toml, reject_hardlink=True, dir_mode=0o700)
    return tmp_home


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
    outer_sandbox: str = "none",
) -> list[str]:
    canon = catalog.canonical_target(target)
    norm_outer = (outer_sandbox or "none").strip().lower()
    if norm_outer not in _OUTER_SANDBOX_MODES:
        raise ValueError(f"不支持的 --outer-sandbox 模式: {outer_sandbox!r}")
    if norm_outer == "gemini-task" and (canon != "codex" or headed):
        raise ValueError("--outer-sandbox gemini-task 仅支持 codex 后台无头模式")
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
            codex_sb = "danger-full-access" if norm_outer == "gemini-task" else ("read-only" if eff_readonly else "workspace-write")
            cmd.extend(["-a", "never", "exec", "--json", "-s", codex_sb, "--skip-git-repo-check", "-C", str(cwd)])
            if effort_clean:
                cmd.extend(["-c", f'model_reasoning_effort="{effort_clean}"'])
            if model_clean:
                cmd.extend(["-m", model_clean])
            if not skills:
                cmd.extend(["--enable", "skip_host_skill_discovery"])
            cmd.append("--ephemeral")
            if norm_outer == "gemini-task" and prompt:
                cmd.extend(["--", prompt])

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
    for code, pat in _STOP_ERROR_PATTERNS:
        if pat.search(text):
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
        if s.isascii() and s.isdigit():
            num = int(s, 10)
            if 100 <= num <= 599:
                return num
    return None


def _extract_http_status_code(obj: dict[str, Any], err_val: Any = None) -> int | None:
    err_dict = err_val if isinstance(err_val, dict) else {}
    err_data = err_dict.get("data") if isinstance(err_dict.get("data"), dict) else {}
    nested_err = (
        err_data.get("error")
        if isinstance(err_data.get("error"), dict)
        else (err_dict.get("error") if isinstance(err_dict.get("error"), dict) else {})
    )
    for container in (err_dict, err_data, nested_err, obj):
        if not isinstance(container, dict):
            continue
        for key in ("status", "statusCode", "status_code", "httpStatus", "http_status"):
            code = _parse_http_code(container.get(key))
            if code is not None:
                return code
    return None


def _classify_structured_error_type(obj: dict[str, Any], err_val: Any = None) -> str:
    err_dict = err_val if isinstance(err_val, dict) else {}
    err_data = err_dict.get("data") if isinstance(err_dict.get("data"), dict) else {}
    nested_err = (
        err_data.get("error")
        if isinstance(err_data.get("error"), dict)
        else (err_dict.get("error") if isinstance(err_dict.get("error"), dict) else {})
    )
    for container in (err_dict, err_data, nested_err, obj):
        if not isinstance(container, dict):
            continue
        for key in ("type", "code", "error_code"):
            raw = container.get(key)
            if not isinstance(raw, str):
                continue
            t = raw.strip().lower()
            if t in ("provider.quota", "provider.rate-limit", "provider.rate_limit", "quota_exhausted", "rate_limit_exceeded", "insufficient_quota"):
                return "quota_exhausted"
            if t in ("insufficient_balance", "balance_insufficient"):
                return "insufficient_balance"
            if t in ("provider.auth", "missing_credential", "authentication_error", "invalid_api_key", "account_sign_in_required"):
                return "missing_credential"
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
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    # 工具返回、中间工具事件、推理块、无冲突自动重试事件与普通用户消息绝非终态 API 配额/凭据停机错误
    if (
        kind in ("tool_result", "tool_use", "user", "item.started", "item.updated", "reasoning", "step_start", "background_wait")
        or _is_non_terminal_retry_event(obj)
        or obj.get("tool_use_id") is not None
    ):
        return ""
    if kind == "item.completed" and isinstance(obj.get("item"), dict):
        item_type = str(obj["item"].get("type") or "").lower()
        if item_type != "error":
            return ""
        return _match_stop_error_text(json.dumps(obj["item"], ensure_ascii=False))
    err_val = obj.get("error")
    if err_val:
        structured = _classify_structured_error_type(obj, err_val)
        if structured:
            return structured
        if _extract_http_status_code(obj, err_val) == 402:
            return "quota_exhausted"
        err_txt = err_val if isinstance(err_val, str) else json.dumps(err_val, ensure_ascii=False)
        code = _match_stop_error_text(err_txt)
        if code:
            return code
    is_err_event = (
        kind in ("error", "fatal", "turn.failed", "stream_error", "api_error")
        or ev in ("error", "failed")
        or sub.startswith("error")
        or obj.get("is_error") is True
        or (kind == "result" and (obj.get("is_error") is True or sub == "error"))
    )
    if is_err_event:
        structured = _classify_structured_error_type(obj, err_val)
        if structured:
            return structured
        if _extract_http_status_code(obj, err_val) == 402:
            return "quota_exhausted"
        candidates: list[str] = []
        for k in ("code", "error_code", "type", "message", "result", "detail", "reason", "text"):
            v = obj.get(k)
            if isinstance(v, str) and v:
                candidates.append(v)
            elif isinstance(v, dict):
                candidates.append(json.dumps(v, ensure_ascii=False))
        matched = _match_stop_error_text("\n".join(candidates))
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


def _extract_confirmed_model_from_line(line: str) -> str:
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
    for candidate in (
        obj.get("model"),
        obj.get("modelID"),
        part.get("model"),
        part.get("modelID"),
        (obj.get("init") or {}).get("model") if isinstance(obj.get("init"), dict) else None,
        (obj.get("message") or {}).get("model") if isinstance(obj.get("message"), dict) else None,
        (obj.get("response") or {}).get("model") if isinstance(obj.get("response"), dict) else None,
        (obj.get("result") or {}).get("model") if isinstance(obj.get("result"), dict) else None,
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return ""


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
    err_val = obj.get("error")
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
            http_code = _extract_http_status_code(obj, err_val)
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


def _extract_stream_info(
    canon: str,
    raw_lines: list[str] | deque[str],
    *,
    stderr_lines: list[str] | deque[str] | None = None,
) -> dict[str, Any]:
    """解析五端 stream-json 日志，提取最终可见答复、确认型号、终态错误码与脱敏错误详情。"""
    confirmed_model = ""
    answers: list[str] = []
    oc_msg_order: list[str] = []
    oc_msg_chunks: dict[str, list[str]] = {}
    error_code = ""
    error_detail = ""
    terminal_error = False
    pending_retry = False
    pending_retry_detail = ""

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
        if first_stop_hit:
            error_detail = _extract_error_detail_from_obj(obj) or _redact_diagnostic_text(s)
        elif hit_code and not error_detail:
            error_detail = _extract_error_detail_from_obj(obj)

        # 提取确认型号
        part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else {}
        for candidate in (
            obj.get("model"),
            obj.get("modelID"),
            part_obj.get("model"),
            part_obj.get("modelID"),
            (obj.get("init") or {}).get("model") if isinstance(obj.get("init"), dict) else None,
            (obj.get("message") or {}).get("model") if isinstance(obj.get("message"), dict) else None,
            (obj.get("response") or {}).get("model") if isinstance(obj.get("response"), dict) else None,
            (obj.get("result") or {}).get("model") if isinstance(obj.get("result"), dict) else None,
        ):
            if isinstance(candidate, str) and candidate.strip():
                confirmed_model = candidate.strip()

        # 提取最终文本
        ev = obj.get("event")
        kind = obj.get("type")
        if _is_non_terminal_retry_event(obj):
            pending_retry = True
            r_det = _extract_error_detail_from_obj(obj, allow_retry=True)
            if r_det:
                pending_retry_detail = r_det
            continue
        if (
            kind in ("turn.failed", "fatal", "stream_error", "api_error", "error")
            or ev in ("error", "failed")
            or (obj.get("is_error") is True and kind != "result")
        ):
            terminal_error = True
            if not error_detail:
                error_detail = _extract_error_detail_from_obj(obj)
            continue
        if canon == "agy":
            agy_res: dict[str, Any] | None = None
            if ev == "result" and isinstance(obj.get("result"), dict):
                agy_res = obj["result"]
            elif not ev and not kind and isinstance(obj.get("status"), str) and (
                obj["status"].strip().upper() in _AGY_TERMINAL_ALL_STATUSES
                or "response" in obj
                or "error" in obj
                or "conversation_id" in obj
            ):
                agy_res = obj
            if agy_res is not None:
                status = str(agy_res.get("status") or "").strip().upper()
                if status and status not in _AGY_TERMINAL_OK_STATUSES:
                    terminal_error = True
                    continue
                if agy_res.get("error") and not status:
                    terminal_error = True
                    continue
                pending_retry = False
                resp = agy_res.get("response")
                if isinstance(resp, str) and resp.strip():
                    answers.append(resp.strip())
        elif canon == "codex":
            if kind == "turn.completed":
                pending_retry = False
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
                        answers.append(txt.strip())
        elif canon == "claude":
            if kind == "result":
                if obj.get("is_error") is True or str(obj.get("subtype") or "").startswith("error"):
                    terminal_error = True
                else:
                    pending_retry = False
                    if isinstance(obj.get("result"), str) and obj["result"].strip():
                        answers.append(obj["result"].strip())
        elif canon == "dsh" and kind == "final":
            reason = obj.get("reason")
            reason = reason.get("kind") if isinstance(reason, dict) else reason
            if reason in ("error", "failed", "cancelled", "canceled", "aborted", "interrupted"):
                terminal_error = True
                continue
            txt = obj.get("text")
            if isinstance(txt, str) and txt.strip():
                pending_retry = False
                answers.append(txt.strip())
        elif canon == "opencode":
            if kind == "text":
                txt = part_obj.get("text") if isinstance(part_obj.get("text"), str) else (obj.get("text") if isinstance(obj.get("text"), str) else "")
                if txt:
                    if txt.strip():
                        pending_retry = False
                    mid = str(part_obj.get("messageID") or obj.get("messageID") or "")
                    if mid not in oc_msg_chunks:
                        oc_msg_order.append(mid)
                        oc_msg_chunks[mid] = []
                    oc_msg_chunks[mid].append(txt)
            elif kind == "step_finish":
                fin_reason = str(part_obj.get("reason") or obj.get("reason") or "").strip().lower()
                if fin_reason in ("error", "failed", "aborted", "cancelled", "canceled", "interrupted"):
                    terminal_error = True
                else:
                    pending_retry = False

    if pending_retry:
        terminal_error = True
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
    if not error_code and terminal_error:
        error_code = "peer_error"
    return {
        "confirmed_model": confirmed_model,
        "final_text": final_text,
        "error_code": error_code,
        "error_detail": error_detail,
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
                continue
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
        norm_rel = rel.replace("\\", "/").lstrip("./")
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


def _capture_dirty_file_backups(
    cwd: Path,
    snap_before: dict[str, tuple[str, int, int, str]] | None,
) -> tuple[Path | None, dict[str, bytes | None]]:
    if snap_before is None:
        return None, {}
    git_root = _resolve_git_root(cwd)
    if git_root is None:
        return None, {}
    backups: dict[str, bytes | None] = {}
    for rel_p, (_xy, size, _mt, _sha) in snap_before.items():
        fpath = git_root / rel_p
        fs_f = core.win_fs_path(fpath)
        if not os.path.lexists(fs_f):
            backups[rel_p] = None
        elif 0 <= size <= _GIT_HASH_MAX_BYTES and core.is_safe_local_path(fpath) and not core.is_reparse_or_link(fpath):
            with contextlib.suppress(OSError, ValueError):
                if fs_f.is_file():
                    backups[rel_p] = core.read_bounded_bytes(fpath, _GIT_HASH_MAX_BYTES)
    return git_root, backups


def _rollback_changed_files(
    git_root: Path | None,
    changed_files: list[str] | None,
    snap_before: dict[str, tuple[str, int, int, str]] | None,
    pre_backups: dict[str, bytes | None],
) -> str:
    if not changed_files:
        return "not_required"
    if git_root is None or snap_before is None:
        return "unavailable"
    all_ok = True
    for rel_p in changed_files:
        fpath = git_root / rel_p
        fs_f = core.win_fs_path(fpath)
        if not core.is_safe_local_path(fpath):
            all_ok = False
            continue
        if rel_p in snap_before:
            if rel_p in pre_backups:
                raw_prev = pre_backups[rel_p]
                try:
                    if raw_prev is None:
                        if os.path.lexists(fs_f) and not fs_f.is_dir():
                            fs_f.unlink()
                    else:
                        core.atomic_write_bytes(fpath, raw_prev, reject_hardlink=True)
                except (OSError, ValueError):
                    all_ok = False
            else:
                all_ok = False
            continue
        try:
            chk = subprocess.run(
                ["git", "--no-optional-locks", "-C", str(git_root), "ls-files", "--error-unmatch", "--", rel_p],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=3,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
            )
            if chk.returncode == 0:
                co = subprocess.run(
                    ["git", "--no-optional-locks", "-C", str(git_root), "checkout", "-q", "HEAD", "--", rel_p],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=5,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
                )
                if co.returncode != 0:
                    all_ok = False
            elif os.path.lexists(fs_f) and not fs_f.is_dir():
                fs_f.unlink()
        except (OSError, subprocess.SubprocessError):
            all_ok = False
    return "rolled_back" if all_ok else "partial_failed"


def _git_worktree_snapshot(cwd: Path) -> dict[str, tuple[str, int, int, str]] | None:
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

    git_root = next(
        (p for p in (base_cwd, *base_cwd.parents) if os.path.lexists(core.win_fs_path(p / ".git"))),
        None,
    )
    if git_root is None:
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
                git_root = core.strip_win_extended_drive(Path(top.stdout.strip()).resolve())
        except (OSError, subprocess.SubprocessError):
            pass
    if git_root is None:
        git_root = base_cwd
    work_rel = ""
    if base_cwd != git_root:
        with contextlib.suppress(ValueError):
            work_rel = base_cwd.relative_to(git_root).as_posix()

    snap: dict[str, tuple[str, int, int, str]] = {}
    tokens = (proc.stdout or b"").split(b"\x00")
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        idx += 1
        if len(tok) < 4 or tok[2:3] != b" ":
            continue
        xy_status = tok[:2].decode("ascii", errors="replace")
        raw_rel = _normalize_git_relpath(tok[3:].decode("utf-8", errors="replace"))
        orig_rel = ""
        if ("R" in xy_status or "C" in xy_status) and idx < len(tokens):
            orig_rel = _normalize_git_relpath(tokens[idx].decode("utf-8", errors="replace"))
            idx += 1
        if not raw_rel:
            continue
        if _is_excluded_receipt_relpath(raw_rel, work_rel):
            if "R" in xy_status and orig_rel and not _is_excluded_receipt_relpath(orig_rel, work_rel):
                snap[orig_rel] = (f"{xy_status}->excluded", -1, -1, "moved_to_excluded")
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
                flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                with os.fdopen(os.open(fs_file, flags), "rb") as fp:
                    sha256_hex = hashlib.sha256(fp.read(_GIT_HASH_MAX_BYTES + 1)).hexdigest()
        except OSError:
            pass
        if orig_rel:
            orig_tag = "<excluded>" if _is_excluded_receipt_relpath(orig_rel, work_rel) else orig_rel
            sha256_hex = f"{sha256_hex}<-{orig_tag}"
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
        if vproc is not None and vproc.poll() is None:
            _kill_and_reap(vproc)
        _close_win_job(vproc, terminate=True)
        if reader is not None:
            reader.join(timeout=1.0)
        if vproc is not None and vproc.stdout is not None:
            with contextlib.suppress(OSError, ValueError, RuntimeError, BufferError):
                vproc.stdout.close()
    non_empty = [ln.strip() for ln in out_buf.lines if ln.strip()]
    joined = " | ".join(non_empty[-6:]) if non_empty else ""
    return rc, _redact_diagnostic_text(joined, max_chars=240)


def _local_state_receipt_dir(cwd: Path) -> Path:
    base_cwd = core.strip_win_extended_drive(cwd).expanduser().absolute()
    norm_key = os.path.normcase(os.path.normpath(str(base_cwd))).replace("\\", "/")
    slug = hashlib.sha256(norm_key.encode("utf-8", errors="replace")).hexdigest()[:16]
    override = os.environ.get("UGUARD_RECEIPT_STATE_DIR")
    if override:
        root = core.strip_win_extended_drive(Path(override)).expanduser().absolute()
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        root = core.strip_win_extended_drive(Path(os.environ["LOCALAPPDATA"]) / "cae-harness" / "receipts").absolute()
    else:
        root = core.strip_win_extended_drive(Path.home() / ".local" / "state" / "cae-harness" / "receipts").absolute()
    cand = root / slug
    if not core.is_safe_local_path(cand):
        raise ValueError(f"不安全的本机状态回执目录: {cand}")
    core.win_fs_path(cand).mkdir(parents=True, exist_ok=True)
    return cand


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


def _compute_receipt_verdict(
    *,
    eff_readonly: bool,
    exit_code: int,
    error_code: str,
    verify_exit_code: int | None,
    final_text: str,
) -> tuple[str, str | None]:
    rev_token: str | None = None
    if eff_readonly and final_text:
        if _REVIEW_VETO_RE.search(final_text):
            rev_token = "REJECT"
        elif _REVIEW_NEEDS_EVIDENCE_RE.search(final_text):
            rev_token = "NEEDS_EVIDENCE"
        elif _REVIEW_APPROVE_RE.search(final_text):
            rev_token = "APPROVE"
    if error_code in ("readonly_violation", "scope_violation"):
        return "rejected_scope_violation", rev_token
    if error_code == "timeout":
        return "rejected_timeout_dirty", rev_token
    if error_code == "verify_failed" or (type(verify_exit_code) is int and verify_exit_code != 0):
        return "rejected_verify_failed", rev_token
    if error_code in _QUOTA_AUTH_ERROR_CODES:
        return "stopped_quota_or_auth", rev_token
    if exit_code != 0 or error_code:
        return "failed_process", rev_token
    if eff_readonly:
        if rev_token == "REJECT":
            return "review_rejected", rev_token
        if rev_token == "NEEDS_EVIDENCE":
            return "needs_evidence", rev_token
        return "review_approved", (rev_token or "APPROVE")
    if verify_exit_code == 0:
        return "accepted_verified", rev_token
    return "accepted_pending_review", rev_token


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
    outer_sandbox: str = "none",
    sandbox_sentinel: str = "",
    allow_write: list[str] | tuple[str, ...] | None = None,
) -> tuple[int, dict[str, Any]]:
    """执行跨端调用，将原始流与完整答复写入回执目录，返回 (exit_code, receipt_dict)。"""
    if "\x00" in (verify_cmd or ""):
        raise ValueError("无效的 --verify-cmd 参数")
    norm_outer = (outer_sandbox or "none").strip().lower()
    if norm_outer not in _OUTER_SANDBOX_MODES:
        raise ValueError(f"不支持的 --outer-sandbox 模式: {outer_sandbox!r}")
    allow_write_globs = _normalize_allow_write_globs(allow_write)
    clean_verify_cmd = (verify_cmd or "").strip()
    display_verify_cmd = _redact_diagnostic_text(clean_verify_cmd, max_chars=512) if clean_verify_cmd else None
    canon = catalog.canonical_target(target)
    eff_headless, eff_readonly, eff_skills = apply_preset(preset, headless=headless, readonly=readonly, skills=skills)
    if norm_outer == "gemini-task" and (canon != "codex" or not eff_headless):
        return 2, {
            "ok": False,
            "error": "invalid_arguments",
            "error_code": "invalid_arguments",
            "reason": "--outer-sandbox gemini-task 仅支持 codex 后台无头模式",
        }
    if allow_write_globs and eff_readonly:
        return 2, {
            "ok": False,
            "error": "invalid_arguments",
            "error_code": "invalid_arguments",
            "reason": "只读模式不允许指定 --allow-write 写入白名单",
        }
    if clean_verify_cmd and eff_readonly:
        return 2, {
            "ok": False,
            "error": "invalid_arguments",
            "error_code": "invalid_arguments",
            "reason": "只读模式不允许附加 --verify-cmd 自检命令",
        }
    work_dir = core.strip_win_extended_drive(core.win_fs_path(cwd.expanduser()).resolve())
    if not core.is_safe_local_path(work_dir) or not core.win_fs_path(work_dir).is_dir():
        raise ValueError(f"工作目录不可用或不安全: {cwd}")

    depth = max(
        _parse_peer_depth(os.environ.get("UGUARD_PEER_DEPTH")),
        _parse_peer_depth(os.environ.get("CAE_HARNESS_DEPTH")),
    )
    if depth >= 1 and not dry_run:
        return 2, {"ok": False, "error": "nested_peer_blocked", "reason": "跨端调用限单层，禁止嵌套递归"}

    cli_installed = True
    if binary_override:
        exe = binary_override
        cli_ver = ""
    else:
        binfo = catalog.resolve_client_binary(canon)
        if not binfo["installed"] or not binfo["path"]:
            if not dry_run:
                return 2, {"ok": False, "error": "binary_not_found", "reason": f"未发现本机 {canon} 可执行文件"}
            cli_installed = False
            exe = canon
            cli_ver = ""
        else:
            exe = binfo["path"]
            cli_ver = binfo["version"]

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
    attestation_info: dict[str, Any] | None = None
    if norm_outer == "gemini-task":
        try:
            attestation_info = _attest_gemini_task_outer_sandbox(exe_path=exe, sentinel_path=sandbox_sentinel)
        except PermissionError as att_exc:
            return 2, {
                "ok": False,
                "error": "outer_sandbox_attestation_failed",
                "error_code": "outer_sandbox_attestation_failed",
                "reason": str(att_exc),
            }
        if not auth_info["ready"]:
            inferred_ch = Path(attestation_info["real_codex_home"])
            auth_f = inferred_ch / "auth.json"
            if (
                core.is_safe_local_path(auth_f)
                and core.win_fs_path(auth_f).is_file()
                and core.win_fs_path(auth_f).stat().st_size > 2
            ):
                auth_info = {**auth_info, "ready": True, "hint": "isolated_outer_sandbox_codex_auth"}

    cmd = build_command(
        canon,
        prompt if (not eff_headless or norm_outer == "gemini-task") else "",
        binary=exe,
        model=resolved_model,
        effort=resolved_effort,
        headed=not eff_headless,
        skills=eff_skills,
        readonly=eff_readonly,
        cwd=str(work_dir),
        timeout=timeout,
        dsh_auth=effective_dsh_auth,
        outer_sandbox=norm_outer,
    )

    if dry_run:
        dry_res: dict[str, Any] = {
            "ok": True,
            "dry_run": True,
            "target": canon,
            "cli_installed": cli_installed,
            "cli_version": cli_ver,
            "preset": preset,
            "headless": eff_headless,
            "readonly": eff_readonly,
            "skills": eff_skills,
            "actual_model": resolved_model,
            "effort": resolved_effort,
            "model_source": model_source,
            "auth_ready": auth_info["ready"] if canon != "opencode" else opencode_provider_ready,
            "auth_hint": auth_info["hint"],
            "verify_cmd": display_verify_cmd,
            "outer_sandbox": norm_outer,
            "outer_sandbox_attested": bool(attestation_info and attestation_info.get("attested")),
            "allow_write": allow_write_globs or None,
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
        return 2, {
            "ok": False,
            "error": "missing_credential",
            "error_code": "missing_credential",
            "target": canon,
            "provider": opencode_provider or None,
            "actual_model": resolved_model,
            "reason": f"OpenCode 供应商 {prov_label} 凭据未就绪（{auth_info['hint']}）",
        }

    if not eff_headless:
        _validate_batch_argv(cmd, allow_dry_placeholder=False)
        env = {**os.environ, "UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1", **oc_extra_env}
        subprocess.Popen(cmd, cwd=work_dir, env=env, start_new_session=(os.name != "nt"))
        inter_res: dict[str, Any] = {"ok": True, "target": canon, "preset": preset, "launched_interactive": True, "cmd": cmd}
        if canon == "opencode":
            inter_res["model_selector"] = oc_selector
            inter_res["opencode_env_overlay_keys"] = sorted(oc_extra_env.keys())
        return 0, inter_res

    if not prompt.strip():
        return 2, {"ok": False, "error": "empty_prompt", "reason": "后台跨端调用必须提供非空指令"}

    tmp_dsh_dir: Path | None = None
    tmp_codex_home: Path | None = None
    rid = uuid.uuid4().hex[:8]
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    rdir = _receipt_dir(work_dir)
    stream_path = rdir / f"{ts}_{canon}_{rid}.stream.jsonl"
    answer_path = rdir / f"{ts}_{canon}_{rid}.md"
    running_json_path = rdir / f"{ts}_{canon}_{rid}.running.json"
    json_path = rdir / f"{ts}_{canon}_{rid}.json"

    env = {k: v for k, v in os.environ.items() if k != "UGUARD_OUTER_SANDBOX"}
    env.update({"UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1", **oc_extra_env})
    snap_before = _git_worktree_snapshot(work_dir)
    git_root_for_rb, pre_dirty_backups = _capture_dirty_file_backups(work_dir, snap_before)
    start_t = time.monotonic()
    supervisor_pid = os.getpid()
    raw_buf = _BoundedLineBuffer(_MAX_BUFFERED_STDOUT_BYTES)
    stderr_buf = _BoundedLineBuffer(_MAX_BUFFERED_STDERR_BYTES)
    early_confirmed_model = ""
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
    try:
        try:
            if norm_outer == "gemini-task" and attestation_info is not None:
                tmp_codex_home = _prepare_ephemeral_codex_home(
                    Path(attestation_info["real_codex_home"]),
                    model=resolved_model,
                    effort=resolved_effort,
                )
                env["CODEX_HOME"] = str(tmp_codex_home)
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
                "status": "running",
                "verdict": "running",
                "pid": supervisor_pid,
                "receipt_id": rid,
                "timestamp": started_iso,
                "target": canon,
                "preset": preset,
                "outer_sandbox": norm_outer,
                "outer_sandbox_attested": bool(attestation_info and attestation_info.get("attested")),
                "actual_model": resolved_model,
                "confirmed_model": None,
                "effort": resolved_effort or None,
                "duration_sec": None,
                "exit_code": None,
                "process_exit_code": None,
                "cleanup_status": "pending",
                "stderr_line_count": 0,
                "error_code": None,
                "error_detail": None,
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
                    "actual_model": resolved_model,
                    "effort": resolved_effort or None,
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
            use_devnull_stdin = norm_outer == "gemini-task"
            proc = subprocess.Popen(
                cmd,
                cwd=work_dir,
                env=env,
                stdin=subprocess.DEVNULL if use_devnull_stdin else subprocess.PIPE,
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
            err_thread.start()
            out_thread.start()
            if not use_devnull_stdin:
                in_thread = threading.Thread(target=_feed_stdin, daemon=True)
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
                    cm = _extract_confirmed_model_from_line(line)
                    if cm:
                        early_confirmed_model = cm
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
        except (KeyboardInterrupt, _SignalInterrupt) as sig_exc:
            if proc is not None:
                _kill_and_reap(proc)
            if isinstance(sig_exc, _SignalInterrupt):
                failure = "interrupted"
                proc_code = (128 + sig_exc.signum) if sig_exc.signum > 0 else 143
            else:
                failure = "interrupted"
                proc_code = 130
        finally:
            if proc is not None and proc.poll() is None:
                _kill_and_reap(proc)
            _close_win_job(proc, terminate=True)
            if in_thread is not None:
                in_thread.join(timeout=0.5)
            if proc is not None and proc.stdin is not None:
                with contextlib.suppress(OSError, ValueError, RuntimeError, BufferError):
                    proc.stdin.close()
            if out_thread is not None:
                out_thread.join(timeout=1.0)
            if err_thread is not None:
                err_thread.join(timeout=1.0)
            if proc is not None:
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        with contextlib.suppress(OSError, ValueError, RuntimeError, BufferError):
                            stream.close()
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
                        cm = _extract_confirmed_model_from_line(line)
                        if cm:
                            early_confirmed_model = cm
                        if canon == "agy" and not agy_conv_id:
                            agy_conv_id = _extract_agy_conversation_id(line)
                        elif canon == "opencode" and not opencode_session_id:
                            opencode_session_id = _extract_opencode_session_id(line)
                    else:
                        stderr_buf.append(line)
            if log_fp is not None:
                with contextlib.suppress(OSError):
                    log_fp.close()
            if tmp_codex_home is not None:
                shutil.rmtree(tmp_codex_home, ignore_errors=True)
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
        changed_files: list[str] | None = None
        changed_files_count: int | None = None
        if snap_before is not None and snap_mid is not None:
            changed_files = sorted(
                p for p in (set(snap_before) | set(snap_mid)) if snap_before.get(p) != snap_mid.get(p)
            )
            changed_files_count = len(changed_files)

        parsed = _extract_stream_info(canon, raw_buf.lines, stderr_lines=stderr_buf.lines)
        confirmed_model = parsed["confirmed_model"] or early_confirmed_model
        final_text = "" if raw_buf.dropped_oversize else parsed["final_text"]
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
        rollback_status = "not_required"
        if eff_readonly and changed_files:
            error_code = "readonly_violation"
            rollback_status = _rollback_changed_files(git_root_for_rb, changed_files, snap_before, pre_dirty_backups)
            ro_note = f"只读预设下检测到工作区文件变更 ({len(changed_files)}): {', '.join(changed_files[:6])}"
            error_detail = f"{error_detail} | {ro_note}" if error_detail else ro_note
        elif out_of_scope_files:
            error_code = "scope_violation"
            rollback_status = _rollback_changed_files(git_root_for_rb, changed_files, snap_before, pre_dirty_backups)
            sc_note = f"检测到超出 --allow-write 白名单的文件变更 ({len(out_of_scope_files)}): {', '.join(out_of_scope_files[:6])}"
            error_detail = f"{error_detail} | {sc_note}" if error_detail else sc_note
        elif (timed_out or failure == "interrupted") and not eff_readonly and changed_files and allow_write_globs:
            rollback_status = _rollback_changed_files(git_root_for_rb, changed_files, snap_before, pre_dirty_backups)

        if not error_code:
            if proc_code:
                error_code = "process_failed"
            elif raw_buf.dropped_oversize:
                error_code = "output_line_oversize"
            elif not final_text:
                error_code = "no_output"
            elif cleanup_status in ("failed", "missing_conversation_id", "missing_session_id"):
                error_code = "cleanup_incomplete"
        if error_code in _QUOTA_AUTH_ERROR_CODES or base_quota_err:
            exit_code = 2
        elif error_code == "scope_violation":
            exit_code = 3
        elif error_code == "readonly_violation":
            exit_code = proc_code if proc_code not in (0, None) else 1
        else:
            exit_code = proc_code or int(bool(error_code))

        verify_exit_code: int | None = None
        verify_fail_note = ""
        if (
            clean_verify_cmd
            and not eff_readonly
            and failure != "interrupted"
            and proc_code != 130
            and error_code not in ("readonly_violation", "scope_violation")
            and rollback_status == "not_required"
            and ((not error_code and exit_code == 0) or (bool(changed_files) and not allow_write_globs))
        ):
            verify_env = {k: v for k, v in os.environ.items() if k != "UGUARD_OUTER_SANDBOX"}
            verify_env.update({"UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "1"})
            verify_exit_code, verify_out = _run_verify_command(
                clean_verify_cmd,
                cwd=work_dir,
                env=verify_env,
                timeout=_VERIFY_CMD_TIMEOUT_SEC,
            )
            # 在 --verify-cmd 执行完毕后重新采集终态工作树快照，防止自检命令产生未审计的文件变更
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
                        rollback_status = _rollback_changed_files(git_root_for_rb, changed_files, snap_before, pre_dirty_backups)
                        error_code = "scope_violation"
                        exit_code = 3
                        pv_note = f"自检命令产生了超出 --allow-write 白名单的变更 ({len(post_oos)}): {', '.join(post_oos[:6])}"
                        error_detail = f"{error_detail} | {pv_note}" if error_detail else pv_note
            if verify_exit_code != 0:
                v_tag = f"[verify_failed rc={verify_exit_code}]"
                v_note = f"{v_tag} {verify_out}".strip() if verify_out else v_tag
                verify_fail_note = _redact_diagnostic_text(v_note, max_chars=260)
                if not error_code and exit_code == 0:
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
            elif error_code:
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
        )
        finished_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        receipt: dict[str, Any] = {
            "schema_version": 3,
            "status": "completed",
            "verdict": verdict,
            "review_decision_token": rev_token,
            "pid": supervisor_pid,
            "receipt_id": rid,
            "timestamp": finished_iso,
            "target": canon,
            "preset": preset,
            "outer_sandbox": norm_outer,
            "outer_sandbox_attested": bool(attestation_info and attestation_info.get("attested")),
            "actual_model": resolved_model,
            "confirmed_model": confirmed_model or None,
            "effort": resolved_effort or None,
            "duration_sec": duration,
            "exit_code": exit_code,
            "process_exit_code": proc.returncode if proc is not None else None,
            "cleanup_status": cleanup_status,
            "stderr_line_count": stderr_buf.total_count,
            "error_code": error_code or None,
            "error_detail": error_detail or None,
            "allow_write": allow_write_globs or None,
            "changed_files": changed_files,
            "changed_files_count": changed_files_count,
            "out_of_scope_files": out_of_scope_files or None,
            "scope_violation": bool(out_of_scope_files or (eff_readonly and changed_files)),
            "snapshot_timing": "before_primary_and_after_verify",
            "rollback_status": rollback_status,
            "verify_cmd": display_verify_cmd,
            "verify_exit_code": verify_exit_code,
            "summary": summary_text,
            "answer_file": str(answer_path),
            "stream_log": str(stream_path),
            "receipt_file": str(json_path),
        }
        written_rcpt_path = _safe_write_terminal_receipt(json_path, receipt, work_dir=work_dir)
        receipt["receipt_file"] = str(written_rcpt_path)
        terminal_receipt_written = True
        with contextlib.suppress(OSError):
            core.win_fs_path(running_json_path).unlink(missing_ok=True)
        _emit_cloud_status_projection(
            work_dir,
            f"receipt_{ts}_{canon}_{rid}_finished.json",
            {
                "receipt_id": rid,
                "status": "completed",
                "verdict": verdict,
                "target": canon,
                "preset": preset,
                "confirmed_model": confirmed_model or resolved_model,
                "effort": resolved_effort or None,
                "finished_at_utc": finished_iso,
                "duration_sec": duration,
                "exit_code": exit_code,
                "verify_exit_code": verify_exit_code,
                "scope_violation": receipt["scope_violation"],
                "changed_files_count": changed_files_count,
                "rollback_status": rollback_status,
                "summary": summary_text,
            },
        )
        return exit_code, {**receipt, "final_text": final_text}
    except (KeyboardInterrupt, _SignalInterrupt) as outer_sig:
        aborted_by_interrupt = True
        if isinstance(outer_sig, _SignalInterrupt):
            aborted_sig_code = (128 + outer_sig.signum) if outer_sig.signum > 0 else 143
        else:
            aborted_sig_code = 130
        raise
    finally:
        if tmp_codex_home is not None:
            shutil.rmtree(tmp_codex_home, ignore_errors=True)
        if running_receipt_written and not terminal_receipt_written:
            fb_err = "interrupted" if (aborted_by_interrupt or failure == "interrupted") else "internal_error"
            if fb_err == "interrupted":
                fb_rc = (
                    aborted_sig_code
                    if aborted_sig_code is not None
                    else (proc_code if proc_code not in (0, 1, None) else 130)
                )
            else:
                fb_rc = 1
            fallback_receipt: dict[str, Any] = {
                **running_receipt,
                "status": "completed",
                "verdict": "failed_process",
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                "duration_sec": round(time.monotonic() - start_t, 2),
                "exit_code": fb_rc,
                "process_exit_code": proc.returncode if proc is not None else None,
                "cleanup_status": cleanup_status,
                "stderr_line_count": stderr_buf.total_count,
                "error_code": fb_err,
                "error_detail": fb_err,
                "summary": f"[{fb_err} | cleanup={cleanup_status}]",
            }
            with contextlib.suppress(OSError, ValueError):
                _safe_write_terminal_receipt(json_path, fallback_receipt, work_dir=work_dir)
            with contextlib.suppress(OSError):
                core.win_fs_path(running_json_path).unlink(missing_ok=True)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="五端轻量互调与零上下文临时选型卡")
    p.add_argument("--discover", action="store_true", help="探测五端 CLI、模型目录与只读凭据状态")
    p.add_argument("--json", action="store_true", help="以 JSON 输出 --discover 结果")
    p.add_argument("--card", action="store_true", help="生成零上下文离线临时 HTML 选型卡（stdout <200 字节）")
    p.add_argument("--target", default="", help="目标端: agy | codex | claude | dsh | opencode")
    p.add_argument("--cwd", default=".", help="任务工作目录")
    p.add_argument("--preset", default="review", choices=tuple(PRESETS.keys()))
    p.add_argument("--model", default="")
    p.add_argument("--effort", default="")
    p.add_argument("--prompt", default=None)
    p.add_argument("--timeout", type=float, default=0)
    p.add_argument("--dsh-auth", default="auto", choices=("auto", "native", "saved", "account"))
    p.add_argument("--verify-cmd", default="", help="可写跨端任务结束后在工作目录执行的确定性自检命令")
    p.add_argument(
        "--outer-sandbox",
        default="none",
        choices=_OUTER_SANDBOX_MODES,
        help="外层操作系统沙盒桥接模式（gemini-task 执行未授权路径负向探针并投射一次性只读 CODEX_HOME）",
    )
    p.add_argument("--sandbox-sentinel", default="", help="外层沙盒自检使用的已知未授权宿主机哨兵路径")
    p.add_argument("--allow-write", action="append", default=[], help="可写模式下允许修改的相对路径通配模式（可重复指定，越界自动回滚）")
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
            outer_sandbox=args.outer_sandbox,
            sandbox_sentinel=args.sandbox_sentinel,
            allow_write=args.allow_write,
        )
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    except _SignalInterrupt as sig_exc:
        return (128 + sig_exc.signum) if sig_exc.signum > 0 else 143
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
            f"model={result.get('confirmed_model') or result.get('actual_model')} "
            f"cleanup={result.get('cleanup_status') or 'not_required'}"
        )
        if result.get("error_code"):
            tail += f" error={result['error_code']}"
        if result.get("verify_exit_code") is not None:
            tail += f" verify_rc={result['verify_exit_code']}"
        tail += f" receipt={result.get('receipt_file')}"
        print(tail)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

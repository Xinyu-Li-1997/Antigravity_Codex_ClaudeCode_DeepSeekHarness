#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Antigravity、Codex 与 Claude Code 共用的零阻断生命周期钩子入口（连续性恢复与分离式历史归档，无 PreToolUse）。"""

from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))
if (HOOKS_DIR.parent.parent / "runtime" / "l0_core" / "core.py").is_file() and str(HOOKS_DIR.parent.parent) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l1_continuity import recovery, transcript
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core, recovery, transcript  # type: ignore[no-redef]

core.ensure_utf8_stdio()

_MAX_HOOK_STDIN_BYTES = 4 * 1024 * 1024
_MAX_STOP_STDIN_BYTES = 32 * 1024 * 1024
_ON_STOP_DUPLICATE_THROTTLE_SEC = 2.0
_ON_STOP_ALIVE_GUARD_SEC = 30.0

_WIN_DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
_WIN_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
_WIN_CREATE_BREAKAWAY_FROM_JOB = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)


def _in_peer_subagent() -> bool:
    for k in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH"):
        raw = os.environ.get(k, "").strip()
        if not raw:
            continue
        if "_" in raw:
            return True
        try:
            if int(raw, 10) != 0:
                return True
        except ValueError:
            return True
    return False


def _default_state_dir(client: str, explicit: str) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    if client == "antigravity":
        data_root = os.environ.get("ANTIGRAVITY_PLUGIN_DATA") or os.environ.get("PLUGIN_DATA")
        return (Path(data_root).expanduser() / "state") if data_root else (HOOKS_DIR / "state")
    if client == "claude":
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")).expanduser()
        return home / "hooks" / "state"
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    return home / "hooks" / "state"


def _history_config_enabled() -> bool:
    override = os.environ.get("UGUARD_HISTORY_STATE_DIR", "").strip()
    if override:
        base = Path(override).expanduser()
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "cae-harness" / "history"
    else:
        base = Path.home() / ".local" / "state" / "cae-harness" / "history"
    cfg_path = core.strip_win_extended_drive(base / "config.json").expanduser().absolute()
    if not (core.is_safe_local_path(cfg_path) and core.win_fs_path(cfg_path).is_file()):
        return False
    try:
        data = json.loads(core.read_bounded_bytes(cfg_path, 65536).decode("utf-8-sig"))
        return isinstance(data, dict) and data.get("enabled") is True
    except (OSError, ValueError):
        return False


def _verify_posix_script_ownership(cand: Path) -> bool:
    """在 POSIX 下校验目标脚本及其父目录 st_uid in (euid, 0) 且 (st_mode & 0o022) == 0，封堵 uid==0 反向跳过校验导致的本地提权。"""
    if os.name == "nt":
        return True
    get_euid = getattr(os, "geteuid", None) or getattr(os, "getuid", None)
    if get_euid is None:
        return False
    euid = get_euid()
    allowed_uids = (euid, 0)
    try:
        st_file = core.win_fs_path(cand).lstat()
        st_parent = core.win_fs_path(cand.parent).lstat()
    except OSError:
        return False
    if not stat.S_ISREG(st_file.st_mode) or stat.S_ISLNK(st_file.st_mode):
        return False
    if not stat.S_ISDIR(st_parent.st_mode) or stat.S_ISLNK(st_parent.st_mode):
        return False
    for st in (st_file, st_parent):
        if st.st_uid not in allowed_uids:
            return False
        if (st.st_mode & 0o022) != 0:
            return False
    return True


def _find_history_cli() -> Path | None:
    home = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex")).expanduser()
    claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude")).expanduser()
    dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh")).expanduser()
    candidates = [
        HOOKS_DIR.parent / "skills" / "cae-history" / "scripts" / "cae_history.py",
        codex_home / "skills" / "cae-history" / "scripts" / "cae_history.py",
        claude_home / "skills" / "cae-history" / "scripts" / "cae_history.py",
        home / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-history" / "scripts" / "cae_history.py",
        dsh_home / "skills" / "cae-history" / "scripts" / "cae_history.py",
        HOOKS_DIR.parent / "history" / "cae_history.py",
    ]
    for cand in candidates:
        clean_cand = core.strip_win_extended_drive(cand).expanduser().absolute()
        fs_cand = core.win_fs_path(clean_cand)
        if not (core.is_safe_local_path(clean_cand) and fs_cand.is_file()):
            continue
        if not _verify_posix_script_ownership(clean_cand):
            continue
        return clean_cand
    return None


_INJECTED_STOP_KEYS = (
    "terminalStepType", "terminal_step_type", "terminationReason", "stopReason", "stop_reason", "stepType",
)


def _has_direct_injected_stop(obj: dict[str, Any]) -> bool:
    for key in _INJECTED_STOP_KEYS:
        val = str(obj.get(key) or "").strip().upper()
        if not val:
            continue
        norm = val.removeprefix("CORTEX_STEP_TYPE_").removeprefix("EXECUTOR_TERMINATION_REASON_")
        if norm == "INJECTED_RESPONSE":
            return True
    return False


def _is_injected_response_stop(payload: dict[str, Any]) -> bool:
    """判定 Stop 事件是否由系统注入响应（terminalStepType == INJECTED_RESPONSE）产生。"""
    if _has_direct_injected_stop(payload):
        return True
    for nested_key in ("payload", "terminalStep", "stopInfo", "metadata"):
        nested = payload.get(nested_key)
        if isinstance(nested, dict) and _has_direct_injected_stop(nested):
            return True
    return False


def _spawn_detached_on_stop(cmd: list[str]) -> subprocess.Popen[Any] | None:
    """启动脱离控制台与作业对象的后台 on-stop 进程；Windows 遇 Job Object 拒绝 breakaway (winerror 5) 时自动回退。"""
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        primary_flags = _WIN_CREATE_BREAKAWAY_FROM_JOB | _WIN_CREATE_NEW_PROCESS_GROUP | _WIN_DETACHED_PROCESS
        fallback_flags = _WIN_CREATE_NEW_PROCESS_GROUP | _WIN_DETACHED_PROCESS
        try:
            return subprocess.Popen(cmd, creationflags=primary_flags, **popen_kwargs)
        except OSError as exc:
            if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) == 5 or exc.errno == errno.EACCES:
                try:
                    return subprocess.Popen(cmd, creationflags=fallback_flags, **popen_kwargs)
                except (OSError, ValueError, subprocess.SubprocessError):
                    return None
            return None
        except (ValueError, subprocess.SubprocessError):
            return None
    try:
        return subprocess.Popen(cmd, start_new_session=True, **popen_kwargs)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _resolve_on_stop_lock_dir(state_dir: Path | None) -> Path:
    if state_dir is not None:
        return state_dir / "on_stop"
    hist_override = os.environ.get("UGUARD_HISTORY_STATE_DIR", "").strip()
    if hist_override and core.is_safe_path_string(hist_override):
        return Path(hist_override).expanduser() / "on_stop"
    data_root = os.environ.get("ANTIGRAVITY_PLUGIN_DATA") or os.environ.get("PLUGIN_DATA")
    if data_root and core.is_safe_path_string(data_root):
        return Path(data_root).expanduser() / "state" / "on_stop"
    return Path(tempfile.gettempdir()) / "cae-uguard-onstop"


def _trigger_history_stop(
    client: str,
    payload: dict[str, Any],
    *,
    state_dir: Path | None = None,
) -> bool:
    """以非阻塞单实例脱离作业子进程异步触发 cae_history.py on-stop，仅跳过子代理与 INJECTED_RESPONSE。"""
    if (
        _in_peer_subagent()
        or transcript.is_subagent_payload(payload)
        or _is_injected_response_stop(payload)
        or not _history_config_enabled()
    ):
        return False
    cli = _find_history_cli()
    if cli is None:
        return False

    plugin_root = HOOKS_DIR.parent if client == "antigravity" else None
    ws_cwd = transcript.resolve_workspace_cwd(payload, plugin_root=plugin_root)
    tp_explicit = str(payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript") or "").strip()
    if tp_explicit:
        tp = tp_explicit
    else:
        discovered_tp = transcript.resolve_payload_transcript_path(payload, client=client, workspace=ws_cwd)
        tp = str(discovered_tp) if discovered_tp is not None else ""

    if ws_cwd is not None:
        cwd_str = str(ws_cwd)
    else:
        if not tp:
            return False
        cwd_str = ""

    sid = transcript._declared_session(payload) or ""
    try:
        cmd = core.build_on_stop_argv(
            sys.executable,
            cli,
            client=client,
            session_id=sid,
            cwd=cwd_str,
            transcript_path=tp,
        )
    except ValueError:
        return False

    skey = transcript.safe_session_key(sid, tp)
    if os.name == "nt" and skey != skey.lower():
        skey = "~" + hashlib.sha256(skey.encode()).hexdigest()
    lock_dir = _resolve_on_stop_lock_dir(state_dir)
    lock_path = lock_dir / f".{client}_{skey}.lock"
    meta_path = lock_dir / f"{client}_{skey}.json"
    burst_digest = hashlib.sha256(
        json.dumps(
            [
                client,
                sid,
                cwd_str,
                tp,
                payload.get("executionNum", payload.get("stepCount")),
                payload.get("terminationReason", payload.get("stopReason")),
                payload.get("fullyIdle"),
                payload.get("continuationActive"),
                payload.get("terminalStepType") if "terminationReason" not in payload else None,
                transcript.extract_assistant_output(payload, client=client)[:256] if "executionNum" not in payload else "",
            ],
            ensure_ascii=False,
            default=str,
        ).encode("utf-8", errors="replace")
    ).hexdigest()

    try:
        with core.advisory_file_lock(lock_path, timeout_sec=0.0, dir_mode=0o700):
            now = time.time()
            clean_meta = core.strip_win_extended_drive(meta_path).expanduser().absolute()
            if core.is_safe_local_path(clean_meta) and core.win_fs_path(clean_meta).is_file():
                with contextlib.suppress(OSError, ValueError, RecursionError):
                    prev = json.loads(core.read_bounded_bytes(clean_meta, 4096).decode("utf-8-sig"))
                    if isinstance(prev, dict) and type(prev.get("wall")) in (int, float):
                        prev_pid = prev.get("pid")
                        prev_wall = prev["wall"]
                        if (
                            type(prev_pid) is int
                            and prev_pid > 0
                            and now - _ON_STOP_ALIVE_GUARD_SEC < prev_wall <= now
                            and recovery._is_pid_alive(prev_pid)
                        ):
                            return False
                        if (
                            prev.get("digest") == burst_digest
                            and now - _ON_STOP_DUPLICATE_THROTTLE_SEC < prev_wall <= now
                        ):
                            return False

            proc = _spawn_detached_on_stop(cmd)
            if proc is None:
                return False
            proc_pid = getattr(proc, "pid", None)
            record = {
                "pid": proc_pid if type(proc_pid) is int else 0,
                "wall": now,
                "digest": burst_digest,
            }
            with contextlib.suppress(OSError, ValueError):
                core.atomic_write_json(clean_meta, record, reject_hardlink=True, dir_mode=0o700)
            return True
    except (TimeoutError, OSError, ValueError):
        return False


def _emit_json(response: dict[str, Any] | None = None) -> None:
    """统一向标准输出写出合法单行 JSON（无注入或空响应恒输出 {}\\n，严禁输出 0 字节空串）。"""
    payload = response if isinstance(response, dict) else {}
    with contextlib.suppress(OSError):
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def _stop_prefix(raw: bytes) -> dict[str, Any]:
    """只接纳截断前完整的顶层字段。输出正文、嵌套字段和残缺字符串不能提供归档标识。"""
    text = raw.decode("utf-8-sig", errors="surrogateescape").lstrip()
    if not text.startswith("{"):
        return {}
    keep = {
        *transcript._SESSION_FIELDS, "trajectoryId", "workspacePaths", "workspace_paths",
        "workspaceRoots", "workspace_roots", "cwd", "projectDir", "workspace",
        "transcriptPath", "transcript_path", "transcript", "artifactDirectoryPath", "artifact_directory_path",
        "executionNum", "terminationReason", "fullyIdle", "continuationActive", "stepCount",
        "stopReason", "stop_reason", "terminalStepType", "terminal_step_type", "stepType",
        "agent_id", "agentId", "rootConversationId", "parentConversationId", "workflowId", "swarmId",
        "isSidechain", "source",
    }
    decoder = json.JSONDecoder()
    result: dict[str, Any] = {}
    pos = json.decoder.WHITESPACE.match(text, 1).end()
    closed = False
    if pos < len(text) and text[pos] == "}":
        closed = not text[pos + 1:].strip()
        pos = len(text)
    while pos < len(text):
        try:
            key, pos = decoder.raw_decode(text, json.decoder.WHITESPACE.match(text, pos).end())
            pos = json.decoder.WHITESPACE.match(text, pos).end()
            if not isinstance(key, str) or text[pos:pos + 1] != ":" or key in result:
                return {}
            pos = json.decoder.WHITESPACE.match(text, pos + 1).end()
            value, pos = decoder.raw_decode(text, pos)
            pos = json.decoder.WHITESPACE.match(text, pos).end()
        except (ValueError, RecursionError):
            return {}
        if text[pos:pos + 1] not in (",", "}"):
            return {}
        if key in keep:
            result[key] = value
        elif key in ("payload", "terminalStep", "stopInfo", "metadata") and isinstance(value, dict):
            if _has_direct_injected_stop(value):
                return {}
        if text[pos] == "}":
            closed = not text[pos + 1:].strip()
            break
        pos += 1
    if not closed or not transcript.valid_session_id(transcript._declared_session(result)):
        return {}
    return result


def _read_stdin_payload(*, stop: bool = False) -> dict[str, Any]:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    raw = sys.stdin.buffer.read(_MAX_HOOK_STDIN_BYTES + 1)
    if len(raw) > _MAX_HOOK_STDIN_BYTES:
        if stop:
            rem_cap = _MAX_STOP_STDIN_BYTES - len(raw)
            extra = sys.stdin.buffer.read(rem_cap + 1) if rem_cap >= 0 else b"x"
            if len(raw) + len(extra) <= _MAX_STOP_STDIN_BYTES:
                prefix = _stop_prefix(raw + extra)
                if prefix:
                    return prefix
        raise ValueError("钩子标准输入超出 4 MiB 上限")
    if not raw.strip():
        return {}
    obj = json.loads(raw.decode("utf-8-sig", errors="replace"))
    return obj if isinstance(obj, dict) else {}


def dispatch(client: str, event: str, payload: dict[str, Any], state_dir: Path) -> dict[str, Any]:
    if event == "PostCompact":
        return {}
    if _in_peer_subagent() or transcript.is_subagent_payload(payload) or transcript._declared_session(payload) is None:
        return {}
    plugin_root = HOOKS_DIR.parent if client == "antigravity" else None
    if event == "SessionStart":
        return recovery.handle_session_start(
            payload,
            client=client,
            state_dir=state_dir,
            hook_event="SessionStart",
            plugin_root=plugin_root,
        )
    if event == "SessionRestoreAfterCompaction":
        return recovery.handle_session_start(
            payload,
            client=client,
            state_dir=state_dir,
            hook_event="SessionRestoreAfterCompaction",
            force_recovery=True,
            plugin_root=plugin_root,
        )
    if event in ("UserPromptSubmit", "PreInvocation"):
        return recovery.handle_prompt_submit(
            payload,
            client=client,
            state_dir=state_dir,
            plugin_root=plugin_root,
        )
    if event == "PostToolUse":
        return recovery.handle_post_tool_use(payload, client=client, state_dir=state_dir)
    if event == "Stop":
        _trigger_history_stop(client, payload, state_dir=state_dir)
        return {}
    return {}


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    parser = argparse.ArgumentParser(description="user-guard 非阻塞会话恢复与归档钩子", exit_on_error=False)
    parser.add_argument("--client", default="antigravity", choices=("antigravity", "codex", "claude"))
    parser.add_argument("--event", required=True)
    parser.add_argument("--state-dir", default="")

    try:
        args, _unknown = parser.parse_known_args(raw_argv)
        if _in_peer_subagent():
            _emit_json({})
            return 0
        payload = _read_stdin_payload(stop=args.event == "Stop")
        state_dir = _default_state_dir(args.client, args.state_dir)
        response = dispatch(args.client, args.event, payload, state_dir)
        _emit_json(response)
    except (Exception, SystemExit):
        _emit_json({})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

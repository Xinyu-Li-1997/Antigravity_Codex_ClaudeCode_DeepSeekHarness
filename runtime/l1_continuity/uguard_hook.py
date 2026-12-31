#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Antigravity、Codex 与 Claude Code 共用的生命周期钩子入口（连续性恢复、Antigravity 悬空冒号单次补发与分离式历史归档，无 PreToolUse）。"""

from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import json
import os
import re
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
# on-stop 后台子进程采用 30 秒存活进程互斥与 2 秒同摘要重复启动抑制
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


def _resolve_history_state_dir() -> Path | None:
    """按 history_store.state_path 相同优先级（UGUARD_HISTORY_STATE_DIR > CAE_HISTORY_HOME > 平台默认）解析历史状态目录。"""
    raw_cand: str | Path | None = None
    for env_key in ("UGUARD_HISTORY_STATE_DIR", "CAE_HISTORY_HOME"):
        override = os.environ.get(env_key, "")
        if override.strip():
            raw_cand = override.strip()
            break
    if raw_cand is None:
        if os.name == "nt":
            local_app = os.environ.get("LOCALAPPDATA", "").strip()
            base_root = Path(local_app) if local_app else (Path.home() / "AppData/Local")
        else:
            base_root = Path.home() / ".local/state"
        raw_cand = base_root / "cae-harness/history"
    if not core.is_safe_path_string(raw_cand):
        return None
    try:
        clean = core.strip_win_extended_drive(Path(raw_cand))
        if ".." in clean.parts or not core.is_safe_path_string(clean):
            return None
        resolved = Path(os.path.normpath(clean.expanduser().absolute()))
    except (OSError, RuntimeError, ValueError):
        return None
    return resolved if core.is_safe_local_path(resolved) else None


def _history_config_enabled() -> bool:
    base = _resolve_history_state_dir()
    if base is None:
        return False
    cfg_path = base / "config.json"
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
    "terminalStepType", "terminal_step_type", "terminationReason", "termination_reason",
    "stopReason", "stop_reason", "stepType",
)
_AGY_DANGLING_COLON_REASON = (
    "上一轮回复以悬空冒号结尾且未发起工具调用；"
    "若拟调用 ask_question 或其他工具，请零前置正文立即调用，否则请补全正文收尾。"
)
_PENDING_ACTION_REASON = (
    "本轮转录中没有工具调用或返回记录。请实际启动所述定时器或后台任务，"
    "核实执行结果，无法启动时请更正承诺并说明当前进展。"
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
        if isinstance(nested, dict):
            if _has_direct_injected_stop(nested):
                return True
            for sub_key in ("terminalStep", "stopInfo", "metadata"):
                sub = nested.get(sub_key)
                if isinstance(sub, dict) and _has_direct_injected_stop(sub):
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
    hist_dir = _resolve_history_state_dir()
    if hist_dir is not None:
        return hist_dir / "on_stop"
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
    """核查子代理与转录、隐藏标记、INJECTED_RESPONSE、历史配置、归档脚本与会话标识等前置条件后，以非阻塞 30 秒存活进程互斥与 2 秒同摘要重复启动抑制脱离作业子进程异步触发 cae_history.py on-stop。"""
    plugin_root = HOOKS_DIR.parent if client == "antigravity" else None
    sub_st: dict[str, Any] = {}
    sub_tp: list[tuple[Path, os.stat_result]] = []
    ws_cwd = transcript.resolve_workspace_cwd(payload, plugin_root=plugin_root, _status=sub_st)
    hist_state_dir = _resolve_history_state_dir()
    if (
        _in_peer_subagent()
        or sub_st.get("read_failed")
        or transcript.is_subagent_payload(
            payload, client=client, workspace=ws_cwd, _status=sub_st, _resolved_tp=sub_tp
        )
        or sub_st.get("read_failed")
        or any(transcript._hidden_or_delegated(obj) for obj in transcript._session_records(payload))
        or _is_injected_response_stop(payload)
        or hist_state_dir is None
        or not _history_config_enabled()
    ):
        return False
    cli = _find_history_cli()
    if cli is None:
        return False

    tp_explicit = transcript._explicit_transcript_str(payload)
    tp = tp_explicit or (str(sub_tp[0][0]) if sub_tp else "")

    if ws_cwd is not None:
        cwd_str = str(ws_cwd)
    else:
        if not tp:
            return False
        cwd_str = ""

    sid = transcript._declared_session(payload)
    if sid is None or (not sid and not tp):
        return False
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
    hist_dir_s = str(hist_state_dir)
    if "\x00" in hist_dir_s:
        return False
    cmd.extend(("--state-dir", hist_dir_s))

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


_STOP_JSON_TOOL_CONTAINERS = frozenset({
    "askQuestion", "toolCall", "toolOutput", "tool_output",
    "toolResult", "tool_result", "tool_response", "toolResponse", "output", "result",
})
_STOP_NESTED_CONTAINERS = _STOP_JSON_TOOL_CONTAINERS | {
    "payload", "terminalStep", "stopInfo", "stop_info", "metadata", "message", "userInput", "plannerResponse",
    "internal_chat_message_metadata_passthrough", "toolCalls", "tool_calls",
}
_STOP_NESTED_SCALARS = frozenset({
    *transcript._SESSION_FIELDS, "id", "trajectoryId", *_INJECTED_STOP_KEYS, "termination_reason",
    "continuationActive", "stop_hook_active", "turn_id", "executionNum", "stepCount", "error", "isError", "is_error",
    "agent_id", "agentId", "parentConversationId", "workflowId", "swarmId", "isSidechain", "is_sidechain",
    "isMeta", "is_meta", "isCompactSummary", "is_compact_summary", "hidden", "isHidden", "is_hidden",
    "source", "visible", "visibility", "channel", "thought",
})


def _prune_stop_nested(val: Any, depth: int = 0, *, allow_json_str: bool = False) -> Any:
    if depth > 6:
        return {}
    if (
        allow_json_str
        and isinstance(val, str)
        and depth <= 3
        and len(val) <= core.CODEX_META_MAX_LINE_BYTES
        and val.lstrip().startswith(("{", "["))
    ):
        with contextlib.suppress(ValueError, RecursionError):
            val = json.loads(val)
    if isinstance(val, dict):
        pruned: dict[str, Any] = {}
        for k, v in val.items():
            if k in _STOP_NESTED_SCALARS:
                pruned[k] = v
            elif k in _STOP_NESTED_CONTAINERS:
                sub = _prune_stop_nested(v, depth + 1, allow_json_str=(k in _STOP_JSON_TOOL_CONTAINERS))
                if isinstance(sub, (dict, list)) and sub:
                    pruned[k] = sub
        return pruned
    if isinstance(val, list):
        items: list[dict[str, Any]] = []
        for x in val:
            if not isinstance(x, (dict, list)):
                continue
            sub = _prune_stop_nested(x, depth + 1)
            if isinstance(sub, dict) and sub:
                items.append(sub)
            elif isinstance(sub, list):
                items.extend(d for d in sub if isinstance(d, dict) and d)
        return items
    return {}


def _stop_prefix(raw: bytes) -> dict[str, Any]:
    """扫描超 4 MiB Stop 完整顶层与嵌套会话元数据，拦截跨会话标识冲突与超长尾部 INJECTED_RESPONSE。"""
    text = raw.decode("utf-8-sig", errors="surrogateescape").lstrip()
    if not text.startswith("{"):
        return {}
    keep = {
        *transcript._SESSION_FIELDS, "trajectoryId", "type", "workspacePaths", "workspace_paths",
        "workspaceRoots", "workspace_roots", "cwd", "projectDir", "workspace",
        "transcriptPath", "transcript_path", "transcript", "artifactDirectoryPath", "artifact_directory_path",
        "executionNum", "terminationReason", "termination_reason", "fullyIdle", "continuationActive", "stepCount",
        "stopReason", "stop_reason", "stop_hook_active", "turn_id", "terminalStepType", "terminal_step_type", "stepType",
        "error", "isError", "is_error",
        "agent_id", "agentId", "rootConversationId", "parentConversationId", "workflowId", "swarmId",
        "isSidechain", "is_sidechain", "source", "hidden", "isHidden", "is_hidden",
        "isMeta", "is_meta", "isCompactSummary", "is_compact_summary",
        "visible", "visibility", "channel", "thought",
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
        elif key in ("finalModelOutput", "last_assistant_message"):
            if isinstance(value, str):
                result[key] = value[:256]
            elif isinstance(value, list) and (txt := transcript._blocks_to_text(value).strip()):
                result[key] = txt[:256]
        elif key in _STOP_NESTED_CONTAINERS:
            sub = _prune_stop_nested(value, allow_json_str=(key in _STOP_JSON_TOOL_CONTAINERS))
            if isinstance(sub, (dict, list)) and sub:
                result[key] = sub
        if text[pos] == "}":
            closed = not text[pos + 1:].strip()
            break
        pos += 1
    return result if closed else {}


def _read_stdin_payload(*, stop: bool = False) -> dict[str, Any]:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    raw = sys.stdin.buffer.read(_MAX_HOOK_STDIN_BYTES + 1)
    if len(raw) > _MAX_HOOK_STDIN_BYTES:
        if stop:
            rem_cap = _MAX_STOP_STDIN_BYTES - len(raw)
            extra = sys.stdin.buffer.read(rem_cap + 1) if rem_cap >= 0 else b"x"
            if len(raw) + len(extra) > _MAX_STOP_STDIN_BYTES:
                raise ValueError("钩子标准输入超出 32 MiB 上限")
            prefix = _stop_prefix(raw + extra)
            if prefix:
                return prefix
            raise ValueError("Stop 钩子超 4 MiB 标准输入未检出有效元数据")
        raise ValueError("钩子标准输入超出 4 MiB 上限")
    if not raw.strip():
        return {}
    obj = json.loads(raw.decode("utf-8-sig", errors="replace"))
    return obj if isinstance(obj, dict) else {}


def _is_active_flag(val: Any) -> bool:
    if val is None or val is False:
        return False
    if val is True:
        return True
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().casefold() not in ("", "false", "0", "no", "off")
    return bool(val)


def _has_error_field(key: str, val: Any) -> bool:
    if val is None or val is False:
        return False
    if val is True:
        return True
    if key in ("isError", "is_error"):
        return _is_active_flag(val)
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (dict, list, tuple, set, frozenset)):
        return bool(val)
    if isinstance(val, (int, float)):
        return val != 0
    return True


def _is_explicit_no_tool_call_stop(payload: dict[str, Any]) -> bool:
    found = False
    trusted: list[dict[str, Any]] = [payload]
    for k in ("stopInfo", "terminalStep", "payload"):
        sub = payload.get(k)
        if isinstance(sub, dict):
            trusted.append(sub)
            for sk in ("stopInfo", "terminalStep"):
                ssub = sub.get(sk)
                if isinstance(ssub, dict):
                    trusted.append(ssub)
    for obj in trusted:
        for key in ("terminationReason", "termination_reason"):
            if key not in obj or obj[key] is None:
                continue
            raw = obj[key]
            if not isinstance(raw, str):
                return False
            s = raw.strip()
            if not s:
                continue
            if s.upper().removeprefix("EXECUTOR_TERMINATION_REASON_") != "NO_TOOL_CALL":
                return False
            found = True
    return found


def _has_stop_continuation_or_error(node: Any, depth: int = 0, *, check_reason: bool = True) -> bool:
    if depth > 6:
        return False
    if isinstance(node, dict):
        if _is_active_flag(node.get("continuationActive")) or _is_active_flag(node.get("stop_hook_active")):
            return True
        for key in ("stop_reason", "stopReason") if check_reason else ():
            reason = str(node.get(key) or "").strip().casefold()
            if reason in transcript._INTERRUPTED_STATUSES or re.search(
                r"error|interrupt|abort|cancel|fail|timed?[_ -]?out|exception|context_window_exceeded|"
                r"max_output_tokens|tool_call|content_filter|refusal", reason
            ):
                return True
        for ek in ("error", "isError", "is_error"):
            if ek in node and _has_error_field(ek, node[ek]):
                return True
        for k, v in node.items():
            if k == "userInput":
                continue
            if k in _STOP_NESTED_CONTAINERS and _has_stop_continuation_or_error(v, depth + 1, check_reason=check_reason):
                return True
    elif isinstance(node, list):
        return any(_has_stop_continuation_or_error(x, depth + 1, check_reason=check_reason) for x in node)
    return False


def _strip_reply_containers(line: str, prefixes: list[tuple[int, int]], in_fence: bool, next_id: list[int]) -> str:
    """(0, 0) 表示引用层，(编号, 宽度) 表示列表项续行所需列数。围栏正文只剥离已有容器。"""
    line = line.expandtabs(4)
    for i, (item_id, width) in enumerate(prefixes):
        if width and not line.strip():
            if any(k == 0 for k, _ in prefixes[i + 1 :]):
                del prefixes[i + 1 :]
            return ""
        if width and line.startswith(" " * width):
            line = line[width:]
        elif not item_id and (quote := re.match(r"^ {0,3}> ?", line)):
            line = line[quote.end():]
        else:
            del prefixes[i:]
            in_fence = False
            break
    if not in_fence:
        depth = sum(1 for k, _ in prefixes if k == 0)
        while True:
            if depth < 16 and (quote := re.match(r"^ {0,3}> ?", line)):
                depth += 1
                prefixes.append((0, 0))
                line = line[quote.end():]
            elif (item := re.match(r"^ {0,3}(?:[-+*]|[0-9]{1,9}[.)])(?:([ \t]*)$| {1,4}(?! )| )", line)) and (
                item.group(1) is None or not re.fullmatch(r" {0,3}(?:[-*_][ \t]*){3,}", line)
            ):
                next_id[0] += 1
                marker_w = item.start(1) + 1 if item.group(1) is not None else item.end()
                prefixes.append((next_id[0], marker_w))
                line = "" if item.group(1) is not None else line[item.end():]
            else:
                break
    return line


def _reply_outside_code(text: str, *, prose_only: bool) -> str:
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    out_lines: list[str] = []
    prefixes: list[tuple[int, int]] = []
    next_id = [0]
    fence_ch = ""
    fence_len = 0
    for raw in norm.split("\n"):
        active = tuple(prefixes)
        line = _strip_reply_containers(raw, prefixes, bool(fence_ch), next_id)
        if fence_ch and tuple(prefixes) != active:
            fence_ch = ""
        lead = len(line) - len(line.lstrip(" "))
        stripped = line[lead:]
        can_fence = lead <= 3 and not stripped.startswith("\t")
        if not fence_ch:
            if can_fence and stripped.startswith(("```", "~~~")):
                ch = stripped[0]
                run_len = len(stripped) - len(stripped.lstrip(ch))
                info = stripped[run_len:]
                if ch == "~" or "`" not in info:
                    fence_ch = ch
                    fence_len = run_len
                    out_lines.append("" if prose_only else "\n[CODE_BLOCK]\n")
                    continue
            if not prose_only:
                out_lines.append(raw)
            elif all(k != 0 for k, _ in prefixes) and not stripped.startswith(">"):
                out_lines.append(line)
        elif can_fence and stripped.startswith(fence_ch * fence_len):
            run_len = len(stripped) - len(stripped.lstrip(fence_ch))
            if run_len >= fence_len and not stripped[run_len:].strip():
                fence_ch = ""
                fence_len = 0
    joined = "\n".join(out_lines)
    masked_parts: list[str] = []
    i = 0
    n = len(joined)
    while i < n:
        if joined[i] == "`":
            j = i
            while j < n and joined[j] == "`":
                j += 1
            tick_len = j - i
            close_pos = -1
            p = j
            while p < n:
                if joined[p] == "\n":
                    r = p + 1
                    while r < n and joined[r] in " \t":
                        r += 1
                    if r < n and joined[r] == "\n":
                        break
                    p += 1
                elif joined[p] == "`":
                    q = p
                    while q < n and joined[q] == "`":
                        q += 1
                    if q - p == tick_len:
                        close_pos = q
                        break
                    p = q
                else:
                    p += 1
            if close_pos >= 0:
                masked_parts.append(" " if prose_only else "[CODE]")
                i = close_pos
            else:
                masked_parts.append(joined[i:j])
                i = j
        else:
            masked_parts.append(joined[i])
            i += 1
    return "".join(masked_parts).rstrip()


def _ends_with_dangling_colon_outside_code(text: str) -> bool:
    """保留代码占位符，防止代码前的冒号被误认为句末冒号。"""
    return isinstance(text, str) and _reply_outside_code(text, prose_only=False).endswith((":", "："))


_SENTENCE_EXCLUSION = re.compile(
    r"若|如果|假如|当(?!前)|一旦|此前|之前|上次|刚才|曾|已收齐|已完成全部|已全部完成|已取消|"
    r"示例|例如|比如|举例|假设|规则|请勿|请确认|请在|是否|建议|可能|"
    r"\b(?:if|unless|previously|earlier|example|suppose|already completed)\b", re.I
)
_CLAIM_EXCLUSION = re.compile(
    r"严禁|禁止|切勿|不要|不得|不必|不会|不能|不是|并未|无需|无须|不再|不用|已等到|"
    r"未(?:设定|设置|启动|安排|开启|启用|创建|挂起|设好|设了|派发|派出|分派|发起|提交|调度|拉起|委派|派遣|使用|用|发)|"
    r"没有|无法|别再|\b(?:never|not|no|without)\b|n['’]t\b", re.I
)
_TIMER_CLAIM = re.compile(
    r"(?:已|正在|现在|我会|将|马上)[^不未勿没别无，,。！？!?；;\n]{0,12}"
    r"(?:设定|设置|启动|安排|开启|启用|创建|挂起|设好|设了)[^不未勿没别无，,。！？!?；;\n]{0,32}[定计]时器|"
    r"[定计]时器[^不未勿没别无，,。！？!?；;\n]{0,8}(?:已(?:经)?|即将)(?:设定|设置|设好|启动|安排|开启|创建|就绪)|"
    r"(?:^|[，,]|将|我会|我在|预计在|再过|等待|定于|计划在)\s*(?:[在于]\s*)?"
    r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十百半]+)\s*(?:秒钟?|分钟?|小时)后"
    r"(?:我|会|将|再|自动|继续|重新|进行|定时|回来|再次|[，,\s]){0,12}(?:轮询|检查|跟进|查询|查看|复查)|"
    r"\b(?:i(?:['’]ve| have| will|['’]ll)?|we(?:['’]ve| have| will|['’]ll)?)\s+"
    r"(?:(?:set|started|start|scheduled|schedule)\b(?:(?![,;.\n]|\b(?:not|no|never|without)\b).){0,28}\btimer\b|"
    r"(?:poll|check|follow up)\b(?:(?![,;.\n]|\b(?:not|no|never|without)\b).){0,24}\bin \d+\s*(?:seconds?|minutes?)\b)", re.I
)
_TASK_CLAIM = re.compile(
    r"(?:已(?:经)?|刚刚|我刚)[^不未勿没别无，,。！？!?；;\n]{0,12}(?:派发|派出|分派|发起|启动|提交|安排|调度|拉起|创建|开启|委派|派遣)[^不未勿没别无，,。！？!?；;\n]{0,36}"
    r"(?:子代理|子智能体|后台任务|后台进程|后台作业|子任务|sub[- ]?agents?)|"
    r"(?:子代理|后台任务|后台进程|后台作业|子任务)[^不未勿没别无，,。！？!?；;\n]{0,10}已(?:经)?(?:派发|启动|派出|提交|运行|发出)|"
    r"\b(?:launched|dispatched|started|spawned|submitted)\b(?:(?![,;.\n]|\b(?:not|no|never|without)\b).){0,36}\b(?:sub[- ]?agents?|background (?:tasks?|jobs?))\b", re.I
)
_WAIT_CLAIM = re.compile(
    r"(?:等待|等候|等着|等其|待其|(?<!已)(?:待|等)(?![到齐完]))[^不未勿没别无，,。！？!?；;\n]{0,32}(?:回执|唤醒|返回|回复|回报|回传|回调|结果)|"
    r"\b(?:await|wait)(?:ing)?\b(?:(?![,;.\n]|\b(?:not|no|never|without)\b).){0,40}\b(?:receipts?|wake[- ]?up|return|results?|replies|responses?)\b", re.I
)
_NEGATED_WAIT = re.compile(
    r"(?:不再|不用|不必|无需|无须|切勿|不要|不得|不会|并未|没有|未|不|别)[^，,]{0,6}(?:等待|等候|等着|等其|待其|待|等)|"
    r"\b(?:no longer|not|never|without)\b[^,]{0,12}\b(?:await|wait)", re.I
)


def _has_unbacked_pending_action_claim(text: str) -> bool:
    if not isinstance(text, str) or not text or "VERDICT:" in text.upper():
        return False
    prose = _reply_outside_code(text, prose_only=True)
    if not prose or prose.endswith(("?", "？")):
        return False
    tail = re.split(r"\n[ \t]*\n", prose)[-1][-360:]
    launched = False
    for clause in re.split(r"[。！？!?；;\n]|(?<!\d)\.|\.(?!\d)", tail):
        if _SENTENCE_EXCLUSION.search(clause):
            continue
        for sub in re.split(r"[，,]", clause):
            if _CLAIM_EXCLUSION.search(sub):
                continue
            if _TIMER_CLAIM.search(sub):
                return True
            launched = launched or bool(_TASK_CLAIM.search(sub))
            if launched and not _NEGATED_WAIT.search(sub) and _WAIT_CLAIM.search(sub):
                return True
    return False


def _extract_clean_model_reply_text(row: dict[str, Any]) -> str | None:
    kind = str(row.get("type") or "").strip().casefold()
    pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
    if kind in ("cortex_step_type_planner_response", "planner_response", "model_response") or isinstance(row.get("plannerResponse"), dict):
        pr = row["plannerResponse"] if isinstance(row.get("plannerResponse"), dict) else row
        if transcript._has_tool_calls_field(pr) or transcript._has_tool_calls_field(row) or isinstance(row.get("toolCall"), dict) or isinstance(pr.get("toolCall"), dict):
            return None
        c_pr = pr.get("content")
        if isinstance(c_pr, list) and any(isinstance(b, dict) and str(b.get("type") or "").lower() in ("tool_use", "server_tool_use") for b in c_pr):
            return None
        for k in ("response", "text"):
            if isinstance(pr.get(k), str) and pr[k].strip():
                return pr[k]
        txt = transcript._blocks_to_text(c_pr)
        return txt if txt.strip() else None
    if kind == "event_msg" and pay is not None:
        if str(pay.get("type") or "").lower() == "agent_message" and isinstance(pay.get("message"), str) and pay["message"].strip():
            if transcript._has_tool_calls_field(pay) or transcript._has_tool_calls_field(row):
                return None
            return pay["message"]
        return None
    if kind == "response_item" and pay is not None:
        if str(pay.get("type") or "").lower() == "message" and str(pay.get("role") or "").lower() in ("assistant", "model"):
            c_ri = pay.get("content")
            if transcript._has_tool_calls_field(pay) or transcript._has_tool_calls_field(row):
                return None
            if isinstance(c_ri, list) and any(isinstance(b, dict) and str(b.get("type") or "").lower() in ("tool_use", "server_tool_use") for b in c_ri):
                return None
            txt = transcript._blocks_to_text(c_ri)
            return txt if txt.strip() else None
        return None
    if kind in ("generic", "cortex_step_type_generic", "tool_call", "cortex_step_type_tool_call"):
        return None
    msg = row["message"] if isinstance(row.get("message"), dict) else row
    if str(msg.get("role") or kind).strip().lower() not in ("assistant", "model"):
        return None
    if transcript._has_tool_calls_field(msg) or transcript._has_tool_calls_field(row):
        return None
    content = msg.get("content")
    if isinstance(content, list) and any(isinstance(b, dict) and str(b.get("type") or "").lower() in ("tool_use", "server_tool_use") for b in content):
        return None
    for k in ("response", "text"):
        if isinstance(msg.get(k), str) and msg[k].strip():
            return msg[k]
    txt = transcript._blocks_to_text(content)
    return txt if txt.strip() else None


def _read_transcript_tail_lines(target: Path, sessions: frozenset[str]) -> list[tuple[int, int, bytes, bool]] | None:
    try:
        if transcript._is_zstd_transcript(target):
            first_box: list[bytes] = []
            lines = list(transcript._iter_zstd_lf_lines(target, tail_bytes=262144, _first_line_out=first_box))
            if first_box and transcript._reject_first_assistant_scan_line(first_box[0], sessions):
                return None
            return lines
        fs_target = core.win_fs_path(target)
        st_l = fs_target.lstat()
        if transcript._is_unsafe_link_or_reparse_stat(st_l) or not stat.S_ISREG(st_l.st_mode):
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with transcript._open_binary(fs_target, flags) as fp:
            opened = os.fstat(fp.fileno())
            if not os.path.samestat(st_l, opened) or not stat.S_ISREG(opened.st_mode):
                return None
            while (head_ln := fp.readline(core.CODEX_META_HEAD_BYTES + 1)):
                if len(head_ln) > core.CODEX_META_HEAD_BYTES and not head_ln.endswith(b"\n"):
                    return None
                if head_ln.strip():
                    if transcript._reject_first_assistant_scan_line(head_ln, sessions):
                        return None
                    break
            start = max(0, opened.st_size - 262144)
            if start > 0:
                fp.seek(start - 1)
                fp.readline()
            else:
                fp.seek(0)
            return list(core.iter_jsonl_lf_lines(fp, start_offset=fp.tell()))
    except (OSError, ValueError, EOFError, transcript.zstd.ZstdError):
        return None


def _maybe_guard_stop(
    client: str,
    payload: dict[str, Any],
    *,
    state_dir: Path,
) -> dict[str, Any]:
    """拦截本轮没有工具记录的挂起承诺。悬空冒号补发仅适用于 Antigravity。"""
    agy = client == "antigravity"
    if client not in ("antigravity", "codex", "claude") or _in_peer_subagent():
        return {}
    if _has_stop_continuation_or_error(payload, check_reason=not agy) or (agy and not _is_explicit_no_tool_call_stop(payload)):
        return {}
    plugin_root = HOOKS_DIR.parent if agy else None
    sub_st: dict[str, Any] = {}
    ws_cwd = transcript.resolve_workspace_cwd(payload, plugin_root=plugin_root, _status=sub_st)
    sid = transcript._declared_session(payload)
    if (
        sid is None
        or sub_st.get("read_failed")
        or transcript.is_subagent_payload(payload, client=client, workspace=ws_cwd, _status=sub_st)
        or sub_st.get("read_failed")
        or any(transcript._hidden_or_delegated(obj) for obj in transcript._session_records(payload))
        or _is_injected_response_stop(payload)
    ):
        return {}

    tp_raw = transcript._explicit_transcript_str(payload)
    if not tp_raw:
        return {}
    tp_st: dict[str, Any] = {}
    resolved = transcript.resolve_transcript_target(Path(tp_raw), _status=tp_st)
    if resolved is None or tp_st.get("read_failed"):
        return {}
    target = resolved
    if agy and resolved.name.lower() in ("transcript.jsonl", "transcript.jsonl.zst", "transcript.jsonl.zstd"):
        sib_st: dict[str, Any] = {}
        sib = transcript.resolve_transcript_target(resolved.parent / "transcript_full.jsonl", _status=sib_st)
        if sib_st.get("read_failed"):
            return {}
        if sib is not None:
            target = sib

    sessions = transcript._transcript_sessions(target, sid)
    tail_lines = _read_transcript_tail_lines(target, sessions)
    if not tail_lines:
        return {}

    prior_turn_id = "__init__"
    pending_user_turn_id = ""
    found_user_turn_start = dispatched_tool_since_user = False
    seen_users: dict[str, None] = {}
    last_valid: tuple[int, bytes, dict[str, Any]] | None = None
    last_assistant: tuple[int, bytes, dict[str, Any]] | None = None
    tail_bad = False
    for line_start, _line_end, raw_line, _complete in tail_lines:
        if not raw_line.strip():
            continue
        try:
            row = json.loads(raw_line.decode("utf-8", errors="replace"))
        except (ValueError, RecursionError):
            row = None
        if not isinstance(row, dict):
            tail_bad = True
            found_user_turn_start = False
            last_valid = None
            continue
        tail_bad = False
        if not transcript._same_session(row, sessions):
            continue
        kind_norm = str(row.get("type") or "").strip().casefold().removeprefix("cortex_step_type_")
        tool_step = transcript._is_tool_response_row(row) or transcript._row_dispatches_tool(row) or kind_norm == "generic"
        has_tool = tool_step or any(
            transcript._has_tool_calls_field(obj)
            or str(obj.get("type") or "").casefold().endswith(("_call", "_call_output", "tool_use", "tool_result"))
            for obj in transcript._message_records(row)
        )
        if has_tool:
            dispatched_tool_since_user = True
        if transcript._is_auxiliary_row(row, include_host_steps=False):
            continue
        marker = hashlib.sha256(f"{line_start}:".encode() + raw_line.strip()).hexdigest()[:32]
        user_text = transcript._record_user_text(row, sessions)
        if user_text or transcript._is_reactive_wakeup_row(row):
            prior_turn_id = marker
            last_valid = (line_start, raw_line, row)
            if not has_tool and not (user_text and transcript._repeated_step(
                row, transcript._turn_digest(row, user_text), seen_users
            )):
                found_user_turn_start = True
                dispatched_tool_since_user = False
                pending_user_turn_id = transcript.user_turn_key(row) or marker
                last_assistant = None
            continue
        if transcript._is_auxiliary_row(row, include_host_steps=True):
            continue
        if tool_step:
            prior_turn_id = marker
        if any(transcript._row_interrupted(obj) or _has_error_field("isError", obj.get("isError"))
               for obj in transcript._message_records(row)):
            found_user_turn_start = False
        last_valid = (line_start, raw_line, row)
        if transcript._row_is_assistant_step(row):
            last_assistant = last_valid

    if tail_bad or last_valid is None:
        return {}
    pending = (
        found_user_turn_start and not dispatched_tool_since_user and last_assistant is not None
        and (not agy or not _has_stop_continuation_or_error(payload))
        and any(isinstance(payload.get(k), str) and payload[k].strip() == tp_raw for k in ("transcript_path", "transcriptPath"))
        and (target == resolved or _read_transcript_tail_lines(resolved, sessions) is not None)
    )
    if not agy and not pending:
        return {}
    last_start, last_raw, last_row = last_valid
    if (
        transcript._is_tool_response_row(last_row)
        or transcript._row_dispatches_tool(last_row)
        or transcript._record_user_text(last_row, sessions)
        or transcript._is_reactive_wakeup_row(last_row)
        or any(
            transcript._row_interrupted(obj) or _has_error_field("isError", obj.get("isError"))
            for obj in transcript._message_records(last_row)
        )
    ):
        return {}
    resp_text = _extract_clean_model_reply_text(last_row) if agy else None
    colon = bool(resp_text and _ends_with_dangling_colon_outside_code(resp_text))
    if not colon and not pending:
        return {}

    turn_txt, _has_thought, has_tool_call, interrupted = transcript.inspect_last_assistant_turn(
        target, sid, _path_verified=True
    )
    if has_tool_call or interrupted:
        return {}
    if colon:
        if not _ends_with_dangling_colon_outside_code(turn_txt):
            return {}
        pending = False
    elif last_assistant is not None:
        last_start, last_raw, last_row = last_assistant
        reply = _extract_clean_model_reply_text(last_row)
        # Codex 的事件和响应项可能重复记录同一条回复。
        if not reply or not turn_txt.strip().endswith(reply.strip()) or "VERDICT:" in turn_txt.upper():
            return {}
        if not _has_unbacked_pending_action_claim(reply):
            return {}

    pr_dict = last_row["plannerResponse"] if isinstance(last_row.get("plannerResponse"), dict) else {}
    row_step = last_row.get("step_index", last_row.get("stepIndex", pr_dict.get("step_index", pr_dict.get("stepIndex"))))
    exec_num = payload.get("executionNum", payload.get("stepCount"))
    line_sha = hashlib.sha256(last_raw.strip()).hexdigest()
    step_sig = hashlib.sha256(
        json.dumps([row_step, exec_num, last_start, line_sha], ensure_ascii=False, default=str).encode("utf-8", errors="replace")
    ).hexdigest()
    row_sig = hashlib.sha256(
        json.dumps([row_step, last_start, line_sha], ensure_ascii=False, default=str).encode("utf-8", errors="replace")
    ).hexdigest()

    skey = transcript.safe_session_key(sid, str(target))
    if os.name == "nt" and skey != skey.lower():
        skey = "~" + hashlib.sha256(skey.encode()).hexdigest()
    guard_dir = state_dir / "agy_colon_guard"
    lock_path = guard_dir / f".{skey}.lock"
    meta_path = guard_dir / f"{skey}.json"
    try:
        with core.advisory_file_lock(lock_path, timeout_sec=0.2, dir_mode=0o700):
            clean_meta = core.strip_win_extended_drive(meta_path).expanduser().absolute()
            if not core.is_safe_local_path(clean_meta):
                return {}
            prev: dict[str, Any] = {}
            if os.path.lexists(core.win_fs_path(clean_meta)):
                try:
                    prev = json.loads(core.read_bounded_bytes(clean_meta, 8192).decode("utf-8-sig"))
                except (OSError, ValueError, RecursionError):
                    return {}
                if not isinstance(prev, dict):
                    return {}
                if (
                    prev.get("prior_turn_id") == prior_turn_id
                    or (pending and prev.get("pending_user_turn_id") == pending_user_turn_id)
                    or prev.get("step_sig") == step_sig
                    or prev.get("row_sig") == row_sig
                ):
                    return {}
            record = {
                "session_id": sid,
                "step_index": row_step,
                "execution_num": exec_num,
                "line_offset": last_start,
                "last_line_sha256": line_sha,
                "step_sig": step_sig,
                "row_sig": row_sig,
                "prior_turn_id": prior_turn_id,
                "pending_user_turn_id": pending_user_turn_id if pending else prev.get("pending_user_turn_id"),
                "wall": time.time(),
            }
            core.atomic_write_json(clean_meta, record, reject_hardlink=True, dir_mode=0o700)
            if pending:
                return {"decision": "continue" if agy else "block", "reason": _PENDING_ACTION_REASON}
            return {"decision": "continue", "reason": _AGY_DANGLING_COLON_REASON}
    except (TimeoutError, OSError, ValueError):
        return {}


def dispatch(client: str, event: str, payload: dict[str, Any], state_dir: Path) -> dict[str, Any]:
    if event == "PostCompact":
        return {}
    plugin_root = HOOKS_DIR.parent if client == "antigravity" else None
    sub_st: dict[str, Any] = {}
    ws_cwd = transcript.resolve_workspace_cwd(payload, plugin_root=plugin_root, _status=sub_st)
    if (
        _in_peer_subagent()
        or sub_st.get("read_failed")
        or transcript.is_subagent_payload(payload, client=client, workspace=ws_cwd, _status=sub_st)
        or sub_st.get("read_failed")
        or transcript._declared_session(payload) is None
    ):
        return {}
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
        return recovery.handle_post_tool_use(payload, client=client, state_dir=state_dir, plugin_root=plugin_root)
    if event == "Stop":
        cont = _maybe_guard_stop(client, payload, state_dir=state_dir)
        if cont:
            return cont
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

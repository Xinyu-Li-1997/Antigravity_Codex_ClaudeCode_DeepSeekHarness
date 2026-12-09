# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
status_guard.py - PreToolUse 项目目录写边界、长会话收尾限制与重复读取日志拦截钩子 (user-guard)

主要职责：
1. 项目目录外文件改动拦截（对应全局规则 R4）：
   - 检查 write_file / edit_file 及跨端文件编辑工具对当前项目根目录以外路径的写入；
   - 解析内联 Python AST 语法树与 Shell 命令子句，拦截向项目目录外创建 git worktree（如 ../.codex-worktrees）、增删改外部文件或运行全局配置同步（区分只读打开、容器 .copy()、文档字符串与外部工具调用，避免误报）；
   - 放行会话制品、brain、scratch、日志和非工作区临时目录，核对 Windows 与 WSL 的项目挂载路径，并单独保护门禁状态目录；
   - 交互式主会话遇到项目外写操作时返回 force_ask / ask，列出任务意图、写删动作、外部目标路径与触发语句请用户确认；后台无头子进程（CAE_HARNESS_DEPTH >= 1）直接返回 deny。
2. 长会话收尾阶段限制（配合 handoff_gate.py）：
   - 在 drain / freeze 阶段拦截新开子代理、后台任务编排、图片读取与 git push，按剩余动作次数限制修改与执行，同时放行只读核对、交接文档编写和本地 git add / git commit。
3. 重复读取未变化日志拦截（配合客户端 Reactive Wakeup 唤醒机制）：
   - 对日志文件或任务输出的读取按文件大小、修改时间及行号范围记录指纹，阻止在同一文件未发生变化时原地重复读取相同区间；文件追加新内容或翻页读取其他区间时正常放行。
"""

# ① 常量、阈值与宿主依赖

import argparse
import ast
import contextlib
import hashlib
import itertools
import importlib.util
import json
import math
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Dict, List, Optional, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOKS_DIR))
import handoff_gate  # noqa: E402
import user_words  # noqa: E402
from _lib import uguard_core as _core  # noqa: E402
from _lib.fs_safety import is_reparse_or_link  # noqa: E402
from _lib.hook_io import (  # noqa: E402
    peek_hook_cli_flags as _peek_hook_cli_flags,
    pre_tool_failure,
    read_tool_hook_payload,
    timeout_fallback_stdout as _timeout_fallback_stdout,
)
from _lib.process_guard import apply_noninteractive_env, install_hook_self_guard  # noqa: E402
from _lib import shell_lex as _shell_lex  # noqa: E402

user_words.ensure_utf8_stdio()

if os.name == "nt":
    import ctypes

    _WIN_GET_LONG_PATH = ctypes.windll.kernel32.GetLongPathNameW
    _WIN_GET_LONG_PATH.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    _WIN_GET_LONG_PATH.restype = ctypes.c_uint
else:
    _WIN_GET_LONG_PATH = None

# 证据类扩展名与严格锚定文件名正则（防止误伤业务源码如 status.json / test_result.json）
EVIDENCE_EXTENSIONS = {".log", ".out", ".err", ".output"}
EVIDENCE_FILENAME_RE = re.compile(
    r"^(?:"
    r"journal[^.]*\.jsonl|"
    r"output\.[^.]+|"
    r"task[-_]?output[^.]*(?:\.[^.]+)?|"
    r"results?\.(?:txt|json|jsonl|dat|csv)|"
    r"task\.(?:json|txt|status)|"
    r"wf_[^.]+\.json"
    r")$",
    re.IGNORECASE,
)

READONLY_COMMANDS = {
    "cat",
    "tail",
    "head",
    "get-content",
    "gc",
    "type",
    "grep",
    "rg",
    "select-string",
    "sls",
}

REMOTE_OR_SUBSYSTEM_WRAPPERS = {"wsl", "wsl.exe", "ssh", "ssh.exe", "docker", "docker.exe", "podman"}
SHELL_WRAPPERS = {"bash", "sh", "zsh", "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "env"}
READ_FILE_TOOLS = ("read_file", "view_file")
WRITE_FILE_TOOLS = ("write_file", "write_to_file")
EDIT_FILE_TOOLS = ("edit_file", "replace_file_content", "multi_replace_file_content", "sed_file", "notebook_edit")
FILE_MUTATION_TOOLS = WRITE_FILE_TOOLS + EDIT_FILE_TOOLS
FILE_PATH_KEYS = ("Path", "path", "AbsolutePath", "absolute_path", "FilePath", "TargetFile",
                  "target_file", "file_path", "NotebookPath", "notebook_path")

LARGE_FILE_THRESHOLD = 4 * 1024 * 1024  # 4 MB
CHUNK_SAMPLE_BYTES = 1 * 1024 * 1024    # 1 MB
MAX_WORKFLOW_SCRIPT_BYTES = 1 * 1024 * 1024  # 1 MB
TASK_NO_LOG_COOLDOWN_SEC = 30.0
MAX_WRAPPER_DEPTH = 4
ZERO_STREAM_STATUS_POLL_LIMIT = 4

_STATUS_BUILTINS: Dict[str, Any] = {
    "LARGE_FILE_THRESHOLD": LARGE_FILE_THRESHOLD,
    "CHUNK_SAMPLE_BYTES": CHUNK_SAMPLE_BYTES,
    "MAX_WORKFLOW_SCRIPT_BYTES": MAX_WORKFLOW_SCRIPT_BYTES,
    "TASK_NO_LOG_COOLDOWN_SEC": TASK_NO_LOG_COOLDOWN_SEC,
    "MAX_WRAPPER_DEPTH": MAX_WRAPPER_DEPTH,
    "ZERO_STREAM_STATUS_POLL_LIMIT": ZERO_STREAM_STATUS_POLL_LIMIT,
}
_ACTIVE_STATUS_BASELINE: Dict[str, Any] = dict(_STATUS_BUILTINS)
_LAST_STATUS_PROFILE_TOKEN: Optional[Tuple[Any, ...]] = None


def _sync_status_tunables() -> None:
    """从 fleet_profile.json 同步文件指纹采样与无日志冷却参数，同时兼容单测属性覆盖。"""
    global _LAST_STATUS_PROFILE_TOKEN
    cache_token = user_words.get_fleet_profile_cache_token(HOOKS_DIR)
    if _LAST_STATUS_PROFILE_TOKEN == cache_token:
        return
    _LAST_STATUS_PROFILE_TOKEN = cache_token
    lg = user_words.get_runtime_tunables("loop_guards", HOOKS_DIR)
    cfg = lg.get("status_guard") if isinstance(lg.get("status_guard"), dict) else {}
    raw_cd = cfg.get("task_no_log_cooldown_sec")
    try:
        cd_val = float(raw_cd) if not isinstance(raw_cd, bool) else 30.0
    except (TypeError, ValueError):
        cd_val = 30.0
    if cd_val <= 0:
        cd_val = 30.0
    resolved: Dict[str, Any] = {
        "LARGE_FILE_THRESHOLD": user_words._coerce_pos_int(cfg.get("large_file_threshold_mib"), 4, minimum=1) * 1024 * 1024,
        "CHUNK_SAMPLE_BYTES": user_words._coerce_pos_int(cfg.get("chunk_sample_mib"), 1, minimum=1) * 1024 * 1024,
        "MAX_WORKFLOW_SCRIPT_BYTES": user_words._coerce_pos_int(cfg.get("max_workflow_script_mib"), 1, minimum=1) * 1024 * 1024,
        "TASK_NO_LOG_COOLDOWN_SEC": cd_val,
        "MAX_WRAPPER_DEPTH": user_words._coerce_pos_int(cfg.get("max_wrapper_depth"), 4, minimum=1),
        "ZERO_STREAM_STATUS_POLL_LIMIT": user_words._coerce_pos_int(cfg.get("zero_stream_status_poll_limit"), 4, minimum=1),
    }
    mod_globals = globals()
    for name, new_val in resolved.items():
        was_unpatched = (mod_globals[name] == _ACTIVE_STATUS_BASELINE[name])
        _ACTIVE_STATUS_BASELINE[name] = new_val
        if was_unpatched:
            mod_globals[name] = new_val


_sync_status_tunables()

DENY_REASON_TEXT = (
    "【user-guard 防空转门禁阻断】目标证据文件内容与查询参数自上次读取后未发生任何变化。"
    "反重力具备后台任务就绪通知机制（Reactive Wakeup），严禁在此原地空转轮询！"
    "请等待后台任务完成通知或先推进其他工作；文件产生新输出、或改变读取区间/查询参数后将自动放行。"
)

# 项目目录外文件改动硬边界门禁 (Workspace Boundary Hard Guard - R4)

_NULL_SINKS = {"/dev/null", "nul", "$null"}
# 引号内的转义与普通字符分支互斥；命令头限定在子句起点，避免长串失败匹配反复回扫。
_COMMIT_MSG_RE = re.compile(
    r"""((?:^|[\r\n;|&])\s*\bgit\b[^\r\n;|&]*?\bcommit\b[^\r\n;|&]*?(?:\s-(?:m|am)|--message(?:=|\s+)))(?:"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[^\s;|&<>()]+)""",
    re.IGNORECASE,
)
_GIT_WORKTREE_ADD_RE = re.compile(r"\bgit\b[^\r\n;|&]*?\bworktree\s+add\b([^\r\n;|&]+)", re.IGNORECASE)
_INSTALLER_INVOKE_RE = re.compile(
    r"(?:^|[;&|\r\n]\s*)(?:[A-Za-z_]\w*=\S+\s+)*"
    r"(?:(?:(?:env|sudo|uv\s+run)\b[^\r\n;|&]*?\s+)?"
    r"""(?:["']?[^\s;|&"']+[\\/])?(?:wsl(?:\.exe)?|bash|sh|pwsh(?:\.exe)?|powershell(?:\.exe)?|cmd(?:\.exe)?|"""
    r"""python[0-9.]*(?:\.exe)?|py(?:\.exe)?(?:\s+-[0-9.]+)?)\b["']?[^\r\n;|&]*?[\s"'\\/]+|(?:\.[\\/]))"""
    r"(?<![A-Za-z0-9_.-])install\.(?:py|ps1|sh)\b\"?'?([^\r\n;|&]*)",
    re.IGNORECASE,
)

_PY_OPT_VAL_RE = r"""(?:"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|\$'(?:\\.|[^'\\])*'|[^\s"';|&()])+"""
_PY_INLINE_HEAD_RE = re.compile(
    r"""(?<![^\s;|&()])(?:"[^"\r\n]*[\\/]|'[^'\r\n]*[\\/]|[^\s"';|&()]+[\\/]|["'])?\b(?i:(?:python[0-9.]*|py)(?:\.exe)?)\b["']?"""
    rf"""(?:\s+(?:["']?-[0-9][0-9.]*["']?|["']?-[BbIdEisSuqvVxOPR]+["']?|["']?(?i:--safe-path)["']?|-[WXQ](?:\s+{_PY_OPT_VAL_RE}|{_PY_OPT_VAL_RE})|(?i:--check-hash-based-pycs)(?:={_PY_OPT_VAL_RE}|\s+{_PY_OPT_VAL_RE})))*"""
    r"""(?:\s+(?:"-(?:[BbIdEisSuqvVxOPR]+)?c"|'-(?:[BbIdEisSuqvVxOPR]+)?c'|-(?:[BbIdEisSuqvVxOPR]+)?c)(?:\s+|(?=['"]|\$'|[A-Za-z_0-9\\]))|\s+(?=(?:"|'|\$')-(?:[BbIdEisSuqvVxOPR]+)?c\S))"""
)
_PS_HERESTRING_PY_RE = re.compile(
    r"@(['\"])\r?\n([\s\S]*?)\r?\n\1@\s*\|\s*[^\r\n|]*\bpython[0-9.]*(?:\.exe)?\b",
    re.IGNORECASE,
)
_SH_HEREDOC_PY_RE = re.compile(
    r"\b(?:python[0-9.]*|py)(?:\.exe)?\b[^\r\n#;|&`]*<<-?\s*(?:(['\"])([A-Za-z0-9_.-]+)\1|\\?([A-Za-z0-9_.-]+))\r?\n([\s\S]*?)\r?\n\t*(?:\2|\3)(?=\r?\n|$)",
    re.IGNORECASE,
)
_DOTNET_IO_MUTATE_RE = re.compile(
    r"\[(?:System\.)?IO\.(File|Directory)\]::"
    r"(Write\w*|Append\w*|Create\w*|Delete\w*|Move\w*|Copy\w*)\s*\(([^)\r\n]+)\)",
    re.IGNORECASE,
)
_SHELL_REDIRECT_RE = re.compile(
    r"""(?:&>{1,2}|(?<![->=&])(?:\d+)?(?:>&(?![0-9-](?:\s|$|[;|&<>()])|[>&=(])|(?:>{1,2}\|?|<>)(?![>&=(])))\s*((?:\$\{[^}\r\n]*\}|\$'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|\\[\s;|&<>()"']|[^\s;|&<>()"'])+)""",
)
_APPLY_PATCH_HEADER_RE = re.compile(r"^\*\*\* (Add File|Update File|Delete File|Move to):([^\r\n]*)", re.MULTILINE)
_APPLY_PATCH_INPUT_KEYS = ("patch", "patch_text", "input", "command", "cmd")
_PY_FALLBACK_PAIRS = (
    ("Python 写入文件 (open)", re.compile(
        r"""\bopen\s*\(\s*(['"][^'"]+['"])\s*,\s*['"][^'"]*[wax+][^'"]*['"]""")),
    ("Python 文件写删 (Path)", re.compile(
        r"""\bPath\s*\(\s*(['"][^'"]+['"])\s*\)\s*\.\s*(?:write_text|write_bytes|unlink|rmdir|mkdir|touch|chmod|lchmod)\b""")),
    ("Python 系统删除/建目录", re.compile(
        r"""\b(?:shutil\.rmtree|os\.(?:remove|unlink|rmdir|makedirs|mkdir|chmod|lchmod|chown|lchown|utime))\s*\(\s*(['"][^'"]+['"])""")),
    ("Python 复制写入外部路径", re.compile(
        r"""\bshutil\.copy\w*\s*\([^,]+,\s*(['"][^'"]+['"])""")),
)

_CONVERSATION_DELETE_RPC_RE = re.compile(
    r"/product\.v1\.ConversationService/DeleteConversation\b", re.IGNORECASE
)
_RPC_EXEC_VERBS = {
    "curl", "wget", "irm", "iwr", "invoke-restmethod", "invoke-webrequest",
    "grpcurl", "http", "https", "xh", "fetch",
    "node", "deno", "bun", "python", "python3", "py", "ruby", "perl", "php",
}

_SHELL_DELETE_VERBS = {"rm", "rmdir", "rd", "del", "erase", "remove-item", "ri"}
_SHELL_CREATE_WRITE_VERBS = {
    "mkdir",
    "md",
    "touch",
    "truncate",
    "tee",
    "new-item",
    "ni",
    "set-content",
    "add-content",
    "ac",
    "clear-content",
    "clc",
    "out-file",
}
_SHELL_MOVE_VERBS = {"mv", "move", "ren", "rename", "move-item", "mi", "rename-item", "rni"}
_SHELL_COPY_VERBS = {"cp", "copy", "xcopy", "robocopy", "copy-item", "cpi"}
_SHELL_LINK_VERBS = {"ln", "mklink"}
_PS_NON_PATH_VALUE_FLAGS = {
    "-value",
    "-itemtype",
    "-type",
    "-encoding",
    "-filter",
    "-include",
    "-exclude",
    "-delimiter",
    "-stream",
}

WSL_TEMP_CHECK = """
import json, os, sys, tempfile
from pathlib import Path

targets = json.load(sys.stdin)
runtime_root = tempfile.gettempdir()
allowed = []
if runtime_root == "/tmp" and Path(runtime_root).resolve() == Path(runtime_root):
    for raw in targets:
        normalized = os.path.normpath(raw)
        resolved = Path(raw).resolve()
        if (normalized.startswith("/tmp/") and resolved != Path(runtime_root)
                and resolved.is_relative_to(runtime_root)):
            allowed.append(raw)
print(json.dumps(allowed))
"""


# ② 路径定位、日志与轮询状态读写

def get_data_dirs() -> Tuple[Path, Path]:
    return user_words.resolve_data_dirs(HOOKS_DIR)


def get_current_iso_time() -> str:
    return user_words.current_iso_time()


def log_event(
    event_name: str,
    conversation_id: str,
    message: str,
    logs_dir: Optional[Path] = None,
    client: str = "claude",
) -> None:
    if logs_dir is None:
        user_words.append_lifecycle_log(HOOKS_DIR, event_name, conversation_id, message)
    else:
        user_words.append_jsonl_log(logs_dir / "lifecycle.log", {
            "timestamp": get_current_iso_time(), "event": event_name, "client": client,
            "conversationId": conversation_id, "message": message,
        })


def _is_inside_dir(target: Path, parent: Path) -> bool:
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def resolve_target_path(
    raw_path_str: str,
    cwd: Optional[str],
    workspace_paths: Optional[List[str]],
) -> Path:
    """严格按 payload.cwd -> workspacePaths 优先级解析相对路径，绝不落入插件自身工作目录"""
    return handoff_gate._resolve_candidate_path(raw_path_str, cwd, workspace_paths)


def _canonical_path_key(p: Path) -> str:
    return user_words._canonical_path_key(p)


def _load_guard_state(
    state_file: Path,
    conversation_id: str,
    logs_dir: Optional[Path] = None,
    client: str = "claude",
) -> Dict[str, Any]:
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8-sig"))
            if (isinstance(data, dict) and data.get("version") == 2
                    and data.get("conversationId") == conversation_id and isinstance(data.get("records"), dict)):
                return data
            raise ValueError("轮询状态格式或会话身份错误")
        except (ValueError, OSError, RecursionError) as exc:
            log_event("PreToolUse:poll_state_error", conversation_id, f"轮询状态读取失败（{exc}），保留原文件", logs_dir, client=client)
            raise
    return {"version": 2, "conversationId": conversation_id, "records": {}}


def _save_guard_state(state_file: Path, state: Dict[str, Any], conversation_id: str) -> None:
    state["version"] = 2
    state["conversationId"] = conversation_id
    state["updatedAt"] = get_current_iso_time()
    user_words.atomic_write_json(state_file, state)


# ③ 证据查询解析、文件指纹与防空转检测

def is_evidence_file(file_path_str: str) -> bool:
    """严格判定路径是否属于算例/后台任务输出证据文件"""
    if not file_path_str:
        return False

    cleaned = file_path_str.strip().strip("\"'")
    if not cleaned or cleaned.startswith("-"):
        return False

    norm_slashes = cleaned.replace("\\", "/").lower()
    if "/.system_generated/tasks/" in norm_slashes or "/.system_generated/steps/" in norm_slashes:
        return True
    if ("/live/" in norm_slashes and norm_slashes.endswith(".json")) or (
        "/traces/" in norm_slashes and norm_slashes.endswith(".jsonl")
    ):
        return True

    p = Path(cleaned.replace("\\", "/"))
    name = p.name
    ext = p.suffix.lower()

    if ext in EVIDENCE_EXTENSIONS:
        return True
    if EVIDENCE_FILENAME_RE.match(name):
        return True
    return False


_safe_split_tokens = _shell_lex.safe_split_tokens
_split_shell_clauses = _shell_lex.split_shell_clauses
_extract_cmd_substitutions = _shell_lex.extract_cmd_substitutions


_unquote_split_string_payload = _shell_lex.unquote_split_string_payload


def _unwrap_inner_command(tokens: List[str]) -> Tuple[List[str], bool]:
    """
    剥离前导 env / timeout / bash -c / powershell -Command / wsl 等包装器，
    返回 (核心命令 token 列表, 是否经过 wsl/ssh/docker 跨子系统包装)。
    """
    idx = 0
    used_subsystem = False
    n = len(tokens)

    while idx < n:
        head_raw = tokens[idx]
        head_name = Path(head_raw.replace("\\", "/")).name.lower()

        if head_raw == "&":
            idx += 1
            continue

        if head_name == "env":
            idx += 1
            while idx < n and tokens[idx].startswith("-"):
                fl = tokens[idx]
                idx += 1
                if fl == "--":
                    break
                if fl.startswith("--split-string="):
                    split_sub = _unquote_split_string_payload(
                        fl.split("=", 1)[1] + (" " + " ".join(tokens[idx:]) if idx < n else "")
                    )
                    tokens = _safe_split_tokens(split_sub)
                    idx = 0
                    n = len(tokens)
                    break
                if fl in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string") and idx < n:
                    if fl in ("-S", "--split-string"):
                        tokens = _safe_split_tokens(" ".join(tokens[idx:]))
                        idx = 0
                        n = len(tokens)
                        break
                    idx += 1
            continue

        # 跳过形如 KEY=VALUE 的环境变量前缀
        if "=" in head_raw and not head_raw.startswith("-") and "/" not in head_raw and "\\" not in head_raw:
            idx += 1
            continue

        wrapped = _shell_lex.consume_leading_wrapper(tokens, idx, allow_subsystem=True)
        if wrapped is not None:
            if wrapped["lookup_only"]:
                return [], used_subsystem
            used_subsystem = used_subsystem or wrapped["used_subsystem"]
            idx = wrapped["next_idx"]
            continue

        if head_name in SHELL_WRAPPERS:
            idx += 1
            while idx < n:
                flag_low = tokens[idx].lower()
                if flag_low in ("-executionpolicy", "-ep", "-windowstyle", "-w"):
                    idx += 2
                    continue
                is_command = flag_low in ("/c", "-command") or bool(re.fullmatch(r"-[a-z]*c", flag_low))
                if not is_command and flag_low not in ("-noprofile", "-noni", "-noninteractive"):
                    break
                idx += 1
                if is_command and idx < n:
                    tokens = _safe_split_tokens(" ".join(tokens[idx:]))
                    idx = 0
                    n = len(tokens)
                    break
            continue

        break

    return tokens[idx:], used_subsystem


def parse_run_command_evidence(command_line: str) -> Tuple[Optional[str], bool, str]:
    """
    解析命令行是否属于对证据文件的只读查看。
    返回 (证据文件路径或 None, 是否跨子系统命令, 归一化命令签名)。
    """
    if not command_line or not command_line.strip():
        return None, False, ""

    # 查询参数中的大小写与引号内空白有实际含义，不能随 Windows 路径一起折叠。
    norm_cmd_sig = command_line.strip()

    # 若含重定向写入或修改型操作符，非纯只读查询，直接放行
    if re.search(r"(?:>>|>|\btee\b|\brm\b|\bmv\b|\bcp\b|\bsed\s+-i\b)", command_line):
        return None, False, norm_cmd_sig

    segments = [(seg, 0) for seg in reversed(_split_shell_clauses(command_line))]
    any_subsystem = False
    evidence = None

    while segments:
        seg, depth = segments.pop()
        if not seg:
            continue
        raw_tokens = _safe_split_tokens(seg)
        if not raw_tokens:
            continue
        tokens, used_sub = _unwrap_inner_command(raw_tokens)
        any_subsystem = any_subsystem or used_sub
        inner = _unwrap_shell_script_layer(seg)
        if inner is not None:
            if depth >= 12:
                return None, False, norm_cmd_sig
            segments.extend((part, depth + 1) for part in reversed(_split_shell_clauses(inner)))
            continue
        if not tokens:
            continue

        cmd_head = Path(tokens[0].replace("\\", "/")).name.lower()
        if cmd_head.endswith(".exe"):
            cmd_head = cmd_head[:-4]

        if cmd_head not in READONLY_COMMANDS:
            return None, False, norm_cmd_sig

        search_command = cmd_head in ("grep", "rg", "select-string", "sls")
        pattern_flags = {"-e", "--regexp", "-f", "--file", "-pattern"}
        value_flags = pattern_flags | {
            "-g", "--glob", "--iglob", "-t", "--type", "--type-not", "-m", "--max-count",
            "--after-context", "--before-context", "--context", "-encoding", "-context", "-include", "-exclude",
        }
        explicit_pattern = search_command and any(
            tok.lower().split("=", 1)[0].split(":", 1)[0] in pattern_flags
            or (cmd_head in ("grep", "rg") and tok.startswith(("-e", "-f")) and not tok.startswith("--") and len(tok) > 2)
            for tok in tokens[1:]
        )
        skip_pattern = search_command and not explicit_pattern
        idx = 1
        options = True
        while idx < len(tokens):
            tok = tokens[idx]
            idx += 1
            if options and tok == "--":
                options = False
                continue
            if options and tok.startswith("-"):
                if search_command and (tok.lower() in value_flags or tok in ("-A", "-B", "-C")):
                    idx += 1
                continue
            if skip_pattern:
                skip_pattern = False
                continue
            if evidence is None and is_evidence_file(tok):
                evidence = tok

    return evidence, any_subsystem, norm_cmd_sig


def compute_file_fingerprint(target_path: Path) -> Optional[Dict[str, Any]]:
    """
    计算证据文件的快速复合指纹：
    - <= 4MB: 全量 SHA256 + size + mtime_ns
    - >  4MB: 头部 1MB + 尾部 1MB 分块 SHA256 + size + mtime_ns（防 GB 级算例日志阻塞超时）
    """
    path_key = _canonical_path_key(target_path)
    try:
        resolved_str = str(target_path.resolve())
    except (OSError, ValueError, RuntimeError):
        resolved_str = str(target_path)

    if not target_path.exists():
        return {
            "pathKey": path_key,
            "path": resolved_str,
            "exists": False,
            "mtimeNs": 0,
            "size": 0,
            "sha256": "non_existent",
        }

    if not target_path.is_file():
        return None

    try:
        st = target_path.stat()
        fsize = st.st_size
        mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))

        hasher = hashlib.sha256()
        with open(target_path, "rb") as f:
            if fsize <= LARGE_FILE_THRESHOLD:
                for chunk in iter(lambda: f.read(65536), b""):
                    hasher.update(chunk)
            else:
                hasher.update(f.read(CHUNK_SAMPLE_BYTES))
                f.seek(max(0, fsize - CHUNK_SAMPLE_BYTES))
                hasher.update(f.read(CHUNK_SAMPLE_BYTES))

        return {
            "pathKey": path_key,
            "path": resolved_str,
            "exists": True,
            "mtimeNs": mtime_ns,
            "size": fsize,
            "sha256": hasher.hexdigest(),
        }
    except (OSError, ValueError):
        return None


def _is_fingerprint_equal(rec: Dict[str, Any], fp: Dict[str, Any]) -> bool:
    return (
        rec.get("exists") == fp["exists"]
        and rec.get("mtimeNs") == fp["mtimeNs"]
        and rec.get("size") == fp["size"]
        and rec.get("sha256") == fp["sha256"]
    )


def _locate_task_log_file(transcript_path_str: Optional[str], task_id: str) -> Optional[Path]:
    """根据会话 transcriptPath 定位 Antigravity 后台任务日志 .system_generated/tasks/<TaskId>.log。

    兼容裸 task ID（如 `task-170`）及带会话前缀的复合 ID（如 `<convId>/task-170`）；
    显式指定其他会话 ID 时绝不回退到当前会话同名日志，并拒绝符号链接或目录穿越。
    """
    if not transcript_path_str or not task_id:
        return None
    raw_id = task_id.strip().replace("\\", "/")
    task_conv_id = ""
    bare_task_id = raw_id
    if "/" in raw_id:
        parts = raw_id.split("/")
        if len(parts) != 2 or not all(user_words.valid_session_id(part) for part in parts):
            return None
        task_conv_id, bare_task_id = parts[0], parts[1]
    elif not user_words.valid_session_id(bare_task_id):
        return None

    tp = Path(transcript_path_str).expanduser()
    # 标准布局: <brain>/<convId>/.system_generated/logs/transcript.jsonl
    sg_dir = tp.parent.parent
    current_conv_id = sg_dir.parent.name
    if task_conv_id and task_conv_id != current_conv_id:
        brain_root = sg_dir.parent.parent
        tasks_dir = brain_root / task_conv_id / ".system_generated" / "tasks"
    else:
        tasks_dir = sg_dir / "tasks"

    if user_words._is_reparse_or_link(tasks_dir) or user_words._is_reparse_or_link(tasks_dir.parent):
        return None
    try:
        resolved_tasks_dir = tasks_dir.resolve()
    except OSError:
        return None

    candidates = [
        tasks_dir / f"{bare_task_id}.log",
        tasks_dir / bare_task_id,
    ]
    safe_candidates: List[Path] = []
    for c in candidates:
        if user_words._is_reparse_or_link(c):
            continue
        try:
            res_c = c.resolve()
            if not res_c.is_relative_to(resolved_tasks_dir):
                continue
        except (OSError, ValueError):
            continue
        safe_candidates.append(c)
        if c.exists() and c.is_file():
            return c
    return safe_candidates[0] if safe_candidates else None


_HARNESS_OBS_SUBCMDS = frozenset({"status", "trace", "wait"})
_HARNESS_TERMINAL_LIVE_STATUSES = frozenset({
    "ok", "partial", "failed", "timeout", "cancelled", "scope_violation",
    "quota_exhausted", "blocked", "worktree_commit_conflict", "worktree_commit_error",
    "verification_failed", "invalid_output", "not_found", "upstream_wave_failed",
    "ticket_invalid", "session_not_resumable", "not_ready",
})


def _is_obs_live_or_trace_path(path: Path) -> bool:
    norm = str(path).replace("\\", "/").lower()
    return ("/live/" in norm and norm.endswith(".json")) or ("/traces/" in norm and norm.endswith(".jsonl"))


def _safe_obs_id_token(raw: str, default: str = "S1") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw or "").strip())
    while ".." in cleaned:
        cleaned = cleaned.replace("..", "_")
    cleaned = cleaned.strip(".")
    return cleaned[:128] if cleaned else default


def _parse_harness_obs_commands(cmd_line: str) -> Tuple[List[Dict[str, str]], bool]:
    """解析命令行中的 `cae_harness.py status/trace/wait` 查询；无 cae_harness.py 时 O(1) 立即返回。"""
    if not cmd_line or "cae_harness.py" not in cmd_line.lower():
        return [], False
    all_cmds = list(_dispatch_commands(cmd_line))
    if not all_cmds:
        return [], False
    obs_cmds: List[Dict[str, str]] = []
    for tokens in all_cmds:
        names = [_dispatch_command_name(token) for token in tokens]
        if "cae_harness.py" not in names:
            continue
        if not (names[0] == "cae_harness.py" or re.fullmatch(r"(?:python(?:[0-9.]+)?|py)", names[0])):
            continue
        tail = tokens[names.index("cae_harness.py") + 1:]
        if not tail or _harness_tail_is_help(tail):
            continue
        subcmd = tail[0]
        if subcmd not in _HARNESS_OBS_SUBCMDS:
            continue
        raw_types = _dispatch_multi_options(tail, "--types")
        norm_types = ",".join(
            sorted({part.strip().lower() for item in raw_types for part in item.split(",") if part.strip()})
        )
        raw_streams = _dispatch_multi_options(tail, "--stream")
        norm_streams = ",".join(
            sorted({_safe_obs_stream_segment(part.strip()) for item in raw_streams for part in item.split(",") if part.strip()})
        )
        obs_cmds.append({
            "subcmd": _unquote_shell_word(subcmd).strip(),
            "run_id": _unquote_shell_word(_dispatch_option(tail, "--run-id") or "").strip(),
            "stream": _unquote_shell_word(_dispatch_option(tail, "--stream") or "").strip(),
            "streams": norm_streams,
            "offset": _unquote_shell_word(_dispatch_option(tail, "--offset") or "0").strip(),
            "limit": _unquote_shell_word(_dispatch_option(tail, "--limit") or "").strip(),
            "types": norm_types,
            "mode": _unquote_shell_word(_dispatch_option(tail, "--mode") or "all").strip().lower(),
            "timeout": _unquote_shell_word(_dispatch_option(tail, "--timeout") or "30").strip(),
            "poll_interval": _unquote_shell_word(_dispatch_option(tail, "--poll-interval") or "0.5").strip(),
            "plan_dir": _unquote_shell_word(_dispatch_option(tail, "--plan-dir") or "").strip(),
            "caller": _unquote_shell_word(_dispatch_option(tail, "--caller") or "auto").strip().lower(),
            "output": _unquote_shell_word(_dispatch_option(tail, "--output") or "").strip(),
        })
    return obs_cmds, bool(obs_cmds and len(obs_cmds) == len(all_cmds))


def _safe_obs_stream_segment(raw: str) -> str:
    text = str(raw or "").strip().replace(":", "-colon-")
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", text)
    while ".." in cleaned:
        cleaned = cleaned.replace("..", "_")
    cleaned = cleaned.strip("._")
    return cleaned[:128] if cleaned else "S1"


def _harness_obs_plan_dir(query: Dict[str, str], base_cwd: Optional[str], state_dir: Path,
                          client: str) -> Optional[Path]:
    plan_opt = query.get("plan_dir") or ""
    if not plan_opt:
        plan_opt = os.environ.get("CAE_PLAN_STATE_DIR", "")
        if not plan_opt and os.environ.get("USER_GUARD_STATE_DIR"):
            plan_opt = str(Path(os.environ["USER_GUARD_STATE_DIR"]) / "dispatch_plans")
        if not plan_opt and os.environ.get("PLUGIN_DATA"):
            plan_opt = str(Path(os.environ["PLUGIN_DATA"]) / "state" / "dispatch_plans")
        if not plan_opt:
            caller = query.get("caller", "auto")
            if caller == "cc":
                caller = "claude"
            if caller not in ("auto", client):
                return None
            plan_opt = str(state_dir / "dispatch_plans")
    host_path = _host_path_string(plan_opt, base_cwd, from_shell=bool(query.get("plan_dir")))
    if host_path is None:
        return None
    raw = Path(host_path).expanduser()
    base = Path(base_cwd).expanduser() if base_cwd else Path.cwd()
    plan_dir = (raw if raw.is_absolute() else base / raw).absolute()
    if any(os.path.lexists(p) and is_reparse_or_link(p) for p in (plan_dir, *plan_dir.parents)):
        return None
    return Path(os.path.abspath(plan_dir))


def _read_harness_obs_snapshot(query: Dict[str, str], base_cwd: Optional[str], state_dir: Path,
                               *, client: str = "antigravity") -> Optional[Dict[str, Any]]:
    plan_dir = _harness_obs_plan_dir(query, base_cwd, state_dir, client)
    if plan_dir is None:
        return None

    plan_key = _canonical_path_key(plan_dir)
    out_sig = f"|out={query.get('output') or ''}" if query.get("output") else ""
    subcmd = query["subcmd"]
    run_id = query["run_id"]
    live_dir = plan_dir / "live"
    if os.path.lexists(live_dir) and is_reparse_or_link(live_dir):
        return None

    if subcmd == "status" and not run_id:
        list_sig: List[List[Any]] = []
        if live_dir.is_dir():
            valid_cands: List[Tuple[int, str, int]] = []
            for cand in live_dir.glob("*.json"):
                if is_reparse_or_link(cand) or not cand.is_file():
                    continue
                try:
                    st = cand.stat()
                    valid_cands.append((int(st.st_mtime_ns), cand.name, int(st.st_size)))
                except OSError:
                    continue
            valid_cands.sort(key=lambda item: (-item[0], item[1]))
            list_sig = [[name, sz, mt] for mt, name, sz in valid_cands[:64]]
        return {
            "key": f"harness_obs:{plan_key}:status:__list__{out_sig}",
            "snapshot": {"run_id": "__list__", "cursor": f"lim={query['limit']}", "list_sig": list_sig},
            "allow_always": False,
            "run_id": "__list__",
            "state_version": None,
            "live_status": None,
        }

    safe_rid = _safe_obs_id_token(run_id, default="unknown")
    live_file = live_dir / f"{safe_rid}.json"
    state_version: Optional[int] = None
    live_status: Optional[str] = None
    obs_stale = False
    any_stream_terminal = False
    live_streams_doc: Dict[str, Any] = {}
    if live_file.is_file() and not is_reparse_or_link(live_file):
        try:
            doc = json.loads(live_file.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                sv = doc.get("state_version")
                if isinstance(sv, int) and not isinstance(sv, bool):
                    state_version = sv
                st_str = doc.get("status")
                if isinstance(st_str, str) and st_str.strip():
                    live_status = st_str.strip()
                exp_ep = doc.get("observer_expires_epoch")
                if isinstance(exp_ep, (int, float)) and not isinstance(exp_ep, bool) and time.time() > float(exp_ep):
                    obs_stale = True
                if isinstance(doc.get("streams"), dict):
                    live_streams_doc = doc["streams"]
                    any_stream_terminal = any(
                        isinstance(sd, dict) and str(sd.get("status") or "") in (_HARNESS_TERMINAL_LIVE_STATUSES | {"completed"})
                        for sd in live_streams_doc.values()
                    )
        except (OSError, ValueError, RecursionError):
            pass

    if subcmd == "trace":
        traces_dir = plan_dir / "traces"
        trace_size: Optional[int] = None
        req_stream = query["stream"]
        safe_stream = _safe_obs_stream_segment(req_stream) if req_stream else ""
        if traces_dir.is_dir() and not is_reparse_or_link(traces_dir):
            tpath: Optional[Path] = None
            if safe_stream:
                for cand_name in (f"{safe_rid}__{safe_stream}.jsonl", f"{safe_rid}_{safe_stream}.jsonl"):
                    cp = traces_dir / cand_name
                    if cp.is_file() and not is_reparse_or_link(cp):
                        tpath = cp
                        break
            else:
                if live_streams_doc:
                    first_sid = sorted(live_streams_doc.keys())[0]
                    seg = _safe_obs_stream_segment(first_sid)
                    for cand_name in (f"{safe_rid}__{seg}.jsonl", f"{safe_rid}_{seg}.jsonl"):
                        cp = traces_dir / cand_name
                        if cp.is_file() and not is_reparse_or_link(cp):
                            tpath = cp
                            break
                if tpath is None:
                    cands = sorted(
                        p for p in traces_dir.glob(f"{safe_rid}__*.jsonl")
                        if p.is_file() and not is_reparse_or_link(p)
                    )
                    if not cands:
                        cands = sorted(
                            p for p in traces_dir.glob(f"{safe_rid}_*.jsonl")
                            if p.is_file() and not is_reparse_or_link(p)
                            and p.stem[len(safe_rid) + 1 :] in {_safe_obs_stream_segment(k) for k in (live_streams_doc or {"S1": 1})}
                        )
                    if cands:
                        tpath = cands[0]
            if tpath is not None and tpath.is_file() and not is_reparse_or_link(tpath):
                try:
                    trace_size = int(tpath.stat().st_size)
                except OSError:
                    trace_size = None
        cursor_sig = f"off={query['offset']}|lim={query['limit']}|types={query['types']}"
        return {
            "key": f"harness_obs:{plan_key}:trace:{safe_rid}:{safe_stream}{out_sig}",
            "snapshot": {
                "run_id": safe_rid,
                "cursor": cursor_sig,
                "state_version": state_version,
                "trace_size": trace_size,
            },
            "allow_always": False,
            "run_id": safe_rid,
            "state_version": state_version,
            "live_status": live_status,
        }

    receipt_fp = plan_dir / "receipts" / f"{safe_rid}_receipt.json"
    published = not is_reparse_or_link(receipt_fp.parent) and receipt_fp.is_file() and not is_reparse_or_link(receipt_fp)
    stale_eff = obs_stale and not published and live_status not in _HARNESS_TERMINAL_LIVE_STATUSES
    if subcmd == "wait":
        try:
            timeout_v = float(query.get("timeout") or "30")
            interval_v = float(query.get("poll_interval") or "0.5") or 0.5
        except ValueError:
            return None
        if not math.isfinite(timeout_v) or not math.isfinite(interval_v):
            return None
        req_stream_set = {s for s in (query.get("streams") or "").split(",") if s}
        done_stream_pairs = sorted(
            f"{_safe_obs_stream_segment(k)}:{sd.get('status')}"
            for k, sd in (live_streams_doc or {}).items()
            if isinstance(sd, dict)
            and str(sd.get("status") or "") in (_HARNESS_TERMINAL_LIVE_STATUSES | {"completed"})
            and (not req_stream_set or _safe_obs_stream_segment(k) in req_stream_set)
        )
        effective_any_done = bool(done_stream_pairs) if req_stream_set else any_stream_terminal
        is_terminal = (
            live_status is None
            or published
            or live_status in _HARNESS_TERMINAL_LIVE_STATUSES
            or stale_eff
            or (query["mode"] == "any" and effective_any_done)
        )
        wait_sv = (
            ",".join(done_stream_pairs)
            if (query["mode"] == "any" and effective_any_done and live_status not in _HARNESS_TERMINAL_LIVE_STATUSES and not stale_eff)
            else state_version
        )
        stream_key_part = f":{query['streams']}" if query.get("streams") else ""
        return {
            "key": f"harness_obs:{plan_key}:wait:{safe_rid}:{query['mode']}{stream_key_part}{out_sig}",
            "snapshot": {
                "run_id": safe_rid,
                "cursor": f"mode={query['mode']}|stale={stale_eff}|any_done={effective_any_done}",
                "state_version": wait_sv,
                "live_status": live_status,
                "receipt_exists": published,
            },
            "allow_always": (not is_terminal) and timeout_v >= max(0.05, min(5.0, interval_v)),
            "run_id": safe_rid,
            "state_version": state_version,
            "live_status": live_status or ("stale" if stale_eff else "not_found"),
        }

    return {
        "key": f"harness_obs:{plan_key}:status:{safe_rid}{out_sig}",
        "snapshot": {
            "run_id": safe_rid,
            "cursor": "",
            "state_version": state_version,
            "live_status": live_status,
            "stale": stale_eff,
            "receipt_exists": published,
        },
        "allow_always": False,
        "run_id": safe_rid,
        "state_version": state_version,
        "live_status": live_status,
    }


def _check_harness_obs_polling_locked(
    cmd_line: str,
    sid: str,
    base_cwd: Optional[str],
    state_dir: Path,
    logs_dir: Path,
    *,
    client: str = "antigravity",
) -> Tuple[Optional[Tuple[str, str]], bool]:
    """按 (run_id, cursor, state_version) 拦截 cae_harness.py status/trace/wait 空转轮询。"""
    obs_cmds, exclusive = _parse_harness_obs_commands(cmd_line)
    if not obs_cmds:
        return None, False
    state_file = state_dir / f"{sid}_status_guard.json"
    state = _load_guard_state(state_file, sid, logs_dir, client=client)
    records = state.setdefault("records", {})
    staged: Dict[str, Any] = {}
    for query in obs_cmds:
        obs_info = _read_harness_obs_snapshot(query, base_cwd, state_dir, client=client)
        if obs_info is None:
            continue
        obs_key = obs_info["key"]
        snap = obs_info["snapshot"]
        prev = staged.get(obs_key, records.get(obs_key))
        if not obs_info["allow_always"] and isinstance(prev, dict) and prev.get("snapshot") == snap:
            q_cnt = int(prev.get("queryCount", 1)) + 1
            subcmd = query["subcmd"]
            is_zero_stream_list = (
                subcmd == "status"
                and obs_info["run_id"] == "__list__"
                and not snap.get("list_sig")
            )
            if is_zero_stream_list and q_cnt < ZERO_STREAM_STATUS_POLL_LIMIT:
                staged[obs_key] = {
                    "type": "harness_obs_query",
                    "subcmd": subcmd,
                    "snapshot": snap,
                    "queryCount": q_cnt,
                    "lastAllowedAt": get_current_iso_time(),
                }
                continue
            persisted = records.get(obs_key)
            if isinstance(persisted, dict) and persisted.get("snapshot") == snap:
                persisted["queryCount"] = q_cnt
                persisted["lastBlockedAt"] = get_current_iso_time()
                _save_guard_state(state_file, state, sid)
            rid = obs_info["run_id"]
            sv = obs_info["state_version"]
            if subcmd == "trace":
                reason = (
                    f"【user-guard 防空转门禁阻断】轨迹查询 `cae_harness.py trace --run-id {rid}` 的游标（{snap['cursor']}）、"
                    f"state_version（{sv}）与轨迹字节数自上次查询后未发生变化。请推进 `--offset` 游标、等待任务进展后再查，或改用 `cae_harness.py wait`。"
                )
            elif subcmd == "wait":
                reason = (
                    f"【user-guard 防空转门禁阻断】运行 `{rid}` 已处于终态（status={obs_info['live_status']}，state_version={sv}），"
                    "禁止重复调用 `cae_harness.py wait` 空转；请直接读取最终回执或机械对账结果。"
                )
            else:
                reason = (
                    f"【user-guard 防空转门禁阻断】运行态查询 `cae_harness.py status`（run_id={rid}，state_version={sv}）"
                    "自上次读取后未发生任何状态推进。请改用 `cae_harness.py wait --run-id ...` 或等待后台任务通知后再查。"
                )
            log_event(
                "PreToolUse:status_guard",
                sid,
                f"DENIED unchanged harness {subcmd} run_id={rid} sv={sv} (query #{q_cnt})",
                logs_dir,
                client=client,
            )
            return ("deny", reason), exclusive
        staged[obs_key] = {
            "type": "harness_obs_query",
            "subcmd": query["subcmd"],
            "snapshot": snap,
            "queryCount": 1,
            "lastAllowedAt": get_current_iso_time(),
        }
    if staged:
        records.update(staged)
        _save_guard_state(state_file, state, sid)
    return None, exclusive


def _check_polling_locked(tool_name: str, args: Dict[str, Any], conversation_id: str, cwd: Optional[str],
                          workspace_paths: List[str], transcript_path_str: Optional[str], state_dir: Path,
                          logs_dir: Path) -> Dict[str, Any]:
    state_file = state_dir / f"{conversation_id}_status_guard.json"

    # 分支 1: read_file / view_file 或 run_command 访问证据文件
    if tool_name in (*READ_FILE_TOOLS, "run_command"):
        raw_target: Optional[str] = None
        param_sig = ""
        is_subsystem_cmd = False

        if tool_name in READ_FILE_TOOLS:
            file_arg = str(
                args.get("AbsolutePath")
                or args.get("Path")
                or args.get("path")
                or args.get("TargetFile")
                or args.get("target_file")
                or args.get("file_path")
                or ""
            ).strip()
            if not file_arg or not is_evidence_file(file_arg):
                return {"decision": "allow"}
            raw_target = file_arg
            start_line = args.get("StartLine", args.get("startLine"))
            end_line = args.get("EndLine", args.get("endLine"))
            byte_offset = args.get("ByteOffset", args.get("byteOffset"))
            param_sig = f"s={start_line}:e={end_line}:b={byte_offset}"
        else:
            cmd_line = str(args.get("CommandLine") or args.get("command_line") or args.get("command") or "")
            obs_decision, obs_exclusive = _check_harness_obs_polling_locked(
                cmd_line, conversation_id, cwd, state_dir, logs_dir, client="antigravity",
            )
            if obs_decision is not None:
                return {"decision": obs_decision[0], "reason": obs_decision[1]}
            if obs_exclusive:
                return {"decision": "allow"}
            raw_target, is_subsystem_cmd, param_sig = parse_run_command_evidence(cmd_line)
            if not raw_target:
                return {"decision": "allow"}

        # Windows 宿主下通过 wsl/ssh/docker 访问子系统内部 POSIX 路径（宿主不可见）时豁免防死锁
        cleaned_raw = raw_target.strip().strip("\"'")
        is_posix_style_on_win = os.name == "nt" and cleaned_raw.startswith("/") and not cleaned_raw.startswith("//")
        target_path = resolve_target_path(raw_target, cwd, workspace_paths)

        if (is_subsystem_cmd or is_posix_style_on_win) and not target_path.exists():
            return {"decision": "allow"}

        # 豁免插件自身的状态与日志目录（但保留 dispatch_plans/{live,traces} 防空转检测）
        if (_is_inside_dir(target_path, state_dir) and not _is_obs_live_or_trace_path(target_path)) or _is_inside_dir(target_path, logs_dir):
            return {"decision": "allow"}

        fp = compute_file_fingerprint(target_path)
        if not fp:
            return {"decision": "allow"}

        canon_tool = "read_file" if tool_name in READ_FILE_TOOLS else tool_name
        query_key = f"{canon_tool}:{fp['pathKey']}|{param_sig}"
        state = _load_guard_state(state_file, conversation_id)
        records = state.setdefault("records", {})
        last_rec = records.get(query_key)

        if isinstance(last_rec, dict) and _is_fingerprint_equal(last_rec, fp):
            query_count = int(last_rec.get("queryCount", 1)) + 1
            last_rec["queryCount"] = query_count
            last_rec["lastBlockedAt"] = get_current_iso_time()
            _save_guard_state(state_file, state, conversation_id)
            log_event(
                "PreToolUse:status_guard",
                conversation_id,
                f"DENIED unchanged {tool_name} on {fp['path']} [{param_sig}] (query #{query_count})",
            )
            return {"decision": "deny", "reason": DENY_REASON_TEXT}

        records[query_key] = {
            "type": "evidence_query",
            "tool": tool_name,
            "path": fp["path"],
            "params": param_sig,
            "exists": fp["exists"],
            "mtimeNs": fp["mtimeNs"],
            "size": fp["size"],
            "sha256": fp["sha256"],
            "queryCount": 1,
            "lastAllowedAt": get_current_iso_time(),
        }
        _save_guard_state(state_file, state, conversation_id)
        log_event(
            "PreToolUse:status_guard",
            conversation_id,
            f"ALLOWED {tool_name} on {fp['path']} [{param_sig}] (size={fp['size']})",
        )
        return {"decision": "allow"}

    # 分支 2: manage_task(Action="status") 联动后台任务日志物理指纹
    if tool_name == "manage_task":
        action = str(args.get("Action") or args.get("action") or "").strip().lower()
        if action != "status":
            return {"decision": "allow"}

        task_id = str(args.get("TaskId") or args.get("taskId") or args.get("task_id") or "default_task").strip()
        task_key = f"task:{task_id}"
        task_log_path = _locate_task_log_file(transcript_path_str, task_id)
        task_fp = compute_file_fingerprint(task_log_path) if task_log_path else None

        state = _load_guard_state(state_file, conversation_id)
        records = state.setdefault("records", {})
        last_rec = records.get(task_key)
        now_epoch = time.time()

        if isinstance(last_rec, dict):
            if task_fp and task_fp["exists"]:
                # 任务日志存在：严格依据任务日志是否产生新输出判定放行或阻断
                if _is_fingerprint_equal(last_rec, task_fp):
                    query_count = int(last_rec.get("queryCount", 1)) + 1
                    last_rec["queryCount"] = query_count
                    last_rec["lastBlockedAt"] = get_current_iso_time()
                    _save_guard_state(state_file, state, conversation_id)
                    log_event(
                        "PreToolUse:status_guard",
                        conversation_id,
                        f"DENIED unchanged manage_task(status) for {task_id} (query #{query_count})",
                    )
                    return {"decision": "deny", "reason": DENY_REASON_TEXT}
            else:
                # 尚无任务日志文件时：阻断 30 秒内的高频盲目轮询，超时后允许再次探查防永久锁死
                last_epoch = float(last_rec.get("lastAllowedEpoch", 0.0))
                if (now_epoch - last_epoch) < TASK_NO_LOG_COOLDOWN_SEC:
                    query_count = int(last_rec.get("queryCount", 1)) + 1
                    last_rec["queryCount"] = query_count
                    last_rec["lastBlockedAt"] = get_current_iso_time()
                    _save_guard_state(state_file, state, conversation_id)
                    log_event(
                        "PreToolUse:status_guard",
                        conversation_id,
                        f"DENIED rapid manage_task(status) polling for {task_id} (query #{query_count})",
                    )
                    return {"decision": "deny", "reason": DENY_REASON_TEXT}

        new_rec: Dict[str, Any] = {
            "type": "manage_task_status",
            "taskId": task_id,
            "queryCount": 1,
            "lastAllowedEpoch": now_epoch,
            "lastAllowedAt": get_current_iso_time(),
        }
        if task_fp:
            new_rec.update(
                {
                    "exists": task_fp["exists"],
                    "mtimeNs": task_fp["mtimeNs"],
                    "size": task_fp["size"],
                    "sha256": task_fp["sha256"],
                }
            )
        records[task_key] = new_rec
        _save_guard_state(state_file, state, conversation_id)
        log_event("PreToolUse:status_guard", conversation_id, f"ALLOWED manage_task(status) for {task_id}")
        return {"decision": "allow"}

    return {"decision": "allow"}


# ④ 跨系统路径归一化与目录边界

def _expand_host_vars(
    raw_str: str, base_cwd: Optional[str] = None, *, from_shell: bool = True
) -> str:
    s = raw_str.strip()
    if from_shell and len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        s = s[1:-1]
    if not s:
        return ""
    home_str = str(Path.home())
    tmp_dir = tempfile.gettempdir()
    tmpdir_val = os.environ.get("TMPDIR") or tmp_dir
    env_map = {
        "$env:userprofile": os.environ.get("USERPROFILE") or home_str,
        "${env:userprofile}": os.environ.get("USERPROFILE") or home_str,
        "%userprofile%": os.environ.get("USERPROFILE") or home_str,
        "$env:home": home_str,
        "${env:home}": home_str,
        "$home": home_str,
        "${home}": home_str,
        "$env:appdata": os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming"),
        "%appdata%": os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming"),
        "$env:localappdata": os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"),
        "%localappdata%": os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"),
        "$env:temp": tmp_dir,
        "${env:temp}": tmp_dir,
        "%temp%": tmp_dir,
        "$temp": tmp_dir,
        "${temp}": tmp_dir,
        "$env:tmp": tmp_dir,
        "${env:tmp}": tmp_dir,
        "%tmp%": tmp_dir,
        "$tmp": tmp_dir,
        "${tmp}": tmp_dir,
        "$env:tmpdir": tmpdir_val,
        "${env:tmpdir}": tmpdir_val,
        "$tmpdir": tmpdir_val,
        "${tmpdir}": tmpdir_val,
        "$xdg_cache_home": os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache"),
        "${xdg_cache_home}": os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache"),
    }
    if isinstance(base_cwd, str) and base_cwd.strip():
        env_map["$pwd"] = base_cwd
        env_map["${pwd}"] = base_cwd
        env_map["$env:pwd"] = base_cwd
        env_map["${env:pwd}"] = base_cwd
    low = s.lower()
    for prefix, val in env_map.items():
        if low == prefix:
            return val
        if low.startswith(prefix + "/") or low.startswith(prefix + "\\"):
            return val.rstrip("/\\") + "/" + s[len(prefix) + 1 :]
    return os.path.expanduser(s)


_SHELL_DYN_VAR_RE = re.compile(r"\$(?:\{|\(|[0-9@#?!*$]|[A-Za-z_][A-Za-z_0-9]*)")
_WIN_PCT_VAR_RE = re.compile(r"%[A-Za-z_][A-Za-z_0-9]*%")


def _has_unexpanded_dynamic_var(s: str, *, is_cmd_or_win: bool = False) -> bool:
    if not s or s.lower() in _NULL_SINKS:
        return False
    if _SHELL_DYN_VAR_RE.search(s):
        return True
    pct_target = s if (os.name == "nt" or is_cmd_or_win) else re.sub(r"%[0-9A-Fa-f]{2}", "", s)
    return bool(_WIN_PCT_VAR_RE.search(pct_target))


def _win_expand_short_path(win_path: str) -> str:
    """在 Windows 下将已存在前缀中的 NTFS 8.3 短文件名还原为长文件名（兼容超长路径与 Volume GUID）。"""
    if os.name != "nt" or _WIN_GET_LONG_PATH is None or not win_path:
        return win_path
    abs_raw = os.path.abspath(win_path) if not win_path.startswith("\\\\?\\") else win_path
    if abs_raw.upper().startswith("\\\\?\\VOLUME{"):
        return abs_raw
    try:
        cur = Path(abs_raw)
        tail: List[str] = []
        while True:
            cur_str = str(cur)
            if cur_str.startswith("\\\\?\\"):
                query = cur_str
            elif cur_str.startswith("\\\\"):
                query = "\\\\?\\UNC\\" + cur_str[2:]
            else:
                query = "\\\\?\\" + cur_str
            buf = ctypes.create_unicode_buffer(max(len(query) + 256, 512))
            length = _WIN_GET_LONG_PATH(query, buf, len(buf))
            if length >= len(buf):
                buf = ctypes.create_unicode_buffer(length + 1)
                length = _WIN_GET_LONG_PATH(query, buf, len(buf))
            if 0 < length < len(buf):
                val = buf.value
                if val.startswith("\\\\?\\UNC\\"):
                    val = "\\\\" + val[8:]
                elif val.startswith("\\\\?\\") and len(val) >= 6 and val[5] == ":":
                    val = val[4:]
                res = Path(val)
                for part in reversed(tail):
                    res = res / part
                return str(res)
            if cur.parent == cur or not cur.name:
                return win_path
            tail.append(cur.name)
            cur = cur.parent
    except (OSError, ValueError, RuntimeError):
        return win_path


def _normalize_win_mount_key(drv: str, rest: str) -> str:
    rel_norm = posixpath.normpath("/" + rest.lstrip("/")).lstrip("/")
    norm = f"/mnt/{drv}" + (f"/{rel_norm}" if rel_norm else "")
    prefix = f"/mnt/{drv}"
    if "~" in norm and os.name == "nt" and (norm == prefix or norm.startswith(prefix + "/")):
        sub = norm[len(prefix):].lstrip("/")
        expanded = _win_expand_short_path(f"{drv.upper()}:\\" + sub.replace("/", "\\"))
        m_exp = re.match(r"^([A-Za-z]):(?:[\\/](.*))?$", expanded)
        if m_exp:
            exp_rel = posixpath.normpath("/" + (m_exp.group(2) or "").replace(chr(92), "/").lstrip("/")).lstrip("/")
            norm = f"/mnt/{m_exp.group(1).lower()}" + (f"/{exp_rel}" if exp_rel else "")
    return norm.casefold()


def _normalize_cross_env_lexical(
    raw_str: str, base_dir: Optional[str] = None, *, from_shell: bool = True, msys_shell: bool = False
) -> str:
    r"""盘符、/mnt/<drive> 与显式 MSYS /<drive>/... 共用规范键；兼容 Windows 盘符相对路径。"""
    expanded = user_words.strip_win_extended_prefix(
        _expand_host_vars(raw_str, base_cwd=base_dir, from_shell=from_shell)
    )
    if not expanded:
        return ""
    slashes = expanded.replace("\\", "/")

    if msys_shell and os.name == "nt":
        if slashes == "/tmp" or slashes.startswith("/tmp/"):
            tmp_sub = slashes[4:].lstrip("/")
            tmp_base = tempfile.gettempdir().replace("\\", "/").rstrip("/")
            slashes = f"{tmp_base}/{tmp_sub}" if tmp_sub else tmp_base
        else:
            m_msys = re.match(r"^/([A-Za-z])(?:/(.*))?$", slashes)
            if m_msys:
                return _normalize_win_mount_key(m_msys.group(1).lower(), m_msys.group(2) or "")

    m_rel_drive = re.match(r"^([A-Za-z]):([^/].*)$", slashes)
    if m_rel_drive:
        drv = m_rel_drive.group(1).lower()
        rel_part = m_rel_drive.group(2)
        if base_dir:
            base_norm = _normalize_cross_env_lexical(base_dir, None)
            drv_prefix = f"/mnt/{drv}"
            if base_norm == drv_prefix or base_norm.startswith(drv_prefix + "/"):
                base_sub = base_norm[len(drv_prefix) :].lstrip("/")
                combined = f"{base_sub}/{rel_part}" if base_sub else rel_part
                return _normalize_win_mount_key(drv, combined)
        return _normalize_win_mount_key(drv, rel_part)

    is_win_drive = bool(re.match(r"^[A-Za-z]:(?:/|$)", slashes))
    is_unc = slashes.startswith("//")
    is_posix_abs = slashes.startswith("/") and not is_unc

    if not (is_win_drive or is_unc or is_posix_abs) and base_dir:
        base_norm = _normalize_cross_env_lexical(base_dir, None)
        if base_norm:
            slashes = base_norm.rstrip("/") + "/" + slashes
            is_posix_abs = slashes.startswith("/") and not slashes.startswith("//")
            is_unc = slashes.startswith("//")

    m_drive = re.match(r"^([A-Za-z]):(?:/(.*))?$", slashes)
    if m_drive:
        return _normalize_win_mount_key(m_drive.group(1).lower(), m_drive.group(2) or "")

    m_mnt = re.match(r"^/mnt/([A-Za-z])(?:/(.*))?$", slashes)
    if m_mnt:
        return _normalize_win_mount_key(m_mnt.group(1).lower(), m_mnt.group(2) or "")

    if is_unc:
        norm = _normalize_unc_key(slashes)
        if "~" in norm and os.name == "nt":
            win_unc = _win_expand_short_path(norm.replace("/", "\\"))
            if win_unc.startswith("\\\\"):
                norm = _normalize_unc_key(win_unc.replace("\\", "/"))
        return norm.casefold()

    norm = posixpath.normpath(slashes)
    return norm.casefold() if os.name == "nt" else norm


def _normalize_unc_key(path: str) -> str:
    parts = [part for part in path.split("/") if part]
    root, tail = parts[:2], []
    for part in parts[2:]:
        if part == "..":
            if tail:
                tail.pop()
        elif part != ".":
            tail.append(part)
    return "//" + "/".join(root + tail)


def _is_under_norm_key(target_key: str, root_key: str) -> bool:
    if not target_key or not root_key:
        return False
    if root_key == "/":
        return target_key.startswith("/")
    return target_key == root_key or target_key.startswith(root_key.rstrip("/") + "/")


def _is_standard_os_temp_key(norm_key: str) -> bool:
    raw = tempfile.gettempdir()
    roots = [_normalize_cross_env_lexical(raw)]
    rp = _resolve_nearest_existing(raw, None)
    if rp is not None:
        roots.append(_normalize_cross_env_lexical(str(rp)))
    return any(_is_under_norm_key(norm_key, r) for r in roots if r)


def _is_wsl_standard_temp_path(target: str, distribution: str) -> bool:
    """在选定的本机 WSL 发行版核对标准 /tmp 的物理位置。"""
    if (os.name != "nt" or not target.startswith("/tmp/")
            or not re.fullmatch(r"/tmp/[A-Za-z0-9_./ +@=-]+", target)):
        return False
    # 固定入口与代码，待检查路径仅以 stdin 数据传递。Windows 宿主命令不会经此路径执行。
    executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wsl.exe"
    selector = ["-d", distribution] if distribution else []
    try:
        result = subprocess.run(
            [str(executable), *selector, "--exec", "/usr/bin/python3", "-B", "-I", "-c", WSL_TEMP_CHECK],
            input=json.dumps([target]).encode("utf-8"), capture_output=True, timeout=2,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=apply_noninteractive_env(dict(os.environ)),
        )
        return result.returncode == 0 and json.loads(result.stdout) == [target]
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False


def _wsl_command_prefix(command: str) -> Optional[Tuple[str, str]]:
    """只识别明确的本机 WSL 前缀，保留发行版与内层原文。"""
    prefix = re.match(
        r"""^\s*(?:wsl(?:\.exe)?)\s+"""
        r"""(?:(?:-d|--distribution)\s+(?:"([A-Za-z0-9][A-Za-z0-9_.-]{0,63})"|"""
        r"""([A-Za-z0-9][A-Za-z0-9_.-]{0,63}))\s+)?"""
        r"""(?:(?:--exec|-e|--)\s+)?(?=\S)(?!-)""",
        command, re.IGNORECASE,
    )
    if not prefix:
        return None
    return prefix[1] or prefix[2] or "", command[prefix.end():]


def _outer_shell_operators(command: str) -> bool:
    """检测由 Windows 外层 shell 消费的控制或重定向符号。"""
    quote = ""
    escaped = False
    for char in command:
        if escaped:
            escaped = False
        elif char == chr(96) or (quote and char == "\\"):
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char in ";|&><\r\n()":
            return True
    return bool(quote or escaped)


def _host_path_string(
    raw_str: str, base_dir: Optional[str] = None, *, from_shell: bool = True, msys_shell: bool = False
) -> Optional[str]:
    """将盘符、WSL 挂载路径或显式 MSYS 路径还原为当前宿主可解析的路径字符串。"""
    expanded = user_words.strip_win_extended_prefix(
        _expand_host_vars(raw_str, base_cwd=base_dir, from_shell=from_shell)
    )
    if not expanded:
        return None
    if os.name == "nt" and expanded.startswith("/") and not expanded.startswith("//"):
        m_mnt = re.match(r"^/mnt/([A-Za-z])(?:/(.*))?$", expanded)
        if m_mnt:
            expanded = f"{m_mnt.group(1).upper()}:/{m_mnt.group(2) or ''}"
        elif msys_shell and (expanded == "/tmp" or expanded.startswith("/tmp/")):
            tmp_sub = expanded[4:].lstrip("/")
            tmp_base = tempfile.gettempdir().replace("\\", "/").rstrip("/")
            expanded = f"{tmp_base}/{tmp_sub}" if tmp_sub else tmp_base
        elif msys_shell and (m_msys := re.match(r"^/([A-Za-z])(?:/(.*))?$", expanded)):
            expanded = f"{m_msys.group(1).upper()}:/{m_msys.group(2) or ''}"
        else:
            return None
    elif re.match(r"^([A-Za-z]):(?![\\/])(.+)$", expanded):
        drv = expanded[0].lower()
        rel_part = expanded[2:].replace("\\", "/")
        same_drive_base = None
        if base_dir:
            b_norm = _normalize_cross_env_lexical(base_dir, None)
            drv_prefix = f"/mnt/{drv}"
            if b_norm == drv_prefix or b_norm.startswith(drv_prefix + "/"):
                b_sub = b_norm[len(drv_prefix) :].lstrip("/")
                same_drive_base = f"{b_sub}/{rel_part}" if b_sub else rel_part
        target_rel = same_drive_base if same_drive_base is not None else rel_part
        if os.name == "nt":
            expanded = f"{drv.upper()}:/{target_rel}"
        else:
            expanded = f"/mnt/{drv}/{target_rel}"
    elif os.name != "nt" and re.match(r"^[A-Za-z]:[\\/]", expanded):
        drv = expanded[0].lower()
        rest = expanded[2:].replace("\\", "/").lstrip("/")
        expanded = f"/mnt/{drv}/{rest}"

    return expanded


def _resolve_nearest_existing(
    raw_str: str, base_dir: Optional[str], *, from_shell: bool = True, msys_shell: bool = False
) -> Optional[Path]:
    """解析真实物理位置；相对路径与基准目录必须使用同一种宿主路径格式（绝不触碰跨机远程 UNC 以防 Win32 SMB 阻塞或越界探针）。"""
    if _extract_remote_unc_from_str(raw_str) is not None:
        return None
    expanded = _host_path_string(raw_str, base_dir=base_dir, from_shell=from_shell, msys_shell=msys_shell)
    if expanded is None or _extract_remote_unc_from_str(expanded) is not None:
        return None
    p = Path(expanded)
    if not p.is_absolute():
        if not base_dir:
            return None
        base_expanded = _host_path_string(base_dir, msys_shell=msys_shell)
        if base_expanded is None:
            return None
        p = Path(base_expanded) / p

    try:
        return p.resolve()
    except (OSError, RuntimeError, ValueError):
        return None


@dataclass(frozen=True)
class _BoundaryRoots:
    allowed: List[str]
    protected_state: set[str]
    human_policy_dir: str = ""
    policy_only: bool = False
    granted_targets: frozenset[Path] = frozenset()

    def __iter__(self):
        return iter(self.allowed)

    def __len__(self) -> int:
        return len(self.allowed)

    def __contains__(self, item: object) -> bool:
        return item in self.allowed

    def __bool__(self) -> bool:
        return bool(self.allowed)


def _boundary_git_root_ancestors(start: str) -> List[str]:
    """只推断包含当前工作目录的最近检出根，兼容 worktree 的 .git 文件。"""
    if _extract_remote_unc_from_str(start):
        return []
    try:
        path = Path(start)
    except (OSError, ValueError):
        return []
    if not path.is_absolute() or not path.is_dir():
        return []
    for candidate in (path, *path.parents):
        if (candidate / ".git").exists():
            return [str(candidate)]
    return []


def _collect_boundary_context(
    payload: Dict[str, Any],
    state_dir: Path,
    logs_dir: Path,
) -> Tuple[List[str], _BoundaryRoots, List[str], str, Optional[str]]:
    """
    构建当前会话的项目目录边界上下文：
    返回 (project_norm_keys, allowed_norm_keys, allowed_resolved_keys, project_display, base_cwd)
    """
    workspace_paths = payload.get("workspacePaths") if isinstance(payload.get("workspacePaths"), list) else []
    cwd_raw = str(payload.get("cwd") or "").strip()

    raw_projects = [str(wp).strip() for wp in workspace_paths if wp and str(wp).strip()]
    if not raw_projects and cwd_raw:
        raw_projects = [cwd_raw]
    if not workspace_paths and cwd_raw:
        for ancestor in _boundary_git_root_ancestors(cwd_raw):
            if ancestor not in raw_projects:
                raw_projects.append(ancestor)

    if not raw_projects:
        return [], _BoundaryRoots([], set()), [], "", cwd_raw or None

    conv_id = str(payload.get("conversationId") or "").strip()
    is_child_subagent = _is_native_child_subagent_session(payload)
    is_main_teamwork = (not is_child_subagent) and _has_verified_human_teamwork_command(payload)
    if is_main_teamwork and user_words.valid_session_id(conv_id):
        leased_tw_dir: Optional[str] = None
        lease_fp = state_dir / f"{conv_id}_boundary_leases.json"
        lease_st = user_words._read_state_json(lease_fp) if (lease_fp.is_file() and not is_reparse_or_link(lease_fp)) else None
        if isinstance(lease_st, dict) and isinstance(lease_st.get("leases"), dict):
            now_tw = time.time()
            for l_key, l_exp in lease_st["leases"].items():
                if not isinstance(l_exp, (int, float)) or float(l_exp) <= now_tw or not str(l_key).startswith("dir:"):
                    continue
                raw_l_dir = _host_path_string(str(l_key)[4:], from_shell=False)
                if raw_l_dir:
                    valid_leased = user_words._validate_single_teamwork_project_dir(Path(raw_l_dir))
                    if valid_leased is not None:
                        leased_tw_dir = str(valid_leased)
                        break
        bound_tw = user_words.register_teamwork_binding(
            state_dir, conv_id, raw_projects[0], allowed_teamwork_dir=leased_tw_dir,
        )
        if bound_tw and bound_tw not in raw_projects:
            raw_projects.append(bound_tw)
    elif is_child_subagent:
        active_tw = user_words.resolve_active_teamwork_bindings(state_dir)
        if active_tw:
            sub_norm_set = {k for k in (_normalize_cross_env_lexical(p) for p in raw_projects) if k}
            for bind in reversed(active_tw):
                src_nk = _normalize_cross_env_lexical(bind["source_workspace"])
                tw_nk = _normalize_cross_env_lexical(bind["allowed_teamwork_dir"])
                if any(
                    (src_nk and (_is_under_norm_key(sk, src_nk) or sk == src_nk))
                    or (tw_nk and (_is_under_norm_key(sk, tw_nk) or sk == tw_nk))
                    for sk in sub_norm_set
                ):
                    if bind["allowed_teamwork_dir"] not in raw_projects:
                        raw_projects.append(bind["allowed_teamwork_dir"])
                    break

    tool_call = payload.get("toolCall")
    args = tool_call.get("args") if isinstance(tool_call, dict) else None
    raw_name = (tool_call.get("name") or tool_call.get("tool_name")) if isinstance(tool_call, dict) else ""
    context_tool = handoff_gate.AGY_TOOL_ALIASES.get(raw_name, raw_name)
    command_cwd = (
        (args.get("Cwd") or args.get("cwd"))
        if isinstance(args, dict) and context_tool in ("run_command", "run_workflow")
        else None
    )
    base_cwd = str(command_cwd or cwd_raw or raw_projects[0])
    if command_cwd:
        base_cwd = _ast_resolve_cwd(str(command_cwd), cwd_raw or raw_projects[0])
    project_norm_keys = [k for k in (_normalize_cross_env_lexical(p) for p in raw_projects) if k]
    workspace_in_os_temp = any(_is_standard_os_temp_key(pk) for pk in project_norm_keys)

    home_p = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME") or home_p / ".codex").expanduser()
    gemini_home = home_p / ".gemini"
    state_roots = {state_dir, HOOKS_DIR / "state"}
    trusted_aliases = {str(logs_dir)}
    internal_raw: List[str] = [
        str(logs_dir),
        str(home_p / ".cache"),
        str(home_p / ".cargo" / "registry"),
        str(home_p / ".rustup"),
        str(home_p / ".npm" / "_cacache"),
    ]
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or home_p / "AppData" / "Local")
        internal_raw.extend([
            str(local_app / "pip" / "Cache"),
            str(local_app / "uv" / "cache"),
        ])
    internal_raw.extend(str(codex_home / name) for name in (
        "memories", "sessions", "cache", "tmp", ".tmp", "sqlite", "attachments", "visualizations",
    ))
    if payload.get("_client") == "claude":
        claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home_p / ".claude").expanduser()
        internal_raw.extend(str(claude_home / name) for name in (
            "projects", "todos", "session-env", "statsig", "telemetry", "hooks/logs",
        ))
    for client_home, env_key in ((".codex", "CODEX_HOME"), (".claude", "CLAUDE_CONFIG_DIR"), (".dsh", "DSH_HOME")):
        state_roots.add(home_p / client_home / "hooks" / "state")
        if os.environ.get(env_key):
            state_roots.add(Path(os.environ[env_key]).expanduser() / "hooks" / "state")
    for host in ("antigravity", "antigravity-cli", "antigravity-ide"):
        plugin_data = gemini_home / host / "plugin_data"
        state_roots.update((plugin_data / "state", plugin_data / "user-guard" / "state"))
        internal_raw.extend(str(gemini_home / host / name) for name in (
            "brain", "conversations", "annotations", "knowledge", "scratch",
            "sidecar_data", "cache", "log", "logs",
        ))
        internal_raw.extend((str(plugin_data / "logs"), str(plugin_data / "user-guard" / "logs")))
    internal_raw.extend(str(gemini_home / name) for name in ("logs", "sandbox"))
    for env_key in ("USER_GUARD_STATE_DIR", "CAE_PLAN_STATE_DIR"):
        if value := os.environ.get(env_key, "").strip():
            state_roots.add(Path(value).expanduser())
    if value := os.environ.get("PLUGIN_DATA", "").strip():
        plugin_data = Path(value).expanduser()
        state_roots.update((plugin_data / "state", plugin_data / "user-guard" / "state"))
    if not workspace_in_os_temp:
        temp_dir = tempfile.gettempdir()
        internal_raw.append(temp_dir)
        trusted_aliases.add(temp_dir)

    art_dir = str(payload.get("artifactDirectoryPath") or "").strip()
    if art_dir:
        internal_raw.append(art_dir)

    tp_raw = str(payload.get("transcriptPath") or "").strip()
    if tp_raw:
        tp_norm = tp_raw.replace("\\", "/")
        marker = "/.system_generated/"
        idx = tp_norm.lower().find(marker)
        if idx > 0:
            internal_raw.append(tp_raw[:idx])

    allowed_norm_keys: List[str] = []
    allowed_resolved_keys: List[str] = []

    for item in raw_projects + internal_raw:
        nk = _normalize_cross_env_lexical(item)
        rp = _resolve_nearest_existing(item, None)
        rk = _normalize_cross_env_lexical(str(rp)) if rp is not None else ""
        if item in raw_projects:
            if rk:
                allowed_resolved_keys.append(rk)
        elif rk and (rk == nk or item in trusted_aliases):
            allowed_resolved_keys.append(rk)
        else:
            # 制品目录只有物理位置与登记目录一致时才适用例外。
            continue
        if nk and nk not in allowed_norm_keys:
            allowed_norm_keys.append(nk)
        if (item in raw_projects or item in trusted_aliases) and rk:
            allowed_norm_keys.append(rk)

    protected_state = set()
    for path in state_roots:
        protected_state.add(_normalize_cross_env_lexical(str(path)))
        resolved = _resolve_nearest_existing(str(path), None)
        if resolved is not None:
            protected_state.add(_normalize_cross_env_lexical(str(resolved)))
    project_display = ", ".join(raw_projects)
    policy_dir = _normalize_cross_env_lexical(str(_core.human_locks_path().parent), from_shell=False)
    return project_norm_keys, _BoundaryRoots(allowed_norm_keys, protected_state - {""}, policy_dir), allowed_resolved_keys, project_display, base_cwd


def _touches_policy(key: str, policy_dir: str) -> bool:
    if not key or not policy_dir:
        return False
    return _is_under_norm_key(key, policy_dir) or _is_under_norm_key(policy_dir, key)


def _root_string_literal(value: str) -> bool:
    """源码中的独立分隔符和盘符根可作普通数据，具体文件操作另行核验。"""
    return bool(re.fullmatch(r"[/\\]|[a-zA-Z]:[/\\]|/mnt/[a-zA-Z]/?", value))


def _policy_target(target: str, base_cwd: Optional[str], policy_dir: str, *, from_shell: bool = True) -> bool:
    key = _normalize_cross_env_lexical(target, base_cwd, from_shell=from_shell)
    if _touches_policy(key, policy_dir):
        return True
    physical = _resolve_nearest_existing(target, base_cwd, from_shell=from_shell)
    return physical is not None and _touches_policy(
        _normalize_cross_env_lexical(str(physical), from_shell=False), policy_dir,
    )


_decode_ansi_c_quotes = _shell_lex.decode_ansi_c_quotes


_unquote_shell_word = _shell_lex.unquote_shell_word


def _is_write_target_allowed(
    raw_target: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str] | _BoundaryRoots,
    allowed_resolved_keys: List[str],
    allow_os_temp: bool = True,
    wsl_distribution: Optional[str] = None,
    from_shell: bool = True,
    msys_shell: bool = False,
) -> bool:
    cleaned = (
        _unquote_shell_word(raw_target.strip()).strip("`;,)")
        if from_shell
        else raw_target.strip()
    )
    if not cleaned or cleaned.lower() in _NULL_SINKS:
        return True
    if isinstance(allowed_norm_keys, _BoundaryRoots) and allowed_norm_keys.policy_only:
        return not _policy_target(cleaned, base_cwd, allowed_norm_keys.human_policy_dir, from_shell=from_shell)
    expanded_check = _expand_host_vars(cleaned, base_cwd=base_cwd, from_shell=from_shell)
    if _has_unexpanded_dynamic_var(
        expanded_check, is_cmd_or_win=(wsl_distribution is not None)
    ):
        return False

    msys_kw = {"msys_shell": True} if msys_shell else {}
    lex_key = _normalize_cross_env_lexical(cleaned, base_cwd, from_shell=from_shell, **msys_kw)
    if not lex_key:
        return True
    roots = allowed_norm_keys if isinstance(allowed_norm_keys, _BoundaryRoots) else _BoundaryRoots(allowed_norm_keys, set())
    if _touches_policy(lex_key, roots.human_policy_dir):
        return False
    if any(_is_under_norm_key(lex_key, rk) for rk in roots.protected_state):
        return False
    if roots.granted_targets and wsl_distribution is None:
        candidate = _grant_host_path(cleaned, base_cwd, from_shell=from_shell, msys_shell=msys_shell)
        if candidate in roots.granted_targets:
            physical = _resolve_nearest_existing(str(candidate), None, from_shell=False)
            if physical is not None and not any(
                _touches_policy(_normalize_cross_env_lexical(str(physical), from_shell=False), key)
                for key in (*roots.protected_state, roots.human_policy_dir)
            ):
                return True
    if not any(_is_under_norm_key(lex_key, rk) for rk in roots.allowed):
        return (wsl_distribution is not None and allow_os_temp
                and _is_wsl_standard_temp_path(cleaned, wsl_distribution))

    # 若本地文件系统可解析真实路径，校验是否存在软链接/目录联接逃逸到允许目录外
    resolved_p = _resolve_nearest_existing(cleaned, base_cwd, from_shell=from_shell, **msys_kw)
    if resolved_p is None:
        # 仅保留当前进程无法物理访问的原生 POSIX 项目路径的跨端词法比较。
        expanded = _expand_host_vars(cleaned, base_cwd=base_cwd, from_shell=from_shell)
        if os.name != "nt" or not expanded.startswith("/") or re.match(r"^/mnt/[A-Za-z](?:/|$)", expanded):
            return False
        if msys_shell and (expanded == "/tmp" or expanded.startswith("/tmp/") or re.match(r"^/[A-Za-z](?:/|$)", expanded)):
            return False
    if resolved_p is not None and allowed_resolved_keys:
        res_key = _normalize_cross_env_lexical(str(resolved_p))
        if _touches_policy(res_key, roots.human_policy_dir):
            return False
        if any(_is_under_norm_key(res_key, rk) for rk in roots.protected_state):
            return False
        if not any(_is_under_norm_key(res_key, ark) for ark in allowed_resolved_keys):
            return False
    return True


# ⑤ 内联 Python / 动态工作流提取与 AST 写入目标分析

_read_quoted_arg = _shell_lex.read_quoted_arg


_UNCLOSED_INLINE_PY_SENTINEL = "\x00__UNCLOSED_INLINE_PYTHON__"


def _extract_and_mask_inline_python(command_line: str) -> Tuple[List[str], str]:
    """提取命令中的 python -c / PowerShell here-string / heredoc 代码块，并在原命令中按序号掩码以便对应子句工作目录"""
    blocks: List[str] = []

    def _alloc_marker(code: str) -> str:
        idx = len(blocks)
        blocks.append(code)
        return f"__INLINE_PY_{idx}__"

    masked = _PS_HERESTRING_PY_RE.sub(lambda m_ps: _alloc_marker(m_ps.group(2)), command_line)
    masked = _SH_HEREDOC_PY_RE.sub(lambda m_hd: _alloc_marker(m_hd.group(4)), masked)

    def _read_inline_py_word(text: str, start_idx: int, allow_concat: bool) -> Optional[Tuple[str, int]]:
        n = len(text)
        idx = start_idx
        while idx < n and text[idx] in (" ", "\t"):
            idx += 1
        if idx >= n or text[idx] in "\r\n;|&<>()":
            return None
        if not allow_concat:
            q_single = _read_quoted_arg(text, idx)
            return (q_single[0], q_single[1]) if q_single is not None else None
        parts: List[str] = []
        start_word = idx
        while idx < n and text[idx] not in " \t\r\n;|&<>()":
            if text[idx : idx + 2] == "$'":
                ansi = _decode_ansi_c_quotes(text, idx)
                if ansi is None:
                    return _UNCLOSED_INLINE_PY_SENTINEL, n
                parts.append(ansi[0])
                idx = ansi[1]
                continue
            if text[idx] == '"':
                dq = _read_quoted_arg(text, idx)
                if dq is None:
                    return _UNCLOSED_INLINE_PY_SENTINEL, n
                parts.append(dq[0])
                idx = dq[1]
                continue
            if text[idx] == "'":
                end_sq = text.find("'", idx + 1)
                if end_sq == -1:
                    return _UNCLOSED_INLINE_PY_SENTINEL, n
                parts.append(text[idx + 1 : end_sq])
                idx = end_sq + 1
                continue
            if text[idx] == "\\" and idx + 1 < n:
                parts.append(text[idx + 1])
                idx += 2
                continue
            parts.append(text[idx])
            idx += 1
        return ("".join(parts), idx) if idx > start_word else None

    out_parts: List[str] = []
    pos = 0
    while True:
        m = _PY_INLINE_HEAD_RE.search(masked, pos)
        if not m:
            out_parts.append(masked[pos:])
            break
        in_outer_quotes = _pos_inside_quotes(masked, m.start())
        q_res = _read_inline_py_word(masked, m.end(), allow_concat=not in_outer_quotes)
        if not q_res:
            out_parts.append(masked[pos : m.end()])
            pos = m.end()
            continue
        code_str, end_pos = q_res
        head_stripped = m.group(0).rstrip()
        if code_str != _UNCLOSED_INLINE_PY_SENTINEL and not head_stripped.endswith(("c", 'c"', "c'")):
            code_str = re.sub(r"^-[BbIdEisSuqvVxOP]*c", "", code_str, count=1)
        out_parts.append(masked[pos : m.start()])
        out_parts.append(_alloc_marker(code_str))
        pos = end_pos

    return blocks, "".join(out_parts)


def _is_anchored_path_str(path_str: str) -> bool:
    s = path_str.strip()
    return s.startswith(("/", "\\", "~")) or bool(re.match(r"^[A-Za-z]:", s))


def _join_ast_path_parts(parts: List[str]) -> Optional[str]:
    valid = [s for s in parts if s]
    if not valid:
        return None
    acc = valid[0].rstrip("/\\") or valid[0]
    for seg in valid[1:]:
        if _is_anchored_path_str(seg):
            acc = seg.rstrip("/\\") or seg
        else:
            acc = (acc.rstrip("/\\") + "/" + seg.lstrip("/\\")) if acc else seg
    return acc


_LOCAL_UNC_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "wsl$", "wsl.localhost", ".", "?"})
_REMOTE_UNC_TOKEN_RE = re.compile(
    # 共享名首字符不得为路径分隔符：避免把转义字符串（如 b'\\r\\n'）误判为 \\<host>\ 形式的 UNC 路径。
    r"""(?<![A-Za-z0-9_:/\\])(?:\\\\(?:\?\\UNC\\)?|//)(?![.?][\\/])([A-Za-z0-9_.-]+)[\\/](?![\\/])[^\s"'`;|&<>()\\/][^\s"'`;|&<>()]*""",
    re.IGNORECASE,
)
_READ_AND_SEARCH_TOOLS = frozenset({
    *READ_FILE_TOOLS, "Read", "view_image", "open_image", "view_file_outline", "view_code_item",
    "list_dir", "list_directory", "find_by_name", "grep_search", "search_files", "glob",
    "Grep", "Glob", "read_resource", "list_resources",
})
_RECURSIVE_OR_DIR_SEARCH_TOOLS = frozenset({
    "list_dir", "list_directory", "find_by_name", "grep_search", "search_files", "glob", "Grep", "Glob",
})
_SEARCH_PATH_KEYS = (
    *FILE_PATH_KEYS, "SearchPath", "search_path", "DirectoryPath", "directory_path",
    "SearchDirectory", "search_directory", "Directory", "directory", "Root", "root",
    "Uri", "uri",
)
_SUBAGENT_DELEGATION_TOOLS = frozenset({
    "invoke_subagent", "define_subagent", "swarm", "spawn_agent", "Agent", "Task",
})


def _ast_resolve_cwd(value, base):
    normalized = _normalize_cross_env_lexical(value, base)
    resolved = _resolve_nearest_existing(normalized, None)
    return str(resolved) if resolved is not None else normalized


_LATEX_UNIT_COMMAND_RE = re.compile(
    r"\\(?:qty|si|SI|num|unit|ang|degree|percent|deci|centi|milli|micro|nano|pico|kilo|mega|giga|"
    r"meter|metre|second|gram|kelvin|ampere|mole|candela|hertz|newton|pascal|joule|watt|volt|ohm|"
    r"siemens|weber|tesla|henry|lumen|lux|becquerel|gray|sievert|katal|text|mathrm|mathbf|mathit|"
    r"frac|sqrt|left|right|begin|end|label|ref|cite)\b"
)


def _looks_like_latex_text(value: str) -> bool:
    """识别 siunitx/LaTeX 字符串，避免把 `\\\\milli\\\\metre` 误判为 UNC 路径。"""
    return bool(value and "{" in value and "}" in value and _LATEX_UNIT_COMMAND_RE.search(value))


def _latex_unit_fragment(token: str) -> bool:
    """文本中的单位串必须全部由已知宏及右花括号构成。"""
    commands, end, count = token.rstrip("}.,:;"), 0, 0
    if "}" not in token[len(commands):]:
        return False
    while end < len(commands):
        if commands.startswith("\\\\", end):
            end += 1
        match = _LATEX_UNIT_COMMAND_RE.match(commands, end)
        if not match:
            return False
        end = match.end()
        count += 1
    return count > 1


def _extract_remote_unc_from_str(raw: str, *, prose: bool = False) -> Optional[str]:
    """纯内存识别跨机网络共享 UNC 路径（不触发 Win32 SMB 阻塞探测，排除本机 WSL 与设备前缀）。"""
    if not raw or ("\\" not in raw and "//" not in raw):
        return None
    s = raw.strip().strip("\"'")
    low = s.lower()
    if low.startswith(("http://", "https://", "ws://", "wss://", "ftp://", "sftp://", "ssh://", "git://", "conversation://")):
        return None
    if low.startswith("file://"):
        rest = s[7:]
        if rest.startswith("/") and not rest.startswith("//"):
            if re.match(r"^/[A-Za-z]:", rest):
                return None
            return None
        s = "//" + rest.lstrip("/\\")
    if s.startswith(("\\\\?\\UNC\\", "\\\\?\\unc\\")):
        s = "\\\\" + s[8:]
    elif s.startswith(("\\\\?\\", "\\\\.\\")):
        return None
    if s.startswith("\\\\") or s.startswith("//"):
        norm = s.replace("\\", "/")
        parts = [p for p in norm.split("/") if p]
        if parts and parts[0].lower() not in _LOCAL_UNC_HOSTS and not re.fullmatch(r"[A-Za-z]:", parts[0]):
            if prose and _latex_unit_fragment(s):
                return None
            return s
    for m in _REMOTE_UNC_TOKEN_RE.finditer(raw):
        host = (m.group(1) or "").lower()
        if prose and _latex_unit_fragment(m.group(0)):
            continue
        if host and host not in _LOCAL_UNC_HOSTS:
            return m.group(0)
    return None


def _patch_boundary_hits(
    patch_str: str,
    label_name: str,
    base_cwd: Optional[str],
    allowed: List[str] | _BoundaryRoots,
    resolved: List[str],
    allow_temp: bool,
) -> List[Tuple[str, str, str]]:
    edits = _APPLY_PATCH_HEADER_RE.findall(patch_str)
    if not edits:
        return [(
            f"{label_name} 未解析标准补丁头",
            "<UNPARSED_PATCH>",
            _compact_snippet(patch_str) if patch_str.strip() else "<EMPTY_PATCH>",
        )]
    hits = []
    for index, (op, raw_p) in enumerate(edits):
        cand_p = raw_p.strip()
        if not cand_p or not _is_write_target_allowed(cand_p, base_cwd, allowed, resolved, allow_temp, from_shell=False):
            moved_source = op == "Update File" and index + 1 < len(edits) and edits[index + 1][0] == "Move to"
            action = "Move to (源文件)" if moved_source else op
            hits.append((f"{label_name} ({action})", cand_p or "<EMPTY_PATCH_PATH>", f"*** {op}: {cand_p}"))
    return hits


_PY_PATH_WRITE_METHODS = frozenset({
    "write_text", "write_bytes", "unlink", "rmdir", "mkdir", "touch",
    "symlink_to", "hardlink_to", "chmod", "lchmod", "extractall", "savefig",
    "to_csv", "to_parquet", "to_excel", "to_feather", "to_pickle",
})
_PY_INMEM_NONE_EXPORT_METHODS = frozenset({
    "to_csv", "to_parquet", "to_excel", "to_feather", "to_pickle",
})
_PY_OS_SINGLE_WRITE_FUNCS = frozenset({
    "remove", "unlink", "rmdir", "removedirs", "mkdir", "makedirs",
    "truncate", "chmod", "lchmod", "chown", "lchown", "utime",
})
_PY_OS_DUAL_WRITE_FUNCS = frozenset({"rename", "replace", "renames"})
_PY_OS_DST_WRITE_FUNCS = frozenset({"symlink", "link"})
_PY_SHUTIL_DST_FUNCS = frozenset({"copy", "copy2", "copyfile", "copytree", "unpack_archive"})
_PY_SUBPROCESS_FUNCS = frozenset({"run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput"})
_PY_OPEN_MODE_VALID_RE = re.compile(r"^[rwbax+tU]{1,6}$")
_PY_OPEN_WRITE_RE = re.compile(r"[wax+]")
_PY_OPAQUE_MUTATION_HINT_RE = re.compile(
    r"\b(?:open|write_text|write_bytes|unlink|rmdir|rmtree|remove|makedirs|mkdir|rename|replace|"
    r"copy2?|copyfile|copytree|move|subprocess|Popen|system|popen|exec|eval|ctypes)\b"
)
_PY_DANGEROUS_CALLABLE_VALUES = frozenset({
    "open", "builtins.open", "io.open", "io.FileIO", "gzip.open", "bz2.open", "lzma.open", "codecs.open",
    "os.open", "os.remove", "os.unlink", "os.rmdir", "os.removedirs", "os.mkdir", "os.makedirs",
    "os.rename", "os.replace", "os.renames", "os.symlink", "os.link", "os.chmod", "os.lchmod",
    "os.chown", "os.lchown", "os.utime", "os.truncate", "os.system", "os.popen", "os.chdir",
    "shutil.rmtree", "shutil.move", "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree",
    "shutil.make_archive", "shutil.unpack_archive",
    "subprocess.run", "subprocess.Popen", "subprocess.call", "subprocess.check_call",
    "subprocess.check_output", "subprocess.getoutput", "subprocess.getstatusoutput",
    "sqlite3.connect", "dbm.open", "shelve.open", "exec", "eval", "builtins.exec", "builtins.eval",
})


class _TempAnchoredStr(str):
    """标记源自标准 tempfile 原语（默认系统临时目录）的静态路径字符串。"""


class _RangeIntToken:
    """标记源自内置 range(...) 循环的纯整数占位符（仅允许非字符型 f-string 数值格式化，不充当 os.open 标志位）。"""


_RANGE_INT = _RangeIntToken()


def _wrap_temp_str(val: Optional[str], *origins: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, _TempAnchoredStr) or any(isinstance(o, _TempAnchoredStr) for o in origins):
        return _TempAnchoredStr(val)
    return val


def _eval_simple_static_scalar(
    node: Optional[ast.AST],
    const_env: Dict[str, Any],
    *,
    aliases: Optional[Dict[str, str]] = None,
    static_containers: Optional[Dict[str, ast.AST]] = None,
    allow_os_temp: bool = True,
    base_cwd: Optional[str] = None,
    shadowed: frozenset[str] = frozenset(),
    depth: int = 0,
) -> Any:
    if node is None or depth > 16:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, bool)) and not isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in shadowed:
            return None
        val = const_env.get(node.id)
        if isinstance(val, (int, float, bool)) and not isinstance(val, str):
            return val
    return _eval_simple_static_str(
        node, const_env, aliases=aliases, static_containers=static_containers,
        allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed, depth=depth,
    )


def _eval_simple_static_str(
    node: Optional[ast.AST],
    const_env: Dict[str, Any],
    *,
    aliases: Optional[Dict[str, str]] = None,
    static_containers: Optional[Dict[str, ast.AST]] = None,
    allow_os_temp: bool = True,
    base_cwd: Optional[str] = None,
    shadowed: frozenset[str] = frozenset(),
    depth: int = 0,
) -> Optional[str]:
    """线性复杂度常量路径字符串折叠（零笛卡尔积爆炸，支持字面量、顶层常量、Path 链式方法与标准临时目录）。"""
    if node is None or depth > 16:
        return None
    alias_map = aliases or {}
    containers = static_containers or {}
    kw_pass = dict(
        aliases=alias_map, static_containers=containers, allow_os_temp=allow_os_temp,
        base_cwd=base_cwd, shadowed=shadowed, depth=depth + 1,
    )
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in shadowed:
            return None
        val = const_env.get(node.id)
        return val if isinstance(val, str) else None
    if isinstance(node, ast.JoinedStr):
        parts: List[str] = []
        origins: List[Any] = []
        for val in node.values:
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                parts.append(val.value)
            elif isinstance(val, ast.FormattedValue):
                is_range_tok = (
                    isinstance(val.value, ast.Name)
                    and val.value.id not in shadowed
                    and const_env.get(val.value.id) is _RANGE_INT
                )
                sub = 0 if is_range_tok else _eval_simple_static_scalar(val.value, const_env, **kw_pass)
                if sub is None:
                    return None
                fmt_s = ""
                if val.format_spec is not None:
                    fs = _eval_simple_static_str(val.format_spec, const_env, **kw_pass)
                    if fs is None:
                        return None
                    fmt_s = fs
                if is_range_tok and fmt_s.strip().endswith("c"):
                    return None
                try:
                    if val.conversion == 114:
                        sub_conv: Any = repr(sub)
                    elif val.conversion == 115:
                        sub_conv = str(sub)
                    elif val.conversion == 97:
                        sub_conv = ascii(sub)
                    else:
                        sub_conv = sub
                    parts.append(format(sub_conv, fmt_s) if fmt_s else str(sub_conv))
                except (ValueError, TypeError):
                    return None
                origins.append(sub)
            else:
                return None
        return _wrap_temp_str("".join(parts), *origins)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
        left = _eval_simple_static_str(node.left, const_env, **kw_pass)
        right = _eval_simple_static_str(node.right, const_env, **kw_pass)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return _wrap_temp_str(left + right, left, right)
        joined = _join_ast_path_parts([left, right])
        return _wrap_temp_str(joined, left) if not _is_anchored_path_str(right) else _wrap_temp_str(joined, right)
    if isinstance(node, ast.Call):
        if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
            return None
        qname = _resolve_qualname_with_aliases(node.func, alias_map, shadowed=shadowed)
        if qname in ("re.sub", "sub") and len(node.args) == 3 and not node.keywords:
            pat_s = _eval_simple_static_str(node.args[0], const_env, **kw_pass)
            repl_s = _eval_simple_static_str(node.args[1], const_env, **kw_pass)
            if pat_s in (r"[^A-Za-z0-9_-]", r"[^A-Za-z0-9_-]+") and repl_s in ("_", "-", ""):
                return "_safe_id_"
        if qname in ("Path.home", "pathlib.Path.home") and not node.args and not node.keywords:
            return str(Path.home())
        if qname in ("Path.cwd", "pathlib.Path.cwd", "os.getcwd", "getcwd") and not node.args and not node.keywords:
            return base_cwd or "."
        if qname in (
            "Path", "pathlib.Path", "PurePath", "pathlib.PurePath",
            "PurePosixPath", "pathlib.PurePosixPath", "PureWindowsPath", "pathlib.PureWindowsPath",
            "str", "os.fspath",
        ):
            if not node.args and not node.keywords:
                return "."
            if node.keywords:
                return None
            segs = []
            for arg in node.args:
                s = _eval_simple_static_str(arg, const_env, **kw_pass)
                if s is None:
                    return None
                segs.append(s)
            joined = _join_ast_path_parts(segs)
            anchor_origin = segs[0]
            for seg in segs[1:]:
                if _is_anchored_path_str(seg):
                    anchor_origin = seg
            return _wrap_temp_str(joined, anchor_origin)
        if qname in ("os.path.join", "posixpath.join", "ntpath.join") and node.args and not node.keywords:
            segs = []
            for arg in node.args:
                s = _eval_simple_static_str(arg, const_env, **kw_pass)
                if s is None:
                    return None
                segs.append(s)
            joined = _join_ast_path_parts(segs)
            anchor_origin = segs[0]
            for seg in segs[1:]:
                if _is_anchored_path_str(seg):
                    anchor_origin = seg
            return _wrap_temp_str(joined, anchor_origin)
        if qname in ("os.path.expanduser", "expanduser") and len(node.args) == 1 and not node.keywords:
            s = _eval_simple_static_str(node.args[0], const_env, **kw_pass)
            return _wrap_temp_str(os.path.expanduser(s), s) if s is not None else None
        if qname in ("os.path.abspath", "abspath", "os.path.realpath", "realpath") and len(node.args) == 1 and not node.keywords:
            s = _eval_simple_static_str(node.args[0], const_env, **kw_pass)
            if s is None:
                return None
            rp = _resolve_nearest_existing(s, base_cwd, from_shell=False)
            res_s = str(rp) if rp is not None else _normalize_cross_env_lexical(s, base_cwd, from_shell=False)
            return _wrap_temp_str(res_s, s)
        if qname in (
            "tempfile.mkdtemp", "mkdtemp",
            "tempfile.TemporaryDirectory", "TemporaryDirectory",
            "tempfile.gettempdir", "gettempdir",
        ):
            is_gettemp = qname.endswith("gettempdir")
            if is_gettemp:
                return _TempAnchoredStr(tempfile.gettempdir())
            for kw in node.keywords:
                if kw.arg == "dir" and not (isinstance(kw.value, ast.Constant) and kw.value.value is None):
                    return _eval_simple_static_str(kw.value, const_env, **kw_pass)
            if len(node.args) >= 3 and not (isinstance(node.args[2], ast.Constant) and node.args[2].value is None):
                return _eval_simple_static_str(node.args[2], const_env, **kw_pass)
            return _TempAnchoredStr(tempfile.gettempdir())
        if isinstance(node.func, ast.Attribute) and not node.keywords:
            m_attr = node.func.attr
            if (
                m_attr == "get"
                and 1 <= len(node.args) <= 2
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id not in shadowed
                and isinstance(containers.get(node.func.value.id), ast.Dict)
            ):
                k_lookup = _eval_simple_static_str(node.args[0], const_env, **kw_pass)
                if k_lookup is not None:
                    d_ast = containers[node.func.value.id]
                    found_v: Optional[ast.AST] = None
                    unknown_k = False
                    for dk, dv in zip(d_ast.keys, d_ast.values):
                        if dk is None:
                            unknown_k = True
                            break
                        dks = _eval_simple_static_str(dk, const_env, **kw_pass)
                        if dks is None:
                            unknown_k = True
                            break
                        if dks == k_lookup:
                            found_v = dv
                    if not unknown_k:
                        if found_v is not None:
                            return _eval_simple_static_str(found_v, const_env, **kw_pass)
                        if len(node.args) == 2:
                            return _eval_simple_static_str(node.args[1], const_env, **kw_pass)
                        return None
            recv_s = _eval_simple_static_str(node.func.value, const_env, **kw_pass)
            if recv_s is not None:
                if m_attr == "joinpath":
                    segs = [recv_s]
                    anchor_origin: Any = recv_s
                    for arg in node.args:
                        s = _eval_simple_static_str(arg, const_env, **kw_pass)
                        if s is None:
                            return None
                        segs.append(s)
                        if _is_anchored_path_str(s):
                            anchor_origin = s
                    return _wrap_temp_str(_join_ast_path_parts(segs), anchor_origin)
                if m_attr == "as_posix" and not node.args:
                    return _wrap_temp_str(recv_s.replace("\\", "/"), recv_s)
                if m_attr == "expanduser" and not node.args:
                    return _wrap_temp_str(os.path.expanduser(recv_s), recv_s)
                if m_attr in ("resolve", "absolute") and not node.args:
                    rp = _resolve_nearest_existing(recv_s, base_cwd, from_shell=False)
                    res_s = str(rp) if rp is not None else _normalize_cross_env_lexical(recv_s, base_cwd, from_shell=False)
                    return _wrap_temp_str(res_s, recv_s)
                if m_attr == "as_uri" and not node.args:
                    posix_p = recv_s.replace("\\", "/")
                    if not _is_anchored_path_str(posix_p):
                        rp = _resolve_nearest_existing(recv_s, base_cwd, from_shell=False)
                        posix_p = (str(rp) if rp is not None else _normalize_cross_env_lexical(recv_s, base_cwd, from_shell=False)).replace("\\", "/")
                    return "file:///" + posix_p.lstrip("/")
                if m_attr == "with_name" and len(node.args) == 1:
                    new_n = _eval_simple_static_str(node.args[0], const_env, **kw_pass)
                    if not new_n or "/" in new_n or "\\" in new_n or new_n in (".", ".."):
                        return None
                    par_s = _eval_simple_static_str(
                        ast.Attribute(value=ast.Constant(value=str(recv_s)), attr="parent", ctx=ast.Load()),
                        const_env, **kw_pass,
                    )
                    return _wrap_temp_str(_join_ast_path_parts([par_s, new_n]), recv_s) if par_s else None
                if m_attr == "with_suffix" and len(node.args) == 1:
                    suf = _eval_simple_static_str(node.args[0], const_env, **kw_pass)
                    if suf is None or (suf and not suf.startswith(".")):
                        return None
                    return _wrap_temp_str(str(Path(recv_s).with_suffix(suf)), recv_s)
                if m_attr == "join" and len(node.args) == 1:
                    seq_n = node.args[0]
                    if isinstance(seq_n, ast.Name) and seq_n.id not in shadowed:
                        seq_n = containers.get(seq_n.id, seq_n)
                    if isinstance(seq_n, (ast.List, ast.Tuple)) and len(seq_n.elts) <= 64:
                        j_parts: List[str] = []
                        for elt in seq_n.elts:
                            es = _eval_simple_static_str(elt, const_env, **kw_pass)
                            if es is None:
                                return None
                            j_parts.append(es)
                        return _wrap_temp_str(recv_s.join(j_parts), recv_s, *j_parts)
    if isinstance(node, ast.Attribute):
        qattr = _resolve_qualname_with_aliases(node, alias_map)
        if qattr == "sys.executable":
            return "python3"
        if node.attr == "parent":
            base_s = _eval_simple_static_str(node.value, const_env, **kw_pass)
            if base_s is not None:
                trimmed = base_s.rstrip("/\\")
                if not trimmed or trimmed in (".", "~"):
                    return ".."
                if trimmed == ".." or trimmed.endswith(("/..", "\\..")):
                    return trimmed + "/.."
                if re.fullmatch(r"[A-Za-z]:", trimmed):
                    return _wrap_temp_str(trimmed + "/", base_s)
                par = str(Path(trimmed).parent)
                return _wrap_temp_str(par, base_s)
        if node.attr in ("name", "stem"):
            base_s = _eval_simple_static_str(node.value, const_env, **kw_pass)
            if base_s is not None:
                trimmed = base_s.rstrip("/\\")
                raw_tail = trimmed.replace("\\", "/").rsplit("/", 1)[-1]
                if raw_tail in ("", ".", ".."):
                    return raw_tail
                return Path(raw_tail).name if node.attr == "name" else Path(raw_tail).stem
    return None


def _eval_static_str_candidates(
    node: Optional[ast.AST],
    const_env: Dict[str, Any],
    *,
    aliases: Optional[Dict[str, str]] = None,
    static_containers: Optional[Dict[str, ast.AST]] = None,
    allow_os_temp: bool = True,
    base_cwd: Optional[str] = None,
    shadowed: frozenset[str] = frozenset(),
) -> Optional[List[str]]:
    if isinstance(node, ast.IfExp):
        left = _eval_static_str_candidates(
            node.body, const_env, aliases=aliases, static_containers=static_containers,
            allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed,
        )
        right = _eval_static_str_candidates(
            node.orelse, const_env, aliases=aliases, static_containers=static_containers,
            allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed,
        )
        if not left or not right or len(left) + len(right) > 4:
            return None
        out = list(left)
        for r in right:
            if r not in out:
                out.append(r)
        return out
    if isinstance(node, ast.Name):
        if node.id in shadowed:
            return None
        val = const_env.get(node.id)
        if isinstance(val, tuple) and val and all(isinstance(x, str) for x in val) and len(val) <= 4:
            return list(val)
    single = _eval_simple_static_str(
        node, const_env, aliases=aliases, static_containers=static_containers,
        allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed,
    )
    return [single] if single is not None else None


def _ast_call_qualname(func: ast.AST) -> str:
    parts: List[str] = []
    cur = func
    depth = 0
    while isinstance(cur, ast.Attribute) and depth < 6:
        parts.append(cur.attr)
        cur = cur.value
        depth += 1
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    if (
        isinstance(cur, ast.Call)
        and len(cur.args) >= 1
        and isinstance(cur.args[0], ast.Constant)
        and isinstance(cur.args[0].value, str)
    ):
        imp_fn = _ast_call_qualname(cur.func)
        if imp_fn in ("__import__", "builtins.__import__", "importlib.import_module", "import_module"):
            parts.append(cur.args[0].value)
            return ".".join(reversed(parts))
    return parts[0] if len(parts) == 1 else ""


def _collect_bound_names_in_target(target: ast.AST) -> List[str]:
    names: List[str] = []
    for n in ast.walk(target):
        if isinstance(n, ast.Name):
            names.append(n.id)
    return names


def _collect_top_level_const_env(
    tree: ast.Module,
    *,
    allow_os_temp: bool,
    base_cwd: Optional[str] = None,
    prebound_containers: Optional[Dict[str, ast.AST]] = None,
) -> Tuple[Dict[str, Any], Dict[str, str], Dict[str, ast.AST], bool]:
    """线性扫描顶层单次常量赋值（字符串/数值/静态字典/序列）与模块别名；循环或分支重赋值即失效。"""
    const_env: Dict[str, Any] = {}
    aliases: Dict[str, str] = {}
    static_containers: Dict[str, ast.AST] = dict(prebound_containers or {})
    has_star_import = False
    top_assign_ids: set[int] = set()
    seen_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                if alias.name == "*":
                    has_star_import = True
                else:
                    aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"

    def _bind_top_name(name: str, val_node: ast.AST) -> None:
        if name in seen_names:
            const_env[name] = None
            aliases.pop(name, None)
            static_containers.pop(name, None)
            return
        seen_names.add(name)
        s_val = _eval_simple_static_scalar(
            val_node, const_env, aliases=aliases, static_containers=static_containers,
            allow_os_temp=allow_os_temp, base_cwd=base_cwd,
        )
        if s_val is not None:
            const_env[name] = s_val
            return
        if isinstance(val_node, (ast.Attribute, ast.Name)) and _resolve_qualname_with_aliases(val_node, aliases) in (
            "os.O_RDONLY", "O_RDONLY", "posix.O_RDONLY", "nt.O_RDONLY",
        ):
            const_env[name] = 0
            return
        if isinstance(val_node, (ast.Dict, ast.Tuple, ast.List)):
            static_containers[name] = val_node
        const_env[name] = None
        ref_q = _resolve_qualname_with_aliases(val_node, aliases) if isinstance(val_node, (ast.Name, ast.Attribute)) else ""
        if ref_q:
            aliases[name] = ref_q

    def _invalidate(nm: str) -> None:
        seen_names.add(nm)
        const_env[nm] = None
        aliases.pop(nm, None)
        static_containers.pop(nm, None)

    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            top_assign_ids.add(id(stmt))
            tgt = stmt.targets[0]
            if isinstance(tgt, ast.Name):
                _bind_top_name(tgt.id, stmt.value)
            elif isinstance(tgt, (ast.Tuple, ast.List)) and isinstance(stmt.value, (ast.Tuple, ast.List)) and len(tgt.elts) == len(stmt.value.elts):
                for t_el, v_el in zip(tgt.elts, stmt.value.elts):
                    if isinstance(t_el, ast.Name):
                        _bind_top_name(t_el.id, v_el)
                    else:
                        for bn in _collect_bound_names_in_target(t_el):
                            _invalidate(bn)
            else:
                for bn in _collect_bound_names_in_target(tgt):
                    _invalidate(bn)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            top_assign_ids.add(id(stmt))
            _bind_top_name(stmt.target.id, stmt.value)
        elif isinstance(stmt, ast.With):
            for item in stmt.items:
                if isinstance(item.optional_vars, ast.Name):
                    _bind_top_name(item.optional_vars.id, item.context_expr)
        elif (
            isinstance(stmt, ast.If)
            and len(stmt.body) == 1
            and len(stmt.orelse) == 1
            and isinstance(stmt.body[0], ast.Assign)
            and isinstance(stmt.orelse[0], ast.Assign)
            and len(stmt.body[0].targets) == 1
            and len(stmt.orelse[0].targets) == 1
            and isinstance(stmt.body[0].targets[0], ast.Name)
            and isinstance(stmt.orelse[0].targets[0], ast.Name)
            and stmt.body[0].targets[0].id == stmt.orelse[0].targets[0].id
        ):
            br_name = stmt.body[0].targets[0].id
            s_a = _eval_simple_static_str(
                stmt.body[0].value, const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd
            )
            s_b = _eval_simple_static_str(
                stmt.orelse[0].value, const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd
            )
            if br_name not in seen_names and s_a is not None and s_b is not None:
                seen_names.add(br_name)
                top_assign_ids.add(id(stmt.body[0]))
                top_assign_ids.add(id(stmt.orelse[0]))
                const_env[br_name] = (s_a,) if s_a == s_b else (s_a, s_b)

        elif (
            isinstance(stmt, ast.For)
            and isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and _resolve_qualname_with_aliases(stmt.iter.func, aliases) in ("range", "builtins.range")
        ):
            rng_var = stmt.target.id
            if rng_var not in seen_names:
                seen_names.add(rng_var)
                const_env[rng_var] = _RANGE_INT

    # 非顶层赋值、容器原地变异、for 循环、with/except/match 捕获对外层同名绑定失效
    top_with_vars = {
        id(item.optional_vars)
        for stmt in tree.body if isinstance(stmt, ast.With)
        for item in stmt.items if isinstance(item.optional_vars, ast.Name)
    }
    top_range_fors = {
        id(stmt)
        for stmt in tree.body
        if isinstance(stmt, ast.For)
        and isinstance(stmt.target, ast.Name)
        and isinstance(stmt.iter, ast.Call)
        and _resolve_qualname_with_aliases(stmt.iter.func, aliases) in ("range", "builtins.range")
    }

    _CONTAINER_MUT_METHODS = frozenset({
        "update", "pop", "popitem", "clear", "setdefault",
        "append", "extend", "insert", "remove", "reverse", "sort",
    })

    def _scan_outer_mutations(node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            # 仅检查函数装饰器/默认参数及推导式首项 iter 中的海象赋值，不把局部形参或推导式变量泄漏到外层
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in node.decorator_list:
                    _scan_outer_mutations(dec)
                for d in (*node.args.defaults, *(x for x in node.args.kw_defaults if x is not None)):
                    _scan_outer_mutations(d)
            elif isinstance(node, ast.Lambda):
                for d in (*node.args.defaults, *(x for x in node.args.kw_defaults if x is not None)):
                    _scan_outer_mutations(d)
            else:
                if node.generators:
                    _scan_outer_mutations(node.generators[0].iter)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _CONTAINER_MUT_METHODS:
            if isinstance(node.func.value, ast.Name):
                static_containers.pop(node.func.value.id, None)
        if isinstance(node, ast.Delete):
            for t in node.targets:
                for bn in _collect_bound_names_in_target(t):
                    _invalidate(bn)
        if isinstance(node, ast.Assign) and id(node) not in top_assign_ids:
            for t in node.targets:
                for bn in _collect_bound_names_in_target(t):
                    _invalidate(bn)
        elif isinstance(node, ast.AnnAssign) and id(node) not in top_assign_ids:
            for bn in _collect_bound_names_in_target(node.target):
                _invalidate(bn)
        elif isinstance(node, (ast.AugAssign, ast.NamedExpr)):
            for bn in _collect_bound_names_in_target(node.target):
                _invalidate(bn)
        elif isinstance(node, (ast.For, ast.AsyncFor)) and id(node) not in top_range_fors:
            for bn in _collect_bound_names_in_target(node.target):
                _invalidate(bn)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None and id(node.optional_vars) not in top_with_vars:
            for bn in _collect_bound_names_in_target(node.optional_vars):
                _invalidate(bn)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            _invalidate(node.name)
        elif hasattr(ast, "MatchAs") and isinstance(node, ast.MatchAs) and node.name:
            _invalidate(node.name)
        elif hasattr(ast, "MatchStar") and isinstance(node, ast.MatchStar) and node.name:
            _invalidate(node.name)
        elif hasattr(ast, "MatchMapping") and isinstance(node, ast.MatchMapping) and node.rest:
            _invalidate(node.rest)
        for child in ast.iter_child_nodes(node):
            _scan_outer_mutations(child)

    _scan_outer_mutations(tree)
    return const_env, aliases, static_containers, has_star_import


def _iter_active_calls_with_shadow(tree: ast.Module) -> List[Tuple[ast.Call, frozenset[str], bool]]:
    """按词法作用域收集可达调用节点：(call_node, shadowed_names, inside_branch_or_func)。跳过完全未被引用的顶层死函数体。"""
    top_func_defs = {
        stmt.name: stmt
        for stmt in tree.body
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    referenced_outside_self: set[str] = set()
    for stmt in tree.body:
        own_name = stmt.name if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in stmt.decorator_list:
                for n in ast.walk(dec):
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                        referenced_outside_self.add(n.id)
            for d in (*stmt.args.defaults, *(x for x in stmt.args.kw_defaults if x is not None)):
                for n in ast.walk(d):
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                        referenced_outside_self.add(n.id)
            for sub in stmt.body:
                for n in ast.walk(sub):
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id != own_name:
                        referenced_outside_self.add(n.id)
        else:
            for n in ast.walk(stmt):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                    referenced_outside_self.add(n.id)

    calls: List[Tuple[ast.Call, frozenset[str], bool]] = []

    def _func_local_names(fn_node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> set[str]:
        loc: set[str] = set()
        for arg_list in (fn_node.args.posonlyargs, fn_node.args.args, fn_node.args.kwonlyargs):
            for a in arg_list:
                loc.add(a.arg)
        if fn_node.args.vararg:
            loc.add(fn_node.args.vararg.arg)
        if fn_node.args.kwarg:
            loc.add(fn_node.args.kwarg.arg)
        body_nodes = [fn_node.body] if isinstance(fn_node, ast.Lambda) else fn_node.body
        for sub in body_nodes:
            for n in ast.walk(sub):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                    loc.add(n.id)
                elif isinstance(n, ast.ExceptHandler) and n.name:
                    loc.add(n.name)
        return loc

    def _visit(node: ast.AST, shadowed: frozenset[str], branched: bool, *, top_level_stmt: bool = False) -> None:
        if isinstance(node, ast.Call):
            calls.append((node, shadowed, branched))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                _visit(dec, shadowed, branched)
            for d in (*node.args.defaults, *(x for x in node.args.kw_defaults if x is not None)):
                _visit(d, shadowed, branched)
            if top_level_stmt and node.name in top_func_defs and node.name not in referenced_outside_self:
                return
            fn_shadow = shadowed | _func_local_names(node)
            for sub in node.body:
                _visit(sub, fn_shadow, True)
            return
        if isinstance(node, ast.Lambda):
            for d in (*node.args.defaults, *(x for x in node.args.kw_defaults if x is not None)):
                _visit(d, shadowed, branched)
            _visit(node.body, shadowed | _func_local_names(node), True)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            cur_sh = shadowed
            for gen in node.generators:
                _visit(gen.iter, cur_sh, True)
                cur_sh = cur_sh | frozenset(_collect_bound_names_in_target(gen.target))
                for cond in gen.ifs:
                    _visit(cond, cur_sh, True)
            if isinstance(node, ast.DictComp):
                _visit(node.key, cur_sh, True)
                _visit(node.value, cur_sh, True)
            else:
                _visit(node.elt, cur_sh, True)
            return
        next_branched = branched or isinstance(
            node, (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.ClassDef)
        )
        for child in ast.iter_child_nodes(node):
            _visit(child, shadowed, next_branched)

    for top_s in tree.body:
        _visit(top_s, frozenset(), False, top_level_stmt=True)
    return calls


def _resolve_qualname_with_aliases(func: ast.AST, aliases: Dict[str, str], shadowed: frozenset[str] = frozenset()) -> str:
    raw = _ast_call_qualname(func)
    if not raw:
        return ""
    head, sep, tail = raw.partition(".")
    if head in shadowed:
        return ""
    if head in aliases:
        mapped = aliases[head]
        return f"{mapped}.{tail}" if sep else mapped
    return raw


def _ast_arg_by_pos_or_kw(call: ast.Call, pos: int, kw_names: Tuple[str, ...]) -> Optional[ast.AST]:
    if pos < len(call.args):
        return call.args[pos]
    for kw in call.keywords:
        if kw.arg in kw_names:
            return kw.value
    return None


def _is_obviously_string_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr in ("strip", "lstrip", "rstrip", "lower", "upper", "replace", "join", "format", "decode"):
            return True
    return False


def _is_safe_readonly_git_argv(
    elts: List[ast.AST],
    const_env: Dict[str, Any],
    aliases: Dict[str, str],
    allow_os_temp: bool,
    *,
    base_cwd: Optional[str] = None,
    shadowed: frozenset[str] = frozenset(),
) -> bool:
    """允许 subprocess(['git', '--no-pager', 'show', f'HEAD:{rel}']) 等只读 Git 查询含动态版本参数。"""
    if len(elts) < 2:
        return False
    first = _eval_simple_static_str(
        elts[0], const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed
    )
    if not first or Path(first.replace("\\", "/")).name.lower() not in ("git", "git.exe"):
        return False
    static_prefix: List[str] = []
    for elt in elts[1:]:
        sv = _eval_simple_static_str(
            elt, const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed
        )
        if sv is None:
            break
        static_prefix.append(sv)
    subcmd = ""
    i = 0
    while i < len(static_prefix):
        tok = static_prefix[i]
        low = tok.lower()
        if low in ("--work-tree", "--git-dir", "-c", "-C"):
            return False
        if low.startswith(("--work-tree=", "--git-dir=", "-c", "-C")):
            return False
        if not tok.startswith("-"):
            subcmd = low
            break
        i += 1
    if subcmd not in _shell_lex.READONLY_GIT_SUBCOMMANDS:
        return False
    if not _shell_lex.parse_readonly_git_prefix(["git", *static_prefix])[0]:
        return False
    saw_ddash = False
    for elt in elts[1:]:
        sv = _eval_simple_static_str(
            elt, const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed
        )
        if sv == "--":
            saw_ddash = True
            continue
        if sv is None:
            if not saw_ddash and isinstance(elt, ast.JoinedStr) and elt.values:
                first_piece = elt.values[0]
                if isinstance(first_piece, ast.Constant) and isinstance(first_piece.value, str) and first_piece.value.startswith("-"):
                    return False
                if not isinstance(first_piece, ast.Constant):
                    return False
            elif not saw_ddash:
                return False
            continue
        if not saw_ddash:
            if subcmd == "grep" and (
                sv == "-O"
                or sv.startswith("--open-files-in-pager")
                or (sv.startswith("-") and not sv.startswith("--") and "O" in sv[1:])
            ):
                return False
            if sv in ("-o", "--output") or sv.startswith(("--output=", "-o")):
                if subcmd not in ("ls-files", "grep") or sv.startswith("--output"):
                    return False
    return True


_HARNESS_RUN = ast.dump(ast.parse(
    "def run(cmd, **kw):\n"
    "    return subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', **kw)"
).body[0])
_HARNESS_GATE_ARGV = ast.dump(ast.parse(
    "[sys.executable, '-B', '-X', 'utf8', str(cli / script), *map(str, args)]", mode="eval",
).body)
_HARNESS_GIT_ARGV = ast.dump(ast.parse("['git', '-C', str(g), *args]", mode="eval").body)


def _verified_harness_run(
    tree: ast.Module, const_env: dict, aliases: dict, base_cwd: Optional[str], allow_os_temp: bool,
    target_allowed,
) -> Optional[ast.Call]:
    """仅为已逐一绑定到受控输入的直接调用返回 subprocess 节点，其他节点继续常规扫描。"""
    defs = {stmt.name: stmt for stmt in tree.body if isinstance(stmt, ast.FunctionDef)}
    run, gate = defs.get("run"), defs.get("gate")
    if not run or not gate or not base_cwd or ast.dump(run) != _HARNESS_RUN:
        return None

    bindings = ("run", "gate", "git", "sys", "subprocess", "str", "map")
    parent = {child: stmt for stmt in ast.walk(tree) for child in ast.iter_child_nodes(stmt)}
    verified = run.body[0].value
    if any(isinstance(node, ast.Call) and node is not verified
           and _resolve_qualname_with_aliases(node.func, aliases).startswith("subprocess.")
           for node in parent):
        return None
    if any(
        (isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)) and node.id in bindings)
        or (isinstance(node, ast.arg) and node.arg in bindings)
        or (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in bindings
            and defs.get(node.name) is not node)
        or (isinstance(node, (ast.Global, ast.Nonlocal)) and set(node.names).intersection((*bindings, "cli", "g")))
        for node in parent
    ):
        return None
    if aliases.get("sys") != "sys" or aliases.get("subprocess") != "subprocess":
        return None
    if any(name in aliases for name in ("str", "map", "run", "gate", "git")):
        return None
    cli = const_env.get("cli")
    expected_cli = posixpath.join(base_cwd.replace("\\", "/"), "template/user-guard/skills/cae-harness/scripts")
    if not isinstance(cli, str) or _normalize_cross_env_lexical(cli) != _normalize_cross_env_lexical(expected_cli):
        return None
    if not target_allowed(cli):
        return None

    def plain_args(fn, names, vararg=None):
        a = fn.args
        return (not fn.decorator_list and not a.posonlyargs and not a.kwonlyargs and not a.defaults
                and a.kwarg is None and [arg.arg for arg in a.args] == names
                and (a.vararg.arg if a.vararg else None) == vararg)

    if not plain_args(gate, ["script", "args"]):
        return None
    git = defs.get("git")
    if git and not plain_args(git, [], "args"):
        return None
    constructors = {}
    for fn, argv, locals_ in ((gate, _HARNESS_GATE_ARGV, {"script", "args", "cli"}),
                              (git, _HARNESS_GIT_ARGV, {"args", "g"})):
        if fn is None:
            continue
        calls = []
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)) and node.id in locals_:
                return None
            if isinstance(node, ast.FunctionDef) and node is not fn:
                return None
            if isinstance(node, ast.Call) and _ast_call_qualname(node.func) == "run":
                calls.append(node)
        if (len(calls) != 1 or not isinstance(fn.body[0], (ast.Assign, ast.Return))
                or fn.body[0].value is not calls[0] or calls[0].keywords or len(calls[0].args) != 1
                or ast.dump(calls[0].args[0]) != argv):
            return None
        constructors[calls[0]] = fn
    # 只识别直接调用，拒绝别名传递、额外包装器和不透明参数。
    observed = False
    for name, call in parent.items():
        if not isinstance(name, ast.Name) or name.id not in ("run", "gate", "git"):
            continue
        if not isinstance(call, ast.Call) or call.func is not name or call.keywords:
            return None
        if name.id == "run":
            if call not in constructors:
                return None
            continue
        # 此处的实参只使用模块顶层或直接 with 块的已核验绑定。
        statement = parent.get(call)
        if not isinstance(statement, (ast.Expr, ast.Assign)):
            return None
        scope = parent.get(statement)
        if scope is not tree and not (isinstance(scope, ast.With) and parent.get(scope) is tree):
            return None
        if name.id == "git":
            if git is None or not isinstance(const_env.get("g"), _TempAnchoredStr) or not target_allowed(const_env["g"]):
                return None
            values = [arg.value for arg in call.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
            if len(values) != len(call.args):
                return None
            while len(values) >= 2 and values[0] == "-c" and re.fullmatch(
                r"(?:user\.(?:name|email)=[\w .@+-]+|commit\.gpgsign=false)", values[1], re.IGNORECASE,
            ):
                values = values[2:]
            if values not in (["init", "-q"], ["add", "."]) and not (
                len(values) == 3 and values[:2] == ["commit", "-qm"] and not values[2].startswith("-")
            ):
                return None
            continue
        if (len(call.args) != 2 or not isinstance(call.args[0], ast.Constant)
                or not isinstance(call.args[1], (ast.List, ast.Tuple))):
            return None
        entry = call.args[0].value
        subcmd = {"cae_harness.py": "check-grounding", "coverage_gate.py": "check"}.get(entry)
        args = call.args[1].elts
        if not subcmd or not args or not isinstance(args[0], ast.Constant) or args[0].value != subcmd:
            return None
        it = iter(args[1:])
        for flag in it:
            if not isinstance(flag, ast.Constant) or not isinstance(flag.value, str):
                return None
            if flag.value in ("--strict", "--doc-hygiene", "--require-lock"):
                continue
            if flag.value == "--diff-ref":
                ref = next(it, None)
                if not isinstance(ref, ast.Constant) or ref.value != "HEAD":
                    return None
                continue
            if flag.value not in ("--target", "--root", "--spec", "--before", "--lock-file"):
                return None
            val = _eval_simple_static_str(next(it, None), const_env, aliases=aliases,
                                          allow_os_temp=allow_os_temp, base_cwd=base_cwd)
            if val is None or not target_allowed(val) or _extract_remote_unc_from_str(val):
                return None
        observed = True
    return verified if observed else None


def _scan_inline_python_code(
    py_code: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str] | _BoundaryRoots,
    allowed_resolved_keys: List[str],
    allow_os_temp: bool,
    depth: int = 0,
    wsl_distribution: Optional[str] = None,
    *,
    tree: Optional[ast.AST] = None,
    allow_dynamic_unresolved: bool = False,
    prebound_containers: Optional[Dict[str, ast.AST]] = None,
) -> Optional[Tuple[str, str, str]]:
    """轻量确定性内联 Python 检查：放行纯只读单行脚本，精准阻断字面量越界/UNC/硬锁目录，对不透明动态写脚本请求确认。"""
    if depth > MAX_WRAPPER_DEPTH:
        return "内联 Python 子进程嵌套层数超限", "<NESTED_DEPTH_EXCEEDED>", _compact_snippet(py_code or "python -c")
    if not py_code or not py_code.strip():
        return None
    if _UNCLOSED_INLINE_PY_SENTINEL in py_code:
        clean = py_code.replace(_UNCLOSED_INLINE_PY_SENTINEL, "")
        return "未闭合引号的内联 Python 命令", "<UNCLOSED_QUOTE>", _compact_snippet(clean or "python -c")

    has_raw_nul = "\x00" in py_code
    clean_code = (py_code.split("\x00", 1)[0] if has_raw_nul else py_code).lstrip()
    roots = allowed_norm_keys if isinstance(allowed_norm_keys, _BoundaryRoots) else _BoundaryRoots(allowed_norm_keys, set())

    candidates = [clean_code]
    if '\\"' in clean_code or "\\'" in clean_code or "\\n" in clean_code:
        cand_unesc = clean_code.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")
        if cand_unesc not in candidates:
            candidates.append(cand_unesc)
    if re.search(r"[A-Za-z]:\\", clean_code):
        cand_win = re.sub(r"\\(?!['\"])", r"\\\\", clean_code)
        if cand_win not in candidates:
            candidates.append(cand_win)

    used_src = clean_code
    parsed = tree
    saw_recursion_error = False
    if parsed is None:
        for cand_src in candidates:
            if not cand_src:
                continue
            try:
                parsed = ast.parse(cand_src)
                used_src = cand_src
                break
            except RecursionError:
                saw_recursion_error = True
                break
            except (SyntaxError, ValueError):
                continue

    if saw_recursion_error:
        return "内联 Python 语法树嵌套深度超出静态审查上限", "<AST_RECURSION_LIMIT>", _compact_snippet(used_src)
    if _CONVERSATION_DELETE_RPC_RE.search(used_src) and re.search(
        r"\b(?:urlopen|Request|request|post|send|connect|http\.client|requests|httpx|aiohttp)\b", used_src
    ):
        return (
            "调用本地会话删除接口 (ConversationService/DeleteConversation)",
            "<CONVERSATION_DELETE_RPC>",
            _compact_snippet(used_src),
        )

    if parsed is None:
        matched_any_pair = False
        for label, pat in _PY_FALLBACK_PAIRS:
            for m in pat.finditer(used_src):
                matched_any_pair = True
                cand = m.group(1).strip("\"'")
                if not _is_write_target_allowed(
                    cand, base_cwd, allowed_norm_keys, allowed_resolved_keys,
                    allow_os_temp, wsl_distribution, from_shell=False,
                ):
                    return label, cand, _compact_snippet(m.group(0))
        if has_raw_nul:
            return "内联 Python 含空字节无法静态确证安全", "<NUL_BYTE>", _compact_snippet(py_code.replace("\x00", "\\x00"))
        if not matched_any_pair and not allow_dynamic_unresolved and _PY_OPAQUE_MUTATION_HINT_RE.search(used_src):
            return "内联 Python 含未展开语法与潜在写操作", "<DYNAMIC_UNRESOLVED>", _compact_snippet(used_src)
        return None

    if not isinstance(parsed, ast.Module):
        return None
    # TemporaryDirectory 的直线块可沿用现有常量与重复绑定检查，仅展开绑定视图。
    binding_stmts = []
    for stmt in parsed.body:
        if isinstance(stmt, ast.With) and len(stmt.items) == 1:
            item = stmt.items[0]
            if (isinstance(item.optional_vars, ast.Name) and isinstance(item.context_expr, ast.Call)
                    and _ast_call_qualname(item.context_expr.func) == "tempfile.TemporaryDirectory"):
                binding_stmts.append(ast.Assign(targets=[item.optional_vars], value=item.context_expr))
                binding_stmts.extend(stmt.body)
                continue
        binding_stmts.append(stmt)
    const_env, aliases, static_containers, has_star_import = _collect_top_level_const_env(
        ast.Module(body=binding_stmts, type_ignores=[]), allow_os_temp=allow_os_temp,
        base_cwd=base_cwd, prebound_containers=prebound_containers,
    )
    if has_star_import and not allow_dynamic_unresolved:
        return "内联 Python 含通配星号导入 (from ... import *) 无法静态核验", "<DYNAMIC_UNRESOLVED>", _compact_snippet(used_src)

    # 1) 扫描全部字符串常量：拦截跨机 UNC 与人工硬锁策略目录触碰
    for node in ast.walk(parsed):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value:
            prose = _looks_like_latex_text(node.value) and not node.value.lstrip().startswith(("\\\\", "//"))
            unc_hit = _extract_remote_unc_from_str(node.value, prose=prose)
            if unc_hit:
                return "内联 Python 访问跨机网络共享 (UNC)", unc_hit, _compact_snippet(node.value)
            if roots.human_policy_dir and not _root_string_literal(node.value) and _policy_target(
                node.value, base_cwd, roots.human_policy_dir, from_shell=False,
            ):
                return "内联 Python 触碰人工硬锁策略目录", node.value, _compact_snippet(node.value)

    cur_cwds: List[Optional[str]] = [base_cwd]

    def _is_target_ok_across_cwds(cand: str) -> bool:
        if isinstance(cand, _TempAnchoredStr):
            troot = tempfile.gettempdir()
            tnorm = [_normalize_cross_env_lexical(troot, from_shell=False)]
            trp = _resolve_nearest_existing(troot, None, from_shell=False)
            tres = [_normalize_cross_env_lexical(str(trp), from_shell=False)] if trp is not None else tnorm
            troots = _BoundaryRoots(tnorm, roots.protected_state, roots.human_policy_dir)
            if all(
                _is_write_target_allowed(str(cand), c, troots, tres, True, wsl_distribution, from_shell=False)
                for c in cur_cwds
            ):
                return True
        return all(
            _is_write_target_allowed(
                str(cand), c, allowed_norm_keys, allowed_resolved_keys,
                allow_os_temp, wsl_distribution, from_shell=False,
            )
            for c in cur_cwds
        )

    def _check_write_expr(
        label: str,
        expr: Optional[ast.AST],
        call_node: ast.Call,
        shadowed: frozenset[str],
        *,
        allow_extra_kwargs: bool = False,
        expected_pos: Optional[int] = None,
        expected_kw: Tuple[str, ...] = (),
    ) -> Optional[Tuple[str, str, str]]:
        snippet = _compact_snippet(ast.get_source_segment(used_src, call_node) or label)
        has_star = any(isinstance(a, ast.Starred) for a in call_node.args)
        has_kwstar = any(k.arg is None for k in call_node.keywords)
        bound_explicitly = (
            (expected_pos is not None and expected_pos < len(call_node.args) and not any(isinstance(a, ast.Starred) for a in call_node.args[: expected_pos + 1]))
            or any(k.arg in expected_kw for k in call_node.keywords if k.arg is not None)
        )
        if has_star or (has_kwstar and not (allow_extra_kwargs and bound_explicitly)):
            if allow_dynamic_unresolved:
                return None
            return f"{label} [动态解包参数需确认]", "<DYNAMIC_UNRESOLVED>", snippet
        cands = _eval_static_str_candidates(
            expr, const_env, aliases=aliases, static_containers=static_containers,
            allow_os_temp=allow_os_temp, base_cwd=cur_cwds[0], shadowed=shadowed,
        )
        if not cands:
            if allow_dynamic_unresolved:
                return None
            return f"{label} [动态路径需确认]", "<DYNAMIC_UNRESOLVED>", snippet
        for cand in cands:
            if not _is_target_ok_across_cwds(cand):
                return label, str(cand), snippet
        return None

    verified_run = _verified_harness_run(parsed, const_env, aliases, base_cwd, allow_os_temp, _is_target_ok_across_cwds)
    for node, shadowed, branched in _iter_active_calls_with_shadow(parsed):
        qname = _resolve_qualname_with_aliases(node.func, aliases, shadowed=shadowed)
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else ""
        snippet = _compact_snippet(ast.get_source_segment(used_src, node) or qname or attr or "python call")

        # 检查是否将可写/执行函数本身作为回调实参传递（如 call_cb(open, '../escape.txt')）
        for arg_val in [*node.args, *(kw.value for kw in node.keywords)]:
            if isinstance(arg_val, (ast.Name, ast.Attribute)):
                arg_q = _resolve_qualname_with_aliases(arg_val, aliases, shadowed=shadowed)
                if arg_q in _PY_DANGEROUS_CALLABLE_VALUES and not allow_dynamic_unresolved:
                    return f"内联 Python 将高权限原语作为回调传递 ({arg_q})", "<DYNAMIC_UNRESOLVED>", snippet

        if qname in ("__import__", "builtins.__import__", "importlib.import_module", "import_module"):
            mod_arg = _ast_arg_by_pos_or_kw(node, 0, ("name",))
            mod_s = _eval_simple_static_str(
                mod_arg, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                base_cwd=cur_cwds[0], shadowed=shadowed,
            )
            if mod_s is None and not allow_dynamic_unresolved:
                return f"内联 Python 动态导入模块 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet

        if qname in ("os.chdir", "posix.chdir", "nt.chdir", "chdir"):
            if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                if not allow_dynamic_unresolved:
                    return "内联 Python 动态切换工作目录 (os.chdir)", "<DYNAMIC_UNRESOLVED>", snippet
                continue
            target_expr = _ast_arg_by_pos_or_kw(node, 0, ("path",))
            cand_cwd = _eval_simple_static_str(
                target_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                base_cwd=cur_cwds[0], shadowed=shadowed,
            )
            if cand_cwd is None:
                if not allow_dynamic_unresolved:
                    return "内联 Python 动态切换工作目录 (os.chdir)", "<DYNAMIC_UNRESOLVED>", snippet
            else:
                if not _is_target_ok_across_cwds(cand_cwd):
                    return "Python 切换至项目外工作目录 (os.chdir)", str(cand_cwd), snippet
                resolved_next = _ast_resolve_cwd(str(cand_cwd), cur_cwds[0])
                if branched:
                    if resolved_next not in cur_cwds:
                        if len(cur_cwds) >= 4:
                            if not allow_dynamic_unresolved:
                                return "内联 Python 分支工作目录组合过多", "<DYNAMIC_UNRESOLVED>", snippet
                        else:
                            cur_cwds.append(resolved_next)
                else:
                    cur_cwds = [resolved_next]
            continue

        if qname in ("exec", "eval", "builtins.exec", "builtins.eval", "getattr", "builtins.getattr"):
            if qname.endswith("getattr"):
                attr_arg = _ast_arg_by_pos_or_kw(node, 1, ("name",))
                attr_s = _eval_simple_static_str(
                    attr_arg, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                    base_cwd=cur_cwds[0], shadowed=shadowed,
                )
                if attr_s is not None and attr_s not in (
                    "open", "write", "write_text", "write_bytes", "unlink", "remove", "rmdir", "rmtree",
                    "mkdir", "makedirs", "rename", "replace", "system", "popen", "run", "Popen", "call",
                    "check_call", "check_output", "chdir", "connect", "chmod", "lchmod",
                ):
                    continue
            if not allow_dynamic_unresolved:
                return f"内联 Python 动态代码或反射执行 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
            continue

        # tempfile 创建文件/目录时仅检查显式自定义 dir= 参数或未知解包参数
        if qname in (
            "tempfile.mkdtemp", "mkdtemp",
            "tempfile.TemporaryDirectory", "TemporaryDirectory",
            "tempfile.mkstemp", "mkstemp",
            "tempfile.NamedTemporaryFile", "NamedTemporaryFile",
        ):
            if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                if not allow_dynamic_unresolved:
                    return f"Python 临时目录/文件创建参数无法静态核验 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
                continue
            dir_pos = 6 if qname.endswith("NamedTemporaryFile") else 2
            dir_expr = _ast_arg_by_pos_or_kw(node, dir_pos, ("dir",))
            if dir_expr is not None and not (isinstance(dir_expr, ast.Constant) and dir_expr.value is None):
                hit = _check_write_expr(f"Python 在指定目录创建临时项 ({qname})", dir_expr, node, shadowed)
                if hit:
                    return hit
            continue

        # sqlite3.connect / dbm.open / shelve.open
        if qname in ("sqlite3.connect", "dbm.open", "shelve.open"):
            if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                if not allow_dynamic_unresolved:
                    return f"Python 数据库打开参数无法静态核验 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
                continue
            db_expr = _ast_arg_by_pos_or_kw(node, 0, ("database", "file", "filename"))
            db_str = _eval_simple_static_str(
                db_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                base_cwd=cur_cwds[0], shadowed=shadowed,
            )
            if db_str is None:
                if not allow_dynamic_unresolved:
                    return f"Python 数据库路径无法静态确定 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
                continue
            if qname == "sqlite3.connect":
                if db_str == ":memory:":
                    continue
                uri_expr = _ast_arg_by_pos_or_kw(node, 5, ("uri",))
                uri_true = isinstance(uri_expr, ast.Constant) and uri_expr.value is True
                if uri_true and db_str.startswith("file:"):
                    if db_str.startswith("file::memory:") or "mode=memory" in db_str or "mode=ro" in db_str:
                        continue
                    uri_body = db_str[5:].split("?", 1)[0]
                    if uri_body.startswith("///") and re.match(r"^///[A-Za-z]:", uri_body):
                        uri_body = uri_body[3:]
                    elif uri_body.startswith("//"):
                        uri_body = "/" + uri_body.lstrip("/")
                    if not _is_target_ok_across_cwds(uri_body):
                        return f"Python 数据库越界连接 ({qname})", str(db_str), snippet
                    continue
            elif qname == "dbm.open":
                flag_expr = _ast_arg_by_pos_or_kw(node, 1, ("flag",))
                if flag_expr is not None:
                    flag_s = _eval_simple_static_str(
                        flag_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                        base_cwd=cur_cwds[0], shadowed=shadowed,
                    )
                    if flag_s == "r":
                        continue
            if not _is_target_ok_across_cwds(db_str):
                return f"Python 数据库写入或创建 ({qname})", str(db_str), snippet
            continue

        # open / io.open / gzip.open / codecs.open / FileIO
        if qname in ("open", "builtins.open", "io.open", "io.FileIO", "gzip.open", "bz2.open", "lzma.open", "codecs.open"):
            if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                if not allow_dynamic_unresolved:
                    return f"Python 打开文件解包参数无法静态核验 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
                continue
            mode_expr = _ast_arg_by_pos_or_kw(node, 1, ("mode",))
            if mode_expr is None and qname != "io.FileIO":
                continue
            mode_str = _eval_simple_static_str(
                mode_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                base_cwd=cur_cwds[0], shadowed=shadowed,
            ) if mode_expr is not None else "r"
            if mode_str is None:
                if not allow_dynamic_unresolved:
                    return f"Python 打开文件模式无法静态确定 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
                continue
            if _PY_OPEN_WRITE_RE.search(mode_str):
                hit = _check_write_expr(
                    f"Python 写入/修改文件 ({qname})",
                    _ast_arg_by_pos_or_kw(node, 0, ("file", "filename", "name")),
                    node, shadowed,
                )
                if hit:
                    return hit
            continue

        if qname in ("os.open", "posix.open", "nt.open"):
            flag_expr = _ast_arg_by_pos_or_kw(node, 1, ("flags",))
            flag_val = _eval_simple_static_scalar(
                flag_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                base_cwd=cur_cwds[0], shadowed=shadowed,
            )
            is_ro_flag = (
                (isinstance(flag_val, int) and not isinstance(flag_val, bool) and flag_val == 0)
                or (
                    isinstance(flag_expr, (ast.Attribute, ast.Name))
                    and _resolve_qualname_with_aliases(flag_expr, aliases, shadowed=shadowed) in (
                        "os.O_RDONLY", "O_RDONLY", "posix.O_RDONLY", "nt.O_RDONLY",
                    )
                )
            )
            if not is_ro_flag:
                hit = _check_write_expr("Python 底层写入/创建文件 (os.open)", _ast_arg_by_pos_or_kw(node, 0, ("path",)), node, shadowed)
                if hit:
                    return hit
            continue

        # os.* / shutil.*（含 from os import system as launch 等函数级别名）
        if qname.startswith(("os.", "posix.", "nt.")):
            sub = qname.split(".", 1)[1]
            if sub in _PY_OS_SINGLE_WRITE_FUNCS:
                hit = _check_write_expr(f"Python 系统路径写删 (os.{sub})", _ast_arg_by_pos_or_kw(node, 0, ("path",)), node, shadowed)
                if hit:
                    return hit
                continue
            if sub in _PY_OS_DUAL_WRITE_FUNCS:
                for idx_arg, kw_n in ((0, ("src",)), (1, ("dst",))):
                    hit = _check_write_expr(f"Python 重命名或移动 (os.{sub})", _ast_arg_by_pos_or_kw(node, idx_arg, kw_n), node, shadowed)
                    if hit:
                        return hit
                continue
            if sub in _PY_OS_DST_WRITE_FUNCS:
                hit = _check_write_expr(f"Python 创建链接 (os.{sub})", _ast_arg_by_pos_or_kw(node, 1, ("dst",)), node, shadowed)
                if hit:
                    return hit
                continue
            if sub in ("system", "popen") or sub.startswith(("exec", "spawn", "posix_spawn")):
                if depth >= MAX_WRAPPER_DEPTH:
                    return "内联 Python 子进程嵌套层数超限", "<NESTED_DEPTH_EXCEEDED>", snippet
                if sub.startswith(("exec", "spawn", "posix_spawn")):
                    if not allow_dynamic_unresolved:
                        return f"内联 Python 底层进程映像替换或派生 (os.{sub})", "<DYNAMIC_UNRESOLVED>", snippet
                    continue
                cmd_expr = _ast_arg_by_pos_or_kw(node, 0, ("command", "cmd", "path", "file"))
                cmd_str = _eval_simple_static_str(
                    cmd_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                    base_cwd=cur_cwds[0], shadowed=shadowed,
                )
                if cmd_str is None:
                    if not allow_dynamic_unresolved:
                        return f"内联 Python 动态进程执行 (os.{sub})", "<DYNAMIC_UNRESOLVED>", snippet
                else:
                    if _dispatch_gate_enabled() and any(_is_bare_headless_cli(t) for t in _dispatch_commands(cmd_str)):
                        return f"内联 Python 裸调无头客户端 (os.{sub})", "<BARE_HEADLESS_CLI>", snippet
                    for c_cwd in cur_cwds:
                        sub_hit = _detect_command_external_mutation(
                            cmd_str, c_cwd, allowed_norm_keys, allowed_resolved_keys,
                            allow_os_temp, depth + 1, wsl_distribution,
                            allow_dynamic_unresolved=allow_dynamic_unresolved,
                        )
                        if sub_hit:
                            return sub_hit
                continue

        if qname.startswith("shutil."):
            sub = qname.split(".", 1)[1]
            if sub == "rmtree":
                hit = _check_write_expr("Python 递归删除目录 (shutil.rmtree)", _ast_arg_by_pos_or_kw(node, 0, ("path",)), node, shadowed)
                if hit:
                    return hit
            elif sub == "move":
                for idx_arg, kw_n in ((0, ("src",)), (1, ("dst",))):
                    hit = _check_write_expr("Python 移动路径 (shutil.move)", _ast_arg_by_pos_or_kw(node, idx_arg, kw_n), node, shadowed)
                    if hit:
                        return hit
            elif sub in _PY_SHUTIL_DST_FUNCS:
                kw_n = ("extract_dir",) if sub == "unpack_archive" else ("dst",)
                dst_arg = _ast_arg_by_pos_or_kw(node, 1, kw_n)
                if sub == "unpack_archive" and (dst_arg is None or (isinstance(dst_arg, ast.Constant) and dst_arg.value is None)):
                    dst_arg = ast.Constant(value=".")
                hit = _check_write_expr(f"Python 复制或解包写入 (shutil.{sub})", dst_arg, node, shadowed)
                if hit:
                    return hit
            elif sub == "make_archive":
                hit = _check_write_expr("Python 创建归档文件 (shutil.make_archive)", _ast_arg_by_pos_or_kw(node, 0, ("base_name",)), node, shadowed)
                if hit:
                    return hit
            continue

        if qname in ("zipfile.ZipFile", "ZipFile", "tarfile.open", "tarfile.TarFile"):
            mode_expr = _ast_arg_by_pos_or_kw(node, 1, ("mode",))
            mode_str = _eval_simple_static_str(
                mode_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                base_cwd=cur_cwds[0], shadowed=shadowed,
            ) if mode_expr is not None else "r"
            if mode_str is None:
                if not allow_dynamic_unresolved:
                    return f"Python 归档打开模式无法静态确定 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
            else:
                mode_head = mode_str.strip()
                is_archive_write = (
                    bool(re.match(r"^[wax]", mode_head)) or "+" in mode_head
                    if qname.startswith("tarfile.")
                    else bool(_PY_OPEN_WRITE_RE.search(mode_head))
                )
                if is_archive_write:
                    hit = _check_write_expr(f"Python 写入归档 ({qname})", _ast_arg_by_pos_or_kw(node, 0, ("file", "name")), node, shadowed)
                    if hit:
                        return hit
            continue

        if qname in ("numpy.save", "numpy.savez", "numpy.savez_compressed", "numpy.savetxt", "logging.FileHandler"):
            is_savez = qname in ("numpy.savez", "numpy.savez_compressed")
            hit = _check_write_expr(
                f"Python 写入数据或日志文件 ({qname})",
                _ast_arg_by_pos_or_kw(node, 0, ("file", "fname", "filename")),
                node,
                shadowed,
                allow_extra_kwargs=is_savez,
                expected_pos=0,
                expected_kw=("file",),
            )
            if hit:
                return hit
            continue

        if qname.startswith("subprocess.") and qname.split(".", 1)[1] in _PY_SUBPROCESS_FUNCS:
            if node is verified_run:
                continue
            if depth >= MAX_WRAPPER_DEPTH:
                return "内联 Python 子进程嵌套层数超限", "<NESTED_DEPTH_EXCEEDED>", snippet
            if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                if not allow_dynamic_unresolved:
                    return f"内联 Python 子进程解包参数无法静态核验 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
                continue
            cmd_expr = _ast_arg_by_pos_or_kw(node, 0, ("args", "cmd", "command"))
            exec_kw = next((kw.value for kw in node.keywords if kw.arg == "executable"), None)
            if exec_kw is not None and not (isinstance(exec_kw, ast.Constant) and exec_kw.value is None):
                exec_s = _eval_simple_static_str(
                    exec_kw, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                    base_cwd=cur_cwds[0], shadowed=shadowed,
                )
                if exec_s is None and not allow_dynamic_unresolved:
                    return f"内联 Python 子进程 executable 无法静态确定 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
            sub_cwd_expr = next((kw.value for kw in node.keywords if kw.arg == "cwd"), None)
            eff_sub_cwds: List[Optional[str]] = list(cur_cwds)
            if sub_cwd_expr is not None and not (isinstance(sub_cwd_expr, ast.Constant) and sub_cwd_expr.value is None):
                sc_list = _eval_static_str_candidates(
                    sub_cwd_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                    base_cwd=cur_cwds[0], shadowed=shadowed,
                )
                if not sc_list:
                    if not allow_dynamic_unresolved:
                        return "内联 Python 子进程 cwd 无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                    continue
                eff_sub_cwds = []
                for base_c in cur_cwds:
                    for sc in sc_list:
                        if not _is_write_target_allowed(
                            sc, base_c, allowed_norm_keys, allowed_resolved_keys,
                            allow_os_temp, wsl_distribution, from_shell=False,
                        ):
                            return "内联 Python 子进程指定项目外工作目录 (cwd)", sc, snippet
                        rc = _ast_resolve_cwd(sc, base_c)
                        if rc not in eff_sub_cwds:
                            eff_sub_cwds.append(rc)
            cmd_text: Optional[str] = None
            if isinstance(cmd_expr, (ast.List, ast.Tuple)):
                if _is_safe_readonly_git_argv(
                    cmd_expr.elts, const_env, aliases, allow_os_temp, base_cwd=cur_cwds[0], shadowed=shadowed
                ):
                    continue
                parts_cmd: List[str] = []
                ok_parts = True
                for elt in cmd_expr.elts:
                    sv = _eval_simple_static_str(
                        elt, const_env, aliases=aliases, static_containers=static_containers,
                        allow_os_temp=allow_os_temp, base_cwd=cur_cwds[0], shadowed=shadowed,
                    )
                    if sv is None:
                        ok_parts = False
                        break
                    parts_cmd.append(shlex.quote(sv))
                if ok_parts and parts_cmd:
                    cmd_text = " ".join(parts_cmd)
            else:
                cmd_text = _eval_simple_static_str(
                    cmd_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                    base_cwd=cur_cwds[0], shadowed=shadowed,
                )
            if cmd_text is None:
                if not allow_dynamic_unresolved:
                    return f"内联 Python 动态子进程调用 ({qname})", "<DYNAMIC_UNRESOLVED>", snippet
            else:
                if _dispatch_gate_enabled() and any(_is_bare_headless_cli(t) for t in _dispatch_commands(cmd_text)):
                    return f"内联 Python 子进程裸调无头客户端 ({qname})", "<BARE_HEADLESS_CLI>", snippet
                for eff_c in eff_sub_cwds:
                    sub_hit = _detect_command_external_mutation(
                        cmd_text, eff_c, allowed_norm_keys, allowed_resolved_keys,
                        allow_os_temp, depth + 1, wsl_distribution,
                        allow_dynamic_unresolved=allow_dynamic_unresolved,
                    )
                    if sub_hit:
                        return sub_hit
            continue

        # Path 实例方法：.open(..., 'w') / .write_text / .write_bytes / .unlink / .mkdir / .chmod / .rename / .replace
        if isinstance(node.func, ast.Attribute):
            recv = node.func.value
            is_known_non_fs_open_mod = (
                isinstance(recv, ast.Name)
                and recv.id not in shadowed
                and aliases.get(recv.id) in ("PIL.Image", "Image", "webbrowser", "urllib", "urllib.request")
            ) or qname in ("PIL.Image.open", "webbrowser.open", "urllib.request.urlopen")
            if attr == "open" and not is_known_non_fs_open_mod:
                if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                    if not allow_dynamic_unresolved:
                        return "Python Path.open 解包参数无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
                    continue
                mode_expr = _ast_arg_by_pos_or_kw(node, 0, ("mode",))
                if mode_expr is not None:
                    mode_str = _eval_simple_static_str(
                        mode_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                        base_cwd=cur_cwds[0], shadowed=shadowed,
                    )
                    if mode_str is None:
                        if not allow_dynamic_unresolved:
                            return "Python Path.open 模式无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                    elif _PY_OPEN_MODE_VALID_RE.fullmatch(mode_str) and _PY_OPEN_WRITE_RE.search(mode_str):
                        hit = _check_write_expr("Python 写入/修改文件 (Path.open)", recv, node, shadowed)
                        if hit:
                            return hit
                continue
            if attr in _PY_PATH_WRITE_METHODS:
                is_arg_target = attr in (
                    "extractall", "savefig", "to_csv", "to_parquet", "to_excel", "to_feather", "to_pickle",
                )
                target_expr = _ast_arg_by_pos_or_kw(
                    node, 0, ("path", "fname", "path_or_buf", "excel_writer", "buf")
                ) if is_arg_target else recv
                if (
                    attr in _PY_INMEM_NONE_EXPORT_METHODS
                    and not any(isinstance(a, ast.Starred) for a in node.args)
                    and not any(k.arg is None for k in node.keywords)
                    and (target_expr is None or (isinstance(target_expr, ast.Constant) and target_expr.value is None))
                ):
                    continue
                if attr == "extractall" and target_expr is None:
                    target_expr = ast.Constant(value=".")
                hit = _check_write_expr(f"Python 文件写删 (.{attr})", target_expr, node, shadowed)
                if hit:
                    return hit
                continue
            is_path_rename_or_replace = (
                attr in ("rename", "replace")
                and not _is_obviously_string_expr(recv)
                and (
                    len(node.args) + len(node.keywords) <= 1
                    or any(k.arg in ("target", None) for k in node.keywords)
                    or any(isinstance(a, ast.Starred) for a in node.args)
                )
            )
            if is_path_rename_or_replace:
                dst_expr = _ast_arg_by_pos_or_kw(node, 0, ("target",))
                for ep, lbl in ((recv, f"Python 移动或替换源路径 (.{attr})"), (dst_expr, f"Python 移动或替换目标路径 (.{attr})")):
                    hit = _check_write_expr(lbl, ep, node, shadowed)
                    if hit:
                        return hit
                continue

    if has_raw_nul:
        return "内联 Python 含空字节无法静态确证安全", "<NUL_BYTE>", _compact_snippet(py_code.replace("\x00", "\\x00"))
    return None


def _extract_static_dict(
    node: Optional[ast.AST],
    const_env: Dict[str, Any],
    *,
    static_containers: Optional[Dict[str, ast.AST]] = None,
    aliases: Optional[Dict[str, str]] = None,
    allow_os_temp: bool,
    base_cwd: Optional[str] = None,
    shadowed: frozenset[str] = frozenset(),
    depth: int = 0,
) -> Optional[Dict[str, Any]]:
    if node is None or depth > 8:
        return None
    containers = static_containers or {}
    if isinstance(node, ast.Name):
        if node.id in shadowed or node.id not in containers:
            return None
        return _extract_static_dict(
            containers[node.id], const_env, static_containers=containers,
            aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd,
            shadowed=shadowed, depth=depth + 1,
        )
    if not isinstance(node, ast.Dict):
        return None
    out: Dict[str, Any] = {}
    # 若同一个字典字面量重复出现同名键且存在越界候选，保留列表以便全部校验不漏放
    multi_str_keys: Dict[str, List[str]] = {}
    for k, v in zip(node.keys, node.values):
        if k is None:
            sub_d = _extract_static_dict(
                v, const_env, static_containers=containers,
                aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd,
                shadowed=shadowed, depth=depth + 1,
            )
            if sub_d is None:
                return None
            out.update(sub_d)
            continue
        ks = _eval_simple_static_str(
            k, const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed
        )
        if ks is None:
            return None
        if isinstance(v, ast.Constant) and (isinstance(v.value, (bool, int, float)) or v.value is None) and not isinstance(v.value, str):
            val_parsed: Any = v.value
        else:
            vs = _eval_simple_static_str(
                v, const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed
            )
            if vs is not None:
                val_parsed = vs
            elif isinstance(v, ast.Dict) or (isinstance(v, ast.Name) and v.id not in shadowed and isinstance(containers.get(v.id), ast.Dict)):
                sub_v = _extract_static_dict(
                    v, const_env, static_containers=containers,
                    aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd,
                    shadowed=shadowed, depth=depth + 1,
                )
                val_parsed = sub_v if sub_v is not None else _UNCLOSED_INLINE_PY_SENTINEL
            elif isinstance(v, (ast.List, ast.Tuple)):
                items = []
                for elt in v.elts:
                    es = _eval_simple_static_str(
                        elt, const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed
                    )
                    if es is None:
                        return None
                    items.append(es)
                val_parsed = items
            else:
                val_parsed = _UNCLOSED_INLINE_PY_SENTINEL
        if ks in out and isinstance(out[ks], str) and isinstance(val_parsed, str):
            multi_str_keys.setdefault(ks, [out[ks]]).append(val_parsed)
        out[ks] = val_parsed
    for mk, mvals in multi_str_keys.items():
        # Python 字典后写的键生效：out[mk] 已是最后一项；保留最终生效语义
        out[mk] = mvals[-1]
    return out


def _flatten_workflow_call_args(
    call: ast.Call,
    const_env: Dict[str, Any],
    static_containers: Dict[str, ast.AST],
    aliases: Dict[str, str],
    allow_os_temp: bool,
    base_cwd: Optional[str],
    shadowed: frozenset[str],
) -> Optional[Tuple[List[Any], Dict[str, Any]]]:
    """展开字面量/顶层常量 *(...) 与 **{...}；若含未知动态解包则返回 None。"""
    pos_vals: List[Any] = []
    for a in call.args:
        if isinstance(a, ast.Starred):
            seq_node = a.value
            if isinstance(seq_node, ast.Name) and seq_node.id not in shadowed:
                seq_node = static_containers.get(seq_node.id, seq_node)
            if not isinstance(seq_node, (ast.Tuple, ast.List)) or any(isinstance(e, ast.Starred) for e in seq_node.elts):
                return None
            pos_vals.extend(seq_node.elts)
        else:
            pos_vals.append(a)
    kw_map: Dict[str, Any] = {}
    for kw in call.keywords:
        if kw.arg is None:
            unpacked = _extract_static_dict(
                kw.value, const_env, static_containers=static_containers,
                aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed,
            )
            if unpacked is None:
                return None
            for uk, uv in unpacked.items():
                kw_map[uk] = uv
        else:
            kw_map[kw.arg] = kw.value
    return pos_vals, kw_map


def _coerce_workflow_arg_str(
    val: Any,
    const_env: Dict[str, Any],
    aliases: Dict[str, str],
    allow_os_temp: bool,
    base_cwd: Optional[str],
    shadowed: frozenset[str],
) -> Optional[str]:
    if isinstance(val, str):
        return None if val == _UNCLOSED_INLINE_PY_SENTINEL else val
    if isinstance(val, ast.AST):
        return _eval_simple_static_str(
            val, const_env, aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed
        )
    return None


def _coerce_workflow_arg_dict(
    val: Any,
    const_env: Dict[str, Any],
    static_containers: Dict[str, ast.AST],
    aliases: Dict[str, str],
    allow_os_temp: bool,
    base_cwd: Optional[str],
    shadowed: frozenset[str],
) -> Optional[Dict[str, Any]]:
    if isinstance(val, dict):
        return val
    if isinstance(val, ast.AST):
        return _extract_static_dict(
            val, const_env, static_containers=static_containers,
            aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=base_cwd, shadowed=shadowed,
        )
    return None


def _workflow_args_to_ast_dict(workflow_args: Optional[Dict[str, Any]]) -> Optional[ast.Dict]:
    if workflow_args is None:
        return ast.Dict(keys=[], values=[])
    if not isinstance(workflow_args, dict):
        return None
    keys: List[Optional[ast.expr]] = []
    vals: List[ast.expr] = []
    for k, v in workflow_args.items():
        if not isinstance(k, str):
            return None
        if isinstance(v, (str, int, float, bool)) or v is None:
            keys.append(ast.Constant(value=k))
            vals.append(ast.Constant(value=v))
        else:
            return None
    return ast.Dict(keys=keys, values=vals)


def _scan_workflow_python_code(
    py_code: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str] | _BoundaryRoots,
    allowed_resolved_keys: List[str],
    allow_os_temp: bool,
    depth: int = 0,
    *,
    workflow_args: Optional[Dict[str, Any]] = None,
) -> Optional[Tuple[str, str, str]]:
    """审查 run_workflow 动态工作流脚本中的直接 Python 越界写入及 call_tool / agent 越界调用。"""
    try:
        tree = ast.parse(py_code)
    except (SyntaxError, ValueError, RecursionError):
        return "动态工作流脚本语法错误，无法静态核验", "<INVALID_WORKFLOW>", _compact_snippet(py_code)
    wf_args_ast = _workflow_args_to_ast_dict(workflow_args)
    prebound = {"args": wf_args_ast} if wf_args_ast is not None else None
    direct_hit = _scan_inline_python_code(
        py_code, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth,
        tree=tree, prebound_containers=prebound,
    )
    if direct_hit:
        return direct_hit
    if not isinstance(tree, ast.Module):
        return None

    const_env, aliases, static_containers, wf_star = _collect_top_level_const_env(
        tree, allow_os_temp=allow_os_temp, base_cwd=base_cwd, prebound_containers=prebound,
    )
    if wf_star:
        return "动态工作流含通配星号导入无法静态核验", "<DYNAMIC_UNRESOLVED>", _compact_snippet(py_code)

    wf_cwds: List[Optional[str]] = [base_cwd]
    for node, shadowed, branched in _iter_active_calls_with_shadow(tree):
        qname_wf = _resolve_qualname_with_aliases(node.func, aliases, shadowed=shadowed)
        if qname_wf in ("os.chdir", "posix.chdir", "nt.chdir", "chdir"):
            t_expr = _ast_arg_by_pos_or_kw(node, 0, ("path",))
            c_s = _eval_simple_static_str(
                t_expr, const_env, aliases=aliases, allow_os_temp=allow_os_temp,
                base_cwd=wf_cwds[0], shadowed=shadowed,
            )
            if c_s is not None:
                rc = _ast_resolve_cwd(str(c_s), wf_cwds[0])
                if branched:
                    if rc not in wf_cwds and len(wf_cwds) < 4:
                        wf_cwds.append(rc)
                else:
                    wf_cwds = [rc]
            continue

        fn = node.func
        fn_name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
        if isinstance(fn, ast.Name) and fn.id not in shadowed and fn.id in aliases:
            fn_name = aliases[fn.id].rsplit(".", 1)[-1]
        snippet = _compact_snippet(ast.get_source_segment(py_code, node) or "workflow call")

        if fn_name == "call_tool":
            flat = _flatten_workflow_call_args(
                node, const_env, static_containers, aliases, allow_os_temp, wf_cwds[0], shadowed
            )
            if flat is None:
                return "动态工作流 call_tool 解包参数无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
            pos_vals, kw_map = flat
            name_item = pos_vals[0] if len(pos_vals) >= 1 else next(
                (kw_map[k] for k in ("name", "tool_name", "ToolName") if k in kw_map), None
            )
            raw_name = _coerce_workflow_arg_str(name_item, const_env, aliases, allow_os_temp, wf_cwds[0], shadowed)
            if not raw_name:
                return "动态工作流 call_tool 工具名无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
            tname = handoff_gate.AGY_TOOL_ALIASES.get(raw_name, raw_name)
            args_item = pos_vals[1] if len(pos_vals) >= 2 else next(
                (kw_map[k] for k in ("args", "Arguments", "arguments") if k in kw_map), None
            )
            if args_item is not None:
                fields = _coerce_workflow_arg_dict(
                    args_item, const_env, static_containers, aliases, allow_os_temp, wf_cwds[0], shadowed
                )
            else:
                extra_keys = [k for k in kw_map if k not in ("name", "tool_name", "ToolName")]
                fields = {}
                for ek in extra_keys:
                    ev = kw_map[ek]
                    if isinstance(ev, (str, int, float, bool, list)) or ev is None:
                        fields[ek] = ev
                    elif isinstance(ev, ast.AST):
                        sub_d = _extract_static_dict(
                            ast.Dict(keys=[ast.Constant(value=ek)], values=[ev]),
                            const_env, static_containers=static_containers,
                            aliases=aliases, allow_os_temp=allow_os_temp, base_cwd=wf_cwds[0], shadowed=shadowed,
                        )
                        if sub_d is None:
                            fields = None
                            break
                        fields[ek] = sub_d[ek]
                    else:
                        fields[ek] = _UNCLOSED_INLINE_PY_SENTINEL
            if tname not in (*FILE_MUTATION_TOOLS, "apply_patch", "run_command", "run_workflow", "manage_task"):
                continue
            if fields is None:
                return f"动态工作流 call_tool({raw_name}) 参数无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
            if tname in FILE_MUTATION_TOOLS:
                tgt = next((fields[k] for k in FILE_PATH_KEYS if k in fields), None)
                if not isinstance(tgt, str) or tgt == _UNCLOSED_INLINE_PY_SENTINEL:
                    return f"动态工作流 call_tool({raw_name}) 路径无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                if any(
                    not _is_write_target_allowed(tgt, wc, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, from_shell=False)
                    for wc in wf_cwds
                ):
                    return f"动态工作流 call_tool({raw_name}) 修改项目外路径", tgt, snippet
                continue
            if tname == "apply_patch":
                pval = next((fields[k] for k in _APPLY_PATCH_INPUT_KEYS if k in fields), None)
                if not isinstance(pval, str) or pval == _UNCLOSED_INLINE_PY_SENTINEL:
                    return "动态工作流 call_tool(apply_patch) 补丁内容无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
                for wc in wf_cwds:
                    patch_hits = _patch_boundary_hits(
                        pval, f"call_tool({raw_name})", wc, allowed_norm_keys, allowed_resolved_keys, allow_os_temp
                    )
                    if patch_hits:
                        phit = patch_hits[0]
                        if len(patch_hits) > 1:
                            return "动态工作流补丁包含多个项目外目标", phit[1], phit[2]
                        return f"动态工作流 {phit[0]}", phit[1], phit[2]
                continue
            if tname == "manage_task":
                act = next((fields[k] for k in ("Action", "action") if k in fields), None)
                if not isinstance(act, str) or act == _UNCLOSED_INLINE_PY_SENTINEL:
                    return "动态工作流 manage_task 动作无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                if act.strip().lower() != "send_input":
                    continue
            wf_cwd_raw = next((fields[k] for k in ("Cwd", "cwd") if k in fields), None)
            eff_wf_cwds = [wc or "" for wc in wf_cwds]
            if wf_cwd_raw is not None:
                if not isinstance(wf_cwd_raw, str) or wf_cwd_raw == _UNCLOSED_INLINE_PY_SENTINEL:
                    return f"动态工作流 call_tool({raw_name}) 指定动态 Cwd", "<DYNAMIC_UNRESOLVED>", snippet
                eff_wf_cwds = []
                for wc in wf_cwds:
                    if not _is_write_target_allowed(wf_cwd_raw, wc, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, from_shell=False):
                        return f"动态工作流 call_tool({raw_name}) 指定项目外 Cwd", wf_cwd_raw, snippet
                    rc = _ast_resolve_cwd(wf_cwd_raw, wc or "")
                    if rc not in eff_wf_cwds:
                        eff_wf_cwds.append(rc)
            if tname in ("run_command", "manage_task"):
                if tname == "manage_task":
                    act_val = str(next((fields[k] for k in ("Action", "action") if k in fields), "") or "").strip().lower()
                    has_inp_key = any(k in fields for k in ("Input", "input"))
                    if act_val != "send_input" and not has_inp_key:
                        continue
                    keys = ("Input", "input")
                else:
                    keys = ("CommandLine", "command_line", "command")
                cmd_val = next((fields[k] for k in keys if k in fields), None)
                if not isinstance(cmd_val, str) or cmd_val == _UNCLOSED_INLINE_PY_SENTINEL:
                    return f"动态工作流 {tname} 命令无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                if _dispatch_gate_enabled() and any(_is_bare_headless_cli(tokens) for tokens in _dispatch_commands(cmd_val)):
                    return f"动态工作流 {tname} 裸调无头客户端", "<BARE_HEADLESS_CLI>", snippet
                for ewc in eff_wf_cwds:
                    hit = _detect_command_external_mutation(
                        cmd_val, ewc, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth=depth + 1
                    )
                    if hit:
                        return f"动态工作流 call_tool({tname}): {hit[0]}", hit[1], hit[2]
            elif tname == "run_workflow":
                if depth >= 3:
                    return "动态工作流嵌套超出静态审查上限", "<DYNAMIC_UNRESOLVED>", snippet
                nested_script = next((fields[k] for k in ("Script", "script") if k in fields), None)
                nested_sp = next((fields[k] for k in ("ScriptPath", "scriptPath", "script_path") if k in fields), None)
                if nested_script is None and nested_sp is None:
                    return "嵌套动态工作流缺少可核验脚本", "<DYNAMIC_UNRESOLVED>", snippet
                for val_s, is_p in ((nested_script, False), (nested_sp, True)):
                    if val_s is None:
                        continue
                    if not isinstance(val_s, str) or val_s == _UNCLOSED_INLINE_PY_SENTINEL:
                        return "嵌套动态工作流脚本无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                    for ewc in eff_wf_cwds:
                        hit = _detect_workflow_external_mutation(
                            {"Cwd": ewc, "ScriptPath" if is_p else "Script": val_s},
                            ewc, ewc, [], allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth + 1,
                        )
                        if hit:
                            return hit

        elif fn_name == "agent":
            flat_ag = _flatten_workflow_call_args(
                node, const_env, static_containers, aliases, allow_os_temp, wf_cwds[0], shadowed
            )
            if flat_ag is None:
                return "动态工作流 agent() 解包参数无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
            _, ag_kw_map = flat_ag
            for k_ag, v_ag in ag_kw_map.items():
                if k_ag in ("cwd", "Cwd"):
                    ag_cwd = _coerce_workflow_arg_str(v_ag, const_env, aliases, allow_os_temp, wf_cwds[0], shadowed)
                    if ag_cwd is None:
                        return "动态工作流 agent() 指定动态工作目录", "<DYNAMIC_UNRESOLVED>", snippet
                    if any(
                        not _is_write_target_allowed(ag_cwd, wc, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, from_shell=False)
                        for wc in wf_cwds
                    ):
                        return "动态工作流 agent() 指定项目外工作目录", ag_cwd, snippet
    return None

def _has_link_between(child: Path, root: Path) -> bool:
    try:
        root_resolved = root.resolve() if not (os.path.lexists(root) and is_reparse_or_link(root)) else root
    except OSError:
        root_resolved = root
    cur = child
    while True:
        if os.path.lexists(cur) and is_reparse_or_link(cur):
            return True
        if cur == root or cur == root_resolved or cur.parent == cur:
            break
        cur = cur.parent
    return os.path.lexists(root) and is_reparse_or_link(root)


def _is_trusted_readonly_skill_root(target_path: Path) -> bool:
    if is_reparse_or_link(target_path):
        return False
    home = Path.home()
    gemini_home = home / ".gemini"
    skill_roots = (
        HOOKS_DIR.parent / "skills",
        gemini_home / "skills",
        gemini_home / "extensions",
        gemini_home / "antigravity" / "builtin" / "skills",
        gemini_home / "antigravity" / "builtin" / "plugins",
        gemini_home / "antigravity" / "skills",
        gemini_home / "antigravity" / "plugins",
        gemini_home / "config" / "skills",
        gemini_home / "config" / "plugins",
        home / ".codex" / "skills",
        home / ".codex" / "plugins",
        home / ".claude" / "skills",
        home / ".claude" / "plugins",
        home / ".dsh" / "skills",
        home / ".dsh" / "plugins",
    )
    for root in skill_roots:
        if root.exists() and not is_reparse_or_link(root) and _is_inside_dir(target_path, root):
            if not _has_link_between(target_path, root):
                return True
    return False


def _detect_workflow_external_mutation(
    args: Dict[str, Any],
    payload_cwd: Optional[str],
    base_cwd: Optional[str],
    workspace_paths: List[str],
    allowed_norm_keys: List[str],
    allowed_resolved_keys: List[str],
    allow_os_temp: bool,
    depth: int = 0,
) -> Optional[Tuple[str, str, str]]:
    """在 run_workflow 启动前完成外层一次性 R4 路径与内联脚本预审"""
    raw_wf_cwd = str(args.get("Cwd") or args.get("cwd") or "").strip()
    if raw_wf_cwd and not _is_write_target_allowed(
        raw_wf_cwd, payload_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp
    ):
        return "在项目目录外指定动态工作流运行目录 (run_workflow Cwd)", raw_wf_cwd, f"Cwd={raw_wf_cwd}"
    has_wf_args = "Args" in args or "args" in args
    raw_wf_args = args.get("Args") if "Args" in args else args.get("args")
    if has_wf_args and raw_wf_args is not None and not isinstance(raw_wf_args, dict):
        return "动态工作流 Args 参数无法静态核验 (run_workflow Args)", "<DYNAMIC_UNRESOLVED>", "Args"
    wf_args_dict: Optional[Dict[str, Any]] = raw_wf_args if isinstance(raw_wf_args, dict) else {}

    script_src = str(args.get("Script") or args.get("script") or "")
    if script_src.strip():
        hit = _scan_workflow_python_code(
            script_src, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth,
            workflow_args=wf_args_dict,
        )
        if hit:
            return hit

    raw_script_path = str(args.get("ScriptPath") or args.get("scriptPath") or args.get("script_path") or "").strip()
    if raw_script_path:
        try:
            raw_sp_obj = Path(_expand_host_vars(raw_script_path, base_cwd=base_cwd, from_shell=False))
            if not raw_sp_obj.is_absolute() and base_cwd:
                raw_sp_obj = Path(base_cwd) / raw_sp_obj
            if os.path.lexists(raw_sp_obj) and is_reparse_or_link(raw_sp_obj):
                return "拒绝通过符号链接或重解析点加载动态工作流脚本 (run_workflow ScriptPath)", raw_script_path, f"ScriptPath={raw_script_path}"
            resolved_sp = resolve_target_path(raw_script_path, base_cwd, workspace_paths)
            if os.path.lexists(resolved_sp) and is_reparse_or_link(resolved_sp):
                return "拒绝通过符号链接或重解析点加载动态工作流脚本 (run_workflow ScriptPath)", raw_script_path, f"ScriptPath={raw_script_path}"
            is_file = resolved_sp.is_file()
        except (OSError, ValueError, RuntimeError):
            return "无法定位动态工作流脚本 (run_workflow ScriptPath)", raw_script_path, f"ScriptPath={raw_script_path}"
        in_allowed = _is_write_target_allowed(
            raw_script_path, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp
        )
        in_skill_root = _is_trusted_readonly_skill_root(resolved_sp)
        if not in_allowed and not in_skill_root:
            return "加载并执行项目目录外的动态工作流脚本 (run_workflow ScriptPath)", raw_script_path, f"ScriptPath={raw_script_path}"
        if is_file:
            try:
                if resolved_sp.stat().st_size <= MAX_WORKFLOW_SCRIPT_BYTES:
                    file_src = resolved_sp.read_text(encoding="utf-8-sig")
                    sp_hit = _scan_workflow_python_code(
                        file_src, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth,
                        workflow_args=wf_args_dict,
                    )
                    if sp_hit:
                        return sp_hit
                else:
                    return "动态工作流脚本体积超出静态审查上限 (run_workflow ScriptPath)", raw_script_path, f"ScriptPath={raw_script_path}"
            except (OSError, UnicodeError):
                return "无法核实动态工作流脚本安全性 (run_workflow ScriptPath)", raw_script_path, f"ScriptPath={raw_script_path}"
        else:
            return "无法定位动态工作流普通脚本文件 (run_workflow ScriptPath)", raw_script_path, f"ScriptPath={raw_script_path}"
    return None


# ⑥ Shell 子句、写入路径与审批响应

def _compact_snippet(text: str, max_len: int = 140) -> str:
    flat = re.sub(r"\s+", " ", text.strip())
    return flat if len(flat) <= max_len else flat[: max_len - 3] + "..."


_INVALID_ENCODED_SENTINEL = _shell_lex.INVALID_ENCODED_COMMAND
_INLINE_PY_MARKER_RE = re.compile(r"__INLINE_PY_(\d+)__")


_unwrap_shell_script_with_tail = _shell_lex.unwrap_shell_script


def _unwrap_shell_script_layer(cmd: str) -> Optional[str]:
    """若整条命令是 wsl/bash/powershell -c '<inner>' 或 -EncodedCommand 包装，提取内层脚本递归审查"""
    unwrapped = _unwrap_shell_script_with_tail(cmd)
    if unwrapped is None:
        return None
    return unwrapped[0]


def _extract_clause_path_targets(tokens: List[str], copy_dest_only: bool = False, head_low: str = "") -> List[str]:
    """从单条写/删/复制/移动 Shell 子句参数中提取实际受影响的目标路径列表"""
    if copy_dest_only:
        for idx, tok in enumerate(tokens[1:], start=1):
            low_tok = tok.lower()
            if low_tok in ("-destination", "-dest") and idx + 1 < len(tokens):
                return [tokens[idx + 1]]
            if low_tok.startswith("-destination:"):
                return [tok.split(":", 1)[1]]
            if head_low in ("cp", "ln"):
                if (tok == "-t" or low_tok == "--target-directory") and idx + 1 < len(tokens):
                    return [tokens[idx + 1]]
                if tok.startswith("-t") and not tok.startswith("--") and len(tok) > 2:
                    return [tok[2:]]
                if low_tok.startswith("--target-directory="):
                    return [tok.split("=", 1)[1]]

    positional: List[str] = []
    explicit_paths: List[str] = []
    has_explicit_script = False
    after_ddash = False
    idx = 1
    n = len(tokens)
    while idx < n:
        tok = tokens[idx]
        low = tok.lower()
        if not after_ddash and tok == "--":
            after_ddash = True
            idx += 1
            continue
        if not after_ddash:
            if head_low in ("sed", "perl"):
                if low in ("-e", "--expression", "-f", "--file"):
                    has_explicit_script = True
                    idx += 2
                    continue
                if tok.startswith(("-e", "-f")) and not tok.startswith("--") and len(tok) > 2:
                    has_explicit_script = True
                    idx += 1
                    continue
            if head_low in ("cp", "mv", "ln"):
                if (tok == "-t" or low == "--target-directory") and idx + 1 < n:
                    explicit_paths.append(tokens[idx + 1])
                    idx += 2
                    continue
                if tok.startswith("-t") and not tok.startswith("--") and len(tok) > 2:
                    explicit_paths.append(tok[2:])
                    idx += 1
                    continue
                if low.startswith("--target-directory="):
                    explicit_paths.append(tok.split("=", 1)[1])
                    idx += 1
                    continue
                if head_low == "ln" and (tok == "-S" or low == "--suffix") and idx + 1 < n:
                    idx += 2
                    continue
            if low in _PS_NON_PATH_VALUE_FLAGS:
                idx += 2
                continue
            if low in ("-path", "-literalpath", "-filepath", "-destination", "-dest", "-newname") and idx + 1 < n:
                explicit_paths.append(tokens[idx + 1])
                idx += 2
                continue
            if any(low.startswith(pref) for pref in ("-path:", "-literalpath:", "-filepath:", "-destination:", "-dest:", "-newname:")):
                explicit_paths.append(tok.split(":", 1)[1])
                idx += 1
                continue
            if head_low == "robocopy" and re.match(r"^/(?:MIR|E|S|PURGE|MOVE|MOV|R|W|COPY|DCOPY|MT|LOG|TEE|NFL|NDL)(?::|$)", tok, re.I):
                idx += 1
                continue
            if head_low == "mklink" and re.fullmatch(r"/[DdHhJj?]", tok):
                idx += 1
                continue
            if tok.startswith("-"):
                idx += 1
                continue
            if (
                os.name == "nt"
                or head_low in ("rd", "del", "erase", "md", "move", "ren", "rename", "copy", "xcopy", "mklink")
            ) and re.fullmatch(r"/[A-Za-z0-9?]", tok):
                idx += 1
                continue
        positional.append(tok)
        idx += 1

    if head_low in ("sed", "perl") and not has_explicit_script and positional:
        positional = positional[1:]

    if head_low == "mklink":
        return [positional[0]] if positional else []
    if head_low == "ln":
        if explicit_paths:
            return explicit_paths
        if len(positional) >= 2:
            return [positional[-1]]
        if len(positional) == 1:
            return ["."]
        return []

    all_paths = explicit_paths + positional
    if not copy_dest_only:
        return all_paths
    if not all_paths:
        return []
    if head_low == "robocopy" and len(positional) >= 2:
        return [positional[1]]
    return [all_paths[-1]]


def _looks_like_explicit_or_escaped_path(tok: str) -> bool:
    s = tok.strip().strip("\"'")
    if not s or s == "__INLINE_PY__" or s.startswith("__INLINE_PY_"):
        return False
    if ".." in s.replace("\\", "/").split("/"):
        return True
    if re.match(r"^[A-Za-z]:", s) or s.startswith(("\\\\", "//", "~", "..", "$HOME", "${HOME}", "$env:", "%")):
        return True
    if s.startswith("/") and not re.fullmatch(r"/[A-Za-z0-9?]", s):
        return True
    return False


def _split_dotnet_call_args(raw_args: str) -> List[str]:
    parts: List[str] = []
    cur: List[str] = []
    q: Optional[str] = None
    i = 0
    n = len(raw_args)
    while i < n:
        ch = raw_args[i]
        if q is not None:
            if ch == "`" and q == '"' and i + 1 < n:
                cur.append(raw_args[i + 1])
                i += 2
                continue
            if ch == q:
                if q == "'" and i + 1 < n and raw_args[i + 1] == "'":
                    cur.append("'")
                    i += 2
                    continue
                q = None
                i += 1
                continue
            cur.append(ch)
            i += 1
            continue
        if ch in ("'", '"'):
            q = ch
            i += 1
            continue
        if ch == ",":
            val = "".join(cur).strip()
            if val:
                parts.append(val)
            cur.clear()
            i += 1
            continue
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


_pos_inside_quotes = _shell_lex.pos_inside_quotes


def _extract_git_worktree_add_target(cmd_tokens: List[str], effective_cwd: Optional[str]) -> Optional[Tuple[str, Optional[str], bool]]:
    """解析 git [-C dir] [--work-tree dir] worktree add <path>，返回 (wt_path, resolved_git_cwd, cwd_is_dynamic)。"""
    git_cwd = effective_cwd
    cwd_dynamic = effective_cwd is None
    j = 1
    n = len(cmd_tokens)

    def _apply_git_dir(raw_dir: str) -> None:
        nonlocal git_cwd, cwd_dynamic
        c_dir = _expand_host_vars(_unquote_shell_word(raw_dir), base_cwd=git_cwd)
        if _has_unexpanded_dynamic_var(c_dir) or (git_cwd is None and not _is_anchored_path_str(c_dir)):
            cwd_dynamic = True
            git_cwd = None
        else:
            git_cwd = _ast_resolve_cwd(c_dir, git_cwd)
            cwd_dynamic = False

    while j < n:
        gtok = cmd_tokens[j]
        if gtok == "-C" and j + 1 < n:
            _apply_git_dir(cmd_tokens[j + 1])
            j += 2
            continue
        if gtok.startswith("-C") and len(gtok) > 2:
            _apply_git_dir(gtok[2:])
            j += 1
            continue
        if gtok == "--work-tree" and j + 1 < n:
            _apply_git_dir(cmd_tokens[j + 1])
            j += 2
            continue
        if gtok.startswith("--work-tree="):
            _apply_git_dir(gtok.split("=", 1)[1])
            j += 1
            continue
        if gtok in ("-c", "--git-dir", "--namespace", "--exec-path", "--super-prefix", "--config-env") and j + 1 < n:
            j += 2
            continue
        if gtok == "--":
            j += 1
            break
        if gtok.startswith("-"):
            j += 1
            continue
        break
    if j + 1 >= n or cmd_tokens[j].lower() != "worktree" or cmd_tokens[j + 1].lower() != "add":
        return None
    wt_args = cmd_tokens[j + 2 :]
    k = 0
    wt_path: Optional[str] = None
    while k < len(wt_args):
        tok = wt_args[k]
        if tok in ("-b", "-B", "--reason"):
            k += 2
            continue
        if tok == "--":
            if k + 1 < len(wt_args):
                wt_path = wt_args[k + 1]
            break
        if tok.startswith("-"):
            k += 1
            continue
        wt_path = tok
        break
    if not wt_path:
        return None
    return wt_path, git_cwd, cwd_dynamic


def _substitute_shell_local_vars(raw_str: str, local_vars: Dict[str, Optional[str]]) -> str:
    if not raw_str or "$" not in raw_str or not local_vars:
        return raw_str

    def _repl(m: re.Match[str]) -> str:
        name = (m.group(1) or m.group(2) or "").lower()
        val = local_vars.get(name)
        return val if isinstance(val, str) and val else m.group(0)

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_:])", _repl, raw_str)


def _try_record_shell_local_var(
    clause: str,
    effective_cwd: Optional[str],
    local_vars: Dict[str, Optional[str]],
    wsl_distribution: Optional[str],
) -> bool:
    """识别纯局部变量赋值子句（Bash VAR=... 或 PowerShell $var = Join-Path / 字面量），返回是否为纯赋值子句。"""
    s = clause.strip()
    m_ps = re.match(r"^\$([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", s)
    if m_ps:
        var_name = m_ps.group(1).lower()
        rhs = m_ps.group(2).strip()
        m_jp = re.match(
            r"^(?:Join-Path\s+(?:-(?:Path|ChildPath)\s+)?|\[(?:System\.)?IO\.Path\]::Combine\s*\(\s*)(.+)$",
            rhs,
            re.IGNORECASE,
        )
        if m_jp:
            body = m_jp.group(1).rstrip(")").strip()
            raw_parts = [p.strip().rstrip(",").strip() for p in (_safe_split_tokens(body) if not rhs.lower().startswith("[") else body.split(",")) if p.strip()]
            clean_parts = [p for p in raw_parts if not p.lower().startswith(("-path", "-childpath", "-additionalchildpath", "-resolve"))]
            resolved_parts: List[str] = []
            ok = bool(clean_parts)
            for idx_p, part in enumerate(clean_parts):
                subbed = _substitute_shell_local_vars(_unquote_shell_word(part).rstrip(","), local_vars)
                exp = _expand_host_vars(subbed, base_cwd=effective_cwd if idx_p == 0 else None)
                if not exp or _has_unexpanded_dynamic_var(exp, is_cmd_or_win=True):
                    ok = False
                    break
                resolved_parts.append(exp)
            local_vars[var_name] = _join_ast_path_parts(resolved_parts) if ok else None
            return True
        subbed_rhs = _substitute_shell_local_vars(_unquote_shell_word(rhs).rstrip(","), local_vars)
        exp_rhs = _expand_host_vars(subbed_rhs, base_cwd=effective_cwd)
        if exp_rhs and not _has_unexpanded_dynamic_var(exp_rhs, is_cmd_or_win=True) and " " not in rhs.strip("\"'"):
            local_vars[var_name] = exp_rhs
        else:
            local_vars[var_name] = None
        return True
    m_sh = re.match(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", s)
    if m_sh and len(_safe_split_tokens(s)) <= (2 if s.startswith("export ") else 1):
        var_name = m_sh.group(1).lower()
        rhs = _unquote_shell_word(m_sh.group(2).strip())
        subbed_rhs = _substitute_shell_local_vars(rhs, local_vars)
        exp_rhs = _expand_host_vars(subbed_rhs, base_cwd=effective_cwd)
        if exp_rhs and not _has_unexpanded_dynamic_var(exp_rhs, is_cmd_or_win=(wsl_distribution is not None)):
            local_vars[var_name] = exp_rhs
        else:
            local_vars[var_name] = None
        return True
    return False


def _shell_prefix_is_syntax_check(prefix: str) -> bool:
    """识别 `bash -n install.sh` 一类的纯语法检查，不产生任何写盘或执行副作用。"""
    inner = _wsl_command_prefix(prefix)
    tokens = _safe_split_tokens(inner[1] if inner else prefix)
    for index, token in enumerate(tokens):
        if index:
            return False
        name = _unquote_shell_word(token).strip().replace("\\", "/").lower()
        if not re.fullmatch(r"(?:(?:/usr)?/bin/)?(?:bash|sh|dash|zsh|ksh)(?:\.exe)?", name):
            continue
        args = [_unquote_shell_word(t).strip() for t in tokens[index + 1:]]
        if args and re.search(r"(?:^|[\\/])install\.(?:sh|py|ps1)$", args[-1], re.I):
            args.pop()
        if args and args[-1] == "--":
            args.pop()
        return bool(args and all(re.fullmatch(r"-[nvx]+", arg) for arg in args)
                    and any("n" in arg for arg in args))
    return False


def _detect_installer_boundary(
    clause: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str] | _BoundaryRoots,
    allowed_resolved_keys: List[str],
    allow_os_temp: bool,
    wsl_distribution: Optional[str],
    msys_shell: bool,
) -> Optional[Tuple[str, str, str]]:
    """核对安装目标以及 CC Switch 清理涉及的相邻目录。"""
    for m_inst in (_INSTALLER_INVOKE_RE.finditer(clause) if "install." in clause.casefold() else ()):
        if _pos_inside_quotes(clause, m_inst.start()):
            continue
        prefix_seg = clause[m_inst.start():m_inst.start(1)]
        if re.search(r"(?:^|\s)-m\s+py_compile\b", prefix_seg, re.IGNORECASE):
            continue
        if _shell_prefix_is_syntax_check(prefix_seg):
            continue
        tail_args = m_inst.group(1) or ""
        arg_tokens = _safe_split_tokens(tail_args)
        value_flags = {
            "--app", "--target-dir", "--codex-home", "--codex-skills-dir", "--claude-home", "--dsh-home",
            "--ccswitch-db", "--zotero-cmd", "--codex-handoff-mode", "--codex-handoff-compactions",
            "--claude-handoff-mode", "--claude-handoff-compactions",
            "--export-cloud-skills", "--verify-handoff", "--apply-handoff",
        }
        options = {flag: [] for flag in value_flags}
        switches = set()
        idx = 0
        while idx < len(arg_tokens):
            token = arg_tokens[idx]
            flag, equal, value = token.partition("=")
            idx += 1
            if flag.startswith("--") and flag not in value_flags:
                # argparse 接受无歧义的长选项前缀，路径选项也必须进入边界核验。
                matches = [name for name in (*value_flags, "--purge-ccswitch-legacy") if name.startswith(flag)]
                if len(matches) == 1:
                    flag = matches[0]
            if flag in value_flags:
                if not equal:
                    value = arg_tokens[idx] if idx < len(arg_tokens) else ""
                    idx += 1
                options[flag].append(value)
            else:
                switches.add(flag.lower() if not equal else token.lower())
        if switches & {"--dry-run", "-dryrun", "--probe-apps", "--audit-upgrade"} or options["--verify-handoff"]:
            continue
        if options["--export-cloud-skills"]:
            for raw_ex in options["--export-cloud-skills"]:
                exp_ex = _expand_host_vars(_unquote_shell_word(raw_ex), base_cwd=base_cwd)
                if _has_unexpanded_dynamic_var(exp_ex, is_cmd_or_win=(wsl_distribution is not None)) or not _is_write_target_allowed(
                    exp_ex, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
                ):
                    return "导出云端技能至项目目录外 (install.py --export-cloud-skills)", raw_ex, _compact_snippet(clause)
            continue
        if options["--apply-handoff"]:
            if not _is_write_target_allowed(
                ".", base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
            ):
                return "在项目目录外合入云端交接批次 (install.py --apply-handoff)", options["--apply-handoff"][-1], _compact_snippet(clause)
            continue
        target_dirs = options["--target-dir"]
        skills_dirs = options["--codex-skills-dir"]
        codex_homes = options["--codex-home"]
        claude_homes = options["--claude-home"]
        dsh_homes = options["--dsh-home"]
        ccswitch_dbs = options["--ccswitch-db"]
        app = options["--app"][-1] if options["--app"] else "auto"
        has_codex_target = bool(codex_homes or skills_dirs)
        has_explicit_targets = bool(target_dirs or has_codex_target or claude_homes or dsh_homes)
        complete = {
            "all": bool(target_dirs and has_codex_target and claude_homes),
            "both": bool(target_dirs and has_codex_target and not (claude_homes or dsh_homes)),
            "antigravity": bool(target_dirs and not (codex_homes or skills_dirs or claude_homes or dsh_homes)),
            "codex": bool((codex_homes or skills_dirs) and not (target_dirs or claude_homes or dsh_homes)),
            "claude": bool(claude_homes and not (target_dirs or codex_homes or skills_dirs or dsh_homes)),
            "dsh": bool(dsh_homes and not (target_dirs or codex_homes or skills_dirs or claude_homes)),
            # install.py 的 auto 模式在指定任一目标后只同步显式选中的客户端。
            "auto": has_explicit_targets,
        }.get(app, False)
        if complete and ("--no-zotero" in switches or "--uninstall" in switches):
            sandbox_targets = target_dirs + skills_dirs + codex_homes + claude_homes + dsh_homes + ccswitch_dbs
            if "--purge-ccswitch-legacy" in switches and ccswitch_dbs:
                db_path = _unquote_shell_word(ccswitch_dbs[-1]).replace(chr(92), "/")
                db_parent = posixpath.dirname(db_path)
                sandbox_targets += [posixpath.join(db_parent, name) for name in ("skills", "backups")]
            if all(
                value and (base_cwd is not None or _is_anchored_path_str(_unquote_shell_word(value)))
                and _is_write_target_allowed(
                    value, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
                    wsl_distribution, msys_shell=msys_shell,
                ) for value in sandbox_targets
            ):
                continue
        return (
            "执行全局配置同步安装 (将更新本机 ~/.gemini/config、~/.codex、~/.claude 或 ~/.dsh)",
            "~/.gemini/config/plugins/user-guard, ~/.codex, ~/.claude, ~/.dsh",
            _compact_snippet(m_inst.group(0)),
        )
    return None


_HARNESS_CLI_WRITE_FLAGS = (
    "--output", "--output-md", "--save-baseline", "--emit-spec",
    "--save-ticket", "--out-dir", "--packet-dir", "--plan-dir",
    "--emit-rebased-case", "--emit-downgraded-case", "--manifest-out",
    "--sync-generation",
)


def _match_harness_write_flag(low_opt: str) -> Optional[str]:
    if low_opt in _HARNESS_CLI_WRITE_FLAGS:
        return low_opt
    if low_opt.startswith("--") and len(low_opt) >= 5 and low_opt not in ("--no-redact-output",):
        hits = [fl for fl in _HARNESS_CLI_WRITE_FLAGS if fl.startswith(low_opt)]
        if hits:
            return hits[0]
    return None
_GIT_EXEC_CONFIG_KEYS = (
    "core.fsmonitor", "core.sshcommand", "core.hooks", "core.editor",
    "core.pager", "diff.external", "gpg.program", "gpg.ssh.program",
    "credential.helper", "uploadpack.", "receivepack.",
)


def _is_trusted_installed_guard_path(cand: str, base_cwd: Optional[str]) -> bool:
    try:
        raw_p = Path(cand).expanduser()
        resolved = (raw_p if raw_p.is_absolute() else (Path(base_cwd or Path.cwd()) / raw_p)).resolve()
        plugin_root = HOOKS_DIR.parent.resolve()
        return _is_inside_dir(resolved, plugin_root)
    except OSError:
        return False


def _is_protected_guard_state_file(cand: str, base_cwd: Optional[str]) -> bool:
    """拦截通过 --output 等参数直接覆写 hooks/state 根级受保护状态文件（允许 dispatch_plans 子目录）。"""
    try:
        raw_p = Path(cand).expanduser()
        resolved = (raw_p if raw_p.is_absolute() else (Path(base_cwd or Path.cwd()) / raw_p)).resolve()
    except OSError:
        return False
    norm = resolved.as_posix().lower()
    if "/dispatch_plans/" in norm or norm.endswith("/dispatch_plans"):
        return False
    base_name = resolved.name.lower()
    if base_name in ("policy.json", "lifecycle.log") or base_name.endswith((
        "_status_guard.json", "_handoff_gate.json", "_repeat_guard.json", ".pub_intent.json",
    )):
        return True
    state_roots = [HOOKS_DIR / "state"]
    env_st = os.environ.get("CAE_CALLER_STATE_DIR")
    if env_st:
        state_roots.append(Path(env_st))
    for st_root in state_roots:
        try:
            st_res = st_root.resolve()
            if _is_inside_dir(resolved, st_res) and not _is_inside_dir(resolved, st_res / "dispatch_plans"):
                return True
        except OSError:
            continue
    return False


def _detect_managed_cli_output_mutation(
    cmd_tokens: List[str],
    effective_cwd: Optional[str],
    allowed_norm_keys: Any,
    allowed_resolved_keys: Any,
    allow_os_temp: bool,
    wsl_distribution: Optional[str],
    msys_shell: bool,
    clause: str,
    *,
    local_vars: Optional[Dict[str, str]] = None,
    allow_dynamic_unresolved: bool = False,
) -> Optional[Tuple[str, str, str]]:
    names = [_dispatch_command_name(tok) for tok in cmd_tokens]
    managed_script = next((n for n in ("cae_harness.py", "axiom_gate.py", "fleet_state.py", "cloud_handoff_guard.py") if n in names), None)
    if managed_script is None:
        return None
    tail = cmd_tokens[names.index(managed_script) + 1 :]
    i = 0
    while i < len(tail):
        tok = tail[i]
        low = tok.lower()
        flag_matched: Optional[str] = None
        raw_val: Optional[str] = None
        if "=" in low and low.startswith("--"):
            opt_part, val_part = tok.split("=", 1)
            matched = _match_harness_write_flag(opt_part.lower())
            if matched:
                flag_matched = matched
                raw_val = val_part
            i += 1
        else:
            matched = _match_harness_write_flag(low)
            if matched and i + 1 < len(tail):
                flag_matched = matched
                raw_val = tail[i + 1]
                i += 2
            else:
                i += 1
        if flag_matched and raw_val:
            unq = _substitute_shell_local_vars(_unquote_shell_word(raw_val), local_vars or {})
            exp = _expand_host_vars(unq, base_cwd=effective_cwd)
            if _has_unexpanded_dynamic_var(exp, is_cmd_or_win=(wsl_distribution is not None)):
                if not allow_dynamic_unresolved:
                    return f"{managed_script} 输出参数指向未解析动态路径 ({flag_matched})", raw_val, _compact_snippet(clause)
                continue
            if _is_protected_guard_state_file(exp, effective_cwd):
                return f"覆写受保护门禁状态文件 ({managed_script} {flag_matched})", raw_val, _compact_snippet(clause)
            if not _is_write_target_allowed(
                exp, effective_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
            ):
                return f"{managed_script} 写输出越界 ({flag_matched})", raw_val, _compact_snippet(clause)
    return None


def _detect_git_option_or_subcmd_mutation(
    cmd_tokens: List[str],
    effective_cwd: Optional[str],
    allowed_norm_keys: Any,
    allowed_resolved_keys: Any,
    allow_os_temp: bool,
    wsl_distribution: Optional[str],
    msys_shell: bool,
    clause: str,
    *,
    local_vars: Optional[Dict[str, str]] = None,
) -> Optional[Tuple[str, str, str]]:
    git_cwd = effective_cwd
    git_wt_or_dir_cands: List[Tuple[str, str]] = []
    i = 1
    n = len(cmd_tokens)
    subcmd = ""
    while i < n:
        tok = cmd_tokens[i]
        low = tok.lower()
        if low in ("--work-tree", "--git-dir") and i + 1 < n:
            git_wt_or_dir_cands.append((low, cmd_tokens[i + 1]))
            i += 2
            continue
        if low.startswith(("--work-tree=", "--git-dir=")):
            opt_k, opt_v = tok.split("=", 1)
            git_wt_or_dir_cands.append((opt_k.lower(), opt_v))
            i += 1
            continue
        if tok == "-C" and i + 1 < n:
            c_exp = _expand_host_vars(_unquote_shell_word(cmd_tokens[i + 1]), base_cwd=git_cwd)
            git_cwd = _ast_resolve_cwd(c_exp, git_cwd) if not _has_unexpanded_dynamic_var(c_exp) else None
            i += 2
            continue
        if tok.startswith("-C") and len(tok) > 2:
            c_exp = _expand_host_vars(_unquote_shell_word(tok[2:]), base_cwd=git_cwd)
            git_cwd = _ast_resolve_cwd(c_exp, git_cwd) if not _has_unexpanded_dynamic_var(c_exp) else None
            i += 1
            continue
        if tok == "-c" and i + 1 < n:
            kv = _unquote_shell_word(cmd_tokens[i + 1])
            ck, _, cv = kv.partition("=")
            ck = ck.strip().lower()
            cv_clean = cv.strip().strip("\"'").lower()
            is_safe_pager = (ck == "core.pager" or ck.startswith("pager.")) and cv_clean in ("", "cat", "false", "off", "0", "none")
            if not is_safe_pager and (
                ck.startswith(_GIT_EXEC_CONFIG_KEYS)
                or ck.startswith(("alias.", "pager.", "filter.", "protocol."))
                or (ck.startswith("diff.") and ck.endswith((".textconv", ".command")))
            ):
                return "Git 危险动态命令配置注入 (git -c)", kv, _compact_snippet(clause)
            i += 2
            continue
        if low.startswith("-c") and len(tok) > 2 and "=" in tok:
            kv = _unquote_shell_word(tok[2:])
            ck, _, cv = kv.partition("=")
            ck = ck.strip().lower()
            cv_clean = cv.strip().strip("\"'").lower()
            is_safe_pager = (ck == "core.pager" or ck.startswith("pager.")) and cv_clean in ("", "cat", "false", "off", "0", "none")
            if not is_safe_pager and (
                ck.startswith(_GIT_EXEC_CONFIG_KEYS)
                or ck.startswith(("alias.", "pager.", "filter.", "protocol."))
                or (ck.startswith("diff.") and ck.endswith((".textconv", ".command")))
            ):
                return "Git 危险动态命令配置注入 (git -c)", kv, _compact_snippet(clause)
            i += 1
            continue
        if not tok.startswith("-"):
            subcmd = low
            i += 1
            break
        i += 1
    rest = cmd_tokens[i:]
    if git_wt_or_dir_cands and subcmd not in _shell_lex.READONLY_GIT_SUBCOMMANDS:
        for opt_k, opt_v in git_wt_or_dir_cands:
            subbed_wt = _substitute_shell_local_vars(_unquote_shell_word(opt_v), local_vars or {})
            exp_wt = _expand_host_vars(subbed_wt, base_cwd=git_cwd)
            if _has_unexpanded_dynamic_var(exp_wt, is_cmd_or_win=(wsl_distribution is not None)) or not _is_write_target_allowed(
                exp_wt, git_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
            ):
                return f"Git 跨工作区树或仓库变更 ({opt_k})", opt_v, _compact_snippet(clause)
    if subcmd == "reflog":
        act = next((a.lower() for a in rest if a and not a.startswith("-")), "show")
        if act in ("expire", "delete"):
            return f"清理或删除 Git 引用日志 (git reflog {act})", f"reflog {act}", _compact_snippet(clause)
    if subcmd == "push":
        if not _git_push_is_readonly(rest):
            return "推送远端仓库分支或标签 (git push)", "<REMOTE_GIT_PUSH>", _compact_snippet(clause)
    if subcmd == "tag" and not _git_tag_is_readonly(rest):
        return "创建、移动或删除 Git 标签 (git tag)", "<GIT_TAG_MUTATION>", _compact_snippet(clause)
    j = 0
    while j < len(rest):
        arg = rest[j]
        al = arg.lower()
        out_cand: Optional[str] = None
        allow_short_o = subcmd not in ("ls-files", "grep")
        if (al == "--output" or (allow_short_o and al == "-o")) and j + 1 < len(rest):
            out_cand = rest[j + 1]
            j += 2
        elif al.startswith("--output="):
            out_cand = arg.split("=", 1)[1]
            j += 1
        elif allow_short_o and arg.startswith("-o") and not arg.startswith("--") and len(arg) > 2:
            out_cand = arg[2:]
            j += 1
        else:
            j += 1
        if out_cand:
            subbed_o = _substitute_shell_local_vars(_unquote_shell_word(out_cand), local_vars or {})
            exp_o = _expand_host_vars(subbed_o, base_cwd=git_cwd)
            if _has_unexpanded_dynamic_var(exp_o, is_cmd_or_win=(wsl_distribution is not None)) or not _is_write_target_allowed(
                exp_o, git_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
            ):
                return "Git 输出文件越界写入 (git --output/-o)", out_cand, _compact_snippet(clause)
    return None


_TRUSTED_SYSTEM_EXEC_PREFIXES = (
    "/bin/", "/usr/bin/", "/usr/local/bin/", "/sbin/", "/usr/sbin/",
    "/opt/homebrew/bin/", "/snap/bin/", "/nix/store/",
)
_SCRIPT_INTERPRETER_HEADS = (
    "python", "python3", "python3.11", "python3.12", "python3.13", "py",
    "perl", "ruby", "node", "lua", "julia", "php", "rscript", "cscript", "wscript",
)


def _is_trusted_system_binary_path(cand: str, base_cwd: Optional[str]) -> bool:
    norm = str(cand or "").replace("\\", "/")
    low = norm.lower()
    if any(low.startswith(pfx) for pfx in _TRUSTED_SYSTEM_EXEC_PREFIXES):
        return True
    if re.match(r"^[a-z]:/(?:windows/system32|program files|program files \(x86\))/", low):
        return True
    try:
        home_posix = Path.home().resolve().as_posix().rstrip("/")
        raw_p = Path(cand).expanduser()
        res_posix = (raw_p if raw_p.is_absolute() else (Path(base_cwd or Path.cwd()) / raw_p)).resolve().as_posix()
        for rel_bin in ("/.elan/bin/", "/.cargo/bin/", "/.local/bin/", "/.pyenv/", "/miniconda", "/anaconda"):
            if res_posix.startswith(home_posix + rel_bin):
                return True
    except OSError:
        pass
    if _is_trusted_installed_guard_path(cand, base_cwd):
        return True
    try:
        raw_c = Path(cand).expanduser()
        abs_c = raw_c if raw_c.is_absolute() else (Path(base_cwd or Path.cwd()) / raw_c)
        if _is_trusted_readonly_skill_root(abs_c):
            return True
        repo_anc = HOOKS_DIR.parents[2] if len(HOOKS_DIR.parents) >= 3 else None
        if (
            repo_anc is not None
            and (repo_anc / "template" / "user-guard" / "plugin.json").is_file()
            and _is_inside_dir(abs_c, repo_anc)
            and not _has_link_between(abs_c, repo_anc)
        ):
            return True
    except OSError:
        pass
    return False


def _detect_external_shell_script_invocation(
    head_low: str,
    cmd_tokens: List[str],
    effective_cwd: Optional[str],
    allowed_norm_keys: Any,
    allowed_resolved_keys: Any,
    allow_os_temp: bool,
    wsl_distribution: Optional[str],
    msys_shell: bool,
    clause: str,
    *,
    local_vars: Optional[Dict[str, str]] = None,
    allow_dynamic_unresolved: bool = False,
) -> Optional[Tuple[str, str, str]]:
    _managed_entry_names = ("cae_harness.py", "axiom_gate.py", "fleet_state.py", "cloud_handoff_guard.py", "install.py", "install.ps1", "install.sh")
    raw_head_unq = _substitute_shell_local_vars(_unquote_shell_word(cmd_tokens[0]), local_vars or {})
    raw_head_base = Path(raw_head_unq.replace("\\", "/")).name.lower()
    if raw_head_unq == "__UGUARD_STDIN_SCRIPT_BODY__":
        return "通过标准输入 Heredoc 执行未受审非 Python 脚本", "<heredoc_script>", _compact_snippet(clause)
    if ("/" in raw_head_unq or "\\" in raw_head_unq) and head_low not in ("cd", "chdir", "pushd") and raw_head_base not in _managed_entry_names:
        exp_head = _expand_host_vars(raw_head_unq, base_cwd=effective_cwd)
        if _has_unexpanded_dynamic_var(exp_head, is_cmd_or_win=(wsl_distribution is not None)):
            if not allow_dynamic_unresolved:
                return "直接执行未解析动态路径程序", cmd_tokens[0], _compact_snippet(clause)
        elif not _is_trusted_system_binary_path(exp_head, effective_cwd) and not _is_write_target_allowed(
            exp_head, effective_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
        ):
            return f"直接执行工作区外脚本或可执行文件 ({cmd_tokens[0]})", cmd_tokens[0], _compact_snippet(clause)

    is_py_or_interp = head_low in _SCRIPT_INTERPRETER_HEADS or bool(re.fullmatch(r"python3\.[0-9]+", head_low))
    if not is_py_or_interp and head_low not in ("bash", "sh", "zsh", "dash", "ksh", "mksh", "ash", "pwsh", "powershell", "source", "."):
        return None
    i = 1
    n = len(cmd_tokens)
    script_arg: Optional[str] = None
    while i < n:
        tok = cmd_tokens[i]
        low = tok.lower()
        if is_py_or_interp:
            if tok == "--":
                if i + 1 < n:
                    script_arg = cmd_tokens[i + 1]
                break
            if low in ("-c", "-m", "-e", "--eval", "--version", "-v", "-h", "--help"):
                return None
            if head_low in ("perl", "ruby", "node", "lua", "php") and (low.startswith(("-e", "-m")) and len(low) > 2):
                return None
            if low in ("-w", "-x") and head_low.startswith("python") and i + 1 < n:
                # python -W ignore / -X utf8 take 1 option value
                i += 2
                continue
            if tok in ("-W", "-X", "--check-hash-based-pycs") and i + 1 < n:
                i += 2
                continue
            if tok.startswith("-"):
                i += 1
                continue
            script_arg = tok
            break
        elif head_low in ("pwsh", "powershell"):
            if low in ("-file", "-f") and i + 1 < len(cmd_tokens):
                script_arg = cmd_tokens[i + 1]
                break
            if low in ("-executionpolicy", "-ep", "-windowstyle", "-w", "-inputformat", "-outputformat", "-configurationname", "-workingdirectory") and i + 1 < n:
                i += 2
                continue
            if low in ("-command", "-c", "-encodedcommand", "-enc", "-ec", "-version", "-v", "-help", "-h", "-?"):
                return None
            if tok.startswith("-"):
                i += 1
                continue
            script_arg = tok
            break
        elif head_low in ("source", "."):
            if tok == "--":
                i += 1
                continue
            script_arg = tok
            break
        else:
            if tok == "--":
                if i + 1 < n:
                    script_arg = cmd_tokens[i + 1]
                break
            if low in ("--rcfile", "--init-file") and i + 1 < n:
                script_arg = cmd_tokens[i + 1]
                break
            if low.startswith(("--rcfile=", "--init-file=")):
                script_arg = tok.split("=", 1)[1]
                break
            if low in ("--version", "--help", "-s") or re.fullmatch(r"-[a-z]*c", low):
                return None
            if tok in ("-o", "+o", "-O", "+O") and i + 1 < n:
                i += 2
                continue
            if tok.startswith(("-", "+")):
                i += 1
                continue
            script_arg = tok
            break
    if not script_arg:
        return None
    unq = _substitute_shell_local_vars(_unquote_shell_word(script_arg), local_vars or {})
    if not unq or unq == "-":
        return None
    _cand_base_low = Path(unq.replace("\\", "/")).name.lower()
    if _cand_base_low in _managed_entry_names:
        # B1.4: 仅当目标不指向工作区与受信根之外真实存在的伪造同名文件（或已具备合法受管子命令/帮助标志）时委派给受管 CLI 校验器
        _exp_m = _expand_host_vars(unq, base_cwd=effective_cwd)
        _m_phys = _resolve_nearest_existing(_exp_m, effective_cwd)
        _m_real_file = False
        try:
            _raw_mp = Path(_exp_m).expanduser()
            _abs_mp = _raw_mp if _raw_mp.is_absolute() else (Path(effective_cwd or Path.cwd()) / _raw_mp)
            _m_real_file = _abs_mp.is_file()
        except OSError:
            _m_real_file = False
        if not _m_real_file or _is_trusted_system_binary_path(_exp_m, effective_cwd) or _is_write_target_allowed(
            _exp_m, effective_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
        ) or _cand_base_low in ("install.py", "install.ps1", "install.sh"):
            return None
    exp = _expand_host_vars(unq, base_cwd=effective_cwd)
    if _has_unexpanded_dynamic_var(exp, is_cmd_or_win=(wsl_distribution is not None)):
        if allow_dynamic_unresolved:
            return None
        return f"执行未解析动态路径脚本 ({head_low})", script_arg, _compact_snippet(clause)
    if _is_trusted_system_binary_path(exp, effective_cwd):
        return None
    if not _is_write_target_allowed(
        exp, effective_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
    ):
        return f"直接执行项目外脚本 ({head_low})", script_arg, _compact_snippet(clause)
    return None


_PS_CLEANUP_BODY = (
    "$cleanupItems = foreach ($name in $cleanupNames) {",
    "$resolvedItem = (Resolve-Path -LiteralPath (Join-Path $auditRoot $name) -ErrorAction Stop).Path",
    "if (([IO.Path]::GetDirectoryName($resolvedItem) -ne $auditRoot) -or ([IO.Path]::GetFileName($resolvedItem) -ne $name)) { throw 'Unexpected cleanup target' }",
    "$entry = Get-Item -LiteralPath $resolvedItem -Force -ErrorAction Stop",
    "if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected reparse point' }",
    "if ($entry.PSIsContainer -and (Get-ChildItem -LiteralPath $resolvedItem -Recurse -Force -Attributes ReparsePoint -ErrorAction Stop | Select-Object -First 1)) { throw 'Unexpected nested reparse point' }",
    "$entry",
    "}",
    "foreach ($entry in $cleanupItems) { Remove-Item -LiteralPath $entry.FullName -Recurse -Force -ErrorAction Stop }",
)


def _powershell_cleanup_targets(command_line: str) -> List[str]:
    """识别固定清理程序的完整语句序列；只接受字面量根目录与直属子项清单。"""
    if "Remove-Item" not in command_line:
        return []
    lines = [line.strip() for line in command_line.strip().split("\n") if line.strip()]
    if len(lines) == len(_PS_CLEANUP_BODY) + 3 and re.fullmatch(r"'(?:''|[^'])*'", lines[-1]):
        lines.pop()
    if tuple(lines[2:]) != _PS_CLEANUP_BODY:
        return []
    root = re.fullmatch(r"\$auditRoot = \(Resolve-Path -LiteralPath '([^'\r\n*?]+)' -ErrorAction Stop\)\.Path", lines[0])
    items = re.fullmatch(r"\$cleanupNames = @\(([^()]*)\)", lines[1])
    if not root or not items:
        return []
    names = items[1].split(",")
    if len(names) > 64:
        return []
    targets = []
    for item in names:
        match = re.fullmatch(r"""(['"])([A-Za-z0-9._-]+)\1""", item.strip())
        if not match or match[2] in (".", "..") or match[2].endswith("."):
            return []
        targets.append(posixpath.join(root[1].replace("\\", "/"), match[2]))
    return targets


def _powershell_scoped_cleanup_allowed(
    command_line: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str] | _BoundaryRoots,
    allowed_resolved_keys: List[str],
    allow_os_temp: bool,
    wsl_distribution: Optional[str],
    msys_shell: bool,
) -> bool:
    targets = _powershell_cleanup_targets(command_line)
    if isinstance(allowed_norm_keys, _BoundaryRoots):
        for target in targets:
            key = _normalize_cross_env_lexical(target, base_cwd)
            if any(_is_under_norm_key(state, key) for state in allowed_norm_keys.protected_state):
                return False
    return bool(targets) and all(
        _is_write_target_allowed(
            target, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
            wsl_distribution, msys_shell=msys_shell,
        ) for target in (posixpath.dirname(targets[0]), *targets)
    )


def _detect_command_external_mutation(
    command_line: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str],
    allowed_resolved_keys: List[str],
    allow_os_temp: bool = True,
    depth: int = 0,
    wsl_distribution: Optional[str] = None,
    msys_shell: bool = False,
    allow_dynamic_unresolved: bool = False,
) -> Optional[Tuple[str, str, str]]:
    """
    精准检测命令行是否改动项目目录外的业务路径或全局配置。
    返回 None（允许），或 (具体动作说明, 项目外目标路径, 触发语句片段)。
    """
    if not command_line or not command_line.strip():
        return None
    if depth > MAX_WRAPPER_DEPTH:
        return "深层嵌套命令超出静态目录边界审查上限", "<NESTED_DEPTH_EXCEEDED>", _compact_snippet(command_line)
    if _powershell_scoped_cleanup_allowed(
        command_line, base_cwd, allowed_norm_keys, allowed_resolved_keys,
        allow_os_temp, wsl_distribution, msys_shell,
    ):
        return None

    wsl_prefix = _wsl_command_prefix(command_line) if os.name == "nt" else None
    if wsl_prefix and not _outer_shell_operators(wsl_prefix[1]):
        distribution, inner = wsl_prefix
        return _detect_command_external_mutation(
            inner, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth + 1, distribution,
            allow_dynamic_unresolved=allow_dynamic_unresolved,
        )

    # 必须先扫描原命令的命令替换（防止 git commit -m "$(rm -rf /outside)" 被 commit 掩码抹除）
    for raw_inner in _extract_cmd_substitutions(command_line):
        raw_hit = _detect_command_external_mutation(
            raw_inner, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
            depth + 1, wsl_distribution, allow_dynamic_unresolved=allow_dynamic_unresolved,
        )
        if raw_hit:
            return raw_hit
    if (r'\"' in command_line or r'\$' in command_line):
        for ps_inner in _shell_lex.extract_cmd_substitutions(command_line, backslash_escape=False):
            ps_hit = _detect_command_external_mutation(
                ps_inner, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
                depth + 1, wsl_distribution, allow_dynamic_unresolved=allow_dynamic_unresolved,
            )
            if ps_hit:
                return ps_hit

    sanitized = (_COMMIT_MSG_RE.sub(r'\1"__COMMIT_MSG__"', command_line)
                 if "commit" in command_line.casefold() else command_line)

    # 先拆壳并隔离内联 Python，再扫描 Shell；若外层存在尾随重定向或位置参数，同时扫描内层与外层剩余部分。
    unwrapped_pair = _unwrap_shell_script_with_tail(sanitized)
    if unwrapped_pair is not None:
        unwrapped, outer_tail = unwrapped_pair
        if unwrapped == _INVALID_ENCODED_SENTINEL:
            return "PowerShell 编码命令无法静态解码审查 (-EncodedCommand)", "<ENCODED_COMMAND>", _compact_snippet(command_line)
        inner_msys = msys_shell or (
            os.name == "nt"
            and wsl_distribution is None
            and bool(re.match(r"^\s*(?:[\"']?[^\s;|&\"']+[\\/])?(?:bash|sh)(?:\.exe)?\b", sanitized, re.I))
        )
        inner_hit = _detect_command_external_mutation(
            unwrapped, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
            depth + 1, wsl_distribution, msys_shell=inner_msys, allow_dynamic_unresolved=allow_dynamic_unresolved,
        )
        if inner_hit:
            return inner_hit
        if outer_tail:
            top_tail_probes = ["true " + outer_tail]
            if re.search(r"\$(?:[0-9@*]|\{[0-9@*][^}]*\}|argv\b)", unwrapped, re.I):
                top_tail_probes.append(outer_tail)
                top_t_words = _safe_split_tokens(outer_tail)
                if len(top_t_words) >= 2:
                    top_tail_probes.append(" ".join(shlex.quote(w) for w in top_t_words[1:]))
            for top_probe in top_tail_probes:
                tail_hit = _detect_command_external_mutation(
                    top_probe, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
                    depth + 1, wsl_distribution, msys_shell=msys_shell, allow_dynamic_unresolved=allow_dynamic_unresolved,
                )
                if tail_hit:
                    return tail_hit
        return None
    py_blocks, shell_masked = _extract_and_mask_inline_python(sanitized)

    for inner in _extract_cmd_substitutions(shell_masked):
        hit = _detect_command_external_mutation(
            inner, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
            depth + 1, wsl_distribution, allow_dynamic_unresolved=allow_dynamic_unresolved,
        )
        if hit:
            return hit

    # 1. 专项拦截: 单子句顶层 git worktree add 指向项目目录外 (多子句 cd 与 git -C/--work-tree 同时由第 4 步精确复核)
    if len(_split_shell_clauses(shell_masked)) <= 1:
        for m_wt in _GIT_WORKTREE_ADD_RE.finditer(shell_masked):
            if _pos_inside_quotes(shell_masked, m_wt.start()):
                continue
            parsed_wt = _extract_git_worktree_add_target(_safe_split_tokens(m_wt.group(0)), base_cwd)
            if parsed_wt is not None:
                wt_path, wt_cwd, wt_cwd_dyn = parsed_wt
                exp_wt = _expand_host_vars(_unquote_shell_word(wt_path), base_cwd=wt_cwd)
                if (
                    (wt_cwd_dyn and not _is_anchored_path_str(exp_wt))
                    or _has_unexpanded_dynamic_var(exp_wt, is_cmd_or_win=(wsl_distribution is not None))
                    or not _is_write_target_allowed(
                        exp_wt, wt_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution
                    )
                ):
                    return "创建项目外 Git 工作树 (git worktree add)", wt_path, _compact_snippet(m_wt.group(0))

    # 2. PowerShell .NET [IO.File] / [IO.Directory] 写删方法统一在下文逐子句结合 effective_cwd 核验

    # 3. 跟踪目录切换与局部变量，逐子句检查重定向、内联脚本、安装器与写删命令。
    clause_cwd = base_cwd
    local_vars: Dict[str, Optional[str]] = {}
    scanned_py_indices: set[int] = set()
    checked_any_redirect = False
    clauses = _split_shell_clauses(shell_masked)
    if r'\"' in shell_masked:
        ps_clauses = _shell_lex.split_shell_clauses(shell_masked, backslash_escape=False)
        for extra_cl in ps_clauses:
            if extra_cl not in clauses:
                clauses.append(extra_cl)
    for raw_clause in clauses:
        clause = raw_clause.strip()
        if not clause:
            continue
        # 剥离前导控制流关键字（if/elif/while/until 条件子句中的命令同样会真实执行）
        clause = re.sub(r"^(?:(?:else|then|do|if|elif|while|until)\b\s*)+", "", clause, flags=re.IGNORECASE)
        if "__INLINE_PY_" not in clause and not _SHELL_REDIRECT_RE.search(clause) and not _DOTNET_IO_MUTATE_RE.search(clause):
            if _try_record_shell_local_var(clause, clause_cwd, local_vars, wsl_distribution):
                continue
        tokens = _safe_split_tokens(clause)
        effective_cwd = clause_cwd
        idx = 0
        n_tok = len(tokens)
        lookup_only = False
        eval_sub: Optional[str] = None
        while idx < n_tok:
            t = tokens[idx]
            tl = Path(t.replace("\\", "/")).name.lower()
            if tl == "&":
                idx += 1
                continue
            if tl == "env":
                idx += 1
                split_sub = None
                while idx < n_tok and tokens[idx].startswith("-"):
                    fl = tokens[idx]
                    idx += 1
                    if fl == "--":
                        break
                    if fl in ("-u", "--unset") and idx < n_tok:
                        idx += 1
                    elif fl in ("-C", "--chdir") and idx < n_tok:
                        c_arg = _expand_host_vars(_unquote_shell_word(tokens[idx]), base_cwd=effective_cwd)
                        effective_cwd = (
                            None
                            if _has_unexpanded_dynamic_var(c_arg) or (effective_cwd is None and not _is_anchored_path_str(c_arg))
                            else _ast_resolve_cwd(c_arg, effective_cwd)
                        )
                        idx += 1
                    elif fl.startswith("--chdir="):
                        c_arg = _expand_host_vars(_unquote_shell_word(fl.split("=", 1)[1]), base_cwd=effective_cwd)
                        effective_cwd = (
                            None
                            if _has_unexpanded_dynamic_var(c_arg) or (effective_cwd is None and not _is_anchored_path_str(c_arg))
                            else _ast_resolve_cwd(c_arg, effective_cwd)
                        )
                    elif fl in ("-S", "--split-string") and idx < n_tok:
                        split_sub = " ".join(tokens[idx:])
                        break
                    elif fl.startswith("--split-string="):
                        split_sub = _unquote_split_string_payload(
                            fl.split("=", 1)[1] + (" " + " ".join(tokens[idx:]) if idx < n_tok else "")
                        )
                        break
                if split_sub is not None:
                    sub_hit = _detect_command_external_mutation(
                        split_sub, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
                        allow_os_temp, depth + 1, wsl_distribution,
                        allow_dynamic_unresolved=allow_dynamic_unresolved,
                    )
                    if sub_hit:
                        return sub_hit
                    idx = n_tok
                    break
                continue
            wrapped = _shell_lex.consume_leading_wrapper(
                tokens, idx, allow_subsystem=False, allow_wsl_only=True, allow_exec=True,
            )
            if wrapped is not None:
                if wrapped["lookup_only"]:
                    lookup_only = True
                    break
                if wrapped["chdir"]:
                    c_arg = _expand_host_vars(_unquote_shell_word(wrapped["chdir"]), base_cwd=effective_cwd)
                    effective_cwd = (
                        None
                        if _has_unexpanded_dynamic_var(c_arg) or (effective_cwd is None and not _is_anchored_path_str(c_arg))
                        else _ast_resolve_cwd(c_arg, effective_cwd)
                    )
                idx = wrapped["next_idx"]
                continue
            if tl == "eval":
                idx += 1
                if idx < n_tok and tokens[idx] == "--":
                    idx += 1
                eval_sub = " ".join(tokens[idx:]) if idx < n_tok else ""
                break
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
                idx += 1
                continue
            break

        for m_net in _DOTNET_IO_MUTATE_RE.finditer(raw_clause):
            if _pos_inside_quotes(raw_clause, m_net.start()):
                continue
            cls_name, method_name, raw_args = m_net.group(1), m_net.group(2), m_net.group(3)
            parts = _split_dotnet_call_args(raw_args)
            if not parts:
                continue
            m_low = method_name.lower()
            if m_low.startswith("copy") and len(parts) >= 2:
                check_list = [parts[1]]
            elif m_low.startswith("move") and len(parts) >= 2:
                check_list = parts[:2]
            else:
                check_list = parts[:1]
            for cand in check_list:
                subbed_net = _substitute_shell_local_vars(cand, local_vars)
                exp_net = _expand_host_vars(subbed_net, base_cwd=effective_cwd)
                if _has_unexpanded_dynamic_var(exp_net, is_cmd_or_win=True):
                    if allow_dynamic_unresolved:
                        continue
                    return f".NET 文件写删操作 [未解析动态变量路径] ([IO.{cls_name}]::{method_name})", cand, _compact_snippet(m_net.group(0))
                if not _is_write_target_allowed(
                    exp_net, effective_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
                ):
                    return f".NET 文件写删操作 ([IO.{cls_name}]::{method_name})", cand, _compact_snippet(m_net.group(0))

        for m_py in _INLINE_PY_MARKER_RE.finditer(raw_clause):
            py_idx = int(m_py.group(1))
            if 0 <= py_idx < len(py_blocks):
                scanned_py_indices.add(py_idx)
                py_hit = _scan_inline_python_code(
                    py_blocks[py_idx], effective_cwd, allowed_norm_keys, allowed_resolved_keys,
                    allow_os_temp, depth, wsl_distribution,
                    allow_dynamic_unresolved=allow_dynamic_unresolved,
                )
                if py_hit:
                    return py_hit

        if effective_cwd != base_cwd:
            for sub_expr in _extract_cmd_substitutions(raw_clause):
                sub_hit = _detect_command_external_mutation(
                    sub_expr, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
                    allow_os_temp, depth + 1, wsl_distribution,
                    allow_dynamic_unresolved=allow_dynamic_unresolved,
                )
                if sub_hit:
                    return sub_hit

        for m_red in _SHELL_REDIRECT_RE.finditer(raw_clause):
            if _pos_inside_quotes(raw_clause, m_red.start()):
                continue
            checked_any_redirect = True
            red_tok = _unquote_shell_word(m_red.group(1).strip())
            if not red_tok or red_tok.lower() in _NULL_SINKS:
                continue
            subbed_red = _substitute_shell_local_vars(red_tok, local_vars)
            expanded_red = _expand_host_vars(subbed_red, base_cwd=effective_cwd)
            if _has_unexpanded_dynamic_var(expanded_red, is_cmd_or_win=(wsl_distribution is not None)):
                if allow_dynamic_unresolved:
                    continue
                return "Shell 输出重定向写入 [未解析动态变量路径]", red_tok, _compact_snippet(m_red.group(0))
            if not _is_write_target_allowed(
                expanded_red, effective_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, msys_shell=msys_shell
            ):
                return "Shell 输出重定向写入", red_tok, _compact_snippet(m_red.group(0))

        if eval_sub is not None:
            if eval_sub.strip():
                eval_hit = _detect_command_external_mutation(
                    eval_sub, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
                    allow_os_temp, depth + 1, wsl_distribution,
                    allow_dynamic_unresolved=allow_dynamic_unresolved,
                )
                if eval_hit:
                    return eval_hit
            continue

        sub_pair = _unwrap_shell_script_with_tail(clause)
        if sub_pair is None and idx >= 0 and idx < n_tok:
            norm_sub_toks = [_unquote_shell_word(tokens[idx])] + [
                _unquote_shell_word(t) if i_t == 0 else t
                for i_t, t in enumerate(tokens[idx + 1 :])
            ]
            sub_pair = _unwrap_shell_script_with_tail(" ".join(shlex.quote(tok) for tok in norm_sub_toks))
        if sub_pair is not None:
            sub_unwrapped, sub_tail = sub_pair
            if sub_unwrapped == _INVALID_ENCODED_SENTINEL:
                return "PowerShell 编码命令无法静态解码审查 (-EncodedCommand)", "<ENCODED_COMMAND>", _compact_snippet(clause)
            sub_hit = _detect_command_external_mutation(
                sub_unwrapped, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
                allow_os_temp, depth + 1, wsl_distribution,
                allow_dynamic_unresolved=allow_dynamic_unresolved,
            )
            if sub_hit:
                return sub_hit
            if sub_tail:
                tail_probes = ["true " + sub_tail]
                if re.search(r"\$(?:[0-9@*]|\{[0-9@*][^}]*\}|argv\b)", sub_unwrapped, re.I):
                    tail_probes.append(sub_tail)
                    t_words = _safe_split_tokens(sub_tail)
                    if len(t_words) >= 2:
                        tail_probes.append(" ".join(shlex.quote(w) for w in t_words[1:]))
                for t_probe in tail_probes:
                    tail_hit = _detect_command_external_mutation(
                        t_probe, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
                        allow_os_temp, depth + 1, wsl_distribution,
                        allow_dynamic_unresolved=allow_dynamic_unresolved,
                    )
                    if tail_hit:
                        return tail_hit
            continue

        if lookup_only or idx >= n_tok:
            continue

        installer_hit = _detect_installer_boundary(
            clause, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
            allow_os_temp, wsl_distribution, msys_shell,
        )
        if installer_hit:
            return installer_hit

        cmd_tokens = tokens[idx:]
        raw_head = cmd_tokens[0]
        head_low = Path(raw_head.replace("\\", "/")).name.lower()
        if head_low.endswith(".exe"):
            head_low = head_low[:-4]

        if head_low in ("cd", "chdir", "set-location", "pushd"):
            cd_raw_arg: Optional[str] = None
            cd_i = 1
            after_ddash = False
            while cd_i < len(cmd_tokens):
                ct = cmd_tokens[cd_i]
                ct_low = ct.lower()
                if not after_ddash:
                    if ct == "--":
                        after_ddash = True
                        cd_i += 1
                        continue
                    if ct_low in ("-path", "-literalpath") and cd_i + 1 < len(cmd_tokens):
                        cd_raw_arg = cmd_tokens[cd_i + 1]
                        break
                    if ct_low in ("/d", "-passthru") or re.fullmatch(r"-[LPpe@]+", ct):
                        cd_i += 1
                        continue
                cd_raw_arg = ct
                break
            if cd_raw_arg is None:
                if head_low in ("cd", "pushd", "set-location"):
                    clause_cwd = str(Path.home())
            else:
                cd_unquoted = _unquote_shell_word(cd_raw_arg)
                if cd_unquoted in ("-", "~-") or (
                    head_low == "pushd" and bool(re.fullmatch(r"[+-]\d+", cd_unquoted))
                ):
                    clause_cwd = None
                else:
                    cd_target = _expand_host_vars(cd_unquoted, base_cwd=effective_cwd)
                    if _has_unexpanded_dynamic_var(
                        cd_target, is_cmd_or_win=(wsl_distribution is not None)
                    ) or (effective_cwd is None and not _is_anchored_path_str(cd_target)):
                        clause_cwd = None
                    else:
                        clause_cwd = _ast_resolve_cwd(cd_target, effective_cwd)
            continue

        if head_low == "git":
            parsed_wt = _extract_git_worktree_add_target(cmd_tokens, effective_cwd)
            if parsed_wt is not None:
                wt_path, wt_cwd, wt_cwd_dyn = parsed_wt
                exp_wt = _expand_host_vars(_unquote_shell_word(wt_path), base_cwd=wt_cwd)
                if (
                    (wt_cwd_dyn and not _is_anchored_path_str(exp_wt))
                    or _has_unexpanded_dynamic_var(exp_wt, is_cmd_or_win=(wsl_distribution is not None))
                    or not _is_write_target_allowed(
                        exp_wt, wt_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution
                    )
                ):
                    return "创建项目外 Git 工作树 (git worktree add)", wt_path, _compact_snippet(clause)
            git_hit = _detect_git_option_or_subcmd_mutation(
                cmd_tokens, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
                allow_os_temp, wsl_distribution, msys_shell, clause,
                local_vars=local_vars,
            )
            if git_hit is not None:
                return git_hit
            continue

        harness_out_hit = _detect_managed_cli_output_mutation(
            cmd_tokens, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
            allow_os_temp, wsl_distribution, msys_shell, clause,
            local_vars=local_vars,
            allow_dynamic_unresolved=allow_dynamic_unresolved,
        )
        if harness_out_hit is not None:
            return harness_out_hit

        shell_script_hit = _detect_external_shell_script_invocation(
            head_low, cmd_tokens, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
            allow_os_temp, wsl_distribution, msys_shell, clause,
            local_vars=local_vars,
            allow_dynamic_unresolved=allow_dynamic_unresolved,
        )
        if shell_script_hit is not None:
            return shell_script_hit

        if head_low == "gh" and len(cmd_tokens) >= 3 and cmd_tokens[1].lower() == "release":
            gh_act = cmd_tokens[2].lower()
            if gh_act in ("create", "edit", "delete", "upload", "delete-asset") and cmd_tokens[3:] not in (["-h"], ["--help"]):
                return f"发布或修改远端 GitHub Release (gh release {gh_act})", "<GH_RELEASE_MUTATION>", _compact_snippet(clause)

        if head_low in ("julia", "node", "nodejs", "deno", "bun") and any(
            t in ("-e", "--eval", "-p", "--print") for t in cmd_tokens[1:]
        ):
            if not allow_dynamic_unresolved and re.search(
                r"\b(?:write|writeFile|writeFileSync|appendFile|appendFileSync|rm|rmSync|rmdir|unlink|unlinkSync|"
                r"mv|cp|mkdir|mkpath|open|child_process|execSync|spawn|spawnSync)\s*\(",
                clause,
            ):
                return f"内联动态脚本含潜在写操作或子进程调用 ({raw_head})", "<DYNAMIC_UNRESOLVED>", _compact_snippet(clause)

        if head_low in _RPC_EXEC_VERBS and _CONVERSATION_DELETE_RPC_RE.search(clause):
            return (
                "调用本地会话删除接口 (ConversationService/DeleteConversation)",
                "<CONVERSATION_DELETE_RPC>",
                _compact_snippet(clause),
            )

        action_label: Optional[str] = None
        targets: List[str] = []

        if head_low in _SHELL_DELETE_VERBS:
            action_label = f"删除文件或目录 ({raw_head})"
            targets = _extract_clause_path_targets(cmd_tokens, copy_dest_only=False, head_low=head_low)
        elif head_low in _SHELL_CREATE_WRITE_VERBS:
            action_label = f"创建或写入文件/目录 ({raw_head})"
            targets = _extract_clause_path_targets(cmd_tokens, copy_dest_only=False, head_low=head_low)
        elif head_low in _SHELL_MOVE_VERBS:
            action_label = f"移动或重命名路径 ({raw_head})"
            targets = _extract_clause_path_targets(cmd_tokens, copy_dest_only=False, head_low=head_low)
        elif head_low in _SHELL_COPY_VERBS:
            action_label = f"复制写入外部路径 ({raw_head})"
            targets = _extract_clause_path_targets(cmd_tokens, copy_dest_only=True, head_low=head_low)
        elif head_low in _SHELL_LINK_VERBS:
            action_label = f"创建链接写入外部路径 ({raw_head})"
            targets = _extract_clause_path_targets(cmd_tokens, copy_dest_only=True, head_low=head_low)
        elif head_low in ("sed", "perl"):
            has_inplace = any(
                t == "--in-place" or t.startswith("--in-place=") or t.startswith("-i")
                or (t.startswith("-") and not t.startswith("--") and "i" in t[1:])
                for t in cmd_tokens[1:]
            )
            if has_inplace:
                action_label = f"原地修改文件 ({raw_head} -i)"
                targets = _extract_clause_path_targets(cmd_tokens, copy_dest_only=False, head_low=head_low)

        if action_label and targets:
            for cand in targets:
                if not cand:
                    continue
                unq_cand = _unquote_shell_word(cand).rstrip(",")
                subbed_cand = _substitute_shell_local_vars(unq_cand, local_vars)
                expanded_cand = _expand_host_vars(subbed_cand, base_cwd=effective_cwd)
                is_win_verb = head_low in ("rd", "del", "erase", "md", "move", "ren", "rename", "copy", "xcopy", "robocopy", "mklink")
                if _has_unexpanded_dynamic_var(
                    expanded_cand, is_cmd_or_win=(is_win_verb or wsl_distribution is not None)
                ):
                    if allow_dynamic_unresolved:
                        continue
                    return f"{action_label} [未解析动态变量路径]", cand, _compact_snippet(clause)
                command_distribution = wsl_distribution
                if wsl_distribution is not None and any(
                    Path(tok.replace("\\", "/")).name.casefold() in REMOTE_OR_SUBSYSTEM_WRAPPERS | {"chroot", "nsenter"}
                    for tok in tokens[:idx + 1]
                ):
                    command_distribution = None
                if not _is_write_target_allowed(
                    expanded_cand, effective_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, command_distribution, msys_shell=msys_shell
                ):
                    return action_label, cand, _compact_snippet(clause)

    for py_idx, block in enumerate(py_blocks):
        if py_idx not in scanned_py_indices:
            py_hit = _scan_inline_python_code(
                block, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth, wsl_distribution,
                allow_dynamic_unresolved=allow_dynamic_unresolved,
            )
            if py_hit:
                return py_hit
    if not checked_any_redirect:
        for m_red in _SHELL_REDIRECT_RE.finditer(shell_masked):
            if _pos_inside_quotes(shell_masked, m_red.start()):
                continue
            red_tok = _unquote_shell_word(m_red.group(1).strip())
            if not red_tok or red_tok.lower() in _NULL_SINKS:
                continue
            expanded_red = _expand_host_vars(red_tok, base_cwd=base_cwd)
            if _has_unexpanded_dynamic_var(expanded_red, is_cmd_or_win=(wsl_distribution is not None)):
                if allow_dynamic_unresolved:
                    continue
                return "Shell 输出重定向写入 [未解析动态变量路径]", red_tok, _compact_snippet(m_red.group(0))
            if not _is_write_target_allowed(
                expanded_red, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution
            ):
                return "Shell 输出重定向写入", red_tok, _compact_snippet(m_red.group(0))

    return None


def _heavy_min_streams() -> int:
    profile = user_words.load_fleet_profile(HOOKS_DIR)
    config = profile.get("dispatch_confirmation", {})
    if not config:
        config = profile.get("runtime_tunables", {}).get("dispatch_confirmation", {})
    try:
        return max(1, int(config.get("heavy_min_streams", 2)))
    except (TypeError, ValueError, OverflowError):
        return 2


_AGY_TOOL_ALIASES_LOWER: Dict[str, str] = {
    k.lower(): v for k, v in handoff_gate.AGY_TOOL_ALIASES.items()
}


def _native_tool_name(name: str) -> str:
    base = name.rsplit(".", 1)[-1].rsplit("__", 1)[-1].rsplit(":", 1)[-1]
    return _AGY_TOOL_ALIASES_LOWER.get(base.lower(), base)


def _native_dispatch(name: str, args: Dict[str, Any]) -> bool:
    return name in ("invoke_subagent", "spawn_agent", "Agent", "Task", "run_workflow") or (
        name == "swarm" and str(args.get("action") or args.get("Action")).lower() == "add")


def _native_call_stream_weight(name: str, args: Any) -> int:
    if isinstance(args, dict):
        if name == "swarm":
            tasks = args.get("tasks") if "tasks" in args else args.get("Tasks")
            if isinstance(tasks, list) and tasks:
                return len(tasks)
            raw_n = args.get("n") if "n" in args else args.get("N")
            if isinstance(raw_n, int) and not isinstance(raw_n, bool) and raw_n > 0:
                return raw_n
        subagents = args.get("Subagents") if "Subagents" in args else args.get("subagents")
        if isinstance(subagents, list) and subagents:
            return len(subagents)
    return 1


def _dispatch_transcript(payload: Dict[str, Any]) -> Optional[Path]:
    raw = payload.get("transcriptPath") or payload.get("transcript_path")
    return user_words.resolve_compact_transcript_path(Path(raw).expanduser()) if raw else None


def _native_channel(name: str) -> str:
    return {"run_workflow": "native_workflow", "swarm": "native_swarm"}.get(name, "native_subagent")


def _native_turn_snapshot(payload: Dict[str, Any], *, all_turns=False) -> Tuple[str, List[Dict[str, Any]]]:
    """读取原生调用；派工按当前回合计数并排除已拒调用与本步重复统计，完工核验可保留全部可见回合。"""
    path = _dispatch_transcript(payload)
    turn, calls = "initial", []
    if path is None:
        return turn, calls
    calls_by_id: Dict[str, Dict[str, Any]] = {}
    batch_slots: List[Optional[Dict[str, Any]]] = []

    def _settle_open_batch() -> None:
        for slot in batch_slots:
            if slot is not None:
                slot["pending"] = False
        batch_slots.clear()

    try:
        with path.open("rb") as source:
            for index, line in enumerate(source):
                try:
                    entry = json.loads(user_words.decode_jsonl_line(line))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(entry, dict):
                    continue
                typ = entry.get("type")
                rec = entry.get("payload") if typ == "response_item" else None
                if typ == "USER_INPUT" or entry.get("source") == "USER_EXPLICIT" or user_words.transcript_user_text(entry, path):
                    _settle_open_batch()
                    turn = "turn_" + hashlib.sha256(str(index).encode("ascii") + b":" + line).hexdigest()[:24]
                    if not all_turns:
                        calls = []
                        calls_by_id.clear()
                if typ == "PLANNER_RESPONSE":
                    raw_tcs = entry.get("tool_calls")
                    if isinstance(raw_tcs, list) and raw_tcs:
                        _settle_open_batch()
                        for call in raw_tcs:
                            if not isinstance(call, dict):
                                continue
                            name = _native_tool_name(str(call.get("name") or ""))
                            args = call.get("args", call.get("arguments", call.get("input", {})))
                            if isinstance(args, str):
                                try:
                                    args = json.loads(args)
                                except (ValueError, RecursionError):
                                    args = {}
                            cid = str(call.get("call_id") or call.get("id") or "")
                            if isinstance(args, dict) and _native_dispatch(name, args):
                                item = {"name": name, "args": args, "index": index, "call_id": cid,
                                        "denied": False, "pending": not bool(cid)}
                                calls.append(item)
                                if cid:
                                    calls_by_id[cid] = item
                                else:
                                    batch_slots.append(item)
                            elif not cid:
                                batch_slots.append(None)
                    continue
                if typ in ("GENERIC", "TOOL_RESULT", "TOOL_RESPONSE"):
                    result = entry.get("tool_result")
                    result_dict = result if isinstance(result, dict) else {}
                    raw_out = str(entry.get("content") or result_dict.get("output") or "")
                    is_denied = (
                        "tool call denied by pre-tool hook" in raw_out.lower()
                        or (entry.get("status") == "ERROR" and "重负载派工门禁" in raw_out)
                    )
                    res_cid = user_words._tool_call_id(result_dict) or user_words._tool_call_id(entry)
                    if res_cid and res_cid in calls_by_id:
                        calls_by_id[res_cid]["pending"] = False
                        if is_denied:
                            calls_by_id[res_cid]["denied"] = True
                    elif batch_slots:
                        matched_pos: Optional[int] = None
                        if is_denied and "重负载派工门禁" in raw_out:
                            matched_pos = next((i for i, s in enumerate(batch_slots) if s is not None), None)
                        elif user_words.parse_agy_created_subagent(raw_out) is not None:
                            matched_pos = next(
                                (i for i, s in enumerate(batch_slots) if s is not None and s["name"] == "invoke_subagent"),
                                next((i for i, s in enumerate(batch_slots) if s is not None), None),
                            )
                        elif (
                            re.search(r"running (?:in (?:the )?background|as a background task)", raw_out, re.I)
                            and not re.search(r"Task Description:[^\n]*(?:cae_harness\.py|python|git|\$)", raw_out, re.I)
                            and any(s is not None and s["name"] == "run_workflow" for s in batch_slots)
                        ):
                            matched_pos = next((i for i, s in enumerate(batch_slots) if s is not None and s["name"] == "run_workflow"), None)
                        elif None in batch_slots and re.search(
                            r"(?:Showing lines|Partial read|Command exited|Created file|Made \d+ replacement|Task Description:[^\n]*(?:cae_harness\.py|python|git|\$))",
                            raw_out,
                        ):
                            matched_pos = batch_slots.index(None)
                        if matched_pos is None:
                            matched_pos = 0
                        slot = batch_slots.pop(matched_pos)
                        if slot is not None:
                            slot["pending"] = False
                            if is_denied:
                                slot["denied"] = True
                    continue
                if typ == "user":
                    msg_u = entry.get("message")
                    if isinstance(msg_u, dict) and isinstance(msg_u.get("content"), list):
                        for block in msg_u["content"]:
                            if not isinstance(block, dict) or block.get("type") != "tool_result":
                                continue
                            res_cid = str(block.get("tool_use_id") or "")
                            if res_cid in calls_by_id:
                                calls_by_id[res_cid]["pending"] = False
                                b_content = str(block.get("content") or "")
                                if block.get("is_error") and ("重负载派工门禁" in b_content or "denied" in b_content.lower()):
                                    calls_by_id[res_cid]["denied"] = True
                candidates = list(entry.get("tool_calls") or [])
                msg = entry.get("message")
                if typ == "assistant" and isinstance(msg, dict) and isinstance(msg.get("content"), list):
                    candidates += [b for b in msg["content"] if isinstance(b, dict) and b.get("type") == "tool_use"]
                if isinstance(rec, dict) and rec.get("type") == "function_call":
                    candidates.append(rec)
                for call in candidates:
                    if not isinstance(call, dict):
                        continue
                    name = _native_tool_name(str(call.get("name") or ""))
                    args = call.get("args", call.get("arguments", call.get("input", {})))
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except (ValueError, RecursionError):
                            args = {}
                    if isinstance(args, dict) and _native_dispatch(name, args):
                        cid = str(call.get("call_id") or call.get("id") or "")
                        item = {"name": name, "args": args, "index": index, "call_id": cid,
                                "denied": False, "pending": False}
                        calls.append(item)
                        if cid:
                            calls_by_id[cid] = item
    except OSError:
        pass
    return turn, calls


def _split_tokens_preserve_quotes(segment: str) -> List[str]:
    try:
        return shlex.split(segment, posix=False)
    except ValueError:
        return segment.split()


def _record_dispatch_local_var(clause: str, local_vars: Dict[str, Optional[str]]) -> bool:
    """捕获多子句命令中的本地变量赋值：POSIX 区分大小写（posix:），PowerShell/CMD 大小写不敏感（ci:）。"""
    s = clause.strip()
    m_ps = re.match(r"^\$([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", s)
    if m_ps:
        var_name = m_ps.group(1).lower()
        raw_rhs = m_ps.group(2).strip()
        is_sq = len(raw_rhs) >= 2 and raw_rhs[0] == "'" and raw_rhs[-1] == "'"
        unq_rhs = raw_rhs[1:-1] if is_sq else _unquote_shell_word(raw_rhs)
        rhs = unq_rhs if is_sq else _expand_dispatch_local_vars(unq_rhs, local_vars)
        local_vars[f"ci:{var_name}"] = rhs or None
        return True
    m_cmd = re.match(r"^set\s+\"?([A-Za-z_][A-Za-z0-9_]*)=(.+?)\"?$", s, re.IGNORECASE)
    if m_cmd:
        var_name = m_cmd.group(1).lower()
        rhs = _expand_dispatch_local_vars(_unquote_shell_word(m_cmd.group(2).strip()), local_vars)
        local_vars[f"ci:{var_name}"] = rhs or None
        return True
    m_sh = re.match(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", s)
    if m_sh and len(_safe_split_tokens(s)) <= (2 if s.startswith("export ") else 1):
        var_name = m_sh.group(1)
        raw_rhs = m_sh.group(2).strip()
        is_sq = len(raw_rhs) >= 2 and raw_rhs[0] == "'" and raw_rhs[-1] == "'"
        unq_rhs = raw_rhs[1:-1] if is_sq else _unquote_shell_word(raw_rhs)
        rhs = unq_rhs if is_sq else _expand_dispatch_local_vars(unq_rhs, local_vars)
        local_vars[f"posix:{var_name}"] = rhs or None
        return True
    return False


def _expand_dispatch_local_vars(token: str, local_vars: Dict[str, Optional[str]]) -> str:
    if not token or not local_vars:
        return token
    out = token
    if "$" in out:
        def _repl_dollar(m: re.Match[str]) -> str:
            raw_name = m.group(1) or m.group(2) or ""
            val = local_vars.get(f"posix:{raw_name}")
            if not (isinstance(val, str) and val):
                val = local_vars.get(f"ci:{raw_name.lower()}")
            if not (isinstance(val, str) and val):
                val = local_vars.get(raw_name.lower())
            return val if isinstance(val, str) and val else m.group(0)
        out = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_:])", _repl_dollar, out)
    if "%" in out:
        def _repl_pct(m: re.Match[str]) -> str:
            val = local_vars.get(f"ci:{m.group(1).lower()}") or local_vars.get(m.group(1).lower())
            return val if isinstance(val, str) and val else m.group(0)
        out = re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%", _repl_pct, out)
    return out


def _expand_clause_dispatch_tokens(clause: str, env_vars: Dict[str, Optional[str]]) -> List[str]:
    result: List[str] = []
    for raw_tok in _split_tokens_preserve_quotes(clause):
        if len(raw_tok) >= 2 and raw_tok[0] == "'" and raw_tok[-1] == "'":
            val = raw_tok[1:-1]
        else:
            unq = raw_tok.strip("\"'")
            val = _expand_dispatch_local_vars(unq, env_vars)
        if val:
            result.append(val)
    return result


def _dispatch_commands(command: str, depth: int = 0, local_vars: Optional[Dict[str, Optional[str]]] = None):
    if depth > MAX_WRAPPER_DEPTH:
        return
    env_vars: Dict[str, Optional[str]] = dict(local_vars) if local_vars else {}
    normalized_cmd = _shell_lex.join_powershell_line_continuations(command)
    clauses = _split_shell_clauses(normalized_cmd)
    if r'\"' in normalized_cmd:
        for extra_cl in _shell_lex.split_shell_clauses(normalized_cmd, backslash_escape=False):
            if extra_cl not in clauses:
                clauses.append(extra_cl)
    for raw_clause in clauses:
        clause = raw_clause.strip()
        if not clause:
            continue
        clause = re.sub(
            r"^(?:(?:if|then|else|elif|while|until|do)\b(?:\s+|$)|!\s+)+",
            "",
            clause,
            flags=re.IGNORECASE,
        ).strip()
        if not clause or clause.lower() in ("fi", "done", "esac"):
            continue
        if _record_dispatch_local_var(clause, env_vars):
            continue
        inner_pair = _unwrap_shell_script_with_tail(clause)
        if inner_pair is not None and inner_pair[0] and inner_pair[0] != _INVALID_ENCODED_SENTINEL:
            yield from _dispatch_commands(inner_pair[0], depth + 1, env_vars)
            if inner_pair[1]:
                for tail_sub in _extract_cmd_substitutions(inner_pair[1]):
                    yield from _dispatch_commands(tail_sub, depth + 1, env_vars)
                if re.search(r"\$(?:[0-9@*]|\{[0-9@*][^}]*\}|argv\b)", inner_pair[0], re.I):
                    yield from _dispatch_commands(inner_pair[1], depth + 1, env_vars)
                    t_words_dc = _safe_split_tokens(inner_pair[1])
                    if len(t_words_dc) >= 2:
                        yield from _dispatch_commands(" ".join(shlex.quote(w) for w in t_words_dc[1:]), depth + 1, env_vars)
            continue
        for sub_expr in _extract_cmd_substitutions(clause):
            yield from _dispatch_commands(sub_expr, depth + 1, env_vars)
        tokens = _expand_clause_dispatch_tokens(clause, env_vars)
        while tokens:
            head = Path(tokens[0].replace(chr(92), "/")).name.lower().removesuffix(".exe")
            if head in ("&", "call", "if", "then", "else", "elif", "while", "until", "do", "!") or re.match(
                r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]
            ):
                tokens.pop(0)
                continue
            if head == "env":
                i = 1
                split_sub = None
                while i < len(tokens):
                    fl = tokens[i]
                    if fl == "--":
                        i += 1
                        break
                    if fl in ("-u", "--unset", "-C", "--chdir") and i + 1 < len(tokens):
                        i += 2
                        continue
                    if fl.startswith(("--unset=", "--chdir=")):
                        i += 1
                        continue
                    if fl in ("-S", "--split-string") and i + 1 < len(tokens):
                        split_sub = " ".join(tokens[i + 1:])
                        break
                    if fl.startswith("--split-string="):
                        split_sub = _unquote_split_string_payload(
                            fl.split("=", 1)[1] + (" " + " ".join(tokens[i + 1:]) if i + 1 < len(tokens) else "")
                        )
                        break
                    if fl.startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", fl):
                        i += 1
                        continue
                    break
                if split_sub is not None:
                    yield from _dispatch_commands(split_sub, depth + 1, env_vars)
                    tokens = []
                    break
                tokens = tokens[i:]
                continue
            wrapped = _shell_lex.consume_leading_wrapper(
                tokens, 0, allow_subsystem=False, allow_wsl_only=True, allow_exec=True, allow_systemd_run=True,
            )
            if wrapped is not None:
                if wrapped["lookup_only"]:
                    tokens = []
                    break
                tokens = tokens[wrapped["next_idx"]:]
                if len(tokens) == 1:
                    yield from _dispatch_commands(tokens[0], depth + 1, env_vars)
                    tokens = []
                elif tokens:
                    inner_pair = _unwrap_shell_script_with_tail(" ".join(tokens))
                    if inner_pair is not None and inner_pair[0] and inner_pair[0] != _INVALID_ENCODED_SENTINEL:
                        yield from _dispatch_commands(inner_pair[0], depth + 1, env_vars)
                        if inner_pair[1]:
                            for tail_sub in _extract_cmd_substitutions(inner_pair[1]):
                                yield from _dispatch_commands(tail_sub, depth + 1, env_vars)
                continue
            if head == "cmd":
                marker = next((i for i, token in enumerate(tokens[1:], 1) if token.lower() in ("/c", "/k")), None)
                if marker is None:
                    break
                tokens = tokens[marker + 1:]
            elif head == "start":
                # start 的首个引号参数是窗口标题；空标题会在分词时被移除。
                title = re.search(r'(?:^|\s)start(?:\.exe)?\s+"([^"\n]*)"', clause.strip(), re.I)
                if title and title[1] and tokens[1:]:
                    tokens.pop(1)
                i = 1
                while i < len(tokens) and tokens[i].startswith("/"):
                    flag = tokens[i].lower()
                    i += 2 if flag in ("/d", "/node", "/affinity", "/machine") else 1
                tokens = tokens[i:]
            elif head == "eval":
                i = 2 if len(tokens) >= 2 and tokens[1] == "--" else 1
                if i < len(tokens):
                    yield from _dispatch_commands(" ".join(tokens[i:]), depth + 1, env_vars)
                tokens = []
                break
            elif head in ("bash", "sh", "zsh", "dash", "ksh", "mksh", "ash", "pwsh", "powershell"):
                unw_sub = _unwrap_shell_script_with_tail(" ".join(shlex.quote(t) for t in tokens))
                if unw_sub is not None:
                    if unw_sub[0] and unw_sub[0] != _INVALID_ENCODED_SENTINEL:
                        yield from _dispatch_commands(unw_sub[0], depth + 1, env_vars)
                        if unw_sub[1]:
                            for tail_sub in _extract_cmd_substitutions(unw_sub[1]):
                                yield from _dispatch_commands(tail_sub, depth + 1, env_vars)
                            if re.search(r"\$(?:[0-9@*]|\{[0-9@*][^}]*\}|argv\b)", unw_sub[0], re.I):
                                yield from _dispatch_commands(unw_sub[1], depth + 1, env_vars)
                                t_words_sub = _safe_split_tokens(unw_sub[1])
                                if len(t_words_sub) >= 2:
                                    yield from _dispatch_commands(" ".join(shlex.quote(w) for w in t_words_sub[1:]), depth + 1, env_vars)
                    tokens = []
                    break
                marker = next((i for i, token in enumerate(tokens[1:], 1) if token.lower() == "-command"
                               or re.fullmatch(r"-[a-z]*c", token.lower())), None)
                if marker is None:
                    break
                yield from _dispatch_commands(" ".join(tokens[marker + 1:]), depth + 1, env_vars)
                tokens = []
            else:
                break
            if len(tokens) == 1:
                yield from _dispatch_commands(tokens[0], depth + 1, env_vars)
                tokens = []
            elif tokens:
                inner_pair = _unwrap_shell_script_with_tail(" ".join(tokens))
                if inner_pair is not None and inner_pair[0] and inner_pair[0] != _INVALID_ENCODED_SENTINEL:
                    yield from _dispatch_commands(inner_pair[0], depth + 1, env_vars)
                    if inner_pair[1]:
                        for tail_sub in _extract_cmd_substitutions(inner_pair[1]):
                            yield from _dispatch_commands(tail_sub, depth + 1, env_vars)
        if tokens:
            yield tokens


_NATIVE_READONLY_KINDS = frozenset({
    "research", "browser", "image-generator", "explore", "plan", "explorer",
    "auditor", "critic", "challenger", "success auditor", "sentinel",
    "teamwork_interviewer", "verifier", "reviewer",
})
_NATIVE_EXPLICIT_SLASH_RE = re.compile(
    r"^/(?:teamwork|swarm|boost|plan|grill-me|browser|run-workflow|automation|plugin|learn)(?:\s|$|\[)",
    re.IGNORECASE,
)


def _native_readonly_kind(raw_kind: Any) -> bool:
    kind = str(raw_kind or "self").strip()
    low = kind.lower()
    return low.startswith("readonly-") or low in _NATIVE_READONLY_KINDS


def _native_readonly(args, predicate=_native_readonly_kind):
    if isinstance(args, dict):
        subagents = args.get("Subagents") if "Subagents" in args else args.get("subagents")
        if isinstance(subagents, list) and subagents:
            return all(
                isinstance(item, dict)
                and predicate(
                    item.get("TypeName") or item.get("typeName") or item.get("agent_type") or item.get("subagent_type")
                )
                for item in subagents
            )
    return predicate(
        args.get("TypeName") or args.get("typeName") or args.get("agent_type") or args.get("subagent_type")
    )


def _is_explicit_native_command_turn(payload: Dict[str, Any]) -> bool:
    """识别用户本轮显式键入的宿主原生编排/规划/插件斜杠命令，避免对用户本人主动指令施加二次阻断。"""
    last_raw = user_words.clean_user_content(payload.get("lastUserInput") or payload.get("prompt") or "")
    if last_raw and _NATIVE_EXPLICIT_SLASH_RE.match(last_raw.strip()):
        return True
    path = _dispatch_transcript(payload)
    if path is None or not path.is_file():
        return False
    latest_user = ""
    try:
        with path.open("rb") as source:
            for line in source:
                try:
                    entry = json.loads(user_words.decode_jsonl_line(line))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(entry, dict):
                    continue
                typ = entry.get("type")
                if typ == "USER_INPUT" or entry.get("source") == "USER_EXPLICIT":
                    cleaned = user_words.clean_user_content(
                        entry.get("content") or entry.get("text") or entry.get("user_input") or ""
                    )
                    if cleaned:
                        latest_user = cleaned
                else:
                    ut = user_words.transcript_user_text(entry, path)
                    if ut:
                        latest_user = user_words.clean_user_content(ut)
    except OSError:
        return False
    return bool(latest_user and _NATIVE_EXPLICIT_SLASH_RE.match(latest_user.strip()))


_VERIFIED_TEAMWORK_SLASH_RE = re.compile(r"^\s*(?:@\[[^\]]+\]\s*)*/teamwork(?:\s|$)", re.I)


def _extract_agy_user_input_str(entry: Dict[str, Any]) -> str:
    for key in ("content", "text"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            return val
    ui = entry.get("user_input")
    if isinstance(ui, str) and ui.strip():
        return ui
    if isinstance(ui, dict) and isinstance(ui.get("items"), list):
        parts = [
            str(it.get("text") or "")
            for it in ui["items"]
            if isinstance(it, dict) and str(it.get("text") or "").strip()
        ]
        if parts:
            return "\n".join(parts)
    return ""


def _has_verified_human_teamwork_command(payload: Dict[str, Any]) -> bool:
    """严格双源鉴权：仅当当前并非派生子代理且磁盘真实 transcript.jsonl 中含人类 USER_INPUT /teamwork 指令时返回 True。"""
    if payload.get("_client") in ("codex", "claude") or _is_native_child_subagent_session(payload):
        return False
    path = _dispatch_transcript(payload)
    if path is None or not path.is_file() or is_reparse_or_link(path):
        return False
    try:
        with path.open("rb") as source:
            for line in source:
                try:
                    entry = json.loads(user_words.decode_jsonl_line(line))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(entry, dict):
                    continue
                typ = entry.get("type")
                raw_ut = user_words.transcript_user_text(entry, path)
                if not raw_ut and (typ == "USER_INPUT" or entry.get("source") == "USER_EXPLICIT"):
                    raw_ut = _extract_agy_user_input_str(entry)
                if raw_ut:
                    cleaned = user_words.clean_user_content(raw_ut)
                    if cleaned and _VERIFIED_TEAMWORK_SLASH_RE.match(cleaned.strip()):
                        return True
    except OSError:
        return False
    return False


def _is_native_child_subagent_session(payload: Dict[str, Any]) -> bool:
    """识别 Antigravity 原生派生子代理会话（轨迹首步为 SYSTEM_MESSAGE 且全轨迹无显式 USER_INPUT），防止嵌套派工门禁级联。"""
    if payload.get("_client") in ("codex", "claude"):
        return False
    path = _dispatch_transcript(payload)
    if path is None or not path.is_file():
        return False
    saw_system = False
    try:
        with path.open("rb") as source:
            for idx, line in enumerate(source):
                if idx > 64:
                    break
                try:
                    entry = json.loads(user_words.decode_jsonl_line(line))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(entry, dict):
                    continue
                typ = entry.get("type")
                if typ == "USER_INPUT" or entry.get("source") == "USER_EXPLICIT":
                    return False
                if typ == "SYSTEM_MESSAGE":
                    saw_system = True
    except OSError:
        return False
    return saw_system


_HARNESS_VALUE_OPTIONS = frozenset({
    "--task", "--subtask", "--target", "--file", "--files", "--output", "--receipt",
    "--stream", "--engine", "--model", "--effort", "--kind", "--plan-dir", "--ticket",
    "--user-prompt", "--write-scope", "--verify-cmd", "--spec", "--isolation",
    "--timeout", "--base-ref", "--root", "--allow-from-file", "--max-files",
    "--max-bytes", "--caller", "--reason", "--session-id", "--state-dir", "--log-dir",
    "--shard-count", "--max-shards", "--round", "--prompt", "--role", "--channel",
    "--client", "--agent-type", "--approve-ticket", "--resume-ticket", "--cancel-ticket",
})


def _harness_tail_is_help(tail: List[str]) -> bool:
    i = 0
    n = len(tail)
    while i < n:
        t = tail[i]
        if t == "--":
            break
        if t in ("-h", "--help"):
            return True
        if t in _HARNESS_VALUE_OPTIONS:
            i += 2
            continue
        i += 1
    return False


def _dispatch_option(tokens, name):
    result = None
    for i, token in enumerate(tokens):
        if token.startswith(name + "="):
            result = token.split("=", 1)[1].strip("\"'")
        elif token == name and i + 1 < len(tokens):
            result = tokens[i + 1]
    return result


def _dispatch_multi_options(tokens, name) -> List[str]:
    values: List[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok.startswith(name + "="):
            val = tok.split("=", 1)[1].strip("\"'").strip()
            if val:
                values.append(val)
        elif tok == name and i + 1 < n:
            val = tokens[i + 1].strip("\"'").strip()
            if val:
                values.append(val)
            i += 1
        i += 1
    return values


_HARNESS_METRICS_CACHE: Dict[str, Tuple[int, Any]] = {}


def _resolve_cae_harness_script(anchor_dir: Optional[Path] = None) -> Path:
    base = Path(anchor_dir).resolve() if anchor_dir is not None else HOOKS_DIR
    primary = base.parent / "skills" / "cae-harness" / "scripts" / "cae_harness.py"
    candidates = [
        primary,
        base / "cae_harness.py",
        *(skill_dir / "scripts" / "cae_harness.py" for skill_dir in user_words.global_cae_harness_skill_dirs()),
    ]
    for cand in candidates:
        try:
            if not user_words._is_reparse_or_link(cand) and cand.is_file():
                return cand
        except OSError:
            continue
    return primary


def _load_harness_metrics_module(script: Path) -> Any:
    key = str(script.resolve())
    mtime_ns = script.stat().st_mtime_ns
    cached = _HARNESS_METRICS_CACHE.get(key)
    if cached and cached[0] == mtime_ns:
        return cached[1]
    spec = importlib.util.spec_from_file_location("_guard_harness_metrics", script)
    metrics = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(metrics)
    _HARNESS_METRICS_CACHE[key] = (mtime_ns, metrics)
    return metrics


_SAFE_PAGER_VALUES = frozenset({"", "cat", "true"})
_SAFE_GIT_CORE_PAGER_VALUES = frozenset({"", "cat"})
_SAFE_GIT_CMD_PAGER_VALUES = frozenset({"", "cat", "false", "0", "no", "off"})
_INLINE_PAGER_ASSIGN_RE = re.compile(
    r"""(?:^|[\s;|&(=])(?:\$env:)?(GIT_PAGER|PAGER)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s;|&()]*))""",
    re.I,
)


def _extract_clause_pager_env(
    raw_clause: str,
    mask_clause: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """仅从当前子句未被引号/注释包裹的环境赋值中提取 (GIT_PAGER, PAGER) 末次值，不跨分句或引号内脚本泄漏。"""
    mask = (
        mask_clause
        if (mask_clause is not None and len(mask_clause) == len(raw_clause))
        else _shell_lex.strip_quoted_segments(raw_clause)
    )
    git_pager_val: Optional[str] = None
    pager_val: Optional[str] = None
    for m in _INLINE_PAGER_ASSIGN_RE.finditer(raw_clause):
        var_name = m.group(1).upper()
        if mask[m.start(1):m.end(1)].upper() != var_name:
            continue
        raw_val = next((g for g in m.groups()[1:] if g is not None), "")
        cleaned = raw_val.strip().lower()
        if var_name == "GIT_PAGER":
            git_pager_val = cleaned
        else:
            pager_val = cleaned
    return git_pager_val, pager_val


def _inline_git_pager_disabled(command: str) -> bool:
    """按 Git 优先级（GIT_PAGER 严格高于 PAGER）判定单子句内联赋值是否确证禁用了分页器。"""
    git_pager_val, pager_val = _extract_clause_pager_env(command)
    if git_pager_val is not None:
        return git_pager_val in _SAFE_PAGER_VALUES
    if pager_val is not None:
        return pager_val in _SAFE_PAGER_VALUES
    return False


def _is_persistent_pager_stmt(mask_stmt: str) -> bool:
    stripped = mask_stmt.strip()
    return bool(
        re.match(r"^(?:export|set)\s+", stripped, re.I)
        or re.match(r"^\$env:(?:GIT_PAGER|PAGER)\s*=", stripped, re.I)
    )


def _apply_git_c_pager_spec(
    spec: str,
    core_pager_safe: Optional[bool],
    cmd_pager_safe: Dict[str, bool],
) -> Optional[bool]:
    """精确解析 git -c core.pager=... 与 -c pager.<cmd>=...：仅 core.pager=cat/"" 与 pager.<cmd>=false/cat/"" 视为禁分页。"""
    key, sep, val = spec.partition("=")
    if not sep:
        return core_pager_safe
    k = key.strip().lower()
    v = val.strip().strip("\"'").strip().lower()
    if k == "core.pager":
        return v in _SAFE_GIT_CORE_PAGER_VALUES
    if k.startswith("pager.") and len(k) > len("pager."):
        sub = k[len("pager."):]
        cmd_pager_safe[sub] = v in _SAFE_GIT_CMD_PAGER_VALUES
    return core_pager_safe


def _find_unpaged_git_command(
    command: str,
    depth: int = 0,
    *,
    noninteractive_tty: bool = False,
    inherited_git_pager: Optional[str] = None,
    inherited_pager: Optional[str] = None,
) -> Optional[str]:
    if depth > MAX_WRAPPER_DEPTH or not command or not re.search(r"\bgit\b", command, re.I):
        return None
    masked = _shell_lex.strip_quoted_segments(command)
    chars = list(masked)
    i, n = 0, len(chars)
    while i < n:
        if chars[i] == "$" and i + 1 < n and chars[i + 1] == "(":
            d, j = 1, i + 2
            while j < n and d > 0:
                d += (chars[j] == "(") - (chars[j] == ")")
                j += 1
            for k in range(i, j):
                chars[k] = " "
            i = j
            continue
        i += 1
    masked_no_sub = "".join(chars)
    pos = 0
    stmts: List[Tuple[str, str]] = []
    for m in re.finditer(r"\r?\n|;|&&|\|\|", masked_no_sub):
        stmts.append((command[pos:m.start()], masked_no_sub[pos:m.start()]))
        pos = m.end()
    stmts.append((command[pos:], masked_no_sub[pos:]))
    cur_gp = inherited_git_pager
    cur_pg = inherited_pager
    for raw_stmt, mask_stmt in stmts:
        if not raw_stmt.strip():
            continue
        mask_stripped = mask_stmt.strip()
        if re.match(r"^unset\s+.*\bGIT_PAGER\b", mask_stripped, re.I):
            cur_gp = None
        if re.match(r"^unset\s+.*\bPAGER\b", mask_stripped, re.I):
            cur_pg = None
        if _is_persistent_pager_stmt(mask_stmt):
            stmt_gp, stmt_pg = _extract_clause_pager_env(raw_stmt, mask_stmt)
            if stmt_gp is not None:
                cur_gp = stmt_gp
            if stmt_pg is not None:
                cur_pg = stmt_pg
        if not re.search(r"\bgit\b", raw_stmt, re.I):
            continue
        pipe_parts = list(re.finditer(r"(?<!\|)\|(?!\|)", mask_stmt))
        if pipe_parts:
            last_p = pipe_parts[-1].end()
            raw_stmt, mask_stmt = raw_stmt[last_p:], mask_stmt[last_p:]
        if re.search(r"(?<![2])>", mask_stmt):
            continue
        start_i = 0
        end_i = len(raw_stmt)
        while start_i < end_i and raw_stmt[start_i] in " \t\r\n(":
            start_i += 1
        while end_i > start_i and raw_stmt[end_i - 1] in " \t\r\n)":
            end_i -= 1
        clause = raw_stmt[start_i:end_i]
        mask_clause = mask_stmt[start_i:end_i]
        if not clause:
            continue
        clause_gp, clause_pg = _extract_clause_pager_env(clause, mask_clause)
        eff_gp = clause_gp if clause_gp is not None else cur_gp
        eff_pg = clause_pg if clause_pg is not None else cur_pg
        tokens, inner = _shell_lex.peel_shell_command(clause, respect_pager=False)
        if inner is not None:
            hit = _find_unpaged_git_command(
                inner,
                depth + 1,
                noninteractive_tty=noninteractive_tty,
                inherited_git_pager=eff_gp,
                inherited_pager=eff_pg,
            )
            if hit:
                return hit
            continue
        if tokens:
            head = Path(tokens[0].replace(chr(92), "/")).name.lower().removesuffix(".exe")
            if head == "git":
                gi = 1
                no_pager_flag = False
                explicit_paginate = False
                core_pager_safe: Optional[bool] = None
                cmd_pager_safe: Dict[str, bool] = {}
                subcmd = ""
                while gi < len(tokens):
                    gt = tokens[gi]
                    gl = gt.lower()
                    if gt in ("-P", "--no-pager"):
                        no_pager_flag = True
                        explicit_paginate = False
                        gi += 1
                        continue
                    if gt in ("-p", "--paginate"):
                        explicit_paginate = True
                        no_pager_flag = False
                        gi += 1
                        continue
                    if gl in ("-h", "--help", "-v", "--version"):
                        no_pager_flag = True
                        explicit_paginate = False
                        break
                    if gl.startswith("--config-env="):
                        gi += 1
                        continue
                    if gl.startswith("-c="):
                        core_pager_safe = _apply_git_c_pager_spec(gt[3:], core_pager_safe, cmd_pager_safe)
                        gi += 1
                        continue
                    if gt in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env") and gi + 1 < len(tokens):
                        if gt == "-c":
                            core_pager_safe = _apply_git_c_pager_spec(tokens[gi + 1], core_pager_safe, cmd_pager_safe)
                        gi += 2
                        continue
                    if gt.startswith("-c") and len(gt) > 2:
                        core_pager_safe = _apply_git_c_pager_spec(gt[2:], core_pager_safe, cmd_pager_safe)
                        gi += 1
                        continue
                    if gt.startswith("-"):
                        gi += 1
                        continue
                    subcmd = gl
                    break
                # Git 实际生效优先级：-P/--no-pager > pager.<cmd>=false > GIT_PAGER > core.pager > PAGER
                if no_pager_flag:
                    safe_pager = True
                elif cmd_pager_safe.get(subcmd) is True:
                    safe_pager = True
                elif eff_gp is not None:
                    safe_pager = eff_gp in _SAFE_PAGER_VALUES
                elif subcmd in cmd_pager_safe:
                    safe_pager = cmd_pager_safe[subcmd]
                elif core_pager_safe is not None:
                    safe_pager = core_pager_safe
                elif eff_pg is not None:
                    safe_pager = eff_pg in _SAFE_PAGER_VALUES
                else:
                    safe_pager = False
                if not safe_pager and (explicit_paginate or (not noninteractive_tty and subcmd in ("log", "show", "diff", "reflog", "shortlog"))):
                    rest = [r.lower() for r in tokens[gi + 1:]]
                    if not any(r in ("-h", "--help", "-q", "--quiet") for r in rest) and not (
                        not explicit_paginate and subcmd == "diff" and "--exit-code" in rest
                    ):
                        return " ".join(tokens[:min(len(tokens), 6)])
    return None


_GUI_HANG_HINT_RE = re.compile(r"(?:antigravity|cc-switch|deepseek[\s_-]?harness|codex\.exe)", re.I)
_GUI_PROBE_ARGS = {"--version", "-v", "--help", "-h", "--status"}


def _find_hanging_gui_command(command: str, depth: int = 0) -> Optional[str]:
    """识别在非后台/无 timeout 壳命令中直接调用桌面 GUI 二进制（易忽略 --version 或弹窗挂死）。"""
    if depth > MAX_WRAPPER_DEPTH or not command or not _GUI_HANG_HINT_RE.search(command):
        return None
    for sub_expr in _extract_cmd_substitutions(command):
        hit = _find_hanging_gui_command(sub_expr, depth + 1)
        if hit:
            return hit
    masked = _shell_lex.strip_quoted_segments(command)
    pos = 0
    clauses: List[str] = []
    for m in re.finditer(r"\r?\n|;|&&|\|\||\|", masked):
        clauses.append(command[pos:m.start()])
        pos = m.end()
    clauses.append(command[pos:])
    for raw_clause in clauses:
        clause = raw_clause.strip().strip("()")
        if not clause or not _GUI_HANG_HINT_RE.search(clause):
            continue
        tokens, inner = _shell_lex.peel_shell_command(clause, stop_at_timeout=True)
        if inner is not None:
            hit = _find_hanging_gui_command(inner, depth + 1)
            if hit:
                return hit
            continue
        if not tokens:
            continue
        exec_norm = _unquote_shell_word(tokens[0]).replace("\\", "/")
        exec_low = exec_norm.lower()
        exec_stem = Path(exec_norm).name.lower().removesuffix(".exe")
        is_gui_bin = (
            exec_stem in ("antigravity", "cc-switch", "deepseek-harness", "deepseek harness")
            or exec_low.endswith("/app/codex.exe")
        )
        if is_gui_bin:
            rest = [_unquote_shell_word(t).lower() for t in tokens[1:]]
            if not rest or any(arg in _GUI_PROBE_ARGS for arg in rest):
                return " ".join(tokens[:min(len(tokens), 4)])
    return None


_BARE_HEADLESS_REASON = (
    "【user-guard】禁止直接调用第三方子代理 CLI。请改用 cae_harness.py，"
    "保留声明窗口、非委派挡位、快照核验与额度检查。"
)


def _dispatch_gate_enabled() -> bool:
    return not _is_headless_subtask() and os.environ.get("USER_GUARD_DISABLE_TICKET_GATE") != "1"


def _dispatch_command_name(token: str) -> str:
    return re.sub(r"\.(?:exe|cmd|bat|ps1)$", "", Path(token.replace(chr(92), "/")).name.lower())


def _is_bare_headless_cli(tokens: List[str]) -> bool:
    head, tail = _dispatch_command_name(tokens[0]), tokens[1:]
    low = [t.lower() for t in tail]
    if any(t in low for t in ("--help", "-h", "--version")) or low[:2] in (["auth", "status"], ["plugin", "validate"]) or low[:1] == ["models"]:
        return False
    bare_agy_headless = head == "agy" and (
        "task" in low
        or any(t in ("-p", "--print", "--prompt") for t in low)
        or "--input-format=stream-json" in low
        or any(low[i:i+2] == ["--input-format", "stream-json"] for i in range(len(low)))
    )
    return (head == "codex" and "exec" in low or head == "claude" and any(t in low for t in ("-p", "--print"))
            or head == "dsh" and ("--profile=headless" in low or any(low[i:i+2] == ["--profile", "headless"] for i in range(len(low))))
            or bare_agy_headless)


def _shell_pager_state(payload: Dict[str, Any], tool_name: str, args: Dict[str, Any]) -> Tuple[bool, bool]:
    """返回 (env_pager_disabled, tty_disabled)：遵循 GIT_PAGER > PAGER 优先级，且 tty/pty 冲突时不误判非交互。"""
    env_pager_disabled = False
    env_map = args.get("env") if isinstance(args.get("env"), dict) else None
    if env_map:
        norm_env: Dict[str, Any] = {}
        for env_k, env_v in env_map.items():
            norm_env[str(env_k).strip().upper()] = env_v
        if "GIT_PAGER" in norm_env:
            gp = norm_env["GIT_PAGER"]
            env_pager_disabled = isinstance(gp, str) and gp.strip().lower() in _SAFE_PAGER_VALUES
        elif "PAGER" in norm_env:
            pg = norm_env["PAGER"]
            env_pager_disabled = isinstance(pg, str) and pg.strip().lower() in _SAFE_PAGER_VALUES

    tty_keys = ("tty", "TTY", "pty", "PTY", "interactive", "Interactive", "use_tty", "allocate_tty")
    saw_tty_true = False
    saw_tty_false = False
    for container in (args, payload):
        if not isinstance(container, dict):
            continue
        for key in tty_keys:
            val = container.get(key)
            if val is True:
                saw_tty_true = True
            elif val is False:
                saw_tty_false = True
    is_code_mode = str(tool_name or "").strip().lower() == "code_mode"
    client = str(payload.get("_client") or "").strip().lower()
    native_shell = client in ("claude", "codex") and str(tool_name or "").strip() in (
        "Bash", "PowerShell", "bash", "shell", "shell_command", "exec_command",
    )
    # Claude/Codex 的 shell 工具默认捕获 stdout，不分配交互式 PTY；只有调用方显式
    # 传入 tty/pty=True 时才按交互终端处理。
    tty_disabled = (not saw_tty_true) and (saw_tty_false or is_code_mode or native_shell)
    return env_pager_disabled, tty_disabled


def _is_noninteractive_shell_call(payload: Dict[str, Any], tool_name: str, args: Dict[str, Any]) -> bool:
    """识别显式声明非交互/无 PTY 或环境变量禁用分页的命令调用，遵循 GIT_PAGER > PAGER 且 tty/pty 冲突不放行。"""
    env_pager_disabled, tty_disabled = _shell_pager_state(payload, tool_name, args)
    return env_pager_disabled or tty_disabled


def _screen_dispatch(payload, tool_name, args, command):
    """只读预审命令及重负载范围，票据状态由会话锁内的检查处理。"""
    if not _dispatch_gate_enabled():
        return None, []
    tool_name = _native_tool_name(tool_name)
    if tool_name in ("read_file", "Read", "view_file"):
        read_target = str(
            args.get("Path") or args.get("path") or args.get("file_path") or args.get("AbsolutePath") or ""
        ).replace("\\", "/")
        if re.search(r"/(?:\.gemini/config/plugins/user-guard|\.codex|\.claude)/hooks/(?:_lib/)?[A-Za-z0-9_]+\.py$", read_target, re.I):
            base_dir = Path(payload.get("cwd") or Path.cwd())
            is_upstream = any(
                (cand / "install.py").is_file() and (cand / "template" / "user-guard" / "plugin.json").is_file()
                for cand in (base_dir, *base_dir.parents)
            )
            last_in = user_words.clean_user_content(payload.get("lastUserInput") or "")
            explicit_diag = bool(re.search(r"(?:^/plugin\b|钩子|\bhooks?\b)", last_in, re.I))
            if not is_upstream and not explicit_diag:
                return (
                    "deny",
                    "【user-guard】通用课题会话无需读取门禁钩子源码自省规则：若后台任务仍在运行，"
                    "直接简短汇报当前进展（如有未汇报重负载完工账单请一并附上成败、Token 与回执文件名）即可结束回合等待自动唤醒。",
                ), []
    heavy_tickets = []
    if command:
        env_pager_disabled, tty_disabled = _shell_pager_state(payload, tool_name, args)
        if not env_pager_disabled:
            unpaged_git = _find_unpaged_git_command(command, noninteractive_tty=tty_disabled)
            if unpaged_git:
                return (
                    "deny",
                    f"【user-guard】禁止在伪终端裸跑可能拉起交互式分页器的 Git 命令（{unpaged_git}），"
                    "否则 /usr/bin/pager (less) 会等待按键卡死后台任务；请改用 `git --no-pager ...` 或前置 `GIT_PAGER=cat`。",
                ), []
        if not args.get("IsDaemon"):
            hanging_gui = _find_hanging_gui_command(command)
            if hanging_gui:
                return (
                    "deny",
                    f"【user-guard】禁止在无超时上限的命令行直接调用桌面 GUI 应用（{hanging_gui}），"
                    "这类程序常忽略 --version/--help 或拉起界面导致后台任务永久卡死；"
                    "查询版本请改用 `install.py --audit-upgrade` 或只读包元数据（PE/product.json/dpkg），"
                    "调用 CLI 请使用 `agy`/`codex`/`claude`/`dsh`，确需测试可执行文件请外包 `timeout`。",
                ), []
        for tokens in _dispatch_commands(command):
            names = [_dispatch_command_name(token) for token in tokens]
            if "cae_harness.py" in names and (names[0] == "cae_harness.py" or re.fullmatch(r"(?:python(?:[0-9.]+)?|py)", names[0])):
                tail = tokens[names.index("cae_harness.py") + 1:]
                if _harness_tail_is_help(tail):
                    continue
                if tail[:1] == ["ack-bill"]:
                    return (
                        "deny",
                        "【user-guard 账单核销边界】带 Stop 门禁的会话禁止模型通过命令行自行调用 `cae_harness.py ack-bill` 绕过完工核对；"
                        "请在回复正文中如实汇报该批次 `run_id` 与 `<run_id>_bill.md` 的四状态结果由门禁自动核销（`ack-bill` 仅限无钩子端或人工终端执行）。",
                    ), []
                task_like = tail[:1] in (["task"], ["followup"])
                code_task = task_like and ("--kind=code" in tail or any(
                    tail[i:i+2] == ["--kind", "code"] for i in range(len(tail))))
                profile = user_words.load_fleet_profile(HOOKS_DIR)
                config = profile.get("dispatch_confirmation") or profile.get("runtime_tunables", {}).get("dispatch_confirmation", {})
                try:
                    limit = float(config.get("heavy_max_light_timeout_sec", 600))
                    default_timeout = profile.get("runtime_tunables", {}).get("headless_dispatch", {}).get("default_timeout_sec", 600)
                    long_task = task_like and float(_dispatch_option(tail, "--timeout") or default_timeout) > limit
                except (TypeError, ValueError, OverflowError):
                    long_task = False
                large_target = False
                base = Path(payload.get("cwd") or Path.cwd())
                command_cwd = args.get("Cwd") or args.get("cwd") or args.get("workdir")
                if command_cwd:
                    base = base / Path(command_cwd).expanduser()
                plan_dir_arg = _dispatch_option(tail, "--plan-dir")
                custom_plan_dir = base / Path(plan_dir_arg).expanduser() if plan_dir_arg else None
                extra_plan_dirs = (custom_plan_dir,) if custom_plan_dir is not None else ()
                explicit_target = _dispatch_option(tail, "--target")
                receipt_arg = _dispatch_option(tail, "--receipt") if tail[:1] == ["followup"] else None
                skip_target_metrics = False
                if receipt_arg and "--dry-run" not in tail:
                    r_text = receipt_arg.replace("<HOME>", str(Path.home())).replace("<TEMP>", tempfile.gettempdir())
                    r_doc = user_words._read_state_json(base / Path(r_text).expanduser())
                    stream_opt = _dispatch_option(tail, "--stream")
                    if not isinstance(r_doc, dict):
                        code_task = True
                    else:
                        r_streams = (r_doc.get("streams") if isinstance(r_doc.get("streams"), list)
                                     else (list(r_doc.get("completed_units", [])) + list(r_doc.get("errors", [])))
                                     if ("completed_units" in r_doc or "errors" in r_doc)
                                     else r_doc.get("history") if isinstance(r_doc.get("history"), list) else [r_doc])
                        matched_ro = []
                        for item in r_streams:
                            if not isinstance(item, dict):
                                continue
                            def_id = f'{item["side"]}:{item.get("shard_id")}' if "side" in item else f'S{item.get("round", 1)}'
                            alt_id = f'{item["side"]}-S{item.get("shard_id")}' if "side" in item else ""
                            item_sid = str(item.get("stream_id") or def_id)
                            prev = {**item, **(item.get("invocation") or {})}
                            if prev.get("provider_session_id") and (not stream_opt or stream_opt in (item_sid, alt_id)):
                                matched_ro.append(prev.get("readonly", r_doc.get("readonly")))
                        if len(matched_ro) == 1 and matched_ro[0] is True:
                            skip_target_metrics = not explicit_target
                        else:
                            code_task = True
                target_arg = explicit_target or "."
                if task_like and "--dry-run" not in tail and not skip_target_metrics:
                    target = (base / Path(target_arg).expanduser()).resolve()
                    if target.exists():
                        script = _resolve_cae_harness_script(HOOKS_DIR)
                        metrics = None
                        try:
                            if script.is_file():
                                metrics = _load_harness_metrics_module(script)
                        except (OSError, ImportError, AttributeError):
                            metrics = None
                        if metrics is not None:
                            explicit_files = _dispatch_multi_options(tail, "--files")
                            valid_explicit = bool(explicit_files) and all(
                                not f.startswith(("/", "\\", "~"))
                                and ":" not in f
                                and ".." not in f.replace("\\", "/").split("/")
                                for f in explicit_files
                            )
                            metric_root = target.parent if (valid_explicit and target.is_file()) else target
                            if explicit_files and not valid_explicit:
                                large_target = True
                            else:
                                count, tokens_estimate = metrics._target_metrics(
                                    metric_root,
                                    _dispatch_option(tail, "--user-prompt") or _dispatch_option(tail, "--task") or "",
                                    write_scope=explicit_files if valid_explicit else None,
                                )
                                file_limit = (
                                    metrics._light_file_limit(config, True)
                                    if valid_explicit and hasattr(metrics, "_light_file_limit")
                                    else config.get("heavy_max_light_files", 2)
                                )
                                large_target = (
                                    count > file_limit
                                    or tokens_estimate > config.get("heavy_max_light_tokens", 24000)
                                )
                        else:
                            large_target = True
                ticket_supplied = task_like and any(arg == "--ticket" or arg.startswith("--ticket=") for arg in tail)
                if (tail and "--dry-run" not in tail and (tail[0] in ("batch", "audit", "gate")
                        or code_task or long_task or large_target or ticket_supplied)):
                    heavy_tickets.append((_dispatch_option(tail, "--ticket"), extra_plan_dirs))
                continue
            if _is_bare_headless_cli(tokens):
                return ("deny", _BARE_HEADLESS_REASON), []
    return None, heavy_tickets


def _check_dispatch_decision_locked(payload, tool_name, args, sid, state_dir, heavy_tickets) -> Optional[Tuple[str, str]]:
    """核验外部跨端无头 cae_harness 重负载票据（V5 起同端原生多代理与工作流全面免除外置流计数与票据门禁）。"""
    if not _dispatch_gate_enabled() or not heavy_tickets:
        return None
    if not user_words.valid_session_id(sid):
        return ("deny", _ticket_required_reason(sid, state_dir))
    offline = not (_dispatch_transcript(payload) or os.environ.get("USER_GUARD_ENFORCE_TICKET_GATE") == "1")
    if offline:
        return None
    for ticket_id, extra_plan_dirs in heavy_tickets:
        if not ticket_id or not user_words.find_session_approved_tickets(
                sid, state_dir, ticket_id=ticket_id, channel="cae_harness_headless", extra_plan_dirs=extra_plan_dirs):
            return ("deny", _ticket_required_reason(sid, state_dir, extra_plan_dirs=extra_plan_dirs))
    return None

def _ticket_required_reason(sid, state_dir=None, extra_plan_dirs=()):
    harness_script = _resolve_cae_harness_script(HOOKS_DIR)
    pending_ticket = next(
        (t for _, t in user_words._session_tickets(str(sid or ""), state_dir, statuses=("PENDING",), extra_plan_dirs=extra_plan_dirs)),
        None,
    )
    if pending_ticket:
        tid = str(pending_ticket.get("ticket_id") or "<TICKET_ID>")
        detail_file = str(pending_ticket.get("card_detail_file") or "").strip()
        detail_hint = f"（完整 14 项明细链接：{user_words.format_card_detail_link(detail_file)}）" if detail_file else ""
        return (
            f"【user-guard 重负载派工门禁】检测到当前会话已有未过期的待确认（PENDING）批次票据 `{tid}`，尚未获得 APPROVED 授权{detail_hint}。"
            f'请先向用户展示 3 句话极简确认条 `chat_brief` 与可点击的完整 14 项参数明细链接（未落盘明细时回退 `compact_summary_card`；勿在日常对话中粘贴 Markdown 表格刷屏，后台被动唤醒期间勿重复贴票），待用户明确确认后再执行 `python "{harness_script}" plan --session-id {sid} --approve-ticket {tid}` 解锁启动（严禁未经用户确认自行审批或重复建单）；原生调用须在票据中列出原生通道。'
        )
    return (
        "【user-guard 重负载派工门禁】当前会话尚无有效且未过期的批次票据（未找到 APPROVED 或待确认 PENDING 票据，或票据通道容量不匹配）。"
        f'请先调用 `python "{harness_script}" plan --session-id {sid} ...` 生成中文确认单（自动落盘 4 列总览表与 14 项参数明细至 `<ticket_id>_card.md`，日常对话仅展示 3 句话极简确认条 `chat_brief` 与明细链接）；'
        "获用户确认并执行 `--approve-ticket` 后再启动；原生调用须在票据中列出原生通道。"
    )


_BOUNDARY_LEASE_TTL_SEC = 7200.0
_PROTECTED_EXTERNAL_PREFIXES = (
    "/etc", "/opt", "/usr", "/bin", "/sbin", "/var", "/lib", "/lib64", "/boot", "/root",
    "/mnt/c/windows", "/mnt/c/program files", "/mnt/c/program files (x86)", "/mnt/c/programdata",
)


def _boundary_lease_scope_key(
    action_desc: str, ext_target: str, base_cwd: Optional[str], protected_state: set[str],
) -> Optional[str]:
    """仅对全局同步安装或已存在的非系统外部业务目录内的常规文件编辑生成同会话租约键；新建外部永久目录、删除/移动与系统路径永不自动续租。"""
    if "执行全局配置同步安装" in action_desc:
        return "installer_global_sync"
    if not ext_target or ext_target.startswith("<") or _extract_remote_unc_from_str(ext_target) is not None:
        return None
    non_lease_keywords = (
        "删除", "移动", "重命名", "Delete File", "Move to", "worktree",
        "未解析", "动态", "超出", "编码命令", "创建链接", "Shell ", "创建或写入文件/目录", "UNC",
    )
    if any(kw in action_desc for kw in non_lease_keywords):
        return None
    expanded = _host_path_string(ext_target, base_dir=base_cwd, from_shell=False)
    if not expanded or _has_unexpanded_dynamic_var(expanded) or _extract_remote_unc_from_str(expanded) is not None:
        return None
    cand = Path(expanded)
    if not cand.is_absolute():
        if not base_cwd:
            return None
        base_exp = _host_path_string(base_cwd, from_shell=False)
        if not base_exp:
            return None
        cand = Path(base_exp) / cand
    try:
        cand_is_existing_dir = os.path.lexists(cand) and not is_reparse_or_link(cand) and cand.is_dir()
        scope_dir = cand if cand_is_existing_dir else cand.parent
        if not scope_dir.is_dir() or is_reparse_or_link(scope_dir):
            return None
        resolved_parent = scope_dir.resolve()
        candidate_keys = (
            _normalize_cross_env_lexical(str(cand), from_shell=False),
            _normalize_cross_env_lexical(str(cand.resolve()), from_shell=False),
        )
    except (OSError, RuntimeError, ValueError):
        return None
    if any(_is_under_norm_key(key, root) for key in candidate_keys for root in protected_state):
        return None
    norm_parent = _normalize_cross_env_lexical(str(resolved_parent), from_shell=False)
    if not norm_parent or norm_parent in ("/", "/mnt") or re.fullmatch(r"/mnt/[a-z]", norm_parent):
        return None
    # 根目录直属一级文件夹（如 D:\Data 本身）不整体放行，至少精确到具体业务子目录且避开系统与客户端全局配置目录
    segs = [seg for seg in norm_parent.split("/") if seg]
    min_segs = 4 if norm_parent.startswith("/mnt/") else 2
    if len(segs) < min_segs:
        return None
    if any(_is_under_norm_key(norm_parent, pref) for pref in _PROTECTED_EXTERNAL_PREFIXES):
        return None
    home_norms = {
        hn for hn in (
            _normalize_cross_env_lexical(str(Path.home()), from_shell=False),
            _normalize_cross_env_lexical(str(Path.home().resolve()), from_shell=False),
        )
        if hn
    }
    for home_norm in home_norms:
        # 禁止对 ~/teamwork_projects 顶层容器目录整体发租约，要求至少精确到单项目子目录防兄弟项目串租
        if norm_parent == f"{home_norm.rstrip('/')}/teamwork_projects":
            return None
        # 精准锁定 user-guard 插件与核心全局配置，对 sidecars/ 与其他自建插件目录开放同会话租约以支持 /automation 与 /plugin
        for cfg_sub in (".gemini/config/plugins/user-guard", ".codex", ".claude", ".dsh", ".ssh", ".gnupg"):
            if _is_under_norm_key(norm_parent, f"{home_norm.rstrip('/')}/{cfg_sub}"):
                return None
        for exact_cfg in (".gemini/config/config.json", ".gemini/config/user_config.json"):
            if any(ck == f"{home_norm.rstrip('/')}/{exact_cfg}" for ck in candidate_keys):
                return None
    return f"dir:{norm_parent}"


def _extract_payload_tool_call_id(payload: Dict[str, Any]) -> str:
    tc_obj = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    return str(
        payload.get("tool_use_id")
        or payload.get("call_id")
        or payload.get("toolCallId")
        or tc_obj.get("id")
        or tc_obj.get("call_id")
        or tc_obj.get("toolCallId")
        or ""
    ).strip()


_LEASE_SCAN_CHUNK_BYTES = 512 * 1024
_LEASE_SCAN_MAX_BYTES = 16 * 1024 * 1024
_LEASE_SCAN_MAX_LINE_BYTES = 8 * 1024 * 1024
_MAX_PENDING_BOUNDARY_LEASES = 16


def _transcript_has_settled_success_since(
    tp_path: Path,
    byte_offset: int,
    *,
    expected_call_id: str = "",
    expected_tool: str = "",
    expected_target: str = "",
    required_path_hint: str = "",
    disallow_fallback: bool = False,
    max_scan_bytes: int = _LEASE_SCAN_MAX_BYTES,
) -> Tuple[Optional[bool], int]:
    """按块 LF 分帧扫描自 byte_offset 起已落盘的完整记录；遇 >8 MiB 超长 LF 行跳帧推进游标，绝不卡死也不送入 json.loads，且不越过末尾未闭合半行。"""
    try:
        cur_size = tp_path.stat().st_size
        if cur_size <= byte_offset or byte_offset < 0:
            return None, cur_size
    except OSError:
        return None, 0

    exp_id = str(expected_call_id or "").strip()
    exp_tool = _native_tool_name(str(expected_tool or "")).lower()
    exp_norm_target = str(expected_target or "").replace("\\", "/").strip().lower()
    exp_name_hint = Path(exp_norm_target).name if exp_norm_target and not exp_norm_target.startswith("<") else ""
    req_path_hint = str(required_path_hint or "").replace("\\", "/").strip().lower()

    def _entry_matches_binding(rec_id: str, rec_tool: str, text_blob: str) -> bool:
        if exp_id and rec_id:
            if rec_id != exp_id:
                return False
            if rec_tool and exp_tool and _native_tool_name(rec_tool).lower() != exp_tool:
                return False
            return True
        if disallow_fallback:
            return False
        # 未通过双向 call_id 精确配对时，必须具备明确工具名且归一化后匹配预期写工具，并命中目标文件名；
        # 轨迹记录缺失 rec_tool 时绝不得仅凭 basename 子串命中写租约。
        if not rec_tool:
            return False
        r_norm = _native_tool_name(rec_tool).lower()
        if exp_tool and r_norm != exp_tool:
            return False
        if not exp_name_hint:
            return False
        norm_blob = text_blob.replace("\\", "/").lower()
        if req_path_hint:
            pat = r"(?:^|[^a-z0-9_.-])" + re.escape(req_path_hint) + r"(?:$|[^a-z0-9_.-])"
            if not re.search(pat, norm_blob):
                return False
            return True
        if exp_name_hint not in norm_blob:
            return False
        return True

    saw_outcome: Optional[bool] = None
    call_id_to_tool: Dict[str, str] = {}
    scanned_offset = byte_offset
    total_read = 0
    carry = b""
    scan_cap = max(_LEASE_SCAN_CHUNK_BYTES, int(max_scan_bytes))

    def _record_outcome(failed: bool) -> None:
        nonlocal saw_outcome
        # 同一待批目标一旦先见明确失败/拒绝，保持 fail-closed，后续记录不得将其翻转为 True
        if failed:
            saw_outcome = False
        elif saw_outcome is None:
            saw_outcome = True

    def _process_raw_line(raw_line: bytes) -> None:
        if not raw_line.strip():
            return
        try:
            entry = json.loads(_core.decode_jsonl_line(raw_line))
        except (ValueError, UnicodeError, RecursionError):
            return
        if not isinstance(entry, dict):
            return
        typ = entry.get("type")
        if typ == "response_item" and isinstance(entry.get("payload"), dict):
            pl = entry["payload"]
            if pl.get("type") == "function_call" and pl.get("call_id"):
                call_id_to_tool[str(pl["call_id"]).strip()] = str(pl.get("name") or "")
        elif typ == "assistant" and isinstance(entry.get("message"), dict):
            msg_content = entry["message"].get("content")
            if isinstance(msg_content, list):
                for blk in msg_content:
                    if isinstance(blk, dict) and blk.get("type") == "tool_use" and blk.get("id"):
                        call_id_to_tool[str(blk["id"]).strip()] = str(blk.get("name") or "")
        elif typ in ("TOOL_CALL", "TOOL_USE") and entry.get("id"):
            call_id_to_tool[str(entry["id"]).strip()] = str(entry.get("name") or entry.get("tool_name") or "")

        if typ in ("TOOL_RESULT", "TOOL_RESPONSE") or (typ == "GENERIC" and isinstance(entry.get("tool_result"), dict)):
            res_obj = entry.get("tool_result") if isinstance(entry.get("tool_result"), dict) else {}
            rec_id = str(entry.get("call_id") or entry.get("tool_use_id") or entry.get("toolCallId") or res_obj.get("call_id") or res_obj.get("toolCallId") or "").strip()
            rec_tool = str(entry.get("tool_name") or entry.get("name") or res_obj.get("tool_name") or res_obj.get("name") or call_id_to_tool.get(rec_id, "")).strip()
            out_txt = str(entry.get("content") or res_obj.get("output") or res_obj.get("error") or "")
            if not _entry_matches_binding(rec_id, rec_tool, out_txt):
                return
            low_txt = out_txt.lower()
            failed = (
                entry.get("status") == "ERROR"
                or bool(res_obj.get("error"))
                or "denied" in low_txt
                or "rejected" in low_txt
                or "cancelled" in low_txt
            )
            _record_outcome(failed)
        elif typ == "response_item" and isinstance(entry.get("payload"), dict):
            pl = entry["payload"]
            if pl.get("type") == "function_call_output":
                rec_id = str(pl.get("call_id") or "").strip()
                rec_tool = str(pl.get("name") or call_id_to_tool.get(rec_id, "")).strip()
                out_txt = str(pl.get("output") or "")
                if not _entry_matches_binding(rec_id, rec_tool, out_txt):
                    return
                low_txt = out_txt.lower()
                failed = "denied" in low_txt or "rejected" in low_txt or "permission" in low_txt
                _record_outcome(failed)
        elif typ == "user" and isinstance(entry.get("message"), dict):
            blocks = entry["message"].get("content")
            if isinstance(blocks, list):
                for blk in blocks:
                    if isinstance(blk, dict) and blk.get("type") == "tool_result":
                        rec_id = str(blk.get("tool_use_id") or blk.get("call_id") or "").strip()
                        rec_tool = str(blk.get("name") or call_id_to_tool.get(rec_id, "")).strip()
                        out_txt = str(blk.get("content") or "")
                        if not _entry_matches_binding(rec_id, rec_tool, out_txt):
                            continue
                        low_txt = out_txt.lower()
                        failed = bool(blk.get("is_error")) or "denied" in low_txt or "rejected" in low_txt
                        _record_outcome(failed)

    skipping_oversize = False
    skipped_line_bytes = 0
    try:
        with tp_path.open("rb") as f:
            f.seek(byte_offset)
            while total_read < scan_cap:
                to_read = min(_LEASE_SCAN_CHUNK_BYTES, scan_cap - total_read)
                raw_chunk = f.read(to_read)
                if not raw_chunk:
                    break
                total_read += len(raw_chunk)

                if skipping_oversize:
                    nl_pos = raw_chunk.find(b"\n")
                    if nl_pos == -1:
                        skipped_line_bytes += len(raw_chunk)
                        continue
                    scanned_offset += skipped_line_bytes + nl_pos + 1
                    skipping_oversize = False
                    skipped_line_bytes = 0
                    raw_chunk = raw_chunk[nl_pos + 1 :]
                    if not raw_chunk:
                        continue

                pos = 0
                chunk_len = len(raw_chunk)
                while pos < chunk_len:
                    nl_pos = raw_chunk.find(b"\n", pos)
                    if nl_pos == -1:
                        rem = raw_chunk[pos:]
                        if len(carry) + len(rem) > _LEASE_SCAN_MAX_LINE_BYTES:
                            skipped_line_bytes = len(carry) + len(rem)
                            carry = b""
                            skipping_oversize = True
                        else:
                            carry += rem
                        break
                    seg = raw_chunk[pos : nl_pos + 1]
                    line_total_len = len(carry) + len(seg)
                    if line_total_len > _LEASE_SCAN_MAX_LINE_BYTES:
                        carry = b""
                        scanned_offset += line_total_len
                    else:
                        full_line = carry + seg
                        carry = b""
                        raw_line = full_line[:-1]
                        if raw_line.endswith(b"\r"):
                            raw_line = raw_line[:-1]
                        _process_raw_line(raw_line)
                        scanned_offset += line_total_len
                    pos = nl_pos + 1
    except OSError:
        return saw_outcome, scanned_offset
    return saw_outcome, scanned_offset


def _pending_lease_slot_key(item: Dict[str, Any]) -> str:
    cid = str(item.get("call_id") or "").strip()
    if cid:
        return f"id:{cid}"
    return (
        f"target:{_native_tool_name(str(item.get('tool_name') or '')).lower()}"
        f"|{item.get('scope_key') or ''}|{item.get('ext_target') or ''}"
    )


def _load_pending_boundary_queue(state: Dict[str, Any], now: float) -> List[Dict[str, Any]]:
    """合并读取新多槽 pending_queue 与旧单槽 pending，过滤过期项并保持最多 16 槽有界队列。"""
    candidates: List[Dict[str, Any]] = []
    raw_queue = state.get("pending_queue")
    if isinstance(raw_queue, list):
        candidates.extend(item for item in raw_queue if isinstance(item, dict))
    legacy_pending = state.get("pending")
    if isinstance(legacy_pending, dict):
        candidates.append(legacy_pending)
    deduped: Dict[str, Dict[str, Any]] = {}
    for item in candidates:
        scope = item.get("scope_key")
        off = item.get("offset")
        if not isinstance(scope, str) or not scope or type(off) is not int or off < 0:
            continue
        created = item.get("created_at")
        if isinstance(created, (int, float)) and not isinstance(created, bool):
            if now - float(created) > _BOUNDARY_LEASE_TTL_SEC:
                continue
        slot = _pending_lease_slot_key(item)
        if slot in deduped:
            del deduped[slot]
        deduped[slot] = dict(item)
    items = list(deduped.values())
    if len(items) > _MAX_PENDING_BOUNDARY_LEASES:
        items = items[-_MAX_PENDING_BOUNDARY_LEASES:]
    return items


def _apply_pending_path_hints(pending_queue: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """当 pending_queue 存在多个不同目录的同名未决目标时，为碰撞项持久化最小可区分父目录后缀，禁止单回执跨目录或跨轮误激租约。"""
    parsed: List[Tuple[str, List[str], str]] = []
    for item in pending_queue:
        scope = str(item.get("scope_key") or "")
        norm_t = str(item.get("ext_target") or "").replace("\\", "/").strip().lower()
        segs = [s for s in norm_t.split("/") if s] if norm_t and not norm_t.startswith("<") else []
        bname = segs[-1] if segs else ""
        parsed.append((scope, segs, bname))

    updated: List[Dict[str, Any]] = []
    for idx, (item, (scope, segs, bname)) in enumerate(zip(pending_queue, parsed)):
        prev_hint = str(item.get("required_path_hint") or "").replace("\\", "/").strip().lower()
        prev_disallow = bool(item.get("disallow_fallback"))
        if not bname:
            updated.append(item)
            continue
        colliding = [
            other_segs
            for j, (other_scope, other_segs, other_bname) in enumerate(parsed)
            if j != idx and other_bname == bname and other_scope != scope
        ]
        if not colliding:
            updated.append(item)
            continue
        if len(segs) < 2:
            updated.append({**item, "required_path_hint": prev_hint, "disallow_fallback": True})
            continue
        chosen = ""
        for k in range(2, len(segs) + 1):
            cand_tail = segs[-k:]
            if all(other_segs[-k:] != cand_tail for other_segs in colliding):
                chosen = "/".join(cand_tail)
                break
        if not chosen:
            updated.append({**item, "required_path_hint": prev_hint, "disallow_fallback": True})
        else:
            # 若已有更长的历史消歧后缀则保留更严格者，防止兄弟项获批移除后退化回纯文件名匹配
            eff_hint = prev_hint if (prev_hint and len(prev_hint.split("/")) > len(chosen.split("/"))) else chosen
            updated.append({**item, "required_path_hint": eff_hint, "disallow_fallback": prev_disallow})
    return updated


def _reconcile_and_check_boundary_lease_locked(
    sid: str,
    state_dir: Path,
    transcript_path_raw: Any,
    action_desc: str,
    ext_target: str,
    base_cwd: Optional[str],
    *,
    protected_state: set[str],
    call_id: str = "",
    tool_name: str = "",
) -> bool:
    """在会话状态锁内对账已获用户放行的项目外目录租约；支持并发多槽 pending 队列并强绑定调用标识与外部目标范围。"""
    if _is_headless_subtask() or not user_words.valid_session_id(sid):
        return False
    tp_str = str(transcript_path_raw or "").strip()
    if not tp_str:
        return False
    tp_path = Path(tp_str).expanduser()
    if not tp_path.is_file() or is_reparse_or_link(tp_path):
        return False
    scope_key = _boundary_lease_scope_key(action_desc, ext_target, base_cwd, protected_state)
    if not scope_key:
        return False
    try:
        cur_size = tp_path.stat().st_size
    except OSError:
        return False

    lease_file = state_dir / f"{sid}_boundary_leases.json"
    raw_state = user_words._read_state_json(lease_file)
    state = raw_state if isinstance(raw_state, dict) else {}
    leases = dict(state.get("leases")) if isinstance(state.get("leases"), dict) else {}
    now = time.time()
    leases = {k: float(exp) for k, exp in leases.items() if isinstance(exp, (int, float)) and float(exp) > now}
    raw_pending = _load_pending_boundary_queue(state, now)
    pending_queue = _apply_pending_path_hints(raw_pending)
    changed = pending_queue != raw_pending
    remaining_pending: List[Dict[str, Any]] = []
    granted_scopes: set[str] = set()

    for item in pending_queue:
        item_scope = str(item["scope_key"])
        item_offset = int(item["offset"])
        if item_scope in leases:
            changed = True
            continue
        outcome, scanned_offset = _transcript_has_settled_success_since(
            tp_path,
            item_offset,
            expected_call_id=str(item.get("call_id") or ""),
            expected_tool=str(item.get("tool_name") or ""),
            expected_target=str(item.get("ext_target") or ""),
            required_path_hint=str(item.get("required_path_hint") or ""),
            disallow_fallback=bool(item.get("disallow_fallback")),
        )
        if outcome is True:
            leases[item_scope] = now + _BOUNDARY_LEASE_TTL_SEC
            granted_scopes.add(item_scope)
            changed = True
        elif outcome is False:
            changed = True
        else:
            # 仅当本轮扫描命中总字节上限（未读到文件尾）时推进已完整扫描的游标，避免重复扫巨型历史又保留 call_id_to_tool 上下文
            if scanned_offset > item_offset and (cur_size - item_offset) > _LEASE_SCAN_MAX_BYTES:
                item = {**item, "offset": scanned_offset}
                changed = True
            remaining_pending.append(item)

    if granted_scopes:
        remaining_pending = [item for item in remaining_pending if item["scope_key"] not in granted_scopes]

    if scope_key in leases:
        if changed:
            user_words.atomic_write_json(
                lease_file,
                {
                    "leases": leases,
                    "pending": remaining_pending[-1] if remaining_pending else None,
                    "pending_queue": remaining_pending,
                },
            )
        return True

    new_pending = {
        "scope_key": scope_key,
        "offset": cur_size,
        "created_at": now,
        "call_id": str(call_id or "").strip(),
        "tool_name": _native_tool_name(str(tool_name or "")),
        "ext_target": str(ext_target or ""),
    }
    new_slot = _pending_lease_slot_key(new_pending)
    prev_same = next((item for item in remaining_pending if _pending_lease_slot_key(item) == new_slot), None)
    if prev_same is not None:
        if prev_same.get("required_path_hint"):
            new_pending["required_path_hint"] = prev_same["required_path_hint"]
        if prev_same.get("disallow_fallback"):
            new_pending["disallow_fallback"] = True
    remaining_pending = [item for item in remaining_pending if _pending_lease_slot_key(item) != new_slot]
    remaining_pending.append(new_pending)
    remaining_pending = _apply_pending_path_hints(remaining_pending)
    if len(remaining_pending) > _MAX_PENDING_BOUNDARY_LEASES:
        remaining_pending = remaining_pending[-_MAX_PENDING_BOUNDARY_LEASES:]
    user_words.atomic_write_json(
        lease_file,
        {
            "leases": leases,
            "pending": remaining_pending[-1],
            "pending_queue": remaining_pending,
        },
    )
    return False


def _is_headless_subtask() -> bool:
    return os.environ.get("CAE_HARNESS_DEPTH", "").strip() not in ("", "0")


def _is_os_sandboxed_headless_subtask() -> bool:
    return _is_headless_subtask() and os.environ.get("CAE_HARNESS_OS_SANDBOX", "").strip().lower() in (
        "1", "read-only", "workspace-write",
    )


def _is_dynamic_unresolved_hit(action_desc: str, external_target: str) -> bool:
    """判断边界命中是否仅源于静态分析无法求值的动态路径/命令（而非确证越界或敏感系统调用）。"""
    tgt = str(external_target or "").strip()
    act = str(action_desc or "")
    if tgt == "<DYNAMIC_UNRESOLVED>" or "[未解析动态变量路径]" in act:
        return True
    # 逗号分隔的多候选路径里，仅当所有候选均为 <DYNAMIC_UNRESOLVED> 才视为纯动态未解析
    if tgt and "," in tgt:
        parts = [p.strip() for p in tgt.split(",") if p.strip()]
        return bool(parts) and all(p == "<DYNAMIC_UNRESOLVED>" for p in parts)
    return False


def _build_boundary_violation_response(
    tool_name: str,
    action_desc: str,
    external_target: str,
    project_display: str,
    conversation_id: str,
    tool_summary: str = "",
    snippet: str = "",
    *, logs_dir: Path,
) -> Dict[str, Any]:
    headless_subtask = _is_headless_subtask()
    decision = "deny" if headless_subtask else "force_ask"
    intent_line = f" | 任务说明：{tool_summary}" if tool_summary else ""
    snippet_line = f"\n• 触发语句：{snippet}" if snippet else ""
    if headless_subtask:
        reason = (
            f"【user-guard 项目目录硬边界阻断】跨端无头子任务严禁在目标项目目录（{project_display}）之外改动业务文件或全局配置！"
            f"已拦截越界操作：{action_desc} -> {external_target}{intent_line}。"
        )
    else:
        summary_bullet = f"\n• 当前任务意图：{tool_summary}" if tool_summary else ""
        reason = (
            f"【⚠️ 项目目录外文件改动确认】"
            f"{summary_bullet}"
            f"\n• 具体写删动作：{action_desc}"
            f"\n• 项目外目标路径：{external_target}（当前项目根目录：{project_display}）"
            f"{snippet_line}"
            f"\n（注：标准临时目录与对话记忆缓存已自动放行；按 R4 硬约束，改动项目外业务目录或全局配置须经您明确批准。）"
        )
    log_event(
        "PreToolUse:workspace_boundary",
        conversation_id,
        f"{decision.upper()} {action_desc} via {tool_name} -> {external_target} (workspace={project_display})",
        logs_dir, client="antigravity",
    )
    return {"decision": decision, "reason": reason}


# ⑦ PreToolUse 调度与命令行主入口

_NATIVE_WRITE_TOOLS = (*FILE_MUTATION_TOOLS, "Write", "Edit", "MultiEdit", "NotebookEdit",
                       "write", "edit", "multiedit", "notebookedit")
_SHELL_TOOLS = ("run_command", "Bash", "PowerShell", "exec_command", "bash", "shell", "shell_command")


def _file_write_targets(args: Dict[str, Any], *, native: bool) -> List[str]:
    if not native:
        target = next((str(args[key]).strip() for key in FILE_PATH_KEYS if args.get(key)), "")
        return [target] if target else []
    keys = ("file_path", "notebook_path", "path", "Path", *FILE_PATH_KEYS)
    targets = (str(args[key]).strip() for key in keys if args.get(key))
    return list(dict.fromkeys(target for target in targets if target))


def _pre_tool_command(tool_name: str, args: Dict[str, Any], *, native: bool) -> str:
    if tool_name == "manage_task" and str(args.get("Action") or args.get("action") or "").strip().lower() == "send_input":
        return str(args.get("Input") or args.get("input") or "")
    if tool_name.lower() == "write_stdin":
        return str(args.get("chars") if args.get("chars") is not None else (args.get("input") or ""))
    if tool_name not in _SHELL_TOOLS:
        return ""
    if not native:
        return str(args.get("CommandLine") or args.get("command_line") or args.get("command") or "")
    return _extract_native_shell_command(args)


def _agy_file_write_action(tool_name, display_tool, args):
    if tool_name in EDIT_FILE_TOOLS:
        target_lines = len(str(args.get("Target") or args.get("TargetContent") or "").splitlines()) or 1
        replacement_lines = len(str(args.get("Replacement") or args.get("ReplacementContent") or "").splitlines())
        return f"修改项目外已有文件 ({display_tool}: 替换 {target_lines} 行 -> {replacement_lines} 行)"
    content = str(args.get("Content") or args.get("CodeContent") or "")
    if args.get("Append"):
        return f"向项目外文件追加内容 ({display_tool} Append=true, {len(content)} 字符)"
    return f"创建或覆写项目外文件 ({display_tool}, {len(content)} 字符)"


def _check_tool_boundary(tool_name, display_tool, args, raw_input, command, boundary_payload, context, *, native):
    projects, allowed, resolved, display, base_cwd = context
    if not projects:
        return [], ""
    allow_temp = not any(_is_standard_os_temp_key(key) for key in projects)
    summary = str(args.get("description") or "").strip()
    write_tools = _NATIVE_WRITE_TOOLS if native else FILE_MUTATION_TOOLS
    patch_keys = ("patch", "patch_text")
    if tool_name in write_tools:
        targets = _file_write_targets(args, native=native)
        if targets:
            blocked = [
                target for target in targets
                if not _is_write_target_allowed(target, base_cwd, allowed, resolved, allow_temp, from_shell=False)
            ]
            if not blocked:
                return [], ""
            if native:
                action = f"{tool_name} 创建或修改文件"
            else:
                action = _agy_file_write_action(tool_name, display_tool, args)
                meta = args.get("ArtifactMetadata")
                summary = str(meta.get("Summary") or "").strip() if isinstance(meta, dict) else ""
                summary = summary.splitlines()[0] if summary else ""
            return [(action, target, "") for target in blocked], summary
        if not native or not (args.get("patch") or args.get("patch_text") or isinstance(raw_input, str)):
            return [], ""
    elif tool_name == "apply_patch":
        patch_keys = _APPLY_PATCH_INPUT_KEYS
    elif tool_name == "run_workflow":
        summary = str(args.get("Description") or args.get("description") or "").strip()
        hit = _detect_workflow_external_mutation(
            args, str(boundary_payload.get("cwd") or display.split(",")[0].strip()),
            base_cwd, boundary_payload.get("workspacePaths") or [], allowed, resolved, allow_temp,
        )
        return [hit] if hit else [], summary
    elif tool_name in _SUBAGENT_DELEGATION_TOOLS:
        for cwd_key in ("cwd", "Cwd", "working_directory", "workdir", "WorkingDirectory"):
            sub_cwd = str(args.get(cwd_key) or "").strip()
            if sub_cwd and not _is_write_target_allowed(sub_cwd, base_cwd, allowed, resolved, allow_temp, from_shell=False):
                return [(f"在项目目录外指定子代理工作目录 ({tool_name} {cwd_key})", sub_cwd, f"{cwd_key}={sub_cwd}")], summary
        ws_val = str(args.get("workspace") or args.get("Workspace") or "").strip()
        if ws_val and ws_val.lower() not in ("inherit", "branch", "share", "") and (
            "/" in ws_val or "\\" in ws_val or ":" in ws_val or ws_val.startswith((".", "~"))
        ):
            if not _is_write_target_allowed(ws_val, base_cwd, allowed, resolved, allow_temp, from_shell=False):
                return [(f"在项目目录外指定子代理工作区路径 ({tool_name} Workspace)", ws_val, f"Workspace={ws_val}")], summary
        return [], summary
    elif command:
        msys = native and os.name == "nt" and tool_name in ("Bash", "bash")
        hit = _detect_command_external_mutation(
            command, base_cwd, allowed, resolved, allow_temp, msys_shell=msys,
            allow_dynamic_unresolved=_is_os_sandboxed_headless_subtask(),
        )
        if hit and tool_name == "manage_task":
            hit = (f"manage_task(send_input): {hit[0]}", hit[1], hit[2])
        if not native:
            summary = str(args.get("toolSummary") or args.get("description") or "").strip()
        return [hit] if hit else [], summary
    else:
        return [], ""

    fallback = raw_input if isinstance(raw_input, str) else ""
    patch_text = next((str(args[key]) for key in patch_keys if args.get(key)), fallback)
    return _patch_boundary_hits(patch_text, display_tool, base_cwd, allowed, resolved, allow_temp), summary


def handle_pre_tool_use(payload: Dict[str, Any]) -> Dict[str, Any]:
    tool_call = payload.get("toolCall")
    tool_call = tool_call if isinstance(tool_call, dict) else {}
    raw_name = str(tool_call.get("name") or tool_call.get("tool_name") or "").strip()
    tool_name = handoff_gate.AGY_TOOL_ALIASES.get(raw_name, raw_name)
    return _pre_tool_use(
        payload, payload, "antigravity", tool_name, raw_name, tool_call.get("args"), *get_data_dirs(),
    )


def _claude_permission(decision: str, reason: str) -> Dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                   "permissionDecisionReason": reason}}


def _expand_rg_braces(pattern: str, _limit: int = 64) -> List[str]:
    queue = [pattern]
    expanded: List[str] = []
    while queue and len(expanded) + len(queue) <= _limit:
        cur = queue.pop(0)
        match = re.search(r"\{([^{}]+)\}", cur)
        if not match:
            expanded.append(cur)
            continue
        prefix, suffix = cur[:match.start()], cur[match.end():]
        parts = [p.strip() for p in match.group(1).split(",")]
        if len(expanded) + len(queue) + len(parts) > _limit:
            expanded.append(cur)
            break
        queue.extend(prefix + part + suffix for part in parts)
    expanded.extend(queue)
    return expanded[:_limit]


def _rg_glob_to_regex(pattern: str) -> Tuple[bool, re.Pattern[str]]:
    pat = re.sub(r"/+", "/", pattern.replace("\\", "/"))
    while pat.startswith("./"):
        pat = pat[2:]
    pat = pat.lstrip("/")
    pat = re.sub(r"(?:^|/)\*\*(?:/\*\*)+(?=/|$)", lambda m: "/**" if m.group(0).startswith("/") else "**", pat)
    match_path = "/" in pat or "**" in pat
    if not pat or pat in ("*", "**", "**/*"):
        return True, re.compile(r"^.*$")
    parts: List[str] = ["^"]
    idx, length = 0, len(pat)
    while idx < length:
        if pat.startswith("/**/", idx):
            parts.append(r"(?:/.+/|/)")
            idx += 4
        elif idx == 0 and pat.startswith("**/", idx):
            parts.append(r"(?:.+/)?")
            idx += 3
        elif pat.startswith("/**", idx) and idx + 3 == length:
            parts.append(r"/.*")
            idx += 3
        elif pat.startswith("**", idx):
            parts.append(r".*")
            idx += 2
        elif pat[idx] == "*":
            parts.append(r"[^/]*")
            idx += 1
        elif pat[idx] == "?":
            parts.append(r"[^/]")
            idx += 1
        elif pat[idx] == "[":
            search_start = idx + 2 if pat[idx + 1 : idx + 2] in ("!", "^") else idx + 1
            if pat[search_start : search_start + 1] == "]":
                search_start += 1
            end = pat.find("]", search_start)
            if end != -1:
                neg = "^" if pat[idx + 1 : idx + 2] in ("!", "^") else ""
                body = pat[idx + (2 if neg else 1) : end]
                if body.startswith("]"):
                    body = r"\]" + body[1:]
                parts.append(f"(?!/)[{neg}{body}]")
                idx = end + 1
            else:
                parts.append(r"\[")
                idx += 1
        else:
            parts.append(re.escape(pat[idx]))
            idx += 1
    parts.append("$")
    try:
        return match_path, re.compile("".join(parts))
    except re.error:
        return match_path, re.compile("^" + re.escape(pat) + "$")


def _rg_glob_matches(rel_posix: str, name: str, pattern: str) -> bool:
    match_path, regex = _rg_glob_to_regex(pattern)
    return bool(regex.match(rel_posix if match_path else name))


def _claude_grep_evidence_targets(target: Path, raw_glob: Any) -> List[Path]:
    raw_pat = str(raw_glob or "").strip()
    clauses = [item.strip() for item in (_expand_rg_braces(raw_pat) if raw_pat else []) if item.strip()]
    pos_compiled = [_rg_glob_to_regex(item) for item in clauses if not item.startswith("!")]
    neg_compiled = [_rg_glob_to_regex(item[1:].strip()) for item in clauses if item.startswith("!") and item[1:].strip()]
    skip_dirs = {
        ".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache",
        "runs", "build", "dist", "target", ".cache",
    }
    matched: List[Path] = []
    visited = 0
    try:
        for root_str, dirs, files in os.walk(target):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            root_path = Path(root_str)
            for fname in files:
                visited += 1
                if visited > 4000:
                    return []
                fpath = root_path / fname
                if not is_evidence_file(str(fpath)):
                    continue
                rel_posix = fpath.relative_to(target).as_posix()
                if pos_compiled and not any(rx.match(rel_posix if mp else fname) for mp, rx in pos_compiled):
                    continue
                if any(rx.match(rel_posix if mp else fname) for mp, rx in neg_compiled):
                    continue
                matched.append(fpath)
                if len(matched) > 64:
                    return []
    except OSError:
        return []
    return sorted(matched)


def _codex_readonly_subagent_role(payload: Dict[str, Any]) -> str:
    """当 client=='codex' 且 rollout 首条 session_meta 明确标识当前会话自身为 readonly-* 子代理时返回其名称。"""
    if payload.get("_client") != "codex":
        return ""
    raw_tp = user_words.strip_win_extended_prefix(
        str(payload.get("transcript_path") or payload.get("transcriptPath") or "")
    )
    if not raw_tp:
        return ""
    tp = Path(raw_tp).expanduser()
    if not tp.is_file():
        return ""
    try:
        first_line, too_long = user_words.read_bounded_first_line(tp)
        if too_long or not first_line:
            return ""
        entry = json.loads(user_words.decode_jsonl_line(first_line).lstrip("\ufeff"))
    except (OSError, ValueError, RecursionError):
        return ""
    if not isinstance(entry, dict) or entry.get("type") != "session_meta":
        return ""
    meta = entry.get("payload")
    if not isinstance(meta, dict):
        return ""

    def _pick_readonly(obj: Any) -> str:
        if isinstance(obj, str):
            val = obj.strip()
            return val if val.lower().startswith("readonly-") else ""
        if isinstance(obj, dict):
            for k in (
                "agent_role", "agent_nickname", "subagent", "agent_type", "subagent_type",
                "agent_name", "role", "name", "custom", "other", "thread_spawn",
            ):
                if k in obj:
                    hit = _pick_readonly(obj[k])
                    if hit:
                        return hit
        return ""

    for top_key in ("agent_role", "agent_nickname", "subagent", "agent_type", "subagent_type", "agent_name"):
        if top_key in meta:
            hit = _pick_readonly(meta[top_key])
            if hit:
                return hit
    src = meta.get("source")
    if isinstance(src, dict) and "subagent" in src:
        hit = _pick_readonly(src["subagent"])
        if hit:
            return hit
    return ""


def _extract_native_shell_command(args: Dict[str, Any]) -> str:
    for key in ("command", "cmd", "CommandLine", "command_line"):
        raw_cmd = args.get(key)
        if raw_cmd is not None and raw_cmd != "" and raw_cmd != []:
            if isinstance(raw_cmd, list):
                return " ".join(shlex.quote(str(part)) for part in raw_cmd)
            return str(raw_cmd)
    return ""


def _sed_has_mutating_flags_or_cmds(args: List[str]) -> bool:
    scripts: List[str] = []
    explicit_e = False
    i = 0
    n = len(args)
    while i < n:
        a = args[i]
        low = a.lower()
        if a == "--":
            i += 1
            break
        if low == "--in-place" or low.startswith("--in-place=") or a.startswith("-i") or (
            a.startswith("-") and not a.startswith("--") and "i" in a[1:]
        ):
            return True
        if low in ("-f", "--file") or low.startswith("--file=") or (a.startswith("-f") and not a.startswith("--")):
            return True
        if a in ("-e", "--expression") and i + 1 < n:
            explicit_e = True
            scripts.append(args[i + 1])
            i += 2
            continue
        if low.startswith("--expression="):
            explicit_e = True
            scripts.append(a.split("=", 1)[1])
            i += 1
            continue
        if a.startswith("-e") and not a.startswith("--") and len(a) > 2:
            explicit_e = True
            scripts.append(a[2:])
            i += 1
            continue
        if a.startswith("-"):
            i += 1
            continue
        if not explicit_e and not scripts:
            scripts.append(a)
        i += 1
    for expr in scripts:
        # 拦截 sed 写文件指令 w/W 与 GNU sed 执行命令指令 e
        if re.search(r"(?:^|[;\n}])\s*(?:\d+|\$|/[^/]*/)?(?:\s*,\s*(?:\d+|\$|/[^/]*/))?\s*[wWe]\b", expr):
            return True
        if re.search(r"s(?P<d>[^\\\s])(?:\\.|(?!(?P=d)).)*(?P=d)(?:\\.|(?!(?P=d)).)*(?P=d)[0-9gipmM]*[wWe]", expr):
            return True
    return False


def _python_tokens_is_safe_inline_readonly(
    tokens: List[str], heredoc_blocks: Optional[Dict[str, str]] = None
) -> bool:
    args = tokens[1:]
    if not args:
        return False
    if len(args) == 1 and args[0] in ("--version", "-V", "--help", "-h"):
        return True
    i = 0
    n = len(args)
    code_str: Optional[str] = None
    while i < n:
        tok = args[i]
        if tok == "--":
            return False
        if tok in ("-W", "-X", "-Q", "--check-hash-based-pycs"):
            i += 2
            continue
        if tok == "--safe-path" or tok.startswith(("-W", "-X", "-Q", "--check-hash-based-pycs=")) or re.fullmatch(r"-[0-9][0-9.]*", tok):
            i += 1
            continue
        m_c = re.fullmatch(r"-[BbIdEisSuqvVxOPR]*c(.*)", tok, re.DOTALL)
        if m_c:
            if m_c.group(1):
                code_str = m_c.group(1)
            elif i + 1 < n:
                code_str = args[i + 1]
            break
        if tok.startswith("-") and tok != "-" and not tok.startswith("-m") and tok != "--":
            if re.fullmatch(r"-[BbIdEisSuqvVxOPR]+", tok):
                i += 1
                continue
        return False
    if code_str is None:
        return False
    if heredoc_blocks and code_str in heredoc_blocks:
        code_str = heredoc_blocks[code_str]
    try:
        tree = ast.parse(code_str)
    except (SyntaxError, ValueError, RecursionError):
        return False
    blocked_imports = {
        "shutil", "tempfile", "subprocess", "ctypes", "pty", "socket", "urllib", "http",
        "importlib", "builtins", "sqlite3", "zipfile", "tarfile", "logging",
    }
    blocked_builtins = {"exec", "eval", "compile", "__import__", "getattr", "setattr", "delattr", "input"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] in blocked_imports for alias in node.names):
                return False
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] in blocked_imports:
                return False
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in blocked_builtins:
            return False
    return True


_READONLY_SUBAGENT_EXPLICIT_MUTATION_VERBS = (
    _SHELL_DELETE_VERBS
    | _SHELL_CREATE_WRITE_VERBS
    | _SHELL_MOVE_VERBS
    | _SHELL_COPY_VERBS
    | _SHELL_LINK_VERBS
    | {"sed", "perl", "python", "python3", "py"}
    | {"apply_patch", "patch", "chmod", "chown", "chgrp", "truncate", "unlink", "shred", "dd", "install", "xargs"}
    | {"pytest", "make", "cmake", "ninja", "ctest", "cargo", "npm", "npx", "pnpm", "yarn", "node", "deno", "bun", "awk", "gawk", "mawk", "curl", "wget"}
    | {"bash", "sh", "zsh", "dash", "ksh", "mksh", "ash", "pwsh", "powershell", "cmd", "ruby", "php", "lua", "julia", "tclsh", "expect", "sqlite3", "eval", "source"}
)


_TRUSTED_RO_TOOL_RULES: Dict[str, Tuple[frozenset, Tuple[str, ...]]] = {
    "axiom_gate.py": (
        frozenset({"check-lean", "report"}),
        ("--output-md", "--allow-probe-exec", "--lean-cmd"),
    ),
    "cae_harness.py": (
        frozenset({"read-plan", "check-grounding", "status", "trace", "wait", "human-locks"}),
        ("--output", "-o", "--sync-generation"),
    ),
    "cloud_handoff_guard.py": (
        frozenset({"resume-check"}),
        ("--manifest-out",),
    ),
}


def _python_tokens_is_safe_trusted_readonly_tool(tokens: List[str], base_cwd: Optional[str]) -> bool:
    args = tokens[1:]
    if not args:
        return False
    i = 0
    n = len(args)
    script_raw: Optional[str] = None
    tool_args: List[str] = []
    while i < n:
        tok = args[i]
        if tok in ("--", "-"):
            return False
        if tok in ("-W", "-X", "-Q", "--check-hash-based-pycs"):
            if i + 1 >= n:
                return False
            i += 2
            continue
        if (
            tok == "--safe-path"
            or tok.startswith(("-W", "-X", "-Q", "--check-hash-based-pycs="))
            or re.fullmatch(r"-[0-9][0-9.]*", tok)
        ):
            i += 1
            continue
        if tok.startswith("-"):
            if tok.startswith(("-c", "-m", "-i")) or not re.fullmatch(r"-[BbIdEsSuqvVxOPR]+", tok):
                return False
            i += 1
            continue
        script_raw = _unquote_shell_word(tok)
        tool_args = [_unquote_shell_word(x) for x in args[i + 1 :]]
        break
    if not script_raw or not tool_args:
        return False
    try:
        resolved_sp = resolve_target_path(script_raw, base_cwd, [])
        if is_reparse_or_link(resolved_sp) or not resolved_sp.is_file():
            return False
    except (OSError, ValueError, RuntimeError):
        return False
    if not (_is_trusted_readonly_skill_root(resolved_sp) or _is_trusted_system_binary_path(str(resolved_sp), base_cwd)):
        return False
    rule = _TRUSTED_RO_TOOL_RULES.get(resolved_sp.name)
    if rule is None:
        return False
    allowed_subcmds, forbidden_prefixes = rule
    subcmd = tool_args[0].strip()
    if subcmd not in allowed_subcmds:
        return False
    for arg in tool_args[1:]:
        arg_low = arg.strip().lower()
        opt_head = arg_low.partition("=")[0]
        for bad in forbidden_prefixes:
            bad_low = bad.lower()
            if opt_head == bad_low:
                return False
            if opt_head.startswith("--") and len(opt_head) >= 3 and bad_low.startswith(opt_head):
                return False
            if bad_low == "-o" and arg_low.startswith("-o") and len(arg_low) > 2 and not arg_low.startswith("--"):
                return False
    return True


_SAFE_RO_PY_HEREDOC_RE = re.compile(
    r"(^|[;&|]\s*)"
    r"((?:python[0-9.]*|py)(?:\.exe)?(?:\s+(?:-[BbIdEisSuqvVxOPR]+|--safe-path|-[WXQ]\s+\S+|-[WXQ]\S+|--check-hash-based-pycs(?:=\S+|\s+\S+)))*)"
    r"(?:\s+-)?\s*<<(-?)\s*(?:'([A-Za-z0-9_.-]+)'|\\([A-Za-z0-9_.-]+)|([A-Za-z0-9_.-]+))([ \t]*[^\r\n]*)\r?\n([\s\S]*?)\r?\n\t*(?:\4|\5|\6)(?=\r?\n|$)",
    re.MULTILINE,
)


def _rewrite_safe_readonly_py_heredocs(cmd_str: str) -> Tuple[str, Dict[str, str]]:
    blocks: Dict[str, str] = {}

    def _repl(m: re.Match[str]) -> str:
        prefix, py_head, dash, sq_delim, esc_delim, bare_delim, tail, body = (
            m.group(1), m.group(2), m.group(3), m.group(4), m.group(5), m.group(6), m.group(7), m.group(8)
        )
        if _SHELL_REDIRECT_RE.search(tail):
            return m.group(0)
        if bare_delim and ("$" in body or "`" in body):
            return m.group(0)
        if dash == "-":
            body = "\n".join(line.lstrip("\t") for line in body.splitlines())
        marker = f"__RO_PY_HD_{len(blocks)}__"
        blocks[marker] = body
        return f"{prefix}{py_head} -c {marker}{tail}"

    return _SAFE_RO_PY_HEREDOC_RE.sub(_repl, cmd_str), blocks


def _detect_readonly_subagent_command_mutation(cmd_str: str, base_cwd: Optional[str]) -> Optional[Tuple[str, str, str]]:
    hit = _detect_command_external_mutation(cmd_str, base_cwd, [], [], allow_os_temp=False)
    if hit:
        return hit
    dispatch_src, ro_hd_blocks = _rewrite_safe_readonly_py_heredocs(cmd_str) if "<<" in cmd_str else (cmd_str, {})
    for tokens in _dispatch_commands(dispatch_src):
        if not tokens:
            continue
        head = Path(tokens[0].replace("\\", "/")).name.lower().removesuffix(".exe")
        is_py_bin = head in ("python", "python3", "py") or bool(re.fullmatch(r"python[0-9.]+", head))
        if head in _READONLY_SUBAGENT_EXPLICIT_MUTATION_VERBS or is_py_bin:
            if head == "sed":
                if _sed_has_mutating_flags_or_cmds(tokens[1:]):
                    return "只读子代理禁止修改型 sed 命令 (sed)", tokens[0], _compact_snippet(" ".join(tokens))
                continue
            if head == "perl":
                if not (len(tokens) == 2 and tokens[1] in ("-v", "-V", "-h", "--help", "--version")):
                    return "只读子代理禁止执行 perl 脚本或内联修改 (perl)", tokens[0], _compact_snippet(" ".join(tokens))
                continue
            if is_py_bin:
                if not (
                    _python_tokens_is_safe_inline_readonly(tokens, ro_hd_blocks)
                    or _python_tokens_is_safe_trusted_readonly_tool(tokens, base_cwd)
                ):
                    return f"只读子代理禁止执行脚本、模块或动态 Python 命令 ({head})", tokens[0], _compact_snippet(" ".join(tokens))
                continue
            return f"只读子代理禁止写删或修改命令 ({head})", tokens[0], _compact_snippet(" ".join(tokens))
        if head == "find" and any(
            a in ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls")
            for a in tokens[1:]
        ):
            return "只读子代理禁止 find 删除或执行副作用", "find", _compact_snippet(" ".join(tokens))
        if head == "git":
            unquoted_git_toks = [_unquote_shell_word(t) for t in tokens]
            subcmd, subargs = handoff_gate._git_subcommand(tokens)
            ro_safe = handoff_gate._git_readonly_subargs_safe(subcmd, subargs)
            prefix_ok = _shell_lex.parse_readonly_git_prefix(unquoted_git_toks)[0]
            if not prefix_ok and subcmd == "branch":
                probe_toks = [("status" if t.lower() == "branch" else t) for t in unquoted_git_toks]
                prefix_ok = _shell_lex.parse_readonly_git_prefix(probe_toks)[0]
            is_ro = prefix_ok and (
                (subcmd in handoff_gate.GIT_READONLY_SUBCMDS and ro_safe)
                or (subcmd == "branch" and handoff_gate._git_branch_is_readonly(subargs) and ro_safe)
            )
            if not is_ro:
                label = f"git {subcmd}".strip() if subcmd else "git"
                return f"只读子代理禁止修改型 Git 命令 ({label})", label, _compact_snippet(" ".join(tokens))
    return None


def _claude_check_polling(
    tool_name: str,
    args: Dict[str, Any],
    sid: str,
    cwd: Optional[str],
    state_dir: Path,
    logs_dir: Path,
    client: str = "claude",
) -> Dict[str, Any]:
    tool_name = _native_tool_name(tool_name)
    raw_target = ""
    if tool_name in ("Read", "read_file", "view_file"):
        raw_target = str(args.get("file_path") or args.get("path") or args.get("Path") or args.get("AbsolutePath") or "")
        signature = json.dumps({key: args.get(key) for key in ("offset", "limit", "StartLine", "EndLine")}, sort_keys=True)
    elif tool_name == "Grep":
        raw_target = str(args.get("path") or cwd or "")
        signature = json.dumps({key: args.get(key) for key in
                                ("pattern", "glob", "output_mode", "head_limit", "offset", "type", "-i", "-n", "-A", "-B", "-C", "multiline")},
                               sort_keys=True, ensure_ascii=False)
    elif tool_name in ("Bash", "PowerShell", "exec_command", "bash", "shell", "shell_command"):
        native_cmd = _extract_native_shell_command(args)
        obs_decision, obs_exclusive = _check_harness_obs_polling_locked(
            native_cmd, sid, cwd, state_dir, logs_dir, client=client,
        )
        if obs_decision is not None:
            return _claude_permission(obs_decision[0], obs_decision[1])
        if obs_exclusive:
            return {}
        raw_target, subsystem, signature = parse_run_command_evidence(native_cmd)
        if subsystem:
            return {}
    else:
        return {}
    if not raw_target:
        return {}
    target = resolve_target_path(raw_target, cwd, [])
    if tool_name == "Grep" and target.is_dir():
        targets = _claude_grep_evidence_targets(target, args.get("glob"))
    else:
        targets = [target] if is_evidence_file(str(target)) else []
    fingerprints = []
    for path in targets:
        if (_is_inside_dir(path, state_dir) and not _is_obs_live_or_trace_path(path)) or _is_inside_dir(path, logs_dir):
            continue
        fp = compute_file_fingerprint(path)
        if fp:
            fingerprints.append(fp)
    if not fingerprints:
        return {}
    state_file = state_dir / f"{sid}_status_guard.json"
    state = _load_guard_state(state_file, sid, logs_dir, client=client)
    query_key = f"claude:{tool_name}:{_canonical_path_key(target)}|{signature}"
    previous = state["records"].get(query_key)
    unchanged = isinstance(previous, dict) and previous.get("files") == fingerprints
    state["records"][query_key] = {"files": fingerprints, "params": signature}
    _save_guard_state(state_file, state, sid)
    if unchanged:
        reason = ("【user-guard 防空转门禁阻断】目标证据文件内容与查询参数自上次读取后未发生任何变化。"
                  "请等待后台任务产生新输出或先推进其他工作；改变读取区间或查询参数后将自动放行。")
        log_event("PreToolUse:status_guard", sid, f"DENIED unchanged {client} {tool_name}", logs_dir, client=client)
        return _claude_permission("deny", reason)
    return {}


def _native_readonly_violation(payload, tool_name, args, command, base_cwd, sid, logs_dir, client):
    ro_subagent = _codex_readonly_subagent_role(payload)
    if ro_subagent:
        ro_hit: Optional[Tuple[str, str, str]] = None
        if tool_name in _NATIVE_WRITE_TOOLS:
            targets = _file_write_targets(args, native=True)
            target = targets[0] if targets else "<FILE>"
            ro_hit = (f"{tool_name} 修改文件", target, "")
        elif tool_name == "apply_patch":
            ro_hit = ("apply_patch 修改文件", "<PATCH>", "")
        elif tool_name.lower() == "write_stdin":
            ro_hit = ("write_stdin 向会话写入标准输入", f"session_id={args.get('session_id', '<SESSION>')}", "")
        elif tool_name in _SHELL_TOOLS:
            ro_hit = _detect_readonly_subagent_command_mutation(command, base_cwd)
        if ro_hit:
            ro_act, ro_tgt, ro_snip = ro_hit
            ro_reason = (
                f"【user-guard 只读子代理硬边界】当前 Codex 会话为只读子代理（{ro_subagent}），"
                f"严禁执行写文件、apply_patch 或写删命令：{ro_act} -> {ro_tgt}。"
            )
            if ro_snip:
                ro_reason += f"触发语句：{ro_snip}。"
            log_event("PreToolUse:readonly_subagent", sid, ro_reason, logs_dir, client=client)
            return _claude_permission("deny", ro_reason)

    return None


_RELEASE_BOUNDARY_HITS = {
    "<REMOTE_GIT_PUSH>": {"push_branch", "push_tag"},
    "<GIT_TAG_MUTATION>": {"tag_create"},
    "<GH_RELEASE_MUTATION>": {"release_create"},
}
_SIMPLE_SHELL_WORD = re.compile(r'''[^ \t'";|&<>()]+|'[^']*'|"[^"]*"''')
_DIRECT_SHELL_WRITES = {"set-content", "add-content", "out-file", "touch"}


def _git_push_is_readonly(args: List[str]) -> bool:
    dry_run = False
    if args in (["-h"], ["--help"]):
        return True
    for raw in args:
        token = _unquote_shell_word(raw)
        if token == "--":
            break
        if token in {"-n", "--dry-run"}:
            dry_run = True
        elif token.startswith("-") and token not in {"-v", "-q", "-u", "--verbose", "--quiet", "--porcelain",
                                                     "--set-upstream", "--no-follow-tags"}:
            return False
    return dry_run


def _git_tag_is_readonly(args: List[str]) -> bool:
    if args in (["-h"], ["--help"]):
        return True
    mode = False
    positional = False
    index = 0
    selectors = {"--contains", "--no-contains", "--points-at", "--merged", "--no-merged"}
    values = selectors | {"--sort", "--format"}
    while index < len(args):
        token = _unquote_shell_word(args[index])
        name, equals, _ = token.partition("=")
        if token == "--":
            return mode or (not positional and index + 1 == len(args))
        if token in {"-l", "-v", "--list", "--verify"} or name in selectors:
            mode = True
        elif name not in values and name not in {"--column", "--no-column", "-i", "--ignore-case"} and not re.fullmatch(r"-n[0-9]*", token):
            if token.startswith("-"):
                return False
            positional = True
        if name in values and not equals and index + 1 < len(args):
            value = _unquote_shell_word(args[index + 1])
            if name in selectors and value.startswith("-"):
                pass  # 选择器可省略提交，下一项仍须作为选项检查。
            elif value.startswith("--"):
                return False
            else:
                index += 1
        index += 1
    return mode or not positional


def _simple_shell_words(command: str) -> List[str]:
    if not command or any(char in command for char in "\r\n\0$%^" + chr(96)):
        return []
    words = []
    end = 0
    for match in _SIMPLE_SHELL_WORD.finditer(command):
        gap = command[end:match.start()]
        if (words and not gap) or gap.strip():
            return []
        word = match[0]
        if word[0] in "\"'":
            word = word[1:-1]
        words.append(word)
        end = match.end()
    return words if not command[end:].strip() else []


def _parse_release_action(command: str, grants) -> Optional[Dict[str, Any]]:
    if any(char in command for char in ";|&<>()") or re.search(r'''\\(?:['"\s\\]|$)''', command):
        return None
    words = _simple_shell_words(command)
    version = re.compile(grants.VERSION_TAG)
    ref_name = re.compile(grants.REF_NAME)
    if words[:2] == ["git", "push"]:
        args = [word for word in words[2:] if word not in {"--no-follow-tags", "--porcelain", "-v"}]
        if len(args) != 2 or args[0] != "origin":
            return None
        source, colon, target = args[1].partition(":")
        if not ref_name.fullmatch(source) or source.startswith("-"):
            return None
        if not colon and (version.fullmatch(source) or source.startswith("refs/tags/")):
            tag = source.removeprefix("refs/tags/")
            if not version.fullmatch(tag):
                return None
            kind, ref = "push_tag", f"refs/tags/{tag}"
        elif colon and not target.startswith("refs/heads/"):
            return None
        else:
            branch = (target if colon else source).removeprefix("refs/heads/")
            if not ref_name.fullmatch(branch) or branch.startswith(("-", "refs/")) or branch == "HEAD":
                return None
            kind, ref = "push_branch", f"refs/heads/{branch}"
        return {"kind": kind, "ref": ref, "source": source, "no_follow_tags": "--no-follow-tags" in words[2:]}
    if words[:2] == ["git", "tag"]:
        args = words[2:]
        if args and args[0] in {"-a", "-s"}:
            if len(args) not in (4, 5) or args[2] != "-m" or args[3].startswith("-"):
                return None
            args = [args[1], *args[4:]]
        if args and version.fullmatch(args[0]) and args[1:] in ([], ["HEAD"]):
            return {"kind": "tag_create", "ref": f"refs/tags/{args[0]}"}
    if words[:3] == ["gh", "release", "create"] and len(words) >= 4 and version.fullmatch(words[3]):
        options = iter(words[4:])
        repo_arg = None
        notes_file = None
        for option in options:
            if option in {"--repo", "--title", "--notes", "--notes-file"}:
                value = next(options, None)
                if value is None or value.startswith("-"):
                    return None
                if option == "--repo":
                    if repo_arg is not None:
                        return None
                    repo_arg = value
                if option == "--notes-file":
                    if notes_file is not None:
                        return None
                    notes_file = value
            elif option not in {"--latest", "--verify-tag"}:
                return None
        if repo_arg and "--verify-tag" in words[4:]:
            return {"kind": "release_create", "ref": f"refs/tags/{words[3]}", "repo_arg": repo_arg,
                    "notes_file": notes_file}
    return None


def _grant_host_path(target, base_cwd, *, from_shell, msys_shell=False):
    if target.startswith("<") or _extract_remote_unc_from_str(target):
        return None
    host = _host_path_string(target, base_cwd, from_shell=from_shell, msys_shell=msys_shell)
    if not host or _has_unexpanded_dynamic_var(host) or _extract_remote_unc_from_str(host):
        return None
    candidate = Path(host)
    if not candidate.is_absolute() and base_cwd:
        candidate = Path(base_cwd) / candidate
    return candidate if candidate.is_absolute() else None


def _codex_grant_coverage(hits, command, context, rescan, tool_name, state_dir, sid, trace):
    """逐个核验命中。Shell 探测只返回首个命中，故每次只放入已核验的精确目标再继续扫描。"""
    try:
        from _lib import action_grants as grants
    except ImportError:
        return "module_missing", None, ()
    _, roots, _, _, base_cwd = context
    action = None
    paths = set()
    words = _simple_shell_words(command) if command else []
    if command and tool_name in _SHELL_TOOLS:
        action = _parse_release_action(command, grants)
    path_tool = tool_name in (*_NATIVE_WRITE_TOOLS, "apply_patch")
    shell_write = (
        tool_name in _SHELL_TOOLS and words and words[0].lower() in _DIRECT_SHELL_WRITES
        and not _outer_shell_operators(command)
        and not any(char in command for char in ",*?[]{}")
    )
    if action is not None:
        if len(hits) == 1 and action["kind"] in _RELEASE_BOUNDARY_HITS.get(hits[0][1], ()):
            if base_cwd and _is_write_target_allowed(base_cwd, None, roots, context[2], False, from_shell=False):
                from _lib.grant_git import git_scope, local_tag_object

                action["scope"] = git_scope(base_cwd)
                if action["scope"] is None:
                    return "scope_unavailable", None, ()
                if action["kind"] in ("push_tag", "release_create"):
                    action["local_tag_object"] = local_tag_object(action["scope"], action["ref"])
                action["cwd"] = base_cwd
                return grants.check_grants(state_dir, sid, time.time(), action=action, trace=trace), action, ()
        return "ineligible", None, ()
    home = _normalize_cross_env_lexical(str(Path.home()), from_shell=False).rstrip("/")
    protected = (
        *roots.protected_state, roots.human_policy_dir, *_PROTECTED_EXTERNAL_PREFIXES,
        *(f"{home}/{name}" for name in (".codex", ".claude", ".dsh", ".gemini/config", ".ssh", ".gnupg")),
    )
    msys = os.name == "nt" and tool_name in ("Bash", "bash")
    while hits:
        if not (path_tool or shell_write):
            return "ineligible", None, ()
        for description, target, _ in hits:
            if _is_dynamic_unresolved_hit(description, target) or any(
                word in description for word in ("worktree", "创建链接", "删除", "移动", "重命名", "Delete File", "Move to")
            ):
                return "ineligible", None, ()
            candidate = _grant_host_path(target, base_cwd, from_shell=bool(command), msys_shell=msys)
            if candidate is None:
                return "ineligible", None, ()
            if candidate in paths:
                if command:
                    return "ineligible", None, ()
                continue
            physical = _resolve_nearest_existing(str(candidate), None, from_shell=False)
            if physical is None or any(
                _touches_policy(_normalize_cross_env_lexical(str(path), from_shell=False), key)
                for path in (candidate, physical) for key in protected
            ):
                return "ineligible", None, ()
            status = grants.check_grants(state_dir, sid, time.time(), paths=(candidate,), trace=trace)
            if status != "granted":
                return status, None, ()
            paths.add(candidate)
        if not command:
            break
        hits = rescan(replace(roots, granted_targets=frozenset(paths)))
    return "granted", None, tuple(paths)


def _native_boundary_response(hit, display, summary, sid, logs_dir, client, grant_status="ineligible"):
    action, target, snippet = hit
    # Codex PreToolUse 上游协议不支持 "ask"（会报钩子错并 fail-open 放行），因此 Codex 越界写采用 fail-closed "deny"
    decision = "deny" if (_is_headless_subtask() or client == "codex") else "ask"
    reason = (f"【user-guard 项目目录硬边界】当前项目根目录：{display}。"
              f"具体写删动作：{action}；项目外目标路径：{target}。")
    if summary:
        reason += f"任务说明：{summary}。"
    if snippet:
        reason += f"触发语句：{snippet}。"
    if _is_headless_subtask():
        reason += "无头子任务禁止越界写入。"
    elif client == "codex":
        if grant_status == "ineligible":
            reason += "该类动作无法在会话内授权，须由用户按适用规则人工执行。"
            if target == "<GH_RELEASE_MUTATION>":
                reason += "创建已推送标签的 Release 可使用 gh release create <标签> --repo <所有者/仓库> --verify-tag。"
        elif grant_status == "module_missing":
            reason += "当前钩子安装缺少会话授权模块，须更新钩子分发后才能消费授权。"
        elif grant_status == "scope_unavailable":
            reason += "无法确定该工作目录的 Git 仓库、HEAD 或唯一的 origin 端点。"
        elif grant_status == "out_of_order":
            reason += "此版本须依次创建标签、推送标签、创建 Release。"
        elif grant_status == "identity":
            reason += "缺少对应授权的可信交互主会话记录。"
        elif grant_status == "release_precondition":
            reason += ("发布前提未通过，请核对目标引用、仓库和提交；打标须通过生产 release_gate，"
                       "推标签须与远端 main 一致，创建 Release 须指定 --repo 和 --verify-tag。若网络耗时较长，"
                       "用 python -I 调用已安装的 release_gate.py check --prepare-hook，传入仓库、标签和当前 --stage。授权次数已保留。")
        else:
            reason += {
                "missing": "缺少对应授权。",
                "expired_or_used": "授权已过期或已使用。",
                "unavailable": "无法核实或消费会话授权。",
            }[grant_status]
            reason += '请由用户直接输入标准授权句，例如“授权推送 main 分支”“授权发布 V5.1.1”“授权写入 D:\\某目录”。'
    else:
        reason += "按 R4，改动项目外业务文件或全局配置须先获得用户明确批准。"
    log_event("PreToolUse:workspace_boundary", sid, reason, logs_dir, client=client)
    return _claude_permission(decision, reason)


def _trusted_human_lock_command(command: str, base_cwd: Optional[str], *, force_readonly: bool = False) -> bool:
    if not command or any(c in command for c in ";&|<>$\n\r`"):
        return False
    tokens = [handoff_gate._strip_token_quotes(t) for t in handoff_gate._safe_split_clause_tokens(command)]
    if not tokens:
        return False
    if re.fullmatch(r"(?:python[0-9.]*|py)(?:\.exe)?", tokens[0], re.I):
        if force_readonly and _python_tokens_is_safe_trusted_readonly_tool(tokens, base_cwd):
            return True
        idx = 1
        while idx < len(tokens):
            t = tokens[idx]
            if t in ("-B", "-u", "-S", "-E", "-s", "-I"):
                idx += 1
            elif t in ("-X", "-W") and idx + 1 < len(tokens):
                idx += 2
            elif t.startswith(("-X", "-W")) and len(t) > 2:
                idx += 1
            else:
                break
        tokens = tokens[idx:]
    if len(tokens) < 2 or Path(tokens[0].replace("\\", "/")).name != "cae_harness.py":
        return False
    try:
        raw_sc = Path(tokens[0]).expanduser()
        script = (raw_sc if raw_sc.is_absolute() else (Path(base_cwd or ".") / raw_sc)).resolve()
    except OSError:
        return False
    default_installed = (HOOKS_DIR.parent / "skills" / "cae-harness" / "scripts" / "cae_harness.py").resolve()
    if not (script == default_installed or _is_trusted_readonly_skill_root(script)):
        return False
    subcmd = tokens[1]
    if force_readonly:
        if subcmd not in ("human-locks", "status", "trace", "wait", "read-plan", "check-grounding"):
            return False
    elif subcmd not in ("human-locks", "audit", "task", "gate", "batch", "followup", "status", "trace", "wait", "read-plan", "check-grounding", "reconcile", "cross-check"):
        return False
    for t in tokens[2:]:
        if t == "-o" or (t.startswith("-o") and not t.startswith("--")):
            return False
        opt_h = t.partition("=")[0].lower()
        if opt_h.startswith("--") and len(opt_h) >= 3:
            if force_readonly and "--sync-generation".startswith(opt_h):
                return False
            if any(flag.startswith(opt_h) for flag in _HARNESS_CLI_WRITE_FLAGS if flag != "--sync-generation"):
                return False
    return True


def _pre_tool_use(payload, boundary_payload, client, tool_name, display_tool, raw_input, state_dir, logs_dir,
                  *, before_grant_commit=None):
    native = client != "antigravity"
    args = raw_input if isinstance(raw_input, dict) else {}
    cwd = boundary_payload.get("cwd")
    directory_values = [cwd, args.get("workdir"), args.get("Cwd"), args.get("cwd")]
    workspace_paths = boundary_payload.get("workspacePaths")
    if isinstance(workspace_paths, list):
        directory_values.extend(workspace_paths)
    if any(isinstance(value, str) and _extract_remote_unc_from_str(value) for value in directory_values):
        reason = "【user-guard】工作目录位于跨机网络共享，拒绝文件系统探测。"
        return _claude_permission("deny", reason) if native else {"decision": "deny", "reason": reason}
    try:
        policy = _core.read_human_locks()
        invalid = False
    except (OSError, ValueError, RecursionError):
        policy, invalid = None, True
    reason = None
    if invalid or policy:
        command = _pre_tool_command(tool_name, args, native=native)
        backend = "agy" if client == "antigravity" else client
        is_delegation = _native_dispatch(tool_name, args) or tool_name in (
            "followup_task", "create_thread", "send_message_to_thread", "send_message_to_agent", "send_message",
        )
        channel = _native_channel(tool_name) if is_delegation else "cae_harness_headless"
        if is_delegation:
            managed_readers = ("readonly-reader", "readonly-collaborator", "readonly-auditor")
            writable = tool_name in ("run_workflow", "swarm") or not _native_readonly(args, managed_readers.__contains__)
            reason = "invalid_policy" if invalid else _core.human_lock_denial(policy, backend, channel, writable)
            if not reason and _is_headless_subtask():
                reason = _core.human_lock_denial(policy, backend, "cae_harness_headless", writable)
        elif invalid or policy["force_readonly"] or (
            _is_headless_subtask() and ("cae_harness_headless" in policy["disabled_writable_channels"]
                                        or backend in policy["disabled_backends"])
        ):
            force_ro = bool(policy and policy["force_readonly"])
            if tool_name in (*_NATIVE_WRITE_TOOLS, *FILE_MUTATION_TOOLS, "apply_patch") or (
                tool_name.lower() == "write_stdin" and command
            ):
                reason = "invalid_policy" if invalid else "readonly_required"
            elif tool_name in _SHELL_TOOLS or command:
                if not _trusted_human_lock_command(command, cwd, force_readonly=force_ro) and (
                    "cae_harness.py" in command.lower() or handoff_gate._classify_run_command(command) != "readonly_inspect"
                    or _detect_readonly_subagent_command_mutation(command, cwd)
                ):
                    reason = "invalid_policy" if invalid else "readonly_required"
            elif tool_name not in (
                "Read", "Grep", "Glob", "read_file", "view_file", "view_image", "open_image",
                "list_dir", "list_directory", "command_status", "swarm_wait", "wait_agent", "wait",
                "write_stdin", "list_agents",
            ):
                reason = "unverified_readonly_tool"
    if reason:
        msg = f"【user-guard 人工硬锁】已拒绝受限操作（{reason}）"
        result = _claude_permission("deny", msg) if native else {"decision": "deny", "reason": msg}
    else:
        result = _pre_tool_with_boundary(
            payload, boundary_payload, client, tool_name, display_tool, raw_input, state_dir, logs_dir,
            before_grant_commit=before_grant_commit,
        )
    if not invalid and not _is_headless_subtask() and (
        policy or (state_dir / "dispatch_plans" / "human_lock_observations").is_dir()
    ):
        sid = payload.get("session_id") if native else payload.get("conversationId")
        try:
            note = _core.human_lock_observation(state_dir / "dispatch_plans", sid, action="notify")
            if note["notify"]:
                result["systemMessage"] = f"人工锁已变更，请查看 human-locks 并同步代次 {note['generation']}。"
        except (OSError, ValueError, RecursionError) as exc:
            result["systemMessage"] = f"无法登记人工锁变更提醒：{exc}"
    return result



def _extract_tool_candidate_paths(tool_name: str, args: Dict[str, Any], raw_input: Any, command: str) -> List[str]:
    cands: List[str] = []
    for key in (*_SEARCH_PATH_KEYS, "Cwd", "cwd", "workdir", "working_directory", "WorkingDirectory", "ScriptPath", "scriptPath", "script_path"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            cands.append(val.strip())
    for list_key in ("Paths", "paths", "SearchPaths", "search_paths"):
        lval = args.get(list_key)
        if isinstance(lval, list):
            for item in lval:
                if isinstance(item, str) and item.strip():
                    cands.append(item.strip())
    patch_keys = _APPLY_PATCH_INPUT_KEYS if tool_name == "apply_patch" else ("patch", "patch_text", "input")
    for pkey in patch_keys:
        pval = args.get(pkey)
        if isinstance(pval, str) and "*** " in pval:
            for _op, raw_p in _APPLY_PATCH_HEADER_RE.findall(pval):
                if raw_p.strip():
                    cands.append(raw_p.strip())
    if isinstance(raw_input, str) and "*** " in raw_input:
        for _op, raw_p in _APPLY_PATCH_HEADER_RE.findall(raw_input):
            if raw_p.strip():
                cands.append(raw_p.strip())
    if tool_name in _RECURSIVE_OR_DIR_SEARCH_TOOLS and not cands:
        cands.append(".")
    return cands


def _load_raw_deny_lists(state_dir: Path, sid: str) -> Tuple[Optional[List[str]], Optional[List[str]], Optional[str]]:
    """读取全局与会话级读写禁区列表；格式非法时返回错误消息（fail-closed）。"""
    lg = user_words.get_runtime_tunables("loop_guards", HOOKS_DIR)
    cfg = lg.get("status_guard") if isinstance(lg.get("status_guard"), dict) else {}
    raw_read = cfg.get("deny_read_paths", [])
    raw_write = cfg.get("deny_write_paths", [])
    if not isinstance(raw_read, list) or not isinstance(raw_write, list):
        return None, None, "【user-guard 禁区配置错误】status_guard.deny_read_paths / deny_write_paths 必须为字符串列表（fail-closed 阻断）。"
    read_list: List[str] = []
    write_list: List[str] = []
    for label, src_list, dst_list in (("deny_read_paths", raw_read, read_list), ("deny_write_paths", raw_write, write_list)):
        for item in src_list:
            if not isinstance(item, str) or not item.strip():
                return None, None, f"【user-guard 禁区配置错误】{label} 含非字符串或空白条目（fail-closed 阻断）。"
            dst_list.append(item.strip())
    if user_words.valid_session_id(sid):
        sess_fp = state_dir / f"{sid}_deny_paths.json"
        if os.path.lexists(sess_fp):
            if is_reparse_or_link(sess_fp):
                return None, None, "【user-guard 禁区配置错误】会话禁区配置文件不得为符号链接（fail-closed 阻断）。"
            doc = user_words._read_state_json(sess_fp)
            if not isinstance(doc, dict):
                return None, None, "【user-guard 禁区配置错误】会话禁区配置文件无法解析（fail-closed 阻断）。"
            for label, key_name, dst_list in (
                ("session.deny_read_paths", "deny_read_paths", read_list),
                ("session.deny_write_paths", "deny_write_paths", write_list),
            ):
                s_items = doc.get(key_name, [])
                if not isinstance(s_items, list):
                    return None, None, f"【user-guard 禁区配置错误】{label} 必须为字符串列表（fail-closed 阻断）。"
                for item in s_items:
                    if not isinstance(item, str) or not item.strip():
                        return None, None, f"【user-guard 禁区配置错误】{label} 含非字符串或空白条目（fail-closed 阻断）。"
                    dst_list.append(item.strip())
    return read_list, write_list, None


def _compile_deny_entry(entry: str, base_cwd: Optional[str]) -> Tuple[List[str], Optional[re.Pattern[str]]]:
    """将单条禁区路径或通配前缀（如 \\\\192.168.*）编译为跨平台规范前缀键与可选通配正则。"""
    if "*" in entry or "?" in entry:
        norm_pat = entry.replace("\\", "/").strip().lower()
        if norm_pat.startswith("//?/unc/"):
            norm_pat = "//" + norm_pat[8:]
        regex_parts = ["^"]
        for ch in norm_pat:
            if ch == "*":
                regex_parts.append(".*")
            elif ch == "?":
                regex_parts.append(".")
            else:
                regex_parts.append(re.escape(ch))
        return [], re.compile("".join(regex_parts), re.IGNORECASE)
    keys: List[str] = []
    nk = _normalize_cross_env_lexical(entry, base_cwd, from_shell=False)
    if nk:
        keys.append(nk)
    if _extract_remote_unc_from_str(entry) is None:
        rp = _resolve_nearest_existing(entry, base_cwd, from_shell=False)
        if rp is not None:
            rk = _normalize_cross_env_lexical(str(rp), from_shell=False)
            if rk and rk not in keys:
                keys.append(rk)
    return keys, None


def _matches_compiled_deny(
    raw_target: str,
    base_cwd: Optional[str],
    compiled_entries: List[Tuple[str, List[str], Optional[re.Pattern[str]]]],
    *,
    block_ancestor_scan: bool = False,
) -> Optional[str]:
    cleaned = _unquote_shell_word(raw_target.strip())
    if not cleaned:
        return None
    slash_low = cleaned.replace("\\", "/").lower()
    if slash_low.startswith("//?/unc/"):
        slash_low = "//" + slash_low[8:]
    t_keys: List[str] = []
    nk = _normalize_cross_env_lexical(cleaned, base_cwd, from_shell=False)
    if nk:
        t_keys.append(nk)
    if _extract_remote_unc_from_str(cleaned) is None:
        rp = _resolve_nearest_existing(cleaned, base_cwd, from_shell=False)
        if rp is not None:
            rk = _normalize_cross_env_lexical(str(rp), from_shell=False)
            if rk and rk not in t_keys:
                t_keys.append(rk)
    for raw_entry, d_keys, d_re in compiled_entries:
        if d_re is not None:
            if d_re.search(slash_low) or any(d_re.search(tk) for tk in t_keys):
                return raw_entry
            continue
        for tk in t_keys:
            for dk in d_keys:
                if _is_under_norm_key(tk, dk):
                    return raw_entry
                if block_ancestor_scan and _is_under_norm_key(dk, tk):
                    return raw_entry
    return None


def _check_unc_and_deny_paths(
    tool_name: str,
    args: Dict[str, Any],
    raw_input: Any,
    command: str,
    context: Tuple[List[str], _BoundaryRoots, List[str], str, Optional[str]],
    state_dir: Path,
    sid: str,
) -> Tuple[Optional[Tuple[str, str]], Optional[Tuple[str, str, str]]]:
    """
    前置高危禁区与跨机 UNC 闸门（先于空禁区快通道执行）：
    返回 (hard_decision, confirmable_boundary_hit)。
    """
    projects, roots, _resolved, _display, base_cwd = context
    cands = _extract_tool_candidate_paths(tool_name, args, raw_input, command)
    script_text = str(args.get("Script") or args.get("script") or "") if tool_name == "run_workflow" else ""

    # 1) 纯内存跨机网络共享 UNC 检测（永不因 deny_read_paths 为空而跳过！）
    unc_hits: List[str] = []
    for c in cands:
        u = _extract_remote_unc_from_str(c)
        if u:
            unc_hits.append(u)
    for blob in (command, script_text):
        if blob:
            u = _extract_remote_unc_from_str(blob, prose=True)
            if u:
                unc_hits.append(u)

    read_list, write_list, cfg_err = _load_raw_deny_lists(state_dir, sid)
    if cfg_err:
        return ("deny", cfg_err), None

    # 2) 空禁区零磁盘快通道（跨机 UNC 已在上方纯内存拦截）
    if not read_list and not write_list:
        if unc_hits:
            return None, (f"访问跨机网络共享路径 (UNC: {tool_name})", unc_hits[0], _compact_snippet(command or script_text or unc_hits[0]))
        return None, None

    compiled_read = [(e, *_compile_deny_entry(e, base_cwd)) for e in read_list]
    compiled_write = [(e, *_compile_deny_entry(e, base_cwd)) for e in write_list]
    for target in _powershell_cleanup_targets(command):
        overlap = _matches_compiled_deny(target, base_cwd, compiled_read + compiled_write, block_ancestor_scan=True)
        if overlap:
            return ("deny", f"【user-guard 显式禁区硬阻断】清理目标与禁区规则 {overlap} 重叠"), None

    # 3) fail-closed 自锁冲突校验：严禁静默剔除覆盖当前工作区或门禁状态目录的禁读规则
    must_remain_readable = set(projects) | set(roots.protected_state)
    for raw_entry, d_keys, d_re in compiled_read:
        for prot_k in must_remain_readable:
            if not prot_k:
                continue
            if (d_re is not None and d_re.search(prot_k)) or any(_is_under_norm_key(prot_k, dk) for dk in d_keys):
                return (
                    "deny",
                    f"【user-guard 禁区配置自锁阻断】deny_read_paths 条目 `{raw_entry}` 覆盖了当前活跃工作区或门禁状态目录；"
                    "系统禁止静默剔除用户禁区规则，已按 fail-closed 阻断，请将禁读条目收窄至具体外部禁区目录。",
                ), None

    # 若命中跨机 UNC 且同时落入显式禁读/禁写表，直接硬阻断（不可确认放行）
    for u in unc_hits:
        matched_r = _matches_compiled_deny(u, base_cwd, compiled_read) if compiled_read else None
        matched_w = _matches_compiled_deny(u, base_cwd, compiled_write) if compiled_write else None
        if matched_r or matched_w:
            rule_hit = matched_r or matched_w
            return ("deny", f"【user-guard 显式禁区硬阻断】跨机共享路径 `{u}` 命中禁区规则 `{rule_hit}`，严禁任何读写访问。"), None

    is_recursive_search = tool_name in _RECURSIVE_OR_DIR_SEARCH_TOOLS
    is_write_or_mutating_tool = tool_name in (*_NATIVE_WRITE_TOOLS, *FILE_MUTATION_TOOLS, "apply_patch", "run_workflow", *_SUBAGENT_DELEGATION_TOOLS)

    for c in cands:
        if compiled_read:
            mr = _matches_compiled_deny(c, base_cwd, compiled_read, block_ancestor_scan=is_recursive_search)
            if mr:
                return (
                    "deny",
                    f"【user-guard 显式禁读硬阻断】工具 `{tool_name}` 访问或扫描路径 `{c}` 触及禁读区 `{mr}`（含祖先目录递归穿透拦截）。",
                ), None
        if compiled_write and is_write_or_mutating_tool:
            mw = _matches_compiled_deny(c, base_cwd, compiled_write)
            if mw:
                return (
                    "deny",
                    f"【user-guard 显式禁写硬阻断】工具 `{tool_name}` 目标路径 `{c}` 命中禁写区 `{mw}`，严禁修改。",
                ), None

    # 扫描 Shell 命令与 run_workflow 内联脚本中的路径词元，防止通过 cat/rg/python -c 穿透禁读或禁写区
    for blob_label, blob_text in (("命令行", command), ("工作流脚本", script_text)):
        if not blob_text:
            continue
        try:
            raw_words = shlex.split(blob_text, posix=False)
        except ValueError:
            raw_words = blob_text.split()
        probe_tokens = list(raw_words)
        for qm in re.finditer(r"""['"]([^'"\r\n]{2,})['"]""", blob_text):
            probe_tokens.append(qm.group(1))
        for tok in probe_tokens:
            clean_tok = tok.strip().strip(";,()[]{}")
            if clean_tok.startswith("-") and "=" in clean_tok:
                clean_tok = clean_tok.split("=", 1)[1]
            clean_tok = _unquote_shell_word(clean_tok)
            if not clean_tok or clean_tok in ("/", "\\") or clean_tok.startswith("-"):
                continue
            looks_path = (
                "/" in clean_tok or "\\" in clean_tok or ":" in clean_tok
                or clean_tok.startswith((".", "~", "$", "%"))
            )
            if not looks_path:
                continue
            expanded_tok = _expand_host_vars(clean_tok, base_cwd=base_cwd)
            if compiled_read:
                mr = _matches_compiled_deny(expanded_tok, base_cwd, compiled_read, block_ancestor_scan=True)
                if mr:
                    return (
                        "deny",
                        f"【user-guard 显式禁读硬阻断】{blob_label}参数 `{clean_tok}` 触及禁读区 `{mr}`，已硬性阻断。",
                    ), None
            if compiled_write and handoff_gate._classify_run_command(command) != "readonly_inspect":
                mw = _matches_compiled_deny(expanded_tok, base_cwd, compiled_write)
                if mw:
                    return (
                        "deny",
                        f"【user-guard 显式禁写硬阻断】{blob_label}参数 `{clean_tok}` 触及禁写区 `{mw}`，已硬性阻断。",
                    ), None

    if unc_hits:
        return None, (f"访问跨机网络共享路径 (UNC: {tool_name})", unc_hits[0], _compact_snippet(command or script_text or unc_hits[0]))
    return None, None


def _pre_tool_with_boundary(payload, boundary_payload, client, tool_name, display_tool, raw_input, state_dir, logs_dir,
                            *, before_grant_commit=None):
    """统一执行静态核验、会话事务和宿主响应转换。"""
    _sync_status_tunables()
    native = client != "antigravity"
    sid_key, trace_key = ("session_id", "transcript_path") if native else ("conversationId", "transcriptPath")
    sid = str(payload.get(sid_key) or "unknown_session").strip()
    trace = payload.get(trace_key)
    args = raw_input if isinstance(raw_input, dict) else {}
    command = _pre_tool_command(tool_name, args, native=native)
    def respond(decision, reason):
        if not native:
            return {"decision": decision, "reason": reason}
        return _claude_permission("deny" if client == "codex" and decision == "ask" else decision, reason)

    context = _collect_boundary_context(boundary_payload, state_dir, logs_dir)
    _, roots, _, display, base_cwd = context

    def boundary_response(hit, grant_status="ineligible"):
        if native:
            return _native_boundary_response(hit, display, summary, sid, logs_dir, client, grant_status)
        return _build_boundary_violation_response(display_tool, hit[0], hit[1], display, sid,
                                                  tool_summary=summary, snippet=hit[2], logs_dir=logs_dir)

    if native:
        readonly = _native_readonly_violation(payload, tool_name, args, command, base_cwd, sid, logs_dir, client)
        if readonly:
            return readonly

    deny_decision, unc_hit = _check_unc_and_deny_paths(
        tool_name, args, raw_input, command, context, state_dir, sid,
    )
    if deny_decision is not None:
        return respond(*deny_decision)

    hits, summary = _check_tool_boundary(
        tool_name, display_tool, args, raw_input, command, boundary_payload, context, native=native,
    )
    if unc_hit is not None and (client == "codex" or not hits):
        hits = [unc_hit]
    if hits or not context[0]:
        policy_dir = roots.human_policy_dir or _normalize_cross_env_lexical(str(_core.human_locks_path().parent))
        if not context[0] or (command and not (client == "codex" or _is_headless_subtask())):
            focused = ([policy_dir], _BoundaryRoots([], set(), policy_dir, True), [], display, base_cwd)
            policy_hits, _ = _check_tool_boundary(
                tool_name, display_tool, args, raw_input, command, boundary_payload, focused, native=native,
            )
        else:
            policy_hits = []
        if any(
            not _is_dynamic_unresolved_hit(action, target)
            and _policy_target(target, base_cwd, policy_dir)
            for action, target, _ in hits + policy_hits
        ):
            return respond("deny", "【user-guard 人工硬锁】策略目录仅限管理员在代理之外维护")
    if any(hit[1] == "<BARE_HEADLESS_CLI>" for hit in hits):
        return respond("deny", _BARE_HEADLESS_REASON)
    if hits and _is_headless_subtask():
        return boundary_response(hits[0])
    codex_grants = bool(hits and client == "codex")
    if codex_grants:
        if unc_hit is not None or not user_words.valid_session_id(payload.get("session_id")):
            return boundary_response(hits[0])
        _, grant_trace, _, _ = user_words.codex_hook_session(payload, interactive_only=True)
        if grant_trace is None:
            return boundary_response(hits[0], "identity")

        def rescan(granted_roots):
            rescanned, _ = _check_tool_boundary(
                tool_name, display_tool, args, raw_input, command, boundary_payload,
                (context[0], granted_roots, *context[2:]), native=True,
            )
            return rescanned

        grant_status, grant_action, grant_paths = _codex_grant_coverage(
            hits, command, context, rescan, tool_name, state_dir, sid, grant_trace,
        )
        if grant_status != "granted":
            return boundary_response(hits[0], grant_status)
    static_decision, heavy_tickets = _screen_dispatch(payload, tool_name, args, command)
    if static_decision:
        return respond(*static_decision)

    allow = {} if native else {"decision": "allow"}
    if not user_words.valid_session_id(sid):
        if hits:
            return boundary_response(hits[0])
        decision = _check_dispatch_decision_locked(payload, tool_name, args, sid, state_dir, heavy_tickets)
        return respond(*decision) if decision else allow

    try:
        with user_words.session_state_lock(state_dir, sid):
            if not native:
                handoff = handoff_gate.check_pre_tool_use_locked(payload, state_dir, boundary_blocked=bool(hits))
                if handoff is not None:
                    return handoff
            call_id = _extract_payload_tool_call_id(payload) if hits else ""
            for action, target, snippet in (() if codex_grants else hits):
                if not _reconcile_and_check_boundary_lease_locked(
                    sid, state_dir, trace, action, target, base_cwd, protected_state=roots.protected_state,
                    call_id=call_id, tool_name=tool_name,
                ):
                    return boundary_response((action, target, snippet))
            decision = _check_dispatch_decision_locked(payload, tool_name, args, sid, state_dir, heavy_tickets)
            if decision:
                return respond(*decision)
            try:
                if native:
                    result = _claude_check_polling(tool_name, args, sid, base_cwd, state_dir, logs_dir, client=client)
                else:
                    projects = payload.get("workspacePaths")
                    workspace_paths = projects if isinstance(projects, list) else []
                    result = _check_polling_locked(tool_name, args, sid, base_cwd, workspace_paths, trace, state_dir, logs_dir)
            except (OSError, ValueError) as exc:
                log_event("PreToolUse:poll_state_error", sid, f"轮询状态未更新（{exc}）", logs_dir, client=client)
                result = allow
        if not codex_grants:
            return result
        polling_decision = (result.get("hookSpecificOutput") or {}).get("permissionDecision")
        if polling_decision in ("deny", "ask") or result.get("continue") is False:
            return respond("deny", (result.get("hookSpecificOutput") or {}).get("permissionDecisionReason")
                           or "当前调用未通过工具检查。")
        if before_grant_commit is not None:
            blocked = before_grant_commit()
            if blocked is not None:
                return blocked
        from _lib.action_grants import check_grants

        if grant_action is not None:
            from _lib.grant_git import git_scope, release_precondition

            scope = grant_action["scope"]
            if not release_precondition(scope, grant_action) or git_scope(base_cwd) != scope:
                return boundary_response(hits[0], "release_precondition")

        grant_status = check_grants(
            state_dir, sid, time.time(), action=grant_action, paths=grant_paths, trace=grant_trace, consume=True,
            tool_id=_extract_payload_tool_call_id(payload),
        )
        return result if grant_status == "granted" else boundary_response(hits[0], grant_status)
    except Exception as exc:
        with contextlib.suppress(OSError, ValueError):
            log_event("PreToolUse:state_error", sid, f"工具门禁状态未更新（{exc}）", logs_dir, client=client)
        return respond("deny", "【user-guard】无法核实工具门禁会话状态，请重试该工具。")


def handle_claude_pre_tool_use(payload: Dict[str, Any], state_dir: Optional[Path] = None,
                               logs_dir: Optional[Path] = None, *, before_grant_commit=None) -> Dict[str, Any]:
    """适配 Claude 与 Codex 的 PreToolUse 请求。"""
    client = str(payload.get("_client") or "claude")
    home_name, env_key = (".codex", "CODEX_HOME") if client == "codex" else (".claude", "CLAUDE_CONFIG_DIR")
    home = Path(os.environ.get(env_key) or Path.home() / home_name).expanduser()
    state_dir = Path(state_dir).expanduser() if state_dir is not None else home / "hooks" / "state"
    logs_dir = Path(logs_dir).expanduser() if logs_dir is not None else home / "hooks" / "logs"
    tool_name = _native_tool_name(str(payload.get("tool_name") or "").strip())
    raw_input = payload.get("tool_input")
    args = raw_input if isinstance(raw_input, dict) else {}
    boundary_payload = {
        "_client": client,
        "cwd": payload.get("cwd"),
        "workspacePaths": payload.get("workspacePaths"),
        "transcriptPath": payload.get("transcript_path"),
        "toolCall": {"name": "run_command", "args": {"Cwd": args.get("workdir") or args.get("Cwd") or args.get("cwd")}},
    }
    return _pre_tool_use(
        payload, boundary_payload, client, tool_name, tool_name, raw_input, state_dir, logs_dir,
        before_grant_commit=before_grant_commit,
    )


def main() -> None:
    argv = sys.argv[1:]
    is_help = False
    for tok in argv:
        if tok == "--":
            break
        if tok in ("-h", "--help"):
            is_help = True
            break
    if is_help:
        with install_hook_self_guard(HOOKS_DIR) as guard:
            _main_inner(guard)
        return
    cli_client, _cli_event, cli_state_dir = _peek_hook_cli_flags(argv)
    tentative_client = user_words.detect_hook_client(cli_client, __file__, cli_state_dir)
    with install_hook_self_guard(
        HOOKS_DIR,
        event_name="PreToolUse",
        timeout_stdout_bytes=_timeout_fallback_stdout(tentative_client, "PreToolUse"),
    ) as guard:
        _main_inner(guard)


def _main_inner(self_guard: Any = None) -> None:
    parser = argparse.ArgumentParser(description="项目目录边界与防空转门禁")
    parser.add_argument("--client", choices=("auto", "antigravity", "claude", "codex"), default="auto")
    parser.add_argument("--state-dir", default="")
    parser.add_argument("--log-dir", default="")
    args, _ = parser.parse_known_args()
    client = user_words.detect_hook_client(args.client, __file__, args.state_dir)
    try:
        payload = read_tool_hook_payload()
    except (OSError, ValueError) as e:
        sys.stderr.write(f"{client.title()} PreToolUse JSON parse error: {e}\n")
        response = pre_tool_failure(client, "【user-guard】工具请求载荷无效或超限。")
    else:
        client = user_words.detect_hook_client(args.client, __file__, args.state_dir, payload)
        try:
            response = (handle_claude_pre_tool_use({**payload, "_client": client}, Path(args.state_dir) if args.state_dir else None,
                                                  Path(args.log_dir) if args.log_dir else None)
                        if client in ("claude", "codex") else handle_pre_tool_use(payload))
        except Exception as e:
            sys.stderr.write(f"{client.title()} PreToolUse: {e}\n{traceback.format_exc()}\n")
            response = pre_tool_failure(client, "【user-guard】无法完成工具门禁核验，请重试该工具。")

    if self_guard is not None and hasattr(self_guard, "disarm"):
        if not self_guard.disarm():
            return
    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()

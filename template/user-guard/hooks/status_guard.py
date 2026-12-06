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
from dataclasses import dataclass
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

_STATUS_BUILTINS: Dict[str, Any] = {
    "LARGE_FILE_THRESHOLD": LARGE_FILE_THRESHOLD,
    "CHUNK_SAMPLE_BYTES": CHUNK_SAMPLE_BYTES,
    "MAX_WORKFLOW_SCRIPT_BYTES": MAX_WORKFLOW_SCRIPT_BYTES,
    "TASK_NO_LOG_COOLDOWN_SEC": TASK_NO_LOG_COOLDOWN_SEC,
    "MAX_WRAPPER_DEPTH": MAX_WRAPPER_DEPTH,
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
            persisted = records.get(obs_key)
            if isinstance(persisted, dict) and persisted.get("snapshot") == snap:
                persisted["queryCount"] = int(persisted.get("queryCount", 1)) + 1
                persisted["lastBlockedAt"] = get_current_iso_time()
                _save_guard_state(state_file, state, sid)
            subcmd = query["subcmd"]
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
    """解析真实物理位置；相对路径与基准目录必须使用同一种宿主路径格式。"""
    expanded = _host_path_string(raw_str, base_dir=base_dir, from_shell=from_shell, msys_shell=msys_shell)
    if expanded is None:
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

    def __iter__(self):
        return iter(self.allowed)

    def __len__(self) -> int:
        return len(self.allowed)

    def __contains__(self, item: object) -> bool:
        return item in self.allowed

    def __bool__(self) -> bool:
        return bool(self.allowed)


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

    if not raw_projects:
        return [], _BoundaryRoots([], set()), [], "", cwd_raw or None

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
    return bool(key and policy_dir and (_is_under_norm_key(key, policy_dir) or _is_under_norm_key(policy_dir, key)))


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


# 使用对象身份标记未知值，脚本中的同名字符串不能伪造安全状态。
_AST_DYNAMIC = object()
_AST_CWD = object()
_AST_DEFINITION = object()
_AST_BUDGET = object()
_AST_MAX_CANDIDATES = 64
_AST_OS_EXEC_SPAWN = {
    "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
    "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
    "posix_spawn", "posix_spawnp",
}
_AST_MODULE_CALLS = {
    "os": {"chdir", "getcwd", "open", "O_RDONLY", "remove", "unlink", "rmdir", "removedirs", "mkdir", "makedirs", "rename",
           "replace", "renames", "truncate", "symlink", "link", "chmod", "lchmod", "chown", "lchown", "utime",
           "system", "popen", *_AST_OS_EXEC_SPAWN},
    "sys": {"executable"},
    "shutil": {"rmtree", "move", "copy", "copy2", "copyfile", "copytree", "make_archive", "unpack_archive"},
    "tempfile": {"gettempdir", "mkdtemp", "TemporaryDirectory", "mkstemp", "NamedTemporaryFile"},
    "subprocess": {"run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput"},
    "numpy": {"save", "savez", "savez_compressed", "savetxt"},
    "builtins": {"open"},
    "io": {"open", "FileIO"},
    "gzip": {"open"},
    "bz2": {"open"},
    "lzma": {"open"},
    "codecs": {"open"},
    "tarfile": {"open", "TarFile"},
    "zipfile": {"ZipFile"},
    "sqlite3": {"connect"},
    "dbm": {"open"},
    "shelve": {"open"},
    "logging": {"FileHandler"},
    "importlib": {"import_module"},
}
_AST_READONLY_OPEN_RECEIVERS = frozenset({"Image", "webbrowser", "opener", "urlopener", "director"})
_AST_TEMP_DIR_INDEX = {"mkdtemp": 2, "TemporaryDirectory": 2, "mkstemp": 2, "NamedTemporaryFile": 6}
_AST_WRITE_CALL_ARGS = {
    **{"os." + name: ((0, ("path",)),) for name in
       ("remove", "unlink", "rmdir", "removedirs", "mkdir", "makedirs", "truncate",
        "chmod", "lchmod", "chown", "lchown", "utime")},
    **{"os." + name: ((0, ("src",)), (1, ("dst",))) for name in ("rename", "replace", "renames")},
    **{"os." + name: ((1, ("dst",)),) for name in ("symlink", "link")},
    "shutil.rmtree": ((0, ("path",)),),
    "shutil.move": ((0, ("src",)), (1, ("dst",))),
    **{"shutil." + name: ((1, ("dst",)),) for name in ("copy", "copy2", "copyfile", "copytree")},
    "shutil.make_archive": ((0, ("base_name",)),),
    "shutil.unpack_archive": ((1, ("extract_dir",)),),
    "logging.FileHandler": ((0, ("filename",)),),
}
_AST_CHECKED_ATTRS = frozenset(
    {
        "open", "write_text", "write_bytes", "unlink", "rmdir", "mkdir", "touch",
        "symlink_to", "hardlink_to", "chmod", "lchmod", "rename", "replace",
        "extractall", "extract", "savefig", "to_csv", "to_parquet", "to_excel",
        "to_feather", "to_pickle",
        "update", "setdefault", "pop", "popitem", "clear",
    }
    | {name for names in _AST_MODULE_CALLS.values() for name in names}
)
_AST_UNSAFE_BUILTIN_CALLS = frozenset({"open", "exec", "eval", "getattr", "__import__"})


class _AstModule:
    def __init__(self, name):
        self.name = name


class _AstCallable:
    def __init__(self, qualname):
        self.qualname = qualname


class _AstClass:
    def __init__(self, methods):
        self.methods = methods


class _AstBoundMethod:
    def __init__(self, func, self_val):
        self.func = func
        self.self_val = self_val


class _AstDict:
    def __init__(self, fields=None, uncertain=False):
        self.fields = fields or {}
        self.uncertain = uncertain


class _AstTempPath(str):
    """仅由已识别的 tempfile 工厂产生，普通字符串无法伪造此类型。"""


class _AstSafeSegment(str):
    """不含路径分隔符、盘符或 '..' 的受控单段名称（如 range 整数或 Path.name）。"""


class _AstSubtree(str):
    """受控目录树内的枚举子项（如 Path(base).glob / rglob / iterdir）。"""


def _is_safe_segment_literal(text: str) -> bool:
    return bool(text) and text not in (".", "..") and not any(c in text for c in ("/", "\\", ":", "\x00", "$", "%")) and ".." not in text


def _is_safe_rel_glob(pat: str) -> bool:
    if not pat or pat.startswith(("/", "\\", "~")) or ":" in pat or "\x00" in pat or "$" in pat or "%" in pat:
        return False
    return all(seg != ".." for seg in pat.replace("\\", "/").split("/"))


_AST_MAX_DICT_KEYS = 64
_AST_MAX_MERGE_DEPTH = 6
_AST_MAX_COPY_DEPTH = 16
_AST_MAX_TUPLE_DEPTH = 8
_AST_MAX_TUPLE_NODES = 1024
_AST_MAX_STR_LEN = 4096
_AST_MAX_VISITED_NODES = 16000
_AST_MAX_SCAN_SEC = 2.5
_AST_MAX_COPY_DICTS = 2048
_AST_MAX_COPY_ENTRIES = 32768
_AST_MAX_MERGE_STEPS = 8192
_AST_MAX_PRODUCT_STEPS = 256


class _AstBudgetExceeded(RuntimeError):
    pass


_AstScanBudgetExceeded = _AstBudgetExceeded


class _AstBudget:
    """AST 静态求值与分支拷贝/合并统一分配预算，防止深嵌套 _AstDict、字符串翻倍或笛卡尔积触发 MemoryError。"""

    __slots__ = ("visited_nodes", "deadline", "copied_dicts", "copied_entries", "merge_steps", "product_steps")

    def __init__(self, max_scan_sec: Optional[float] = None) -> None:
        sec = _AST_MAX_SCAN_SEC if max_scan_sec is None else max_scan_sec
        self.visited_nodes = 0
        self.deadline = time.monotonic() + sec
        self.copied_dicts = 0
        self.copied_entries = 0
        self.merge_steps = 0
        self.product_steps = 0

    def check_deadline(self) -> None:
        if time.monotonic() > self.deadline:
            raise _AstBudgetExceeded("AST wall-clock budget exceeded")

    def step_node(self) -> None:
        self.visited_nodes += 1
        if self.visited_nodes > _AST_MAX_VISITED_NODES or (
            (self.visited_nodes & 0xFF) == 0 and time.monotonic() > self.deadline
        ):
            raise _AstBudgetExceeded("AST visited nodes or wall-clock budget exceeded")

    def charge_copy_dict(self) -> None:
        self.copied_dicts += 1
        if self.copied_dicts > _AST_MAX_COPY_DICTS:
            raise _AstBudgetExceeded("AST copied dict budget exceeded")
        if (self.copied_dicts & 0x3F) == 0:
            self.check_deadline()

    def charge_copy_entries(self, count: int = 1) -> None:
        self.copied_entries += count
        if self.copied_entries > _AST_MAX_COPY_ENTRIES:
            raise _AstBudgetExceeded("AST copied binding entries budget exceeded")
        if (self.copied_entries & 0xFF) == 0:
            self.check_deadline()

    def charge_merge_step(self, count: int = 1) -> None:
        self.merge_steps += count
        if self.merge_steps > _AST_MAX_MERGE_STEPS:
            raise _AstBudgetExceeded("AST merge step budget exceeded")
        if (self.merge_steps & 0x3F) == 0:
            self.check_deadline()

    def charge_product_step(self, count: int = 1) -> None:
        self.product_steps += count
        if self.product_steps > _AST_MAX_COPY_ENTRIES:
            raise _AstBudgetExceeded("AST product step budget exceeded")
        if (self.product_steps & 0x3F) == 0:
            self.check_deadline()


def _ast_tuple_depth(
    value: Any,
    limit: int = _AST_MAX_TUPLE_DEPTH,
    budget: Optional[_AstBudget] = None,
    _memo: Optional[Dict[int, int]] = None,
) -> int:
    """按对象 id 记忆化计算 tuple 嵌套深度，配合 deadline 与步数预算阻断指数 DAG 遍历。"""
    if not isinstance(value, tuple):
        return 0
    if limit <= 0:
        return 1
    memo = _memo if _memo is not None else {}
    steps = 0

    def _depth(obj: tuple) -> int:
        nonlocal steps
        oid = id(obj)
        cached = memo.get(oid)
        if cached is not None:
            return cached
        steps += 1
        if (steps & 0x3F) == 0 and budget is not None:
            budget.check_deadline()
        if steps > _AST_MAX_COPY_ENTRIES:
            raise _AstBudgetExceeded("AST tuple depth inspection budget exceeded")
        best = 0
        for item in obj:
            if isinstance(item, tuple):
                d = _depth(item)
                if d > best:
                    best = d
                    if best >= limit:
                        res = limit + 1
                        memo[oid] = res
                        return res
        res = best + 1
        memo[oid] = res
        return res

    return _depth(value)


def _ast_tuple_unfolded_nodes(
    value: Any,
    max_nodes: int = _AST_MAX_TUPLE_NODES,
    budget: Optional[_AstBudget] = None,
    _memo: Optional[Dict[int, int]] = None,
) -> int:
    """按对象 id 记忆化计算 tuple DAG 展开节点数（封顶 max_nodes+1），防止 CPython 未记忆化 tuplehash 卡死。"""
    if not isinstance(value, tuple):
        return 1
    memo = _memo if _memo is not None else {}
    steps = 0

    def _count(obj: tuple) -> int:
        nonlocal steps
        oid = id(obj)
        cached = memo.get(oid)
        if cached is not None:
            return cached
        steps += 1
        if (steps & 0x3F) == 0 and budget is not None:
            budget.check_deadline()
        if steps > _AST_MAX_COPY_ENTRIES:
            raise _AstBudgetExceeded("AST tuple node count budget exceeded")
        total = 1
        for item in obj:
            total += _count(item) if isinstance(item, tuple) else 1
            if total > max_nodes:
                res = max_nodes + 1
                memo[oid] = res
                return res
        memo[oid] = total
        return total

    return _count(value)


def _copy_ast_bindings(bindings, budget: Optional[_AstBudget] = None):
    memo: Dict[int, Any] = {}
    local_dicts = 0
    local_entries = 0

    def copy_value(value, depth: int = 0):
        nonlocal local_dicts, local_entries
        if isinstance(value, _AstDict):
            if depth > _AST_MAX_COPY_DEPTH:
                raise _AstBudgetExceeded("AST dict nesting depth exceeded during copy")
            vid = id(value)
            cached = memo.get(vid)
            if cached is not None:
                return cached
            local_dicts += 1
            if local_dicts > _AST_MAX_COPY_DICTS:
                raise _AstBudgetExceeded("AST dict copy count exceeded")
            if budget is not None:
                budget.charge_copy_dict()
            if value.uncertain:
                cloned = _AstDict(uncertain=True)
                memo[vid] = cloned
                return cloned
            if len(value.fields) > _AST_MAX_DICT_KEYS:
                raise _AstBudgetExceeded("AST dict key count exceeded during copy")
            cloned = _AstDict(uncertain=False)
            memo[vid] = cloned
            copied_fields = {}
            for key, values in value.fields.items():
                vals = _ast_values(values)
                local_entries += 1 + len(vals)
                if local_entries > _AST_MAX_COPY_ENTRIES:
                    raise _AstBudgetExceeded("AST binding copy entries exceeded")
                if budget is not None:
                    budget.charge_copy_entries(1 + len(vals))
                if len(vals) > _AST_MAX_CANDIDATES:
                    copied_fields[key] = frozenset((_AST_DYNAMIC,))
                else:
                    copied_fields[key] = frozenset(copy_value(v, depth + 1) for v in vals)
            cloned.fields = copied_fields
            return cloned
        if isinstance(value, tuple):
            if depth > _AST_MAX_COPY_DEPTH:
                raise _AstBudgetExceeded("AST tuple nesting depth exceeded during copy")
            vid = id(value)
            cached = memo.get(vid)
            if cached is not None:
                return cached
            local_entries += 1 + len(value)
            if local_entries > _AST_MAX_COPY_ENTRIES:
                raise _AstBudgetExceeded("AST tuple copy entries exceeded")
            if budget is not None:
                budget.charge_copy_entries(1 + len(value))
            cloned_tuple = tuple(copy_value(item, depth + 1) for item in value)
            memo[vid] = cloned_tuple
            return cloned_tuple
        if isinstance(value, frozenset):
            if depth > _AST_MAX_COPY_DEPTH:
                raise _AstBudgetExceeded("AST frozenset nesting depth exceeded during copy")
            vid = id(value)
            cached = memo.get(vid)
            if cached is not None:
                return cached
            local_entries += 1 + len(value)
            if local_entries > _AST_MAX_COPY_ENTRIES:
                raise _AstBudgetExceeded("AST frozenset copy entries exceeded")
            if budget is not None:
                budget.charge_copy_entries(1 + len(value))
            cloned_fs = frozenset(copy_value(item, depth + 1) for item in value)
            memo[vid] = cloned_fs
            return cloned_fs
        return value

    copied_bindings = {}
    for key, values in bindings.items():
        if key is _AST_BUDGET:
            copied_bindings[_AST_BUDGET] = values
            continue
        vals = _ast_values(values)
        local_entries += 1 + len(vals)
        if local_entries > _AST_MAX_COPY_ENTRIES:
            raise _AstBudgetExceeded("AST top-level binding copy entries exceeded")
        if budget is not None:
            budget.charge_copy_entries(1 + len(vals))
        if len(vals) > _AST_MAX_CANDIDATES:
            copied_bindings[key] = frozenset((_AST_DYNAMIC,))
        else:
            copied_bindings[key] = frozenset(copy_value(value, 0) for value in vals)
    return copied_bindings


def _ast_resolve_cwd(value, base):
    normalized = _normalize_cross_env_lexical(value, base)
    resolved = _resolve_nearest_existing(normalized, None)
    return str(resolved) if resolved is not None else normalized


def _ast_values(value):
    return value if isinstance(value, frozenset) else frozenset((value,))


def _ast_product(parts, combine, budget: Optional[_AstBudget] = None, max_str_len: int = _AST_MAX_STR_LEN):
    if not parts or any(_AST_DYNAMIC in part for part in parts):
        return frozenset((_AST_DYNAMIC,))
    if any(len(part) == 0 for part in parts):
        return frozenset()
    est = 1
    for part in parts:
        est *= len(part)
        if est > _AST_MAX_PRODUCT_STEPS:
            if budget is not None:
                budget.charge_product_step(_AST_MAX_PRODUCT_STEPS)
            return frozenset((_AST_DYNAMIC,))
    result = set()
    steps = 0
    for values in itertools.product(*parts):
        steps += 1
        if budget is not None:
            budget.charge_product_step(1)
        if steps > _AST_MAX_PRODUCT_STEPS:
            return frozenset((_AST_DYNAMIC,))
        if not all(isinstance(value, str) for value in values):
            return frozenset((_AST_DYNAMIC,))
        if sum(len(value) for value in values) > max_str_len:
            return frozenset((_AST_DYNAMIC,))
        combined = combine(values)
        if not isinstance(combined, str) or len(combined) > max_str_len:
            return frozenset((_AST_DYNAMIC,))
        if any(isinstance(value, _AstTempPath) for value in values):
            root = _normalize_cross_env_lexical(tempfile.gettempdir())
            if _is_under_norm_key(_normalize_cross_env_lexical(combined), root):
                combined = _AstTempPath(combined)
        result.add(combined)
        if len(result) >= _AST_MAX_CANDIDATES:
            return frozenset((_AST_DYNAMIC,))
    return frozenset(result)


def _ast_call_qualnames(fn, bindings):
    names = {value.qualname for value in _eval_ast_path_candidates(fn, bindings) if isinstance(value, _AstCallable)}
    # 保留原有对直接模块调用的识别；显式绑定后只按该绑定判断。
    if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id not in bindings:
        module = "numpy" if fn.value.id == "np" else fn.value.id
        if module in _AST_MODULE_CALLS:
            names.add(module + "." + fn.attr)
    return names


def _ast_call_arg_candidates(node, index, keywords, bindings, default=_AST_DYNAMIC, allow_bound_kw_unpack=False):
    """合并位置与关键字实参；默认对解包保守补入动态候选，仅对不含 dir_fd/opener 的受控 API 在实参已明确绑定时放行 **kwargs。"""
    values = set()
    has_prior_star = any(isinstance(arg, ast.Starred) for arg in node.args[:index + 1])
    pos_bound = len(node.args) > index and not has_prior_star
    if pos_bound:
        values.update(_eval_ast_path_candidates(node.args[index], bindings))
    kw_bound = False
    for kw in node.keywords:
        if kw.arg in keywords:
            values.update(_eval_ast_path_candidates(kw.value, bindings))
            if kw.arg == keywords[0]:
                kw_bound = True
    if not values:
        values.update(_ast_values(default))
    has_kw_unpack = any(kw.arg is None for kw in node.keywords)
    if has_prior_star or (has_kw_unpack and not (allow_bound_kw_unpack and (pos_bound or kw_bound))):
        values.add(_AST_DYNAMIC)
    return frozenset(values)


def _ast_has_unpacking(node):
    return any(isinstance(arg, ast.Starred) for arg in node.args) or any(kw.arg is None for kw in node.keywords)


def _ast_temp_path_candidates(node, name, bindings):
    if _ast_has_unpacking(node):
        return frozenset((_AST_DYNAMIC,))
    if name == "gettempdir":
        return frozenset((_AST_DYNAMIC,)) if node.args or node.keywords else frozenset((_AstTempPath(tempfile.gettempdir()),))
    parents = _ast_call_arg_candidates(node, _AST_TEMP_DIR_INDEX[name], ("dir",), bindings, None)
    return frozenset(_AstTempPath(tempfile.gettempdir()) if parent is None else parent for parent in parents)


def _ast_lexical_parent(raw: str) -> Optional[str]:
    """对不含 '..' 且非当前/宿主根占位的静态路径求词法父目录；其余情况返回 None 交由动态守卫拦截。"""
    if not raw or any(ch in raw for ch in ("\x00", "$", "%")):
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned in (".", "..", "~") or cleaned.rstrip("/\\") == "~":
        return None
    segs = [s for s in cleaned.replace("\\", "/").split("/") if s]
    if not segs or all(s == "." for s in segs) or any(s == ".." for s in segs):
        return None
    if re.match(r"^[A-Za-z]:", cleaned) or cleaned.startswith("\\\\") or "\\" in cleaned:
        parent = str(PureWindowsPath(cleaned).parent)
    else:
        parent = str(PurePosixPath(cleaned).parent)
    if parent == cleaned and cleaned not in ("/", "\\") and not re.match(r"^[A-Za-z]:[/\\]?$", cleaned):
        return None
    return parent


def _ast_path_name_or_stem(raw: str, attr: str) -> Any:
    """精确求值 Path.name / Path.stem：保留 '..' 防止 Path('..').name 被替换为安全占位符导致 R4 越界绕过。"""
    if isinstance(raw, _AstSafeSegment):
        return _AstSafeSegment("__ast_safe_seg__")
    if isinstance(raw, _AstSubtree):
        base_norm = str(raw).strip().replace("\\", "/").rstrip("/")
        if not base_norm or base_norm in (".", "..") or base_norm.endswith("/.."):
            return _AST_DYNAMIC
        return _AstSafeSegment("__ast_safe_seg__")
    if not raw or any(ch in raw for ch in ("\x00", "$", "%")):
        return _AST_DYNAMIC
    if re.match(r"^[A-Za-z]:", raw) or raw.startswith("\\\\") or "\\" in raw:
        pp = PureWindowsPath(raw)
    else:
        pp = PurePosixPath(raw)
    val = pp.name if attr == "name" else pp.stem
    if val == "..":
        return ".."
    if not val or val == "." or val.strip() == ".." or any(ch in val for ch in ("/", "\\", ":", "\x00", "$", "%")):
        return _AST_DYNAMIC
    return val


def _eval_ast_path_candidates(node, bindings, budget: Optional[_AstBudget] = None):
    """保留全部候选绑定；表达式存在但无法求值时显式返回未知值。"""
    dynamic = frozenset((_AST_DYNAMIC,))
    if budget is None and isinstance(bindings, dict):
        maybe_budget = bindings.get(_AST_BUDGET)
        if isinstance(maybe_budget, _AstBudget):
            budget = maybe_budget
    if budget is not None:
        budget.step_node()
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, type(None))):
        return frozenset((node.value,))
    if isinstance(node, ast.Lambda):
        return frozenset((node,))
    if isinstance(node, ast.Name):
        return _ast_values(bindings.get(node.id, _AST_DYNAMIC))
    if isinstance(node, ast.Attribute):
        if node.attr == "executable":
            if isinstance(node.value, ast.Name) and node.value.id == "sys" and "sys" not in bindings:
                return frozenset((sys.executable,))
            owners = _eval_ast_path_candidates(node.value, bindings, budget=budget)
            if any(isinstance(owner, _AstModule) and owner.name == "sys" for owner in owners):
                return frozenset((sys.executable,))
        if node.attr == "O_RDONLY":
            if isinstance(node.value, ast.Name) and node.value.id == "os" and "os" not in bindings:
                return frozenset((0,))
            owners = _eval_ast_path_candidates(node.value, bindings, budget=budget)
            if any(isinstance(owner, _AstModule) and owner.name == "os" for owner in owners):
                return frozenset((0,))
        owners = _eval_ast_path_candidates(node.value, bindings, budget=budget)
        if node.attr in ("name", "stem") and owners and all(isinstance(o, str) for o in owners):
            return frozenset(_ast_path_name_or_stem(o, node.attr) for o in owners)
        if node.attr == "parent" and owners and all(
            isinstance(o, str) and not isinstance(o, (_AstSubtree, _AstSafeSegment)) for o in owners
        ):
            parents = set()
            for o in owners:
                parent_str = _ast_lexical_parent(o)
                if parent_str is None:
                    parents.add(_AST_DYNAMIC)
                elif isinstance(o, _AstTempPath):
                    root = _normalize_cross_env_lexical(tempfile.gettempdir())
                    if _is_under_norm_key(_normalize_cross_env_lexical(parent_str), root):
                        parents.add(_AstTempPath(parent_str))
                    else:
                        parents.add(parent_str)
                else:
                    parents.add(parent_str)
            return frozenset(parents) or dynamic
        attr_vals = set()
        for owner in owners:
            if isinstance(owner, _AstModule):
                attr_vals.add(_AstCallable(owner.name + "." + node.attr))
            elif isinstance(owner, _AstClass) and node.attr in owner.methods:
                for fn_cand in owner.methods[node.attr]:
                    attr_vals.add(_AstBoundMethod(fn_cand, owner))
        return frozenset(attr_vals) or dynamic
    if isinstance(node, (ast.List, ast.Tuple)):
        if len(node.elts) > _AST_MAX_TUPLE_NODES:
            return dynamic
        parts = [_eval_ast_path_candidates(elt, bindings, budget=budget) for elt in node.elts]
        if any(_AST_DYNAMIC in part for part in parts):
            return dynamic
        if any(len(part) == 0 for part in parts):
            return frozenset()
        est = 1
        for part in parts:
            est *= len(part)
            if est >= _AST_MAX_CANDIDATES or est > _AST_MAX_PRODUCT_STEPS:
                if budget is not None:
                    budget.charge_product_step(min(est, _AST_MAX_PRODUCT_STEPS))
                return dynamic
        values = set()
        steps = 0
        for items in itertools.product(*parts):
            steps += 1
            if budget is not None:
                budget.charge_product_step(1)
            if (
                steps > _AST_MAX_PRODUCT_STEPS
                or _ast_tuple_depth(items, budget=budget) > _AST_MAX_TUPLE_DEPTH
                or _ast_tuple_unfolded_nodes(items, budget=budget) > _AST_MAX_TUPLE_NODES
            ):
                return dynamic
            values.add(items)
            if len(values) >= _AST_MAX_CANDIDATES:
                return dynamic
        return frozenset(values)
    if isinstance(node, ast.NamedExpr):
        return _eval_ast_path_candidates(node.value, bindings, budget=budget)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for part in node.values:
            if isinstance(part, ast.FormattedValue):
                if part.conversion not in (-1, 115):
                    parts.append(dynamic)
                    continue
                fmt_spec: Optional[str] = ""
                if part.format_spec is not None:
                    if isinstance(part.format_spec, ast.JoinedStr) and all(
                        isinstance(seg, ast.Constant) and isinstance(seg.value, str) for seg in part.format_spec.values
                    ):
                        fmt_spec = "".join(seg.value for seg in part.format_spec.values)
                    else:
                        fmt_spec = None
                if fmt_spec is None or len(fmt_spec) > 32 or any(
                    int(m.group(0)) > _AST_MAX_STR_LEN for m in re.finditer(r"\d+", fmt_spec)
                ):
                    parts.append(dynamic)
                    continue
                formatted = set()
                for cand_val in _eval_ast_path_candidates(part.value, bindings, budget=budget):
                    if isinstance(cand_val, _AstSafeSegment) and _is_safe_segment_literal(fmt_spec or "s"):
                        formatted.add(_AstSafeSegment("__ast_safe_seg__"))
                    elif isinstance(cand_val, (str, int)) and not isinstance(cand_val, bool):
                        try:
                            out_val = format(cand_val, fmt_spec) if fmt_spec else str(cand_val)
                            if len(out_val) > _AST_MAX_STR_LEN:
                                formatted.add(_AST_DYNAMIC)
                            else:
                                formatted.add(out_val)
                        except (ValueError, TypeError):
                            formatted.add(_AST_DYNAMIC)
                    else:
                        formatted.add(_AST_DYNAMIC)
                parts.append(frozenset(formatted) or dynamic)
            else:
                parts.append(_eval_ast_path_candidates(part, bindings, budget=budget))
        joined = _ast_product(parts, lambda values: "".join(values), budget=budget)
        if any(isinstance(p_item, _AstSafeSegment) for part in parts for p_item in part):
            upgraded = set()
            for jv in joined:
                if isinstance(jv, str) and _is_safe_segment_literal(jv):
                    upgraded.add(_AstSafeSegment(jv))
                else:
                    upgraded.add(jv)
            return frozenset(upgraded)
        return joined
    if isinstance(node, ast.IfExp):
        return _merge_ast_value_sets(
            (
                _eval_ast_path_candidates(node.body, bindings, budget=budget),
                _eval_ast_path_candidates(node.orelse, bindings, budget=budget),
            ),
            depth=0,
            budget=budget,
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
        left, right = (_eval_ast_path_candidates(expr, bindings, budget=budget) for expr in (node.left, node.right))
        if isinstance(node.op, ast.Add):
            return _ast_product([left, right], lambda values: "".join(values), budget=budget)
        # 绝对右操作数覆盖左操作数；未知值始终传播。
        return _ast_product([left, right], lambda values: _join_ast_path_parts(list(values)), budget=budget)
    if isinstance(node, ast.Dict):
        states = [_AstDict()]
        for key, value in zip(node.keys, node.values):
            values = _eval_ast_path_candidates(value, bindings, budget=budget)
            if key is None:
                prod_size = len(states) * len(values)
                if prod_size > _AST_MAX_CANDIDATES:
                    if budget is not None:
                        budget.charge_product_step(min(prod_size, _AST_MAX_PRODUCT_STEPS))
                    return dynamic
                expanded = []
                for state in states:
                    for other in values:
                        if budget is not None:
                            budget.charge_product_step(1)
                        if isinstance(other, _AstDict):
                            if state.uncertain or other.uncertain:
                                expanded.append(_AstDict(uncertain=True))
                            else:
                                merged_f = {**state.fields, **other.fields}
                                if len(merged_f) > _AST_MAX_DICT_KEYS:
                                    expanded.append(_AstDict(uncertain=True))
                                else:
                                    expanded.append(_AstDict(merged_f, False))
                        else:
                            expanded.append(_AstDict(uncertain=True))
                        if len(expanded) > _AST_MAX_CANDIDATES:
                            return dynamic
                states = expanded
            elif isinstance(key, ast.Constant) and isinstance(key.value, str):
                for state in states:
                    if state.uncertain or (key.value not in state.fields and len(state.fields) >= _AST_MAX_DICT_KEYS):
                        state.uncertain = True
                        state.fields.clear()
                    else:
                        state.fields[key.value] = values  # Python 重复键由后值覆盖。
            else:
                for state in states:
                    state.uncertain = True
                    state.fields.clear()
            if len(states) > _AST_MAX_CANDIDATES:
                return dynamic
        return frozenset(states)
    if isinstance(node, ast.Subscript):
        keys = _eval_ast_path_candidates(node.slice, bindings, budget=budget)
        result = set()
        steps = 0
        for value in _eval_ast_path_candidates(node.value, bindings, budget=budget):
            for key in keys:
                steps += 1
                if budget is not None:
                    budget.charge_product_step(1)
                if steps > _AST_MAX_PRODUCT_STEPS:
                    return dynamic
                if isinstance(value, _AstDict) and not value.uncertain:
                    result.update(value.fields.get(key, dynamic))
                elif isinstance(value, tuple):
                    if isinstance(key, int) and not isinstance(key, bool):
                        result.add(value[key] if -len(value) <= key < len(value) else _AST_DYNAMIC)
                    else:
                        result.update(value or dynamic)
                else:
                    result.update(dynamic)
                if len(result) > _AST_MAX_CANDIDATES:
                    return dynamic
        return frozenset(result) or dynamic
    if isinstance(node, ast.Call):
        fn_cands = _eval_ast_path_candidates(node.func, bindings, budget=budget)
        cls_cands = frozenset(c for c in fn_cands if isinstance(c, _AstClass))
        if cls_cands:
            return cls_cands
        qualnames = _ast_call_qualnames(node.func, bindings)
        if (isinstance(node.func, ast.Name) and node.func.id == "__import__" and "__import__" not in bindings) or (
            "importlib.import_module" in qualnames
        ):
            mod_cands = _ast_call_arg_candidates(node, 0, ("name",), bindings)
            mods = set()
            for mc in mod_cands:
                if isinstance(mc, str):
                    top_mod = mc.split(".", 1)[0]
                    mods.add(_AstModule(top_mod) if top_mod in _AST_MODULE_CALLS else _AST_DYNAMIC)
                else:
                    mods.add(_AST_DYNAMIC)
            return frozenset(mods) or dynamic
        if isinstance(node.func, ast.Name) and node.func.id == "getattr" and "getattr" not in bindings and len(node.args) >= 2:
            owners = _eval_ast_path_candidates(node.args[0], bindings, budget=budget)
            attrs = _eval_ast_path_candidates(node.args[1], bindings, budget=budget)
            resolved_attrs = set()
            g_steps = 0
            for owner in owners:
                for attr in attrs:
                    g_steps += 1
                    if budget is not None:
                        budget.charge_product_step(1)
                    if g_steps > _AST_MAX_PRODUCT_STEPS or len(resolved_attrs) > _AST_MAX_CANDIDATES:
                        return dynamic
                    if isinstance(owner, _AstModule) and isinstance(attr, str):
                        if owner.name == "sys" and attr == "executable":
                            resolved_attrs.add(sys.executable)
                        else:
                            resolved_attrs.add(_AstCallable(owner.name + "." + attr))
                    elif isinstance(owner, _AstClass) and isinstance(attr, str) and attr in owner.methods:
                        for fn_cand in owner.methods[attr]:
                            resolved_attrs.add(_AstBoundMethod(fn_cand, owner))
                    else:
                        resolved_attrs.add(_AST_DYNAMIC)
            return frozenset(resolved_attrs) or dynamic
        temp_names = qualnames & {"tempfile." + name for name in _AST_MODULE_CALLS["tempfile"]}
        if temp_names:
            return frozenset().union(*(_ast_temp_path_candidates(node, name.split(".")[1], bindings) for name in temp_names))
        if "os.getcwd" in qualnames and not node.args and not node.keywords:
            return frozenset((c or ".") if isinstance(c, str) else _AST_DYNAMIC for c in _ast_values(bindings.get(_AST_CWD, ".")))
        name = node.func.id if isinstance(node.func, ast.Name) else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
        if name == "home" and isinstance(node.func, ast.Attribute) and not node.args and not node.keywords:
            return frozenset(("~",))
        if name == "cwd" and isinstance(node.func, ast.Attribute) and not node.args and not node.keywords:
            return frozenset((c or ".") if isinstance(c, str) else _AST_DYNAMIC for c in _ast_values(bindings.get(_AST_CWD, ".")))
        if name in ("iterdir", "glob", "rglob") and isinstance(node.func, ast.Attribute) and not _ast_has_unpacking(node) and not node.keywords:
            bases = _eval_ast_path_candidates(node.func.value, bindings, budget=budget)
            if name == "iterdir" and not node.args:
                return frozenset(_AstSubtree(b) if isinstance(b, str) and not isinstance(b, _AstSafeSegment) else _AST_DYNAMIC for b in bases)
            if name in ("glob", "rglob") and len(node.args) == 1:
                pats = _eval_ast_path_candidates(node.args[0], bindings, budget=budget)
                if pats and all(isinstance(pt, str) and _is_safe_rel_glob(pt) for pt in pats):
                    return frozenset(_AstSubtree(b) if isinstance(b, str) and not isinstance(b, _AstSafeSegment) else _AST_DYNAMIC for b in bases)
        if name == "join" and isinstance(node.func, ast.Attribute):
            seps = _eval_ast_path_candidates(node.func.value, bindings, budget=budget)
            if seps and all(type(s) is str for s in seps):
                if len(node.args) != 1 or node.keywords or _ast_has_unpacking(node):
                    return dynamic
                seqs = _eval_ast_path_candidates(node.args[0], bindings, budget=budget)
                if seqs and all(isinstance(seq, tuple) and all(type(item) is str for item in seq) for seq in seqs):
                    joined_vals = set()
                    j_steps = 0
                    for sep in seps:
                        for seq in seqs:
                            j_steps += 1
                            if budget is not None:
                                budget.charge_product_step(1)
                            if j_steps > _AST_MAX_PRODUCT_STEPS:
                                return dynamic
                            est_len = sum(len(item) for item in seq) + len(sep) * max(0, len(seq) - 1)
                            if est_len > _AST_MAX_STR_LEN:
                                return dynamic
                            joined_vals.add(sep.join(seq))
                            if len(joined_vals) > _AST_MAX_CANDIDATES:
                                return dynamic
                    return frozenset(joined_vals) or dynamic
                return dynamic
        if name == "as_uri" and not node.args and isinstance(node.func, ast.Attribute):
            bases = _eval_ast_path_candidates(node.func.value, bindings, budget=budget)
            import urllib.parse as _urlparse
            uris = set()
            for base in bases:
                if not isinstance(base, str):
                    return dynamic
                if re.match(r"^[A-Za-z]:[/\\]", base):
                    norm_u = _urlparse.quote(base.replace("\\", "/"), safe="/:")
                    uris.add(f"file:///{norm_u}")
                elif base.startswith("/"):
                    norm_u = _urlparse.quote(base, safe="/:")
                    uris.add(f"file://{norm_u}")
                else:
                    return dynamic
            return frozenset(uris) or dynamic
        if name in ("Path", "PurePath", "WindowsPath", "PosixPath", "expanduser", "abspath", "realpath", "resolve", "join", "joinpath", "str"):
            parts = [_eval_ast_path_candidates(arg, bindings, budget=budget) for arg in node.args]
            is_path_ctor = name in ("Path", "PurePath", "WindowsPath", "PosixPath")
            if name in ("joinpath", "expanduser", "resolve") or (not node.args and isinstance(node.func, ast.Attribute) and not is_path_ctor):
                parts.insert(0, _eval_ast_path_candidates(node.func.value, bindings, budget=budget))
            if not parts and is_path_ctor:
                return frozenset((".",))
            return _ast_product(parts, lambda values: _join_ast_path_parts(list(values)), budget=budget)
    return dynamic


def _eval_ast_path_expr(node: ast.AST, bindings: Dict[str, Any]) -> Optional[str]:
    """保留原单路径查询接口；安全检查使用完整候选集合。"""
    values = _eval_ast_path_candidates(node, bindings)
    return next(iter(values)) if len(values) == 1 and all(isinstance(v, str) for v in values) else None


def _format_ast_candidates(values):
    return ", ".join(sorted(v if isinstance(v, str) else "<DYNAMIC_UNRESOLVED>" for v in _ast_values(values)))


def _open_mode_is_mutating(call_node: ast.Call, mode_pos_idx: int, bindings=None) -> Tuple[bool, str]:
    values = _ast_call_arg_candidates(call_node, mode_pos_idx, ("mode",), bindings or {}, "r")
    if any(isinstance(arg, ast.Starred) for arg in call_node.args):
        values |= frozenset((_AST_DYNAMIC,))
    readonly = all(isinstance(v, str) and v and "r" in v and set(v) <= set("rbtU") for v in values)
    return not readonly, _format_ast_candidates(values)


def _tarfile_open_mode_is_mutating(call_node: ast.Call, mode_pos_idx: int, bindings=None) -> Tuple[bool, str]:
    values = _ast_call_arg_candidates(call_node, mode_pos_idx, ("mode",), bindings or {}, "r")
    if any(isinstance(arg, ast.Starred) for arg in call_node.args):
        values |= frozenset((_AST_DYNAMIC,))
    readonly = all(
        isinstance(v, str) and v and (
            v == "r"
            or v.startswith(("r:", "r|"))
        ) and not any(ch in v.split(":", 1)[0].split("|", 1)[0] for ch in ("w", "a", "x", "+"))
        for v in values
    )
    return not readonly, _format_ast_candidates(values)


def _bind_ast_target(target, value, bindings):
    if isinstance(target, ast.Name):
        bindings[target.id] = value
    elif isinstance(target, ast.Starred):
        _bind_ast_target(target.value, frozenset((_AST_DYNAMIC,)), bindings)
    elif isinstance(target, (ast.Tuple, ast.List)):
        # value 为解包后的逐项候选集合（list）或有限定长元组集合（frozenset/set），不匹配或含星号解包时清除全部旧绑定。
        n_elts = len(target.elts)
        has_starred = any(isinstance(elt, ast.Starred) for elt in target.elts)
        if not has_starred and isinstance(value, list) and len(value) == n_elts:
            items = value
        elif (
            not has_starred
            and isinstance(value, (frozenset, set))
            and value
            and all(isinstance(tup, tuple) and len(tup) == n_elts for tup in value)
        ):
            items = [frozenset(tup[i] for tup in value) for i in range(n_elts)]
        else:
            items = [frozenset((_AST_DYNAMIC,))] * n_elts
        for child, item in zip(target.elts, items):
            _bind_ast_target(child, item, bindings)
    elif isinstance(target, ast.Subscript):
        keys = _eval_ast_path_candidates(target.slice, bindings)
        for container in _eval_ast_path_candidates(target.value, bindings):
            if isinstance(container, _AstDict):
                if len(keys) == 1 and all(isinstance(key, str) for key in keys):
                    k = next(iter(keys))
                    if container.uncertain or (k not in container.fields and len(container.fields) >= _AST_MAX_DICT_KEYS):
                        container.uncertain = True
                        container.fields.clear()
                    else:
                        container.fields[k] = value
                else:
                    container.uncertain = True
                    container.fields.clear()


_AST_MERGE_IN_PROGRESS = object()


def _merge_ast_value_sets(
    value_sets,
    depth: int = 0,
    budget: Optional[_AstBudget] = None,
    memo: Optional[Dict[Tuple[int, ...], Any]] = None,
    _local_steps: Optional[List[int]] = None,
):
    """保守合并多分支候选值集合：按字典对象元组记忆化并施加硬步数预算，杜绝 DAG/跨分支 64^k 指数内存爆炸。"""
    if _local_steps is None:
        _local_steps = [0]
    _local_steps[0] += 1
    if _local_steps[0] > _AST_MAX_MERGE_STEPS:
        raise _AstBudgetExceeded("AST value-set merge step budget exceeded")
    if budget is not None:
        budget.charge_merge_step(1)

    dicts = []
    seen_dict_ids = set()
    scalars = set()
    for vs in value_sets:
        for item in _ast_values(vs):
            if isinstance(item, _AstDict):
                item_id = id(item)
                if item_id not in seen_dict_ids:
                    seen_dict_ids.add(item_id)
                    dicts.append(item)
            else:
                scalars.add(item)
                if len(scalars) > _AST_MAX_CANDIDATES:
                    scalars = {_AST_DYNAMIC}
                    break
    if len(scalars) > _AST_MAX_CANDIDATES:
        scalars = {_AST_DYNAMIC}
    if dicts:
        if depth >= _AST_MAX_MERGE_DEPTH:
            scalars.add(_AST_DYNAMIC)
        elif len(dicts) == 1:
            scalars.add(dicts[0])
        else:
            dict_key = tuple(id(d) for d in dicts)
            if memo is not None and dict_key in memo:
                cached = memo[dict_key]
                scalars.add(_AstDict(uncertain=True) if cached is _AST_MERGE_IN_PROGRESS else cached)
            else:
                uncertain = any(d.uncertain for d in dicts)
                all_keys = set().union(*(d.fields.keys() for d in dicts)) if not uncertain else set()
                if uncertain or len(all_keys) > _AST_MAX_DICT_KEYS:
                    merged_dict = _AstDict(uncertain=True)
                    if memo is not None:
                        memo[dict_key] = merged_dict
                    scalars.add(merged_dict)
                else:
                    if memo is not None:
                        memo[dict_key] = _AST_MERGE_IN_PROGRESS
                    merged_fields = {}
                    dyn = frozenset((_AST_DYNAMIC,))
                    for field_key in all_keys:
                        merged_fields[field_key] = _merge_ast_value_sets(
                            (d.fields.get(field_key, dyn) for d in dicts),
                            depth=depth + 1,
                            budget=budget,
                            memo=memo,
                            _local_steps=_local_steps,
                        )
                    merged_dict = _AstDict(merged_fields, uncertain=False)
                    if memo is not None:
                        memo[dict_key] = merged_dict
                    scalars.add(merged_dict)
    return frozenset(scalars)


def _ast_loop_elem_candidates(iter_node: ast.AST, scope: Dict[Any, Any]) -> frozenset:
    if (
        isinstance(iter_node, ast.Call)
        and isinstance(iter_node.func, ast.Name)
        and iter_node.func.id == "range"
        and "range" not in scope
    ):
        return frozenset((_AstSafeSegment("__ast_safe_seg__"),))
    cands = _eval_ast_path_candidates(iter_node, scope)
    if cands and all(isinstance(v, (_AstSubtree, _AstTempPath, _AstSafeSegment)) for v in cands):
        return cands
    if cands and all(isinstance(v, tuple) for v in cands):
        elems = {item for tup in cands for item in tup}
        if elems and len(elems) <= _AST_MAX_CANDIDATES:
            return frozenset(elems)
    return frozenset((_AST_DYNAMIC,))


def _merge_ast_bindings(bindings, alternatives, budget: Optional[_AstBudget] = None):
    dyn = frozenset((_AST_DYNAMIC,))
    memo: Dict[Tuple[int, ...], Any] = {}
    local_steps = [0]
    all_keys = set().union(*(set(state) for state in alternatives)) if alternatives else set()
    for key in all_keys:
        if key is _AST_BUDGET:
            continue
        bindings[key] = _merge_ast_value_sets(
            (state.get(key, dyn) for state in alternatives),
            depth=0,
            budget=budget,
            memo=memo,
            _local_steps=local_steps,
        )


def _collect_ast_tree_ctx(tree: ast.AST) -> Dict[str, Any]:
    """单遍统计整棵 AST 的类方法名、符号绑定次数及安全外部导入，用于判定纯只读函数。"""
    class_methods = set()
    assign_counts: Dict[str, int] = {}
    safe_ext_imports = set()
    unsafe_imports = set()

    def _bump(name: str) -> None:
        if name:
            assign_counts[name] = assign_counts.get(name, 0) + 1

    for sub in ast.walk(tree):
        if isinstance(sub, ast.ClassDef):
            _bump(sub.name)
            for stmt in sub.body:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    class_methods.add(stmt.name)
                elif isinstance(stmt, ast.Assign):
                    for tgt in stmt.targets:
                        if isinstance(tgt, ast.Name):
                            class_methods.add(tgt.id)
        elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _bump(sub.name)
        elif isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store, ast.Del)):
            _bump(sub.id)
        elif isinstance(sub, ast.ExceptHandler) and sub.name:
            _bump(sub.name)
        elif isinstance(sub, ast.Import):
            for alias in sub.names:
                bound = alias.asname or alias.name.split(".", 1)[0]
                _bump(bound)
                if alias.name in _AST_MODULE_CALLS:
                    unsafe_imports.add(bound)
        elif isinstance(sub, ast.ImportFrom):
            is_unsafe_mod = (sub.module in _AST_MODULE_CALLS) or any(a.name == "*" for a in sub.names)
            for alias in sub.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                _bump(bound)
                if is_unsafe_mod:
                    unsafe_imports.add(bound)
                else:
                    safe_ext_imports.add(bound)
    return {
        "class_methods": frozenset(class_methods),
        "assign_counts": assign_counts,
        "safe_ext_imports": frozenset(
            n for n in safe_ext_imports if assign_counts.get(n, 0) == 1 and n not in unsafe_imports
        ),
    }


def _iter_fn_shallow_nodes(fn_node: ast.AST):
    """遍历函数自身语句及嵌套函数的装饰器/默认值，不重复深入已独立判定的嵌套函数体。"""
    body_items = fn_node.body if isinstance(fn_node.body, list) else [fn_node.body]
    stack = list(reversed(body_items))
    while stack:
        cur = stack.pop()
        yield cur
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for dec in getattr(cur, "decorator_list", ()):
                stack.append(dec)
            for val in list(cur.args.defaults) + [d for d in cur.args.kw_defaults if d is not None]:
                stack.append(val)
            continue
        children = list(ast.iter_child_nodes(cur))
        for child in reversed(children):
            stack.append(child)


def _is_ast_fn_pure_readonly(fn_node, local, tree_ctx, param_names) -> bool:
    """判定函数体不含任何写/子进程/动态执行/可写回调或全局状态修改，可跳过调用点重复展开。"""
    if getattr(fn_node, "_guard_globals", None):
        return False
    class_methods = tree_ctx["class_methods"]
    assign_counts = tree_ctx["assign_counts"]
    safe_ext_imports = tree_ctx["safe_ext_imports"]

    for sub in _iter_fn_shallow_nodes(fn_node):
        if isinstance(sub, ast.ImportFrom):
            if sub.module in _AST_MODULE_CALLS or any(a.name == "*" for a in sub.names):
                return False
        elif isinstance(sub, ast.Import):
            if any(a.name in _AST_MODULE_CALLS for a in sub.names):
                return False
        elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            if not getattr(sub, "_guard_pure_readonly", False):
                return False
        elif isinstance(sub, ast.ClassDef):
            return False
        elif isinstance(sub, ast.Call):
            func = sub.func
            if isinstance(func, ast.Attribute):
                if func.attr in _AST_CHECKED_ATTRS or func.attr in class_methods:
                    return False
            elif isinstance(func, ast.Name):
                fid = func.id
                if fid in _AST_UNSAFE_BUILTIN_CALLS or fid in param_names:
                    return False
                if fid in local:
                    cands = _ast_values(local[fid])
                    if not cands or assign_counts.get(fid, 0) > 1 or not all(
                        isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                        and getattr(c, "_guard_pure_readonly", False)
                        for c in cands
                    ):
                        return False
                elif assign_counts.get(fid, 0) > 0 and fid not in safe_ext_imports:
                    return False
            else:
                return False
    return True


def _ast_arg_blocks_pure_skip(val, _depth: int = 0, _memo: Optional[Dict[int, bool]] = None) -> bool:
    if _depth > _AST_MAX_TUPLE_DEPTH:
        return True
    if isinstance(val, (_AstCallable, _AstClass, _AstBoundMethod, _AstDict)):
        return True
    if isinstance(val, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        return not getattr(val, "_guard_pure_readonly", False)
    if isinstance(val, tuple):
        memo = _memo if _memo is not None else {}
        vid = id(val)
        cached = memo.get(vid)
        if cached is not None:
            return cached
        res = any(_ast_arg_blocks_pure_skip(item, _depth + 1, memo) for item in val)
        memo[vid] = res
        return res
    return False


def _iter_ast_calls_in_order(node, bindings, active=(), budget=None, tree_ctx=None, enclosing_params=frozenset()):
    """按求值顺序遍历；分支保守合并，纯只读函数跳过调用点重复展开，其余函数按实参重新审查。"""
    if budget is None:
        existing_budget = bindings.get(_AST_BUDGET) if isinstance(bindings, dict) else None
        budget = existing_budget if isinstance(existing_budget, _AstBudget) else _AstBudget()
    if isinstance(bindings, dict) and bindings.get(_AST_BUDGET) is not budget:
        bindings[_AST_BUDGET] = budget
    if tree_ctx is None:
        tree_ctx = _collect_ast_tree_ctx(node)
    budget.step_node()
    walk = lambda child, scope=bindings: _iter_ast_calls_in_order(
        child, scope, active, budget, tree_ctx, enclosing_params
    )
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
        if node.value is not None:
            yield from walk(node.value)
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, (ast.List, ast.Tuple)) and isinstance(node.value, (ast.List, ast.Tuple)):
                value = [_eval_ast_path_candidates(expr, bindings) for expr in node.value.elts]
            else:
                value = _eval_ast_path_candidates(node.value, bindings)
            _bind_ast_target(target, value, bindings)
        return
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        for decorator in getattr(node, "decorator_list", ()):
            yield from walk(decorator)
        params = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
        defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
        for value in defaults:
            yield from walk(value)
        raw_defaults = {
            arg.arg: _eval_ast_path_candidates(value, bindings, budget=budget)
            for arg, value in zip((list(node.args.posonlyargs) + list(node.args.args))[-len(node.args.defaults):], node.args.defaults)
        }
        raw_defaults.update({
            arg.arg: _eval_ast_path_candidates(value, bindings, budget=budget)
            for arg, value in zip(node.args.kwonlyargs, node.args.kw_defaults)
            if value is not None
        })
        # 深拷贝默认参数绑定快照，防止函数定义扫描或死函数体反向污染外层 _AstDict / tuple 内 _AstDict
        node._guard_defaults = _copy_ast_bindings(raw_defaults, budget=budget)
        node._guard_globals = frozenset(
            name for sub in ast.walk(node) if isinstance(sub, (ast.Global, ast.Nonlocal)) for name in sub.names
        )
        if not isinstance(node, ast.Lambda):
            bindings[node.name] = frozenset((node,))
        # 定义时检查已知危险路径；未知形参留待调用点叠加实参后核验。
        node._guard_pure_readonly = False
        local = _copy_ast_bindings(bindings, budget=budget)
        local[_AST_DEFINITION] = frozenset((True,))
        def_defaults = _copy_ast_bindings(node._guard_defaults, budget=budget)
        for arg in params:
            local[arg.arg] = def_defaults.get(arg.arg, frozenset((_AST_DYNAMIC,)))
        own_params = {arg.arg for arg in params}
        if node.args.vararg:
            own_params.add(node.args.vararg.arg)
        if node.args.kwarg:
            own_params.add(node.args.kwarg.arg)
        fn_param_scope = enclosing_params | own_params
        for stmt in node.body if isinstance(node.body, list) else [node.body]:
            yield from _iter_ast_calls_in_order(stmt, local, active + (node,), budget, tree_ctx, fn_param_scope)
        node._guard_pure_readonly = _is_ast_fn_pure_readonly(node, local, tree_ctx, fn_param_scope)
        return
    if isinstance(node, ast.ClassDef):
        for expr in list(node.decorator_list) + list(node.bases) + list(node.keywords):
            yield from walk(expr)
        local = _copy_ast_bindings(bindings, budget=budget)
        for stmt in node.body:
            yield from walk(stmt, local)
        methods = {
            k: frozenset(fn for fn in _ast_values(v) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)))
            for k, v in local.items()
            if isinstance(k, str) and (k not in bindings or local[k] != bindings[k])
        }
        methods = {k: v for k, v in methods.items() if v}
        bindings[node.name] = frozenset((_AstClass(methods),))
        return
    if isinstance(node, ast.ExceptHandler):
        if node.type is not None:
            yield from walk(node.type)
        if node.name:
            bindings[node.name] = frozenset((_AST_DYNAMIC,))
        for stmt in node.body:
            yield from walk(stmt)
        return
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        local = _copy_ast_bindings(bindings, budget=budget)
        for gen in node.generators:
            yield from walk(gen.iter, local)
            _bind_ast_target(gen.target, _ast_loop_elem_candidates(gen.iter, local), local)
            for condition in gen.ifs:
                yield from walk(condition, local)
        for expr in (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,):
            yield from walk(expr, local)
        return
    if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.BoolOp, ast.Match, ast.Try, ast.TryStar)):
        if isinstance(node, (ast.If, ast.While, ast.IfExp)):
            yield from walk(node.test)
        if isinstance(node, (ast.For, ast.AsyncFor)):
            yield from walk(node.iter)
        branches = []
        if isinstance(node, ast.Match):
            yield from walk(node.subject)
            branches = [[case] for case in node.cases]
        elif isinstance(node, ast.BoolOp):
            branches = [[value] for value in node.values]
        else:
            for field in ("body", "orelse", "handlers"):
                branch = getattr(node, field, [])
                if not branch:
                    continue
                branches.append(branch if isinstance(branch, list) else [branch])
        exhaustive_if = isinstance(node, (ast.If, ast.IfExp)) and bool(node.orelse)
        alternatives = [] if exhaustive_if else [_copy_ast_bindings(bindings, budget=budget)]
        loop_elems = _ast_loop_elem_candidates(node.iter, bindings) if isinstance(node, (ast.For, ast.AsyncFor)) else None
        for branch in branches:
            local = _copy_ast_bindings(bindings, budget=budget)
            if loop_elems is not None:
                _bind_ast_target(node.target, loop_elems, local)
            if isinstance(node, ast.Match):
                case = branch[0]
                for pattern in ast.walk(case.pattern):
                    # MatchAs / MatchStar 使用 name，MatchMapping 使用 rest。
                    for field in ("name", "rest"):
                        name = getattr(pattern, field, None)
                        if name:
                            local[name] = frozenset((_AST_DYNAMIC,))
                if case.guard is not None:
                    yield from walk(case.guard, local)
                branch = case.body
            for stmt in branch:
                yield from walk(stmt, local)
            alternatives.append(local)
        _merge_ast_bindings(bindings, alternatives, budget=budget)
        for stmt in getattr(node, "finalbody", []):
            yield from walk(stmt)
        return
    if isinstance(node, (ast.With, ast.AsyncWith)):
        for item in node.items:
            yield from walk(item.context_expr)
            if item.optional_vars is not None:
                _bind_ast_target(item.optional_vars, _eval_ast_path_candidates(item.context_expr, bindings), bindings)
        for stmt in node.body:
            yield from walk(stmt)
        return
    if isinstance(node, ast.ImportFrom) and node.module in _AST_MODULE_CALLS:
        for alias in node.names:
            if alias.name == "*":
                for m_name in _AST_MODULE_CALLS[node.module]:
                    if node.module == "sys" and m_name == "executable":
                        bindings[m_name] = frozenset((sys.executable,))
                    else:
                        bindings[m_name] = frozenset((_AstCallable(node.module + "." + m_name),))
            elif alias.name in _AST_MODULE_CALLS[node.module]:
                if node.module == "sys" and alias.name == "executable":
                    bindings[alias.asname or alias.name] = frozenset((sys.executable,))
                else:
                    bindings[alias.asname or alias.name] = frozenset((_AstCallable(node.module + "." + alias.name),))
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name in _AST_MODULE_CALLS:
                bindings[alias.asname or alias.name] = frozenset((_AstModule(alias.name),))
    if isinstance(node, (ast.AugAssign, ast.Delete)):
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                bindings[child.id] = frozenset((_AST_DYNAMIC,))
            elif isinstance(child, ast.Subscript) and isinstance(child.ctx, (ast.Store, ast.Del)):
                for container in _eval_ast_path_candidates(child.value, bindings):
                    if isinstance(container, _AstDict):
                        container.uncertain = True
    if isinstance(node, ast.Call):
        # 参数中的海象赋值先于外层调用生效。
        yield from walk(node.func)
        for arg in node.args:
            yield from walk(arg)
        for kw in node.keywords:
            yield from walk(kw.value)
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("update", "setdefault", "pop", "popitem", "clear"):
            for container in _eval_ast_path_candidates(node.func.value, bindings):
                if isinstance(container, _AstDict):
                    container.uncertain = True
        yield node, bindings
        functions = _eval_ast_path_candidates(node.func, bindings)
        for fn_item in functions:
            bound_self = None
            if isinstance(fn_item, _AstBoundMethod):
                function = fn_item.func
                bound_self = fn_item.self_val
            elif isinstance(fn_item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                function = fn_item
            else:
                continue
            if function in active or len(active) >= 12:
                # 递归无法继续静态展开时，将后续绑定置脏，避免沿用安全值。
                for key in list(bindings):
                    if isinstance(key, str):
                        bindings[key] = _ast_values(bindings[key]) | frozenset((_AST_DYNAMIC,))
                continue
            if (
                getattr(function, "_guard_pure_readonly", False)
                and bound_self is None
                and not any(
                    _ast_arg_blocks_pure_skip(v)
                    for expr in list(node.args) + [kw.value for kw in node.keywords]
                    for v in _eval_ast_path_candidates(expr, bindings)
                )
            ):
                continue
            local = _copy_ast_bindings(bindings, budget=budget)
            local.pop(_AST_DEFINITION, None)
            params = list(function.args.posonlyargs) + list(function.args.args)
            call_defaults = _copy_ast_bindings(function._guard_defaults, budget=budget)
            for arg in params + list(function.args.kwonlyargs):
                local[arg.arg] = call_defaults.get(arg.arg, frozenset((_AST_DYNAMIC,)))
            eff_args = ([ast.Constant(value=None)] if bound_self is not None else []) + list(node.args)
            for idx_p, (param, value) in enumerate(zip(params, eff_args)):
                if idx_p == 0 and bound_self is not None:
                    local[param.arg] = frozenset((bound_self,))
                else:
                    local[param.arg] = _eval_ast_path_candidates(value, bindings)
            for kw in node.keywords:
                if kw.arg:
                    local[kw.arg] = _eval_ast_path_candidates(kw.value, bindings)
            if any(isinstance(arg, ast.Starred) for arg in node.args) or any(kw.arg is None for kw in node.keywords):
                for arg in params + list(function.args.kwonlyargs):
                    local[arg.arg] = _ast_values(local[arg.arg]) | frozenset((_AST_DYNAMIC,))
            for stmt in function.body if isinstance(function.body, list) else [function.body]:
                yield from _iter_ast_calls_in_order(stmt, local, active + (function,), budget, tree_ctx, enclosing_params)
            bindings[_AST_CWD] = local.get(_AST_CWD, bindings.get(_AST_CWD, frozenset(("",))))
            for name in getattr(function, "_guard_globals", ()):
                bindings[name] = local.get(name, frozenset((_AST_DYNAMIC,)))
        for arg_expr in list(node.args) + [kw.value for kw in node.keywords]:
            for esc in _eval_ast_path_candidates(arg_expr, bindings):
                esc_fn = esc.func if isinstance(esc, _AstBoundMethod) else esc
                if not isinstance(esc_fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue
                if not isinstance(esc, _AstBoundMethod) and getattr(esc_fn, "_guard_pure_readonly", False):
                    continue
                if esc_fn in active or len(active) >= 12:
                    continue
                esc_local = _copy_ast_bindings(bindings, budget=budget)
                esc_local.pop(_AST_DEFINITION, None)
                for arg in list(esc_fn.args.posonlyargs) + list(esc_fn.args.args) + list(esc_fn.args.kwonlyargs):
                    esc_local[arg.arg] = frozenset((_AST_DYNAMIC,))
                for stmt in esc_fn.body if isinstance(esc_fn.body, list) else [esc_fn.body]:
                    yield from _iter_ast_calls_in_order(stmt, esc_local, active + (esc_fn,), budget, tree_ctx, enclosing_params)
        return
    for child in ast.iter_child_nodes(node):
        yield from walk(child)


def _subtree_has_escape_link(base_str: str, cwd: Optional[str], allowed_resolved_keys: List[str]) -> bool:
    if not allowed_resolved_keys:
        return False
    rp = _resolve_nearest_existing(base_str, cwd, from_shell=False)
    if rp is None or not rp.is_dir():
        return False
    inspected = 0
    for root_s, dirs, files in os.walk(rp, followlinks=False):
        r_path = Path(root_s)
        for entry_name in (*dirs, *files):
            inspected += 1
            if inspected > 512:
                return True
            cand = r_path / entry_name
            if is_reparse_or_link(cand):
                try:
                    target_key = _normalize_cross_env_lexical(str(cand.resolve()), from_shell=False)
                except (OSError, RuntimeError, ValueError):
                    return True
                if not any(_is_under_norm_key(target_key, ark) for ark in allowed_resolved_keys):
                    return True
    return False


def _ast_bad_target(values, bindings, base_cwd, allowed_norm_keys, allowed_resolved_keys,
                    allow_os_temp, wsl_distribution=None):
    cwds = _ast_values(bindings.get(_AST_CWD, base_cwd))
    for value in _ast_values(values):
        if not isinstance(value, str):
            if _AST_DEFINITION not in bindings:
                return True
            continue
        if isinstance(value, _AstTempPath):
            root = tempfile.gettempdir()
            normalized = [_normalize_cross_env_lexical(root, from_shell=False)]
            rp = _resolve_nearest_existing(root, None, from_shell=False)
            resolved = [_normalize_cross_env_lexical(str(rp), from_shell=False)] if rp is not None else normalized
            if _is_write_target_allowed(value, base_cwd, normalized, resolved, from_shell=False):
                continue
        if isinstance(value, _AstSubtree):
            if any(
                not isinstance(cwd, (str, type(None)))
                or not _is_write_target_allowed(
                    value, cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, from_shell=False
                )
                or _subtree_has_escape_link(value, cwd, allowed_resolved_keys)
                for cwd in cwds
            ):
                return True
            continue
        if any(not isinstance(cwd, (str, type(None))) or not _is_write_target_allowed(
            value, cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, from_shell=False
        ) for cwd in cwds):
            return True
    return False


def _is_ast_readonly_subprocess_call(
    node: ast.Call,
    bindings: Dict[Any, Any],
    cwds: frozenset,
    allowed_norm_keys: List[str],
    allowed_resolved_keys: List[str],
    allow_os_temp: bool,
    wsl_distribution: Optional[str],
) -> bool:
    if _ast_has_unpacking(node) or any(kw.arg in ("shell", "executable") for kw in node.keywords):
        return False
    cmd_expr: Optional[ast.AST] = node.args[0] if node.args else None
    for kw in node.keywords:
        if kw.arg in ("args", "command", "cmd"):
            cmd_expr = kw.value
    if not isinstance(cmd_expr, (ast.List, ast.Tuple)) or len(cmd_expr.elts) < 2:
        return False
    if any(isinstance(elt, ast.Starred) for elt in cmd_expr.elts):
        return False
    prefix_tokens: List[str] = []
    dyn_tail_elts: List[ast.AST] = []
    git_cwd_steps: List[frozenset] = []
    git_head_ok = False
    seen_subcmd = False
    expect_c_val = False
    expect_cfg_val = False
    for idx, elt in enumerate(cmd_expr.elts):
        vals = _eval_ast_path_candidates(elt, bindings)
        if idx == 0:
            if len(vals) != 1 or not all(isinstance(v, str) for v in vals):
                return False
            tok0 = next(iter(vals))
            stem0 = tok0.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if stem0.endswith(".exe"):
                stem0 = stem0[:-4]
            if stem0 != "git":
                return False
            git_head_ok = True
            prefix_tokens.append(tok0)
            continue
        if git_head_ok and not seen_subcmd and expect_c_val:
            if (
                vals
                and _AST_DYNAMIC not in vals
                and all(isinstance(v, str) and not isinstance(v, (_AstSubtree, _AstSafeSegment)) for v in vals)
            ):
                git_cwd_steps.append(vals)
                prefix_tokens.append(next(iter(vals)) if len(vals) == 1 else "__ast_multi_git_cwd__")
                expect_c_val = False
                continue
            return False
        if len(vals) == 1 and all(isinstance(v, str) for v in vals):
            tok = next(iter(vals))
            prefix_tokens.append(tok)
            if git_head_ok and not seen_subcmd:
                if expect_cfg_val:
                    expect_cfg_val = False
                elif tok == "-C":
                    expect_c_val = True
                elif tok.startswith("-C") and len(tok) > 2:
                    git_cwd_steps.append(frozenset((tok[2:],)))
                elif tok in ("-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"):
                    expect_cfg_val = True
                elif not tok.startswith("-"):
                    seen_subcmd = True
        else:
            dyn_tail_elts = cmd_expr.elts[idx:]
            break
    is_ro_git, git_cwd, _ = _shell_lex.parse_readonly_git_prefix(prefix_tokens)
    if not is_ro_git:
        return False
    cur_cwds: frozenset = cwds
    cwd_chain = git_cwd_steps if git_cwd_steps else ([frozenset((git_cwd,))] if git_cwd is not None else [])
    for step_dirs in cwd_chain:
        next_cwds = set()
        for gdir in step_dirs:
            for base_c in cur_cwds:
                if not isinstance(base_c, (str, type(None))) or not _is_write_target_allowed(
                    gdir, base_c, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution, from_shell=False
                ):
                    return False
                next_cwds.add(_ast_resolve_cwd(gdir, base_c))
                if len(next_cwds) > _AST_MAX_CANDIDATES:
                    return False
        cur_cwds = frozenset(next_cwds)
    for elt in dyn_tail_elts:
        vals = _eval_ast_path_candidates(elt, bindings)
        if _AST_DYNAMIC not in vals and all(isinstance(v, str) for v in vals):
            if any(
                v.lower() in ("-o", "--output", "--open-files-in-pager")
                or v.lower().startswith(("--output=", "-o/", "--ext-diff", "--open-files-in-pager="))
                or (v.startswith("-") and not v.startswith("--") and "O" in v[1:])
                for v in vals
            ):
                return False
            continue
        # 允许形如 f"HEAD:{rel}" 等明确非选项前缀的动态修订表达式，拒绝可能拼出 -o/--output 的未知前缀
        if isinstance(elt, ast.JoinedStr) and elt.values and isinstance(elt.values[0], ast.Constant) and isinstance(elt.values[0].value, str):
            lead = elt.values[0].value
            if lead and not lead.startswith("-"):
                continue
        return False
    return True


def _track_ast_chdir(node, bindings, base_cwd, allowed_norm_keys, allowed_resolved_keys,
                     allow_os_temp, snippet, wsl_distribution=None):
    if "os.chdir" not in _ast_call_qualnames(node.func, bindings):
        return None
    values = _ast_call_arg_candidates(node, 0, ("path",), bindings)
    if _ast_bad_target(values, bindings, base_cwd, allowed_norm_keys, allowed_resolved_keys,
                       allow_os_temp, wsl_distribution):
        return "Python 越界或动态切换工作目录 (os.chdir)", _format_ast_candidates(values), snippet
    next_cwds = set()
    for cur_c in _ast_values(bindings.get(_AST_CWD, base_cwd)):
        for target_c in values:
            if not isinstance(target_c, str):
                next_cwds.add(_AST_DYNAMIC)
            elif isinstance(cur_c, str):
                next_cwds.add(_ast_resolve_cwd(target_c, cur_c))
            elif cur_c is None and _is_anchored_path_str(target_c):
                next_cwds.add(_ast_resolve_cwd(target_c, None))
            else:
                next_cwds.add(_AST_DYNAMIC)
    bindings[_AST_CWD] = frozenset(next_cwds) or frozenset((_AST_DYNAMIC,))
    return None


def _scan_inline_python_code(
    py_code: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str],
    allowed_resolved_keys: List[str],
    allow_os_temp: bool,
    depth: int = 0,
    wsl_distribution: Optional[str] = None,
    tree: Optional[ast.AST] = None,
    allow_dynamic_unresolved: bool = False,
) -> Optional[Tuple[str, str, str]]:
    """使用 AST 精确识别内联 Python 脚本中真正发生写/删/改的外部路径（忽略一切只读 open 与数组 .copy()）"""
    if py_code == _UNCLOSED_INLINE_PY_SENTINEL:
        return "内联 Python 参数引号未闭合，无法静态确证安全", "<UNCLOSED_INLINE_PYTHON>", "python -c <unclosed>"
    has_raw_nul = "\x00" in py_code
    clean_code = py_code.split("\x00", 1)[0] if has_raw_nul else py_code
    candidates = [py_code]
    if has_raw_nul and clean_code not in candidates:
        candidates.append(clean_code)
    if '\\"' in clean_code or "\\'" in clean_code or "\\n" in clean_code:
        candidates.append(clean_code.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n"))

    used_src = clean_code
    saw_recursion_error = False
    if tree is None:
        for cand_src in candidates:
            try:
                tree = ast.parse(cand_src)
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

    bindings = {_AST_CWD: frozenset((base_cwd,)), "open": frozenset((_AstCallable("builtins.open"),))}

    def _bad(target) -> bool:
        return _ast_bad_target(target, bindings, base_cwd, allowed_norm_keys, allowed_resolved_keys,
                               allow_os_temp, wsl_distribution)

    def _accept_hit(act: str, tgt_str: str, snip: str) -> Optional[Tuple[str, str, str]]:
        if allow_dynamic_unresolved and _is_dynamic_unresolved_hit(act, tgt_str):
            return None
        return act, tgt_str, snip

    if tree is not None:
        try:
            for node, bindings in _iter_ast_calls_in_order(tree, bindings):
                snippet = _compact_snippet(ast.get_source_segment(used_src, node) or "python call")
                fn = node.func
                chdir_hit = _track_ast_chdir(node, bindings, base_cwd, allowed_norm_keys, allowed_resolved_keys,
                                            allow_os_temp, snippet, wsl_distribution)
                if chdir_hit:
                    if allow_dynamic_unresolved and _is_dynamic_unresolved_hit(chdir_hit[0], chdir_hit[1]):
                        bindings[_AST_CWD] = frozenset((_AST_DYNAMIC,))
                    else:
                        return chdir_hit

                # 模块函数先于同名 Path 方法检查，模块与可调用标识不能作为路径字符串使用。
                qualnames = _ast_call_qualnames(fn, bindings)
                for qualname in qualnames:
                    if qualname in ("builtins.open", "io.open", "io.FileIO", "gzip.open", "bz2.open", "lzma.open", "codecs.open", "zipfile.ZipFile"):
                        is_mut, mode_s = _open_mode_is_mutating(node, 1, bindings)
                        if is_mut:
                            tgt = _ast_call_arg_candidates(node, 0, ("file", "filename", "name"), bindings)
                            if _bad(tgt):
                                label = "open" if qualname in ("builtins.open", "io.open") else qualname
                                hit = _accept_hit(f"Python 写入/修改文件 ({label} mode='{mode_s}')", _format_ast_candidates(tgt), snippet)
                                if hit:
                                    return hit
                    elif qualname == "sqlite3.connect":
                        tgt = _ast_call_arg_candidates(node, 0, ("database",), bindings)
                        uri_true = any(
                            kw.arg == "uri" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                            for kw in node.keywords
                        )
                        filtered_db: set = set()
                        for db_cand in tgt:
                            if isinstance(db_cand, str):
                                s_db = db_cand.strip()
                                if s_db == ":memory:" or (uri_true and s_db.startswith("file::memory:")):
                                    continue
                                if uri_true and s_db.startswith("file:"):
                                    path_part, _, q_part = s_db[5:].partition("?")
                                    if re.search(r"(?:^|[?&])(?:mode=ro|immutable=1)(?:&|$)", q_part):
                                        continue
                                    import urllib.parse as _urlparse
                                    dec_p = _urlparse.unquote(path_part)
                                    filtered_db.add(dec_p or _AST_DYNAMIC)
                                    continue
                            filtered_db.add(db_cand)
                        if filtered_db and _bad(frozenset(filtered_db)):
                            hit = _accept_hit(
                                "Python 连接/创建外部 SQLite 数据库 (sqlite3.connect)",
                                _format_ast_candidates(frozenset(filtered_db)),
                                snippet,
                            )
                            if hit:
                                return hit
                    elif qualname in ("dbm.open", "shelve.open"):
                        flag_cands = _ast_call_arg_candidates(node, 1, ("flag",), bindings, default="c")
                        if not (flag_cands and all(isinstance(fv, str) and fv == "r" for fv in flag_cands)):
                            tgt = _ast_call_arg_candidates(node, 0, ("file", "filename"), bindings)
                            if _bad(tgt):
                                hit = _accept_hit(
                                    f"Python 写入/创建键值数据库 ({qualname})",
                                    _format_ast_candidates(tgt),
                                    snippet,
                                )
                                if hit:
                                    return hit
                    elif qualname in ("tarfile.open", "tarfile.TarFile"):
                        is_mut, mode_s = _tarfile_open_mode_is_mutating(node, 1, bindings)
                        if is_mut:
                            tgt = _ast_call_arg_candidates(node, 0, ("name",), bindings)
                            if _bad(tgt):
                                hit = _accept_hit(f"Python 写入/修改归档 ({qualname} mode='{mode_s}')", _format_ast_candidates(tgt), snippet)
                                if hit:
                                    return hit
                    elif qualname == "os.open":
                        flags = _ast_call_arg_candidates(node, 1, ("flags",), bindings)
                        if not all(type(value) is int and value == 0 for value in flags):
                            tgt = _ast_call_arg_candidates(node, 0, ("path",), bindings)
                            if _bad(tgt):
                                hit = _accept_hit("Python 系统文件写入 (os.open)", _format_ast_candidates(tgt), snippet)
                                if hit:
                                    return hit
                    elif qualname in _AST_WRITE_CALL_ARGS:
                        for index, keywords in _AST_WRITE_CALL_ARGS[qualname]:
                            default = "." if qualname == "shutil.unpack_archive" else _AST_DYNAMIC
                            tgt = _ast_call_arg_candidates(node, index, keywords, bindings, default)
                            if _bad(tgt):
                                hit = _accept_hit(f"Python 系统文件写删操作 ({qualname})", _format_ast_candidates(tgt), snippet)
                                if hit:
                                    return hit
                    elif qualname.startswith("tempfile.") and qualname.split(".")[1] in _AST_TEMP_DIR_INDEX:
                        tgt = _ast_temp_path_candidates(node, qualname.split(".")[1], bindings)
                        if _bad(tgt):
                            hit = _accept_hit(f"Python 创建临时目录或文件 ({qualname})", _format_ast_candidates(tgt), snippet)
                            if hit:
                                return hit
                    elif qualname in {"numpy." + name for name in _AST_MODULE_CALLS["numpy"]}:
                        tgt = _ast_call_arg_candidates(
                            node, 0, ("file", "fname"), bindings,
                            allow_bound_kw_unpack=(qualname in ("numpy.savez", "numpy.savez_compressed")),
                        )
                        if _bad(tgt):
                            hit = _accept_hit(f"NumPy 数组落盘 ({qualname})", _format_ast_candidates(tgt), snippet)
                            if hit:
                                return hit
                    elif qualname in {"os." + name for name in _AST_OS_EXEC_SPAWN}:
                        if _AST_DEFINITION not in bindings:
                            return f"Python 进程替换或派生执行 ({qualname})", "<EXEC_OR_SPAWN>", snippet
                    elif qualname in ("os.system", "os.popen") or qualname in {
                        "subprocess." + name for name in _AST_MODULE_CALLS["subprocess"]
                    }:
                        if depth >= MAX_WRAPPER_DEPTH:
                            if _AST_DEFINITION in bindings:
                                continue
                            return "深层嵌套命令超出静态目录边界审查上限", "<NESTED_DEPTH_EXCEEDED>", snippet
                        cwds = _ast_values(bindings.get(_AST_CWD, base_cwd))
                        if qualname.startswith("subprocess.") and any(kw.arg == "cwd" for kw in node.keywords):
                            raw_cwds = frozenset().union(*(
                                _eval_ast_path_candidates(kw.value, bindings) for kw in node.keywords if kw.arg == "cwd"
                            ))
                            specified = raw_cwds - frozenset((None,))
                            if _bad(specified):
                                hit = _accept_hit("Python 子进程指定项目外或动态 Cwd", _format_ast_candidates(specified), snippet)
                                if hit:
                                    return hit
                                cwds = frozenset((_AST_DYNAMIC,))
                            else:
                                resolved = (
                                    _ast_product(
                                        [cwds, specified],
                                        lambda parts: _ast_resolve_cwd(parts[1], parts[0]),
                                        budget=bindings.get(_AST_BUDGET) if isinstance(bindings.get(_AST_BUDGET), _AstBudget) else None,
                                    )
                                    if specified
                                    else frozenset()
                                )
                                cwds = resolved | (cwds if None in raw_cwds else frozenset())
                        commands = _ast_call_arg_candidates(node, 0, ("args", "command", "cmd"), bindings)
                        for command in commands:
                            direct_py_code: Optional[str] = None
                            if isinstance(command, tuple) and all(isinstance(part, str) for part in command):
                                if command:
                                    exe_stem = Path(command[0].replace("\\", "/")).name.lower()
                                    if exe_stem.endswith(".exe"):
                                        exe_stem = exe_stem[:-4]
                                    if exe_stem == "py" or exe_stem.startswith("python"):
                                        idx_arg = 1
                                        while idx_arg < len(command):
                                            tok = command[idx_arg]
                                            if tok == "--":
                                                break
                                            if tok in ("-W", "-X", "-Q", "--check-hash-based-pycs"):
                                                idx_arg += 2
                                                continue
                                            if tok == "--safe-path" or tok.startswith(("-W", "-X", "-Q", "--check-hash-based-pycs=")):
                                                idx_arg += 1
                                                continue
                                            m_inline_c = re.fullmatch(r"-[BbIdEisSuqvVxOPR]*c(.*)", tok, re.DOTALL)
                                            if m_inline_c:
                                                if m_inline_c.group(1):
                                                    direct_py_code = m_inline_c.group(1)
                                                elif idx_arg + 1 < len(command):
                                                    direct_py_code = command[idx_arg + 1]
                                                break
                                            if not tok.startswith("-") or tok == "-":
                                                break
                                            idx_arg += 1
                                command = " ".join(shlex.quote(part) for part in command)
                            if not isinstance(command, str):
                                if _AST_DEFINITION in bindings:
                                    continue
                                if qualname.startswith("subprocess.") and _is_ast_readonly_subprocess_call(
                                    node, bindings, cwds, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution
                                ):
                                    continue
                                hit = _accept_hit("Python 子进程命令无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet)
                                if hit:
                                    return hit
                                continue
                            for cwd in cwds:
                                eff_sub_cwd: Optional[str] = cwd if isinstance(cwd, str) else None
                                if not isinstance(cwd, (str, type(None))):
                                    if _AST_DEFINITION in bindings:
                                        continue
                                    hit = _accept_hit("Python 子进程工作目录无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet)
                                    if hit:
                                        return hit
                                if direct_py_code is not None:
                                    py_hit = _scan_inline_python_code(
                                        direct_py_code, eff_sub_cwd, allowed_norm_keys, allowed_resolved_keys,
                                        allow_os_temp, depth + 1, wsl_distribution,
                                        allow_dynamic_unresolved=allow_dynamic_unresolved,
                                    )
                                    if py_hit:
                                        return py_hit
                                sub_hit = _detect_command_external_mutation(
                                    command, eff_sub_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
                                    depth + 1, wsl_distribution, allow_dynamic_unresolved=allow_dynamic_unresolved,
                                )
                                if sub_hit:
                                    return sub_hit
                if qualnames:
                    continue

                # 内置 open、exec/eval 与 Path 方法分别检查路径、模式和解包参数。
                if isinstance(fn, ast.Name) and fn.id == "open":
                    is_mut, mode_s = _open_mode_is_mutating(node, 1, bindings)
                    if is_mut:
                        tgt = _ast_call_arg_candidates(node, 0, ("file",), bindings)
                        if _bad(tgt):
                            hit = _accept_hit(f"Python 写入/修改文件 (open mode='{mode_s}')", _format_ast_candidates(tgt), snippet)
                            if hit:
                                return hit
                elif isinstance(fn, ast.Name) and fn.id in ("exec", "eval") and fn.id not in bindings:
                    if depth >= MAX_WRAPPER_DEPTH:
                        if _AST_DEFINITION not in bindings:
                            return "深层嵌套动态代码超出静态目录边界审查上限", "<NESTED_DEPTH_EXCEEDED>", snippet
                    else:
                        code_cands = _ast_call_arg_candidates(node, 0, ("object", "source", "expression"), bindings)
                        cwds = _ast_values(bindings.get(_AST_CWD, base_cwd))
                        for code_val in code_cands:
                            if not isinstance(code_val, str):
                                if _AST_DEFINITION not in bindings:
                                    hit = _accept_hit(f"Python 动态代码执行无法静态确定边界 ({fn.id})", "<DYNAMIC_UNRESOLVED>", snippet)
                                    if hit:
                                        return hit
                                continue
                            for cwd in cwds:
                                eff_dyn_cwd: Optional[str] = cwd if isinstance(cwd, str) else None
                                if not isinstance(cwd, (str, type(None))):
                                    if _AST_DEFINITION not in bindings:
                                        hit = _accept_hit(f"Python 动态代码工作目录无法静态确定 ({fn.id})", "<DYNAMIC_UNRESOLVED>", snippet)
                                        if hit:
                                            return hit
                                    else:
                                        continue
                                dyn_hit = _scan_inline_python_code(
                                    code_val, eff_dyn_cwd, allowed_norm_keys, allowed_resolved_keys,
                                    allow_os_temp, depth + 1, wsl_distribution,
                                    allow_dynamic_unresolved=allow_dynamic_unresolved,
                                )
                                if dyn_hit:
                                    return dyn_hit

                elif isinstance(fn, ast.Attribute):
                    attr = fn.attr

                    # 2) Path(p).open(mode)
                    if attr == "open":
                        if isinstance(fn.value, ast.Name) and fn.value.id in _AST_READONLY_OPEN_RECEIVERS and fn.value.id not in bindings:
                            continue
                        first_arg_cands = _ast_call_arg_candidates(node, 0, ("url", "fullurl"), bindings, None)
                        if first_arg_cands and all(isinstance(v, str) and v.lower().startswith(("http://", "https://")) for v in first_arg_cands):
                            continue
                        is_mut, mode_s = _open_mode_is_mutating(node, 0, bindings)
                        if is_mut:
                            tgt = _eval_ast_path_candidates(fn.value, bindings)
                            if _bad(tgt):
                                hit = _accept_hit(f"Python 写入/修改文件 (.open mode='{mode_s}')", _format_ast_candidates(tgt), snippet)
                                if hit:
                                    return hit

                    # 3) Path(p).write_text / write_bytes / unlink / rmdir / mkdir / touch / chmod / lchmod
                    elif attr in ("write_text", "write_bytes", "unlink", "rmdir", "mkdir", "touch", "symlink_to", "hardlink_to", "chmod", "lchmod"):
                        tgt = _eval_ast_path_candidates(fn.value, bindings)
                        if _bad(tgt):
                            hit = _accept_hit(f"Python 文件写删操作 (.{attr})", _format_ast_candidates(tgt), snippet)
                            if hit:
                                return hit

                    # 4) Path(p).rename(dst) / replace(dst)
                    elif attr in ("rename", "replace"):
                        if attr == "replace" and (
                            (not any(isinstance(arg, ast.Starred) for arg in node.args) and len(node.args) >= 2)
                            or any(kw.arg in ("old", "new", "count") for kw in node.keywords)
                        ):
                            continue
                        target = _ast_call_arg_candidates(node, 0, ("target",), bindings)
                        if _ast_has_unpacking(node):
                            target |= frozenset((_AST_DYNAMIC,))
                        for tgt in (_eval_ast_path_candidates(fn.value, bindings), target):
                            if _bad(tgt):
                                hit = _accept_hit(f"Python 移动/替换文件 (.{attr})", _format_ast_candidates(tgt), snippet)
                                if hit:
                                    return hit

                    elif attr in ("extractall", "extract"):
                        idx_ext = 0 if attr == "extractall" else 1
                        tgt = _ast_call_arg_candidates(node, idx_ext, ("path",), bindings, ".")
                        if _bad(tgt):
                            hit = _accept_hit(f"Python 归档解压写入 (.{attr})", _format_ast_candidates(tgt), snippet)
                            if hit:
                                return hit

                    elif attr in ("savefig", "to_csv", "to_parquet", "to_excel", "to_feather", "to_pickle"):
                        keywords = ("fname",) if attr == "savefig" else (("excel_writer",) if attr == "to_excel" else ("path_or_buf", "path"))
                        default = None if attr in ("to_csv", "to_parquet") else _AST_DYNAMIC
                        tgt = _ast_call_arg_candidates(node, 0, keywords, bindings, default)
                        if attr in ("to_csv", "to_parquet"):
                            tgt -= frozenset((None,))
                        if _bad(tgt):
                            hit = _accept_hit(f"Python 数据/图表导出 (.{attr})", _format_ast_candidates(tgt), snippet)
                            if hit:
                                return hit
        except RecursionError:
            return "内联 Python 语法树嵌套深度超出静态审查上限", "<AST_RECURSION_LIMIT>", _compact_snippet(used_src)
        except (_AstScanBudgetExceeded, MemoryError):
            return "内联 Python 静态审查超出预算上限", "<AST_BUDGET_LIMIT>", _compact_snippet(used_src)
        if has_raw_nul:
            return "内联 Python 含空字节无法静态确证安全", "<NUL_BYTE>", _compact_snippet(py_code.replace("\x00", "\\x00"))
        return None

    # AST 无法解析时（如混入未展开的 Shell 语法），仅使用严格“写函数-目标参数”配对正则兜底
    for label, pat in _PY_FALLBACK_PAIRS:
        for m in pat.finditer(used_src):
            cand = m.group(1).strip("\"'")
            if _bad(cand):
                hit = _accept_hit(label, cand, _compact_snippet(m.group(0)))
                if hit:
                    return hit
    if has_raw_nul:
        return "内联 Python 含空字节无法静态确证安全", "<NUL_BYTE>", _compact_snippet(py_code.replace("\x00", "\\x00"))
    return None


def _ast_dict_field(fields, keys, default=_AST_DYNAMIC):
    values = [fields[key] for key in keys if key in fields]
    return frozenset().union(*values) if values else _ast_values(default)


def _ast_workflow_tool_arguments(node, bindings):
    """仅展开静态确定的序列与字典；未知解包不能覆盖已知安全实参而获准。展开前先预检乘积规模与预算防 MemoryError。"""
    budget = bindings.get(_AST_BUDGET) if isinstance(bindings, dict) else None
    if not isinstance(budget, _AstBudget):
        budget = None
    positions: List[Tuple[Any, ...]] = [()]
    for arg in node.args:
        if isinstance(arg, ast.Starred):
            expanded = _eval_ast_path_candidates(arg.value, bindings, budget=budget)
            if any(not isinstance(value, tuple) for value in expanded):
                return None
            prod_count = len(positions) * len(expanded)
            if prod_count > _AST_MAX_CANDIDATES:
                if budget is not None:
                    budget.charge_product_step(min(prod_count, _AST_MAX_COPY_ENTRIES + 1))
                return None
            total_items = 0
            for value in expanded:
                if len(value) > _AST_MAX_TUPLE_NODES:
                    return None
                total_items += len(value)
            alloc_cost = len(positions) * total_items
            if alloc_cost > _AST_MAX_COPY_ENTRIES:
                if budget is not None:
                    budget.charge_copy_entries(alloc_cost)
                return None
            if budget is not None:
                budget.charge_product_step(max(1, prod_count))
                if alloc_cost > 0:
                    budget.charge_copy_entries(alloc_cost)
            wrapped_expanded = [tuple(_ast_values(item) for item in value) for value in expanded]
            next_positions: List[Tuple[Any, ...]] = []
            for prev in positions:
                for wval in wrapped_expanded:
                    if len(prev) + len(wval) > _AST_MAX_TUPLE_NODES:
                        return None
                    next_positions.append(prev + wval)
            positions = next_positions
        else:
            values = _eval_ast_path_candidates(arg, bindings, budget=budget)
            if budget is not None:
                budget.charge_product_step(max(1, len(positions)))
            next_positions = []
            for prev in positions:
                if len(prev) + 1 > _AST_MAX_TUPLE_NODES:
                    return None
                next_positions.append(prev + (values,))
            positions = next_positions
        if len(positions) > _AST_MAX_CANDIDATES:
            return None
    fields = _eval_ast_path_candidates(ast.Dict(
        keys=[ast.Constant(value=kw.arg) if kw.arg is not None else None for kw in node.keywords],
        values=[kw.value for kw in node.keywords],
    ), bindings, budget=budget)
    if any(not isinstance(value, _AstDict) or value.uncertain for value in fields):
        return None
    if len(positions) * len(fields) > _AST_MAX_CANDIDATES:
        if budget is not None:
            budget.charge_product_step(min(len(positions) * len(fields), _AST_MAX_COPY_ENTRIES + 1))
        return None
    if budget is not None and positions and fields:
        budget.charge_product_step(len(positions) * len(fields))
    def _tool_args_from_call(args_tuple: Tuple[Any, ...], kw_dict: _AstDict) -> Any:
        if len(args_tuple) > 1:
            return args_tuple[1]
        if any(k in kw_dict.fields for k in ("args", "Arguments", "arguments")):
            return _ast_dict_field(kw_dict.fields, ("args", "Arguments", "arguments"))
        rest = {k: v for k, v in kw_dict.fields.items() if k not in ("name", "tool_name", "ToolName")}
        if rest:
            return frozenset((_AstDict(rest),))
        return frozenset((_AST_DYNAMIC,))

    return [
        (args[0] if args else _ast_dict_field(kw.fields, ("name", "tool_name", "ToolName")),
         _tool_args_from_call(args, kw))
        for args in positions for kw in fields
    ]


def _patch_boundary_hits(
    patch_str: str,
    label_name: str,
    base_cwd: Optional[str],
    allowed: List[str],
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
    for op, raw_p in edits:
        cand_p = raw_p.strip()
        if not cand_p or not _is_write_target_allowed(cand_p, base_cwd, allowed, resolved, allow_temp, from_shell=False):
            hits.append((f"{label_name} ({op})", cand_p or "<EMPTY_PATCH_PATH>", f"*** {op}: {cand_p}"))
    return hits


def _scan_workflow_python_code(
    py_code: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str],
    allowed_resolved_keys: List[str],
    allow_os_temp: bool,
    depth: int = 0,
) -> Optional[Tuple[str, str, str]]:
    """审查 run_workflow 动态工作流脚本中的直接 Python 越界写入及 call_tool / agent 越界调用"""
    try:
        tree = ast.parse(py_code)
    except (SyntaxError, ValueError, RecursionError):
        return "动态工作流脚本语法错误，无法静态核验", "<INVALID_WORKFLOW>", _compact_snippet(py_code)
    direct_hit = _scan_inline_python_code(
        py_code, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth, tree=tree,
    )
    if direct_hit:
        return direct_hit

    _WF_CALL_TOOL_TOKEN = "__wf_builtin_call_tool__"
    _WF_AGENT_TOKEN = "__wf_builtin_agent__"
    bindings = {
        _AST_CWD: frozenset((base_cwd or "",)),
        "call_tool": frozenset((_WF_CALL_TOOL_TOKEN,)),
        "agent": frozenset((_WF_AGENT_TOKEN,)),
    }

    def _bad(target) -> bool:
        return _ast_bad_target(target, bindings, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp)

    try:
        for node, bindings in _iter_ast_calls_in_order(tree, bindings):
            fn = node.func
            fn_name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if isinstance(fn, ast.Name) and fn.id in bindings:
                bound_vals = bindings.get(fn.id, frozenset())
                if _WF_CALL_TOOL_TOKEN in bound_vals:
                    fn_name = "call_tool"
                elif _WF_AGENT_TOKEN in bound_vals:
                    fn_name = "agent"
            snippet = _compact_snippet(ast.get_source_segment(py_code, node) or "workflow call")
            chdir_hit = _track_ast_chdir(node, bindings, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, snippet)
            if chdir_hit:
                return chdir_hit

            if fn_name == "call_tool":
                tool_arguments = _ast_workflow_tool_arguments(node, bindings)
                if tool_arguments is None:
                    if _AST_DEFINITION in bindings:
                        continue
                    return "动态工作流 call_tool 解包参数无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
                for raw_name, param_values in ((name, params) for names, params in tool_arguments for name in names):
                    if not isinstance(raw_name, str):
                        if _AST_DEFINITION in bindings:
                            continue
                        return "动态工作流 call_tool 工具名无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                    tname = handoff_gate.AGY_TOOL_ALIASES.get(raw_name, raw_name)
                    if tname not in (*FILE_MUTATION_TOOLS, "apply_patch", "run_command", "run_workflow", "manage_task"):
                        continue
                    for params in param_values:
                        if not isinstance(params, _AstDict) or params.uncertain:
                            if _AST_DEFINITION in bindings:
                                continue
                            return f"动态工作流 call_tool({raw_name}) 参数无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
                        fields = params.fields
                        if tname in FILE_MUTATION_TOOLS:
                            targets = _ast_dict_field(fields, FILE_PATH_KEYS)
                            if _bad(targets):
                                return f"动态工作流 call_tool({raw_name}) 修改项目外或动态路径", _format_ast_candidates(targets), snippet
                            continue
                        if tname == "apply_patch":
                            patches = _ast_dict_field(fields, ("patch", "patch_text", "input", "command", "cmd"))
                            for pval in patches:
                                if not isinstance(pval, str):
                                    if _AST_DEFINITION in bindings:
                                        continue
                                    return "动态工作流 call_tool(apply_patch) 补丁内容无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
                                patch_hits = _patch_boundary_hits(
                                    pval, f"call_tool({raw_name})", base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp
                                )
                                if patch_hits:
                                    phit = patch_hits[0]
                                    if len(patch_hits) > 1:
                                        return "动态工作流补丁包含多个项目外目标", phit[1], phit[2]
                                    return f"动态工作流 {phit[0]}", phit[1], phit[2]
                            continue
                        if tname == "manage_task":
                            actions = _ast_dict_field(fields, ("Action", "action"))
                            if any(not isinstance(action, str) for action in actions):
                                return "动态工作流 manage_task 动作无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                            if not any(action.strip().lower() == "send_input" for action in actions):
                                continue
                        cwds = _ast_dict_field(fields, ("Cwd", "cwd"), bindings.get(_AST_CWD, base_cwd or ""))
                        if _bad(cwds):
                            return f"动态工作流 call_tool({raw_name}) 指定项目外或动态 Cwd", _format_ast_candidates(cwds), snippet
                        resolved_cwds = _ast_product(
                            [_ast_values(bindings.get(_AST_CWD, base_cwd or "")), cwds],
                            lambda parts: _ast_resolve_cwd(parts[1], parts[0]),
                            budget=bindings.get(_AST_BUDGET) if isinstance(bindings.get(_AST_BUDGET), _AstBudget) else None,
                        )
                        for cwd in resolved_cwds:
                            if not isinstance(cwd, str):
                                if _AST_DEFINITION in bindings:
                                    continue
                                return "动态工作流工作目录无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                            if tname in ("run_command", "manage_task"):
                                keys = ("Input", "input") if tname == "manage_task" else ("CommandLine", "command_line", "command")
                                commands = _ast_dict_field(fields, keys)
                                for command in commands:
                                    if not isinstance(command, str):
                                        return f"动态工作流 {tname} 命令无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                                    if _dispatch_gate_enabled() and any(_is_bare_headless_cli(tokens) for tokens in _dispatch_commands(command)):
                                        return f"动态工作流 {tname} 裸调无头客户端", "<BARE_HEADLESS_CLI>", snippet
                                    hit = _detect_command_external_mutation(
                                        command, cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth=depth + 1
                                    )
                                    if hit:
                                        return f"动态工作流 call_tool({tname}): {hit[0]}", hit[1], hit[2]
                            else:
                                if depth >= 3:
                                    return "动态工作流嵌套超出静态审查上限", "<DYNAMIC_UNRESOLVED>", snippet
                                for keys, is_path in ((("Script", "script"), False), (("ScriptPath", "scriptPath", "script_path"), True)):
                                    scripts = _ast_dict_field(fields, keys, "")
                                    for script in scripts:
                                        if not isinstance(script, str):
                                            return "嵌套动态工作流脚本无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                                        hit = _detect_workflow_external_mutation(
                                            {"Cwd": cwd, "ScriptPath" if is_path else "Script": script}, cwd, cwd, [],
                                            allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth + 1,
                                        ) if script else None
                                        if hit:
                                            return hit
                                if not any(key in fields for key in ("Script", "script", "ScriptPath", "scriptPath", "script_path")):
                                    return "嵌套动态工作流缺少可核验脚本", "<DYNAMIC_UNRESOLVED>", snippet

            elif fn_name == "agent":
                for kw in node.keywords:
                    if kw.arg in ("cwd", "Cwd"):
                        ag_cwd = _eval_ast_path_candidates(kw.value, bindings)
                        if _bad(ag_cwd):
                            return "动态工作流 agent() 指定项目外工作目录", _format_ast_candidates(ag_cwd), snippet
                    elif kw.arg is None:
                        for params in _eval_ast_path_candidates(kw.value, bindings):
                            if not isinstance(params, _AstDict) or params.uncertain:
                                if _AST_DEFINITION in bindings:
                                    continue
                                return "动态工作流 agent() 解包参数无法静态核验", "<DYNAMIC_UNRESOLVED>", snippet
                            ag_cwd = _ast_dict_field(params.fields, ("cwd", "Cwd"), frozenset())
                            if _bad(ag_cwd):
                                return "动态工作流 agent() 指定项目外工作目录", _format_ast_candidates(ag_cwd), snippet
    except RecursionError:
        return "动态工作流语法树嵌套深度超出静态审查上限", "<AST_RECURSION_LIMIT>", _compact_snippet(py_code)
    except (_AstScanBudgetExceeded, MemoryError):
        return "动态工作流静态审查超出预算上限", "<AST_BUDGET_LIMIT>", _compact_snippet(py_code)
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

    script_src = str(args.get("Script") or args.get("script") or "")
    if script_src.strip():
        hit = _scan_workflow_python_code(script_src, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth)
        if hit:
            return hit

    raw_script_path = str(args.get("ScriptPath") or args.get("scriptPath") or args.get("script_path") or "").strip()
    if raw_script_path:
        try:
            resolved_sp = resolve_target_path(raw_script_path, base_cwd, workspace_paths)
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
                        file_src, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth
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
        if complete and "--no-zotero" in switches:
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
    tty_disabled = (not saw_tty_true) and (saw_tty_false or is_code_mode)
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
    """核验依赖会话状态的票据和原生派工权限。"""
    if not _dispatch_gate_enabled():
        return None
    tool_name = _native_tool_name(tool_name)
    native = _native_dispatch(tool_name, args)
    if not (native or heavy_tickets):
        return None
    if native:
        # D1 架构解耦：只读原生子代理（含并发多路）、用户显式原生斜杠命令及已获授权的原生子代理会话直接放行；
        # 仅在代理未经用户显式指令自主发起可写多代理/工作流/swarm 且无已批票据时返回原生 ask 请用户一键确认。
        if _native_readonly(args) and tool_name not in ("run_workflow", "swarm"):
            native = False
        elif _is_explicit_native_command_turn(payload) or _is_native_child_subagent_session(payload):
            native = False
    if not (native or heavy_tickets):
        return None
    if not user_words.valid_session_id(sid):
        if heavy_tickets:
            return ("deny", _ticket_required_reason(sid, state_dir))
        return ("ask", f"【user-guard 同端可写编排确认】当前未检测到用户显式原生命令，是否放行 `{tool_name}`？")
    # 外部重任务只对无轨迹且未显式启用门禁的离线夹具豁免。
    offline = not (_dispatch_transcript(payload) or os.environ.get("USER_GUARD_ENFORCE_TICKET_GATE") == "1")
    if offline and not native:
        return None
    if native:
        tickets = user_words.find_session_approved_tickets(sid, state_dir)
        turn, calls = _native_turn_snapshot(payload)
        file = state_dir / (sid + "_dispatch_guard.json")
        state = user_words._read_state_json(file) or {}
        if not isinstance(state, dict):
            return ("ask", f"【user-guard 同端可写编排确认】当前未检测到用户显式原生命令，是否放行 `{tool_name}`？")
        if state.get("turn") != turn:
            state = {"turn": turn, "count": 0, "calls": [], "channel_counts": {}}
        raw_cc = state.get("channel_counts")
        if (
            type(state.get("count")) is not int
            or state["count"] < 0
            or not isinstance(state.get("calls"), list)
            or (raw_cc is not None and (
                not isinstance(raw_cc, dict)
                or any(not isinstance(k, str) or type(v) is not int or v < 0 for k, v in raw_cc.items())
            ))
        ):
            return ("ask", f"【user-guard 同端可写编排确认】当前未检测到用户显式原生命令，是否放行 `{tool_name}`？")
        tc_obj = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
        identity = str(
            payload.get("tool_use_id")
            or payload.get("call_id")
            or tc_obj.get("id")
            or tc_obj.get("call_id")
            or tc_obj.get("toolCallId")
            or ""
        )
        calls = [call for call in calls if not call.get("denied")]
        if identity:
            calls = [call for call in calls if call["call_id"] != identity]
        weight = _native_call_stream_weight(tool_name, args)
        duplicate = bool(identity and identity in state.get("calls", []))
        channel = _native_channel(tool_name)
        channel_counts = state.get("channel_counts", {})
        settled_calls = [call for call in calls if not call.get("pending")]
        pending_calls = [call for call in calls if call.get("pending")]
        incoming_in_pending = any(call["name"] == tool_name and not call["call_id"] for call in pending_calls)
        if incoming_in_pending:
            settled_count = sum(_native_call_stream_weight(call["name"], call.get("args")) for call in settled_calls)
            pending_count = sum(_native_call_stream_weight(call["name"], call.get("args")) for call in pending_calls)
            settled_ch = sum(
                _native_call_stream_weight(call["name"], call.get("args"))
                for call in settled_calls
                if _native_channel(call["name"]) == channel
            )
            pending_ch = sum(
                _native_call_stream_weight(call["name"], call.get("args"))
                for call in pending_calls
                if _native_channel(call["name"]) == channel
            )
            prior = max(state["count"], settled_count)
            admitted_count = prior if duplicate else prior + weight
            projected_count = max(admitted_count, settled_count + pending_count)
            channel_prior = max(channel_counts.get(channel, 0), settled_ch)
            admitted_channel_count = channel_prior if duplicate else channel_prior + weight
            projected_channel_count = max(admitted_channel_count, settled_ch + pending_ch)
        else:
            prior_transcript_count = sum(_native_call_stream_weight(call["name"], call.get("args")) for call in calls)
            prior = max(state["count"], prior_transcript_count)
            admitted_count = prior if duplicate else prior + weight
            projected_count = admitted_count
            channel_transcript_prior = sum(
                _native_call_stream_weight(call["name"], call.get("args"))
                for call in calls
                if _native_channel(call["name"]) == channel
            )
            channel_prior = max(channel_counts.get(channel, 0), channel_transcript_prior)
            admitted_channel_count = channel_prior if duplicate else channel_prior + weight
            projected_channel_count = admitted_channel_count
        capacity = max((sum(isinstance(row, dict) and row.get("channel") == channel
                            for row in ticket.get("streams", [])) for ticket in tickets), default=0)
        heavy = tool_name in ("run_workflow", "swarm") or not _native_readonly(args) or projected_count >= _heavy_min_streams()
        if heavy and projected_channel_count > capacity:
            return (
                "ask",
                f"【user-guard 同端可写编排确认】代理自主请求启动 `{tool_name}`（未检测到用户显式原生斜杠命令或有效票据）。"
                "请确认是否放行本次同端执行（项目外文件写边界仍全程生效；跨客户端重负载请改用 `cae_harness.py plan`）。",
            )
        if not duplicate:
            state["count"] = admitted_count
            state.setdefault("channel_counts", {})[channel] = admitted_channel_count
            if identity:
                state.setdefault("calls", []).append(identity)
            user_words.atomic_write_json(file, state)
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
    if not ext_target or ext_target.startswith("<"):
        return None
    non_lease_keywords = (
        "删除", "移动", "重命名", "Delete File", "Move to", "worktree",
        "未解析", "动态", "超出", "编码命令", "创建链接", "Shell ", "创建或写入文件/目录",
    )
    if any(kw in action_desc for kw in non_lease_keywords):
        return None
    expanded = _host_path_string(ext_target, base_dir=base_cwd, from_shell=False)
    if not expanded or _has_unexpanded_dynamic_var(expanded):
        return None
    cand = Path(expanded)
    if not cand.is_absolute():
        if not base_cwd:
            return None
        base_exp = _host_path_string(base_cwd, from_shell=False)
        if not base_exp:
            return None
        cand = Path(base_exp) / cand
    parent_dir = cand.parent
    try:
        if not parent_dir.is_dir() or is_reparse_or_link(parent_dir):
            return None
        resolved_parent = parent_dir.resolve()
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
        patch_keys += ("input", "command", "cmd")
    elif tool_name == "run_workflow":
        summary = str(args.get("Description") or args.get("description") or "").strip()
        hit = _detect_workflow_external_mutation(
            args, str(boundary_payload.get("cwd") or display.split(",")[0].strip()),
            base_cwd, boundary_payload.get("workspacePaths") or [], allowed, resolved, allow_temp,
        )
        return [hit] if hit else [], summary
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


def _native_boundary_response(hit, display, summary, sid, logs_dir, client):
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
        reason += "Codex PreToolUse 不支持交互 ask 弹窗，按 R4 以 deny 安全阻断；确需改动项目外路径请先由用户明确授权。"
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


def _pre_tool_use(payload, boundary_payload, client, tool_name, display_tool, raw_input, state_dir, logs_dir):
    native = client != "antigravity"
    args = raw_input if isinstance(raw_input, dict) else {}
    cwd = boundary_payload.get("cwd")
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
        result = _pre_tool_with_boundary(payload, boundary_payload, client, tool_name, display_tool, raw_input, state_dir, logs_dir)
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


def _pre_tool_with_boundary(payload, boundary_payload, client, tool_name, display_tool, raw_input, state_dir, logs_dir):
    """统一执行静态核验、会话事务和宿主响应转换。"""
    _sync_status_tunables()
    native = client != "antigravity"
    sid_key, trace_key = ("session_id", "transcript_path") if native else ("conversationId", "transcriptPath")
    sid = str(payload.get(sid_key) or "unknown_session").strip()
    trace = payload.get(trace_key)
    args = raw_input if isinstance(raw_input, dict) else {}
    command = _pre_tool_command(tool_name, args, native=native)
    context = _collect_boundary_context(boundary_payload, state_dir, logs_dir)
    _, roots, _, display, base_cwd = context

    def respond(decision, reason):
        if not native:
            return {"decision": decision, "reason": reason}
        return _claude_permission("deny" if client == "codex" and decision == "ask" else decision, reason)

    def boundary_response(hit):
        if native:
            return _native_boundary_response(hit, display, summary, sid, logs_dir, client)
        return _build_boundary_violation_response(display_tool, hit[0], hit[1], display, sid,
                                                  tool_summary=summary, snippet=hit[2])

    if native:
        readonly = _native_readonly_violation(payload, tool_name, args, command, base_cwd, sid, logs_dir, client)
        if readonly:
            return readonly

    hits, summary = _check_tool_boundary(
        tool_name, display_tool, args, raw_input, command, boundary_payload, context, native=native,
    )
    if hits or not context[0]:
        policy_dir = roots.human_policy_dir or _normalize_cross_env_lexical(str(_core.human_locks_path().parent))
        if not context[0] or (command and not (client == "codex" or _is_headless_subtask())):
            focused = ([policy_dir], _BoundaryRoots([], set(), policy_dir, True), [], display, base_cwd)
            policy_hits, _ = _check_tool_boundary(
                tool_name, display_tool, args, raw_input, command, boundary_payload, focused, native=native,
            )
        else:
            policy_hits = []
        if any(_policy_target(target, base_cwd, policy_dir) for _, target, _ in hits + policy_hits):
            return respond("deny", "【user-guard 人工硬锁】策略目录仅限管理员在代理之外维护")
    if any(hit[1] == "<BARE_HEADLESS_CLI>" for hit in hits):
        return respond("deny", _BARE_HEADLESS_REASON)
    if hits and (_is_headless_subtask() or client == "codex"):
        return boundary_response(hits[0])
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
            for action, target, snippet in hits:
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
                    return _claude_check_polling(tool_name, args, sid, base_cwd, state_dir, logs_dir, client=client)
                projects = payload.get("workspacePaths")
                workspace_paths = projects if isinstance(projects, list) else []
                return _check_polling_locked(tool_name, args, sid, base_cwd, workspace_paths, trace, state_dir, logs_dir)
            except (OSError, ValueError) as exc:
                log_event("PreToolUse:poll_state_error", sid, f"轮询状态未更新（{exc}）", logs_dir, client=client)
                return allow
    except Exception as exc:
        with contextlib.suppress(OSError, ValueError):
            log_event("PreToolUse:state_error", sid, f"工具门禁状态未更新（{exc}）", logs_dir, client=client)
        return respond("deny", "【user-guard】无法核实工具门禁会话状态，请重试该工具。")


def handle_claude_pre_tool_use(payload: Dict[str, Any], state_dir: Optional[Path] = None,
                               logs_dir: Optional[Path] = None) -> Dict[str, Any]:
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
        "transcriptPath": payload.get("transcript_path"),
        "toolCall": {"name": "run_command", "args": {"Cwd": args.get("workdir") or args.get("Cwd") or args.get("cwd")}},
    }
    return _pre_tool_use(payload, boundary_payload, client, tool_name, tool_name, raw_input, state_dir, logs_dir)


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

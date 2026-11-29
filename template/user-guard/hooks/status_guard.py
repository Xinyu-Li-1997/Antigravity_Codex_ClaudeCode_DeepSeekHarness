# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
status_guard.py - PreToolUse 项目目录写边界、长会话收尾限制与重复读取日志拦截钩子 (user-guard)

主要职责：
1. 项目目录外文件改动拦截（对应全局规则 R4）：
   - 检查 write_file / edit_file 及跨端文件编辑工具对当前项目根目录以外路径的写入；
   - 解析内联 Python AST 语法树与 Shell 命令子句，拦截向项目目录外创建 git worktree（如 ../.codex-worktrees）、增删改外部文件或运行全局配置同步（区分只读打开、容器 .copy()、文档字符串与外部工具调用，避免误报）；
   - 自动放行操作系统标准临时目录、当前客户端会话记录与制品目录（brain / plugin_data / memories / sessions 等）、标准缓存目录（~/.cache）以及 Windows 与 WSL 指向同一项目的挂载路径；
   - 交互式主会话遇到项目外写操作时返回 force_ask / ask，列出任务意图、写删动作、外部目标路径与触发语句请用户确认；后台无头子进程（CAE_HARNESS_DEPTH >= 1）直接返回 deny。
2. 长会话收尾阶段限制（配合 handoff_gate.py）：
   - 在 drain / freeze 阶段拦截新开子代理、后台任务编排、图片读取与 git push，按剩余动作次数限制修改与执行，同时放行只读核对、交接文档编写和本地 git add / git commit。
3. 重复读取未变化日志拦截（配合客户端 Reactive Wakeup 唤醒机制）：
   - 对日志文件或任务输出的读取按文件大小、修改时间及行号范围记录指纹，阻止在同一文件未发生变化时原地重复读取相同区间；文件追加新内容或翻页读取其他区间时正常放行。
"""

# ① 常量、阈值与宿主依赖

import argparse
import ast
import base64
import binascii
import contextlib
import hashlib
import itertools
import importlib.util
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Dict, List, Optional, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOKS_DIR))
import handoff_gate  # noqa: E402
import user_words  # noqa: E402
from _lib.fs_safety import is_reparse_or_link  # noqa: E402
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
    r"\bpython[0-9.]*(?:\.exe)?\b[^\r\n]*<<-?\s*['\"]?([A-Za-z0-9_]+)['\"]?\r?\n([\s\S]*?)\r?\n\1(?=\r?\n|$)",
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
_APPLY_PATCH_HEADER_RE = re.compile(r"^\*\*\* (Add File|Update File|Delete File|Move to): (.+)$", re.MULTILINE)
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
            raw_target, is_subsystem_cmd, param_sig = parse_run_command_evidence(cmd_line)
            if not raw_target:
                return {"decision": "allow"}

        # Windows 宿主下通过 wsl/ssh/docker 访问子系统内部 POSIX 路径（宿主不可见）时豁免防死锁
        cleaned_raw = raw_target.strip().strip("\"'")
        is_posix_style_on_win = os.name == "nt" and cleaned_raw.startswith("/") and not cleaned_raw.startswith("//")
        target_path = resolve_target_path(raw_target, cwd, workspace_paths)

        if (is_subsystem_cmd or is_posix_style_on_win) and not target_path.exists():
            return {"decision": "allow"}

        # 豁免插件自身的状态与日志目录，绝不自我拦截
        if _is_inside_dir(target_path, state_dir) or _is_inside_dir(target_path, logs_dir):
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
    """在 Windows 下将已存在前缀中的 NTFS 8.3 短文件名还原为长文件名，不跟随软链接或目录联接。"""
    if os.name != "nt" or _WIN_GET_LONG_PATH is None or "~" not in win_path:
        return win_path
    try:
        cur = Path(win_path)
        tail: List[str] = []
        while True:
            cur_str = str(cur)
            buf = ctypes.create_unicode_buffer(max(len(cur_str) + 256, 512))
            length = _WIN_GET_LONG_PATH(cur_str, buf, len(buf))
            if length >= len(buf):
                buf = ctypes.create_unicode_buffer(length)
                length = _WIN_GET_LONG_PATH(cur_str, buf, length)
            if length:
                res = Path(buf.value)
                for part in reversed(tail):
                    res = res / part
                return str(res)
            if cur.parent == cur:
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


def _collect_boundary_context(
    payload: Dict[str, Any],
    state_dir: Path,
    logs_dir: Path,
) -> Tuple[List[str], List[str], List[str], str, Optional[str]]:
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
        return [], [], [], "", cwd_raw or None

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
    internal_raw: List[str] = [
        str(state_dir),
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
            "projects", "todos", "session-env", "statsig", "telemetry", "hooks/state", "hooks/logs",
        ))
    for host in ("antigravity", "antigravity-cli", "antigravity-ide"):
        internal_raw.extend(str(gemini_home / host / name) for name in (
            "brain", "plugin_data", "conversations", "annotations", "knowledge", "scratch",
            "sidecar_data", "cache", "log", "logs",
        ))
    internal_raw.extend(str(gemini_home / name) for name in ("logs", "sandbox"))
    if not workspace_in_os_temp:
        internal_raw.append(tempfile.gettempdir())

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
        elif rk and (rk == nk or item in (str(state_dir), str(logs_dir), tempfile.gettempdir())):
            allowed_resolved_keys.append(rk)
        else:
            # 缓存、轨迹等目录只有物理位置与登记的标准目录一致时才适用例外。
            continue
        if nk and nk not in allowed_norm_keys:
            allowed_norm_keys.append(nk)
        if (item in raw_projects or item in (str(state_dir), str(logs_dir), tempfile.gettempdir())) and rk:
            allowed_norm_keys.append(rk)

    project_display = ", ".join(raw_projects)
    return project_norm_keys, allowed_norm_keys, allowed_resolved_keys, project_display, base_cwd


_decode_ansi_c_quotes = _shell_lex.decode_ansi_c_quotes


_unquote_shell_word = _shell_lex.unquote_shell_word


def _is_write_target_allowed(
    raw_target: str,
    base_cwd: Optional[str],
    allowed_norm_keys: List[str],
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
    expanded_check = _expand_host_vars(cleaned, base_cwd=base_cwd, from_shell=from_shell)
    if _has_unexpanded_dynamic_var(
        expanded_check, is_cmd_or_win=(wsl_distribution is not None)
    ):
        return False

    msys_kw = {"msys_shell": True} if msys_shell else {}
    lex_key = _normalize_cross_env_lexical(cleaned, base_cwd, from_shell=from_shell, **msys_kw)
    if not lex_key:
        return True
    if not any(_is_under_norm_key(lex_key, rk) for rk in allowed_norm_keys):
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
    masked = _SH_HEREDOC_PY_RE.sub(lambda m_hd: _alloc_marker(m_hd.group(2)), masked)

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


def _copy_ast_bindings(bindings):
    memo = {}

    def copy_value(value):
        if isinstance(value, _AstDict):
            if value not in memo:
                memo[value] = _AstDict(uncertain=value.uncertain)
                memo[value].fields = {key: frozenset(copy_value(v) for v in values) for key, values in value.fields.items()}
            return memo[value]
        return value

    return {key: frozenset(copy_value(value) for value in _ast_values(values)) for key, values in bindings.items()}


def _ast_resolve_cwd(value, base):
    normalized = _normalize_cross_env_lexical(value, base)
    resolved = _resolve_nearest_existing(normalized, None)
    return str(resolved) if resolved is not None else normalized


def _ast_values(value):
    return value if isinstance(value, frozenset) else frozenset((value,))


def _ast_product(parts, combine):
    if not parts or any(_AST_DYNAMIC in part for part in parts):
        return frozenset((_AST_DYNAMIC,))
    result = set()
    for values in itertools.product(*parts):
        if not all(isinstance(value, str) for value in values):
            return frozenset((_AST_DYNAMIC,))
        combined = combine(values)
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


def _eval_ast_path_candidates(node, bindings):
    """保留全部候选绑定；表达式存在但无法求值时显式返回未知值。"""
    dynamic = frozenset((_AST_DYNAMIC,))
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
            owners = _eval_ast_path_candidates(node.value, bindings)
            if any(isinstance(owner, _AstModule) and owner.name == "sys" for owner in owners):
                return frozenset((sys.executable,))
        if node.attr == "O_RDONLY":
            if isinstance(node.value, ast.Name) and node.value.id == "os" and "os" not in bindings:
                return frozenset((0,))
            owners = _eval_ast_path_candidates(node.value, bindings)
            if any(isinstance(owner, _AstModule) and owner.name == "os" for owner in owners):
                return frozenset((0,))
        owners = _eval_ast_path_candidates(node.value, bindings)
        if node.attr in ("name", "stem") and owners and all(isinstance(o, str) for o in owners):
            return frozenset((_AstSafeSegment("__ast_safe_seg__"),))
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
        parts = [_eval_ast_path_candidates(elt, bindings) for elt in node.elts]
        if any(_AST_DYNAMIC in part for part in parts):
            return dynamic
        values = set()
        for items in itertools.product(*parts):
            values.add(items)
            if len(values) >= _AST_MAX_CANDIDATES:
                return dynamic
        return frozenset(values)
    if isinstance(node, ast.NamedExpr):
        return _eval_ast_path_candidates(node.value, bindings)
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
                if fmt_spec is None:
                    parts.append(dynamic)
                    continue
                formatted = set()
                for cand_val in _eval_ast_path_candidates(part.value, bindings):
                    if isinstance(cand_val, _AstSafeSegment) and _is_safe_segment_literal(fmt_spec or "s"):
                        formatted.add(_AstSafeSegment("__ast_safe_seg__"))
                    elif isinstance(cand_val, (str, int)) and not isinstance(cand_val, bool):
                        try:
                            formatted.add(format(cand_val, fmt_spec) if fmt_spec else str(cand_val))
                        except (ValueError, TypeError):
                            formatted.add(_AST_DYNAMIC)
                    else:
                        formatted.add(_AST_DYNAMIC)
                parts.append(frozenset(formatted) or dynamic)
            else:
                parts.append(_eval_ast_path_candidates(part, bindings))
        joined = _ast_product(parts, lambda values: "".join(values))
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
        return _eval_ast_path_candidates(node.body, bindings) | _eval_ast_path_candidates(node.orelse, bindings)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
        left, right = (_eval_ast_path_candidates(expr, bindings) for expr in (node.left, node.right))
        if isinstance(node.op, ast.Add):
            return _ast_product([left, right], lambda values: "".join(values))
        # 绝对右操作数覆盖左操作数；未知值始终传播。
        return _ast_product([left, right], lambda values: _join_ast_path_parts(list(values)))
    if isinstance(node, ast.Dict):
        states = [_AstDict()]
        for key, value in zip(node.keys, node.values):
            values = _eval_ast_path_candidates(value, bindings)
            if key is None:
                expanded = []
                for state in states:
                    for other in values:
                        if isinstance(other, _AstDict):
                            expanded.append(_AstDict({**state.fields, **other.fields}, state.uncertain or other.uncertain))
                        else:
                            expanded.append(_AstDict(dict(state.fields), True))
                states = expanded
            elif isinstance(key, ast.Constant) and isinstance(key.value, str):
                for state in states:
                    state.fields[key.value] = values  # Python 重复键由后值覆盖。
            else:
                for state in states:
                    state.uncertain = True
            if len(states) > _AST_MAX_CANDIDATES:
                return dynamic
        return frozenset(states)
    if isinstance(node, ast.Subscript):
        keys = _eval_ast_path_candidates(node.slice, bindings)
        result = set()
        for value in _eval_ast_path_candidates(node.value, bindings):
            for key in keys:
                if isinstance(value, _AstDict) and not value.uncertain:
                    result.update(value.fields.get(key, dynamic))
                elif isinstance(value, tuple):
                    if isinstance(key, int) and not isinstance(key, bool):
                        result.add(value[key] if -len(value) <= key < len(value) else _AST_DYNAMIC)
                    else:
                        result.update(value or dynamic)
                else:
                    result.update(dynamic)
        return frozenset(result) or dynamic
    if isinstance(node, ast.Call):
        fn_cands = _eval_ast_path_candidates(node.func, bindings)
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
            owners = _eval_ast_path_candidates(node.args[0], bindings)
            attrs = _eval_ast_path_candidates(node.args[1], bindings)
            resolved_attrs = set()
            for owner in owners:
                for attr in attrs:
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
            bases = _eval_ast_path_candidates(node.func.value, bindings)
            if name == "iterdir" and not node.args:
                return frozenset(_AstSubtree(b) if isinstance(b, str) and not isinstance(b, _AstSafeSegment) else _AST_DYNAMIC for b in bases)
            if name in ("glob", "rglob") and len(node.args) == 1:
                pats = _eval_ast_path_candidates(node.args[0], bindings)
                if pats and all(isinstance(pt, str) and _is_safe_rel_glob(pt) for pt in pats):
                    return frozenset(_AstSubtree(b) if isinstance(b, str) and not isinstance(b, _AstSafeSegment) else _AST_DYNAMIC for b in bases)
        if name == "join" and isinstance(node.func, ast.Attribute):
            seps = _eval_ast_path_candidates(node.func.value, bindings)
            if seps and all(type(s) is str for s in seps):
                if len(node.args) != 1 or node.keywords or _ast_has_unpacking(node):
                    return dynamic
                seqs = _eval_ast_path_candidates(node.args[0], bindings)
                if seqs and all(isinstance(seq, tuple) and all(type(item) is str for item in seq) for seq in seqs):
                    joined_vals = set()
                    for sep in seps:
                        for seq in seqs:
                            joined_vals.add(sep.join(seq))
                            if len(joined_vals) > _AST_MAX_CANDIDATES:
                                return dynamic
                    return frozenset(joined_vals) or dynamic
                return dynamic
        if name in ("Path", "PurePath", "WindowsPath", "PosixPath", "expanduser", "abspath", "realpath", "resolve", "join", "joinpath", "str"):
            parts = [_eval_ast_path_candidates(arg, bindings) for arg in node.args]
            is_path_ctor = name in ("Path", "PurePath", "WindowsPath", "PosixPath")
            if name in ("joinpath", "expanduser", "resolve") or (not node.args and isinstance(node.func, ast.Attribute) and not is_path_ctor):
                parts.insert(0, _eval_ast_path_candidates(node.func.value, bindings))
            if not parts and is_path_ctor:
                return frozenset((".",))
            return _ast_product(parts, lambda values: _join_ast_path_parts(list(values)))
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
                    container.fields[next(iter(keys))] = value
                else:
                    container.uncertain = True


_AST_MAX_DICT_KEYS = 64
_AST_MAX_MERGE_DEPTH = 6
_AST_MAX_VISITED_NODES = 16000
_AST_MAX_SCAN_SEC = 2.5


class _AstScanBudgetExceeded(RuntimeError):
    pass


def _merge_ast_value_sets(value_sets, depth: int = 0):
    """保守合并多分支候选值集合：所有 _AstDict 按键归并为单一字典，杜绝跨分支 4^k 指数膨胀。"""
    dicts = []
    scalars = set()
    for vs in value_sets:
        for item in _ast_values(vs):
            if isinstance(item, _AstDict):
                dicts.append(item)
            else:
                scalars.add(item)
    if len(scalars) > _AST_MAX_CANDIDATES:
        scalars = {_AST_DYNAMIC}
    if dicts:
        if depth >= _AST_MAX_MERGE_DEPTH:
            scalars.add(_AST_DYNAMIC)
        elif len(dicts) == 1:
            scalars.add(dicts[0])
        else:
            uncertain = any(d.uncertain for d in dicts)
            all_keys = set().union(*(d.fields.keys() for d in dicts))
            if uncertain or len(all_keys) > _AST_MAX_DICT_KEYS:
                scalars.add(_AstDict(uncertain=True))
            else:
                merged_fields = {}
                dyn = frozenset((_AST_DYNAMIC,))
                for field_key in all_keys:
                    merged_fields[field_key] = _merge_ast_value_sets(
                        (d.fields.get(field_key, dyn) for d in dicts),
                        depth=depth + 1,
                    )
                scalars.add(_AstDict(merged_fields, uncertain=False))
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


def _merge_ast_bindings(bindings, alternatives):
    dyn = frozenset((_AST_DYNAMIC,))
    for key in set().union(*(set(state) for state in alternatives)):
        bindings[key] = _merge_ast_value_sets(
            (state.get(key, dyn) for state in alternatives),
            depth=0,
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


def _ast_arg_blocks_pure_skip(val) -> bool:
    if isinstance(val, (_AstCallable, _AstClass, _AstBoundMethod, _AstDict)):
        return True
    if isinstance(val, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        return not getattr(val, "_guard_pure_readonly", False)
    if isinstance(val, tuple):
        return any(_ast_arg_blocks_pure_skip(item) for item in val)
    return False


def _iter_ast_calls_in_order(node, bindings, active=(), budget=None, tree_ctx=None, enclosing_params=frozenset()):
    """按求值顺序遍历；分支保守合并，纯只读函数跳过调用点重复展开，其余函数按实参重新审查。"""
    if budget is None:
        budget = [0, time.monotonic() + _AST_MAX_SCAN_SEC]
    if tree_ctx is None:
        tree_ctx = _collect_ast_tree_ctx(node)
    budget[0] += 1
    if budget[0] > _AST_MAX_VISITED_NODES or ((budget[0] & 0xFF) == 0 and time.monotonic() > budget[1]):
        raise _AstScanBudgetExceeded()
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
        node._guard_defaults = {arg.arg: _eval_ast_path_candidates(value, bindings)
                                for arg, value in zip((list(node.args.posonlyargs) + list(node.args.args))[-len(node.args.defaults):], node.args.defaults)}
        node._guard_defaults.update({arg.arg: _eval_ast_path_candidates(value, bindings)
                                    for arg, value in zip(node.args.kwonlyargs, node.args.kw_defaults) if value is not None})
        node._guard_globals = frozenset(
            name for sub in ast.walk(node) if isinstance(sub, (ast.Global, ast.Nonlocal)) for name in sub.names
        )
        if not isinstance(node, ast.Lambda):
            bindings[node.name] = frozenset((node,))
        # 定义时检查已知危险路径；未知形参留待调用点叠加实参后核验。
        node._guard_pure_readonly = False
        local = _copy_ast_bindings(bindings)
        local[_AST_DEFINITION] = frozenset((True,))
        for arg in params:
            local[arg.arg] = node._guard_defaults.get(arg.arg, frozenset((_AST_DYNAMIC,)))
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
        local = _copy_ast_bindings(bindings)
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
        local = _copy_ast_bindings(bindings)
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
        alternatives = [] if exhaustive_if else [_copy_ast_bindings(bindings)]
        loop_elems = _ast_loop_elem_candidates(node.iter, bindings) if isinstance(node, (ast.For, ast.AsyncFor)) else None
        for branch in branches:
            local = _copy_ast_bindings(bindings)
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
        _merge_ast_bindings(bindings, alternatives)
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
            local = _copy_ast_bindings(bindings)
            local.pop(_AST_DEFINITION, None)
            params = list(function.args.posonlyargs) + list(function.args.args)
            for arg in params + list(function.args.kwonlyargs):
                local[arg.arg] = function._guard_defaults.get(arg.arg, frozenset((_AST_DYNAMIC,)))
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
                esc_local = _copy_ast_bindings(bindings)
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
                                resolved = _ast_product([cwds, specified], lambda parts: _ast_resolve_cwd(parts[1], parts[0])) if specified else frozenset()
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
        except _AstScanBudgetExceeded:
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
    """仅展开静态确定的序列与字典；未知解包不能覆盖已知安全实参而获准。"""
    positions = [()]
    for arg in node.args:
        if isinstance(arg, ast.Starred):
            expanded = _eval_ast_path_candidates(arg.value, bindings)
            if any(not isinstance(value, tuple) for value in expanded):
                return None
            positions = [prev + tuple(_ast_values(item) for item in value) for prev in positions for value in expanded]
        else:
            values = _eval_ast_path_candidates(arg, bindings)
            positions = [prev + (values,) for prev in positions]
        if len(positions) > _AST_MAX_CANDIDATES:
            return None
    fields = _eval_ast_path_candidates(ast.Dict(
        keys=[ast.Constant(value=kw.arg) if kw.arg is not None else None for kw in node.keywords],
        values=[kw.value for kw in node.keywords],
    ), bindings)
    if any(not isinstance(value, _AstDict) or value.uncertain for value in fields):
        return None
    if len(positions) * len(fields) > _AST_MAX_CANDIDATES:
        return None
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


def _validate_patch_text_boundary(
    patch_str: str,
    label_name: str,
    base_cwd: Optional[str],
    allowed: List[str],
    resolved: List[str],
    allow_temp: bool,
) -> Optional[Tuple[str, str, str]]:
    edits = _APPLY_PATCH_HEADER_RE.findall(patch_str)
    if not edits:
        return (
            f"{label_name} 未解析标准补丁头",
            "<UNPARSED_PATCH>",
            _compact_snippet(patch_str) if patch_str.strip() else "<EMPTY_PATCH>",
        )
    for op, raw_p in edits:
        cand_p = raw_p.strip()
        if not cand_p or not _is_write_target_allowed(cand_p, base_cwd, allowed, resolved, allow_temp, from_shell=False):
            return (f"{label_name} ({op})", cand_p or "<EMPTY_PATCH_PATH>", f"*** {op}: {cand_p}")
    return None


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
                    if tname not in (*FILE_MUTATION_TOOLS, "apply_patch", "run_command", "run_workflow"):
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
                                phit = _validate_patch_text_boundary(
                                    pval, f"call_tool({raw_name})", base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp
                                )
                                if phit:
                                    return f"动态工作流 {phit[0]}", phit[1], phit[2]
                            continue
                        cwds = _ast_dict_field(fields, ("Cwd", "cwd"), bindings.get(_AST_CWD, base_cwd or ""))
                        if _bad(cwds):
                            return f"动态工作流 call_tool({raw_name}) 指定项目外或动态 Cwd", _format_ast_candidates(cwds), snippet
                        resolved_cwds = _ast_product(
                            [_ast_values(bindings.get(_AST_CWD, base_cwd or "")), cwds],
                            lambda parts: _ast_resolve_cwd(parts[1], parts[0]),
                        )
                        for cwd in resolved_cwds:
                            if not isinstance(cwd, str):
                                if _AST_DEFINITION in bindings:
                                    continue
                                return "动态工作流工作目录无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                            if tname == "run_command":
                                commands = _ast_dict_field(fields, ("CommandLine", "command_line", "command"))
                                for command in commands:
                                    if not isinstance(command, str):
                                        return "动态工作流 run_command 命令无法静态确定", "<DYNAMIC_UNRESOLVED>", snippet
                                    hit = _detect_command_external_mutation(
                                        command, cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, depth=depth + 1
                                    )
                                    if hit:
                                        return f"动态工作流 call_tool(run_command): {hit[0]}", hit[1], hit[2]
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
    except _AstScanBudgetExceeded:
        return "动态工作流静态审查超出预算上限", "<AST_BUDGET_LIMIT>", _compact_snippet(py_code)
    return None


def _is_trusted_readonly_skill_root(target_path: Path) -> bool:
    gemini_home = Path.home() / ".gemini"
    skill_roots = (
        gemini_home / "antigravity" / "builtin" / "skills",
        gemini_home / "antigravity" / "builtin" / "plugins",
        gemini_home / "antigravity" / "skills",
        gemini_home / "antigravity" / "plugins",
        gemini_home / "config" / "skills",
        gemini_home / "config" / "plugins",
    )
    return any(_is_inside_dir(target_path, root) for root in skill_roots if root.exists())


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


_INVALID_ENCODED_SENTINEL = "\x00__INVALID_ENCODED_COMMAND__"
_INLINE_PY_MARKER_RE = re.compile(r"__INLINE_PY_(\d+)__")


_SHELL_BIN_PREFIX_RE = r"""(?:"[^"\r\n]*[\\/]|'[^'\r\n]*[\\/]|[^\s"';|&()]+[\\/]|["'])?"""


def _read_unquoted_shell_word(text: str, start_idx: int) -> Optional[Tuple[str, int]]:
    """读取首个非空白 Shell 词元（兼容拼接引号与反斜杠转义），返回 (unquoted_word, end_idx)。"""
    n = len(text)
    idx = start_idx
    while idx < n and text[idx] in " \t":
        idx += 1
    if idx >= n or text[idx] in "\r\n;|&<>()":
        return None
    word_start = idx
    while idx < n and text[idx] not in " \t\r\n;|&<>()":
        if text[idx : idx + 2] == "$'":
            ansi = _decode_ansi_c_quotes(text, idx)
            if ansi is None:
                return None
            idx = ansi[1]
            continue
        if text[idx] in ("'", '"'):
            q = _read_quoted_arg(text, idx)
            if q is None:
                return None
            idx = q[1]
            continue
        if text[idx] == "\\" and idx + 1 < n:
            idx += 2
            continue
        idx += 1
    if idx <= word_start:
        return None
    return _unquote_shell_word(text[word_start:idx]), idx


def _unwrap_shell_script_with_tail(cmd: str) -> Optional[Tuple[str, str]]:
    """提取壳包装的内层脚本及外层同子句尾随部分（重定向或位置参数），返回 (inner_script, outer_tail)。"""
    lead_prefix = (
        r"^\s*(?:&\s+)?(?:[A-Za-z_]\w*=\S+\s+)*"
        r"(?:(?:eval|exec)\b(?:\s+(?:-[cl]|-a\s+\S+|--))*\s+)*"
        rf"""(?:{_SHELL_BIN_PREFIX_RE}wsl(?:\.exe)?["']?\b(?:\s+(?:-(?:d|u)|--(?:distribution|user|cd))\s+(?:"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|\S+)|\s+(?:--|-e|--exec|-[A-Za-z]+))*\s+)?"""
    )
    _ps_enc_sw = r"(?:ec|e(?:n(?:c(?:o(?:d(?:e(?:d(?:c(?:o(?:m(?:m(?:a(?:n(?:d)?)?)?)?)?)?)?)?)?)?)?)?)?)"
    _ps_cmd_sw = r"c(?:o(?:m(?:m(?:a(?:n(?:d)?)?)?)?)?)?"
    m_enc = re.match(
        lead_prefix
        + rf"""{_SHELL_BIN_PREFIX_RE}(?:pwsh(?:\.exe)?|powershell(?:\.exe)?)\b["']?"""
        + rf"(?:\s+(?:-(?:ExecutionPolicy|ep|WindowStyle|w|InputFormat|OutputFormat|ConfigurationName|WorkingDirectory|Version|v)\s+\S+|-(?!{_ps_enc_sw}\b)[A-Za-z]+))*"
        + rf"""\s+["']?-{_ps_enc_sw}["']?(?:\s+|$)""",
        cmd,
        re.IGNORECASE,
    )
    if m_enc:
        rest = cmd[m_enc.end() :].strip()
        if not rest:
            return _INVALID_ENCODED_SENTINEL, ""
        if rest[0] in ("'", '"') or rest.startswith("$'"):
            q_enc = _read_quoted_arg(rest, 0)
            if not q_enc:
                return _INVALID_ENCODED_SENTINEL, ""
            raw_b64_seg = rest[: q_enc[1]]
            b64_raw = q_enc[0].strip()
            enc_tail = rest[q_enc[1] :].strip()
        else:
            m_b64 = re.match(r"^([^\s;|&<>()]+)(.*)$", rest, re.DOTALL)
            if not m_b64:
                return _INVALID_ENCODED_SENTINEL, ""
            raw_b64_seg = m_b64.group(1)
            b64_raw = raw_b64_seg.strip()
            enc_tail = m_b64.group(2).strip()
        if enc_tail:
            if enc_tail.startswith((";", "|")) or (enc_tail.startswith("&") and not enc_tail.startswith("&>")):
                return None
            if len(_split_shell_clauses("true " + enc_tail)) > 1:
                return None
        if (
            not b64_raw
            or "$" in b64_raw
            or (not raw_b64_seg.startswith("'") and "$" in raw_b64_seg)
            or _has_unexpanded_dynamic_var(b64_raw, is_cmd_or_win=True)
        ):
            return _INVALID_ENCODED_SENTINEL, ""
        try:
            raw_bytes = base64.b64decode(b64_raw, validate=True)
            if not raw_bytes or len(raw_bytes) % 2 != 0:
                return _INVALID_ENCODED_SENTINEL, ""
            decoded = raw_bytes.decode("utf-16-le")
            if not decoded.strip() or "\x00" in decoded:
                return _INVALID_ENCODED_SENTINEL, ""
            return decoded, enc_tail
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return _INVALID_ENCODED_SENTINEL, ""

    _posix_sh_opts = r"(?:\s+(?:--[a-z-]+\b|[+-][oO]\s+\S+|-[A-Za-z]*[oO]\b\s+\S+|-(?![A-Za-z]*c\b)[A-Za-z]+|\+[A-Za-z]+))*"
    _ps_sh_opts = (
        rf"(?:\s+(?:-(?:ExecutionPolicy|ep|WindowStyle|w|InputFormat|OutputFormat|ConfigurationName|WorkingDirectory|Version|v)\s+\S+"
        rf"|-(?!(?:[A-Za-z]*c|{_ps_cmd_sw})\b)[A-Za-z]+))*"
    )
    _cmd_sh_opts = r"(?:\s+/(?![ck]\b)[A-Za-z](?::[A-Za-z]+)?)*"
    m = re.match(
        lead_prefix
        + rf"""{_SHELL_BIN_PREFIX_RE}(?:"""
        + rf"""(?P<sh_posix>bash|sh|zsh)\b["']?{_posix_sh_opts}\s+(?P<sw_posix>["']?-[A-Za-z]*c["']?)"""
        + rf"""|(?P<sh_ps>pwsh(?:\.exe)?|powershell(?:\.exe)?)\b["']?{_ps_sh_opts}\s+(?P<sw_ps>["']?-(?:{_ps_cmd_sw})["']?)"""
        + rf"""|(?P<sh_cmd>cmd(?:\.exe)?)\b["']?{_cmd_sh_opts}\s+(?P<sw_cmd>["']?/[ck]["']?)"""
        + r""")\s+""",
        cmd,
        re.IGNORECASE,
    )
    if not m:
        return None
    sh_raw = m.group("sh_posix") or m.group("sh_ps") or m.group("sh_cmd") or ""
    sw_raw = m.group("sw_posix") or m.group("sw_ps") or m.group("sw_cmd") or ""
    sh_low = sh_raw.lower().removesuffix(".exe")
    sw_low = sw_raw.strip("\"'").lower()
    if sh_low in ("bash", "sh", "zsh") and not re.fullmatch(r"-[a-z]*c", sw_low):
        return None
    if sh_low in ("pwsh", "powershell") and not (sw_low.startswith("-c") and "-command".startswith(sw_low)):
        return None
    if sh_low == "cmd" and sw_low not in ("/c", "/k"):
        return None

    arg_idx = m.end()
    while arg_idx < len(cmd) and cmd[arg_idx] in " \t":
        arg_idx += 1
    if arg_idx >= len(cmd):
        return None

    q_res = _read_quoted_arg(cmd, arg_idx)
    if q_res is None:
        if sh_low in ("pwsh", "powershell", "cmd"):
            rest = cmd[arg_idx:].strip()
            return (rest, "") if rest else None
        word_res = _read_unquoted_shell_word(cmd, arg_idx)
        if word_res is None:
            return None
        first_word, end_w = word_res
        tail = cmd[end_w:].strip()
        if tail:
            if tail.startswith((";", "|")) or (tail.startswith("&") and not tail.startswith("&>")):
                return None
            if len(_split_shell_clauses("true " + tail)) > 1:
                return None
        return (first_word, tail) if first_word else None

    inner_parts = [q_res[0]]
    end_q = q_res[1]
    while end_q < len(cmd) and cmd[end_q] not in " \t\r\n;|&<>()":
        nxt_q = _read_quoted_arg(cmd, end_q)
        if nxt_q is not None:
            inner_parts.append(nxt_q[0])
            end_q = nxt_q[1]
            continue
        if cmd[end_q] == "\\" and end_q + 1 < len(cmd):
            inner_parts.append(cmd[end_q + 1])
            end_q += 2
            continue
        inner_parts.append(cmd[end_q])
        end_q += 1
    tail = cmd[end_q:].strip()
    if tail:
        if tail.startswith((";", "|")) or (tail.startswith("&") and not tail.startswith("&>")):
            return None
        if len(_split_shell_clauses("true " + tail)) > 1:
            return None
    return "".join(inner_parts), tail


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
    if re.match(r"^[A-Za-z]:", s) or s.startswith(("\\\\", "//", "~", "..", "$HOME", "${HOME}", "$env:", "%")):
        return True
    if s.startswith("/") and not re.fullmatch(r"/[A-Za-z0-9?]", s):
        return True
    return False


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
            tail_hit = _detect_command_external_mutation(
                "true " + outer_tail, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp,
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

    # 2. 专项拦截: 执行生产级全局安装脚本 (默认改写四端全局配置或 ~/.cc-switch)
    for m_inst in (_INSTALLER_INVOKE_RE.finditer(shell_masked) if "install." in shell_masked.casefold() else ()):
        if _pos_inside_quotes(shell_masked, m_inst.start()):
            continue
        prefix_seg = shell_masked[m_inst.start():m_inst.start(1)]
        if re.search(r"(?:^|\s)-m\s+py_compile\b", prefix_seg, re.IGNORECASE):
            continue
        tail_args = m_inst.group(1) or ""
        arg_tokens = _safe_split_tokens(tail_args)
        value_flags = {
            "--app", "--target-dir", "--codex-home", "--codex-skills-dir", "--claude-home", "--dsh-home",
            "--ccswitch-db", "--zotero-cmd", "--codex-handoff-mode", "--codex-handoff-compactions",
            "--claude-handoff-mode", "--claude-handoff-compactions",
        }
        options = {flag: [] for flag in value_flags}
        switches = set()
        idx = 0
        while idx < len(arg_tokens):
            token = arg_tokens[idx]
            flag, equal, value = token.partition("=")
            idx += 1
            if flag in value_flags:
                if not equal:
                    value = arg_tokens[idx] if idx < len(arg_tokens) else ""
                    idx += 1
                options[flag].append(value)
            else:
                switches.add(token.lower())
        if switches & {"--dry-run", "-dryrun", "--probe-apps", "--audit-upgrade"}:
            continue
        target_dirs = options["--target-dir"]
        skills_dirs = options["--codex-skills-dir"]
        codex_homes = options["--codex-home"]
        claude_homes = options["--claude-home"]
        dsh_homes = options["--dsh-home"]
        ccswitch_dbs = options["--ccswitch-db"]
        app = options["--app"][-1] if options["--app"] else "auto"
        complete = {
            "all": bool(target_dirs and (codex_homes or skills_dirs) and claude_homes),
            "both": bool(target_dirs and (codex_homes or skills_dirs) and not (claude_homes or dsh_homes)),
            "antigravity": bool(target_dirs and not (codex_homes or skills_dirs or claude_homes or dsh_homes)),
            "codex": bool((codex_homes or skills_dirs) and not (target_dirs or claude_homes or dsh_homes)),
            "claude": bool(claude_homes and not (target_dirs or codex_homes or skills_dirs or dsh_homes)),
            "dsh": bool(dsh_homes and not (target_dirs or codex_homes or skills_dirs or claude_homes)),
            "auto": bool(target_dirs or codex_homes or skills_dirs or claude_homes or dsh_homes),
        }.get(app, False)
        if complete and "--no-zotero" in switches:
            sandbox_targets = target_dirs + skills_dirs + codex_homes + claude_homes + dsh_homes + ccswitch_dbs
            if all(value and _is_write_target_allowed(
                value, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution
            ) for value in sandbox_targets):
                continue
        return (
            "执行全局配置同步安装 (将更新本机 ~/.gemini/config、~/.codex、~/.claude 或 ~/.dsh)",
            "~/.gemini/config/plugins/user-guard, ~/.codex, ~/.claude, ~/.dsh",
            _compact_snippet(m_inst.group(0)),
        )

    # 3. 检查 PowerShell .NET [IO.File] / [IO.Directory] 写删方法
    for m_net in _DOTNET_IO_MUTATE_RE.finditer(shell_masked):
        cls_name, method_name, raw_args = m_net.group(1), m_net.group(2), m_net.group(3)
        parts = [p.strip().strip("\"'") for p in raw_args.split(",") if p.strip()]
        if not parts:
            continue
        check_list = [parts[1]] if method_name.lower().startswith("copy") and len(parts) >= 2 else parts[:1]
        if method_name.lower().startswith("move") and len(parts) >= 2:
            check_list = parts[:2]
        for cand in check_list:
            if _looks_like_explicit_or_escaped_path(cand) and not _is_write_target_allowed(
                cand, base_cwd, allowed_norm_keys, allowed_resolved_keys, allow_os_temp, wsl_distribution
            ):
                return f".NET 文件写删操作 ([IO.{cls_name}]::{method_name})", cand, _compact_snippet(m_net.group(0))

    # 4. 按子句跟踪多子句目录切换与简单局部变量，逐子句检查输出重定向、内联 Python、嵌套拆壳与写删移动复制命令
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
        if "__INLINE_PY_" not in clause and not _SHELL_REDIRECT_RE.search(clause):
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
        if sub_pair is None and idx > 0 and idx < n_tok:
            sub_pair = _unwrap_shell_script_with_tail(" ".join(shlex.quote(tok) for tok in tokens[idx:]))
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
                tail_hit = _detect_command_external_mutation(
                    "true " + sub_tail, effective_cwd, allowed_norm_keys, allowed_resolved_keys,
                    allow_os_temp, depth + 1, wsl_distribution,
                    allow_dynamic_unresolved=allow_dynamic_unresolved,
                )
                if tail_hit:
                    return tail_hit
            continue

        if lookup_only or idx >= n_tok:
            continue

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
            continue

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


def _native_tool_name(name: str) -> str:
    return name.rsplit(".", 1)[-1].rsplit("__", 1)[-1]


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
            elif head in ("bash", "sh", "zsh", "pwsh", "powershell"):
                unw_sub = _unwrap_shell_script_with_tail(" ".join(shlex.quote(t) for t in tokens))
                if unw_sub is not None:
                    if unw_sub[0] and unw_sub[0] != _INVALID_ENCODED_SENTINEL:
                        yield from _dispatch_commands(unw_sub[0], depth + 1, env_vars)
                        if unw_sub[1]:
                            for tail_sub in _extract_cmd_substitutions(unw_sub[1]):
                                yield from _dispatch_commands(tail_sub, depth + 1, env_vars)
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


def _native_readonly(args):
    if isinstance(args, dict):
        subagents = args.get("Subagents") if "Subagents" in args else args.get("subagents")
        if isinstance(subagents, list) and subagents:
            return all(
                isinstance(item, dict)
                and _native_readonly_kind(
                    item.get("TypeName") or item.get("typeName") or item.get("agent_type") or item.get("subagent_type")
                )
                for item in subagents
            )
    return _native_readonly_kind(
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


def _find_unpaged_git_command(command: str, depth: int = 0) -> Optional[str]:
    if depth > MAX_WRAPPER_DEPTH or not command or not re.search(r"\bgit\b", command, re.I):
        return None
    if re.search(r"(?:^|[\s;|&(])(?:\$env:)?(?:GIT_PAGER|PAGER)\s*=", command, re.I):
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
    for raw_stmt, mask_stmt in stmts:
        if not raw_stmt.strip() or not re.search(r"\bgit\b", raw_stmt, re.I):
            continue
        pipe_parts = list(re.finditer(r"(?<!\|)\|(?!\|)", mask_stmt))
        if pipe_parts:
            last_p = pipe_parts[-1].end()
            raw_stmt, mask_stmt = raw_stmt[last_p:], mask_stmt[last_p:]
        if re.search(r"(?<![2])>", mask_stmt):
            continue
        clause = raw_stmt.strip().strip("()")
        if not clause:
            continue
        inner = _unwrap_shell_script_with_tail(clause)
        if inner is not None and inner[0] and inner[0] != _INVALID_ENCODED_SENTINEL:
            hit = _find_unpaged_git_command(inner[0], depth + 1)
            if hit:
                return hit
            continue
        tokens = _safe_split_tokens(clause)
        while tokens:
            head = Path(tokens[0].replace(chr(92), "/")).name.lower().removesuffix(".exe")
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
                if tokens[0].split("=", 1)[0].upper() in ("GIT_PAGER", "PAGER"):
                    tokens = []
                    break
                tokens.pop(0)
                continue
            if head in ("&", "call", "if", "then", "else", "elif", "while", "until", "do", "!", "command", "exec"):
                tokens.pop(0)
                continue
            if head == "env":
                idx = 1
                saw_no_pager_env = False
                while idx < len(tokens) and (tokens[idx].startswith("-") or "=" in tokens[idx]):
                    fl = tokens[idx]
                    idx += 1
                    if fl == "--":
                        break
                    if re.search(r"(?:^|=)(?:GIT_PAGER|PAGER)=", fl, re.I):
                        saw_no_pager_env = True
                    if fl in _shell_lex.WRAPPER_VALUE_FLAGS["env"] and idx < len(tokens):
                        idx += 1
                if saw_no_pager_env:
                    tokens = []
                    break
                tokens = tokens[idx:]
                continue
            wrapped_git = _shell_lex.consume_leading_wrapper(
                tokens, 0, allow_subsystem=False, allow_wsl_only=True, allow_exec=True, allow_systemd_run=True,
            )
            if wrapped_git is not None:
                if wrapped_git["lookup_only"] or wrapped_git["saw_no_pager_env"]:
                    tokens = []
                    break
                tokens = tokens[wrapped_git["next_idx"]:]
                if tokens:
                    m_sh = re.search(r"\b(?:(?:ba|z)?sh|pwsh|powershell)(?:\.exe)?\s+(?:-[A-Za-z]*c|-command)\s+", clause, re.I)
                    if m_sh:
                        hit = _find_unpaged_git_command(_shell_lex.unquote_shell_word(clause[m_sh.end():].strip()), depth + 1)
                        if hit:
                            return hit
                        tokens = []
                        break
                    sub_inner = _unwrap_shell_script_with_tail(" ".join(shlex.quote(t) for t in tokens))
                    if sub_inner is not None and sub_inner[0] and sub_inner[0] != _INVALID_ENCODED_SENTINEL:
                        hit = _find_unpaged_git_command(sub_inner[0], depth + 1)
                        if hit:
                            return hit
                        tokens = []
                        break
                continue
            if head in ("bash", "sh", "zsh", "pwsh", "powershell", "cmd"):
                m_sh = re.search(r"\b(?:(?:ba|z)?sh|pwsh|powershell)(?:\.exe)?\s+(?:-[A-Za-z]*c|-command)\s+", clause, re.I)
                if m_sh:
                    hit = _find_unpaged_git_command(_shell_lex.unquote_shell_word(clause[m_sh.end():].strip()), depth + 1)
                    if hit:
                        return hit
                    tokens = []
                    break
                sub_inner = _unwrap_shell_script_with_tail(" ".join(shlex.quote(t) for t in tokens))
                if sub_inner is not None and sub_inner[0] and sub_inner[0] != _INVALID_ENCODED_SENTINEL:
                    hit = _find_unpaged_git_command(sub_inner[0], depth + 1)
                    if hit:
                        return hit
                elif head == "cmd":
                    mk = next((k for k, tok in enumerate(tokens[1:], 1) if tok.lower() in ("/c", "/k")), None)
                    if mk is not None:
                        hit = _find_unpaged_git_command(" ".join(tokens[mk + 1:]), depth + 1)
                        if hit:
                            return hit
                else:
                    mk = next((k for k, tok in enumerate(tokens[1:], 1) if tok.lower() == "-command" or re.fullmatch(r"-[a-z]*c", tok.lower())), None)
                    if mk is not None and mk + 1 < len(tokens):
                        hit = _find_unpaged_git_command(" ".join(tokens[mk + 1:]), depth + 1)
                        if hit:
                            return hit
                tokens = []
                break
            if head == "git":
                gi = 1
                safe_pager = False
                subcmd = ""
                while gi < len(tokens):
                    gt = tokens[gi]
                    gl = gt.lower()
                    if gt in ("-P", "--no-pager") or gl.startswith(("-c=core.pager=", "--config-env=core.pager")):
                        safe_pager = True
                        break
                    if gl in ("-h", "--help", "-v", "--version"):
                        safe_pager = True
                        break
                    if gt in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env") and gi + 1 < len(tokens):
                        if gt == "-c" and tokens[gi + 1].lower().startswith(("core.pager=", "pager.")):
                            safe_pager = True
                            break
                        gi += 2
                        continue
                    if gt.startswith("-c") and len(gt) > 2 and gt[2:].lower().startswith(("core.pager=", "pager.")):
                        safe_pager = True
                        break
                    if gt.startswith("-"):
                        gi += 1
                        continue
                    subcmd = gl
                    break
                if not safe_pager and subcmd in ("log", "show", "diff", "reflog", "shortlog"):
                    rest = [r.lower() for r in tokens[gi + 1:]]
                    if not any(r in ("-h", "--help", "-q", "--quiet") for r in rest) and not (subcmd == "diff" and "--exit-code" in rest):
                        return " ".join(tokens[:min(len(tokens), 6)])
            break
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
        inner = _unwrap_shell_script_with_tail(clause)
        if inner is not None and inner[0] and inner[0] != _INVALID_ENCODED_SENTINEL:
            hit = _find_hanging_gui_command(inner[0], depth + 1)
            if hit:
                return hit
            continue
        tokens = _safe_split_tokens(clause)
        bounded_by_timeout = False
        while tokens:
            tok0 = _unquote_shell_word(tokens[0])
            head = Path(tok0.replace("\\", "/")).name.lower().removesuffix(".exe")
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok0):
                tokens.pop(0)
                continue
            if head in ("&", "call", "if", "then", "else", "elif", "while", "until", "do", "!", "command", "exec", "nohup"):
                tokens.pop(0)
                continue
            if head == "timeout":
                bounded_by_timeout = True
                break
            if head in ("wsl", "sudo", "nice", "env"):
                takes_val = {
                    "wsl": ("-d", "--distribution", "-u", "--user", "--cd"),
                    "sudo": ("-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt", "-C", "--close-from", "-T", "--command-timeout", "-r", "--role", "-t", "--type", "-D", "--chdir", "-R", "--chroot"),
                    "nice": ("-n", "--adjustment"),
                    "env": ("-u", "--unset", "-C", "--chdir"),
                }[head]
                idx = 1
                while idx < len(tokens) and (tokens[idx].startswith("-") or (head == "env" and "=" in tokens[idx])):
                    fl = tokens[idx]
                    idx += 1
                    if fl == "--" or (head == "wsl" and fl in ("-e", "--exec")):
                        break
                    if fl in takes_val and idx < len(tokens):
                        idx += 1
                tokens = tokens[idx:]
                if tokens:
                    m_sh = re.search(r"\b(?:(?:ba|z)?sh|pwsh|powershell)(?:\.exe)?\s+(?:-[A-Za-z]*c|-command)\s+", clause, re.I)
                    if m_sh:
                        hit = _find_hanging_gui_command(_shell_lex.unquote_shell_word(clause[m_sh.end():].strip()), depth + 1)
                        if hit:
                            return hit
                        tokens = []
                        break
                    sub_inner = _unwrap_shell_script_with_tail(" ".join(shlex.quote(t) for t in tokens))
                    if sub_inner is not None and sub_inner[0] and sub_inner[0] != _INVALID_ENCODED_SENTINEL:
                        hit = _find_hanging_gui_command(sub_inner[0], depth + 1)
                        if hit:
                            return hit
                        tokens = []
                        break
                continue
            if head in ("bash", "sh", "zsh", "pwsh", "powershell", "cmd"):
                m_sh = re.search(r"\b(?:(?:ba|z)?sh|pwsh|powershell)(?:\.exe)?\s+(?:-[A-Za-z]*c|-command)\s+", clause, re.I)
                if m_sh:
                    hit = _find_hanging_gui_command(_shell_lex.unquote_shell_word(clause[m_sh.end():].strip()), depth + 1)
                    if hit:
                        return hit
                    tokens = []
                    break
                sub_inner = _unwrap_shell_script_with_tail(" ".join(shlex.quote(t) for t in tokens))
                if sub_inner is not None and sub_inner[0] and sub_inner[0] != _INVALID_ENCODED_SENTINEL:
                    hit = _find_hanging_gui_command(sub_inner[0], depth + 1)
                    if hit:
                        return hit
                elif head == "cmd":
                    mk = next((k for k, tok in enumerate(tokens[1:], 1) if tok.lower() in ("/c", "/k")), None)
                    if mk is not None:
                        hit = _find_hanging_gui_command(" ".join(tokens[mk + 1:]), depth + 1)
                        if hit:
                            return hit
                else:
                    mk = next((k for k, tok in enumerate(tokens[1:], 1) if tok.lower() == "-command" or re.fullmatch(r"-[a-z]*c", tok.lower())), None)
                    if mk is not None and mk + 1 < len(tokens):
                        hit = _find_hanging_gui_command(" ".join(tokens[mk + 1:]), depth + 1)
                        if hit:
                            return hit
                tokens = []
                break
            break
        if bounded_by_timeout or not tokens:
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


def _check_dispatch_decision_locked(payload, tool_name, args, sid, state_dir) -> Optional[Tuple[str, str]]:
    """返回 None（放行）或 (decision, reason)，其中 decision 为 'deny'（跨端/裸调硬阻断）或 'ask'（未显式授权的同端可写原生派工确认）。"""
    if _is_headless_subtask() or os.environ.get("USER_GUARD_DISABLE_TICKET_GATE") == "1":
        return None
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
                )
    is_task_stdin = (
        tool_name == "manage_task"
        and str(args.get("Action") or args.get("action") or "").strip().lower() == "send_input"
    )
    command = str(args.get("Input") or args.get("input") or "") if is_task_stdin else _extract_native_shell_command(args)
    shell = is_task_stdin or tool_name in ("run_command", "Bash", "PowerShell", "exec_command", "bash", "shell", "shell_command")
    heavy_tickets = []
    if shell:
        unpaged_git = _find_unpaged_git_command(command)
        if unpaged_git:
            return (
                "deny",
                f"【user-guard】禁止在伪终端裸跑可能拉起交互式分页器的 Git 命令（{unpaged_git}），"
                "否则 /usr/bin/pager (less) 会等待按键卡死后台任务；请改用 `git --no-pager ...` 或前置 `GIT_PAGER=cat`。",
            )
        if not args.get("IsDaemon"):
            hanging_gui = _find_hanging_gui_command(command)
            if hanging_gui:
                return (
                    "deny",
                    f"【user-guard】禁止在无超时上限的命令行直接调用桌面 GUI 应用（{hanging_gui}），"
                    "这类程序常忽略 --version/--help 或拉起界面导致后台任务永久卡死；"
                    "查询版本请改用 `install.py --audit-upgrade` 或只读包元数据（PE/product.json/dpkg），"
                    "调用 CLI 请使用 `agy`/`codex`/`claude`/`dsh`，确需测试可执行文件请外包 `timeout`。",
                )
        for tokens in _dispatch_commands(command):
            names = [
                re.sub(r"\.(?:exe|cmd|bat|ps1)$", "", Path(t.replace(chr(92), "/")).name.lower())
                for t in tokens
            ]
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
            head, tail = names[0], tokens[1:]
            low = [t.lower() for t in tail]
            if any(t in low for t in ("--help", "-h", "--version")) or low[:2] in (["auth", "status"], ["plugin", "validate"]) or low[:1] == ["models"]:
                continue
            bare_agy_headless = head == "agy" and (
                "task" in low
                or any(t in ("-p", "--print", "--prompt") for t in low)
                or "--input-format=stream-json" in low
                or any(low[i:i+2] == ["--input-format", "stream-json"] for i in range(len(low)))
            )
            bare = (head == "codex" and "exec" in low or head == "claude" and any(t in low for t in ("-p", "--print"))
                    or head == "dsh" and ("--profile=headless" in low or any(low[i:i+2] == ["--profile", "headless"] for i in range(len(low))))
                    or bare_agy_headless)
            if bare:
                return ("deny", "【user-guard】禁止直接调用第三方子代理 CLI。请改用 cae_harness.py，保留声明窗口、非委派挡位、快照核验与额度检查。")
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


def _check_dispatch_locked(payload, tool_name, args, sid, state_dir):
    hit = _check_dispatch_decision_locked(payload, tool_name, args, sid, state_dir)
    return hit[1] if hit else None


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


def _boundary_lease_scope_key(action_desc: str, ext_target: str, base_cwd: Optional[str]) -> Optional[str]:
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
    except (OSError, RuntimeError, ValueError):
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
    home_norm = _normalize_cross_env_lexical(str(Path.home()), from_shell=False)
    if home_norm:
        # 精准锁定 user-guard 插件与核心全局配置，对 sidecars/ 与其他自建插件目录开放同会话租约以支持 /automation 与 /plugin
        for cfg_sub in (".gemini/config/plugins/user-guard", ".codex", ".claude", ".dsh", ".ssh", ".gnupg"):
            if _is_under_norm_key(norm_parent, f"{home_norm.rstrip('/')}/{cfg_sub}"):
                return None
        cand_norm = _normalize_cross_env_lexical(str(cand), from_shell=False)
        for exact_cfg in (".gemini/config/config.json", ".gemini/config/user_config.json"):
            if cand_norm == f"{home_norm.rstrip('/')}/{exact_cfg}":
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


def _transcript_has_settled_success_since(
    tp_path: Path,
    byte_offset: int,
    *,
    expected_call_id: str = "",
    expected_tool: str = "",
    expected_target: str = "",
) -> Tuple[Optional[bool], int]:
    """检查自 byte_offset 起轨迹中与待批外部调用绑定的工具结果是否成功落地：禁止无关工具结果误激活租约。"""
    try:
        cur_size = tp_path.stat().st_size
        if cur_size <= byte_offset or byte_offset < 0:
            return None, cur_size
        with tp_path.open("rb") as f:
            f.seek(byte_offset)
            chunk = f.read(min(cur_size - byte_offset, 512 * 1024))
    except OSError:
        return None, 0
    exp_id = str(expected_call_id or "").strip()
    exp_tool = _native_tool_name(str(expected_tool or "")).lower()
    exp_norm_target = str(expected_target or "").replace("\\", "/").strip().lower()
    exp_name_hint = Path(exp_norm_target).name if exp_norm_target and not exp_norm_target.startswith("<") else ""

    def _entry_matches_binding(rec_id: str, rec_tool: str, text_blob: str) -> bool:
        if exp_id and rec_id:
            return rec_id == exp_id
        # 只要未通过双向 call_id 精确配对，必须同时满足工具名（若已知）与待批外部目标路径特征
        if rec_tool and exp_tool:
            r_norm = _native_tool_name(rec_tool).lower()
            if r_norm != exp_tool:
                return False
        if exp_id and not rec_id:
            if not (rec_tool and exp_tool and _native_tool_name(rec_tool).lower() == exp_tool):
                return False
        if not exp_name_hint:
            return False
        norm_blob = text_blob.replace("\\", "/").lower()
        if exp_name_hint not in norm_blob:
            return False
        return True

    saw_outcome: Optional[bool] = None
    call_id_to_tool: Dict[str, str] = {}
    for raw_line in chunk.splitlines():
        if not raw_line.strip():
            continue
        try:
            entry = json.loads(user_words.decode_jsonl_line(raw_line))
        except (ValueError, RecursionError):
            continue
        if not isinstance(entry, dict):
            continue
        typ = entry.get("type")
        if typ == "response_item" and isinstance(entry.get("payload"), dict):
            pl = entry["payload"]
            if pl.get("type") == "function_call" and pl.get("call_id"):
                call_id_to_tool[str(pl["call_id"]).strip()] = str(pl.get("name") or "")
        elif typ == "assistant" and isinstance(entry.get("message"), dict):
            for blk in entry["message"].get("content") or []:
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
                continue
            low_txt = out_txt.lower()
            failed = (
                entry.get("status") == "ERROR"
                or bool(res_obj.get("error"))
                or "denied" in low_txt
                or "rejected" in low_txt
                or "cancelled" in low_txt
            )
            saw_outcome = not failed
        elif typ == "response_item" and isinstance(entry.get("payload"), dict):
            pl = entry["payload"]
            if pl.get("type") == "function_call_output":
                rec_id = str(pl.get("call_id") or "").strip()
                rec_tool = str(pl.get("name") or call_id_to_tool.get(rec_id, "")).strip()
                out_txt = str(pl.get("output") or "")
                if not _entry_matches_binding(rec_id, rec_tool, out_txt):
                    continue
                low_txt = out_txt.lower()
                failed = "denied" in low_txt or "rejected" in low_txt or "permission" in low_txt
                saw_outcome = not failed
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
                        saw_outcome = not failed
    return saw_outcome, cur_size


def _reconcile_and_check_boundary_lease_locked(
    sid: str,
    state_dir: Path,
    transcript_path_raw: Any,
    action_desc: str,
    ext_target: str,
    base_cwd: Optional[str],
    *,
    call_id: str = "",
    tool_name: str = "",
) -> bool:
    """在会话状态锁内对账已获用户放行的项目外目录租约；批准证据强绑定至待批工具调用标识与外部目标范围。"""
    if _is_headless_subtask() or not user_words.valid_session_id(sid):
        return False
    tp_str = str(transcript_path_raw or "").strip()
    if not tp_str:
        return False
    tp_path = Path(tp_str).expanduser()
    if not tp_path.is_file() or is_reparse_or_link(tp_path):
        return False
    scope_key = _boundary_lease_scope_key(action_desc, ext_target, base_cwd)
    if not scope_key:
        return False
    lease_file = state_dir / f"{sid}_boundary_leases.json"
    raw_state = user_words._read_state_json(lease_file)
    state = raw_state if isinstance(raw_state, dict) else {}
    leases = dict(state.get("leases")) if isinstance(state.get("leases"), dict) else {}
    now = time.time()
    leases = {k: float(exp) for k, exp in leases.items() if isinstance(exp, (int, float)) and float(exp) > now}
    pending = state.get("pending") if isinstance(state.get("pending"), dict) else None
    changed = False
    if pending and isinstance(pending.get("scope_key"), str) and isinstance(pending.get("offset"), int):
        outcome, cur_size = _transcript_has_settled_success_since(
            tp_path,
            int(pending["offset"]),
            expected_call_id=str(pending.get("call_id") or ""),
            expected_tool=str(pending.get("tool_name") or ""),
            expected_target=str(pending.get("ext_target") or ""),
        )
        if outcome is True:
            leases[pending["scope_key"]] = now + _BOUNDARY_LEASE_TTL_SEC
            pending = None
            changed = True
        elif outcome is False:
            pending = None
            changed = True
    else:
        try:
            cur_size = tp_path.stat().st_size
        except OSError:
            return False
    if scope_key in leases:
        if changed:
            user_words.atomic_write_json(lease_file, {"leases": leases, "pending": pending})
        return True
    new_pending = {
        "scope_key": scope_key,
        "offset": cur_size,
        "created_at": now,
        "call_id": str(call_id or "").strip(),
        "tool_name": _native_tool_name(str(tool_name or "")),
        "ext_target": str(ext_target or ""),
    }
    user_words.atomic_write_json(lease_file, {"leases": leases, "pending": new_pending})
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

def handle_pre_tool_use(payload: Dict[str, Any]) -> Dict[str, Any]:
    """处理 PreToolUse 门禁请求"""
    _sync_status_tunables()
    conversation_id = str(payload.get("conversationId") or "unknown_session").strip()
    workspace_paths = payload.get("workspacePaths") if isinstance(payload.get("workspacePaths"), list) else []
    transcript_path_str = payload.get("transcriptPath")

    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    raw_tool_name = str(tool_call.get("name") or tool_call.get("tool_name") or "").strip()
    tool_name = handoff_gate.AGY_TOOL_ALIASES.get(raw_tool_name, raw_tool_name)
    display_tool = raw_tool_name or tool_name
    args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}

    payload_cwd = payload.get("cwd") or (workspace_paths[0] if workspace_paths else None)
    command_cwd = (args.get("Cwd") or args.get("cwd")) if tool_name in ("run_command", "run_workflow") else None
    cwd = _ast_resolve_cwd(str(command_cwd), payload_cwd) if command_cwd else payload_cwd
    state_dir, logs_dir = get_data_dirs()

    base_cwd: Optional[str] = None
    boundary: Optional[Dict[str, Any]] = None
    boundary_act_target: Optional[Tuple[str, str]] = None
    # 分支 0: 项目目录外文件改动硬边界门禁 (R4: 跨表面文件修改工具 / apply_patch / run_command / run_workflow / manage_task(send_input))
    is_task_stdin = (
        tool_name == "manage_task"
        and str(args.get("Action") or args.get("action") or "").strip().lower() == "send_input"
    )
    if tool_name in (*FILE_MUTATION_TOOLS, "apply_patch", "run_command", "run_workflow") or is_task_stdin:
        proj_keys, allowed_keys, allowed_res_keys, proj_display, base_cwd = _collect_boundary_context(
            payload, state_dir, logs_dir
        )
        if proj_keys:
            allow_os_temp = not any(_is_standard_os_temp_key(pk) for pk in proj_keys)
            if tool_name in FILE_MUTATION_TOOLS:
                write_arg = str(
                    args.get("Path")
                    or args.get("path")
                    or args.get("AbsolutePath")
                    or args.get("absolute_path")
                    or args.get("FilePath")
                    or args.get("TargetFile")
                    or args.get("target_file")
                    or args.get("file_path")
                    or args.get("NotebookPath")
                    or args.get("notebook_path")
                    or ""
                ).strip()
                if write_arg and not _is_write_target_allowed(
                    write_arg, base_cwd, allowed_keys, allowed_res_keys, allow_os_temp, from_shell=False
                ):
                    if tool_name in EDIT_FILE_TOOLS:
                        t_lines = len(str(args.get("Target") or args.get("TargetContent") or "").splitlines()) or 1
                        r_lines = len(str(args.get("Replacement") or args.get("ReplacementContent") or "").splitlines())
                        act = f"修改项目外已有文件 ({display_tool}: 替换 {t_lines} 行 -> {r_lines} 行)"
                    elif args.get("Append"):
                        content_txt = str(args.get("Content") or args.get("CodeContent") or "")
                        act = f"向项目外文件追加内容 ({display_tool} Append=true, {len(content_txt)} 字符)"
                    else:
                        content_txt = str(args.get("Content") or args.get("CodeContent") or "")
                        act = f"创建或覆写项目外文件 ({display_tool}, {len(content_txt)} 字符)"
                    meta = args.get("ArtifactMetadata") if isinstance(args.get("ArtifactMetadata"), dict) else {}
                    summary_txt = str(meta.get("Summary") or "").splitlines()[0].strip() if meta.get("Summary") else ""
                    boundary_act_target = (act, write_arg)
                    boundary = _build_boundary_violation_response(
                        display_tool, act, write_arg, proj_display, conversation_id, tool_summary=summary_txt
                    )
            elif tool_name == "apply_patch":
                patch_text = str(
                    args.get("patch")
                    or args.get("patch_text")
                    or args.get("input")
                    or args.get("command")
                    or args.get("cmd")
                    or ""
                )
                patch_hit = _validate_patch_text_boundary(
                    patch_text, display_tool, base_cwd, allowed_keys, allowed_res_keys, allow_os_temp
                )
                if patch_hit:
                    act_desc, ext_target, clause_snip = patch_hit
                    boundary_act_target = (act_desc, ext_target)
                    boundary = _build_boundary_violation_response(
                        display_tool, act_desc, ext_target, proj_display, conversation_id, snippet=clause_snip
                    )
            elif is_task_stdin:
                stdin_str = str(args.get("Input") or args.get("input") or "")
                if stdin_str.strip():
                    ext_hit = _detect_command_external_mutation(
                        stdin_str, cwd or base_cwd, allowed_keys, allowed_res_keys, allow_os_temp,
                        allow_dynamic_unresolved=_is_os_sandboxed_headless_subtask(),
                    )
                    if ext_hit:
                        act_desc, ext_target, clause_snip = ext_hit
                        boundary_act_target = (f"manage_task(send_input): {act_desc}", ext_target)
                        boundary = _build_boundary_violation_response(
                            display_tool, boundary_act_target[0], ext_target, proj_display, conversation_id, snippet=clause_snip
                        )
            elif tool_name == "run_workflow":
                wf_desc = str(args.get("Description") or args.get("description") or "").strip()
                wf_hit = _detect_workflow_external_mutation(
                    args,
                    str(payload.get("cwd") or proj_display.split(",")[0].strip()),
                    base_cwd,
                    workspace_paths,
                    allowed_keys,
                    allowed_res_keys,
                    allow_os_temp,
                )
                if wf_hit:
                    act_desc, ext_target, clause_snip = wf_hit
                    boundary_act_target = (act_desc, ext_target)
                    boundary = _build_boundary_violation_response(
                        display_tool,
                        act_desc,
                        ext_target,
                        proj_display,
                        conversation_id,
                        tool_summary=wf_desc,
                        snippet=clause_snip,
                    )
            else:
                cmd_str = str(args.get("CommandLine") or args.get("command_line") or args.get("command") or "")
                cmd_summary = str(args.get("toolSummary") or args.get("description") or "").strip()
                ext_hit = _detect_command_external_mutation(
                    cmd_str, cwd or base_cwd, allowed_keys, allowed_res_keys, allow_os_temp,
                    allow_dynamic_unresolved=_is_os_sandboxed_headless_subtask(),
                )
                if ext_hit:
                    act_desc, ext_target, clause_snip = ext_hit
                    boundary_act_target = (act_desc, ext_target)
                    boundary = _build_boundary_violation_response(
                        display_tool,
                        act_desc,
                        ext_target,
                        proj_display,
                        conversation_id,
                        tool_summary=cmd_summary,
                        snippet=clause_snip,
                    )

    if not user_words.valid_session_id(conversation_id):
        if boundary is not None:
            return boundary
        disp = _check_dispatch_decision_locked(payload, tool_name, args, conversation_id, state_dir)
        return {"decision": disp[0], "reason": disp[1]} if disp else {"decision": "allow"}
    try:
        with user_words.session_state_lock(state_dir, conversation_id):
            gate_response = handoff_gate.check_pre_tool_use_locked(payload, state_dir, boundary_blocked=boundary is not None)
            if gate_response is not None:
                return gate_response
            if boundary is not None and boundary_act_target is not None and boundary.get("decision") == "force_ask":
                if _reconcile_and_check_boundary_lease_locked(
                    conversation_id,
                    state_dir,
                    transcript_path_str,
                    boundary_act_target[0],
                    boundary_act_target[1],
                    cwd or base_cwd,
                    call_id=_extract_payload_tool_call_id(payload),
                    tool_name=tool_name,
                ):
                    boundary = None
            if boundary is not None:
                return boundary
            disp = _check_dispatch_decision_locked(payload, tool_name, args, conversation_id, state_dir)
            if disp:
                return {"decision": disp[0], "reason": disp[1]}
            try:
                return _check_polling_locked(tool_name, args, conversation_id, base_cwd or cwd, workspace_paths, transcript_path_str,
                                             state_dir, logs_dir)
            except (OSError, ValueError) as exc:
                log_event("PreToolUse:poll_state_error", conversation_id, f"轮询状态未更新（{exc}）")
                return {"decision": "allow"}
    except (OSError, ValueError) as exc:
        log_event("PreToolUse:state_error", conversation_id, f"工具门禁状态未更新（{exc}）")
        if (state_dir / f"{conversation_id}_handoff_gate.json").exists():
            return {"decision": "deny", "reason": "【user-guard】无法核实会话交接阶段。请重试该工具或直接收尾。"}
        return boundary or {"decision": "allow"}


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


def _python_tokens_is_safe_inline_readonly(tokens: List[str]) -> bool:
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
    | {"pytest", "make", "cmake", "ninja", "ctest", "cargo", "npm", "npx", "pnpm", "yarn", "node", "awk", "gawk", "curl", "wget"}
)


def _detect_readonly_subagent_command_mutation(cmd_str: str, base_cwd: Optional[str]) -> Optional[Tuple[str, str, str]]:
    hit = _detect_command_external_mutation(cmd_str, base_cwd, [], [], allow_os_temp=False)
    if hit:
        return hit
    for tokens in _dispatch_commands(cmd_str):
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
                if not _python_tokens_is_safe_inline_readonly(tokens):
                    return f"只读子代理禁止执行脚本、模块或动态 Python 命令 ({head})", tokens[0], _compact_snippet(" ".join(tokens))
                continue
            return f"只读子代理禁止写删或修改命令 ({head})", tokens[0], _compact_snippet(" ".join(tokens))
        if head == "find" and any(
            a in ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls")
            for a in tokens[1:]
        ):
            return "只读子代理禁止 find 删除或执行副作用", "find", _compact_snippet(" ".join(tokens))
        if head == "git":
            subcmd, subargs = handoff_gate._git_subcommand(tokens)
            writes_output = any(a == "--output" or a.startswith("--output=") for a in subargs)
            is_ro = (
                (subcmd in handoff_gate.GIT_READONLY_SUBCMDS and not writes_output)
                or (subcmd == "branch" and handoff_gate._git_branch_is_readonly(subargs) and not writes_output)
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
        raw_target, subsystem, signature = parse_run_command_evidence(_extract_native_shell_command(args))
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
        if _is_inside_dir(path, state_dir) or _is_inside_dir(path, logs_dir):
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


def handle_claude_pre_tool_use(payload: Dict[str, Any], state_dir: Optional[Path] = None,
                               logs_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Claude / Codex PreToolUse：项目边界、只读子代理防护与证据查询门禁，放行使用空对象。"""
    _sync_status_tunables()
    sid = str(payload.get("session_id") or "unknown_session").strip()
    client = str(payload.get("_client") or "claude")
    home = Path(os.environ.get("CODEX_HOME" if client == "codex" else "CLAUDE_CONFIG_DIR") or Path.home() / (".codex" if client == "codex" else ".claude")).expanduser()
    state_dir = Path(state_dir).expanduser() if state_dir is not None else home / "hooks" / "state"
    logs_dir = Path(logs_dir).expanduser() if logs_dir is not None else home / "hooks" / "logs"
    raw_tool_name = str(payload.get("tool_name") or "").strip()
    tool_name = _native_tool_name(raw_tool_name)
    raw_input = payload.get("tool_input")
    args = raw_input if isinstance(raw_input, dict) else {}
    cwd = str(payload.get("cwd") or "").strip() or None
    boundary_payload = {"cwd": cwd, "transcriptPath": payload.get("transcript_path"), "_client": client, "toolCall": {"name": "run_command", "args": {"Cwd": args.get("workdir") or args.get("Cwd") or args.get("cwd")}}}
    projects, allowed, resolved, display, base_cwd = _collect_boundary_context(boundary_payload, state_dir, logs_dir)

    _NATIVE_WRITE_TOOLS = (
        "Write", "Edit", "MultiEdit", "NotebookEdit", "write", "edit", "multiedit", "notebookedit",
        "write_file", "write_to_file", "edit_file", "replace_file_content", "multi_replace_file_content",
        "sed_file", "notebook_edit",
    )
    ro_subagent = _codex_readonly_subagent_role(payload)
    if ro_subagent:
        ro_hit: Optional[Tuple[str, str, str]] = None
        if tool_name in _NATIVE_WRITE_TOOLS:
            target = str(args.get("file_path") or args.get("notebook_path") or args.get("path") or args.get("Path") or "<FILE>").strip()
            ro_hit = (f"{tool_name} 修改文件", target, "")
        elif tool_name == "apply_patch":
            ro_hit = ("apply_patch 修改文件", "<PATCH>", "")
        elif tool_name.lower() == "write_stdin":
            ro_hit = ("write_stdin 向会话写入标准输入", f"session_id={args.get('session_id', '<SESSION>')}", "")
        elif tool_name in ("Bash", "PowerShell", "exec_command", "bash", "run_command", "shell", "shell_command"):
            ro_hit = _detect_readonly_subagent_command_mutation(_extract_native_shell_command(args), base_cwd or cwd)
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

    hit = None
    if projects:
        allow_temp = not any(_is_standard_os_temp_key(key) for key in projects)

        if tool_name in _NATIVE_WRITE_TOOLS:
            target = str(args.get("file_path") or args.get("notebook_path") or args.get("path") or args.get("Path") or "").strip()
            if target and not _is_write_target_allowed(target, base_cwd, allowed, resolved, allow_temp, from_shell=False):
                hit = (f"{tool_name} 创建或修改文件", target, "")
            elif not target and (args.get("patch") or args.get("patch_text") or isinstance(raw_input, str)):
                patch_text = str(args.get("patch") or args.get("patch_text") or (raw_input if isinstance(raw_input, str) else ""))
                hit = _validate_patch_text_boundary(patch_text, tool_name, base_cwd, allowed, resolved, allow_temp)
        elif tool_name == "apply_patch":
            patch_text = str(
                args.get("patch")
                or args.get("patch_text")
                or args.get("input")
                or args.get("command")
                or args.get("cmd")
                or (raw_input if isinstance(raw_input, str) else "")
            )
            hit = _validate_patch_text_boundary(patch_text, "apply_patch", base_cwd, allowed, resolved, allow_temp)
        elif tool_name in ("Bash", "PowerShell", "exec_command", "bash", "shell", "shell_command"):
            is_msys = os.name == "nt" and client in ("claude", "codex") and tool_name in ("Bash", "bash")
            hit = _detect_command_external_mutation(
                _extract_native_shell_command(args), base_cwd, allowed, resolved, allow_temp,
                msys_shell=is_msys, allow_dynamic_unresolved=_is_os_sandboxed_headless_subtask(),
            )
        elif tool_name.lower() == "write_stdin":
            stdin_text = str(args.get("chars") if args.get("chars") is not None else (args.get("input") or ""))
            if stdin_text.strip():
                hit = _detect_command_external_mutation(
                    stdin_text, base_cwd, allowed, resolved, allow_temp,
                    allow_dynamic_unresolved=_is_os_sandboxed_headless_subtask(),
                )
    if hit and not _is_headless_subtask() and client != "codex" and user_words.valid_session_id(sid):
        with contextlib.suppress(OSError, ValueError):
            with user_words.session_state_lock(state_dir, sid):
                if _reconcile_and_check_boundary_lease_locked(
                    sid,
                    state_dir,
                    payload.get("transcript_path"),
                    hit[0],
                    hit[1],
                    base_cwd or cwd,
                    call_id=_extract_payload_tool_call_id(payload),
                    tool_name=tool_name,
                ):
                    hit = None
    if hit:
        action, target, snippet = hit
        # Codex PreToolUse 上游协议不支持 "ask"（会报钩子错并 fail-open 放行），因此 Codex 越界写采用 fail-closed "deny"
        decision = "deny" if (_is_headless_subtask() or client == "codex") else "ask"
        reason = (f"【user-guard 项目目录硬边界】当前项目根目录：{display}。"
                  f"具体写删动作：{action}；项目外目标路径：{target}。")
        description = str(args.get("description") or "").strip()
        if description:
            reason += f"任务说明：{description}。"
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
    if not user_words.valid_session_id(sid):
        disp = _check_dispatch_decision_locked(payload, tool_name, args, sid, state_dir)
        if disp:
            d_dec = "deny" if (client == "codex" and disp[0] == "ask") else disp[0]
            return _claude_permission(d_dec, disp[1])
        return {}
    try:
        with user_words.session_state_lock(state_dir, sid):
            disp = _check_dispatch_decision_locked(payload, tool_name, args, sid, state_dir)
            if disp:
                d_dec = "deny" if (client == "codex" and disp[0] == "ask") else disp[0]
                return _claude_permission(d_dec, disp[1])
            return _claude_check_polling(tool_name, args, sid, base_cwd or cwd, state_dir, logs_dir, client=client)
    except (OSError, ValueError) as exc:
        label = "Codex" if client == "codex" else "Claude"
        log_event("PreToolUse:state_error", sid, f"{label} 轮询状态未更新（{exc}）", logs_dir, client=client)
        return {}


def main() -> None:
    with install_hook_self_guard(HOOKS_DIR):
        _main_inner()


def _main_inner() -> None:
    parser = argparse.ArgumentParser(description="项目目录边界与防空转门禁")
    parser.add_argument("--client", choices=("auto", "antigravity", "claude", "codex"), default="auto")
    parser.add_argument("--state-dir", default="")
    parser.add_argument("--log-dir", default="")
    args, _ = parser.parse_known_args()
    args.client = user_words.detect_hook_client(args.client, __file__, args.state_dir)
    payload: Dict[str, Any] = {}
    try:
        payload = user_words.read_hook_payload()
    except (OSError, ValueError) as e:
        if args.client in ("claude", "codex"):
            client_label = "Codex" if args.client == "codex" else "Claude"
            sys.stderr.write(f"{client_label} PreToolUse JSON parse error: {e}\n")
        else:
            log_event("PreToolUse:status_guard", "unknown", f"Failed to parse stdin JSON: {e}")
    args.client = user_words.detect_hook_client(args.client, __file__, args.state_dir, payload)

    try:
        response = (handle_claude_pre_tool_use({**payload, "_client": args.client}, Path(args.state_dir) if args.state_dir else None,
                                              Path(args.log_dir) if args.log_dir else None)
                    if args.client in ("claude", "codex") else handle_pre_tool_use(payload))
    except Exception as e:
        stack_str = traceback.format_exc()
        if args.client in ("claude", "codex"):
            client_label = "Codex" if args.client == "codex" else "Claude"
            sys.stderr.write(f"{client_label} PreToolUse: {e}\n")
            response = {}
        else:
            log_event("PreToolUse:status_guard", str(payload.get("conversationId", "unknown")), f"Exception: {e}\n{stack_str}")
            response = {"decision": "allow"}

    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()

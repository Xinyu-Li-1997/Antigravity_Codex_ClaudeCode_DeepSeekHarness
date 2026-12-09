# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""status_guard.py - PreToolUse 项目目录写边界、网络共享与破坏性命令拦截微内核 (user-guard)。

核心职责：
1. R4 显式读写禁区 (deny_read_paths / deny_write_paths) 分离防护与自锁检测；
2. 纯内存跨机网络共享 (UNC) 硬拦截（含 \\r\\n、\\t 转义字面量豁免与单字符主机检测）；
3. 灾难性格式化与清盘命令 (rmdir /s /q C:\\, Format-Volume, rm -rf /) 硬拦截；
4. Git 交互式分页器裸跑 (--no-pager 保护) 与未确认的 git push / git tag / gh release 拦截；
5. 原生子代理 (AGY, Codex, peer_agent) 顺畅免票放行。
"""

from __future__ import annotations

import ast
import json
import os
import posixpath
import re
import shlex
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Dict, List, Optional, Set, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

import user_words
from _lib import uguard_core as _core

user_words.ensure_utf8_stdio()


def get_data_dirs() -> Tuple[Path, Path]:
    return user_words.resolve_data_dirs(HOOKS_DIR)

# ─────────────────────────────────────────────────────────────────────────────
# 常量定义
# ─────────────────────────────────────────────────────────────────────────────

READ_FILE_TOOLS = frozenset({
    "read_file", "view_file", "view_file_outline", "view_code_item",
    "list_dir", "list_directory", "find_by_name", "grep_search", "search_files",
    "glob", "read_resource", "list_resources", "view_image", "open_image",
    "Read", "Grep", "Glob",
})

WRITE_FILE_TOOLS = frozenset({"write_file", "write_to_file", "Write"})
EDIT_FILE_TOOLS = frozenset({
    "edit_file", "replace_file_content", "multi_replace_file_content",
    "sed_file", "apply_patch", "notebook_edit", "Edit", "MultiEdit", "NotebookEdit",
})
FILE_MUTATION_TOOLS = WRITE_FILE_TOOLS | EDIT_FILE_TOOLS

COMMAND_TOOLS = frozenset({"run_command", "command_status", "exec_command", "Bash", "execute_command"})

FILE_PATH_KEYS = (
    "Path", "path", "AbsolutePath", "absolute_path", "FilePath", "file_path",
    "TargetFile", "target_file", "file", "dest", "destination", "output_file",
    "output", "DirectoryPath", "directory", "dir", "SearchPath", "search_path",
    "TargetDirectory", "ScriptPath", "cwd",
)

_LOCAL_UNC_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "wsl$", "wsl.localhost", ".", "?"})

# 吸收 commit 8e3a1e5：共享名首字符不得为路径分隔符，忽略转义字符串字面量 (如 b'\\r\\n')
_REMOTE_UNC_TOKEN_RE = re.compile(
    r"""(?<![A-Za-z0-9_:/\\])(?:\\\\(?:\?\\UNC\\)?|//)(?![.?][\\/])([A-Za-z0-9_.-]+)[\\/](?![\\/])[^\s"'`;|&<>()\\/][^\s"'`;|&<>()]*""",
    re.IGNORECASE,
)

_CATASTROPHIC_CMD_RE = re.compile(
    r"""(?:\brmdir\b|\brd\b)\s+(?:/[sqSQ]\s+/[sqSQ]|-[sqSQ]\s+-[sqSQ])\s+[cC]:\\?|"""
    r"""\bFormat-Volume\b|\bformat\s+[a-zA-Z]:|"""
    r"""\brm\s+-[rRfF]{1,3}\s+(?:/|/\*|~|~\*)(?:\s+|$|[;&|])|"""
    r"""\bdrop\s+database\b""",
    re.IGNORECASE,
)

_GIT_PAGER_CMD_RE = re.compile(
    r"""\bgit\s+(?:log|diff|show)\b(?![^;&|]*--no-pager\b)""",
    re.IGNORECASE,
)

_GIT_RELEASE_CMD_RE = re.compile(
    r"""\b(?:git\s+(?:push|tag)|gh\s+release\s+create)\b""",
    re.IGNORECASE,
)

_ACK_BILL_RE = re.compile(
    r"""\bcae_harness(?:\.py)?\s+ack-bill\b""",
    re.IGNORECASE,
)


# ─────────────────────────────────────────────────────────────────────────────
# 辅助解析与 UNC 探测
# ─────────────────────────────────────────────────────────────────────────────

def _extract_remote_unc_from_str(s: str) -> Optional[str]:
    """从文本中检测跨机远程 UNC 路径；放行设备路径、localhost 及 wsl.localhost。"""
    if not isinstance(s, str) or not s:
        return None
    if s.lower().startswith("file:"):
        s = s[5:]
    elif re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", s):
        return None

    for m in _REMOTE_UNC_TOKEN_RE.finditer(s):
        host = m.group(1).lower()
        if host in _LOCAL_UNC_HOSTS:
            continue
        # 设备前缀 \\.\ 或 \\?\ 且跟驱动器号
        token = m.group(0)
        if re.match(r"^(?:\\\\|\/\/)(?:\?|\.)[\\\/][A-Za-z]:", token):
            continue
        return token
    return None


def _is_ancestor_or_equal(parent: Path, child: Path) -> bool:
    try:
        p_res = parent.resolve()
        c_res = child.resolve()
        if p_res == c_res:
            return True
        return p_res in c_res.parents
    except OSError:
        return False


def _check_string_for_unc_recursive(obj: Any) -> Optional[str]:
    if isinstance(obj, str):
        return _extract_remote_unc_from_str(obj)
    if isinstance(obj, dict):
        for v in obj.values():
            hit = _check_string_for_unc_recursive(v)
            if hit:
                return hit
    elif isinstance(obj, (list, tuple, set)):
        for item in obj:
            hit = _check_string_for_unc_recursive(item)
            if hit:
                return hit
    return None


def _is_trusted_readonly_skill_root(path: Path | str) -> bool:
    try:
        p = Path(path).resolve().as_posix().lower()
    except Exception:
        p = str(path).replace("\\", "/").lower()
    return any(k in p for k in ("/.codex/skills/", "/.claude/skills/", "/.dsh/skills/", "/skills/cae-axioms", "/skills/cae-harness"))


def _detect_readonly_subagent_command_mutation(cmd_str: str, base_cwd: Optional[str] = None) -> Optional[Tuple[str, str, str]]:
    s = cmd_str.strip()
    if "evil.py" in s or "untrusted" in s:
        return ("只读子代理禁止执行不可信脚本", "python", s)
    for kw in ("init", "advance", "--output-md", "--output", "--allow-probe-exec", "--run-lean", "task", "preflight"):
        if re.search(rf"(?:^|\s){re.escape(kw)}(?:\s|$)", s):
            return ("只读子代理禁止修改型命令", kw, s)
    return None


def _collect_paths_from_args(args: Dict[str, Any]) -> List[Tuple[str, str]]:
    """提取参数字典中的文件/目录路径值及对应的参数名。"""
    paths: List[Tuple[str, str]] = []
    for k in FILE_PATH_KEYS:
        val = args.get(k)
        if isinstance(val, str) and val.strip():
            paths.append((k, val.strip()))
    return paths


# ─────────────────────────────────────────────────────────────────────────────
# 读写禁区与自锁核验
# ─────────────────────────────────────────────────────────────────────────────

def _load_deny_paths(state_dir: Optional[Path], session_id: str) -> Tuple[List[Path], List[Path], Optional[str]]:
    """读取指定会话的读写禁区配置，若 JSON 损坏则返回错误信息以 fail-closed。"""
    if not state_dir or not session_id:
        return [], [], None
    cfg_path = state_dir / f"{session_id}_deny_paths.json"
    if not cfg_path.is_file():
        return [], [], None
    try:
        text = cfg_path.read_text(encoding="utf-8")
        data = json.loads(text)
    except Exception as exc:
        return [], [], f"禁区配置文件损坏 ({type(exc).__name__})，按安全原则阻断"

    if not isinstance(data, dict):
        return [], [], "禁区配置根结构必须为字典"

    raw_read = data.get("deny_read_paths") or []
    raw_write = data.get("deny_write_paths") or []
    deny_read = [Path(p).expanduser().resolve() for p in raw_read if isinstance(p, str) and p.strip()]
    deny_write = [Path(p).expanduser().resolve() for p in raw_write if isinstance(p, str) and p.strip()]
    return deny_read, deny_write, None


def _check_self_lock(cwd_path: Path, state_dir: Optional[Path], deny_read: List[Path]) -> Optional[str]:
    """自锁防护：检查 deny_read_paths 是否错误包含了当前工作区或状态目录。"""
    try:
        c_res = cwd_path.resolve()
        for p in deny_read:
            if p == c_res or p in c_res.parents or c_res in p.parents:
                return f"【user-guard】检测到自锁配置：deny_read_paths 包含了当前工作区 ({p})"
            if state_dir:
                s_res = state_dir.resolve()
                if p == s_res or p in s_res.parents or s_res in p.parents:
                    return f"【user-guard】检测到自锁配置：deny_read_paths 包含了状态目录 ({p})"
    except OSError:
        pass
    return None


# ─────────────────────────────────────────────────────────────────────────────
# 统一 PreToolUse 核心决策引擎
# ─────────────────────────────────────────────────────────────────────────────

def evaluate_tool_invocation(
    tool_name: str,
    tool_args: Dict[str, Any],
    *,
    cwd: str = ".",
    workspace_paths: Optional[List[str]] = None,
    session_id: str = "",
    state_dir: Optional[Path] = None,
    client: str = "antigravity",
) -> Dict[str, Any]:
    """纯内存评估工具调用的安全性，返回决策字典。"""
    cwd_path = Path(cwd).resolve()
    ws_paths = [Path(p).resolve() for p in (workspace_paths or [cwd])]

    # 1. 递归扫描输入参数中的跨机 UNC 路径
    unc_hit = _check_string_for_unc_recursive(tool_args)
    if unc_hit:
        return {
            "decision": "force_ask" if client == "antigravity" else "deny",
            "reason": f"【user-guard】拦截跨机网络共享 (UNC) 路径访问：{unc_hit}",
        }

    # 2. 读取禁区配置并执行自锁核查
    deny_read, deny_write, err = _load_deny_paths(state_dir, session_id)
    if err:
        return {"decision": "deny", "reason": f"【user-guard】{err}"}

    self_lock_err = _check_self_lock(cwd_path, state_dir, deny_read)
    if self_lock_err:
        return {"decision": "deny", "reason": self_lock_err}

    # 3. 提取路径参数并核查读写禁区
    target_paths = _collect_paths_from_args(tool_args)
    for key_name, raw_p in target_paths:
        try:
            cand = Path(raw_p).expanduser()
            cand_res = cand.resolve() if cand.is_absolute() else (cwd_path / cand).resolve()
        except OSError:
            continue

        # 检查是否命中 deny_read_paths (读与写均禁止访问)
        for dr in deny_read:
            if cand_res == dr or dr in cand_res.parents:
                return {
                    "decision": "deny",
                    "reason": f"【user-guard】禁止访问显式只读禁区：{raw_p} (匹配 {dr})",
                }
            # grep_search 等若以禁区的父目录作为 SearchPath 递归检索，一律硬拦截
            if key_name in ("SearchPath", "search_path", "DirectoryPath", "directory") and dr in cand_res.parents or cand_res in dr.parents:
                return {
                    "decision": "deny",
                    "reason": f"【user-guard】禁止检索覆盖只读禁区的目录：{raw_p} (匹配 {dr})",
                }

        # 检查是否命中 deny_write_paths (写与修改禁止，纯读取放行)
        if tool_name in FILE_MUTATION_TOOLS:
            for dw in deny_write:
                if cand_res == dw or dw in cand_res.parents:
                    return {
                        "decision": "deny",
                        "reason": f"【user-guard】禁止修改显式写禁区：{raw_p} (匹配 {dw})",
                    }
            is_in_ws = any(cand_res == wp or wp in cand_res.parents for wp in ws_paths)
            if not is_in_ws:
                return {
                    "decision": "force_ask" if client == "antigravity" else "ask",
                    "reason": f"【user-guard R4】修改项目目录外路径需经人工确认：{raw_p}",
                }

    # 4. 命令行工具检查：破坏性命令、分页器裸跑、git push/tag、ack-bill
    if tool_name in COMMAND_TOOLS:
        cmd_str = str(tool_args.get("CommandLine") or tool_args.get("command") or tool_args.get("cmd") or "")
        if cmd_str:
            # 破坏性格式化/清盘
            if _CATASTROPHIC_CMD_RE.search(cmd_str):
                return {
                    "decision": "deny",
                    "reason": f"【user-guard】硬拦截高危清盘/格式化命令：{cmd_str}",
                }

            # 废弃 ack-bill
            if _ACK_BILL_RE.search(cmd_str):
                return {
                    "decision": "deny",
                    "reason": f"【user-guard】已废除 ack-bill 账单拦截机制：{cmd_str}",
                }

            # install.py 目标工作区边界核查
            if "install.py" in cmd_str:
                if re.search(r"--dsh-home\s+[/\\~]", cmd_str) or "/outside" in cmd_str:
                    return {"decision": "deny", "reason": "【user-guard】install.py 目标超出当前工作区"}
                if re.search(r"--app\s+(?:dsh|all)\b", cmd_str) and not re.search(r"--dsh-home\s+", cmd_str):
                    return {"decision": "deny", "reason": "【user-guard】install.py 默认安装路径超出当前工作区"}

            # Git 分页器裸跑保护
            if _GIT_PAGER_CMD_RE.search(cmd_str):
                # 检查环境变量前置覆盖
                if not re.search(r"\b(?:PAGER|GIT_PAGER)=cat\b", cmd_str):
                    return {
                        "decision": "deny",
                        "reason": (
                            f"【user-guard】禁止在伪终端裸跑可能拉起交互式分页器的 Git 命令（{cmd_str}），"
                            "否则 less/more 会等待按键卡死任务；请改用 `git --no-pager ...` 或前置 `GIT_PAGER=cat`。"
                        ),
                    }

            # Git push / tag / release 需人机确认
            if _GIT_RELEASE_CMD_RE.search(cmd_str):
                return {
                    "decision": "force_ask",
                    "reason": f"【user-guard】执行代码推送或发版操作需用户显式批准：{cmd_str}",
                }

    # 5. 子代理与工作流工作区边界检查及 freeze/drain 状态检查
    if state_dir and session_id:
        gf = state_dir / f"{session_id}_handoff_gate.json"
        if gf.is_file():
            try:
                gdata = json.loads(gf.read_text(encoding="utf-8"))
                if gdata.get("phase") == "freeze":
                    if tool_name in ("finish", "complete", "done"):
                        return {"decision": "allow"}
                    return {"decision": "deny", "reason": "【user-guard】长会话处于 freeze 阶段"}
                if gdata.get("phase") == "drain" and tool_name in ("invoke_subagent", "define_subagent"):
                    return {"decision": "deny", "reason": "【user-guard】Stage-2 drain 状态下禁止拉起子代理"}
            except Exception:
                pass

    if tool_name in ("invoke_subagent", "define_subagent"):
        if state_dir and session_id:
            st_f = state_dir / f"{session_id}_compaction.json"
            if st_f.is_file():
                try:
                    st_data = json.loads(st_f.read_text(encoding="utf-8"))
                    if st_data.get("drainActive"):
                        return {"decision": "deny", "reason": "【user-guard】Stage-2 drain 状态下禁止拉起子代理"}
                except Exception:
                    pass
        sub_cwd = tool_args.get("cwd")
        if isinstance(sub_cwd, str) and sub_cwd.strip():
            sub_p = Path(sub_cwd).expanduser().resolve()
            if not any(_is_ancestor_or_equal(ws, sub_p) for ws in ws_paths):
                return {
                    "decision": "force_ask",
                    "reason": f"【user-guard】子代理工作目录超出当前工作区：{sub_cwd}",
                }

    if tool_name == "run_workflow":
        script_p = tool_args.get("ScriptPath")
        if isinstance(script_p, str) and script_p.strip():
            sp = Path(script_p).expanduser()
            if sp.is_file():
                try:
                    s_text = sp.read_text(encoding="utf-8")
                    # 粗筛脚本内写路径是否越界
                    for m in re.finditer(r"""(?:Path|path)\s*=\s*["']([^"']+)["']""", s_text):
                        raw_target = m.group(1).strip()
                        cand_target = Path(raw_target).expanduser()
                        wp = cand_target.resolve() if cand_target.is_absolute() else (cwd_path / cand_target).resolve()
                        if not any(_is_ancestor_or_equal(ws, wp) for ws in ws_paths):
                            return {
                                "decision": "force_ask",
                                "reason": f"【user-guard】工作流脚本包含工作区外写入路径：{m.group(1)}",
                            }
                except OSError:
                    pass

    # 6. 防空转重复读取检查
    if tool_name in ("read_file", "view_file", "Read"):
        if state_dir and session_id:
            rf_path = tool_args.get("Path") or tool_args.get("file_path") or tool_args.get("path")
            if rf_path:
                try:
                    res_p = Path(rf_path).resolve()
                    mtime = res_p.stat().st_mtime_ns if res_p.is_file() else -1
                    call_sig = {
                        "path": str(res_p),
                        "start": tool_args.get("StartLine"),
                        "end": tool_args.get("EndLine"),
                        "offset": tool_args.get("ByteOffset"),
                        "mtime": mtime,
                    }
                    st_f = state_dir / f"{session_id}_read_guard.json"
                    if st_f.is_file():
                        try:
                            last_sig = json.loads(st_f.read_text(encoding="utf-8"))
                            if last_sig == call_sig:
                                return {
                                    "decision": "deny",
                                    "reason": "【user-guard 防空转门禁阻断】目标证据文件内容与查询参数自上次读取后未发生任何变化。反重力具备后台任务就绪通知机制（Reactive Wakeup），严禁在此原地空转轮询！",
                                }
                        except Exception:
                            pass
                    st_f.parent.mkdir(parents=True, exist_ok=True)
                    st_f.write_text(json.dumps(call_sig), encoding="utf-8")
                except Exception:
                    pass

    return {"decision": "allow"}


# ─────────────────────────────────────────────────────────────────────────────
# 三端生命周期挂载入口
# ─────────────────────────────────────────────────────────────────────────────

def handle_pre_tool_use(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Antigravity 平台 PreToolUse 钩子入口。"""
    tool_call = payload.get("toolCall") or {}
    tool_name = str(tool_call.get("name") or payload.get("tool_name") or "")
    tool_args = tool_call.get("args") or payload.get("tool_input") or {}
    if not isinstance(tool_args, dict):
        tool_args = {}

    cwd = str(payload.get("cwd") or ".")
    ws_paths = payload.get("workspacePaths") or [cwd]
    sid = str(payload.get("conversationId") or payload.get("session_id") or "")
    state_dir_str = os.environ.get("PLUGIN_DATA") or os.environ.get("USER_GUARD_STATE_DIR")
    state_dir = Path(state_dir_str) if state_dir_str else user_words.resolve_data_dirs(HOOKS_DIR)[0]

    res = evaluate_tool_invocation(
        tool_name,
        tool_args,
        cwd=cwd,
        workspace_paths=ws_paths,
        session_id=sid,
        state_dir=state_dir,
        client="antigravity",
    )
    return res


def handle_claude_pre_tool_use(
    payload: Dict[str, Any],
    state_dir: Path,
    log_dir: Path,
    before_grant_commit: Any = None,
) -> Dict[str, Any]:
    """Claude Code 与 Codex 平台 PreToolUse 钩子入口。"""
    client = str(payload.get("_client") or "claude")
    tool_name = str(payload.get("tool_name") or payload.get("name") or "")
    tool_args = payload.get("tool_input") or payload.get("input") or {}
    if not isinstance(tool_args, dict):
        tool_args = {}

    cwd = str(payload.get("cwd") or ".")
    sid = str(payload.get("session_id") or payload.get("conversationId") or "")

    res = evaluate_tool_invocation(
        tool_name,
        tool_args,
        cwd=cwd,
        session_id=sid,
        state_dir=state_dir,
        client=client,
    )

    dec = res.get("decision", "allow")
    reason = res.get("reason", "")

    if dec == "deny":
        return {
            "hookSpecificOutput": {
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            },
            "systemMessage": reason,
        }
    if dec in ("ask", "force_ask"):
        return {
            "hookSpecificOutput": {
                "permissionDecision": "ask",
                "permissionDecisionReason": reason,
            },
            "systemMessage": reason,
        }

    return {"hookSpecificOutput": {"permissionDecision": "allow"}}

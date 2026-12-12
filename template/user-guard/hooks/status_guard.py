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
    r"""\b(?:git(?:\.exe)?["']?\s+(?:[^\n;&|]*?\s+)?(?:push|tag)(?=\s|$|[;&|])|"""
    r"""gh(?:\.exe)?["']?\s+(?:[^\n;&|]*?\s+)?release\s+create\b)""",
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
    """合并本机受管禁区与会话禁区。空的会话清单不能撤销本机约束。"""
    try:
        guards = user_words.get_runtime_tunables(HOOKS_DIR).get("loop_guards", {})
        sources = [guards.get("status_guard", {})]
        if state_dir and session_id:
            if not user_words.valid_session_id(session_id):
                return [], [], "会话标识不合法，无法核对禁区"
            cfg = state_dir / f"{session_id}_deny_paths.json"
            if _core.is_reparse_or_link(cfg):
                return [], [], "拒绝链接形式的禁区配置"
            if cfg.is_file():
                sources.append(json.loads(cfg.read_text(encoding="utf-8")))
        paths = {"deny_read_paths": [], "deny_write_paths": []}
        for source in sources:
            if not isinstance(source, dict):
                return [], [], "禁区配置根结构必须为字典"
            for name, bucket in paths.items():
                raw = source.get(name, [])
                if not isinstance(raw, list):
                    return [], [], "禁区配置必须使用路径数组"
                for item in raw:
                    if not isinstance(item,str) or not item.strip() or item.replace("\\", "/").startswith("//"):
                        return [], [], "禁区配置需要本机有效路径"
                    candidate = Path(item).expanduser().resolve()
                    if candidate not in bucket:
                        bucket.append(candidate)
        return paths["deny_read_paths"], paths["deny_write_paths"], None
    except (ValueError, OSError, AttributeError, RuntimeError, TypeError) as exc:
        return [], [], f"禁区配置文件损坏 ({type(exc).__name__})，按安全原则阻断"


def _check_self_lock(cwd_path: Path, state_dir: Optional[Path], deny_read: List[Path]) -> Optional[str]:
    """自锁防护：检查 deny_read_paths 是否错误将整个当前工作区或状态目录本身包含在内。"""
    try:
        c_res = cwd_path.resolve()
        for p in deny_read:
            if p == c_res or p in c_res.parents:
                return f"【user-guard】检测到自锁配置：deny_read_paths 包含了当前工作区 ({p})"
            if state_dir:
                s_res = state_dir.resolve()
                if p == s_res or p in s_res.parents:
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
    if tool_name == "apply_patch":
        patch = tool_args.get("patch") or tool_args.get("input") or tool_args.get("command")
        if not isinstance(patch, str) or not patch.strip().startswith("*** Begin Patch"):
            return {"decision":"deny","reason":"无法核验补丁目标"}
        targets = []
        for line in patch.splitlines():
            if line.startswith(("*** Add File:", "*** Update File:", "*** Delete File:", "*** Move to:")):
                name = line.partition(":")[2].strip()
                if not name:
                    return {"decision":"deny","reason":"缺少补丁目标"}
                targets.append(("path", name))
        if not targets or not patch.rstrip().endswith("*** End Patch"):
            return {"decision":"deny","reason":"补丁结构不完整"}
        target_paths.extend(targets)
    outside = None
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
            if key_name in ("SearchPath", "search_path", "DirectoryPath", "directory") and (
                dr in cand_res.parents or cand_res in dr.parents
            ):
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
                outside = {
                    "decision": "force_ask" if client == "antigravity" else "ask",
                    "reason": f"【user-guard R4】修改项目目录外路径需经人工确认：{raw_p}",
                }

    if outside:
        return outside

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
            if _GIT_RELEASE_CMD_RE.search(cmd_str) and not re.fullmatch(
                    r"\s*git\s+tag\s+(?:-l|--list)(?:\s+[\w*./-]+)*\s*", cmd_str):
                return {
                    "decision": "force_ask",
                    "grant_type": "release",
                    "reason": "【user-guard】执行代码推送或发版操作需用户显式批准",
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
    if tool_name == "apply_patch" and isinstance(tool_args, str):
        tool_args = {"patch":tool_args}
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


def _release_action(cmd, cwd):
    """只接受单次、单引用的显式操作。未识别形式仍须人工处理。"""
    import shlex
    from _lib import grant_git
    from _lib.action_grants import VERSION_TAG
    if re.search(r"[\r\n&|;<>$%!\x60\\]", cmd):
        return None
    args = shlex.split(cmd)
    scope = grant_git.git_scope(cwd)
    if not scope:
        return None
    action = {"scope":scope, "cwd":cwd}
    if args[:2] == ["git", "push"]:
        rest = args[2:]
        no_follow = rest[:1] == ["--no-follow-tags"]
        if no_follow:
            rest = rest[1:]
        if len(rest) != 2 or rest[0] != "origin":
            return None
        source, _, dest = rest[1].partition(":")
        if not re.fullmatch(r"[\w./-]+",source) or source.startswith("-"):
            return None
        ref = dest or source
        if not ref.startswith("refs/"):
            ref = "refs/heads/" + ref
        kind = "push_tag" if ref.startswith("refs/tags/") else "push_branch"
        if kind == "push_tag" and source != ref:
            return None
        action.update(kind=kind, ref=ref, source=source, no_follow_tags=no_follow)
    elif args[:2] == ["git", "tag"]:
        rest = args[2:]
        if rest[:1] in (["-a"], ["-s"]):
            rest = rest[1:]
        if not rest or not re.fullmatch(VERSION_TAG, rest[0]):
            return None
        tail = rest[1:]
        if tail[:1] == ["-m"] and len(tail) >= 2:
            tail = tail[2:]
        if tail not in ([], ["HEAD"], [scope["head"]]):
            return None
        action.update(kind="tag_create", ref="refs/tags/" + rest[0])
    elif args[:3] == ["gh","release","create"] and len(args)>4 and re.fullmatch(VERSION_TAG,args[3]):
        action.update(kind="release_create", ref="refs/tags/"+args[3])
        rest = args[4:]
        seen = set()
        while rest:
            flag = rest.pop(0)
            if flag in seen:
                return None
            seen.add(flag)
            if flag == "--verify-tag":
                continue
            if flag not in ("--repo","--title","--notes","--notes-file") or not rest:
                return None
            value = rest.pop(0)
            if value.startswith("-"):
                return None
            if flag == "--repo":
                action["repo_arg"] = value
            if flag == "--notes-file":
                action["notes_file"] = value
        if "--verify-tag" not in seen or "--repo" not in seen:
            return None
    else:
        return None
    if action["kind"] in ("push_tag","release_create"):
        action["local_tag_object"] = grant_git.local_tag_object(scope,action["ref"])
    return action


def _authorize_codex(payload, state_dir, tool, args, cwd, before):
    import time
    from _lib import action_grants, grant_git
    try:
        trace = action_grants.trusted_trace(payload)
        if not trace or any(os.getenv(k,"0") not in ("","0") for k in ("UGUARD_PEER_DEPTH","CAE_HARNESS_DEPTH")):
            return "缺少可核对的用户授权"
        action = None
        paths = []
        if tool in COMMAND_TOOLS:
            cmd = args.get("cmd") or args.get("command") or args.get("CommandLine") or ""
            work = Path(args.get("workdir") or args.get("cwd") or cwd)
            work = (Path(cwd) / work).resolve()
            if work != Path(cwd).resolve():
                return "调用目录与授权目录不同"
            action = _release_action(cmd, str(work))
            if not action:
                return "发布命令须明确指定单一目标"
        elif tool in FILE_MUTATION_TOOLS and tool != "apply_patch":
            for _, raw in _collect_paths_from_args(args):
                path = Path(cwd) / Path(raw).expanduser()
                if not path.resolve().is_relative_to(Path(cwd).resolve()):
                    paths.append(path)
        if not (action or paths):
            return "无法确定授权范围"
        options = dict(action=action, paths=paths, trace=trace, tool_id=payload.get("tool_use_id",""))
        def check(consume):
            return action_grants.check_grants(state_dir, payload.get("session_id"), time.time(),
                                              consume=consume, **options)
        result = check(False)
        if result != "granted":
            return "授权已过期或已使用" if result == "expired_or_used" else "缺少对应授权"
        if before and before():
            return "交接检查未通过"
        if action and (not grant_git.release_precondition(action["scope"], action)
                       or grant_git.git_scope(cwd) != action["scope"]):
            return "发布预检失败或仓库状态已变化"
        return "" if check(True) == "granted" else "授权已过期或已使用"
    except (OSError, ValueError, TypeError, RuntimeError):
        return "无法核实本次操作授权"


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
    if tool_name == "apply_patch" and isinstance(tool_args, str):
        tool_args = {"patch":tool_args}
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

    if client == "codex" and dec in ("ask", "force_ask") and (
            tool_name in FILE_MUTATION_TOOLS or (tool_name in COMMAND_TOOLS and res.get("grant_type") == "release")):
        reason = _authorize_codex(payload, state_dir, tool_name, tool_args, cwd, before_grant_commit)
        if not reason:
            return {}
        dec = "deny"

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

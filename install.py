#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
Antigravity、Codex、Claude Code 与 DeepSeek Harness 全局配置安装脚本（仅依赖 Python 3.11+ 标准库）。

主要功能：
1. 自动探测已安装客户端并按需同步配置（--app auto|all|both|antigravity|codex|claude|dsh）：
   - Antigravity：同步 ~/.gemini/config/plugins/user-guard 插件（含压缩后原话恢复、项目外写操作拦截、重复等待拦截与长会话交接钩子）、CLI 默认模型补缺与可选 Zotero MCP；
   - Codex：同步 ~/.codex/AGENTS.md（保留自定义尾段）、只读子代理、会话钩子、config.toml 工作区写沙箱与默认模型补缺及可选 Zotero MCP；
   - Claude Code：同步 ~/.claude/CLAUDE.md（保留自定义尾段）、只读子代理、生命周期钩子与托管技能，可选同步本地分流代理并停用 CC Switch 旧提示词；
   - DeepSeek Harness（DSH）：同步 ~/.dsh/AGENTS.md（保留自定义尾段）与托管技能，不改动登录凭据或 cordis.patch.yml。
2. 仅检测到单个客户端时提示是否先安装其他客户端；选择继续或传入 --yes 时直接完成当前客户端配置。
3. --probe-apps 只读探测客户端安装情况；--audit-upgrade 只读核查配置差异、CC Switch 卡片状态与本地模型列表。
4. 安装后默认以 -B 无字节码模式运行 tests/ 下回归测试（可通过 --skip-test 跳过）。
"""

import argparse
import contextlib
import contextvars
import copy
from dataclasses import dataclass, field
import datetime
import hashlib
import io
import importlib.metadata
import json
import os
import re
import shlex
import shutil
import signal
import stat
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

if sys.version_info < (3, 11):
    sys.stderr.write("[!] 错误：需要 Python 3.11 或更高版本 (Python 3.11+ is required).\n")
    raise SystemExit(2)

import tomllib
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Set, Tuple
from types import ModuleType
from urllib.parse import urlsplit

# 全平台强制标准流为 UTF-8
for _stream_name in ("stdin", "stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass

# 一、常量、路径与平台识别

IGNORED_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db", ".gitkeep"}
IGNORED_SUFFIXES = {".pyc", ".pyo", ".pyd"}
EFFORT_ORDER = ("minimal", "low", "medium", "high", "xhigh", "max", "ultra")
ZOTERO_ENV = {"ZOTERO_LOCAL": "true", "PYTHON_DOTENV_DISABLED": "1", "NO_PROXY": "localhost,127.0.0.1"}
UTF8_BOM = b"\xef\xbb\xbf"
REGRESSION_TIMEOUT_SECONDS = 1200


TOML_STRING = r'''(?:"(?:[^"\\\r\n]|\\.)*"|'[^'\r\n]*')'''
TOML_KEY = rf"(?:[A-Za-z0-9_-]+|{TOML_STRING})"
TOML_KEY_PATH = rf"{TOML_KEY}(?:[ \t]*\.[ \t]*{TOML_KEY})*"
TOML_TABLE = re.compile(rf"^[ \t]*(\[{{1,2}})[ \t]*({TOML_KEY_PATH})[ \t]*(\]{{1,2}})[ \t]*(?:#.*)?$")
TOML_ASSIGNMENT = re.compile(rf"^([ \t]*({TOML_KEY_PATH})[ \t]*=[ \t]*)(.*)$")
HOOK_PYTHON_FLAGS = ["-X", "utf8", "-I", "-B"]
PY_LAUNCHER_ARGS: Tuple[List[str], ...] = (["-3"], ["-3.14"], ["-3.13"], ["-3.12"], ["-3.11"])
POSIX_HOOK_PYTHON_NAMES: Tuple[str, ...] = (
    "python3", "python", "python3.14", "python3.13", "python3.12", "python3.11",
)
AGY_SINGLE_EFFORT_RE = re.compile(r"^(.+)-(minimal|low|medium|high|xhigh|max)$", re.IGNORECASE)
LEGACY_PYTHON_FLAGS = ([], ["-B"], ["-I", "-B"], HOOK_PYTHON_FLAGS)
HANDOFF_MARKER = re.compile(r"\[user-guard codex-handoff v1 mode=(advisory|enforce|off) compact_limit=([0-9]+)\]")
CLAUDE_HOOK_SCRIPTS = ("uguard_hook.py", "user_words.py", "session_context_loader.py", "status_guard.py", "reply_repeat_guard.py", "handoff_gate.py")
CODEX_HOOK_ENTRIES = ("uguard_hook.py", "session_context_loader.py", "status_guard.py", "reply_repeat_guard.py", "handoff_gate.py")
HOOK_LIB_FILES = (
    "__init__.py",
    "uguard_core.py",
    "fs_safety.py",
    "shell_lex.py",
    "adaptive_policy.py",
    "process_guard.py",
    "transcript_adapter.py",
    "hook_io.py",
)
CODEX_HOOK_LIB_FILES = (*HOOK_LIB_FILES, "action_grants.py", "grant_git.py")
CLAUDE_RETIRED_SCRIPTS = ("background_status.py", "read_delegation_guard.py", "receipts_stop.py")
UPSTREAM_ONLY_SKILLS = frozenset({"fleet-evolve"})
_CLIENT_RULE_BLOCK_RE = re.compile(r"<!--\s*@client:([A-Za-z,|\s]+?)\s*-->([\s\S]*?)<!--\s*@/client\s*-->")
_CLIENT_RULE_TAG_RE = re.compile(r"<!--\s*@(/client|client:([^>]*?))\s*-->")
_CLIENT_RULE_SCOPES: Dict[str, Set[str]] = {
    "antigravity": {"antigravity", "agy", "hooks"},
    "codex": {"codex", "hooks"},
    "claude": {"claude", "hooks"},
    "dsh": {"dsh"},
}
_ALL_CLIENT_RULE_SCOPES: Set[str] = set().union(*_CLIENT_RULE_SCOPES.values())


def _validate_client_rule_tags(text: str) -> None:
    depth = 0
    for match in _CLIENT_RULE_TAG_RE.finditer(text):
        directive = match.group(1)
        if directive == "/client":
            if depth == 0:
                raise ValueError("规则模板存在未配对的 <!-- @/client --> 闭合标记")
            depth -= 1
            continue
        if depth > 0:
            raise ValueError("规则模板不支持嵌套 <!-- @client:... --> 条件块")
        raw_tags = (match.group(2) or "").strip()
        tags = [tok.strip().lower() for tok in re.split(r"[,|]", raw_tags) if tok.strip()]
        if not tags:
            raise ValueError("规则模板存在空作用域的 <!-- @client: --> 标记")
        unknown = sorted(set(tags) - _ALL_CLIENT_RULE_SCOPES)
        if unknown:
            raise ValueError(f"规则模板包含未知 @client 作用域: {', '.join(unknown)}")
        depth += 1
    if depth != 0:
        raise ValueError("规则模板存在未闭合的 <!-- @client:... --> 条件块")


def render_rules_for_client(template_text: str, client: str = "") -> str:
    """按目标客户端裁剪规则模板中的条件块；client 为空时原样保留模板文本。"""
    normalized = template_text.replace("\r\n", "\n")
    c_key = (client or "").strip().lower()
    if not c_key:
        return normalized
    if c_key == "agy":
        c_key = "antigravity"
    active_scopes = _CLIENT_RULE_SCOPES.get(c_key)
    if active_scopes is None:
        return normalized
    _validate_client_rule_tags(normalized)

    def _replace_block(match: re.Match) -> str:
        tags = {tok.strip().lower() for tok in re.split(r"[,|]", match.group(1)) if tok.strip()}
        return match.group(2) if (tags & active_scopes) else ""

    rendered = _CLIENT_RULE_BLOCK_RE.sub(_replace_block, normalized)
    if _CLIENT_RULE_TAG_RE.search(rendered):
        raise ValueError("规则模板裁剪后仍残留未解析的 @client 标记")
    rendered = re.sub(r"[ \t]+\n", "\n", rendered)
    rendered = re.sub(r"\n{3,}", "\n\n", rendered)
    return rendered


def _bootstrap_is_link(path: Path) -> bool:
    """孤立环境缺少 uguard_core.py 时的最小符号链接与重解析点校验兜底。"""
    p = path if isinstance(path, Path) else Path(path)
    try:
        metadata = p.lstat()
    except OSError:
        return False
    mode = getattr(metadata, "st_mode", None)
    if isinstance(mode, int) and not isinstance(mode, bool):
        if stat.S_ISLNK(mode):
            return True
    else:
        try:
            if p.is_symlink():
                return True
        except OSError:
            pass
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attributes = getattr(metadata, "st_file_attributes", 0)
    if not (isinstance(attributes, int) and not isinstance(attributes, bool) and (attributes & reparse_flag)):
        return False
    tag = getattr(metadata, "st_reparse_tag", None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in (0x80000013, 0x80000017) or (0x9000001A <= tag <= 0x9000F01A and (tag & 0xFFFF0FFF) == 0x9000001A):
        return False
    return True


def _load_uguard_core(repo_root: Optional[Path] = None) -> Optional[ModuleType]:
    """零字节码只读加载单源核心原语 template/user-guard/hooks/_lib/uguard_core.py。"""
    base = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parent
    core_path = base / "template" / "user-guard" / "hooks" / "_lib" / "uguard_core.py"
    try:
        if any(_bootstrap_is_link(anc) for anc in (core_path, *core_path.parents)):
            return None
        if not core_path.is_file():
            return None
        mod = ModuleType("_install_uguard_core")
        mod.__file__ = str(core_path)
        exec(compile(core_path.read_bytes(), str(core_path), "exec"), mod.__dict__)
        return mod
    except (OSError, SyntaxError, ValueError, RuntimeError):
        return None


_UGUARD_CORE: Optional[ModuleType] = _load_uguard_core()


def _deep_merge_profile_overlay(base: Dict[str, Any], overlay: Dict[str, Any]) -> Dict[str, Any]:
    """合并本机 fleet_profile.local.json 覆盖层，委托 uguard_core 并保留孤立环境兜底。"""
    if _UGUARD_CORE is not None:
        return _UGUARD_CORE.merge_profile_overlay(base, overlay, clamp_safety=True)
    import math
    merged: Dict[str, Any] = copy.deepcopy(base)

    def _merge(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
        for k, v in src.items():
            if k == "schema_version":
                continue
            if k == "hook_safety" and isinstance(dst.get(k), dict):
                if not isinstance(v, dict):
                    continue
                orig_sub = copy.deepcopy(dst[k])
                _merge(dst[k], v)
                for bound_key, floor_val in (("wall_timeout_sec", 3), ("max_rss_mib", 256)):
                    if bound_key in orig_sub:
                        bv, mv = orig_sub.get(bound_key), dst[k].get(bound_key)
                        if isinstance(bv, (int, float)) and not isinstance(bv, bool) and math.isfinite(float(bv)):
                            if isinstance(mv, (int, float)) and not isinstance(mv, bool) and math.isfinite(float(mv)) and float(mv) > 0:
                                dst[k][bound_key] = max(floor_val, min(bv, mv))
                            else:
                                dst[k][bound_key] = bv
            elif isinstance(v, dict) and isinstance(dst.get(k), dict):
                _merge(dst[k], v)
            elif k in ("runtime_tunables", "loop_guards", "hook_safety") and isinstance(dst.get(k), dict):
                continue
            else:
                dst[k] = copy.deepcopy(v)

    _merge(merged, overlay)
    return merged


def _load_fleet_profile(repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """读取模型评估配置文件 fleet_profile.json（并叠加可选本机 fleet_profile.local.json 覆盖层）。"""
    env_override = os.environ.get("CAE_FLEET_PROFILE", "").strip()
    local_override = os.environ.get("CAE_FLEET_PROFILE_LOCAL", "").strip()
    candidates: List[Path] = []
    if env_override:
        candidates.append(Path(env_override).expanduser())
    base = repo_root if repo_root is not None else Path(__file__).resolve().parent
    candidates.append(base / "template/user-guard/skills/cae-harness/fleet_profile.json")
    local_override_path = Path(local_override).expanduser() if local_override else None
    for candidate in candidates:
        if _UGUARD_CORE is not None:
            loaded = _UGUARD_CORE.try_load_profile_with_local(
                candidate,
                require_base_schema_version=False,
                clamp_safety=True,
                local_path=local_override_path,
                allow_sibling_local=not bool(env_override),
                link_check=_is_link_or_junction,
            )
            if loaded is not None:
                return loaded
            continue
        try:
            if candidate.is_file() and not _is_link_or_junction(candidate):
                parsed = json.loads(candidate.read_text(encoding="utf-8-sig"))
                if isinstance(parsed, dict):
                    local_path: Optional[Path] = local_override_path
                    if local_path is None and not env_override:
                        local_path = candidate.parent / "fleet_profile.local.json"
                    if local_path is not None:
                        try:
                            if local_path.is_file() and not _is_link_or_junction(local_path):
                                local_doc = json.loads(local_path.read_text(encoding="utf-8-sig"))
                                if isinstance(local_doc, dict):
                                    parsed = _deep_merge_profile_overlay(parsed, local_doc)
                        except (OSError, UnicodeError, ValueError):
                            pass
                    return parsed
        except (OSError, UnicodeError, ValueError):
            continue
    return {}


def _default_claude_effort(repo_root: Optional[Path] = None) -> str:
    rules = _load_fleet_profile(repo_root).get("client_catalog_rules")
    cl_rules = rules.get("claude") if isinstance(rules, dict) else None
    val = str((cl_rules or {}).get("default_interactive_effort") or "xhigh").strip().lower() if isinstance(cl_rules, dict) else "xhigh"
    return val if val in {"low", "medium", "high", "xhigh", "max"} else "xhigh"


def _load_adaptive_policy_readonly(repo_root: Optional[Path] = None) -> Optional[ModuleType]:
    base_root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parent
    policy_path = base_root / "template/user-guard/hooks/_lib/adaptive_policy.py"
    if _is_link_or_junction(policy_path):
        raise ValueError(f"拒绝从符号链接或目录联接加载自适应策略模块: {policy_path}")
    if not policy_path.is_file():
        return None
    _validate_path(policy_path, directory=False, allow_hardlinks=True)
    try:
        mod = ModuleType("_install_adaptive_policy")
        mod.__file__ = str(policy_path)
        exec(compile(policy_path.read_text(encoding="utf-8"), str(policy_path), "exec"), mod.__dict__)
        return mod
    except (OSError, SyntaxError, ValueError, RuntimeError):
        return None


def _default_handoff_policy(
    client: str,
    repo_root: Optional[Path] = None,
    model_name: str = "",
    effort: str = "",
    explicit_window: Optional[int] = None,
) -> Tuple[str, int]:
    profile = _load_fleet_profile(repo_root)
    adaptive_policy = _load_adaptive_policy_readonly(repo_root)
    if adaptive_policy is not None:
        resolved = adaptive_policy.resolve_adaptive_handoff_policy(
            profile, client, model_name=model_name, effort=effort, explicit_window=explicit_window,
        )
        return str(resolved["default_mode"]), int(resolved["default_compact_limit"])
    tunables = profile.get("runtime_tunables")
    ht = tunables.get("handoff_thresholds") if isinstance(tunables, dict) else None
    cfg = ht.get(client) if isinstance(ht, dict) else None
    if not isinstance(cfg, dict):
        return "advisory", 0
    raw_mode = str(cfg.get("default_mode") or "advisory").strip().lower()
    mode = raw_mode if raw_mode in {"advisory", "enforce", "off"} else "advisory"
    raw_lim = cfg.get("default_compact_limit")
    limit = int(raw_lim) if isinstance(raw_lim, int) and not isinstance(raw_lim, bool) and raw_lim >= 0 else 0
    return mode, limit


def _is_mnt_windows_path(path_str: Optional[str]) -> bool:
    """在 POSIX/WSL 下判断可执行文件路径是否位于 /mnt/<盘符>/ 挂载的 Windows 侧"""
    if os.name == "nt" or not path_str:
        return False
    return bool(re.match(r"^/mnt/[a-zA-Z]/", path_str.replace("\\", "/")))


def _is_wsl() -> bool:
    if os.name == "nt":
        return False
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        return "microsoft" in Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8").lower()
    except (OSError, UnicodeError):
        return False


# 二、路径安全、原子读写与 TOML / JSON 配置处理


def _is_link_or_junction(path: Path) -> bool:
    if _UGUARD_CORE is not None:
        return bool(_UGUARD_CORE.is_reparse_or_link(path))
    return _bootstrap_is_link(path)


def _same_nonlink_path(left: Path, right: Path) -> bool:
    if not left.is_absolute() or not right.is_absolute():
        return False
    if left == right:
        return True
    try:
        for path in (left, right):
            if any(_is_link_or_junction(item) for item in (*path.parents, path)):
                return False
        return left.resolve() == right.resolve()
    except (OSError, RuntimeError, ValueError):
        return False


def _validate_path(path: Path, *, directory: bool, allow_hardlinks: bool = False) -> Path:
    """逐级检查真实目录，拒绝路径跳转和目标文件硬链接。"""
    path = path.expanduser().absolute()
    if ".." in path.parts:
        raise ValueError(f"安装路径不能包含未解析的上级目录: {path}")
    for ancestor in (*reversed(path.parents), path):
        if os.name == "nt":
            if ancestor.name.endswith((".", " ")):
                raise ValueError(f"Windows 安装路径不能包含以空格或点结尾的名称: {ancestor}")
            if re.search(r'[<>:"|?*\x00-\x1f]', ancestor.name) or re.fullmatch(
                r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?", ancestor.name, re.IGNORECASE,
            ):
                raise ValueError(f"Windows 安装路径包含保留名称或非法字符: {ancestor}")
        if _is_link_or_junction(ancestor):
            if ancestor == path:
                raise ValueError(f"安装目标是链接或目录联接，请指定真实路径: {ancestor}")
            raise ValueError(f"安装路径含祖先链接或目录联接，请指定真实路径: {ancestor}")
        try:
            metadata = ancestor.lstat()
        except FileNotFoundError:
            continue
        want_directory = ancestor != path or directory
        if want_directory and not stat.S_ISDIR(metadata.st_mode):
            raise ValueError(f"安装目标或其祖先必须为目录: {ancestor}")
        if not want_directory and not stat.S_ISREG(metadata.st_mode):
            raise ValueError(f"安装目标必须为普通文件: {ancestor}")
        if not want_directory and not allow_hardlinks and metadata.st_nlink > 1:
            has_unsafe = (
                _UGUARD_CORE.has_unsafe_hardlink(ancestor, metadata.st_nlink, link_check=_is_link_or_junction)
                if _UGUARD_CORE is not None and hasattr(_UGUARD_CORE, "has_unsafe_hardlink")
                else True
            )
            if has_unsafe:
                raise ValueError(f"安装目标存在硬链接，请指定独立文件: {ancestor}")
    return path


def _validate_tree_links(root: Path) -> None:
    """在镜像同步和缓存清理前检查整棵目录树中的链接。"""
    _validate_path(root, directory=True)
    if not root.is_dir():
        return

    def fail(error: OSError) -> None:
        raise error

    for parent, dirs, files in os.walk(root, onerror=fail, followlinks=False):
        for name in dirs + files:
            entry = Path(parent) / name
            if _is_link_or_junction(entry):
                raise ValueError(f"安装目标包含链接或目录联接，请先核对: {entry}")


def validate_install_target(target: Path, repo_root: Path) -> Path:
    """在镜像同步前核实绝对目标，拒绝源树、用户根目录和危险链接。"""
    resolved = _validate_path(target, directory=True).resolve()
    repo_root = repo_root.resolve()
    user_home = Path.home()
    user_root = user_home.resolve()
    protected = {
        user_root,
        user_root / ".gemini",
        user_root / ".gemini" / "config",
        user_root / ".gemini" / "config" / "plugins",
        user_root / ".codex",
        user_root / ".codex" / "skills",
        user_root / ".claude",
        user_root / ".claude" / "skills",
        user_root / ".dsh",
        user_root / ".dsh" / "skills",
    }
    configured_home = os.environ.get("CODEX_HOME", "").strip()
    if configured_home:
        codex_home = Path(configured_home).expanduser()
        codex_root = codex_home.resolve()
        protected.update((codex_root, codex_root / "skills"))
    if resolved in protected or resolved in user_root.parents:
        raise ValueError(f"安装目标不能是用户根目录或共享配置目录: {resolved}")
    if resolved == repo_root or resolved in repo_root.parents or repo_root in resolved.parents:
        raise ValueError(f"安装目标与源码仓库重叠: {resolved}")
    _validate_tree_links(resolved)
    return resolved


def validate_codex_home_target(codex_home: Path, repo_root: Path, label: str = "Codex") -> Path:
    """校验客户端配置主目录（支持默认目录或独立沙箱目录，拒绝源仓库重叠、用户主目录及链接重定向）"""
    resolved = _validate_path(codex_home, directory=True).resolve()
    repo_resolved = repo_root.resolve()
    user_root = Path.home().resolve()

    if resolved == user_root or resolved in user_root.parents:
        raise ValueError(f"{label} 目标目录不能是用户主目录或上级系统目录: {resolved}")
    gemini_root = user_root / ".gemini"
    if resolved == gemini_root or gemini_root in resolved.parents:
        raise ValueError(f"{label} 目标目录不能与反重力配置目录混用: {resolved}")
    if resolved == repo_resolved or resolved in repo_resolved.parents or repo_resolved in resolved.parents:
        raise ValueError(f"{label} 目标目录与源码仓库重叠: {resolved}")
    return resolved


class FileChange(NamedTuple):
    path: Path
    original: Optional[bytes]
    content: bytes


def _read_optional_bytes(path: Path, *, allow_hardlinks: bool = False) -> Optional[bytes]:
    path = _validate_path(path, directory=False, allow_hardlinks=allow_hardlinks)
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _decode_utf8(path: Path, raw: bytes) -> str:
    """接受 UTF-8 BOM，遇到损坏编码时在错误中标明原文件。"""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError(f"{path} 不是有效的 UTF-8，原文件已保留。") from exc


def _atomic_write(change: FileChange) -> None:
    """先核对旧内容，再委托 uguard_core 原子替换，避免中断留下半截文件或覆盖同期修改。"""
    path = _validate_path(change.path, directory=False)
    original, content = change.original, change.content
    if _read_optional_bytes(path) != original:
        raise ValueError(f"{path} 在安装期间发生变更，请重新运行安装器。")
    if content == original:
        return
    if _UGUARD_CORE is not None:
        target_mode = stat.S_IMODE(path.stat().st_mode) if original is not None else 0o600
        if os.name == "nt":
            target_mode |= stat.S_IWUSR
        if _read_optional_bytes(path) != original:
            raise ValueError(f"{path} 在安装期间发生变更，请重新运行安装器。")
        _UGUARD_CORE.atomic_write_bytes(
            path,
            content,
            mode=target_mode,
            fsync=True,
            reject_hardlink=True,
            link_check=_is_link_or_junction,
        )
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    _validate_path(path, directory=False)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        _validate_path(path, directory=False)
        if _read_optional_bytes(path) != original:
            raise ValueError(f"{path} 在安装期间发生变更，请重新运行安装器。")
        _validate_path(temp_path, directory=False)
        if original is not None:
            temp_path.chmod(stat.S_IMODE(path.stat().st_mode))
        temp_path.replace(path)
    finally:
        if temp_path is not None and temp_path.exists():
            # Windows 无法删除带只读属性的临时文件。
            _validate_path(temp_path, directory=False)
            temp_path.chmod(stat.S_IMODE(temp_path.stat().st_mode) | stat.S_IWUSR)
            temp_path.unlink()


def _apply_file_change(change: Optional[FileChange], dry_run: bool) -> None:
    if change is None:
        return
    if dry_run:
        print(f"[Dry-Run] 将更新 {change.path}")
    else:
        _atomic_write(change)
        print(f"[+] 已更新 {change.path}")


def _json_bytes(doc: Dict[str, Any]) -> bytes:
    return (json.dumps(doc, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def _preserve_text_format(content: bytes, original: Optional[bytes]) -> bytes:
    """重新生成 JSON 等文本时沿用原文件的 BOM 和换行格式。"""
    previous = original or b""
    if b"\r\n" in previous:
        content = content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return (UTF8_BOM if previous.startswith(UTF8_BOM) else b"") + content


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"JSON 中包含非法数值 {value}")


def _reject_duplicate_json_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 键重复: {key}")
        result[key] = value
    return result


def _read_json_object(path: Path, raw: Optional[bytes]) -> Dict[str, Any]:
    if raw is None:
        return {}
    try:
        result = json.loads(
            raw.decode("utf-8-sig"), object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_json_constant,
        )
        if not isinstance(result, dict):
            raise ValueError("顶层必须是对象")
        # JSON 数字溢出及未配对的 Unicode 代理项也须在写入前检出。
        _json_bytes(result)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"无法安全合并 {path}，原文件已保留: {exc}") from exc
    return result


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("\x7f", r"\u007f")


def _toml_key_parts(source: str) -> Tuple[str, ...]:
    table = tomllib.loads(f"[{source}]\n")
    parts = []
    while table:
        key, table = next(iter(table.items()))
        parts.append(key)
    return tuple(parts)


def _parse_toml(source: str, path: Path) -> Dict[str, Any]:
    try:
        return tomllib.loads(source)
    except (tomllib.TOMLDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"无法安全合并 {path}，原文件已保留: {exc}") from exc


def _toml_inline_table_end(line: str, start: int) -> Optional[int]:
    depth = 0
    cursor = start
    while cursor < len(line):
        char = line[cursor]
        if char in "\"'":
            string = re.match(TOML_STRING, line[cursor:])
            if string is None:
                return None
            cursor += string.end()
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return cursor
        cursor += 1
    return None


def _toml_inline_table_location(
    line: str, start: int, path: Tuple[str, ...],
) -> Optional[Tuple[int, int, Tuple[str, ...]]]:
    """沿嵌套内联表找到插入位置，缺失的子表可用点分键补齐。"""
    end = _toml_inline_table_end(line, start)
    if end is None:
        return None
    if not path:
        return start, end, ()
    cursor = start + 1
    while cursor < end:
        assignment = TOML_ASSIGNMENT.match(line[cursor:end])
        if assignment is None:
            break
        keys = _toml_key_parts(assignment[2])
        value_start = cursor + assignment.end(1)
        if path[:len(keys)] == keys and line[value_start] == "{":
            return _toml_inline_table_location(line, value_start, path[len(keys):])
        cursor = value_start
        depth = 0
        while cursor < end:
            char = line[cursor]
            if char in "\"'":
                string = re.match(TOML_STRING, line[cursor:])
                if string is None:
                    return None
                cursor += string.end()
                continue
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
            elif char == "," and depth == 0:
                cursor += 1
                break
            cursor += 1
    return start, end, path


def _toml_statement_end(lines: List[str], start: int, offset: int) -> int:
    """跳过多行值，避免把值中的文本当成表头或键。"""
    quote = ""
    depth = 0
    for index in range(start, len(lines)):
        line = lines[index][offset if index == start else 0:]
        pos = 0
        while pos < len(line):
            char = line[pos]
            if quote:
                if quote[0] == '"' and char == "\\":
                    pos += 2
                    continue
                if line.startswith(quote, pos):
                    pos += len(quote)
                    if len(quote) == 3:
                        while pos < len(line) and line[pos] == quote[0]:
                            pos += 1
                    quote = ""
                    continue
            elif char in "\"'":
                quote = char * (3 if line.startswith(char * 3, pos) else 1)
                pos += len(quote)
                continue
            elif char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
            elif char == "#":
                break
            pos += 1
        if not quote and not depth:
            return index
    return len(lines) - 1


class CodexConfig:
    """保留注释、BOM 与换行，在原 TOML 文本中补缺或替换指定字符串。"""

    def __init__(self, path: Path):
        self.path = path
        _validate_path(path, directory=False)
        self.original = _read_optional_bytes(path)
        self.source = _decode_utf8(path, self.original or b"")
        self.newline = "\r\n" if "\r\n" in self.source else "\n"
        self.data = _parse_toml(self.source, self.path)

    def _locations(self) -> Tuple[List[str], Dict[Tuple[str, ...], int], Dict[Tuple[str, ...], Tuple[int, re.Match]]]:
        parts = self.source.split("\n")
        lines = [part + "\n" for part in parts[:-1]]
        if parts[-1]:
            lines.append(parts[-1])
        tables: Dict[Tuple[str, ...], int] = {}
        assignments: Dict[Tuple[str, ...], Tuple[int, re.Match]] = {}
        section: Tuple[str, ...] = ()
        index = 0
        while index < len(lines):
            line = lines[index].rstrip("\r\n")
            header = TOML_TABLE.fullmatch(line)
            if header:
                section = _toml_key_parts(header[2])
                if header[1] == "[":
                    tables[section] = index
            assignment = TOML_ASSIGNMENT.fullmatch(line)
            if assignment:
                assignments[section + _toml_key_parts(assignment[2])] = (index, assignment)
                index = _toml_statement_end(lines, index, assignment.end(1))
            index += 1
        return lines, tables, assignments

    def _update(self, lines: List[str]) -> None:
        source = "".join(lines)
        self.data = _parse_toml(source, self.path)
        self.source = source

    def add_defaults(self, path: Tuple[str, ...], defaults: Dict[str, str]) -> None:
        section = self.data
        for key in path:
            section = section.get(key, {})
            if not isinstance(section, dict):
                raise ValueError(f"{self.path} 的 {'.'.join(path)} 配置必须为表")
        missing = [f"{key} = {value}" for key, value in defaults.items() if key not in section]
        if not missing:
            return
        lines, tables, assignments = self._locations()
        missing_lines = [line + self.newline for line in missing]
        inline_parent = next((
            path[:depth] for depth in range(len(path), 0, -1)
            if path[:depth] in assignments and assignments[path[:depth]][1][3].startswith("{")
        ), None)
        if not path:
            lines[0:0] = missing_lines
        elif path in tables:
            insert = tables[path] + 1
            if not lines[insert - 1].endswith("\n"):
                lines[insert - 1] += self.newline
            lines[insert:insert] = missing_lines
        elif inline_parent is not None:
            index, assignment = assignments[inline_parent]
            line = lines[index]
            location = _toml_inline_table_location(line, assignment.end(1), path[len(inline_parent):])
            if location is None:
                raise ValueError(f"{self.path} 的内联表 {'.'.join(path)} 需要手工补齐缺失配置")
            start, end, remaining = location
            if remaining:
                missing = [".".join(remaining) + "." + entry for entry in missing]
            insert = len(line[:end].rstrip(" \t"))
            separator = ", " if line[start + 1:insert].strip() else " "
            padding = " " if insert == end else ""
            lines[index] = line[:insert] + separator + ", ".join(missing) + padding + line[insert:]
        else:
            # 如果已有点分键，沿其所在的显式父表补缺，避免重定义点分键建立的表。
            existing = any(key[:len(path)] == path for key in assignments)
            if existing:
                parent = next((path[:depth] for depth in range(len(path) - 1, 0, -1) if path[:depth] in tables), ())
                insert = tables[parent] + 1 if parent else 0
                if insert and not lines[insert - 1].endswith("\n"):
                    lines[insert - 1] += self.newline
                prefix = ".".join(path[len(parent):]) + "."
                lines[insert:insert] = [prefix + line for line in missing_lines]
            else:
                if lines and not lines[-1].endswith("\n"):
                    lines[-1] += self.newline
                if lines and lines[-1].strip():
                    lines.append(self.newline)
                lines += [f"[{'.'.join(path)}]{self.newline}", *missing_lines]
        self._update(lines)

    def set_string(self, key: str, value: str) -> None:
        if key not in self.data:
            self.add_defaults((), {key: _toml_string(value)})
            return
        if self.data[key] == value:
            return
        lines, _, assignments = self._locations()
        if (key,) in assignments:
            index, assignment = assignments[(key,)]
            literal = re.fullmatch(rf"{TOML_STRING}([ \t]*(?:#.*)?)", assignment[3])
            if literal:
                ending = lines[index][len(lines[index].rstrip("\r\n")):]
                lines[index] = assignment[1] + _toml_string(value) + literal[1] + ending
                self._update(lines)
                return
        raise ValueError(f"{self.path} 的 {key} 不是可安全替换的单行字符串，原文件已保留")

    def change(self) -> Optional[FileChange]:
        updated = self.source.encode("utf-8")
        if (self.original or b"").startswith(UTF8_BOM):
            updated = UTF8_BOM + updated
        return FileChange(self.path, self.original, updated) if updated != (self.original or b"") else None

    def set_integer(self, key: str, value: int) -> None:
        if key not in self.data:
            self.add_defaults((), {key: str(value)})
        elif self.data[key] != value:
            lines, _, assignments = self._locations()
            location = assignments.get((key,))
            if location is None or not re.fullmatch(r"[0-9_]+[ \t]*(?:#.*)?", location[1][3]):
                raise ValueError(f"{self.path} 的 {key} 不是可安全替换的非负整数")
            index, assignment = location
            suffix = re.sub(r"^[0-9_]+", "", assignment[3])
            ending = lines[index][len(lines[index].rstrip("\r\n")):]
            lines[index] = assignment[1] + str(value) + suffix + ending
            self._update(lines)


# 三、客户端、WSL 互操作与 Python / Zotero 探测


def _first_executable(candidates: List[Path], *, windows: bool = False) -> Optional[str]:
    for candidate in candidates:
        try:
            if candidate.is_file() and (windows or os.access(candidate, os.X_OK)):
                return str(candidate)
        except OSError:
            continue
    return None


def _windows_app_binaries(home: Path, local_app: Path, name: str) -> Tuple[Optional[str], Optional[str]]:
    if name == "agy":
        cli = [home / ".gemini" / "bin" / "agy.exe", home / ".local" / "bin" / "agy.exe"]
        desktop = [
            local_app / "Programs" / "antigravity" / "Antigravity.exe",
            local_app / "Programs" / "Antigravity IDE" / "Antigravity IDE.exe",
        ]
    elif name == "codex":
        codex_dir = local_app / "OpenAI" / "Codex"
        cli = [
            home / ".local" / "share" / "codex-package" / "bin" / "codex.exe",
            home / ".local" / "bin" / "codex.exe",
            home / ".cargo" / "bin" / "codex.exe",
        ]
        desktop = [codex_dir / "Codex.exe"]
        try:
            if codex_dir.is_dir():
                scored_cx: List[Tuple[int, str, Path]] = []
                for entry in codex_dir.glob("bin/**/codex.exe"):
                    try:
                        st = entry.stat()
                    except OSError:
                        continue
                    if stat.S_ISREG(st.st_mode):
                        scored_cx.append((st.st_mtime_ns, str(entry), entry))
                scored_cx.sort(key=lambda row: (row[0], row[1]), reverse=True)
                cli += [row[2] for row in scored_cx]
        except OSError:
            pass
    elif name == "claude":
        cli = [home / ".local" / "bin" / f"claude{suffix}" for suffix in (".exe", "")]
        cli += [home / ".npm-global" / "bin" / f"claude{suffix}" for suffix in (".cmd", ".exe")]
        cli += [home / "AppData" / "Roaming" / "npm" / "claude.cmd"]
        desktop = []
    elif name == "cc-switch":
        program_files = Path("/mnt/c/Program Files") if os.name != "nt" else Path(os.environ.get("ProgramFiles") or "C:/Program Files")
        cli = []
        desktop = [
            local_app / "Programs" / "CC Switch" / "cc-switch.exe",
            local_app / "Programs" / "cc-switch" / "cc-switch.exe",
            program_files / "CC Switch" / "cc-switch.exe",
        ]
    elif name == "dsh":
        program_files = Path("/mnt/c/Program Files") if os.name != "nt" else Path(os.environ.get("ProgramFiles") or "C:/Program Files")
        cli = [local_app / "Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd",
               program_files / "DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd"]
        desktop = [
            local_app / "Programs" / "DeepSeek Harness" / "DeepSeek Harness.exe",
            program_files / "DeepSeek Harness" / "DeepSeek Harness.exe",
        ]
    else:
        return None, None
    return _first_executable(cli, windows=True), _first_executable(desktop, windows=True)


def _is_posix_native_cli_path(path_str: Optional[str]) -> bool:
    if not path_str:
        return False
    if _is_mnt_windows_path(path_str) or path_str.lower().endswith((".exe", ".cmd", ".bat")):
        return False
    try:
        resolved = str(Path(path_str).resolve())
    except OSError:
        return False
    if _is_mnt_windows_path(resolved) or resolved.lower().endswith((".exe", ".cmd", ".bat")):
        return False
    return True


def _native_cli(name: str, home: Path) -> Optional[str]:
    if name == "dsh":
        override = os.environ.get("CAE_DSH_BINARY")
        found = (shutil.which(override) or _first_executable([Path(override).expanduser()], windows=os.name == "nt")) if override else shutil.which("dsh")
        if found and (os.name == "nt" or _is_posix_native_cli_path(found)):
            return found
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local"))
        if name == "codex":
            standalone_cli = _first_executable([
                home / ".local" / "share" / "codex-package" / "bin" / "codex.exe",
                home / ".local" / "bin" / "codex.exe",
                home / ".cargo" / "bin" / "codex.exe",
            ], windows=True)
            if standalone_cli:
                return standalone_cli
            which_cli = shutil.which("codex.exe") or shutil.which("codex")
            if which_cli:
                which_norm = Path(which_cli).as_posix().lower()
                if "/microsoft/windowsapps/" not in which_norm and "/windowsapps/" not in which_norm and "/openai/codex/bin/" not in which_norm:
                    return which_cli
        local_cli, _ = _windows_app_binaries(home, local_app, name)
        found = local_cli or shutil.which(f"{name}.exe") or shutil.which(name)
        if name == "codex" and found and "/microsoft/windowsapps/" in Path(found).as_posix().lower():
            return None
        return found
    candidates = [home / ".local" / "bin" / name]
    if name == "agy":
        candidates.insert(0, home / ".gemini" / "bin" / name)
    elif name == "codex":
        candidates = [
            home / ".local" / "share" / "codex-package" / "bin" / name,
            home / ".local" / "bin" / name,
            home / ".cargo" / "bin" / name,
        ]
    if name == "claude":
        candidates.append(home / ".npm-global" / "bin" / name)
    if name == "dsh":
        candidates.append(Path("/opt/DeepSeek Harness/resources/runtime/cli/bin/dsh"))
    candidates += [Path("/usr/bin") / name, Path("/usr/local/bin") / name]
    found = _first_executable(candidates) or shutil.which(name)
    return found if _is_posix_native_cli_path(found) else None


def _is_windows() -> bool:
    return os.name == "nt"


def _newer_executable(candidate: str, current: str) -> bool:
    try:
        cand_st = Path(candidate).stat()
        curr_st = Path(current).stat()
    except OSError:
        return False
    return (cand_st.st_mtime_ns, candidate) > (curr_st.st_mtime_ns, current)


def _find_windows_codex_package() -> Tuple[Optional[str], Optional[str]]:
    """通过注册表只读读取当前用户的 Codex 应用包位置，不启动外部进程且零磁盘写入。"""
    if not _is_windows():
        return None, None
    try:
        import winreg

        key_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
        locations: List[Tuple[Tuple[int, ...], str]] = []
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as root_key:
            count = winreg.QueryInfoKey(root_key)[0]
            for idx in range(count):
                try:
                    sub_name = winreg.EnumKey(root_key, idx)
                except OSError:
                    continue
                if not sub_name.lower().startswith("openai.codex_"):
                    continue
                try:
                    with winreg.OpenKey(root_key, sub_name) as sub_key:
                        loc, _ = winreg.QueryValueEx(sub_key, "PackageRootFolder")
                except OSError:
                    continue
                if isinstance(loc, str) and loc.strip():
                    parts = sub_name.split("_")
                    ver = tuple(int(part) for part in parts[1].split(".") if part.isdigit()) if len(parts) > 1 else ()
                    locations.append((ver, loc.strip()))
        for _, location in sorted(locations, reverse=True):
            app = Path(location) / "app"
            cli = _first_executable([app / "resources" / "codex.exe"], windows=True)
            desktop = _first_executable([app / "Codex.exe"], windows=True)
            if cli or desktop:
                return cli, desktop
    except (ImportError, OSError, ValueError):
        pass
    return None, None


def _decode_wsl_reg_output(raw: bytes, reg_exe: str, reg_cwd: Optional[str]) -> Optional[str]:
    if raw.isascii():
        return raw.decode("ascii")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for value_name in ("OEMCP", "ACP"):
        try:
            cp_proc = subprocess.run(
                [reg_exe, "query", r"HKLM\SYSTEM\CurrentControlSet\Control\Nls\CodePage", "/v", value_name],
                cwd=reg_cwd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5,
            )
            if cp_proc.returncode == 0:
                cp_match = re.search(rf"{value_name}\s+REG_SZ\s+([0-9]+)".encode("ascii"), cp_proc.stdout)
                if cp_match:
                    cp_num = cp_match.group(1).decode("ascii")
                    return raw.decode("utf-8" if cp_num == "65001" else f"cp{cp_num}")
        except (LookupError, OSError, subprocess.SubprocessError, UnicodeDecodeError):
            continue
    return None


def _find_wsl_windows_codex_package() -> Tuple[Optional[str], Optional[str]]:
    """在 WSL2 中通过原生 reg.exe 只读读取 Windows Codex MSIX 应用包位置，零 PowerShell 缓存写入。"""
    if not _is_wsl():
        return None, None
    reg_exe = shutil.which("reg.exe")
    wslpath = shutil.which("wslpath")
    if not (reg_exe and wslpath):
        return None, None
    key_path = r"HKCU\Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    try:
        reg_parent = Path(reg_exe).parent
        reg_cwd = str(reg_parent) if reg_parent.is_dir() else None
        proc = subprocess.run(
            [reg_exe, "query", key_path, "/s", "/v", "PackageRootFolder"],
            cwd=reg_cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return None, None
        text = _decode_wsl_reg_output(proc.stdout, reg_exe, reg_cwd)
        if not text:
            return None, None
        locations: List[Tuple[Tuple[int, ...], str]] = []
        current_sub = ""
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if line.upper().startswith("HKEY_CURRENT_USER\\"):
                current_sub = line.rsplit("\\", 1)[-1].strip()
            elif current_sub.lower().startswith("openai.codex_") and "REG_SZ" in line and "PackageRootFolder" in line:
                loc = line.split("REG_SZ", 1)[1].strip()
                if loc:
                    parts = current_sub.split("_")
                    ver = tuple(int(part) for part in parts[1].split(".") if part.isdigit()) if len(parts) > 1 else ()
                    locations.append((ver, loc))
        for _, win_loc in sorted(locations, reverse=True):
            converted = subprocess.run(
                [wslpath, "-u", win_loc],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=5,
            )
            wsl_loc = converted.stdout.strip()
            if converted.returncode != 0 or not wsl_loc:
                continue
            app = Path(wsl_loc) / "app"
            cli = _first_executable([app / "resources" / "codex.exe"], windows=True)
            desktop = _first_executable([app / "Codex.exe"], windows=True)
            if cli or desktop:
                return cli, desktop
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None, None


def _probe_wsl_windows_profile_dir() -> Optional[Path]:
    """以 UTF-16 读取 Windows 用户主目录，再用 wslpath 转为本侧路径。"""
    if not _is_wsl():
        return None
    cmd_exe = shutil.which("cmd.exe")
    wslpath = shutil.which("wslpath")
    if not cmd_exe or not wslpath:
        return None
    try:
        profile = subprocess.run(
            [cmd_exe, "/d", "/u", "/c", "set", "USERPROFILE"],
            cwd=str(Path(cmd_exe).parent),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-16-le",
            timeout=5,
        )
        raw_out = profile.stdout.strip().lstrip("\ufeff")
        win_profile = raw_out
        for line in raw_out.splitlines():
            clean_line = line.strip()
            if clean_line.upper().startswith("USERPROFILE="):
                win_profile = clean_line.split("=", 1)[1].strip()
                break
        if profile.returncode != 0 or not PureWindowsPath(win_profile).is_absolute():
            return None
        converted = subprocess.run(
            [wslpath, "-u", win_profile],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5,
        )
        wsl_home = converted.stdout.strip()
        if converted.returncode != 0 or not wsl_home:
            return None
        profile_path = Path(wsl_home)
        return profile_path if profile_path.is_absolute() and profile_path.is_dir() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _wsl_distro_list(wsl: str, *options: str) -> Optional[List[str]]:
    try:
        result = subprocess.run([wsl, "--list", *options, "--quiet"], stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        if result.returncode != 0:
            return None
        # 不同版本的 wsl.exe 重定向输出可能是 UTF-16 或 UTF-8。
        if result.stdout.startswith((b"\xff\xfe", b"\xfe\xff")):
            encoding = "utf-16"
        else:
            encoding = "utf-16-le" if b"\0" in result.stdout else "utf-8-sig"
        names = [line.strip().lstrip("\ufeff").strip() for line in result.stdout.decode(encoding).splitlines()]
        return [name for name in names if name]
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _probe_windows_wsl() -> Dict[str, Any]:
    """只检查已运行发行版，避免只读探测启动已停止的 WSL 环境。"""
    result: Dict[str, Any] = {"status": "unknown", "installed_distros": [], "running_distros": [], "apps": {}}
    wsl = shutil.which("wsl.exe")
    if not wsl:
        return result
    installed = _wsl_distro_list(wsl)
    running = _wsl_distro_list(wsl, "--running")
    result["installed_distros"] = installed or []
    result["running_distros"] = running or []
    if installed is None or running is None:
        return result

    # --exec 不加载交互配置，不运行被探测的 CLI。
    script = (
        'is_native() { '
        '  local p="$1" r; [ -n "$p" ] && [ -f "$p" ] && [ -x "$p" ] || return 1; '
        '  r=$(readlink -f "$p" 2>/dev/null || printf "%s" "$p"); '
        '  case "$r" in /*) case "$r" in /mnt/[a-zA-Z]/*|*.[eE][xX][eE]|*.[cC][mM][dD]|*.[bB][aA][tT]) return 1;; esac;; *) return 1;; esac; '
        '  return 0; '
        '}; '
        'for name in agy codex claude dsh cc-switch; do '
        '  bin=; '
        '  for candidate in "$HOME/.gemini/bin/$name" "$HOME/.local/share/codex-package/bin/$name" "$HOME/.local/bin/$name" "$HOME/.cargo/bin/$name" '
        '    "$HOME/.npm-global/bin/$name" "/usr/local/bin/$name" "/usr/bin/$name" '
        '    "/opt/DeepSeek Harness/resources/runtime/cli/bin/$name" "$(command -v "$name" 2>/dev/null)"; do '
        '    if is_native "$candidate"; then bin=$candidate; break; fi; '
        '  done; '
        '  desk=; '
        '  if [ "$name" = agy ]; then '
        '    for dcand in "$HOME/.local/bin/antigravity" "/usr/local/bin/antigravity" "/usr/bin/antigravity" '
        '      "/usr/share/antigravity/antigravity" "/opt/antigravity/antigravity" "/opt/Antigravity/antigravity"; do '
        '      if is_native "$dcand"; then desk=$dcand; break; fi; '
        '    done; '
        '  fi; '
        '  trace=false; '
        '  if [ "$name" = agy ]; then '
        '    [ -d "$HOME/.gemini/config" ] || [ -d "$HOME/.gemini/antigravity-cli" ] '
        '      || [ -d "$HOME/.gemini/antigravity" ] || [ -d "$HOME/.config/Antigravity" ]; '
        '  elif [ "$name" = codex ]; then [ -d "$HOME/.codex" ]; '
        '  elif [ "$name" = claude ]; then [ -d "$HOME/.claude" ]; '
        '  elif [ "$name" = dsh ]; then [ -d "$HOME/.dsh" ]; '
        '  else [ -f "$HOME/.cc-switch/cc-switch.db" ]; fi && trace=true; '
        '  printf "%s\\t%s\\t%s\\t%s\\n" "$name" "$bin" "$trace" "$desk"; '
        'done'
    )
    complete = set(installed) == set(running)
    for distro in running:
        try:
            probe = subprocess.run(
                [wsl, "--distribution", distro, "--exec", "/bin/sh", "-c", script],
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            )
            if probe.returncode != 0:
                complete = False
                continue
            for line in probe.stdout.splitlines():
                fields = line.split("\t")
                if len(fields) in (3, 4) and fields[0] in {"agy", "codex", "claude", "dsh", "cc-switch"}:
                    name, binary, trace = fields[0], fields[1], fields[2]
                    desktop_bin = fields[3] if len(fields) == 4 else ""
                    entry: Dict[str, Any] = {
                        "distro": distro,
                        "binary": binary or None,
                        "config_dir_exists": trace == "true",
                    }
                    if desktop_bin:
                        entry["desktop_binary"] = desktop_bin
                    result["apps"].setdefault(name, []).append(entry)
            if any(not any(item["distro"] == distro for item in result["apps"].get(name, [])) for name in ("agy", "codex", "claude", "dsh", "cc-switch")):
                complete = False
        except (OSError, ValueError, subprocess.SubprocessError):
            complete = False
    result["status"] = "checked" if complete else "unknown"
    return result


def _run_readonly_cli_cmd(binary: str, args: List[str], *, timeout: int = 3) -> Tuple[Optional[int], str, str]:
    """以只读隔离参数执行轻量 CLI 查询命令（--help / plugin validate 等），带严格超时与零 stdin。"""
    cmd = (
        [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", binary, *args]
        if os.name == "nt" and Path(binary).suffix.lower() in {".cmd", ".bat"}
        else [binary, *args]
    )
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, "", ""


def _probe_dsh_hook_capability(dsh_bin: Optional[str]) -> Dict[str, Any]:
    """只读探测 DSH CLI 的生命周期钩子与插件/补丁能力（四值证据，区分原生文件沙箱与生命周期钩子）。"""
    info: Dict[str, Any] = {
        "hook_protocol": "no_lifecycle_hooks",
        "sandbox_enforced": "native_file_sandbox",
        "hard_hooks_supported": False,
        "evidence_state": "unknown_not_probed",
        "meta_update_trigger": "awaiting_upstream_dsh_hooks",
        "plugin_cli_detected": False,
        "patch_flag_detected": False,
        "dump_config_detected": False,
    }
    if not dsh_bin:
        return info
    try:
        cmd = (
            [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", dsh_bin, "--help"]
            if os.name == "nt" and Path(dsh_bin).suffix.lower() in {".cmd", ".bat"}
            else [dsh_bin, "--help"]
        )
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
        )
        help_txt = proc.stdout or ""
        rc = getattr(proc, "returncode", 0)
        rc_ok = not (isinstance(rc, int) and not isinstance(rc, bool) and rc != 0)
        if rc_ok:
            info["evidence_state"] = "unsupported"
            info["plugin_cli_detected"] = bool(re.search(r"\bplugin\b", help_txt))
            info["patch_flag_detected"] = "--patch" in help_txt
            info["dump_config_detected"] = "--dump-config" in help_txt
            if any(tok in help_txt for tok in ("PreToolUse", "SessionStart", "hooks.json", "--hooks")):
                info["hook_protocol"] = "lifecycle_hooks"
                info["hard_hooks_supported"] = True
                info["evidence_state"] = "detected_heuristic"
                info["meta_update_trigger"] = "ready_for_fleet_evolve_dsh_hooks"
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return info


def _parse_semver_tuple(raw: Any) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", str(raw or ""))
    return tuple(int(part) for part in nums[:3]) if nums else ()


_AGY_HOOK_EVENT_SIGNAL_RE = re.compile(r"^[A-Z][A-Za-z0-9]+$")


def _read_agy_hooks_doc_text() -> Optional[str]:
    """只读读取 Antigravity 内置 agy-customizations/docs/hooks.md（校验非符号链接），用于核实钩子事件声明。"""
    home = Path.home()
    for subdir in ("antigravity", "antigravity-ide", "antigravity-cli"):
        cand = home / ".gemini" / subdir / "builtin" / "skills" / "agy-customizations" / "docs" / "hooks.md"
        try:
            if not cand.is_file() or _is_link_or_junction(cand):
                continue
            parent = cand.parent
            linked = False
            while parent != home and parent != parent.parent:
                if _is_link_or_junction(parent):
                    linked = True
                    break
                parent = parent.parent
            if linked:
                continue
            return cand.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
    return None


def _probe_client_capabilities(
    detection: Dict[str, Any],
    cli_versions: Dict[str, Any],
    fleet_profile: Dict[str, Any],
    repo_root: Path,
    *,
    is_sandbox_run: bool,
    active_clients: Dict[str, bool],
    desktop_versions: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], bool]:
    """四客户端四值只读协议能力探针矩阵（仅探测与输出演进信号，不自动修改任何主体代码）。"""
    baselines_cfg = fleet_profile.get("client_capability_baselines")
    baselines = baselines_cfg.get("clients") if isinstance(baselines_cfg, dict) and isinstance(baselines_cfg.get("clients"), dict) else {}
    mode_guide_rel = str((baselines_cfg or {}).get("mode_guide_doc") or "docs/workflow-guide.md") if isinstance(baselines_cfg, dict) else "docs/workflow-guide.md"
    mode_guide_path = repo_root / mode_guide_rel
    mode_guide_text = ""
    if mode_guide_path.is_file() and not _is_link_or_junction(mode_guide_path):
        try:
            mode_guide_text = mode_guide_path.read_text(encoding="utf-8-sig").lower()
        except (OSError, UnicodeError):
            mode_guide_text = ""

    matrix: Dict[str, Any] = {}
    evolution_signals: List[Dict[str, Any]] = []
    manifest_failed = False

    for client_name in ("antigravity", "codex", "claude", "dsh"):
        base = baselines.get(client_name) if isinstance(baselines.get(client_name), dict) else {}
        det = detection.get(client_name) if isinstance(detection.get(client_name), dict) else {}
        binary = det.get("native_binary")
        cli_ver = cli_versions.get(client_name)
        tested_ver = base.get("tested_cli_version")
        desktop_ver = (desktop_versions or {}).get(client_name)
        tested_desktop_ver = base.get("tested_desktop_version")
        watch_signals = [str(s) for s in (base.get("probe_watch_signals") or ()) if isinstance(s, str) and s]
        deferred_map = base.get("deferred_or_excluded_capabilities") if isinstance(base.get("deferred_or_excluded_capabilities"), dict) else {}
        adapted_modes = [str(m) for m in (base.get("adapted_native_modes") or ()) if isinstance(m, str) and m]

        signal_states: Dict[str, str] = {sig: "unknown_not_probed" for sig in watch_signals}
        new_actionable_signals: List[str] = []
        tolerated_signals: List[str] = []
        manifest_validation: Optional[Dict[str, Any]] = None
        probe_status = "unknown_not_probed"

        if not is_sandbox_run and isinstance(binary, str) and binary.strip():
            rc, out_txt, err_txt = _run_readonly_cli_cmd(binary, ["--help"], timeout=3)
            combined_help = (out_txt + "\n" + err_txt).strip()
            agy_hooks_doc = _read_agy_hooks_doc_text() if client_name == "antigravity" else None
            if rc == 0 and combined_help:
                probe_status = "probed_help"
                for sig in watch_signals:
                    if client_name == "antigravity" and _AGY_HOOK_EVENT_SIGNAL_RE.match(sig):
                        if agy_hooks_doc is None:
                            signal_states[sig] = "unknown_not_probed"
                            continue
                        matched = bool(re.search(rf"\b{re.escape(sig)}\b", agy_hooks_doc))
                    else:
                        matched = (sig in combined_help) if sig.startswith("-") or "." in sig or " " in sig else bool(re.search(rf"\b{re.escape(sig)}\b", combined_help))
                    if matched:
                        signal_states[sig] = "detected_heuristic"
                        if sig in deferred_map:
                            tolerated_signals.append(sig)
                        else:
                            new_actionable_signals.append(sig)
                    else:
                        signal_states[sig] = "unsupported"
            if client_name == "antigravity":
                tpl_dir = repo_root / "template" / "user-guard"
                if tpl_dir.is_dir():
                    v_rc, v_out, v_err = _run_readonly_cli_cmd(
                        binary, ["plugin", "validate", "--strict", str(tpl_dir)], timeout=6,
                    )
                    if v_rc == 0:
                        manifest_validation = {"state": "supported_verified", "ok": True}
                    elif v_rc is not None:
                        manifest_validation = {"state": "unsupported", "ok": False, "detail": (v_err or v_out).strip()[:200]}
                        manifest_failed = True
                    else:
                        manifest_validation = {"state": "unknown_not_probed", "ok": None}
                if "plugin validate" in signal_states and manifest_validation is not None:
                    mv_state = manifest_validation.get("state")
                    if mv_state == "supported_verified":
                        signal_states["plugin validate"] = "supported_verified"
                        if "plugin validate" in deferred_map:
                            if "plugin validate" not in tolerated_signals:
                                tolerated_signals.append("plugin validate")
                        elif "plugin validate" not in new_actionable_signals:
                            new_actionable_signals.append("plugin validate")
                    elif mv_state == "unknown_not_probed":
                        signal_states["plugin validate"] = "unknown_not_probed"

        if client_name == "dsh" and det.get("hard_hooks_supported"):
            if "PreToolUse" not in new_actionable_signals and "hooks.json" not in new_actionable_signals:
                new_actionable_signals.append("dsh_lifecycle_hooks")
            if signal_states.get("PreToolUse") == "unknown_not_probed":
                signal_states["PreToolUse"] = "detected_heuristic"

        ver_cur = _parse_semver_tuple(cli_ver)
        ver_base = _parse_semver_tuple(tested_ver)
        dver_cur = _parse_semver_tuple(desktop_ver)
        dver_base = _parse_semver_tuple(tested_desktop_ver)
        cli_major_bump = bool(ver_cur and ver_base and ver_cur[0] > ver_base[0])
        desktop_major_bump = bool(dver_cur and dver_base and dver_cur[0] > dver_base[0])
        major_bump = cli_major_bump or desktop_major_bump

        missing_doc_modes: List[str] = []
        if mode_guide_text and adapted_modes:
            for m_name in adapted_modes:
                if m_name.lower() not in mode_guide_text:
                    missing_doc_modes.append(m_name)

        if new_actionable_signals or major_bump:
            drift_state = "drift_needs_adapter"
        elif tolerated_signals or (ver_cur and ver_base and ver_cur > ver_base) or (dver_cur and dver_base and dver_cur > dver_base):
            drift_state = "drift_tolerated"
        else:
            drift_state = "aligned"

        entry: Dict[str, Any] = {
            "active": bool(active_clients.get(client_name, False)),
            "probe_status": probe_status,
            "cli_version": cli_ver,
            "tested_cli_version": tested_ver,
            "desktop_version": desktop_ver,
            "tested_desktop_version": tested_desktop_ver,
            "major_version_jump": major_bump,
            "hook_protocol": det.get("hook_protocol") if client_name == "dsh" else base.get("hook_protocol"),
            "drift_state": drift_state,
            "signals": signal_states,
            "actionable_signals": new_actionable_signals,
            "tolerated_signals": tolerated_signals,
            "missing_mode_guide_entries": missing_doc_modes,
        }
        if manifest_validation is not None:
            entry["manifest_validation"] = manifest_validation
        matrix[client_name] = entry

        if active_clients.get(client_name, False):
            if client_name == "dsh" and det.get("hard_hooks_supported"):
                evolution_signals.append({
                    "code": "evolve_dsh_hard_hooks",
                    "client": "dsh",
                    "evidence_state": det.get("evidence_state") or "detected_heuristic",
                    "requires_doc_update": True,
                    "detail": "DSH CLI --help 检出生命周期钩子关键词（启发式探测），建议立项评估硬钩子适配并补齐实测用例",
                })
            if new_actionable_signals or major_bump:
                evolution_signals.append({
                    "code": f"evolve_{client_name}_capabilities",
                    "client": client_name,
                    "evidence_state": "detected_heuristic",
                    "signals": new_actionable_signals,
                    "major_version_jump": major_bump,
                    "requires_doc_update": True,
                    "detail": f"{client_name} 检测到未豁免新能力信号或主版本跃迁，建议在 fleet-evolve 评估并更新适配与模式指南",
                })
            if missing_doc_modes:
                evolution_signals.append({
                    "code": "update_mode_workflow_guide",
                    "client": client_name,
                    "evidence_state": "supported_verified",
                    "missing_modes": missing_doc_modes,
                    "doc": mode_guide_rel,
                    "requires_doc_update": True,
                    "detail": f"{mode_guide_rel} 尚未涵盖 {client_name} 已登记的原生模式: {', '.join(missing_doc_modes)}",
                })

    return matrix, evolution_signals, manifest_failed


def detect_installed_apps() -> Dict[str, Any]:
    """
    只读探测四端客户端与 CC Switch（区分本侧原生与跨子系统互操作）。
    """
    home = Path.home()
    gemini_root = home / ".gemini"
    configured_codex = os.environ.get("CODEX_HOME", "").strip()
    codex_root = Path(configured_codex).expanduser() if configured_codex else (home / ".codex")
    claude_root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser()
    dsh_root = Path(os.environ.get("DSH_HOME") or home / ".dsh").expanduser()
    cc_db = home / ".cc-switch" / "cc-switch.db"

    wsl = _is_wsl()
    windows_home = _probe_wsl_windows_profile_dir() if wsl else None
    wsl_probe = _probe_windows_wsl() if os.name == "nt" else None

    def _prefer_codex_package_binaries(
        cur_cli: Optional[str],
        cur_desktop: Optional[str],
        pkg_cli: Optional[str],
        pkg_desktop: Optional[str],
        user_home: Optional[Path],
    ) -> Tuple[Optional[str], Optional[str]]:
        standalone_bins = set()
        if user_home is not None:
            for user_bin in (
                user_home / ".local" / "share" / "codex-package" / "bin" / "codex.exe",
                user_home / ".local" / "bin" / "codex.exe",
                user_home / ".cargo" / "bin" / "codex.exe",
            ):
                try:
                    standalone_bins.add(str(user_bin.resolve()).lower())
                except OSError:
                    standalone_bins.add(str(user_bin).lower())
        cli_norm = ""
        if cur_cli:
            try:
                cli_norm = str(Path(cur_cli).resolve()).lower()
            except OSError:
                cli_norm = cur_cli.lower()
        if pkg_cli and (not cur_cli or (cli_norm not in standalone_bins and _newer_executable(pkg_cli, cur_cli))):
            cur_cli = pkg_cli
        if pkg_desktop and (not cur_desktop or _newer_executable(pkg_desktop, cur_desktop)):
            cur_desktop = pkg_desktop
        return cur_cli, cur_desktop

    def app_info(name: str, config_dir_exists: bool) -> Dict[str, Any]:
        cli = _native_cli(name, home)
        desktop = None
        if os.name == "nt":
            local_app = Path(os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local"))
            _, desktop = _windows_app_binaries(home, local_app, name)
            if name == "codex":
                pkg_cli, pkg_desktop = _find_windows_codex_package()
                cli, desktop = _prefer_codex_package_binaries(cli, desktop, pkg_cli, pkg_desktop, home)
        elif name == "agy":
            cand_desk = _first_executable([
                home / ".local/bin/antigravity",
                Path("/usr/local/bin/antigravity"),
                Path("/usr/bin/antigravity"),
                Path("/usr/share/antigravity/antigravity"),
                Path("/opt/antigravity/antigravity"),
                Path("/opt/Antigravity/antigravity"),
            ])
            desktop = cand_desk if _is_posix_native_cli_path(cand_desk) else None

        evidence = []
        interop_complete = not wsl
        if wsl:
            found = shutil.which(name)
            win_cli = shutil.which(f"{name}.exe") or (found if _is_mnt_windows_path(found) else None)
            if name == "codex" and win_cli and "/microsoft/windowsapps/" in Path(win_cli).as_posix().lower():
                win_cli = None
            win_desktop = None
            trace = False
            if windows_home is not None:
                interop_complete = True
                known_cli, win_desktop = _windows_app_binaries(windows_home, windows_home / "AppData" / "Local", name)
                win_cli = win_cli or known_cli
                config_name = {"agy": ".gemini", "codex": ".codex", "claude": ".claude", "dsh": ".dsh", "cc-switch": ".cc-switch"}[name]
                trace = (windows_home / config_name).is_dir()
            if name == "codex":
                pkg_cli, pkg_desktop = _find_wsl_windows_codex_package()
                win_cli, win_desktop = _prefer_codex_package_binaries(win_cli, win_desktop, pkg_cli, pkg_desktop, windows_home)
            evidence.append({"binary": win_cli, "desktop_binary": win_desktop, "config_dir_exists": trace})
        elif wsl_probe is not None:
            evidence = wsl_probe["apps"].get(name, [])
            interop_complete = wsl_probe["status"] == "checked"
        executable = bool(cli or desktop)
        interop_available = any(item.get("binary") or item.get("desktop_binary") for item in evidence)
        return {
            "native_installed": executable,
            "native_binary": cli,
            "native_desktop_binary": desktop,
            "native_config_dir_exists": config_dir_exists,
            "native_status": "executable_detected" if executable else ("config_only" if config_dir_exists else "not_detected"),
            "interop_available": interop_available,
            "interop_status": "executable_detected" if interop_available else ("not_detected" if interop_complete else "unknown"),
            "interop_evidence": evidence,
            "authentication_status": "not_checked",
        }

    ag = app_info(
        "agy",
        any((gemini_root / sub).is_dir() for sub in ("antigravity", "antigravity-cli", "config"))
        or (os.name != "nt" and (home / ".config" / "Antigravity").is_dir()),
    )
    cx = app_info("codex", codex_root.is_dir())
    cl = app_info("claude", claude_root.is_dir())
    dsh = app_info("dsh", dsh_root.is_dir())
    cc = app_info("cc-switch", cc_db.is_file())
    ag["target_plugin_dir"] = str(gemini_root / "config" / "plugins" / "user-guard")
    cx["target_codex_home"] = str(codex_root)
    cl["target_claude_home"] = str(claude_root)
    dsh["target_dsh_home"] = str(dsh_root)
    dsh.update(_probe_dsh_hook_capability(dsh.get("native_binary")))
    cc.update(db_path=str(cc_db), db_exists=cc_db.is_file())
    ag_native, cx_native = ag["native_installed"], cx["native_installed"]
    cl_native = cl["native_installed"]

    if dsh["native_installed"] and (ag_native or cx_native or cl_native):
        recommended = "all"
    elif cl_native and (ag_native or cx_native):
        recommended = "all"
    elif ag_native and cx_native:
        recommended = "both"
    elif ag_native:
        recommended = "antigravity"
    elif cx_native:
        recommended = "codex"
    elif cl_native:
        recommended = "claude"
    elif dsh["native_installed"]:
        recommended = "dsh"
    else:
        recommended = "none"

    zotero_exe = detect_zotero_mcp_executable()

    return {
        "platform": sys.platform,
        "os_name": os.name,
        "is_wsl": wsl,
        "wsl_probe": wsl_probe,
        "antigravity": ag,
        "codex": cx,
        "claude": cl,
        "dsh": dsh,
        "cc_switch": cc,
        "zotero_mcp_detected": zotero_exe,
        "recommended_app_mode": recommended,
        "single_app_only_on_host": (
            sum(bool(info["native_installed"]) for info in (ag, cx, cl, dsh)) == 1
            and all(info["native_installed"] or info["interop_status"] == "not_detected" for info in (ag, cx, cl, dsh))
        ),
    }


def _hook_python_candidates() -> List[Tuple[str, str, List[str]]]:
    """从安装器自己的 PATH 和当前解释器发现候选，不读取钩子注册表。"""
    candidates: List[Tuple[str, str, List[str]]] = []
    path_dirs = []
    for entry in os.get_exec_path():
        directory = Path(entry.strip().strip('"') if os.name == "nt" else entry)
        if directory.is_absolute():
            path_dirs.append(directory)
    if os.name == "nt":
        seen_py: Set[str] = set()
        for directory in path_dirs:
            path = directory / "python.exe"
            if not any(part.lower() == "windowsapps" for part in path.parts) and path.is_file():
                norm_path = str(path).lower()
                if norm_path not in seen_py:
                    seen_py.add(norm_path)
                    candidates.append(("python.exe", str(path), []))
        seen_launcher: Set[str] = set()
        for directory in path_dirs:
            path = directory / "py.exe"
            if not any(part.lower() == "windowsapps" for part in path.parts) and path.is_file():
                norm_path = str(path).lower()
                if norm_path not in seen_launcher:
                    seen_launcher.add(norm_path)
                    for launcher_args in PY_LAUNCHER_ARGS:
                        candidates.append(("py.exe", str(path), list(launcher_args)))
    else:
        posix_dirs = [directory for directory in path_dirs if not _is_mnt_windows_path(str(directory))]
        seen_posix: Set[Tuple[str, str]] = set()
        for name in POSIX_HOOK_PYTHON_NAMES:
            for directory in posix_dirs:
                hit = shutil.which(name, path=str(directory))
                if hit and (name, hit) not in seen_posix and _is_posix_native_cli_path(hit):
                    seen_posix.add((name, hit))
                    candidates.append((name, hit, []))
    if sys.executable and (os.name == "nt" or _is_posix_native_cli_path(sys.executable)):
        candidates.append(("", sys.executable, []))
    return candidates


def _is_working_python_cmd(executable: str, launcher_args: List[str]) -> bool:
    """只执行安装器发现的解释器，并只传入固定版本探测参数。"""
    if not Path(executable).is_absolute() or launcher_args not in ([], *PY_LAUNCHER_ARGS):
        return False
    if os.name != "nt" and not _is_posix_native_cli_path(executable):
        return False
    try:
        proc = subprocess.run(
            [executable, *launcher_args, *HOOK_PYTHON_FLAGS,
             "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
        )
        return proc.returncode == 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def detect_hook_python_command(*, antigravity: bool = False) -> str:
    """生成宿主钩子可调用的 Python 命令。Windows 反重力要求 PATH 前缀。"""
    flags = " ".join(HOOK_PYTHON_FLAGS)
    for name, executable, launcher_args in _hook_python_candidates():
        if not name:
            continue
        shell_path = shutil.which(name)
        if (
            shell_path
            and (os.name == "nt" or _is_posix_native_cli_path(shell_path))
            and _same_nonlink_path(Path(shell_path), Path(executable))
            and _is_working_python_cmd(executable, launcher_args)
        ):
            return " ".join([name, *launcher_args, flags])
    if antigravity and os.name == "nt":
        raise ValueError("Windows 反重力钩子需要 PATH 中可执行的 Python 3.11+（python.exe 或 py.exe -3 / -3.14..-3.11）。")
    executable = f'"{sys.executable}"' if os.name == "nt" else shlex.quote(sys.executable)
    return f"{executable} {flags}"


def _is_usable_zotero_binary(path_str: Optional[str]) -> bool:
    return bool(path_str) and (os.name == "nt" or _is_posix_native_cli_path(path_str))


def detect_zotero_mcp_executable(explicit_cmd: str = "") -> Optional[str]:
    """动态探测本机是否存在可用的 zotero-mcp 可执行文件（零个人路径硬编码）。"""
    def _which_usable(cmd_name: str) -> Optional[str]:
        hit = shutil.which(cmd_name)
        if _is_usable_zotero_binary(hit):
            return hit
        if hit and os.name != "nt":
            for part in os.environ.get("PATH", "").split(os.pathsep):
                if not part or _is_mnt_windows_path(part):
                    continue
                cand = Path(part) / cmd_name
                if cand.is_file() and _is_usable_zotero_binary(str(cand)) and os.access(cand, os.X_OK):
                    return str(cand)
        return None

    if explicit_cmd:
        explicit_path = Path(explicit_cmd).expanduser()
        if explicit_path.is_file() and _is_usable_zotero_binary(str(explicit_path)):
            return str(explicit_path.resolve())
        return _which_usable(explicit_cmd)

    in_path = _which_usable("zotero-mcp")
    if in_path:
        return in_path

    home = Path.home()
    exe_names = ["zotero-mcp.exe", "zotero-mcp"] if os.name == "nt" else ["zotero-mcp"]
    venv_subdirs = ("Scripts", "bin") if os.name == "nt" else ("bin",)

    # 1. 扫描 ~/.local/share/codex-tools/zotero-mcp-* 虚拟环境
    codex_tools_dir = home / ".local" / "share" / "codex-tools"
    candidates: List[Path] = []
    try:
        for venv_dir in sorted(codex_tools_dir.glob("zotero-mcp*"), reverse=True):
            candidates.extend(venv_dir / ".venv" / subdir / name
                              for subdir in venv_subdirs for name in exe_names)
    except OSError:
        pass

    # 2. 扫描常见 pipx / uv / user local bin 路径
    common_bins = [
        home / ".local" / "bin",
        home / "pipx" / "venvs" / "zotero-mcp" / ("Scripts" if os.name == "nt" else "bin"),
        home / ".local" / "pipx" / "venvs" / "zotero-mcp" / ("Scripts" if os.name == "nt" else "bin"),
    ]
    candidates.extend(directory / name for directory in common_bins for name in exe_names)
    usable_candidates = [item for item in candidates if _is_usable_zotero_binary(str(item))]
    found = _first_executable(usable_candidates, windows=os.name == "nt")
    if _is_usable_zotero_binary(found):
        return str(Path(found).resolve())

    # 3. 兼容从本机 ~/.codex/config.toml 中读取已验证存在的 zotero 路径
    configured_home = os.environ.get("CODEX_HOME", "").strip()
    codex_root = Path(configured_home).expanduser() if configured_home else home / ".codex"
    codex_cfg = codex_root / "config.toml"
    if codex_cfg.is_file():
        try:
            raw_codex_cfg = _read_optional_bytes(codex_cfg, allow_hardlinks=True)
            if raw_codex_cfg is None:
                return None
            cfg = _parse_toml(raw_codex_cfg.decode("utf-8-sig"), codex_cfg)
            command = cfg.get("mcp_servers", {}).get("zotero", {}).get("command")
            if isinstance(command, str):
                candidate = Path(command).expanduser()
                if (
                    candidate.is_absolute()
                    and _is_usable_zotero_binary(str(candidate))
                    and _first_executable([candidate], windows=os.name == "nt")
                ):
                    return str(candidate.resolve())
        except (AttributeError, OSError, ValueError, RuntimeError):
            pass

    return None


# 四、反重力插件镜像、MCP 与默认模型同步


def should_ignore_template_item(path: Path) -> bool:
    if path.name == "fleet_profile.local.json":
        return True
    if len(path.parts) >= 2 and path.parts[0] == "hooks" and path.parts[1] in ("state", "logs"):
        return True
    if len(path.parts) >= 2 and path.parts[0] == "skills" and path.parts[1] in UPSTREAM_ONLY_SKILLS:
        return True
    return any(part in IGNORED_NAMES for part in path.parts) or path.suffix.lower() in IGNORED_SUFFIXES


def _template_files(template_dir: Path) -> List[Path]:
    return [
        item for item in sorted(template_dir.rglob("*"))
        if not should_ignore_template_item(item.relative_to(template_dir)) and item.is_file()
    ]


def _extra_mirror_files(template_dir: Path) -> Dict[Path, Path]:
    """返回须随镜像一同下发至独立运行目录的共享原语文件映射（目标相对路径 -> 单源文件路径）。"""
    extras: Dict[Path, Path] = {}
    plugin_core = template_dir / "hooks" / "_lib" / "uguard_core.py"
    if plugin_core.is_file():
        if (template_dir / "skills" / "cae-harness" / "scripts" / "_harness").is_dir():
            rel = Path("skills/cae-harness/scripts/_harness/uguard_core.py")
            if not (template_dir / rel).is_file():
                extras[rel] = plugin_core
        if (template_dir / "skills" / "cae-axioms" / "scripts" / "_axiom_lib").is_dir():
            rel = Path("skills/cae-axioms/scripts/_axiom_lib/uguard_core.py")
            if not (template_dir / rel).is_file():
                extras[rel] = plugin_core
    elif template_dir.name == "cae-harness" and (template_dir / "scripts" / "_harness").is_dir():
        sibling_core = template_dir.parent.parent / "hooks" / "_lib" / "uguard_core.py"
        rel = Path("scripts/_harness/uguard_core.py")
        if not (template_dir / rel).is_file():
            if not sibling_core.is_file():
                raise FileNotFoundError(f"缺少共享安全原语单源 hooks/_lib/uguard_core.py: {sibling_core}")
            extras[rel] = sibling_core
    elif template_dir.name == "cae-axioms" and (template_dir / "scripts" / "_axiom_lib").is_dir():
        sibling_core = template_dir.parent.parent / "hooks" / "_lib" / "uguard_core.py"
        rel = Path("scripts/_axiom_lib/uguard_core.py")
        if not (template_dir / rel).is_file():
            if not sibling_core.is_file():
                raise FileNotFoundError(f"缺少共享安全原语单源 hooks/_lib/uguard_core.py: {sibling_core}")
            extras[rel] = sibling_core
    return extras


def _template_mirror_entries(template_dir: Path) -> List[Tuple[Path, Path]]:
    """统一镜像清单构造器：合并模板树文件与附加独立原语（如 _harness/uguard_core.py 与 _axiom_lib/uguard_core.py）。"""
    entries: List[Tuple[Path, Path]] = [
        (item, item.relative_to(template_dir)) for item in _template_files(template_dir)
    ]
    seen_rels = {rel for _, rel in entries}
    for rel, src in sorted(_extra_mirror_files(template_dir).items(), key=lambda pair: pair[0].as_posix()):
        if rel not in seen_rels:
            entries.append((src, rel))
            seen_rels.add(rel)
    return entries


def _hook_lib_manifest(hooks_template_dir: Path, names: Tuple[str, ...] = HOOK_LIB_FILES) -> List[Tuple[Path, str]]:
    """统一返回 hooks/_lib 共享库清单（按存在性保护并行扩展期）。"""
    src_lib_dir = hooks_template_dir / "_lib"
    return [
        (src_lib_dir / lib_name, f"hooks/_lib/{lib_name}")
        for lib_name in names
        if (src_lib_dir / lib_name).is_file()
    ]


def _managed_skill_manifest(template_dir: Path, skill_names: Optional[List[str]] = None) -> List[Tuple[Path, str]]:
    """统一返回受管课题技能清单（含独立目录原语如 _harness/uguard_core.py 与 _axiom_lib/uguard_core.py）。"""
    names = _managed_skill_names(template_dir) if skill_names is None else skill_names
    result: List[Tuple[Path, str]] = []
    for sname in names:
        skill_dir = template_dir / "skills" / sname
        if not skill_dir.is_dir():
            continue
        for src, rel in _template_mirror_entries(skill_dir):
            result.append((src, f"skills/{sname}/{rel.as_posix()}"))
    return result


def _cc_router_template_sources(template_dir: Path) -> List[Tuple[Path, str]]:
    """统一返回 Claude 本地路由器模板清单（同步与体检共享，含 uguard_core.py）。"""
    sources: List[Tuple[Path, str]] = [(source, source.name) for source in _template_files(template_dir)]
    uguard_core = template_dir.parent.parent / "user-guard" / "hooks" / "_lib" / "uguard_core.py"
    if uguard_core.is_file() and all(rel != "uguard_core.py" for _, rel in sources):
        sources.append((uguard_core, "uguard_core.py"))
    return sources


def _client_asset_sources(client: str, repo_root: Path) -> List[Tuple[Path, str]]:
    """四端受管资产清单唯一单源构造器，供预演、同步与升级体检共享。"""
    template = repo_root / "template" / "user-guard"
    if client == "antigravity":
        return [
            (src, rel.as_posix())
            for src, rel in _template_mirror_entries(template)
            if rel.as_posix() != "hooks.json"
        ]
    skill_sources = _managed_skill_manifest(template)
    if client == "codex":
        return [
            (template / "rules/AGENTS.md", "AGENTS.md"),
            *((source, "agents/" + source.name) for source in sorted((repo_root / "template/codex/agents").glob("*.toml"))),
            *((template / "hooks" / name, "hooks/" + name) for name in _codex_hook_script_names()),
            *_hook_lib_manifest(template / "hooks", CODEX_HOOK_LIB_FILES),
            *skill_sources,
        ]
    if client == "claude":
        return [
            (template / "rules/AGENTS.md", "CLAUDE.md"),
            *((source, "agents/" + source.name) for source in sorted((repo_root / "template/claude/agents").glob("readonly-*.md"))),
            *((template / "hooks" / name, "hooks/" + name) for name in _claude_hook_script_names()),
            *_hook_lib_manifest(template / "hooks"),
            (repo_root / "template/claude/router/ccswitch_admin.py", "hooks/ccswitch_admin.py"),
            *skill_sources,
        ]
    if client == "dsh":
        return [(template / "rules/AGENTS.md", "AGENTS.md"), *skill_sources]
    raise ValueError(f"未知客户端资产清单标识: {client}")


def _is_valid_python_exe_name(exe_name: str) -> bool:
    low = exe_name.lower()
    if low in {"py", "py.exe", "python", "python.exe", "python3", "python3.exe", "python3t", "python3t.exe"}:
        return True
    if re.fullmatch(r"python[4-9]\d*t?(?:\.exe)?", low):
        return True
    match = re.fullmatch(r"python(\d+)\.(\d+)(?:\.\d+)*t?(?:\.exe)?", low)
    if not match:
        return False
    major, minor = int(match.group(1)), int(match.group(2))
    return major > 3 or (major == 3 and minor >= 11)


def _is_valid_hook_python_prefix(prefix: str) -> bool:
    try:
        raw_tokens = shlex.split(prefix, posix=(os.name != "nt"))
    except ValueError:
        return False
    tokens = [tok.strip('"') for tok in raw_tokens] if os.name == "nt" else raw_tokens
    if not tokens or not tokens[0] or tokens[0].endswith(("/", "\\")):
        return False
    exe_token = tokens[0]
    has_sep = "/" in exe_token or "\\" in exe_token or PureWindowsPath(exe_token).is_absolute()
    if os.name == "nt":
        if has_sep:
            return False
    elif has_sep:
        if (
            "\\" in exe_token
            or not Path(exe_token).is_absolute()
            or not _is_posix_native_cli_path(exe_token)
            or not Path(exe_token).is_file()
        ):
            return False
    else:
        resolved_cmd = shutil.which(exe_token)
        if resolved_cmd and not _is_posix_native_cli_path(resolved_cmd):
            return False
    exe_name = PureWindowsPath(exe_token).name.lower()
    if not _is_valid_python_exe_name(exe_name):
        return False
    if exe_name in {"py", "py.exe"}:
        return any(tokens[1:] == [*launcher_args, *HOOK_PYTHON_FLAGS] for launcher_args in PY_LAUNCHER_ARGS)
    return tokens[1:] == HOOK_PYTHON_FLAGS


_PRESERVED_HOOK_RUNTIME_DIRS = frozenset({
    Path("hooks/state"),
    Path("hooks/logs"),
    Path("hooks/state/handoff"),
    Path("hooks/state/session-context"),
    Path("hooks/state/user-words"),
})


def _is_preserved_mirror_dir(template_dir: Path, rel: Path) -> bool:
    if (template_dir / rel).is_dir() and not should_ignore_template_item(rel):
        return True
    return (template_dir / "hooks").is_dir() and rel in _PRESERVED_HOOK_RUNTIME_DIRS


def _stale_mirror_files(
    template_dir: Path,
    target_dir: Path,
    expected_rel_files: Optional[Set[Path]] = None,
) -> List[Path]:
    """按 mirror_sync_plugin 同源排除规则扫描 target_dir 中多出的陈旧文件、软链与空目录（排除运行态日志/状态/__pycache__）。"""
    if not target_dir.exists() or _is_link_or_junction(target_dir) or not target_dir.is_dir():
        return []
    if expected_rel_files is None:
        expected_rel_files = {rel for _, rel in _template_mirror_entries(template_dir)}
    stale_files: List[Path] = []
    for parent, dirs, files in os.walk(target_dir, followlinks=False):
        parent_path = Path(parent)
        kept_dirs: List[str] = []
        for dname in sorted(dirs):
            dpath = parent_path / dname
            if _is_link_or_junction(dpath):
                stale_files.append(dpath)
                continue
            if dname == "__pycache__":
                continue
            kept_dirs.append(dname)
        dirs[:] = kept_dirs
        for fname in sorted(files):
            existing = parent_path / fname
            if _is_link_or_junction(existing):
                stale_files.append(existing)
                continue
            rel = existing.relative_to(target_dir)
            if "__pycache__" in rel.parts or fname == "fleet_profile.local.json":
                continue
            if len(rel.parts) >= 2 and rel.parts[0] == "hooks" and rel.parts[1] in ("state", "logs"):
                if (
                    fname == ".gitkeep"
                    or fname.endswith("_stop_gate.json")
                    or (fname.startswith("session-") and fname.endswith(".json.lock"))
                ):
                    stale_files.append(existing)
                continue
            if rel not in expected_rel_files:
                stale_files.append(existing)
    stale_empty_dirs: Set[Path] = set()
    for parent, _, _ in os.walk(target_dir, topdown=False, followlinks=False):
        directory = Path(parent)
        if directory == target_dir or _is_link_or_junction(directory):
            continue
        rel = directory.relative_to(target_dir)
        if "__pycache__" in rel.parts or _is_preserved_mirror_dir(template_dir, rel):
            continue
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        if all(entry in stale_empty_dirs for entry in entries):
            stale_empty_dirs.add(directory)
            stale_files.append(directory)
    return sorted(set(stale_files))


def _validate_mirror(template_dir: Path, target_dir: Path) -> None:
    """写入和清理共用一次完整校验，拒绝目录重叠、源/目标树链接以及待清理陈旧文件/硬链接。"""
    _validate_path(template_dir, directory=True)
    if not template_dir.is_dir():
        raise ValueError(f"找不到安装模板目录 {template_dir}")
    _validate_path(target_dir, directory=True)
    source, target = template_dir.resolve(), target_dir.resolve()
    if source == target or source in target.parents or target in source.parents:
        raise ValueError(f"安装目标与模板目录重叠: {target_dir}")
    _validate_tree_links(template_dir)
    _validate_tree_links(target_dir)
    entries = _template_mirror_entries(template_dir)
    expected_rel_files = {rel for _, rel in entries}
    for src, rel in entries:
        _validate_path(src, directory=False, allow_hardlinks=True)
        _validate_path(target_dir / rel, directory=False)
    if target_dir.exists():
        for stale_file in _stale_mirror_files(template_dir, target_dir, expected_rel_files):
            if stale_file.is_dir() and not _is_link_or_junction(stale_file):
                _validate_path(stale_file, directory=True)
            else:
                _validate_path(stale_file, directory=False)
        for existing in sorted(target_dir.rglob("*")):
            if existing.is_dir():
                rel = existing.relative_to(target_dir)
                if existing.name == "__pycache__" and not any(parent.name == "__pycache__" for parent in rel.parents):
                    _validate_path(existing, directory=True)
                    _validate_tree_links(existing)


def mirror_sync_plugin(
    template_dir: Path, target_plugin_dir: Path, dry_run: bool = False, *,
    hooks_bytes: Optional[bytes] = None, rules_bytes: Optional[bytes] = None,
) -> None:
    """
    将 template_dir 镜像同步至 target_plugin_dir，并精准清理陈旧废弃文件与 __pycache__。
    保留运行态历史归档（如 hooks/state/*_user_words.md 与 hooks/logs/lifecycle.log），但清除废弃 *_stop_gate.json。
    """
    _validate_mirror(template_dir, target_plugin_dir)
    entries = _template_mirror_entries(template_dir)
    expected_rel_files = {rel for _, rel in entries}
    pending_updates: List[Tuple[Path, FileChange]] = []
    for src, rel in entries:
        dst = target_plugin_dir / rel
        original = _read_optional_bytes(dst)
        if hooks_bytes is not None and rel == Path("hooks.json"):
            content = hooks_bytes
        elif rules_bytes is not None and rel == Path("rules/AGENTS.md"):
            content = rules_bytes
        else:
            content = src.read_bytes()
        if original != content:
            pending_updates.append((src, FileChange(dst, original, content)))

    stale_files: List[Path] = []
    stale_dirs: List[Path] = []
    if target_plugin_dir.exists():
        stale_files = _stale_mirror_files(template_dir, target_plugin_dir, expected_rel_files)
        for existing in sorted(target_plugin_dir.rglob("*")):
            if existing.is_dir():
                rel = existing.relative_to(target_plugin_dir)
                if existing.name == "__pycache__" and not any(parent.name == "__pycache__" for parent in rel.parents):
                    stale_dirs.append(existing)
        for stale_file in stale_files:
            if stale_file.is_dir() and not _is_link_or_junction(stale_file):
                _validate_path(stale_file, directory=True)
            else:
                _validate_path(stale_file, directory=False)
        for stale_dir in stale_dirs:
            _validate_path(stale_dir, directory=True)
            _validate_tree_links(stale_dir)

    if dry_run:
        if pending_updates:
            print(f"[Dry-Run] 将同步 {len(pending_updates)} 个变更文件至: {target_plugin_dir}")
            for source, change in pending_updates:
                print(f"  [SYNC] {change.path.relative_to(target_plugin_dir)}")
        else:
            print(f"[*] 目录已是最新状态，无需写入: {target_plugin_dir}")
    else:
        target_plugin_dir.mkdir(parents=True, exist_ok=True)
        for source, change in pending_updates:
            _atomic_write(change)
            src_mode = stat.S_IMODE(source.stat().st_mode)
            if change.original is None or (source.suffix in {".sh", ".py"} and (src_mode & 0o111)):
                with contextlib.suppress(OSError):
                    change.path.chmod(src_mode)

    if not target_plugin_dir.exists():
        return

    if not dry_run:
        stale_files = _stale_mirror_files(template_dir, target_plugin_dir, expected_rel_files)
        stale_dirs = []
        for existing in sorted(target_plugin_dir.rglob("*")):
            if existing.is_dir():
                rel = existing.relative_to(target_plugin_dir)
                if existing.name == "__pycache__" and not any(parent.name == "__pycache__" for parent in rel.parents):
                    stale_dirs.append(existing)

    for stale_file in stale_files:
        rel = stale_file.relative_to(target_plugin_dir)
        if stale_file.is_dir() and not _is_link_or_junction(stale_file):
            if dry_run:
                print(f"  [Dry-Run CLEAN] 将清理过时空目录: {rel}")
            continue
        if dry_run:
            print(f"  [Dry-Run CLEAN] 将清理过时文件: {rel}")
        else:
            _validate_path(stale_file, directory=False)
            stale_file.unlink(missing_ok=True)
            print(f"  [-] 已清理过时残留文件: {rel}")

    for stale_dir in stale_dirs:
        rel = stale_dir.relative_to(target_plugin_dir)
        if dry_run:
            print(f"  [Dry-Run CLEAN] 将清理缓存目录: {rel}")
        else:
            _validate_path(stale_dir, directory=True)
            _validate_tree_links(stale_dir)
            shutil.rmtree(stale_dir)
            print(f"  [-] 已清理字节码缓存目录: {rel}")

    if not dry_run:
        for parent, _, _ in os.walk(target_plugin_dir, topdown=False, followlinks=False):
            directory = Path(parent)
            rel = directory.relative_to(target_plugin_dir)
            if directory == target_plugin_dir or _is_preserved_mirror_dir(template_dir, rel):
                continue
            _validate_path(directory, directory=True)
            if not any(directory.iterdir()):
                directory.rmdir()
                print(f"  [-] 已清理过时空目录: {rel}")


def _clean_legacy_session_lock_files(state_root: Path, dry_run: bool = False) -> None:
    """清理状态目录下早期版本遗留的 session-*.json.lock 废弃锁文件，保留真实归档数据。"""
    if not state_root.exists():
        return
    _validate_tree_links(state_root)
    for stale_lock in sorted(state_root.rglob("session-*.json.lock")):
        if not stale_lock.is_file():
            continue
        if dry_run:
            print(f"  [Dry-Run CLEAN] 将清理过时锁文件: {stale_lock}")
        else:
            _validate_path(stale_lock, directory=False)
            stale_lock.unlink(missing_ok=True)
            print(f"  [-] 已清理过时锁文件: {stale_lock}")


def _plan_user_zotero(config_root: Path, zotero_exe: Optional[str]) -> Optional[FileChange]:
    """仅补齐缺失的 Zotero 条目，已有远程或本地连接沿用用户配置。"""
    path = config_root / "mcp_config.json"
    _validate_path(path, directory=False)
    if not zotero_exe:
        return None
    raw = _read_optional_bytes(path)
    data = _read_json_object(path, raw)
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict) or any(not isinstance(server, dict) for server in servers.values()):
        raise ValueError(f"{path} 的 mcpServers 及各服务器条目必须为对象，原文件已保留。")
    if servers.get("zotero"):
        print("[*] 保留反重力已配置的 Zotero MCP。")
        return None
    servers["zotero"] = {"command": zotero_exe, "args": [], "env": ZOTERO_ENV}
    return FileChange(path, raw, _preserve_text_format(_json_bytes(data), raw))


def _parse_agy_model_lines(output: str) -> List[Dict[str, str]]:
    parsed: List[Dict[str, str]] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line or "\t" not in line:
            continue
        slug, display_name = line.split("\t", 1)
        slug, display_name = slug.strip(), display_name.strip()
        if slug and display_name:
            parsed.append({"slug": slug, "display_name": display_name})
    return parsed


def _agy_slug_tokens(slug: str) -> Set[str]:
    return set(re.split(r"[^a-z0-9]+", slug.lower()))


def _filter_agy_catalog_models(
    models: List[Dict[str, Any]], agy_rules: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], Set[str]]:
    blocked_tokens = {
        str(tok).lower()
        for tok in (agy_rules.get("blocked_auto_tokens") or ("orchestrator", "router", "claude", "sonnet", "opus", "haiku", "gpt", "oss"))
    }
    light_tokens = {
        str(tok).lower()
        for tok in (agy_rules.get("fast_tags") or ("lite", "mini", "fast", "flash"))
    }
    eligible = [
        item for item in models
        if not item["slug"].lower().endswith("-ultra") and not (_agy_slug_tokens(item["slug"]) & blocked_tokens)
    ]
    return eligible, light_tokens


def _select_agy_frontier_max_label(
    models: List[Dict[str, str]], repo_root: Optional[Path] = None,
) -> Optional[str]:
    agy_rules = _load_fleet_profile(repo_root).get("client_catalog_rules", {}).get("agy", {})
    family_priority = [str(tok).lower() for tok in (agy_rules.get("family_priority") or ())]
    _tokens = _agy_slug_tokens
    eligible, light_tokens = _filter_agy_catalog_models(models, agy_rules)
    if not eligible:
        return None
    tiered: List[Tuple[str, str, str]] = []
    for item in eligible:
        match = re.match(r"^(.+)-(minimal|low|medium|high|xhigh|max)$", item["slug"].lower())
        if match:
            tiered.append((match.group(1), match.group(2), item["display_name"]))
    if not tiered:
        for pref in family_priority:
            matched_items = [
                item for item in eligible
                if pref in _tokens(item["slug"]) and not (_tokens(item["slug"]) & light_tokens)
            ]
            if matched_items:
                return max(matched_items, key=lambda item: _model_generation(item["slug"]))["display_name"]
        non_light = [item for item in eligible if not (_tokens(item["slug"]) & light_tokens)]
        pool = non_light or eligible
        return max(pool, key=lambda item: _model_generation(item["slug"]))["display_name"]
    primary_family = None
    for pref in family_priority:
        matched_fams = list(dict.fromkeys(
            fam for fam, _, _ in tiered if pref in _tokens(fam) and not (_tokens(fam) & light_tokens)
        ))
        if matched_fams:
            primary_family = max(matched_fams, key=_model_generation)
            break
    if not primary_family:
        non_light_fams = list(dict.fromkeys(fam for fam, _, _ in tiered if not (_tokens(fam) & light_tokens)))
        fam_pool = non_light_fams or list(dict.fromkeys(fam for fam, _, _ in tiered))
        primary_family = max(fam_pool, key=_model_generation)
    variants = {tier: label for fam, tier, label in tiered if fam == primary_family}
    best_tier = max(variants, key=EFFORT_ORDER.index)
    return variants[best_tier]


def _plan_agy_model(
    gemini_root: Path, *, dry_run: bool, overwrite: bool, repo_root: Optional[Path] = None,
) -> List[FileChange]:
    """保留现有模型。预演仅读取本侧缓存，正式安装才查询原生 CLI。"""
    cli_dir = gemini_root / "antigravity-cli"
    settings_path = cli_dir / "settings.json"
    desktop_path = gemini_root / "config" / "config.json"
    cache_path = cli_dir / "cache" / "cae_models_cache.json"
    _validate_path(settings_path, directory=False, allow_hardlinks=True)
    settings_raw = _read_optional_bytes(settings_path, allow_hardlinks=True)
    settings = _read_json_object(settings_path, settings_raw)
    current = settings.get("model")
    if not overwrite and not (isinstance(current, str) and current.strip()):
        _validate_path(desktop_path, directory=False, allow_hardlinks=True)
        desktop = _read_json_object(desktop_path, _read_optional_bytes(desktop_path, allow_hardlinks=True))
        user_settings = desktop.get("userSettings", {})
        if not isinstance(user_settings, dict):
            raise ValueError(f"{desktop_path} 的 userSettings 必须为对象")
        current = user_settings.get("model")
    if isinstance(current, str) and current.strip() and not overwrite:
        print("[*] 保留 Antigravity 已配置的默认模型。")
        return []

    _validate_path(cache_path, directory=False, allow_hardlinks=True)
    cache_raw = _read_optional_bytes(cache_path, allow_hardlinks=True)
    models: List[Dict[str, str]] = []
    changes = []
    agy_bin = None if dry_run else _native_cli("agy", gemini_root.parent)
    if agy_bin:
        try:
            proc = subprocess.run(
                [agy_bin, "models"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=6,
            )
            if proc.returncode == 0:
                models = _parse_agy_model_lines(proc.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if models:
        _validate_path(cache_path, directory=False)
        snapshot = {
            "source": "agy_models_cli",
            "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "models": models,
        }
        changes.append(FileChange(cache_path, cache_raw, _preserve_text_format(_json_bytes(snapshot), cache_raw)))
    elif cache_raw is not None:
        try:
            cache = _read_json_object(cache_path, cache_raw)
            if cache.get("source") in (None, "agy_models_cli"):
                models = [item for item in cache.get("models", [])
                          if isinstance(item, dict) and isinstance(item.get("slug"), str)
                          and isinstance(item.get("display_name"), str) and item["slug"] and item["display_name"]]
        except (TypeError, ValueError):
            print(f"[*] 无法读取模型目录 {cache_path}，保留原文件。")
    label = _select_agy_frontier_max_label(models, repo_root=repo_root)
    if not label:
        suffix = "。预演不会查询 CLI，正式安装可尝试读取本侧模型目录。" if dry_run else "，保留原配置。"
        print("[*] 未取得 Antigravity 的可用模型目录" + suffix)
    elif settings.get("model") != label:
        _validate_path(settings_path, directory=False)
        settings["model"] = label
        changes.append(FileChange(settings_path, settings_raw, _preserve_text_format(_json_bytes(settings), settings_raw)))
    return changes


def configure_agy_frontier_max_default(
    gemini_root: Path, dry_run: bool = False, *, overwrite: bool = False, repo_root: Optional[Path] = None,
) -> None:
    """把已校验的模型变更逐文件原子写入磁盘，预演只输出计划。"""
    for change in _plan_agy_model(gemini_root, dry_run=dry_run, overwrite=overwrite, repo_root=repo_root):
        _apply_file_change(change, dry_run)


def _agy_hooks_bytes(source: bytes, py_cmd: str) -> bytes:
    """以模板为输入生成目标平台命令，使重装比较最终内容。"""
    hooks_data = _read_json_object(Path("hooks.json"), source)
    lifecycle = hooks_data["user-guard-lifecycle"]
    for event, groups in lifecycle.items():
        for group in groups:
            for hook in group.get("hooks", [group]):
                command = hook["command"]
                prefix, separator, script = command.partition(" ./hooks/")
                if not separator or prefix != "python3 -X utf8 -I -B":
                    raise ValueError(f"反重力钩子模板的 {event} 命令格式有误")
                hook["command"] = py_cmd + separator + script
    return _json_bytes(hooks_data)


# 五、Codex 规则、只读子代理、钩子与沙箱配置同步


def _managed_skill_names(template_dir: Path) -> List[str]:
    skills_root = template_dir / "skills"
    if not skills_root.is_dir():
        return ["cae-harness"]
    return sorted(
        entry.name for entry in skills_root.iterdir()
        if entry.is_dir()
        and not entry.name.startswith(".")
        and entry.name != "__pycache__"
        and entry.name not in UPSTREAM_ONLY_SKILLS
    )


def _clean_retired_upstream_skills(skills_root: Path, dry_run: bool = False) -> None:
    """清理升级前旧版同步到宿主技能目录的上游专属维护技能（如 fleet-evolve）。"""
    if _is_link_or_junction(skills_root):
        raise ValueError(f"拒绝穿过符号链接或目录联接清理旧技能目录: {skills_root}")
    if not skills_root.is_dir():
        return
    for name in sorted(UPSTREAM_ONLY_SKILLS):
        retired_dir = skills_root / name
        if _is_link_or_junction(retired_dir):
            raise ValueError(f"拒绝穿过符号链接或目录联接清理旧技能目录: {retired_dir}")
        if not retired_dir.exists() or not retired_dir.is_dir():
            continue
        _validate_path(retired_dir, directory=True)
        _validate_tree_links(retired_dir)
        if dry_run:
            print(f"  [Dry-Run CLEAN] 将清理旧版下发的上游专属技能目录: {retired_dir}")
        else:
            # Windows 下历史目录/文件可能带有只读属性（FILE_ATTRIBUTE_READONLY）；树内已验无符号链接，先解除只读位再清理
            for walk_root, dir_names, file_names in os.walk(retired_dir, topdown=False, followlinks=False):
                w_root = Path(walk_root)
                for fn in file_names:
                    fp = w_root / fn
                    try:
                        os.chmod(fp, stat.S_IWRITE | stat.S_IREAD)
                    except OSError:
                        pass
                for dn in dir_names:
                    dp = w_root / dn
                    try:
                        os.chmod(dp, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
                    except OSError:
                        pass
            try:
                os.chmod(retired_dir, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            except OSError:
                pass
            shutil.rmtree(retired_dir)
            print(f"  [-] 已清理旧版下发的上游专属技能目录: {retired_dir}")


def codex_skill_target(
    skills_dir: str, plugin_target_explicit: bool, disabled: bool, skill_name: str = "cae-harness"
) -> Optional[Path]:
    """显式插件目标仅配合显式技能目标，避免隔离安装触及真实用户目录。"""
    if disabled:
        return None
    if skills_dir:
        return Path(skills_dir).expanduser().absolute() / skill_name
    if plugin_target_explicit:
        return None
    configured_home = os.environ.get("CODEX_HOME", "").strip()
    codex_root = Path(configured_home).expanduser() if configured_home else Path.home() / ".codex"
    if not codex_root.is_dir():
        return None
    return codex_root.absolute() / "skills" / skill_name


def _apply_codex_frontier_max(
    editor: "CodexConfig", cache_path: Path, *, overwrite: bool,
    repo_root: Optional[Path] = None, notices: Optional[List[str]] = None,
) -> None:
    """按本机模型目录补齐缺项，显式覆盖时才更新已有模型及挡位。"""
    keys = ("model", "model_reasoning_effort")
    values = {key: editor.data[key] for key in keys if key in editor.data}
    if any(not isinstance(value, str) for value in values.values()):
        raise ValueError(f"{editor.path} 的默认模型和推理挡位必须为字符串")

    cur_model = values.get("model", "").strip()
    cur_effort = values.get("model_reasoning_effort", "").strip()
    if cur_model and cur_effort and "model_context_window" in editor.data and not overwrite:
        print("[*] 保留 Codex 已配置的默认模型和推理挡位。")
        return

    try:
        raw_cache = _read_optional_bytes(cache_path, allow_hardlinks=True)
        if raw_cache is None:
            raise ValueError("缺少 Codex 模型目录")
        cache = _read_json_object(cache_path, raw_cache)
        if not isinstance(cache.get("models"), list):
            raise ValueError("模型目录的 models 必须是列表")
        models = [model for model in cache["models"]
                  if isinstance(model, dict) and isinstance(model.get("slug"), str) and model["slug"]]
    except (OSError, ValueError):
        print(f"[*] 未读取到有效的 Codex 模型目录 {cache_path}，默认模型设置保持原样。")
        if overwrite and notices is not None:
            notices.append(
                f"未找到有效 Codex 模型目录 {cache_path}，--sync-model-defaults 未更新默认模型；"
                "请先完成登录并启动一次 codex 生成缓存，再附 --sync-model-defaults --skip-test 重跑。"
            )
        return

    if cur_model and not overwrite:
        selected = next((model for model in models if model["slug"] == cur_model), None)
    else:
        visible = [model for model in models if model.get("visibility") != "hide"] or models
        if cur_effort and not overwrite:
            visible = [model for model in visible if cur_effort in _model_all_supported_efforts(model)]
        cx_rules = _load_fleet_profile(repo_root).get("client_catalog_rules", {}).get("codex", {})
        workhorse_families = [str(fam).lower() for fam in (cx_rules.get("workhorse_families") or ())]
        selected = next(
            (candidate for fam in workhorse_families for candidate in [_latest_codex_model(visible, fam)] if candidate is not None),
            None,
        ) or min(
            visible,
            key=lambda model: model["priority"] if type(model.get("priority")) is int else 9999,
            default=None,
        )
    if selected is None:
        print("[*] Codex 模型目录未找到与现有模型设置匹配的条目，已保留原配置。")
        return

    slug = selected["slug"]
    efforts = _model_efforts(selected)
    effort = cur_effort if cur_effort and not overwrite else max(efforts, key=EFFORT_ORDER.index, default="")
    if not effort:
        print(f"[*] Codex 模型 {slug} 缺少可用的非委派推理挡位元数据，未补齐挡位。")
        if overwrite and cur_effort:
            return

    for key, value in zip(keys, (slug, effort)):
        if value and value != values.get(key, "").strip():
            editor.set_string(key, value)
    maximum = _model_window(selected)
    if maximum is not None and (overwrite or "model_context_window" not in editor.data):
        editor.set_integer("model_context_window", maximum)


def _model_generation(slug: str) -> Tuple[int, ...]:
    match = re.search(r"(?:gpt|gemini)[- ](\d+(?:\.\d+)*)", slug, re.I)
    return tuple(map(int, match[1].split("."))) if match else ()


def _latest_codex_model(models: List[Dict[str, Any]], family: str) -> Optional[Dict[str, Any]]:
    candidates = [item for item in models if re.fullmatch(rf"gpt-\d+(?:\.\d+)*-{family}", item["slug"], re.I)
                  and item.get("visibility") != "hide"]
    return max(candidates, key=lambda item: _model_generation(item["slug"]), default=None)


def _model_window(model: Dict[str, Any]) -> Optional[int]:
    for key in ("max_context_window", "context_window"):
        value = model.get(key)
        if type(value) is int and value > 0:
            return value
    return None


def _model_all_supported_efforts(model: Dict[str, Any]) -> List[str]:
    levels = model.get("supported_reasoning_levels") or model.get("supported_efforts") or []
    if not isinstance(levels, list):
        return []
    return [effort for level in levels for effort in [level.get("effort") if isinstance(level, dict) else level]
            if effort in EFFORT_ORDER]


def _model_efforts(model: Dict[str, Any]) -> List[str]:
    levels = model.get("supported_reasoning_levels", model.get("supported_efforts", []))
    if not isinstance(levels, list):
        return []
    return [effort for level in levels for effort in [level.get("effort") if isinstance(level, dict) else level]
            if effort in EFFORT_ORDER and effort != "ultra"
            and not (isinstance(level, dict) and "delegation" in str(level.get("description", "")).lower())]


def _apply_codex_workspace_boundary(editor: "CodexConfig") -> None:
    if editor.data.get("default_permissions") is not None:
        # Codex 新版权限体系若已显式配置 default_permissions，严禁混写旧式 sandbox_mode
        editor.add_defaults((), {"approval_policy": '"on-request"'})
        return
    sandbox_mode = editor.data.get("sandbox_mode")
    if sandbox_mode is None or sandbox_mode == "danger-full-access":
        sandbox_mode = "workspace-write"
        editor.set_string("sandbox_mode", sandbox_mode)
    editor.add_defaults((), {"approval_policy": '"on-request"'})
    if sandbox_mode == "workspace-write":
        editor.add_defaults(("sandbox_workspace_write",), {"network_access": "true"})


def _apply_codex_baseline(editor: "CodexConfig", include_sandbox: bool) -> None:
    """补齐工程配置基线，沿用用户已明确设置的开关。"""
    editor.add_defaults((), {"model_reasoning_summary": '"auto"'})
    editor.add_defaults(("features",), {"memories": "false", "chronicle": "false"})
    editor.add_defaults(("memories",), {
        "generate_memories": "false", "use_memories": "false", "disable_on_external_context": "true",
    })
    editor.add_defaults(("desktop", "external-agent-import-sync-item-types"), {"HOOKS": "false"})
    if include_sandbox:
        _apply_codex_workspace_boundary(editor)


def _apply_codex_zotero(editor: "CodexConfig", zotero_exe: str) -> None:
    servers = editor.data.get("mcp_servers", {})
    if not isinstance(servers, dict) or ("zotero" in servers and not isinstance(servers["zotero"], dict)):
        raise ValueError(f"{editor.path} 的 mcp_servers 和 zotero 配置必须为表")
    if servers.get("zotero"):
        print("[*] 保留 Codex 已配置的 Zotero MCP。")
        return
    editor.add_defaults(("mcp_servers", "zotero"), {"command": _toml_string(zotero_exe)})
    editor.add_defaults(("mcp_servers", "zotero", "env"), {
        key: _toml_string(value) for key, value in ZOTERO_ENV.items()
    })


def _plan_codex_config(
    codex_root: Path, *, include_sandbox: bool, include_model: bool,
    overwrite_model: bool, zotero_exe: Optional[str], repo_root: Optional[Path] = None,
    notices: Optional[List[str]] = None,
) -> Optional["FileChange"]:
    """先在内存中合并 TOML 并校验，双端安装可在写入前统一报错。"""
    editor = CodexConfig(codex_root / "config.toml")
    _apply_codex_baseline(editor, include_sandbox)
    if zotero_exe:
        _apply_codex_zotero(editor, zotero_exe)
    if include_model:
        _apply_codex_frontier_max(
            editor, codex_root / "models_cache.json", overwrite=overwrite_model,
            repo_root=repo_root, notices=notices,
        )
    return editor.change()


def _sync_codex_frontier_max(
    codex_root: Path, dry_run: bool = False, *, overwrite: bool = False, repo_root: Optional[Path] = None,
) -> None:
    editor = CodexConfig(codex_root / "config.toml")
    _apply_codex_frontier_max(editor, codex_root / "models_cache.json", overwrite=overwrite, repo_root=repo_root)
    _apply_file_change(editor.change(), dry_run)


def _sync_codex_workspace_boundary(codex_root: Path, dry_run: bool = False) -> None:
    editor = CodexConfig(codex_root / "config.toml")
    if editor.original is not None:
        _apply_codex_workspace_boundary(editor)
        _apply_file_change(editor.change(), dry_run)


def _sync_codex_global_rules(template_rules_path: Path, codex_root: Path, dry_run: bool = False) -> None:
    _sync_global_rules(template_rules_path, codex_root / "AGENTS.md", "Codex", dry_run, client="codex")


_LOCAL_ENV_COLLISIONS = re.compile(
    r"^([ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+|•[ \t]*)?(?:#{1,6}[ \t]+)?(?:\*{1,2})?)(R10|R11)\.",
    re.MULTILINE,
)
_MANAGED_ENV_ITEM_RE = re.compile(r"^[ \t]*(?:(?:[-*+]|\d+\.)[ \t]+)?(?:\*{1,2})?(R10|R11)\.")
_INDENTED_LIST_ITEM_RE = re.compile(r"^[ \t]+(?:(?:[-*+]|\d+[.)])[ \t]+|•[ \t]*)")


def _migrate_local_env_collisions(text: str) -> str:
    """在自定义尾段将行首冲突编号 R10./R11. 迁移为 L1./L2.，按 CommonMark 规则跳过 fenced 代码块内部。"""
    fence_re = re.compile(r"^ {0,3}(`{3,}|~{3,})")
    in_fence_char = ""
    in_fence_len = 0
    out: List[str] = []
    for line in text.splitlines(keepends=True):
        f_match = fence_re.match(line)
        if f_match:
            marker = f_match.group(1)
            trailing = line[f_match.end():]
            if not in_fence_char:
                if not (marker[0] == "`" and "`" in trailing):
                    in_fence_char, in_fence_len = marker[0], len(marker)
                    out.append(line)
                    continue
            elif marker[0] == in_fence_char and len(marker) >= in_fence_len and not trailing.strip():
                in_fence_char, in_fence_len = "", 0
                out.append(line)
                continue
        if in_fence_char:
            out.append(line)
        else:
            out.append(
                _LOCAL_ENV_COLLISIONS.sub(
                    lambda match: match[1] + ("L1" if match[2] == "R10" else "L2") + ".",
                    line,
                    count=1,
                )
            )
    return "".join(out)


_PRESERVED_CUSTOM_RULES_HEADING = "## 本机自定义规则（安装前保留）"
_MANAGED_RULES_START_MARKER = "<!-- user-guard:managed:start -->"
_MANAGED_RULES_END_MARKER = "<!-- user-guard:managed:end -->"


def _scan_managed_rules_fence_markers(text: str) -> Tuple[List[int], List[int]]:
    """在 CommonMark 代码围栏外逐行扫描 user-guard:managed 起止标记的字符偏移（end 为标记行末尾偏移）。"""
    fence_re = re.compile(r"^ {0,3}(`{3,}|~{3,})")
    in_fence_char = ""
    in_fence_len = 0
    starts: List[int] = []
    ends: List[int] = []
    pos = 0
    for line in text.splitlines(keepends=True):
        f_match = fence_re.match(line)
        if f_match:
            marker = f_match.group(1)
            trailing = line[f_match.end():]
            if not in_fence_char:
                if not (marker[0] == "`" and "`" in trailing):
                    in_fence_char, in_fence_len = marker[0], len(marker)
                    pos += len(line)
                    continue
            elif marker[0] == in_fence_char and len(marker) >= in_fence_len and not trailing.strip():
                in_fence_char, in_fence_len = "", 0
                pos += len(line)
                continue
        if not in_fence_char:
            stripped = line.lstrip("\ufeff").strip()
            if stripped == _MANAGED_RULES_START_MARKER:
                starts.append(pos)
            elif stripped == _MANAGED_RULES_END_MARKER:
                ends.append(pos + len(line))
        pos += len(line)
    return starts, ends


def _find_managed_rules_fence_span(text: str, *, allow_truncated_header: bool = False) -> Optional[Tuple[int, int]]:
    """校验并返回单个合法的 (start_offset, end_offset) 受管围栏区间；无围栏返回 None，半边或多重异常围栏抛出 ValueError。"""
    starts, ends = _scan_managed_rules_fence_markers(text)
    if not starts and not ends:
        return None
    if len(starts) == 1 and len(ends) == 1 and starts[0] < ends[0]:
        return starts[0], ends[0]
    if allow_truncated_header and len(starts) == 1 and not ends:
        pre = text[: starts[0]].lstrip("\ufeff")
        if not pre.strip() and _has_managed_rules_signature(text):
            return None
    raise ValueError("规则文件包含不成对或重复的 user-guard:managed 围栏标记，已拒绝改写以保护自定义内容。")


class RulesSectionAnalysis(NamedTuple):
    tail_start: Optional[int]
    standard_env_seen: bool
    tail_kind: str
    had_blank_before_tail: bool


def _inspect_rules_sections(text: str) -> RulesSectionAnalysis:
    """按 CommonMark 代码围栏规则定位受管锚点（## 工具与运行环境）与自定义尾段起点（含章内末尾追加的自定义条目）。"""
    fence_re = re.compile(r"^ {0,3}(`{3,}|~{3,})")
    env_sec_re = re.compile(r"^##[ \t]+工具与([^\r\n]*)[^\S\n]*(?:\r?\n|$)")
    h2_re = re.compile(r"^##[ \t]+\S[^\r\n]*")
    in_fence_char = ""
    in_fence_len = 0
    custom_env_start: Optional[int] = None
    standard_env_seen = False
    in_standard_env = False
    in_managed_item = False
    seen_managed_env_rules: Set[str] = set()
    blank_since_managed = False
    following_start: Optional[int] = None
    inline_tail_start: Optional[int] = None
    inline_had_blank = False
    pos = 0
    for line in text.splitlines(keepends=True):
        if in_standard_env and not in_fence_char:
            env_m = env_sec_re.match(line)
            if env_m:
                in_standard_env = False
                in_managed_item = False
                if env_m.group(1).strip() == "运行环境":
                    if following_start is None:
                        following_start = pos
                elif custom_env_start is None:
                    custom_env_start = pos
                pos += len(line)
                continue
            if h2_re.match(line):
                in_standard_env = False
                in_managed_item = False
                if following_start is None:
                    following_start = pos
                pos += len(line)
                continue
            if not line.strip():
                blank_since_managed = True
                in_managed_item = False
                pos += len(line)
                continue
            managed_m = _MANAGED_ENV_ITEM_RE.match(line)
            if managed_m:
                if managed_m.group(1) not in seen_managed_env_rules:
                    seen_managed_env_rules.add(managed_m.group(1))
                    blank_since_managed = False
                    in_managed_item = True
                    pos += len(line)
                    continue
            elif (
                in_managed_item
                and not blank_since_managed
                and line[:1] in (" ", "\t")
                and not fence_re.match(line)
                and ("R11" not in seen_managed_env_rules or not _INDENTED_LIST_ITEM_RE.match(line))
            ):
                # 跳过受管 R10./R11. 紧邻缩进续行（尤其 R10. 与 R11. 之间），避免提前截断将受管 R11. 复制成假 L2.
                pos += len(line)
                continue
            if inline_tail_start is None:
                inline_tail_start = pos
                inline_had_blank = blank_since_managed
            in_standard_env = False
            in_managed_item = False

        f_match = fence_re.match(line)
        if f_match:
            marker = f_match.group(1)
            trailing = line[f_match.end():]
            if not in_fence_char:
                if not (marker[0] == "`" and "`" in trailing):
                    in_fence_char, in_fence_len = marker[0], len(marker)
                    pos += len(line)
                    continue
            elif marker[0] == in_fence_char and len(marker) >= in_fence_len and not trailing.strip():
                in_fence_char, in_fence_len = "", 0
                pos += len(line)
                continue
        if not in_fence_char:
            env_m = env_sec_re.match(line)
            if env_m:
                if env_m.group(1).strip() == "运行环境":
                    if not standard_env_seen:
                        standard_env_seen = True
                        if custom_env_start is None:
                            in_standard_env = True
                            in_managed_item = False
                            seen_managed_env_rules.clear()
                            blank_since_managed = False
                elif custom_env_start is None:
                    custom_env_start = pos
            elif standard_env_seen and following_start is None and h2_re.match(line):
                following_start = pos
        pos += len(line)

    candidates: List[Tuple[int, str, bool]] = []
    if custom_env_start is not None:
        candidates.append((custom_env_start, "heading", True))
    if following_start is not None:
        candidates.append((following_start, "heading", True))
    if inline_tail_start is not None:
        candidates.append((inline_tail_start, "inline", inline_had_blank))
    if candidates:
        tail_start, tail_kind, had_blank = min(candidates, key=lambda item: item[0])
        return RulesSectionAnalysis(tail_start, standard_env_seen, tail_kind, had_blank)
    return RulesSectionAnalysis(None, standard_env_seen, "none", False)


def _analyze_rules_sections(text: str) -> Tuple[Optional[int], bool]:
    """按 CommonMark 代码围栏规则定位受管锚点（## 工具与运行环境）与自定义尾段起点。"""
    info = _inspect_rules_sections(text)
    return info.tail_start, info.standard_env_seen


def _find_custom_rules_tail_start(text: str) -> Optional[int]:
    return _inspect_rules_sections(text).tail_start


def _is_legacy_managed_rules_prefix(text: str) -> bool:
    head = text.lstrip().removeprefix(_MANAGED_RULES_START_MARKER).lstrip()
    return head.partition("\n")[0].rstrip() == "# 用户规则（全局生效）" and _has_managed_rules_signature(head)


def _preserved_rules_header(newline: str) -> str:
    return newline + _PRESERVED_CUSTOM_RULES_HEADING + newline * 2


def _merge_global_rules(existing: str, template_text: str) -> str:
    """保留自定义区原有字节，仅在确认旧受管头时执行历史尾段迁移。"""
    bom = "\ufeff" if existing.startswith("\ufeff") else ""
    body = existing.removeprefix("\ufeff")
    newline = "\r\n" if "\r\n" in body else "\n"
    managed = template_text.lstrip("\ufeff").rstrip().replace("\n", newline)
    span = _find_managed_rules_fence_span(body, allow_truncated_header=True)
    if span is not None:
        start, end = span
        marker_line = body[start:end]
        marker_eol = "\r\n" if marker_line.endswith("\r\n") else ("\n" if marker_line.endswith("\n") else "")
        tail = body[end:]
        return bom + body[:start] + managed + marker_eol + tail

    info = _inspect_rules_sections(body)
    if body and not _is_legacy_managed_rules_prefix(body[:info.tail_start]) and body.rstrip() != managed:
        return bom + managed + newline + _preserved_rules_header(newline) + body
    if info.tail_start is not None:
        tail = _migrate_local_env_collisions(body[info.tail_start:])
        if not tail.endswith("\n"):
            tail += newline
        sep = newline if info.tail_kind == "inline" and not info.had_blank_before_tail else newline * 2
        return bom + (managed + sep if managed else "") + tail
    return bom + managed + newline


def _plan_global_rules(template_path: Path, rules_path: Path, client: str) -> Optional[FileChange]:
    _validate_path(template_path, directory=False, allow_hardlinks=True)
    _validate_path(rules_path, directory=False)
    raw = _decode_utf8(template_path, template_path.read_bytes()).replace("\r\n", "\n")
    template_text = render_rules_for_client(raw, client) if client else raw
    original = _read_optional_bytes(rules_path)
    existing = _decode_utf8(rules_path, original or b"")
    merged = _merge_global_rules(existing, template_text)
    if existing == merged:
        return None
    bom = UTF8_BOM if (original or b"").startswith(UTF8_BOM) else b""
    return FileChange(rules_path, original, bom + merged.encode("utf-8"))


def _sync_global_rules(
    template_rules_path: Path, rules_path: Path, label: str, dry_run: bool, *, client: str = "",
) -> None:
    _apply_file_change(_plan_global_rules(template_rules_path, rules_path, client), dry_run)


def _sync_codex_agents(codex_template_dir: Path, codex_root: Path, dry_run: bool = False) -> None:
    """同步 Codex 只读子代理定义 (*.toml) 至 <codex_root>/agents/，保留用户其它自定义子代理。"""
    src_agents_dir = codex_template_dir / "agents"
    if not src_agents_dir.is_dir():
        return
    dst_agents_dir = codex_root / "agents"
    updated_names: List[str] = []
    for src_toml in sorted(src_agents_dir.glob("*.toml")):
        dst_toml = dst_agents_dir / src_toml.name
        src_bytes = src_toml.read_bytes()
        original = _read_optional_bytes(dst_toml)
        if original == src_bytes:
            continue
        updated_names.append(src_toml.name)
        if not dry_run:
            _atomic_write(FileChange(dst_toml, original, src_bytes))

    if not updated_names:
        print("[*] Codex 只读子代理 (agents/*.toml) 已是最新状态。")
    elif dry_run:
        print(f"[Dry-Run] 将同步 Codex 只读子代理至 {dst_agents_dir}: {', '.join(updated_names)}")
    else:
        print(f"[+] 已同步 Codex 只读子代理至 {dst_agents_dir}: {', '.join(updated_names)}")


class ManagedCodexHook(NamedTuple):
    kind: str
    interpreter: Optional[Tuple[str, List[str]]]
    policy: Optional[Tuple[str, int]] = None


class CodexHooksPlan(NamedTuple):
    change: Optional[FileChange]
    mode: str
    compact_limit: int


def _read_handoff_policy_file(handoff_dir: Path) -> Optional[Tuple[str, int]]:
    policy_path = handoff_dir / "policy.json"
    try:
        raw = _read_optional_bytes(policy_path)
        if raw is None:
            return None
        doc = _read_json_object(policy_path, raw)
        mode = str(doc.get("mode") or "").strip().lower()
        lim = doc.get("compact_limit")
        if mode in {"advisory", "enforce", "off"} and isinstance(lim, int) and not isinstance(lim, bool) and lim >= 0:
            return mode, lim
    except (OSError, ValueError, TypeError):
        pass
    return None


def _handoff_policy_file_change(handoff_dir: Path, mode: str, compact_limit: int) -> Optional[FileChange]:
    policy_path = handoff_dir / "policy.json"
    _validate_path(policy_path, directory=False)
    original = _read_optional_bytes(policy_path)
    content = _preserve_text_format(_json_bytes({"mode": mode, "compact_limit": int(compact_limit)}), original)
    return FileChange(policy_path, original, content) if content != original else None


def _codex_hook_tokens(handler: Dict[str, Any]) -> List[str]:
    if handler.get("type") != "command" or not isinstance(handler.get("command"), str):
        return []
    try:
        tokens = shlex.split(handler["command"], posix=(os.name != "nt"))
        return [token.strip('"') for token in tokens] if os.name == "nt" else tokens
    except ValueError:
        return []


def _codex_managed_hook(
    handler: Dict[str, Any], codex_root: Path, candidates: List[Tuple[str, str, List[str]]],
) -> Optional[ManagedCodexHook]:
    tokens = _codex_hook_tokens(handler)
    hook_root = codex_root / "hooks"

    def matches(token: str, path: Path) -> bool:
        try:
            return _same_nonlink_path(Path(token).expanduser(), path)
        except (RuntimeError, ValueError):
            return False

    for idx, token in enumerate(tokens[1:], start=1):
        script_name = Path(token).name
        if script_name not in CODEX_HOOK_ENTRIES or not matches(token, hook_root / script_name):
            continue
        args = tokens[idx + 1:]
        executable = tokens[0]
        exe_name = PureWindowsPath(executable).name.lower()
        path_prefix = (
            Path(executable).is_absolute()
            or (os.name == "nt" and (PureWindowsPath(executable).is_absolute() or executable.startswith("/")))
        )
        if not path_prefix and ("/" in executable or "\\" in executable):
            return ManagedCodexHook("custom", None)
        command = executable.lower() if os.name == "nt" else executable
        token_launcher = tokens[1:2] if exe_name in {"py", "py.exe"} and tokens[1:2] in PY_LAUNCHER_ARGS else []
        interpreter = next(
            ((path, flags) for name, path, flags in candidates
             if ((path_prefix and _same_nonlink_path(Path(executable), Path(path)))
                 or (not path_prefix and name and command == name)
                 or (not path_prefix and os.name == "nt" and name and command + ".exe" == name))
             and (not token_launcher or flags == token_launcher)),
            None,
        )
        if not path_prefix and interpreter is not None:
            resolved = shutil.which(executable)
            if not resolved or not _same_nonlink_path(Path(resolved), Path(interpreter[0])):
                interpreter = None
        if interpreter is not None:
            launcher = interpreter[1]
        else:
            if (path_prefix and Path(executable).exists()) or not _is_valid_python_exe_name(exe_name):
                return ManagedCodexHook("custom", None)
            launcher = tokens[1:2] if exe_name in {"py", "py.exe"} and tokens[1:2] in PY_LAUNCHER_ARGS else []
        actual_flags = tokens[1:idx]
        if not any(actual_flags == launcher + flags for flags in LEGACY_PYTHON_FLAGS):
            return ManagedCodexHook("custom", None)
        if script_name == "uguard_hook.py":
            if (
                len(args) == 8
                and args[:3] == ["--client", "codex", "--event"]
                and args[3] in {"SessionStart", "PostCompact", "UserPromptSubmit", "PreToolUse", "Stop"}
                and args[4] == "--state-dir" and matches(args[5], hook_root / "state")
                and args[6] == "--log-dir" and matches(args[7], hook_root / "logs")
            ):
                return ManagedCodexHook("uguard", interpreter)
            return ManagedCodexHook("custom", None)
        if script_name == "session_context_loader.py" and args[:2] == ["--client", "codex"]:
            rest = args[2:]
            if rest and (
                len(rest) not in (2, 4) or rest[0] != "--state-dir"
                or not matches(rest[1], hook_root / "state" / "session-context")
                or (len(rest) == 4 and (rest[2] != "--log" or not matches(rest[3], hook_root / "logs" / "session-context.jsonl")))
            ):
                return ManagedCodexHook("custom", None)
            return ManagedCodexHook("loader", interpreter)
        if script_name in {"status_guard.py", "reply_repeat_guard.py"}:
            if (len(args) == 6 and args[:3] == ["--client", "codex", "--state-dir"]
                    and matches(args[3], hook_root / "state") and args[4] == "--log-dir"
                    and matches(args[5], hook_root / "logs")):
                return ManagedCodexHook(script_name, interpreter)
            return ManagedCodexHook("custom", None)
        if (
            script_name == "handoff_gate.py" and len(args) == 8
            and actual_flags in (launcher + HOOK_PYTHON_FLAGS, launcher + ["-I", "-B"])
            and args[:3] == ["--client", "codex", "--mode"] and args[3] in {"advisory", "enforce"}
            and args[4] == "--compact-limit" and re.fullmatch(r"[0-9]+", args[5])
            and args[6] == "--state-dir" and matches(args[7], hook_root / "state" / "handoff")
        ):
            return ManagedCodexHook("gate", interpreter, (args[3], int(args[5])))
        return ManagedCodexHook("custom", None)
    return None


def _codex_handoff_policy(
    doc: Dict[str, Any], policies: Set[Tuple[str, int]], requested_mode: Optional[str],
    requested_limit: Optional[int], *, repo_root: Optional[Path] = None,
    model_name: str = "", effort: str = "", explicit_window: Optional[int] = None,
    policy_file_value: Optional[Tuple[str, int]] = None,
) -> Tuple[str, int]:
    description = doc.get("description", "")
    if not isinstance(description, str):
        raise ValueError("Codex 钩子 description 字段必须是字符串")
    marker_prefix = "[user-guard codex-handoff"
    markers = [
        (index, line)
        for index, line in enumerate(description.split("\n"))
        if line.startswith(marker_prefix)
    ]
    if markers:
        match = HANDOFF_MARKER.fullmatch(markers[0][1].removesuffix("\r"))
        if len(markers) != 1 or match is None:
            raise ValueError("Codex 钩子 description 中的交接配置标记无效或重复")
        policies.add((match[1], int(match[2])))
    elif not policies and policy_file_value is not None:
        policies.add(policy_file_value)

    modes = {mode for mode, _ in policies}
    limits = {limit for _, limit in policies}
    if (requested_mode is None and len(modes) > 1) or (requested_limit is None and len(limits) > 1):
        raise ValueError("Codex 钩子交接策略不一致，请用 --codex-handoff-mode 和 --codex-handoff-compactions 指定需要保留的值")
    def_mode, def_limit = _default_handoff_policy("codex", repo_root, model_name=model_name, effort=effort, explicit_window=explicit_window)
    mode = requested_mode if requested_mode is not None else next(iter(modes), def_mode)
    limit = requested_limit if requested_limit is not None else next(iter(limits), def_limit)
    # 交接策略统一落盘至 handoff/policy.json；若旧版 description 残留标记则清除，不再向 hooks.json 回写动态标记以免引发无谓覆写。
    if markers:
        lines = description.split("\n")
        del lines[markers[0][0]]
        cleaned_desc = "\n".join(lines).rstrip("\r\n")
        if cleaned_desc:
            doc["description"] = cleaned_desc
        else:
            doc.pop("description", None)
    return mode, limit


def _read_codex_hooks(path: Path, raw: Optional[bytes]) -> Dict[str, Any]:
    if raw is None:
        return {"hooks": {}}
    doc = _read_json_object(path, raw)
    if "hooks" in doc and not isinstance(doc["hooks"], dict):
        raise ValueError(f"无法安全合并 {path}，hooks 字段必须是对象。")
    return doc


_CODEX_LEGACY_PRIMARY_KIND = {
    "SessionStart": "loader",
    "PostCompact": "gate",
    "UserPromptSubmit": "gate",
    "PreToolUse": "status_guard.py",
    "Stop": "reply_repeat_guard.py",
}


def _plan_codex_hooks(
    hooks_path: Path, template_path: Path, py_cmd: str,
    mode: Optional[str] = None, compact_limit: Optional[int] = None,
    *, verify_interpreters: bool = True, repo_root: Optional[Path] = None,
    config_bytes: Optional[bytes] = None,
) -> CodexHooksPlan:
    """逐条识别本项目钩子并合并为单入口 uguard_hook.py，保留用户 handler、信任信息及交接策略。"""
    _validate_path(hooks_path, directory=False)
    codex_root = hooks_path.parent.resolve()
    original = _read_optional_bytes(hooks_path)
    doc = _read_codex_hooks(hooks_path, original)
    initial = copy.deepcopy(doc)
    defaults = _read_codex_hooks(template_path, template_path.read_bytes())["hooks"]
    events = doc.setdefault("hooks", {})
    codex_path = codex_root.as_posix()
    quote_path = (lambda path: '"' + path + '"') if os.name == "nt" else shlex.quote
    quote_exe = (
        (lambda exe: f'"{exe}"' if Path(exe).is_absolute() or any(ch.isspace() for ch in exe) else exe)
        if os.name == "nt" else shlex.quote
    )
    py_prefix_size = len(shlex.split(py_cmd, posix=(os.name != "nt")))

    candidates = _hook_python_candidates()
    classifications = {}
    policies = set()
    for event, existing in events.items():
        if not isinstance(existing, list) or any(
            not isinstance(group, dict) or not isinstance(group.get("hooks"), list)
            or any(not isinstance(handler, dict) for handler in group["hooks"])
            for group in existing
        ):
            raise ValueError(f"无法安全合并 {hooks_path} 的 {event}，事件须包含钩子组列表及各组的 handler 对象列表。")
        if event not in defaults:
            continue
        for group in existing:
            for handler in group["hooks"]:
                managed = _codex_managed_hook(handler, codex_root, candidates)
                classifications[id(handler)] = managed
                if managed and managed.kind == "custom":
                    print(f"[!] {hooks_path} 的 {event} 包含自定义脚本命令，保留原 handler。", file=sys.stderr)
                if managed and managed.policy is not None:
                    policies.add(managed.policy)
    cx_model, cx_effort, cx_window = "", "", None
    cfg_toml = codex_root / "config.toml"
    cfg_raw = config_bytes if config_bytes is not None else _read_optional_bytes(cfg_toml)
    if cfg_raw is not None:
        try:
            top = tomllib.loads(cfg_raw.decode("utf-8-sig"))
            cx_model = str(top.get("model") or "").strip()
            cx_effort = str(top.get("model_reasoning_effort") or "").strip()
            raw_cw = top.get("model_context_window")
            if isinstance(raw_cw, int) and not isinstance(raw_cw, bool):
                cx_window = raw_cw
        except (UnicodeError, tomllib.TOMLDecodeError, ValueError, RecursionError):
            pass
    policy_file_val = _read_handoff_policy_file(codex_root / "hooks" / "state" / "handoff")
    mode, compact_limit = _codex_handoff_policy(
        doc, policies, mode, compact_limit, repo_root=repo_root,
        model_name=cx_model, effort=cx_effort, explicit_window=cx_window,
        policy_file_value=policy_file_val,
    )

    for event, groups in defaults.items():
        matcher = groups[0].get("matcher")
        desired = {}
        for handler in groups[0]["hooks"]:
            name = next(name for name in CODEX_HOOK_ENTRIES if name in handler["command"])
            kind = {"uguard_hook.py": "uguard", "handoff_gate.py": "gate", "session_context_loader.py": "loader"}.get(name, name)
            if mode == "off" and (kind == "gate" or (kind == "uguard" and event in {"PostCompact", "UserPromptSubmit"})):
                continue
            command = handler["command"].replace("--mode advisory --compact-limit 0", f"--mode {mode} --compact-limit {compact_limit}")
            script_start = command.index('"~/.codex/')
            script_command = re.sub(
                r'"~/.codex/([^"\n]+)"',
                lambda match: quote_path(codex_path + '/' + match.group(1)),
                command[script_start:],
            )
            command = f'{py_cmd} {script_command}'
            desired[kind] = {**handler, "command": command}

        if not desired and event not in events:
            continue
        existing = events.get(event, [])
        retained = set()
        first_matching_group = None
        merged = []
        primary_legacy = _CODEX_LEGACY_PRIMARY_KIND.get(event)
        for group in existing:
            matching = group.get("matcher") == matcher
            has_uguard = any(
                classifications.get(id(h)) and classifications[id(h)].kind == "uguard"
                for h in group["hooks"]
            )
            has_primary_legacy = any(
                classifications.get(id(h)) and classifications[id(h)].kind == primary_legacy
                for h in group["hooks"]
            )
            handlers = []
            custom_slots = set()
            for handler in group["hooks"]:
                managed = classifications[id(handler)]
                if managed and managed.kind == "custom" and matching and event == "SessionStart":
                    if any(Path(token).name in {"session_context_loader.py", "uguard_hook.py"} for token in _codex_hook_tokens(handler)):
                        custom_slots.add("uguard")
                if managed is None or managed.kind == "custom" or (managed.kind == "loader" and event != "SessionStart"):
                    handlers.append(handler)
                    continue
                kind = managed.kind
                target_kind = kind
                if kind not in desired and "uguard" in desired and matching:
                    if not has_uguard and (kind == primary_legacy or not has_primary_legacy):
                        target_kind = "uguard"
                if matching and target_kind in desired and target_kind not in retained:
                    updated_handler = handler
                    if handler["command"] != desired[target_kind]["command"]:
                        if verify_interpreters and (managed.interpreter is None or not _is_working_python_cmd(*managed.interpreter)):
                            updated_handler = {**handler, "command": desired[target_kind]["command"]}
                        else:
                            tokens = _codex_hook_tokens(handler)
                            launcher = managed.interpreter[1] if managed.interpreter else (
                                tokens[1:2] if PureWindowsPath(tokens[0]).name.lower() in {"py", "py.exe"} and tokens[1:2] in PY_LAUNCHER_ARGS else []
                            )
                            latest_args = _codex_hook_tokens(desired[target_kind])[py_prefix_size:]
                            if tokens[1:] != launcher + HOOK_PYTHON_FLAGS + latest_args:
                                prefix = " ".join([quote_exe(tokens[0]), *launcher, *HOOK_PYTHON_FLAGS])
                                updated_handler = {**handler, "command": prefix + desired[target_kind]["command"][len(py_cmd):]}
                    handlers.append(updated_handler)
                    retained.add(target_kind)
            retained.update(custom_slots)
            if handlers or not group["hooks"]:
                updated_group = {**group, "hooks": handlers}
                if matching and first_matching_group is None:
                    first_matching_group = updated_group
                merged.append(updated_group)

        missing = [handler for kind, handler in desired.items() if kind not in retained]
        if missing:
            if first_matching_group is None:
                first_matching_group = {} if matcher is None else {"matcher": matcher}
                first_matching_group["hooks"] = []
                merged.append(first_matching_group)
            first_matching_group["hooks"].extend(missing)
        if merged != existing:
            if merged:
                events[event] = merged
            else:
                events.pop(event, None)
    try:
        content = _preserve_text_format(_json_bytes(doc), original)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"无法安全合并 {hooks_path}，钩子注册表不能写成有效的 UTF-8 JSON: {exc}") from exc
    change = FileChange(hooks_path, original, content) if doc != initial else None
    return CodexHooksPlan(change, mode, compact_limit)


def _codex_hook_script_names() -> List[str]:
    return [*CODEX_HOOK_ENTRIES, "user_words.py"]


def _sync_codex_hooks(
    user_guard_hooks_dir: Path,
    codex_root: Path,
    plan: CodexHooksPlan,
    dry_run: bool = False,
) -> None:
    """同步 Codex 单入口与共享生命周期钩子脚本，合并注册表并落盘交接策略。"""
    hooks_path = codex_root / "hooks.json"
    dst_hooks_dir = codex_root / "hooks"
    mode, compact_limit = plan.mode, plan.compact_limit
    hook_scripts = _codex_hook_script_names()
    for target in (dst_hooks_dir, *(dst_hooks_dir / name for name in hook_scripts)):
        if _is_link_or_junction(target):
            raise ValueError(f"Codex 钩子脚本或目录是链接，请先核对: {target}")
    scripts_updated: List[str] = []

    for name in hook_scripts:
        src_bytes = (user_guard_hooks_dir / name).read_bytes()
        dst_file = dst_hooks_dir / name
        original = _read_optional_bytes(dst_file)
        if original == src_bytes:
            continue
        scripts_updated.append(name)
        if not dry_run:
            _atomic_write(FileChange(dst_file, original, src_bytes))
    src_lib_dir = user_guard_hooks_dir / "_lib"
    if src_lib_dir.is_dir():
        dst_lib_dir = dst_hooks_dir / "_lib"
        if _is_link_or_junction(dst_lib_dir):
            raise ValueError(f"Codex 钩子共享库目录是链接，请先核对: {dst_lib_dir}")
        for lib_name in CODEX_HOOK_LIB_FILES:
            src_lib = src_lib_dir / lib_name
            dst_lib = dst_lib_dir / lib_name
            if _is_link_or_junction(dst_lib):
                raise ValueError(f"Codex 钩子共享库文件是链接，请先核对: {dst_lib}")
            src_bytes = src_lib.read_bytes()
            original = _read_optional_bytes(dst_lib)
            if original == src_bytes:
                continue
            scripts_updated.append(f"_lib/{lib_name}")
            if not dry_run:
                _atomic_write(FileChange(dst_lib, original, src_bytes))

    if scripts_updated:
        action = "将同步" if dry_run else "已同步"
        prefix = "[Dry-Run]" if dry_run else "[+]"
        print(f"{prefix} {action} Codex 钩子脚本至 {dst_hooks_dir}: {', '.join(scripts_updated)}")

    # 安全提交序：1) 先写入新钩子与 _lib -> 2) 提交 hooks.json 注册表 -> 3) 注册表成功后落盘 policy.json -> 4) 清理缓存与废弃锁文件
    if plan.change is None:
        print("[*] Codex 钩子注册表已是最新状态，保留现有文件字节。")
        if scripts_updated and not dry_run:
            print("[!] 已更新 Codex 钩子脚本内容；若本机已启用 [hooks.state] 信任哈希，请在 Codex 终端执行 /hooks 复核。")
    elif dry_run:
        print(f"[Dry-Run] 将合并 Codex 钩子注册表 {hooks_path}（交接模式 {mode}，压缩次数阈值 {compact_limit}）")
    else:
        _atomic_write(plan.change)
        print(f"[+] 已合并 Codex 钩子注册表 {hooks_path}（交接模式 {mode}，压缩次数阈值 {compact_limit}）")
        print("[!] 若本机 Codex 已启用钩子信任哈希（[hooks.state]），请在 Codex 交互终端执行 /hooks 复核并重新信任变更后的钩子。")

    policy_change = _handoff_policy_file_change(dst_hooks_dir / "state" / "handoff", mode, compact_limit)
    _apply_file_change(policy_change, dry_run)

    for pycache_dir in (dst_hooks_dir / "__pycache__", dst_hooks_dir / "_lib" / "__pycache__"):
        _validate_path(pycache_dir, directory=True)
        _validate_tree_links(pycache_dir)
        if pycache_dir.is_dir():
            if dry_run:
                print(f"  [Dry-Run CLEAN] 将清理 Codex 钩子字节码缓存: {pycache_dir}")
            else:
                shutil.rmtree(pycache_dir)
    _clean_legacy_session_lock_files(dst_hooks_dir / "state", dry_run=dry_run)


def _validate_codex_assets(
    codex_root: Path, codex_template_dir: Path, args: argparse.Namespace, hooks_plan: Optional[CodexHooksPlan],
) -> None:
    """在双端任一目录写入前，检查目标路径及本次需要的全部 Codex 模板。"""
    _validate_path(codex_root / "config.toml", directory=False)
    if not args.no_codex_agents:
        source_agents = _validate_path(codex_template_dir / "agents", directory=True)
        if not source_agents.is_dir():
            raise ValueError(f"找不到 Codex 只读子代理模板目录 {source_agents}")
        _validate_path(codex_root / "agents", directory=True)
        for source in sorted(source_agents.glob("*.toml")):
            _decode_utf8(source, _validate_path(source, directory=False, allow_hardlinks=True).read_bytes())
            _validate_path(codex_root / "agents" / source.name, directory=False)
    if hooks_plan is not None:
        hooks_dir = codex_root / "hooks"
        _validate_path(hooks_dir, directory=True)
        if hooks_plan.mode == "off":
            _validate_path(hooks_dir / "handoff_gate.py", directory=False)
        for name in _codex_hook_script_names():
            source = codex_template_dir.parent / "user-guard" / "hooks" / name
            _decode_utf8(source, _validate_path(source, directory=False, allow_hardlinks=True).read_bytes())
            _validate_path(hooks_dir / name, directory=False)
        _validate_path(hooks_dir / "_lib", directory=True)
        src_lib_dir = codex_template_dir.parent / "user-guard" / "hooks" / "_lib"
        if os.path.lexists(src_lib_dir):
            _validate_path(src_lib_dir, directory=True)
        for lib_name in CODEX_HOOK_LIB_FILES:
            src_lib = src_lib_dir / lib_name
            _decode_utf8(src_lib, _validate_path(src_lib, directory=False, allow_hardlinks=True).read_bytes())
            _validate_path(hooks_dir / "_lib" / lib_name, directory=False)
        for rel in ("state", "state/handoff", "state/session-context", "state/user-words", "logs"):
            _validate_path(hooks_dir / rel, directory=True)
        _validate_path(hooks_dir / "state" / "handoff" / "policy.json", directory=False)
        _validate_path(hooks_dir / "logs" / "session-context.jsonl", directory=False)
        for pycache in (hooks_dir / "__pycache__", hooks_dir / "_lib" / "__pycache__"):
            _validate_tree_links(_validate_path(pycache, directory=True))
        _validate_tree_links(hooks_dir / "state")


# 六、Claude Code、路由器与 CC Switch 同步


def _sync_claude_agents(claude_template_dir: Path, claude_root: Path, dry_run: bool = False) -> None:
    for source in sorted((claude_template_dir / "agents").glob("readonly-*.md")):
        target = claude_root / "agents" / source.name
        original = _read_optional_bytes(target)
        content = source.read_bytes()
        if original != content:
            _apply_file_change(FileChange(target, original, content), dry_run)


def _claude_hook_tokens(handler: Dict[str, Any]) -> List[str]:
    if handler.get("type") != "command" or not isinstance(handler.get("command"), str):
        return []
    args = handler.get("args")
    if isinstance(args, list) and all(isinstance(arg, str) for arg in args):
        return [handler["command"].strip('"'), *args]
    return _codex_hook_tokens(handler)


def _claude_managed_script(handler: Dict[str, Any], claude_root: Path) -> Optional[str]:
    tokens = _claude_hook_tokens(handler)
    if len(tokens) < 2 or not tokens[0] or tokens[0].endswith(("/", "\\")):
        return None
    exe_token = tokens[0]
    if os.name != "nt" and ("/" in exe_token or "\\" in exe_token) and ("\\" in exe_token or not Path(exe_token).is_absolute()):
        return None
    if os.name == "nt" and ("/" in exe_token or "\\" in exe_token) and not PureWindowsPath(exe_token).is_absolute():
        return None
    exe_name = PureWindowsPath(exe_token).name.lower()
    if not _is_valid_python_exe_name(exe_name):
        return None
    idx = 2 if exe_name in {"py", "py.exe"} and tokens[1:2] in PY_LAUNCHER_ARGS else 1
    while idx < len(tokens):
        if tokens[idx] == "-X" and idx + 1 < len(tokens):
            idx += 2
        elif tokens[idx] in {"-I", "-B", "-u", "-S", "-E", "-s"}:
            idx += 1
        else:
            break
    if idx >= len(tokens):
        return None
    target = tokens[idx]
    name = Path(target).name
    if name in (*CLAUDE_HOOK_SCRIPTS, *CLAUDE_RETIRED_SCRIPTS):
        try:
            if _same_nonlink_path(Path(target).expanduser(), claude_root / "hooks" / name):
                return name
        except (OSError, RuntimeError, ValueError):
            return None
    return None


def _claude_handoff_policy(
    handlers: List[Dict[str, Any]], mode: Optional[str], compact_limit: Optional[int],
    *, repo_root: Optional[Path] = None,
    model_name: str = "", effort: str = "", explicit_window: Optional[int] = None,
    policy_file_value: Optional[Tuple[str, int]] = None,
) -> Tuple[str, int]:
    policies = set()
    for handler in handlers:
        tokens = _claude_hook_tokens(handler)
        try:
            old_mode = tokens[tokens.index("--mode") + 1]
            old_limit = tokens[tokens.index("--compact-limit") + 1]
            if old_mode in {"advisory", "enforce", "off"} and re.fullmatch(r"[0-9]+", old_limit):
                policies.add((old_mode, int(old_limit)))
        except (ValueError, IndexError):
            continue
    if not policies and policy_file_value is not None:
        policies.add(policy_file_value)
    modes, limits = {item[0] for item in policies}, {item[1] for item in policies}
    if (mode is None and len(modes) > 1) or (compact_limit is None and len(limits) > 1):
        raise ValueError("Claude 交接策略不一致，请显式指定 --claude-handoff-mode 和 --claude-handoff-compactions")
    def_mode, def_limit = _default_handoff_policy("claude", repo_root, model_name=model_name, effort=effort, explicit_window=explicit_window)
    return mode or next(iter(modes), def_mode), compact_limit if compact_limit is not None else next(iter(limits), def_limit)


def _plan_claude_settings(
    settings_path: Path, template_path: Path, py_cmd: str,
    mode: Optional[str] = None, compact_limit: Optional[int] = None, *,
    include_hooks: bool = True, include_model: bool = True, overwrite_model: bool = False,
    verify_interpreters: bool = True, repo_root: Optional[Path] = None,
) -> CodexHooksPlan:
    """按目标脚本路径迁移托管钩子为单入口 uguard_hook.py，其余设置及第三方 handler 保持原值。"""
    original = _read_optional_bytes(settings_path)
    doc = _read_json_object(settings_path, original)
    initial = copy.deepcopy(doc)
    claude_root = settings_path.parent.resolve()
    env = doc.get("env", {})
    if not isinstance(env, dict):
        raise ValueError(f"{settings_path} 的 env 必须是对象")
    if include_model:
        if overwrite_model or "effortLevel" not in doc:
            doc["effortLevel"] = _default_claude_effort(repo_root)
        if overwrite_model:
            env.pop("CLAUDE_CODE_EFFORT_LEVEL", None)
    policy_file_val = _read_handoff_policy_file(claude_root / "hooks" / "state" / "handoff")
    if include_hooks:
        events = doc.setdefault("hooks", {})
        if not isinstance(events, dict):
            raise ValueError(f"{settings_path} 的 hooks 必须是对象")
        defaults = _read_json_object(template_path, template_path.read_bytes())["hooks"]
        managed = {}
        managed_events: Set[str] = set()
        prefixes = {}
        verified = {}
        gates = []
        for event, groups in events.items():
            if not isinstance(groups, list) or any(
                not isinstance(group, dict) or not isinstance(group.get("hooks"), list)
                or any(not isinstance(handler, dict) for handler in group["hooks"]) for group in groups
            ):
                raise ValueError(f"{settings_path} 的 {event} 必须包含钩子组与 handler 对象列表")
            for group in groups:
                for handler in group["hooks"]:
                    name = _claude_managed_script(handler, claude_root)
                    if name is None:
                        continue
                    managed[id(handler)] = name
                    managed_events.add(event)
                    if name == "handoff_gate.py":
                        gates.append(handler)
                    tokens = _claude_hook_tokens(handler)
                    executable = tokens[0]
                    launcher = tokens[1:2] if PureWindowsPath(executable).name.lower() in {"py", "py.exe"} and tokens[1:2] in PY_LAUNCHER_ARGS else []
                    resolved = executable if Path(executable).is_absolute() else shutil.which(executable)
                    if resolved and verify_interpreters:
                        key = (resolved, tuple(launcher))
                        if key not in verified:
                            verified[key] = _is_working_python_cmd(resolved, launcher)
                        if verified[key]:
                            quote = ((lambda value: '"' + value + '"' if Path(value).is_absolute() or any(c.isspace() for c in value) else value)
                                     if os.name == "nt" else shlex.quote)
                            prefixes.setdefault(name, " ".join([quote(executable), *launcher, *HOOK_PYTHON_FLAGS]))
        # 关闭模式通过现有托管钩子不含交接事件或 policy.json 沿用，无需添加非标准 settings 字段。
        has_uguard = any(sname == "uguard_hook.py" for sname in managed.values())
        modern = any("args" not in handler and "--client" in tokens
                     and tokens[2 if tokens[1:2] in PY_LAUNCHER_ARGS else 1:][:4] == HOOK_PYTHON_FLAGS
                     for groups in events.values() for group in groups for handler in group["hooks"]
                     if id(handler) in managed for tokens in [_claude_hook_tokens(handler)])
        if mode is None and managed and modern:
            if has_uguard:
                if not (managed_events & {"PostCompact", "UserPromptSubmit"}):
                    mode = "off"
            elif not gates:
                mode = "off"
        cl_model = str(env.get("ANTHROPIC_MODEL") or "").strip()
        cl_effort = str(doc.get("effortLevel") or "").strip()
        raw_cl_win = str(env.get("CLAUDE_CODE_MAX_CONTEXT_TOKENS") or "").strip()
        cl_window = int(raw_cl_win) if raw_cl_win.isdigit() else None
        mode, compact_limit = _claude_handoff_policy(
            gates, mode, compact_limit, repo_root=repo_root,
            model_name=cl_model, effort=cl_effort, explicit_window=cl_window,
            policy_file_value=policy_file_val,
        )
        for event, groups in list(events.items()):
            retained = []
            for group in groups:
                handlers = [handler for handler in group["hooks"] if id(handler) not in managed]
                if handlers or not group["hooks"]:
                    retained.append({**group, "hooks": handlers})
            if retained:
                events[event] = retained
            else:
                events.pop(event, None)
        quote_path = (lambda value: '"' + value + '"') if os.name == "nt" else shlex.quote
        for event, groups in defaults.items():
            default_group = groups[0]
            desired = []
            for handler in default_group["hooks"]:
                command = handler["command"]
                name = next(name for name in CLAUDE_HOOK_SCRIPTS if name in command)
                if mode == "off" and (name == "handoff_gate.py" or (name == "uguard_hook.py" and event in {"PostCompact", "UserPromptSubmit"})):
                    continue
                command = command[command.index('"~/.claude/'):]
                command = re.sub(r'"~/.claude/([^"\n]+)"',
                                 lambda match: quote_path(claude_root.as_posix() + "/" + match[1]), command)
                command = command.replace("--mode advisory --compact-limit 0", f"--mode {mode} --compact-limit {compact_limit}")
                desired.append({**handler, "command": prefixes.get(name, next(iter(prefixes.values()), py_cmd)) + " " + command})
            if not desired:
                continue
            existing = events.setdefault(event, [])
            target = next((group for group in existing if group.get("matcher") == default_group.get("matcher")), None)
            if target is None:
                target = {key: value for key, value in default_group.items() if key != "hooks"}
                target["hooks"] = []
                existing.append(target)
            target["hooks"].extend(desired)
    else:
        cl_model = str(env.get("ANTHROPIC_MODEL") or "").strip()
        cl_effort = str(doc.get("effortLevel") or "").strip()
        raw_cl_win = str(env.get("CLAUDE_CODE_MAX_CONTEXT_TOKENS") or "").strip()
        cl_window = int(raw_cl_win) if raw_cl_win.isdigit() else None
        def_mode, def_limit = _default_handoff_policy(
            "claude", repo_root, model_name=cl_model, effort=cl_effort, explicit_window=cl_window,
        )
        mode, compact_limit = mode or def_mode, compact_limit if compact_limit is not None else def_limit
    content = _preserve_text_format(_json_bytes(doc), original)
    return CodexHooksPlan(FileChange(settings_path, original, content) if doc != initial else None, mode, compact_limit)


def _claude_hook_script_names() -> List[str]:
    return list(CLAUDE_HOOK_SCRIPTS)


def _claude_referenced_retired_scripts(
    settings_path: Path, plan: CodexHooksPlan, *, dry_run: bool
) -> Set[str]:
    """检查已提交（或 dry-run 计划态）的 settings.json 中是否仍有自定义 handler 引用退役脚本名，防断链删除。"""
    raw: Optional[bytes]
    if dry_run and plan.change is not None:
        raw = plan.change.content
    else:
        raw = _read_optional_bytes(settings_path)
    if raw is None:
        return set()
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, ValueError, RecursionError):
        return set(CLAUDE_RETIRED_SCRIPTS)
    if not isinstance(doc, dict):
        return set(CLAUDE_RETIRED_SCRIPTS)
    events = doc.get("hooks")
    if not isinstance(events, dict):
        return set()
    referenced: Set[str] = set()
    retired_set = set(CLAUDE_RETIRED_SCRIPTS)
    for groups in events.values():
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                continue
            for handler in group["hooks"]:
                if not isinstance(handler, dict):
                    continue
                for tok in _claude_hook_tokens(handler):
                    tok_name = PureWindowsPath(tok).name
                    if tok_name in retired_set:
                        referenced.add(tok_name)
                cmd = handler.get("command")
                if isinstance(cmd, str):
                    for name in retired_set:
                        if name in cmd:
                            referenced.add(name)
                args = handler.get("args")
                if isinstance(args, list):
                    for arg in args:
                        if isinstance(arg, str):
                            for name in retired_set:
                                if name in arg:
                                    referenced.add(name)
    return referenced


def _sync_claude_hooks(
    source_hooks: Path, claude_root: Path, plan: CodexHooksPlan, dry_run: bool = False,
) -> None:
    """按安全事务提交序同步 Claude 钩子：1) 写入脚本与 _lib -> 2) 提交 settings.json 注册表 -> 3) 落盘 policy.json -> 4) 清理无引用退役脚本与缓存。"""
    hooks_dir = claude_root / "hooks"
    # 阶段 1：写入/更新新钩子脚本与共享库 _lib
    for name in _claude_hook_script_names():
        target = hooks_dir / name
        original, content = _read_optional_bytes(target), (source_hooks / name).read_bytes()
        if original != content:
            _apply_file_change(FileChange(target, original, content), dry_run)
    src_lib_dir = source_hooks / "_lib"
    if src_lib_dir.is_dir():
        dst_lib_dir = hooks_dir / "_lib"
        _validate_path(dst_lib_dir, directory=True)
        for lib_name in HOOK_LIB_FILES:
            src_lib = src_lib_dir / lib_name
            if not src_lib.is_file():
                continue
            target_lib = _validate_path(dst_lib_dir / lib_name, directory=False)
            original, content = _read_optional_bytes(target_lib), src_lib.read_bytes()
            if original != content:
                _apply_file_change(FileChange(target_lib, original, content), dry_run)
    # 阶段 2：先提交 settings.json 注册表，成功后再落盘 handoff/policy.json（避免注册表写入失败留下混合状态或断链）
    _apply_file_change(plan.change, dry_run)
    policy_change = _handoff_policy_file_change(hooks_dir / "state" / "handoff", plan.mode, plan.compact_limit)
    _apply_file_change(policy_change, dry_run)
    # 阶段 3：注册表成功落盘后清理未被 settings.json 自定义 handler 引用的退役脚本、__pycache__ 与废弃会话锁文件
    referenced_retired = _claude_referenced_retired_scripts(claude_root / "settings.json", plan, dry_run=dry_run)
    for name in CLAUDE_RETIRED_SCRIPTS:
        if name in referenced_retired:
            print(f"[!] 保留 Claude 钩子脚本 {hooks_dir / name}（settings.json 中仍有自定义 handler 引用）。")
            continue
        target = _validate_path(hooks_dir / name, directory=False)
        if target.exists():
            if dry_run:
                print(f"[Dry-Run CLEAN] 将清理 Claude 废弃钩子 {target}")
            else:
                target.unlink()
    for cache in (hooks_dir / "__pycache__", hooks_dir / "_lib" / "__pycache__"):
        _validate_tree_links(cache)
        if cache.is_dir():
            if dry_run:
                print(f"[Dry-Run CLEAN] 将清理 {cache}")
            else:
                shutil.rmtree(cache)
    _clean_legacy_session_lock_files(hooks_dir / "state", dry_run=dry_run)


def _cc_router_files(template_dir: Path, claude_root: Path) -> List[Tuple[Path, Path]]:
    pairs = [(source, claude_root / "router" / rel) for source, rel in _cc_router_template_sources(template_dir)]
    primary = claude_root / "router" / "router.json"
    if not primary.exists():
        pairs.append((template_dir / ("router.windows.json" if os.name == "nt" else "router.wsl.json"), primary))
    return pairs


def _sync_cc_router(template_dir: Path, claude_root: Path, dry_run: bool = False) -> None:
    for source, target in _cc_router_files(template_dir, claude_root):
        original, content = _read_optional_bytes(target), source.read_bytes()
        if target.name == "router.json" and original is None:
            config = json.loads(content.decode("utf-8-sig"))
            repo_root = template_dir.parent.parent.parent
            router = _load_fleet_profile(repo_root).get("runtime_tunables", {}).get("headless_dispatch", {}).get("router", {})
            port = router.get("port" if os.name == "nt" else "wsl_port", config.get("port"))
            if type(port) is int and 1 <= port <= 65535 and config.get("port") != port:
                config["port"] = port
                content = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if content != original:
            _apply_file_change(FileChange(target, original, content), dry_run)
        if not dry_run and target.suffix in {".sh", ".py"}:
            try:
                if stat.S_IMODE(target.stat().st_mode) != 0o755:
                    target.chmod(0o755)
            except OSError:
                pass


def _load_ccswitch_admin(repo_root: Path) -> ModuleType:
    source = repo_root / "template" / "claude" / "router" / "ccswitch_admin.py"
    _validate_path(source, directory=False, allow_hardlinks=True)
    module = ModuleType("installer_ccswitch_admin")
    module.__file__ = str(source)
    # 不通过导入机制生成字节码缓存，即使调用方没有启用 -B，体检也保持零写入。
    exec(compile(source.read_bytes(), str(source), "exec"), module.__dict__)
    return module


def _validate_claude_assets(repo_root: Path, claude_root: Path, args: argparse.Namespace) -> None:
    _validate_path(claude_root, directory=True)
    _validate_path(claude_root / "settings.json", directory=False)
    sources = []
    if not args.no_claude_agents:
        source_agents = _validate_path(repo_root / "template/claude/agents", directory=True)
        if not source_agents.is_dir():
            raise ValueError(f"找不到 Claude 只读子代理模板目录 {source_agents}")
        _validate_path(claude_root / "agents", directory=True)
        sources.extend((source, claude_root / "agents" / source.name)
                       for source in sorted(source_agents.glob("readonly-*.md")))
    if not args.no_claude_hooks:
        hooks_dir = _validate_path(claude_root / "hooks", directory=True)
        _validate_path(hooks_dir / "_lib", directory=True)
        for lib_name in HOOK_LIB_FILES:
            _validate_path(hooks_dir / "_lib" / lib_name, directory=False)
        for name in CLAUDE_RETIRED_SCRIPTS:
            _validate_path(hooks_dir / name, directory=False)
        for rel in ("state", "state/handoff", "state/session-context", "state/user-words", "logs"):
            _validate_path(hooks_dir / rel, directory=True)
        _validate_path(hooks_dir / "state" / "handoff" / "policy.json", directory=False)
        _validate_path(hooks_dir / "logs" / "session-context.jsonl", directory=False)
        _validate_tree_links(hooks_dir / "__pycache__")
        _validate_tree_links(hooks_dir / "_lib" / "__pycache__")
        _validate_tree_links(hooks_dir / "state")
        sources.append((repo_root / "template/claude/router/ccswitch_admin.py", hooks_dir / "ccswitch_admin.py"))
        sources.extend((repo_root / "template/user-guard/hooks" / name, hooks_dir / name)
                       for name in _claude_hook_script_names())
        src_lib_dir = repo_root / "template/user-guard/hooks/_lib"
        if os.path.lexists(src_lib_dir):
            _validate_path(src_lib_dir, directory=True)
            sources.extend(
                (src_lib_dir / lib_name, hooks_dir / "_lib" / lib_name)
                for lib_name in HOOK_LIB_FILES
                if os.path.lexists(src_lib_dir / lib_name)
            )
    if args.with_cc_router:
        _validate_tree_links(claude_root / "router")
        sources.extend(_cc_router_files(repo_root / "template/claude/router", claude_root))
    for source, target in sources:
        _decode_utf8(source, _validate_path(source, directory=False, allow_hardlinks=True).read_bytes())
        _read_optional_bytes(target)


# 七、零写入升级体检


def _read_pe_file_version(binary_path: Path) -> Optional[str]:
    """Windows 纯文件只读提取原生 PE 可执行文件版本（零进程、不启动 GUI）。"""
    if os.name != "nt":
        return None
    try:
        if not binary_path.is_file() or _is_link_or_junction(binary_path):
            return None
        import ctypes
        import ctypes.wintypes as wt

        ver = ctypes.windll.version
        ver.GetFileVersionInfoSizeW.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)]
        ver.GetFileVersionInfoSizeW.restype = wt.DWORD
        ver.GetFileVersionInfoW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID]
        ver.GetFileVersionInfoW.restype = wt.BOOL
        ver.VerQueryValueW.argtypes = [wt.LPCVOID, wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wt.UINT)]
        ver.VerQueryValueW.restype = wt.BOOL

        path_str = str(binary_path)
        size = int(ver.GetFileVersionInfoSizeW(path_str, None))
        if size <= 0 or size > 4 * 1024 * 1024:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path_str, 0, size, buf):
            return None
        ptr = ctypes.c_void_p()
        length = wt.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None
        if not ptr.value or length.value < 52:
            return None
        vals = (ctypes.c_uint32 * 6).from_address(ptr.value)
        if vals[0] != 0xFEEF04BD:
            return None
        ms, ls = (vals[4] or vals[2]), (vals[5] or vals[3])
        if not (ms or ls):
            return None
        parts = [(ms >> 16) & 0xFFFF, ms & 0xFFFF, (ls >> 16) & 0xFFFF, ls & 0xFFFF]
        while len(parts) > 3 and parts[-1] == 0:
            parts.pop()
        return ".".join(str(part) for part in parts)
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _read_dpkg_package_version(
    package_name: str, status_path: Path = Path("/var/lib/dpkg/status"),
) -> Optional[str]:
    """Debian/Ubuntu 纯文件只读解析 dpkg 已安装包版本（不启动 GUI 或子进程）。"""
    if os.name == "nt" or not package_name:
        return None
    try:
        if not status_path.is_file() or _is_link_or_junction(status_path) or status_path.stat().st_size > 64 * 1024 * 1024:
            return None
        target = package_name.strip().lower()
        cur_pkg = ""
        cur_installed = False
        cur_ver = ""
        with status_path.open("r", encoding="utf-8", errors="replace") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line:
                    if cur_pkg == target and cur_installed and cur_ver:
                        return cur_ver
                    cur_pkg, cur_installed, cur_ver = "", False, ""
                    continue
                if line.startswith("Package:"):
                    cur_pkg = line.split(":", 1)[1].strip().lower()
                elif line.startswith("Status:"):
                    cur_installed = "installed" in line.split(":", 1)[1].lower().split()
                elif line.startswith("Version:"):
                    cur_ver = line.split(":", 1)[1].strip()
        if cur_pkg == target and cur_installed and cur_ver:
            return cur_ver
    except OSError:
        return None
    return None


def _read_desktop_app_version(desktop_binary: Optional[str]) -> Optional[str]:
    """纯文件只读提取桌面应用包版本（不启动 GUI 进程）。"""
    if not desktop_binary:
        return None
    try:
        real_bin = Path(desktop_binary).resolve()
    except OSError:
        real_bin = Path(desktop_binary)
    def _append_bin_roots(bin_path: Path, out_roots: List[Path]) -> None:
        for r in ([bin_path.parent] + ([bin_path.parent.parent] if bin_path.parent.name.lower() == "bin" and bin_path.parent.parent != bin_path.parent else [])):
            if r not in out_roots:
                out_roots.append(r)

    candidate_roots: List[Path] = []
    _append_bin_roots(real_bin, candidate_roots)
    try:
        if real_bin.is_file() and not _is_link_or_junction(real_bin) and 0 < real_bin.stat().st_size <= 65536:
            head_bytes = real_bin.read_bytes()
            if head_bytes.startswith(b"#!"):
                script_txt = head_bytes.decode("utf-8", errors="ignore")
                bin_stem = re.escape(real_bin.stem)
                for m_exec in re.finditer(rf"((?:[A-Za-z]:)?(?:/[A-Za-z0-9_./-]+)+/{bin_stem})\b", script_txt, re.I):
                    exec_cand = Path(m_exec.group(1))
                    if os.name == "nt" or _is_posix_native_cli_path(str(exec_cand)):
                        try:
                            _append_bin_roots(exec_cand.resolve(), candidate_roots)
                        except OSError:
                            _append_bin_roots(exec_cand, candidate_roots)
    except OSError:
        pass
    for app_root in candidate_roots:
        res_dir = app_root / "resources"
        if _is_link_or_junction(res_dir):
            continue
        for rel, prefer_ide_only in (
            ("resources/app/product.json", True),
            ("resources/app/package.json", False),
            ("resources/tauri.conf.json", False),
            ("resources/package.json", False),
        ):
            cand = app_root / rel
            try:
                if (
                    cand.is_file()
                    and not _is_link_or_junction(cand)
                    and not _is_link_or_junction(cand.parent)
                    and cand.stat().st_size <= 2 * 1024 * 1024
                ):
                    doc = json.loads(cand.read_text(encoding="utf-8-sig"))
                    if isinstance(doc, dict):
                        ver = doc.get("ideVersion") if prefer_ide_only else (doc.get("ideVersion") or doc.get("version"))
                        if not ver and not prefer_ide_only and isinstance(doc.get("package"), dict):
                            ver = doc["package"].get("version")
                        if isinstance(ver, str) and ver.strip():
                            return ver.strip()
            except (OSError, ValueError, TypeError, RecursionError):
                continue
        asar = res_dir / "app.asar"
        try:
            if asar.is_file() and not _is_link_or_junction(asar):
                with asar.open("rb") as handle:
                    header = handle.read(16)
                    if len(header) != 16:
                        continue
                    pickle0, header_size, _, json_len = struct.unpack("<IIII", header)
                    if pickle0 != 4 or not (0 < json_len <= 16 * 1024 * 1024 and json_len + 8 <= header_size <= 32 * 1024 * 1024):
                        continue
                    tree = json.loads(handle.read(json_len).decode("utf-8-sig"))
                    files = tree.get("files") if isinstance(tree, dict) else None
                    if not isinstance(files, dict):
                        continue
                    for entry_name, prefer_ide_only in (("product.json", True), ("package.json", False)):
                        pkg_entry = files.get(entry_name)
                        if not isinstance(pkg_entry, dict):
                            continue
                        offset = int(pkg_entry.get("offset", -1))
                        size = int(pkg_entry.get("size", -1))
                        if offset < 0 or not (0 < size <= 512 * 1024):
                            continue
                        handle.seek(8 + header_size + offset)
                        pkg = json.loads(handle.read(size).decode("utf-8-sig"))
                        if isinstance(pkg, dict):
                            ver = pkg.get("ideVersion") if prefer_ide_only else (pkg.get("ideVersion") or pkg.get("version"))
                            if isinstance(ver, str) and ver.strip():
                                return ver.strip()
        except (OSError, ValueError, TypeError, RecursionError, struct.error):
            continue
    if os.name == "nt" and real_bin.suffix.lower() == ".exe":
        pe_ver = _read_pe_file_version(real_bin)
        if pe_ver:
            return pe_ver
    if (
        os.name != "nt"
        and real_bin.name.lower() == "cc-switch"
        and real_bin.as_posix().startswith(("/usr/bin/", "/usr/sbin/", "/opt/"))
        and real_bin.is_file()
        and not _is_link_or_junction(real_bin)
    ):
        dpkg_ver = _read_dpkg_package_version("cc-switch")
        if dpkg_ver:
            return dpkg_ver
    return None


_AUDIT_ZERO_DISK_WRITE: contextvars.ContextVar[bool] = contextvars.ContextVar("_AUDIT_ZERO_DISK_WRITE", default=False)


@contextlib.contextmanager
def _zero_disk_write_audit_scope() -> Iterator[None]:
    """在 --audit-upgrade 体检期间开启严格零磁盘写入域，禁止创建临时目录与字节码缓存。"""
    token = _AUDIT_ZERO_DISK_WRITE.set(True)
    prev_bc = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        yield
    finally:
        sys.dont_write_bytecode = prev_bc
        _AUDIT_ZERO_DISK_WRITE.reset(token)


def _audit_cli(info: Dict[str, Any]) -> Dict[str, Any]:
    report = {key: info.get(key) for key in (
        "native_installed", "native_binary", "native_desktop_binary", "native_status", "interop_status",
    )}
    report["version"] = None
    report["desktop_version"] = _read_desktop_app_version(info.get("native_desktop_binary"))
    binary = info.get("native_binary")
    if binary:
        if "cc-switch" in str(binary).lower():
            offline_ver = _read_desktop_app_version(str(binary))
            if offline_ver:
                report["version"] = offline_ver
                if not report["desktop_version"]:
                    report["desktop_version"] = offline_ver
                return report
            if _AUDIT_ZERO_DISK_WRITE.get():
                # --audit-upgrade 严格零磁盘写入：离线元数据未命中时不创建临时目录、不拉起 GUI/子进程
                return report
        try:
            cmd = (
                [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", binary, "--version"]
                if os.name == "nt" and str(binary).lower().endswith((".cmd", ".bat"))
                else [binary, "--version"]
            )
            options = dict(stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3)
            if "cc-switch" in str(binary).lower():
                isolated_home = tempfile.mkdtemp(prefix="cc-switch-audit-")
                isolated_env = dict(os.environ)
                for key in ("HOME", "XDG_CONFIG_HOME", "APPDATA", "LOCALAPPDATA"):
                    isolated_env[key] = isolated_home
                proc_handle = None
                try:
                    popen_kwargs: Dict[str, Any] = dict(
                        env=isolated_env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                    if os.name != "nt":
                        popen_kwargs["start_new_session"] = True
                    proc_handle = subprocess.Popen(cmd, **popen_kwargs)
                    try:
                        out, err = proc_handle.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        if os.name != "nt":
                            try:
                                os.killpg(proc_handle.pid, signal.SIGKILL)
                            except OSError:
                                proc_handle.kill()
                        else:
                            subprocess.run(
                                ["taskkill", "/F", "/T", "/PID", str(proc_handle.pid)],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=2, check=False,
                            )
                            proc_handle.kill()
                        try:
                            proc_handle.communicate(timeout=2)
                        except (OSError, subprocess.SubprocessError):
                            pass
                        raise
                    proc = subprocess.CompletedProcess(cmd, proc_handle.returncode, out, err)
                finally:
                    for _attempt in range(3):
                        shutil.rmtree(isolated_home, ignore_errors=True)
                        if not os.path.exists(isolated_home):
                            break
                        time.sleep(0.05)
            else:
                proc = subprocess.run(cmd, **options)
            match = re.search(r"\b\d+(?:\.\d+){1,3}(?:-[A-Za-z0-9.]+)?\b", proc.stdout or "")
            if proc.returncode == 0 and match:
                report["version"] = match[0]
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return report


def _rules_core(raw: bytes) -> str:
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    with contextlib.suppress(ValueError):
        span = _find_managed_rules_fence_span(text)
        if span is not None:
            text = text[span[0] : span[1]]
    lines = [
        ln for ln in text.splitlines()
        if ln.strip() not in (_MANAGED_RULES_START_MARKER, _MANAGED_RULES_END_MARKER)
    ]
    cleaned = "\n".join(lines)
    return re.split(r"^##[ \t]+工具与[^\n]*", cleaned, maxsplit=1, flags=re.MULTILINE)[0].rstrip()


def _rules_equal(actual_raw: bytes, expected_raw: bytes, *, client: str = "") -> bool:
    actual_text = actual_raw.decode("utf-8-sig").replace("\r\n", "\n")
    expected_text = expected_raw.decode("utf-8-sig").replace("\r\n", "\n")
    if client:
        expected_text = render_rules_for_client(expected_text, client)
    try:
        span = _find_managed_rules_fence_span(actual_text)
    except ValueError:
        return False
    if span is not None:
        start_idx, end_idx = span
        return actual_text[start_idx:end_idx].rstrip() == expected_text.rstrip()
    info = _inspect_rules_sections(actual_text)
    if info.tail_start is not None:
        return (
            actual_text[:info.tail_start].rstrip() == expected_text.rstrip()
            and _LOCAL_ENV_COLLISIONS.search(actual_text[info.tail_start:]) is None
        )
    return actual_text.rstrip() == expected_text.rstrip()


_SCIENTIFIC_ABI_PACKAGES = (
    "jax", "jaxlib", "jaxopt", "scipy", "matplotlib", "torch", "cupy", "mpi4py",
    "petsc4py", "h5py", "numba", "vtk", "gmsh", "fenics-dolfinx",
)


def _audit_host_toolchain(*, is_sandbox_run: bool, detection: Dict[str, Any]) -> Dict[str, Any]:
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    py_minor = f"{sys.version_info.major}.{sys.version_info.minor}"
    info: Dict[str, Any] = {
        "python_minor": py_minor,
        "python_isolated_env": in_venv,
        "uv_detected": bool(shutil.which("uv")),
        "git_version": None,
        "compiled_scientific_packages": [],
        "coupling_warnings": [],
    }
    if is_sandbox_run:
        return info
    git_bin = shutil.which("git")
    if git_bin:
        try:
            proc = subprocess.run(
                [git_bin, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=2,
            )
            match = re.search(r"\b\d+(?:\.\d+){1,3}(?:\.[A-Za-z0-9_-]+)*\b", proc.stdout or "")
            if proc.returncode == 0 and match:
                info["git_version"] = match[0]
        except (OSError, subprocess.SubprocessError):
            pass
    found_pkgs: List[str] = []
    wanted = {name.lower(): name for name in _SCIENTIFIC_ABI_PACKAGES}
    try:
        seen: Set[str] = set()
        for dist in importlib.metadata.distributions():
            raw_name = (dist.metadata.get("Name") or "").strip().lower()
            if raw_name in wanted and raw_name not in seen:
                seen.add(raw_name)
                ver = (dist.version or "").strip()
                found_pkgs.append(f"{wanted[raw_name]}=={ver}" if ver else wanted[raw_name])
    except OSError:
        pass
    found_pkgs.sort()
    info["compiled_scientific_packages"] = found_pkgs
    if not in_venv and found_pkgs:
        pkg_preview = ", ".join(found_pkgs[:6]) + (" ..." if len(found_pkgs) > 6 else "")
        info["coupling_warnings"].append(
            f"全局 Python {py_minor} 环境已安装编译型科学计算包 ({pkg_preview}) 且被宿主全局钩子引用："
            f"同次版本补丁升级 ({py_minor}.x) 保持 ABI 兼容（升级前须先退出占用 python 的进程）；"
            f"严禁原地跨次版本覆盖至 Python {sys.version_info.major}.{sys.version_info.minor + 1}，"
            f"请用 uv / venv 隔离新版本以免破坏编译扩展与全局钩子。"
        )
    wsl_probe = detection.get("wsl_probe") if isinstance(detection.get("wsl_probe"), dict) else {}
    if os.name == "nt" and (wsl_probe.get("installed_distros") or wsl_probe.get("distros")):
        info["coupling_warnings"].append(
            "WSL2 内核更新 (wsl --update) 会重启正在运行的发行版实例，执行前须确认无后台 MPI / 求解器算例运行；"
            "严禁自动执行跨 LTS 发行版大版本升级 (do-release-upgrade)，以免破坏 gcc/gfortran/MPI/glibc 二进制兼容性。"
        )
    return info


def _audit_redact(value: Any, roots: List[Tuple[Path, str]], secrets: Set[str]) -> Any:
    if isinstance(value, dict):
        return {_audit_redact(key, roots, secrets): _audit_redact(item, roots, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [_audit_redact(item, roots, secrets) for item in value]
    if not isinstance(value, str):
        return value
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            value = value.replace(secret, "<redacted>")
    for path, label in sorted(roots, key=lambda item: len(str(item[0])), reverse=True):
        for variant in {str(path), path.as_posix()}:
            value = re.sub(re.escape(variant), lambda match: label, value, flags=re.IGNORECASE if os.name == "nt" else 0)
    # URL 仅保留服务端点；查询串、片段与 userinfo 均不进入报告。
    def endpoint(match: re.Match) -> str:
        raw_u = match[0]
        trail_chars: List[str] = []
        while raw_u:
            ch = raw_u[-1]
            if ch in ".,;:!?}":
                trail_chars.append(ch)
                raw_u = raw_u[:-1]
            elif ch == ")" and raw_u.count(")") > raw_u.count("("):
                trail_chars.append(ch)
                raw_u = raw_u[:-1]
            elif ch == "]" and raw_u.count("]") > raw_u.count("["):
                trail_chars.append(ch)
                raw_u = raw_u[:-1]
            else:
                break
        trail = "".join(reversed(trail_chars))
        if not raw_u:
            return match[0]
        try:
            parsed = urlsplit(raw_u)
            host = parsed.hostname or ""
            if not host:
                return "<redacted-url>" + trail
            if ":" in host:
                host = "[" + host + "]"
            return f"{parsed.scheme}://{host}" + (f":{parsed.port}" if parsed.port else "") + parsed.path + trail
        except ValueError:
            return "<redacted-url>" + trail

    value = re.sub(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----|[^\r\n]*)",
        "<redacted-private-key>",
        value,
    )
    value = re.sub(r"(?:https?|wss?|socks5h?|socks4a?)://[^\s\"'\x60<>]+", endpoint, value, flags=re.IGNORECASE)
    value = re.sub(r"(?i)(\b[a-z][a-z0-9+.-]*://)([^/\s\"'\x60<>@]+@)", r"\1<redacted>@", value)
    octet = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    value = re.sub(
        rf"(?<![0-9A-Za-z_.-])(?:10\.{octet}\.{octet}\.{octet}|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.{octet}\.{octet}|172\.(?:1[6-9]|2\d|3[01])\.{octet}\.{octet}|192\.168\.{octet}\.{octet}|169\.254\.{octet}\.{octet})(?![0-9A-Za-z_.-])",
        "<private-ip>",
        value,
    )
    value = re.sub(
        r"(?i)(?<![0-9A-Fa-f:])(?:fe[89ab][0-9a-f]|f[cd][0-9a-f]{2}):[0-9a-f:]+(?![0-9A-Fa-f:])",
        "<private-ip>",
        value,
    )
    value = re.sub(
        r"(?i)(?:[A-Z]:[/\\]Users[/\\]|/mnt/[a-z]/Users[/]|(?:\\\\|//)wsl(?:\.localhost|\$)[/\\][^/\\\s\"'\x60|()（）\[\]{},;:]+[/\\]home[/\\]|/(?:home|Users)/)[^/\\\s\"'\x60|()（）\[\]{},;:]+",
        "<home>",
        value,
    )
    value = re.sub(
        r"(?i)\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{20,}|ya29\.[A-Za-z0-9._-]{20,}|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9._-]{8,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|hf_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9_-]{16,}|xox[baprs]-[A-Za-z0-9-]{10,}|(?:Bearer|Basic|Token|ApiKey)\s+[A-Za-z0-9._~+/=-]{6,})",
        "<redacted>",
        value,
    )
    return value


def _normalize_agy_configured_model(
    raw_configured: Any,
    ag_models: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[str, str, Optional[int]]:
    raw = str(raw_configured or "").strip()
    if not raw:
        return "", "", None
    raw_low = raw.lower()
    matched_slug = ""
    explicit_win: Optional[int] = None
    for item in ag_models or ():
        if not isinstance(item, dict):
            continue
        slug = str(item.get("slug") or "").strip()
        disp = str(item.get("display_name") or "").strip()
        if (slug and slug.lower() == raw_low) or (disp and disp.lower() == raw_low):
            matched_slug = slug
            explicit_win = _model_window(item)
            break
    source = matched_slug or raw
    effort = ""
    paren_match = re.match(r"^(.*?)\s*\(\s*(minimal|low|medium|high|xhigh|max)\s*\)\s*$", source, re.IGNORECASE)
    if paren_match:
        source = paren_match.group(1).strip()
        effort = paren_match.group(2).lower()
    normalized = re.sub(r"[\s_]+", "-", source.strip().lower()).strip("-")
    tier_match = AGY_SINGLE_EFFORT_RE.match(normalized)
    if tier_match:
        normalized = tier_match.group(1)
        if not effort:
            effort = tier_match.group(2).lower()
    if not effort and matched_slug:
        raw_paren = re.match(r"^(.*?)\s*\(\s*(minimal|low|medium|high|xhigh|max)\s*\)\s*$", raw, re.IGNORECASE)
        if raw_paren:
            effort = raw_paren.group(2).lower()
    return normalized, effort, explicit_win


def _agy_catalog_matches_model(slug: str, target_model: str) -> bool:
    slug_low = slug.strip().lower()
    target_low = target_model.strip().lower()
    if not slug_low or not target_low:
        return False
    if slug_low == target_low:
        return True
    tier_match = AGY_SINGLE_EFFORT_RE.match(slug_low)
    return bool(tier_match and tier_match.group(1) == target_low)


def _build_adaptive_meta_summary(
    fleet_profile: Dict[str, Any],
    ag: Dict[str, Any],
    cx: Dict[str, Any],
    cl: Dict[str, Any],
    repo_root: Optional[Path] = None,
    ag_models: Optional[List[Dict[str, Any]]] = None,
    dsh: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    adaptive_policy = _load_adaptive_policy_readonly(repo_root)
    if adaptive_policy is None:
        return {}
    ag_model_val, ag_effort_val, ag_win_val = _normalize_agy_configured_model(
        ag.get("configured_model"), ag_models,
    )
    cx_model_val = str(cx.get("model") or "").strip()
    cx_raw_win = cx.get("model_context_window")
    cx_win_val = cx_raw_win if isinstance(cx_raw_win, int) and not isinstance(cx_raw_win, bool) and cx_raw_win > 0 else None
    cx_effort_val = "" if (not cx_model_val and cx_win_val is None) else str(cx.get("model_reasoning_effort") or "").strip()
    cl_mapping = cl.get("model_mapping") or {}
    raw_cl_win = str(cl_mapping.get("CLAUDE_CODE_MAX_CONTEXT_TOKENS") or "").strip()
    cl_window = int(raw_cl_win) if raw_cl_win.isdigit() and int(raw_cl_win) > 0 else None
    cl_model_val = str(cl_mapping.get("ANTHROPIC_MODEL") or "").strip()
    cl_effort_val = "" if (not cl_model_val and cl_window is None) else str(cl.get("effortLevel") or "").strip()
    dsh_np = (fleet_profile.get("native_agent_profiles") or {}).get("dsh")
    dsh_np = dsh_np if isinstance(dsh_np, dict) else {}
    dsh_model_val = str((dsh or {}).get("model") or dsh_np.get("headless_default_model") or dsh_np.get("main_model") or "").strip()
    dsh_effort_val = str(dsh_np.get("main_tier") or "").strip() if dsh_model_val else ""
    dsh_raw_win = dsh_np.get("context_window")
    dsh_win_val = dsh_raw_win if isinstance(dsh_raw_win, int) and not isinstance(dsh_raw_win, bool) and dsh_raw_win > 0 else None
    out: Dict[str, Any] = {}
    for cname, model_val, effort_val, win_val in (
        ("antigravity", ag_model_val, ag_effort_val, ag_win_val),
        ("codex", cx_model_val, cx_effort_val, cx_win_val),
        ("claude", cl_model_val, cl_effort_val, cl_window),
        ("dsh", dsh_model_val, dsh_effort_val, dsh_win_val),
    ):
        if not model_val and win_val is None:
            effort_val = ""
        cr = adaptive_policy.resolve_adaptive_compaction_policy(
            fleet_profile, client=cname, model_name=model_val, effort=effort_val, explicit_window=win_val,
        )
        hg = adaptive_policy.resolve_adaptive_handoff_policy(
            fleet_profile, client=cname, model_name=model_val, effort=effort_val, explicit_window=win_val,
        )
        out[cname] = {
            "active_model": model_val or None,
            "effective_context_window": hg.get("effective_context_window"),
            "adaptive_inline_total_chars": cr.get("inline_total_chars"),
            "adaptive_handoff_mode": hg.get("default_mode"),
            "adaptive_compact_limit": hg.get("default_compact_limit"),
        }
    return out


def _audit_codex_hook_trust(
    codex_root: Path,
    codex_hooks_path: Path,
    codex_doc: Dict[str, Any],
    config: Dict[str, Any],
    *,
    codex_version: Any,
    is_sandbox_run: bool,
    hooks_aligned: bool = True,
) -> Dict[str, Any]:
    """只读核对 Codex config.toml 的 [hooks.state.*] 受管槽位覆盖情况（不复算 Codex 内部哈希）。"""
    def _norm_state_path(raw: str) -> str:
        cleaned = raw[4:] if raw.startswith("\\\\?\\") else raw
        if os.name == "nt":
            cleaned = cleaned.replace("/", "\\")
            return os.path.normcase(os.path.normpath(cleaned))
        return os.path.normpath(cleaned)

    managed_slots: List[Tuple[str, int, int]] = []
    seen_slots: Set[Tuple[str, int, int]] = set()
    hooks_map = codex_doc.get("hooks") if isinstance(codex_doc, dict) else None
    if codex_hooks_path.is_file() and isinstance(hooks_map, dict):
        for event, groups in hooks_map.items():
            if not isinstance(event, str) or not isinstance(groups, list):
                continue
            event_snake = re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()
            for g_idx, group in enumerate(groups):
                if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                    continue
                for h_idx, handler in enumerate(group["hooks"]):
                    if not isinstance(handler, dict):
                        continue
                    try:
                        tokens = _codex_hook_tokens(handler)
                    except (ValueError, TypeError):
                        continue
                    for tok in tokens[1:]:
                        sname = Path(tok).name
                        if sname in CODEX_HOOK_ENTRIES and _same_nonlink_path(
                            Path(tok).expanduser(), codex_root / "hooks" / sname
                        ):
                            slot = (event_snake, g_idx, h_idx)
                            if slot not in seen_slots:
                                seen_slots.add(slot)
                                managed_slots.append(slot)
                            break

    hooks_cfg = config.get("hooks") if isinstance(config, dict) else None
    hooks_state = hooks_cfg.get("state") if isinstance(hooks_cfg, dict) else None
    state_table_present = isinstance(hooks_state, dict) and bool(hooks_state)
    expected_paths = {_norm_state_path(str(codex_hooks_path))}
    try:
        expected_paths.add(_norm_state_path(str(codex_hooks_path.resolve())))
    except OSError:
        pass
    trusted_slots: Set[Tuple[str, int, int]] = set()
    if isinstance(hooks_state, dict):
        for raw_key, entry in hooks_state.items():
            if not isinstance(raw_key, str) or not isinstance(entry, dict):
                continue
            trusted_hash = entry.get("trusted_hash")
            if not isinstance(trusted_hash, str) or not trusted_hash.strip():
                continue
            parts = raw_key.rsplit(":", 3)
            if len(parts) != 4:
                continue
            raw_path, ev_name, g_str, h_str = parts
            if not (g_str.isdigit() and h_str.isdigit()):
                continue
            if _norm_state_path(raw_path) in expected_paths:
                trusted_slots.add((ev_name.lower(), int(g_str), int(h_str)))

    all_defined_slots: Set[Tuple[str, int, int]] = set()
    hooks_inventory_valid = (not os.path.lexists(codex_hooks_path)) or isinstance(hooks_map, dict)
    if codex_hooks_path.is_file() and isinstance(hooks_map, dict):
        for event, groups in hooks_map.items():
            if not isinstance(event, str) or not isinstance(groups, list):
                continue
            event_snake = re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()
            for g_idx, group in enumerate(groups):
                if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                    for h_idx in range(len(group["hooks"])):
                        all_defined_slots.add((event_snake, g_idx, h_idx))
    orphan_entries = sorted(
        f"<codex>/hooks.json:{ev}:{g_idx}:{h_idx}"
        for ev, g_idx, h_idx in trusted_slots
        if hooks_inventory_valid and (ev, g_idx, h_idx) not in all_defined_slots
    )
    missing_entries = [
        f"<codex>/hooks.json:{ev}:{g_idx}:{h_idx}"
        for ev, g_idx, h_idx in managed_slots
        if (ev, g_idx, h_idx) not in trusted_slots
    ]
    managed_count = len(managed_slots)
    trusted_count = managed_count - len(missing_entries)
    ver_tuple = tuple(int(part) for part in re.findall(r"\d+", str(codex_version or "")))
    trust_gate_active = state_table_present or (not is_sandbox_run and ver_tuple >= (0, 171, 0))
    if managed_count == 0 or not codex_hooks_path.is_file():
        status = "not_applicable"
    elif not missing_entries and hooks_aligned:
        status = "slots_recorded"
    elif trust_gate_active:
        status = "untrusted_or_partial"
    else:
        status = "unrecorded"
    return {
        "status": status,
        "hash_verified": False,
        "managed_count": managed_count,
        "trusted_count": trusted_count,
        "missing_entries": missing_entries,
        "orphan_entries": orphan_entries,
        "state_table_present": state_table_present,
    }


@dataclass
class _AuditContext:
    """升级体检共享只读上下文（统一错误收集、脱敏密钥收集、漂移核对与镜像陈旧扫描）。"""

    repo_root: Path
    template: Path
    home: Path
    detection: Dict[str, Any]
    fleet_profile: Dict[str, Any]
    is_sandbox_run: bool
    errors: Dict[str, str] = field(default_factory=dict)
    secrets: Set[str] = field(default_factory=set)

    def collect_secrets(self, doc: Any) -> None:
        if isinstance(doc, dict):
            for key, value in doc.items():
                if re.search(
                    r"(?i)(?:auth|api.?key|secret|password|passwd|passphrase|credential|bearer|(?:set[_-]?)?cookie|(?:^|[_-])token(?:$|[_-])|[a-z0-9]Token$|^token[A-Z])",
                    key,
                ):
                    is_pwd = bool(re.search(r"(?i)pass(?:w(?:or)?d|phrase)", key))
                    if (
                        isinstance(value, str)
                        and len(value.strip()) >= 6
                        and (not value.strip().isdigit() or is_pwd)
                        and value.strip().lower() not in {"via-router", "present", "missing", "placeholder", "n/a", "true", "false", "none", "null"}
                    ):
                        self.secrets.add(value)
                self.collect_secrets(value)
        elif isinstance(doc, list):
            for item in doc:
                self.collect_secrets(item)

    def read_json(self, path: Path, *, allow_hardlinks: bool = False) -> Dict[str, Any]:
        try:
            result = _read_json_object(path, _read_optional_bytes(path, allow_hardlinks=allow_hardlinks))
            self.collect_secrets(result)
            return result
        except (OSError, ValueError, RuntimeError) as exc:
            self.errors[str(path)] = type(exc).__name__
            return {}

    def read_raw(self, path: Path) -> Optional[bytes]:
        try:
            return _read_optional_bytes(path)
        except (OSError, ValueError, RuntimeError) as exc:
            self.errors[str(path)] = type(exc).__name__
            return None

    def check_drift(
        self, root: Path, sources: List[Tuple[Path, str]], *, core_rules: bool = False, client: str = "",
    ) -> List[str]:
        result: List[str] = []
        for source, relative in sources:
            actual = self.read_raw(root / relative)
            expected = source.read_bytes()
            try:
                if actual is None:
                    equal = False
                elif client == "antigravity" and relative == "rules/AGENTS.md":
                    rendered = render_rules_for_client(expected.decode("utf-8-sig"), "antigravity").encode("utf-8")
                    equal = actual == rendered
                elif core_rules and relative.endswith(".md") and "/" not in relative:
                    equal = _rules_equal(actual, expected, client=client)
                else:
                    equal = actual == expected
            except UnicodeError:
                equal = False
            if not equal:
                result.append(relative)
        return result

    def extend_stale_mirror_drift(
        self, drift_list: List[str], tpl_dir: Path, dst_dir: Path, rel_root: Path,
    ) -> None:
        try:
            for stale in _stale_mirror_files(tpl_dir, dst_dir):
                rel_posix = stale.relative_to(rel_root).as_posix()
                if rel_posix not in drift_list:
                    drift_list.append(rel_posix)
        except OSError as exc:
            self.errors[str(dst_dir)] = type(exc).__name__

    def extend_skill_drift(self, drift_list: List[str], client_root: Path, managed_skill_names: List[str]) -> None:
        for sname in managed_skill_names:
            self.extend_stale_mirror_drift(
                drift_list, self.template / "skills" / sname, client_root / "skills" / sname, client_root,
            )
        for retired_sk in sorted(UPSTREAM_ONLY_SKILLS):
            retired_dir = client_root / "skills" / retired_sk
            if retired_dir.is_dir() and not _is_link_or_junction(retired_dir):
                drift_list.append(f"skills/{retired_sk}")


def _audit_codex_shared_skills(ctx: _AuditContext, managed_skill_names: List[str]) -> List[str]:
    """只读核对共享发现目录中已注册的同名技能，报告相对 ~/.agents 的路径。"""
    shared_root = ctx.home / ".agents"
    drift: List[str] = []
    for name in sorted(set(managed_skill_names) | UPSTREAM_ONLY_SKILLS):
        destination = shared_root / "skills" / name
        try:
            manifest = _validate_path(destination / "SKILL.md", directory=False)
            if not manifest.is_file():
                continue
            if name in UPSTREAM_ONLY_SKILLS:
                drift.append(f"skills/{name}")
                continue
            _validate_tree_links(destination)
        except (OSError, ValueError, RuntimeError) as exc:
            ctx.errors[str(destination)] = type(exc).__name__
            continue
        drift.extend(ctx.check_drift(shared_root, _managed_skill_manifest(ctx.template, [name])))
        ctx.extend_stale_mirror_drift(drift, ctx.template / "skills" / name, destination, shared_root)
    return drift


def _audit_antigravity_client(
    ctx: _AuditContext, target_plugin_dir: Path, repo_version: Any,
) -> Tuple[Dict[str, Any], Path, List[Dict[str, Any]]]:
    """评估 Antigravity 插件版本、资产漂移、hooks.json 校验与本地模型目录。"""
    cat_rules = ctx.fleet_profile.get("client_catalog_rules", {}) if isinstance(ctx.fleet_profile.get("client_catalog_rules"), dict) else {}
    agy_rules = cat_rules.get("agy", {}) if isinstance(cat_rules.get("agy"), dict) else {}
    retiring_patterns = [
        str(pat) for pat in ((ctx.fleet_profile.get("excluded_or_retiring") or {}).get("agy_retiring_patterns") or ()) if pat
    ]
    retiring_re = re.compile("|".join(f"(?:{pat})" for pat in retiring_patterns), re.I) if retiring_patterns else None

    ag = _audit_cli(ctx.detection.get("antigravity", {}))
    ag.update(
        plugin_exists=target_plugin_dir.is_dir(),
        installed_version=ctx.read_json(target_plugin_dir / "plugin.json").get("version"),
    )
    version_tuple = lambda value: tuple(int(part) for part in re.findall(r"\d+", str(value or "")))
    ag["upgrade_recommended"] = version_tuple(ag["installed_version"]) < version_tuple(repo_version)
    ag_sources = _client_asset_sources("antigravity", ctx.repo_root)
    ag["drift_files"] = ctx.check_drift(target_plugin_dir, ag_sources, client="antigravity")
    ctx.extend_stale_mirror_drift(ag["drift_files"], ctx.template, target_plugin_dir, target_plugin_dir)

    installed_ag_hooks = ctx.read_json(target_plugin_dir / "hooks.json")
    try:
        lifecycle = installed_ag_hooks["user-guard-lifecycle"]
        first = next(iter(lifecycle.values()))[0]
        prefix, sep, _ = first.get("hooks", [first])[0]["command"].partition(" ./hooks/")
        if (
            not sep
            or not _is_valid_hook_python_prefix(prefix)
            or installed_ag_hooks != json.loads(_agy_hooks_bytes((ctx.template / "hooks.json").read_bytes(), prefix))
        ):
            ag["drift_files"].append("hooks.json")
    except (KeyError, IndexError, TypeError, ValueError, StopIteration, AttributeError):
        ag["drift_files"].append("hooks.json")

    if target_plugin_dir.parent.name == "plugins" and target_plugin_dir.parent.parent.name == "config":
        gemini_root = target_plugin_dir.parent.parent.parent
    elif target_plugin_dir.parent.name == "plugins":
        gemini_root = target_plugin_dir.parent.parent
    else:
        gemini_root = target_plugin_dir.parent

    ag_settings = ctx.read_json(gemini_root / "antigravity-cli/settings.json", allow_hardlinks=True)
    ag_desktop = ctx.read_json(gemini_root / "config/config.json", allow_hardlinks=True).get("userSettings", {})
    desktop_model = ag_desktop.get("model") if isinstance(ag_desktop, dict) else None
    ag["configured_model"] = (
        ag_settings.get("model")
        or desktop_model
        or ctx.read_json(gemini_root / "antigravity/settings.json", allow_hardlinks=True).get("model")
    )
    ag_models = ctx.read_json(gemini_root / "antigravity-cli/cache/cae_models_cache.json", allow_hardlinks=True).get("models", [])
    if not ag_models:
        ag_models = ctx.read_json(gemini_root / "antigravity/cache/cae_models_cache.json", allow_hardlinks=True).get("models", [])
    if not isinstance(ag_models, list):
        ag_models = []
    ag_models = [item for item in ag_models if isinstance(item, dict) and isinstance(item.get("slug"), str)]

    ag["model_catalog"] = [
        {
            "slug": item["slug"],
            "generation": list(_model_generation(item["slug"])),
            "declared_max_context_window": _model_window(item),
            "supported_efforts": _model_efforts(item),
        }
        for item in ag_models
    ]
    agy_priorities = [str(tok).lower() for tok in (agy_rules.get("family_priority") or ("pro",))]
    eligible_agy, agy_light_tokens = _filter_agy_catalog_models(ag_models, agy_rules)
    non_light_agy = [item for item in eligible_agy if not (_agy_slug_tokens(item["slug"]) & agy_light_tokens)] or eligible_agy
    primary_agy_models: List[Dict[str, Any]] = []
    for fam_tok in agy_priorities:
        matched = [item for item in non_light_agy if fam_tok in _agy_slug_tokens(item["slug"])]
        if matched:
            primary_agy_models = matched
            break
    latest_primary_gen = max((_model_generation(item["slug"]) for item in primary_agy_models), default=())
    primary_agy_models = [item for item in primary_agy_models if _model_generation(item["slug"]) == latest_primary_gen]
    ag["recommended_primary_variants"] = [item["slug"] for item in primary_agy_models]
    ag["primary_supported_efforts"] = sorted(
        {item["slug"].rsplit("-", 1)[-1] for item in primary_agy_models if item["slug"].rsplit("-", 1)[-1] in EFFORT_ORDER},
        key=EFFORT_ORDER.index,
    )
    ag["recommended_carbon_variants"] = ag["recommended_primary_variants"]
    ag["carbon_supported_efforts"] = ag["primary_supported_efforts"]
    ag["retiring_models"] = [item["slug"] for item in ag_models if retiring_re and retiring_re.search(item["slug"])]
    ag["configured_model_retiring"] = bool(
        isinstance(ag["configured_model"], str)
        and retiring_re is not None
        and retiring_re.search(ag["configured_model"])
    )
    if ag["configured_model_retiring"] and ag["configured_model"] not in ag["retiring_models"]:
        ag["retiring_models"].append(ag["configured_model"])
    ag["catalog_source"] = "local_cache"
    return ag, gemini_root, ag_models


def _audit_codex_package_isolation(raw_cx_bin: Any, home: Path) -> Optional[str]:
    if not isinstance(raw_cx_bin, str) or not raw_cx_bin.strip():
        return None
    try:
        cx_bin_path = Path(raw_cx_bin).expanduser().resolve()
        pkg_root = cx_bin_path.parent.parent
        if not (pkg_root / "codex-package.json").is_file():
            return None
        shared_local = (home / ".local").resolve()
        if pkg_root == shared_local:
            return (
                "Codex 完整包直接混放于共享 ~/.local 根目录，同目录其他工具符号链接会触发 "
                "package link escapes its root；建议迁移至独立目录 ~/.local/share/codex-package/。"
            )
        bin_dir = pkg_root / "bin"
        if bin_dir.is_dir():
            for entry in bin_dir.iterdir():
                if entry.is_symlink():
                    try:
                        if not entry.resolve().is_relative_to(pkg_root):
                            return (
                                f"Codex 完整包 bin 目录存在指向包根外部的符号链接（{entry.name}），"
                                "可能触发 package link escapes its root。"
                            )
                    except OSError:
                        pass
    except OSError:
        pass
    return None


def _audit_codex_client(
    ctx: _AuditContext, codex_root: Path, managed_skill_names: List[str],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """评估 Codex 配置、模型目录对齐、资产漂移、hooks.json 对齐与 [hooks.state] 信任覆盖。"""
    cat_rules = ctx.fleet_profile.get("client_catalog_rules", {}) if isinstance(ctx.fleet_profile.get("client_catalog_rules"), dict) else {}
    cx_rules = cat_rules.get("codex", {}) if isinstance(cat_rules.get("codex"), dict) else {}

    cx = _audit_cli(ctx.detection.get("codex", {}))
    config_path = codex_root / "config.toml"
    try:
        config = _parse_toml(_decode_utf8(config_path, ctx.read_raw(config_path) or b""), config_path)
        ctx.collect_secrets(config)
    except ValueError as exc:
        ctx.errors[str(config_path)] = type(exc).__name__
        config = {}
    cx.update({key: config.get(key) for key in ("model", "model_reasoning_effort", "model_context_window")})
    desktop_cfg = config.get("desktop") if isinstance(config.get("desktop"), dict) else {}
    import_types = desktop_cfg.get("external-agent-import-sync-item-types") if isinstance(desktop_cfg.get("external-agent-import-sync-item-types"), dict) else {}
    hooks_import_val = import_types.get("HOOKS")
    cx["desktop_import_sync_warning"] = (
        "Codex Desktop 开启了外部代理钩子导入（external-agent-import-sync-enabled=true 且 HOOKS 非 false/original），可能混入其他客户端钩子"
        if desktop_cfg.get("external-agent-import-sync-enabled") is True and hooks_import_val not in (False, "false", "original", None)
        else None
    )
    cx_models = ctx.read_json(codex_root / "models_cache.json", allow_hardlinks=True).get("models", [])
    cx_models = [item for item in cx_models if isinstance(item, dict) and isinstance(item.get("slug"), str)] if isinstance(cx_models, list) else []

    workhorse_fams = [str(fam).lower() for fam in (cx_rules.get("workhorse_families") or ())]
    deep_fams = [str(fam).lower() for fam in (cx_rules.get("deep_tags") or ())]
    tracked_fams = list(dict.fromkeys([*workhorse_fams, *deep_fams]))
    by_fam = {fam: _latest_codex_model(cx_models, fam) for fam in tracked_fams}
    workhorse_latest = next((by_fam[fam] for fam in workhorse_fams if by_fam.get(fam) is not None), None)
    deep_latest = next((by_fam[fam] for fam in deep_fams if by_fam.get(fam) is not None), None)
    selected = workhorse_latest or deep_latest
    current = next((item for item in cx_models if item["slug"] == cx["model"]), None)
    fam_pattern = "|".join(re.escape(fam) for fam in tracked_fams) if tracked_fams else ""
    fam_match = re.fullmatch(rf"gpt-\d+(?:\.\d+)*-({fam_pattern})", str(cx["model"]), re.I) if fam_pattern else None
    family_latest = by_fam.get(fam_match.group(1).lower()) if fam_match else workhorse_latest
    latest = family_latest if (fam_match and cx_models) else (family_latest or selected)

    cx["latest_workhorse_slug"] = (workhorse_latest or {}).get("slug")
    cx["latest_deep_slug"] = (deep_latest or {}).get("slug")
    cx["latest_sol_slug"], cx["latest_astra_slug"] = cx["latest_workhorse_slug"], cx["latest_deep_slug"]
    cx["declared_max_context_window"] = _model_window(latest or {})
    cx["supported_efforts"] = _model_efforts(latest or {})
    reasons: List[str] = []
    codex_interop_only = bool(
        not cx.get("native_installed")
        and (ctx.detection.get("codex", {}).get("interop_available") or cx.get("interop_status") == "executable_detected")
        and not cx_models
        and cx.get("model") is None
    )
    if latest is None:
        if not codex_interop_only:
            reasons.append("本地模型目录缺少评估清单中的主力模型系列，需刷新客户端目录后复查")
    else:
        if current is None or current["slug"] != latest["slug"]:
            reasons.append("当前默认模型与本地目录的最新同系列模型不一致")
        if cx["declared_max_context_window"] is not None and cx["model_context_window"] != cx["declared_max_context_window"]:
            reasons.append("声明上下文窗口未对齐")
        best_effort = max(cx["supported_efforts"], key=EFFORT_ORDER.index, default=None)
        all_supported_efforts = _model_all_supported_efforts(latest or {})
        allowed_top_efforts = {best_effort} if best_effort is not None else set()
        if "ultra" in all_supported_efforts:
            allowed_top_efforts.add("ultra")
        if not allowed_top_efforts or cx["model_reasoning_effort"] not in allowed_top_efforts:
            reasons.append("思考强度未对齐目录中的最高单模型挡位")
    cx.update(
        model_aligned=not reasons,
        upgrade_recommended=bool(reasons),
        alignment_reasons=reasons,
        catalog_source="interop_delegated" if codex_interop_only else "local_cache",
    )

    codex_hooks_path = codex_root / "hooks.json"
    codex_doc = ctx.read_json(codex_hooks_path)
    cx["drift_files"] = ctx.check_drift(
        codex_root, _client_asset_sources("codex", ctx.repo_root), core_rules=True, client="codex",
    )
    ctx.extend_skill_drift(cx["drift_files"], codex_root, managed_skill_names)
    try:
        cx_plan = _plan_codex_hooks(
            codex_hooks_path, ctx.repo_root / "template/codex/hooks.json", "python3 -X utf8 -I -B",
            verify_interpreters=False, repo_root=ctx.repo_root,
        )
        expected_cx_doc = json.loads(cx_plan.change.content.decode("utf-8-sig")) if cx_plan.change else codex_doc

        def _hook_exe_exists_if_abs(exe_tok: str) -> bool:
            if os.name == "nt":
                return not PureWindowsPath(exe_tok).is_absolute() or Path(exe_tok).is_file()
            return not Path(exe_tok).is_absolute() or (_is_posix_native_cli_path(exe_tok) and Path(exe_tok).is_file())

        def codex_hook_layout(doc: Dict[str, Any], *, check_exe: bool = False) -> List[Any]:
            result = []
            for event, groups in doc.get("hooks", {}).items():
                for group in groups:
                    for handler in group["hooks"]:
                        tokens = _codex_hook_tokens(handler)
                        for idx, tok in enumerate(tokens[1:], start=1):
                            sname = Path(tok).name
                            if sname in CODEX_HOOK_ENTRIES and _same_nonlink_path(
                                Path(tok).expanduser(), codex_root / "hooks" / sname
                            ):
                                prefix_end = 2 if tokens[1:2] in PY_LAUNCHER_ARGS else 1
                                exe_ok = (not check_exe) or (
                                    _is_valid_python_exe_name(PureWindowsPath(tokens[0]).name)
                                    and _hook_exe_exists_if_abs(tokens[0])
                                )
                                result.append((event, group.get("matcher"), sname, tokens[prefix_end:idx], tokens[idx + 1:], exe_ok))
                                break
            return sorted(result, key=repr)

        cx["hooks_aligned"] = codex_hooks_path.is_file() and (
            codex_hook_layout(codex_doc, check_exe=True) == codex_hook_layout(expected_cx_doc, check_exe=False)
        )
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        cx["hooks_aligned"] = False
    if not cx["hooks_aligned"]:
        cx["drift_files"].append("hooks.json")
    if _read_handoff_policy_file(codex_root / "hooks/state/handoff") is None:
        cx["drift_files"].append("hooks/state/handoff/policy.json")
    cx["hooks_trust"] = _audit_codex_hook_trust(
        codex_root, codex_hooks_path, codex_doc, config,
        codex_version=cx.get("version"), is_sandbox_run=ctx.is_sandbox_run,
        hooks_aligned=cx["hooks_aligned"],
    )
    cx["orphan_hook_state_slots"] = list(cx["hooks_trust"].get("orphan_entries") or ())
    cx["package_isolation_warning"] = _audit_codex_package_isolation(cx.get("native_binary"), ctx.home)
    return cx, cx_models, latest


def _audit_claude_client(
    ctx: _AuditContext, claude_root: Path, managed_skill_names: List[str],
) -> Tuple[Dict[str, Any], Dict[str, Any], List[str]]:
    """评估 Claude Code settings.json、钩子注册对齐、资产漂移与本地路由器状态。"""
    cl = _audit_cli(ctx.detection.get("claude", {}))
    settings_path = claude_root / "settings.json"
    settings = ctx.read_json(settings_path)
    env = settings.get("env", {})
    env = env if isinstance(env, dict) else {}
    cl.update(
        effortLevel=settings.get("effortLevel"),
        locked_effort_env="CLAUDE_CODE_EFFORT_LEVEL" in env,
        model_mapping={key: env.get(key) for key in ("ANTHROPIC_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_CODE_MAX_CONTEXT_TOKENS")},
    )
    try:
        plan = _plan_claude_settings(
            settings_path, ctx.repo_root / "template/claude/hooks.json", "python3 -X utf8 -I -B",
            include_model=False, verify_interpreters=False, repo_root=ctx.repo_root,
        )
        expected_doc = json.loads(plan.change.content.decode("utf-8-sig")) if plan.change else settings

        def hook_layout(doc: Dict[str, Any], *, check_exe: bool = False) -> List[Any]:
            result = []
            for event, groups in doc.get("hooks", {}).items():
                for group in groups:
                    for handler in group["hooks"]:
                        name = _claude_managed_script(handler, claude_root)
                        if name:
                            tokens = _claude_hook_tokens(handler)
                            prefix_end = 2 if tokens[1:2] in PY_LAUNCHER_ARGS else 1
                            exe_ok = (not check_exe) or (
                                (not (os.name != "nt" and Path(tokens[0]).is_absolute()) or (_is_posix_native_cli_path(tokens[0]) and Path(tokens[0]).is_file()))
                                and (not (os.name == "nt" and PureWindowsPath(tokens[0]).is_absolute()) or Path(tokens[0]).is_file())
                            )
                            result.append((event, group.get("matcher"), name, tokens[prefix_end:], "args" in handler, exe_ok))
            return sorted(result, key=repr)

        cl["hooks_aligned"] = settings_path.is_file() and (
            hook_layout(settings, check_exe=True) == hook_layout(expected_doc, check_exe=False)
        )
    except (OSError, ValueError, TypeError, KeyError):
        cl["hooks_aligned"] = False

    cl["drift_files"] = ctx.check_drift(
        claude_root, _client_asset_sources("claude", ctx.repo_root), core_rules=True, client="claude",
    )
    cl["drift_files"].extend(
        "hooks/" + name for name in CLAUDE_RETIRED_SCRIPTS if ctx.read_raw(claude_root / "hooks" / name) is not None
    )
    ctx.extend_skill_drift(cl["drift_files"], claude_root, managed_skill_names)
    if not cl["hooks_aligned"]:
        cl["drift_files"].append("settings.json")
    if _read_handoff_policy_file(claude_root / "hooks/state/handoff") is None:
        cl["drift_files"].append("hooks/state/handoff/policy.json")

    router_sources = _cc_router_template_sources(ctx.repo_root / "template/claude/router")
    router_drift = ctx.check_drift(claude_root / "router", router_sources)
    cl["router"] = {
        "installed": (claude_root / "router/router.py").is_file(),
        "drift_files": router_drift,
        "config_exists": (claude_root / "router/router.json").is_file(),
        "static_timeout_override": None,
        "template_hashes": {relative: hashlib.sha256(source.read_bytes()).hexdigest() for source, relative in router_sources},
    }
    return cl, env, router_drift


def _audit_dsh_client(
    ctx: _AuditContext, dsh_root: Path, managed_skill_names: List[str],
) -> Dict[str, Any]:
    """评估 DeepSeek Harness 协议特征、规则与技能漂移及凭据存在状态。"""
    dsh_det = ctx.detection.get("dsh", {})
    dsh = _audit_cli(dsh_det)
    dsh["hook_protocol"] = dsh_det.get("hook_protocol", "no_lifecycle_hooks")
    dsh["sandbox_enforced"] = dsh_det.get("sandbox_enforced", "native_file_sandbox")
    dsh["hard_hooks_supported"] = bool(dsh_det.get("hard_hooks_supported", False))
    dsh["evidence_state"] = dsh_det.get("evidence_state", "unknown_not_probed")
    dsh["meta_update_trigger"] = dsh_det.get("meta_update_trigger", "awaiting_upstream_dsh_hooks")
    dsh["drift_files"] = ctx.check_drift(
        dsh_root, _client_asset_sources("dsh", ctx.repo_root), core_rules=True, client="dsh",
    )
    ctx.extend_skill_drift(dsh["drift_files"], dsh_root, managed_skill_names)
    dsh["credentials_present"] = any((dsh_root / name).is_file() for name in (".credentials.yaml", ".env"))
    return dsh


def _resolve_audit_active_clients(
    app_scope: str,
    *,
    explicit: Dict[str, bool],
    reports: Dict[str, Dict[str, Any]],
    dirs: Dict[str, Path],
    is_sandbox_run: bool,
) -> Dict[str, bool]:
    """解析本次体检激活的客户端集合，并将未激活且目录不存在的端漂移置空。"""
    if app_scope == "all":
        active = {
            "antigravity": True,
            "codex": True,
            "claude": True,
            "dsh": bool(explicit["dsh"] or (not is_sandbox_run and (reports["dsh"].get("native_installed") or dirs["dsh"].is_dir()))),
        }
    elif app_scope == "both":
        active = {"antigravity": True, "codex": True, "claude": False, "dsh": False}
    elif app_scope in {"antigravity", "codex", "claude", "dsh"}:
        active = {name: (name == app_scope) for name in ("antigravity", "codex", "claude", "dsh")}
    elif any(explicit[name] for name in ("antigravity", "codex", "claude", "dsh")):
        active = {name: explicit[name] for name in ("antigravity", "codex", "claude", "dsh")}
    else:
        active = {
            "antigravity": bool(reports["antigravity"].get("native_installed") or dirs["antigravity"].is_dir()),
            "codex": bool(reports["codex"].get("native_installed") or dirs["codex"].is_dir()),
            "claude": bool(reports["claude"].get("native_installed") or dirs["claude"].is_dir()),
            "dsh": bool(not is_sandbox_run and (reports["dsh"].get("native_installed") or dirs["dsh"].is_dir())),
        }
        if not any(active.values()):
            active = {"antigravity": True, "codex": True, "claude": True, "dsh": False}

    for name in ("antigravity", "codex", "claude", "dsh"):
        reports[name]["active"] = active[name]
        if not active[name] and not dirs[name].is_dir():
            reports[name]["drift_files"] = []
    return active


def _url_points_to_local_router(raw_url: Any, expected_port: int) -> bool:
    if not isinstance(raw_url, str) or not raw_url.strip():
        return False
    try:
        parsed = urlsplit(raw_url.strip())
    except ValueError:
        return False
    return (
        parsed.scheme.lower() in {"http", "https"}
        and (parsed.hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}
        and parsed.port == expected_port
    )


def _audit_ccswitch_and_router(
    ctx: _AuditContext,
    cl: Dict[str, Any],
    env: Dict[str, Any],
    claude_root: Path,
    ccswitch_db: Path,
    *,
    cl_active: bool,
    inspect_cc_db: bool,
) -> Tuple[Dict[str, Any], int, bool, Optional[int]]:
    """只读评估 CC-Switch 数据库卡片、旧提示词/技能开关与本地路由器端口健康度。"""
    cc = _audit_cli(ctx.detection.get("cc_switch", {}))
    tunables = ctx.fleet_profile.get("runtime_tunables") if isinstance(ctx.fleet_profile.get("runtime_tunables"), dict) else {}
    hd_tunables = tunables.get("headless_dispatch") if isinstance(tunables.get("headless_dispatch"), dict) else {}
    router_tunables = hd_tunables.get("router") if isinstance(hd_tunables.get("router"), dict) else {}
    default_port_key = "port" if os.name == "nt" else "wsl_port"
    fallback_port = 8240 if os.name == "nt" else 8241
    raw_default_port = router_tunables.get(default_port_key, fallback_port)
    port = (
        raw_default_port
        if isinstance(raw_default_port, int) and not isinstance(raw_default_port, bool) and 1 <= raw_default_port <= 65535
        else fallback_port
    )
    router_cfg_path = claude_root / "router/router.json"
    listen_host = "127.0.0.1"
    if router_cfg_path.is_file():
        custom_router_cfg = ctx.read_json(router_cfg_path)
        if isinstance(custom_router_cfg, dict):
            custom_listen = custom_router_cfg.get("listen")
            if isinstance(custom_listen, str) and custom_listen.strip():
                listen_host = custom_listen.strip()
            custom_port = custom_router_cfg.get("port")
            if isinstance(custom_port, int) and not isinstance(custom_port, bool) and 1 <= custom_port <= 65535:
                port = custom_port
            for timeout_key in ("timeout_s", "timeout_sec"):
                raw_timeout = custom_router_cfg.get(timeout_key)
                if isinstance(raw_timeout, int) and not isinstance(raw_timeout, bool) and raw_timeout > 0:
                    cl["router"]["static_timeout_override"] = raw_timeout
                    break

    settings_path = claude_root / "settings.json"
    settings_uses_router = _url_points_to_local_router(env.get("ANTHROPIC_BASE_URL"), port)
    cc_tested_max_schema: Optional[int] = None
    if inspect_cc_db:
        try:
            admin = _load_ccswitch_admin(ctx.repo_root)
            cc_tested_max_schema = getattr(admin, "TESTED_MAX_SCHEMA", None)
            probe_port = port if (cl_active and settings_uses_router) else None
            cc.update(admin.inspect_status(ccswitch_db, settings_path, router_port=probe_port, router_host=listen_host))
            current_card = cc.get("current_claude_card")
            card_uses_router = _url_points_to_local_router((current_card or {}).get("base_url"), port) if isinstance(current_card, dict) else False
            uses_local_router = card_uses_router if isinstance(current_card, dict) else settings_uses_router
            if cl_active and uses_local_router and probe_port is None:
                cc.update(admin.inspect_status(ccswitch_db, settings_path, router_port=port, router_host=listen_host))
            elif not uses_local_router:
                cc.pop("router_health", None)
        except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
            cc.update(
                db_exists=ccswitch_db.is_file(), schema_version=None,
                enabled_prompts=[], enabled_skills=[], inspection_error=type(exc).__name__,
            )
            uses_local_router = settings_uses_router
    else:
        cc.update(
            db_exists=False, schema_version=None, cards=[], current_claude_card=None,
            enabled_prompts=[], stored_prompt_count=0, enabled_skills=[], stored_skill_count=0,
            skills_dir_entries=[], settings_aligned=None,
        )
        uses_local_router = settings_uses_router
    return cc, port, uses_local_router, cc_tested_max_schema


def _evaluate_subscription_candidates(
    fleet_profile: Dict[str, Any],
    detection: Dict[str, Any],
    peer_reports: Dict[str, Dict[str, Any]],
    catalogs: Dict[str, List[Dict[str, Any]]],
    cc: Dict[str, Any],
    dsh: Dict[str, Any],
) -> Dict[str, Any]:
    """按 fleet_profile 订阅矩阵评估四端客户端与各模型当前实测可用性。"""
    matrix = fleet_profile.get("subscription_matrix", {})
    matrix = matrix if isinstance(matrix, dict) else {}
    subscription_candidates: Dict[str, Any] = {"agents": {}, "models": {}}
    for client, entry in (matrix.get("agents") or {}).items():
        if not isinstance(entry, dict):
            continue
        detected = detection.get("antigravity" if client == "agy" else client, {})
        subscription_candidates["agents"][client] = {
            "enabled_in_profile": bool(entry.get("enabled", entry.get("enabled_in_profile", False))),
            "currently_available": bool(peer_reports.get(client, {}).get("native_installed") or detected.get("interop_available")),
            "quota_scheme": entry.get("quota_scheme"),
        }
    for model, entry in (matrix.get("models") or {}).items():
        if not isinstance(entry, dict):
            continue
        client = entry.get("agent")
        available = subscription_candidates["agents"].get(client, {}).get("currently_available", False)
        scheme = entry.get("quota_scheme")
        detected_client = detection.get("antigravity" if client == "agy" else str(client), {})
        interop_delegated = bool(
            not peer_reports.get(str(client), {}).get("native_installed") and detected_client.get("interop_available")
        )
        if entry.get("card"):
            cards = [
                card for card in (cc.get("cards") or [])
                if isinstance(card, dict) and card.get("app_type") == client and card.get("name") == entry["card"]
            ]
            ready_cards = [
                card for card in cards
                if not card.get("invalid_json") and card.get("token") in {"present", "via-router"}
            ]
            available = available and bool(ready_cards)
            scheme = next((card["quota_scheme"] for card in ready_cards if card.get("quota_scheme")), scheme)
        elif client in catalogs:
            available = available and (
                (interop_delegated and not catalogs[client])
                or any(
                    item.get("visibility") != "hide"
                    and (
                        _agy_catalog_matches_model(item["slug"], str(model))
                        if client == "agy"
                        else item["slug"] == model
                    )
                    for item in catalogs[client]
                )
            )
        elif client == "dsh":
            available = available and (
                dsh["credentials_present"] or bool(os.environ.get("DEEPSEEK_API_KEY")) or interop_delegated
            )
        subscription_candidates["models"][model] = {
            "agent": client,
            "enabled_in_profile": bool(entry.get("enabled", entry.get("enabled_in_profile", False))),
            "currently_available": bool(available),
            "quota_scheme": scheme,
        }
    return subscription_candidates


def _redact_ccswitch_inventory(cc: Dict[str, Any], cl_rules: Dict[str, Any], port: int) -> None:
    """脱敏自定义卡片、提示词、技能与 UUID，避免本机私有名称进入体检报告。"""
    managed_card_names = {str(name) for name in (cl_rules.get("managed_cards") or ("Kimi", "DeepSeek", "PrimaryRouter")) if name}
    custom_card_refs: List[Tuple[str, str]] = []
    card_uuid_re = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
    for card in cc.get("cards") or []:
        if not isinstance(card, dict):
            continue
        if card.get("app_type") != "claude" or card.get("name") not in managed_card_names:
            if isinstance(card.get("app_type"), str) and isinstance(card.get("name"), str) and card["name"]:
                custom_card_refs.append((card["app_type"], card["name"]))
            card["id"] = "<custom-card-id>"
            card["name"] = "<custom-card>"
        elif isinstance(card.get("id"), str) and card_uuid_re.fullmatch(card["id"]):
            card["id"] = "<managed-card-id>"
    if isinstance(cc.get("current_claude_card"), dict):
        if cc["current_claude_card"].get("name") not in managed_card_names:
            cc["current_claude_card"]["id"] = "<custom-card-id>"
            cc["current_claude_card"]["name"] = "<custom-card>"
        elif isinstance(cc["current_claude_card"].get("id"), str) and card_uuid_re.fullmatch(cc["current_claude_card"]["id"]):
            cc["current_claude_card"]["id"] = "<managed-card-id>"
    if custom_card_refs and isinstance(cc.get("warnings"), list):
        ordered_refs = sorted(set(custom_card_refs), key=lambda item: len(item[1]), reverse=True)
        ref_re = re.compile("|".join(re.escape(f"{app_t}:{raw_name}") for app_t, raw_name in ordered_refs))
        cc["warnings"] = [
            ref_re.sub(lambda m: m.group(0).split(":", 1)[0] + ":<custom-card>", str(warn))
            for warn in cc["warnings"]
        ]
    for prompt_row in cc.get("enabled_prompts") or []:
        if isinstance(prompt_row, dict):
            prompt_row["id"] = "<custom-prompt-id>"
            prompt_row["name"] = "<custom-prompt>"
    for skill_row in cc.get("enabled_skills") or []:
        if isinstance(skill_row, dict):
            skill_row["id"] = "<custom-skill-id>"
            skill_row["name"] = "<custom-skill>"
    if isinstance(cc.get("skills_dir_entries"), list):
        cc["skills_dir_entries"] = ["<custom-skill-dir>" for _ in cc["skills_dir_entries"]]
    cc["default_router_port"] = port
    cc["legacy_residue_present"] = bool(
        cc.get("stored_prompt_count") or cc.get("stored_skill_count") or cc.get("skills_dir_entries")
    )


def _collect_recommended_actions(
    ctx: _AuditContext,
    *,
    active: Dict[str, bool],
    ag: Dict[str, Any],
    cx: Dict[str, Any],
    cl: Dict[str, Any],
    dsh: Dict[str, Any],
    cc: Dict[str, Any],
    codex_latest: Optional[Dict[str, Any]],
    router_drift: List[str],
    router_active: bool,
    cc_active: bool,
    uses_local_router: bool,
    cc_tested_max_schema: Optional[int],
    manifest_failed: bool,
    roots_by_client: Dict[str, Tuple[Path, ...]],
    ccswitch_db: Path,
) -> Tuple[List[str], Dict[str, str]]:
    """汇总双轨体检中的操作建议（recommended_actions）并按激活域过滤读取错误。"""
    cat_rules = ctx.fleet_profile.get("client_catalog_rules", {}) if isinstance(ctx.fleet_profile.get("client_catalog_rules"), dict) else {}
    cl_rules = cat_rules.get("claude", {}) if isinstance(cat_rules.get("claude"), dict) else {}
    matrix = ctx.fleet_profile.get("subscription_matrix", {})
    matrix = matrix if isinstance(matrix, dict) else {}
    excluded_vendor_ids = {
        str(item.get("vendor") or "").strip().lower()
        for item in ((ctx.fleet_profile.get("excluded_or_retiring") or {}).get("excluded_vendors") or ())
        if isinstance(item, dict)
    }

    actions: List[str] = []
    if active["antigravity"]:
        if ag["drift_files"] or ag["upgrade_recommended"]:
            actions.append("sync_antigravity_plugin")
        if ag["configured_model_retiring"]:
            actions.append("review_antigravity_models")
        if manifest_failed:
            actions.append("fix_antigravity_manifest")
    if active["codex"]:
        if cx["drift_files"] or cx.get("shared_skill_drift"):
            actions.append("sync_codex")
        if cx["upgrade_recommended"]:
            actions.append("sync_codex_model_defaults" if codex_latest else "refresh_codex_model_catalog")
        if (cx.get("hooks_trust") or {}).get("status") == "untrusted_or_partial":
            actions.append("review_codex_hook_trust")
        if cx.get("package_isolation_warning"):
            actions.append("fix_codex_package_isolation")
    if active["claude"]:
        if cl["drift_files"]:
            actions.append("sync_claude")
        if cl["effortLevel"] != _default_claude_effort(ctx.repo_root) or cl["locked_effort_env"]:
            actions.append("sync_claude_model_defaults")
        if "anthropic_native_claude" in excluded_vendor_ids:
            fb_alias = str(cl_rules.get("default_fallback_alias") or "").strip().lower()
            if fb_alias in {"claude", "opus", "sonnet", "haiku"}:
                actions.append("fix_claude_fallback_alias")
        if uses_local_router:
            rp_model = str(cl_rules.get("router_primary_model") or "").strip()
            rp_entry = (matrix.get("models") or {}).get(rp_model) if rp_model else None
            if isinstance(rp_entry, dict) and rp_entry.get("enabled") is False:
                actions.append("review_claude_router_primary")
    if active["dsh"] and dsh["drift_files"]:
        actions.append("sync_dsh")
    if router_active and (router_drift or not cl["router"]["config_exists"]):
        actions.append("sync_cc_router")
    if cc_active:
        if cc.get("enabled_prompts") or cc.get("enabled_skills"):
            actions.append("disable_ccswitch_prompts")
        if cc.get("settings_aligned") is False:
            actions.append("align_ccswitch_card")
        if uses_local_router and cc.get("router_health") and not cc["router_health"].get("ok"):
            actions.append("start_cc_router")
        if cc.get("inspection_error"):
            actions.append("inspect_ccswitch_schema")
        elif (
            isinstance(cc.get("schema_version"), int)
            and not isinstance(cc.get("schema_version"), bool)
            and isinstance(cc_tested_max_schema, int)
            and cc["schema_version"] > cc_tested_max_schema
        ):
            actions.append("review_ccswitch_schema")

    active_error_roots: List[Path] = []
    inactive_error_roots: List[Path] = []
    for cname, cand_roots in roots_by_client.items():
        is_on = active[cname]
        for r in cand_roots:
            try:
                resolved_r = r.expanduser().resolve()
            except OSError:
                continue
            (active_error_roots if is_on else inactive_error_roots).append(resolved_r)
    safe_inactive_roots = [
        ir for ir in inactive_error_roots
        if not any(ar == ir or ar.is_relative_to(ir) for ar in active_error_roots)
    ]

    def _error_in_inactive_scope(raw_path: str) -> bool:
        try:
            err_p = Path(raw_path).expanduser().resolve()
        except OSError:
            return False
        if not cc_active:
            try:
                if err_p == ccswitch_db.expanduser().resolve():
                    return True
            except OSError:
                pass
        return any(err_p == iroot or err_p.is_relative_to(iroot) for iroot in safe_inactive_roots)

    active_errors = {k: v for k, v in ctx.errors.items() if not _error_in_inactive_scope(k)}
    if active_errors:
        actions.append("repair_unreadable_configs")
    return actions, active_errors


def _build_cross_side_status(detection: Dict[str, Any], *, is_sandbox_run: bool) -> Dict[str, Any]:
    """汇总 Windows 与 WSL2 跨侧环境探测状态与双侧同步提示。"""
    wsl_probe_data = detection.get("wsl_probe") if isinstance(detection.get("wsl_probe"), dict) else {}
    peer_apps_detected: Dict[str, bool] = {}
    peer_probe_status = "not_applicable"
    stopped_wsl_distros: List[str] = []
    if os.name == "nt":
        peer_probe_status = str(wsl_probe_data.get("status") or "unknown")
        installed_distros = [d for d in (wsl_probe_data.get("installed_distros") or []) if isinstance(d, str)]
        running_set = {d for d in (wsl_probe_data.get("running_distros") or []) if isinstance(d, str)}
        stopped_wsl_distros = [d for d in installed_distros if d not in running_set]
        if isinstance(wsl_probe_data.get("apps"), dict):
            wsl_apps = wsl_probe_data["apps"]
            wsl_key_map = {
                "antigravity": ("agy", "antigravity"),
                "codex": ("codex",),
                "claude": ("claude",),
                "dsh": ("dsh",),
                "cc_switch": ("cc-switch", "cc_switch"),
            }
            for app_key, aliases in wsl_key_map.items():
                entries = next((wsl_apps[k] for k in aliases if k in wsl_apps), [])
                peer_apps_detected[app_key] = bool(
                    isinstance(entries, list)
                    and any(
                        isinstance(item, dict)
                        and (item.get("binary") or item.get("desktop_binary") or item.get("config_dir_exists"))
                        for item in entries
                    )
                )
    elif detection.get("is_wsl"):
        peer_statuses = []
        for app_key in ("antigravity", "codex", "claude", "dsh", "cc_switch"):
            app_det = detection.get(app_key) or {}
            peer_apps_detected[app_key] = bool(app_det.get("interop_available"))
            peer_statuses.append(app_det.get("interop_status"))
        peer_probe_status = "checked" if any(st and st != "unknown" for st in peer_statuses) else "unknown"
    peer_side_present = bool(any(peer_apps_detected.values()))
    peer_audit_hint = None
    if not is_sandbox_run:
        if peer_side_present:
            peer_audit_hint = (
                "检测到对侧环境存在客户端或配置，全面更新须在 Windows 与 WSL2 两侧分别执行 install.py --audit-upgrade 与同步（不依赖单侧覆盖）。"
            )
        elif peer_probe_status == "unknown" and stopped_wsl_distros:
            peer_audit_hint = (
                "存在未启动的 WSL2 发行版（只读探测不自动拉起），请启动目标 WSL2 发行版后在对侧单独执行 install.py --audit-upgrade 核对双端配置。"
            )
    return {
        "current_side": "windows" if os.name == "nt" else ("wsl" if detection.get("is_wsl") else "posix"),
        "peer_side": "wsl" if os.name == "nt" else ("windows" if detection.get("is_wsl") else None),
        "peer_probe_status": peer_probe_status,
        "peer_side_present": peer_side_present,
        "peer_apps_detected": peer_apps_detected,
        "dual_side_sync_required": bool(not is_sandbox_run and peer_side_present),
        "peer_audit_hint": peer_audit_hint,
    }


def audit_upgrade_status(
    repo_root: Optional[Path] = None, target_plugin_dir: Optional[Path] = None,
    codex_root: Optional[Path] = None, claude_root: Optional[Path] = None,
    ccswitch_db: Optional[Path] = None, *, detection: Optional[Dict[str, Any]] = None,
    is_sandbox_run: bool = False, app_scope: str = "auto", expect_cc_router: bool = False,
    dsh_home: Optional[Path] = None,
) -> Dict[str, Any]:
    """只读本地资产、模型目录和卡片状态；严格零磁盘写入、不刷新目录、不修改配置。"""
    with _zero_disk_write_audit_scope():
        explicit = {
            "antigravity": target_plugin_dir is not None,
            "codex": codex_root is not None,
            "claude": claude_root is not None,
            "cc": ccswitch_db is not None,
            "dsh": dsh_home is not None,
        }
        repo_root = Path(repo_root or Path(__file__).resolve().parent)
        home = Path.home()
        target_plugin_dir = Path(target_plugin_dir or home / ".gemini/config/plugins/user-guard").expanduser().absolute()
        codex_root = Path(codex_root or os.environ.get("CODEX_HOME") or home / ".codex").expanduser().absolute()
        claude_root = Path(claude_root or os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser().absolute()
        dsh_root = Path(dsh_home or os.environ.get("DSH_HOME") or home / ".dsh").expanduser().absolute()
        ccswitch_db = Path(ccswitch_db or home / ".cc-switch/cc-switch.db").expanduser().absolute()
        detection = detect_installed_apps() if detection is None else detection
        template = repo_root / "template/user-guard"
        fleet_profile = _load_fleet_profile(repo_root)
        ctx = _AuditContext(
            repo_root=repo_root,
            template=template,
            home=home,
            detection=detection,
            fleet_profile=fleet_profile,
            is_sandbox_run=is_sandbox_run,
        )

        repo_version = ctx.read_json(template / "plugin.json", allow_hardlinks=True).get("version")
        managed_skill_names = _managed_skill_names(template)
        ag, gemini_root, ag_models = _audit_antigravity_client(ctx, target_plugin_dir, repo_version)
        cx, cx_models, codex_latest = _audit_codex_client(ctx, codex_root, managed_skill_names)
        cl, env, router_drift = _audit_claude_client(ctx, claude_root, managed_skill_names)
        dsh = _audit_dsh_client(ctx, dsh_root, managed_skill_names)

        active = _resolve_audit_active_clients(
            app_scope,
            explicit=explicit,
            reports={"antigravity": ag, "codex": cx, "claude": cl, "dsh": dsh},
            dirs={"antigravity": target_plugin_dir, "codex": codex_root, "claude": claude_root, "dsh": dsh_root},
            is_sandbox_run=is_sandbox_run,
        )
        if (active["codex"] and not is_sandbox_run and not explicit["codex"]
                and not _same_nonlink_path(codex_root, home / ".agents")):
            cx["shared_skill_drift"] = _audit_codex_shared_skills(ctx, managed_skill_names)
        inspect_cc_db = not is_sandbox_run or explicit["cc"]
        cc, port, uses_local_router, cc_tested_max_schema = _audit_ccswitch_and_router(
            ctx, cl, env, claude_root, ccswitch_db,
            cl_active=active["claude"], inspect_cc_db=inspect_cc_db,
        )
        subscription_candidates = _evaluate_subscription_candidates(
            fleet_profile, detection, {"agy": ag, "codex": cx, "claude": cl, "dsh": dsh},
            {"agy": ag_models, "codex": cx_models}, cc, dsh,
        )
        cat_rules = fleet_profile.get("client_catalog_rules", {}) if isinstance(fleet_profile.get("client_catalog_rules"), dict) else {}
        cl_rules = cat_rules.get("claude", {}) if isinstance(cat_rules.get("claude"), dict) else {}
        _redact_ccswitch_inventory(cc, cl_rules, port)

        router_active = active["claude"] and bool(
            expect_cc_router or cl["router"]["installed"] or cl["router"]["config_exists"] or uses_local_router
        )
        cc_active = active["claude"] and inspect_cc_db and bool(not is_sandbox_run or ccswitch_db.is_file())
        capability_matrix, evolution_signals, manifest_failed = _probe_client_capabilities(
            detection,
            {
                "antigravity": ag.get("version"),
                "codex": cx.get("version"),
                "claude": cl.get("version"),
                "dsh": dsh.get("version"),
            },
            fleet_profile,
            repo_root,
            is_sandbox_run=is_sandbox_run,
            active_clients=active,
            desktop_versions={
                "antigravity": ag.get("desktop_version"),
                "codex": cx.get("desktop_version"),
                "claude": cl.get("desktop_version"),
                "dsh": dsh.get("desktop_version"),
            },
        )
        actions, active_errors = _collect_recommended_actions(
            ctx,
            active=active,
            ag=ag, cx=cx, cl=cl, dsh=dsh, cc=cc,
            codex_latest=codex_latest,
            router_drift=router_drift,
            router_active=router_active,
            cc_active=cc_active,
            uses_local_router=uses_local_router,
            cc_tested_max_schema=cc_tested_max_schema,
            manifest_failed=manifest_failed,
            roots_by_client={
                "antigravity": (target_plugin_dir, gemini_root),
                "codex": (codex_root,),
                "claude": (claude_root,),
                "dsh": (dsh_root,),
            },
            ccswitch_db=ccswitch_db,
        )
        evaluated_clients = [cname for cname in ("antigravity", "codex", "claude", "dsh") if active[cname]]
        skipped_clients = [cname for cname in ("antigravity", "codex", "claude", "dsh") if not active[cname]]
        toolchain = _audit_host_toolchain(is_sandbox_run=is_sandbox_run, detection=detection)
        eval_policy = fleet_profile.get("evaluation_policy") if isinstance(fleet_profile.get("evaluation_policy"), dict) else {}
        native_profiles = fleet_profile.get("native_agent_profiles") if isinstance(fleet_profile.get("native_agent_profiles"), dict) else {}
        cross_side_status = _build_cross_side_status(detection, is_sandbox_run=is_sandbox_run)

        report = {
            "plugin_version": repo_version,
            "fleet_profile": {
                "profile_id": fleet_profile.get("profile_id"),
                "evaluated_at": fleet_profile.get("evaluated_at"),
                "all_roles_dynamic": bool(eval_policy.get("all_roles_dynamic", True)),
                "dynamic_tunables_enabled": bool(eval_policy.get("dynamic_tunables_enabled", isinstance(fleet_profile.get("runtime_tunables"), dict))),
                "native_agent_profiles_configured": sorted(k for k in native_profiles if isinstance(k, str)),
            },
            "host": {
                "platform": sys.platform,
                "python_version": sys.version.split()[0],
                "is_wsl": detection.get("is_wsl"),
                "wsl_probe": detection.get("wsl_probe"),
                "toolchain": toolchain,
            },
            "cross_side_status": cross_side_status,
            "antigravity": ag,
            "codex": cx,
            "claude": cl,
            "dsh": dsh,
            "cc_switch": cc,
            "subscription_candidates": subscription_candidates,
            "capability_matrix": capability_matrix,
            "summary": {
                "all_aligned": not actions,
                "recommended_actions": actions,
                "evolution_signals": evolution_signals,
                "evaluated_clients": evaluated_clients,
                "skipped_clients": skipped_clients,
            },
            "adaptive_meta": _build_adaptive_meta_summary(
                fleet_profile, ag, cx, cl, repo_root=repo_root, ag_models=ag_models, dsh=dsh,
            ),
            "read_errors": active_errors,
        }
        if cx.get("shared_skill_drift"):
            shared_skills = sorted({path.split("/")[1] for path in cx["shared_skill_drift"]})
            report["summary"]["action_details"] = {"sync_codex": (
                f"共享技能目录 ~/.agents/skills 中发现冲突：{', '.join(shared_skills)}。"
                "请先备份这些技能，再将旧副本移出技能发现目录。常规安装仅更新受管目录。"
            )}
        roots = [
            (home, "~"), (target_plugin_dir, "<antigravity>"), (codex_root, "<codex>"),
            (claude_root, "<claude>"), (dsh_root, "<dsh>"), (ccswitch_db.parent, "<ccswitch>"),
            (repo_root, "<repo>"),
        ]
        if detection.get("is_wsl") and not is_sandbox_run:
            win_home = _probe_wsl_windows_profile_dir()
            if win_home is not None:
                roots.append((win_home, "<home>"))
        for r_path, r_label in list(roots):
            with contextlib.suppress(OSError):
                r_res = r_path.resolve()
                if r_res != r_path:
                    roots.append((r_res, r_label))
        return _audit_redact(report, roots, ctx.secrets)


# 八、CLI 参数、预演与主安装流程


def _confirm_single_app_install(
    installed_label: str,
    missing_label: str,
    interactive: bool,
    auto_yes: bool,
    dry_run: bool,
) -> bool:
    """当本机仅检测到单客户端时提示用户：是否先去安装另一端，或不安装直接单独配置当前客户端"""
    print("-" * 80)
    print(f"[!] 单客户端提示：检测到本机已安装 {installed_label}，未检测到 {missing_label}。")
    print(f"    - 若希望启用多端协同（反重力 / Codex / Claude Code / DSH），可先退出安装 {missing_label} 后再运行本脚本；")
    print(f"    - 若暂不安装 {missing_label}，可直接单独配置 {installed_label} 的完整独立工作流。")
    if dry_run or auto_yes or not interactive:
        print(f"[*] 当前为非交互或自动确认模式，将仅针对已安装的 {installed_label} 生成/执行独立配置。")
        return True
    try:
        answer = input(f"是否不安装 {missing_label}，直接单独配置本机 {installed_label} 独立工作流？[Y/n]: ").strip().lower()
    except EOFError:
        return True
    if answer in ("n", "no", "0", "false"):
        print(f"[*] 已按选择取消本次配置。待安装 {missing_label} 后重新运行即可一键完成双端配置。")
        return False
    return True


def resolve_app_plan(
    app_arg: str,
    has_explicit_ag_target: bool,
    has_explicit_cx_target: bool,
    detection: Dict[str, Any],
    interactive: bool,
    auto_yes: bool,
    dry_run: bool,
) -> Tuple[bool, bool]:
    """返回 (install_antigravity, install_codex)"""
    if app_arg == "both":
        return True, True
    if app_arg == "antigravity":
        return True, False
    if app_arg == "codex":
        return False, True

    # app_arg == "auto"
    if has_explicit_ag_target or has_explicit_cx_target:
        return bool(has_explicit_ag_target), bool(has_explicit_cx_target)

    ag_info = detection["antigravity"]
    cx_info = detection["codex"]
    ag_native = bool(ag_info["native_installed"])
    cx_native = bool(cx_info["native_installed"])

    if ag_native and cx_native:
        return True, True

    if ag_native and not cx_native:
        if cx_info["interop_available"]:
            print(
                "[*] 检测到本侧反重力与另一子系统的 Codex。"
                "本次同步本侧反重力，请在另一子系统的终端配置 Codex。"
            )
            return True, False
        if cx_info.get("interop_status") == "unknown":
            print("[*] 另一子系统的 Codex 安装状态未确认，本次只配置本侧反重力。")
            return True, False
        if not _confirm_single_app_install("反重力 (Antigravity)", "Codex", interactive, auto_yes, dry_run):
            sys.exit(0)
        return True, False

    if cx_native and not ag_native:
        if ag_info["interop_available"]:
            print(
                "[*] 检测到本侧已安装 Codex，且跨子系统一侧已安装反重力；"
                "本次将同步本侧 Codex 配置（另一侧反重力端配置可在对应终端运行安装脚本更新）。"
            )
            return False, True
        if ag_info.get("interop_status") == "unknown":
            print("[*] 另一子系统的反重力安装状态未确认，本次只配置本侧 Codex。")
            return False, True
        if not _confirm_single_app_install("Codex", "反重力 (Antigravity)", interactive, auto_yes, dry_run):
            sys.exit(0)
        return False, True

    print(
        "[!] 未在本侧检测到反重力（Antigravity）或 Codex 可执行文件。\n"
        "    请先安装至少一个客户端，或显式指定 --app codex / --app antigravity / --app both 预置配置目录。",
        file=sys.stderr,
    )
    sys.exit(2)


def resolve_multi_app_plan(
    app_arg: str, has_explicit_ag: bool, has_explicit_cx: bool, has_explicit_cl: bool,
    detection: Dict[str, Any], interactive: bool, auto_yes: bool, dry_run: bool,
) -> Tuple[bool, bool, bool]:
    explicit = {"all": (True, True, True), "both": (True, True, False),
                "antigravity": (True, False, False), "codex": (False, True, False), "claude": (False, False, True)}
    if app_arg in explicit:
        return explicit[app_arg]
    if has_explicit_ag or has_explicit_cx or has_explicit_cl:
        return bool(has_explicit_ag), bool(has_explicit_cx), bool(has_explicit_cl)
    names = ("antigravity", "codex", "claude")
    installed = tuple(bool(detection.get(name, {}).get("native_installed")) for name in names)
    if sum(installed) >= 2:
        return installed
    if not any(installed):
        print("[!] 未检测到本侧客户端，请先安装客户端或显式指定 --app。", file=sys.stderr)
        sys.exit(2)
    missing = [name for name, native in zip(names, installed) if not native]
    if any(detection.get(name, {}).get("interop_available") or detection.get(name, {}).get("interop_status") == "unknown" for name in missing):
        print("[*] 对侧客户端可用或状态未确认，本次只配置已检测到的本侧客户端。")
        return installed
    app_labels = {"antigravity": "反重力 (Antigravity)", "codex": "Codex", "claude": "Claude Code"}
    label = app_labels.get(names[installed.index(True)], names[installed.index(True)])
    missing_labels = [app_labels.get(item, item) for item in missing]
    dsh_info = detection.get("dsh", {}) if isinstance(detection.get("dsh"), dict) else {}
    if not dsh_info.get("native_installed") and not dsh_info.get("interop_available") and dsh_info.get("interop_status") != "unknown":
        missing_labels.append("DeepSeek Harness")
    if not _confirm_single_app_install(label, " / ".join(missing_labels), interactive, auto_yes, dry_run):
        sys.exit(0)
    return installed


@dataclass
class AntigravitySyncPlan:
    target_plugin_dir: Path
    template_dir: Path
    hooks_bytes: bytes
    rules_bytes: bytes
    zotero_change: Optional[FileChange] = None
    model_changes: List[FileChange] = field(default_factory=list)


@dataclass
class CodexSyncPlan:
    codex_root: Optional[Path]
    codex_template_dir: Path
    template_dir: Path
    full_sync: bool
    skill_dirs: List[Path]
    rules_change: Optional[FileChange]
    sync_agents: bool
    hooks_plan: Optional[CodexHooksPlan] = None
    config_change: Optional[FileChange] = None


@dataclass
class ClaudeSyncPlan:
    claude_root: Path
    claude_template_dir: Path
    template_dir: Path
    skill_names: List[str]
    sync_skills: bool
    rules_change: Optional[FileChange]
    sync_agents: bool
    sync_hooks: bool
    with_cc_router: bool
    settings_plan: CodexHooksPlan


@dataclass
class DshSyncPlan:
    dsh_root: Path
    template_dir: Path
    skill_names: List[str]
    rules_change: Optional[FileChange]
    sync_skills: bool


@dataclass
class InstallPlan:
    """声明式四客户端同步计划：先完成全部只读预检与内存合并，再按安全事务序统一下发。"""

    repo_root: Path
    template_dir: Path
    py_cmd: Optional[str]
    antigravity: Optional[AntigravitySyncPlan] = None
    codex: Optional[CodexSyncPlan] = None
    claude: Optional[ClaudeSyncPlan] = None
    dsh: Optional[DshSyncPlan] = None
    retire_ccswitch: bool = False
    ccswitch_db: Optional[Path] = None
    purge_ccswitch_legacy: bool = False
    ccswitch_admin: Optional[ModuleType] = None
    ccswitch_sandbox_skipped: bool = False
    notices: List[str] = field(default_factory=list)


class ClientSyncAdapter:
    """四端同步适配器簇：统一驱动 --dry-run 预演与正式原子落盘。"""

    @staticmethod
    def apply_antigravity(plan: AntigravitySyncPlan, *, dry_run: bool) -> None:
        mirror_sync_plugin(
            plan.template_dir, plan.target_plugin_dir, dry_run=dry_run,
            hooks_bytes=plan.hooks_bytes, rules_bytes=plan.rules_bytes,
        )
        _apply_file_change(plan.zotero_change, dry_run)
        for change in plan.model_changes:
            _apply_file_change(change, dry_run)

    @staticmethod
    def apply_codex(plan: CodexSyncPlan, *, dry_run: bool) -> None:
        for skill_dst in plan.skill_dirs:
            mirror_sync_plugin(plan.template_dir / "skills" / skill_dst.name, skill_dst, dry_run=dry_run)
        if plan.skill_dirs:
            _clean_retired_upstream_skills(plan.skill_dirs[0].parent, dry_run=dry_run)
        if plan.full_sync and plan.codex_root is not None:
            if not dry_run:
                plan.codex_root.mkdir(parents=True, exist_ok=True)
            _apply_file_change(plan.rules_change, dry_run)
            if plan.sync_agents:
                _sync_codex_agents(plan.codex_template_dir, plan.codex_root, dry_run=dry_run)
            if plan.hooks_plan is not None:
                _sync_codex_hooks(plan.template_dir / "hooks", plan.codex_root, plan.hooks_plan, dry_run=dry_run)
            _apply_file_change(plan.config_change, dry_run)

    @staticmethod
    def apply_claude(plan: ClaudeSyncPlan, *, dry_run: bool) -> None:
        if plan.sync_skills:
            for name in plan.skill_names:
                mirror_sync_plugin(plan.template_dir / "skills" / name, plan.claude_root / "skills" / name, dry_run=dry_run)
            _clean_retired_upstream_skills(plan.claude_root / "skills", dry_run=dry_run)
        _apply_file_change(plan.rules_change, dry_run)
        if plan.sync_agents:
            _sync_claude_agents(plan.claude_template_dir, plan.claude_root, dry_run)
        if plan.sync_hooks:
            _sync_claude_hooks(plan.template_dir / "hooks", plan.claude_root, plan.settings_plan, dry_run)
            admin_target = plan.claude_root / "hooks/ccswitch_admin.py"
            admin_original = _read_optional_bytes(admin_target)
            admin_content = (plan.claude_template_dir / "router/ccswitch_admin.py").read_bytes()
            if admin_original != admin_content:
                _apply_file_change(FileChange(admin_target, admin_original, admin_content), dry_run)
        else:
            _apply_file_change(plan.settings_plan.change, dry_run)
        if plan.with_cc_router:
            _sync_cc_router(plan.claude_template_dir / "router", plan.claude_root, dry_run)

    @staticmethod
    def apply_dsh(plan: DshSyncPlan, *, dry_run: bool) -> None:
        _apply_file_change(plan.rules_change, dry_run)
        if plan.sync_skills:
            for name in plan.skill_names:
                mirror_sync_plugin(plan.template_dir / "skills" / name, plan.dsh_root / "skills" / name, dry_run=dry_run)
            _clean_retired_upstream_skills(plan.dsh_root / "skills", dry_run=dry_run)

    @classmethod
    def execute(cls, plan: InstallPlan, *, dry_run: bool) -> None:
        for name, selected, apply in (
            ("Antigravity", plan.antigravity, cls.apply_antigravity),
            ("Codex", plan.codex, cls.apply_codex),
            ("Claude", plan.claude, cls.apply_claude),
            ("DSH", plan.dsh, cls.apply_dsh),
        ):
            if selected is not None:
                print(f"[*] {name} 开始配置同步" if not dry_run else f"[*] {name} 开始预演")
                apply(selected, dry_run=dry_run)
                print(f"[*] {name} 配置同步完成" if not dry_run else f"[*] {name} 预演完成")
        if plan.retire_ccswitch and plan.ccswitch_admin is not None and plan.ccswitch_db is not None:
            result = plan.ccswitch_admin.retire_prompts_and_skills(
                plan.ccswitch_db, purge=plan.purge_ccswitch_legacy, dry_run=dry_run,
            )
            if plan.purge_ccswitch_legacy:
                print(
                    f"[*] CC Switch 退役资产清理: 提示词 {result['purged_prompts']} 条, "
                    f"技能 {result['purged_skills']} 条, 归档目录 {result['archived_skills_dir']}; 备份: {result['backup']}"
                )
            else:
                print(
                    f"[*] CC Switch 提示词/技能禁用: 提示词 {len(result['disabled_prompts'])} 条, "
                    f"技能 {len(result['disabled_skills'])} 条; 备份: {result['backup']}"
                )
        elif plan.ccswitch_sandbox_skipped:
            print("[*] 沙箱未显式指定 --ccswitch-db，跳过宿主提示词与技能数据库。")


def build_install_plan(
    *,
    repo_root: Path,
    args: argparse.Namespace,
    install_ag: bool,
    install_cx: bool,
    install_cl: bool,
    install_dsh: bool,
    is_sandbox_run: bool,
    zotero_exe: Optional[str],
) -> InstallPlan:
    """集中完成路径边界校验、模板校验、配置内存规划与 CC-Switch schema 预检，构建声明式 InstallPlan。"""
    template_dir = repo_root / "template" / "user-guard"
    codex_template_dir = repo_root / "template" / "codex"
    claude_template_dir = repo_root / "template" / "claude"

    default_config_root = Path.home() / ".gemini" / "config"
    configured_codex_env = os.environ.get("CODEX_HOME", "").strip()
    default_codex_root = Path(configured_codex_env).expanduser() if configured_codex_env else (Path.home() / ".codex")
    default_claude_root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    default_dsh_root = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh").expanduser()

    claude_root = (Path(args.claude_home).expanduser().absolute() if args.claude_home else default_claude_root.absolute()) if install_cl else None
    dsh_root = (Path(args.dsh_home).expanduser().absolute() if args.dsh_home else default_dsh_root.absolute()) if install_dsh else None
    ccswitch_db = Path(args.ccswitch_db).expanduser().absolute() if args.ccswitch_db else Path.home() / ".cc-switch/cc-switch.db"
    retire_ccswitch = (args.disable_ccswitch_prompts or args.purge_ccswitch_legacy) and (not is_sandbox_run or bool(args.ccswitch_db))

    target_plugin_dir: Optional[Path] = None
    if install_ag:
        target_plugin_dir = Path(args.target_dir).expanduser().absolute() if args.target_dir else (default_config_root / "plugins" / "user-guard")

    skill_names = _managed_skill_names(template_dir)
    codex_root: Optional[Path] = None
    full_codex_sync = False
    codex_skill_dirs: List[Path] = []
    if install_cx:
        if args.codex_skills_dir and not args.codex_home:
            full_codex_sync = False
            codex_skill_dirs = [
                path for name in skill_names
                if (path := codex_skill_target(args.codex_skills_dir, False, args.no_codex_skill, name)) is not None
            ]
        else:
            full_codex_sync = True
            codex_root = Path(args.codex_home).expanduser().absolute() if args.codex_home else default_codex_root.absolute()
            if not args.no_codex_skill:
                codex_skill_dirs = [codex_root / "skills" / name for name in skill_names]

    def _paths_overlap(left_path: Path, right_path: Path) -> bool:
        lp, rp = left_path.resolve(), right_path.resolve()
        return lp == rp or lp in rp.parents or rp in lp.parents

    def _validate_skill_targets(skill_paths: List[Path]) -> List[Path]:
        validated: List[Path] = []
        for dst in skill_paths:
            checked = validate_install_target(dst, repo_root)
            _validate_mirror(template_dir / "skills" / checked.name, checked)
            validated.append(checked)
        for skills_root in sorted({dst.parent for dst in validated}):
            for retired_name in sorted(UPSTREAM_ONLY_SKILLS):
                retired_dir = skills_root / retired_name
                if _is_link_or_junction(retired_dir):
                    raise ValueError(f"拒绝通过符号链接或目录联接处理旧技能目录: {retired_dir}")
                if retired_dir.exists() and retired_dir.is_dir():
                    _validate_path(retired_dir, directory=True)
                    _validate_tree_links(retired_dir)
        return validated

    agy_config_root = None
    if target_plugin_dir is not None:
        target_plugin_dir = validate_install_target(target_plugin_dir, repo_root)
        _validate_mirror(template_dir, target_plugin_dir)
        standard_layout = target_plugin_dir == target_plugin_dir.parent.parent / "plugins" / "user-guard"
        if zotero_exe and not standard_layout:
            raise ValueError("为反重力配置 Zotero MCP 时，--target-dir 必须为 <配置目录>/plugins/user-guard。")
        if standard_layout and not args.no_zotero:
            config_root = target_plugin_dir.parent.parent
            if zotero_exe:
                user_root = Path.home().resolve()
                unsafe_roots = {user_root, *user_root.parents, repo_root, *repo_root.parents}
                if config_root in unsafe_roots or repo_root in config_root.parents:
                    raise ValueError(f"反重力 Zotero MCP 配置目录需独立于源码仓库和系统根目录: {config_root}")
            agy_config_root = config_root

    default_plugin_root = default_config_root / "plugins" / "user-guard"
    if target_plugin_dir is not None and any(
        _paths_overlap(target_plugin_dir, other)
        for other in (default_codex_root, Path.home() / ".codex", default_claude_root, default_dsh_root)
    ):
        raise ValueError("反重力插件目录不能与其他客户端配置目录相互包含")
    if codex_root is not None:
        codex_root = validate_codex_home_target(codex_root, repo_root)
        if any(_paths_overlap(codex_root, other) for other in (default_plugin_root, default_claude_root, default_dsh_root)):
            raise ValueError("Codex 目录不能与其他客户端配置目录相互包含")
        if not args.no_codex_skill:
            codex_skill_dirs = [codex_root / "skills" / name for name in skill_names]
    if codex_skill_dirs:
        codex_skill_dirs = _validate_skill_targets(codex_skill_dirs)
    if claude_root is not None:
        claude_root = validate_codex_home_target(claude_root, repo_root, label="Claude")
        if any(_paths_overlap(claude_root, other) for other in (default_plugin_root, default_codex_root, default_dsh_root)):
            raise ValueError("Claude 目录不能与其他客户端配置目录相互包含")
        if not args.no_claude_skill:
            _validate_skill_targets([claude_root / "skills" / name for name in skill_names])
    if dsh_root is not None:
        dsh_root = validate_codex_home_target(dsh_root, repo_root, label="DSH")
        if any(_paths_overlap(dsh_root, other) for other in (default_plugin_root, default_codex_root, default_claude_root)):
            raise ValueError("DSH 目录不能与其他客户端配置目录相互包含")
        if not args.no_dsh_skill:
            _validate_skill_targets([dsh_root / "skills" / name for name in skill_names])

    targets = [*(path for path in (target_plugin_dir, codex_root, claude_root, dsh_root) if path is not None), *codex_skill_dirs]
    for index, left in enumerate(targets):
        for right in targets[index + 1:]:
            if left == codex_root and right in codex_skill_dirs:
                continue  # Codex 自带的托管技能目录是明确约定的从属资产。
            if left == right or left in right.parents or right in left.parents:
                raise ValueError("不同客户端的安装目标不能相互包含")

    agy_zotero_change = None
    if agy_config_root is not None:
        mcp_path = agy_config_root / "mcp_config.json"
        if mcp_path in {codex_root, *codex_skill_dirs}:
            raise ValueError(f"反重力 Zotero 配置文件与 Codex 目标目录冲突: {mcp_path}")
        agy_zotero_change = _plan_user_zotero(agy_config_root, zotero_exe)

    agy_py_cmd = detect_hook_python_command(antigravity=True) if target_plugin_dir is not None else None
    py_cmd = (
        detect_hook_python_command(antigravity=False)
        if ((codex_root is not None and not args.no_codex_hooks) or (claude_root is not None and not args.no_claude_hooks))
        else agy_py_cmd
    )

    install_notices: List[str] = []
    agy_plan: Optional[AntigravitySyncPlan] = None
    if target_plugin_dir is not None:
        agy_hooks = _agy_hooks_bytes((template_dir / "hooks.json").read_bytes(), agy_py_cmd or "")
        raw_agy_rules = _decode_utf8(
            template_dir / "rules" / "AGENTS.md",
            (template_dir / "rules" / "AGENTS.md").read_bytes(),
        )
        agy_rules_bytes = render_rules_for_client(raw_agy_rules, "antigravity").encode("utf-8")
        agy_model_changes: List[FileChange] = []
        if target_plugin_dir == (default_config_root / "plugins" / "user-guard").resolve() and not args.no_model_config:
            agy_model_changes = _plan_agy_model(
                default_config_root.parent, dry_run=args.dry_run, overwrite=args.sync_model_defaults,
                repo_root=repo_root,
            )
        agy_plan = AntigravitySyncPlan(
            target_plugin_dir=target_plugin_dir,
            template_dir=template_dir,
            hooks_bytes=agy_hooks,
            rules_bytes=agy_rules_bytes,
            zotero_change=agy_zotero_change,
            model_changes=agy_model_changes,
        )

    codex_plan: Optional[CodexSyncPlan] = None
    if install_cx:
        codex_config_change = None
        codex_hooks_plan = None
        if codex_root is not None:
            _validate_path(codex_root / "config.toml", directory=False)
            codex_config_change = _plan_codex_config(
                codex_root, include_sandbox=not args.no_sandbox_config, include_model=not args.no_model_config,
                overwrite_model=args.sync_model_defaults, zotero_exe=zotero_exe, repo_root=repo_root,
                notices=install_notices,
            )
            if not args.no_codex_hooks:
                codex_hooks_plan = _plan_codex_hooks(
                    codex_root / "hooks.json", codex_template_dir / "hooks.json", py_cmd or "",
                    args.codex_handoff_mode, args.codex_handoff_compactions, repo_root=repo_root,
                    config_bytes=codex_config_change.content if codex_config_change is not None else None,
                )
            _validate_codex_assets(codex_root, codex_template_dir, args, codex_hooks_plan)
        codex_plan = CodexSyncPlan(
            codex_root=codex_root,
            codex_template_dir=codex_template_dir,
            template_dir=template_dir,
            full_sync=full_codex_sync,
            skill_dirs=codex_skill_dirs,
            rules_change=(_plan_global_rules(template_dir / "rules/AGENTS.md", codex_root / "AGENTS.md", "codex")
                          if codex_root is not None and not args.no_codex_rules else None),
            sync_agents=not args.no_codex_agents,
            hooks_plan=codex_hooks_plan,
            config_change=codex_config_change,
        )

    claude_plan: Optional[ClaudeSyncPlan] = None
    if claude_root is not None:
        claude_settings_plan = _plan_claude_settings(
            claude_root / "settings.json", claude_template_dir / "hooks.json", py_cmd or "", args.claude_handoff_mode,
            args.claude_handoff_compactions, include_hooks=not args.no_claude_hooks,
            include_model=not args.no_model_config, overwrite_model=args.sync_model_defaults,
            repo_root=repo_root,
        )
        _validate_claude_assets(repo_root, claude_root, args)
        claude_plan = ClaudeSyncPlan(
            claude_root=claude_root,
            claude_template_dir=claude_template_dir,
            template_dir=template_dir,
            skill_names=skill_names,
            sync_skills=not args.no_claude_skill,
            rules_change=(_plan_global_rules(template_dir / "rules/AGENTS.md", claude_root / "CLAUDE.md", "claude")
                          if not args.no_claude_rules else None),
            sync_agents=not args.no_claude_agents,
            sync_hooks=not args.no_claude_hooks,
            with_cc_router=bool(args.with_cc_router),
            settings_plan=claude_settings_plan,
        )

    dsh_plan: Optional[DshSyncPlan] = None
    if dsh_root is not None:
        dsh_plan = DshSyncPlan(
            dsh_root=dsh_root,
            template_dir=template_dir,
            skill_names=skill_names,
            rules_change=(_plan_global_rules(template_dir / "rules/AGENTS.md", dsh_root / "AGENTS.md", "dsh")
                          if not args.no_dsh_rules else None),
            sync_skills=not args.no_dsh_skill,
        )

    ccswitch_admin = None
    if retire_ccswitch:
        _validate_path(ccswitch_db, directory=False)
        ccswitch_admin = _load_ccswitch_admin(repo_root)
        # 先只读验证 schema，再写入客户端资产；预演不备份、不改库。
        ccswitch_admin.retire_prompts_and_skills(ccswitch_db, purge=args.purge_ccswitch_legacy, dry_run=True)

    return InstallPlan(
        repo_root=repo_root,
        template_dir=template_dir,
        py_cmd=py_cmd,
        antigravity=agy_plan,
        codex=codex_plan,
        claude=claude_plan,
        dsh=dsh_plan,
        retire_ccswitch=retire_ccswitch,
        ccswitch_db=ccswitch_db if retire_ccswitch else None,
        purge_ccswitch_legacy=bool(args.purge_ccswitch_legacy),
        ccswitch_admin=ccswitch_admin,
        ccswitch_sandbox_skipped=bool((args.disable_ccswitch_prompts or args.purge_ccswitch_legacy) and not retire_ccswitch),
        notices=install_notices,
    )


# 九、双环境扩展：精确卸载 (--uninstall)、云端技能单源导出 (--export-cloud-skills) 与交接包核验合入 (--verify-handoff / --apply-handoff)

CLOUD_GEMINI_SKILL_NAMES: Tuple[str, ...] = (
    "cae-axioms",
    "cae-harness",
    "cae-writing",
    "fleet-evolve",
    "cfd-sciml-research-dossier",
)


def _has_managed_rules_signature(normalized_text: str) -> bool:
    """确认规则文件确实包含受管 R0-R9 标准头段签名，防止误删恰巧含有同名章节标题的用户手写规则文件。"""
    return bool(
        re.search(r"(?m)^- \*\*R0\. (?:单源职责与机械守卫|内容归属、机械守卫与整篇重写|内容归属与整篇重写"
                  r"|文件精简与整篇重写原则|文件最少与整篇重构原则|文件最少原则)\*\*", normalized_text)
        and re.search(r"(?m)^- \*\*R5\. 防无声放大(?:审查)?\*\*", normalized_text)
    )


def _uninstall_global_rules(rules_path: Path, label: str, dry_run: bool) -> bool:
    """精确剥离受管规则区（支持显式 user-guard:managed 围栏与旧版无围栏头段），完整还原前置与后置自定义内容。"""
    _validate_path(rules_path, directory=False)
    original = _read_optional_bytes(rules_path)
    if original is None:
        return False
    raw_text = _decode_utf8(rules_path, original)
    existing = raw_text
    eol = "\r\n" if "\r\n" in existing else "\n"
    span = _find_managed_rules_fence_span(existing, allow_truncated_header=False)
    if span is not None:
        start_idx, end_idx = span
        restored = existing[:start_idx] + existing[end_idx:].removeprefix(_preserved_rules_header(eol))
    else:
        analysis = _inspect_rules_sections(existing)
        if not (analysis.standard_env_seen and _is_legacy_managed_rules_prefix(existing[:analysis.tail_start])):
            print(f"[*] {label} 规则文件 {rules_path} 未包含受管标准头段，保持原样。")
            return False
        tail = existing[analysis.tail_start :].strip() if analysis.tail_start is not None else ""
        if tail.startswith(_PRESERVED_CUSTOM_RULES_HEADING):
            tail = tail[len(_PRESERVED_CUSTOM_RULES_HEADING) :].lstrip("\r\n").strip()
        restored = tail + eol if tail else ""
    if not restored:
        if dry_run:
            print(f"[Dry-Run UNINSTALL] 将移除纯受管规则文件: {rules_path}")
        else:
            rules_path.unlink()
            print(f"[-] 已移除纯受管规则文件: {rules_path}")
        return True
    if dry_run:
        print(f"[Dry-Run UNINSTALL] 将剥离 {rules_path} 受管规则区并保留自定义规则")
    else:
        content = (UTF8_BOM if original.startswith(UTF8_BOM) else b"") + restored.encode("utf-8")
        _atomic_write(FileChange(rules_path, original, content))
        print(f"[-] 已剥离 {label} 受管规则区并完整还原自定义规则: {rules_path}")
    return True


def _only_private_plugin_profile(root: Path) -> bool:
    current = root
    for name in ("skills", "cae-harness", "fleet_profile.local.json"):
        if not current.is_dir() or list(current.iterdir()) != [current / name]:
            return False
        current = current / name
        _validate_path(current, directory=name != "fleet_profile.local.json")
    return current.is_file()


def _remove_dir_preserving_local_profile(
    target_dir: Path, label: str, dry_run: bool, *, local_rel: str = "fleet_profile.local.json",
) -> bool:
    """移除托管目录树；若其中包含非符号链接的用户私有 fleet_profile.local.json 则仅保留该文件。"""
    if not os.path.lexists(target_dir):
        return False
    _validate_path(target_dir, directory=True)
    _validate_tree_links(target_dir)
    local_fp = target_dir / local_rel
    if not os.path.lexists(local_fp):
        return _remove_validated_dir_tree(target_dir, label, dry_run)
    _validate_path(local_fp, directory=False)
    if not local_fp.is_file():
        return _remove_validated_dir_tree(target_dir, label, dry_run)
    if dry_run:
        print(f"[Dry-Run UNINSTALL] 将移除 {label}（保留私有 {local_rel}）: {target_dir}")
        return True
    protected_ancestors = {local_fp.resolve(), *(p.resolve() for p in local_fp.parents)}
    for walk_root, dir_names, file_names in os.walk(target_dir, topdown=False, followlinks=False):
        w_root = Path(walk_root)
        for fn in file_names:
            fp = w_root / fn
            if fp.resolve() == local_fp.resolve():
                continue
            with contextlib.suppress(OSError):
                os.chmod(fp, stat.S_IWRITE | stat.S_IREAD)
            fp.unlink(missing_ok=True)
        for dn in dir_names:
            dp = w_root / dn
            if dp.resolve() in protected_ancestors:
                continue
            with contextlib.suppress(OSError):
                os.chmod(dp, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            shutil.rmtree(dp, ignore_errors=True)
    print(f"[-] 已移除 {label} 受管文件并保留私有 {local_fp}")
    return True


def _remove_validated_dir_tree(target_dir: Path, label: str, dry_run: bool) -> bool:
    if not os.path.lexists(target_dir):
        return False
    _validate_path(target_dir, directory=True)
    _validate_tree_links(target_dir)
    if dry_run:
        print(f"[Dry-Run UNINSTALL] 将移除 {label}: {target_dir}")
        return True
    for walk_root, dir_names, file_names in os.walk(target_dir, topdown=False, followlinks=False):
        w_root = Path(walk_root)
        for fn in file_names:
            with contextlib.suppress(OSError):
                os.chmod(w_root / fn, stat.S_IWRITE | stat.S_IREAD)
        for dn in dir_names:
            with contextlib.suppress(OSError):
                os.chmod(w_root / dn, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
    with contextlib.suppress(OSError):
        os.chmod(target_dir, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
    shutil.rmtree(target_dir)
    print(f"[-] 已移除 {label}: {target_dir}")
    return True


def _hook_cmd_references_managed_script(hook_obj: Dict[str, Any], hooks_dir: Path, managed_names: Set[str]) -> bool:
    """即使宿主 Python 解释器路径已迁移（如旧虚拟环境），只要钩子命令明确执行 <client_root>/hooks/ 下的受管脚本即识别为受管钩子。"""
    cmd = str(hook_obj.get("command") or "").strip()
    if not cmd:
        return False
    tokens = _codex_hook_tokens({"command": cmd})
    for tok in tokens[1:]:
        if tok.startswith("-"):
            continue
        if tok.lower().endswith(".py"):
            cand = Path(tok).expanduser()
            return cand.name in managed_names and any(_same_nonlink_path(cand, hooks_dir / sname) for sname in managed_names if cand.name == sname)
    for h_var in {hooks_dir, hooks_dir.resolve()}:
        norm_hooks_dir = str(h_var).replace("\\", "/").rstrip("/").lower()
        norm_cmd = cmd.replace("\\", "/").lower()
        if any(f"{norm_hooks_dir}/{sname}".lower() in norm_cmd for sname in managed_names):
            return True
    return False


def _remove_owned_hook_libs(lib_dir: Path, names: Tuple[str, ...], dry_run: bool) -> None:
    _validate_path(lib_dir, directory=True)
    if not lib_dir.is_dir():
        return
    for name in names:
        path = _validate_path(lib_dir / name, directory=False)
        if path.is_file() and not dry_run:
            path.unlink()
    if not dry_run and not any(lib_dir.iterdir()):
        lib_dir.chmod(lib_dir.stat().st_mode | stat.S_IWUSR)
        lib_dir.rmdir()


def _uninstall_codex_hooks_and_scripts(codex_root: Path, dry_run: bool) -> None:
    hooks_path = codex_root / "hooks.json"
    hooks_dir = codex_root / "hooks"
    managed_script_set = set(_codex_hook_script_names()) | set(CLAUDE_RETIRED_SCRIPTS)
    _validate_path(hooks_path, directory=False)
    raw_hooks = _read_optional_bytes(hooks_path)
    remaining_custom_cmds: List[str] = []
    if raw_hooks is not None:
        doc = _read_json_object(hooks_path, raw_hooks)
        events = doc.get("hooks")
        if isinstance(events, dict):
            candidates = _hook_python_candidates()
            changed = False
            for event in list(events.keys()):
                groups = events.get(event)
                if not isinstance(groups, list):
                    continue
                new_groups = []
                for grp in groups:
                    if not isinstance(grp, dict) or not isinstance(grp.get("hooks"), list):
                        new_groups.append(grp)
                        continue
                    kept = []
                    for h in grp["hooks"]:
                        m = _codex_managed_hook(h, codex_root, candidates) if isinstance(h, dict) else None
                        is_managed = (
                            (m is not None and m.kind != "custom")
                            or (isinstance(h, dict) and _hook_cmd_references_managed_script(h, hooks_dir, managed_script_set))
                        )
                        if is_managed:
                            changed = True
                        else:
                            kept.append(h)
                            if isinstance(h, dict) and h.get("command"):
                                remaining_custom_cmds.append(str(h["command"]))
                    if kept:
                        new_groups.append({**grp, "hooks": kept})
                    elif not grp["hooks"]:
                        new_groups.append(grp)
                    else:
                        changed = True
                if new_groups:
                    events[event] = new_groups
                else:
                    events.pop(event, None)
                    changed = True
            if changed:
                if not events and set(doc.keys()) <= {"hooks"}:
                    if dry_run:
                        print(f"[Dry-Run UNINSTALL] 将移除已无自定义条目的 {hooks_path}")
                    else:
                        hooks_path.unlink()
                        print(f"[-] 已移除空的 Codex 钩子注册表: {hooks_path}")
                else:
                    content = _preserve_text_format(_json_bytes(doc), raw_hooks)
                    _apply_file_change(FileChange(hooks_path, raw_hooks, content), dry_run)
                    if not dry_run:
                        print(f"[-] 已从 {hooks_path} 移除受管钩子并保留用户自定义钩子")

    if os.path.lexists(hooks_dir):
        _validate_path(hooks_dir, directory=True)
        joined_custom = "\n".join(remaining_custom_cmds)
        still_uses_lib = False
        for name in sorted(managed_script_set):
            if name in joined_custom:
                still_uses_lib = True
                continue
            fp = _validate_path(hooks_dir / name, directory=False)
            if fp.is_file():
                if dry_run:
                    print(f"[Dry-Run UNINSTALL] 将移除 Codex 钩子脚本: {fp}")
                else:
                    fp.unlink()
        if not still_uses_lib and "_lib" not in joined_custom:
            _remove_owned_hook_libs(hooks_dir / "_lib", CODEX_HOOK_LIB_FILES, dry_run)
        _remove_validated_dir_tree(hooks_dir / "__pycache__", "Codex 钩子缓存", dry_run)
        policy_fp = hooks_dir / "state" / "handoff" / "policy.json"
        if os.path.lexists(policy_fp):
            _validate_path(policy_fp, directory=False)
            if dry_run:
                print(f"[Dry-Run UNINSTALL] 将移除 Codex 交接策略文件: {policy_fp}")
            elif policy_fp.is_file():
                policy_fp.unlink()
        if not remaining_custom_cmds:
            _remove_validated_dir_tree(hooks_dir / "state", "Codex 钩子运行态目录", dry_run)
            _remove_validated_dir_tree(hooks_dir / "logs", "Codex 钩子日志目录", dry_run)
        else:
            _remove_validated_dir_tree(hooks_dir / "state" / "action_grants", "Codex 会话操作授权", dry_run)


def _uninstall_claude_router_managed_files(claude_root: Path, repo_root: Path, dry_run: bool) -> None:
    """清理 Claude 本地路由器受管模板脚本；若 router.json 与示例模板完全相同则一并清理，若用户已修改配置则严格保留。"""
    router_dir = claude_root / "router"
    if not os.path.lexists(router_dir):
        return
    _validate_path(router_dir, directory=True)
    tpl_router_dir = repo_root / "template" / "claude" / "router"
    managed_router_files = sorted(
        {p.name for p in tpl_router_dir.iterdir() if p.is_file() and p.name != "router.json"}
        | {"uguard_core.py", "router.py", "ccswitch_admin.py", "claude-cc.sh", "claude-cc.ps1", "claude-cc.cmd", "router.example.json", "README.md"}
    ) if tpl_router_dir.is_dir() else [
        "uguard_core.py", "router.py", "ccswitch_admin.py", "claude-cc.sh", "claude-cc.ps1", "claude-cc.cmd", "router.example.json", "README.md"
    ]
    rjson = _validate_path(router_dir / "router.json", directory=False)
    if rjson.is_file():
        is_default_cfg = False
        with contextlib.suppress(OSError, ValueError):
            cur_doc = json.loads(rjson.read_text("utf-8"))
            for ex_name in ("router.windows.json", "router.wsl.json", "router.example.json"):
                ex_p = tpl_router_dir / ex_name
                if ex_p.is_file() and cur_doc == json.loads(ex_p.read_text("utf-8")):
                    is_default_cfg = True
                    break
        if is_default_cfg:
            if dry_run:
                print(f"[Dry-Run UNINSTALL] 将移除未修改的默认路由器配置: {rjson}")
            else:
                rjson.unlink()
    for rname in managed_router_files:
        rfp = _validate_path(router_dir / rname, directory=False)
        if rfp.is_file():
            if dry_run:
                print(f"[Dry-Run UNINSTALL] 将移除 Claude 路由器受管文件: {rfp}")
            else:
                rfp.unlink()
    _remove_validated_dir_tree(router_dir / "__pycache__", "Claude 路由器缓存", dry_run)
    if not dry_run and router_dir.is_dir() and not any(router_dir.iterdir()):
        router_dir.chmod(router_dir.stat().st_mode | stat.S_IWUSR)
        router_dir.rmdir()
        print(f"[-] 已移除空的 Claude 本地路由器目录: {router_dir}")


def _uninstall_claude_hooks_and_scripts(claude_root: Path, repo_root: Path, *, with_cc_router: bool, dry_run: bool) -> None:
    settings_path = claude_root / "settings.json"
    hooks_dir = claude_root / "hooks"
    managed_script_set = set(_claude_hook_script_names()) | set(CLAUDE_RETIRED_SCRIPTS) | {"ccswitch_admin.py"}
    _validate_path(settings_path, directory=False)
    raw_settings = _read_optional_bytes(settings_path)
    remaining_custom_cmds: List[str] = []
    if raw_settings is not None:
        doc = _read_json_object(settings_path, raw_settings)
        events = doc.get("hooks")
        if isinstance(events, dict):
            changed = False
            for event in list(events.keys()):
                groups = events.get(event)
                if not isinstance(groups, list):
                    continue
                new_groups = []
                for grp in groups:
                    if not isinstance(grp, dict) or not isinstance(grp.get("hooks"), list):
                        new_groups.append(grp)
                        continue
                    kept = []
                    for h in grp["hooks"]:
                        is_managed = isinstance(h, dict) and (
                            _claude_managed_script(h, claude_root.resolve()) is not None
                            or _hook_cmd_references_managed_script(h, hooks_dir, managed_script_set)
                        )
                        if is_managed:
                            changed = True
                        else:
                            kept.append(h)
                            if isinstance(h, dict) and h.get("command"):
                                remaining_custom_cmds.append(str(h["command"]))
                    if kept:
                        new_groups.append({**grp, "hooks": kept})
                    elif not grp["hooks"]:
                        new_groups.append(grp)
                    else:
                        changed = True
                if new_groups:
                    events[event] = new_groups
                else:
                    events.pop(event, None)
                    changed = True
            if changed:
                if not events:
                    doc.pop("hooks", None)
                content = _preserve_text_format(_json_bytes(doc), raw_settings)
                _apply_file_change(FileChange(settings_path, raw_settings, content), dry_run)
                if not dry_run:
                    print(f"[-] 已从 {settings_path} 剥离受管钩子并完整保留用户其余设置")

    if os.path.lexists(hooks_dir):
        _validate_path(hooks_dir, directory=True)
        joined_custom = "\n".join(remaining_custom_cmds)
        still_uses_lib = False
        for name in sorted(managed_script_set):
            if name in joined_custom:
                still_uses_lib = True
                continue
            fp = _validate_path(hooks_dir / name, directory=False)
            if fp.is_file():
                if dry_run:
                    print(f"[Dry-Run UNINSTALL] 将移除 Claude 钩子脚本: {fp}")
                else:
                    fp.unlink()
        if not still_uses_lib and "_lib" not in joined_custom:
            _remove_owned_hook_libs(hooks_dir / "_lib", HOOK_LIB_FILES, dry_run)
        _remove_validated_dir_tree(hooks_dir / "__pycache__", "Claude 钩子缓存", dry_run)
        policy_fp = hooks_dir / "state" / "handoff" / "policy.json"
        if os.path.lexists(policy_fp):
            _validate_path(policy_fp, directory=False)
            if dry_run:
                print(f"[Dry-Run UNINSTALL] 将移除 Claude 交接策略文件: {policy_fp}")
            elif policy_fp.is_file():
                policy_fp.unlink()
        if not remaining_custom_cmds:
            _remove_validated_dir_tree(hooks_dir / "state", "Claude 钩子运行态目录", dry_run)
            _remove_validated_dir_tree(hooks_dir / "logs", "Claude 钩子日志目录", dry_run)
    if with_cc_router or os.path.lexists(claude_root / "router" / "router.py"):
        _uninstall_claude_router_managed_files(claude_root, repo_root, dry_run)


def _assert_not_inside_repo(target: Path, repo_root: Path, flag_label: str) -> None:
    resolved_target = target.resolve()
    resolved_repo = repo_root.resolve()
    if resolved_target == resolved_repo or resolved_repo in resolved_target.parents or resolved_target in resolved_repo.parents:
        raise ValueError(f"{flag_label} 不能指向配置源码仓库或其祖先/子目录: {target}")


def uninstall_managed_assets(
    *,
    repo_root: Path,
    args: argparse.Namespace,
    uninstall_ag: bool,
    uninstall_cx: bool,
    uninstall_cl: bool,
    uninstall_dsh: bool,
) -> Dict[str, Any]:
    """对选中客户端执行精确卸载：强制校验目标路径边界与受管指纹，绝不触碰用户自定义配置、router.json、.system 技能、MCP 服务与 SQLite 数据库。"""
    selection = dict(uninstall_ag=uninstall_ag, uninstall_cx=uninstall_cx, uninstall_cl=uninstall_cl,
                     uninstall_dsh=uninstall_dsh)
    if not args.dry_run:
        with contextlib.redirect_stdout(io.StringIO()):
            _uninstall_selected(repo_root, args, dry_run=True, **selection)
    return _uninstall_selected(repo_root, args, dry_run=args.dry_run, **selection)


def _uninstall_selected(repo_root: Path, args: argparse.Namespace, *, dry_run: bool,
                        uninstall_ag: bool, uninstall_cx: bool, uninstall_cl: bool, uninstall_dsh: bool) -> Dict[str, Any]:
    template_dir = repo_root / "template" / "user-guard"
    managed_skills = sorted(set(_managed_skill_names(template_dir)) | set(UPSTREAM_ONLY_SKILLS))
    managed_agent_stems = ("readonly-auditor", "readonly-collaborator", "readonly-reader")
    removed_targets: List[str] = []

    if uninstall_ag:
        print("[*] Antigravity 卸载预演" if dry_run else "[*] Antigravity 开始卸载")
        ag_dir = (
            Path(args.target_dir).expanduser().absolute()
            if args.target_dir
            else (Path.home() / ".gemini" / "config" / "plugins" / "user-guard").absolute()
        )
        validate_install_target(ag_dir, repo_root)
        if os.path.lexists(ag_dir):
            _validate_path(ag_dir, directory=True)
            pj_path = ag_dir / "plugin.json"
            is_user_guard_dir = False
            if pj_path.is_file() and not _is_link_or_junction(pj_path):
                with contextlib.suppress(OSError, ValueError):
                    parsed_pj = json.loads(pj_path.read_text(encoding="utf-8"))
                    is_user_guard_dir = isinstance(parsed_pj, dict) and parsed_pj.get("name") == "user-guard"
            if not is_user_guard_dir and not _only_private_plugin_profile(ag_dir):
                raise ValueError(f"拒绝卸载非 user-guard 插件目录（缺少有效 user-guard plugin.json 指纹）: {ag_dir}")
            if is_user_guard_dir and _remove_dir_preserving_local_profile(
                ag_dir, "反重力 user-guard 插件目录", dry_run,
                local_rel="skills/cae-harness/fleet_profile.local.json",
            ):
                removed_targets.append(str(ag_dir))
        print("[*] Antigravity 预演完成" if dry_run else "[*] Antigravity 卸载完成")

    if uninstall_cx:
        print("[*] Codex 卸载预演" if dry_run else "[*] Codex 开始卸载")
        if args.codex_skills_dir:
            cx_skills_root = Path(args.codex_skills_dir).expanduser().absolute()
            validate_codex_home_target(cx_skills_root, repo_root, label="--codex-skills-dir")
            for sk in managed_skills:
                remover = _remove_dir_preserving_local_profile if sk == "cae-harness" else _remove_validated_dir_tree
                if remover(cx_skills_root / sk, f"Codex 托管技能 {sk}", dry_run):
                    removed_targets.append(str(cx_skills_root / sk))
        else:
            cx_env = os.environ.get("CODEX_HOME", "").strip()
            cx_root = (
                Path(args.codex_home).expanduser().absolute()
                if args.codex_home
                else (Path(cx_env).expanduser().absolute() if cx_env else (Path.home() / ".codex").absolute())
            )
            validate_codex_home_target(cx_root, repo_root)
            if os.path.lexists(cx_root):
                _validate_path(cx_root, directory=True)
                for sk in managed_skills:
                    remover = _remove_dir_preserving_local_profile if sk == "cae-harness" else _remove_validated_dir_tree
                    if remover(cx_root / "skills" / sk, f"Codex 托管技能 {sk}", dry_run):
                        removed_targets.append(str(cx_root / "skills" / sk))
                if not args.no_codex_agents and (cx_root / "agents").is_dir():
                    _validate_path(cx_root / "agents", directory=True)
                    for stem in managed_agent_stems:
                        ag_f = _validate_path(cx_root / "agents" / f"{stem}.toml", directory=False)
                        if ag_f.is_file():
                            if not dry_run:
                                ag_f.unlink()
                            removed_targets.append(str(ag_f))
                if not args.no_codex_hooks:
                    _uninstall_codex_hooks_and_scripts(cx_root, dry_run=dry_run)
                if not args.no_codex_rules:
                    if _uninstall_global_rules(cx_root / "AGENTS.md", "Codex", dry_run=dry_run):
                        removed_targets.append(str(cx_root / "AGENTS.md"))

        print("[*] Codex 预演完成" if dry_run else "[*] Codex 卸载完成")
    if uninstall_cl:
        print("[*] Claude 卸载预演" if dry_run else "[*] Claude 开始卸载")
        cl_env = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
        cl_root = (
            Path(args.claude_home).expanduser().absolute()
            if args.claude_home
            else (Path(cl_env).expanduser().absolute() if cl_env else (Path.home() / ".claude").absolute())
        )
        validate_codex_home_target(cl_root, repo_root, label="--claude-home")
        if os.path.lexists(cl_root):
            _validate_path(cl_root, directory=True)
            if not args.no_claude_skill:
                for sk in managed_skills:
                    remover = _remove_dir_preserving_local_profile if sk == "cae-harness" else _remove_validated_dir_tree
                    if remover(cl_root / "skills" / sk, f"Claude 托管技能 {sk}", dry_run):
                        removed_targets.append(str(cl_root / "skills" / sk))
            if not args.no_claude_agents and (cl_root / "agents").is_dir():
                _validate_path(cl_root / "agents", directory=True)
                for stem in managed_agent_stems:
                    ag_f = _validate_path(cl_root / "agents" / f"{stem}.md", directory=False)
                    if ag_f.is_file():
                        if not dry_run:
                            ag_f.unlink()
                        removed_targets.append(str(ag_f))
            if not args.no_claude_hooks:
                _uninstall_claude_hooks_and_scripts(cl_root, repo_root, with_cc_router=bool(args.with_cc_router), dry_run=dry_run)
            if not args.no_claude_rules:
                if _uninstall_global_rules(cl_root / "CLAUDE.md", "Claude", dry_run=dry_run):
                    removed_targets.append(str(cl_root / "CLAUDE.md"))

        print("[*] Claude 预演完成" if dry_run else "[*] Claude 卸载完成")
    if uninstall_dsh:
        print("[*] DSH 卸载预演" if dry_run else "[*] DSH 开始卸载")
        dsh_env = os.environ.get("DSH_HOME", "").strip()
        dsh_root = (
            Path(args.dsh_home).expanduser().absolute()
            if args.dsh_home
            else (Path(dsh_env).expanduser().absolute() if dsh_env else (Path.home() / ".dsh").absolute())
        )
        validate_codex_home_target(dsh_root, repo_root, label="--dsh-home")
        if os.path.lexists(dsh_root):
            _validate_path(dsh_root, directory=True)
            if not args.no_dsh_skill:
                for sk in managed_skills:
                    remover = _remove_dir_preserving_local_profile if sk == "cae-harness" else _remove_validated_dir_tree
                    if remover(dsh_root / "skills" / sk, f"DSH 托管技能 {sk}", dry_run):
                        removed_targets.append(str(dsh_root / "skills" / sk))
            if not args.no_dsh_rules:
                if _uninstall_global_rules(dsh_root / "AGENTS.md", "DeepSeek Harness", dry_run=dry_run):
                    removed_targets.append(str(dsh_root / "AGENTS.md"))
        print("[*] DSH 预演完成" if dry_run else "[*] DSH 卸载完成")

    return {"status": "ok", "dry_run": dry_run, "touched": removed_targets}


def export_cloud_skills(repo_root: Path, export_dir: Path, *, dry_run: bool = False) -> Dict[str, Any]:
    """从 template/user-guard 与 template/cloud-gemini 同源导出五项 Gemini 云端技能（自动封装 .lean.txt 并保护私有 layer3-*.md）。"""
    src_ug = _validate_path(repo_root / "template" / "user-guard", directory=True)
    src_cg = _validate_path(repo_root / "template" / "cloud-gemini", directory=True)
    if not src_cg.is_dir():
        raise ValueError(f"找不到云端技能覆盖层目录: {src_cg}")
    dst_root = Path(export_dir).expanduser().absolute()
    _validate_path(dst_root, directory=True)
    _assert_not_inside_repo(dst_root, repo_root, "--export-cloud-skills")
    resolved_dst = dst_root.resolve()
    home_res = Path.home().resolve()
    if resolved_dst == home_res or resolved_dst in home_res.parents:
        raise ValueError(f"--export-cloud-skills 输出目录不能直接指向用户主目录或其上级系统目录: {dst_root}")
    protected_client_dirs = [home_res / ".gemini", home_res / ".codex", home_res / ".claude", home_res / ".dsh"]
    for env_key in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "DSH_HOME"):
        env_val = (os.environ.get(env_key) or "").strip()
        if env_val:
            protected_client_dirs.append(Path(env_val).expanduser())
    for client_cfg in protected_client_dirs:
        cfg_res = client_cfg.resolve()
        if resolved_dst == cfg_res or cfg_res in resolved_dst.parents or resolved_dst in cfg_res.parents:
            raise ValueError(f"--export-cloud-skills 输出目录不能直接指向本机客户端配置目录或其上下级目录: {dst_root}")

    plugin_ver = _read_json_object(src_ug / "plugin.json", (src_ug / "plugin.json").read_bytes()).get("version")
    core_src = src_ug / "hooks" / "_lib" / "uguard_core.py"
    core_bytes = _validate_path(core_src, directory=False, allow_hardlinks=True).read_bytes()

    file_plan: Dict[str, bytes] = {}

    def stage_file(skill: str, rel_inside: str, data: bytes) -> None:
        norm = data.replace(b"\r\n", b"\n")
        file_plan[f"{skill}/{rel_inside}"] = norm

    # 1. cae-axioms
    retired_axiom_refs = {"layer1-logic-epistemology.md", "layer1_5-math-computation.md", "layer2-domain-audit.md"}
    ax_src = src_ug / "skills" / "cae-axioms"
    for ref_f in sorted((ax_src / "references").glob("*.md")):
        if ref_f.name not in retired_axiom_refs:
            stage_file("cae-axioms", f"references/{ref_f.name}", ref_f.read_bytes())
    stage_file("cae-axioms", "scripts/axiom_gate.py", (ax_src / "scripts" / "axiom_gate.py").read_bytes())
    stage_file("cae-axioms", "scripts/axiom_kernel.py", (ax_src / "scripts" / "axiom_kernel.py").read_bytes())
    stage_file(
        "cae-axioms",
        "scripts/restore_lean_files.py",
        (src_cg / "cae-axioms" / "scripts" / "restore_lean_files.py").read_bytes(),
    )
    lean_manifest: Dict[str, str] = {}
    for sub_f in sorted((ax_src / "scripts" / "_axiom_lib").iterdir()):
        if sub_f.is_file() and sub_f.suffix == ".py":
            stage_file("cae-axioms", f"scripts/_axiom_lib/{sub_f.name}", sub_f.read_bytes())
        elif sub_f.is_file() and sub_f.suffix == ".lean":
            raw_l = sub_f.read_bytes().replace(b"\r\n", b"\n")
            stage_file("cae-axioms", f"scripts/_axiom_lib/{sub_f.name}.txt", raw_l)
            lean_manifest[f"scripts/_axiom_lib/{sub_f.name}"] = hashlib.sha256(raw_l).hexdigest()
    stage_file("cae-axioms", "scripts/_axiom_lib/uguard_core.py", core_bytes)
    for lean_f in sorted((ax_src / "lean").glob("*.lean")):
        raw_l = lean_f.read_bytes().replace(b"\r\n", b"\n")
        stage_file("cae-axioms", f"lean/{lean_f.name}.txt", raw_l)
        lean_manifest[f"lean/{lean_f.name}"] = hashlib.sha256(raw_l).hexdigest()
    stage_file(
        "cae-axioms",
        "lean_sha256_manifest.json",
        (json.dumps(lean_manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    stage_file("cae-axioms", "SKILL.md", (src_cg / "cae-axioms" / "SKILL.md").read_bytes())

    # 2. cae-harness
    ha_src = src_ug / "skills" / "cae-harness"
    stage_file("cae-harness", "fleet_profile.json", (ha_src / "fleet_profile.json").read_bytes())
    for top_py in sorted((ha_src / "scripts").glob("*.py")):
        stage_file("cae-harness", f"scripts/{top_py.name}", top_py.read_bytes())
    for sub_py in sorted((ha_src / "scripts" / "_harness").glob("*.py")):
        stage_file("cae-harness", f"scripts/_harness/{sub_py.name}", sub_py.read_bytes())
    stage_file("cae-harness", "scripts/_harness/uguard_core.py", core_bytes)
    for ref_f in sorted((src_cg / "cae-harness" / "references").glob("*.md")):
        stage_file("cae-harness", f"references/{ref_f.name}", ref_f.read_bytes())
    stage_file("cae-harness", "SKILL.md", (src_cg / "cae-harness" / "SKILL.md").read_bytes())

    # 3. cae-writing
    wr_src = src_ug / "skills" / "cae-writing"
    for ref_f in sorted((wr_src / "references").glob("*.md")):
        stage_file("cae-writing", f"references/{ref_f.name}", ref_f.read_bytes())
    stage_file("cae-writing", "SKILL.md", (src_cg / "cae-writing" / "SKILL.md").read_bytes())

    # 4. fleet-evolve
    fe_src = src_ug / "skills" / "fleet-evolve"
    stage_file("fleet-evolve", "scripts/fleet_state.py", (fe_src / "scripts" / "fleet_state.py").read_bytes())
    stage_file("fleet-evolve", "scripts/uguard_core.py", core_bytes)
    stage_file("fleet-evolve", "SKILL.md", (src_cg / "fleet-evolve" / "SKILL.md").read_bytes())

    # 5. cfd-sciml-research-dossier (sync Layers 0..2 + public Layer 3B, NEVER overwrite private layer3-*.md!)
    for ref_f in sorted((ax_src / "references").glob("*.md")):
        if ref_f.name not in retired_axiom_refs:
            stage_file("cfd-sciml-research-dossier", f"references/{ref_f.name}", ref_f.read_bytes())
    stage_file(
        "cfd-sciml-research-dossier",
        "references/layer3-harness-methodology.md",
        (src_cg / "cfd-sciml-research-dossier" / "references" / "layer3-harness-methodology.md").read_bytes(),
    )
    stage_file(
        "cfd-sciml-research-dossier",
        "SKILL.md",
        (src_cg / "cfd-sciml-research-dossier" / "SKILL.md").read_bytes(),
    )

    preserved_private: List[str] = []
    dossier_ref_dst = dst_root / "cfd-sciml-research-dossier" / "references"
    if not _is_link_or_junction(dossier_ref_dst) and dossier_ref_dst.is_dir():
        for existing_ref in sorted(dossier_ref_dst.iterdir()):
            if _is_link_or_junction(existing_ref):
                raise ValueError(f"导出目录包含非法符号链接或重解析点: {existing_ref}")
            fname_cf = existing_ref.name.casefold()
            if existing_ref.is_file() and fname_cf.startswith("layer3-") and fname_cf.endswith(".md") and fname_cf != "layer3-harness-methodology.md":
                _validate_path(existing_ref, directory=False)
                preserved_private.append(existing_ref.relative_to(dst_root).as_posix())

    manifest_entries = [
        {"path": rel, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        for rel, raw in sorted(file_plan.items())
    ]
    export_manifest = {
        "schema": "cloud_gemini_skills_export_v1",
        "plugin_version": plugin_ver,
        "skills": list(CLOUD_GEMINI_SKILL_NAMES),
        "file_count": len(manifest_entries),
        "preserved_private_layer3": preserved_private,
        "files": manifest_entries,
    }

    if not dry_run:
        dst_root.mkdir(parents=True, exist_ok=True)
        for rel, raw in sorted(file_plan.items()):
            out_fp = _validate_path(dst_root / rel, directory=False)
            prev = _read_optional_bytes(out_fp)
            if prev != raw:
                _atomic_write(FileChange(out_fp, prev, raw))
            if out_fp.suffix == ".py":
                with contextlib.suppress(OSError):
                    out_fp.chmod(0o755)
        # Clean stale non-private files inside exported skill dirs (never touch preserved_private or .lean restored only when requested)
        planned_keys_cf = {k.casefold() for k in file_plan} | {k.casefold() for k in preserved_private}
        for sk in CLOUD_GEMINI_SKILL_NAMES:
            sk_dir = dst_root / sk
            if not sk_dir.is_dir():
                continue
            _validate_tree_links(sk_dir)
            for item in sorted(sk_dir.rglob("*"), reverse=True):
                rel_k = item.relative_to(dst_root).as_posix()
                if item.is_file() and rel_k.casefold() not in planned_keys_cf:
                    with contextlib.suppress(OSError):
                        os.chmod(item, stat.S_IWRITE | stat.S_IREAD)
                    item.unlink()
                elif item.is_dir() and not any(item.iterdir()):
                    item.rmdir()
        man_fp = _validate_path(dst_root / "EXPORT_MANIFEST.json", directory=False)
        man_bytes = (json.dumps(export_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        _atomic_write(FileChange(man_fp, _read_optional_bytes(man_fp), man_bytes))

    return {
        "ok": True,
        "dry_run": dry_run,
        "export_dir": str(dst_root),
        "plugin_version": plugin_ver,
        "skills": list(CLOUD_GEMINI_SKILL_NAMES),
        "file_count": len(manifest_entries),
        "preserved_private_layer3": preserved_private,
    }


def _load_cloud_handoff_guard(repo_root: Path) -> ModuleType:
    source = repo_root / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cloud_handoff_guard.py"
    _validate_path(source, directory=False, allow_hardlinks=True)
    spec = importlib.util.spec_from_file_location("_installer_cloud_handoff_guard", source)
    if spec is None or spec.loader is None:
        raise ValueError(f"无法加载 cloud_handoff_guard.py: {source}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    prev_bc = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = prev_bc
    return mod


def verify_handoff_batch(
    repo_root: Path,
    batch_dir: Path,
    *,
    installer_root: Optional[Path] = None,
    require_manifest: bool = True,
    expected_tree_sha256: str = "",
) -> Dict[str, Any]:
    """核验云端 _gemini_handoff/<批次> 目录的字节合规性、外置清单哈希与 Git 基线分叉状态（Fail-Closed）。"""
    script_repo = installer_root or Path(__file__).resolve().parent
    target_repo = _validate_path(Path(repo_root).expanduser().absolute(), directory=True)
    guard_mod = _load_cloud_handoff_guard(script_repo if (script_repo / "template").is_dir() else target_repo)
    b_path = Path(batch_dir).expanduser().absolute()
    _validate_path(b_path, directory=True)
    _, preflight_rep = guard_mod.run_preflight(
        argparse.Namespace(
            batch_dir=str(b_path),
            batch_name="",
            allow_binary=False,
            manifest_out="",
            base_commit="",
        )
    )

    manifest_candidates = [
        b_path.parent / f"{b_path.name}_MANIFEST.json",
        b_path.parent / "HANDOFF_MANIFEST.json",
    ]
    manifest_file = next((p for p in manifest_candidates if os.path.lexists(p)), None)
    manifest_verified: bool = False
    manifest_errors: List[str] = []
    if expected_tree_sha256 and expected_tree_sha256 != preflight_rep.get("batch_tree_sha256"):
        manifest_errors.append("当前批次内容与出站回执锁定的树摘要不一致")
    base_commit: Optional[str] = None

    actual_map = {
        str(row.get("rel_path") or row.get("path")): str(row["sha256"])
        for row in (preflight_rep.get("files") or [])
        if isinstance(row, dict) and (row.get("rel_path") or row.get("path")) and "sha256" in row
    }
    if not actual_map:
        manifest_errors.append("交接批次目录为空，无可校验文件")
    seen_folded_batch: Dict[str, str] = {}
    for rel_chk in sorted(actual_map):
        norm_segs = [s for s in rel_chk.replace("\\", "/").split("/") if s]
        if any(seg.rstrip(". ").casefold() in {".git", "_gemini_handoff"} or "~" in seg for seg in norm_segs):
            manifest_errors.append(f"交接批次严禁包含保留目录段或短文件名路径: {rel_chk}")
        folded_key = "/".join(norm_segs).casefold()
        if folded_key in seen_folded_batch and seen_folded_batch[folded_key] != rel_chk:
            manifest_errors.append(f"交接批次内部存在大小写冲突路径: {seen_folded_batch[folded_key]} vs {rel_chk}")
        else:
            seen_folded_batch[folded_key] = rel_chk

    if manifest_file is None:
        if require_manifest:
            manifest_errors.append(
                f"未找到外置哈希清单 ({b_path.name}_MANIFEST.json 或 HANDOFF_MANIFEST.json)，拒绝无清单盲目合入"
            )
        else:
            manifest_verified = bool(actual_map)
    elif _is_link_or_junction(manifest_file):
        manifest_errors.append(f"外置清单为符号链接: {manifest_file}")
    else:
        try:
            mdoc = json.loads(manifest_file.read_text(encoding="utf-8"))
            if not isinstance(mdoc, dict):
                raise ValueError("清单顶层必须为 JSON 对象")
            recorded_batch_name = str(mdoc.get("batch_name") or "").strip()
            if recorded_batch_name and recorded_batch_name != b_path.name:
                manifest_errors.append(
                    f"外置清单批次名 ({recorded_batch_name}) 与当前批次目录名 ({b_path.name}) 不匹配"
                )
            base_commit = str(mdoc.get("base_commit") or "").strip() or None
            if base_commit and not re.fullmatch(r"[0-9a-fA-F]{7,40}", base_commit):
                manifest_errors.append(f"外置清单 base_commit 非法: {base_commit!r}")
            raw_files = mdoc.get("files")
            expected_map: Dict[str, str] = {}
            if isinstance(raw_files, list):
                for row in raw_files:
                    if isinstance(row, dict) and (row.get("rel_path") or row.get("path")) and row.get("sha256"):
                        rk = str(row.get("rel_path") or row.get("path"))
                        if rk in expected_map:
                            manifest_errors.append(f"外置清单存在重复路径条目: {rk}")
                        expected_map[rk] = str(row["sha256"])
            elif isinstance(raw_files, dict):
                expected_map = {str(k): str(v) for k, v in raw_files.items() if str(k).strip() and str(v).strip()}
            rec_tree_sha = str(mdoc.get("batch_tree_sha256") or "").strip().lower()
            act_tree_sha = str(preflight_rep.get("batch_tree_sha256") or "").strip().lower()
            if rec_tree_sha and act_tree_sha and rec_tree_sha != act_tree_sha:
                manifest_errors.append(f"批次树摘要 batch_tree_sha256 不匹配 (expected={rec_tree_sha[:12]}, actual={act_tree_sha[:12]})")
            if not expected_map:
                manifest_errors.append("外置清单 files 列表为空，拒绝空清单校验")
            else:
                for rel_p, exp_sha in sorted(expected_map.items()):
                    act_sha = actual_map.get(rel_p)
                    if act_sha != exp_sha:
                        manifest_errors.append(f"哈希不匹配或缺失: {rel_p} (expected={exp_sha[:12]}, actual={str(act_sha)[:12]})")
                extra_in_batch = sorted(set(actual_map) - set(expected_map))
                if extra_in_batch:
                    manifest_errors.append(f"批次内含未登记文件: {', '.join(extra_in_batch[:8])}")
            manifest_verified = not manifest_errors
        except (OSError, ValueError, TypeError) as exc:
            manifest_verified = False
            manifest_errors.append(f"清单解析失败: {exc}")

    git_diverged_files: List[str] = []
    git_dirty_overlaps: List[str] = []
    git_check_errors: List[str] = []
    batch_paths_folded = {p.casefold(): p for p in actual_map}
    has_dot_git = os.path.lexists(target_repo / ".git")
    git_bin = shutil.which("git")
    if has_dot_git:
        if not git_bin:
            git_check_errors.append("目标仓库包含 .git 但本机 PATH 中未找到 git 可执行文件")
        else:
            try:
                status_proc = subprocess.run(
                    [git_bin, "-c", "core.quotepath=false", "-C", str(target_repo), "status", "--porcelain", "-uall"],
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                git_check_errors.append(f"git status 执行异常: {exc}")
                status_proc = None
            if status_proc is not None:
                if status_proc.returncode != 0:
                    git_check_errors.append(f"git status 返回非零退出码 ({status_proc.returncode}): {status_proc.stderr.strip()[:200]}")
                else:
                    for line in status_proc.stdout.splitlines():
                        if len(line) > 3:
                            raw_part = line[3:].strip()
                            candidates_rel = [seg.strip().strip('"') for seg in raw_part.split(" -> ")] if " -> " in raw_part else [raw_part.strip('"')]
                            for rel_d in candidates_rel:
                                matched_b = batch_paths_folded.get(rel_d.replace("\\", "/").casefold())
                                if matched_b is not None:
                                    git_dirty_overlaps.append(matched_b)
            try:
                ls_proc = subprocess.run(
                    [git_bin, "-c", "core.quotepath=false", "-C", str(target_repo), "ls-files"],
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                git_check_errors.append(f"git ls-files 执行异常: {exc}")
                ls_proc = None
            if ls_proc is not None:
                if ls_proc.returncode != 0:
                    git_check_errors.append(f"git ls-files 返回非零退出码 ({ls_proc.returncode}): {ls_proc.stderr.strip()[:200]}")
                else:
                    tracked_exact = {ln.strip().replace("\\", "/") for ln in ls_proc.stdout.splitlines() if ln.strip()}
                    tracked_folded = {tp.casefold(): tp for tp in tracked_exact}
                    for rel_b in sorted(actual_map):
                        folded_b = rel_b.casefold()
                        tracked_match = tracked_folded.get(folded_b)
                        if tracked_match is not None and tracked_match != rel_b:
                            git_dirty_overlaps.append(rel_b)
                        elif tracked_match is None and os.path.lexists(target_repo / rel_b):
                            git_dirty_overlaps.append(rel_b)
            if base_commit and re.fullmatch(r"[0-9a-fA-F]{7,40}", base_commit):
                try:
                    diff_proc = subprocess.run(
                        [git_bin, "-c", "core.quotepath=false", "-C", str(target_repo), "diff", "--name-only", f"{base_commit}..HEAD"],
                        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
                    )
                except (OSError, subprocess.SubprocessError) as exc:
                    git_check_errors.append(f"git diff 分叉检查异常: {exc}")
                    diff_proc = None
                if diff_proc is not None:
                    if diff_proc.returncode != 0:
                        git_check_errors.append(
                            f"无法在本地仓库核验基准提交 {base_commit} (rc={diff_proc.returncode}): {diff_proc.stderr.strip()[:200]}"
                        )
                    else:
                        for rel_c in diff_proc.stdout.splitlines():
                            matched_c = batch_paths_folded.get(rel_c.strip().replace("\\", "/").casefold())
                            if matched_c is not None:
                                git_diverged_files.append(matched_c)

    else:
        if base_commit:
            git_check_errors.append("目标目录缺少 .git，无法核验交接基准")
        git_dirty_overlaps.extend(rel for rel in actual_map if os.path.lexists(target_repo / rel))
    ok = bool(preflight_rep.get("ok")) and manifest_verified and not git_check_errors
    return {
        "ok": ok,
        "repo_root": str(target_repo),
        "batch_dir": str(b_path),
        "file_count": preflight_rep.get("file_count", 0),
        "preflight_ok": bool(preflight_rep.get("ok")),
        "preflight_violations": preflight_rep.get("violations", []),
        "manifest_file": str(manifest_file) if manifest_file is not None else None,
        "manifest_verified": manifest_verified,
        "manifest_errors": manifest_errors,
        "base_commit": base_commit,
        "git_check_errors": git_check_errors,
        "git_diverged_overlaps": sorted(set(git_diverged_files)),
        "git_dirty_overlaps": sorted(set(git_dirty_overlaps)),
        "verified_files": dict(sorted(actual_map.items())),
    }


def apply_handoff_batch(
    repo_root: Path,
    batch_dir: Path,
    *,
    dry_run: bool = False,
    installer_root: Optional[Path] = None,
    expected_tree_sha256: str = "",
) -> Dict[str, Any]:
    """先执行 --verify-handoff 全量校验，通过后将交接批次原子写入仓库工作树（遇未提交重叠、Git 校验异常或基线分叉重叠一律阻断保护）。"""
    target_repo = _validate_path(Path(repo_root).expanduser().absolute(), directory=True)
    ver = verify_handoff_batch(target_repo, batch_dir, installer_root=installer_root, require_manifest=True,
                               expected_tree_sha256=expected_tree_sha256)
    if not ver["ok"]:
        raise ValueError(
            f"交接批次未通过安全预检、清单校验或 Git 状态检查: "
            f"violations={len(ver['preflight_violations'])}, manifest_errors={ver['manifest_errors']}, git_errors={ver['git_check_errors']}"
        )
    if ver["git_dirty_overlaps"]:
        raise ValueError(
            f"仓库工作区在重叠路径存在未提交或未跟踪文件，拒绝直接覆盖（请先提交或清理）: {', '.join(ver['git_dirty_overlaps'][:10])}"
        )
    if ver["git_diverged_overlaps"]:
        raise ValueError(
            f"本地 HEAD 自交接基准提交 ({ver['base_commit']}) 以来已修改重叠文件，请人工逐文件比对合并: {', '.join(ver['git_diverged_overlaps'][:10])}"
        )

    b_path = Path(batch_dir).expanduser().absolute()
    verified_map: Dict[str, str] = ver.get("verified_files") or {}
    applied: List[str] = []
    unchanged: List[str] = []
    for rel, exp_sha in sorted(verified_map.items()):
        src_f = _validate_path(b_path / rel, directory=False)
        if not src_f.is_file():
            raise ValueError(f"交接源文件在校验后缺失或非常规文件: {src_f}")
        raw = src_f.read_bytes()
        if hashlib.sha256(raw).hexdigest() != exp_sha:
            raise ValueError(f"交接源文件在校验后发生并发改动 (SHA-256 失配): {rel}")
        dst_f = _validate_path(target_repo / rel, directory=False)
        prev = _read_optional_bytes(dst_f)
        if prev == raw:
            unchanged.append(rel)
            continue
        applied.append(rel)
        if not dry_run:
            _atomic_write(FileChange(dst_f, prev, raw))
            if dst_f.suffix in {".py", ".sh"} or raw.startswith(b"#!"):
                with contextlib.suppress(OSError):
                    dst_f.chmod(0o755)
    return {
        "ok": True,
        "dry_run": dry_run,
        "repo_root": str(target_repo),
        "batch_dir": str(b_path),
        "applied_count": len(applied),
        "unchanged_count": len(unchanged),
        "applied_files": applied,
    }


def main() -> None:
    """先解析参数、完成各端预检，再按预演或正式安装路径执行。"""
    parser = argparse.ArgumentParser(description="Antigravity、Codex、Claude Code 与 DeepSeek Harness 统一配置安装脚本")
    parser.add_argument(
        "--app",
        choices=("auto", "all", "both", "antigravity", "codex", "claude", "dsh"),
        default="auto",
        help="auto 按已安装集合配置；both 仅反重力加 Codex；all 配置四端（按需接入 DSH）；也可单独指定客户端",
    )
    parser.add_argument("--probe-apps", action="store_true", help="只读探测四端客户端、CC Switch 与 Zotero，输出 JSON")
    parser.add_argument("--audit-upgrade", action="store_true", help="只读检查各端配置、CC Switch 卡片与本地模型列表同步状态，输出 JSON")
    parser.add_argument("--uninstall", action="store_true", help="精确卸载选定客户端上的受管插件、钩子、只读子代理与标准规则头段（保留用户自定义配置与数据）")
    parser.add_argument("--export-cloud-skills", default="", help="从单源模板导出五项 Gemini 云端技能包至指定目录（自动封装 .lean.txt 并保护私有 layer3 档案）")
    parser.add_argument("--verify-handoff", default="", help="只读核验云端 _gemini_handoff/<批次> 目录的字节安全、外置清单哈希与 Git 基线分叉，输出 JSON")
    parser.add_argument("--apply-handoff", default="", help="在通过 --verify-handoff 且无本地重叠分叉的前提下，将云端交接批次原子合入目标仓库")
    parser.add_argument("--repo-root", default="", help="显式指定 --verify-handoff / --apply-handoff 的目标 Git 仓库根目录（缺省优先取当前工作目录所属仓库）")
    parser.add_argument("--handoff-tree-sha256", default="", help="核对出站回执锁定的交接批次树摘要")
    parser.add_argument("-y", "--yes", action="store_true", help="非交互自动确认（仅检测到单客户端时直接单独配置已安装的一端）")
    parser.add_argument("--target-dir", type=str, default="",
                        help="自定义反重力插件目录。配置 Zotero 时须采用 <配置目录>/plugins/user-guard 布局")
    parser.add_argument("--codex-home", type=str, default="", help="自定义 Codex 主配置目录（默认 $CODEX_HOME 或 ~/.codex，用于沙箱全量验证）")
    parser.add_argument("--codex-skills-dir", default="", help="仅自定义 Codex 技能根目录（其下安装托管课题技能 cae-harness、cae-writing 与 cae-axioms，兼容隔离验证）")
    parser.add_argument("--claude-home", default="", help="Claude Code 主目录（默认 $CLAUDE_CONFIG_DIR 或 ~/.claude）")
    parser.add_argument("--dsh-home", default="", help="DeepSeek Harness 主目录（默认 $DSH_HOME 或 ~/.dsh）")
    parser.add_argument("--no-dsh-rules", action="store_true", help="跳过 DSH 全局 AGENTS.md")
    parser.add_argument("--no-dsh-skill", action="store_true", help="跳过 DSH 托管课题技能（cae-harness、cae-writing、cae-axioms）")
    parser.add_argument("--no-claude-skill", action="store_true", help="跳过 Claude 托管课题技能（cae-harness、cae-writing、cae-axioms）")
    parser.add_argument("--no-claude-rules", action="store_true", help="跳过 Claude 全局 CLAUDE.md")
    parser.add_argument("--no-claude-agents", action="store_true", help="跳过 Claude 只读子代理")
    parser.add_argument("--no-claude-hooks", action="store_true", help="跳过 Claude 钩子同步")
    parser.add_argument("--claude-handoff-mode", choices=("advisory", "enforce", "off"), help="首次默认 advisory，升级沿用已有策略")
    parser.add_argument("--claude-handoff-compactions", type=int, help="首次默认 0，升级沿用已有阈值")
    parser.add_argument("--with-cc-router", action="store_true", help="同步 Claude 本地路由器并保留已有 router.json")
    parser.add_argument("--ccswitch-db", default="", help="自定义 CC Switch 数据库路径")
    parser.add_argument("--disable-ccswitch-prompts", action="store_true", help="在线备份并禁用 CC Switch 陈旧提示词与技能开关，支持预演")
    parser.add_argument("--purge-ccswitch-legacy", action="store_true", help="在线备份并归档清空 CC Switch 已退役的提示词、技能表及 ~/.cc-switch/skills 目录")
    parser.add_argument("--dry-run", action="store_true", help="演练模式，仅打印同步与配置计划不实际写入")
    parser.add_argument("--skip-test", action="store_true", help="跳过安装后的全套自动化回归测试")
    parser.add_argument("--no-zotero", action="store_true", help="跳过本机可选 Zotero MCP 自动探测与配置")
    parser.add_argument("--zotero-cmd", type=str, default="", help="显式指定本地 zotero-mcp 可执行文件路径")
    parser.add_argument("--no-codex-skill", action="store_true", help="跳过 Codex 托管课题技能（cae-harness、cae-writing、cae-axioms）安装")
    parser.add_argument("--no-codex-rules", action="store_true", help="跳过 Codex 全局 AGENTS.md 核心总纲同步")
    parser.add_argument("--no-codex-agents", action="store_true", help="跳过 Codex 只读子代理 (agents/*.toml) 同步")
    parser.add_argument("--no-codex-hooks", action="store_true", help="跳过 Codex 钩子 (hooks.json + hooks/) 同步")
    parser.add_argument("--codex-handoff-mode", choices=("advisory", "enforce", "off"),
                        help="Codex 长会话交接模式：首次默认 advisory，升级默认沿用已有值")
    parser.add_argument("--codex-handoff-compactions", type=int,
                        help="Codex 交接的压缩次数阈值：首次默认 0，升级默认沿用已有值")
    model_options = parser.add_mutually_exclusive_group()
    model_options.add_argument("--no-model-config", action="store_true", help="跳过默认模型设置")
    model_options.add_argument("--sync-model-defaults", action="store_true", help="用本机模型目录覆盖已有默认模型与挡位")
    parser.add_argument("--no-sandbox-config", action="store_true", help="跳过 Codex 项目目录边界硬约束配置（workspace-write + on-request）")
    args = parser.parse_args()

    if args.codex_handoff_compactions is not None and args.codex_handoff_compactions < 0:
        parser.error("--codex-handoff-compactions 必须为非负整数")
    if args.claude_handoff_compactions is not None and args.claude_handoff_compactions < 0:
        parser.error("--claude-handoff-compactions 必须为非负整数")

    repo_root = Path(__file__).resolve().parent
    is_sandbox_run = bool(args.target_dir or args.codex_home or args.codex_skills_dir or args.claude_home or args.dsh_home)
    if args.app == "dsh" and (args.target_dir or args.codex_home or args.codex_skills_dir or args.claude_home):
        parser.error("--app dsh 不能指定其他客户端目标目录")
    if args.dsh_home and args.app in {"codex", "antigravity", "claude", "both"}:
        parser.error(f"--app {args.app} 不能指定 --dsh-home")
    if args.audit_upgrade:
        if args.codex_skills_dir:
            parser.error("--audit-upgrade 需要完整的 Codex 主目录；单独的 --codex-skills-dir 请用 --app codex --dry-run --yes 预览该目录的差异")
        report = audit_upgrade_status(
            repo_root, Path(args.target_dir) if args.target_dir else None,
            Path(args.codex_home) if args.codex_home else None,
            Path(args.claude_home) if args.claude_home else None,
            Path(args.ccswitch_db) if args.ccswitch_db else None, is_sandbox_run=is_sandbox_run,
            app_scope=args.app, expect_cc_router=args.with_cc_router,
            dsh_home=Path(args.dsh_home) if args.dsh_home else None,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    if args.probe_apps:
        try:
            detection = detect_installed_apps()
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(detection, indent=2, ensure_ascii=False))
        return

    def _resolve_handoff_target_repo() -> Path:
        if args.repo_root:
            return Path(args.repo_root).expanduser().absolute()
        cwd_p = Path.cwd().resolve()
        for anc in (cwd_p, *cwd_p.parents):
            if os.path.lexists(anc / ".git"):
                return anc
        return repo_root

    if args.verify_handoff:
        try:
            v_rep = verify_handoff_batch(_resolve_handoff_target_repo(), Path(args.verify_handoff), installer_root=repo_root,
                                         expected_tree_sha256=args.handoff_tree_sha256)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(v_rep, indent=2, ensure_ascii=False))
        if not v_rep["ok"]:
            sys.exit(1)
        return

    if args.apply_handoff:
        try:
            a_rep = apply_handoff_batch(_resolve_handoff_target_repo(), Path(args.apply_handoff), dry_run=args.dry_run,
                                        installer_root=repo_root, expected_tree_sha256=args.handoff_tree_sha256)
        except (OSError, ValueError) as exc:
            print(f"[!] 合入交接批次失败: {exc}", file=sys.stderr)
            sys.exit(1)
        print(json.dumps(a_rep, indent=2, ensure_ascii=False))
        return

    if args.export_cloud_skills:
        try:
            ex_rep = export_cloud_skills(repo_root, Path(args.export_cloud_skills), dry_run=args.dry_run)
        except (OSError, ValueError) as exc:
            print(f"[!] 导出云端技能失败: {exc}", file=sys.stderr)
            sys.exit(1)
        print(json.dumps(ex_rep, indent=2, ensure_ascii=False))
        return

    if args.no_codex_skill and args.codex_skills_dir:
        parser.error("--no-codex-skill 与 --codex-skills-dir 不能同时指定")
    if args.codex_home and args.codex_skills_dir:
        parser.error("--codex-home 已包含托管技能管理，请勿同时指定 --codex-skills-dir")
    if args.app == "codex" and args.target_dir:
        parser.error("--app codex 模式下不应指定反重力 --target-dir")
    if args.app == "antigravity" and (args.codex_home or args.codex_skills_dir):
        parser.error("--app antigravity 模式下不应指定 --codex-home 或 --codex-skills-dir")
    if args.app == "both" and bool(args.target_dir) != bool(args.codex_home or args.codex_skills_dir):
        parser.error("--app both 指定自定义目标目录时，须同时提供反重力 --target-dir 与 Codex 目录参数，避免误改另一端真实主目录")
    if args.app == "claude" and (args.target_dir or args.codex_home or args.codex_skills_dir):
        parser.error("--app claude 不能指定反重力或 Codex 目标目录")
    if args.app in {"codex", "antigravity", "both"} and args.claude_home:
        parser.error(f"--app {args.app} 不能指定 --claude-home")
    if args.app == "all" and is_sandbox_run and not (args.target_dir and (args.codex_home or args.codex_skills_dir) and args.claude_home):
        parser.error("--app all 自定义安装必须同时提供 --target-dir、Codex 目录与 --claude-home")

    template_dir = repo_root / "template" / "user-guard"
    codex_template_dir = repo_root / "template" / "codex"
    claude_template_dir = repo_root / "template" / "claude"
    tests_dir = repo_root / "tests"

    if not template_dir.is_dir():
        print(f"[!] 错误：找不到四客户端模板目录 {template_dir}", file=sys.stderr)
        sys.exit(1)

    if args.uninstall:
        has_exp_ag = bool(args.target_dir)
        has_exp_cx = bool(args.codex_home or args.codex_skills_dir)
        has_exp_cl = bool(args.claude_home)
        has_exp_dsh = bool(args.dsh_home)
        any_exp = has_exp_ag or has_exp_cx or has_exp_cl or has_exp_dsh
        if args.app == "antigravity":
            u_ag, u_cx, u_cl, u_dsh = True, False, False, False
        elif args.app == "codex":
            u_ag, u_cx, u_cl, u_dsh = False, True, False, False
        elif args.app == "claude":
            u_ag, u_cx, u_cl, u_dsh = False, False, True, False
        elif args.app == "dsh":
            u_ag, u_cx, u_cl, u_dsh = False, False, False, True
        elif args.app == "both":
            u_ag, u_cx, u_cl, u_dsh = True, True, False, False
        elif args.app == "all":
            u_ag, u_cx, u_cl = True, True, True
            u_dsh = has_exp_dsh if is_sandbox_run else True
        else:
            # --app auto 卸载按磁盘配置目录存在性判定，即使客户端二进制已先行卸载仍可干净移除残留配置
            if any_exp:
                u_ag, u_cx, u_cl, u_dsh = has_exp_ag, has_exp_cx, has_exp_cl, has_exp_dsh
            else:
                u_ag, u_cx, u_cl, u_dsh = True, True, True, True
        if args.with_cc_router and not u_cl:
            parser.error("--with-cc-router 需要选择 Claude 卸载")
        try:
            uninstall_managed_assets(
                repo_root=repo_root,
                args=args,
                uninstall_ag=u_ag,
                uninstall_cx=u_cx,
                uninstall_cl=u_cl,
                uninstall_dsh=u_dsh,
            )
        except (OSError, ValueError) as exc:
            print(f"[!] 卸载受管配置失败: {exc}", file=sys.stderr)
            sys.exit(1)
        if args.dry_run:
            print("\n[+] Dry-Run 卸载演练完成，未修改磁盘文件。")
        else:
            print("\n[+] 指定目标的受管配置已精确卸载，用户自定义配置与数据完整保留。")
        return

    if not args.skip_test and not args.dry_run and not tests_dir.is_dir():
        print(f"[!] 错误：找不到测试套件目录 {tests_dir}", file=sys.stderr)
        sys.exit(1)

    has_explicit_ag = bool(args.target_dir)
    has_explicit_cx = bool(args.codex_home or args.codex_skills_dir)
    has_explicit_cl = bool(args.claude_home)
    has_explicit_dsh = bool(args.dsh_home)
    has_legacy_dirs = has_explicit_ag or has_explicit_cx or has_explicit_cl
    try:
        detection = detect_installed_apps() if (args.app == "auto" and not (has_legacy_dirs or has_explicit_dsh)
                                               or args.app == "all" and not is_sandbox_run) else {}
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    is_interactive = bool(getattr(sys.stdin, "isatty", lambda: False)())

    default_dsh_root = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh").expanduser()
    if args.app == "all":
        install_dsh = has_explicit_dsh if is_sandbox_run else bool(
            has_explicit_dsh or detection.get("dsh", {}).get("native_installed") or default_dsh_root.is_dir())
    else:
        install_dsh = args.app == "dsh" or args.app == "auto" and bool(
            has_explicit_dsh or detection.get("dsh", {}).get("native_installed"))
    if args.app == "dsh":
        install_ag, install_cx, install_cl = False, False, False
    elif args.app == "auto" and install_dsh and not has_legacy_dirs:
        peer_names = ("antigravity", "codex", "claude")
        install_ag, install_cx, install_cl = (False, False, False) if has_explicit_dsh else tuple(
            bool(detection.get(name, {}).get("native_installed")) for name in peer_names)
        if not (install_ag or install_cx or install_cl) and not has_explicit_dsh:
            if any(
                detection.get(name, {}).get("interop_available")
                or detection.get(name, {}).get("interop_status") == "unknown"
                for name in peer_names
            ):
                print("[*] 对侧客户端可用或状态未确认，本次只配置已检测到的本侧客户端。")
            elif not _confirm_single_app_install(
                "DeepSeek Harness", "Antigravity / Codex / Claude Code", is_interactive, args.yes, args.dry_run
            ):
                return
    else:
        install_ag, install_cx, install_cl = resolve_multi_app_plan(
            args.app, has_explicit_ag=has_explicit_ag, has_explicit_cx=has_explicit_cx, has_explicit_cl=has_explicit_cl,
            detection=detection, interactive=is_interactive, auto_yes=args.yes, dry_run=args.dry_run,
        )

    if args.with_cc_router and not install_cl:
        parser.error("--with-cc-router 需要选择 Claude 安装")

    zotero_exe: Optional[str] = None
    if not args.no_zotero and (not is_sandbox_run or args.zotero_cmd):
        try:
            zotero_exe = detect_zotero_mcp_executable(args.zotero_cmd)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        if args.zotero_cmd and not zotero_exe:
            parser.error(f"指定的 Zotero MCP 可执行文件不存在: {args.zotero_cmd}")
        if not zotero_exe:
            print("[*] 未在本机检测到 zotero-mcp 可执行文件。")

    try:
        plan = build_install_plan(
            repo_root=repo_root,
            args=args,
            install_ag=install_ag,
            install_cx=install_cx,
            install_cl=install_cl,
            install_dsh=install_dsh,
            is_sandbox_run=is_sandbox_run,
            zotero_exe=zotero_exe,
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))

    target_plugin_dir = plan.antigravity.target_plugin_dir if plan.antigravity is not None else None
    codex_root = plan.codex.codex_root if plan.codex is not None else None
    codex_skill_dirs = plan.codex.skill_dirs if plan.codex is not None else []
    claude_root = plan.claude.claude_root if plan.claude is not None else None
    dsh_root = plan.dsh.dsh_root if plan.dsh is not None else None
    install_notices = plan.notices
    mode_desc = " + ".join(
        name for name, enabled in (
            ("反重力", install_ag), ("Codex", install_cx), ("Claude Code", install_cl), ("DeepSeek Harness", install_dsh),
        ) if enabled
    )

    print("=" * 80)
    print("  Antigravity、Codex、Claude Code 与 DeepSeek Harness 统一工作流安装程序")
    print("=" * 80)
    print(f"[*] 仓库根目录   : {repo_root}")
    print(f"[*] 部署目标模式 : {mode_desc}")
    if plan.py_cmd is not None:
        print(f"[*] 钩子运行命令 : {plan.py_cmd}")
    if target_plugin_dir is not None:
        print(f"[*] 反重力插件路径: {target_plugin_dir}")
    if codex_root is not None:
        print(f"[*] Codex 主目录 : {codex_root}")
    if claude_root is not None:
        print(f"[*] Claude 主目录: {claude_root}")
    if dsh_root is not None:
        print(f"[*] DSH 主目录   : {dsh_root}")
    if codex_skill_dirs:
        print(f"[*] Codex 技能路径: {', '.join(str(path) for path in codex_skill_dirs)}")
    print("-" * 80)

    try:
        ClientSyncAdapter.execute(plan, dry_run=args.dry_run)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"[!] 配置同步失败: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.dry_run:
        print("\n[+] Dry-Run 演练检查完成，未修改磁盘文件。")
        return

    if not args.skip_test:
        print("\n" + "=" * 80)
        print("  正在执行全量无字节码 (-B) 自动化测试回归...")
        print("=" * 80)

        _scrub_exact = {
            "PLUGIN_DATA", "OPENAI_API_KEY", "DEEPSEEK_API_KEY",
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "PYTHONPATH",
        }
        _scrub_prefixes = (
            "CAE_", "USER_GUARD_", "AGY_", "ANTIGRAVITY_", "CODEX_",
            "CLAUDE", "ANTHROPIC_", "DSH_", "GIT_", "XDG_",
        )
        env = {
            k: v for k, v in os.environ.items()
            if k.upper() not in _scrub_exact and not k.upper().startswith(_scrub_prefixes)
        }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["USER_GUARD_INSTALLED_DIR"] = str(target_plugin_dir if (install_ag and target_plugin_dir is not None) else template_dir)
        if install_cx and codex_root is not None:
            env["USER_GUARD_INSTALLED_CODEX_DIR"] = str(codex_root)
        if install_cl and claude_root is not None:
            env["USER_GUARD_INSTALLED_CLAUDE_DIR"] = str(claude_root)
        if install_dsh and dsh_root is not None:
            env["USER_GUARD_INSTALLED_DSH_DIR"] = str(dsh_root)

        test_cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-m",
            "unittest",
            "discover",
            "-s",
            str(tests_dir),
            "-p",
            "test_*.py",
            "-v",
        ]
        try:
            result = subprocess.run(test_cmd, env=env, cwd=str(repo_root), timeout=REGRESSION_TIMEOUT_SECONDS)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(f"\n[!] 自动化回归测试执行失败: {exc}", file=sys.stderr)
            sys.exit(1)

        if result.returncode != 0:
            print("\n[!] 自动化回归测试未全部通过，请检查上方输出日志。", file=sys.stderr)
            sys.exit(result.returncode)

    if install_notices:
        print()
        for notice in install_notices:
            print(f"[!] {notice}")
    print("\n" + "=" * 80)
    if args.skip_test:
        print("  指定目标配置同步完成，本次已按参数跳过回归测试。")
    else:
        print("  指定目标配置同步完成，全量离线回归测试通过。")
    print("=" * 80)


if __name__ == "__main__":
    main()

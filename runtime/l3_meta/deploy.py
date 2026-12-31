# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五客户端原子分发、零误删历史哈希账本升级、个人配置迁移保护与只读一致性核对。"""

from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import stat
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

sys.dont_write_bytecode = True

from runtime.l0_core import core
from runtime.l2_interop import catalog
from runtime.l3_meta import probe, render

ALL_CLIENTS = ("antigravity", "codex", "claude", "dsh", "opencode")
ACTIVE_SKILLS = ("cae-interop", "cae-history", "cae-writing", "cae-numerical", "cae-axioms")
RUNTIME_SKILLS = ("cae-interop", "cae-history")

_HISTORICAL_SKILL_DIR_NAMES = frozenset({
    "cae-harness",
    "fleet-evolve",
    "cfd-sciml-research-dossier",
    "self-check",
})

# 共享合并型宿主配置文件（由各自的受管区段、JSON 或 TOML 合并器单独管理，不进入整文件哈希删除清单）
_SHARED_MERGED_HOST_RELPATHS: dict[str, frozenset[str]] = {
    "antigravity": frozenset({"rules/AGENTS.md", "hooks.json", render.USER_GUARD_MANIFEST_FILE}),
    "codex": frozenset({"AGENTS.md", "hooks.json", "config.toml", render.USER_GUARD_MANIFEST_FILE}),
    "claude": frozenset({"CLAUDE.md", "settings.json", "hooks.json", render.USER_GUARD_MANIFEST_FILE}),
    "dsh": frozenset({"AGENTS.md", render.USER_GUARD_MANIFEST_FILE}),
    "opencode": frozenset({
        "AGENTS.md",
        "opencode.json",
        render.OPENCODE_OWNERSHIP_FILE,
        render.USER_GUARD_MANIFEST_FILE,
    }),
}

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_LEGACY_V7_HASHES_PATH = Path(__file__).resolve().parent / "legacy_v7_hashes.json"
_RETIRED_COMMAND_RELPATHS: tuple[str, ...] = tuple(
    f"commands/{fname}" for fname in render.MANAGED_COMMAND_FILES
)
_RETIRED_BY_CLIENT: dict[str, frozenset[str]] = {
    "antigravity": frozenset({
        "skills/self-check/SKILL.md",
        "skills/cae-interop/references/author-inquiry-checklist.md",
    }),
    "codex": frozenset({
        "skills/cae-interop/references/author-inquiry-checklist.md",
    }),
    "claude": frozenset({
        *_RETIRED_COMMAND_RELPATHS,
        "skills/cae-interop/references/author-inquiry-checklist.md",
    }),
    "dsh": frozenset({
        "skills/cae-interop/references/author-inquiry-checklist.md",
    }),
    "opencode": frozenset({
        *_RETIRED_COMMAND_RELPATHS,
        "skills/cae-interop/references/author-inquiry-checklist.md",
    }),
}
_CANON_CMD_TOKEN = r'(?:"[^"\n]+"|\'(?:[^\'\n]|\'\\\'\')+\'|[A-Za-z0-9_./:@%+=,-]+)'
_CANON_PEER_CARD_RE = re.compile(
    rf"```(?:powershell|sh|bash)\n(?:& )?{_CANON_CMD_TOKEN} -B -X utf8 "
    r"(?:\"[^\"\n]*[\\/]cae-interop[\\/]scripts[\\/]peer_agent\.py\"|"
    r"'[^'\n]*(?:'\\''[^'\n]*)*[\\/]cae-interop[\\/]scripts[\\/]peer_agent\.py'|"
    r"[A-Za-z0-9_./:@%+=,-]*[\\/]cae-interop[\\/]scripts[\\/]peer_agent\.py)"
    r" --card\n```"
)
_CANON_SELF_CHECK_RE = re.compile(
    r"`[^`\n]+[\\/]cae-interop[\\/]references[\\/]author-inquiry-checklist\.md`"
)


def default_opencode_home(home: Path | None = None) -> Path:
    """解析 OpenCode 默认配置目录（单源复用 catalog.resolve_opencode_config_dir）。"""
    return core.strip_win_extended_drive(catalog.resolve_opencode_config_dir(home=home)).expanduser().absolute()


@dataclass
class ClientTargets:
    antigravity: Path
    codex: Path
    claude: Path
    dsh: Path
    opencode: Path

    @classmethod
    def resolve(
        cls,
        *,
        target_dir: str = "",
        codex_home: str = "",
        claude_home: str = "",
        dsh_home: str = "",
        opencode_home: str = "",
    ) -> "ClientTargets":
        home = Path.home()
        return cls(
            antigravity=(
                core.strip_win_extended_drive(Path(target_dir)).expanduser().absolute()
                if target_dir
                else (home / ".gemini/config/plugins/user-guard")
            ),
            codex=(
                core.strip_win_extended_drive(Path(codex_home)).expanduser().absolute()
                if codex_home
                else core.strip_win_extended_drive(Path(os.environ.get("CODEX_HOME") or (home / ".codex"))).expanduser().absolute()
            ),
            claude=(
                core.strip_win_extended_drive(Path(claude_home)).expanduser().absolute()
                if claude_home
                else core.strip_win_extended_drive(Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude"))).expanduser().absolute()
            ),
            dsh=(
                core.strip_win_extended_drive(Path(dsh_home)).expanduser().absolute()
                if dsh_home
                else core.strip_win_extended_drive(Path(os.environ.get("DSH_HOME") or (home / ".dsh"))).expanduser().absolute()
            ),
            opencode=(
                core.strip_win_extended_drive(Path(opencode_home)).expanduser().absolute()
                if opencode_home
                else default_opencode_home()
            ),
        )


@dataclass
class DeployPlan:
    writes: dict[Path, bytes] = field(default_factory=dict)
    migrations: list[tuple[Path, Path]] = field(default_factory=list)
    retire_files: list[Path] = field(default_factory=list)
    retire_dirs: list[Path] = field(default_factory=list)
    planned_deletions: list[Path] = field(default_factory=list)
    preserved_user_files: list[Path] = field(default_factory=list)
    preserved_notes: list[str] = field(default_factory=list)
    observed: dict[Path, bytes | None] = field(default_factory=dict)
    duplicate_profiles: dict[Path, Path] = field(default_factory=dict)


_APP_TOKEN_ALIASES: dict[str, tuple[str, ...]] = {
    "all": ALL_CLIENTS,
    "both": ("antigravity", "codex"),
    "antigravity": ("antigravity",),
    "agy": ("antigravity",),
    "codex": ("codex",),
    "claude": ("claude",),
    "dsh": ("dsh",),
    "opencode": ("opencode",),
    "oc": ("opencode",),
}


def expand_apps(app: str | None) -> list[str]:
    if app is None:
        return list(ALL_CLIENTS)
    raw = str(app).strip().lower()
    if not raw:
        raise ValueError("不支持空的 --app 参数")
    parts = [p.strip() for p in raw.split(",")]
    if any(not p for p in parts):
        raise ValueError(f"不支持的 --app 目标（含空项）: {app}")
    picked: set[str] = set()
    for token in parts:
        mapped = _APP_TOKEN_ALIASES.get(token)
        if mapped is None:
            raise ValueError(
                f"不支持的 --app 目标: {app}（可选: all, antigravity, agy, codex, claude, dsh, opencode, oc 或逗号分隔组合；兼容旧别名 both）"
            )
        picked.update(mapped)
    return [c for c in ALL_CLIENTS if c in picked]


def iter_flat_layer_scripts(repo: Path, rel_layer_dir: str) -> list[Path]:
    """按字典序枚举指定运行库层目录下的平铺 .py 脚本（排除 __init__.py 与 *.local.*）。"""
    ldir = core.strip_win_extended_drive(repo) / rel_layer_dir
    fs_ldir = core.win_fs_path(ldir)
    if not fs_ldir.is_dir() or not core.is_safe_local_path(ldir):
        return []
    out: list[Path] = []
    for f_fs in sorted(fs_ldir.glob("*.py")):
        f = ldir / f_fs.name
        if f_fs.is_file() and core.is_safe_local_path(f) and f.name != "__init__.py" and ".local." not in f.name:
            out.append(f)
    return out


def _queue_retire_candidate_dirs(plan: DeployPlan, candidate_dirs: set[Path]) -> None:
    """仅对显式候选旧目录按自底向上归纳回收空化目录，严格排除含活跃写入、迁移目标或保留用户文件的目录。"""
    active_targets = set(plan.writes) | {dst for _, dst in plan.migrations} | set(plan.preserved_user_files)
    retire_file_set = set(plan.retire_files)
    retire_dir_set = set(plan.retire_dirs)
    for d in sorted(candidate_dirs, key=lambda p: len(p.parts), reverse=True):
        fs_d = core.win_fs_path(d)
        if d in retire_dir_set or not fs_d.is_dir() or not core.is_safe_local_path(d):
            continue
        if any(d == act or d in act.parents for act in active_targets):
            continue
        try:
            entries = [d / e.name for e in fs_d.iterdir()]
        except OSError:
            continue
        if entries and all((e in retire_file_set or e in retire_dir_set) for e in entries):
            plan.retire_dirs.append(d)
            retire_dir_set.add(d)


def _retire_matching_pyc(plan: DeployPlan, py_path: Path) -> None:
    """仅清理已退役或卸载的受管 `.py` 模块对应的 `__pycache__/<stem>.*.pyc`，不触碰用户自建脚本字节码。"""
    if py_path.suffix.lower() != ".py":
        return
    cache_dir = py_path.parent / "__pycache__"
    fs_cache = core.win_fs_path(cache_dir)
    if not fs_cache.is_dir() or not core.is_safe_local_path(cache_dir):
        return
    pattern = re.compile(re.escape(py_path.stem) + r"\.\w+-\d+\w*(?:\.opt-\w+)?\.pyc")
    for pyc_fs in sorted(fs_cache.iterdir()):
        pyc = cache_dir / pyc_fs.name
        if (pattern.fullmatch(pyc.name) and pyc_fs.is_file() and core.is_safe_local_path(pyc)
                and pyc not in plan.retire_files):
            plan.retire_files.append(pyc)
    _queue_retire_candidate_dirs(plan, {cache_dir})


def _read_repo_bytes(repo: Path, rel: str) -> bytes:
    return core.win_fs_path(repo / rel).read_bytes()


def _read_repo_version(repo: Path) -> str:
    return core.read_repo_version(repo)


def _skill_payloads(repo: Path, skills: tuple[str, ...]) -> dict[str, dict[str, bytes]]:
    """从单一源码树 `runtime/` 与 `template/skills/` 组装双布局独立可运行的各技能文件映射（捆绑同目录 `core.py`）。"""
    core_bytes = _read_repo_bytes(repo, "runtime/l0_core/core.py")
    out: dict[str, dict[str, bytes]] = {}

    legal_files: dict[str, bytes] = {}
    for lname in ("LICENSE", "NOTICE"):
        lp = repo / lname
        fs_lp = core.win_fs_path(lp)
        if fs_lp.is_file():
            legal_files[lname] = fs_lp.read_bytes()

    if "cae-interop" in skills:
        interop_scripts = {
            f"scripts/{f.name}": core.win_fs_path(f).read_bytes()
            for f in iter_flat_layer_scripts(repo, "runtime/l2_interop")
        }
        for req_s in ("catalog.py", "peer_agent.py", "peer_worktree.py", "select_card.py", "slice_budget.py", "r6_verify.py"):
            if f"scripts/{req_s}" not in interop_scripts:
                raise ValueError(f"runtime/l2_interop/ 缺少必需脚本 {req_s}")
        interop_fixtures: dict[str, bytes] = {}
        l2_attacks = repo / "tests/fixtures/l2/stream_and_r6_attacks.json"
        if core.win_fs_path(l2_attacks).is_file():
            interop_fixtures["fixtures/stream_and_r6_attacks.json"] = _read_repo_bytes(
                repo, "tests/fixtures/l2/stream_and_r6_attacks.json"
            )
        out["cae-interop"] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-interop/SKILL.md"),
            "fleet_profile.json": _read_repo_bytes(repo, "template/skills/cae-interop/fleet_profile.json"),
            "scripts/core.py": core_bytes,
            **interop_scripts,
            **interop_fixtures,
        }

    if "cae-history" in skills:
        history_scripts = {
            f"scripts/{f.name}": core.win_fs_path(f).read_bytes()
            for f in iter_flat_layer_scripts(repo, "runtime/history")
        }
        for req_s in ("cae_history.py", "history_sources.py"):
            if f"scripts/{req_s}" not in history_scripts:
                raise ValueError(f"runtime/history/ 缺少必需脚本 {req_s}")
        out["cae-history"] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-history/SKILL.md"),
            "scripts/core.py": core_bytes,
            **history_scripts,
        }

    if "cae-writing" in skills:
        wdir = repo / "template/skills/cae-writing"
        fs_wdir = core.win_fs_path(wdir)
        wmap: dict[str, bytes] = dict(legal_files)
        for f_fs in sorted(fs_wdir.rglob("*.md")):
            if ".local." not in f_fs.name:
                wmap[f_fs.relative_to(fs_wdir).as_posix()] = f_fs.read_bytes()
        out["cae-writing"] = wmap

    if "cae-numerical" in skills:
        out["cae-numerical"] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-numerical/SKILL.md"),
            "references/verification-baseline.md": _read_repo_bytes(
                repo,
                "template/skills/cae-numerical/references/verification-baseline.md",
            ),
        }

    if "cae-axioms" in skills:
        adir = repo / "template/skills/cae-axioms"
        axiom_scripts = {
            f"scripts/{f.name}": core.win_fs_path(f).read_bytes()
            for f in iter_flat_layer_scripts(repo, "runtime/axioms")
        }
        for req_ax in ("cae_axioms.py", "meta_audit.py", "anchor_audit.py", "panorama.py"):
            if f"scripts/{req_ax}" not in axiom_scripts:
                raise ValueError(f"runtime/axioms/ 缺少必需脚本 {req_ax}")
        amap: dict[str, bytes] = {
            **legal_files,
            "SKILL.md": _read_repo_bytes(repo, "template/skills/cae-axioms/SKILL.md"),
            "scripts/core.py": core_bytes,
            **axiom_scripts,
        }
        lean_dir = adir / "lean"
        fs_lean = core.win_fs_path(lean_dir)
        if fs_lean.is_dir():
            for f_fs in sorted(fs_lean.glob("*.lean")):
                if ".local." not in f_fs.name:
                    amap[f"lean/{f_fs.name}"] = f_fs.read_bytes()
        if "lean/KernelMetaAudit.lean" not in amap:
            raise ValueError("template/skills/cae-axioms/lean/ 缺少 KernelMetaAudit.lean")
        ref_dir = adir / "references"
        fs_ref = core.win_fs_path(ref_dir)
        if fs_ref.is_dir():
            for f_fs in sorted(fs_ref.glob("*.md")):
                if ".local." not in f_fs.name:
                    amap[f"references/{f_fs.name}"] = f_fs.read_bytes()
        out["cae-axioms"] = amap

    return out


def _hook_payloads(repo: Path) -> dict[str, bytes]:
    payloads = {"_lib/__init__.py": b"", "_lib/core.py": _read_repo_bytes(repo, "runtime/l0_core/core.py")}
    for script in iter_flat_layer_scripts(repo, "runtime/l1_continuity"):
        rel = "uguard_hook.py" if script.name == "uguard_hook.py" else f"_lib/{script.name}"
        if rel in payloads:
            raise ValueError(f"钩子模块与公共库重名: {rel}")
        payloads[rel] = core.win_fs_path(script).read_bytes()
    if "uguard_hook.py" not in payloads:
        raise ValueError("runtime/l1_continuity/ 缺少入口脚本 uguard_hook.py")
    return payloads


_MANAGED_FILE_MAX_BYTES = 32 * 1024 * 1024


def _read_file(path: Path) -> bytes | None:
    if not core.is_safe_local_path(path):
        raise ValueError(f"受管路径含有链接或无效目录: {path}")
    try:
        return core.read_bounded_bytes(path, limit=_MANAGED_FILE_MAX_BYTES)
    except FileNotFoundError:
        return None


def _config_text(plan: DeployPlan, path: Path) -> str | None:
    raw = _read_file(path)
    plan.observed[path] = raw
    if raw is None:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"配置文件 UTF-8 解码失败 ({path}): {exc}") from exc


def _config_write(plan: DeployPlan, path: Path, text: str) -> None:
    original = plan.observed.get(path) or b""
    bom = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    if b"\r\n" in original and "\r\n" not in text:
        text = text.replace("\n", "\r\n")
    plan.writes[path] = bom + text.encode("utf-8")


def _rules(plan: DeployPlan, path: Path, block: str | None) -> None:
    original = _read_file(path)
    plan.observed[path] = original
    try:
        text = (original or b"").decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"规则文件 UTF-8 解码失败 ({path}): {exc}") from exc
    try:
        if block is not None:
            plan.writes[path] = render.merge_managed_fence(text, block).encode("utf-8")
            return
        stripped = render.strip_managed_fence(text)
    except ValueError as exc:
        raise ValueError(f"规则文件解析失败 ({path}): {exc}") from exc
    if stripped == text:
        return
    if stripped:
        plan.writes[path] = stripped.encode("utf-8")
    else:
        plan.retire_files.append(path)


def _owned_legacy_hook_scripts(root: Path, ledger: Mapping[str, set[str]]) -> tuple[set[str], set[str]]:
    """返回默认始终包含当前使用的 uguard_hook.py 及目标钩子目录下已按历史摘要确认归属的脚本集合，以及因当前目录缺失同名文件而仅限本目录匹配的候选名集合。"""
    hooks_dir = root / "hooks"
    allowed: set[str] = {"uguard_hook.py"}
    extra_script_names: set[str] = set()
    for hname in render._HOOK_SCRIPTS:
        if hname == "uguard_hook.py":
            continue
        rel = f"hooks/{hname}"
        hfile = hooks_dir / hname
        if not core.is_safe_local_path(hfile):
            continue
        fs_h = core.win_fs_path(hfile)
        if not fs_h.exists():
            if not os.path.lexists(fs_h):
                extra_script_names.add(hname.lower())
            continue
        if not fs_h.is_file():
            continue
        try:
            if fs_h.lstat().st_size > _MANAGED_FILE_MAX_BYTES:
                continue
            raw_h = _read_file(hfile)
        except (OSError, ValueError):
            continue
        if raw_h is not None and hashlib.sha256(raw_h).hexdigest() in ledger.get(rel, set()):
            allowed.add(hname.lower())
    return allowed, extra_script_names


def _hooks(
    plan: DeployPlan,
    root: Path,
    client: str,
    desired: dict[str, Any] | None,
    *,
    standalone: bool = False,
    managed_hook_scripts: set[str] | frozenset[str] | None = None,
    extra_script_names: set[str] | frozenset[str] | None = None,
) -> None:
    path = root / ("settings.json" if client == "claude" and not standalone else "hooks.json")
    raw = _config_text(plan, path)
    if raw is None and desired is None:
        return
    section = "user-guard-lifecycle" if client == "antigravity" else "hooks"
    try:
        result = render.merge_settings_hooks(
            raw,
            desired or {},
            remove_only=desired is None,
            hooks_dir=root / "hooks",
            section=section,
            managed_hook_scripts=managed_hook_scripts,
            extra_script_names=extra_script_names,
        )
    except ValueError as exc:
        raise ValueError(f"钩子配置文件解析失败 ({path}): {exc}") from exc
    if desired is None and raw == result:
        return
    if desired is None and path.name == "hooks.json" and not json.loads(result):
        plan.retire_files.append(path)
    else:
        _config_write(plan, path, result)


_KNOWN_AGY_MARKERS = (
    render.USER_GUARD_MANIFEST_FILE,
    render.AGY_OWNERSHIP_FILE,
)
_AGY_RETAINED_LOCAL_FILES = frozenset({
    "skills/cae-interop/fleet_profile.local.json",
    "skills/cae-harness/fleet_profile.local.json",
})
_AGY_RETAINED_LOCAL_DIRS = frozenset({
    "skills",
    "skills/cae-interop",
    "skills/cae-harness",
    ".cae-session-state",
    "hooks",
    "hooks/state",
    "hooks/logs",
})


def _is_agy_retained_residue_only(root: Path) -> bool:
    """判断 Antigravity 插件目录是否仅残留卸载后合法保留的个人配置或运行态目录，以允许在同一目录重新安装。"""
    fs_root = core.win_fs_path(root)
    if not fs_root.is_dir() or not core.is_safe_local_path(root):
        return False
    saw_marker = False

    def _walk_dir(cur_fs: Path, prefix_parts: tuple[str, ...]) -> bool:
        nonlocal saw_marker
        with os.scandir(cur_fs) as it:
            for entry in it:
                if entry.is_symlink():
                    return False
                rel_parts = (*prefix_parts, entry.name)
                if core.is_reparse_or_link(root.joinpath(*rel_parts)):
                    return False
                fold_parts = tuple(p.casefold() for p in rel_parts)
                rel_fold = "/".join(fold_parts)
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
                if fold_parts[0] == ".cae-session-state":
                    if len(fold_parts) == 1:
                        if not is_dir:
                            return False
                        saw_marker = True
                        if not _walk_dir(Path(entry.path), rel_parts):
                            return False
                    elif is_dir:
                        saw_marker = True
                        if not _walk_dir(Path(entry.path), rel_parts):
                            return False
                    elif is_file:
                        saw_marker = True
                    else:
                        return False
                    continue
                if len(fold_parts) >= 2 and fold_parts[0] == "hooks" and fold_parts[1] in ("state", "logs"):
                    if len(fold_parts) == 2:
                        if not is_dir:
                            return False
                        saw_marker = True
                        if not _walk_dir(Path(entry.path), rel_parts):
                            return False
                    elif is_dir:
                        saw_marker = True
                        if not _walk_dir(Path(entry.path), rel_parts):
                            return False
                    elif is_file:
                        saw_marker = True
                    else:
                        return False
                    continue
                if is_dir:
                    if rel_fold not in _AGY_RETAINED_LOCAL_DIRS:
                        return False
                    if not _walk_dir(Path(entry.path), rel_parts):
                        return False
                    continue
                if is_file and rel_fold in _AGY_RETAINED_LOCAL_FILES:
                    saw_marker = True
                    continue
                return False
        return True

    try:
        if not _walk_dir(fs_root, ()):
            return False
    except OSError:
        return False
    return saw_marker


def _verify_antigravity_target_ownership(root: Path, *, for_uninstall: bool = False) -> None:
    """校验 Antigravity 目标目录归属，拒绝覆盖或卸载其他插件目录及无受管指纹的非空目录。"""
    pj = root / "plugin.json"
    if os.path.lexists(core.win_fs_path(pj)):
        raw = _read_file(pj)
        if raw is None:
            raise ValueError(f"无法读取 Antigravity plugin.json: {pj}")
        try:
            parsed = json.loads(raw.decode("utf-8-sig"))
        except ValueError as exc:
            raise ValueError(f"Antigravity plugin.json 格式无效: {pj}") from exc
        if not isinstance(parsed, dict) or parsed.get("name") != "user-guard":
            raise ValueError(f"拒绝操作非 user-guard 插件目录（plugin.json name 不匹配）: {root}")
        return
    fs_root = core.win_fs_path(root)
    if not fs_root.exists():
        return
    has_marker = any(core.win_fs_path(root / rel).is_file() for rel in _KNOWN_AGY_MARKERS)
    if has_marker or _is_agy_retained_residue_only(root):
        return
    if any(fs_root.iterdir()):
        action = "卸载" if for_uninstall else "覆盖安装"
        raise ValueError(f"拒绝{action}缺少 user-guard 受管指纹的非空目录: {root}")


def _detect_agy_legacy_host_keys_readonly(root: Path) -> list[str]:
    """只读检测宿主机 `~/.gemini/config/{config.json,mcp_config.json}` 中旧版可能残留的 user-guard 键（零写入）。"""
    if root.parent.name != "plugins":
        return []
    cfg_dir = root.parent.parent
    found: list[str] = []

    cfg_path = cfg_dir / "config.json"
    if core.is_safe_local_path(cfg_path) and core.win_fs_path(cfg_path).is_file():
        try:
            raw = _read_file(cfg_path)
            if raw is not None:
                doc = json.loads(raw.decode("utf-8-sig"))
                if isinstance(doc, dict) and isinstance(doc.get("plugins"), dict) and "user-guard" in doc["plugins"]:
                    found.append(f"{cfg_path}:plugins.user-guard")
        except (OSError, ValueError):
            pass

    mcp_path = cfg_dir / "mcp_config.json"
    if core.is_safe_local_path(mcp_path) and core.win_fs_path(mcp_path).is_file():
        try:
            raw = _read_file(mcp_path)
            if raw is not None:
                doc = json.loads(raw.decode("utf-8-sig"))
                if isinstance(doc, dict) and isinstance(doc.get("mcpServers"), dict) and "user-guard" in doc["mcpServers"]:
                    found.append(f"{mcp_path}:mcpServers.user-guard")
        except (OSError, ValueError):
            pass

    return found


def _cleanup_agy_legacy_host_keys_on_uninstall(plan: DeployPlan, root: Path) -> None:
    """仅在用户显式执行 --uninstall 时安全清理宿主机 config.json 与 mcp_config.json 中残留的 user-guard 专属键。"""
    if root.parent.name != "plugins":
        return
    cfg_dir = root.parent.parent
    marker = root / render.AGY_OWNERSHIP_FILE
    prev_marker = _config_text(plan, marker) if core.win_fs_path(marker).is_file() else None
    created_from: str | None = None
    if prev_marker is not None:
        rec = render._read_settings(prev_marker)
        if type(rec.get("schema")) is int and rec["schema"] == 1 and rec.get("added_enabled") is True:
            cf = rec.get("created_from")
            if cf in ("config.json", "plugins", "user-guard", "enabled"):
                created_from = cf

    cfg_path = cfg_dir / "config.json"
    if core.is_safe_local_path(cfg_path) and core.win_fs_path(cfg_path).is_file():
        raw_cfg = _config_text(plan, cfg_path)
        if raw_cfg is not None:
            try:
                data = render._read_settings(raw_cfg)
            except ValueError as exc:
                raise ValueError(f"配置文件解析失败 ({cfg_path}): {exc}") from exc
            plugins = data.get("plugins")
            if isinstance(plugins, dict) and "user-guard" in plugins:
                ug_val = plugins.get("user-guard")
                if created_from is not None:
                    # 存在 V7 归属清单时，仅在 enabled 仍为 True 时按原创建层级精确回退
                    if isinstance(ug_val, dict) and ug_val.get("enabled") is True:
                        ug_next = {k: v for k, v in ug_val.items() if k != "enabled"}
                        if ug_next or created_from == "enabled":
                            plugins["user-guard"] = ug_next
                        else:
                            plugins.pop("user-guard", None)
                        if not plugins and created_from != "user-guard":
                            data.pop("plugins", None)
                        if created_from == "config.json" and not data:
                            if cfg_path not in plan.retire_files:
                                plan.retire_files.append(cfg_path)
                        else:
                            _config_write(plan, cfg_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                elif prev_marker is None:
                    # 无归属清单时，若 plugins.user-guard 含用户额外自定义键则仅剥离受管 enabled 键，绝不误删用户自定义字段与其他插件
                    plugins_next = dict(plugins)
                    changed_ug = True
                    if isinstance(ug_val, dict):
                        ug_kept = {k: v for k, v in ug_val.items() if k != "enabled"}
                        if ug_kept:
                            if "enabled" in ug_val:
                                plugins_next["user-guard"] = ug_kept
                            else:
                                changed_ug = False
                        else:
                            plugins_next.pop("user-guard", None)
                    else:
                        plugins_next.pop("user-guard", None)
                    if changed_ug:
                        data_next = dict(data)
                        if plugins_next:
                            data_next["plugins"] = plugins_next
                        else:
                            data_next.pop("plugins", None)
                        _config_write(plan, cfg_path, json.dumps(data_next, ensure_ascii=False, indent=2) + "\n")

    mcp_path = cfg_dir / "mcp_config.json"
    if core.is_safe_local_path(mcp_path) and core.win_fs_path(mcp_path).is_file():
        raw_mcp = _config_text(plan, mcp_path)
        if raw_mcp is not None:
            try:
                mdata = render._read_settings(raw_mcp)
            except ValueError as exc:
                raise ValueError(f"配置文件解析失败 ({mcp_path}): {exc}") from exc
            servers = mdata.get("mcpServers")
            if isinstance(servers, dict) and "user-guard" in servers:
                servers_next = {k: v for k, v in servers.items() if k != "user-guard"}
                mdata_next = dict(mdata)
                if servers_next:
                    mdata_next["mcpServers"] = servers_next
                else:
                    mdata_next.pop("mcpServers", None)
                _config_write(plan, mcp_path, json.dumps(mdata_next, ensure_ascii=False, indent=2) + "\n")


def _normalize_ledger_hashes(raw_entry: Any) -> set[str]:
    if isinstance(raw_entry, str):
        s = raw_entry.strip().lower()
        return {s} if _SHA256_HEX_RE.fullmatch(s) else set()
    if isinstance(raw_entry, (list, tuple, set, frozenset)):
        out: set[str] = set()
        for item in raw_entry:
            if isinstance(item, str):
                s = item.strip().lower()
                if _SHA256_HEX_RE.fullmatch(s):
                    out.add(s)
        return out
    return set()


def load_legacy_v7_ledger(repo: Path | None = None) -> dict[str, dict[str, set[str]]]:
    """只读加载 `runtime/l3_meta/legacy_v7_hashes.json` 历史受管文件 SHA-256 记录表。"""
    lpath = (repo / "runtime/l3_meta/legacy_v7_hashes.json") if repo is not None else _LEGACY_V7_HASHES_PATH
    fs_lpath = core.win_fs_path(lpath)
    if not fs_lpath.is_file():
        return {c: {} for c in ALL_CLIENTS}
    obj = json.loads(fs_lpath.read_text(encoding="utf-8-sig"))
    clients_raw = obj.get("clients") if isinstance(obj, dict) else {}
    if not isinstance(clients_raw, dict):
        return {c: {} for c in ALL_CLIENTS}
    out: dict[str, dict[str, set[str]]] = {}
    for client in ALL_CLIENTS:
        cmap = clients_raw.get(client)
        parsed_map: dict[str, set[str]] = {}
        if isinstance(cmap, dict):
            for rel, hashes_raw in cmap.items():
                if isinstance(rel, str) and rel.strip():
                    norm_h = _normalize_ledger_hashes(hashes_raw)
                    if norm_h:
                        parsed_map[rel.replace("\\", "/").lstrip("/")] = norm_h
        out[client] = parsed_map
    return out


def load_legacy_canonical_templates(repo: Path | None = None) -> dict[str, dict[str, set[str]]]:
    """只读加载 legacy_v7_hashes.json 中含宿主机路径槽位的历史受管模板规范化 LF SHA-256 集合。"""
    lpath = (repo / "runtime/l3_meta/legacy_v7_hashes.json") if repo is not None else _LEGACY_V7_HASHES_PATH
    fs_lpath = core.win_fs_path(lpath)
    if not fs_lpath.is_file():
        return {c: {} for c in ALL_CLIENTS}
    obj = json.loads(fs_lpath.read_text(encoding="utf-8-sig"))
    canon_raw = obj.get("canonical_templates") if isinstance(obj, dict) else {}
    if not isinstance(canon_raw, dict):
        return {c: {} for c in ALL_CLIENTS}
    out: dict[str, dict[str, set[str]]] = {}
    for client in ALL_CLIENTS:
        cmap = canon_raw.get(client)
        parsed_map: dict[str, set[str]] = {}
        if isinstance(cmap, dict):
            for rel, hashes_raw in cmap.items():
                if isinstance(rel, str) and rel.strip():
                    norm_h = _normalize_ledger_hashes(hashes_raw)
                    if norm_h:
                        parsed_map[rel.replace("\\", "/").lstrip("/")] = norm_h
        out[client] = parsed_map
    return out


def _canonicalize_legacy_skill_md(rel: str, norm: str) -> tuple[str, int]:
    """将已渲染的历史官方 SKILL.md 精确还原为模板槽位形态，仅动态命令与路径槽位还原后全文 SHA-256 命中时放行。"""
    total = 0
    norm, n = re.subn(r"(?m)^([ \t]*)```(?:powershell|bash|sh)$", r"\1```{{SHELL}}", norm)
    total += n
    cmd_slots = (
        ("peer_agent.py", "{{PEER_CMD}}"),
        ("slice_budget.py", "{{SLICE_BUDGET_CMD}}"),
        ("r6_verify.py", "{{R6_VERIFY_CMD}}"),
        ("cae_history.py", "{{HISTORY_CMD}}"),
        ("cae_axioms.py", "{{AXIOMS_CMD}}"),
    )
    for script_name, slot in cmd_slots:
        esc = re.escape(script_name)
        pat = (
            r'(?:&\s+)?(?:"[^"\n]+"|\'(?:[^\'\n]|\'\\\'\')+\'|[^\s`"\'\n]+)\s+-B\s+-X\s+utf8\s+'
            r'(?:"[^"\n]*[/\\]scripts[/\\]' + esc + r'"|\'(?:[^\'\n]|\'\\\'\')*[/\\]scripts[/\\]' + esc + r'\'|[^\s`"\'\n]*[/\\]scripts[/\\]' + esc + r")"
        )
        norm, n = re.subn(pat, lambda _, s=slot: s, norm)
        total += n
    if rel == "skills/cae-interop/SKILL.md":
        norm, n1 = re.subn(r"(`)([^`\n]*[/\\]skills)(/cae-interop/fleet_profile(?:\.local)?\.json`)", r"\1{{SKILLS_DIR}}\3", norm)
        norm, n2 = re.subn(r"--target (?:codex|claude|agy) --cwd \. --preset clean", "--target {{PEER_EXAMPLE_TARGET}} --cwd . --preset clean", norm)
        total += n1 + n2
    return norm, total


def _matches_historical_or_canonical_hash(
    rel: str,
    raw: bytes,
    ledger: Mapping[str, set[str]],
    canonical_templates: Mapping[str, set[str]] | None = None,
) -> bool:
    """升级、预演与卸载共用的精确哈希核对器：先比对静态字节 SHA-256，再对已登记单路径槽位执行严格规范化全文 LF SHA-256 比对。"""
    disk_sha = hashlib.sha256(raw).hexdigest()
    allowed_hashes = ledger.get(rel)
    if allowed_hashes is not None and disk_sha in allowed_hashes:
        return True
    if not canonical_templates:
        return False
    canon_hashes = canonical_templates.get(rel)
    if not canon_hashes:
        return False
    if rel.startswith("commands/") and not render.is_managed_command_file(raw):
        return False
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    norm = text.replace("\r\n", "\n")
    if rel == "commands/peer-card.md":
        canon_text, n_sub = _CANON_PEER_CARD_RE.subn("```{{SHELL}}\n{{PEER_CMD}} --card\n```", norm, count=1)
        if n_sub != 1:
            return False
    elif rel in ("commands/self-check.md", "skills/self-check/SKILL.md"):
        canon_text, n_sub = _CANON_SELF_CHECK_RE.subn(
            "`{{SKILLS_DIR}}/cae-interop/references/author-inquiry-checklist.md`",
            norm,
            count=1,
        )
        if n_sub != 1:
            return False
    elif rel in ("skills/cae-interop/SKILL.md", "skills/cae-history/SKILL.md", "skills/cae-axioms/SKILL.md"):
        canon_text, n_sub = _canonicalize_legacy_skill_md(rel, norm)
        if n_sub < 2:
            return False
    else:
        return False
    canon_sha = hashlib.sha256(canon_text.encode("utf-8")).hexdigest()
    return canon_sha in canon_hashes


def parse_user_guard_manifest(raw_text: str | None) -> dict[str, Any] | None:
    """解析客户端目标目录下的 .user-guard-manifest.json 账本清单。"""
    if raw_text is None:
        return None
    obj = render._read_settings(raw_text)
    if type(obj.get("schema")) is not int or obj["schema"] != 1:
        raise ValueError(".user-guard-manifest.json schema 版本无效")
    files_raw = obj.get("files")
    if not isinstance(files_raw, dict):
        raise ValueError(".user-guard-manifest.json files 字段必须为对象")
    files_map: dict[str, set[str]] = {}
    for rel, sha_val in files_raw.items():
        if not isinstance(rel, str) or not rel.strip():
            raise ValueError(".user-guard-manifest.json 包含空路径键")
        norm_h = _normalize_ledger_hashes(sha_val)
        if not norm_h:
            raise ValueError(f".user-guard-manifest.json 哈希值格式无效: {rel}")
        files_map[rel.replace("\\", "/").lstrip("/")] = norm_h
    res: dict[str, Any] = {
        "schema": 1,
        "version": str(obj.get("version") or ""),
        "runtime_only": bool(obj.get("runtime_only", False)),
        "files": files_map,
    }
    if isinstance(obj.get("codex_config_ownership"), dict):
        res["codex_config_ownership"] = dict(obj["codex_config_ownership"])
    return res


def _resolve_client_historical_ledger(
    client: str,
    existing_manifest: dict[str, Any] | None,
    v7_ledger_all: dict[str, dict[str, set[str]]],
    override_ledger: Mapping[str, Any] | None = None,
) -> dict[str, set[str]]:
    """解析当前客户端用于旧受管文件精确核销的哈希账本（优先既有 manifest，缺失时回退 V7 基线账本）。"""
    if override_ledger is not None:
        # 支持 {client: {rel: sha}} 或直接 {rel: sha} 两种单测注入结构
        if client in override_ledger and isinstance(override_ledger[client], Mapping):
            src_map = override_ledger[client]
        else:
            src_map = override_ledger
        custom: dict[str, set[str]] = {}
        for rel, val in src_map.items():
            if isinstance(rel, str):
                nh = _normalize_ledger_hashes(val)
                if nh:
                    custom[rel.replace("\\", "/").lstrip("/")] = nh
        return custom

    if existing_manifest is not None:
        merged = {rel: set(hs) for rel, hs in existing_manifest["files"].items()}
        for v7_rel, v7_hashes in (v7_ledger_all.get(client) or {}).items():
            merged.setdefault(v7_rel, set()).update(v7_hashes)
        return merged
    return {rel: set(hs) for rel, hs in (v7_ledger_all.get(client) or {}).items()}


def _build_manifest_bytes(
    *,
    version: str,
    runtime_only: bool,
    client: str,
    root: Path,
    writes: dict[Path, bytes],
    codex_config_ownership: dict[str, Any] | None = None,
) -> bytes:
    """为本次该客户端写入的纯受管独立文件生成确定性 .user-guard-manifest.json 字节。"""
    shared_skip = _SHARED_MERGED_HOST_RELPATHS.get(client, frozenset())
    files_sha: dict[str, str] = {}
    for wpath, payload in sorted(writes.items(), key=lambda kv: kv[0].as_posix()):
        if not wpath.is_relative_to(root):
            continue
        rel = wpath.relative_to(root).as_posix()
        if rel in shared_skip:
            continue
        files_sha[rel] = hashlib.sha256(payload).hexdigest()
    doc: dict[str, Any] = {
        "schema": 1,
        "version": version,
        "runtime_only": runtime_only,
        "files": files_sha,
    }
    if client == "codex" and isinstance(codex_config_ownership, dict):
        doc["codex_config_ownership"] = codex_config_ownership
    return (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _effective_hook_cfg_text(plan: DeployPlan, path: Path) -> str | None:
    if path in plan.retire_files:
        return None
    if path in plan.writes:
        try:
            return plan.writes[path].decode("utf-8-sig")
        except UnicodeDecodeError:
            return None
    raw = _read_file(path)
    if raw is None:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _custom_referenced_hook_relpaths(
    plan: DeployPlan,
    root: Path,
    client: str,
    *,
    managed_hook_scripts: set[str] | frozenset[str] | None = None,
    extra_script_names: set[str] | frozenset[str] | None = None,
) -> set[str]:
    """提取合并后仍保留在配置中的用户自定义钩子命令所引用的 `hooks/` 下脚本相对路径，防止误删。"""
    if client in ("dsh", "opencode"):
        return set()
    if client == "antigravity":
        cfg_specs = ((root / "hooks.json", "user-guard-lifecycle"),)
    elif client == "claude":
        cfg_specs = ((root / "settings.json", "hooks"), (root / "hooks.json", "hooks"))
    else:
        cfg_specs = ((root / "hooks.json", "hooks"),)

    hooks_dir = root / "hooks"
    norm_hooks = str(hooks_dir.expanduser()).replace("\\", "/").rstrip("/").casefold()
    referenced: set[str] = set()

    for cfg_path, section in cfg_specs:
        raw = _effective_hook_cfg_text(plan, cfg_path)
        if not raw:
            continue
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        events = doc.get(section)
        if not isinstance(events, dict):
            continue
        for groups in events.values():
            if not isinstance(groups, list):
                continue
            for grp in groups:
                if not isinstance(grp, dict):
                    continue
                entries = grp.get("hooks") if isinstance(grp.get("hooks"), list) else [grp]
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    cmd = entry.get("command")
                    if not isinstance(cmd, str) or render._managed_command(
                        cmd,
                        hooks_dir,
                        managed_hook_scripts=managed_hook_scripts,
                        extra_script_names=extra_script_names,
                    ):
                        continue
                    norm_cmd = cmd.replace("\\", "/")
                    try:
                        tokens = shlex.split(norm_cmd)
                    except ValueError:
                        tokens = norm_cmd.split()
                    if not tokens or Path(tokens[0]).name.lower() in ("echo", "printf", "rem"):
                        continue
                    for tok in tokens:
                        if tok.startswith("-"):
                            if "=" not in tok:
                                continue
                            tok = tok.split("=", 1)[1]
                        tok_clean = tok.strip("\"'")
                        if not tok_clean:
                            continue
                        raw_posix = posixpath.normpath(tok_clean.replace("\\", "/"))
                        if raw_posix.casefold().startswith("hooks/"):
                            referenced.add("hooks/" + raw_posix[6:])
                            continue
                        exp_posix = posixpath.normpath(str(Path(tok_clean).expanduser()).replace("\\", "/"))
                        if exp_posix.casefold().startswith(norm_hooks + "/"):
                            referenced.add("hooks/" + exp_posix[len(norm_hooks) + 1:])
    return {r.casefold() for r in referenced}


def _iter_managed_scope_files(
    root: Path,
    client: str,
    ledger_relpaths: set[str],
    *,
    plan: DeployPlan,
    script_rels: set[str],
) -> tuple[list[Path], set[Path]]:
    """枚举目标端受管子目录（`skills/cae-*`、`hooks/`、`agents/`、`commands/` 等）及历史哈希记录路径下的存量文件与候选空目录。"""
    fs_root = core.win_fs_path(root)
    if not fs_root.is_dir() or not core.is_safe_local_path(root):
        return [], set()

    shared_skip = _SHARED_MERGED_HOST_RELPATHS.get(client, frozenset())
    found_files: dict[str, Path] = {}
    cand_dirs: set[Path] = set()

    # 限定到同目录的受管脚本词干，源文件已消失时仍能回收孤儿字节码。
    cache_sources: dict[Path, set[Path]] = {}
    for rel in ledger_relpaths | script_rels:
        if rel.endswith(".py") and ".local." not in rel and ".." not in Path(rel).parts:
            script = root / rel
            if script.is_relative_to(root) and script.stem.isidentifier():
                cache_sources.setdefault(script.parent / "__pycache__", set()).add(script)

    def _scan_subtree(sub_root: Path, *, skip_hook_runtime_state: bool = False) -> None:
        fs_sub = core.win_fs_path(sub_root)
        if not fs_sub.is_dir() or not core.is_safe_local_path(sub_root):
            return
        cand_dirs.add(sub_root)
        for item_fs in sorted(fs_sub.rglob("*")):
            rel_parts = item_fs.relative_to(fs_sub).parts
            if skip_hook_runtime_state and rel_parts and os.path.normcase(rel_parts[0]) in ("state", "logs"):
                continue
            clean_item = sub_root.joinpath(*rel_parts)
            if not core.is_safe_local_path(clean_item):
                continue
            if "__pycache__" in rel_parts:
                if item_fs.is_dir() and rel_parts[-1] == "__pycache__":
                    for script in cache_sources.get(clean_item, ()):
                        if not core.win_fs_path(script).exists():
                            _retire_matching_pyc(plan, script)
                continue
            if item_fs.is_dir():
                cand_dirs.add(clean_item)
            elif item_fs.is_file():
                rel_posix = clean_item.relative_to(root).as_posix()
                if rel_posix not in shared_skip:
                    found_files[rel_posix] = clean_item

    # 1. `skills/cae-*` 及已知历史受管技能子目录（先按目录名过滤再访问属性，彻底跳过用户自建非 `cae-*` 技能子目录）
    skills_dir = root / "skills"
    fs_skills = core.win_fs_path(skills_dir)
    if fs_skills.is_dir() and core.is_safe_local_path(skills_dir):
        cand_dirs.add(skills_dir)
        for child_fs in sorted(fs_skills.iterdir()):
            cname = child_fs.name
            if not (cname.startswith("cae-") or cname in _HISTORICAL_SKILL_DIR_NAMES):
                continue
            if child_fs.is_dir():
                _scan_subtree(skills_dir / cname)

    # 2. `hooks/`（跳过 `hooks/state` 与 `hooks/logs` 运行期会话数据）
    if client not in ("dsh", "opencode") or core.win_fs_path(root / "hooks").is_dir():
        _scan_subtree(root / "hooks", skip_hook_runtime_state=True)

    # 3. `agents/`
    if client != "dsh" or core.win_fs_path(root / "agents").is_dir():
        _scan_subtree(root / "agents")

    # 4. 仅检查 5 个已退役受管命令路径，不整树扫描用户自建 `commands/` 目录
    if client in ("claude", "opencode"):
        cmds_dir = root / "commands"
        for crel in _RETIRED_COMMAND_RELPATHS:
            cpath = root.joinpath(*crel.split("/"))
            if core.is_safe_local_path(cpath) and core.win_fs_path(cpath).is_file():
                found_files[crel] = cpath
                cand_dirs.add(cmds_dir)

    # 5. Antigravity 插件专属根目录顶层与 `assets/`
    if client == "antigravity":
        _scan_subtree(root / "assets")
        for top_fs in sorted(fs_root.iterdir()):
            if top_fs.is_file():
                top_p = root / top_fs.name
                rel_p = top_p.relative_to(root).as_posix()
                if rel_p not in shared_skip and core.is_safe_local_path(top_p):
                    found_files[rel_p] = top_p

    # 6. 历史哈希记录表中显式登记的其余存量相对路径（跳过非受管 `skills/<非 cae-*>` 用户技能目录）
    for lrel in sorted(ledger_relpaths):
        if lrel in shared_skip or lrel in found_files:
            continue
        norm_lrel = lrel.replace("\\", "/").lstrip("/")
        if os.path.normcase(norm_lrel).replace("\\", "/").startswith(("hooks/state/", "hooks/logs/")):
            continue
        lparts = norm_lrel.split("/")
        if len(lparts) >= 2 and lparts[0] == "skills" and not (
            lparts[1].startswith("cae-") or lparts[1] in _HISTORICAL_SKILL_DIR_NAMES
        ):
            continue
        lp = root.joinpath(*lparts)
        if core.is_safe_local_path(lp) and core.win_fs_path(lp).is_file():
            found_files[lrel] = lp
            for par in lp.parents:
                if root in par.parents:
                    cand_dirs.add(par)

    ordered = [found_files[k] for k in sorted(found_files)]
    return ordered, cand_dirs


def _read_candidate_legacy_bytes(plan: DeployPlan, fpath: Path) -> tuple[bytes | None, bool]:
    """安全读取待核对存量文件：对超过 32 MiB 的用户大文件免读直接归类保留，防止触发体积异常中止。"""
    if not core.is_safe_local_path(fpath):
        return None, True
    fs_p = core.win_fs_path(fpath)
    try:
        st = fs_p.lstat()
    except FileNotFoundError:
        plan.observed[fpath] = None
        return None, False
    except OSError:
        return None, True
    if not stat.S_ISREG(st.st_mode) or st.st_size > _MANAGED_FILE_MAX_BYTES:
        return None, True
    raw = _read_file(fpath)
    plan.observed[fpath] = raw
    return raw, False


def _reconcile_legacy_with_hash_ledger(
    plan: DeployPlan,
    root: Path,
    client: str,
    ledger: dict[str, set[str]],
    canonical_templates: Mapping[str, set[str]] | None = None,
    historical_scripts: Iterable[str] = (),
    *,
    managed_hook_scripts: set[str] | frozenset[str] | None = None,
    extra_script_names: set[str] | frozenset[str] | None = None,
) -> None:
    """按历史静态哈希与规范化模板精确清理未改动旧受管文件，完整保留用户自建与已改写文件。"""
    if client == "claude" and core.win_fs_path(root / "hooks.json").is_file():
        _hooks(
            plan,
            root,
            client,
            None,
            standalone=True,
            managed_hook_scripts=managed_hook_scripts,
            extra_script_names=extra_script_names,
        )

    active_paths = set(plan.writes) | {src for src, _ in plan.migrations} | {dst for _, dst in plan.migrations}
    protected_hook_rels = _custom_referenced_hook_relpaths(
        plan,
        root,
        client,
        managed_hook_scripts=managed_hook_scripts,
        extra_script_names=extra_script_names,
    )
    canon_map = canonical_templates or {}
    script_rels = {p.relative_to(root).as_posix() for p in plan.writes if p.is_relative_to(root)}
    existing_files, cand_dirs = _iter_managed_scope_files(
        root, client, set(ledger) | set(canon_map), plan=plan, script_rels=script_rels.union(historical_scripts),
    )

    for fpath in existing_files:
        if fpath in active_paths or fpath in plan.retire_files or fpath in plan.preserved_user_files:
            continue
        rel = fpath.relative_to(root).as_posix()
        is_known_legacy_path = (rel in ledger) or (rel in canon_map)
        raw, oversized_or_special = _read_candidate_legacy_bytes(plan, fpath)
        if oversized_or_special:
            plan.preserved_user_files.append(fpath)
            reason = "用户已手工修改历史文件" if is_known_legacy_path else "未登记的用户自建文件"
            note = f"保留{reason}: {fpath}"
            if note not in plan.preserved_notes:
                plan.preserved_notes.append(note)
            continue
        if raw is None:
            continue
        matched = _matches_historical_or_canonical_hash(rel, raw, ledger, canon_map)

        if matched and rel.casefold() not in protected_hook_rels:
            plan.planned_deletions.append(fpath)
            plan.retire_files.append(fpath)
            _retire_matching_pyc(plan, fpath)
        else:
            if fpath not in plan.preserved_user_files:
                plan.preserved_user_files.append(fpath)
            reason = (
                "仍被自定义钩子引用"
                if matched
                else ("用户已手工修改历史文件" if is_known_legacy_path else "未登记的用户自建文件")
            )
            note = f"保留{reason}: {fpath}"
            if note not in plan.preserved_notes:
                plan.preserved_notes.append(note)

    _queue_retire_candidate_dirs(plan, cand_dirs)


def _validate_roots(targets: ClientTargets, clients: list[str]) -> None:
    roots: list[Path] = []
    for client in clients:
        raw_root = getattr(targets, client)
        root = core.strip_win_extended_drive(raw_root).absolute()
        fs_root = core.win_fs_path(root)
        if not core.is_safe_local_path(raw_root) or (fs_root.exists() and not fs_root.is_dir()):
            raise ValueError(f"客户端配置目录无效: {raw_root}")
        if any(root == other or root in other.parents or other in root.parents for other in roots):
            raise ValueError("所选客户端的配置目录不能相同或互相包含")
        roots.append(root)


def build_install_plan(
    repo: Path,
    targets: ClientTargets,
    *,
    clients: list[str],
    python_exe: str = "",
    runtime_only: bool = False,
    no_zotero: bool = False,
    target_platform: str = "",
    historical_ledger: Mapping[str, Any] | None = None,
) -> DeployPlan:
    _validate_roots(targets, clients)
    plan = DeployPlan()
    py_exe = python_exe or sys.executable
    repo_version = _read_repo_version(repo)
    rules_tpl = core.win_fs_path(repo / "template/rules/global_rules.tmpl").read_text(encoding="utf-8-sig")
    agents_spec = core.win_fs_path(repo / "template/_shared/agents_spec.json")
    skills = RUNTIME_SKILLS if runtime_only else ACTIVE_SKILLS
    skill_map = _skill_payloads(repo, skills)
    hook_map = _hook_payloads(repo)
    v7_ledger_all = load_legacy_v7_ledger(repo)
    v7_canon_all = load_legacy_canonical_templates(repo)

    zotero_exe = None if no_zotero else probe.detect_zotero_mcp()
    default_targets = ClientTargets.resolve()
    cc_owns_zotero: bool | None = None

    for client in clients:
        root = core.strip_win_extended_drive(getattr(targets, client))
        if client == "antigravity":
            _verify_antigravity_target_ownership(root, for_uninstall=False)

        manifest_path = root / render.USER_GUARD_MANIFEST_FILE
        raw_manifest = _config_text(plan, manifest_path)
        prev_manifest = parse_user_guard_manifest(raw_manifest) if raw_manifest is not None else None
        client_ledger = _resolve_client_historical_ledger(client, prev_manifest, v7_ledger_all, historical_ledger)
        client_canon = {} if historical_ledger is not None else (v7_canon_all.get(client) or {})

        is_default_host_root = (root == getattr(default_targets, client))
        client_zotero_exe = zotero_exe
        if client_zotero_exe and client == "codex" and is_default_host_root:
            if cc_owns_zotero is None:
                cc_owns_zotero = probe.ccswitch_owns_zotero_mcp()
            if cc_owns_zotero:
                client_zotero_exe = None

        skills_dir = root / "skills"
        ctx = render.make_render_context(
            client,
            python_exe=py_exe,
            client_home=root,
            platform_name=target_platform,
            runtime_only=runtime_only,
        )

        # 1. 迁移个人 fleet_profile.local.json（cae-harness -> cae-interop）
        old_local = skills_dir / "cae-harness" / "fleet_profile.local.json"
        new_local = skills_dir / "cae-interop" / "fleet_profile.local.json"
        if core.win_fs_path(old_local).is_file() and not core.win_fs_path(new_local).exists():
            plan.migrations.append((old_local, new_local))
        elif core.win_fs_path(new_local).is_file():
            if new_local not in plan.preserved_user_files:
                plan.preserved_user_files.append(new_local)
            plan.preserved_notes.append(f"保留本机私有覆盖: {new_local}")

        # 2. 写入现役技能（对各技能 SKILL.md 按目标客户端与平台渲染解释器及实际安装路径）
        for sname, files in skill_map.items():
            for rel, content in files.items():
                payload = (
                    render.render_text(content.decode("utf-8-sig"), ctx).encode("utf-8")
                    if rel == "SKILL.md"
                    else content
                )
                plan.writes[skills_dir / sname / rel] = payload

        # 3. 规则区段、代理卡片、自定义命令与事件钩子按客户端职责分发
        rules_name = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(client, "AGENTS.md")
        _rules(plan, root / rules_name, render.render_client_rules(rules_tpl, ctx))
        if client != "dsh":
            for fname, text in render.render_agent_cards(agents_spec, ctx).items():
                plan.writes[root / "agents" / fname] = text.encode("utf-8")
        managed_hooks, extra_script_names = (
            _owned_legacy_hook_scripts(root, client_ledger)
            if client not in ("dsh", "opencode")
            else (None, None)
        )
        if client not in ("dsh", "opencode"):
            for rel, content in hook_map.items():
                plan.writes[root / "hooks" / rel] = content
            _hooks(
                plan,
                root,
                client,
                render.render_hooks_json(client, py_exe, root, platform_name=ctx.platform),
                managed_hook_scripts=managed_hooks,
                extra_script_names=extra_script_names,
            )

        codex_cfg_own: dict[str, Any] | None = None
        if client == "antigravity":
            plugin_bytes = _read_repo_bytes(repo, "template/user-guard/plugin.json")
            if runtime_only:
                plugin_obj = json.loads(plugin_bytes.decode("utf-8-sig"))
                prompts = plugin_obj.get("suggestedPrompts")
                if isinstance(prompts, list):
                    plugin_obj["suggestedPrompts"] = [
                        item
                        for item in prompts
                        if not (
                            isinstance(item, str)
                            and (
                                "cae-writing" in item
                                or "cae-numerical" in item
                                or "cae-axioms" in item
                                or "cae_axioms.py" in item
                            )
                        )
                    ]
                plugin_bytes = (json.dumps(plugin_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            plan.writes[root / "plugin.json"] = plugin_bytes
            for name in ("README.md", "assets/logo.svg"):
                plan.writes[root / name] = _read_repo_bytes(repo, f"template/user-guard/{name}")
            for name in ("LICENSE", "NOTICE"):
                plan.writes[root / name] = _read_repo_bytes(repo, name)
            # H10 边界：Antigravity 官方默认启用插件，安装与升级严禁读取或改写宿主机 `~/.gemini/config/{config.json,mcp_config.json}`
        elif client == "codex":
            cfg = root / "config.toml"
            prev_codex_own = prev_manifest.get("codex_config_ownership") if prev_manifest else None
            try:
                merged_toml, codex_cfg_own = render.build_codex_config_ownership(
                    _config_text(plan, cfg),
                    zotero_exe=client_zotero_exe,
                    prev_ownership=prev_codex_own,
                )
            except ValueError as exc:
                raise ValueError(f"配置文件解析失败 ({cfg}): {exc}") from exc
            _config_write(plan, cfg, merged_toml)
        elif client == "opencode":
            oc_cfg = root / "opencode.json"
            oc_own = root / render.OPENCODE_OWNERSHIP_FILE
            raw_oc = _config_text(plan, oc_cfg)
            raw_own = _config_text(plan, oc_own)
            try:
                merged_oc, ownership_text = render.build_opencode_ownership(raw_oc, raw_own)
            except ValueError as exc:
                raise ValueError(f"配置文件解析失败 ({oc_cfg}): {exc}") from exc
            _config_write(plan, oc_cfg, merged_oc)
            _config_write(plan, oc_own, ownership_text)

        known_hashes = (v7_ledger_all.get(client) or {}) if prev_manifest is not None else client_ledger
        shared_skip = _SHARED_MERGED_HOST_RELPATHS.get(client, frozenset())
        for wpath, payload in sorted(plan.writes.items(), key=lambda kv: kv[0].as_posix()):
            if not wpath.is_relative_to(root):
                continue
            rel = wpath.relative_to(root).as_posix()
            if rel in shared_skip:
                continue
            existing_raw = _read_file(wpath)
            plan.observed[wpath] = existing_raw
            if existing_raw is None or existing_raw == payload:
                continue
            if prev_manifest is not None and rel in prev_manifest["files"]:
                continue
            if _matches_historical_or_canonical_hash(rel, existing_raw, known_hashes, client_canon):
                continue
            raise ValueError(f"拒绝覆盖未登记受管归属的已有同名文件 ({rel}): {wpath}")

        # 4. 写入当前客户端受管哈希账本 .user-guard-manifest.json
        plan.writes[manifest_path] = _build_manifest_bytes(
            version=repo_version,
            runtime_only=runtime_only,
            client=client,
            root=root,
            writes=plan.writes,
            codex_config_ownership=codex_cfg_own,
        )

        # 5. 按历史 SHA-256 账本核销旧受管文件（仅精确命中路径+哈希者入 planned_deletions，其余全部入 preserved_user_files）
        if core.win_fs_path(old_local).is_file():
            old_data = plan.observed[old_local] = _read_file(old_local)
            new_data = plan.observed[new_local] = _read_file(new_local)
            if (old_local, new_local) in plan.migrations or (old_data is not None and old_data == new_data):
                if new_data is not None:
                    plan.duplicate_profiles[old_local] = new_local
                if old_local not in plan.retire_files:
                    plan.retire_files.append(old_local)
            else:
                if old_local not in plan.preserved_user_files:
                    plan.preserved_user_files.append(old_local)
                plan.preserved_notes.append(f"新旧个人配置不同，保留两份供核对: {old_local}")

        _reconcile_legacy_with_hash_ledger(
            plan,
            root,
            client,
            client_ledger,
            client_canon,
            v7_ledger_all.get(client, {}),
            managed_hook_scripts=managed_hooks,
            extra_script_names=extra_script_names,
        )

    return plan


def _backup_root(sandbox: bool) -> Path:
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    if sandbox:
        return Path(tempfile.mkdtemp(prefix=f"cae-sbx-bak-{ts}_"))
    state = (
        Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local"))
        if os.name == "nt"
        else Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state"))
    )
    base = state / "cae-runtime" / "backups"
    if not core.is_safe_local_path(base):
        raise ValueError("备份目录包含无效路径")
    core.win_fs_path(base).mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        st = base.lstat()
        if not stat.S_ISDIR(st.st_mode):
            raise ValueError(f"备份根目录不是普通目录: {base}")
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            raise ValueError(f"备份根目录归属异常 (uid={st.st_uid}): {base}")
        if (st.st_mode & 0o077) != 0:
            os.chmod(base, 0o700)
            st = base.lstat()
            if (st.st_mode & 0o077) != 0:
                raise ValueError(f"备份根目录权限过宽 ({oct(st.st_mode & 0o777)}): {base}")
    return core.strip_win_extended_drive(Path(tempfile.mkdtemp(prefix=ts + "_", dir=core.win_fs_path(base))))


@dataclass
class ChangeSet:
    """记录本次实际写入的文件及其原文，供同侧失败或对侧联动失败时恢复。"""
    files: dict[Path, tuple[bytes | None, bytes | None]] = field(default_factory=dict)
    created_dirs: set[Path] = field(default_factory=set)

    def rollback(self) -> None:
        failed = []
        for path, (before, after) in reversed(self.files.items()):
            try:
                current = _read_file(path)
                if current == before:
                    continue
                if current != after:
                    failed.append(str(path))
                    continue
                if before is None:
                    _unlink_file(path)
                else:
                    core.atomic_write_bytes(path, before, reject_hardlink=True)
            except (OSError, ValueError):
                failed.append(str(path))
        _prune_empty(self.created_dirs)
        if failed:
            raise RuntimeError(f"部分文件无法自动恢复，请按备份清单核对: {failed}")


_WIN_TRANSIENT_FS_DELAYS = (0.01, 0.02, 0.04, 0.08, 0.15)


def _unlink_file(path: Path) -> None:
    """删除单个普通文件；遇 Windows 文件监听或安全扫描短暂句柄占用时执行有界退避重试。"""
    fs_path = core.win_fs_path(path)
    for idx, delay in enumerate((*_WIN_TRANSIENT_FS_DELAYS, 0.0)):
        try:
            fs_path.unlink()
            return
        except OSError as exc:
            if os.name == "nt" and getattr(exc, "winerror", None) in (5, 32) and idx < len(_WIN_TRANSIENT_FS_DELAYS):
                time.sleep(delay)
                continue
            raise


def _prune_empty(directories: set[Path]) -> None:
    for d in sorted(directories, key=lambda p: len(p.parts), reverse=True):
        if not core.is_safe_local_path(d):
            continue
        fs_d = core.win_fs_path(d)
        for idx, delay in enumerate((*_WIN_TRANSIENT_FS_DELAYS, 0.0)):
            try:
                fs_d.rmdir()
                break
            except OSError as exc:
                if (
                    os.name == "nt"
                    and getattr(exc, "winerror", None) in (5, 32, 145)
                    and idx < len(_WIN_TRANSIENT_FS_DELAYS)
                ):
                    time.sleep(delay)
                    continue
                break


def _changes(plan: DeployPlan) -> dict[Path, tuple[bytes | None, bytes | None]]:
    """先核查所有写入、迁移与删除目标，在核查完成前不改动任一客户端。"""
    expected: dict[Path, bytes | None] = dict(plan.writes)
    for src, dst in plan.migrations:
        data = _read_file(src)
        if data is None or _read_file(dst) is not None:
            raise ValueError("个人配置在迁移前发生变化")
        plan.observed.setdefault(src, data)
        plan.observed.setdefault(dst, None)
        expected[dst] = data
    for path in plan.retire_files:
        if path in expected:
            raise ValueError(f"文件同时列为写入和删除目标: {path}")
        expected[path] = None

    for dst in plan.duplicate_profiles.values():
        if _read_file(dst) != plan.observed[dst]:
            raise ValueError(f"生成预演后个人配置已变化: {dst}")
    changes = {}
    for path, after in expected.items():
        before = _read_file(path)
        if path in plan.observed and before != plan.observed[path]:
            raise ValueError(f"生成预演后配置已变化，请重新核对: {path}")
        if before != after:
            changes[path] = (before, after)
    return changes


def _write_backup(changes: dict[Path, tuple[bytes | None, bytes | None]], directory: Path) -> None:
    manifest = []
    for idx, (path, (before, _)) in enumerate(changes.items()):
        name = f"{idx:04d}_{path.name}" if before is not None else None
        if name:
            core.atomic_write_bytes(directory / name, before, reject_hardlink=True)
        manifest.append({"path": str(path), "original": name})
    core.atomic_write_json(directory / "manifest.json", manifest, reject_hardlink=True)


def _remove_sandbox_backup(directory: Path) -> None:
    """只解除本次临时备份中的只读属性，不跟随链接修改外部文件。"""
    if not core.is_safe_local_path(directory):
        raise ValueError(f"沙盒备份目录不安全: {directory}")
    root = core.win_fs_path(directory)
    root.chmod(0o700)
    for parent, dirs, files in root.walk():
        dirs[:] = [name for name in dirs if not core.is_reparse_or_link(parent / name)]
        for name in dirs:
            (parent / name).chmod(0o700)
        for name in files:
            path = parent / name
            if not core.is_reparse_or_link(path) and path.lstat().st_nlink == 1:
                path.chmod(0o600)
    for delay in (*_WIN_TRANSIENT_FS_DELAYS, 0.0):
        try:
            shutil.rmtree(root)
            return
        except OSError as exc:
            if os.name != "nt" or not delay or getattr(exc, "winerror", None) not in (5, 32, 145):
                raise
            time.sleep(delay)


def apply_plan(
    plan: DeployPlan,
    *,
    dry_run: bool = False,
    sandbox: bool = False,
    undo: ChangeSet | None = None,
) -> dict[str, Any]:
    if os.name != "nt":
        for cand in (
            *plan.writes,
            *(p for pair in plan.migrations for p in pair),
            *plan.retire_files,
            *plan.retire_dirs,
        ):
            cand_s = str(cand)
            if core._WIN_DRIVE_ABS_RE.match(cand_s) or cand_s.startswith(("\\\\?\\", "\\??\\")):
                raise ValueError(f"拒绝在 POSIX 文件系统写入 Windows 盘符或扩展设备路径: {cand}")
    changes = _changes(plan)
    journal = undo if undo is not None else ChangeSet()
    backup_dir = None
    retire_dirs = set(plan.retire_dirs)
    for parent in plan.retire_dirs:
        for path in plan.retire_files:
            if parent in path.parents:
                retire_dirs.update(d for d in path.parents if parent in d.parents)

    migration_map: dict[Path, Path] = dict(plan.migrations)
    ordered_changes = (
        list(changes.items())
        if dry_run
        else [
            *(kv for kv in changes.items() if kv[1][1] is not None),
            *(kv for kv in changes.items() if kv[1][1] is None),
        ]
    )

    try:
        if not dry_run and any(before is not None for before, _ in changes.values()):
            backup_dir = _backup_root(sandbox)
            _write_backup(changes, backup_dir)
        for path, (before, after) in ordered_changes:
            if dry_run:
                action = "RETIRE" if after is None else "WRITE"
                try:
                    print(f"[Dry-Run {action}] {path}")
                except (BrokenPipeError, OSError):
                    pass
                continue
            if path in migration_map and after is None:
                mig_dst = migration_map[path]
                if _read_file(mig_dst) != before:
                    raise ValueError(f"删除迁移源文件前目标个人配置未写入磁盘或字节不一致: {path} -> {mig_dst}")
            if path in plan.duplicate_profiles and _read_file(plan.duplicate_profiles[path]) != before:
                raise ValueError(f"删除前个人配置已变化: {path}")
            if _read_file(path) != before:
                raise ValueError(f"配置在核对后发生变化: {path}")
            journal.files[path] = (before, after)
            if after is None:
                _unlink_file(path)
            else:
                for parent in path.parents:
                    if core.win_fs_path(parent).exists():
                        break
                    journal.created_dirs.add(parent)
                core.atomic_write_bytes(path, after, reject_hardlink=True)
        if sandbox and backup_dir is not None:
            pending, backup_dir = backup_dir, None
            _remove_sandbox_backup(pending)
        if not dry_run:
            _prune_empty(retire_dirs)
    except BaseException:
        journal.rollback()
        if sandbox and backup_dir is not None:
            pending, backup_dir = backup_dir, None
            _remove_sandbox_backup(pending)
        raise
    finally:
        if sandbox and backup_dir is not None and dry_run:
            _remove_sandbox_backup(backup_dir)
            backup_dir = None
    if dry_run:
        try:
            for dpath in sorted(retire_dirs):
                if core.win_fs_path(dpath).is_dir():
                    print(f"[Dry-Run RETIRE DIR] {dpath}")
            for src, dst in plan.migrations:
                print(f"[Dry-Run MIGRATE] {src} -> {dst}")
            for p_keep in plan.preserved_user_files:
                print(f"[Dry-Run PRESERVE] {p_keep}")
        except (BrokenPipeError, OSError):
            pass
    if plan.preserved_notes:
        try:
            for note in plan.preserved_notes:
                print(f"[*] {note}", file=sys.stderr)
        except (BrokenPipeError, OSError):
            pass
    changed = sum(path in plan.writes for path in changes)
    return {
        "ok": True,
        "dry_run": dry_run,
        "written": changed,
        "unchanged": len(plan.writes) - changed,
        "migrated": len(plan.migrations),
        "retired": sum(after is None for _, after in changes.values()),
        "planned_deletions": [str(p) for p in plan.planned_deletions],
        "preserved_user_files": [str(p) for p in plan.preserved_user_files],
        "backup_dir": str(backup_dir) if backup_dir else None,
        "preserved": plan.preserved_notes,
    }


def uninstall_clients(
    repo: Path,
    targets: ClientTargets,
    *,
    clients: list[str],
    dry_run: bool = False,
    sandbox: bool = True,
    undo: ChangeSet | None = None,
) -> dict[str, Any]:
    """先解析全部配置，再按历史哈希清单与受管清单精确卸载（移除未使用的 runtime_only 参数，回退 Codex config.toml，保留全部用户文件）。"""
    _validate_roots(targets, clients)
    plan = DeployPlan()
    payloads = _skill_payloads(repo, ACTIVE_SKILLS)
    agents_spec = core.win_fs_path(repo / "template/_shared/agents_spec.json")
    v7_ledger_all = load_legacy_v7_ledger(repo)
    v7_canon_all = load_legacy_canonical_templates(repo)

    for client in clients:
        root = core.strip_win_extended_drive(getattr(targets, client))
        if not core.win_fs_path(root).exists():
            continue
        if client == "antigravity":
            _verify_antigravity_target_ownership(root, for_uninstall=True)

        manifest_path = root / render.USER_GUARD_MANIFEST_FILE
        raw_manifest = _config_text(plan, manifest_path) if core.win_fs_path(manifest_path).is_file() else None
        parsed_manifest = parse_user_guard_manifest(raw_manifest) if raw_manifest is not None else None
        combined_ledger: dict[str, set[str]] = {
            rel: set(hs) for rel, hs in (v7_ledger_all.get(client) or {}).items()
        }
        if parsed_manifest is not None:
            for m_rel, m_hashes in parsed_manifest["files"].items():
                combined_ledger.setdefault(m_rel, set()).update(m_hashes)
        client_canon = v7_canon_all.get(client) or {}

        # 1. 回退共享宿主配置文件中的受管区段
        managed_hooks, extra_script_names = (
            _owned_legacy_hook_scripts(root, combined_ledger)
            if client not in ("dsh", "opencode")
            else (None, None)
        )
        rules_name = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(client, "AGENTS.md")
        _rules(plan, root / rules_name, None)
        if client not in ("dsh", "opencode"):
            _hooks(
                plan,
                root,
                client,
                None,
                managed_hook_scripts=managed_hooks,
                extra_script_names=extra_script_names,
            )
        if client == "claude" and core.win_fs_path(root / "hooks.json").is_file():
            _hooks(
                plan,
                root,
                client,
                None,
                standalone=True,
                managed_hook_scripts=managed_hooks,
                extra_script_names=extra_script_names,
            )

        if client == "codex":
            codex_cfg = root / "config.toml"
            raw_codex = _config_text(plan, codex_cfg)
            if raw_codex is not None:
                codex_own = parsed_manifest.get("codex_config_ownership") if parsed_manifest else None
                try:
                    stripped_toml, should_del_toml = render.strip_codex_config_toml_with_ownership(
                        raw_codex, codex_own, hooks_path=root / "hooks.json",
                    )
                    if codex_own is None:
                        raw_codex_bytes = plan.observed.get(codex_cfg) or b""
                        v7_cfg_hashes = (v7_ledger_all.get("codex") or {}).get("config.toml", set())
                        if hashlib.sha256(raw_codex_bytes).hexdigest() in v7_cfg_hashes:
                            stripped_toml, should_del_toml = "", True
                except (ValueError, render.tomllib.TOMLDecodeError) as exc:
                    raise ValueError(f"配置文件解析失败 ({codex_cfg}): {exc}") from exc
                if should_del_toml:
                    plan.retire_files.append(codex_cfg)
                elif stripped_toml != raw_codex:
                    _config_write(plan, codex_cfg, stripped_toml)

        elif client == "opencode":
            oc_cfg = root / "opencode.json"
            oc_own = root / render.OPENCODE_OWNERSHIP_FILE
            raw_oc = _config_text(plan, oc_cfg)
            raw_own = _config_text(plan, oc_own)
            if raw_oc is not None:
                try:
                    stripped_oc, should_delete = render.strip_opencode_config_with_ownership(raw_oc, raw_own)
                except ValueError as exc:
                    raise ValueError(f"配置文件解析失败 ({oc_cfg}): {exc}") from exc
                if should_delete:
                    plan.retire_files.append(oc_cfg)
                elif stripped_oc != raw_oc:
                    _config_write(plan, oc_cfg, stripped_oc)
            elif raw_own is not None:
                render.parse_opencode_ownership(raw_own)
            if raw_own is not None and oc_own not in plan.retire_files:
                plan.retire_files.append(oc_own)

        elif client == "antigravity":
            _cleanup_agy_legacy_host_keys_on_uninstall(plan, root)

        # 2. 构建当前现役渲染产物精确字节映射（无 manifest 回退时仅允许删除字节完全匹配现役产物或历史哈希账本的文件）
        current_expected_bytes: dict[str, set[bytes]] = {}
        if parsed_manifest is None:
            for rt_flag in (False, True):
                ctx_u = render.make_render_context(
                    client,
                    python_exe=sys.executable,
                    client_home=root,
                    runtime_only=rt_flag,
                )
                active_set = RUNTIME_SKILLS if rt_flag else ACTIVE_SKILLS
                for sname in active_set:
                    for rel_s, content_s in payloads[sname].items():
                        rendered_b = (
                            render.render_text(content_s.decode("utf-8-sig"), ctx_u).encode("utf-8")
                            if rel_s == "SKILL.md"
                            else content_s
                        )
                        current_expected_bytes.setdefault(f"skills/{sname}/{rel_s}", set()).add(rendered_b)
                if client != "dsh":
                    for fname, card_txt in render.render_agent_cards(agents_spec, ctx_u).items():
                        current_expected_bytes.setdefault(f"agents/{fname}", set()).add(card_txt.encode("utf-8"))
            if client not in ("dsh", "opencode"):
                for rel_h, content_h in _hook_payloads(repo).items():
                    current_expected_bytes.setdefault(f"hooks/{rel_h}", set()).add(content_h)
            if client == "antigravity":
                raw_pj = _read_repo_bytes(repo, "template/user-guard/plugin.json")
                current_expected_bytes.setdefault("plugin.json", set()).add(raw_pj)
                pj_obj = json.loads(raw_pj.decode("utf-8-sig"))
                pj_prompts = pj_obj.get("suggestedPrompts")
                if isinstance(pj_prompts, list):
                    pj_obj["suggestedPrompts"] = [
                        it
                        for it in pj_prompts
                        if not (
                            isinstance(it, str)
                            and (
                                "cae-writing" in it
                                or "cae-numerical" in it
                                or "cae-axioms" in it
                                or "cae_axioms.py" in it
                            )
                        )
                    ]
                current_expected_bytes["plugin.json"].add(
                    (json.dumps(pj_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                )
                for name in ("README.md", "assets/logo.svg"):
                    current_expected_bytes.setdefault(name, set()).add(
                        _read_repo_bytes(repo, f"template/user-guard/{name}")
                    )
                for name in ("LICENSE", "NOTICE"):
                    current_expected_bytes.setdefault(name, set()).add(_read_repo_bytes(repo, name))

        protected_hook_rels = _custom_referenced_hook_relpaths(
            plan,
            root,
            client,
            managed_hook_scripts=managed_hooks,
            extra_script_names=extra_script_names,
        )
        existing_files, cand_dirs = _iter_managed_scope_files(
            root, client, set(combined_ledger) | set(client_canon),
            plan=plan, script_rels=set(current_expected_bytes),
        )
        for fpath in existing_files:
            if fpath in plan.retire_files:
                continue
            raw, oversized_or_special = _read_candidate_legacy_bytes(plan, fpath)
            if oversized_or_special:
                if fpath not in plan.preserved_user_files:
                    plan.preserved_user_files.append(fpath)
                continue
            if raw is None:
                continue
            rel = fpath.relative_to(root).as_posix()
            if rel.casefold() in protected_hook_rels:
                if fpath not in plan.preserved_user_files:
                    plan.preserved_user_files.append(fpath)
                continue
            in_hash_ledger = _matches_historical_or_canonical_hash(rel, raw, combined_ledger, client_canon)
            is_valid_agy_own = False
            if client == "antigravity" and rel == render.AGY_OWNERSHIP_FILE:
                try:
                    agy_own_obj = json.loads(raw.decode("utf-8-sig"))
                    is_valid_agy_own = (
                        isinstance(agy_own_obj, dict)
                        and type(agy_own_obj.get("schema")) is int
                        and agy_own_obj["schema"] == 1
                        and (
                            agy_own_obj.get("plugin") == "user-guard"
                            or (
                                type(agy_own_obj.get("added_enabled")) is bool
                                and set(agy_own_obj.keys()) <= {"schema", "added_enabled", "created_from"}
                            )
                        )
                    )
                except (UnicodeDecodeError, ValueError):
                    is_valid_agy_own = False
            matches_current_rendered = parsed_manifest is None and (
                raw in current_expected_bytes.get(rel, set())
                or is_valid_agy_own
            )
            can_remove = in_hash_ledger or matches_current_rendered
            if can_remove:
                plan.planned_deletions.append(fpath)
                plan.retire_files.append(fpath)
                _retire_matching_pyc(plan, fpath)
            else:
                if fpath not in plan.preserved_user_files:
                    plan.preserved_user_files.append(fpath)

        if raw_manifest is not None and manifest_path not in plan.retire_files:
            plan.planned_deletions.append(manifest_path)
            plan.retire_files.append(manifest_path)

        if client == "antigravity":
            cand_dirs.add(root / "rules")
        cand_dirs.add(root)
        _queue_retire_candidate_dirs(plan, cand_dirs)

    result = apply_plan(plan, dry_run=dry_run, sandbox=sandbox, undo=undo)
    return {**result, "removed": result["retired"]}


def audit_upgrade(
    repo: Path,
    targets: ClientTargets,
    *,
    clients: list[str] | None = None,
    python_exe: str = "",
    no_zotero: bool = False,
    runtime_only: bool = False,
    historical_ledger: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """只读一致性核对：零写入检查五客户端受管文件差异，并显式分列 planned_deletions 与 preserved_user_files。"""
    selected = clients or list(ALL_CLIENTS)
    _validate_roots(targets, selected)
    report: dict[str, Any] = {}
    all_aligned = True
    total_planned_deletions: list[str] = []
    total_preserved_user_files: list[str] = []

    for client in selected:
        plan = build_install_plan(
            repo,
            targets,
            clients=[client],
            python_exe=python_exe,
            no_zotero=no_zotero,
            runtime_only=runtime_only,
            historical_ledger=historical_ledger,
        )
        drift: list[str] = []
        missing: list[str] = []
        for path, (before, after) in sorted(_changes(plan).items()):
            if after is None:
                continue
            (missing if before is None else drift).append(str(path))
        planned_dels = [str(p) for p in plan.planned_deletions if core.win_fs_path(p).is_file()]
        preserved_users = [str(p) for p in plan.preserved_user_files if core.win_fs_path(p).is_file()]
        legacy = [str(p) for p in plan.retire_files if core.win_fs_path(p).is_file()]
        legacy += [str(p) for p in plan.retire_dirs if core.win_fs_path(p).exists()]
        clean_root = core.strip_win_extended_drive(getattr(targets, client))
        aligned = not (drift or missing or legacy)
        if not aligned:
            all_aligned = False
        client_entry: dict[str, Any] = {
            "installed_root": str(clean_root),
            "aligned": aligned,
            "drift_files": drift,
            "missing_files": missing,
            "legacy_files": legacy,
            "planned_deletions": planned_dels,
            "preserved_user_files": preserved_users,
        }
        if client == "antigravity":
            client_entry["legacy_host_config_keys"] = _detect_agy_legacy_host_keys_readonly(clean_root)
        report[client] = client_entry
        total_planned_deletions.extend(planned_dels)
        total_preserved_user_files.extend(preserved_users)

    report["summary"] = {
        "evaluated_clients": selected,
        "runtime_only": runtime_only,
        "all_aligned": all_aligned,
        "planned_deletions": total_planned_deletions,
        "preserved_user_files": total_preserved_user_files,
    }
    return report

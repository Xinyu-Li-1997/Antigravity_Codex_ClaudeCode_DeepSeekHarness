#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""fleet_state.py - fleet-evolve 维护流程的本机审批与重启验证状态锁（仅依赖 Python 标准库）。"""

from __future__ import annotations

import argparse
import contextlib
from contextlib import contextmanager
import errno
import hashlib
import importlib.util
import json
import os
import secrets
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

sys.dont_write_bytecode = True
_UGUARD_CORE: Any = None


def _bootstrap_is_link(path: Path) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if bool(getattr(st, "st_file_attributes", 0) & reparse_flag):
        tag = getattr(st, "st_reparse_tag", None)
        if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
            return True
        return tag not in (0x80000013, 0x80000017) and not (0x9000001A <= tag <= 0x9000F01A and (tag & 0xFFFF0FFF) == 0x9000001A)
    return False


def _bootstrap_has_link_in_chain(path: Path) -> bool:
    cur = Path(os.path.abspath(str(path)))
    for anc in (cur, *cur.parents):
        if _bootstrap_is_link(anc):
            return True
    return False


def _is_trusted_repo_anchor(root: Path) -> bool:
    if _bootstrap_has_link_in_chain(root):
        return False
    install_py = root / "install.py"
    plugin_json = root / "template" / "user-guard" / "plugin.json"
    try:
        if _bootstrap_has_link_in_chain(install_py) or not install_py.is_file():
            return False
        if _bootstrap_has_link_in_chain(plugin_json) or not plugin_json.is_file():
            return False
        return True
    except OSError:
        return False


def _ensure_uguard_core(extra_repo_root: Optional[Path] = None) -> Any:
    global _UGUARD_CORE
    if _UGUARD_CORE is not None:
        return _UGUARD_CORE
    here = Path(__file__).resolve()
    # fleet_state.py 为上游配置仓库专属运维脚本，仅从已纳入 core_sha256 清单的
    # template/user-guard/hooks/_lib/uguard_core.py 加载，杜绝未入清单的同级副本漂移盲区。
    candidates: List[Path] = []
    if (
        len(here.parents) > 5
        and here.parents[0].name == "scripts"
        and here.parents[1].name == "fleet-evolve"
        and here.parents[2].name == "skills"
        and here.parents[3].name == "user-guard"
        and here.parents[4].name == "template"
        and _is_trusted_repo_anchor(here.parents[5])
    ):
        candidates.append(here.parents[5] / "template" / "user-guard" / "hooks" / "_lib" / "uguard_core.py")
    if extra_repo_root is not None:
        extra_root = Path(os.path.abspath(str(extra_repo_root)))
        if _is_trusted_repo_anchor(extra_root):
            candidates.append(extra_root / "template" / "user-guard" / "hooks" / "_lib" / "uguard_core.py")
    for cand in candidates:
        try:
            if _bootstrap_has_link_in_chain(cand) or not cand.is_file():
                continue
            spec = importlib.util.spec_from_file_location("_uguard_core_fleet_state", cand)
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _UGUARD_CORE = mod
            return mod
        except (OSError, ImportError, SyntaxError, ValueError, RuntimeError):
            continue
    return None


def _require_uguard_core(extra_repo_root: Optional[Path] = None) -> Any:
    mod = _ensure_uguard_core(extra_repo_root)
    if mod is None:
        raise RuntimeError("Missing shared primitive module uguard_core.py")
    return mod


_ensure_uguard_core()


def _side() -> str:
    return "windows" if os.name == "nt" else "posix"


_GIT_ENV_SCRUB = frozenset({
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_CEILING_DIRECTORIES",
    "GIT_PREFIX",
})


def _is_reparse_or_symlink(path: Path) -> bool:
    core = _ensure_uguard_core()
    if core is not None:
        return bool(core.is_reparse_or_link(path))
    return _bootstrap_is_link(path)


def _sorted_posix_paths(paths: Iterable[Path], repo_root: Path) -> List[Path]:
    core = _ensure_uguard_core(repo_root)
    if core is not None:
        return core.sorted_posix_paths(paths, repo_root)
    return sorted(paths, key=lambda p: p.relative_to(repo_root).as_posix().encode("utf-8"))


def _reject_symlink_chain(path: Path) -> Path:
    expanded = path.expanduser()
    if ".." in expanded.parts:
        raise ValueError(f"Refusing parent traversal in fleet-evolve state path: {path}")
    target = expanded.absolute()
    if ".." in target.parts:
        raise ValueError(f"Refusing parent traversal in fleet-evolve state path: {path}")
    for candidate in (*reversed(target.parents), target):
        if _is_reparse_or_symlink(candidate):
            raise ValueError(f"Refusing symbolic link or reparse point in fleet-evolve state path: {candidate}")
    return target


def _default_state_dir() -> Path:
    override = os.environ.get("CAE_FLEET_STATE_DIR", "").strip()
    if override:
        return _reject_symlink_chain(Path(override)).resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    return _reject_symlink_chain(base / "cae-harness" / "fleet-evolve").resolve()


def _overlaps(left: Path, right: Path) -> bool:
    lp, rp = left.resolve(), right.resolve()
    return lp == rp or lp in rp.parents or rp in lp.parents


def _validated_state_file(repo_root: Path) -> Path:
    state_dir = _default_state_dir()
    home = Path.home().expanduser().resolve()
    raw_forbidden = (
        repo_root,
        home / ".gemini" / "config" / "plugins" / "user-guard",
        Path(os.environ.get("CODEX_HOME") or (home / ".codex")),
        Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude")),
        Path(os.environ.get("DSH_HOME") or (home / ".dsh")),
        home / ".cc-switch",
    )
    forbidden = tuple(item.expanduser().resolve() for item in raw_forbidden)
    if any(_overlaps(state_dir, root) for root in forbidden):
        raise ValueError(f"fleet-evolve state dir overlaps repo or client config root: {state_dir}")
    state_file = state_dir / f"state.{_side()}.json"
    lock_path = state_file.with_suffix(state_file.suffix + ".lock")
    for candidate in (state_file, lock_path):
        if _is_reparse_or_symlink(candidate):
            raise ValueError(f"Refusing symbolic link or reparse point in fleet-evolve state path: {candidate}")
    return state_file


class NotUpstreamRepoError(ValueError):
    """当前目录并非上游配置维护仓库，且未显式传入有效的 --repo。"""


def _is_upstream_repo(candidate: Path) -> bool:
    return (candidate / "install.py").is_file() and (candidate / "template" / "user-guard" / "plugin.json").is_file()


def _resolve_repo_root(raw_repo: str | None) -> Path:
    if raw_repo:
        root = Path(raw_repo).expanduser().resolve()
        if not _is_upstream_repo(root):
            raise NotUpstreamRepoError(
                f"--repo 指向的路径不是上游配置维护仓库（缺少 install.py 或 template/user-guard/plugin.json）: {root}"
            )
        return root
    for seed in (Path.cwd().resolve(), Path(__file__).resolve().parent):
        for candidate in (seed, *seed.parents):
            if _is_upstream_repo(candidate):
                return candidate
    raise NotUpstreamRepoError(
        "当前工作区属于通用课题项目（general_project），fleet-evolve 与 fleet_state.py 仅用于维护上游配置仓库；如需跨目录查看请显式传入 --repo <path>"
    )


def _run_repo_grounding_gate(repo_root: Path) -> Dict[str, Any]:
    try:
        harness_py = repo_root / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cae_harness.py"
        if _is_reparse_or_symlink(harness_py):
            raise ValueError(f"Refusing symbolic link or reparse point in cae_harness.py: {harness_py}")
        if not harness_py.is_file():
            raise FileNotFoundError("cae_harness.py is missing")
        import importlib.util
        spec = importlib.util.spec_from_file_location("_cae_harness_grounding", harness_py)
        if spec is None or spec.loader is None:
            raise ImportError("cae_harness.py has no import spec or loader")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        import inspect
        sig = inspect.signature(module.audit_doc_grounding)
        if "doc_hygiene" in sig.parameters:
            result = module.audit_doc_grounding(repo_root, repo_root, doc_hygiene=True)
        else:
            result = module.audit_doc_grounding(repo_root, repo_root)
        if not isinstance(result, dict) or not isinstance(result.get("ok"), bool):
            raise ValueError("grounding gate returned an invalid result")
        if result["ok"] and (result.get("doc_hygiene") is not True or result.get("finding_count") != 0
                             or type(result.get("checked_file_count")) is not int or result["checked_file_count"] < 1):
            raise ValueError("grounding readback lacks verified documents or a hygiene result")
        return result
    except (OSError, ImportError, SyntaxError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _run_repo_axioms_static_gate(repo_root: Path) -> Dict[str, Any]:
    """在独立隔离的子进程中只读核验 cae-axioms 静态黄金锁（check-lean），零污染当前进程 sys.modules 与 stdout。"""
    try:
        axioms_dir = repo_root / "template" / "user-guard" / "skills" / "cae-axioms"
        scripts_dir = axioms_dir / "scripts"
        kernel_py = scripts_dir / "axiom_kernel.py"
        gate_py = scripts_dir / "axiom_gate.py"
        for cand in (axioms_dir, scripts_dir, kernel_py, gate_py):
            if _is_reparse_or_symlink(cand):
                raise ValueError(f"Refusing symbolic link or reparse point in cae-axioms: {cand}")
        if not kernel_py.is_file():
            raise FileNotFoundError("axiom_kernel.py is missing")
        if not gate_py.is_file():
            raise FileNotFoundError("axiom_gate.py is missing")
        clean_env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_SCRUB}
        checks = (
            ("axiom_kernel_check_lean", [sys.executable, "-B", "-X", "utf8", str(kernel_py), "check-lean"]),
            ("axiom_gate_check_lean", [sys.executable, "-B", "-X", "utf8", str(gate_py), "check-lean", "--profile", "cae"]),
        )
        passed = []
        for check_name, cmd in checks:
            proc = subprocess.run(
                cmd,
                cwd=repo_root,
                env=clean_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()[-1000:]
                return {
                    "ok": False,
                    "failed_check": check_name,
                    "returncode": proc.returncode,
                    "error": detail or f"{check_name} exited with {proc.returncode}",
                }
            try:
                receipt = json.loads(proc.stdout)
            except ValueError:
                receipt = None
            if not isinstance(receipt, dict) or receipt.get("ok") is not True or receipt.get("ast_gate_ok") is not True:
                return {"ok": False, "failed_check": check_name, "returncode": proc.returncode,
                        "completed_checks": passed, "error": "missing or incomplete axiom check receipt"}
            passed.append(check_name)
        return {"ok": True, "completed_checks": passed}
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _check_json_nesting_depth(raw: str, max_depth: int = 64, *, label: str = "corrupt state JSON") -> None:
    depth = 0
    in_string = False
    escaped = False
    for ch in raw:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
            if depth > max_depth:
                raise ValueError(label)
        elif ch in "}]":
            depth = max(0, depth - 1)


def _default_ttl_seconds(repo_root: Path | None = None) -> int:
    env_profile = os.environ.get("CAE_FLEET_PROFILE", "").strip()
    if env_profile:
        candidates: list[Path] = [Path(env_profile).expanduser()]
    else:
        candidates = []
        if repo_root is not None:
            candidates.append(repo_root / "template" / "user-guard" / "skills" / "cae-harness" / "fleet_profile.json")
        candidates.append(Path(__file__).resolve().parents[2] / "cae-harness" / "fleet_profile.json")
    for candidate in candidates:
        try:
            if candidate.is_file() and not _is_reparse_or_symlink(candidate):
                text = candidate.read_text(encoding="utf-8-sig")
                _check_json_nesting_depth(text, label="corrupt fleet_profile.json")
                raw = json.loads(text)
                if not isinstance(raw, dict):
                    continue
                if "schema_version" in raw and (isinstance(raw["schema_version"], bool) or raw["schema_version"] != 1):
                    continue
                rt = raw.get("runtime_tunables")
                hd = rt.get("headless_dispatch") if isinstance(rt, dict) else None
                val = hd.get("fleet_state_ttl_sec") if isinstance(hd, dict) else None
                if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                    return val
        except (OSError, UnicodeError, ValueError, RecursionError):
            continue
    return 86400


def _collect_core_manifest_paths(repo_root: Path) -> List[str]:
    """收集仓库主体代码与全部模板分发资产的相对路径清单；遇到符号链接或重解析点 fail-closed 拒绝。"""
    def _reject_link(path: Path) -> None:
        if _is_reparse_or_symlink(path):
            raise ValueError(f"refusing symlink or reparse point in core manifest: {path}")

    core_paths: List[str] = [
        "AGENTS.md",
        "README.md",
        "CHANGELOG.md",
        "CITATION.cff",
        "LEGAL.md",
        "asset-licenses.json",
        "LICENSE",
        "NOTICE",
        "SECURITY.md",
        "CONTRIBUTING.md",
        "CODE_OF_CONDUCT.md",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".gitignore",
        ".gitattributes",
        "install.py",
        "install.ps1",
        "install.sh",
        "template/user-guard/README.md",
        "template/user-guard/plugin.json",
        "template/user-guard/hooks.json",
        "template/user-guard/rules/AGENTS.md",
        "template/user-guard/skills/fleet-evolve/SKILL.md",
        "template/user-guard/skills/fleet-evolve/scripts/fleet_state.py",
        "template/user-guard/skills/cae-harness/SKILL.md",
        "template/user-guard/skills/cae-harness/fleet_profile.json",
        "template/user-guard/skills/cae-harness/scripts/cae_harness.py",
        "template/user-guard/skills/cae-harness/scripts/peer_agent.py",
        "template/user-guard/skills/cae-harness/scripts/packet_review.py",
        "template/user-guard/skills/cae-harness/scripts/coverage_gate.py",
        "template/user-guard/skills/cae-harness/scripts/release_gate.py",
        "template/user-guard/skills/cae-harness/scripts/release_privacy.py",
        "template/user-guard/skills/cae-writing/SKILL.md",
        "template/user-guard/skills/cae-axioms/SKILL.md",
    ]
    present_core_paths: List[str] = []
    optional_root_configs = {".gitignore", ".gitattributes", "LICENSE", "NOTICE", ".github/PULL_REQUEST_TEMPLATE.md"}
    for rel in core_paths:
        _reject_link(repo_root / rel)
        if rel in optional_root_configs and not (repo_root / rel).is_file():
            continue
        present_core_paths.append(rel)
    core_paths = present_core_paths

    scan_specs = (
        (repo_root / "template" / "user-guard" / "assets", {".svg", ".png"}),
        (repo_root / "template" / "user-guard" / "hooks", {".py"}),
        (repo_root / "template" / "user-guard" / "hooks" / "_lib", {".py"}),
        (repo_root / "template" / "user-guard" / "agents", {".md"}),
        (repo_root / "template" / "user-guard" / "skills" / "cae-writing" / "references", {".md"}),
        (repo_root / "template" / "user-guard" / "skills" / "cae-axioms" / "references", {".md"}),
        (repo_root / "template" / "codex", {".json"}),
        (repo_root / "template" / "codex" / "agents", {".toml"}),
        (repo_root / "template" / "claude", {".json", ".py"}),
        (repo_root / "template" / "claude" / "agents", {".md"}),
        (repo_root / "template/user-guard/skills/fleet-evolve/scripts", {".py"}),
        (repo_root / "docs", {".md"}),
        (repo_root / "docs" / "ip-templates", {".md"}),
        (repo_root / "docs" / "assets", {".svg", ".png"}),
        (repo_root / "template" / "_shared", {".json", ".md", ".py"}),
        (repo_root / ".github" / "ISSUE_TEMPLATE", {".md", ".yml", ".yaml"}),
        (repo_root / ".github" / "workflows", {".yml", ".yaml"}),
        (repo_root / "tests", {".py", ".json"}),
    )
    for extra_dir, suffixes in scan_specs:
        _reject_link(extra_dir)
        if extra_dir.is_dir():
            for sub_f in _sorted_posix_paths(extra_dir.iterdir(), repo_root):
                if sub_f.suffix in suffixes:
                    _reject_link(sub_f)
                    if sub_f.is_file():
                        core_paths.append(sub_f.relative_to(repo_root).as_posix())
    harness_pkg = repo_root / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "_harness"
    _reject_link(harness_pkg)
    if harness_pkg.is_dir():
        for sub_py in _sorted_posix_paths(harness_pkg.glob("*.py"), repo_root):
            _reject_link(sub_py)
            if sub_py.is_file():
                core_paths.append(sub_py.relative_to(repo_root).as_posix())
    axioms_root = repo_root / "template" / "user-guard" / "skills" / "cae-axioms"
    _reject_link(axioms_root)
    if axioms_root.is_dir():
        axiom_scripts_dir = axioms_root / "scripts"
        _reject_link(axiom_scripts_dir)
        if axiom_scripts_dir.is_dir():
            for top_py_name in ("axiom_gate.py", "axiom_kernel.py"):
                top_py = axiom_scripts_dir / top_py_name
                _reject_link(top_py)
                if top_py.is_file():
                    core_paths.append(top_py.relative_to(repo_root).as_posix())
            axiom_pkg = axiom_scripts_dir / "_axiom_lib"
            _reject_link(axiom_pkg)
            if axiom_pkg.is_dir():
                for sub_f in _sorted_posix_paths(axiom_pkg.iterdir(), repo_root):
                    if sub_f.suffix in {".py", ".lean"}:
                        _reject_link(sub_f)
                        if sub_f.is_file():
                            core_paths.append(sub_f.relative_to(repo_root).as_posix())
        axiom_lean = axioms_root / "lean"
        _reject_link(axiom_lean)
        if axiom_lean.is_dir():
            for lean_f in _sorted_posix_paths(axiom_lean.glob("*.lean"), repo_root):
                _reject_link(lean_f)
                if lean_f.is_file():
                    core_paths.append(lean_f.relative_to(repo_root).as_posix())
    archive = repo_root / ".timestamps"
    _reject_link(archive)
    if archive.is_dir():
        for item in archive.rglob("*"):
            _reject_link(item)
            if item.is_file():
                core_paths.append(item.relative_to(repo_root).as_posix())
    return sorted(set(core_paths), key=lambda key: key.encode("utf-8"))


def _repo_meta(repo_root: Path) -> Dict[str, str]:
    plugin_json = repo_root / "template" / "user-guard" / "plugin.json"
    skill_md = repo_root / "template" / "user-guard" / "skills" / "fleet-evolve" / "SKILL.md"
    profile_json = repo_root / "template" / "user-guard" / "skills" / "cae-harness" / "fleet_profile.json"
    for p_check in (plugin_json, skill_md, profile_json):
        if _is_reparse_or_symlink(p_check):
            raise ValueError(f"refusing symlink or reparse point in core metadata: {p_check}")
    plugin_version = ""
    if plugin_json.is_file():
        try:
            plugin_text = plugin_json.read_text(encoding="utf-8-sig")
            _check_json_nesting_depth(plugin_text, label="corrupt plugin.json")
            parsed_plugin = json.loads(plugin_text)
        except RecursionError as exc:
            raise ValueError("corrupt plugin.json") from exc
        if not isinstance(parsed_plugin, dict):
            raise ValueError("plugin.json root must be a JSON object")
        plugin_version = parsed_plugin.get("version", "")
    skill_sha256 = hashlib.sha256(skill_md.read_bytes()).hexdigest() if skill_md.is_file() else ""
    profile_sha256 = hashlib.sha256(profile_json.read_bytes()).hexdigest() if profile_json.is_file() else ""
    core_digest = hashlib.sha256()
    core_paths = _collect_core_manifest_paths(repo_root)
    for rel in core_paths:
        target = repo_root / rel
        if _is_reparse_or_symlink(target):
            raise ValueError(f"refusing symlink or reparse point in core manifest: {target}")
        core_digest.update(rel.encode("utf-8") + b"\0")
        if target.is_file():
            core_digest.update(hashlib.sha256(target.read_bytes()).digest())
    commit = ""
    git_env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_SCRUB}
    try:
        proc = subprocess.run(
            ["git", "--no-optional-locks", "rev-parse", "HEAD"],
            cwd=repo_root,
            env=git_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5,
        )
        if proc.returncode == 0:
            commit = proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return {
        "repo_root": str(repo_root),
        "repo_commit": commit,
        "plugin_version": str(plugin_version),
        "skill_sha256": skill_sha256,
        "profile_sha256": profile_sha256,
        "core_sha256": core_digest.hexdigest(),
    }


def _repo_release_sync(repo_root: Path, plugin_version: str) -> Dict[str, Any]:
    """只读核查本地 Git 标签、CHANGELOG 与 CITATION.cff 是否落后于当前版本/提交，输出确定性发版提醒。"""
    import re
    ver = str(plugin_version or "").strip()
    expected_tag = f"V{ver}" if ver else ""
    changelog_ver = ""
    cl_path = repo_root / "CHANGELOG.md"
    if cl_path.is_file() and not _is_reparse_or_symlink(cl_path):
        try:
            m_cl = re.search(r"(?m)^## \[([^\]]+)\]", cl_path.read_text(encoding="utf-8-sig", errors="replace"))
            if m_cl:
                changelog_ver = m_cl.group(1).strip()
        except OSError:
            pass
    citation_ver = ""
    cf_path = repo_root / "CITATION.cff"
    if cf_path.is_file() and not _is_reparse_or_symlink(cf_path):
        try:
            m_cf = re.search(r'(?m)^version\s*:\s*["\']?([^"\'\r\n#]+)["\']?', cf_path.read_text(encoding="utf-8-sig", errors="replace"))
            if m_cf:
                citation_ver = m_cf.group(1).strip()
        except OSError:
            pass
    metadata_aligned = bool(
        ver
        and (not changelog_ver or changelog_ver == ver)
        and (not cf_path.is_file() or citation_ver == ver)
    )
    info: Dict[str, Any] = {
        "plugin_version": ver or None,
        "changelog_version": changelog_ver or None,
        "citation_version": citation_ver or None,
        "metadata_aligned": metadata_aligned,
        "expected_tag": expected_tag or None,
        "head_commit": None,
        "latest_tag": None,
        "latest_tag_commit": None,
        "expected_tag_exists": False,
        "expected_tag_matches_head": False,
        "commits_since_latest_tag": None,
        "needs_version_bump": False,
        "needs_release_reminder": False,
        "reminder": "",
    }
    git_env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_SCRUB}
    try:
        head_p = subprocess.run(
            ["git", "--no-optional-locks", "rev-parse", "HEAD"],
            cwd=repo_root, env=git_env, capture_output=True, text=True, encoding="utf-8", timeout=5,
        )
        if head_p.returncode == 0 and head_p.stdout.strip():
            head_sha = head_p.stdout.strip()
            info["head_commit"] = head_sha
            desc_p = subprocess.run(
                ["git", "--no-optional-locks", "describe", "--tags", "--abbrev=0"],
                cwd=repo_root, env=git_env, capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            if desc_p.returncode == 0 and desc_p.stdout.strip():
                latest_tag = desc_p.stdout.strip()
                info["latest_tag"] = latest_tag
                lt_p = subprocess.run(
                    ["git", "--no-optional-locks", "rev-parse", f"{latest_tag}^{{commit}}"],
                    cwd=repo_root, env=git_env, capture_output=True, text=True, encoding="utf-8", timeout=5,
                )
                if lt_p.returncode == 0:
                    info["latest_tag_commit"] = lt_p.stdout.strip()
                cnt_p = subprocess.run(
                    ["git", "--no-optional-locks", "rev-list", "--count", f"{latest_tag}..HEAD"],
                    cwd=repo_root, env=git_env, capture_output=True, text=True, encoding="utf-8", timeout=5,
                )
                if cnt_p.returncode == 0 and cnt_p.stdout.strip().isdigit():
                    info["commits_since_latest_tag"] = int(cnt_p.stdout.strip())
            if expected_tag:
                et_p = subprocess.run(
                    ["git", "--no-optional-locks", "rev-parse", f"{expected_tag}^{{commit}}"],
                    cwd=repo_root, env=git_env, capture_output=True, text=True, encoding="utf-8", timeout=5,
                )
                if et_p.returncode == 0 and et_p.stdout.strip():
                    info["expected_tag_exists"] = True
                    info["expected_tag_matches_head"] = (et_p.stdout.strip() == head_sha)
            st_p = subprocess.run(
                ["git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=normal"],
                cwd=repo_root, env=git_env, capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            if st_p.returncode == 0:
                dirty_lines = [ln.rstrip("\r\n") for ln in st_p.stdout.splitlines() if ln.strip()]
                info["worktree_clean"] = len(dirty_lines) == 0
                info["dirty_file_count"] = len(dirty_lines)
                info["dirty_files"] = dirty_lines[:64]
            if (
                (expected_tag and not info["expected_tag_matches_head"])
                or (isinstance(info["commits_since_latest_tag"], int) and info["commits_since_latest_tag"] > 0)
                or (info.get("expected_tag_exists") and info.get("worktree_clean") is False)
            ):
                info["needs_release_reminder"] = True
                if expected_tag and info["expected_tag_exists"] and (
                    not info["expected_tag_matches_head"] or info.get("worktree_clean") is False
                ):
                    info["needs_version_bump"] = True
                    cnt = info["commits_since_latest_tag"]
                    lead_hint = f"领先 {cnt} 个提交" if isinstance(cnt, int) and cnt > 0 else "已偏离原提交"
                    info["reminder"] = (
                        f"当前版本 {ver or 'unknown'} 对应标签 {expected_tag} 已存在，但本地提交{lead_hint}；"
                        f"若准备发版推送，须先同步递增 plugin.json、CHANGELOG.md 与 CITATION.cff 版本号，"
                        f"再新建下一版本标签与 GitHub Release 并核对 Zenodo DOI（严禁复用或移动已发标签 {expected_tag}）。"
                    )
                else:
                    info["reminder"] = (
                        f"本地版本（{ver or 'unknown'}）已领先最近标签（{info['latest_tag'] or '无'}），"
                        f"推送后须提醒用户确认新建标签 {expected_tag or 'V<version>'}、发布 GitHub Release 并核对 Zenodo DOI 与仓库网页显示（严禁重打已发标签）。"
                    )
    except (OSError, subprocess.SubprocessError):
        pass
    return info


def _is_aligned_with_repo(saved: Dict[str, Any], meta: Dict[str, str]) -> bool:
    if not saved:
        return False
    strict_v1 = saved.get("schema_version") == 1
    return bool(
        saved.get("execution_side") == _side()
        and saved.get("plugin_version") == meta["plugin_version"]
        and saved.get("skill_sha256") == meta["skill_sha256"]
        and (
            saved.get("profile_sha256") == meta["profile_sha256"]
            if strict_v1 or saved.get("profile_sha256")
            else True
        )
        and (
            saved.get("repo_root") == meta["repo_root"]
            if strict_v1 or saved.get("repo_root")
            else True
        )
        and (
            saved.get("core_sha256") == meta["core_sha256"]
            if strict_v1 or saved.get("core_sha256")
            else True
        )
        and (not meta["repo_commit"] or saved.get("repo_commit") == meta["repo_commit"])
    )


@contextmanager
def _state_lock(state_file: Path) -> Iterator[None]:
    _reject_symlink_chain(state_file)
    lock_path = state_file.with_suffix(state_file.suffix + ".lock")
    if _is_reparse_or_symlink(lock_path):
        raise ValueError(f"Refusing symbolic link or reparse point in fleet-evolve state path: {lock_path}")
    core = _require_uguard_core()
    lock_cm = core.advisory_file_lock(
        lock_path,
        timeout_sec=15.0,
        error_message=f"Lock file replaced concurrently while acquiring fleet-evolve lock: {lock_path}",
        dir_mode=0o700,
        link_check=_is_reparse_or_symlink,
    )
    try:
        lock_cm.__enter__()
    except OSError as exc:
        if exc.errno == errno.EINVAL:
            raise ValueError(
                f"Refusing symbolic link, reparse point, or hardlinked fleet-evolve lock file: {lock_path}"
            ) from exc
        raise
    exc_info: Any = (None, None, None)
    try:
        yield
    except BaseException:
        exc_info = sys.exc_info()
        raise
    finally:
        lock_cm.__exit__(*exc_info)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    _reject_symlink_chain(path)
    core = _require_uguard_core()
    try:
        core.atomic_write_json(
            path,
            payload,
            mode=0o600,
            indent=2,
            fsync=True,
            dir_mode=0o700,
            reject_hardlink=True,
            link_check=_is_reparse_or_symlink,
        )
    except OSError as exc:
        if exc.errno == errno.EINVAL:
            raise ValueError(
                f"Refusing symbolic link, reparse point, or hardlinked fleet-evolve state file: {path}"
            ) from exc
        raise


def _int_field(data: Dict[str, Any], key: str, default: int, *, positive: bool = False) -> int:
    val = data.get(key)
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, (int, str)):
        raise ValueError(f"invalid integer field: {key}")
    try:
        parsed = int(val)
    except ValueError as exc:
        raise ValueError(f"invalid integer field: {key}") from exc
    if positive and parsed <= 0:
        raise ValueError(f"non-positive integer field: {key}")
    return parsed


def _reject_json_constant(_const: str) -> Any:
    raise ValueError("corrupt state JSON")


def _load_state(path: Path, default_ttl: int = 86400) -> Dict[str, Any]:
    _reject_symlink_chain(path)
    raw = ""
    open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    for attempt in range(3):
        try:
            fd = os.open(path, open_flags)
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
                    raise ValueError(f"Refusing non-regular or hardlinked fleet-evolve state file: {path}")
                with os.fdopen(fd, "rb") as fh:
                    fd = -1
                    raw = fh.read().decode("utf-8-sig")
            finally:
                if fd >= 0:
                    with contextlib.suppress(OSError):
                        os.close(fd)
            break
        except FileNotFoundError:
            return {}
        except PermissionError:
            if attempt == 2:
                raise
            time.sleep(0.02)
    try:
        _check_json_nesting_depth(raw)
        loaded = json.loads(raw, parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError("corrupt state JSON") from exc
    if not isinstance(loaded, dict):
        raise ValueError("state file root must be a JSON object")
    if loaded:
        if "schema_version" in loaded and (isinstance(loaded["schema_version"], bool) or loaded["schema_version"] != 1):
            raise ValueError("unsupported state schema_version")
        _int_field(loaded, "ttl_seconds", default_ttl, positive=True)
        _int_field(loaded, "updated_at_epoch", 0)
        _int_field(loaded, "last_verified_epoch", 0)
    return loaded


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Manage fleet-evolve two-pass bootstrap state lock", allow_abbrev=False)
    parser.add_argument("--repo", default=None, help="Upstream repository root (auto-detected from cwd/script if omitted)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Read current bootstrap or approval phase without modifying disk", allow_abbrev=False)

    p_prop = sub.add_parser("propose", help="Record candidate client-model table and pause for user sign-off", allow_abbrev=False)
    p_prop.add_argument("--session-id", required=True)
    p_prop.add_argument("--summary", required=True, help="Brief summary of proposed role/model changes requiring user approval")
    p_prop.add_argument("--ttl", type=int, default=None)
    p_prop.add_argument("--force", action="store_true", help="Overwrite even if an active Pass 1/Pass 2 reload lock or corrupt state exists")

    p_app = sub.add_parser("approve", help="Record explicit user sign-off on the proposed client-model table", allow_abbrev=False)
    p_app.add_argument("--session-id", required=True)
    p_app.add_argument("--proposal-id", default="", help="Optional proposal_id binding to prevent cross-session mis-approval")

    p_rec = sub.add_parser("record-pass1", help="Record Pass 1 completion awaiting Master reload", allow_abbrev=False)
    p_rec.add_argument("--session-id", required=True)
    p_rec.add_argument("--target-master", required=True)
    p_rec.add_argument("--ttl", type=int, default=None)
    p_rec.add_argument("--force", action="store_true", help="Overwrite even if an active proposal, Pass 2 session lock, or corrupt state exists")

    p_ver = sub.add_parser("verify-pass2", help="Validate Pass 2 re-entry from a reloaded Master session", allow_abbrev=False)
    p_ver.add_argument("--session-id", required=True)

    p_clr = sub.add_parser("clear", help="Reset bootstrap state lock to IDLE (optionally recording last_verified metadata)", allow_abbrev=False)
    p_clr.add_argument("--verified", action="store_true")
    p_clr.add_argument("--session-id", default="", help="Pass 2 session id that claimed the active reload lock")
    p_clr.add_argument("--force", action="store_true", help="Allow clearing an active user approval proposal, active Pass 1/Pass 2 reload lock, or corrupt state")
    p_clr.add_argument("--readback-done", action="store_true", help="Confirm cold full-file readback pass completed")

    args = parser.parse_args(argv)
    try:
        repo_root = _resolve_repo_root(args.repo)
    except NotUpstreamRepoError as exc:
        print(json.dumps({
            "ok": False,
            "workspace_mode": "general_project",
            "reason": "not_upstream_config_repo",
            "error": str(exc),
        }, ensure_ascii=False, indent=2))
        return 2
    _ensure_uguard_core(repo_root)
    try:
        default_ttl = _default_ttl_seconds(repo_root)
        if args.cmd in ("propose", "record-pass1") and args.ttl is None:
            args.ttl = default_ttl
        state_file = _validated_state_file(repo_root)
        meta = _repo_meta(repo_root)
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "reason": "invalid_state_or_repo", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    if args.cmd == "status":
        now = int(time.time())
        corrupt = False
        try:
            saved = _load_state(state_file, default_ttl)
        except (ValueError, OSError):
            saved = {}
            corrupt = True
        raw_phase = "CORRUPT" if corrupt else str(saved.get("phase") or "IDLE")
        ttl = _int_field(saved, "ttl_seconds", default_ttl, positive=True) if not corrupt else default_ttl
        updated = _int_field(saved, "updated_at_epoch", 0) if not corrupt else 0
        side_mismatch = bool(saved and saved.get("execution_side") != _side())
        active_phases = ("AWAITING_MASTER_RELOAD", "AWAITING_USER_APPROVAL")
        expired = bool(raw_phase in active_phases and (now - updated > ttl))
        aligned = _is_aligned_with_repo(saved, meta)
        stale_reason = "corrupt_state" if corrupt else None
        if raw_phase in active_phases:
            if side_mismatch:
                stale_reason = "side_mismatch"
            elif expired:
                stale_reason = "expired_ttl"
            elif not aligned:
                stale_reason = "repo_drift"
        effective_phase = raw_phase if (raw_phase in active_phases and stale_reason is None) else "IDLE"
        print(json.dumps({
            "workspace_mode": "upstream_config_repo",
            "phase": effective_phase,
            "raw_phase": raw_phase,
            "execution_side": _side(),
            "expired": expired,
            "aligned_with_repo": aligned,
            "stale_reason": stale_reason,
            "state_file": str(state_file),
            "current_repo": meta,
            "release_sync": _repo_release_sync(repo_root, meta.get("plugin_version", "")),
            "saved": saved or None,
        }, ensure_ascii=False, indent=2))
        return 0

    try:
        if args.cmd == "propose":
            sid = args.session_id.strip()
            summary = args.summary.strip()
            if not sid or not summary or args.ttl <= 0:
                print(json.dumps({"ok": False, "reason": "invalid_arguments", "error": "session-id and summary must be non-empty and ttl must be positive"}, ensure_ascii=False, indent=2))
                return 2
            with _state_lock(state_file):
                meta = _repo_meta(repo_root)
                now = int(time.time())
                payload = {
                    "schema_version": 1,
                    "phase": "AWAITING_USER_APPROVAL",
                    "execution_side": _side(),
                    "proposal_id": secrets.token_hex(8),
                    "proposing_session_id": sid,
                    "proposal_summary": summary,
                    "updated_at_epoch": now,
                    "ttl_seconds": args.ttl,
                    **meta,
                }
                if not args.force:
                    try:
                        existing = _load_state(state_file, default_ttl)
                    except (ValueError, OSError) as exc:
                        print(json.dumps({"ok": False, "reason": "corrupt_state", "error": str(exc)}, ensure_ascii=False, indent=2))
                        return 2
                    if (
                        existing.get("phase") == "AWAITING_MASTER_RELOAD"
                        and existing.get("execution_side") == _side()
                        and now - _int_field(existing, "updated_at_epoch", 0) <= _int_field(existing, "ttl_seconds", default_ttl, positive=True)
                        and _is_aligned_with_repo(existing, meta)
                    ):
                        reason = "active_pass2_claimed" if existing.get("claimed_by_session_id") else "active_master_reload"
                        print(json.dumps({"ok": False, "reason": reason, "saved": existing}, ensure_ascii=False, indent=2))
                        return 2
                    if (
                        existing.get("phase") == "AWAITING_USER_APPROVAL"
                        and existing.get("execution_side") == _side()
                        and existing.get("proposing_session_id")
                        and existing.get("proposing_session_id") != sid
                        and now - _int_field(existing, "updated_at_epoch", 0) <= _int_field(existing, "ttl_seconds", default_ttl, positive=True)
                        and _is_aligned_with_repo(existing, meta)
                    ):
                        print(json.dumps({"ok": False, "reason": "active_other_session_proposal", "saved": existing}, ensure_ascii=False, indent=2))
                        return 2
                _atomic_write_json(state_file, payload)
            print(json.dumps({"ok": True, "user_approval_required": True, "state_file": str(state_file), "state": payload}, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "approve":
            sid = args.session_id.strip()
            if not sid:
                print(json.dumps({"ok": False, "reason": "invalid_arguments", "error": "session-id must be non-empty"}, ensure_ascii=False, indent=2))
                return 2
            with _state_lock(state_file):
                meta = _repo_meta(repo_root)
                now = int(time.time())
                try:
                    saved = _load_state(state_file, default_ttl)
                except (ValueError, OSError):
                    print(json.dumps({"ok": False, "reason": "corrupt_state"}, ensure_ascii=False, indent=2))
                    return 2
                if saved.get("phase") != "AWAITING_USER_APPROVAL":
                    print(json.dumps({"ok": False, "reason": "no_pending_proposal", "saved": saved or None}, ensure_ascii=False, indent=2))
                    return 2
                if saved.get("execution_side") != _side():
                    print(json.dumps({"ok": False, "reason": "side_mismatch", "saved": saved}, ensure_ascii=False, indent=2))
                    return 2
                if not _is_aligned_with_repo(saved, meta):
                    print(json.dumps({"ok": False, "reason": "repo_or_profile_changed_since_propose", "saved": saved, "current": meta}, ensure_ascii=False, indent=2))
                    return 2
                if now - _int_field(saved, "updated_at_epoch", 0) > _int_field(saved, "ttl_seconds", default_ttl, positive=True):
                    print(json.dumps({"ok": False, "reason": "expired_ttl", "saved": saved}, ensure_ascii=False, indent=2))
                    return 2
                req_pid = str(getattr(args, "proposal_id", "") or "").strip()
                if req_pid and saved.get("proposal_id") != req_pid:
                    print(json.dumps({"ok": False, "reason": "proposal_id_mismatch", "saved": saved}, ensure_ascii=False, indent=2))
                    return 2
                payload = {
                    "schema_version": 1,
                    "phase": "IDLE",
                    "user_approved": True,
                    "proposing_session_id": saved.get("proposing_session_id"),
                    "approved_proposal_id": saved.get("proposal_id"),
                    "approved_by_session_id": sid,
                    "approved_at_epoch": now,
                    "approved_proposal_summary": saved.get("proposal_summary"),
                    "updated_at_epoch": now,
                    "ttl_seconds": _int_field(saved, "ttl_seconds", default_ttl, positive=True),
                    "execution_side": _side(),
                    **meta,
                }
                _atomic_write_json(state_file, payload)
            print(json.dumps({"ok": True, "phase": "IDLE", "user_approved": True, "state": payload}, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "record-pass1":
            sid = args.session_id.strip()
            target_master = args.target_master.strip()
            if not sid or not target_master or args.ttl <= 0:
                print(json.dumps({"ok": False, "reason": "invalid_arguments", "error": "session-id and target-master must be non-empty and ttl must be positive"}, ensure_ascii=False, indent=2))
                return 2
            with _state_lock(state_file):
                meta = _repo_meta(repo_root)
                now = int(time.time())
                payload = {
                    "schema_version": 1,
                    "phase": "AWAITING_MASTER_RELOAD",
                    "execution_side": _side(),
                    "pass1_session_id": sid,
                    "target_master": target_master,
                    "updated_at_epoch": now,
                    "ttl_seconds": args.ttl,
                    **meta,
                }
                if not args.force:
                    try:
                        existing = _load_state(state_file, default_ttl)
                    except (ValueError, OSError) as exc:
                        print(json.dumps({"ok": False, "reason": "corrupt_state", "error": str(exc)}, ensure_ascii=False, indent=2))
                        return 2
                    claimed_by = existing.get("claimed_by_session_id")
                    if (
                        existing.get("phase") == "AWAITING_USER_APPROVAL"
                        and existing.get("execution_side") == _side()
                        and now - _int_field(existing, "updated_at_epoch", 0) <= _int_field(existing, "ttl_seconds", default_ttl, positive=True)
                        and _is_aligned_with_repo(existing, meta)
                    ):
                        print(json.dumps({"ok": False, "reason": "active_user_approval", "saved": existing}, ensure_ascii=False, indent=2))
                        return 2
                    pass1_owner = existing.get("pass1_session_id")
                    if (
                        existing.get("phase") == "AWAITING_MASTER_RELOAD"
                        and existing.get("execution_side") == _side()
                        and now - _int_field(existing, "updated_at_epoch", 0) <= _int_field(existing, "ttl_seconds", default_ttl, positive=True)
                        and _is_aligned_with_repo(existing, meta)
                    ):
                        if claimed_by and claimed_by != sid:
                            print(json.dumps({"ok": False, "reason": "active_pass2_claimed", "saved": existing}, ensure_ascii=False, indent=2))
                            return 2
                        if not claimed_by and pass1_owner and pass1_owner != sid:
                            print(json.dumps({"ok": False, "reason": "active_master_reload", "saved": existing}, ensure_ascii=False, indent=2))
                            return 2
                _atomic_write_json(state_file, payload)
            print(json.dumps({"ok": True, "state_file": str(state_file), "state": payload}, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "verify-pass2":
            sid = args.session_id.strip()
            if not sid:
                print(json.dumps({"ok": False, "reason": "invalid_arguments", "error": "session-id must be non-empty"}, ensure_ascii=False, indent=2))
                return 2
            with _state_lock(state_file):
                meta = _repo_meta(repo_root)
                now = int(time.time())
                try:
                    saved = _load_state(state_file, default_ttl)
                except (ValueError, OSError):
                    print(json.dumps({"ok": False, "reason": "corrupt_state"}, ensure_ascii=False, indent=2))
                    return 2
                reason = None
                if saved.get("phase") != "AWAITING_MASTER_RELOAD":
                    reason = "idle_state"
                elif saved.get("execution_side") != _side():
                    reason = "side_mismatch"
                elif now - _int_field(saved, "updated_at_epoch", 0) > _int_field(saved, "ttl_seconds", default_ttl, positive=True):
                    reason = "expired_ttl"
                elif saved.get("pass1_session_id") == sid:
                    reason = "same_session_loop"
                elif saved.get("claimed_by_session_id") and saved.get("claimed_by_session_id") != sid:
                    reason = "already_claimed"
                elif not _is_aligned_with_repo(saved, meta):
                    reason = "repo_drift"
                ok = reason is None
                if ok and saved.get("claimed_by_session_id") != sid:
                    saved = {**saved, "claimed_by_session_id": sid}
                    _atomic_write_json(state_file, saved)
            print(json.dumps({"ok": ok, "reason": reason or "ready_for_pass2", "saved": saved}, ensure_ascii=False, indent=2))
            return 0 if ok else 2

        with _state_lock(state_file):
            meta = _repo_meta(repo_root)
            now = int(time.time())
            if not args.force:
                try:
                    saved = _load_state(state_file, default_ttl)
                except (ValueError, OSError) as exc:
                    print(json.dumps({"ok": False, "reason": "corrupt_state", "error": str(exc)}, ensure_ascii=False, indent=2))
                    return 1
                within_ttl = (
                    bool(saved)
                    and now - _int_field(saved, "updated_at_epoch", 0)
                    <= _int_field(saved, "ttl_seconds", default_ttl, positive=True)
                )
                same_side = saved.get("execution_side") == _side()
                if saved.get("phase") == "AWAITING_USER_APPROVAL" and same_side and within_ttl and _is_aligned_with_repo(saved, meta):
                    print(json.dumps({"ok": False, "reason": "active_user_approval", "error": "An active proposal requires user approval; use --force to explicitly override"}, ensure_ascii=False, indent=2))
                    return 1
                if (
                    saved.get("phase") == "AWAITING_MASTER_RELOAD"
                    and same_side
                    and within_ttl
                    and _is_aligned_with_repo(saved, meta)
                ):
                    claimed_by = saved.get("claimed_by_session_id")
                    caller_sid = args.session_id.strip()
                    if claimed_by and caller_sid and caller_sid == claimed_by:
                        pass
                    else:
                        if claimed_by:
                            reason = "active_pass2_claimed"
                            err_msg = "An active Pass 2 session has claimed the lock; pass --session-id <claiming_id> or use --force to explicitly override"
                        else:
                            reason = "active_master_reload"
                            err_msg = "An active Pass 1 reload lock is awaiting Master reload; use --force to explicitly override"
                        print(json.dumps({"ok": False, "reason": reason, "error": err_msg}, ensure_ascii=False, indent=2))
                        return 1
            if args.verified and args.readback_done:
                grounding = _run_repo_grounding_gate(repo_root)
                if grounding.get("ok") is not True:
                    print(json.dumps({
                        "ok": False,
                        "readback_verified": False,
                        "reason": "grounding_check_failed",
                        "error": grounding.get("error"),
                        "finding_count": grounding.get("finding_count", 0),
                        "findings": grounding.get("findings", []),
                    }, ensure_ascii=False, indent=2))
                    return 2
                axioms_res = _run_repo_axioms_static_gate(repo_root)
                if axioms_res.get("ok") is not True:
                    print(json.dumps({
                        "ok": False, "readback_verified": False, "reason": "axioms_static_check_failed",
                        "completed_checks": ["grounding", *axioms_res.get("completed_checks", [])],
                        "failed_check": axioms_res.get("failed_check"), "error": axioms_res.get("error"),
                    }, ensure_ascii=False, indent=2))
                    return 2
            if args.verified:
                post_meta = _repo_meta(repo_root)
                if args.readback_done and post_meta != meta:
                    print(json.dumps({
                        "ok": False,
                        "readback_verified": False,
                        "reason": "repo_changed_during_grounding",
                    }, ensure_ascii=False, indent=2))
                    return 2
                payload = {
                    "schema_version": 1,
                    "phase": "IDLE",
                    "last_verified_epoch": int(time.time()),
                    "readback_verified": bool(args.readback_done),
                    "execution_side": _side(),
                    **post_meta,
                }
                if args.readback_done:
                    payload["completed_checks"] = ["grounding", *axioms_res.get("completed_checks", [])]
                _atomic_write_json(state_file, payload)
            else:
                state_file.unlink(missing_ok=True)
        out: Dict[str, Any] = {
            "ok": True,
            "phase": "IDLE",
            "verified": bool(args.verified),
            "readback_verified": bool(args.verified and args.readback_done),
            "release_sync": _repo_release_sync(repo_root, meta.get("plugin_version", "")),
        }
        if args.verified and not args.readback_done:
            out["notice"] = "pending_cold_readback"
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "reason": "invalid_state_or_repo", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

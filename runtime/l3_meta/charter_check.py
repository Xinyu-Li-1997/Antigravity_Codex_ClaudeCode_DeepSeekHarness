# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""单向总控核验器（位于 L3，单向只读检验 CHARTER.md 规定的八项仓库基本规范，任何下层严禁反向导入）。"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib
from typing import Any
from urllib.parse import unquote
import xml.etree.ElementTree as ET

from runtime.l2_interop import peer_agent, select_card
from runtime.l3_meta import deploy, evolve, render

_AST_LAYER_RULES: dict[str, set[str]] = {
    "l0_core": {"runtime.l0_core"},
    "l1_continuity": {"runtime.l0_core", "runtime.l1_continuity"},
    "history": {"runtime.l0_core", "runtime.history"},
    "l2_interop": {"runtime.l0_core", "runtime.l2_interop"},
    "axioms": {"runtime.l0_core", "runtime.axioms"},
    "l3_meta": {
        "runtime.l0_core",
        "runtime.l1_continuity",
        "runtime.history",
        "runtime.l2_interop",
        "runtime.l3_meta",
    },
}

_STAGGERED_C0_BANNED: tuple[str, ...] = (
    "Staggered" + "C0",
    "staggered_c0_" + "reference",
    "错开" + "参考",
    "C0 " + "错开",
)

_BANNED_TERMS: tuple[str, ...] = (
    "守卫", "混合纤维", "窄输出", "双桥", "桥接态射", "传染闭包", "假设血统",
    "开放缺口", "判死废义", "状态元", "伴生核销", "真解误差", "距离度量",
    "兜底", "护栏", "门禁", "打通", "全绿", "落盘", "漏弹卡", "砍掉",
    "造轮子", "明牌", "裸用", "野字", "雪崩", "伪证万物", "实跑", "真内核", "强检",
    "硬契约", "事件契约", "预设契约", "钩子契约", "唯一真源", "单源真源", "版本真源",
    "对等工兵", "指定异端", "异端协作", "薄入口",
    "锚定", "黑洞", "巡检", "套娃", "冒充",
    "单一真源", "配置矩阵", "配置漂移", "受管围栏", "抓手", "拍板", "台账", "销账", "透传", "赋能",
    "方法族", "掉阶", "守门测试", "玩具算例", "上游锥起点",
    *_STAGGERED_C0_BANNED,
)

_RETIRED_TOKENS: tuple[str, ...] = (
    "isolated/",
    "ccswitch_admin.py",
    "status_guard.py",
    "handoff_gate.py",
    "coverage_gate.py",
    "release_gate.py",
    "axiom_gate.py",
    "axiom_kernel.py",
    "DissipationGeneric",
    "layer2m",
)

_SVG_RETIRED_TOKENS: tuple[str, ...] = (
    *_RETIRED_TOKENS,
    *_STAGGERED_C0_BANNED,
    "PreToolUse",
    "cae-harness",
    "cae_harness",
    "sync-mirror",
    "2M",
)

_PRIVACY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "windows_user_path",
        re.compile(
            r"""[A-Za-z]:(?:\\{1,2}|/+)Users(?:\\{1,2}|/+)"""
            r"""(?:(?!(?:demo(?:[ ]+user)?|example|user|u)(?:\\{1,2}|/+)|<)[^\s"'`\\/:<>|,;()\[\]，。；：]+(?:[ ]+[^\s"'`\\/:<>|,;()\[\]，。；：]+){0,3}(?:\\{1,2}|/+)"""
            r"""|(?!(?:demo(?:[ ]+user)?|example|user|u)(?:\\{1,2}|/+|["'`\s),;]|$)|<)[^\s"'`\\/:<>|,;()\[\]，。；：]+)""",
            re.I,
        ),
    ),
    (
        "unix_user_path",
        re.compile(
            r"""(?<![A-Za-z0-9_])/(?:home|Users)/"""
            r"""(?:(?!(?:demo(?:[ ]+user)?|example|user|u)/|<)[^\s"'`\\/:<>|,;()\[\]，。；：]+(?:[ ]+[^\s"'`\\/:<>|,;()\[\]，。；：]+){0,3}/"""
            r"""|(?!(?:demo(?:[ ]+user)?|example|user|u)(?:/|["'`\s),;]|$)|<)[^\s"'`\\/:<>|,;()\[\]，。；：]+(?=$|[\s"'`),;]))"""
        ),
    ),
    (
        "wsl_mnt_windows_user_path",
        re.compile(
            r"""(?<![A-Za-z0-9_])/mnt/[A-Za-z]/Users/"""
            r"""(?:(?!(?:demo(?:[ ]+user)?|example|user|u)/|<)[^\s"'`\\/:<>|,;()\[\]，。；：]+(?:[ ]+[^\s"'`\\/:<>|,;()\[\]，。；：]+){0,3}/"""
            r"""|(?!(?:demo(?:[ ]+user)?|example|user|u)(?:/|["'`\s),;]|$)|<)[^\s"'`\\/:<>|,;()\[\]，。；：]+(?=$|[\s"'`),;]))""",
            re.I,
        ),
    ),
    (
        "wsl_unc_home_path",
        re.compile(
            r"""(?:\\{2}|/{2})wsl(?:\.localhost|\$)(?:\\{1,2}|/+)[^\\/\s]+(?:\\{1,2}|/+)home(?:\\{1,2}|/+)"""
            r"""(?:(?!(?:demo(?:[ ]+user)?|example|user|u)(?:\\{1,2}|/+)|<)[^\s"'`\\/:<>|,;()\[\]，。；：]+(?:[ ]+[^\s"'`\\/:<>|,;()\[\]，。；：]+){0,3}(?:\\{1,2}|/+)"""
            r"""|(?!(?:demo(?:[ ]+user)?|example|user|u)(?:\\{1,2}|/+|["'`\s),;]|$)|<)[^\s"'`\\/:<>|,;()\[\]，。；：]+)""",
            re.I,
        ),
    ),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("real_sk_token", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}\b")),
    ("github_pat_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b")),
)

_IGNORE_DIRS = {
    ".git",
    "__pycache__",
    ".timestamps",
    ".agents",
    "state",
    "tmp_handoff",
    ".integration-evidence",
    "codex临时计划",
}
_TEXT_EXTS = {".py", ".md", ".tmpl", ".json", ".jsonl", ".tsv", ".lean", ".yml", ".yaml", ".ps1", ".sh", ".cff", ".toml", ".svg", ".html"}
_PRIVACY_TEXT_EXTS = _TEXT_EXTS | {".log", ".txt", ".out", ".csv"}
_EXTENSIONLESS_TEXT_FILES = frozenset({"NOTICE", "LICENSE"})
_CLI_ENTRYPOINTS = (
    "install.py",
    "runtime/l1_continuity/uguard_hook.py",
    "runtime/history/cae_history.py",
    "runtime/l2_interop/peer_agent.py",
    "runtime/axioms/cae_axioms.py",
)
_ALLOWED_SOURCE_EXTS = frozenset({".py", ".lean", ".ps1", ".sh"})
_LEAN_VERSION_HEADER_RE = re.compile(r"^\s*Lean\s*\(\s*version\s+([0-9A-Za-z.+_-]+)(?:[,\s)]|$)")
_ALLOWED_LEAN_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
_SVG_2M_RE = re.compile(r"(?:^|[^0-9a-z])l?2m(?![a-z])", re.I)


def is_in_ignored_dir(
    rel_parts: tuple[str, ...] | list[str],
    ignore_dirs: set[str] | frozenset[str] = _IGNORE_DIRS,
    *,
    is_dir: bool = False,
) -> bool:
    """判断相对路径是否位于受忽略目录内（文件仅检查父目录层级，目录检查全部目录层级）。"""
    dir_parts = rel_parts if is_dir else rel_parts[:-1]
    return any(part in ignore_dirs for part in dir_parts)


def _has_cli_token(text: str, token: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9_-]){re.escape(token)}(?![A-Za-z0-9_-])", text))


def _is_exact_lean_436_version(ver_str: object) -> bool:
    if not isinstance(ver_str, str):
        return False
    text = ver_str.strip()
    if text == "4.36.0":
        return True
    m = _LEAN_VERSION_HEADER_RE.match(text)
    return bool(m and m.group(1) == "4.36.0")


def _extract_sample_hook_command(client: str, h_obj: Any) -> str | None:
    if not isinstance(h_obj, dict):
        return None
    if client == "antigravity":
        root_map = h_obj.get("user-guard-lifecycle")
        if not isinstance(root_map, dict):
            return None
        entries = root_map.get("SessionStart")
        if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
            return None
        cmd = entries[0].get("command")
        return cmd if isinstance(cmd, str) else None
    root_map = h_obj.get("hooks")
    if not isinstance(root_map, dict):
        return None
    entries = root_map.get("SessionStart")
    if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
        return None
    inner = entries[0].get("hooks")
    if not isinstance(inner, list) or not inner or not isinstance(inner[0], dict):
        return None
    cmd = inner[0].get("command")
    return cmd if isinstance(cmd, str) else None


def _imported_modules(py_file: Path, repo: Path | None = None) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8-sig"), filename=str(py_file))
    found: set[str] = set()
    pkg_parts: list[str] = []
    if repo is not None:
        try:
            rel_parts = list(py_file.relative_to(repo).parts)
            pkg_parts = rel_parts[:-1]
        except ValueError:
            pkg_parts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0 and repo is not None:
                up = node.level - 1
                if up > len(pkg_parts):
                    found.add("<invalid_relative_import>")
                    continue
                base = pkg_parts[: len(pkg_parts) - up]
                if node.module:
                    resolved = ".".join([*base, node.module])
                    found.add(resolved)
                    if resolved == "runtime":
                        for alias in node.names:
                            if alias.name != "*":
                                found.add(f"runtime.{alias.name}")
                else:
                    for alias in node.names:
                        if alias.name != "*":
                            found.add(".".join([*base, alias.name]))
            elif node.module:
                found.add(node.module)
                if node.module == "runtime":
                    for alias in node.names:
                        if alias.name != "*":
                            found.add(f"runtime.{alias.name}")
    return found


_IMPORT_FALLBACK_EXCEPTIONS = frozenset({"ImportError", "ModuleNotFoundError", "Exception", "BaseException"})


def _handler_catches_import_error(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    if isinstance(handler.type, ast.Name):
        return handler.type.id in _IMPORT_FALLBACK_EXCEPTIONS
    if isinstance(handler.type, ast.Tuple):
        return any(
            isinstance(elt, ast.Name) and elt.id in _IMPORT_FALLBACK_EXCEPTIONS
            for elt in handler.type.elts
        )
    return False


def _has_deployed_dual_import_fallback(tree: ast.Module) -> bool:
    """检查包含 runtime.* 导入的平铺部署模块中每一处 runtime.* 导入是否均位于捕获 ImportError 的 try 主体中。"""
    saw_rt_import = False

    def _walk(node: ast.AST, in_import_fallback: bool) -> bool:
        nonlocal saw_rt_import
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for child in ast.iter_child_nodes(node):
                if not _walk(child, False):
                    return False
            return True
        if isinstance(node, ast.Try):
            catches = any(_handler_catches_import_error(h) for h in node.handlers)
            for stmt in node.body:
                if not _walk(stmt, in_import_fallback or catches):
                    return False
            for handler in node.handlers:
                if not _walk(handler, in_import_fallback):
                    return False
            for stmt in node.orelse:
                if not _walk(stmt, in_import_fallback):
                    return False
            for stmt in node.finalbody:
                if not _walk(stmt, in_import_fallback):
                    return False
            return True
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "runtime" or alias.name.startswith("runtime."):
                    saw_rt_import = True
                    if not in_import_fallback:
                        return False
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level > 0 or mod == "runtime" or mod.startswith("runtime."):
                saw_rt_import = True
                if not in_import_fallback:
                    return False
        for child in ast.iter_child_nodes(node):
            if not _walk(child, in_import_fallback):
                return False
        return True

    return _walk(tree, False) and saw_rt_import


def _check_one_way_ast_layers(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    stem_layers: dict[str, set[str]] = {}
    stdlib_names = sys.stdlib_module_names
    for layer in _AST_LAYER_RULES:
        ldir = repo / "runtime" / layer
        if ldir.is_dir():
            for sub in sorted(ldir.iterdir()):
                if sub.is_dir() and sub.name != "__pycache__":
                    issues.append(f"runtime/{layer}/ 必须保持平铺结构，禁止嵌套子目录: {sub.relative_to(repo).as_posix()}")
            for pf in ldir.rglob("*.py"):
                if "__pycache__" not in pf.parts:
                    stem_layers.setdefault(pf.stem, set()).add(f"runtime.{layer}")
    for stem, owners in sorted(stem_layers.items()):
        if stem == "__init__":
            continue
        if len(owners) > 1:
            issues.append(f"runtime/* 存在跨层同名模块词干冲突 ({stem}): {sorted(owners)}")
    runtime_allowed_tops = set(stem_layers) | {"runtime", "_lib"}
    general_allowed_tops = runtime_allowed_tops | {"install", "tests"}

    def _check_stdlib_only(py_file: Path, imports: set[str], *, allow_top_entries: bool = False) -> None:
        rel = py_file.relative_to(repo).as_posix()
        allowed_tops = general_allowed_tops if allow_top_entries else runtime_allowed_tops
        for imp in imports:
            if imp == "<invalid_relative_import>":
                issues.append(f"{rel} 存在越界相对导入")
                continue
            top = imp.split(".", 1)[0]
            if top not in stdlib_names and top not in allowed_tops:
                issues.append(f"{rel} 存在非标准库或越层顶层导入: {imp}")

    checked_files: set[Path] = set()
    flat_deployed_layers = frozenset({"l1_continuity", "history", "l2_interop", "axioms"})
    for layer, allowed in _AST_LAYER_RULES.items():
        ldir = repo / "runtime" / layer
        if not ldir.is_dir():
            issues.append(f"缺少层目录: runtime/{layer}")
            continue
        for pf in sorted(ldir.rglob("*.py")):
            if "__pycache__" in pf.parts:
                continue
            checked_files.add(pf.resolve())
            rel = pf.relative_to(repo).as_posix()
            if pf.name != "__init__.py" and pf.stem in stdlib_names:
                issues.append(f"{rel} 模块词干与 Python 标准库同名，平铺部署会遮蔽标准库: {pf.stem}")
            src_txt = pf.read_text(encoding="utf-8-sig")
            tree = ast.parse(src_txt, filename=str(pf))
            imports = _imported_modules(pf, repo)
            _check_stdlib_only(pf, imports, allow_top_entries=False)
            if (
                layer in flat_deployed_layers
                and pf.name != "__init__.py"
                and any(imp == "runtime" or imp.startswith("runtime.") for imp in imports)
                and not _has_deployed_dual_import_fallback(tree)
            ):
                issues.append(f"{rel} 包含仓内 runtime.* 导入但缺少部署态 except ImportError 或 ModuleNotFoundError 回退分支")
            for imp in imports:
                if imp == "isolated" or imp.startswith("isolated."):
                    issues.append(f"{rel} 禁止导入 isolated: {imp}")
                if imp == "install" or imp.startswith("install."):
                    issues.append(f"{rel} 禁止反向导入顶层入口 {imp}")
                if imp == "runtime" or imp.startswith("runtime."):
                    parts = imp.split(".")
                    pkg = ".".join(parts[:2]) if len(parts) >= 2 else imp
                    if pkg != "runtime" and pkg not in allowed:
                        issues.append(f"{rel} 违反单向依赖导入 {imp}")
                else:
                    top = imp.split(".", 1)[0]
                    if top not in stdlib_names and top in stem_layers and not (stem_layers[top] & allowed):
                        issues.append(f"{rel} 违反单向依赖裸导入跨层模块 {imp}")

    inst_file = repo / "install.py"
    if inst_file.is_file():
        checked_files.add(inst_file.resolve())
        inst_imports = _imported_modules(inst_file, repo)
        _check_stdlib_only(inst_file, inst_imports, allow_top_entries=True)
        for imp in inst_imports:
            if imp == "isolated" or imp.startswith("isolated.") or imp.startswith("runtime.axioms"):
                issues.append(f"install.py 禁止直接导入 {imp}")
            top = imp.split(".", 1)[0]
            if top not in stdlib_names and stem_layers.get(top) == {"runtime.axioms"}:
                issues.append(f"install.py 禁止裸导入科研域模块 {imp}")

    # 递归核查仓库内其余全部受管 .py 文件（含 tests/ 等）的标准库纯洁性
    for pf in sorted(repo.rglob("*.py")):
        if not pf.is_file():
            continue
        if is_in_ignored_dir(pf.relative_to(repo).parts, _IGNORE_DIRS):
            continue
        if pf.resolve() in checked_files:
            continue
        _check_stdlib_only(pf, _imported_modules(pf, repo), allow_top_entries=True)

    for rel_entry in _CLI_ENTRYPOINTS:
        ep = repo / rel_entry
        if ep.is_file():
            ep_txt = ep.read_text(encoding="utf-8-sig", errors="replace")
            if "sys.dont_write_bytecode = True" not in ep_txt:
                issues.append(f"CLI 入口脚本缺少字节码禁写防护 (sys.dont_write_bytecode = True): {rel_entry}")

    pycache_parent_ignore = _IGNORE_DIRS - {"__pycache__"}
    caches = [
        p.relative_to(repo).as_posix()
        for p in repo.rglob("__pycache__")
        if not is_in_ignored_dir(p.relative_to(repo).parts, pycache_parent_ignore)
    ]
    if caches:
        issues.append(f"仓库残留 __pycache__: {caches[:5]}")
    return {"ok": not issues, "issues": issues}


def _extract_skill_frontmatter_description(raw_text: str) -> str | None:
    norm = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    m_fm = re.match(r"^---\n([\s\S]*?)\n---\n", norm)
    if not m_fm:
        return None
    desc_lines: list[str] = []
    in_desc = False
    for ln in m_fm.group(1).splitlines():
        if ln.startswith("description:"):
            in_desc = True
            tail = ln.split(":", 1)[1].strip()
            if tail not in ("", ">", ">-", "|", "|-"):
                if tail.startswith('"') and tail.endswith('"'):
                    try:
                        desc_lines.append(str(json.loads(tail)))
                    except ValueError:
                        desc_lines.append(tail.strip('"'))
                else:
                    desc_lines.append(tail.strip("'"))
        elif in_desc:
            if ln.startswith((" ", "\t")):
                desc_lines.append(ln.strip())
            else:
                in_desc = False
    joined = " ".join(x for x in desc_lines if x).strip()
    return joined or None


def _check_rendered_client_platform_matrix(repo: Path) -> list[str]:
    """在内存中校验 5 客户端 × 2 平台 × 2 模式（20 组合，含空格路径）的全部渲染产物，强制零斜杠命令、字节预算与五向对称隔离。"""
    issues: list[str] = []
    rel_script_re = re.compile(r"(?<![/\w.-])(?:skills/cae-(?:interop|history|axioms)|scripts/cae_axioms\.py)")
    slash_cmd_re = re.compile(
        r"(?<![A-Za-z0-9_.:/-])/(?:plan|grill-me|goal|boost|teamwork|swarm|browser|schedule|compact|review|code-review|clean-review|peer-card|self-check|agents|hooks|skills|run-workflow|cae-[a-z-]+)\b"
    )
    client_exclusive_tokens: dict[str, tuple[str, ...]] = {
        "antigravity": ("ask_question", "exit_plan_mode", "invoke_subagent", "run_workflow", "PreInvocation"),
        "codex": ("request_user_input", "spawn_agent", "skip_host_skill_discovery", "$cae-"),
        "claude": ("AskUserQuestion", "--worktree", "CC Switch 激活卡片"),
        "dsh": ("native_file_sandbox", "ask_user_question", "agent_team"),
        "opencode": ("subagent_depth=1", "opencode.json` 声明式权限"),
    }
    no_hook_forbidden_tokens = (
        "hooks.json",
        "PreInvocation",
        "SessionStart",
        "UserPromptSubmit",
        "PostCompact",
        "`Stop`",
        "自动注入的历轮原话",
        "连续性钩子与子代理卡片",
    )
    dsh_forbidden_card_tokens = (
        "readonly-clean",
        "readonly-auditor",
        "readonly-collaborator",
        "readonly-reader",
    )
    self_cli_map = {
        "antigravity": "agy",
        "codex": "codex",
        "claude": "claude",
        "dsh": "dsh",
        "opencode": "opencode",
    }

    for runtime_only in (False, True):
        mode_tag = "runtime_only" if runtime_only else "full"
        for plat in ("windows", "posix"):
            py_sim = (
                "C:/Users/demo user/Python 3.14/python.exe"
                if plat == "windows"
                else "/home/demo user/.local/bin/python3.14"
            )
            base = Path("C:/Users/demo user/sim_root") if plat == "windows" else Path("/home/demo user/sim_root")
            sim_targets = deploy.ClientTargets(
                antigravity=base / "agy" / "plugins" / "user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "opencode",
            )
            try:
                plan = deploy.build_install_plan(
                    repo,
                    sim_targets,
                    clients=list(deploy.ALL_CLIENTS),
                    python_exe=py_sim,
                    runtime_only=runtime_only,
                    no_zotero=True,
                    target_platform=plat,
                )
            except Exception as exc:
                issues.append(f"多端配置渲染失败 (platform={plat}, mode={mode_tag}): {exc}")
                continue

            for client in deploy.ALL_CLIENTS:
                croot = getattr(sim_targets, client)
                cfiles = {
                    p.relative_to(croot).as_posix(): raw
                    for p, raw in plan.writes.items()
                    if p.is_relative_to(croot)
                }
                if not cfiles:
                    issues.append(f"渲染产物为空: {client}/{plat}/{mode_tag}")
                    continue

                rules_rel = {
                    "antigravity": "rules/AGENTS.md",
                    "codex": "AGENTS.md",
                    "claude": "CLAUDE.md",
                    "dsh": "AGENTS.md",
                    "opencode": "AGENTS.md",
                }[client]
                required_rels = [
                    rules_rel,
                    "skills/cae-interop/SKILL.md",
                    "skills/cae-interop/fleet_profile.json",
                    "skills/cae-interop/scripts/core.py",
                    "skills/cae-interop/scripts/catalog.py",
                    "skills/cae-interop/scripts/select_card.py",
                    "skills/cae-interop/scripts/peer_agent.py",
                    "skills/cae-history/SKILL.md",
                    "skills/cae-history/scripts/core.py",
                    "skills/cae-history/scripts/transcript_events.py",
                    "skills/cae-history/scripts/history_store.py",
                    "skills/cae-history/scripts/history_core.py",
                    "skills/cae-history/scripts/history_schedule.py",
                    "skills/cae-history/scripts/cae_history.py",
                ]
                if not runtime_only:
                    expected_axiom_scripts = [
                        f"skills/cae-axioms/scripts/{f.name}"
                        for f in deploy.iter_flat_layer_scripts(repo, "runtime/axioms")
                    ]
                    if "skills/cae-axioms/scripts/cae_axioms.py" not in expected_axiom_scripts:
                        issues.append("runtime/axioms/ 缺少必需入口 cae_axioms.py")
                    required_rels.extend([
                        "skills/cae-writing/SKILL.md",
                        "skills/cae-writing/references/prose-baseline.md",
                        "skills/cae-numerical/SKILL.md",
                        "skills/cae-axioms/SKILL.md",
                        "skills/cae-axioms/scripts/core.py",
                        *expected_axiom_scripts,
                        "skills/cae-axioms/cases/cases.jsonl",
                        "skills/cae-axioms/lexicon/grammar_core.json",
                        "skills/cae-axioms/lexicon/concepts.jsonl",
                        "skills/cae-axioms/lean/CoreSignatures.lean",
                        "skills/cae-axioms/lean/GeneratedLexicon.lean",
                        "skills/cae-axioms/lean/CaseWitnesses.lean",
                        "skills/cae-axioms/lean/KernelAudit.lean",
                        "skills/cae-axioms/references/01-logic-grammar-and-identifiability.md",
                        "skills/cae-axioms/references/02-pure-math-and-generalized-nlp.md",
                        "skills/cae-axioms/references/03-spacetime-quantum-continuum-and-chaos.md",
                        "skills/cae-axioms/references/04-finite-machine-c0-reference-and-cost.md",
                    ])
                    actual_ax_scripts = sorted(
                        rel for rel in cfiles
                        if rel.startswith("skills/cae-axioms/scripts/") and rel.endswith(".py")
                    )
                    expected_ax_set = sorted(["skills/cae-axioms/scripts/core.py", *expected_axiom_scripts])
                    if actual_ax_scripts and actual_ax_scripts != expected_ax_set:
                        issues.append(
                            f"cae-axioms/scripts/ 分发集合与 runtime/axioms/ 平铺源码不一致 ({client}/{plat}): "
                            f"actual={actual_ax_scripts}, expected={expected_ax_set}"
                        )
                else:
                    leaked_research = [
                        rel for rel in cfiles
                        if rel.startswith(("skills/cae-writing/", "skills/cae-numerical/", "skills/cae-axioms/"))
                    ]
                    if leaked_research:
                        issues.append(f"--runtime-only 禁止分发科研技能文件 ({client}/{plat}): {leaked_research[:5]}")

                if client == "antigravity":
                    required_rels.extend([
                        "plugin.json",
                        "hooks.json",
                        "hooks/uguard_hook.py",
                        "hooks/_lib/core.py",
                        "hooks/_lib/transcript.py",
                        "hooks/_lib/recovery.py",
                        "hooks/_lib/handoff.py",
                        "skills/self-check/SKILL.md",
                    ])
                elif client == "codex":
                    required_rels.extend([
                        "config.toml",
                        "hooks.json",
                        "hooks/uguard_hook.py",
                        "hooks/_lib/core.py",
                        "hooks/_lib/transcript.py",
                        "hooks/_lib/recovery.py",
                        "hooks/_lib/handoff.py",
                    ])
                elif client == "claude":
                    required_rels.extend([
                        "settings.json",
                        "hooks/uguard_hook.py",
                        "hooks/_lib/core.py",
                        "hooks/_lib/transcript.py",
                        "hooks/_lib/recovery.py",
                        "hooks/_lib/handoff.py",
                        *(f"commands/{cname}" for cname in render.MANAGED_COMMAND_FILES),
                    ])
                elif client == "opencode":
                    required_rels.extend([
                        "opencode.json",
                        render.OPENCODE_OWNERSHIP_FILE,
                        "agents/readonly-clean.md",
                        *(f"commands/{cname}" for cname in render.MANAGED_COMMAND_FILES),
                    ])

                for req_rel in required_rels:
                    if req_rel not in cfiles:
                        issues.append(f"渲染产物缺少必需文件 ({client}/{plat}/{mode_tag}): {req_rel}")

                if rules_rel in cfiles and len(cfiles[rules_rel]) > 2560:
                    issues.append(
                        f"常驻全局规则超出 2560 字节预算 ({client}/{plat}/{mode_tag}/{rules_rel}): {len(cfiles[rules_rel])} B"
                    )

                if client == "dsh":
                    bad_dsh = [rel for rel in cfiles if rel == "hooks.json" or rel.startswith(("hooks/", "agents/", "commands/"))]
                    if bad_dsh:
                        issues.append(f"DSH 禁止分发外部钩子、代理卡片或命令模板 ({plat}/{mode_tag}): {bad_dsh[:5]}")
                else:
                    if client == "opencode":
                        bad_oc = [rel for rel in cfiles if rel in ("hooks.json", "settings.json") or rel.startswith("hooks/")]
                        if bad_oc:
                            issues.append(f"OpenCode 禁止分发外部钩子文件 ({plat}/{mode_tag}): {bad_oc[:5]}")
                        try:
                            oc_obj = json.loads(cfiles["opencode.json"].decode("utf-8"))
                            oc_exp = oc_obj.get("experimental") if isinstance(oc_obj.get("experimental"), dict) else {}
                            if oc_exp.get("subagent_depth") != 1 or "-opencode.provider.openai-context-caps" not in (oc_obj.get("plugins") or []):
                                issues.append(f"OpenCode opencode.json 缺少受管基线字段 ({plat}/{mode_tag})")
                        except (KeyError, ValueError) as exc:
                            issues.append(f"OpenCode opencode.json 校验失败 ({plat}/{mode_tag}): {exc}")
                        try:
                            own_raw = cfiles[render.OPENCODE_OWNERSHIP_FILE].decode("utf-8")
                            own_obj = render.parse_opencode_ownership(own_raw)
                            if (
                                not isinstance(own_obj, dict)
                                or own_obj.get("created_file") is not True
                                or not own_obj.get("added_plugin")
                                or not own_obj.get("added_paths")
                            ):
                                issues.append(f"OpenCode {render.OPENCODE_OWNERSHIP_FILE} 归属清单内容异常 ({plat}/{mode_tag})")
                        except (KeyError, ValueError) as exc:
                            issues.append(f"OpenCode {render.OPENCODE_OWNERSHIP_FILE} 校验失败 ({plat}/{mode_tag}): {exc}")
                        for ro_rel in (
                            "agents/readonly-auditor.md",
                            "agents/readonly-collaborator.md",
                            "agents/readonly-reader.md",
                            "agents/readonly-clean.md",
                        ):
                            ro_txt = cfiles.get(ro_rel, b"").decode("utf-8", errors="replace")
                            if (
                                '  - action: "*"\n    resource: "*"\n    effect: deny\n' not in ro_txt
                                or '  - action: read\n    resource: "*.env"\n    effect: deny\n' not in ro_txt
                                or '  - action: read\n    resource: "*.env.*"\n    effect: deny\n' not in ro_txt
                                or '  - action: read\n    resource: "*.env.example"\n    effect: allow\n' not in ro_txt
                            ):
                                issues.append(f"OpenCode 只读卡片缺少默认全拒或 *.env 凭据读取保护 ({plat}/{mode_tag}/{ro_rel})")
                            if ro_rel in ("agents/readonly-auditor.md", "agents/readonly-clean.md") and "\nmode: all\n" not in ro_txt:
                                issues.append(f"OpenCode 顶层可调用只读卡片须声明 mode: all ({plat}/{mode_tag}/{ro_rel})")
                        oc_clean_txt = cfiles.get("agents/readonly-clean.md", b"").decode("utf-8", errors="replace")
                        if '  - action: skill\n    resource: "*"\n    effect: deny\n' not in oc_clean_txt:
                            issues.append(f"OpenCode readonly-clean.md 必须声明 skill: deny ({plat}/{mode_tag})")
                    elif client in ("antigravity", "codex"):
                        leaked_cmds = [rel for rel in cfiles if rel.startswith("commands/")]
                        if leaked_cmds:
                            issues.append(f"{client} 不应分发 commands/*.md ({plat}/{mode_tag}): {leaked_cmds}")

                    card_ext = ".toml" if client == "codex" else ".md"
                    expected_cards = {
                        f"agents/readonly-auditor{card_ext}",
                        f"agents/readonly-collaborator{card_ext}",
                        f"agents/readonly-reader{card_ext}",
                        f"agents/readonly-clean{card_ext}",
                    }
                    agent_cards = {rel for rel in cfiles if rel.startswith("agents/")}
                    leaked_peers = sorted(rel for rel in agent_cards if Path(rel).name.startswith("peer-"))
                    if leaked_peers:
                        issues.append(f"{client}/{plat}/{mode_tag} 禁止分发已退役的 peer-* 包装卡片: {leaked_peers}")
                    if agent_cards != expected_cards:
                        issues.append(
                            f"{client}/{plat}/{mode_tag} 代理卡片集合须恰为四张原生只读与净室卡: actual={sorted(agent_cards)}"
                        )
                    if client == "antigravity":
                        for crel in sorted(expected_cards):
                            ctxt = cfiles.get(crel, b"").decode("utf-8", errors="replace")
                            if '"finish"' in ctxt:
                                issues.append(f"Antigravity 卡片禁止包含未映射挂起工具 finish ({plat}/{mode_tag}/{crel})")
                            if "\nsubagent: true\n" not in ctxt or "\nmainAgent: false\n" not in ctxt:
                                issues.append(f"Antigravity 卡片须声明 subagent: true 与 mainAgent: false ({plat}/{mode_tag}/{crel})")
                        agy_clean_txt = cfiles.get("agents/readonly-clean.md", b"").decode("utf-8", errors="replace")
                        if "\ninheritCustomizations: false\n" not in agy_clean_txt or "\ninheritMcp: false\n" not in agy_clean_txt:
                            issues.append(f"Antigravity readonly-clean.md 须声明 inheritCustomizations: false 与 inheritMcp: false ({plat}/{mode_tag})")
                        agy_sc_txt = cfiles.get("skills/self-check/SKILL.md", b"").decode("utf-8", errors="replace")
                        if "\ndisable-model-invocation: true\n" not in agy_sc_txt:
                            issues.append(f"Antigravity skills/self-check/SKILL.md 须声明 disable-model-invocation: true ({plat}/{mode_tag})")
                        if "plugin.json" in cfiles:
                            try:
                                pj_obj = json.loads(cfiles["plugin.json"].decode("utf-8"))
                                if len(str(pj_obj.get("description") or "")) > 160:
                                    issues.append(f"Antigravity plugin.json description 超出 160 字符 ({plat}/{mode_tag})")
                                sp_list = pj_obj.get("suggestedPrompts")
                                if not isinstance(sp_list, list) or len(sp_list) > 3:
                                    issues.append(f"Antigravity plugin.json suggestedPrompts 须不超过 3 条 ({plat}/{mode_tag})")
                            except ValueError as exc:
                                issues.append(f"Antigravity plugin.json 解析失败 ({plat}/{mode_tag}): {exc}")
                    if client == "codex":
                        for rel, raw in cfiles.items():
                            if rel.startswith("agents/") and rel.endswith(".toml"):
                                try:
                                    tomllib.loads(raw.decode("utf-8"))
                                except Exception as exc:
                                    issues.append(f"Codex 卡片 TOML 语法错误 ({plat}/{mode_tag}/{rel}): {exc}")
                    if client in ("antigravity", "codex", "claude"):
                        hooks_key = "settings.json" if client == "claude" else "hooks.json"
                        if hooks_key in cfiles:
                            h_txt = cfiles[hooks_key].decode("utf-8")
                            if "PreToolUse" in h_txt:
                                issues.append(f"{client}/{plat}/{mode_tag}/{hooks_key} 禁止包含 PreToolUse")
                            try:
                                h_obj = json.loads(h_txt)
                            except ValueError as exc:
                                issues.append(f"{client}/{plat}/{mode_tag}/{hooks_key} 非合法 JSON: {exc}")
                            else:
                                sample_cmd = _extract_sample_hook_command(client, h_obj)
                                if sample_cmd is None:
                                    issues.append(f"{client}/{plat}/{mode_tag}/{hooks_key} 缺少合法 SessionStart 钩子命令结构")
                                else:
                                    if f'"{py_sim}"' not in sample_cmd:
                                        issues.append(f"{client}/{plat}/{mode_tag}/{hooks_key} 未正确引用带空格 Python 3.14 路径")
                                    if client == "antigravity":
                                        if " ./hooks/uguard_hook.py " not in sample_cmd or croot.as_posix() in sample_cmd:
                                            issues.append(f"antigravity/{plat}/{mode_tag}/hooks.json 必须采用相对路径 ./hooks/uguard_hook.py")
                                    elif f'"{croot.as_posix()}/hooks/uguard_hook.py"' not in sample_cmd:
                                        issues.append(f"{client}/{plat}/{mode_tag}/{hooks_key} 未正确引用带空格钩子脚本路径")

                for rel, raw in cfiles.items():
                    if not rel.endswith((".md", ".toml", ".json")):
                        continue
                    txt = raw.decode("utf-8", errors="replace")
                    if render._LEFTOVER_DIRECTIVE_RE.search(txt) or render._LEFTOVER_PLACEHOLDER_RE.search(txt):
                        issues.append(f"渲染产物残留条件标记或占位符 ({client}/{plat}/{mode_tag}/{rel})")

                    if rel.endswith(".md"):
                        in_fence = False
                        parent_parts = list(Path(rel).parent.parts)
                        for md_ln in txt.splitlines():
                            if md_ln.strip().startswith(("```", "~~~")):
                                in_fence = not in_fence
                                continue
                            if in_fence:
                                continue
                            for m_lnk in _MD_INLINE_OR_CODE_RE.finditer(md_ln):
                                lnk_target = m_lnk.group(1) or m_lnk.group(2)
                                if not lnk_target or lnk_target.startswith(("http://", "https://", "mailto:", "file://", "conversation://", "#")):
                                    continue
                                path_part = unquote(lnk_target.split("#", 1)[0])
                                if not path_part:
                                    continue
                                norm_parts = list(parent_parts)
                                escaped = False
                                for seg in path_part.split("/"):
                                    if not seg or seg == ".":
                                        continue
                                    if seg == "..":
                                        if not norm_parts:
                                            escaped = True
                                            break
                                        norm_parts.pop()
                                    else:
                                        norm_parts.append(seg)
                                resolved_rel = "/".join(norm_parts)
                                if escaped or resolved_rel not in cfiles:
                                    issues.append(f"分发态 Markdown 仓外断链 ({client}/{plat}/{mode_tag}/{rel}) -> {lnk_target}")

                    is_rules_doc = rel in ("rules/AGENTS.md", "AGENTS.md", "CLAUDE.md")
                    is_rendered_doc = is_rules_doc or rel.endswith("/SKILL.md") or rel.startswith(("agents/", "commands/"))
                    if not is_rendered_doc:
                        continue
                    if rel.startswith("commands/") and render.MANAGED_COMMAND_MARKER not in txt:
                        issues.append(f"受管命令产物缺少 MANAGED_COMMAND_MARKER ({client}/{plat}/{mode_tag}/{rel})")

                    if rel_script_re.search(txt):
                        issues.append(f"渲染产物残留仓内相对脚本路径 ({client}/{plat}/{mode_tag}/{rel})")

                    if plat == "posix" and "```powershell" in txt:
                        issues.append(f"POSIX 产物残留 powershell 代码块 ({client}/{mode_tag}/{rel})")
                    if plat == "windows" and "```bash" in txt:
                        issues.append(f"Windows 产物残留 bash 代码块 ({client}/{mode_tag}/{rel})")

                    # 五端全局规则严禁硬编码客户端斜杠命令列举与宿主内部标记
                    if is_rules_doc:
                        m_slash = slash_cmd_re.search(txt)
                        if m_slash:
                            issues.append(f"全局规则禁止硬编码客户端斜杠命令 '{m_slash.group(0)}' ({client}/{plat}/{mode_tag}/{rel})")
                        if "GOAL_CANCELLED" in txt:
                            issues.append(f"全局规则禁止硬编码宿主内部标记 GOAL_CANCELLED ({client}/{plat}/{mode_tag}/{rel})")
                        if runtime_only and ("cae-writing" in txt or "cae-numerical" in txt or "cae-axioms" in txt):
                            issues.append(f"--runtime-only 全局规则残留未安装技能引用 ({client}/{plat}/{rel})")

                    # 五向对称跨端专属词隔离检查
                    for owner, tokens in client_exclusive_tokens.items():
                        if client == owner:
                            continue
                        for tok in tokens:
                            if tok in txt:
                                issues.append(f"跨端泄露: {owner} 专属词 '{tok}' 出现在 {client}/{plat}/{mode_tag}/{rel}")

                    if client in ("dsh", "opencode") and rel == "AGENTS.md":
                        for tok in no_hook_forbidden_tokens:
                            if tok in txt:
                                issues.append(f"{client} 全局规则泄露外部钩子承诺 '{tok}' ({plat}/{mode_tag}/{rel})")
                    if client == "dsh" and rel == "AGENTS.md":
                        for card_tok in dsh_forbidden_card_tokens:
                            if card_tok in txt:
                                issues.append(f"dsh 全局规则禁止泄漏外部代理卡片名 '{card_tok}' ({plat}/{mode_tag}/{rel})")

                    if rel == "skills/cae-interop/SKILL.md":
                        self_cli = self_cli_map[client]
                        if f"--target {self_cli}" in txt:
                            issues.append(f"{client}/{plat}/{mode_tag} cae-interop/SKILL.md 示例不应指向自身 (--target {self_cli})")

    return issues


def _check_cli_and_preset_contracts(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    help_proc, help_err = _run_checked_subprocess(
        [sys.executable, "-B", "-X", "utf8", str(repo / "install.py"), "--help"],
        repo,
        15,
    )
    if help_proc is None:
        issues.append(f"install.py --help 异常: {help_err}")
    elif help_proc.returncode != 0:
        issues.append(f"install.py --help 执行失败 (rc={help_proc.returncode}): {help_proc.stderr.strip()[:160]}")
    else:
        for flag in (
            "--probe-apps",
            "--audit-upgrade",
            "--full-scan",
            "--offline",
            "--local-only",
            "--verify-charter",
            "--export-panorama",
            "--runtime-only",
            "--dry-run",
            "--uninstall",
            "--opencode-home",
        ):
            if not _has_cli_token(help_proc.stdout, flag):
                issues.append(f"install.py --help 缺少必需参数 {flag}")

    pano_proc, pano_err = _run_checked_subprocess(
        [sys.executable, "-B", "-X", "utf8", str(repo / "install.py"), "--export-panorama", "--check"],
        repo,
        30,
    )
    if pano_proc is None:
        issues.append(f"install.py --export-panorama --check 异常: {pano_err}")
    elif pano_proc.returncode != 0:
        issues.append(
            f"install.py --export-panorama --check 失败 (rc={pano_proc.returncode}): {(pano_proc.stdout + pano_proc.stderr).strip()[:200]}"
        )

    for required_script in (
        "install.ps1",
        "install.sh",
        "runtime/l2_interop/peer_agent.py",
        "runtime/history/cae_history.py",
        "runtime/axioms/cae_axioms.py",
    ):
        if not (repo / required_script).is_file():
            issues.append(f"缺少核心入口脚本 {required_script}")

    expected_active_skills = ("cae-interop", "cae-history", "cae-writing", "cae-numerical", "cae-axioms")
    if deploy.ACTIVE_SKILLS != expected_active_skills:
        issues.append(f"deploy.ACTIVE_SKILLS 与总纲不一致: {deploy.ACTIVE_SKILLS}")
    if (repo / "template" / "skills" / "cae-harness").exists():
        issues.append("template/skills/ 下禁止保留已退役的 cae-harness 目录")
    skills_tpl_root = repo / "template" / "skills"
    if not skills_tpl_root.is_dir():
        issues.append("缺少技能模板目录 template/skills/")
    else:
        actual_skill_dirs = {p.name for p in skills_tpl_root.iterdir() if p.is_dir()}
        expected_skill_dirs = set(deploy.ACTIVE_SKILLS)
        if actual_skill_dirs != expected_skill_dirs:
            extra_skills = sorted(actual_skill_dirs - expected_skill_dirs)
            missing_skills = sorted(expected_skill_dirs - actual_skill_dirs)
            issues.append(
                f"template/skills/ 子目录集合须严格等于 deploy.ACTIVE_SKILLS（多出: {extra_skills}，缺少: {missing_skills}）"
            )
        else:
            neg_boundary_re = re.compile(r"(?:勿加载|切勿加载|严禁加载|勿在|Don't use|Do not use)")
            for sname in deploy.ACTIVE_SKILLS:
                sm_file = skills_tpl_root / sname / "SKILL.md"
                if not sm_file.is_file():
                    issues.append(f"缺少受管技能入口文件: template/skills/{sname}/SKILL.md")
                    continue
                sdesc = _extract_skill_frontmatter_description(sm_file.read_text(encoding="utf-8-sig", errors="replace"))
                if not sdesc:
                    issues.append(f"template/skills/{sname}/SKILL.md 缺少有效的 YAML description")
                    continue
                max_desc_len = 240 if sname == "cae-numerical" else 480
                if len(sdesc) > max_desc_len:
                    issues.append(f"template/skills/{sname}/SKILL.md description 超过 {max_desc_len} 字符上限: {len(sdesc)}")
                if not neg_boundary_re.search(sdesc):
                    issues.append(f"template/skills/{sname}/SKILL.md description 缺少显式负向排除句")

    commands_tpl_root = repo / "template" / "commands"
    if not commands_tpl_root.is_dir():
        issues.append("缺少命令模板目录 template/commands/")
    else:
        actual_cmd_files = {p.name for p in commands_tpl_root.iterdir() if not p.name.startswith(".")}
        expected_cmd_files = set(render.MANAGED_COMMAND_FILES)
        if actual_cmd_files != expected_cmd_files:
            extra_cmds = sorted(actual_cmd_files - expected_cmd_files)
            missing_cmds = sorted(expected_cmd_files - actual_cmd_files)
            issues.append(
                f"template/commands/ 文件集合须严格等于受管命令模板清单（多出: {extra_cmds}，缺少: {missing_cmds}）"
            )
        else:
            valid_cmd_agents = {"plan", "build", "readonly-auditor", "readonly-clean"}
            for cname in render.MANAGED_COMMAND_FILES:
                cpath = commands_tpl_root / cname
                try:
                    cmeta, _cbody = render.parse_command_template(cpath.read_text(encoding="utf-8-sig"), cname)
                    if cmeta.get("agent") not in valid_cmd_agents:
                        issues.append(f"template/commands/{cname} agent 取值非法: {cmeta.get('agent')!r}")
                except ValueError as exc:
                    issues.append(f"template/commands/{cname} 校验失败: {exc}")

    if not (repo / "template" / "rules" / "global_rules.tmpl").is_file():
        issues.append("缺少全局规则模板 template/rules/global_rules.tmpl")
    if (repo / "template" / "rules" / "AGENTS.md").exists():
        issues.append("禁止在 template/rules/ 下以 AGENTS.md 命名未渲染源模板，须统一使用 global_rules.tmpl")

    # 校验全仓所有 .md 文档零未渲染 HTML 条件块残留（防止预览五端混排）
    for md in sorted(repo.rglob("*.md")):
        if not md.is_file():
            continue
        if is_in_ignored_dir(md.relative_to(repo).parts, _IGNORE_DIRS):
            continue
        rel = md.relative_to(repo).as_posix()
        if rel in ("CHARTER.md", "CHANGELOG.md") or rel.startswith("tests/"):
            continue
        md_txt = md.read_text(encoding="utf-8-sig", errors="replace")
        if render._LEFTOVER_DIRECTIVE_RE.search(md_txt):
            issues.append(f"Markdown 文档禁止包含未渲染条件注释块: {rel}")

    # 验证 DSH 无头模式经 --patch 禁用四项技能插件支持 clean 预设，而前台 web 模式显式拒绝无技能组合
    try:
        peer_agent.build_command("dsh", "check", skills=False, headed=True)
        issues.append("peer_agent.build_command('dsh', skills=False, headed=True) 未拒绝前台无技能组合")
    except ValueError:
        pass

    try:
        dsh_clean_overlay = peer_agent.build_dsh_patch_overlay(
            model="deepseek-flash",
            effort="high",
            dsh_auth="account",
            skills=False,
        )
        disabled_ids = {
            item.get("id")
            for item in dsh_clean_overlay
            if isinstance(item, dict) and item.get("disabled") is True
        }
        if not {"skill", "skill-filesystem", "tool-skill", "upstream-skills"} <= disabled_ids:
            issues.append(f"DSH 无技能 overlay 未完整禁用四项技能插件: {sorted(x for x in disabled_ids if isinstance(x, str))}")
        dsh_clean_cmd = peer_agent.build_command(
            "dsh",
            "check",
            model="deepseek-flash",
            effort="high",
            readonly=True,
            skills=False,
            headed=False,
            dsh_auth="account",
            dsh_patch_path="/tmp/dsh-clean.json",
            binary="/bin/dsh",
        )
        if "--patch" not in dsh_clean_cmd:
            issues.append("peer_agent.build_command('dsh', skills=False, headed=False) 缺少 --patch 参数")
    except (TypeError, ValueError) as exc:
        issues.append(f"DSH 无头 clean 预设构造失败: {exc}")

    # 验证 DSH --patch 使用文件路径而非行内 JSON 字符串
    dsh_overlay = peer_agent.build_dsh_patch_overlay(model="deepseek-flash", effort="high", dsh_auth="account")
    if not isinstance(dsh_overlay, list) or not dsh_overlay:
        issues.append("peer_agent.build_dsh_patch_overlay 未生成非空覆盖层列表")
    dsh_cmd = peer_agent.build_command(
        "dsh",
        "check",
        model="deepseek-flash",
        effort="high",
        readonly=True,
        dsh_auth="account",
        dsh_patch_path="/tmp/dsh-overlay.json",
        binary="/bin/dsh",
    )
    if "--patch" not in dsh_cmd:
        issues.append("peer_agent.build_command('dsh', ...) 缺少 --patch 参数")
    else:
        patch_arg = dsh_cmd[dsh_cmd.index("--patch") + 1]
        if patch_arg.startswith(("[", "{")) or patch_arg != "/tmp/dsh-overlay.json":
            issues.append(f"DSH --patch 必须传入临时文件路径而非行内 JSON: {patch_arg!r}")

    # 验证选型卡在五端（含 DSH、Codex 与 OpenCode）卡片内均保留可用 clean 选项
    sample_html = select_card._render_html({
        "timestamp": "2026-01-01T00:00:00Z",
        "clients": {
            c: {"installed": True, "auth_ready": True, "cli_version": "1.0", "auth_hint": "ok", "models": []}
            for c in ("agy", "codex", "claude", "dsh", "opencode")
        },
    })
    for req_card in ("dsh", "codex", "opencode"):
        m_card = re.search(rf'<section\b[^>]*data-client="{req_card}"[^>]*>([\s\S]*?)</section>', sample_html)
        if not m_card or 'value="clean"' not in m_card.group(1) or 'value="clean" disabled' in m_card.group(1):
            issues.append(f"select_card.py 未在 data-client=\"{req_card}\" 卡片内启用 clean 选项")

    # 验证未关闭标准输入管道时 peer_agent.py --dry-run 不阻塞挂起
    proc: subprocess.Popen[bytes] | None = None
    try:
        proc = subprocess.Popen(
            [
                sys.executable, "-B", "-X", "utf8",
                str(repo / "runtime" / "l2_interop" / "peer_agent.py"),
                "--target", "codex",
                "--cwd", str(repo),
                "--preset", "review",
                "--dry-run",
            ],
            cwd=repo,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        rc = proc.wait(timeout=8)
        out_bytes = proc.stdout.read() if proc.stdout else b""
        err_bytes = proc.stderr.read() if proc.stderr else b""
        if rc != 0:
            issues.append(f"open-pipe peer_agent --dry-run 退出码异常: rc={rc}, err={err_bytes.decode('utf-8', errors='replace')[:160]}")
        else:
            parsed = json.loads(out_bytes.decode("utf-8", errors="replace"))
            if not isinstance(parsed, dict) or not parsed.get("dry_run"):
                issues.append("open-pipe peer_agent --dry-run 未返回 dry_run=true")
    except subprocess.TimeoutExpired:
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        issues.append("open-pipe peer_agent --dry-run 在未关闭标准输入管道时阻塞超时")
    except Exception as exc:
        issues.append(f"open-pipe peer_agent --dry-run 校验异常: {exc}")
    finally:
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    issues.extend(_check_rendered_client_platform_matrix(repo))
    return {"ok": not issues, "issues": issues}


def _check_meta_evolve_hard_structures(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    targets = deploy.ClientTargets.resolve()
    scan = evolve.full_scan(
        repo,
        targets,
        python_exe=sys.executable,
        offline=True,
        local_only=True,
        probe_cli_help=False,
    )
    required_types: dict[str, type] = {
        "summary": dict,
        "environments": list,
        "releases": dict,
        "version_comparisons": dict,
        "cc_switch_audit": dict,
        "agent_config_audit": dict,
        "adaptation_audit": dict,
        "llm_recommendations": dict,
        "upgrade_audit": dict,
    }
    for k, expected_type in required_types.items():
        val = scan.get(k)
        if not isinstance(val, expected_type) or (expected_type is list and not val):
            issues.append(f"evolve.full_scan 缺少必需板块或类型错误: {k}")
    releases = scan.get("releases") if isinstance(scan.get("releases"), dict) else {}
    for rel_key in ("antigravity.cli:windows", "codex.cli", "claude.cli", "dsh.cli", "opencode.cli", "cc_switch"):
        if rel_key not in releases:
            issues.append(f"evolve.full_scan releases 缺少关键源: {rel_key}")
    cc_audit = scan.get("cc_switch_audit") if isinstance(scan.get("cc_switch_audit"), dict) else {}
    if not isinstance(cc_audit.get("warnings"), list):
        issues.append("cc_switch_audit 缺少 warnings 冲突诊断列表")
    adapt = scan.get("adaptation_audit") if isinstance(scan.get("adaptation_audit"), dict) else {}
    if not isinstance(adapt.get("breaking_flag_changes"), list):
        issues.append("adaptation_audit 缺少 breaking_flag_changes 兼容性检查列表")
    if not isinstance(adapt.get("new_capability_signals"), list):
        issues.append("adaptation_audit 缺少 new_capability_signals 新特性信号列表")
    llm_rec = scan.get("llm_recommendations") if isinstance(scan.get("llm_recommendations"), dict) else {}
    if not isinstance(llm_rec.get("recommended_profile_updates"), list):
        issues.append("llm_recommendations 缺少 recommended_profile_updates 建议列表")
    if llm_rec.get("requires_user_approval") is not True:
        issues.append("llm_recommendations 必须声明 requires_user_approval=True")
    adapt_clients = adapt.get("clients") if isinstance(adapt.get("clients"), dict) else {}
    req_five = ("antigravity", "codex", "claude", "dsh", "opencode")
    for req_client in req_five:
        cinfo = adapt_clients.get(req_client)
        if not isinstance(cinfo, dict):
            issues.append(f"adaptation_audit.clients 缺少或非字典: {req_client}")
            continue
        miss = cinfo.get("missing_guide_highlights")
        if not isinstance(miss, list):
            issues.append(f"adaptation_audit.clients[{req_client}] 缺少 missing_guide_highlights 列表")
        elif miss:
            issues.append(f"docs/workflow-guide.md 缺少 {req_client} 已登记命令: {miss}")
    for cname, cinfo in adapt_clients.items():
        if cname in req_five:
            continue
        if isinstance(cinfo, dict) and cinfo.get("missing_guide_highlights"):
            issues.append(f"docs/workflow-guide.md 缺少 {cname} 已登记命令: {cinfo['missing_guide_highlights']}")
    return {"ok": not issues, "issues": issues}


def _strip_lean_comments_lex(src: str) -> str:
    """单遍词法剥离 Lean 行注释与可嵌套块注释，保留换行并跳过字符串字面量。"""
    out: list[str] = []
    i = 0
    n = len(src)
    block_depth = 0
    in_string = False
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if block_depth > 0:
            if ch == "/" and nxt == "-":
                block_depth += 1
                out.append("  ")
                i += 2
            elif ch == "-" and nxt == "/":
                block_depth -= 1
                out.append("  ")
                i += 2
            else:
                out.append("\n" if ch == "\n" else " ")
                i += 1
            continue
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "-":
            block_depth = 1
            out.append("  ")
            i += 2
            continue
        if ch == "-" and nxt == "-":
            while i < n and src[i] != "\n":
                out.append(" ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _check_logic_root_carrier_purity(repo: Path) -> list[str]:
    """核查纯逻辑根扇区（logic_identifiability）单扇区纯正性与零具体算术或布尔载体污染，且词表彻底不含旧层号或 rank 字段。"""
    issues: list[str] = []
    concepts_file = repo / "template" / "skills" / "cae-axioms" / "lexicon" / "concepts.jsonl"
    gen_lean = repo / "template" / "skills" / "cae-axioms" / "lean" / "GeneratedLexicon.lean"
    core_lean = repo / "template" / "skills" / "cae-axioms" / "lean" / "CoreSignatures.lean"
    if not concepts_file.is_file():
        return ["缺少词表文件 template/skills/cae-axioms/lexicon/concepts.jsonl"]

    root_cids: dict[str, str] = {}
    root_core_decls: set[str] = set()
    for idx, line in enumerate(concepts_file.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            issues.append(f"concepts.jsonl 第 {idx} 行非合法 JSON: {exc}")
            continue
        if not isinstance(row, dict):
            issues.append(f"concepts.jsonl 第 {idx} 行必须为 JSON 对象，实际为 {type(row).__name__}")
            continue
        if "layer" in row or "rank" in row:
            issues.append(f"concepts.jsonl 第 {idx} 行残留已废除的仓库层号或 rank 字段: {row.get('cid')}")
        facets = row.get("facets")
        if not isinstance(facets, list) or not facets or facets[0] != "logic_identifiability":
            continue
        cid = str(row.get("cid") or "")
        name = str(row.get("name_zh") or cid)
        if facets != ["logic_identifiability"]:
            issues.append(f"纯逻辑根扇区（logic_identifiability）作为主扇区时严禁混标其他扇区 [{cid} {name}]: facets={facets!r}")
        binding = str(row.get("lean_binding") or "").strip()
        root_cids[cid] = name
        if not binding:
            issues.append(f"纯逻辑根概念缺少显式多态 lean_binding [{cid} {name}]")
        elif re.search(r"(?:^|_)(?:int|nat|bool)(?:_|$)", binding, re.I):
            issues.append(f"纯逻辑根概念存在算术载体绑定污染 [{cid} {name}]: lean_binding={binding!r}")
        lean_sig = row.get("lean_sig")
        if isinstance(lean_sig, dict):
            for cref in lean_sig.get("core_refs") or []:
                cstr = str(cref).strip()
                if cstr.startswith("CaeAxioms.Core."):
                    root_core_decls.add(cstr.removeprefix("CaeAxioms.Core."))
            for m_ref in re.finditer(r"\bCaeAxioms\.Core\.([A-Za-z0-9_']+)\b", json.dumps(lean_sig, ensure_ascii=False)):
                root_core_decls.add(m_ref.group(1))

    if not root_cids:
        issues.append("concepts.jsonl 中未检出任何纯逻辑根扇区（logic_identifiability）概念")
    if not gen_lean.is_file():
        issues.append("缺少单源导出文件 template/skills/cae-axioms/lean/GeneratedLexicon.lean")
    else:
        clean_gen = _strip_lean_comments_lex(gen_lean.read_text(encoding="utf-8-sig"))
        for cid, name in root_cids.items():
            if not cid:
                continue
            decl_re = re.compile(
                rf"(?ms)^[ \t]*(?:abbrev|def|theorem)\s+(?:Concept|thm)_{re.escape(cid)}\b.*?"
                rf"(?=\n[ \t]*(?:end\s+|abbrev\s+|def\s+|theorem\s+|structure\s+|inductive\s+|namespace\s+|private\s+)|\Z)"
            )
            matches = list(decl_re.finditer(clean_gen))
            if not matches:
                issues.append(f"GeneratedLexicon.lean 缺少纯逻辑根概念导出声明 [{cid} {name}]")
                continue
            for match in matches:
                if re.search(r"\b(?:Int|Nat|Bool)\b", match.group(0)):
                    issues.append(f"GeneratedLexicon.lean 中纯逻辑根概念含具体算术或布尔载体 [{cid} {name}]")

    if core_lean.is_file():
        raw_core = core_lean.read_text(encoding="utf-8-sig")
        clean_core = _strip_lean_comments_lex(raw_core)
        m_sec = re.search(
            r"--\s*纯逻辑根扇区：[\s\S]*?(?=\n--\s*={10,}\n--\s*(?!纯逻辑根扇区)|\Z)",
            raw_core,
        )
        if m_sec:
            clean_sec = _strip_lean_comments_lex(m_sec.group(0))
            for m_decl in re.finditer(
                r"(?ms)^[ \t]*(?:private\s+)?(?:abbrev|def|theorem|structure|inductive)\s+([A-Za-z0-9_']+)\b.*?"
                r"(?=\n[ \t]*(?:end\s+|(?:private\s+)?(?:abbrev|def|theorem|structure|inductive)\s+|namespace\s+)|\Z)",
                clean_sec,
            ):
                dname = m_decl.group(1)
                if re.search(r"\b(?:Int|Nat|Bool)\b", m_decl.group(0)):
                    issues.append(f"CoreSignatures.lean 纯逻辑根扇区声明含具体算术或布尔载体 [CaeAxioms.Core.{dname}]")
        for dname in sorted(root_core_decls):
            d_re = re.compile(
                rf"(?ms)^[ \t]*(?:private\s+)?(?:abbrev|def|theorem|structure|inductive)\s+{re.escape(dname)}\b.*?"
                rf"(?=\n[ \t]*(?:end\s+|(?:private\s+)?(?:abbrev|def|theorem|structure|inductive)\s+|namespace\s+)|\Z)"
            )
            for m_d in d_re.finditer(clean_core):
                if re.search(r"\b(?:Int|Nat|Bool)\b", m_d.group(0)):
                    msg = f"CoreSignatures.lean 纯逻辑根扇区声明含具体算术或布尔载体 [CaeAxioms.Core.{dname}]"
                    if msg not in issues:
                        issues.append(msg)
    return issues


def _run_checked_subprocess(cmd: list[str], cwd: Path, timeout: int) -> tuple[subprocess.CompletedProcess[str] | None, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc, ""
    except subprocess.TimeoutExpired:
        return None, f"子进程执行超时 ({timeout}s)"
    except OSError as exc:
        return None, f"子进程启动失败: {exc}"


def _count_jsonl_rows(path: Path) -> tuple[int, list[dict[str, Any]], list[str]]:
    rows: list[dict[str, Any]] = []
    errs: list[str] = []
    if not path.is_file():
        return 0, rows, [f"缺少案例库文件: {path.name}"]
    for idx, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError as exc:
            errs.append(f"{path.name} 第 {idx} 行非合法 JSON: {exc}")
            continue
        if not isinstance(obj, dict):
            errs.append(f"{path.name} 第 {idx} 行必须为 JSON 对象，实际为 {type(obj).__name__}")
            continue
        rows.append(obj)
    return len(rows), rows, errs


def _check_axioms_and_lean_single_source(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    cli = repo / "runtime" / "axioms" / "cae_axioms.py"
    hist_cli = repo / "runtime" / "history" / "cae_history.py"

    for script_path, subcmd, sub_flags, label in (
        (cli, "audit-anchors", ("--file", "--repo-root"), "cae_axioms.py"),
        (cli, "verify-references", ("--references-dir", "--lexicon-dir", "--lean-dir"), "cae_axioms.py"),
        (cli, "export-cases", ("--packs-dir", "--output", "--check"), "cae_axioms.py"),
        (cli, "verify-column", ("--column-dir", "--denylist"), "cae_axioms.py"),
        (cli, "check-ir", ("--ir", "--project-root", "--run-lean", "--self-test"), "cae_axioms.py"),
        (cli, "export-packet", ("--ir", "--project-root", "--output-dir"), "cae_axioms.py"),
        (cli, "export-panorama", ("--output", "--check"), "cae_axioms.py"),
        (hist_cli, "since", ("--after", "--until", "--cwd", "--with-user-turns"), "cae_history.py"),
    ):
        hproc, herr = _run_checked_subprocess([sys.executable, "-B", "-X", "utf8", str(script_path), "--help"], repo, 15)
        if hproc is None:
            issues.append(f"{label} --help 异常: {herr}")
        elif hproc.returncode != 0 or not _has_cli_token(hproc.stdout, subcmd):
            issues.append(f"{label} --help 缺少必需子命令 {subcmd}")

        sproc, serr = _run_checked_subprocess(
            [sys.executable, "-B", "-X", "utf8", str(script_path), subcmd, "--help"], repo, 15
        )
        if sproc is None:
            issues.append(f"{label} {subcmd} --help 异常: {serr}")
        elif sproc.returncode != 0:
            issues.append(f"{label} {subcmd} --help 执行失败 (rc={sproc.returncode})")
        else:
            for fl in sub_flags:
                if not _has_cli_token(sproc.stdout, fl):
                    issues.append(f"{label} {subcmd} --help 缺少必需参数 {fl}")

    issues.extend(_check_logic_root_carrier_purity(repo))

    cases_file = repo / "template" / "skills" / "cae-axioms" / "cases" / "cases.jsonl"
    local_cases_file = repo / "template" / "skills" / "cae-axioms" / "cases" / "cases.local.jsonl"
    baseline_case_count, baseline_rows, base_errs = _count_jsonl_rows(cases_file)
    issues.extend(base_errs)
    if baseline_case_count < 24:
        issues.append(f"公共基线案例库 cases.jsonl 条目不足 24 条: {baseline_case_count}")
    all_case_rows = list(baseline_rows)
    if local_cases_file.is_file():
        _, local_rows, local_errs = _count_jsonl_rows(local_cases_file)
        issues.extend(local_errs)
        all_case_rows.extend(local_rows)

    for args in (
        ["verify"],
        ["verify-cases"],
        ["verify-references"],
        ["export-lean", "--check"],
        ["export-cases", "--check"],
        ["verify-column"],
        ["check-ir", "--self-test"],
        ["export-panorama", "--check"],
    ):
        proc, perr = _run_checked_subprocess([sys.executable, "-B", "-X", "utf8", str(cli), *args], repo, 30)
        if proc is None:
            issues.append(f"cae_axioms.py {' '.join(args)} 异常: {perr}")
        elif proc.returncode != 0:
            issues.append(f"cae_axioms.py {' '.join(args)} 失败 (rc={proc.returncode}): {(proc.stdout + proc.stderr).strip()[:200]}")
        elif args == ["verify-references"]:
            try:
                ref_res = json.loads(proc.stdout)
                if (
                    not isinstance(ref_res, dict)
                    or ref_res.get("ok") is not True
                    or type(ref_res.get("file_count")) is not int
                    or ref_res["file_count"] < 4
                    or type(ref_res.get("checked_symbols")) is not int
                    or ref_res["checked_symbols"] < 1
                    or ref_res.get("errors")
                ):
                    issues.append(f"cae_axioms.py verify-references 结果异常: {str(ref_res)[:200]}")
            except ValueError as exc:
                issues.append(f"cae_axioms.py verify-references 输出非合法 JSON: {exc}")
        elif args == ["verify-column"]:
            try:
                column = json.loads(proc.stdout)
                if (not isinstance(column, dict) or column.get("ok") is not True
                        or column.get("case_row_count") != baseline_case_count or column.get("errors")):
                    issues.append("专题案例表未完整覆盖公共案例库")
            except ValueError as exc:
                issues.append(f"verify-column 输出非合法 JSON: {exc}")
        elif args == ["check-ir", "--self-test"]:
            try:
                ir_self = json.loads(proc.stdout)
                if (not isinstance(ir_self, dict) or ir_self.get("ok") is not True
                        or type(ir_self.get("cases_passed")) is not int or ir_self["cases_passed"] < 7
                        or ir_self["cases_passed"] != ir_self.get("cases_total")):
                    issues.append(f"cae_axioms.py check-ir --self-test 结果异常: {str(ir_self)[:200]}")
            except ValueError as exc:
                issues.append(f"cae_axioms.py check-ir --self-test 输出非合法 JSON: {exc}")
        elif args == ["verify"]:
            try:
                vdata = json.loads(proc.stdout)
                case_cnt = vdata.get("case_count") if isinstance(vdata, dict) else None
                if (
                    not isinstance(vdata, dict)
                    or vdata.get("ok") is not True
                    or type(case_cnt) is not int
                    or case_cnt < 24
                    or vdata.get("case_errors")
                ):
                    issues.append(f"cae_axioms.py verify 案例库核验异常: {str(vdata)[:200]}")
            except ValueError as exc:
                issues.append(f"cae_axioms.py verify 输出非合法 JSON: {exc}")

    pano_file = repo / "docs" / "assets" / "axiom-machine-panorama.html"
    if not pano_file.is_file():
        issues.append("缺少单源离线全貌视图: docs/assets/axiom-machine-panorama.html")
    else:
        pano_txt = pano_file.read_text(encoding="utf-8-sig")
        if re.search(r"<(?:script|link|img|iframe)\b[^>]*\b(?:src|href)\s*=\s*['\"]https?://", pano_txt, re.I):
            issues.append("docs/assets/axiom-machine-panorama.html 含外部网络资源链接，违反零外链离线规范")

    cli_txt = cli.read_text(encoding="utf-8-sig")
    if "4.36.0" not in cli_txt:
        issues.append("runtime/axioms/cae_axioms.py 缺少 Lean 4.36.0 强制版本检查")

    ka = repo / "template" / "skills" / "cae-axioms" / "lean" / "KernelAudit.lean"
    if not ka.is_file():
        issues.append("缺少 KernelAudit.lean")
    else:
        ka_txt = ka.read_text(encoding="utf-8-sig")
        for token in (
            "Kernel.Environment.replay",
            "Lean.collectAxioms",
            "implicit_binder_decls",
            "hasNonDefaultBinderInForallSpine",
            "dead_struct_fields",
            "unused_premise_decls",
            "decl_used_constants",
            "theorem_names",
        ):
            if token not in ka_txt:
                issues.append(f"KernelAudit.lean 缺少关键审计项: {token}")

    # 规范 4 强制要求真实 Lean 4.36.0 内核重放；宿主缺少 Lean 或报告异常时均明确失败
    exe_name = "lean.exe" if os.name == "nt" else "lean"
    has_host_lean = (
        (Path.home() / ".elan" / "toolchains" / "leanprover--lean4---v4.36.0" / "bin" / exe_name).is_file()
        or bool(shutil.which("lean"))
        or (Path.home() / ".elan" / "bin" / exe_name).is_file()
    )
    lean_verified = False
    if not has_host_lean:
        issues.append("宿主未安装固定版本 Lean 4.36.0，无法完成规范 4 要求的真实内核重放")
    else:
        lproc, lerr = _run_checked_subprocess(
            [sys.executable, "-B", "-X", "utf8", str(cli), "audit-lean", "--run-lean"], repo, 150
        )
        if lproc is None:
            issues.append(f"cae_axioms.py audit-lean --run-lean 异常: {lerr}")
        elif lproc.returncode != 0:
            issues.append(f"cae_axioms.py audit-lean --run-lean 失败 (rc={lproc.returncode}): {(lproc.stdout + lproc.stderr).strip()[:240]}")
        else:
            try:
                lres = json.loads(lproc.stdout)
            except ValueError as exc:
                issues.append(f"audit-lean --run-lean 输出非合法 JSON: {exc}")
            else:
                if not isinstance(lres, dict):
                    issues.append(f"audit-lean --run-lean 输出非 JSON 对象: {type(lres).__name__}")
                else:
                    ver_val = lres.get("lean_version")
                    ver_str = ver_val if isinstance(ver_val, str) else ""
                    kr = lres.get("kernel_report")
                    dep_align = lres.get("dependency_alignment")
                    if (
                        lres.get("ok") is not True
                        or lres.get("lean_executed") is not True
                        or not _is_exact_lean_436_version(ver_str)
                        or not isinstance(kr, dict)
                        or kr.get("ok") is not True
                        or not isinstance(dep_align, dict)
                        or dep_align.get("ok") is not True
                    ):
                        issues.append(f"Lean 4.36.0 内核重放或依赖一致核对未达标: {ver_str or lres.get('error')}")
                    else:
                        raw_mods = kr.get("modules")
                        replay_issues: list[str] = []
                        seen_mods: dict[str, dict[str, Any]] = {}
                        if not isinstance(raw_mods, list) or len(raw_mods) != 3:
                            replay_issues.append(
                                f"Lean 内核重放 modules 必须恰含 3 项: actual={len(raw_mods) if isinstance(raw_mods, list) else type(raw_mods).__name__}"
                            )
                        else:
                            for m in raw_mods:
                                if not isinstance(m, dict) or not isinstance(m.get("module"), str):
                                    replay_issues.append("Lean 内核重放 modules 含非法条目")
                                    continue
                                mkey = m["module"]
                                if mkey in seen_mods:
                                    replay_issues.append(f"Lean 内核重放报告存在重复模块记录: {mkey}")
                                    continue
                                seen_mods[mkey] = m

                        replayed_core_thms: set[str] = set()
                        replayed_witness_thms: set[str] = set()
                        replayed_all_thms: set[str] = set()
                        for mname in ("CoreSignatures", "GeneratedLexicon", "CaseWitnesses"):
                            mobj = seen_mods.get(mname)
                            if not isinstance(mobj, dict):
                                replay_issues.append(f"Lean 内核重放报告缺少必需模块: {mname}")
                                continue
                            for flag_key in ("ok", "replay_ok", "imports_match", "imports_allowed"):
                                if mobj.get(flag_key) is not True:
                                    replay_issues.append(f"Lean 模块 {mname} 标志 {flag_key} 未显式为 true")
                            for empty_list_key in (
                                "header_errors",
                                "axiom_decls",
                                "opaque_decls",
                                "unsafe_decls",
                                "implemented_by_decls",
                                "extern_decls",
                                "csimp_decls",
                                "init_decls",
                                "implicit_binder_decls",
                                "vacuous_decls",
                                "dead_struct_fields",
                                "unused_premise_decls",
                                "unreferenced_prop_fields",
                            ):
                                if mobj.get(empty_list_key) != []:
                                    replay_issues.append(f"Lean 模块 {mname} {empty_list_key} 非空列表: {mobj.get(empty_list_key)}")
                            all_ax = mobj.get("all_axioms")
                            if not isinstance(all_ax, list) or not all(isinstance(a, str) and a in _ALLOWED_LEAN_AXIOMS for a in all_ax):
                                replay_issues.append(f"Lean 模块 {mname} 含非允许公理依赖: {all_ax}")
                            raw_thms = mobj.get("theorem_names")
                            if not isinstance(raw_thms, list) or not all(isinstance(t, str) for t in raw_thms):
                                replay_issues.append(f"Lean 模块 {mname} theorem_names 非字符串列表")
                                continue
                            mthms = set(raw_thms)
                            raw_inds = mobj.get("inductives")
                            raw_ne = mobj.get("nonempty_targets")
                            if not isinstance(raw_inds, list) or not all(isinstance(x, str) and x for x in raw_inds):
                                replay_issues.append(f"Lean 模块 {mname} inductives 非字符串列表")
                            elif not isinstance(raw_ne, list) or not all(isinstance(x, str) for x in raw_ne):
                                replay_issues.append(f"Lean 模块 {mname} nonempty_targets 非字符串列表")
                            else:
                                covered_targets: set[str] = set()
                                for entry in raw_ne:
                                    tgt, sep, witness = entry.partition(":")
                                    if sep != ":" or not tgt or not witness or witness not in mthms:
                                        replay_issues.append(
                                            f"Lean 模块 {mname} nonempty_targets 见证缺失或未重放: {entry!r}"
                                        )
                                    else:
                                        covered_targets.add(tgt)
                                missing_ne = [ind for ind in raw_inds if ind not in covered_targets]
                                if missing_ne:
                                    replay_issues.append(f"Lean 模块 {mname} 存在无 Nonempty 见证的归纳类型: {missing_ne}")
                            replayed_all_thms.update(mthms)
                            if mname == "CoreSignatures":
                                replayed_core_thms.update(mthms)
                            elif mname == "CaseWitnesses":
                                replayed_witness_thms.update(mthms)

                        for crow in all_case_rows:
                            for thm in crow.get("lean_theorems") or []:
                                tstr = str(thm)
                                if tstr.startswith("CaeAxioms.Core."):
                                    target_set = replayed_core_thms
                                elif tstr.startswith("CaeAxioms.Witnesses."):
                                    target_set = replayed_witness_thms
                                else:
                                    target_set = replayed_all_thms
                                if tstr not in target_set:
                                    replay_issues.append(f"案例 {crow.get('case_id')} 引用的定理未通过 Lean 4.36.0 内核重放: {thm}")

                        col_dir = repo / "docs" / "axiom-column"
                        if col_dir.is_dir():
                            for col_md in sorted(col_dir.glob("*.md")):
                                col_lines = col_md.read_text(encoding="utf-8-sig").replace("\r\n", "\n").split("\n")
                                in_thms = False
                                if col_lines and col_lines[0].strip() == "---":
                                    for cln in col_lines[1:]:
                                        cst = cln.strip()
                                        if cst == "---":
                                            break
                                        if cst.startswith("lean_theorems:"):
                                            rest = cst[len("lean_theorems:"):].strip()
                                            if rest.startswith("[") and rest.endswith("]"):
                                                for item in rest[1:-1].split(","):
                                                    tstr = item.strip().strip('"').strip("'")
                                                    if tstr:
                                                        if tstr.startswith("CaeAxioms.Core."):
                                                            tset = replayed_core_thms
                                                        elif tstr.startswith("CaeAxioms.Witnesses."):
                                                            tset = replayed_witness_thms
                                                        else:
                                                            tset = replayed_all_thms
                                                        if tstr not in tset:
                                                            replay_issues.append(f"专栏 {col_md.name} 引用的定理未通过 Lean 4.36.0 内核重放: {tstr}")
                                                in_thms = False
                                            else:
                                                in_thms = True
                                            continue
                                        if in_thms:
                                            if cst.startswith("- "):
                                                tstr = cst[2:].strip().strip('"').strip("'")
                                                if tstr:
                                                    if tstr.startswith("CaeAxioms.Core."):
                                                        tset = replayed_core_thms
                                                    elif tstr.startswith("CaeAxioms.Witnesses."):
                                                        tset = replayed_witness_thms
                                                    else:
                                                        tset = replayed_all_thms
                                                    if tstr not in tset:
                                                        replay_issues.append(f"专栏 {col_md.name} 引用的定理未通过 Lean 4.36.0 内核重放: {tstr}")
                                            elif cst and not cst.startswith("#"):
                                                in_thms = False

                        if replay_issues:
                            issues.extend(replay_issues)
                        else:
                            lean_verified = True

    return {
        "ok": (not issues) and lean_verified,
        "issues": issues,
        "lean_kernel_replayed": lean_verified,
        "baseline_case_count": baseline_case_count,
    }


def _check_terminology_and_retired_residue(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    skip_buzz_files = {
        "CHANGELOG.md",
        "CHARTER.md",
        "template/skills/cae-writing/references/prose-baseline.md",
        "runtime/l3_meta/charter_check.py",
        "tests/test_evolve_and_charter.py",
    }
    skip_retired_files = {
        "CHANGELOG.md",
        "CHARTER.md",
        "runtime/l3_meta/charter_check.py",
        "runtime/l3_meta/deploy.py",
        "runtime/l3_meta/render.py",
    }
    hist_changelog_re = re.compile(r"(?m)^##\s+\[6\.4\.0\]")
    for f in sorted(repo.rglob("*")):
        if not f.is_file():
            continue
        rel_parts = f.relative_to(repo).parts
        if is_in_ignored_dir(rel_parts, _IGNORE_DIRS):
            continue
        rel = f.relative_to(repo).as_posix()
        if f.suffix.lower() not in _TEXT_EXTS and f.name not in _EXTENSIONLESS_TEXT_FILES:
            continue
        txt = f.read_text(encoding="utf-8-sig", errors="replace")
        if rel not in skip_buzz_files and not rel.startswith("tests/"):
            for word in _BANNED_TERMS:
                if word in txt:
                    issues.append(f"语体违规 [{rel}]: 命中禁用词 '{word}'")
        elif rel == "CHANGELOG.md":
            m_hist = hist_changelog_re.search(txt)
            active_changelog = txt[: m_hist.start()] if m_hist else txt
            for word in _BANNED_TERMS:
                if word in active_changelog:
                    issues.append(f"语体违规 [{rel} 现役节]: 命中禁用词 '{word}'")
        elif rel == "CHARTER.md":
            for word in _STAGGERED_C0_BANNED:
                if word in txt:
                    issues.append(f"语体违规 [{rel}]: 命中已废止简称 '{word}'")
        elif rel == "template/skills/cae-writing/references/prose-baseline.md":
            kept_prose_lines: list[str] = []
            for ln in txt.splitlines():
                lstripped = ln.lstrip()
                if lstripped.startswith("|") and lstripped.count("|") >= 3:
                    tparts = lstripped.split("|")
                    kept_prose_lines.append("| " + " | ".join(tparts[2:]))
                else:
                    kept_prose_lines.append(ln)
            non_left_col_txt = "\n".join(kept_prose_lines)
            for word in _STAGGERED_C0_BANNED:
                if word in non_left_col_txt:
                    issues.append(f"语体违规 [{rel} 非左栏反例区]: 命中已废止简称 '{word}'")
        if rel not in skip_retired_files and not rel.startswith("tests/"):
            low_txt = txt.lower()
            for tok in _RETIRED_TOKENS:
                if tok.lower() in low_txt:
                    issues.append(f"退役残留 [{rel}]: 命中旧模块 '{tok}'")
            if f.name == "NOTICE" and "cae-harness" in low_txt:
                issues.append(f"退役残留 [{rel}]: 命中旧项目名 'cae-harness'")
    return {"ok": not issues, "issues": issues}


def _gfm_heading_slug(heading: str) -> str:
    s = re.sub(r"`([^`]*)`", r"\1", heading.strip())
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = s.lower()
    out: list[str] = []
    for ch in s:
        if ch.isalnum() or ch in ("-", "_") or ("\u4e00" <= ch <= "\u9fff"):
            out.append(ch)
        elif ch in (" ", "\t"):
            out.append("-")
    return "".join(out)


def _collect_md_anchors(md_file: Path) -> set[str]:
    txt = md_file.read_text(encoding="utf-8-sig", errors="replace")
    slugs: set[str] = set()
    in_fence = False
    for line in txt.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if m:
            base = _gfm_heading_slug(m.group(1))
            slug = base
            k = 1
            while slug in slugs:
                slug = f"{base}-{k}"
                k += 1
            slugs.add(slug)
        for am in re.finditer(r'<a\s+[^>]*?(?:id|name)="([^"]+)"', line):
            slugs.add(am.group(1).strip().lower())
    return slugs


_MD_INLINE_OR_CODE_RE = re.compile(
    r"""`[^`]*`|\[[^\]]+\]\((?:<([^>\n]+)>|([^)\s]+))(?:\s+(?:"[^"]*"|'[^']*'))?\)"""
)
_MD_REF_DEF_RE = re.compile(r"""^\s*\[[^\]]+\]:\s*(?:<([^>\n]+)>|([^\s>]+))""")


def _check_docs_links_and_svgs(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    root_agents = repo / "AGENTS.md"
    if root_agents.is_file():
        root_agents_bytes = len(root_agents.read_bytes())
        if root_agents_bytes > 3584:
            issues.append(f"根目录 AGENTS.md UTF-8 字节数超限: {root_agents_bytes} > 3584")
    anchor_cache: dict[Path, set[str]] = {}
    repo_resolved = repo.resolve()
    docs_ignore = _IGNORE_DIRS - {".timestamps"}
    for md in sorted(repo.rglob("*.md")):
        if not md.is_file():
            continue
        if is_in_ignored_dir(md.relative_to(repo).parts, docs_ignore):
            continue
        rel = md.relative_to(repo).as_posix()
        txt = md.read_text(encoding="utf-8-sig", errors="replace")
        in_fence = False
        for line in txt.splitlines():
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            raw_targets: list[str] = []
            ref_m = _MD_REF_DEF_RE.match(line)
            if ref_m:
                ref_target = ref_m.group(1) or ref_m.group(2)
                if ref_target:
                    raw_targets.append(ref_target)
            else:
                for m in _MD_INLINE_OR_CODE_RE.finditer(line):
                    inline_target = m.group(1) or m.group(2)
                    if inline_target:
                        raw_targets.append(inline_target)
            for raw in raw_targets:
                if raw.startswith(("http://", "https://", "mailto:", "file://", "conversation://")):
                    continue
                if "#" in raw:
                    path_part, frag = raw.split("#", 1)
                else:
                    path_part, frag = raw, ""
                decoded_path = unquote(path_part)
                target = (md.parent / decoded_path).resolve() if decoded_path else md.resolve()
                if not target.exists():
                    issues.append(f"断裂链接 [{rel}] -> {raw}")
                    continue
                if target.is_relative_to(repo_resolved) and is_in_ignored_dir(
                    target.relative_to(repo_resolved).parts,
                    docs_ignore,
                    is_dir=target.is_dir(),
                ):
                    issues.append(f"链接指向受忽略的临时或运行态目录 [{rel}] -> {raw}")
                    continue
                if frag and target.suffix.lower() == ".md":
                    anchors = anchor_cache.get(target)
                    if anchors is None:
                        anchors = _collect_md_anchors(target)
                        anchor_cache[target] = anchors
                    norm_frag = unquote(frag).strip().lower()
                    if norm_frag and norm_frag not in anchors:
                        issues.append(f"断裂章节锚点 [{rel}] -> {raw}")

    assets_dir = repo / "docs" / "assets"
    expected_panoramas = (
        "axiom-machine-panorama.html",
        "axiom-machine-panorama.svg",
        "runtime-architecture-panorama.html",
        "runtime-architecture-panorama.svg",
    )
    found_panoramas: list[str] = []
    for pname in expected_panoramas:
        pfile = assets_dir / pname
        if not pfile.is_file():
            issues.append(f"缺少双域单源全貌资产: docs/assets/{pname}")
        else:
            found_panoramas.append(pname)
            if pname.endswith(".html"):
                ptxt = pfile.read_text(encoding="utf-8-sig")
                if re.search(r"<(?:script|link|img|iframe)\b[^>]*\b(?:src|href)\s*=\s*['\"]https?://", ptxt, re.I):
                    issues.append(f"docs/assets/{pname} 含外部网络资源链接，违反零外链离线规范")
                peer_html = (
                    "runtime-architecture-panorama.html"
                    if pname == "axiom-machine-panorama.html"
                    else "axiom-machine-panorama.html"
                )
                if peer_html not in ptxt:
                    issues.append(f"docs/assets/{pname} 缺少指向对侧全貌页的相对链接: {peer_html}")

    if assets_dir.is_dir() and (repo / "CHARTER.md").is_file():
        extras = sorted(
            f.name for f in assets_dir.iterdir()
            if f.is_file() and f.name not in expected_panoramas
        )
        if extras:
            issues.append(f"docs/assets/ 存在未登记或已退役的手绘资产: {extras}")

    svgs = [
        p for p in sorted(repo.rglob("*.svg"))
        if p.is_file() and not is_in_ignored_dir(p.relative_to(repo).parts, docs_ignore)
    ]
    for svg in svgs:
        rel = svg.relative_to(repo).as_posix()
        raw = svg.read_text(encoding="utf-8-sig")
        root_elem = None
        try:
            root_elem = ET.fromstring(raw)
        except ET.ParseError as exc:
            issues.append(f"SVG XML 解析失败 [{rel}]: {exc}")
        decoded_text = ""
        if root_elem is not None:
            if root_elem.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
                issues.append(f"SVG 根元素非法 [{rel}]: {root_elem.tag}")
            vb = (root_elem.attrib.get("viewBox") or "").split()
            try:
                vb_nums = [float(x) for x in vb]
                if len(vb_nums) != 4 or not all(math.isfinite(x) for x in vb_nums) or vb_nums[2] <= 0 or vb_nums[3] <= 0:
                    issues.append(f"SVG 缺少有效 viewBox [{rel}]")
            except ValueError:
                issues.append(f"SVG viewBox 含非数值项 [{rel}]")
            decoded_parts: list[str] = []
            lead_space_flagged = False
            for elem in root_elem.iter():
                if elem.text:
                    decoded_parts.append(elem.text)
                if elem.tail:
                    decoded_parts.append(elem.tail)
                if not lead_space_flagged and elem.tag in ("text", "{http://www.w3.org/2000/svg}text"):
                    if elem.text and re.match(r"^[ \t]+\S", elem.text):
                        issues.append(f"SVG <text> 含前导空格缩进 [{rel}]")
                        lead_space_flagged = True
            decoded_text = "\n".join(decoded_parts)
        if re.search(r"<text\b[^>]*>[ \t]+\S", raw):
            if not any(f"SVG <text> 含前导空格缩进 [{rel}]" == it for it in issues):
                issues.append(f"SVG <text> 含前导空格缩进 [{rel}]")
        low = raw.lower()
        decoded_low = decoded_text.lower()
        for tok in _SVG_RETIRED_TOKENS:
            if tok == "2M":
                if _SVG_2M_RE.search(raw) or _SVG_2M_RE.search(decoded_text):
                    issues.append(f"SVG 残留退役词 [{rel}]: {tok}")
            elif tok.lower() in low or tok.lower() in decoded_low:
                issues.append(f"SVG 残留退役词 [{rel}]: {tok}")
    return {"ok": not issues, "issues": issues, "svg_count": len(svgs), "panorama_count": len(found_panoramas)}


def _check_version_and_asset_manifest(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    if not (repo / "CHARTER.md").is_file():
        issues.append("缺少根目录总纲 CHARTER.md")

    repo_resolved = repo.resolve()
    active_ignore = _IGNORE_DIRS - {".timestamps"}
    if (repo_resolved / ".git").exists():
        git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        git_env["GIT_CEILING_DIRECTORIES"] = str(repo_resolved.parent)
        try:
            raw_tracked = subprocess.check_output(
                ["git", "--no-optional-locks", "ls-files", "--cached", "-z"],
                cwd=repo_resolved,
                stderr=subprocess.PIPE,
                timeout=10,
                env=git_env,
            )
            tracked: set[str] = set()
            for entry in raw_tracked.split(b"\0"):
                if not entry:
                    continue
                rel_str = entry.decode("utf-8", errors="backslashreplace")
                rel_parts = tuple(part for part in rel_str.split("/") if part)
                if is_in_ignored_dir(rel_parts, active_ignore, is_dir=(repo_resolved / rel_str).is_dir()):
                    tracked.add(rel_str)
            if tracked:
                issues.append(f"临时或私有证据目录文件已纳入版本控制: {sorted(tracked)}")
        except subprocess.CalledProcessError as exc:
            err_detail = (exc.stderr or b"").decode("utf-8", errors="backslashreplace").strip()
            suffix = f" ({err_detail})" if err_detail else ""
            issues.append(f"无法核查临时或私有证据目录的 Git 跟踪状态: {exc}{suffix}")
        except (OSError, subprocess.SubprocessError) as exc:
            issues.append(f"无法核查临时或私有证据目录的 Git 跟踪状态: {exc}")

    plugin_obj = json.loads((repo / "template/user-guard/plugin.json").read_text(encoding="utf-8-sig"))
    plugin_ver = plugin_obj["version"]
    p_desc = plugin_obj.get("description")
    if isinstance(p_desc, str) and len(p_desc) > 160:
        issues.append(f"template/user-guard/plugin.json description 超过 160 字符上限: {len(p_desc)}")
    p_prompts = plugin_obj.get("suggestedPrompts")
    if isinstance(p_prompts, list) and len(p_prompts) > 3:
        issues.append(f"template/user-guard/plugin.json suggestedPrompts 超过 3 条上限: {len(p_prompts)}")
    changelog = (repo / "CHANGELOG.md").read_text(encoding="utf-8-sig")
    citation = (repo / "CITATION.cff").read_text(encoding="utf-8-sig")
    first_ver_m = re.search(r"(?m)^##\s+\[([^\]]+)\]", changelog)
    if not first_ver_m or first_ver_m.group(1) != plugin_ver:
        found_ver = first_ver_m.group(1) if first_ver_m else "无"
        issues.append(f"CHANGELOG.md 最新版本节 ({found_ver}) 与 plugin.json ({plugin_ver}) 不一致")
    if not re.search(rf'(?m)^version:\s*"{re.escape(plugin_ver)}"\s*$', citation):
        issues.append(f"CITATION.cff 版本号与 plugin.json ({plugin_ver}) 不一致")

    al = json.loads((repo / "asset-licenses.json").read_text(encoding="utf-8-sig"))
    src_exts = {ext.lower() for ext in al.get("source_extensions") or []}
    unexpected_src_exts = sorted(src_exts - _ALLOWED_SOURCE_EXTS)
    if unexpected_src_exts:
        issues.append(f"asset-licenses.json source_extensions 含非源码扩展名: {unexpected_src_exts}")
    listed = set(al.get("project_files") or []) | set((al.get("excluded_from_project_license") or {}).keys())
    actual_non_src: set[str] = set()
    for p in repo.rglob("*"):
        if not p.is_file():
            continue
        if is_in_ignored_dir(p.relative_to(repo).parts, active_ignore):
            continue
        if p.suffix.lower() in src_exts:
            continue
        actual_non_src.add(p.relative_to(repo).as_posix())

    missing = sorted(actual_non_src - listed)
    stale = sorted(listed - actual_non_src)
    if missing:
        issues.append(f"asset-licenses.json 漏登非源码文件: {missing}")
    if stale:
        issues.append(f"asset-licenses.json 含已不存在的废项: {stale}")

    excluded_map = al.get("excluded_from_project_license") or {}
    if isinstance(excluded_map, dict):
        for rel_path, meta in sorted(excluded_map.items()):
            if not isinstance(meta, dict):
                continue
            expected_sha = str(meta.get("sha256") or "").strip().lower()
            if not expected_sha:
                continue
            target = repo / rel_path
            if target.is_file():
                actual_sha = hashlib.sha256(target.read_bytes()).hexdigest().lower()
                if actual_sha != expected_sha:
                    issues.append(
                        f"asset-licenses.json 摘要不一致 [{rel_path}]: 声明 {expected_sha[:12]} != 实测 {actual_sha[:12]}"
                    )

    stray_locals = [
        p.relative_to(repo).as_posix()
        for p in (repo / "template").rglob("fleet_profile.local.json")
    ]
    if stray_locals:
        issues.append(f"template/ 下禁止保留私有覆盖文件: {stray_locals}")
    return {"ok": not issues, "version": plugin_ver, "issues": issues}


def _check_privacy_and_redaction(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    skip_rel_paths = {
        "tests/test_repo_hygiene.py",
        "tests/test_history.py",
        "runtime/l3_meta/charter_check.py",
    }
    privacy_ignore = _IGNORE_DIRS - {".timestamps"}
    for f in sorted(repo.rglob("*")):
        if not f.is_file():
            continue
        if is_in_ignored_dir(f.relative_to(repo).parts, privacy_ignore):
            continue
        rel = f.relative_to(repo).as_posix()
        if rel in skip_rel_paths or (f.name == "fleet_profile.local.json" and not rel.startswith("template/")):
            continue
        if f.suffix:
            if f.suffix.lower() not in _PRIVACY_TEXT_EXTS:
                continue
            txt = f.read_text(encoding="utf-8-sig", errors="replace")
        else:
            raw = f.read_bytes()
            if b"\x00" in raw:
                continue
            txt = raw.decode("utf-8-sig", errors="replace")
        for label, pat in _PRIVACY_PATTERNS:
            if pat.search(txt):
                issues.append(f"脱敏违规 [{rel}]: {label}")
    return {"ok": not issues, "issues": issues}


def verify_charter(repo: Path) -> dict[str, Any]:
    """执行 CHARTER.md 规定的全部八项单向总控规范校验。"""
    checks = {
        "1_one_way_ast_layers": _check_one_way_ast_layers(repo),
        "2_cli_and_preset_contracts": _check_cli_and_preset_contracts(repo),
        "3_meta_evolve_hard_structures": _check_meta_evolve_hard_structures(repo),
        "4_axioms_and_lean_single_source": _check_axioms_and_lean_single_source(repo),
        "5_terminology_and_retired_residue": _check_terminology_and_retired_residue(repo),
        "6_docs_links_and_svg_diagrams": _check_docs_links_and_svgs(repo),
        "7_version_and_asset_manifest": _check_version_and_asset_manifest(repo),
        "8_privacy_and_redaction": _check_privacy_and_redaction(repo),
    }
    failed = [k for k, v in checks.items() if not v.get("ok")]
    return {
        "schema": "cae_charter_audit_v1",
        "ok": len(failed) == 0,
        "passed_count": len(checks) - len(failed),
        "total_count": len(checks),
        "failed_checks": failed,
        "checks": checks,
    }

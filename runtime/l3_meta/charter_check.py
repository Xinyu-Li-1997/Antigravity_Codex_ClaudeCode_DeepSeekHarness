# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""单向总控程序化核验器（位于 L3，确定性检验 CHARTER.md 规定的八项仓库基本规范，任何下层严禁反向导入）。"""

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
import tempfile
import tomllib
from typing import Any
import unicodedata
from urllib.parse import unquote
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True

from runtime.l0_core import core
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

ALLOWED_PLUGIN_JSON_KEYS: frozenset[str] = frozenset({
    "name",
    "displayName",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "logo",
    "suggestedPrompts",
    "disabled",
})

CLIENT_EXCLUSIVE_TOOL_BLEED_RULES: dict[str, tuple[str, ...]] = {
    "antigravity": (
        "exit_plan_mode",
        "request_user_input",
        "spawn_agent",
        "AskUserQuestion",
        "subagent_fork",
    ),
    "codex": (
        "invoke_subagent",
        "ask_question",
        "AskUserQuestion",
        "subagent_fork",
    ),
    "claude": (
        "invoke_subagent",
        "ask_question",
        "request_user_input",
        "spawn_agent",
        "subagent_fork",
    ),
    "dsh": (
        "invoke_subagent",
        "readonly-clean",
        "readonly-auditor",
        "readonly-collaborator",
        "readonly-reader",
        "request_user_input",
        "AskUserQuestion",
    ),
    "opencode": (
        "invoke_subagent",
        "request_user_input",
        "AskUserQuestion",
        "subagent_fork",
    ),
}

CLAUDE_ALLOWED_TOP_KEYS: frozenset[str] = frozenset({
    "name",
    "description",
    "tools",
    "disallowedTools",
    "model",
    "permissionMode",
    "maxTurns",
    "omitClaudeMd",
})
CLAUDE_ALLOWED_READONLY_TOOLS: frozenset[str] = frozenset({"Read", "Grep", "Glob"})
CLAUDE_REQUIRED_DISALLOWED_TOOLS: frozenset[str] = frozenset({
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
    "Bash",
    "Agent",
    "WebFetch",
    "WebSearch",
})
OPENCODE_ALLOWED_TOP_KEYS: frozenset[str] = frozenset({
    "name",
    "description",
    "mode",
    "hidden",
    "permission",
})

CLEAN_CARD_FORBIDDEN_CFD_TERMS: tuple[str, ...] = (
    "Roe",
    "HLLC",
    "AUSM",
    "WENO",
    "MUSCL",
    "Navier-Stokes",
    "SIMPLE",
    "PISO",
    "PIMPLE",
    "Lax-Friedrichs",
    "Godunov",
    "SUPG",
    "Crank-Nicolson",
    "k-epsilon",
    "k-omega",
)

_STAGGERED_C0_BANNED: tuple[str, ...] = (
    "Staggered" + "C0",
    "staggered_c0_" + "reference",
    "错开" + "参考",
    "C0 " + "错开",
)

_RETIRED_TOKENS: tuple[str, ...] = (
    "isolated/",
    "ccswitch_admin.py",
    "status_guard.py",
    "handoff_gate.py",
    "handoff.py",
    "coverage_gate.py",
    "release_gate.py",
    "axiom_gate.py",
    "axiom_kernel.py",
    "DissipationGeneric",
    "layer2m",
    "axiom-machine-panorama.html",
    "runtime-architecture-panorama.html",
    "docs/axiom-column/",
    "axiom-column/",
    ".lexlock.json",
    "CoreSignatures.lean",
    "GeneratedLexicon.lean",
    "CaseWitnesses.lean",
    "KernelAudit.lean",
    "concepts.jsonl",
    "grammar_core.json",
    "vv_gates.py",
    "vv_attacks.json",
    "vv-reference-and-premises.md",
    "runtime/numerical",
)

_SVG_RETIRED_TOKENS: tuple[str, ...] = (
    *_RETIRED_TOKENS,
    *_STAGGERED_C0_BANNED,
    "cae-harness",
    "cae_harness",
    "sync-mirror",
    "2M",
)

# ASCII 环视隐私与凭据检测规则（覆盖紧邻中日韩文字或 Base64 尾缀 = 的令牌及各平台真实用户主目录）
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
    ("private_key_block", re.compile(
        r"-----" + r"BEGIN[ \t]+(?:[A-Z0-9][A-Z0-9-]*[ \t]+)*PRIVATE[ \t]+KEY(?:[ \t]+BLOCK)?-----", re.I
    )),
    ("real_sk_token", re.compile(r"(?<![A-Za-z0-9_-])(?i:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,})(?![A-Za-z0-9_-])")),
    ("github_pat_token", re.compile(r"(?<![A-Za-z0-9_-])(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})(?![A-Za-z0-9_-])")),
    ("cloud_api_token", re.compile(r"(?<![A-Za-z0-9_-])(?:AIza[0-9A-Za-z_-]{35}|(?:AKIA|ASIA)[0-9A-Z]{16})(?![A-Za-z0-9_-])")),
)

_POSIX_DOUBLE_QUOTE_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r'"[^"]*`[^"]*"'),
    re.compile(r'"[^"]*\$\([^"]*"'),
    re.compile(r'"[^"]*\$[A-Za-z_{][^"]*"'),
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
_TEXT_EXTS = {
    ".py", ".md", ".tmpl", ".json", ".jsonl", ".tsv", ".lean",
    ".yml", ".yaml", ".ps1", ".sh", ".cff", ".toml", ".svg", ".html",
}
_PRIVACY_TEXT_EXTS = _TEXT_EXTS | {".log", ".txt", ".out", ".csv", ".ini", ".cfg", ".conf"}
_EXTENSIONLESS_TEXT_FILES = frozenset({"NOTICE", "LICENSE", "VERSION"})
_CLI_ENTRYPOINTS = (
    "install.py",
    "runtime/l1_continuity/uguard_hook.py",
    "runtime/history/cae_history.py",
    "runtime/l2_interop/peer_agent.py",
    "runtime/l2_interop/slice_budget.py",
    "runtime/l2_interop/r6_verify.py",
    "runtime/axioms/cae_axioms.py",
)
_ALLOWED_SOURCE_EXTS = frozenset({".py", ".lean", ".ps1", ".sh"})
_LEAN_VERSION_HEADER_RE = re.compile(r"^\s*Lean\s*\(\s*version\s+([0-9A-Za-z.+_-]+)(?:[,\s)]|$)")
_SVG_2M_RE = re.compile(r"(?:^|[^0-9a-z])l?2m(?![a-z])", re.I)
_MD_INLINE_OR_CODE_RE = re.compile(
    r"""`[^`]*`|\[[^\]]+\]\((?:<([^>\n]+)>|([^)\s]+))(?:\s+(?:"[^"]*"|'[^']*'))?\)"""
)
_MD_REF_DEF_RE = re.compile(r"""^\s*\[[^\]]+\]:\s*(?:<([^>\n]+)>|([^\s>]+))""")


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
    """通过 AST 静态解析校验 runtime/ 六个子包的集合严格相等、平铺结构、纯标准库约束与单向依赖边界（运行期与形式核验模块零交叉导入）。"""
    issues: list[str] = []
    stem_layers: dict[str, set[str]] = {}
    stdlib_names = sys.stdlib_module_names
    rt_root = repo / "runtime"
    expected_runtime_dirs = set(_AST_LAYER_RULES)
    if not rt_root.is_dir():
        issues.append("缺少运行期根目录: runtime/")
    else:
        actual_runtime_dirs = {
            p.name for p in rt_root.iterdir() if p.is_dir() and p.name != "__pycache__"
        }
        if actual_runtime_dirs != expected_runtime_dirs:
            extra_rt = sorted(actual_runtime_dirs - expected_runtime_dirs)
            missing_rt = sorted(expected_runtime_dirs - actual_runtime_dirs)
            issues.append(
                f"runtime/* 子目录集合须严格等于已登记的 6 个平铺子包（未登记子包: {extra_rt}，缺失子包: {missing_rt}）"
            )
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
                if imp == "runtime.numerical" or imp.startswith("runtime.numerical."):
                    issues.append(f"{rel} 违反单向依赖导入已退役模块 {imp}")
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
        research_pkgs = {"runtime.axioms"}
        for imp in inst_imports:
            if (
                imp == "isolated"
                or imp.startswith("isolated.")
                or imp.startswith("runtime.axioms")
                or imp == "runtime.numerical"
                or imp.startswith("runtime.numerical.")
            ):
                issues.append(f"install.py 禁止直接导入 {imp}")
            top = imp.split(".", 1)[0]
            if top not in stdlib_names and stem_layers.get(top) and (stem_layers[top] <= research_pkgs):
                issues.append(f"install.py 禁止裸导入形式核验模块 {imp}")

    for pf in sorted(repo.rglob("*.py")):
        if not pf.is_file():
            continue
        if is_in_ignored_dir(pf.relative_to(repo).parts, _IGNORE_DIRS):
            continue
        if pf.resolve() in checked_files:
            continue
        other_imports = _imported_modules(pf, repo)
        _check_stdlib_only(pf, other_imports, allow_top_entries=True)
        rel_other = pf.relative_to(repo).as_posix()
        for imp in other_imports:
            if imp == "runtime.numerical" or imp.startswith("runtime.numerical."):
                issues.append(f"{rel_other} 禁止导入已退役模块 {imp}")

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


def _split_frontmatter_and_body(raw_text: str) -> tuple[str, str]:
    norm = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    if not norm.startswith("---\n"):
        return "", norm
    end_idx = norm.find("\n---\n", 4)
    if end_idx < 0:
        return "", norm
    return norm[4:end_idx], norm[end_idx + 5:]


def _has_forbidden_yaml_char(text: str) -> bool:
    return any(
        ch not in ("\t", "\n")
        and (
            unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp")
            or (ch.isspace() and ch not in (" ", "\t", "\n"))
        )
        for ch in text
    )


_YAML_DQ_ESCAPES: dict[str, str] = {
    "0": "\x00",
    "a": "\x07",
    "b": "\x08",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\x0b",
    "f": "\x0c",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\x85",
    "_": "\xa0",
    "L": "\u2028",
    "P": "\u2029",
}
_HEX_CHARS: frozenset[str] = frozenset("0123456789abcdefABCDEF")
_YAML_PLAIN_FORBIDDEN_INITIAL: frozenset[str] = frozenset("|>[{}]&*!%@`\"',#")


def _decode_yaml_double_quoted(s_atom: str) -> str | None:
    if len(s_atom) < 2 or s_atom[0] != '"' or s_atom[-1] != '"':
        return None
    out: list[str] = []
    idx = 1
    closed = False
    n_len = len(s_atom)
    while idx < n_len:
        ch = s_atom[idx]
        if ch == '"':
            if idx != n_len - 1:
                return None
            closed = True
            break
        if ch == "\\":
            idx += 1
            if idx >= n_len:
                return None
            esc = s_atom[idx]
            if esc in _YAML_DQ_ESCAPES:
                out.append(_YAML_DQ_ESCAPES[esc])
                idx += 1
            elif esc in ("x", "u", "U"):
                width = 2 if esc == "x" else (4 if esc == "u" else 8)
                hex_part = s_atom[idx + 1 : idx + 1 + width]
                if len(hex_part) != width or any(c not in _HEX_CHARS for c in hex_part):
                    return None
                cp = int(hex_part, 16)
                if cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
                    return None
                out.append(chr(cp))
                idx += 1 + width
            else:
                return None
        else:
            out.append(ch)
            idx += 1
    if not closed:
        return None
    decoded = "".join(out)
    if any(c in ("\r", "\n", "\t") for c in decoded) or _has_forbidden_yaml_char(decoded):
        return None
    return decoded


def _decode_yaml_single_quoted(s_atom: str) -> str | None:
    if re.fullmatch(r"'(?:''|[^'])*'", s_atom) is None:
        return None
    decoded = s_atom[1:-1].replace("''", "'")
    if any(c in ("\r", "\n", "\t") for c in decoded) or _has_forbidden_yaml_char(decoded):
        return None
    return decoded


def _unquote_yaml_atom(raw_atom: str) -> str:
    s_atom = raw_atom.strip(" \t")
    if s_atom.startswith('"'):
        decoded = _decode_yaml_double_quoted(s_atom)
        return decoded if decoded is not None else s_atom
    if s_atom.startswith("'"):
        decoded = _decode_yaml_single_quoted(s_atom)
        return decoded if decoded is not None else s_atom
    return s_atom


def _is_invalid_yaml_scalar(raw_val: str) -> bool:
    s_val = raw_val.strip(" \t")
    if not s_val:
        return False
    if s_val[0] == '"':
        return _decode_yaml_double_quoted(s_val) is None
    if s_val[0] == "'":
        return _decode_yaml_single_quoted(s_val) is None
    if s_val == "~" or s_val[0] in _YAML_PLAIN_FORBIDDEN_INITIAL or re.match(r"^[-?:](?:[ \t]|$)", s_val) or s_val.lower() in ("null", ".nan", ".inf", "+.inf", "-.inf"):
        return True
    return re.search(r"(?:[ \t]#|:(?:[ \t]|$))", s_val) is not None


def _strip_yaml_inline_comment(raw_line: str) -> tuple[str, bool]:
    """剥离 YAML 单行中位于闭合单双引号外部的行内注释，并返回引号是否正常闭合。"""
    in_single = False
    in_double = False
    escaped = False
    at_token_start = True
    seen_kv_colon = False
    bracket_depth = 0
    idx = 0
    n_len = len(raw_line)
    while idx < n_len:
        ch = raw_line[idx]
        if escaped:
            escaped = False
            idx += 1
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            idx += 1
            continue
        if in_single:
            if ch == "'":
                if idx + 1 < n_len and raw_line[idx + 1] == "'":
                    idx += 2
                    continue
                in_single = False
            idx += 1
            continue
        if ch in (" ", "\t"):
            idx += 1
            continue
        if ch == "#" and (idx == 0 or raw_line[idx - 1] in (" ", "\t")):
            return raw_line[:idx].rstrip(" \t"), True
        if at_token_start and ch in ('"', "'"):
            if ch == '"':
                in_double = True
            else:
                in_single = True
            at_token_start = False
            idx += 1
            continue
        if at_token_start and ch == "[":
            bracket_depth += 1
            idx += 1
            continue
        if bracket_depth > 0 and ch == "]":
            bracket_depth -= 1
            at_token_start = False
            idx += 1
            continue
        if bracket_depth > 0 and ch == ",":
            at_token_start = True
            idx += 1
            continue
        if (
            not seen_kv_colon
            and bracket_depth == 0
            and ch == ":"
            and (idx + 1 == n_len or raw_line[idx + 1] in (" ", "\t"))
        ):
            seen_kv_colon = True
            at_token_start = True
            idx += 1
            continue
        at_token_start = False
        idx += 1
    if in_single or in_double or escaped:
        return raw_line.rstrip(" \t"), False
    return raw_line.rstrip(" \t"), True


def _check_readonly_cards_contracts(
    client: str,
    plat: str,
    mode_tag: str,
    cfiles: dict[str, bytes],
) -> list[str]:
    """核验四端（antigravity、codex、claude、opencode）四张 readonly-* 卡片的权限隔离、巨型网格防爆与净室去领域化约束。"""
    issues: list[str] = []
    if client == "dsh":
        return issues

    card_ext = ".toml" if client == "codex" else ".md"
    card_stems = ("readonly-auditor", "readonly-collaborator", "readonly-reader", "readonly-clean")
    expected_cards = {f"agents/{stem}{card_ext}" for stem in card_stems}
    agent_cards = {rel for rel in cfiles if rel.startswith("agents/")}
    leaked_peers = sorted(rel for rel in agent_cards if Path(rel).name.startswith("peer-"))
    if leaked_peers:
        issues.append(f"{client}/{plat}/{mode_tag} 禁止分发已退役的 peer-* 包装卡片: {leaked_peers}")
    if agent_cards != expected_cards:
        issues.append(
            f"{client}/{plat}/{mode_tag} 代理卡片集合须恰为四张原生只读与净室卡: actual={sorted(agent_cards)}"
        )

    for stem in card_stems:
        crel = f"agents/{stem}{card_ext}"
        if crel not in cfiles:
            continue
        ctxt = cfiles[crel].decode("utf-8", errors="replace")

        for mesh_ext in (".vtk", ".cgns", ".h5"):
            if mesh_ext not in ctxt:
                issues.append(f"{client}/{plat}/{mode_tag}/{crel} 缺少巨型网格与二进制场文件读取保护 ({mesh_ext})")

        if stem == "readonly-clean":
            for cfd_term in CLEAN_CARD_FORBIDDEN_CFD_TERMS:
                if re.search(rf"(?<![A-Za-z]){re.escape(cfd_term)}(?![A-Za-z])", ctxt):
                    issues.append(
                        f"{client}/{plat}/{mode_tag}/{crel} 净室盲审卡须保持领域无关，禁止硬编码特定离散算子术语 '{cfd_term}'"
                    )

        if client == "antigravity":
            fm, _ = _split_frontmatter_and_body(ctxt)
            fm_no_desc = "\n".join(
                ln for ln in fm.splitlines() if not ln.lstrip().startswith("description:")
            )
            if re.search(r"(?<![A-Za-z0-9_-])finish(?![A-Za-z0-9_-])", fm_no_desc):
                issues.append(f"Antigravity 卡片禁止包含未映射挂起工具 finish ({plat}/{mode_tag}/{crel})")
            if re.search(r"(?<![A-Za-z0-9_-])search_web(?![A-Za-z0-9_-])", fm_no_desc):
                issues.append(f"Antigravity 只读卡片禁止授予外部联网工具 search_web ({plat}/{mode_tag}/{crel})")
            if not re.search(r"(?m)^subagent:\s*true\s*$", fm) or not re.search(r"(?m)^mainAgent:\s*false\s*$", fm):
                issues.append(f"Antigravity 卡片须声明 subagent: true 与 mainAgent: false ({plat}/{mode_tag}/{crel})")
            if not re.search(r"(?m)^inheritMcp:\s*false\s*$", fm):
                issues.append(f"Antigravity 四张只读卡片均须显式声明 inheritMcp: false ({plat}/{mode_tag}/{crel})")
            if stem == "readonly-clean" and not re.search(r"(?m)^inheritCustomizations:\s*false\s*$", fm):
                issues.append(f"Antigravity readonly-clean.md 须声明 inheritCustomizations: false ({plat}/{mode_tag})")

        elif client == "codex":
            try:
                parsed_toml = tomllib.loads(ctxt)
            except Exception as exc:
                issues.append(f"Codex 卡片 TOML 语法错误 ({plat}/{mode_tag}/{crel}): {exc}")
            else:
                if parsed_toml.get("sandbox_mode") != "read-only":
                    issues.append(f"Codex 卡片 sandbox_mode 必须为 read-only ({plat}/{mode_tag}/{crel})")
                if "model" in parsed_toml:
                    issues.append(f"Codex 卡片必须继承父会话模型，禁止硬编码 model ({plat}/{mode_tag}/{crel})")

        elif client == "claude":
            fm, _ = _split_frontmatter_and_body(ctxt)
            cl_kv: dict[str, str] = {}
            dup_cl_keys: list[str] = []
            bad_cl_lines = _has_forbidden_yaml_char(fm)
            for raw_ln in fm.split("\n"):
                clean_ln, quotes_ok = _strip_yaml_inline_comment(raw_ln)
                if not quotes_ok:
                    bad_cl_lines = True
                    continue
                if not clean_ln.strip(" \t"):
                    continue
                if clean_ln[0] in (" ", "\t"):
                    bad_cl_lines = True
                    continue
                m_top = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:[ \t]+(.+?)[ \t]*$", clean_ln)
                if not m_top:
                    bad_cl_lines = True
                    continue
                k_top, v_top = m_top.group(1), m_top.group(2)
                if not (k_top in ("tools", "disallowedTools") and v_top.startswith("[") and v_top.endswith("]")):
                    if _is_invalid_yaml_scalar(v_top):
                        bad_cl_lines = True
                if k_top in cl_kv:
                    dup_cl_keys.append(k_top)
                cl_kv[k_top] = v_top
            if bad_cl_lines:
                issues.append(f"Claude 卡片 frontmatter 存在非法缩进、空值或未闭合引号 ({plat}/{mode_tag}/{crel})")
            if dup_cl_keys:
                issues.append(
                    f"Claude 卡片 frontmatter 存在重复顶层键 {sorted(set(dup_cl_keys))} ({plat}/{mode_tag}/{crel})"
                )

            def _parse_claude_tools(raw_val: str) -> tuple[set[str], bool]:
                s_raw = raw_val.strip(" \t")
                if not s_raw:
                    return set(), False
                if s_raw.startswith("[") and s_raw.endswith("]"):
                    inner = s_raw[1:-1].strip(" \t")
                    if not inner or "[" in inner or "]" in inner:
                        return set(), False
                    raw_tokens = inner.split(",")
                    allow_quoted_item = True
                else:
                    if s_raw[0] in ('"', "'") or s_raw[-1] in ('"', "'") or "[" in s_raw or "]" in s_raw:
                        return set(), False
                    raw_tokens = s_raw.split(",")
                    allow_quoted_item = False
                parsed: set[str] = set()
                for raw_tok in raw_tokens:
                    tok = raw_tok.strip(" \t")
                    if not tok:
                        return set(), False
                    if tok[0] in ('"', "'") or tok[-1] in ('"', "'"):
                        if not allow_quoted_item:
                            return set(), False
                        dec = (
                            _decode_yaml_double_quoted(tok)
                            if tok[0] == '"'
                            else (_decode_yaml_single_quoted(tok) if tok[0] == "'" else None)
                        )
                        if dec is None:
                            return set(), False
                        tok = dec
                    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", tok):
                        return set(), False
                    parsed.add(tok)
                return parsed, bool(parsed)

            dis_set, dis_ok = _parse_claude_tools(cl_kv.get("disallowedTools", ""))
            missing_dis = sorted(CLAUDE_REQUIRED_DISALLOWED_TOOLS - dis_set)
            if not dis_ok or missing_dis:
                issues.append(f"Claude 卡片 disallowedTools 格式非法或缺少禁用项 {missing_dis} ({plat}/{mode_tag}/{crel})")
            if "tools" not in cl_kv:
                issues.append(f"Claude 卡片必须显式声明 tools 受控白名单 ({plat}/{mode_tag}/{crel})")
            else:
                tool_set, tools_ok = _parse_claude_tools(cl_kv["tools"])
                extra_tools = sorted(tool_set - CLAUDE_ALLOWED_READONLY_TOOLS)
                if not tools_ok or not tool_set or extra_tools:
                    issues.append(
                        f"Claude 只读卡片 tools 格式非法或含未授权工具 {extra_tools} ({plat}/{mode_tag}/{crel})"
                    )
            extra_cl_top = sorted(set(cl_kv) - CLAUDE_ALLOWED_TOP_KEYS)
            if extra_cl_top:
                issues.append(f"Claude 卡片 frontmatter 含未授权顶层键 {extra_cl_top} ({plat}/{mode_tag}/{crel})")
            raw_nm = cl_kv.get("name", "").strip(" \t")
            unq_nm = _unquote_yaml_atom(raw_nm)
            if "name" not in cl_kv or not unq_nm or unq_nm != unq_nm.strip() or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", unq_nm):
                issues.append(f"Claude 卡片必须声明合法非空顶层 name ({plat}/{mode_tag}/{crel})")
            if "description" in cl_kv and _unquote_yaml_atom(cl_kv["description"]).strip(" \t") == "":
                issues.append(f"Claude 卡片顶层 description 不得为空 ({plat}/{mode_tag}/{crel})")
            if "model" in cl_kv:
                unq_md = _unquote_yaml_atom(cl_kv["model"])
                if not unq_md or unq_md != unq_md.strip():
                    issues.append(f"Claude 卡片顶层 model 不得为空或含首尾空白 ({plat}/{mode_tag}/{crel})")
            if cl_kv.get("maxTurns", "").strip(" \t") != "35":
                issues.append(f"Claude 卡片 maxTurns 必须为 35 ({plat}/{mode_tag}/{crel})")
            raw_pm = cl_kv.get("permissionMode", "").strip(" \t")
            if not raw_pm or _unquote_yaml_atom(raw_pm) != "dontAsk":
                issues.append(f"Claude 卡片必须显式声明 permissionMode: dontAsk ({plat}/{mode_tag}/{crel})")
            if "omitClaudeMd" in cl_kv and cl_kv["omitClaudeMd"].strip(" \t") not in ("true", "false"):
                issues.append(f"Claude 卡片 omitClaudeMd 必须为布尔字面量 ({plat}/{mode_tag}/{crel})")
            if stem == "readonly-clean" and cl_kv.get("omitClaudeMd", "").strip(" \t") != "true":
                issues.append(f"Claude readonly-clean.md 须声明 omitClaudeMd: true ({plat}/{mode_tag})")

        elif client == "opencode":
            fm, _ = _split_frontmatter_and_body(ctxt)
            top_keys_seen: set[str] = set()
            top_raw_kv: dict[str, str] = {}
            dup_top_keys: set[str] = set()
            perm_order: list[str] = []
            perm_vals: dict[str, list[str]] = {}
            read_items: list[tuple[int, str, str]] = []
            in_perm = False
            sub_map_key: str | None = None
            legacy_oc_array = False
            bad_oc_syntax = _has_forbidden_yaml_char(fm)
            for lno, raw_ln in enumerate(fm.split("\n")):
                clean_ln, quotes_ok = _strip_yaml_inline_comment(raw_ln)
                if not quotes_ok:
                    bad_oc_syntax = True
                    continue
                if not clean_ln.strip(" \t"):
                    continue
                if re.match(r"^[ \t]*-[ \t]+(?:action|resource|effect)[ \t]*:", clean_ln):
                    legacy_oc_array = True
                if "\t" in clean_ln[: len(clean_ln) - len(clean_ln.lstrip(" \t"))]:
                    bad_oc_syntax = True
                    continue
                indent = len(clean_ln) - len(clean_ln.lstrip(" "))
                stripped = clean_ln.strip(" \t")
                m_kv = re.match(
                    r'^("(?:\\.|[^"\\])*"|\'(?:\'\'|[^\'])*\'|(?![-?:](?:[ \t]|$))[^:# \t"\',\[\]{}&*!|>%@`](?:[^:#]|:(?![ \t]|$)|(?<![ \t])#)*?)[ \t]*:(?:$|[ \t]+(.*?)[ \t]*$)',
                    stripped,
                )
                if m_kv:
                    raw_k = m_kv.group(1).strip(" \t")
                    unq_k = _unquote_yaml_atom(raw_k)
                    if (raw_k.startswith(('"', "'")) and _is_invalid_yaml_scalar(raw_k)) or not unq_k.strip(" \t") or unq_k != unq_k.strip():
                        bad_oc_syntax = True
                if indent == 0:
                    if not m_kv:
                        bad_oc_syntax = True
                        in_perm = False
                        sub_map_key = None
                        continue
                    tk = _unquote_yaml_atom(m_kv.group(1))
                    raw_tv = (m_kv.group(2) or "").strip(" \t")
                    if _is_invalid_yaml_scalar(raw_tv):
                        bad_oc_syntax = True
                    if tk in top_keys_seen:
                        dup_top_keys.add(tk)
                    top_keys_seen.add(tk)
                    top_raw_kv[tk] = raw_tv
                    if tk == "permission":
                        if raw_tv != "":
                            bad_oc_syntax = True
                        in_perm = raw_tv == ""
                    else:
                        if raw_tv == "" or (tk == "hidden" and raw_tv not in ("true", "false")):
                            bad_oc_syntax = True
                        in_perm = False
                    sub_map_key = None
                    continue
                if not in_perm:
                    bad_oc_syntax = True
                    continue
                if indent == 2 and m_kv:
                    raw_v = (m_kv.group(2) or "").strip(" \t")
                    if _is_invalid_yaml_scalar(raw_v):
                        bad_oc_syntax = True
                    k, v = _unquote_yaml_atom(m_kv.group(1)), _unquote_yaml_atom(raw_v)
                    perm_order.append(k)
                    if raw_v == "":
                        if k != "read":
                            bad_oc_syntax = True
                        sub_map_key = k
                    else:
                        sub_map_key = None
                        perm_vals.setdefault(k, []).append(v)
                elif indent == 4 and sub_map_key == "read" and m_kv:
                    raw_v = (m_kv.group(2) or "").strip(" \t")
                    if raw_v == "" or _is_invalid_yaml_scalar(raw_v):
                        bad_oc_syntax = True
                    k, v = _unquote_yaml_atom(m_kv.group(1)), _unquote_yaml_atom(raw_v)
                    if v == "":
                        bad_oc_syntax = True
                    read_items.append((lno, k, v))
                else:
                    bad_oc_syntax = True
                    sub_map_key = None

            if "permissions" in top_keys_seen:
                issues.append(f"OpenCode 卡片禁止使用已废弃键 permissions，须使用 permission 对象 ({plat}/{mode_tag}/{crel})")
            if "permission" not in top_keys_seen:
                issues.append(f"OpenCode 卡片缺少 permission 权限对象声明 ({plat}/{mode_tag}/{crel})")
            if legacy_oc_array:
                issues.append(f"OpenCode 卡片禁止使用旧版 action/resource/effect 数组结构 ({plat}/{mode_tag}/{crel})")
            if bad_oc_syntax:
                issues.append(f"OpenCode 卡片 frontmatter 或 permission 缩进结构非法 ({plat}/{mode_tag}/{crel})")
            if dup_top_keys:
                issues.append(
                    f"OpenCode 卡片 frontmatter 存在重复顶层键 {sorted(dup_top_keys)} ({plat}/{mode_tag}/{crel})"
                )
            extra_oc_top = sorted(top_keys_seen - OPENCODE_ALLOWED_TOP_KEYS)
            if extra_oc_top:
                issues.append(
                    f"OpenCode 卡片 frontmatter 含未授权顶层键 {extra_oc_top} ({plat}/{mode_tag}/{crel})"
                )
            if "mode" not in top_raw_kv or _unquote_yaml_atom(top_raw_kv["mode"]) not in ("all", "subagent", "primary"):
                issues.append(f"OpenCode 卡片必须声明合法顶层 mode ({plat}/{mode_tag}/{crel})")
            if "description" not in top_raw_kv or _unquote_yaml_atom(top_raw_kv["description"]).strip(" \t") == "":
                issues.append(f"OpenCode 卡片必须声明非空顶层 description ({plat}/{mode_tag}/{crel})")
            if "name" in top_raw_kv and _unquote_yaml_atom(top_raw_kv["name"]) != stem:
                issues.append(f"OpenCode 卡片顶层 name 须与文件名 {stem} 一致 ({plat}/{mode_tag}/{crel})")
            if stem == "readonly-clean" and top_raw_kv.get("hidden") != "true":
                issues.append(f"OpenCode readonly-clean.md 须声明 hidden: true ({plat}/{mode_tag})")

            expected_perm_keys = {"*", "read", "grep", "glob", "edit", "bash", "webfetch", "task", "skill"}
            if len(perm_order) != len(set(perm_order)):
                issues.append(f"OpenCode 只读卡片 permission 存在重复键 ({plat}/{mode_tag}/{crel})")
            if set(perm_order) != expected_perm_keys:
                issues.append(
                    f"OpenCode 只读卡片 permission 键集合必须严格匹配受控白名单: actual={sorted(set(perm_order))} ({plat}/{mode_tag}/{crel})"
                )
            if not perm_order or perm_order[0] != "*" or perm_vals.get("*") != ["deny"]:
                issues.append(f'OpenCode 只读卡片 permission 首项必须为 "*": deny ({plat}/{mode_tag}/{crel})')
            for deny_tool in ("grep", "edit", "bash", "webfetch", "task"):
                if perm_vals.get(deny_tool) != ["deny"]:
                    issues.append(f"OpenCode 只读卡片必须在 permission 对象中显式拒绝 {deny_tool} ({plat}/{mode_tag}/{crel})")
            if perm_vals.get("glob") != ["allow"]:
                issues.append(f"OpenCode 只读卡片必须在 permission 对象中显式声明 glob: allow ({plat}/{mode_tag}/{crel})")
            expected_skill = ["deny"] if stem == "readonly-clean" else ["allow"]
            if perm_vals.get("skill") != expected_skill:
                issues.append(
                    f"OpenCode {stem}.md 必须在 permission 对象中声明 skill: {expected_skill[0]} ({plat}/{mode_tag}/{crel})"
                )

            read_keys = [k for _, k, _ in read_items]
            if len(read_keys) != len(set(read_keys)):
                issues.append(f"OpenCode 卡片 read 块存在重复键 ({plat}/{mode_tag}/{crel})")
            if not read_items or read_items[0][1] != "*" or read_items[0][2] != "allow":
                issues.append(f'OpenCode 卡片 read 块首项须为 "*": allow ({plat}/{mode_tag}/{crel})')
                star_idx: int | None = None
            else:
                star_idx = read_items[0][0]
            for sec_pat in ("*.env", "*.env.*", "*.env*", "*.pem", "*.key", "*.vtk", "*.cgns", "*.h5"):
                pat_entries = [(i, v) for i, k, v in read_items if k == sec_pat]
                if len(pat_entries) != 1 or pat_entries[0][1] != "deny":
                    issues.append(f"OpenCode 卡片缺少敏感或巨型文件拦截规则 {sec_pat}: deny ({plat}/{mode_tag}/{crel})")
                elif star_idx is not None and pat_entries[0][0] <= star_idx:
                    issues.append(f'OpenCode 卡片 read 块中 "*": allow 须严格位于 {sec_pat}: deny 之前 ({plat}/{mode_tag}/{crel})')
            for idx_pos, (_, rk, rv) in enumerate(read_items):
                if idx_pos == 0 and rk == "*" and rv == "allow":
                    continue
                if rv == "deny" or (rk == "*.env.example" and rv == "allow"):
                    continue
                issues.append(f"OpenCode 卡片 read 块存在未授权放行或非拒绝项 {rk}: {rv} ({plat}/{mode_tag}/{crel})")

    return issues


def _check_rendered_client_platform_matrix(repo: Path) -> list[str]:
    """在内存中校验 5 客户端 × 2 平台 × 2 模式（20 组合）的全部渲染产物：字节预算、零工具串味、零悬空引用与卡片契约。"""
    issues: list[str] = []
    rel_script_re = re.compile(r"(?<![/\w.-])(?:skills/cae-(?:interop|history|axioms)|scripts/cae_axioms\.py)")
    slash_cmd_re = re.compile(
        r"(?<![A-Za-z0-9_.:/-])/(?:plan|grill-me|goal|boost|teamwork|swarm|browser|schedule|compact|review|code-review|clean-review|peer-card|self-check|agents|hooks|skills|run-workflow|cae-[a-z-]+)\b"
    )
    no_hook_forbidden_tokens = (
        "hooks.json",
        "PreInvocation",
        "SessionStart",
        "UserPromptSubmit",
        "PostCompact",
        "`Stop`",
    )
    host_path_leak_tokens = ("C:\\Users\\", "C:/Users/", "/Users/", "/home/")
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
                "D:/Program Files/Python 3.14/python.exe"
                if plat == "windows"
                else "/opt/python 3.14/bin/python3.14"
            )
            base = Path("D:/ug_sim_root") if plat == "windows" else Path("/opt/ug_sim_root")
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

            # Antigravity 官方默认已启用插件，安装计划严禁改写宿主机 ~/.gemini/config/{config.json,mcp_config.json}
            agy_host_cfg_dir = sim_targets.antigravity.parent.parent
            for untouched_name in ("config.json", "mcp_config.json"):
                if (agy_host_cfg_dir / untouched_name) in plan.writes:
                    issues.append(f"Antigravity 安装计划禁止写入宿主配置文件 {untouched_name} ({plat}/{mode_tag})")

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
                    "skills/cae-interop/scripts/slice_budget.py",
                    "skills/cae-interop/scripts/r6_verify.py",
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
                        "skills/cae-numerical/references/verification-baseline.md",
                        "skills/cae-axioms/SKILL.md",
                        "skills/cae-axioms/scripts/core.py",
                        *expected_axiom_scripts,
                        "skills/cae-axioms/lean/KernelMetaAudit.lean",
                        "skills/cae-axioms/references/formal-audit-spec.md",
                    ])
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
                    ])
                elif client == "codex":
                    required_rels.extend([
                        "config.toml",
                        "hooks.json",
                        "hooks/uguard_hook.py",
                        "hooks/_lib/core.py",
                        "hooks/_lib/transcript.py",
                        "hooks/_lib/recovery.py",
                    ])
                elif client == "claude":
                    required_rels.extend([
                        "settings.json",
                        "hooks/uguard_hook.py",
                        "hooks/_lib/core.py",
                        "hooks/_lib/transcript.py",
                        "hooks/_lib/recovery.py",
                    ])
                elif client == "opencode":
                    required_rels.extend([
                        "opencode.json",
                        render.OPENCODE_OWNERSHIP_FILE,
                        "agents/readonly-clean.md",
                    ])

                for req_rel in required_rels:
                    if req_rel not in cfiles:
                        issues.append(f"渲染产物缺少必需文件 ({client}/{plat}/{mode_tag}): {req_rel}")

                if "hooks/_lib/handoff.py" in cfiles:
                    issues.append(f"禁止分发已退役的阻断续接脚本 hooks/_lib/handoff.py ({client}/{plat}/{mode_tag})")

                leaked_retired = [
                    rel for rel in cfiles
                    if rel.startswith(("commands/", "skills/self-check/", "skills/cae-numerical/scripts/"))
                    or rel in (
                        "skills/cae-interop/references/author-inquiry-checklist.md",
                        "skills/cae-numerical/references/vv-reference-and-premises.md",
                    )
                ]
                if leaked_retired:
                    issues.append(
                        f"{client}/{plat}/{mode_tag} 禁止分发已退役的命令、self-check、数值脚本或旧手册文件: {sorted(leaked_retired)[:5]}"
                    )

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

                    issues.extend(_check_readonly_cards_contracts(client, plat, mode_tag, cfiles))

                    if client == "antigravity" and "plugin.json" in cfiles:
                        try:
                            pj_obj = json.loads(cfiles["plugin.json"].decode("utf-8"))
                            extra_pj_keys = sorted(set(pj_obj.keys()) - ALLOWED_PLUGIN_JSON_KEYS)
                            if extra_pj_keys:
                                issues.append(f"Antigravity plugin.json 含非官方顶层字段 {extra_pj_keys} ({plat}/{mode_tag})")
                            if len(str(pj_obj.get("description") or "")) > 160:
                                issues.append(f"Antigravity plugin.json description 超出 160 字符 ({plat}/{mode_tag})")
                            sp_list = pj_obj.get("suggestedPrompts")
                            if sp_list is not None and (not isinstance(sp_list, list) or len(sp_list) > 3):
                                issues.append(f"Antigravity plugin.json suggestedPrompts 须不超过 3 条 ({plat}/{mode_tag})")
                        except ValueError as exc:
                            issues.append(f"Antigravity plugin.json 解析失败 ({plat}/{mode_tag}): {exc}")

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
                                    if py_sim not in sample_cmd:
                                        issues.append(f"{client}/{plat}/{mode_tag}/{hooks_key} 未包含目标 Python 3.14 路径")
                                    if client == "antigravity":
                                        if "./hooks/uguard_hook.py" not in sample_cmd or croot.as_posix() in sample_cmd:
                                            issues.append(f"antigravity/{plat}/{mode_tag}/hooks.json 必须采用相对路径 ./hooks/uguard_hook.py")
                                    if client == "claude" and plat == "windows":
                                        if sample_cmd.lstrip().startswith(('& "', "& '", "& ")):
                                            issues.append(f"claude/windows/{mode_tag}/settings.json 禁止包含 PowerShell 调用前缀 '& '")
                                    if plat == "posix":
                                        for inj_re in _POSIX_DOUBLE_QUOTE_INJECTION_PATTERNS:
                                            if inj_re.search(sample_cmd):
                                                issues.append(f"{client}/posix/{mode_tag}/{hooks_key} 存在双引号内命令替换风险")

                for rel, raw in cfiles.items():
                    if not rel.endswith((".md", ".toml", ".json")):
                        continue
                    txt = raw.decode("utf-8", errors="replace")
                    if render._LEFTOVER_DIRECTIVE_RE.search(txt) or render._LEFTOVER_PLACEHOLDER_RE.search(txt):
                        issues.append(f"渲染产物残留条件标记或占位符 ({client}/{plat}/{mode_tag}/{rel})")

                    if rel.endswith(".md"):
                        if re.search(r"(?m)^disable-model-invocation\s*:", txt):
                            issues.append(f"SKILL.md 或渲染文档禁止包含非标准 disable-model-invocation 字段 ({client}/{plat}/{mode_tag}/{rel})")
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
                    is_rendered_doc = is_rules_doc or rel.endswith("/SKILL.md") or rel.startswith("agents/")
                    if not is_rendered_doc:
                        continue

                    if rel_script_re.search(txt):
                        issues.append(f"渲染产物残留仓内相对脚本路径 ({client}/{plat}/{mode_tag}/{rel})")

                    if plat == "posix" and "```powershell" in txt:
                        issues.append(f"POSIX 产物残留 powershell 代码块 ({client}/{mode_tag}/{rel})")
                    if plat == "windows" and "```bash" in txt:
                        issues.append(f"Windows 产物残留 bash 代码块 ({client}/{mode_tag}/{rel})")

                    for host_pat in host_path_leak_tokens:
                        if host_pat.lower() in txt.lower():
                            issues.append(f"渲染产物泄漏宿主机用户主目录前缀 '{host_pat}' ({client}/{plat}/{mode_tag}/{rel})")

                    if is_rules_doc:
                        m_slash = slash_cmd_re.search(txt)
                        if m_slash:
                            issues.append(f"全局规则禁止硬编码客户端斜杠命令 '{m_slash.group(0)}' ({client}/{plat}/{mode_tag}/{rel})")
                        if "GOAL_CANCELLED" in txt:
                            issues.append(f"全局规则禁止硬编码宿主内部标记 GOAL_CANCELLED ({client}/{plat}/{mode_tag}/{rel})")
                        if runtime_only and ("cae-writing" in txt or "cae-numerical" in txt or "cae-axioms" in txt):
                            issues.append(f"--runtime-only 全局规则残留未安装科研技能引用 ({client}/{plat}/{rel})")
                        for forbidden_tok in CLIENT_EXCLUSIVE_TOOL_BLEED_RULES.get(client, ()):
                            if forbidden_tok in txt:
                                issues.append(
                                    f"跨端专属标识串味: '{forbidden_tok}' 禁止出现在 {client}/{plat}/{mode_tag}/{rel}"
                                )
                        if client in ("dsh", "opencode"):
                            for tok in no_hook_forbidden_tokens:
                                if tok in txt:
                                    issues.append(f"{client} 全局规则泄露外部钩子承诺 '{tok}' ({plat}/{mode_tag}/{rel})")

                    if rel == "skills/cae-interop/SKILL.md":
                        self_cli = self_cli_map[client]
                        if f"--target {self_cli}" in txt:
                            issues.append(f"{client}/{plat}/{mode_tag} cae-interop/SKILL.md 示例不应指向自身 (--target {self_cli})")

    # 对 POSIX 反引号与 $ 命令替换注入向量执行专项转义核验
    try:
        inj_hooks = render.render_hooks_json(
            "codex",
            "/opt/cae`id`/$HOME/python3.14",
            Path("/home") / "lab" / "$(whoami)",
        )
    except TypeError:
        inj_hooks = {}
    except ValueError:
        inj_hooks = {}
    if isinstance(inj_hooks, dict) and inj_hooks:
        inj_cmd = _extract_sample_hook_command("codex", inj_hooks) or ""
        for inj_re in _POSIX_DOUBLE_QUOTE_INJECTION_PATTERNS:
            if inj_re.search(inj_cmd):
                issues.append(f"POSIX 钩子命令未采用单引号隔离反引号或 $ 展开: {inj_cmd}")

    return issues


def _check_sandbox_deploy_and_detached_selftests(repo: Path) -> list[str]:
    """在临时沙盒真实写入五端完整与 --runtime-only 配置，并在剥离仓库根目录的洁净 PYTHONPATH 下执行部署态脚本自检。"""
    repo = repo.resolve()
    issues: list[str] = []
    with tempfile.TemporaryDirectory(prefix="ug-charter-sandbox-") as tmp:
        sb_root = Path(tmp).resolve()
        run_cwd = sb_root / "isolated_cwd"
        run_cwd.mkdir(parents=True, exist_ok=True)

        clean_env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
        clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
        clean_env["PYTHONNOUSERSITE"] = "1"

        for runtime_only in (False, True):
            mode_tag = "runtime_only" if runtime_only else "full"
            mode_dir = sb_root / mode_tag
            agy_cfg_root = mode_dir / "gemini_cfg"
            agy_cfg_root.mkdir(parents=True, exist_ok=True)
            pre_cfg = agy_cfg_root / "config.json"
            pre_mcp = agy_cfg_root / "mcp_config.json"
            pre_cfg_bytes = b'{"customUserFlag": true}\n'
            pre_mcp_bytes = b'{"mcpServers": {"user-local-mcp": {"command": "node"}}}\n'
            pre_cfg.write_bytes(pre_cfg_bytes)
            pre_mcp.write_bytes(pre_mcp_bytes)

            targets = deploy.ClientTargets(
                antigravity=agy_cfg_root / "plugins" / "user-guard",
                codex=mode_dir / "codex",
                claude=mode_dir / "claude",
                dsh=mode_dir / "dsh",
                opencode=mode_dir / "opencode",
            )
            try:
                plan = deploy.build_install_plan(
                    repo,
                    targets,
                    clients=list(deploy.ALL_CLIENTS),
                    python_exe=sys.executable,
                    runtime_only=runtime_only,
                    no_zotero=True,
                )
                res = deploy.apply_plan(plan, dry_run=False, sandbox=True)
            except Exception as exc:
                issues.append(f"临时沙盒真实部署失败 ({mode_tag}): {exc}")
                continue
            if not res.get("ok"):
                issues.append(f"临时沙盒 apply_plan 返回非 ok ({mode_tag}): {res}")
                continue

            if pre_cfg.read_bytes() != pre_cfg_bytes or pre_mcp.read_bytes() != pre_mcp_bytes:
                issues.append(f"Antigravity 部署修改了宿主机 config.json 或 mcp_config.json ({mode_tag})")

            for cli_name in deploy.ALL_CLIENTS:
                c_root = getattr(targets, cli_name)
                for retired_sub in (
                    "commands",
                    "skills/self-check",
                    "skills/cae-interop/references/author-inquiry-checklist.md",
                    "skills/cae-numerical/scripts",
                    "skills/cae-numerical/references/vv-reference-and-premises.md",
                ):
                    if (c_root / retired_sub).exists():
                        issues.append(f"沙盒新装禁止生成已退役路径 ({cli_name}/{mode_tag}): {retired_sub}")
                if not runtime_only and not (c_root / "skills/cae-numerical/references/verification-baseline.md").is_file():
                    issues.append(
                        f"沙盒完整部署缺少 verification-baseline.md ({cli_name}/{mode_tag})"
                    )

            if not runtime_only:
                deployed_skills = targets.codex / "skills"
                # 为脱离仓库目录的 --self-test 准备只读夹具输入，同时保持 PYTHONPATH 与 cwd 完全剥离仓库根目录
                l2_fx_src = repo / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"
                l2_fx_dst = deployed_skills / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"
                if l2_fx_src.is_file() and not l2_fx_dst.is_file():
                    l2_fx_dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(l2_fx_src, l2_fx_dst)

                script_checks: tuple[tuple[str, Path, list[str], bool], ...] = (
                    ("slice_budget.py", deployed_skills / "cae-interop" / "scripts" / "slice_budget.py", ["--self-test"], True),
                    ("r6_verify.py", deployed_skills / "cae-interop" / "scripts" / "r6_verify.py", ["--self-test"], True),
                    ("cae_axioms.py", deployed_skills / "cae-axioms" / "scripts" / "cae_axioms.py", ["--help"], False),
                    ("cae_history.py", deployed_skills / "cae-history" / "scripts" / "cae_history.py", ["--help"], False),
                )
                for label, spath, sargs, expect_json_ok in script_checks:
                    if not spath.is_file():
                        issues.append(f"沙盒部署缺少待自检脚本: {label} ({spath})")
                        continue
                    try:
                        proc = subprocess.run(
                            [sys.executable, "-I", "-B", "-X", "utf8", str(spath), *sargs],
                            cwd=run_cwd,
                            env=clean_env,
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            timeout=30,
                            check=False,
                        )
                    except (OSError, subprocess.SubprocessError) as exc:
                        issues.append(f"脱离仓库 PYTHONPATH 启动 {label} 异常: {exc}")
                        continue
                    if proc.returncode != 0:
                        issues.append(
                            f"脱离仓库 PYTHONPATH 启动 {label} {' '.join(sargs)} 失败 (rc={proc.returncode}): "
                            f"{(proc.stdout + proc.stderr).strip()[:200]}"
                        )
                    elif expect_json_ok:
                        try:
                            jout = json.loads(proc.stdout)
                            if not isinstance(jout, dict) or jout.get("ok") is not True:
                                issues.append(f"部署态 {label} 自检未通过: {str(jout)[:200]}")
                        except ValueError as exc:
                            issues.append(f"部署态 {label} 自检输出非合法 JSON: {exc}")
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
        "runtime/l2_interop/slice_budget.py",
        "runtime/l2_interop/r6_verify.py",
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
            neg_boundary_re = re.compile(
                r"(?:勿加载|切勿加载|严禁加载|无需加载|无需启用|不用于|不适用|勿在|Don't use|Do not use)"
            )
            for sname in deploy.ACTIVE_SKILLS:
                sm_file = skills_tpl_root / sname / "SKILL.md"
                if not sm_file.is_file():
                    issues.append(f"缺少受管技能入口文件: template/skills/{sname}/SKILL.md")
                    continue
                sm_raw = sm_file.read_text(encoding="utf-8-sig", errors="replace")
                if re.search(r"(?m)^disable-model-invocation\s*:", sm_raw):
                    issues.append(f"template/skills/{sname}/SKILL.md 禁止包含无效 disable-model-invocation 字段")
                sdesc = _extract_skill_frontmatter_description(sm_raw)
                if not sdesc:
                    issues.append(f"template/skills/{sname}/SKILL.md 缺少有效的 YAML description")
                    continue
                max_desc_len = 240 if sname in ("cae-numerical", "cae-axioms", "cae-writing") else 480
                if len(sdesc) > max_desc_len:
                    issues.append(f"template/skills/{sname}/SKILL.md description 超过 {max_desc_len} 字符上限: {len(sdesc)}")
                if not neg_boundary_re.search(sdesc):
                    issues.append(f"template/skills/{sname}/SKILL.md description 缺少显式负向排除句")

    commands_tpl_root = repo / "template" / "commands"
    if commands_tpl_root.exists():
        issues.append("已退役的受管命令模板目录 template/commands/ 禁止保留在仓库中")

    if not (repo / "template" / "rules" / "global_rules.tmpl").is_file():
        issues.append("缺少全局规则模板 template/rules/global_rules.tmpl")
    if (repo / "template" / "rules" / "AGENTS.md").exists():
        issues.append("禁止在 template/rules/ 下以 AGENTS.md 命名未渲染源模板，须统一使用 global_rules.tmpl")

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

    try:
        peer_agent.build_command("dsh", "check", skills=False, headed=True)
        issues.append("peer_agent.build_command('dsh', skills=False, headed=True) 未拒绝前台无技能组合")
    except ValueError:
        pass

    dsh_default_model = ""
    profile_file = repo / "template" / "skills" / "cae-interop" / "fleet_profile.json"
    if profile_file.is_file():
        try:
            prof_obj = json.loads(profile_file.read_text(encoding="utf-8-sig"))
            dsh_default_model = str(
                (((prof_obj.get("selection_policy") or {}).get("clients") or {}).get("dsh") or {}).get("default_model")
                or ""
            ).strip()
        except ValueError:
            dsh_default_model = ""
    if not dsh_default_model:
        issues.append("template/skills/cae-interop/fleet_profile.json 缺少 selection_policy.clients.dsh.default_model")

    try:
        dsh_clean_overlay = peer_agent.build_dsh_patch_overlay(
            model=dsh_default_model,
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
            model=dsh_default_model,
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
    issues.extend(_check_sandbox_deploy_and_detached_selftests(repo))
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
    if not isinstance(llm_rec.get("live_cli_reconciliation"), dict):
        issues.append("llm_recommendations 缺少 live_cli_reconciliation 动态子集核对结构")
    if llm_rec.get("requires_user_approval") is not True:
        issues.append("llm_recommendations 必须声明 requires_user_approval=True")

    # 校验 WSL 崩溃或缺失 adaptation_ok 时严格判定为失败（SC-07 防回退）
    for bad_probe in ({}, {"returncode": 139}, {"adaptation_ok": None}, {"adaptation_ok": "false"}, {"adaptation_ok": False}):
        if evolve.is_peer_adaptation_ok(bad_probe):
            issues.append(f"evolve.is_peer_adaptation_ok 未阻断异常跨侧载荷: {bad_probe!r}")
    if not evolve.is_peer_adaptation_ok({"adaptation_ok": True}):
        issues.append("evolve.is_peer_adaptation_ok 未放行显式布尔 True 载荷")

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
    return {"ok": not issues, "issues": issues}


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


def _check_axioms_and_lean_single_source(repo: Path) -> dict[str, Any]:
    """核验零领域词典形式元逻辑引擎（Lean 4.36.0 KernelMetaAudit.lean）与历史库命令行规范。"""
    issues: list[str] = []
    cli = repo / "runtime" / "axioms" / "cae_axioms.py"
    hist_cli = repo / "runtime" / "history" / "cae_history.py"

    for script_path, subcmd, sub_flags, label in (
        (cli, "verify", ("--skill-root", "--lean-cmd"), "cae_axioms.py"),
        (cli, "audit-lean", ("--run-lean", "--fixtures-dir", "--lean-cmd"), "cae_axioms.py"),
        (cli, "lock-project", ("--project-root", "--lean-cmd"), "cae_axioms.py"),
        (cli, "audit-claim", ("--axioms", "--claim", "--project-root", "--require-lock"), "cae_axioms.py"),
        (cli, "anonymize", ("--axioms", "--claim", "--output-dir", "--target"), "cae_axioms.py"),
        (cli, "audit-anchors", ("--file", "--repo-root"), "cae_axioms.py"),
        (cli, "export-panorama", ("--output", "--check"), "cae_axioms.py"),
        (hist_cli, "since", ("--after", "--until", "--cwd", "--cursor", "--with-user-turns"), "cae_history.py"),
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

    # 校验形式前提核验静态全貌 SVG 一致性
    pano_proc, pano_err = _run_checked_subprocess(
        [sys.executable, "-B", "-X", "utf8", str(cli), "export-panorama", "--check"], repo, 20
    )
    if pano_proc is None:
        issues.append(f"cae_axioms.py export-panorama --check 异常: {pano_err}")
    elif pano_proc.returncode != 0:
        issues.append(
            f"cae_axioms.py export-panorama --check 失败 (rc={pano_proc.returncode}): {(pano_proc.stdout + pano_proc.stderr).strip()[:200]}"
        )

    kernel_lean = repo / "template" / "skills" / "cae-axioms" / "lean" / "KernelMetaAudit.lean"
    if not kernel_lean.is_file():
        issues.append("缺少零学科纯形式元逻辑审计内核: template/skills/cae-axioms/lean/KernelMetaAudit.lean")
    else:
        ka_txt = kernel_lean.read_text(encoding="utf-8-sig")
        for token in ("Kernel.Environment.replay", "Lean.collectAxioms"):
            if token not in ka_txt:
                issues.append(f"KernelMetaAudit.lean 缺少关键内核审计调用: {token}")

    meta_py = repo / "runtime" / "axioms" / "meta_audit.py"
    if not meta_py.is_file() or '"4.36.0"' not in meta_py.read_text(encoding="utf-8-sig"):
        issues.append("runtime/axioms/meta_audit.py 缺少固定版本 Lean 4.36.0 锁定常量")

    exe_name = "lean.exe" if os.name == "nt" else "lean"
    has_host_lean = (
        (Path.home() / ".elan" / "toolchains" / "leanprover--lean4---v4.36.0" / "bin" / exe_name).is_file()
        or bool(shutil.which("lean"))
        or (Path.home() / ".elan" / "bin" / exe_name).is_file()
    )
    lean_verified = False
    fixture_case_count = 0
    if not has_host_lean:
        issues.append("宿主未安装固定版本 Lean 4.36.0，无法完成规范 4 要求的真实内核重放")
    else:
        vproc, verr = _run_checked_subprocess([sys.executable, "-B", "-X", "utf8", str(cli), "verify"], repo, 120)
        if vproc is None:
            issues.append(f"cae_axioms.py verify 异常: {verr}")
        elif vproc.returncode != 0:
            issues.append(f"cae_axioms.py verify 失败 (rc={vproc.returncode}): {(vproc.stdout + vproc.stderr).strip()[:200]}")
        else:
            try:
                vjson = json.loads(vproc.stdout)
                if (
                    not isinstance(vjson, dict)
                    or vjson.get("ok") is not True
                    or vjson.get("auditor_self_check") is not True
                    or not _is_exact_lean_436_version(vjson.get("lean_version"))
                ):
                    issues.append(f"cae_axioms.py verify 结果未达标: {str(vjson)[:200]}")
            except ValueError as exc:
                issues.append(f"cae_axioms.py verify 输出非合法 JSON: {exc}")

        lproc, lerr = _run_checked_subprocess(
            [sys.executable, "-B", "-X", "utf8", str(cli), "audit-lean", "--run-lean"], repo, 240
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
                    ver_str = lres.get("lean_version") if isinstance(lres.get("lean_version"), str) else ""
                    tot = lres.get("total_cases")
                    pas = lres.get("passed_cases")
                    case_issues = _check_h1_fixture_cases(repo, lres.get("cases"))
                    issues.extend(case_issues)
                    if (
                        lres.get("ok") is not True
                        or not _is_exact_lean_436_version(ver_str)
                        or type(tot) is not int
                        or tot != len(_H1_CASE_IDS)
                        or type(pas) is not int
                        or pas != tot
                        or lres.get("anonymize_roundtrip_ok") is not True
                        or lres.get("forged_olean_blocked") is not True
                        or lres.get("failures") != []
                    ):
                        issues.append(f"Lean 4.36.0 夹具套件或隔离重编核验未达标: {str(lres)[:240]}")
                    elif not case_issues:
                        fixture_case_count = tot
                        lean_verified = True

    return {
        "ok": (not issues) and lean_verified,
        "issues": issues,
        "lean_kernel_replayed": lean_verified,
        "fixture_case_count": fixture_case_count,
    }


_H1_CASE_IDS = frozenset({
    "atk_01_subtype", "atk_02_psigma", "atk_03_plift", "atk_04_indexed_inductive",
    "atk_05_typeclass_decidable", "atk_06_sort_zero_proof", "atk_07_cmd_eval", "atk_08_cmd_macro",
    "atk_09_tactic_run_tac", "atk_10_tactic_by_elab", "atk_11_term_set_option",
    "atk_12_degenerate_singleton", "atk_13_degenerate_relation", "atk_14_inline_neg_gamma",
    "atk_15_inline_phi", "atk_16_extra_axiom", "atk_17_cmd_cap_overflow", "atk_18_bundled_delta_def",
    "pos_01_proved", "pos_02_independent_strict_delta", "pos_03_independent_equiv_delta",
    "pos_04_premises_inconsistent", "pos_05_anonymize_init_guard",
})


def _check_h1_fixture_cases(repo: Path, cases: object) -> list[str]:
    """清单与重放结果分别核对固定的 H1 名单，再按 case_id 逐项比对。"""
    issues: list[str] = []

    def index(rows: object, source: str) -> dict[str, dict[str, Any]]:
        by_id: dict[str, dict[str, Any]] = {}
        if not isinstance(rows, list):
            issues.append(f"{source} 的 cases 必须为列表")
            return by_id
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or not isinstance(row.get("case_id"), str):
                issues.append(f"{source} 的 cases[{i}] 缺少合法 case_id")
                continue
            cid = row["case_id"]
            if cid in by_id:
                issues.append(f"{source} 重复 case_id [{cid}]")
                continue
            by_id[cid] = row
        missing = sorted(_H1_CASE_IDS - by_id.keys())
        extra = sorted(by_id.keys() - _H1_CASE_IDS)
        if missing or extra:
            issues.append(f"{source} 的 H1 夹具 ID 不符，缺少 {missing}，未登记 {extra}")
        return by_id

    actual = index(cases, "audit-lean --run-lean")
    rel = "tests/fixtures/axioms/manifest.json"
    try:
        manifest = json.loads((repo / rel).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        issues.append(f"无法读取或解析 {rel} ({type(exc).__name__})")
        return issues
    expected = index(manifest.get("cases") if isinstance(manifest, dict) else None, rel)
    for cid in sorted(expected.keys() & actual.keys()):
        row, result = expected[cid], actual[cid]
        if result.get("ok") is not True:
            issues.append(f"H1 夹具 [{cid}] 的 ok 必须为 true")
        if (
            type(row.get("expected_rejection")) is not bool
            or type(result.get("rejected")) is not bool
            or result["rejected"] is not row["expected_rejection"]
        ):
            issues.append(f"H1 夹具 [{cid}] 的 rejected 与 expected_rejection 不符")
        for field, expected_field in (
            ("rejection_code", "rejection_code"),
            ("claim_status", "expected_claim_status"),
            ("delta_status", "expected_delta_status"),
        ):
            expected_value = row.get(expected_field)
            if field == "claim_status" and row.get("expected_rejection") is True and expected_value == "REJECTED":
                expected_value = "LOCK_BROKEN"
            if field not in result or expected_field not in row or result[field] != expected_value:
                issues.append(f"H1 夹具 [{cid}] 的 {field} 缺失或与清单不符")
        for field, forbidden_key in (
            ("claim_status", "forbidden_claim_statuses"),
            ("delta_status", "forbidden_delta_statuses"),
        ):
            forbidden = row.get(forbidden_key)
            if not isinstance(forbidden, list):
                issues.append(f"H1 夹具 [{cid}] 的 {forbidden_key} 必须为列表")
            elif result.get(field) in forbidden:
                issues.append(f"H1 夹具 [{cid}] 的 {field} 命中 {forbidden_key}")
    return issues


def _check_terminology_and_retired_residue(repo: Path) -> dict[str, Any]:
    """核查已删除旧模块、旧 HTML 资产与已废止错开参考简称零残留（移除机械 65 禁用词八股误杀）。"""
    issues: list[str] = []
    skip_retired_files = {
        "CHANGELOG.md",
        "CHARTER.md",
        "runtime/axioms/cae_axioms.py",
        "runtime/l3_meta/charter_check.py",
        "runtime/l3_meta/deploy.py",
        "runtime/l3_meta/render.py",
        "runtime/l3_meta/legacy_v7_hashes.json",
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

        if rel == "CHANGELOG.md":
            m_hist = hist_changelog_re.search(txt)
            active_changelog = txt[: m_hist.start()] if m_hist else txt
            for word in _STAGGERED_C0_BANNED:
                if word in active_changelog:
                    issues.append(f"废止术语残留 [{rel} 现役节]: 命中 '{word}'")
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
                    issues.append(f"废止术语残留 [{rel} 非左栏反例区]: 命中 '{word}'")
        elif rel != "runtime/l3_meta/charter_check.py" and not rel.startswith("tests/"):
            for word in _STAGGERED_C0_BANNED:
                if word in txt:
                    issues.append(f"废止术语残留 [{rel}]: 命中 '{word}'")

        if rel not in skip_retired_files and not rel.startswith("tests/"):
            low_txt = txt.lower()
            for tok in _RETIRED_TOKENS:
                if tok.lower() in low_txt:
                    issues.append(f"退役资产残留 [{rel}]: 命中 '{tok}'")
            if f.name == "NOTICE" and "cae-harness" in low_txt:
                issues.append(f"退役资产残留 [{rel}]: 命中旧项目名 'cae-harness'")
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
    fence_ch = ""
    fence_n = 0
    for line in txt.splitlines():
        stripped = line.lstrip(" ")
        if len(line) - len(stripped) <= 3 and stripped.startswith(("```", "~~~")):
            ch = stripped[0]
            run_len = len(stripped) - len(stripped.lstrip(ch))
            if not in_fence:
                if ch == "~" or "`" not in stripped[run_len:]:
                    in_fence = True
                    fence_ch = ch
                    fence_n = run_len
                    continue
            elif ch == fence_ch and run_len >= fence_n and not stripped[run_len:].strip():
                in_fence = False
                continue
        if in_fence:
            continue
        parsed_h = core.extract_atx_heading(line)
        if parsed_h is not None and parsed_h[1]:
            base = _gfm_heading_slug(parsed_h[1])
            slug = base
            k = 1
            while slug in slugs:
                slug = f"{base}-{k}"
                k += 1
            slugs.add(slug)
        for am in re.finditer(r'<a\s+[^>]*?(?:id|name)="([^"]+)"', line):
            slugs.add(am.group(1).strip().lower())
    return slugs


def _local_tag_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _check_docs_links_and_svgs(repo: Path) -> dict[str, Any]:
    """校验 AGENTS.md 字节预算、全仓 Markdown 相对文件与锚点零断链，以及双域确定性静态 SVG 规范。"""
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
        "axiom-machine-panorama.svg",
        "runtime-architecture-panorama.svg",
    )
    found_panoramas: list[str] = []
    for pname in expected_panoramas:
        pfile = assets_dir / pname
        if not pfile.is_file():
            issues.append(f"缺少双域确定性静态全貌 SVG: docs/assets/{pname}")
        else:
            found_panoramas.append(pname)

    if assets_dir.is_dir() and (repo / "CHARTER.md").is_file():
        extras = sorted(
            f.name for f in assets_dir.iterdir()
            if f.is_file() and f.name not in expected_panoramas
        )
        if extras:
            issues.append(f"docs/assets/ 仅允许存放两份静态全景 SVG，检出冗余或已退役资产: {extras}")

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
                ltag = _local_tag_name(elem.tag).lower()
                if ltag in ("script", "foreignobject", "iframe"):
                    issues.append(f"SVG 禁止包含可执行或外部嵌入标签 <{ltag}> [{rel}]")
                for attr_k, attr_v in elem.attrib.items():
                    ak_low = _local_tag_name(attr_k).lower()
                    av_str = str(attr_v).strip().lower()
                    if ak_low.startswith("on"):
                        issues.append(f"SVG 禁止包含内联事件属性 {attr_k} [{rel}]")
                    if ak_low in ("href", "src") and av_str.startswith(("http://", "https://", "javascript:", "data:text/html")):
                        issues.append(f"SVG 禁止包含外链或脚本协议引用 ({attr_k}={attr_v!r}) [{rel}]")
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
    """以顶层 VERSION 为唯一单源基准核对 plugin.json（仅限官方公开字段）、CITATION.cff、CHANGELOG.md 与 asset-licenses.json。"""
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

    repo_ver = ""
    try:
        repo_ver = core.read_repo_version(repo)
    except (OSError, ValueError) as exc:
        issues.append(f"顶层 VERSION 单源读取失败: {exc}")

    plugin_path = repo / "template" / "user-guard" / "plugin.json"
    plugin_ver = ""
    if not plugin_path.is_file():
        issues.append("缺少 template/user-guard/plugin.json")
    else:
        try:
            plugin_obj = json.loads(plugin_path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            issues.append(f"template/user-guard/plugin.json 非合法 JSON: {exc}")
            plugin_obj = {}
        if not isinstance(plugin_obj, dict):
            issues.append("template/user-guard/plugin.json 顶层必须为 JSON 对象")
            plugin_obj = {}
        else:
            extra_keys = sorted(set(plugin_obj.keys()) - ALLOWED_PLUGIN_JSON_KEYS)
            if extra_keys:
                issues.append(f"template/user-guard/plugin.json 含非官方顶层字段: {extra_keys}")
            plugin_ver = str(plugin_obj.get("version") or "").strip()
            if repo_ver and plugin_ver != repo_ver:
                issues.append(f"template/user-guard/plugin.json 版本 ({plugin_ver}) 与 VERSION ({repo_ver}) 不一致")
            p_desc = plugin_obj.get("description")
            if isinstance(p_desc, str) and len(p_desc) > 160:
                issues.append(f"template/user-guard/plugin.json description 超过 160 字符上限: {len(p_desc)}")
            p_prompts = plugin_obj.get("suggestedPrompts")
            if p_prompts is not None and (not isinstance(p_prompts, list) or len(p_prompts) > 3):
                issues.append("template/user-guard/plugin.json suggestedPrompts 须为不超过 3 项的列表")

    target_ver = repo_ver or plugin_ver
    changelog_path = repo / "CHANGELOG.md"
    citation_path = repo / "CITATION.cff"
    if not changelog_path.is_file():
        issues.append("缺少 CHANGELOG.md")
    else:
        changelog = changelog_path.read_text(encoding="utf-8-sig")
        first_ver_m = re.search(r"(?m)^##\s+\[([^\]]+)\]", changelog)
        if not first_ver_m or (target_ver and first_ver_m.group(1) != target_ver):
            found_ver = first_ver_m.group(1) if first_ver_m else "无"
            issues.append(f"CHANGELOG.md 最新版本节 ({found_ver}) 与 VERSION ({target_ver}) 不一致")

    if not citation_path.is_file():
        issues.append("缺少 CITATION.cff")
    else:
        citation = citation_path.read_text(encoding="utf-8-sig")
        if target_ver and not re.search(rf'(?m)^version:\s*"{re.escape(target_ver)}"\s*$', citation):
            issues.append(f"CITATION.cff 版本号与 VERSION ({target_ver}) 不一致")

    al_path = repo / "asset-licenses.json"
    if not al_path.is_file():
        issues.append("缺少 asset-licenses.json")
    else:
        al = json.loads(al_path.read_text(encoding="utf-8-sig"))
        src_exts = {ext.lower() for ext in al.get("source_extensions") or []}
        unexpected_src_exts = sorted(src_exts - _ALLOWED_SOURCE_EXTS)
        if unexpected_src_exts:
            issues.append(f"asset-licenses.json source_extensions 含非源码扩展名: {unexpected_src_exts}")
        listed = set(al.get("project_files") or [])
        actual_non_src: set[str] = set()
        for p in repo.rglob("*"):
            if not p.is_file():
                continue
            if is_in_ignored_dir(p.relative_to(repo).parts, active_ignore):
                continue
            if p.suffix.lower() in src_exts:
                continue
            actual_non_src.add(p.relative_to(repo).as_posix())

        excluded_map = al.get("excluded_from_project_license", {})
        if not isinstance(excluded_map, dict):
            issues.append("asset-licenses.json 的 excluded_from_project_license 必须为 JSON 对象")
        else:
            for rel_path, meta in sorted(excluded_map.items()):
                if not isinstance(meta, dict):
                    issues.append(f"asset-licenses.json 排除项 [{rel_path}] 必须为含 sha256 的 JSON 对象")
                    continue
                expected_sha = meta.get("sha256")
                if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
                    issues.append(f"asset-licenses.json 排除项 [{rel_path}] 的 sha256 缺失或非 64 位小写十六进制字符串")
                    continue
                if rel_path not in actual_non_src:
                    issues.append(f"asset-licenses.json 排除项 [{rel_path}] 不存在或不属于受管非源码文件")
                    continue
                try:
                    actual_sha = hashlib.sha256((repo / rel_path).read_bytes()).hexdigest()
                except OSError as exc:
                    issues.append(f"asset-licenses.json 排除项 [{rel_path}] 无法读取以核对 sha256 ({type(exc).__name__})")
                    continue
                if actual_sha != expected_sha:
                    issues.append(
                        f"asset-licenses.json 摘要不一致 [{rel_path}]: 声明 {expected_sha[:12]} != 实测 {actual_sha[:12]}"
                    )
                else:
                    listed.add(rel_path)

        missing = sorted(actual_non_src - listed)
        stale = sorted(listed - actual_non_src)
        if missing:
            issues.append(f"asset-licenses.json 漏登非源码文件: {missing}")
        if stale:
            issues.append(f"asset-licenses.json 含已不存在的废项: {stale}")

    tpl_dir = repo / "template"
    if tpl_dir.is_dir():
        stray_locals = [
            p.relative_to(repo).as_posix()
            for p in tpl_dir.rglob("fleet_profile.local.json")
        ]
        if stray_locals:
            issues.append(f"template/ 下禁止保留私有覆盖文件: {stray_locals}")
    return {"ok": not issues, "version": target_ver, "issues": issues}


def _check_privacy_and_redaction(repo: Path) -> dict[str, Any]:
    """扫描全仓受管模板、源码、夹具与文档，确保零宿主机真实用户名绝对路径或密钥凭据泄漏。"""
    issues: list[str] = []
    skip_rel_paths = {
        "tests/test_repo_hygiene.py",
        "tests/test_history.py",
        "tests/test_l1_continuity.py",
        "tests/test_l2_interop.py",
        "tests/fixtures/history/state_attacks.json",
        "tests/fixtures/l1/wire_attacks.json",
        "tests/fixtures/l2/stream_and_r6_attacks.json",
        "tests/fixtures/l3/deploy_and_render_attacks.json",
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
    """执行 CHARTER.md 规定的全部八项单向总控规范程序化核验。"""
    repo = repo.resolve()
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
        "schema": "cae_charter_audit_v2",
        "ok": len(failed) == 0,
        "passed_count": len(checks) - len(failed),
        "total_count": len(checks),
        "failed_checks": failed,
        "checks": checks,
    }

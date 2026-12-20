#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受控术语词表核验、文稿前提核对、课题活档案审计与 Lean 4.36.0 内核重放统一入口。"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent
if (REPO_ROOT / "runtime" / "l0_core" / "core.py").is_file():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
elif str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    from runtime.l0_core import core
    from runtime.axioms import lexicon_engine, panorama, sequent_engine
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]
    import lexicon_engine  # type: ignore[no-redef]
    import panorama  # type: ignore[no-redef]
    import sequent_engine  # type: ignore[no-redef]

core.ensure_utf8_stdio()

PINNED_LEAN_VERSION = "4.36.0"
_LEAN_VERSION_EXTRACT_RE = re.compile(
    r"^Lean\s*\(\s*version\s+([0-9]+(?:\.[0-9]+)+(?:-[A-Za-z0-9._-]+)?)(?=[,\s)])"
)


def detect_upstream_repo_root() -> Path | None:
    """定位上游配置仓库根目录（优先脚本所属源码树，其次当前工作目录及其上级祖先目录，均经安全路径校验）。"""
    candidates: list[Path] = [REPO_ROOT]
    seen: set[Path] = {REPO_ROOT}
    try:
        cwd = Path.cwd().resolve()
        for anc in (cwd, *cwd.parents):
            if anc not in seen:
                seen.add(anc)
                candidates.append(anc)
    except OSError:
        pass
    for cand in candidates:
        if not core.is_safe_local_path(cand):
            continue
        if (
            (cand / "CHARTER.md").is_file()
            and (cand / "template" / "skills" / "cae-axioms" / "lexicon" / "concepts.jsonl").is_file()
        ):
            return cand
    return None


def default_skill_root() -> Path:
    """自动识别运行在仓库源码树还是已分发客户端技能目录。"""
    if (SCRIPT_DIR.parent / "lexicon" / "concepts.jsonl").is_file():
        return SCRIPT_DIR.parent
    tpl = REPO_ROOT / "template" / "skills" / "cae-axioms"
    if (tpl / "lexicon" / "concepts.jsonl").is_file():
        return tpl
    return SCRIPT_DIR.parent


def _fallback_panorama_temp_dir() -> Path:
    """为仓外默认全貌导出构造私有临时子目录（POSIX 下按 UID 隔离并核验 0o700 权限与归属）。"""
    subdir_name = f"cae-axioms-{os.getuid()}" if hasattr(os, "getuid") else "cae-axioms"
    tdir = Path(tempfile.gettempdir()) / subdir_name
    if core.is_reparse_or_link(tdir):
        raise ValueError(f"临时全貌输出目录不可为符号链接或重解析点: {tdir}")
    if not tdir.exists():
        tdir.mkdir(parents=True, mode=0o700, exist_ok=True)
        if os.name != "nt":
            os.chmod(tdir, 0o700)
    if os.name != "nt" and hasattr(os, "getuid"):
        st = tdir.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            raise ValueError(f"临时全貌输出目录类型或归属不安全: {tdir}")
        if (st.st_mode & 0o077) != 0 and not core._is_posix_drvfs_path(tdir):
            raise ValueError(f"临时全貌输出目录权限过宽: {tdir}")
    return tdir


def default_panorama_output() -> Path:
    """仓库源码树或上游仓库工作目录默认输出至 docs/assets/axiom-machine-panorama.html，其余环境输出至隔离临时子目录。"""
    upstream = detect_upstream_repo_root()
    if upstream is not None:
        return upstream / "docs" / "assets" / "axiom-machine-panorama.html"
    return _fallback_panorama_temp_dir() / "axiom-machine-panorama.html"


def default_panorama_svg_output() -> Path:
    """仓库源码树或上游仓库工作目录默认输出至 docs/assets/axiom-machine-panorama.svg，其余环境输出至隔离临时子目录。"""
    upstream = detect_upstream_repo_root()
    if upstream is not None:
        return upstream / "docs" / "assets" / "axiom-machine-panorama.svg"
    return _fallback_panorama_temp_dir() / "axiom-machine-panorama.svg"


def find_lean_executable(explicit: str = "") -> str | None:
    """优先定位本机固定版本 Lean 4.36.0 可执行文件，避免触发工具链自动下载。"""
    if explicit:
        p = Path(explicit).expanduser()
        return str(p) if p.is_file() else shutil.which(explicit)
    exe_name = "lean.exe" if os.name == "nt" else "lean"
    pinned = Path.home() / ".elan" / "toolchains" / "leanprover--lean4---v4.36.0" / "bin" / exe_name
    if pinned.is_file():
        return str(pinned)
    on_path = shutil.which("lean")
    if on_path:
        return on_path
    fallback = Path.home() / ".elan" / "bin" / exe_name
    return str(fallback) if fallback.is_file() else None


def _is_exact_pinned_lean_version(ver_line: str) -> bool:
    """精确提取 Lean 版本号并校验与固定版本 4.36.0 完全一致（拒绝 4.36.0-rc1、4.36.0.1、14.36.0）。"""
    m = _LEAN_VERSION_EXTRACT_RE.search(ver_line or "")
    if not m:
        return False
    return m.group(1) == PINNED_LEAN_VERSION


_ALLOWED_LEAN_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
_BUILTIN_LEAN_MODULES: tuple[str, ...] = ("CoreSignatures", "GeneratedLexicon", "CaseWitnesses")
_BUILTIN_LEAN_AUDIT_CACHE: dict[tuple[object, ...], dict[str, Any]] = {}
_BUILTIN_LEAN_AUDIT_CACHE_MAX = 2
_LEAN_MOD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FORBIDDEN_KERNEL_DECL_KEYS: tuple[str, ...] = (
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
)


def _is_str_list(val: Any) -> bool:
    return isinstance(val, list) and all(isinstance(x, str) for x in val)


def _allowed_imports_for_module(mname: str) -> set[str]:
    if mname == "CoreSignatures":
        return {"Init"}
    if mname == "GeneratedLexicon":
        return {"Init", "CoreSignatures"}
    if mname == "CaseWitnesses":
        return {"Init", "CoreSignatures", "GeneratedLexicon"}
    return {"Init", "CoreSignatures", "GeneratedLexicon", "CaseWitnesses"}


def _validate_kernel_audit_report(
    audit_json: Any,
    *,
    expected_modules: tuple[str, ...] = _BUILTIN_LEAN_MODULES,
) -> tuple[bool, str]:
    """严格校验 KernelAudit.lean 输出的完整 JSON 结构、允许公理集、零禁止声明数组与多模块一致通过状态。"""
    if not isinstance(audit_json, dict):
        return False, "KernelAudit 输出根节点必须为 JSON 对象"
    if audit_json.get("mode") != "audit-batch":
        return False, f"KernelAudit 模式不匹配: {audit_json.get('mode')!r}"
    if audit_json.get("ok") is not True:
        return False, "KernelAudit 顶层 ok 非布尔真值"
    modules = audit_json.get("modules")
    expected_set = set(expected_modules)
    if not isinstance(modules, list) or len(modules) != len(expected_modules):
        return False, f"KernelAudit modules 必须精确包含 {list(expected_modules)} 共 {len(expected_modules)} 项"
    seen_mods: set[str] = set()
    for mod in modules:
        if not isinstance(mod, dict):
            return False, "KernelAudit 模块项必须为 JSON 对象"
        if mod.get("mode") != "audit":
            return False, f"KernelAudit 模块项 mode 异常: {mod.get('mode')!r}"
        mname = mod.get("module")
        if mname not in expected_set or mname in seen_mods:
            return False, f"KernelAudit 模块名异常或重复: {mname!r}"
        seen_mods.add(mname)
        if mod.get("ok") is not True:
            return False, f"模块 {mname} 审计未通过"
        if mod.get("replay_ok") is not True:
            return False, f"模块 {mname} 内核重放未通过"
        if mod.get("replay_error") != "":
            return False, f"模块 {mname} replay_error 非空: {mod.get('replay_error')!r}"
        if mod.get("imports_match") is not True or mod.get("imports_allowed") is not True:
            return False, f"模块 {mname} 导入校验未通过"

        header_errors = mod.get("header_errors")
        if not _is_str_list(header_errors) or len(header_errors) != 0:
            return False, f"模块 {mname} 存在头部解析错误: {header_errors!r}"
        header_imports = mod.get("header_imports")
        module_imports = mod.get("module_imports")
        if not _is_str_list(header_imports) or not _is_str_list(module_imports):
            return False, f"模块 {mname} 导入列表字段缺失或类型非法"
        allowed_imps = _allowed_imports_for_module(mname)
        if set(header_imports) != set(module_imports) or not set(module_imports).issubset(allowed_imps):
            return False, f"模块 {mname} 导入列表与允许白名单不一致: header={header_imports!r}, module={module_imports!r}"

        for empty_key in _FORBIDDEN_KERNEL_DECL_KEYS:
            if empty_key not in mod:
                return False, f"模块 {mname} 缺少必审声明字段 {empty_key}"
            val = mod.get(empty_key)
            if not _is_str_list(val) or len(val) != 0:
                return False, f"模块 {mname} 存在禁止声明 {empty_key}: {val!r}"

        all_axioms = mod.get("all_axioms")
        if not _is_str_list(all_axioms) or not set(all_axioms).issubset(_ALLOWED_LEAN_AXIOMS):
            return False, f"模块 {mname} 引入未允许公理: {all_axioms!r}"

        decl_used = mod.get("decl_used_constants")
        if not isinstance(decl_used, dict) or not all(
            isinstance(k, str) and _is_str_list(v) for k, v in decl_used.items()
        ):
            return False, f"模块 {mname} 缺少或损坏 decl_used_constants 映射"
        if "decl_used_arith_carriers" in mod:
            arith_map = mod.get("decl_used_arith_carriers")
            if not isinstance(arith_map, dict) or not all(
                isinstance(k, str) and _is_str_list(v) for k, v in arith_map.items()
            ):
                return False, f"模块 {mname} 的 decl_used_arith_carriers 映射类型非法"
        if "unreferenced_prop_fields" in mod and not _is_str_list(mod.get("unreferenced_prop_fields")):
            return False, f"模块 {mname} 的 unreferenced_prop_fields 字段类型非法"

        const_count = mod.get("constant_count")
        thm_count = mod.get("theorem_count")
        thms = mod.get("theorem_names")
        if not isinstance(const_count, int) or isinstance(const_count, bool) or const_count < 0:
            return False, f"模块 {mname} constant_count 非法: {const_count!r}"
        if not isinstance(thm_count, int) or isinstance(thm_count, bool) or thm_count < 0:
            return False, f"模块 {mname} theorem_count 非法: {thm_count!r}"
        if not _is_str_list(thms) or len(thms) != thm_count or len(set(thms)) != len(thms):
            return False, f"模块 {mname} theorem_names 与 theorem_count 不一致或存在重复"

        inductives = mod.get("inductives")
        nonempty_targets = mod.get("nonempty_targets")
        if not _is_str_list(inductives) or not _is_str_list(nonempty_targets):
            return False, f"模块 {mname} inductives 或 nonempty_targets 类型非法"
        thm_set = set(thms)
        induct_set = set(inductives)
        covered_inducts: set[str] = set()
        for entry in nonempty_targets:
            if ":" not in entry:
                return False, f"模块 {mname} nonempty_targets 条目格式非法: {entry!r}"
            tgt, witness_thm = entry.split(":", 1)
            if not tgt or not witness_thm:
                return False, f"模块 {mname} nonempty_targets 条目缺少目标或见证定理名: {entry!r}"
            if witness_thm not in thm_set:
                return False, f"模块 {mname} nonempty_targets 引用不存在的公开定理: {entry!r}"
            if tgt in induct_set:
                covered_inducts.add(tgt)
        missing_inducts = [ind for ind in inductives if ind not in covered_inducts]
        if missing_inducts:
            return False, f"模块 {mname} 存在缺少 Nonempty 见证的归纳或结构体类型: {missing_inducts!r}"
    if seen_mods != expected_set:
        return False, f"KernelAudit 缺少预期模块: expected={sorted(expected_set)}, seen={sorted(seen_mods)}"
    return True, ""


def _run_lean_subprocess(
    cmd: list[str],
    *,
    timeout: int,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str] | None, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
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
        return None, f"Lean 子进程执行超时 ({timeout}s)"
    except OSError as exc:
        return None, f"Lean 子进程启动失败: {exc}"


def run_lean_kernel_audit(
    lean_dir: Path,
    lexicon_dir: Path,
    *,
    run_lean: bool = False,
    lean_cmd: str = "",
    extra_targets: list[tuple[str, Path]] | None = None,
) -> dict[str, Any]:
    """核验单源生成的 GeneratedLexicon.lean 一致性，并在启用 --run-lean 时执行 Lean 4.36.0 三内置模块及可选外部目标模块内核重放。"""
    core_file = lean_dir / "CoreSignatures.lean"
    gen_file = lean_dir / "GeneratedLexicon.lean"
    wit_file = lean_dir / "CaseWitnesses.lean"
    audit_file = lean_dir / "KernelAudit.lean"

    if not core.is_safe_local_path(lean_dir):
        return {"ok": False, "error": f"内置 Lean 目录路径不安全: {lean_dir}"}
    for req in (core_file, gen_file, wit_file, audit_file):
        if not core.is_safe_local_path(req):
            return {"ok": False, "error": f"内置 Lean 文件路径不安全: {req}"}
        if not core.win_fs_path(req).is_file():
            return {"ok": False, "error": f"缺少必要 Lean 文件: {req}"}

    norm_extras: list[tuple[str, Path]] = []
    seen_extra_lower: set[str] = {m.lower() for m in (*_BUILTIN_LEAN_MODULES, "KernelAudit")}
    for mod_name, fpath in (extra_targets or []):
        mclean = str(mod_name).strip()
        if not _LEAN_MOD_NAME_RE.match(mclean):
            return {"ok": False, "error": f"外部目标模块名非法: {mod_name!r}"}
        if mclean.lower() in seen_extra_lower:
            return {"ok": False, "error": f"外部目标模块名与内置或保留审计模块冲突: {mclean!r}"}
        if not core.is_safe_local_path(fpath):
            return {"ok": False, "error": f"外部目标 Lean 文件路径不安全: {fpath}"}
        if not core.win_fs_path(fpath).is_file():
            return {"ok": False, "error": f"外部目标 Lean 文件不存在: {fpath}"}
        seen_extra_lower.add(mclean.lower())
        norm_extras.append((mclean, fpath))

    try:
        expected_gen = lexicon_engine.render_generated_lean(lexicon_dir)
        actual_gen = core.read_bounded_bytes(gen_file, 16 * 1024 * 1024).decode("utf-8-sig")
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return {"ok": False, "error": f"读取或校验单源导出失败: {exc}"}
    if actual_gen.replace("\r\n", "\n") != expected_gen.replace("\r\n", "\n"):
        return {
            "ok": False,
            "error": "GeneratedLexicon.lean 与 concepts.jsonl 单源导出内容不一致，请先运行 export-lean 更新。",
        }

    if not run_lean:
        return {
            "ok": True,
            "mode": "static-consistency-only",
            "generated_synced": True,
            "lean_executed": False,
            "target_modules": [*_BUILTIN_LEAN_MODULES, *(m for m, _ in norm_extras)],
        }

    lean_exe = find_lean_executable(lean_cmd)
    if not lean_exe:
        return {"ok": False, "error": f"未找到 Lean {PINNED_LEAN_VERSION} 编译器，请安装或通过 --lean-cmd 指定路径。"}

    ver_proc, ver_err = _run_lean_subprocess([lean_exe, "--version"], timeout=30)
    if ver_proc is None:
        return {
            "ok": False,
            "error": f"查询 Lean 版本失败: {ver_err}",
            "lean_executable": lean_exe,
            "generated_synced": True,
            "lean_executed": False,
        }
    ver_line = ver_proc.stdout.strip().splitlines()[0] if ver_proc.stdout.strip() else ""
    if ver_proc.returncode != 0 or not _is_exact_pinned_lean_version(ver_line):
        return {
            "ok": False,
            "error": f"Lean 版本不匹配：要求固定版本 {PINNED_LEAN_VERSION}，实际检测到 {ver_line or ver_proc.stderr.strip() or '未知版本'}",
            "lean_executable": lean_exe,
            "lean_version": ver_line,
            "generated_synced": True,
            "lean_executed": False,
        }
    lib_proc, lib_err = _run_lean_subprocess([lean_exe, "--print-libdir"], timeout=30)
    if lib_proc is None:
        return {"ok": False, "error": f"获取 Lean 标准库路径失败: {lib_err}", "lean_executable": lean_exe}
    if lib_proc.returncode != 0 or not lib_proc.stdout.strip():
        return {"ok": False, "error": f"获取 Lean 标准库路径失败: {lib_proc.stderr.strip()}"}
    libdir = lib_proc.stdout.strip()

    all_mod_names: tuple[str, ...] = (*_BUILTIN_LEAN_MODULES, *(m for m, _ in norm_extras))
    builtin_files: dict[str, Path] = {
        "CoreSignatures": core_file,
        "GeneratedLexicon": gen_file,
        "CaseWitnesses": wit_file,
    }
    try:
        audit_bytes = core.read_bounded_bytes(audit_file, 16 * 1024 * 1024)
        builtin_src_bytes = {
            bm: core.read_bounded_bytes(bf, 16 * 1024 * 1024)
            for bm, bf in builtin_files.items()
        }
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": f"读取内置 Lean 源码失败: {exc}"}

    cache_key: tuple[object, ...] = (
        id(_run_lean_subprocess),
        str(Path(lean_exe).resolve()),
        ver_line,
        libdir,
        hashlib.sha256(builtin_src_bytes["CoreSignatures"]).hexdigest(),
        hashlib.sha256(builtin_src_bytes["GeneratedLexicon"]).hexdigest(),
        hashlib.sha256(builtin_src_bytes["CaseWitnesses"]).hexdigest(),
        hashlib.sha256(audit_bytes).hexdigest(),
    )
    cached_builtin = _BUILTIN_LEAN_AUDIT_CACHE.get(cache_key)

    if cached_builtin is not None and not norm_extras:
        audit_returncode = 0
        audit_stderr = ""
        audit_json: Any = {
            "mode": "audit-batch",
            "ok": True,
            "modules": copy.deepcopy(cached_builtin["modules"]),
        }
    else:
        with tempfile.TemporaryDirectory(prefix="cae-axioms-lean-") as tmp:
            tmp_dir = Path(tmp)
            runner_dir = tmp_dir / "_runner"
            runner_dir.mkdir(parents=True, exist_ok=True)
            runner_audit = runner_dir / audit_file.name
            try:
                core.atomic_write_bytes(runner_audit, audit_bytes, reject_hardlink=True)
                for bm, bbytes in builtin_src_bytes.items():
                    core.atomic_write_bytes(tmp_dir / f"{bm}.lean", bbytes, reject_hardlink=True)
                if cached_builtin is not None:
                    for bm, obytes in cached_builtin["oleans"].items():
                        core.atomic_write_bytes(tmp_dir / f"{bm}.olean", obytes, reject_hardlink=True)
                for mod_name, fpath in norm_extras:
                    core.atomic_write_bytes(
                        tmp_dir / f"{mod_name}.lean",
                        core.read_bounded_bytes(fpath, 16 * 1024 * 1024),
                        reject_hardlink=True,
                    )
            except (ValueError, OSError) as exc:
                return {"ok": False, "error": f"安全复制 Lean 源码至隔离编译目录失败: {exc}"}

            env = dict(os.environ)
            lean_bin_dir = str(Path(lean_exe).resolve().parent)
            env["PATH"] = f"{lean_bin_dir}{os.pathsep}{env.get('PATH', '')}"
            env["LEAN_PATH"] = f"{tmp_dir}{os.pathsep}{libdir}"

            mods_to_build: tuple[str, ...] = (
                tuple(m for m, _ in norm_extras) if cached_builtin is not None else all_mod_names
            )
            for mod in mods_to_build:
                comp, comp_err = _run_lean_subprocess(
                    [lean_exe, "-o", str(tmp_dir / f"{mod}.olean"), str(tmp_dir / f"{mod}.lean")],
                    cwd=tmp_dir,
                    env=env,
                    timeout=120,
                )
                if comp is None:
                    return {"ok": False, "error": f"编译 {mod}.lean 异常: {comp_err}", "lean_executable": lean_exe}
                if comp.returncode != 0:
                    return {
                        "ok": False,
                        "error": f"编译 {mod}.lean 失败",
                        "returncode": comp.returncode,
                        "stdout": comp.stdout,
                        "stderr": comp.stderr,
                    }

            batch_args: list[str] = [
                lean_exe,
                "--run",
                str(runner_audit),
                "audit-batch",
            ]
            for mod in mods_to_build:
                batch_args.extend([mod, str(tmp_dir / f"{mod}.lean")])

            audit_proc, audit_err = _run_lean_subprocess(
                batch_args,
                cwd=tmp_dir,
                env=env,
                timeout=120,
            )
            if audit_proc is None:
                return {"ok": False, "error": f"执行 KernelAudit.lean 异常: {audit_err}", "lean_executable": lean_exe}
            try:
                raw_audit_json = json.loads(audit_proc.stdout.strip() or "{}")
            except ValueError:
                return {
                    "ok": False,
                    "error": "KernelAudit.lean 未返回合法 JSON",
                    "returncode": audit_proc.returncode,
                    "stdout": audit_proc.stdout,
                    "stderr": audit_proc.stderr,
                }

            if cached_builtin is not None:
                if (
                    isinstance(raw_audit_json, dict)
                    and raw_audit_json.get("mode") == "audit-batch"
                    and isinstance(raw_audit_json.get("modules"), list)
                ):
                    combined_mods = [*copy.deepcopy(cached_builtin["modules"]), *raw_audit_json["modules"]]
                    combined_ok = (raw_audit_json.get("ok") is True) and all(
                        isinstance(m, dict) and m.get("ok") is True for m in combined_mods
                    )
                    audit_json = {
                        "mode": "audit-batch",
                        "ok": combined_ok,
                        "modules": combined_mods,
                    }
                else:
                    audit_json = raw_audit_json
            else:
                audit_json = raw_audit_json
                if isinstance(audit_json, dict) and isinstance(audit_json.get("modules"), list):
                    by_mod = {
                        m.get("module"): m
                        for m in audit_json["modules"]
                        if isinstance(m, dict) and m.get("module") in _BUILTIN_LEAN_MODULES
                    }
                    if len(by_mod) == len(_BUILTIN_LEAN_MODULES):
                        ordered_builtins = [by_mod[bm] for bm in _BUILTIN_LEAN_MODULES]
                        b_ok, _ = _validate_kernel_audit_report(
                            {"mode": "audit-batch", "ok": True, "modules": ordered_builtins},
                            expected_modules=_BUILTIN_LEAN_MODULES,
                        )
                        if b_ok:
                            try:
                                olean_blobs = {
                                    bm: core.read_bounded_bytes(tmp_dir / f"{bm}.olean", 64 * 1024 * 1024)
                                    for bm in _BUILTIN_LEAN_MODULES
                                }
                                if len(_BUILTIN_LEAN_AUDIT_CACHE) >= _BUILTIN_LEAN_AUDIT_CACHE_MAX:
                                    _BUILTIN_LEAN_AUDIT_CACHE.pop(next(iter(_BUILTIN_LEAN_AUDIT_CACHE)))
                                _BUILTIN_LEAN_AUDIT_CACHE[cache_key] = {
                                    "oleans": olean_blobs,
                                    "modules": copy.deepcopy(ordered_builtins),
                                }
                            except (ValueError, OSError):
                                pass

            audit_returncode = audit_proc.returncode
            audit_stderr = audit_proc.stderr.strip()

    schema_ok, schema_err = _validate_kernel_audit_report(audit_json, expected_modules=all_mod_names)
    dep_align = (
        lexicon_engine.verify_lean_dependency_alignment(
            lexicon_dir,
            audit_json,
            lean_dir=lean_dir,
            extra_target_files=dict(norm_extras),
        )
        if schema_ok
        else {"ok": False, "checked_declarations": 0, "errors": [{"code": "SKIPPED_DUE_TO_SCHEMA_ERROR"}]}
    )
    ok = audit_returncode == 0 and schema_ok and bool(dep_align.get("ok"))
    out: dict[str, Any] = {
        "ok": ok,
        "lean_executable": lean_exe,
        "lean_version": ver_line,
        "generated_synced": True,
        "lean_executed": True,
        "target_modules": list(all_mod_names),
        "audit_returncode": audit_returncode,
        "kernel_report": audit_json,
        "dependency_alignment": dep_align,
        "stderr": audit_stderr,
    }
    if not schema_ok:
        out["error"] = schema_err
    elif not dep_align.get("ok"):
        out["error"] = f"词表与内核依赖一致性核验未通过: {dep_align.get('errors', [])[:3]}"
    return out


def main(argv: list[str] | None = None) -> int:
    root = default_skill_root()
    upstream = detect_upstream_repo_root()
    upstream_skill = (upstream / "template" / "skills" / "cae-axioms") if upstream is not None else root
    default_packs_dir = (
        (root / "cases" / "packs")
        if (root / "cases" / "packs").is_dir()
        else (upstream_skill / "cases" / "packs")
    )
    default_cases_out = (
        (root / "cases" / "cases.jsonl")
        if (root / "cases" / "packs").is_dir()
        else (upstream_skill / "cases" / "cases.jsonl")
    )
    default_col_dir = (upstream / "docs" / "axiom-column") if upstream is not None else (REPO_ROOT / "docs" / "axiom-column")
    col_skill_root = upstream_skill if upstream is not None else root

    parser = argparse.ArgumentParser(description="受控术语公理核验、课题活档案检查与 Lean 4.36.0 导出工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_verify = sub.add_parser("verify", help="核验受控词表结构摘要、无环偏序、封闭切分与逻辑案例库")
    p_verify.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_verify.add_argument("--cases", default="", help="可选指定 cases.jsonl 路径；留空时核验同级 cases/cases.jsonl")
    p_verify.add_argument("--lean-dir", default="", help="可选指定 Lean 目录；留空时核验同级 lean/")
    p_verify.add_argument("--lexicon-only", action="store_true", help="显式仅核验词表本身（跳过案例库与 Lean 定理核验）")

    p_cases = sub.add_parser("verify-cases", help="单独核验公理逻辑案例库的外键绑定、Lean 定理与无环性")
    p_cases.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_cases.add_argument("--cases", default=str(root / "cases" / "cases.jsonl"))
    p_cases.add_argument("--lean-dir", default=str(root / "lean"))

    p_exp = sub.add_parser("export-lean", help="单源导出或校验 GeneratedLexicon.lean")
    p_exp.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_exp.add_argument("--output", default=str(root / "lean" / "GeneratedLexicon.lean"))
    p_exp.add_argument("--check", action="store_true", help="仅核对输出文件是否与单源导出一致")

    p_exp_cases = sub.add_parser("export-cases", help="将 cases/packs/ 机制分册确定性编译或校验为 cases/cases.jsonl")
    p_exp_cases.add_argument("--packs-dir", default=str(default_packs_dir))
    p_exp_cases.add_argument("--output", default=str(default_cases_out))
    p_exp_cases.add_argument("--check", action="store_true", help="仅核对 cases.jsonl 是否与分册单源编译一致")

    p_col = sub.add_parser("verify-column", help="核验公理机器专栏文稿外键绑定、定理存在性、书面语规范与脱敏合规性")
    p_col.add_argument("--column-dir", default=str(default_col_dir))
    p_col.add_argument("--lexicon-dir", default=str(col_skill_root / "lexicon"))
    p_col.add_argument("--cases", default=str(col_skill_root / "cases" / "cases.jsonl"))
    p_col.add_argument("--lean-dir", default=str(col_skill_root / "lean"))
    p_col.add_argument("--denylist", default="", help="可选仓外私有脱敏黑名单 JSON 路径")

    p_ref = sub.add_parser("verify-references", help="确定性核验 references/01..04-*.md 反引号 Lean 声明、CID 引用、书面语规范与公开脱敏")
    p_ref.add_argument("--references-dir", default=str(root / "references"))
    p_ref.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_ref.add_argument("--lean-dir", default=str(root / "lean"))

    p_pano = sub.add_parser("export-panorama", help="单源导出或校验零外链离线公理机器全貌 HTML 与极简结构 SVG")
    p_pano.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_pano.add_argument("--cases", default="", help="可选指定 cases.jsonl 路径；留空时使用同级 cases/cases.jsonl")
    p_pano.add_argument("--lean-dir", default="", help="可选指定 Lean 目录；留空时使用同级 lean/")
    p_pano.add_argument("--output", default="", help="可选指定 HTML（或 .svg）输出路径；留空时同步导出或校验默认 HTML 与 SVG")
    p_pano.add_argument("--svg-output", default="", help="可选指定配套极简结构 SVG 输出路径")
    p_pano.add_argument("--check", action="store_true", help="仅核对输出全貌视图是否与单源导出完全一致")
    p_pano.add_argument("--include-local", action="store_true", help="导出本地视图时一并纳入同级 cases.local.jsonl（不可与 --check 联用）")

    p_slice = sub.add_parser("slice", help="按文本、逻辑形态、机制分册或消解轴抽取上游依赖子图与经联合核验的关联逻辑案例")
    p_slice.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_slice.add_argument("--cases", default="", help="可选指定 cases.jsonl 路径；留空时核验并检索同级 cases/cases.jsonl")
    p_slice.add_argument("--lean-dir", default="", help="可选指定 Lean 目录用于联检案例定理引用")
    p_slice.add_argument("--query", default="", help="检索文本或完整案例编号，使用分类条件时可留空或传 *")
    p_slice.add_argument("--kind", default="", help="按逻辑形态筛选（positive/counterexample/fallacy/paradox/carrier_erratum）")
    p_slice.add_argument("--pack", default="", help="按机制分册筛选（10 个受控 mechanism_pack 之一）")
    p_slice.add_argument("--axis", default="", help="按佯谬消解轴筛选（13 个受控 resolution_axis 之一）")
    p_slice.add_argument("--limit", type=int, default=10, help="最多返回的关联案例条数（默认 10）")

    p_doc = sub.add_parser("audit-doc", help="核对正文与配套 .lexlock.json")
    p_doc.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_doc.add_argument("--doc", required=True)
    p_doc.add_argument("--lexlock", default="")
    p_doc.add_argument("--render-table", action="store_true")

    p_anchors = sub.add_parser("audit-anchors", help="核验课题层 .cae/project_anchors.md 的元数据、四节结构与单源指针")
    p_anchors.add_argument("--file", required=True, help="目标 project_anchors.md 文件路径")
    p_anchors.add_argument("--repo-root", default="", help="可选课题仓库根目录（用于约束相对链接边界）")
    p_anchors.add_argument("--lexicon-dir", default=str(root / "lexicon"))

    p_lean = sub.add_parser("audit-lean", help="校验单源同步并可选执行 Lean 4.36.0 内核重放审计（支持外部目标模块）")
    p_lean.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_lean.add_argument("--lean-dir", default=str(root / "lean"))
    p_lean.add_argument("--run-lean", action="store_true")
    p_lean.add_argument("--lean-cmd", default="")
    p_lean.add_argument(
        "--target",
        action="append",
        default=[],
        help="可选外部课题 Lean 模块（格式 ModName=path/to/File.lean），可重复指定",
    )

    p_ir = sub.add_parser("check-ir", help="核验带类型相继式推导图 IR（端口 α-全等、前提赤字清算、降格相继式与声明有限模型求值）")
    p_ir.add_argument("--ir", default="", help="待审 typed_sequent_dag_ir_v1 JSON 文件路径")
    p_ir.add_argument("--project-root", default=".", help="课题项目根目录（用于解析相对 Lean 证明文件路径）")
    p_ir.add_argument("--lexicon-dir", default=str(root / "lexicon"))
    p_ir.add_argument("--lean-dir", default=str(root / "lean"))
    p_ir.add_argument("--run-lean", action="store_true", help="启用固定版本 Lean 4.36.0 与 KernelAudit.lean 核验对象级证明绑定")
    p_ir.add_argument("--lean-cmd", default="", help="可选显式指定 lean 4.36.0 可执行文件路径")
    p_ir.add_argument("--output-md", default="", help="可选将清算报告原子写入指定 Markdown 文件（禁止覆盖输入 IR）")
    p_ir.add_argument("--self-test", action="store_true", help="运行内置相继式规则、有限模型和核对包自测")

    p_pkt = sub.add_parser("export-packet", help="导出剥离内核判定与反例结果的净室翻译保真核对包")
    p_pkt.add_argument("--ir", required=True, help="待审 typed_sequent_dag_ir_v1 JSON 文件路径")
    p_pkt.add_argument("--project-root", default=".", help="课题项目根目录（用于安全读取 source_files）")
    p_pkt.add_argument("--output-dir", required=True, help="保真包输出目录（须为全新或空目录且不与项目根目录重叠）")

    args = parser.parse_args(argv)

    if args.cmd == "verify":
        lex_dir = Path(args.lexicon_dir)
        res = lexicon_engine.verify_lexicon(lex_dir)
        sibling_root = lex_dir.resolve().parent
        case_res: dict[str, Any] | None = None
        ref_res: dict[str, Any] | None = None
        if not args.lexicon_only:
            cases_path = Path(args.cases) if args.cases else (sibling_root / "cases" / "cases.jsonl")
            effective_lean_dir = Path(args.lean_dir) if args.lean_dir else (sibling_root / "lean")
            case_res = lexicon_engine.verify_cases(
                lex_dir,
                cases_path,
                lean_dir=effective_lean_dir,
            )
            refs_dir = sibling_root / "references"
            if refs_dir.is_dir():
                ref_res = lexicon_engine.verify_reference_manuals(
                    refs_dir,
                    lex_dir,
                    effective_lean_dir,
                )
            else:
                ref_res = {
                    "ok": False,
                    "file_count": 0,
                    "files": [],
                    "checked_symbols": 0,
                    "errors": [{"code": "MISSING_REFERENCES_DIR", "path": str(refs_dir)}],
                }
        overall_ok = (
            bool(res["ok"])
            and (True if case_res is None else bool(case_res["ok"]))
            and (True if ref_res is None else bool(ref_res["ok"]))
        )
        summary: dict[str, Any] = {
            "ok": overall_ok,
            "mode": "lexicon-only" if args.lexicon_only else "full",
            "concept_count": res["concept_count"],
            "active_count": res["active_count"],
            "max_topo_depth": res.get("max_topo_depth", 0),
            "mutex_hypotheses_count": len(res.get("mutex_hypotheses", [])),
            "epistemic_gaps_count": len(res.get("epistemic_gaps", [])),
            "proven_non_entailments_count": len(res.get("proven_non_entailments", [])),
            "polysemy_terms": res["polysemy_terms"],
            "errors": res["errors"],
        }
        if case_res is not None:
            summary["case_count"] = case_res["case_count"]
            summary["baseline_case_count"] = case_res["baseline_case_count"]
            summary["local_case_count"] = case_res["local_case_count"]
            summary["cases_by_facet"] = case_res.get("by_facet", {})
            summary["cases_by_throughline"] = case_res.get("by_throughline", {})
            summary["cases_by_kind"] = case_res["by_kind"]
            summary["cases_by_pack"] = case_res.get("by_pack", {})
            summary["cases_by_axis"] = case_res.get("by_axis", {})
            summary["case_errors"] = case_res["errors"]
            summary["case_warnings"] = case_res["warnings"]
        if ref_res is not None:
            summary["reference_file_count"] = ref_res["file_count"]
            summary["reference_checked_symbols"] = ref_res["checked_symbols"]
            summary["reference_errors"] = ref_res["errors"]
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if overall_ok else 1

    if args.cmd == "verify-cases":
        lex_dir = Path(args.lexicon_dir)
        effective_lean_dir = Path(args.lean_dir) if args.lean_dir else (lex_dir.resolve().parent / "lean")
        res = lexicon_engine.verify_cases(
            lex_dir,
            Path(args.cases),
            lean_dir=effective_lean_dir,
        )
        summary = {
            "ok": res["ok"],
            "case_count": res["case_count"],
            "baseline_case_count": res["baseline_case_count"],
            "local_case_count": res["local_case_count"],
            "by_facet": res.get("by_facet", {}),
            "by_throughline": res.get("by_throughline", {}),
            "by_kind": res["by_kind"],
            "by_pack": res.get("by_pack", {}),
            "by_axis": res.get("by_axis", {}),
            "errors": res["errors"],
            "warnings": res["warnings"],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    def _check_rendered_output(target_path: Path, expected_text: str, max_bytes: int = 32 * 1024 * 1024) -> tuple[bool, str]:
        if not core.is_safe_local_path(target_path):
            return False, f"unsafe_path: {target_path}"
        fs_target = core.win_fs_path(target_path)
        if not fs_target.exists():
            return False, "missing_file"
        if not fs_target.is_file():
            return False, "not_regular_file"
        try:
            actual = core.read_bounded_bytes(target_path, max_bytes).decode("utf-8-sig")
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            return False, f"read_failed: {exc}"
        if actual.replace("\r\n", "\n") != expected_text.replace("\r\n", "\n"):
            return False, "content_mismatch"
        return True, "matched"

    if args.cmd == "export-lean":
        try:
            rendered = lexicon_engine.render_generated_lean(Path(args.lexicon_dir))
            out_path = Path(args.output)
            if args.check:
                ok, reason = _check_rendered_output(out_path, rendered)
                payload_out: dict[str, Any] = {"ok": ok, "output": str(out_path), "mode": "check"}
                if not ok:
                    payload_out["reason"] = reason
                print(json.dumps(payload_out, ensure_ascii=False))
                return 0 if ok else 1
            core.atomic_write_text(out_path, rendered)
            print(json.dumps({"ok": True, "output": str(out_path), "bytes": len(rendered.encode("utf-8"))}, ensure_ascii=False))
            return 0
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 1

    if args.cmd == "export-cases":
        try:
            rendered = lexicon_engine.render_compiled_cases_jsonl(Path(args.packs_dir))
            out_path = Path(args.output)
            if args.check:
                ok, reason = _check_rendered_output(out_path, rendered)
                payload_out = {"ok": ok, "output": str(out_path), "mode": "check"}
                if not ok:
                    payload_out["reason"] = reason
                print(json.dumps(payload_out, ensure_ascii=False))
                return 0 if ok else 1
            core.atomic_write_text(out_path, rendered)
            print(json.dumps({"ok": True, "output": str(out_path), "bytes": len(rendered.encode("utf-8"))}, ensure_ascii=False))
            return 0
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 1

    if args.cmd == "verify-column":
        res = lexicon_engine.verify_column_articles(
            Path(args.column_dir),
            Path(args.lexicon_dir),
            Path(args.cases),
            Path(args.lean_dir),
            denylist_path=Path(args.denylist) if args.denylist else None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "verify-references":
        res = lexicon_engine.verify_reference_manuals(
            Path(args.references_dir),
            Path(args.lexicon_dir),
            Path(args.lean_dir),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "export-panorama":
        if args.check and args.include_local:
            print(
                json.dumps(
                    {"ok": False, "error": "--check 仅核对公共基线单源视图，不可与 --include-local 同时使用"},
                    ensure_ascii=False,
                )
            )
            return 2
        lex_dir = Path(args.lexicon_dir)
        sibling_root = lex_dir.resolve().parent
        cases_path = Path(args.cases) if args.cases else (sibling_root / "cases" / "cases.jsonl")
        lean_dir = Path(args.lean_dir) if args.lean_dir else (sibling_root / "lean")

        raw_out = str(args.output or "").strip()
        raw_svg = str(args.svg_output or "").strip()
        upstream = detect_upstream_repo_root()
        if args.include_local and upstream is not None and not raw_out and not raw_svg:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "在上游仓库中启用 --include-local 导出全貌时必须显式指定 --output（仓外或私有目录），禁止覆盖公开受管视图 docs/assets/axiom-machine-panorama.{html,svg}",
                    },
                    ensure_ascii=False,
                )
            )
            return 2
        using_temp_fallback = False
        try:
            if not raw_out and not raw_svg:
                using_temp_fallback = upstream is None
                html_path: Path | None = default_panorama_output()
                svg_path: Path | None = default_panorama_svg_output()
            elif raw_out and raw_out.lower().endswith(".svg"):
                html_path = None
                svg_path = Path(raw_out)
            else:
                html_path = Path(raw_out) if raw_out else None
                svg_path = Path(raw_svg) if raw_svg else None

            if args.include_local and upstream is not None and not args.check:
                upstream_resolved = upstream.resolve()
                for target_p in (html_path, svg_path):
                    if target_p is None:
                        continue
                    if not core.is_safe_local_path(target_p):
                        print(
                            json.dumps(
                                {
                                    "ok": False,
                                    "error": f"启用 --include-local 时拒绝不安全目标路径: {target_p}",
                                },
                                ensure_ascii=False,
                            )
                        )
                        return 2
                    resolved_target = target_p.expanduser().resolve()
                    if resolved_target.is_relative_to(upstream_resolved):
                        print(
                            json.dumps(
                                {
                                    "ok": False,
                                    "error": f"启用 --include-local 时禁止写入上游仓库目录内任何路径: {target_p}",
                                },
                                ensure_ascii=False,
                            )
                        )
                        return 2

            payload = (
                panorama.build_panorama_payload(lex_dir, cases_path, lean_dir, include_local=bool(args.include_local))
                if (html_path is not None or svg_path is not None)
                else None
            )
            rendered_html = (
                panorama.render_panorama_html(
                    lex_dir, cases_path, lean_dir, include_local=bool(args.include_local), payload=payload
                )
                if html_path is not None
                else None
            )
            rendered_svg = (
                panorama.render_panorama_svg(
                    lex_dir, cases_path, lean_dir, include_local=bool(args.include_local), payload=payload
                )
                if svg_path is not None
                else None
            )

            if args.check:
                html_ok, html_reason = (
                    (True, "skipped")
                    if html_path is None or rendered_html is None
                    else _check_rendered_output(html_path, rendered_html)
                )
                svg_ok, svg_reason = (
                    (True, "skipped")
                    if svg_path is None or rendered_svg is None
                    else _check_rendered_output(svg_path, rendered_svg)
                )
                ok = html_ok and svg_ok
                res_obj: dict[str, Any] = {"ok": ok, "mode": "check"}
                if html_path is not None:
                    res_obj["output"] = str(html_path)
                    res_obj["html_ok"] = html_ok
                    if not html_ok:
                        res_obj["html_reason"] = html_reason
                elif svg_path is not None:
                    res_obj["output"] = str(svg_path)
                if svg_path is not None:
                    res_obj["svg_output"] = str(svg_path)
                    res_obj["svg_ok"] = svg_ok
                    if not svg_ok:
                        res_obj["svg_reason"] = svg_reason
                print(json.dumps(res_obj, ensure_ascii=False))
                return 0 if ok else 1

            write_dir_mode = 0o700 if using_temp_fallback else None
            res_write: dict[str, Any] = {"ok": True}
            if html_path is not None and rendered_html is not None:
                core.atomic_write_text(html_path, rendered_html, dir_mode=write_dir_mode)
                res_write["output"] = str(html_path)
                res_write["bytes"] = len(rendered_html.encode("utf-8"))
            if svg_path is not None and rendered_svg is not None:
                core.atomic_write_text(svg_path, rendered_svg, dir_mode=write_dir_mode)
                res_write["svg_output"] = str(svg_path)
                res_write["svg_bytes"] = len(rendered_svg.encode("utf-8"))
                if "output" not in res_write:
                    res_write["output"] = str(svg_path)
                    res_write["bytes"] = res_write["svg_bytes"]
            print(json.dumps(res_write, ensure_ascii=False))
            return 0
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 1

    if args.cmd == "slice":
        if not (args.query.strip() or args.kind.strip() or args.pack.strip() or args.axis.strip()):
            print(json.dumps({"ok": False, "error": "请至少提供 --query、--kind、--pack 或 --axis 之一"}, ensure_ascii=False))
            return 2
        if args.limit < 1:
            print(json.dumps({"ok": False, "error": "--limit 必须为不小于 1 的正整数"}, ensure_ascii=False))
            return 2
        lex_dir = Path(args.lexicon_dir)
        sibling_root = lex_dir.resolve().parent
        cases_path = Path(args.cases) if args.cases else (sibling_root / "cases" / "cases.jsonl")
        effective_lean_dir = Path(args.lean_dir) if args.lean_dir else (sibling_root / "lean")
        res = lexicon_engine.slice_lexicon(
            lex_dir,
            args.query,
            cases_path=cases_path,
            lean_dir=effective_lean_dir,
            kind_filter=args.kind,
            pack_filter=args.pack,
            axis_filter=args.axis,
            limit=args.limit,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "audit-doc":
        doc_p = Path(args.doc)
        if not doc_p.is_file():
            res = {"ok": False, "doc_path": str(doc_p), "violation_count": 1, "violations": [{"code": "DOC_NOT_FOUND", "path": str(doc_p)}]}
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 1
        if args.lexlock:
            lock_p: Path | None = Path(args.lexlock)
            if not lock_p.is_file():
                res = {"ok": False, "doc_path": str(doc_p), "violation_count": 1, "violations": [{"code": "LEXLOCK_NOT_FOUND", "path": str(lock_p)}]}
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 1
        else:
            default_lock = doc_p.with_suffix(".lexlock.json")
            lock_p = default_lock if default_lock.is_file() else None
        res = lexicon_engine.audit_document(Path(args.lexicon_dir), doc_p, lock_p)
        if args.render_table:
            print(res.get("audit_table_md", ""))
        else:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "audit-anchors":
        lex_p = Path(args.lexicon_dir) if args.lexicon_dir else None
        repo_p = Path(args.repo_root) if args.repo_root else None
        res = lexicon_engine.audit_project_anchors(
            Path(args.file),
            repo_root=repo_p,
            lexicon_dir=lex_p,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "audit-lean":
        extra_targets: list[tuple[str, Path]] = []
        for spec in args.target or []:
            if "=" not in spec:
                print(json.dumps({"ok": False, "error": f"--target 格式必须为 ModName=path/to/File.lean: {spec!r}"}, ensure_ascii=False))
                return 2
            mod_name, raw_path = spec.split("=", 1)
            target_path = Path(raw_path.strip())
            if not core.is_safe_local_path(target_path):
                print(
                    json.dumps(
                        {"ok": False, "error": f"外部目标 Lean 文件路径不安全: {target_path}"},
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return 1
            extra_targets.append((mod_name.strip(), target_path))
        res = run_lean_kernel_audit(
            Path(args.lean_dir),
            Path(args.lexicon_dir),
            run_lean=args.run_lean,
            lean_cmd=args.lean_cmd,
            extra_targets=extra_targets,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "check-ir":
        if args.self_test:
            res = sequent_engine.run_sequent_self_test(
                lexicon_dir=Path(args.lexicon_dir),
                lean_dir=Path(args.lean_dir),
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        raw_ir_arg = str(args.ir or "").strip()
        if not raw_ir_arg:
            print(
                json.dumps(
                    {"ok": False, "error_code": "MISSING_IR_ARG", "error": "未指定 --self-test 时必须提供 --ir 路径"},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 2
        try:
            ir_path = Path(raw_ir_arg)
            if not core.is_safe_local_path(ir_path):
                raise sequent_engine.SequentError("UNSAFE_PATH", f"IR 文件包含符号链接或非法路径: {ir_path}")
            if not core.win_fs_path(ir_path).is_file():
                raise sequent_engine.SequentError("MISSING_IR_FILE", f"IR 文件不存在: {ir_path}")
            try:
                ir_raw = core.read_bounded_bytes(ir_path, 8 * 1024 * 1024)
            except (ValueError, OSError) as exc:
                raise sequent_engine.SequentError("INVALID_IR_FILE", f"IR 文件不可安全读取或超过 8 MiB 上限: {exc}") from exc
            ir_doc = sequent_engine.load_strict_json(ir_raw, label="IR 文件")
            lean_dir_p = Path(args.lean_dir)
            lex_dir_p = Path(args.lexicon_dir)

            def _lean_cb(*, run_lean: bool = False, extra_targets: list[tuple[str, Path]] | None = None) -> dict[str, Any]:
                return run_lean_kernel_audit(
                    lean_dir_p,
                    lex_dir_p,
                    run_lean=run_lean,
                    lean_cmd=args.lean_cmd,
                    extra_targets=extra_targets,
                )

            res = sequent_engine.evaluate_sequent_ir(
                ir_doc,
                Path(args.project_root),
                run_lean=bool(args.run_lean),
                lean_dir=lean_dir_p,
                lexicon_dir=lex_dir_p,
                lean_runner=_lean_cb,
            )
            if args.output_md:
                md_p = Path(args.output_md)
                if not core.is_safe_local_path(md_p):
                    raise sequent_engine.SequentError("UNSAFE_PATH", f"Markdown 报告路径非法: {md_p}")
                if md_p.resolve() == ir_path.resolve():
                    raise sequent_engine.SequentError("OUTPUT_OVERLAPS_INPUT", "Markdown 报告不能覆盖输入 IR 文件")
                core.atomic_write_text(md_p, sequent_engine.render_markdown_report(res), reject_hardlink=True)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        except sequent_engine.SequentError as exc:
            print(json.dumps({"ok": False, "error_code": exc.code, "error": exc.message}, ensure_ascii=False, indent=2))
            return 1
        except OSError as exc:
            print(json.dumps({"ok": False, "error_code": "IO_ERROR", "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1

    if args.cmd == "export-packet":
        try:
            pkt = sequent_engine.export_faithfulness_packet(
                Path(args.ir),
                Path(args.project_root),
                Path(args.output_dir),
            )
            print(json.dumps(pkt, ensure_ascii=False, indent=2))
            return 0
        except sequent_engine.SequentError as exc:
            print(json.dumps({"ok": False, "error_code": exc.code, "error": exc.message}, ensure_ascii=False, indent=2))
            return 1
        except OSError as exc:
            print(json.dumps({"ok": False, "error_code": "IO_ERROR", "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

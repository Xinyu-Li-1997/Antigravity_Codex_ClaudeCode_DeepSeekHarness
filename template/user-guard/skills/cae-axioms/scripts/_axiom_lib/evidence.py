# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_axiom_lib.evidence - 严格客观见证校验、双哈希锚定与磁盘新鲜度重算。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .contract import (
    BUILTIN_META_LEAN_MODULES,
    PROBE_ROLES,
    GateError,
    _NONINTERACTIVE_ENV,
    _default_lean_dir,
    _is_link_or_reparse,
    _reject_links,
    canonical_json_sha256,
    compute_bytes_hashes,
    compute_file_hashes,
    hashes_match_disk,
    loads_strict_json,
    reject_unknown_fields,
    strict_bool,
    strict_int,
    strict_str,
    strict_str_list,
)

_SOURCE_ANCHOR_KEYS = frozenset({"type", "file", "line_start", "line_end", "excerpt", "note"})
_LEAN_THEOREM_KEYS = frozenset({"type", "module", "theorem", "artifact_files", "artifact_binding", "note"})
_PROBE_EXEC_KEYS = frozenset({
    "type",
    "command",
    "execute",
    "expected_exit_code",
    "recorded_exit_code",
    "receipt_file",
    "expected_output_substring",
    "cwd",
    "probe_role",
    "target_files",
    "domain_spec_file",
    "exhaustive_domain_size",
    "note",
})

_EXIT_CODE_TEXT_RE = re.compile(r"""(?i)(?:["'])?\b(?:exit[_ ]?code|return[_ ]?code|returncode|rc)\b(?:["'])?\s*[:=]\s*(-?\d+)\b""")
_WIN_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:|\\\\|//|\\)")


def _normalize_rel_posix_path(raw: str) -> str:
    """将跨平台相对路径统一归一化为 POSIX 分隔符，拒绝任何绝对、UNC 或盘符前缀。"""
    s = str(raw or "").strip()
    if not s or _WIN_ABS_PATH_RE.match(s) or s.startswith("/"):
        return ""
    return s.replace("\\", "/")


def _encode_relocatable_lean_path(
    raw_path_str: str,
    project_root: Path,
    lean_dir_str: str = "",
) -> Tuple[str, str, str]:
    """将 Lean 源码路径编码为跨 Windows/WSL2 可重定位的三元组 (stored_path, locator, rel_path)。"""
    if not raw_path_str:
        return "", "", ""
    lp = Path(raw_path_str).resolve()
    root_res = project_root.resolve()
    if lp.is_relative_to(root_res):
        rel = lp.relative_to(root_res).as_posix()
        return rel, "project_rel", rel
    builtin_dir = _default_lean_dir().resolve()
    if lp.is_relative_to(builtin_dir):
        rel = lp.relative_to(builtin_dir).as_posix()
        return f"__builtin_lean__/{rel}", "builtin_lean", rel
    if lean_dir_str:
        try:
            ldir_res = Path(lean_dir_str).resolve()
            if lp.is_relative_to(ldir_res):
                rel = lp.relative_to(ldir_res).as_posix()
                return str(lp), "lean_dir_rel", rel
        except OSError:
            pass
    return str(lp), "external_abs", lp.name


def resolve_lean_source_path(
    entry: Dict[str, Any],
    project_root: Path,
    *,
    lean_dir: Optional[Path] = None,
) -> Tuple[Optional[Path], Optional[Path]]:
    """按可重定位规则解析 Lean 见证源码路径，返回 (目标路径, 可选越界约束根目录)。"""
    lpath = str(entry.get("lean_source_path") or "").strip()
    locator = str(entry.get("lean_source_locator") or "").strip()
    rel = str(entry.get("lean_source_rel_path") or "").strip()
    if not lpath and not rel:
        return None, None

    root_res = _reject_links(project_root, label="课题根目录").resolve()
    if locator == "builtin_lean" or lpath.startswith("__builtin_lean__/"):
        raw_rel = rel or lpath.split("__builtin_lean__/", 1)[1]
        rel_name = _normalize_rel_posix_path(raw_rel)
        if not rel_name:
            raise GateError("WITNESS_OUT_OF_SCOPE", f"内置 Lean 见证相对路径非法或试图越界: {raw_rel!r}")
        if lean_dir is not None:
            ldir_res = _reject_links(lean_dir, label="Lean 目录").resolve()
            cand = ldir_res / rel_name
            if os.path.lexists(cand):
                return cand, ldir_res
        bdir_res = _reject_links(_default_lean_dir(), label="内置 Lean 目录").resolve()
        return bdir_res / rel_name, bdir_res

    is_rel_path = bool(lpath) and not Path(lpath).is_absolute() and not _WIN_ABS_PATH_RE.match(lpath)
    if locator == "project_rel" or (not locator and is_rel_path):
        raw_rel = rel or lpath
        rel_name = _normalize_rel_posix_path(raw_rel)
        if not rel_name:
            raise GateError("WITNESS_OUT_OF_SCOPE", f"项目内 Lean 见证相对路径非法或试图越界: {raw_rel!r}")
        return root_res / rel_name, root_res

    fallback_name = re.split(r"[/\\]", lpath)[-1] if lpath else ""
    if locator == "lean_dir_rel":
        raw_rel = rel or fallback_name
        rel_name = _normalize_rel_posix_path(raw_rel)
        if raw_rel and not rel_name:
            raise GateError("WITNESS_OUT_OF_SCOPE", f"Lean 目录相对路径非法或试图越界: {raw_rel!r}")
        if lean_dir is not None and rel_name:
            ldir_res = _reject_links(lean_dir, label="Lean 目录").resolve()
            return ldir_res / rel_name, ldir_res
        return (Path(lpath) if lpath else None), None

    cand_abs = Path(lpath) if lpath else None
    if cand_abs is not None and os.path.lexists(cand_abs) and cand_abs.is_file():
        return cand_abs, None
    if lean_dir is not None:
        ldir_res = _reject_links(lean_dir, label="Lean 目录").resolve()
        rel_fallback = _normalize_rel_posix_path(rel or fallback_name)
        if rel_fallback and os.path.lexists(ldir_res / rel_fallback):
            return ldir_res / rel_fallback, ldir_res
    return cand_abs, None


def _collect_json_obj_exit_codes(obj: Dict[str, Any], codes: List[int]) -> None:
    for k in ("exit_code", "returncode", "return_code", "rc"):
        if k not in obj or obj[k] is None:
            continue
        val = obj[k]
        if type(val) is int:
            codes.append(val)
        elif isinstance(val, str) and re.fullmatch(r"[+-]?\d+", val.strip()):
            codes.append(int(val.strip()))
        else:
            raise GateError(
                "PROBE_RECEIPT_EXIT_MISMATCH",
                f"离线探针 JSON 回执退出码字段 {k}={val!r} 类型非法（必须为整数）",
            )


def _extract_receipt_exit_codes(raw_text: str, *, receipt_name: str = "") -> List[int]:
    """从离线探针回执提取显式退出码列表（JSON / NDJSON / JSON 数组 fail-closed 严禁静默回退自由文本正则）。"""
    codes: List[int] = []
    stripped = raw_text.strip()
    ext = Path(receipt_name).suffix.lower() if receipt_name else ""
    nonempty_lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
    looks_ndjson = ext == ".jsonl" or (len(nonempty_lines) >= 2 and all(ln.startswith("{") for ln in nonempty_lines))

    if stripped.startswith("["):
        raise GateError(
            "PROBE_RECEIPT_INVALID_JSON",
            "离线探针 JSON 回执顶层必须为 JSON 对象或逐行 NDJSON 对象，禁止传入顶层数组",
        )
    if looks_ndjson:
        for idx_ln, ln in enumerate(nonempty_lines, 1):
            obj_ln = loads_strict_json(ln, label=f"离线探针 NDJSON 回执第 {idx_ln} 行")
            if not isinstance(obj_ln, dict):
                raise GateError("PROBE_RECEIPT_INVALID_JSON", f"离线探针 NDJSON 回执第 {idx_ln} 行必须为 JSON 对象")
            _collect_json_obj_exit_codes(obj_ln, codes)
        return codes
    if ext == ".json" or stripped.startswith("{"):
        obj = loads_strict_json(stripped, label="离线探针 JSON 回执")
        if not isinstance(obj, dict):
            raise GateError("PROBE_RECEIPT_INVALID_JSON", "离线探针 JSON 回执顶层必须为对象")
        _collect_json_obj_exit_codes(obj, codes)
        return codes
    for m_rc in _EXIT_CODE_TEXT_RE.finditer(raw_text):
        codes.append(int(m_rc.group(1)))
    return codes


def _anchor_project_file(
    raw_file: str,
    project_root: Path,
    *,
    label: str,
    force_raw: bool = False,
) -> Tuple[Path, str, Dict[str, Any], bytes]:
    """单次读取文件原始字节并计算双哈希，彻底消除建证阶段摘要与内容解析的双读 TOCTOU。"""
    cand = Path(raw_file)
    if not cand.is_absolute():
        cand = project_root / cand
    resolved = _reject_links(cand, label=label).resolve()
    root_resolved = _reject_links(project_root, label="课题根目录").resolve()
    if not resolved.is_relative_to(root_resolved):
        raise GateError("WITNESS_OUT_OF_SCOPE", f"{label}越出项目根目录: {raw_file}")
    if not resolved.is_file():
        raise GateError("WITNESS_FILE_MISSING", f"{label}不存在: {raw_file}")
    rel = resolved.relative_to(root_resolved).as_posix()
    raw_bytes = resolved.read_bytes()
    return resolved, rel, compute_bytes_hashes(raw_bytes, resolved, force_raw=force_raw), raw_bytes


def _verify_exhaustive_domain_stdout(
    stdout_text: str,
    expected_elements: List[str],
    expected_domain_sha256: str,
    context_label: str,
) -> List[str]:
    """核对 exhaustive_domain 探针实跑 stdout 输出的结构化已验证元素集，禁止探针硬编码漏测域文件新增元素。"""
    parsed_obj: Optional[Dict[str, Any]] = None
    candidates: List[str] = []
    stripped = stdout_text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        candidates.append(stripped)
    for raw_line in reversed(stdout_text.splitlines()):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("AXIOM_EXHAUSTIVE_RESULT="):
            candidates.append(line.split("=", 1)[1].strip())
        elif line.startswith("{") and line.endswith("}") and "verified_domain" in line:
            candidates.append(line)
    for cand in candidates:
        try:
            obj = loads_strict_json(cand, label=f"{context_label} 穷举探针输出")
        except GateError as exc:
            if exc.code in ("SCHEMA_DUPLICATE_KEY", "SCHEMA_NONSTANDARD_NUMBER"):
                raise
            continue
        if isinstance(obj, dict) and "verified_domain" in obj:
            parsed_obj = obj
            break
    if parsed_obj is None:
        raise GateError(
            "PROBE_DOMAIN_COVERAGE_MISMATCH",
            f"{context_label}: exhaustive_domain 实跑探针必须在 stdout 输出含 verified_domain 数组的 JSON（或 AXIOM_EXHAUSTIVE_RESULT={{...}}）以机械核对逐元素覆盖",
        )
    verified_list = strict_str_list(
        parsed_obj.get("verified_domain"),
        f"{context_label}.stdout.verified_domain",
        non_empty=True,
        allow_none=False,
    )
    if parsed_obj.get("domain_sha256") is not None:
        reported_sha = strict_str(parsed_obj.get("domain_sha256"), f"{context_label}.stdout.domain_sha256")
        if reported_sha != expected_domain_sha256:
            raise GateError(
                "PROBE_DOMAIN_COVERAGE_MISMATCH",
                f"{context_label}: 探针输出的 domain_sha256({reported_sha}) 与 domain_spec_file({expected_domain_sha256}) 不一致",
            )
    missing = sorted(set(expected_elements) - set(verified_list))
    if missing:
        raise GateError(
            "PROBE_DOMAIN_COVERAGE_MISMATCH",
            f"{context_label}: exhaustive_domain 探针实际执行集合遗漏 domain_spec_file 元素 {missing}",
        )
    return sorted(set(verified_list))


def _verify_single_witness(
    witness: Any,
    project_root: Path,
    lean_audit: Dict[str, Any],
    *,
    allow_probe_exec: bool = False,
    context_label: str = "witnesses",
) -> Dict[str, Any]:
    if not isinstance(witness, dict):
        raise GateError("INVALID_WITNESS", f"{context_label} 的每条客观见证必须为 JSON 对象，禁止传裸布尔值或字符串")
    wtype = strict_str(witness.get("type"), f"{context_label}.type")

    if wtype == "source_anchor":
        reject_unknown_fields(witness, _SOURCE_ANCHOR_KEYS, f"{context_label}(source_anchor)")
        raw_file = strict_str(witness.get("file"), f"{context_label}.file")
        excerpt = strict_str(witness.get("excerpt"), f"{context_label}.excerpt")
        line_start = strict_int(witness.get("line_start"), f"{context_label}.line_start", min_value=1)
        line_end = strict_int(witness.get("line_end"), f"{context_label}.line_end", min_value=line_start)
        _, rel, fhash, raw_bytes = _anchor_project_file(raw_file, project_root, label=f"{context_label} source_anchor 文件")
        raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
        lines = raw_text.splitlines()
        if line_end > len(lines):
            raise GateError("WITNESS_LINE_OUT_OF_RANGE", f"{context_label}: {raw_file} 共 {len(lines)} 行，超出声明的 L{line_end}")
        segment = "\n".join(lines[line_start - 1 : line_end])
        norm_excerpt = excerpt.replace("\r\n", "\n")
        if norm_excerpt not in segment:
            raise GateError("WITNESS_EXCERPT_MISMATCH", f"{context_label}: 在 {raw_file}#L{line_start}-L{line_end} 中未找到声明的原文摘录")
        return {
            "type": "source_anchor",
            "file": rel,
            "line_start": line_start,
            "line_end": line_end,
            "excerpt_sha256": hashlib.sha256(norm_excerpt.encode("utf-8")).hexdigest()[:16],
            "segment_sha256": hashlib.sha256(segment.encode("utf-8")).hexdigest(),
            **fhash,
            "verification_level": "file_anchored",
            "verified": True,
        }

    if wtype == "lean_theorem":
        reject_unknown_fields(witness, _LEAN_THEOREM_KEYS, f"{context_label}(lean_theorem)")
        module = strict_str(witness.get("module"), f"{context_label}.module")
        theorem = strict_str(witness.get("theorem"), f"{context_label}.theorem")
        if not lean_audit.get("ast_gate_ok"):
            raise GateError("LEAN_AST_GATE_FAILED", f"{context_label}: Lean 反空真门禁未通过，拒绝接受 lean_theorem 见证")
        comp_info = lean_audit.get("lean_compiler") or {}
        comp_status = str(comp_info.get("status") or "not_requested")
        if comp_info.get("requested") and comp_status != "passed":
            raise GateError(
                "LEAN_COMPILER_NOT_PASSED",
                f"{context_label}: 已启用 --run-lean 但 Lean 编译器状态为 {comp_status}，拒绝接受 lean_theorem 见证",
            )
        kernel_ok = comp_status == "passed"
        kernel_thm_info = None
        if kernel_ok:
            ambiguous = set((lean_audit.get("ambiguous_short_names") or {}).get(module) or [])
            if theorem in ambiguous:
                raise GateError(
                    "AMBIGUOUS_THEOREM_NAME",
                    f"{context_label}: 模块 {module} 中存在多个同短名定理 {theorem!r}，请使用完整 Lean 限定名",
                )
            k_mod_thms = (lean_audit.get("kernel_theorems") or {}).get(module) or {}
            k_mod_defns = (lean_audit.get("kernel_defns") or {}).get(module) or []
            kernel_thm_info = k_mod_thms.get(theorem)
            if not kernel_thm_info:
                if any(d == theorem or d.endswith(f".{theorem}") for d in k_mod_defns):
                    raise GateError(
                        "NOT_A_KERNEL_THEOREM",
                        f"{context_label}: {module}.{theorem} 在 Lean 内核中为 defnInfo 而非 thmInfo 定理，拒绝冒充定理见证",
                    )
                raise GateError("LEAN_THEOREM_NOT_FOUND", f"{context_label}: Lean 内核模块 {module} 中未找到公开定理 {theorem}")
        else:
            known = lean_audit.get("public_theorems", {}).get(module, [])
            if theorem not in known:
                raise GateError("LEAN_THEOREM_NOT_FOUND", f"{context_label}: Lean 模块 {module} 中未声明公开定理 {theorem}")

        # 可选被审工件文件绑定（artifact_bound_lean 充分证书用）
        bound_artifacts: List[Dict[str, Any]] = []
        raw_art_files = witness.get("artifact_files")
        if raw_art_files is not None:
            for af in strict_str_list(raw_art_files, f"{context_label}.artifact_files", non_empty=True):
                _, rel_af, af_hash, _ = _anchor_project_file(af, project_root, label=f"{context_label} artifact_files")
                bound_artifacts.append({"file": rel_af, **af_hash})
        artifact_binding = ""
        if witness.get("artifact_binding") is not None:
            artifact_binding = strict_str(witness.get("artifact_binding"), f"{context_label}.artifact_binding")

        src_paths_map = lean_audit.get("source_paths") or {}
        src_hashes_map = lean_audit.get("source_hashes") or {}
        src_hrecs_map = lean_audit.get("source_hash_records") or {}
        lean_dir_str = str(lean_audit.get("lean_dir") or "")
        raw_src_path = src_paths_map.get(module, "")
        src_path_str, src_locator, src_rel_path = _encode_relocatable_lean_path(raw_src_path, project_root, lean_dir_str)
        src_sha = src_hashes_map.get(module, "")
        src_hash_rec = src_hrecs_map.get(module) or {}
        lean_local_imports: List[Dict[str, Any]] = []
        for dep_mod in (lean_audit.get("local_transitive_imports") or {}).get(module) or []:
            raw_dep_path = str(src_paths_map.get(dep_mod) or "")
            dep_path, dep_locator, dep_rel_path = _encode_relocatable_lean_path(raw_dep_path, project_root, lean_dir_str)
            dep_sha = str(src_hashes_map.get(dep_mod) or "")
            dep_hrec = src_hrecs_map.get(dep_mod) or {}
            if dep_path or dep_sha:
                lean_local_imports.append({
                    "module": str(dep_mod),
                    "lean_source_path": dep_path,
                    "lean_source_locator": dep_locator,
                    "lean_source_rel_path": dep_rel_path,
                    "lean_source_sha256": dep_sha,
                    "lean_source_hash_record": dep_hrec,
                })
        builtin_hashes = set(lean_audit.get("builtin_meta_source_hashes") or ())
        is_builtin_meta = (
            module in BUILTIN_META_LEAN_MODULES
            or (bool(src_sha) and src_sha in builtin_hashes)
        )
        return {
            "type": "lean_theorem",
            "module": module,
            "theorem": theorem,
            "kernel_full_name": kernel_thm_info["full_name"] if kernel_thm_info else None,
            "lean_source_path": src_path_str,
            "lean_source_locator": src_locator,
            "lean_source_rel_path": src_rel_path,
            "lean_source_sha256": src_sha,
            "lean_source_hash_record": src_hash_rec,
            "lean_local_imports": lean_local_imports,
            "is_builtin_meta_module": is_builtin_meta,
            "artifact_binding": artifact_binding,
            "artifact_files": bound_artifacts,
            "kernel_type_sha256": kernel_thm_info["type_sha256"] if kernel_thm_info else None,
            "lean_ast_verified": True,
            "lean_compiler_status": comp_status,
            "verification_level": "kernel_compiled" if kernel_ok else "ast_only",
            "verified": kernel_ok,
        }

    if wtype == "probe_exec":
        reject_unknown_fields(witness, _PROBE_EXEC_KEYS, f"{context_label}(probe_exec)")
        cmd = strict_str(witness.get("command"), f"{context_label}.command")
        expected_code = strict_int(witness.get("expected_exit_code", 0), f"{context_label}.expected_exit_code")
        execute_now = strict_bool(witness.get("execute"), f"{context_label}.execute", default=False)
        probe_role = strict_str(witness.get("probe_role"), f"{context_label}.probe_role", allowed=PROBE_ROLES, default="standard")

        # 绑定探针目标脚本文件（强制使用 raw_sha256 监测失活；实跑本地脚本时强制核验全部被调工作区脚本均已纳入 target_files）
        bound_targets: List[Dict[str, Any]] = []
        if witness.get("target_files") is not None:
            for tf in strict_str_list(witness.get("target_files"), f"{context_label}.target_files", non_empty=True):
                _, rel_tf, tf_hash, _ = _anchor_project_file(tf, project_root, label=f"{context_label} target_files", force_raw=True)
                bound_targets.append({"file": rel_tf, **tf_hash})
        if execute_now:
            import shlex as _shlex

            _root_res = _reject_links(project_root, label="课题根目录").resolve()
            _probe_cwd_raw = strict_str(witness.get("cwd"), f"{context_label}.cwd", non_empty=False) if witness.get("cwd") is not None else ""
            _probe_base_dir = (_root_res / _probe_cwd_raw).resolve() if _probe_cwd_raw else _root_res
            _bound_rel_set = {bt["file"] for bt in bound_targets}
            _script_exts = (".py", ".sh", ".ps1", ".bat", ".cmd", ".jl", ".lua", ".r", ".pl", ".rb", ".js", ".mjs")
            _inline_code_flags = {"-c", "-e", "/c", "-command", "-encodedcommand", "-enc", "-ec"}
            _shell_heads = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "cmd", "cmd.exe", "pwsh", "pwsh.exe", "powershell", "powershell.exe"}

            def _scan_unanchored_scripts(_raw_cmd: str, _depth: int = 0) -> None:
                if _depth > 3 or not _raw_cmd.strip():
                    return
                try:
                    _toks = _shlex.split(_raw_cmd, posix=(os.name != "nt"))
                except ValueError:
                    _toks = _raw_cmd.split()
                if not _toks:
                    return
                _head_base = Path(_toks[0].replace("\\", "/")).name.lower()
                # 若外层为 sh -c "python3 check.py"，递归扫描内层命令串防止借 -c 绕过脚本锚定检查
                if _head_base in _shell_heads:
                    for _idx_f, _ftok in enumerate(_toks[1:], 1):
                        _flow = _ftok.lower()
                        if (_flow in ("-c", "/c", "-command") or re.fullmatch(r"-[a-z]*c", _flow)) and _idx_f + 1 < len(_toks):
                            _shell_body = _toks[_idx_f + 1]
                            if os.name == "nt" and len(_shell_body) >= 2 and _shell_body[0] in ("'", '"') and _shell_body[-1] == _shell_body[0]:
                                _shell_body = _shell_body[1:-1]
                            _scan_unanchored_scripts(_shell_body, _depth + 1)
                            return
                _first_script_pos = next(
                    (
                        _pi for _pi, _pt in enumerate(_toks[1:], 1)
                        if _pt.strip().strip('"').strip("'") and not _pt.strip().startswith("-")
                        and _pt.strip().strip('"').strip("'").lower().endswith(_script_exts)
                    ),
                    len(_toks),
                )
                if any(t.lower() in _inline_code_flags for t in _toks[1:_first_script_pos]):
                    return
                if _head_base.startswith("python") and "-m" in _toks[1:_first_script_pos]:
                    return
                for _pos_i, _tok in enumerate(_toks):
                    _clean_tok = _tok.strip().strip('"').strip("'")
                    if not _clean_tok or _clean_tok.startswith("-"):
                        continue
                    _is_script_cand = (
                        _clean_tok.lower().endswith(_script_exts)
                        or (_pos_i == 0 and ("/" in _clean_tok or "\\" in _clean_tok))
                    )
                    if not _is_script_cand:
                        continue
                    for _base_d in ((_probe_base_dir, _root_res) if _probe_base_dir != _root_res else (_root_res,)):
                        _cand_sc = Path(_clean_tok) if Path(_clean_tok).is_absolute() else (_base_d / _clean_tok)
                        if (
                            os.path.lexists(_cand_sc)
                            and not _is_link_or_reparse(_cand_sc)
                            and _cand_sc.resolve().is_relative_to(_root_res)
                            and _cand_sc.is_file()
                        ):
                            _rel_sc = _cand_sc.resolve().relative_to(_root_res).as_posix()
                            if _rel_sc not in _bound_rel_set:
                                raise GateError(
                                    "PROBE_TARGET_UNANCHORED",
                                    f"{context_label}: 实跑探针命令执行工作区脚本 {_rel_sc!r} 时必须在 target_files 中显式绑定该脚本以监测哈希失活",
                                )

            _scan_unanchored_scripts(cmd)

        # exhaustive_domain 充分证书必须绑定结构化有限可达域枚举文件与基数（对应第一层一.5 论域约束）
        domain_spec_entry: Optional[Dict[str, Any]] = None
        exhaustive_size: Optional[int] = None
        if probe_role == "exhaustive_domain":
            raw_dom = strict_str(witness.get("domain_spec_file"), f"{context_label}.domain_spec_file")
            exhaustive_size = strict_int(witness.get("exhaustive_domain_size"), f"{context_label}.exhaustive_domain_size", min_value=1)
            _, rel_dom, dom_hash, dom_bytes = _anchor_project_file(raw_dom, project_root, label=f"{context_label} domain_spec_file")
            dom_obj = loads_strict_json(dom_bytes.decode("utf-8-sig", errors="replace"), label=f"{context_label} domain_spec_file")
            if not isinstance(dom_obj, dict):
                raise GateError("DOMAIN_SPEC_INVALID", f"{context_label}: domain_spec_file 顶层必须为 JSON 对象（含非空 domain 数组）")
            dom_elements = strict_str_list(
                dom_obj.get("domain"),
                f"{context_label}.domain_spec_file.domain",
                non_empty=True,
                allow_none=False,
            )
            if len(set(dom_elements)) != len(dom_elements):
                raise GateError(
                    "DOMAIN_SPEC_DUPLICATE_ELEMENTS",
                    f"{context_label}: domain_spec_file.domain 包含重复元素，禁止以重复元素虚增穷举基数",
                )
            if len(dom_elements) != exhaustive_size:
                raise GateError(
                    "DOMAIN_SPEC_SIZE_MISMATCH",
                    f"{context_label}: domain_spec_file.domain 元素数（{len(dom_elements)}）与声明 exhaustive_domain_size（{exhaustive_size}）不一致",
                )
            sorted_dom = sorted(dom_elements)
            domain_spec_entry = {
                "file": rel_dom,
                **dom_hash,
                "domain_elements": sorted_dom,
                "domain_sha256": canonical_json_sha256(sorted_dom),
            }
        elif witness.get("domain_spec_file") is not None or witness.get("exhaustive_domain_size") is not None:
            raise GateError(
                "SCHEMA_VALUE_ERROR",
                f"{context_label}: domain_spec_file / exhaustive_domain_size 仅允许在 probe_role=exhaustive_domain 时声明",
            )

        if execute_now:
            if not allow_probe_exec:
                raise GateError("PROBE_EXEC_NOT_ALLOWED", f"{context_label}: 探针实时执行需显式传入 --allow-probe-exec")
            sub_cwd = ""
            if witness.get("cwd") is not None:
                sub_cwd = strict_str(witness.get("cwd"), f"{context_label}.cwd", non_empty=False)
            run_dir = project_root.resolve()
            if sub_cwd:
                run_dir = _reject_links(project_root / sub_cwd, label="探针工作目录").resolve()
                if not run_dir.is_relative_to(project_root.resolve()) or not run_dir.is_dir():
                    raise GateError("WITNESS_OUT_OF_SCOPE", f"{context_label}: 探针工作目录非法或越界: {sub_cwd}")
            env = {**os.environ, **_NONINTERACTIVE_ENV}
            if domain_spec_entry is not None:
                env["AXIOM_DOMAIN_SPEC_FILE"] = str((project_root / domain_spec_entry["file"]).resolve())
                env["AXIOM_DOMAIN_SHA256"] = str(domain_spec_entry["domain_sha256"])
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(run_dir),
                    env=env,
                    shell=True,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=30,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise GateError("PROBE_EXEC_FAILED", f"{context_label}: 探针执行失败: {exc}") from exc
            if proc.returncode != expected_code:
                raise GateError(
                    "PROBE_EXIT_MISMATCH",
                    f"{context_label}: 探针退出码为 {proc.returncode}，与预期 {expected_code} 不符",
                    {"stdout_tail": proc.stdout[-400:], "stderr_tail": proc.stderr[-400:]},
                )
            exp_sub = ""
            if witness.get("expected_output_substring") is not None:
                exp_sub = strict_str(witness.get("expected_output_substring"), f"{context_label}.expected_output_substring", non_empty=False)
            if exp_sub and exp_sub not in proc.stdout:
                raise GateError("PROBE_OUTPUT_MISMATCH", f"{context_label}: 探针实跑 stdout 未包含预期片段: {exp_sub}")
            verified_domain: Optional[List[str]] = None
            verified_domain_sha: Optional[str] = None
            if probe_role == "exhaustive_domain" and domain_spec_entry is not None:
                verified_domain = _verify_exhaustive_domain_stdout(
                    proc.stdout,
                    domain_spec_entry["domain_elements"],
                    domain_spec_entry["domain_sha256"],
                    context_label,
                )
                verified_domain_sha = canonical_json_sha256(verified_domain)
            return {
                "type": "probe_exec",
                "command": cmd,
                "cwd": sub_cwd,
                "execute": True,
                "executed": True,
                "probe_role": probe_role,
                "expected_exit_code": expected_code,
                "expected_output_substring": exp_sub,
                "exit_code": proc.returncode,
                "stdout_sha256": hashlib.sha256(proc.stdout.replace("\r\n", "\n").encode("utf-8")).hexdigest(),
                "target_files": bound_targets,
                "domain_spec": domain_spec_entry,
                "exhaustive_domain_size": exhaustive_size,
                "verified_domain": verified_domain,
                "verified_domain_sha256": verified_domain_sha,
                "verification_level": "live_executed",
                "live_verified": True,
                "verified": True,
            }

        # 离线回执模式：单次读取字节并严校验全部退出码标记
        receipt_raw = strict_str(witness.get("receipt_file"), f"{context_label}.receipt_file")
        exp_sub = strict_str(witness.get("expected_output_substring"), f"{context_label}.expected_output_substring")
        recorded_code = strict_int(witness.get("recorded_exit_code"), f"{context_label}.recorded_exit_code")
        if recorded_code != expected_code:
            raise GateError("PROBE_EXIT_MISMATCH", f"{context_label}: 离线 probe_exec 的 recorded_exit_code({recorded_code}) 必须等于 {expected_code}")
        _, rec_rel, rec_hash, rec_bytes = _anchor_project_file(receipt_raw, project_root, label=f"{context_label} 探针回执文件")
        raw_text = rec_bytes.decode("utf-8-sig", errors="replace")
        if not raw_text.strip():
            raise GateError("WITNESS_EMPTY_RECEIPT", f"{context_label}: 探针回执文件为空: {receipt_raw}")
        found_codes = _extract_receipt_exit_codes(raw_text, receipt_name=rec_rel)
        if not found_codes:
            raise GateError(
                "PROBE_RECEIPT_MISSING_EXIT_CODE",
                f"{context_label}: 离线探针回执 {receipt_raw} 缺少显式退出码标记（exit_code/return_code/rc），拒绝以普通文本充当回执",
            )
        for rc_found in found_codes:
            if rc_found != expected_code:
                raise GateError(
                    "PROBE_EXIT_MISMATCH",
                    f"{context_label}: 探针回执文件 {receipt_raw} 内记录退出码 {rc_found} 与预期 {expected_code} 冲突",
                )
        if exp_sub not in raw_text:
            raise GateError("PROBE_OUTPUT_MISMATCH", f"{context_label}: 探针回执文件 {receipt_raw} 未包含预期输出片段: {exp_sub}")
        return {
            "type": "probe_exec",
            "command": cmd,
            "execute": False,
            "executed": False,
            "probe_role": probe_role,
            "receipt_file": rec_rel,
            "expected_exit_code": expected_code,
            "expected_output_substring": exp_sub,
            "exit_code": recorded_code,
            "receipt_sha256": rec_hash["artifact_sha256"],
            **rec_hash,
            "target_files": bound_targets,
            "domain_spec": domain_spec_entry,
            "exhaustive_domain_size": exhaustive_size,
            "verification_level": "offline_receipt_anchored",
            "live_verified": False,
            "verified": True,
        }

    raise GateError("INVALID_WITNESS", f"{context_label}: 不支持的见证类型: {wtype!r}（仅允许 source_anchor / lean_theorem / probe_exec）")


def _verify_witness_list(
    raw_list: Any,
    project_root: Path,
    lean_audit: Dict[str, Any],
    *,
    allow_probe_exec: bool = False,
    context_label: str = "witnesses",
) -> List[Dict[str, Any]]:
    if not isinstance(raw_list, list) or not raw_list:
        raise GateError(
            "MISSING_OBJECTIVE_WITNESS",
            f"无证声明拦截：{context_label} 必须提供非空客观见证列表（禁止仅传裸布尔值）",
        )
    return [
        _verify_single_witness(
            item,
            project_root,
            lean_audit,
            allow_probe_exec=allow_probe_exec,
            context_label=f"{context_label}[{idx}]",
        )
        for idx, item in enumerate(raw_list, 1)
    ]


def recompute_witness_drift(
    witnesses: List[Dict[str, Any]],
    project_root: Path,
    *,
    lean_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """现场重算单关全部见证引用文件的双哈希与祖先路径安全边界（支持 Lean 源码跨端重定位），返回所有漂移条目。"""
    drifts: List[Dict[str, Any]] = []
    root_res = _reject_links(project_root, label="课题根目录").resolve()
    for w in witnesses or []:
        wtype = str(w.get("type") or "")
        if wtype == "source_anchor":
            rel = str(w.get("file") or "")
            ok, reason = hashes_match_disk(w, root_res / rel, project_root=root_res)
            if not ok:
                drifts.append({"type": wtype, "file": rel, "reason": reason})
        elif wtype == "probe_exec":
            if w.get("receipt_file"):
                rel = str(w["receipt_file"])
                ok, reason = hashes_match_disk(w, root_res / rel, project_root=root_res)
                if not ok:
                    drifts.append({"type": wtype, "file": rel, "reason": reason})
            for tf in w.get("target_files") or []:
                rel_tf = str(tf.get("file") or "")
                ok, reason = hashes_match_disk(tf, root_res / rel_tf, force_raw=True, project_root=root_res)
                if not ok:
                    drifts.append({"type": "probe_target", "file": rel_tf, "reason": reason})
            dom = w.get("domain_spec")
            if isinstance(dom, dict) and dom.get("file"):
                rel_dom = str(dom["file"])
                ok, reason = hashes_match_disk(dom, root_res / rel_dom, project_root=root_res)
                if not ok:
                    drifts.append({"type": "probe_domain_spec", "file": rel_dom, "reason": reason})
        elif wtype == "lean_theorem":
            def _check_lean_src_drift(entry: Dict[str, Any], *, drift_type: str, reason_prefix: str) -> None:
                lpath_display = str(entry.get("lean_source_path") or entry.get("lean_source_rel_path") or "")
                lsha = str(entry.get("lean_source_sha256") or "")
                lrec = entry.get("lean_source_hash_record")
                if not lpath_display or not (lsha or isinstance(lrec, dict)):
                    return
                try:
                    lp, scope_root = resolve_lean_source_path(entry, root_res, lean_dir=lean_dir)
                except GateError:
                    drifts.append({"type": drift_type, "file": lpath_display, "reason": f"{reason_prefix}unsafe_path"})
                    return
                if lp is None:
                    drifts.append({"type": drift_type, "file": lpath_display, "reason": f"{reason_prefix}file_missing_or_link"})
                    return
                if isinstance(lrec, dict) and lrec.get("artifact_sha256"):
                    ok, reason = hashes_match_disk(lrec, lp, project_root=scope_root)
                    if not ok:
                        drifts.append({"type": drift_type, "file": lpath_display, "reason": f"{reason_prefix}{reason}"})
                else:
                    try:
                        checked_lp = _reject_links(lp, label="Lean 源码路径")
                        if scope_root is not None and not checked_lp.resolve().is_relative_to(scope_root):
                            drifts.append({"type": drift_type, "file": lpath_display, "reason": f"{reason_prefix}witness_out_of_scope"})
                        elif not checked_lp.is_file() or compute_file_hashes(checked_lp)["normalized_sha256"] != lsha:
                            drifts.append({"type": drift_type, "file": lpath_display, "reason": f"{reason_prefix}sha256_mismatch"})
                    except GateError:
                        drifts.append({"type": drift_type, "file": lpath_display, "reason": f"{reason_prefix}unsafe_path"})

            _check_lean_src_drift(
                w,
                drift_type=wtype,
                reason_prefix="lean_source_",
            )
            for dep in w.get("lean_local_imports") or []:
                if isinstance(dep, dict):
                    _check_lean_src_drift(
                        dep,
                        drift_type="lean_local_import",
                        reason_prefix="lean_import_",
                    )
            for af in w.get("artifact_files") or []:
                rel_af = str(af.get("file") or "")
                ok, reason = hashes_match_disk(af, root_res / rel_af, project_root=root_res)
                if not ok:
                    drifts.append({"type": "lean_artifact_file", "file": rel_af, "reason": reason})
    return drifts


def rerun_live_probe(witness: Dict[str, Any], project_root: Path) -> Dict[str, Any]:
    """仅对本地案卷中已锁定的 execute:true 探针在终态重跑验签（严格字段解码）。"""
    if not isinstance(witness, dict) or witness.get("type") != "probe_exec" or witness.get("execute") is not True:
        raise GateError("INVALID_WITNESS", "仅支持重跑本地已锁定的 execute=true 探针")
    cmd = strict_str(witness.get("command"), "rerun_live_probe.command")
    expected_code = strict_int(witness.get("expected_exit_code", 0), "rerun_live_probe.expected_exit_code")
    exp_sub = strict_str(witness.get("expected_output_substring"), "rerun_live_probe.expected_output_substring", non_empty=False, default="")
    sub_cwd = strict_str(witness.get("cwd"), "rerun_live_probe.cwd", non_empty=False, default="")
    run_dir = _reject_links(project_root, label="课题根目录").resolve()
    if sub_cwd:
        run_dir = _reject_links(run_dir / sub_cwd, label="探针工作目录").resolve()
        if not run_dir.is_relative_to(project_root.resolve()) or not run_dir.is_dir():
            raise GateError("WITNESS_OUT_OF_SCOPE", f"探针工作目录非法或越界: {sub_cwd}")
    env = {**os.environ, **_NONINTERACTIVE_ENV}
    dom_entry = witness.get("domain_spec") if isinstance(witness.get("domain_spec"), dict) else None
    if witness.get("probe_role") == "exhaustive_domain" and dom_entry and dom_entry.get("file"):
        env["AXIOM_DOMAIN_SPEC_FILE"] = str((project_root / str(dom_entry["file"])).resolve())
        if dom_entry.get("domain_sha256"):
            env["AXIOM_DOMAIN_SHA256"] = str(dom_entry["domain_sha256"])
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(run_dir),
            env=env,
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise GateError("PROBE_EXEC_FAILED", f"终态重跑探针失败: {exc}") from exc
    if proc.returncode != expected_code:
        raise GateError("PROBE_EXIT_MISMATCH", f"终态重跑探针退出码 {proc.returncode} 与预期 {expected_code} 不符")
    if exp_sub and exp_sub not in proc.stdout:
        raise GateError("PROBE_OUTPUT_MISMATCH", f"终态重跑探针未输出预期片段: {exp_sub}")
    if witness.get("probe_role") == "exhaustive_domain" and dom_entry:
        _verify_exhaustive_domain_stdout(
            proc.stdout,
            list(dom_entry.get("domain_elements") or []),
            str(dom_entry.get("domain_sha256") or ""),
            "rerun_live_probe",
        )
    return {
        "command": cmd,
        "exit_code": proc.returncode,
        "stdout_sha256": hashlib.sha256(proc.stdout.replace("\r\n", "\n").encode("utf-8")).hexdigest(),
    }

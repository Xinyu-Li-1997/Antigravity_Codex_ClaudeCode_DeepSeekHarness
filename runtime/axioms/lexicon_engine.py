# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受控术语词表 Lean 4.36.0 单源导出、内核常量依赖核对、按需词表切片与文稿前提审校引擎。"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.axioms import anchor_audit, case_audit, lean_registry, lexicon_core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]
    import anchor_audit  # type: ignore[no-redef]
    import case_audit  # type: ignore[no-redef]
    import lean_registry  # type: ignore[no-redef]
    import lexicon_core  # type: ignore[no-redef]

CORE_DECL_FACETS = lean_registry.CORE_DECL_FACETS
LOGIC_ROOT_WITNESS_DECLS = lean_registry.LOGIC_ROOT_WITNESS_DECLS
WITNESS_DECL_FACETS = lean_registry.WITNESS_DECL_FACETS
_LEAN_ANY_DECL_RE = lean_registry._LEAN_ANY_DECL_RE
_LEAN_DECL_RE = lean_registry._LEAN_DECL_RE
_LEAN_END_RE = lean_registry._LEAN_END_RE
_LEAN_MOD_ONLY_RE = lean_registry._LEAN_MOD_ONLY_RE
_LEAN_NS_RE = lean_registry._LEAN_NS_RE
_LEAN_SEC_RE = lean_registry._LEAN_SEC_RE
_core_top_symbol = lean_registry._core_top_symbol
_extract_lean_decls_from_file = lean_registry._extract_lean_decls_from_file
_format_lean_universe_max = lean_registry._format_lean_universe_max
_indent_lean_block = lean_registry._indent_lean_block
_lean_ident = lean_registry._lean_ident
_pop_lean_end_scope = lean_registry._pop_lean_end_scope
_resolve_theorem_facet = lean_registry._resolve_theorem_facet
_strip_lean_comments_and_strings = lean_registry._strip_lean_comments_and_strings
extract_lean_public_decls = lean_registry.extract_lean_public_decls
extract_lean_public_theorems = lean_registry.extract_lean_public_theorems
DISCRETE_CARRIER_FACETS = lexicon_core.DISCRETE_CARRIER_FACETS
LOGIC_ROOT_FACET = lexicon_core.LOGIC_ROOT_FACET
PHYSICAL_DYNAMICAL_FACETS = lexicon_core.PHYSICAL_DYNAMICAL_FACETS
PURE_MATH_CORE_FACETS = lexicon_core.PURE_MATH_CORE_FACETS
PURE_MATH_FORBIDDEN_FACETS = lexicon_core.PURE_MATH_FORBIDDEN_FACETS
RATIONAL_MECH_FACET = lexicon_core.RATIONAL_MECH_FACET
RING1_MATH_FACETS = lexicon_core.RING1_MATH_FACETS
STAT_THERMO_FACET = lexicon_core.STAT_THERMO_FACET
STAT_THERMO_FORBIDDEN_FACETS = lexicon_core.STAT_THERMO_FORBIDDEN_FACETS
UPSTREAM_NON_CARRIER_FACETS = lexicon_core.UPSTREAM_NON_CARRIER_FACETS
VALID_ACTIVE_FACETS = lexicon_core.VALID_ACTIVE_FACETS
VALID_COUNTERMODEL_SCOPES = lexicon_core.VALID_COUNTERMODEL_SCOPES
VALID_FACETS = lexicon_core.VALID_FACETS
VALID_THROUGHLINES = lexicon_core.VALID_THROUGHLINES
VALID_VERIFICATION_STATUSES = lexicon_core.VALID_VERIFICATION_STATUSES
_ANCHOR_MATH_EXTREMUM_GUARD_RE = lexicon_core._ANCHOR_MATH_EXTREMUM_GUARD_RE
_ASCII_IDENT_CHAR_RE = lexicon_core._ASCII_IDENT_CHAR_RE
_LOCAL_CASE_ID_RE = lexicon_core._LOCAL_CASE_ID_RE
_ZERO_WIDTH_RE = lexicon_core._ZERO_WIDTH_RE
_detect_upstream_l3_pollution = lexicon_core._detect_upstream_l3_pollution
_is_logic_root_node = lexicon_core._is_logic_root_node
_normalize_scan_text = lexicon_core._normalize_scan_text
_validate_lean_comment_text = lexicon_core._validate_lean_comment_text
DEFAULT_DOMAIN_SCOPE = lexicon_core.DEFAULT_DOMAIN_SCOPE
analyze_pair_paths = lexicon_core.analyze_pair_paths
analyze_scoped_mutex_conflicts = lexicon_core.analyze_scoped_mutex_conflicts
compute_concept_cid = lexicon_core.compute_concept_cid
expand_hypothesis_cone = lexicon_core.expand_hypothesis_cone
find_mutex_conflicts = lexicon_core.find_mutex_conflicts
load_concepts_raw = lexicon_core.load_concepts_raw
load_grammar_core = lexicon_core.load_grammar_core
normalize_domain_scope = lexicon_core.normalize_domain_scope
query_relation = lexicon_core.query_relation
segment_definition = lexicon_core.segment_definition
verify_lexicon = lexicon_core.verify_lexicon
_normalize_claim_key = case_audit._normalize_claim_key
compile_case_packs = case_audit.compile_case_packs
render_compiled_cases_jsonl = case_audit.render_compiled_cases_jsonl
verify_cases = case_audit.verify_cases
verify_column_articles = case_audit.verify_column_articles
verify_redaction = case_audit.verify_redaction
verify_reference_manuals = case_audit.verify_reference_manuals
REQUIRED_ANCHOR_HEADINGS = anchor_audit.REQUIRED_ANCHOR_HEADINGS
audit_project_anchors = anchor_audit.audit_project_anchors

_SLICE_SUFFIXES: tuple[str, ...] = (
    "母假设", "恒等式", "定理", "假设", "条件", "准则", "模型", "原理", "判据", "律",
)
_SLICE_SPLIT_RE = re.compile(r"[，。；：、（）()\[\]【】《》“”\"'!?！？/\\|,;:+\-=\s]+")
_SLICE_CONJ_SPLIT_RE = re.compile(r"[与及和]+")
_SLICE_ASCII_TOK_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,}")
_SLICE_CASE_ID_FIND_RE = re.compile(r"\bCAE-(?:AX|L0|L1|L2H|L2E|L3)-\d{4}\b", re.I)
_SLICE_ASCII_STOPWORDS: frozenset[str] = frozenset({
    "cae", "ax", "caeaxioms", "core", "witnesses", "generated", "thm", "hyp", "concept",
})


def _safe_lean_comment(text: str, field: str) -> str:
    err = _validate_lean_comment_text(text)
    if err is not None:
        raise ValueError(f"Lean 文档注释字段 {field} 非法: {err}")
    return text


def render_generated_lean(lexicon_dir: Path) -> str:
    """从无层号图模式 concepts.jsonl 声明式 lean_sig 单源确定性导出全显式宇宙多态参数的 GeneratedLexicon.lean。"""
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        raise ValueError(f"词表核验未通过，禁止导出 Lean: {state['errors'][:3]}")

    nodes: list[dict[str, Any]] = state["nodes"]
    by_cid: dict[str, dict[str, Any]] = state["by_cid"]
    closure: dict[str, dict[str, Any]] = state["closure"]

    max_type_binders = max(
        6,
        max(
            (
                sum(
                    1
                    for b in ((n.get("lean_sig") or {}).get("binders") or [])
                    if isinstance(b, dict) and str(b.get("type") or "").strip() == "Type"
                )
                for n in nodes
            ),
            default=0,
        ),
    )
    univ_decl = "universe " + " ".join(f"u{i}" for i in range(max_type_binders))

    lines: list[str] = [
        "-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)",
        "-- SPDX-License-Identifier: Apache-2.0",
        "/-",
        "  GeneratedLexicon.lean",
        "  由 runtime/axioms/lexicon_engine.py 依据无层号三维单向公理图 lexicon/concepts.jsonl 单源自动生成，请勿手工修改。",
        "  所有公开声明均仅使用显式圆括号参数 (x : T) 并保持宇宙多态，不含隐式参数、类型类参数或自定义全局公理。",
        "  全部多态词表声明零具体算术载体（Int 仅用于 Lean 内核 Nonempty 与案例见证）；单链祖先假设锥零互斥冲突。",
        "-/",
        "",
        "import CoreSignatures",
        "",
        "set_option autoImplicit false",
        "",
        univ_decl,
        "",
        "namespace CaeAxioms.Generated",
        "",
    ]

    for node in nodes:
        cid = _safe_lean_comment(str(node["cid"]), "cid")
        ident = _lean_ident(cid)
        cat = _safe_lean_comment(str(node["cat"]), "cat")
        primary_facet = _safe_lean_comment(str((node.get("facets") or ["unknown"])[0]), "facet")
        depth = int(closure[cid]["topo_depth"])
        name_zh = _safe_lean_comment(str(node["name_zh"]), "name_zh")

        sig = node.get("lean_sig")
        if not isinstance(sig, dict):
            raise ValueError(f"概念缺少声明式 lean_sig: {cid} ({name_zh})")
        sig_kind = str(sig.get("kind") or "").strip()
        binders = sig.get("binders") or []
        binder_parts: list[str] = []
        type_uvars: list[str] = []
        for b in binders:
            bname = str(b["name"]).strip()
            btype = str(b["type"]).strip()
            if btype == "Type":
                uvar = f"u{len(type_uvars)}"
                type_uvars.append(uvar)
                btype = f"Type {uvar}"
            binder_parts.append(f"({bname} : {btype})")
        binder_clause = (" " + " ".join(binder_parts)) if binder_parts else ""

        if cat in ("P", "D") and sig_kind == "abbrev":
            rtype = str(sig.get("result_type") or "").strip()
            if rtype == "Type" and type_uvars:
                rtype = _format_lean_universe_max(type_uvars)
            body = str(sig.get("body") or "").strip()
            lines.append(f"/-- [{primary_facet}|Z={depth}/{cat}] {name_zh} ({cid}) -/")
            if "\n" not in body and len(binder_clause) + len(rtype) + len(body) <= 84:
                lines.append(f"abbrev Concept_{ident}{binder_clause} : {rtype} := {body}")
            else:
                lines.append(f"abbrev Concept_{ident}{binder_clause} : {rtype} :=")
                lines.extend(_indent_lean_block(body, 2))
            lines.append("")
            continue

        if cat == "H" and sig_kind == "structure":
            unspec_items = [_safe_lean_comment(str(x), "unspecified") for x in (node.get("unspecified") or [])]
            unspec = "、".join(unspec_items)
            lines.append(f"/-- [{primary_facet}|Z={depth}/H 可选建模假设] {name_zh} ({cid})；开放待定项：{unspec} -/")
            lines.append(f"structure Hyp_{ident}{binder_clause} where")
            for f in sig.get("fields") or []:
                lines.append(f"  {str(f['name']).strip()} : {str(f['type']).strip()}")
            lines.append("")
            ne_type = str(sig.get("nonempty_type") or "").strip().replace("<self>", ident)
            ne_body = str(sig.get("nonempty_body") or "").strip().replace("<self>", ident)
            lines.append(f"theorem hyp_{ident}_nonempty :")
            lines.append(f"    Nonempty ({ne_type}) :=")
            lines.extend(_indent_lean_block(ne_body, 2))
            lines.append("")
            continue

        if cat == "T" and sig_kind == "theorem":
            hyps = closure[cid]["inherited_hypotheses"]
            hyp_desc = (
                "、".join(_safe_lean_comment(by_cid[h]["name_zh"], "hyp_name") for h in hyps)
                if hyps
                else "无（纯逻辑或纯数学定理）"
            )
            rtype = str(sig.get("result_type") or "").strip()
            body = str(sig.get("body") or "").strip()
            lines.append(f"/-- [{primary_facet}|Z={depth}/T 定理] {name_zh} ({cid})；传递前提假设锥：{hyp_desc} -/")
            lines.append(f"theorem thm_{ident}{binder_clause} :")
            lines.extend(_indent_lean_block(rtype + " :=", 4))
            lines.extend(_indent_lean_block(body, 2))
            lines.append("")
            continue

        raise ValueError(f"声明式 lean_sig 类别不匹配: cat={cat!r}, kind={sig_kind!r} ({cid})")

    lines.append("end CaeAxioms.Generated")
    lines.append("")
    return "\n".join(lines)


def _classify_core_sector_backflow(
    src_facet: str,
    used_facet: str,
    *,
    is_logic_root: bool = False,
) -> str:
    """判定 Lean 内核常量级四环三级防倒灌违规类别（空串表示合法）。"""
    if (is_logic_root or src_facet == LOGIC_ROOT_FACET) and used_facet != LOGIC_ROOT_FACET:
        return "logic_root"
    if src_facet in UPSTREAM_NON_CARRIER_FACETS and used_facet in DISCRETE_CARRIER_FACETS:
        return "anti_backflow"
    if src_facet in RING1_MATH_FACETS and used_facet in PURE_MATH_FORBIDDEN_FACETS:
        return "pure_math_anti_backflow"
    if src_facet == STAT_THERMO_FACET and used_facet in STAT_THERMO_FORBIDDEN_FACETS:
        return "stat_thermo_anti_backflow"
    if src_facet == RATIONAL_MECH_FACET and used_facet == STAT_THERMO_FACET:
        return "rational_mech_anti_backflow"
    return ""


def verify_lean_dependency_alignment(
    lexicon_dir: Path,
    kernel_report: dict[str, Any],
    lean_dir: Path | None = None,
    *,
    extra_target_files: dict[str, Path] | None = None,
) -> dict[str, Any]:
    """核对词表与 Lean 4.36.0 KernelAudit 内核常量：CoreSignatures 全声明登记与无环、根逻辑零算术载体、四环三级防倒灌、GeneratedLexicon 双向一致。"""
    del extra_target_files
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        return {"ok": False, "errors": [{"code": "LEXICON_INVALID", "errors": state["errors"]}]}

    gen_mod: dict[str, Any] | None = None
    core_mod: dict[str, Any] | None = None
    all_mods: dict[str, dict[str, Any]] = {}
    if isinstance(kernel_report, dict):
        if kernel_report.get("module") == "GeneratedLexicon":
            gen_mod = kernel_report
            all_mods["GeneratedLexicon"] = kernel_report
        else:
            for mod in kernel_report.get("modules") or []:
                if not isinstance(mod, dict):
                    continue
                mname = str(mod.get("module") or "").strip()
                if mname:
                    all_mods[mname] = mod
                if mname == "GeneratedLexicon":
                    gen_mod = mod
                elif mname == "CoreSignatures":
                    core_mod = mod
    if gen_mod is None or not isinstance(gen_mod.get("decl_used_constants"), dict):
        return {"ok": False, "errors": [{"code": "MISSING_GENERATED_DECL_USED_CONSTANTS"}]}

    eff_lean_dir = lean_dir
    if eff_lean_dir is None:
        candidate_lean = lexicon_dir.resolve().parent / "lean"
        if (candidate_lean / "CoreSignatures.lean").is_file():
            eff_lean_dir = candidate_lean

    decl_used: dict[str, list[str]] = gen_mod["decl_used_constants"]
    by_cid: dict[str, dict[str, Any]] = state["by_cid"]
    closure: dict[str, dict[str, Any]] = state["closure"]
    errors: list[dict[str, Any]] = []
    checked = 0
    active_core_facets = lean_registry._active_core_decl_facets()
    active_witness_facets = lean_registry._active_witness_decl_facets()
    active_logic_root_witnesses = lean_registry._active_logic_root_witness_decls()

    # 1. CoreSignatures.lean 与 CaseWitnesses.lean 内核常量全量扇区登记、严格有向无环、根逻辑封闭与物理防离散倒灌
    expected_lroot_witnesses = {
        k for k, v in active_witness_facets.items() if v == LOGIC_ROOT_FACET
    }
    if set(active_logic_root_witnesses) != expected_lroot_witnesses:
        errors.append({
            "code": "LOGIC_ROOT_WITNESS_REGISTRY_MISMATCH",
            "expected": sorted(expected_lroot_witnesses),
            "actual": sorted(active_logic_root_witnesses),
        })

    if eff_lean_dir is not None and (eff_lean_dir / "CoreSignatures.lean").is_file():
        extracted_core_decls = _extract_lean_decls_from_file(eff_lean_dir / "CoreSignatures.lean", _LEAN_ANY_DECL_RE)
        for cdecl in sorted(extracted_core_decls):
            if cdecl not in active_core_facets:
                errors.append({"code": "UNREGISTERED_CORE_FACET", "decl": cdecl})
        for reg_decl in sorted(active_core_facets):
            if reg_decl not in extracted_core_decls:
                errors.append({"code": "STALE_CORE_FACET", "decl": reg_decl})

    if eff_lean_dir is not None and (eff_lean_dir / "CaseWitnesses.lean").is_file():
        extracted_witness_decls = _extract_lean_decls_from_file(eff_lean_dir / "CaseWitnesses.lean", _LEAN_ANY_DECL_RE)
        for wdecl in sorted(extracted_witness_decls):
            if wdecl not in active_witness_facets:
                errors.append({"code": "UNREGISTERED_WITNESS_FACET", "decl": wdecl})
        for reg_wdecl in sorted(active_witness_facets):
            if reg_wdecl not in extracted_witness_decls:
                errors.append({"code": "STALE_WITNESS_FACET", "decl": reg_wdecl})

    if core_mod is not None and isinstance(core_mod.get("decl_used_constants"), dict):
        core_used_map: dict[str, list[str]] = core_mod["decl_used_constants"]
        core_adj: dict[str, list[str]] = {}
        for cdecl, cused in core_used_map.items():
            d_top = _core_top_symbol(str(cdecl))
            if not d_top or d_top not in active_core_facets:
                continue
            d_facet = active_core_facets[d_top]
            nbrs: list[str] = []
            for u in cused or []:
                u_top = _core_top_symbol(str(u))
                if not u_top or u_top == d_top or u_top not in active_core_facets:
                    continue
                nbrs.append(u_top)
                u_facet = active_core_facets[u_top]
                core_violation = _classify_core_sector_backflow(d_facet, u_facet)
                if core_violation == "logic_root":
                    errors.append({
                        "code": "LOGIC_ROOT_CORE_DEPENDENCY_VIOLATION",
                        "decl": cdecl,
                        "used_core": u_top,
                        "used_facet": u_facet,
                    })
                elif core_violation:
                    errors.append({
                        "code": "CORE_ANTI_BACKFLOW_VIOLATION",
                        "rule": core_violation,
                        "decl": cdecl,
                        "decl_facet": d_facet,
                        "used_core": u_top,
                        "used_facet": u_facet,
                    })
            core_adj[d_top] = list(dict.fromkeys(nbrs))

        # CoreSignatures 内核依赖图环检测
        c_color: dict[str, int] = {k: 0 for k in core_adj}
        for s_decl in sorted(core_adj):
            if c_color[s_decl] != 0:
                continue
            c_color[s_decl] = 1
            pstack = [s_decl]
            fstack: list[tuple[str, int]] = [(s_decl, 0)]
            while fstack:
                u, iv = fstack[-1]
                nbrs = core_adj.get(u, [])
                if iv >= len(nbrs):
                    fstack.pop()
                    pstack.pop()
                    c_color[u] = 2
                    continue
                fstack[-1] = (u, iv + 1)
                v = nbrs[iv]
                st = c_color.get(v, 0)
                if st == 1:
                    pos = pstack.index(v)
                    errors.append({"code": "CORE_KERNEL_DEPENDENCY_CYCLE", "cycle": pstack[pos:] + [v]})
                elif st == 0:
                    c_color[v] = 1
                    pstack.append(v)
                    fstack.append((v, 0))

    # 2. GeneratedLexicon 与词表 concepts.jsonl 的双向 core_refs 与假设依赖一致性校验
    for node in state["nodes"]:
        cat = str(node.get("cat") or "")
        cid = str(node["cid"])
        ident = _lean_ident(cid)
        if cat in ("P", "D"):
            decl_name = f"CaeAxioms.Generated.Concept_{ident}"
        elif cat == "H":
            decl_name = f"CaeAxioms.Generated.Hyp_{ident}"
        else:
            decl_name = f"CaeAxioms.Generated.thm_{ident}"

        if decl_name not in decl_used:
            errors.append({"code": "DECL_MISSING_IN_KERNEL_REPORT", "cid": cid, "decl": decl_name})
            continue
        checked += 1
        used_set = {str(u) for u in (decl_used.get(decl_name) or [])}
        sig = node.get("lean_sig") or {}

        own_declared_tops: set[str] = set()
        for ref in sig.get("core_refs") or []:
            rstr = str(ref).strip()
            if not rstr:
                continue
            rtop = _core_top_symbol(rstr)
            if rtop:
                own_declared_tops.add(rtop)
            if rstr not in used_set and not any(u.startswith(rstr + ".") for u in used_set):
                errors.append({
                    "code": "KERNEL_CORE_REF_UNUSED",
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "decl": decl_name,
                    "declared_ref": rstr,
                    "actual_used": sorted(used_set),
                })

        upstream_cids = set(closure.get(cid, {}).get("upstream_cids") or [])
        upstream_declared_tops: set[str] = set()
        for up_cid in upstream_cids:
            up_sig = (by_cid.get(up_cid) or {}).get("lean_sig") or {}
            for uref in up_sig.get("core_refs") or []:
                utop = _core_top_symbol(str(uref).strip())
                if utop:
                    upstream_declared_tops.add(utop)
        allowed_core_tops = own_declared_tops | upstream_declared_tops
        actual_core_tops = {t for u in used_set if (t := _core_top_symbol(u))}
        undeclared_tops = sorted(actual_core_tops - allowed_core_tops)
        if undeclared_tops:
            errors.append({
                "code": "KERNEL_UNDECLARED_CORE_REF",
                "cid": cid,
                "name_zh": node.get("name_zh", ""),
                "decl": decl_name,
                "undeclared_core_refs": undeclared_tops,
                "allowed_core_refs": sorted(allowed_core_tops),
            })

        # 生成声明实际使用的 Core 声明须满足四环三级扇区防倒灌：纯逻辑根仅限使用逻辑根 Core 声明，
        # 纯数学核心 4 扇区禁物理统计演化与离散载体，平衡统计热力学禁时空动力学与连续演化及离散载体，
        # 全部 12 个上游非离散载体扇区不得使用有限计算机器或晚绑定求积载体扇区的 Core 声明
        node_raw_facets = [str(f) for f in (node.get("facets") or [])]
        node_primary_facet = node_raw_facets[0] if node_raw_facets else ""
        node_is_lroot = _is_logic_root_node(node)
        for used_top in sorted(actual_core_tops):
            used_facet = active_core_facets.get(used_top)
            if used_facet is None:
                continue
            violated = _classify_core_sector_backflow(
                node_primary_facet,
                used_facet,
                is_logic_root=node_is_lroot,
            )
            if violated:
                errors.append({
                    "code": "KERNEL_CORE_REF_FACET_VIOLATION",
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "decl": decl_name,
                    "rule": violated,
                    "node_facet": node_primary_facet,
                    "used_core": used_top,
                    "used_facet": used_facet,
                })

        # 校验 GeneratedLexicon 内部跨声明引用不越出词表上游闭包，且 Hyp_<cid> 仅与声明一致
        actual_hyps: set[str] = set()
        for u in used_set:
            m_gen = re.match(r"^CaeAxioms\.Generated\.(Concept|Hyp|thm)_(h_[0-9a-f]{12})(?:\.|$)", u)
            if not m_gen:
                continue
            gkind, gcid = m_gen.group(1), m_gen.group(2)
            if gcid == cid:
                continue
            if gcid not in upstream_cids:
                errors.append({
                    "code": "KERNEL_UNDECLARED_GENERATED_DEP",
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "decl": decl_name,
                    "undeclared_dep_cid": gcid,
                    "used_const": u,
                })
            if gkind == "Hyp":
                actual_hyps.add(gcid)

        if cat == "T":
            direct_h_conds = {
                str(c) for c in (node.get("conditions") or [])
                if by_cid.get(str(c), {}).get("cat") == "H"
            }
            if actual_hyps != direct_h_conds:
                errors.append({
                    "code": "KERNEL_HYPOTHESIS_DEPENDENCY_MISMATCH",
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "decl": decl_name,
                    "lexicon_hyp_cids": sorted(direct_h_conds),
                    "kernel_hyp_cids": sorted(actual_hyps),
                })
        elif cat == "H":
            upstream_hyps = {h for h in (closure.get(cid, {}).get("inherited_hypotheses") or []) if h != cid}
            if not actual_hyps.issubset(upstream_hyps):
                errors.append({
                    "code": "KERNEL_HYPOTHESIS_DEPENDENCY_MISMATCH",
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "decl": decl_name,
                    "expected_upstream_hyps": sorted(upstream_hyps),
                    "kernel_hyp_cids": sorted(actual_hyps),
                })
        elif actual_hyps:
            errors.append({
                "code": "KERNEL_HYPOTHESIS_DEPENDENCY_MISMATCH",
                "cid": cid,
                "name_zh": node.get("name_zh", ""),
                "decl": decl_name,
                "lexicon_hyp_cids": [],
                "kernel_hyp_cids": sorted(actual_hyps),
            })

    # 3. 全模块根逻辑扇区内核算术载体纯洁性（零 Int/Nat/Bool）与纯逻辑根见证常量依赖隔离校验
    wit_mod = all_mods.get("CaseWitnesses")
    if isinstance(wit_mod, dict) and isinstance(wit_mod.get("decl_used_constants"), dict):
        wit_used_map: dict[str, list[str]] = wit_mod["decl_used_constants"]
        for wdecl in sorted(active_logic_root_witnesses):
            for u in wit_used_map.get(wdecl) or []:
                ustr = str(u)
                u_top = _core_top_symbol(ustr)
                if u_top and active_core_facets.get(u_top) != LOGIC_ROOT_FACET:
                    errors.append({
                        "code": "LOGIC_ROOT_WITNESS_DEPENDENCY_VIOLATION",
                        "decl": wdecl,
                        "used_symbol": u_top,
                        "used_facet": active_core_facets.get(u_top, "unregistered"),
                    })
                elif ustr.startswith("CaeAxioms.Generated."):
                    m_wg = re.match(
                        r"^CaeAxioms\.Generated\.(?:Concept|Hyp|thm|hyp)_(h_[0-9a-f]{12})(?:_nonempty|\..*|$)",
                        ustr,
                    )
                    if not m_wg or m_wg.group(1) not in by_cid or not _is_logic_root_node(by_cid[m_wg.group(1)]):
                        errors.append({
                            "code": "LOGIC_ROOT_WITNESS_DEPENDENCY_VIOLATION",
                            "decl": wdecl,
                            "used_symbol": ustr,
                            "used_facet": "non_logic_generated",
                        })

    for mname, mod_obj in all_mods.items():
        arith_map = mod_obj.get("decl_used_arith_carriers")
        if not isinstance(arith_map, dict):
            continue
        for dname, carriers in arith_map.items():
            if not carriers:
                continue
            dstr = str(dname)
            is_lroot_decl = False
            if mname == "CoreSignatures":
                d_top = _core_top_symbol(dstr)
                is_lroot_decl = active_core_facets.get(d_top or dstr) == LOGIC_ROOT_FACET
            elif mname == "GeneratedLexicon":
                m_g = re.match(r"^CaeAxioms\.Generated\.(?:Concept|Hyp|thm|hyp)_(h_[0-9a-f]{12})(?:_nonempty|\..*|$)", dstr)
                if m_g and m_g.group(1) in by_cid:
                    is_lroot_decl = _is_logic_root_node(by_cid[m_g.group(1)])
            elif mname == "CaseWitnesses":
                is_lroot_decl = dstr in active_logic_root_witnesses
            if is_lroot_decl:
                errors.append({
                    "code": "LOGIC_ROOT_KERNEL_ARITH_POLLUTION",
                    "module": mname,
                    "decl": dstr,
                    "carriers": [str(c) for c in carriers],
                })

    return {"ok": len(errors) == 0, "checked_declarations": checked, "errors": errors}


def _strip_slice_suffix(term: str) -> str:
    stem = term.strip()
    changed = True
    while changed:
        changed = False
        for suf in _SLICE_SUFFIXES:
            if stem.endswith(suf) and len(stem) - len(suf) >= 3:
                stem = stem[:-len(suf)]
                changed = True
                break
    return stem


def _extract_slice_tokens(query_text: str) -> list[str]:
    norm = _normalize_scan_text(query_text or "")
    toks: list[str] = []
    for m_cid in _SLICE_CASE_ID_FIND_RE.finditer(norm):
        cid_tok = m_cid.group(0).upper()
        if cid_tok not in toks:
            toks.append(cid_tok)
    norm_wo_cid = _SLICE_CASE_ID_FIND_RE.sub(" ", norm)
    raw_parts = [p.strip() for p in _SLICE_SPLIT_RE.split(norm_wo_cid) if p.strip()]
    for p in raw_parts:
        if len(p) >= 2 and p.casefold() not in _SLICE_ASCII_STOPWORDS and p not in toks:
            toks.append(p)
        stem = _strip_slice_suffix(p)
        if stem != p and len(stem) >= 2 and stem.casefold() not in _SLICE_ASCII_STOPWORDS and stem not in toks:
            toks.append(stem)
        if len(p) >= 4 and _SLICE_CONJ_SPLIT_RE.search(p):
            for sub_raw in _SLICE_CONJ_SPLIT_RE.split(p):
                sub = sub_raw.strip()
                if len(sub) >= 2 and sub.casefold() not in _SLICE_ASCII_STOPWORDS and sub not in toks:
                    toks.append(sub)
                sub_stem = _strip_slice_suffix(sub)
                if (
                    sub_stem != sub
                    and len(sub_stem) >= 2
                    and sub_stem.casefold() not in _SLICE_ASCII_STOPWORDS
                    and sub_stem not in toks
                ):
                    toks.append(sub_stem)
        for m_asc in _SLICE_ASCII_TOK_RE.finditer(p):
            atok = m_asc.group(0)
            if atok.casefold() not in _SLICE_ASCII_STOPWORDS and atok not in toks:
                toks.append(atok)
    return toks


def slice_lexicon(
    lexicon_dir: Path,
    query_text: str,
    cases_path: Path | None = None,
    lean_dir: Path | None = None,
    *,
    kind_filter: str = "",
    pack_filter: str = "",
    axis_filter: str = "",
    limit: int = 10,
) -> dict[str, Any]:
    """按输入文本（含中英文分词与尾缀剥离容错）、逻辑形态、机制分册或消解轴抽取上游依赖子图与关联逻辑案例，并回填命中案例的概念闭包。"""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        return {
            "ok": False,
            "errors": [{"code": "INVALID_SLICE_LIMIT", "limit": limit, "detail": "切片案例条数上限 limit 必须为不小于 1 的整数"}],
            "matched": [],
            "subgraph": [],
            "matched_cases": [],
        }
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        return {"ok": False, "errors": state["errors"], "matched": [], "subgraph": [], "matched_cases": []}

    raw_cases: list[dict[str, Any]] = []
    if cases_path is not None:
        case_state = verify_cases(lexicon_dir, cases_path, lean_dir=lean_dir)
        if not case_state["ok"]:
            return {
                "ok": False,
                "errors": case_state["errors"],
                "matched": [],
                "subgraph": [],
                "matched_cases": [],
            }
        raw_cases = case_state["cases"]

    by_cid = state["by_cid"]
    surface_index: dict[str, list[str]] = state["surface_index"]
    closure = state["closure"]

    q_norm = _normalize_scan_text(query_text or "")
    q_tokens = _extract_slice_tokens(query_text)
    q_tokens_cf = [t.casefold() for t in q_tokens]

    matched_cids: list[str] = []
    matched_surfaces: list[dict[str, Any]] = []
    exact_matched_set: set[str] = set()

    for s, cids in sorted(surface_index.items(), key=lambda kv: len(kv[0]), reverse=True):
        if s and (s in query_text or s in q_norm):
            matched_surfaces.append({"surface": s, "cids": cids, "polysemous": len(cids) >= 2, "match_mode": "exact"})
            for c in cids:
                if c not in exact_matched_set:
                    exact_matched_set.add(c)
                    matched_cids.append(c)

    # 受控分词与尾缀剥离容错检索（含 Lean 声明与 core_refs 精确标识符匹配）
    fuzzy_scores: dict[str, int] = {}
    fuzzy_surface_hits: dict[str, list[str]] = {}
    for s, cids in surface_index.items():
        stem = _strip_slice_suffix(s)
        if len(stem) >= 3 and stem != s and stem in q_norm:
            for c in cids:
                if c not in exact_matched_set:
                    fuzzy_scores[c] = fuzzy_scores.get(c, 0) + 6
                    fuzzy_surface_hits.setdefault(stem, []).append(c)
        for qtok in q_tokens:
            if qtok == s:
                continue
            if not qtok.isascii() and len(qtok) >= 3 and (qtok in s or (len(stem) >= 3 and qtok in stem)):
                for c in cids:
                    if c not in exact_matched_set:
                        fuzzy_scores[c] = fuzzy_scores.get(c, 0) + 3
                        fuzzy_surface_hits.setdefault(qtok, []).append(c)

    if q_tokens_cf:
        for node in state["nodes"]:
            c = str(node["cid"])
            if c in exact_matched_set:
                continue
            lb = str(node.get("lean_binding") or "").casefold()
            core_refs_short = [str(r).rsplit(".", 1)[-1].casefold() for r in ((node.get("lean_sig") or {}).get("core_refs") or [])]
            for qtok_orig, qtok_cf in zip(q_tokens, q_tokens_cf):
                if len(qtok_cf) < 3 or not qtok_orig.isascii() or qtok_cf in _SLICE_ASCII_STOPWORDS:
                    continue
                if _LOCAL_CASE_ID_RE.fullmatch(qtok_orig.upper()):
                    continue
                if qtok_cf == lb or qtok_cf in lb or any(qtok_cf in cr for cr in core_refs_short):
                    fuzzy_scores[c] = fuzzy_scores.get(c, 0) + 6
                    fuzzy_surface_hits.setdefault(qtok_orig, []).append(c)

    for c, sc in sorted(fuzzy_scores.items(), key=lambda kv: (-kv[1], kv[0])):
        if sc >= 3 and c not in matched_cids:
            matched_cids.append(c)
    for tok, cids_hit in sorted(fuzzy_surface_hits.items(), key=lambda kv: len(kv[0]), reverse=True):
        uniq_cids = list(dict.fromkeys(cids_hit))
        if uniq_cids:
            matched_surfaces.append({
                "surface": tok,
                "cids": uniq_cids,
                "polysemous": len(uniq_cids) >= 2,
                "match_mode": "stem_or_token",
            })

    keep: set[str] = set(matched_cids)
    for c in matched_cids:
        keep.update(closure[c]["upstream_cids"])

    matched_cases: list[dict[str, Any]] = []
    matched_case_rows: list[dict[str, Any]] = []
    kf = kind_filter.strip()
    pf = pack_filter.strip()
    af = axis_filter.strip()
    has_struct_filter = bool(kf or pf or af)
    eff_limit = max(1, int(limit)) if limit else 10
    if raw_cases:
        matched_set = set(matched_cids)
        scored: list[tuple[int, str, dict[str, Any]]] = []
        q_strip = query_text.strip()
        q_strip_cf = q_strip.casefold()
        exact_case_id_query = bool(q_strip and _LOCAL_CASE_ID_RE.fullmatch(q_strip.upper()))
        for row in raw_cases:
            if kf and str(row.get("kind") or "") != kf:
                continue
            if pf and str(row.get("mechanism_pack") or "") != pf:
                continue
            if af:
                pa = row.get("paradox_anatomy") if isinstance(row.get("paradox_anatomy"), dict) else {}
                if str(pa.get("resolution_axis") or "") != af:
                    continue
            row_cid_cf = str(row.get("case_id") or "").casefold()
            if exact_case_id_query:
                if row_cid_cf == q_strip_cf:
                    scored.append((10, str(row.get("case_id") or ""), row))
                continue
            c_cids = {str(x) for x in (row.get("concept_cids") or [])}
            score = 3 * len(c_cids & matched_set) + len(c_cids & (keep - matched_set))
            title = str(row.get("title") or "")
            claim = str(row.get("claim") or "")
            lean_thms_short = [str(t).rsplit(".", 1)[-1].casefold() for t in (row.get("lean_theorems") or [])]
            if q_strip and q_strip_cf == row_cid_cf:
                score += 6
            if q_strip and (q_strip in title or q_strip in claim):
                score += 4
            if q_strip and q_strip.isascii() and len(q_strip_cf) >= 3 and q_strip_cf not in _SLICE_ASCII_STOPWORDS:
                q_short = q_strip_cf.rsplit(".", 1)[-1]
                if any(q_short in t for t in lean_thms_short):
                    score += 5
            for qtok_orig, qtok_cf in zip(q_tokens, q_tokens_cf):
                if qtok_orig == q_strip:
                    continue
                if _LOCAL_CASE_ID_RE.fullmatch(qtok_orig.upper()) and qtok_cf == row_cid_cf:
                    score += 6
                elif not qtok_orig.isascii() and len(qtok_orig) >= 3 and (qtok_orig in title or qtok_orig in claim):
                    score += 2
                elif qtok_orig.isascii() and len(qtok_cf) >= 3 and qtok_cf not in _SLICE_ASCII_STOPWORDS:
                    q_short = qtok_cf.rsplit(".", 1)[-1]
                    if any(q_short in t for t in lean_thms_short):
                        score += 4
            if score > 0 or (has_struct_filter and (not q_strip or q_strip == "*")):
                scored.append((score, str(row.get("case_id") or ""), row))
        scored.sort(key=lambda item: (-item[0], item[1]))
        for _, _, row in scored[:eff_limit]:
            matched_case_rows.append(row)
            item: dict[str, Any] = {
                "case_id": row.get("case_id", ""),
                "kind": row.get("kind", ""),
                "mechanism_pack": row.get("mechanism_pack", ""),
                "verification_status": row.get("verification_status", ""),
                "title": row.get("title", ""),
                "claim": row.get("claim", ""),
                "concept_cids": row.get("concept_cids", []),
                "lean_theorems": row.get("lean_theorems", []),
                "missing_premises": row.get("missing_premises", []),
                "repair": row.get("repair", ""),
            }
            if row.get("countermodel_scope"):
                item["countermodel_scope"] = row["countermodel_scope"]
            if row.get("failure_locus"):
                item["failure_locus"] = row["failure_locus"]
            if isinstance(row.get("paradox_anatomy"), dict):
                item["paradox_anatomy"] = row["paradox_anatomy"]
            if row.get("erratum_kind"):
                item["erratum_kind"] = row["erratum_kind"]
            matched_cases.append(item)

    # 当案例命中时，自动将其关联 concept_cids 及上游依赖闭包单向回填至 subgraph
    pre_backfill = set(keep)
    for row in matched_case_rows:
        for cc in row.get("concept_cids") or []:
            cstr = str(cc)
            if cstr in by_cid:
                keep.add(cstr)
                keep.update(closure[cstr]["upstream_cids"])
    backfilled_cids = sorted(keep - pre_backfill)

    subgraph = []
    for node in state["nodes"]:
        c = node["cid"]
        if c not in keep:
            continue
        subgraph.append({
            "cid": c,
            "topo_depth": closure[c]["topo_depth"],
            "facets": node.get("facets", []),
            "throughlines": node.get("throughlines", []),
            "gclass": node["gclass"],
            "cat": node["cat"],
            "name_zh": node["name_zh"],
            "aliases": node.get("aliases", []),
            "disambiguation": node.get("disambiguation", ""),
            "params": node.get("params", []),
            "inherited_hypotheses": [
                {"cid": h, "name_zh": by_cid[h]["name_zh"]}
                for h in closure[c]["inherited_hypotheses"]
            ],
            "inherited_unspecified": closure[c]["inherited_unspecified"],
            "non_sequitur": node.get("non_sequitur", []),
        })

    return {
        "ok": True,
        "matched_surfaces": matched_surfaces,
        "backfilled_from_cases": backfilled_cids,
        "subgraph_count": len(subgraph),
        "subgraph": subgraph,
        "matched_cases": matched_cases,
    }


def _find_non_overlapping_hits(text: str, terms: list[str]) -> list[tuple[int, int, str]]:
    """按最长词优先扫描原文，返回互不重叠的 (start, end, surface) 命中区间。"""
    ordered = sorted({t for t in terms if t}, key=len, reverse=True)
    occupied = [False] * len(text)
    hits: list[tuple[int, int, str]] = []
    for term in ordered:
        start = 0
        tlen = len(term)
        while True:
            idx = text.find(term, start)
            if idx < 0:
                break
            end = idx + tlen
            start = idx + 1
            if term.isascii():
                if idx > 0 and _ASCII_IDENT_CHAR_RE.match(text[idx - 1]):
                    continue
                if end < len(text) and _ASCII_IDENT_CHAR_RE.match(text[end]):
                    continue
            if any(occupied[idx:end]):
                continue
            for pos in range(idx, end):
                occupied[pos] = True
            hits.append((idx, end, term))
    hits.sort(key=lambda x: x[0])
    return hits


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(ch, 0, start) for ch in ("。", "；", "\n", "！", "？"))
    right_candidates = [pos for ch in ("。", "；", "\n", "！", "？") if (pos := text.find(ch, end)) >= 0]
    right = min(right_candidates) if right_candidates else len(text)
    return text[left + 1:right]


def _has_nonempty_param(mapping: dict[str, Any], key: str) -> bool:
    if key not in mapping:
        return False
    val = mapping[key]
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (int, float, bool)):
        return True
    if isinstance(val, list):
        return len(val) > 0 and all(
            item is not None and (not isinstance(item, str) or bool(item.strip()))
            for item in val
        )
    if isinstance(val, dict):
        return len(val) > 0
    return False


def _render_audit_table(
    doc_name: str,
    doc_sha256: str,
    resolved_items: list[dict[str, Any]],
    used_hyps: list[dict[str, Any]],
    all_unspecified: list[str],
    *,
    has_unbound_prose: bool = False,
    domain_isolated_pairs: list[dict[str, Any]] | None = None,
) -> str:
    lines = [
        "## 前提假设与待定项核对表",
        "",
        f"- 核对文稿：`{doc_name}`（SHA-256 前 16 位：`{doc_sha256[:16]}`）",
        "",
        "### 一、正文受管概念核对明细",
        "",
        "| 原文词面 | 绑定概念（结构扇区·深度·类别） | 摘要编号 | 传递依赖假设 | 保留待定项 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in resolved_items:
        hyps = "、".join(item["inherited_hypotheses_names"]) if item["inherited_hypotheses_names"] else "无（纯逻辑或纯数学结论）"
        unspec = "、".join(item["inherited_unspecified"]) if item["inherited_unspecified"] else "无"
        facet_str = " / ".join(item.get("facets") or [])
        dscope = str(item.get("domain_scope") or DEFAULT_DOMAIN_SCOPE)
        scope_tag = f"，域={dscope}" if dscope != DEFAULT_DOMAIN_SCOPE else ""
        lines.append(
            f"| {item['surface']} | {item['name_zh']}（{facet_str}，Z={item.get('topo_depth', 0)}，{item['cat']}{scope_tag}） | `{item['cid']}` | {hyps} | {unspec} |"
        )
    lines.extend(["", "### 二、汇总声明的可选建模假设", ""])
    if not resolved_items:
        lines.append("- 未检出受管词表绑定（未覆盖文本不作无假设背书）。")
    else:
        if has_unbound_prose:
            lines.append("- 说明：仅针对已绑定受管词条汇总；文档含未绑定文本，不作全文无额外假设背书。")
        if used_hyps:
            for h in used_hyps:
                raw_h_scopes = [str(s) for s in (h.get("domain_scopes") or []) if s]
                sc_suffix = (
                    f"（限定子区域：`{', '.join(raw_h_scopes)}`）"
                    if (raw_h_scopes and DEFAULT_DOMAIN_SCOPE not in raw_h_scopes)
                    else ""
                )
                lines.append(f"- {h['name_zh']}（`{h['cid']}`）{sc_suffix}")
        else:
            lines.append("- 已绑定词条不含受管可选建模假设。")
    for iso in (domain_isolated_pairs or []):
        lines.append(f"- {iso['isolation_note_zh']}。")
    lines.extend(["", "### 三、尚未给定的待定项清单", ""])
    if not resolved_items:
        lines.append("- 未检出受管词表绑定（未覆盖文本不作无待定项背书）。")
    else:
        if has_unbound_prose:
            lines.append("- 说明：仅针对已绑定受管词条汇总；文档含未绑定文本，不作全文无额外待定项背书。")
        if all_unspecified:
            for u in all_unspecified:
                lines.append(f"- {u}")
        else:
            lines.append("- 已绑定词条不含受管待定项。")
    lines.append("")
    return "\n".join(lines)


def audit_document(
    lexicon_dir: Path,
    doc_path: Path,
    lexlock_path: Path | None = None,
) -> dict[str, Any]:
    """结合原始正文与配套 .lexlock.json 执行全文摘要校验、直扫违规检出与作用域前提及必填参数核对。"""
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        return {"ok": False, "violations": [{"code": "LEXICON_INVALID", "errors": state["errors"]}]}

    grammar = state["grammar"]
    by_cid: dict[str, dict[str, Any]] = state["by_cid"]
    surface_index: dict[str, list[str]] = state["surface_index"]
    closure = state["closure"]

    if not doc_path.is_file():
        return {"ok": False, "doc_path": str(doc_path), "violation_count": 1, "violations": [{"code": "DOC_NOT_FOUND", "path": str(doc_path)}]}
    try:
        raw_bytes = core.read_bounded_bytes(doc_path, 4 * 1024 * 1024)
        text = raw_bytes.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return {"ok": False, "doc_path": str(doc_path), "violation_count": 1, "violations": [{"code": "INVALID_DOC_FILE", "detail": str(exc)}]}
    doc_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    lock_data: dict[str, Any] = {}
    violations: list[dict[str, Any]] = []
    if lexlock_path is not None:
        if not lexlock_path.is_file():
            return {
                "ok": False,
                "doc_path": str(doc_path),
                "doc_sha256": doc_sha256,
                "violation_count": 1,
                "violations": [{"code": "LEXLOCK_NOT_FOUND", "path": str(lexlock_path)}],
            }
        try:
            parsed_lock = json.loads(core.read_bounded_bytes(lexlock_path, 4 * 1024 * 1024).decode("utf-8-sig"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            return {
                "ok": False,
                "doc_path": str(doc_path),
                "doc_sha256": doc_sha256,
                "violation_count": 1,
                "violations": [{"code": "INVALID_LEXLOCK_JSON", "path": str(lexlock_path), "detail": str(exc)}],
            }
        if not isinstance(parsed_lock, dict):
            return {
                "ok": False,
                "doc_path": str(doc_path),
                "doc_sha256": doc_sha256,
                "violation_count": 1,
                "violations": [{"code": "INVALID_LEXLOCK_JSON", "path": str(lexlock_path), "detail": "根节点必须为 JSON 对象"}],
            }
        lock_data = parsed_lock
        declared_sha = str(lock_data.get("doc_sha256") or "").strip()
        if not declared_sha:
            violations.append({"code": "MISSING_DOC_SHA256", "actual": doc_sha256})
        elif declared_sha != doc_sha256:
            violations.append({
                "code": "DOC_SHA256_MISMATCH",
                "declared": declared_sha,
                "actual": doc_sha256,
            })

    raw_scope = lock_data.get("scope")
    if raw_scope is not None and not isinstance(raw_scope, dict):
        violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "scope", "expected": "dict"})
        scope: dict[str, Any] = {}
    else:
        scope = raw_scope or {}
    raw_scope_params = scope.get("params")
    if raw_scope_params is not None and not isinstance(raw_scope_params, dict):
        violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "scope.params", "expected": "dict"})
        scope_params: dict[str, Any] = {}
    else:
        scope_params = raw_scope_params or {}
    scope_default_dscope = DEFAULT_DOMAIN_SCOPE
    if "domain_scope" in scope:
        parsed_sd = normalize_domain_scope(scope.get("domain_scope"))
        if parsed_sd is None:
            violations.append({"code": "INVALID_DOMAIN_SCOPE", "field": "scope.domain_scope", "value": scope.get("domain_scope")})
        else:
            scope_default_dscope = parsed_sd

    def _resolve_hyp_ref_str(hs: str, raw_entry: Any) -> str | None:
        if hs in by_cid:
            if by_cid[hs].get("cat") == "H":
                return hs
            violations.append({"code": "INVALID_SCOPE_HYPOTHESIS_REF", "ref": raw_entry, "reason": "not_category_H"})
            return None
        if hs in surface_index:
            cands_h = surface_index[hs]
            if len(cands_h) == 1 and by_cid[cands_h[0]].get("cat") == "H":
                return cands_h[0]
            violations.append({"code": "INVALID_SCOPE_HYPOTHESIS_REF", "ref": raw_entry, "reason": "ambiguous_or_not_H"})
            return None
        violations.append({"code": "INVALID_SCOPE_HYPOTHESIS_REF", "ref": raw_entry, "reason": "unknown"})
        return None

    scope_hyps: set[str] = set()
    explicit_scope_hyp_domains: dict[str, set[str]] = {}
    raw_scope_hyps = scope.get("hypotheses")
    if raw_scope_hyps is not None and not isinstance(raw_scope_hyps, list):
        violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "scope.hypotheses", "expected": "list"})
    else:
        for h_ref in raw_scope_hyps or []:
            if isinstance(h_ref, str):
                if not h_ref.strip():
                    violations.append({"code": "INVALID_SCOPE_HYPOTHESIS_REF", "ref": h_ref})
                    continue
                resolved_h = _resolve_hyp_ref_str(h_ref.strip(), h_ref)
                if resolved_h is not None:
                    scope_hyps.add(resolved_h)
                    for exp_h in expand_hypothesis_cone([resolved_h], closure, by_cid):
                        explicit_scope_hyp_domains.setdefault(exp_h, set()).add(scope_default_dscope)
            elif isinstance(h_ref, dict):
                extra_keys = set(h_ref.keys()) - {"cid", "ref", "hypothesis", "domain_scope"}
                raw_target = h_ref.get("cid") if "cid" in h_ref else (h_ref.get("ref") if "ref" in h_ref else h_ref.get("hypothesis"))
                if extra_keys or not isinstance(raw_target, str) or not raw_target.strip():
                    violations.append({"code": "INVALID_SCOPE_HYPOTHESIS_REF", "ref": h_ref})
                    continue
                h_dscope = scope_default_dscope
                if "domain_scope" in h_ref:
                    parsed_hd = normalize_domain_scope(h_ref.get("domain_scope"))
                    if parsed_hd is None:
                        violations.append({"code": "INVALID_DOMAIN_SCOPE", "field": "scope.hypotheses[].domain_scope", "value": h_ref.get("domain_scope")})
                        continue
                    h_dscope = parsed_hd
                resolved_h = _resolve_hyp_ref_str(raw_target.strip(), h_ref)
                if resolved_h is not None:
                    scope_hyps.add(resolved_h)
                    for exp_h in expand_hypothesis_cone([resolved_h], closure, by_cid):
                        explicit_scope_hyp_domains.setdefault(exp_h, set()).add(h_dscope)
            else:
                violations.append({"code": "INVALID_SCOPE_HYPOTHESIS_REF", "ref": h_ref})
                continue

    # 传递展开作用域声明的假设锥，确保子假设自动覆盖其父假设并阻断跨层级互斥冲突
    expanded_scope_hyps: set[str] = set(expand_hypothesis_cone(scope_hyps, closure, by_cid))

    # 构造零宽字符去污且保留原下标映射的扫描视图，并掩蔽围栏代码块与数学公式中的程度词
    raw_indices: list[int] = []
    clean_chars: list[str] = []
    for idx_ch, ch in enumerate(text):
        if _ZERO_WIDTH_RE.match(ch):
            continue
        code_pt = ord(ch)
        if 0xFF01 <= code_pt <= 0xFF5E:
            clean_chars.append(chr(code_pt - 0xFEE0))
        elif code_pt == 0x3000:
            clean_chars.append(" ")
        else:
            clean_chars.append(ch)
        raw_indices.append(idx_ch)
    scan_text = "".join(clean_chars)

    def _to_raw_span(cs: int, ce: int) -> list[int]:
        if not raw_indices or cs >= len(raw_indices):
            return [len(text), len(text)]
        rs = raw_indices[cs]
        re_pos = (raw_indices[ce - 1] + 1) if ce > cs else rs
        return [rs, re_pos]

    def _mask_fences_and_math(src: str) -> str:
        # Step A: CommonMark 围栏代码块（严格支持 CRLF、更长闭合围栏与反引号信息串约束，原位保留换行符偏移）
        out_lines: list[str] = []
        fence_char = ""
        fence_len = 0
        for ln in src.splitlines(keepends=True):
            body = ln.rstrip("\r\n")
            eol = ln[len(body):]
            if not fence_char:
                m_open = re.match(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$", body)
                if m_open and not (m_open.group(1)[0] == "`" and "`" in m_open.group(2)):
                    fence_char = m_open.group(1)[0]
                    fence_len = len(m_open.group(1))
                    out_lines.append((" " * len(body)) + eol)
                else:
                    out_lines.append(ln)
            else:
                out_lines.append((" " * len(body)) + eol)
                if re.match(rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", body):
                    fence_char = ""
                    fence_len = 0
        step_a = "".join(out_lines)

        # Step B: CommonMark 单反引号与多反引号行内代码片段屏蔽
        step_b = anchor_audit._mask_inline_code_spans(step_a)

        # Step C: LaTeX 数学公式屏蔽（展示公式 + 防货币符号吞噬中文正文的单一美元符公式）
        chars = list(step_b)
        for m in re.finditer(r"\$\$[\s\S]*?\$\$", step_b):
            for k in range(m.start(), m.end()):
                if chars[k] not in ("\n", "\r"):
                    chars[k] = " "
        step_c1 = "".join(chars)
        chars = list(step_c1)
        for m in re.finditer(r"(?<!\\)\$(?!\s|\$)([^$\r\n]+?)(?<!\s|\\)\$(?!\$)", step_c1):
            inner = m.group(1)
            cleaned_inner = re.sub(r"\\(?:text|mathrm|textbf|textit|operatorname)\s*\{[^{}]*\}", "", inner)
            if re.search(r"[\u4e00-\u9fff，。；：！？]", cleaned_inner):
                continue
            for k in range(m.start(), m.end()):
                if chars[k] not in ("\n", "\r"):
                    chars[k] = " "
        return "".join(chars)

    prose_scan_text = _mask_fences_and_math(scan_text)
    deg_scan_chars = list(prose_scan_text)
    for m_ext in _ANCHOR_MATH_EXTREMUM_GUARD_RE.finditer(prose_scan_text):
        for k in range(m_ext.start(), m_ext.end()):
            deg_scan_chars[k] = " "
    deg_scan_text = "".join(deg_scan_chars)

    # 1. 原文扫描禁用无定量程度修饰词（剥离代码围栏、公式与数学极值专名，不重叠计数）
    deg_terms = [str(x) for x in (grammar.get("banned_degree_modifiers") or [])]
    deg_hits = _find_non_overlapping_hits(deg_scan_text, deg_terms)
    for s, e, term in deg_hits:
        violations.append({"code": "BANNED_DEGREE_MODIFIER", "term": term, "span": _to_raw_span(s, e)})

    # 2. 索引配套核对文件中的显式绑定
    bindings_by_span: dict[tuple[int, int], dict[str, Any]] = {}
    raw_bindings = lock_data.get("bindings")
    if raw_bindings is not None and not isinstance(raw_bindings, list):
        violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "bindings", "expected": "list"})
        bindings_list: list[Any] = []
    else:
        bindings_list = raw_bindings or []
    for b in bindings_list:
        if not isinstance(b, dict):
            violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "bindings[]", "expected": "dict"})
            continue
        sp = b.get("span")
        if not (isinstance(sp, list) and len(sp) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in sp)):
            violations.append({"code": "INVALID_BINDING_SPAN", "binding": b})
            continue
        b_cid = str(b.get("cid") or "").strip()
        if not b_cid or b_cid not in by_cid:
            violations.append({"code": "INVALID_BINDING_CID", "span": sp, "cid": b_cid})
            continue
        s, e = sp[0], sp[1]
        surface = str(b.get("surface") or "")
        if s < 0 or e > len(text) or text[s:e] != surface:
            violations.append({
                "code": "BINDING_TEXT_MISMATCH",
                "span": [s, e],
                "declared_surface": surface,
                "actual_surface": text[s:e] if 0 <= s <= e <= len(text) else "",
            })
            continue
        if "domain_scope" in b:
            if normalize_domain_scope(b.get("domain_scope")) is None:
                violations.append({
                    "code": "INVALID_DOMAIN_SCOPE",
                    "field": "bindings[].domain_scope",
                    "span": [s, e],
                    "value": b.get("domain_scope"),
                })
                continue
        bindings_by_span[(s, e)] = b

    # 4. 扫描原文中全部受管表面词（全部多义词 + 全部已收录 G3/G5、H 类或携带继承假设的词条表面词）
    managed_surfaces: list[str] = []
    for surf, cids in surface_index.items():
        if len(cids) >= 2:
            managed_surfaces.append(surf)
        elif any(
            by_cid[c].get("gclass") in ("G3", "G5")
            or by_cid[c].get("cat") == "H"
            or bool((closure.get(c) or {}).get("inherited_hypotheses"))
            for c in cids
        ):
            managed_surfaces.append(surf)

    preps_cfg = grammar.get("g4_prepositions") or {}
    deriv_verbs = [str(x) for x in (grammar.get("illegal_hypothesis_derivation_verbs") or [])]
    deriv_neg_re = re.compile(r"(?:不可|不能|不得|无法|并不|并非|绝不|严禁)(?:由|从|据|推出|导出|证出|推得)")
    resolved_items: list[dict[str, Any]] = []
    used_hyp_cids: set[str] = set()
    binding_hyp_domains: dict[str, set[str]] = {}
    used_unspecified: list[str] = []
    consumed_binding_spans: set[tuple[int, int]] = set()
    covered_prose_spans: list[tuple[int, int]] = []

    for cs, ce, surf in _find_non_overlapping_hits(prose_scan_text, managed_surfaces):
        s, e = _to_raw_span(cs, ce)
        cands = surface_index.get(surf, [])
        binding = bindings_by_span.get((s, e))
        if binding is not None:
            consumed_binding_spans.add((s, e))

        # 多义词必须显式绑定消歧
        if len(cands) >= 2:
            if binding is None:
                violations.append({
                    "code": "UNDISAMBIGUATED_POLYSEMY",
                    "term": surf,
                    "span": [s, e],
                    "candidates": [
                        {"cid": c, "name_zh": by_cid[c]["name_zh"], "disambiguation": by_cid[c].get("disambiguation", "")}
                        for c in cands
                    ],
                })
                continue
            chosen_cid = str(binding.get("cid") or "")
            if chosen_cid not in cands:
                violations.append({"code": "BINDING_CID_MISMATCH", "term": surf, "span": [s, e], "cid": chosen_cid})
                continue
        else:
            chosen_cid = cands[0]
            if binding is not None and str(binding.get("cid") or chosen_cid) != chosen_cid:
                violations.append({
                    "code": "BINDING_CID_MISMATCH",
                    "term": surf,
                    "span": [s, e],
                    "cid": binding.get("cid"),
                })
                continue

        node = by_cid[chosen_cid]
        local_args = binding.get("args") if (binding and isinstance(binding.get("args"), dict)) else {}
        sent = _sentence_around(text, s, e)

        # 检出将可选建模假设 H 表述为“由/从/据…推出/导出…”的越界句式（豁免明确否定句，严格限于当前分句内）
        if node.get("cat") == "H" and deriv_verbs:
            before = re.split(r"[。！？；\r\n]", prose_scan_text[max(0, cs - 32):cs])[-1]
            if any(p in before for p in ("由", "从", "据")) and any(v in before for v in deriv_verbs) and not deriv_neg_re.search(before):
                violations.append({
                    "code": "ILLEGAL_HYPOTHESIS_DERIVATION",
                    "term": surf,
                    "cid": chosen_cid,
                    "name_zh": node["name_zh"],
                    "span": [s, e],
                })

        # 检出全部受管 G3/G5 词项的必填参数与介词槽位（统一拒绝 None 与空字符串）
        for p in node.get("params") or []:
            pname = str(p.get("name") or "")
            prep = str(p.get("prep") or "")
            provided = _has_nonempty_param(local_args, pname) or _has_nonempty_param(scope_params, pname)
            if not provided and prep and prep in preps_cfg:
                pat = preps_cfg[prep].get("pattern") or ""
                if pat and re.search(pat, sent):
                    provided = True
            if not provided:
                if prep:
                    violations.append({
                        "code": "MISSING_REQUIRED_PREPOSITION_SLOT",
                        "term": surf,
                        "cid": chosen_cid,
                        "param": pname,
                        "prep": prep,
                        "label": preps_cfg.get(prep, {}).get("label", prep),
                        "span": [s, e],
                    })
                else:
                    violations.append({
                        "code": "MISSING_REQUIRED_PARAM",
                        "term": surf,
                        "cid": chosen_cid,
                        "param": pname,
                        "span": [s, e],
                    })

        # 检出传递依赖的可选建模假设是否已在作用域声明（含子假设传递展开与 domain_scope 分域一致性）
        eff_dscope = (
            normalize_domain_scope(binding.get("domain_scope"), default=scope_default_dscope)
            if (binding is not None and "domain_scope" in binding)
            else scope_default_dscope
        ) or scope_default_dscope
        inh_hyps = expand_hypothesis_cone([chosen_cid], closure, by_cid)
        for hcid in inh_hyps:
            used_hyp_cids.add(hcid)
            binding_hyp_domains.setdefault(hcid, set()).add(eff_dscope)
            if hcid not in expanded_scope_hyps:
                violations.append({
                    "code": "UNDECLARED_HYPOTHESIS",
                    "term": surf,
                    "cid": chosen_cid,
                    "hypothesis_cid": hcid,
                    "hypothesis_name": by_cid[hcid]["name_zh"],
                    "span": [s, e],
                })
            elif hcid in explicit_scope_hyp_domains:
                allowed_dscopes = explicit_scope_hyp_domains[hcid]
                if DEFAULT_DOMAIN_SCOPE not in allowed_dscopes and eff_dscope not in allowed_dscopes:
                    violations.append({
                        "code": "HYPOTHESIS_DOMAIN_SCOPE_MISMATCH",
                        "term": surf,
                        "cid": chosen_cid,
                        "hypothesis_cid": hcid,
                        "hypothesis_name": by_cid[hcid]["name_zh"],
                        "binding_domain_scope": eff_dscope,
                        "declared_domain_scopes": sorted(allowed_dscopes),
                        "span": [s, e],
                    })

        inh_unspec = closure[chosen_cid]["inherited_unspecified"]
        for u in inh_unspec:
            if u not in used_unspecified:
                used_unspecified.append(u)

        covered_prose_spans.append((cs, ce))
        resolved_items.append({
            "surface": surf,
            "span": [s, e],
            "cid": chosen_cid,
            "name_zh": node["name_zh"],
            "facets": node.get("facets", []),
            "topo_depth": closure[chosen_cid]["topo_depth"],
            "cat": node["cat"],
            "domain_scope": eff_dscope,
            "inherited_hypotheses": inh_hyps,
            "inherited_hypotheses_names": [by_cid[h]["name_zh"] for h in inh_hyps],
            "inherited_unspecified": inh_unspec,
        })

    # 检出 .lexlock.json 中未被任何受管扫描消费的孤立绑定
    for sp_key, orphan_b in sorted(bindings_by_span.items()):
        if sp_key not in consumed_binding_spans:
            violations.append({
                "code": "ORPHAN_LEXLOCK_BINDING",
                "span": [sp_key[0], sp_key[1]],
                "surface": str(orphan_b.get("surface") or ""),
                "cid": str(orphan_b.get("cid") or ""),
            })

    # 5. 核对 .lexlock.json 中可选声明的反例三级作用域与形式化验证状态（防越权放大与未编译误称已证）
    raw_cms = lock_data.get("counterexamples")
    if raw_cms is not None and not isinstance(raw_cms, list):
        violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "counterexamples", "expected": "list"})
        cms_list: list[Any] = []
    else:
        cms_list = raw_cms or []
    for cm in cms_list:
        if not isinstance(cm, dict):
            violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "counterexamples[]", "expected": "dict"})
            continue
        cm_scope = str(cm.get("scope") or "").strip()
        if cm_scope not in VALID_COUNTERMODEL_SCOPES:
            violations.append({"code": "INVALID_COUNTERMODEL_SCOPE", "label": cm.get("label", ""), "scope": cm_scope})
        elif cm_scope in ("open_premise_guard", "intermediate_lemma") and cm.get("claims_target_refutation") is True:
            violations.append({
                "code": "INVALID_COUNTERMODEL_SCOPE_ESCALATION",
                "label": cm.get("label", ""),
                "scope": cm_scope,
            })
    raw_fcs = lock_data.get("formal_claims")
    if raw_fcs is not None and not isinstance(raw_fcs, list):
        violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "formal_claims", "expected": "list"})
        fcs_list: list[Any] = []
    else:
        fcs_list = raw_fcs or []
    for fc in fcs_list:
        if not isinstance(fc, dict):
            violations.append({"code": "INVALID_LEXLOCK_FIELD", "field": "formal_claims[]", "expected": "dict"})
            continue
        vstat = str(fc.get("verification_status") or "").strip()
        if vstat not in VALID_VERIFICATION_STATUSES:
            violations.append({"code": "INVALID_VERIFICATION_STATUS", "label": fc.get("label", ""), "verification_status": vstat})
        elif fc.get("claimed_proved") is True and vstat != "KERNEL_VERIFIED":
            violations.append({
                "code": "UNVERIFIED_FORMAL_PROOF_CLAIM",
                "label": fc.get("label", ""),
                "verification_status": vstat,
            })

    combined_hyp_domains: dict[str, set[str]] = {}
    for h_used, dset in binding_hyp_domains.items():
        combined_hyp_domains.setdefault(h_used, set()).update(dset)
    for h_decl, dset in explicit_scope_hyp_domains.items():
        combined_hyp_domains.setdefault(h_decl, set()).update(dset)
    for h_unscoped in expanded_scope_hyps:
        if h_unscoped not in combined_hyp_domains:
            combined_hyp_domains[h_unscoped] = {scope_default_dscope}

    mutex_conflicts, domain_isolated_pairs = analyze_scoped_mutex_conflicts(combined_hyp_domains, grammar)
    for mc in mutex_conflicts:
        violations.append({
            "code": "CHAIN_HYPOTHESIS_CONTRADICTION",
            "cid_a": mc["cid_a"],
            "name_a": by_cid[mc["cid_a"]]["name_zh"],
            "cid_b": mc["cid_b"],
            "name_b": by_cid[mc["cid_b"]]["name_zh"],
            "scopes_a": mc["scopes_a"],
            "scopes_b": mc["scopes_b"],
            "overlap_scopes": mc["overlap_scopes"],
            "reason_zh": mc["reason_zh"],
        })

    rem_prose_chars = list(prose_scan_text)
    for cov_s, cov_e in covered_prose_spans:
        for k in range(max(0, cov_s), min(len(rem_prose_chars), cov_e)):
            rem_prose_chars[k] = " "
    has_unbound_prose = bool(re.search(r"[\u4e00-\u9fffA-Za-z0-9\u0370-\u03ff\u2200-\u22ff]", "".join(rem_prose_chars)))

    used_hyps_list = [
        {
            "cid": h,
            "name_zh": by_cid[h]["name_zh"],
            "domain_scopes": sorted(combined_hyp_domains.get(h, {DEFAULT_DOMAIN_SCOPE})),
        }
        for h in sorted(used_hyp_cids)
    ]
    used_unspecified.sort()
    table_md = _render_audit_table(
        doc_path.name,
        doc_sha256,
        resolved_items,
        used_hyps_list,
        used_unspecified,
        has_unbound_prose=has_unbound_prose,
        domain_isolated_pairs=domain_isolated_pairs,
    )

    return {
        "ok": len(violations) == 0,
        "doc_path": str(doc_path),
        "doc_sha256": doc_sha256,
        "violation_count": len(violations),
        "violations": violations,
        "resolved": resolved_items,
        "has_unbound_prose": has_unbound_prose,
        "used_hypotheses": used_hyps_list,
        "domain_isolated_mutex_pairs": domain_isolated_pairs,
        "inherited_unspecified": used_unspecified,
        "audit_table_md": table_md,
    }

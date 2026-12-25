# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""三维单向无环公理图零外链离线交互式全貌视图与极简结构矢量图单源导出模块。"""

from __future__ import annotations

import html
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.axioms import case_audit, lexicon_engine
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import case_audit  # type: ignore[no-redef]
    import core  # type: ignore[no-redef]
    import lexicon_engine  # type: ignore[no-redef]

_LEAN_STRUCT_RE = re.compile(
    r"^\s*(?:(private|protected)\s+)?structure\s+([A-Za-z_][A-Za-z0-9_'.]*)(?=\s|[:(\[{]|$)"
)
_LEAN_DOC_OPEN_RE = re.compile(r"^\s*/--(.*)$")
_ALLOWED_LEAN_AXIOMS: tuple[str, ...] = ("propext", "Classical.choice", "Quot.sound")

_FACET_ORDER: tuple[str, ...] = (
    "logic_identifiability",
    "algebra_operator",
    "diff_geom_measure",
    "measure_stochastic",
    "param_manifold_nlp",
    "functional_metric_space",
    "relativity_spacetime",
    "quantum_operator",
    "rational_mechanics",
    "statistical_thermodynamics",
    "chaos_multiscale",
    "continuous_dae_pde",
    "finite_machine_arith",
    "carrier_poly_vv",
)

_THROUGHLINES_ORDER: tuple[str, ...] = (
    "knowability",
    "finite_machine",
    "error_residual",
    "cost_vs_cert",
)

# 14 个学科扇区在 3D 水平面 (X, Y) 上的四环镜像对称坐标（顶心 1 + 内环正五边形 5 + 外环交错正六边形 6 + 深层双侧合流 2）
_FACET_RING_POS: dict[str, tuple[float, float]] = {
    "logic_identifiability": (0.0, 0.0),
    "algebra_operator": (-157.0, -51.0),
    "diff_geom_measure": (0.0, -165.0),
    "measure_stochastic": (157.0, -51.0),
    "param_manifold_nlp": (97.0, 133.5),
    "functional_metric_space": (-97.0, 133.5),
    "relativity_spacetime": (-150.0, -260.0),
    "quantum_operator": (-300.0, 0.0),
    "rational_mechanics": (150.0, -260.0),
    "statistical_thermodynamics": (300.0, 0.0),
    "chaos_multiscale": (-150.0, 260.0),
    "continuous_dae_pde": (150.0, 260.0),
    "finite_machine_arith": (-90.0, 20.0),
    "carrier_poly_vv": (90.0, 20.0),
}


def _clean_doc_text(raw: str) -> str:
    text = raw.strip()
    if text.startswith("/--"):
        text = text[3:]
    if text.endswith("-/"):
        text = text[:-2]
    return re.sub(r"\s+", " ", text).strip()


def _extract_leading_doc_map(raw_lines: list[str]) -> dict[int, str]:
    doc_by_end_line: dict[int, str] = {}
    i = 0
    n = len(raw_lines)
    while i < n:
        line = raw_lines[i]
        m = _LEAN_DOC_OPEN_RE.match(line)
        if not m:
            i += 1
            continue
        buf = [line]
        end_idx = i
        if "-/" not in m.group(1):
            j = i + 1
            while j < n:
                buf.append(raw_lines[j])
                end_idx = j
                if "-/" in raw_lines[j]:
                    break
                j += 1
        doc_by_end_line[end_idx + 1] = _clean_doc_text("\n".join(buf))
        i = end_idx + 1
    return doc_by_end_line


def _find_attached_doc(raw_lines: list[str], doc_by_end_line: dict[int, str], decl_lineno: int) -> str:
    cursor = decl_lineno - 1
    while cursor >= 1:
        if cursor in doc_by_end_line:
            return doc_by_end_line[cursor]
        stripped = raw_lines[cursor - 1].strip()
        if not stripped or stripped.startswith("@[") or stripped in ("private", "protected", "noncomputable"):
            cursor -= 1
            continue
        break
    return ""


def _extract_lean_inventory(lean_dir: Path, by_cid: dict[str, dict[str, Any]]) -> dict[str, Any]:
    modules_out: list[dict[str, Any]] = []
    total_theorems = 0
    total_structs = 0
    for mod_name in ("CoreSignatures", "GeneratedLexicon", "CaseWitnesses"):
        fpath = lean_dir / f"{mod_name}.lean"
        if not fpath.is_file():
            modules_out.append({"module": mod_name, "theorem_count": 0, "struct_count": 0, "theorems": [], "structs": []})
            continue
        raw_src = core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig").replace("\r\n", "\n")
        raw_lines = raw_src.splitlines()
        cleaned_lines = lexicon_engine._strip_lean_comments_and_strings(raw_src).splitlines()
        doc_map = _extract_leading_doc_map(raw_lines)
        scope_stack: list[tuple[str, str]] = []
        pending_vis = ""
        theorems: list[dict[str, str]] = []
        structs: list[dict[str, str]] = []
        for lineno, line in enumerate(cleaned_lines, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            m_mod = lexicon_engine._LEAN_MOD_ONLY_RE.match(line)
            if m_mod:
                pending_vis = m_mod.group(1)
                continue
            m_ns = lexicon_engine._LEAN_NS_RE.match(line)
            if m_ns:
                pending_vis = ""
                for seg in (s for s in m_ns.group(1).split(".") if s):
                    scope_stack.append(("namespace", seg))
                continue
            m_sec = lexicon_engine._LEAN_SEC_RE.match(line)
            if m_sec:
                pending_vis = ""
                scope_stack.append(("section", m_sec.group(1) or ""))
                continue
            m_end = lexicon_engine._LEAN_END_RE.match(line)
            if m_end:
                pending_vis = ""
                lexicon_engine._pop_lean_end_scope(scope_stack, m_end.group(1) or "")
                continue
            m_thm = lexicon_engine._LEAN_DECL_RE.match(line)
            if m_thm:
                vis = m_thm.group(1) or pending_vis
                pending_vis = ""
                if vis == "private":
                    continue
                short = m_thm.group(3)
                prefix = ".".join(seg for kind, seg in scope_stack if kind == "namespace" and seg)
                qname = f"{prefix}.{short}" if prefix else short
                facet = lexicon_engine._resolve_theorem_facet(qname, by_cid) or "logic_identifiability"
                theorems.append({
                    "name": qname,
                    "short": short,
                    "facet": facet,
                    "doc": _find_attached_doc(raw_lines, doc_map, lineno),
                })
                continue
            m_st = _LEAN_STRUCT_RE.match(line)
            if m_st:
                vis = m_st.group(1) or pending_vis
                pending_vis = ""
                if vis == "private":
                    continue
                short = m_st.group(2)
                prefix = ".".join(seg for kind, seg in scope_stack if kind == "namespace" and seg)
                qname = f"{prefix}.{short}" if prefix else short
                facet = lexicon_engine._resolve_theorem_facet(qname, by_cid) or "logic_identifiability"
                structs.append({
                    "name": qname,
                    "short": short,
                    "facet": facet,
                    "doc": _find_attached_doc(raw_lines, doc_map, lineno),
                })
                continue
            if not stripped.startswith("@[") and stripped not in ("noncomputable", "unsafe", "partial"):
                pending_vis = ""
        total_theorems += len(theorems)
        total_structs += len(structs)
        modules_out.append({
            "module": mod_name,
            "theorem_count": len(theorems),
            "struct_count": len(structs),
            "theorems": theorems,
            "structs": structs,
        })
    return {
        "lean_version": "4.36.0",
        "allowed_axioms": list(_ALLOWED_LEAN_AXIOMS),
        "total_theorems": total_theorems,
        "total_structs": total_structs,
        "modules": modules_out,
    }


def build_panorama_payload(
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path,
    *,
    include_local: bool = False,
) -> dict[str, Any]:
    """从词表、案例库与 Lean 4.36.0 源码单源构建三维无环公理图完整载荷。"""
    lex_state = lexicon_engine.verify_lexicon(lexicon_dir)
    if not lex_state["ok"]:
        raise ValueError(f"受控词表核验失败，无法导出全貌视图: {lex_state['errors'][:3]}")
    case_state = lexicon_engine.verify_cases(
        lexicon_dir, cases_path, lean_dir=lean_dir, include_local=include_local
    )
    if not case_state["ok"]:
        raise ValueError(f"机制案例库核验失败，无法导出全貌视图: {case_state['errors'][:3]}")

    grammar = lex_state["grammar"]
    by_cid: dict[str, dict[str, Any]] = lex_state["by_cid"]
    closure: dict[str, dict[str, Any]] = lex_state["closure"]
    lean_inv = _extract_lean_inventory(lean_dir, by_cid)

    cases_by_cid: dict[str, list[str]] = {}
    case_title_map: dict[str, str] = {}
    case_thm_map: dict[str, list[str]] = {}
    cases_out: list[dict[str, Any]] = []
    for crow in case_state["cases"]:
        cid_case = str(crow["case_id"])
        ctitle = str(crow.get("title") or "")
        cthms = list(crow.get("lean_theorems") or [])
        case_title_map[cid_case] = ctitle
        case_thm_map[cid_case] = cthms
        for cc in crow.get("concept_cids") or []:
            cases_by_cid.setdefault(cc, []).append(cid_case)
        cases_out.append({
            "case_id": cid_case,
            "title": ctitle,
            "kind": str(crow.get("kind") or ""),
            "mechanism_pack": str(crow.get("mechanism_pack") or ""),
            "classification": case_audit._case_classification(crow),
            "concept_cids": list(crow.get("concept_cids") or []),
            "lean_theorems": cthms,
            "claim": str(crow.get("claim") or ""),
            "repair": str(crow.get("repair") or ""),
            "missing_premises": list(crow.get("missing_premises") or []),
        })

    # 按主扇区 + 拓扑深度生成确定性三维初始坐标（全现役 P/D/T/H 节点）
    active_nodes = list(lex_state["nodes"])
    max_depth = max(1, int(lex_state.get("max_topo_depth") or 1))

    by_facet_bucket: dict[str, list[dict[str, Any]]] = {f: [] for f in _FACET_ORDER}
    for n in active_nodes:
        pf = str((n.get("facets") or ["logic_identifiability"])[0])
        by_facet_bucket.setdefault(pf, []).append(n)

    init_pos: dict[str, tuple[float, float, float]] = {}
    for pf, bucket in by_facet_bucket.items():
        cx, cy = _FACET_RING_POS.get(pf, (0.0, 0.0))
        by_z: dict[int, list[dict[str, Any]]] = {}
        for n in bucket:
            z = int(closure[n["cid"]]["topo_depth"])
            by_z.setdefault(z, []).append(n)
        for z, grp in sorted(by_z.items()):
            grp_sorted = sorted(grp, key=lambda x: x["cid"])
            k = len(grp_sorted)
            local_r = 26.0 + min(52.0, k * 8.5) if k > 1 else 0.0
            for idx, n in enumerate(grp_sorted):
                ang = (2.0 * math.pi * idx / max(1, k)) + (z * 0.45)
                nx = cx + local_r * math.cos(ang)
                ny = cy + local_r * math.sin(ang)
                nz = (z - max_depth * 0.5) * 74.0
                init_pos[n["cid"]] = (round(nx, 2), round(ny, 2), round(nz, 2))

    nodes_out: list[dict[str, Any]] = []
    edges_out: list[dict[str, str]] = []
    by_name: dict[str, str] = {}
    for n in active_nodes:
        cid = n["cid"]
        by_name[n["name_zh"]] = cid
        cl = closure[cid]
        pf = str((n.get("facets") or ["logic_identifiability"])[0])
        x, y, z = init_pos[cid]

        # 区分显式逻辑前提边（conditions + def_tokens 概念引用）与参数类型引用边（params[*].type_cid）
        logic_deps_raw: list[str] = []
        for cc in (n.get("conditions") or []):
            ccs = str(cc)
            if ccs in by_cid and ccs != cid:
                logic_deps_raw.append(ccs)
        for tok in (n.get("def_tokens") or []):
            if isinstance(tok, str) and tok.startswith("h_") and tok in by_cid and tok != cid:
                logic_deps_raw.append(tok)
        logic_deps = list(dict.fromkeys(logic_deps_raw))
        logic_dep_set = set(logic_deps)

        param_deps_raw: list[str] = []
        for p in (n.get("params") or []):
            if isinstance(p, dict):
                tc = str(p.get("type_cid") or "")
                if tc in by_cid and tc != cid and tc not in logic_dep_set:
                    param_deps_raw.append(tc)
        param_deps = list(dict.fromkeys(param_deps_raw))

        for dep in logic_deps:
            edges_out.append({"from": dep, "to": cid, "kind": "logic"})
        for dep in param_deps:
            edges_out.append({"from": dep, "to": cid, "kind": "param"})

        rel_case_ids = sorted(set(cases_by_cid.get(cid, [])))
        rel_case_titles = [case_title_map[c] for c in rel_case_ids if c in case_title_map]
        rel_case_theorems = sorted({t for c in rel_case_ids for t in case_thm_map.get(c, [])})
        core_refs = list((n.get("lean_sig") or {}).get("core_refs") or [])

        nodes_out.append({
            "cid": cid,
            "name_zh": n["name_zh"],
            "aliases": list(n.get("aliases") or []),
            "cat": n["cat"],
            "gclass": n["gclass"],
            "facets": list(n.get("facets") or []),
            "primary_facet": pf,
            "throughlines": list(n.get("throughlines") or []),
            "topo_depth": int(cl["topo_depth"]),
            "direct_deps": list(cl["direct_deps"]),
            "logic_deps": logic_deps,
            "param_deps": param_deps,
            "upstream_cids": list(cl["upstream_cids"]),
            "logic_upstream_cids": list(cl.get("logic_upstream_cids", cl["upstream_cids"])),
            "downstream_cids": list(cl["downstream_cids"]),
            "inherited_hypotheses": list(cl["inherited_hypotheses"]),
            "inherited_unspecified": list(cl["inherited_unspecified"]),
            "non_sequitur": list(n.get("non_sequitur") or []),
            "def_zh": str(n.get("def_zh") or ""),
            "disambiguation": str(n.get("disambiguation") or ""),
            "lean_binding": str(n.get("lean_binding") or ""),
            "core_refs": core_refs,
            "case_ids": rel_case_ids,
            "case_titles": rel_case_titles,
            "case_theorems": rel_case_theorems,
            "x": x,
            "y": y,
            "z": z,
        })

    facets_cat = grammar.get("facets_catalog") or {}
    facets_out: list[dict[str, Any]] = []
    for fid in _FACET_ORDER:
        fmeta = facets_cat.get(fid) or {}
        members = [n for n in nodes_out if n["primary_facet"] == fid]
        cx, cy = _FACET_RING_POS.get(fid, (0.0, 0.0))
        avg_z = round(sum(m["z"] for m in members) / len(members), 2) if members else 0.0
        avg_depth = round(sum(m["topo_depth"] for m in members) / len(members), 2) if members else 0.0
        facets_out.append({
            "id": fid,
            "title_zh": str(fmeta.get("title_zh") or fid),
            "color": str(fmeta.get("color") or "#38bdf8"),
            "node_count": len(members),
            "min_depth": min((m["topo_depth"] for m in members), default=0),
            "max_depth": max((m["topo_depth"] for m in members), default=0),
            "avg_depth": avg_depth,
            "cx": cx,
            "cy": cy,
            "cz": avg_z,
        })

    tl_cat = grammar.get("throughlines_catalog") or {}
    throughlines_out = [
        {
            "id": tid,
            "title_zh": str((tl_cat.get(tid) or {}).get("title_zh") or tid),
            "color": str((tl_cat.get(tid) or {}).get("color") or "#38bdf8"),
            "node_count": sum(1 for n in nodes_out if tid in n["throughlines"]),
        }
        for tid in _THROUGHLINES_ORDER
    ]

    mutex_out = [
        {
            "cid_a": m["cid_a"],
            "cid_b": m["cid_b"],
            "name_a": str((by_cid.get(m["cid_a"]) or {}).get("name_zh") or m["cid_a"]),
            "name_b": str((by_cid.get(m["cid_b"]) or {}).get("name_zh") or m["cid_b"]),
            "reason_zh": str(m.get("reason_zh") or ""),
            "explosion_theorem": "CaeAxioms.Core.incompatible_hypotheses_explode",
        }
        for m in lex_state.get("mutex_hypotheses") or []
    ]

    gaps_out = [
        {
            "from_cid": g["from_cid"],
            "to_cid": g["to_cid"],
            "from_name": str((by_cid.get(g["from_cid"]) or {}).get("name_zh") or g["from_cid"]),
            "to_name": str((by_cid.get(g["to_cid"]) or {}).get("name_zh") or g["to_cid"]),
            "title_zh": str(g.get("title_zh") or ""),
            "missing_bridge_zh": str(g.get("missing_bridge_zh") or ""),
            "alternative_cid": str(g.get("alternative_cid") or ""),
            "alternative_name": str((by_cid.get(g.get("alternative_cid", "")) or {}).get("name_zh") or ""),
        }
        for g in lex_state.get("epistemic_gaps") or []
    ]

    non_entailments_out = [
        {
            "from_cid": g["from_cid"],
            "to_cid": g["to_cid"],
            "from_name": str((by_cid.get(g["from_cid"]) or {}).get("name_zh") or g["from_cid"]),
            "to_name": str((by_cid.get(g["to_cid"]) or {}).get("name_zh") or g["to_cid"]),
            "title_zh": str(g.get("title_zh") or ""),
            "missing_bridge_zh": str(g.get("missing_bridge_zh") or ""),
            "alternative_cid": str(g.get("alternative_cid") or ""),
            "alternative_name": str((by_cid.get(g.get("alternative_cid", "")) or {}).get("name_zh") or ""),
        }
        for g in lex_state.get("proven_non_entailments") or []
    ]

    presets: list[dict[str, str]] = []
    for pid, label, sname, ename, desc in (
        (
            "multi_path_sheaf_stokes_c0",
            "高维多路径汇合 → 局部层、斯托克斯与全局连续参考空间",
            "映射",
            "局部层斯托克斯与全局连续参考空间汇合定理",
            "从映射出发，经局部层重叠粘合、外微分广义斯托克斯、反对称对消与分片跳跃等多条无矛盾路径跨扇区合流至全局连续单值参考空间",
        ),
        (
            "bifurcation_riemann_lorentz",
            "度规签名分岔：双线性度规 → 黎曼正定排除零锥",
            "双线性度规张量",
            "黎曼正定度规零锥排除定理",
            "切空间对称双线性度规张量附加严格正定性后导出黎曼几何零锥排除律，与洛伦兹不定号类光零锥构成对称分岔",
        ),
        (
            "measure_martingale_ito",
            "测度与随机主干：可加测度 → 滤子鞅 → 伊藤修正",
            "非负有限可加测度不交单调定理",
            "布朗非零二次变差伊藤二阶修正定理",
            "由非负有限可加测度出发，经单调滤子鞅塔律期望守恒至布朗非零二次变差伊藤二阶漂移修正的无矛盾单向推导链",
        ),
        (
            "explosion_gr_flat",
            "爆炸冲突 ⚡✕⚡ GR 动态度规 vs 无源刚性平直背景",
            "动态时空度规曲率响应假设",
            "无源刚性平直时空背景假设",
            "有源弯曲动态度规与无源刚性平直时空背景直接几何互斥，并存触发爆炸原理 H1 ∧ H2 ⊢ ⊥ ⊢ ∀Q",
        ),
        (
            "explosion_qm_readonly",
            "爆炸冲突 ⚡✕⚡ 量子投影反作用 vs 零反作用只读",
            "量子非对易投影测量反作用假设",
            "零反作用只读观测通道假设",
            "量子非对易投影测量反作用与经典零反作用只读观测通道在同一演化态上互斥，并存触发爆炸原理",
        ),
        (
            "explosion_chaos_contr",
            "爆炸冲突 ⚡✕⚡ 正李雅普诺夫 vs 全域收缩",
            "正李雅普诺夫跨尺度扰动放大假设",
            "全域无视界一致收缩假设",
            "正指数跨尺度发散与全域无限步一致收缩在同一度量下互斥，并存触发爆炸原理",
        ),
        (
            "explosion_smooth_brownian",
            "爆炸冲突 ⚡✕⚡ 光滑零二次变差 vs 布朗正二次变差",
            "光滑有界变差零二次变差路径假设",
            "布朗粗糙路径非零二次变差假设",
            "同一演化轨线上有界变差光滑路径（二次变差归零）与非退化布朗粗糙路径（二次变差严格为正）互斥，并存触发爆炸原理",
        ),
        (
            "gap_gr_qm",
            "认识论不完备断口：GR ╌╌○ ○╌╌ QM",
            "动态时空度规曲率响应假设",
            "量子非对易投影测量反作用假设",
            "广义相对论动态度规与量子非对易投影之间缺乏公认统一闭合定律，属可接受的认识论未闭合断口",
        ),
        (
            "nonent_marginal_sde",
            "已证非蕴涵：边缘投影测度 ⊬ 布朗伊藤扩散",
            "有限维边缘投影测度同像不可分定理",
            "布朗非零二次变差伊藤二阶修正定理",
            "有限维边缘投影属多对一观测通道，存在同像纤维内全路径测度相异的反例；可改用单调滤子鞅塔律期望守恒检验无偏条件矩",
        ),
        (
            "nonent_quad_pos",
            "已证非蕴涵：正权求积节点 ⊬ 连续内点凸包非负",
            "正权离散求积载体假设",
            "连通凸域泛函组合上界定理",
            "有限正权求积节点取值非负不能推出连续内点全域非负，须补齐覆盖振荡余项界或非负单位分解条件",
        ),
        (
            "branch_b_stat_thermo_mutex",
            "双支线与尺度下界爆炸 ⚡✕⚡ 静态系综正样本测度 vs 零测度点态直接代入",
            "静态平衡统计系综正样本测度假设",
            "零测度点态极限本构直接代入假设",
            "平衡统计热力学支线要求最小正统计样本测度下界且无宏观时间算子，与控制体测度趋零点态本构直接代入同链共现触发爆炸原理",
        ),
        (
            "identifiable_discrepancy_nonentailment",
            "已证非蕴涵：有限孔径与观测窗不可确认 ⊬ 一致逆稳定收敛界",
            "有限孔径与有限观测窗下未适定或混沌系统不可确认定理",
            "索引族一致逆稳定收敛界定理",
            "多对一有限孔径商映射与有限观测窗重排同分布下局部数据吻合不蕴涵真值确认，须转向有限视界利普希茨受控与五层可识别偏差窗口合成",
        ),
    ):
        if sname in by_name and ename in by_name:
            presets.append({
                "id": pid,
                "label": label,
                "start_cid": by_name[sname],
                "end_cid": by_name[ename],
                "desc": desc,
            })

    logic_edge_count = sum(1 for e in edges_out if e["kind"] == "logic")
    param_edge_count = sum(1 for e in edges_out if e["kind"] == "param")

    return {
        "schema": "cae_axiom_panorama_3d_v3",
        "include_local": bool(include_local),
        "summary": {
            "concept_count": int(lex_state["concept_count"]),
            "active_count": int(lex_state["active_count"]),
            "max_topo_depth": max_depth,
            "facet_count": len(facets_out),
            "throughline_count": len(throughlines_out),
            "edge_count": len(edges_out),
            "logic_edge_count": logic_edge_count,
            "param_edge_count": param_edge_count,
            "mutex_count": len(mutex_out),
            "gap_count": len(gaps_out),
            "non_entailment_count": len(non_entailments_out),
            "case_count": int(case_state["case_count"]),
            "baseline_case_count": int(case_state["baseline_case_count"]),
            "local_case_count": int(case_state["local_case_count"]),
            "lean_theorem_count": lean_inv["total_theorems"],
            "lean_struct_count": lean_inv["total_structs"],
        },
        "facets": facets_out,
        "throughlines": throughlines_out,
        "nodes": nodes_out,
        "edges": edges_out,
        "mutex_hypotheses": mutex_out,
        "epistemic_gaps": gaps_out,
        "proven_non_entailments": non_entailments_out,
        "cases": cases_out,
        "lean": lean_inv,
        "presets": presets,
    }


def render_panorama_html(
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path,
    *,
    include_local: bool = False,
    payload: dict[str, Any] | None = None,
) -> str:
    """单源生成零外链离线交互式三维可展开、可缩小、可合并、可拖动公理图全景 HTML。"""
    if payload is None:
        payload = build_panorama_payload(lexicon_dir, cases_path, lean_dir, include_local=include_local)
    raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    s = payload["summary"]

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>三维单向无环公理图全景视图（cae-axioms · Lean 4.36.0）</title>
<style>
:root {{
  --bg: #0b1120;
  --panel: #111827;
  --panel2: #172033;
  --border: #263249;
  --text: #e2e8f0;
  --muted: #94a3b8;
  --ok: #10b981;
  --gap: #f59e0b;
  --nonent: #a855f7;
  --boom: #ef4444;
  --accent: #38bdf8;
}}
* {{ box-sizing: border-box; }}
html, body {{
  margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden;
  background: var(--bg); color: var(--text);
  font-family: "Segoe UI", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
  font-size: 13px;
}}
#app {{
  display: grid;
  grid-template-columns: 310px 1fr 370px;
  grid-template-rows: auto 1fr;
  width: 100vw; height: 100vh;
}}
@media (max-width: 1180px) {{
  #app {{ grid-template-columns: 260px 1fr 310px; }}
}}
header {{
  grid-column: 1 / 4;
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px 12px;
  min-height: 52px; padding: 6px 16px; background: #0f172a; border-bottom: 1px solid var(--border);
}}
.brand {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; flex-wrap: wrap; }}
.brand small {{ color: var(--muted); font-weight: 400; font-size: 12px; }}
.stats {{ display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }}
.pill {{
  padding: 3px 8px; border-radius: 999px; font-size: 11px;
  background: #1e293b; border: 1px solid var(--border); color: #cbd5e1;
}}
.pill.ok {{ border-color: rgba(16,185,129,.5); color: #6ee7b7; }}
.pill.gap {{ border-color: rgba(245,158,11,.5); color: #fcd34d; }}
.pill.nonent {{ border-color: rgba(168,85,247,.55); color: #d8b4fe; }}
.pill.boom {{ border-color: rgba(239,68,68,.55); color: #fca5a5; }}
.pill a {{ color: var(--accent); text-decoration: none; }}
aside {{
  background: var(--panel); overflow-y: auto; padding: 12px;
  display: flex; flex-direction: column; gap: 10px;
}}
#left {{ border-right: 1px solid var(--border); }}
#right {{ border-left: 1px solid var(--border); }}
.sec {{
  background: var(--panel2); border: 1px solid var(--border);
  border-radius: 8px; padding: 10px;
}}
.sec h3 {{
  margin: 0 0 8px 0; font-size: 12px; color: var(--accent);
  letter-spacing: .4px; display: flex; justify-content: space-between; align-items: center;
}}
input[type="text"], select {{
  width: 100%; background: #0b1120; color: var(--text);
  border: 1px solid var(--border); border-radius: 6px; padding: 6px 8px; font-size: 12px;
}}
.btn-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }}
button {{
  background: #1e293b; color: var(--text); border: 1px solid #334155;
  border-radius: 6px; padding: 5px 8px; font-size: 11.5px; cursor: pointer;
  transition: background .15s, border-color .15s;
}}
button:hover {{ background: #293852; border-color: var(--accent); }}
button.active {{ background: #0c4a6e; border-color: var(--accent); color: #e0f2fe; }}
button.ok-btn {{ border-color: rgba(16,185,129,.55); color: #a7f3d0; }}
button.gap-btn {{ border-color: rgba(245,158,11,.55); color: #fde68a; }}
button.nonent-btn {{ border-color: rgba(168,85,247,.6); color: #e9d5ff; }}
button.boom-btn {{ border-color: rgba(239,68,68,.6); color: #fecaca; }}
label.chk {{
  display: flex; align-items: center; gap: 6px; font-size: 12px;
  color: #cbd5e1; margin-top: 6px; cursor: pointer; user-select: none;
}}
.facet-list {{ display: flex; flex-direction: column; gap: 4px; max-height: 220px; overflow-y: auto; }}
.facet-item {{
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
  padding: 4px 6px; border-radius: 5px; background: #0f172a; border: 1px solid transparent;
  cursor: pointer; font-size: 11.5px;
}}
.facet-item:hover {{ border-color: #334155; }}
.facet-dot {{ width: 9px; height: 9px; border-radius: 50%; flex: 0 0 9px; }}
.facet-name {{ flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.badge {{
  font-size: 10px; padding: 1px 5px; border-radius: 4px; background: #1e293b; color: var(--muted);
}}
.tl-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }}
#stage-wrap {{ position: relative; width: 100%; height: 100%; background: radial-gradient(circle at 50% 42%, #131f3a 0%, #090e1a 72%); }}
canvas {{ display: block; width: 100%; height: 100%; cursor: grab; }}
canvas.dragging {{ cursor: grabbing; }}
#hud-top {{
  position: absolute; top: 10px; left: 12px; right: 12px; pointer-events: none;
  display: flex; justify-content: space-between; align-items: flex-start; gap: 8px;
}}
.hud-box {{
  pointer-events: auto; background: rgba(15,23,42,.86); backdrop-filter: blur(6px);
  border: 1px solid var(--border); border-radius: 8px; padding: 7px 10px; font-size: 11.5px;
  color: #cbd5e1; max-width: 68%;
}}
#hud-legend {{
  position: absolute; bottom: 10px; left: 12px; right: 12px; pointer-events: none;
  display: flex; justify-content: space-between; align-items: flex-end; gap: 8px;
}}
.legend-items {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
.leg {{ display: inline-flex; align-items: center; gap: 5px; font-size: 11px; }}
.sw {{ width: 16px; height: 3px; border-radius: 2px; display: inline-block; }}
.verdict {{
  border-radius: 8px; padding: 10px; border: 1px solid var(--border); background: #0f172a;
}}
.verdict.ok {{ border-color: var(--ok); background: rgba(16,185,129,.1); }}
.verdict.gap {{ border-color: var(--gap); background: rgba(245,158,11,.1); }}
.verdict.nonent {{ border-color: var(--nonent); background: rgba(168,85,247,.12); }}
.verdict.boom {{ border-color: var(--boom); background: rgba(239,68,68,.13); }}
.verdict.indep {{ border-color: #64748b; background: rgba(100,116,139,.12); }}
.verdict h4 {{ margin: 0 0 6px 0; font-size: 13px; }}
.path-card {{
  margin-top: 6px; padding: 6px 8px; border-radius: 6px;
  background: rgba(15,23,42,.75); border: 1px solid var(--border); font-size: 11.5px; line-height: 1.5;
}}
.kv {{ margin: 4px 0; font-size: 12px; line-height: 1.5; }}
.kv b {{ color: #93c5fd; font-weight: 600; }}
.chip {{
  display: inline-block; padding: 2px 6px; margin: 2px 3px 2px 0; border-radius: 4px;
  background: #1e293b; border: 1px solid #334155; font-size: 11px; cursor: pointer;
}}
.chip:hover {{ border-color: var(--accent); }}
.chip.hyp {{ border-color: rgba(234,88,12,.6); color: #fdba74; }}
.chip.case {{ border-color: rgba(56,189,248,.5); color: #bae6fd; }}
.mono {{ font-family: Consolas, "Cascadia Mono", monospace; font-size: 11px; color: #a5b4fc; word-break: break-all; }}
details summary {{ cursor: pointer; color: var(--accent); font-size: 12px; font-weight: 600; }}
#btn-help {{ padding: 2px 8px; font-size: 11px; }}
#help-overlay {{
  position: fixed; inset: 0; z-index: 50; display: none;
  align-items: center; justify-content: center; background: rgba(2,6,23,.72);
}}
#help-overlay.open {{ display: flex; }}
.help-card {{
  width: min(660px, 92vw); max-height: 86vh; overflow-y: auto;
  background: var(--panel2); border: 1px solid var(--border); border-radius: 10px;
  padding: 16px 20px; font-size: 12.5px; line-height: 1.65; color: var(--text);
}}
.help-card h2 {{ margin: 0 0 8px 0; font-size: 16px; color: var(--accent); }}
.help-card h3 {{ margin: 12px 0 4px 0; font-size: 13px; color: #93c5fd; }}
.help-card ul, .help-card ol {{ margin: 4px 0; padding-left: 20px; }}
.help-card code {{ font-family: Consolas, "Cascadia Mono", monospace; font-size: 11.5px; color: #a5b4fc; }}
.help-card a {{ color: var(--accent); }}
.help-foot {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 12px; }}
</style>
</head>
<body>
<div id="app">
  <header>
    <div class="brand">
      <span>三维单向无环公理图全景视图</span>
      <small>纵轴 Z = 单向逻辑深度 · {s["facet_count"]} 学科扇区 · {s["throughline_count"]} 贯穿底线 · 零外链离线</small>
    </div>
    <div class="stats">
      <span class="pill">受控概念 {s["active_count"]} 现役（P/D/T/H）</span>
      <span class="pill">单向边 {s["edge_count"]}（逻辑 {s["logic_edge_count"]} / 类型 {s["param_edge_count"]}）· Z=0..{s["max_topo_depth"]}</span>
      <span class="pill ok">Lean 4.36.0: {s["lean_theorem_count"]} 定理 / {s["lean_struct_count"]} 结构</span>
      <span class="pill gap">认识论断口 {s["gap_count"]}</span>
      <span class="pill nonent">已证非蕴涵 {s["non_entailment_count"]}</span>
      <span class="pill boom">互斥爆炸对 {s["mutex_count"]}</span>
      <span class="pill">机制案例 {s["case_count"]}</span>
      <span class="pill"><a href="runtime-architecture-panorama.html">运行域工程链视图 ↗</a></span>
      <span class="pill"><button id="btn-help" type="button">使用说明</button></span>
    </div>
  </header>

  <aside id="left">
    <div class="sec">
      <h3>快速检索 <span id="search-count" class="badge"></span></h3>
      <input id="search-input" type="text" placeholder="搜索概念名、别名、CID、Lean 定理、案例标题或 CAE-AX-...">
      <div id="search-results" style="margin-top:6px;max-height:110px;overflow-y:auto;"></div>
    </div>

    <div class="sec">
      <h3>三维视角、展开缩小与自由拖动</h3>
      <div class="btn-row">
        <button id="btn-cam-3d" class="active">3D 透视</button>
        <button id="btn-cam-zx">Z-X 深度剖面</button>
        <button id="btn-cam-xy">X-Y 扇区俯视</button>
        <button id="btn-reset-view">回到初始视角</button>
        <button id="btn-reset">重置布局</button>
      </div>
      <div class="btn-row">
        <button id="btn-collapse-all">折叠为 {s["facet_count"]} 宏簇</button>
        <button id="btn-expand-all">展开全部 {s["active_count"]} 节点</button>
      </div>
      <div class="btn-row">
        <button id="btn-merge-mode">多选合并模式：关</button>
        <button id="btn-merge-now">合并选中 (<span id="sel-cnt">0</span>)</button>
        <button id="btn-unpack-all">拆开全部合并组</button>
      </div>
      <label class="chk"><input id="chk-lock-z" type="checkbox" checked> 锁定 Z 轴单向逻辑深度（拖动手柄保持层级）</label>
      <label class="chk"><input id="chk-show-param-edges" type="checkbox"> 显示参数类型引用虚线（{s["param_edge_count"]} 条）</label>
      <label class="chk"><input id="chk-show-gaps" type="checkbox" checked> 显示认识论不完备断口（╌╌○ ○╌╌）</label>
      <label class="chk"><input id="chk-show-nonent" type="checkbox" checked> 显示已证数学非蕴涵（⊬）</label>
      <label class="chk"><input id="chk-show-mutex" type="checkbox" checked> 显示互斥爆炸冲突弧（⚡✕⚡）</label>
    </div>

    <div class="sec">
      <h3>起点 → 终点多路径与四态检验</h3>
      <select id="sel-start"></select>
      <select id="sel-end" style="margin-top:5px;"></select>
      <div class="btn-row">
        <button id="btn-pick-start">图上点选起点</button>
        <button id="btn-pick-end">图上点选终点</button>
        <button id="btn-clear-pair">清除选点</button>
      </div>
      <div id="preset-buttons" class="btn-row"></div>
    </div>

    <div class="sec">
      <h3>4 条底层贯穿底线高亮</h3>
      <div id="tl-buttons" class="tl-row"></div>
    </div>

    <div class="sec">
      <h3>{s["facet_count"]} 学科扇区（点击展开或收起）</h3>
      <div id="facet-list" class="facet-list"></div>
    </div>
  </aside>

  <main id="stage-wrap">
    <canvas id="canvas"></canvas>
    <div id="hud-top">
      <div class="hud-box" id="hud-tip">
        左键拖空白旋转 3D · 右键或 Alt 拖动平移 · 滚轮缩放 · <b>按住节点、宏簇或合并组拖动</b> · <b>双击节点折叠或展开推论锥</b> · 双击宏簇展开 · Shift+点击多选合并
      </div>
      <div class="hud-box" id="hud-mode">当前视图：3D 透视（Z 轴锁定）</div>
    </div>
    <div id="hud-legend">
      <div class="hud-box legend-items">
        <span class="leg"><span class="sw" style="background:#10b981;"></span>无矛盾单向逻辑线</span>
        <span class="leg"><span class="sw" style="background:#f59e0b;border-top:2px dashed #f59e0b;height:0;"></span>认识论不完备断口（可接受）</span>
        <span class="leg"><span class="sw" style="background:#a855f7;border-top:2px dotted #a855f7;height:0;"></span>已证数学非蕴涵（⊬）</span>
        <span class="leg"><span class="sw" style="background:#ef4444;"></span>互斥冲突触发爆炸原理（⚡✕⚡）</span>
        <span class="leg"><span class="sw" style="background:#94a3b8;"></span>单向逻辑前提边（Z_上 &lt; Z_下）</span>
      </div>
      <div class="hud-box">公理图独立于仓库代码；本仓库 L0–L3 运行架构仅为一条有限信道工程链</div>
    </div>
  </main>

  <aside id="right">
    <div id="pair-panel" class="sec">
      <h3>多路径、断口、非蕴涵与爆炸原理裁定</h3>
      <div id="pair-body" style="color:var(--muted);">默认全收起 {s["facet_count"]} 学科扇区宏簇。点击左侧演示预设、选择起止节点或双击宏簇展开，即可查看全部无矛盾单向逻辑线、认识论断口、已证非蕴涵或爆炸原理拦截。</div>
    </div>

    <div id="detail-panel" class="sec">
      <h3>节点、宏簇与合并组详情</h3>
      <div id="detail-body" style="color:var(--muted);">点击画布中任意节点、扇区宏簇或自定义合并组查看形式定义、上游假设锥、开放待定项、Lean 4.36.0 定理与关联案例。</div>
    </div>

    <div class="sec">
      <details>
        <summary>Lean 4.36.0 内核重放摘要（{s["lean_theorem_count"]} 定理 / {s["lean_struct_count"]} 结构）</summary>
        <div id="lean-summary" style="margin-top:6px;"></div>
      </details>
    </div>
  </aside>
</div>

<div id="help-overlay" role="dialog" aria-modal="true" aria-labelledby="help-title">
  <div class="help-card">
    <h2 id="help-title">使用说明</h2>
    <h3>视图内容</h3>
    <p>本页是 <code>cae-axioms</code> 公理机器的离线全貌视图，汇集 {s["active_count"]} 条受控概念、{s["lean_theorem_count"]} 条 Lean 4.36.0 已证定理与 {s["case_count"]} 条机制案例之间的单向推导关系。日常通常由智能体调用命令行核查推导前提、论文论断与互斥冲突；本页供人工查看与核对智能体给出的结论。</p>
    <h3>读图要点</h3>
    <ul>
      <li>纵轴 Z 表示推导步深：Z=0 为原始根概念，依赖边总是从较小 Z 指向较大 Z，前提不会回环成为自身的推论。</li>
      <li>{s["facet_count"]} 种颜色对应 {s["facet_count"]} 个基本学科扇区。初始状态下每个扇区收起为一个宏簇，双击宏簇即可展开。</li>
      <li>节点类别：<code>P</code> 原始概念、<code>D</code> 等价缩写定义、<code>T</code> 已证定理、<code>H</code> 可选建模假设。</li>
      <li>灰色实线为单向逻辑前提边；选定起点与终点后，绿色实线标出无矛盾推导路径。橙色虚线为认识论不完备断口（科学上尚未闭合，允许保留）；紫色点线为已证数学非蕴涵（存在反例，须另行补充证书）；红色实线弧（中点 ✕ 标记）为互斥前提，两者共现会触发爆炸原理。</li>
    </ul>
    <h3>操作示例</h3>
    <ol>
      <li>在左侧“起点 → 终点”区点击任一演示预设，观察右侧裁定。</li>
      <li>在左上搜索框输入概念名、Lean 定理名或案例编号（如 <code>CAE-AX-0077</code>），点击结果跳转。</li>
      <li>点击任一节点，在右侧查看它的定义、上游前提、继承假设与关联案例；双击节点可折叠或展开其推论锥。</li>
    </ol>
    <h3>智能体给出的定位链接</h3>
    <p>形如 <code>axiom-machine-panorama.html#q=CAE-AX-0077</code> 或 <code>#pair=起点CID,终点CID</code> 的链接：<code>#q=</code> 唯一命中时自动展开并选中该节点，多处命中时在左侧列出候选；<code>#pair=</code> 自动设定起止节点并给出四态裁定。</p>
    <p>完整说明见仓库文档 <a href="../axiom-machine-guide.md">docs/axiom-machine-guide.md</a>（导出到课题目录的视图中该链接可能无法跳转，请按路径在仓库中打开）。</p>
    <div class="help-foot">
      <label class="chk" style="margin-top:0;"><input id="chk-help-dismiss" type="checkbox"> 不再自动显示</label>
      <button id="btn-help-close" type="button" class="active">开始使用</button>
    </div>
  </div>
</div>

<script id="axiom-data" type="application/json">{raw_json}</script>
<script>
(() => {{
  const DATA = JSON.parse(document.getElementById("axiom-data").textContent);
  const byCid = new Map(DATA.nodes.map(n => [n.cid, n]));
  const facetMap = new Map(DATA.facets.map(f => [f.id, f]));
  const caseMap = new Map(DATA.cases.map(c => [c.case_id, c]));
  const adjDownAll = new Map();
  const adjLogicDown = new Map();
  const adjLogicUp = new Map();
  for (const n of DATA.nodes) {{
    adjDownAll.set(n.cid, []);
    adjLogicDown.set(n.cid, []);
    adjLogicUp.set(n.cid, []);
  }}
  for (const e of DATA.edges) {{
    if (adjDownAll.has(e.from)) adjDownAll.get(e.from).push(e.to);
    if (e.kind === "logic") {{
      if (adjLogicDown.has(e.from)) adjLogicDown.get(e.from).push(e.to);
      if (adjLogicUp.has(e.to)) adjLogicUp.get(e.to).push(e.from);
    }}
  }}
  for (const arr of adjLogicDown.values()) arr.sort();

  // 场景状态（初始全收起全部学科扇区宏簇，且不自动加载预设）
  const state = {{
    yaw: 0.58, pitch: 0.36, zoom: 1.05, panX: 0, panY: 0,
    camMode: "3d",
    lockZ: true, showParamEdges: false, showGaps: true, showNonEnt: true, showMutex: true,
    activeThroughline: null,
    collapsedFacets: new Set(DATA.facets.map(f => f.id)),
    collapsedDownCones: new Set(),
    collapsedUpCones: new Set(),
    lastConeFoldBadge: new Map(),
    customGroups: [], // {{id, label, members:[cid], x, y, z, status, info}}
    multiSelect: new Set(),
    mergeMode: false,
    pickMode: null, // "start" | "end" | null
    startCid: "", endCid: "",
    selectedId: null, // cid | "facet:..." | "group:..."
    hoveredId: null,
    pairAnalysis: null,
    nodePos: new Map(DATA.nodes.map(n => [n.cid, {{x: n.x, y: n.y, z: n.z}}])),
    facetPos: new Map(DATA.facets.map(f => [f.id, {{x: f.cx, y: f.cy, z: f.cz}}])),
    groupSeq: 1,
  }};

  // 工具：互斥检查、断口检查与起点->终点多路径搜索
  function findMutexConflicts(hypSet) {{
    const out = [];
    for (const m of DATA.mutex_hypotheses) {{
      if (hypSet.has(m.cid_a) && hypSet.has(m.cid_b)) out.push(m);
    }}
    return out;
  }}

  function upstreamCone(cid) {{
    const n = byCid.get(cid);
    const s = new Set();
    if (!n) return s;
    for (const u of (n.upstream_cids || [])) s.add(u);
    s.add(cid);
    return s;
  }}

  function logicUpstreamCone(cid) {{
    const n = byCid.get(cid);
    const s = new Set();
    if (!n) return s;
    for (const u of (n.logic_upstream_cids || n.upstream_cids || [])) s.add(u);
    s.add(cid);
    return s;
  }}

  function jointHypotheses(cids) {{
    const hs = new Set();
    for (const c of cids) {{
      const n = byCid.get(c);
      if (!n) continue;
      if (n.cat === "H") hs.add(c);
      for (const h of (n.inherited_hypotheses || [])) hs.add(h);
    }}
    return hs;
  }}

  function findDirectedPaths(startCid, endCid, maxPaths = 24) {{
    if (!startCid || !endCid) return [];
    if (startCid === endCid) return byCid.has(startCid) ? [[startCid]] : [];
    const endNode = byCid.get(endCid);
    if (!endNode) return [];
    const endUp = logicUpstreamCone(endCid);
    if (!endUp.has(startCid)) return [];
    const paths = [];
    const stack = [[startCid]];
    while (stack.length && paths.length < maxPaths) {{
      const p = stack.pop();
      const cur = p[p.length - 1];
      if (cur === endCid) {{
        paths.push(p);
        continue;
      }}
      const nxts = adjLogicDown.get(cur) || [];
      for (let i = nxts.length - 1; i >= 0; i--) {{
        const nx = nxts[i];
        if (!endUp.has(nx) || p.includes(nx)) continue;
        if (nx === endCid || byCid.get(nx).topo_depth < endNode.topo_depth) {{
          stack.push([...p, nx]);
        }}
      }}
    }}
    return paths;
  }}

  function analyzePair(startCid, endCid) {{
    if (!startCid || !endCid || !byCid.has(startCid) || !byCid.has(endCid)) return null;
    const jointHyps = jointHypotheses([startCid, endCid]);
    const conflicts = findMutexConflicts(jointHyps);
    const startUp = logicUpstreamCone(startCid);
    const endUp = logicUpstreamCone(endCid);

    const directGaps = [];
    const relatedGaps = [];
    if (startCid !== endCid) {{
      for (const g of (DATA.epistemic_gaps || [])) {{
        const fc = g.from_cid, tc = g.to_cid;
        if ((fc === startCid && tc === endCid) || (fc === endCid && tc === startCid)) {{
          directGaps.push(g);
          relatedGaps.push(g);
        }} else if (
          (startUp.has(fc) && endUp.has(tc) && !startUp.has(tc) && !endUp.has(fc)) ||
          (startUp.has(tc) && endUp.has(fc) && !startUp.has(fc) && !endUp.has(tc))
        ) {{
          relatedGaps.push(g);
        }}
      }}
    }}

    const directNonEnts = [];
    const relatedNonEnts = [];
    const reverseNonEnts = [];
    if (startCid !== endCid) {{
      for (const g of (DATA.proven_non_entailments || [])) {{
        const fc = g.from_cid, tc = g.to_cid;
        if (fc === startCid && tc === endCid) {{
          directNonEnts.push(g);
          relatedNonEnts.push(g);
        }} else if (startUp.has(fc) && endUp.has(tc) && !startUp.has(tc) && !endUp.has(fc)) {{
          relatedNonEnts.push(g);
        }} else if (
          (fc === endCid && tc === startCid) ||
          (endUp.has(fc) && startUp.has(tc) && !endUp.has(tc) && !startUp.has(fc))
        ) {{
          reverseNonEnts.push(g);
        }}
      }}
    }}

    const fwd = findDirectedPaths(startCid, endCid);
    const revRaw = startCid === endCid ? [] : findDirectedPaths(endCid, startCid);
    const consistentPaths = [];
    const blockedPaths = [];
    for (const p of fwd) {{
      const ph = jointHypotheses(p);
      const pc = findMutexConflicts(ph);
      if (pc.length > 0) blockedPaths.push({{path: p, conflicts: pc}});
      else consistentPaths.push(p);
    }}
    const reversePaths = revRaw.filter(p => findMutexConflicts(jointHypotheses(p)).length === 0);

    let status = "UNPROVEN_NO_GRAPH_PATH";
    if (conflicts.length > 0 || blockedPaths.length > 0) {{
      status = "CONTRADICTION_EXPLOSION";
    }} else if (directGaps.length > 0) {{
      status = "EPISTEMIC_INCOMPLETENESS_GAP";
    }} else if (directNonEnts.length > 0) {{
      status = "PROVEN_NON_ENTAILMENT";
    }} else if (consistentPaths.length > 0) {{
      status = "CONSISTENT_MULTI_PATH";
    }}

    if (status === "CONTRADICTION_EXPLOSION") {{
      const allConf = [];
      const seenConf = new Set();
      for (const c of conflicts) {{
        const k = c.cid_a + "|" + c.cid_b;
        if (!seenConf.has(k)) {{ seenConf.add(k); allConf.push(c); }}
      }}
      for (const bp of blockedPaths) {{
        for (const c of (bp.conflicts || [])) {{
          const k = c.cid_a + "|" + c.cid_b;
          if (!seenConf.has(k)) {{ seenConf.add(k); allConf.push(c); }}
        }}
      }}
      return {{
        status, startCid, endCid, paths: [], blockedPaths, reversePaths,
        conflicts: allConf, gaps: relatedGaps, nonEntailments: relatedNonEnts, reverseNonEntailments: reverseNonEnts,
        jointHyps: [...jointHyps],
      }};
    }}
    if (status === "CONSISTENT_MULTI_PATH") {{
      const allNodes = new Set();
      for (const p of consistentPaths) for (const c of p) allNodes.add(c);
      const hyps = jointHypotheses([...allNodes]);
      const unspec = new Set();
      for (const c of allNodes) for (const u of (byCid.get(c).inherited_unspecified || [])) unspec.add(u);
      return {{
        status, startCid, endCid, reversed: false, paths: consistentPaths, blockedPaths, reversePaths,
        conflicts: [], gaps: relatedGaps, nonEntailments: relatedNonEnts, reverseNonEntailments: reverseNonEnts,
        jointHyps: [...hyps], unspecified: [...unspec],
      }};
    }}
    return {{
      status, startCid, endCid, paths: [], blockedPaths, reversePaths,
      conflicts: [], gaps: relatedGaps, nonEntailments: relatedNonEnts, reverseNonEntailments: reverseNonEnts,
      jointHyps: [...jointHyps],
    }};
  }}

  function evalCustomGroup(members) {{
    const hyps = jointHypotheses(members);
    const conflicts = findMutexConflicts(hyps);
    const cones = members.map(m => logicUpstreamCone(m));
    const gaps = (DATA.epistemic_gaps || []).filter(g =>
      cones.some(c1 => c1.has(g.from_cid) && !c1.has(g.to_cid)) &&
      cones.some(c2 => c2.has(g.to_cid) && !c2.has(g.from_cid))
    );
    const nonEnts = (DATA.proven_non_entailments || []).filter(g =>
      cones.some(c1 => c1.has(g.from_cid) && !c1.has(g.to_cid)) &&
      cones.some(c2 => c2.has(g.to_cid) && !c2.has(g.from_cid))
    );
    if (conflicts.length > 0) return {{ status: "boom", conflicts, gaps, nonEnts, hyps: [...hyps] }};
    if (gaps.length > 0) return {{ status: "gap", conflicts: [], gaps, nonEnts, hyps: [...hyps] }};
    if (nonEnts.length > 0) return {{ status: "nonent", conflicts: [], gaps: [], nonEnts, hyps: [...hyps] }};
    return {{ status: "ok", conflicts: [], gaps: [], nonEnts: [], hyps: [...hyps] }};
  }}

  function expandFacetsForCids(cids) {{
    for (const c of cids) {{
      const n = byCid.get(c);
      if (n) state.collapsedFacets.delete(n.primary_facet);
    }}
  }}

  function collectReachable(rootCid, adjMap) {{
    const seen = new Set();
    const stack = [...(adjMap.get(rootCid) || [])];
    while (stack.length) {{
      const cur = stack.pop();
      if (cur === rootCid || seen.has(cur)) continue;
      seen.add(cur);
      for (const nx of (adjMap.get(cur) || [])) {{
        if (!seen.has(nx) && nx !== rootCid) stack.push(nx);
      }}
    }}
    return seen;
  }}

  // 构造当前可见显示图元（原子节点 / 单节点锥折叠 / 折叠的扇区宏簇 / 自定义合并组）
  function buildVisibleItems() {{
    const groupedMap = new Map();
    for (const g of state.customGroups) {{
      for (const c of g.members) groupedMap.set(c, g.id);
    }}
    const items = [];
    const cidToVis = new Map();

    // 1. 自定义合并组
    for (const g of state.customGroups) {{
      items.push({{
        id: g.id, kind: "group", label: g.label, sub: g.members.length + " 个节点",
        x: g.x, y: g.y, z: g.z, radius: 19,
        color: g.info.status === "boom" ? "#ef4444" : (g.info.status === "nonent" ? "#a855f7" : (g.info.status === "gap" ? "#f59e0b" : "#10b981")),
        group: g,
      }});
      for (const c of g.members) cidToVis.set(c, g.id);
    }}

    // 2. 折叠的学科扇区宏簇
    for (const f of DATA.facets) {{
      if (!state.collapsedFacets.has(f.id)) continue;
      const members = DATA.nodes.filter(n => n.primary_facet === f.id && !groupedMap.has(n.cid));
      if (!members.length) continue;
      const fp = state.facetPos.get(f.id);
      const vid = "facet:" + f.id;
      items.push({{
        id: vid, kind: "facet", label: f.title_zh, sub: members.length + " 词条 · Z=" + f.min_depth + ".." + f.max_depth,
        x: fp.x, y: fp.y, z: fp.z, radius: 22, color: f.color,
        facet: f, members: members.map(m => m.cid),
      }});
      for (const m of members) cidToVis.set(m.cid, vid);
    }}

    // 3. 单节点上下游锥折叠映射（保持起止端点、活跃路径中间节点与全部活跃锥折叠根节点始终可见）
    const activePathCids = new Set();
    if (state.pairAnalysis && state.pairAnalysis.status === "CONSISTENT_MULTI_PATH") {{
      for (const p of state.pairAnalysis.paths.slice(0, 8)) {{
        for (const c of p) activePathCids.add(c);
      }}
    }}
    const coneFoldParent = new Map();
    const coneFoldBadge = new Map();
    for (const anchor of state.collapsedDownCones) {{
      const an = byCid.get(anchor);
      if (!an || groupedMap.has(anchor) || state.collapsedFacets.has(an.primary_facet) || coneFoldParent.has(anchor)) continue;
      const desc = collectReachable(anchor, adjLogicDown);
      let cnt = 0;
      for (const c of desc) {{
        const cn = byCid.get(c);
        if (!cn || c === anchor || c === state.startCid || c === state.endCid || activePathCids.has(c)) continue;
        if (groupedMap.has(c) || state.collapsedFacets.has(cn.primary_facet) || state.collapsedDownCones.has(c) || state.collapsedUpCones.has(c)) continue;
        if (!coneFoldParent.has(c)) {{
          coneFoldParent.set(c, anchor);
          cnt++;
        }}
      }}
      if (cnt > 0) {{
        const prev = coneFoldBadge.get(anchor) || {{ down: 0, up: 0 }};
        prev.down = cnt;
        coneFoldBadge.set(anchor, prev);
      }}
    }}
    for (const anchor of state.collapsedUpCones) {{
      const an = byCid.get(anchor);
      if (!an || groupedMap.has(anchor) || state.collapsedFacets.has(an.primary_facet) || coneFoldParent.has(anchor)) continue;
      const ancs = collectReachable(anchor, adjLogicUp);
      let cnt = 0;
      for (const c of ancs) {{
        const cn = byCid.get(c);
        if (!cn || c === anchor || c === state.startCid || c === state.endCid || activePathCids.has(c)) continue;
        if (groupedMap.has(c) || state.collapsedFacets.has(cn.primary_facet) || state.collapsedUpCones.has(c) || state.collapsedDownCones.has(c)) continue;
        if (!coneFoldParent.has(c)) {{
          coneFoldParent.set(c, anchor);
          cnt++;
        }}
      }}
      if (cnt > 0) {{
        const prev = coneFoldBadge.get(anchor) || {{ down: 0, up: 0 }};
        prev.up = cnt;
        coneFoldBadge.set(anchor, prev);
      }}
    }}
    state.lastConeFoldBadge = coneFoldBadge;

    // 4. 展开的原子节点
    for (const n of DATA.nodes) {{
      if (groupedMap.has(n.cid) || state.collapsedFacets.has(n.primary_facet)) continue;
      if (coneFoldParent.has(n.cid)) {{
        cidToVis.set(n.cid, coneFoldParent.get(n.cid));
        continue;
      }}
      const p = state.nodePos.get(n.cid);
      const fm = facetMap.get(n.primary_facet);
      const fb = coneFoldBadge.get(n.cid) || {{ down: 0, up: 0 }};
      items.push({{
        id: n.cid, kind: "node", label: n.name_zh, sub: "[" + n.cat + "] Z=" + n.topo_depth,
        x: p.x, y: p.y, z: p.z,
        radius: (n.cat === "H" ? 11.5 : (n.cat === "T" ? 10.5 : 8.5)) + ((fb.down > 0 || fb.up > 0) ? 2.0 : 0.0),
        color: fm ? fm.color : "#38bdf8",
        node: n,
        foldDown: fb.down,
        foldUp: fb.up,
      }});
      cidToVis.set(n.cid, n.cid);
    }}
    return {{ items, cidToVis }};
  }}

  // 3D 透视投影与逆投影（支持直接 3D 拖动节点）
  const canvas = document.getElementById("canvas");
  const ctx = canvas.getContext("2d");
  let W = 800, H = 600, DPR = 1;

  function resize() {{
    const rect = canvas.parentElement.getBoundingClientRect();
    DPR = Math.min(window.devicePixelRatio || 1, 2);
    W = Math.max(320, rect.width);
    H = Math.max(320, rect.height);
    canvas.width = Math.round(W * DPR);
    canvas.height = Math.round(H * DPR);
    render();
  }}
  window.addEventListener("resize", resize);

  function project(x, y, z) {{
    const cy = Math.cos(state.yaw), sy = Math.sin(state.yaw);
    const cp = Math.cos(state.pitch), sp = Math.sin(state.pitch);
    const x1 = x * cy - y * sy;
    const y1 = x * sy + y * cy;
    const y2 = y1 * cp - z * sp;
    const z2 = y1 * sp + z * cp;
    const fov = 960;
    const depth = fov + y2 + 340;
    const scale = (fov / Math.max(120, depth)) * state.zoom;
    return {{
      sx: W * 0.5 + state.panX + x1 * scale,
      sy: H * 0.5 + state.panY + z2 * scale,
      scale, depth,
    }};
  }}

  // 屏幕增量映射到世界增量（支持锁定 Z 轴单向深度）
  function screenDeltaToWorld(dx, dy, refScale) {{
    const s = Math.max(0.25, refScale);
    const cy = Math.cos(state.yaw), sy = Math.sin(state.yaw);
    const cp = Math.cos(state.pitch), sp = Math.sin(state.pitch);
    const wx1 = dx / s;
    if (state.lockZ) {{
      // 保持 dz = 0，屏幕 dy 主要来自旋转后的 y1 * sp
      const spSafe = Math.abs(sp) < 0.25 ? (sp >= 0 ? 0.25 : -0.25) : sp;
      const wy1 = dy / (s * spSafe);
      return {{
        dx: wx1 * cy + wy1 * sy,
        dy: -wx1 * sy + wy1 * cy,
        dz: 0,
      }};
    }}
    const wz = (dy / s) * cp;
    const wy1 = (dy / s) * sp;
    return {{
      dx: wx1 * cy + wy1 * sy,
      dy: -wx1 * sy + wy1 * cy,
      dz: wz,
    }};
  }}

  function isItemHighlightedByTL(item) {{
    if (!state.activeThroughline) return true;
    const tl = state.activeThroughline;
    if (item.kind === "node") return item.node.throughlines.includes(tl);
    if (item.kind === "facet") return item.members.some(c => byCid.get(c).throughlines.includes(tl));
    if (item.kind === "group") return item.group.members.some(c => byCid.get(c).throughlines.includes(tl));
    return true;
  }}

  let lastProjected = [];

  function render() {{
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    ctx.clearRect(0, 0, W, H);

    // 绘制 Z 轴单向深度参考环（Z=0..maxDepth）
    const maxD = DATA.summary.max_topo_depth;
    ctx.save();
    for (let zIdx = 0; zIdx <= maxD; zIdx++) {{
      const wz = (zIdx - maxD * 0.5) * 74.0;
      const ringR = zIdx === 0 ? 110 : 335;
      ctx.beginPath();
      for (let k = 0; k <= 48; k++) {{
        const a = (k / 48) * Math.PI * 2;
        const pt = project(ringR * Math.cos(a), ringR * Math.sin(a), wz);
        if (k === 0) ctx.moveTo(pt.sx, pt.sy); else ctx.lineTo(pt.sx, pt.sy);
      }}
      ctx.strokeStyle = zIdx === 0 ? "rgba(56,189,248,0.2)" : "rgba(148,163,184,0.09)";
      ctx.lineWidth = zIdx === 0 ? 1.1 : 0.8;
      ctx.stroke();
      const lblPt = project(-ringR - 22, 0, wz);
      ctx.fillStyle = zIdx === 0 ? "rgba(125,211,252,0.75)" : "rgba(148,163,184,0.45)";
      ctx.font = "10.5px Consolas, monospace";
      const tag = zIdx === 0 ? "Z=0 原始根概念" : ("Z=" + zIdx);
      ctx.fillText(tag, lblPt.sx, lblPt.sy);
    }}
    ctx.restore();

    const {{ items, cidToVis }} = buildVisibleItems();
    const visById = new Map();
    const projList = [];
    for (const it of items) {{
      const p = project(it.x, it.y, it.z);
      const rec = {{ ...it, ...p }};
      visById.set(it.id, rec);
      projList.push(rec);
    }}

    // 计算当前起点->终点高亮边集
    const activePathEdges = new Set();
    const activePathVis = new Set();
    if (state.pairAnalysis && state.pairAnalysis.status === "CONSISTENT_MULTI_PATH") {{
      for (const path of state.pairAnalysis.paths) {{
        for (let i = 0; i < path.length; i++) {{
          const v = cidToVis.get(path[i]);
          if (v) activePathVis.add(v);
          if (i + 1 < path.length) {{
            const va = cidToVis.get(path[i]), vb = cidToVis.get(path[i + 1]);
            if (va && vb && va !== vb) activePathEdges.add(va + "->" + vb);
          }}
        }}
      }}
    }}

    // 聚合可见单向依赖边（区分 logic 逻辑前提实线与 param 参数类型虚线）
    const drawnLogicEdges = new Map();
    const drawnParamEdges = new Map();
    for (const e of DATA.edges) {{
      const va = cidToVis.get(e.from), vb = cidToVis.get(e.to);
      if (!va || !vb || va === vb) continue;
      const key = va + "->" + vb;
      if (e.kind === "logic") {{
        drawnLogicEdges.set(key, (drawnLogicEdges.get(key) || 0) + 1);
      }} else {{
        drawnParamEdges.set(key, (drawnParamEdges.get(key) || 0) + 1);
      }}
    }}

    // 1a. 绘制参数类型引用虚线（仅在勾选显示或命中当前高亮路径时绘制）
    for (const [key, cnt] of drawnParamEdges.entries()) {{
      const isHot = activePathEdges.has(key);
      if (!state.showParamEdges && !isHot) continue;
      if (drawnLogicEdges.has(key) && !isHot) continue;
      const [va, vb] = key.split("->");
      const a = visById.get(va), b = visById.get(vb);
      if (!a || !b) continue;
      const tlDim = state.activeThroughline && !(isItemHighlightedByTL(a) && isItemHighlightedByTL(b));
      ctx.save();
      ctx.beginPath();
      if (!isHot) ctx.setLineDash([3, 4]);
      ctx.moveTo(a.sx, a.sy);
      ctx.lineTo(b.sx, b.sy);
      if (isHot) {{
        ctx.strokeStyle = "rgba(16,185,129,0.9)";
        ctx.lineWidth = 2.2;
      }} else {{
        ctx.strokeStyle = tlDim ? "rgba(100,116,139,0.04)" : "rgba(148,163,184,0.14)";
        ctx.lineWidth = Math.min(1.4, 0.55 + cnt * 0.1);
      }}
      ctx.stroke();
      ctx.restore();
    }}

    // 1b. 绘制显式逻辑前提实线
    for (const [key, cnt] of drawnLogicEdges.entries()) {{
      const [va, vb] = key.split("->");
      const a = visById.get(va), b = visById.get(vb);
      if (!a || !b) continue;
      const isHot = activePathEdges.has(key);
      const isSel = state.selectedId && (va === state.selectedId || vb === state.selectedId);
      const tlDim = state.activeThroughline && !(isItemHighlightedByTL(a) && isItemHighlightedByTL(b));
      ctx.beginPath();
      ctx.moveTo(a.sx, a.sy);
      ctx.lineTo(b.sx, b.sy);
      if (isHot) {{
        ctx.strokeStyle = "rgba(16,185,129,0.95)";
        ctx.lineWidth = Math.min(3.5, 2.2 + cnt * 0.25);
      }} else if (isSel) {{
        ctx.strokeStyle = "rgba(56,189,248,0.75)";
        ctx.lineWidth = 1.6;
      }} else {{
        ctx.strokeStyle = tlDim ? "rgba(100,116,139,0.06)" : "rgba(148,163,184,0.24)";
        ctx.lineWidth = Math.min(2.0, 0.75 + cnt * 0.15);
      }}
      ctx.stroke();

      if (isHot || isSel) {{
        // 箭头指向下游推论
        const ang = Math.atan2(b.sy - a.sy, b.sx - a.sx);
        const rOff = b.radius * b.scale + 4;
        const tx = b.sx - Math.cos(ang) * rOff;
        const ty = b.sy - Math.sin(ang) * rOff;
        ctx.beginPath();
        ctx.moveTo(tx, ty);
        ctx.lineTo(tx - 8 * Math.cos(ang - 0.4), ty - 8 * Math.sin(ang - 0.4));
        ctx.lineTo(tx - 8 * Math.cos(ang + 0.4), ty - 8 * Math.sin(ang + 0.4));
        ctx.closePath();
        ctx.fillStyle = isHot ? "#10b981" : "#38bdf8";
        ctx.fill();
      }}
    }}

    // 2. 绘制认识论不完备断口（╌╌○   ○╌╌）
    if (state.showGaps) {{
      for (const g of DATA.epistemic_gaps) {{
        const va = cidToVis.get(g.from_cid), vb = cidToVis.get(g.to_cid);
        if (!va || !vb || va === vb) continue;
        const a = visById.get(va), b = visById.get(vb);
        if (!a || !b) continue;
        const isPairGap = state.pairAnalysis && state.pairAnalysis.status === "EPISTEMIC_INCOMPLETENESS_GAP" &&
          (state.pairAnalysis.gaps || []).some(x => x.from_cid === g.from_cid && x.to_cid === g.to_cid);
        const dx = b.sx - a.sx, dy = b.sy - a.sy;
        const dist = Math.hypot(dx, dy) || 1;
        const ux = dx / dist, uy = dy / dist;
        const mx = (a.sx + b.sx) * 0.5, my = (a.sy + b.sy) * 0.5;
        const gapHalf = Math.min(14, dist * 0.16);
        ctx.save();
        ctx.setLineDash([6, 5]);
        ctx.strokeStyle = isPairGap ? "#fbbf24" : "rgba(245,158,11,0.68)";
        ctx.lineWidth = isPairGap ? 2.8 : 1.6;
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.lineTo(mx - ux * gapHalf, my - uy * gapHalf);
        ctx.moveTo(mx + ux * gapHalf, my + uy * gapHalf);
        ctx.lineTo(b.sx, b.sy);
        ctx.stroke();
        ctx.setLineDash([]);
        // 双开环表示“可接受的认识论未闭合”
        for (const sign of [-1, 1]) {{
          ctx.beginPath();
          ctx.arc(mx + sign * ux * gapHalf, my + sign * uy * gapHalf, isPairGap ? 5 : 3.6, 0, Math.PI * 2);
          ctx.fillStyle = "#0b1120";
          ctx.fill();
          ctx.strokeStyle = "#fbbf24";
          ctx.lineWidth = 1.8;
          ctx.stroke();
        }}
        if (isPairGap) {{
          ctx.fillStyle = "#fde68a";
          ctx.font = "bold 11px Segoe UI, Microsoft YaHei, sans-serif";
          ctx.fillText("认识论不完备断口（可接受）", mx + 10, my - 10);
        }}
        ctx.restore();
      }}
    }}

    // 2b. 绘制已证数学非蕴涵（⊬）
    if (state.showNonEnt) {{
      for (const g of (DATA.proven_non_entailments || [])) {{
        const va = cidToVis.get(g.from_cid), vb = cidToVis.get(g.to_cid);
        if (!va || !vb || va === vb) continue;
        const a = visById.get(va), b = visById.get(vb);
        if (!a || !b) continue;
        const isPairNE = state.pairAnalysis && state.pairAnalysis.status === "PROVEN_NON_ENTAILMENT" &&
          (state.pairAnalysis.nonEntailments || []).some(x => x.from_cid === g.from_cid && x.to_cid === g.to_cid);
        const mx = (a.sx + b.sx) * 0.5, my = (a.sy + b.sy) * 0.5;
        ctx.save();
        ctx.setLineDash([3, 4]);
        ctx.strokeStyle = isPairNE ? "#c084fc" : "rgba(168,85,247,0.68)";
        ctx.lineWidth = isPairNE ? 2.8 : 1.6;
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.lineTo(b.sx, b.sy);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.arc(mx, my, isPairNE ? 11 : 8, 0, Math.PI * 2);
        ctx.fillStyle = "#3b0764";
        ctx.fill();
        ctx.strokeStyle = "#d8b4fe";
        ctx.lineWidth = 1.5;
        ctx.stroke();
        ctx.fillStyle = "#f3e8ff";
        ctx.font = (isPairNE ? "bold 11px" : "9.5px") + " Segoe UI, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("⊬", mx, my);
        if (isPairNE) {{
          ctx.textAlign = "left";
          ctx.fillText("已证数学非蕴涵（存在构造反例）", mx + 14, my - 4);
        }}
        ctx.restore();
      }}
    }}

    // 3. 绘制互斥爆炸原理冲突弧（⚡✕⚡）
    if (state.showMutex) {{
      for (const m of DATA.mutex_hypotheses) {{
        const va = cidToVis.get(m.cid_a), vb = cidToVis.get(m.cid_b);
        if (!va || !vb || va === vb) continue;
        const a = visById.get(va), b = visById.get(vb);
        if (!a || !b) continue;
        const isPairBoom = state.pairAnalysis && state.pairAnalysis.status === "CONTRADICTION_EXPLOSION" &&
          state.pairAnalysis.conflicts.some(c => c.cid_a === m.cid_a && c.cid_b === m.cid_b);
        const mx = (a.sx + b.sx) * 0.5, my = (a.sy + b.sy) * 0.5 - 24;
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.quadraticCurveTo(mx, my, b.sx, b.sy);
        ctx.strokeStyle = isPairBoom ? "#ef4444" : "rgba(239,68,68,0.65)";
        ctx.lineWidth = isPairBoom ? 3.2 : 1.7;
        ctx.stroke();
        const bx = 0.25 * a.sx + 0.5 * mx + 0.25 * b.sx;
        const by = 0.25 * a.sy + 0.5 * my + 0.25 * b.sy;
        ctx.beginPath();
        ctx.arc(bx, by, isPairBoom ? 12 : 8.5, 0, Math.PI * 2);
        ctx.fillStyle = "#7f1d1d";
        ctx.fill();
        ctx.strokeStyle = "#fca5a5";
        ctx.lineWidth = 1.5;
        ctx.stroke();
        ctx.fillStyle = "#fecaca";
        ctx.font = (isPairBoom ? "bold 11px" : "9.5px") + " Segoe UI, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("✕", bx, by);
        if (isPairBoom) {{
          ctx.textAlign = "left";
          ctx.fillText("互斥冲突 · 触发爆炸原理 (H1∧H2⊢⊥⊢∀Q)", bx + 15, by - 4);
        }}
        ctx.restore();
      }}
    }}

    // 4. 画家算法按深度从远到近绘制所有节点 / 宏簇 / 合并组
    projList.sort((a, b) => b.depth - a.depth);
    lastProjected = projList;
    const startVis = cidToVis.get(state.startCid);
    const endVis = cidToVis.get(state.endCid);
    const visibleNodeCount = projList.filter(it => it.kind === "node").length;

    for (const it of projList) {{
      const r = Math.max(4.5, it.radius * it.scale);
      const isStart = it.id === startVis;
      const isEnd = it.id === endVis;
      const isSel = it.id === state.selectedId;
      const isHover = it.id === state.hoveredId;
      const isMulti = it.kind === "node" && state.multiSelect.has(it.id);
      const isPath = activePathVis.has(it.id);
      const tlOk = isItemHighlightedByTL(it);

      ctx.save();
      ctx.globalAlpha = tlOk ? 1.0 : 0.16;

      if (isStart || isEnd || isPath || isSel || isMulti) {{
        ctx.beginPath();
        ctx.arc(it.sx, it.sy, r + 5, 0, Math.PI * 2);
        ctx.fillStyle = isStart ? "rgba(56,189,248,0.28)" :
                        isEnd ? "rgba(16,185,129,0.28)" :
                        isMulti ? "rgba(244,114,182,0.32)" :
                        isPath ? "rgba(16,185,129,0.22)" : "rgba(255,255,255,0.2)";
        ctx.fill();
      }}

      // 形状区分：宏簇=圆角六边形、自定义合并组=双环大圆、H假设=菱形、T定理=圆、P/D=柔和圆
      ctx.beginPath();
      if (it.kind === "facet") {{
        for (let k = 0; k < 6; k++) {{
          const a = (Math.PI / 3) * k - Math.PI / 6;
          const px = it.sx + r * Math.cos(a), py = it.sy + r * Math.sin(a);
          if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }}
        ctx.closePath();
      }} else if (it.kind === "node" && it.node.cat === "H") {{
        ctx.moveTo(it.sx, it.sy - r * 1.15);
        ctx.lineTo(it.sx + r * 1.15, it.sy);
        ctx.lineTo(it.sx, it.sy + r * 1.15);
        ctx.lineTo(it.sx - r * 1.15, it.sy);
        ctx.closePath();
      }} else {{
        ctx.arc(it.sx, it.sy, r, 0, Math.PI * 2);
      }}
      ctx.fillStyle = it.color;
      ctx.fill();
      ctx.lineWidth = (isStart || isEnd || isSel || isMulti || it.kind !== "node") ? 2.2 : 1.0;
      ctx.strokeStyle = isStart ? "#38bdf8" :
                        isEnd ? "#34d399" :
                        isMulti ? "#f472b6" :
                        isSel ? "#ffffff" : "rgba(15,23,42,0.85)";
      ctx.stroke();

      if (it.kind === "group") {{
        ctx.beginPath();
        ctx.arc(it.sx, it.sy, r - 4, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(255,255,255,0.65)";
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }}

      // 单节点锥折叠徽标（▼+k / ▲+k）
      if (it.kind === "node" && (it.foldDown > 0 || it.foldUp > 0)) {{
        const parts = [];
        if (it.foldUp > 0) parts.push("▲+" + it.foldUp);
        if (it.foldDown > 0) parts.push("▼+" + it.foldDown);
        const tag = parts.join(" ");
        ctx.font = "bold 9.5px Consolas, monospace";
        const tw = ctx.measureText(tag).width + 8;
        const bx = it.sx - tw * 0.5, by = it.sy - r - 17;
        ctx.fillStyle = "rgba(14,116,144,0.92)";
        ctx.strokeStyle = "#38bdf8";
        ctx.lineWidth = 1.0;
        ctx.fillRect(bx, by, tw, 13);
        ctx.strokeRect(bx, by, tw, 13);
        ctx.fillStyle = "#e0f2fe";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(tag, it.sx, by + 6.5);
      }}

      // 标签渲染（降噪：宏簇/合并组/选中/悬停/活跃路径常显，普通原子节点在放大且节点适中时展开标签）
      const showLbl = it.kind !== "node" || isStart || isEnd || isSel || isHover || isPath || isMulti || it.foldDown > 0 || it.foldUp > 0 || (state.zoom > 1.35 && visibleNodeCount <= 45);
      if (showLbl && tlOk) {{
        ctx.font = (it.kind !== "node" || isHover || isSel ? "bold 11.5px" : "10.5px") + " Segoe UI, Microsoft YaHei, sans-serif";
        ctx.fillStyle = (isStart || isEnd || isSel || isHover || it.kind !== "node") ? "#f8fafc" : "#cbd5e1";
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        const shortLbl = it.label.length > 14 ? it.label.slice(0, 14) + "…" : it.label;
        ctx.fillText(shortLbl, it.sx + r + 4, it.sy);
        if (it.kind !== "node") {{
          ctx.font = "9.5px Consolas, monospace";
          ctx.fillStyle = "#94a3b8";
          ctx.fillText(it.sub, it.sx + r + 4, it.sy + 12);
        }}
      }}
      ctx.restore();
    }}
  }}

  // 命中测试（逆序遍历最后绘制的最近节点）
  function hitTest(mx, my) {{
    for (let i = lastProjected.length - 1; i >= 0; i--) {{
      const it = lastProjected[i];
      const r = Math.max(8, it.radius * it.scale + 4);
      if (Math.hypot(mx - it.sx, my - it.sy) <= r) return it;
    }}
    return null;
  }}

  // 指针交互：拖动节点 / 旋转 / 平移 / 缩放 / 双击展开缩小
  let pointerAction = null; // "orbit" | "pan" | "drag-item"
  let dragTarget = null;
  let lastX = 0, lastY = 0, downX = 0, downY = 0, moved = false;

  canvas.addEventListener("contextmenu", e => e.preventDefault());
  canvas.addEventListener("pointerdown", e => {{
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    lastX = downX = mx; lastY = downY = my; moved = false;
    canvas.setPointerCapture(e.pointerId);
    if (e.button === 2 || e.button === 1 || e.altKey) {{
      pointerAction = "pan";
      canvas.classList.add("dragging");
      return;
    }}
    const hit = hitTest(mx, my);
    if (hit) {{
      pointerAction = "drag-item";
      dragTarget = hit;
      canvas.classList.add("dragging");
    }} else {{
      pointerAction = "orbit";
      canvas.classList.add("dragging");
    }}
  }});

  canvas.addEventListener("pointermove", e => {{
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    if (!pointerAction) {{
      const hit = hitTest(mx, my);
      const nid = hit ? hit.id : null;
      if (nid !== state.hoveredId) {{
        state.hoveredId = nid;
        canvas.style.cursor = nid ? "pointer" : "grab";
        render();
      }}
      return;
    }}
    const dx = mx - lastX, dy = my - lastY;
    lastX = mx; lastY = my;
    if (Math.hypot(mx - downX, my - downY) > 4) moved = true;
    if (pointerAction === "orbit") {{
      state.yaw += dx * 0.007;
      state.pitch = Math.max(-1.45, Math.min(1.45, state.pitch + dy * 0.007));
      render();
    }} else if (pointerAction === "pan") {{
      state.panX += dx;
      state.panY += dy;
      render();
    }} else if (pointerAction === "drag-item" && dragTarget) {{
      const d = screenDeltaToWorld(dx, dy, dragTarget.scale);
      if (dragTarget.kind === "node") {{
        const p = state.nodePos.get(dragTarget.id);
        p.x += d.dx; p.y += d.dy; p.z += d.dz;
      }} else if (dragTarget.kind === "facet") {{
        const fp = state.facetPos.get(dragTarget.facet.id);
        fp.x += d.dx; fp.y += d.dy; fp.z += d.dz;
        for (const c of dragTarget.members) {{
          const np = state.nodePos.get(c);
          np.x += d.dx; np.y += d.dy; np.z += d.dz;
        }}
      }} else if (dragTarget.kind === "group") {{
        dragTarget.group.x += d.dx; dragTarget.group.y += d.dy; dragTarget.group.z += d.dz;
        for (const c of dragTarget.group.members) {{
          const np = state.nodePos.get(c);
          np.x += d.dx; np.y += d.dy; np.z += d.dz;
        }}
      }}
      render();
    }}
  }});

  canvas.addEventListener("pointerup", e => {{
    canvas.classList.remove("dragging");
    if (!moved && dragTarget) {{
      handleItemClick(dragTarget, e.shiftKey);
    }}
    pointerAction = null; dragTarget = null;
  }});

  canvas.addEventListener("dblclick", e => {{
    const rect = canvas.getBoundingClientRect();
    const hit = hitTest(e.clientX - rect.left, e.clientY - rect.top);
    if (!hit) return;
    if (hit.kind === "facet") {{
      state.collapsedFacets.delete(hit.facet.id);
      syncSelectedValidity();
      refreshFacetList(); renderDetail(); render();
    }} else if (hit.kind === "node") {{
      const hasDown = (adjLogicDown.get(hit.id) || []).length > 0;
      const hasUp = (adjLogicUp.get(hit.id) || []).length > 0;
      if (hasDown) {{
        if (state.collapsedDownCones.has(hit.id)) state.collapsedDownCones.delete(hit.id);
        else state.collapsedDownCones.add(hit.id);
      }} else if (hasUp) {{
        if (state.collapsedUpCones.has(hit.id)) state.collapsedUpCones.delete(hit.id);
        else state.collapsedUpCones.add(hit.id);
      }}
      state.selectedId = hit.id;
      render(); renderDetail();
    }} else if (hit.kind === "group") {{
      state.customGroups = state.customGroups.filter(g => g.id !== hit.id);
      if (state.selectedId === hit.id) state.selectedId = null;
      renderDetail(); render();
    }}
  }});

  canvas.addEventListener("wheel", e => {{
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    state.zoom = Math.max(0.35, Math.min(3.4, state.zoom * factor));
    render();
  }}, {{ passive: false }});

  function handleItemClick(it, shiftKey) {{
    if (it.kind === "node" && state.pickMode) {{
      if (state.pickMode === "start") {{
        state.startCid = it.id;
        document.getElementById("sel-start").value = it.id;
      }} else {{
        state.endCid = it.id;
        document.getElementById("sel-end").value = it.id;
      }}
      state.pickMode = null;
      updatePickButtons();
      recomputePair();
      return;
    }}
    if (it.kind === "node" && (shiftKey || state.mergeMode)) {{
      if (state.multiSelect.has(it.id)) state.multiSelect.delete(it.id);
      else state.multiSelect.add(it.id);
      document.getElementById("sel-cnt").textContent = String(state.multiSelect.size);
      render();
      return;
    }}
    state.selectedId = it.id;
    renderDetail();
    render();
  }}

  function esc(s) {{
    return String(s || "").replace(/[&<>"]/g, c => ({{ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;" }}[c]));
  }}

  function recomputePair() {{
    state.pairAnalysis = analyzePair(state.startCid, state.endCid);
    renderPairPanel();
    render();
  }}

  function renderPairPanel() {{
    const box = document.getElementById("pair-body");
    const r = state.pairAnalysis;
    if (!r) {{
      box.innerHTML = '<div style="color:var(--muted);">选择起点与终点，或点击左侧预设，即可查看全部无矛盾单向逻辑线、认识论断口或爆炸原理拦截。</div>';
      return;
    }}
    const sName = byCid.get(r.startCid).name_zh;
    const eName = byCid.get(r.endCid).name_zh;
    if (r.status === "CONTRADICTION_EXPLOSION") {{
      const conflictsHtml = r.conflicts.map(c => `
        <div class="path-card" style="border-color:rgba(239,68,68,.45);">
          <div class="kv"><b>互斥前提对：</b>${{esc(c.name_a)}} 与 ${{esc(c.name_b)}}</div>
          <div class="kv"><b>原因：</b>${{esc(c.reason_zh)}}</div>
          <div class="kv"><b>形式定理：</b><span class="mono">${{esc(c.explosion_theorem)}}</span>（H₁ ∧ H₂ ⊢ ⊥ ⊢ ∀Q）</div>
        </div>
      `).join("");
      box.innerHTML = `<div class="verdict boom">
        <h4>⚡✕⚡ 逻辑冲突：触发爆炸原理（命中 ${{r.conflicts.length}} 组互斥前提）</h4>
        <div class="kv"><b>起点与终点：</b>${{esc(sName)}} ⚡ ${{esc(eName)}}</div>
        ${{conflictsHtml}}
      </div>`;
      return;
    }}
    if (r.status === "CONSISTENT_MULTI_PATH") {{
      const pathHtml = r.paths.slice(0, 8).map((p, idx) => {{
        const chain = p.map(c => esc(byCid.get(c).name_zh)).join(" → ");
        return `<div class="path-card"><b>路径 #${{idx + 1}}</b>（${{p.length - 1}} 步）：${{chain}}</div>`;
      }}).join("") + (r.paths.length > 8 ? `<div style="color:var(--muted);font-size:11px;margin-top:4px;">已展示前 8 条（共检出 ${{r.paths.length}} 条无矛盾路径）</div>` : "");
      const hypsHtml = r.jointHyps.length
        ? r.jointHyps.map(h => `<span class="chip hyp" data-jump="${{h}}">${{esc(byCid.get(h).name_zh)}}</span>`).join("")
        : '<span style="color:#6ee7b7;">零物理或经验建模假设（纯数学推导链）</span>';
      box.innerHTML = `<div class="verdict ok">
        <h4>✔ 无矛盾单向多路径（共检出 ${{r.paths.length}} 条）</h4>
        <div class="kv"><b>方向：</b>${{r.reversed ? esc(eName) + " → " + esc(sName) + "（反向单向可达）" : esc(sName) + " → " + esc(eName)}}</div>
        <div class="kv"><b>联合假设锥：</b><br>${{hypsHtml}}</div>
        ${{pathHtml}}
      </div>`;
      bindJumpChips(box);
      return;
    }}
    if (r.status === "PROVEN_NON_ENTAILMENT") {{
      const neHtml = (r.nonEntailments || []).map(g => `
        <div class="path-card" style="border-color:rgba(168,85,247,.5);">
          <b>${{esc(g.title_zh)}}</b><br>
          ${{esc(g.missing_bridge_zh)}}
          ${{g.alternative_cid ? `<div style="margin-top:5px;"><button class="ok-btn" data-alt-end="${{g.alternative_cid}}">改走可证补齐推导链：${{esc(g.alternative_name)}}</button></div>` : ""}}
        </div>
      `).join("");
      box.innerHTML = `<div class="verdict nonent">
        <h4>⊬ 已证数学非蕴涵（存在严格构造反例）</h4>
        <div class="kv"><b>端点：</b>${{esc(sName)}} ⊬ ${{esc(eName)}}</div>
        ${{neHtml}}
      </div>`;
      bindAltButtons(box);
      return;
    }}
    if (r.status === "EPISTEMIC_INCOMPLETENESS_GAP") {{
      const gHtml = (r.gaps || []).map(g => `
        <div class="path-card">
          <b>${{esc(g.title_zh)}}</b><br>
          ${{esc(g.missing_bridge_zh)}}
          ${{g.alternative_cid ? `<div style="margin-top:5px;"><button class="ok-btn" data-alt-end="${{g.alternative_cid}}">改走可测替代推导链：${{esc(g.alternative_name)}}</button></div>` : ""}}
        </div>
      `).join("");
      box.innerHTML = `<div class="verdict gap">
        <h4>╌╌○ ○╌╌ 认识论不完备断口（可接受 · 非矛盾）</h4>
        <div class="kv"><b>端点：</b>${{esc(sName)}} ╌╌○ ○╌╌ ${{esc(eName)}}</div>
        ${{gHtml}}
      </div>`;
      bindAltButtons(box);
      return;
    }}
    // 图中无显式逻辑推导路径（UNPROVEN_NO_GRAPH_PATH：图无路径不代表已证逻辑独立）
    const revPathHtml = (r.reversePaths && r.reversePaths.length > 0)
      ? `<div class="path-card">反向存在 ${{r.reversePaths.length}} 条单向逻辑路径（${{esc(eName)}} → ${{esc(sName)}}），当前正向无图路径。<div style="margin-top:5px;"><button class="ok-btn" id="btn-swap-pair-dir">切换为反向查询</button></div></div>`
      : "";
    const revNeHtml = (r.reverseNonEntailments && r.reverseNonEntailments.length > 0)
      ? `<div class="path-card">提示：已登记反向数学非蕴涵（${{esc(eName)}} ⊬ ${{esc(sName)}}），但正向方向未登记非蕴涵反例。</div>`
      : "";
    const relHintHtml = ((r.gaps && r.gaps.length > 0) || (r.nonEntailments && r.nonEntailments.length > 0))
      ? `<div class="path-card">上游背景提示：祖先锥涉及已登记认识论断口或弱前提非蕴涵（共 ${{(r.gaps || []).length + (r.nonEntailments || []).length}} 项），因前提增强不满足反单调继承，不越级断言当前节点对非蕴涵。</div>`
      : "";
    const selfNote = r.startCid === r.endCid
      ? '<div class="path-card">起点与终点为同一词条，不构成跨词条单向推导链。</div>'
      : '<div class="path-card">正向未检出无矛盾单向逻辑推导路径，亦未命中直接登记的认识论断口、已证非蕴涵或互斥前提对（图无显式路径，不宣称逻辑独立）。</div>';
    box.innerHTML = `<div class="verdict indep">
      <h4>◇ 未证无图路径（非冲突 · 未宣称逻辑独立）</h4>
      <div class="kv"><b>端点：</b>${{esc(sName)}} ◇ ${{esc(eName)}}</div>
      ${{selfNote}}
      ${{relHintHtml}}
      ${{revPathHtml}}
      ${{revNeHtml}}
    </div>`;
    const swapBtn = document.getElementById("btn-swap-pair-dir");
    if (swapBtn) {{
      swapBtn.addEventListener("click", () => {{
        focusPair(state.endCid, state.startCid);
      }});
    }}
  }}

  function bindAltButtons(box) {{
    box.querySelectorAll("[data-alt-end]").forEach(btn => {{
      btn.addEventListener("click", () => {{
        const alt = btn.getAttribute("data-alt-end");
        const altNode = byCid.get(alt);
        let startCid = state.startCid;
        const probe = analyzePair(startCid, alt);
        if (!probe || probe.status !== "CONSISTENT_MULTI_PATH" || startCid === alt) {{
          const ups = (altNode && altNode.upstream_cids) ? altNode.upstream_cids : [];
          let bestStart = "";
          for (const u of ups) {{
            const un = byCid.get(u);
            if (!un) continue;
            if (!bestStart) {{ bestStart = u; continue; }}
            const bn = byCid.get(bestStart);
            const uPref = un.topo_depth >= 1 ? un.topo_depth : 99;
            const bPref = bn.topo_depth >= 1 ? bn.topo_depth : 99;
            if (uPref < bPref) bestStart = u;
          }}
          if (bestStart) startCid = bestStart;
        }}
        focusPair(startCid, alt);
      }});
    }});
  }}

  function jumpToCid(cid) {{
    const n = byCid.get(cid);
    if (!n) return false;
    state.collapsedFacets.delete(n.primary_facet);
    for (const anchor of [...state.collapsedDownCones]) {{
      if (collectReachable(anchor, adjLogicDown).has(cid)) state.collapsedDownCones.delete(anchor);
    }}
    for (const anchor of [...state.collapsedUpCones]) {{
      if (collectReachable(anchor, adjLogicUp).has(cid)) state.collapsedUpCones.delete(anchor);
    }}
    state.customGroups = state.customGroups.filter(g => !g.members.includes(cid));
    state.selectedId = cid;
    refreshFacetList(); render(); renderDetail();
    return true;
  }}

  function bindJumpChips(container) {{
    container.querySelectorAll("[data-jump]").forEach(el => {{
      el.addEventListener("click", () => {{ jumpToCid(el.getAttribute("data-jump")); }});
    }});
  }}

  function syncSelectedValidity() {{
    const id = state.selectedId;
    if (!id) return;
    if (id.startsWith("group:")) {{
      if (!state.customGroups.some(g => g.id === id)) state.selectedId = null;
    }} else if (id.startsWith("facet:")) {{
      const fid = id.slice(6);
      if (!state.collapsedFacets.has(fid)) state.selectedId = null;
    }} else {{
      const n = byCid.get(id);
      if (!n) state.selectedId = null;
      else if (state.collapsedFacets.has(n.primary_facet)) state.selectedId = "facet:" + n.primary_facet;
    }}
  }}

  function renderDetail() {{
    const box = document.getElementById("detail-body");
    const id = state.selectedId;
    if (!id) {{
      box.innerHTML = '<div style="color:var(--muted);">点击画布中任意节点、扇区宏簇或合并组查看详情。</div>';
      return;
    }}
    if (id.startsWith("facet:")) {{
      const fid = id.slice(6);
      const f = facetMap.get(fid);
      const ms = DATA.nodes.filter(n => n.primary_facet === fid);
      box.innerHTML = `
        <div class="kv"><b>学科扇区宏簇：</b>${{esc(f.title_zh)}}（<span class="mono">${{esc(fid)}}</span>）</div>
        <div class="kv"><b>包含原子词条：</b>${{ms.length}} 条，单向深度 Z=${{f.min_depth}}..${{f.max_depth}}</div>
        <div class="btn-row"><button id="btn-detail-expand">展开该宏簇为原子节点</button></div>
        <div style="margin-top:6px;">${{ms.map(m => `<span class="chip" data-jump="${{m.cid}}">[${{m.cat}}] ${{esc(m.name_zh)}}</span>`).join("")}}</div>
      `;
      document.getElementById("btn-detail-expand").onclick = () => {{
        state.collapsedFacets.delete(fid); syncSelectedValidity(); refreshFacetList(); renderDetail(); render();
      }};
      bindJumpChips(box);
      return;
    }}
    if (id.startsWith("group:")) {{
      const g = state.customGroups.find(x => x.id === id);
      if (!g) return;
      const cls = g.info.status === "boom" ? "boom" : (g.info.status === "nonent" ? "nonent" : (g.info.status === "gap" ? "gap" : "ok"));
      const title = g.info.status === "boom" ? "⚡✕⚡ 组内含互斥前提（触发爆炸原理）" :
                    g.info.status === "nonent" ? "⊬ 组内含已证数学非蕴涵（存在反例）" :
                    g.info.status === "gap" ? "╌╌○ ○╌╌ 组内含认识论不完备断口（可接受）" : "✔ 组内演绎无矛盾";
      box.innerHTML = `
        <div class="verdict ${{cls}}"><h4>${{esc(g.label)}} · ${{title}}</h4>
        <div class="kv"><b>成员（${{g.members.length}}）：</b><br>${{g.members.map(c => `<span class="chip" data-jump="${{c}}">${{esc(byCid.get(c).name_zh)}}</span>`).join("")}}</div>
        ${{g.info.conflicts.map(c => `<div class="kv"><b>冲突：</b>${{esc(c.name_a)}} ⚡ ${{esc(c.name_b)}} — ${{esc(c.reason_zh)}}</div>`).join("")}}
        ${{(g.info.nonEnts || []).map(ne => `<div class="kv"><b>已证非蕴涵：</b>${{esc(ne.title_zh)}} — ${{esc(ne.missing_bridge_zh)}}</div>`).join("")}}
        ${{g.info.gaps.map(gp => `<div class="kv"><b>断口：</b>${{esc(gp.title_zh)}} — ${{esc(gp.missing_bridge_zh)}}</div>`).join("")}}
        <div class="btn-row"><button id="btn-unpack-this">拆开此合并组</button></div></div>
      `;
      document.getElementById("btn-unpack-this").onclick = () => {{
        state.customGroups = state.customGroups.filter(x => x.id !== g.id);
        state.selectedId = null; renderDetail(); render();
      }};
      bindJumpChips(box);
      return;
    }}
    const n = byCid.get(id);
    if (!n) return;
    const fNames = n.facets.map(fid => facetMap.get(fid)?.title_zh || fid).join(" / ");
    const tlNames = n.throughlines.map(t => DATA.throughlines.find(x => x.id === t)?.title_zh || t).join(" · ");
    const upHtml = n.direct_deps.length
      ? n.direct_deps.map(c => `<span class="chip" data-jump="${{c}}">${{esc(byCid.get(c).name_zh)}}</span>`).join("")
      : '<span style="color:var(--muted);">无（原始根概念）</span>';
    const downHtml = n.downstream_cids.length
      ? n.downstream_cids.slice(0, 14).map(c => `<span class="chip" data-jump="${{c}}">${{esc(byCid.get(c).name_zh)}}</span>`).join("") +
        (n.downstream_cids.length > 14 ? `<span style="color:var(--muted);font-size:11px;"> 等共 ${{n.downstream_cids.length}} 项</span>` : "")
      : '<span style="color:var(--muted);">末端叶节点</span>';
    const hypHtml = n.inherited_hypotheses.length
      ? n.inherited_hypotheses.map(c => `<span class="chip hyp" data-jump="${{c}}">${{esc(byCid.get(c).name_zh)}}</span>`).join("")
      : '<span style="color:#6ee7b7;">零建模假设（纯数学与纯逻辑）</span>';
    const downReachTotal = collectReachable(n.cid, adjLogicDown).size;
    const upReachTotal = collectReachable(n.cid, adjLogicUp).size;
    const fbNow = state.lastConeFoldBadge.get(n.cid) || {{ down: 0, up: 0 }};
    const downFoldLbl = state.collapsedDownCones.has(n.cid)
      ? `展开下游锥 (已折 ${{fbNow.down}}/${{downReachTotal}})`
      : `折叠下游锥 (${{downReachTotal}})`;
    const upFoldLbl = state.collapsedUpCones.has(n.cid)
      ? `展开上游锥 (已折 ${{fbNow.up}}/${{upReachTotal}})`
      : `折叠上游锥 (${{upReachTotal}})`;
    const caseHtml = n.case_ids.length
      ? n.case_ids.map(cid => {{
          const co = caseMap.get(cid);
          return `<div class="path-card"><span class="chip case">${{esc(cid)}}</span> <b>[${{esc(co.kind)}}]</b> ${{esc(co.title)}}</div>`;
        }}).join("")
      : '<span style="color:var(--muted);">无直接登记案例</span>';

    box.innerHTML = `
      <div class="kv"><b>${{esc(n.name_zh)}}</b> <span class="badge">[${{n.cat}} / ${{n.gclass}}] Z=${{n.topo_depth}}</span></div>
      <div class="kv"><b>内容摘要 CID：</b><span class="mono">${{esc(n.cid)}}</span> · Lean: <span class="mono">${{esc(n.lean_binding)}}</span></div>
      <div class="kv"><b>归属扇区：</b>${{esc(fNames)}}</div>
      <div class="kv"><b>贯穿底线：</b>${{esc(tlNames)}}</div>
      ${{n.def_zh ? `<div class="kv"><b>形式定义句：</b>${{esc(n.def_zh)}}</div>` : ""}}
      ${{n.disambiguation ? `<div class="kv"><b>消歧说明：</b>${{esc(n.disambiguation)}}</div>` : ""}}
      <div class="btn-row">
        <button id="btn-set-s">设为起点 A</button>
        <button id="btn-set-e">设为终点 B</button>
        <button id="btn-fold-down" ${{downReachTotal === 0 ? "disabled" : ""}}>${{downFoldLbl}}</button>
        <button id="btn-fold-up" ${{upReachTotal === 0 ? "disabled" : ""}}>${{upFoldLbl}}</button>
        <button id="btn-shrink-fac">缩小所属扇区</button>
      </div>
      <div class="kv"><b>直接前提上游（Z &lt; ${{n.topo_depth}}）：</b><br>${{upHtml}}</div>
      <div class="kv"><b>下游推论引用（Z &gt; ${{n.topo_depth}}）：</b><br>${{downHtml}}</div>
      <div class="kv"><b>继承假设锥：</b><br>${{hypHtml}}</div>
      ${{n.inherited_unspecified.length ? `<div class="kv"><b>未闭合开放槽：</b>${{n.inherited_unspecified.map(esc).join("；")}}</div>` : ""}}
      ${{n.non_sequitur.length ? `<div class="kv"><b>禁跳步警示：</b>${{n.non_sequitur.map(esc).join("；")}}</div>` : ""}}
      <div class="kv"><b>关联机制案例（${{n.case_ids.length}}）：</b>${{caseHtml}}</div>
    `;
    document.getElementById("btn-set-s").onclick = () => {{ state.startCid = n.cid; document.getElementById("sel-start").value = n.cid; recomputePair(); }};
    document.getElementById("btn-set-e").onclick = () => {{ state.endCid = n.cid; document.getElementById("sel-end").value = n.cid; recomputePair(); }};
    document.getElementById("btn-fold-down").onclick = () => {{
      if (downReachTotal === 0) return;
      if (state.collapsedDownCones.has(n.cid)) state.collapsedDownCones.delete(n.cid);
      else state.collapsedDownCones.add(n.cid);
      render(); renderDetail();
    }};
    document.getElementById("btn-fold-up").onclick = () => {{
      if (upReachTotal === 0) return;
      if (state.collapsedUpCones.has(n.cid)) state.collapsedUpCones.delete(n.cid);
      else state.collapsedUpCones.add(n.cid);
      render(); renderDetail();
    }};
    document.getElementById("btn-shrink-fac").onclick = () => {{ state.collapsedFacets.add(n.primary_facet); state.selectedId = "facet:" + n.primary_facet; refreshFacetList(); renderDetail(); render(); }};
    bindJumpChips(box);
  }}

  // 初始化左侧控件
  const selStart = document.getElementById("sel-start");
  const selEnd = document.getElementById("sel-end");
  const optEmpty = '<option value="">— 选择概念节点 —</option>';
  const sortedNodes = [...DATA.nodes].sort((a, b) => a.topo_depth - b.topo_depth || a.name_zh.localeCompare(b.name_zh, "zh"));
  const optsHtml = optEmpty + sortedNodes.map(n => `<option value="${{n.cid}}">[Z=${{n.topo_depth}} · ${{n.cat}}] ${{esc(n.name_zh)}}</option>`).join("");
  selStart.innerHTML = optsHtml;
  selEnd.innerHTML = optsHtml;
  selStart.onchange = () => {{
    state.startCid = selStart.value;
    if (state.startCid) expandFacetsForCids([state.startCid]);
    refreshFacetList(); recomputePair();
  }};
  selEnd.onchange = () => {{
    state.endCid = selEnd.value;
    if (state.endCid) expandFacetsForCids([state.endCid]);
    refreshFacetList(); recomputePair();
  }};

  const presetBox = document.getElementById("preset-buttons");
  for (const pr of DATA.presets) {{
    const btn = document.createElement("button");
    btn.textContent = pr.label;
    btn.title = pr.desc;
    const pStatus = (analyzePair(pr.start_cid, pr.end_cid) || {{}}).status;
    btn.className = pStatus === "CONTRADICTION_EXPLOSION" ? "boom-btn" : (pStatus === "PROVEN_NON_ENTAILMENT" ? "nonent-btn" : (pStatus === "EPISTEMIC_INCOMPLETENESS_GAP" ? "gap-btn" : "ok-btn"));
    btn.onclick = () => focusPair(pr.start_cid, pr.end_cid);
    presetBox.appendChild(btn);
  }}

  // 演示预设与定位链接 #pair= 共用的起止节点聚焦实现
  function focusPair(startCid, endCid) {{
    state.collapsedFacets = new Set(DATA.facets.map(f => f.id));
    state.collapsedDownCones.clear();
    state.collapsedUpCones.clear();
    state.customGroups = [];
    state.multiSelect.clear();
    document.getElementById("sel-cnt").textContent = "0";
    state.startCid = startCid;
    state.endCid = endCid;
    selStart.value = startCid;
    selEnd.value = endCid;
    state.selectedId = endCid;
    const probe = analyzePair(startCid, endCid);
    const keep = new Set([startCid, endCid]);
    if (probe && probe.paths) {{
      for (const p of probe.paths.slice(0, 8)) for (const c of p) keep.add(c);
    }}
    if (probe && probe.conflicts) {{
      for (const c of probe.conflicts) {{ keep.add(c.cid_a); keep.add(c.cid_b); }}
    }}
    expandFacetsForCids(keep);
    refreshFacetList();
    recomputePair();
    renderDetail();
  }}

  const tlBox = document.getElementById("tl-buttons");
  for (const tl of DATA.throughlines) {{
    const btn = document.createElement("button");
    btn.textContent = tl.title_zh + " (" + tl.node_count + ")";
    btn.onclick = () => {{
      state.activeThroughline = state.activeThroughline === tl.id ? null : tl.id;
      tlBox.querySelectorAll("button").forEach(b => b.classList.remove("active"));
      if (state.activeThroughline) btn.classList.add("active");
      render();
    }};
    tlBox.appendChild(btn);
  }}

  function refreshFacetList() {{
    const fl = document.getElementById("facet-list");
    fl.innerHTML = "";
    for (const f of DATA.facets) {{
      const collapsed = state.collapsedFacets.has(f.id);
      const row = document.createElement("div");
      row.className = "facet-item";
      row.innerHTML = `<span class="facet-dot" style="background:${{f.color}};"></span>
        <span class="facet-name" title="${{esc(f.title_zh)}}">${{esc(f.title_zh)}}</span>
        <span class="badge">${{collapsed ? "已缩小(" + f.node_count + ")" : "已展开(" + f.node_count + ")"}}</span>`;
      row.onclick = () => {{
        if (collapsed) state.collapsedFacets.delete(f.id);
        else state.collapsedFacets.add(f.id);
        syncSelectedValidity();
        refreshFacetList();
        renderDetail();
        render();
      }};
      fl.appendChild(row);
    }}
  }}
  refreshFacetList();

  function updatePickButtons() {{
    document.getElementById("btn-pick-start").classList.toggle("active", state.pickMode === "start");
    document.getElementById("btn-pick-end").classList.toggle("active", state.pickMode === "end");
  }}

  document.getElementById("btn-pick-start").onclick = () => {{ state.pickMode = state.pickMode === "start" ? null : "start"; updatePickButtons(); }};
  document.getElementById("btn-pick-end").onclick = () => {{ state.pickMode = state.pickMode === "end" ? null : "end"; updatePickButtons(); }};
  document.getElementById("btn-clear-pair").onclick = () => {{
    state.startCid = ""; state.endCid = ""; selStart.value = ""; selEnd.value = "";
    state.pairAnalysis = null; renderPairPanel(); render();
  }};

  function updateHudMode() {{
    const mode = state.camMode || "3d";
    document.getElementById("hud-mode").textContent = "当前视图：" + (mode === "3d" ? "3D 透视" : (mode === "zx" ? "Z-X 深度剖面" : "X-Y 扇区俯视")) + (state.lockZ ? "（Z 轴锁定）" : "（全自由拖动）");
  }}

  function setCamPreset(mode) {{
    state.camMode = mode;
    document.getElementById("btn-cam-3d").classList.toggle("active", mode === "3d");
    document.getElementById("btn-cam-zx").classList.toggle("active", mode === "zx");
    document.getElementById("btn-cam-xy").classList.toggle("active", mode === "xy");
    if (mode === "3d") {{ state.yaw = 0.58; state.pitch = 0.36; state.zoom = 1.05; }}
    else if (mode === "zx") {{ state.yaw = 0.0; state.pitch = 0.02; state.zoom = 1.02; }}
    else {{ state.yaw = 0.0; state.pitch = 1.42; state.zoom = 0.96; }}
    state.panX = 0; state.panY = 0;
    updateHudMode();
    render();
  }}
  document.getElementById("btn-cam-3d").onclick = () => setCamPreset("3d");
  document.getElementById("btn-cam-zx").onclick = () => setCamPreset("zx");
  document.getElementById("btn-cam-xy").onclick = () => setCamPreset("xy");
  document.getElementById("btn-reset-view").onclick = () => setCamPreset("3d");
  document.getElementById("btn-reset").onclick = () => {{
    for (const n of DATA.nodes) state.nodePos.set(n.cid, {{x: n.x, y: n.y, z: n.z}});
    for (const f of DATA.facets) state.facetPos.set(f.id, {{x: f.cx, y: f.cy, z: f.cz}});
    state.collapsedFacets = new Set(DATA.facets.map(f => f.id));
    state.collapsedDownCones.clear();
    state.collapsedUpCones.clear();
    state.customGroups = [];
    state.multiSelect.clear();
    state.startCid = "";
    state.endCid = "";
    selStart.value = "";
    selEnd.value = "";
    state.pairAnalysis = null;
    state.selectedId = null;
    document.getElementById("sel-cnt").textContent = "0";
    syncSelectedValidity();
    refreshFacetList();
    renderPairPanel();
    setCamPreset("3d");
    renderDetail();
  }};
  document.getElementById("btn-collapse-all").onclick = () => {{
    for (const f of DATA.facets) state.collapsedFacets.add(f.id);
    syncSelectedValidity();
    refreshFacetList(); renderDetail(); render();
  }};
  document.getElementById("btn-expand-all").onclick = () => {{
    state.collapsedFacets.clear();
    state.collapsedDownCones.clear();
    state.collapsedUpCones.clear();
    syncSelectedValidity();
    refreshFacetList(); render(); renderDetail();
  }};
  document.getElementById("btn-merge-mode").onclick = (e) => {{
    state.mergeMode = !state.mergeMode;
    e.target.textContent = "多选合并模式：" + (state.mergeMode ? "开（点击累加）" : "关");
    e.target.classList.toggle("active", state.mergeMode);
  }};
  document.getElementById("btn-merge-now").onclick = () => {{
    if (state.multiSelect.size < 2) return;
    const members = [...state.multiSelect];
    const cx = members.reduce((a, c) => a + state.nodePos.get(c).x, 0) / members.length;
    const cy = members.reduce((a, c) => a + state.nodePos.get(c).y, 0) / members.length;
    const cz = members.reduce((a, c) => a + state.nodePos.get(c).z, 0) / members.length;
    const info = evalCustomGroup(members);
    const gid = "group:" + (state.groupSeq++);
    const label = "合并组 #" + (state.groupSeq - 1) + " (" + byCid.get(members[0]).name_zh.slice(0, 6) + "等)";
    state.customGroups.push({{ id: gid, label, members, x: cx, y: cy, z: cz, info }});
    state.multiSelect.clear();
    document.getElementById("sel-cnt").textContent = "0";
    state.selectedId = gid;
    renderDetail(); render();
  }};
  document.getElementById("btn-unpack-all").onclick = () => {{
    state.customGroups = [];
    if (state.selectedId && state.selectedId.startsWith("group:")) state.selectedId = null;
    renderDetail(); render();
  }};
  document.getElementById("chk-lock-z").onchange = e => {{ state.lockZ = e.target.checked; updateHudMode(); }};
  document.getElementById("chk-show-param-edges").onchange = e => {{ state.showParamEdges = e.target.checked; render(); }};
  document.getElementById("chk-show-gaps").onchange = e => {{ state.showGaps = e.target.checked; render(); }};
  document.getElementById("chk-show-nonent").onchange = e => {{ state.showNonEnt = e.target.checked; render(); }};
  document.getElementById("chk-show-mutex").onchange = e => {{ state.showMutex = e.target.checked; render(); }};

  // 搜索框（覆盖概念名、别名、CID、Lean 绑定与 core_refs、关联案例编号/标题/定理）
  const searchInput = document.getElementById("search-input");
  const searchResults = document.getElementById("search-results");
  searchInput.addEventListener("input", () => {{ runSearch(searchInput.value); }});

  function runSearch(rawQuery) {{
    const q = String(rawQuery || "").trim().toLowerCase();
    if (!q) {{ searchResults.innerHTML = ""; document.getElementById("search-count").textContent = ""; return []; }}
    const hits = DATA.nodes.filter(n =>
      n.name_zh.toLowerCase().includes(q) ||
      n.cid.toLowerCase().includes(q) ||
      n.lean_binding.toLowerCase().includes(q) ||
      n.aliases.some(a => a.toLowerCase().includes(q)) ||
      (n.core_refs || []).some(r => r.toLowerCase().includes(q)) ||
      n.case_ids.some(c => c.toLowerCase().includes(q)) ||
      (n.case_titles || []).some(t => t.toLowerCase().includes(q)) ||
      (n.case_theorems || []).some(t => t.toLowerCase().includes(q))
    ).slice(0, 12);
    document.getElementById("search-count").textContent = hits.length + " 命中";
    searchResults.innerHTML = hits.map(n => `<span class="chip" data-jump="${{n.cid}}">[Z=${{n.topo_depth}}] ${{esc(n.name_zh)}}</span>`).join("");
    bindJumpChips(searchResults);
    return hits;
  }}

  // 使用说明卡片：首次打开自动显示，可在浏览器本地记忆“不再自动显示”（file:// 下禁用 localStorage 时降级为每次显示）
  const HELP_KEY = "cae-axiom-panorama-help-dismissed";
  const helpOverlay = document.getElementById("help-overlay");
  const helpDismissChk = document.getElementById("chk-help-dismiss");
  function helpDismissed() {{
    try {{ return window.localStorage.getItem(HELP_KEY) === "1"; }} catch (e) {{ return false; }}
  }}
  function setHelpDismissed(v) {{
    try {{
      if (v) window.localStorage.setItem(HELP_KEY, "1");
      else window.localStorage.removeItem(HELP_KEY);
    }} catch (e) {{ /* 本地存储不可用时不记忆 */ }}
  }}
  function openHelp() {{
    helpDismissChk.checked = helpDismissed();
    helpOverlay.classList.add("open");
  }}
  function closeHelp() {{
    setHelpDismissed(helpDismissChk.checked);
    helpOverlay.classList.remove("open");
  }}
  document.getElementById("btn-help").onclick = openHelp;
  document.getElementById("btn-help-close").onclick = closeHelp;
  helpOverlay.addEventListener("click", e => {{ if (e.target === helpOverlay) closeHelp(); }});
  document.addEventListener("keydown", e => {{ if (e.key === "Escape" && helpOverlay.classList.contains("open")) closeHelp(); }});

  // 定位链接：#q=<URL 编码检索文本> 或 #pair=<起点 CID>,<终点 CID>；未识别时返回 false
  function applyLocationHash() {{
    const raw = String(window.location.hash || "").replace(/^#/, "");
    if (!raw) return false;
    const eq = raw.indexOf("=");
    if (eq <= 0) return false;
    const key = raw.slice(0, eq);
    let value = "";
    try {{ value = decodeURIComponent(raw.slice(eq + 1).replace(/\\+/g, " ")).trim(); }} catch (e) {{ value = ""; }}
    if (key === "q") {{
      searchInput.value = value;
      const hits = runSearch(value);
      if (!value || hits.length === 0) {{
        document.getElementById("search-count").textContent = "0 命中";
        searchResults.innerHTML = `<span style="color:var(--muted);">定位链接未命中：${{esc(value || raw.slice(eq + 1))}}</span>`;
      }} else if (hits.length === 1) {{
        jumpToCid(hits[0].cid);
      }}
      return true;
    }}
    if (key === "pair") {{
      const parts = value.split(",").map(x => x.trim());
      const startCid = parts[0] || "";
      const endCid = parts[1] || "";
      const bad = [];
      if (!byCid.has(startCid)) bad.push("起点 " + (startCid || "（缺失）"));
      if (!byCid.has(endCid)) bad.push("终点 " + (endCid || "（缺失）"));
      if (parts.length !== 2 || bad.length) {{
        document.getElementById("pair-body").innerHTML =
          `<div class="verdict boom"><h4>定位链接无效</h4><div class="kv">${{esc(bad.length ? bad.join("；") + " 不是现役概念 CID" : "#pair= 须恰含两个以逗号分隔的 CID")}}</div></div>`;
        return true;
      }}
      focusPair(startCid, endCid);
      return true;
    }}
    return false;
  }}
  window.addEventListener("hashchange", () => {{ applyLocationHash(); }});

  // 渲染 Lean 摘要
  document.getElementById("lean-summary").innerHTML = DATA.lean.modules.map(m =>
    `<div class="kv"><b>${{esc(m.module)}}.lean</b>：${{m.theorem_count}} 公开定理 · ${{m.struct_count}} 多态结构</div>`
  ).join("") + `<div class="kv" style="color:var(--muted);">允许公理白名单：${{DATA.lean.allowed_axioms.join(", ")}}</div>`;

  resize();
  if (!applyLocationHash() && !helpDismissed()) openHelp();
}})();
</script>
</body>
</html>
"""


def _assert_svg_text_fits(text: str, max_width_px: float, font_size: float) -> str:
    est = sum(font_size * (0.98 if ord(ch) > 127 else 0.56) for ch in text)
    if est <= max_width_px:
        return text
    out: list[str] = []
    acc = font_size
    for ch in text:
        w = font_size * (0.98 if ord(ch) > 127 else 0.56)
        if acc + w > max_width_px:
            break
        out.append(ch)
        acc += w
    return "".join(out) + "…"


def render_panorama_svg(
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path,
    *,
    include_local: bool = False,
    payload: dict[str, Any] | None = None,
) -> str:
    """单源导出三维单向无环公理图极简结构矢量图（合法 XML、正有限 viewBox、零禁用词）。"""
    if payload is None:
        payload = build_panorama_payload(lexicon_dir, cases_path, lean_dir, include_local=include_local)
    s = payload["summary"]
    facets = {f["id"]: f for f in payload["facets"]}

    _svg_short_titles: dict[str, str] = {
        "algebra_operator": "代数、局部层与非对易",
        "diff_geom_measure": "微分流形与黎曼分岔",
        "measure_stochastic": "测度、滤子鞅与随机",
        "param_manifold_nlp": "参数流形与广义规划",
        "functional_metric_space": "泛函分析与赋距空间",
        "relativity_spacetime": "时空叶状与动态度规",
        "quantum_operator": "量子力学与投影反作用",
        "rational_mechanics": "理性力学与守恒支线A",
        "statistical_thermodynamics": "平衡统计热力支线B",
        "chaos_multiscale": "混沌与正李雅普诺夫",
    }
    _svg_tl_short_titles: dict[str, str] = {
        "error_residual": "偏差、残差与全局连续参考空间",
    }

    def card(x: int, y: int, w: int, h: int, fid: str, short_sub: str) -> str:
        f = facets[fid]
        col = html.escape(f["color"])
        if w <= 210:
            raw_title = _svg_short_titles.get(fid, f["title_zh"])
            title = html.escape(_assert_svg_text_fits(raw_title, w - 18, 11.5))
            sub1 = html.escape(_assert_svg_text_fits(f"{f['node_count']} 词条 · Z={f['min_depth']}..{f['max_depth']}", w - 18, 10.0))
            sub2 = html.escape(_assert_svg_text_fits(short_sub, w - 18, 10.0))
            return (
                f'<g>'
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#111827" stroke="{col}" stroke-width="1.6"/>'
                f'<rect x="{x}" y="{y}" width="6" height="{h}" rx="3" fill="{col}"/>'
                f'<text x="{x + 12}" y="{y + 20}" fill="#f1f5f9" font-size="11.5" font-weight="700">{title}</text>'
                f'<text x="{x + 12}" y="{y + 38}" fill="#94a3b8" font-size="10">{sub1}</text>'
                f'<text x="{x + 12}" y="{y + 53}" fill="#cbd5e1" font-size="10">{sub2}</text>'
                f'</g>'
            )
        title = html.escape(_assert_svg_text_fits(f["title_zh"], w - 20, 12.5))
        sub = html.escape(_assert_svg_text_fits(f"{f['node_count']} 词条 · Z={f['min_depth']}..{f['max_depth']} · {short_sub}", w - 20, 10.5))
        return (
            f'<g>'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#111827" stroke="{col}" stroke-width="1.6"/>'
            f'<rect x="{x}" y="{y}" width="6" height="{h}" rx="3" fill="{col}"/>'
            f'<text x="{x + 14}" y="{y + 22}" fill="#f1f5f9" font-size="12.5" font-weight="700">{title}</text>'
            f'<text x="{x + 14}" y="{y + 42}" fill="#94a3b8" font-size="10.5">{sub}</text>'
            f'</g>'
        )

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1320 780" width="1320" height="780" font-family="Segoe UI, Microsoft YaHei, PingFang SC, sans-serif">',
        '<defs>',
        '<marker id="arr-ok" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981"/>',
        '</marker>',
        '<marker id="arr-gray" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b"/>',
        '</marker>',
        '</defs>',
        '<rect x="0" y="0" width="1320" height="780" fill="#0b1120"/>',
        f'<text x="36" y="38" fill="#f8fafc" font-size="20" font-weight="700">三维单向无环公理图（cae-axioms · {s["facet_count"]} 学科扇区 × {s["throughline_count"]} 贯穿底线）</text>',
        f'<text x="36" y="60" fill="#94a3b8" font-size="12">{s["active_count"]} 现役概念（P/D/T/H）· {s["edge_count"]} 条单向边（Z=0..{s["max_topo_depth"]}）· {s["case_count"]} 案例 · Lean 4.36.0 内核重放 {s["lean_theorem_count"]} 公开定理 / {s["lean_struct_count"]} 多态结构</text>',
        # 左侧 Z 轴标尺（右对齐文字与 x=68 轴线零重叠）
        '<line x1="68" y1="95" x2="68" y2="625" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-gray)"/>',
        '<text x="60" y="116" text-anchor="end" fill="#38bdf8" font-size="10.5" font-weight="700">逻辑根</text>',
        '<text x="60" y="204" text-anchor="end" fill="#38bdf8" font-size="10.5" font-weight="700">数学测度</text>',
        '<text x="60" y="346" text-anchor="end" fill="#38bdf8" font-size="10.5" font-weight="700">物理演化</text>',
        '<text x="60" y="530" text-anchor="end" fill="#818cf8" font-size="10.5" font-weight="700">深层载体</text>',
        # Band 0: 顶心 1 纯逻辑根
        card(90, 86, 860, 54, "logic_identifiability", "零 Int/Nat/Bool · 语义三态 · 爆炸原理 · 商映射可辨识"),
        # Band 1: 内环 5 纯数学核心四扇区与测度随机扇区
        card(90, 170, 164, 62, "algebra_operator", "层粘合与导子"),
        card(264, 170, 164, 62, "diff_geom_measure", "度规体积与斯托克斯"),
        card(438, 170, 164, 62, "measure_stochastic", "鞅塔律与伊藤修正"),
        card(612, 170, 164, 62, "param_manifold_nlp", "流形松弛与全局下界"),
        card(786, 170, 164, 62, "functional_metric_space", "正定赋距与收敛"),
        # Band 2a: 外环 5 并行物理与双支线扇区（时空、量子、理性力学支线 A、平衡统计支线 B、混沌）
        card(90, 272, 160, 62, "relativity_spacetime", "叶状同时与弯曲度规"),
        card(265, 272, 160, 62, "quantum_operator", "投影测量反作用"),
        card(440, 272, 160, 62, "rational_mechanics", "外通量与开放端口"),
        card(615, 272, 160, 62, "statistical_thermodynamics", "零阶强度势与正测度"),
        card(790, 272, 160, 62, "chaos_multiscale", "视界拉伸与孔径不可辨"),
        # Band 2b: 外环第 6 扇区（正测度双支线交汇连续 DAE/PDE）
        card(90, 374, 860, 56, "continuous_dae_pde", "正测度双支线交汇（支线 A 广延端口 + 支线 B 平衡强度态闭合）· 演化残差系与相对完备取舍"),
        # Band 3: 深层 2 扇区（有限字长机器算术 || 晚绑定求积载体与可识别偏差确认）
        card(90, 496, 422, 62, "finite_machine_arith", "非结合舍入破缺 · 精确超累加与全链路复杂度"),
        card(528, 496, 422, 62, "carrier_poly_vv", "晚绑定求积 · 全局连续参考空间与五层可识别偏差"),
        # 主单向箭头（上 -> 下，严格满足 Z_上 < Z_下 三级防倒灌）
        '<line x1="172" y1="140" x2="172" y2="166" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="346" y1="140" x2="346" y2="166" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="520" y1="140" x2="520" y2="166" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="694" y1="140" x2="694" y2="166" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="868" y1="140" x2="868" y2="166" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="172" y1="232" x2="170" y2="268" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="346" y1="232" x2="345" y2="268" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="520" y1="232" x2="520" y2="268" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="694" y1="232" x2="695" y2="268" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="868" y1="232" x2="870" y2="268" stroke="#64748b" stroke-width="1.5" marker-end="url(#arr-gray)"/>',
        '<line x1="170" y1="334" x2="170" y2="370" stroke="#64748b" stroke-width="1.4" marker-end="url(#arr-gray)"/>',
        '<line x1="345" y1="334" x2="345" y2="370" stroke="#64748b" stroke-width="1.4" marker-end="url(#arr-gray)"/>',
        '<line x1="520" y1="334" x2="520" y2="370" stroke="#64748b" stroke-width="1.4" marker-end="url(#arr-gray)"/>',
        '<line x1="695" y1="334" x2="695" y2="370" stroke="#64748b" stroke-width="1.4" marker-end="url(#arr-gray)"/>',
        '<line x1="870" y1="334" x2="870" y2="370" stroke="#64748b" stroke-width="1.4" marker-end="url(#arr-gray)"/>',
        '<line x1="301" y1="430" x2="301" y2="492" stroke="#10b981" stroke-width="2" marker-end="url(#arr-ok)"/>',
        '<line x1="739" y1="430" x2="739" y2="492" stroke="#10b981" stroke-width="2" marker-end="url(#arr-ok)"/>',
        # GR <-> QM 认识论不完备断口（15px 净缝内双开环虚线，与两侧边框零重叠）
        '<line x1="251" y1="303" x2="253" y2="303" stroke="#f59e0b" stroke-width="1.6" stroke-dasharray="1.5,1.5"/>',
        '<circle cx="255.2" cy="303" r="2.0" fill="#0b1120" stroke="#f59e0b" stroke-width="1.3"/>',
        '<circle cx="259.8" cy="303" r="2.0" fill="#0b1120" stroke="#f59e0b" stroke-width="1.3"/>',
        '<line x1="262" y1="303" x2="264" y2="303" stroke="#f59e0b" stroke-width="1.6" stroke-dasharray="1.5,1.5"/>',
        # 右侧四态认识论与爆炸原理图例卡片
        '<rect x="980" y="86" width="304" height="472" rx="10" fill="#111827" stroke="#263249" stroke-width="1.4"/>',
        '<text x="998" y="109" fill="#38bdf8" font-size="14" font-weight="700">四态逻辑与三级防倒灌判据</text>',
        '<line x1="998" y1="129" x2="1058" y2="129" stroke="#10b981" stroke-width="2.6" marker-end="url(#arr-ok)"/>',
        '<text x="1068" y="133" fill="#a7f3d0" font-size="12" font-weight="700">无矛盾单向多路径</text>',
        '<text x="998" y="150" fill="#cbd5e1" font-size="10.5">跨扇区路径严格满足 Z_上 &lt; Z_下，允许汇合</text>',
        '<line x1="998" y1="173" x2="1020" y2="173" stroke="#f59e0b" stroke-width="2.2" stroke-dasharray="5,3"/>',
        '<circle cx="1024" cy="173" r="3.8" fill="#0b1120" stroke="#f59e0b" stroke-width="1.8"/>',
        '<circle cx="1038" cy="173" r="3.8" fill="#0b1120" stroke="#f59e0b" stroke-width="1.8"/>',
        '<line x1="1042" y1="173" x2="1062" y2="173" stroke="#f59e0b" stroke-width="2.2" stroke-dasharray="5,3"/>',
        f'<text x="1068" y="177" fill="#fde68a" font-size="12" font-weight="700">认识论不完备断口（{s["gap_count"]} 处）</text>',
        '<text x="998" y="194" fill="#cbd5e1" font-size="10.5">GR∩QM、微观多体至连续、DAE/PDE、超视界</text>',
        '<text x="998" y="209" fill="#fbbf24" font-size="10.5">可接受且保持语义待定，单列模型形式偏差</text>',
        '<line x1="998" y1="234" x2="1060" y2="234" stroke="#a855f7" stroke-width="2.2" stroke-dasharray="3,4"/>',
        '<circle cx="1029" cy="234" r="7.5" fill="#3b0764" stroke="#d8b4fe" stroke-width="1.4"/>',
        '<text x="1025" y="238" fill="#f3e8ff" font-size="10" font-weight="700">⊬</text>',
        f'<text x="1068" y="238" fill="#e9d5ff" font-size="12" font-weight="700">已证数学非蕴涵（{s["non_entailment_count"]} 处）</text>',
        '<text x="998" y="255" fill="#cbd5e1" font-size="10.5">驻点⊬全局、求积⊬凸包、孔径⊬混沌真值、</text>',
        '<text x="998" y="270" fill="#d8b4fe" font-size="10.5">单步⊬全链路、单极限⊬双极限（须补证书）</text>',
        '<line x1="998" y1="295" x2="1060" y2="295" stroke="#ef4444" stroke-width="2.6"/>',
        '<circle cx="1029" cy="295" r="7.5" fill="#7f1d1d" stroke="#fca5a5" stroke-width="1.4"/>',
        '<text x="1025" y="299" fill="#fecaca" font-size="10" font-weight="700">X</text>',
        f'<text x="1068" y="299" fill="#fca5a5" font-size="12" font-weight="700">互斥冲突触发爆炸原理（{s["mutex_count"]} 对）</text>',
        '<text x="998" y="315" fill="#cbd5e1" font-size="10.5">GR 动态度规 ✕ 无源刚性平直时空背景</text>',
        '<text x="998" y="329" fill="#cbd5e1" font-size="10.5">GR 动态弯曲度规 ✕ 叶状伽利略绝对同时</text>',
        '<text x="998" y="343" fill="#cbd5e1" font-size="10.5">量子投影反作用 ✕ 经典零反作用只读</text>',
        '<text x="998" y="357" fill="#cbd5e1" font-size="10.5">正李雅普诺夫发散 ✕ 全域一致收缩</text>',
        '<text x="998" y="371" fill="#cbd5e1" font-size="10.5">光滑零二次变差 ✕ 布朗正二次变差</text>',
        '<text x="998" y="385" fill="#cbd5e1" font-size="10.5">平衡正统计样本测度 ✕ 零测度点态直接代入</text>',
        '<text x="998" y="401" fill="#fca5a5" font-size="10.5">同链共现即按 H1∧H2⊢⊥⊢∀Q 强制阻断</text>',
        '<line x1="998" y1="415" x2="1266" y2="415" stroke="#263249" stroke-width="1"/>',
        '<text x="998" y="435" fill="#93c5fd" font-size="12" font-weight="700">与配置仓库运行期代码解耦</text>',
        '<text x="998" y="454" fill="#94a3b8" font-size="10.5">本仓库 runtime/l0_core..l3_meta 仅是</text>',
        '<text x="998" y="471" fill="#94a3b8" font-size="10.5">有限上下文有损信道下的一条工程逻辑链。</text>',
        f'<text x="998" y="492" fill="#94a3b8" font-size="10.5">交互版默认全收起 {s["facet_count"]} 宏簇，支持按需展开、</text>',
        '<text x="998" y="509" fill="#94a3b8" font-size="10.5">逻辑锥折叠、多选合并拖动与回初始视角。</text>',
        # 底部四条底层贯穿底线
        '<rect x="90" y="590" width="1194" height="154" rx="10" fill="#111827" stroke="#263249" stroke-width="1.4"/>',
        f'<text x="110" y="616" fill="#38bdf8" font-size="13.5" font-weight="700">四条底层全线贯穿脉络（跨全部 {s["facet_count"]} 学科扇区）</text>',
    ]

    tl_rects = [
        (110, 632, 280, "knowability", "可知、不可知与语义待定边界"),
        (404, 632, 280, "finite_machine", "冯·诺依曼有限机器与精确超累加"),
        (698, 632, 280, "error_residual", "可识别偏差窗口、残差与全局连续参考空间"),
        (992, 632, 272, "cost_vs_cert", "合格证书达标与全生命周期成本"),
    ]
    tl_by_id = {t["id"]: t for t in payload["throughlines"]}
    for rx, ry, rw, tid, sub in tl_rects:
        t = tl_by_id[tid]
        col = html.escape(t["color"])
        raw_tl_title = _svg_tl_short_titles.get(tid, t["title_zh"])
        title = html.escape(_assert_svg_text_fits(f"{raw_tl_title}（{t['node_count']} 词条）", rw - 24, 12.0))
        parts.append(
            f'<g>'
            f'<rect x="{rx}" y="{ry}" width="{rw}" height="92" rx="8" fill="#0f172a" stroke="{col}" stroke-width="1.5"/>'
            f'<text x="{rx + 12}" y="{ry + 28}" fill="#f8fafc" font-size="12" font-weight="700">{title}</text>'
            f'<text x="{rx + 12}" y="{ry + 52}" fill="#cbd5e1" font-size="11">{html.escape(sub)}</text>'
            f'<text x="{rx + 12}" y="{ry + 74}" fill="{col}" font-size="10.5">{html.escape(tid)}</text>'
            f'</g>'
        )

    parts.append("</svg>\n")
    return "\n".join(parts)

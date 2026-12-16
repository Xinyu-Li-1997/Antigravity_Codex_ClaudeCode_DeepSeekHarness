# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受控术语公理机器零外链离线交互式全貌视图单源导出模块。"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

try:
    from runtime.l0_core import core
    from runtime.axioms import lexicon_engine
except ImportError:
    import core  # type: ignore[no-redef]
    import lexicon_engine  # type: ignore[no-redef]

_LEAN_STRUCT_RE = re.compile(
    r"^\s*(?:(private|protected)\s+)?structure\s+([A-Za-z_][A-Za-z0-9_'.]*)(?=\s|[:(\[{]|$)"
)
_LEAN_DOC_OPEN_RE = re.compile(r"^\s*/--(.*)$")
_ALLOWED_LEAN_AXIOMS: tuple[str, ...] = ("propext", "Classical.choice", "Quot.sound")
_LAYER_SEQUENCE: tuple[str, ...] = ("L0", "L1", "L2H", "L2E", "L3", "X")


def _clean_doc_text(raw: str) -> str:
    text = raw.strip()
    if text.startswith("/--"):
        text = text[3:]
    if text.endswith("-/"):
        text = text[:-2]
    return re.sub(r"\s+", " ", text).strip()


def _extract_leading_doc_map(raw_lines: list[str]) -> dict[int, str]:
    """记录每段紧邻声明之前的 /-- ... -/ 文档注释结束行号到正文的映射。"""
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
    """回溯紧邻声明上方的 /-- ... -/ 文档注释（中间仅允许空行或 @[...] 属性行）。"""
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


def _classify_theorem_role(short_name: str, doc: str, module_name: str = "") -> str:
    if short_name.endswith("_nonempty"):
        return "nonempty"
    if module_name == "CaseWitnesses":
        return "counterexample"
    if re.search(r"(?:^|[\s\]])(?:纯代数|构造性)?(?:定理|推论)[：:]", doc):
        return "theorem"
    low = short_name.lower()
    if (
        "反例" in doc
        or "见证" in doc
        or "counterexample" in low
        or low.endswith("_witness")
        or "unbridged" in low
        or "nonunique" in low
        or "pointwise_not_uniform" in low
        or "per_mesh_bound_not_uniform" in low
    ):
        return "counterexample"
    return "theorem"


def _extract_lean_inventory(
    lean_dir: Path,
    by_cid: dict[str, dict[str, Any]],
    cases: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """从 CoreSignatures.lean、GeneratedLexicon.lean 与 CaseWitnesses.lean 单源提取全部公开结构体与公开定理。"""
    case_refs_by_thm: dict[str, list[str]] = {}
    for row in cases:
        cid_case = str(row.get("case_id") or "")
        for thm in row.get("lean_theorems") or []:
            tname = str(thm).strip()
            if tname:
                case_refs_by_thm.setdefault(tname, []).append(cid_case)

    extracted_layers = lexicon_engine.extract_lean_theorem_layers(lean_dir)
    raw_structs: list[dict[str, Any]] = []
    theorems: list[dict[str, Any]] = []

    for fname, module_name in (
        ("CoreSignatures.lean", "CoreSignatures"),
        ("GeneratedLexicon.lean", "GeneratedLexicon"),
        ("CaseWitnesses.lean", "CaseWitnesses"),
    ):
        fpath = lean_dir / fname
        if not fpath.is_file():
            raise ValueError(f"缺少必要 Lean 源文件: {fname}")
        raw_src = core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig").replace("\r\n", "\n")
        raw_lines = raw_src.splitlines()
        cleaned_lines = lexicon_engine._strip_lean_comments_and_strings(raw_src).splitlines()
        doc_by_end_line = _extract_leading_doc_map(raw_lines)

        scope_stack: list[tuple[str, list[str]]] = []
        pending_vis = ""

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
                parts = [p for p in m_ns.group(1).split(".") if p]
                if parts:
                    scope_stack.append(("namespace", parts))
                continue
            m_sec = lexicon_engine._LEAN_SEC_RE.match(line)
            if m_sec:
                pending_vis = ""
                sec_name = m_sec.group(1) or ""
                scope_stack.append(("section", [sec_name] if sec_name else []))
                continue
            m_end = lexicon_engine._LEAN_END_RE.match(line)
            if m_end:
                pending_vis = ""
                if scope_stack:
                    scope_stack.pop()
                continue

            prefix = ".".join(p for kind, grp in scope_stack if kind == "namespace" for p in grp)

            m_struct = _LEAN_STRUCT_RE.match(line)
            if m_struct:
                vis = m_struct.group(1) or pending_vis
                pending_vis = ""
                if vis == "private":
                    continue
                short_name = m_struct.group(2)
                qname = f"{prefix}.{short_name}" if prefix else short_name
                doc = _find_attached_doc(raw_lines, doc_by_end_line, lineno)
                raw_structs.append({
                    "module": module_name,
                    "file": f"lean/{fname}",
                    "line": lineno,
                    "namespace": prefix,
                    "short_name": short_name,
                    "qualified_name": qname,
                    "doc": doc,
                })
                continue

            m_decl = lexicon_engine._LEAN_DECL_RE.match(line)
            if m_decl:
                vis = m_decl.group(1) or pending_vis
                pending_vis = ""
                if vis == "private":
                    continue
                short_name = m_decl.group(3)
                qname = f"{prefix}.{short_name}" if prefix else short_name
                layer = lexicon_engine._resolve_theorem_layer(qname, by_cid, extracted_layers)
                if layer is None:
                    raise ValueError(f"公开定理未登记所属层级: {qname}")
                doc = _find_attached_doc(raw_lines, doc_by_end_line, lineno)
                role = _classify_theorem_role(short_name, doc, module_name)
                theorems.append({
                    "module": module_name,
                    "file": f"lean/{fname}",
                    "line": lineno,
                    "short_name": short_name,
                    "qualified_name": qname,
                    "layer": layer,
                    "role": role,
                    "doc": doc,
                    "linked_case_ids": sorted(dict.fromkeys(case_refs_by_thm.get(qname, []))),
                })
                continue

            if not stripped.startswith("@[") and stripped not in ("noncomputable", "unsafe", "partial"):
                pending_vis = ""

    expected_theorems = lexicon_engine.extract_lean_public_theorems(lean_dir)
    extracted_theorems = {t["qualified_name"] for t in theorems}
    if extracted_theorems != expected_theorems:
        missing = sorted(expected_theorems - extracted_theorems)
        extra = sorted(extracted_theorems - expected_theorems)
        raise ValueError(f"全貌视图提取的 Lean 公开定理集合与词表引擎不一致: missing={missing}, extra={extra}")

    thm_by_qname = {t["qualified_name"]: t for t in theorems}
    structures: list[dict[str, Any]] = []
    for st in raw_structs:
        sname = st["short_name"]
        witness_short = f"{sname[0].lower()}{sname[1:]}_nonempty"
        ns = st["namespace"]
        witness_qname = f"{ns}.{witness_short}" if ns else witness_short
        witness_thm = thm_by_qname.get(witness_qname)
        if witness_thm is None or witness_thm["module"] != st["module"]:
            raise ValueError(f"公开结构体缺少同模块 Nonempty 见证定理: {st['qualified_name']} -> {witness_qname}")
        if not witness_thm["doc"]:
            witness_thm["doc"] = f"结构体 {sname} 的公开零前提 Nonempty 可满足性见证。"
        structures.append({
            "module": st["module"],
            "file": st["file"],
            "line": st["line"],
            "short_name": sname,
            "qualified_name": st["qualified_name"],
            "layer": witness_thm["layer"],
            "witness_theorem": witness_qname,
            "witness_line": witness_thm["line"],
            "doc": st["doc"],
        })

    return structures, theorems


def build_panorama_payload(
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path,
    *,
    include_local: bool = False,
) -> dict[str, Any]:
    """校验全部单源输入并构造零路径、零时间戳的公理机器全貌数据结构。"""
    lex_state = lexicon_engine.verify_lexicon(lexicon_dir)
    if not lex_state["ok"]:
        raise ValueError(f"词表核验未通过，禁止导出全貌视图: {lex_state['errors'][:3]}")

    case_state = lexicon_engine.verify_cases(
        lexicon_dir,
        cases_path,
        lean_dir=lean_dir,
        include_local=include_local,
    )
    if not case_state["ok"]:
        raise ValueError(f"案例库核验未通过，禁止导出全貌视图: {case_state['errors'][:3]}")

    for req_name in ("CoreSignatures.lean", "GeneratedLexicon.lean", "CaseWitnesses.lean", "KernelAudit.lean"):
        if not (lean_dir / req_name).is_file():
            raise ValueError(f"缺少必要 Lean 文件: {req_name}")

    expected_gen = lexicon_engine.render_generated_lean(lexicon_dir).replace("\r\n", "\n")
    actual_gen = (lean_dir / "GeneratedLexicon.lean").read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    if actual_gen != expected_gen:
        raise ValueError("GeneratedLexicon.lean 与 concepts.jsonl 单源导出不一致，请先运行 export-lean。")

    nodes: list[dict[str, Any]] = lex_state["nodes"]
    by_cid: dict[str, dict[str, Any]] = lex_state["by_cid"]
    closure: dict[str, dict[str, list[str]]] = lex_state["closure"]
    grammar: dict[str, Any] = lex_state["grammar"]

    raw_cases: list[dict[str, Any]] = case_state["cases"]
    baseline_count = int(case_state["baseline_case_count"])
    cases_out: list[dict[str, Any]] = []
    case_refs_by_cid: dict[str, list[str]] = {}

    for idx, row in enumerate(raw_cases):
        source_tag = "baseline" if idx < baseline_count else "local"
        case_id = str(row.get("case_id") or "")
        concept_cids = [str(c) for c in (row.get("concept_cids") or [])]
        for ccid in concept_cids:
            case_refs_by_cid.setdefault(ccid, []).append(case_id)
        item_case: dict[str, Any] = {
            "case_id": case_id,
            "schema": int(row.get("schema") or 1),
            "source": source_tag,
            "layer": str(row.get("layer") or ""),
            "kind": str(row.get("kind") or ""),
            "mechanism_pack": str(row.get("mechanism_pack") or ""),
            "verification_status": str(row.get("verification_status") or ""),
            "title": str(row.get("title") or ""),
            "claim": str(row.get("claim") or ""),
            "concept_cids": concept_cids,
            "lean_theorems": [str(t) for t in (row.get("lean_theorems") or [])],
            "missing_premises": [str(m) for m in (row.get("missing_premises") or [])],
            "repair": str(row.get("repair") or ""),
            "depends_on_cases": [str(d) for d in (row.get("depends_on_cases") or [])],
            "provenance": str(row.get("provenance") or ""),
        }
        if row.get("countermodel_scope"):
            item_case["countermodel_scope"] = str(row["countermodel_scope"])
        if row.get("failure_locus"):
            item_case["failure_locus"] = str(row["failure_locus"])
        if isinstance(row.get("paradox_anatomy"), dict):
            item_case["paradox_anatomy"] = {str(k): str(v) for k, v in row["paradox_anatomy"].items()}
        if row.get("erratum_kind"):
            item_case["erratum_kind"] = str(row["erratum_kind"])
        if row.get("target_truth_impact"):
            item_case["target_truth_impact"] = str(row["target_truth_impact"])
        cases_out.append(item_case)

    structures, theorems = _extract_lean_inventory(lean_dir, by_cid, cases_out)

    dependents_map: dict[str, list[str]] = {str(n["cid"]): [] for n in nodes}
    for n in nodes:
        ncid = str(n["cid"])
        for up in closure.get(ncid, {}).get("upstream_cids", []):
            if up in dependents_map:
                dependents_map[up].append(ncid)

    concepts_out: list[dict[str, Any]] = []
    by_layer_concepts: dict[str, int] = {}
    by_cat_concepts: dict[str, int] = {}
    segmented_def_count = 0
    int_seed_cids: set[str] = set()

    for n in nodes:
        cid = str(n["cid"])
        layer = str(n.get("layer") or "")
        cat = str(n.get("cat") or "")
        seed_key = str(n.get("seed_key") or "")
        if seed_key == "L1.Int":
            int_seed_cids.add(cid)
        by_layer_concepts[layer] = by_layer_concepts.get(layer, 0) + 1
        by_cat_concepts[cat] = by_cat_concepts.get(cat, 0) + 1
        if cat in ("D", "T", "H"):
            segmented_def_count += 1

        params_out: list[dict[str, str]] = []
        for p in n.get("params") or []:
            if not isinstance(p, dict):
                continue
            tcid = str(p.get("type_cid") or "")
            params_out.append({
                "name": str(p.get("name") or ""),
                "type_cid": tcid,
                "type_name_zh": str(by_cid.get(tcid, {}).get("name_zh") or ""),
                "prep": str(p.get("prep") or ""),
            })

        raw_aliases = n.get("aliases") if n.get("aliases") is not None else n.get("aliases_zh")
        aliases_list = [str(a) for a in (raw_aliases or []) if str(a).strip()]
        disambig_val = str(n.get("disambiguation") or n.get("disambig_zh") or "")
        reject_val = str(n.get("rejection_reason") or n.get("reject_reason") or "")

        cl = closure.get(cid, {})
        concepts_out.append({
            "cid": cid,
            "layer": layer,
            "rank": int(n.get("rank") or 0),
            "gclass": str(n.get("gclass") or ""),
            "cat": cat,
            "seed_key": seed_key,
            "lean_binding": str(n.get("lean_binding") or ""),
            "name_zh": str(n.get("name_zh") or ""),
            "aliases": aliases_list,
            "aliases_zh": aliases_list,
            "disambiguation": disambig_val,
            "disambig_zh": disambig_val,
            "params": params_out,
            "def_zh": str(n.get("def_zh") or ""),
            "conditions": [str(c) for c in (n.get("conditions") or [])],
            "unspecified": [str(u) for u in (n.get("unspecified") or [])],
            "rejection_reason": reject_val,
            "reject_reason": reject_val,
            "upstream_cids": list(cl.get("upstream_cids", [])),
            "dependent_cids": sorted(dict.fromkeys(dependents_map.get(cid, []))),
            "inherited_hypotheses": list(cl.get("inherited_hypotheses", [])),
            "inherited_unspecified": list(cl.get("inherited_unspecified", [])),
            "linked_case_ids": sorted(dict.fromkeys(case_refs_by_cid.get(cid, []))),
        })

    int_dependent_count = sum(
        1 for icid in int_seed_cids for _ in dependents_map.get(icid, [])
    )
    if int_dependent_count != 0:
        raise ValueError(f"检测到非零的 L1.Int 被依赖计数: {int_dependent_count}")

    core_thms = [t for t in theorems if t["module"] == "CoreSignatures"]
    gen_thms = [t for t in theorems if t["module"] == "GeneratedLexicon"]
    wit_thms = [t for t in theorems if t["module"] == "CaseWitnesses"]
    core_structs = [s for s in structures if s["module"] == "CoreSignatures"]
    gen_structs = [s for s in structures if s["module"] == "GeneratedLexicon"]

    theorems_by_layer: dict[str, int] = {}
    core_theorems_by_layer: dict[str, int] = {}
    witness_theorems_by_layer: dict[str, int] = {}
    for t in theorems:
        ly = t["layer"]
        theorems_by_layer[ly] = theorems_by_layer.get(ly, 0) + 1
        if t["module"] == "CoreSignatures":
            core_theorems_by_layer[ly] = core_theorems_by_layer.get(ly, 0) + 1
        elif t["module"] == "CaseWitnesses":
            witness_theorems_by_layer[ly] = witness_theorems_by_layer.get(ly, 0) + 1

    grammar_out = {
        "schema": str(grammar.get("schema") or ""),
        "layers_order": dict(grammar.get("layers_order") or {}),
        "disjoint_sibling_layers": [list(pair) for pair in (grammar.get("disjoint_sibling_layers") or [])],
        "g1_logic_tokens": list(grammar.get("g1_logic_tokens") or []),
        "g4_prepositions": {
            k: {
                "label": str(v.get("label") or ""),
                "markers": list(v.get("markers") or []),
            }
            for k, v in (grammar.get("g4_prepositions") or {}).items()
            if isinstance(v, dict)
        },
        "banned_connectives": list(grammar.get("banned_connectives") or []),
        "banned_degree_modifiers": list(grammar.get("banned_degree_modifiers") or []),
        "banned_vague_under_phrases": list(grammar.get("banned_vague_under_phrases") or []),
        "illegal_hypothesis_derivation_verbs": list(grammar.get("illegal_hypothesis_derivation_verbs") or []),
    }

    summary = {
        "concept_count": int(lex_state["concept_count"]),
        "active_count": int(lex_state["active_count"]),
        "rejected_count": int(lex_state["rejected_count"]),
        "concepts_by_layer": {k: by_layer_concepts.get(k, 0) for k in _LAYER_SEQUENCE if by_layer_concepts.get(k, 0)},
        "concepts_by_cat": dict(sorted(by_cat_concepts.items())),
        "polysemy_terms": list(lex_state["polysemy_terms"]),
        "segmented_def_count": segmented_def_count,
        "gclass_count": len(lexicon_engine.VALID_GCLASSES),
        "total_theorem_count": len(theorems),
        "core_theorem_count": len(core_thms),
        "generated_theorem_count": len(gen_thms),
        "witness_theorem_count": len(wit_thms),
        "theorems_by_layer": theorems_by_layer,
        "core_theorems_by_layer": core_theorems_by_layer,
        "witness_theorems_by_layer": witness_theorems_by_layer,
        "total_structure_count": len(structures),
        "core_structure_count": len(core_structs),
        "generated_structure_count": len(gen_structs),
        "case_count": int(case_state["case_count"]),
        "baseline_case_count": baseline_count,
        "local_case_count": int(case_state["local_case_count"]),
        "cases_by_layer": dict(case_state["by_layer"]),
        "cases_by_kind": dict(case_state["by_kind"]),
        "cases_by_pack": dict(case_state.get("by_pack") or {}),
        "cases_by_axis": dict(case_state.get("by_axis") or {}),
        "int_dependent_count": int_dependent_count,
        "allowed_lean_axioms": list(_ALLOWED_LEAN_AXIOMS),
        "include_local": bool(include_local),
    }

    return {
        "schema": "cae_axiom_panorama_v2",
        "sources": [
            "lexicon/grammar_core.json",
            "lexicon/concepts.jsonl",
            "lean/CoreSignatures.lean",
            "lean/GeneratedLexicon.lean",
            "lean/CaseWitnesses.lean",
            "cases/cases.jsonl",
        ],
        "summary": summary,
        "grammar": grammar_out,
        "concepts": concepts_out,
        "structures": structures,
        "theorems": theorems,
        "cases": cases_out,
    }


def render_panorama_html(
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path,
    *,
    include_local: bool = False,
) -> str:
    """将单源数据渲染为零外链、确定性、支持浅色与深色切换的离线交互式 HTML 文档。"""
    payload = build_panorama_payload(
        lexicon_dir,
        cases_path,
        lean_dir,
        include_local=include_local,
    )
    s = payload["summary"]
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")

    c_total = s["concept_count"]
    c_active = s["active_count"]
    c_rej = s["rejected_count"]
    t_total = s["total_theorem_count"]
    t_core = s["core_theorem_count"]
    t_gen = s["generated_theorem_count"]
    t_wit = s["witness_theorem_count"]
    st_total = s["total_structure_count"]
    st_core = s["core_structure_count"]
    st_gen = s["generated_structure_count"]
    cs_total = s["case_count"]
    cs_pos = s["cases_by_kind"].get("positive", 0)
    cs_ce = s["cases_by_kind"].get("counterexample", 0)
    cs_fal = s["cases_by_kind"].get("fallacy", 0)
    cs_par = s["cases_by_kind"].get("paradox", 0)
    cs_err = s["cases_by_kind"].get("carrier_erratum", 0)
    seg_cnt = s["segmented_def_count"]
    gc_cnt = s["gclass_count"]
    int_dep = s["int_dependent_count"]
    local_badge = (
        f'<span class="pill pill-warn">含本地扩展案例 +{s["local_case_count"]}</span>'
        if s["local_case_count"] > 0
        else '<span class="pill pill-ok">公共基线单源同步</span>'
    )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>受控术语公理机器全貌与双层活档案治理视图</title>
<style>
  :root {{
    --bg: #f6f8fb;
    --surface: #ffffff;
    --surface-alt: #f0f4f9;
    --border: #d7e0eb;
    --border-strong: #b9c7da;
    --text: #16202a;
    --muted: #526171;
    --primary: #1d4ed8;
    --primary-soft: #e8f0fe;
    --ok: #15803d;
    --ok-soft: #e7f6ec;
    --warn: #b45309;
    --warn-soft: #fef3e2;
    --danger: #b91c1c;
    --danger-soft: #fdeaea;
    --accent: #6d28d9;
    --accent-soft: #f1ebfe;
    --code-bg: #eef2f7;
    --code-fg: #1e293b;
    --shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
    --radius: 10px;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:not([data-theme="light"]) {{
      --bg: #0e141b;
      --surface: #151d27;
      --surface-alt: #1b2532;
      --border: #2a3748;
      --border-strong: #3b4d63;
      --text: #e7edf4;
      --muted: #9aa9bc;
      --primary: #60a5fa;
      --primary-soft: rgba(96, 165, 250, 0.14);
      --ok: #4ade80;
      --ok-soft: rgba(74, 222, 128, 0.14);
      --warn: #fbbf24;
      --warn-soft: rgba(251, 191, 36, 0.15);
      --danger: #f87171;
      --danger-soft: rgba(248, 113, 113, 0.15);
      --accent: #c084fc;
      --accent-soft: rgba(192, 132, 252, 0.15);
      --code-bg: #1e2938;
      --code-fg: #dbe6f3;
      --shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
    }}
  }}
  :root[data-theme="dark"] {{
    --bg: #0e141b;
    --surface: #151d27;
    --surface-alt: #1b2532;
    --border: #2a3748;
    --border-strong: #3b4d63;
    --text: #e7edf4;
    --muted: #9aa9bc;
    --primary: #60a5fa;
    --primary-soft: rgba(96, 165, 250, 0.14);
    --ok: #4ade80;
    --ok-soft: rgba(74, 222, 128, 0.14);
    --warn: #fbbf24;
    --warn-soft: rgba(251, 191, 36, 0.15);
    --danger: #f87171;
    --danger-soft: rgba(248, 113, 113, 0.15);
    --accent: #c084fc;
    --accent-soft: rgba(192, 132, 252, 0.15);
    --code-bg: #1e2938;
    --code-fg: #dbe6f3;
    --shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: system-ui, -apple-system, "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif;
    line-height: 1.55;
    font-size: 14px;
  }}
  code, pre, .mono {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  }}
  code {{
    background: var(--code-bg);
    color: var(--code-fg);
    padding: 1px 5px;
    border-radius: 5px;
    font-size: 12.5px;
    word-break: break-word;
  }}
  pre {{
    margin: 0;
    background: var(--code-bg);
    color: var(--code-fg);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 14px;
    overflow-x: auto;
    font-size: 12.5px;
    line-height: 1.5;
  }}
  .wrap {{
    max-width: 1320px;
    margin: 0 auto;
    padding: 18px 20px 36px;
  }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px 18px;
    box-shadow: var(--shadow);
  }}
  .subcard {{
    background: var(--surface-alt);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 14px;
  }}
  .stack > * + * {{ margin-top: 16px; }}
  .stack-sm > * + * {{ margin-top: 10px; }}
  .head-top {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
  }}
  .pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 8px;
  }}
  .pill {{
    display: inline-flex;
    align-items: center;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    border: 1px solid var(--border);
    background: var(--surface-alt);
    color: var(--text);
  }}
  .pill-primary {{ background: var(--primary-soft); color: var(--primary); border-color: transparent; }}
  .pill-ok {{ background: var(--ok-soft); color: var(--ok); border-color: transparent; }}
  .pill-warn {{ background: var(--warn-soft); color: var(--warn); border-color: transparent; }}
  .pill-danger {{ background: var(--danger-soft); color: var(--danger); border-color: transparent; }}
  .pill-accent {{ background: var(--accent-soft); color: var(--accent); border-color: transparent; }}
  h1 {{ margin: 0 0 6px; font-size: 22px; letter-spacing: -0.01em; }}
  h2 {{ margin: 0; font-size: 16px; }}
  h3 {{ margin: 0; font-size: 14px; }}
  p {{ margin: 0; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  .theme-btn {{
    cursor: pointer;
    border: 1px solid var(--border-strong);
    background: var(--surface-alt);
    color: var(--text);
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 12.5px;
    font-weight: 600;
    white-space: nowrap;
  }}
  .theme-btn:hover {{ border-color: var(--primary); color: var(--primary); }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 10px;
    margin-top: 14px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
  }}
  .kpi {{
    background: var(--surface-alt);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
  }}
  .kpi-label {{ font-size: 12px; color: var(--muted); }}
  .kpi-val {{ font-size: 20px; font-weight: 700; font-variant-numeric: tabular-nums; margin: 2px 0; }}
  .kpi-sub {{ font-size: 12px; color: var(--muted); }}
  .tabs {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--border);
  }}
  .tab-btn {{
    cursor: pointer;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--text);
    border-radius: 8px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 600;
    transition: border-color 0.15s ease, background 0.15s ease, color 0.15s ease;
  }}
  .tab-btn:hover {{ border-color: var(--primary); }}
  .tab-btn.active {{
    background: var(--primary);
    border-color: var(--primary);
    color: #ffffff;
  }}
  .panel {{ display: none; }}
  .panel.active {{ display: block; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }}
  .grid-3 {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }}
  .split-2 {{ display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 14px; align-items: start; }}
  .row-between {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }}
  .filters {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    margin-bottom: 12px;
  }}
  .filters input, .filters select {{
    background: var(--surface-alt);
    color: var(--text);
    border: 1px solid var(--border-strong);
    border-radius: 7px;
    padding: 7px 10px;
    font-size: 13px;
  }}
  .filters input {{ flex: 1 1 220px; min-width: 180px; }}
  .list-scroll {{
    max-height: 640px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding-right: 4px;
  }}
  .item-btn {{
    width: 100%;
    text-align: left;
    cursor: pointer;
    background: var(--surface-alt);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
    color: var(--text);
    transition: border-color 0.12s ease, background 0.12s ease;
  }}
  .item-btn:hover {{ border-color: var(--primary); }}
  .item-btn.selected {{
    border-color: var(--primary);
    background: var(--primary-soft);
  }}
  .link-chip {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
    cursor: pointer;
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--primary);
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    font-weight: 600;
  }}
  .link-chip:hover {{ border-color: var(--primary); background: var(--primary-soft); }}
  .chip-list {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }}
  .kv-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }}
  .kv-table th, .kv-table td {{
    text-align: left;
    padding: 7px 10px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }}
  .kv-table th {{ color: var(--muted); font-weight: 600; white-space: nowrap; }}
  .detail-sticky {{ position: sticky; top: 14px; }}
  .highlight-card {{
    outline: 2px solid var(--primary);
    outline-offset: 2px;
  }}
  .empty {{ padding: 18px; text-align: center; color: var(--muted); }}
  @media (max-width: 1080px) {{
    .kpi-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .grid-4 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .grid-3 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .split-2 {{ grid-template-columns: 1fr; }}
    .detail-sticky {{ position: static; }}
  }}
  @media (max-width: 680px) {{
    .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .grid-4, .grid-3, .grid-2 {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="wrap stack">
  <header class="card">
    <div class="head-top">
      <div>
        <div class="pills">
          <span class="pill pill-primary">cae-axioms · 单源离线全貌</span>
          {local_badge}
          <span class="pill pill-ok">Lean 4.36.0 纯 Init 内核重放</span>
          <span class="pill">L1.Int 被依赖数 = {int_dep}</span>
        </div>
        <h1>受控术语公理机器与双层活档案治理全貌</h1>
        <p class="muted">
          本页面由 <code>cae_axioms.py export-panorama</code> 依据词表、Lean 4.36.0 公开声明与分层案例库单源确定性导出，零外部网络资源引用。
          定位为前提显式化、上下位防污染与反例边界核验库，用于拦截概念偷换、条件遗漏与跨层倒灌。
        </p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <a class="theme-btn" href="runtime-architecture-panorama.html" style="text-decoration:none;">← 运行域与全仓架构全貌</a>
        <button type="button" class="theme-btn" id="themeToggle">切换浅色或深色主题</button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi">
        <div class="kpi-label">受控概念词表</div>
        <div class="kpi-val">{c_total}</div>
        <div class="kpi-sub">{c_active} 现役 · {c_rej} 禁用项</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Lean 4.36.0 公开定理</div>
        <div class="kpi-val">{t_total}</div>
        <div class="kpi-sub">核心 {t_core} · 导出 {t_gen} · 见证 {t_wit}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">多态结构体与非空见证</div>
        <div class="kpi-val">{st_total}</div>
        <div class="kpi-sub">核心 {st_core} · 假设 {st_gen}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">五类机制案例库</div>
        <div class="kpi-val">{cs_total}</div>
        <div class="kpi-sub">正 {cs_pos} · 反 {cs_ce} · 谬 {cs_fal} · 佯 {cs_par} · 勘 {cs_err}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">五级词类与封闭切分</div>
        <div class="kpi-val">{gc_cnt} 级</div>
        <div class="kpi-sub">{seg_cnt} 条派生定义全封闭</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">载体污染与自定义公理</div>
        <div class="kpi-val" style="color: var(--ok);">{int_dep} / 0</div>
        <div class="kpi-sub">零隐式参数 · 仅标准经典公理</div>
      </div>
    </div>
  </header>

  <nav class="tabs" role="tablist" id="tabBar">
    <button type="button" class="tab-btn active" data-tab="arch">一、五层架构与确定性边界</button>
    <button type="button" class="tab-btn" data-tab="concepts">二、受控词表与依赖闭包（{c_total}）</button>
    <button type="button" class="tab-btn" data-tab="lean">三、Lean 4.36.0 定理与结构（{t_total}）</button>
    <button type="button" class="tab-btn" data-tab="cases">四、五类机制案例库（{cs_total}）</button>
    <button type="button" class="tab-btn" data-tab="archive">五、双层活档案点名重整</button>
  </nav>

  <section id="panel-arch" class="panel active stack"></section>
  <section id="panel-concepts" class="panel stack"></section>
  <section id="panel-lean" class="panel stack"></section>
  <section id="panel-cases" class="panel stack"></section>
  <section id="panel-archive" class="panel stack"></section>
</div>

<script id="axiom-panorama-data" type="application/json">{payload_json}</script>
<script>
(() => {{
  const DATA = JSON.parse(document.getElementById("axiom-panorama-data").textContent);
  const conceptByCid = new Map(DATA.concepts.map((c) => [c.cid, c]));
  const theoremByName = new Map(DATA.theorems.map((t) => [t.qualified_name, t]));
  const caseById = new Map(DATA.cases.map((c) => [c.case_id, c]));

  const esc = (v) => String(v == null ? "" : v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

  const layerPillClass = (layer) => {{
    if (layer === "L0" || layer === "L1") return "pill-primary";
    if (layer === "L2H") return "pill-warn";
    if (layer === "L2E") return "pill-accent";
    if (layer === "X") return "pill-danger";
    return "";
  }};

  const kindLabel = (kind) => ({{
    positive: "正例",
    counterexample: "反例",
    fallacy: "谬误",
    paradox: "表观佯谬",
    carrier_erratum: "载体勘误",
  }}[kind] || kind);

  const kindPillClass = (kind) => ({{
    positive: "pill-ok",
    counterexample: "pill-warn",
    fallacy: "pill-danger",
    paradox: "pill-accent",
    carrier_erratum: "pill-primary",
  }}[kind] || "");

  const scopeLabel = (scope) => ({{
    target_claim: "目标命题反例",
    intermediate_lemma: "中间引理反例",
    open_premise_guard: "开放前提边界见证",
  }}[scope] || scope);

  const locusLabel = (locus) => ({{
    premise_gap: "前提缺失",
    inference_leap: "推演跳步",
    domain_overreach: "论域越界外推",
    target_misattribution: "目标误归因",
    claim_drift: "受审命题漂移",
    confounded_factors: "多因子混杂",
  }}[locus] || locus);

  const erratumLabel = (ekind) => ({{
    symbol_typo: "符号误植",
    caption_mismatch: "题注误贴",
    unit_or_denominator_slip: "量纲或分母混写",
    transcription_slip: "引语抄录偏差",
  }}[ekind] || ekind);

  const packLabel = (pack) => ({{
    quantifiers_and_roles: "L0 · 量词与条件角色",
    quotient_and_errata: "L0 · 商映射与载体勘误",
    convexity_and_positivity: "L1 · 凸域与采样正性",
    subspace_and_splitting: "L1 · 投影守恒与算子分裂",
    manifold_and_convergence: "L1 · 流形收敛与浮点算术",
    balance_and_jump: "L2H · 控制体平衡与界面跳跃",
    closure_and_scale: "L2H · 本构闭合与多尺度极限",
    vv_and_lifecycle_cost: "L2E · 观测消融与摊销成本",
  }}[pack] || pack);

  const axisLabel = (axis) => ({{
    target_predicate: "目标谓词界定差异",
    connected_convex_domain: "连通凸域前提差异",
    sampling_vs_continuum: "有限采样与连续域差异",
    test_space_constant_mode: "检验空间常数模态差异",
    equation_vs_trajectory: "瞬时方程与演化轨迹差异",
    quantifier_order: "量词次序差异",
    carrier_exact_vs_float: "精确代数与有限精度载体差异",
    limit_exchange: "双极限次序不可交换",
    baseline_reference: "比较基准参照系差异",
  }}[axis] || axis);

  const roleLabel = (role) => ({{
    theorem: "核心或导出定理",
    counterexample: "反例与区分见证",
    nonempty: "Nonempty 可满足性见证",
  }}[role] || role);

  const catLabel = (cat) => ({{
    P: "P · 原始概念",
    D: "D · 等价定义",
    T: "T · 已证定理",
    H: "H · 可选假设",
    X: "X · 禁用含混词",
  }}[cat] || cat);

  // 主题切换
  const rootEl = document.documentElement;
  document.getElementById("themeToggle").addEventListener("click", () => {{
    const current = rootEl.getAttribute("data-theme");
    if (current === "dark") {{
      rootEl.setAttribute("data-theme", "light");
    }} else if (current === "light") {{
      rootEl.setAttribute("data-theme", "dark");
    }} else {{
      const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      rootEl.setAttribute("data-theme", prefersDark ? "light" : "dark");
    }}
  }});

  // 标签页切换
  const tabBtns = Array.from(document.querySelectorAll(".tab-btn"));
  const panels = Array.from(document.querySelectorAll(".panel"));
  function activateTab(tabId) {{
    tabBtns.forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
    panels.forEach((p) => p.classList.toggle("active", p.id === "panel-" + tabId));
  }}
  tabBtns.forEach((btn) => btn.addEventListener("click", () => activateTab(btn.dataset.tab)));

  // 跨页联动状态
  const state = {{
    selectedCid: DATA.concepts.length ? DATA.concepts[0].cid : "",
    conceptLayer: "ALL",
    conceptCat: "ALL",
    conceptQuery: "",
    leanModule: "ALL",
    leanLayer: "ALL",
    leanRole: "ALL",
    leanQuery: "",
    highlightTheorem: "",
    caseLayer: "ALL",
    caseKind: "ALL",
    casePack: "ALL",
    caseQuery: "",
    highlightCase: "",
  }};

  function jumpToConcept(cid) {{
    if (!conceptByCid.has(cid)) return;
    state.selectedCid = cid;
    state.conceptLayer = "ALL";
    state.conceptCat = "ALL";
    state.conceptQuery = "";
    renderConcepts();
    activateTab("concepts");
  }}

  function jumpToTheorem(qname) {{
    if (!theoremByName.has(qname)) return;
    state.leanModule = "ALL";
    state.leanLayer = "ALL";
    state.leanRole = "ALL";
    state.leanQuery = qname;
    state.highlightTheorem = qname;
    renderLean();
    activateTab("lean");
  }}

  function jumpToCase(caseId) {{
    if (!caseById.has(caseId)) return;
    state.caseLayer = "ALL";
    state.caseKind = "ALL";
    state.casePack = "ALL";
    state.caseQuery = caseId;
    state.highlightCase = caseId;
    renderCases();
    activateTab("cases");
  }}

  // 标签页一：五层架构、五级受控词类、内核检查与确定性边界
  function renderArch() {{
    const s = DATA.summary;
    const g = DATA.grammar;
    const lc = s.concepts_by_layer;
    const lt = s.core_theorems_by_layer;
    const lcase = s.cases_by_layer;

    const layerCards = [
      {{
        key: "L0",
        title: "形式逻辑与集合映射层",
        meta: `${{lc.L0 || 0}} 概念 · ${{lt.L0 || 0}} 核心定理 · ${{lcase.L0 || 0}} 案例`,
        desc: "全显式多态类型承载，零具体算术载体引用。覆盖集合、包含与不相交、单射与商映射拉回分解、蕴涵、语义三分、量词论域反变、合取逆否、七分条件角色与载体勘误独立性。",
      }},
      {{
        key: "L1",
        title: "通用计算数学层",
        meta: `${{lc.L1 || 0}} 概念 · ${{lt.L1 || 0}} 核心定理 · ${{lcase.L1 || 0}} 案例`,
        desc: "以有序值域、可消去加法群、交换整环与抽象点集区域为载体，涵盖反对称对消、幂等投影、常数检验模态、连通凸域 Jensen、采样振荡、分片跳跃、子水平强制、网格族一致稳定、步后分裂、子空间下界、弯曲流形回缩与近似非结合加法。L1.Int 仅用于计数与有限见证，被依赖数为 0。",
      }},
      {{
        key: "L2H",
        title: "连续介质可选建模假设（与 L2E 并行）",
        meta: `${{lc.L2H || 0}} 概念 · ${{lt.L2H || 0}} 核心定理 · ${{lcase.L2H || 0}} 案例`,
        desc: "与 L2E 互不引用。不交剖分广延量可加与控制体界面通量平衡（零伽利略依赖）、正质量伽利略平行轴变换、带显式界面源项端口的运动奇异面跳跃、无散简化、解耦状态方程与半正定输运、凸数学熵耗散与正测度代表体元尺度分离均登记为 H 类假设并列明待定项。",
      }},
      {{
        key: "L2E",
        title: "观测辨识、确认与对称评估（与 L2H 并行）",
        meta: `${{lc.L2E || 0}} 概念 · ${{lt.L2E || 0}} 核心定理 · ${{lcase.L2E || 0}} 案例`,
        desc: "基于 L0 商映射母定理推演同源有损表征多检验器不可分性，并建立多辅助通道单因子受控消融归因、标定与确认数据分离、同度量标准强基线覆盖准则以及多查询全周期摊销计算成本比较定理。",
      }},
    ];

    const prepsHtml = Object.entries(g.g4_prepositions || {{}}).map(([k, v]) =>
      `<tr><td><code>${{esc(k)}}</code></td><td>${{esc(v.label)}}</td><td>${{(v.markers || []).map((m) => `<code>${{esc(m)}}</code>`).join(" ")}}</td></tr>`
    ).join("");

    const panel = document.getElementById("panel-arch");
    panel.innerHTML = `
      <div class="card stack-sm">
        <div class="row-between">
          <h2>五层单向偏序与防污染隔离边界</h2>
          <span class="mono muted">L0 → L1 → (L2H ∥ L2E) → L3 ｜ 隔离层 X</span>
        </div>
        <div class="grid-4">
          ${{layerCards.map((c) => `
            <div class="subcard stack-sm">
              <div class="row-between">
                <span class="pill ${{layerPillClass(c.key)}}">${{esc(c.key)}}</span>
                <span class="muted">${{esc(c.meta)}}</span>
              </div>
              <h3>${{esc(c.title)}}</h3>
              <p class="muted">${{esc(c.desc)}}</p>
            </div>
          `).join("")}}
        </div>
        <div class="grid-2">
          <div class="subcard stack-sm">
            <div class="row-between">
              <span class="pill">L3 · 下游课题专属层</span>
              <span class="muted">单向只进不出 · 存放于课题仓库</span>
            </div>
            <p class="muted">承载具体课题的方程组、边界条件、现役数据批次与下位离散表示边界（<code>.cae/project_anchors.md</code>），严禁反向写入公共 <code>L0–L2E</code> 词表或基线案例库。</p>
          </div>
          <div class="subcard stack-sm">
            <div class="row-between">
              <span class="pill pill-danger">X · 禁用含混词隔离层（${{lc.X || 0}} 项）</span>
              <span class="muted">禁止任何有效概念依赖</span>
            </div>
            <p class="muted">显式登记逻辑断裂、缺乏无条件闭合适定性或无定量跨尺度推演的含混词（如热力学熵、无黏熵条件、定性跨尺度极限自动导出），在文稿核查与词表切分阶段自动拦阻。</p>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card stack-sm">
          <h2>运行期 100% 确定性与外围三处语义边界</h2>
          <p class="muted">公理机器的核心核验引擎由纯确定性脚本与 Lean 4.36.0 编译器执行，运行期间不调用大模型，不受概率采样或生成幻觉影响；但以下外围三处仍须研究者把关：</p>
          <table class="kv-table">
            <tbody>
              <tr>
                <th>内部核验期</th>
                <td><code>verify</code>、<code>verify-cases</code>、<code>export-lean --check</code>、<code>export-cases --check</code>、<code>verify-column</code>、<code>export-panorama --check</code>、<code>audit-anchors</code>、<code>audit-lean --run-lean</code> 均为确定性程序计算与内核重放，零模型参与。</td>
              </tr>
              <tr>
                <th>边界一：启动与转述</th>
                <td>命令是否实际触发以及对标准输出结果的转述仍依赖客户端或对话层；须直接查验命令行退出码与原始 JSON 输出。</td>
              </tr>
              <tr>
                <th>边界二：自然语言起草</th>
                <td>科研草案、<code>.lexlock.json</code> 声明表与 <code>project_anchors.draft.md</code> 的内容起草与归类属于语义决策，工具负责校验格式、指针、禁忌词与前提闭包，不能替研究者判断物理建模取舍。</td>
              </tr>
              <tr>
                <th>边界三：上游定理语义</th>
                <td>Lean 内核重放确保逻辑推导无漏洞且仅依赖允许标准公理，但手写 <code>CoreSignatures.lean</code> 定理陈述是否准确对应科学问题，仍需人工审定。</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="card stack-sm">
          <h2>Lean 4.36.0 内核重放核查项（KernelAudit.lean）</h2>
          <p class="muted">编译 <code>CoreSignatures.lean</code>、单源导出的 <code>GeneratedLexicon.lean</code> 与构造性见证库 <code>CaseWitnesses.lean</code>（并支持 <code>--target</code> 审计外部课题文件），以 <code>trustLevel = 0</code>、<code>loadExts = false</code> 执行 <code>Kernel.Environment.replay</code>，并逐项核查：</p>
          <table class="kv-table">
            <tbody>
              <tr><th>固定版本与白名单</th><td>精确匹配 Lean <code>4.36.0</code>；内置三模块按单向导入链受控，外部目标模块仅允许导入内置核心与 <code>Init</code>。</td></tr>
              <tr><th>允许标准公理集</th><td>${{(s.allowed_lean_axioms || []).map((a) => `<code>${{esc(a)}}</code>`).join(" ")}}（严禁任何自定义 <code>axiom</code>）。</td></tr>
              <tr><th>十一项零容忍声明</th><td><code>axiom</code>、<code>opaque</code>、<code>unsafe</code>、<code>implemented_by</code>、<code>extern</code>、<code>csimp</code>、<code>init</code>、隐式或类型类绑定参数、空洞定理、结构体孤立死字段与冗余未使用前提数组全部为空。</td></tr>
              <tr><th>可满足性与依赖同步</th><td>全部 <strong>${{s.total_structure_count}}</strong> 个公开结构体附带公开零前提 <code>Nonempty</code> 定理，且词表 <code>lean_sig</code> 与内核 <code>decl_used_constants</code> 双向一致。</td></tr>
              <tr><th>机械同步锁</th><td><code>install.py --verify-charter</code> 同步核查 <code>export-lean --check</code>、<code>export-cases --check</code>、<code>verify-column</code> 与 <code>export-panorama --check</code>。</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="card stack-sm">
        <div class="row-between">
          <h2>五级受控词类与语法约束（grammar_core.json）</h2>
          <span class="mono muted">schema: ${{esc(g.schema)}}</span>
        </div>
        <div class="grid-2">
          <div class="subcard stack-sm">
            <h3>G4 必有介词结构</h3>
            <table class="kv-table">
              <thead><tr><th>标记</th><th>结构模式</th><th>界定词</th></tr></thead>
              <tbody>${{prepsHtml}}</tbody>
            </table>
          </div>
          <div class="subcard stack-sm">
            <h3>受控逻辑词与禁用跳跃词</h3>
            <p class="muted"><strong>G1 受控逻辑词（${{(g.g1_logic_tokens || []).length}} 项）：</strong>${{(g.g1_logic_tokens || []).map((w) => `<code>${{esc(w)}}</code>`).join(" ")}}</p>
            <p class="muted"><strong>禁用跳跃连接词：</strong>${{(g.banned_connectives || []).map((w) => `<code>${{esc(w)}}</code>`).join(" ")}}</p>
            <p class="muted"><strong>禁用模糊程度副词：</strong>${{(g.banned_degree_modifiers || []).map((w) => `<code>${{esc(w)}}</code>`).join(" ")}}</p>
            <p class="muted"><strong>禁用笼统语境短语：</strong>${{(g.banned_vague_under_phrases || []).map((w) => `<code>${{esc(w)}}</code>`).join(" ")}}</p>
            <p class="muted"><strong>禁止对可选假设使用的强推演动词：</strong>${{(g.illegal_hypothesis_derivation_verbs || []).map((w) => `<code>${{esc(w)}}</code>`).join(" ")}}</p>
          </div>
        </div>
      </div>
    `;
  }}

  // 标签页二：受控词表与依赖闭包
  function renderConcepts() {{
    const panel = document.getElementById("panel-concepts");
    const q = state.conceptQuery.trim().toLowerCase();
    const filtered = DATA.concepts.filter((c) => {{
      if (state.conceptLayer !== "ALL" && c.layer !== state.conceptLayer) return false;
      if (state.conceptCat !== "ALL" && c.cat !== state.conceptCat) return false;
      if (q) {{
        const hay = [
          c.cid, c.name_zh, c.layer, c.cat, c.gclass, c.seed_key, c.lean_binding,
          c.def_zh, c.disambig_zh, c.reject_reason, ...(c.aliases_zh || []),
        ].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }}
      return true;
    }});

    if (!filtered.some((c) => c.cid === state.selectedCid) && filtered.length) {{
      state.selectedCid = filtered[0].cid;
    }}
    const sel = conceptByCid.get(state.selectedCid) || null;

    const listHtml = filtered.length ? filtered.map((c) => `
      <button type="button" class="item-btn ${{c.cid === state.selectedCid ? "selected" : ""}}" data-cid="${{esc(c.cid)}}">
        <div class="row-between">
          <strong>${{esc(c.name_zh)}}</strong>
          <div style="display:flex;gap:5px;flex-wrap:wrap;">
            <span class="pill ${{layerPillClass(c.layer)}}">${{esc(c.layer)}}</span>
            <span class="pill">${{esc(c.cat)}}</span>
            <span class="pill">${{esc(c.gclass)}}</span>
          </div>
        </div>
        <div class="muted mono" style="margin-top:4px;">${{esc(c.cid)}} · rank ${{c.rank}}${{c.lean_binding ? " · " + esc(c.lean_binding) : ""}}</div>
        ${{c.def_zh ? `<div class="muted" style="margin-top:4px;">${{esc(c.def_zh)}}</div>` : (c.reject_reason ? `<div class="muted" style="margin-top:4px;">禁用原因：${{esc(c.reject_reason)}}</div>` : "")}}
      </button>
    `).join("") : `<div class="empty">当前筛选条件下无匹配概念。</div>`;

    let detailHtml = `<div class="empty">请从左侧选择概念以查看结构摘要、依赖闭包与关联案例。</div>`;
    if (sel) {{
      const paramsHtml = (sel.params || []).length
        ? sel.params.map((p) => `<code>${{esc(p.name)}} : ${{esc(p.type_name_zh || p.type_cid)}}${{p.prep ? " [" + esc(p.prep) + "]" : ""}}</code>`).join(" ")
        : `<span class="muted">无显式形参</span>`;
      const makeCidChips = (cids, emptyText) => cids.length
        ? `<div class="chip-list">${{cids.map((id) => {{
            const node = conceptByCid.get(id);
            const label = node ? `${{node.name_zh}} (${{node.layer}}/${{node.cat}})` : id;
            return `<button type="button" class="link-chip" data-jump-cid="${{esc(id)}}">${{esc(label)}}</button>`;
          }}).join("")}}</div>`
        : `<p class="muted">${{esc(emptyText)}}</p>`;
      const caseChips = (sel.linked_case_ids || []).length
        ? `<div class="chip-list">${{sel.linked_case_ids.map((id) => `<button type="button" class="link-chip" data-jump-case="${{esc(id)}}">${{esc(id)}}</button>`).join("")}}</div>`
        : `<p class="muted">暂无直接绑定案例</p>`;
      const unspecList = (sel.inherited_unspecified || []).length
        ? `<ul style="margin:6px 0 0 18px;padding:0;">${{sel.inherited_unspecified.map((u) => `<li>${{esc(u)}}</li>`).join("")}}</ul>`
        : `<p class="muted">无未闭合待定项（纯逻辑、纯数学定义或原始承载）</p>`;

      detailHtml = `
        <div class="stack-sm">
          <div class="row-between">
            <h2>${{esc(sel.name_zh)}}</h2>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <span class="pill ${{layerPillClass(sel.layer)}}">${{esc(sel.layer)}}</span>
              <span class="pill">${{esc(catLabel(sel.cat))}}</span>
              <span class="pill">${{esc(sel.gclass)}}</span>
            </div>
          </div>
          <table class="kv-table">
            <tbody>
              <tr><th>结构摘要 CID</th><td><code>${{esc(sel.cid)}}</code>（序号 rank ${{sel.rank}}）</td></tr>
              <tr><th>种子键与绑定</th><td>${{sel.seed_key ? `<code>${{esc(sel.seed_key)}}</code> · ` : ""}}${{sel.lean_binding ? `<code>${{esc(sel.lean_binding)}}</code>` : `<span class="muted">无 Lean 导出绑定（禁用层）</span>`}}</td></tr>
              <tr><th>同义别名</th><td>${{(sel.aliases_zh || []).length ? sel.aliases_zh.map((a) => `<code>${{esc(a)}}</code>`).join(" ") : `<span class="muted">无</span>`}}</td></tr>
              <tr><th>显式参数签名</th><td>${{paramsHtml}}</td></tr>
              ${{sel.def_zh ? `<tr><th>受控定义句</th><td>${{esc(sel.def_zh)}}</td></tr>` : ""}}
              ${{sel.disambig_zh ? `<tr><th>消歧说明</th><td>${{esc(sel.disambig_zh)}}</td></tr>` : ""}}
              ${{sel.reject_reason ? `<tr><th>禁用依据</th><td style="color:var(--danger);">${{esc(sel.reject_reason)}}</td></tr>` : ""}}
            </tbody>
          </table>
          <div class="subcard">
            <h3>上游传递依赖概念（${{sel.upstream_cids.length}}）</h3>
            ${{makeCidChips(sel.upstream_cids, "无上游概念依赖（起始原始概念或禁用项）")}}
          </div>
          <div class="subcard">
            <h3>下游依赖本概念的条目（${{sel.dependent_cids.length}}）</h3>
            ${{makeCidChips(sel.dependent_cids, "当前无下游概念依赖本条目")}}
          </div>
          <div class="subcard">
            <h3>传递继承的可选建模假设（${{sel.inherited_hypotheses.length}}）</h3>
            ${{makeCidChips(sel.inherited_hypotheses, "无传递继承的 H 类物理或经验假设")}}
          </div>
          <div class="subcard">
            <h3>累计未闭合待定项（${{sel.inherited_unspecified.length}}）</h3>
            ${{unspecList}}
          </div>
          <div class="subcard">
            <h3>关联正反案例（${{sel.linked_case_ids.length}}）</h3>
            ${{caseChips}}
          </div>
        </div>
      `;
    }}

    panel.innerHTML = `
      <div class="card">
        <div class="filters">
          <input type="search" id="conceptSearch" placeholder="检索概念中文名、cid、别名、lean_binding 或定义句..." value="${{esc(state.conceptQuery)}}">
          <select id="conceptLayer">
            <option value="ALL">全部层级</option>
            ${{["L0", "L1", "L2H", "L2E", "X"].map((ly) => `<option value="${{ly}}" ${{state.conceptLayer === ly ? "selected" : ""}}>${{ly}}</option>`).join("")}}
          </select>
          <select id="conceptCat">
            <option value="ALL">全部类别</option>
            ${{["P", "D", "T", "H", "X"].map((ct) => `<option value="${{ct}}" ${{state.conceptCat === ct ? "selected" : ""}}>${{catLabel(ct)}}</option>`).join("")}}
          </select>
          <span class="muted">匹配 <strong>${{filtered.length}}</strong> / ${{DATA.concepts.length}}</span>
        </div>
        <div class="split-2">
          <div class="list-scroll">${{listHtml}}</div>
          <div class="card detail-sticky">${{detailHtml}}</div>
        </div>
      </div>
    `;

    const searchEl = document.getElementById("conceptSearch");
    searchEl.addEventListener("input", (e) => {{
      state.conceptQuery = e.target.value;
      const pos = e.target.selectionStart;
      renderConcepts();
      const next = document.getElementById("conceptSearch");
      next.focus();
      if (pos != null) next.setSelectionRange(pos, pos);
    }});
    document.getElementById("conceptLayer").addEventListener("change", (e) => {{ state.conceptLayer = e.target.value; renderConcepts(); }});
    document.getElementById("conceptCat").addEventListener("change", (e) => {{ state.conceptCat = e.target.value; renderConcepts(); }});
    panel.querySelectorAll("[data-cid]").forEach((btn) => btn.addEventListener("click", () => {{ state.selectedCid = btn.dataset.cid; renderConcepts(); }}));
    panel.querySelectorAll("[data-jump-cid]").forEach((btn) => btn.addEventListener("click", () => jumpToConcept(btn.dataset.jumpCid)));
    panel.querySelectorAll("[data-jump-case]").forEach((btn) => btn.addEventListener("click", () => jumpToCase(btn.dataset.jumpCase)));
  }}

  // 标签页三：Lean 4.36.0 公开定理与多态结构体
  function renderLean() {{
    const panel = document.getElementById("panel-lean");
    const q = state.leanQuery.trim().toLowerCase();
    const filteredThms = DATA.theorems.filter((t) => {{
      if (state.leanModule !== "ALL" && t.module !== state.leanModule) return false;
      if (state.leanLayer !== "ALL" && t.layer !== state.leanLayer) return false;
      if (state.leanRole !== "ALL" && t.role !== state.leanRole) return false;
      if (q) {{
        const hay = [t.qualified_name, t.short_name, t.module, t.layer, t.doc, ...(t.linked_case_ids || [])].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }}
      return true;
    }});

    const structHtml = DATA.structures.map((st) => `
      <div class="subcard stack-sm">
        <div class="row-between">
          <code style="font-weight:700;">${{esc(st.short_name)}}</code>
          <div style="display:flex;gap:5px;flex-wrap:wrap;">
            <span class="pill ${{layerPillClass(st.layer)}}">${{esc(st.layer)}}</span>
            <span class="pill">${{esc(st.module)}}:${{st.line}}</span>
          </div>
        </div>
        ${{st.doc ? `<p class="muted">${{esc(st.doc)}}</p>` : ""}}
        <div class="muted">
          非空见证：<button type="button" class="link-chip" data-jump-thm="${{esc(st.witness_theorem)}}">${{esc(st.witness_theorem.split(".").pop())}} (L${{st.witness_line}})</button>
        </div>
      </div>
    `).join("");

    const thmHtml = filteredThms.length ? filteredThms.map((t) => `
      <div class="subcard stack-sm ${{t.qualified_name === state.highlightTheorem ? "highlight-card" : ""}}">
        <div class="row-between">
          <code style="font-weight:700;">${{esc(t.qualified_name)}}</code>
          <div style="display:flex;gap:5px;flex-wrap:wrap;">
            <span class="pill ${{layerPillClass(t.layer)}}">${{esc(t.layer)}}</span>
            <span class="pill">${{esc(t.module)}}:${{t.line}}</span>
            <span class="pill ${{t.role === "counterexample" ? "pill-warn" : (t.role === "nonempty" ? "pill-ok" : "pill-primary")}}">${{esc(roleLabel(t.role))}}</span>
          </div>
        </div>
        ${{t.doc ? `<p class="muted">${{esc(t.doc)}}</p>` : ""}}
        ${{(t.linked_case_ids || []).length ? `
          <div class="chip-list">
            <span class="muted">关联案例：</span>
            ${{t.linked_case_ids.map((cid) => `<button type="button" class="link-chip" data-jump-case="${{esc(cid)}}">${{esc(cid)}}</button>`).join("")}}
          </div>
        ` : ""}}
      </div>
    `).join("") : `<div class="empty">当前筛选条件下无匹配 Lean 公开定理。</div>`;

    panel.innerHTML = `
      <div class="card stack-sm">
        <div class="row-between">
          <h2>多态承载与假设结构体（${{DATA.structures.length}} 项，100% 配对公开 Nonempty 见证）</h2>
          <span class="muted">CoreSignatures ${{DATA.summary.core_structure_count}} · GeneratedLexicon ${{DATA.summary.generated_structure_count}}</span>
        </div>
        <div class="grid-3">${{structHtml}}</div>
      </div>

      <div class="card stack-sm">
        <div class="row-between">
          <h2>公开定理清单（${{DATA.theorems.length}} 条）</h2>
          <span class="muted">匹配 <strong>${{filteredThms.length}}</strong> / ${{DATA.theorems.length}}</span>
        </div>
        <div class="filters">
          <input type="search" id="leanSearch" placeholder="检索定理名、文档说明或关联案例编号..." value="${{esc(state.leanQuery)}}">
          <select id="leanModule">
            <option value="ALL">全部模块</option>
            <option value="CoreSignatures" ${{state.leanModule === "CoreSignatures" ? "selected" : ""}}>CoreSignatures</option>
            <option value="GeneratedLexicon" ${{state.leanModule === "GeneratedLexicon" ? "selected" : ""}}>GeneratedLexicon</option>
            <option value="CaseWitnesses" ${{state.leanModule === "CaseWitnesses" ? "selected" : ""}}>CaseWitnesses</option>
          </select>
          <select id="leanLayer">
            <option value="ALL">全部层级</option>
            ${{["L0", "L1", "L2H", "L2E"].map((ly) => `<option value="${{ly}}" ${{state.leanLayer === ly ? "selected" : ""}}>${{ly}}</option>`).join("")}}
          </select>
          <select id="leanRole">
            <option value="ALL">全部角色</option>
            <option value="theorem" ${{state.leanRole === "theorem" ? "selected" : ""}}>核心或导出定理</option>
            <option value="counterexample" ${{state.leanRole === "counterexample" ? "selected" : ""}}>反例与区分见证</option>
            <option value="nonempty" ${{state.leanRole === "nonempty" ? "selected" : ""}}>Nonempty 可满足性见证</option>
          </select>
        </div>
        <div class="stack-sm">${{thmHtml}}</div>
      </div>
    `;

    const searchEl = document.getElementById("leanSearch");
    searchEl.addEventListener("input", (e) => {{
      state.leanQuery = e.target.value;
      state.highlightTheorem = "";
      const pos = e.target.selectionStart;
      renderLean();
      const next = document.getElementById("leanSearch");
      next.focus();
      if (pos != null) next.setSelectionRange(pos, pos);
    }});
    document.getElementById("leanModule").addEventListener("change", (e) => {{ state.leanModule = e.target.value; state.highlightTheorem = ""; renderLean(); }});
    document.getElementById("leanLayer").addEventListener("change", (e) => {{ state.leanLayer = e.target.value; state.highlightTheorem = ""; renderLean(); }});
    document.getElementById("leanRole").addEventListener("change", (e) => {{ state.leanRole = e.target.value; state.highlightTheorem = ""; renderLean(); }});
    panel.querySelectorAll("[data-jump-thm]").forEach((btn) => btn.addEventListener("click", () => jumpToTheorem(btn.dataset.jumpThm)));
    panel.querySelectorAll("[data-jump-case]").forEach((btn) => btn.addEventListener("click", () => jumpToCase(btn.dataset.jumpCase)));
  }}

  // 标签页四：五类机制案例库
  function renderCases() {{
    const panel = document.getElementById("panel-cases");
    const q = state.caseQuery.trim().toLowerCase();
    const filtered = DATA.cases.filter((c) => {{
      if (state.caseLayer !== "ALL" && c.layer !== state.caseLayer) return false;
      if (state.caseKind !== "ALL" && c.kind !== state.caseKind) return false;
      if (state.casePack !== "ALL" && c.mechanism_pack !== state.casePack) return false;
      if (q) {{
        const pa = c.paradox_anatomy || {{}};
        const hay = [
          c.case_id, c.layer, c.kind, c.mechanism_pack, c.title, c.claim, c.repair, c.provenance,
          c.countermodel_scope || "", c.failure_locus || "", c.erratum_kind || "",
          pa.thesis_a || "", pa.thesis_b || "", pa.resolution_axis || "", pa.resolution || "",
          ...(c.missing_premises || []), ...(c.concept_cids || []), ...(c.lean_theorems || []),
        ].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }}
      return true;
    }});

    const packOptions = Object.keys(DATA.summary.cases_by_pack || {{}});

    const cardsHtml = filtered.length ? filtered.map((c) => {{
      const pa = c.paradox_anatomy || null;
      const paradoxHtml = pa ? `
        <div class="subcard stack-sm" style="background:var(--surface);border-style:dashed;">
          <div class="row-between">
            <strong>表观佯谬双命题解剖</strong>
            <span class="pill pill-accent">消解轴：${{esc(axisLabel(pa.resolution_axis))}}</span>
          </div>
          <p class="muted"><strong>命题甲：</strong>${{esc(pa.thesis_a)}}（有效域：${{esc(pa.thesis_a_valid_under)}}）</p>
          <p class="muted"><strong>命题乙：</strong>${{esc(pa.thesis_b)}}（有效域：${{esc(pa.thesis_b_valid_under)}}）</p>
          <p class="muted"><strong>消解结论：</strong>${{esc(pa.resolution)}}</p>
        </div>
      ` : "";
      return `
      <article class="subcard stack-sm ${{c.case_id === state.highlightCase ? "highlight-card" : ""}}">
        <div class="row-between">
          <div>
            <code style="font-weight:700;">${{esc(c.case_id)}}</code>
            <strong style="margin-left:8px;">${{esc(c.title)}}</strong>
          </div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;">
            <span class="pill ${{layerPillClass(c.layer)}}">${{esc(c.layer)}}</span>
            <span class="pill ${{kindPillClass(c.kind)}}">${{esc(kindLabel(c.kind))}}</span>
            ${{c.mechanism_pack ? `<span class="pill">${{esc(packLabel(c.mechanism_pack))}}</span>` : ""}}
            ${{c.countermodel_scope ? `<span class="pill pill-warn">${{esc(scopeLabel(c.countermodel_scope))}}</span>` : ""}}
            ${{c.failure_locus ? `<span class="pill pill-danger">${{esc(locusLabel(c.failure_locus))}}</span>` : ""}}
            ${{c.erratum_kind ? `<span class="pill pill-primary">${{esc(erratumLabel(c.erratum_kind))}} · 目标真值独立</span>` : ""}}
            ${{c.source === "local" ? `<span class="pill pill-warn">本地扩展</span>` : ""}}
          </div>
        </div>
        <p>${{esc(c.claim)}}</p>
        ${{paradoxHtml}}
        ${{(c.missing_premises || []).length ? `<p class="muted"><strong>缺失前提：</strong>${{esc(c.missing_premises.join("；"))}}</p>` : ""}}
        ${{c.repair ? `<p class="muted"><strong>修正方式：</strong>${{esc(c.repair)}}</p>` : ""}}
        <div class="chip-list">
          ${{(c.concept_cids || []).map((cid) => {{
            const node = conceptByCid.get(cid);
            const txt = node ? `${{node.name_zh}} (${{cid}})` : cid;
            return `<button type="button" class="link-chip" data-jump-cid="${{esc(cid)}}">${{esc(txt)}}</button>`;
          }}).join("")}}
          ${{(c.lean_theorems || []).map((thm) => `<button type="button" class="link-chip" data-jump-thm="${{esc(thm)}}">${{esc(thm.split(".").pop())}}</button>`).join("")}}
          ${{(c.depends_on_cases || []).map((dep) => `<button type="button" class="link-chip" data-jump-case="${{esc(dep)}}">前置：${{esc(dep)}}</button>`).join("")}}
        </div>
        ${{c.provenance ? `<div class="muted">来源：${{esc(c.provenance)}}</div>` : ""}}
      </article>
      `;
    }}).join("") : `<div class="empty">当前筛选条件下无匹配案例。</div>`;

    panel.innerHTML = `
      <div class="card stack-sm">
        <div class="row-between">
          <h2>五类机制案例库（${{DATA.cases.length}} 条）</h2>
          <span class="muted">匹配 <strong>${{filtered.length}}</strong> / ${{DATA.cases.length}}</span>
        </div>
        <div class="filters">
          <input type="search" id="caseSearch" placeholder="检索案例编号、标题、命题陈述、消解轴、缺失前提或绑定定理..." value="${{esc(state.caseQuery)}}">
          <select id="caseLayer">
            <option value="ALL">全部层级</option>
            ${{["L0", "L1", "L2H", "L2E", "L3"].map((ly) => `<option value="${{ly}}" ${{state.caseLayer === ly ? "selected" : ""}}>${{ly}}</option>`).join("")}}
          </select>
          <select id="caseKind">
            <option value="ALL">全部形态（五类）</option>
            <option value="positive" ${{state.caseKind === "positive" ? "selected" : ""}}>正例（positive）</option>
            <option value="counterexample" ${{state.caseKind === "counterexample" ? "selected" : ""}}>反例（counterexample）</option>
            <option value="fallacy" ${{state.caseKind === "fallacy" ? "selected" : ""}}>谬误（fallacy）</option>
            <option value="paradox" ${{state.caseKind === "paradox" ? "selected" : ""}}>表观佯谬（paradox）</option>
            <option value="carrier_erratum" ${{state.caseKind === "carrier_erratum" ? "selected" : ""}}>载体勘误（carrier_erratum）</option>
          </select>
          <select id="casePack">
            <option value="ALL">全部机制分册（${{packOptions.length}}）</option>
            ${{packOptions.map((pk) => `<option value="${{esc(pk)}}" ${{state.casePack === pk ? "selected" : ""}}>${{esc(packLabel(pk))}}</option>`).join("")}}
          </select>
        </div>
        <div class="stack-sm">${{cardsHtml}}</div>
      </div>
    `;

    const searchEl = document.getElementById("caseSearch");
    searchEl.addEventListener("input", (e) => {{
      state.caseQuery = e.target.value;
      state.highlightCase = "";
      const pos = e.target.selectionStart;
      renderCases();
      const next = document.getElementById("caseSearch");
      next.focus();
      if (pos != null) next.setSelectionRange(pos, pos);
    }});
    document.getElementById("caseLayer").addEventListener("change", (e) => {{ state.caseLayer = e.target.value; state.highlightCase = ""; renderCases(); }});
    document.getElementById("caseKind").addEventListener("change", (e) => {{ state.caseKind = e.target.value; state.highlightCase = ""; renderCases(); }});
    document.getElementById("casePack").addEventListener("change", (e) => {{ state.casePack = e.target.value; state.highlightCase = ""; renderCases(); }});
    panel.querySelectorAll("[data-jump-cid]").forEach((btn) => btn.addEventListener("click", () => jumpToConcept(btn.dataset.jumpCid)));
    panel.querySelectorAll("[data-jump-thm]").forEach((btn) => btn.addEventListener("click", () => jumpToTheorem(btn.dataset.jumpThm)));
    panel.querySelectorAll("[data-jump-case]").forEach((btn) => btn.addEventListener("click", () => jumpToCase(btn.dataset.jumpCase)));
  }}

  // 标签页五：双层活档案点名重整流程
  function renderArchive() {{
    const panel = document.getElementById("panel-archive");
    panel.innerHTML = `
      <div class="grid-2">
        <div class="card stack-sm">
          <h2>双层活档案职责与防污染边界</h2>
          <table class="kv-table">
            <tbody>
              <tr>
                <th>上游公共层</th>
                <td>位于 <code>cae-axioms</code> 技能内（<code>lexicon/concepts.jsonl</code>、<code>cases/cases.jsonl</code>、<code>lean/CoreSignatures.lean</code>），仅收录与具体课题无关的通用概念、多态定理与分层正反例，严禁混入课题路径、提交哈希与实验批次号。</td>
              </tr>
              <tr>
                <th>本地候选池</th>
                <td>位于同目录可选文件 <code>cases/cases.local.jsonl</code>，与基线案例库按同一标准联合核验且升级时自动保留；允许暂存 <code>L3</code> 专属经验，但拟晋升 <code>L0–L2E</code> 的条目仍受上游防污染核查约束。</td>
              </tr>
              <tr>
                <th>下游课题正本</th>
                <td>位于各课题仓库 <code>.cae/project_anchors.md</code>，头部仅保留 <code>active_batch_id</code> 与带时区 ISO-8601 时间戳 <code>last_reorganized_at</code>，正文严格采用四节单源结构并由 <code>audit-anchors</code> 核验。</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="card stack-sm">
          <h2>课题正本规范四节结构</h2>
          <table class="kv-table">
            <tbody>
              <tr><th>第一节</th><td><strong>一、上位问题与核心建模假设</strong>：纯问题陈述与显式假设，禁止夹带源码行号、命令行与无定量跨尺度推演词。</td></tr>
              <tr><th>第二节</th><td><strong>二、现役数据批次与单源指针</strong>：全部相对链接相对 <code>.cae/</code> 目录解析且指向真实文件，严禁手写易老化的单测与断言计数。</td></tr>
              <tr><th>第三节</th><td><strong>三、下位实现约定与表示边界</strong>：显式标注局部坐标、离散格式与代码限制，防止下位表示受限被误读为上位理论不可能。</td></tr>
              <tr><th>第四节</th><td><strong>四、已否决支线与待提纯反例</strong>：每条保留一行失效结论与证据指针，防止重蹈已否决支线。</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="card stack-sm">
        <h2>五步按需点名重整流程与防丢失三项约束</h2>
        <div class="grid-3">
          <div class="subcard stack-sm">
            <h3>步骤 1–2：只读增量盘点与分层分流</h3>
            <p class="muted">记录起始时间 <code>scan_until</code>，按 <code>sync → status → since</code> 顺序提取 <code>[last_reorganized_at, scan_until)</code> 内本课题多端用户发言与 <code>.agents/subagent_receipts/</code> 近期回执，将通用候选、课题正本与淘汰备注严格分流。</p>
          </div>
          <div class="subcard stack-sm">
            <h3>步骤 3–4：整篇重写与确定性核验</h3>
            <p class="muted">生成整篇草案 <code>.cae/project_anchors.draft.md</code>（严禁在尾部堆叠补丁标题），按改动范围依次执行 <code>audit-anchors</code>、<code>verify</code>、<code>verify-cases</code>、<code>export-lean --check</code>、<code>export-cases --check</code>、<code>verify-column</code>、<code>export-panorama --check</code> 与 <code>audit-lean --run-lean</code>。</p>
          </div>
          <div class="subcard stack-sm">
            <h3>步骤 5：防丢失三项约束与人工审批</h3>
            <p class="muted">（1）仅当 <code>sync</code> 与 <code>status</code> 均为 <code>ok</code> 且全量清单满足 <code>truncated: false</code> 时方可推进 <code>last_reorganized_at</code>；（2）强上下文指代发言须按 <code>paths</code> 回读完整归档原文；（3）附旧版有效条目去向对照（保留、替代或撤销），经人工确认后原子替换。</p>
          </div>
        </div>
      </div>

      <div class="card stack-sm">
        <h2>公理机器确定性核验与单源导出命令速查</h2>
        <pre><code># 词表、五类机制案例分册、专栏与三模块 Lean 4.36.0 核验
python -B -X utf8 runtime/axioms/cae_axioms.py verify
python -B -X utf8 runtime/axioms/cae_axioms.py verify-cases
python -B -X utf8 runtime/axioms/cae_axioms.py export-lean --check
python -B -X utf8 runtime/axioms/cae_axioms.py export-cases --check
python -B -X utf8 runtime/axioms/cae_axioms.py verify-column
python -B -X utf8 runtime/axioms/cae_axioms.py export-panorama --check
python -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean

# 按形态、机制分册或消解轴抽取案例，以及外部课题 Lean 模块内核审计
python -B -X utf8 runtime/axioms/cae_axioms.py slice --kind paradox --limit 10
python -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean --target ProjectCheck=path/to/ProjectCheck.lean

# 课题文稿与四节活档案核验
python -B -X utf8 runtime/axioms/cae_axioms.py audit-doc --doc draft.md --lexlock draft.lexlock.json --render-table
python -B -X utf8 runtime/axioms/cae_axioms.py audit-anchors --file .cae/project_anchors.md --repo-root .

# 仓库八项单向总控核验
python -B -X utf8 install.py --verify-charter</code></pre>
      </div>
    `;
  }}

  renderArch();
  renderConcepts();
  renderLean();
  renderCases();
  renderArchive();
}})();
</script>
</body>
</html>
"""
    return page.replace("\r\n", "\n")


def _assert_svg_text_fits(text: str, max_width_px: float, font_size: float) -> str:
    """校验单行 SVG 文本估算宽度不超过节点容积并返回无前导空格的 XML 转义串。"""
    clean = re.sub(r"\s+", " ", text).strip()
    est = sum(1.05 * font_size if ord(ch) > 127 else 0.62 * font_size for ch in clean) + 20.0
    if est > max_width_px:
        raise ValueError(f"SVG 文本框宽度不足: {clean!r} ({est:.1f}px > {max_width_px:.1f}px)")
    return html.escape(clean, quote=True)


def render_panorama_svg(
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path,
    *,
    include_local: bool = False,
) -> str:
    """基于与 HTML 相同的单源数据渲染零长文、浅深色自适应的公理机器极简结构 SVG。"""
    payload = build_panorama_payload(
        lexicon_dir,
        cases_path,
        lean_dir,
        include_local=include_local,
    )
    s = payload["summary"]
    lc = s["concepts_by_layer"]
    lt = s["core_theorems_by_layer"]
    lcase = s["cases_by_layer"]
    l2h_h = sum(1 for c in payload["concepts"] if c["layer"] == "L2H" and c["cat"] == "H")

    def _t(text: str, max_w: float, fs: float) -> str:
        return _assert_svg_text_fits(text, max_w, fs)

    title_txt = _t("受控术语公理机器与双层活档案单向结构（Lean 4.36.0）", 700, 18)
    kpi_txt = _t(
        f"{s['concept_count']} 概念 · {s['total_theorem_count']} 定理 · "
        f"{s['total_structure_count']} 结构体 · {s['case_count']} 案例",
        410,
        12.5,
    )

    l0_lines = [
        _t(f"受控概念: {lc.get('L0', 0)} 项", 210, 12),
        _t(f"核心定理: {lt.get('L0', 0)} 条", 210, 12),
        _t(f"机制案例: {lcase.get('L0', 0)} 条", 210, 12),
        _t("商映射 · 条件角色 · 勘误", 210, 12),
        _t(f"受控词类: G1-G{s['gclass_count']} · 零载体", 210, 12),
    ]
    l1_lines = [
        _t(f"受控概念: {lc.get('L1', 0)} 项", 228, 12),
        _t(f"核心定理: {lt.get('L1', 0)} 条", 228, 12),
        _t(f"机制案例: {lcase.get('L1', 0)} 条", 228, 12),
        _t("凸域 · 投影 · 分裂 · 流形", 228, 12),
        _t("一致稳定 · 近似非结合", 228, 12),
        _t(f"L1.Int 被依赖 = {s['int_dependent_count']}", 228, 12),
    ]
    l2h_lines = [
        _t(f"概念 {lc.get('L2H', 0)} · 核心定理 {lt.get('L2H', 0)} · 案例 {lcase.get('L2H', 0)}", 246, 12),
        _t(f"H 类可选假设: {l2h_h} 项（均含待定项）", 246, 12),
        _t("控制体 · 跳跃 · 闭合 · REV", 246, 12),
    ]
    l2e_lines = [
        _t(f"概念 {lc.get('L2E', 0)} · 核心定理 {lt.get('L2E', 0)} · 案例 {lcase.get('L2E', 0)}", 246, 12),
        _t("同源不可分 · 单因子消融", 246, 12),
        _t("强基线覆盖 · N 次摊销成本", 246, 12),
    ]
    l3_lines = [
        _t(".cae/project_anchors", 190, 12),
        _t("四节单源指针结构", 190, 12),
        _t("audit-anchors 核验", 190, 12),
        _t("单向只进不出", 190, 12),
        _t("禁止易老化计数", 190, 12),
    ]
    x_lines = [
        _t(f"禁用含混词: {s['rejected_count']} 项", 174, 12),
        _t("有效概念依赖 = 0", 174, 12),
        _t("文稿与切分期拦阻", 174, 12),
        _t("不参与有效推理", 174, 12),
    ]
    kernel_lines = [
        _t(
            f"三模块定理: 核心 {s['core_theorem_count']} + 导出 {s['generated_theorem_count']} + "
            f"见证 {s['witness_theorem_count']} = {s['total_theorem_count']}",
            564,
            12,
        ),
        _t(
            f"结构体 Nonempty: {s['total_structure_count']}/{s['total_structure_count']} ｜ "
            f"零死字段 · 零冗余前提 · 封闭切分 {s['segmented_def_count']}",
            564,
            12,
        ),
        _t(
            "允许公理: " + ", ".join(s["allowed_lean_axioms"]) + " ｜ 自定义公理 = 0",
            564,
            11.5,
        ),
    ]
    archive_lines = [
        _t("1. sync → status → since 严格只读时间窗盘点（不建写锁）", 564, 12),
        _t("2. 四路单向分层分流 ｜ 3. 整篇草案重写（禁尾追补丁）", 564, 12),
        _t("4. 分级确定性核验 ｜ 5. truncated=false 经审批原子替换", 564, 12),
    ]
    footer_txt = _t(
        "单源机械同步: cae_axioms.py export-panorama [--check] ｜ 离线交互全貌: docs/assets/axiom-machine-panorama.html",
        1152,
        11.5,
    )

    def _render_lines(x: int, y_start: int, step: int, lines_list: list[str], cls: str = "body") -> str:
        return "\n".join(
            f'<text x="{x}" y="{y_start + i * step}" class="{cls}">{txt}</text>'
            for i, txt in enumerate(lines_list)
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 564" role="img" aria-label="受控术语公理机器与双层活档案单向结构">
<style>
  :root {{
    --bg: #f8fafc;
    --card: #ffffff;
    --sub: #f1f5f9;
    --border: #cbd5e1;
    --fg: #0f172a;
    --muted: #475569;
    --blue: #1d4ed8;
    --blue-bg: #dbeafe;
    --amber: #b45309;
    --amber-bg: #fef3c7;
    --purple: #6d28d9;
    --purple-bg: #ede9fe;
    --green: #15803d;
    --green-bg: #dcfce7;
    --red: #b91c1c;
    --red-bg: #fee2e2;
    --line: #64748b;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0e141b;
      --card: #151d27;
      --sub: #1b2532;
      --border: #2a3748;
      --fg: #e7edf4;
      --muted: #9aa9bc;
      --blue: #60a5fa;
      --blue-bg: #172554;
      --amber: #fbbf24;
      --amber-bg: #451a03;
      --purple: #c084fc;
      --purple-bg: #3b0764;
      --green: #4ade80;
      --green-bg: #052e16;
      --red: #f87171;
      --red-bg: #450a0a;
      --line: #94a3b8;
    }}
  }}
  text {{ font-family: system-ui, -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; fill: var(--fg); }}
  .title {{ font-size: 18px; font-weight: 700; }}
  .h2 {{ font-size: 14px; font-weight: 700; }}
  .body {{ font-size: 12px; fill: var(--muted); }}
  .mono {{ font-size: 11.5px; fill: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
  .kpi {{ font-size: 12.5px; font-weight: 600; fill: var(--blue); }}
  .badge {{ font-size: 11px; font-weight: 600; fill: var(--muted); }}
</style>
<defs>
  <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
    <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--line)"/>
  </marker>
</defs>
<rect width="1200" height="564" rx="12" fill="var(--bg)"/>

<rect x="24" y="18" width="1152" height="56" rx="10" fill="var(--card)" stroke="var(--border)"/>
<text x="42" y="52" class="title">{title_txt}</text>
<rect x="752" y="30" width="408" height="32" rx="8" fill="var(--blue-bg)"/>
<text x="956" y="51" text-anchor="middle" class="kpi">{kpi_txt}</text>

<rect x="24" y="92" width="210" height="270" rx="10" fill="var(--card)" stroke="var(--blue)" stroke-width="1.5"/>
<rect x="24" y="92" width="210" height="36" rx="10" fill="var(--blue-bg)"/>
<text x="40" y="115" class="h2">{_t("L0 形式逻辑层", 210, 14)}</text>
{_render_lines(40, 152, 30, l0_lines)}

<rect x="262" y="92" width="228" height="270" rx="10" fill="var(--card)" stroke="var(--blue)" stroke-width="1.5"/>
<rect x="262" y="92" width="228" height="36" rx="10" fill="var(--blue-bg)"/>
<text x="278" y="115" class="h2">{_t("L1 多态数学层", 228, 14)}</text>
{_render_lines(278, 152, 28, l1_lines)}

<rect x="518" y="92" width="246" height="122" rx="10" fill="var(--card)" stroke="var(--amber)" stroke-width="1.5"/>
<rect x="518" y="92" width="246" height="34" rx="10" fill="var(--amber-bg)"/>
<text x="534" y="114" class="h2">{_t("L2H 连续介质可选假设", 246, 14)}</text>
{_render_lines(534, 148, 24, l2h_lines)}

<rect x="530" y="219" width="222" height="20" rx="6" fill="var(--sub)" stroke="var(--border)" stroke-dasharray="4 3"/>
<text x="641" y="233" text-anchor="middle" class="badge">{_t("L2H ∥ L2E 并行（互不引用）", 222, 11)}</text>

<rect x="518" y="244" width="246" height="118" rx="10" fill="var(--card)" stroke="var(--purple)" stroke-width="1.5"/>
<rect x="518" y="244" width="246" height="34" rx="10" fill="var(--purple-bg)"/>
<text x="534" y="266" class="h2">{_t("L2E 观测与全周期成本", 246, 14)}</text>
{_render_lines(534, 298, 24, l2e_lines)}

<rect x="792" y="92" width="190" height="270" rx="10" fill="var(--card)" stroke="var(--green)" stroke-width="1.5"/>
<rect x="792" y="92" width="190" height="36" rx="10" fill="var(--green-bg)"/>
<text x="808" y="115" class="h2">{_t("L3 课题活档案", 190, 14)}</text>
{_render_lines(808, 152, 30, l3_lines)}

<rect x="1002" y="92" width="174" height="270" rx="10" fill="var(--card)" stroke="var(--red)" stroke-width="1.5" stroke-dasharray="5 3"/>
<rect x="1002" y="92" width="174" height="36" rx="10" fill="var(--red-bg)"/>
<text x="1018" y="115" class="h2">{_t("X 禁用隔离层", 174, 14)}</text>
{_render_lines(1018, 156, 32, x_lines)}

<line x1="234" y1="227" x2="260" y2="227" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<path d="M 490 190 L 504 190 L 504 153 L 516 153" fill="none" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<path d="M 490 264 L 504 264 L 504 303 L 516 303" fill="none" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<path d="M 764 153 L 778 153 L 778 205 L 790 205" fill="none" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<path d="M 764 303 L 778 303 L 778 249 L 790 249" fill="none" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>

<rect x="24" y="382" width="564" height="126" rx="10" fill="var(--card)" stroke="var(--border)"/>
<text x="42" y="408" class="h2">{_t("Lean 4.36.0 KernelAudit 内核重放校验", 564, 14)}</text>
{_render_lines(42, 434, 24, kernel_lines)}

<rect x="612" y="382" width="564" height="126" rx="10" fill="var(--card)" stroke="var(--border)"/>
<text x="630" y="408" class="h2">{_t("双层活档案五步按需点名重整（平时 100% 静默）", 564, 14)}</text>
{_render_lines(630, 434, 24, archive_lines)}

<rect x="24" y="522" width="1152" height="26" rx="6" fill="var(--sub)"/>
<text x="600" y="539" text-anchor="middle" class="mono">{footer_txt}</text>
</svg>
"""
    return svg.replace("\r\n", "\n")

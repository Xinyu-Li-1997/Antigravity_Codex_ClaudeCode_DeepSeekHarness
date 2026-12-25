# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受控术语词表模式常量、结构内容摘要、受控定义句封闭切分与三维无环公理图多趟校验模块。"""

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
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]

VALID_ACTIVE_FACETS = frozenset({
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
})
VALID_FACETS = VALID_ACTIVE_FACETS
LOGIC_ROOT_FACET = "logic_identifiability"
PURE_MATH_CORE_FACETS = frozenset({
    "algebra_operator",
    "diff_geom_measure",
    "param_manifold_nlp",
    "functional_metric_space",
})
RING1_MATH_FACETS = PURE_MATH_CORE_FACETS | frozenset({"measure_stochastic"})
RATIONAL_MECH_FACET = "rational_mechanics"
STAT_THERMO_FACET = "statistical_thermodynamics"
PHYSICAL_DYNAMICAL_FACETS = frozenset({
    "relativity_spacetime",
    "quantum_operator",
    "rational_mechanics",
    "chaos_multiscale",
    "continuous_dae_pde",
})
VALID_THROUGHLINES = frozenset({
    "knowability",
    "finite_machine",
    "error_residual",
    "cost_vs_cert",
})
DISCRETE_CARRIER_FACETS = frozenset({
    "finite_machine_arith",
    "carrier_poly_vv",
})
UPSTREAM_NON_CARRIER_FACETS = VALID_ACTIVE_FACETS - DISCRETE_CARRIER_FACETS
PURE_MATH_FORBIDDEN_FACETS = (
    PHYSICAL_DYNAMICAL_FACETS | frozenset({STAT_THERMO_FACET}) | DISCRETE_CARRIER_FACETS
)
STAT_THERMO_FORBIDDEN_FACETS = PHYSICAL_DYNAMICAL_FACETS | DISCRETE_CARRIER_FACETS
VALID_GCLASSES = frozenset({"G1", "G2", "G3", "G4", "G5"})
VALID_CATEGORIES = frozenset({"P", "D", "T", "H"})
VALID_CASE_KINDS = frozenset({"positive", "counterexample", "fallacy", "paradox", "carrier_erratum"})
VALID_COUNTERMODEL_SCOPES = frozenset({"target_claim", "intermediate_lemma", "open_premise_guard"})
VALID_FAILURE_LOCI = frozenset({
    "premise_gap",
    "inference_leap",
    "domain_overreach",
    "target_misattribution",
    "claim_drift",
    "confounded_factors",
})
VALID_RESOLUTION_AXES = frozenset({
    "quantifier_order",
    "limit_exchange",
    "equation_vs_trajectory",
    "sampling_vs_continuum",
    "connected_convex_domain",
    "test_space_constant_mode",
    "carrier_exact_vs_float",
    "target_predicate",
    "baseline_reference",
    "metric_tensor_vs_metric_space",
    "chaos_horizon_vs_global_decoupling",
    "same_space_vs_continuous_c0_reference",
    "ito_martingale_vs_stratonovich_chain_rule",
})
VALID_ERRATUM_KINDS = frozenset({
    "symbol_typo",
    "caption_mismatch",
    "unit_or_denominator_slip",
    "transcription_slip",
})
VALID_MECHANISM_PACKS = frozenset({
    "quantifiers_and_roles",
    "quotient_and_errata",
    "convexity_and_positivity",
    "subspace_and_splitting",
    "manifold_and_convergence",
    "balance_and_jump",
    "closure_and_scale",
    "vv_and_lifecycle_cost",
    "spacetime_quantum_and_chaos",
    "sheaf_manifold_riemann_and_sde",
})
VALID_VERIFICATION_STATUSES = frozenset({
    "KERNEL_VERIFIED",
    "GRAPH_TYPECHECKED_UNCOMPILED",
    "AST_ONLY",
    "PROSE_ANALYSIS",
})
VALID_LEAN_SIG_KINDS = frozenset({"abbrev", "structure", "theorem"})
CATEGORY_LEAN_SIG_KIND: dict[str, str] = {
    "P": "abbrev",
    "D": "abbrev",
    "H": "structure",
    "T": "theorem",
}

_CASE_ID_RE = re.compile(r"^CAE-AX-\d{4}$")
_LOCAL_CASE_ID_RE = re.compile(r"^CAE-(?:AX|L0|L1|L2H|L2E|L3)-\d{4}$")
_STRIP_PUNCT_RE = re.compile(r"[\s，。；、：（）()]+")
_CLAIM_STRIP_PUNCT_RE = re.compile(r"[\s，。；、：,;:]+|(?<![0-9])\.|\.(?![0-9])")
_ASCII_IDENT_CHAR_RE = re.compile(r"[A-Za-z0-9_]")
_LEAN_IDENT_SIMPLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_']*$|^[α-ωΑ-Ω][A-Za-z0-9_']*$")
_LEAN_FORBIDDEN_IMPLICIT_RE = re.compile(r"(?:^|[\s(])(?:\{|⦃|\[[^,\]]*:)")
_LEAN_LOGIC_ROOT_CARRIER_RE = re.compile(
    r"\b(?:Int|Nat|Bool|Fin|UInt8|UInt16|UInt32|UInt64|USize|"
    r"Int8|Int16|Int32|Int64|ISize|Float|Float32|BitVec|"
    r"String|Char|ByteArray|Array)\b|\bList\.length\b"
)
_LEAN_INT_CARRIER_RE = re.compile(r"\bInt\b")
_LEAN_HYP_REF_RE = re.compile(r"\bHyp_(h_[0-9a-f]{12})\b")
_CONCRETE_BINDING_TOKEN_RE = re.compile(r"(?:^|_)(?:int|nat|bool|concrete)(?:$|_)", re.I)

# 上游公共层反下位课题污染规则（区分 URI 与本机盘符，覆盖中文相邻标识与扩展源码后缀）
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u2060]")
_WHITELISTED_PUBLIC_FILES = frozenset({
    "CoreSignatures.lean",
    "GeneratedLexicon.lean",
    "CaseWitnesses.lean",
    "KernelAudit.lean",
})
_HTTP_URI_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&*+=%]+", re.I)
_CODE_FILE_EXTS = (
    r"py|c|cc|cpp|h|hpp|f90|f|jl|m|rs|go|js|jsx|ts|tsx|vue|kt|swift|rb|php|lua|sql|cu|cuh|hip|"
    r"sh|ps1|csv|h5|vtk|npz|pt|ckpt|ipynb|toml|yaml|yml|json|jsonl|md"
)
_UPSTREAM_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z])[A-Za-z]:[/\\]|\\\\[A-Za-z0-9._-]+\\|"
    r"(?<![A-Za-z0-9_./-])/(?:home|Users|mnt/[a-z]|tmp|opt|var|etc|root|data|srv|proc|sys|dev|usr|bin|lib|Volumes)/|"
    r"(?<![A-Za-z0-9_./-])/[A-Za-z][A-Za-z0-9_.-]*/[A-Za-z0-9_.-]+|"
    r"~/|%LOCALAPPDATA%|file://|%2e%2e)",
    re.I,
)
_UPSTREAM_LOCAL_CODE_PATH_RE = re.compile(
    rf"(?<![A-Za-z0-9_])(?:\.cae/project_anchors\.md|"
    rf"(?:[A-Za-z0-9_\u4e00-\u9fff.-]+/)+(?:[A-Za-z0-9_\u4e00-\u9fff.-]+\.(?:{_CODE_FILE_EXTS}))|"
    rf"[A-Za-z0-9_\u4e00-\u9fff.-]+\.(?:py|c|cc|cpp|h|hpp|f90|jl|m|rs|go|js|jsx|ts|tsx|sh|ps1|csv|h5|vtk|npz|pt|ckpt|ipynb)(?![A-Za-z0-9_]))",
    re.I,
)
_UPSTREAM_LINE_CITE_RE = re.compile(
    rf"(?:[A-Za-z0-9_\u4e00-\u9fff.-]+\.(?:{_CODE_FILE_EXTS}|lean)(?:#L\d+(?:-L?\d+)?|:\d+(?:-\d+)?|\(\d+\)|::[A-Za-z_][A-Za-z0-9_]*))",
    re.I,
)
_UPSTREAM_COMMIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:commit|提交|rev|git\s*sha)\s*[:=#：]?\s*[0-9a-f]{7,40}(?![0-9a-fA-F])",
    re.I,
)
_UPSTREAM_BATCH_ID_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])(?:batch|run|exp|trial|ckpt|checkpoint)[-_]\d{4,}[-_A-Za-z0-9]*|"
    r"(?:现役批次|实验批次|数据批次|算例批次)\s*[:=：]\s*[A-Za-z0-9_-]{3,})",
    re.I,
)
_L0_CONCRETE_CLAIM_RE = re.compile(
    r"(?:限定为|绑定为|取值于?|载体(?:仅|均)?为)\s*(?:[A-Za-z0-9_、，,/\s]{0,16})?(?:Int|Bool|Nat|整数)",
    re.I,
)
_ANCHOR_MATH_EXTREMUM_GUARD_RE = re.compile(r"极[小大](?:值|化|点|解|元|似然|原理|原则|问题|曲面)")

# 与仓库语体基线保持一致的禁用包装词（以转义码点存放，避免源文本触发静态扫描）
_ANCHOR_BANNED_TERMS: tuple[str, ...] = (
    "\u5b88\u536b", "\u6df7\u5408\u7ea4\u7ef4", "\u7a84\u8f93\u51fa", "\u53cc\u6865",
    "\u6865\u63a5\u6001\u5c04", "\u4f20\u67d3\u95ed\u5305", "\u5047\u8bbe\u8840\u7edf",
    "\u5f00\u653e\u7f3a\u53e3", "\u5224\u6b7b\u5e9f\u4e49", "\u72b6\u6001\u5143",
    "\u4f34\u751f\u6838\u9500", "\u771f\u89e3\u8bef\u5dee", "\u8ddd\u79bb\u5ea6\u91cf",
    "\u515c\u5e95", "\u62a4\u680f", "\u95e8\u7981", "\u6253\u901a", "\u5168\u7eff",
    "\u843d\u76d8", "\u6f0f\u5f39\u5361", "\u780d\u6389", "\u9020\u8f6e\u5b50",
    "\u660e\u724c", "\u88f8\u7528", "\u91ce\u5b57", "\u96ea\u5d29", "\u4f2a\u8bc1\u4e07\u7269",
    "\u5b9e\u8dd1", "\u771f\u5185\u6838", "\u5f3a\u68c0", "\u786c\u5951\u7ea6",
    "\u4e8b\u4ef6\u5951\u7ea6", "\u9884\u8bbe\u5951\u7ea6", "\u94a9\u5b50\u5951\u7ea6",
    "\u552f\u4e00\u771f\u6e90", "\u5355\u6e90\u771f\u6e90", "\u7248\u672c\u771f\u6e90",
    "\u5bf9\u7b49\u5de5\u5175", "\u6307\u5b9a\u5f02\u7aef", "\u5f02\u7aef\u534f\u4f5c",
    "\u8584\u5165\u53e3", "\u951a\u70b9", "\u951a\u5b9a", "\u9ed1\u6d1e", "\u5de1\u68c0", "\u5957\u5a03",
    "\u5192\u5145", "\u6293\u624b", "\u62cd\u677f", "\u53f0\u8d26", "\u9500\u8d26",
    "\u5355\u4e00\u771f\u6e90", "\u914d\u7f6e\u77e9\u9635", "\u914d\u7f6e\u6f02\u79fb",
    "\u53d7\u7ba1\u56f4\u680f", "\u900f\u4f20", "\u8d4b\u80fd", "\u65b9\u6cd5\u65cf",
    "\u6389\u9636", "\u5b88\u95e8\u6d4b\u8bd5", "\u73a9\u5177\u7b97\u4f8b",
    "Staggered" + "C0", "staggered_c0_" + "reference",
    "\u9519\u5f00\u53c2\u8003", "C0 \u9519\u5f00",
)


def _normalize_scan_text(text: str) -> str:
    """移除零宽字符并将全角 ASCII 归一为半角，防止反污染扫描被字符变形绕过。"""
    cleaned = _ZERO_WIDTH_RE.sub("", text or "")
    out: list[str] = []
    for ch in cleaned:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        elif code == 0x3000:
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _validate_lean_comment_text(text: str) -> str | None:
    """校验待写入 Lean 文档注释的文本，拒绝闭合符、嵌套起止符与控制字符。"""
    if "-/" in text or "/-" in text:
        return "文本包含 Lean 块注释界定符 '-/' 或 '/-'"
    for ch in text:
        code = ord(ch)
        if code < 32 or code == 127:
            return f"文本包含非法控制字符 (0x{code:02x})"
    return None


def _detect_upstream_l3_pollution(text: str) -> list[str]:
    """检测上游公共词表与公共案例库中不应出现的具体课题路径、提交哈希或实验批次号（豁免 http(s) URI）。"""
    norm = _normalize_scan_text(text)
    for wf in _WHITELISTED_PUBLIC_FILES:
        norm = norm.replace(wf, "")
    norm_no_http = _HTTP_URI_RE.sub("", norm)
    hits: list[str] = []
    if _UPSTREAM_ABS_PATH_RE.search(norm_no_http):
        hits.append("absolute_or_machine_path")
    if _UPSTREAM_LOCAL_CODE_PATH_RE.search(norm_no_http):
        hits.append("project_code_or_data_path")
    if _UPSTREAM_LINE_CITE_RE.search(norm_no_http):
        hits.append("code_line_citation")
    if _UPSTREAM_COMMIT_RE.search(norm_no_http):
        hits.append("git_commit_hash")
    if _UPSTREAM_BATCH_ID_RE.search(norm_no_http):
        hits.append("experiment_batch_id")
    return hits


def _is_concrete_carrier_binding(binding: str) -> bool:
    return bool(binding and _CONCRETE_BINDING_TOKEN_RE.search(binding))


def _normalize_lean_sig(raw: Any) -> dict[str, Any]:
    """将概念的声明式 Lean 签名规范化为确定性字典，供结构摘要哈希与单源导出共享。"""
    if not isinstance(raw, dict):
        return {}
    kind = str(raw.get("kind") or "").strip()
    binders_raw = raw.get("binders")
    binders: list[dict[str, str]] = []
    if isinstance(binders_raw, list):
        for b in binders_raw:
            if isinstance(b, dict):
                binders.append({
                    "name": str(b.get("name") or "").strip(),
                    "type": str(b.get("type") or "").strip(),
                })
    core_refs_raw = raw.get("core_refs")
    core_refs = sorted(
        {str(r).strip() for r in (core_refs_raw if isinstance(core_refs_raw, list) else []) if str(r).strip()}
    )
    out: dict[str, Any] = {
        "kind": kind,
        "binders": binders,
        "core_refs": core_refs,
    }
    if kind in ("abbrev", "theorem"):
        out["result_type"] = str(raw.get("result_type") or "").strip()
        out["body"] = str(raw.get("body") or "").strip()
    elif kind == "structure":
        fields_raw = raw.get("fields")
        fields: list[dict[str, str]] = []
        if isinstance(fields_raw, list):
            for f in fields_raw:
                if isinstance(f, dict):
                    fields.append({
                        "name": str(f.get("name") or "").strip(),
                        "type": str(f.get("type") or "").strip(),
                    })
        out["fields"] = fields
        out["nonempty_type"] = str(raw.get("nonempty_type") or "").strip()
        out["nonempty_body"] = str(raw.get("nonempty_body") or "").strip()
    return out


def compute_concept_cid(node: dict[str, Any]) -> str:
    """按概念的规范化无层号逻辑结构与声明式 Lean 签名计算截断 SHA-256 摘要 h_<12hex>（不纳入自然语言词面或仓库层号）。"""
    cat = str(node.get("cat") or "")
    raw_params = node.get("params")
    params_list = raw_params if isinstance(raw_params, list) else []
    params_norm = [
        {"type_cid": str(p.get("type_cid") or ""), "prep": str(p.get("prep") or "")}
        for p in params_list
        if isinstance(p, dict)
    ]
    raw_conds = node.get("conditions")
    conds_list = raw_conds if isinstance(raw_conds, list) else []
    raw_unspec = node.get("unspecified")
    unspec_list = raw_unspec if isinstance(raw_unspec, list) else []
    raw_dtoks = node.get("def_tokens")
    dtoks_list = raw_dtoks if isinstance(raw_dtoks, list) else []
    payload = {
        "gclass": str(node.get("gclass") or ""),
        "cat": cat,
        "seed_key": str(node.get("seed_key") or "") if cat == "P" else "",
        "params": params_norm,
        "conditions": sorted(str(x) for x in conds_list),
        "unspecified": sorted(str(x) for x in unspec_list),
        "def_tokens": [str(x) for x in dtoks_list],
        "lean_sig": _normalize_lean_sig(node.get("lean_sig")),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "h_" + hashlib.sha256(raw).hexdigest()[:12]


def load_grammar_core(lexicon_dir: Path) -> dict[str, Any]:
    """加载 cae_grammar_core_v2 图模式核心表（14 交叉结构扇区、4 股底层全线脉络、防倒灌规则、互斥爆炸对与认识论断口）。"""
    path = lexicon_dir / "grammar_core.json"
    data = json.loads(core.read_bounded_bytes(path, 512 * 1024).decode("utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema") != "cae_grammar_core_v2":
        raise ValueError(f"语法核心表格式无效（须为 cae_grammar_core_v2）: {path}")
    if "layers_order" in data or "disjoint_sibling_layers" in data:
        raise ValueError(f"语法核心表禁止残留旧层号耦合字段 layers_order 或 disjoint_sibling_layers: {path}")

    root_facet = str(data.get("logic_root_facet") or "").strip()
    if root_facet != LOGIC_ROOT_FACET:
        raise ValueError(f"语法核心表 logic_root_facet 须为 {LOGIC_ROOT_FACET!r}: {root_facet!r}")

    facets_cat = data.get("facets_catalog")
    if not isinstance(facets_cat, dict) or set(facets_cat.keys()) != VALID_FACETS:
        missing = sorted(VALID_FACETS - set(facets_cat.keys())) if isinstance(facets_cat, dict) else sorted(VALID_FACETS)
        extra = sorted(set(facets_cat.keys()) - VALID_FACETS) if isinstance(facets_cat, dict) else []
        raise ValueError(f"语法核心表 facets_catalog 必须精确包含全部扇区: missing={missing}, extra={extra}")
    for fname, fmeta in facets_cat.items():
        if not isinstance(fmeta, dict) or not str(fmeta.get("title_zh") or "").strip():
            raise ValueError(f"语法核心表扇区 {fname!r} 缺少有效 title_zh")
        sidx = fmeta.get("sector_index")
        if not isinstance(sidx, int) or isinstance(sidx, bool):
            raise ValueError(f"语法核心表扇区 {fname!r} sector_index 必须为整数")

    tl_cat = data.get("throughlines_catalog")
    if not isinstance(tl_cat, dict) or set(tl_cat.keys()) != VALID_THROUGHLINES:
        raise ValueError(f"语法核心表 throughlines_catalog 必须精确包含 4 股底层全线脉络: {path}")
    for tname, tmeta in tl_cat.items():
        if not isinstance(tmeta, dict) or not str(tmeta.get("title_zh") or "").strip():
            raise ValueError(f"语法核心表全线脉络 {tname!r} 缺少有效 title_zh")
        tidx = tmeta.get("track_index")
        if not isinstance(tidx, int) or isinstance(tidx, bool):
            raise ValueError(f"语法核心表全线脉络 {tname!r} track_index 必须为整数")

    for arr_key in ("anti_backflow_rules", "mutex_hypotheses", "epistemic_gaps", "proven_non_entailments"):
        if not isinstance(data.get(arr_key), list):
            raise ValueError(f"语法核心表缺少有效数组字段 {arr_key}: {path}")
    seen_rule_ids: set[str] = set()
    for r_idx, rule in enumerate(data["anti_backflow_rules"]):
        if not isinstance(rule, dict):
            raise ValueError(f"语法核心表 anti_backflow_rules[{r_idx}] 必须为对象: {path}")
        rid = str(rule.get("id") or rule.get("rule_id") or "").strip()
        if not rid or rid in seen_rule_ids:
            raise ValueError(f"anti_backflow_rules[{r_idx}] 缺少非空唯一规则标识 id: {rid!r}")
        seen_rule_ids.add(rid)
        src_cats = set(rule.get("source_cats") or [])
        src_facets = set(rule.get("source_facets") or [])
        forb_facets = set(rule.get("forbidden_upstream_facets") or [])
        if not src_cats.issubset(VALID_CATEGORIES):
            raise ValueError(f"anti_backflow_rules[{r_idx}] 含未知词类: {sorted(src_cats - VALID_CATEGORIES)}")
        if not src_facets or not src_facets.issubset(VALID_FACETS):
            raise ValueError(f"anti_backflow_rules[{r_idx}] source_facets 非法: {sorted(src_facets - VALID_FACETS)}")
        if not forb_facets or not forb_facets.issubset(VALID_FACETS):
            raise ValueError(
                f"anti_backflow_rules[{r_idx}] forbidden_upstream_facets 非法: {sorted(forb_facets - VALID_FACETS)}"
            )
    return data


def load_concepts_raw(lexicon_dir: Path) -> list[dict[str, Any]]:
    path = lexicon_dir / "concepts.jsonl"
    raw = core.read_bounded_bytes(path, 8 * 1024 * 1024).decode("utf-8-sig")
    nodes: list[dict[str, Any]] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            raise ValueError(f"concepts.jsonl 第 {lineno} 行不是 JSON 对象")
        nodes.append(obj)
    return nodes


def segment_definition(
    def_zh: str,
    node: dict[str, Any],
    prior_name_to_cid: dict[str, str],
    grammar: dict[str, Any],
) -> tuple[list[str], str | None]:
    """将受控中文定义句按确定性最长优先切分为词元序列，出现未收录残余字符时返回错误。"""
    cleaned = _STRIP_PUNCT_RE.sub("", def_zh or "")
    if not cleaned:
        return [], "受控定义句为空"

    vocab: dict[str, str] = {}
    raw_params = node.get("params")
    for idx, p in enumerate(raw_params if isinstance(raw_params, list) else []):
        pname = str(p.get("name") or "").strip() if isinstance(p, dict) else ""
        if pname:
            vocab[pname] = f"param:{idx}"
    raw_bvars = node.get("bound_vars")
    for idx, bvar in enumerate(raw_bvars if isinstance(raw_bvars, list) else []):
        vname = str(bvar).strip() if isinstance(bvar, str) else ""
        if vname and vname not in vocab:
            vocab[vname] = f"var:{idx}"
    for cname, cid in prior_name_to_cid.items():
        if cname and cname not in vocab:
            vocab[cname] = cid
    for prep_cfg in (grammar.get("g4_prepositions") or {}).values():
        for m in prep_cfg.get("markers") or []:
            if m and m not in vocab:
                vocab[m] = f"g4:{m}"
    for tok in grammar.get("g1_logic_tokens") or []:
        if tok and tok not in vocab:
            vocab[tok] = f"g1:{tok}"

    candidates = sorted(vocab.keys(), key=len, reverse=True)
    tokens: list[str] = []
    pos = 0
    n = len(cleaned)
    while pos < n:
        matched = ""
        for cand in candidates:
            if not cleaned.startswith(cand, pos):
                continue
            end_pos = pos + len(cand)
            if cand.isascii() and (
                (pos > 0 and _ASCII_IDENT_CHAR_RE.match(cleaned[pos - 1]))
                or (end_pos < n and _ASCII_IDENT_CHAR_RE.match(cleaned[end_pos]))
            ):
                continue
            matched = cand
            break
        if not matched:
            return tokens, f"定义句在位置 {pos} 存在未收录字词: {cleaned[pos:pos + 12]}"
        tokens.append(vocab[matched])
        pos += len(matched)
    return tokens, None


def _is_logic_root_node(node: dict[str, Any]) -> bool:
    facets = node.get("facets")
    return isinstance(facets, list) and facets == [LOGIC_ROOT_FACET]


DEFAULT_DOMAIN_SCOPE = "global"


def normalize_domain_scope(raw: Any, *, default: str = DEFAULT_DOMAIN_SCOPE) -> str | None:
    """规范化可选物理子区域作用域标识符（缺省为 'global'，空串或非字符串返回 None）。"""
    if raw is None:
        return default
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    return cleaned if cleaned else None


def analyze_scoped_mutex_conflicts(
    scoped_hyps: dict[str, set[str]],
    grammar: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """按物理实例作用域集合判定互斥前提冲突与合法分域隔离对。

    同一子区域共现，或任一方处于无限定全域 'global' 时触发爆炸原理阻断；
    仅当互斥双方均显式限定于互不重叠的非 'global' 子区域时允许合法分域建模。
    """
    norm_map: dict[str, set[str]] = {}
    for raw_cid, raw_scopes in (scoped_hyps or {}).items():
        cid = str(raw_cid or "").strip()
        if not cid:
            continue
        sset = {str(s).strip() for s in (raw_scopes or set()) if isinstance(s, str) and str(s).strip()}
        if sset:
            norm_map[cid] = sset

    conflicts: list[dict[str, Any]] = []
    isolated_pairs: list[dict[str, Any]] = []
    for item in grammar.get("mutex_hypotheses") or []:
        if not isinstance(item, dict):
            continue
        ca = str(item.get("cid_a") or "").strip()
        cb = str(item.get("cid_b") or "").strip()
        if not (ca and cb and ca in norm_map and cb in norm_map):
            continue
        sa = norm_map[ca]
        sb = norm_map[cb]
        reason_zh = str(item.get("reason_zh") or "").strip()
        overlap = sorted(sa & sb)
        global_covered = (DEFAULT_DOMAIN_SCOPE in sa) or (DEFAULT_DOMAIN_SCOPE in sb)
        if global_covered or overlap:
            eff_overlap = overlap if overlap else [DEFAULT_DOMAIN_SCOPE]
            conflicts.append({
                "cid_a": ca,
                "cid_b": cb,
                "scopes_a": sorted(sa),
                "scopes_b": sorted(sb),
                "overlap_scopes": eff_overlap,
                "reason_zh": reason_zh,
            })
        else:
            isolated_pairs.append({
                "cid_a": ca,
                "cid_b": cb,
                "scopes_a": sorted(sa),
                "scopes_b": sorted(sb),
                "reason_zh": reason_zh,
                "isolation_note_zh": (
                    f"分域隔离合法共存：{ca} 限定于子区域 {', '.join(sorted(sa))}，"
                    f"{cb} 限定于互不重叠子区域 {', '.join(sorted(sb))}，未作用于同一物理实例"
                ),
            })
    return conflicts, isolated_pairs


def find_mutex_conflicts(
    hyp_cids: set[str] | list[str],
    grammar: dict[str, Any],
    *,
    domain_scopes: dict[str, set[str] | list[str] | str] | None = None,
) -> list[dict[str, Any]]:
    """检查给定假设集合是否命中 grammar_core.json 中的互斥冲突对（缺省针对同一全域实例 'global'）。"""
    scoped: dict[str, set[str]] = {}
    for raw_h in hyp_cids:
        h = str(raw_h or "").strip()
        if not h:
            continue
        if domain_scopes is not None and h in domain_scopes:
            raw_sc = domain_scopes[h]
            if isinstance(raw_sc, str):
                sc_set = {raw_sc.strip() or DEFAULT_DOMAIN_SCOPE}
            else:
                sc_set = {str(s).strip() for s in raw_sc if str(s).strip()} or {DEFAULT_DOMAIN_SCOPE}
            scoped[h] = sc_set
        else:
            scoped[h] = {DEFAULT_DOMAIN_SCOPE}
    conflicts, _ = analyze_scoped_mutex_conflicts(scoped, grammar)
    if domain_scopes is None:
        return [
            {"cid_a": c["cid_a"], "cid_b": c["cid_b"], "reason_zh": c["reason_zh"]}
            for c in conflicts
        ]
    return conflicts


def expand_hypothesis_cone(
    cids: set[str] | list[str] | tuple[str, ...],
    closure: dict[str, dict[str, Any]],
    by_cid: dict[str, dict[str, Any]] | None = None,
) -> list[str]:
    """将任意词条或假设 CID 集合传递展开至完整继承假设锥（含子假设继承的父假设）。"""
    expanded: set[str] = set()
    for raw in cids:
        cid = str(raw).strip()
        if not cid:
            continue
        cl = closure.get(cid)
        if isinstance(cl, dict):
            for h in cl.get("inherited_hypotheses") or ():
                expanded.add(str(h))
        if by_cid is not None:
            node = by_cid.get(cid)
            if isinstance(node, dict) and node.get("cat") == "H":
                expanded.add(cid)
        elif isinstance(cl, dict) and cid in (cl.get("inherited_hypotheses") or ()):
            expanded.add(cid)
    return sorted(expanded)


def _validate_nodes_schema_and_cid(
    nodes: list[dict[str, Any]],
    errors: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """校验词条字段类型、格式、内容寻址摘要一致性、注释字符安全性与上游防下位污染规则。"""
    by_cid: dict[str, dict[str, Any]] = {}
    order_idx: dict[str, int] = {}
    seen_canonical_names: set[str] = set()
    seen_seed_keys: set[str] = set()

    for idx, node in enumerate(nodes):
        raw_cid_val = node.get("cid")
        cid = raw_cid_val if isinstance(raw_cid_val, str) else ""
        if not isinstance(raw_cid_val, str):
            errors.append({"code": "INVALID_FIELD_TYPE", "index": idx, "field": "cid", "expected": "str"})
        raw_name_val = node.get("name_zh")
        raw_name = raw_name_val if isinstance(raw_name_val, str) else ""
        if not isinstance(raw_name_val, str):
            errors.append({"code": "INVALID_FIELD_TYPE", "index": idx, "cid": cid, "field": "name_zh", "expected": "str"})
        name_zh = raw_name.strip()
        raw_gclass = node.get("gclass") if isinstance(node.get("gclass"), str) else ""
        gclass = raw_gclass.strip()
        raw_cat = node.get("cat") if isinstance(node.get("cat"), str) else ""
        cat = raw_cat.strip()
        raw_seed_key = node.get("seed_key") if isinstance(node.get("seed_key"), str) else ""
        seed_key = raw_seed_key.strip()

        if "layer" in node or "rank" in node:
            errors.append({
                "code": "FORBIDDEN_LEGACY_LAYER_FIELD",
                "index": idx,
                "cid": cid,
                "name_zh": name_zh,
                "detail": "无层号图模式词表禁止保留旧 layer 或 rank 字段",
            })

        for str_list_field in ("facets", "throughlines", "aliases", "unspecified", "non_sequitur", "bound_vars", "conditions", "def_tokens"):
            if str_list_field in node:
                fval = node.get(str_list_field)
                if not isinstance(fval, list) or not all(isinstance(x, str) for x in fval):
                    errors.append({
                        "code": "INVALID_FIELD_TYPE",
                        "index": idx,
                        "cid": cid,
                        "field": str_list_field,
                        "expected": "list[str]",
                    })
        if "params" in node:
            pval = node.get("params")
            if not isinstance(pval, list) or not all(
                isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("type_cid"), str)
                for p in pval
            ):
                errors.append({
                    "code": "INVALID_FIELD_TYPE",
                    "index": idx,
                    "cid": cid,
                    "field": "params",
                    "expected": "list[dict[name:str,type_cid:str]]",
                })

        for fname, rval in (("gclass", raw_gclass), ("cat", raw_cat), ("seed_key", raw_seed_key)):
            if rval != rval.strip():
                errors.append({"code": "INVALID_FIELD_WHITESPACE", "cid": cid, "field": fname, "value": rval})

        if not cid.startswith("h_") or len(cid) != 14:
            errors.append({"code": "INVALID_CID_FORMAT", "index": idx, "cid": cid, "name_zh": name_zh})
        elif cid in by_cid:
            errors.append({"code": "DUPLICATE_CID", "cid": cid, "name_zh": name_zh})
        else:
            by_cid[cid] = node
            order_idx[cid] = idx

        facets = node.get("facets") if isinstance(node.get("facets"), list) else []
        throughlines = node.get("throughlines") if isinstance(node.get("throughlines"), list) else []
        if not facets or not all(isinstance(f, str) and f in VALID_FACETS for f in facets) or len(set(facets)) != len(facets):
            errors.append({"code": "INVALID_FACETS", "cid": cid, "name_zh": name_zh, "facets": facets})
        else:
            if LOGIC_ROOT_FACET in facets and facets != [LOGIC_ROOT_FACET]:
                errors.append({
                    "code": "LOGIC_ROOT_MIXED_FACET",
                    "cid": cid,
                    "name_zh": name_zh,
                    "facets": facets,
                    "detail": "纯逻辑根扇区 logic_identifiability 严禁与非逻辑学科扇区混标",
                })
        if not throughlines or not all(isinstance(t, str) and t in VALID_THROUGHLINES for t in throughlines) or len(set(throughlines)) != len(throughlines):
            errors.append({"code": "INVALID_THROUGHLINES", "cid": cid, "name_zh": name_zh, "throughlines": throughlines})

        if seed_key == "Core.Int":
            errors.append({
                "code": "CONCRETE_CARRIER_POLLUTION",
                "cid": cid,
                "name_zh": name_zh,
                "detail": "多态公理词表禁止收录具体整数节点 Core.Int（Int 仅在 Lean 内核 Nonempty 与案例见证中使用）",
            })
        if seed_key:
            if seed_key in seen_seed_keys:
                errors.append({"code": "DUPLICATE_SEED_KEY", "cid": cid, "seed_key": seed_key})
            else:
                seen_seed_keys.add(seed_key)

        if not name_zh:
            errors.append({"code": "EMPTY_CANONICAL_NAME", "cid": cid})
        elif name_zh in seen_canonical_names:
            errors.append({"code": "DUPLICATE_CANONICAL_NAME", "cid": cid, "name_zh": name_zh})
        else:
            seen_canonical_names.add(name_zh)

        if gclass not in VALID_GCLASSES:
            errors.append({"code": "INVALID_GCLASS", "cid": cid, "gclass": gclass})
        elif gclass in ("G1", "G4"):
            errors.append({"code": "INVALID_CONCEPT_GCLASS", "cid": cid, "gclass": gclass, "name_zh": name_zh})
        if cat not in VALID_CATEGORIES:
            errors.append({"code": "INVALID_CATEGORY", "cid": cid, "cat": cat})

        expected_cid = compute_concept_cid(node)
        if cid != expected_cid:
            errors.append({
                "code": "CID_HASH_MISMATCH",
                "cid": cid,
                "expected_cid": expected_cid,
                "name_zh": name_zh,
            })

        for cfield, cval in (
            ("cat", raw_cat),
            ("cid", cid),
            ("name_zh", raw_name),
            ("rejection_reason", str(node.get("rejection_reason") or "")),
        ):
            cerr = _validate_lean_comment_text(cval)
            if cerr is not None:
                errors.append({"code": "INVALID_LEAN_COMMENT_CHAR", "cid": cid, "field": cfield, "detail": cerr})
        raw_unspec = node.get("unspecified")
        unspec_scan = raw_unspec if isinstance(raw_unspec, list) else ([raw_unspec] if isinstance(raw_unspec, str) else [])
        for uitem in unspec_scan:
            cerr = _validate_lean_comment_text(str(uitem))
            if cerr is not None:
                errors.append({"code": "INVALID_LEAN_COMMENT_CHAR", "cid": cid, "field": "unspecified", "detail": cerr})

        # 上游公共层防课题细节污染检查
        scan_fields: list[tuple[str, str]] = [
            ("name_zh", name_zh),
            ("disambiguation", str(node.get("disambiguation") or "")),
            ("def_zh", str(node.get("def_zh") or "")),
            ("rejection_reason", str(node.get("rejection_reason") or "")),
        ]
        for list_fname in ("aliases", "unspecified", "non_sequitur", "bound_vars"):
            lv = node.get(list_fname)
            if isinstance(lv, list):
                for item in lv:
                    scan_fields.append((list_fname, str(item)))
            elif isinstance(lv, str):
                scan_fields.append((list_fname, lv))
        pv = node.get("params")
        if isinstance(pv, list):
            for p in pv:
                if isinstance(p, dict):
                    scan_fields.append(("params.name", str(p.get("name") or "")))
        elif isinstance(pv, str):
            scan_fields.append(("params", pv))
        for fname, fval in scan_fields:
            hits = _detect_upstream_l3_pollution(fval)
            if hits:
                errors.append({
                    "code": "UPSTREAM_L3_POLLUTION",
                    "cid": cid,
                    "name_zh": name_zh,
                    "field": fname,
                    "signals": hits,
                })
            clean_fval = _normalize_scan_text(fval)
            for bterm in _ANCHOR_BANNED_TERMS:
                if bterm in clean_fval:
                    errors.append({
                        "code": "LEXICON_BANNED_TERM",
                        "cid": cid,
                        "name_zh": name_zh,
                        "field": fname,
                        "term": bterm,
                    })
    return by_cid, order_idx


def _scan_grammar_banned_terms(
    grammar: dict[str, Any],
    errors: list[dict[str, Any]],
) -> None:
    """递归扫描语法核心表中的全部文本值，拦截禁用包装词。"""
    def _walk(val: Any, field_path: str) -> None:
        if isinstance(val, str):
            norm_val = _normalize_scan_text(val)
            for bterm in _ANCHOR_BANNED_TERMS:
                if bterm in norm_val:
                    errors.append({
                        "code": "GRAMMAR_BANNED_TERM",
                        "field": field_path,
                        "term": bterm,
                    })
        elif isinstance(val, list):
            for idx_item, item in enumerate(val):
                _walk(item, f"{field_path}[{idx_item}]")
        elif isinstance(val, dict):
            for k, sub_v in val.items():
                _walk(sub_v, f"{field_path}.{k}" if field_path else str(k))

    _walk(grammar, "")


def _validate_node_lean_sig(
    node: dict[str, Any],
    cid: str,
    name_zh: str,
    cat: str,
    is_logic_root: bool,
    lean_binding: str,
    seen_lean_bindings: dict[str, str],
    errors: list[dict[str, Any]],
) -> None:
    """校验单条词条的 lean_binding 唯一性、声明式 lean_sig 结构完整性与根逻辑载体纯度。"""
    if not lean_binding:
        errors.append({"code": "MISSING_LEAN_BINDING", "cid": cid, "name_zh": name_zh, "cat": cat})
    elif lean_binding in seen_lean_bindings:
        errors.append({
            "code": "DUPLICATE_LEAN_BINDING",
            "cid": cid,
            "duplicate_of": seen_lean_bindings[lean_binding],
            "lean_binding": lean_binding,
        })
    else:
        seen_lean_bindings[lean_binding] = cid

    raw_sig = node.get("lean_sig")
    expected_sig_kind = CATEGORY_LEAN_SIG_KIND.get(cat, "")
    if not isinstance(raw_sig, dict):
        errors.append({"code": "INVALID_LEAN_SIG", "cid": cid, "name_zh": name_zh, "detail": "缺少 lean_sig 声明对象"})
    else:
        sig_kind = str(raw_sig.get("kind") or "").strip()
        if sig_kind not in VALID_LEAN_SIG_KINDS or sig_kind != expected_sig_kind:
            errors.append({
                "code": "LEAN_SIG_KIND_MISMATCH",
                "cid": cid,
                "name_zh": name_zh,
                "cat": cat,
                "expected": expected_sig_kind,
                "actual": sig_kind,
            })
        binders = raw_sig.get("binders")
        if not isinstance(binders, list):
            errors.append({"code": "INVALID_LEAN_SIG", "cid": cid, "field": "binders"})
            binders = []
        sig_text_parts: list[str] = []
        for b in binders:
            if not isinstance(b, dict):
                errors.append({"code": "INVALID_LEAN_SIG", "cid": cid, "field": "binders"})
                continue
            bname = str(b.get("name") or "").strip()
            btype = str(b.get("type") or "").strip()
            if not bname or not btype or not _LEAN_IDENT_SIMPLE_RE.match(bname):
                errors.append({"code": "INVALID_LEAN_SIG_BINDER", "cid": cid, "binder": b})
            if _LEAN_FORBIDDEN_IMPLICIT_RE.search(btype):
                errors.append({"code": "LEAN_SIG_IMPLICIT_BINDER", "cid": cid, "binder": bname, "type": btype})
            sig_text_parts.append(btype)

        core_refs = raw_sig.get("core_refs")
        if not isinstance(core_refs, list) or not all(isinstance(r, str) and r.strip() for r in core_refs):
            errors.append({"code": "INVALID_LEAN_SIG", "cid": cid, "field": "core_refs"})

        if sig_kind in ("abbrev", "theorem"):
            rtype = str(raw_sig.get("result_type") or "").strip()
            body = str(raw_sig.get("body") or "").strip()
            if not rtype or not body:
                errors.append({"code": "INVALID_LEAN_SIG", "cid": cid, "detail": "abbrev 或 theorem 缺少 result_type 或 body"})
            if _LEAN_FORBIDDEN_IMPLICIT_RE.search(rtype) or _LEAN_FORBIDDEN_IMPLICIT_RE.search(body):
                errors.append({"code": "LEAN_SIG_IMPLICIT_BINDER", "cid": cid, "detail": "result_type 或 body 含隐式或类型类参数"})
            sig_text_parts.extend([rtype, body])
        elif sig_kind == "structure":
            fields = raw_sig.get("fields")
            ne_type = str(raw_sig.get("nonempty_type") or "").strip()
            ne_body = str(raw_sig.get("nonempty_body") or "").strip()
            if not isinstance(fields, list) or not fields or not ne_type or not ne_body:
                errors.append({"code": "INVALID_LEAN_SIG", "cid": cid, "detail": "structure 缺少 fields、nonempty_type 或 nonempty_body"})
            else:
                if _LEAN_FORBIDDEN_IMPLICIT_RE.search(ne_type) or _LEAN_FORBIDDEN_IMPLICIT_RE.search(ne_body):
                    errors.append({"code": "LEAN_SIG_IMPLICIT_BINDER", "cid": cid, "detail": "nonempty_type 或 nonempty_body 含隐式或类型类参数"})
                for f in fields:
                    if not isinstance(f, dict) or not str(f.get("name") or "").strip() or not str(f.get("type") or "").strip():
                        errors.append({"code": "INVALID_LEAN_SIG", "cid": cid, "field": "fields"})
                        continue
                    ftype = str(f.get("type") or "").strip()
                    if _LEAN_FORBIDDEN_IMPLICIT_RE.search(ftype):
                        errors.append({"code": "LEAN_SIG_IMPLICIT_BINDER", "cid": cid, "field": f.get("name"), "type": ftype})
                    sig_text_parts.append(ftype)

        joined_sig = "\n".join(sig_text_parts)
        if is_logic_root and _LEAN_LOGIC_ROOT_CARRIER_RE.search(joined_sig):
            errors.append({
                "code": "LOGIC_ROOT_CARRIER_POLLUTION",
                "cid": cid,
                "name_zh": name_zh,
                "detail": "根逻辑扇区 lean_sig 含 Int/Nat/Bool 具体载体",
            })
        elif _LEAN_INT_CARRIER_RE.search(joined_sig):
            errors.append({
                "code": "CONCRETE_CARRIER_POLLUTION",
                "cid": cid,
                "name_zh": name_zh,
                "detail": "多态词表概念的 lean_sig 主声明禁止含 Int 具体载体",
            })


def _validate_nodes_semantics_and_defs(
    nodes: list[dict[str, Any]],
    grammar: dict[str, Any],
    by_cid: dict[str, dict[str, Any]],
    order_idx: dict[str, int],
    errors: list[dict[str, Any]],
) -> None:
    """校验各词条类别约束、Lean 签名绑定、前置依赖次序及受控自然语言定义句封闭切分。"""
    seen_lean_bindings: dict[str, str] = {}
    banned_conn = [str(x) for x in (grammar.get("banned_connectives") or [])]
    banned_deg = [str(x) for x in (grammar.get("banned_degree_modifiers") or [])]
    valid_preps = set((grammar.get("g4_prepositions") or {}).keys())
    g1_token_set = {str(t) for t in (grammar.get("g1_logic_tokens") or []) if str(t)}
    g4_marker_set = {
        str(m)
        for cfg in (grammar.get("g4_prepositions") or {}).values()
        if isinstance(cfg, dict)
        for m in (cfg.get("markers") or [])
        if str(m)
    }
    prior_names: dict[str, str] = {}

    # 校验每个节点的单向拓扑序依赖、逻辑根纯净性、显式 Lean 绑定与受控定义句封闭切分
    for idx, node in enumerate(nodes):
        cid = str(node.get("cid") or "")
        name_zh = str(node.get("name_zh") or "").strip()
        gclass = str(node.get("gclass") or "").strip()
        cat = str(node.get("cat") or "").strip()
        seed_key = str(node.get("seed_key") or "").strip()
        lean_binding = str(node.get("lean_binding") or "").strip()
        params = node.get("params") if isinstance(node.get("params"), list) else []
        bvars_raw = node.get("bound_vars") if isinstance(node.get("bound_vars"), list) else []
        conditions = node.get("conditions") if isinstance(node.get("conditions"), list) else []
        unspecified = node.get("unspecified") if isinstance(node.get("unspecified"), list) else []
        def_zh = str(node.get("def_zh") or "")
        def_tokens = node.get("def_tokens") if isinstance(node.get("def_tokens"), list) else []
        is_logic_root = _is_logic_root_node(node)
        raw_node_facets = [str(f).strip() for f in (node.get("facets") or []) if isinstance(f, str)]
        primary_node_facet = raw_node_facets[0] if raw_node_facets else ""

        if is_logic_root and cat == "H":
            errors.append({"code": "HYPOTHESIS_FORBIDDEN_IN_LOGIC_ROOT", "cid": cid, "name_zh": name_zh})
        elif cat == "H" and primary_node_facet in PURE_MATH_CORE_FACETS:
            errors.append({
                "code": "HYPOTHESIS_FORBIDDEN_IN_PURE_MATH",
                "cid": cid,
                "name_zh": name_zh,
                "primary_facet": primary_node_facet,
            })

        if cat == "P":
            if not seed_key:
                errors.append({"code": "PRIMITIVE_MISSING_SEED_KEY", "cid": cid, "name_zh": name_zh})
            if def_zh or def_tokens or conditions or bvars_raw or unspecified:
                errors.append({"code": "PRIMITIVE_MUST_HAVE_EMPTY_DEF", "cid": cid, "name_zh": name_zh})
            if gclass == "G3" and not params:
                errors.append({"code": "G3_REQUIRES_EXPLICIT_PARAMS", "cid": cid, "name_zh": name_zh})
        else:
            if seed_key:
                errors.append({"code": "DERIVED_MUST_NOT_HAVE_SEED_KEY", "cid": cid, "name_zh": name_zh})
            if cat == "H" and not unspecified:
                errors.append({"code": "HYPOTHESIS_MISSING_UNSPECIFIED", "cid": cid, "name_zh": name_zh})
            if gclass == "G3" and not params:
                errors.append({"code": "G3_REQUIRES_EXPLICIT_PARAMS", "cid": cid, "name_zh": name_zh})
            if gclass == "G5" and not params:
                errors.append({"code": "G5_REQUIRES_EXPLICIT_PARAMS", "cid": cid, "name_zh": name_zh})

        # 参数与约束变元名称非空、互异且不遮蔽受控语法词元及上游概念名称
        seen_local_vars: set[str] = set()
        reserved_vocab = g1_token_set | g4_marker_set | set(prior_names.keys()) | ({name_zh} if name_zh else set())
        for p in params:
            if not isinstance(p, dict) or not isinstance(p.get("name"), str):
                continue
            p_raw = p["name"]
            p_clean = p_raw.strip()
            if not p_clean or p_raw != p_clean:
                errors.append({"code": "INVALID_VAR_NAME", "cid": cid, "name_zh": name_zh, "kind": "param", "var": p_raw})
                continue
            if p_clean in seen_local_vars:
                errors.append({"code": "DUPLICATE_VAR_NAME", "cid": cid, "name_zh": name_zh, "var": p_clean})
            else:
                seen_local_vars.add(p_clean)
            if p_clean in reserved_vocab:
                errors.append({"code": "VAR_SHADOWS_LEXICON_TOKEN", "cid": cid, "name_zh": name_zh, "kind": "param", "var": p_clean})
        for bv in bvars_raw:
            if not isinstance(bv, str):
                continue
            bv_clean = bv.strip()
            if not bv_clean or bv != bv_clean:
                errors.append({"code": "INVALID_VAR_NAME", "cid": cid, "name_zh": name_zh, "kind": "bound_var", "var": bv})
                continue
            if bv_clean in seen_local_vars:
                errors.append({"code": "DUPLICATE_VAR_NAME", "cid": cid, "name_zh": name_zh, "var": bv_clean})
            else:
                seen_local_vars.add(bv_clean)
            if bv_clean in reserved_vocab:
                errors.append({"code": "VAR_SHADOWS_LEXICON_TOKEN", "cid": cid, "name_zh": name_zh, "kind": "bound_var", "var": bv_clean})
        _validate_node_lean_sig(
            node, cid, name_zh, cat, is_logic_root, lean_binding, seen_lean_bindings, errors
        )

        if is_logic_root:
            if _is_concrete_carrier_binding(lean_binding) or "整数" in def_zh:
                errors.append({
                    "code": "LOGIC_ROOT_CARRIER_POLLUTION",
                    "cid": cid,
                    "name_zh": name_zh,
                    "lean_binding": lean_binding,
                })
        elif _is_concrete_carrier_binding(lean_binding):
            errors.append({
                "code": "CONCRETE_CARRIER_POLLUTION",
                "cid": cid,
                "name_zh": name_zh,
                "lean_binding": lean_binding,
            })

        # 严格单向拓扑序校验：所有直接依赖必须严格出现在当前概念之前（从根源排除循环定义）
        for p in params:
            if not isinstance(p, dict):
                continue
            tcid = str(p.get("type_cid") or "")
            prep = str(p.get("prep") or "")
            if prep and prep not in valid_preps:
                errors.append({"code": "UNKNOWN_PREPOSITION", "cid": cid, "prep": prep})
            dep = by_cid.get(tcid)
            if dep is None:
                errors.append({"code": "MISSING_PARAM_TYPE", "cid": cid, "type_cid": tcid})
            elif order_idx.get(tcid, idx) >= idx:
                errors.append({"code": "DEPENDENCY_ORDER_VIOLATION", "cid": cid, "dep_cid": tcid, "field": "params"})

        for ccid in conditions:
            dep = by_cid.get(str(ccid))
            if dep is None:
                errors.append({"code": "MISSING_CONDITION_CID", "cid": cid, "dep_cid": ccid})
            elif order_idx.get(str(ccid), idx) >= idx:
                errors.append({"code": "DEPENDENCY_ORDER_VIOLATION", "cid": cid, "dep_cid": ccid, "field": "conditions"})

        if cat in ("D", "T", "H"):
            for bw in banned_conn:
                if bw in def_zh:
                    errors.append({"code": "BANNED_CONNECTIVE_IN_DEF", "cid": cid, "word": bw})
            for bm in banned_deg:
                if bm in def_zh:
                    errors.append({"code": "BANNED_MODIFIER_IN_DEF", "cid": cid, "word": bm})

            seg_tokens, seg_err = segment_definition(def_zh, node, prior_names, grammar)
            if seg_err is not None:
                errors.append({"code": "UNCLOSED_DEF_SEGMENT", "cid": cid, "name_zh": name_zh, "detail": seg_err})
            elif seg_tokens != list(def_tokens):
                errors.append({
                    "code": "DEF_TOKENS_MISMATCH",
                    "cid": cid,
                    "name_zh": name_zh,
                    "segmented": seg_tokens,
                    "recorded": def_tokens,
                })

            for tok in def_tokens:
                if isinstance(tok, str) and tok.startswith("h_"):
                    dep = by_cid.get(tok)
                    if dep is None:
                        errors.append({"code": "MISSING_DEF_TOKEN_CID", "cid": cid, "dep_cid": tok})
                    elif order_idx.get(tok, idx) >= idx:
                        errors.append({"code": "DEPENDENCY_ORDER_VIOLATION", "cid": cid, "dep_cid": tok, "field": "def_tokens"})

            for p_idx, p_obj in enumerate(params):
                if f"param:{p_idx}" not in def_tokens:
                    errors.append({
                        "code": "UNUSED_CONCEPT_PARAM",
                        "cid": cid,
                        "name_zh": name_zh,
                        "param": p_obj.get("name", "") if isinstance(p_obj, dict) else str(p_idx),
                    })
            bvars = node.get("bound_vars") if isinstance(node.get("bound_vars"), list) else []
            for v_idx, v_name in enumerate(bvars):
                if def_tokens.count(f"var:{v_idx}") < 2:
                    errors.append({
                        "code": "DANGLING_BOUND_VAR",
                        "cid": cid,
                        "name_zh": name_zh,
                        "bound_var": str(v_name),
                        "occurrences": def_tokens.count(f"var:{v_idx}"),
                    })

        if name_zh and cid:
            prior_names[name_zh] = cid


def _build_surface_index_and_polysemy(
    nodes: list[dict[str, Any]],
    by_cid: dict[str, dict[str, Any]],
    errors: list[dict[str, Any]],
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """构建受控词与别名表面索引，校验一词多义词条的显式消歧说明。"""
    surface_index: dict[str, list[str]] = {}
    for node in nodes:
        cid = str(node.get("cid") or "") if isinstance(node.get("cid"), str) else ""
        cname = str(node.get("name_zh") or "").strip() if isinstance(node.get("name_zh"), str) else ""
        raw_aliases = node.get("aliases")
        alias_list = [str(a).strip() for a in raw_aliases if isinstance(a, str) and str(a).strip()] if isinstance(raw_aliases, list) else []
        surfaces = ([cname] if cname else []) + alias_list
        for s in dict.fromkeys(surfaces):
            surface_index.setdefault(s, []).append(cid)

    polysemy: dict[str, list[str]] = {}
    for surface, cids in surface_index.items():
        if len(cids) >= 2:
            polysemy[surface] = cids
            for cid in cids:
                node = by_cid.get(cid, {})
                if not str(node.get("disambiguation") or "").strip():
                    errors.append({
                        "code": "POLYSEMY_MISSING_DISAMBIGUATION",
                        "surface": surface,
                        "cid": cid,
                        "name_zh": node.get("name_zh", ""),
                    })
    return surface_index, polysemy


def _build_dep_graph_and_topo_depths(
    by_cid: dict[str, dict[str, Any]],
    errors: list[dict[str, Any]],
) -> tuple[
    dict[str, list[str]],
    dict[str, list[str]],
    dict[str, list[str]],
    dict[str, list[str]],
    dict[str, int],
]:
    """构建全依赖与纯逻辑前提邻接表，执行三色深度优先环检测并计算最长路径拓扑深度。"""
    direct_deps_map: dict[str, list[str]] = {}
    downstream_map: dict[str, list[str]] = {c: [] for c in by_cid}
    logic_deps_map: dict[str, list[str]] = {}
    logic_downstream_map: dict[str, list[str]] = {c: [] for c in by_cid}
    for cid, n in by_cid.items():
        deps: list[str] = []
        logic_deps: list[str] = []
        for p in (n.get("params") if isinstance(n.get("params"), list) else []):
            if isinstance(p, dict):
                tc = str(p.get("type_cid") or "")
                if tc in by_cid and tc != cid:
                    deps.append(tc)
        for cc in (n.get("conditions") if isinstance(n.get("conditions"), list) else []):
            ccs = str(cc)
            if ccs in by_cid and ccs != cid:
                deps.append(ccs)
                logic_deps.append(ccs)
        for tok in (n.get("def_tokens") if isinstance(n.get("def_tokens"), list) else []):
            if isinstance(tok, str) and tok.startswith("h_") and tok in by_cid and tok != cid:
                deps.append(tok)
                logic_deps.append(tok)
        dedup_deps = list(dict.fromkeys(deps))
        dedup_logic = list(dict.fromkeys(logic_deps))
        direct_deps_map[cid] = dedup_deps
        logic_deps_map[cid] = dedup_logic
        for d in dedup_deps:
            downstream_map.setdefault(d, []).append(cid)
        for ld in dedup_logic:
            logic_downstream_map.setdefault(ld, []).append(cid)

    # 三色 DFS 显式环检（即使文件顺序被外部篡改也绝不陷入无限递归）
    dfs_color: dict[str, int] = {c: 0 for c in by_cid}
    has_cycle_nodes: set[str] = set()
    for start_c in sorted(by_cid):
        if dfs_color[start_c] != 0:
            continue
        dfs_color[start_c] = 1
        pstack = [start_c]
        fstack: list[tuple[str, int]] = [(start_c, 0)]
        while fstack:
            u, iv = fstack[-1]
            nbrs = direct_deps_map.get(u, [])
            if iv >= len(nbrs):
                fstack.pop()
                pstack.pop()
                dfs_color[u] = 2
                continue
            fstack[-1] = (u, iv + 1)
            v = nbrs[iv]
            st = dfs_color.get(v, 0)
            if st == 1:
                pos = pstack.index(v)
                cyc = pstack[pos:] + [v]
                has_cycle_nodes.update(cyc)
                errors.append({"code": "DEPENDENCY_CYCLE", "cycle": cyc})
            elif st == 0:
                dfs_color[v] = 1
                pstack.append(v)
                fstack.append((v, 0))

    # 计算无环节点的精确拓扑深度 topo_depth（最长上游前提路径长度）
    topo_depth_map: dict[str, int] = {}

    def _calc_depth(c: str) -> int:
        if c in topo_depth_map:
            return topo_depth_map[c]
        if c in has_cycle_nodes:
            topo_depth_map[c] = -1
            return -1
        ds = [d for d in direct_deps_map.get(c, []) if d not in has_cycle_nodes]
        if not ds:
            topo_depth_map[c] = 0
            return 0
        val = 1 + max(_calc_depth(d) for d in ds)
        topo_depth_map[c] = val
        return val

    for cid in by_cid:
        _calc_depth(cid)
    return direct_deps_map, downstream_map, logic_deps_map, logic_downstream_map, topo_depth_map


def _validate_mutex_and_compute_closures(
    grammar: dict[str, Any],
    by_cid: dict[str, dict[str, Any]],
    direct_deps_map: dict[str, list[str]],
    downstream_map: dict[str, list[str]],
    logic_deps_map: dict[str, list[str]],
    logic_downstream_map: dict[str, list[str]],
    topo_depth_map: dict[str, int],
    errors: list[dict[str, Any]],
) -> tuple[list[dict[str, str]], set[frozenset[str]], dict[str, dict[str, Any]]]:
    """校验互斥前提登记项，计算传递上游闭包与假设锥，核查逻辑根隔离、单向防倒灌与假设角色一致性。"""
    validated_mutex: list[dict[str, str]] = []
    mutex_pair_set: set[frozenset[str]] = set()
    for m_item in grammar.get("mutex_hypotheses") or []:
        if not isinstance(m_item, dict):
            errors.append({"code": "INVALID_MUTEX_HYPOTHESIS_ENTRY", "entry": m_item})
            continue
        ca = str(m_item.get("cid_a") or "").strip()
        cb = str(m_item.get("cid_b") or "").strip()
        reason_zh = str(m_item.get("reason_zh") or "").strip()
        if not ca or not cb or ca == cb or ca not in by_cid or cb not in by_cid:
            errors.append({"code": "UNKNOWN_MUTEX_HYPOTHESIS_CID", "cid_a": ca, "cid_b": cb})
            continue
        if by_cid[ca].get("cat") != "H" or by_cid[cb].get("cat") != "H":
            errors.append({"code": "MUTEX_HYPOTHESIS_REQUIRES_CAT_H", "cid_a": ca, "cid_b": cb})
            continue
        if not reason_zh:
            errors.append({"code": "MUTEX_HYPOTHESIS_MISSING_REASON", "cid_a": ca, "cid_b": cb})
            continue
        mutex_pair_set.add(frozenset({ca, cb}))
        validated_mutex.append({"cid_a": ca, "cid_b": cb, "reason_zh": reason_zh})

    anti_backflow_rules = grammar.get("anti_backflow_rules") or []
    closure: dict[str, dict[str, Any]] = {}
    for cid, node in by_cid.items():
        visited: set[str] = set()
        stack = list(direct_deps_map.get(cid, []))
        while stack:
            cur = stack.pop()
            if cur in visited or cur == cid:
                continue
            visited.add(cur)
            stack.extend(direct_deps_map.get(cur, []))
        logic_visited: set[str] = set()
        logic_stack = list(logic_deps_map.get(cid, []))
        while logic_stack:
            cur_l = logic_stack.pop()
            if cur_l in logic_visited or cur_l == cid:
                continue
            logic_visited.add(cur_l)
            logic_stack.extend(logic_deps_map.get(cur_l, []))
        hyps = sorted(
            u for u in (visited | ({cid} if node.get("cat") == "H" else set()))
            if by_cid.get(u, {}).get("cat") == "H"
        )
        unspec: list[str] = []
        for u in sorted(visited | {cid}):
            u_unspec = by_cid.get(u, {}).get("unspecified")
            for item in (u_unspec if isinstance(u_unspec, list) else []):
                s = str(item).strip()
                if s and s not in unspec:
                    unspec.append(s)
        is_lroot = _is_logic_root_node(node)
        closure[cid] = {
            "topo_depth": topo_depth_map.get(cid, 0),
            "direct_deps": direct_deps_map.get(cid, []),
            "logic_deps": logic_deps_map.get(cid, []),
            "upstream_cids": sorted(visited),
            "logic_upstream_cids": sorted(logic_visited),
            "downstream_cids": sorted(dict.fromkeys(downstream_map.get(cid, []))),
            "logic_downstream_cids": sorted(dict.fromkeys(logic_downstream_map.get(cid, []))),
            "inherited_hypotheses": hyps,
            "inherited_unspecified": sorted(unspec),
            "is_logic_root": is_lroot,
            "has_open_ports": bool(unspec) or ("未闭合" in str(node.get("name_zh") or "")) or ("待定" in str(node.get("name_zh") or "")),
        }

        # 1. 逻辑根扇区严禁依赖非逻辑根概念或任何 H 假设
        if is_lroot:
            if hyps:
                errors.append({"code": "HYPOTHESIS_FORBIDDEN_IN_LOGIC_ROOT", "cid": cid, "hyps": hyps})
            non_root_ups = [u for u in sorted(visited) if not _is_logic_root_node(by_cid[u])]
            if non_root_ups:
                errors.append({
                    "code": "LOGIC_ROOT_NON_LOGIC_DEPENDENCY",
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "non_root_deps": non_root_ups,
                })

        # 2. 纯数学核心 4 扇区零经验假设锥硬校验与四环三级单向防倒灌规则核验
        raw_facets = [str(f) for f in (node.get("facets") or [])]
        primary_facet = raw_facets[0] if raw_facets else ""
        secondary_facets = set(raw_facets[1:])
        node_cat = str(node.get("cat") or "")
        if primary_facet in PURE_MATH_CORE_FACETS and hyps:
            errors.append({
                "code": "HYPOTHESIS_FORBIDDEN_IN_PURE_MATH",
                "cid": cid,
                "name_zh": node.get("name_zh", ""),
                "primary_facet": primary_facet,
                "hyps": hyps,
            })
        for rule in anti_backflow_rules:
            if not isinstance(rule, dict):
                continue
            rule_id = str(rule.get("id") or rule.get("rule_id") or "").strip()
            src_cats = set(rule.get("source_cats") or [])
            src_facets = set(rule.get("source_facets") or [])
            forb_facets = set(rule.get("forbidden_upstream_facets") or [])
            if src_cats and node_cat not in src_cats:
                continue
            if src_facets and primary_facet not in src_facets:
                continue
            self_forb = sorted(secondary_facets & forb_facets)
            if self_forb:
                errors.append({
                    "code": "ANTI_BACKFLOW_VIOLATION",
                    "rule_id": rule_id,
                    "cid": cid,
                    "name_zh": node.get("name_zh", ""),
                    "upstream_cid": cid,
                    "upstream_name": node.get("name_zh", ""),
                    "forbidden_facets": self_forb,
                    "reason_zh": str(rule.get("reason_zh") or ""),
                })
            for up_c in sorted(visited):
                up_facets = set(by_cid[up_c].get("facets") or [])
                hit_forb = sorted(up_facets & forb_facets)
                if hit_forb:
                    errors.append({
                        "code": "ANTI_BACKFLOW_VIOLATION",
                        "rule_id": rule_id,
                        "cid": cid,
                        "name_zh": node.get("name_zh", ""),
                        "upstream_cid": up_c,
                        "upstream_name": by_cid[up_c].get("name_zh", ""),
                        "forbidden_facets": hit_forb,
                        "reason_zh": str(rule.get("reason_zh") or ""),
                    })

        # 4. 单链假设锥零自相矛盾核验（拦截触发爆炸原理的互斥假设同链共现）
        m_conflicts = find_mutex_conflicts(hyps, grammar)
        for mc in m_conflicts:
            errors.append({
                "code": "CHAIN_HYPOTHESIS_CONTRADICTION",
                "cid": cid,
                "name_zh": node.get("name_zh", ""),
                "cid_a": mc["cid_a"],
                "cid_b": mc["cid_b"],
                "reason_zh": mc["reason_zh"],
            })

        # 5. 校验声明式 lean_sig 引用的 Hyp_<cid> 假设结构体与词表直接/传递假设闭包一致
        raw_sig = node.get("lean_sig")
        if isinstance(raw_sig, dict) and node_cat in ("T", "H"):
            sig_blob = "\n".join([
                *(str(b.get("type") or "") for b in (raw_sig.get("binders") or []) if isinstance(b, dict)),
                *(str(f.get("type") or "") for f in (raw_sig.get("fields") or []) if isinstance(f, dict)),
                str(raw_sig.get("result_type") or ""),
                str(raw_sig.get("body") or ""),
            ])
            sig_hyps = set(_LEAN_HYP_REF_RE.findall(sig_blob))
            if node_cat == "T":
                direct_h_conds = {
                    str(c) for c in (node.get("conditions") or [])
                    if by_cid.get(str(c), {}).get("cat") == "H"
                }
                if sig_hyps != direct_h_conds:
                    errors.append({
                        "code": "THEOREM_HYPOTHESIS_ROLE_MISMATCH",
                        "cid": cid,
                        "name_zh": node.get("name_zh", ""),
                        "expected_hyp_cids": sorted(direct_h_conds),
                        "actual_lean_sig_hyps": sorted(sig_hyps),
                    })
            elif node_cat == "H":
                upstream_hyps = {h for h in hyps if h != cid}
                if not sig_hyps.issubset(upstream_hyps):
                    errors.append({
                        "code": "THEOREM_HYPOTHESIS_ROLE_MISMATCH",
                        "cid": cid,
                        "name_zh": node.get("name_zh", ""),
                        "expected_upstream_hyps": sorted(upstream_hyps),
                        "actual_lean_sig_hyps": sorted(sig_hyps),
                    })
    return validated_mutex, mutex_pair_set, closure


def _validate_epistemic_gaps_and_non_entailments(
    grammar: dict[str, Any],
    by_cid: dict[str, dict[str, Any]],
    closure: dict[str, dict[str, Any]],
    validated_mutex: list[dict[str, str]],
    mutex_pair_set: set[frozenset[str]],
    errors: list[dict[str, Any]],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """校验认识论不完备断口与已证数学非蕴涵登记项的外键完整性及与互斥前提、连通路径的分离边界。"""
    def _pair_conflicts_mutex(fc: str, tc: str) -> bool:
        if frozenset({fc, tc}) in mutex_pair_set:
            return True
        joint_hyps = set(closure.get(fc, {}).get("inherited_hypotheses") or ()) | set(
            closure.get(tc, {}).get("inherited_hypotheses") or ()
        )
        return any(m["cid_a"] in joint_hyps and m["cid_b"] in joint_hyps for m in validated_mutex)

    validated_gaps: list[dict[str, str]] = []
    gap_pair_set: set[frozenset[str]] = set()
    for g_item in grammar.get("epistemic_gaps") or []:
        if not isinstance(g_item, dict):
            errors.append({"code": "INVALID_EPISTEMIC_GAP_ENTRY", "entry": g_item})
            continue
        fc = str(g_item.get("from_cid") or "").strip()
        tc = str(g_item.get("to_cid") or "").strip()
        title_zh = str(g_item.get("title_zh") or "").strip()
        missing_zh = str(g_item.get("missing_bridge_zh") or "").strip()
        alt_cid = str(g_item.get("alternative_cid") or "").strip()
        if not fc or not tc or fc == tc or fc not in by_cid or tc not in by_cid:
            errors.append({"code": "UNKNOWN_EPISTEMIC_GAP_CID", "from_cid": fc, "to_cid": tc})
            continue
        if alt_cid and alt_cid not in by_cid:
            errors.append({"code": "UNKNOWN_EPISTEMIC_GAP_ALTERNATIVE_CID", "alternative_cid": alt_cid})
            continue
        if alt_cid and alt_cid in (fc, tc):
            errors.append({
                "code": "EPISTEMIC_GAP_SELF_ALTERNATIVE",
                "from_cid": fc,
                "to_cid": tc,
                "alternative_cid": alt_cid,
            })
            continue
        if not title_zh or not missing_zh:
            errors.append({"code": "EPISTEMIC_GAP_MISSING_DESC", "from_cid": fc, "to_cid": tc})
            continue
        if _pair_conflicts_mutex(fc, tc):
            errors.append({"code": "EPISTEMIC_GAP_CONFLATED_WITH_MUTEX", "from_cid": fc, "to_cid": tc})
            continue
        tc_logic_up = closure.get(tc, {}).get("logic_upstream_cids", closure.get(tc, {}).get("upstream_cids") or [])
        fc_logic_up = closure.get(fc, {}).get("logic_upstream_cids", closure.get(fc, {}).get("upstream_cids") or [])
        if fc in (tc_logic_up or []) or tc in (fc_logic_up or []):
            errors.append({"code": "EPISTEMIC_GAP_ALREADY_CONNECTED", "from_cid": fc, "to_cid": tc})
            continue
        gap_pair_set.add(frozenset({fc, tc}))
        validated_gaps.append({
            "from_cid": fc,
            "to_cid": tc,
            "title_zh": title_zh,
            "missing_bridge_zh": missing_zh,
            "alternative_cid": alt_cid,
        })

    validated_non_entailments: list[dict[str, str]] = []
    for ne_item in grammar.get("proven_non_entailments") or []:
        if not isinstance(ne_item, dict):
            errors.append({"code": "INVALID_PROVEN_NON_ENTAILMENT_ENTRY", "entry": ne_item})
            continue
        fc = str(ne_item.get("from_cid") or "").strip()
        tc = str(ne_item.get("to_cid") or "").strip()
        title_zh = str(ne_item.get("title_zh") or "").strip()
        missing_zh = str(ne_item.get("missing_bridge_zh") or "").strip()
        alt_cid = str(ne_item.get("alternative_cid") or "").strip()
        if not fc or not tc or fc == tc or fc not in by_cid or tc not in by_cid:
            errors.append({"code": "UNKNOWN_PROVEN_NON_ENTAILMENT_CID", "from_cid": fc, "to_cid": tc})
            continue
        if alt_cid and alt_cid not in by_cid:
            errors.append({"code": "UNKNOWN_PROVEN_NON_ENTAILMENT_ALTERNATIVE_CID", "alternative_cid": alt_cid})
            continue
        if alt_cid and alt_cid in (fc, tc):
            errors.append({
                "code": "PROVEN_NON_ENTAILMENT_SELF_ALTERNATIVE",
                "from_cid": fc,
                "to_cid": tc,
                "alternative_cid": alt_cid,
                "detail": "已证数学非蕴涵的替代证书链 alternative_cid 严禁与自身起点或终点重合",
            })
            continue
        if not title_zh or not missing_zh:
            errors.append({"code": "PROVEN_NON_ENTAILMENT_MISSING_DESC", "from_cid": fc, "to_cid": tc})
            continue
        pair_key = frozenset({fc, tc})
        if _pair_conflicts_mutex(fc, tc):
            errors.append({"code": "PROVEN_NON_ENTAILMENT_CONFLATED_WITH_MUTEX", "from_cid": fc, "to_cid": tc})
            continue
        if pair_key in gap_pair_set:
            errors.append({"code": "PROVEN_NON_ENTAILMENT_OVERLAPS_GAP", "from_cid": fc, "to_cid": tc})
            continue
        tc_ne_logic_up = closure.get(tc, {}).get("logic_upstream_cids", closure.get(tc, {}).get("upstream_cids") or [])
        if fc in (tc_ne_logic_up or []):
            errors.append({"code": "PROVEN_NON_ENTAILMENT_ALREADY_CONNECTED", "from_cid": fc, "to_cid": tc})
            continue
        validated_non_entailments.append({
            "from_cid": fc,
            "to_cid": tc,
            "title_zh": title_zh,
            "missing_bridge_zh": missing_zh,
            "alternative_cid": alt_cid,
        })
    return validated_gaps, validated_non_entailments


def _validate_g1_tokens_and_core_ref_deps(
    nodes: list[dict[str, Any]],
    grammar: dict[str, Any],
    by_cid: dict[str, dict[str, Any]],
    closure: dict[str, dict[str, Any]],
    errors: list[dict[str, Any]],
) -> None:
    """校验语法核心词元零冗余、零假设名称泄露及 lean_sig.core_refs 基础概念依赖完备性。"""
    used_g1_tokens: set[str] = set()
    for node in nodes:
        for tk in (node.get("def_tokens") if isinstance(node.get("def_tokens"), list) else []):
            if isinstance(tk, str) and tk.startswith("g1:"):
                used_g1_tokens.add(tk[3:])
    hyp_leaked_stems: dict[str, str] = {}
    for hcid, hnode in by_cid.items():
        if hnode.get("cat") == "H":
            hname = str(hnode.get("name_zh") or "").strip()
            if hname:
                hyp_leaked_stems[hname] = hcid
                if hname.endswith("假设") and len(hname) > 2:
                    hyp_leaked_stems[hname[:-2]] = hcid
    for g1_tok in (grammar.get("g1_logic_tokens") or []):
        tok_s = str(g1_tok)
        if tok_s in hyp_leaked_stems:
            errors.append({
                "code": "G1_HYPOTHESIS_NAME_LEAK",
                "token": tok_s,
                "hypothesis_cid": hyp_leaked_stems[tok_s],
            })
        if tok_s not in used_g1_tokens:
            errors.append({
                "code": "UNUSED_G1_LOGIC_TOKEN",
                "token": tok_s,
            })

    # 校验 lean_sig.core_refs 引用的基础定义符号须已进入该词条的上游依赖闭包
    defining_sym_to_cids: dict[str, list[str]] = {}
    core_def_head_re = re.compile(r"^(CaeAxioms\.Core\.[A-Za-z_][A-Za-z0-9_]*)(?:\s|$)")
    for dcid, dnode in by_cid.items():
        if dnode.get("cat") not in ("P", "D"):
            continue
        dsig = dnode.get("lean_sig")
        if not isinstance(dsig, dict) or dsig.get("kind") != "abbrev":
            continue
        m_head = core_def_head_re.match(str(dsig.get("body") or "").strip())
        if m_head:
            sym = m_head.group(1)
            defining_sym_to_cids.setdefault(sym, []).append(dcid)
    # 仅保留唯一对应单个定义概念的 Core 基础符号，外加组合载体 OrderedIntegralDomain -> [IntegralDomain, OrderedValueDomain]
    unique_core_def_map: dict[str, list[str]] = {
        sym: cids for sym, cids in defining_sym_to_cids.items() if len(cids) == 1
    }
    if "CaeAxioms.Core.IntegralDomain" in unique_core_def_map and "CaeAxioms.Core.OrderedValueDomain" in unique_core_def_map:
        unique_core_def_map["CaeAxioms.Core.OrderedIntegralDomain"] = (
            unique_core_def_map["CaeAxioms.Core.IntegralDomain"]
            + unique_core_def_map["CaeAxioms.Core.OrderedValueDomain"]
        )
    for ncid, nnode in by_cid.items():
        nsig = nnode.get("lean_sig")
        if not isinstance(nsig, dict):
            continue
        up_with_self = set(closure.get(ncid, {}).get("upstream_cids") or ()) | {ncid}
        for cref in (nsig.get("core_refs") if isinstance(nsig.get("core_refs"), list) else []):
            req_cids = unique_core_def_map.get(str(cref))
            if not req_cids:
                continue
            for rc in req_cids:
                if rc not in up_with_self:
                    errors.append({
                        "code": "LEAN_CORE_CONCEPT_DEP_MISSING",
                        "cid": ncid,
                        "name_zh": nnode.get("name_zh", ""),
                        "core_ref": str(cref),
                        "required_cid": rc,
                        "required_name": by_cid[rc].get("name_zh", ""),
                    })


def verify_lexicon(lexicon_dir: Path) -> dict[str, Any]:
    """完整核验无层号三维公理图词表：结构摘要、严格单向无环拓扑深、根逻辑零算术载体、全词类防倒灌、单链零互斥爆炸、认识论断口与已证非蕴涵分离、封闭切分与多义消歧。"""
    try:
        grammar = load_grammar_core(lexicon_dir)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "concept_count": 0,
            "active_count": 0,
            "max_topo_depth": 0,
            "polysemy_terms": [],
            "errors": [{"code": "INVALID_GRAMMAR_CORE", "path": str(lexicon_dir / "grammar_core.json"), "detail": str(exc)}],
            "grammar": {},
            "nodes": [],
            "by_cid": {},
            "surface_index": {},
            "closure": {},
            "mutex_hypotheses": [],
            "epistemic_gaps": [],
            "proven_non_entailments": [],
        }
    try:
        nodes = load_concepts_raw(lexicon_dir)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "concept_count": 0,
            "active_count": 0,
            "max_topo_depth": 0,
            "polysemy_terms": [],
            "errors": [{"code": "INVALID_CONCEPTS_JSONL", "path": str(lexicon_dir / "concepts.jsonl"), "detail": str(exc)}],
            "grammar": grammar,
            "nodes": [],
            "by_cid": {},
            "surface_index": {},
            "closure": {},
            "mutex_hypotheses": [],
            "epistemic_gaps": [],
            "proven_non_entailments": [],
        }
    errors: list[dict[str, Any]] = []
    _scan_grammar_banned_terms(grammar, errors)
    by_cid, order_idx = _validate_nodes_schema_and_cid(nodes, errors)
    _validate_nodes_semantics_and_defs(nodes, grammar, by_cid, order_idx, errors)
    surface_index, polysemy = _build_surface_index_and_polysemy(nodes, by_cid, errors)
    (
        direct_deps_map,
        downstream_map,
        logic_deps_map,
        logic_downstream_map,
        topo_depth_map,
    ) = _build_dep_graph_and_topo_depths(by_cid, errors)
    validated_mutex, mutex_pair_set, closure = _validate_mutex_and_compute_closures(
        grammar,
        by_cid,
        direct_deps_map,
        downstream_map,
        logic_deps_map,
        logic_downstream_map,
        topo_depth_map,
        errors,
    )
    validated_gaps, validated_non_entailments = _validate_epistemic_gaps_and_non_entailments(
        grammar, by_cid, closure, validated_mutex, mutex_pair_set, errors
    )
    _validate_g1_tokens_and_core_ref_deps(nodes, grammar, by_cid, closure, errors)
    active_depths = [
        int(closure[c]["topo_depth"])
        for c in by_cid
        if int(closure[c]["topo_depth"]) >= 0
    ]
    return {
        "ok": len(errors) == 0,
        "concept_count": len(nodes),
        "active_count": len(nodes),
        "max_topo_depth": max(active_depths, default=0),
        "polysemy_terms": sorted(polysemy.keys()),
        "errors": errors,
        "grammar": grammar,
        "nodes": nodes,
        "by_cid": by_cid,
        "surface_index": surface_index,
        "closure": closure,
        "mutex_hypotheses": validated_mutex,
        "epistemic_gaps": validated_gaps,
        "proven_non_entailments": validated_non_entailments,
    }


def analyze_pair_paths(
    state: dict[str, Any],
    start_cid: str,
    end_cid: str,
    *,
    max_paths: int = 24,
) -> dict[str, Any]:
    """给定起点与终点，仅沿逻辑前提边枚举无矛盾单向有向路径，并基于上游锥严格区分认识论不完备断口、有向已证非蕴涵与触发爆炸原理的互斥冲突。"""
    by_cid: dict[str, dict[str, Any]] = state.get("by_cid") or {}
    closure: dict[str, dict[str, Any]] = state.get("closure") or {}
    grammar: dict[str, Any] = state.get("grammar") or {}
    if start_cid not in by_cid or end_cid not in by_cid:
        return {
            "ok": False,
            "error": "UNKNOWN_ENDPOINT_CID",
            "consistent_paths": [],
            "epistemic_gaps": [],
            "proven_non_entailments": [],
            "conflicts": [],
        }

    joint_hyps = set(expand_hypothesis_cone([start_cid, end_cid], closure, by_cid))
    joint_conflicts = find_mutex_conflicts(joint_hyps, grammar)

    def _logic_down(c: str) -> list[str]:
        cl_c = closure.get(c) or {}
        if "logic_downstream_cids" in cl_c:
            return list(cl_c.get("logic_downstream_cids") or [])
        return list(cl_c.get("downstream_cids") or [])

    def _logic_up(c: str) -> set[str]:
        cl_c = closure.get(c) or {}
        if "logic_upstream_cids" in cl_c:
            return set(cl_c.get("logic_upstream_cids") or [])
        return set(cl_c.get("upstream_cids") or [])

    def _enum_logic_paths(src: str, dst: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        ok_paths: list[dict[str, Any]] = []
        bad_paths: list[dict[str, Any]] = []
        if src == dst:
            p_hyps = set(expand_hypothesis_cone([src], closure, by_cid))
            p_conf = find_mutex_conflicts(p_hyps, grammar)
            rec = {
                "nodes": [src],
                "depths": [int((closure.get(src) or {}).get("topo_depth", 0))],
                "hypotheses": sorted(p_hyps),
                "conflicts": p_conf,
            }
            if p_conf:
                bad_paths.append(rec)
            else:
                ok_paths.append(rec)
            return ok_paths, bad_paths
        dst_depth = int((closure.get(dst) or {}).get("topo_depth", 0))
        dst_up = _logic_up(dst) | {dst}
        if src not in dst_up:
            return ok_paths, bad_paths
        stack: list[tuple[str, list[str]]] = [(src, [src])]
        while stack and (len(ok_paths) + len(bad_paths)) < max_paths:
            cur, path = stack.pop()
            if cur == dst:
                p_hyps = set(expand_hypothesis_cone(path, closure, by_cid))
                p_conf = find_mutex_conflicts(p_hyps, grammar)
                rec = {
                    "nodes": path,
                    "depths": [int(closure[c]["topo_depth"]) for c in path],
                    "hypotheses": sorted(p_hyps),
                    "conflicts": p_conf,
                }
                if p_conf:
                    bad_paths.append(rec)
                else:
                    ok_paths.append(rec)
                continue
            for nxt in reversed(_logic_down(cur)):
                if nxt in dst_up and nxt not in path:
                    if nxt == dst or int((closure.get(nxt) or {}).get("topo_depth", 0)) < dst_depth:
                        stack.append((nxt, path + [nxt]))
        return ok_paths, bad_paths

    consistent_paths, conflicting_paths = _enum_logic_paths(start_cid, end_cid)
    reverse_ok_paths = [] if start_cid == end_cid else _enum_logic_paths(end_cid, start_cid)[0]

    # 基于逻辑上游前提锥 logic_up(x) = logic_upstream(x) ∪ {x} 匹配认识论断口（对称）与已证非蕴涵（严格有向 from -> to）
    start_up = _logic_up(start_cid) | {start_cid}
    end_up = _logic_up(end_cid) | {end_cid}
    direct_gaps: list[dict[str, str]] = []
    related_gaps: list[dict[str, str]] = []
    if start_cid != end_cid:
        for g in state.get("epistemic_gaps") or []:
            fc, tc = g["from_cid"], g["to_cid"]
            if (fc == start_cid and tc == end_cid) or (fc == end_cid and tc == start_cid):
                direct_gaps.append(g)
                related_gaps.append(g)
            elif (
                (fc in start_up and tc in end_up and tc not in start_up and fc not in end_up)
                or (tc in start_up and fc in end_up and fc not in start_up and tc not in end_up)
            ):
                related_gaps.append(g)

    direct_non_ent: list[dict[str, str]] = []
    related_non_ent: list[dict[str, str]] = []
    reverse_non_ent: list[dict[str, str]] = []
    if start_cid != end_cid:
        for ne in state.get("proven_non_entailments") or []:
            fc, tc = ne["from_cid"], ne["to_cid"]
            if fc == start_cid and tc == end_cid:
                direct_non_ent.append(ne)
                related_non_ent.append(ne)
            elif fc in start_up and tc in end_up and tc not in start_up and fc not in end_up:
                related_non_ent.append(ne)
            elif (fc == end_cid and tc == start_cid) or (
                fc in end_up and tc in start_up and tc not in end_up and fc not in start_up
            ):
                reverse_non_ent.append(ne)

    if joint_conflicts or conflicting_paths:
        status = "CONTRADICTION_EXPLOSION"
    elif direct_gaps:
        status = "EPISTEMIC_INCOMPLETENESS_GAP"
    elif direct_non_ent:
        status = "PROVEN_NON_ENTAILMENT"
    elif consistent_paths:
        status = "CONSISTENT_MULTI_PATH"
    else:
        status = "UNPROVEN_NO_GRAPH_PATH"

    return {
        "ok": True,
        "status": status,
        "start_cid": start_cid,
        "end_cid": end_cid,
        "consistent_paths": consistent_paths,
        "conflicting_paths": conflicting_paths,
        "reverse_paths": reverse_ok_paths,
        "joint_conflicts": joint_conflicts,
        "direct_epistemic_gaps": direct_gaps,
        "related_gaps": related_gaps,
        "epistemic_gaps": related_gaps,
        "direct_non_entailments": direct_non_ent,
        "related_non_entailments": related_non_ent,
        "proven_non_entailments": related_non_ent,
        "reverse_non_entailments": reverse_non_ent,
    }


query_relation = analyze_pair_paths

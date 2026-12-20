# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""十分册机制案例库单源编译、Schema v2 结构核验、隐私脱敏检查、专栏外键与参考手册符号核对模块。"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.axioms import lean_registry, lexicon_core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]
    import lean_registry  # type: ignore[no-redef]
    import lexicon_core  # type: ignore[no-redef]

_extract_lean_struct_fields = lean_registry._extract_lean_struct_fields
extract_lean_public_decls = lean_registry.extract_lean_public_decls
extract_lean_public_theorems = lean_registry.extract_lean_public_theorems
VALID_ACTIVE_FACETS = lexicon_core.VALID_ACTIVE_FACETS
VALID_CASE_KINDS = lexicon_core.VALID_CASE_KINDS
VALID_COUNTERMODEL_SCOPES = lexicon_core.VALID_COUNTERMODEL_SCOPES
VALID_ERRATUM_KINDS = lexicon_core.VALID_ERRATUM_KINDS
VALID_FAILURE_LOCI = lexicon_core.VALID_FAILURE_LOCI
VALID_MECHANISM_PACKS = lexicon_core.VALID_MECHANISM_PACKS
VALID_RESOLUTION_AXES = lexicon_core.VALID_RESOLUTION_AXES
VALID_THROUGHLINES = lexicon_core.VALID_THROUGHLINES
VALID_VERIFICATION_STATUSES = lexicon_core.VALID_VERIFICATION_STATUSES
_ANCHOR_BANNED_TERMS = lexicon_core._ANCHOR_BANNED_TERMS
_CASE_ID_RE = lexicon_core._CASE_ID_RE
_CLAIM_STRIP_PUNCT_RE = lexicon_core._CLAIM_STRIP_PUNCT_RE
_HTTP_URI_RE = lexicon_core._HTTP_URI_RE
_L0_CONCRETE_CLAIM_RE = lexicon_core._L0_CONCRETE_CLAIM_RE
_LOCAL_CASE_ID_RE = lexicon_core._LOCAL_CASE_ID_RE
_UPSTREAM_ABS_PATH_RE = lexicon_core._UPSTREAM_ABS_PATH_RE
_UPSTREAM_BATCH_ID_RE = lexicon_core._UPSTREAM_BATCH_ID_RE
_UPSTREAM_COMMIT_RE = lexicon_core._UPSTREAM_COMMIT_RE
_UPSTREAM_LINE_CITE_RE = lexicon_core._UPSTREAM_LINE_CITE_RE
_WHITELISTED_PUBLIC_FILES = lexicon_core._WHITELISTED_PUBLIC_FILES
_detect_upstream_l3_pollution = lexicon_core._detect_upstream_l3_pollution
_is_logic_root_node = lexicon_core._is_logic_root_node
_normalize_scan_text = lexicon_core._normalize_scan_text
find_mutex_conflicts = lexicon_core.find_mutex_conflicts
verify_lexicon = lexicon_core.verify_lexicon

_REDACTION_DRIVE_URL_RE = re.compile(r"drive\.google\.com|docs\.google\.com", re.I)
_REDACTION_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@(?!(?:example\.org|example\.com|localhost)\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
_REDACTION_SECRET_RE = re.compile(
    r"(?:-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}\b|\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b)"
)
_COLUMN_SCALAR_KEYS = frozenset({"article_id", "title", "verification_status"})
_COLUMN_LIST_KEYS = frozenset({"mechanisms", "facets", "throughlines", "concept_cids", "case_ids", "lean_theorems"})
_COLUMN_ALLOWED_KEYS = _COLUMN_SCALAR_KEYS | _COLUMN_LIST_KEYS
_COLUMN_BODY_LEAN_RE = re.compile(r"\bCaeAxioms\.(?:Core|Generated|Witnesses)\.[A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)?")
_COLUMN_BODY_CASE_RE = re.compile(r"\bCAE-AX-\d{4}\b")
_COLUMN_MALFORMED_CASE_RE = re.compile(r"\bCAE-[A-Za-z0-9]+-[A-Za-z0-9]+\b")
_REF_BACKTICK_SPAN_RE = re.compile(r"`([^`\n]+)`")
_REF_SINGLE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_REF_ALL_CAPS_RE = re.compile(r"^[A-Z][A-Z0-9_]+$")
_REF_CID_RE = re.compile(r"^h_[0-9a-f]{12}$")
_REF_PASCAL_LEAN_RE = re.compile(r"^(?:Is[A-Z][A-Za-z0-9]*|[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*)$")
_REF_CAMEL_LEAN_RE = re.compile(r"^[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*$")
_REF_ALLOWED_NON_LEAN_IDENTS: frozenset[str] = (
    VALID_ACTIVE_FACETS
    | VALID_THROUGHLINES
    | VALID_CASE_KINDS
    | VALID_COUNTERMODEL_SCOPES
    | VALID_FAILURE_LOCI
    | VALID_RESOLUTION_AXES
    | VALID_ERRATUM_KINDS
    | VALID_MECHANISM_PACKS
    | VALID_VERIFICATION_STATUSES
    | frozenset({
        "epistemic_gaps",
        "proven_non_entailments",
        "mutex_hypotheses",
        "anti_backflow_rules",
        "cae_grammar_core_v2",
        "typed_sequent_dag_ir_v1",
        "sequent_faithfulness_packet_v1",
        "pure_math_anti_backflow",
        "stat_thermo_anti_backflow",
        "rational_mech_anti_backflow",
        "anti_backflow",
        "logic_root",
        "logic_root_only",
        "pure_math_only",
        "allowed_hypotheses",
        "declared_finite_model",
        "facets_catalog",
        "throughlines_catalog",
        "logic_root_facet",
        "sector_index",
        "track_index",
        "source_cats",
        "source_facets",
        "forbidden_upstream_facets",
        "reason_zh",
        "from_cid",
        "to_cid",
        "title_zh",
        "missing_bridge_zh",
        "alternative_cid",
        "cid_a",
        "cid_b",
        "name_zh",
        "def_zh",
        "bound_vars",
        "lean_binding",
        "rejection_reason",
        "lean_sig",
        "topo_depth",
        "core_refs",
        "non_sequitur",
        "concept_cids",
        "case_id",
        "lean_theorems",
        "missing_premises",
        "depends_on_cases",
        "mechanism_pack",
        "countermodel_scope",
        "failure_locus",
        "resolution_axis",
        "verification_status",
        "erratum_kind",
        "article_id",
        "claimed_premises",
        "target_step_id",
        "open_premise",
        "standard_sig",
        "object_proof",
        "builtin_lean_theorem",
        "facets",
        "throughlines",
        "cid",
        "seed_key",
        "params",
        "conditions",
        "unspecified",
        "def_tokens",
        "gclass",
        "cat",
        "Int",
        "Nat",
        "Bool",
        "Prop",
        "Type",
        "G1",
        "G2",
        "G3",
        "G4",
        "G5",
        "P",
        "D",
        "T",
        "H",
        "MMS",
        "DAE",
        "PDE",
        "GR",
        "QM",
        "C0",
        "IR",
        "CLI",
        "JSON",
        "SVG",
        "HTML",
        "YAML",
    })
)


def _load_cases_raw(cases_path: Path) -> list[dict[str, Any]]:
    raw = core.read_bounded_bytes(cases_path, 4 * 1024 * 1024).decode("utf-8-sig")
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            raise ValueError(f"{cases_path.name} 第 {lineno} 行不是 JSON 对象")
        rows.append(obj)
    return rows


def _normalize_claim_key(text: str) -> str:
    """规范化命题自然语言标点与空白，保留数学括号与变量大小写以防误合并不同命题。"""
    return _CLAIM_STRIP_PUNCT_RE.sub("", _normalize_scan_text(text))


def compile_case_packs(packs_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """按机制分册平铺目录 cases/packs/*.jsonl 确定性编译合并全部跨学科机制案例（严禁残留旧层号子目录）。"""
    errors: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    if not packs_dir.is_dir():
        return [], [{"code": "MISSING_CASE_PACKS_DIR", "path": str(packs_dir)}]

    legacy_subdirs = [p for p in sorted(packs_dir.iterdir()) if p.is_dir()]
    if legacy_subdirs:
        errors.append({
            "code": "FORBIDDEN_LEGACY_PACK_LAYER_DIRS",
            "dirs": [p.name for p in legacy_subdirs],
        })

    pack_files = sorted(packs_dir.glob("*.jsonl"), key=lambda p: p.name)
    if not pack_files:
        return [], errors + [{"code": "EMPTY_CASE_PACKS_DIR", "path": str(packs_dir)}]

    for pfile in pack_files:
        expected_pack = re.sub(r"^\d+_", "", pfile.stem)
        if expected_pack not in VALID_MECHANISM_PACKS:
            errors.append({"code": "UNKNOWN_PACK_FILENAME", "path": str(pfile), "pack": expected_pack})
        try:
            prows = _load_cases_raw(pfile)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            errors.append({"code": "INVALID_PACK_JSONL", "path": str(pfile), "detail": str(exc)})
            continue
        for idx, row in enumerate(prows, start=1):
            if "layer" in row:
                errors.append({
                    "code": "FORBIDDEN_LEGACY_CASE_LAYER",
                    "file": pfile.name,
                    "line": idx,
                    "case_id": row.get("case_id", ""),
                })
            if str(row.get("mechanism_pack") or "").strip() != expected_pack:
                errors.append({
                    "code": "PACK_NAME_MISMATCH",
                    "file": pfile.name,
                    "line": idx,
                    "case_id": row.get("case_id", ""),
                    "expected_pack": expected_pack,
                    "actual_pack": row.get("mechanism_pack", ""),
                })
            rows.append(row)

    rows.sort(key=lambda r: str(r.get("case_id") or ""))
    return rows, errors


def render_compiled_cases_jsonl(packs_dir: Path) -> str:
    """将 cases/packs/*.jsonl 机制分册确定性编译为单一紧凑 LF JSONL 文本。"""
    rows, errs = compile_case_packs(packs_dir)
    if errs:
        raise ValueError(f"机制案例分册编译失败: {errs[:3]}")
    return "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n"


def verify_cases(
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path | None = None,
    *,
    include_local: bool = True,
) -> dict[str, Any]:
    """核验公理案例库（Schema v2 五元分类、无层号图原生外键）、Lean 三模块公开定理存在性、单链无自相矛盾、脱敏防污染、两级去重与无环性。"""
    state = verify_lexicon(lexicon_dir)
    if not state["ok"]:
        return {
            "ok": False,
            "case_count": 0,
            "baseline_case_count": 0,
            "local_case_count": 0,
            "by_facet": {},
            "by_throughline": {},
            "by_kind": {},
            "by_pack": {},
            "by_axis": {},
            "errors": [{"code": "LEXICON_INVALID", "errors": state["errors"]}],
            "warnings": [],
            "cases": [],
        }

    if not cases_path.is_file():
        return {
            "ok": False,
            "case_count": 0,
            "baseline_case_count": 0,
            "local_case_count": 0,
            "by_facet": {},
            "by_throughline": {},
            "by_kind": {},
            "by_pack": {},
            "by_axis": {},
            "errors": [{"code": "MISSING_CASES_FILE", "path": str(cases_path)}],
            "warnings": [],
            "cases": [],
        }

    try:
        base_cases = _load_cases_raw(cases_path)
    except (ValueError, OSError) as exc:
        return {
            "ok": False,
            "case_count": 0,
            "baseline_case_count": 0,
            "local_case_count": 0,
            "by_facet": {},
            "by_throughline": {},
            "by_kind": {},
            "by_pack": {},
            "by_axis": {},
            "errors": [{"code": "INVALID_CASES_JSONL", "path": str(cases_path), "detail": str(exc)}],
            "warnings": [],
            "cases": [],
        }

    if not base_cases:
        return {
            "ok": False,
            "case_count": 0,
            "baseline_case_count": 0,
            "local_case_count": 0,
            "by_facet": {},
            "by_throughline": {},
            "by_kind": {},
            "by_pack": {},
            "by_axis": {},
            "errors": [{"code": "EMPTY_CASES_BASELINE", "path": str(cases_path)}],
            "warnings": [],
            "cases": [],
        }

    local_cases: list[dict[str, Any]] = []
    local_path = cases_path.parent / "cases.local.jsonl"
    if include_local and cases_path.name != "cases.local.jsonl" and local_path.is_file():
        try:
            local_cases = _load_cases_raw(local_path)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            return {
                "ok": False,
                "case_count": 0,
                "baseline_case_count": len(base_cases),
                "local_case_count": 0,
                "by_facet": {},
                "by_throughline": {},
                "by_kind": {},
                "by_pack": {},
                "by_axis": {},
                "errors": [{"code": "INVALID_LOCAL_CASES_JSONL", "path": str(local_path), "detail": str(exc)}],
                "warnings": [],
                "cases": [],
            }

    tagged_cases: list[tuple[str, dict[str, Any]]] = (
        [("baseline", r) for r in base_cases] + [("local", r) for r in local_cases]
    )
    cases = [r for _, r in tagged_cases]

    grammar = state["grammar"]
    by_cid: dict[str, dict[str, Any]] = state["by_cid"]
    closure: dict[str, dict[str, Any]] = state["closure"]
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    lean_theorems_set: set[str] | None = None
    if lean_dir is not None:
        core_lean = lean_dir / "CoreSignatures.lean"
        if not core_lean.is_file():
            errors.append({"code": "MISSING_CORE_SIGNATURES", "path": str(core_lean)})
        else:
            try:
                lean_theorems_set = extract_lean_public_theorems(lean_dir)
                extracted_core = {k for k in lean_theorems_set if k.startswith("CaeAxioms.Core.")}
                active_core_facets = lean_registry._active_core_decl_facets()
                for cthm in sorted(extracted_core):
                    if cthm not in active_core_facets:
                        errors.append({"code": "CORE_THEOREM_FACET_UNREGISTERED", "theorem": cthm})
                extracted_witness = {k for k in lean_theorems_set if k.startswith("CaeAxioms.Witnesses.")}
                active_witness_facets = lean_registry._active_witness_decl_facets()
                for wthm in sorted(extracted_witness):
                    if wthm not in active_witness_facets:
                        errors.append({"code": "WITNESS_THEOREM_FACET_UNREGISTERED", "theorem": wthm})
            except (UnicodeDecodeError, OSError, ValueError) as exc:
                errors.append({"code": "INVALID_LEAN_SOURCE", "path": str(lean_dir), "detail": str(exc)})

    by_case_id: dict[str, dict[str, Any]] = {}
    source_by_case_id: dict[str, str] = {}
    by_facet: dict[str, int] = {}
    by_throughline: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    by_pack: dict[str, int] = {}
    by_axis: dict[str, int] = {}
    seen_claim_sigs: dict[tuple[str, str], str] = {}
    seen_tuple_sigs: dict[tuple[str, tuple[str, ...], tuple[str, ...]], str] = {}

    for idx, (source_tag, row) in enumerate(tagged_cases):
        row_schema = row.get("schema")
        if source_tag == "baseline":
            if row_schema != 2:
                errors.append({"code": "INVALID_CASE_SCHEMA", "index": idx, "source": source_tag, "schema": row_schema, "expected": 2})
            if "layer" in row:
                errors.append({"code": "FORBIDDEN_LEGACY_CASE_LAYER", "index": idx, "case_id": row.get("case_id", "")})
        else:
            if row_schema not in (1, 2):
                errors.append({"code": "INVALID_CASE_SCHEMA", "index": idx, "source": source_tag, "schema": row_schema})

        raw_cid = str(row.get("case_id") or "")
        raw_kind = str(row.get("kind") or "")
        case_id = raw_cid.strip()
        kind = raw_kind.strip()

        for fname, rval in (("case_id", raw_cid), ("kind", raw_kind)):
            if rval != rval.strip():
                errors.append({"code": "INVALID_FIELD_WHITESPACE", "case_id": case_id, "field": fname, "value": rval})

        is_dup_id = False
        id_re = _CASE_ID_RE if source_tag == "baseline" else _LOCAL_CASE_ID_RE
        if not id_re.match(case_id):
            errors.append({"code": "INVALID_CASE_ID", "index": idx, "source": source_tag, "case_id": case_id})
        elif case_id in by_case_id:
            is_dup_id = True
            errors.append({"code": "DUPLICATE_CASE_ID", "case_id": case_id, "source": source_tag})
        else:
            by_case_id[case_id] = row
            source_by_case_id[case_id] = source_tag

        if kind not in VALID_CASE_KINDS:
            errors.append({"code": "INVALID_CASE_KIND", "case_id": case_id, "kind": kind})
        elif row_schema == 1 and kind not in ("positive", "counterexample", "fallacy"):
            errors.append({"code": "INVALID_CASE_KIND_FOR_SCHEMA_V1", "case_id": case_id, "kind": kind})
        else:
            by_kind[kind] = by_kind.get(kind, 0) + 1

        if row_schema == 2:
            pack = str(row.get("mechanism_pack") or "").strip()
            if pack not in VALID_MECHANISM_PACKS:
                errors.append({"code": "INVALID_MECHANISM_PACK", "case_id": case_id, "mechanism_pack": pack})
            else:
                by_pack[pack] = by_pack.get(pack, 0) + 1
            vstatus = str(row.get("verification_status") or "").strip()
            if vstatus not in VALID_VERIFICATION_STATUSES:
                errors.append({"code": "INVALID_VERIFICATION_STATUS", "case_id": case_id, "verification_status": vstatus})
            elif source_tag == "baseline" and vstatus != "KERNEL_VERIFIED":
                errors.append({"code": "BASELINE_REQUIRES_KERNEL_VERIFIED", "case_id": case_id, "verification_status": vstatus})

        for field in ("title", "claim", "provenance"):
            val = row.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append({"code": "EMPTY_CASE_FIELD", "case_id": case_id, "field": field})

        missing_premises = row.get("missing_premises")
        repair = row.get("repair")
        if not isinstance(missing_premises, list) or not all(isinstance(x, str) and x.strip() for x in missing_premises):
            errors.append({"code": "INVALID_MISSING_PREMISES", "case_id": case_id})
        elif kind in ("counterexample", "fallacy") and not missing_premises:
            errors.append({"code": "CASE_REQUIRES_MISSING_PREMISES", "case_id": case_id, "kind": kind})

        if not isinstance(repair, str):
            errors.append({"code": "INVALID_CASE_REPAIR", "case_id": case_id})
        elif kind in ("counterexample", "fallacy", "paradox", "carrier_erratum") and not repair.strip():
            errors.append({"code": "CASE_REQUIRES_REPAIR", "case_id": case_id, "kind": kind})

        paradox_texts: list[tuple[str, str]] = []
        if row_schema == 2:
            exclusive_fields: dict[str, tuple[str, ...]] = {
                "counterexample": ("countermodel_scope",),
                "fallacy": ("failure_locus",),
                "paradox": ("paradox_anatomy",),
                "carrier_erratum": ("erratum_kind", "target_truth_impact"),
            }
            for owner_kind, fnames in exclusive_fields.items():
                if kind != owner_kind:
                    for fname in fnames:
                        if fname in row and row.get(fname) is not None:
                            errors.append({
                                "code": "FORBIDDEN_KIND_EXCLUSIVE_FIELD",
                                "case_id": case_id,
                                "kind": kind,
                                "field": fname,
                            })
            if kind == "counterexample":
                cm_scope = str(row.get("countermodel_scope") or "").strip()
                if cm_scope not in VALID_COUNTERMODEL_SCOPES:
                    errors.append({"code": "INVALID_COUNTERMODEL_SCOPE", "case_id": case_id, "countermodel_scope": cm_scope})
            elif kind == "fallacy":
                flocus = str(row.get("failure_locus") or "").strip()
                if flocus not in VALID_FAILURE_LOCI:
                    errors.append({"code": "INVALID_FAILURE_LOCUS", "case_id": case_id, "failure_locus": flocus})
            elif kind == "paradox":
                pa = row.get("paradox_anatomy")
                if not isinstance(pa, dict):
                    errors.append({"code": "MISSING_PARADOX_ANATOMY", "case_id": case_id})
                else:
                    for pkey in ("thesis_a", "thesis_b", "resolution_axis", "thesis_a_valid_under", "thesis_b_valid_under", "resolution"):
                        pval = pa.get(pkey)
                        if not isinstance(pval, str) or not pval.strip():
                            errors.append({"code": "INVALID_PARADOX_FIELD", "case_id": case_id, "field": pkey})
                        else:
                            paradox_texts.append((f"paradox_anatomy.{pkey}", pval))
                    raxis = str(pa.get("resolution_axis") or "").strip()
                    if raxis not in VALID_RESOLUTION_AXES:
                        errors.append({"code": "INVALID_RESOLUTION_AXIS", "case_id": case_id, "resolution_axis": raxis})
                    else:
                        by_axis[raxis] = by_axis.get(raxis, 0) + 1
            elif kind == "carrier_erratum":
                ekind = str(row.get("erratum_kind") or "").strip()
                if ekind not in VALID_ERRATUM_KINDS:
                    errors.append({"code": "INVALID_ERRATUM_KIND", "case_id": case_id, "erratum_kind": ekind})
                if str(row.get("target_truth_impact") or "").strip() != "independent":
                    errors.append({
                        "code": "CARRIER_ERRATUM_MUST_BE_TRUTH_INDEPENDENT",
                        "case_id": case_id,
                        "target_truth_impact": row.get("target_truth_impact"),
                    })

        pollute_fields: list[tuple[str, str]] = [
            ("title", str(row.get("title") or "")),
            ("claim", str(row.get("claim") or "")),
            ("repair", str(row.get("repair") or "")),
            ("provenance", str(row.get("provenance") or "")),
            *paradox_texts,
        ]
        for mp in (missing_premises if isinstance(missing_premises, list) else []):
            pollute_fields.append(("missing_premises", str(mp)))
        for fname, fval in pollute_fields:
            if source_tag == "baseline":
                hits = _detect_upstream_l3_pollution(fval)
                if hits:
                    errors.append({
                        "code": "UPSTREAM_L3_POLLUTION",
                        "case_id": case_id,
                        "source": source_tag,
                        "field": fname,
                        "signals": hits,
                    })
            clean_fval = _normalize_scan_text(fval)
            for bterm in _ANCHOR_BANNED_TERMS:
                if bterm in clean_fval:
                    errors.append({
                        "code": "CASE_BANNED_TERM",
                        "case_id": case_id,
                        "source": source_tag,
                        "field": fname,
                        "term": bterm,
                    })

        concept_cids = row.get("concept_cids")
        case_facets: set[str] = set()
        case_throughlines: set[str] = set()
        case_hyps: set[str] = set()
        all_logic_root = True
        if not isinstance(concept_cids, list) or not concept_cids:
            errors.append({"code": "EMPTY_CONCEPT_CIDS", "case_id": case_id})
            all_logic_root = False
        else:
            for cid in concept_cids:
                cstr = str(cid)
                node = by_cid.get(cstr)
                if node is None:
                    errors.append({"code": "UNKNOWN_CASE_CONCEPT_CID", "case_id": case_id, "cid": cstr})
                    all_logic_root = False
                else:
                    if not _is_logic_root_node(node):
                        all_logic_root = False
                    case_facets.update(node.get("facets") or [])
                    case_throughlines.update(node.get("throughlines") or [])
                    case_hyps.update(closure.get(cstr, {}).get("inherited_hypotheses") or [])

        if all_logic_root and _L0_CONCRETE_CLAIM_RE.search(_normalize_scan_text(str(row.get("claim") or ""))):
            errors.append({"code": "LOGIC_ROOT_CARRIER_POLLUTION", "case_id": case_id, "field": "claim"})

        # 正向案例的单链假设锥严禁触发互斥爆炸冲突
        if kind == "positive":
            for mc in find_mutex_conflicts(case_hyps, grammar):
                errors.append({
                    "code": "CASE_HYPOTHESIS_CONTRADICTION",
                    "case_id": case_id,
                    "cid_a": mc["cid_a"],
                    "cid_b": mc["cid_b"],
                    "reason_zh": mc["reason_zh"],
                })

        for f in sorted(case_facets):
            by_facet[f] = by_facet.get(f, 0) + 1
        for tl in sorted(case_throughlines):
            by_throughline[tl] = by_throughline.get(tl, 0) + 1

        lean_thms = row.get("lean_theorems")
        if not isinstance(lean_thms, list) or not lean_thms or not all(isinstance(t, str) and t.strip() for t in lean_thms):
            errors.append({"code": "EMPTY_CASE_LEAN_THEOREMS", "case_id": case_id})
        else:
            for thm in lean_thms:
                if lean_theorems_set is not None and thm not in lean_theorems_set:
                    errors.append({"code": "UNKNOWN_CASE_LEAN_THEOREM", "case_id": case_id, "theorem": thm})

        deps = row.get("depends_on_cases")
        if not isinstance(deps, list) or not all(isinstance(d, str) and d.strip() for d in deps):
            errors.append({"code": "INVALID_CASE_DEPENDS", "case_id": case_id})

        is_dup_claim = False
        claim_norm = _normalize_claim_key(str(row.get("claim") or ""))
        if claim_norm:
            claim_sig = (kind, claim_norm)
            if claim_sig in seen_claim_sigs:
                is_dup_claim = True
                errors.append({
                    "code": "DUPLICATE_CASE_SIGNATURE",
                    "case_id": case_id,
                    "duplicate_of": seen_claim_sigs[claim_sig],
                    "kind": kind,
                })
            else:
                seen_claim_sigs[claim_sig] = case_id

        if not is_dup_id and not is_dup_claim and isinstance(concept_cids, list) and isinstance(lean_thms, list):
            tuple_sig = (
                kind,
                tuple(sorted(str(x) for x in concept_cids)),
                tuple(sorted(str(x) for x in lean_thms)),
            )
            if tuple_sig in seen_tuple_sigs:
                warnings.append({
                    "code": "DUPLICATE_CASE_TUPLE_WARNING",
                    "case_id": case_id,
                    "shares_signature_with": seen_tuple_sigs[tuple_sig],
                    "kind": kind,
                })
            else:
                seen_tuple_sigs[tuple_sig] = case_id

    adj: dict[str, list[str]] = {}
    for case_id, row in by_case_id.items():
        cur_source = source_by_case_id.get(case_id, "baseline")
        raw_deps = row.get("depends_on_cases")
        deps = [d.strip() for d in raw_deps if isinstance(d, str) and d.strip()] if isinstance(raw_deps, list) else []
        valid_deps: list[str] = []
        for dep_id in deps:
            if dep_id == case_id:
                errors.append({"code": "CASE_SELF_DEPENDENCY", "case_id": case_id})
                continue
            if dep_id not in by_case_id:
                errors.append({"code": "UNKNOWN_DEPENDENCY_CASE", "case_id": case_id, "dep_case_id": dep_id})
                continue
            if cur_source == "baseline" and source_by_case_id.get(dep_id) == "local":
                errors.append({"code": "BASELINE_DEPENDS_ON_LOCAL_CASE", "case_id": case_id, "dep_case_id": dep_id})
            valid_deps.append(dep_id)
        adj[case_id] = valid_deps

    color: dict[str, int] = {cid: 0 for cid in by_case_id}
    reported_cycles: set[tuple[str, ...]] = set()
    for start in sorted(by_case_id.keys()):
        if color[start] != 0:
            continue
        color[start] = 1
        path_stack: list[str] = [start]
        frame_stack: list[tuple[str, int]] = [(start, 0)]
        while frame_stack:
            u, idx_v = frame_stack[-1]
            nbrs = adj.get(u, [])
            if idx_v >= len(nbrs):
                frame_stack.pop()
                path_stack.pop()
                color[u] = 2
                continue
            frame_stack[-1] = (u, idx_v + 1)
            v = nbrs[idx_v]
            st = color.get(v, 0)
            if st == 1:
                pos = path_stack.index(v)
                cyc = tuple(path_stack[pos:] + [v])
                if cyc not in reported_cycles:
                    reported_cycles.add(cyc)
                    errors.append({"code": "CASE_DEPENDENCY_CYCLE", "cycle": list(cyc)})
            elif st == 0:
                color[v] = 1
                path_stack.append(v)
                frame_stack.append((v, 0))

    return {
        "ok": len(errors) == 0,
        "case_count": len(cases),
        "baseline_case_count": len(base_cases),
        "local_case_count": len(local_cases),
        "by_facet": by_facet,
        "by_throughline": by_throughline,
        "by_kind": by_kind,
        "by_pack": by_pack,
        "by_axis": by_axis,
        "errors": errors,
        "warnings": warnings,
        "cases": cases,
    }


def verify_redaction(text: str, denylist_path: Path | None = None) -> list[dict[str, Any]]:
    """对拟公开文本执行内置隐私与污染脱敏检查，并可加载仓外私有脱敏黑名单（JSON）。"""
    hits: list[dict[str, Any]] = []
    norm = _normalize_scan_text(text)
    if _REDACTION_DRIVE_URL_RE.search(norm):
        hits.append({"code": "REDACTION_DRIVE_URL"})
    for m in _REDACTION_EMAIL_RE.finditer(norm):
        hits.append({"code": "REDACTION_EMAIL", "match_len": len(m.group(0))})
    if _REDACTION_SECRET_RE.search(norm):
        hits.append({"code": "REDACTION_SECRET_TOKEN"})
    norm_no_http = _HTTP_URI_RE.sub("", norm)
    norm_no_pub = norm_no_http
    for wf in _WHITELISTED_PUBLIC_FILES:
        norm_no_pub = norm_no_pub.replace(wf, "")
    if _UPSTREAM_ABS_PATH_RE.search(norm_no_http):
        hits.append({"code": "REDACTION_ABSOLUTE_PATH"})
    if _UPSTREAM_LINE_CITE_RE.search(norm_no_pub):
        hits.append({"code": "REDACTION_CODE_LINE_CITATION"})
    if _UPSTREAM_COMMIT_RE.search(norm_no_http):
        hits.append({"code": "REDACTION_GIT_COMMIT"})
    if _UPSTREAM_BATCH_ID_RE.search(norm_no_http):
        hits.append({"code": "REDACTION_BATCH_ID"})

    if denylist_path is not None:
        if not denylist_path.is_file():
            hits.append({"code": "REDACTION_DENYLIST_NOT_FOUND", "path": str(denylist_path)})
        else:
            try:
                dl = json.loads(core.read_bounded_bytes(denylist_path, 512 * 1024).decode("utf-8-sig"))
                if not isinstance(dl, dict):
                    raise ValueError("脱敏黑名单根节点必须为 JSON 对象")
                exact_terms = dl.get("exact_terms") if dl.get("exact_terms") is not None else []
                icase_terms = dl.get("case_insensitive_terms") if dl.get("case_insensitive_terms") is not None else []
                regex_pats = dl.get("regex_patterns") if dl.get("regex_patterns") is not None else []
                if not (isinstance(exact_terms, list) and isinstance(icase_terms, list) and isinstance(regex_pats, list)):
                    raise ValueError("脱敏黑名单字段 exact_terms、case_insensitive_terms 与 regex_patterns 必须为数组")
                for term in exact_terms:
                    t = str(term)
                    if t and t in norm:
                        hits.append({"code": "REDACTION_DENYLIST_EXACT", "term_len": len(t)})
                low = norm.lower()
                for term in icase_terms:
                    t = str(term)
                    if t and t.lower() in low:
                        hits.append({"code": "REDACTION_DENYLIST_ICASE", "term_len": len(t)})
                for idx, pat in enumerate(regex_pats):
                    pstr = str(pat)
                    if pstr and re.search(pstr, norm, re.I):
                        hits.append({"code": "REDACTION_DENYLIST_REGEX", "pattern_index": idx, "pattern_len": len(pstr)})
            except (OSError, UnicodeDecodeError, ValueError, re.error) as exc:
                hits.append({"code": "REDACTION_DENYLIST_INVALID", "path": str(denylist_path), "detail": str(exc)})
    return hits


def _parse_column_frontmatter(raw_text: str) -> tuple[dict[str, Any], str, list[str]]:
    """严格解析专栏 Markdown 头部 YAML 元数据（区分标量键与列表键，拒绝重复键、未知键与类型混写）。"""
    norm = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, norm, ["缺少 YAML 头部起始分隔线 ---"]
    close_idx = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            close_idx = i
            break
    if close_idx < 0:
        return {}, norm, ["YAML 头部缺少结束分隔线 ---"]

    meta: dict[str, Any] = {}
    errs: list[str] = []
    seen_keys: set[str] = set()
    cur_list_key = ""
    for i in range(1, close_idx):
        raw_ln = lines[i]
        st = raw_ln.strip()
        if not st or st.startswith("#"):
            continue
        if st.startswith("- "):
            if not cur_list_key:
                errs.append(f"第 {i + 1} 行出现无归属列表项: {st[:60]}")
                continue
            val = st[2:].strip().strip('"').strip("'")
            if not val:
                errs.append(f"第 {i + 1} 行列表项为空")
            else:
                meta[cur_list_key].append(val)
            continue
        m_kv = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", st)
        if not m_kv:
            errs.append(f"第 {i + 1} 行 YAML 元数据格式无效: {st[:60]}")
            cur_list_key = ""
            continue
        k, v = m_kv.group(1), m_kv.group(2).strip()
        if k not in _COLUMN_ALLOWED_KEYS:
            errs.append(f"第 {i + 1} 行出现未登记专栏元数据键: {k}")
            cur_list_key = ""
            continue
        if k in seen_keys:
            errs.append(f"第 {i + 1} 行重复声明专栏元数据键: {k}")
            cur_list_key = ""
            continue
        seen_keys.add(k)
        if k in _COLUMN_SCALAR_KEYS:
            cur_list_key = ""
            if not v or v.startswith("[") or v.startswith("{"):
                errs.append(f"第 {i + 1} 行标量键 {k} 必须给定非空标量值")
                meta[k] = ""
            else:
                meta[k] = v.strip('"').strip("'")
        else:
            if not v:
                meta[k] = []
                cur_list_key = k
            elif v.startswith("[") and v.endswith("]"):
                inner = v[1:-1].strip()
                meta[k] = [x.strip().strip('"').strip("'") for x in inner.split(",") if x.strip()] if inner else []
                cur_list_key = ""
            else:
                errs.append(f"第 {i + 1} 行列表键 {k} 必须使用 YAML 数组或缩进连字符列表")
                meta[k] = []
                cur_list_key = ""
    body = "\n".join(lines[close_idx + 1:])
    return meta, body, errs


def _case_classification(case: dict[str, Any]) -> str:
    """取分册中的反例作用域、错误位置、佯谬的消解依据或勘误类型。"""
    return (case.get("countermodel_scope") or case.get("failure_locus")
            or (case.get("paradox_anatomy") or {}).get("resolution_axis")
            or case.get("erratum_kind") or "—")


def _split_md_table_row(line: str) -> list[str]:
    """按 Markdown 表格分隔符切分单元格，正确跳过转义 `\\|`、行内代码与数学 `$...$` 中的竖线。"""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    cells: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(s)
    in_code = False
    in_math = False
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            if s[i + 1] == "|":
                buf.append("|")
                i += 2
                continue
            buf.append(ch)
            buf.append(s[i + 1])
            i += 2
            continue
        if ch == "`" and not in_math:
            in_code = not in_code
            buf.append(ch)
            i += 1
            continue
        if ch == "$" and not in_code:
            in_math = not in_math
            buf.append(ch)
            i += 1
            continue
        if ch == "|" and not in_code and not in_math:
            cells.append("".join(buf).strip().strip("`"))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    cells.append("".join(buf).strip().strip("`"))
    return cells


def _check_case_table(
    body: str, file: str, line_offset: int, cases: dict[str, dict[str, Any]],
    seen: set[str], mechanisms: list[str], theorems: set[str],
) -> list[dict[str, Any]]:
    """按案例编号核对专题表格的前三列，正文论证仍须人工回查原定理。"""
    errors = []
    for number, line in enumerate(body.splitlines(), line_offset + 1):
        if not line.lstrip().startswith("|"):
            continue
        cells = _split_md_table_row(line)
        if not cells or not _COLUMN_BODY_CASE_RE.fullmatch(cells[0]):
            continue
        case_id = cells[0]
        case = cases.get(case_id)
        if case is None:
            continue
        location = {"file": file, "line": number, "case_id": case_id}
        if case_id in seen:
            errors.append({"code": "COLUMN_DUPLICATE_CASE_ROW", **location})
        seen.add(case_id)
        if len(cells) != 4 or not cells[3]:
            errors.append({"code": "COLUMN_INVALID_CASE_ROW", **location})
            continue
        if cells[1] != case["kind"]:
            errors.append({"code": "COLUMN_CASE_KIND_MISMATCH", **location, "expected": case["kind"]})
        expected = _case_classification(case)
        if cells[2] != expected:
            errors.append({"code": "COLUMN_CASE_SCOPE_MISMATCH", **location, "expected": expected})
        if case.get("mechanism_pack") not in mechanisms:
            errors.append({"code": "COLUMN_CASE_MECHANISM_MISSING", **location})
        for theorem in sorted(set(case.get("lean_theorems", [])) - theorems):
            errors.append({"code": "COLUMN_CASE_THEOREM_MISSING", **location, "theorem": theorem})
    return errors


def verify_column_articles(
    column_dir: Path,
    lexicon_dir: Path,
    cases_path: Path,
    lean_dir: Path,
    *,
    denylist_path: Path | None = None,
) -> dict[str, Any]:
    """核验公理机器专栏文稿的 YAML 外键绑定、正文引用一致性、层级覆盖、Lean 定理存在性、验证等级、书面语禁用词与双层脱敏合规性。"""
    lex_state = verify_lexicon(lexicon_dir)
    if not lex_state["ok"]:
        return {"ok": False, "article_count": 0, "articles": [], "errors": [{"code": "LEXICON_INVALID"}]}
    case_state = verify_cases(lexicon_dir, cases_path, lean_dir=lean_dir, include_local=False)
    if not case_state["ok"]:
        return {"ok": False, "article_count": 0, "articles": [], "errors": [{"code": "CASES_INVALID"}]}
    if not core.is_safe_local_path(column_dir) or not core.win_fs_path(column_dir).is_dir():
        return {"ok": False, "article_count": 0, "articles": [], "errors": [{"code": "MISSING_COLUMN_DIR", "path": str(column_dir)}]}
    if not core.is_safe_local_path(lean_dir) or not core.win_fs_path(lean_dir).is_dir():
        return {"ok": False, "article_count": 0, "articles": [], "errors": [{"code": "MISSING_LEAN_DIR", "path": str(lean_dir)}]}

    md_files = sorted(column_dir.glob("*.md"))
    if not md_files:
        return {"ok": False, "article_count": 0, "articles": [], "errors": [{"code": "EMPTY_COLUMN_DIR", "path": str(column_dir)}]}

    by_cid = lex_state["by_cid"]
    by_case_id = {str(c.get("case_id") or ""): c for c in case_state["cases"]}
    try:
        lean_theorems = extract_lean_public_theorems(lean_dir)
        lean_all_decls = extract_lean_public_decls(lean_dir)
        lean_struct_fields = _extract_lean_struct_fields(lean_dir)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "article_count": 0,
            "articles": [],
            "errors": [{"code": "INVALID_LEAN_SOURCE", "path": str(lean_dir), "detail": str(exc)}],
        }
    errors: list[dict[str, Any]] = []
    articles_out: list[dict[str, Any]] = []
    seen_article_ids: set[str] = set()
    seen_case_rows: set[str] = set()

    for md in md_files:
        if not core.is_safe_local_path(md):
            errors.append({"code": "COLUMN_UNSAFE_PATH", "file": md.name, "path": str(md)})
            continue
        try:
            raw_text = core.read_bounded_bytes(md, 2 * 1024 * 1024).decode("utf-8-sig")
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            errors.append({"code": "COLUMN_FILE_READ_FAILED", "file": md.name, "detail": str(exc)})
            continue
        meta, body, fm_errs = _parse_column_frontmatter(raw_text)
        for fe in fm_errs:
            errors.append({"code": "COLUMN_FRONTMATTER_ERROR", "file": md.name, "detail": fe})

        aid = str(meta.get("article_id") or "").strip()
        title = str(meta.get("title") or "").strip()
        vstatus = str(meta.get("verification_status") or "").strip()
        if not aid:
            errors.append({"code": "COLUMN_MISSING_ARTICLE_ID", "file": md.name})
        elif aid in seen_article_ids:
            errors.append({"code": "COLUMN_DUPLICATE_ARTICLE_ID", "file": md.name, "article_id": aid})
        else:
            seen_article_ids.add(aid)
        if not title:
            errors.append({"code": "COLUMN_MISSING_TITLE", "file": md.name})
        if vstatus != "KERNEL_VERIFIED":
            errors.append({"code": "COLUMN_REQUIRES_KERNEL_VERIFIED", "file": md.name, "verification_status": vstatus})

        mechanisms = meta.get("mechanisms") if isinstance(meta.get("mechanisms"), list) else []
        facets = meta.get("facets") if isinstance(meta.get("facets"), list) else []
        throughlines = meta.get("throughlines") if isinstance(meta.get("throughlines"), list) else []
        concept_cids = meta.get("concept_cids") if isinstance(meta.get("concept_cids"), list) else []
        case_ids = meta.get("case_ids") if isinstance(meta.get("case_ids"), list) else []
        lean_thms = meta.get("lean_theorems") if isinstance(meta.get("lean_theorems"), list) else []
        facet_set = set(facets)
        case_id_set = set(case_ids)
        lean_thm_set = set(lean_thms)

        if not mechanisms or not all(m in VALID_MECHANISM_PACKS for m in mechanisms):
            errors.append({"code": "COLUMN_INVALID_MECHANISMS", "file": md.name, "mechanisms": mechanisms})
        if not facets or not all(f in VALID_ACTIVE_FACETS for f in facets):
            errors.append({"code": "COLUMN_INVALID_FACETS", "file": md.name, "facets": facets})
        if not throughlines or not all(t in VALID_THROUGHLINES for t in throughlines):
            errors.append({"code": "COLUMN_INVALID_THROUGHLINES", "file": md.name, "throughlines": throughlines})
        if not concept_cids:
            errors.append({"code": "COLUMN_EMPTY_CONCEPT_CIDS", "file": md.name})
        for cid in concept_cids:
            node = by_cid.get(cid)
            if node is None:
                errors.append({"code": "COLUMN_UNKNOWN_CONCEPT_CID", "file": md.name, "cid": cid})
        if not case_ids:
            errors.append({"code": "COLUMN_EMPTY_CASE_IDS", "file": md.name})
        for case_id in case_ids:
            crow = by_case_id.get(case_id)
            if crow is None:
                errors.append({"code": "COLUMN_UNKNOWN_CASE_ID", "file": md.name, "case_id": case_id})
            else:
                cfacets = set()
                for cc in crow.get("concept_cids") or []:
                    if cc in by_cid:
                        cfacets.update(by_cid[cc].get("facets") or [])
                if cfacets and facet_set and not (cfacets & facet_set):
                    errors.append({
                        "code": "COLUMN_FACET_COVERAGE_GAP",
                        "file": md.name,
                        "source": case_id,
                        "case_facets": sorted(cfacets),
                    })
        if not lean_thms:
            errors.append({"code": "COLUMN_EMPTY_LEAN_THEOREMS", "file": md.name})
        for thm in lean_thms:
            if thm not in lean_theorems:
                errors.append({"code": "COLUMN_UNKNOWN_LEAN_THEOREM", "file": md.name, "theorem": thm})

        offset = len(raw_text.splitlines()) - len(body.splitlines())
        errors.extend(_check_case_table(body, md.name, offset, by_case_id, seen_case_rows, mechanisms, lean_thm_set))

        # 核对正文显式引用的全部案例编号与 CaeAxioms.* 标识符均已登记于头部元数据并真实存在，且拦截畸形编号与头部孤立 case_ids
        body_cases_found = set(_COLUMN_BODY_CASE_RE.findall(body))
        for raw_cid_tok in sorted(set(_COLUMN_MALFORMED_CASE_RE.findall(body))):
            if not _COLUMN_BODY_CASE_RE.fullmatch(raw_cid_tok) and not raw_cid_tok.startswith("CAE-COL-"):
                errors.append({"code": "COLUMN_MALFORMED_CASE_ID", "file": md.name, "case_id": raw_cid_tok})
        for body_case in sorted(body_cases_found):
            if body_case not in by_case_id:
                errors.append({"code": "COLUMN_UNKNOWN_BODY_CASE_ID", "file": md.name, "case_id": body_case})
            elif body_case not in case_id_set:
                errors.append({"code": "COLUMN_UNLISTED_BODY_CASE_ID", "file": md.name, "case_id": body_case})
        for fm_case in sorted(case_id_set - body_cases_found):
            if fm_case in by_case_id:
                errors.append({"code": "COLUMN_ORPHAN_FRONTMATTER_CASE_ID", "file": md.name, "case_id": fm_case})

        for body_sym in sorted(set(_COLUMN_BODY_LEAN_RE.findall(body))):
            if body_sym in lean_theorems:
                if body_sym not in lean_thm_set:
                    errors.append({"code": "COLUMN_UNLISTED_BODY_THEOREM", "file": md.name, "theorem": body_sym})
            elif body_sym not in lean_all_decls:
                base_sym, _, field_tail = body_sym.rpartition(".")
                if not (base_sym in lean_all_decls and base_sym not in lean_theorems and field_tail in lean_struct_fields):
                    errors.append({"code": "COLUMN_UNKNOWN_BODY_LEAN_SYMBOL", "file": md.name, "symbol": body_sym})

        if len(body.strip()) < 200:
            errors.append({"code": "COLUMN_BODY_TOO_SHORT", "file": md.name})

        norm_full = _normalize_scan_text(raw_text)
        for bterm in _ANCHOR_BANNED_TERMS:
            if bterm in norm_full:
                errors.append({"code": "COLUMN_BANNED_TERM", "file": md.name, "term": bterm})

        for rhit in verify_redaction(raw_text, denylist_path):
            errors.append({"file": md.name, **rhit})

        articles_out.append({
            "file": md.name,
            "article_id": aid,
            "title": title,
            "mechanisms": mechanisms,
            "facets": facets,
            "throughlines": throughlines,
            "concept_count": len(concept_cids),
            "case_count": len(case_ids),
            "theorem_count": len(lean_thms),
            "verification_status": vstatus,
        })

    for case_id in sorted(set(by_case_id) - seen_case_rows):
        errors.append({"code": "COLUMN_MISSING_CASE_ROW", "case_id": case_id})
    return {
        "ok": len(errors) == 0,
        "article_count": len(articles_out),
        "case_row_count": len(seen_case_rows),
        "articles": articles_out,
        "errors": errors,
    }


def verify_reference_manuals(
    ref_dir: Path,
    lexicon_dir: Path,
    lean_dir: Path,
) -> dict[str, Any]:
    """确定性核验 references/01..04-*.md 中的反引号 Lean 声明、CID 引用、概念类别定义、书面语规范与公开脱敏。"""
    lex_state = verify_lexicon(lexicon_dir)
    if not lex_state["ok"]:
        return {"ok": False, "file_count": 0, "files": [], "checked_symbols": 0, "errors": [{"code": "LEXICON_INVALID"}]}
    if not core.is_safe_local_path(ref_dir) or not core.win_fs_path(ref_dir).is_dir():
        return {"ok": False, "file_count": 0, "files": [], "checked_symbols": 0, "errors": [{"code": "MISSING_REFERENCES_DIR", "path": str(ref_dir)}]}
    if not core.is_safe_local_path(lean_dir) or not core.win_fs_path(lean_dir).is_dir():
        return {"ok": False, "file_count": 0, "files": [], "checked_symbols": 0, "errors": [{"code": "MISSING_LEAN_DIR", "path": str(lean_dir)}]}
    md_files = sorted(ref_dir.glob("*.md"))
    if not md_files:
        return {"ok": False, "file_count": 0, "files": [], "checked_symbols": 0, "errors": [{"code": "EMPTY_REFERENCES_DIR", "path": str(ref_dir)}]}

    by_cid: dict[str, dict[str, Any]] = lex_state["by_cid"]
    try:
        lean_theorems = extract_lean_public_theorems(lean_dir)
        lean_all_decls = extract_lean_public_decls(lean_dir)
        lean_short_names = {d.rsplit(".", 1)[-1] for d in lean_all_decls}
        lean_struct_fields = _extract_lean_struct_fields(lean_dir)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "file_count": 0,
            "files": [],
            "checked_symbols": 0,
            "errors": [{"code": "INVALID_LEAN_SOURCE", "path": str(lean_dir), "detail": str(exc)}],
        }
    dynamic_rule_ids = {
        str(r.get("id", "")).strip()
        for r in ((lex_state.get("grammar") or {}).get("anti_backflow_rules") or [])
        if isinstance(r, dict) and str(r.get("id", "")).strip()
    }
    allowed_non_lean_idents = _REF_ALLOWED_NON_LEAN_IDENTS | dynamic_rule_ids
    errors: list[dict[str, Any]] = []
    checked_symbols = 0

    for md in md_files:
        if not core.is_safe_local_path(md):
            errors.append({"code": "REFERENCE_UNSAFE_PATH", "file": md.name, "path": str(md)})
            continue
        try:
            raw_text = core.read_bounded_bytes(md, 2 * 1024 * 1024).decode("utf-8-sig")
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            errors.append({"code": "REFERENCE_FILE_READ_FAILED", "file": md.name, "detail": str(exc)})
            continue
        norm_full = _normalize_scan_text(raw_text)
        for bterm in _ANCHOR_BANNED_TERMS:
            if bterm in norm_full:
                errors.append({"code": "REFERENCE_BANNED_TERM", "file": md.name, "term": bterm})
        for rhit in verify_redaction(raw_text):
            errors.append({"file": md.name, **rhit})

        if "P/D/T/H/X" in raw_text or "isolated_dogma" in raw_text:
            errors.append({"code": "REFERENCE_STALE_CONCEPT_CLASS", "file": md.name})
        if "Core.Int" in raw_text:
            errors.append({"code": "REFERENCE_STALE_CORE_INT", "file": md.name})

        in_fence = False
        for lineno, line in enumerate(raw_text.splitlines(), start=1):
            st = line.strip()
            if st.startswith("```") or st.startswith("~~~"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if md.name.startswith("01-") and ("哈希生成" in line or "compute_concept_cid" in line):
                if "扇区集" in line or "贯穿底线" in line:
                    errors.append({
                        "code": "REFERENCE_CID_SPEC_MISMATCH",
                        "file": md.name,
                        "line": lineno,
                        "detail": "compute_concept_cid 不对 facets 与 throughlines 哈希，须与实际哈希构成一致",
                    })
            for m_span in _REF_BACKTICK_SPAN_RE.finditer(line):
                span = m_span.group(1).strip()
                if not span:
                    continue
                for qsym in _COLUMN_BODY_LEAN_RE.findall(span):
                    checked_symbols += 1
                    if qsym not in lean_all_decls:
                        base_sym, _, field_tail = qsym.rpartition(".")
                        if not (base_sym in lean_all_decls and base_sym not in lean_theorems and field_tail in lean_struct_fields):
                            errors.append({
                                "code": "REFERENCE_UNKNOWN_LEAN_SYMBOL",
                                "file": md.name,
                                "line": lineno,
                                "symbol": qsym,
                            })
                if _REF_SINGLE_IDENT_RE.fullmatch(span):
                    if _REF_CID_RE.fullmatch(span):
                        checked_symbols += 1
                        if span not in by_cid:
                            errors.append({
                                "code": "REFERENCE_UNKNOWN_CONCEPT_CID",
                                "file": md.name,
                                "line": lineno,
                                "cid": span,
                            })
                        continue
                    if span in allowed_non_lean_idents or _REF_ALL_CAPS_RE.fullmatch(span):
                        continue
                    if "_" in span or _REF_PASCAL_LEAN_RE.fullmatch(span) or _REF_CAMEL_LEAN_RE.fullmatch(span):
                        checked_symbols += 1
                        if span not in lean_short_names and span not in lean_struct_fields:
                            errors.append({
                                "code": "REFERENCE_UNKNOWN_LEAN_SYMBOL",
                                "file": md.name,
                                "line": lineno,
                                "symbol": span,
                            })

    return {
        "ok": len(errors) == 0,
        "file_count": len(md_files),
        "files": [m.name for m in md_files],
        "checked_symbols": checked_symbols,
        "errors": errors,
    }

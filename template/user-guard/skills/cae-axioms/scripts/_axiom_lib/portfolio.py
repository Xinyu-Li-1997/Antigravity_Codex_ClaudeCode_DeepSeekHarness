# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_axiom_lib.portfolio - 第二层 2B / 第一层 一.9 多命题并存冲突核协调层（正交于单案 case.py）。"""

from __future__ import annotations

import argparse
import json
import os
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .case import (
    _verify_case_schema_version,
    _verify_conflict_history_chain,
    _verify_replay_attempts_chain,
    reconcile_case_freshness,
)
from .contract import (
    PORTFOLIO_CLAIM_KINDS,
    PORTFOLIO_RELATION_KINDS,
    SCHEMA_VERSION,
    VERIFIED_STATES,
    GateError,
    _atomic_write_text,
    _now_utc_iso,
    _read_json,
    _reject_links,
    case_file_lock,
    strict_str,
)
from .rules import _detect_dependency_cycle

PORTFOLIO_SCHEMA_VERSION = 1

_CONFLICT_OR_HOLD_STATES = frozenset({
    "HALT_ROOT_CONFLICT",
    "HALT_CLOSURE_CONFLICT",
    "HALT_VV_CONFLICT",
    "HOLD_S3",
    "HOLD_L2",
    "DOWNGRADED_NEW_CLAIM",
    "REBASED",
})

_PASSED_STATES = frozenset({"STRUCTURE_PASSED", *VERIFIED_STATES})

_CARRIER_PROP_SEVERITY = {
    "isolated_carrier_erratum": 1,
    "unverified": 2,
    "derivation_propagated": 3,
}


def _resolve_portfolio_project_root(doc: Dict[str, Any], override_root: str = "") -> Path:
    raw = str(override_root or doc.get("project_root") or "").strip()
    if not raw:
        raise GateError("PROJECT_ROOT_MISSING", "多案组合账本缺少有效的 project_root")
    resolved = _reject_links(Path(raw), label="课题根目录").resolve()
    if not resolved.is_dir():
        raise GateError("PROJECT_ROOT_MISSING", f"课题根目录不存在: {resolved}")
    return resolved


def _resolve_claim_case_path(raw_case_file: str, project_root: Path, portfolio_path: Path) -> Path:
    raw = strict_str(raw_case_file, "portfolio.case_file")
    if ".." in Path(raw).parts:
        raise GateError("UNSAFE_PATH", f"组合登记案卷路径不允许包含 '..': {raw}")
    cand = Path(raw)
    if cand.is_absolute():
        resolved = _reject_links(cand, label="组合登记案卷").resolve()
    else:
        p1 = _reject_links(project_root / cand, label="组合登记案卷")
        if os.path.lexists(p1):
            resolved = p1.resolve()
        else:
            p2 = _reject_links(portfolio_path.parent / cand, label="组合登记案卷")
            resolved = p2.resolve()
    if not resolved.is_file():
        raise GateError("FILE_NOT_FOUND", f"组合登记的案卷文件不存在: {raw_case_file}")
    return resolved


def _verify_portfolio_schema(doc: Dict[str, Any]) -> None:
    ver = doc.get("portfolio_schema_version")
    if type(ver) is not int or ver != PORTFOLIO_SCHEMA_VERSION:
        raise GateError(
            "UNSUPPORTED_PORTFOLIO_SCHEMA",
            f"portfolio_schema_version={ver!r} 与当前要求（v{PORTFOLIO_SCHEMA_VERSION}）不匹配",
        )
    if not isinstance(doc.get("claims"), list) or not isinstance(doc.get("relations"), list):
        raise GateError("INVALID_PORTFOLIO", "portfolio.json 必须包含 claims 与 relations 列表")


def _assert_portfolio_not_locked_history(port_path: Path, project_root_override: str = "") -> None:
    if not port_path.exists():
        return
    old_doc = _read_json(port_path, label="既有组合账本")
    _verify_portfolio_schema(old_doc)
    if not old_doc.get("claims"):
        return
    try:
        proj_root = _resolve_portfolio_project_root(old_doc, project_root_override)
    except GateError:
        proj_root = port_path.parent
    for c in old_doc.get("claims") or []:
        raw_cf = str(c.get("case_file") or "").strip()
        if not raw_cf:
            continue
        try:
            cp = _resolve_claim_case_path(raw_cf, proj_root, port_path)
            cdoc = _read_json(cp, label="既有组合登记案卷")
            if bool(cdoc.get("immutable_conflict_history")) or str(cdoc.get("current_state") or "") in _CONFLICT_OR_HOLD_STATES:
                raise GateError(
                    "IMMUTABLE_HISTORY_LOCKED",
                    f"portfolio-init --force 拒绝覆写已登记冲突历史的组合账本: {port_path}",
                )
        except GateError as exc:
            if exc.code == "IMMUTABLE_HISTORY_LOCKED":
                raise


def _aggregate_carrier_propagation(case_doc: Dict[str, Any]) -> Optional[str]:
    """按最严格态（derivation_propagated > unverified > isolated_carrier_erratum）聚合有效关口载体传播态。"""
    records = case_doc.get("stage_records") or {}
    best: Optional[str] = None
    best_sev = 0
    for rec in records.values():
        if not isinstance(rec, dict) or rec.get("freshness_status") == "STALE_INVALIDATED":
            continue
        cp = (rec.get("meta") or {}).get("carrier_propagation")
        if isinstance(cp, str) and cp in _CARRIER_PROP_SEVERITY:
            sev = _CARRIER_PROP_SEVERITY[cp]
            if sev > best_sev:
                best_sev = sev
                best = cp
    return best


def _extract_case_evidence_digest(case_doc: Dict[str, Any]) -> Tuple[List[str], List[str], List[str]]:
    """从案卷已记录有效关口中提取 (核心问题码列表, Lean 4 定理列表, 原文锚点列表)。"""
    issue_codes: List[str] = []
    lean_refs: List[str] = []
    source_refs: List[str] = []
    records = case_doc.get("stage_records") or {}
    for rec in records.values():
        if not isinstance(rec, dict) or rec.get("freshness_status") == "STALE_INVALIDATED":
            continue
        for it in rec.get("structured_issues") or []:
            if isinstance(it, dict):
                code = str(it.get("code") or "").strip()
                if code and code not in issue_codes:
                    issue_codes.append(code)
        for w in rec.get("witnesses") or []:
            if not isinstance(w, dict):
                continue
            wtype = w.get("type")
            if wtype == "lean_theorem":
                ref = f"{w.get('module')}.{w.get('theorem')}"
                if ref not in lean_refs:
                    lean_refs.append(ref)
            elif wtype == "source_anchor":
                ref = f"{w.get('file')}:L{w.get('line_start')}-L{w.get('line_end')}"
                if ref not in source_refs:
                    source_refs.append(ref)
    return issue_codes, lean_refs, source_refs


def cmd_portfolio_init(args: argparse.Namespace) -> int:
    port_path = _reject_links(Path(args.portfolio), label="组合账本路径")
    with case_file_lock(port_path):
        if port_path.exists():
            if not getattr(args, "force", False):
                raise GateError("PORTFOLIO_EXISTS", f"组合账本已存在（如需覆盖请显式传 --force）: {port_path}")
            _assert_portfolio_not_locked_history(port_path, getattr(args, "project_root", ""))
        project_root = _reject_links(Path(args.project_root), label="课题根目录").resolve()
        if not project_root.is_dir():
            raise GateError("PROJECT_ROOT_MISSING", f"课题根目录不存在: {project_root}")
        subject = strict_str(args.subject, "portfolio-init.--subject")
        now = _now_utc_iso()
        doc: Dict[str, Any] = {
            "portfolio_schema_version": PORTFOLIO_SCHEMA_VERSION,
            "case_schema_version": SCHEMA_VERSION,
            "created_at": now,
            "updated_at": now,
            "project_root": str(project_root),
            "subject": subject,
            "presentation_preference_order": {
                "basis": "层 2B.2 + 第一层 一.8 并列律显式外部呈现偏好序（仅控制报告展示排序，不改变逻辑真值）",
                "order": [
                    "core_proposition:conflict_or_overreach",
                    "core_proposition:passed_or_undetermined",
                    "auxiliary_lemma",
                    "carrier_erratum:isolated_only",
                ],
            },
            "claims": [],
            "relations": [],
        }
        _atomic_write_text(port_path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "ok": True,
        "portfolio_file": str(port_path),
        "subject": subject,
        "claim_count": 0,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_portfolio_register(args: argparse.Namespace) -> int:
    port_path = _reject_links(Path(args.portfolio), label="组合账本路径")
    with case_file_lock(port_path):
        doc = _read_json(port_path, label="组合账本")
        _verify_portfolio_schema(doc)
        project_root = _resolve_portfolio_project_root(doc, getattr(args, "project_root", ""))
        claim_id = strict_str(args.claim_id, "portfolio-register.--claim-id")
        claim_kind = strict_str(args.claim_kind, "portfolio-register.--claim-kind", allowed=PORTFOLIO_CLAIM_KINDS)
        case_path = _resolve_claim_case_path(strict_str(args.case, "portfolio-register.--case"), project_root, port_path)
        with case_file_lock(case_path):
            case_doc = _read_json(case_path, label="待登记案卷")
        _verify_case_schema_version(case_doc)
        _verify_conflict_history_chain(case_doc)
        _verify_replay_attempts_chain(case_doc)

        claims: List[Dict[str, Any]] = doc["claims"]
        if any(c.get("claim_id") == claim_id for c in claims):
            raise GateError("DUPLICATE_PORTFOLIO_CLAIM_ID", f"组合账本已存在重复 claim_id: {claim_id!r}")

        root_res = project_root.resolve()
        port_parent_res = port_path.resolve().parent
        if case_path.is_relative_to(root_res):
            stored_case_ref = case_path.relative_to(root_res).as_posix()
        elif case_path.is_relative_to(port_parent_res):
            stored_case_ref = case_path.relative_to(port_parent_res).as_posix()
        else:
            stored_case_ref = str(case_path)

        entry = {
            "claim_id": claim_id,
            "claim_kind": claim_kind,
            "case_file": stored_case_ref,
            "profile": case_doc.get("profile"),
            "root_claim": case_doc.get("root_claim"),
            "root_claim_sha256": case_doc.get("root_claim_sha256"),
            "effective_claim": case_doc.get("effective_claim"),
            "effective_claim_hash": case_doc.get("effective_claim_hash"),
            "registered_at": _now_utc_iso(),
            "note": str(getattr(args, "note", "") or "").strip(),
        }
        claims.append(entry)

        relations: List[Dict[str, Any]] = doc["relations"]
        existing_edges: Set[Tuple[str, str, str]] = {
            (str(r.get("from")), str(r.get("to")), str(r.get("relation")))
            for r in relations
            if isinstance(r, dict)
        }

        def _add_rel(src: str, dst: str, rkind: str) -> None:
            if src == dst:
                raise GateError("PORTFOLIO_SELF_RELATION", f"主张 {src!r} 不能与自身建立 {rkind} 关系")
            key = (src, dst, rkind)
            if rkind in ("mutually_exclusive", "juxtaposed") and (dst, src, rkind) in existing_edges:
                return
            if key in existing_edges:
                return
            existing_edges.add(key)
            relations.append({"from": src, "to": dst, "relation": rkind})

        for dep_id in (getattr(args, "depends_on", None) or []):
            _add_rel(claim_id, strict_str(dep_id, "portfolio-register.--depends-on"), "depends_on")
        for me_id in (getattr(args, "mutually_exclusive", None) or []):
            _add_rel(claim_id, strict_str(me_id, "portfolio-register.--mutually-exclusive"), "mutually_exclusive")
        for jx_id in (getattr(args, "juxtaposed", None) or []):
            _add_rel(claim_id, strict_str(jx_id, "portfolio-register.--juxtaposed"), "juxtaposed")

        doc["updated_at"] = _now_utc_iso()
        _atomic_write_text(port_path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")

    print(json.dumps({
        "ok": True,
        "portfolio_file": str(port_path),
        "registered": entry,
        "claim_count": len(claims),
        "relation_count": len(relations),
    }, ensure_ascii=False, indent=2))
    return 0


def evaluate_portfolio(
    port_path: Path,
    *,
    project_root_override: str = "",
    lean_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """对组合账本执行全量确定性只读校验：逐案双哈希防偷换、传递闭包传染、互斥与载体漂白拦截。"""
    doc = _read_json(port_path, label="组合账本")
    _verify_portfolio_schema(doc)
    project_root = _resolve_portfolio_project_root(doc, project_root_override)

    claims = doc["claims"]
    relations = doc["relations"]
    claim_map: Dict[str, Dict[str, Any]] = {}
    case_summaries: Dict[str, Dict[str, Any]] = {}
    resolved_case_paths: Dict[str, Path] = {}
    issues: List[Dict[str, Any]] = []

    for c in claims:
        cid = strict_str(c.get("claim_id"), "portfolio.claims[].claim_id")
        ckind = strict_str(c.get("claim_kind"), f"portfolio.claims[{cid}].claim_kind", allowed=PORTFOLIO_CLAIM_KINDS)
        if cid in claim_map:
            issues.append({"code": "DUPLICATE_PORTFOLIO_CLAIM_ID", "message": f"重复 claim_id: {cid}"})
            continue
        claim_map[cid] = c
        cpath = _resolve_claim_case_path(str(c.get("case_file") or ""), project_root, port_path)
        resolved_case_paths[cid] = cpath
        cdoc = _read_json(cpath, label=f"组合案卷 {cid}")
        _verify_case_schema_version(cdoc)
        _verify_conflict_history_chain(cdoc)
        _verify_replay_attempts_chain(cdoc)

        rec_root_sha = str(c.get("root_claim_sha256") or "").strip()
        rec_eff_hash = str(c.get("effective_claim_hash") or "").strip()
        if not rec_root_sha or cdoc.get("root_claim_sha256") != rec_root_sha:
            issues.append({
                "code": "PORTFOLIO_CASE_ROOT_CLAIM_MISMATCH",
                "claim_id": cid,
                "message": f"主张 {cid} 关联案卷的 root_claim_sha256 缺失或与登记摘要不一致，疑似被偷换",
            })
        if not rec_eff_hash or cdoc.get("effective_claim_hash") != rec_eff_hash:
            issues.append({
                "code": "PORTFOLIO_CASE_EFFECTIVE_CLAIM_MISMATCH",
                "claim_id": cid,
                "message": f"主张 {cid} 关联案卷的 effective_claim_hash 缺失或与登记摘要不一致（防降格子单替换母单）",
            })

        fresh_rep = reconcile_case_freshness(
            cdoc,
            project_root,
            case_path=cpath,
            persist_on_invalidation=False,
            lean_dir=lean_dir,
        )
        if not fresh_rep["fresh"]:
            issues.append({
                "code": "PORTFOLIO_CASE_STALE",
                "claim_id": cid,
                "message": f"主张 {cid} 关联案卷已失活（起始关口: {fresh_rep['invalidated_from_stage']}，原因: {fresh_rep['reason']}）",
            })

        cur_state = str(cdoc.get("current_state") or "")
        carrier_prop = _aggregate_carrier_propagation(cdoc)
        issue_codes, lean_refs, source_refs = _extract_case_evidence_digest(cdoc)

        # 防止把已传播/已冲突的案卷借 claim_kind=carrier_erratum 漂白
        is_truly_isolated_erratum = (
            carrier_prop == "isolated_carrier_erratum"
            and cur_state not in _CONFLICT_OR_HOLD_STATES
        )
        if ckind == "carrier_erratum":
            if cur_state in _CONFLICT_OR_HOLD_STATES or carrier_prop in ("derivation_propagated", "unverified"):
                issues.append({
                    "code": "PORTFOLIO_CARRIER_ERRATUM_PROPAGATED",
                    "claim_id": cid,
                    "message": (
                        f"主张 {cid} 登记为 carrier_erratum，但底层案卷处于冲突或非孤立传播态"
                        f"（state={cur_state}, carrier_propagation={carrier_prop}），禁止漂白为孤立勘误"
                    ),
                })

        case_summaries[cid] = {
            "claim_id": cid,
            "claim_kind": ckind,
            "case_file": str(c.get("case_file") or ""),
            "profile": cdoc.get("profile"),
            "current_state": cur_state,
            "original_claim_status": cdoc.get("original_claim_status"),
            "effective_claim_status": cdoc.get("effective_claim_status"),
            "verification_level": cdoc.get("verification_level"),
            "t_assertion_level": cdoc.get("t_assertion_level"),
            "first_conflict_stage": cdoc.get("first_conflict_stage"),
            "root_conflict_stage": cdoc.get("root_conflict_stage"),
            "carrier_propagation": carrier_prop,
            "is_truly_isolated_erratum": is_truly_isolated_erratum,
            "issue_codes": issue_codes,
            "lean_theorems": lean_refs,
            "source_anchors": source_refs,
            "root_claim": cdoc.get("root_claim"),
            "effective_claim": cdoc.get("effective_claim"),
            "fresh": bool(fresh_rep["fresh"]),
        }

    # 校验关系图合法性、自环、三态互斥冲突与 depends_on DAG 无环性
    dep_graph: Dict[str, List[str]] = {cid: [] for cid in claim_map}
    mutually_exclusive_pairs: Set[Tuple[str, str]] = set()
    pair_relation_kinds: Dict[Tuple[str, str], Set[str]] = {}
    for rel in relations:
        src = strict_str(rel.get("from"), "portfolio.relations[].from")
        dst = strict_str(rel.get("to"), "portfolio.relations[].to")
        rkind = strict_str(rel.get("relation"), "portfolio.relations[].relation", allowed=PORTFOLIO_RELATION_KINDS)
        if src == dst:
            issues.append({
                "code": "PORTFOLIO_SELF_RELATION",
                "message": f"关系 ({src} -{rkind}-> {dst}) 包含非法自环",
            })
            continue
        if src not in claim_map or dst not in claim_map:
            issues.append({
                "code": "PORTFOLIO_UNKNOWN_RELATION_TARGET",
                "message": f"关系 ({src} -{rkind}-> {dst}) 引用了未登记的 claim_id",
            })
            continue
        ukey = (min(src, dst), max(src, dst))
        pair_relation_kinds.setdefault(ukey, set()).add(rkind)
        if rkind == "depends_on":
            if dst not in dep_graph[src]:
                dep_graph[src].append(dst)
        elif rkind == "mutually_exclusive":
            mutually_exclusive_pairs.add(ukey)

    for ukey, rkinds in sorted(pair_relation_kinds.items()):
        if len(rkinds) > 1:
            issues.append({
                "code": "PORTFOLIO_CONFLICTING_RELATIONS",
                "claims": list(ukey),
                "message": f"违反一.8 三态互斥：主张对 {ukey} 同时登记了冲突关系类型 {sorted(rkinds)}",
            })

    cycle = _detect_dependency_cycle(dep_graph)
    if cycle is not None:
        issues.append({
            "code": "PORTFOLIO_DEPENDENCY_CYCLE",
            "message": f"组合账本 depends_on 依赖图存在环（违反一.9 DAG）: {' -> '.join(cycle)}",
        })

    # 完整多跳传递闭包检查：上游冲突（含非真正孤立的载体错漏）向任意下游通过态传染
    if cycle is None:
        for src, src_sum in case_summaries.items():
            if src_sum["current_state"] not in _PASSED_STATES:
                continue
            visited: Set[str] = set()
            queue: deque[Tuple[str, List[str]]] = deque((d, [src, d]) for d in dep_graph.get(src, ()))
            while queue:
                cur, path = queue.popleft()
                if cur in visited:
                    continue
                visited.add(cur)
                cur_sum = case_summaries.get(cur)
                if cur_sum is not None:
                    # 仅真正孤立且无冲突态的载体勘误可豁免向上游冲突传染
                    if not cur_sum["is_truly_isolated_erratum"]:
                        if cur_sum["current_state"] in _CONFLICT_OR_HOLD_STATES:
                            issues.append({
                                "code": "PORTFOLIO_UPSTREAM_CONFLICT_INHERITED",
                                "claim_id": src,
                                "upstream_claim_id": cur,
                                "path": path,
                                "message": (
                                    f"违反一.9 单调传染律：主张 {src} 沿依赖链 {' -> '.join(path)} "
                                    f"传递依赖处于冲突/降格态的上游主张 {cur}（state={cur_sum['current_state']}），"
                                    f"禁止宣称 {src_sum['current_state']}"
                                ),
                            })
                        elif cur_sum["current_state"] == "DECLARED_UNDETERMINED" and src_sum["current_state"] == "VERIFIED_T_ASSERTED":
                            issues.append({
                                "code": "PORTFOLIO_UPSTREAM_UNDETERMINED_BLOCKS_T",
                                "claim_id": src,
                                "upstream_claim_id": cur,
                                "path": path,
                                "message": (
                                    f"违反一.4/一.9：主张 {src} 沿依赖链 {' -> '.join(path)} "
                                    f"依赖语义未定上游 {cur}（DECLARED_UNDETERMINED），禁止宣称 VERIFIED_T_ASSERTED"
                                ),
                            })
                for nxt in dep_graph.get(cur, ()):
                    if nxt not in visited:
                        queue.append((nxt, path + [nxt]))

    # 互斥主张禁止同时达到 STRUCTURE_PASSED / VERIFIED_*
    for a, b in sorted(mutually_exclusive_pairs):
        sa = case_summaries.get(a)
        sb = case_summaries.get(b)
        if not sa or not sb:
            continue
        if sa["current_state"] in _PASSED_STATES and sb["current_state"] in _PASSED_STATES:
            issues.append({
                "code": "PORTFOLIO_MUTUALLY_EXCLUSIVE_CO_VERIFIED",
                "claims": [a, b],
                "message": f"违反一.8 互斥律：互斥主张 {a}({sa['current_state']}) 与 {b}({sb['current_state']}) 不得同时处于通过态",
            })

    surviving_core_conflicts = [
        cid for cid, s in case_summaries.items()
        if (s["claim_kind"] == "core_proposition" or not s["is_truly_isolated_erratum"])
        and s["current_state"] in _CONFLICT_OR_HOLD_STATES
    ]
    isolated_carrier_errata = [
        cid for cid, s in case_summaries.items()
        if s["is_truly_isolated_erratum"]
    ]

    return {
        "ok": len(issues) == 0,
        "portfolio_file": str(port_path),
        "subject": doc.get("subject"),
        "claim_count": len(claim_map),
        "relation_count": len(relations),
        "surviving_core_conflicts": sorted(surviving_core_conflicts),
        "isolated_carrier_errata": sorted(isolated_carrier_errata),
        "issues": issues,
        "claims": case_summaries,
        "relations": relations,
        "presentation_preference_order": doc.get("presentation_preference_order"),
        "_resolved_case_paths": {k: str(v) for k, v in resolved_case_paths.items()},
    }


def _render_portfolio_markdown(res: Dict[str, Any]) -> str:
    cn_nums = ("一", "二", "三", "四", "五", "六")
    lines = [
        f"# 多命题公理组合审查汇总：{res.get('subject', '')}",
        "",
        "> **层 2B.2 显式外部呈现偏好序声明（遵循第一层 一.8 并列律）**：本汇总按显式偏好序「核心方法论冲突/越权 $\\succ$ 核心命题通过/未定 $\\succ$ 辅助引理 $\\succ$ 孤立载体勘误」组织呈现。该排序仅用于报告阅读调度，不改变各命题在公理状态机中的独立真值或逻辑状态；修复孤立载体勘误绝不解除并存核心命题的冲突核。",
        "",
        f"- **组合完整性校验**：`{'通过' if res['ok'] else '存在违规'}`（登记主张 `{res['claim_count']}` 项，关系 `{res['relation_count']}` 条）",
        f"- **并存核心命题冲突核（`surviving_core_conflicts`）**：`{', '.join(res['surviving_core_conflicts']) or '无'}`",
        f"- **已证实孤立载体勘误（`isolated_carrier_errata`）**：`{', '.join(res['isolated_carrier_errata']) or '无'}`",
        "",
    ]

    claims: Dict[str, Dict[str, Any]] = res.get("claims") or {}
    core_conflicts = [
        s for s in claims.values()
        if (s["claim_kind"] == "core_proposition" or not s["is_truly_isolated_erratum"])
        and s["current_state"] in _CONFLICT_OR_HOLD_STATES
    ]
    core_non_conflicts = [
        s for s in claims.values()
        if s["claim_kind"] == "core_proposition" and s["current_state"] not in _CONFLICT_OR_HOLD_STATES
    ]
    aux_items = [
        s for s in claims.values()
        if s["claim_kind"] == "auxiliary_lemma" and s["current_state"] not in _CONFLICT_OR_HOLD_STATES
    ]
    errata_items = [
        s for s in claims.values()
        if s["is_truly_isolated_erratum"]
    ]

    sec_idx = 0

    def _next_sec(title: str) -> str:
        nonlocal sec_idx
        tag = cn_nums[sec_idx] if sec_idx < len(cn_nums) else str(sec_idx + 1)
        sec_idx += 1
        return f"## {tag}、{title}"

    if core_conflicts:
        lines += [
            _next_sec("核心方法论命题冲突与越权核（优先呈现）"),
            "",
            "| 主张 ID | 档位 | 当前终态 | 首次冲突关口 | 核心问题码 | Lean 4 定理见证 | 新鲜度 | 原始命题摘要 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for s in sorted(core_conflicts, key=lambda x: x["claim_id"]):
            codes_s = ", ".join(f"`{c}`" for c in (s.get("issue_codes") or [])) or "—"
            lean_s = ", ".join(f"`{t}`" for t in (s.get("lean_theorems") or [])) or "—"
            fresh_s = "`CURRENT`" if s.get("fresh") else "`STALE`"
            lines.append(
                f"| `{s['claim_id']}` | `{s['profile']}` | `{s['current_state']}` | `{s['first_conflict_stage'] or '无'}` "
                f"| {codes_s} | {lean_s} | {fresh_s} | {s['root_claim']} |"
            )
        lines += ["", "### 核心冲突证据摘要", ""]
        for s in sorted(core_conflicts, key=lambda x: x["claim_id"]):
            anchors_s = ", ".join(f"`{a}`" for a in (s.get("source_anchors") or [])) or "无"
            lean_s = ", ".join(f"`{t}`" for t in (s.get("lean_theorems") or [])) or "无"
            codes_s = ", ".join(f"`{c}`" for c in (s.get("issue_codes") or [])) or "无"
            lines.append(
                f"- **`{s['claim_id']}`**（`{s['current_state']}` / `{s['original_claim_status']}`）：命中 {codes_s}；Lean 定理 {lean_s}；原文锚点 {anchors_s}。"
            )
        lines.append("")

    if core_non_conflicts:
        lines += [
            _next_sec("核心方法论命题（通过或显式未定）"),
            "",
            "| 主张 ID | 档位 | 当前终态 | 有效命题状态 | Lean 4 定理见证 | 新鲜度 | 原始命题摘要 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for s in sorted(core_non_conflicts, key=lambda x: x["claim_id"]):
            lean_s = ", ".join(f"`{t}`" for t in (s.get("lean_theorems") or [])) or "—"
            fresh_s = "`CURRENT`" if s.get("fresh") else "`STALE`"
            lines.append(
                f"| `{s['claim_id']}` | `{s['profile']}` | `{s['current_state']}` | `{s['effective_claim_status']}` "
                f"| {lean_s} | {fresh_s} | {s['root_claim']} |"
            )
        lines.append("")

    if aux_items:
        lines += [
            _next_sec("辅助引理与参照基线"),
            "",
            "| 主张 ID | 档位 | 当前终态 | 有效命题状态 | 新鲜度 | 原始命题摘要 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for s in sorted(aux_items, key=lambda x: x["claim_id"]):
            fresh_s = "`CURRENT`" if s.get("fresh") else "`STALE`"
            lines.append(
                f"| `{s['claim_id']}` | `{s['profile']}` | `{s['current_state']}` | `{s['effective_claim_status']}` | {fresh_s} | {s['root_claim']} |"
            )
        lines.append("")

    if errata_items:
        lines += [
            _next_sec("孤立符号载体勘误（2B.1 第四类，非根冲突截断）"),
            "",
            "| 主张 ID | 档位 | 当前态 | 载体传播核验态 | 隔离见证锚点 | 原始载体错漏摘要 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for s in sorted(errata_items, key=lambda x: x["claim_id"]):
            anchors_s = ", ".join(f"`{a}`" for a in (s.get("source_anchors") or [])) or "—"
            lines.append(
                f"| `{s['claim_id']}` | `{s['profile']}` | `{s['current_state']}` | `{s['carrier_propagation']}` | {anchors_s} | {s['root_claim']} |"
            )
        lines.append("")

    if res.get("issues"):
        lines += [_next_sec("跨案硬门违规项"), ""]
        for it in res["issues"]:
            lines.append(f"- `{it.get('code')}`：{it.get('message')}")
        lines.append("")

    return "\n".join(lines)


def cmd_portfolio_check(args: argparse.Namespace) -> int:
    port_path = _reject_links(Path(args.portfolio), label="组合账本路径")
    lean_dir_opt = Path(args.lean_dir) if getattr(args, "lean_dir", "") else None
    if getattr(args, "readonly", False):
        res = evaluate_portfolio(
            port_path,
            project_root_override=getattr(args, "project_root", ""),
            lean_dir=lean_dir_opt,
        )
    else:
        with case_file_lock(port_path):
            res = evaluate_portfolio(
                port_path,
                project_root_override=getattr(args, "project_root", ""),
                lean_dir=lean_dir_opt,
            )
    out = {k: v for k, v in res.items() if not k.startswith("_")}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 2


def cmd_portfolio_report(args: argparse.Namespace) -> int:
    port_path = _reject_links(Path(args.portfolio), label="组合账本路径")
    lean_dir_opt = Path(args.lean_dir) if getattr(args, "lean_dir", "") else None
    if getattr(args, "readonly", False):
        res = evaluate_portfolio(
            port_path,
            project_root_override=getattr(args, "project_root", ""),
            lean_dir=lean_dir_opt,
        )
    else:
        with case_file_lock(port_path):
            res = evaluate_portfolio(
                port_path,
                project_root_override=getattr(args, "project_root", ""),
                lean_dir=lean_dir_opt,
            )
    md = _render_portfolio_markdown(res)
    out_md_str = None
    if getattr(args, "output_md", ""):
        md_target = _reject_links(Path(args.output_md), label="组合报告输出路径")
        md_res = md_target.resolve()
        if md_res == port_path.resolve():
            raise GateError("SAME_CASE_PATH", "portfolio-report --output-md 严禁覆盖组合账本自身")
        for cpath_str in (res.get("_resolved_case_paths") or {}).values():
            if md_res == Path(cpath_str).resolve():
                raise GateError("SAME_CASE_PATH", f"portfolio-report --output-md 严禁覆盖已登记案卷: {cpath_str}")
        _atomic_write_text(md_target, md)
        out_md_str = str(md_target)
    out = {k: v for k, v in res.items() if not k.startswith("_")}
    print(json.dumps({**out, "output_md": out_md_str}, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 2


def collect_portfolio_sibling_rel_paths(
    portfolio_path: Path,
    project_root: Path,
    current_case_path: Path,
) -> List[str]:
    """供 replay.py export-packet 使用：仅收集经 Schema 验真的组合账本自身与合法兄弟案卷（及其 .lock）。"""
    p_res = _reject_links(portfolio_path, label="组合账本路径").resolve()
    root_res = _reject_links(project_root, label="课题根目录").resolve()
    cur_res = current_case_path.resolve()
    doc = _read_json(p_res, label="组合账本")
    _verify_portfolio_schema(doc)
    rels: Set[str] = set()
    if p_res.is_relative_to(root_res):
        rels.add(p_res.relative_to(root_res).as_posix())
        rels.add((p_res.parent / f".{p_res.name}.lock").relative_to(root_res).as_posix())
    for c in doc.get("claims") or []:
        raw_cf = str(c.get("case_file") or "").strip()
        if not raw_cf:
            continue
        c_res = _resolve_claim_case_path(raw_cf, root_res, p_res)
        if c_res == cur_res:
            continue
        # 强验真：拒绝将非案卷源码/测试文件经 portfolio 塞入 excluded_sibling_paths
        sib_doc = _read_json(c_res, label="兄弟案卷验真")
        _verify_case_schema_version(sib_doc)
        _verify_conflict_history_chain(sib_doc)
        if c_res.is_relative_to(root_res):
            rels.add(c_res.relative_to(root_res).as_posix())
            rels.add((c_res.parent / f".{c_res.name}.lock").relative_to(root_res).as_posix())
    return sorted(rels)


__all__ = [
    "PORTFOLIO_SCHEMA_VERSION",
    "cmd_portfolio_check",
    "cmd_portfolio_init",
    "cmd_portfolio_register",
    "cmd_portfolio_report",
    "collect_portfolio_sibling_rel_paths",
    "evaluate_portfolio",
]

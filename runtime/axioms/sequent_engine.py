# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""带类型相继式标准规则检核、反驳探针求值、前提赤字汇总与保真包导出引擎（纯 Python 3.14 标准库）。"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.axioms import lexicon_core, sequent_ast, sequent_finite, sequent_lean
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]
    import lexicon_core  # type: ignore[no-redef]
    import sequent_ast  # type: ignore[no-redef]
    import sequent_finite  # type: ignore[no-redef]
    import sequent_lean  # type: ignore[no-redef]

MAX_AST_DEPTH = sequent_ast.MAX_AST_DEPTH
SequentError = sequent_ast.SequentError
_extract_domain_conditions = sequent_ast._extract_domain_conditions
_require_safe_path = sequent_ast._require_safe_path
check_prop_eq_rule = sequent_ast.check_prop_eq_rule
chk_id = sequent_ast.chk_id
collect_conj_dbs = sequent_ast.collect_conj_dbs
expand_and_check = sequent_ast.expand_and_check
fresh_var = sequent_ast.fresh_var
load_strict_json = sequent_ast.load_strict_json
parse_ctx = sequent_ast.parse_ctx
seq_formula = sequent_ast.seq_formula
subst_expr = sequent_ast.subst_expr
to_debruijn = sequent_ast.to_debruijn
vars_in = sequent_ast.vars_in
FiniteModel = sequent_finite.FiniteModel
evaluate_finite_sequent = sequent_finite.evaluate_finite_sequent
validate_finite_model = sequent_finite.validate_finite_model
build_lean_witness = sequent_lean.build_lean_witness
_check_chain_explosion = sequent_lean._check_chain_explosion
_collect_builtin_lean_hashes = sequent_lean._collect_builtin_lean_hashes
_compile_dag_to_lean = sequent_lean._compile_dag_to_lean
_load_axiom_catalog = sequent_lean._load_axiom_catalog
_resolve_axiom_dirs = sequent_lean._resolve_axiom_dirs
_validate_concept_cids = sequent_lean._validate_concept_cids
_verify_object_proof_step = sequent_lean._verify_object_proof_step

_STEP_SOURCES = frozenset({"standard_sig", "object_proof", "open_premise"})
_STEP_KEYS = frozenset({
    "id", "context", "inputs", "output", "source", "rule", "input_steps",
    "instantiations", "witness_term", "schema_var", "schema_pattern",
    "def_name", "def_args", "proof", "concept_cids", "domain_scope",
})
_STANDARD_RULES = frozenset({
    "id", "and_intro", "and_elim_left", "and_elim_right",
    "or_intro_left", "or_intro_right", "modus_ponens", "imp_trans",
    "contrapositive", "iff_elim_mp", "iff_elim_mpr", "iff_intro",
    "eq_refl", "eq_symm", "eq_trans", "eq_subst",
    "forall_intro", "forall_elim", "forall_domain_narrow", "forall_guard_narrow",
    "exists_intro", "forall_to_exists_inhabited", "def_spec_intro",
})
_HYP_DOMAIN_RULES = frozenset({
    "id", "and_intro", "and_elim_left", "and_elim_right",
    "modus_ponens", "iff_elim_mp", "iff_elim_mpr",
    "eq_symm", "eq_trans", "eq_subst",
    "forall_elim", "exists_intro", "forall_to_exists_inhabited",
})


def _target_claim_record(
    target_id: str,
    step_records: dict[str, dict[str, Any]],
    claimed_list: list[dict[str, Any]],
) -> dict[str, Any]:
    record = step_records[target_id]
    context = dict(record["ctx"])
    inputs: list[Any] = []
    used = set(record["used_funcs"])
    for premise in claimed_list:
        used_vars = vars_in(premise["formula"])
        for variable in premise["context"]:
            name, sort = variable["var"], variable["sort"]
            if name not in used_vars:
                continue
            if context.setdefault(name, sort) != sort:
                raise SequentError("INCOMPATIBLE_WITNESS_CONTEXT", "宣称前提与目标包含同名异类的自由变元")
        inputs.append(premise["formula"])
        used.update(premise["used_funcs"])
    return {**record, "ctx": context, "in_exps": inputs, "used_funcs": used}


def _open_cone_record(
    step_id: str,
    step_records: dict[str, dict[str, Any]],
    open_premises: dict[str, dict[str, Any]],
    step_open_cones: dict[str, set[str]],
) -> dict[str, Any]:
    record = step_records[step_id]
    if step_id in open_premises or record["in_exps"]:
        return record
    cone_ops = [oid for oid in sorted(step_open_cones.get(step_id, ())) if oid in open_premises]
    if not cone_ops:
        return record
    context = dict(record["ctx"])
    inputs: list[Any] = []
    used = set(record["used_funcs"])
    for oid in cone_ops:
        op = open_premises[oid]
        for name in sorted(vars_in(op["sequent_expr"])):
            sort = op["ctx_map"][name]
            if context.setdefault(name, sort) != sort:
                raise SequentError("INCOMPATIBLE_WITNESS_CONTEXT", "上游开放前提与步骤包含同名异类的自由变元")
        inputs.append(op["sequent_expr"])
        used.update(step_records[oid]["used_funcs"])
    return {**record, "ctx": context, "in_exps": inputs, "used_funcs": used}


def _build_witness_records(
    target_id: str,
    step_records: dict[str, dict[str, Any]],
    claimed_list: list[dict[str, Any]],
    open_premises: dict[str, dict[str, Any]],
    step_open_cones: dict[str, set[str]],
    probes: list[Any],
) -> dict[str, dict[str, Any]]:
    witness_records = step_records.copy()
    for probe in probes:
        if not isinstance(probe, dict) or "script" in probe:
            continue
        tsid = probe.get("target_step_id")
        if tsid == target_id:
            witness_records[target_id] = _target_claim_record(target_id, step_records, claimed_list)
        elif isinstance(tsid, str) and tsid in step_records:
            witness_records[tsid] = _open_cone_record(tsid, step_records, open_premises, step_open_cones)
    return witness_records


def _verify_refutation_probes(
    raw_probes: list[Any],
    steps_by_id: dict[str, dict[str, Any]],
    step_records: dict[str, dict[str, Any]],
    diagnostics: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    refuted: dict[str, dict[str, Any]] = {}
    for pr in raw_probes:
        if not isinstance(pr, dict):
            raise SequentError("INVALID_PROBE", f"反模型探针必须为对象: {pr!r}")
        tsid = chk_id(pr.get("target_step_id"), "反模型目标步骤")
        if tsid not in steps_by_id:
            raise SequentError("INVALID_PROBE", f"非法反模型探针目标: {pr!r}")
        if "script" in pr and "finite_model" not in pr:
            diagnostics.append({
                "step_id": tsid,
                "kind": "UNTRUSTED_SCRIPT_REFUTATION",
                "reason": "外部脚本请求不执行，其自报结果不能判定反模型",
            })
            continue
        if set(pr) != {"target_step_id", "finite_model", "assignment"} or tsid not in step_records:
            raise SequentError("INVALID_COUNTERMODEL", "反模型须提供 finite_model、assignment 及相容的待核验相继式")
        rec = step_records[tsid]
        eval_rec = rec
        if (
            rec.get("finite_model") is None
            and isinstance(pr.get("finite_model"), dict)
            and isinstance(pr["finite_model"].get("operators"), dict)
        ):
            base_ops = rec.get("base_ops") or rec["operators"]
            active_ops = {k: v for k, v in rec["operators"].items() if k in base_ops or k in rec.get("used_funcs", ())}
            if set(pr["finite_model"]["operators"]) == set(active_ops):
                eval_rec = {**rec, "operators": active_ops}
        try:
            result = evaluate_finite_sequent(pr["finite_model"], eval_rec, assignment=pr["assignment"])
        except SequentError as gexc:
            if gexc.code == "UNSATISFIED_FINITE_DOMAIN_CONDITION":
                diagnostics.append({
                    "step_id": tsid,
                    "kind": "COUNTERMODEL_DOMAIN_CONDITION_UNSATISFIED",
                    "reason": gexc.message,
                })
                continue
            raise
        if rec.get("finite_model") is not None:
            binding = validate_finite_model(rec["finite_model"], sorts=rec["sorts"], operators=rec["operators"])
            if binding["model_sha256"] != result["model_sha256"]:
                raise SequentError("COUNTERMODEL_SEMANTICS_MISMATCH", "反模型解释与待核验命题显式绑定的有限解释不同")
        if result["countermodel_found"]:
            refuted[tsid] = {
                "step_id": tsid,
                "model_sha256": result["model_sha256"],
                "scope": "declared_finite_model",
                "witness": result["assignment"],
                "checked_assignments": result["checked_assignments"],
                "premises_satisfied": True,
                "conclusion_violated": True,
            }
        else:
            diagnostics.append({
                "step_id": tsid,
                "kind": "COUNTERMODEL_NOT_VERIFIED",
                "reason": "所给赋值未同时满足全部前提并否定结论",
            })
    return refuted


def compute_countermodel_scope(ir: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """区分目标命题反模型、开放前提反例与中间步骤反例，防止作用范围越界放大。"""
    target = result.get("target_step_id", "")
    premises = {step["id"] for step in ir.get("steps", []) if isinstance(step, dict) and step.get("source") == "open_premise"}
    other = {row["step_id"] for row in result.get("refuted_steps", []) if isinstance(row, dict)} - {target}
    return {
        "target_countermodel_found": result.get("verdict") == "REFUTED_BY_COUNTERMODEL",
        "open_premise_steps": sorted(other & premises),
        "intermediate_steps": sorted(other - premises),
    }


def _premise_key(record: dict[str, Any]) -> tuple[Any, ...]:
    """自由变元及其类别保留，约束变元按 α 全等比较，语境声明顺序不计。"""
    ctx = {entry["var"]: entry["sort"] for entry in record["context"]}
    return frozenset(ctx.items()), to_debruijn(record["formula"], ctx)


def _summarize_result(
    target_id: str,
    step_records: dict[str, dict[str, Any]],
    topo_steps: list[str],
    refuted_direct: dict[str, dict[str, Any]],
    unbridged_gaps: list[dict[str, Any]],
    open_premises: dict[str, dict[str, Any]],
    claimed_specs: list[tuple[set[tuple[str, str]], tuple[Any, ...]]],
    claimed_list: list[dict[str, Any]],
    compiled: bool,
    model_digest: str | None,
) -> dict[str, Any]:
    claim = _target_claim_record(target_id, step_records, claimed_list)
    target_cone: set[str] = set()
    stack = [target_id, *[uid for p in claimed_list for uid in p.get("func_uids", ())]]
    while stack:
        sid = stack.pop()
        if sid not in target_cone:
            target_cone.add(sid)
            stack.extend(step_records[sid]["deps"])

    finite_evidence = {
        sid: step_records[sid]["finite_model_verification"]
        for sid in sorted(target_cone)
        if "finite_model_verification" in step_records[sid]
    }
    lean_evidence = {
        sid: step_records[sid]["lean_binding"]
        for sid in sorted(target_cone)
        if "lean_binding" in step_records[sid]
    }
    for sid, ev in finite_evidence.items():
        if sid != target_id and sid not in refuted_direct and ev.get("countermodel_found"):
            refuted_direct[sid] = {
                "step_id": sid,
                "model_sha256": ev.get("model_sha256") or model_digest,
                "scope": "declared_finite_model",
                "witness": ev.get("assignment"),
            }

    # 开放前提样本失效仅界定前提边界（open_premise_steps），不向条件推导下游传播为 REFUTED_DEPENDENCY
    affected_downstream = {sid for sid in refuted_direct if sid not in open_premises or sid == target_id}
    for sid in topo_steps:
        if any(dep in affected_downstream for dep in step_records[sid]["deps"]):
            affected_downstream.add(sid)

    target = step_records[target_id]
    compiled = compiled and all(
        any(f == c_db and ctx <= set(target["ctx"].items()) for ctx, c_db in claimed_specs)
        for f in target["in_dbs"]
    )
    claim_check: dict[str, Any] | None = None
    active_gaps = [g for g in unbridged_gaps if g["step_id"] in target_cone]
    occurrences = [
        *[
            {
                "kind": "UNDECLARED_OPEN_PREMISE",
                "step_id": op["step_id"],
                "context": op["context"],
                "formula": op["sequent_expr"],
            }
            for sid, op in open_premises.items()
            if sid in target_cone
            and not any(
                op["sequent_db"] == c_db and c_items.issubset(set(op["ctx_map"].items()))
                for c_items, c_db in claimed_specs
            )
        ],
        *active_gaps,
    ]
    # 按逻辑前提计数，不按推导图中引用它的节点数计数。原断口明细仍逐条保留。
    distinct: dict[tuple[Any, ...], dict[str, Any]] = {}
    for occurrence in occurrences:
        item = distinct.setdefault(_premise_key(occurrence), {**occurrence, "step_ids": []})
        if occurrence["step_id"] not in item["step_ids"]:
            item["step_ids"].append(occurrence["step_id"])
    deficit = list(distinct.values())

    finite_domain_violation: dict[str, Any] | None = None
    if target_id not in refuted_direct and model_digest is not None:
        try:
            claim_check = evaluate_finite_sequent(target["finite_model"], claim, exhaustive=True)
        except SequentError as gexc:
            if gexc.code != "UNSATISFIED_FINITE_DOMAIN_CONDITION":
                raise
            claim_check = None
            finite_domain_violation = {"code": gexc.code, "message": gexc.message}
        if claim_check is not None and claim_check["countermodel_found"]:
            refuted_direct[target_id] = {
                "step_id": target_id,
                "model_sha256": model_digest,
                "scope": "declared_finite_model",
                "witness": claim_check["assignment"],
            }
            affected_downstream.add(target_id)

    if target_id in refuted_direct:
        verdict = "REFUTED_BY_COUNTERMODEL"
    elif target_id in affected_downstream:
        verdict = "REFUTED_DEPENDENCY"
    elif deficit:
        verdict = "PREMISE_DEFICIT_DETERMINED"
    elif finite_domain_violation is not None:
        verdict = "FINITE_DOMAIN_PRECONDITION_VIOLATED"
    elif model_digest is not None and claim_check is not None:
        if not claim_check["positive_verified"]:
            verdict = "VACUOUS_FINITE_CLAIM"
        elif finite_evidence:
            verdict = "VERIFIED_IN_FINITE_MODEL"
        else:
            verdict = "KERNEL_VERIFIED" if compiled else "GRAPH_TYPECHECKED_UNCOMPILED"
    else:
        verdict = "KERNEL_VERIFIED" if compiled else "GRAPH_TYPECHECKED_UNCOMPILED"

    public_claims = {_premise_key(p): {"context": p["context"], "formula": p["formula"]} for p in claimed_list}
    downgraded = None if (not deficit or target_id in affected_downstream) else {
        "original_claim_status": "UNPROVED_AS_CLAIMED_RELOCKED",
        "context": [{"var": v, "sort": s} for v, s in step_records[target_id]["ctx"].items()],
        "augmented_premises": [
            *public_claims.values(),
            *[{"context": d["context"], "formula": d["formula"]} for key, d in distinct.items()
              if key not in public_claims],
        ],
        "conclusion": step_records[target_id]["out_exp"],
    }
    return {
        "ok": verdict in ("GRAPH_TYPECHECKED_UNCOMPILED", "KERNEL_VERIFIED", "VERIFIED_IN_FINITE_MODEL"),
        "verdict": verdict,
        "target_step_id": target_id,
        "transitive_dependency_cone": sorted(target_cone),
        "finite_model_sha256": model_digest,
        "target_conclusion": step_records[target_id]["out_exp"],
        "deficit_count": len(deficit),
        "deficit": deficit,
        "lean_object_bindings": lean_evidence,
        "finite_model_checks": finite_evidence,
        "finite_target_check": claim_check,
        "finite_domain_violation": finite_domain_violation,
        "unbridged_gaps": active_gaps,
        "refuted_steps": [v for k, v in sorted(refuted_direct.items()) if k in target_cone],
        "affected_downstream_steps": sorted(affected_downstream & target_cone),
        "downgraded_sequent": downgraded,
    }


def _ill_formed(code: str, msg: str, gaps: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "verdict": "ILL_FORMED_GRAPH",
        "lean_signature_verified": False,
        "error_code": code,
        "error": msg,
        "deficit_count": 0,
        "deficit": [],
        "unbridged_gaps": gaps or [],
        "refuted_steps": [],
    }


def _check_standard_rule(
    rule: str,
    rec: dict[str, Any],
    up_steps: list[dict[str, Any]],
    func_defs: dict[str, dict[str, Any]],
    step_open_cones: dict[str, set[str]],
    step_records: dict[str, dict[str, Any]],
    counter: list[int],
) -> str | None:
    ctx, in_exps, in_dbs, out_exp, out_db = (
        rec["ctx"], rec["in_exps"], rec["in_dbs"], rec["out_exp"], rec["out_db"],
    )
    peq = check_prop_eq_rule(rule, in_dbs, out_db)
    if peq is not None:
        return None if peq else f"{rule} 端口不匹配"

    if rule == "eq_subst":
        sv, pat = rec.get("schema_var"), rec.get("exp_schema_pat")
        if len(in_exps) == 2 and in_exps[0][0] == "eq" and sv and pat is not None:
            t1, t2 = in_exps[0][1], in_exps[0][2]
            if (
                to_debruijn(subst_expr(pat, {sv: t1}, counter), ctx) == in_dbs[1]
                and to_debruijn(subst_expr(pat, {sv: t2}, counter), ctx) == out_db
            ):
                return None
        return "eq_subst 模板不匹配"

    if rule == "forall_elim":
        term, t_sort = rec.get("exp_witness"), rec.get("witness_sort")
        if term is not None and len(in_exps) in (1, 2) and in_exps[0][0] == "forall":
            bv, bs, dom_opt, body = in_exps[0][1:]
            if (
                t_sort == bs
                and dom_opt is None
                and len(in_exps) == 1
                and to_debruijn(subst_expr(body, {bv: term}, counter), ctx) == out_db
            ):
                return None
            if (
                t_sort == bs
                and dom_opt is not None
                and len(in_exps) == 2
                and to_debruijn(subst_expr(dom_opt, {bv: term}, counter), ctx) == in_dbs[1]
                and to_debruijn(subst_expr(body, {bv: term}, counter), ctx) == out_db
            ):
                return None
        return "forall_elim 见证项类型或定义域限定前提不匹配"

    if rule == "forall_intro":
        if len(in_dbs) == 0 and len(up_steps) == 1 and out_exp[0] == "forall":
            bv, bs, dom_opt, body = out_exp[1:]
            up_rec = step_records[up_steps[0]["id"]]
            up_ctx = up_rec["ctx"]
            extra = set(up_ctx) - set(ctx)
            if len(extra) == 1 and ctx.items() <= up_ctx.items():
                uv = next(iter(extra))
                if up_ctx[uv] == bs:
                    bad_op = next(
                        (
                            oid
                            for oid in step_open_cones[up_steps[0]["id"]]
                            if uv in step_records[oid]["free_vars"]
                        ),
                        None,
                    )
                    if bad_op is not None:
                        return f"forall_intro 违反特征变元条件：{uv!r} 在未消开放前提或未衔接断口 {bad_op!r} 中自由出现"
                    target_body = ["imp", dom_opt, body] if dom_opt is not None else body
                    if up_rec["out_db"] == to_debruijn(subst_expr(target_body, {bv: ["var", uv]}, counter), up_ctx):
                        return None
        return "forall_intro 语境或主体不匹配"

    if rule in ("forall_domain_narrow", "forall_guard_narrow"):
        if len(in_exps) == 2 and in_exps[0][0] == "forall" and in_exps[1][0] == "forall" and out_exp[0] == "forall":
            v0, s0, g0, b0 = in_exps[0][1:]
            v1, s1, g1, b1 = in_exps[1][1:]
            vo, so, go, bo = out_exp[1:]
            if g0 is None and s0 == s1 == so and g1 is not None and go is not None:
                fv = fresh_var(
                    set(ctx) | set().union(*(vars_in(x, free_only=False) for x in (b0, g1, b1, go, bo))),
                    counter,
                )
                nb = ((fv, so),)
                go_f = subst_expr(go, {vo: ["var", fv]}, counter)
                bo_f = subst_expr(bo, {vo: ["var", fv]}, counter)
                if to_debruijn(subst_expr(b0, {v0: ["var", fv]}, counter), ctx, nb) == (
                    "imp",
                    to_debruijn(go_f, ctx, nb),
                    to_debruijn(subst_expr(g1, {v1: ["var", fv]}, counter), ctx, nb),
                ):
                    if to_debruijn(subst_expr(b1, {v1: ["var", fv]}, counter), ctx, nb) == to_debruijn(bo_f, ctx, nb):
                        return None
        return f"{rule} 仅允许由 D_sub -> D_sup 将全称命题从超域收窄至子域"

    if rule == "exists_intro":
        term, t_sort = rec.get("exp_witness"), rec.get("witness_sort")
        if term is not None and out_exp[0] == "exists":
            bv, bs, dom_opt, body = out_exp[1:]
            if (
                t_sort == bs
                and dom_opt is None
                and len(in_dbs) == 1
                and to_debruijn(subst_expr(body, {bv: term}, counter), ctx) == in_dbs[0]
            ):
                return None
            if (
                t_sort == bs
                and dom_opt is not None
                and len(in_dbs) == 2
                and to_debruijn(subst_expr(dom_opt, {bv: term}, counter), ctx) == in_dbs[0]
                and to_debruijn(subst_expr(body, {bv: term}, counter), ctx) == in_dbs[1]
            ):
                return None
        return "exists_intro 见证项类型或定义域限定前提不匹配"

    if rule == "forall_to_exists_inhabited":
        if len(in_exps) == 2 and in_exps[0][0] == "forall" and in_exps[1][0] == "exists" and out_exp[0] == "exists":
            vf, sf, gf, bf = in_exps[0][1:]
            ve, se, ge, be = in_exps[1][1:]
            if sf == se and to_debruijn(["exists", vf, sf, gf, bf], ctx) == out_db:
                if gf is None:
                    return None
                fv = fresh_var(
                    set(ctx) | vars_in(gf, free_only=False) | vars_in(ge, free_only=False) | vars_in(be, free_only=False),
                    counter,
                )
                nb = ((fv, sf),)
                gf_db = to_debruijn(subst_expr(gf, {vf: ["var", fv]}, counter), ctx, nb)
                if (ge is None and to_debruijn(subst_expr(be, {ve: ["var", fv]}, counter), ctx, nb) == gf_db) or (
                    ge is not None and to_debruijn(subst_expr(ge, {ve: ["var", fv]}, counter), ctx, nb) == gf_db
                ):
                    return None
        return "forall_to_exists_inhabited 缺少受控论域非空存在见证"

    if rule == "def_spec_intro":
        fn, args, arg_sorts = rec.get("def_name"), rec.get("exp_def_args"), rec.get("def_arg_sorts")
        if (
            len(in_dbs) == 0
            and fn in func_defs
            and args is not None
            and len(up_steps) == 1
            and up_steps[0]["id"] == func_defs[fn]["uniqueness_step_id"]
        ):
            fdef = func_defs[fn]
            if len(args) == len(fdef["param_vars"]) and arg_sorts == fdef["arg_sorts"]:
                pmap = dict(zip(fdef["param_vars"], args))
                inst_dcs = [subst_expr(g, pmap, counter) for g in fdef["expanded_domain_conditions"]]
                inst_spec = subst_expr(fdef["expanded_spec"], {**pmap, fdef["result_var"]: ["app", fn, args]}, counter)
                if to_debruijn(seq_formula(inst_dcs, inst_spec), ctx) == out_db:
                    return None
        return "def_spec_intro 唯一性步骤或参数不匹配"

    return f"未知标准签名规则: {rule!r}"


def _require_ir_domain_scope(
    raw: Any,
    label: str,
    *,
    default: str = lexicon_core.DEFAULT_DOMAIN_SCOPE,
) -> str:
    parsed = lexicon_core.normalize_domain_scope(raw, default=default)
    if parsed is None:
        raise SequentError("INVALID_DOMAIN_SCOPE", f"{label} domain_scope 必须为非空字符串")
    return parsed


def _check_scoped_chain_explosion(
    scoped_hyps: dict[str, set[str]],
    catalog: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    if not scoped_hyps or not catalog:
        return []
    conflicts, isolated = lexicon_core.analyze_scoped_mutex_conflicts(
        scoped_hyps,
        {"mutex_hypotheses": catalog.get("mutex_hypotheses") or []},
    )
    if conflicts:
        by_cid = catalog.get("by_cid") or {}
        c0 = conflicts[0]
        na = str((by_cid.get(c0["cid_a"]) or {}).get("name_zh") or c0["cid_a"])
        nb = str((by_cid.get(c0["cid_b"]) or {}).get("name_zh") or c0["cid_b"])
        raise SequentError(
            "CHAIN_HYPOTHESIS_CONTRADICTION",
            f"推导链在重叠作用域 {c0['overlap_scopes']} 内同时包含互斥前提 {na} ({c0['cid_a']}) 与 {nb} ({c0['cid_b']})，触发爆炸原理: {c0.get('reason_zh', '')}",
        )
    return isolated


def evaluate_sequent_ir(
    ir: dict[str, Any],
    project_root: Path,
    *,
    run_lean: bool = False,
    lean_dir: Path | None = None,
    lexicon_dir: Path | None = None,
    lean_runner: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """对 typed_sequent_dag_ir_v1 执行端口 α-全等拼装、前提赤字清算与声明式有限反模型核验。"""
    counter = [0]
    try:
        proj = _require_safe_path(project_root, "项目根目录").resolve()
        eff_lean_dir, eff_lexicon_dir = _resolve_axiom_dirs(lean_dir, lexicon_dir)
        allowed_top = {
            "schema", "subject", "logic_root_only", "pure_math_only", "allowed_hypotheses",
            "concept_cids", "domain_scope", "sorts", "operators", "definitions",
            "claimed_premises", "steps", "target_step_id", "refutation_probes",
            "source_files", "finite_model",
        }
        if not isinstance(ir, dict) or (set(ir.keys()) - allowed_top) or ir.get("schema") != "typed_sequent_dag_ir_v1":
            raise SequentError("INVALID_SCHEMA", "IR 顶层键或 schema 非法（须为 typed_sequent_dag_ir_v1）")
        for lkey in ("sorts", "operators", "definitions", "claimed_premises", "steps", "refutation_probes", "source_files"):
            if not isinstance(ir.get(lkey, []), list):
                raise SequentError("INVALID_SCHEMA", f"顶层字段 {lkey!r} 必须为数组")

        ir_domain_scope = _require_ir_domain_scope(ir.get("domain_scope"), "顶层 IR")
        logic_root_only = ir.get("logic_root_only", False)
        if not isinstance(logic_root_only, bool):
            raise SequentError("INVALID_SCHEMA", "logic_root_only 必须为布尔值")
        pure_math_only = ir.get("pure_math_only", False)
        if not isinstance(pure_math_only, bool):
            raise SequentError("INVALID_SCHEMA", "pure_math_only 必须为布尔值")
        raw_allowed_hyps = ir.get("allowed_hypotheses")
        allowed_hypotheses: set[str] | None = None
        raw_allowed_entries: list[tuple[str, str | None]] = []
        if raw_allowed_hyps is not None:
            if not isinstance(raw_allowed_hyps, list):
                raise SequentError("INVALID_SCHEMA", "allowed_hypotheses 必须为数组")
            allowed_hypotheses = set()
            for entry in raw_allowed_hyps:
                if isinstance(entry, str) and entry.strip():
                    h_clean = entry.strip()
                    allowed_hypotheses.add(h_clean)
                    raw_allowed_entries.append((h_clean, ir_domain_scope if "domain_scope" in ir else None))
                elif isinstance(entry, dict) and set(entry.keys()) <= {"cid", "domain_scope"} and "cid" in entry:
                    raw_c = entry.get("cid")
                    if not isinstance(raw_c, str) or not raw_c.strip():
                        raise SequentError("INVALID_SCHEMA", "allowed_hypotheses 对象元素 cid 必须为非空字符串")
                    e_scope = _require_ir_domain_scope(
                        entry.get("domain_scope"),
                        "allowed_hypotheses[]",
                        default=ir_domain_scope,
                    )
                    h_clean = raw_c.strip()
                    allowed_hypotheses.add(h_clean)
                    raw_allowed_entries.append((h_clean, e_scope))
                else:
                    raise SequentError(
                        "INVALID_SCHEMA",
                        "allowed_hypotheses 元素必须为非空字符串 CID 或 {cid, domain_scope} 对象",
                    )

        needs_catalog = ("concept_cids" in ir) or (allowed_hypotheses is not None) or any(
            isinstance(st, dict)
            and (
                "concept_cids" in st
                or (
                    st.get("source") == "object_proof"
                    and isinstance(st.get("proof"), dict)
                    and st["proof"].get("kind") in ("builtin_lean_theorem", "lean_file")
                )
            )
            for st in ir.get("steps", [])
        )
        catalog: dict[str, Any] | None = (
            _load_axiom_catalog(eff_lean_dir, eff_lexicon_dir) if needs_catalog else None
        )
        explicit_allowed_scopes: dict[str, set[str]] = {}
        if allowed_hypotheses is not None:
            assert catalog is not None
            for hcid in sorted(allowed_hypotheses):
                hnode = (catalog.get("by_cid") or {}).get(hcid)
                if hnode is None or hnode.get("cat") != "H":
                    raise SequentError("INVALID_ALLOWED_HYPOTHESIS", f"allowed_hypotheses 含未知或非 H 类词条: {hcid!r}")
            for hcid, opt_sc in raw_allowed_entries:
                eff_sc = opt_sc if opt_sc is not None else ir_domain_scope
                for exp_h in lexicon_core.expand_hypothesis_cone(
                    [hcid],
                    catalog.get("closure") or {},
                    catalog.get("by_cid") or {},
                ):
                    explicit_allowed_scopes.setdefault(exp_h, set()).add(eff_sc)
            # 传递展开允许假设锥；若显式作用域内已出现重叠互斥则立即阻断
            allowed_hypotheses = set(
                lexicon_core.expand_hypothesis_cone(
                    allowed_hypotheses,
                    catalog.get("closure") or {},
                    catalog.get("by_cid") or {},
                )
            )
            if explicit_allowed_scopes:
                _check_scoped_chain_explosion(explicit_allowed_scopes, catalog)
        referenced_facets: set[str] = set()
        referenced_hyps: set[str] = set()
        scoped_hyps: dict[str, set[str]] = {}
        validated_cids: set[str] = set()
        if "concept_cids" in ir:
            assert catalog is not None
            top_hyps: set[str] = set()
            validated_cids.update(
                _validate_concept_cids(
                    ir["concept_cids"],
                    "顶层 IR",
                    catalog,
                    logic_root_only=logic_root_only,
                    pure_math_only=pure_math_only,
                    allowed_hypotheses=allowed_hypotheses,
                    referenced_facets=referenced_facets,
                    referenced_hyps=top_hyps,
                )
            )
            for h in top_hyps:
                if (
                    h in explicit_allowed_scopes
                    and lexicon_core.DEFAULT_DOMAIN_SCOPE not in explicit_allowed_scopes[h]
                    and ir_domain_scope not in explicit_allowed_scopes[h]
                ):
                    raise SequentError(
                        "UNDECLARED_HYPOTHESIS_CONE",
                        f"顶层 IR 在作用域 {ir_domain_scope!r} 引用假设 {h!r}，越出 allowed_hypotheses 允许的作用域 {sorted(explicit_allowed_scopes[h])}",
                    )
                scoped_hyps.setdefault(h, set()).add(ir_domain_scope)
                referenced_hyps.add(h)

        sorts: set[str] = set()
        for s_item in ir.get("sorts", []):
            if not isinstance(s_item, dict) or set(s_item.keys()) != {"name"}:
                raise SequentError("INVALID_SORT", "类别声明必须仅含 name 字段")
            sname = chk_id(s_item.get("name"), "类别名")
            if sname in sorts:
                raise SequentError("INVALID_SORT", f"重复类别声明: {sname!r}")
            sorts.add(sname)

        ops: dict[str, dict[str, Any]] = {}
        for op in ir.get("operators", []):
            if not isinstance(op, dict) or not (set(op.keys()) <= {"name", "params", "ret_sort", "domain_conditions", "guards"}):
                raise SequentError("INVALID_OPERATOR", "算子声明字段非法")
            oname = chk_id(op.get("name"), "算子名")
            p_ctx = parse_ctx(op.get("params", []), sorts, "算子")
            ret_s = chk_id(op.get("ret_sort"), "返回类别", allow_prop=True)
            if oname in ops or (ret_s != "Prop" and ret_s not in sorts):
                raise SequentError("INVALID_OPERATOR", f"算子 {oname!r} 命名冲突或返回类别未声明")
            raw_dcs = _extract_domain_conditions(op, f"算子 {oname!r}")
            exp_dcs: list[Any] = []
            dc_dbs: set[tuple[Any, ...]] = set()
            for dc in raw_dcs:
                edc, ds = expand_and_check(dc, p_ctx, sorts, ops, {}, {}, dc_dbs, set(), counter)
                if ds != "Prop" or not (vars_in(edc) <= set(p_ctx.keys())):
                    raise SequentError("ILL_FORMED_DOMAIN_CONDITION", f"算子 {oname!r} 定义域限定前提必须为自由变元受控的 Prop")
                exp_dcs.append(edc)
                dc_dbs |= collect_conj_dbs(to_debruijn(edc, p_ctx))
            ops[oname] = {
                "param_vars": list(p_ctx.keys()),
                "param_ctx": p_ctx,
                "arg_sorts": list(p_ctx.values()),
                "ret_sort": ret_s,
                "expanded_domain_conditions": exp_dcs,
            }

        def_by_name: dict[str, dict[str, Any]] = {}
        for d in ir.get("definitions", []):
            if not isinstance(d, dict) or d.get("kind") not in ("predicate", "function"):
                raise SequentError("INVALID_DEF", "保守定义必须声明合法 kind（predicate 或 function）")
            _extract_domain_conditions(d, "保守定义")
            dname = chk_id(d.get("name"), "保守定义名")
            if dname in ops or dname in def_by_name:
                raise SequentError("NON_FRESH_DEF", f"保守定义符号 {dname!r} 非全新符号")
            def_by_name[dname] = d

        def_order: list[str] = []
        visiting: set[str] = set()
        visited: set[str] = set()

        def _apps(ex: Any, depth: int = 0) -> set[str]:
            if depth > MAX_AST_DEPTH or not isinstance(ex, list) or not ex:
                return set()
            if ex[0] == "app" and len(ex) == 3 and isinstance(ex[1], str) and isinstance(ex[2], list):
                return {ex[1]} | (set().union(*(_apps(a, depth + 1) for a in ex[2])) if ex[2] else set())
            return set().union(*(_apps(x, depth + 1) for x in ex[1:] if isinstance(x, list)))

        def _dfs_def(dn: str) -> None:
            if dn in visited:
                return
            if dn in visiting:
                raise SequentError("CYCLIC_CONSERVATIVE_DEF", f"检测到循环保守定义: {dn!r}")
            visiting.add(dn)
            dd = def_by_name[dn]
            raw_dcs = _extract_domain_conditions(dd, f"定义 {dn!r}")
            used_names = _apps(dd.get("body" if dd["kind"] == "predicate" else "spec_body")) | (
                set().union(*(_apps(g) for g in raw_dcs)) if raw_dcs else set()
            )
            for dep in sorted(used_names & set(def_by_name.keys())):
                _dfs_def(dep)
            visiting.remove(dn)
            visited.add(dn)
            def_order.append(dn)

        for dn in def_by_name:
            _dfs_def(dn)

        pred_defs: dict[str, dict[str, Any]] = {}
        func_defs: dict[str, dict[str, Any]] = {}
        for dn in def_order:
            d = def_by_name[dn]
            used_f: set[str] = set()
            p_ctx = parse_ctx(d.get("params", []), sorts, f"定义 {dn}")
            exp_dcs = []
            dc_dbs = set()
            for rdc in _extract_domain_conditions(d, f"定义 {dn!r}"):
                edc, ds = expand_and_check(rdc, p_ctx, sorts, ops, pred_defs, func_defs, dc_dbs, used_f, counter)
                if ds != "Prop" or not (vars_in(edc) <= set(p_ctx.keys())):
                    raise SequentError("ILL_FORMED_DOMAIN_CONDITION", f"定义 {dn!r} 定义域限定前提必须为 Prop")
                exp_dcs.append(edc)
                dc_dbs |= collect_conj_dbs(to_debruijn(edc, p_ctx))
            if d["kind"] == "predicate":
                eb, bs = expand_and_check(d.get("body"), p_ctx, sorts, ops, pred_defs, func_defs, dc_dbs, used_f, counter)
                if bs != "Prop" or not (vars_in(eb) <= set(p_ctx.keys())):
                    raise SequentError("ILL_FORMED_DEF", f"谓词定义 {dn!r} 类型或自由变元越界")
                pred_defs[dn] = {
                    "param_vars": list(p_ctx.keys()),
                    "arg_sorts": list(p_ctx.values()),
                    "expanded_domain_conditions": exp_dcs,
                    "expanded_body": eb,
                    "transitive_funcs": used_f,
                }
            else:
                ret_s = chk_id(d.get("ret_sort"), "返回类别")
                rvar = chk_id(d.get("result_var"), "结果变元")
                uid = chk_id(d.get("uniqueness_step_id"), "唯一性步骤")
                if ret_s not in sorts or rvar in p_ctx:
                    raise SequentError("ILL_FORMED_DEF", f"函数定义 {dn!r} 返回类别或结果变元冲突")
                spec_ctx = {**p_ctx, rvar: ret_s}
                es, ss = expand_and_check(d.get("spec_body"), spec_ctx, sorts, ops, pred_defs, func_defs, dc_dbs, used_f, counter)
                if ss != "Prop" or not (vars_in(es) <= set(spec_ctx.keys())):
                    raise SequentError("ILL_FORMED_DEF", f"函数定义 {dn!r} 特征公式自由变元越界")
                func_defs[dn] = {
                    "param_vars": list(p_ctx.keys()),
                    "param_ctx": p_ctx,
                    "arg_sorts": list(p_ctx.values()),
                    "ret_sort": ret_s,
                    "result_var": rvar,
                    "expanded_domain_conditions": exp_dcs,
                    "expanded_spec": es,
                    "uniqueness_step_id": uid,
                    "transitive_funcs": used_f,
                }

        symbols = {**ops, **func_defs}
        model_digest = (
            validate_finite_model(ir.get("finite_model"), sorts=sorted(sorts), operators=symbols)["model_sha256"]
            if "finite_model" in ir
            else None
        )
        finite_model = ir.get("finite_model")

        raw_steps = ir.get("steps", [])
        if not raw_steps:
            raise SequentError("EMPTY_STEPS", "推导图至少需要一个步骤节点")
        steps_by_id: dict[str, dict[str, Any]] = {}
        step_ctxs: dict[str, dict[str, str]] = {}
        step_dscopes: dict[str, str] = {}
        for st in raw_steps:
            if not isinstance(st, dict) or (set(st.keys()) - _STEP_KEYS):
                raise SequentError("INVALID_STEP", f"步骤节点结构或字段非法: {st!r}")
            sid = chk_id(st.get("id"), "步骤 ID")
            raw_src = st.get("source")
            raw_rule = st.get("rule")
            if sid in steps_by_id or not isinstance(raw_src, str) or raw_src not in _STEP_SOURCES:
                raise SequentError("INVALID_STEP", f"步骤 {sid!r} ID 重复或 source 非法")
            if raw_rule is not None and not isinstance(raw_rule, str):
                raise SequentError("INVALID_STEP", f"步骤 {sid!r} rule 必须为字符串")
            st_dscope = _require_ir_domain_scope(st.get("domain_scope"), f"步骤 {sid!r}", default=ir_domain_scope)
            step_dscopes[sid] = st_dscope
            steps_by_id[sid] = st
            step_ctxs[sid] = parse_ctx(st.get("context", []), sorts, f"步骤 {sid}")
            if "concept_cids" in st:
                assert catalog is not None
                step_c_hyps: set[str] = set()
                validated_cids.update(
                    _validate_concept_cids(
                        st["concept_cids"],
                        f"步骤 {sid!r}",
                        catalog,
                        logic_root_only=logic_root_only,
                        pure_math_only=pure_math_only,
                        allowed_hypotheses=allowed_hypotheses,
                        referenced_facets=referenced_facets,
                        referenced_hyps=step_c_hyps,
                    )
                )
                for h in step_c_hyps:
                    if (
                        h in explicit_allowed_scopes
                        and lexicon_core.DEFAULT_DOMAIN_SCOPE not in explicit_allowed_scopes[h]
                        and st_dscope not in explicit_allowed_scopes[h]
                    ):
                        raise SequentError(
                            "UNDECLARED_HYPOTHESIS_CONE",
                            f"步骤 {sid!r} 在作用域 {st_dscope!r} 引用假设 {h!r}，越出 allowed_hypotheses 允许的作用域 {sorted(explicit_allowed_scopes[h])}",
                        )
                    scoped_hyps.setdefault(h, set()).add(st_dscope)
                    referenced_hyps.add(h)
        _check_scoped_chain_explosion({**explicit_allowed_scopes, **{k: scoped_hyps[k] | explicit_allowed_scopes.get(k, set()) for k in scoped_hyps}}, catalog)

        target_id = chk_id(ir.get("target_step_id"), "目标步骤 ID")
        if target_id not in steps_by_id:
            raise SequentError("MISSING_TARGET_STEP", f"目标步骤 {target_id!r} 不存在")

        step_records: dict[str, dict[str, Any]] = {}
        for sid, st in steps_by_id.items():
            s_ctx = step_ctxs[sid]
            raw_ins = st.get("inputs", [])
            up_ids = st.get("input_steps", [])
            if (
                not isinstance(raw_ins, list)
                or not isinstance(up_ids, list)
                or (st["source"] == "open_premise" and (up_ids or raw_ins))
            ):
                raise SequentError("INVALID_STEP", f"步骤 {sid!r} 入参列表非法，或 open_premise 违规携带 inputs / input_steps")
            if any(not isinstance(u, str) or u not in steps_by_id for u in up_ids):
                raise SequentError("UNKNOWN_UPSTREAM_STEP", f"步骤 {sid!r} 引用未知上游步骤")
            is_meta_unary = st["source"] == "standard_sig" and st.get("rule") in ("forall_intro", "def_spec_intro")
            if st["source"] != "open_premise" and (
                (len(up_ids) != 1 or len(raw_ins) != 0) if is_meta_unary else len(up_ids) != len(raw_ins)
            ):
                raise SequentError("PORT_ARITY_MISMATCH", f"步骤 {sid!r} input_steps 与 inputs 数量不符合规则元数")

            used_f: set[str] = set()
            avail_c: set[tuple[Any, ...]] = set()
            exp_ins: list[Any] = []
            db_ins: list[tuple[Any, ...]] = []
            fn_calls: list[tuple[str, list[Any], tuple[tuple[str, str], ...]]] = []
            for inp in raw_ins:
                ei, si = expand_and_check(
                    inp, s_ctx, sorts, ops, pred_defs, func_defs,
                    avail_c, used_f, counter, fn_calls=fn_calls,
                )
                if si != "Prop":
                    raise SequentError("SORT_MISMATCH", f"步骤 {sid!r} 入参必须为 Prop")
                dbi = to_debruijn(ei, s_ctx)
                exp_ins.append(ei)
                db_ins.append(dbi)
                avail_c |= collect_conj_dbs(dbi)
            out_c = (
                avail_c
                if (st["source"] == "object_proof" or (st["source"] == "standard_sig" and st.get("rule") in _HYP_DOMAIN_RULES))
                else set()
            )
            eo, so = expand_and_check(
                st.get("output"), s_ctx, sorts, ops, pred_defs, func_defs,
                out_c, used_f, counter, fn_calls=fn_calls,
            )
            if so != "Prop":
                raise SequentError("SORT_MISMATCH", f"步骤 {sid!r} 输出必须为 Prop")

            rec: dict[str, Any] = {
                "ctx": s_ctx,
                "sorts": sorted(sorts),
                "operators": symbols,
                "base_ops": ops,
                "in_exps": exp_ins,
                "in_dbs": db_ins,
                "out_exp": eo,
                "out_db": to_debruijn(eo, s_ctx),
                "port_insts": [],
                "fn_calls": fn_calls,
            }
            if model_digest is not None:
                rec["finite_model"] = finite_model

            if not is_meta_unary:
                raw_insts = st.get("instantiations")
                if raw_insts is not None and (
                    not isinstance(raw_insts, list)
                    or len(raw_insts) != len(up_ids)
                    or any(not isinstance(m, dict) for m in raw_insts)
                ):
                    raise SequentError("INVALID_INSTANTIATION", f"步骤 {sid!r} instantiations 必须为与 input_steps 等长的字典数组")
                inst_list = raw_insts if raw_insts is not None else [{} for _ in up_ids]
                port_c: set[tuple[Any, ...]] = set()
                for idx, (up_id, inst_map) in enumerate(zip(up_ids, inst_list)):
                    if set(inst_map.keys()) - set(step_ctxs[up_id].keys()):
                        raise SequentError("INVALID_INSTANTIATION", f"步骤 {sid!r} 代换包含未知上游变元")
                    smap: dict[str, Any] = {}
                    perr: str | None = None
                    for v_up, sort_up in step_ctxs[up_id].items():
                        try:
                            et, st_t = expand_and_check(
                                inst_map.get(v_up, ["var", v_up]),
                                s_ctx, sorts, ops, pred_defs, func_defs,
                                set(port_c), used_f, counter, fn_calls=fn_calls,
                            )
                            if st_t != sort_up:
                                perr = f"端口代换变元 {v_up!r} 类别失配"
                                break
                            smap[v_up] = et
                        except SequentError as gexc:
                            perr = gexc.message
                            break
                    rec["port_insts"].append((smap, perr))
                    port_c |= collect_conj_dbs(db_ins[idx])
            elif st.get("instantiations") is not None:
                raise SequentError("INVALID_INSTANTIATION", f"步骤 {sid!r} 规则禁止携带 instantiations")

            if st.get("witness_term") is not None:
                rec["exp_witness"], rec["witness_sort"] = expand_and_check(
                    st["witness_term"], s_ctx, sorts, ops, pred_defs, func_defs,
                    avail_c, used_f, counter, fn_calls=fn_calls,
                )
            if st["source"] == "standard_sig" and st.get("rule") == "eq_subst" and len(exp_ins) >= 1 and exp_ins[0][0] == "eq":
                sv = chk_id(st.get("schema_var"), "替换模式变元")
                if sv in s_ctx:
                    raise SequentError("INVALID_SCHEMA_VAR", f"替换模式变元 {sv!r} 禁止与语境变元重名")
                _, eq_s = expand_and_check(exp_ins[0][1], s_ctx, sorts, ops, pred_defs, func_defs, avail_c, used_f, counter)
                epat, sp = expand_and_check(
                    st.get("schema_pattern"), {**s_ctx, sv: eq_s}, sorts, ops, pred_defs, func_defs,
                    avail_c, used_f, counter, fn_calls=fn_calls,
                )
                if sp != "Prop":
                    raise SequentError("SORT_MISMATCH", "eq_subst 模式必须为 Prop")
                rec["schema_var"], rec["exp_schema_pat"], rec["eq_sort"] = sv, epat, eq_s
            if st["source"] == "standard_sig" and st.get("rule") == "def_spec_intro":
                fn = chk_id(st.get("def_name"), "保守函数名")
                dargs = st.get("def_args")
                if fn not in func_defs or not isinstance(dargs, list):
                    raise SequentError("ILL_FORMED_DEF_INTRO", f"步骤 {sid!r} 引用未声明保守函数或缺失 def_args 数组")
                used_f.add(fn)
                used_f.update(func_defs[fn]["transitive_funcs"])
                pairs = [
                    expand_and_check(da, s_ctx, sorts, ops, pred_defs, func_defs, set(), used_f, counter, fn_calls=fn_calls)
                    for da in dargs
                ]
                exp_da = [p[0] for p in pairs]
                fn_calls.append((fn, exp_da, ()))
                rec["def_name"] = fn
                rec["exp_def_args"] = exp_da
                rec["def_arg_sorts"] = [p[1] for p in pairs]

            deps = list(up_ids) + [func_defs[fn]["uniqueness_step_id"] for fn in sorted(used_f) if fn in func_defs]
            if any(uid not in steps_by_id for uid in deps):
                raise SequentError("UNKNOWN_UPSTREAM_STEP", f"步骤 {sid!r} 引用未知唯一性步骤")
            step_fvs = vars_in(eo) | (set().union(*(vars_in(e) for e in exp_ins)) if exp_ins else set())
            if rec.get("exp_witness") is not None:
                step_fvs |= vars_in(rec["exp_witness"])
            if rec.get("exp_schema_pat") is not None:
                step_fvs |= vars_in(rec["exp_schema_pat"]) - {rec["schema_var"]}
            if rec.get("exp_def_args"):
                step_fvs |= set().union(*(vars_in(a) for a in rec["exp_def_args"]))
            rec.update({"used_funcs": used_f, "deps": deps, "up_ids": up_ids, "free_vars": step_fvs})
            step_records[sid] = rec

        for fn, fdef in func_defs.items():
            uid = fdef["uniqueness_step_id"]
            if uid not in step_records:
                raise SequentError("UNKNOWN_UPSTREAM_STEP", f"函数定义 {fn!r} 引用未知唯一性步骤 {uid!r}")
            urec = step_records[uid]
            req_u = seq_formula(
                fdef["expanded_domain_conditions"],
                ["exists_unique", fdef["result_var"], fdef["ret_sort"], None, fdef["expanded_spec"]],
            )
            alpha_map = dict(zip(fdef["param_vars"], [["var", uv] for uv in urec["ctx"]]))
            if (
                urec["in_dbs"]
                or list(urec["ctx"].values()) != fdef["arg_sorts"]
                or urec["out_db"] != to_debruijn(subst_expr(req_u, alpha_map, counter), urec["ctx"])
                or fn in urec["used_funcs"]
            ):
                raise SequentError("MISSING_UNIQUENESS_PROOF", f"函数定义 {fn!r} 唯一性步骤未证成匹配的 ∃! 命题")

        topo_steps: list[str] = []
        s_visiting: set[str] = set()
        s_visited: set[str] = set()

        def _dfs_step(sid: str) -> None:
            if sid in s_visited:
                return
            if sid in s_visiting:
                raise SequentError("CYCLIC_DERIVATION_DAG", f"检测到循环推导图边: {sid!r}")
            s_visiting.add(sid)
            for dep in step_records[sid]["deps"]:
                _dfs_step(dep)
            s_visiting.remove(sid)
            s_visited.add(sid)
            topo_steps.append(sid)

        for sid in steps_by_id:
            _dfs_step(sid)

        has_lean_object_proof = any(
            st.get("source") == "object_proof"
            and isinstance(st.get("proof"), dict)
            and st["proof"].get("kind") in ("lean_file", "builtin_lean_theorem")
            for st in steps_by_id.values()
        )
        replayed = False
        if run_lean and lean_runner is None:
            return _ill_formed("LEAN_RUNNER_REQUIRED", "请求内核重放时必须提供 Lean 核验入口")
        if lean_runner is not None and (run_lean or has_lean_object_proof):
            builtin_audit = lean_runner(run_lean=(run_lean and not has_lean_object_proof))
            if builtin_audit.get("ok") is not True:
                return _ill_formed(
                    "LEAN_SIGNATURE_AUDIT_FAILED",
                    f"内置 Lean 4.36.0 签名模块未通过一致性校验: {builtin_audit.get('error', '')}",
                )
            if run_lean and not has_lean_object_proof:
                kernel = builtin_audit.get("kernel_report")
                replayed = (builtin_audit.get("lean_executed") is True and isinstance(kernel, dict)
                            and kernel.get("ok") is True)
                if not replayed:
                    return _ill_formed("LEAN_SIGNATURE_AUDIT_FAILED", "缺少实际内核重放成功的证据")

        builtin_hashes = _collect_builtin_lean_hashes(eff_lean_dir)
        target_object_compiled = False
        unbridged_gaps: list[dict[str, Any]] = []
        open_premises: dict[str, dict[str, Any]] = {}
        step_open_cones: dict[str, set[str]] = {}
        step_finite_cones: dict[str, set[str]] = {}

        for sid in topo_steps:
            st = steps_by_id[sid]
            rec = step_records[sid]
            st_ctx_raw = st.get("context", [])
            cone = set().union(*(step_open_cones[d] for d in rec["deps"])) if rec["deps"] else set()
            f_cone = set().union(*(step_finite_cones[d] for d in rec["deps"])) if rec["deps"] else set()

            for fn, call_args, call_bstack in rec["fn_calls"]:
                uid = func_defs[fn]["uniqueness_step_id"]
                u_ctx = step_records[uid]["ctx"]
                u_open = step_open_cones[uid]
                u_fvs = set().union(*(step_records[oid]["free_vars"] for oid in u_open)) if u_open else set()
                if not (u_fvs <= set(u_ctx.keys())):
                    raise SequentError("MISSING_UNIQUENESS_PROOF", f"函数定义 {fn!r} 唯一性步骤依赖含额外自由变元的未消前提")
                bvars = {bv for bv, _ in call_bstack}
                if any(
                    uv in u_fvs and (ca != ["var", uv] or uv in bvars or rec["ctx"].get(uv) != u_ctx[uv])
                    for uv, ca in zip(u_ctx.keys(), call_args)
                ):
                    unbridged_gaps.append({
                        "gap_id": f"gap:{sid}:fn:{fn}",
                        "step_id": sid,
                        "kind": "PORT_MISMATCH",
                        "reason": f"保守函数 {fn!r} 的唯一性前提含未全称闭合自由形参，禁止实例化至异名或受约束实参",
                        "context": st_ctx_raw,
                        "formula": rec["out_exp"],
                    })
                    cone.add(sid)

            for idx, (up_id, (smap, port_err)) in enumerate(zip(rec["up_ids"], rec["port_insts"])):
                up_rec = step_records[up_id]
                bridge_f: Any = rec["in_exps"][idx]
                if port_err is None and step_open_cones[up_id]:
                    open_fvs = set().union(*(step_records[oid]["free_vars"] for oid in step_open_cones[up_id]))
                    bad_v = next((v for v in up_rec["ctx"] if v in open_fvs and smap.get(v) != ["var", v]), None)
                    if bad_v is not None:
                        port_err = f"禁止对未消开放前提或未衔接断口中的自由变元 {bad_v!r} 做非恒等代换"
                if port_err is None:
                    inst_up = subst_expr(up_rec["out_exp"], smap, counter)
                    bridge_f = ["imp", inst_up, rec["in_exps"][idx]]
                    if to_debruijn(inst_up, rec["ctx"]) != rec["in_dbs"][idx]:
                        port_err = "上游输出与下游入参 α-规范形不全等"
                if port_err is not None:
                    rec["free_vars"] |= vars_in(bridge_f)
                    unbridged_gaps.append({
                        "gap_id": f"gap:{sid}:port{idx}",
                        "step_id": sid,
                        "kind": "PORT_MISMATCH",
                        "reason": port_err,
                        "from_step": up_id,
                        "context": st_ctx_raw,
                        "formula": bridge_f,
                        "expected_input": rec["in_exps"][idx],
                        "upstream_output": up_rec["out_exp"],
                    })
                    cone.add(sid)

            if st["source"] == "open_premise":
                open_premises[sid] = {
                    "step_id": sid,
                    "context": st_ctx_raw,
                    "ctx_map": rec["ctx"],
                    "sequent_expr": rec["out_exp"],
                    "sequent_db": rec["out_db"],
                }
                cone.add(sid)
            elif st["source"] == "standard_sig":
                rule = str(st.get("rule") or "")
                err = (
                    _check_standard_rule(
                        rule, rec, [steps_by_id[u] for u in rec["up_ids"]],
                        func_defs, step_open_cones, step_records, counter,
                    )
                    if rule in _STANDARD_RULES
                    else f"未知标准规则 {rule!r}"
                )
                if err is not None:
                    unbridged_gaps.append({
                        "gap_id": f"gap:{sid}:rule",
                        "step_id": sid,
                        "kind": "RULE_PORT_MISMATCH",
                        "reason": err,
                        "rule": rule,
                        "context": st_ctx_raw,
                        "formula": seq_formula(rec["in_exps"], rec["out_exp"]),
                        "inputs": rec["in_exps"],
                        "output": rec["out_exp"],
                    })
                    cone.add(sid)
            elif st["source"] == "object_proof":
                if isinstance(st.get("proof"), dict) and st["proof"].get("kind") == "finite_model":
                    f_cone.add(sid)
                rec["unclosed_def_funcs"] = {
                    fn
                    for fn, df in func_defs.items()
                    if (df["uniqueness_step_id"] not in step_open_cones)
                    or bool(step_open_cones[df["uniqueness_step_id"]])
                    or bool(step_finite_cones.get(df["uniqueness_step_id"]))
                }
                step_op_hyps: set[str] = set()
                op_gap, compiled_ok = _verify_object_proof_step(
                    sid, st, rec, proj, builtin_hashes,
                    run_lean=run_lean, lean_runner=lean_runner,
                    catalog=catalog,
                    logic_root_only=logic_root_only,
                    pure_math_only=pure_math_only,
                    allowed_hypotheses=allowed_hypotheses,
                    referenced_facets=referenced_facets,
                    referenced_hyps=step_op_hyps,
                )
                st_dscope = step_dscopes[sid]
                for h in step_op_hyps:
                    if (
                        h in explicit_allowed_scopes
                        and lexicon_core.DEFAULT_DOMAIN_SCOPE not in explicit_allowed_scopes[h]
                        and st_dscope not in explicit_allowed_scopes[h]
                    ):
                        raise SequentError(
                            "UNDECLARED_HYPOTHESIS_CONE",
                            f"步骤 {sid!r} 在作用域 {st_dscope!r} 引用假设 {h!r}，越出 allowed_hypotheses 允许的作用域 {sorted(explicit_allowed_scopes[h])}",
                        )
                    scoped_hyps.setdefault(h, set()).add(st_dscope)
                    referenced_hyps.add(h)
                if op_gap is not None:
                    unbridged_gaps.append(op_gap)
                    cone.add(sid)
                if sid == target_id:
                    target_object_compiled = compiled_ok and op_gap is None
            step_open_cones[sid] = cone
            step_finite_cones[sid] = f_cone

        def _merged_ir_hyp_scopes() -> dict[str, set[str]]:
            merged: dict[str, set[str]] = {}
            for hk, sset in scoped_hyps.items():
                merged.setdefault(hk, set()).update(sset)
            for hk, sset in explicit_allowed_scopes.items():
                merged.setdefault(hk, set()).update(sset)
            for hk in (allowed_hypotheses or set()):
                if hk not in merged:
                    merged[hk] = {ir_domain_scope}
            return merged

        domain_isolated_pairs = _check_scoped_chain_explosion(_merged_ir_hyp_scopes(), catalog)

        claimed_specs: list[tuple[set[tuple[str, str]], tuple[Any, ...]]] = []
        claimed_list: list[dict[str, Any]] = []
        for idx, cp in enumerate(ir.get("claimed_premises", [])):
            if not isinstance(cp, dict) or set(cp.keys()) != {"context", "formula"}:
                raise SequentError("INVALID_CLAIMED_PREMISE", "claimed_premises 元素必须仅含 context 与 formula")
            c_ctx = parse_ctx(cp.get("context", []), sorts, f"宣称前提 #{idx}")
            used: set[str] = set()
            ce, cs = expand_and_check(cp.get("formula"), c_ctx, sorts, ops, pred_defs, func_defs, set(), used, counter)
            if cs != "Prop":
                raise SequentError("SORT_MISMATCH", "宣称前提公式必须为 Prop")
            claimed_specs.append((set(c_ctx.items()), to_debruijn(ce, c_ctx)))
            claimed_list.append({
                "context": cp.get("context", []),
                "formula": ce,
                "used_funcs": used,
                "func_uids": [func_defs[fn]["uniqueness_step_id"] for fn in sorted(used) if fn in func_defs],
            })

        probes = ir.get("refutation_probes", [])
        diagnostics: list[dict[str, Any]] = []
        witness_records = _build_witness_records(target_id, step_records, claimed_list, open_premises, step_open_cones, probes)
        refuted_direct = _verify_refutation_probes(probes, steps_by_id, witness_records, diagnostics)
        result = _summarize_result(
            target_id, step_records, topo_steps, refuted_direct, unbridged_gaps,
            open_premises, claimed_specs, claimed_list, target_object_compiled, model_digest,
        )
        result["witness_diagnostics"] = diagnostics
        dag_compiled = False
        if (
            run_lean
            and lean_runner is not None
            and (replayed or has_lean_object_proof)
            and result["verdict"] == "GRAPH_TYPECHECKED_UNCOMPILED"
            and not result.get("finite_model_checks")
        ):
            dag_res = _compile_dag_to_lean(
                target_id,
                topo_steps,
                steps_by_id,
                step_records,
                open_premises,
                claimed_specs,
                claimed_list,
                ops,
                func_defs,
                lean_runner,
            )
            dag_cae_consts = dag_res.get("used_cae_constants") or ()
            if dag_cae_consts:
                dag_catalog = catalog if catalog is not None else _load_axiom_catalog(eff_lean_dir, eff_lexicon_dir)
                dag_hyps: set[str] = set()
                for used_c in dag_cae_consts:
                    sym_fac, sym_hyps = sequent_lean._resolve_cae_symbol_meta(used_c, dag_catalog)
                    sequent_lean._enforce_policy_on_symbol(
                        used_c,
                        sym_fac,
                        sym_hyps,
                        "组合 DAG 内核重放依赖",
                        logic_root_only=logic_root_only,
                        pure_math_only=pure_math_only,
                        allowed_hypotheses=allowed_hypotheses,
                        referenced_facets=referenced_facets,
                        referenced_hyps=dag_hyps,
                        catalog=dag_catalog,
                    )
                for dh in dag_hyps:
                    if (
                        dh in explicit_allowed_scopes
                        and lexicon_core.DEFAULT_DOMAIN_SCOPE not in explicit_allowed_scopes[dh]
                        and ir_domain_scope not in explicit_allowed_scopes[dh]
                    ):
                        raise SequentError(
                            "UNDECLARED_HYPOTHESIS_CONE",
                            f"组合 DAG 内核重放在作用域 {ir_domain_scope!r} 引用假设 {dh!r}，越出 allowed_hypotheses 允许的作用域 {sorted(explicit_allowed_scopes[dh])}",
                        )
                    referenced_hyps.add(dh)
                    scoped_hyps.setdefault(dh, set()).add(ir_domain_scope)
                domain_isolated_pairs = _check_scoped_chain_explosion(_merged_ir_hyp_scopes(), dag_catalog)
            if logic_root_only and dag_res.get("used_arith_carriers"):
                raise SequentError(
                    "LOGIC_ROOT_CARRIER_LEAK",
                    f"组合 DAG 内核重放检测到算术或有限载体泄露: {dag_res['used_arith_carriers']}",
                )
            result["lean_dag_proof"] = dag_res
            if dag_res.get("compiled"):
                dag_compiled = True
                result["verdict"] = "KERNEL_VERIFIED"
                result["ok"] = True
        result["lean_signature_verified"] = replayed or dag_compiled or bool(result["lean_object_bindings"])
        if validated_cids:
            result["validated_concept_cids"] = sorted(validated_cids)
        referenced_obj_cids: set[str] = set()
        for st_obj in steps_by_id.values():
            if st_obj.get("source") == "object_proof" and isinstance(st_obj.get("proof"), dict):
                pr_obj = st_obj["proof"]
                for sym_str in (str(pr_obj.get("theorem") or ""), str(pr_obj.get("lean_adapter") or "")):
                    for cae_sym in sequent_lean._CAE_SYMBOL_RE.findall(sym_str):
                        referenced_obj_cids.update(sequent_lean._resolve_cae_symbol_cids(cae_sym, catalog))
        for sid_rec in step_records.values():
            pinfo_rec = sid_rec.get("_lean_proof_info")
            if isinstance(pinfo_rec, dict) and isinstance(pinfo_rec.get("source_text"), str):
                no_c_txt = sequent_lean._strip_lean_comments_only(pinfo_rec["source_text"])
                for cae_sym in sequent_lean._CAE_SYMBOL_RE.findall(no_c_txt):
                    referenced_obj_cids.update(sequent_lean._resolve_cae_symbol_cids(cae_sym, catalog))
        if isinstance(result.get("lean_dag_proof"), dict):
            for used_c in result["lean_dag_proof"].get("used_cae_constants") or ():
                referenced_obj_cids.update(sequent_lean._resolve_cae_symbol_cids(str(used_c), catalog))
        diag_cids = set(validated_cids) | set(referenced_hyps) | referenced_obj_cids
        if diag_cids and catalog is not None:
            c_closure = catalog.get("closure") or {}
            c_up = {
                c: set(
                    (c_closure.get(c) or {}).get(
                        "logic_upstream_cids",
                        (c_closure.get(c) or {}).get("upstream_cids") or (),
                    )
                ) | {c}
                for c in diag_cids
            }
            hit_gaps: list[dict[str, str]] = []
            for g in catalog.get("epistemic_gaps") or ():
                fc, tc = g["from_cid"], g["to_cid"]
                if any(fc in c_up[a] and tc not in c_up[a] for a in diag_cids) and any(
                    tc in c_up[b] and fc not in c_up[b] for b in diag_cids
                ):
                    hit_gaps.append(g)
            hit_non_ents: list[dict[str, str]] = []
            for ne in catalog.get("proven_non_entailments") or ():
                fc, tc = ne["from_cid"], ne["to_cid"]
                if any(fc in c_up[a] and tc not in c_up[a] for a in diag_cids) and any(
                    tc in c_up[b] and fc not in c_up[b] for b in diag_cids
                ):
                    hit_non_ents.append(ne)
            if hit_gaps:
                result["epistemic_gap_diagnostics"] = hit_gaps
            if hit_non_ents:
                result["proven_non_entailment_diagnostics"] = hit_non_ents
        if referenced_facets:
            result["referenced_facets"] = sorted(referenced_facets)
        if referenced_hyps:
            result["inherited_hypotheses"] = sorted(referenced_hyps)
            result["hypothesis_domain_scopes"] = {
                h: sorted(scoped_hyps.get(h, {ir_domain_scope}))
                for h in sorted(referenced_hyps)
            }
        if domain_isolated_pairs:
            result["domain_isolated_mutex_pairs"] = domain_isolated_pairs
        if result.get("refuted_steps"):
            result["countermodel_scope"] = compute_countermodel_scope(ir, result)
        return result
    except SequentError as exc:
        return _ill_formed(exc.code, exc.message)


def _packet_target(ir: dict[str, Any]) -> str:
    for key in ("sorts", "operators", "definitions", "claimed_premises", "steps"):
        items = ir.get(key, [])
        if not isinstance(items, list):
            raise SequentError("INVALID_SCHEMA", f"顶层字段 {key!r} 必须为数组")
        if key != "steps" and not all(isinstance(item, dict) for item in items):
            raise SequentError("INVALID_SCHEMA", f"顶层字段 {key!r} 含非对象条目")
    steps = ir.get("steps", [])
    if not steps:
        raise SequentError("EMPTY_STEPS", "推导图至少需要一个步骤节点")
    ids: set[str] = set()
    for step in steps:
        if not isinstance(step, dict):
            raise SequentError("INVALID_STEP", "步骤节点必须为对象")
        sid = chk_id(step.get("id"), "步骤 ID")
        if sid in ids:
            raise SequentError("INVALID_STEP", f"步骤 {sid!r} ID 重复")
        ids.add(sid)
    target = chk_id(ir.get("target_step_id"), "目标步骤 ID")
    if target not in ids:
        raise SequentError("MISSING_TARGET_STEP", f"目标步骤 {target!r} 不存在")
    return target


def _packet_json(document: dict[str, Any]) -> tuple[str, str]:
    try:
        text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
        return text, hashlib.sha256(text.encode("utf-8")).hexdigest()
    except (ValueError, RecursionError) as exc:
        raise SequentError("INVALID_JSON", "保真包内容无法序列化为有效 UTF-8 JSON") from exc


def _normalize_public_entry_domain_conditions(entry: dict[str, Any], allowed_keys: tuple[str, ...]) -> dict[str, Any]:
    out = {k: v for k, v in entry.items() if k in allowed_keys and k not in ("domain_conditions", "guards")}
    if "domain_conditions" in entry or "guards" in entry:
        out["domain_conditions"] = _extract_domain_conditions(entry, "公开视图条目")
    return out


def export_faithfulness_packet(ir_path: Path, project_root: Path, output_dir: Path) -> dict[str, Any]:
    """导出剥离内核结论与探针结果的净室翻译保真核对包（防稻草人放大与防私自补前提美化）。"""
    ir_file = _require_safe_path(ir_path, "IR 文件")
    proj = _require_safe_path(project_root, "项目根目录").resolve()
    out_root = _require_safe_path(output_dir, "保真包输出目录").resolve()
    if out_root == proj or proj in out_root.parents or out_root in proj.parents:
        raise SequentError("PACKET_OVERLAPS_PROJECT", "净室保真包输出目录禁止与项目目录重叠或互为父子")
    if out_root.exists() and (not out_root.is_dir() or any(out_root.iterdir())):
        raise SequentError("NON_EMPTY_PACKET_DIR", "净室保真包输出目录必须为全新或空目录，防止残留旧文件")
    if not core.win_fs_path(ir_file).is_file():
        raise SequentError("MISSING_IR_FILE", f"IR 文件不存在: {ir_file}")

    try:
        ir_raw = core.read_bounded_bytes(ir_file, 8 * 1024 * 1024)
    except (ValueError, OSError) as exc:
        raise SequentError("INVALID_IR_FILE", f"IR 文件不可安全读取或超过 8 MiB 上限: {exc}") from exc
    ir = load_strict_json(ir_raw, label="IR 文件")
    allowed_top = {
        "schema", "subject", "logic_root_only", "pure_math_only", "allowed_hypotheses",
        "concept_cids", "domain_scope", "sorts", "operators", "definitions",
        "claimed_premises", "steps", "target_step_id", "refutation_probes",
        "source_files", "finite_model",
    }
    if (set(ir.keys()) - allowed_top) or ir.get("schema") != "typed_sequent_dag_ir_v1":
        raise SequentError("INVALID_SCHEMA", "IR 文件顶层键或 schema 非法（须为 typed_sequent_dag_ir_v1）")
    target = _packet_target(ir)

    src_files = ir.get("source_files", [])
    if not isinstance(src_files, list):
        raise SequentError("INVALID_SOURCE_FILE", "source_files 必须为数组")
    sources: list[tuple[str, Path]] = []
    for rel in src_files:
        if not isinstance(rel, str) or not rel or "\0" in rel or ".." in Path(rel).parts or Path(rel).anchor:
            raise SequentError("INVALID_SOURCE_FILE", f"非法原文相对路径: {rel!r}")
        src_p = _require_safe_path(proj / rel, "原文文件").resolve()
        if not src_p.is_relative_to(proj) or not src_p.is_file():
            raise SequentError("INVALID_SOURCE_FILE", f"原文文件越界或不存在: {rel!r}")
        sources.append((rel, src_p))

    kept_op_keys = ("name", "params", "ret_sort", "domain_conditions", "guards")
    kept_def_keys = (
        "kind", "name", "params", "domain_conditions", "guards",
        "body", "ret_sort", "result_var", "spec_body", "uniqueness_step_id",
    )
    kept_step_keys = (
        "id", "context", "inputs", "output", "source", "rule", "input_steps",
        "instantiations", "witness_term", "schema_var", "schema_pattern",
        "def_name", "def_args", "concept_cids", "domain_scope",
    )
    pkt_sorts: set[str] = set()
    norm_sorts: list[dict[str, str]] = []
    for s_item in ir.get("sorts", []):
        if set(s_item.keys()) != {"name"}:
            raise SequentError("INVALID_SORT", "类别声明必须仅含 name 字段")
        sname = chk_id(s_item.get("name"), "类别名")
        if sname in pkt_sorts:
            raise SequentError("INVALID_SORT", f"重复类别声明: {sname!r}")
        pkt_sorts.add(sname)
        norm_sorts.append({"name": sname})

    pkt_symbols: dict[str, dict[str, Any]] = {}
    norm_ops: list[dict[str, Any]] = []
    for op in ir.get("operators", []):
        if not (set(op.keys()) <= set(kept_op_keys)):
            raise SequentError("INVALID_OPERATOR", "算子声明包含未允许字段")
        norm_op = _normalize_public_entry_domain_conditions(op, kept_op_keys)
        norm_ops.append(norm_op)
        if "finite_model" in ir:
            oname = chk_id(op.get("name"), "算子名")
            p_ctx = parse_ctx(op.get("params", []), pkt_sorts, "算子")
            ret_s = chk_id(op.get("ret_sort"), "返回类别", allow_prop=True)
            if oname in pkt_symbols or (ret_s != "Prop" and ret_s not in pkt_sorts):
                raise SequentError("INVALID_OPERATOR", f"算子 {oname!r} 命名冲突或返回类别未声明")
            pkt_symbols[oname] = {
                "param_vars": list(p_ctx.keys()),
                "arg_sorts": list(p_ctx.values()),
                "ret_sort": ret_s,
            }

    norm_defs: list[dict[str, Any]] = []
    for d in ir.get("definitions", []):
        if not (set(d.keys()) <= set(kept_def_keys)):
            raise SequentError("INVALID_DEF", "保守定义包含未允许字段")
        norm_defs.append(_normalize_public_entry_domain_conditions(d, kept_def_keys))
        if "finite_model" in ir and d.get("kind") == "function":
            dname = chk_id(d.get("name"), "保守定义名")
            p_ctx = parse_ctx(d.get("params", []), pkt_sorts, f"定义 {dname}")
            ret_s = chk_id(d.get("ret_sort"), "返回类别")
            if dname in pkt_symbols or ret_s not in pkt_sorts:
                raise SequentError("ILL_FORMED_DEF", f"函数定义 {dname!r} 命名冲突或返回类别非法")
            pkt_symbols[dname] = {
                "param_vars": list(p_ctx.keys()),
                "arg_sorts": list(p_ctx.values()),
                "ret_sort": ret_s,
            }

    norm_claimed: list[dict[str, Any]] = []
    for cp in ir.get("claimed_premises", []):
        if not (set(cp.keys()) <= {"context", "formula"}) or "formula" not in cp:
            raise SequentError("INVALID_CLAIMED_PREMISE", "claimed_premises 条目包含未允许字段或缺失 formula")
        norm_claimed.append({"context": cp.get("context", []), "formula": cp.get("formula")})

    norm_steps: list[dict[str, Any]] = []
    for st in ir["steps"]:
        if set(st.keys()) - _STEP_KEYS:
            raise SequentError("INVALID_STEP", f"步骤 {st.get('id')!r} 包含未允许字段")
        if "domain_scope" in st:
            _require_ir_domain_scope(st.get("domain_scope"), f"步骤 {st.get('id')!r}")
        norm_steps.append({k: v for k, v in st.items() if k in kept_step_keys})

    public_ir: dict[str, Any] = {
        "schema": "typed_sequent_dag_ir_v1",
        "sorts": norm_sorts,
        "operators": norm_ops,
        "definitions": norm_defs,
        "claimed_premises": norm_claimed,
        "target_step_id": target,
        "steps": norm_steps,
    }
    if "domain_scope" in ir:
        public_ir["domain_scope"] = _require_ir_domain_scope(ir.get("domain_scope"), "顶层 IR")
    for bool_k in ("logic_root_only", "pure_math_only"):
        if bool_k in ir:
            if not isinstance(ir[bool_k], bool):
                raise SequentError("INVALID_SCHEMA", f"{bool_k} 必须为布尔值")
            public_ir[bool_k] = ir[bool_k]
    if "allowed_hypotheses" in ir:
        val_ah = ir["allowed_hypotheses"]
        if not isinstance(val_ah, list):
            raise SequentError("INVALID_SCHEMA", "allowed_hypotheses 必须为数组")
        norm_ah: list[Any] = []
        for entry in val_ah:
            if isinstance(entry, str) and entry.strip():
                norm_ah.append(entry.strip())
            elif isinstance(entry, dict) and set(entry.keys()) <= {"cid", "domain_scope"} and "cid" in entry:
                rc = entry.get("cid")
                if not isinstance(rc, str) or not rc.strip():
                    raise SequentError("INVALID_SCHEMA", "allowed_hypotheses 对象元素 cid 必须为非空字符串")
                if "domain_scope" in entry:
                    esc = _require_ir_domain_scope(entry.get("domain_scope"), "allowed_hypotheses[]")
                    norm_ah.append({"cid": rc.strip(), "domain_scope": esc})
                else:
                    norm_ah.append({"cid": rc.strip()})
            else:
                raise SequentError("INVALID_SCHEMA", "allowed_hypotheses 元素格式非法")
        public_ir["allowed_hypotheses"] = norm_ah
    if "concept_cids" in ir:
        val = ir["concept_cids"]
        if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
            raise SequentError("INVALID_SCHEMA", "concept_cids 必须为非空字符串数组")
        public_ir["concept_cids"] = [x.strip() for x in val]
    if "finite_model" in ir:
        fm_obj = FiniteModel(ir["finite_model"], sorts=sorted(pkt_sorts), operators=pkt_symbols)
        public_ir["finite_model"] = fm_obj.canonical

    checklist = {
        "audit_protocol": "clean_room_ir_faithfulness_v1",
        "questions": [
            {
                "id": "R5_anti_strawman",
                "prompt": "核对原文与 ir_public_view.json：claimed_premises 是否遗漏了原文已明示的适用域或前置条件，或 target_step_id 输出是否将原作者的受限局部结论放大为无条件全称命题？",
            },
            {
                "id": "anti_beautification",
                "prompt": "核对原文与 ir_public_view.json：claimed_premises 是否替原作者私自补入了原文并未声明的衔接假设，或弱化了原作者实际做出的强宣称以掩盖前提赤字？",
            },
        ],
        "allowed_verdicts": ["faithful", "strawman_inflated", "beautified_patched", "insufficient_source"],
    }

    ir_text, ir_sha = _packet_json(public_ir)
    checklist_text, checklist_sha = _packet_json(checklist)
    blobs_dir = _require_safe_path(out_root / "source_blobs", "保真包原文目录")
    blobs_dir.mkdir(mode=0o700, parents=True, exist_ok=False)

    blob_entries: list[dict[str, Any]] = []
    written: set[str] = set()
    for rel, src_p in sources:
        try:
            raw = core.read_bounded_bytes(_require_safe_path(src_p, "原文文件"), 8 * 1024 * 1024)
        except (ValueError, OSError) as exc:
            raise SequentError("INVALID_SOURCE_FILE", f"原文文件 {rel!r} 不可安全读取或超过 8 MiB 上限: {exc}") from exc
        sha = hashlib.sha256(raw).hexdigest()
        if sha not in written:
            with _require_safe_path(blobs_dir / sha, "原文数据块").open("xb") as blob:
                blob.write(raw)
            written.add(sha)
        blob_entries.append({"path": rel, "bytes": len(raw), "sha256": sha})

    core.atomic_write_text(out_root / "ir_public_view.json", ir_text, reject_hardlink=True)
    core.atomic_write_text(out_root / "faithfulness_checklist.json", checklist_text, reject_hardlink=True)
    manifest, packet_sha = _packet_json({
        "schema": "sequent_faithfulness_packet_v1",
        "ir_public_sha256": ir_sha,
        "checklist_sha256": checklist_sha,
        "source_blobs": blob_entries,
    })
    core.atomic_write_text(out_root / "manifest.json", manifest, reject_hardlink=True)
    return {
        "ok": True,
        "packet_dir": str(out_root),
        "packet_sha256": packet_sha,
        "source_blob_count": len(blob_entries),
    }


def render_markdown_report(res: dict[str, Any]) -> str:
    """将相继式内核核验结果渲染为规范书面语 Markdown 报告。"""
    lines = [
        "# 带类型相继式推导图与前提赤字核验报告",
        "",
        f"- **判定终态**：`{res.get('verdict', '')}`",
        f"- **目标节点**：`{res.get('target_step_id', '')}`",
        f"- **前提赤字条数**：`{res.get('deficit_count', 0)}`",
        f"- **Lean 签名重放通过**：{'是' if res.get('lean_signature_verified') else '否'}",
        f"- **未衔接前提断口数**：`{len(res.get('unbridged_gaps', []))}`",
        f"- **反模型证伪节点数**：`{len(res.get('refuted_steps', []))}`",
        "",
    ]
    if res.get("error"):
        lines.extend(["## 零、静态良构阻断原因", f"- `{res.get('error_code', '')}`：{res['error']}", ""])
    if res.get("refuted_steps"):
        lines.append("## 一、声明有限模型反例与作用范围")
        scope = res.get("countermodel_scope", {})
        if scope.get("target_countermodel_found"):
            lines.append("目标反模型已在声明有限模型内确认：所给赋值满足全部声明前提并使目标结论为假。")
        if scope.get("open_premise_steps"):
            steps = "、".join(scope["open_premise_steps"])
            lines.append(f"开放前提步骤 {steps} 在所给解释与赋值下失效；该失效仅界定前提边界，不否定条件推导。")
        if scope.get("intermediate_steps"):
            steps = "、".join(scope["intermediate_steps"])
            lines.append(f"中间步骤 {steps} 存在有限反模型；须独立核对目标命题本身。")
        for r in res["refuted_steps"]:
            lines.append(
                f"- 步骤 `{r['step_id']}`（作用域 `{r.get('scope', 'declared_finite_model')}`）："
                f"赋值 `{json.dumps(r.get('witness'), ensure_ascii=False)}`。"
            )
        lines.append("")
    if res.get("finite_model_sha256"):
        lines.append(f"声明有限模型 SHA-256：`{res['finite_model_sha256']}`（`scope=declared_finite_model`）。\n")
    if res.get("deficit"):
        lines.append("## 二、前提赤字清单（Δ_deficit = Γ_actual \\ Γ_claimed）")
        for idx, d in enumerate(res["deficit"], 1):
            detail = d.get("reason") or json.dumps(d.get("formula"), ensure_ascii=False)
            steps = "、".join(d.get("step_ids") or [d["step_id"]])
            lines.append(f"{idx}. `{d['kind']}`（步骤 `{steps}`）：{detail}")
        lines.append("")
    if res.get("downgraded_sequent"):
        lines.append("## 三、增补前提后的相继式")
        lines.append("```json")
        lines.append(json.dumps(res["downgraded_sequent"], ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")
    return "\n".join(lines)


def run_sequent_self_test(
    *,
    lexicon_dir: Path | None = None,
    lean_dir: Path | None = None,
) -> dict[str, Any]:
    """在内存与临时目录中运行 9 组内置确定性自测，校验演算核、无层号单向图约束、爆炸原理阻断与保真包导出。"""
    eff_lean_dir, eff_lexicon_dir = _resolve_axiom_dirs(lean_dir, lexicon_dir)
    by_name: dict[str, str] = {}
    if eff_lexicon_dir is not None and (eff_lexicon_dir / "concepts.jsonl").is_file():
        vlex = lexicon_core.verify_lexicon(eff_lexicon_dir)
        by_name = {str(n.get("name_zh")): cid for cid, n in (vlex.get("by_cid") or {}).items()}
    checks: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="cae-sequent-selftest-") as tmp:
        root = Path(tmp).resolve()
        proj = root / "project"
        proj.mkdir()
        (proj / "draft.md").write_text("若 P(x) 且 P(x) -> Q(x)，则 Q(x)。\n", encoding="utf-8")

        # 1. 多步蕴涵消去与端口匹配（无前提赤字）
        ir_ok = {
            "schema": "typed_sequent_dag_ir_v1",
            "logic_root_only": True,
            "sorts": [{"name": "Elem"}],
            "operators": [
                {"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                {"name": "Q", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
            ],
            "claimed_premises": [
                {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]},
                {
                    "context": [{"var": "x", "sort": "Elem"}],
                    "formula": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]],
                },
            ],
            "steps": [
                {"id": "p1", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                {"id": "p2", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]], "source": "open_premise"},
                {
                    "id": "s_mp",
                    "context": [{"var": "x", "sort": "Elem"}],
                    "inputs": [
                        ["app", "P", [["var", "x"]]],
                        ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]],
                    ],
                    "output": ["app", "Q", [["var", "x"]]],
                    "source": "standard_sig",
                    "rule": "modus_ponens",
                    "input_steps": ["p1", "p2"],
                },
            ],
            "target_step_id": "s_mp",
            "source_files": ["draft.md"],
        }
        r1 = evaluate_sequent_ir(ir_ok, proj, lean_dir=eff_lean_dir, lexicon_dir=eff_lexicon_dir)
        ok1 = r1.get("ok") is True and r1.get("verdict") == "GRAPH_TYPECHECKED_UNCOMPILED" and r1.get("deficit_count") == 0
        checks.append({"case": "mp_port_alpha_ok", "ok": ok1, "verdict": r1.get("verdict")})

        # 2. 前提赤字 Δ_deficit 清算与降格相继式生成
        ir_def = {**ir_ok, "claimed_premises": [ir_ok["claimed_premises"][0]]}
        r2 = evaluate_sequent_ir(ir_def, proj, lean_dir=eff_lean_dir, lexicon_dir=eff_lexicon_dir)
        ok2 = (
            r2.get("ok") is False
            and r2.get("verdict") == "PREMISE_DEFICIT_DETERMINED"
            and r2.get("deficit_count") == 1
            and isinstance(r2.get("downgraded_sequent"), dict)
            and len(r2["downgraded_sequent"]["augmented_premises"]) == 2
        )
        checks.append({"case": "premise_deficit_downgraded", "ok": ok2, "verdict": r2.get("verdict")})

        # 3. 偏算子缺失定义域限定前提静态阻断
        ir_dc = {
            "schema": "typed_sequent_dag_ir_v1",
            "pure_math_only": True,
            "sorts": [{"name": "Num"}],
            "operators": [
                {"name": "NonZero", "params": [{"var": "b", "sort": "Num"}], "ret_sort": "Prop"},
                {
                    "name": "Inv",
                    "params": [{"var": "b", "sort": "Num"}],
                    "ret_sort": "Num",
                    "domain_conditions": [["app", "NonZero", [["var", "b"]]]],
                },
            ],
            "claimed_premises": [],
            "steps": [
                {
                    "id": "s_bad",
                    "context": [{"var": "b", "sort": "Num"}],
                    "inputs": [],
                    "output": ["eq", ["app", "Inv", [["var", "b"]]], ["app", "Inv", [["var", "b"]]]],
                    "source": "standard_sig",
                    "rule": "eq_refl",
                    "input_steps": [],
                },
            ],
            "target_step_id": "s_bad",
        }
        r3 = evaluate_sequent_ir(ir_dc, proj, lean_dir=eff_lean_dir, lexicon_dir=eff_lexicon_dir)
        ok3 = r3.get("verdict") == "ILL_FORMED_GRAPH" and r3.get("error_code") == "MISSING_DOMAIN_CONDITION"
        checks.append({"case": "missing_domain_condition_blocked", "ok": ok3, "error_code": r3.get("error_code")})

        # 4. 声明有限反模型目标证伪与 scope=declared_finite_model
        ir_cm = {
            "schema": "typed_sequent_dag_ir_v1",
            "logic_root_only": True,
            "sorts": [{"name": "B"}],
            "operators": [
                {"name": "A", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"},
                {"name": "C", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"},
            ],
            "claimed_premises": [{"context": [{"var": "x", "sort": "B"}], "formula": ["app", "A", [["var", "x"]]]}],
            "steps": [
                {"id": "p_a", "context": [{"var": "x", "sort": "B"}], "inputs": [], "output": ["app", "A", [["var", "x"]]], "source": "open_premise"},
                {"id": "t_c", "context": [{"var": "x", "sort": "B"}], "inputs": [["app", "A", [["var", "x"]]]], "output": ["app", "C", [["var", "x"]]], "source": "standard_sig", "rule": "id", "input_steps": ["p_a"]},
            ],
            "target_step_id": "t_c",
            "refutation_probes": [
                {
                    "target_step_id": "t_c",
                    "finite_model": {
                        "domains": {"B": [0, 1]},
                        "operators": {
                            "A": {"table": [{"args": [0], "value": True}, {"args": [1], "value": False}]},
                            "C": {"table": [{"args": [0], "value": False}, {"args": [1], "value": True}]},
                        },
                    },
                    "assignment": {"x": 0},
                }
            ],
        }
        r4 = evaluate_sequent_ir(ir_cm, proj, lean_dir=eff_lean_dir, lexicon_dir=eff_lexicon_dir)
        ok4 = (
            r4.get("verdict") == "REFUTED_BY_COUNTERMODEL"
            and r4.get("countermodel_scope", {}).get("target_countermodel_found") is True
            and r4.get("refuted_steps", [{}])[0].get("scope") == "declared_finite_model"
        )
        checks.append({"case": "finite_countermodel_refutation", "ok": ok4, "verdict": r4.get("verdict")})

        # 5. 净室翻译保真包导出与清单元数据核验
        ir_file = root / "sample.ir.json"
        ir_file.write_text(json.dumps(ir_ok, ensure_ascii=False, indent=2), encoding="utf-8")
        pkt_dir = root / "packet_out"
        pkt = export_faithfulness_packet(ir_file, proj, pkt_dir)
        ok5 = (
            pkt.get("ok") is True
            and pkt.get("source_blob_count") == 1
            and (pkt_dir / "manifest.json").is_file()
            and (pkt_dir / "ir_public_view.json").is_file()
            and (pkt_dir / "faithfulness_checklist.json").is_file()
        )
        checks.append({"case": "export_faithfulness_packet", "ok": ok5, "packet_sha256": pkt.get("packet_sha256")})

        # 6. 受控词表 concept_cids 绑定、纯逻辑根越界与未知词条 CID 阻断
        cid_root = by_name["全称量词论域反变性"]
        cid_alg = by_name["可消去交换加法群"]
        cid_unknown = "h_000000000000"
        r6_ok = evaluate_sequent_ir(
            {**ir_ok, "concept_cids": [cid_root]},
            proj,
            lean_dir=eff_lean_dir,
            lexicon_dir=eff_lexicon_dir,
        )
        r6_leak = evaluate_sequent_ir(
            {**ir_ok, "concept_cids": [cid_alg]},
            proj,
            lean_dir=eff_lean_dir,
            lexicon_dir=eff_lexicon_dir,
        )
        r6_unk = evaluate_sequent_ir(
            {**ir_ok, "logic_root_only": False, "concept_cids": [cid_unknown]},
            proj,
            lean_dir=eff_lean_dir,
            lexicon_dir=eff_lexicon_dir,
        )
        ok6 = (
            r6_ok.get("ok") is True
            and r6_ok.get("validated_concept_cids") == [cid_root]
            and r6_leak.get("error_code") == "LOGIC_ROOT_CARRIER_LEAK"
            and r6_unk.get("error_code") == "UNKNOWN_CONCEPT_CID"
        )
        checks.append({
            "case": "concept_cids_blocks_unknown_and_logic_root_leak",
            "ok": ok6,
            "codes": [r6_ok.get("verdict"), r6_leak.get("error_code"), r6_unk.get("error_code")],
        })

        # 7. 内置 Lean 4.36.0 定理直绑静态核验与纯数学假设泄露拦截
        f_sub = ["forall", "x", "Alpha", None, ["imp", ["app", "A", [["var", "x"]]], ["app", "B", [["var", "x"]]]]]
        f_all_b = ["forall", "x", "Alpha", None, ["imp", ["app", "B", [["var", "x"]]], ["app", "P", [["var", "x"]]]]]
        f_all_a = ["forall", "x", "Alpha", None, ["imp", ["app", "A", [["var", "x"]]], ["app", "P", [["var", "x"]]]]]
        ir_builtin_base = {
            "schema": "typed_sequent_dag_ir_v1",
            "pure_math_only": True,
            "sorts": [{"name": "Alpha"}],
            "operators": [
                {"name": "A", "params": [{"var": "x", "sort": "Alpha"}], "ret_sort": "Prop"},
                {"name": "B", "params": [{"var": "x", "sort": "Alpha"}], "ret_sort": "Prop"},
                {"name": "P", "params": [{"var": "x", "sort": "Alpha"}], "ret_sort": "Prop"},
            ],
            "claimed_premises": [
                {"context": [], "formula": f_sub},
                {"context": [], "formula": f_all_b},
            ],
            "steps": [
                {"id": "p_sub", "context": [], "inputs": [], "output": f_sub, "source": "open_premise"},
                {"id": "p_b", "context": [], "inputs": [], "output": f_all_b, "source": "open_premise"},
                {
                    "id": "t_anti",
                    "context": [],
                    "inputs": [f_sub, f_all_b],
                    "output": f_all_a,
                    "source": "object_proof",
                    "input_steps": ["p_sub", "p_b"],
                    "proof": {"kind": "builtin_lean_theorem", "theorem": "CaeAxioms.Core.forall_domain_antitone"},
                },
            ],
            "target_step_id": "t_anti",
        }
        r7_static = evaluate_sequent_ir(
            ir_builtin_base, proj, run_lean=False, lean_dir=eff_lean_dir, lexicon_dir=eff_lexicon_dir,
        )
        ir_builtin_hyp = json.loads(json.dumps(ir_builtin_base))
        ir_builtin_hyp["steps"][2]["proof"]["theorem"] = "CaeAxioms.Core.coupled_balance_transport_entropy_error_bound"
        r7_hyp = evaluate_sequent_ir(
            ir_builtin_hyp, proj, run_lean=False, lean_dir=eff_lean_dir, lexicon_dir=eff_lexicon_dir,
        )
        ir_builtin_unk = json.loads(json.dumps(ir_builtin_base))
        ir_builtin_unk["steps"][2]["proof"]["theorem"] = "CaeAxioms.Core.nonexistent_builtin_theorem"
        r7_unk = evaluate_sequent_ir(
            ir_builtin_unk, proj, run_lean=False, lean_dir=eff_lean_dir, lexicon_dir=eff_lexicon_dir,
        )
        ok7 = (
            r7_static.get("verdict") == "PREMISE_DEFICIT_DETERMINED"
            and any(g.get("kind") == "UNVERIFIED_OBJECT_PROOF" for g in r7_static.get("unbridged_gaps", []))
            and r7_hyp.get("error_code") == "PURE_MATH_HYPOTHESIS_LEAK"
            and r7_unk.get("error_code") == "UNKNOWN_BUILTIN_THEOREM"
        )
        checks.append({
            "case": "builtin_lean_theorem_static_and_pure_math_guard",
            "ok": ok7,
            "codes": [r7_static.get("verdict"), r7_hyp.get("error_code"), r7_unk.get("error_code")],
        })

        # 8. 爆炸原理拦截：互斥前提（广义相对论动态度规 + 伽利略平直背景）同链共现
        cid_gr = by_name["动态时空度规曲率响应假设"]
        cid_gal = by_name["正质量伽利略平行轴变换假设"]
        r8_boom = evaluate_sequent_ir(
            {**ir_ok, "logic_root_only": False, "concept_cids": [cid_gr, cid_gal]},
            proj,
            lean_dir=eff_lean_dir,
            lexicon_dir=eff_lexicon_dir,
        )
        ok8 = r8_boom.get("verdict") == "ILL_FORMED_GRAPH" and r8_boom.get("error_code") == "CHAIN_HYPOTHESIS_CONTRADICTION"
        checks.append({
            "case": "explosion_principle_blocks_mutex_hypotheses",
            "ok": ok8,
            "error_code": r8_boom.get("error_code"),
        })

        # 9. 假设锥白名单 allowed_hypotheses 校验
        cid_gr_thm = by_name["有源动态度规偏离平直背景定理"]
        r9_ok = evaluate_sequent_ir(
            {**ir_ok, "logic_root_only": False, "allowed_hypotheses": [cid_gr], "concept_cids": [cid_gr_thm]},
            proj,
            lean_dir=eff_lean_dir,
            lexicon_dir=eff_lexicon_dir,
        )
        r9_deny = evaluate_sequent_ir(
            {**ir_ok, "logic_root_only": False, "allowed_hypotheses": [], "concept_cids": [cid_gr_thm]},
            proj,
            lean_dir=eff_lean_dir,
            lexicon_dir=eff_lexicon_dir,
        )
        ok9 = (
            r9_ok.get("ok") is True
            and r9_ok.get("inherited_hypotheses") == [cid_gr]
            and r9_deny.get("error_code") == "UNDECLARED_HYPOTHESIS_CONE"
        )
        checks.append({
            "case": "allowed_hypotheses_cone_enforced",
            "ok": ok9,
            "codes": [r9_ok.get("verdict"), r9_deny.get("error_code")],
        })

    all_ok = all(item["ok"] for item in checks)
    return {
        "ok": all_ok,
        "mode": "self-test",
        "cases_passed": sum(1 for item in checks if item["ok"]),
        "cases_total": len(checks),
        "checks": checks,
    }

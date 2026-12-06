# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Limit proof and refutation verdicts to the target and its stated premises."""

from .contract import GateError
from .finite_model import evaluate_finite_sequent
from .sequent_ast import vars_in


def target_claim_record(target_id, step_records, claimed_list):
    """Use the stated premises, including their free-variable contexts."""
    record = step_records[target_id]
    context = dict(record["ctx"])
    inputs = []
    used = set(record["used_funcs"])
    for premise in claimed_list:
        used_vars = vars_in(premise["formula"])
        for variable in premise["context"]:
            name, sort = variable["var"], variable["sort"]
            if name not in used_vars:
                continue
            if context.setdefault(name, sort) != sort:
                raise GateError("INCOMPATIBLE_WITNESS_CONTEXT", "宣称前提与目标包含同名异类的自由变元")
        inputs.append(premise["formula"])
        used.update(premise["used_funcs"])
    return {**record, "ctx": context, "in_exps": inputs, "used_funcs": used}


def _open_cone_record(step_id, step_records, open_premises, step_open_cones):
    """Bind upstream open premises for zero-input intermediate steps such as forall_intro/def_spec_intro."""
    record = step_records[step_id]
    if step_id in open_premises or record["in_exps"]:
        return record
    cone_ops = [oid for oid in sorted(step_open_cones.get(step_id, ())) if oid in open_premises]
    if not cone_ops:
        return record
    context = dict(record["ctx"])
    inputs = []
    used = set(record["used_funcs"])
    for oid in cone_ops:
        op = open_premises[oid]
        for name in sorted(vars_in(op["sequent_expr"])):
            sort = op["ctx_map"][name]
            if context.setdefault(name, sort) != sort:
                raise GateError("INCOMPATIBLE_WITNESS_CONTEXT", "上游开放前提与步骤包含同名异类的自由变元")
        inputs.append(op["sequent_expr"])
        used.update(step_records[oid]["used_funcs"])
    return {**record, "ctx": context, "in_exps": inputs, "used_funcs": used}


def build_witness_records(target_id, step_records, claimed_list, open_premises, step_open_cones, probes):
    witness_records = step_records.copy()
    for probe in probes:
        if not isinstance(probe, dict) or "script" in probe:
            continue
        tsid = probe.get("target_step_id")
        if tsid == target_id:
            witness_records[target_id] = target_claim_record(target_id, step_records, claimed_list)
        elif isinstance(tsid, str) and tsid in step_records:
            witness_records[tsid] = _open_cone_record(tsid, step_records, open_premises, step_open_cones)
    return witness_records


def summarize_result(target_id, step_records, topo_steps, refuted_direct, unbridged_gaps,
                     open_premises, claimed_specs, claimed_list, compiled, model_digest):
    claim = target_claim_record(target_id, step_records, claimed_list)
    target_cone, stack = set(), [target_id, *[uid for p in claimed_list for uid in p.get("func_uids", ())]]
    while stack:
        sid = stack.pop()
        if sid not in target_cone:
            target_cone.add(sid)
            stack.extend(step_records[sid]["deps"])
    finite_evidence = {sid: step_records[sid]["finite_model_verification"] for sid in sorted(target_cone)
                       if "finite_model_verification" in step_records[sid]}
    lean_evidence = {sid: step_records[sid]["lean_binding"] for sid in sorted(target_cone)
                     if "lean_binding" in step_records[sid]}
    for sid, ev in finite_evidence.items():
        if sid != target_id and sid not in refuted_direct and ev.get("countermodel_found"):
            refuted_direct[sid] = {"step_id": sid, "model_sha256": ev.get("model_sha256") or model_digest,
                                   "scope": "declared_finite_model", "witness": ev.get("assignment")}
    contaminated = set(refuted_direct)
    for sid in topo_steps:
        if any(dep in contaminated for dep in step_records[sid]["deps"]):
            contaminated.add(sid)
    target = step_records[target_id]
    compiled = compiled and all(any(f == c_db and ctx <= set(target["ctx"].items())
                                    for ctx, c_db in claimed_specs) for f in target["in_dbs"])
    claim_check = None
    active_gaps = [g for g in unbridged_gaps if g["step_id"] in target_cone]
    deficit = [
        *[{"kind": "UNDECLARED_OPEN_PREMISE", "step_id": op["step_id"], "context": op["context"], "formula": op["sequent_expr"]} for sid, op in open_premises.items() if sid in target_cone and not any(op["sequent_db"] == c_db and c_items.issubset(set(op["ctx_map"].items())) for c_items, c_db in claimed_specs)],
        *[{"kind": "UNBRIDGED_GAP", **g} for g in active_gaps],
    ]
    if target_id not in refuted_direct and model_digest is not None:
        try:
            claim_check = evaluate_finite_sequent(target["finite_model"], claim, exhaustive=True)
        except GateError as gexc:
            if gexc.code != "UNSATISFIED_FINITE_DOMAIN_GUARD":
                raise
            claim_check = None
        if claim_check is not None and claim_check["countermodel_found"]:
            refuted_direct[target_id] = {"step_id": target_id, "model_sha256": model_digest,
                                         "scope": "declared_claim", "witness": claim_check["assignment"]}
            contaminated.add(target_id)
    if target_id in refuted_direct:
        verdict = "REFUTED_BY_COUNTERMODEL"
    elif target_id in contaminated:
        verdict = "REFUTED_DEPENDENCY"
    elif deficit:
        verdict = "PREMISE_DEFICIT_DETERMINED"
    elif model_digest is not None and claim_check is not None:
        if not claim_check["positive_verified"]:
            verdict = "VACUOUS_FINITE_CLAIM"
        elif finite_evidence:
            verdict = "VERIFIED_IN_FINITE_MODEL"
        else:
            verdict = "KERNEL_VERIFIED" if compiled else "GRAPH_TYPECHECKED_UNCOMPILED"
    else:
        verdict = "KERNEL_VERIFIED" if compiled else "GRAPH_TYPECHECKED_UNCOMPILED"
    public_claims = [{"context": p["context"], "formula": p["formula"]} for p in claimed_list]
    downgraded = None if not deficit or target_id in contaminated else {
        "original_claim_status": "UNPROVED_AS_CLAIMED_RELOCKED", "context": [{"var": v, "sort": s} for v, s in step_records[target_id]["ctx"].items()],
        "augmented_premises": [*public_claims, *[{"context": d["context"], "formula": d["formula"]} for d in deficit]],
        "conclusion": step_records[target_id]["out_exp"],
    }
    return {
        "ok": verdict in ("GRAPH_TYPECHECKED_UNCOMPILED", "KERNEL_VERIFIED", "VERIFIED_IN_FINITE_MODEL"), "verdict": verdict, "target_step_id": target_id,
        "finite_model_sha256": model_digest, "target_conclusion": step_records[target_id]["out_exp"], "deficit_count": len(deficit), "deficit": deficit,
        "lean_object_bindings": lean_evidence, "finite_model_checks": finite_evidence, "finite_target_check": claim_check,
        "unbridged_gaps": active_gaps, "refuted_steps": [v for k, v in sorted(refuted_direct.items()) if k in target_cone],
        "contaminated_steps": sorted(contaminated & target_cone), "downgraded_sequent": downgraded, "lean_signature_gate_ok": True,
    }

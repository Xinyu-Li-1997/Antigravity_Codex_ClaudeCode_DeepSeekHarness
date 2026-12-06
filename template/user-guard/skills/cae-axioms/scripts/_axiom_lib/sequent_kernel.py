# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_axiom_lib.sequent_kernel - <400行零词条带类型相继式拼装与前提赤字清算内核（纯 Python 3.11+ 标准库）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .contract import GateError, _default_lean_dir, _reject_links
from .faithfulness_packet import export_faithfulness_packet, load_strict_json, verify_object_proof_step, verify_refutation_probes
from .lean_gate import audit_lean_suite
from .finite_model import validate_finite_model
from .sequent_result import build_witness_records, summarize_result
from .sequent_ast import MAX_AST_DEPTH, check_prop_eq_rule, chk_id, collect_conj_dbs, expand_and_check, fresh_var, parse_ctx, seq_formula, subst_expr, to_debruijn, vars_in

_STEP_SOURCES = frozenset({"standard_sig", "object_proof", "open_premise"})
_STEP_KEYS = frozenset({"id", "context", "inputs", "output", "source", "rule", "input_steps", "instantiations", "witness_term", "schema_var", "schema_pattern", "def_name", "def_args", "proof"})
_STANDARD_RULES = frozenset({
    "id", "and_intro", "and_elim_left", "and_elim_right", "or_intro_left", "or_intro_right",
    "modus_ponens", "imp_trans", "contrapositive", "iff_elim_mp", "iff_elim_mpr", "iff_intro",
    "eq_refl", "eq_symm", "eq_trans", "eq_subst", "forall_intro", "forall_elim",
    "forall_guard_narrow", "exists_intro", "forall_to_exists_inhabited", "def_spec_intro",
})
_HYP_GUARD_RULES = frozenset({
    "id", "and_intro", "and_elim_left", "and_elim_right", "modus_ponens", "iff_elim_mp", "iff_elim_mpr",
    "eq_symm", "eq_trans", "eq_subst", "forall_elim", "exists_intro", "forall_to_exists_inhabited",
})


def _ill_formed(code: str, msg: str, gaps: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    return {"ok": False, "verdict": "ILL_FORMED_GRAPH", "error_code": code, "error": msg, "deficit": [], "unbridged_gaps": gaps or [], "refuted_steps": []}


def _check_standard_rule(
    rule: str, rec: Dict[str, Any], up_steps: List[Dict[str, Any]],
    func_defs: Dict[str, Dict[str, Any]], step_open_cones: Dict[str, Set[str]],
    step_records: Dict[str, Dict[str, Any]], counter: List[int], uncompiled_lean: Set[str] = frozenset(),
) -> Optional[str]:
    ctx, in_exps, in_dbs, out_exp, out_db = rec["ctx"], rec["in_exps"], rec["in_dbs"], rec["out_exp"], rec["out_db"]
    peq = check_prop_eq_rule(rule, in_dbs, out_db)
    if peq is not None:
        return None if peq else f"{rule} 端口不匹配"
    if rule == "eq_subst":
        sv, pat = rec.get("schema_var"), rec.get("exp_schema_pat")
        if len(in_exps) == 2 and in_exps[0][0] == "eq" and sv and pat is not None:
            t1, t2 = in_exps[0][1], in_exps[0][2]
            if to_debruijn(subst_expr(pat, {sv: t1}, counter), ctx) == in_dbs[1] and to_debruijn(subst_expr(pat, {sv: t2}, counter), ctx) == out_db:
                return None
        return "eq_subst 模板不匹配"
    if rule == "forall_elim":
        term, t_sort = rec.get("exp_witness"), rec.get("witness_sort")
        if term is not None and len(in_exps) in (1, 2) and in_exps[0][0] == "forall":
            bv, bs, g_opt, body = in_exps[0][1:]
            if t_sort == bs and g_opt is None and len(in_exps) == 1 and to_debruijn(subst_expr(body, {bv: term}, counter), ctx) == out_db:
                return None
            if t_sort == bs and g_opt is not None and len(in_exps) == 2 and to_debruijn(subst_expr(g_opt, {bv: term}, counter), ctx) == in_dbs[1] and to_debruijn(subst_expr(body, {bv: term}, counter), ctx) == out_db:
                return None
        return "forall_elim 见证项类型或守卫不匹配"
    if rule == "forall_intro":
        if len(in_dbs) == 0 and len(up_steps) == 1 and out_exp[0] == "forall":
            bv, bs, g_opt, body = out_exp[1:]
            up_rec = step_records[up_steps[0]["id"]]; up_ctx = up_rec["ctx"]; extra = set(up_ctx) - set(ctx)
            if len(extra) == 1 and ctx.items() <= up_ctx.items() and up_ctx[(uv := next(iter(extra)))] == bs:
                bad_op = next((oid for oid in (step_open_cones[up_steps[0]["id"]] - uncompiled_lean) if uv in step_records[oid]["free_vars"]), None)
                if bad_op is not None:
                    return f"forall_intro 违反特征变元条件：{uv!r} 在未消开放前提或断口 {bad_op!r} 中自由出现"
                if up_rec["out_db"] == to_debruijn(subst_expr(["imp", g_opt, body] if g_opt is not None else body, {bv: ["var", uv]}, counter), up_ctx):
                    return None
        return "forall_intro 语境或主体不匹配"
    if rule == "forall_guard_narrow":
        if len(in_exps) == 2 and in_exps[0][0] == "forall" and in_exps[1][0] == "forall" and out_exp[0] == "forall":
            v0, s0, g0, b0 = in_exps[0][1:]; v1, s1, g1, b1 = in_exps[1][1:]; vo, so, go, bo = out_exp[1:]
            if g0 is None and s0 == s1 == so and g1 is not None and go is not None:
                fv = fresh_var(set(ctx) | set().union(*(vars_in(x, free_only=False) for x in (b0, g1, b1, go, bo))), counter)
                nb, go_f, bo_f = ((fv, so),), subst_expr(go, {vo: ["var", fv]}, counter), subst_expr(bo, {vo: ["var", fv]}, counter)
                if to_debruijn(subst_expr(b0, {v0: ["var", fv]}, counter), ctx, nb) == ("imp", to_debruijn(go_f, ctx, nb), to_debruijn(subst_expr(g1, {v1: ["var", fv]}, counter), ctx, nb)):
                    if to_debruijn(subst_expr(b1, {v1: ["var", fv]}, counter), ctx, nb) == to_debruijn(bo_f, ctx, nb):
                        return None
        return "forall_guard_narrow 仅允许由 D_sub->D_sup 将全称从超域收窄至子域"
    if rule == "exists_intro":
        term, t_sort = rec.get("exp_witness"), rec.get("witness_sort")
        if term is not None and out_exp[0] == "exists":
            bv, bs, g_opt, body = out_exp[1:]
            if t_sort == bs and g_opt is None and len(in_dbs) == 1 and to_debruijn(subst_expr(body, {bv: term}, counter), ctx) == in_dbs[0]:
                return None
            if t_sort == bs and g_opt is not None and len(in_dbs) == 2 and to_debruijn(subst_expr(g_opt, {bv: term}, counter), ctx) == in_dbs[0] and to_debruijn(subst_expr(body, {bv: term}, counter), ctx) == in_dbs[1]:
                return None
        return "exists_intro 见证项类型或守卫不匹配"
    if rule == "forall_to_exists_inhabited":
        if len(in_exps) == 2 and in_exps[0][0] == "forall" and in_exps[1][0] == "exists" and out_exp[0] == "exists":
            vf, sf, gf, bf = in_exps[0][1:]; ve, se, ge, be = in_exps[1][1:]
            if sf == se and to_debruijn(["exists", vf, sf, gf, bf], ctx) == out_db:
                if gf is None:
                    return None
                fv = fresh_var(set(ctx) | vars_in(gf, free_only=False) | vars_in(ge, free_only=False) | vars_in(be, free_only=False), counter)
                nb, gf_db = ((fv, sf),), to_debruijn(subst_expr(gf, {vf: ["var", fv]}, counter), ctx, ((fv, sf),))
                if (ge is None and to_debruijn(subst_expr(be, {ve: ["var", fv]}, counter), ctx, nb) == gf_db) or (ge is not None and to_debruijn(subst_expr(ge, {ve: ["var", fv]}, counter), ctx, nb) == gf_db):
                    return None
        return "forall_to_exists_inhabited 缺少受控域非空存在见证"
    if rule == "def_spec_intro":
        fn, args, arg_sorts = rec.get("def_name"), rec.get("exp_def_args"), rec.get("def_arg_sorts")
        if len(in_dbs) == 0 and fn in func_defs and args is not None and len(up_steps) == 1 and up_steps[0]["id"] == func_defs[fn]["uniqueness_step_id"]:
            fdef = func_defs[fn]
            if len(args) == len(fdef["param_vars"]) and arg_sorts == fdef["arg_sorts"]:
                pmap = dict(zip(fdef["param_vars"], args))
                inst_gs = [subst_expr(g, pmap, counter) for g in fdef["expanded_guards"]]
                inst_spec = subst_expr(fdef["expanded_spec"], {**pmap, fdef["result_var"]: ["app", fn, args]}, counter)
                if to_debruijn(seq_formula(inst_gs, inst_spec), ctx) == out_db:
                    return None
        return "def_spec_intro 唯一性步骤或参数不匹配"
    return f"未知标准签名规则: {rule!r}"


def evaluate_sequent_ir(
    ir: Dict[str, Any], project_root: Path, *,
    allow_probe_exec: bool = False, run_lean: bool = False, lean_cmd: str = "", wsl_lean: bool = False,
) -> Dict[str, Any]:
    counter = [0]
    try:
        proj = _reject_links(project_root, label="项目根目录").resolve()
        allowed_top = {"schema", "subject", "sorts", "operators", "definitions", "claimed_premises", "steps", "target_step_id", "refutation_probes", "source_files", "finite_model"}
        if not isinstance(ir, dict) or (set(ir.keys()) - allowed_top) or ir.get("schema") != "typed_sequent_dag_ir_v1":
            raise GateError("INVALID_SCHEMA", "IR 顶层键或 schema 非法")
        for lkey in ("sorts", "operators", "definitions", "claimed_premises", "steps", "refutation_probes", "source_files"):
            if not isinstance(ir.get(lkey, []), list):
                raise GateError("INVALID_SCHEMA", f"顶层字段 {lkey!r} 必须为数组")

        sorts: Set[str] = set()
        for s_item in ir.get("sorts", []):
            if not isinstance(s_item, dict) or set(s_item.keys()) != {"name"}:
                raise GateError("INVALID_SORT", "类别声明必须仅含 name 字段")
            sname = chk_id(s_item.get("name"), "类别名")
            if sname in sorts:
                raise GateError("INVALID_SORT", f"重复类别声明: {sname!r}")
            sorts.add(sname)

        ops: Dict[str, Dict[str, Any]] = {}
        for op in ir.get("operators", []):
            if not isinstance(op, dict) or not (set(op.keys()) <= {"name", "params", "ret_sort", "guards"}) or not isinstance(op.get("guards", []), list):
                raise GateError("INVALID_OPERATOR", "算子声明字段非法")
            oname, p_ctx, ret_s = chk_id(op.get("name"), "算子名"), parse_ctx(op.get("params", []), sorts, "算子"), chk_id(op.get("ret_sort"), "返回类别", allow_prop=True)
            if oname in ops or (ret_s != "Prop" and ret_s not in sorts):
                raise GateError("INVALID_OPERATOR", f"算子 {oname!r} 命名冲突或返回类别未声明")
            exp_gs, g_dbs = [], set()
            for g in op.get("guards", []):
                eg, gs = expand_and_check(g, p_ctx, sorts, ops, {}, {}, g_dbs, set(), counter)
                if gs != "Prop" or not (vars_in(eg) <= set(p_ctx.keys())):
                    raise GateError("ILL_FORMED_GUARD", f"算子 {oname!r} 守卫必须为自由变元受控的 Prop")
                exp_gs.append(eg); g_dbs |= collect_conj_dbs(to_debruijn(eg, p_ctx))
            ops[oname] = {"param_vars": list(p_ctx.keys()), "param_ctx": p_ctx, "arg_sorts": list(p_ctx.values()), "ret_sort": ret_s, "expanded_guards": exp_gs}

        def_by_name: Dict[str, Dict[str, Any]] = {}
        for d in ir.get("definitions", []):
            if not isinstance(d, dict) or d.get("kind") not in ("predicate", "function") or not isinstance(d.get("guards", []), list):
                raise GateError("INVALID_DEF", "保守定义必须声明合法 kind 与 guards 数组")
            dname = chk_id(d.get("name"), "保守定义名")
            if dname in ops or dname in def_by_name:
                raise GateError("NON_FRESH_DEF", f"保守定义符号 {dname!r} 非全新符号")
            def_by_name[dname] = d
        def_order, visiting, visited = [], set(), set()

        def _apps(ex: Any, depth: int = 0) -> Set[str]:
            if depth > MAX_AST_DEPTH or not isinstance(ex, list) or not ex:
                return set()
            if ex[0] == "app" and len(ex) == 3 and isinstance(ex[1], str) and isinstance(ex[2], list):
                return {ex[1]} | (set().union(*(_apps(a, depth + 1) for a in ex[2])) if ex[2] else set())
            return set().union(*(_apps(x, depth + 1) for x in ex[1:] if isinstance(x, list)))

        def _dfs_def(dn: str) -> None:
            if dn in visited:
                return
            if dn in visiting:
                raise GateError("CYCLIC_CONSERVATIVE_DEF", f"检测到循环保守定义: {dn!r}")
            visiting.add(dn); dd = def_by_name[dn]
            used_names = _apps(dd.get("body" if dd["kind"] == "predicate" else "spec_body")) | (set().union(*(_apps(g) for g in dd.get("guards", []))) if dd.get("guards") else set())
            for dep in sorted(used_names & set(def_by_name.keys())):
                _dfs_def(dep)
            visiting.remove(dn); visited.add(dn); def_order.append(dn)

        for dn in def_by_name:
            _dfs_def(dn)
        pred_defs, func_defs = {}, {}
        for dn in def_order:
            d, used_f, p_ctx = def_by_name[dn], set(), parse_ctx(def_by_name[dn].get("params", []), sorts, f"定义 {dn}")
            exp_gs, g_dbs = [], set()
            for rg in d.get("guards", []):
                eg, gs = expand_and_check(rg, p_ctx, sorts, ops, pred_defs, func_defs, g_dbs, used_f, counter)
                if gs != "Prop" or not (vars_in(eg) <= set(p_ctx.keys())):
                    raise GateError("ILL_FORMED_GUARD", f"定义 {dn!r} 守卫必须为 Prop")
                exp_gs.append(eg); g_dbs |= collect_conj_dbs(to_debruijn(eg, p_ctx))
            if d["kind"] == "predicate":
                eb, bs = expand_and_check(d.get("body"), p_ctx, sorts, ops, pred_defs, func_defs, g_dbs, used_f, counter)
                if bs != "Prop" or not (vars_in(eb) <= set(p_ctx.keys())):
                    raise GateError("ILL_FORMED_DEF", f"谓词定义 {dn!r} 类型或自由变元越界")
                pred_defs[dn] = {"param_vars": list(p_ctx.keys()), "arg_sorts": list(p_ctx.values()), "expanded_guards": exp_gs, "expanded_body": eb, "transitive_funcs": used_f}
            else:
                ret_s, rvar, uid = chk_id(d.get("ret_sort"), "返回类别"), chk_id(d.get("result_var"), "结果变元"), chk_id(d.get("uniqueness_step_id"), "唯一性步骤")
                if ret_s not in sorts or rvar in p_ctx:
                    raise GateError("ILL_FORMED_DEF", f"函数定义 {dn!r} 返回类别或结果变元冲突")
                spec_ctx = {**p_ctx, rvar: ret_s}
                es, ss = expand_and_check(d.get("spec_body"), spec_ctx, sorts, ops, pred_defs, func_defs, g_dbs, used_f, counter)
                if ss != "Prop" or not (vars_in(es) <= set(spec_ctx.keys())):
                    raise GateError("ILL_FORMED_DEF", f"函数定义 {dn!r} 特征公式自由变元越界")
                func_defs[dn] = {"param_vars": list(p_ctx.keys()), "param_ctx": p_ctx, "arg_sorts": list(p_ctx.values()), "ret_sort": ret_s, "result_var": rvar, "expanded_guards": exp_gs, "expanded_spec": es, "uniqueness_step_id": uid, "transitive_funcs": used_f}

        symbols = {**ops, **func_defs}
        model_digest = validate_finite_model(ir.get("finite_model"), sorts=sorted(sorts), operators=symbols)["model_sha256"] if "finite_model" in ir else None
        finite_model = ir.get("finite_model")
        raw_steps = ir.get("steps", [])
        if not raw_steps:
            raise GateError("EMPTY_STEPS", "推导图至少需要一个步骤节点")
        steps_by_id, step_ctxs = {}, {}
        for st in raw_steps:
            if not isinstance(st, dict) or (set(st.keys()) - _STEP_KEYS):
                raise GateError("INVALID_STEP", f"步骤节点结构或字段非法: {st!r}")
            sid = chk_id(st.get("id"), "步骤 ID")
            if sid in steps_by_id or st.get("source") not in _STEP_SOURCES:
                raise GateError("INVALID_STEP", f"步骤 {sid!r} ID 重复或 source 非法")
            steps_by_id[sid] = st; step_ctxs[sid] = parse_ctx(st.get("context", []), sorts, f"步骤 {sid}")
        target_id = chk_id(ir.get("target_step_id"), "目标步骤 ID")
        if target_id not in steps_by_id:
            raise GateError("MISSING_TARGET_STEP", f"目标步骤 {target_id!r} 不存在")

        step_records: Dict[str, Dict[str, Any]] = {}
        for sid, st in steps_by_id.items():
            s_ctx, raw_ins, up_ids = step_ctxs[sid], st.get("inputs", []), st.get("input_steps", [])
            if not isinstance(raw_ins, list) or not isinstance(up_ids, list) or (st["source"] == "open_premise" and (up_ids or raw_ins)):
                raise GateError("INVALID_STEP", f"步骤 {sid!r} 入参列表非法，或 open_premise 违规携带 inputs / input_steps")
            if any(not isinstance(u, str) or u not in steps_by_id for u in up_ids):
                raise GateError("UNKNOWN_UPSTREAM_STEP", f"步骤 {sid!r} 引用未知上游步骤")
            is_meta_unary = st["source"] == "standard_sig" and st.get("rule") in ("forall_intro", "def_spec_intro")
            if st["source"] != "open_premise" and ((len(up_ids) != 1 or len(raw_ins) != 0) if is_meta_unary else len(up_ids) != len(raw_ins)):
                raise GateError("PORT_ARITY_MISMATCH", f"步骤 {sid!r} input_steps 与 inputs 数量不符合规则元数")
            used_f, avail_g, exp_ins, db_ins, fn_calls = set(), set(), [], [], []
            for inp in raw_ins:
                ei, si = expand_and_check(inp, s_ctx, sorts, ops, pred_defs, func_defs, avail_g, used_f, counter, fn_calls=fn_calls)
                if si != "Prop":
                    raise GateError("SORT_MISMATCH", f"步骤 {sid!r} 入参必须为 Prop")
                dbi = to_debruijn(ei, s_ctx); exp_ins.append(ei); db_ins.append(dbi); avail_g |= collect_conj_dbs(dbi)
            out_g = avail_g if (st["source"] == "object_proof" or (st["source"] == "standard_sig" and st.get("rule") in _HYP_GUARD_RULES)) else set()
            eo, so = expand_and_check(st.get("output"), s_ctx, sorts, ops, pred_defs, func_defs, out_g, used_f, counter, fn_calls=fn_calls)
            if so != "Prop":
                raise GateError("SORT_MISMATCH", f"步骤 {sid!r} 输出必须为 Prop")
            rec: Dict[str, Any] = {"ctx": s_ctx, "sorts": sorted(sorts), "operators": symbols, "base_ops": ops, "in_exps": exp_ins, "in_dbs": db_ins, "out_exp": eo, "out_db": to_debruijn(eo, s_ctx), "port_insts": [], "fn_calls": fn_calls}
            if model_digest is not None:
                rec["finite_model"] = finite_model
            if not is_meta_unary:
                raw_insts = st.get("instantiations")
                if raw_insts is not None and (not isinstance(raw_insts, list) or len(raw_insts) != len(up_ids) or any(not isinstance(m, dict) for m in raw_insts)):
                    raise GateError("INVALID_INSTANTIATION", f"步骤 {sid!r} instantiations 必须为与 input_steps 等长的字典数组")
                inst_list = raw_insts if raw_insts is not None else [{} for _ in up_ids]
                port_g = set()
                for idx, (up_id, inst_map) in enumerate(zip(up_ids, inst_list)):
                    if set(inst_map.keys()) - set(step_ctxs[up_id].keys()):
                        raise GateError("INVALID_INSTANTIATION", f"步骤 {sid!r} 代换包含未知上游变元")
                    smap, perr = {}, None
                    for v_up, sort_up in step_ctxs[up_id].items():
                        try:
                            et, st_t = expand_and_check(inst_map.get(v_up, ["var", v_up]), s_ctx, sorts, ops, pred_defs, func_defs, set(port_g), used_f, counter, fn_calls=fn_calls)
                            if st_t != sort_up:
                                perr = f"端口代换变元 {v_up!r} 类别失配"; break
                            smap[v_up] = et
                        except GateError as gexc:
                            perr = gexc.message; break
                    rec["port_insts"].append((smap, perr)); port_g |= collect_conj_dbs(db_ins[idx])
            elif st.get("instantiations") is not None:
                raise GateError("INVALID_INSTANTIATION", f"步骤 {sid!r} 规则禁止携带 instantiations")
            if st.get("witness_term") is not None:
                rec["exp_witness"], rec["witness_sort"] = expand_and_check(st["witness_term"], s_ctx, sorts, ops, pred_defs, func_defs, avail_g, used_f, counter, fn_calls=fn_calls)
            if st["source"] == "standard_sig" and st.get("rule") == "eq_subst" and len(exp_ins) >= 1 and exp_ins[0][0] == "eq":
                sv = chk_id(st.get("schema_var"), "替换模式变元")
                if sv in s_ctx:
                    raise GateError("INVALID_SCHEMA_VAR", f"替换模式变元 {sv!r} 禁止与语境变元重名")
                _, eq_s = expand_and_check(exp_ins[0][1], s_ctx, sorts, ops, pred_defs, func_defs, avail_g, used_f, counter)
                epat, sp = expand_and_check(st.get("schema_pattern"), {**s_ctx, sv: eq_s}, sorts, ops, pred_defs, func_defs, avail_g, used_f, counter, fn_calls=fn_calls)
                if sp != "Prop":
                    raise GateError("SORT_MISMATCH", "eq_subst 模式必须为 Prop")
                rec["schema_var"], rec["exp_schema_pat"] = sv, epat
            if st["source"] == "standard_sig" and st.get("rule") == "def_spec_intro":
                fn, dargs = chk_id(st.get("def_name"), "保守函数名"), st.get("def_args")
                if fn not in func_defs or not isinstance(dargs, list):
                    raise GateError("ILL_FORMED_DEF_INTRO", f"步骤 {sid!r} 引用未声明保守函数或缺失 def_args 数组")
                used_f.add(fn); used_f.update(func_defs[fn]["transitive_funcs"])
                pairs = [expand_and_check(da, s_ctx, sorts, ops, pred_defs, func_defs, set(), used_f, counter, fn_calls=fn_calls) for da in dargs]
                exp_da = [p[0] for p in pairs]; fn_calls.append((fn, exp_da, ()))
                rec["def_name"], rec["exp_def_args"], rec["def_arg_sorts"] = fn, exp_da, [p[1] for p in pairs]
            deps = list(up_ids) + [func_defs[fn]["uniqueness_step_id"] for fn in sorted(used_f) if fn in func_defs]
            if any(uid not in steps_by_id for uid in deps):
                raise GateError("UNKNOWN_UPSTREAM_STEP", f"步骤 {sid!r} 引用未知唯一性步骤")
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
                raise GateError("UNKNOWN_UPSTREAM_STEP", f"函数定义 {fn!r} 引用未知唯一性步骤 {uid!r}")
            urec = step_records[uid]
            req_u = seq_formula(fdef["expanded_guards"], ["exists_unique", fdef["result_var"], fdef["ret_sort"], None, fdef["expanded_spec"]])
            alpha_map = dict(zip(fdef["param_vars"], [["var", uv] for uv in urec["ctx"]]))
            if urec["in_dbs"] or list(urec["ctx"].values()) != fdef["arg_sorts"] or urec["out_db"] != to_debruijn(subst_expr(req_u, alpha_map, counter), urec["ctx"]) or fn in urec["used_funcs"]:
                raise GateError("MISSING_UNIQUENESS_PROOF", f"函数定义 {fn!r} 唯一性步骤未证成匹配的 ∃! 命题")

        topo_steps, s_visiting, s_visited = [], set(), set()

        def _dfs_step(sid: str) -> None:
            if sid in s_visited:
                return
            if sid in s_visiting:
                raise GateError("CYCLIC_DERIVATION_DAG", f"检测到循环推导图边: {sid!r}")
            s_visiting.add(sid)
            for dep in step_records[sid]["deps"]:
                _dfs_step(dep)
            s_visiting.remove(sid); s_visited.add(sid); topo_steps.append(sid)

        for sid in steps_by_id:
            _dfs_step(sid)

        builtin_audit = audit_lean_suite(_default_lean_dir(), run_lean=run_lean, lean_cmd=lean_cmd, wsl_lean=wsl_lean, profile="sequent")
        if not builtin_audit.get("ok"):
            return _ill_formed("LEAN_SIGNATURE_GATE_FAILED", "内置纯核 Lean 4 标准签名库未通过门禁")
        builtin_hashes = set(builtin_audit.get("builtin_meta_source_hashes") or ()) | set((builtin_audit.get("source_hashes") or {}).values())
        target_object_compiled, uncompiled_lean = False, set()
        unbridged_gaps, open_premises, step_open_cones, step_finite_cones = [], {}, {}, {}
        for sid in topo_steps:
            st, rec, st_ctx_raw = steps_by_id[sid], step_records[sid], steps_by_id[sid].get("context", [])
            cone = set().union(*(step_open_cones[d] for d in rec["deps"])) if rec["deps"] else set()
            f_cone = set().union(*(step_finite_cones[d] for d in rec["deps"])) if rec["deps"] else set()
            for fn, call_args, call_bstack in rec["fn_calls"]:
                uid = func_defs[fn]["uniqueness_step_id"]; u_ctx, u_open = step_records[uid]["ctx"], step_open_cones[uid] - uncompiled_lean
                u_fvs = set().union(*(step_records[oid]["free_vars"] for oid in u_open)) if u_open else set()
                if not (u_fvs <= set(u_ctx.keys())):
                    raise GateError("MISSING_UNIQUENESS_PROOF", f"函数定义 {fn!r} 唯一性步骤依赖含额外自由变元的未消前提")
                bvars = {bv for bv, _ in call_bstack}
                if any(uv in u_fvs and (ca != ["var", uv] or uv in bvars or rec["ctx"].get(uv) != u_ctx[uv]) for uv, ca in zip(u_ctx.keys(), call_args)):
                    unbridged_gaps.append({"gap_id": f"gap:{sid}:fn:{fn}", "step_id": sid, "kind": "PORT_MISMATCH", "reason": f"保守函数 {fn!r} 的唯一性前提含未全称闭合自由形参，禁止实例化至异名或受约束实参", "context": st_ctx_raw, "formula": rec["out_exp"]}); cone.add(sid)
            for idx, (up_id, (smap, port_err)) in enumerate(zip(rec["up_ids"], rec["port_insts"])):
                up_rec, bridge_f = step_records[up_id], rec["in_exps"][idx]
                if port_err is None and (step_open_cones[up_id] - uncompiled_lean):
                    open_fvs = set().union(*(step_records[oid]["free_vars"] for oid in (step_open_cones[up_id] - uncompiled_lean)))
                    bad_v = next((v for v in up_rec["ctx"] if v in open_fvs and smap.get(v) != ["var", v]), None)
                    if bad_v is not None:
                        port_err = f"禁止对未消开放前提或断口中的自由变元 {bad_v!r} 做非恒等代换"
                if port_err is None:
                    inst_up = subst_expr(up_rec["out_exp"], smap, counter); bridge_f = ["imp", inst_up, rec["in_exps"][idx]]
                    if to_debruijn(inst_up, rec["ctx"]) != rec["in_dbs"][idx]:
                        port_err = "上游输出与下游入参 α-规范形不全等"
                if port_err is not None:
                    rec["free_vars"] |= vars_in(bridge_f)
                    unbridged_gaps.append({"gap_id": f"gap:{sid}:port{idx}", "step_id": sid, "kind": "PORT_MISMATCH", "reason": port_err, "from_step": up_id, "context": st_ctx_raw, "formula": bridge_f, "expected_input": rec["in_exps"][idx], "upstream_output": up_rec["out_exp"]}); cone.add(sid)
            if st["source"] == "open_premise":
                open_premises[sid] = {"step_id": sid, "context": st_ctx_raw, "ctx_map": rec["ctx"], "sequent_expr": rec["out_exp"], "sequent_db": rec["out_db"]}; cone.add(sid)
            elif st["source"] == "standard_sig":
                rule = str(st.get("rule") or "")
                err = _check_standard_rule(rule, rec, [steps_by_id[u] for u in rec["up_ids"]], func_defs, step_open_cones, step_records, counter, uncompiled_lean) if rule in _STANDARD_RULES else f"未知标准规则 {rule!r}"
                if err is not None:
                    unbridged_gaps.append({"gap_id": f"gap:{sid}:rule", "step_id": sid, "kind": "RULE_PORT_MISMATCH", "reason": err, "rule": rule, "context": st_ctx_raw, "formula": seq_formula(rec["in_exps"], rec["out_exp"]), "inputs": rec["in_exps"], "output": rec["out_exp"]}); cone.add(sid)
            elif st["source"] == "object_proof":
                if isinstance(st.get("proof"), dict) and st["proof"].get("kind") == "finite_model":
                    f_cone.add(sid)
                rec["unclosed_def_funcs"] = {fn for fn, df in func_defs.items() if (df["uniqueness_step_id"] not in step_open_cones) or (step_open_cones[df["uniqueness_step_id"]] - uncompiled_lean) or step_finite_cones.get(df["uniqueness_step_id"], False)}
                op_gap, compiled_ok = verify_object_proof_step(sid, st, rec, proj, builtin_hashes, allow_probe_exec=allow_probe_exec, run_lean=run_lean, lean_cmd=lean_cmd, wsl_lean=wsl_lean)
                if op_gap is not None:
                    if not run_lean and rec.get("static_lean_ok") and not (cone - uncompiled_lean) and not f_cone:
                        uncompiled_lean.add(sid)
                    unbridged_gaps.append(op_gap); cone.add(sid)
                if sid == target_id:
                    target_object_compiled = compiled_ok and op_gap is None
            step_open_cones[sid], step_finite_cones[sid] = cone, f_cone

        claimed_specs, claimed_list = [], []
        for idx, cp in enumerate(ir.get("claimed_premises", [])):
            if not isinstance(cp, dict) or set(cp.keys()) != {"context", "formula"}:
                raise GateError("INVALID_CLAIMED_PREMISE", "claimed_premises 元素必须仅含 context 与 formula")
            c_ctx = parse_ctx(cp.get("context", []), sorts, f"宣称前提 #{idx}")
            used = set()
            ce, cs = expand_and_check(cp.get("formula"), c_ctx, sorts, ops, pred_defs, func_defs, set(), used, counter)
            if cs != "Prop":
                raise GateError("SORT_MISMATCH", "宣称前提公式必须为 Prop")
            claimed_specs.append((set(c_ctx.items()), to_debruijn(ce, c_ctx))); claimed_list.append({"context": cp.get("context", []), "formula": ce, "used_funcs": used, "func_uids": [func_defs[fn]["uniqueness_step_id"] for fn in sorted(used) if fn in func_defs]})
        probes, diagnostics = ir.get("refutation_probes", []), []
        witness_records = build_witness_records(target_id, step_records, claimed_list, open_premises, step_open_cones, probes)
        refuted_direct = verify_refutation_probes(probes, steps_by_id, proj, allow_probe_exec=allow_probe_exec, step_records=witness_records, diagnostics=diagnostics)
        result = summarize_result(target_id, step_records, topo_steps, refuted_direct, unbridged_gaps, open_premises, claimed_specs, claimed_list, target_object_compiled, model_digest)
        result["witness_diagnostics"] = diagnostics
        return result
    except GateError as exc:
        return _ill_formed(exc.code, exc.message)

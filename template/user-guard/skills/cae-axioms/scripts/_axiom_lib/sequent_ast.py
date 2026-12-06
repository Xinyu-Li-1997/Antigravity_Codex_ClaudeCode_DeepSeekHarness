# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_axiom_lib.sequent_ast - 带语境精化类型语法树、有界递归、避捕获代换、保守谓词展开与 De Bruijn 规范化（纯 Python 3.11+ 标准库）。"""

from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

from .contract import GateError

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_']*\Z")
RESERVED_HEADS = frozenset({"var", "app", "eq", "not", "and", "or", "imp", "iff", "forall", "exists", "exists_unique"})
MAX_AST_DEPTH = 64


def _chk_depth(depth: int) -> int:
    if depth > MAX_AST_DEPTH:
        raise GateError("AST_DEPTH_EXCEEDED", f"语法树嵌套深度超出安全上限 {MAX_AST_DEPTH}")
    return depth + 1


def chk_id(val: Any, label: str, *, allow_prop: bool = False) -> str:
    if not isinstance(val, str) or not _IDENT_RE.match(val) or val in RESERVED_HEADS or (not allow_prop and val == "Prop"):
        raise GateError("INVALID_IDENTIFIER", f"{label} 必须为非保留合法标识符，实际为: {val!r}")
    return val


def fresh_var(used: Set[str], counter: List[int]) -> str:
    while f"_bv{counter[0]}" in used:
        counter[0] += 1
    name = f"_bv{counter[0]}"
    counter[0] += 1
    return name


def seq_formula(ins: List[Any], out: Any) -> Any:
    return out if not ins else (["imp", ins[0], out] if len(ins) == 1 else ["imp", ["and", *ins], out])


def parse_ctx(raw: Any, sorts: Set[str], label: str) -> Dict[str, str]:
    if not isinstance(raw, list):
        raise GateError("INVALID_CONTEXT", f"{label} 语境必须为数组")
    ctx: Dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict) or set(item.keys()) != {"var", "sort"}:
            raise GateError("INVALID_CONTEXT", f"{label} 语境项必须仅含 var 与 sort")
        v, s = chk_id(item["var"], "语境变元"), chk_id(item["sort"], "语境类别")
        if s not in sorts or v in ctx:
            raise GateError("INVALID_CONTEXT", f"{label} 变元 {v!r} 类别未声明或重复声明")
        ctx[v] = s
    return ctx


def vars_in(expr: Any, bound: FrozenSet[str] = frozenset(), free_only: bool = True, depth: int = 0) -> Set[str]:
    nd = _chk_depth(depth)
    if isinstance(expr, str):
        return {expr} if (not free_only or expr not in bound) else set()
    if not isinstance(expr, list) or not expr:
        return set()
    hd = expr[0]
    if hd == "var" and len(expr) == 2 and isinstance(expr[1], str):
        return {expr[1]} if (not free_only or expr[1] not in bound) else set()
    if hd == "app" and len(expr) == 3 and isinstance(expr[2], list):
        return set().union(*(vars_in(a, bound, free_only, nd) for a in expr[2])) if expr[2] else set()
    if hd in ("forall", "exists", "exists_unique") and len(expr) == 5 and isinstance(expr[1], str):
        nb = bound | {expr[1]}
        base = set() if free_only else {expr[1]}
        return base | (vars_in(expr[3], nb, free_only, nd) if expr[3] is not None else set()) | vars_in(expr[4], nb, free_only, nd)
    return set().union(*(vars_in(x, bound, free_only, nd) for x in expr[1:] if x is not None))


def subst_expr(expr: Any, mapping: Dict[str, Any], counter: List[int], depth: int = 0) -> Any:
    nd = _chk_depth(depth)
    if not mapping:
        return expr
    if isinstance(expr, str):
        return mapping.get(expr, ["var", expr])
    if not isinstance(expr, list) or not expr:
        return expr
    hd = expr[0]
    if hd == "var":
        return mapping.get(expr[1], expr)
    if hd == "app":
        return ["app", expr[1], [subst_expr(a, mapping, counter, nd) for a in expr[2]]]
    if hd in ("forall", "exists", "exists_unique"):
        bv, bsort, guard, body = expr[1], expr[2], expr[3], expr[4]
        sub_map = {k: v for k, v in mapping.items() if k != bv}
        if not sub_map:
            return expr
        rhs_fv = set().union(*(vars_in(v) for v in sub_map.values()))
        if bv in rhs_fv:
            fresh = fresh_var(rhs_fv | vars_in(guard, free_only=False) | vars_in(body, free_only=False) | set(sub_map.keys()), counter)
            guard = subst_expr(guard, {bv: ["var", fresh]}, counter, nd) if guard is not None else None
            body = subst_expr(body, {bv: ["var", fresh]}, counter, nd)
            bv = fresh
        return [hd, bv, bsort, (subst_expr(guard, sub_map, counter, nd) if guard is not None else None), subst_expr(body, sub_map, counter, nd)]
    return [hd, *[subst_expr(x, mapping, counter, nd) for x in expr[1:]]]


def _fold_assoc_db(hd: str, nodes: List[Tuple[Any, ...]]) -> Tuple[Any, ...]:
    flat: List[Tuple[Any, ...]] = []
    stack = list(reversed(nodes))
    while stack:
        cur = stack.pop()
        if isinstance(cur, tuple) and len(cur) == 3 and cur[0] == hd:
            stack.append(cur[2])
            stack.append(cur[1])
        else:
            flat.append(cur)
    acc = flat[-1]
    for prev in reversed(flat[:-1]):
        acc = (hd, prev, acc)
    return acc


def to_debruijn(expr: Any, ctx: Dict[str, str], bstack: Tuple[Tuple[str, str], ...] = (), depth: int = 0) -> Tuple[Any, ...]:
    nd = _chk_depth(depth)
    if isinstance(expr, str):
        expr = ["var", expr]
    hd = expr[0]
    if hd == "var":
        v = expr[1]
        for idx in range(len(bstack) - 1, -1, -1):
            if bstack[idx][0] == v:
                return ("bvar", len(bstack) - 1 - idx, bstack[idx][1])
        return ("fvar", v, ctx[v])
    if hd == "app":
        return ("app", expr[1], tuple(to_debruijn(a, ctx, bstack, nd) for a in expr[2]))
    if hd in ("and", "or"):
        return _fold_assoc_db(hd, [to_debruijn(x, ctx, bstack, nd) for x in expr[1:]])
    if hd in ("forall", "exists", "exists_unique"):
        bv, bs, g, b = expr[1], expr[2], expr[3], expr[4]
        nb = (*bstack, (bv, bs))
        return (hd, bs, (to_debruijn(g, ctx, nb, nd) if g is not None else None), to_debruijn(b, ctx, nb, nd))
    return (hd, *(to_debruijn(x, ctx, bstack, nd) for x in expr[1:]))


def shift_db(node: Any, delta: int = 1, cutoff: int = 0, depth: int = 0) -> Any:
    nd = _chk_depth(depth)
    if not isinstance(node, tuple) or not node:
        return node
    hd = node[0]
    if hd == "bvar":
        return ("bvar", node[1] + delta, node[2]) if node[1] >= cutoff else node
    if hd == "fvar":
        return node
    if hd == "app":
        return ("app", node[1], tuple(shift_db(a, delta, cutoff, nd) for a in node[2]))
    if hd in ("forall", "exists", "exists_unique"):
        return (hd, node[1], (shift_db(node[2], delta, cutoff + 1, nd) if node[2] is not None else None), shift_db(node[3], delta, cutoff + 1, nd))
    return (hd, *(shift_db(x, delta, cutoff, nd) for x in node[1:]))


def collect_conj_dbs(db_node: Tuple[Any, ...]) -> Set[Tuple[Any, ...]]:
    out: Set[Tuple[Any, ...]] = set()
    stack = [db_node]
    while stack:
        cur = stack.pop()
        out.add(cur)
        if isinstance(cur, tuple) and len(cur) == 3 and cur[0] == "and":
            stack.append(cur[2])
            stack.append(cur[1])
    return out


def _guard_satisfied(g_db: Tuple[Any, ...], avail_guards: Set[Tuple[Any, ...]]) -> bool:
    if g_db in avail_guards:
        return True
    atoms = [n for n in collect_conj_dbs(g_db) if not (isinstance(n, tuple) and len(n) == 3 and n[0] == "and")]
    return bool(atoms) and all(a in avail_guards for a in atoms)


def check_prop_eq_rule(rule: str, in_dbs: List[Tuple[Any, ...]], out_db: Tuple[Any, ...]) -> Optional[bool]:
    """校验无量词命题联结词与等词标准规则；不属于此类规则时返回 None。"""
    checks = {
        "id": lambda: len(in_dbs) == 1 and in_dbs[0] == out_db,
        "and_intro": lambda: len(in_dbs) >= 2 and _fold_assoc_db("and", in_dbs) == out_db,
        "and_elim_left": lambda: len(in_dbs) == 1 and in_dbs[0][0] == "and" and in_dbs[0][1] == out_db,
        "and_elim_right": lambda: len(in_dbs) == 1 and in_dbs[0][0] == "and" and in_dbs[0][2] == out_db,
        "or_intro_left": lambda: len(in_dbs) == 1 and out_db[0] == "or" and in_dbs[0] == out_db[1],
        "or_intro_right": lambda: len(in_dbs) == 1 and out_db[0] == "or" and in_dbs[0] == out_db[2],
        "modus_ponens": lambda: len(in_dbs) == 2 and in_dbs[1] == ("imp", in_dbs[0], out_db),
        "imp_trans": lambda: len(in_dbs) == 2 and in_dbs[0][0] == "imp" and in_dbs[1][0] == "imp" and in_dbs[0][2] == in_dbs[1][1] and out_db == ("imp", in_dbs[0][1], in_dbs[1][2]),
        "contrapositive": lambda: len(in_dbs) == 1 and in_dbs[0][0] == "imp" and out_db == ("imp", ("not", in_dbs[0][2]), ("not", in_dbs[0][1])),
        "iff_elim_mp": lambda: len(in_dbs) == 2 and in_dbs[1][0] == "iff" and in_dbs[0] == in_dbs[1][1] and out_db == in_dbs[1][2],
        "iff_elim_mpr": lambda: len(in_dbs) == 2 and in_dbs[1][0] == "iff" and in_dbs[0] == in_dbs[1][2] and out_db == in_dbs[1][1],
        "iff_intro": lambda: len(in_dbs) == 2 and out_db[0] == "iff" and in_dbs[0] == ("imp", out_db[1], out_db[2]) and in_dbs[1] == ("imp", out_db[2], out_db[1]),
        "eq_refl": lambda: len(in_dbs) == 0 and out_db[0] == "eq" and out_db[1] == out_db[2],
        "eq_symm": lambda: len(in_dbs) == 1 and in_dbs[0][0] == "eq" and out_db == ("eq", in_dbs[0][2], in_dbs[0][1]),
        "eq_trans": lambda: len(in_dbs) == 2 and in_dbs[0][0] == "eq" and in_dbs[1][0] == "eq" and in_dbs[0][2] == in_dbs[1][1] and out_db == ("eq", in_dbs[0][1], in_dbs[1][2]),
    }
    return checks[rule]() if rule in checks else None


def expand_and_check(
    expr: Any, ctx: Dict[str, str], sorts: Set[str], ops: Dict[str, Dict[str, Any]],
    pred_defs: Dict[str, Dict[str, Any]], func_defs: Dict[str, Dict[str, Any]],
    avail_guards: Set[Tuple[Any, ...]], used_funcs: Set[str], counter: List[int],
    bstack: Tuple[Tuple[str, str], ...] = (), fn_calls: Optional[List[Tuple[str, List[Any], Tuple[Tuple[str, str], ...]]]] = None,
    depth: int = 0,
) -> Tuple[Any, str]:
    nd = _chk_depth(depth)
    if isinstance(expr, str):
        expr = ["var", expr]
    if not isinstance(expr, list) or not expr or not isinstance(expr[0], str):
        raise GateError("ILL_FORMED_EXPR", f"非法表达式结构: {expr!r}")
    hd = expr[0]
    if hd == "var":
        if len(expr) != 2:
            raise GateError("ILL_FORMED_EXPR", f"非法变元节点: {expr!r}")
        v = chk_id(expr[1], "变元引用")
        for idx in range(len(bstack) - 1, -1, -1):
            if bstack[idx][0] == v:
                return ["var", v], bstack[idx][1]
        if v not in ctx:
            raise GateError("UNBOUND_FREE_VAR", f"自由变元 {v!r} 未在当前语境 {sorted(ctx)} 中声明")
        return ["var", v], ctx[v]
    if hd == "app":
        if len(expr) != 3 or not isinstance(expr[2], list):
            raise GateError("ILL_FORMED_EXPR", f"非法算子调用节点: {expr!r}")
        name, exp_args, arg_sorts = chk_id(expr[1], "算子调用名"), [], []
        for a in expr[2]:
            ea, sa = expand_and_check(a, ctx, sorts, ops, pred_defs, func_defs, avail_guards, used_funcs, counter, bstack, fn_calls, nd)
            exp_args.append(ea); arg_sorts.append(sa)
        if name in pred_defs:
            pdef = pred_defs[name]
            if arg_sorts != pdef["arg_sorts"]:
                raise GateError("SORT_MISMATCH", f"保守谓词 {name!r} 参数类型不匹配")
            for g_pat in pdef.get("expanded_guards", ()):
                g_inst = subst_expr(g_pat, dict(zip(pdef["param_vars"], exp_args)), counter)
                if not _guard_satisfied(to_debruijn(g_inst, ctx, bstack), avail_guards):
                    raise GateError("MISSING_DOMAIN_GUARD", f"保守谓词 {name!r} 缺失定义域守卫项: {g_inst!r}")
            return expand_and_check(subst_expr(pdef["expanded_body"], dict(zip(pdef["param_vars"], exp_args)), counter), ctx, sorts, ops, pred_defs, func_defs, avail_guards, used_funcs, counter, bstack, fn_calls, nd)
        sig = func_defs.get(name) or ops.get(name)
        if sig is None or arg_sorts != sig["arg_sorts"]:
            raise GateError("SORT_MISMATCH" if sig else "UNKNOWN_OPERATOR", f"算子 {name!r} 未声明或入参类型不匹配")
        if name in func_defs:
            used_funcs.add(name); used_funcs.update(func_defs[name]["transitive_funcs"])
            if fn_calls is not None:
                fn_calls.append((name, exp_args, bstack))
        for g_pat in sig.get("expanded_guards", ()):
            g_inst = subst_expr(g_pat, dict(zip(sig["param_vars"], exp_args)), counter)
            if not _guard_satisfied(to_debruijn(g_inst, ctx, bstack), avail_guards):
                raise GateError("MISSING_DOMAIN_GUARD", f"偏算子 {name!r} 缺失定义域守卫项: {g_inst!r}")
        return ["app", name, exp_args], sig["ret_sort"]
    if hd == "eq":
        if len(expr) != 3:
            raise GateError("ILL_FORMED_EXPR", "等词节点必须含两个子项")
        el, sl = expand_and_check(expr[1], ctx, sorts, ops, pred_defs, func_defs, avail_guards, used_funcs, counter, bstack, fn_calls, nd)
        er, sr = expand_and_check(expr[2], ctx, sorts, ops, pred_defs, func_defs, avail_guards, used_funcs, counter, bstack, fn_calls, nd)
        if sl != sr or sl == "Prop":
            raise GateError("SORT_MISMATCH", f"等词两侧须为同一非命题类别，实际为 {sl!r} 与 {sr!r}")
        return ["eq", el, er], "Prop"
    if hd == "not":
        if len(expr) != 2:
            raise GateError("ILL_FORMED_EXPR", "否定节点必须含单一子公式")
        ep, sp = expand_and_check(expr[1], ctx, sorts, ops, pred_defs, func_defs, avail_guards, used_funcs, counter, bstack, fn_calls, nd)
        if sp != "Prop":
            raise GateError("SORT_MISMATCH", "否定仅作用于 Prop")
        return ["not", ep], "Prop"
    if hd in ("and", "or"):
        if len(expr) < 3:
            raise GateError("ILL_FORMED_EXPR", f"{hd} 至少需要两个子公式")
        subs, local_g = [], set(avail_guards)
        for sub in expr[1:]:
            es, ss = expand_and_check(sub, ctx, sorts, ops, pred_defs, func_defs, local_g if hd == "and" else avail_guards, used_funcs, counter, bstack, fn_calls, nd)
            if ss != "Prop":
                raise GateError("SORT_MISMATCH", f"{hd} 子项必须为 Prop")
            subs.append(es)
            if hd == "and":
                local_g |= collect_conj_dbs(to_debruijn(es, ctx, bstack))
        return [hd, *subs], "Prop"
    if hd in ("imp", "iff"):
        if len(expr) != 3:
            raise GateError("ILL_FORMED_EXPR", f"{hd} 必须含两个子公式")
        ea, sa = expand_and_check(expr[1], ctx, sorts, ops, pred_defs, func_defs, avail_guards, used_funcs, counter, bstack, fn_calls, nd)
        rhs_g = avail_guards | (collect_conj_dbs(to_debruijn(ea, ctx, bstack)) if hd == "imp" else set())
        eb, sb = expand_and_check(expr[2], ctx, sorts, ops, pred_defs, func_defs, rhs_g, used_funcs, counter, bstack, fn_calls, nd)
        if sa != "Prop" or sb != "Prop":
            raise GateError("SORT_MISMATCH", f"{hd} 两侧必须为 Prop")
        return [hd, ea, eb], "Prop"
    if hd in ("forall", "exists", "exists_unique"):
        if len(expr) != 5:
            raise GateError("ILL_FORMED_EXPR", f"量词节点 {hd} 长度必须为 5")
        bv, bs = chk_id(expr[1], "约束变元"), chk_id(expr[2], "约束类别")
        if bs not in sorts:
            raise GateError("UNKNOWN_SORT", f"量词约束类别 {bs!r} 未声明")
        shifted_g = {shift_db(g, 1, 0) for g in avail_guards}
        nb, body_g, eg = (*bstack, (bv, bs)), set(shifted_g), None
        if expr[3] is not None:
            eg, sg = expand_and_check(expr[3], ctx, sorts, ops, pred_defs, func_defs, shifted_g, used_funcs, counter, nb, fn_calls, nd)
            if sg != "Prop":
                raise GateError("SORT_MISMATCH", "量词守卫必须为 Prop")
            body_g |= collect_conj_dbs(to_debruijn(eg, ctx, nb))
        eb, sb = expand_and_check(expr[4], ctx, sorts, ops, pred_defs, func_defs, body_g, used_funcs, counter, nb, fn_calls, nd)
        if sb != "Prop":
            raise GateError("SORT_MISMATCH", "量词主体必须为 Prop")
        return [hd, bv, bs, eg, eb], "Prop"
    raise GateError("UNKNOWN_AST_HEAD", f"未知语法树节点类型: {hd!r}")

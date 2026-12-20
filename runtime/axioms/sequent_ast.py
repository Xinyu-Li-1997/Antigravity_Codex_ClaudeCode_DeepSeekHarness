# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""带类型相继式抽象语法树校验、严格 JSON 读取、自由变元替换、de Bruijn 规约与定义展开模块。"""

from __future__ import annotations

import json
import math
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


class SequentError(ValueError):
    """带结构化错误码的相继式内核校验异常。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_']*\Z")
_LEAN_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)*\Z")
RESERVED_HEADS = frozenset({
    "var", "app", "eq", "not", "and", "or", "imp", "iff",
    "forall", "exists", "exists_unique",
})
MAX_AST_DEPTH = 64
MAX_FINITE_SORTS = 32
MAX_DOMAIN_SIZE = 256
MAX_TABLE_ROWS = 50000
MAX_EVALUATION_STEPS = 100000


def _reject_nonfinite_const(token: str) -> Any:
    raise SequentError("NON_FINITE_NUMBER", f"JSON 禁止包含非有限数值字面量: {token!r}")


def _parse_strict_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise SequentError("NON_FINITE_NUMBER", f"JSON 数值字面量溢出为非有限浮点数: {token!r}")
    return val


def load_strict_json(raw_bytes: bytes, label: str = "IR") -> dict[str, Any]:
    """严格解析无 BOM UTF-8 JSON 对象，拒绝重复键与非有限数字字面量。"""
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SequentError("INVALID_UTF8", f"{label} 必须为有效 UTF-8 编码: {exc}") from exc
    if text.startswith("\ufeff"):
        raise SequentError("BOM_REJECTED", f"{label} 禁止包含 UTF-8 BOM")

    def _no_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise SequentError("DUPLICATE_JSON_KEY", f"{label} 存在重复 JSON 键: {k!r}")
            out[k] = v
        return out

    try:
        doc = json.loads(
            text,
            object_pairs_hook=_no_dup_pairs,
            parse_constant=_reject_nonfinite_const,
            parse_float=_parse_strict_float,
        )
    except SequentError:
        raise
    except (ValueError, RecursionError) as exc:
        raise SequentError("INVALID_JSON", f"{label} JSON 解析失败: {exc}") from exc
    if not isinstance(doc, dict):
        raise SequentError("INVALID_SCHEMA", f"{label} 顶层必须为 JSON 对象")
    return doc


def _require_safe_path(path: Path, label: str) -> Path:
    if not core.is_safe_local_path(path):
        raise SequentError("UNSAFE_PATH", f"{label} 包含符号链接、重解析点或非法路径: {path}")
    return path


def _extract_domain_conditions(entry: dict[str, Any], label: str) -> list[Any]:
    """读取规范字段 domain_conditions（兼容旧别名 guards），禁止同时出现。"""
    has_dc = "domain_conditions" in entry
    has_g = "guards" in entry
    if has_dc and has_g:
        raise SequentError("DUPLICATE_DOMAIN_CONDITION_KEY", f"{label} 禁止同时声明 domain_conditions 与 guards")
    raw = entry.get("domain_conditions" if has_dc else "guards", [])
    if not isinstance(raw, list):
        raise SequentError("ILL_FORMED_DOMAIN_CONDITION", f"{label} 定义域限定前提必须为数组")
    return raw


def _chk_depth(depth: int) -> int:
    if depth > MAX_AST_DEPTH:
        raise SequentError("AST_DEPTH_EXCEEDED", f"语法树嵌套深度超出安全上限 {MAX_AST_DEPTH}")
    return depth + 1


def chk_id(val: Any, label: str, *, allow_prop: bool = False) -> str:
    if (
        not isinstance(val, str)
        or not _IDENT_RE.match(val)
        or val in RESERVED_HEADS
        or (not allow_prop and val == "Prop")
    ):
        raise SequentError("INVALID_IDENTIFIER", f"{label} 必须为非保留合法标识符，实际为: {val!r}")
    return val


def fresh_var(used: set[str], counter: list[int]) -> str:
    while f"_bv{counter[0]}" in used:
        counter[0] += 1
    name = f"_bv{counter[0]}"
    counter[0] += 1
    return name


def seq_formula(ins: list[Any], out: Any) -> Any:
    if not ins:
        return out
    if len(ins) == 1:
        return ["imp", ins[0], out]
    return ["imp", ["and", *ins], out]


def parse_ctx(raw: Any, sorts: set[str], label: str) -> dict[str, str]:
    if not isinstance(raw, list):
        raise SequentError("INVALID_CONTEXT", f"{label} 语境必须为数组")
    ctx: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict) or set(item.keys()) != {"var", "sort"}:
            raise SequentError("INVALID_CONTEXT", f"{label} 语境项必须仅含 var 与 sort")
        v = chk_id(item["var"], "语境变元")
        s = chk_id(item["sort"], "语境类别")
        if s not in sorts or v in ctx:
            raise SequentError("INVALID_CONTEXT", f"{label} 变元 {v!r} 类别未声明或重复声明")
        ctx[v] = s
    return ctx


def vars_in(
    expr: Any,
    bound: frozenset[str] = frozenset(),
    free_only: bool = True,
    depth: int = 0,
) -> set[str]:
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
        dom_v = vars_in(expr[3], nb, free_only, nd) if expr[3] is not None else set()
        return base | dom_v | vars_in(expr[4], nb, free_only, nd)
    return set().union(*(vars_in(x, bound, free_only, nd) for x in expr[1:] if x is not None))


def subst_expr(expr: Any, mapping: dict[str, Any], counter: list[int], depth: int = 0) -> Any:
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
        bv, bsort, dom_cond, body = expr[1], expr[2], expr[3], expr[4]
        sub_map = {k: v for k, v in mapping.items() if k != bv}
        if not sub_map:
            return expr
        rhs_fv = set().union(*(vars_in(v) for v in sub_map.values()))
        if bv in rhs_fv:
            used = (
                rhs_fv
                | vars_in(dom_cond, free_only=False)
                | vars_in(body, free_only=False)
                | set(sub_map.keys())
            )
            fresh = fresh_var(used, counter)
            dom_cond = subst_expr(dom_cond, {bv: ["var", fresh]}, counter, nd) if dom_cond is not None else None
            body = subst_expr(body, {bv: ["var", fresh]}, counter, nd)
            bv = fresh
        new_dom = subst_expr(dom_cond, sub_map, counter, nd) if dom_cond is not None else None
        return [hd, bv, bsort, new_dom, subst_expr(body, sub_map, counter, nd)]
    return [hd, *[subst_expr(x, mapping, counter, nd) for x in expr[1:]]]


def _fold_assoc_db(hd: str, nodes: list[tuple[Any, ...]]) -> tuple[Any, ...]:
    flat: list[tuple[Any, ...]] = []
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


def to_debruijn(
    expr: Any,
    ctx: dict[str, str],
    bstack: tuple[tuple[str, str], ...] = (),
    depth: int = 0,
) -> tuple[Any, ...]:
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
        bv, bs, dom_cond, body = expr[1], expr[2], expr[3], expr[4]
        nb = (*bstack, (bv, bs))
        db_dom = to_debruijn(dom_cond, ctx, nb, nd) if dom_cond is not None else None
        return (hd, bs, db_dom, to_debruijn(body, ctx, nb, nd))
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
        shifted_dom = shift_db(node[2], delta, cutoff + 1, nd) if node[2] is not None else None
        return (hd, node[1], shifted_dom, shift_db(node[3], delta, cutoff + 1, nd))
    return (hd, *(shift_db(x, delta, cutoff, nd) for x in node[1:]))


def collect_conj_dbs(db_node: tuple[Any, ...]) -> set[tuple[Any, ...]]:
    out: set[tuple[Any, ...]] = set()
    stack = [db_node]
    while stack:
        cur = stack.pop()
        out.add(cur)
        if isinstance(cur, tuple) and len(cur) == 3 and cur[0] == "and":
            stack.append(cur[2])
            stack.append(cur[1])
    return out


def _domain_condition_satisfied(c_db: tuple[Any, ...], avail_conds: set[tuple[Any, ...]]) -> bool:
    if c_db in avail_conds:
        return True
    atoms = [n for n in collect_conj_dbs(c_db) if not (isinstance(n, tuple) and len(n) == 3 and n[0] == "and")]
    return bool(atoms) and all(a in avail_conds for a in atoms)


def check_prop_eq_rule(rule: str, in_dbs: list[tuple[Any, ...]], out_db: tuple[Any, ...]) -> bool | None:
    """校验无量词命题联结词与等词标准规则；不属于此类规则时返回 None。"""
    checks = {
        "id": lambda: len(in_dbs) == 1 and in_dbs[0] == out_db,
        "and_intro": lambda: len(in_dbs) >= 2 and _fold_assoc_db("and", in_dbs) == out_db,
        "and_elim_left": lambda: len(in_dbs) == 1 and in_dbs[0][0] == "and" and in_dbs[0][1] == out_db,
        "and_elim_right": lambda: len(in_dbs) == 1 and in_dbs[0][0] == "and" and in_dbs[0][2] == out_db,
        "or_intro_left": lambda: len(in_dbs) == 1 and out_db[0] == "or" and in_dbs[0] == out_db[1],
        "or_intro_right": lambda: len(in_dbs) == 1 and out_db[0] == "or" and in_dbs[0] == out_db[2],
        "modus_ponens": lambda: len(in_dbs) == 2 and in_dbs[1] == ("imp", in_dbs[0], out_db),
        "imp_trans": lambda: (
            len(in_dbs) == 2
            and in_dbs[0][0] == "imp"
            and in_dbs[1][0] == "imp"
            and in_dbs[0][2] == in_dbs[1][1]
            and out_db == ("imp", in_dbs[0][1], in_dbs[1][2])
        ),
        "contrapositive": lambda: (
            len(in_dbs) == 1
            and in_dbs[0][0] == "imp"
            and out_db == ("imp", ("not", in_dbs[0][2]), ("not", in_dbs[0][1]))
        ),
        "iff_elim_mp": lambda: len(in_dbs) == 2 and in_dbs[1][0] == "iff" and in_dbs[0] == in_dbs[1][1] and out_db == in_dbs[1][2],
        "iff_elim_mpr": lambda: len(in_dbs) == 2 and in_dbs[1][0] == "iff" and in_dbs[0] == in_dbs[1][2] and out_db == in_dbs[1][1],
        "iff_intro": lambda: (
            len(in_dbs) == 2
            and out_db[0] == "iff"
            and in_dbs[0] == ("imp", out_db[1], out_db[2])
            and in_dbs[1] == ("imp", out_db[2], out_db[1])
        ),
        "eq_refl": lambda: len(in_dbs) == 0 and out_db[0] == "eq" and out_db[1] == out_db[2],
        "eq_symm": lambda: len(in_dbs) == 1 and in_dbs[0][0] == "eq" and out_db == ("eq", in_dbs[0][2], in_dbs[0][1]),
        "eq_trans": lambda: (
            len(in_dbs) == 2
            and in_dbs[0][0] == "eq"
            and in_dbs[1][0] == "eq"
            and in_dbs[0][2] == in_dbs[1][1]
            and out_db == ("eq", in_dbs[0][1], in_dbs[1][2])
        ),
    }
    return checks[rule]() if rule in checks else None


def expand_and_check(
    expr: Any,
    ctx: dict[str, str],
    sorts: set[str],
    ops: dict[str, dict[str, Any]],
    pred_defs: dict[str, dict[str, Any]],
    func_defs: dict[str, dict[str, Any]],
    avail_conds: set[tuple[Any, ...]],
    used_funcs: set[str],
    counter: list[int],
    bstack: tuple[tuple[str, str], ...] = (),
    fn_calls: list[tuple[str, list[Any], tuple[tuple[str, str], ...]]] | None = None,
    depth: int = 0,
) -> tuple[Any, str]:
    nd = _chk_depth(depth)
    if isinstance(expr, str):
        expr = ["var", expr]
    if not isinstance(expr, list) or not expr or not isinstance(expr[0], str):
        raise SequentError("ILL_FORMED_EXPR", f"非法表达式结构: {expr!r}")
    hd = expr[0]
    if hd == "var":
        if len(expr) != 2:
            raise SequentError("ILL_FORMED_EXPR", f"非法变元节点: {expr!r}")
        v = chk_id(expr[1], "变元引用")
        for idx in range(len(bstack) - 1, -1, -1):
            if bstack[idx][0] == v:
                return ["var", v], bstack[idx][1]
        if v not in ctx:
            raise SequentError("UNBOUND_FREE_VAR", f"自由变元 {v!r} 未在当前语境 {sorted(ctx)} 中声明")
        return ["var", v], ctx[v]
    if hd == "app":
        if len(expr) != 3 or not isinstance(expr[2], list):
            raise SequentError("ILL_FORMED_EXPR", f"非法算子调用节点: {expr!r}")
        name = chk_id(expr[1], "算子调用名")
        exp_args: list[Any] = []
        arg_sorts: list[str] = []
        for a in expr[2]:
            ea, sa = expand_and_check(
                a, ctx, sorts, ops, pred_defs, func_defs,
                avail_conds, used_funcs, counter, bstack, fn_calls, nd,
            )
            exp_args.append(ea)
            arg_sorts.append(sa)
        if name in pred_defs:
            pdef = pred_defs[name]
            if arg_sorts != pdef["arg_sorts"]:
                raise SequentError("SORT_MISMATCH", f"保守谓词 {name!r} 参数类型不匹配")
            pmap = dict(zip(pdef["param_vars"], exp_args))
            for dc_pat in pdef.get("expanded_domain_conditions", ()):
                dc_inst = subst_expr(dc_pat, pmap, counter)
                if not _domain_condition_satisfied(to_debruijn(dc_inst, ctx, bstack), avail_conds):
                    raise SequentError(
                        "MISSING_DOMAIN_CONDITION",
                        f"保守谓词 {name!r} 缺失定义域限定前提: {dc_inst!r}",
                    )
            return expand_and_check(
                subst_expr(pdef["expanded_body"], pmap, counter),
                ctx, sorts, ops, pred_defs, func_defs,
                avail_conds, used_funcs, counter, bstack, fn_calls, nd,
            )
        sig = func_defs.get(name) or ops.get(name)
        if sig is None or arg_sorts != sig["arg_sorts"]:
            raise SequentError(
                "SORT_MISMATCH" if sig else "UNKNOWN_OPERATOR",
                f"算子 {name!r} 未声明或入参类型不匹配",
            )
        if name in func_defs:
            used_funcs.add(name)
            used_funcs.update(func_defs[name]["transitive_funcs"])
            if fn_calls is not None:
                fn_calls.append((name, exp_args, bstack))
        pmap = dict(zip(sig["param_vars"], exp_args))
        for dc_pat in sig.get("expanded_domain_conditions", ()):
            dc_inst = subst_expr(dc_pat, pmap, counter)
            if not _domain_condition_satisfied(to_debruijn(dc_inst, ctx, bstack), avail_conds):
                raise SequentError(
                    "MISSING_DOMAIN_CONDITION",
                    f"偏算子 {name!r} 缺失定义域限定前提: {dc_inst!r}",
                )
        return ["app", name, exp_args], sig["ret_sort"]
    if hd == "eq":
        if len(expr) != 3:
            raise SequentError("ILL_FORMED_EXPR", "等词节点必须含两个子项")
        el, sl = expand_and_check(
            expr[1], ctx, sorts, ops, pred_defs, func_defs,
            avail_conds, used_funcs, counter, bstack, fn_calls, nd,
        )
        er, sr = expand_and_check(
            expr[2], ctx, sorts, ops, pred_defs, func_defs,
            avail_conds, used_funcs, counter, bstack, fn_calls, nd,
        )
        if sl != sr or sl == "Prop":
            raise SequentError("SORT_MISMATCH", f"等词两侧须为同一非命题类别，实际为 {sl!r} 与 {sr!r}")
        return ["eq", el, er], "Prop"
    if hd == "not":
        if len(expr) != 2:
            raise SequentError("ILL_FORMED_EXPR", "否定节点必须含单一子公式")
        ep, sp = expand_and_check(
            expr[1], ctx, sorts, ops, pred_defs, func_defs,
            avail_conds, used_funcs, counter, bstack, fn_calls, nd,
        )
        if sp != "Prop":
            raise SequentError("SORT_MISMATCH", "否定仅作用于 Prop")
        return ["not", ep], "Prop"
    if hd in ("and", "or"):
        if len(expr) < 3:
            raise SequentError("ILL_FORMED_EXPR", f"{hd} 至少需要两个子公式")
        subs: list[Any] = []
        local_c = set(avail_conds)
        for sub in expr[1:]:
            es, ss = expand_and_check(
                sub, ctx, sorts, ops, pred_defs, func_defs,
                local_c if hd == "and" else avail_conds,
                used_funcs, counter, bstack, fn_calls, nd,
            )
            if ss != "Prop":
                raise SequentError("SORT_MISMATCH", f"{hd} 子项必须为 Prop")
            subs.append(es)
            if hd == "and":
                local_c |= collect_conj_dbs(to_debruijn(es, ctx, bstack))
        return [hd, *subs], "Prop"
    if hd in ("imp", "iff"):
        if len(expr) != 3:
            raise SequentError("ILL_FORMED_EXPR", f"{hd} 必须含两个子公式")
        ea, sa = expand_and_check(
            expr[1], ctx, sorts, ops, pred_defs, func_defs,
            avail_conds, used_funcs, counter, bstack, fn_calls, nd,
        )
        rhs_c = avail_conds | (collect_conj_dbs(to_debruijn(ea, ctx, bstack)) if hd == "imp" else set())
        eb, sb = expand_and_check(
            expr[2], ctx, sorts, ops, pred_defs, func_defs,
            rhs_c, used_funcs, counter, bstack, fn_calls, nd,
        )
        if sa != "Prop" or sb != "Prop":
            raise SequentError("SORT_MISMATCH", f"{hd} 两侧必须为 Prop")
        return [hd, ea, eb], "Prop"
    if hd in ("forall", "exists", "exists_unique"):
        if len(expr) != 5:
            raise SequentError("ILL_FORMED_EXPR", f"量词节点 {hd} 长度必须为 5")
        bv = chk_id(expr[1], "约束变元")
        bs = chk_id(expr[2], "约束类别")
        if bs not in sorts:
            raise SequentError("UNKNOWN_SORT", f"量词约束类别 {bs!r} 未声明")
        shifted_c = {shift_db(g, 1, 0) for g in avail_conds}
        nb = (*bstack, (bv, bs))
        body_c = set(shifted_c)
        ed: Any = None
        if expr[3] is not None:
            ed, sd = expand_and_check(
                expr[3], ctx, sorts, ops, pred_defs, func_defs,
                shifted_c, used_funcs, counter, nb, fn_calls, nd,
            )
            if sd != "Prop":
                raise SequentError("SORT_MISMATCH", "量词定义域限定前提必须为 Prop")
            body_c |= collect_conj_dbs(to_debruijn(ed, ctx, nb))
        eb, sb = expand_and_check(
            expr[4], ctx, sorts, ops, pred_defs, func_defs,
            body_c, used_funcs, counter, nb, fn_calls, nd,
        )
        if sb != "Prop":
            raise SequentError("SORT_MISMATCH", "量词主体必须为 Prop")
        return [hd, bv, bs, ed, eb], "Prop"
    raise SequentError("UNKNOWN_AST_HEAD", f"未知语法树节点类型: {hd!r}")

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""带类型相继式推导图拼装、前提赤字清算、声明式有限模型求值与净室保真包导出模块（纯 Python 3.14 标准库）。"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

try:
    from runtime.l0_core import core
    from runtime.axioms import lexicon_engine
except ImportError:
    import core  # type: ignore[no-redef]
    import lexicon_engine  # type: ignore[no-redef]

# ---------------------------------------------------------------------------
# 异常、常量与严格 JSON 解析
# ---------------------------------------------------------------------------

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

BUILTIN_LEAN_MODULES = frozenset({"CoreSignatures", "GeneratedLexicon", "CaseWitnesses", "KernelAudit"})
_CAE_SYMBOL_RE = re.compile(r"\bCaeAxioms\.(?:Core|Generated|Witnesses)\.[A-Za-z0-9_'.]+")

_STEP_SOURCES = frozenset({"standard_sig", "object_proof", "open_premise"})
_STEP_KEYS = frozenset({
    "id", "context", "inputs", "output", "source", "rule", "input_steps",
    "instantiations", "witness_term", "schema_var", "schema_pattern",
    "def_name", "def_args", "proof", "concept_cids",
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


# ---------------------------------------------------------------------------
# 语法树、避捕获代换、保守展开与 De Bruijn 规范化
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 声明式有限模型求值器（作用域严格限于 declared_finite_model）
# ---------------------------------------------------------------------------

def _fm_fail(message: str, code: str = "INVALID_FINITE_MODEL") -> None:
    raise SequentError(code, message)


def _fm_atom(value: Any) -> tuple[str, str]:
    if type(value) not in (str, int, bool):
        _fm_fail("有限域元素只支持字符串、整数和布尔值")
    if isinstance(value, str) and len(value) > 1024:
        _fm_fail("有限域元素标记过长")
    return type(value).__name__, json.dumps(value, ensure_ascii=False)


class FiniteModel:
    """独立求值器：在有界笛卡尔积解释表上核验相继式与具体反模型。"""

    def __init__(self, model: Any, *, sorts: list[str], operators: dict[str, Any]) -> None:
        self.work = 0
        self.empty_restricted_quantifiers = 0
        if not isinstance(model, dict) or set(model) != {"domains", "operators"}:
            _fm_fail("有限模型必须仅含 domains 和 operators")
        if not isinstance(sorts, (list, tuple, set)) or len(sorts) > MAX_FINITE_SORTS:
            _fm_fail("有限模型类别声明非法或过多")
        if len(set(sorts)) != len(sorts) or not all(isinstance(s, str) for s in sorts):
            _fm_fail("有限模型类别名称重复或非法")
        if not isinstance(model["domains"], dict) or set(model["domains"]) != set(sorts):
            _fm_fail("domains 必须精确覆盖全部声明类别")
        if not isinstance(operators, dict) or not isinstance(model["operators"], dict):
            _fm_fail("算子签名与解释表必须为对象")
        if set(model["operators"]) != set(operators):
            _fm_fail("operators 必须精确覆盖全部声明算子")

        self.domains: dict[str, list[Any]] = {}
        self.domain_keys: dict[str, set[tuple[str, str]]] = {}
        for sort in sorts:
            chk_id(sort, "有限模型类别")
            domain = model["domains"][sort]
            if not isinstance(domain, list) or not (1 <= len(domain) <= MAX_DOMAIN_SIZE):
                _fm_fail("每个声明类别必须具有非空且有界的完整有限域")
            keys = [_fm_atom(value) for value in domain]
            if len(set(keys)) != len(keys):
                _fm_fail("有限域包含重复元素")
            self.domains[sort] = sorted(domain, key=_fm_atom)
            self.domain_keys[sort] = set(keys)

        self.operators = operators
        self.tables: dict[str, dict[tuple[tuple[str, str], ...], Any]] = {}
        canonical: dict[str, Any] = {"domains": self.domains, "operators": {}}
        total_rows = 0
        for name, signature in operators.items():
            chk_id(name, "有限模型算子")
            if not isinstance(signature, dict):
                _fm_fail("算子签名必须为对象")
            args = signature.get("arg_sorts")
            params = signature.get("param_vars")
            ret = signature.get("ret_sort")
            if (
                not isinstance(args, list)
                or not isinstance(params, list)
                or len(params) != len(args)
                or len(set(params)) != len(params)
                or any(s not in self.domains for s in args)
                or ret not in {*self.domains, "Prop"}
            ):
                _fm_fail("有限模型算子参数或返回类别非法")
            for param in params:
                chk_id(param, "有限模型形参")
            required_rows = math.prod(len(self.domains[s]) for s in args)
            total_rows += required_rows
            if total_rows > MAX_TABLE_ROWS:
                _fm_fail("有限模型完整解释表超过工作量上限", "FINITE_MODEL_BUDGET_EXCEEDED")
            declaration = model["operators"][name]
            if not isinstance(declaration, dict) or set(declaration) != {"table"}:
                _fm_fail("每个算子解释必须仅含 table")
            rows = declaration["table"]
            if not isinstance(rows, list) or len(rows) != required_rows:
                _fm_fail("算子解释表必须完整覆盖参数有限域的笛卡尔积")
            table: dict[tuple[tuple[str, str], ...], Any] = {}
            for row in rows:
                self.tick()
                if not isinstance(row, dict) or set(row) != {"args", "value"}:
                    _fm_fail("解释表行必须仅含 args 和 value")
                actual = row["args"]
                if not isinstance(actual, list) or len(actual) != len(args):
                    _fm_fail("解释表行的参数数目错误")
                for value, sort in zip(actual, args):
                    self.require_member(value, sort)
                if ret == "Prop":
                    if type(row["value"]) is not bool:
                        _fm_fail("命题算子必须返回严格布尔值")
                else:
                    self.require_member(row["value"], ret)
                key = tuple(_fm_atom(value) for value in actual)
                if key in table:
                    _fm_fail("解释表存在重复参数行")
                table[key] = row["value"]
            self.tables[name] = table
            canonical["operators"][name] = {
                "table": sorted(rows, key=lambda r: tuple(_fm_atom(v) for v in r["args"]))
            }

        self.table_rows = total_rows
        raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.model_sha256 = hashlib.sha256(raw.encode("utf-8")).hexdigest()

        for name, signature in operators.items():
            context = dict(zip(signature["param_vars"], signature["arg_sorts"]))
            for dc in signature.get("expanded_domain_conditions", []):
                if self.infer(dc, context) != "Prop":
                    _fm_fail("算子定义域限定前提必须为命题")
            if "expanded_spec" in signature:
                result = chk_id(signature.get("result_var"), "保守函数结果变元")
                if result in context or signature["ret_sort"] == "Prop":
                    _fm_fail("保守函数结果变元或类别非法")
                if self.infer(signature["expanded_spec"], {**context, result: signature["ret_sort"]}) != "Prop":
                    _fm_fail("保守函数特征公式必须为命题")
                for values in itertools.product(*(self.domains[s] for s in signature["arg_sorts"])):
                    assignment = dict(zip(context, values))
                    if not all(self.evaluate(g, assignment) for g in signature.get("expanded_domain_conditions", [])):
                        continue
                    witnesses = []
                    for candidate in self.domains[signature["ret_sort"]]:
                        if self.evaluate(signature["expanded_spec"], {**assignment, result: candidate}):
                            witnesses.append(candidate)
                    actual = self.tables[name][tuple(_fm_atom(v) for v in values)]
                    if len(witnesses) != 1 or _fm_atom(witnesses[0]) != _fm_atom(actual):
                        _fm_fail("有限模型未满足保守函数的唯一特征公式")
        self.empty_restricted_quantifiers = 0

    def tick(self, depth: int = 0) -> None:
        self.work += 1
        if depth > MAX_AST_DEPTH or self.work > MAX_EVALUATION_STEPS:
            _fm_fail("有限模型求值超过深度或工作量上限", "FINITE_MODEL_BUDGET_EXCEEDED")

    def require_member(self, value: Any, sort: str) -> None:
        if sort not in self.domain_keys or _fm_atom(value) not in self.domain_keys[sort]:
            _fm_fail("赋值或运算结果不属于声明的有限类别")

    def infer(self, expr: Any, context: dict[str, str], depth: int = 0) -> str:
        self.tick(depth)
        if isinstance(expr, str):
            expr = ["var", expr]
        if not isinstance(expr, list) or not expr:
            _fm_fail("有限模型表达式必须为合法语法树")
        head = expr[0]
        if head == "var" and len(expr) == 2:
            name = chk_id(expr[1], "有限模型变元")
            if name not in context:
                _fm_fail("有限模型表达式含未绑定变元")
            return context[name]
        if head == "app" and len(expr) == 3 and isinstance(expr[2], list):
            name = chk_id(expr[1], "有限模型算子引用")
            if name not in self.operators:
                _fm_fail("有限模型表达式引用未知算子")
            signature = self.operators[name]
            if [self.infer(a, context, depth + 1) for a in expr[2]] != signature["arg_sorts"]:
                _fm_fail("有限模型表达式的算子参数类型错误")
            return signature["ret_sort"]
        if head == "eq" and len(expr) == 3:
            left, right = [self.infer(e, context, depth + 1) for e in expr[1:]]
            if left != right or left == "Prop":
                _fm_fail("等词必须连接同一非命题类别")
            return "Prop"
        if head in ("forall", "exists", "exists_unique") and len(expr) == 5:
            variable, sort = chk_id(expr[1], "量词变元"), expr[2]
            if sort not in self.domains:
                _fm_fail("量词类别没有完整有限域")
            nested = {**context, variable: sort}
            if expr[3] is not None and self.infer(expr[3], nested, depth + 1) != "Prop":
                _fm_fail("量词定义域限定前提必须为命题")
            if self.infer(expr[4], nested, depth + 1) != "Prop":
                _fm_fail("量词主体必须为命题")
            return "Prop"
        arity_ok = (
            (head == "not" and len(expr) == 2)
            or (head in ("imp", "iff") and len(expr) == 3)
            or (head in ("and", "or") and len(expr) >= 3)
        )
        if arity_ok and all(self.infer(e, context, depth + 1) == "Prop" for e in expr[1:]):
            return "Prop"
        _fm_fail("未知、类型错误或参数数目错误的有限模型表达式")
        return "Prop"

    def evaluate(self, expr: Any, assignment: dict[str, Any], depth: int = 0) -> Any:
        self.tick(depth)
        if isinstance(expr, str):
            expr = ["var", expr]
        head = expr[0]
        if head == "var":
            return assignment[expr[1]]
        if head == "app":
            values = [self.evaluate(a, assignment, depth + 1) for a in expr[2]]
            signature = self.operators[expr[1]]
            bound = dict(zip(signature["param_vars"], values))
            if not all(self.evaluate(g, bound, depth + 1) for g in signature.get("expanded_domain_conditions", [])):
                _fm_fail("具体赋值未满足被调用算子的定义域限定前提", "UNSATISFIED_FINITE_DOMAIN_CONDITION")
            return self.tables[expr[1]][tuple(_fm_atom(v) for v in values)]
        if head == "eq":
            return _fm_atom(self.evaluate(expr[1], assignment, depth + 1)) == _fm_atom(
                self.evaluate(expr[2], assignment, depth + 1)
            )
        if head == "not":
            return not self.evaluate(expr[1], assignment, depth + 1)
        if head == "and":
            return all(self.evaluate(e, assignment, depth + 1) for e in expr[1:])
        if head == "or":
            result = False
            for e in expr[1:]:
                if self.evaluate(e, assignment, depth + 1):
                    result = True
            return result
        if head == "imp":
            return (not self.evaluate(expr[1], assignment, depth + 1)) or self.evaluate(expr[2], assignment, depth + 1)
        if head == "iff":
            return self.evaluate(expr[1], assignment, depth + 1) == self.evaluate(expr[2], assignment, depth + 1)
        variable, sort, dom_cond, body = expr[1:]
        admissible = 0
        satisfied = 0
        for value in self.domains[sort]:
            bound = {**assignment, variable: value}
            if dom_cond is not None and not self.evaluate(dom_cond, bound, depth + 1):
                continue
            admissible += 1
            truth = self.evaluate(body, bound, depth + 1)
            satisfied += bool(truth)
            if head == "forall" and not truth:
                return False
            if head == "exists" and truth:
                return True
            if head == "exists_unique" and satisfied > 1:
                return False
        if head == "forall":
            if admissible == 0:
                self.empty_restricted_quantifiers += 1
            return True
        return satisfied == 1 if head == "exists_unique" else False

    def report(self) -> dict[str, Any]:
        return {
            "model_sha256": self.model_sha256,
            "scope": "declared_finite_model",
            "domain_sizes": {name: len(values) for name, values in self.domains.items()},
            "table_rows": self.table_rows,
            "work_used": self.work,
        }


def validate_finite_model(model: Any, *, sorts: list[str], operators: dict[str, Any]) -> dict[str, Any]:
    return FiniteModel(model, sorts=sorts, operators=operators).report()


def evaluate_finite_sequent(
    model: Any,
    rec: dict[str, Any],
    *,
    assignment: Any = None,
    exhaustive: bool = False,
) -> dict[str, Any]:
    interpreter = FiniteModel(model, sorts=rec["sorts"], operators=rec["operators"])
    context = rec["ctx"]
    if not isinstance(context, dict) or any(sort not in interpreter.domains for sort in context.values()):
        _fm_fail("相继式语境类别非法")
    for variable in context:
        chk_id(variable, "相继式语境变元")
    for formula in [*rec["in_exps"], rec["out_exp"]]:
        if interpreter.infer(formula, context) != "Prop":
            _fm_fail("相继式前提与结论必须为命题")
    if exhaustive:
        count = math.prod(len(interpreter.domains[sort]) for sort in context.values())
        if count > MAX_EVALUATION_STEPS:
            _fm_fail("自由变元赋值空间超过工作量上限", "FINITE_MODEL_BUDGET_EXCEEDED")
        assignments = (
            dict(zip(context, values))
            for values in itertools.product(*(interpreter.domains[sort] for sort in context.values()))
        )
    else:
        if not isinstance(assignment, dict) or set(assignment) != set(context):
            _fm_fail("反模型赋值必须精确覆盖相继式自由变元", "INVALID_FINITE_ASSIGNMENT")
        for variable, sort in context.items():
            interpreter.require_member(assignment[variable], sort)
        assignments = iter([assignment])
    checked = 0
    satisfying = 0
    counterexample = None
    for values in assignments:
        interpreter.tick()
        checked += 1
        if not all(interpreter.evaluate(premise, values) for premise in rec["in_exps"]):
            continue
        satisfying += 1
        if not interpreter.evaluate(rec["out_exp"], values):
            counterexample = values
            break
    vacuous = satisfying == 0 or interpreter.empty_restricted_quantifiers > 0
    return {
        **interpreter.report(),
        "checked_assignments": checked,
        "satisfying_assignments": satisfying,
        "countermodel_found": counterexample is not None,
        "assignment": counterexample,
        "sequent_holds": counterexample is None,
        "vacuous": vacuous,
        "exhaustive": exhaustive,
        "positive_verified": exhaustive and counterexample is None and not vacuous,
    }


# ---------------------------------------------------------------------------
# Lean 4.36.0 全显式对象级证明类型绑定（与 KernelAudit.lean 无缝对接）
# ---------------------------------------------------------------------------

def checked_lean_name(value: Any) -> str:
    if not isinstance(value, str) or not _LEAN_NAME_RE.fullmatch(value):
        raise SequentError("INVALID_LEAN_BINDING", "Lean 定理须为普通标识符组成的完整限定名")
    return value


def _strip_lean_comments_and_strings(src: str) -> str:
    out: list[str] = []
    i, n = 0, len(src)
    depth = 0
    in_str = False
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if depth > 0:
            if ch == "/" and nxt == "-":
                depth += 1
                i += 2
            elif ch == "-" and nxt == "/":
                depth -= 1
                i += 2
            else:
                if ch == "\n":
                    out.append("\n")
                i += 1
            continue
        if in_str:
            if ch == "\\" and i + 1 < n:
                if nxt == "\n":
                    out.append("\n")
                i += 2
                continue
            if ch == '"':
                in_str = False
                out.append('"')
            elif ch == "\n":
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append('"')
            i += 1
        elif ch == "/" and nxt == "-":
            depth = 1
            i += 2
        elif ch == "-" and nxt == "-":
            while i < n and src[i] != "\n":
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


_FORBIDDEN_ADAPTER_KW_RE = re.compile(
    r"\b(?:sorry|admit|axiom|opaque|unsafe|implemented_by|extern|theorem|lemma|def|abbrev|structure|inductive|class|instance|import|namespace|section|end|set_option|open|variable|universe|macro|syntax|elab)\b"
)
_ADAPTER_PLACEHOLDER_RE = re.compile(r"\{(theorem|(?:sort|op|def|var):[A-Za-z_][A-Za-z0-9_]*)\}")


def _validate_and_render_lean_adapter(
    adapter: str,
    *,
    theorem: str,
    sort_names: dict[str, str],
    operator_names: dict[str, str],
    def_names: dict[str, str],
    variable_names: dict[str, str],
) -> str:
    """校验并展开对象级证明的受控 Lean 适配表达式模板（禁止注释、声明注入与未声明占位符）。"""
    if not isinstance(adapter, str) or not adapter.strip():
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 必须为非空字符串")
    if len(adapter) > 2048:
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 超过 2048 字符上限")
    if "--" in adapter or "/-" in adapter or "-/" in adapter or "\x00" in adapter:
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 禁止包含注释或空字节")
    if _FORBIDDEN_ADAPTER_KW_RE.search(_ADAPTER_PLACEHOLDER_RE.sub("__PH__", adapter)):
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 禁止包含声明关键字、sorry 或不安全原语")
    if re.search(r"(?:^|[\s(])(?:\{|⦃|\[[^,\]]*:)", adapter) and ":=" not in adapter:
        pass  # 结构体字面量 { f := v } 允许，最终仍由 KernelAudit.lean 拦截隐式参数

    def _sub(m: re.Match[str]) -> str:
        tok = m.group(1)
        if tok == "theorem":
            return f"_root_.{theorem}"
        kind, key = tok.split(":", 1)
        if kind == "sort":
            if key not in sort_names:
                raise SequentError("INVALID_LEAN_ADAPTER", f"lean_adapter 引用未知类别占位符: {tok}")
            return sort_names[key]
        if kind == "op":
            if key not in operator_names:
                raise SequentError("INVALID_LEAN_ADAPTER", f"lean_adapter 引用未知算子占位符: {tok}")
            return operator_names[key]
        if kind == "def":
            if key not in def_names:
                raise SequentError("INVALID_LEAN_ADAPTER", f"lean_adapter 引用未知保守函数定义占位符: {tok}")
            return def_names[key]
        if kind == "var":
            if key not in variable_names:
                raise SequentError("INVALID_LEAN_ADAPTER", f"lean_adapter 引用未知自由变元占位符: {tok}")
            return variable_names[key]
        raise SequentError("INVALID_LEAN_ADAPTER", f"lean_adapter 未知占位符: {tok}")

    rendered = _ADAPTER_PLACEHOLDER_RE.sub(_sub, adapter).strip()
    if f"_root_.{theorem}" not in rendered and theorem not in rendered:
        raise SequentError("INVALID_LEAN_ADAPTER", f"lean_adapter 必须实际引用目标定理 {theorem!r}")
    return rendered


def build_lean_witness(
    record: dict[str, Any],
    theorem: str,
    project_module: str,
    *,
    curried_inputs: bool = False,
    binder_order: list[str] | None = None,
    lean_adapter: str | None = None,
) -> dict[str, str]:
    """将已类型检查的相继式渲染为全显式圆括号绑定的闭合多态 Lean 4.36.0 类型及绑定验证片段（支持显式 binder_order 与受控 lean_adapter）。"""
    theorem = checked_lean_name(theorem)
    project_module = chk_id(project_module, "项目 Lean 模块")
    raw_sorts, operators, context = record.get("sorts"), record.get("operators"), record.get("ctx")
    if not isinstance(raw_sorts, list) or not isinstance(operators, dict) or not isinstance(context, dict):
        raise SequentError("INVALID_LEAN_BINDING", "缺少已经类型检查的类别、算子或语境信息")
    sorts = {chk_id(name, "类别") for name in raw_sorts}
    if len(sorts) != len(raw_sorts):
        raise SequentError("INVALID_LEAN_BINDING", "类别签名重复")
    for variable, sort in context.items():
        chk_id(variable, "语境变元")
        if sort not in sorts:
            raise SequentError("INVALID_LEAN_BINDING", "语境包含未声明类别")
    inputs = record.get("in_exps")
    if not isinstance(inputs, list):
        raise SequentError("INVALID_LEAN_BINDING", "缺少已经检查的相继式输入")

    expanded_inputs: list[Any] = []
    available: set[tuple[Any, ...]] = set()
    for expression in inputs:
        expanded, sort = expand_and_check(expression, context, sorts, operators, {}, {}, available, set(), [0])
        if sort != "Prop":
            raise SequentError("INVALID_LEAN_BINDING", "相继式输入必须为命题")
        expanded_inputs.append(expanded)
        available |= collect_conj_dbs(to_debruijn(expanded, context))
    output, sort = expand_and_check(record.get("out_exp"), context, sorts, operators, {}, {}, available, set(), [0])
    if sort != "Prop":
        raise SequentError("INVALID_LEAN_BINDING", "相继式输出必须为命题")
    if curried_inputs:
        formula: Any = output
        for inp in reversed(expanded_inputs):
            formula = ["imp", inp, formula]
    else:
        formula = seq_formula(expanded_inputs, output)

    used_operators: set[str] = set()
    used_sorts: set[str] = set()
    quantifiers: set[str] = set()

    def collect(expression: Any) -> None:
        head = expression[0]
        if head == "var":
            return
        if head == "app":
            used_operators.add(expression[1])
            children = expression[2]
        elif head in {"forall", "exists", "exists_unique"}:
            quantifiers.add(head)
            used_sorts.add(expression[2])
            children = [expression[3], expression[4]]
        else:
            children = expression[1:]
        for child in children:
            if child is not None:
                collect(child)

    collect(formula)
    free_variables = sorted(set(context.keys()) | vars_in(formula))
    used_sorts.update(context[name] for name in free_variables)

    def_axioms: dict[str, Any] = {}
    unclosed_defs = set(record.get("unclosed_def_funcs") or ())
    processed_ops: set[str] = set()
    spec_counter = [0]
    while True:
        pending_ops = sorted(used_operators - processed_ops)
        if not pending_ops:
            break
        for name in pending_ops:
            processed_ops.add(name)
            signature = operators[name]
            if signature.get("expanded_domain_conditions"):
                raise SequentError("UNSUPPORTED_LEAN_BINDING", "偏算子的 Lean 证明绑定需要显式依赖类型，当前禁止按全函数绑定")
            if name in unclosed_defs:
                raise SequentError("UNSUPPORTED_LEAN_BINDING", "依赖未闭合开放前提的保守函数禁止按全域规格绑定至 Lean 证明")
            used_sorts.update(signature["arg_sorts"])
            if signature["ret_sort"] != "Prop":
                used_sorts.add(signature["ret_sort"])
            if signature.get("expanded_spec") is not None:
                param_vars = [chk_id(pv, "定义形参") for pv in signature["param_vars"]]
                result_var = chk_id(signature.get("result_var"), "定义结果变元")
                fn_call = ["app", name, [["var", pv] for pv in param_vars]]
                axiom_expr = subst_expr(signature["expanded_spec"], {result_var: fn_call}, spec_counter)
                for pv, ps in reversed(list(zip(param_vars, signature["arg_sorts"]))):
                    axiom_expr = ["forall", pv, ps, None, axiom_expr]
                def_axioms[name] = axiom_expr
                collect(axiom_expr)
    if not (used_sorts <= sorts):
        raise SequentError("INVALID_LEAN_BINDING", "算子签名引用未声明类别")

    sort_list = sorted(used_sorts)
    sort_names = {name: f"sort_{index}" for index, name in enumerate(sort_list)}
    operator_names = {name: f"op_{index}" for index, name in enumerate(sorted(used_operators))}
    def_names = {name: f"def_{index}" for index, name in enumerate(sorted(def_axioms))}
    variable_names = {name: f"var_{index}" for index, name in enumerate(free_variables)}
    bound_counter = [0]

    def fresh_bound() -> str:
        name = f"bound_{bound_counter[0]}"
        bound_counter[0] += 1
        return name

    def render(expression: Any, bindings: dict[str, str]) -> str:
        head = expression[0]
        if head == "var":
            return bindings[expression[1]]
        if head == "app":
            args = [render(arg, bindings) for arg in expression[2]]
            return "(" + " ".join([operator_names[expression[1]], *args]) + ")" if args else operator_names[expression[1]]
        if head == "eq":
            return f"(_root_.Eq {render(expression[1], bindings)} {render(expression[2], bindings)})"
        if head == "not":
            return f"(_root_.Not {render(expression[1], bindings)})"
        if head in {"and", "or"}:
            connective = "_root_.And" if head == "and" else "_root_.Or"
            flat_items: list[Any] = []
            stack = list(reversed(expression[1:]))
            while stack:
                cur = stack.pop()
                if isinstance(cur, list) and len(cur) >= 3 and cur[0] == head:
                    stack.extend(reversed(cur[1:]))
                else:
                    flat_items.append(cur)
            values = [render(item, bindings) for item in flat_items]
            result = values[-1]
            for value in reversed(values[:-1]):
                result = f"({connective} {value} {result})"
            return result
        if head in {"imp", "iff"}:
            left, right = render(expression[1], bindings), render(expression[2], bindings)
            return f"({left} → {right})" if head == "imp" else f"(_root_.Iff {left} {right})"
        if head not in {"forall", "exists", "exists_unique"}:
            raise SequentError("UNSUPPORTED_LEAN_BINDING", f"不支持的 Lean 绑定语法: {head}")
        variable, sort, dom_cond, body = expression[1:]
        bound = fresh_bound()
        local = {**bindings, variable: bound}
        predicate = render(body, local)
        if dom_cond is not None:
            dom_text = render(dom_cond, local)
            predicate = f"({dom_text} → {predicate})" if head == "forall" else f"(_root_.And {dom_text} {predicate})"
        domain = sort_names[sort]
        if head == "forall":
            return f"(∀ ({bound} : {domain}), {predicate})"
        if head == "exists":
            return f"(_root_.Exists (fun ({bound} : {domain}) => {predicate}))"
        return f"(binding_exists_unique {domain} (fun ({bound} : {domain}) => {predicate}))"

    univ_names = [f"sb_u_{index}" for index in range(len(sort_list))]
    binder_map: dict[str, str] = {}
    default_order: list[str] = []
    for index, name in enumerate(sort_list):
        key = f"sort:{name}"
        binder_map[key] = f"({sort_names[name]} : Type {univ_names[index]})"
        default_order.append(key)
    for name, lean_name in operator_names.items():
        signature = operators[name]
        argument_types = [sort_names[value] for value in signature["arg_sorts"]]
        result_type = "Prop" if signature["ret_sort"] == "Prop" else sort_names[signature["ret_sort"]]
        key = f"op:{name}"
        binder_map[key] = f"({lean_name} : {' → '.join([*argument_types, result_type])})"
        default_order.append(key)
    for name in sorted(def_axioms):
        key = f"def:{name}"
        binder_map[key] = f"({def_names[name]} : {render(def_axioms[name], {})})"
        default_order.append(key)
    for name in free_variables:
        key = f"var:{name}"
        binder_map[key] = f"({variable_names[name]} : {sort_names[context[name]]})"
        default_order.append(key)

    if binder_order is not None:
        if not isinstance(binder_order, list) or not all(isinstance(k, str) for k in binder_order):
            raise SequentError("INVALID_LEAN_BINDING", "binder_order 必须为字符串数组")
        if len(binder_order) != len(default_order) or set(binder_order) != set(default_order):
            raise SequentError(
                "INVALID_LEAN_BINDING",
                f"binder_order 必须为全部绑定键的排列: expected={default_order}, actual={binder_order}",
            )
        ordered_keys = list(binder_order)
    else:
        ordered_keys = default_order
    binders = [binder_map[k] for k in ordered_keys]

    body_type = render(formula, variable_names)
    expected_type = ("∀ " + " ".join(binders) + ", " + body_type) if binders else body_type
    adapter_expr: str | None = None
    if lean_adapter is not None:
        adapter_expr = _validate_and_render_lean_adapter(
            lean_adapter,
            theorem=theorem,
            sort_names=sort_names,
            operator_names=operator_names,
            def_names=def_names,
            variable_names=variable_names,
        )

    hash_src = expected_type if adapter_expr is None else f"{expected_type}\n--adapter--\n{adapter_expr}"
    digest = hashlib.sha256(hash_src.encode("utf-8")).hexdigest()
    ns_name = f"SequentBoundCheck_{digest[:12]}"
    bound_mod_name = f"SequentBound_{digest[:12]}"
    univ_suffix = ".{" + ", ".join(univ_names) + "}" if univ_names else ""
    unique_def = ""
    if "exists_unique" in quantifiers:
        unique_def = (
            "def binding_exists_unique.{sb_uniq_u} (domain : Type sb_uniq_u) (predicate : domain → Prop) : Prop :=\n"
            "  _root_.Exists (fun (value : domain) => _root_.And (predicate value) "
            "(∀ (other : domain), predicate other → (_root_.Eq other value)))\n"
        )
    if adapter_expr is not None:
        binder_clause = (" " + " ".join(binders)) if binders else ""
        thm_decl = f"theorem bound_sequent{univ_suffix}{binder_clause} : {body_type} :=\n  {adapter_expr}\n"
    else:
        thm_decl = f"theorem bound_sequent{univ_suffix} : {expected_type} := _root_.{theorem}\n"
    snippet = (
        f"\nnamespace {ns_name}\n"
        f"{unique_def}"
        f"{thm_decl}"
        f"end {ns_name}\n"
    )
    return {
        "module": bound_mod_name,
        "namespace": ns_name,
        "theorem": theorem,
        "expected_type": expected_type,
        "expected_type_sha256": digest,
        "witness_theorem": f"{ns_name}.bound_sequent",
        "snippet": snippet,
    }


def _check_project_lean_source(path: Path) -> bool:
    if not core.is_safe_local_path(path) or not path.is_file() or path.suffix != ".lean":
        return False
    if path.stem in BUILTIN_LEAN_MODULES:
        return False
    try:
        raw_text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return False
    if raw_text.startswith("\ufeff"):
        return False
    cleaned = _strip_lean_comments_and_strings(raw_text)
    if not re.search(r"(?m)^\s*set_option\s+autoImplicit\s+false\s*$", cleaned):
        return False
    if re.search(r"\b(?:namespace\s+CaeAxioms|SequentBoundCheck_|ObjectSequentBinding_)", cleaned):
        return False
    return True


def _audit_project_lean_proof(
    lean_file: Path,
    *,
    record: dict[str, Any],
    theorem: str,
    run_lean: bool,
    lean_runner: Callable[..., dict[str, Any]] | None,
    binder_order: list[str] | None = None,
    lean_adapter: str | None = None,
) -> dict[str, Any]:
    binding = build_lean_witness(
        record,
        theorem,
        lean_file.stem,
        binder_order=binder_order,
        lean_adapter=lean_adapter,
    )
    if not _check_project_lean_source(lean_file):
        return {"ok": False, "compiled_lean_binding": False}
    if not run_lean or lean_runner is None:
        return {
            "ok": True,
            "compiled_lean_binding": False,
            "lean_binding": {k: v for k, v in binding.items() if k != "snippet"},
        }
    orig_text = lean_file.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="cae-sequent-lean-") as td:
        bound_file = Path(td) / f"{binding['module']}.lean"
        bound_file.write_text(orig_text.rstrip() + "\n" + binding["snippet"], encoding="utf-8", newline="\n")
        audit = lean_runner(
            run_lean=True,
            extra_targets=[(lean_file.stem, lean_file), (binding["module"], bound_file)],
        )
        kr = audit.get("kernel_report") if isinstance(audit, dict) else None
        mod_map: dict[str, dict[str, Any]] = {}
        if isinstance(kr, dict) and isinstance(kr.get("modules"), list):
            for entry in kr["modules"]:
                if isinstance(entry, dict) and isinstance(entry.get("module"), str):
                    mod_map[entry["module"]] = entry
        proj_mod = mod_map.get(lean_file.stem) or {}
        bound_mod = mod_map.get(binding["module"]) or {}
        proj_thms = set(proj_mod.get("theorem_names") or ())
        bound_thms = set(bound_mod.get("theorem_names") or ())
        compiled_ok = bool(
            audit.get("ok") is True
            and audit.get("lean_executed") is True
            and proj_mod.get("ok") is True
            and bound_mod.get("ok") is True
            and theorem in proj_thms
            and binding["witness_theorem"] in bound_thms
        )
        used_cae_consts: set[str] = set()
        for mod_entry in (proj_mod, bound_mod):
            du = mod_entry.get("decl_used_constants")
            if isinstance(du, dict):
                for clist in du.values():
                    if isinstance(clist, list):
                        for cname in clist:
                            if isinstance(cname, str) and cname.startswith("CaeAxioms."):
                                used_cae_consts.add(cname)
        return {
            "ok": bool(audit.get("ok")),
            "compiled_lean_binding": compiled_ok,
            "lean_binding": {k: v for k, v in binding.items() if k != "snippet"},
            "audit_error": audit.get("error", ""),
            "used_cae_constants": sorted(used_cae_consts),
        }


def _audit_builtin_lean_proof(
    *,
    record: dict[str, Any],
    theorem: str,
    run_lean: bool,
    lean_runner: Callable[..., dict[str, Any]] | None,
    binder_order: list[str] | None = None,
    lean_adapter: str | None = None,
) -> dict[str, Any]:
    """对内置 Lean 4.36.0 公开定理执行精确类型绑定并在启用 --run-lean 时做内核重放。"""
    binding = build_lean_witness(
        record,
        theorem,
        "BuiltinBind",
        curried_inputs=True,
        binder_order=binder_order,
        lean_adapter=lean_adapter,
    )
    bound_mod_name = f"SequentBuiltinBind_{binding['expected_type_sha256'][:12]}"
    binding_meta = {k: v for k, v in binding.items() if k != "snippet"}
    binding_meta["module"] = bound_mod_name
    if not run_lean or lean_runner is None:
        return {
            "ok": True,
            "compiled_lean_binding": False,
            "lean_binding": binding_meta,
            "audit_error": "",
            "used_cae_constants": [],
        }
    header = (
        "import CoreSignatures\n"
        "import GeneratedLexicon\n"
        "import CaseWitnesses\n\n"
        "set_option autoImplicit false\n"
    )
    with tempfile.TemporaryDirectory(prefix="cae-sequent-builtin-") as td:
        bound_file = Path(td) / f"{bound_mod_name}.lean"
        bound_file.write_text(header + binding["snippet"], encoding="utf-8", newline="\n")
        audit = lean_runner(
            run_lean=True,
            extra_targets=[(bound_mod_name, bound_file)],
        )
        kr = audit.get("kernel_report") if isinstance(audit, dict) else None
        mod_map: dict[str, dict[str, Any]] = {}
        if isinstance(kr, dict) and isinstance(kr.get("modules"), list):
            for entry in kr["modules"]:
                if isinstance(entry, dict) and isinstance(entry.get("module"), str):
                    mod_map[entry["module"]] = entry
        bound_mod = mod_map.get(bound_mod_name) or {}
        bound_thms = set(bound_mod.get("theorem_names") or ())
        compiled_ok = bool(
            audit.get("ok") is True
            and audit.get("lean_executed") is True
            and bound_mod.get("ok") is True
            and binding["witness_theorem"] in bound_thms
        )
        used_cae_consts: set[str] = set()
        du = bound_mod.get("decl_used_constants")
        if isinstance(du, dict):
            for clist in du.values():
                if isinstance(clist, list):
                    for cname in clist:
                        if isinstance(cname, str) and cname.startswith("CaeAxioms."):
                            used_cae_consts.add(cname)
        return {
            "ok": bool(audit.get("ok")),
            "compiled_lean_binding": compiled_ok,
            "lean_binding": binding_meta,
            "audit_error": audit.get("error", ""),
            "used_cae_constants": sorted(used_cae_consts),
        }


def _resolve_axiom_dirs(
    lean_dir: Path | None,
    lexicon_dir: Path | None,
) -> tuple[Path | None, Path | None]:
    """补齐缺省的 lean_dir 与 lexicon_dir（优先互推，其次已分发技能目录或仓库模板目录）。"""
    here = Path(__file__).resolve()
    eff_lex = lexicon_dir
    if eff_lex is None and lean_dir is not None:
        cand = lean_dir.resolve().parent / "lexicon"
        if (cand / "concepts.jsonl").is_file():
            eff_lex = cand
    if eff_lex is None:
        for cand in (
            here.parent.parent / "lexicon",
            here.parent.parent.parent / "template" / "skills" / "cae-axioms" / "lexicon",
        ):
            if (cand / "concepts.jsonl").is_file():
                eff_lex = cand
                break

    eff_lean = lean_dir
    if eff_lean is None and eff_lex is not None:
        cand = eff_lex.resolve().parent / "lean"
        if (cand / "CoreSignatures.lean").is_file():
            eff_lean = cand
    if eff_lean is None:
        for cand in (
            here.parent.parent / "lean",
            here.parent.parent.parent / "template" / "skills" / "cae-axioms" / "lean",
        ):
            if (cand / "CoreSignatures.lean").is_file():
                eff_lean = cand
                break
    return eff_lean, eff_lex


def _load_axiom_catalog(
    lean_dir: Path | None,
    lexicon_dir: Path | None,
) -> dict[str, Any]:
    """加载受控词条索引、单向传递假设锥、互斥爆炸规则与内置 Lean 4.36.0 公开定理及声明的扇区映射。"""
    by_cid: dict[str, dict[str, Any]] = {}
    closure: dict[str, dict[str, Any]] = {}
    mutex_hypotheses: list[dict[str, Any]] = []
    if lexicon_dir is not None and (lexicon_dir / "concepts.jsonl").is_file():
        vlex = lexicon_engine.verify_lexicon(lexicon_dir)
        by_cid = dict(vlex.get("by_cid") or {})
        closure = dict(vlex.get("closure") or {})
        mutex_hypotheses = list(vlex.get("mutex_hypotheses") or [])

    theorem_facets: dict[str, str] = {}
    decl_facets: dict[str, str] = dict(lexicon_engine.CORE_DECL_FACETS)
    decl_hyp_cones: dict[str, set[str]] = {}

    gen_re = re.compile(r"^(?:Concept|Pred|Hyp|thm|hyp)_(h_[0-9a-f]{12})(?:_nonempty)?$")
    for cid, node in by_cid.items():
        cat = str(node.get("cat") or "").strip()
        facets = list(node.get("facets") or [])
        primary_facet = facets[0] if facets else ""
        if primary_facet not in lexicon_engine.VALID_ACTIVE_FACETS:
            continue
        n_hyps = set(closure.get(cid, {}).get("inherited_hypotheses", ()))
        if cat == "H":
            n_hyps.add(cid)

        if cat == "T":
            qname = f"CaeAxioms.Generated.thm_{cid}"
            theorem_facets[qname] = primary_facet
            decl_facets[qname] = primary_facet
            decl_hyp_cones[qname] = set(n_hyps)
        elif cat == "H":
            qhyp = f"CaeAxioms.Generated.Hyp_{cid}"
            qne = f"CaeAxioms.Generated.hyp_{cid}_nonempty"
            decl_facets[qhyp] = primary_facet
            theorem_facets[qne] = primary_facet
            decl_facets[qne] = primary_facet
            decl_hyp_cones[qhyp] = set(n_hyps)
            decl_hyp_cones[qne] = set(n_hyps)
        elif cat in ("P", "D"):
            for qd in (f"CaeAxioms.Generated.Concept_{cid}", f"CaeAxioms.Generated.Pred_{cid}"):
                decl_facets[qd] = primary_facet
                decl_hyp_cones[qd] = set(n_hyps)

        # 单源回溯 CoreSignatures 中的 H 结构体与 T 定理主调用符号的假设锥
        lsig = node.get("lean_sig") if isinstance(node.get("lean_sig"), dict) else {}
        if cat == "H":
            for fld in lsig.get("fields") or ():
                ftype = str(fld.get("type") or "")
                for sym in _CAE_SYMBOL_RE.findall(ftype):
                    if sym.startswith("CaeAxioms.Core."):
                        decl_hyp_cones.setdefault(sym, set()).update(n_hyps)
        elif cat == "T" and n_hyps:
            body_head = str(lsig.get("body") or "").strip().split(" ", 1)[0]
            if body_head.startswith("CaeAxioms.Core."):
                decl_hyp_cones.setdefault(body_head, set()).update(n_hyps)

    if lean_dir is not None and lean_dir.is_dir():
        extracted_thms = lexicon_engine.extract_lean_public_theorems(lean_dir)
        for thm in extracted_thms:
            resolved = lexicon_engine._resolve_theorem_facet(thm, by_cid)
            if resolved in lexicon_engine.VALID_ACTIVE_FACETS:
                theorem_facets[thm] = resolved
                decl_facets.setdefault(thm, resolved)
        extracted_decls = lexicon_engine.extract_lean_public_decls(lean_dir)
        for dname in extracted_decls:
            resolved = lexicon_engine._resolve_theorem_facet(dname, by_cid)
            if resolved in lexicon_engine.VALID_ACTIVE_FACETS:
                decl_facets.setdefault(dname, resolved)

    return {
        "by_cid": by_cid,
        "closure": closure,
        "mutex_hypotheses": mutex_hypotheses,
        "theorem_facets": theorem_facets,
        "decl_facets": decl_facets,
        "decl_hyp_cones": decl_hyp_cones,
    }


def _resolve_cae_symbol_meta(symbol: str, catalog: dict[str, Any]) -> tuple[str | None, set[str]]:
    """将 CaeAxioms.* 常量名（含结构体字段投影或构造函数）映射至其归属扇区与关联假设锥。"""
    decl_facets: dict[str, str] = catalog.get("decl_facets") or {}
    decl_hyps: dict[str, set[str]] = catalog.get("decl_hyp_cones") or {}
    if symbol in decl_facets or symbol in decl_hyps:
        return decl_facets.get(symbol), set(decl_hyps.get(symbol, ()))
    parts = symbol.split(".")
    while len(parts) > 3:
        parts = parts[:-1]
        parent = ".".join(parts)
        if parent in decl_facets or parent in decl_hyps:
            return decl_facets.get(parent), set(decl_hyps.get(parent, ()))
    return None, set()


def _enforce_policy_on_symbol(
    sym: str,
    facet: str | None,
    hyps: set[str],
    label: str,
    *,
    logic_root_only: bool,
    pure_math_only: bool,
    allowed_hypotheses: set[str] | None,
    referenced_facets: set[str],
    referenced_hyps: set[str],
) -> None:
    if facet is not None:
        referenced_facets.add(facet)
        if logic_root_only and facet != lexicon_engine.LOGIC_ROOT_FACET:
            raise SequentError(
                "LOGIC_ROOT_CARRIER_LEAK",
                f"{label} 声明了 logic_root_only，禁止引用非纯逻辑根扇区 ({facet}) 的内置符号 {sym!r}",
            )
    if hyps:
        referenced_hyps.update(hyps)
        if pure_math_only:
            raise SequentError(
                "PURE_MATH_HYPOTHESIS_LEAK",
                f"{label} 声明了 pure_math_only，禁止引入经验/建模假设锥 {sorted(hyps)}（来自 {sym!r}）",
            )
        if allowed_hypotheses is not None:
            undeclared = sorted(hyps - allowed_hypotheses)
            if undeclared:
                raise SequentError(
                    "UNDECLARED_HYPOTHESIS_CONE",
                    f"{label} 的内置符号 {sym!r} 引入未在 allowed_hypotheses 中声明的假设 {undeclared}",
                )


def _validate_concept_cids(
    raw_cids: Any,
    label: str,
    catalog: dict[str, Any],
    *,
    logic_root_only: bool,
    pure_math_only: bool,
    allowed_hypotheses: set[str] | None,
    referenced_facets: set[str],
    referenced_hyps: set[str],
) -> list[str]:
    """校验 IR 顶层或步骤级 concept_cids：存在性、纯逻辑根/纯数学与假设锥约束。"""
    if not isinstance(raw_cids, list) or not all(isinstance(x, str) and x.strip() for x in raw_cids):
        raise SequentError("INVALID_SCHEMA", f"{label} concept_cids 必须为非空字符串数组")
    by_cid: dict[str, dict[str, Any]] = catalog.get("by_cid") or {}
    closure: dict[str, dict[str, Any]] = catalog.get("closure") or {}
    validated: list[str] = []
    for raw_cid in raw_cids:
        cid = raw_cid.strip()
        node = by_cid.get(cid)
        if node is None:
            raise SequentError("UNKNOWN_CONCEPT_CID", f"{label} 引用未知受控词条 CID: {cid!r}")
        cat = str(node.get("cat") or "").strip()
        facets = list(node.get("facets") or [])
        if logic_root_only and facets != [lexicon_engine.LOGIC_ROOT_FACET]:
            raise SequentError(
                "LOGIC_ROOT_CARRIER_LEAK",
                f"{label} 声明了 logic_root_only，禁止引用非纯逻辑根词条 {cid!r}（{node.get('name_zh', '')}，facets={facets}）",
            )
        referenced_facets.update(facets)
        n_hyps = set(closure.get(cid, {}).get("inherited_hypotheses", ()))
        if cat == "H":
            n_hyps.add(cid)
        if n_hyps:
            referenced_hyps.update(n_hyps)
            if pure_math_only:
                raise SequentError(
                    "PURE_MATH_HYPOTHESIS_LEAK",
                    f"{label} 声明了 pure_math_only，禁止引用带建模假设锥 {sorted(n_hyps)} 的词条 {cid!r}（{node.get('name_zh', '')}）",
                )
            if allowed_hypotheses is not None:
                undeclared = sorted(n_hyps - allowed_hypotheses)
                if undeclared:
                    raise SequentError(
                        "UNDECLARED_HYPOTHESIS_CONE",
                        f"{label} 引用词条 {cid!r}（{node.get('name_zh', '')}）携带未在 allowed_hypotheses 中声明的假设 {undeclared}",
                    )
        validated.append(cid)
    return validated


def _check_chain_explosion(referenced_hyps: set[str], catalog: dict[str, Any] | None) -> None:
    """检查当前推导链联合假设锥是否命中互斥前提对；命中则按爆炸原理立即阻断。"""
    if not referenced_hyps or not catalog:
        return
    conflicts = lexicon_engine.find_mutex_conflicts(
        referenced_hyps,
        {"mutex_hypotheses": catalog.get("mutex_hypotheses") or []},
    )
    if conflicts:
        by_cid = catalog.get("by_cid") or {}
        c0 = conflicts[0]
        na = str((by_cid.get(c0["cid_a"]) or {}).get("name_zh") or c0["cid_a"])
        nb = str((by_cid.get(c0["cid_b"]) or {}).get("name_zh") or c0["cid_b"])
        raise SequentError(
            "CHAIN_HYPOTHESIS_CONTRADICTION",
            f"推导链联合假设锥同时包含互斥前提 {na} ({c0['cid_a']}) 与 {nb} ({c0['cid_b']})，触发爆炸原理: {c0.get('reason_zh', '')}",
        )


def _verify_object_proof_step(
    sid: str,
    st: dict[str, Any],
    rec: dict[str, Any],
    proj: Path,
    builtin_hashes: set[str],
    *,
    run_lean: bool,
    lean_runner: Callable[..., dict[str, Any]] | None,
    catalog: dict[str, Any] | None = None,
    logic_root_only: bool = False,
    pure_math_only: bool = False,
    allowed_hypotheses: set[str] | None = None,
    referenced_facets: set[str] | None = None,
    referenced_hyps: set[str] | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    """校验 object_proof 节点；返回 (可选未衔接断口, 是否完成 Lean 4.36.0 内核编译绑定)。"""
    op_spec = st.get("proof") if isinstance(st.get("proof"), dict) else {}
    raw_mod = op_spec.get("lean_module")
    if raw_mod is not None and not isinstance(raw_mod, str):
        raise SequentError("INVALID_LEAN_BINDING", f"步骤 {sid!r} lean_module 必须为字符串")
    mod_name = raw_mod or ""
    kind = op_spec.get("kind")
    if not isinstance(kind, str):
        raise SequentError("UNKNOWN_PROOF_KIND", f"步骤 {sid!r} 缺少合法字符串类型的 object_proof kind")
    st_ctx_raw = st.get("context", [])
    eff_catalog = catalog or {
        "by_cid": {},
        "closure": {},
        "mutex_hypotheses": [],
        "theorem_facets": {},
        "decl_facets": dict(lexicon_engine.CORE_DECL_FACETS),
        "decl_hyp_cones": {},
    }
    ref_facets = referenced_facets if referenced_facets is not None else set()
    ref_hyps = referenced_hyps if referenced_hyps is not None else set()

    if mod_name in BUILTIN_LEAN_MODULES:
        raise SequentError(
            "BUILTIN_MODULE_SUBSTITUTION_BLOCKED",
            f"禁止以内置签名模块 {mod_name!r} 替代独立对象级证明",
        )
    if kind == "builtin_lean_theorem":
        if set(op_spec) - {"kind", "theorem", "binder_order", "lean_adapter"} or "theorem" not in op_spec:
            raise SequentError("INVALID_LEAN_BINDING", "builtin_lean_theorem 仅允许声明 kind、theorem 与可选 binder_order/lean_adapter 字段")
        thm = checked_lean_name(op_spec.get("theorem"))
        thm_facet = (eff_catalog.get("theorem_facets") or {}).get(thm)
        if not thm_facet:
            raise SequentError("UNKNOWN_BUILTIN_THEOREM", f"内置 Lean 4.36.0 公开定理目录中不存在: {thm!r}")
        _, thm_hyps = _resolve_cae_symbol_meta(thm, eff_catalog)
        _enforce_policy_on_symbol(
            thm, thm_facet, thm_hyps, f"步骤 {sid!r} 内置定理",
            logic_root_only=logic_root_only,
            pure_math_only=pure_math_only,
            allowed_hypotheses=allowed_hypotheses,
            referenced_facets=ref_facets,
            referenced_hyps=ref_hyps,
        )
        raw_adapter = op_spec.get("lean_adapter")
        if raw_adapter is not None:
            if not isinstance(raw_adapter, str):
                raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 必须为字符串")
            for sym in _CAE_SYMBOL_RE.findall(raw_adapter):
                sym_fac, sym_hyps = _resolve_cae_symbol_meta(sym, eff_catalog)
                _enforce_policy_on_symbol(
                    sym, sym_fac, sym_hyps, f"步骤 {sid!r} lean_adapter",
                    logic_root_only=logic_root_only,
                    pure_math_only=pure_math_only,
                    allowed_hypotheses=allowed_hypotheses,
                    referenced_facets=ref_facets,
                    referenced_hyps=ref_hyps,
                )
        laud = _audit_builtin_lean_proof(
            record=rec,
            theorem=thm,
            run_lean=run_lean,
            lean_runner=lean_runner,
            binder_order=op_spec.get("binder_order"),
            lean_adapter=raw_adapter,
        )
        for used_c in laud.get("used_cae_constants") or ():
            sym_fac, sym_hyps = _resolve_cae_symbol_meta(used_c, eff_catalog)
            _enforce_policy_on_symbol(
                used_c, sym_fac, sym_hyps, f"步骤 {sid!r} 内核重放依赖",
                logic_root_only=logic_root_only,
                pure_math_only=pure_math_only,
                allowed_hypotheses=allowed_hypotheses,
                referenced_facets=ref_facets,
                referenced_hyps=ref_hyps,
            )
        rec["static_lean_ok"] = bool(laud.get("ok"))
        if not laud.get("compiled_lean_binding"):
            return (
                {
                    "gap_id": f"gap:{sid}:lean_proof",
                    "step_id": sid,
                    "kind": "UNVERIFIED_OBJECT_PROOF",
                    "reason": "所指内置定理尚未通过受审相继式精确类型绑定与 Lean 4.36.0 内核重放审计",
                    "context": st_ctx_raw,
                    "formula": seq_formula(rec["in_exps"], rec["out_exp"]),
                },
                False,
            )
        rec["lean_binding"] = {**laud["lean_binding"], "builtin_theorem_facet": thm_facet}
        rec["_lean_proof_info"] = {
            "kind": "builtin_lean_theorem",
            "theorem": thm,
            "curried_inputs": True,
            "binder_order": op_spec.get("binder_order"),
            "lean_adapter": raw_adapter,
        }
        return None, True

    if kind == "lean_file":
        if set(op_spec) - {"kind", "file", "theorem", "lean_module", "binder_order", "lean_adapter"}:
            raise SequentError("INVALID_LEAN_BINDING", "Lean 证明仅允许文件、定理名、模块标识与可选 binder_order/lean_adapter，禁止自行重定义受审类型")
        rel_f = str(op_spec.get("file") or "")
        thm = checked_lean_name(op_spec.get("theorem"))
        if not rel_f or ".." in Path(rel_f).parts or Path(rel_f).is_absolute():
            raise SequentError("INVALID_PROOF_FILE", f"非法证明文件路径: {rel_f!r}")
        proj_res = _require_safe_path(proj, "项目根目录").resolve()
        lf = _require_safe_path(proj_res / rel_f, "项目 Lean 证明").resolve()
        if not lf.is_relative_to(proj_res) or not lf.is_file() or lf.suffix != ".lean":
            raise SequentError("INVALID_PROOF_FILE", f"缺失、非 .lean 或越界证明文件: {rel_f!r}")
        if mod_name and mod_name != lf.stem:
            raise SequentError("INVALID_LEAN_BINDING", "证明模块标识与文件名不一致")
        raw_b = lf.read_bytes()
        try:
            cleaned_l = _strip_lean_comments_and_strings(raw_b.decode("utf-8"))
        except UnicodeDecodeError as uexc:
            raise SequentError("INVALID_UTF8", f"证明文件 {rel_f!r} 非有效 UTF-8: {uexc}") from uexc
        file_sha = hashlib.sha256(raw_b).hexdigest()
        if (
            lf.stem in BUILTIN_LEAN_MODULES
            or file_sha in builtin_hashes
            or re.search(r"\b(?:namespace\s+CaeAxioms|SequentBoundCheck_|ObjectSequentBinding_)", cleaned_l)
        ):
            raise SequentError(
                "BUILTIN_MODULE_SUBSTITUTION_BLOCKED",
                f"检测到复用内置命名空间或复制内置模块替代对象级证明: {rel_f!r}",
            )
        raw_adapter = op_spec.get("lean_adapter")
        if raw_adapter is not None and not isinstance(raw_adapter, str):
            raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 必须为字符串")
        for sym in _CAE_SYMBOL_RE.findall(cleaned_l + "\n" + (raw_adapter or "")):
            sym_fac, sym_hyps = _resolve_cae_symbol_meta(sym, eff_catalog)
            _enforce_policy_on_symbol(
                sym, sym_fac, sym_hyps, f"证明文件 {rel_f!r}",
                logic_root_only=logic_root_only,
                pure_math_only=pure_math_only,
                allowed_hypotheses=allowed_hypotheses,
                referenced_facets=ref_facets,
                referenced_hyps=ref_hyps,
            )
        laud = _audit_project_lean_proof(
            lf,
            record=rec,
            theorem=thm,
            run_lean=run_lean,
            lean_runner=lean_runner,
            binder_order=op_spec.get("binder_order"),
            lean_adapter=raw_adapter,
        )
        for used_c in laud.get("used_cae_constants") or ():
            sym_fac, sym_hyps = _resolve_cae_symbol_meta(used_c, eff_catalog)
            _enforce_policy_on_symbol(
                used_c, sym_fac, sym_hyps, f"对象证明 {thm!r} 内核重放依赖",
                logic_root_only=logic_root_only,
                pure_math_only=pure_math_only,
                allowed_hypotheses=allowed_hypotheses,
                referenced_facets=ref_facets,
                referenced_hyps=ref_hyps,
            )
        rec["static_lean_ok"] = bool(laud.get("ok"))
        if not laud.get("compiled_lean_binding"):
            return (
                {
                    "gap_id": f"gap:{sid}:lean_proof",
                    "step_id": sid,
                    "kind": "UNVERIFIED_OBJECT_PROOF",
                    "reason": "所指定理尚未通过受审相继式精确类型绑定与 Lean 4.36.0 内核重放审计",
                    "context": st_ctx_raw,
                    "formula": seq_formula(rec["in_exps"], rec["out_exp"]),
                },
                False,
            )
        rec["lean_binding"] = laud["lean_binding"]
        rec["_lean_proof_info"] = {
            "kind": "lean_file",
            "file": lf,
            "theorem": thm,
            "curried_inputs": False,
            "binder_order": op_spec.get("binder_order"),
            "lean_adapter": raw_adapter,
        }
        return None, True

    if kind == "finite_exhaustive_probe":
        return (
            {
                "gap_id": f"gap:{sid}:script",
                "step_id": sid,
                "kind": "UNTRUSTED_SCRIPT_PROOF",
                "reason": "外部脚本探针请求不执行且不提供证明效力，须改用顶层声明式有限模型",
                "context": st_ctx_raw,
                "formula": seq_formula(rec["in_exps"], rec["out_exp"]),
            },
            False,
        )

    if kind == "finite_model":
        if set(op_spec) != {"kind"} or rec.get("finite_model") is None:
            return (
                {
                    "gap_id": f"gap:{sid}:finite_binding",
                    "step_id": sid,
                    "kind": "MISSING_FINITE_MODEL_BINDING",
                    "reason": "声明有限模型正证须绑定顶层 finite_model，单步自带模型不能证明任意类别上的命题",
                    "context": st_ctx_raw,
                    "formula": seq_formula(rec["in_exps"], rec["out_exp"]),
                },
                False,
            )
        result = evaluate_finite_sequent(rec["finite_model"], rec, exhaustive=True)
        rec["finite_model_verification"] = result
        if not result["positive_verified"]:
            return (
                {
                    "gap_id": f"gap:{sid}:finite_check",
                    "step_id": sid,
                    "kind": "FINITE_MODEL_COUNTEREXAMPLE" if result["countermodel_found"] else "FINITE_MODEL_VACUOUS",
                    "reason": "声明有限解释下未取得非空真穷举有效结论",
                    "context": st_ctx_raw,
                    "formula": seq_formula(rec["in_exps"], rec["out_exp"]),
                },
                False,
            )
        return None, False

    raise SequentError("UNKNOWN_PROOF_KIND", f"未知 object_proof 类型: {kind!r}")


# ---------------------------------------------------------------------------
# 反模型探针、作用域隔离与前提赤字汇总
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 标准签名规则与主拼装内核
# ---------------------------------------------------------------------------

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


def _compile_dag_to_lean(
    target_id: str,
    topo_steps: list[str],
    steps_by_id: dict[str, dict[str, Any]],
    step_records: dict[str, dict[str, Any]],
    open_premises: dict[str, dict[str, Any]],
    claimed_specs: list[tuple[set[tuple[str, str]], tuple[Any, ...]]],
    claimed_list: list[dict[str, Any]],
    ops: dict[str, dict[str, Any]],
    func_defs: dict[str, dict[str, Any]],
    lean_runner: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    """将无前提赤字的多步 standard_sig / object_proof 推导图综合编译为单一 Lean 4.36.0 定理并经 KernelAudit.lean 内核重放。"""
    target_cone: set[str] = set()
    stack = [target_id]
    while stack:
        cur = stack.pop()
        if cur in target_cone:
            continue
        target_cone.add(cur)
        stack.extend(step_records[cur]["deps"])
    cone_topo = [sid for sid in topo_steps if sid in target_cone]

    # 若包含带定义域条件的偏算子，保守跳过组合编译（偏算子需显式依赖类型编码）
    used_ops: set[str] = set()
    used_sorts: set[str] = set()
    used_quantifiers: set[str] = set()
    used_def_funcs: set[str] = set()

    def _collect_ast(expr: Any) -> None:
        if not isinstance(expr, list) or not expr:
            return
        head = expr[0]
        if head == "var":
            return
        if head == "app":
            opn = expr[1]
            if opn in func_defs:
                used_def_funcs.add(opn)
            else:
                used_ops.add(opn)
            for arg in expr[2]:
                _collect_ast(arg)
        elif head in {"forall", "exists", "exists_unique"}:
            used_quantifiers.add(head)
            used_sorts.add(expr[2])
            if expr[3] is not None:
                _collect_ast(expr[3])
            _collect_ast(expr[4])
        else:
            for child in expr[1:]:
                if isinstance(child, list):
                    _collect_ast(child)

    # 仅收集目标锥内实际引用的开放前提及其对应的宣称前提，避免 unused_premise_decls
    op_to_cp_idx: dict[str, int] = {}
    used_cp_indices: list[int] = []
    for sid in cone_topo:
        if sid in open_premises:
            op = open_premises[sid]
            matched_idx = next(
                (
                    i
                    for i, (c_items, c_db) in enumerate(claimed_specs)
                    if op["sequent_db"] == c_db and c_items.issubset(set(op["ctx_map"].items()))
                ),
                None,
            )
            if matched_idx is None:
                return {"compiled": False, "reason": f"开放前提 {sid!r} 未匹配宣称前提"}
            op_to_cp_idx[sid] = matched_idx
            if matched_idx not in used_cp_indices:
                used_cp_indices.append(matched_idx)

    # 汇总共享自由变元语境（目标语境中被目标锥自由使用或见证引用的变元 + 已用开放前提的自由变元）
    cone_referenced_vars: set[str] = set(vars_in(step_records[target_id]["out_exp"]))
    for oid in op_to_cp_idx:
        cone_referenced_vars |= vars_in(open_premises[oid]["sequent_expr"])
    for sid in cone_topo:
        srec = step_records[sid]
        cone_referenced_vars |= set(srec.get("free_vars") or ())
        if srec.get("exp_witness") is not None:
            cone_referenced_vars |= vars_in(srec["exp_witness"])
        if srec.get("exp_schema_pat") is not None:
            cone_referenced_vars |= vars_in(srec["exp_schema_pat"])
        for da in srec.get("exp_def_args") or ():
            cone_referenced_vars |= vars_in(da)
    shared_ctx: dict[str, str] = {}
    for v, s in step_records[target_id]["ctx"].items():
        if v in cone_referenced_vars:
            shared_ctx[v] = s
    for oid in op_to_cp_idx:
        op = open_premises[oid]
        for v in sorted(vars_in(op["sequent_expr"])):
            s = op["ctx_map"][v]
            if shared_ctx.setdefault(v, s) != s:
                return {"compiled": False, "reason": "共享自由变元存在同名异类冲突"}

    for sid in cone_topo:
        rec = step_records[sid]
        for v, s in rec["ctx"].items():
            if v in rec["free_vars"] or v in shared_ctx:
                used_sorts.add(s)
        for inp in rec["in_exps"]:
            _collect_ast(inp)
        _collect_ast(rec["out_exp"])
        if rec.get("exp_witness") is not None:
            _collect_ast(rec["exp_witness"])
        if rec.get("exp_schema_pat") is not None:
            _collect_ast(rec["exp_schema_pat"])
        for da in rec.get("exp_def_args") or ():
            _collect_ast(da)

    for fn in list(used_def_funcs):
        fdef = func_defs[fn]
        if fdef.get("expanded_domain_conditions"):
            return {"compiled": False, "reason": f"带定义域前提的保守函数 {fn!r} 暂不支持组合 DAG 编译"}
        used_sorts.update(fdef["arg_sorts"])
        used_sorts.add(fdef["ret_sort"])
        _collect_ast(fdef["expanded_spec"])

    for opn in sorted(used_ops):
        sig = ops[opn]
        if sig.get("expanded_domain_conditions"):
            return {"compiled": False, "reason": f"偏算子 {opn!r} 暂不支持组合 DAG 编译"}
        used_sorts.update(sig["arg_sorts"])
        if sig["ret_sort"] != "Prop":
            used_sorts.add(sig["ret_sort"])

    for v, s in shared_ctx.items():
        used_sorts.add(s)

    sort_list = sorted(used_sorts)
    sort_names = {name: f"sort_{i}" for i, name in enumerate(sort_list)}
    op_list = sorted(used_ops)
    op_names = {name: f"op_{i}" for i, name in enumerate(op_list)}
    def_fn_names = {name: f"fn_{i}" for i, name in enumerate(sorted(used_def_funcs))}
    shared_var_list = sorted(shared_ctx.keys())
    var_names = {name: f"var_{i}" for i, name in enumerate(shared_var_list)}
    bound_counter = [0]

    def _fresh_b() -> str:
        nm = f"b_{bound_counter[0]}"
        bound_counter[0] += 1
        return nm

    def _render(expr: Any, env: dict[str, str]) -> str:
        head = expr[0]
        if head == "var":
            return env[expr[1]]
        if head == "app":
            fn = expr[1]
            head_sym = def_fn_names[fn] if fn in def_fn_names else op_names[fn]
            args = [_render(a, env) for a in expr[2]]
            return "(" + " ".join([head_sym, *args]) + ")" if args else head_sym
        if head == "eq":
            return f"(_root_.Eq {_render(expr[1], env)} {_render(expr[2], env)})"
        if head == "not":
            return f"(_root_.Not {_render(expr[1], env)})"
        if head in {"and", "or"}:
            conn = "_root_.And" if head == "and" else "_root_.Or"
            flat: list[Any] = []
            st_items = list(reversed(expr[1:]))
            while st_items:
                cur_it = st_items.pop()
                if isinstance(cur_it, list) and len(cur_it) >= 3 and cur_it[0] == head:
                    st_items.extend(reversed(cur_it[1:]))
                else:
                    flat.append(cur_it)
            vals = [_render(it, env) for it in flat]
            res = vals[-1]
            for val in reversed(vals[:-1]):
                res = f"({conn} {val} {res})"
            return res
        if head in {"imp", "iff"}:
            l_s, r_s = _render(expr[1], env), _render(expr[2], env)
            return f"({l_s} → {r_s})" if head == "imp" else f"(_root_.Iff {l_s} {r_s})"
        if head in {"forall", "exists", "exists_unique"}:
            bv, bs, dom_c, body = expr[1:]
            bname = _fresh_b()
            loc = {**env, bv: bname}
            pred = _render(body, loc)
            if dom_c is not None:
                d_txt = _render(dom_c, loc)
                pred = f"({d_txt} → {pred})" if head == "forall" else f"(_root_.And {d_txt} {pred})"
            dom = sort_names[bs]
            if head == "forall":
                return f"(∀ ({bname} : {dom}), {pred})"
            if head == "exists":
                return f"(_root_.Exists (fun ({bname} : {dom}) => {pred}))"
            return f"(dag_exists_unique {dom} (fun ({bname} : {dom}) => {pred}))"
        raise SequentError("UNSUPPORTED_LEAN_BINDING", f"组合 DAG 编译不支持的表达式节点: {head}")

    def _flatten_and_list(expr: Any) -> list[Any]:
        if isinstance(expr, list) and len(expr) >= 3 and expr[0] == "and":
            out_a: list[Any] = []
            for ch in expr[1:]:
                out_a.extend(_flatten_and_list(ch))
            return out_a
        return [expr]

    def _build_conj_proof(terms: list[str]) -> str:
        res = terms[-1]
        for t in reversed(terms[:-1]):
            res = f"(_root_.And.intro {t} {res})"
        return res

    # 收集外部 lean_file 源码片段（若目标锥含 lean_file 节点）
    inlined_sources: list[str] = []
    seen_files: set[Path] = set()
    for sid in cone_topo:
        pinfo = step_records[sid].get("_lean_proof_info")
        if isinstance(pinfo, dict) and pinfo.get("kind") == "lean_file":
            lf = pinfo.get("file")
            if isinstance(lf, Path) and lf not in seen_files:
                seen_files.add(lf)
                src_lines = [
                    ln for ln in lf.read_text(encoding="utf-8").splitlines()
                    if not re.match(r"^\s*(?:import\s+|set_option\s+autoImplicit\s+false\s*$)", ln)
                ]
                inlined_sources.append("\n".join(src_lines))

    # 构造逐步 let/have 证明体
    step_lean_names: dict[str, str] = {}
    step_extra_vars: dict[str, list[str]] = {}
    proof_lines: list[str] = []
    defined_funcs_emitted: set[str] = set()
    cp_lean_names = {cp_i: f"cp_{idx}" for idx, cp_i in enumerate(used_cp_indices)}

    def _emit_ready_func_defs() -> None:
        for fn in sorted(used_def_funcs - defined_funcs_emitted):
            uid = func_defs[fn]["uniqueness_step_id"]
            if uid in step_lean_names:
                fdef = func_defs[fn]
                u_extra = step_extra_vars[uid]
                p_binders = " ".join(f"(fp_{k} : {sort_names[ps]})" for k, ps in enumerate(fdef["arg_sorts"]))
                u_args = []
                # uid 的 context 顺序与 fdef["param_vars"] 对齐
                u_ctx_keys = list(step_records[uid]["ctx"].keys())
                idx_by_uvar = {uv: k for k, uv in enumerate(u_ctx_keys)}
                for ev in u_extra:
                    u_args.append(f"fp_{idx_by_uvar[ev]}")
                u_call = "(" + " ".join([step_lean_names[uid], *u_args]) + ")" if u_args else step_lean_names[uid]
                fn_type = " → ".join([*(sort_names[s] for s in fdef["arg_sorts"]), sort_names[fdef["ret_sort"]]])
                if p_binders:
                    proof_lines.append(
                        f"  let {def_fn_names[fn]} : {fn_type} := fun {p_binders} => _root_.Classical.choose {u_call}"
                    )
                else:
                    proof_lines.append(
                        f"  let {def_fn_names[fn]} : {fn_type} := _root_.Classical.choose {u_call}"
                    )
                defined_funcs_emitted.add(fn)

    for s_idx, sid in enumerate(cone_topo):
        _emit_ready_func_defs()
        st = steps_by_id[sid]
        rec = step_records[sid]
        sname = f"step_{s_idx}"
        step_lean_names[sid] = sname
        extra_vars = [v for v in rec["ctx"] if v not in shared_ctx]
        step_extra_vars[sid] = extra_vars
        local_env = {**var_names, **{v: f"lv_{s_idx}_{k}" for k, v in enumerate(extra_vars)}}
        extra_binders = [f"({local_env[v]} : {sort_names[rec['ctx'][v]]})" for v in extra_vars]

        # 构造上游实参调用表达式
        up_terms: list[str] = []
        for idx_u, up_id in enumerate(rec["up_ids"]):
            smap = rec["port_insts"][idx_u][0] if idx_u < len(rec.get("port_insts") or ()) else {}
            up_extra = step_extra_vars[up_id]
            call_args = []
            for ev in up_extra:
                if ev in smap:
                    call_args.append(_render(smap[ev], local_env))
                else:
                    call_args.append(local_env[ev])
            up_ref = step_lean_names[up_id]
            up_terms.append("(" + " ".join([up_ref, *call_args]) + ")" if call_args else up_ref)

        src_kind = st["source"]
        body_term = ""
        if src_kind == "open_premise":
            body_term = cp_lean_names[op_to_cp_idx[sid]]
        elif src_kind == "object_proof":
            pinfo = rec.get("_lean_proof_info")
            if not isinstance(pinfo, dict):
                return {"compiled": False, "reason": f"步骤 {sid!r} 缺少已编译对象证明元数据"}
            # 直接调用该步骤对应的独立绑定构造，对齐当前 DAG 的符号与上下文
            local_sort_list = sorted(
                {s for v, s in rec["ctx"].items() if v in rec["free_vars"]}
                | {s for opn in used_ops for s in ops[opn]["arg_sorts"]}
            )
            # 复用 build_lean_witness 相同顺序：收集该步骤自身用到的 sort/op/var
            st_sorts: set[str] = set()
            st_ops: set[str] = set()

            def _c_st(ex: Any) -> None:
                if not isinstance(ex, list) or not ex:
                    return
                if ex[0] == "app":
                    st_ops.add(ex[1])
                    for a in ex[2]:
                        _c_st(a)
                elif ex[0] in {"forall", "exists", "exists_unique"}:
                    st_sorts.add(ex[2])
                    if ex[3] is not None:
                        _c_st(ex[3])
                    _c_st(ex[4])
                else:
                    for ch in ex[1:]:
                        if isinstance(ch, list):
                            _c_st(ch)

            for ie in rec["in_exps"]:
                _c_st(ie)
            _c_st(rec["out_exp"])
            st_fvs = sorted(set(rec["ctx"].keys()) | vars_in(seq_formula(rec["in_exps"], rec["out_exp"])))
            for v in st_fvs:
                st_sorts.add(rec["ctx"][v])
            for opn in list(st_ops):
                if opn in func_defs:
                    return {"compiled": False, "reason": f"组合 DAG 中带保守函数规格的 object_proof {sid!r} 暂不内联"}
                sig_o = ops[opn]
                st_sorts.update(sig_o["arg_sorts"])
                if sig_o["ret_sort"] != "Prop":
                    st_sorts.add(sig_o["ret_sort"])

            st_sort_names = {nm: sort_names[nm] for nm in sorted(st_sorts)}
            st_op_names = {nm: op_names[nm] for nm in sorted(st_ops)}
            st_var_names = {nm: local_env[nm] for nm in st_fvs}
            if pinfo.get("lean_adapter"):
                ad_term = _validate_and_render_lean_adapter(
                    pinfo["lean_adapter"],
                    theorem=pinfo["theorem"],
                    sort_names=st_sort_names,
                    operator_names=st_op_names,
                    def_names={},
                    variable_names=st_var_names,
                )
                if pinfo.get("curried_inputs") and up_terms:
                    body_term = f"(({ad_term}) {' '.join(up_terms)})"
                elif up_terms:
                    body_term = f"(({ad_term}) {_build_conj_proof(up_terms)})"
                else:
                    body_term = f"({ad_term})"
            else:
                bmap = {
                    **{f"sort:{nm}": st_sort_names[nm] for nm in sorted(st_sorts)},
                    **{f"op:{nm}": st_op_names[nm] for nm in sorted(st_ops)},
                    **{f"var:{nm}": st_var_names[nm] for nm in st_fvs},
                }
                def_ord = [
                    *(f"sort:{nm}" for nm in sorted(st_sorts)),
                    *(f"op:{nm}" for nm in sorted(st_ops)),
                    *(f"var:{nm}" for nm in st_fvs),
                ]
                ord_keys = pinfo.get("binder_order") or def_ord
                call_parts = [f"_root_.{pinfo['theorem']}", *(bmap[k] for k in ord_keys)]
                if pinfo.get("curried_inputs"):
                    call_parts.extend(up_terms)
                elif up_terms:
                    call_parts.append(_build_conj_proof(up_terms))
                body_term = "(" + " ".join(call_parts) + ")"
        elif src_kind == "standard_sig":
            rule = str(st.get("rule") or "")
            if rule == "id":
                body_term = up_terms[0]
            elif rule == "and_intro":
                body_term = _build_conj_proof(up_terms)
            elif rule == "and_elim_left":
                body_term = f"({up_terms[0]}).1"
            elif rule == "and_elim_right":
                body_term = f"({up_terms[0]}).2"
            elif rule == "or_intro_left":
                body_term = f"(_root_.Or.inl {up_terms[0]})"
            elif rule == "or_intro_right":
                body_term = f"(_root_.Or.inr {up_terms[0]})"
            elif rule == "modus_ponens":
                body_term = f"({up_terms[1]} {up_terms[0]})"
            elif rule == "imp_trans":
                body_term = f"(fun h_tr => {up_terms[1]} ({up_terms[0]} h_tr))"
            elif rule == "contrapositive":
                body_term = f"(fun h_nb h_a => h_nb ({up_terms[0]} h_a))"
            elif rule == "iff_elim_mp":
                body_term = f"(({up_terms[1]}).mp {up_terms[0]})"
            elif rule == "iff_elim_mpr":
                body_term = f"(({up_terms[1]}).mpr {up_terms[0]})"
            elif rule == "iff_intro":
                body_term = f"(_root_.Iff.intro {up_terms[0]} {up_terms[1]})"
            elif rule == "eq_refl":
                body_term = f"(_root_.Eq.refl {_render(rec['out_exp'][1], local_env)})"
            elif rule == "eq_symm":
                body_term = f"(_root_.Eq.symm {up_terms[0]})"
            elif rule == "eq_trans":
                body_term = f"(_root_.Eq.trans {up_terms[0]} {up_terms[1]})"
            elif rule == "eq_subst":
                sv = rec["schema_var"]
                pat = rec["exp_schema_pat"]
                sv_b = _fresh_b()
                sv_sort = sort_names[rec["ctx"][rec["in_exps"][0][1][1]]] if rec["in_exps"][0][1][0] == "var" and rec["in_exps"][0][1][1] in rec["ctx"] else ""
                motive_body = _render(pat, {**local_env, sv: sv_b})
                motive_lam = f"(fun ({sv_b} : {sv_sort}) => {motive_body})" if sv_sort else f"(fun {sv_b} => {motive_body})"
                body_term = f"(@_root_.Eq.subst _ {motive_lam} _ _ {up_terms[0]} {up_terms[1]})"
            elif rule == "forall_intro":
                up_id = rec["up_ids"][0]
                up_rec = step_records[up_id]
                eig = next(iter(set(up_rec["ctx"]) - set(rec["ctx"])))
                eig_b = _fresh_b()
                eig_s = sort_names[up_rec["ctx"][eig]]
                up_extra = step_extra_vars[up_id]
                call_args = [eig_b if ev == eig else local_env[ev] for ev in up_extra]
                up_call = "(" + " ".join([step_lean_names[up_id], *call_args]) + ")" if call_args else step_lean_names[up_id]
                body_term = f"(fun ({eig_b} : {eig_s}) => {up_call})"
            elif rule == "forall_elim":
                w_txt = _render(rec["exp_witness"], local_env)
                if len(up_terms) == 1:
                    body_term = f"({up_terms[0]} {w_txt})"
                else:
                    body_term = f"({up_terms[0]} {w_txt} {up_terms[1]})"
            elif rule in ("forall_domain_narrow", "forall_guard_narrow"):
                vo, so, _go, _bo = rec["out_exp"][1:]
                u_b = _fresh_b()
                body_term = f"(fun ({u_b} : {sort_names[so]}) h_gn => {up_terms[1]} {u_b} ({up_terms[0]} {u_b} h_gn))"
            elif rule == "exists_intro":
                w_txt = _render(rec["exp_witness"], local_env)
                if len(up_terms) == 1:
                    body_term = f"(_root_.Exists.intro {w_txt} {up_terms[0]})"
                else:
                    body_term = f"(_root_.Exists.intro {w_txt} (_root_.And.intro {up_terms[0]} {up_terms[1]}))"
            elif rule == "forall_to_exists_inhabited":
                _vf, _sf, gf, _bf = rec["in_exps"][0][1:]
                _ve, _se, ge, _be = rec["in_exps"][1][1:]
                if gf is None:
                    body_term = f"(match {up_terms[1]} with | _root_.Exists.intro w_ex _ => _root_.Exists.intro w_ex ({up_terms[0]} w_ex))"
                elif ge is None:
                    body_term = f"(match {up_terms[1]} with | _root_.Exists.intro w_ex h_ex => _root_.Exists.intro w_ex (_root_.And.intro h_ex ({up_terms[0]} w_ex h_ex)))"
                else:
                    body_term = f"(match {up_terms[1]} with | _root_.Exists.intro w_ex h_ex => _root_.Exists.intro w_ex (_root_.And.intro h_ex.1 ({up_terms[0]} w_ex h_ex.1)))"
            elif rule == "def_spec_intro":
                fn = rec["def_name"]
                uid = func_defs[fn]["uniqueness_step_id"]
                u_extra = step_extra_vars[uid]
                u_ctx_keys = list(step_records[uid]["ctx"].keys())
                arg_by_uvar = dict(zip(u_ctx_keys, rec["exp_def_args"]))
                u_args = [_render(arg_by_uvar[ev], local_env) for ev in u_extra]
                u_call = "(" + " ".join([step_lean_names[uid], *u_args]) + ")" if u_args else step_lean_names[uid]
                body_term = f"(_root_.Classical.choose_spec {u_call}).1"
            else:
                return {"compiled": False, "reason": f"未支持的组合 DAG 标准规则: {rule}"}
        else:
            return {"compiled": False, "reason": f"未支持的组合 DAG 步骤来源: {src_kind}"}

        out_type_str = _render(rec["out_exp"], local_env)
        if extra_binders:
            step_type_str = "∀ " + " ".join(extra_binders) + ", " + out_type_str
            step_val_str = "fun " + " ".join(extra_binders) + " => " + body_term
        else:
            step_type_str = out_type_str
            step_val_str = body_term
        proof_lines.append(f"  have {sname} : {step_type_str} := {step_val_str}")

    _emit_ready_func_defs()
    proof_lines.append(f"  exact {step_lean_names[target_id]}")

    # 顶层定理声明
    univ_names = [f"dag_u_{i}" for i in range(len(sort_list))]
    top_binders: list[str] = [f"({sort_names[nm]} : Type {univ_names[i]})" for i, nm in enumerate(sort_list)]
    for opn in op_list:
        sig = ops[opn]
        arg_ts = [sort_names[s] for s in sig["arg_sorts"]]
        ret_t = "Prop" if sig["ret_sort"] == "Prop" else sort_names[sig["ret_sort"]]
        top_binders.append(f"({op_names[opn]} : {' → '.join([*arg_ts, ret_t])})")
    for v in shared_var_list:
        top_binders.append(f"({var_names[v]} : {sort_names[shared_ctx[v]]})")
    for cp_i in used_cp_indices:
        cp_obj = claimed_list[cp_i]
        top_binders.append(f"({cp_lean_names[cp_i]} : {_render(cp_obj['formula'], var_names)})")

    target_type_str = _render(step_records[target_id]["out_exp"], var_names)
    univ_suffix = ".{" + ", ".join(univ_names) + "}" if univ_names else ""
    binder_clause = (" " + " ".join(top_binders)) if top_binders else ""
    unique_def = ""
    if "exists_unique" in used_quantifiers or used_def_funcs:
        unique_def = (
            "def dag_exists_unique.{dag_uniq_u} (domain : Type dag_uniq_u) (predicate : domain → Prop) : Prop :=\n"
            "  _root_.Exists (fun (value : domain) => _root_.And (predicate value) "
            "(∀ (other : domain), predicate other → (_root_.Eq other value)))\n"
        )

    thm_src = (
        f"theorem dag_target_verified{univ_suffix}{binder_clause} : {target_type_str} := by\n"
        + "\n".join(proof_lines)
        + "\n"
    )
    digest = hashlib.sha256(thm_src.encode("utf-8")).hexdigest()[:12]
    mod_name = f"SequentDag_{digest}"
    ns_name = f"SequentDagCheck_{digest}"
    header = (
        "import CoreSignatures\n"
        "import GeneratedLexicon\n"
        "import CaseWitnesses\n\n"
        "set_option autoImplicit false\n"
    )
    inlined_block = ("\n" + "\n\n".join(inlined_sources) + "\n") if inlined_sources else ""
    full_src = (
        header
        + inlined_block
        + f"\nnamespace {ns_name}\n"
        + unique_def
        + thm_src
        + f"end {ns_name}\n"
    )
    expected_thm = f"{ns_name}.dag_target_verified"

    with tempfile.TemporaryDirectory(prefix="cae-sequent-dag-") as td:
        dag_file = Path(td) / f"{mod_name}.lean"
        dag_file.write_text(full_src, encoding="utf-8", newline="\n")
        audit = lean_runner(run_lean=True, extra_targets=[(mod_name, dag_file)])
        kr = audit.get("kernel_report") if isinstance(audit, dict) else None
        mod_map: dict[str, dict[str, Any]] = {}
        if isinstance(kr, dict) and isinstance(kr.get("modules"), list):
            for entry in kr["modules"]:
                if isinstance(entry, dict) and isinstance(entry.get("module"), str):
                    mod_map[entry["module"]] = entry
        dag_mod = mod_map.get(mod_name) or {}
        dag_thms = set(dag_mod.get("theorem_names") or ())
        compiled_ok = bool(
            audit.get("ok") is True
            and audit.get("lean_executed") is True
            and dag_mod.get("ok") is True
            and expected_thm in dag_thms
        )
        return {
            "compiled": compiled_ok,
            "module": mod_name,
            "witness_theorem": expected_thm,
            "dag_sha256": digest,
            "audit_error": "" if compiled_ok else str(audit.get("error") or ""),
            "vacuous_decls": list(dag_mod.get("vacuous_decls") or []),
            "unused_premise_decls": list(dag_mod.get("unused_premise_decls") or []),
        }


def _collect_builtin_lean_hashes(lean_dir: Path | None) -> set[str]:
    hashes: set[str] = set()
    if lean_dir is None or not lean_dir.is_dir():
        return hashes
    for fname in ("CoreSignatures.lean", "GeneratedLexicon.lean", "CaseWitnesses.lean", "KernelAudit.lean"):
        fp = lean_dir / fname
        if fp.is_file():
            hashes.add(hashlib.sha256(fp.read_bytes()).hexdigest())
    return hashes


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
            "concept_cids", "sorts", "operators", "definitions",
            "claimed_premises", "steps", "target_step_id", "refutation_probes",
            "source_files", "finite_model",
        }
        if not isinstance(ir, dict) or (set(ir.keys()) - allowed_top) or ir.get("schema") != "typed_sequent_dag_ir_v1":
            raise SequentError("INVALID_SCHEMA", "IR 顶层键或 schema 非法（须为 typed_sequent_dag_ir_v1）")
        for lkey in ("sorts", "operators", "definitions", "claimed_premises", "steps", "refutation_probes", "source_files"):
            if not isinstance(ir.get(lkey, []), list):
                raise SequentError("INVALID_SCHEMA", f"顶层字段 {lkey!r} 必须为数组")

        logic_root_only = ir.get("logic_root_only", False)
        if not isinstance(logic_root_only, bool):
            raise SequentError("INVALID_SCHEMA", "logic_root_only 必须为布尔值")
        pure_math_only = ir.get("pure_math_only", False)
        if not isinstance(pure_math_only, bool):
            raise SequentError("INVALID_SCHEMA", "pure_math_only 必须为布尔值")
        raw_allowed_hyps = ir.get("allowed_hypotheses")
        allowed_hypotheses: set[str] | None = None
        if raw_allowed_hyps is not None:
            if not isinstance(raw_allowed_hyps, list) or not all(isinstance(x, str) and x.strip() for x in raw_allowed_hyps):
                raise SequentError("INVALID_SCHEMA", "allowed_hypotheses 必须为非空字符串 CID 数组或空数组")
            allowed_hypotheses = {x.strip() for x in raw_allowed_hyps}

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
        if allowed_hypotheses is not None:
            assert catalog is not None
            for hcid in sorted(allowed_hypotheses):
                hnode = (catalog.get("by_cid") or {}).get(hcid)
                if hnode is None or hnode.get("cat") != "H":
                    raise SequentError("INVALID_ALLOWED_HYPOTHESIS", f"allowed_hypotheses 含未知或非 H 类词条: {hcid!r}")
        referenced_facets: set[str] = set()
        referenced_hyps: set[str] = set()
        validated_cids: set[str] = set()
        if "concept_cids" in ir:
            assert catalog is not None
            validated_cids.update(
                _validate_concept_cids(
                    ir["concept_cids"],
                    "顶层 IR",
                    catalog,
                    logic_root_only=logic_root_only,
                    pure_math_only=pure_math_only,
                    allowed_hypotheses=allowed_hypotheses,
                    referenced_facets=referenced_facets,
                    referenced_hyps=referenced_hyps,
                )
            )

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
            steps_by_id[sid] = st
            step_ctxs[sid] = parse_ctx(st.get("context", []), sorts, f"步骤 {sid}")
            if "concept_cids" in st:
                assert catalog is not None
                validated_cids.update(
                    _validate_concept_cids(
                        st["concept_cids"],
                        f"步骤 {sid!r}",
                        catalog,
                        logic_root_only=logic_root_only,
                        pure_math_only=pure_math_only,
                        allowed_hypotheses=allowed_hypotheses,
                        referenced_facets=referenced_facets,
                        referenced_hyps=referenced_hyps,
                    )
                )
        _check_chain_explosion(referenced_hyps, catalog)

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
                rec["schema_var"], rec["exp_schema_pat"] = sv, epat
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
                op_gap, compiled_ok = _verify_object_proof_step(
                    sid, st, rec, proj, builtin_hashes,
                    run_lean=run_lean, lean_runner=lean_runner,
                    catalog=catalog,
                    logic_root_only=logic_root_only,
                    pure_math_only=pure_math_only,
                    allowed_hypotheses=allowed_hypotheses,
                    referenced_facets=referenced_facets,
                    referenced_hyps=referenced_hyps,
                )
                if op_gap is not None:
                    unbridged_gaps.append(op_gap)
                    cone.add(sid)
                if sid == target_id:
                    target_object_compiled = compiled_ok and op_gap is None
            step_open_cones[sid] = cone
            step_finite_cones[sid] = f_cone

        _check_chain_explosion(referenced_hyps, catalog)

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
            result["lean_dag_proof"] = dag_res
            if dag_res.get("compiled"):
                dag_compiled = True
                result["verdict"] = "KERNEL_VERIFIED"
                result["ok"] = True
        result["lean_signature_verified"] = replayed or dag_compiled or bool(result["lean_object_bindings"])
        if validated_cids:
            result["validated_concept_cids"] = sorted(validated_cids)
        if referenced_facets:
            result["referenced_facets"] = sorted(referenced_facets)
        if referenced_hyps:
            result["inherited_hypotheses"] = sorted(referenced_hyps)
        if result.get("refuted_steps"):
            result["countermodel_scope"] = compute_countermodel_scope(ir, result)
        return result
    except SequentError as exc:
        return _ill_formed(exc.code, exc.message)


# ---------------------------------------------------------------------------
# 净室翻译保真包导出与 Markdown 报告渲染
# ---------------------------------------------------------------------------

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
    if not ir_file.is_file():
        raise SequentError("MISSING_IR_FILE", f"IR 文件不存在: {ir_file}")

    ir = load_strict_json(ir_file.read_bytes(), label="IR 文件")
    if ir.get("schema") != "typed_sequent_dag_ir_v1":
        raise SequentError("INVALID_SCHEMA", "IR 文件 schema 必须为 typed_sequent_dag_ir_v1")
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
        "def_name", "def_args", "concept_cids",
    )
    public_ir: dict[str, Any] = {
        "schema": "typed_sequent_dag_ir_v1",
        "sorts": [{"name": s.get("name")} for s in ir.get("sorts", [])],
        "operators": [_normalize_public_entry_domain_conditions(op, kept_op_keys) for op in ir.get("operators", [])],
        "definitions": [_normalize_public_entry_domain_conditions(d, kept_def_keys) for d in ir.get("definitions", [])],
        "claimed_premises": [
            {"context": cp.get("context", []), "formula": cp.get("formula")}
            for cp in ir.get("claimed_premises", [])
        ],
        "target_step_id": target,
        "steps": [{k: v for k, v in st.items() if k in kept_step_keys} for st in ir["steps"]],
    }
    for opt_k in ("logic_root_only", "pure_math_only", "allowed_hypotheses", "concept_cids", "finite_model"):
        if opt_k in ir:
            public_ir[opt_k] = ir[opt_k]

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
        raw = _require_safe_path(src_p, "原文文件").read_bytes()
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


# ---------------------------------------------------------------------------
# 确定性内置自测套件（check-ir --self-test）
# ---------------------------------------------------------------------------

def run_sequent_self_test(
    *,
    lexicon_dir: Path | None = None,
    lean_dir: Path | None = None,
) -> dict[str, Any]:
    """在内存与临时目录中运行 9 组内置确定性自测，校验演算核、无层号单向图约束、爆炸原理阻断与保真包导出。"""
    eff_lean_dir, eff_lexicon_dir = _resolve_axiom_dirs(lean_dir, lexicon_dir)
    by_name: dict[str, str] = {}
    if eff_lexicon_dir is not None and (eff_lexicon_dir / "concepts.jsonl").is_file():
        vlex = lexicon_engine.verify_lexicon(eff_lexicon_dir)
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

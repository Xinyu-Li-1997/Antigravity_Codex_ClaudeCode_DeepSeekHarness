# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Generate a closed Lean type from checked sequent syntax and signatures."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict

from .contract import GateError
from .sequent_ast import (
    chk_id, collect_conj_dbs, expand_and_check, seq_formula, subst_expr, to_debruijn, vars_in,
)


_LEAN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)*\Z")


def checked_lean_name(value: Any) -> str:
    if not isinstance(value, str) or not _LEAN_NAME.fullmatch(value):
        raise GateError("INVALID_LEAN_BINDING", "Lean 定理须为普通标识符组成的完整限定名")
    return value


def build_lean_witness(record: Dict[str, Any], theorem: str, project_module: str) -> Dict[str, str]:
    """Quantify used abstract types, total operators and free variables, in sorted order."""
    theorem = checked_lean_name(theorem)
    project_module = chk_id(project_module, "项目 Lean 模块")
    raw_sorts, operators, context = record.get("sorts"), record.get("operators"), record.get("ctx")
    if not isinstance(raw_sorts, list) or not isinstance(operators, dict) or not isinstance(context, dict):
        raise GateError("INVALID_LEAN_BINDING", "缺少已经类型检查的类别、算子或语境信息")
    sorts = {chk_id(name, "类别") for name in raw_sorts}
    if len(sorts) != len(raw_sorts):
        raise GateError("INVALID_LEAN_BINDING", "类别签名重复")
    for variable, sort in context.items():
        chk_id(variable, "语境变元")
        if sort not in sorts:
            raise GateError("INVALID_LEAN_BINDING", "语境包含未声明类别")
    inputs = record.get("in_exps")
    if not isinstance(inputs, list):
        raise GateError("INVALID_LEAN_BINDING", "缺少已经检查的相继式输入")
    expanded_inputs, available = [], set()
    for expression in inputs:
        expanded, sort = expand_and_check(expression, context, sorts, operators, {}, {}, available, set(), [0])
        if sort != "Prop":
            raise GateError("INVALID_LEAN_BINDING", "相继式输入必须为命题")
        expanded_inputs.append(expanded)
        available |= collect_conj_dbs(to_debruijn(expanded, context))
    output, sort = expand_and_check(record.get("out_exp"), context, sorts, operators, {}, {}, available, set(), [0])
    if sort != "Prop":
        raise GateError("INVALID_LEAN_BINDING", "相继式输出必须为命题")
    formula = seq_formula(expanded_inputs, output)
    used_operators, used_sorts, quantifiers = set(), set(), set()

    def collect(expression):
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
    def_axioms: Dict[str, Any] = {}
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
            if signature.get("expanded_guards"):
                raise GateError("UNSUPPORTED_LEAN_BINDING", "偏算子的 Lean 证明绑定需要显式依赖类型，当前禁止按全函数绑定")
            if name in unclosed_defs:
                raise GateError("UNSUPPORTED_LEAN_BINDING", "依赖未闭合开放前提的保守函数禁止按全域规格绑定至 Lean 证明")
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
    if not used_sorts <= sorts:
        raise GateError("INVALID_LEAN_BINDING", "算子签名引用未声明类别")
    sort_names = {name: f"sort_{index}" for index, name in enumerate(sorted(used_sorts))}
    operator_names = {name: f"op_{index}" for index, name in enumerate(sorted(used_operators))}
    variable_names = {name: f"var_{index}" for index, name in enumerate(free_variables)}
    bound_counter = [0]

    def fresh_bound():
        name = f"bound_{bound_counter[0]}"
        bound_counter[0] += 1
        return name

    def render(expression, bindings):
        head = expression[0]
        if head == "var":
            return bindings[expression[1]]
        if head == "app":
            args = [render(arg, bindings) for arg in expression[2]]
            return "(" + " ".join([operator_names[expression[1]], *args]) + ")"
        if head == "eq":
            return f"(_root_.Eq {render(expression[1], bindings)} {render(expression[2], bindings)})"
        if head == "not":
            return f"(_root_.Not {render(expression[1], bindings)})"
        if head in {"and", "or"}:
            connective = "_root_.And" if head == "and" else "_root_.Or"
            flat_items = []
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
            raise GateError("UNSUPPORTED_LEAN_BINDING", f"不支持的 Lean 绑定语法: {head}")
        variable, sort, guard, body = expression[1:]
        bound = fresh_bound()
        local = {**bindings, variable: bound}
        predicate = render(body, local)
        if guard is not None:
            guard_text = render(guard, local)
            predicate = f"({guard_text} → {predicate})" if head == "forall" else f"(_root_.And {guard_text} {predicate})"
        domain = sort_names[sort]
        if head == "forall":
            return f"(∀ ({bound} : {domain}), {predicate})"
        if head == "exists":
            return f"(_root_.Exists (fun ({bound} : {domain}) => {predicate}))"
        return f"(binding_exists_unique (fun ({bound} : {domain}) => {predicate}))"

    binders = [f"({name} : Type universe_{index})" for index, name in enumerate(sort_names.values())]
    for name, lean_name in operator_names.items():
        signature = operators[name]
        argument_types = [sort_names[value] for value in signature["arg_sorts"]]
        result_type = "Prop" if signature["ret_sort"] == "Prop" else sort_names[signature["ret_sort"]]
        binders.append(f"({lean_name} : {' → '.join([*argument_types, result_type])})")
    for index, name in enumerate(sorted(def_axioms)):
        binders.append(f"(def_{index} : {render(def_axioms[name], {})})")
    binders.extend(f"({variable_names[name]} : {sort_names[context[name]]})" for name in free_variables)
    expected_type = render(formula, variable_names)
    if binders:
        expected_type = "∀ " + " ".join(binders) + ", " + expected_type
    digest = hashlib.sha256(expected_type.encode("utf-8")).hexdigest()
    module_name = "ObjectSequentBinding_" + digest[:16]
    universes = "universe " + " ".join(f"universe_{i}" for i in range(len(sort_names))) + "\n" if sort_names else ""
    unique_definition = ""
    if "exists_unique" in quantifiers:
        unique_definition = (
            "universe unique_universe\n"
            "def binding_exists_unique {domain : Sort unique_universe} (predicate : domain → Prop) : Prop :=\n"
            "  _root_.Exists (fun value => _root_.And (predicate value) (∀ other, predicate other → (_root_.Eq other value)))\n"
        )
    source = (f"import {project_module}\nset_option autoImplicit false\n{universes}"
              f"namespace {module_name}\n{unique_definition}"
              f"theorem bound_sequent : {expected_type} := @_root_.{theorem}\n"
              f"end {module_name}\n")
    return {"module": module_name, "theorem": theorem, "expected_type": expected_type,
            "expected_type_sha256": digest, "witness_theorem": module_name + ".bound_sequent", "source": source}

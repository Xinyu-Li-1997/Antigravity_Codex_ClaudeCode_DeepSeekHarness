# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""声明式有限模型边界校验与带类型相继式有限论域穷举求值模块。"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import sys
from typing import Any

sys.dont_write_bytecode = True

try:
    from runtime.axioms import sequent_ast
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import sequent_ast  # type: ignore[no-redef]

MAX_AST_DEPTH = sequent_ast.MAX_AST_DEPTH
MAX_DOMAIN_SIZE = sequent_ast.MAX_DOMAIN_SIZE
MAX_EVALUATION_STEPS = sequent_ast.MAX_EVALUATION_STEPS
MAX_FINITE_SORTS = sequent_ast.MAX_FINITE_SORTS
MAX_TABLE_ROWS = sequent_ast.MAX_TABLE_ROWS
SequentError = sequent_ast.SequentError
chk_id = sequent_ast.chk_id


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

        self.canonical = canonical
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

    @staticmethod
    def _combine_and_vacuity(items: list[tuple[bool, bool]]) -> tuple[bool, bool]:
        if all(t for t, _ in items):
            return True, any(v for _, v in items)
        if any((not t) and (not v) for t, v in items):
            return False, False
        return False, True

    @staticmethod
    def _combine_or_vacuity(items: list[tuple[bool, bool]]) -> tuple[bool, bool]:
        if any(t and (not v) for t, v in items):
            return True, False
        if any(t for t, _ in items):
            return True, True
        return False, any(v for _, v in items)

    def evaluate_with_vacuity(self, expr: Any, assignment: dict[str, Any], depth: int = 0) -> tuple[Any, bool]:
        """在有限论域上求值并按极性与顺序无关语义同步追踪空真与空证污染标志。"""
        self.tick(depth)
        if isinstance(expr, str):
            expr = ["var", expr]
        head = expr[0]
        if head == "var":
            return assignment[expr[1]], False
        if head == "app":
            values = [self.evaluate_with_vacuity(a, assignment, depth + 1)[0] for a in expr[2]]
            signature = self.operators[expr[1]]
            bound = dict(zip(signature["param_vars"], values))
            if not all(
                self.evaluate_with_vacuity(g, bound, depth + 1)[0]
                for g in signature.get("expanded_domain_conditions", [])
            ):
                _fm_fail("具体赋值未满足被调用算子的定义域限定前提", "UNSATISFIED_FINITE_DOMAIN_CONDITION")
            return self.tables[expr[1]][tuple(_fm_atom(v) for v in values)], False
        if head == "eq":
            left, _ = self.evaluate_with_vacuity(expr[1], assignment, depth + 1)
            right, _ = self.evaluate_with_vacuity(expr[2], assignment, depth + 1)
            return _fm_atom(left) == _fm_atom(right), False
        if head == "not":
            ta, va = self.evaluate_with_vacuity(expr[1], assignment, depth + 1)
            return (not bool(ta)), bool(va)
        if head == "and":
            items: list[tuple[bool, bool]] = []
            for sub in expr[1:]:
                st, sv = self.evaluate_with_vacuity(sub, assignment, depth + 1)
                bt, bv = bool(st), bool(sv)
                if (not bt) and (not bv):
                    return False, False
                items.append((bt, bv))
            return self._combine_and_vacuity(items)
        if head == "or":
            items_or: list[tuple[bool, bool]] = []
            for sub in expr[1:]:
                st, sv = self.evaluate_with_vacuity(sub, assignment, depth + 1)
                bt, bv = bool(st), bool(sv)
                if bt and (not bv):
                    return True, False
                items_or.append((bt, bv))
            return self._combine_or_vacuity(items_or)
        if head == "imp":
            ta, va = self.evaluate_with_vacuity(expr[1], assignment, depth + 1)
            if (not bool(ta)) and (not bool(va)):
                return True, False
            tb, vb = self.evaluate_with_vacuity(expr[2], assignment, depth + 1)
            return self._combine_or_vacuity([(not bool(ta), bool(va)), (bool(tb), bool(vb))])
        if head == "iff":
            ta, va = self.evaluate_with_vacuity(expr[1], assignment, depth + 1)
            tb, vb = self.evaluate_with_vacuity(expr[2], assignment, depth + 1)
            imp_ab = self._combine_or_vacuity([(not bool(ta), bool(va)), (bool(tb), bool(vb))])
            imp_ba = self._combine_or_vacuity([(not bool(tb), bool(vb)), (bool(ta), bool(va))])
            return self._combine_and_vacuity([imp_ab, imp_ba])

        variable, sort, dom_cond, body = expr[1:]
        admissible = 0
        skipped_vac = False
        admissible_items: list[tuple[bool, bool]] = []
        for value in self.domains[sort]:
            bound = {**assignment, variable: value}
            dv = False
            if dom_cond is not None:
                dt, dv = self.evaluate_with_vacuity(dom_cond, bound, depth + 1)
                if not dt:
                    skipped_vac = skipped_vac or bool(dv)
                    continue
            admissible += 1
            bt, bv = self.evaluate_with_vacuity(body, bound, depth + 1)
            item_t = bool(bt)
            item_v = bool(dv) or bool(bv)
            admissible_items.append((item_t, item_v))
            if head == "forall" and (not item_t) and (not item_v):
                return False, False
            if head == "exists" and item_t and (not item_v):
                return True, False
        if admissible == 0:
            if head == "forall":
                self.empty_restricted_quantifiers += 1
                return True, True
            return False, True
        if head == "forall":
            res_t, res_v = self._combine_and_vacuity(admissible_items)
            return res_t, (res_v or skipped_vac) if res_t else res_v
        if head == "exists":
            res_t, res_v = self._combine_or_vacuity(admissible_items)
            return res_t, (res_v or skipped_vac) if not res_t else res_v
        t_items = [(bt, iv) for bt, iv in admissible_items if bt]
        if len(t_items) == 1:
            return True, (t_items[0][1] or skipped_vac or any(iv for bt, iv in admissible_items if not bt))
        if len(t_items) > 1:
            return False, not (sum(1 for _, iv in t_items if not iv) >= 2)
        return False, (skipped_vac or any(iv for _, iv in admissible_items))

    def evaluate(self, expr: Any, assignment: dict[str, Any], depth: int = 0) -> Any:
        return self.evaluate_with_vacuity(expr, assignment, depth)[0]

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
    non_vacuous_satisfying = 0
    counterexample = None
    for values in assignments:
        interpreter.tick()
        checked += 1
        prem_evals = [interpreter.evaluate_with_vacuity(premise, values) for premise in rec["in_exps"]]
        if not all(t for t, _ in prem_evals):
            continue
        satisfying += 1
        out_t, out_v = interpreter.evaluate_with_vacuity(rec["out_exp"], values)
        if not out_t:
            counterexample = values
            break
        if not any(v for _, v in prem_evals) and not out_v:
            non_vacuous_satisfying += 1
    vacuous = (satisfying == 0) or (counterexample is None and non_vacuous_satisfying == 0)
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

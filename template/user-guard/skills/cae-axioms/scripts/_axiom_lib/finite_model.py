# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""独立解释声明式有限模型，核对相继式及具体反例。"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from typing import Any, Dict, List

from .contract import GateError
from .sequent_ast import MAX_AST_DEPTH, chk_id

MAX_FINITE_SORTS = 32
MAX_DOMAIN_SIZE = 256
MAX_TABLE_ROWS = 50000
MAX_EVALUATION_STEPS = 100000


def _fail(message: str, code: str = "INVALID_FINITE_MODEL") -> None:
    raise GateError(code, message)


def _atom(value: Any) -> tuple:
    if type(value) not in (str, int, bool):
        _fail("有限域元素只支持字符串、整数和布尔值")
    if isinstance(value, str) and len(value) > 1024:
        _fail("有限域元素标记过长")
    return type(value).__name__, json.dumps(value, ensure_ascii=False)


class FiniteModel:
    def __init__(self, model: Any, *, sorts: List[str], operators: Dict[str, Any]):
        self.work = 0
        self.empty_guarded_quantifiers = 0
        if not isinstance(model, dict) or set(model) != {"domains", "operators"}:
            _fail("有限模型必须仅含 domains 和 operators")
        if not isinstance(sorts, (list, tuple, set)) or len(sorts) > MAX_FINITE_SORTS:
            _fail("有限模型类别声明非法或过多")
        if len(set(sorts)) != len(sorts) or not all(isinstance(s, str) for s in sorts):
            _fail("有限模型类别名称重复或非法")
        if not isinstance(model["domains"], dict) or set(model["domains"]) != set(sorts):
            _fail("domains 必须精确覆盖全部声明类别")
        if not isinstance(operators, dict) or not isinstance(model["operators"], dict):
            _fail("算子签名与解释表必须为对象")
        if set(model["operators"]) != set(operators):
            _fail("operators 必须精确覆盖全部声明算子")
        self.domains = {}
        self.domain_keys = {}
        for sort in sorts:
            chk_id(sort, "有限模型类别")
            domain = model["domains"][sort]
            if not isinstance(domain, list) or not 1 <= len(domain) <= MAX_DOMAIN_SIZE:
                _fail("每个声明类别必须具有非空且有界的完整有限域")
            keys = [_atom(value) for value in domain]
            if len(set(keys)) != len(keys):
                _fail("有限域包含重复元素")
            self.domains[sort] = sorted(domain, key=_atom)
            self.domain_keys[sort] = set(keys)
        self.operators = operators
        self.tables = {}
        canonical = {"domains": self.domains, "operators": {}}
        total_rows = 0
        for name, signature in operators.items():
            chk_id(name, "有限模型算子")
            if not isinstance(signature, dict):
                _fail("算子签名必须为对象")
            args = signature.get("arg_sorts")
            params = signature.get("param_vars")
            ret = signature.get("ret_sort")
            if (not isinstance(args, list) or not isinstance(params, list) or len(params) != len(args)
                    or len(set(params)) != len(params) or any(s not in self.domains for s in args)
                    or ret not in {*self.domains, "Prop"}):
                _fail("有限模型算子参数或返回类别非法")
            for param in params:
                chk_id(param, "有限模型形参")
            required_rows = math.prod(len(self.domains[s]) for s in args)
            total_rows += required_rows
            if total_rows > MAX_TABLE_ROWS:
                _fail("有限模型完整解释表超过工作量上限", "FINITE_MODEL_BUDGET_EXCEEDED")
            declaration = model["operators"][name]
            if not isinstance(declaration, dict) or set(declaration) != {"table"}:
                _fail("每个算子解释必须仅含 table")
            rows = declaration["table"]
            if not isinstance(rows, list) or len(rows) != required_rows:
                _fail("算子解释表必须完整覆盖参数有限域的笛卡尔积")
            table = {}
            for row in rows:
                self.tick()
                if not isinstance(row, dict) or set(row) != {"args", "value"}:
                    _fail("解释表行必须仅含 args 和 value")
                actual = row["args"]
                if not isinstance(actual, list) or len(actual) != len(args):
                    _fail("解释表行的参数数目错误")
                for value, sort in zip(actual, args):
                    self.require_member(value, sort)
                if ret == "Prop":
                    if type(row["value"]) is not bool:
                        _fail("命题算子必须返回严格布尔值")
                else:
                    self.require_member(row["value"], ret)
                key = tuple(_atom(value) for value in actual)
                if key in table:
                    _fail("解释表存在重复参数行")
                table[key] = row["value"]
            self.tables[name] = table
            canonical["operators"][name] = {"table": sorted(rows, key=lambda row: tuple(_atom(v) for v in row["args"]))}
        self.table_rows = total_rows
        raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.model_sha256 = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        for name, signature in operators.items():
            context = dict(zip(signature["param_vars"], signature["arg_sorts"]))
            for guard in signature.get("expanded_guards", []):
                if self.infer(guard, context) != "Prop":
                    _fail("算子守卫必须为命题")
            if "expanded_spec" in signature:
                result = chk_id(signature.get("result_var"), "保守函数结果变元")
                if result in context or signature["ret_sort"] == "Prop":
                    _fail("保守函数结果变元或类别非法")
                if self.infer(signature["expanded_spec"], {**context, result: signature["ret_sort"]}) != "Prop":
                    _fail("保守函数特征公式必须为命题")
                for values in itertools.product(*(self.domains[s] for s in signature["arg_sorts"])):
                    assignment = dict(zip(context, values))
                    if not all(self.evaluate(g, assignment) for g in signature.get("expanded_guards", [])):
                        continue
                    witnesses = []
                    for candidate in self.domains[signature["ret_sort"]]:
                        if self.evaluate(signature["expanded_spec"], {**assignment, result: candidate}):
                            witnesses.append(candidate)
                    actual = self.tables[name][tuple(_atom(v) for v in values)]
                    if len(witnesses) != 1 or _atom(witnesses[0]) != _atom(actual):
                        _fail("有限模型未满足保守函数的唯一特征公式")
        self.empty_guarded_quantifiers = 0

    def tick(self, depth: int = 0) -> None:
        self.work += 1
        if depth > MAX_AST_DEPTH or self.work > MAX_EVALUATION_STEPS:
            _fail("有限模型求值超过深度或工作量上限", "FINITE_MODEL_BUDGET_EXCEEDED")

    def require_member(self, value: Any, sort: str) -> None:
        if sort not in self.domain_keys or _atom(value) not in self.domain_keys[sort]:
            _fail("赋值或运算结果不属于声明的有限类别")

    def infer(self, expr: Any, context: Dict[str, str], depth: int = 0) -> str:
        self.tick(depth)
        if isinstance(expr, str):
            expr = ["var", expr]
        if not isinstance(expr, list) or not expr:
            _fail("有限模型表达式必须为合法语法树")
        head = expr[0]
        if head == "var" and len(expr) == 2:
            name = chk_id(expr[1], "有限模型变元")
            if name not in context:
                _fail("有限模型表达式含未绑定变元")
            return context[name]
        if head == "app" and len(expr) == 3 and isinstance(expr[2], list):
            name = chk_id(expr[1], "有限模型算子引用")
            if name not in self.operators:
                _fail("有限模型表达式引用未知算子")
            signature = self.operators[name]
            if [self.infer(a, context, depth + 1) for a in expr[2]] != signature["arg_sorts"]:
                _fail("有限模型表达式的算子参数类型错误")
            return signature["ret_sort"]
        if head == "eq" and len(expr) == 3:
            left, right = [self.infer(e, context, depth + 1) for e in expr[1:]]
            if left != right or left == "Prop":
                _fail("等词必须连接同一非命题类别")
            return "Prop"
        if head in ("forall", "exists", "exists_unique") and len(expr) == 5:
            variable, sort = chk_id(expr[1], "量词变元"), expr[2]
            if sort not in self.domains:
                _fail("量词类别没有完整有限域")
            nested = {**context, variable: sort}
            if expr[3] is not None and self.infer(expr[3], nested, depth + 1) != "Prop":
                _fail("量词守卫必须为命题")
            if self.infer(expr[4], nested, depth + 1) != "Prop":
                _fail("量词主体必须为命题")
            return "Prop"
        arity_ok = ((head == "not" and len(expr) == 2) or
                    (head in ("imp", "iff") and len(expr) == 3) or
                    (head in ("and", "or") and len(expr) >= 3))
        if arity_ok and all(self.infer(e, context, depth + 1) == "Prop" for e in expr[1:]):
            return "Prop"
        _fail("未知、类型错误或参数数目错误的有限模型表达式")

    def evaluate(self, expr: Any, assignment: Dict[str, Any], depth: int = 0) -> Any:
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
            if not all(self.evaluate(g, bound, depth + 1) for g in signature.get("expanded_guards", [])):
                _fail("具体赋值未满足被调用算子的定义域守卫", "UNSATISFIED_FINITE_DOMAIN_GUARD")
            return self.tables[expr[1]][tuple(_atom(v) for v in values)]
        if head == "eq":
            return _atom(self.evaluate(expr[1], assignment, depth + 1)) == _atom(self.evaluate(expr[2], assignment, depth + 1))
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
            return not self.evaluate(expr[1], assignment, depth + 1) or self.evaluate(expr[2], assignment, depth + 1)
        if head == "iff":
            return self.evaluate(expr[1], assignment, depth + 1) == self.evaluate(expr[2], assignment, depth + 1)
        variable, sort, guard, body = expr[1:]
        admissible = 0
        satisfied = 0
        for value in self.domains[sort]:
            bound = {**assignment, variable: value}
            if guard is not None and not self.evaluate(guard, bound, depth + 1):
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
                self.empty_guarded_quantifiers += 1
            return True
        return satisfied == 1 if head == "exists_unique" else False

    def report(self) -> Dict[str, Any]:
        return {"model_sha256": self.model_sha256, "scope": "declared_finite_model",
                "domain_sizes": {name: len(values) for name, values in self.domains.items()},
                "table_rows": self.table_rows, "work_used": self.work}


def validate_finite_model(model: Any, *, sorts: List[str], operators: Dict[str, Any]) -> Dict[str, Any]:
    return FiniteModel(model, sorts=sorts, operators=operators).report()


def evaluate_finite_sequent(model: Any, rec: Dict[str, Any], *, assignment: Any = None,
                            exhaustive: bool = False) -> Dict[str, Any]:
    interpreter = FiniteModel(model, sorts=rec["sorts"], operators=rec["operators"])
    context = rec["ctx"]
    if not isinstance(context, dict) or any(sort not in interpreter.domains for sort in context.values()):
        _fail("相继式语境类别非法")
    for variable in context:
        chk_id(variable, "相继式语境变元")
    for formula in [*rec["in_exps"], rec["out_exp"]]:
        if interpreter.infer(formula, context) != "Prop":
            _fail("相继式前提与结论必须为命题")
    if exhaustive:
        count = math.prod(len(interpreter.domains[sort]) for sort in context.values())
        if count > MAX_EVALUATION_STEPS:
            _fail("自由变元赋值空间超过工作量上限", "FINITE_MODEL_BUDGET_EXCEEDED")
        assignments = (dict(zip(context, values)) for values in
                       itertools.product(*(interpreter.domains[sort] for sort in context.values())))
    else:
        if not isinstance(assignment, dict) or set(assignment) != set(context):
            _fail("反例赋值必须精确覆盖相继式自由变元", "INVALID_FINITE_ASSIGNMENT")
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
    vacuous = satisfying == 0 or interpreter.empty_guarded_quantifiers > 0
    return {**interpreter.report(), "checked_assignments": checked, "satisfying_assignments": satisfying,
            "countermodel_found": counterexample is not None, "assignment": counterexample,
            "sequent_holds": counterexample is None, "vacuous": vacuous,
            "exhaustive": exhaustive, "positive_verified": exhaustive and counterexample is None and not vacuous}

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""带类型相继式 Lean 4.36.0 见证生成、内置与课题证明重放核验、假设锥策略约束及推导图编译模块。"""

from __future__ import annotations

import hashlib
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.axioms import lean_registry, lexicon_core, sequent_ast, sequent_finite
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]
    import lean_registry  # type: ignore[no-redef]
    import lexicon_core  # type: ignore[no-redef]
    import sequent_ast  # type: ignore[no-redef]
    import sequent_finite  # type: ignore[no-redef]

_strip_lean_comments_and_strings = lean_registry._strip_lean_comments_and_strings
SequentError = sequent_ast.SequentError
_LEAN_NAME_RE = sequent_ast._LEAN_NAME_RE
_require_safe_path = sequent_ast._require_safe_path
chk_id = sequent_ast.chk_id
collect_conj_dbs = sequent_ast.collect_conj_dbs
expand_and_check = sequent_ast.expand_and_check
seq_formula = sequent_ast.seq_formula
subst_expr = sequent_ast.subst_expr
to_debruijn = sequent_ast.to_debruijn
vars_in = sequent_ast.vars_in
evaluate_finite_sequent = sequent_finite.evaluate_finite_sequent

BUILTIN_LEAN_MODULES = frozenset({"CoreSignatures", "GeneratedLexicon", "CaseWitnesses", "KernelAudit"})
_CAE_SYMBOL_RE = re.compile(r"\bCaeAxioms\.(?:Core|Generated|Witnesses)\.[A-Za-z0-9_'.]+")
_FORBIDDEN_ADAPTER_KW_RE = re.compile(
    r"\b(?:sorry|sorryAx|admit|axiom|opaque|unsafe|implemented_by|extern|"
    r"theorem|lemma|example|def|abbrev|structure|inductive|class|instance|"
    r"import|namespace|section|end|set_option|open|export|private|protected|"
    r"noncomputable|variable|universe|attribute|notation|prefix|infix|postfix|"
    r"macro|macro_rules|syntax|declare_syntax_cat|elab|elab_rules|"
    r"initialize|builtin_initialize|by|let|have|do|match|nomatch)\b"
)
_ADAPTER_PLACEHOLDER_RE = re.compile(r"\{(theorem|(?:sort|op|def|var):[A-Za-z_][A-Za-z0-9_']*)\}")
_FORBIDDEN_ADAPTER_LAMBDA_RE = re.compile(
    r"\bfun\b[^=]*=>.*?\bfun\b|\(\s*fun\b|\bfun\b[^=]*\b_\b[^=]*=>",
    re.S,
)
_LEAN_EXAMPLE_DECL_RE = re.compile(r"(?m)^\s*(?:(?:private|protected|noncomputable)\s+)*example\b")
_LEAN_OPEN_CAE_RE = re.compile(r"\b(?:open|export)\s+[^\n]*\bCaeAxioms\b")


def _strip_lean_comments_only(src: str) -> str:
    """移除 Lean 行注释与可嵌套块注释，保留字符串字面量与换行结构。"""
    out: list[str] = []
    i = 0
    n = len(src)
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
                out.append(ch)
                out.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_str = False
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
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


def _collect_mod_arith_carriers(*mod_entries: dict[str, Any]) -> list[str]:
    used_arith: set[str] = set()
    for mod_entry in mod_entries:
        ac = mod_entry.get("decl_used_arith_carriers")
        if isinstance(ac, dict):
            for alist in ac.values():
                if isinstance(alist, list):
                    for aname in alist:
                        if isinstance(aname, str) and aname:
                            used_arith.add(aname)
    return sorted(used_arith)


def checked_lean_name(value: Any) -> str:
    if not isinstance(value, str) or not _LEAN_NAME_RE.fullmatch(value):
        raise SequentError("INVALID_LEAN_BINDING", "Lean 定理须为普通标识符组成的完整限定名")
    return value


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
    if "--" in adapter or "/-" in adapter or "-/" in adapter or "\x00" in adapter or '"' in adapter or "«" in adapter or "»" in adapter:
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 禁止包含注释、空字节、字符串字面量或法式尖括号")
    if "{theorem}" not in adapter:
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 必须显式包含 {theorem} 占位符")
    adapter_wo_ph = _ADAPTER_PLACEHOLDER_RE.sub("__PH__", adapter)
    if _FORBIDDEN_ADAPTER_KW_RE.search(adapter_wo_ph):
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 禁止包含声明关键字、策略原语、sorry 或不安全原语")
    if _FORBIDDEN_ADAPTER_LAMBDA_RE.search(adapter_wo_ph):
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 禁止嵌套、圆括号包裹或通配符丢弃式 lambda")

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
    brace_check = rendered
    while True:
        m_brace = re.search(r"\{[^{}]*\}", brace_check)
        if m_brace is None:
            break
        if ":=" not in m_brace.group(0):
            raise SequentError(
                "INVALID_LEAN_ADAPTER",
                f"lean_adapter 含未识别占位符或非法花括号表达式: {m_brace.group(0)!r}",
            )
        brace_check = brace_check[:m_brace.start()] + "__STRUCT__" + brace_check[m_brace.end():]
    if "{" in brace_check or "}" in brace_check:
        raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 花括号不平衡")
    if f"_root_.{theorem}" not in rendered:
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
        thm_decl = f"theorem bound_sequent{univ_suffix}{binder_clause} : {body_type} :=\n  ({adapter_expr})\n"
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


def _check_project_lean_source(path: Path, *, source_text: str | None = None) -> bool:
    if not core.is_safe_local_path(path) or not path.is_file() or path.suffix != ".lean":
        return False
    if path.stem in BUILTIN_LEAN_MODULES:
        return False
    if source_text is None:
        try:
            raw_text = core.read_bounded_bytes(path, 4 * 1024 * 1024).decode("utf-8")
        except (ValueError, OSError, UnicodeDecodeError):
            return False
    else:
        raw_text = source_text
    if raw_text.startswith("\ufeff"):
        return False
    cleaned = _strip_lean_comments_and_strings(raw_text)
    cleaned_norm = cleaned.replace("«", "").replace("»", "")
    if not re.search(r"(?m)^\s*set_option\s+autoImplicit\s+false\s*$", cleaned_norm):
        return False
    if re.search(r"\b(?:namespace\s+CaeAxioms|SequentBoundCheck_|ObjectSequentBinding_)", cleaned_norm):
        return False
    if _LEAN_EXAMPLE_DECL_RE.search(cleaned_norm):
        return False
    if _LEAN_OPEN_CAE_RE.search(cleaned_norm):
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
    source_text: str | None = None,
) -> dict[str, Any]:
    binding = build_lean_witness(
        record,
        theorem,
        lean_file.stem,
        binder_order=binder_order,
        lean_adapter=lean_adapter,
    )
    if source_text is None:
        try:
            orig_text = core.read_bounded_bytes(lean_file, 4 * 1024 * 1024).decode("utf-8")
        except (ValueError, OSError, UnicodeDecodeError):
            return {"ok": False, "compiled_lean_binding": False, "used_cae_constants": [], "used_arith_carriers": []}
    else:
        orig_text = source_text
    if not _check_project_lean_source(lean_file, source_text=orig_text):
        return {"ok": False, "compiled_lean_binding": False, "used_cae_constants": [], "used_arith_carriers": []}
    if not run_lean or lean_runner is None:
        return {
            "ok": True,
            "compiled_lean_binding": False,
            "lean_binding": {k: v for k, v in binding.items() if k != "snippet"},
            "used_cae_constants": [],
            "used_arith_carriers": [],
        }
    with tempfile.TemporaryDirectory(prefix="cae-sequent-lean-") as td:
        proj_copy = Path(td) / f"{lean_file.stem}.lean"
        proj_copy.write_text(orig_text, encoding="utf-8", newline="\n")
        bound_file = Path(td) / f"{binding['module']}.lean"
        bound_file.write_text(orig_text.rstrip() + "\n" + binding["snippet"], encoding="utf-8", newline="\n")
        audit = lean_runner(
            run_lean=True,
            extra_targets=[(lean_file.stem, proj_copy), (binding["module"], bound_file)],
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
        witness_consts = set((bound_mod.get("decl_used_constants") or {}).get(binding["witness_theorem"]) or ())
        theorem_used_ok = (theorem in witness_consts) if theorem.startswith("CaeAxioms.") else True
        compiled_ok = bool(
            audit.get("ok") is True
            and audit.get("lean_executed") is True
            and proj_mod.get("ok") is True
            and bound_mod.get("ok") is True
            and theorem in proj_thms
            and binding["witness_theorem"] in bound_thms
            and theorem_used_ok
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
        used_arith = _collect_mod_arith_carriers(proj_mod, bound_mod)
        return {
            "ok": bool(audit.get("ok")),
            "compiled_lean_binding": compiled_ok,
            "lean_binding": {k: v for k, v in binding.items() if k != "snippet"},
            "audit_error": audit.get("error", ""),
            "used_cae_constants": sorted(used_cae_consts),
            "used_arith_carriers": used_arith,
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
            "used_arith_carriers": [],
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
        witness_consts = set((bound_mod.get("decl_used_constants") or {}).get(binding["witness_theorem"]) or ())
        compiled_ok = bool(
            audit.get("ok") is True
            and audit.get("lean_executed") is True
            and bound_mod.get("ok") is True
            and binding["witness_theorem"] in bound_thms
            and theorem in witness_consts
        )
        used_cae_consts: set[str] = set()
        du = bound_mod.get("decl_used_constants")
        if isinstance(du, dict):
            for clist in du.values():
                if isinstance(clist, list):
                    for cname in clist:
                        if isinstance(cname, str) and cname.startswith("CaeAxioms."):
                            used_cae_consts.add(cname)
        used_arith = _collect_mod_arith_carriers(bound_mod)
        return {
            "ok": bool(audit.get("ok")),
            "compiled_lean_binding": compiled_ok,
            "lean_binding": binding_meta,
            "audit_error": audit.get("error", ""),
            "used_cae_constants": sorted(used_cae_consts),
            "used_arith_carriers": used_arith,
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
    epistemic_gaps: list[dict[str, Any]] = []
    proven_non_entailments: list[dict[str, Any]] = []
    if lexicon_dir is None:
        raise SequentError("LEXICON_INVALID", "需要核验受控词表或假设锥但未定位到 lexicon 目录")
    concepts_path = lexicon_dir / "concepts.jsonl"
    if not core.win_fs_path(concepts_path).is_file():
        raise SequentError("LEXICON_INVALID", f"受控词表文件缺失，禁止静默置空假设锥与互斥规则: {concepts_path}")
    try:
        vlex = lexicon_core.verify_lexicon(lexicon_dir)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        raise SequentError("LEXICON_INVALID", f"受控词表加载或校验异常: {exc}") from exc
    if not vlex.get("ok"):
        raise SequentError(
            "LEXICON_INVALID",
            f"受控词表核验失败，禁止静默置空假设锥与互斥规则: {vlex.get('errors', [])[:3]}",
        )
    by_cid = dict(vlex.get("by_cid") or {})
    closure = dict(vlex.get("closure") or {})
    mutex_hypotheses = list(vlex.get("mutex_hypotheses") or [])
    epistemic_gaps = list(vlex.get("epistemic_gaps") or [])
    proven_non_entailments = list(vlex.get("proven_non_entailments") or [])

    theorem_facets: dict[str, str] = {}
    decl_facets: dict[str, str] = dict(lean_registry._active_core_decl_facets())
    decl_all_facets: dict[str, set[str]] = {k: {v} for k, v in decl_facets.items()}
    decl_hyp_cones: dict[str, set[str]] = {}
    symbol_to_cids: dict[str, set[str]] = {}
    core_defining_cids: dict[str, set[str]] = {}

    for cid, node in by_cid.items():
        cat = str(node.get("cat") or "").strip()
        facets = [str(f).strip() for f in (node.get("facets") or []) if str(f).strip()]
        valid_node_facets = {f for f in facets if f in lexicon_core.VALID_ACTIVE_FACETS}
        primary_facet = facets[0] if facets else ""
        if primary_facet == lexicon_core.LOGIC_ROOT_FACET and facets != [lexicon_core.LOGIC_ROOT_FACET]:
            non_logic = [f for f in facets if f != lexicon_core.LOGIC_ROOT_FACET and f in lexicon_core.VALID_ACTIVE_FACETS]
            primary_facet = non_logic[0] if non_logic else ""
        if primary_facet not in lexicon_core.VALID_ACTIVE_FACETS:
            continue
        n_hyps = set(closure.get(cid, {}).get("inherited_hypotheses", ()))
        if cat == "H":
            n_hyps.add(cid)

        if cat == "T":
            qname = f"CaeAxioms.Generated.thm_{cid}"
            theorem_facets[qname] = primary_facet
            decl_facets[qname] = primary_facet
            decl_all_facets[qname] = set(valid_node_facets)
            decl_hyp_cones[qname] = set(n_hyps)
            symbol_to_cids.setdefault(qname, set()).add(cid)
        elif cat == "H":
            qhyp = f"CaeAxioms.Generated.Hyp_{cid}"
            qne = f"CaeAxioms.Generated.hyp_{cid}_nonempty"
            decl_facets[qhyp] = primary_facet
            theorem_facets[qne] = primary_facet
            decl_facets[qne] = primary_facet
            decl_all_facets[qhyp] = set(valid_node_facets)
            decl_all_facets[qne] = set(valid_node_facets)
            decl_hyp_cones[qhyp] = set(n_hyps)
            decl_hyp_cones[qne] = set(n_hyps)
            symbol_to_cids.setdefault(qhyp, set()).add(cid)
            symbol_to_cids.setdefault(qne, set()).add(cid)
        elif cat in ("P", "D"):
            for qd in (f"CaeAxioms.Generated.Concept_{cid}", f"CaeAxioms.Generated.Pred_{cid}"):
                decl_facets[qd] = primary_facet
                decl_all_facets[qd] = set(valid_node_facets)
                decl_hyp_cones[qd] = set(n_hyps)
                symbol_to_cids.setdefault(qd, set()).add(cid)

        # 单源回溯 CoreSignatures 中的 H 结构体与 T 定理主调用符号的假设锥与唯一概念绑定
        lsig = node.get("lean_sig") if isinstance(node.get("lean_sig"), dict) else {}
        if cat == "H":
            for fld in lsig.get("fields") or ():
                ftype = str(fld.get("type") or "")
                ftype_head = ftype.strip().split(" ", 1)[0]
                if ftype_head.startswith("CaeAxioms.Core."):
                    core_defining_cids.setdefault(ftype_head, set()).add(cid)
                for sym in _CAE_SYMBOL_RE.findall(ftype):
                    if sym.startswith("CaeAxioms.Core."):
                        decl_hyp_cones.setdefault(sym, set()).update(n_hyps)
        elif cat in ("T", "D"):
            body_head = str(lsig.get("body") or "").strip().split(" ", 1)[0]
            if body_head.startswith("CaeAxioms.Core."):
                core_defining_cids.setdefault(body_head, set()).add(cid)
                if cat == "T" and n_hyps:
                    decl_hyp_cones.setdefault(body_head, set()).update(n_hyps)

    for core_sym, mapped_cids in core_defining_cids.items():
        if len(mapped_cids) == 1:
            symbol_to_cids.setdefault(core_sym, set()).update(mapped_cids)

    if (
        lean_dir is None
        or not core.is_safe_local_path(lean_dir)
        or not core.win_fs_path(lean_dir).is_dir()
    ):
        raise SequentError(
            "INVALID_LEAN_DIR",
            f"需要核验内置 Lean 公理目录但目录缺失或路径不安全: {lean_dir}",
        )
    for req_lean_fname in ("CoreSignatures.lean", "CaseWitnesses.lean"):
        req_fpath = lean_dir / req_lean_fname
        if not core.is_safe_local_path(req_fpath) or not core.win_fs_path(req_fpath).is_file():
            raise SequentError(
                "INVALID_LEAN_DIR",
                f"内置 Lean 公理目录缺少必需文件或路径不安全 ({req_lean_fname}): {req_fpath}",
            )

    if True:
        extracted_thms = lean_registry.extract_lean_public_theorems(lean_dir)
        for thm in extracted_thms:
            resolved = lean_registry._resolve_theorem_facet(thm, by_cid)
            if resolved in lexicon_core.VALID_ACTIVE_FACETS:
                theorem_facets.setdefault(thm, resolved)
                decl_facets.setdefault(thm, resolved)
                decl_all_facets.setdefault(thm, set()).add(resolved)
        extracted_decls = lean_registry.extract_lean_public_decls(lean_dir)
        for dname in extracted_decls:
            resolved = lean_registry._resolve_theorem_facet(dname, by_cid)
            if resolved in lexicon_core.VALID_ACTIVE_FACETS:
                decl_facets.setdefault(dname, resolved)
                decl_all_facets.setdefault(dname, set()).add(resolved)

        # 传递扫描 CoreSignatures.lean 与 CaseWitnesses.lean 全量声明体，构建完整假设锥闭包
        top_decl_re = re.compile(
            r"^\s*(?:(?:private|protected)\s+)?(?:theorem|lemma|def|abbrev|structure|inductive)\s+([A-Za-z_][A-Za-z0-9_'.]*)(?=\s|[:(\[{]|$)"
        )
        ident_tok_re = re.compile(r"\b[A-Za-z_][A-Za-z0-9_'.]*\b")
        decl_bodies: dict[str, str] = {}
        core_short_map: dict[str, str] = {}
        witness_short_map: dict[str, str] = {}
        for mod_fname, short_map in (
            ("CoreSignatures.lean", core_short_map),
            ("CaseWitnesses.lean", witness_short_map),
        ):
            fpath = lean_dir / mod_fname
            if not core.win_fs_path(fpath).is_file():
                continue
            try:
                raw_lean_txt = core.read_bounded_bytes(fpath, 8 * 1024 * 1024).decode("utf-8")
            except (ValueError, OSError, UnicodeDecodeError) as exc:
                raise SequentError("INVALID_LEAN_FILE", f"内置 Lean 文件不可安全读取或超过 8 MiB 上限 ({mod_fname}): {exc}") from exc
            cleaned = lean_registry._strip_lean_comments_and_strings(raw_lean_txt)
            scope_stack: list[tuple[str, str]] = []
            cur_decl: str | None = None
            cur_lines: list[str] = []

            def _flush_decl() -> None:
                nonlocal cur_decl, cur_lines
                if cur_decl is not None:
                    decl_bodies[cur_decl] = "\n".join(cur_lines)
                cur_decl = None
                cur_lines = []

            for raw_ln in cleaned.splitlines():
                m_ns = lean_registry._LEAN_NS_RE.match(raw_ln)
                if m_ns:
                    _flush_decl()
                    scope_stack.append(("namespace", m_ns.group(1)))
                    continue
                m_sec = lean_registry._LEAN_SEC_RE.match(raw_ln)
                if m_sec:
                    _flush_decl()
                    scope_stack.append(("section", m_sec.group(1) or ""))
                    continue
                m_end = lean_registry._LEAN_END_RE.match(raw_ln)
                if m_end:
                    _flush_decl()
                    lean_registry._pop_lean_end_scope(scope_stack, m_end.group(1) or "")
                    continue
                m_td = top_decl_re.match(raw_ln)
                if m_td:
                    _flush_decl()
                    sname = m_td.group(1)
                    ns_parts = [nm for kind, nm in scope_stack if kind == "namespace" and nm]
                    qname = ".".join(ns_parts + [sname]) if ns_parts else sname
                    cur_decl = qname
                    cur_lines = [raw_ln]
                    if "." not in sname:
                        short_map.setdefault(sname, qname)
                    continue
                if cur_decl is not None:
                    cur_lines.append(raw_ln)
            _flush_decl()

        decl_refs: dict[str, set[str]] = {}
        for qname, body_txt in decl_bodies.items():
            refs: set[str] = set()
            is_witness = qname.startswith("CaeAxioms.Witnesses.")
            for tok in ident_tok_re.findall(body_txt):
                if tok.startswith("CaeAxioms."):
                    parts = tok.split(".")
                    refs.add(".".join(parts[:3]) if len(parts) >= 3 else tok)
                else:
                    head = tok.split(".", 1)[0]
                    if is_witness and head in witness_short_map:
                        refs.add(witness_short_map[head])
                    elif head in core_short_map:
                        refs.add(core_short_map[head])
            refs.discard(qname)
            decl_refs[qname] = refs

        # 固定点传递闭包：任一声明引用 *Hyp 结构体或其派生引理时自动继承完整假设锥与关联扇区集
        changed = True
        while changed:
            changed = False
            for qname, refs in decl_refs.items():
                cur_cone = decl_hyp_cones.setdefault(qname, set())
                cur_facets = decl_all_facets.setdefault(
                    qname, {decl_facets[qname]} if qname in decl_facets else set()
                )
                before = (len(cur_cone), len(cur_facets))
                for r in refs:
                    r_cone = decl_hyp_cones.get(r)
                    if r_cone:
                        cur_cone.update(r_cone)
                    r_facets = decl_all_facets.get(r)
                    if r_facets:
                        cur_facets.update(r_facets)
                if (len(cur_cone), len(cur_facets)) != before:
                    changed = True

    return {
        "by_cid": by_cid,
        "closure": closure,
        "mutex_hypotheses": mutex_hypotheses,
        "epistemic_gaps": epistemic_gaps,
        "proven_non_entailments": proven_non_entailments,
        "theorem_facets": theorem_facets,
        "decl_facets": decl_facets,
        "decl_all_facets": decl_all_facets,
        "decl_hyp_cones": decl_hyp_cones,
        "symbol_to_cids": symbol_to_cids,
    }


def _resolve_cae_symbol_cids(symbol: str, catalog: dict[str, Any] | None) -> set[str]:
    """将 CaeAxioms.* 符号解析为关联的受控词条 CID 集合（支持 Generated 声明与唯一 Core 绑定）。"""
    if not symbol:
        return set()
    m_gen = re.match(r"^CaeAxioms\.Generated\.(?:thm|Hyp|hyp|Concept|Pred)_(h_[0-9a-f]{12})(?:_nonempty|\b)", symbol)
    if m_gen:
        cid = m_gen.group(1)
        if catalog is None or cid in (catalog.get("by_cid") or {}):
            return {cid}
    if catalog is None:
        return set()
    sym_map: dict[str, set[str]] = catalog.get("symbol_to_cids") or {}
    if symbol in sym_map:
        return set(sym_map[symbol])
    parts = symbol.split(".")
    while len(parts) > 3:
        parts = parts[:-1]
        parent = ".".join(parts)
        if parent in sym_map:
            return set(sym_map[parent])
    return set()


def _resolve_cae_symbol_all_facets(
    symbol: str,
    catalog: dict[str, Any] | None,
    primary_facet: str | None,
) -> set[str]:
    if catalog is not None:
        all_map: dict[str, set[str]] = catalog.get("decl_all_facets") or {}
        if symbol in all_map and all_map[symbol]:
            return set(all_map[symbol]) | ({primary_facet} if primary_facet else set())
        parts = symbol.split(".")
        while len(parts) > 3:
            parts = parts[:-1]
            parent = ".".join(parts)
            if parent in all_map and all_map[parent]:
                return set(all_map[parent]) | ({primary_facet} if primary_facet else set())
    return {primary_facet} if primary_facet is not None else set()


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
    catalog: dict[str, Any] | None = None,
) -> None:
    eff_facets = _resolve_cae_symbol_all_facets(sym, catalog, facet)
    if eff_facets:
        referenced_facets.update(eff_facets)
        if logic_root_only:
            non_logic = sorted(eff_facets - {lexicon_core.LOGIC_ROOT_FACET})
            if non_logic:
                raise SequentError(
                    "LOGIC_ROOT_CARRIER_LEAK",
                    f"{label} 声明了 logic_root_only，禁止引用非纯逻辑根扇区 ({non_logic[0]}) 的内置符号 {sym!r}",
                )
    elif logic_root_only and sym.startswith("CaeAxioms."):
        raise SequentError(
            "LOGIC_ROOT_CARRIER_LEAK",
            f"{label} 声明了 logic_root_only，禁止引用未登记扇区的内置符号 {sym!r}",
        )
    if hyps:
        referenced_hyps.update(hyps)
        if pure_math_only:
            raise SequentError(
                "PURE_MATH_HYPOTHESIS_LEAK",
                f"{label} 声明了 pure_math_only，禁止引入经验或建模假设锥 {sorted(hyps)}（来自 {sym!r}）",
            )
        if allowed_hypotheses is not None:
            undeclared = sorted(hyps - allowed_hypotheses)
            if undeclared:
                raise SequentError(
                    "UNDECLARED_HYPOTHESIS_CONE",
                    f"{label} 的内置符号 {sym!r} 引入未在 allowed_hypotheses 中声明的假设 {undeclared}",
                )
    if pure_math_only:
        if not eff_facets and sym.startswith("CaeAxioms."):
            raise SequentError(
                "PURE_MATH_HYPOTHESIS_LEAK",
                f"{label} 声明了 pure_math_only，禁止引用未登记扇区的内置符号 {sym!r}",
            )
        forbidden_hit = sorted(eff_facets & lexicon_core.PURE_MATH_FORBIDDEN_FACETS)
        if forbidden_hit:
            raise SequentError(
                "PURE_MATH_HYPOTHESIS_LEAK",
                f"{label} 声明了 pure_math_only，禁止引用物理、统计演化或离散载体扇区 ({forbidden_hit[0]}) 的内置符号 {sym!r}",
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
    """校验 IR 顶层或步骤级 concept_cids：存在性、纯逻辑根隔离、纯数学隔离与假设锥约束。"""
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
        if logic_root_only and facets != [lexicon_core.LOGIC_ROOT_FACET]:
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
        if pure_math_only and any(f in lexicon_core.PURE_MATH_FORBIDDEN_FACETS for f in facets):
            raise SequentError(
                "PURE_MATH_HYPOTHESIS_LEAK",
                f"{label} 声明了 pure_math_only，禁止引用物理、统计演化或离散载体词条 {cid!r}（{node.get('name_zh', '')}，facets={facets}）",
            )
        validated.append(cid)
    return validated


def _check_chain_explosion(referenced_hyps: set[str], catalog: dict[str, Any] | None) -> None:
    """检查当前推导链联合假设锥是否命中互斥前提对；命中则按爆炸原理立即阻断。"""
    if not referenced_hyps or not catalog:
        return
    conflicts = lexicon_core.find_mutex_conflicts(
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
        "decl_facets": dict(lean_registry._active_core_decl_facets()),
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
            raise SequentError("INVALID_LEAN_BINDING", "builtin_lean_theorem 仅允许声明 kind、theorem 及可选 binder_order 与 lean_adapter 字段")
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
            catalog=eff_catalog,
        )
        raw_adapter = op_spec.get("lean_adapter")
        if raw_adapter is not None:
            if not isinstance(raw_adapter, str):
                raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 必须为字符串")
            adapter_norm = raw_adapter.replace("«", "").replace("»", "")
            if logic_root_only and lexicon_core._LEAN_LOGIC_ROOT_CARRIER_RE.search(_ADAPTER_PLACEHOLDER_RE.sub("__PH__", adapter_norm)):
                raise SequentError(
                    "LOGIC_ROOT_CARRIER_LEAK",
                    f"步骤 {sid!r} lean_adapter 在 logic_root_only 模式下禁止引入具体算术或机器载体",
                )
            for sym in _CAE_SYMBOL_RE.findall(adapter_norm):
                sym_fac, sym_hyps = _resolve_cae_symbol_meta(sym, eff_catalog)
                _enforce_policy_on_symbol(
                    sym, sym_fac, sym_hyps, f"步骤 {sid!r} lean_adapter",
                    logic_root_only=logic_root_only,
                    pure_math_only=pure_math_only,
                    allowed_hypotheses=allowed_hypotheses,
                    referenced_facets=ref_facets,
                    referenced_hyps=ref_hyps,
                    catalog=eff_catalog,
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
                catalog=eff_catalog,
            )
        if logic_root_only and laud.get("used_arith_carriers"):
            raise SequentError(
                "LOGIC_ROOT_CARRIER_LEAK",
                f"步骤 {sid!r} 内核重放检测到算术或有限载体泄露: {laud['used_arith_carriers']}",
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
            raise SequentError("INVALID_LEAN_BINDING", "Lean 证明仅允许文件、定理名、模块标识及可选 binder_order 与 lean_adapter，禁止自行重定义受审类型")
        raw_file = op_spec.get("file")
        thm = checked_lean_name(op_spec.get("theorem"))
        if (
            not isinstance(raw_file, str)
            or not raw_file
            or "\x00" in raw_file
            or ".." in Path(raw_file).parts
            or Path(raw_file).is_absolute()
            or bool(Path(raw_file).anchor)
            or bool(re.match(r"^[A-Za-z]:", raw_file))
        ):
            raise SequentError("INVALID_PROOF_FILE", f"非法证明文件路径: {raw_file!r}")
        rel_f = raw_file
        proj_res = _require_safe_path(proj, "项目根目录").resolve()
        lf = _require_safe_path(proj_res / rel_f, "项目 Lean 证明").resolve()
        if not lf.is_relative_to(proj_res) or not lf.is_file() or lf.suffix != ".lean":
            raise SequentError("INVALID_PROOF_FILE", f"缺失、非 .lean 或越界证明文件: {rel_f!r}")
        if mod_name and mod_name != lf.stem:
            raise SequentError("INVALID_LEAN_BINDING", "证明模块标识与文件名不一致")
        try:
            raw_b = core.read_bounded_bytes(lf, 4 * 1024 * 1024)
        except (ValueError, OSError) as exc:
            raise SequentError("INVALID_PROOF_FILE", f"证明文件 {rel_f!r} 不可安全读取或超过 4 MiB 上限: {exc}") from exc
        try:
            source_text = raw_b.decode("utf-8")
        except UnicodeDecodeError as uexc:
            raise SequentError("INVALID_UTF8", f"证明文件 {rel_f!r} 非有效 UTF-8: {uexc}") from uexc
        if source_text.startswith("\ufeff"):
            raise SequentError("INVALID_PROOF_FILE", f"证明文件 {rel_f!r} 禁止包含 UTF-8 BOM")
        cleaned_l = _strip_lean_comments_and_strings(source_text)
        cleaned_norm = cleaned_l.replace("«", "").replace("»", "")
        file_sha = hashlib.sha256(raw_b).hexdigest()
        if (
            lf.stem in BUILTIN_LEAN_MODULES
            or file_sha in builtin_hashes
            or re.search(r"\b(?:namespace\s+CaeAxioms|SequentBoundCheck_|ObjectSequentBinding_)", cleaned_norm)
        ):
            raise SequentError(
                "BUILTIN_MODULE_SUBSTITUTION_BLOCKED",
                f"检测到复用内置命名空间或复制内置模块替代对象级证明: {rel_f!r}",
            )
        if _LEAN_EXAMPLE_DECL_RE.search(cleaned_norm):
            raise SequentError(
                "INVALID_PROOF_FILE",
                f"证明文件 {rel_f!r} 禁止包含匿名 example 声明，请使用具名 theorem",
            )
        if _LEAN_OPEN_CAE_RE.search(cleaned_norm):
            if logic_root_only:
                raise SequentError(
                    "LOGIC_ROOT_CARRIER_LEAK",
                    f"证明文件 {rel_f!r} 在 logic_root_only 模式下禁止通过 open/export CaeAxioms 隐式引入未限定内置符号",
                )
            raise SequentError(
                "INVALID_PROOF_FILE",
                f"证明文件 {rel_f!r} 禁止通过 open/export CaeAxioms 隐式引入未限定内置符号，请使用完整限定名",
            )
        raw_adapter = op_spec.get("lean_adapter")
        if raw_adapter is not None and not isinstance(raw_adapter, str):
            raise SequentError("INVALID_LEAN_ADAPTER", "lean_adapter 必须为字符串")
        adapter_norm = (raw_adapter or "").replace("«", "").replace("»", "")
        if logic_root_only and lexicon_core._LEAN_LOGIC_ROOT_CARRIER_RE.search(
            cleaned_norm + "\n" + _ADAPTER_PLACEHOLDER_RE.sub("__PH__", adapter_norm)
        ):
            raise SequentError(
                "LOGIC_ROOT_CARRIER_LEAK",
                f"证明文件 {rel_f!r} 在 logic_root_only 模式下禁止引入具体算术或机器载体",
            )
        for sym in _CAE_SYMBOL_RE.findall(cleaned_norm + "\n" + adapter_norm):
            sym_fac, sym_hyps = _resolve_cae_symbol_meta(sym, eff_catalog)
            _enforce_policy_on_symbol(
                sym, sym_fac, sym_hyps, f"证明文件 {rel_f!r}",
                logic_root_only=logic_root_only,
                pure_math_only=pure_math_only,
                allowed_hypotheses=allowed_hypotheses,
                referenced_facets=ref_facets,
                referenced_hyps=ref_hyps,
                catalog=eff_catalog,
            )
        laud = _audit_project_lean_proof(
            lf,
            record=rec,
            theorem=thm,
            run_lean=run_lean,
            lean_runner=lean_runner,
            binder_order=op_spec.get("binder_order"),
            lean_adapter=raw_adapter,
            source_text=source_text,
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
                catalog=eff_catalog,
            )
        if logic_root_only and laud.get("used_arith_carriers"):
            raise SequentError(
                "LOGIC_ROOT_CARRIER_LEAK",
                f"对象证明 {thm!r} 内核重放检测到算术或有限载体泄露: {laud['used_arith_carriers']}",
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
            "source_text": source_text,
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

    # 计算各步骤上游开放前提钉扎自由变元，仅将开放前提与目标步骤自身引用的自由变元提升至顶层 shared_ctx
    pinned_vars: dict[str, set[str]] = {}
    for sid in cone_topo:
        if sid in op_to_cp_idx:
            pinned_vars[sid] = set(vars_in(open_premises[sid]["sequent_expr"]))
        else:
            pvs: set[str] = set()
            for uid in step_records[sid]["deps"]:
                if uid in pinned_vars:
                    pvs |= pinned_vars[uid]
            pinned_vars[sid] = pvs

    shared_ctx: dict[str, str] = {}
    for oid in op_to_cp_idx:
        op = open_premises[oid]
        for v in sorted(vars_in(op["sequent_expr"])):
            s = op["ctx_map"][v]
            if shared_ctx.setdefault(v, s) != s:
                return {"compiled": False, "reason": "共享自由变元存在同名异类冲突"}

    target_rec = step_records[target_id]
    target_st = steps_by_id[target_id]
    if target_st.get("source") == "object_proof":
        target_referenced_vars: set[str] = set(target_rec["ctx"].keys())
    else:
        target_referenced_vars = set(vars_in(target_rec["out_exp"]))
        for ie in target_rec["in_exps"]:
            target_referenced_vars |= vars_in(ie)
        if target_rec.get("exp_witness") is not None:
            target_referenced_vars |= vars_in(target_rec["exp_witness"])
        if target_rec.get("exp_schema_pat") is not None:
            target_referenced_vars |= vars_in(target_rec["exp_schema_pat"])
        for da in target_rec.get("exp_def_args") or ():
            target_referenced_vars |= vars_in(da)
        for smap, _ in target_rec.get("port_insts") or ():
            for rhs in smap.values():
                target_referenced_vars |= vars_in(rhs)
        if target_st.get("source") == "standard_sig" and target_st.get("rule") == "forall_intro" and target_rec["up_ids"]:
            target_referenced_vars |= set(step_records[target_rec["up_ids"][0]]["ctx"].keys()) & set(target_rec["ctx"].keys())
    for v, s in target_rec["ctx"].items():
        if v in target_referenced_vars:
            if shared_ctx.setdefault(v, s) != s:
                return {"compiled": False, "reason": "目标语境与开放前提自由变元存在同名异类冲突"}

    for sid in cone_topo:
        rec = step_records[sid]
        for _v, s in rec["ctx"].items():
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
        for smap, _ in rec.get("port_insts") or ():
            for rhs in smap.values():
                _collect_ast(rhs)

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

    def _unpack_and_proof_leaves(term: str, expr: Any) -> list[str]:
        n_leaves = len(_flatten_and_list(expr))
        if n_leaves <= 1:
            return [term]
        leaves: list[str] = []
        cur = term
        for _ in range(n_leaves - 1):
            leaves.append(f"({cur}).1")
            cur = f"({cur}).2"
        leaves.append(cur)
        return leaves

    def _build_conj_proof(terms: list[str]) -> str:
        res = terms[-1]
        for t in reversed(terms[:-1]):
            res = f"(_root_.And.intro {t} {res})"
        return res

    # 收集外部 lean_file 源码片段（直接使用已完成 SHA-256 核验的内存副本，消除二次读盘 TOCTOU，并剥离注释后再滤除头部指令）
    inlined_sources: list[str] = []
    seen_files: set[Path] = set()
    for sid in cone_topo:
        pinfo = step_records[sid].get("_lean_proof_info")
        if isinstance(pinfo, dict) and pinfo.get("kind") == "lean_file":
            lf = pinfo.get("file")
            src_text = pinfo.get("source_text")
            if isinstance(lf, Path) and lf not in seen_files:
                if not isinstance(src_text, str):
                    return {"compiled": False, "reason": f"步骤 {sid!r} 缺少已校验的内存源码副本"}
                seen_files.add(lf)
                no_comments = _strip_lean_comments_only(src_text.replace("\r\n", "\n"))
                src_lines = [
                    ln for ln in no_comments.splitlines()
                    if not re.match(r"^\s*(?:import\s+|set_option\s+autoImplicit\s+false\s*$)", ln)
                ]
                sec_name = f"_SequentInlined_{len(inlined_sources)}"
                inlined_sources.append(f"section {sec_name}\n" + "\n".join(src_lines) + f"\nend {sec_name}")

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
                # uid 的 context 顺序与 fdef["param_vars"] 保持一致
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
        if sid == target_id:
            extra_vars = []
        else:
            extra_vars = [
                v for v in rec["ctx"]
                if not (v in pinned_vars[sid] and shared_ctx.get(v) == rec["ctx"][v])
            ]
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
                    conj_leaves = [
                        leaf
                        for ut, ie in zip(up_terms, rec["in_exps"])
                        for leaf in _unpack_and_proof_leaves(ut, ie)
                    ]
                    body_term = f"(({ad_term}) {_build_conj_proof(conj_leaves)})"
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
                    conj_leaves = [
                        leaf
                        for ut, ie in zip(up_terms, rec["in_exps"])
                        for leaf in _unpack_and_proof_leaves(ut, ie)
                    ]
                    call_parts.append(_build_conj_proof(conj_leaves))
                body_term = "(" + " ".join(call_parts) + ")"
        elif src_kind == "standard_sig":
            rule = str(st.get("rule") or "")
            if rule == "id":
                body_term = up_terms[0]
            elif rule == "and_intro":
                conj_leaves = [
                    leaf
                    for ut, ie in zip(up_terms, rec["in_exps"])
                    for leaf in _unpack_and_proof_leaves(ut, ie)
                ]
                body_term = _build_conj_proof(conj_leaves)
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
                sv_sort = sort_names[rec["eq_sort"]]
                motive_body = _render(pat, {**local_env, sv: sv_b})
                motive_lam = f"(fun ({sv_b} : {sv_sort}) => {motive_body})"
                body_term = f"(@_root_.Eq.subst {sv_sort} {motive_lam} _ _ {up_terms[0]} {up_terms[1]})"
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
        used_cae_consts: set[str] = set()
        du = dag_mod.get("decl_used_constants")
        if isinstance(du, dict):
            for clist in du.values():
                if isinstance(clist, list):
                    for cname in clist:
                        if isinstance(cname, str) and cname.startswith("CaeAxioms."):
                            used_cae_consts.add(cname)
        used_arith = _collect_mod_arith_carriers(dag_mod)
        return {
            "compiled": compiled_ok,
            "module": mod_name,
            "witness_theorem": expected_thm,
            "dag_sha256": digest,
            "audit_error": "" if compiled_ok else str(audit.get("error") or ""),
            "vacuous_decls": list(dag_mod.get("vacuous_decls") or []),
            "unused_premise_decls": list(dag_mod.get("unused_premise_decls") or []),
            "used_cae_constants": sorted(used_cae_consts),
            "used_arith_carriers": used_arith,
        }


def _collect_builtin_lean_hashes(lean_dir: Path | None) -> set[str]:
    hashes: set[str] = set()
    if lean_dir is None or not lean_dir.is_dir():
        return hashes
    for fname in ("CoreSignatures.lean", "GeneratedLexicon.lean", "CaseWitnesses.lean", "KernelAudit.lean"):
        fp = lean_dir / fname
        if core.win_fs_path(fp).is_file():
            try:
                raw_b = core.read_bounded_bytes(fp, 8 * 1024 * 1024)
            except (ValueError, OSError) as exc:
                raise SequentError("INVALID_LEAN_FILE", f"内置 Lean 文件不可安全读取或超过 8 MiB 上限 ({fname}): {exc}") from exc
            hashes.add(hashlib.sha256(raw_b).hexdigest())
    return hashes

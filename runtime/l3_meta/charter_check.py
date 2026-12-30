# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""单向总控程序化核验器（位于 L3，确定性检验 CHARTER.md 规定的八项仓库基本规范，任何下层严禁反向导入）。"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from typing import Any
import unicodedata
from urllib.parse import unquote

sys.dont_write_bytecode = True

from runtime.l0_core import core
from runtime.l2_interop import peer_agent, select_card
from runtime.l3_meta import charter_hygiene, deploy, evolve, render
from runtime.l3_meta.charter_hygiene import (
    ALLOWED_PLUGIN_JSON_KEYS, CLAUDE_ALLOWED_READONLY_TOOLS, CLAUDE_ALLOWED_TOP_KEYS, CLAUDE_REQUIRED_DISALLOWED_TOOLS,
    CLEAN_CARD_FORBIDDEN_CFD_TERMS, CODEX_ALLOWED_TOP_KEYS, CODEX_CLEAN_FORBIDDEN_TRUE_FEATURES, OPENCODE_ALLOWED_TOP_KEYS,
    _ALLOWED_SOURCE_EXTS, _AST_LAYER_RULES, _BUDGETED_EXTS, _EXTENSIONLESS_TEXT_FILES, _H1_CASE_IDS, _HEX_CHARS, _IGNORE_DIRS,
    _IMPORT_FALLBACK_EXCEPTIONS, _LEAN_VERSION_HEADER_RE, _MD_INLINE_OR_CODE_RE, _MD_REF_DEF_RE,
    _POSIX_DOUBLE_QUOTE_INJECTION_PATTERNS, _PRIVACY_PATTERNS, _PRIVACY_TEXT_EXTS, _RETIRED_TOKENS,
    _STAGGERED_C0_BANNED, _SVG_RETIRED_TOKENS, _TEXT_EXTS, _YAML_DQ_ESCAPES, _YAML_PLAIN_FORBIDDEN_INITIAL,
    _check_agents_spec_tool_lists, _check_deployed_markdown_links, _check_docs_links_and_svgs, _check_h1_fixture_cases,
    _check_hook_config, _check_privacy_and_redaction, _check_readonly_cards_contracts, _check_runtime_subpackage_targets,
    _check_terminology_and_retired_residue, _check_version_and_asset_manifest, _collect_md_anchors, _collect_md_anchors_from_text,
    _decode_yaml_double_quoted, _decode_yaml_single_quoted, _extract_sample_hook_command, _extract_skill_frontmatter_description,
    _gfm_heading_slug, _handler_catches_import_error, _has_cli_token, _has_exact_flag_pair, _has_forbidden_yaml_char,
    _imported_modules, _is_exact_lean_436_version, _is_invalid_yaml_scalar, _local_tag_name, _managed_files,
    _parse_agy_tools_flow_list, _split_frontmatter_and_body, _strip_yaml_inline_comment, _unquote_yaml_atom,
    extract_markdown_link_targets, is_in_ignored_dir,
)

EXPECTED_FIVE_CLIENTS: tuple[str, ...] = ("antigravity", "codex", "claude", "dsh", "opencode")
EXPECTED_RENDER_COMBINATIONS = 20

CLIENT_EXCLUSIVE_TOOL_BLEED_RULES: dict[str, tuple[str, ...]] = {
    "antigravity": ("exit_plan_mode", "request_user_input", "spawn_agent", "AskUserQuestion", "subagent_fork"),
    "codex": ("invoke_subagent", "ask_question", "AskUserQuestion", "subagent_fork"),
    "claude": ("invoke_subagent", "ask_question", "request_user_input", "spawn_agent", "subagent_fork"),
    "dsh": ("invoke_subagent", "readonly-clean", "readonly-auditor", "readonly-collaborator", "readonly-reader", "request_user_input", "AskUserQuestion"),
    "opencode": ("invoke_subagent", "request_user_input", "AskUserQuestion", "subagent_fork"),
}


def _has_deployed_dual_import_fallback(tree: ast.Module, *, allow_lib: bool = True) -> bool:
    """仓内导入须在相同作用域内有按语句顺序保持最终有效绑定的同名且同目标部署态回退（含 except ... as name 作用域清理）。"""
    saw_import = False
    stdlib = sys.stdlib_module_names

    def req_bindings(node: ast.AST) -> dict[str, tuple[str, str]]:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            return {}
        out: dict[str, tuple[str, str]] = {}
        for alias in node.names:
            src = (node.module or "") if isinstance(node, ast.ImportFrom) else alias.name
            if not ((isinstance(node, ast.ImportFrom) and node.level > 0) or src == "runtime" or src.startswith("runtime.")):
                continue
            if isinstance(node, ast.Import):
                parts = alias.name.split(".")
                bound = alias.asname or parts[0]
                tgt = (
                    ("mod", parts[2])
                    if (alias.asname and len(parts) == 3 and parts[0] == "runtime" and parts[1] and parts[2] and parts[2] not in stdlib)
                    else ("req_invalid", alias.name)
                )
            else:
                bound = alias.asname or alias.name
                if alias.name == "*":
                    tgt = ("req_invalid", "*")
                elif node.level == 0:
                    parts = src.split(".")
                    if len(parts) == 2 and parts[0] == "runtime" and parts[1] and alias.name not in stdlib:
                        tgt = ("mod", alias.name)
                    elif len(parts) == 3 and parts[0] == "runtime" and parts[1] and parts[2] and parts[2] not in stdlib:
                        tgt = ("sym", f"{parts[2]}.{alias.name}")
                    else:
                        tgt = ("req_invalid", f"{src}.{alias.name}")
                elif (node.level in (1, 2) and not src) or (node.level == 2 and "." not in src):
                    tgt = ("mod", alias.name) if alias.name not in stdlib else ("req_invalid", alias.name)
                elif (node.level == 1 and "." not in src) or (node.level == 2 and src.count(".") == 1):
                    mod = src.rsplit(".", 1)[-1]
                    tgt = ("sym", f"{mod}.{alias.name}") if (mod and mod not in stdlib) else ("req_invalid", src)
                else:
                    tgt = ("req_invalid", f"{node.level}:{src}.{alias.name}")
            out[bound] = ("req_invalid", bound) if (bound in out and out[bound] != tgt) else tgt
        return out

    def fb_stmt(stmt: ast.stmt) -> dict[str, tuple[str, str]] | None:
        if isinstance(stmt, ast.Import):
            out: dict[str, tuple[str, str]] = {}
            for alias in stmt.names:
                nm = alias.name
                bound = alias.asname or nm.split(".", 1)[0]
                if "." not in nm and nm and nm not in stdlib:
                    out[bound] = ("mod", nm)
                elif allow_lib and nm.startswith("_lib.") and nm.count(".") == 1 and alias.asname and (mod := nm.split(".", 1)[1]) and mod not in stdlib:
                    out[bound] = ("mod", mod)
                else:
                    out[bound] = ("fb_invalid", nm)
            return out
        if isinstance(stmt, ast.ImportFrom):
            src = stmt.module or ""
            if any(a.name == "*" for a in stmt.names):
                return {"*": ("fb_invalid", "*")}
            out = {}
            for alias in stmt.names:
                bound = alias.asname or alias.name
                if (stmt.level == 0 and src == "_lib" and allow_lib) or (stmt.level == 1 and not src and allow_lib):
                    out[bound] = ("mod", alias.name) if alias.name not in stdlib else ("fb_invalid", alias.name)
                elif stmt.level == 0 and src and src != "_lib" and "." not in src and src not in stdlib:
                    out[bound] = ("sym", f"{src}.{alias.name}")
                elif allow_lib and stmt.level == 0 and src.startswith("_lib.") and src.count(".") == 1 and (mod := src.split(".", 1)[1]) and mod not in stdlib:
                    out[bound] = ("sym", f"{mod}.{alias.name}")
                else:
                    out[bound] = ("fb_invalid", f"{src}.{alias.name}")
            return out
        return None

    import builtins as _py_builtins
    _EAGER_ITER_CALLS = frozenset({
        "tuple", "list", "set", "frozenset", "dict", "any", "all", "sum", "min", "max", "sorted", "next",
    })

    def _is_eager_iter_call(call_node: ast.Call) -> bool:
        fn = call_node.func
        if isinstance(fn, ast.Name):
            return fn.id in _EAGER_ITER_CALLS
        return (
            isinstance(fn, ast.Attribute)
            and isinstance(fn.value, ast.Name)
            and fn.value.id == "builtins"
            and fn.attr in _EAGER_ITER_CALLS
        )

    def _iter_fn_def_outer_exprs(cur: ast.FunctionDef | ast.AsyncFunctionDef):
        yield from cur.decorator_list
        yield from cur.args.defaults
        yield from (d for d in cur.args.kw_defaults if d is not None)

    def _iter_cls_def_outer_exprs(cur: ast.ClassDef):
        yield from cur.decorator_list
        yield from cur.bases
        yield from (kw.value for kw in cur.keywords)

    def _resolve_builtin_exc(expr: ast.expr) -> type[BaseException] | str:
        fn = expr.func if isinstance(expr, ast.Call) else expr
        name = ""
        if isinstance(fn, ast.Name):
            name = fn.id
        elif isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id == "builtins":
            name = fn.attr
        if name:
            cand = getattr(_py_builtins, name, None)
            if isinstance(cand, type) and issubclass(cand, BaseException):
                return cand
            return name
        return "*"

    _NON_STR_LITS = (ast.Tuple, ast.List, ast.Set, ast.Dict, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.Lambda)
    _NON_SEQ_LITS = (ast.Set, ast.Dict, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.Lambda)

    def _is_definitely_non_exc_instance(e: ast.expr) -> bool:
        if isinstance(e, ast.NamedExpr):
            return _is_definitely_non_exc_instance(e.value)
        if isinstance(e, (ast.Constant, *_NON_STR_LITS, ast.JoinedStr, ast.FormattedValue)):
            return True
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            return True
        if isinstance(e, ast.IfExp):
            return _is_definitely_non_exc_instance(e.body) and _is_definitely_non_exc_instance(e.orelse)
        if isinstance(e, ast.Call):
            c_sp = _resolve_builtin_exc(e.func)
            if isinstance(c_sp, str) and c_sp != "*":
                b_t = getattr(_py_builtins, c_sp, None)
                return isinstance(b_t, type) and not issubclass(b_t, BaseException)
            return False
        c_sp = _resolve_builtin_exc(e)
        return isinstance(c_sp, type) or (isinstance(c_sp, str) and c_sp != "*" and isinstance(getattr(_py_builtins, c_sp, None), type))

    def _check_static_eg_call_error(expr: ast.Call) -> type[BaseException] | None:
        head_spec = _resolve_builtin_exc(expr.func)
        if not (isinstance(head_spec, type) and issubclass(head_spec, BaseExceptionGroup)):
            return None
        has_star = any(isinstance(a, ast.Starred) for a in expr.args)
        if any(kw.arg is not None for kw in expr.keywords) or (not has_star and len(expr.args) != 2):
            return TypeError
        if expr.args and not isinstance((a0 := expr.args[0]), ast.Starred):
            if isinstance(a0, _NON_STR_LITS) or (isinstance(a0, ast.Constant) and not isinstance(a0.value, str)):
                return TypeError
        if not has_star and len(expr.args) == 2:
            a1 = expr.args[1]
            if isinstance(a1, _NON_SEQ_LITS) or (isinstance(a1, ast.Constant) and not isinstance(a1.value, (str, bytes))):
                return TypeError
            if isinstance(a1, ast.Constant) and isinstance(a1.value, (str, bytes)):
                return ValueError
            if isinstance(a1, (ast.List, ast.Tuple)):
                if not a1.elts or any(not isinstance(e, ast.Starred) and _is_definitely_non_exc_instance(e) for e in a1.elts):
                    return ValueError
                if not any(isinstance(e, ast.Starred) for e in a1.elts):
                    leaves = [x for e in a1.elts for sub in (_resolve_raised_item(e),) for x in (sub[1] if sub[0] == "exc_group" else (sub[1],))]
                    if head_spec is ExceptionGroup and any(isinstance(lf, type) and issubclass(lf, BaseException) and not issubclass(lf, Exception) for lf in leaves):
                        return TypeError
        return None

    def _resolve_raised_item(expr: ast.expr) -> tuple[str, Any]:
        if isinstance(expr, ast.Call):
            if (eg_err := _check_static_eg_call_error(expr)) is not None:
                return ("exc", eg_err)
            head_spec = _resolve_builtin_exc(expr.func)
            if isinstance(head_spec, type) and issubclass(head_spec, BaseExceptionGroup):
                if len(expr.args) == 2 and not expr.keywords and isinstance(expr.args[1], (ast.List, ast.Tuple)):
                    seq_node = expr.args[1]
                    if not any(isinstance(e, ast.Starred) for e in seq_node.elts):
                        leaves = [x for e in seq_node.elts for sub in (_resolve_raised_item(e),) for x in (sub[1] if sub[0] == "exc_group" else (sub[1],))]
                        return ("exc_group", tuple(leaves))
                return ("exc", head_spec)
        return ("exc", _resolve_builtin_exc(expr))

    def _is_exc_sub_of(lf: Any, target_cls: type[BaseException]) -> bool:
        if isinstance(lf, type) and issubclass(lf, BaseException):
            return issubclass(lf, target_cls)
        if isinstance(lf, tuple) and len(lf) == 2 and lf[0] == "sub":
            return all(issubclass(b, target_cls) for b in lf[1])
        return False

    def _caught_exc_spec(htype: ast.expr | None) -> Any:
        if htype is None:
            return ("sub", (BaseException,))
        elts = list(htype.elts) if isinstance(htype, ast.Tuple) else [htype]
        bases: list[type[BaseException]] = []
        for elt in elts:
            cs = _resolve_builtin_exc(elt)
            if isinstance(cs, type) and issubclass(cs, BaseException):
                bases.append(cs)
            else:
                return "*"
        return ("sub", tuple(bases)) if bases else "*"

    def _narrow_caught_item(it: tuple[str, Any], htype: ast.expr | None) -> tuple[str, Any]:
        if it[0] != "exc":
            return it
        sp = it[1]
        if sp != "*" and not (isinstance(sp, tuple) and len(sp) == 2 and sp[0] == "sub"):
            return it
        bases = (BaseException,) if sp == "*" else sp[1]
        if htype is None:
            return ("exc", ("sub", bases))
        c_specs = [_resolve_builtin_exc(e) for e in (htype.elts if isinstance(htype, ast.Tuple) else [htype])]
        if not all(isinstance(cs, type) and issubclass(cs, BaseException) for cs in c_specs):
            return ("exc", ("sub", bases)) if sp != "*" else it
        narrowed = [b if issubclass(b, cs) else cs for b in bases for cs in c_specs if issubclass(b, cs) or issubclass(cs, b)]
        return ("exc", ("sub", tuple(dict.fromkeys(narrowed)))) if narrowed else it

    def _sub_match_kind(c_specs: list[Any], bases: tuple[type[BaseException], ...]) -> str:
        if all(any(isinstance(cs, type) and issubclass(cs, BaseException) and issubclass(b, cs) for cs in c_specs) for b in bases):
            return "always"
        for b in bases:
            for cs in c_specs:
                if isinstance(cs, type) and issubclass(cs, BaseException):
                    if issubclass(b, cs) or issubclass(cs, b):
                        return "maybe"
                elif not (isinstance(cs, str) and cs != "*" and isinstance(getattr(_py_builtins, cs, None), type)):
                    return "maybe"
        return "never"

    def _group_outer_exc_spec(leaves: tuple[Any, ...]) -> Any:
        if all(_is_exc_sub_of(lf, Exception) for lf in leaves):
            return ExceptionGroup
        if all(_is_exc_sub_of(lf, BaseException) for lf in leaves):
            return BaseExceptionGroup
        return "*"

    def _has_invalid_star_type(htype: ast.expr | None) -> bool:
        if htype is None:
            return True
        elts = list(htype.elts) if isinstance(htype, ast.Tuple) else [htype]
        for elt in elts:
            c_spec = _resolve_builtin_exc(elt)
            if isinstance(c_spec, type) and issubclass(c_spec, BaseExceptionGroup):
                return True
            if isinstance(c_spec, str) and c_spec != "*":
                b_cand = getattr(_py_builtins, c_spec, None)
                if isinstance(b_cand, type) and not issubclass(b_cand, BaseException):
                    return True
        return False

    def _leaf_star_match_kind(htype: ast.expr | None, leaf_spec: Any) -> str:
        if htype is None:
            return "always"
        elts = list(htype.elts) if isinstance(htype, ast.Tuple) else [htype]
        c_specs = [_resolve_builtin_exc(elt) for elt in elts]
        if any(cs is BaseException for cs in c_specs):
            return "always"
        if isinstance(leaf_spec, tuple) and len(leaf_spec) == 2 and leaf_spec[0] == "sub":
            return _sub_match_kind(c_specs, leaf_spec[1])
        if leaf_spec == "@dynamic_eg":
            if any(isinstance(cs, type) and issubclass(Exception, cs) for cs in c_specs):
                return "always"
            if all(isinstance(cs, type) and issubclass(cs, BaseException) and not issubclass(cs, Exception) for cs in c_specs):
                return "never"
            return "maybe"
        if leaf_spec == "@dynamic_beg":
            return "maybe"
        saw_maybe = False
        for cs in c_specs:
            if isinstance(cs, type) and issubclass(cs, BaseException):
                if isinstance(leaf_spec, type) and issubclass(leaf_spec, BaseException):
                    if issubclass(leaf_spec, cs):
                        return "always"
                else:
                    saw_maybe = True
            elif isinstance(cs, str) and cs != "*":
                if leaf_spec == cs:
                    return "always"
                saw_maybe = True
            else:
                saw_maybe = True
        return "maybe" if saw_maybe else "never"

    def _handler_catch_kind(htype: ast.expr | None, exc_spec: Any) -> str:
        if htype is None:
            return "always"
        elts = list(htype.elts) if isinstance(htype, ast.Tuple) else [htype]
        c_specs = [_resolve_builtin_exc(elt) for elt in elts]
        if any(cs is BaseException for cs in c_specs):
            return "always"
        if isinstance(exc_spec, tuple) and len(exc_spec) == 2 and exc_spec[0] == "sub":
            return _sub_match_kind(c_specs, exc_spec[1])
        saw_maybe = False
        for c_spec in c_specs:
            if isinstance(c_spec, type) and issubclass(c_spec, BaseException):
                if isinstance(exc_spec, type) and issubclass(exc_spec, BaseException):
                    if issubclass(exc_spec, c_spec):
                        return "always"
                else:
                    saw_maybe = True
            elif isinstance(c_spec, str) and c_spec != "*":
                if exc_spec == c_spec:
                    return "always"
                saw_maybe = True
            else:
                saw_maybe = True
        return "maybe" if saw_maybe else "never"

    def _const_truth_value(expr: ast.expr) -> bool | None:
        if isinstance(expr, ast.NamedExpr):
            return _const_truth_value(expr.value)
        if isinstance(expr, ast.Constant):
            return bool(expr.value)
        if isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
            if not expr.elts:
                return False
            if not any(isinstance(e, ast.Starred) for e in expr.elts):
                return True
            return None
        if isinstance(expr, ast.Dict):
            if not expr.keys:
                return False
            if any(k is not None for k in expr.keys):
                return True
            return None
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            sub_v = _const_truth_value(expr.operand)
            return None if sub_v is None else (not sub_v)
        if isinstance(expr, ast.BoolOp):
            is_and = isinstance(expr.op, ast.And)
            all_known = True
            for val_node in expr.values:
                v = _const_truth_value(val_node)
                if v is None:
                    all_known = False
                elif is_and and not v:
                    return False
                elif (not is_and) and v:
                    return True
            return is_and if all_known else None
        return None

    _FALL_TOKS = frozenset({"fall_true", "fall_false"})

    def _can_fall_expr(e_out: set[Any]) -> bool:
        return "fall_true" in e_out or "fall_false" in e_out

    def _strip_fall_expr(e_out: set[Any]) -> set[Any]:
        return e_out - _FALL_TOKS

    def _normal_truth_set(node: ast.AST, *, consume_genexp: bool = False) -> set[Any]:
        if consume_genexp and isinstance(node, ast.Constant):
            if isinstance(node.value, (str, bytes)):
                return {"fall_true"} if node.value else {"fall_false"}
            return {("exc", TypeError)}
        if isinstance(node, ast.expr):
            tv = _const_truth_value(node)
            if tv is True:
                return {"fall_true"}
            if tv is False:
                return {"fall_false"}
        return {"fall_true", "fall_false"}

    def _consumed_comp_outcomes(node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp) -> set[Any]:
        out_c: set[Any] = set()
        can_empty = False
        for gen in node.generators:
            it_out = _expr_outcomes(gen.iter, consume_genexp=True)
            out_c |= _strip_fall_expr(it_out)
            if not _can_fall_expr(it_out):
                return out_c
            if "fall_true" not in it_out:
                return out_c | {"fall_false"}
            if "fall_false" in it_out:
                can_empty = True
            for if_e in gen.ifs:
                if_out = _expr_outcomes(if_e)
                out_c |= _strip_fall_expr(if_out)
                if not _can_fall_expr(if_out):
                    return out_c
                if "fall_true" not in if_out:
                    return out_c | {"fall_false"}
                if "fall_false" in if_out:
                    can_empty = True
        body_exprs = (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,)
        for be in body_exprs:
            be_out = _expr_outcomes(be)
            out_c |= _strip_fall_expr(be_out)
            if not _can_fall_expr(be_out):
                return out_c
        return out_c | ({"fall_true", "fall_false"} if can_empty else {"fall_true"})

    def _expr_outcomes(node: ast.AST, *, consume_genexp: bool = False) -> set[Any]:
        if isinstance(node, ast.NamedExpr):
            return _expr_outcomes(node.value, consume_genexp=consume_genexp)
        if isinstance(node, ast.Lambda):
            out_l: set[Any] = set()
            for d in (*node.args.defaults, *(x for x in node.args.kw_defaults if x is not None)):
                d_out = _expr_outcomes(d)
                out_l |= _strip_fall_expr(d_out)
                if not _can_fall_expr(d_out):
                    return out_l
            return out_l | ({("exc", TypeError)} if consume_genexp else {"fall_true"})
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            op_out = _expr_outcomes(node.operand)
            res_u = _strip_fall_expr(op_out)
            if not _can_fall_expr(op_out):
                return res_u
            if consume_genexp:
                return res_u | {("exc", TypeError)}
            if "fall_true" in op_out:
                res_u.add("fall_false")
            if "fall_false" in op_out:
                res_u.add("fall_true")
            return res_u
        if isinstance(node, ast.BoolOp):
            is_and = isinstance(node.op, ast.And)
            out_b: set[Any] = set()
            can_reach_next = True
            last_idx = len(node.values) - 1
            for idx_b, val_node in enumerate(node.values):
                if not can_reach_next:
                    break
                v_bool = _expr_outcomes(val_node)
                out_b |= _strip_fall_expr(v_bool)
                if is_and:
                    if "fall_false" in v_bool:
                        out_b |= _expr_outcomes(val_node, consume_genexp=True) if consume_genexp else {"fall_false"}
                    if idx_b == last_idx and "fall_true" in v_bool:
                        out_b |= _expr_outcomes(val_node, consume_genexp=True) if consume_genexp else {"fall_true"}
                    can_reach_next = "fall_true" in v_bool
                else:
                    if "fall_true" in v_bool:
                        out_b |= _expr_outcomes(val_node, consume_genexp=True) if consume_genexp else {"fall_true"}
                    if idx_b == last_idx and "fall_false" in v_bool:
                        out_b |= _expr_outcomes(val_node, consume_genexp=True) if consume_genexp else {"fall_false"}
                    can_reach_next = "fall_false" in v_bool
            return out_b
        if isinstance(node, ast.IfExp):
            t_out = _expr_outcomes(node.test)
            res_if = _strip_fall_expr(t_out)
            if "fall_true" in t_out:
                res_if |= _expr_outcomes(node.body, consume_genexp=consume_genexp)
            if "fall_false" in t_out:
                res_if |= _expr_outcomes(node.orelse, consume_genexp=consume_genexp)
            return res_if
        if isinstance(node, ast.GeneratorExp):
            if consume_genexp:
                return _consumed_comp_outcomes(node)
            it0_out = _expr_outcomes(node.generators[0].iter)
            return _strip_fall_expr(it0_out) | ({"fall_true"} if _can_fall_expr(it0_out) else set())
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp)):
            return _consumed_comp_outcomes(node)
        if isinstance(node, ast.Starred):
            st_out = _expr_outcomes(node.value, consume_genexp=True)
            return _strip_fall_expr(st_out) | (_normal_truth_set(node) if _can_fall_expr(st_out) else set())
        if isinstance(node, ast.Call):
            eager_arg = _is_eager_iter_call(node)
            out_call: set[Any] = set()
            f_out = _expr_outcomes(node.func)
            out_call |= _strip_fall_expr(f_out)
            if not _can_fall_expr(f_out):
                return out_call
            for arg in node.args:
                a_out = _expr_outcomes(arg)
                out_call |= _strip_fall_expr(a_out)
                if not _can_fall_expr(a_out):
                    return out_call
            for kw in node.keywords:
                k_out = _expr_outcomes(kw.value)
                out_call |= _strip_fall_expr(k_out)
                if not _can_fall_expr(k_out):
                    return out_call
            if eager_arg and node.args:
                c0_out = _expr_outcomes(node.args[0], consume_genexp=True)
                out_call |= _strip_fall_expr(c0_out)
                if not _can_fall_expr(c0_out):
                    return out_call
            eg_err = _check_static_eg_call_error(node)
            if eg_err is not None:
                return out_call | {("exc", eg_err)}
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id in ("exit", "quit"):
                return out_call | {("exc", SystemExit)}
            if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
                if fn.value.id == "os" and fn.attr == "_exit":
                    return out_call | {"hard_exit"}
                if (fn.value.id == "sys" and fn.attr == "exit") or (
                    fn.value.id == "builtins" and fn.attr in ("exit", "quit")
                ):
                    return out_call | {("exc", SystemExit)}
            return out_call | _normal_truth_set(node, consume_genexp=consume_genexp)
        out: set[Any] = set()
        for ch in ast.iter_child_nodes(node):
            c_out = _expr_outcomes(ch)
            out |= _strip_fall_expr(c_out)
            if not _can_fall_expr(c_out):
                return out
        return out | _normal_truth_set(node, consume_genexp=consume_genexp)

    def _is_irrefutable_pattern(pat: ast.pattern) -> bool:
        if isinstance(pat, ast.MatchAs):
            return pat.pattern is None or _is_irrefutable_pattern(pat.pattern)
        if isinstance(pat, ast.MatchOr):
            return any(_is_irrefutable_pattern(p) for p in pat.patterns)
        return False

    def _eval_expr_seq_as_stmt(exprs: list[ast.expr]) -> tuple[set[Any], bool]:
        acc: set[Any] = set()
        for ex in exprs:
            e_out = _expr_outcomes(ex)
            acc |= _strip_fall_expr(e_out)
            if not _can_fall_expr(e_out):
                return acc, False
        return acc, True

    def _trystar_init_states(item: tuple[str, Any]) -> set[tuple[tuple[Any, ...], tuple[tuple[str, Any], ...], bool, bool]]:
        if item[0] == "exc_group":
            return {(tuple(item[1]), (), False, False)}
        raw_sp = item[1]
        if raw_sp is ExceptionGroup:
            return {(("@dynamic_eg",), (), False, False)}
        if isinstance(raw_sp, type) and issubclass(raw_sp, BaseExceptionGroup):
            return {(("@dynamic_beg",), (), False, False)}
        if raw_sp == "*":
            return {(("*",), (), True, False), (("@dynamic_beg",), (), False, False)}
        return {((raw_sp,), (), True, False)}

    def _apply_finalbody(after_outcomes: set[Any], finalbody: list[ast.stmt], outer_exc: Any) -> set[Any]:
        if not finalbody:
            return after_outcomes
        res_f: set[Any] = set()
        non_exc_outs: set[Any] = set()
        for out_it in after_outcomes:
            if isinstance(out_it, tuple) and len(out_it) == 2 and out_it[0] in ("exc", "exc_group"):
                f_out = _block_outcomes(finalbody, out_it)
                res_f |= (f_out - {"fallthrough"})
                if "fallthrough" in f_out:
                    res_f.add(out_it)
            else:
                non_exc_outs.add(out_it)
        if non_exc_outs:
            f_out = _block_outcomes(finalbody, outer_exc)
            res_f |= (f_out - {"fallthrough"})
            if "fallthrough" in f_out:
                res_f |= non_exc_outs
        return res_f

    def _block_outcomes(stmts: list[ast.stmt], active_exc: Any) -> set[Any]:
        can_fall, out = True, set()
        for s in stmts:
            if not can_fall:
                break
            s_out = _stmt_outcomes(s, active_exc)
            out |= (s_out - {"fallthrough"})
            can_fall = "fallthrough" in s_out
        return (out | {"fallthrough"}) if can_fall else out

    def _stmt_outcomes(stmt: ast.stmt, active_exc: Any) -> set[Any]:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            acc_fn, ok_fn = _eval_expr_seq_as_stmt(list(_iter_fn_def_outer_exprs(stmt)))
            return (acc_fn | {"fallthrough"}) if ok_fn else acc_fn
        if isinstance(stmt, ast.ClassDef):
            acc_cls, ok_cls = _eval_expr_seq_as_stmt(list(_iter_cls_def_outer_exprs(stmt)))
            if not ok_cls:
                return acc_cls
            return acc_cls | _block_outcomes(stmt.body, active_exc)
        if isinstance(stmt, ast.TypeAlias):
            return {"fallthrough"}
        if isinstance(stmt, ast.AnnAssign):
            if stmt.value is not None:
                ann_exprs = [stmt.value, stmt.target]
            elif isinstance(stmt.target, ast.Name):
                return {"fallthrough"}
            else:
                ann_exprs = [ch for ch in ast.iter_child_nodes(stmt.target) if isinstance(ch, ast.expr)]
            acc_ann, ok_ann = _eval_expr_seq_as_stmt(ann_exprs)
            return (acc_ann | {"fallthrough"}) if ok_ann else acc_ann
        if isinstance(stmt, ast.Return):
            return {"hard_exit"}
        if isinstance(stmt, ast.Break):
            return {"break"}
        if isinstance(stmt, ast.Continue):
            return {"continue"}
        if isinstance(stmt, ast.Assert):
            t_out = _expr_outcomes(stmt.test)
            res_a = _strip_fall_expr(t_out)
            if "fall_true" in t_out:
                res_a.add("fallthrough")
            if "fall_false" in t_out:
                if stmt.msg is not None:
                    m_out = _expr_outcomes(stmt.msg)
                    res_a |= _strip_fall_expr(m_out)
                    if _can_fall_expr(m_out):
                        res_a.add(("exc", AssertionError))
                else:
                    res_a.add(("exc", AssertionError))
            return res_a
        if isinstance(stmt, ast.Raise):
            if stmt.exc is not None:
                e_out = _expr_outcomes(stmt.exc)
                pre_r = _strip_fall_expr(e_out)
                if not _can_fall_expr(e_out):
                    return pre_r
                if stmt.cause is not None:
                    c_out = _expr_outcomes(stmt.cause)
                    pre_r |= _strip_fall_expr(c_out)
                    if not _can_fall_expr(c_out):
                        return pre_r
                return pre_r | {_resolve_raised_item(stmt.exc)}
            if active_exc is None:
                return {("exc", RuntimeError)}
            if isinstance(active_exc, tuple) and active_exc and active_exc[0] in ("exc", "exc_group"):
                return {active_exc}
            return {("exc", active_exc or "*")}
        if isinstance(stmt, ast.If):
            e_out = _expr_outcomes(stmt.test)
            res_i = _strip_fall_expr(e_out)
            if "fall_true" in e_out:
                res_i |= _block_outcomes(stmt.body, active_exc)
            if "fall_false" in e_out:
                res_i |= _block_outcomes(stmt.orelse, active_exc)
            return res_i
        if isinstance(stmt, ast.While):
            e_out = _expr_outcomes(stmt.test)
            pre = _strip_fall_expr(e_out)
            if not _can_fall_expr(e_out):
                return pre
            if "fall_true" not in e_out:
                return pre | _block_outcomes(stmt.orelse, active_exc)
            b_out = _block_outcomes(stmt.body, active_exc)
            loop_out = (b_out - {"fallthrough", "continue", "break"}) | ({"fallthrough"} if "break" in b_out else set())
            if "fall_false" not in e_out:
                return pre | loop_out
            return pre | loop_out | _block_outcomes(stmt.orelse, active_exc)
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            e_out = _expr_outcomes(stmt.iter, consume_genexp=True)
            pre = _strip_fall_expr(e_out)
            if not _can_fall_expr(e_out):
                return pre
            if "fall_true" not in e_out:
                return pre | _block_outcomes(stmt.orelse, active_exc)
            b_out = _block_outcomes(stmt.body, active_exc)
            loop_out = (b_out - {"fallthrough", "continue", "break"}) | ({"fallthrough"} if "break" in b_out else set())
            if "fall_false" not in e_out and "fallthrough" not in b_out and "continue" not in b_out:
                return pre | loop_out
            return pre | loop_out | _block_outcomes(stmt.orelse, active_exc)
        if isinstance(stmt, ast.Match):
            s_out = _expr_outcomes(stmt.subject)
            m_out: set[Any] = _strip_fall_expr(s_out)
            if not _can_fall_expr(s_out):
                return m_out
            exhaustive = False
            for case in stmt.cases:
                g_out: set[Any] = {"fall_true"}
                if case.guard is not None:
                    g_out = _expr_outcomes(case.guard)
                    m_out |= _strip_fall_expr(g_out)
                    if not _can_fall_expr(g_out):
                        if _is_irrefutable_pattern(case.pattern):
                            exhaustive = True
                            break
                        continue
                    if "fall_true" not in g_out:
                        continue
                m_out |= _block_outcomes(case.body, active_exc)
                if (case.guard is None or g_out == {"fall_true"}) and _is_irrefutable_pattern(case.pattern):
                    exhaustive = True
                    break
            return m_out if exhaustive else (m_out | {"fallthrough"})
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            pre_w: set[Any] = set()
            for it in stmt.items:
                i_out = _expr_outcomes(it)
                pre_w |= _strip_fall_expr(i_out)
                if not _can_fall_expr(i_out):
                    return pre_w
            return pre_w | _block_outcomes(stmt.body, active_exc)
        if isinstance(stmt, ast.Try):
            b_out = _block_outcomes(stmt.body, active_exc)
            after_h = (_block_outcomes(stmt.orelse, active_exc) if "fallthrough" in b_out else set()) | (b_out & {"hard_exit", "break", "continue"})
            exc_its = {it for it in b_out if isinstance(it, tuple) and len(it) == 2 and it[0] in ("exc", "exc_group")}
            after_h |= _run_try_handlers(exc_its, stmt.handlers)[0]
            return _apply_finalbody(after_h, stmt.finalbody, active_exc)
        if isinstance(stmt, ast.TryStar):
            b_out = _block_outcomes(stmt.body, active_exc)
            after_s = (_block_outcomes(stmt.orelse, active_exc) if "fallthrough" in b_out else set()) | (b_out & {"hard_exit", "break", "continue"})
            exc_its = {it for it in b_out if isinstance(it, tuple) and len(it) == 2 and it[0] in ("exc", "exc_group")}
            after_s |= _run_trystar_handlers(exc_its, stmt.handlers)[0]
            return _apply_finalbody(after_s, stmt.finalbody, active_exc)
        e_stmt = _expr_outcomes(stmt)
        return _strip_fall_expr(e_stmt) | ({"fallthrough"} if _can_fall_expr(e_stmt) else set())

    def _run_try_handlers(
        exc_items: set[Any], handlers: list[ast.ExceptHandler],
    ) -> tuple[set[Any], list[ast.expr], list[tuple[ast.ExceptHandler, Any]]]:
        out_h: set[Any] = set()
        eval_ts: list[ast.expr] = []
        m_runs: list[tuple[ast.ExceptHandler, Any]] = []
        rem = set(exc_items)
        for h in handlers:
            if not rem:
                break
            if h.type is not None:
                eval_ts.append(h.type)
                ht_out = _expr_outcomes(h.type)
                out_h |= _strip_fall_expr(ht_out)
                if not _can_fall_expr(ht_out):
                    rem.clear()
                    break
            next_rem: set[Any] = set()
            for it in rem:
                e_sp = _group_outer_exc_spec(it[1]) if it[0] == "exc_group" else it[1]
                ck = _handler_catch_kind(h.type, e_sp)
                if ck != "never":
                    nar_it = _narrow_caught_item(it, h.type)
                    m_runs.append((h, nar_it))
                    out_h |= _block_outcomes(h.body, nar_it)
                if ck != "always":
                    next_rem.add(it)
            rem = next_rem
        out_h |= rem
        return out_h, eval_ts, m_runs

    def _run_trystar_handlers(
        exc_items: set[Any], handlers: list[ast.ExceptHandler],
    ) -> tuple[set[Any], list[ast.expr], list[tuple[ast.ExceptHandler, tuple[Any, ...]]]]:
        out_s: set[Any] = set()
        eval_ts: list[ast.expr] = []
        m_runs: list[tuple[ast.ExceptHandler, tuple[Any, ...]]] = []
        for item in exc_items:
            states = _trystar_init_states(item)
            for h in handlers:
                if not states:
                    break
                if h.type is not None:
                    if h.type not in eval_ts:
                        eval_ts.append(h.type)
                    ht_out = _expr_outcomes(h.type)
                    out_s |= _strip_fall_expr(ht_out)
                    if not _can_fall_expr(ht_out):
                        states = set()
                        break
                if _has_invalid_star_type(h.type):
                    out_s.add(("exc", TypeError))
                    states = set()
                    break
                next_states: set[tuple[tuple[Any, ...], tuple[tuple[str, Any], ...], bool, bool]] = set()
                for unm, rsd, orig_single, was_split in states:
                    if not unm:
                        next_states.add((unm, rsd, orig_single, was_split))
                        continue
                    kinds = [_leaf_star_match_kind(h.type, lf) for lf in unm]
                    if not any(k == "always" for k in kinds):
                        next_states.add((unm, rsd, orig_single, was_split))
                    if any(k in ("always", "maybe") for k in kinds):
                        m_sub = tuple(ExceptionGroup if lf == "@dynamic_eg" else ("*" if lf == "@dynamic_beg" else lf) for lf, k in zip(unm, kinds) if k in ("always", "maybe"))
                        rem_unm = tuple(
                            lf for lf, k in zip(unm, kinds)
                            if k == "never" or (k == "maybe" and (lf in ("@dynamic_eg", "@dynamic_beg", "*") or (isinstance(lf, tuple) and len(lf) == 2 and lf[0] == "sub")))
                        )
                        if (h, m_sub) not in m_runs:
                            m_runs.append((h, m_sub))
                        h_out = _block_outcomes(h.body, ("exc_group", m_sub))
                        if "hard_exit" in h_out:
                            out_s.add("hard_exit")
                        if "fallthrough" in h_out:
                            next_states.add((rem_unm, rsd, orig_single, True))
                        for h_it in h_out:
                            if isinstance(h_it, tuple) and len(h_it) == 2 and h_it[0] in ("exc", "exc_group"):
                                next_states.add((rem_unm, (*rsd, ("grp", tuple(h_it[1])) if h_it[0] == "exc_group" else ("single", h_it[1])), orig_single, True))
                states = next_states
            for unm, rsd, orig_single, was_split in states:
                pieces: list[tuple[str, Any]] = list(rsd)
                if unm:
                    c_unm = tuple(ExceptionGroup if x == "@dynamic_eg" else ("*" if x == "@dynamic_beg" else x) for x in unm)
                    pieces.append(("single", c_unm[0]) if (orig_single and not was_split and len(c_unm) == 1) else ("grp", c_unm))
                if not pieces:
                    out_s.add("fallthrough")
                elif len(pieces) == 1 and pieces[0][0] == "single":
                    out_s.add(("exc", pieces[0][1]))
                else:
                    out_s.add(("exc_group", tuple(x for pk, pv in pieces for x in (pv if pk == "grp" else (pv,)))))
        return out_s, eval_ts, m_runs

    def _prescan_lexical_scope(
        nodes: list[ast.stmt],
        params: set[str],
        *,
        is_function: bool,
    ) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
        lex_globals: set[str] = set()
        lex_nonlocals: set[str] = set()
        lex_bound: set[str] = set()

        def _lex_walk(cur: ast.AST, *, in_comp: bool = False) -> None:
            if isinstance(cur, ast.Global):
                if not in_comp:
                    lex_globals.update(cur.names)
                return
            if isinstance(cur, ast.Nonlocal):
                if not in_comp:
                    lex_nonlocals.update(cur.names)
                return
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not in_comp:
                    lex_bound.add(cur.name)
                for ex in _iter_fn_def_outer_exprs(cur):
                    _lex_walk(ex, in_comp=in_comp)
                return
            if isinstance(cur, ast.ClassDef):
                if not in_comp:
                    lex_bound.add(cur.name)
                for ex in _iter_cls_def_outer_exprs(cur):
                    _lex_walk(ex, in_comp=in_comp)
                return
            if isinstance(cur, ast.Lambda):
                for d in (*cur.args.defaults, *(x for x in cur.args.kw_defaults if x is not None)):
                    _lex_walk(d, in_comp=in_comp)
                return
            if isinstance(cur, ast.TypeAlias):
                if not in_comp:
                    lex_bound.add(cur.name.id)
                return
            if isinstance(cur, ast.AnnAssign):
                if cur.value is not None:
                    _lex_walk(cur.value, in_comp=in_comp)
                    _lex_walk(cur.target, in_comp=in_comp)
                elif isinstance(cur.target, ast.Name):
                    if not in_comp and is_function and cur.simple:
                        lex_bound.add(cur.target.id)
                else:
                    for ch in ast.iter_child_nodes(cur.target):
                        _lex_walk(ch, in_comp=in_comp)
                return
            if isinstance(cur, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                for idx_g, gen in enumerate(cur.generators):
                    _lex_walk(gen.iter, in_comp=(in_comp or idx_g > 0))
                    for if_e in gen.ifs:
                        _lex_walk(if_e, in_comp=True)
                if isinstance(cur, ast.DictComp):
                    _lex_walk(cur.key, in_comp=True)
                    _lex_walk(cur.value, in_comp=True)
                else:
                    _lex_walk(cur.elt, in_comp=True)
                return
            if isinstance(cur, ast.NamedExpr):
                if isinstance(cur.target, ast.Name):
                    lex_bound.add(cur.target.id)
                _lex_walk(cur.value, in_comp=in_comp)
                return
            if not in_comp:
                if isinstance(cur, ast.Name) and isinstance(cur.ctx, (ast.Store, ast.Del)):
                    lex_bound.add(cur.id)
                elif isinstance(cur, ast.ExceptHandler) and cur.name:
                    lex_bound.add(cur.name)
                elif isinstance(cur, (ast.MatchAs, ast.MatchStar)) and cur.name:
                    lex_bound.add(cur.name)
                elif isinstance(cur, ast.MatchMapping) and cur.rest:
                    lex_bound.add(cur.rest)
                elif isinstance(cur, (ast.Import, ast.ImportFrom)):
                    for a in cur.names:
                        lex_bound.add(a.asname or (a.name.split(".", 1)[0] if isinstance(cur, ast.Import) else a.name))
            for ch in ast.iter_child_nodes(cur):
                _lex_walk(ch, in_comp=in_comp)

        for s_node in nodes:
            _lex_walk(s_node, in_comp=False)
        own_locals = frozenset((params | lex_bound) - lex_globals - lex_nonlocals) if is_function else frozenset()
        return frozenset(lex_globals), frozenset(lex_nonlocals), own_locals

    def _expr_pure_no_implicit_exc(ex: ast.AST) -> bool:
        if isinstance(ex, ast.Constant):
            return True
        if isinstance(ex, ast.Name):
            return isinstance(ex.ctx, (ast.Store, ast.Del)) or isinstance(_resolve_builtin_exc(ex), type)
        if isinstance(ex, (ast.Tuple, ast.List, ast.Set)):
            return (not any(isinstance(e, ast.Starred) for e in ex.elts)) and all(_expr_pure_no_implicit_exc(e) for e in ex.elts)
        if isinstance(ex, ast.Call):
            return (
                isinstance(_resolve_builtin_exc(ex.func), type)
                and not any(isinstance(a, ast.Starred) for a in ex.args)
                and not any(kw.arg is None for kw in ex.keywords)
                and all(_expr_pure_no_implicit_exc(a) for a in ex.args)
                and all(_expr_pure_no_implicit_exc(kw.value) for kw in ex.keywords)
            )
        return False

    def _stmts_may_implicitly_raise(stmts: list[ast.stmt], active_e: Any) -> bool:
        for s_item in stmts:
            if isinstance(s_item, (ast.Pass, ast.Break, ast.Continue, ast.Global, ast.Nonlocal, ast.TypeAlias)):
                pass
            elif isinstance(s_item, ast.AnnAssign):
                if s_item.value is not None:
                    return True
                if not isinstance(s_item.target, ast.Name) and any(
                    isinstance(ch, ast.expr) and not _expr_pure_no_implicit_exc(ch)
                    for ch in ast.iter_child_nodes(s_item.target)
                ):
                    return True
            elif isinstance(s_item, ast.Expr):
                if not _expr_pure_no_implicit_exc(s_item.value):
                    return True
            elif isinstance(s_item, ast.Raise):
                if s_item.exc is not None and (
                    not _expr_pure_no_implicit_exc(s_item.exc)
                    or (s_item.cause is not None and not _expr_pure_no_implicit_exc(s_item.cause))
                ):
                    return True
                break
            elif isinstance(s_item, ast.If):
                if not _expr_pure_no_implicit_exc(s_item.test):
                    return True
                t_o = _expr_outcomes(s_item.test)
                if ("fall_true" in t_o and _stmts_may_implicitly_raise(s_item.body, active_e)) or (
                    "fall_false" in t_o and _stmts_may_implicitly_raise(s_item.orelse, active_e)
                ):
                    return True
            elif isinstance(s_item, (ast.Try, ast.TryStar)):
                if (
                    _stmts_may_implicitly_raise(s_item.body, active_e)
                    or any(h.type is not None and not _expr_pure_no_implicit_exc(h.type) for h in s_item.handlers)
                    or any(_stmts_may_implicitly_raise(h.body, active_e) for h in s_item.handlers)
                    or _stmts_may_implicitly_raise(s_item.orelse, active_e)
                    or _stmts_may_implicitly_raise(s_item.finalbody, active_e)
                ):
                    return True
            else:
                return True
            if "fallthrough" not in _stmt_outcomes(s_item, active_e):
                break
        return False

    def _scan_stmt_rebindings(
        stmt: ast.stmt,
        *,
        scope_kind: str,
        scope_globals: frozenset[str],
        scope_nonlocals: frozenset[str],
        active_exc: Any,
    ) -> tuple[dict[str, tuple[str, str]], set[str]]:
        direct_bad: dict[str, tuple[str, str]] = {}
        closure_bad: set[str] = set()

        def _collect_writes(nodes: list[ast.stmt], *, child_enclosing_locals: frozenset[str], init_exc: Any) -> set[str]:
            written: set[str] = set()

            def _walk_comp(
                comp: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp,
                *,
                in_comp: bool,
                cur_exc: Any,
            ) -> None:
                reachable = True
                for idx_g, gen in enumerate(comp.generators):
                    _walk_node(gen.iter, in_comp=(in_comp or idx_g > 0), consume_genexp=True, cur_exc=cur_exc)
                    it_out = _expr_outcomes(gen.iter, consume_genexp=True)
                    if "fall_true" not in it_out:
                        reachable = False
                        break
                    for if_e in gen.ifs:
                        _walk_node(if_e, in_comp=True, cur_exc=cur_exc)
                        if_out = _expr_outcomes(if_e)
                        if "fall_true" not in if_out:
                            reachable = False
                            break
                    if not reachable:
                        break
                if reachable:
                    if isinstance(comp, ast.DictComp):
                        _walk_node(comp.key, in_comp=True, cur_exc=cur_exc)
                        _walk_node(comp.value, in_comp=True, cur_exc=cur_exc)
                    else:
                        _walk_node(comp.elt, in_comp=True, cur_exc=cur_exc)

            def _walk_seq(stmts: list[ast.stmt], *, in_comp: bool = False, cur_exc: Any = None) -> None:
                for s_n in stmts:
                    _walk_node(s_n, in_comp=in_comp, cur_exc=cur_exc)
                    if "fallthrough" not in _stmt_outcomes(s_n, cur_exc):
                        break

            def _walk_node(cur: ast.AST, *, in_comp: bool = False, consume_genexp: bool = False, cur_exc: Any = None) -> None:
                if isinstance(cur, (ast.Global, ast.Nonlocal)):
                    return
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not in_comp:
                        written.add(cur.name)
                    for ex in _iter_fn_def_outer_exprs(cur):
                        _walk_node(ex, in_comp=in_comp, cur_exc=cur_exc)
                    fn_params = {
                        a.arg
                        for a in (*cur.args.posonlyargs, *cur.args.args, *cur.args.kwonlyargs, cur.args.vararg, cur.args.kwarg)
                        if a is not None
                    }
                    _scan_nested_scope(cur.body, fn_params, parent_enclosing_locals=child_enclosing_locals, is_function=True, init_exc=None)
                    return
                if isinstance(cur, ast.ClassDef):
                    if not in_comp:
                        written.add(cur.name)
                    cls_outer = list(_iter_cls_def_outer_exprs(cur))
                    for ex in cls_outer:
                        _walk_node(ex, in_comp=in_comp, cur_exc=cur_exc)
                    if _eval_expr_seq_as_stmt(cls_outer)[1]:
                        _scan_nested_scope(cur.body, set(), parent_enclosing_locals=child_enclosing_locals, is_function=False, init_exc=cur_exc)
                    return
                if isinstance(cur, ast.Lambda):
                    for d in (*cur.args.defaults, *(x for x in cur.args.kw_defaults if x is not None)):
                        _walk_node(d, in_comp=in_comp, cur_exc=cur_exc)
                    return
                if isinstance(cur, ast.TypeAlias):
                    if not in_comp:
                        written.add(cur.name.id)
                    return
                if isinstance(cur, ast.AnnAssign):
                    if cur.value is not None:
                        _walk_node(cur.value, in_comp=in_comp, cur_exc=cur_exc)
                        _walk_node(cur.target, in_comp=in_comp, cur_exc=cur_exc)
                    elif not isinstance(cur.target, ast.Name):
                        for ch in ast.iter_child_nodes(cur.target):
                            _walk_node(ch, in_comp=in_comp, cur_exc=cur_exc)
                    return
                if isinstance(cur, ast.GeneratorExp):
                    if consume_genexp:
                        _walk_comp(cur, in_comp=in_comp, cur_exc=cur_exc)
                    else:
                        _walk_node(cur.generators[0].iter, in_comp=in_comp, cur_exc=cur_exc)
                    return
                if isinstance(cur, (ast.ListComp, ast.SetComp, ast.DictComp)):
                    _walk_comp(cur, in_comp=in_comp, cur_exc=cur_exc)
                    return
                if isinstance(cur, ast.Starred):
                    _walk_node(cur.value, in_comp=in_comp, consume_genexp=True, cur_exc=cur_exc)
                    return
                if isinstance(cur, ast.Call):
                    eager_arg = _is_eager_iter_call(cur)
                    _walk_node(cur.func, in_comp=in_comp, cur_exc=cur_exc)
                    if not _can_fall_expr(_expr_outcomes(cur.func)):
                        return
                    for arg in cur.args:
                        _walk_node(arg, in_comp=in_comp, cur_exc=cur_exc)
                        if not _can_fall_expr(_expr_outcomes(arg)):
                            return
                    for kw in cur.keywords:
                        _walk_node(kw.value, in_comp=in_comp, cur_exc=cur_exc)
                        if not _can_fall_expr(_expr_outcomes(kw.value)):
                            return
                    if eager_arg and cur.args:
                        _walk_node(cur.args[0], in_comp=in_comp, consume_genexp=True, cur_exc=cur_exc)
                    return
                if isinstance(cur, ast.BoolOp):
                    is_and = isinstance(cur.op, ast.And)
                    can_reach = True
                    last_idx = len(cur.values) - 1
                    for idx_b, val_node in enumerate(cur.values):
                        if not can_reach:
                            break
                        _walk_node(val_node, in_comp=in_comp, cur_exc=cur_exc)
                        v_bool = _expr_outcomes(val_node)
                        if consume_genexp:
                            selected = (
                                ("fall_false" in v_bool or (idx_b == last_idx and "fall_true" in v_bool))
                                if is_and
                                else ("fall_true" in v_bool or (idx_b == last_idx and "fall_false" in v_bool))
                            )
                            if selected:
                                _walk_node(val_node, in_comp=in_comp, consume_genexp=True, cur_exc=cur_exc)
                        can_reach = ("fall_true" in v_bool) if is_and else ("fall_false" in v_bool)
                    return
                if isinstance(cur, (ast.If, ast.IfExp)):
                    _walk_node(cur.test, in_comp=in_comp, cur_exc=cur_exc)
                    t_out = _expr_outcomes(cur.test)
                    if "fall_true" in t_out:
                        if isinstance(cur.body, list):
                            _walk_seq(cur.body, in_comp=in_comp, cur_exc=cur_exc)
                        else:
                            _walk_node(cur.body, in_comp=in_comp, consume_genexp=consume_genexp, cur_exc=cur_exc)
                    if "fall_false" in t_out:
                        if isinstance(cur.orelse, list):
                            _walk_seq(cur.orelse, in_comp=in_comp, cur_exc=cur_exc)
                        else:
                            _walk_node(cur.orelse, in_comp=in_comp, consume_genexp=consume_genexp, cur_exc=cur_exc)
                    return
                if isinstance(cur, ast.While):
                    _walk_node(cur.test, in_comp=in_comp, cur_exc=cur_exc)
                    t_out = _expr_outcomes(cur.test)
                    if "fall_true" in t_out:
                        _walk_seq(cur.body, in_comp=in_comp, cur_exc=cur_exc)
                    if "fall_false" in t_out:
                        _walk_seq(cur.orelse, in_comp=in_comp, cur_exc=cur_exc)
                    return
                if isinstance(cur, (ast.For, ast.AsyncFor)):
                    _walk_node(cur.iter, in_comp=in_comp, consume_genexp=True, cur_exc=cur_exc)
                    it_out = _expr_outcomes(cur.iter, consume_genexp=True)
                    if not _can_fall_expr(it_out):
                        return
                    reach_else = "fall_false" in it_out
                    if "fall_true" in it_out:
                        _walk_node(cur.target, in_comp=in_comp, cur_exc=cur_exc)
                        _walk_seq(cur.body, in_comp=in_comp, cur_exc=cur_exc)
                        b_for = _block_outcomes(cur.body, cur_exc)
                        if "fallthrough" in b_for or "continue" in b_for:
                            reach_else = True
                    if reach_else:
                        _walk_seq(cur.orelse, in_comp=in_comp, cur_exc=cur_exc)
                    return
                if isinstance(cur, (ast.Try, ast.TryStar)):
                    _walk_seq(cur.body, in_comp=in_comp, cur_exc=cur_exc)
                    b_try = _block_outcomes(cur.body, cur_exc)
                    if "fallthrough" in b_try:
                        _walk_seq(cur.orelse, in_comp=in_comp, cur_exc=cur_exc)
                    exc_its = {it for it in b_try if isinstance(it, tuple) and len(it) == 2 and it[0] in ("exc", "exc_group")}
                    if _stmts_may_implicitly_raise(cur.body, cur_exc):
                        exc_its.add(("exc", "*"))
                    is_star = isinstance(cur, ast.TryStar)
                    h_outs, eval_ts, m_runs = (_run_trystar_handlers if is_star else _run_try_handlers)(exc_its, cur.handlers)
                    for ht in eval_ts:
                        _walk_node(ht, in_comp=in_comp, cur_exc=cur_exc)
                    for h_m, m_payload in m_runs:
                        if h_m.name and not in_comp:
                            written.add(h_m.name)
                        _walk_seq(h_m.body, in_comp=in_comp, cur_exc=(("exc_group", m_payload) if is_star else m_payload))
                    if cur.finalbody:
                        else_outs = _block_outcomes(cur.orelse, cur_exc) if "fallthrough" in b_try else set()
                        if "fallthrough" in b_try and _stmts_may_implicitly_raise(cur.orelse, cur_exc):
                            else_outs = else_outs | {("exc", "*")}
                        after_outs = else_outs | (b_try & {"hard_exit", "break", "continue"}) | h_outs
                        if any(_stmts_may_implicitly_raise(h_m.body, ("exc_group", m_p) if is_star else m_p) for h_m, m_p in m_runs):
                            after_outs = after_outs | {("exc", "*")}
                        fin_ctxs = {it for it in after_outs if isinstance(it, tuple) and len(it) == 2 and it[0] in ("exc", "exc_group")}
                        if not fin_ctxs or any(not (isinstance(it, tuple) and len(it) == 2 and it[0] in ("exc", "exc_group")) for it in after_outs):
                            fin_ctxs.add(cur_exc)
                        for f_ctx in fin_ctxs:
                            _walk_seq(cur.finalbody, in_comp=in_comp, cur_exc=f_ctx)
                    return
                if isinstance(cur, ast.NamedExpr):
                    _walk_node(cur.value, in_comp=in_comp, cur_exc=cur_exc)
                    if _can_fall_expr(_expr_outcomes(cur.value)) and isinstance(cur.target, ast.Name):
                        written.add(cur.target.id)
                        if consume_genexp:
                            _walk_node(cur.value, in_comp=in_comp, consume_genexp=True, cur_exc=cur_exc)
                    return
                if not in_comp:
                    if isinstance(cur, ast.Name) and isinstance(cur.ctx, (ast.Store, ast.Del)):
                        written.add(cur.id)
                    elif isinstance(cur, ast.ExceptHandler) and cur.name:
                        written.add(cur.name)
                    elif isinstance(cur, (ast.MatchAs, ast.MatchStar)) and cur.name:
                        written.add(cur.name)
                    elif isinstance(cur, ast.MatchMapping) and cur.rest:
                        written.add(cur.rest)
                    elif isinstance(cur, (ast.Import, ast.ImportFrom)):
                        for a in cur.names:
                            written.add(a.asname or (a.name.split(".", 1)[0] if isinstance(cur, ast.Import) else a.name))
                for ch in ast.iter_child_nodes(cur):
                    _walk_node(ch, in_comp=in_comp, cur_exc=cur_exc)

            _walk_seq(nodes, in_comp=False, cur_exc=init_exc)
            return written

        def _scan_nested_scope(
            nodes: list[ast.stmt],
            params: set[str],
            *,
            parent_enclosing_locals: frozenset[str],
            is_function: bool,
            init_exc: Any,
        ) -> None:
            lex_globals, lex_nonlocals, own_locals = _prescan_lexical_scope(nodes, params, is_function=is_function)
            written_names = _collect_writes(nodes, child_enclosing_locals=(parent_enclosing_locals | own_locals), init_exc=init_exc)
            for nm in (written_names & lex_globals):
                if scope_kind == "module" or nm in scope_globals:
                    closure_bad.add(nm)
            for nm in ((written_names & lex_nonlocals) - parent_enclosing_locals):
                if (scope_kind == "function" or nm in scope_nonlocals) and nm not in scope_globals:
                    closure_bad.add(nm)

        for nm in _collect_writes([stmt], child_enclosing_locals=frozenset(), init_exc=active_exc):
            direct_bad[nm] = ("fb_invalid", "")
        for nm in closure_bad:
            direct_bad[nm] = ("fb_invalid", "")
        return direct_bad, closure_bad

    def _terminates_fallback(stmt: ast.stmt, active_exc: Any = ModuleNotFoundError) -> bool:
        return "fallthrough" not in _stmt_outcomes(stmt, active_exc)

    def build_fb(
        handler: ast.ExceptHandler,
        *,
        scope_kind: str,
        scope_globals: frozenset[str],
        scope_nonlocals: frozenset[str],
        is_star: bool = False,
    ) -> dict[str, tuple[str, str]]:
        avail: dict[str, tuple[str, str]] = {}
        closure_poisoned: set[str] = set()
        c_sp = _caught_exc_spec(handler.type)
        h_exc: Any = ("exc_group", (c_sp,)) if is_star else ("exc", c_sp)
        term_exc: Any = ("exc_group", (ModuleNotFoundError,)) if is_star else ("exc", ModuleNotFoundError)
        for stmt in handler.body:
            if _terminates_fallback(stmt, term_exc):
                return {}
            imp_upd = fb_stmt(stmt)
            if imp_upd is not None:
                avail = {k: ("fb_invalid", "") for k in avail} if "*" in imp_upd else (avail | imp_upd)
            else:
                upd, c_bad = _scan_stmt_rebindings(
                    stmt,
                    scope_kind=scope_kind,
                    scope_globals=scope_globals,
                    scope_nonlocals=scope_nonlocals,
                    active_exc=h_exc,
                )
                avail = avail | upd
                closure_poisoned.update(c_bad)
        for nm in closure_poisoned:
            avail[nm] = ("fb_invalid", "")
        if handler.name:
            # Python 离开 except Exc as name: 作用域时会自动执行 del name，同名回退绑定在后续作用域失效
            avail[handler.name] = ("fb_invalid", "")
        return avail

    def walk(
        node: ast.AST,
        fallback: dict[str, tuple[str, str]],
        scope_kind: str = "module",
        scope_globals: frozenset[str] = frozenset(),
        scope_nonlocals: frozenset[str] = frozenset(),
    ) -> bool:
        nonlocal saw_import
        required = req_bindings(node)
        if required:
            saw_import = True
            return all(fallback.get(b) == tgt for b, tgt in required.items())
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn_globs, fn_nonlocals, _ = _prescan_lexical_scope(node.body, set(), is_function=True)
            return all(walk(child, {}, "function", fn_globs, fn_nonlocals) for child in ast.iter_child_nodes(node))
        if isinstance(node, ast.ClassDef):
            cls_globs, cls_nonlocals, _ = _prescan_lexical_scope(node.body, set(), is_function=False)
            return all(walk(child, {}, "class", cls_globs, cls_nonlocals) for child in ast.iter_child_nodes(node))
        if isinstance(node, (ast.Try, ast.TryStar)):
            handler = next((h for h in node.handlers if _handler_catches_import_error(h)), None)
            available = (
                build_fb(
                    handler,
                    scope_kind=scope_kind,
                    scope_globals=scope_globals,
                    scope_nonlocals=scope_nonlocals,
                    is_star=isinstance(node, ast.TryStar),
                )
                if handler
                else fallback
            )
            return (
                all(walk(stmt, available, scope_kind, scope_globals, scope_nonlocals) for stmt in node.body)
                and all(walk(stmt, fallback, scope_kind, scope_globals, scope_nonlocals) for stmt in (*node.handlers, *node.orelse, *node.finalbody))
            )
        return all(walk(child, fallback, scope_kind, scope_globals, scope_nonlocals) for child in ast.iter_child_nodes(node))

    return walk(tree, {}) and saw_import


_has_valid_dual_entry_fallback = _has_deployed_dual_import_fallback


def _check_one_way_ast_layers(repo: Path) -> dict[str, Any]:
    """通过 AST 静态解析校验 `runtime/` 六个子包的集合严格相等、平铺结构、纯标准库约束与单向依赖边界。"""
    issues: list[str] = []
    stem_layers: dict[str, set[str]] = {}
    stdlib_names = sys.stdlib_module_names
    rt_root = repo / "runtime"
    expected_runtime_dirs = set(_AST_LAYER_RULES)
    if not rt_root.is_dir():
        issues.append("缺少运行期根目录: runtime/")
    else:
        actual_runtime_dirs = {
            p.name for p in rt_root.iterdir() if p.is_dir() and p.name != "__pycache__"
        }
        if actual_runtime_dirs != expected_runtime_dirs:
            extra_rt = sorted(actual_runtime_dirs - expected_runtime_dirs)
            missing_rt = sorted(expected_runtime_dirs - actual_runtime_dirs)
            issues.append(
                f"runtime/* 子目录集合须严格等于已登记的 6 个平铺子包（未登记子包: {extra_rt}，缺失子包: {missing_rt}）"
            )
    for layer in _AST_LAYER_RULES:
        ldir = repo / "runtime" / layer
        if ldir.is_dir():
            for sub in sorted(ldir.iterdir()):
                if sub.is_dir() and sub.name != "__pycache__":
                    issues.append(f"runtime/{layer}/ 必须保持平铺结构，禁止嵌套子目录: {sub.relative_to(repo).as_posix()}")
            for pf in ldir.rglob("*.py"):
                if "__pycache__" not in pf.relative_to(repo).parts:
                    stem_layers.setdefault(pf.stem, set()).add(f"runtime.{layer}")
    for stem, owners in sorted(stem_layers.items()):
        if stem == "__init__":
            continue
        if len(owners) > 1:
            issues.append(f"runtime/* 存在跨层同名模块词干冲突 ({stem}): {sorted(owners)}")
    runtime_allowed_tops = set(stem_layers) | {"runtime", "_lib"}
    general_allowed_tops = runtime_allowed_tops | {"install", "tests"}

    def _check_stdlib_only(py_file: Path, imports: set[str], *, allow_top_entries: bool = False) -> None:
        rel = py_file.relative_to(repo).as_posix()
        allowed_tops = general_allowed_tops if allow_top_entries else runtime_allowed_tops
        for imp in sorted(imports):
            if imp == "<invalid_relative_import>":
                issues.append(f"{rel} 存在越界相对导入")
                continue
            top = imp.split(".", 1)[0]
            if top not in stdlib_names and top not in allowed_tops:
                issues.append(f"{rel} 存在非标准库或越层顶层导入: {imp}")

    def _safe_parse_ast(path: Path) -> ast.Module | None:
        rel_p = path.relative_to(repo).as_posix()
        try:
            return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        except UnicodeDecodeError as exc:
            issues.append(f"{rel_p} UTF-8 解码失败: {exc}")
            return None
        except SyntaxError as exc:
            issues.append(f"{rel_p} Python 语法错误 (line {exc.lineno}): {exc.msg}")
            return None

    def checked_imports(path: Path) -> tuple[ast.Module | None, set[str]]:
        tree = _safe_parse_ast(path)
        if tree is None:
            return None, set()
        if path.name != "__init__.py" and not any(
            isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant) and stmt.value.value is True
            and any(ast.unparse(target) == "sys.dont_write_bytecode" for target in stmt.targets)
            for stmt in tree.body
        ):
            issues.append(f"{path.relative_to(repo).as_posix()} 缺少字节码禁写防护 (sys.dont_write_bytecode = True)")
        return tree, _imported_modules(path, repo, tree)

    checked_files: set[Path] = set()
    flat_deployed_layers = frozenset({"l1_continuity", "history", "l2_interop", "axioms"})
    for layer, allowed in _AST_LAYER_RULES.items():
        ldir = repo / "runtime" / layer
        if not ldir.is_dir():
            issues.append(f"缺少层目录: runtime/{layer}")
            continue
        for pf in sorted(ldir.rglob("*.py")):
            if "__pycache__" in pf.relative_to(repo).parts:
                continue
            checked_files.add(pf.resolve())
            rel = pf.relative_to(repo).as_posix()
            if pf.name != "__init__.py" and pf.stem in stdlib_names:
                issues.append(f"{rel} 模块词干与 Python 标准库同名，平铺部署会遮蔽标准库: {pf.stem}")
            tree, imports = checked_imports(pf)
            if tree is None:
                continue
            _check_stdlib_only(pf, imports, allow_top_entries=False)
            _check_runtime_subpackage_targets(rel, pf, repo, tree, stem_layers, issues)
            if (
                layer in flat_deployed_layers
                and pf.name != "__init__.py"
                and any(imp == "runtime" or imp.startswith("runtime.") for imp in imports)
                and not _has_deployed_dual_import_fallback(tree, allow_lib=(layer == "l1_continuity"))
            ):
                issues.append(f"{rel} 包含仓内 runtime.* 导入但缺少部署态 except ImportError 或 ModuleNotFoundError 回退分支")
            for imp in sorted(imports):
                if imp == "isolated" or imp.startswith("isolated."):
                    issues.append(f"{rel} 禁止导入 isolated: {imp}")
                if imp == "runtime.numerical" or imp.startswith("runtime.numerical."):
                    issues.append(f"{rel} 违反单向依赖导入已退役模块 {imp}")
                if imp == "install" or imp.startswith("install."):
                    issues.append(f"{rel} 禁止反向导入顶层入口 {imp}")
                if imp == "_lib" or imp.startswith("_lib."):
                    if layer != "l1_continuity":
                        issues.append(f"{rel} 部署态仅同目录平铺打包，不存在 _lib 子包，禁止导入 {imp}")
                    if imp.startswith("_lib."):
                        sub_mod = imp.split(".", 2)[1]
                        if sub_mod in stem_layers and not (stem_layers[sub_mod] & allowed):
                            issues.append(f"{rel} 违反单向依赖经 _lib 导入跨层模块 {imp}")
                        elif sub_mod != "__init__" and stem_layers and sub_mod not in stem_layers:
                            issues.append(f"{rel} 经 _lib 导入未登记模块 {imp}")
                    continue
                if imp == "runtime" or imp.startswith("runtime."):
                    parts = imp.split(".")
                    pkg = ".".join(parts[:2]) if len(parts) >= 2 else imp
                    if pkg != "runtime" and pkg not in allowed:
                        issues.append(f"{rel} 违反单向依赖导入 {imp}")
                else:
                    top = imp.split(".", 1)[0]
                    if top not in stdlib_names and top in stem_layers and not (stem_layers[top] & allowed):
                        issues.append(f"{rel} 违反单向依赖裸导入跨层模块 {imp}")

    inst_file = repo / "install.py"
    if inst_file.is_file():
        checked_files.add(inst_file.resolve())
        inst_tree, inst_imports = checked_imports(inst_file)
        if inst_tree is not None:
            _check_stdlib_only(inst_file, inst_imports, allow_top_entries=True)
            _check_runtime_subpackage_targets("install.py", inst_file, repo, inst_tree, stem_layers, issues)
            research_pkgs = {"runtime.axioms"}
            for imp in sorted(inst_imports):
                if (
                    imp == "isolated"
                    or imp.startswith("isolated.")
                    or imp.startswith("runtime.axioms")
                    or imp == "runtime.numerical"
                    or imp.startswith("runtime.numerical.")
                ):
                    issues.append(f"install.py 禁止直接导入 {imp}")
                top = imp.split(".", 1)[0]
                if top not in stdlib_names and stem_layers.get(top) and (stem_layers[top] <= research_pkgs):
                    issues.append(f"install.py 禁止裸导入形式核验模块 {imp}")

    for pf in sorted(repo.rglob("*.py")):
        if not pf.is_file():
            continue
        if is_in_ignored_dir(pf.relative_to(repo).parts, _IGNORE_DIRS):
            continue
        if pf.resolve() in checked_files:
            continue
        if pf.is_relative_to(rt_root):
            other_tree, other_imports = checked_imports(pf)
            if other_tree is None:
                continue
        else:
            other_tree = _safe_parse_ast(pf)
            if other_tree is None:
                continue
            other_imports = _imported_modules(pf, repo, other_tree)
        _check_stdlib_only(pf, other_imports, allow_top_entries=True)
        rel_other = pf.relative_to(repo).as_posix()
        for imp in sorted(other_imports):
            if imp == "runtime.numerical" or imp.startswith("runtime.numerical."):
                issues.append(f"{rel_other} 禁止导入已退役模块 {imp}")

    pycache_parent_ignore = _IGNORE_DIRS - {"__pycache__"}
    caches = sorted(
        p.relative_to(repo).as_posix()
        for p in repo.rglob("__pycache__")
        if not is_in_ignored_dir(p.relative_to(repo).parts, pycache_parent_ignore)
    )
    if caches:
        issues.append(f"仓库残留 __pycache__: {caches[:5]}")
    return {"ok": not issues, "issues": issues}


def _check_rendered_client_platform_matrix(repo: Path) -> list[str]:
    """在洁净临时目标根中校验 5 客户端 × 2 平台 × 2 模式（固定 20 组合）的全部渲染产物与字节预算。"""
    issues: list[str] = _check_agents_spec_tool_lists(repo)
    if tuple(deploy.ALL_CLIENTS) != EXPECTED_FIVE_CLIENTS:
        issues.append(f"deploy.ALL_CLIENTS 必须严格等于固定五端集合: actual={deploy.ALL_CLIENTS}")
    rel_script_re = re.compile(r"(?<![/\w.-])(?:skills/cae-(?:interop|history|axioms)|scripts/cae_axioms\.py)")
    slash_cmd_re = re.compile(
        r"(?<![A-Za-z0-9_.:/-])/(?:plan|grill-me|goal|boost|teamwork|swarm|browser|schedule|compact|review|code-review|clean-review|peer-card|self-check|agents|hooks|skills|run-workflow|cae-[a-z-]+)\b"
    )
    no_hook_forbidden_tokens = (
        "hooks.json",
        "PreInvocation",
        "SessionStart",
        "UserPromptSubmit",
        "PostCompact",
        "`Stop`",
    )
    host_path_leak_tokens = ("C:\\Users\\", "C:/Users/", "/Users/", "/home/")

    def scripts(layer: str) -> set[str]:
        return {f.name for f in deploy.iter_flat_layer_scripts(repo, f"runtime/{layer}")}

    bundled = {
        "skills/cae-interop/scripts/": scripts("l2_interop") | {"core.py"},
        "skills/cae-history/scripts/": scripts("history") | {"core.py"},
    }
    ax_scripts = scripts("axioms") | {"core.py"}
    hooks = scripts("l1_continuity")
    if "uguard_hook.py" not in hooks or "cae_axioms.py" not in ax_scripts:
        issues.append("源码缺少 uguard_hook.py 或 cae_axioms.py 入口")
    hook_lib = (hooks - {"uguard_hook.py"}) | {"__init__.py", "core.py"}
    has_l2_fixture = (repo / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json").is_file()

    evaluated_combos = 0
    matrix_uid = os.urandom(8).hex()
    for clean_win, clean_posix in ((Path(f"D:/__ug_clean_matrix_{matrix_uid}__"), Path(f"/opt/__ug_clean_matrix_{matrix_uid}__")),):
        for runtime_only in (False, True):
            mode_tag = "runtime_only" if runtime_only else "full"
            for plat in ("windows", "posix"):
                py_sim = (
                    "D:/Program Files/Python 3.14/python.exe"
                    if plat == "windows"
                    else "/opt/python 3.14/bin/python3.14"
                )
                base = (clean_win if plat == "windows" else clean_posix) / f"matrix_{plat}_{mode_tag}"
                sim_targets = deploy.ClientTargets(
                    antigravity=base / "agy" / "plugins" / "user-guard",
                    codex=base / "codex",
                    claude=base / "claude",
                    dsh=base / "dsh",
                    opencode=base / "opencode",
                )
                try:
                    plan = deploy.build_install_plan(
                        repo,
                        sim_targets,
                        clients=list(EXPECTED_FIVE_CLIENTS),
                        python_exe=py_sim,
                        runtime_only=runtime_only,
                        no_zotero=True,
                        target_platform=plat,
                    )
                except Exception as exc:
                    issues.append(f"多端配置渲染失败 (platform={plat}, mode={mode_tag}): {exc}")
                    continue

                agy_host_cfg_dir = sim_targets.antigravity.parent.parent
                for untouched_name in ("config.json", "mcp_config.json"):
                    if (agy_host_cfg_dir / untouched_name) in plan.writes:
                        issues.append(f"Antigravity 安装计划禁止写入宿主配置文件 {untouched_name} ({plat}/{mode_tag})")

                for client in EXPECTED_FIVE_CLIENTS:
                    evaluated_combos += 1
                    croot = getattr(sim_targets, client)
                    cfiles = {
                        p.relative_to(croot).as_posix(): raw
                        for p, raw in plan.writes.items()
                        if p.is_relative_to(croot)
                    }
                    if not cfiles:
                        issues.append(f"渲染产物为空: {client}/{plat}/{mode_tag}")
                        continue

                    tag = f"{client}/{plat}/{mode_tag}"
                    rules_rel = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(client, "AGENTS.md")
                    required_rels = [
                        rules_rel, "skills/cae-interop/SKILL.md", "skills/cae-interop/fleet_profile.json",
                        "skills/cae-history/SKILL.md",
                    ]
                    if has_l2_fixture:
                        required_rels.append("skills/cae-interop/fixtures/stream_and_r6_attacks.json")
                    expected = bundled.copy()
                    if not runtime_only:
                        expected["skills/cae-axioms/scripts/"] = ax_scripts
                        required_rels.extend([
                            "skills/cae-writing/SKILL.md", "skills/cae-writing/references/prose-baseline.md",
                            "skills/cae-numerical/SKILL.md", "skills/cae-numerical/references/verification-baseline.md",
                            "skills/cae-axioms/SKILL.md", "skills/cae-axioms/lean/KernelMetaAudit.lean",
                            "skills/cae-axioms/references/formal-audit-spec.md",
                        ])
                    else:
                        leaked_research = [
                            rel for rel in cfiles
                            if rel.startswith(("skills/cae-writing/", "skills/cae-numerical/", "skills/cae-axioms/"))
                        ]
                        if leaked_research:
                            issues.append(f"--runtime-only 禁止分发科研技能文件 ({tag}): {leaked_research[:5]}")
                    if client in ("antigravity", "codex", "claude"):
                        expected["hooks/_lib/"] = hook_lib
                        required_rels += ["hooks/uguard_hook.py", "settings.json" if client == "claude" else "hooks.json"]
                        if client != "claude":
                            required_rels.append("plugin.json" if client == "antigravity" else "config.toml")
                    elif client == "opencode":
                        required_rels += ["opencode.json", render.OPENCODE_OWNERSHIP_FILE, "agents/readonly-clean.md"]

                    for prefix, names in expected.items():
                        actual = {p[len(prefix):] for p in cfiles if p.startswith(prefix) and p.endswith(".py")}
                        if actual != names:
                            issues.append(f"{tag}/{prefix} 缺少 {sorted(names - actual)}，多出 {sorted(actual - names)}")
                    for req_rel in required_rels:
                        if req_rel not in cfiles:
                            issues.append(f"渲染产物缺少必需文件 ({tag}): {req_rel}")

                    if "hooks/_lib/handoff.py" in cfiles:
                        issues.append(f"禁止分发已退役的阻断续接脚本 hooks/_lib/handoff.py ({tag})")

                    leaked_retired = [
                        rel for rel in cfiles
                        if rel.startswith(("commands/", "skills/self-check/", "skills/cae-numerical/scripts/"))
                        or rel in (
                            "skills/cae-interop/references/author-inquiry-checklist.md",
                            "skills/cae-numerical/references/vv-reference-and-premises.md",
                        )
                    ]
                    if leaked_retired:
                        issues.append(
                            f"{tag} 禁止分发已退役的命令、self-check、数值脚本或旧手册文件: {sorted(leaked_retired)[:5]}"
                        )

                    if rules_rel in cfiles and len(cfiles[rules_rel]) > 2560:
                        issues.append(
                            f"常驻全局规则超出 2560 字节预算 ({tag}/{rules_rel}): {len(cfiles[rules_rel])} B"
                        )

                    if client == "dsh":
                        bad_dsh = [rel for rel in cfiles if rel == "hooks.json" or rel.startswith(("hooks/", "agents/", "commands/"))]
                        if bad_dsh:
                            issues.append(f"DSH 禁止分发外部钩子、代理卡片或命令模板 ({plat}/{mode_tag}): {bad_dsh[:5]}")
                    else:
                        if client == "opencode":
                            bad_oc = [rel for rel in cfiles if rel in ("hooks.json", "settings.json") or rel.startswith("hooks/")]
                            if bad_oc:
                                issues.append(f"OpenCode 禁止分发外部钩子文件 ({plat}/{mode_tag}): {bad_oc[:5]}")
                            try:
                                oc_obj = render._read_opencode_config(cfiles["opencode.json"].decode("utf-8"))
                                oc_exp = oc_obj.get("experimental") if isinstance(oc_obj.get("experimental"), dict) else {}
                                if oc_exp.get("subagent_depth") != 1 or "-opencode.provider.openai-context-caps" not in (oc_obj.get("plugins") or []):
                                    issues.append(f"OpenCode opencode.json 缺少受管基线字段 ({plat}/{mode_tag})")
                            except (KeyError, ValueError) as exc:
                                issues.append(f"OpenCode opencode.json 校验失败 ({plat}/{mode_tag}): {exc}")
                            try:
                                own_raw = cfiles[render.OPENCODE_OWNERSHIP_FILE].decode("utf-8")
                                own_obj = render.parse_opencode_ownership(own_raw)
                                if (
                                    not isinstance(own_obj, dict)
                                    or own_obj.get("created_file") is not True
                                    or not own_obj.get("added_plugin")
                                    or not own_obj.get("added_paths")
                                ):
                                    issues.append(f"OpenCode {render.OPENCODE_OWNERSHIP_FILE} 归属清单内容异常 ({plat}/{mode_tag})")
                            except (KeyError, ValueError) as exc:
                                issues.append(f"OpenCode {render.OPENCODE_OWNERSHIP_FILE} 校验失败 ({plat}/{mode_tag}): {exc}")

                        issues.extend(_check_readonly_cards_contracts(client, plat, mode_tag, cfiles))
                        if client == "codex" and "agents/readonly-clean.toml" in cfiles:
                            try:
                                cx_clean = tomllib.loads(cfiles["agents/readonly-clean.toml"].decode("utf-8"))
                                cx_feats = cx_clean.get("features") if isinstance(cx_clean.get("features"), dict) else {}
                                if cx_feats.get("shell_tool") is not False or cx_feats.get("request_permissions_tool") is not False:
                                    issues.append(f"Codex readonly-clean.toml 必须显式声明 shell_tool=false 与 request_permissions_tool=false ({tag})")
                            except Exception as exc:
                                issues.append(f"Codex readonly-clean.toml 解析失败 ({tag}): {exc}")

                        if client == "antigravity" and "plugin.json" in cfiles:
                            try:
                                pj_obj = render._read_settings(cfiles["plugin.json"].decode("utf-8"))
                                extra_pj_keys = sorted(set(pj_obj.keys()) - ALLOWED_PLUGIN_JSON_KEYS)
                                if extra_pj_keys:
                                    issues.append(f"Antigravity plugin.json 含非官方顶层字段 {extra_pj_keys} ({plat}/{mode_tag})")
                                if len(str(pj_obj.get("description") or "")) > 160:
                                    issues.append(f"Antigravity plugin.json description 超出 160 字符 ({plat}/{mode_tag})")
                                sp_list = pj_obj.get("suggestedPrompts")
                                if sp_list is not None and (not isinstance(sp_list, list) or len(sp_list) > 3):
                                    issues.append(f"Antigravity plugin.json suggestedPrompts 须不超过 3 条 ({plat}/{mode_tag})")
                            except ValueError as exc:
                                issues.append(f"Antigravity plugin.json 解析失败 ({plat}/{mode_tag}): {exc}")

                        if client in ("antigravity", "codex", "claude"):
                            hooks_key = "settings.json" if client == "claude" else "hooks.json"
                            if hooks_key in cfiles:
                                issues.extend(_check_hook_config(
                                    cfiles[hooks_key].decode("utf-8"), client, plat, f"{tag}/{hooks_key}", py_sim, croot,
                                ))

                    cfile_anchor_cache: dict[str, set[str]] = {}
                    for rel, raw in cfiles.items():
                        if not rel.endswith((".md", ".toml", ".json")):
                            continue
                        txt = raw.decode("utf-8", errors="replace")
                        if render._LEFTOVER_DIRECTIVE_RE.search(txt) or render._LEFTOVER_PLACEHOLDER_RE.search(txt):
                            issues.append(f"渲染产物残留条件标记或占位符 ({tag}/{rel})")

                        if rel.endswith(".md"):
                            if re.search(r"(?m)^disable-model-invocation\s*:", txt):
                                issues.append(f"SKILL.md 或渲染文档禁止包含非标准 disable-model-invocation 字段 ({tag}/{rel})")
                            _check_deployed_markdown_links(rel, txt, cfiles, tag, cfile_anchor_cache, issues)

                        is_rules_doc = rel in ("rules/AGENTS.md", "AGENTS.md", "CLAUDE.md")
                        is_rendered_doc = is_rules_doc or rel.endswith("/SKILL.md") or rel.startswith("agents/")
                        if not is_rendered_doc:
                            continue

                        if rel_script_re.search(txt):
                            issues.append(f"渲染产物残留仓内相对脚本路径 ({tag}/{rel})")

                        if plat == "posix" and "```powershell" in txt:
                            issues.append(f"POSIX 产物残留 powershell 代码块 ({client}/{mode_tag}/{rel})")
                        if plat == "windows" and "```bash" in txt:
                            issues.append(f"Windows 产物残留 bash 代码块 ({client}/{mode_tag}/{rel})")

                        for host_pat in host_path_leak_tokens:
                            if host_pat.lower() in txt.lower():
                                issues.append(f"渲染产物泄漏宿主机用户主目录前缀 '{host_pat}' ({tag}/{rel})")

                        if is_rules_doc:
                            m_slash = slash_cmd_re.search(txt)
                            if m_slash:
                                issues.append(f"全局规则禁止硬编码客户端斜杠命令 '{m_slash.group(0)}' ({tag}/{rel})")
                            if "GOAL_CANCELLED" in txt:
                                issues.append(f"全局规则禁止硬编码宿主内部标记 GOAL_CANCELLED ({tag}/{rel})")
                            if runtime_only and ("cae-writing" in txt or "cae-numerical" in txt or "cae-axioms" in txt):
                                issues.append(f"--runtime-only 全局规则残留未安装科研技能引用 ({client}/{plat}/{rel})")
                            for forbidden_tok in CLIENT_EXCLUSIVE_TOOL_BLEED_RULES.get(client, ()):
                                if forbidden_tok in txt:
                                    issues.append(
                                        f"跨端专属标识混入无关字段: '{forbidden_tok}' 禁止出现在 {tag}/{rel}"
                                    )
                            if client in ("dsh", "opencode"):
                                for tok in no_hook_forbidden_tokens:
                                    if tok in txt:
                                        issues.append(f"{client} 全局规则泄露外部钩子承诺 '{tok}' ({plat}/{mode_tag}/{rel})")

                        if rel == "skills/cae-interop/SKILL.md":
                            self_cli = "agy" if client == "antigravity" else client
                            if f"--target {self_cli}" in txt:
                                issues.append(f"{tag} cae-interop/SKILL.md 示例不应指向自身 (--target {self_cli})")

    if evaluated_combos != EXPECTED_RENDER_COMBINATIONS:
        issues.append(f"多端平台与模式渲染组合基数不等于固定 {EXPECTED_RENDER_COMBINATIONS} 项: actual={evaluated_combos}")

    try:
        inj_hooks = render.render_hooks_json(
            "codex",
            "/opt/cae`id`/$HOME/python3.14",
            Path("/home") / "lab" / "$(whoami)",
        )
    except (TypeError, ValueError):
        inj_hooks = {}
    if isinstance(inj_hooks, dict) and inj_hooks:
        inj_cmd = _extract_sample_hook_command("codex", inj_hooks) or ""
        for inj_re in _POSIX_DOUBLE_QUOTE_INJECTION_PATTERNS:
            if inj_re.search(inj_cmd):
                issues.append(f"POSIX 钩子命令未采用单引号隔离反引号或 $ 展开: {inj_cmd}")

    return issues


def _check_sandbox_deploy_and_detached_selftests(repo: Path) -> list[str]:
    """在临时沙盒真实写入五端完整与 --runtime-only 配置，不手工补拷夹具，直接验证真实部署态脚本自检。"""
    repo = repo.resolve()
    issues: list[str] = []
    td = Path(tempfile.gettempdir())
    sbx_pre = set(td.glob("cae-sbx-bak-*"))
    with tempfile.TemporaryDirectory(prefix="ug-charter-sandbox-") as tmp:
        sb_root = Path(tmp).resolve()
        run_cwd = sb_root / "isolated_cwd"
        run_cwd.mkdir(parents=True, exist_ok=True)

        clean_env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
        clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
        clean_env["PYTHONNOUSERSITE"] = "1"

        for runtime_only in (False, True):
            mode_tag = "runtime_only" if runtime_only else "full"
            mode_dir = sb_root / mode_tag
            agy_cfg_root = mode_dir / "gemini_cfg"
            agy_cfg_root.mkdir(parents=True, exist_ok=True)
            pre_cfg = agy_cfg_root / "config.json"
            pre_mcp = agy_cfg_root / "mcp_config.json"
            pre_cfg_bytes = b'{"customUserFlag": true}\n'
            pre_mcp_bytes = b'{"mcpServers": {"user-local-mcp": {"command": "node"}}}\n'
            pre_cfg.write_bytes(pre_cfg_bytes)
            pre_mcp.write_bytes(pre_mcp_bytes)

            targets = deploy.ClientTargets(
                antigravity=agy_cfg_root / "plugins" / "user-guard",
                codex=mode_dir / "codex",
                claude=mode_dir / "claude",
                dsh=mode_dir / "dsh",
                opencode=mode_dir / "opencode",
            )
            try:
                plan = deploy.build_install_plan(
                    repo,
                    targets,
                    clients=list(deploy.ALL_CLIENTS),
                    python_exe=sys.executable,
                    runtime_only=runtime_only,
                    no_zotero=True,
                )
                res = deploy.apply_plan(plan, dry_run=False, sandbox=True)
            except Exception as exc:
                issues.append(f"临时沙盒真实部署失败 ({mode_tag}): {exc}")
                continue
            if not res.get("ok"):
                issues.append(f"临时沙盒 apply_plan 返回非 ok ({mode_tag}): {res}")
                continue

            if (
                not pre_cfg.is_file()
                or not pre_mcp.is_file()
                or pre_cfg.read_bytes() != pre_cfg_bytes
                or pre_mcp.read_bytes() != pre_mcp_bytes
            ):
                issues.append(f"Antigravity 部署删除或修改了宿主机 config.json 或 mcp_config.json ({mode_tag})")

            for cli_name in deploy.ALL_CLIENTS:
                c_root = getattr(targets, cli_name)
                for retired_sub in (
                    "commands",
                    "skills/self-check",
                    "skills/cae-interop/references/author-inquiry-checklist.md",
                    "skills/cae-numerical/scripts",
                    "skills/cae-numerical/references/vv-reference-and-premises.md",
                ):
                    if (c_root / retired_sub).exists():
                        issues.append(f"沙盒新装禁止生成已退役路径 ({cli_name}/{mode_tag}): {retired_sub}")
                if not runtime_only and not (c_root / "skills/cae-numerical/references/verification-baseline.md").is_file():
                    issues.append(
                        f"沙盒完整部署缺少 verification-baseline.md ({cli_name}/{mode_tag})"
                    )

            skills = targets.codex / "skills"
            interop = skills / "cae-interop/scripts"
            checks: list[tuple[Path, tuple[str, ...]]] = [
                (interop / "slice_budget.py", ("--self-test",)),
                (interop / "r6_verify.py", ("--self-test",)),
                (interop / "peer_agent.py", ("--help",)),
                (targets.codex / "hooks/uguard_hook.py", ("--help",)),
                (skills / "cae-history/scripts/cae_history.py", ("--help",)),
                (skills / "cae-history/scripts/core.py", ("--help",)),
                (skills / "cae-history/scripts/core.py", ("audit-anchors", "--help")),
            ]
            if not runtime_only:
                checks.append((skills / "cae-axioms/scripts/cae_axioms.py", ("--help",)))
            for script, arg_tup in checks:
                arg_str = " ".join(arg_tup)
                label = f"{mode_tag}/{script.name} {arg_str}"
                if not script.is_file():
                    issues.append(f"沙盒部署缺少待自检脚本 {label}")
                    continue
                cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(script), *arg_tup]
                proc, err = _run_checked_subprocess(cmd, run_cwd, 30, env=clean_env)
                if proc is None:
                    issues.append(f"独立运行 {label} 异常: {err}")
                elif proc.returncode:
                    issues.append(f"{label} 失败 (rc={proc.returncode}): {(proc.stdout + proc.stderr).strip()[:200]}")
                elif arg_tup == ("--self-test",):
                    try:
                        result = json.loads(proc.stdout)
                    except ValueError as exc:
                        issues.append(f"{label} 自检输出非合法 JSON: {exc}")
                    else:
                        if not isinstance(result, dict) or result.get("ok") is not True:
                            issues.append(f"{label} 自检未通过: {str(result)[:200]}")
    for p in set(td.glob("cae-sbx-bak-*")) - sbx_pre:
        shutil.rmtree(p, ignore_errors=True)
    return issues


def _check_cli_and_preset_contracts(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    _check_cli_output(repo, issues, repo / "install.py", ("--help",), 15, (
        "--probe-apps", "--audit-upgrade", "--full-scan", "--offline", "--local-only", "--verify-charter",
        "--export-panorama", "--runtime-only", "--dry-run", "--uninstall", "--opencode-home",
    ))
    _check_cli_output(repo, issues, repo / "install.py", ("--export-panorama", "--check"), 30)

    for required_script in (
        "install.ps1",
        "install.sh",
        "runtime/l2_interop/peer_agent.py",
        "runtime/l2_interop/slice_budget.py",
        "runtime/l2_interop/r6_verify.py",
        "runtime/history/cae_history.py",
        "runtime/axioms/cae_axioms.py",
    ):
        if not (repo / required_script).is_file():
            issues.append(f"缺少核心入口脚本 {required_script}")

    expected_active_skills = ("cae-interop", "cae-history", "cae-writing", "cae-numerical", "cae-axioms")
    if deploy.ACTIVE_SKILLS != expected_active_skills:
        issues.append(f"deploy.ACTIVE_SKILLS 与总纲不一致: {deploy.ACTIVE_SKILLS}")
    if (repo / "template" / "skills" / "cae-harness").exists():
        issues.append("template/skills/ 下禁止保留已退役的 cae-harness 目录")
    skills_tpl_root = repo / "template" / "skills"
    if not skills_tpl_root.is_dir():
        issues.append("缺少技能模板目录 template/skills/")
    else:
        actual_skill_dirs = {p.name for p in skills_tpl_root.iterdir() if p.is_dir()}
        expected_skill_dirs = set(deploy.ACTIVE_SKILLS)
        if actual_skill_dirs != expected_skill_dirs:
            extra_skills = sorted(actual_skill_dirs - expected_skill_dirs)
            missing_skills = sorted(expected_skill_dirs - actual_skill_dirs)
            issues.append(
                f"template/skills/ 子目录集合须严格等于 deploy.ACTIVE_SKILLS（多出: {extra_skills}，缺少: {missing_skills}）"
            )
        else:
            neg_boundary_re = re.compile(
                r"(?:勿加载|切勿加载|严禁加载|无需加载|无需启用|不用于|不适用|勿在|Don't use|Do not use)"
            )
            for sname in deploy.ACTIVE_SKILLS:
                sm_file = skills_tpl_root / sname / "SKILL.md"
                if not sm_file.is_file():
                    issues.append(f"缺少受管技能入口文件: template/skills/{sname}/SKILL.md")
                    continue
                sm_raw = sm_file.read_text(encoding="utf-8-sig", errors="replace")
                if re.search(r"(?m)^disable-model-invocation\s*:", sm_raw):
                    issues.append(f"template/skills/{sname}/SKILL.md 禁止包含无效 disable-model-invocation 字段")
                sdesc = _extract_skill_frontmatter_description(sm_raw)
                if not sdesc:
                    issues.append(f"template/skills/{sname}/SKILL.md 缺少有效的 YAML description")
                    continue
                max_desc_len = 240 if sname in ("cae-numerical", "cae-axioms", "cae-writing") else 480
                if len(sdesc) > max_desc_len:
                    issues.append(f"template/skills/{sname}/SKILL.md description 超过 {max_desc_len} 字符上限: {len(sdesc)}")
                if not neg_boundary_re.search(sdesc):
                    issues.append(f"template/skills/{sname}/SKILL.md description 缺少显式负向排除句")

    commands_tpl_root = repo / "template" / "commands"
    if commands_tpl_root.exists():
        issues.append("已退役的受管命令模板目录 template/commands/ 禁止保留在仓库中")

    if not (repo / "template" / "rules" / "global_rules.tmpl").is_file():
        issues.append("缺少全局规则模板 template/rules/global_rules.tmpl")
    if (repo / "template" / "rules" / "AGENTS.md").exists():
        issues.append("禁止在 template/rules/ 下以 AGENTS.md 命名未渲染源模板，须统一使用 global_rules.tmpl")

    for md in sorted(repo.rglob("*.md")):
        if not md.is_file():
            continue
        if is_in_ignored_dir(md.relative_to(repo).parts, _IGNORE_DIRS):
            continue
        rel = md.relative_to(repo).as_posix()
        if rel in ("CHARTER.md", "CHANGELOG.md") or rel.startswith("tests/"):
            continue
        md_txt = md.read_text(encoding="utf-8-sig", errors="replace")
        if render._LEFTOVER_DIRECTIVE_RE.search(md_txt):
            issues.append(f"Markdown 文档禁止包含未渲染条件注释块: {rel}")

    try:
        peer_agent.build_command("dsh", "check", skills=False, headed=True)
        issues.append("peer_agent.build_command('dsh', skills=False, headed=True) 未拒绝前台无技能组合")
    except ValueError:
        pass

    dsh_default_model = ""
    profile_file = repo / "template" / "skills" / "cae-interop" / "fleet_profile.json"
    if profile_file.is_file():
        try:
            node = json.loads(profile_file.read_text(encoding="utf-8-sig"))
            for key in ("selection_policy", "clients", "dsh", "default_model"):
                node = node.get(key) if isinstance(node, dict) else None
            if isinstance(node, str):
                dsh_default_model = node.strip()
        except (OSError, ValueError) as exc:
            issues.append(f"fleet_profile.json 无法读取: {exc}")
    if not dsh_default_model:
        issues.append("template/skills/cae-interop/fleet_profile.json 缺少 selection_policy.clients.dsh.default_model")

    try:
        dsh_clean_overlay = peer_agent.build_dsh_patch_overlay(
            model=dsh_default_model,
            effort="high",
            dsh_auth="account",
            skills=False,
        )
        disabled_ids = {
            item.get("id")
            for item in dsh_clean_overlay
            if isinstance(item, dict) and item.get("disabled") is True
        }
        if not {"skill", "skill-filesystem", "tool-skill", "upstream-skills"} <= disabled_ids:
            issues.append(f"DSH 无技能 overlay 未完整禁用四项技能插件: {sorted(x for x in disabled_ids if isinstance(x, str))}")
        dsh_clean_cmd = peer_agent.build_command(
            "dsh",
            "check",
            model=dsh_default_model,
            effort="high",
            readonly=True,
            skills=False,
            headed=False,
            dsh_auth="account",
            dsh_patch_path="/tmp/dsh-clean.json",
            binary="/bin/dsh",
        )
        if "--patch" not in dsh_clean_cmd:
            issues.append("peer_agent.build_command('dsh', skills=False, headed=False) 缺少 --patch 参数")
    except (TypeError, ValueError) as exc:
        issues.append(f"DSH 无头 clean 预设构造失败: {exc}")

    sample_html = select_card._render_html({
        "timestamp": "2026-01-01T00:00:00Z",
        "clients": {
            c: {"installed": True, "auth_ready": True, "cli_version": "1.0", "auth_hint": "ok", "models": []}
            for c in ("agy", "codex", "claude", "dsh", "opencode")
        },
    })
    for req_card in ("dsh", "codex", "opencode"):
        m_card = re.search(rf'<section\b[^>]*data-client="{req_card}"[^>]*>([\s\S]*?)</section>', sample_html)
        if not m_card or 'value="clean"' not in m_card.group(1) or 'value="clean" disabled' in m_card.group(1):
            issues.append(f'select_card.py 未在 data-client="{req_card}" 卡片内启用 clean 选项')

    pipe = None
    try:
        pipe = os.pipe()
        proc = subprocess.run(
            [
                sys.executable, "-B", "-X", "utf8",
                str(repo / "runtime" / "l2_interop" / "peer_agent.py"),
                "--target", "codex",
                "--cwd", str(repo),
                "--preset", "review",
                "--dry-run",
            ],
            cwd=repo,
            stdin=pipe[0], capture_output=True, timeout=8, check=False,
        )
        rc, out_bytes, err_bytes = proc.returncode, proc.stdout, proc.stderr
        if rc != 0:
            issues.append(f"open-pipe peer_agent --dry-run 退出码异常: rc={rc}, err={err_bytes.decode('utf-8', errors='replace')[:160]}")
        else:
            parsed = json.loads(out_bytes.decode("utf-8", errors="replace"))
            if not isinstance(parsed, dict) or not parsed.get("dry_run"):
                issues.append("open-pipe peer_agent --dry-run 未返回 dry_run=true")
    except subprocess.TimeoutExpired:
        issues.append("open-pipe peer_agent --dry-run 在未关闭标准输入管道时阻塞超时")
    except Exception as exc:
        issues.append(f"open-pipe peer_agent --dry-run 校验异常: {exc}")
    finally:
        if pipe is not None:
            for fd in pipe:
                os.close(fd)

    issues.extend(_check_rendered_client_platform_matrix(repo))
    issues.extend(_check_sandbox_deploy_and_detached_selftests(repo))
    return {"ok": not issues, "issues": issues}


def _check_meta_evolve_hard_structures(repo: Path) -> dict[str, Any]:
    issues: list[str] = []
    targets = deploy.ClientTargets.resolve()
    scan = evolve.full_scan(
        repo,
        targets,
        python_exe=sys.executable,
        offline=True,
        local_only=True,
        probe_cli_help=False,
    )
    required_types: dict[str, type] = {
        "summary": dict,
        "environments": list,
        "releases": dict,
        "version_comparisons": dict,
        "cc_switch_audit": dict,
        "agent_config_audit": dict,
        "adaptation_audit": dict,
        "llm_recommendations": dict,
        "upgrade_audit": dict,
    }
    for k, expected_type in required_types.items():
        val = scan.get(k)
        if not isinstance(val, expected_type) or (expected_type is list and not val):
            issues.append(f"evolve.full_scan 缺少必需板块或类型错误: {k}")
    releases = scan.get("releases") if isinstance(scan.get("releases"), dict) else {}
    for rel_key in ("antigravity.cli:windows", "codex.cli", "claude.cli", "dsh.cli", "opencode.cli", "cc_switch"):
        if rel_key not in releases:
            issues.append(f"evolve.full_scan releases 缺少关键源: {rel_key}")
    cc_audit = scan.get("cc_switch_audit") if isinstance(scan.get("cc_switch_audit"), dict) else {}
    if not isinstance(cc_audit.get("warnings"), list):
        issues.append("cc_switch_audit 缺少 warnings 冲突诊断列表")
    adapt = scan.get("adaptation_audit") if isinstance(scan.get("adaptation_audit"), dict) else {}
    if not isinstance(adapt.get("breaking_flag_changes"), list):
        issues.append("adaptation_audit 缺少 breaking_flag_changes 兼容性检查列表")
    if not isinstance(adapt.get("new_capability_signals"), list):
        issues.append("adaptation_audit 缺少 new_capability_signals 新特性信号列表")
    llm_rec = scan.get("llm_recommendations") if isinstance(scan.get("llm_recommendations"), dict) else {}
    if not isinstance(llm_rec.get("recommended_profile_updates"), list):
        issues.append("llm_recommendations 缺少 recommended_profile_updates 建议列表")
    if not isinstance(llm_rec.get("live_cli_reconciliation"), dict):
        issues.append("llm_recommendations 缺少 live_cli_reconciliation 动态子集核对结构")
    if llm_rec.get("requires_user_approval") is not True:
        issues.append("llm_recommendations 必须声明 requires_user_approval=True")

    for bad_probe in ({}, {"returncode": 139}, {"adaptation_ok": None}, {"adaptation_ok": "false"}, {"adaptation_ok": False}):
        if evolve.is_peer_adaptation_ok(bad_probe):
            issues.append(f"evolve.is_peer_adaptation_ok 未阻断异常跨侧载荷: {bad_probe!r}")
    if not evolve.is_peer_adaptation_ok({"adaptation_ok": True}):
        issues.append("evolve.is_peer_adaptation_ok 未放行显式布尔 True 载荷")

    adapt_clients = adapt.get("clients") if isinstance(adapt.get("clients"), dict) else {}
    for req_client in EXPECTED_FIVE_CLIENTS:
        cinfo = adapt_clients.get(req_client)
        if not isinstance(cinfo, dict):
            issues.append(f"adaptation_audit.clients 缺少或非字典: {req_client}")
            continue
        miss = cinfo.get("missing_guide_highlights")
        if not isinstance(miss, list):
            issues.append(f"adaptation_audit.clients[{req_client}] 缺少 missing_guide_highlights 列表")
        elif miss:
            issues.append(f"docs/workflow-guide.md 缺少 {req_client} 已登记命令: {miss}")
    return {"ok": not issues, "issues": issues}


def _run_checked_subprocess(
    cmd: list[str], cwd: Path, timeout: int, *, env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str] | None, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd, env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc, ""
    except subprocess.TimeoutExpired:
        return None, f"子进程执行超时 ({timeout}s)"
    except OSError as exc:
        return None, f"子进程启动失败: {exc}"


def _check_cli_output(
    repo: Path, issues: list[str], script: Path, args: tuple[str, ...], timeout: int, tokens: tuple[str, ...] = (),
) -> None:
    label = " ".join((script.name, *args))
    proc, err = _run_checked_subprocess([sys.executable, "-B", "-X", "utf8", str(script), *args], repo, timeout)
    if proc is None:
        issues.append(f"{label} 异常: {err}")
    elif proc.returncode:
        issues.append(f"{label} 失败 (rc={proc.returncode}): {(proc.stdout + proc.stderr).strip()[:200]}")
    else:
        for token in tokens:
            if not _has_cli_token(proc.stdout, token):
                issues.append(f"{label} 缺少必需参数 {token}")


def _check_axioms_and_lean_single_source(repo: Path) -> dict[str, Any]:
    """核验零领域词典形式元逻辑引擎（Lean 4.36.0 KernelMetaAudit.lean）与历史库命令行规范。"""
    issues: list[str] = []
    cli = repo / "runtime" / "axioms" / "cae_axioms.py"
    hist_cli = repo / "runtime" / "history" / "cae_history.py"

    commands = (
        (cli, "verify", ("--skill-root", "--lean-cmd")),
        (cli, "audit-lean", ("--run-lean", "--fixtures-dir", "--lean-cmd")),
        (cli, "lock-project", ("--project-root", "--lean-cmd")),
        (cli, "audit-claim", ("--axioms", "--claim", "--project-root", "--require-lock")),
        (cli, "anonymize", ("--axioms", "--claim", "--output-dir", "--target")),
        (cli, "audit-anchors", ("--file", "--repo-root")),
        (cli, "export-panorama", ("--output", "--check")),
        (hist_cli, "since", ("--after", "--until", "--cwd", "--cursor", "--with-user-turns")),
    )
    for script in (cli, hist_cli):
        subcommands = tuple(cmd for path, cmd, _ in commands if path == script)
        _check_cli_output(repo, issues, script, ("--help",), 15, subcommands)
    for script, cmd, flags in commands:
        _check_cli_output(repo, issues, script, (cmd, "--help"), 15, flags)
    _check_cli_output(repo, issues, cli, ("export-panorama", "--check"), 20)

    kernel_lean = repo / "template" / "skills" / "cae-axioms" / "lean" / "KernelMetaAudit.lean"
    if not kernel_lean.is_file():
        issues.append("缺少零学科纯形式元逻辑审计内核: template/skills/cae-axioms/lean/KernelMetaAudit.lean")
    else:
        ka_txt = kernel_lean.read_text(encoding="utf-8-sig")
        for token in ("Kernel.Environment.replay", "Lean.collectAxioms"):
            if token not in ka_txt:
                issues.append(f"KernelMetaAudit.lean 缺少关键内核审计调用: {token}")

    meta_py = repo / "runtime" / "axioms" / "meta_audit.py"
    if not meta_py.is_file() or '"4.36.0"' not in meta_py.read_text(encoding="utf-8-sig"):
        issues.append("runtime/axioms/meta_audit.py 缺少固定版本 Lean 4.36.0 锁定常量")

    exe_name = "lean.exe" if os.name == "nt" else "lean"
    has_host_lean = (
        (Path.home() / ".elan" / "toolchains" / "leanprover--lean4---v4.36.0" / "bin" / exe_name).is_file()
        or bool(shutil.which("lean"))
        or (Path.home() / ".elan" / "bin" / exe_name).is_file()
    )
    lean_verified = False
    fixture_case_count = 0
    if not has_host_lean:
        issues.append("宿主未安装固定版本 Lean 4.36.0，无法完成规范 4 要求的真实内核重放")
    else:
        vproc, verr = _run_checked_subprocess([sys.executable, "-B", "-X", "utf8", str(cli), "verify"], repo, 180)
        if vproc is None:
            issues.append(f"cae_axioms.py verify 异常: {verr}")
        elif vproc.returncode != 0:
            issues.append(f"cae_axioms.py verify 失败 (rc={vproc.returncode}): {(vproc.stdout + vproc.stderr).strip()[:200]}")
        else:
            try:
                vjson = json.loads(vproc.stdout)
                if (
                    not isinstance(vjson, dict)
                    or vjson.get("ok") is not True
                    or vjson.get("auditor_self_check") is not True
                    or not _is_exact_lean_436_version(vjson.get("lean_version"))
                ):
                    issues.append(f"cae_axioms.py verify 结果未达标: {str(vjson)[:200]}")
            except ValueError as exc:
                issues.append(f"cae_axioms.py verify 输出非合法 JSON: {exc}")

        lproc, lerr = _run_checked_subprocess(
            [sys.executable, "-B", "-X", "utf8", str(cli), "audit-lean", "--run-lean"], repo, 240
        )
        if lproc is None:
            issues.append(f"cae_axioms.py audit-lean --run-lean 异常: {lerr}")
        elif lproc.returncode != 0:
            issues.append(f"cae_axioms.py audit-lean --run-lean 失败 (rc={lproc.returncode}): {(lproc.stdout + lproc.stderr).strip()[:240]}")
        else:
            try:
                lres = json.loads(lproc.stdout)
            except ValueError as exc:
                issues.append(f"audit-lean --run-lean 输出非合法 JSON: {exc}")
            else:
                if not isinstance(lres, dict):
                    issues.append(f"audit-lean --run-lean 输出非 JSON 对象: {type(lres).__name__}")
                else:
                    ver_str = lres.get("lean_version") if isinstance(lres.get("lean_version"), str) else ""
                    tot = lres.get("total_cases")
                    pas = lres.get("passed_cases")
                    case_issues = _check_h1_fixture_cases(repo, lres.get("cases"))
                    issues.extend(case_issues)
                    if (
                        lres.get("ok") is not True
                        or not _is_exact_lean_436_version(ver_str)
                        or type(tot) is not int
                        or tot != len(_H1_CASE_IDS)
                        or type(pas) is not int
                        or pas != tot
                        or lres.get("anonymize_roundtrip_ok") is not True
                        or lres.get("forged_olean_blocked") is not True
                        or lres.get("failures") != []
                    ):
                        issues.append(f"Lean 4.36.0 夹具套件或隔离重编核验未达标: {str(lres)[:240]}")
                    elif not case_issues:
                        fixture_case_count = tot
                        lean_verified = True

    return {
        "ok": (not issues) and lean_verified,
        "issues": issues,
        "lean_kernel_replayed": lean_verified,
        "fixture_case_count": fixture_case_count,
    }


def verify_charter(repo: Path) -> dict[str, Any]:
    """执行 CHARTER.md 规定的全部八项单向总控规范程序化核验。"""
    repo = repo.resolve()
    checks = {
        "1_one_way_ast_layers": _check_one_way_ast_layers(repo),
        "2_cli_and_preset_contracts": _check_cli_and_preset_contracts(repo),
        "3_meta_evolve_hard_structures": _check_meta_evolve_hard_structures(repo),
        "4_axioms_and_lean_single_source": _check_axioms_and_lean_single_source(repo),
        "5_terminology_and_retired_residue": charter_hygiene._check_terminology_and_retired_residue(repo),
        "6_docs_links_and_svg_diagrams": charter_hygiene._check_docs_links_and_svgs(repo),
        "7_version_and_asset_manifest": charter_hygiene._check_version_and_asset_manifest(repo),
        "8_privacy_and_redaction": charter_hygiene._check_privacy_and_redaction(repo),
    }
    failed = [k for k, v in checks.items() if not v.get("ok")]
    return {
        "schema": "cae_charter_audit_v2",
        "ok": len(failed) == 0,
        "passed_count": len(checks) - len(failed),
        "total_count": len(checks),
        "failed_checks": failed,
        "checks": checks,
    }

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""运行域与全仓架构零外链离线全貌 HTML 及配套极简结构 SVG 单源内省导出模块。"""

from __future__ import annotations

import ast
import html
import json
import re
from pathlib import Path
from typing import Any

from runtime.l2_interop import peer_agent
from runtime.l3_meta import charter_check, deploy, render

_LAYER_ORDER: tuple[str, ...] = (
    "l0_core",
    "l1_continuity",
    "history",
    "l2_interop",
    "axioms",
    "l3_meta",
)
_CLI_ENTRIES: tuple[tuple[str, str], ...] = (
    ("install.py", "install.py"),
    ("runtime/l2_interop/peer_agent.py", "peer_agent.py"),
    ("runtime/history/cae_history.py", "cae_history.py"),
    ("runtime/axioms/cae_axioms.py", "cae_axioms.py"),
)
_CHARTER_NORM_RE = re.compile(r"^##\s+(.+?（规范\s*(\d+)）)\s*$")


def _first_sentence(doc: str | None) -> str:
    if not doc:
        return ""
    first_line = doc.strip().splitlines()[0].strip()
    return first_line


def _sanitize_charter_text(text: str) -> str:
    """移除总纲中仅作反面举证引用的禁用词或退役文件名括号示例，避免渲染文档命中静态扫描。"""
    def _clean_paren(match: re.Match[str]) -> str:
        inner = match.group(0)
        low = inner.lower()
        if any(w in inner for w in charter_check._BANNED_TERMS) or any(
            t.lower() in low for t in charter_check._RETIRED_TOKENS
        ):
            return "（具体清单见 CHARTER.md 与 charter_check.py）"
        return inner

    out = re.sub(r"（[^（）]{4,}）", _clean_paren, text)
    if any(w in out for w in charter_check._BANNED_TERMS) or any(
        t.lower() in out.lower() for t in charter_check._RETIRED_TOKENS
    ):
        return "遵循仓库语体规范与已退役模块零残留要求（详单见 CHARTER.md）。"
    return out


def _extract_pinned_lean_version(repo: Path) -> str:
    cli = repo / "runtime" / "axioms" / "cae_axioms.py"
    if not cli.is_file():
        return "4.36.0"
    tree = ast.parse(cli.read_text(encoding="utf-8-sig"), filename=str(cli))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "PINNED_LEAN_VERSION":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value
    return "4.36.0"


def _eval_simple_ast(node: ast.AST | None, env: dict[str, Any] | None = None) -> Any:
    if node is None:
        return None
    env_map = env or {}
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env_map:
            return env_map[node.id]
        return None
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        vals = [_eval_simple_ast(el, env_map) for el in node.elts]
        return [v for v in vals if v is not None]
    if isinstance(node, ast.IfExp):
        test_val = _eval_simple_ast(node.test, env_map)
        return _eval_simple_ast(node.body if test_val else node.orelse, env_map)
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        left = _eval_simple_ast(node.left, env_map)
        right = _eval_simple_ast(node.comparators[0], env_map)
        if isinstance(node.ops[0], ast.Eq):
            return left == right
        if isinstance(node.ops[0], ast.NotEq):
            return left != right
        return None
    if isinstance(node, ast.Call):
        # 识别 tuple(PRESETS.keys()) 等同文件预设字典键引用
        if isinstance(node.func, ast.Name) and node.func.id in ("tuple", "list") and len(node.args) == 1:
            inner = node.args[0]
            if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute) and inner.func.attr == "keys":
                if isinstance(inner.func.value, ast.Name) and inner.func.value.id in env_map:
                    obj = env_map[inner.func.value.id]
                    if isinstance(obj, dict):
                        return list(obj.keys())
        return None
    return None


def _parse_add_argument_call(call: ast.Call, env: dict[str, Any]) -> dict[str, Any]:
    flags = [
        str(a.value)
        for a in call.args
        if isinstance(a, ast.Constant) and isinstance(a.value, str)
    ]
    kw_map = {kw.arg: kw.value for kw in call.keywords if kw.arg}
    help_val = _eval_simple_ast(kw_map.get("help"), env)
    choices_val = _eval_simple_ast(kw_map.get("choices"), env)
    default_val = _eval_simple_ast(kw_map.get("default"), env)
    required_val = _eval_simple_ast(kw_map.get("required"), env)
    action_node = kw_map.get("action")
    action_str = ""
    if isinstance(action_node, ast.Constant) and isinstance(action_node.value, str):
        action_str = action_node.value
    elif isinstance(action_node, ast.Attribute):
        action_str = action_node.attr
    return {
        "flags": flags,
        "required": bool(required_val) if required_val is not None else (bool(flags) and not flags[0].startswith("-")),
        "action": action_str,
        "choices": [str(c) for c in choices_val] if isinstance(choices_val, list) else [],
        "default": "" if default_val is None else str(default_val),
        "help": str(help_val or "").strip(),
    }


def _extract_cli_spec_from_ast(py_file: Path, rel_path: str, label: str) -> dict[str, Any]:
    """纯 AST 静态提取脚本命令行解析器、子命令与全部参数说明（零跨层导入）。"""
    src = py_file.read_text(encoding="utf-8-sig")
    tree = ast.parse(src, filename=str(py_file))

    const_env: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and isinstance(node.value, ast.Dict):
                    keys = [
                        k.value for k in node.value.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)
                    ]
                    if keys:
                        const_env[tgt.id] = {k: True for k in keys}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and isinstance(node.value, ast.Dict):
            keys = [
                k.value for k in node.value.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            ]
            if keys:
                const_env[node.target.id] = {k: True for k in keys}

    target_fn: ast.FunctionDef | None = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_build_parser":
            target_fn = node
            break
    if target_fn is None:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "main":
                target_fn = node
                break

    description = ""
    top_options: list[dict[str, Any]] = []
    subcommands: list[dict[str, Any]] = []
    sub_by_var: dict[str, dict[str, Any]] = {}
    parser_vars: set[str] = set()
    subparser_vars: set[str] = set()

    def _walk_stmts(stmts: list[ast.stmt], env: dict[str, Any]) -> None:
        nonlocal description
        for stmt in stmts:
            if isinstance(stmt, ast.For) and isinstance(stmt.target, ast.Name):
                iter_vals = _eval_simple_ast(stmt.iter, env)
                if isinstance(iter_vals, list):
                    for item in iter_vals:
                        loop_env = dict(env)
                        loop_env[stmt.target.id] = item
                        _walk_stmts(stmt.body, loop_env)
                continue

            call: ast.Call | None = None
            assigned_var = ""
            if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
                call = stmt.value
                if len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                    assigned_var = stmt.targets[0].id
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                call = stmt.value

            if call is None or not isinstance(call.func, ast.Attribute):
                continue

            attr = call.func.attr
            recv = call.func.value.id if isinstance(call.func.value, ast.Name) else ""

            if attr == "ArgumentParser":
                if assigned_var:
                    parser_vars.add(assigned_var)
                kw_map = {kw.arg: kw.value for kw in call.keywords if kw.arg}
                desc_val = _eval_simple_ast(kw_map.get("description"), env)
                if isinstance(desc_val, str) and not description:
                    description = desc_val.strip()
            elif attr == "add_subparsers" and recv in parser_vars:
                if assigned_var:
                    subparser_vars.add(assigned_var)
            elif attr == "add_parser" and recv in subparser_vars:
                cname = _eval_simple_ast(call.args[0], env) if call.args else None
                kw_map = {kw.arg: kw.value for kw in call.keywords if kw.arg}
                chelp = _eval_simple_ast(kw_map.get("help"), env)
                if isinstance(cname, str) and cname:
                    sub_obj: dict[str, Any] = {
                        "name": cname,
                        "help": str(chelp or "").strip(),
                        "options": [],
                    }
                    subcommands.append(sub_obj)
                    if assigned_var:
                        sub_by_var[assigned_var] = sub_obj
            elif attr == "add_argument":
                opt = _parse_add_argument_call(call, env)
                if recv in parser_vars:
                    top_options.append(opt)
                elif recv in sub_by_var:
                    sub_by_var[recv]["options"].append(opt)

    if target_fn is not None:
        _walk_stmts(target_fn.body, const_env)

    return {
        "label": label,
        "file": rel_path,
        "description": description or _first_sentence(ast.get_docstring(tree)),
        "options": top_options,
        "subcommands": subcommands,
    }


def _extract_module_info(py_file: Path, repo: Path, layer_key: str) -> dict[str, Any]:
    rel = py_file.relative_to(repo).as_posix()
    src = py_file.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    tree = ast.parse(src, filename=str(py_file))
    doc = (ast.get_docstring(tree) or "").strip()
    imports = sorted(charter_check._imported_modules(py_file, repo))
    internal_layers: set[str] = set()
    internal_modules: list[str] = []
    for imp in imports:
        if imp.startswith("runtime."):
            parts = imp.split(".")
            if len(parts) >= 2:
                internal_layers.add(f"runtime.{parts[1]}")
            internal_modules.append(imp)

    public_classes: list[dict[str, Any]] = []
    public_functions: list[dict[str, Any]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            public_classes.append({
                "name": node.name,
                "line": int(node.lineno),
                "doc": _first_sentence(ast.get_docstring(node)),
            })
        elif isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
            params = [a.arg for a in node.args.posonlyargs + node.args.args]
            if node.args.kwonlyargs:
                params.extend(f"*{a.arg}" for a in node.args.kwonlyargs)
            public_functions.append({
                "name": node.name,
                "line": int(node.lineno),
                "params": params,
                "doc": _first_sentence(ast.get_docstring(node)),
            })

    return {
        "layer": layer_key,
        "file": rel,
        "stem": py_file.stem,
        "lines": len(src.splitlines()),
        "doc": doc,
        "summary": _first_sentence(doc),
        "internal_layers": sorted(internal_layers),
        "internal_imports": sorted(dict.fromkeys(internal_modules)),
        "public_classes": public_classes,
        "public_functions": public_functions,
    }


def _extract_charter_norms(repo: Path) -> list[dict[str, Any]]:
    charter_path = repo / "CHARTER.md"
    cc_path = repo / "runtime" / "l3_meta" / "charter_check.py"

    # 从 charter_check.py AST 提取 verify_charter 的 8 个检查键与对应函数行号
    cc_tree = ast.parse(cc_path.read_text(encoding="utf-8-sig"), filename=str(cc_path))
    fn_lines = {
        node.name: int(node.lineno)
        for node in cc_tree.body
        if isinstance(node, ast.FunctionDef)
    }
    check_by_num: dict[int, dict[str, Any]] = {}
    for node in cc_tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "verify_charter":
            for stmt in node.body:
                if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Dict):
                    for k_node, v_node in zip(stmt.value.keys, stmt.value.values):
                        if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
                            m_num = re.match(r"^(\d+)_", k_node.value)
                            if m_num and isinstance(v_node, ast.Call) and isinstance(v_node.func, ast.Name):
                                fn_name = v_node.func.id
                                check_by_num[int(m_num.group(1))] = {
                                    "check_key": k_node.value,
                                    "checker_fn": fn_name,
                                    "checker_line": fn_lines.get(fn_name, 0),
                                }

    norms: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for raw_line in charter_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        m_h = _CHARTER_NORM_RE.match(line)
        if m_h:
            num = int(m_h.group(2))
            meta = check_by_num.get(num, {})
            cur = {
                "number": num,
                "title": m_h.group(1),
                "check_key": meta.get("check_key", ""),
                "checker_fn": meta.get("checker_fn", ""),
                "checker_line": meta.get("checker_line", 0),
                "points": [],
            }
            norms.append(cur)
            continue
        if line.startswith("## "):
            cur = None
            continue
        if cur is not None and line and not line.startswith("```"):
            m_item = re.match(r"^(?:\d+\.\s+|-\s+)(.+)$", line)
            if m_item:
                cur["points"].append(_sanitize_charter_text(m_item.group(1)))
            elif not cur["points"]:
                cur["points"].append(_sanitize_charter_text(line))
    return norms


def build_runtime_panorama_payload(repo: Path) -> dict[str, Any]:
    """纯只读反射全仓源码 AST、内存安装计划、子代理与模型配置表及总纲规范，生成确定性跨平台数据载荷。"""
    plugin_meta = json.loads((repo / "template" / "user-guard" / "plugin.json").read_text(encoding="utf-8-sig"))
    version = str(plugin_meta.get("version") or "unknown")
    lean_version = _extract_pinned_lean_version(repo)

    layers_out: list[dict[str, Any]] = []
    all_modules: list[dict[str, Any]] = []
    layer_edges: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()

    # 顶层入口 install.py
    install_mod = _extract_module_info(repo / "install.py", repo, "entry")
    all_modules.append(install_mod)

    for layer in _LAYER_ORDER:
        ldir = repo / "runtime" / layer
        init_file = ldir / "__init__.py"
        pkg_doc = ""
        if init_file.is_file():
            pkg_doc = (ast.get_docstring(ast.parse(init_file.read_text(encoding="utf-8-sig"))) or "").strip()
        allowed = sorted(charter_check._AST_LAYER_RULES.get(layer, set()))
        mod_list: list[dict[str, Any]] = []
        for pf in sorted(ldir.glob("*.py")):
            if pf.name == "__init__.py":
                continue
            info = _extract_module_info(pf, repo, layer)
            mod_list.append(info)
            all_modules.append(info)
            for dep_pkg in info["internal_layers"]:
                if dep_pkg not in charter_check._AST_LAYER_RULES.get(layer, set()):
                    raise ValueError(f"发现违反单向依赖的跨层导入: {info['file']} -> {dep_pkg}")
                dep_layer = dep_pkg.split(".", 1)[1] if "." in dep_pkg else dep_pkg
                if dep_layer != layer and (layer, dep_layer) not in seen_edges:
                    seen_edges.add((layer, dep_layer))
                    layer_edges.append({"from": layer, "to": dep_layer})

        layers_out.append({
            "layer": layer,
            "package": f"runtime.{layer}",
            "domain": "research" if layer == "axioms" else "runtime",
            "doc": pkg_doc,
            "allowed_deps": allowed,
            "module_count": len(mod_list),
            "total_lines": sum(m["lines"] for m in mod_list),
            "modules": mod_list,
        })

    # 五客户端内存部署矩阵（使用固定 POSIX 虚拟路径，确保 Windows 与 WSL 输出字节 100% 一致）
    sim_base = Path("/home/demo/sim")
    sim_targets = deploy.ClientTargets(
        antigravity=sim_base / "agy" / "plugins" / "user-guard",
        codex=sim_base / "codex",
        claude=sim_base / "claude",
        dsh=sim_base / "dsh",
        opencode=sim_base / "opencode",
    )
    plan_full = deploy.build_install_plan(
        repo,
        sim_targets,
        clients=list(deploy.ALL_CLIENTS),
        python_exe="/opt/python3.14/bin/python3.14",
        runtime_only=False,
        no_zotero=True,
        target_platform="posix",
    )
    plan_rt = deploy.build_install_plan(
        repo,
        sim_targets,
        clients=list(deploy.ALL_CLIENTS),
        python_exe="/opt/python3.14/bin/python3.14",
        runtime_only=True,
        no_zotero=True,
        target_platform="posix",
    )

    rules_file_map = {
        "antigravity": "rules/AGENTS.md",
        "codex": "AGENTS.md",
        "claude": "CLAUDE.md",
        "dsh": "AGENTS.md",
        "opencode": "AGENTS.md",
    }
    default_dir_map = {
        "antigravity": "~/.gemini/config/plugins/user-guard",
        "codex": "~/.codex",
        "claude": "~/.claude",
        "dsh": "~/.dsh",
        "opencode": "~/.config/opencode",
    }
    clients_out: list[dict[str, Any]] = []
    for client in deploy.ALL_CLIENTS:
        croot = getattr(sim_targets, client)
        full_rels = sorted(
            p.relative_to(croot).as_posix()
            for p in plan_full.writes
            if p.is_relative_to(croot)
        )
        rt_rels = sorted(
            p.relative_to(croot).as_posix()
            for p in plan_rt.writes
            if p.is_relative_to(croot)
        )
        hooks_obj = render.render_hooks_json(client, "/opt/python3.14/bin/python3.14", croot)
        if client == "antigravity":
            hook_events = sorted((hooks_obj.get("user-guard-lifecycle") or {}).keys())
        elif client in ("codex", "claude"):
            hook_events = sorted((hooks_obj.get("hooks") or {}).keys())
        else:
            hook_events = []
        agent_files = [r for r in full_rels if r.startswith("agents/")]
        command_files = [r for r in full_rels if r.startswith("commands/")]
        full_skills = sorted({r.split("/")[1] for r in full_rels if r.startswith("skills/") and len(r.split("/")) > 1})
        rt_skills = sorted({r.split("/")[1] for r in rt_rels if r.startswith("skills/") and len(r.split("/")) > 1})
        clients_out.append({
            "client": client,
            "default_home": default_dir_map[client],
            "rules_file": rules_file_map[client],
            "hook_events": hook_events,
            "agent_cards": agent_files,
            "command_templates": command_files,
            "full_skills": full_skills,
            "runtime_only_skills": rt_skills,
            "full_file_count": len(full_rels),
            "runtime_only_file_count": len(rt_rels),
            "full_files": full_rels,
            "runtime_only_files": rt_rels,
        })

    # 动态代理规格与跨端预设、五端模型基线
    agents_raw = json.loads((repo / "template" / "_shared" / "agents_spec.json").read_text(encoding="utf-8-sig"))
    agents_out: list[dict[str, Any]] = []
    for aname, spec in (agents_raw.get("agents") or {}).items():
        agents_out.append({
            "name": aname,
            "kind": "peer" if aname.startswith("peer-") else "readonly",
            "summary": str(spec.get("summary") or ""),
            "role_intro": str(spec.get("role_intro") or ""),
            "invariants": list(spec.get("core_invariants") or []),
            "codex_sandbox": str((spec.get("codex") or {}).get("sandbox_mode") or ""),
            "claude_permission": str((spec.get("claude") or {}).get("permissionMode") or ""),
            "opencode_mode": str((spec.get("opencode") or {}).get("mode") or ""),
            "antigravity_tools": list((spec.get("antigravity") or {}).get("tools") or []),
        })

    presets_out = [
        {
            "name": pname,
            "headless": bool(is_headless),
            "readonly": bool(is_readonly),
            "skills": bool(with_skills),
            "dsh_supported": True,
            "dsh_note": "DSH 经临时 --patch 禁用技能插件，OpenCode 经 readonly-clean 净室隔离（仅前台交互拒绝无技能）" if not with_skills else "五端均支持",
        }
        for pname, (is_headless, is_readonly, with_skills) in peer_agent.PRESETS.items()
    ]

    fleet_raw = json.loads(
        (repo / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig")
    )
    fleet_roles = [
        {
            "role": rname,
            "recommended_client": str(rinfo.get("recommended_client") or ""),
            "recommended_model_family": str(rinfo.get("recommended_model_family") or ""),
            "recommended_tier": str(rinfo.get("recommended_tier") or ""),
            "strengths": str(rinfo.get("strengths") or ""),
            "defects_and_mitigations": str(rinfo.get("defects_and_mitigations") or ""),
        }
        for rname, rinfo in (fleet_raw.get("roles") or {}).items()
    ]
    native_profiles = {
        cname: {
            "main_model_family": str(pinfo.get("main_model_family") or pinfo.get("main_model") or ""),
            "main_tier": str(pinfo.get("main_tier") or ""),
            "subagent_mechanisms": list(pinfo.get("subagent_mechanisms") or []),
            "native_modes": list(pinfo.get("native_modes") or []),
        }
        for cname, pinfo in (fleet_raw.get("native_agent_profiles") or {}).items()
    }

    # 四大 CLI 参数树 AST 内省
    cli_specs = [
        _extract_cli_spec_from_ast(repo / rel, rel, label)
        for rel, label in _CLI_ENTRIES
    ]

    # 总纲八项规范与资产许可清单
    norms = _extract_charter_norms(repo)
    asset_manifest = json.loads((repo / "asset-licenses.json").read_text(encoding="utf-8-sig"))
    project_files = list(asset_manifest.get("project_files") or [])

    summary = {
        "version": version,
        "python_baseline": "3.14+",
        "lean_version": lean_version,
        "layer_count": len(layers_out),
        "module_count": len(all_modules),
        "runtime_module_count": sum(1 for m in all_modules if m["layer"] != "axioms"),
        "research_module_count": sum(1 for m in all_modules if m["layer"] == "axioms"),
        "layer_edge_count": len(layer_edges),
        "client_count": len(clients_out),
        "active_skills": list(deploy.ACTIVE_SKILLS),
        "runtime_only_skills": list(deploy.RUNTIME_SKILLS),
        "managed_commands": list(render.MANAGED_COMMAND_FILES),
        "agent_card_role_count": len(agents_out),
        "preset_count": len(presets_out),
        "cli_entry_count": len(cli_specs),
        "norm_count": len(norms),
        "tracked_non_source_count": len(project_files),
    }

    return {
        "schema": "cae_runtime_panorama_v1",
        "summary": summary,
        "entry_module": install_mod,
        "layers": layers_out,
        "layer_edges": layer_edges,
        "clients": clients_out,
        "render_tags": {
            "client_tags": sorted(render._VALID_CLIENT_TAGS),
            "platform_tags": sorted(render._VALID_PLATFORM_TAGS),
            "mode_tags": sorted(render._VALID_MODE_TAGS),
            "managed_start": render.MANAGED_START,
            "managed_end": render.MANAGED_END,
        },
        "agents": agents_out,
        "presets": presets_out,
        "fleet": {
            "policy": str(fleet_raw.get("symmetric_master_policy") or ""),
            "approval_checkpoints": list((fleet_raw.get("evaluation_policy") or {}).get("approval_checkpoints") or []),
            "roles": fleet_roles,
            "native_profiles": native_profiles,
        },
        "clis": cli_specs,
        "norms": norms,
        "assets": {
            "project_license": str(asset_manifest.get("project_license") or ""),
            "source_extensions": list(asset_manifest.get("source_extensions") or []),
            "project_files": project_files,
        },
    }


def render_runtime_panorama_html(repo: Path) -> str:
    """将全仓 AST、部署矩阵与总纲规范单源渲染为零外链离线交互式 HTML 文档。"""
    payload = build_runtime_panorama_payload(repo)
    s = payload["summary"]
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>运行域与全仓架构单源离线全貌（V{html.escape(s["version"])}）</title>
<style>
  :root {{
    --bg: #f6f8fb;
    --surface: #ffffff;
    --surface-alt: #f0f4f9;
    --border: #d7e0eb;
    --border-strong: #b9c7da;
    --text: #16202a;
    --muted: #526171;
    --primary: #1d4ed8;
    --primary-soft: #e8f0fe;
    --ok: #15803d;
    --ok-soft: #e7f6ec;
    --warn: #b45309;
    --warn-soft: #fef3e2;
    --danger: #b91c1c;
    --danger-soft: #fdeaea;
    --accent: #6d28d9;
    --accent-soft: #f1ebfe;
    --code-bg: #eef2f7;
    --code-fg: #1e293b;
    --shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
    --radius: 10px;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:not([data-theme="light"]) {{
      --bg: #0e141b;
      --surface: #151d27;
      --surface-alt: #1b2532;
      --border: #2a3748;
      --border-strong: #3b4d63;
      --text: #e7edf4;
      --muted: #9aa9bc;
      --primary: #60a5fa;
      --primary-soft: rgba(96, 165, 250, 0.14);
      --ok: #4ade80;
      --ok-soft: rgba(74, 222, 128, 0.14);
      --warn: #fbbf24;
      --warn-soft: rgba(251, 191, 36, 0.15);
      --danger: #f87171;
      --danger-soft: rgba(248, 113, 113, 0.15);
      --accent: #c084fc;
      --accent-soft: rgba(192, 132, 252, 0.15);
      --code-bg: #1e2938;
      --code-fg: #dbe6f3;
      --shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
    }}
  }}
  :root[data-theme="dark"] {{
    --bg: #0e141b;
    --surface: #151d27;
    --surface-alt: #1b2532;
    --border: #2a3748;
    --border-strong: #3b4d63;
    --text: #e7edf4;
    --muted: #9aa9bc;
    --primary: #60a5fa;
    --primary-soft: rgba(96, 165, 250, 0.14);
    --ok: #4ade80;
    --ok-soft: rgba(74, 222, 128, 0.14);
    --warn: #fbbf24;
    --warn-soft: rgba(251, 191, 36, 0.15);
    --danger: #f87171;
    --danger-soft: rgba(248, 113, 113, 0.15);
    --accent: #c084fc;
    --accent-soft: rgba(192, 132, 252, 0.15);
    --code-bg: #1e2938;
    --code-fg: #dbe6f3;
    --shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: system-ui, -apple-system, "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif;
    line-height: 1.55;
    font-size: 14px;
  }}
  code, pre, .mono {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  }}
  code {{
    background: var(--code-bg);
    color: var(--code-fg);
    padding: 1px 5px;
    border-radius: 5px;
    font-size: 12.5px;
    word-break: break-word;
  }}
  .wrap {{ max-width: 1320px; margin: 0 auto; padding: 18px 20px 36px; }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px 18px;
    box-shadow: var(--shadow);
  }}
  .subcard {{
    background: var(--surface-alt);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 14px;
  }}
  .stack > * + * {{ margin-top: 16px; }}
  .stack-sm > * + * {{ margin-top: 10px; }}
  .head-top {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
  }}
  .pills {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }}
  .pill {{
    display: inline-flex;
    align-items: center;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    border: 1px solid var(--border);
    background: var(--surface-alt);
    color: var(--text);
  }}
  .pill-primary {{ background: var(--primary-soft); color: var(--primary); border-color: transparent; }}
  .pill-ok {{ background: var(--ok-soft); color: var(--ok); border-color: transparent; }}
  .pill-warn {{ background: var(--warn-soft); color: var(--warn); border-color: transparent; }}
  .pill-danger {{ background: var(--danger-soft); color: var(--danger); border-color: transparent; }}
  .pill-accent {{ background: var(--accent-soft); color: var(--accent); border-color: transparent; }}
  h1 {{ margin: 0 0 6px; font-size: 22px; letter-spacing: -0.01em; }}
  h2 {{ margin: 0; font-size: 16px; }}
  h3 {{ margin: 0; font-size: 14px; }}
  p {{ margin: 0; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  .theme-btn {{
    cursor: pointer;
    border: 1px solid var(--border-strong);
    background: var(--surface-alt);
    color: var(--text);
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 12.5px;
    font-weight: 600;
    white-space: nowrap;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
  }}
  .theme-btn:hover {{ border-color: var(--primary); color: var(--primary); }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 10px;
    margin-top: 14px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
  }}
  .kpi {{
    background: var(--surface-alt);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
  }}
  .kpi-label {{ font-size: 12px; color: var(--muted); }}
  .kpi-val {{ font-size: 20px; font-weight: 700; font-variant-numeric: tabular-nums; margin: 2px 0; }}
  .kpi-sub {{ font-size: 12px; color: var(--muted); }}
  .tabs {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--border);
  }}
  .tab-btn {{
    cursor: pointer;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--text);
    border-radius: 8px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 600;
  }}
  .tab-btn:hover {{ border-color: var(--primary); }}
  .tab-btn.active {{ background: var(--primary); border-color: var(--primary); color: #ffffff; }}
  .panel {{ display: none; }}
  .panel.active {{ display: block; }}
  .grid-5 {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }}
  .grid-3 {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }}
  .split-2 {{ display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr); gap: 14px; align-items: start; }}
  .row-between {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }}
  .filters {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }}
  .filters input, .filters select {{
    background: var(--surface-alt);
    color: var(--text);
    border: 1px solid var(--border-strong);
    border-radius: 7px;
    padding: 7px 10px;
    font-size: 13px;
  }}
  .filters input {{ flex: 1 1 220px; min-width: 180px; }}
  .list-scroll {{
    max-height: 640px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding-right: 4px;
  }}
  .item-btn {{
    width: 100%;
    text-align: left;
    cursor: pointer;
    background: var(--surface-alt);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
    color: var(--text);
  }}
  .item-btn:hover {{ border-color: var(--primary); }}
  .item-btn.selected {{ border-color: var(--primary); background: var(--primary-soft); }}
  .kv-table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  .kv-table th, .kv-table td {{
    text-align: left;
    padding: 7px 10px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }}
  .kv-table th {{ color: var(--muted); font-weight: 600; white-space: nowrap; }}
  .detail-sticky {{ position: sticky; top: 14px; }}
  .chip-list {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }}
  .file-box {{
    max-height: 220px;
    overflow-y: auto;
    background: var(--code-bg);
    border: 1px solid var(--border);
    border-radius: 7px;
    padding: 8px 10px;
    font-size: 12px;
  }}
  .empty {{ padding: 18px; text-align: center; color: var(--muted); }}
  @media (max-width: 1080px) {{
    .kpi-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .grid-5 {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .grid-4 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .grid-3 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .split-2 {{ grid-template-columns: 1fr; }}
    .detail-sticky {{ position: static; }}
  }}
  @media (max-width: 680px) {{
    .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .grid-5, .grid-4, .grid-3, .grid-2 {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="wrap stack">
  <header class="card">
    <div class="head-top">
      <div>
        <div class="pills">
          <span class="pill pill-primary">V{html.escape(s["version"])} · 源码与配置索引</span>
          <span class="pill pill-ok">Python {html.escape(s["python_baseline"])} 纯标准库</span>
          <span class="pill pill-accent">科研域配套 Lean {html.escape(s["lean_version"])}</span>
          <span class="pill">可离线使用</span>
        </div>
        <h1>运行架构与客户端配置</h1>
        <p class="muted">
          查阅模块职责、五客户端的分发文件和命令行选项。本页根据仓库源码和模拟安装计划生成，实际安装结果请用 <code>--audit-upgrade</code> 核对。
        </p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <a class="theme-btn" href="axiom-machine-panorama.html">术语、定理与案例 →</a>
        <button type="button" class="theme-btn" id="themeToggle">切换浅色或深色主题</button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi">
        <div class="kpi-label">受管 Python 模块</div>
        <div class="kpi-val">{s["module_count"]}</div>
        <div class="kpi-sub">运行域 {s["runtime_module_count"]} · 科研域 {s["research_module_count"]}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">单向依赖层与边</div>
        <div class="kpi-val">{s["layer_count"]} 层</div>
        <div class="kpi-sub">实测跨层导入边 {s["layer_edge_count"]} 条</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">对称客户端与技能</div>
        <div class="kpi-val">{s["client_count"]} 端</div>
        <div class="kpi-sub">完整 {len(s["active_skills"])} 技能 · 仅运行域 {len(s["runtime_only_skills"])}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">动态代理与跨端预设</div>
        <div class="kpi-val">{s["agent_card_role_count"]} / {s["preset_count"]}</div>
        <div class="kpi-sub">agents_spec.json · peer_agent</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">核心命令行入口</div>
        <div class="kpi-val">{s["cli_entry_count"]}</div>
        <div class="kpi-sub">全量 argparse AST 内省</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">单向总控基本规范</div>
        <div class="kpi-val" style="color: var(--ok);">{s["norm_count"]} 项</div>
        <div class="kpi-sub">非源码受管资产 {s["tracked_non_source_count"]} 项</div>
      </div>
    </div>
  </header>

  <nav class="tabs" role="tablist" id="tabBar">
    <button type="button" class="tab-btn active" data-tab="layers">一、双域分层与 AST 依赖（{s["module_count"]}）</button>
    <button type="button" class="tab-btn" data-tab="clients">二、五端分发与连续性钩子（{s["client_count"]}）</button>
    <button type="button" class="tab-btn" data-tab="agents">三、子代理规格与模型基线（{s["agent_card_role_count"]}）</button>
    <button type="button" class="tab-btn" data-tab="clis">四、命令行入口参数速查（{s["cli_entry_count"]}）</button>
    <button type="button" class="tab-btn" data-tab="charter">五、总纲八项规范与资产清单（{s["norm_count"]}）</button>
  </nav>

  <section id="panel-layers" class="panel active stack"></section>
  <section id="panel-clients" class="panel stack"></section>
  <section id="panel-agents" class="panel stack"></section>
  <section id="panel-clis" class="panel stack"></section>
  <section id="panel-charter" class="panel stack"></section>
</div>

<script id="runtime-panorama-data" type="application/json">{payload_json}</script>
<script>
(() => {{
  const DATA = JSON.parse(document.getElementById("runtime-panorama-data").textContent);
  const allModules = [DATA.entry_module].concat(...DATA.layers.map((l) => l.modules));
  const modByFile = new Map(allModules.map((m) => [m.file, m]));

  const esc = (v) => String(v == null ? "" : v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

  const rootEl = document.documentElement;
  document.getElementById("themeToggle").addEventListener("click", () => {{
    const cur = rootEl.getAttribute("data-theme");
    if (cur === "dark") rootEl.setAttribute("data-theme", "light");
    else if (cur === "light") rootEl.setAttribute("data-theme", "dark");
    else {{
      const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      rootEl.setAttribute("data-theme", prefersDark ? "light" : "dark");
    }}
  }});

  const tabBtns = Array.from(document.querySelectorAll(".tab-btn"));
  const panels = Array.from(document.querySelectorAll(".panel"));
  function activateTab(tabId) {{
    tabBtns.forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
    panels.forEach((p) => p.classList.toggle("active", p.id === "panel-" + tabId));
  }}
  tabBtns.forEach((b) => b.addEventListener("click", () => activateTab(b.dataset.tab)));

  const state = {{
    selectedFile: allModules.length ? allModules[0].file : "",
    layerFilter: "ALL",
    modQuery: "",
    selectedClient: DATA.clients.length ? DATA.clients[0].client : "",
    cliScript: "ALL",
    cliQuery: "",
  }};

  // 一、双域分层与 AST 依赖
  function renderLayers() {{
    const panel = document.getElementById("panel-layers");
    const q = state.modQuery.trim().toLowerCase();
    const filtered = allModules.filter((m) => {{
      if (state.layerFilter !== "ALL" && m.layer !== state.layerFilter) return false;
      if (q) {{
        const hay = [
          m.file, m.layer, m.doc,
          ...(m.public_functions || []).map((f) => f.name + " " + f.doc),
          ...(m.public_classes || []).map((c) => c.name + " " + c.doc),
        ].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }}
      return true;
    }});
    if (!filtered.some((m) => m.file === state.selectedFile) && filtered.length) {{
      state.selectedFile = filtered[0].file;
    }}
    const sel = modByFile.get(state.selectedFile) || null;

    const layerCards = DATA.layers.map((ly) => `
      <div class="subcard stack-sm">
        <div class="row-between">
          <code>${{esc(ly.package)}}</code>
          <span class="pill ${{ly.domain === "research" ? "pill-accent" : "pill-primary"}}">${{ly.domain === "research" ? "科研域" : "运行域"}}</span>
        </div>
        <p class="muted">${{esc(ly.doc)}}</p>
        <div class="muted mono">${{ly.module_count}} 模块 · ${{ly.total_lines}} 行</div>
        <div class="muted">允许导入：${{ly.allowed_deps.map((d) => `<code>${{esc(d)}}</code>`).join(" ")}}</div>
      </div>
    `).join("");

    const edgeChips = DATA.layer_edges.map((e) =>
      `<span class="pill"><code>${{esc(e.from)}}</code> → <code>${{esc(e.to)}}</code></span>`
    ).join("");

    const listHtml = filtered.length ? filtered.map((m) => `
      <button type="button" class="item-btn ${{m.file === state.selectedFile ? "selected" : ""}}" data-file="${{esc(m.file)}}">
        <div class="row-between">
          <code>${{esc(m.file)}}</code>
          <span class="pill ${{m.layer === "axioms" ? "pill-accent" : "pill-primary"}}">${{esc(m.layer)}}</span>
        </div>
        <div class="muted" style="margin-top:4px;">${{esc(m.summary || "（无模块头说明）")}}</div>
        <div class="muted mono" style="margin-top:4px;">${{m.lines}} 行 · 公开函数 ${{m.public_functions.length}} · 公开类 ${{m.public_classes.length}}</div>
      </button>
    `).join("") : `<div class="empty">无匹配模块。</div>`;

    let detailHtml = `<div class="empty">请从左侧选择模块查看源码职责与公开符号。</div>`;
    if (sel) {{
      const fnRows = sel.public_functions.length ? sel.public_functions.map((f) => `
        <tr>
          <td><code>${{esc(f.name)}}(${{esc(f.params.join(", "))}})</code></td>
          <td class="mono">L${{f.line}}</td>
          <td class="muted">${{esc(f.doc || "—")}}</td>
        </tr>
      `).join("") : `<tr><td colspan="3" class="muted">无顶层公开函数</td></tr>`;
      const clsRows = sel.public_classes.length ? sel.public_classes.map((c) => `
        <tr>
          <td><code>${{esc(c.name)}}</code></td>
          <td class="mono">L${{c.line}}</td>
          <td class="muted">${{esc(c.doc || "—")}}</td>
        </tr>
      `).join("") : "";

      detailHtml = `
        <div class="stack-sm">
          <div class="row-between">
            <h2><code>${{esc(sel.file)}}</code></h2>
            <span class="pill">${{esc(sel.layer)}} · ${{sel.lines}} 行</span>
          </div>
          <div class="subcard">
            <h3>源码模块头文档（自动提取）</h3>
            <p class="muted" style="white-space:pre-wrap;margin-top:6px;">${{esc(sel.doc || "—")}}</p>
          </div>
          <div class="subcard">
            <h3>实测仓内 AST 导入</h3>
            <div class="chip-list">
              ${{sel.internal_imports.length ? sel.internal_imports.map((i) => `<code>${{esc(i)}}</code>`).join("") : `<span class="muted">仅依赖 Python 3.14 标准库</span>`}}
            </div>
          </div>
          ${{clsRows ? `
            <div class="subcard">
              <h3>顶层公开类（${{sel.public_classes.length}}）</h3>
              <table class="kv-table"><thead><tr><th>类名</th><th>行号</th><th>说明</th></tr></thead><tbody>${{clsRows}}</tbody></table>
            </div>
          ` : ""}}
          <div class="subcard">
            <h3>顶层公开函数（${{sel.public_functions.length}}）</h3>
            <table class="kv-table"><thead><tr><th>函数签名</th><th>行号</th><th>说明</th></tr></thead><tbody>${{fnRows}}</tbody></table>
          </div>
        </div>
      `;
    }}

    panel.innerHTML = `
      <div class="card stack-sm">
        <div class="row-between">
          <h2>单仓双域六层包结构（AST 强制单向）</h2>
          <span class="muted">每项职责均直接提取自源码 <code>__init__.py</code> 与各 <code>.py</code> 模块头</span>
        </div>
        <div class="grid-3">${{layerCards}}</div>
        <div class="subcard">
          <h3>实测跨层 AST 有向边（${{DATA.layer_edges.length}} 条）</h3>
          <div class="chip-list">${{edgeChips}}</div>
        </div>
      </div>

      <div class="card">
        <div class="filters">
          <input type="search" id="modSearch" placeholder="检索模块文件名、职责说明或公开函数名..." value="${{esc(state.modQuery)}}">
          <select id="layerSelect">
            <option value="ALL">全部层级</option>
            <option value="entry" ${{state.layerFilter === "entry" ? "selected" : ""}}>entry (install.py)</option>
            ${{DATA.layers.map((l) => `<option value="${{esc(l.layer)}}" ${{state.layerFilter === l.layer ? "selected" : ""}}>${{esc(l.layer)}}</option>`).join("")}}
          </select>
          <span class="muted">匹配 <strong>${{filtered.length}}</strong> / ${{allModules.length}}</span>
        </div>
        <div class="split-2">
          <div class="list-scroll">${{listHtml}}</div>
          <div class="card detail-sticky">${{detailHtml}}</div>
        </div>
      </div>
    `;

    const sEl = document.getElementById("modSearch");
    sEl.addEventListener("input", (e) => {{
      state.modQuery = e.target.value;
      const pos = e.target.selectionStart;
      renderLayers();
      const next = document.getElementById("modSearch");
      next.focus();
      if (pos != null) next.setSelectionRange(pos, pos);
    }});
    document.getElementById("layerSelect").addEventListener("change", (e) => {{ state.layerFilter = e.target.value; renderLayers(); }});
    panel.querySelectorAll("[data-file]").forEach((btn) => btn.addEventListener("click", () => {{ state.selectedFile = btn.dataset.file; renderLayers(); }}));
  }}

  // 二、五端分发与连续性钩子
  function renderClients() {{
    const panel = document.getElementById("panel-clients");
    const sel = DATA.clients.find((c) => c.client === state.selectedClient) || DATA.clients[0];
    const rt = DATA.render_tags;

    const overviewCards = DATA.clients.map((c) => `
      <button type="button" class="item-btn ${{c.client === sel.client ? "selected" : ""}}" data-client="${{esc(c.client)}}">
        <div class="row-between">
          <strong>${{esc(c.client)}}</strong>
          <span class="pill pill-primary">${{c.full_file_count}} 文件</span>
        </div>
        <div class="muted mono" style="margin-top:4px;">${{esc(c.default_home)}}</div>
        <div class="muted" style="margin-top:4px;">规则：<code>${{esc(c.rules_file)}}</code></div>
        <div class="muted" style="margin-top:4px;">钩子事件：${{c.hook_events.length ? c.hook_events.join(" · ") : "无外部钩子（原生权限）"}}</div>
        <div class="muted" style="margin-top:4px;">卡片：${{c.agent_cards.length}} ｜ 命令：${{(c.command_templates || []).length}} ｜ 精简：${{c.runtime_only_file_count}}</div>
      </button>
    `).join("");

    panel.innerHTML = `
      <div class="card stack-sm">
        <div class="row-between">
          <h2>五客户端内存部署计划对照（源自 deploy.build_install_plan）</h2>
          <span class="muted">点击任一客户端卡片展开受管文件清单</span>
        </div>
        <div class="grid-5">${{overviewCards}}</div>
      </div>

      <div class="grid-2">
        <div class="card stack-sm">
          <h2><code>${{esc(sel.client)}}</code> · 完整安装（${{sel.full_file_count}} 项）</h2>
          <div class="muted">受管技能：${{sel.full_skills.map((k) => `<code>${{esc(k)}}</code>`).join(" ")}}</div>
          <div class="muted">钩子事件：${{sel.hook_events.length ? sel.hook_events.map((h) => `<code>${{esc(h)}}</code>`).join(" ") : "无外部生命周期钩子"}}</div>
          <div class="muted">自定义命令：${{(sel.command_templates || []).length ? sel.command_templates.map((m) => `<code>${{esc(m)}}</code>`).join(" ") : "不分发受管命令模板"}}</div>
          <div class="file-box mono">${{sel.full_files.map((f) => esc(f)).join("<br>")}}</div>
        </div>
        <div class="card stack-sm">
          <h2><code>${{esc(sel.client)}}</code> · 仅运行域 --runtime-only（${{sel.runtime_only_file_count}} 项）</h2>
          <div class="muted">受管技能：${{sel.runtime_only_skills.map((k) => `<code>${{esc(k)}}</code>`).join(" ")}}</div>
          <div class="muted">代理卡片：${{sel.agent_cards.length ? sel.agent_cards.map((a) => `<code>${{esc(a)}}</code>`).join(" ") : "不分发外部卡片"}}</div>
          <div class="file-box mono">${{sel.runtime_only_files.map((f) => esc(f)).join("<br>")}}</div>
        </div>
      </div>

      <div class="card stack-sm">
        <h2>条件模板渲染标签集（源自 runtime/l3_meta/render.py）</h2>
        <table class="kv-table">
          <tbody>
            <tr><th>@client 允许标签</th><td>${{rt.client_tags.map((t) => `<code>${{esc(t)}}</code>`).join(" ")}}</td></tr>
            <tr><th>@platform 允许标签</th><td>${{rt.platform_tags.map((t) => `<code>${{esc(t)}}</code>`).join(" ")}}</td></tr>
            <tr><th>@mode 允许标签</th><td>${{rt.mode_tags.map((t) => `<code>${{esc(t)}}</code>`).join(" ")}}</td></tr>
            <tr><th>受管规则区段起止</th><td><code>${{esc(rt.managed_start)}}</code> … <code>${{esc(rt.managed_end)}}</code></td></tr>
          </tbody>
        </table>
      </div>
    `;

    panel.querySelectorAll("[data-client]").forEach((btn) =>
      btn.addEventListener("click", () => {{ state.selectedClient = btn.dataset.client; renderClients(); }})
    );
  }}

  // 三、子代理规格与模型基线
  function renderAgents() {{
    const panel = document.getElementById("panel-agents");
    const agentCards = DATA.agents.map((a) => `
      <div class="subcard stack-sm">
        <div class="row-between">
          <code>${{esc(a.name)}}</code>
          <span class="pill ${{a.kind === "readonly" ? "pill-ok" : "pill-warn"}}">${{a.kind === "readonly" ? "本端只读" : "显式跨端"}}</span>
        </div>
        <p class="muted">${{esc(a.summary)}}</p>
        <div class="muted">Codex 沙箱：<code>${{esc(a.codex_sandbox)}}</code> ｜ Claude 权限：<code>${{esc(a.claude_permission)}}</code> ｜ OpenCode 模式：<code>${{esc(a.opencode_mode)}}</code></div>
        <div class="muted">Antigravity 工具：${{a.antigravity_tools.map((t) => `<code>${{esc(t)}}</code>`).join(" ")}}</div>
      </div>
    `).join("");

    const presetRows = DATA.presets.map((p) => `
      <tr>
        <td><code>${{esc(p.name)}}</code></td>
        <td>${{p.headless ? "后台无头" : "前台交互"}}</td>
        <td>${{p.readonly ? "只读" : "可写"}}</td>
        <td>${{p.skills ? "保留技能" : "禁用技能"}}</td>
        <td>${{p.dsh_supported ? `<span class="pill pill-ok">${{esc(p.dsh_note || "支持")}}</span>` : `<span class="pill pill-danger">${{esc(p.dsh_note || "不支持")}}</span>`}}</td>
      </tr>
    `).join("");

    const roleRows = DATA.fleet.roles.map((r) => `
      <tr>
        <td><code>${{esc(r.role)}}</code></td>
        <td><code>${{esc(r.recommended_client)}}</code></td>
        <td><code>${{esc(r.recommended_model_family)}}</code> / <code>${{esc(r.recommended_tier)}}</code></td>
        <td class="muted">${{esc(r.strengths)}}</td>
      </tr>
    `).join("");

    panel.innerHTML = `
      <div class="card stack-sm">
        <h2>动态子代理卡片规格（template/_shared/agents_spec.json）</h2>
        <div class="grid-3">${{agentCards}}</div>
      </div>

      <div class="grid-2">
        <div class="card stack-sm">
          <h2>跨端执行预设（peer_agent.PRESETS）</h2>
          <table class="kv-table">
            <thead><tr><th>预设</th><th>运行方式</th><th>读写边界</th><th>技能加载</th><th>五端兼容</th></tr></thead>
            <tbody>${{presetRows}}</tbody>
          </table>
        </div>
        <div class="card stack-sm">
          <h2>五端对称策略与审批边界（fleet_profile.json）</h2>
          <p class="muted">${{esc(DATA.fleet.policy)}}</p>
          <ul style="margin:6px 0 0 18px;padding:0;" class="muted">
            ${{DATA.fleet.approval_checkpoints.map((cp) => `<li>${{esc(cp)}}</li>`).join("")}}
          </ul>
        </div>
      </div>

      <div class="card stack-sm">
        <h2>任务角色推荐基线（fleet_profile.json）</h2>
        <table class="kv-table">
          <thead><tr><th>角色</th><th>推荐客户端</th><th>模型族与挡位</th><th>分工说明</th></tr></thead>
          <tbody>${{roleRows}}</tbody>
        </table>
      </div>
    `;
  }}

  // 四、命令行入口参数速查
  function renderClis() {{
    const panel = document.getElementById("panel-clis");
    const q = state.cliQuery.trim().toLowerCase();

    const blocks = DATA.clis.filter((c) => state.cliScript === "ALL" || c.label === state.cliScript).map((c) => {{
      const topOpts = (c.options || []).filter((o) => !q || (o.flags.join(" ") + " " + o.help + " " + c.label).toLowerCase().includes(q));
      const subs = (c.subcommands || []).map((sc) => {{
        const sOpts = (sc.options || []).filter((o) => !q || (sc.name + " " + sc.help + " " + o.flags.join(" ") + " " + o.help).toLowerCase().includes(q));
        const matchSub = !q || (sc.name + " " + sc.help + " " + c.label).toLowerCase().includes(q) || sOpts.length > 0;
        return matchSub ? {{ ...sc, options: sOpts.length ? sOpts : sc.options }} : null;
      }}).filter(Boolean);

      if (q && !topOpts.length && !subs.length) return "";

      const optTable = (opts) => opts.length ? `
        <table class="kv-table">
          <thead><tr><th>参数</th><th>约束与可选值</th><th>说明</th></tr></thead>
          <tbody>
            ${{opts.map((o) => `
              <tr>
                <td><code>${{esc(o.flags.join(", "))}}</code></td>
                <td class="muted">${{o.required ? "必填 " : ""}}${{o.choices.length ? "可选: " + esc(o.choices.join("|")) : (o.action ? esc(o.action) : "—")}}</td>
                <td class="muted">${{esc(o.help || "—")}}</td>
              </tr>
            `).join("")}}
          </tbody>
        </table>
      ` : "";

      return `
        <div class="card stack-sm">
          <div class="row-between">
            <h2><code>${{esc(c.file)}}</code></h2>
            <span class="muted">${{esc(c.description)}}</span>
          </div>
          ${{optTable(topOpts)}}
          ${{subs.map((sc) => `
            <div class="subcard stack-sm">
              <div class="row-between">
                <code>${{esc(c.label)}} ${{esc(sc.name)}}</code>
                <span class="muted">${{esc(sc.help)}}</span>
              </div>
              ${{optTable(sc.options)}}
            </div>
          `).join("")}}
        </div>
      `;
    }}).filter(Boolean).join("");

    panel.innerHTML = `
      <div class="card">
        <div class="filters">
          <input type="search" id="cliSearch" placeholder="检索子命令、参数名（如 --verify-charter、since、export-panorama）..." value="${{esc(state.cliQuery)}}">
          <select id="cliSelect">
            <option value="ALL">全部入口脚本</option>
            ${{DATA.clis.map((c) => `<option value="${{esc(c.label)}}" ${{state.cliScript === c.label ? "selected" : ""}}>${{esc(c.label)}}</option>`).join("")}}
          </select>
        </div>
        <div class="stack">${{blocks || `<div class="empty">无匹配命令或参数。</div>`}}</div>
      </div>
    `;

    const cEl = document.getElementById("cliSearch");
    cEl.addEventListener("input", (e) => {{
      state.cliQuery = e.target.value;
      const pos = e.target.selectionStart;
      renderClis();
      const next = document.getElementById("cliSearch");
      next.focus();
      if (pos != null) next.setSelectionRange(pos, pos);
    }});
    document.getElementById("cliSelect").addEventListener("change", (e) => {{ state.cliScript = e.target.value; renderClis(); }});
  }}

  // 五、总纲八项规范与资产清单
  function renderCharter() {{
    const panel = document.getElementById("panel-charter");
    const normCards = DATA.norms.map((n) => `
      <div class="subcard stack-sm">
        <div class="row-between">
          <h3>${{esc(n.title)}}</h3>
          <span class="pill pill-ok"><code>${{esc(n.checker_fn)}}</code> (L${{n.checker_line}})</span>
        </div>
        <div class="muted mono">键名：${{esc(n.check_key)}}</div>
        <ul style="margin:4px 0 0 18px;padding:0;" class="muted">
          ${{n.points.map((pt) => `<li>${{esc(pt)}}</li>`).join("")}}
        </ul>
      </div>
    `).join("");

    panel.innerHTML = `
      <div class="card stack-sm">
        <div class="row-between">
          <h2>仓库总纲八项基本规范与单向校验函数映射（CHARTER.md → charter_check.py）</h2>
          <code>install.py --verify-charter</code>
        </div>
        <div class="grid-2">${{normCards}}</div>
      </div>

      <div class="card stack-sm">
        <div class="row-between">
          <h2>受管非源码资产清单（asset-licenses.json · ${{DATA.assets.project_files.length}} 项）</h2>
          <span class="muted">许可：${{esc(DATA.assets.project_license)}} ｜ 源码后缀：${{DATA.assets.source_extensions.map((e) => `<code>${{esc(e)}}</code>`).join(" ")}}</span>
        </div>
        <div class="file-box mono">${{DATA.assets.project_files.map((f) => esc(f)).join("<br>")}}</div>
      </div>
    `;
  }}

  renderLayers();
  renderClients();
  renderAgents();
  renderClis();
  renderCharter();
}})();
</script>
</body>
</html>
"""
    return page.replace("\r\n", "\n")


def _estimate_svg_text_px(text: str, font_size: float) -> float:
    clean = re.sub(r"\s+", " ", text).strip()
    return sum(1.05 * font_size if ord(ch) > 127 else 0.62 * font_size for ch in clean) + 20.0


def _assert_svg_text_fits(text: str, max_width_px: float, font_size: float) -> str:
    """校验单行 SVG 文本估算宽度不超过框宽并返回零前导空格的 XML 转义串。"""
    clean = re.sub(r"\s+", " ", text).strip()
    est = _estimate_svg_text_px(clean, font_size)
    if est > max_width_px:
        raise ValueError(f"SVG 文本框宽度不足: {clean!r} ({est:.1f}px > {max_width_px:.1f}px)")
    return html.escape(clean, quote=True)


def _pack_svg_module_lines(
    stems: list[str],
    priority: tuple[str, ...],
    *,
    max_width_px: float = 273.0,
    font_size: float = 11.5,
) -> tuple[str, str]:
    """按优先级将平铺模块词干自适应排入两行 SVG 文本，超出框宽时以 (+N) 精确折叠。"""
    ordered = [s for s in priority if s in stems] + [s for s in stems if s not in priority]
    if not ordered:
        return "-", "-"
    line1_items: list[str] = []
    idx = 0
    while idx < len(ordered) and len(line1_items) < 2:
        cand = " · ".join([*line1_items, ordered[idx]])
        if line1_items and _estimate_svg_text_px(cand, font_size) > max_width_px:
            break
        line1_items.append(ordered[idx])
        idx += 1
    rest = ordered[idx:]
    if not rest:
        return " · ".join(line1_items), f"共 {len(ordered)} 个平铺模块"
    for take in range(min(len(rest), 3), 0, -1):
        rem = len(rest) - take
        suffix = f" (+{rem})" if rem > 0 else ""
        cand2 = " · ".join(rest[:take]) + suffix
        if _estimate_svg_text_px(cand2, font_size) <= max_width_px:
            return " · ".join(line1_items), cand2
    return " · ".join(line1_items), f"+{len(rest)} 个平铺子模块"


def render_runtime_panorama_svg(repo: Path) -> str:
    """复用同一份 AST 与部署计划载荷，自动渲染零长文、浅深色自适应的极简全仓五端架构拓扑 SVG。"""
    payload = build_runtime_panorama_payload(repo)
    s = payload["summary"]
    by_layer = {ly["layer"]: ly for ly in payload["layers"]}
    by_client = {c["client"]: c for c in payload["clients"]}
    by_cli = {c["label"]: c for c in payload["clis"]}

    def _t(text: str, max_w: float, fs: float) -> str:
        return _assert_svg_text_fits(text, max_w, fs)

    title_txt = _t(f"单仓双域架构与五端分发拓扑（Python {s['python_baseline']} 标准库 · V{s['version']}）", 700, 18)
    kpi_txt = _t(
        f"{s['module_count']} Python 模块 · {len(s['active_skills'])} 受管技能 · {s['norm_count']} 项总控规范",
        412,
        12.5,
    )

    l3_stems = [m["stem"] for m in by_layer["l3_meta"]["modules"]]
    l3_mid = (len(l3_stems) + 1) // 2
    l3_lines = [
        _t("核心模块: " + " · ".join(l3_stems[:l3_mid]), 536, 12),
        _t("总控全貌: " + " · ".join(l3_stems[l3_mid:]), 536, 12),
        _t(f"渲染矩阵: {s['client_count']} 端 × 2 平台 × 2 模式 = {s['client_count'] * 4} 组合", 536, 12),
        _t(f"总控核验: {s['norm_count']} 项基本规范 ｜ {s['cli_entry_count']} 大命令行入口", 536, 12),
    ]

    client_pills: list[tuple[str, str]] = []
    for cname in ("antigravity", "codex", "claude", "dsh"):
        ci = by_client[cname]
        if ci["hook_events"]:
            desc = f"{cname}: {len(ci['hook_events'])}钩子 · {len(ci['agent_cards'])}卡片 · {ci['full_file_count']}项"
        else:
            desc = f"{cname}: 0钩子 · 原生沙箱 · {ci['full_file_count']}项"
        client_pills.append((cname, _t(desc, 274, 11.5)))

    oc_info = by_client["opencode"]
    oc_pill_txt = _t(
        f"opencode: 0钩子 · 声明式权限 opencode.json · {len(oc_info['agent_cards'])}卡片 · {len(oc_info['command_templates'])}命令 · {oc_info['full_file_count']}项",
        560,
        11.5,
    )

    l1_cnt = by_layer["l1_continuity"]["module_count"]
    hist_cnt = by_layer["history"]["module_count"]
    l2_cnt = by_layer["l2_interop"]["module_count"]
    ax_cnt = by_layer["axioms"]["module_count"]
    l0_cnt = by_layer["l0_core"]["module_count"]

    hist_sub_cnt = len(by_cli["cae_history.py"]["subcommands"])
    ax_sub_cnt = len(by_cli["cae_axioms.py"]["subcommands"])
    l0_fns = [fn["name"] for m in by_layer["l0_core"]["modules"] for fn in m["public_functions"]]

    l1_stems = [m["stem"] for m in by_layer["l1_continuity"]["modules"]]
    l1_line1, l1_line2 = _pack_svg_module_lines(
        l1_stems,
        ("uguard_hook", "transcript", "recovery", "handoff"),
        max_width_px=273,
        font_size=11.5,
    )
    col1_lines = [
        _t(f"模块数: {l1_cnt} ｜ 域: 运行域", 273, 11.5),
        _t(l1_line1, 273, 11.5),
        _t(l1_line2, 273, 11.5),
        _t("原话记录 · 压缩静默恢复", 273, 11.5),
        _t("无工具拦截 · 单次续接", 273, 11.5),
    ]
    hist_stems = [m["stem"] for m in by_layer["history"]["modules"]]
    hist_line1, hist_line2 = _pack_svg_module_lines(
        hist_stems,
        ("cae_history", "history_core", "transcript_events", "history_store", "history_schedule"),
        max_width_px=273,
        font_size=11.5,
    )
    col2_lines = [
        _t(f"模块数: {hist_cnt} ｜ 技能: cae-history", 273, 11.5),
        _t(hist_line1, 273, 11.5),
        _t(hist_line2, 273, 11.5),
        _t(f"子命令: {hist_sub_cnt} 项（含只读 since）", 273, 11.5),
        _t("五端会话归档 · 本机 SQLite FTS5", 273, 11.5),
    ]
    l2_stems = [m["stem"] for m in by_layer["l2_interop"]["modules"]]
    l2_line1, l2_line2 = _pack_svg_module_lines(
        l2_stems,
        ("peer_agent", "catalog", "select_card"),
        max_width_px=273,
        font_size=11.5,
    )
    col3_lines = [
        _t(f"模块数: {l2_cnt} ｜ 技能: cae-interop", 273, 11.5),
        _t(l2_line1, 273, 11.5),
        _t(l2_line2, 273, 11.5),
        _t(f"预设: {s['preset_count']} 档 ｜ --card <200B", 273, 11.5),
        _t("五端只读探测 · 进程树回收", 273, 11.5),
    ]
    ax_stems = [m["stem"] for m in by_layer["axioms"]["modules"]]
    ax_line1, ax_line2 = _pack_svg_module_lines(
        ax_stems,
        ("cae_axioms", "lexicon_engine", "sequent_engine", "panorama"),
        max_width_px=273,
        font_size=11.5,
    )
    col4_lines = [
        _t(f"模块数: {ax_cnt} ｜ 技能: cae-axioms", 273, 11.5),
        _t(ax_line1, 273, 11.5),
        _t(ax_line2, 273, 11.5),
        _t(f"子命令: {ax_sub_cnt} 项 ｜ Lean {s['lean_version']}", 273, 11.5),
        _t("仅依赖 L0 和标准库", 273, 11.5),
    ]

    l0_title = _t(f"L0 runtime/l0_core（{l0_cnt} 模块 · 仅依赖 Python {s['python_baseline']} 标准库，全仓统一基础原语）", 1120, 14)
    l0_sub = _t(f"公开原语 ({len(l0_fns)} 项): " + " · ".join(l0_fns[:6]), 1120, 12)
    footer_txt = _t(
        "导出核对 · install.py --export-panorama --check　　 离线查询 · docs/assets/runtime-architecture-panorama.html",
        1152,
        11.5,
    )

    def _render_lines(x: int, y_start: int, step: int, lines_list: list[str], cls: str = "body") -> str:
        return "\n".join(
            f'<text x="{x}" y="{y_start + i * step}" class="{cls}">{txt}</text>'
            for i, txt in enumerate(lines_list)
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 638" role="img" aria-label="单仓双域架构与五端分发拓扑">
<style>
  :root {{
    --bg: #f8fafc;
    --card: #ffffff;
    --sub: #f1f5f9;
    --border: #cbd5e1;
    --fg: #0f172a;
    --muted: #475569;
    --blue: #1d4ed8;
    --blue-bg: #dbeafe;
    --green: #15803d;
    --green-bg: #dcfce7;
    --amber: #b45309;
    --amber-bg: #fef3c7;
    --purple: #6d28d9;
    --purple-bg: #ede9fe;
    --line: #64748b;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0e141b;
      --card: #151d27;
      --sub: #1b2532;
      --border: #2a3748;
      --fg: #e7edf4;
      --muted: #9aa9bc;
      --blue: #60a5fa;
      --blue-bg: #172554;
      --green: #4ade80;
      --green-bg: #052e16;
      --amber: #fbbf24;
      --amber-bg: #451a03;
      --purple: #c084fc;
      --purple-bg: #3b0764;
      --line: #94a3b8;
    }}
  }}
  text {{ font-family: system-ui, -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; fill: var(--fg); }}
  .title {{ font-size: 18px; font-weight: 700; }}
  .h2 {{ font-size: 14px; font-weight: 700; }}
  .body {{ font-size: 11.5px; fill: var(--muted); }}
  .body12 {{ font-size: 12px; fill: var(--muted); }}
  .mono {{ font-size: 11.5px; fill: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
  .kpi {{ font-size: 12.5px; font-weight: 600; fill: var(--blue); }}
  .badge {{ font-size: 11px; font-weight: 600; fill: var(--muted); }}
</style>
<defs>
  <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
    <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--line)"/>
  </marker>
</defs>
<rect width="1200" height="638" rx="12" fill="var(--bg)"/>

<rect x="24" y="18" width="1152" height="56" rx="10" fill="var(--card)" stroke="var(--border)"/>
<text x="42" y="52" class="title">{title_txt}</text>
<rect x="744" y="30" width="416" height="32" rx="8" fill="var(--blue-bg)"/>
<text x="952" y="51" text-anchor="middle" class="kpi">{kpi_txt}</text>

<rect x="24" y="92" width="536" height="156" rx="10" fill="var(--card)" stroke="var(--blue)" stroke-width="1.5"/>
<rect x="24" y="92" width="536" height="34" rx="10" fill="var(--blue-bg)"/>
<text x="40" y="114" class="h2">{_t(f"L3 顶层装配与单向总控（install.py + {by_layer['l3_meta']['module_count']} 模块）", 536, 14)}</text>
{_render_lines(40, 150, 26, l3_lines, cls="body12")}

<rect x="584" y="92" width="592" height="156" rx="10" fill="var(--card)" stroke="var(--green)" stroke-width="1.5"/>
<rect x="584" y="92" width="592" height="34" rx="10" fill="var(--green-bg)"/>
<text x="600" y="114" class="h2">{_t(f"五客户端对称分发（完整 {len(s['active_skills'])} 技能 ｜ 仅运行域 {len(s['runtime_only_skills'])} 技能）", 592, 14)}</text>
<rect x="600" y="138" width="274" height="28" rx="6" fill="var(--sub)" stroke="var(--border)"/>
<text x="737" y="156" text-anchor="middle" class="body">{client_pills[0][1]}</text>
<rect x="886" y="138" width="274" height="28" rx="6" fill="var(--sub)" stroke="var(--border)"/>
<text x="1023" y="156" text-anchor="middle" class="body">{client_pills[1][1]}</text>
<rect x="600" y="174" width="274" height="28" rx="6" fill="var(--sub)" stroke="var(--border)"/>
<text x="737" y="192" text-anchor="middle" class="body">{client_pills[2][1]}</text>
<rect x="886" y="174" width="274" height="28" rx="6" fill="var(--sub)" stroke="var(--border)"/>
<text x="1023" y="192" text-anchor="middle" class="body">{client_pills[3][1]}</text>
<rect x="600" y="210" width="560" height="28" rx="6" fill="var(--sub)" stroke="var(--border)"/>
<text x="880" y="228" text-anchor="middle" class="body">{oc_pill_txt}</text>

<line x1="160" y1="248" x2="160" y2="292" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<path d="M 300 248 L 300 270 L 453 270 L 453 292" fill="none" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<path d="M 440 248 L 440 264 L 746 264 L 746 292" fill="none" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<path d="M 520 248 L 520 258 L 1039 258 L 1039 292" fill="none" stroke="var(--purple)" stroke-width="1.8" stroke-dasharray="5 3" marker-end="url(#arr)"/>
<rect x="772" y="250" width="214" height="18" rx="5" fill="var(--bg)"/>
<text x="879" y="263" text-anchor="middle" class="badge">{_t("文件打包与子进程核验（零导入）", 214, 11)}</text>

<rect x="24" y="294" width="273" height="178" rx="10" fill="var(--card)" stroke="var(--blue)" stroke-width="1.5"/>
<rect x="24" y="294" width="273" height="34" rx="10" fill="var(--blue-bg)"/>
<text x="40" y="316" class="h2">{_t("L1 runtime/l1_continuity", 273, 14)}</text>
{_render_lines(40, 350, 25, col1_lines)}

<rect x="317" y="294" width="273" height="178" rx="10" fill="var(--card)" stroke="var(--green)" stroke-width="1.5"/>
<rect x="317" y="294" width="273" height="34" rx="10" fill="var(--green-bg)"/>
<text x="333" y="316" class="h2">{_t("独立 runtime/history", 273, 14)}</text>
{_render_lines(333, 350, 25, col2_lines)}

<rect x="610" y="294" width="273" height="178" rx="10" fill="var(--card)" stroke="var(--amber)" stroke-width="1.5"/>
<rect x="610" y="294" width="273" height="34" rx="10" fill="var(--amber-bg)"/>
<text x="626" y="316" class="h2">{_t("L2 runtime/l2_interop", 273, 14)}</text>
{_render_lines(626, 350, 25, col3_lines)}

<rect x="903" y="294" width="273" height="178" rx="10" fill="var(--card)" stroke="var(--purple)" stroke-width="1.5" stroke-dasharray="5 3"/>
<rect x="903" y="294" width="273" height="34" rx="10" fill="var(--purple-bg)"/>
<text x="919" y="316" class="h2">{_t("科研 runtime/axioms", 273, 14)}</text>
{_render_lines(919, 350, 25, col4_lines)}

<line x1="160" y1="472" x2="160" y2="512" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<line x1="453" y1="472" x2="453" y2="512" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<line x1="746" y1="472" x2="746" y2="512" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>
<line x1="1039" y1="472" x2="1039" y2="512" stroke="var(--line)" stroke-width="1.8" marker-end="url(#arr)"/>

<rect x="24" y="514" width="1152" height="72" rx="10" fill="var(--card)" stroke="var(--border)" stroke-width="1.5"/>
<text x="42" y="542" class="h2">{l0_title}</text>
<text x="42" y="568" class="body12">{l0_sub}</text>

<rect x="24" y="598" width="1152" height="26" rx="6" fill="var(--sub)"/>
<text x="600" y="615" text-anchor="middle" class="mono">{footer_txt}</text>
</svg>
"""
    return svg.replace("\r\n", "\n")

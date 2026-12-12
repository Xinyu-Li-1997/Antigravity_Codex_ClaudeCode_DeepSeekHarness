# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""严格 JSON、声明式有限模型、项目 Lean 证明绑定与净室保真包导出。"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .contract import (
    BUILTIN_META_LEAN_MODULES,
    PROFILE_LEAN_MODULES,
    GateError,
    _atomic_write_text,
    _default_lean_dir,
    _is_link_or_reparse,
    _reject_links,
    compute_bytes_hashes,
)
from .lean_gate import _strip_lean_comments_and_strings, audit_lean_suite
from .sequent_ast import chk_id, seq_formula
from .finite_model import evaluate_finite_sequent, validate_finite_model
from .sequent_lean_proof import build_lean_witness, checked_lean_name

ALL_BUILTIN_LEAN_MODS = BUILTIN_META_LEAN_MODULES | frozenset().union(*(frozenset(v) for v in PROFILE_LEAN_MODULES.values()))


def _reject_nonfinite_const(token: str) -> Any:
    raise GateError("NON_FINITE_NUMBER", f"JSON 禁止包含非有限数值字面量: {token!r}")


def load_strict_json(raw_bytes: bytes, label: str = "IR") -> Dict[str, Any]:
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GateError("INVALID_UTF8", f"{label} 必须为有效 UTF-8 编码: {exc}") from exc
    if text.startswith("\ufeff"):
        raise GateError("BOM_REJECTED", f"{label} 禁止包含 UTF-8 BOM")

    def _no_dup_pairs(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise GateError("DUPLICATE_JSON_KEY", f"{label} 存在重复 JSON 键: {k!r}")
            out[k] = v
        return out

    try:
        doc = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_reject_nonfinite_const)
    except GateError:
        raise
    except (ValueError, RecursionError) as exc:
        raise GateError("INVALID_JSON", f"{label} JSON 解析失败: {exc}") from exc
    if not isinstance(doc, dict):
        raise GateError("INVALID_SCHEMA", f"{label} 顶层必须为 JSON 对象")
    return doc


def run_isolated_py_probe(script_file: Path, project_root: Path) -> Dict[str, Any]:
    raise GateError("SCRIPT_EXECUTION_DISABLED", "IR 提供的 Python 脚本不作为验证器执行，请提交声明式有限模型")


def _check_project_lean_source(path: Path) -> bool:
    if _is_link_or_reparse(path) or not path.is_file() or path.suffix != ".lean" or path.stem in ALL_BUILTIN_LEAN_MODS:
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
    if re.search(r"\b(?:namespace\s+CaeAxioms|ObjectSequentBinding_)", cleaned):
        return False
    return True


def audit_project_lean_proof(
    lean_file: Path, *, record: Dict[str, Any], theorem: str,
    run_lean: bool = False, lean_cmd: str = "", wsl_lean: bool = False,
) -> Dict[str, Any]:
    binding = build_lean_witness(record, theorem, lean_file.stem)
    if not _check_project_lean_source(lean_file):
        return {"ok": False, "public_theorems": {}}
    siblings = sorted(lean_file.parent.glob("*.lean"))
    if any(not _check_project_lean_source(sib) for sib in siblings):
        return {"ok": False, "public_theorems": {}}
    default_dir = _default_lean_dir()
    with tempfile.TemporaryDirectory(prefix="sequent-lean-obj-") as td:
        tpath = Path(td)
        for sib in siblings:
            shutil.copyfile(sib, tpath / sib.name)
        for mod in PROFILE_LEAN_MODULES["sequent"]:
            src = default_dir / f"{mod}.lean"
            if src.is_file():
                shutil.copyfile(src, tpath / src.name)
        witness = tpath / (binding["module"] + ".lean")
        if witness.exists():
            raise GateError("INVALID_LEAN_BINDING", "生成的类型见证与项目模块名称冲突")
        witness.write_text(binding["source"], encoding="utf-8", newline="\n")
        audit = audit_lean_suite(tpath, run_lean=run_lean, lean_cmd=lean_cmd, wsl_lean=wsl_lean, profile="sequent")
        theorem_entry = (audit.get("kernel_theorems", {}).get(lean_file.stem) or {}).get(theorem) or {}
        witness_entry = (audit.get("kernel_theorems", {}).get(binding["module"]) or {}).get(binding["witness_theorem"]) or {}
        audit["compiled_lean_binding"] = bool(
            run_lean and audit.get("ok") and audit.get("lean_compiler", {}).get("status") == "passed"
            and theorem_entry.get("full_name") == theorem
            and witness_entry.get("full_name") == binding["witness_theorem"]
        )
        audit["lean_binding"] = {key: value for key, value in binding.items() if key != "source"}
        return audit


def verify_object_proof_step(
    sid: str, st: Dict[str, Any], rec: Dict[str, Any], proj: Path, builtin_hashes: Set[str],
    *, allow_probe_exec: bool, run_lean: bool, lean_cmd: str, wsl_lean: bool,
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """校验 object_proof 节点；返回 (可选断口字典, 该节点是否已完成真内核编译)。"""
    op_spec = st.get("proof") if isinstance(st.get("proof"), dict) else {}
    mod_name, kind, st_ctx_raw = str(op_spec.get("lean_module") or ""), op_spec.get("kind"), st.get("context", [])
    if mod_name in ALL_BUILTIN_LEAN_MODS:
        raise GateError("BUILTIN_META_SPOOF_BLOCKED", f"禁止拿内置签名模块 {mod_name!r} 冒充 object_proof")
    if kind == "lean_file":
        if set(op_spec) - {"kind", "file", "theorem", "lean_module"}:
            raise GateError("INVALID_LEAN_BINDING", "Lean 证明仅允许文件、定理名与模块标识，禁止自行重定义受审类型")
        rel_f, thm = str(op_spec.get("file") or ""), checked_lean_name(op_spec.get("theorem"))
        if not rel_f or ".." in Path(rel_f).parts or Path(rel_f).is_absolute():
            raise GateError("INVALID_PROOF_FILE", f"非法证明文件路径: {rel_f!r}")
        proj_res = _reject_links(proj, label="项目根目录").resolve()
        lf = _reject_links(proj_res / rel_f, label="项目 Lean 证明").resolve()
        if not lf.is_relative_to(proj_res) or not lf.is_file() or lf.suffix != ".lean":
            raise GateError("INVALID_PROOF_FILE", f"缺失、非 .lean 或越界证明文件: {rel_f!r}")
        if mod_name and mod_name != lf.stem:
            raise GateError("INVALID_LEAN_BINDING", "证明模块标识与文件名不一致")
        raw_b = lf.read_bytes()
        try:
            cleaned_l = _strip_lean_comments_and_strings(raw_b.decode("utf-8"))
        except UnicodeDecodeError as uexc:
            raise GateError("INVALID_UTF8", f"证明文件 {rel_f!r} 非有效 UTF-8: {uexc}") from uexc
        if lf.stem in ALL_BUILTIN_LEAN_MODS or compute_bytes_hashes(raw_b, lf)["artifact_sha256"] in builtin_hashes or re.search(r"\b(?:namespace\s+CaeAxioms|ObjectSequentBinding_)", cleaned_l):
            raise GateError("BUILTIN_META_SPOOF_BLOCKED", f"检测到冒用内置命名空间或复制内置模块充当 object_proof: {rel_f!r}")
        laud = audit_project_lean_proof(lf, record=rec, theorem=thm, run_lean=run_lean, lean_cmd=lean_cmd, wsl_lean=wsl_lean)
        rec["static_lean_ok"] = bool(laud.get("ok"))
        if not laud.get("compiled_lean_binding"):
            return {"gap_id": f"gap:{sid}:lean_proof", "step_id": sid, "kind": "UNVERIFIED_OBJECT_PROOF", "reason": "所指定理尚未通过受审相继式精确类型绑定与真实 Lean 内核核验", "context": st_ctx_raw, "formula": seq_formula(rec["in_exps"], rec["out_exp"])}, False
        rec["lean_binding"] = laud["lean_binding"]
        return None, True
    if kind == "finite_exhaustive_probe":
        return {"gap_id": f"gap:{sid}:script", "step_id": sid, "kind": "UNTRUSTED_SCRIPT_PROOF",
                "reason": "旧 Python 探针请求不执行且不提供证明效力，请绑定顶层声明式有限模型",
                "context": st_ctx_raw, "formula": seq_formula(rec["in_exps"], rec["out_exp"])}, False
    if kind == "finite_model":
        if set(op_spec) != {"kind"} or rec.get("finite_model") is None:
            return {"gap_id": f"gap:{sid}:finite_binding", "step_id": sid, "kind": "MISSING_FINITE_MODEL_BINDING",
                    "reason": "有限正证须使用显式顶层 finite_model，单步自带模型不能证明任意类别上的命题",
                    "context": st_ctx_raw, "formula": seq_formula(rec["in_exps"], rec["out_exp"])}, False
        result = evaluate_finite_sequent(rec["finite_model"], rec, exhaustive=True)
        rec["finite_model_verification"] = result
        if not result["positive_verified"]:
            return {"gap_id": f"gap:{sid}:finite_check", "step_id": sid,
                    "kind": "FINITE_MODEL_COUNTEREXAMPLE" if result["countermodel_found"] else "FINITE_MODEL_VACUOUS",
                    "reason": "声明有限解释下未取得非空真穷举正证", "context": st_ctx_raw,
                    "formula": seq_formula(rec["in_exps"], rec["out_exp"])}, False
        return None, False
    raise GateError("UNKNOWN_PROOF_KIND", f"未知 object_proof 类型: {kind!r}")


def verify_refutation_probes(raw_probes: List[Any], steps_by_id: Dict[str, Any], proj: Path, *,
                            allow_probe_exec: bool, step_records: Optional[Dict[str, Any]] = None,
                            diagnostics: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Dict[str, Any]]:
    refuted: Dict[str, Dict[str, Any]] = {}
    for pr in raw_probes:
        if not isinstance(pr, dict):
            raise GateError("INVALID_PROBE", f"反例探针必须为对象: {pr!r}")
        tsid = chk_id(pr.get("target_step_id"), "反例目标步骤")
        if tsid not in steps_by_id:
            raise GateError("INVALID_PROBE", f"非法反例探针配置: {pr!r}")
        if "script" in pr and "finite_model" not in pr:
            if diagnostics is not None:
                diagnostics.append({"step_id": tsid, "kind": "UNTRUSTED_SCRIPT_REFUTATION",
                                    "reason": "旧脚本请求不执行，其自报结果不能判定反例"})
            continue
        if set(pr) != {"target_step_id", "finite_model", "assignment"} or not step_records or tsid not in step_records:
            raise GateError("INVALID_COUNTERMODEL", "反例须提供 finite_model、assignment 及相容的待核验相继式")
        rec = step_records[tsid]
        eval_rec = rec
        if rec.get("finite_model") is None and isinstance(pr.get("finite_model"), dict) and isinstance(pr["finite_model"].get("operators"), dict):
            base_ops = rec.get("base_ops") or rec["operators"]
            active_ops = {k: v for k, v in rec["operators"].items() if k in base_ops or k in rec.get("used_funcs", ())}
            if set(pr["finite_model"]["operators"]) == set(active_ops):
                eval_rec = {**rec, "operators": active_ops}
        try:
            result = evaluate_finite_sequent(pr["finite_model"], eval_rec, assignment=pr["assignment"])
        except GateError as gexc:
            if gexc.code == "UNSATISFIED_FINITE_DOMAIN_GUARD":
                if diagnostics is not None:
                    diagnostics.append({"step_id": tsid, "kind": "COUNTERMODEL_DOMAIN_GUARD_UNSATISFIED",
                                        "reason": gexc.message})
                continue
            raise
        if rec.get("finite_model") is not None:
            binding = validate_finite_model(rec["finite_model"], sorts=rec["sorts"], operators=rec["operators"])
            if binding["model_sha256"] != result["model_sha256"]:
                raise GateError("COUNTERMODEL_SEMANTICS_MISMATCH", "反例解释与待核验命题显式绑定的有限解释不同")
        if result["countermodel_found"]:
            refuted[tsid] = {"step_id": tsid, "model_sha256": result["model_sha256"],
                            "scope": "validated_finite_countermodel", "witness": result["assignment"],
                            "checked_assignments": result["checked_assignments"], "premises_satisfied": True,
                            "conclusion_violated": True}
        elif diagnostics is not None:
            diagnostics.append({"step_id": tsid, "kind": "COUNTERMODEL_NOT_VERIFIED",
                                "reason": "所给赋值未同时满足全部前提并否定结论"})
    return refuted


def _packet_target(ir: Dict[str, Any]) -> str:
    """只核对盲审对象的结构与身份。推导、反例和对象证明由 check 单独核验。"""
    for key in ("sorts", "operators", "definitions", "claimed_premises", "steps"):
        items = ir.get(key, [])
        if not isinstance(items, list):
            raise GateError("INVALID_SCHEMA", f"顶层字段 {key!r} 必须为数组")
        if key != "steps" and not all(isinstance(item, dict) for item in items):
            raise GateError("INVALID_SCHEMA", f"顶层字段 {key!r} 含非对象条目")
    steps = ir.get("steps", [])
    if not steps:
        raise GateError("EMPTY_STEPS", "推导图至少需要一个步骤节点")
    ids = set()
    for step in steps:
        if not isinstance(step, dict):
            raise GateError("INVALID_STEP", "步骤节点必须为对象")
        sid = chk_id(step.get("id"), "步骤 ID")
        if sid in ids:
            raise GateError("INVALID_STEP", f"步骤 {sid!r} ID 重复")
        ids.add(sid)
    target = chk_id(ir.get("target_step_id"), "目标步骤 ID")
    if target not in ids:
        raise GateError("MISSING_TARGET_STEP", f"目标步骤 {target!r} 不存在")
    return target


def _packet_json(document: Dict[str, Any]) -> Tuple[str, str]:
    """公用视图和清单均以即将写出的 UTF-8 字节计算摘要。"""
    try:
        text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
        return text, hashlib.sha256(text.encode("utf-8")).hexdigest()
    except (ValueError, RecursionError) as exc:
        raise GateError("INVALID_JSON", "保真包内容无法写成有效的 UTF-8 JSON") from exc


def export_faithfulness_packet(ir_path: Path, project_root: Path, output_dir: Path) -> Dict[str, Any]:
    ir_file = _reject_links(ir_path, label="IR 文件")
    proj = _reject_links(project_root, label="项目根目录").resolve()
    out_root = _reject_links(output_dir, label="保真包输出目录").resolve()
    if out_root == proj or proj in out_root.parents or out_root in proj.parents:
        raise GateError("PACKET_OVERLAPS_PROJECT", "净室保真包输出目录禁止与项目目录重叠或互为父子")
    if out_root.exists() and (not out_root.is_dir() or any(out_root.iterdir())):
        raise GateError("NON_EMPTY_PACKET_DIR", "净室保真包输出目录必须为全新或空目录，防止残留旧文件")
    ir = load_strict_json(ir_file.read_bytes(), label="IR 文件")
    if ir.get("schema") != "typed_sequent_dag_ir_v1":
        raise GateError("INVALID_SCHEMA", "IR 文件 schema 必须为 typed_sequent_dag_ir_v1")
    target = _packet_target(ir)
    src_files = ir.get("source_files", [])
    if not isinstance(src_files, list):
        raise GateError("INVALID_SOURCE_FILE", "source_files 必须为数组")
    # 先核对全部来源路径，避免后续条目缺失时已将部分课题原文写入包目录。
    sources = []
    for rel in src_files:
        if not isinstance(rel, str) or not rel or "\0" in rel or ".." in Path(rel).parts or Path(rel).anchor:
            raise GateError("INVALID_SOURCE_FILE", f"非法原文相对路径: {rel!r}")
        src_p = _reject_links(proj / rel, label="原文文件").resolve()
        if not src_p.is_relative_to(proj) or not src_p.is_file():
            raise GateError("INVALID_SOURCE_FILE", f"原文文件越界或不存在: {rel!r}")
        sources.append((rel, src_p))
    kept_op_keys = ("name", "params", "ret_sort", "guards")
    kept_def_keys = ("kind", "name", "params", "guards", "body", "ret_sort", "result_var", "spec_body", "uniqueness_step_id")
    kept_step_keys = (
        "id", "context", "inputs", "output", "source", "rule", "input_steps",
        "instantiations", "witness_term", "schema_var", "schema_pattern", "def_name", "def_args",
    )
    public_ir = {
        "schema": "typed_sequent_dag_ir_v1",
        "sorts": [{"name": s.get("name")} for s in ir.get("sorts", [])],
        "operators": [{k: v for k, v in op.items() if k in kept_op_keys} for op in ir.get("operators", [])],
        "definitions": [{k: v for k, v in d.items() if k in kept_def_keys} for d in ir.get("definitions", [])],
        "claimed_premises": [{"context": cp.get("context", []), "formula": cp.get("formula")} for cp in ir.get("claimed_premises", [])],
        "target_step_id": target,
        "steps": [{k: v for k, v in st.items() if k in kept_step_keys} for st in ir["steps"]],
    }
    if "finite_model" in ir:
        public_ir["finite_model"] = ir["finite_model"]
    checklist = {
        "audit_protocol": "clean_room_ir_faithfulness_v1",
        "questions": [
            {
                "id": "R5_anti_strawman",
                "prompt": "核对原文与 ir_public_view.json：claimed_premises 是否遗漏了原文已明示的适用域或前置条件，或 target_step_id 输出是否将原作者的受限局部结论放大为无条件全称命题？",
            },
            {
                "id": "anti_beautification",
                "prompt": "核对原文与 ir_public_view.json：claimed_premises 是否替原作者私自补入了原文并未声明的桥接假设，或弱化了原作者实际做出的强宣称以掩盖前提赤字？",
            },
        ],
        "allowed_verdicts": ["faithful", "strawman_inflated", "beautified_patched", "insufficient_source"],
    }
    ir_text, ir_sha = _packet_json(public_ir)
    checklist_text, checklist_sha = _packet_json(checklist)
    blobs_dir = _reject_links(out_root / "source_blobs", label="保真包原文目录")
    blobs_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    blob_entries: List[Dict[str, Any]] = []
    written = set()
    for rel, src_p in sources:
        raw = _reject_links(src_p, label="原文文件").read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if sha not in written:
            with _reject_links(blobs_dir / sha, label="原文数据块").open("xb") as blob:
                blob.write(raw)
            written.add(sha)
        blob_entries.append({"path": rel, "bytes": len(raw), "sha256": sha})
    _atomic_write_text(out_root / "ir_public_view.json", ir_text)
    _atomic_write_text(out_root / "faithfulness_checklist.json", checklist_text)
    manifest, packet_sha = _packet_json({
        "schema": "sequent_faithfulness_packet_v1",
        "ir_public_sha256": ir_sha,
        "checklist_sha256": checklist_sha,
        "source_blobs": blob_entries,
    })
    # 仅在全部数据块和公开视图可用后发布清单。
    _atomic_write_text(out_root / "manifest.json", manifest)
    return {"ok": True, "packet_dir": str(out_root), "packet_sha256": packet_sha, "source_blob_count": len(blob_entries)}

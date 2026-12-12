#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""axiom_kernel.py - 开放世界带类型相继式拼装与前提赤字清算薄 CLI 入口（<200行，纯 Python 3.11+ 标准库）。"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import sys
from pathlib import Path
from typing import List, Optional

if sys.version_info < (3, 11):
    sys.stderr.write("[!] 错误：axiom_kernel.py 需要 Python 3.11 或更高版本。\n")
    raise SystemExit(2)

sys.dont_write_bytecode = True

for _sname in ("stdin", "stdout", "stderr"):
    _st = getattr(sys, _sname, None)
    if _st is not None and hasattr(_st, "reconfigure"):
        with contextlib.suppress(OSError, ValueError):
            _st.reconfigure(encoding="utf-8", errors="replace")

# 复用 axiom_gate 的祖先链无符号链接安全装包原语
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import axiom_gate as _gate_loader  # noqa: E402

_PKG_NAME = _gate_loader._AXIOM_PKG_NAME
_contract = importlib.import_module(f"{_PKG_NAME}.contract")
_lean_gate = importlib.import_module(f"{_PKG_NAME}.lean_gate")
_seq_kernel = importlib.import_module(f"{_PKG_NAME}.sequent_kernel")

GateError = _contract.GateError
evaluate_sequent_ir = _seq_kernel.evaluate_sequent_ir
export_faithfulness_packet = _seq_kernel.export_faithfulness_packet
load_strict_json = _seq_kernel.load_strict_json


def _countermodel_scope(ir: dict, result: dict) -> dict:
    """只对已由内核确认的反例标示作用范围，不改变 verdict 或证明义务。"""
    target = result["target_step_id"]
    premises = {step["id"] for step in ir["steps"] if step.get("source") == "open_premise"}
    other = {row["step_id"] for row in result["refuted_steps"]} - {target}
    return {
        "target_countermodel_found": result["verdict"] == "REFUTED_BY_COUNTERMODEL",
        "open_premise_steps": sorted(other & premises),
        "intermediate_steps": sorted(other - premises),
    }


def _render_markdown_report(res: dict) -> str:
    lines = [
        "# 带类型相继式拼装与前提赤字清算报告",
        "",
        f"- **判定终态**：`{res['verdict']}`",
        f"- **目标节点**：`{res.get('target_step_id', '')}`",
        f"- **前提赤字条数**：`{res.get('deficit_count', 0)}`",
        f"- **未桥接断口数**：`{len(res.get('unbridged_gaps', []))}`",
        f"- **反例击穿节点数**：`{len(res.get('refuted_steps', []))}`",
        "",
    ]
    if res.get("error"):
        lines.extend(["## 零、静态结构阻断原因", f"- `{res.get('error_code', '')}`：{res['error']}", ""])
    if res.get("refuted_steps"):
        lines.append("## 一、反例与适用范围")
        scope = res.get("countermodel_scope", {})
        if scope.get("target_countermodel_found"):
            lines.append("目标反模型已确认。该解释与赋值满足声明前提并使目标结论为假。")
        if scope.get("open_premise_steps"):
            steps = "、".join(scope["open_premise_steps"])
            lines.append(f"开放前提步骤 {steps} 在所给解释与赋值下失效。不能据此前提反例否定条件推导。")
        if scope.get("intermediate_steps"):
            steps = "、".join(scope["intermediate_steps"])
            lines.append(f"中间步骤 {steps} 存在反例，须另行核对目标。")
        for r in res["refuted_steps"]:
            lines.append(f"- 步骤 `{r['step_id']}` 的反例经有限模型独立求值确认。赋值为 `{json.dumps(r.get('witness'), ensure_ascii=False)}`。")
        lines.append("")
    if res.get("finite_model_sha256"):
        lines.append(f"本次声明的有限模型 SHA-256 为 `{res['finite_model_sha256']}`（`scope=declared_finite_model`）。")
    if res.get("deficit"):
        lines.append("## 二、前提赤字清单（Δ_deficit = Γ_actual \\ Γ_claimed）")
        for idx, d in enumerate(res["deficit"], 1):
            lines.append(f"{idx}. `{d['kind']}`（步骤 `{d['step_id']}`）：{d.get('reason') or json.dumps(d.get('formula'), ensure_ascii=False)}")
        lines.append("")
    if res.get("downgraded_sequent"):
        lines.append("## 三、按同一律回锁的唯一合法降格相继式")
        lines.append("```json")
        lines.append(json.dumps(res["downgraded_sequent"], ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="零词条带类型相继式拼装与前提赤字清算内核（0 -> 1 -> (2M | 2E) -> 3）", allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lean = sub.add_parser("check-lean", help="核验第 0/1/2M/2E 层纯核 Lean 4 标准签名库（SequentCore / MathSignatures / MechanicsSignatures / EpistemicSignatures）", allow_abbrev=False)
    p_lean.add_argument("--lean-dir", default="", help="自定义 .lean 目录（默认同技能 lean/）")
    p_lean.add_argument("--run-lean", action="store_true", help="调用本机 Lean 4 真内核执行现编与 Environment.replay 重放")
    p_lean.add_argument("--lean-cmd", default="", help="显式指定 lean 可执行文件路径")
    p_lean.add_argument("--wsl-lean", action="store_true", help="配合 --run-lean 在 Windows 端经 WSL2 调用 lean")

    p_chk = sub.add_parser("check", help="对 Typed Sequent DAG IR 执行四步零词条确定性拼装与前提赤字清算", allow_abbrev=False)
    p_chk.add_argument("--ir", required=True, help="待审 Typed Sequent DAG IR JSON 路径")
    p_chk.add_argument("--project-root", required=True, help="受审项目根目录")
    p_chk.add_argument("--allow-probe-exec", action="store_true", help="历史命令行参数；新内核只校验声明式见证，不执行项目脚本")
    p_chk.add_argument("--run-lean", action="store_true", help="启用本机 Lean 4 真内核编译验签")
    p_chk.add_argument("--lean-cmd", default="", help="显式指定 lean 可执行文件路径")
    p_chk.add_argument("--wsl-lean", action="store_true", help="配合 --run-lean 经 WSL2 执行")
    p_chk.add_argument("--output-md", default="", help="可选输出 Markdown 清算报告路径")

    p_pkt = sub.add_parser("export-faithfulness-packet", help="导出剥离内核结论与探针结果的净室翻译保真盲审包（R5 防稻草人 + 防美化替补）", allow_abbrev=False)
    p_pkt.add_argument("--ir", required=True, help="待审 IR JSON 路径")
    p_pkt.add_argument("--project-root", required=True, help="受审项目根目录")
    p_pkt.add_argument("--output-dir", required=True, help="净室保真包输出目录（禁止与项目根目录重叠）")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if getattr(args, "wsl_lean", False) and not getattr(args, "run_lean", False):
            raise GateError("INVALID_ARG", "--wsl-lean 必须配合 --run-lean 使用")
        if args.cmd == "check-lean":
            ldir = Path(args.lean_dir) if args.lean_dir else None
            rep = _lean_gate.audit_lean_suite(ldir, run_lean=args.run_lean, lean_cmd=args.lean_cmd, wsl_lean=args.wsl_lean, profile="sequent")
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            return 0 if rep.get("ok") else 2
        if args.cmd == "check":
            ir_path = _contract._reject_links(Path(args.ir), label="IR 文件")
            if not ir_path.is_file():
                raise GateError("MISSING_IR_FILE", f"IR 文件不存在: {args.ir!r}")
            ir_doc = load_strict_json(ir_path.read_bytes(), label="IR 文件")
            res = evaluate_sequent_ir(
                ir_doc, Path(args.project_root),
                allow_probe_exec=args.allow_probe_exec, run_lean=args.run_lean,
                lean_cmd=args.lean_cmd, wsl_lean=args.wsl_lean,
            )
            if res.get("refuted_steps"):
                res = {**res, "countermodel_scope": _countermodel_scope(ir_doc, res)}
            if args.output_md:
                md_p = _contract._reject_links(Path(args.output_md), label="Markdown 报告")
                if md_p == ir_path:
                    raise GateError("OUTPUT_OVERLAPS_INPUT", "Markdown 报告不能覆盖输入 IR 文件")
                _contract._atomic_write_text(md_p, _render_markdown_report(res))
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 2
        if args.cmd == "export-faithfulness-packet":
            pkt = export_faithfulness_packet(Path(args.ir), Path(args.project_root), Path(args.output_dir))
            print(json.dumps(pkt, ensure_ascii=False, indent=2))
            return 0
        return 2
    except GateError as exc:
        print(json.dumps({"ok": False, "error_code": exc.code, "error": exc.message}, ensure_ascii=False, indent=2))
        return 2
    except OSError as exc:
        print(json.dumps({"ok": False, "error_code": "IO_ERROR", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

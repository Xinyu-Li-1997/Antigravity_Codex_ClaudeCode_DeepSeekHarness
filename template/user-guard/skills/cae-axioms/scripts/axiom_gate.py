#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""axiom_gate.py - 分层硬公理状态机与零依赖纯核 Lean 4 真内核门禁薄 CLI 入口（Python 3.11+ 标准库）。"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import importlib.util
import json
import os
import stat
import sys
import threading
import types
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

if sys.version_info < (3, 11):
    sys.stderr.write("[!] 错误：axiom_gate.py 需要 Python 3.11 或更高版本。\n")
    raise SystemExit(2)

sys.dont_write_bytecode = True

for _stream_name in ("stdin", "stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if _stream is not None and hasattr(_stream, "reconfigure"):
        with contextlib.suppress(OSError, ValueError):
            _stream.reconfigure(encoding="utf-8", errors="replace")

_AXIOM_WIN_LINK_REPARSE_TAGS = frozenset({
    getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C),
    getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003),
    getattr(stat, "IO_REPARSE_TAG_APPEXECLINK", 0x8000001B),
    0xA000001D,  # IO_REPARSE_TAG_LX_SYMLINK
})

_AXIOM_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})

_AXIOM_SUBMODULES = (
    "__init__.py",
    "contract.py",
    "lean_gate.py",
    "evidence.py",
    "rules.py",
    "case.py",
    "replay.py",
    "portfolio.py",
    "faithfulness_packet.py",
    "sequent_ast.py",
    "sequent_kernel.py",
    "sequent_result.py",
    "sequent_lean_proof.py",
    "finite_model.py",
    "KernelAudit.lean",
)


def _is_unsafe_axiom_link(path: Path) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    mode = getattr(st, "st_mode", None)
    if isinstance(mode, int) and not isinstance(mode, bool) and stat.S_ISLNK(mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attrs = getattr(st, "st_file_attributes", 0)
    if not (isinstance(attrs, int) and not isinstance(attrs, bool) and (attrs & reparse_flag)):
        return False
    tag = getattr(st, "st_reparse_tag", None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in _AXIOM_WIN_LINK_REPARSE_TAGS:
        return True
    if tag in _AXIOM_WIN_SAFE_NONLINK_REPARSE_TAGS:
        return False
    return True


def _module_matches_path(mod: types.ModuleType, expected_file: Path) -> bool:
    mod_file = getattr(mod, "__file__", None)
    if not mod_file:
        return False
    try:
        mod_path = Path(mod_file)
        return not _is_unsafe_axiom_link(mod_path) and mod_path.resolve() == expected_file
    except OSError:
        return False


def _module_under_dir(mod: types.ModuleType, expected_dir: Path) -> bool:
    mod_file = getattr(mod, "__file__", None)
    if not mod_file:
        return False
    try:
        mod_path = Path(mod_file)
        return not _is_unsafe_axiom_link(mod_path) and mod_path.resolve().is_relative_to(expected_dir)
    except OSError:
        return False


def _get_process_import_lock() -> threading.RLock:
    """返回进程级共享的 _axiom_lib 首次装包锁，避免并发导入互相覆盖 sys.modules 槽位。"""
    state_key = "_axiom_gate_loader_state"
    holder = sys.modules.get(state_key)
    if holder is None or not hasattr(holder, "lock"):
        mod = types.ModuleType(state_key)
        mod.lock = threading.RLock()
        holder = sys.modules.setdefault(state_key, mod)
        if not hasattr(holder, "lock"):
            holder.lock = threading.RLock()
    return holder.lock


_AXIOM_IMPORT_LOCK = _get_process_import_lock()


def _import_axiom_package(pkg_dir: Path) -> Tuple[str, types.ModuleType]:
    with _AXIOM_IMPORT_LOCK:
        pkg_dir_resolved = pkg_dir.resolve()
        pkg_init = (pkg_dir_resolved / "__init__.py").resolve()
        existing = sys.modules.get("_axiom_lib")
        if existing is not None:
            if _module_matches_path(existing, pkg_init):
                pkg_paths = list(getattr(existing, "__path__", ()) or ())
                if len(pkg_paths) == 1:
                    try:
                        if Path(pkg_paths[0]).resolve() == pkg_dir_resolved:
                            return "_axiom_lib", existing
                    except OSError:
                        pass
            target_pkg = "_axiom_lib_alt_" + hashlib.sha256(str(pkg_dir_resolved).encode("utf-8")).hexdigest()[:12]
        else:
            poisoned_sub = any(
                k.startswith("_axiom_lib.") and isinstance(m, types.ModuleType) and not _module_under_dir(m, pkg_dir_resolved)
                for k, m in list(sys.modules.items())
            )
            target_pkg = (
                "_axiom_lib_alt_" + hashlib.sha256(str(pkg_dir_resolved).encode("utf-8")).hexdigest()[:12]
                if poisoned_sub
                else "_axiom_lib"
            )

        loaded = sys.modules.get(target_pkg)
        if loaded is not None and _module_matches_path(loaded, pkg_init):
            return target_pkg, loaded
        if loaded is not None:
            target_pkg = "_axiom_lib_iso_" + hashlib.sha256(
                f"{pkg_dir_resolved}:{uuid.uuid4().hex}".encode("utf-8")
            ).hexdigest()[:16]

        # 始终直接按物理路径 spec_from_file_location 装包，绝不经由 sys.path 检索或污染 sys.path[0]
        spec = importlib.util.spec_from_file_location(
            target_pkg,
            pkg_init,
            submodule_search_locations=[str(pkg_dir_resolved)],
        )
        if spec is None or spec.loader is None:
            raise RuntimeError(f"无法构造 _axiom_lib 子包规范: {pkg_dir}")
        loaded = importlib.util.module_from_spec(spec)
        sys.modules[target_pkg] = loaded
        try:
            spec.loader.exec_module(loaded)
        except Exception:
            sys.modules.pop(target_pkg, None)
            raise
        return target_pkg, loaded


def _verify_and_load_axiom_lib(script_path: Path) -> Tuple[str, types.ModuleType, types.ModuleType, types.ModuleType, types.ModuleType, types.ModuleType]:
    if ".." in script_path.parts:
        raise RuntimeError(f"拒绝包含父目录遍历段 '..' 的脚本路径: {script_path}")
    abs_script = Path(os.path.abspath(str(script_path)))
    if _is_unsafe_axiom_link(abs_script) or not abs_script.is_file():
        raise RuntimeError(f"非法脚本链接或缺失脚本文件: {abs_script}")
    scripts_dir = abs_script.parent
    ancestor_chain = (*reversed(scripts_dir.parents), scripts_dir)
    if any(_is_unsafe_axiom_link(part) for part in ancestor_chain) or not scripts_dir.is_dir():
        raise RuntimeError(f"缺少或非法脚本目录（含符号链接或重解析点）: {scripts_dir}")
    pkg_dir = scripts_dir / "_axiom_lib"
    if _is_unsafe_axiom_link(pkg_dir) or not pkg_dir.is_dir():
        raise RuntimeError(f"缺少或非法 _axiom_lib 子包目录: {pkg_dir}")
    ug_core_path = pkg_dir / "uguard_core.py"
    if os.path.lexists(ug_core_path) and (_is_unsafe_axiom_link(ug_core_path) or not ug_core_path.is_file()):
        raise RuntimeError(f"非法共享原语链接或目录: {ug_core_path}")
    for file_name in _AXIOM_SUBMODULES:
        mod_path = pkg_dir / file_name
        if _is_unsafe_axiom_link(mod_path) or not mod_path.is_file():
            raise RuntimeError(f"缺少或非法子模块文件: {mod_path}")

    with _AXIOM_IMPORT_LOCK:
        pkg_name, _pkg_mod = _import_axiom_package(pkg_dir)
        contract_mod = importlib.import_module(f"{pkg_name}.contract")

        def _unsafe_link(target: Path) -> bool:
            return _is_unsafe_axiom_link(target) or bool(contract_mod._is_link_or_reparse(target))

        if _unsafe_link(abs_script) or any(_unsafe_link(part) for part in ancestor_chain):
            raise RuntimeError(f"共享原语复核发现非法脚本或祖先链接: {abs_script}")
        if _unsafe_link(pkg_dir) or not pkg_dir.is_dir():
            raise RuntimeError(f"共享原语复核发现非法 _axiom_lib 目录: {pkg_dir}")
        if os.path.lexists(ug_core_path) and (_unsafe_link(ug_core_path) or not ug_core_path.is_file()):
            raise RuntimeError(f"共享原语复核发现非法 uguard_core.py: {ug_core_path}")
        for file_name in _AXIOM_SUBMODULES:
            mod_path = pkg_dir / file_name
            if _unsafe_link(mod_path) or not mod_path.is_file():
                raise RuntimeError(f"共享原语复核发现非法子模块文件: {mod_path}")

        lean_gate_mod = importlib.import_module(f"{pkg_name}.lean_gate")
        case_mod = importlib.import_module(f"{pkg_name}.case")
        replay_mod = importlib.import_module(f"{pkg_name}.replay")
        portfolio_mod = importlib.import_module(f"{pkg_name}.portfolio")
        return pkg_name, contract_mod, lean_gate_mod, case_mod, replay_mod, portfolio_mod


_AXIOM_SCRIPT = Path(__file__).absolute()
_AXIOM_PKG_NAME, _contract_mod, _lean_gate_mod, _case_mod, _replay_mod, _portfolio_mod = _verify_and_load_axiom_lib(_AXIOM_SCRIPT)

ALL_STAGES = _contract_mod.ALL_STAGES
FEEDBACK_LAYERS = _contract_mod.FEEDBACK_LAYERS
PROFILES = _contract_mod.PROFILES
GateError = _contract_mod.GateError
audit_lean_suite = _lean_gate_mod.audit_lean_suite
cmd_advance = _case_mod.cmd_advance
cmd_check_lean = _case_mod.cmd_check_lean
cmd_feedback = _case_mod.cmd_feedback
cmd_init = _case_mod.cmd_init
cmd_report = _case_mod.cmd_report
cmd_resolve = _case_mod.cmd_resolve
cmd_export_packet = _replay_mod.cmd_export_packet
cmd_verify_replay = _replay_mod.cmd_verify_replay
cmd_portfolio_init = _portfolio_mod.cmd_portfolio_init
cmd_portfolio_register = _portfolio_mod.cmd_portfolio_register
cmd_portfolio_check = _portfolio_mod.cmd_portfolio_check
cmd_portfolio_report = _portfolio_mod.cmd_portfolio_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="分层硬公理状态机（通用第一层 core + 科学计算 cae）与纯核 Lean 4 真内核反空真门禁", allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lean = sub.add_parser("check-lean", help="对纯核 Lean 4 骨架执行词法预检（失败即短路）；显式加 --run-lean 启用受控真内核 KernelAudit 审计", allow_abbrev=False)
    p_lean.add_argument("--profile", default="cae", choices=(*PROFILES, "sequent"), help="公理档位：core 核验 LogicCore；cae 核验历史 4 份骨架；sequent 核验 0/1/2M/2E 四份标准签名库")
    p_lean.add_argument("--lean-dir", default="", help="自定义 .lean 文件目录（默认同技能 lean/）")
    p_lean.add_argument("--run-lean", action="store_true", help="强制执行受控真内核编译、内核重放与全常量公理校验（未安装或失败均硬阻断）")
    p_lean.add_argument("--lean-cmd", default="", help="显式指定本机 lean 可执行文件路径")
    p_lean.add_argument("--wsl-lean", action="store_true", help="需配合 --run-lean 使用：在 Windows 端显式经由 WSL2 查找 PATH 或 ~/.elan/bin/lean 执行真内核核验")

    p_init = sub.add_parser("init", help="初始化公理审查单（--profile core 适用通用外生目标工程与软件；--profile cae 适用科学计算与 PDE 建模）", allow_abbrev=False)
    p_init.add_argument("--profile", default="cae", choices=PROFILES, help="公理审查档位：core（通用第一层 L0-L3）或 cae（五态 S0-S4，默认 cae）")
    p_init.add_argument("--case", required=True, help="审查单 JSON 输出路径")
    p_init.add_argument("--project-root", required=True, help="待审项目根目录")
    p_init.add_argument("--subject", required=True, help="待审系统、模块、模型或命题名称")
    p_init.add_argument("--claim", default="", help="待审核心宣称（缺省同 --subject）")
    p_init.add_argument("--caller", default="", help="可选发起客户端标识（antigravity/codex/claude/dsh；缺省自动识别或留空）")
    p_init.add_argument("--lean-dir", default="", help="自定义 .lean 文件目录")
    p_init.add_argument("--force", action="store_true", help="允许覆盖已有无冲突历史的初稿审查单")

    p_adv = sub.add_parser("advance", help="按单向序位提交当前关口判定与客观见证", allow_abbrev=False)
    p_adv.add_argument("--case", required=True, help="审查单 JSON 路径")
    p_adv.add_argument("--stage", required=True, choices=ALL_STAGES, help="待推进关口（core 为 L0-L3；cae 为 S0-S4）")
    p_adv.add_argument("--payload", required=True, help="包含判定与客观见证的 JSON 文件路径")
    p_adv.add_argument("--project-root", default="", help="可选跨端重定位项目根目录（覆盖审查单原记录路径）")
    p_adv.add_argument("--lean-dir", default="", help="自定义 .lean 文件目录")
    p_adv.add_argument("--run-lean", action="store_true", help="强制执行受控 Lean 真内核核验（支持本机或配合 --wsl-lean 经 WSL2 执行，失败硬阻断）")
    p_adv.add_argument("--lean-cmd", default="", help="显式指定本机 lean 可执行文件路径")
    p_adv.add_argument("--wsl-lean", action="store_true", help="需配合 --run-lean 使用：在 Windows 端显式经由 WSL2 查找 PATH 或 ~/.elan/bin/lean 执行真内核核验")
    p_adv.add_argument("--allow-probe-exec", action="store_true", help="允许实时运行 payload 中声明的 probe_exec 探针命令")

    p_res = sub.add_parser("resolve", help="在冲突吸收态或 HOLD_L2/HOLD_S3 未定态执行合法出边", allow_abbrev=False)
    p_res.add_argument("--case", required=True, help="审查单 JSON 路径")
    p_res.add_argument("--action", required=True, choices=("rebase_ontology", "downgrade_claim", "declare_undetermined"), help="合法出边动作")
    p_res.add_argument("--project-root", default="", help="可选跨端重定位项目根目录（供 declare_undetermined 核验上游新鲜度）")
    p_res.add_argument("--new-ontology", default="", help="rebase_ontology 时的新构造本体说明")
    p_res.add_argument("--emit-rebased-case", default="", help="rebase_ontology 时可选生成的新审查单路径（严禁与 --case 同路径）")
    p_res.add_argument("--emit-downgraded-case", default="", help="downgrade_claim 时可选生成的新降格审查单路径（严禁与 --case 同路径）")
    p_res.add_argument("--lean-dir", default="", help="建新子单或核验 Lean 见证时的自定义 .lean 目录")
    p_res.add_argument("--force", action="store_true", help="允许子单路径覆盖已存在的无冲突历史文件")
    p_res.add_argument("--new-claim", default="", help="downgrade_claim 时的新概念与新命题声明")
    p_res.add_argument("--stripped-claims", action="append", default=[], help="downgrade_claim 时剥离的原宣称项（可多次传）")
    p_res.add_argument("--nonconvergence-tag", default="", help="downgrade_claim 时附加的失收敛或范围收缩标记")
    p_res.add_argument("--rationale", required=True, help="迁移依据说明")

    p_fb = sub.add_parser("feedback", help="登记反例或演进反哺建议（内置防泄漏与防跨层倒灌静态守卫）", allow_abbrev=False)
    p_fb.add_argument("--case", required=True, help="审查单 JSON 路径")
    p_fb.add_argument("--target-layer", required=True, choices=sorted(FEEDBACK_LAYERS), help="目标演进层级")
    p_fb.add_argument("--violated-axiom", required=True, help="违反的公理条款或门禁规则编号（如 一.8 / 2M.三.1）")
    p_fb.add_argument("--summary", required=True, help="脱敏抽象最小形式与改进要点简述")
    p_fb.add_argument("--rationale", required=True, help="实战依据")
    p_fb.add_argument("--preconditions", action="append", default=[], help="适用前置条件（可多次传）")
    p_fb.add_argument("--contraindications", action="append", default=[], help="禁适用反指征（可多次传）")
    p_fb.add_argument("--logic-counterexample", default="", help="当 --target-layer 为 1 或 1.5 时必填的严格逻辑反例依据（有限反模型或 Lean 反例）")
    p_fb.add_argument("--proposed-artifact", default="", help="拟补齐的新定理、探针或条款")

    p_exp = sub.add_parser("export-packet", help="导出纯数据净室盲审复演包（manifest.json + blobs/<sha256>，机械派生全文件与文件树清单）", allow_abbrev=False)
    p_exp.add_argument("--case", required=True, help="审查单 JSON 路径")
    p_exp.add_argument("--output-dir", required=True, help="复演包纯净输出目录")
    p_exp.add_argument("--stage", default="", choices=("", *ALL_STAGES), help="可选单关按需导包（省略则导出整单汇聚包）")
    p_exp.add_argument("--project-root", default="", help="可选跨端重定位项目根目录")
    p_exp.add_argument("--lean-dir", default="", help="自定义 .lean 文件目录")
    p_exp.add_argument("--include-path", action="append", default=[], help="按 insufficient_context 补充纳入的仓内相对文件路径（可多次传）")
    p_exp.add_argument("--portfolio", default="", help="可选多案组合账本路径（自动排除兄弟案卷与组合账本自身，防止文件树漂移与自评泄漏）")
    p_exp.add_argument("--exclude-sibling-case", action="append", default=[], help="可选显式排除的兄弟案卷路径（可多次传）")
    p_exp.add_argument("--force", action="store_true", help="允许覆写已有纯净复演包目录（须仅含验签通过的 manifest.json 与可选 blobs/）")

    p_ver = sub.add_parser("verify-replay", help="验签 cae_harness --clean-room 净室复演回执并按双正交轴升格 VERIFIED 终态", allow_abbrev=False)
    p_ver.add_argument("--case", required=True, help="审查单 JSON 路径")
    p_ver.add_argument("--packet", required=True, help="由 export-packet 生成的复演包目录")
    p_ver.add_argument("--receipt", required=True, help="cae_harness --clean-room 产出的外部净室回执 JSON 文件")
    p_ver.add_argument("--project-root", default="", help="可选跨端重定位项目根目录")
    p_ver.add_argument("--harness-plan-dir", default="", help="cae_harness 状态目录路径（整单升格必填，只读交叉核验票据与 reconcile 账本）")
    p_ver.add_argument("--ticket-id", default="", help="可选显式指定获批的 cae_harness 票据 ID（用于与净室包路径/摘要强绑定核验）")
    p_ver.add_argument("--generator-session-id", default="", help="主会话 ID（整单升格必填，用于阻断同上下文自签）")
    p_ver.add_argument("--generator-model-family", default="", help="主会话模型族标识（用于同源模型族提醒）")
    p_ver.add_argument("--allow-probe-exec", action="store_true", help="允许对本地案卷已锁定的 execute=true 探针终态重跑验签（绝不执行包内命令）")
    p_ver.add_argument("--run-lean", action="store_true", help="若全单含 ast_only 定理见证，现场运行真内核编译校验")
    p_ver.add_argument("--lean-dir", default="", help="自定义 .lean 文件目录")
    p_ver.add_argument("--lean-cmd", default="", help="显式指定本机 lean 可执行文件路径")
    p_ver.add_argument("--wsl-lean", action="store_true", help="需配合 --run-lean 使用：在 Windows 端显式经由 WSL2 查找 PATH 或 ~/.elan/bin/lean 执行真内核核验")

    p_rep = sub.add_parser("report", help="生成结构化与 Markdown 公理审查报告（现场重算全链双哈希与复演新鲜度）", allow_abbrev=False)
    p_rep.add_argument("--case", required=True, help="审查单 JSON 路径")
    p_rep.add_argument("--project-root", default="", help="可选跨端重定位项目根目录（覆盖审查单原记录路径）")
    p_rep.add_argument("--output-md", default="", help="可选 Markdown 审计报告输出路径")
    p_rep.add_argument("--lean-dir", default="", help="自定义 .lean 文件目录")
    p_rep.add_argument("--run-lean", action="store_true", help="报告中强制执行受控 Lean 真内核核验（支持本机或配合 --wsl-lean 经 WSL2 执行）")
    p_rep.add_argument("--lean-cmd", default="", help="显式指定本机 lean 可执行文件路径")
    p_rep.add_argument("--wsl-lean", action="store_true", help="需配合 --run-lean 使用：在 Windows 端显式经由 WSL2 查找 PATH 或 ~/.elan/bin/lean 执行真内核核验")
    p_rep.add_argument("--require-verified", action="store_true", help="强制要求审查单处于未失活的 VERIFIED_NO_T 或 VERIFIED_T_ASSERTED，否则返回退出码 2")
    p_rep.add_argument("--require-t-asserted", action="store_true", help="强制要求审查单处于未失活的 VERIFIED_T_ASSERTED（PASSED_ALL_GATES），否则返回退出码 2")
    p_rep.add_argument("--readonly", action="store_true", help="只读模式：禁止创建锁文件或将失活标记写回磁盘")
    p_rep.add_argument("--allow-probe-exec", action="store_true", help="仅在配合 --require-verified 或 --require-t-asserted 时生效，于终态哈希下现场重跑本地已锁定探针")

    p_pi = sub.add_parser("portfolio-init", help="初始化第二层 2B / 一.9 多命题并存冲突核组合账本", allow_abbrev=False)
    p_pi.add_argument("--portfolio", required=True, help="组合账本 JSON 输出路径")
    p_pi.add_argument("--project-root", required=True, help="课题根目录")
    p_pi.add_argument("--subject", required=True, help="被审论文或系统总名称")
    p_pi.add_argument("--force", action="store_true", help="允许覆写已有组合账本")

    p_pr = sub.add_parser("portfolio-register", help="向多命题组合账本登记单案及跨案依赖/互斥/并列关系", allow_abbrev=False)
    p_pr.add_argument("--portfolio", required=True, help="组合账本 JSON 路径")
    p_pr.add_argument("--project-root", default="", help="可选重定位课题根目录")
    p_pr.add_argument("--claim-id", required=True, help="主张唯一 ID")
    p_pr.add_argument("--claim-kind", required=True, choices=("core_proposition", "carrier_erratum", "auxiliary_lemma"), help="主张分类")
    p_pr.add_argument("--case", required=True, help="关联单案 JSON 路径")
    p_pr.add_argument("--depends-on", action="append", default=[], help="依赖的上游主张 ID（可多次传）")
    p_pr.add_argument("--mutually-exclusive", action="append", default=[], help="互斥主张 ID（可多次传）")
    p_pr.add_argument("--juxtaposed", action="append", default=[], help="逻辑并列主张 ID（可多次传）")
    p_pr.add_argument("--note", default="", help="可选备注")

    p_pc = sub.add_parser("portfolio-check", help="确定性核验多命题组合账本（逐案新鲜度、DAG无环、冲突传染、互斥拦截）", allow_abbrev=False)
    p_pc.add_argument("--portfolio", required=True, help="组合账本 JSON 路径")
    p_pc.add_argument("--project-root", default="", help="可选重定位课题根目录")
    p_pc.add_argument("--lean-dir", default="", help="自定义 .lean 目录")
    p_pc.add_argument("--readonly", action="store_true", help="只读模式（不创建锁文件）")

    p_prep = sub.add_parser("portfolio-report", help="按层 2B.2 显式外部偏好序输出多命题公理审查汇总报告", allow_abbrev=False)
    p_prep.add_argument("--portfolio", required=True, help="组合账本 JSON 路径")
    p_prep.add_argument("--project-root", default="", help="可选重定位课题根目录")
    p_prep.add_argument("--lean-dir", default="", help="自定义 .lean 目录")
    p_prep.add_argument("--output-md", default="", help="可选 Markdown 汇总报告输出路径")
    p_prep.add_argument("--force", action="store_true", help="若 --output-md 已存在，允许覆盖写入")
    p_prep.add_argument("--readonly", action="store_true", help="只读模式（不创建锁文件）")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "check-lean": cmd_check_lean,
        "init": cmd_init,
        "advance": cmd_advance,
        "resolve": cmd_resolve,
        "feedback": cmd_feedback,
        "export-packet": cmd_export_packet,
        "verify-replay": cmd_verify_replay,
        "report": cmd_report,
        "portfolio-init": cmd_portfolio_init,
        "portfolio-register": cmd_portfolio_register,
        "portfolio-check": cmd_portfolio_check,
        "portfolio-report": cmd_portfolio_report,
    }
    try:
        if bool(getattr(args, "wsl_lean", False)) and not bool(getattr(args, "run_lean", False)):
            raise GateError("INVALID_ARG", "--wsl-lean 必须配合 --run-lean 使用，不能单独传入")
        return dispatch[args.cmd](args)
    except GateError as exc:
        print(json.dumps({
            "ok": False,
            "error_code": exc.code,
            "error": exc.message,
            **({"details": exc.details} if exc.details else {}),
        }, ensure_ascii=False, indent=2))
        return 2
    except OSError as exc:
        print(json.dumps({
            "ok": False,
            "error_code": "IO_ERROR",
            "error": str(exc),
        }, ensure_ascii=False, indent=2))
        return 2


__all__ = [
    "ALL_STAGES",
    "FEEDBACK_LAYERS",
    "PROFILES",
    "GateError",
    "audit_lean_suite",
    "build_parser",
    "cmd_advance",
    "cmd_check_lean",
    "cmd_export_packet",
    "cmd_feedback",
    "cmd_init",
    "cmd_report",
    "cmd_resolve",
    "cmd_verify_replay",
    "cmd_portfolio_init",
    "cmd_portfolio_register",
    "cmd_portfolio_check",
    "cmd_portfolio_report",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())

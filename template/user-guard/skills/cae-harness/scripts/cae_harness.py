#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""cae_harness - 科学计算与 CAE 静态防伪门禁与对等工兵薄驱动入口。

在 V6.0.0 架构下，cae_harness 聚焦提供毫秒级直接拉起的静态防伪门禁三件套
（check-grounding、coverage_gate、release_gate）与四端对等工兵（peer_agent）转发入口，
彻底解除对已退役重型外置调度层的强依赖。
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

# 安全导入 _harness 内部基础纯标准库模块
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

try:
    from _harness.config import (
        EXIT_CODES,
        HarnessError,
        IGNORED_DIRS,
        _atomic_json,
        _is_link,
        detect_workspace_mode,
    )
    from _harness.grounding import (
        audit_doc_grounding,
        cmd_check_grounding,
    )
    from _harness.upstream_audit import (
        _collect_upstream_release_sync,
        audit_svg_geometry,
    )
except ImportError:
    # 兼容直接从相对路径加载
    pkg_init = _SCRIPTS_DIR / "_harness" / "__init__.py"
    if pkg_init.is_file():
        import _harness.config as _cfg
        import _harness.grounding as _grd
        EXIT_CODES = _cfg.EXIT_CODES
        HarnessError = _cfg.HarnessError
        IGNORED_DIRS = _cfg.IGNORED_DIRS
        _atomic_json = _cfg._atomic_json
        _is_link = _cfg._is_link
        detect_workspace_mode = _cfg.detect_workspace_mode
        audit_doc_grounding = _grd.audit_doc_grounding
        cmd_check_grounding = _grd.cmd_check_grounding
        import _harness.upstream_audit as _ua
        _collect_upstream_release_sync = _ua._collect_upstream_release_sync
        audit_svg_geometry = _ua.audit_svg_geometry
    else:
        raise


def _delegate_script(script_name: str, args: Sequence[str]) -> int:
    """调用同目录下的独立门禁或工兵脚本。"""
    script_path = _SCRIPTS_DIR / script_name
    if not script_path.is_file():
        sys.stderr.write(f"找不到目标脚本: {script_path}\n")
        return 1
    mod_name = script_path.stem
    spec = importlib.util.spec_from_file_location(mod_name, script_path)
    if spec is None or spec.loader is None:
        sys.stderr.write(f"无法加载脚本模块: {script_path}\n")
        return 1
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    main_fn = getattr(mod, "main", None)
    if callable(main_fn):
        res = main_fn(list(args))
        return int(res) if isinstance(res, int) else 0
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    """构建 cae_harness CLI 命令行解析器。"""
    parser = argparse.ArgumentParser(
        prog="cae_harness.py",
        description="科学计算、CAE 与系统软件工程防伪静态门禁及跨端对等工兵入口。",
    )
    subparsers = parser.add_subparsers(dest="subcommand", help="子命令")

    # 1. check-grounding 事实校核与数值守恒门禁
    cg = subparsers.add_parser("check-grounding", help="文档受众、脱敏与论文数值/定理守恒门禁核验")
    cg.add_argument("--target", default=".", help="审计目标文件或目录路径 (默认当前目录)")
    cg.add_argument("--root", default="", help="课题/仓库根目录路径 (默认由 target 推导)")
    cg.add_argument("--base-ref", default="", help="Git 基线引用 (分支、tag 或 commit sha)")
    cg.add_argument("--diff-ref", default="", help="Git 目标比较引用 (留空默认工作区)")
    cg.add_argument("--before", default="", help="对比前基线文件快照路径")
    cg.add_argument("--allow-diff-updates", action="store_true", help="允许差异行更新而免阻断")
    cg.add_argument("--allow-from-file", action="append", default=[], help="允许包含豁免词列表的文件")
    cg.add_argument("--strict", action="store_true", help="严格门禁模式：有违规项则返回退出码 2")
    cg.add_argument("--doc-hygiene", action="store_true", help="执行文档规范与词法一致性检查")
    cg.add_argument("--hygiene-only", action="store_true", help="仅执行文档规范检查，跳过数值守恒")
    cg.add_argument("--mode", default="auto", choices=["auto", "doc", "paper", "axioms"], help="核验领域模型模式")
    cg.add_argument("--output", default="", help="结构化结果输出 JSON 文件路径")

    # 2. coverage_gate 算例与图件覆盖门禁
    subparsers.add_parser("coverage-gate", help="算例矩阵与图件覆盖门禁 (别名 coverage_gate)")
    subparsers.add_parser("coverage_gate", help="算例矩阵与图件覆盖门禁")

    # 3. release_gate 发版核验门禁
    subparsers.add_parser("release-gate", help="发版与多源版本核验门禁 (别名 release_gate)")
    subparsers.add_parser("release_gate", help="发版与多源版本核验门禁")

    # 4. peer-agent 四端对等工兵驱动
    subparsers.add_parser("peer-agent", help="四端真实账号对称互调工兵 (别名 peer_agent)")
    subparsers.add_parser("peer_agent", help="四端真实账号对称互调工兵")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI 主入口。"""
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if not raw_args:
        build_arg_parser().print_help()
        return 0

    sub = raw_args[0]
    remainder = raw_args[1:]

    if sub in ("coverage_gate", "coverage-gate"):
        return _delegate_script("coverage_gate.py", remainder)

    if sub in ("release_gate", "release-gate"):
        return _delegate_script("release_gate.py", remainder)

    if sub in ("peer_agent", "peer-agent"):
        return _delegate_script("peer_agent.py", remainder)

    if sub == "check-grounding":
        parser = build_arg_parser()
        args = parser.parse_args(raw_args)
        return cmd_check_grounding(args)

    # 默认兜底使用 build_arg_parser
    parser = build_arg_parser()
    args = parser.parse_args(raw_args)
    if args.subcommand == "check-grounding":
        return cmd_check_grounding(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

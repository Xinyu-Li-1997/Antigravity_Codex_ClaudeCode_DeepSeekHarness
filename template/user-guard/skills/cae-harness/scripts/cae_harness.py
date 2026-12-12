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
        discover_installed_models,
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
        discover_installed_models = _ua.discover_installed_models
    else:
        raise


def cmd_discover_models(args: argparse.Namespace) -> int:
    """列出命令行程序、模型目录和配置候选，保留各自的证据来源。"""
    repo_root = getattr(args, "root", None) or None
    data = discover_installed_models(repo_root=Path(repo_root) if repo_root else None)
    out_file = getattr(args, "output", "")
    if out_file:
        _atomic_json(Path(out_file), data)
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print("=== 四端模型与客户端自动发现结果 (4-Client Discovery) ===")
        print(f"探测时间 {data['timestamp']}。未调用模型，账号权限与可用额度未经验证。")
        clients = data.get("clients", {})
        for cname, cinfo in clients.items():
            executable = cinfo["cli_version"] or ("版本未核实" if cinfo["installed"] else "未发现")
            print(f"- {cname}  CLI {executable}（{cinfo['cli_status']}），"
                  f"缓存生成版本 {cinfo['cache_client_version'] or '未知'}")
            if cinfo["version_conflict"]:
                choices = [f"{item['source']} {item['version'] or '未知'}"
                           for item in cinfo["cli_candidates"]]
                print("  检出多个版本，程序候选为 " + "、".join(choices))
            for evidence, label in (("local_catalog", "本机目录"), ("client_config", "客户端配置"),
                                    ("provider_config", "供应商配置"), ("profile_candidate", "基线候选")):
                models = [m["slug"] for m in cinfo["models"] if m["evidence"] == evidence]
                if models:
                    print(f"  {label}（{len(models)} 项） " + "、".join(models))
            if cinfo["issues"]:
                print("  需复核 " + "、".join(cinfo["issues"]))
        if data["issues"]:
            print("配置需复核 " + "、".join(data["issues"]))
    return 0


def _load_sync_mirror() -> Any:
    """只使用本技能安装副本或同一插件的实现。"""
    if (_SCRIPTS_DIR / "_harness/sync_mirror.py").is_file():
        from _harness import sync_mirror
    else:
        hooks = _SCRIPTS_DIR.parents[2] / "hooks"
        if not (hooks / "_lib/sync_mirror.py").is_file():
            raise ImportError("缺少本端同步模块，请重新安装 cae-harness")
        sys.path.insert(0, str(hooks))
        try:
            from _lib import sync_mirror
            if Path(sync_mirror.__file__).resolve() != (hooks / "_lib/sync_mirror.py").resolve():
                raise ImportError("镜像实现来源与插件不符")
        finally:
            sys.path.pop(0)
    return sync_mirror


def cmd_sync_mirror(args: argparse.Namespace) -> int:
    run_sync_mirror = _load_sync_mirror().run_sync_mirror
    dest_val = getattr(args, "dest", "")
    target_dir = Path(dest_val).expanduser() if dest_val else None
    tag_val = getattr(args, "machine_tag", "") or None
    root_val = getattr(args, "root", "")
    repo_root = Path(root_val).expanduser() if root_val else None
    dry_run = bool(getattr(args, "dry_run", False))
    full = bool(getattr(args, "full", False))

    res = run_sync_mirror(
        repo_root=repo_root,
        target_dir=target_dir,
        machine_tag=tag_val,
        full=full,
        include_home=getattr(args, "include_home", False),
        include_cards=getattr(args, "include_cards", False),
        dry_run=dry_run,
    )

    if getattr(args, "json", False) or not sys.stdout.isatty():
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print("=== 全四端云盘动静分离提纯镜像结果 (Sync Mirror) ===")
        print(f"状态: {res.get('status')} | 机器标签: {res.get('machine_tag')}")
        if res.get("status") == "skipped":
            print(f"跳过原因: {res.get('reason')}")
        else:
            print(f"云盘目录: {res.get('cloud_sync_dir')}")
            print(f"提纯对话数: {res.get('conversations_count', 0)}")
            print(f"汇聚工件数: {res.get('artifacts_count', 0)}")
            print(f"课题与技能: {res.get('project_files_count', 0)}")
            print(f"CC Switch 卡片: {res.get('cc_switch_cards_count', 0)}")
            print(f"总计导出: {res.get('total_exported', 0)}")
    return 0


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
    cg.add_argument("--mode", default="auto", choices=["auto", "software", "doc", "paper", "axioms"], help="文稿模式，doc 为 software 的别名，公理请使用 axiom_gate.py")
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

    # 5. discover-models 模型与客户端自动发现
    for dm_cmd in ("discover-models", "discover_models"):
        dm = subparsers.add_parser(dm_cmd, help="只读探测四端本机真实模型表、CLI 版本与新特性信号")
        dm.add_argument("--json", action="store_true", help="以 JSON 格式输出发现结果")
        dm.add_argument("--root", default="", help="仓库根目录路径 (默认自动探测)")
        dm.add_argument("--output", default="", help="保存结果至指定 JSON 文件路径")

    # 6. sync-mirror 全四端云盘动静分离提纯镜像器
    for sm_cmd in ("sync-mirror", "sync_mirror"):
        sm = subparsers.add_parser(sm_cmd, help="全四端云盘动静分离提纯镜像器")
        sm.add_argument("--dest", "--target-dir", dest="dest", default="", help="云盘同步目标根目录 (默认由配置或环境变量读取)")
        sm.add_argument("--machine-tag", default="", help="机器标签 (默认读取配置或环境变量，缺省 desktop)")
        sm.add_argument("--include-home", action="store_true", help="显式包含宿主历史与工件")
        sm.add_argument("--include-cards", action="store_true", help="附加供应商卡片允许字段")
        sm.add_argument("--full", action="store_true", help="全量导出模式 (默认增量模式)")
        sm.add_argument("--dry-run", action="store_true", help="空跑探测模式 (不实际写盘)")
        sm.add_argument("--root", default="", help="课题仓库根目录路径 (默认自动探测)")
        sm.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")

    for name in ("plan", "task"):
        subparsers.add_parser(name, help="独立复演包审批与只读复演")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI 主入口。"""
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if not raw_args:
        build_arg_parser().print_help()
        return 0

    sub = raw_args[0]
    remainder = raw_args[1:]
    if sub in ("plan","task"):
        import packet_review
        return packet_review.main(raw_args)

    if sub in ("coverage_gate", "coverage-gate"):
        return _delegate_script("coverage_gate.py", remainder)

    if sub in ("release_gate", "release-gate"):
        return _delegate_script("release_gate.py", remainder)

    if sub in ("peer_agent", "peer-agent"):
        return _delegate_script("peer_agent.py", remainder)

    # 默认兜底使用 build_arg_parser
    parser = build_arg_parser()
    args = parser.parse_args(raw_args)
    if args.subcommand == "check-grounding":
        if args.mode == "axioms":
            parser.error("公理核验请使用 cae-axioms 的 axiom_gate.py 或 axiom_kernel.py")
        if args.mode == "doc":
            args.mode = "software"
        return cmd_check_grounding(args)

    if args.subcommand in ("discover-models", "discover_models"):
        return cmd_discover_models(args)

    if args.subcommand in ("sync-mirror", "sync_mirror"):
        try:
            return cmd_sync_mirror(args)
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            print(json.dumps({"ok": False, "status": "error", "error":type(exc).__name__}))
            return 2

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

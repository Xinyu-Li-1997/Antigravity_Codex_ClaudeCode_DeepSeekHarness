#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五客户端统一配置安装、只读一致性核对与全量环境核查入口脚本（Python 3.14+ 纯标准库）。"""

from __future__ import annotations

import sys

# 在导入任何仓内模块之前禁写 __pycache__，避免只读 --audit-upgrade 污染工作树
sys.dont_write_bytecode = True

if sys.version_info < (3, 14):
    sys.stderr.write(
        f"[!] 需要 Python 3.14+（当前 {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}）。\n"
        "    请运行 `uv python install 3.14`，或使用 `install.ps1` 与 `install.sh` 自动定位独立 Python 3.14。\n"
    )
    raise SystemExit(2)

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l0_core import core
from runtime.l3_meta import charter_check, deploy, evolve, probe, runtime_panorama

core.ensure_utf8_stdio()


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Antigravity、Codex、Claude Code、DeepSeek Harness 与 OpenCode 五客户端轻量配置安装器")
    p.add_argument(
        "--app",
        default="all",
        metavar="TARGETS",
        help="目标客户端：all（默认）、antigravity（或 agy）、codex、claude、dsh、opencode（或 oc），支持逗号分隔组合（兼容历史别名 both）",
    )
    p.add_argument("--dry-run", action="store_true", help="只读预演，不写入宿主机配置")
    p.add_argument("--yes", action="store_true", help="跳过交互确认直接执行")
    p.add_argument("--skip-test", action="store_true", help="跳过安装前离线自测")
    p.add_argument("--runtime-only", action="store_true", help="仅安装运行期配置（规则、钩子、cae-interop 与 cae-history），跳过 cae-axioms、cae-numerical 与 cae-writing")
    p.add_argument("--no-zotero", action="store_true", help="跳过 Zotero MCP 自动探测补齐")
    actions = p.add_mutually_exclusive_group()
    actions.add_argument("--probe-apps", action="store_true", help="只读探测五端 CLI、CC Switch 与 Zotero MCP 状态并输出 JSON")
    actions.add_argument("--audit-upgrade", action="store_true", help="只读核对五端受管文件差异与历史遗留文件并输出 JSON")
    actions.add_argument("--full-scan", action="store_true", help="只读全面检查五端安装状态、公开最新版本、CC Switch 配置、更新适配与模型建议")
    p.add_argument("--offline", action="store_true", help="配合 --full-scan 使用：跳过联网查询，仅核对本机与仓库基线")
    p.add_argument("--local-only", action="store_true", help="仅在当前宿主侧执行（适用于安装、卸载、--audit-upgrade 与 --full-scan），不跨侧联动 WSL")
    actions.add_argument("--verify-charter", action="store_true", help="运行仓库规范核验脚本，检查 CHARTER.md 规定的八项基本规范")
    actions.add_argument("--export-panorama", action="store_true", help="导出或核对架构流程图与形式核验流程图两张静态 SVG")
    p.add_argument("--check", action="store_true", help="配合 --export-panorama 使用：仅核对现有静态 SVG 是否与生成脚本一致")
    p.add_argument("--panorama-output", default=None, help="配合 --export-panorama 使用：单独指定架构流程图 .svg 的输出或核对路径（指定后仅处理架构流程图）")
    actions.add_argument("--uninstall", action="store_true", help="精确卸载受管文件与受管规则区段（保留区段外自定义规则与 fleet_profile.local.json）")
    p.add_argument("--target-dir", help="Antigravity 插件安装目录（默认 ~/.gemini/config/plugins/user-guard）")
    p.add_argument("--codex-home", help="Codex 配置目录（默认 ~/.codex）")
    p.add_argument("--claude-home", help="Claude Code 配置目录（默认 ~/.claude）")
    p.add_argument("--dsh-home", help="DeepSeek Harness 配置目录（默认 ~/.dsh）")
    p.add_argument("--opencode-home", help="OpenCode 配置目录（默认 ~/.config/opencode，优先遵循 OPENCODE_CONFIG_DIR）")
    return p


_RUNTIME_ONLY_TEST_TARGETS: tuple[str, ...] = (
    "tests.test_l0_core",
    "tests.test_l1_continuity",
    "tests.test_l1_extra",
    "tests.test_l2_interop",
    "tests.test_l2_extra",
    "tests.test_history",
    "tests.test_history_extra",
    "tests.test_l3_meta_install",
    "tests.test_l3_extra",
    "tests.test_repo_hygiene",
    "tests.test_evolve_and_charter.TestRuntimeEvolveAndGuards",
)


def _run_offline_tests(*, runtime_only: bool = False) -> bool:
    tests_dir = REPO_ROOT / "tests"
    if not tests_dir.is_dir():
        return True
    cmd = [sys.executable, "-B", "-X", "utf8", "-m", "unittest"]
    if runtime_only:
        cmd.extend(_RUNTIME_ONLY_TEST_TARGETS)
    else:
        cmd.extend(["discover", "-s", str(tests_dir)])
    proc = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout + proc.stderr)
        return False
    return True


def _resolve_safe_wsl() -> str | None:
    return probe.safe_which("wsl")


def _should_cascade_wsl(args: argparse.Namespace, *, sandbox: bool) -> bool:
    return os.name == "nt" and not sandbox and not args.local_only and bool(_resolve_safe_wsl())


def _run_wsl_cascade(extra_args: list[str], *, timeout: int = 90) -> dict[str, Any]:
    wsl_exe = _resolve_safe_wsl()
    if not wsl_exe:
        return {"ok": False, "returncode": -1, "error": "wsl_not_found"}
    cmd = [wsl_exe, "--cd", str(REPO_ROOT), "-e", "bash", "./install.sh", *extra_args]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "returncode": -1, "error": type(exc).__name__}

    parsed = core.extract_trailing_json_object(proc.stdout)
    if proc.returncode != 0 or parsed is None:
        raw_err = (proc.stderr or proc.stdout or "wsl_cascade_failed").strip()[:4096]
        err = evolve.redact_secret_tokens(raw_err)[:240]
        return {"ok": False, "returncode": proc.returncode, "error": err, "result": parsed}
    ok = parsed.get("ok") is True
    if "--audit-upgrade" in extra_args and "ok" not in parsed:
        summary = parsed.get("summary")
        ok = isinstance(summary, dict) and summary.get("all_aligned") is True
    out: dict[str, Any] = {"ok": ok, "returncode": proc.returncode, "result": parsed}
    if "dry_run" in parsed:
        out["dry_run"] = parsed["dry_run"]
    return out


def _wsl_dry_run_aligned(wsl_res: dict[str, Any], expected_dry_run: bool) -> bool:
    if "dry_run" in wsl_res:
        raw_dr = wsl_res.get("dry_run")
    elif isinstance(wsl_res.get("result"), dict) and "dry_run" in wsl_res["result"]:
        raw_dr = wsl_res["result"].get("dry_run")
    else:
        return False
    return isinstance(raw_dr, bool) and bool(raw_dr) == bool(expected_dry_run)


def _wsl_options(args: argparse.Namespace) -> list[str]:
    expanded = deploy.expand_apps(args.app)
    norm_app = "all" if tuple(expanded) == deploy.ALL_CLIENTS else ",".join(expanded)
    flags = ["--app", norm_app, "--local-only"]
    if args.runtime_only and not args.uninstall:
        flags.append("--runtime-only")
    if args.no_zotero and not args.uninstall:
        flags.append("--no-zotero")
    return flags


def _main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if (args.check or args.panorama_output is not None) and not args.export_panorama:
        raise ValueError("--check 和 --panorama-output 须与 --export-panorama 一同使用")
    if args.panorama_output is not None and not args.panorama_output.strip():
        raise ValueError("--panorama-output 输出路径不能为空")
    if args.offline and not args.full_scan:
        raise ValueError("--offline 须与 --full-scan 一同使用")
    for option in ("target_dir", "codex_home", "claude_home", "dsh_home", "opencode_home"):
        value = getattr(args, option)
        if value is not None and not value.strip():
            raise ValueError(f"--{option.replace('_', '-')} 目录不能为空")
    targets = deploy.ClientTargets.resolve(
        target_dir=args.target_dir,
        codex_home=args.codex_home,
        claude_home=args.claude_home,
        dsh_home=args.dsh_home,
        opencode_home=args.opencode_home,
    )
    custom_targets = any((args.target_dir, args.codex_home, args.claude_home, args.dsh_home, args.opencode_home))
    clients = deploy.expand_apps(args.app)

    if args.probe_apps:
        print(json.dumps(probe.probe_apps(), ensure_ascii=False, indent=2))
        return 0

    if args.audit_upgrade:
        report = deploy.audit_upgrade(REPO_ROOT, targets, clients=clients, python_exe=sys.executable,
                                      runtime_only=args.runtime_only, no_zotero=args.no_zotero)
        if _should_cascade_wsl(args, sandbox=custom_targets):
            wsl_res = _run_wsl_cascade(["--audit-upgrade", *_wsl_options(args)], timeout=45)
            report["wsl"] = wsl_res
            remote = wsl_res.get("result")
            summary = remote.get("summary") if isinstance(remote, dict) else None
            wsl_aligned = wsl_res.get("ok") is True and isinstance(summary, dict) and summary.get("all_aligned") is True
            report["summary"]["wsl_all_aligned"] = wsl_aligned
            report["summary"]["dual_side_aligned"] = bool(report["summary"]["all_aligned"] and wsl_aligned)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.verify_charter:
        report = charter_check.verify_charter(REPO_ROOT)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    if args.export_panorama:
        args.check = args.check or args.dry_run
        raw_out = str(args.panorama_output or "").strip()
        if raw_out:
            res = runtime_panorama.export_or_check_panorama_svg(
                Path(raw_out),
                repo=REPO_ROOT,
                check=bool(args.check),
            )
            print(json.dumps(res, ensure_ascii=False))
            return 0 if res.get("ok") else 1

        rt_svg = REPO_ROOT / "docs" / "assets" / "runtime-architecture-panorama.svg"
        ax_svg = REPO_ROOT / "docs" / "assets" / "axiom-machine-panorama.svg"
        rt_res = runtime_panorama.export_or_check_panorama_svg(
            rt_svg,
            repo=REPO_ROOT,
            check=bool(args.check),
        )
        ax_cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py"),
            "export-panorama",
            "--output",
            str(ax_svg),
        ]
        if args.check:
            ax_cmd.append("--check")
        ax_proc = subprocess.run(
            ax_cmd,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        ax_ok = ax_proc.returncode == 0
        ok = bool(rt_res.get("ok")) and ax_ok
        print(
            json.dumps(
                {
                    "ok": ok,
                    "mode": "check" if args.check else "export",
                    "runtime_svg_output": str(rt_svg),
                    "runtime_svg_ok": bool(rt_res.get("ok")),
                    "axiom_svg_output": str(ax_svg),
                    "axiom_svg_ok": ax_ok,
                },
                ensure_ascii=False,
            )
        )
        return 0 if ok else 1

    if args.full_scan:
        report = evolve.full_scan(
            REPO_ROOT, targets, python_exe=sys.executable, offline=args.offline,
            local_only=args.local_only or custom_targets, app=args.app,
            runtime_only=args.runtime_only, no_zotero=args.no_zotero,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if custom_targets:
        overrides = dict(
            antigravity=args.target_dir,
            codex=args.codex_home,
            claude=args.claude_home,
            dsh=args.dsh_home,
            opencode=args.opencode_home,
        )
        if not all(overrides[c] for c in clients):
            raise ValueError("自定义安装目录时，须为每个选定客户端指定目录或通过 --app 缩小范围")
    if not args.dry_run and not args.yes and not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError("非交互安装或卸载须明确指定 --yes，可先运行 --dry-run")
    if not args.uninstall and not args.dry_run and not args.skip_test and not _run_offline_tests(runtime_only=args.runtime_only):
        sys.stderr.write("[!] 安装前离线单测未通过，已中止写入。\n")
        return 1

    cascade = _should_cascade_wsl(args, sandbox=custom_targets)
    flags = _wsl_options(args)
    flags += ["--uninstall"] if args.uninstall else ["--skip-test"]
    flags.append("--yes")
    if cascade and not args.dry_run:
        preview = _run_wsl_cascade([*flags, "--dry-run"])
        if not preview.get("ok") or not _wsl_dry_run_aligned(preview, True):
            if preview.get("ok") and not _wsl_dry_run_aligned(preview, True):
                preview = {**preview, "ok": False, "error": "wsl_dry_run_mismatch"}
            print(json.dumps({"ok": False, "wsl_preflight": preview}, ensure_ascii=False))
            return 1

    plan = None if args.uninstall else deploy.build_install_plan(
        REPO_ROOT, targets, clients=clients, python_exe=sys.executable,
        runtime_only=args.runtime_only, no_zotero=args.no_zotero,
    )
    if not args.dry_run and not args.yes:
        action = "卸载" if args.uninstall else "安装或升级"
        side = "当前系统和 WSL" if cascade else "当前系统"
        ans = input(f"确认在{side}{action}受管配置 ({', '.join(clients)})？[y/N] ").strip().lower()
        if ans not in ("y", "yes"):
            print("已取消。")
            return 0

    undo = deploy.ChangeSet()
    if plan is None:
        res = deploy.uninstall_clients(REPO_ROOT, targets, clients=clients, dry_run=args.dry_run,
                                       sandbox=False, undo=undo)
    else:
        res = deploy.apply_plan(plan, dry_run=args.dry_run, sandbox=False, undo=undo)
    if cascade:
        try:
            wsl_res = _run_wsl_cascade(
                [*flags, *(["--dry-run"] if args.dry_run else [])],
                timeout=90 if args.dry_run else 180,
            )
        except KeyboardInterrupt:
            res["ok"] = False
            res["interrupted"] = True
            if not args.dry_run:
                try:
                    undo.rollback()
                    res["local_rolled_back"] = True
                except RuntimeError as exc:
                    res["local_rolled_back"] = False
                    res["rollback_error"] = str(exc)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 130
        if wsl_res.get("ok") and not _wsl_dry_run_aligned(wsl_res, bool(args.dry_run)):
            wsl_res = {**wsl_res, "ok": False, "error": "wsl_dry_run_mismatch"}
        res["wsl_sync"] = wsl_res
        if not wsl_res.get("ok"):
            res["ok"] = False
            if not args.dry_run:
                try:
                    undo.rollback()
                    res["local_rolled_back"] = True
                except RuntimeError as exc:
                    res["local_rolled_back"] = False
                    res["rollback_error"] = str(exc)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

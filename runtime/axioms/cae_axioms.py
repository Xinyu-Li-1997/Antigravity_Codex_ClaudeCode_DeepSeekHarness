#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""基于 Lean 4.36.0 Init 的形式化公理与推导前提核验、标识符匿名化、课题基准文件检查与静态流程图导出入口。"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent
if (REPO_ROOT / "runtime" / "l0_core" / "core.py").is_file():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
elif str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    from runtime.l0_core import core
    from runtime.axioms import anchor_audit, meta_audit, panorama
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import anchor_audit  # type: ignore[no-redef]
    import core  # type: ignore[no-redef]
    import meta_audit  # type: ignore[no-redef]
    import panorama  # type: ignore[no-redef]

core.ensure_utf8_stdio()

_NEGATIVE_TRIGGER_BOUNDARY_RE = re.compile(
    r"(?:勿加载|切勿加载|严禁加载|无需加载|无需启用|不用于|不适用|勿在|Don't use|Do not use)"
)

_RETIRED_DOC_TOKENS: tuple[str, ...] = (
    "14 扇区",
    "1+5+6+2",
    ".lexlock.json",
    "check-ir",
    "export-packet",
    "audit-doc",
    "concepts.jsonl",
    "GeneratedLexicon.lean",
    "CoreSignatures.lean",
    "CaseWitnesses.lean",
    "axiom-machine-panorama.html",
)


def detect_upstream_repo_root() -> Path | None:
    candidates: list[Path] = [REPO_ROOT]
    seen: set[Path] = {REPO_ROOT}
    try:
        cwd = Path.cwd().resolve()
        for anc in (cwd, *cwd.parents):
            if anc not in seen:
                seen.add(anc)
                candidates.append(anc)
    except OSError:
        pass
    for cand in candidates:
        if not core.is_safe_local_path(cand):
            continue
        if (
            (cand / "CHARTER.md").is_file()
            and (cand / "template" / "skills" / "cae-axioms" / "lean" / "KernelMetaAudit.lean").is_file()
        ):
            return cand
    return None


def default_skill_root() -> Path:
    if (SCRIPT_DIR.parent / "lean" / "KernelMetaAudit.lean").is_file():
        return SCRIPT_DIR.parent
    tpl = REPO_ROOT / "template" / "skills" / "cae-axioms"
    if (tpl / "lean" / "KernelMetaAudit.lean").is_file():
        return tpl
    return SCRIPT_DIR.parent


def _fallback_panorama_temp_dir(*, create: bool = True) -> Path:
    subdir_name = f"cae-axioms-{os.getuid()}" if hasattr(os, "getuid") else "cae-axioms"
    tdir = Path(tempfile.gettempdir()) / subdir_name
    if core.is_reparse_or_link(tdir):
        raise ValueError(f"临时全貌输出目录不可为符号链接或重解析点: {tdir}")
    if not tdir.exists():
        if not create:
            return tdir
        tdir.mkdir(parents=True, mode=0o700, exist_ok=True)
        if os.name != "nt":
            os.chmod(tdir, 0o700)
    if os.name != "nt" and hasattr(os, "getuid"):
        st = tdir.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            raise ValueError(f"临时全貌输出目录类型或归属不安全: {tdir}")
        if (st.st_mode & 0o077) != 0 and not core._is_posix_drvfs_path(tdir):
            raise ValueError(f"临时全貌输出目录权限过宽: {tdir}")
    return tdir


def default_panorama_svg_output(*, create: bool = True) -> Path:
    upstream = detect_upstream_repo_root()
    if upstream is not None:
        return upstream / "docs" / "assets" / "axiom-machine-panorama.svg"
    return _fallback_panorama_temp_dir(create=create) / "axiom-machine-panorama.svg"


def _extract_skill_description(skill_text: str) -> str:
    lines = skill_text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return ""
    fm_lines: list[str] = []
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        fm_lines.append(ln)
    in_desc = False
    desc_parts: list[str] = []
    for ln in fm_lines:
        if not in_desc:
            m = re.match(r"^description:\s*(.*)$", ln)
            if m:
                rest = m.group(1).strip()
                if rest in (">-", ">", "|-", "|", ""):
                    in_desc = True
                else:
                    return rest.strip("\"'")
        else:
            if ln.startswith(("  ", "\t")):
                desc_parts.append(ln.strip())
            elif not ln.strip():
                continue
            else:
                break
    return " ".join(p for p in desc_parts if p).strip()


def verify_skill_bundle(skill_root: Path, *, lean_cmd: str = "") -> dict[str, Any]:
    """核验 KernelMetaAudit.lean 在 Lean 4.36.0 下零错误编译自检，以及规范文档和 SKILL.md 的一致性。"""
    errors: list[dict[str, Any]] = []
    kernel_lean = skill_root / "lean" / "KernelMetaAudit.lean"
    spec_md = skill_root / "references" / "formal-audit-spec.md"
    skill_md = skill_root / "SKILL.md"

    for label, fpath in (
        ("KernelMetaAudit.lean", kernel_lean),
        ("formal-audit-spec.md", spec_md),
        ("SKILL.md", skill_md),
    ):
        if not core.is_safe_local_path(fpath) or not core.win_fs_path(fpath).is_file():
            errors.append({"code": "MISSING_REQUIRED_FILE", "file": label, "path": str(fpath)})

    desc_len = 0
    if not errors:
        spec_text = core.read_bounded_bytes(spec_md, 2 * 1024 * 1024).decode("utf-8")
        skill_text = core.read_bounded_bytes(skill_md, 2 * 1024 * 1024).decode("utf-8")
        desc = _extract_skill_description(skill_text)
        desc_len = len(desc)
        if not desc or desc_len > 240:
            errors.append({"code": "INVALID_SKILL_DESCRIPTION_LENGTH", "length": desc_len, "max": 240})
        if not _NEGATIVE_TRIGGER_BOUNDARY_RE.search(desc):
            errors.append({"code": "MISSING_NEGATIVE_TRIGGER_BOUNDARY"})

        for doc_name, txt in (("formal-audit-spec.md", spec_text), ("SKILL.md", skill_text)):
            identifiers = set(re.findall(r"[A-Za-z0-9_]+", txt))
            if doc_name == "formal-audit-spec.md":
                for inv_code, _inv_title, _inv_desc in meta_audit.INVARIANTS_I1_I13:
                    if inv_code not in identifiers:
                        errors.append({"code": "MISSING_INVARIANT_IN_SPEC", "invariant": inv_code})
            for retired in _RETIRED_DOC_TOKENS:
                if retired in txt:
                    errors.append({"code": "RETIRED_TOKEN_RESIDUE", "doc": doc_name, "token": retired})
            for _prio, st_name, _sum in meta_audit.CLAIM_STATUS_LATTICE:
                if st_name not in identifiers:
                    errors.append({"code": "MISSING_CLAIM_STATUS_IN_DOC", "doc": doc_name, "status": st_name})
            for d_name, _d_desc in meta_audit.DELTA_STATUS_CATALOG:
                if d_name not in identifiers:
                    errors.append({"code": "MISSING_DELTA_STATUS_IN_DOC", "doc": doc_name, "status": d_name})

    aud_res = meta_audit.ensure_compiled_auditor(kernel_lean, lean_cmd=lean_cmd)
    self_check_ok = False
    if not aud_res.get("ok"):
        errors.append({
            "code": str(aud_res.get("rejection_code") or "AUDITOR_COMPILE_FAILED"),
            "detail": str(aud_res.get("error") or ""),
        })
    else:
        tc = aud_res["toolchain"]
        env = meta_audit._lean_runtime_env(tc, [aud_res["cache_dir"]])
        with meta_audit._auditor_use(aud_res):
            proc, err = meta_audit._run_subprocess([*aud_res["runner_cmd"], "--self-check"], env=env, timeout=150)
        sc_json = core.extract_trailing_json_object(proc.stdout if proc else "")
        if proc is not None and proc.returncode == 0 and isinstance(sc_json, dict) and sc_json.get("ok") is True:
            self_check_ok = True
        else:
            errors.append({
                "code": "AUDITOR_SELF_CHECK_FAILED",
                "detail": err or ((proc.stdout + "\n" + proc.stderr).strip() if proc else ""),
            })

    return {
        "ok": len(errors) == 0,
        "skill_root": str(skill_root),
        "lean_version": meta_audit.PINNED_LEAN_VERSION,
        "auditor_mode": aud_res.get("mode", ""),
        "auditor_self_check": self_check_ok,
        "skill_description_length": desc_len,
        "invariant_count": len(meta_audit.INVARIANTS_I1_I13),
        "claim_status_count": len(meta_audit.CLAIM_STATUS_LATTICE),
        "errors": errors,
    }


def _verify_static_fixtures_manifest(fixtures_dir: Path, kernel_lean: Path) -> dict[str, Any]:
    manifest_path = fixtures_dir / "manifest.json"
    if not core.is_safe_local_path(kernel_lean) or not core.win_fs_path(kernel_lean).is_file():
        return {"ok": False, "error": f"缺少 KernelMetaAudit.lean: {kernel_lean}"}
    if not core.is_safe_local_path(manifest_path) or not core.win_fs_path(manifest_path).is_file():
        return {"ok": False, "error": f"缺少夹具清单: {manifest_path}"}
    try:
        data = json.loads(core.read_bounded_bytes(manifest_path, 2 * 1024 * 1024).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        return {"ok": False, "error": f"manifest.json 读取失败: {exc}"}
    cases = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(cases, list) or not cases:
        return {"ok": False, "error": "manifest.json cases 非法"}
    missing: list[str] = []
    for index, row in enumerate(cases):
        files = row.get("files") if isinstance(row, dict) else None
        for key in ("project_axioms", "claim"):
            rel = files.get(key) if isinstance(files, dict) else None
            if (not isinstance(rel, str) or not rel.strip() or "\0" in rel or Path(rel).anchor
                    or ".." in Path(rel).parts or not rel.isprintable()):
                return {"ok": False, "error": f"manifest.json cases[{index}].files.{key} 非法"}
            fp = fixtures_dir / rel
            if not core.is_safe_local_path(fp) or not core.win_fs_path(fp).is_file():
                missing.append(str(fp))
    return {
        "ok": len(missing) == 0,
        "mode": "static-manifest-only",
        "lean_executed": False,
        "total_cases": len(cases),
        "missing_files": missing,
    }


def main(argv: list[str] | None = None) -> int:
    root = default_skill_root()
    upstream = detect_upstream_repo_root()
    default_fixtures = (upstream or REPO_ROOT) / "tests" / "fixtures" / "axioms"

    parser = argparse.ArgumentParser(
        description="基于 Lean 4.36.0 Init 的形式化公理与推导前提核验、标识符匿名化、课题基准文件检查与静态流程图导出工具"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_verify = sub.add_parser("verify", help="核验 KernelMetaAudit.lean 在 Lean 4.36.0 下无错误编译及规范文档一致性")
    p_verify.add_argument("--skill-root", default=str(root), help="可选指定技能根目录")
    p_verify.add_argument("--lean-cmd", default="", help="可选显式指定 Lean 4.36.0 可执行文件")

    p_lean = sub.add_parser("audit-lean", help="校验形式化测试夹具清单并可选执行 Lean 4.36.0 内核重放")
    p_lean.add_argument("--run-lean", action="store_true", help="执行实机 Lean 4.36.0 隔离重编与内核重放验证")
    p_lean.add_argument("--fixtures-dir", default=str(default_fixtures), help="可选指定夹具根目录")
    p_lean.add_argument("--lean-cmd", default="", help="可选显式指定 Lean 4.36.0 可执行文件")

    p_lock = sub.add_parser("lock-project", help="在真实交互终端（TTY）下经 8 位随机挑战生成工作区外公理五文件 SHA-256 锁定摘要")
    p_lock.add_argument("--project-root", default=".", help="目标课题仓库根目录")
    p_lock.add_argument("--lean-cmd", default="", help="可选显式指定 Lean 4.36.0 可执行文件")

    p_claim = sub.add_parser("audit-claim", help="在独立临时目录重编并核验形式化命题声明（支持免加锁草稿与已加锁课题）")
    p_claim.add_argument("--axioms", default="", help="可选指定 ProjectAxioms.lean 草稿或基准文件路径")
    p_claim.add_argument("--claim", required=True, help="待审计的 Claim.lean 文件路径")
    p_claim.add_argument("--project-root", default="", help="可选指定课题根目录以核对工作区外公理锁定摘要")
    p_claim.add_argument("--target", default="", help="可选指定目标命题定义名（默认 phi）")
    p_claim.add_argument("--require-lock", action="store_true", help="强制要求目标课题处于 LOCKED_VERIFIED 状态")
    p_claim.add_argument("--lean-cmd", default="", help="可选显式指定 Lean 4.36.0 可执行文件")

    p_anon = sub.add_parser("anonymize", help="基于 Lean 语法树对非 Init 用户标识符执行一对一匿名重命名并重编校验逻辑等价")
    p_anon.add_argument("--axioms", required=True, help="输入 ProjectAxioms.lean 路径")
    p_anon.add_argument("--claim", default="", help="可选输入 Claim.lean 路径")
    p_anon.add_argument("--output-dir", default="", help="可选输出匿名化 .lean 文件的目标目录")
    p_anon.add_argument("--target", default="phi", help="目标命题名（默认 phi）")
    p_anon.add_argument("--lean-cmd", default="", help="可选显式指定 Lean 4.36.0 可执行文件")

    p_anchors = sub.add_parser("audit-anchors", help="核验课题 .cae/project_anchors.md 的元数据、四节结构与相对文件链接")
    p_anchors.add_argument("--file", required=True, help="目标 project_anchors.md 文件路径")
    p_anchors.add_argument("--repo-root", default="", help="可选指定课题仓库根目录")

    p_pano = sub.add_parser("export-panorama", help="确定性导出或核对形式化核验流程静态 SVG 图")
    p_pano.add_argument("--output", default="", help="可选指定 SVG 输出路径（默认 docs/assets/axiom-machine-panorama.svg）")
    p_pano.add_argument("--check", action="store_true", help="仅核对磁盘 SVG 是否与当前生成器输出完全一致")

    args = parser.parse_args(argv)
    kernel_lean = root / "lean" / "KernelMetaAudit.lean"

    if args.cmd == "verify":
        res = verify_skill_bundle(Path(args.skill_root), lean_cmd=args.lean_cmd)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    if args.cmd == "audit-lean":
        fdir = Path(args.fixtures_dir)
        if not args.run_lean:
            res = _verify_static_fixtures_manifest(fdir, kernel_lean)
        else:
            res = meta_audit.run_fixture_suite(fdir, kernel_lean_path=kernel_lean, lean_cmd=args.lean_cmd)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    if args.cmd == "lock-project":
        return meta_audit.lock_project_cli(
            Path(args.project_root),
            lean_cmd=args.lean_cmd,
            kernel_lean_path=kernel_lean,
        )

    if args.cmd == "audit-claim":
        ax_path = Path(args.axioms) if args.axioms else None
        proj_root = Path(args.project_root) if args.project_root else None
        res = meta_audit.audit_claim(
            claim_path=Path(args.claim),
            axioms_path=ax_path,
            target=args.target,
            project_root=proj_root,
            require_lock=args.require_lock,
            lean_cmd=args.lean_cmd,
            kernel_lean_path=kernel_lean,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        bad = (not res.get("ok")) or bool(res.get("rejected")) or res.get("claim_status") in ("KERNEL_ALARM", "LOCK_BROKEN")
        return 1 if bad else 0

    if args.cmd == "anonymize":
        cl_path = Path(args.claim) if args.claim else None
        out_dir = Path(args.output_dir) if args.output_dir else None
        res = meta_audit.anonymize_lean_files(
            axioms_path=Path(args.axioms),
            claim_path=cl_path,
            output_dir=out_dir,
            target=args.target,
            lean_cmd=args.lean_cmd,
            kernel_lean_path=kernel_lean,
        )
        # 写入目录时不在命令行标准输出重复打印长篇完整源码
        out_view = {k: v for k, v in res.items() if k != "anonymized_sources"} if out_dir is not None else res
        print(json.dumps(out_view, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "audit-anchors":
        r_root = Path(args.repo_root) if args.repo_root else None
        res = anchor_audit.audit_project_anchors(Path(args.file), repo_root=r_root)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "export-panorama":
        target_svg = Path(args.output) if args.output else default_panorama_svg_output(create=not args.check)
        res = panorama.export_or_check_panorama_svg(target_svg, check=args.check)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

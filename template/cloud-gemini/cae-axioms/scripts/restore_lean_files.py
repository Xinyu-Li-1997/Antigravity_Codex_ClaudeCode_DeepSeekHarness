#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""将云端 cae-axioms 技能包内的 .lean.txt 经写前双向 SHA-256 清单核验后原子还原为 .lean。"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True


def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attrs = getattr(st, "st_file_attributes", 0)
    if not (isinstance(attrs, int) and not isinstance(attrs, bool) and (attrs & reparse_flag)):
        return False
    tag = getattr(st, "st_reparse_tag", None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in (0x80000013, 0x80000017) or (0x9000001A <= tag <= 0x9000F01A and (tag & 0xFFFF0FFF) == 0x9000001A):
        return False
    return True


def _check_chain(path: Path) -> None:
    for part in (*reversed(path.parents), path):
        if os.path.lexists(part) and _is_link_or_reparse(part):
            raise RuntimeError(f"拒绝包含符号链接或重解析点的路径链: {part}")


def restore_skill_lean_files(skill_root: Path | None = None) -> dict[str, object]:
    raw_root = (skill_root or Path(__file__).resolve().parent.parent).expanduser().absolute()
    _check_chain(raw_root)
    root = raw_root.resolve(strict=True)
    manifest_file = root / "lean_sha256_manifest.json"
    _check_chain(manifest_file)
    if not manifest_file.is_file():
        return {
            "ok": False,
            "skill_root": str(root),
            "error": f"缺少必选清单文件: {manifest_file.name}",
            "restored_count": 0,
            "restored": [],
            "mismatches": [],
            "missing": [],
            "unexpected": [],
        }
    raw_doc = json.loads(manifest_file.read_text(encoding="utf-8"))
    if not isinstance(raw_doc, dict) or not raw_doc:
        raise RuntimeError(f"lean_sha256_manifest.json 内容必须为非空 JSON 对象: {manifest_file}")
    expected: dict[str, str] = {}
    for k, v in raw_doc.items():
        ks = str(k).strip().replace("\\", "/")
        if not ks or ks in expected:
            raise RuntimeError(f"lean_sha256_manifest.json 含空键或重复键: {k!r}")
        expected[ks] = str(v).strip().lower()

    def _on_walk_error(exc: OSError) -> None:
        raise RuntimeError(f"无法完整枚举技能目录: {exc}") from exc

    staged: list[tuple[Path, str, bytes]] = []
    mismatches: list[dict[str, str]] = []
    for cur_root, dirnames, filenames in os.walk(root, topdown=True, onerror=_on_walk_error, followlinks=False):
        cpath = Path(cur_root)
        for d in dirnames:
            if _is_link_or_reparse(cpath / d):
                raise RuntimeError(f"拒绝符号链接子目录: {cpath / d}")
        for fn in sorted(filenames):
            if not fn.endswith(".lean.txt"):
                continue
            src = cpath / fn
            if _is_link_or_reparse(src) or not src.resolve().is_relative_to(root):
                raise RuntimeError(f"拒绝处理符号链接或越界文件: {src}")
            dst = src.with_name(src.name[: -len(".txt")])
            if _is_link_or_reparse(dst) or not dst.parent.resolve().is_relative_to(root):
                raise RuntimeError(f"拒绝写入符号链接或越界目标: {dst}")
            raw = src.read_bytes()
            rel = dst.relative_to(root).as_posix()
            digest = hashlib.sha256(raw).hexdigest()
            if rel in expected and expected[rel] != digest:
                mismatches.append({"path": rel, "expected": expected[rel], "actual": digest})
            staged.append((dst, rel, raw))

    restored_rels = [rel for _, rel, _ in staged]
    missing = sorted(set(expected) - set(restored_rels))
    unexpected = sorted(set(restored_rels) - set(expected))
    ok = not mismatches and not missing and not unexpected

    if ok:
        for dst, _, raw in staged:
            _check_chain(dst.parent)
            if os.path.lexists(dst):
                st_dst = os.lstat(dst)
                if not stat.S_ISREG(st_dst.st_mode) or st_dst.st_nlink > 1:
                    raise RuntimeError(f"拒绝覆盖非常规或多硬链接目标: {dst}")
                if dst.read_bytes() == raw:
                    continue
            fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(raw)
                    fh.flush()
                    os.fsync(fh.fileno())
                _check_chain(dst.parent)
                for attempt in range(5):
                    try:
                        os.replace(tmp_name, dst)
                        break
                    except PermissionError:
                        if os.name != "nt" or attempt >= 4:
                            raise
                        import time
                        time.sleep(0.02 * (attempt + 1))
            except BaseException:
                if os.path.lexists(tmp_name):
                    os.unlink(tmp_name)
                raise

    return {
        "ok": ok,
        "skill_root": str(root),
        "restored_count": len(restored_rels) if ok else 0,
        "restored": restored_rels if ok else [],
        "mismatches": mismatches,
        "missing": missing,
        "unexpected": unexpected,
    }


def main() -> int:
    try:
        report = restore_skill_lean_files()
    except (OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

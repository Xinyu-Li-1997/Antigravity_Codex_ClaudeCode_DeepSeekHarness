#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""将云端传输使用的纯文本封装后缀（如 .lean.txt）经写前 SHA-256 双向核验后原子还原为目标后缀。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

sys.dont_write_bytecode = True
_HEX64_CHARS = frozenset("0123456789abcdefABCDEF")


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


def _check_no_links_in_chain(path: Path) -> None:
    for part in (*reversed(path.parents), path):
        if os.path.lexists(part) and _is_link_or_reparse(part):
            raise ValueError(f"路径或其祖先目录包含符号链接或重解析点: {part}")


def _atomic_write_bytes_no_hardlink(dst: Path, data: bytes) -> None:
    _check_no_links_in_chain(dst.parent)
    if os.path.lexists(dst):
        st = os.lstat(dst)
        if _is_link_or_reparse(dst) or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
            raise ValueError(f"拒绝覆盖符号链接、非常规文件或多硬链接目标: {dst}")
        if dst.read_bytes() == data:
            return
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        _check_no_links_in_chain(dst.parent)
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


def restore_wrapped_files(
    root_dir: Path,
    wrapped_suffix: str = ".lean.txt",
    manifest_path: Path | None = None,
) -> Dict[str, Any]:
    if (
        not wrapped_suffix.startswith(".")
        or wrapped_suffix.count(".") < 2
        or any(ch in wrapped_suffix for ch in ("/", "\\", "\x00"))
    ):
        raise ValueError(f"wrapped_suffix 必须为不含路径分隔符的双段后缀（如 .lean.txt），收到: {wrapped_suffix!r}")
    outer_ext = "." + wrapped_suffix.rsplit(".", 1)[-1]
    raw_root = Path(root_dir).expanduser().absolute()
    _check_no_links_in_chain(raw_root)
    if not raw_root.is_dir():
        raise ValueError(f"root_dir 不存在或不是普通目录: {raw_root}")
    root_real = raw_root.resolve(strict=True)

    expected_hashes: Dict[str, str] | None = None
    if manifest_path is not None:
        mp = Path(manifest_path).expanduser().absolute()
        _check_no_links_in_chain(mp)
        if not mp.is_file():
            raise ValueError(f"指定的 SHA-256 清单文件不存在: {mp}")
        mdoc = json.loads(mp.read_text(encoding="utf-8"))
        if not isinstance(mdoc, dict) or not mdoc:
            raise ValueError(f"SHA-256 清单必须为非空 JSON 对象: {mp}")
        expected_hashes = {}
        for k, v in mdoc.items():
            ks = str(k).strip()
            vs = str(v).strip().lower()
            segs = ks.replace("\\", "/").split("/")
            if not ks or ks.startswith(("/", "\\")) or any(s in ("", ".", "..") for s in segs):
                raise ValueError(f"SHA-256 清单包含非法相对路径键: {k!r}")
            if len(vs) != 64 or any(c not in _HEX64_CHARS for c in vs):
                raise ValueError(f"SHA-256 清单包含非法摘要值 ({ks}): {v!r}")
            norm_k = "/".join(segs)
            if norm_k in expected_hashes:
                raise ValueError(f"SHA-256 清单存在归一化后重复的相对路径键: {norm_k!r}")
            expected_hashes[norm_k] = vs

    staged_writes: List[tuple[Path, str, bytes]] = []
    hash_mismatches: List[Dict[str, str]] = []

    def _on_walk_error(exc: OSError) -> None:
        raise ValueError(f"无法完整枚举目录，拒绝执行不完整还原: {exc}") from exc

    for cur_root, dirnames, filenames in os.walk(root_real, topdown=True, onerror=_on_walk_error, followlinks=False):
        cpath = Path(cur_root)
        for d in list(dirnames):
            if _is_link_or_reparse(cpath / d):
                raise ValueError(f"目录树内存在符号链接子目录: {cpath / d}")
        for fn in sorted(filenames):
            if not fn.endswith(wrapped_suffix):
                continue
            if len(fn) <= len(wrapped_suffix):
                raise ValueError(f"封装源文件缺少有效文件主干名: {cpath / fn}")
            src = cpath / fn
            st_src = os.lstat(src)
            if _is_link_or_reparse(src) or not stat.S_ISREG(st_src.st_mode) or not src.resolve().is_relative_to(root_real):
                raise ValueError(f"封装源文件非法、为符号链接或越界: {src}")
            dst = src.with_name(fn[: -len(outer_ext)])
            if dst.name.endswith(wrapped_suffix):
                raise ValueError(f"还原目标文件名禁止继续命中封装后缀 {wrapped_suffix!r}: {dst}")
            if _is_link_or_reparse(dst) or not dst.parent.resolve().is_relative_to(root_real):
                raise ValueError(f"还原目标路径为符号链接或越界: {dst}")
            if os.path.lexists(dst):
                st_dst = os.lstat(dst)
                if not stat.S_ISREG(st_dst.st_mode) or st_dst.st_nlink > 1:
                    raise ValueError(f"拒绝覆盖非常规文件（如目录）或多硬链接目标: {dst}")
            rel_dst = dst.relative_to(root_real).as_posix()
            raw = src.read_bytes()
            actual_sha = hashlib.sha256(raw).hexdigest()
            if expected_hashes is not None and rel_dst in expected_hashes and expected_hashes[rel_dst] != actual_sha:
                hash_mismatches.append({"path": rel_dst, "expected": expected_hashes[rel_dst], "actual": actual_sha})
            staged_writes.append((dst, rel_dst, raw))

    restored_rels = [rel for _, rel, _ in staged_writes]
    missing = sorted(set(expected_hashes) - set(restored_rels)) if expected_hashes is not None else []
    unexpected = sorted(set(restored_rels) - set(expected_hashes)) if expected_hashes is not None else []
    ok = not hash_mismatches and not missing and not unexpected

    # 仅在全部双向 SHA-256 与文件集合核验零误差后才原子写盘，杜绝先落盘污染
    if ok:
        for dst, _, raw in staged_writes:
            _atomic_write_bytes_no_hardlink(dst, raw)

    return {
        "ok": ok,
        "root_dir": str(root_real),
        "wrapped_suffix": wrapped_suffix,
        "restored_count": len(restored_rels) if ok else 0,
        "restored_files": restored_rels if ok else [],
        "hash_mismatches": hash_mismatches,
        "missing_from_disk": missing,
        "unexpected_on_disk": unexpected,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="还原云端纯文本后缀封装文件并执行写前双向 SHA-256 核验")
    parser.add_argument("root_dir", help="待扫描还原的根目录")
    parser.add_argument("--suffix", default=".lean.txt", help="封装后缀（默认 .lean.txt）")
    parser.add_argument("--manifest", default="", help="必选或可选的期望 SHA-256 JSON 清单路径")
    args = parser.parse_args()
    mp = Path(args.manifest) if args.manifest else None
    try:
        rep = restore_wrapped_files(Path(args.root_dir), args.suffix, mp)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

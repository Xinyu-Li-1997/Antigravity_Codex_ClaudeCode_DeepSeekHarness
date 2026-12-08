#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""coverage_gate.py - 跨客户端通用的科学计算算例矩阵、图件实质非空与现役数据代次防伪验证器。

完全基于 Python 3.11+ 标准库，零宿主耦合，可在 Antigravity、Codex、Claude Code、
DeepSeek Harness、Cloud Gemini 及 CI 流水线中完全一致执行。
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import json
import math
import os
import re
import stat
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

_WIN_LINK_REPARSE_TAGS = frozenset({
    getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C),
    getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003),
    getattr(stat, "IO_REPARSE_TAG_APPEXECLINK", 0x8000001B),
    0xA000001D,  # IO_REPARSE_TAG_LX_SYMLINK
})

_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})

_SVG_GEOM_TAGS = frozenset({"path", "polyline", "polygon", "line", "circle", "ellipse"})
_NONFINITE_STR_TOKENS = frozenset({"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})


def is_reparse_or_link(path: Path) -> bool:
    """不跟随链接检测符号链接或 Windows 不安全重解析点。"""
    try:
        st = path.lstat()
    except OSError:
        return False
    mode = getattr(st, "st_mode", 0)
    if isinstance(mode, int) and not isinstance(mode, bool) and stat.S_ISLNK(mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attrs = getattr(st, "st_file_attributes", 0)
    if not (isinstance(attrs, int) and not isinstance(attrs, bool) and (attrs & reparse_flag)):
        return False
    tag = getattr(st, "st_reparse_tag", None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in _WIN_LINK_REPARSE_TAGS:
        return True
    if tag in _WIN_SAFE_NONLINK_REPARSE_TAGS:
        return False
    return True


def has_link_in_chain(target: Path, stop_at: Optional[Path] = None) -> bool:
    """校验从 stop_at 到 target 的路径链不存在任何符号链接或目录联接。"""
    abs_target = Path(os.path.abspath(str(target)))
    abs_stop = Path(os.path.abspath(str(stop_at))) if stop_at is not None else None
    chain: List[Path] = []
    cur = abs_target
    while True:
        chain.append(cur)
        if abs_stop is not None and cur == abs_stop:
            break
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return any(is_reparse_or_link(p) for p in reversed(chain))


def canonical_spec_sha256(spec_doc: Dict[str, Any]) -> str:
    """计算规格核心契约字段的规范化 SHA-256，防止执行流私自删减算例分母或方法轴。"""
    core_keys = (
        "schema_version",
        "active_batch_id",
        "cases",
        "methods",
        "cell_artifacts",
        "required_artifacts",
        "case_artifacts",
        "global_artifacts",
        "allow_nonfinite",
        "allow_identical_groups",
        "archived_blacklist_hashes",
        "archived_path_globs",
        "require_upstream_lineage",
    )
    projected = {k: spec_doc[k] for k in core_keys if k in spec_doc}
    canonical = json.dumps(projected, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _unfilter_png_rows(raw_pixels: bytes, width: int, height: int, bpp: int, max_rows: int = 128) -> Optional[Set[bytes]]:
    row_bytes = width * bpp
    stride = 1 + row_bytes
    if stride <= 1 or len(raw_pixels) < height * stride:
        return None
    prev = bytearray(row_bytes)
    unique_pixels: Set[bytes] = set()
    rows_to_scan = height if height <= max_rows else max_rows
    step = max(1, height // rows_to_scan)
    for r in range(height):
        offset = r * stride
        ftype = raw_pixels[offset]
        cur = bytearray(raw_pixels[offset + 1 : offset + stride])
        if ftype == 1:  # Sub
            for i in range(bpp, row_bytes):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(row_bytes):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(row_bytes):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(row_bytes):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[i] = (cur[i] + pr) & 0xFF
        elif ftype != 0:
            return None
        prev = cur
        if r % step == 0 or r == height - 1:
            px_step = max(1, width // 128) * bpp
            for i in range(0, row_bytes - bpp + 1, px_step):
                unique_pixels.add(bytes(cur[i : i + bpp]))
                if len(unique_pixels) > 1:
                    return unique_pixels
    return unique_pixels


def _validate_png(data: bytes) -> Optional[str]:
    if len(data) < 64 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG 文件头签名缺失或字节过短"
    pos = 8
    width = height = 0
    bit_depth = 8
    color_type = 2
    interlace = 0
    saw_ihdr = saw_iend = False
    idat_chunks: List[bytes] = []
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        if pos + length + 4 > len(data):
            return "PNG 数据块截断损坏"
        payload = data[pos : pos + length]
        pos += length + 4
        if ctype == b"IHDR" and len(payload) >= 13:
            saw_ihdr = True
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", payload[:13])
        elif ctype == b"IDAT":
            idat_chunks.append(payload)
        elif ctype == b"IEND":
            saw_iend = True
            break
    if not (saw_ihdr and saw_iend and idat_chunks):
        return "PNG 缺少必要的 IHDR/IDAT/IEND 结构块"
    if width <= 1 or height <= 1:
        return f"PNG 尺寸退化为空白像素 ({width}x{height})"
    try:
        raw_pixels = zlib.decompress(b"".join(idat_chunks))
    except zlib.error:
        return "PNG IDAT 压缩流损坏无法解压"
    if len(raw_pixels) < 8:
        return "PNG 解压像素载荷为空"
    if interlace == 0 and bit_depth in (8, 16):
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type, 0)
        if channels > 0:
            bpp = channels * (bit_depth // 8)
            uniq = _unfilter_png_rows(raw_pixels, width, height, bpp)
            if uniq is not None and len(uniq) <= 1:
                return "PNG 像素载荷为纯单色空白画布"
    elif len(set(raw_pixels)) <= 1:
        return "PNG 像素载荷为纯单色空白画布"
    return None


def _validate_jpeg(data: bytes) -> Optional[str]:
    if len(data) < 128 or not data.startswith(b"\xff\xd8\xff") or not data.rstrip().endswith(b"\xff\xd9"):
        return "JPEG 缺少有效 SOI/EOI 边界或字节过短"
    # 查找 SOF0/SOF1/SOF2 帧头校验宽高 > 1
    idx = 2
    saw_sof = False
    while idx + 4 < len(data):
        if data[idx] != 0xFF:
            idx += 1
            continue
        while idx < len(data) and data[idx] == 0xFF:
            idx += 1
        if idx >= len(data):
            break
        marker = data[idx]
        idx += 1
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
            continue
        if marker == 0xDA:  # SOS 进入熵编码区
            break
        if idx + 2 > len(data):
            break
        seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
        if seg_len < 2 or idx + seg_len > len(data):
            return "JPEG 段长度损坏"
        if marker in (0xC0, 0xC1, 0xC2) and seg_len >= 7:
            h, w = struct.unpack(">HH", data[idx + 3 : idx + 7])
            if w <= 1 or h <= 1:
                return f"JPEG 尺寸退化 ({w}x{h})"
            saw_sof = True
        idx += seg_len
    if not saw_sof:
        return "JPEG 未找到有效的 SOF 图像帧头"
    return None


def _validate_pdf(data: bytes) -> Optional[str]:
    if len(data) < 128 or not data.lstrip().startswith(b"%PDF-"):
        return "PDF 文件头缺失或字节过短"
    if b"%%EOF" not in data[-2048:]:
        return "PDF 尾部缺少 %%EOF 闭合标记"
    if not re.search(rb"/Type\s*/Page\b", data):
        return "PDF 未包含任何有效 /Page 页面对象"
    return None


def _local_xml_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _is_full_canvas_bg_rect(elem: ET.Element) -> bool:
    w = (elem.attrib.get("width") or "").strip()
    h = (elem.attrib.get("height") or "").strip()
    if w == "100%" and h == "100%":
        return True
    cls = (elem.attrib.get("class") or "").lower()
    elem_id = (elem.attrib.get("id") or "").lower()
    if any(bg in cls or bg in elem_id for bg in ("background", "patch_1", "bg-rect", "canvas-bg")):
        return True
    return False


def _validate_svg(data: bytes) -> Optional[str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "SVG 不是有效的 UTF-8 编码"
    head_upper = text[:4096].upper()
    if "<!DOCTYPE" in head_upper or "<!ENTITY" in head_upper:
        return "SVG 含有被禁止的 DOCTYPE/ENTITY 声明"
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return f"SVG XML 解析失败: {exc}"
    if _local_xml_tag(root.tag) != "svg":
        return "XML 根节点不是 <svg>"
    substantive = 0
    for idx, elem in enumerate(root.iter()):
        ltag = _local_xml_tag(elem.tag)
        if ltag in _SVG_GEOM_TAGS:
            if ltag == "path" and not (elem.attrib.get("d") or "").strip():
                continue
            if ltag in ("polyline", "polygon") and not (elem.attrib.get("points") or "").strip():
                continue
            substantive += 1
        elif ltag == "rect":
            if idx <= 3 and _is_full_canvas_bg_rect(elem):
                continue
            w = (elem.attrib.get("width") or "0").strip().rstrip("px%")
            h = (elem.attrib.get("height") or "0").strip().rstrip("px%")
            try:
                if float(w) > 0 and float(h) > 0:
                    substantive += 1
            except ValueError:
                pass
    if substantive == 0:
        return "SVG 未包含任何有效数据曲线或几何图元（空白画布）"
    return None


def _validate_tabular_or_json(path: Path, data: bytes, *, allow_nonfinite: bool) -> Optional[str]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "数据文件不是有效的 UTF-8 文本"
    stripped = text.strip()
    if not stripped:
        return "数据文件内容为空"
    ext = path.suffix.lower()
    if ext == ".json":
        bad_const: List[str] = []

        def _on_const(val: str) -> float:
            bad_const.append(val)
            return float("nan")

        try:
            parsed = json.loads(stripped, parse_constant=_on_const)
        except ValueError as exc:
            return f"JSON 解析失败: {exc}"
        if bad_const and not allow_nonfinite:
            return f"JSON 含非法非有限数值常量: {bad_const[0]}"
        if parsed in ({}, [], None, ""):
            return "JSON 顶层结构为空"
        nonfinite_found: List[str] = []

        def _walk(node: Any) -> int:
            count = 0
            if isinstance(node, bool) or node is None:
                return 0
            if isinstance(node, (int, float)):
                if not math.isfinite(float(node)):
                    nonfinite_found.append(str(node))
                return 1
            if isinstance(node, str):
                if node.strip().lower() in _NONFINITE_STR_TOKENS:
                    nonfinite_found.append(node.strip())
                return 0
            if isinstance(node, list):
                return sum(_walk(x) for x in node)
            if isinstance(node, dict):
                return sum(_walk(v) for v in node.values())
            return 0

        num_count = _walk(parsed)
        if nonfinite_found and not allow_nonfinite:
            return f"JSON 含未声明的非有限数值 ({nonfinite_found[0]})"
        if num_count == 0:
            return "JSON 未包含任何有效数值记录"
        return None

    # CSV / TSV / DAT
    active_lines = [ln for ln in stripped.splitlines() if ln.strip() and not ln.lstrip().startswith(("#", "%", "!"))]
    if not active_lines:
        return "表格数据文件缺少非注释数据行"
    delim = "\t" if ext == ".tsv" else ("," if (ext == ".csv" or "," in active_lines[0]) else None)
    numeric_cells = 0
    rows_with_numbers = 0
    reader = csv.reader(active_lines, delimiter=delim) if delim else (ln.split() for ln in active_lines)
    for row in reader:
        row_nums = 0
        for cell in row:
            tok = cell.strip()
            if not tok:
                continue
            if tok.lower() in _NONFINITE_STR_TOKENS:
                if not allow_nonfinite:
                    return f"表格数据含未声明的 NaN/Inf ({tok})"
                continue
            try:
                val = float(tok)
            except ValueError:
                continue
            if not math.isfinite(val):
                if not allow_nonfinite:
                    return f"表格数据含非有限浮点数 ({tok})"
                continue
            numeric_cells += 1
            row_nums += 1
        if row_nums > 0:
            rows_with_numbers += 1
    if rows_with_numbers == 0 or numeric_cells == 0:
        return "表格数据文件未包含任何有效数值行（疑似仅表头空壳）"
    return None


def validate_artifact_content(path: Path, *, allow_nonfinite: bool = False) -> Optional[str]:
    """按扩展名校验图表或数据文件非空且结构合法；合法返回 None，否则返回中文错误原因。"""
    try:
        st = path.lstat()
    except OSError as exc:
        return f"无法读取文件状态: {exc}"
    if not stat.S_ISREG(st.st_mode):
        return "目标不是常规文件"
    if st.st_size == 0:
        return "文件字节大小为 0"
    data = path.read_bytes()
    ext = path.suffix.lower()
    if ext == ".png":
        return _validate_png(data)
    if ext in (".jpg", ".jpeg"):
        return _validate_jpeg(data)
    if ext == ".pdf":
        return _validate_pdf(data)
    if ext == ".svg":
        return _validate_svg(data)
    if ext == ".eps":
        if len(data) < 64 or (not data.startswith(b"%!PS-Adobe") and not data.startswith(b"\xc5\xd0\xd3\xc6")):
            return "EPS 文件头签名无效或内容过短"
        return None
    if ext in (".csv", ".tsv", ".dat", ".json"):
        return _validate_tabular_or_json(path, data, allow_nonfinite=allow_nonfinite)
    if len(data.strip()) == 0:
        return "文本产物内容为空白"
    return None


def _resolve_under_target(root: Path, rel_str: str) -> Tuple[Optional[Path], Optional[str]]:
    clean = str(rel_str or "").replace("\\", "/").strip()
    if not clean or clean.startswith("/") or re.match(r"^[A-Za-z]:", clean):
        return None, f"产物路径必须为目标根目录内的相对路径: {rel_str!r}"
    parts = [p for p in clean.split("/") if p and p != "."]
    if not parts or ".." in parts:
        return None, f"产物路径含非法越界段: {rel_str!r}"
    cand = root.joinpath(*parts)
    if has_link_in_chain(cand, stop_at=root):
        return None, f"产物路径链包含符号链接或重解析点: {clean}"
    try:
        resolved = cand.resolve()
        if not resolved.is_relative_to(root.resolve()):
            return None, f"产物解析后越出目标根目录: {clean}"
    except OSError as exc:
        return None, f"产物路径解析失败 ({clean}): {exc}"
    return cand, None


def evaluate_coverage(
    target_dir: Path,
    spec_doc: Dict[str, Any],
    *,
    expected_spec_sha256: str = "",
    lock_file: Optional[Path] = None,
    require_lock: bool = False,
) -> Dict[str, Any]:
    """执行完整覆盖矩阵、图件实质非空、跨格防复制与现役批次血缘校验。"""
    violations: List[Dict[str, Any]] = []

    def add_violation(category: str, item: str, reason: str) -> None:
        violations.append({"category": category, "item": item, "reason": reason})

    if is_reparse_or_link(target_dir) or not target_dir.is_dir():
        raise ValueError(f"无效的目标根目录或符号链接: {target_dir}")
    root = target_dir.resolve()

    if not isinstance(spec_doc, dict):
        raise ValueError("覆盖规格根对象必须为 JSON Object")

    actual_spec_sha = canonical_spec_sha256(spec_doc)
    locked_sha = expected_spec_sha256.strip().lower()
    lock_source = "cli_expected_sha256" if locked_sha else "none"
    if not locked_sha and lock_file is not None:
        if is_reparse_or_link(lock_file) or not lock_file.is_file():
            add_violation("spec_lock_missing", str(lock_file), "指定的规格哈希锁文件不存在或为符号链接")
        else:
            lock_doc = json.loads(lock_file.read_text(encoding="utf-8-sig"))
            locked_sha = str(lock_doc.get("spec_sha256") or "").strip().lower()
            lock_source = str(lock_file)
    spec_locked = bool(locked_sha)
    if require_lock and not spec_locked:
        add_violation("spec_unlocked", "spec_sha256", "已启用 --require-lock 但未提供规格哈希锁（防止私自删减算例分母）")
    if locked_sha and locked_sha != actual_spec_sha:
        add_violation(
            "spec_denominator_tampered",
            actual_spec_sha,
            f"当前规格哈希 ({actual_spec_sha[:16]}...) 与锁定基线 ({locked_sha[:16]}...) 不符，疑似算例轴或方法分母被改动",
        )

    cases = [str(c).strip() for c in (spec_doc.get("cases") or []) if str(c).strip()]
    methods = [str(m).strip() for m in (spec_doc.get("methods") or []) if str(m).strip()]
    cell_templates = list(spec_doc.get("cell_artifacts") or spec_doc.get("required_artifacts") or [])
    case_templates = list(spec_doc.get("case_artifacts") or [])
    global_templates = list(spec_doc.get("global_artifacts") or [])

    if not cases:
        add_violation("empty_axis", "cases", "算例轴 cases 不能为空")
    if not methods:
        add_violation("empty_axis", "methods", "对照方法轴 methods 不能为空")
    if not (cell_templates or case_templates or global_templates):
        add_violation("empty_templates", "artifacts", "至少须声明一类必交产物模板 (cell_artifacts / case_artifacts / global_artifacts)")

    allow_nonfinite = bool(spec_doc.get("allow_nonfinite", False))
    allow_identical: Set[str] = {str(x).strip() for x in (spec_doc.get("allow_identical_groups") or []) if str(x).strip()}
    blacklist_hashes: Set[str] = {
        str(h).strip().lower() for h in (spec_doc.get("archived_blacklist_hashes") or []) if str(h).strip()
    }
    archived_globs: List[str] = [str(g).strip() for g in (spec_doc.get("archived_path_globs") or []) if str(g).strip()]
    active_batch_id = str(spec_doc.get("active_batch_id") or "").strip()
    require_lineage = bool(spec_doc.get("require_upstream_lineage", bool(active_batch_id)))

    # 构建预期交付清单：(group_key, slot_label, rel_path)
    expected_items: List[Tuple[str, str, str]] = []
    for tpl_idx, tpl in enumerate(cell_templates):
        tpl_str = str(tpl).strip()
        if "{case}" not in tpl_str or "{method}" not in tpl_str:
            add_violation(
                "invalid_cell_template",
                tpl_str,
                "cell_artifacts (或 required_artifacts) 模板必须同时包含 {case} 与 {method} 占位符；多方法同图对比请放入 case_artifacts",
            )
            continue
        for c in cases:
            for m in methods:
                expected_items.append((f"cell:{tpl_idx}", f"{c}×{m}", tpl_str.format(case=c, method=m)))

    for tpl_idx, tpl in enumerate(case_templates):
        tpl_str = str(tpl).strip()
        if "{case}" not in tpl_str:
            add_violation("invalid_case_template", tpl_str, "case_artifacts 模板必须包含 {case} 占位符")
            continue
        for c in cases:
            expected_items.append((f"case:{tpl_idx}", f"case:{c}", tpl_str.format(case=c)))

    for tpl_idx, tpl in enumerate(global_templates):
        tpl_str = str(tpl).strip()
        if tpl_str:
            expected_items.append((f"global:{tpl_idx}", f"global:{tpl_idx}", tpl_str))

    seen_rel_paths: Dict[str, str] = {}
    hashes_by_group: Dict[str, Dict[str, List[str]]] = {}
    verified_artifacts: Dict[str, str] = {}

    def _matches_archived_glob(rel_or_real: str) -> bool:
        norm = rel_or_real.replace("\\", "/")
        return any(fnmatch.fnmatch(norm, pat) or fnmatch.fnmatch(norm.lower(), pat.lower()) for pat in archived_globs)

    for group_key, slot_label, rel_str in expected_items:
        norm_rel = rel_str.replace("\\", "/").strip()
        fold_key = norm_rel.casefold() if os.name == "nt" else norm_rel
        if fold_key in seen_rel_paths:
            add_violation(
                "template_path_collision",
                norm_rel,
                f"不同算例槽位 ({seen_rel_paths[fold_key]} 与 {slot_label}) 映射到同一物理路径",
            )
            continue
        seen_rel_paths[fold_key] = slot_label

        if _matches_archived_glob(norm_rel):
            add_violation("archived_branch_artifact", norm_rel, "产物路径命中暂停或归档支线黑名单模式")
            continue

        cand, path_err = _resolve_under_target(root, norm_rel)
        if path_err or cand is None:
            add_violation("unsafe_artifact_path", norm_rel, path_err or "非法路径")
            continue
        if not cand.exists():
            add_violation("missing_artifact", norm_rel, f"缺少必交产物 ({slot_label})")
            continue
        content_err = validate_artifact_content(cand, allow_nonfinite=allow_nonfinite)
        if content_err:
            add_violation("corrupt_or_empty_artifact", norm_rel, f"产物防伪校验未通过 ({slot_label}): {content_err}")
            continue

        digest = _file_sha256(cand)
        if digest in blacklist_hashes:
            add_violation("archived_hash_hit", norm_rel, f"产物 SHA-256 ({digest[:16]}...) 命中历史归档/作废批次黑名单")
            continue

        verified_artifacts[norm_rel] = digest
        if group_key not in allow_identical and norm_rel not in allow_identical:
            hashes_by_group.setdefault(group_key, {}).setdefault(digest, []).append(f"{slot_label} ({norm_rel})")

    for group_key, digest_map in hashes_by_group.items():
        for digest, owners in digest_map.items():
            if len(owners) > 1:
                add_violation(
                    "duplicate_artifact_hash",
                    group_key,
                    f"检测到 {len(owners)} 个不同槽位产物字节完全相同 (SHA-256={digest[:16]}...): {', '.join(owners[:4])}",
                )

    # 现役数据代次血缘清单核验
    if active_batch_id or require_lineage:
        manifest_rel = str(spec_doc.get("lineage_manifest") or "batch_lineage.json").strip()
        m_cand, m_err = _resolve_under_target(root, manifest_rel)
        if m_err or m_cand is None or not m_cand.is_file():
            add_violation(
                "missing_lineage_manifest",
                manifest_rel,
                m_err or f"启用现役批次血缘锁 (active_batch_id={active_batch_id!r}) 时必须提供真实存在的血缘清单文件",
            )
        else:
            try:
                manifest_doc = json.loads(m_cand.read_text(encoding="utf-8-sig"))
            except ValueError as exc:
                add_violation("invalid_lineage_manifest", manifest_rel, f"血缘清单 JSON 解析失败: {exc}")
                manifest_doc = {}
            if not isinstance(manifest_doc, dict):
                add_violation("invalid_lineage_manifest", manifest_rel, "血缘清单根节点必须是 JSON 对象")
            else:
                recorded_batch = str(manifest_doc.get("batch_id") or "").strip()
                if active_batch_id and recorded_batch != active_batch_id:
                    add_violation(
                        "batch_id_mismatch",
                        recorded_batch or "<empty>",
                        f"血缘清单批次 ({recorded_batch!r}) 与唯一锁定现役批次 ({active_batch_id!r}) 不一致",
                    )
                art_records = manifest_doc.get("artifacts")
                if not isinstance(art_records, dict):
                    add_violation("missing_artifact_lineage", manifest_rel, "血缘清单缺少 artifacts 映射表")
                else:
                    for norm_rel, actual_digest in verified_artifacts.items():
                        rec = art_records.get(norm_rel)
                        if not isinstance(rec, dict):
                            add_violation("untracked_artifact_lineage", norm_rel, "必交产物未登记在现役批次血缘清单中")
                            continue
                        if str(rec.get("batch_id") or recorded_batch).strip() != active_batch_id and active_batch_id:
                            add_violation("mixed_generation_data", norm_rel, "产物登记的 batch_id 非当前唯一现役批次（新旧混引）")
                        rec_sha = str(rec.get("sha256") or "").strip().lower()
                        if rec_sha != actual_digest:
                            add_violation(
                                "lineage_hash_mismatch",
                                norm_rel,
                                f"磁盘产物哈希 ({actual_digest[:16]}...) 与现役血缘清单记录 ({rec_sha[:16]}...) 不一致",
                            )
                        upstreams = rec.get("upstream_inputs")
                        if require_lineage:
                            if not isinstance(upstreams, list) or not upstreams:
                                add_violation("missing_upstream_inputs", norm_rel, "血缘记录缺少非空 upstream_inputs 原始数据溯源")
                            else:
                                for up_entry in upstreams:
                                    up_rel = str(up_entry.get("path") if isinstance(up_entry, dict) else up_entry).strip()
                                    up_expected_sha = (
                                        str(up_entry.get("sha256") or "").strip().lower()
                                        if isinstance(up_entry, dict)
                                        else ""
                                    )
                                    if _matches_archived_glob(up_rel):
                                        add_violation("archived_upstream_input", f"{norm_rel} <- {up_rel}", "上游数据源路径命中暂停/归档支线")
                                        continue
                                    up_cand, up_err = _resolve_under_target(root, up_rel)
                                    if up_err or up_cand is None or not up_cand.is_file():
                                        add_violation("missing_upstream_file", f"{norm_rel} <- {up_rel}", up_err or "上游数据源文件不存在")
                                        continue
                                    if _matches_archived_glob(up_cand.resolve().relative_to(root).as_posix()):
                                        add_violation("archived_upstream_realpath", f"{norm_rel} <- {up_rel}", "上游数据源真实路径命中归档支线")
                                        continue
                                    up_digest = _file_sha256(up_cand)
                                    if up_digest in blacklist_hashes:
                                        add_violation("archived_upstream_hash", f"{norm_rel} <- {up_rel}", "上游数据源哈希命中历史作废黑名单")
                                    elif up_expected_sha and up_digest != up_expected_sha:
                                        add_violation("upstream_hash_drift", f"{norm_rel} <- {up_rel}", "上游数据源磁盘哈希与血缘记录不一致")

    return {
        "ok": len(violations) == 0,
        "target": str(root),
        "active_batch_id": active_batch_id or None,
        "spec_sha256": actual_spec_sha,
        "spec_locked": spec_locked,
        "lock_source": lock_source,
        "case_count": len(cases),
        "method_count": len(methods),
        "expected_artifact_count": len(expected_items),
        "verified_artifact_count": len(verified_artifacts),
        "violation_count": len(violations),
        "violations": violations,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="科学计算交付覆盖矩阵、图表实质非空与现役数据代次防伪门禁")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_lock = sub.add_parser("lock-spec", help="计算并可选落盘覆盖规格的规范化 SHA-256 锁")
    p_lock.add_argument("--spec", required=True, help="覆盖规格 JSON 文件路径")
    p_lock.add_argument("--output", default="", help="可选锁文件输出路径")

    p_chk = sub.add_parser("check", help="核验目标目录的算例轴×方法轴产物完整性与批次血缘")
    p_chk.add_argument("--target", required=True, help="课题产物根目录")
    p_chk.add_argument("--spec", required=True, help="覆盖规格 JSON 文件路径")
    p_chk.add_argument("--expected-spec-sha256", default="", help="外部受保护的预期规格 SHA-256")
    p_chk.add_argument("--lock-file", default="", help="外部受保护的规格锁 JSON 文件")
    p_chk.add_argument("--require-lock", action="store_true", help="强制要求提供规格哈希锁（否则拒绝通过）")

    args = parser.parse_args(argv)
    spec_path = Path(args.spec).expanduser()
    if is_reparse_or_link(spec_path) or not spec_path.is_file():
        sys.stdout.write(json.dumps({"ok": False, "error": f"规格文件不存在或为符号链接: {spec_path}"}, ensure_ascii=False) + "\n")
        return 2
    try:
        spec_doc = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": f"规格 JSON 解析失败: {exc}"}, ensure_ascii=False) + "\n")
        return 2

    if args.subcommand == "lock-spec":
        digest = canonical_spec_sha256(spec_doc)
        payload = {"ok": True, "spec": str(spec_path.resolve()), "spec_sha256": digest}
        if args.output:
            out_p = Path(args.output).expanduser()
            if is_reparse_or_link(out_p) or (out_p.parent.exists() and is_reparse_or_link(out_p.parent)):
                sys.stdout.write(json.dumps({"ok": False, "error": f"拒绝写入符号链接路径: {out_p}"}, ensure_ascii=False) + "\n")
                return 2
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            payload["lock_file"] = str(out_p.resolve())
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0

    try:
        report = evaluate_coverage(
            Path(args.target).expanduser(),
            spec_doc,
            expected_spec_sha256=args.expected_spec_sha256,
            lock_file=Path(args.lock_file).expanduser() if args.lock_file else None,
            require_lock=bool(args.require_lock),
        )
    except (OSError, ValueError) as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) + "\n")
        return 2

    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

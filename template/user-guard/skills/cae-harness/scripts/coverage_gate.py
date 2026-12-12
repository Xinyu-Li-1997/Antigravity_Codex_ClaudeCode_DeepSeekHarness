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
import io
import importlib.metadata
import json
import math
import os
import re
import stat
import string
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
        "lineage_manifest",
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
        "data_contracts",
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


class _Pending(str):
    """The original bytes are structurally plausible, but visibility is unverified."""


_RASTER_LIMIT = 128 * 1024 * 1024


def _png_colors(row, width, depth, kind, palette, transparency):
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    maximum = (1 << depth) - 1
    if depth < 8:
        mask = maximum
        samples = ((row[(i * depth) // 8] >> (8 - depth - (i * depth) % 8)) & mask for i in range(width))
    elif depth == 16:
        samples = (v for v, in struct.iter_unpack(">H", row))
    else:
        samples = iter(row)
    key = tuple(v for v, in struct.iter_unpack(">H", transparency)) if kind in (0, 2) else ()
    for pixel in zip(*[samples] * channels):
        if kind == 3:
            index = pixel[0]
            if 3 * index + 3 > len(palette):
                raise ValueError("PNG 像素引用不存在的调色板项")
            rgb = palette[3 * index:3 * index + 3]
            alpha = transparency[index] if index < len(transparency) else 255
            maximum = 255
        else:
            rgb = pixel[:3] if kind in (2, 6) else pixel[:1] * 3
            alpha = pixel[-1] if kind in (4, 6) else (0 if pixel == key else maximum)
        if alpha == maximum:
            yield tuple(rgb)
        elif alpha == 0:
            yield (maximum,) * 3
        else:
            yield tuple(maximum - ((maximum - c) * alpha + maximum // 2) // maximum for c in rgb)


def _validate_png(data: bytes) -> Optional[str]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG 文件头签名缺失"
    pos = 8
    header = None
    palette = transparency = b""
    compressed = bytearray()
    animated = False
    finished = False
    while pos + 12 <= len(data):
        size, tag = struct.unpack_from(">I4s", data, pos)
        end = pos + 8 + size
        if end + 4 > len(data):
            return "PNG 数据块截断"
        payload = data[pos + 8:end]
        if zlib.crc32(payload, zlib.crc32(tag)) != struct.unpack_from(">I", data, end)[0]:
            return "PNG 数据块 CRC 不符"
        pos = end + 4
        if header is None and tag != b"IHDR":
            return "PNG 首块必须是 IHDR"
        if tag == b"IHDR":
            if header is not None or size != 13:
                return "PNG IHDR 重复或长度错误"
            header = struct.unpack(">IIBBBBB", payload)
        elif tag == b"PLTE":
            palette = payload
        elif tag == b"tRNS":
            transparency = payload
        elif tag == b"IDAT":
            compressed.extend(payload)
        elif tag == b"acTL":
            animated = True
        elif tag == b"IEND":
            finished = size == 0 and pos == len(data)
            break
        elif tag[0] & 32 == 0:
            return _Pending("PNG 含未支持的关键块，须渲染核验")

    if header is None or not finished or not compressed:
        return "PNG 缺少有效的 IHDR、IDAT 或 IEND"
    width, height, depth, kind, method, filter_method, interlace = header
    depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
    if width <= 1 or height <= 1 or depth not in depths.get(kind, ()) or method or filter_method or interlace > 1:
        return "PNG 像素尺寸、位深或编码参数无效"
    if kind == 3 and (not palette or len(palette) % 3 or len(palette) > 3 * (1 << depth)
                      or len(transparency) > len(palette) // 3):
        return "PNG 索引调色板或透明度表无效"
    if transparency and kind != 3 and len(transparency) != {0: 2, 2: 6}.get(kind, 0):
        return "PNG tRNS 透明度数据无效"
    if animated or interlace:
        return _Pending("动画或隔行 PNG 需要渲染核验")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    bpp = max(1, (depth * channels + 7) // 8)
    row_bytes = (width * depth * channels + 7) // 8
    stride = row_bytes + 1
    expected = height * stride
    if expected > _RASTER_LIMIT:
        return _Pending("PNG 超出原生像素解码预算")
    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(compressed, expected + 1)
    except zlib.error:
        return "PNG IDAT 解压失败"
    if len(raw) != expected or not stream.eof or stream.unused_data:
        return "PNG 解压尺寸或压缩流边界不符"

    previous = bytearray(row_bytes)
    first = None
    varied = False
    for offset in range(0, expected, stride):
        filter_type = raw[offset]
        if filter_type > 4:
            return "PNG 行滤波类型无效"
        # All row types and lengths are checked even after a visible difference.
        if varied and kind != 3:
            continue
        row = bytearray(raw[offset + 1:offset + stride])
        if filter_type:
            for i in range(row_bytes):
                left = row[i - bpp] if i >= bpp else 0
                above = previous[i]
                if filter_type == 1:
                    prediction = left
                elif filter_type == 2:
                    prediction = above
                elif filter_type == 3:
                    prediction = (left + above) // 2
                else:
                    corner = previous[i - bpp] if i >= bpp else 0
                    p = left + above - corner
                    da, db, dc = abs(p - left), abs(p - above), abs(p - corner)
                    prediction = left if da <= db and da <= dc else above if db <= dc else corner
                row[i] = (row[i] + prediction) & 255
        if offset and row == previous:
            continue
        try:
            for rgb in _png_colors(row, width, depth, kind, palette, transparency):
                if first is None:
                    first = rgb
                elif rgb != first:
                    varied = True
                    if kind != 3:
                        break
        except ValueError as exc:
            return str(exc)
        previous = row
    return None if varied else "PNG 在白底上为纯单色空白画布"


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
    return _Pending("JPEG 帧头已核对，可见像素待渲染")


def _validate_pdf(data: bytes) -> Optional[str]:
    if len(data) < 128 or not data.lstrip().startswith(b"%PDF-"):
        return "PDF 文件头缺失或字节过短"
    if b"%%EOF" not in data[-2048:]:
        return "PDF 尾部缺少 %%EOF 闭合标记"
    # PDF object streams can hold page dictionaries. Absence of a literal
    # /Page is consequently insufficient to declare a compressed PDF invalid.
    if b"stream" not in data and b"#" not in data:
        if not re.search(rb"/Type\s*/Page\b", data):
            return "PDF 未包含任何页面对象"
        if not any(key in data for key in (b"/Contents", b"/Annots", b"/AcroForm", b"/Encrypt")):
            return "PDF 页面没有内容流或注记，画布为空白"
    return _Pending("PDF 页面可见内容待渲染")


def _local_xml_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _validate_svg(data: bytes) -> Optional[str]:
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        return "SVG 含有 DTD 或实体声明"
    try:
        root = ET.fromstring(data.decode("utf-8-sig"))
    except (UnicodeError, ET.ParseError) as exc:
        return f"SVG XML 解析失败: {exc}"
    if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
        return "XML 根节点不是 SVG"
    unknown = _Pending("SVG 绘制、样式或遮挡超出原生可见性判据")
    if b"<?xml-stylesheet" in data or set(root.attrib) - {"width", "height", "viewBox", "version"}:
        return unknown
    # Prove a flat background and one contrasting, on-canvas stroke.
    # A drawing command in defs, a clipped group or an occluded path is
    # insufficient evidence of visible content.
    children = [c for c in root if _local_xml_tag(c.tag) not in ("title", "desc", "metadata")]
    namespace = root.tag.rpartition("}")[0]
    if any(c.tag.rpartition("}")[0] != namespace for c in children):
        return unknown
    bg = "white"
    if children and _local_xml_tag(children[0].tag) == "rect":
        rect = children[0]
        if (rect.get("width") == rect.get("height") == "100%" and len(rect) == 0
                and not (set(rect.attrib) - {"width", "height", "fill"})):
            bg = rect.get("fill", "black").lower()
            children = children[1:]
    if not children:
        if not (re.fullmatch(r"#[0-9a-f]{3}(?:[0-9a-f]{3})?", bg) or bg in {"white", "black", "none"}):
            return unknown
        return "SVG 仅含背景或空白画布"
    if len(children) != 1 or len(children[0]):
        return unknown
    shape = children[0]
    tag = _local_xml_tag(shape.tag)
    allowed = {"stroke", "fill", "stroke-width"}
    if tag == "line":
        allowed.update(("x1", "y1", "x2", "y2"))
    elif tag == "polyline":
        allowed.add("points")
    else:
        return unknown
    if set(shape.attrib) - allowed or (tag == "polyline" and shape.get("fill", "black") != "none"):
        return unknown
    try:
        viewport = [float(root.get(k, default).removesuffix("px"))
                    for k, default in (("width", "300"), ("height", "150"))]
        if not all(math.isfinite(v) and v > 0 for v in viewport):
            return "SVG 画布尺寸无效"
        if "viewBox" in root.attrib:
            x0, y0, width, height = map(float, root.get("viewBox").replace(",", " ").split())
        else:
            x0 = y0 = 0.0
            width = float(root.get("width", "300").removesuffix("px"))
            height = float(root.get("height", "150").removesuffix("px"))
        if tag == "line":
            points = [float(shape.get(k, "0")) for k in ("x1", "y1", "x2", "y2")]
        else:
            points = [float(v) for v in shape.get("points", "").replace(",", " ").split()]
        stroke_width = float(shape.get("stroke-width", "1"))
    except ValueError:
        return unknown
    if len(points) < 4 or len(points) % 2 or not all(math.isfinite(v) for v in (*points, x0, y0, width, height, stroke_width)):
        return unknown
    colors = {"black": "#000000", "#000": "#000000", "white": "#ffffff", "#fff": "#ffffff", "none": "#ffffff"}
    bg = colors.get(bg, bg)
    ink = shape.get("stroke", "none").lower()
    if ink == "none" or stroke_width == 0:
        return "SVG 线条未着色"
    ink = colors.get(ink, ink)
    if not all(re.fullmatch("#[0-9a-f]{6}", c) for c in (bg, ink)):
        return unknown
    if ink == bg:
        return "SVG 线条与背景同色"
    coords = list(zip(points[::2], points[1::2]))
    inside = any(a != b and x0 < (a[0] + b[0]) / 2 < x0 + width and y0 < (a[1] + b[1]) / 2 < y0 + height
                 for a, b in zip(coords, coords[1:]))
    xs, ys = points[::2], points[1::2]
    free_margin = max(min(xs) - x0, min(ys) - y0, x0 + width - max(xs), y0 + height - max(ys))
    if width > 0 and height > 0 and stroke_width > 0 and inside and free_margin > 4 * stroke_width:
        return None
    return unknown


def _render_image(ext: str, data: bytes) -> Tuple[Optional[str], Optional[dict]]:
    """Optional in-process renderer. Only the invoking operator can enable it."""
    try:
        from PIL import Image
        pillow_version = importlib.metadata.version("Pillow")
        pages = []
        visible = False

        def inspect(image):
            nonlocal visible
            if image.width * image.height * 4 > _RASTER_LIMIT:
                raise ValueError("超出像素预算")
            rgba = image.convert("RGBA")
            white = Image.new("RGBA", rgba.size, "white")
            white.alpha_composite(rgba)
            rgb = white.convert("RGB")
            has_detail = any(low != high for low, high in rgb.getextrema())
            pages.append({"width": rgb.width, "height": rgb.height, "mode": "RGB",
                          "visible": has_detail, "pixel_sha256": hashlib.sha256(rgb.tobytes()).hexdigest()})
            visible |= has_detail

        if ext == ".pdf":
            import pypdfium2 as pdfium
            tool = "pypdfium2 + Pillow"
            version = f"{importlib.metadata.version('pypdfium2')} (PDFium {pdfium.PDFIUM_INFO}) + {pillow_version}"
            parameters = {"scale": 2, "annotations": True, "background": "white", "pages": "all"}
            with pdfium.PdfDocument(data) as doc:
                if not len(doc):
                    return "PDF 没有页面", None
                for idx in range(len(doc)):
                    page = doc[idx]
                    try:
                        width, height = page.get_size()
                        if math.ceil(width * 2) * math.ceil(height * 2) * 4 > _RASTER_LIMIT:
                            raise ValueError("超出像素预算")
                        bitmap = page.render(scale=2, draw_annots=True, fill_color=(255, 255, 255, 255))
                        try:
                            inspect(bitmap.to_pil())
                        finally:
                            bitmap.close()
                    finally:
                        page.close()
        else:
            tool, version = "Pillow", pillow_version
            parameters = {"background": "white", "frames": "all", "mode": "RGB"}
            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as image:
                for idx in range(getattr(image, "n_frames", 1)):
                    image.seek(idx)
                    inspect(image)
        receipt = {"source_sha256": hashlib.sha256(data).hexdigest(), "tool": tool,
                   "tool_version": version, "parameters": parameters, "pages": pages}
        return (None if visible else "渲染后全部页面为纯单色空白画布"), receipt
    except Exception as exc:
        # Optional backends report malformed/unsupported/encrypted inputs
        # using different exception classes. None can establish visibility.
        return _Pending(f"渲染未完成 ({type(exc).__name__}): {exc}"), None


def _json_result(value, pointer):
    if pointer is None:
        if isinstance(value, dict):
            if "results" in value:
                return value["results"]
            return {k: v for k, v in value.items() if k not in {"version", "schema_version"}}
        return value
    for token in pointer.split("/")[1:]:
        name = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list) and re.fullmatch("0|[1-9][0-9]*", name):
            value = value[int(name)]
        elif isinstance(value, dict):
            value = value[name]
        else:
            raise KeyError(name)
    return value


def _json_numeric_count(value, *, allow_nonfinite):
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return 1
    if isinstance(value, float):
        if math.isfinite(value):
            return 1
        if not allow_nonfinite:
            raise ValueError("JSON 含未声明的非有限数值")
        return 0
    if isinstance(value, str) and value.strip().lower() in _NONFINITE_STR_TOKENS and not allow_nonfinite:
        raise ValueError("JSON 含未声明的非有限数值")
    if isinstance(value, (dict, list)):
        items = value.values() if isinstance(value, dict) else value
        return sum(_json_numeric_count(v, allow_nonfinite=allow_nonfinite) for v in items)
    return 0


def _validate_tabular_or_json(path: Path, data: bytes, *, allow_nonfinite: bool, contract=None) -> Optional[str]:
    try:
        text = data.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        return "数据文件不是有效的 UTF-8 文本"
    if not text:
        return "数据文件内容为空"
    contract = contract or {}
    if path.suffix.lower() == ".json":
        try:
            parsed = json.loads(text)
            _json_numeric_count(parsed, allow_nonfinite=allow_nonfinite)
            result = _json_result(parsed, contract.get("json_pointer"))
            if not _json_numeric_count(result, allow_nonfinite=allow_nonfinite):
                return "JSON 结果区没有有效数值记录"
        except (ValueError, RecursionError) as exc:
            return f"JSON 数据无效: {exc}"
        except (KeyError, IndexError):
            return "JSON 结果路径不存在"
        return None

    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(("#", "%", "!"))]
    if not lines:
        return "表格数据文件缺少非注释数据行"
    ext = path.suffix.lower()
    delim = "\t" if ext == ".tsv" else ("," if ext == ".csv" or "," in lines[0] else None)
    reader = csv.reader(lines, delimiter=delim) if delim else (ln.split() for ln in lines)
    header = contract.get("header")
    numeric_cells = 0
    for i, row in enumerate(reader):
        if i == 0 and header is True:
            continue
        numbers = 0
        has_label = False
        for cell in row:
            token = cell.strip()
            if not token:
                continue
            try:
                value = float(token.replace("D", "E").replace("d", "e"))
            except ValueError:
                has_label = True
                continue
            if math.isfinite(value):
                numbers += 1
            elif not allow_nonfinite:
                return f"表格数据含未声明的非有限数值 ({token})"
        if i == 0 and header is None and has_label:
            # An undeclared mixed first row may be headings, including times
            # written as numbers. A labelled first data row can declare header=false.
            continue
        numeric_cells += numbers
    return None if numeric_cells else "表格数据区没有有效数值行，请核对表头契约"


def _inspect_content(path, data, *, allow_nonfinite=False, contract=None, render_images=False):
    ext = path.suffix.lower()
    if not data:
        return "文件字节大小为 0", None
    if ext in (".png", ".jpeg", ".jpg", ".pdf", ".svg"):
        validator = {".png": _validate_png, ".jpeg": _validate_jpeg, ".jpg": _validate_jpeg,
                     ".pdf": _validate_pdf, ".svg": _validate_svg}[ext]
        reason = validator(data)
        if render_images and isinstance(reason, _Pending) and ext != ".svg":
            return _render_image(ext, data)
        return reason, None
    if ext == ".eps":
        if len(data) < 64 or not data.startswith((b"%!PS-Adobe", b"\xc5\xd0\xd3\xc6")):
            return "EPS 文件头签名无效或内容过短", None
        return _Pending("EPS 可见内容待核"), None
    if ext in (".csv", ".tsv", ".dat", ".json"):
        return _validate_tabular_or_json(path, data, allow_nonfinite=allow_nonfinite, contract=contract), None
    return (None if data.strip() else "文本产物内容为空白"), None


def validate_artifact_content(path: Path, *, allow_nonfinite: bool = False) -> Optional[str]:
    """兼容单文件调用：只有内容已证实才返回 None，待核与失败均返回原因。"""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return "目标不是常规文件"
        return _inspect_content(path, path.read_bytes(), allow_nonfinite=allow_nonfinite)[0]
    except OSError as exc:
        return f"无法读取文件: {exc}"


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


def _coverage_requirements(spec):
    """Expand and validate exactly the same denominator for lock-spec and check."""
    errors = []
    def reject(category, item, reason):
        errors.append({"category": category, "item": item, "reason": reason})

    def labels(key, axis=False):
        raw = spec.get(key, [])
        if not isinstance(raw, list):
            reject("invalid_spec", key, "规格字段必须为列表")
            return []
        result = []
        for item in raw:
            if axis and type(item) in (int, float):
                item = str(item)
            if not isinstance(item, str) or not item.strip():
                reject("empty_axis" if axis else "empty_templates", key, "规格条目必须是非空名称")
            else:
                result.append(item.strip())
        if axis and (not result or len(set(result)) != len(result)):
            reject("empty_axis" if not result else "duplicate_axis", key, "算例轴与方法轴必须非空且名称唯一")
        return result

    for key in ("allow_nonfinite", "require_upstream_lineage"):
        if key in spec and type(spec[key]) is not bool:
            reject("invalid_spec", key, "必须为 JSON 布尔值")
    for key in ("active_batch_id", "lineage_manifest"):
        if key in spec and (not isinstance(spec[key], str) or (key == "lineage_manifest" and not spec[key].strip())):
            reject("invalid_spec", key, "必须为非空字符串")
    for key in ("allow_identical_groups", "archived_blacklist_hashes", "archived_path_globs"):
        if key in spec:
            labels(key)
    cases, methods = labels("cases", True), labels("methods", True)
    contracts = spec.get("data_contracts", {})
    if not isinstance(contracts, dict):
        reject("invalid_data_contract", "data_contracts", "数据契约必须按产物模板或相对路径索引")
        contracts = {}
    for key, contract in contracts.items():
        suffix = Path(key).suffix.lower()
        if not isinstance(contract, dict) or not contract:
            reject("invalid_data_contract", key, "数据契约必须为非空对象")
        elif suffix == ".json":
            pointer = contract.get("json_pointer")
            if (set(contract) != {"json_pointer"} or not isinstance(pointer, str)
                    or pointer and not pointer.startswith("/") or re.search(r"~(?![01])", pointer)):
                reject("invalid_data_contract", key, "JSON 结果路径必须为有效的 JSON Pointer")
        elif suffix in (".csv", ".tsv", ".dat"):
            if set(contract) != {"header"} or not isinstance(contract["header"], bool):
                reject("invalid_data_contract", key, "表头标记 header 必须为布尔值")
        else:
            reject("invalid_data_contract", key, "仅数值表格和 JSON 支持此契约")

    items = []
    by_path = {}
    recognized = set()
    cell_key = "cell_artifacts" if spec.get("cell_artifacts") or "required_artifacts" not in spec else "required_artifacts"
    for group, key, required in (("cell", cell_key, {"case", "method"}), ("case", "case_artifacts", {"case"}),
                                ("global", "global_artifacts", set())):
        for i, tpl in enumerate(labels(key)):
            try:
                fields = []
                for _, name, format_spec, conversion in string.Formatter().parse(tpl):
                    if name is not None:
                        if format_spec or conversion:
                            raise ValueError("不能含格式化修饰符")
                        fields.append(name)
                if set(fields) != required:
                    raise ValueError(f"所需占位符为 {sorted(required)}")
            except ValueError as exc:
                reject(f"invalid_{group}_template", tpl, f"产物模板无效: {exc}")
                continue
            recognized.add(tpl)
            for case in cases if "case" in required else [""]:
                for method in methods if "method" in required else [""]:
                    path = tpl.format(case=case, method=method).replace("\\", "/")
                    recognized.add(path)
                    parts = path.split("/")
                    if path.startswith("/") or re.match(r"^[A-Za-z]:", path) or ".." in parts or not path.strip("./"):
                        reject("unsafe_artifact_path", path, "产物必须位于目标根目录内")
                        continue
                    slot = f"{case}×{method}" if group == "cell" else (case or "global")
                    items.append((f"{group}:{i}", f"{slot}:{i}", path))
                    by_path[path] = contracts.get(path, contracts.get(tpl, {}))
    for name in set(contracts) - recognized:
        reject("invalid_data_contract", name, "数据契约没有对应的必交产物")
    if not items:
        reject("empty_templates", "artifacts", "规范化后没有必交产物")
    return cases, methods, items, by_path, errors


def _check_lineage_graph(root, verified, records, batch, recorded, required, archived, blacklist, report):
    """从已验证的必交文件沿输入边遍历，错误传播至其下游必交文件。"""
    from graphlib import TopologicalSorter, CycleError
    from collections import defaultdict

    pending = list(verified)
    digests = dict(verified)
    paths = set()
    invalid = set()
    parents = defaultdict(set)
    identities = {}

    def reject(category, name, reason, source=""):
        report(category, name + (" <- " + source if source else ""), reason)
        invalid.add(name)

    for name in verified:
        stat_result = (root / name).stat()
        identity = (stat_result.st_dev, stat_result.st_ino)
        other = identities.setdefault(identity, name)
        if other != name:
            reject("template_path_collision", name, "多个必交项指向同一物理文件", other)
            invalid.add(other)

    while pending:
        name = pending.pop()
        if name in paths:
            continue
        paths.add(name)
        rec = records.get(name)
        if not isinstance(rec, dict):
            reject("untracked_artifact_lineage", name, "产物未登记在批次清单中")
            continue
        if batch and rec.get("batch_id", recorded) != batch:
            reject("mixed_generation_data", name, "产物批次不符")
        if str(rec.get("sha256","")).lower() != digests[name]:
            reject("lineage_hash_mismatch", name, "产物摘要与清单不一致")
        if not required:
            continue
        inputs = rec.get("upstream_inputs")
        if not isinstance(inputs,list) or not inputs:
            reject("missing_upstream_inputs", name, "缺少输入记录")
            continue
        for row in inputs:
            if (not isinstance(row,dict) or not isinstance(row.get("path"),str)
                    or not row["path"].strip() or not isinstance(row.get("sha256"),str)
                    or not re.fullmatch(r"[a-fA-F0-9]{64}",row["sha256"])):
                reject("invalid_upstream_input", name, "输入须提供路径和 SHA-256")
                continue
            rel = row["path"].strip()
            if archived(rel):
                reject("archived_upstream_input", name, "上游路径属于归档批次", rel)
                continue
            file, err = _resolve_under_target(root,rel)
            if err or file is None or not file.is_file():
                reject("missing_upstream_file", name, err or "上游文件不存在", rel)
                continue
            canonical = file.resolve().relative_to(root).as_posix()
            if archived(canonical):
                reject("archived_upstream_realpath", name, "上游实际路径属于归档批次", rel)
                continue
            st = file.stat()
            canonical = identities.get((st.st_dev,st.st_ino),canonical)
            if canonical not in digests:
                digests[canonical] = _file_sha256(file)
            if digests[canonical] in blacklist:
                reject("archived_upstream_hash", name, "上游摘要已归档", rel)
            elif row["sha256"].lower() != digests[canonical]:
                reject("upstream_hash_drift", name, "上游摘要与磁盘不一致", rel)
            if canonical in records or canonical in verified:
                parents[name].add(canonical)
                pending.append(canonical)

    graph = TopologicalSorter({name:parents[name] for name in paths})
    try:
        graph.prepare()
    except CycleError as exc:
        reject("lineage_cycle",exc.args[1][0],"上游存在循环或自引用")
    resolved = set()
    while graph.is_active():
        ready = graph.get_ready()
        for name in ready:
            if parents[name] & invalid:
                invalid.add(name)
        resolved.update(ready)
        graph.done(*ready)
    return invalid | (paths - resolved)


def evaluate_coverage(
    target_dir: Path,
    spec_doc: Dict[str, Any],
    *,
    expected_spec_sha256: str = "",
    lock_file: Optional[Path] = None,
    require_lock: bool = False,
    render_images: bool = False,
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

    cases, methods, expected_items, contracts, spec_errors = _coverage_requirements(spec_doc)
    violations.extend(spec_errors)

    if spec_errors:
        # 输入格式错误时停止展开，避免把错误类型当成真值或可迭代对象。
        spec_doc = {}
    allow_nonfinite = spec_doc.get("allow_nonfinite") is True
    allow_identical: Set[str] = {str(x).strip() for x in (spec_doc.get("allow_identical_groups") or []) if str(x).strip()}
    blacklist_hashes: Set[str] = {
        str(h).strip().lower() for h in (spec_doc.get("archived_blacklist_hashes") or []) if str(h).strip()
    }
    archived_globs: List[str] = [str(g).strip() for g in (spec_doc.get("archived_path_globs") or []) if str(g).strip()]
    active_batch_id = str(spec_doc.get("active_batch_id") or "").strip()
    require_lineage = bool(spec_doc.get("require_upstream_lineage", bool(active_batch_id)))

    pending_artifacts = []
    render_evidence = {}
    failed_content_paths = set()

    seen_rel_paths: Dict[str, Tuple[str, str]] = {}
    hashes_by_group: Dict[str, Dict[str, List[Tuple[str, str]]]] = {}
    verified_artifacts: Dict[str, str] = {}

    def _matches_archived_glob(rel_or_real: str) -> bool:
        norm = rel_or_real.replace("\\", "/")
        return any(fnmatch.fnmatch(norm, pat) or fnmatch.fnmatch(norm.lower(), pat.lower()) for pat in archived_globs)

    for group_key, slot_label, rel_str in (expected_items if not spec_errors else []):
        norm_rel = rel_str.replace("\\", "/").strip()
        fold_key = norm_rel.casefold() if os.name == "nt" else norm_rel
        if fold_key in seen_rel_paths:
            first_path, first_slot = seen_rel_paths[fold_key]
            failed_content_paths.add(first_path)
            add_violation(
                "template_path_collision",
                norm_rel,
                f"不同算例槽位 ({first_slot} 与 {slot_label}) 映射到同一物理路径",
            )
            continue
        seen_rel_paths[fold_key] = norm_rel, slot_label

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
        try:
            if not cand.is_file():
                raise ValueError("目标不是常规文件")
            data = cand.read_bytes()
            content_err, evidence = _inspect_content(
                cand, data, allow_nonfinite=allow_nonfinite, contract=contracts.get(norm_rel),
                render_images=render_images,
            )
        except (OSError, ValueError) as exc:
            content_err, evidence = str(exc), None
        if evidence is not None:
            render_evidence[norm_rel] = evidence
        if isinstance(content_err, _Pending):
            pending_artifacts.append(norm_rel)
            add_violation("visibility_pending", norm_rel, str(content_err))
            continue
        if content_err:
            add_violation("corrupt_or_empty_artifact", norm_rel, f"产物防伪校验未通过 ({slot_label}): {content_err}")
            continue

        digest = hashlib.sha256(data).hexdigest()
        if digest in blacklist_hashes:
            add_violation("archived_hash_hit", norm_rel, f"产物 SHA-256 ({digest[:16]}...) 命中历史归档/作废批次黑名单")
            continue

        verified_artifacts[norm_rel] = digest
        if group_key not in allow_identical and norm_rel not in allow_identical:
            hashes_by_group.setdefault(group_key, {}).setdefault(digest, []).append((norm_rel, slot_label))

    for group_key, digest_map in hashes_by_group.items():
        for digest, owners in digest_map.items():
            if len(owners) > 1:
                failed_content_paths.update(name for name, _ in owners)
                examples = ", ".join(f"{slot} ({name})" for name, slot in owners[:4])
                add_violation(
                    "duplicate_artifact_hash",
                    group_key,
                    f"检测到 {len(owners)} 个不同槽位产物字节完全相同 (SHA-256={digest[:16]}...): {examples}",
                )

    # 现役数据代次血缘清单核验
    lineage_start = len(violations)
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
                    failed_content_paths.update(_check_lineage_graph(
                        root, verified_artifacts, art_records, active_batch_id, recorded_batch,
                        require_lineage, _matches_archived_glob, blacklist_hashes, add_violation))

    if any(v["category"] in {"missing_lineage_manifest","invalid_lineage_manifest",
                             "batch_id_mismatch","missing_artifact_lineage"}
           for v in violations[lineage_start:]):
        failed_content_paths.update(verified_artifacts)
    passed = len(verified_artifacts.keys() - failed_content_paths)
    pending = len(set(pending_artifacts) - failed_content_paths)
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
        "verified_artifact_count": passed,
        "failed_artifact_count": len(expected_items) - passed - pending,
        "pending_artifact_count": pending,
        "render_evidence": render_evidence,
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
    p_chk.add_argument("--render-images", action="store_true",
                       help="显式使用本机可选 Pillow/PDFium 渲染待核 PDF、JPEG 或 PNG，记录原件与像素摘要")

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
        errors = (_coverage_requirements(spec_doc)[-1] if isinstance(spec_doc, dict)
                  else [{"category": "invalid_spec", "item": "spec", "reason": "覆盖规格必须为 JSON 对象"}])
        if errors:
            print(json.dumps({"ok": False, "violations": errors}, ensure_ascii=False))
            return 2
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
            render_images=args.render_images,
        )
    except (OSError, ValueError) as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) + "\n")
        return 2

    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

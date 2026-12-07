# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.upstream_audit - 上游配置仓库专属审计（SVG 几何排版自检与版本标签同步核验）。"""

from __future__ import annotations

import contextlib
import json
import math
import re
import subprocess
import xml.etree.ElementTree as ET

from . import _facade
from .config import _optional_text


def _parse_svg_pixel_length(raw):
    """安全解析纯数值或 px 单位的 SVG 长度；遇到百分比或其他非像素单位返回 None。"""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    m = re.fullmatch(r'([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(px)?', text, re.I)
    if not m:
        return None
    try:
        val = float(m.group(1))
    except ValueError:
        return None
    return val if (math.isfinite(val) and val > 0) else None


def audit_svg_geometry(rel_path, raw_text):
    """单源 SVG 几何与排版自检（右溢框、兄弟胶囊碰撞、正交线穿字、悬空断连路径、箭头双翼遮挡、前导空格缩进塌陷）。"""
    findings = []

    def emit(line_no, category, token, reason):
        findings.append({
            'file': rel_path,
            'line': line_no,
            'category': category,
            'token': token,
            'reason': reason,
        })

    for line_no, raw_ln in enumerate(raw_text.splitlines(), 1):
        m_lead = re.search(r'<text\b[^>]*>([ \t]+)(\S[^<]*)', raw_ln)
        if m_lead:
            emit(
                line_no,
                'svg_leading_space_indent',
                m_lead.group(2)[:48],
                'SVG <text> 含前导空格（XML 会折叠缩进），请改用精确 x 坐标缩进',
            )

    try:
        tree = ET.fromstring(raw_text)
    except ET.ParseError as exc:
        emit(1, 'svg_parse_error', str(exc)[:80], 'SVG XML 解析失败')
        return findings

    fonts = {}
    bolds = {}
    strokes = {}
    for m in re.finditer(r'\.([A-Za-z0-9_-]+)\s*\{([^}]*)\}', raw_text):
        cls, body = m.group(1), m.group(2)
        fm = re.search(r'font-size\s*:\s*([0-9.]+)\s*px', body)
        if fm:
            with contextlib.suppress(ValueError):
                fonts[cls] = float(fm.group(1))
        if re.search(r'font-weight\s*:\s*(?:700|800|bold)', body):
            bolds[cls] = True
        sm = re.search(r'stroke-width\s*:\s*([0-9.]+)', body)
        if sm:
            with contextlib.suppress(ValueError):
                strokes[cls] = float(sm.group(1))

    def _parse_segs(d_attr):
        toks = re.findall(r'[MLHVZmlhvz]|-?\d+(?:\.\d+)?', d_attr)
        segs, i, cx, cy = [], 0, 0.0, 0.0
        cmd = ''
        while i < len(toks):
            if toks[i].isalpha():
                cmd = toks[i]
                i += 1
                continue
            if cmd == 'M' and i + 1 < len(toks):
                cx, cy = float(toks[i]), float(toks[i + 1])
                i += 2
                cmd = 'L'
            elif cmd == 'L' and i + 1 < len(toks):
                nx, ny = float(toks[i]), float(toks[i + 1])
                segs.append((cx, cy, nx, ny))
                cx, cy = nx, ny
                i += 2
            else:
                i += 1
        return segs

    def _est_w(txt, fpx, is_bold):
        scale = 1.07 if is_bold else 1.0
        return sum((fpx * 1.0 if ord(ch) > 127 else fpx * 0.57) for ch in txt) * scale

    vb_raw = (tree.attrib.get('viewBox') or '').strip()
    vb_parts = [p for p in re.split(r'[\s,]+', vb_raw) if p] if vb_raw else []
    vb_w = None
    if len(vb_parts) >= 4:
        vb_w = _parse_svg_pixel_length(vb_parts[2])
        if vb_w is None or _parse_svg_pixel_length(vb_parts[3]) is None:
            return findings
    else:
        raw_w = tree.attrib.get('width')
        if raw_w is None or not str(raw_w).strip():
            vb_w = 1440.0
        else:
            vb_w = _parse_svg_pixel_length(raw_w)
            if vb_w is None:
                # 含百分比（如 width="100%"）或非像素单位且无 viewBox 的合法响应式 SVG：跳过像素几何断言，不抛异常。
                return findings
    elems = list(tree.iter())
    rects = []
    paths_ordered = []
    texts = []
    for idx, el in enumerate(elems):
        if el.tag.endswith('rect'):
            try:
                rw = float(el.attrib.get('width', 0))
                rh = float(el.attrib.get('height', 0))
                if rw < vb_w - 2 and rw > 0 and rh > 0:
                    rects.append((idx, float(el.attrib.get('x', 0)), float(el.attrib.get('y', 0)), rw, rh))
            except ValueError:
                continue
        elif el.tag.endswith('path') and el.attrib.get('d'):
            paths_ordered.append((idx, el, _parse_segs(el.attrib['d'])))
        elif el.tag.endswith('text') and (el.text or '').strip() and 'rotate' not in (el.attrib.get('transform') or ''):
            texts.append(el)

    pill_or_title_classes = {
        'pill-blue', 'pill-green', 'pill-amber', 'pill-purple', 'pill-slate', 'pill-rose',
        'layer-tag', 'title', 'subtitle',
    }

    for el in texts:
        txt = (el.text or '').strip()
        cls = (el.attrib.get('class') or '').strip()
        st = el.attrib.get('style') or ''
        fm = re.search(r'font-size\s*:\s*([0-9.]+)\s*px', st)
        fpx = fonts.get(cls, 13.5)
        if fm:
            with contextlib.suppress(ValueError):
                fpx = float(fm.group(1))
        is_bold = bool(re.search(r'font-weight\s*:\s*(?:700|800|bold)', st)) or bolds.get(cls, False)
        try:
            x, y = float(el.attrib.get('x', 0)), float(el.attrib.get('y', 0))
        except ValueError:
            continue
        w = _est_w(txt, fpx, is_bold)
        anc = el.attrib.get('text-anchor', 'start')
        x0 = x - w / 2 if anc == 'middle' else (x - w if anc == 'end' else x)
        x1 = x0 + w
        y0, y1 = y - fpx * 0.85, y + fpx * 0.2
        cands = [r for r in rects if r[1] <= x <= r[1] + r[3] and r[2] <= y <= r[2] + r[4]]
        if cands:
            inner = min(cands, key=lambda r: r[3] * r[4])
            if x1 > inner[1] + inner[3] - 1.0:
                emit(
                    1, 'svg_text_overflow',
                    f'{txt[:60]} ({x1:.1f} > {inner[1] + inner[3]:.1f})',
                    'SVG 盒内文本右边界溢出或紧贴外框，请收短文案或增宽卡片',
                )
            for r in rects:
                if r == inner:
                    continue
                if (
                    r[4] <= 32
                    and r[1] >= inner[1] and r[1] + r[3] <= inner[1] + inner[3]
                    and r[2] >= inner[2] and r[2] + r[4] <= inner[2] + inner[4]
                    and not (r[1] <= x <= r[1] + r[3] and r[2] <= y <= r[2] + r[4])
                ):
                    if (x1 > r[1] - 2.0 and x0 < r[1] + r[3] + 2.0) and (y1 > r[2] and y0 < r[2] + r[4]):
                        emit(
                            1, 'svg_pill_collision',
                            f'{txt[:48]} vs pill[{r[1]:.0f},{r[1]+r[3]:.0f}]',
                            'SVG 标题文本与同卡片右侧胶囊发生水平碰撞，请调整字号或胶囊布局',
                        )
        elif cls not in pill_or_title_classes:
            ly_top, ly_bot = y - fpx * 0.8, y + fpx * 0.2
            for _, _, segs in paths_ordered:
                for sx0, sy0, sx1, sy1 in segs:
                    if abs(sx0 - sx1) < 0.5:
                        lx, y_lo, y_hi = sx0, min(sy0, sy1), max(sy0, sy1)
                        if (x0 + 2 < lx < x1 - 2) and (y_lo < ly_bot - 1 and y_hi > ly_top + 1):
                            emit(
                                1, 'svg_line_crosses_text',
                                f'x={lx:.0f} crosses {txt[:40]}',
                                'SVG 垂直线段正交贯穿无底衬独立文本，请调整标签坐标或连线位置',
                            )
                    elif abs(sy0 - sy1) < 0.5:
                        ly, x_lo, x_hi = sy0, min(sx0, sx1), max(sx0, sx1)
                        if (ly_top + 2 < ly < ly_bot - 2) and (x_lo < x1 - 1 and x_hi > x0 + 1):
                            emit(
                                1, 'svg_line_crosses_text',
                                f'y={ly:.0f} crosses {txt[:40]}',
                                'SVG 水平线段正交贯穿无底衬独立文本，请调整标签坐标或连线位置',
                            )

    for idx_p, (p_ord, el, segs) in enumerate(paths_ordered):
        if not segs:
            continue
        px, py = segs[0][0], segs[0][1]
        on_rect = any(
            (rx - 4 <= px <= rx + rw + 4 and (abs(py - ry) <= 4 or abs(py - (ry + rh)) <= 4))
            or (ry - 4 <= py <= ry + rh + 4 and (abs(px - rx) <= 4 or abs(px - (rx + rw)) <= 4))
            for _, rx, ry, rw, rh in rects
        )
        on_other_path = any(
            (min(a0, a1) - 4 <= px <= max(a0, a1) + 4 and min(b0, b1) - 4 <= py <= max(b0, b1) + 4
             and (abs(px - a0) <= 4 if abs(a0 - a1) < 0.5 else (abs(py - b0) <= 4 if abs(b0 - b1) < 0.5 else True)))
            for j, (_, _, osegs) in enumerate(paths_ordered) if j != idx_p for a0, b0, a1, b1 in osegs
        )
        cls = (el.attrib.get('class') or '').strip()
        has_marker = (
            bool(el.attrib.get('marker-end'))
            or 'marker-end' in (el.attrib.get('style') or '')
            or (cls.startswith('link') and cls != 'link-plain')
        )
        is_oblique_plot_curve = (
            not has_marker
            and not cls.startswith('link')
            and any(abs(x0 - x1) >= 0.5 and abs(y0 - y1) >= 0.5 for x0, y0, x1, y1 in segs)
        )
        if not is_oblique_plot_curve and not (on_rect or on_other_path):
            emit(
                1, 'svg_disconnected_path',
                f"({px:.0f},{py:.0f}) d={el.attrib['d'][:60]}",
                'SVG 路径起点未附着于任何矩形边界或相邻路径（疑似悬空断连）',
            )
        if not has_marker:
            continue
        try:
            sw = strokes.get(cls, float(el.attrib.get('stroke-width', 2.0)))
        except ValueError:
            sw = 2.0
        sx0, sy0, sx1, sy1 = segs[-1]
        wing = 8.0 * sw
        if abs(sx0 - sx1) < 0.5:
            wy0 = sy1 - wing if sy1 > sy0 else sy1
            wy1 = sy1 if sy1 > sy0 else sy1 + wing
            wx0, wx1 = sx1 - 4.0 * sw, sx1 + 4.0 * sw
        elif abs(sy0 - sy1) < 0.5:
            wx0 = sx1 - wing if sx1 > sx0 else sx1
            wx1 = sx1 if sx1 > sx0 else sx1 + wing
            wy0, wy1 = sy1 - 4.0 * sw, sy1 + 4.0 * sw
        else:
            continue
        for ridx, rx, ry, rw, rh in rects:
            if ridx > p_ord and (rx < wx1 and rx + rw > wx0 and ry < wy1 and ry + rh > wy0):
                emit(
                    1, 'svg_arrowhead_occluded',
                    f"{el.attrib['d']} vs rect({rx:.0f},{ry:.0f},{rw:.0f},{rh:.0f})",
                    'SVG 箭头双翼被后绘制胶囊或矩形遮挡，请拉大垂直/水平间距',
                )
    return findings


def _collect_upstream_release_sync(root, git_env):
    """只读核验上游仓库版本元信息（plugin.json / CHANGELOG.md / CITATION.cff）及本地 Git 标签滞后状态。"""
    plugin_p = root / 'template' / 'user-guard' / 'plugin.json'
    changelog_p = root / 'CHANGELOG.md'
    citation_p = root / 'CITATION.cff'
    version_findings = []
    plugin_ver = ''
    if plugin_p.is_file():
        try:
            plugin_ver = str((json.loads(plugin_p.read_text(encoding='utf-8-sig')) or {}).get('version') or '').strip()
        except (OSError, ValueError):
            plugin_ver = ''
    changelog_ver = ''
    if changelog_p.is_file():
        m_cl = re.search(r'(?m)^## \[([^\]]+)\]', _optional_text(changelog_p))
        if m_cl:
            changelog_ver = m_cl.group(1).strip()
    citation_ver = ''
    if citation_p.is_file():
        m_cf = re.search(r'(?m)^version\s*:\s*["\']?([^"\'\r\n#]+)["\']?', _optional_text(citation_p))
        if m_cf:
            citation_ver = m_cf.group(1).strip()
    if plugin_ver:
        if changelog_ver and changelog_ver != plugin_ver:
            version_findings.append({
                'file': 'CHANGELOG.md',
                'line': 1,
                'category': 'version_metadata_mismatch',
                'token': f'{changelog_ver} != {plugin_ver}',
                'reason': f'CHANGELOG.md 顶部版本（{changelog_ver}）与 template/user-guard/plugin.json（{plugin_ver}）不一致',
            })
        if citation_p.is_file() and citation_ver != plugin_ver:
            version_findings.append({
                'file': 'CITATION.cff',
                'line': 1,
                'category': 'version_metadata_mismatch',
                'token': f'{citation_ver or "<missing>"} != {plugin_ver}',
                'reason': f'CITATION.cff version（{citation_ver or "缺失"}）与 template/user-guard/plugin.json（{plugin_ver}）不一致',
            })

    expected_tag = f'V{plugin_ver}' if plugin_ver else ''
    sync = {
        'plugin_version': plugin_ver or None,
        'changelog_version': changelog_ver or None,
        'citation_version': citation_ver or None,
        'expected_tag': expected_tag or None,
        'head_commit': None,
        'latest_tag': None,
        'latest_tag_commit': None,
        'expected_tag_exists': False,
        'expected_tag_matches_head': False,
        'commits_since_latest_tag': None,
        'needs_version_bump': False,
        'needs_release_reminder': False,
        'reminder': '',
    }
    try:
        head_p = subprocess.run(
            ['git', '-C', str(root), 'rev-parse', 'HEAD'],
            env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
        )
        if head_p.returncode == 0:
            head_sha = head_p.stdout.strip()
            sync['head_commit'] = head_sha
            desc_p = subprocess.run(
                ['git', '-C', str(root), 'describe', '--tags', '--abbrev=0'],
                env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
            )
            if desc_p.returncode == 0 and desc_p.stdout.strip():
                latest_tag = desc_p.stdout.strip()
                sync['latest_tag'] = latest_tag
                lt_p = subprocess.run(
                    ['git', '-C', str(root), 'rev-parse', f'{latest_tag}^{{commit}}'],
                    env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
                )
                if lt_p.returncode == 0:
                    sync['latest_tag_commit'] = lt_p.stdout.strip()
                cnt_p = subprocess.run(
                    ['git', '-C', str(root), 'rev-list', '--count', f'{latest_tag}..HEAD'],
                    env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
                )
                if cnt_p.returncode == 0 and cnt_p.stdout.strip().isdigit():
                    sync['commits_since_latest_tag'] = int(cnt_p.stdout.strip())
            if expected_tag:
                et_p = subprocess.run(
                    ['git', '-C', str(root), 'rev-parse', f'{expected_tag}^{{commit}}'],
                    env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
                )
                if et_p.returncode == 0 and et_p.stdout.strip():
                    sync['expected_tag_exists'] = True
                    sync['expected_tag_matches_head'] = (et_p.stdout.strip() == head_sha)
            st_p = subprocess.run(
                ['git', '-C', str(root), 'status', '--porcelain', '--untracked-files=normal'],
                env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
            )
            if st_p.returncode == 0:
                dirty_lines = [ln.rstrip('\r\n') for ln in st_p.stdout.splitlines() if ln.strip()]
                sync['worktree_clean'] = len(dirty_lines) == 0
                sync['dirty_file_count'] = len(dirty_lines)
                sync['dirty_files'] = dirty_lines[:64]
            if (
                (expected_tag and not sync['expected_tag_matches_head'])
                or (isinstance(sync['commits_since_latest_tag'], int) and sync['commits_since_latest_tag'] > 0)
                or (sync.get('expected_tag_exists') and sync.get('worktree_clean') is False)
            ):
                sync['needs_release_reminder'] = True
                if expected_tag and sync['expected_tag_exists'] and (
                    not sync['expected_tag_matches_head'] or sync.get('worktree_clean') is False
                ):
                    sync['needs_version_bump'] = True
                    cnt = sync['commits_since_latest_tag']
                    lead_hint = f'领先 {cnt} 个提交' if isinstance(cnt, int) and cnt > 0 else '已偏离原提交'
                    sync['reminder'] = (
                        f"当前版本 {plugin_ver or 'unknown'} 对应标签 {expected_tag} 已存在，但本地提交{lead_hint}；"
                        f"若准备发版推送，须先同步递增 plugin.json、CHANGELOG.md 与 CITATION.cff 版本号，"
                        f"再新建下一版本标签与 GitHub Release 并核对 Zenodo DOI（严禁复用或移动已发标签 {expected_tag}）。"
                    )
                else:
                    sync['reminder'] = (
                        f"本地版本（{plugin_ver or 'unknown'}）已领先最近标签（{sync['latest_tag'] or '无'}），"
                        f"推送后须提醒用户确认新建标签 {expected_tag or 'V<version>'}、发布 GitHub Release 并核对 Zenodo DOI 与仓库网页显示（严禁重打已发标签）。"
                    )
    except (OSError, subprocess.SubprocessError):
        pass
    return version_findings, sync


_facade.wrap_module_functions(globals())

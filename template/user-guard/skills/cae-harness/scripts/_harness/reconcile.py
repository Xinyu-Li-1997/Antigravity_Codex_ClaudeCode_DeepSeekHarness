# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.reconcile - 统一基线冻结、义务结算与确定性机械对账表引擎。"""

from __future__ import annotations

import ast
import datetime
import json
import os
import re
import stat
import subprocess
import uuid
from pathlib import Path

from . import _facade
from .config import (
    HarnessError,
    IGNORED_DIRS,
    NAMED_TEXT_FILES,
    SOURCE_EXTENSIONS,
    _atomic_json,
    _atomic_text,
    _clean_git_env,
    _headless_tunables,
    _is_link,
    _positive_int,
    _read_json,
)
from .engines import (
    _normalize_rel_file,
    _snapshot_ignored_dirs,
    read_agentignore_patterns,
    snapshot_files,
)
from .grounding import (
    _grounding_excluded_dirs,
    _iter_visible_doc_lines,
)


def _dispatch_attr(name):
    override = _facade.resolve(name, None)
    if override is not None:
        return override
    from . import dispatch as _dispatch
    return getattr(_dispatch, name)


# ════════════════════════════════════════════════════════════════════════════
# ⑦B 统一基线冻结、义务结算与确定性机械对账表引擎
# ════════════════════════════════════════════════════════════════════════════

_RECONCILE_CODE_EXTS = {
    '.py', '.f90', '.f95', '.f03', '.f08', '.f', '.for', '.c', '.cpp', '.cc', '.cxx',
    '.cu', '.cuh', '.h', '.hpp', '.hh', '.jl', '.m', '.rs', '.go', '.ts', '.js',
    '.sh', '.bash', '.ps1', '.cmake', '.lean', '.inc',
}
_RECONCILE_DOC_EXTS = {'.md', '.rst', '.txt', '.tex'}
_RECONCILE_CONFIG_EXTS = {'.json', '.toml', '.yaml', '.yml', '.ini', '.cfg'}
_RECONCILE_GENERIC_SYMBOLS = frozenset({
    'main', 'setup', 'teardown', 'helper', 'config', 'status', 'result', 'render',
    'format', 'parse', 'load', 'save', 'read', 'write', 'check', 'build', 'update',
    'create', 'delete', 'remove', 'handle', 'process', 'execute', 'validate',
    'summary', 'report', 'record', 'state', 'client', 'server', 'worker', 'stream',
})
_RECONCILE_MD_LINK_RE = re.compile(r'(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
_RECONCILE_BACKTICK_RE = re.compile(r'`([^`\r\n]{2,160})`')
_RECONCILE_MAX_ACTIVE_FILES = 4000
_RECONCILE_TOP_SCREEN_ITEMS = 10


def _reconcile_git_prefix(root):
    """返回 root 相对于所属 Git 仓库根目录的 POSIX 前缀（位于仓库根时为空字符串；非仓库返回 None）。"""
    try:
        _r_res = Path(root).expanduser().resolve()
        if not any(os.path.lexists(p / '.git') for p in (_r_res, *_r_res.parents)):
            return None
        top_proc = subprocess.run(
            ['git', '--no-optional-locks', '-c', 'core.quotepath=false', '-C', str(root), 'rev-parse', '--show-toplevel'],
            env=_clean_git_env(), capture_output=True, text=True,
            encoding='utf-8', errors='replace', timeout=15,
        )
        if top_proc.returncode != 0:
            return None
        top_path = Path((top_proc.stdout or '').strip()).resolve()
        root_resolved = Path(root).expanduser().resolve()
        if root_resolved == top_path:
            return ''
        if root_resolved.is_relative_to(top_path):
            return root_resolved.relative_to(top_path).as_posix() + '/'
        return ''
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _strip_git_subpath_prefix(raw_path, prefix):
    norm = str(raw_path or '').replace('\\', '/').lstrip('./')
    if not norm:
        return None
    if not prefix:
        return norm
    if os.name == 'nt':
        if not norm.casefold().startswith(prefix.casefold()):
            return None
        return norm[len(prefix):] or None
    if not norm.startswith(prefix):
        return None
    return norm[len(prefix):] or None


def _reconcile_git_porcelain(root):
    """只读读取 Git 工作树脏文件状态（含未跟踪文件与中文路径，裁剪至 root 相对路径）；失败返回 None。"""
    prefix = _reconcile_git_prefix(root)
    if prefix is None:
        return None
    try:
        proc = subprocess.run(
            ['git', '--no-optional-locks', '-c', 'core.quotepath=false', '-C', str(root),
             'status', '--porcelain=v1', '-z', '--no-renames', '-uall', '--', '.'],
            env=_clean_git_env(), capture_output=True, timeout=15,
        )
        if proc.returncode != 0:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    dirty = {}
    for entry in (proc.stdout or b'').split(b'\0'):
        if len(entry) < 4:
            continue
        code = entry[:2].decode('ascii', errors='replace')
        rel = _strip_git_subpath_prefix(entry[3:].decode('utf-8', errors='replace'), prefix)
        if rel:
            dirty[rel] = code.strip() or code
    return dirty


def _reconcile_git_diff_names(root, base_ref):
    """对比指定 Git 基线引用与当前工作树（覆盖已提交、暂存、未暂存与未跟踪文件，精确支持中文与子目录）。"""
    prefix = _reconcile_git_prefix(root)
    if prefix is None:
        return None
    try:
        resolved = subprocess.run(
            ['git', '--no-optional-locks', '-c', 'core.quotepath=false', '-C', str(root),
             'rev-parse', '--verify', str(base_ref) + '^{commit}'],
            env=_clean_git_env(), capture_output=True, text=True,
            encoding='utf-8', errors='replace', timeout=15,
        )
        if resolved.returncode != 0:
            return None
        diff_proc = subprocess.run(
            ['git', '--no-optional-locks', '-c', 'core.quotepath=false', '-C', str(root),
             'diff', '--name-status', '--no-renames', '-z', str(base_ref), '--', '.'],
            env=_clean_git_env(), capture_output=True, timeout=20,
        )
        if diff_proc.returncode != 0:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    added, modified, deleted = set(), set(), set()
    tokens = [tok for tok in (diff_proc.stdout or b'').split(b'\0') if tok]
    idx = 0
    while idx + 1 < len(tokens):
        st_code = tokens[idx].decode('ascii', errors='replace').strip()[:1].upper()
        rel = _strip_git_subpath_prefix(tokens[idx + 1].decode('utf-8', errors='replace'), prefix)
        idx += 2
        if not rel:
            continue
        if st_code == 'A':
            added.add(rel)
        elif st_code == 'D':
            deleted.add(rel)
        else:
            modified.add(rel)
    porcelain = _reconcile_git_porcelain(root) or {}
    for rel, code in porcelain.items():
        if code == '??' and rel not in modified and rel not in deleted:
            added.add(rel)
    return {
        'base_commit': (resolved.stdout or '').strip(),
        'added': sorted(added),
        'modified': sorted(modified - added - deleted),
        'deleted': sorted(deleted),
    }


def capture_reconcile_baseline(root, *, ignore_dirs=None, ignore_patterns=None, pre_snapshot=None, capture_snapshot=True):
    """冻结任务开工时刻的授权目录范围基线（覆盖 Git HEAD、开工前已脏文件与内容/元数据快照）。"""
    root_path = Path(root).expanduser().resolve()
    if root_path.is_file():
        root_path = root_path.parent
    snap = pre_snapshot
    if snap is None and capture_snapshot and root_path.is_dir():
        try:
            snap = snapshot_files(root_path, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
        except (HarnessError, OSError):
            snap = None
    file_snap = {}
    uses_stat = False
    if isinstance(snap, dict):
        for key, val in snap.items():
            if key == '.' or key.endswith('/'):
                continue
            file_snap[key] = val
            if isinstance(val, str) and val.startswith('stat:'):
                uses_stat = True
    dirty_map = _reconcile_git_porcelain(root_path) if root_path.is_dir() else None
    git_head_fn = _dispatch_attr('_git_head')
    return {
        'schema_version': 1,
        'root': str(root_path),
        'captured_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'git_head': git_head_fn(root_path) if root_path.is_dir() else None,
        'git_dirty_files': sorted(dirty_map) if isinstance(dirty_map, dict) else [],
        'snapshot_mode': ('stat_metadata' if uses_stat else 'content_sha256') if snap is not None else 'none',
        'ignore_dirs': sorted(ignore_dirs) if ignore_dirs else None,
        'snapshot': file_snap if snap is not None else None,
    }


def _classify_reconcile_file(rel_path):
    norm = str(rel_path or '').replace('\\', '/').lstrip('./')
    low = norm.lower()
    name = low.rsplit('/', 1)[-1]
    ext = Path(name).suffix.lower()
    if (low.startswith('tests/') or '/tests/' in low
            or name.startswith('test_') or name.endswith('_test.py')
            or name.endswith('_test.rs') or name.endswith('_test.go')):
        return 'test'
    if ext in _RECONCILE_DOC_EXTS or name in ('readme', 'license', 'notice', 'changelog'):
        return 'doc'
    if ext in _RECONCILE_CONFIG_EXTS:
        return 'config'
    if ext in _RECONCILE_CODE_EXTS or name in ('makefile', 'cmakelists.txt', 'dockerfile'):
        return 'code'
    return 'other'


def _reconcile_excluded_dirs():
    return _grounding_excluded_dirs()


def _collect_active_repo_files(root_dir):
    """枚举项目内现役活动文件（跳过依赖/构建/归档与符号链接，带安全文件上限防卡死）。"""
    root_path = Path(root_dir).expanduser().resolve()
    if not root_path.is_dir():
        return [], False, 0
    excluded = _reconcile_excluded_dirs() | set(_snapshot_ignored_dirs()) | IGNORED_DIRS
    active = []
    truncated = False
    skipped_archive_or_ignored = 0
    for dirpath, dirs, files in os.walk(root_path, followlinks=False):
        dpath = Path(dirpath)
        kept = []
        for dirname in sorted(dirs):
            cand = dpath / dirname
            low = dirname.lower()
            if (dirname in excluded or low in excluded
                    or low.startswith(('archive_', 'outdated_', '.')) and dirname != '.github'
                    or _is_link(cand)):
                skipped_archive_or_ignored += 1
                continue
            kept.append(dirname)
        dirs[:] = kept
        for fname in sorted(files):
            fpath = dpath / fname
            if _is_link(fpath):
                continue
            try:
                resolved = fpath.resolve()
                if not resolved.is_relative_to(root_path):
                    continue
                rel = resolved.relative_to(root_path).as_posix()
            except (OSError, ValueError):
                continue
            if Path(fname).suffix.lower() not in SOURCE_EXTENSIONS and fname not in NAMED_TEXT_FILES:
                continue
            active.append(rel)
            if len(active) >= _RECONCILE_MAX_ACTIVE_FILES:
                truncated = True
                return active, truncated, skipped_archive_or_ignored
    return active, truncated, skipped_archive_or_ignored


def _bounded_read_text(path, cap_bytes):
    try:
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > cap_bytes:
            return ''
        return path.read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return ''


def _extract_py_ast_metadata(root_path, rel_path, cap_bytes):
    """用 Python AST 静态提取模块导入目标与顶层类/函数精确符号名。"""
    text = _bounded_read_text(root_path / rel_path, cap_bytes)
    if not text:
        return {'imports': set(), 'symbols': set()}
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return {'imports': set(), 'symbols': set()}
    imports = set()
    symbols = set()
    rel_parts = Path(rel_path).with_suffix('').parts
    pkg_parts = rel_parts[:-1]
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = node.name
            if len(name) >= 6 and not name.startswith('__') and name.lower() not in _RECONCILE_GENERIC_SYMBOLS:
                symbols.add(name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name:
                    imports.add(alias.name)
                    imports.add(alias.name.rsplit('.', 1)[-1])
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ''
            if node.level and node.level > 0:
                up = node.level - 1
                base = pkg_parts[:-up] if up > 0 and up <= len(pkg_parts) else (pkg_parts if up == 0 else ())
                if mod:
                    full_mod = '.'.join((*base, *mod.split('.')))
                    imports.add(full_mod)
                    imports.add(mod.rsplit('.', 1)[-1])
                else:
                    for alias in node.names:
                        if alias.name and alias.name != '*':
                            imports.add('.'.join((*base, alias.name)))
                            imports.add(alias.name)
            elif mod:
                imports.add(mod)
                imports.add(mod.rsplit('.', 1)[-1])
                for alias in node.names:
                    if alias.name and alias.name != '*':
                        imports.add(f'{mod}.{alias.name}')
                        imports.add(alias.name)
    return {'imports': imports, 'symbols': symbols}


def _extract_md_links_and_citations(root_path, rel_path, cap_bytes):
    """跳过代码块围栏，提取 Markdown 显式相对链接、反引号代码引用与普通正文文本。"""
    text = _bounded_read_text(root_path / rel_path, cap_bytes)
    if not text:
        return {'links': [], 'backticks': set(), 'visible_text': ''}
    doc_dir = (root_path / rel_path).parent
    links = []
    backticks = set()
    visible_lines = []
    for line_no, line in _iter_visible_doc_lines(rel_path, text):
        visible_lines.append(line)
        for m in _RECONCILE_MD_LINK_RE.finditer(line):
            raw_target = m.group(1).strip().strip('<>')
            if (not raw_target or raw_target.startswith(('#', 'http://', 'https://', 'mailto:', 'file:', 'conversation:'))
                    or '://' in raw_target):
                continue
            clean = raw_target.split('#', 1)[0].split('?', 1)[0].strip()
            if not clean:
                continue
            try:
                cand = (doc_dir / clean).resolve()
                if cand.is_relative_to(root_path):
                    norm = cand.relative_to(root_path).as_posix()
                    links.append((norm, line_no))
            except (OSError, ValueError):
                continue
        for m in _RECONCILE_BACKTICK_RE.finditer(line):
            tok = m.group(1).strip()
            if tok:
                backticks.add(tok)
    return {'links': links, 'backticks': backticks, 'visible_text': '\n'.join(visible_lines)}


def _normalize_obligations(raw_obligations):
    items = []
    if not isinstance(raw_obligations, list):
        return items
    for idx, item in enumerate(raw_obligations, 1):
        if not isinstance(item, dict):
            continue
        oid = str(item.get('id') or f'OBL-{idx}').strip()
        kind = str(item.get('kind') or 'review').strip().lower()
        target = str(item.get('target') or '').strip().replace('\\', '/').lstrip('./')
        rec = {
            'id': oid,
            'kind': kind,
            'target': target,
            'line_range': item.get('line_range'),
            'required_clients': list(item.get('required_clients') or []),
            'source': str(item.get('source') or 'plan').strip(),
            'description': str(item.get('description') or '').strip(),
        }
        raw_sid = str(item.get('stream_id') or '').strip()
        if raw_sid:
            rec['stream_id'] = raw_sid
        raw_sids = item.get('stream_ids')
        if isinstance(raw_sids, (list, tuple)):
            norm_sids = [str(s).strip() for s in raw_sids if str(s or '').strip()]
            if norm_sids:
                rec['stream_ids'] = norm_sids
        items.append(rec)
    return items


def _normalize_reconcile_paths(raw_list, root_path):
    out = []
    for item in (raw_list or ()):
        if isinstance(item, str) and item.strip():
            norm = _normalize_rel_file(item, root_path) if root_path else item.strip().replace('\\', '/').lstrip('./')
            out.append(norm)
    return sorted(set(out))


def _entry_host_unverified(entry):
    """判定回执或流条目是否处于宿主改动未核验状态（含快照失败与回写回滚失败）。"""
    if not isinstance(entry, dict):
        return False
    return bool(
        entry.get('scope_verified') is False
        or entry.get('host_changes_unverified') is True
        or entry.get('rollback_ok') is False
        or bool(entry.get('rollback_errors'))
    )


def _host_changed_files_from_entry(entry):
    """提取实际已落盘宿主仓的变更清单；回滚/快照未核验返回 None，隔离区未提交且无回滚失败时返回空列表。"""
    if not isinstance(entry, dict):
        return None
    if _entry_host_unverified(entry):
        return None
    if entry.get('isolated_worktree') is True:
        if entry.get('isolated_worktree_committed') is True:
            if isinstance(entry.get('committed_files'), list):
                return list(entry['committed_files'])
            if isinstance(entry.get('changed_files'), list):
                return list(entry['changed_files'])
            return []
        return []
    if isinstance(entry.get('changed_files'), list):
        return list(entry['changed_files'])
    return None


def _normalize_client_token(raw):
    text = str(raw or '').strip().lower()
    if not text:
        return ''
    if ':' in text:
        text = text.split(':', 1)[0].strip()
    aliases = {
        'antigravity': 'agy',
        'cc': 'claude',
        'claude-code': 'claude',
        'deepseek': 'dsh',
    }
    return aliases.get(text, text)


def _parse_obligation_line_range(raw):
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        s_raw, e_raw = raw[0], raw[1]
        if isinstance(s_raw, bool) or isinstance(e_raw, bool):
            return None
        try:
            ls, le = int(s_raw), int(e_raw)
        except (TypeError, ValueError):
            return None
        return (ls, le) if (ls > 0 and le >= ls) else None
    if isinstance(raw, dict):
        s_raw = raw.get('line_start', raw.get('start'))
        e_raw = raw.get('line_end', raw.get('end'))
        if isinstance(s_raw, bool) or isinstance(e_raw, bool):
            return None
        try:
            ls, le = int(s_raw), int(e_raw)
        except (TypeError, ValueError):
            return None
        return (ls, le) if (ls > 0 and le >= ls) else None
    if isinstance(raw, str):
        text = raw.strip()
        m = re.fullmatch(r'L?(\d+)\s*[-–~:]\s*L?(\d+)', text, re.I)
        if m:
            ls, le = int(m.group(1)), int(m.group(2))
            return (ls, le) if (ls > 0 and le >= ls) else None
        m1 = re.fullmatch(r'L?(\d+)', text, re.I)
        if m1:
            ln = int(m1.group(1))
            return (ln, ln) if ln > 0 else None
    return None


def _normalize_stream_line_ranges(raw_ranges, root_path):
    out = {}
    if not isinstance(raw_ranges, dict):
        return out
    for rk, rv in raw_ranges.items():
        parsed = _parse_obligation_line_range(rv)
        if parsed is None:
            continue
        key_str = str(rk or '').strip()
        if not key_str:
            continue
        if root_path is not None:
            try:
                norm_k = _normalize_rel_file(key_str, root_path)
            except HarnessError:
                norm_k = key_str.replace('\\', '/').lstrip('./')
        else:
            norm_k = key_str.replace('\\', '/').lstrip('./')
        out[norm_k] = parsed
    return out


def _records_cover_line_range(records, norm_tgt, req_range):
    if not records:
        return False
    if req_range is None:
        return True
    spans = []
    for rec in records:
        fr = (rec.get('file_line_ranges') or {}).get(norm_tgt)
        if fr is None:
            # 未限制行段的整文件交付覆盖任意要求行段
            return True
        spans.append((int(fr[0]), int(fr[1])))
    if not spans:
        return False
    spans.sort()
    merged = []
    for s_lo, s_hi in spans:
        if merged and s_lo <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], s_hi))
        else:
            merged.append((s_lo, s_hi))
    return any(cs <= req_range[0] and ce >= req_range[1] for cs, ce in merged)


def _check_read_obligation(tgt, ob_line_range, required_clients, delivered_records, root_path):
    if not tgt:
        return '未知', '未指定目标路径'
    try:
        norm_tgt = _normalize_rel_file(tgt, root_path) if root_path else str(tgt).replace('\\', '/').lstrip('./')
    except HarnessError:
        norm_tgt = str(tgt).replace('\\', '/').lstrip('./')
    req_range = _parse_obligation_line_range(ob_line_range)
    raw_clients = [str(c).strip() for c in (required_clients or ()) if str(c or '').strip()]
    cand_records = [r for r in delivered_records if r.get('succeeded') and norm_tgt in r.get('delivered', ())]
    if not raw_clients:
        if not cand_records:
            return '缺凭据', '未在已证实交付集合中观测到该文件'
        if req_range is not None and not _records_cover_line_range(cand_records, norm_tgt, req_range):
            return '缺凭据', f'已交付行段未覆盖要求行段 L{req_range[0]}-L{req_range[1]}'
        if req_range is not None:
            return '已满足', f'已证实交付且覆盖行段 L{req_range[0]}-L{req_range[1]}'
        return '已满足', '已证实交付（内联或回执读取记录命中）'

    missing_clients = []
    uncovered_clients = []
    for rc_raw in raw_clients:
        rc_low = rc_raw.lower()
        rc_norm = _normalize_client_token(rc_raw)
        if ':' in rc_low:
            rc_pfx, rc_sfx = rc_low.split(':', 1)
            norm_pfx = _normalize_client_token(rc_pfx)
            matched = [
                r for r in cand_records
                if str(r.get('engine') or '').strip().lower() in (rc_low, f'{norm_pfx}:{rc_sfx}')
                or (rc_sfx.startswith('@') and r.get('client') == norm_pfx)
            ]
        else:
            matched = [r for r in cand_records if r.get('client') == rc_norm]
        if not matched:
            missing_clients.append(rc_raw)
        elif req_range is not None and not _records_cover_line_range(matched, norm_tgt, req_range):
            uncovered_clients.append(rc_raw)
    if missing_clients or uncovered_clients:
        parts = []
        if missing_clients:
            parts.append(f'缺少客户端 {", ".join(missing_clients)} 的交付凭据')
        if uncovered_clients and req_range is not None:
            parts.append(f'客户端 {", ".join(uncovered_clients)} 未覆盖要求行段 L{req_range[0]}-L{req_range[1]}')
        return '缺凭据', '；'.join(parts)
    if req_range is not None:
        return '已满足', f'指定客户端（{", ".join(raw_clients)}）已证实交付且覆盖行段 L{req_range[0]}-L{req_range[1]}'
    return '已满足', f'指定客户端（{", ".join(raw_clients)}）已证实交付'


def _extract_payload_delivery_summary(payload, stream_rows, *, is_gate_history=False, gate_final_ok=False):
    """优先消费 batch 回执新增的确定性归约字段，向后兼容旧回执缺少该字段时回退逐流统计。"""
    if is_gate_history:
        total_rounds = len(stream_rows)
        if gate_final_ok:
            if not total_rounds:
                return None
            # 单路多轮 gate 按 1 个派单流结算终态，逐轮明细保留在 stream_rows 中，不再把轮次数冒充并发流数。
            return {
                'source': 'gate_final_status',
                'delivery_outcome': 'ok',
                'all_failed': False,
                'succeeded_count': 1,
                'failed_count': 0,
                'total_headless_streams': 1,
                'rounds_total': total_rounds,
            }
        # 顶层 gate 未通过或隔离工作树回写失败时，绝不可回退历史 passed=true 轮次冒充交付成功，
        # 且单路 gate 固定按 1 流失败结算（succeeded=0, failed=1, total=1），消除多轮账目矛盾。
        return {
            'source': 'gate_final_status',
            'delivery_outcome': 'failed',
            'all_failed': True,
            'succeeded_count': 0,
            'failed_count': 1,
            'total_headless_streams': 1,
            'rounds_total': total_rounds,
        }
    has_explicit = isinstance(payload, dict) and (
        (isinstance(payload.get('delivery_outcome'), str)
         and payload.get('delivery_outcome').strip().lower() in ('ok', 'partial', 'failed'))
        or isinstance(payload.get('all_failed'), bool)
        or (type(payload.get('succeeded_count')) is int and payload['succeeded_count'] >= 0)
        or (type(payload.get('failed_count')) is int and payload['failed_count'] >= 0)
    )
    if has_explicit:
        raw_succ = payload.get('succeeded_count')
        raw_fail = payload.get('failed_count')
        raw_total = payload.get('total_headless_streams')
        succ_cnt = raw_succ if (type(raw_succ) is int and raw_succ >= 0) else sum(1 for r in stream_rows if r['succeeded'])
        fail_cnt = raw_fail if (type(raw_fail) is int and raw_fail >= 0) else sum(1 for r in stream_rows if not r['succeeded'])
        total_cnt = raw_total if (type(raw_total) is int and raw_total >= 0) else (succ_cnt + fail_cnt)
        raw_outcome = str(payload.get('delivery_outcome') or '').strip().lower()
        # A blocked row cannot be credited by a contradictory summary.
        has_blocked = any(row['status'] == 'blocked' for row in stream_rows)
        if has_blocked:
            total_cnt = max(total_cnt, len(stream_rows))
            fail_cnt = max(fail_cnt, sum(not row['succeeded'] for row in stream_rows))
            total_cnt = max(total_cnt, fail_cnt)
            succ_cnt = min(succ_cnt, total_cnt - fail_cnt)
            raw_outcome = 'partial' if succ_cnt else 'failed'
        if raw_outcome not in ('ok', 'partial', 'failed'):
            if payload.get('all_failed') is True:
                raw_outcome = 'failed'
            elif fail_cnt == 0 and total_cnt > 0:
                raw_outcome = 'ok'
            elif succ_cnt == 0 and fail_cnt > 0:
                raw_outcome = 'failed'
            elif fail_cnt > 0:
                raw_outcome = 'partial'
            else:
                raw_outcome = None
        all_failed = (
            payload['all_failed']
            if isinstance(payload.get('all_failed'), bool)
            else (raw_outcome == 'failed' or (succ_cnt == 0 and fail_cnt > 0))
        )
        if has_blocked:
            all_failed = raw_outcome == 'failed'
        return {
            'source': 'payload_deterministic_summary',
            'delivery_outcome': raw_outcome,
            'all_failed': all_failed,
            'succeeded_count': succ_cnt,
            'failed_count': fail_cnt,
            'total_headless_streams': total_cnt,
        }
    if not stream_rows:
        return None
    succ_cnt = sum(1 for r in stream_rows if r['succeeded'])
    fail_cnt = len(stream_rows) - succ_cnt
    all_failed = succ_cnt == 0 and fail_cnt > 0
    outcome = 'ok' if fail_cnt == 0 else ('failed' if all_failed else 'partial')
    return {
        'source': 'stream_rows_fallback',
        'delivery_outcome': outcome,
        'all_failed': all_failed,
        'succeeded_count': succ_cnt,
        'failed_count': fail_cnt,
        'total_headless_streams': len(stream_rows),
    }


def build_reconciliation_report(
    target_root,
    *,
    run_id='',
    subcommand='reconcile',
    payload=None,
    baseline=None,
    base_ref='',
    obligations=None,
    ticket=None,
    cross_check=None,
):
    """构建确定性机械对账结构化报告（纯静态代码事实，绝不冒充深层语义证明）。"""
    root_path = Path(target_root).expanduser().resolve() if target_root else Path.cwd().resolve()
    if root_path.is_file():
        root_path = root_path.parent
    run_id = run_id or uuid.uuid4().hex
    hd = _headless_tunables()
    cap_bytes = (_positive_int(hd.get('grounding_max_anchor_file_mib')) or 2) * 1024 ** 2

    # 1. 确定性变更集计算（优先使用冻结基线快照，避免漏掉阶段内提交或误归属开工前已脏文件）
    baseline_source = 'unverified_no_baseline'
    snapshot_mode = 'none'
    changes_status = 'unknown'
    added_files, modified_files, deleted_files = [], [], []
    preexisting_dirty_unchanged = []
    base_git_head = None
    current_git_head = _dispatch_attr('_git_head')(root_path) if root_path.is_dir() else None

    payload_scope_unverified = _entry_host_unverified(payload)
    payload_host_changes = _host_changed_files_from_entry(payload)
    payload_has_verified_changes = (
        isinstance(payload, dict)
        and isinstance(payload_host_changes, list)
        and not payload_scope_unverified
    )
    payload_stream_changes = None
    payload_streams_partial_unverified = False
    if isinstance(payload, dict) and isinstance(payload.get('streams'), list):
        _st_changed = set()
        _st_any_verified = False
        _st_any_unverified = False
        for _st in payload['streams']:
            if not isinstance(_st, dict):
                continue
            if _entry_host_unverified(_st):
                _st_any_unverified = True
            else:
                _st_host_changes = _host_changed_files_from_entry(_st)
                if isinstance(_st_host_changes, list) and not _entry_host_unverified(_st):
                    _st_any_verified = True
                    _st_changed.update(_normalize_reconcile_paths(_st_host_changes, root_path))
        if _st_any_unverified:
            # 任一流处于宿主未核验态（含回滚失败）时，严禁被顶层空 changed_files 掩盖为 verified。
            payload_has_verified_changes = False
        if _st_any_unverified and not _st_any_verified:
            payload_scope_unverified = True
        elif _st_any_verified:
            payload_stream_changes = sorted(_st_changed)
            payload_streams_partial_unverified = _st_any_unverified

    base_head_hint = baseline.get('git_head') if isinstance(baseline, dict) else None
    payload_base_commit = (
        str(payload.get('base_commit') or '').strip()
        if isinstance(payload, dict) else ''
    )
    has_frozen_snapshot = isinstance(baseline, dict) and isinstance(baseline.get('snapshot'), dict)
    committed_during_run = bool(base_head_hint and current_git_head and base_head_hint != current_git_head)

    if base_ref and root_path.is_dir():
        git_diff = _reconcile_git_diff_names(root_path, base_ref)
        if git_diff is not None:
            added_files = git_diff['added']
            modified_files = git_diff['modified']
            deleted_files = git_diff['deleted']
            base_git_head = git_diff['base_commit']
            baseline_source = f'git_ref:{base_ref}'
            snapshot_mode = 'git_diff_working_tree'
            changes_status = 'verified'
    elif payload_scope_unverified:
        baseline_source = 'payload_scope_unverified'
        snapshot_mode = 'none'
        changes_status = 'unknown'
        base_git_head = base_head_hint or payload_base_commit or None
    elif payload_has_verified_changes and not committed_during_run:
        raw_changed = _normalize_reconcile_paths(payload_host_changes, root_path)
        before_snap = baseline.get('snapshot') if has_frozen_snapshot else None
        for rel in raw_changed:
            if root_path.is_dir() and not (root_path / rel).exists():
                deleted_files.append(rel)
            elif before_snap is not None and rel not in before_snap:
                added_files.append(rel)
            else:
                modified_files.append(rel)
        changed_union = set(added_files) | set(modified_files) | set(deleted_files)
        if isinstance(baseline, dict):
            preexisting_dirty_unchanged = sorted(
                p for p in (baseline.get('git_dirty_files') or ()) if p not in changed_union
            )
        baseline_source = 'frozen_receipt_snapshot' if isinstance(baseline, dict) else 'receipt_snapshot_diff'
        snapshot_mode = str(baseline.get('snapshot_mode') or 'receipt_snapshot') if isinstance(baseline, dict) else 'receipt_snapshot'
        changes_status = 'verified'
        base_git_head = base_head_hint or payload_base_commit or None
    elif payload_stream_changes is not None and not committed_during_run:
        before_snap = baseline.get('snapshot') if has_frozen_snapshot else None
        for rel in payload_stream_changes:
            if root_path.is_dir() and not (root_path / rel).exists():
                deleted_files.append(rel)
            elif before_snap is not None and rel not in before_snap:
                added_files.append(rel)
            else:
                modified_files.append(rel)
        changed_union = set(added_files) | set(modified_files) | set(deleted_files)
        if isinstance(baseline, dict):
            preexisting_dirty_unchanged = sorted(
                p for p in (baseline.get('git_dirty_files') or ()) if p not in changed_union
            )
        baseline_source = 'batch_stream_snapshots'
        snapshot_mode = 'receipt_snapshot'
        changes_status = 'partial_unverified' if payload_streams_partial_unverified else 'verified'
        base_git_head = base_head_hint or payload_base_commit or None
    elif has_frozen_snapshot and root_path.is_dir():
        # 有冻结内容/元数据快照时优先按起止快照比对：既可捕获任务内 git commit，又能精准隔离任务前已脏但未再改动的文件
        before_snap = baseline['snapshot']
        snapshot_mode = str(baseline.get('snapshot_mode') or 'content_sha256')
        uses_stat = snapshot_mode == 'stat_metadata'
        ignore_dirs = set(baseline['ignore_dirs']) if baseline.get('ignore_dirs') else None
        snap_patterns = read_agentignore_patterns(root_path)
        try:
            raw_after = snapshot_files(root_path, ignore_dirs=ignore_dirs, ignore_patterns=snap_patterns, fast_stat=uses_stat)
            after_snap = {k: v for k, v in raw_after.items() if k != '.' and not k.endswith('/')}
            before_keys = set(before_snap)
            after_keys = set(after_snap)
            added_files = sorted(after_keys - before_keys)
            deleted_files = sorted(before_keys - after_keys)
            modified_files = sorted(k for k in (before_keys & after_keys) if before_snap[k] != after_snap[k])
            changed_union = set(added_files) | set(modified_files) | set(deleted_files)
            preexisting_dirty_unchanged = sorted(
                p for p in (baseline.get('git_dirty_files') or ()) if p not in changed_union
            )
            baseline_source = 'frozen_snapshot_baseline'
            changes_status = 'verified'
            base_git_head = baseline.get('git_head')
        except (HarnessError, OSError):
            changes_status = 'unknown'
    elif committed_during_run and root_path.is_dir():
        git_diff = _reconcile_git_diff_names(root_path, base_head_hint)
        if git_diff is not None:
            added_files = git_diff['added']
            modified_files = git_diff['modified']
            deleted_files = git_diff['deleted']
            base_git_head = git_diff['base_commit']
            changed_union = set(added_files) | set(modified_files) | set(deleted_files)
            preexisting_dirty_unchanged = sorted(
                p for p in (baseline.get('git_dirty_files') or ()) if p not in changed_union
            )
            baseline_source = 'frozen_git_head_diff'
            snapshot_mode = 'git_diff_working_tree'
            changes_status = 'verified'
    elif payload_base_commit and root_path.is_dir():
        git_diff = _reconcile_git_diff_names(root_path, payload_base_commit)
        if git_diff is not None:
            added_files = git_diff['added']
            modified_files = git_diff['modified']
            deleted_files = git_diff['deleted']
            base_git_head = git_diff['base_commit']
            baseline_source = 'receipt_base_commit_diff'
            snapshot_mode = 'git_diff_working_tree'
            changes_status = 'verified'
    elif root_path.is_dir() and current_git_head:
        git_diff = _reconcile_git_diff_names(root_path, 'HEAD')
        if git_diff is not None:
            added_files = git_diff['added']
            modified_files = git_diff['modified']
            deleted_files = git_diff['deleted']
            base_git_head = git_diff['base_commit']
            baseline_source = 'git_head_working_tree'
            snapshot_mode = 'git_diff_working_tree'
            changes_status = 'verified'

    changed_all = sorted(set(added_files) | set(modified_files) | set(deleted_files))
    changed_set = set(changed_all)
    change_kind_map = {}
    for rel in added_files:
        change_kind_map[rel] = '新增'
    for rel in modified_files:
        change_kind_map[rel] = '已更新'
    for rel in deleted_files:
        change_kind_map[rel] = '已删除'

    # 2. 枚举现役活动文件并按类型分组
    active_files, scan_truncated, skipped_dirs_count = _collect_active_repo_files(root_path)
    by_category = {'code': [], 'test': [], 'doc': [], 'config': [], 'other': []}
    changed_by_category = {'code': [], 'test': [], 'doc': [], 'config': [], 'other': []}
    unchanged_docs = []
    for rel in active_files:
        cat = _classify_reconcile_file(rel)
        by_category[cat].append(rel)
        if rel in changed_set:
            changed_by_category[cat].append(rel)
        elif cat == 'doc':
            unchanged_docs.append(rel)
    for rel in deleted_files:
        cat = _classify_reconcile_file(rel)
        if rel not in changed_by_category[cat]:
            changed_by_category[cat].append(rel)

    # 3. 派单流与只读覆盖对账（区分计划文件、可证实交付、引用缺口与测试验收）
    stream_rows = []
    delivered_records = []
    all_planned_files = set()
    all_delivered_files = set()
    all_unverified_planned = set()
    all_citation_gaps = []
    is_gate_history = (
        isinstance(payload, dict)
        and isinstance(payload.get('history'), list)
        and not isinstance(payload.get('streams'), list)
        and 'completed_units' not in payload
    )
    gate_final_ok = bool(
        is_gate_history
        and payload.get('status') == 'ok'
        and payload.get('gate_passed') is not False
        and payload.get('isolated_worktree_committed') is not False
        and not _entry_host_unverified(payload)
        and not payload.get('scope_violations')
    )
    ticket_streams_by_id = {}
    if isinstance(ticket, dict) and isinstance(ticket.get('streams'), list):
        for t_st in ticket['streams']:
            if isinstance(t_st, dict) and t_st.get('stream_id'):
                ticket_streams_by_id[str(t_st['stream_id']).strip()] = t_st
    result_streams_fn = _dispatch_attr('_result_streams')
    if isinstance(payload, dict):
        raw_streams = result_streams_fn(payload)
        for idx, st in enumerate(raw_streams, 1):
            if not isinstance(st, dict):
                continue
            inv = st.get('invocation') if isinstance(st.get('invocation'), dict) else {}
            sid = str(
                st.get('stream_id')
                or (f"{st['side']}-S{st['shard_id']}" if st.get('side') and st.get('shard_id') is not None
                    else f"S{st['shard_id']}" if st.get('shard_id') is not None
                    else f"R{st['round']}" if is_gate_history and st.get('round') is not None else f'S{idx}')
            )
            t_stream = ticket_streams_by_id.get(sid) or {}
            planned = _normalize_reconcile_paths(
                st.get('planned_files') or st.get('files') or inv.get('files') or [], root_path,
            )
            st_write_scope = _normalize_reconcile_paths(
                st.get('write_scope') or inv.get('write_scope') or t_stream.get('write_scope') or [], root_path,
            )
            ca = st.get('citation_audit') or inv.get('citation_audit') or {}
            inlined = _normalize_reconcile_paths(ca.get('inlined_files') or [], root_path)
            actual_read = _normalize_reconcile_paths(ca.get('actual_files_read') or [], root_path)
            delivered = sorted(set(inlined) | set(actual_read))
            unverified_planned = sorted(set(planned) - set(delivered))
            missing_cited = _normalize_reconcile_paths(ca.get('missing_files') or [], root_path)
            unopened_cited = _normalize_reconcile_paths(ca.get('unopened_cited_files') or [], root_path)
            out_of_range = list(ca.get('out_of_range_lines') or [])
            all_planned_files.update(planned)
            all_delivered_files.update(delivered)
            all_unverified_planned.update(unverified_planned)
            for mf in missing_cited:
                all_citation_gaps.append({'stream_id': sid, 'kind': 'missing_cited_file', 'file': mf})
            for uf in unopened_cited:
                all_citation_gaps.append({'stream_id': sid, 'kind': 'unopened_cited_file', 'file': uf})
            for oor in out_of_range:
                all_citation_gaps.append({'stream_id': sid, 'kind': 'out_of_range_line', 'detail': oor})
            if is_gate_history:
                round_passed = st.get('passed')
                round_vc = st.get('verify_exit_code')
                row_succeeded = bool(
                    round_passed if isinstance(round_passed, bool)
                    else (round_vc == 0 if round_vc is not None else st.get('succeeded', payload.get('status') == 'ok'))
                )
                row_status = str(st.get('status') or ('ok' if row_succeeded else 'verification_failed'))
                row_ver_exec = bool(st.get('verification_executed', round_vc is not None))
                row_scope_verified = (
                    False if (st.get('scope_verified') is False or _entry_host_unverified(payload))
                    else True
                )
                row_scope_viols = list(st.get('scope_violations') or ())
            else:
                row_status = str(st.get('status') or ('ok' if st.get('succeeded', payload.get('status') == 'ok') else 'failed'))
                row_succeeded = (
                    bool(st.get('succeeded', st.get('status', payload.get('status')) == 'ok'))
                    and st.get('isolated_worktree_committed') is not False
                    and (payload.get('isolated_worktree_committed') is not False if st is payload else True)
                )
                row_ver_exec = bool(
                    st.get('verification_executed')
                    if 'verification_executed' in st
                    else (payload.get('verification_executed', False) if st is payload else False)
                )
                row_scope_verified = not _entry_host_unverified(st) and not (_entry_host_unverified(payload) if st is payload else False)
                row_scope_viols = list(st.get('scope_violations') or ())
            if row_status == 'blocked':
                row_succeeded = False
            row_kind = str(st.get('kind') or t_stream.get('kind') or (payload.get('kind') if st is payload else '') or '').strip().lower()
            row_verify_cmd = str(
                st.get('verify_cmd') or inv.get('verify_cmd') or t_stream.get('verify_cmd')
                or (payload.get('verify_cmd') if (st is payload or is_gate_history) else '') or ''
            ).strip()
            row_requires_verification = bool(row_ver_exec or row_verify_cmd or row_kind == 'gate')
            row_engine = str(st.get('engine') or inv.get('engine') or payload.get('engine') or '')
            row_client = _normalize_client_token(st.get('client') or row_engine)
            row_ranges = _normalize_stream_line_ranges(
                st.get('file_line_ranges') or inv.get('file_line_ranges') or (payload.get('file_line_ranges') if st is payload else None),
                root_path,
            )
            delivered_records.append({
                'stream_id': sid,
                'engine': row_engine,
                'client': row_client,
                'succeeded': row_succeeded,
                'delivered': set(delivered),
                'file_line_ranges': row_ranges,
            })
            stream_rows.append({
                'stream_id': sid,
                'kind': row_kind,
                'engine': row_engine,
                'model': str(st.get('model') or payload.get('model') or ''),
                'status': row_status,
                **({'blockage': st['blockage']} if row_status == 'blocked' and st.get('blockage') else {}),
                'succeeded': row_succeeded,
                'planned_count': len(planned),
                'delivered_count': len(set(planned) & set(delivered)) if planned else len(delivered),
                'unverified_planned': unverified_planned,
                'citation_gap_count': len(missing_cited) + len(unopened_cited) + len(out_of_range),
                'verification_executed': row_ver_exec,
                'verify_exit_code': (
                    st.get('verify_exit_code')
                    if 'verify_exit_code' in st
                    else (payload.get('verify_exit_code') if st is payload else None)
                ),
                'isolated_worktree_committed': (
                    st.get('isolated_worktree_committed')
                    if 'isolated_worktree_committed' in st
                    else (payload.get('isolated_worktree_committed') if st is payload else None)
                ),
                'requires_verification': row_requires_verification,
                'scope_verified': row_scope_verified,
                'scope_violations': row_scope_viols,
                'bound_paths': sorted(set(planned) | set(st_write_scope) | set(_normalize_reconcile_paths(st.get('changed_files') or [], root_path))),
            })
    delivery_summary = _extract_payload_delivery_summary(
        payload, stream_rows, is_gate_history=is_gate_history, gate_final_ok=gate_final_ok,
    )
    blocked_count = (int(payload.get('status') == 'blocked') if is_gate_history
                     else sum(row['status'] == 'blocked' for row in stream_rows))

    # 4. 确定性结构逻辑关系图（AST 直接导入 + Markdown 显式相对链接 + 强反引号引用 vs 普通词法提及计数）
    relations = []
    pending_review_targets = {}  # target_file -> {'target', 'category', 'reasons': [...], 'weight': int}
    weak_mention_docs = set()

    if changed_set and root_path.is_dir():
        changed_py = [rel for rel in changed_all if rel.endswith('.py') and (root_path / rel).is_file()]
        changed_py_mod_keys = {}  # module_key -> changed_rel
        changed_symbols = {}  # symbol_name -> changed_rel
        changed_basename_map = {}  # exact filename (e.g. reply_repeat_guard.py) -> set of rels
        changed_stem_map = {}  # stem (e.g. reply_repeat_guard) -> set of rels
        for rel in changed_all:
            fname = rel.rsplit('/', 1)[-1]
            stem = Path(fname).stem
            changed_basename_map.setdefault(fname, set()).add(rel)
            if len(stem) >= 5:
                changed_stem_map.setdefault(stem.lower(), set()).add(rel)
        for rel in changed_py:
            no_ext = rel[:-3]
            dotted = no_ext.replace('/', '.')
            mod_name = no_ext.rsplit('/', 1)[-1]
            changed_py_mod_keys[dotted] = rel
            if mod_name != '__init__':
                changed_py_mod_keys[mod_name] = rel
            # 同时登记从最末两段起的后缀模块路径（兼容 template/user-guard/hooks/_lib/shell_lex.py）
            parts = dotted.split('.')
            for tail_len in (2, 3):
                if len(parts) >= tail_len:
                    changed_py_mod_keys['.'.join(parts[-tail_len:])] = rel
            meta = _extract_py_ast_metadata(root_path, rel, cap_bytes)
            for sym in meta['symbols']:
                changed_symbols[sym] = rel

        # 4a. Python AST 直接导入边（下游源码与测试 -> 变更 .py）
        if changed_py_mod_keys:
            for rel in active_files:
                if not rel.endswith('.py') or rel in changed_set:
                    continue
                meta = _extract_py_ast_metadata(root_path, rel, cap_bytes)
                hit_sources = sorted({changed_py_mod_keys[m] for m in meta['imports'] if m in changed_py_mod_keys})
                for src_rel in hit_sources:
                    cat = _classify_reconcile_file(rel)
                    rel_type = 'test_imports_changed_code' if cat == 'test' else 'code_imports_changed_code'
                    relations.append({
                        'source': src_rel,
                        'target': rel,
                        'relation': rel_type,
                        'strength': 'strong',
                        'target_status': '未更新',
                    })
                    entry = pending_review_targets.setdefault(rel, {'target': rel, 'category': cat, 'reasons': [], 'weight': 0})
                    entry['reasons'].append(f'AST 直接导入已变模块 `{src_rel}`')
                    entry['weight'] += 3 if cat == 'test' else 2

        # 4b. Markdown 显式相对链接 & 强反引号引用 vs 普通词法提及
        for doc_rel in by_category['doc']:
            if doc_rel in changed_set:
                continue
            md_info = _extract_md_links_and_citations(root_path, doc_rel, cap_bytes)
            strong_reasons = []
            linked_sources = set()
            for link_target, line_no in md_info['links']:
                if link_target in changed_set:
                    linked_sources.add(link_target)
                    relations.append({
                        'source': link_target,
                        'target': doc_rel,
                        'relation': 'doc_links_changed_file',
                        'strength': 'strong',
                        'line': line_no,
                        'target_status': '未更新',
                    })
                    strong_reasons.append(f'L{line_no} 显式链接已变文件 `{link_target}`')
            # 反引号强路径/强文件名/强符号引用
            cited_sources = set()
            for bt in md_info['backticks']:
                bt_norm = bt.replace('\\', '/').lstrip('./')
                if bt_norm in changed_set and bt_norm not in linked_sources:
                    cited_sources.add(bt_norm)
                    relations.append({
                        'source': bt_norm,
                        'target': doc_rel,
                        'relation': 'doc_cites_changed_path',
                        'strength': 'strong',
                        'target_status': '未更新',
                    })
                    strong_reasons.append(f'反引号精确引用已变路径 `{bt_norm}`')
                elif bt_norm in changed_basename_map:
                    for src_rel in sorted(changed_basename_map[bt_norm]):
                        if src_rel not in linked_sources and src_rel not in cited_sources:
                            cited_sources.add(src_rel)
                            relations.append({
                                'source': src_rel,
                                'target': doc_rel,
                                'relation': 'doc_cites_changed_filename',
                                'strength': 'strong',
                                'target_status': '未更新',
                            })
                            strong_reasons.append(f'反引号精确引用已变文件名 `{bt_norm}`')
                elif bt in changed_symbols:
                    src_rel = changed_symbols[bt]
                    if src_rel not in linked_sources and src_rel not in cited_sources:
                        cited_sources.add(src_rel)
                        relations.append({
                            'source': src_rel,
                            'target': doc_rel,
                            'relation': 'doc_cites_changed_symbol',
                            'strength': 'strong',
                            'symbol': bt,
                            'target_status': '未更新',
                        })
                        strong_reasons.append(f'反引号精确引用已变符号 `{bt}`（来自 `{src_rel}`）')
            if strong_reasons:
                dedup_reasons = list(dict.fromkeys(strong_reasons))
                entry = pending_review_targets.setdefault(doc_rel, {'target': doc_rel, 'category': 'doc', 'reasons': [], 'weight': 0})
                entry['reasons'].extend(dedup_reasons)
                entry['weight'] += 4 * len(linked_sources) + 2 * len(cited_sources)
            else:
                low_vis = md_info['visible_text'].lower()
                if any(stem in low_vis for stem in changed_stem_map):
                    weak_mention_docs.add(doc_rel)

    pending_review_list = sorted(
        pending_review_targets.values(),
        key=lambda item: (-item['weight'], item['category'] != 'doc', item['target']),
    )

    # 5. 义务结算（显式义务 + 派单派生义务）
    combined_obligations = _normalize_obligations(obligations)
    if isinstance(ticket, dict) and isinstance(ticket.get('obligations'), list):
        seen_ids = {item['id'] for item in combined_obligations}
        for item in _normalize_obligations(ticket.get('obligations')):
            if item['id'] not in seen_ids:
                combined_obligations.append(item)
                seen_ids.add(item['id'])
    obligation_results = []
    for ob in combined_obligations:
        kind = ob['kind']
        tgt = ob['target']
        if kind == 'read':
            st_label, detail = _check_read_obligation(
                tgt, ob.get('line_range'), ob.get('required_clients'), delivered_records, root_path,
            )
        elif kind == 'modify':
            if not tgt:
                st_label, detail = '未知', '未指定目标路径'
            elif tgt in changed_set:
                st_label, detail = '已满足', f'本轮{change_kind_map.get(tgt, "已变更")}'
            elif changes_status != 'verified':
                st_label, detail = '未知', '缺少基线，无法证实是否修改'
            else:
                st_label, detail = '未改·待复核', '要求修改但起止内容未变'
        elif kind == 'review':
            st_label, detail = _check_read_obligation(
                tgt, ob.get('line_range'), ob.get('required_clients'), delivered_records, root_path,
            )
            if st_label != '已满足':
                if tgt and not ob.get('required_clients') and _parse_obligation_line_range(ob.get('line_range')) is None and tgt in changed_set:
                    st_label, detail = '已满足', '本轮已修改覆盖'
                elif st_label == '缺凭据' and not ob.get('required_clients') and _parse_obligation_line_range(ob.get('line_range')) is None:
                    st_label, detail = '未改·待复核', '缺少本版复核交付凭据'
        elif kind == 'test':
            def _row_test_passed(row):
                return bool(
                    row['verification_executed']
                    and row['verify_exit_code'] == 0
                    and row['status'] in ('ok', 'worktree_commit_conflict')
                    and row.get('scope_verified', True) is not False
                    and not row.get('scope_violations')
                )

            bound_sids = []
            if ob.get('stream_id'):
                bound_sids.append(str(ob['stream_id']).strip())
            if isinstance(ob.get('stream_ids'), (list, tuple)):
                bound_sids.extend(str(s).strip() for s in ob['stream_ids'] if str(s or '').strip())
            if is_gate_history:
                missing_gate_sids = []
                if bound_sids:
                    gate_valid_ids = {row['stream_id'] for row in stream_rows}
                    top_sid = str(payload.get('stream_id') or '').strip() if isinstance(payload, dict) else ''
                    gate_valid_ids.add(top_sid or 'S1')
                    missing_gate_sids = sorted(set(bound_sids) - gate_valid_ids)
                if missing_gate_sids:
                    st_label, detail = '缺凭据', f'单路 gate 回执缺少绑定流 {", ".join(missing_gate_sids)} 的测试验收凭据'
                elif payload.get('status') == 'blocked' and payload.get('blockage'):
                    st_label, detail = '已阻断', '门禁已核实阻断条件，最终轮未执行验收'
                else:
                    executed_rows = [row for row in stream_rows if row['verification_executed']]
                    executed = bool(executed_rows) or bool(isinstance(payload, dict) and payload.get('verification_executed'))
                    top_scope_ok = not _entry_host_unverified(payload) and not (isinstance(payload, dict) and payload.get('scope_violations'))
                    wt_uncommitted = isinstance(payload, dict) and payload.get('isolated_worktree_committed') is False
                    last_gate_row = stream_rows[-1] if stream_rows else None
                    passed = bool(
                        executed
                        and top_scope_ok
                        and not wt_uncommitted
                        and (
                            gate_final_ok
                            or (
                                last_gate_row is not None
                                and _row_test_passed(last_gate_row)
                                and last_gate_row['succeeded']
                            )
                        )
                    )
                    if passed:
                        st_label, detail = '已满足', '受管验收命令已运行且退出码为 0 且范围核验通过'
                    elif executed and wt_uncommitted:
                        st_label, detail = '缺凭据', '隔离工作树未成功提交回宿主工作区（isolated_worktree_committed=false）'
                    elif executed:
                        st_label, detail = '已失败', '受管验收命令退出码非零、触发验收越界或范围核验未通过'
                    else:
                        st_label, detail = '缺凭据', '本回执中未观测到受管测试执行记录'
            else:
                target_unmatched = False
                if bound_sids:
                    sid_set = set(bound_sids)
                    scoped_rows = [row for row in stream_rows if row['stream_id'] in sid_set]
                    missing_bound_sids = sorted(sid_set - {row['stream_id'] for row in scoped_rows})
                else:
                    missing_bound_sids = []
                    if tgt:
                        target_matched = [row for row in stream_rows if tgt in (row.get('bound_paths') or ())]
                        if not target_matched:
                            target_unmatched = True
                            base_rows = []
                        else:
                            base_rows = target_matched
                    else:
                        base_rows = stream_rows
                    req_rows = [row for row in base_rows if row.get('requires_verification')]
                    scoped_rows = req_rows if req_rows else [row for row in base_rows if row['verification_executed']]
                if missing_bound_sids:
                    st_label, detail = '缺凭据', f'缺少绑定流 {", ".join(missing_bound_sids)} 的测试验收凭据'
                elif target_unmatched:
                    st_label, detail = '缺凭据', f'未找到与目标 `{tgt}` 绑定的流验收凭据'
                elif not scoped_rows:
                    st_label, detail = '缺凭据', '本回执中未观测到受管测试执行记录'
                else:
                    skipped_rows = [row for row in scoped_rows if not row['verification_executed']]
                    failed_exec_rows = [row for row in scoped_rows if row['verification_executed'] and not _row_test_passed(row)]
                    if failed_exec_rows:
                        bad_ids = ', '.join(row['stream_id'] for row in failed_exec_rows)
                        st_label, detail = '已失败', f'流 {bad_ids} 受管验收未通过、触发越界或范围核验失败'
                    elif skipped_rows and all(row.get('blockage') for row in skipped_rows):
                        st_label, detail = '已阻断', '阻断流未执行验收：' + ', '.join(row['stream_id'] for row in skipped_rows)
                    elif skipped_rows:
                        skip_ids = ', '.join(row['stream_id'] for row in skipped_rows)
                        any_skip_failed = any(not row['succeeded'] for row in skipped_rows)
                        st_label = '已失败' if any_skip_failed else '缺凭据'
                        detail = f'需验收流 {skip_ids} 未执行受管验收，不可由其他流退出码 0 掩盖'
                    else:
                        st_label, detail = '已满足', '对应流受管验收命令均已运行且退出码为 0、范围核验通过'
                        if any(row.get('isolated_worktree_committed') is False or row['status'] == 'worktree_commit_conflict' for row in scoped_rows):
                            detail += '（注意：存在隔离工作树测试通过但未交付宿主的流）'
        elif kind == 'final_audit':
            if blocked_count and delivery_summary and blocked_count == delivery_summary['failed_count']:
                st_label, detail = '已阻断', f'有 {blocked_count} 路已阻断，终校未全部完成'
            elif is_gate_history:
                if gate_final_ok:
                    st_label, detail = '已满足', '门禁循环已收敛通过'
                elif stream_rows or (isinstance(payload, dict) and (payload.get('status') != 'ok' or payload.get('isolated_worktree_committed') is False)):
                    st_label, detail = '已失败', '门禁循环最终未通过或隔离工作树回写失败'
                else:
                    st_label, detail = '缺凭据', '缺少门禁终态回执'
            elif delivery_summary and delivery_summary['source'] == 'payload_deterministic_summary':
                if (delivery_summary['delivery_outcome'] == 'ok'
                        and not delivery_summary['all_failed']
                        and delivery_summary['failed_count'] == 0):
                    st_label, detail = '已满足', '全部派单流成功终态'
                elif delivery_summary['all_failed'] or delivery_summary['delivery_outcome'] == 'failed':
                    st_label, detail = '已失败', f"全部 {delivery_summary['failed_count']} 路派单流失败（all_failed=true）"
                else:
                    st_label, detail = '已失败', f"存在 {delivery_summary['failed_count']} 路未成功的派单流"
            elif stream_rows and all(row['succeeded'] for row in stream_rows):
                st_label, detail = '已满足', '全部派单流成功终态'
            elif stream_rows:
                st_label, detail = '已失败', '存在未成功的派单流'
            else:
                st_label, detail = '缺凭据', '缺少跨端终校回执'
        else:
            st_label, detail = '未知', f'未识别的义务类型: {kind}'
        obligation_results.append({**ob, 'status': st_label, 'detail': detail})

    # 派单自动派生核验项（越界写、测试失败、流失败、快照未核验）
    derived_alerts = []
    if changes_status == 'partial_unverified' or (changes_status == 'unknown' and payload_scope_unverified):
        residual_list = list(payload.get('host_residual_changes') or ()) if isinstance(payload, dict) else []
        res_note = f"；疑似残留路径：{', '.join(residual_list[:8])}" if residual_list else ''
        derived_alerts.append({
            'severity': 'red',
            'kind': 'scope_unverified',
            'target': 'worktree_rollback' if (isinstance(payload, dict) and payload.get('rollback_ok') is False) else 'batch_streams',
            'detail': f'工作区快照或隔离回滚处于未核验状态（scope_verified=false），宿主实改清单不完整{res_note}',
        })
    if isinstance(payload, dict):
        violations = list(payload.get('scope_violations') or [])
        for st in result_streams_fn(payload):
            if isinstance(st, dict) and st.get('scope_violations'):
                violations.extend(st['scope_violations'])
        if violations:
            derived_alerts.append({
                'severity': 'red',
                'kind': 'scope_violation',
                'target': ', '.join(sorted(set(str(v) for v in violations))[:5]),
                'detail': f'检测到 {len(set(violations))} 处写入越界',
            })
        failed_streams = [] if gate_final_ok else [row['stream_id'] for row in stream_rows if not row['succeeded']]
        if not gate_final_ok and delivery_summary and (
            delivery_summary['all_failed'] or delivery_summary['delivery_outcome'] == 'failed'
        ):
            fail_cnt = delivery_summary['failed_count'] or len(failed_streams)
            derived_alerts.append({
                'severity': 'red',
                'kind': 'stream_not_ok',
                'target': ', '.join(failed_streams) or 'all_streams',
                'detail': f'全部 {fail_cnt} 路派单流失败（delivery_outcome=failed，0 路成功，不可宣称部分或全部成功）',
            })
        elif failed_streams or (
            not gate_final_ok
            and delivery_summary
            and delivery_summary['source'] == 'payload_deterministic_summary'
            and delivery_summary['failed_count'] > 0
        ):
            fail_cnt = (
                delivery_summary['failed_count']
                if (delivery_summary and delivery_summary['source'] == 'payload_deterministic_summary')
                else len(failed_streams)
            )
            derived_alerts.append({
                'severity': 'red',
                'kind': 'stream_not_ok',
                'target': ', '.join(failed_streams) or f'{fail_cnt} streams',
                'detail': f'存在 {fail_cnt} 路未成功流（不可宣称全部成功）',
            })
    for ob in obligation_results:
        if ob['status'] in ('已失败', '已阻断', '缺凭据', '未改·待复核'):
            derived_alerts.append({
                'severity': 'red' if ob['status'] in ('已失败', '缺凭据') else 'yellow',
                'kind': f"obligation:{ob['kind']}",
                'target': ob['target'] or ob['id'],
                'detail': f"{ob['id']} [{ob['status']}]：{ob['detail']}",
            })
    if all_unverified_planned:
        derived_alerts.append({
            'severity': 'yellow',
            'kind': 'readonly_delivery_gap',
            'target': ', '.join(sorted(all_unverified_planned)[:5]),
            'detail': f'{len(all_unverified_planned)} 份计划必读文件未在可证实交付集合中出现',
        })
    if all_citation_gaps:
        derived_alerts.append({
            'severity': 'red',
            'kind': 'citation_audit_gap',
            'target': f'{len(all_citation_gaps)} 处引用核验缺口',
            'detail': '回执引用含缺失文件、未打开文件或越界行号',
        })

    # 并轨阶段 3 跨端汇总核对结论（来自显式 --cross-check 或 audit 载荷中的 cross_client_coverage）
    cross_summary = None
    if isinstance(cross_check, dict):
        cc_counts = cross_check.get('counts') if isinstance(cross_check.get('counts'), dict) else {}
        cross_summary = {
            'summary_line': str(cross_check.get('summary_line') or ''),
            'shared_blind_spots': list(cross_check.get('shared_blind_spots') or [])[:20],
            'failed_or_timeout_cells_count': int(cc_counts.get('failed_or_timeout_cells', len(cross_check.get('failed_or_timeout_cells') or []))),
            'divergent_findings_count': int(cc_counts.get('divergent_findings', len(cross_check.get('divergent_findings') or []))),
            'cross_shard_unverified_count': int(cc_counts.get('cross_shard_unverified', 0)),
            'multi_client_delivered_count': int(cc_counts.get('multi_client_delivered', 0)),
        }
        for cc_alert in (cross_check.get('alerts') or []):
            if isinstance(cc_alert, dict):
                derived_alerts.append(cc_alert)
    elif isinstance(payload, dict) and isinstance(payload.get('cross_client_coverage'), dict):
        cov = payload['cross_client_coverage']
        blind = list(cov.get('shared_blind_spots') or [])
        cross_summary = {
            'summary_line': str(cov.get('summary_line') or ''),
            'shared_blind_spots': blind[:20],
            'failed_or_timeout_cells_count': int(cov.get('failed_units_count', 0)),
            'divergent_findings_count': int(cov.get('divergent_findings_count', 0)),
            'cross_shard_unverified_count': 0,
            'multi_client_delivered_count': int(cov.get('dual_delivered_count', 0)),
        }
        if blind:
            derived_alerts.append({
                'severity': 'red',
                'kind': 'shared_blind_spot',
                'target': ', '.join(blind[:5]),
                'detail': f'{len(blind)} 份审计文件在参与端均缺少可证实交付凭据',
            })
        if int(cov.get('divergent_findings_count', 0)) > 0:
            derived_alerts.append({
                'severity': 'yellow',
                'kind': 'cross_client_finding_divergence',
                'target': f"{cov['divergent_findings_count']} 处双端严重度分歧",
                'detail': '双端同位置发现严重度不一致，须主会话按 R6 回源核对原文',
            })

    pending_doc_count = sum(1 for item in pending_review_list if item['category'] == 'doc')
    pending_test_count = sum(1 for item in pending_review_list if item['category'] == 'test')
    obligation_gap_count = sum(1 for ob in obligation_results if ob['status'] not in ('已满足',))
    readonly_gap_count = len(all_unverified_planned) + len(all_citation_gaps)
    cross_gap_count = (
        len(cross_summary['shared_blind_spots']) + cross_summary['divergent_findings_count'] + cross_summary['cross_shard_unverified_count']
        if isinstance(cross_summary, dict) else 0
    )
    planned_delivered_count = len(all_planned_files & all_delivered_files) if all_planned_files else len(all_delivered_files)
    summary_parts = [
        (
            f"实改 {len(changed_all)} 文件（源码 {len(changed_by_category['code'])}、测试 {len(changed_by_category['test'])}、文档 {len(changed_by_category['doc'])}、配置 {len(changed_by_category['config'])}）"
            + ('（部分流快照未核验）' if changes_status == 'partial_unverified' else '')
        )
        if changes_status in ('verified', 'partial_unverified') else '改动状态未知（缺基线）',
        f'强关联未更新文档 {pending_doc_count} 份',
    ]
    if pending_test_count:
        summary_parts.append(f'强关联未更新测试 {pending_test_count} 份')
    if all_planned_files:
        summary_parts.append(f'只读交付 {planned_delivered_count}/{len(all_planned_files)}')
    elif all_delivered_files:
        summary_parts.append(f'只读交付 {len(all_delivered_files)}/{len(all_delivered_files)}')
    if obligation_gap_count or readonly_gap_count or cross_gap_count:
        summary_parts.append(f'缺口 {obligation_gap_count + readonly_gap_count + cross_gap_count} 项')
    failed_streams_count = int(delivery_summary['failed_count']) if isinstance(delivery_summary, dict) else 0
    succeeded_streams_count = int(delivery_summary['succeeded_count']) if isinstance(delivery_summary, dict) else 0
    if failed_streams_count > 0:
        if delivery_summary and delivery_summary.get('all_failed'):
            summary_parts.append(f'全部失败（失败流 {failed_streams_count} 路）')
        else:
            summary_parts.append(f'失败流 {failed_streams_count} 路（成功 {succeeded_streams_count} 路）')
    summary_line = '；'.join(summary_parts)
    if blocked_count:
        summary_line += f'；未成功流中已阻断 {blocked_count} 路'

    packet_sha256 = None
    manifest_p = root_path / 'manifest.json'
    if manifest_p.is_file() and not _is_link(manifest_p):
        try:
            m_obj = json.loads(manifest_p.read_text(encoding='utf-8-sig'))
            cand_sha = str((m_obj or {}).get('packet_sha256') or '').strip()
            if re.fullmatch(r'[0-9a-fA-F]{64}', cand_sha):
                packet_sha256 = cand_sha
        except (OSError, ValueError):
            packet_sha256 = None

    return {
        'schema_version': 1,
        'run_id': run_id,
        'subcommand': subcommand,
        'generated_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'target_root': str(root_path),
        'packet_sha256': packet_sha256,
        'baseline_source': baseline_source,
        'snapshot_mode': snapshot_mode,
        'changes_status': changes_status,
        'delivery_outcome': delivery_summary['delivery_outcome'] if delivery_summary else None,
        'all_failed': delivery_summary['all_failed'] if delivery_summary else False,
        'succeeded_count': delivery_summary['succeeded_count'] if delivery_summary else 0,
        'failed_count': delivery_summary['failed_count'] if delivery_summary else 0,
        'blocked_count': blocked_count,
        'base_git_head': base_git_head,
        'current_git_head': current_git_head,
        'preexisting_dirty_unchanged': preexisting_dirty_unchanged,
        'scan_truncated': scan_truncated,
        'skipped_dirs_count': skipped_dirs_count,
        'summary_line': summary_line,
        'counts': {
            'active_total': len(active_files),
            'active_by_category': {k: len(v) for k, v in by_category.items()},
            'changed_total': len(changed_all),
            'added': len(added_files),
            'modified': len(modified_files),
            'deleted': len(deleted_files),
            'changed_by_category': {k: len(v) for k, v in changed_by_category.items()},
            'unchanged_active_docs': len(unchanged_docs),
            'pending_review_total': len(pending_review_list),
            'pending_review_docs': pending_doc_count,
            'pending_review_tests': pending_test_count,
            'weak_mention_docs': len(weak_mention_docs),
            'planned_files': len(all_planned_files),
            'delivered_files': len(all_delivered_files),
            'unverified_planned_files': len(all_unverified_planned),
            'citation_gaps': len(all_citation_gaps),
            'obligations_total': len(obligation_results),
            'obligation_gaps': obligation_gap_count,
            'streams_succeeded': delivery_summary['succeeded_count'] if delivery_summary else 0,
            'streams_failed': delivery_summary['failed_count'] if delivery_summary else 0,
            'streams_total': delivery_summary['total_headless_streams'] if delivery_summary else 0,
        },
        'changes': {
            'added': added_files,
            'modified': modified_files,
            'deleted': deleted_files,
            'by_category': changed_by_category,
        },
        'unchanged_active_docs_sample': unchanged_docs[:30],
        'pending_review': pending_review_list,
        'relations': relations,
        'streams': stream_rows,
        'readonly_coverage': {
            'planned_files': sorted(all_planned_files),
            'verified_delivered_files': sorted(all_delivered_files),
            'unverified_planned_files': sorted(all_unverified_planned),
            'citation_gaps': all_citation_gaps,
        },
        'obligations': obligation_results,
        'cross_check_summary': cross_summary,
        'alerts': derived_alerts,
        'honesty_boundary': (
            '本表由纯 Python 静态代码基于文件版本快照、Git 差异、Python AST 导入、Markdown 显式相对链接、反引号精确符号引用及派单回执确定性生成；'
            '仅证明文件版本状态、静态引用关系与回执交付事实，不证明动态调用、深层数理公式或语义逻辑等价性。'
        ),
    }


def render_reconciliation_markdown(report):
    """将机械对账结构化报告渲染为首屏降噪、零幻觉的可查阅 Markdown 表。"""
    c = report.get('counts', {})
    lines = [
        f"# 机械对账表（`{report.get('run_id', '')[:12]}` · `{report.get('subcommand', 'reconcile')}`）",
        '',
        f"- **运行标识**：`{report.get('run_id', '')}`",
        f"- **生成时间**：`{report.get('generated_at', '')}`",
        f"- **目标根目录**：`{report.get('target_root', '')}`",
        *(
            [f"- **复演包摘要**：`packet_sha256: {report['packet_sha256']}`"]
            if report.get('packet_sha256')
            else []
        ),
        f"- **基线口径**：`{report.get('baseline_source', '')}`（快照模式：`{report.get('snapshot_mode', '')}`；改动核验：`{report.get('changes_status', '')}`）",
        f"- **Git 版本**：基线 `{report.get('base_git_head') or '无'}` → 当前 `{report.get('current_git_head') or '无'}`",
        f"- **一句话摘要**：{report.get('summary_line', '')}",
        f"- **确定性边界**：{report.get('honesty_boundary', '')}",
        '',
        '---',
        '',
        '## 一、首屏重点关注（缺口与强显式依赖未更新 Top 10）',
        '',
    ]
    alerts = report.get('alerts') or []
    pending = report.get('pending_review') or []
    if not alerts and not pending:
        lines.append('> 当前未检出硬缺口或一跳强显式依赖未更新项。')
    else:
        lines.append('| 级别 | 类型 | 目标对象 | 确定性依据 |')
        lines.append('| --- | --- | --- | --- |')
        shown = 0
        for item in alerts:
            if shown >= _RECONCILE_TOP_SCREEN_ITEMS:
                break
            icon = '🔴 阻断/缺口' if item.get('severity') == 'red' else '🟡 待核对'
            lines.append(f"| {icon} | `{item.get('kind', '')}` | `{item.get('target', '')}` | {item.get('detail', '')} |")
            shown += 1
        for item in pending:
            if shown >= _RECONCILE_TOP_SCREEN_ITEMS:
                break
            reason = '；'.join(item.get('reasons', [])[:3])
            lines.append(f"| 🟡 未改·待核对 | `{item.get('category', '')}` | `{item.get('target', '')}` | {reason} |")
            shown += 1
        total_focus = len(alerts) + len(pending)
        if total_focus > shown:
            lines.append(f'\n> 首屏已展示前 {shown} 项，其余 {total_focus - shown} 项见下方完整分表。')

    lines.extend([
        '',
        '---',
        '',
        '## 二、代码与文档更新 vs 未更新对账',
        '',
        '| 分类 | 现役总数 | 本轮实改（增/改/删汇总） | 本轮未更新数 |',
        '| --- | ---: | ---: | ---: |',
    ])
    cat_labels = {'code': '源码 (`code`)', 'test': '测试 (`test`)', 'doc': '活动文档 (`doc`)', 'config': '配置 (`config`)', 'other': '其他 (`other`)'}
    for key in ('code', 'test', 'doc', 'config', 'other'):
        tot = c.get('active_by_category', {}).get(key, 0)
        chg = c.get('changed_by_category', {}).get(key, 0)
        lines.append(f'| {cat_labels[key]} | {tot} | {chg} | {max(0, tot - chg)} |')
    if c.get('weak_mention_docs', 0):
        lines.append(f"\n> 另检出 `{c['weak_mention_docs']}` 份活动文档仅含普通词法提及（无显式链接或反引号精确符号引用），为防扇出噪声未标红。")
    if report.get('preexisting_dirty_unchanged'):
        lines.append(f"\n> 开工前原本已脏但本轮内容未变的文件（已隔离，未归属本轮改动，共 `{len(report['preexisting_dirty_unchanged'])}` 份）：`{'`, `'.join(report['preexisting_dirty_unchanged'][:10])}`")

    lines.extend(['', '### 本轮已变更文件清单', ''])
    changes = report.get('changes', {})
    changed_rows = (
        [(p, '新增') for p in changes.get('added', [])]
        + [(p, '已更新') for p in changes.get('modified', [])]
        + [(p, '已删除') for p in changes.get('deleted', [])]
    )
    if not changed_rows:
        lines.append('（本轮零文件变更，或缺少基线未能计算变更。）')
    else:
        lines.append('| 变更状态 | 分类 | 文件路径 |')
        lines.append('| --- | --- | --- |')
        for rel, st_lbl in changed_rows[:200]:
            lines.append(f'| {st_lbl} | `{_classify_reconcile_file(rel)}` | `{rel}` |')
        if len(changed_rows) > 200:
            lines.append(f'\n> 共 {len(changed_rows)} 份变更文件，表内展示前 200 项。')

    lines.extend(['', '---', '', '## 三、确定性结构逻辑关系（变更源 → 未更新受影响对象）', ''])
    if not pending:
        lines.append('（无一跳强显式依赖的未更新对象。）')
    else:
        lines.append('| 受影响未更新对象 | 分类 | 状态 | 确定性结构依据 |')
        lines.append('| --- | --- | --- | --- |')
        for item in pending[:80]:
            lines.append(f"| `{item['target']}` | `{item['category']}` | 未改·待核对 | {'；'.join(item['reasons'][:4])} |")
        if len(pending) > 80:
            lines.append(f'\n> 共 {len(pending)} 份受影响未更新对象，表内展示前 80 项。')

    lines.extend(['', '---', '', '## 四、派单流状态、只读交付覆盖与义务结算', ''])
    streams = report.get('streams') or []
    if report.get('delivery_outcome'):
        lines.append(
            f"- **派单归约终态**：`delivery_outcome={report['delivery_outcome']}`"
            f"（成功 `{report.get('succeeded_count', 0)}` / 失败 `{report.get('failed_count', 0)}`"
            f"；`all_failed={'true' if report.get('all_failed') else 'false'}`）"
        )
        lines.append('')
    if streams:
        lines.append('| 流号 | 引擎 / 模型 | 终态 | 计划文件 | 可证实交付 | 引用缺口 | 验收命令 |')
        lines.append('| --- | --- | --- | ---: | ---: | ---: | --- |')
        for row in streams:
            status_label = '已阻断（blocked）' if row['status'] == 'blocked' else row['status']
            v_str = (
                f"exit={row['verify_exit_code']}" if row.get('verification_executed')
                else '未执行'
            )
            lines.append(
                f"| `{row['stream_id']}` | `{row['engine']}` / `{row['model'] or '未声明'}` | `{status_label}` | "
                f"{row['planned_count']} | {row['delivered_count']} | {row['citation_gap_count']} | {v_str} |"
            )
        rc = report.get('readonly_coverage', {})
        if rc.get('unverified_planned_files'):
            lines.append(f"\n- **未证实交付的计划文件**：`{'`, `'.join(rc['unverified_planned_files'][:20])}`")
        if rc.get('citation_gaps'):
            lines.append(f"- **引用核验缺口数**：`{len(rc['citation_gaps'])}` 处")
    else:
        lines.append('（本次为独立点名对账，未绑定派单回执流。）')

    obs = report.get('obligations') or []
    if obs:
        lines.extend(['', '### 显式义务结算', '', '| 义务 ID | 类型 | 目标对象 | 结算状态 | 依据 |', '| --- | --- | --- | --- | --- |'])
        for ob in obs:
            lines.append(f"| `{ob['id']}` | `{ob['kind']}` | `{ob['target'] or '-'}` | **{ob['status']}** | {ob['detail']} |")

    ccs = report.get('cross_check_summary')
    if isinstance(ccs, dict):
        lines.extend([
            '',
            '### 跨端汇总核对并轨',
            '',
            f"- **跨端核对摘要**：{ccs.get('summary_line') or '已并轨跨端覆盖核验'}",
            f"- **跨客户端实证文件数**：`{ccs.get('multi_client_delivered_count', 0)}`；**失败/超时格数**：`{ccs.get('failed_or_timeout_cells_count', 0)}`；**跨端分歧发现数**：`{ccs.get('divergent_findings_count', 0)}`；**跨片缺联审边数**：`{ccs.get('cross_shard_unverified_count', 0)}`",
        ])
        if ccs.get('shared_blind_spots'):
            lines.append(f"- **全端共同盲区**：`{'`, `'.join(ccs['shared_blind_spots'][:20])}`")

    return '\n'.join(lines).rstrip() + '\n'


def _write_reconciliation_artifact(report, md_path, *, json_path=None, redact=False):
    """安全校验非符号链接后原子写出机械对账 Markdown（及可选 JSON）。"""
    md_target = Path(md_path).expanduser()
    for anc in (md_target.parent, md_target):
        if os.path.lexists(anc) and _is_link(anc):
            raise HarnessError(f'拒绝通过符号链接写入机械对账表: {anc}')
    md_text = render_reconciliation_markdown(report)
    redact_fn = _dispatch_attr('_redact_public') if redact else None
    if redact_fn is not None:
        md_text = redact_fn(md_text)
    _atomic_text(md_target, md_text)
    if json_path is not None:
        jt = Path(json_path).expanduser()
        for anc in (jt.parent, jt):
            if os.path.lexists(anc) and _is_link(anc):
                raise HarnessError(f'拒绝通过符号链接写入机械对账 JSON: {anc}')
        _atomic_json(jt, redact_fn(report) if redact_fn is not None else report)
    return str(md_target.resolve())


def cmd_reconcile(args):
    """用户点名离线硬触发：生成纯确定性机械对账表并返回单行摘要与查看链接。"""
    target, root = _dispatch_attr('_target')(args)
    inspection_print = _dispatch_attr('_inspection_print')
    if getattr(args, 'save_baseline', ''):
        snap_patterns = read_agentignore_patterns(root) if root.is_dir() else None
        base_obj = capture_reconcile_baseline(root, ignore_patterns=snap_patterns)
        out_base = Path(args.save_baseline).expanduser()
        if os.path.lexists(out_base) and _is_link(out_base):
            raise HarnessError(f'拒绝通过符号链接写入基线文件: {out_base}')
        _atomic_json(out_base, base_obj)
        res = {
            'status': 'ok',
            'baseline_file': str(out_base.resolve()),
            'root': base_obj['root'],
            'git_head': base_obj['git_head'],
            'snapshot_mode': base_obj['snapshot_mode'],
            'tracked_file_count': len(base_obj.get('snapshot') or {}),
            'preexisting_dirty_count': len(base_obj.get('git_dirty_files') or []),
        }
        return inspection_print(args, res)

    baseline = None
    if getattr(args, 'baseline_file', ''):
        baseline = _read_json(Path(args.baseline_file).expanduser())
    receipt_payload = None
    if getattr(args, 'receipt', ''):
        receipt_payload = _read_json(Path(args.receipt).expanduser())
    obligations = None
    if getattr(args, 'obligations_file', ''):
        raw_ob = _read_json(Path(args.obligations_file).expanduser())
        obligations = raw_ob.get('obligations') if isinstance(raw_ob, dict) else raw_ob
    cross_check_obj = None
    if getattr(args, 'cross_check', ''):
        cross_check_obj = _read_json(Path(args.cross_check).expanduser())

    run_id = uuid.uuid4().hex
    report = build_reconciliation_report(
        root,
        run_id=run_id,
        subcommand='reconcile',
        payload=receipt_payload,
        baseline=baseline,
        base_ref=getattr(args, 'base_ref', '') or '',
        obligations=obligations,
        cross_check=cross_check_obj,
    )
    if getattr(args, 'output_md', ''):
        md_path = Path(args.output_md).expanduser()
    else:
        plan_dir = _dispatch_attr('resolve_dispatch_plan_dir')(getattr(args, 'plan_dir', None), caller=getattr(args, 'caller', None))
        md_path = plan_dir / 'reconcile' / f'{run_id}_reconcile.md'
    saved_md = _write_reconciliation_artifact(report, md_path, redact=bool(getattr(args, 'redact', False)))
    md_uri = Path(saved_md).as_uri()
    chat_line = f"机械对账（{report['summary_line']}）：[{Path(saved_md).name}]({md_uri})"
    out = {
        'status': 'ok',
        'run_id': run_id,
        'report_file': saved_md,
        'chat_line': chat_line,
        'summary_line': report['summary_line'],
        'counts': report['counts'],
        'baseline_source': report['baseline_source'],
        'changes_status': report['changes_status'],
        'delivery_outcome': report['delivery_outcome'],
        'all_failed': report['all_failed'],
        'succeeded_count': report['succeeded_count'],
        'failed_count': report['failed_count'],
        'blocked_count': report['blocked_count'],
        'alerts': report['alerts'][:_RECONCILE_TOP_SCREEN_ITEMS],
        'pending_review_top': report['pending_review'][:_RECONCILE_TOP_SCREEN_ITEMS],
        'honesty_boundary': report['honesty_boundary'],
    }
    return inspection_print(args, out)


_facade.wrap_module_functions(globals())



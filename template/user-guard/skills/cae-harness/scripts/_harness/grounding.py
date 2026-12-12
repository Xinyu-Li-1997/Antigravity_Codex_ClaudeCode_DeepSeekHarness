# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.grounding - 零黑名单确定性事实锚定与通用文档卫生校验引擎。"""

from __future__ import annotations

import bisect
import collections
import contextlib
from decimal import Decimal, InvalidOperation, MAX_EMAX, MIN_EMIN, localcontext
import fnmatch
from fractions import Fraction
import json
import os
import posixpath
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .config import (
    _AGENT_INSTRUCTION_FILENAMES,
    EXIT_CODES,
    HarnessError,
    IGNORED_DIRS,
    _atomic_json,
    _clean_git_env,
    _headless_tunables,
    _is_link,
    _optional_text,
    _positive_int,
    detect_workspace_mode,
)
from .upstream_audit import _collect_upstream_release_sync, audit_svg_geometry


def _print(payload):
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
    return EXIT_CODES.get(payload.get('status', 'ok'), 1)


_GROUNDING_GENERIC_ACRONYMS = frozenset({
    'API', 'CLI', 'CPU', 'GPU', 'RAM', 'OOM', 'ROM', 'SSD', 'SSH', 'SSL', 'TLS', 'TCP', 'UDP', 'DNS', 'URL', 'URI',
    'HTTP', 'HTTPS', 'JSON', 'JSONL', 'YAML', 'TOML', 'XML', 'HTML', 'CSS', 'SVG', 'PNG', 'JPG', 'PDF', 'DER', 'UTF',
    'BOM', 'CRLF', 'EOF', 'EOL', 'AST', 'PID', 'TID', 'UID', 'GID', 'WSL', 'POSIX', 'GNU', 'MIT', 'BSD', 'SHA', 'RSA',
    'LLM', 'IDE', 'SDK', 'MCP', 'SSE', 'RPC', 'IPC', 'ABI', 'ENV', 'CWD', 'TMP', 'DIR', 'WIN', 'MAC', 'APP',
    'PRO', 'MAX', 'MIN', 'AVG', 'TTL', 'LRU', 'RPM', 'TPM', 'QPS', 'TUN', 'NAT', 'LAN', 'WAN', 'VPN', 'RFC', 'ISO',
    'DOI', 'UTC', 'GMT', 'CSC', 'ASCII', 'OAUTH', 'JWT', 'PEM',
})

_GROUNDING_AGENT_TOOLCHAIN_ACRONYMS = frozenset({
    'AGY', 'CODEX', 'DSH', 'CC', 'CLAUDE', 'GEMINI', 'WSL2', 'WORKTREE',
})

_GROUNDING_PAPER_ACRONYMS = frozenset({
    'PDE', 'ODE', 'DAE', 'BVP', 'IVP', 'IBVP', 'CFD', 'FEA', 'FEM', 'FVM', 'FDM',
    'DG', 'DGSEM', 'SD', 'FR', 'CPR', 'WENO', 'ENO', 'CWENO', 'TENO', 'TVD', 'MUSCL',
    'CFL', 'RK', 'SSP', 'BDF', 'DIRK', 'IMEX', 'HLL', 'HLLC', 'HLLD', 'ROE', 'AUSM', 'LLF',
    'EOS', 'MHD', 'DNS', 'LES', 'RANS', 'URANS', 'NLP', 'KKT', 'SQP', 'IPM',
    'MPI', 'OMP', 'SIMD', 'CUDA', 'ROCM', 'BLAS', 'LAPACK', 'FFT',
    'GMRES', 'MINRES', 'BICGSTAB', 'PCG', 'AMG', 'FAS', 'ILU',
    'SVD', 'POD', 'ROM', 'DMD', 'QOI', 'PINN', 'FNO',
    'FP64', 'FP32', 'FP16', 'BF16', 'RMS', 'RMSE', 'MAE', 'LINF', 'DOF', 'DOFS',
})

_GROUNDING_PAPER_DATA_EXTS = frozenset({'.csv', '.tsv', '.dat'})

_PAPER_PROCESS_LEAK_RE = re.compile(
    r'(?:\b(?:verify_exit_code|scope_violation|isolated_worktree|reply_repeat_guard|status_guard|'
    r'handoff_gate|cae_harness|uguard_hook|verify_dirty_worktree|unreported_by_cli)\b'
    r'|\btest_[A-Za-z0-9_]+\.(?:py|jl)\b'
    r'|\b(?:Gate\s+[0-4]|VERIFIED_NO_T|VERIFIED_T_ASSERTED|STRUCTURE_PASSED|HALT_ROOT_CONFLICT|KERNEL_VERIFIED)\b'
    r'|(?:\b[0-9a-f]{8,32}_(?:bill|reconcile|card)\.md\b|\b(?:dispatch_plans|heavy_completions)/)'
    r'|\bRan\s+\d+\s+tests\s+in\b'
    r'|(?:[A-Za-z]:\\Users\\[^\\\s`"\')]+|/home/[A-Za-z0-9_.-]+/|/Users/[A-Za-z0-9_.-]+/))'
)

_GROUNDING_EXTERNAL_CLIS = frozenset({
    'git', 'agy', 'codex', 'claude', 'cc', 'dsh', 'python', 'python3', 'py', 'wsl', 'powershell', 'pwsh',
    'bash', 'sh', 'cmd', 'curl', 'uv', 'pip', 'npm', 'npx', 'cargo', 'cmake', 'ctest', 'pytest', 'mpirun', 'mpiexec',
})

_GROUNDING_STOP_CJK2 = frozenset({
    '计算', '科学', '工程', '系统', '软件', '分析', '数值', '规划', '方法', '模型', '算法', '项目', '求解', '问题',
    '检查', '判据', '连续', '容差', '有限', '二维', '三维', '复杂', '高可', '可靠', '靠系', '统软', '件研', '研发',
    '程研', '靠工', '发中', '算流', '体力', '元分', '性有', '线性', '非线', '解器', '器或', '库中', '领域', '标准',
    '术语', '日常', '课题', '常见', '场景', '模块', '功能', '不夸', '夸大', '大量', '量词',
})

_GROUNDING_CLIENT_READONLY_TOOLS = (
    'view_file', 'grep_search', 'find_by_name',
    'Get-Content', 'Select-String', 'Get-ChildItem',
    'Read', 'Grep', 'Glob',
    'read_file', 'search_web', 'send_message', 'finish',
)

_GROUNDING_REPO_SCRIPT_TOKENS = (
    'install.py', 'install.ps1', 'install.sh',
    'cae_harness.py', '$harness', '${harness}', '%harness%', '_harness',
    'axiom_gate.py', 'axiom_kernel.py', '$axiom_gate', '${axiom_gate}', '%axiom_gate%', '$axiom_kernel', '${axiom_kernel}', '%axiom_kernel%', '_axiom_lib',
    'fleet_state.py', 'ccswitch_admin.py', 'coverage_gate.py', 'release_gate.py', 'peer_agent.py',
    'handoff_gate.py', 'status_guard.py', 'reply_repeat_guard.py',
    'user_words.py', 'session_context_loader.py', 'uguard_hook.py',
    'update-cc-switch-wsl.sh', 'launch-cc-switch-wsl.sh',
)

_GROUNDING_ANCHOR_EXTS = frozenset({
    '.py', '.f90', '.f95', '.f03', '.f08', '.f', '.for', '.c', '.cpp', '.cc', '.cxx', '.cu', '.cuh',
    '.h', '.hpp', '.hh', '.jl', '.rs', '.go', '.ts', '.js', '.cmake', '.toml', '.yaml', '.yml', '.json',
    '.sh', '.bash', '.ps1', '.cfg', '.ini', '.lean', '.bib', '.inc', '.control', '.mk', '.def',
})


def _extract_cjk_2grams(text):
    return {
        run[idx : idx + 2]
        for run in re.findall(r'[\u4e00-\u9fff]{2,}', text or '')
        for idx in range(len(run) - 1)
    }


_CAPACITY_THRESHOLD_CTX_RE = re.compile(
    r'(?:上限|阈值|限制|超限|最大|最小|缓冲|输入|内存|预算|配额|钩子|'
    r'\b(?:hook|stdin|input|buffer|rss|memory|cap|limit|max|threshold|quota)\b)',
    re.I,
)


def _extract_anchor_numbers(text):
    nums = {'0', '1', '2', '3', '4', '5', '7', '8', '10', '100'}
    for raw in re.findall(r'(?<![A-Za-z_])\d[\d_,]*(?:\.\d+)?(?![A-Za-z_])', text or ''):
        cleaned = raw.replace(',', '').replace('_', '')
        nums.add(cleaned)
        if '.' in cleaned:
            try:
                fval = float(cleaned)
                nums.add(f'{fval:g}')
                if 0.0 < fval <= 1.0:
                    pct = int(round(fval * 100))
                    nums.add(str(pct))
                    if 0 < pct < 100:
                        nums.add(str(100 - pct))
            except ValueError:
                pass
        else:
            try:
                ival = int(cleaned)
                if ival >= 1024 and ival % 1024 == 0:
                    nums.add(str(ival // 1024))
                    if ival >= 1024 * 1024 and ival % (1024 * 1024) == 0:
                        nums.add(str(ival // (1024 * 1024)))
                if ival >= 10_000:
                    nums.add(str(ival * 9 // 10))
                    nums.add(str((ival * 95 // 100) * 9 // 10))
                    if ival % 1000 == 0:
                        nums.add(str(ival // 1000))
            except ValueError:
                pass
    return nums


_CAP_UNIT_SCALES = {
    'kib': 1024,
    'mib': 1024 ** 2,
    'gib': 1024 ** 3,
}

_BYTE_SEMANTIC_CTX_RE = re.compile(
    r'(?:(?:^|[^A-Za-z0-9])(?:bytes?|octets?|mem(?:ory)?|rss|ram|vram|heap|buf(?:fer)?|chunk|'
    r'stdin|stdout|stderr|filesize|file_size|max_size|min_size|block_size|page_size|slab_size|'
    r'payload_size|body_size|cache_size|disk|storage|alloc|read_size|write_size|byte_len|'
    r'byte_limit|size_limit|mem_limit|memory_limit|kib|mib|gib|kb|mb|gb)(?:$|[^A-Za-z0-9])|'
    r'_(?:bytes?|mem|memory|rss|ram|buf|buffer|chunk|size|sz|kib|mib|gib|kb|mb|gb)\b|'
    r'\b(?:bytes?|mem|memory|rss|ram|buf|buffer|chunk|size|kib|mib|gib)_|'
    r'\.(?:read|read1|recv|peek)\s*\(|'
    r'(?:字节|内存|显存|磁盘|缓存|体积|大小|容量))',
    re.I,
)

_NON_BYTE_UNIT_CTX_RE = re.compile(
    r'(?:(?:^|_)tokens?\b|\btokens?(?:_|$)|(?:^|_)chars?\b|(?:^|_)lines?\b|'
    r'(?:^|_)turns?\b|(?:^|_)steps?\b|(?:^|_)secs?\b|(?:^|_)seconds?\b|(?:^|_)ms\b|'
    r'(?:^|_)count\b|(?:^|_)ports?\b|(?:^|_)iters?\b|(?:^|_)iterations?\b|'
    r'(?:^|_)context_window\b)',
    re.I,
)

_EXPLICIT_BYTE_KEY_RE = re.compile(r'(?:bytes?|octets?|kib|mib|gib|kb|mb|gb)', re.I)

# Identifiable limits in upstream operator documentation have a single owner.
# A capacity used by an unrelated subsystem is not evidence for these claims.
_OWNED_CAPACITIES = {
    'MAX_TOOL_PAYLOAD_BYTES': ('template/user-guard/hooks/_lib/hook_io.py',
                               re.compile(r'钩子(?:输入|载荷)|\bhook\s+(?:input|payload)\b|\bPreToolUse\b.{0,16}(?:载荷|payload)', re.I)),
    '_RASTER_LIMIT': ('template/user-guard/skills/cae-harness/scripts/coverage_gate.py',
                      re.compile(r'(?:栅格|像素)(?:解码|渲染)?(?:内存|预算|上限)|渲染像素预算|\braster\s+(?:limit|budget)\b', re.I)),
}


def _declared_byte_product(text, name):
    match = re.search(rf'(?m)^{re.escape(name)}\s*=\s*([^\n#]+)', text)
    if match is None:
        return None
    expr = match[1].strip().replace('_', '')
    shift = re.fullmatch(r'(\d+)\s*<<\s*(\d{1,2})', expr)
    if shift:
        return int(shift[1]) << int(shift[2])
    if re.fullmatch(r'\d+(?:\s*\*\s*\d+)*', expr):
        value = 1
        for factor in expr.split('*'):
            value *= int(factor)
        return value
    return None


def _capacity_subject(clause):
    matches = []
    for name, (_, terms) in _OWNED_CAPACITIES.items():
        for match in re.finditer(rf'{re.escape(name)}\b|(?:{terms.pattern})', clause, terms.flags):
            matches.append((match.start(), name))
    return max(matches)[1] if matches else None


def _capacity_to_bytes(raw_val, family):
    scale = _CAP_UNIT_SCALES.get(family)
    if not scale:
        return None
    cleaned = str(raw_val or '').replace(',', '').replace('_', '').strip()
    if not cleaned:
        return None
    try:
        frac = Fraction(cleaned) * scale
    except (ValueError, ZeroDivisionError):
        return None
    return frac if frac > 0 else None


def _extract_anchor_capacity_units(text):
    """按字节语义与统一字节值提取源码/配置中真实声明的字节容量阈值，排除非字节计数并支持跨单位等价核验。"""
    units = {'kib': set(), 'mib': set(), 'gib': set(), 'bytes': set()}
    src = text or ''
    if not src:
        return units

    def register_bytes(frac_bytes):
        if frac_bytes is None or frac_bytes <= 0:
            return
        units['bytes'].add(frac_bytes)
        if frac_bytes.denominator == 1:
            ival = frac_bytes.numerator
            if ival >= 1024 ** 3 and ival % (1024 ** 3) == 0:
                units['gib'].add(str(ival // (1024 ** 3)))
            if ival >= 1024 ** 2 and ival % (1024 ** 2) == 0:
                units['mib'].add(str(ival // (1024 ** 2)))
            if ival >= 1024 and ival % 1024 == 0:
                units['kib'].add(str(ival // 1024))

    def add_val(family, raw_val):
        cleaned = str(raw_val or '').replace(',', '').replace('_', '').strip()
        if not cleaned:
            return
        units[family].add(cleaned)
        if '.' in cleaned:
            with contextlib.suppress(ValueError):
                units[family].add(f'{float(cleaned):g}')
        register_bytes(_capacity_to_bytes(cleaned, family))

    for m in re.finditer(r'(?<![A-Za-z0-9_.-])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(KB|KiB|MB|MiB|GB|GiB)\b', src, re.I):
        u = m.group(2).lower()
        fam = 'mib' if u in ('mb', 'mib') else ('kib' if u in ('kb', 'kib') else 'gib')
        add_val(fam, m.group(1))
    for m in re.finditer(r'(?<![A-Za-z0-9_])(?:(\d+)\s*\*\s*1024\s*\*\s*1024\s*\*\s*1024|(\d+)\s*\*\s*1024\s*\*\*\s*3|(\d+)\s*<<\s*30)\b', src):
        add_val('gib', next(g for g in m.groups() if g is not None))
    for m in re.finditer(r'(?<![A-Za-z0-9_])(?:(\d+)\s*\*\s*1024\s*\*\s*1024(?!\s*\*\s*1024)|(\d+)\s*\*\s*1024\s*\*\*\s*2|(\d+)\s*<<\s*20)\b', src):
        add_val('mib', next(g for g in m.groups() if g is not None))
    for m in re.finditer(r'(?<![A-Za-z0-9_])(?:(\d+)\s*\*\s*1024\b(?!\s*\*\s*1024|\s*\*\*)|(\d+)\s*<<\s*10\b)', src):
        add_val('kib', next(g for g in m.groups() if g is not None))
    if re.search(r'(?<!\*\s)\b1024\s*(?:\*\s*1024\s*\*\s*1024|\*\*\s*3)\b', src):
        add_val('gib', '1')
    if re.search(r'(?<!\*\s)\b1024\s*(?:\*\s*1024(?!\s*\*\s*1024)|\*\*\s*2)\b', src):
        add_val('mib', '1')
    for fam, pat in (
        ('mib', r'(?i)(?:_mib|max_mb|_mb)["\']?\s*(?:\)*\s*or\s+|[:=]\s*|,\s*)(\d+(?:\.\d+)?)\b'),
        ('kib', r'(?i)(?:_kib|max_kb|_kb)["\']?\s*(?:\)*\s*or\s+|[:=]\s*|,\s*)(\d+(?:\.\d+)?)\b'),
        ('gib', r'(?i)(?:_gib|max_gb|_gb)["\']?\s*(?:\)*\s*or\s+|[:=]\s*|,\s*)(\d+(?:\.\d+)?)\b'),
    ):
        for m in re.finditer(pat, src):
            add_val(fam, m.group(1))
    for m in re.finditer(r'(?i)\b[A-Za-z0-9_]*_kib\b\s*=\s*(?:min|max)\([^)\n]*?,\s*(\d+)\)', src):
        add_val('kib', m.group(1))
    for m in re.finditer(r'(?i)\b[A-Za-z0-9_]*_mib\b\s*=\s*(?:min|max)\([^)\n]*?,\s*(\d+)\)', src):
        add_val('mib', m.group(1))
    for m in re.finditer(r'(?<![A-Za-z_])(\d[\d_]*)(?![A-Za-z_])', src):
        cleaned = m.group(1).replace('_', '')
        if not cleaned.isdigit():
            continue
        ival = int(cleaned)
        if ival < 1024 or ival % 1024 != 0:
            continue
        line_start = src.rfind('\n', 0, m.start()) + 1
        line_end = src.find('\n', m.end())
        if line_end < 0:
            line_end = len(src)
        before_seg = src[line_start:m.start()]
        after_seg = src[m.end():line_end]
        # 仅采集具备明确字节/内存语义的裸整数，排除 MAX_TOKENS、行数、超时等非字节计数。
        lhs_ids = re.findall(r'[A-Za-z_][A-Za-z0-9_]*', before_seg)
        nearest_id = lhs_ids[-1] if lhs_ids else ''
        if nearest_id and _NON_BYTE_UNIT_CTX_RE.search(nearest_id) and not _EXPLICIT_BYTE_KEY_RE.search(nearest_id):
            continue
        line_ctx = before_seg + ' ' + after_seg
        if not _BYTE_SEMANTIC_CTX_RE.search(line_ctx):
            continue
        if _NON_BYTE_UNIT_CTX_RE.search(before_seg) and not _EXPLICIT_BYTE_KEY_RE.search(before_seg):
            continue
        register_bytes(Fraction(ival, 1))
    return units


def _collect_toml_keys(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(str(k))
            _collect_toml_keys(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_toml_keys(item, out)


def _is_codex_agent_toml_rel(rel):
    return (rel.startswith('template/codex/agents/') or rel.startswith('.codex/agents/')) and rel.lower().endswith('.toml')


def _is_md_agent_contract_rel(rel):
    return (
        rel.startswith('template/user-guard/agents/')
        or rel.startswith('template/claude/agents/')
        or rel.startswith('.claude/agents/')
    ) and rel.lower().endswith('.md')


def _extract_codex_agent_toml_doc(raw_text):
    if not raw_text:
        return ''
    try:
        parsed = tomllib.loads(raw_text.lstrip('\ufeff'))
    except (tomllib.TOMLDecodeError, ValueError):
        return raw_text
    if not isinstance(parsed, dict):
        return ''
    out_lines = []
    for field in ('description', 'developer_instructions'):
        val = parsed.get(field)
        if not isinstance(val, str) or not val.strip():
            continue
        m = re.search(rf'(?m)^\s*{re.escape(field)}\s*=', raw_text)
        start_line = raw_text.count('\n', 0, m.start()) + 1 if m else (len(out_lines) + 1)
        while len(out_lines) < start_line - 1:
            out_lines.append('')
        out_lines.extend(val.splitlines())
    return '\n'.join(out_lines)


def _extract_latest_changelog_section(raw_text):
    if not raw_text:
        return ''
    out_lines = []
    started = False
    for line in raw_text.splitlines():
        if re.match(r'^##\s*\[', line.strip()):
            if not started:
                started = True
                out_lines.append(line)
                continue
            break
        out_lines.append(line if started else '')
    return '\n'.join(out_lines) if started else raw_text


_GROUNDING_EXTRA_EXCLUDED_DIRS = frozenset({
    '.runtime', '.superpowers', '.tmp.driveupload', '.tmp.drivedownload',
    '.integration-evidence', '_gemini_handoff', '归档', '历史探索',
    '.lake', '.elan', '.mkl', '.tools', '.conda', '.pixi', '.spack-env',
})
_GROUNDING_EXCLUDED_PREFIXES = ('archive_', 'outdated_', '归档_')


def _grounding_excluded_dirs():
    hd = _headless_tunables()
    base = {
        str(d).strip().lower()
        for d in hd.get('grounding_excluded_dirs', ('.micromamba', '.toolchain', 'conda-meta', 'archive', 'archived', 'outdated'))
        if str(d).strip()
    }
    return base | {d.lower() for d in _GROUNDING_EXTRA_EXCLUDED_DIRS}


def _is_grounding_excluded_dir(name, dpath, target, excluded_dirs=None):
    if name in IGNORED_DIRS or _is_link(dpath / name):
        return True
    if target is not None and target.is_relative_to(dpath / name):
        return False
    low = name.lower()
    active_excluded = excluded_dirs if excluded_dirs is not None else _grounding_excluded_dirs()
    return low in active_excluded or low.startswith(_GROUNDING_EXCLUDED_PREFIXES)


def _build_grounding_anchor(root_dir, exclude_rels, allow_files=None, extra_allowed_text='', *, target=None):
    root_dir = Path(root_dir).resolve()
    hd = _headless_tunables()
    cap = (_positive_int(hd.get('grounding_max_anchor_file_mib')) or 2) * 1024 ** 2
    target = Path(target).resolve() if target is not None else root_dir

    def anchor_text(path):
        with contextlib.suppress(OSError):
            with path.open('rb') as stream:
                if stream.seek(0, 2) <= cap:
                    stream.seek(0)
                    return stream.read(cap).decode('utf-8-sig', errors='replace')
                stream.seek(0)
                head = stream.read(65536)
                stream.seek(-65536, 2)
                return (head + b'\n' + stream.read(65536)).decode('utf-8-sig', errors='replace')
        return ''

    def anchor_data_numbers_text(path):
        """安全读取纯文本实验数据表（.csv/.tsv/.dat）以提取定量数值锚点，自动跳过二进制文件与运行回执。"""
        low_name = path.name.lower()
        if any(tok in low_name for tok in ('receipt', 'reconcile', 'trace', 'ticket')):
            return ''
        with contextlib.suppress(OSError, UnicodeDecodeError):
            with path.open('rb') as stream:
                size = stream.seek(0, 2)
                if size <= 0 or size > cap:
                    return ''
                stream.seek(0)
                sample = stream.read(min(size, 8192))
                if b'\x00' in sample:
                    return ''
                stream.seek(0)
                return stream.read(cap).decode('utf-8-sig')
        return ''

    words, flags, cjk2, numbers, repo_names, dynamic_file_globs = (set() for _ in range(6))
    capacity_units = {'kib': set(), 'mib': set(), 'gib': set(), 'bytes': set()}
    declared_capacity_bytes = {}

    def add_text(text):
        low = text.lower()
        words.update(re.findall(r'[a-z0-9]+(?:[._-][a-z0-9]+)*', low))
        words.update(re.findall(r'[a-z0-9]+', low))
        flags.update(re.findall(r'(?<![a-z0-9])(--[a-z0-9][a-z0-9_-]*)', low))
        cjk2.update(_extract_cjk_2grams(text))
        numbers.update(_extract_anchor_numbers(text))
        extracted_caps = _extract_anchor_capacity_units(text)
        for fam in capacity_units:
            capacity_units[fam].update(extracted_caps[fam])

    excluded_dirs = _grounding_excluded_dirs()
    add_text(' '.join(_GROUNDING_CLIENT_READONLY_TOOLS))
    for dirpath, dirs, files in os.walk(root_dir, followlinks=False):
        dpath = Path(dirpath)
        dirs[:] = sorted(d for d in dirs if not _is_grounding_excluded_dir(d, dpath, target, excluded_dirs))
        for fname in sorted(files):
            fpath = dpath / fname
            if _is_link(fpath) or not fpath.resolve().is_relative_to(root_dir):
                continue
            rel = fpath.resolve().relative_to(root_dir).as_posix()
            repo_names.add(fname.lower())
            repo_names.add(fpath.stem.lower())
            repo_names.add(rel.lower())
            if rel.startswith('tests/') or _is_md_agent_contract_rel(rel):
                continue
            if _is_codex_agent_toml_rel(rel):
                txt = anchor_text(fpath)
                if txt:
                    try:
                        toml_keys = set()
                        _collect_toml_keys(tomllib.loads(txt.lstrip('\ufeff')), toml_keys)
                        if toml_keys:
                            add_text(' '.join(sorted(toml_keys)))
                    except (tomllib.TOMLDecodeError, ValueError):
                        pass
                continue
            if rel in exclude_rels:
                continue
            if (fpath.suffix.lower() in _GROUNDING_ANCHOR_EXTS
                    or rel in ('NOTICE', 'CMakeLists.txt')
                    or fname in ('Makefile', 'makefile', 'GNUmakefile', 'configure')):
                txt = anchor_text(fpath)
                if txt:
                    for name, (owner, _) in _OWNED_CAPACITIES.items():
                        if rel == owner:
                            declared_capacity_bytes[name] = _declared_byte_product(txt, name)
                    add_text(txt)
                    for pat in re.findall(r'([A-Za-z0-9_.-]*\{[^}\r\n]{1,32}\}[A-Za-z0-9_.-]*\.[A-Za-z0-9]+)', txt):
                        dynamic_file_globs.add(re.sub(r'\{[^}]+\}', '*', pat).lower())
            elif fpath.suffix.lower() in _GROUNDING_PAPER_DATA_EXTS:
                dtxt = anchor_data_numbers_text(fpath)
                if dtxt:
                    numbers.update(_extract_anchor_numbers(dtxt))
    for extra_file in (allow_files or ()):
        ep = Path(extra_file).expanduser()
        if not ep.is_absolute():
            ep = root_dir / ep
        if ep.is_file() and not _is_link(ep):
            add_text(anchor_text(ep))
    if extra_allowed_text:
        add_text(str(extra_allowed_text))
    return {
        'words': words,
        'flags': flags,
        'cjk2': cjk2,
        'numbers': numbers,
        'capacity_units': capacity_units,
        'declared_capacity_bytes': declared_capacity_bytes,
        'repo_names': repo_names,
        'dynamic_file_globs': dynamic_file_globs,
    }


_TEX_SKIP_ENVS = frozenset({
    'equation', 'equation*', 'align', 'align*', 'gather', 'gather*',
    'multline', 'multline*', 'eqnarray', 'eqnarray*', 'flalign', 'flalign*',
    'verbatim', 'verbatim*', 'lstlisting', 'minted', 'tikzpicture', 'thebibliography', 'comment',
})
_TEX_DROP_ARG_CMD_RE = re.compile(
    r'\\(?:label|ref|eqref|pageref|autoref|[Cc]ref|cite[pt]?|documentclass|usepackage|'
    r'includegraphics|graphicspath|bibliographystyle|bibliography|hypersetup|definecolor|'
    r'begin|end|input|include)\*?(?:\[[^\]]*\])*\{[^}]*\}'
)


def _strip_tex_comment(line):
    """剥离行内未转义的 LaTeX `%` 注释，保留 `\\%`。"""
    out = []
    idx = 0
    while idx < len(line):
        ch = line[idx]
        if ch == '\\' and idx + 1 < len(line):
            out.append(line[idx : idx + 2])
            idx += 2
            continue
        if ch == '%':
            break
        out.append(ch)
        idx += 1
    return ''.join(out)


def _iter_visible_doc_lines(rel_path, raw_text):
    """提取文档（Markdown/LaTeX/reST）或 SVG 中需要做事实锚定核验的可见文本行。"""
    low_rel = rel_path.lower()
    if low_rel.endswith('.svg'):
        for m in re.finditer(r'<text\b[^>]*>([\s\S]*?)</text>', raw_text, re.I):
            line_no = raw_text.count('\n', 0, m.start()) + 1
            plain = re.sub(r'<[^>]+>', ' ', m.group(1))
            plain = (plain.replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&')
                     .replace('&quot;', '"').replace('&#39;', "'")).strip()
            if plain:
                yield line_no, plain
        return
    if low_rel.endswith('.tex'):
        stripped_lines = [(ln_no, _strip_tex_comment(raw_line)) for ln_no, raw_line in enumerate(raw_text.splitlines(), 1)]
        has_doc_env = any(r'\begin{document}' in ln for _, ln in stripped_lines)
        in_body = not has_doc_env
        skip_env = ''
        in_display_math = False
        for line_no, line in stripped_lines:
            if not in_body:
                if r'\begin{document}' in line:
                    in_body = True
                    line = line.split(r'\begin{document}', 1)[1]
                else:
                    continue
            if r'\end{document}' in line:
                line = line.split(r'\end{document}', 1)[0]
                in_body = False
            # 逐段剥离数学与字面环境，保留同行环境外可见正文
            visible_parts = []
            cur = line
            while cur:
                if skip_env:
                    m_end = re.search(rf'\\end\{{{re.escape(skip_env)}\}}', cur)
                    if not m_end:
                        cur = ''
                        break
                    skip_env = ''
                    cur = cur[m_end.end():]
                    continue
                if in_display_math:
                    m_dm_end = re.search(r'\\\]|\$\$', cur)
                    if not m_dm_end:
                        cur = ''
                        break
                    in_display_math = False
                    cur = cur[m_dm_end.end():]
                    continue
                m_env = re.search(r'\\begin\{([A-Za-z*]+)\}', cur)
                if m_env and m_env.group(1) not in _TEX_SKIP_ENVS:
                    m_env = None
                m_dm = re.search(r'\\\[|\$\$', cur)
                candidates = [m for m in (m_env, m_dm) if m is not None]
                if not candidates:
                    visible_parts.append(cur)
                    break
                first_m = min(candidates, key=lambda m: m.start())
                visible_parts.append(cur[:first_m.start()])
                rest = cur[first_m.end():]
                if first_m is m_env:
                    env_name = first_m.group(1)
                    m_end = re.search(rf'\\end\{{{re.escape(env_name)}\}}', rest)
                    if m_end:
                        cur = rest[m_end.end():]
                    else:
                        skip_env = env_name
                        cur = ''
                else:
                    close_pat = r'\\\]' if first_m.group(0) == r'\[' else r'\$\$'
                    m_close = re.search(close_pat, rest)
                    if m_close:
                        cur = rest[m_close.end():]
                    else:
                        in_display_math = True
                        cur = ''
            joined = ' '.join(visible_parts)
            cleaned = _TEX_DROP_ARG_CMD_RE.sub(' ', joined)
            cleaned = re.sub(r'\\[A-Za-z@]+\*?', ' ', cleaned)
            cleaned = cleaned.replace('{', ' ').replace('}', ' ').replace('~', ' ')
            if cleaned.strip():
                yield line_no, cleaned
            if not in_body:
                break
        return
    fence_marker = ''
    fence_len = 0
    for line_no, line in enumerate(raw_text.splitlines(), 1):
        stripped = line.lstrip()
        m_fence = re.match(r'^(`{3,}|~{3,})', stripped)
        if m_fence:
            tok = m_fence.group(1)
            if not fence_marker:
                rest = stripped[len(tok):]
                if tok not in rest:
                    fence_marker, fence_len = tok[0], len(tok)
                    continue
            elif tok[0] == fence_marker and len(tok) >= fence_len and not stripped[len(tok):].strip():
                fence_marker, fence_len = '', 0
                continue
        if not fence_marker:
            yield line_no, line


def _infer_project_anchor_root(target):
    resolved = Path(target).expanduser().resolve()
    mode_info = detect_workspace_mode(resolved)
    if mode_info['upstream_repo_root']:
        return Path(mode_info['upstream_repo_root'])
    base = resolved if resolved.is_dir() else resolved.parent
    stop_roots = {Path.home().resolve(), Path(tempfile.gettempdir()).resolve()}
    for candidate in (base, *base.parents):
        if candidate in stop_roots:
            break
        if (candidate / '.git').exists():
            return candidate
    return base


_FENCED_SHELL_LANGS = frozenset({'bash', 'sh', 'shell', 'zsh', 'powershell', 'pwsh', 'ps1'})


def _strip_shell_comment_line(line):
    out = []
    quote = ''
    idx = 0
    while idx < len(line):
        ch = line[idx]
        if quote:
            if ch == '\\' and quote == '"' and idx + 1 < len(line):
                out.append(line[idx:idx + 2])
                idx += 2
                continue
            if ch == quote:
                quote = ''
            out.append(ch)
            idx += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            out.append(ch)
            idx += 1
            continue
        if ch == '#' and (idx == 0 or line[idx - 1].isspace()):
            break
        out.append(ch)
        idx += 1
    return ''.join(out).rstrip()


def _split_shell_clauses(pairs):
    clauses = []
    cur = []
    for line_no, seg in pairs:
        quote = ''
        buf = []
        idx = 0
        while idx < len(seg):
            ch = seg[idx]
            if quote:
                if ch == '\\' and quote == '"' and idx + 1 < len(seg):
                    buf.append(seg[idx:idx + 2])
                    idx += 2
                    continue
                if ch == quote:
                    quote = ''
                buf.append(ch)
                idx += 1
                continue
            if ch in ('"', "'"):
                quote = ch
                buf.append(ch)
                idx += 1
                continue
            if seg[idx:idx + 2] in ('&&', '||'):
                if ''.join(buf).strip():
                    cur.append((line_no, ''.join(buf)))
                if cur:
                    clauses.append(cur)
                    cur = []
                buf = []
                idx += 2
                continue
            if ch in (';', '|'):
                if ''.join(buf).strip():
                    cur.append((line_no, ''.join(buf)))
                if cur:
                    clauses.append(cur)
                    cur = []
                buf = []
                idx += 1
                continue
            buf.append(ch)
            idx += 1
        if ''.join(buf).strip():
            cur.append((line_no, ''.join(buf)))
    if cur:
        clauses.append(cur)
    return clauses


def _iter_fenced_shell_clauses(rel_path, raw_text):
    if rel_path.lower().endswith('.svg'):
        return
    fence_marker = ''
    fence_len = 0
    fence_lang = ''
    block_lines = []
    for line_no, line in enumerate(raw_text.splitlines(), 1):
        stripped = line.lstrip()
        m_fence = re.match(r'^(`{3,}|~{3,})', stripped)
        if m_fence:
            tok = m_fence.group(1)
            if not fence_marker:
                rest = stripped[len(tok):]
                if tok not in rest:
                    fence_marker, fence_len = tok[0], len(tok)
                    fence_lang = rest.strip().split()[0].lower() if rest.strip() else ''
                    block_lines = []
                    continue
            elif tok[0] == fence_marker and len(tok) >= fence_len and not stripped[len(tok):].strip():
                if fence_lang in _FENCED_SHELL_LANGS and block_lines:
                    current = []
                    for ln, raw_ln in block_lines:
                        cleaned = _strip_shell_comment_line(raw_ln)
                        if not cleaned.strip():
                            if current:
                                yield from _split_shell_clauses(current)
                                current = []
                            continue
                        cont = cleaned.endswith('\\') or (fence_lang in ('powershell', 'pwsh', 'ps1') and cleaned.endswith('`'))
                        seg = cleaned[:-1].rstrip() if cont else cleaned
                        current.append((ln, seg))
                        if not cont:
                            yield from _split_shell_clauses(current)
                            current = []
                    if current:
                        yield from _split_shell_clauses(current)
                fence_marker, fence_len, fence_lang, block_lines = '', 0, '', []
                continue
        if fence_marker:
            block_lines.append((line_no, line))


def _audit_single_doc_text(rel_path, doc_text, anchor, baseline_text='', *, is_upstream_repo=True, mode='software'):
    findings = []
    seen = set()
    is_paper = (mode == 'paper')
    allowed_acronyms = _GROUNDING_GENERIC_ACRONYMS | (_GROUNDING_PAPER_ACRONYMS if is_paper else frozenset())
    if not is_upstream_repo:
        doc_name = Path(rel_path).name.upper()
        if (doc_name in _AGENT_INSTRUCTION_FILENAMES
                or doc_name == 'GEMINI.MD'
                or rel_path.lower() == '.github/copilot-instructions.md'):
            allowed_acronyms = allowed_acronyms | _GROUNDING_AGENT_TOOLCHAIN_ACRONYMS
    baseline_low = baseline_text.lower() if baseline_text else ''
    baseline_words = (
        set(re.findall(r'[a-z0-9]+(?:[._-][a-z0-9]+)*', baseline_low)) | set(re.findall(r'[a-z0-9]+', baseline_low))
    ) if baseline_low else set()
    baseline_flags = set(re.findall(r'(?<![a-z0-9])(--[a-z0-9][a-z0-9_-]*)', baseline_low)) if baseline_low else set()
    baseline_files = {
        m.lower().lstrip('./')
        for m in re.findall(r'\b([A-Za-z0-9_.*-]+(?:/[A-Za-z0-9_.*-]+)*\.(?:py|json|toml|yaml|yml|svg|sh|ps1))\b', baseline_text)
    } if baseline_text else set()
    baseline_files |= {Path(p).name for p in baseline_files}
    baseline_cjk2 = _extract_cjk_2grams(baseline_text) if baseline_text else set()
    baseline_nums = _extract_anchor_numbers(baseline_text) if baseline_text else set()
    baseline_cap_units = (
        _extract_anchor_capacity_units(baseline_text)
        if baseline_text
        else {'kib': set(), 'mib': set(), 'gib': set(), 'bytes': set()}
    )

    def record(line_no, category, token, reason):
        key = (rel_path, line_no, category, token)
        if key not in seen:
            seen.add(key)
            findings.append({
                'file': rel_path,
                'line': line_no,
                'category': category,
                'token': token,
                'reason': reason,
            })

    for line_no, raw_line in _iter_visible_doc_lines(rel_path, doc_text):
        # 保护行内代码跨度中的 $VAR，避免两个代码跨度之间的文本被误识别为行内公式 $...$，同时保留代码标识符供后续枚举锚定
        code_spans = re.findall(r'`([^`\n]+)`', raw_line)
        line_safe_code = re.sub(r'`[^`\n]+`', lambda m: m.group(0).replace('$', '_'), raw_line)
        no_math_prose = re.sub(r'\$\$?[^$\n]+\$\$?', ' ', line_safe_code)
        no_anti_quote = re.sub(r'“[^”\n]{1,60}”', ' ', no_math_prose)

        # 1. 行内代码标识符（CLI 选项与源码/配置文件名）
        for span in code_spans:
            span_clean = span.strip()
            if not span_clean:
                continue
            has_placeholder = '<' in span_clean or '>' in span_clean
            flag_scan_text = re.sub(r'<[^>\n]*>', ' ', span_clean) if has_placeholder else span_clean
            head_source = flag_scan_text.strip()
            if not head_source:
                continue
            head_tok = re.split(r'[\s/\\]+', head_source, maxsplit=1)[0].strip('"\'').lower()
            head_stem = Path(head_tok).stem.lower()
            is_external_cmd = head_tok in _GROUNDING_EXTERNAL_CLIS or head_stem in _GROUNDING_EXTERNAL_CLIS
            if not is_external_cmd:
                for flag in re.findall(r'(?<![A-Za-z0-9])(--[a-z0-9][a-z0-9_-]*)', flag_scan_text.lower()):
                    if flag not in anchor['flags'] and flag not in baseline_flags:
                        record(line_no, 'ungrounded_identifier', flag, '行内代码引用的 CLI 选项未在仓库脚本或配置中声明')
            else:
                # 对仓库脚本及 $HARNESS 变量调用仍严格校验参数
                if any(s in flag_scan_text.lower() for s in _GROUNDING_REPO_SCRIPT_TOKENS):
                    span_unquoted = re.sub(r'"(?:\\.|[^"\\])*"|\x27[^\x27]*\x27', ' ', flag_scan_text)
                    for flag in re.findall(r'(?<![A-Za-z0-9])(--[a-z0-9][a-z0-9_-]*)', span_unquoted.lower()):
                        if flag not in anchor['flags'] and flag not in baseline_flags:
                            record(line_no, 'ungrounded_identifier', flag, '仓库脚本调用参数未在源码 argparse 中声明')
            if not is_external_cmd and not has_placeholder:
                for fn in re.findall(r'\b([A-Za-z0-9_.*-]+(?:/[A-Za-z0-9_.*-]+)*\.(?:py|json|toml|yaml|yml|svg|sh|ps1))\b', span_clean):
                    fn_low = fn.lower().lstrip('./')
                    base_low = Path(fn_low).name
                    if '*' in base_low:
                        continue
                    if (fn_low in anchor['repo_names'] or base_low in anchor['repo_names']
                            or fn_low in baseline_files or base_low in baseline_files
                            or base_low in anchor['words'] or base_low.lstrip('.') in anchor['words']
                            or base_low in baseline_words or base_low.lstrip('.') in baseline_words
                            or any(fnmatch.fnmatchcase(base_low, pat) for pat in anchor['dynamic_file_globs'])):
                        continue
                    record(line_no, 'ungrounded_identifier', fn, '行内代码引用的脚本或配置文件名在仓库与锚点语料中均不存在')

        # 2. 全大写领域缩写词（零领域黑名单：必须存在于锚点语料、仓库文件名或基础计算机协议集合中）
        prose_no_urls = re.sub(r'https?://\S+', ' ', no_anti_quote)
        for acro in re.findall(r'(?<![A-Za-z0-9_])([A-Z][A-Z0-9]{2,})(?![A-Za-z0-9_])', prose_no_urls):
            if (acro in allowed_acronyms
                    or re.fullmatch(r'(?:R\d{1,2}|L\d+|V\d+|\d+M|\d+K|\d+G)', acro)
                    or acro.lower() in anchor['repo_names']
                    or acro.lower() in anchor['words']
                    or acro.lower() in baseline_words):
                continue
            record(line_no, 'ungrounded_acronym', acro, '大写技术缩写在仓库源码、配置与允许锚点中无对应依据')

        # 3. 带容量/比例/阈值单位的定量数字（防止重写时编造死数字或与 fleet_profile.json / 源码常量失步）
        anchor_caps_map = anchor.get('capacity_units') or {}
        for num_m in re.finditer(
            r'(?<![A-Za-z0-9_.-])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(token|tokens|字符|KB|KiB|MB|MiB|GB|GiB|%)',
            prose_no_urls,
            re.I,
        ):
            raw_num, unit = num_m.group(1), num_m.group(2)
            # 跳过区间近似表达（如 200k–260k）以外的精确数字前先归一化
            norm_num = raw_num.replace(',', '')
            unit_low = unit.lower()
            cap_family = (
                'mib' if unit_low in ('mb', 'mib')
                else 'kib' if unit_low in ('kb', 'kib')
                else 'gib' if unit_low in ('gb', 'gib')
                else ''
            )
            if not cap_family:
                if len(norm_num) < 2 and '.' not in norm_num:
                    continue
                if norm_num in anchor['numbers'] or norm_num in baseline_nums:
                    continue
            else:
                ctx_slice = prose_no_urls[max(0, num_m.start() - 24):min(len(prose_no_urls), num_m.end() + 24)]
                strict_cap = (cap_family in ('mib', 'gib')) or bool(_CAPACITY_THRESHOLD_CTX_RE.search(ctx_slice))
                unit_anchor_set = anchor_caps_map.get(cap_family, set())
                unit_base_set = baseline_cap_units.get(cap_family, set())
                anchor_bytes_set = anchor_caps_map.get('bytes', set())
                base_bytes_set = baseline_cap_units.get('bytes', set())
                cand_bytes = _capacity_to_bytes(norm_num, cap_family)
                if is_upstream_repo and 'declared_capacity_bytes' in anchor:
                    before = re.split(r'[。；;，,|\n]', prose_no_urls[:num_m.start()])[-1]
                    subject = _capacity_subject(before)
                    if (subject is None and re.search(r'\bPreToolUse\b\W*$', before, re.I)
                            and re.match(r'[^。；;，,|\d]{0,24}(?:载荷|payload)', prose_no_urls[num_m.end():], re.I)):
                        subject = 'MAX_TOOL_PAYLOAD_BYTES'
                    if subject:
                        if cand_bytes != anchor['declared_capacity_bytes'].get(subject) or cand_bytes is None:
                            record(line_no, 'ungrounded_number', f'{raw_num} {unit}',
                                   f'该容量与对应源码常量 {subject} 的字节数不符或缺少可核验声明')
                        continue
                cap_matched = (
                    norm_num in unit_anchor_set
                    or norm_num in unit_base_set
                    or (cand_bytes is not None and (cand_bytes in anchor_bytes_set or cand_bytes in base_bytes_set))
                )
                if strict_cap:
                    if cap_matched:
                        continue
                else:
                    if len(norm_num) < 2 and '.' not in norm_num:
                        continue
                    if cap_matched or norm_num in anchor['numbers'] or norm_num in baseline_nums:
                        continue
            num_reason = (
                '定量数值未在 fleet_profile.json 或源码常量中找到对应依据'
                if is_upstream_repo
                else '定量数值未在项目源码、数据或配置常量中找到对应依据'
            )
            record(line_no, 'ungrounded_number', f'{raw_num} {unit}', num_reason)

        # 4. 举例与括注并列枚举短语（仅 software 模式启用；paper 模式允许自然学术并列与润色改写）
        if is_paper:
            for leak_m in _PAPER_PROCESS_LEAK_RE.finditer(raw_line):
                record(line_no, 'paper_process_telemetry_leak', leak_m.group(0), '学术文稿残留脚手架内部状态词、单测炫耀语或本机私有绝对路径')
            continue
        clean_prose = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', no_anti_quote)
        enum_clauses = [
            ex_m.group(1)
            for ex_m in re.finditer(r'(?:例如|比如|譬如|涵盖|面向)[:：]?\s*([^。；\n|]{4,160})', clean_prose)
        ] + [
            paren_m.group(1)
            for paren_m in re.finditer(r'（([^（）\n]{6,160})）', clean_prose)
        ]
        for clause in enum_clauses:
            if '、' not in clause:
                continue
            items = [
                seg.strip()
                for seg in re.split(
                    r'[、，,]|(?:\s+(?:与|和|及|或|以及)\s+)|(?:(?<=[\u4e00-\u9fff）\)])(?:与|和|及|或|以及)(?=[\u4e00-\u9fffA-Za-z]))',
                    clause,
                )
                if seg.strip()
            ]
            if len(items) < 2:
                continue
            for item in items:
                ascii_toks = [tok.lower() for tok in re.findall(r'[A-Za-z][A-Za-z0-9_.-]{1,}', item)]
                if any(tok in anchor['words'] or tok in anchor['repo_names'] or tok in baseline_words for tok in ascii_toks):
                    continue
                # 核验括号内并列物理与工程枚举项（如无阻声波、边界层等）具备源码锚点词干依据
                stripped_item = re.sub(r'（[^）]*）|\([^)]*\)|`[^`]*`', ' ', item)
                grams = _extract_cjk_2grams(stripped_item) - _GROUNDING_STOP_CJK2
                if len(grams) >= 2 and not (grams & anchor['cjk2']) and not (grams & baseline_cjk2):
                    record(line_no, 'ungrounded_exemplar', item, '举例或适用范围枚举项在仓库源码、配置与允许锚点中无词干依据')

        # 5. 若提供了改写前基线（如 polish 原稿或 --base-ref），额外拦截改写过程中凭空新增的无依据并列技术名词
        if baseline_text and '、' in clean_prose:
            for part in re.split(r'[、，,。；;|：:]|(?:\s*(?:与|和|及|或|以及)\s*)', clean_prose):
                part = part.strip()
                if len(part) < 4:
                    continue
                ascii_toks = [tok.lower() for tok in re.findall(r'[A-Za-z][A-Za-z0-9_.-]{1,}', part)]
                if any(tok in anchor['words'] or tok in baseline_words for tok in ascii_toks):
                    continue
                stripped_part = re.sub(r'（[^）]*）|\([^)]*\)|`[^`]*`', ' ', part)
                grams = _extract_cjk_2grams(stripped_part) - _GROUNDING_STOP_CJK2
                if len(grams) >= 3 and not (grams & anchor['cjk2']) and not (grams & baseline_cjk2):
                    record(line_no, 'ungrounded_rewrite_addition', part, '润色或重写阶段新增了原稿与仓库锚点均未出现的陌生领域短语')

    for clause in _iter_fenced_shell_clauses(rel_path, doc_text):
        joined_clause = ' '.join(re.sub(r'<[^>\n]*>', ' ', seg) for _, seg in clause)
        if not any(s in joined_clause.lower() for s in _GROUNDING_REPO_SCRIPT_TOKENS):
            continue
        for ln, seg in clause:
            seg_no_ph = re.sub(r'<[^>\n]*>', ' ', seg)
            seg_no_quotes = re.sub(r'"(?:\\.|[^"\\])*"|\x27[^\x27]*\x27', ' ', seg_no_ph)
            for flag in re.findall(r'(?<![A-Za-z0-9])(--[a-z0-9][a-z0-9_-]*)', seg_no_quotes.lower()):
                if flag not in anchor['flags'] and flag not in baseline_flags:
                    record(ln, 'ungrounded_identifier', flag, '代码块内仓库脚本调用参数未在源码或脚本中声明')

    return findings


_HYGIENE_CN_NUMS = {'两': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
_HYGIENE_COUNT_CLAIM_RE = re.compile(
    r'(?<!前)(?<!至少)(?<!最多)(?<!至多)(?<!约)(?<!每)(?<!含)(?<!其中)(?<!第)(?<!共)'
    r'([两二三四五六七八九十]|\b(?:[2-9]|1\d|20)\b)\s*(?:个|类|项|步|条|层|道|种|大)'
    r'(?:[^\n。；，,：:]{0,18})[：:]\s*$'
)
_HYGIENE_TABLE_SEP_RE = re.compile(r'^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$')
_HYGIENE_LIST_ITEM_RE = re.compile(r'^([ \t]*)(?:[-*+]|\d+\.)\s+\S')
_HYGIENE_SLASH_CHAIN_RE = re.compile(
    r'(?<![A-Za-z0-9_./:\\-])([\u4e00-\u9fffA-Za-z0-9_-]{1,20}(?:/[\u4e00-\u9fffA-Za-z0-9_-]{1,20}){3,})(?![A-Za-z0-9_./:-])'
)
_HYGIENE_PRIVATE_SYM_RE = re.compile(r'^_([a-z][a-z0-9_]{2,})$')
_HYGIENE_DUP_EXEMPT_RE = re.compile(
    r'(?:Apache\s*License|Copyright\s+\d{4}|国家留学基金|China\s+Scholarship\s+Council|留金选|python3?\s+-B\s+-X\s+utf8)',
    re.I,
)


def _hygiene_parse_count(tok):
    if tok in _HYGIENE_CN_NUMS:
        return _HYGIENE_CN_NUMS[tok]
    try:
        return int(tok)
    except ValueError:
        return None


def _hygiene_iter_unmasked_lines(doc_text):
    """产出 (line_no, raw_line, in_fence, in_math) 元组，跳过围栏代码块与独立数学公式块。"""
    in_fence = False
    fence_char = ''
    fence_len = 0
    in_math = False
    for idx, raw in enumerate(doc_text.splitlines(), 1):
        s = raw.lstrip()
        m = re.match(r'^(`{3,}|~{3,})(.*)$', s)
        if m:
            ticks, rest = m.group(1), m.group(2)
            if not in_fence:
                if ticks[0] not in rest:
                    in_fence = True
                    fence_char = ticks[0]
                    fence_len = len(ticks)
                yield idx, raw, True, in_math
                continue
            if ticks[0] == fence_char and len(ticks) >= fence_len and not rest.strip():
                in_fence = False
                fence_char = ''
                fence_len = 0
                yield idx, raw, True, in_math
                continue
        if not in_fence and s.strip() == '$$':
            in_math = not in_math
            yield idx, raw, False, True
            continue
        yield idx, raw, in_fence, in_math


def _hygiene_following_block_count(lines_meta, start_pos):
    """检查紧随声明行之后的结构块，若是 Markdown 表格或顶层列表则返回 (kind, count)。"""
    n = len(lines_meta)
    pos = start_pos
    while pos < n:
        _, raw, in_f, in_m = lines_meta[pos]
        if in_f or in_m:
            return None, 0
        if not raw.strip():
            pos += 1
            continue
        break
    if pos >= n:
        return None, 0

    # 1. Markdown 表格：header + separator + data rows
    _, first_raw, in_f, in_m = lines_meta[pos]
    if not in_f and not in_m and '|' in first_raw and pos + 1 < n and _HYGIENE_TABLE_SEP_RE.match(lines_meta[pos + 1][1]):
        rows = 0
        cur = pos + 2
        while cur < n:
            _, rline, rf, rm = lines_meta[cur]
            if rf or rm or not rline.strip() or '|' not in rline:
                break
            rows += 1
            cur += 1
        return ('table', rows) if rows >= 2 else (None, 0)

    # 2. 顶层有序/无序列表：统计相同起始缩进的连续条目
    m0 = _HYGIENE_LIST_ITEM_RE.match(first_raw)
    if m0:
        base_indent = len(m0.group(1).expandtabs(4))
        items = 0
        cur = pos
        while cur < n:
            _, rline, rf, rm = lines_meta[cur]
            if rf or rm:
                # 缩进围栏代码块可属于当前列表项
                cur += 1
                continue
            if not rline.strip():
                # 仅当后续非空行仍是同缩进或更深缩进的列表/续行时继续
                nxt = cur + 1
                while nxt < n and not lines_meta[nxt][1].strip() and not lines_meta[nxt][2]:
                    nxt += 1
                if nxt >= n:
                    break
                nm = _HYGIENE_LIST_ITEM_RE.match(lines_meta[nxt][1])
                nxt_indent = len(lines_meta[nxt][1]) - len(lines_meta[nxt][1].lstrip(' \t'))
                if (nm and len(nm.group(1).expandtabs(4)) == base_indent) or nxt_indent > base_indent:
                    cur += 1
                    continue
                break
            if rline.lstrip().startswith('#') or rline.lstrip().startswith('---'):
                break
            lm = _HYGIENE_LIST_ITEM_RE.match(rline)
            if lm:
                cur_indent = len(lm.group(1).expandtabs(4))
                if cur_indent == base_indent:
                    items += 1
                elif cur_indent < base_indent:
                    break
            else:
                cur_indent = len(rline) - len(rline.lstrip(' \t'))
                if cur_indent <= base_indent:
                    break
            cur += 1
        return ('list', items) if items >= 2 else (None, 0)
    return None, 0


_HYGIENE_MD_IMG_RE = re.compile(r'!\[[^\]]*\]\(((?:[^()\r\n]|\([^()\r\n]*\))+)\)')
_HYGIENE_TEX_IMG_RE = re.compile(r'\\includegraphics(?:\[[^\]]*\])?\{([^}\r\n]+)\}')
_HYGIENE_RST_IMG_RE = re.compile(r'^\s*\.\.\s+(?:image|figure)::\s+(\S+)')
_HYGIENE_TEX_GRAPHICSPATH_RE = re.compile(r'\\graphicspath\{((?:\s*\{[^}]+\}\s*)+)\}')
_HYGIENE_TEX_NEWTHEOREM_RE = re.compile(
    r'\\newtheorem\*?\{([A-Za-z0-9_*-]+)\}(?:\[[^\]]*\])?\{([^}]*)\}'
)
_HYGIENE_CLAIM_TITLE_RE = re.compile(
    r'(?:\b(?:theorem|proposition|lemma|corollary|claim)\b|定理|命题|引理|推论)',
    re.I,
)
_HYGIENE_TEX_PROOF_RE = re.compile(
    r'\\begin\{proof\*?\}|\\(?:input|include)\{[^}]*proof[^}]*\}|\\(?:sub)*section\*?\{[^}]*(?:proof|证明)[^}]*\}',
    re.I,
)
_HYGIENE_MD_CLAIM_RE = re.compile(
    r'^(?:#{1,6}\s+|\*{2}|__)(?:Theorem|Proposition|Lemma|Corollary|定理|命题|引理|推论)\s*(?:\d+(?:\.\d+)*|[IVX]+)\b',
    re.I,
)
_HYGIENE_MD_PROOF_RE = re.compile(
    r'^(?:(?:#{1,6}\s+|\*{2}|__|_|\*)\s*(?:Proof|证明|证明要点|Proof\s+Sketch)\b|\\begin\{proof\*?\})',
    re.I,
)
_HYGIENE_RST_CLAIM_HEADING_RE = re.compile(
    r'^(?:Theorem|Proposition|Lemma|Corollary|定理|命题|引理|推论)\s*(?:\d+(?:\.\d+)*|[IVX]+)\b',
    re.I,
)
_HYGIENE_RST_CLAIM_DIRECTIVE_RE = re.compile(
    r'^\s*\.\.\s+(?:theorem|proposition|lemma|corollary)::',
    re.I,
)
_HYGIENE_RST_PROOF_RE = re.compile(
    r'^(?:\s*\.\.\s+proof::|\s*(?:\*{2}|__)?(?:Proof|证明|证明要点|Proof\s+Sketch)(?:\*{2}|__)?\s*[:：.]?\s*$)',
    re.I,
)
_HYGIENE_RST_UNDERLINE_RE = re.compile(r'^([=\-~^"\'`:#*+])\1{2,}\s*$')
_HYGIENE_PROOF_DEFERRED_RE = re.compile(
    r'(?:proofs?\s+(?:are|appear|deferred|omitted|provided|located)\s+in\s+(?:the\s+)?(?:supplementary|online\s+supplement|companion)'
    r'|证明(?:详见|载于|附于)(?:外部|补充材料|配套附录|独立附录))',
    re.I,
)
_HYGIENE_OUTLINE_TITLE_RE = re.compile(
    r'(?:\b(?:outline|index|toc|table\s+of\s+contents|roadmap|summary|map)\b|目录|大纲|提纲|总纲|索引|路线图)',
    re.I,
)
_TEX_IMAGE_AUTO_EXTS = ('', '.pdf', '.png', '.jpg', '.jpeg', '.eps', '.svg')


def _iter_tex_active_lines(doc_text):
    """剥离 LaTeX 注释并跳过 verbatim/lstlisting/minted/comment 环境，产出 (line_no, active_line)。"""
    skip_env = ''
    for line_no, raw_line in enumerate(doc_text.splitlines(), 1):
        line = _strip_tex_comment(raw_line)
        if skip_env:
            m_end = re.search(rf'\\end\{{{re.escape(skip_env)}\}}', line)
            if not m_end:
                continue
            skip_env = ''
            line = line[m_end.end():]
        m_begin = re.search(r'\\begin\{(verbatim\*?|lstlisting|minted|comment)\}', line)
        if m_begin:
            env_name = m_begin.group(1)
            m_end = re.search(rf'\\end\{{{re.escape(env_name)}\}}', line[m_begin.end():])
            if m_end:
                line = line[:m_begin.start()] + ' ' + line[m_begin.end() + m_end.end():]
            else:
                line = line[:m_begin.start()]
                skip_env = env_name
        if line.strip():
            yield line_no, line


def _hygiene_clean_local_media_target(raw_target):
    target = str(raw_target or '').strip()
    if not target:
        return ''
    if target.startswith('<') and '>' in target:
        target = target[1:target.index('>')].strip()
    else:
        target = re.split(r'\s+(?=["\'])', target, maxsplit=1)[0].strip()
    target = target.split('#', 1)[0].split('?', 1)[0].strip()
    if not target:
        return ''
    low = target.lower()
    if low.startswith(('http://', 'https://', 'data:', 'mailto:', 'ftp://', 'file://', '//')):
        return ''
    if any(ch in target for ch in ('<', '>', '{', '}', '*', '$', '\\', '#')):
        return ''
    if target.startswith('/') or re.match(r'^[A-Za-z]:[/\\]', target):
        return ''
    return target


def _hygiene_audit_local_media_refs(rel_path, doc_text, fpath, root_dir, record):
    """跨格式校验 Markdown / LaTeX / reST 的本地相对图表或媒体引用是否真实存在。"""
    if fpath is None:
        return
    base_dir = Path(fpath).parent
    ext = Path(rel_path).suffix.lower()

    def exists_local(rel_target, *, allow_tex_auto_ext=False, search_dirs=(base_dir,)):
        exts = _TEX_IMAGE_AUTO_EXTS if (allow_tex_auto_ext and not Path(rel_target).suffix) else ('',)
        for parent in search_dirs:
            for suffix in exts:
                cand = parent / f'{rel_target}{suffix}'
                if cand.is_file():
                    return True
        return False

    if ext == '.tex':
        active_lines = list(_iter_tex_active_lines(doc_text))
        gpaths = []
        for _, line in active_lines:
            for gm in _HYGIENE_TEX_GRAPHICSPATH_RE.finditer(line):
                for sub in re.findall(r'\{([^}]+)\}', gm.group(1)):
                    sub_clean = sub.strip()
                    if sub_clean and not sub_clean.startswith('/'):
                        gpaths.append(base_dir / sub_clean)
        tex_dirs = [base_dir, *gpaths]
        if root_dir is not None and Path(root_dir).resolve() != base_dir.resolve():
            tex_dirs.append(Path(root_dir).resolve())
        for line_no, line in active_lines:
            for m in _HYGIENE_TEX_IMG_RE.finditer(line):
                target = _hygiene_clean_local_media_target(m.group(1))
                if target and not exists_local(target, allow_tex_auto_ext=True, search_dirs=tex_dirs):
                    record(
                        rel_path, line_no, 'broken_local_media_ref', target,
                        '本地图表或媒体相对引用指向的文件不存在，请核对路径或补齐对应图件',
                    )
        return

    if ext == '.rst':
        for line_no, raw_line in enumerate(doc_text.splitlines(), 1):
            m = _HYGIENE_RST_IMG_RE.match(raw_line)
            if not m:
                continue
            target = _hygiene_clean_local_media_target(m.group(1))
            if target and not exists_local(target, search_dirs=(base_dir,)):
                record(
                    rel_path, line_no, 'broken_local_media_ref', target,
                    '本地图表或媒体相对引用指向的文件不存在，请核对路径或补齐对应图件',
                )
        return

    for line_no, raw_line, in_fence, in_math in _hygiene_iter_unmasked_lines(doc_text):
        if in_fence or in_math:
            continue
        cleaned = re.sub(r'<!--.*?-->', ' ', raw_line)
        cleaned = re.sub(r'`[^`\r\n]*`', ' ', cleaned)
        for m in _HYGIENE_MD_IMG_RE.finditer(cleaned):
            target = _hygiene_clean_local_media_target(m.group(1))
            if target and not exists_local(target, search_dirs=(base_dir,)):
                record(
                    rel_path, line_no, 'broken_local_media_ref', target,
                    '本地图表或媒体相对引用指向的文件不存在，请核对路径或补齐对应图件',
                )


def _hygiene_audit_theorem_shells(rel_path, doc_text, record):
    """跨格式检测正式文稿中声明多条定理/命题但全文缺失证明段落的空壳问题。"""
    ext = Path(rel_path).suffix.lower()
    if ext not in ('.tex', '.md', '.rst'):
        return
    if _HYGIENE_OUTLINE_TITLE_RE.search(Path(rel_path).stem):
        return
    if ext == '.tex':
        active_lines = list(_iter_tex_active_lines(doc_text))
        title_m = re.search(r'\\title(?:\[[^\]]*\])?\{([^}]*)\}', '\n'.join(ln for _, ln in active_lines))
        if title_m and _HYGIENE_OUTLINE_TITLE_RE.search(title_m.group(1)):
            return
        claim_envs = {'theorem', 'proposition', 'lemma', 'corollary'}
        for _, line in active_lines:
            for nm in _HYGIENE_TEX_NEWTHEOREM_RE.finditer(line):
                if _HYGIENE_CLAIM_TITLE_RE.search(nm.group(2)):
                    claim_envs.add(nm.group(1).rstrip('*'))
        claim_pat = re.compile(
            r'\\begin\{(?:' + '|'.join(re.escape(e) for e in sorted(claim_envs)) + r')\*?\}'
        )
        claims = 0
        proofs = 0
        first_claim_line = 0
        deferred = False
        for line_no, line in active_lines:
            c_hits = claim_pat.findall(line)
            if c_hits:
                if not first_claim_line:
                    first_claim_line = line_no
                claims += len(c_hits)
            if _HYGIENE_TEX_PROOF_RE.search(line):
                proofs += 1
            if _HYGIENE_PROOF_DEFERRED_RE.search(line):
                deferred = True
        # 额外检测单条空壳定理或空证明块（仅含 \label/\index 或残留 TODO/sorry/admit）
        clean_active_lines = [txt for _, txt in active_lines]
        active_line_nos = [ln for ln, _ in active_lines]
        clean_joined = '\n'.join(clean_active_lines)
        line_offsets = []
        running_off = 0
        for txt_ln in clean_active_lines:
            line_offsets.append(running_off)
            running_off += len(txt_ln) + 1
        env_union = '|'.join(re.escape(e) for e in sorted(claim_envs | {'proof'}))
        block_pat = re.compile(rf'\\begin\{{({env_union})\*?\}}([\s\S]*?)\\end\{{\1\*?\}}')
        for bm in block_pat.finditer(clean_joined):
            off_idx = max(0, bisect.bisect_right(line_offsets, bm.start()) - 1)
            b_line = active_line_nos[off_idx] if active_line_nos else 1
            b_env = bm.group(1)
            b_body = bm.group(2)
            b_body = re.sub(r'^\s*\[[^\]]*\]', '', b_body)
            b_body = re.sub(r'\\(?:label|index|qedhere)\s*\{[^}]*\}', ' ', b_body)
            if not b_body.strip():
                record(
                    rel_path, b_line, 'empty_formal_environment',
                    f'\\begin{{{b_env}}}...\\end{{{b_env}}}',
                    f'LaTeX {b_env} 环境内部无任何实质数学正文',
                )
            elif re.search(r'\b(?:TODO|FIXME|sorry|admit)\b', b_body):
                record(
                    rel_path, b_line, 'unfinished_proof_placeholder',
                    b_env,
                    f'LaTeX {b_env} 环境内部残留未完成占位符 (TODO/sorry/admit)',
                )
        if claims >= 2 and proofs == 0 and not deferred:
            record(
                rel_path, first_claim_line or 1, 'unproved_theorem_shell',
                f'{claims} formal claims, 0 proofs',
                '正式文稿声明了多条定理或命题但全文缺失证明段落，请补齐完整证明或显式指向外部证明附录',
            )
        return

    if ext == '.rst':
        raw_lines = doc_text.splitlines()
        for idx, raw_line in enumerate(raw_lines[:15]):
            s = raw_line.strip()
            if s and idx + 1 < len(raw_lines) and _HYGIENE_RST_UNDERLINE_RE.match(raw_lines[idx + 1].strip()):
                if _HYGIENE_OUTLINE_TITLE_RE.search(s):
                    return
                break
        claims = 0
        proofs = 0
        first_claim_line = 0
        deferred = False
        for idx, raw_line in enumerate(raw_lines):
            line_no = idx + 1
            s = raw_line.strip()
            if not s:
                continue
            has_underline = (idx + 1 < len(raw_lines) and bool(_HYGIENE_RST_UNDERLINE_RE.match(raw_lines[idx + 1].strip())))
            if _HYGIENE_RST_CLAIM_DIRECTIVE_RE.match(raw_line) or (has_underline and _HYGIENE_RST_CLAIM_HEADING_RE.match(s)) or _HYGIENE_MD_CLAIM_RE.match(s):
                if not first_claim_line:
                    first_claim_line = line_no
                claims += 1
            if _HYGIENE_RST_PROOF_RE.match(raw_line) or _HYGIENE_MD_PROOF_RE.match(s):
                proofs += 1
            if _HYGIENE_PROOF_DEFERRED_RE.search(s):
                deferred = True
        if claims >= 2 and proofs == 0 and not deferred:
            record(
                rel_path, first_claim_line or 1, 'unproved_theorem_shell',
                f'{claims} formal claims, 0 proofs',
                '正式文稿声明了多条定理或命题但全文缺失证明段落，请补齐完整证明或显式指向外部证明附录',
            )
        return

    lines_meta = list(_hygiene_iter_unmasked_lines(doc_text))
    for _, raw_line, in_f, in_m in lines_meta[:15]:
        if in_f or in_m:
            continue
        s = raw_line.strip()
        if s.startswith('# ') and _HYGIENE_OUTLINE_TITLE_RE.search(s):
            return
    claims = 0
    proofs = 0
    first_claim_line = 0
    deferred = False
    for line_no, raw_line, in_f, in_m in lines_meta:
        if in_f or in_m:
            continue
        s = raw_line.strip()
        if not s:
            continue
        s_box = re.sub(r'^(?:>\s*)+', '', s).strip()
        if _HYGIENE_MD_CLAIM_RE.match(s_box):
            if not first_claim_line:
                first_claim_line = line_no
            claims += 1
        if _HYGIENE_MD_PROOF_RE.match(s_box):
            proofs += 1
        if _HYGIENE_PROOF_DEFERRED_RE.search(s_box):
            deferred = True
    if claims >= 2 and proofs == 0 and not deferred:
        record(
            rel_path, first_claim_line or 1, 'unproved_theorem_shell',
            f'{claims} formal claims, 0 proofs',
            '正式文稿声明了多条定理或命题但全文缺失证明段落，请补齐完整证明或显式指向外部证明附录',
        )


def _audit_svg_hygiene(rel_path, raw_text, record):
    """对 SVG 可见文本与基础几何（单源 upstream_audit.audit_svg_geometry + 连续斜杠串）做机械卫生校验。"""
    for line_no, plain in _iter_visible_doc_lines(rel_path, raw_text):
        for sm in _HYGIENE_SLASH_CHAIN_RE.finditer(plain):
            tok = sm.group(1)
            if re.search(r'[\u4e00-\u9fff]', tok):
                record(
                    rel_path, line_no, 'slash_chain', tok,
                    'SVG 可见文本存在四段及以上连续斜杠术语串，建议改写为自然工程表述',
                )
    for item in audit_svg_geometry(rel_path, raw_text):
        record(item['file'], item['line'], item['category'], item['token'], item['reason'])


def _audit_docs_hygiene(
    doc_entries,
    *,
    root_dir=None,
    file_paths=None,
    landing_max_bytes=18000,
    max_cjk_sentence_chars=220,
    max_ascii_sentence_chars=480,
    max_sentence_semicolons=4,
    dup_min_chars=36,
    dup_min_files=3,
    landing_max_inline_codes=8,
):
    """通用零黑名单文档卫生校验：跨格式图件引用与证明完整度、计数一致、补丁长句、跨文档复读与入口清晰度。"""
    findings = []
    seen = set()

    def record(rel_path, line_no, category, token, reason):
        key = (rel_path, line_no, category, str(token)[:80])
        if key in seen:
            return
        seen.add(key)
        findings.append({
            'file': rel_path,
            'line': line_no,
            'category': category,
            'token': str(token)[:120],
            'reason': reason,
        })

    dup_index = {}  # norm_clause -> list[(rel_path, line_no, raw_clause)]
    path_lookup = dict(file_paths or {})

    for rel_path, doc_text in doc_entries:
        ext = Path(rel_path).suffix.lower()
        if ext == '.svg':
            _audit_svg_hygiene(rel_path, doc_text, record)
            continue
        if ext not in ('.md', '.tex', '.rst'):
            continue
        is_changelog = Path(rel_path).name.upper() == 'CHANGELOG.MD'
        is_agent_prompt = '/agents/' in f'/{rel_path}'
        is_landing = rel_path == 'README.md'

        # 0. 跨格式（Markdown / LaTeX / reST）通用交付卫生：本地图件链接与定理空壳检测
        if not is_changelog and not is_agent_prompt:
            _hygiene_audit_local_media_refs(rel_path, doc_text, path_lookup.get(rel_path), root_dir, record)
            if not is_landing:
                _hygiene_audit_theorem_shells(rel_path, doc_text, record)

        if ext != '.md':
            continue

        # 1. T0 入口文档体积预算
        if is_landing:
            utf8_size = len(doc_text.encode('utf-8'))
            if utf8_size > landing_max_bytes:
                record(
                    rel_path, 1, 'landing_size_budget',
                    f'{utf8_size} B > {landing_max_bytes} B',
                    '根目录 README.md 超过入口页精简预算，建议将底层架构或维护细节下沉到 docs/ 子文档',
                )

        if is_changelog:
            continue

        lines_meta = list(_hygiene_iter_unmasked_lines(doc_text))
        for idx, (line_no, raw_line, in_fence, in_math) in enumerate(lines_meta):
            if in_fence or in_math:
                continue
            stripped = raw_line.strip()
            if not stripped or stripped.startswith('<!--') or stripped.startswith('>'):
                continue

            is_heading = stripped.startswith('#')
            is_table = stripped.startswith('|') or bool(_HYGIENE_TABLE_SEP_RE.match(stripped))

            # 2a. 上游配置仓专属：核对文档中 _harness/ 子模块计数声明与磁盘实际非 __init__.py 模块数一致
            if not is_heading:
                m_submod = re.search(r'(?:`_harness/`\s*|见上表\s*)(\d+)\s*个(?:内部)?子模块', stripped)
                if m_submod:
                    harness_pkg_dir = (Path(root_dir) / 'template' / 'user-guard' / 'skills' / 'cae-harness' / 'scripts' / '_harness') if root_dir else None
                    if harness_pkg_dir is not None and harness_pkg_dir.is_dir() and rel_path != 'CHANGELOG.md':
                        actual_submods = sum(
                            1 for p in harness_pkg_dir.glob('*.py')
                            if p.is_file() and p.name not in ('__init__.py', 'uguard_core.py')
                        )
                        decl_submods = int(m_submod.group(1))
                        if actual_submods >= 5 and decl_submods != actual_submods:
                            record(
                                rel_path, line_no, 'count_structure_mismatch',
                                f'{m_submod.group(0)} ({decl_submods} != {actual_submods})',
                                f'文档声明 _harness/ 含 {decl_submods} 个子模块，但源码目录实际为 {actual_submods} 个非 __init__.py 子模块',
                            )

            # 2. 计数声明与紧邻表格/列表行数一致性
            if not is_heading and not is_table:
                no_code = re.sub(r'`[^`\r\n]*`', ' ', stripped)
                no_quotes = re.sub(r'“[^”\n]*”|"[^"\n]*"', ' ', no_code)
                cm = _HYGIENE_COUNT_CLAIM_RE.search(no_quotes)
                if cm:
                    declared = _hygiene_parse_count(cm.group(1))
                    kind, actual = _hygiene_following_block_count(lines_meta, idx + 1)
                    if declared is not None and kind and actual >= 2 and actual != declared:
                        label = '表格数据行' if kind == 'table' else '顶层列表项'
                        record(
                            rel_path, line_no, 'count_structure_mismatch',
                            f'{cm.group(0).strip()} ({declared} != {actual})',
                            f'引导句声明 {declared} 项，但紧随其后的{label}为 {actual} 项，存在补丁残留计数失步',
                        )

            # 3. 散文补丁超长句与连续斜杠术语串
            if not is_heading and not is_table:
                prose = re.sub(r'!\[[^\]]*\]\([^)]+\)', ' ', stripped)
                prose = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', prose)
                prose = re.sub(r'https?://\S+', ' ', prose)
                prose_no_code = re.sub(r'`[^`\r\n]*`', ' ', prose)
                # 连续 4 段以上含中文斜杠术语串
                for sm in _HYGIENE_SLASH_CHAIN_RE.finditer(prose_no_code):
                    tok = sm.group(1)
                    if re.search(r'[\u4e00-\u9fff]', tok):
                        record(
                            rel_path, line_no, 'slash_chain', tok,
                            '散文存在四段及以上连续斜杠术语串，建议改写为自然工程表述',
                        )
                # 补丁沉积超长单句 / 多重分号串烧
                prose_clean = re.sub(r'\*\*|__|`', '', prose)
                for sent in re.split(r'[。！？]+|(?<=\.)\s+(?=[A-Z])', prose_clean):
                    seg = sent.strip()
                    if not seg:
                        continue
                    has_cjk = bool(re.search(r'[\u4e00-\u9fff]', seg))
                    limit = max_cjk_sentence_chars if has_cjk else max_ascii_sentence_chars
                    semi_count = seg.count('；') + seg.count(';')
                    if len(seg) > limit or semi_count >= max_sentence_semicolons:
                        record(
                            rel_path, line_no, 'runon_patch_sentence',
                            f'{seg[:48]}... ({len(seg)} chars, {semi_count} semicolons)',
                            '单句过长或堆叠过多分号补丁，建议拆分为清晰的短句或独立条目',
                        )

            # 4. T0 入口页防内部私有符号与高密度反引号行话
            if is_landing:
                code_spans = [sp.strip() for sp in re.findall(r'`([^`\r\n]+)`', stripped) if sp.strip()]
                for sp in code_spans:
                    if not (sp.startswith('__') and sp.endswith('__')) and _HYGIENE_PRIVATE_SYM_RE.match(sp):
                        record(
                            rel_path, line_no, 'landing_private_symbol', sp,
                            '根目录 README.md 不应直接暴露内部下划线私有符号，建议下沉至架构参考文档',
                        )
                if not is_heading and not is_table:
                    uniq_codes = set(code_spans)
                    if len(uniq_codes) >= landing_max_inline_codes:
                        record(
                            rel_path, line_no, 'landing_jargon_density',
                            f'{len(uniq_codes)} inline code tokens',
                            '根目录 README.md 单段散文堆砌过多行内代码标识符，建议改用自然工程语言并把细节链接到子文档',
                        )

            # 5. 收集跨文档逐字复读候选子句（跳过镜像代理模板与纯标题/表头）
            if not is_agent_prompt and not is_heading and not _HYGIENE_TABLE_SEP_RE.match(stripped):
                clean_dup = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', stripped)
                clean_dup = re.sub(r'https?://\S+', ' ', clean_dup)
                for clause in re.split(r'[。；！？\n|（）]+', clean_dup):
                    raw_c = clause.strip()
                    if not raw_c or _HYGIENE_DUP_EXEMPT_RE.search(raw_c):
                        continue
                    norm_c = re.sub(r'[\s`*_~“”"\'()【】\[\]、，,：:·\-—]+', '', raw_c)
                    if len(norm_c) < dup_min_chars:
                        continue
                    if len(re.findall(r'[\u4e00-\u9fff]', norm_c)) < 16:
                        continue
                    # 按固定窗口取归一化切片，既能抓整句复读也能抓换个前缀的细则粘贴
                    win = dup_min_chars
                    stride = max(6, win // 4)
                    offsets = list(range(0, max(1, len(norm_c) - win + 1), stride))
                    tail_off = len(norm_c) - win
                    if tail_off > 0 and tail_off not in offsets:
                        offsets.append(tail_off)
                    for off in offsets:
                        shingle = norm_c[off : off + win]
                        if len(re.findall(r'[\u4e00-\u9fff]', shingle)) >= 16:
                            dup_index.setdefault(shingle, []).append((rel_path, line_no, raw_c))

    # 每个文档至多针对同一行报告一次跨文档复读（避免相邻切片重复刷屏）
    reported_dup_lines = set()
    for shingle, occs in dup_index.items():
        distinct_files = sorted({r for r, _, _ in occs})
        if len(distinct_files) >= dup_min_files:
            file_list = ', '.join(distinct_files[:4]) + ('...' if len(distinct_files) > 4 else '')
            for rel_path, line_no, raw_c in occs:
                if (rel_path, line_no) in reported_dup_lines:
                    continue
                reported_dup_lines.add((rel_path, line_no))
                record(
                    rel_path, line_no, 'cross_doc_duplication',
                    f'{shingle[:44]} ({len(distinct_files)} files)',
                    f'相同长技术细则在 {len(distinct_files)} 份文档中重复粘贴（{file_list}），建议单点维护并改用交叉链接',
                )

    return findings


_GENERAL_METADATA_STEMS = frozenset({'license', 'notice', 'copying', 'contributors'})
_GENERAL_METADATA_EXTS = frozenset({'.md', '.rst', '.txt'})


def _is_general_project_metadata(name):
    low = name.lower()
    if low == 'news.md':
        return True
    if '.' not in low:
        return low in _GENERAL_METADATA_STEMS
    stem, _, ext = low.partition('.')
    if '.' in ext:
        return False
    dot_ext = f'.{ext}'
    return dot_ext in _GENERAL_METADATA_EXTS and (stem in _GENERAL_METADATA_STEMS or stem == 'changelog')


def _git_changed_svg_paths(git_toplevel, verified_commit, git_env):
    fold = os.name == 'nt' or git_toplevel.as_posix().startswith('/mnt/')
    changed = set()
    for args in (
        ['diff', '--name-only', '-z', '--no-ext-diff', '--no-renames', '--diff-filter=AMT', verified_commit, '--'],
        ['ls-files', '--others', '--exclude-standard', '-z', '--'],
    ):
        try:
            proc = subprocess.run(
                ['git', '--no-optional-locks', '-C', str(git_toplevel), *args],
                env=git_env, capture_output=True, check=True, timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise HarnessError(f'无法读取相对 Git 基线 {verified_commit} 的 SVG 变更集: {exc}') from exc
        for name in proc.stdout.split(b'\0'):
            if not name.lower().endswith(b'.svg'):
                continue
            rel_svg = posixpath.normpath(os.fsdecode(name).replace('\\', '/')).lstrip('./')
            if not rel_svg or rel_svg == '.' or _is_link(git_toplevel / rel_svg):
                continue
            changed.add(rel_svg.casefold() if fold else rel_svg)
    return changed


_CONSERVATION_DEFAULT_THEOREM_ENVS = frozenset({
    'theorem', 'lemma', 'proposition', 'corollary', 'assumption',
    'axiom', 'definition', 'conjecture', 'claim', 'hypothesis',
})
_NEWTHEOREM_DECL_RE = re.compile(r'\\newtheorem\*?\s*\{\s*([A-Za-z][A-Za-z0-9_*]*)\s*\}')
_TEX_STRIP_CMD_RE = re.compile(
    r'\\(?:label|ref|eqref|[Cc]ref|pageref|autoref|cite[A-Za-z*]*|includegraphics|usepackage|'
    r'bibliographystyle|bibliography|hspace\*?|vspace\*?|'
    r'(?P<two_args>rule|resizebox\*?|setcounter|addtocounter|setlength|addtolength))(?![A-Za-z@])'
    r'|\\begin[ \t\n]*\{[ \t\n]*(?P<layout_env>tabular\*?|tabularx|minipage)[ \t\n]*\}'
)
_TEX_LAYOUT_LEN_RE = re.compile(
    r'(?P<layout>\\\\\*?[ \t\n]*\[[ \t\n]*|\\(?:hskip|vskip|kern)[ \t\n]*|'
    r'\\(?:textwidth|linewidth|columnwidth|paperwidth|paperheight|baselineskip)[ \t\n]*=?[ \t\n]*)?'
    r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)[ \t\n]*(?P<true>true[ \t\n]*)?'
    r'(?P<unit>pt|bp|mm|cm|in|dd|cc|sp|em|ex|mu|\\(?:textwidth|linewidth|columnwidth|paperwidth|paperheight|baselineskip))\b'
)
_TEX_TABULAR_REPEAT_RE = re.compile(r'\*\{\s*\d+\s*\}')
_SCALAR_UNITS = {
    'Pa': ('Pa', '1'), 'kPa': ('Pa', '1000'), 'MPa': ('Pa', '1e6'), 'GPa': ('Pa', '1e9'),
    'mPa': ('Pa', '.001'), 'J': ('J', '1'), 'kJ': ('J', '1000'), 'MJ': ('J', '1e6'),
    'K': ('K', '1'), 'kg': ('kg', '1'), 'g': ('kg', '.001'), 'N': ('N', '1'),
    'kN': ('N', '1000'), 's': ('s', '1'), 'ms': ('s', '.001'), 'W': ('W', '1'),
}
_SCALAR_UNIT_PATTERN = r'(?:' + '|'.join([*_SCALAR_UNITS, 'mm', 'cm', 'in', 'm']) + ')'
_LENGTH_TO_MM = {'mm': Decimal('1'), 'cm': Decimal('10'), 'm': Decimal('1000'), 'in': Decimal('25.4')}
_UNIT_GAP = r'(?:[ \t\n~]|\\[,;: ])*'
_UNIT_POWER = r'(?:\^\{[+-]?\d+\}|\^[+-]?\d+|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)'
_UNIT_ATOM = r'(?:\\(?:mathrm|text)\{[A-Za-zµ]+\}|[A-Za-zµ]+)'
_UNIT_COMPOUND_PART = (
    rf'(?:{_UNIT_GAP}{_UNIT_POWER}|{_UNIT_GAP}(?:[/·⋅*]|\\cdot\b|\\times\b){_UNIT_GAP}{_UNIT_ATOM}'
    rf'|(?:[ \t~]|\\[,;: ])+{_UNIT_ATOM}{_UNIT_POWER})'
)
_SCALAR_SUFFIX_RE = re.compile(
    rf'(?P<spacing>{_UNIT_GAP})(?:(?P<delimiter>\$\$?|\\[()\[\]]){_UNIT_GAP})?'
    rf'(?:\\(?:mathrm|text)\{{(?P<upright>{_SCALAR_UNIT_PATTERN})(?P<compound>{_UNIT_COMPOUND_PART}*)\}}'
    rf'|(?P<plain>{_SCALAR_UNIT_PATTERN})(?![A-Za-z0-9_]))'
)
_COMPOUND_UNIT_RE = re.compile(rf'{_UNIT_COMPOUND_PART}+')
_SCI_CONSERVATION_NUM_RE = re.compile(
    r'(?<![A-Za-z0-9_\\])(?:'
    r'(?P<t_m>[+-]?(?:\d+\.\d+|\d+|\.\d+))\s*(?:\\times|\\cdot)\s*10\s*\^\s*(?:\{\s*(?P<t_e1>[+-]?\d+)\s*\}|(?P<t_e2>[+-]?\d))'
    rf'|(?:(?P<sci>[+-]?(?:\d+\.\d+|\d+|\.\d+)[eE][+-]?\d+)|(?P<num>[+-]?(?:\d+\.\d+|\.\d+|\d+)))'
    rf'(?:(?![A-Za-z0-9_])|(?={_SCALAR_UNIT_PATTERN}(?![A-Za-z0-9_])))'
    r')'
)
_TEX_MATH_SPAN_RE = re.compile(
    r'(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|(?<!\\)\$[^$]+?(?<!\\)\$|'
    r'\\begin\{(?:equation|align|gather|multline|eqnarray)\*?\}[\s\S]*?\\end\{(?:equation|align|gather|multline|eqnarray)\*?\})'
)

# 仅识别定理正文中的显式量词短语；不从一般叙述推断隐含前提。
_THEOREM_QUANTIFIER_RE = re.compile(
    r'(?P<not_exists>\bthere\s+(?:does\s+not\s+exist|(?:is|are|exists?)\s+no)\b|不存在)'
    r'|(?P<not_all>\bnot\s+(?:for\s+)?(?:all|every|each|any)\b|(?:并非|不是)(?:对(?:于)?)?(?:所有|任意|任何|每一?个))'
    r'|(?P<almost_all>\b(?:for\s+)?almost\s+(?:all|every|everywhere)\b|几乎(?:处处|所有|每一?个))'
    r'|(?P<unique>\bthere\s+(?:exists?|is)\s+(?:a\s+unique|exactly\s+one)\b|存在(?:且仅存在|唯一)(?:一个)?)'
    r'|(?P<forall>\bfor\s+(?:every|all|each|any)\b|(?:对(?:于)?\s*)?(?:每一?个|任意(?:一个)?|任何(?:一个)?|任一|所有))'
    r'|(?P<exists>\b(?:there\s+exists?(?:\s+(?:some|at\s+least\s+one))?|'
    r'there\s+(?:is|are)\s+(?:at\s+least\s+one|some|an?)|for\s+some|(?:for\s+)?at\s+least\s+one)\b'
    r'|(?:至少(?:存在|有)?一[个种条组项]?|存在(?:至少)?(?:一[个种条组项])?))'
    r'|(?P<bare>(?<![A-Za-z\\])(?:every|all|each|any|some)\b)', re.I,
)
_THEOREM_BINDER_RE = re.compile(r'\s*([a-zA-Zα-ωΑ-Ω](?:_[a-zA-Z0-9]+)?)(?![a-zA-Z0-9_])')


def _theorem_text_signature(inner):
    # split 保留数学片段。其序号区分量词绑定在不同公式之前的情况。
    parts = _TEX_MATH_SPAN_RE.split(inner)
    math_spans = [re.sub(r'\s+', '', s) for s in parts[1::2]]
    quantifiers = []
    for i in range(0, len(parts), 2):
        prose = parts[i]

        def replace(m):
            kind = m.lastgroup
            bound = _THEOREM_BINDER_RE.match(prose, m.end())
            name = bound[1] if bound else ''
            if kind == 'exists' and name.lower() == 'a':
                tail = prose[bound.end():].strip()
                if (not tail and i + 1 < len(parts)) or re.match(r'(?!(?:in|such|for|with)\b)[a-zA-Z]{2}', tail):
                    name = ''  # there exists a vector / a $v$ 中的 a 是冠词
            if kind == 'bare':
                adjacent_math = i + 1 < len(parts) and not prose[m.end():].strip()
                if not name and not adjacent_math:
                    return m[0]
                kind = 'exists' if m[0].lower() == 'some' else 'forall'
            quantifiers.append((kind, i // 2, name))
            return f'[{kind}]'

        parts[i] = _THEOREM_QUANTIFIER_RE.sub(replace, prose)
    signature = '|'.join(math_spans) if math_spans else re.sub(r'\s+', ' ', parts[0]).strip()
    return signature, quantifiers


def _strip_unescaped_tex_comment(line: str) -> str:
    idx = 0
    n = len(line)
    while idx < n:
        if line[idx] == '%':
            bs_count = 0
            k = idx - 1
            while k >= 0 and line[k] == '\\':
                bs_count += 1
                k -= 1
            if bs_count % 2 == 0:
                return line[:idx]
        idx += 1
    return line


def _blank_tex_command_args(text: str) -> str:
    chars = list(text)
    n = len(chars)
    for m in _TEX_STRIP_CMD_RE.finditer(text):
        pos = m.end()
        # 仅跳过排版参数；resizebox 的第三个参数和表格首格是正文。
        required = 2 if m['two_args'] or m['layout_env'] in ('tabular*', 'tabularx') else 1
        for _ in range(5 if m['layout_env'] else 3):
            while pos < n and chars[pos] in ' \t\n':
                pos += 1
            if pos >= n or chars[pos] not in '[{':
                break
            open_ch = chars[pos]
            close_ch = ']' if open_ch == '[' else '}'
            depth = 0
            start_arg = pos
            while pos < n:
                ch = chars[pos]
                if ch == '\f':
                    break
                if ch == '\\' and pos + 1 < n:
                    pos += 2
                    continue
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
                    if depth == 0:
                        pos += 1
                        break
                pos += 1
            if depth:
                break
            for b_i in range(start_arg, min(pos, n)):
                if chars[b_i] != '\n':
                    chars[b_i] = ' '
            if open_ch == '{':
                required -= 1
                if not required:
                    break
    return ''.join(chars)


def _unwrap_siunitx_num(text: str) -> str:
    def unwrap(match):
        start = match.start(1) - match.start()
        return ' ' * start + match[1] + ' ' * (match.end() - match.end(1))

    return re.sub(r'\\num[ \t\n]*(?:\[[^\]]*\][ \t\n]*)?\{[ \t\n]*([^{}\f]+?)[ \t\n]*\}', unwrap, text)


def _canonical_decimal_key(dec_val: Decimal) -> str:
    if dec_val == 0:
        return '0'
    # 无精度参数的格式化保留原始有效数字，normalize() 会按当前 Decimal 上下文舍入。
    notation = 'f' if -6 <= dec_val.adjusted() <= 12 else 'e'
    coefficient, separator, exponent = format(dec_val, notation).partition('e')
    if '.' in coefficient:
        coefficient = coefficient.rstrip('0').rstrip('.')
    return coefficient + separator + exponent


def _tex_conservation_text(text: str, *, theorem: bool = False) -> str:
    """保留字符偏移，正文与定理共用显式排版参数的识别规则。"""
    def mask_length(match):
        if not match['layout'] and not match['true'] and (theorem or match['unit'] in _LENGTH_TO_MM):
            return match[0]
        return ' ' * len(match[0])

    text = _TEX_LAYOUT_LEN_RE.sub(mask_length, _blank_tex_command_args(text))
    if not theorem:
        # 正文沿用表格列格式豁免；定理公式中的 *{2} 等乘法仍须保留。
        text = _TEX_TABULAR_REPEAT_RE.sub(lambda m: ' ' * len(m[0]), text)
    return _unwrap_siunitx_num(text)


def _tex_measurement(text, nm, value, math_span):
    suffix = _SCALAR_SUFFIX_RE.match(text, nm.end())
    if not suffix:
        return None
    unit = suffix['plain'] or suffix['upright']
    end = suffix.end()
    external = _COMPOUND_UNIT_RE.match(text, end)
    tail_units = (suffix['compound'] or '') + (external[0] if external else '')
    if external:
        end = external.end()

    # 数值和单位可同处数学环境，也可仅其中之一在环境内。保留成对的定界符。
    delimiter = suffix['delimiter'] or ''
    opening, closing = '', ''
    in_math = math_span is not None and math_span.start() <= nm.start() < math_span.end()
    if delimiter:
        if in_math:
            if suffix.end('delimiter') != math_span.end():
                return None
            closing = delimiter
        else:
            expected = {'$': '$', '$$': '$$', r'\(': r'\)', r'\[': r'\]'}.get(delimiter)
            if not expected or not text.startswith(expected, end):
                return None
            opening, closing = delimiter, expected
            end += len(expected)
    # 数学中的斜体 m 可为变量；散文中的 "12 in the sample" 是介词用法。
    if suffix['plain'] in {'m','s','N','J','W','K','g'} and not tail_units and (opening or (in_math and not delimiter and not suffix['spacing'].strip())):
        return None
    if suffix['plain'] == 'in' and (suffix['spacing'].isspace() or delimiter) and not opening and not tail_units:
        tail = text[end:].lstrip(' \t\n')
        if tail and tail[0] not in '.,;:!?)]}$\f':
            return None
    if unit.endswith('Pa') and not tail_units:
        viscosity = re.match(r'(?:[ \t~·⋅*]|\\[,; ]|\\cdot\b)+(?:s\b|\\(?:mathrm|text)\{s\})', text[end:])
        if viscosity:
            end += viscosity.end()
            tail_units = '*s'
    if tail_units:
        # 复合单位只核对写出的单位序列，不换算一般量纲。
        tail_units = re.sub(r'\\(?:mathrm|text)\{([A-Za-zµ]+)\}', r'\1', tail_units)
        tail_units = re.sub(r'(?:[ \t\n~]|\\[,;: ])+', ' ', tail_units)
        unit += re.sub(r'\s*([/^·⋅*])\s*', r'\1', tail_units)
    else:
        value, unit = _si_value(value, unit)
    rendered = f'{_canonical_decimal_key(value)} {opening}{unit}{closing}'
    return end, value, unit, rendered


_SI_COMMAND = re.compile(r'\\(qty|SI|unit|si)(?![A-Za-z@])(?:\s*\[[^\]\f]*\])?[ \t\n]*')
_SI_UNIT_SYMBOLS = {
    'metre': 'm', 'meter': 'm', 'inch': 'in', 'second': 's', 'gram': 'g',
    'kelvin': 'K', 'mole': 'mol', 'ampere': 'A', 'pascal': 'Pa', 'newton': 'N',
    'joule': 'J', 'watt': 'W', 'hertz': 'Hz', 'volt': 'V', 'radian': 'rad',
    'percent': '%',
    'mm': 'mm', 'cm': 'cm', 'km': 'km',
}
_SI_PREFIXES = {'centi': 'c', 'deci': 'd', 'milli': 'm', 'micro': 'µ', 'nano': 'n',
                'pico': 'p', 'kilo': 'k', 'mega': 'M', 'giga': 'G'}
_SI_GAP = re.compile(_UNIT_GAP)


def _tex_braced(text, offset):
    if offset >= len(text) or text[offset] != '{':
        return None
    depth = 1
    for pos in range(offset + 1, len(text)):
        ch = text[pos]
        if ch == '\f':
            return None
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return text[offset + 1:pos], pos + 1
    return None


def _si_unit_symbol(expr):
    if '\\' in expr:
        parts = []
        prefix, op = '', ''
        for key, literal in re.findall(r'\\([A-Za-z]+)|([^\s])', expr):
            if key in _SI_PREFIXES and not prefix:
                prefix = _SI_PREFIXES[key]
            elif key in _SI_UNIT_SYMBOLS:
                parts.extend([op or ('*' if parts else ''), prefix + _SI_UNIT_SYMBOLS[key]])
                prefix, op = '', ''
            elif (key == 'per' or literal in ('.', '/', '*')) and parts and not (op or prefix):
                op = '/' if key == 'per' or literal == '/' else '*'
            elif key in ('squared', 'cubed') and parts and not (op or prefix):
                parts.append('^2' if key == 'squared' else '^3')
            else:
                return None
        if op or prefix or not parts:
            return None
        return ''.join(parts)
    # Literal siunitx notation retains explicit products, divisions and powers.
    literal = expr.strip().replace('μ', 'µ').replace('.', '*')
    if not re.fullmatch(r'[A-Za-zµ%]+(?:\^[+-]?\d+)?(?:[*/][A-Za-zµ%]+(?:\^[+-]?\d+)?)*', literal):
        return None
    symbols = set(_SI_UNIT_SYMBOLS.values())
    for atom in re.findall(r'[A-Za-zµ%]+', literal):
        if atom not in symbols and not any(atom.startswith(p) and atom[len(p):] in symbols
                                           for p in _SI_PREFIXES.values()):
            return None
    return literal


def _si_value(value, unit):
    if unit in _LENGTH_TO_MM or unit in _SCALAR_UNITS:
        if unit in _SCALAR_UNITS:
            symbol, factor = _SCALAR_UNITS[unit]
            factor = Decimal(factor)
        else:
            symbol, factor = 'mm', _LENGTH_TO_MM[unit]
        with localcontext() as ctx:
            ctx.prec = len(value.as_tuple().digits) + len(factor.as_tuple().digits)
            ctx.Emax, ctx.Emin = MAX_EMAX, MIN_EMIN
            return value * factor, symbol
    return value, unit


def _unary_sign(text,start,value):
    sign = re.search(r'(?:^|[=(:,\[$<>])\s*([+\-−])(?:[ \t\n~]|\\[,; ])*$',text[max(0,start-64):start])
    if sign:
        start -= sign.end() - sign.start(1)
        if sign[1] != '+':
            value = value.copy_negate()
    return start,value


def _tex_number_values(text: str, *, unresolved=None):
    quantities = []
    units = {}
    masked = list(text) if _SI_COMMAND.search(text) else None
    if masked is not None:
        for cmd in _SI_COMMAND.finditer(text):
            arg = _tex_braced(text, cmd.end())
            unit_arg = arg
            number = None
            is_quantity = cmd[1] in ('qty', 'SI')
            if arg and is_quantity:
                nm = _SCI_CONSERVATION_NUM_RE.fullmatch(arg[0].strip())
                number = _match_to_decimal(nm) if nm else None
                pos = arg[1]
                while pos < len(text) and text[pos] in ' \t\n':
                    pos += 1
                unit_arg = _tex_braced(text, pos)
            unit = _si_unit_symbol(unit_arg[0]) if unit_arg else None
            if unit is None or (is_quantity and number is None):
                if unresolved is not None:
                    unresolved.append(cmd.start())
                continue
            end = unit_arg[1]
            if is_quantity:
                val, symbol = _si_value(number, unit)
                start, val = _unary_sign(text,cmd.start(),val)
                quantities.append((start, end, val, symbol, f'{_canonical_decimal_key(val)} {symbol}'))
            else:
                units[cmd.start()] = (end, unit)
            masked[cmd.start():end] = ' ' * (end - cmd.start())
    plain = ''.join(masked) if masked is not None else text
    if quantities:
        yield from sorted((*quantities, *_plain_tex_numbers(plain, text, units, unresolved)), key=lambda item: item[0])
    else:
        yield from _plain_tex_numbers(plain, text, units, unresolved)


def _plain_tex_numbers(plain, text, units, unresolved):
    math_spans = _TEX_MATH_SPAN_RE.finditer(text)
    math_span = next(math_spans, None)
    consumed = 0
    for nm in _SCI_CONSERVATION_NUM_RE.finditer(plain):
        if nm.start() < consumed:
            continue
        value = _match_to_decimal(nm)
        if value is None:
            continue
        while math_span is not None and math_span.end() <= nm.start():
            math_span = next(math_spans, None)
        start = nm.start()
        # 保留原文偏移，识别数学赋值中的一元号，不把二元减法并入右操作数。
        if not nm[0].startswith(('+','-')):
            start, value = _unary_sign(plain,start,value)
        unit_pos = _SI_GAP.match(text, nm.end()).end() if units else -1
        if unit_pos in units:
            end, unit = units[unit_pos]
            value, unit = _si_value(value, unit)
            rendered = f'{_canonical_decimal_key(value)} {unit}'
        else:
            end, value, unit, rendered = _tex_measurement(text, nm, value, math_span) or (nm.end(), value, '', None)
        consumed = end
        if not unit and unresolved is not None and re.match(
                _UNIT_GAP + r'\\mathrm\{[A-Za-zµ][A-Za-zµ /.*^0-9{}-]*\}', text[nm.end():]):
            unresolved.append(nm.end())
        yield start, end, value, unit, rendered


def _normalize_tex_lengths(text: str) -> str:
    """将可辨认长度写作精确毫米，保留复合单位标记、其余正文与数学定界符。"""
    parts = []
    cursor = 0
    for start, end, _, _, rendered in _tex_number_values(text):
        if rendered is not None:
            parts.extend((text[cursor:start], rendered))
            cursor = end
    parts.append(text[cursor:])
    return ''.join(parts)


def _quantity_binding_ranges(raw, sanitized):
    ranges = []
    for paragraph in re.finditer(r'[^\f]+', raw):
        labels = re.findall(r'\\label\s*\{((?:obs|eq):[^{}\s]+)\}', paragraph[0])
        if len(labels) == 1:
            ranges.append((paragraph.start(), paragraph.end(), labels[0]))
    for env in re.finditer(r'\\begin\{(equation\*?|align\*?|gather\*?|table\*?)\}(.*?)\\end\{\1\}', raw, re.S):
        block_start = env.start(2)
        for row in re.finditer(r'(.+?)(?:\\\\|$)', env[2], re.S) if env[1].startswith(('align', 'gather')) else (None,):
            lo, hi = (block_start + row.start(1), block_start + row.end(1)) if row else env.span(2)
            labels = re.findall(r'\\label\s*\{([^{}\s]+)\}', raw[lo:hi])
            if len(labels) == 1:
                ranges.append((lo, hi, labels[0]))
    for table in re.finditer(r'\\begin\s*\{(tabular\*?|tabularx)\}(.*?)\\end\s*\{\1\}', raw, re.S):
        start, end = table.span(2)
        body = sanitized[start:end]
        rows = list(re.finditer(r'(.+?)(?:\\\\(?:\[[^\]]*\])?|$)', body, re.S))
        if len(rows) < 2:
            continue
        def cells(row):
            return list(re.finditer(r'((?:\\&|[^&])*)(?:&|$)', row[1]))[:-1]
        def heading(cell):
            value = re.sub(r'\\(?:toprule|midrule|bottomrule|hline)\b', '', cell)
            return ' '.join(value.strip().split())
        columns = [heading(c[1]) for c in cells(rows[0])]
        if not columns or len(set(columns)) != len(columns) or not any(
                re.search(r'[^\W\d_]', col) for col in columns):
            continue
        table_key = 'table:' + '|'.join(sorted(columns))
        for row in rows[1:]:
            row_cells = cells(row)
            if len(row_cells) != len(columns):
                continue
            row_name = heading(row_cells[0][1])
            if not re.fullmatch(r'[^\W\d_][\w .-]*', row_name):
                row_name = ''
            for col, cell in zip(columns, row_cells):
                offset = start + row.start(1)
                ranges.append((offset + cell.start(1), offset + cell.end(1), f'{table_key}/{row_name}/{col}'))
    return sorted(ranges)


_NAMED_QUANTITY = re.compile(
    r'(?:\b[Tt]he\s+(?P<subject>[A-Za-z][A-Za-z -]{0,65}?)\s+(?:is|was|equals)'
    r'|(?P<symbol>(?:\\[A-Za-z]+|[A-Za-z][A-Za-z0-9]*)(?:_(?:\{(?:[^{}\n]|\{[^{}\n]*\})+\}|\w+))?)\s*='
    r'|(?P<han>[\u3400-\u9fff]{2,24})(?:等于|为))\s*[$~]?\s*$'
)


def _extract_tex_conservation_features(doc_text: str) -> Dict[str, Any]:
    raw_lines = doc_text.splitlines()
    uncommented = [_strip_unescaped_tex_comment(ln) for ln in raw_lines]
    custom_envs = set(_CONSERVATION_DEFAULT_THEOREM_ENVS)
    for ln in uncommented:
        for nm in _NEWTHEOREM_DECL_RE.finditer(ln):
            custom_envs.add(nm.group(1).rstrip('*'))
    # 空白物理行划分段落，只有注释的行仍可出现在排版命令与实参之间。
    full_uncommented = ''.join(line + ('\n' if raw.strip() else '\f')
                               for line, raw in zip(uncommented, raw_lines))[:-1]
    begin_doc = re.search(r'\\begin\s*\{\s*document\s*\}', full_uncommented)
    end_doc = re.search(r'\\end\s*\{\s*document\s*\}', full_uncommented)
    body_start = begin_doc.end() if begin_doc else 0
    body_end = end_doc.start() if (end_doc and end_doc.start() >= body_start) else len(full_uncommented)

    line_offsets = []
    off = 0
    for ln in uncommented:
        line_offsets.append(off)
        off += len(ln) + 1

    def _line_at(char_offset: int) -> int:
        if not line_offsets:
            return 1
        return max(1, bisect.bisect_right(line_offsets, char_offset))

    raw_body = full_uncommented[body_start:body_end]
    # 1) 提取定理类环境签名（在抹除 \label 之前先记录标签与数学公式签名）
    env_union = '|'.join(re.escape(e) for e in sorted(custom_envs))
    theorems = []
    if env_union:
        thm_pat = re.compile(rf'\\begin\s*\{{\s*({env_union})(\*?)\s*\}}([\s\S]*?)\\end\s*\{{\s*\1\2\s*\}}')
        for tm in thm_pat.finditer(raw_body):
            env_name = tm.group(1)
            thm_line = _line_at(body_start + tm.start())
            inner = tm.group(3)
            lbl_m = re.search(r'\\label\s*\{\s*([^}]*)\s*\}', inner)
            lbl = lbl_m.group(1).strip() if lbl_m else ''
            cleaned_inner = _tex_conservation_text(inner, theorem=True)
            cleaned_inner = re.sub(r'^\s*\[[^\]]*\]', '', cleaned_inner)
            sig_basis, quantifiers = _theorem_text_signature(_normalize_tex_lengths(cleaned_inner))
            thm_nums = [(unit, _canonical_decimal_key(value))
                        for _, _, value, unit, _ in _tex_number_values(cleaned_inner)]
            theorems.append({
                'env': env_name,
                'label': lbl,
                'line': thm_line,
                'math_signature': sig_basis,
                'quantifiers': quantifiers,
                'numbers': thm_nums,
            })

    # 2) 提取科学定量数值
    sanitized = _tex_conservation_text(raw_body)
    numbers = []
    ranges = _quantity_binding_ranges(raw_body, sanitized)
    next_range = 0
    active_ranges = []
    unresolved = []
    for start, end, dec_val, unit, _ in _tex_number_values(sanitized, unresolved=unresolved):
        literal = sanitized[start:end].strip()
        num_line = _line_at(body_start + start)
        while next_range < len(ranges) and ranges[next_range][0] <= start:
            active_ranges.append(ranges[next_range])
            next_range += 1
        active_ranges = [span for span in active_ranges if span[1] > start]
        bindings = sorted({span[2] for span in active_ranges})
        named = _NAMED_QUANTITY.search(sanitized[max(0, start - 100):start])
        if named:
            name = named[named.lastgroup].strip()
            if named.lastgroup == 'symbol':
                bindings.append(re.sub(r'_\{([A-Za-z0-9])\}$', r'_\1', name))
            else:
                bindings.append('prose:' + name.casefold())
        numbers.append({
            'key': _canonical_decimal_key(dec_val),
            'unit': unit,
            'decimal': dec_val,
            'literal': literal,
            'line': num_line,
            'binding': tuple(bindings),
        })
    return {'numbers': numbers, 'theorems': theorems,
            'unresolved_units': [_line_at(body_start + pos) for pos in unresolved]}


def _match_to_decimal(nm: re.Match) -> Decimal | None:
    try:
        if nm.group('t_m') is not None:
            exp_s = nm.group('t_e1') if nm.group('t_e1') is not None else nm.group('t_e2')
            return Decimal(f"{nm.group('t_m')}e{exp_s}")
        if nm.group('sci') is not None:
            return Decimal(nm.group('sci'))
        if nm.group('num') is not None:
            return Decimal(nm.group('num'))
    except (InvalidOperation, ValueError):
        return None
    return None


def _compare_tex_conservation(
    rel_path: str,
    before_text: str,
    after_text: str,
    *,
    allow_diff_updates: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    before_feat = _extract_tex_conservation_features(before_text)
    after_feat = _extract_tex_conservation_features(after_text)
    def subjects(features):
        return {key for item in features['numbers'] for key in item['binding'] if key.startswith('prose:')}
    old_names, new_names = subjects(before_feat), subjects(after_feat)
    unpaired = old_names ^ new_names
    # Sentence wording can change. Bind matching explicit prose subjects on both
    # sides; labels, assignment identifiers and named columns always stay bound.
    for features in (before_feat, after_feat):
        for item in features['numbers']:
            item['binding'] = tuple(key for key in item['binding'] if key not in unpaired)
    def difference(items, other, line_field):
        available = collections.Counter((item['binding'], item['unit'], item['key']) for item in other)
        changes = []
        for item in items:
            key = (item['binding'], item['unit'], item['key'])
            if available[key]:
                available[key] -= 1
                continue
            entry = {'value': item['key'], 'literal': item['literal'], line_field: item['line']}
            if item['binding']:
                entry['binding'] = list(item['binding'])
            if item['unit']:
                entry['unit'] = item['unit']
            changes.append(entry)
        return changes

    removed_nums = difference(before_feat['numbers'], after_feat['numbers'], 'before_line')
    added_nums = difference(after_feat['numbers'], before_feat['numbers'], 'after_line')

    # 诊断符号翻转（+x -> -x）与指数/数量级篡改（mantissa 相同但 10^k 不同）
    sign_flips = []
    exponent_shifts = []
    for rem in removed_nums:
        rem_dec = Decimal(rem['value'])
        for add in added_nums:
            if rem.get('unit') != add.get('unit') or rem.get('binding') != add.get('binding'):
                continue
            add_dec = Decimal(add['value'])
            if rem_dec != 0 and add_dec == rem_dec.copy_negate():
                sign_flips.append({
                    'before_literal': rem['literal'],
                    'before_line': rem['before_line'],
                    'after_literal': add['literal'],
                    'after_line': add['after_line'],
                })
            elif rem_dec != 0 and add_dec != 0 and (rem_dec > 0) == (add_dec > 0):
                k_exp = add_dec.adjusted() - rem_dec.adjusted()
                if 1 <= abs(k_exp) <= 6:
                    sign, digits, exponent = rem_dec.as_tuple()
                    if add_dec == Decimal((sign, digits, exponent + k_exp)):
                        exponent_shifts.append({
                            'before_literal': rem['literal'],
                            'before_line': rem['before_line'],
                            'after_literal': add['literal'],
                            'after_line': add['after_line'],
                            'power_of_ten_shift': k_exp,
                        })

    b_thms = before_feat['theorems']
    a_thms = after_feat['theorems']
    theorem_drifts: List[Dict[str, Any]] = []
    if len(b_thms) != len(a_thms):
        theorem_drifts.append({
            'kind': 'theorem_count_changed',
            'before_count': len(b_thms),
            'after_count': len(a_thms),
            'line': (a_thms[0]['line'] if a_thms else (b_thms[0]['line'] if b_thms else 1)),
        })
    for idx_t, (bt, at) in enumerate(zip(b_thms, a_thms), 1):
        quantifier_drift = bt['quantifiers'] != at['quantifiers']
        formula_drift = any(bt[key] != at[key] for key in ('env', 'math_signature', 'numbers'))
        if quantifier_drift or formula_drift:
            drift = {
                'kind': 'theorem_premise_or_formula_changed' if formula_drift else 'theorem_quantifier_changed',
                'index': idx_t,
                'env': at['env'],
                'label': at['label'] or bt['label'],
                'before_line': bt['line'],
                'after_line': at['line'],
            }
            if quantifier_drift:
                drift.update(before_quantifiers=bt['quantifiers'], after_quantifiers=at['quantifiers'])
            theorem_drifts.append(drift)

    diff_summary = {
        'file': rel_path,
        'numbers_conserved': not (removed_nums or added_nums or before_feat['unresolved_units'] or after_feat['unresolved_units']),
        'quantity_binding_scope': 'explicit names, observation/equation labels and table headers; other prose: multiset',
        'unpaired_prose_subjects': sorted(name.removeprefix('prose:') for name in unpaired),
        'theorems_conserved': not theorem_drifts,
        'removed_numbers': removed_nums,
        'added_numbers': added_nums,
        'sign_flips': sign_flips,
        'exponent_shifts': exponent_shifts,
        'theorem_drifts': theorem_drifts,
    }
    findings: List[Dict[str, Any]] = []
    for side, feat in [('before', before_feat), ('after', after_feat)]:
        for line in feat['unresolved_units']:
            findings.append({'file': rel_path, 'line': line, 'category': 'unverified_quantity_unit',
                             'token': side, 'reason': '数量宏的数值或单位无法机械解释，须核对原文'})
    if not allow_diff_updates:
        for sf in sign_flips:
            findings.append({
                'file': rel_path,
                'line': sf['after_line'],
                'category': 'scientific_number_sign_flip',
                'token': f"{sf['before_literal']} -> {sf['after_literal']}",
                'reason': '改稿前后定量数值发生正负号翻转（如确系数据更新请传 --allow-diff-updates）',
            })
        for es in exponent_shifts:
            findings.append({
                'file': rel_path,
                'line': es['after_line'],
                'category': 'scientific_number_exponent_shift',
                'token': f"{es['before_literal']} -> {es['after_literal']}",
                'reason': f"改稿前后科学记数数量级发生 10^{es['power_of_ten_shift']} 偏移（如确系数据更新请传 --allow-diff-updates）",
            })
        if (removed_nums or added_nums) and not sign_flips and not exponent_shifts:
            sample_tok = (
                f"-{removed_nums[0]['literal']}" if removed_nums else f"+{added_nums[0]['literal']}"
            )
            sample_line = (
                added_nums[0]['after_line'] if added_nums else removed_nums[0]['before_line']
            )
            findings.append({
                'file': rel_path,
                'line': sample_line,
                'category': 'scientific_number_drift',
                'token': sample_tok,
                'reason': (
                    f'改稿前后科学数值集合不守恒（删减 {len(removed_nums)} 处、新增 {len(added_nums)} 处；'
                    '如确系主动更新算例数据请传 --allow-diff-updates）'
                ),
            })
        elif (len(removed_nums) > len(sign_flips) + len(exponent_shifts)) or (
            len(added_nums) > len(sign_flips) + len(exponent_shifts)
        ):
            sample_line = added_nums[0]['after_line'] if added_nums else removed_nums[0]['before_line']
            findings.append({
                'file': rel_path,
                'line': sample_line,
                'category': 'scientific_number_drift',
                'token': f'-{len(removed_nums)}/+{len(added_nums)}',
                'reason': '改稿前后存在额外的科学数值增删漂移（如确系主动更新算例数据请传 --allow-diff-updates）',
            })
        for td in theorem_drifts:
            findings.append({
                'file': rel_path,
                'line': td.get('after_line') or td.get('line') or 1,
                'category': 'theorem_conservation_drift',
                'token': td.get('label') or td.get('env') or td['kind'],
                'reason': f"改稿前后定理环境发生变更 ({td['kind']})；如确系主动修订定理请传 --allow-diff-updates",
            })
    return diff_summary, findings


def _git_paper_comparisons(top, commit, env, target, root, mode, current, allow_updates, upstream):
    """Compare tracked baseline documents and current files, including unstaged moves."""
    def git(*args):
        try:
            result = subprocess.run(['git', '--literal-pathspecs', '-C', str(top), *args],
                                    env=env, capture_output=True, check=True, timeout=30)
            if result.returncode:
                raise ValueError(f'Git exit {result.returncode}')
            return result.stdout
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise HarnessError(f'论文基准读取失败 ({args[0]}): {exc}') from exc

    if not target.is_relative_to(top):
        raise HarnessError('论文目标位于 Git 基准仓库之外')
    scope = target.relative_to(top).as_posix()
    old = {}
    excluded = _grounding_excluded_dirs()
    def display_name(name):
        path = top / name
        if path.is_relative_to(root):
            return path.relative_to(root).as_posix()
        return path.relative_to(target).as_posix() if target.is_dir() else path.name
    for entry in git('ls-tree', '-rz', '--full-tree', commit, '--', scope).split(b'\0'):
        if not entry:
            continue
        header, name = entry.split(b'\t', 1)
        file_mode, kind, oid = header.split()
        key = os.fsdecode(name)
        path = top / key
        if kind != b'blob' or file_mode not in (b'100644', b'100755'):
            continue
        if path.suffix.lower() != '.tex' and not (mode == 'paper' and path.suffix.lower() in ('.md', '.rst')):
            continue
        if target.is_dir():
            rel_scope = path.relative_to(target)
            if any(_is_grounding_excluded_dir(part, target.joinpath(*rel_scope.parts[:i]), target, excluded)
                   for i, part in enumerate(rel_scope.parts[:-1])):
                continue
            if (path.is_relative_to(root) and path.relative_to(root).parts[:1] == ('tests',)
                    or (not upstream and _is_general_project_metadata(path.name))):
                continue
        old[key] = oid.decode('ascii')
    removed, added = set(old) - set(current), set(current) - set(old)
    renamed = {}
    if removed and added:
        fields = iter(git('diff', '--name-status', '-z', '--find-renames', '--diff-filter=R', commit,
                          '--', scope).split(b'\0'))
        for status in fields:
            if status.startswith(b'R'):
                src, dst = os.fsdecode(next(fields)), os.fsdecode(next(fields))
                if src in removed and dst in added:
                    renamed[dst] = src
                    removed.remove(src)
                    added.remove(dst)

    baseline = {}
    def read_old(name):
        if name not in baseline:
            try:
                baseline[name] = git('cat-file', 'blob', old[name]).decode('utf-8-sig')
            except UnicodeDecodeError as exc:
                raise HarnessError(f'论文基准 {name} 不是有效 UTF-8: {exc}') from exc
        return baseline[name]

    # Git does not report untracked destinations. Pair byte-equivalent text
    # deterministically, accounting for the checkout's line-ending convention.
    by_text = collections.defaultdict(list)
    if removed and added:
        for name in sorted(removed, reverse=True):
            by_text[read_old(name).replace('\r\n', '\n')].append(name)
        for name in sorted(added):
            candidates = by_text.get(current[name][1].replace('\r\n', '\n'))
            if candidates:
                renamed[name] = candidates.pop()
                removed.remove(renamed[name])
    reports, findings = [], []
    for name in sorted(set(current) | removed):
        src = renamed.get(name, name)
        rel, after = current.get(name, (display_name(name), ''))
        before = read_old(src) if src in old else ''
        report, issues = _compare_tex_conservation(rel, before, after, allow_diff_updates=allow_updates)
        report['change'] = ('renamed' if src != name else 'deleted' if name in removed
                            else 'added' if src not in old else 'compared')
        if src != name:
            report['baseline_file'] = display_name(src)
        reports.append(report)
        findings.extend(issues)
    return reports, findings


def audit_doc_grounding(
    target_path,
    root_dir=None,
    *,
    base_ref=None,
    diff_ref=None,
    before_file=None,
    allow_diff_updates=False,
    allow_files=None,
    extra_allowed_text='',
    doc_hygiene=False,
    hygiene_only=False,
    mode='auto',
):
    """对目标文档或目录执行零黑名单确定性事实锚定核验（支持 auto / software / paper 模式及 --diff-ref / --before 守恒核验）。"""
    if mode not in ('auto', 'software', 'paper'):
        raise HarnessError(f'无效的 check-grounding 模式: {mode!r}（仅支持 auto, software, paper）')
    if diff_ref and before_file:
        raise HarnessError('--diff-ref 与 --before 互斥，请仅指定其中一种旧稿基线')
    target = Path(target_path).expanduser().resolve()
    if not target.exists():
        raise HarnessError(f'目标路径不存在: {target}')
    resolved_before_file = None
    if before_file:
        if not target.is_file():
            raise HarnessError('--before <旧稿路径> 仅支持单文件 --target 对比；目录级对比请使用 --diff-ref <git_ref>')
        bf_cand = Path(before_file).expanduser()
        for anc in (bf_cand, *bf_cand.parents):
            if os.path.lexists(anc) and _is_link(anc):
                raise HarnessError(f'--before 拒绝读取符号链接路径: {before_file}')
        if not bf_cand.is_file():
            raise HarnessError(f'--before 旧稿文件不存在或不可读: {before_file}')
        resolved_before_file = bf_cand.resolve()
    if root_dir is not None:
        root = Path(root_dir).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise HarnessError(f'锚点根目录不存在或不是目录: {root}')
    else:
        root = _infer_project_anchor_root(target)
    if hygiene_only and (base_ref or allow_files):
        raise HarnessError('--hygiene-only 仅执行文档结构与图件卫生检查，不可与 --base-ref 或 --allow-from-file 同时使用')
    resolved_allow_files = []
    for extra_file in (allow_files or ()):
        ep = Path(extra_file).expanduser()
        if not ep.is_absolute():
            ep = (root / ep) if (root / ep).exists() else (Path.cwd() / ep)
        if not ep.exists() or _is_link(ep) or not ep.is_file():
            raise HarnessError(f'允许锚点文件不存在或不可读: {extra_file}')
        resolved_allow_files.append(ep.resolve())
    git_toplevel = None
    verified_commit = None
    verified_diff_commit = None
    git_env = _clean_git_env()
    for ref_val, is_diff_ref in ((base_ref, False), (diff_ref, True)):
        if not ref_val:
            continue
        ref_str = str(ref_val).strip()
        label_flag = '--diff-ref' if is_diff_ref else '--base-ref'
        if not ref_str or ref_str.startswith('-'):
            raise HarnessError(f'无效的 Git 引用 ({label_flag}): {ref_val!r}')
        try:
            top_proc = subprocess.run(
                ['git', '-C', str(root), 'rev-parse', '--show-toplevel'],
                env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
            )
            ver_proc = subprocess.run(
                ['git', '-C', str(root), 'rev-parse', '--verify', f'{ref_str}^{{commit}}'],
                env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise HarnessError(f'无法核验 Git 引用 {ref_str!r}: {exc}') from exc
        if top_proc.returncode != 0 or not top_proc.stdout.strip():
            raise HarnessError(f'目标目录不在有效的 Git 仓库内，无法使用 {label_flag}: {root}')
        if ver_proc.returncode != 0 or not ver_proc.stdout.strip():
            raise HarnessError(f'无效的 Git 引用 ({label_flag}): {ref_str}')
        git_toplevel = Path(top_proc.stdout.strip()).resolve()
        if is_diff_ref:
            verified_diff_commit = ver_proc.stdout.strip()
        else:
            verified_commit = ver_proc.stdout.strip()
    is_upstream_repo = detect_workspace_mode(root)['is_upstream_config_repo']
    effective_hygiene = bool(doc_hygiene or hygiene_only)
    doc_files = []
    if target.is_file():
        rel = target.relative_to(root).as_posix() if target.is_relative_to(root) else target.name
        if is_upstream_repo or not _is_general_project_metadata(target.name):
            doc_files.append((target, rel))
    else:
        svg_fold = bool(git_toplevel and (os.name == 'nt' or git_toplevel.as_posix().startswith('/mnt/')))
        changed_svgs = (
            _git_changed_svg_paths(git_toplevel, verified_commit, git_env)
            if not is_upstream_repo and verified_commit and git_toplevel else set()
        )
        excluded_dirs = _grounding_excluded_dirs()
        for dirpath, dirs, files in os.walk(target, followlinks=False):
            dpath = Path(dirpath)
            dirs[:] = sorted(d for d in dirs if not _is_grounding_excluded_dir(d, dpath, target, excluded_dirs))
            for fname in sorted(files):
                fpath = dpath / fname
                if _is_link(fpath):
                    continue
                resolved_f = fpath.resolve()
                rel = resolved_f.relative_to(root).as_posix() if resolved_f.is_relative_to(root) else resolved_f.relative_to(target).as_posix()
                ext_low = fpath.suffix.lower()
                is_codex_toml = _is_codex_agent_toml_rel(rel)
                if ext_low not in ('.md', '.tex', '.svg', '.rst') and not is_codex_toml:
                    continue
                if rel in {'LICENSE', 'NOTICE'} or rel.startswith('tests/') or rel == 'template/user-guard/assets/logo.svg':
                    continue
                if not is_upstream_repo:
                    if _is_general_project_metadata(fname):
                        continue
                    if ext_low == '.svg':
                        if not (git_toplevel and resolved_f.is_relative_to(git_toplevel)):
                            continue
                        git_rel_svg = resolved_f.relative_to(git_toplevel).as_posix()
                        if (git_rel_svg.casefold() if svg_fold else git_rel_svg) not in changed_svgs:
                            continue
                doc_files.append((fpath, rel))
    exclude_rels = {rel for _, rel in doc_files}
    anchor = None if hygiene_only else _build_grounding_anchor(
        root, exclude_rels, allow_files=resolved_allow_files, extra_allowed_text=extra_allowed_text, target=target,
    )
    all_findings = []
    checked_files = []
    hygiene_entries = []
    hygiene_paths = {}
    conservation_diffs = []
    current_papers = {}
    for fpath, rel in doc_files:
        ext_low = fpath.suffix.lower()
        is_hygiene_doc = ext_low in ('.md', '.tex', '.rst')
        if hygiene_only and not is_hygiene_doc:
            continue
        checked_files.append(rel)
        file_mode = ('paper' if ext_low == '.tex' else 'software') if mode == 'auto' else mode
        raw_doc = None
        if is_hygiene_doc:
            try:
                raw_doc = fpath.read_bytes().decode('utf-8-sig')
            except UnicodeDecodeError as uerr:
                all_findings.append({
                    'file': rel,
                    'line': 1,
                    'category': 'invalid_doc_encoding',
                    'token': f'offset={uerr.start}',
                    'reason': '目标文档包含非法非 UTF-8 字节，拒绝静默跳过核验',
                })
                continue
            except OSError as exc:
                raise HarnessError(f'无法读取当前文档 {rel}: {exc}') from exc
        else:
            raw_doc = _optional_text(fpath)
        if resolved_before_file is not None and (file_mode == 'paper' or ext_low == '.tex'):
            try:
                before_raw = resolved_before_file.read_bytes().decode('utf-8-sig')
            except UnicodeDecodeError as b_uerr:
                raise HarnessError(f'--before 旧稿包含非法非 UTF-8 字节: offset={b_uerr.start}') from b_uerr
            c_diff, c_finds = _compare_tex_conservation(
                rel, before_raw, raw_doc or '', allow_diff_updates=bool(allow_diff_updates),
            )
            conservation_diffs.append(c_diff)
            all_findings.extend(c_finds)
        elif verified_diff_commit and git_toplevel and (ext_low == '.tex' or
                                                       (file_mode == 'paper' and ext_low in ('.md', '.rst'))):
            resolved_doc = fpath.resolve()
            if not resolved_doc.is_relative_to(git_toplevel):
                raise HarnessError(f'论文 {rel} 位于 Git 基准仓库之外')
            current_papers[resolved_doc.relative_to(git_toplevel).as_posix()] = (rel, raw_doc or '')
        if (effective_hygiene or file_mode == 'paper') and (is_hygiene_doc or (not hygiene_only and ext_low == '.svg')):
            hygiene_entries.append((rel, raw_doc))
            hygiene_paths[rel] = fpath
        if hygiene_only:
            continue
        baseline_txt = ''
        if verified_commit and git_toplevel:
            resolved_doc = fpath.resolve()
            if resolved_doc.is_relative_to(git_toplevel):
                git_rel = resolved_doc.relative_to(git_toplevel).as_posix()
                try:
                    proc = subprocess.run(
                        ['git', '-C', str(git_toplevel), 'show', f'{verified_commit}:{git_rel}'],
                        env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
                    )
                    if proc.returncode == 0:
                        baseline_txt = proc.stdout
                except (OSError, subprocess.SubprocessError):
                    pass
        if _is_codex_agent_toml_rel(rel):
            raw_doc = _extract_codex_agent_toml_doc(raw_doc)
            if baseline_txt:
                baseline_txt = _extract_codex_agent_toml_doc(baseline_txt)
        elif is_upstream_repo and rel == 'CHANGELOG.md':
            raw_doc = _extract_latest_changelog_section(raw_doc)
            if baseline_txt:
                baseline_txt = _extract_latest_changelog_section(baseline_txt)
        all_findings.extend(_audit_single_doc_text(rel, raw_doc, anchor, baseline_txt, is_upstream_repo=is_upstream_repo, mode=file_mode))
    if verified_diff_commit and (target.is_dir() or current_papers):
        conservation_diffs, diff_findings = _git_paper_comparisons(
            git_toplevel, verified_diff_commit, git_env, target, root, mode, current_papers,
            bool(allow_diff_updates), is_upstream_repo)
        all_findings.extend(diff_findings)
        checked_files.extend(row['file'] for row in conservation_diffs if row['change'] == 'deleted')
    if hygiene_only and not checked_files:
        rel_target = target.relative_to(root).as_posix() if target.is_relative_to(root) else target.name
        all_findings.append({
            'file': rel_target,
            'line': 1,
            'category': 'no_applicable_hygiene_files',
            'token': target.suffix.lower() or target.name,
            'message': '--hygiene-only 仅检查 .md/.tex/.rst 文档，当前目标中未发现适用文档文件',
        })
    if (effective_hygiene or mode == 'paper' or any(r.lower().endswith('.tex') for r, _ in hygiene_entries)) and hygiene_entries:
        if effective_hygiene:
            all_findings.extend(_audit_docs_hygiene(hygiene_entries, root_dir=root, file_paths=hygiene_paths))
        else:
            # paper 模式下即使未显式传 --doc-hygiene，也默认执行图件存在性与空壳定理卫生核验
            tex_or_paper_entries = [
                (r, txt) for r, txt in hygiene_entries
                if mode == 'paper' or r.lower().endswith('.tex')
            ]
            if tex_or_paper_entries:
                all_findings.extend(_audit_docs_hygiene(tex_or_paper_entries, root_dir=root, file_paths=hygiene_paths))
    release_sync = None
    if is_upstream_repo and not hygiene_only and target.resolve() == root.resolve():
        ver_findings, release_sync = _collect_upstream_release_sync(root, git_env)
        all_findings.extend(ver_findings)
    by_category = collections.Counter(item['category'] for item in all_findings)
    report = {
        'ok': not all_findings,
        'mode': mode,
        'root': str(root),
        'target': str(target),
        'base_ref': base_ref or None,
        'doc_hygiene': bool(effective_hygiene),
        'hygiene_only': bool(hygiene_only),
        'checked_file_count': len(checked_files),
        'checked_files': checked_files,
        'finding_count': len(all_findings),
        'counts_by_category': dict(sorted(by_category.items())),
        'findings': all_findings,
    }
    if release_sync is not None:
        report['release_sync'] = release_sync
    if diff_ref or before_file:
        report['diff_ref'] = diff_ref or None
        report['before_file'] = str(resolved_before_file) if resolved_before_file is not None else None
        report['allow_diff_updates'] = bool(allow_diff_updates)
        report['conservation_diff'] = conservation_diffs
    return report


def cmd_check_grounding(args):
    report = audit_doc_grounding(
        args.target,
        args.root or None,
        base_ref=args.base_ref or None,
        diff_ref=getattr(args, 'diff_ref', '') or None,
        before_file=getattr(args, 'before', '') or None,
        allow_diff_updates=bool(getattr(args, 'allow_diff_updates', False)),
        allow_files=args.allow_from_file or (),
        doc_hygiene=bool(getattr(args, 'doc_hygiene', False)),
        hygiene_only=bool(getattr(args, 'hygiene_only', False)),
        mode=str(getattr(args, 'mode', 'auto') or 'auto'),
    )
    status = 'verification_failed' if (args.strict and not report['ok']) else 'ok'
    payload = {'status': status, 'workspace_mode': detect_workspace_mode(args.root or args.target), **report}
    out_path = str(getattr(args, 'output', '') or '').strip()
    if out_path:
        dest = Path(out_path).expanduser()
        for cand in (dest, dest.parent, *dest.parent.parents):
            if os.path.lexists(cand) and _is_link(cand):
                raise HarnessError(f'--output 拒绝写入符号链接路径: {cand}')
        dest_resolved = dest.resolve()
        if dest_resolved.is_dir():
            raise HarnessError(f'--output 路径不能为目录: {dest}')
        target_resolved = Path(report['target']).resolve()
        root_resolved = Path(report['root']).resolve()
        protected = {target_resolved} if target_resolved.is_file() else set()
        for rel_cf in report.get('checked_files') or ():
            protected.add((root_resolved / rel_cf).resolve())
        if dest_resolved in protected:
            raise HarnessError(f'--output 路径不可覆盖待审计的目标文档: {dest}')
        payload['output_file'] = str(dest_resolved)
        _atomic_json(dest, payload)
    return _print(payload)



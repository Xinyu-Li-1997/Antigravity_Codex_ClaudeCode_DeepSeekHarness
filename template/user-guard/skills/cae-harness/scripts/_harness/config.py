# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.config - 全局常量、回执 Schema、动态配置与跨平台路径/WSL 互操作工具。"""

from __future__ import annotations

import atexit
import base64
import collections
import contextlib
import datetime
import errno
import json
import math
import ntpath
import os
import posixpath
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time

_REAL_SLEEP = time.sleep
import tomllib
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from . import _facade, _uguard

# ════════════════════════════════════════════════════════════════════════════
# ① 全局常量、异常与回执 JSON Schema
# ════════════════════════════════════════════════════════════════════════════


SOURCE_EXTENSIONS = {'.f90', '.f95', '.f03', '.f08', '.f', '.for', '.c', '.cpp', '.cc', '.cxx', '.cu', '.cuh',
                     '.h', '.hpp', '.hh', '.py', '.jl', '.m', '.rs', '.go', '.ts', '.js', '.cmake', '.toml',
                     '.yaml', '.yml', '.json', '.md', '.svg', '.tex', '.bib', '.rst', '.txt', '.lean', '.inc',
                     '.sh', '.bash', '.ps1', '.cfg', '.ini'}

NAMED_TEXT_FILES = {'CMakeLists.txt', 'Makefile', 'makefile', 'GNUmakefile', 'Dockerfile', 'NOTICE', 'LICENSE', 'COPYING'}


_SYNC_STAGING_DIRS = frozenset({'.tmp.driveupload', '.tmp.drivedownload'})
IGNORED_DIRS = {'.git', '.hg', '.svn', '__pycache__', '.pytest_cache', 'node_modules', '.venv', 'venv',
                'env', 'build', 'dist', 'target', '.idea', '.vscode', '.gemini', '.antigravity-ide'} | _SYNC_STAGING_DIRS


EXIT_CODES = {'ok': 0, 'failed': 1, 'scope_violation': 1, 'verification_failed': 2,
              'verify_dirty_worktree': 2, 'partial': 3, 'invalid_output': 4,
              'quota_exhausted': 5, 'timeout': 124, 'cancelled': 130,
              'clean_room_violation': 1, 'plane_incompatible': 1, 'same_client_headless_nested_blocked': 1,
              'verify_cmd_hardcoded_host_path': 1, 'over_input_budget_requires_sharding': 1,
              'uninitialized_git_submodule': 1, 'submodule_in_write_scope_unsupported': 1,
              'preflight_smoke_failed': 2, 'retry_baseline_drifted': 1}


QUOTA_ERROR_RE = re.compile(
    r"(?:hit your (?:usage|session|weekly) limit|usage limit|(?:session|weekly)[ _-]limit(?:[ _-](?:reached|exceeded))?|"
    r"5-hour (?:usage |session )?limit|insufficient_quota|exceeded your current quota|"
    r"purchase more credits|billing_hard_limit_reached|quota[ _-]?exceeded|quota[ _-]?exhausted|"
    r"out of quota|out of credits|resource_exhausted|daily limit exceeded|"
    r"credit balance is too low|insufficient[ _-]balance|余额不足|账户余额不足)",
    re.IGNORECASE,
)


EFFORT_LADDER = ('minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')


TIER_CHOICES = ('auto', 'ultra', 'max', 'xhigh', 'high', 'medium', 'low')


ISOLATION_CHOICES = ('full', 'no_skills', 'hooks_only', 'clean_room')


PLANE_CHOICES = ('auto', 'native', 'headless')
CONTEXT_MODE_CHOICES = ('shared', 'clean_room')
WORKTREE_MODE_CHOICES = ('auto', 'isolated', 'in_place', 'none')


_DEFAULT_CATALOG_MAX_AGE_SECONDS = 7 * 24 * 60 * 60
CATALOG_MAX_AGE_SECONDS = _DEFAULT_CATALOG_MAX_AGE_SECONDS


HIGH_COMPLEXITY_CUES = (
    '守恒', 'conservation', '通量', '通量重构', '黎曼', 'riemann', '雅可比', 'jacobian',
    '保正', 'positivity-preserving', 'dgsem', 'weno', '高阶格式', '间断伽辽金', '有限元',
    '收敛阶', 'order of convergence', '制造解', '数值稳定性', '边界条件', '特征分解', '特征值',
    '数学公式', '公式推导', '控制方程', '偏微分方程', '本构', '线性化', '牛顿法', 'newton',
    '证明', 'prove', '定理', '引理', '推导', 'derive', '变分',
    '根因', 'root cause', '死锁', 'deadlock', '竞态', 'race condition', '并发', 'concurrency',
    '数值耗散', '激波',
    '越权', '越界', '安全钩子', '权限', '数据丢失',
)


TRIVIAL_SURFACE_CUES = ('错别字', 'typo', '拼写', '缩进', '空行', '注释微调', '文案微调', '格式微调')


ECONOMY_DOWNGRADE_CUES = (
    '降挡', '降档', '降一挡', '降一档', '适当降挡', '适当降档', '降低挡位', '降低档位',
    '省额度', '省点额度', '省些额度', '节省额度', '节约额度', '省着点额度',
    '省token', '省 token', '省点token', '省点 token', '省些token', '省些 token',
    '节省token', '节省 token', '节省点token', '节省点 token', '节省一点token', '节省一点 token',
    '节约token', '节约 token', '省算力', '节省算力', '省开销', '节省开销', '轻量快速',
    'save tokens', 'save token', 'save quota', 'lower tier', 'lower effort',
)


QUOTA_LOCK = threading.RLock()


AUDIT_JSON_SCHEMA = {
    'type': 'object', 'properties': {
        'summary': {'type': 'string'},
        'read_files': {'type': 'array', 'items': {'type': 'string'}},
        'unread_files': {'type': 'array', 'items': {'type': 'object', 'properties': {
            'file': {'type': 'string'}, 'reason': {'type': 'string'}},
            'required': ['file', 'reason'], 'additionalProperties': False}},
        'findings': {'type': 'array', 'items': {'type': 'object', 'properties': {
            'file': {'type': 'string'}, 'line_start': {'type': 'integer', 'minimum': 1},
            'line_end': {'type': 'integer', 'minimum': 1},
            'severity': {'type': 'string', 'enum': ['critical', 'high', 'medium', 'low']},
            'category': {'type': 'string'}, 'description': {'type': 'string'}, 'evidence': {'type': 'string'},
        }, 'required': ['file', 'line_start', 'line_end', 'severity', 'category', 'description', 'evidence'],
        'additionalProperties': False}},
    }, 'required': ['summary', 'findings', 'read_files', 'unread_files'], 'additionalProperties': False,
}


TASK_JSON_SCHEMA = {
    'type': 'object', 'properties': {'summary': {'type': 'string'}, 'content': {'type': 'string'},
        'evidence': {'type': 'array', 'items': {'type': 'string'}},
        'unverified': {'type': 'array', 'items': {'type': 'string'}}},
    'required': ['summary', 'content', 'evidence', 'unverified'], 'additionalProperties': False,
}

# A nested choice keeps the root object closed on strict structured-output
# backends. Both the legacy success object and its four required keys survive.
BLOCKED_JSON_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'properties': {
        'status': {'type': 'string', 'enum': ['blocked']},
        'reason': {'type': 'string', 'enum': ['missing_premise', 'insufficient_write_scope']},
        'items': {'type': 'array', 'items': {'type': 'string'}},
        'evidence': {'type': 'string'},
    },
    'required': ['status', 'reason', 'items', 'evidence'],
}
TASK_OUTCOME_SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['result'],
    'properties': {'result': {'anyOf': [TASK_JSON_SCHEMA, BLOCKED_JSON_SCHEMA]}},
}

PAPER_COMPACT_CATEGORY_ENUM = [
    'equation_mismatch',
    'premise_gap',
    'conservation_or_order_claim',
    'data_or_figure_mismatch',
    'notation_inconsistency',
    'citation_or_scope_overclaim',
    'other_technical_defect',
]

PAPER_COMPACT_AUDIT_SCHEMA = {
    'type': 'object',
    'properties': {
        'summary': {'type': 'string', 'maxLength': 240},
        'read_files': {'type': 'array', 'items': {'type': 'string'}},
        'unread_files': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'file': {'type': 'string'},
                    'reason': {'type': 'string', 'maxLength': 160},
                },
                'required': ['file', 'reason'],
                'additionalProperties': False,
            },
        },
        'findings': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'file': {'type': 'string'},
                    'line_start': {'type': 'integer', 'minimum': 1},
                    'line_end': {'type': 'integer', 'minimum': 1},
                    'severity': {'type': 'string', 'enum': ['critical', 'high', 'medium', 'low']},
                    'category': {'type': 'string', 'enum': list(PAPER_COMPACT_CATEGORY_ENUM)},
                    'description': {'type': 'string', 'maxLength': 160},
                    'evidence': {'type': 'string', 'maxLength': 200},
                },
                'required': ['file', 'line_start', 'line_end', 'severity', 'category', 'description', 'evidence'],
                'additionalProperties': False,
            },
        },
    },
    'required': ['summary', 'findings', 'read_files', 'unread_files'],
    'additionalProperties': False,
}

PAPER_COMPACT_TASK_SCHEMA = PAPER_COMPACT_AUDIT_SCHEMA

PAPER_COMPACT_TASK_OUTCOME_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['result'],
    'properties': {'result': {'anyOf': [PAPER_COMPACT_TASK_SCHEMA, BLOCKED_JSON_SCHEMA]}},
}

PAPER_COMPACT_PROMPT_DIRECTIVE = (
    '\n[论文防文风污染紧凑回执契约] 本轮为严格结构化挑刺盲审：'
    'summary 不得超过 240 字，每条 finding.description 不得超过 160 字（仅客观指出数学、物理、逻辑或数据断层），'
    'finding.evidence 不得超过 200 字（仅摘录原文公式或精确行段证据），'
    '严禁在任何字段输出润色改写段落或代写正文散文。'
)


_CANCELLED = threading.Event()


_EVENT_LOCK = threading.Lock()

_NONINTERACTIVE_ENV = {'GIT_PAGER': 'cat', 'PAGER': 'cat', 'LESS': '-FRX', 'GCM_INTERACTIVE': 'never',
                       'HWLOC_COMPONENTS': '-gl'}

_SESSION_QUOTA_BLOCKED = {}


_CODEX_TOML_KEYS = {'model', 'model_reasoning_effort', 'model_context_window', 'model_auto_compact_token_limit'}


_CUE_BOUNDARIES = re.compile(r'[，。；、,;.!?！？\n]+|\b(?:but|however|instead)\b|但是|而是|而只', re.I)


_NEGATION = re.compile(
    r"(?:不(?:要|用|必|需|须|能|可|得|会|想|愿|再|应|打算|准备|允许|降|省|节|考虑|讨论|涉及|检查|核查|分析|推导|证明|处理|复核|验证)|"
    r"无需|无须|禁止|排除|避免|跳过|别|勿|莫)[^，。；、,;.!?！？\n]{0,12}$|"
    r"(?:^|(?<![要能好行成可会]))不\s*$|"
    r"\b(?:no|not|never|without|exclude|skip|avoid|don't|cannot|can't)\b(?:\s+[\w-]+){0,5}\s*$", re.I)


ROUTER_MODEL_TAGS = {'orchestrator', 'router', 'auto'}

_FLEET_PROFILE_CACHE = {'key': None, 'data': None}


def _fleet_profile_path():
    override = os.environ.get('CAE_FLEET_PROFILE', '').strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / 'fleet_profile.json'


def _deep_merge_local_overlay(base, overlay):
    return _uguard.merge_profile_overlay(base, overlay, clamp_safety=True)


def _fleet_profile_local_path(profile_path):
    env_local = os.environ.get('CAE_FLEET_PROFILE_LOCAL', '').strip()
    if not env_local and os.environ.get('CAE_FLEET_PROFILE', '').strip():
        return None
    try:
        path = Path(env_local).expanduser() if env_local else profile_path.with_name('fleet_profile.local.json')
        path = path.absolute()
        if any(_is_link(part) for part in (*reversed(path.parents), path)):
            return None
        return path.resolve(strict=True) if path.is_file() else None
    except (OSError, RuntimeError, ValueError):
        return None


def _fleet_profile():
    path = _fleet_profile_path()
    try:
        st = path.stat()
        local_path = _fleet_profile_local_path(path)
        local_key = None
        if local_path is not None:
            lst = local_path.stat()
            local_key = (str(local_path), lst.st_mtime_ns, lst.st_size)
        key = (str(path), st.st_mtime_ns, st.st_size, local_key)
        if _FLEET_PROFILE_CACHE['key'] == key and _FLEET_PROFILE_CACHE['data'] is not None:
            return _FLEET_PROFILE_CACHE['data']
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(raw, dict) or raw.get('schema_version') != 1:
            raise ValueError('invalid fleet_profile schema_version')
        if local_path is not None:
            try:
                ov = json.loads(local_path.read_text(encoding='utf-8-sig'))
                if isinstance(ov, dict):
                    raw = _deep_merge_local_overlay(raw, ov)
            except (OSError, ValueError, RecursionError):
                pass
        _FLEET_PROFILE_CACHE['key'] = key
        _FLEET_PROFILE_CACHE['data'] = raw
        return raw
    except (OSError, ValueError, RecursionError) as exc:
        if os.environ.get('CAE_FLEET_PROFILE', '').strip():
            raise HarnessError(f'无法读取指定的模型评估快照 {path}: {exc}') from exc
        return {}


def _catalog_rules(prefix):
    rules = _fleet_profile().get('client_catalog_rules')
    entry = rules.get(prefix) if isinstance(rules, dict) else None
    return entry if isinstance(entry, dict) else {}


def _headless_tunables():
    tunables = _fleet_profile().get('runtime_tunables')
    hd = tunables.get('headless_dispatch') if isinstance(tunables, dict) else None
    return hd if isinstance(hd, dict) else {}


def _catalog_max_age_seconds():
    cur_max = _facade.resolve('CATALOG_MAX_AGE_SECONDS', CATALOG_MAX_AGE_SECONDS)
    if cur_max != _DEFAULT_CATALOG_MAX_AGE_SECONDS:
        return cur_max
    days = _headless_tunables().get('catalog_max_age_days')
    if isinstance(days, int) and not isinstance(days, bool) and days > 0:
        return days * 24 * 60 * 60
    return cur_max


GENERAL_PROJECT_CAPABILITIES = (
    'global_rules_R0_R11',
    'lifecycle_hooks',
    'readonly_subagents',
    'cae_harness_probe_assess',
    'cae_harness_task_gate_audit',
    'cae_harness_check_grounding',
    'ccswitch_admin',
)

UPSTREAM_ONLY_CAPABILITIES = (
    'fleet_evolve_full_hygiene_audit',
    'fleet_state_lock',
    'host_global_sync_install_py',
)


def detect_workspace_mode(target_dir=None):
    """识别当前工作区属于通用课题项目（部分功能）还是本配置上游维护仓库（全功能）。"""
    base = Path(target_dir).expanduser().resolve() if target_dir is not None else Path.cwd().resolve()
    if base.is_file():
        base = base.parent
    matched_root = None
    stop_roots = {Path.home().resolve(), Path(tempfile.gettempdir()).resolve()}
    for candidate in (base, *base.parents):
        if candidate in stop_roots:
            break
        if (candidate / 'install.py').is_file() and (candidate / 'template' / 'user-guard' / 'plugin.json').is_file():
            matched_root = candidate
            break
    is_upstream = matched_root is not None
    return {
        'mode': 'upstream_config_repo' if is_upstream else 'general_project',
        'is_upstream_config_repo': is_upstream,
        'inspected_path': str(base),
        'upstream_repo_root': str(matched_root) if matched_root else None,
        'available_capabilities': list(
            GENERAL_PROJECT_CAPABILITIES + UPSTREAM_ONLY_CAPABILITIES
            if is_upstream else GENERAL_PROJECT_CAPABILITIES
        ),
        'upstream_only_capabilities': [] if is_upstream else list(UPSTREAM_ONLY_CAPABILITIES),
    }


def _fast_model_tags(prefix=None):
    if prefix:
        tags = _catalog_rules(prefix).get('fast_tags')
        if isinstance(tags, list) and tags:
            return {str(item).lower() for item in tags if item}
    merged = set()
    for client in ('agy', 'codex'):
        for item in _catalog_rules(client).get('fast_tags') or ():
            if item:
                merged.add(str(item).lower())
    return merged or {'lite', 'mini', 'fast', 'flash'}


def _deep_model_tags(prefix='codex'):
    tags = _catalog_rules(prefix).get('deep_tags')
    return {str(item).lower() for item in tags if item} if isinstance(tags, list) else set()


NON_AI_MODEL_STOPWORDS = {
    'turbulence', 'rans', 'les', 'dns', 'sst', 'kepsilon', 'komega', 'spalart', 'allmaras',
    'epsilon', 'navier', 'stokes', 'euler', 'boltzmann', 'bgk', 'muscl', 'tvd', 'godunov',
    'smagorinsky', 'vreman', 'courant', 'knudsen', 'reynolds', 'prandtl', 'mach',
    'weno', 'cweno', 'eno', 'dg', 'dgsem', 'fvm', 'fem', 'fea', 'fdm', 'cfd', 'cae', 'pde', 'hpc', 'mms', 'eoc', 'gcl', 'eos',
    'riemann', 'roe', 'hll', 'hllc', 'hlle', 'ausm', 'rusanov', 'rk', 'bdf', 'cfl',
    'model', 'models', 'default', 'auto', 'cli', 'lite', 'lightweight',
    'codex', 'antigravity', 'agy', 'openai', 'google', 'gemini', 'gpt',
    'claude', 'cc', 'anthropic', 'dsh', 'harness',
}


PROMPT_MODEL_HINT_PATTERNS = (
    re.compile(
        r'(?:请)?(?:使用|调用|采用|切到|切换至|指定|选用|改用|用)\s*'
        r'((?:混动\s*)?[A-Za-z][A-Za-z0-9._()（） -]{1,40}?|混动(?:路由(?:器)?)?)\s*'
        r'(?:AI\s*)?(?:模型|路由(?:器)?|引擎)',
        re.IGNORECASE,
    ),
    re.compile(r'(?:指定模型|执行模型|目标模型)\s*[:=：]\s*([A-Za-z][A-Za-z0-9._()（）-]{1,40})', re.IGNORECASE),
    re.compile(
        r'(?:请)?(?:使用|调用|采用|切到|切换至|指定|选用|改用|用)\s*'
        r'(?:混动\s*)?(orchestrator(?:\s*[-()（）A-Za-z0-9]+)?)',
        re.IGNORECASE,
    ),
)


PHYSICAL_SUBSTANCE_TAGS = {
    'hydrogen', 'carbon', 'argon', 'neon', 'oxygen', 'nitrogen', 'helium', 'methane', 'air', 'water', 'soot',
}


PHYSICS_MODEL_CONTEXT_RE = re.compile(
    r'(?:计算|模拟|仿真|求解|离散|预测|分析|爆轰|燃烧|反应|组分|流场|传热|热流|'
    r'detonation|combustion|reaction|species|flow|chemistry|flame)',
    re.IGNORECASE,
)


_AGY_AUTH_REQUIRED = re.compile(
    r'\b(?:please (?:sign in|log in|login)|not (?:signed|logged) in|authentication required|'
    r'login required|sign-in required|unauthenticated)\b', re.I)


_QUOTA_EVENT_NAME = re.compile(r'^[0-9a-f]{32}\.json$')


_DEFAULT_MAX_INTEROP_STAGE_BYTES = 64 * 1024 * 1024
MAX_INTEROP_STAGE_BYTES = _DEFAULT_MAX_INTEROP_STAGE_BYTES


def _max_interop_stage_bytes():
    cur_max = _facade.resolve('MAX_INTEROP_STAGE_BYTES', MAX_INTEROP_STAGE_BYTES)
    if cur_max != _DEFAULT_MAX_INTEROP_STAGE_BYTES:
        return cur_max
    mib = _positive_int(_headless_tunables().get('interop_stage_max_mib'))
    return mib * 1024 * 1024 if mib else cur_max


STAGED_PROMPT_SUFFIX = '\n[跨端只读工作区说明] 当前目录已按原相对路径只读镜像目标文件，请直接在当前目录下按相对路径读取。'
_AGENT_INSTRUCTION_FILENAMES = frozenset({
    'AGENTS.MD', 'AGENTS.OVERRIDE.MD', 'CLAUDE.MD', 'CLAUDE.LOCAL.MD', 'GEMINI.MD', 'GEMINI.LOCAL.MD',
})
_STAGED_NEUTRAL_PREFIX = '_cae_readonly_target_'
_STAGED_NEUTRAL_SUFFIX = '.txt'


class HarnessError(RuntimeError):
    def __init__(self, message, status='failed', **details):
        super().__init__(message)
        self.status = status
        self.details = details


class OutputParseError(HarnessError):
    def __init__(self, message, **details):
        super().__init__(message, 'invalid_output', **details)


def _human_policy():
    core = _uguard.get_uguard_core()
    reader = getattr(core, 'read_human_locks', None) if core is not None else getattr(_uguard, 'read_human_locks', None)
    try:
        if not callable(reader):
            raise ValueError('人工锁安全原语缺失，请核对安装')
        return reader()
    except (OSError, ValueError, RecursionError) as exc:
        raise HarnessError(f'人工锁无法核验：{exc}', 'blocked', human_lock_reason='invalid_policy',
                           preflight_blocked=True) from exc


def _enforce_human_locks(engine=None, *, writable=False, channel='cae_harness_headless', round_number=1):
    policy = _human_policy()
    if policy:
        backend = _engine_parts(engine)[0] if engine else None
        core = _uguard.get_uguard_core()
        denial_fn = getattr(core, 'human_lock_denial', None) if core is not None else getattr(_uguard, 'human_lock_denial', None)
        reason = denial_fn(policy, backend, channel, writable, round_number) if callable(denial_fn) else 'invalid_policy'
        if reason:
            raise HarnessError(f'人工锁已阻断此操作（{reason}）', 'blocked', human_lock_reason=reason,
                               human_lock_generation=policy['generation'], preflight_blocked=True)
    return policy


# ════════════════════════════════════════════════════════════════════════════
# ② 基础配置、跨平台路径与 WSL 互操作工具
# ════════════════════════════════════════════════════════════════════════════


def emit_event(event, **fields):
    with _EVENT_LOCK:
        print(json.dumps({'event': event, **fields}, ensure_ascii=False), file=sys.stderr, flush=True)


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, RecursionError):
        return {}


def _top_level_toml(path):
    try:
        text = path.read_text(encoding='utf-8-sig')
        config = tomllib.loads(text)
        return {key: config[key] for key in _CODEX_TOML_KEYS if key in config}
    except (OSError, ValueError):
        return {}


def _positive_int(value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        number = int(value)
        return number if number > 0 else None
    except (TypeError, ValueError):
        return None


_GIT_REPO_ENV_VARS = (
    'GIT_DIR',
    'GIT_WORK_TREE',
    'GIT_INDEX_FILE',
    'GIT_OBJECT_DIRECTORY',
    'GIT_ALTERNATE_OBJECT_DIRECTORIES',
    'GIT_COMMON_DIR',
    'GIT_CEILING_DIRECTORIES',
    'GIT_PREFIX',
)


def _clean_git_env(base_env=None):
    src_env = os.environ if base_env is None else base_env
    return {k: v for k, v in src_env.items() if k not in _GIT_REPO_ENV_VARS}


def _local_command(args, cwd=None):
    run_env = _clean_git_env() if (args and Path(str(args[0])).stem.lower() == 'git') else None
    try:
        proc = subprocess.run(args, cwd=cwd, env=run_env, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HarnessError(f'本地查询无法完成: {args[0]}', stderr=str(exc)) from exc
    if proc.returncode:
        raise HarnessError(f'本地查询失败: {args[0]}')
    return proc.stdout.strip()


def _wsl_path(path, windows=True):
    return _local_command(['wslpath', '-w' if windows else '-u', str(path)])


def _windows_env(var_name):
    var_name = str(var_name)
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', var_name):
        raise HarnessError(f'Windows 环境变量名不合法: {var_name}')
    powershell_exe = shutil.which('powershell.exe')
    if powershell_exe:
        command = [powershell_exe, '-NoProfile', '-NonInteractive', '-Command',
                   f"[Environment]::GetEnvironmentVariable('{var_name}')"]
    else:
        cmd_exe = shutil.which('cmd.exe')
        if not cmd_exe:
            raise HarnessError('未发现 powershell.exe 或 cmd.exe，无法解析 Windows 环境变量')
        command = [cmd_exe, '/d', '/c', 'echo', f'%{var_name}%']
    parent = Path(command[0]).parent
    value = _local_command(command, cwd=str(parent) if parent.is_dir() else None)
    if not value or (not powershell_exe and value == f'%{var_name}%'):
        raise HarnessError(f'无法解析 Windows 环境变量 {var_name}')
    return value


def _is_posix():
    return os.name != 'nt'


def _find_windows_agy_in_wsl():
    if not (_is_posix() and shutil.which('wslpath')):
        return None
    found_exe = shutil.which('agy.exe')
    if found_exe:
        return found_exe
    if shutil.which('cmd.exe'):
        try:
            win_home = Path(_wsl_path(_windows_env('USERPROFILE'), windows=False))
            for candidate in (win_home / '.gemini' / 'bin' / 'agy.exe', win_home / '.local' / 'bin' / 'agy.exe'):
                if candidate.is_file():
                    return str(candidate)
        except (HarnessError, OSError):
            pass
    return None


def _rank_codex_candidates(paths):
    scored = []
    seen = set()
    for item in paths:
        if item is None:
            continue
        p = Path(item)
        key = str(p).lower()
        if key in seen:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            seen.add(key)
            scored.append((st.st_mtime_ns, str(p), p))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in scored]


def _sorted_codex_binaries(root):
    if not root.is_dir():
        return []
    try:
        entries = list(root.rglob('codex.exe'))
    except OSError:
        return []
    return _rank_codex_candidates(entries)


def _parse_codex_package_version(sub_name):
    parts = str(sub_name).split('_')
    return tuple(int(part) for part in parts[1].split('.') if part.isdigit()) if len(parts) > 1 else ()


def _decode_reg_output(raw, reg_exe, reg_cwd):
    if raw.isascii():
        return raw.decode('ascii')
    try:
        cp_proc = subprocess.run(
            [reg_exe, 'query', r'HKLM\SYSTEM\CurrentControlSet\Control\Nls\CodePage', '/v', 'ACP'],
            cwd=reg_cwd, capture_output=True, timeout=5,
        )
        if cp_proc.returncode == 0:
            cp_match = re.search(rb'ACP\s+REG_SZ\s+([0-9]+)', cp_proc.stdout)
            if cp_match:
                acp = cp_match.group(1).decode('ascii')
                return raw.decode('utf-8' if acp == '65001' else f'cp{acp}')
    except (LookupError, OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        return None


def _find_windows_codex_package_cli():
    key_path = r'Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages'
    if _is_posix():
        reg_exe = shutil.which('reg.exe')
        if not (reg_exe and shutil.which('wslpath')):
            return None
        try:
            reg_parent = Path(reg_exe).parent
            reg_cwd = str(reg_parent) if reg_parent.is_dir() else None
            proc = subprocess.run(
                [reg_exe, 'query', r'HKCU' + '\\' + key_path, '/s', '/v', 'PackageRootFolder'],
                cwd=reg_cwd,
                capture_output=True, timeout=5,
            )
            if proc.returncode != 0:
                return None
            text = _decode_reg_output(proc.stdout, reg_exe, reg_cwd)
            if not text:
                return None
            locations = []
            current_sub = ''
            for raw_line in text.splitlines():
                line = raw_line.strip()
                if line.upper().startswith('HKEY_CURRENT_USER\\'):
                    current_sub = line.rsplit('\\', 1)[-1].strip()
                elif current_sub.lower().startswith('openai.codex_') and 'REG_SZ' in line and 'PackageRootFolder' in line:
                    loc = line.split('REG_SZ', 1)[1].strip()
                    if loc:
                        locations.append((_parse_codex_package_version(current_sub), loc))
            for _, win_loc in sorted(locations, reverse=True):
                try:
                    wsl_loc = Path(_wsl_path(win_loc, windows=False))
                    cli = wsl_loc / 'app' / 'resources' / 'codex.exe'
                    if cli.is_file():
                        return cli
                except (HarnessError, OSError):
                    continue
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        return None
    try:
        import winreg
        locations = []
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as root_key:
            count = winreg.QueryInfoKey(root_key)[0]
            for idx in range(count):
                try:
                    sub_name = winreg.EnumKey(root_key, idx)
                except OSError:
                    continue
                if not sub_name.lower().startswith('openai.codex_'):
                    continue
                try:
                    with winreg.OpenKey(root_key, sub_name) as sub_key:
                        loc, _ = winreg.QueryValueEx(sub_key, 'PackageRootFolder')
                except OSError:
                    continue
                if isinstance(loc, str) and loc.strip():
                    locations.append((_parse_codex_package_version(sub_name), loc.strip()))
        for _, location in sorted(locations, reverse=True):
            try:
                cli = Path(location) / 'app' / 'resources' / 'codex.exe'
                if cli.is_file():
                    return cli
            except (OSError, ValueError):
                continue
    except (ImportError, OSError, ValueError):
        pass
    return None


def _find_binary(name):
    if name == 'claude':
        return _find_claude()
    if name == 'dsh':
        return _find_dsh()
    override = os.environ.get('CAE_' + name.upper() + '_BINARY')
    if override:
        candidate = Path(override).expanduser()
        found = shutil.which(override) or (str(candidate) if candidate.is_file() else None)
        if not found:
            raise HarnessError(f'指定的 {name} 程序不存在')
        return found
    home = Path.home()
    is_posix = _is_posix()

    def _codex_standalone(user_home, *, windows):
        exe = 'codex.exe' if windows else 'codex'
        return (
            user_home / '.local' / 'share' / 'codex-package' / 'bin' / exe,
            user_home / '.local' / 'bin' / exe,
            user_home / '.cargo' / 'bin' / exe,
        )

    if name == 'codex':
        for standalone in _codex_standalone(home, windows=not is_posix):
            if standalone.is_file():
                return str(standalone)

    found = shutil.which(name)
    if found and is_posix and re.match(r'^/mnt/[a-z]/', Path(found).as_posix().lower()):
        found = None
    if found and Path(found).suffix.lower() not in ('.cmd', '.bat'):
        if name == 'codex' and not is_posix:
            local_app = Path(os.environ.get('LOCALAPPDATA') or (home / 'AppData' / 'Local'))
            codex_bin_root = local_app / 'OpenAI' / 'Codex' / 'bin'
            found_path = Path(found)
            found_norm = found_path.as_posix().lower()
            is_alias_stub = '/microsoft/windowsapps/' in found_norm
            try:
                in_desktop_bin = found_path.resolve().is_relative_to(codex_bin_root.resolve())
            except OSError:
                in_desktop_bin = False
            in_winapps = '/windowsapps/' in found_norm
            if in_desktop_bin or in_winapps:
                pkg_cli = _find_windows_codex_package_cli() if not os.environ.get('CAE_CODEX_HOME') else None
                real_found = found_path if not is_alias_stub else None
                ranked = _rank_codex_candidates([*_sorted_codex_binaries(codex_bin_root), pkg_cli, real_found])
                if ranked:
                    return str(ranked[0])
                if is_alias_stub:
                    found = None
        if found:
            return found
    candidates = [home / '.gemini' / 'bin' / ('agy' if is_posix else 'agy.exe')] if name == 'agy' else []
    if name == 'codex' and not is_posix:
        local_app = Path(os.environ.get('LOCALAPPDATA') or (home / 'AppData' / 'Local'))
        pkg_cli = _find_windows_codex_package_cli() if not os.environ.get('CAE_CODEX_HOME') else None
        candidates.extend(_rank_codex_candidates([*_sorted_codex_binaries(local_app / 'OpenAI' / 'Codex' / 'bin'), pkg_cli]))
    candidates.append(home / '.local' / 'bin' / (name if is_posix else name + '.exe'))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    if name == 'codex' and is_posix and shutil.which('wslpath'):
        win_desktop_bins = []
        if shutil.which('cmd.exe'):
            try:
                win_profile = _windows_env('USERPROFILE')
                if win_profile:
                    win_home = Path(_wsl_path(win_profile, windows=False))
                    for standalone in _codex_standalone(win_home, windows=True):
                        if standalone.is_file():
                            return str(standalone)
            except (HarnessError, OSError):
                pass
            try:
                local_app = Path(_wsl_path(_windows_env('LOCALAPPDATA'), windows=False))
                win_desktop_bins = _sorted_codex_binaries(local_app / 'OpenAI' / 'Codex' / 'bin')
            except (HarnessError, OSError):
                pass
        found_exe = shutil.which('codex.exe')
        found_norm = Path(found_exe).as_posix().lower() if found_exe else ''
        is_alias_stub = '/microsoft/windowsapps/' in found_norm
        in_managed = ('/windowsapps/' in found_norm) or ('/openai/codex/bin/' in found_norm)
        if found_exe and not in_managed:
            return found_exe
        pkg_cli = _find_windows_codex_package_cli() if not os.environ.get('CAE_CODEX_HOME') else None
        real_found = found_exe if (found_exe and not is_alias_stub) else None
        ranked = _rank_codex_candidates([*win_desktop_bins, pkg_cli, real_found])
        if ranked:
            return str(ranked[0])
        if real_found:
            return real_found
    if name == 'agy':
        win_agy = _find_windows_agy_in_wsl()
        if win_agy:
            return win_agy
    return None


def _find_windows_claude_in_wsl():
    if not (_is_posix() and shutil.which('wslpath')):
        return None
    found = shutil.which('claude.exe')
    if found:
        return found
    try:
        win_home = Path(_wsl_path(_windows_env('USERPROFILE'), windows=False))
        candidate = win_home / '.local/bin/claude.exe'
        return str(candidate) if candidate.is_file() else None
    except (HarnessError, OSError):
        return None


def _find_claude():
    override = os.environ.get('CAE_CLAUDE_BINARY')
    if override:
        candidate = Path(override).expanduser()
        found = shutil.which(override) or (str(candidate) if candidate.is_file() else None)
        if not found:
            raise HarnessError('指定的 claude 程序不存在')
        return found
    found = shutil.which('claude')
    candidate = Path.home() / '.local/bin' / ('claude' if _is_posix() else 'claude.exe')
    if found and not (not _is_posix() and Path(found).suffix.lower() in ('.cmd', '.bat') and candidate.is_file()):
        return found
    if candidate.is_file():
        return str(candidate)
    return _find_windows_claude_in_wsl()


def _find_windows_dsh_in_wsl():
    if not (_is_posix() and shutil.which('wslpath')):
        return None
    candidates = [Path('/mnt/c/Program Files/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd')]
    try:
        win_home = Path(_wsl_path(_windows_env('USERPROFILE'), windows=False))
        candidates.insert(0, win_home / 'AppData/Local/Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd')
    except (HarnessError, OSError):
        pass
    return next((str(path) for path in candidates if path.is_file()), None)


def _find_dsh():
    override = os.environ.get('CAE_DSH_BINARY')
    if override:
        candidate = Path(override).expanduser()
        found = shutil.which(override) or (str(candidate) if candidate.is_file() else None)
        if not found:
            raise HarnessError('指定的 dsh 程序不存在')
        return found
    found = shutil.which('dsh')
    if found:
        return found
    if _is_posix():
        candidates = (Path.home() / '.local/bin/dsh', Path('/usr/local/bin/dsh'),
                      Path('/opt/DeepSeek Harness/resources/runtime/cli/bin/dsh'))
    else:
        candidates = (Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local') /
                      'Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd',
                      Path(os.environ.get('ProgramFiles') or 'C:/Program Files') /
                      'DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd')
    return next((str(path) for path in candidates if path.is_file()), None) or _find_windows_dsh_in_wsl()


def _claude_home(binary):
    interop = bool(binary and _is_posix() and binary.lower().endswith('.exe'))
    if os.environ.get('CAE_CLAUDE_HOME'):
        return Path(os.environ['CAE_CLAUDE_HOME']).expanduser(), interop
    if interop:
        win_home = Path(_wsl_path(_windows_env('USERPROFILE'), windows=False))
        return win_home / '.claude', True
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude').expanduser(), False


def _dsh_home(binary):
    interop = bool(binary and _is_posix() and Path(binary).suffix.lower() in ('.exe', '.cmd', '.bat'))
    if os.environ.get('CAE_DSH_HOME'):
        return Path(os.environ['CAE_DSH_HOME']).expanduser(), interop
    if interop:
        win_home = Path(_wsl_path(_windows_env('USERPROFILE'), windows=False))
        return win_home / '.dsh', True
    return Path(os.environ.get('DSH_HOME') or Path.home() / '.dsh').expanduser(), False


def _codex_home(binary):
    interop = bool(binary and _is_posix() and binary.lower().endswith('.exe'))
    if os.environ.get('CAE_CODEX_HOME'):
        return Path(os.environ['CAE_CODEX_HOME']).expanduser(), interop
    if interop:
        for parent in Path(binary).parents:
            if parent.name.lower() == 'appdata':
                return parent.parent / '.codex', True
        windows_home = _windows_env('USERPROFILE')
        return Path(_wsl_path(Path(windows_home), windows=False)) / '.codex', True
    return Path(os.environ.get('CODEX_HOME') or str(Path.home() / '.codex')).expanduser(), False


def _agy_home(binary):
    interop = bool(binary and _is_posix() and binary.lower().endswith('.exe'))
    if os.environ.get('CAE_AGY_HOME'):
        return Path(os.environ['CAE_AGY_HOME']).expanduser(), interop
    if interop:
        for parent in Path(binary).parents:
            if parent.name.lower() == '.gemini':
                return parent, True
        windows_home = _windows_env('USERPROFILE')
        return Path(_wsl_path(Path(windows_home), windows=False)) / '.gemini', True
    return Path.home() / '.gemini', False


_SESSION_ID_ENV_VARS = (
    'AGY_CONVERSATION_ID',
    'ANTIGRAVITY_CONVERSATION_ID',
    'CLAUDE_SESSION_ID',
    'CODEX_THREAD_ID',
    'DSH_SESSION_ID',
    'CAE_SESSION_ID',
)
_CHILD_SCRUB_SESSION_ENV_VARS = (
    *_SESSION_ID_ENV_VARS,
    'ANTIGRAVITY_AGENT',
    'ANTIGRAVITY_APP_DATA_DIR',
    'CODEX_CI',
    'CLAUDECODE',
    'CLAUDE_CODE_ENTRYPOINT',
    'DSH_PROFILE',
    'CAE_HARNESS_CALLER',
)


def resolve_caller(value):
    raw = str(value or '').strip().lower()
    if raw == 'auto':
        explicit_env = os.environ.get('CAE_HARNESS_CALLER', '').strip().lower()
        if explicit_env:
            raw = explicit_env
        elif any(os.environ.get(k, '').strip() for k in ('ANTIGRAVITY_AGENT', 'ANTIGRAVITY_CONVERSATION_ID', 'AGY_CONVERSATION_ID', 'ANTIGRAVITY_APP_DATA_DIR')):
            raw = 'antigravity'
        elif any(os.environ.get(k, '').strip() for k in ('CODEX_THREAD_ID', 'CODEX_CI')):
            raw = 'codex'
        elif any(os.environ.get(k, '').strip() for k in ('CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_SESSION_ID')):
            raw = 'claude'
        elif any(os.environ.get(k, '').strip() for k in ('DSH_SESSION_ID', 'DSH_PROFILE')):
            raw = 'dsh'
        else:
            raw = ''
    raw = {'cc': 'claude', 'agy': 'antigravity'}.get(raw, raw)
    return raw if raw in ('codex', 'antigravity', 'claude', 'dsh') else 'caller'


def _engine_parts(spec):
    prefix, _, model = spec.partition(':')
    prefix = 'claude' if prefix == 'cc' else prefix
    if prefix not in ('codex', 'agy', 'claude', 'dsh'):
        raise HarnessError('本协作机制仅支持 agy、codex、claude (cc) 和 dsh 后端')
    if model == '1m':
        emit_event('deprecated_model_alias', engine=prefix, alias='1m', replacement='default')
        model = 'default'
    return prefix, model if model and model != 'default' else ''


def _confirmation_tunables():
    return _fleet_profile().get('runtime_tunables', {}).get('dispatch_confirmation', {})


def _subscription_model(model_slug, prefix=None):
    key = re.sub(r'\[1m\]$', '', str(model_slug or '').strip(), flags=re.I).lower()
    if not key:
        return {}
    norm_prefix = ({'cc': 'claude', 'antigravity': 'agy'}.get(str(prefix).strip().lower(), str(prefix).strip().lower())
                   if prefix else None)
    models = _fleet_profile().get('subscription_matrix', {}).get('models', {})
    if not isinstance(models, dict):
        return {}

    def _lookup_key(target_key):
        fallback = {}
        for slug, record in models.items():
            if not isinstance(record, dict):
                continue
            if re.sub(r'\[1m\]$', '', str(slug), flags=re.I).lower() != target_key:
                continue
            if not norm_prefix:
                return record
            rec_agent_raw = str(record.get('agent') or '').strip().lower()
            rec_agent = {'cc': 'claude', 'antigravity': 'agy'}.get(rec_agent_raw, rec_agent_raw)
            if rec_agent == norm_prefix:
                return record
            if not rec_agent and not fallback:
                fallback = record
        return fallback

    exact = _lookup_key(key)
    if exact:
        return exact
    if norm_prefix == 'agy' or norm_prefix is None:
        from . import catalog as _catalog
        family_base = _catalog._agy_slug_tier(key)[0]
        if family_base and family_base != key:
            fam_rec = _lookup_key(family_base)
            if fam_rec and (
                norm_prefix == 'agy'
                or {'cc': 'claude', 'antigravity': 'agy'}.get(
                    str(fam_rec.get('agent') or '').strip().lower(),
                    str(fam_rec.get('agent') or '').strip().lower(),
                ) == 'agy'
            ):
                return fam_rec
    return {}


def _is_subscription_enabled(prefix, model_slug=None):
    matrix = _fleet_profile().get('subscription_matrix', {})
    return (matrix.get('agents', {}).get(prefix, {}).get('enabled') is not False
            and _subscription_model(model_slug, prefix).get('enabled') is not False)


def _require_subscription(prefix, model_slug=None):
    if not _is_subscription_enabled(prefix, model_slug):
        raise HarnessError(f'{prefix}:{model_slug or "default"} 已在 fleet_profile.json 中停用',
                           'subscription_disabled')


def _is_lightweight(prefix, slug):
    from . import catalog as _catalog
    return bool(_subscription_model(slug, prefix).get('lightweight')
                or _catalog._tokens_lower(slug) & _fast_model_tags(prefix))


def _recent_rollout_events(info):
    home = info.get('config_home')
    if not home:
        return
    count = _positive_int(_confirmation_tunables().get('codex_rollout_scan_files')) or 5
    try:
        paths = sorted((Path(home) / 'sessions').rglob('rollout-*.jsonl'),
                       key=lambda path: path.stat().st_mtime, reverse=True)[:count]
        events = []
        for path in paths:
            with path.open('rb') as stream:
                stream.seek(0, 2)
                start = max(0, stream.tell() - 256 * 1024)
                stream.seek(start)
                if start:
                    stream.readline()
                lines = stream.read().decode('utf-8', errors='replace').splitlines()
            for line in reversed(lines):
                try:
                    event = json.loads(line)
                    if isinstance(event, dict):
                        try:
                            stamp = datetime.datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00'))
                            if stamp.tzinfo is None:
                                stamp = stamp.replace(tzinfo=datetime.timezone.utc)
                            stamp = stamp.timestamp()
                        except (KeyError, AttributeError, TypeError, ValueError):
                            stamp = path.stat().st_mtime
                        events.append((stamp, event))
                except ValueError:
                    continue
        for _, event in sorted(events, key=lambda item: item[0], reverse=True):
            yield event
    except OSError:
        return


def _loopback_router_alive(base_url):
    try:
        url = urlsplit(base_url)
        if url.hostname not in ('127.0.0.1', 'localhost', '::1') or not url.port:
            return False
        # The health request must never follow an external redirect.
        import http.client
        connection = http.client.HTTPConnection(url.hostname, url.port, timeout=1.5)
        try:
            connection.request('GET', '/__router/health')
            response = connection.getresponse()
            return response.status == 200 and json.loads(response.read()).get('ok') is True
        finally:
            connection.close()
    except (OSError, ValueError, AttributeError):
        return False


_DEFAULT_CLAUDE_ROUTER_ROUTES = [{'prefix': 'deepseek', 'key_from_card': 'DeepSeek'}]


def _load_claude_router_config(config_home, *, require_valid_file=False, interop=False):
    router_dir = Path(config_home or Path.home() / '.claude') / 'router'
    primary = router_dir / 'router.json'
    platform_cfg = router_dir / ('router.windows.json' if (os.name == 'nt' or interop) else 'router.wsl.json')
    cfg_path = primary if primary.exists() else (platform_cfg if platform_cfg.exists() else primary)
    if cfg_path.exists():
        try:
            if _is_link(cfg_path) or not cfg_path.is_file():
                raise ValueError('invalid router config file')
            raw = json.loads(cfg_path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            if require_valid_file:
                raise HarnessError('Claude Code 路由配置格式无效，请检查 router/router.json') from exc
            raw = None
    else:
        if require_valid_file:
            raise HarnessError('Claude Code 路由配置格式无效，请检查 router/router.json')
        raw = {}
    if raw is None:
        if require_valid_file:
            raise HarnessError('Claude Code 路由配置格式无效，请检查 router/router.json')
        raw = {}
    if not isinstance(raw, dict) or not isinstance(raw.get('routes', []), list):
        if require_valid_file:
            raise HarnessError('Claude Code 路由配置格式无效，请检查 router/router.json')
        return {'default_key_from_card': 'Kimi', 'routes': list(_DEFAULT_CLAUDE_ROUTER_ROUTES)}
    merged = {'default_key_from_card': 'Kimi', 'routes': list(_DEFAULT_CLAUDE_ROUTER_ROUTES)}
    merged.update(raw)
    return merged


def _resolve_claude_router_card(cfg, raw_model):
    model = str(raw_model or '').strip()
    claude_aliases = {str(k).lower(): str(v) for k, v in (_catalog_rules('claude').get('alias_map') or {}).items()}
    if model.lower() in claude_aliases:
        model = claude_aliases[model.lower()]
    card = cfg.get('default_key_from_card')
    for route in cfg.get('routes', []):
        if isinstance(route, dict) and route.get('prefix') and model.lower().startswith(str(route['prefix']).lower()):
            card = route.get('key_from_card') or card
            break
    return card


def _claude_card_quota(info, model_slug):
    interop = bool(info.get('windows_interop'))
    cfg = _load_claude_router_config(info.get('config_home'), interop=interop)
    raw_db = os.environ.get('CAE_CCSWITCH_DB') or cfg.get('ccswitch_db') or '~/.cc-switch/cc-switch.db'
    db_str = str(raw_db)
    try:
        if interop and not os.environ.get('CAE_CCSWITCH_DB') and info.get('config_home'):
            if db_str.startswith('~/'):
                db = Path(info['config_home']).parent / db_str[2:]
            elif ntpath.isabs(db_str) and not posixpath.isabs(db_str):
                db = Path(_wsl_path(Path(db_str), windows=False))
            else:
                db = Path(db_str).expanduser()
        else:
            db = Path(db_str).expanduser()
    except (OSError, RuntimeError, ValueError):
        return {}
    if not db.is_file():
        return {}
    card = None
    if info.get('uses_local_router') or info.get('llm_source') == 'local_router':
        card = _resolve_claude_router_card(cfg, model_slug or info.get('model') or '')
    try:
        with contextlib.closing(sqlite3.connect(db.absolute().as_uri() + '?mode=ro', uri=True, timeout=2)) as con:
            con.row_factory = sqlite3.Row
            rows = con.execute("SELECT * FROM providers WHERE app_type='claude'").fetchall()
            row = next((dict(row) for row in rows if (row['name'] == card if card else row['is_current'] == 1)), None)
            if not row:
                return {}
            meta = json.loads(row.get('meta') or '{}')
            if not isinstance(meta, dict):
                meta = {}
            usage = meta.get('usage_script') or meta.get('usageScript')
            if not isinstance(usage, dict):
                usage = {}
            result = {'quota_scheme': usage.get('templateType') or 'ccswitch_card_dependent', 'quota_exceeded': False}
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'usage_daily_rollups' in tables:
                # Select only known cost/date columns; never evaluate metadata as SQL.
                columns = {r[1] for r in con.execute('PRAGMA table_info(usage_daily_rollups)')}
                date_col = next((c for c in ('date', 'day', 'usage_date') if c in columns), None)
                cost_col = next((c for c in ('total_cost_usd', 'cost_usd', 'total_cost') if c in columns), None)
                if date_col and cost_col and 'provider_id' in columns:
                    today = datetime.date.today().isoformat()
                    for period, prefix in (('daily', today), ('monthly', today[:7])):
                        limit = meta.get(f'limit_{period}_usd', row.get(f'limit_{period}_usd'))
                        try:
                            limit = float(limit or 0)
                        except (TypeError, ValueError):
                            continue
                        if limit > 0:
                            amount = con.execute(f'SELECT SUM("{cost_col}") FROM usage_daily_rollups '
                                                 f'WHERE provider_id=? AND "{date_col}" LIKE ?',
                                                 (row['id'], prefix + '%')).fetchone()[0] or 0
                            result['quota_exceeded'] |= float(amount) >= limit
                            result['quantitative_quota_known'] = True
            return result
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError):
        return {}


def _parse_used_percent(raw):
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if text.endswith('%'):
            text = text[:-1].strip()
        if not text:
            return None
        raw = text
    try:
        val = float(raw)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(val) or val < 0:
        return None
    return val


def _agy_usage_group_key(model_slug):
    slug = str(model_slug or '').strip().lower()
    if slug and re.search(r'(?:claude|sonnet|opus|haiku|\bgpt\b|\boss\b)', slug):
        return 'third_party'
    return 'gemini'


def _read_agy_usage_snapshot(info, now=None):
    if not isinstance(info, dict):
        return None
    snap = None
    online = info.get('online_quota_snapshot')
    if isinstance(online, dict) and online.get('source') == 'agy_usage_cli':
        snap = online
    else:
        home = info.get('config_home')
        if home:
            home_path = Path(home)
            cache_file = home_path / 'antigravity-cli' / 'cache' / 'cae_usage_cache.json'
            try:
                if (cache_file.is_file() and not _is_link(cache_file)
                        and not any(_is_link(p) for p in cache_file.parents if home_path in p.parents)):
                    data = _read_json(cache_file)
                    if isinstance(data, dict) and data.get('source') == 'agy_usage_cli':
                        snap = data
            except OSError:
                snap = None
    if not isinstance(snap, dict):
        return None
    try:
        ttl = float(_confirmation_tunables().get('agy_usage_cache_ttl_sec', 14400))
    except (ValueError, TypeError):
        ttl = 14400.0
    if not math.isfinite(ttl) or ttl <= 0:
        ttl = 14400.0
    fetched_ts = None
    raw_epoch = snap.get('fetched_at_epoch')
    if not isinstance(raw_epoch, bool) and isinstance(raw_epoch, (int, float)) and math.isfinite(float(raw_epoch)):
        fetched_ts = float(raw_epoch)
    else:
        raw_iso = snap.get('fetched_at')
        if isinstance(raw_iso, str) and raw_iso.strip():
            try:
                dt = datetime.datetime.fromisoformat(raw_iso.strip().replace('Z', '+00:00'))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                fetched_ts = dt.timestamp()
            except (ValueError, OverflowError, OSError):
                fetched_ts = None
    if fetched_ts is None:
        return None
    now_ts = time.time() if now is None else float(now)
    if (now_ts - fetched_ts) > ttl or (fetched_ts - now_ts) > 300:
        return None
    return snap


def inspect_backend_quota_and_availability(prefix, info, model_slug=None, redact_usage=False, *, ignore_cooldown=False):
    matrix = _fleet_profile().get('subscription_matrix', {})
    scheme = (_subscription_model(model_slug, prefix).get('quota_scheme')
              or matrix.get('agents', {}).get(prefix, {}).get('quota_scheme') or 'unknown')
    enabled = _is_subscription_enabled(prefix, model_slug)
    reason = None if enabled else 'subscription_disabled'
    exceeded, reset, percentages = False, None, []
    warn_items = []
    plan_type = None
    quantitative_known = False
    conf_tunables = _confirmation_tunables()
    block = float(conf_tunables.get('quota_block_percent', 100))
    try:
        warn_val = float(conf_tunables.get('quota_warn_percent', 80.0))
        warn_threshold = warn_val if (math.isfinite(warn_val) and 0 < warn_val < block) else None
    except (ValueError, TypeError):
        warn_threshold = None
    if prefix == 'codex':
        for event in _recent_rollout_events(info):
            payload = event.get('payload') or event
            rate = payload.get('rate_limits') or event.get('rate_limits')
            if not isinstance(rate, dict):
                continue
            plan_type = rate.get('plan_type')
            any_expired_window = False
            any_active_window = False
            for name in ('primary', 'secondary'):
                window = rate.get(name)
                if not isinstance(window, dict):
                    continue
                try:
                    resets = float(window['resets_at']) if window.get('resets_at') is not None else None
                    if resets is not None and not math.isfinite(resets):
                        resets = None
                except (ValueError, TypeError):
                    resets = None
                expired = resets is not None and time.time() >= resets
                any_expired_window |= expired
                any_active_window |= not expired
                if not expired and resets is not None:
                    reset = min(reset or resets, resets)
                exceeded |= not expired and bool(window.get('rate_limit_reached_type')
                             or window.get('spend_control_reached'))
                try:
                    used = float(window['used_percent'])
                    if not math.isfinite(used) or used < 0:
                        continue
                    if expired:
                        used = 0.0
                except (KeyError, ValueError, TypeError):
                    continue
                label = {300: '5h_window', 10080: 'weekly_window'}.get(window.get('window_minutes'), name)
                percentages.append(f'{label}:{used:g}%')
                blocked = not expired and used >= block
                exceeded |= blocked
                if not expired and not blocked and warn_threshold is not None and used >= warn_threshold:
                    warn_items.append((label, used))
            top_flag = bool(rate.get('rate_limit_reached_type') or rate.get('spend_control_reached'))
            if top_flag and (not any_expired_window and (any_active_window or not percentages)):
                exceeded = True
            break
        quantitative_known = bool(percentages)
    elif prefix == 'agy':
        snap = _read_agy_usage_snapshot(info)
        if isinstance(snap, dict):
            gkey = _agy_usage_group_key(model_slug)
            groups = snap.get('groups')
            windows = {}
            if isinstance(groups, dict) and isinstance(groups.get(gkey), dict) and isinstance(groups[gkey].get('windows'), dict):
                windows = groups[gkey]['windows']
            elif gkey == 'gemini' and isinstance(snap.get('windows'), dict):
                windows = snap['windows']
            ordered_labels = [k for k in ('5h_window', 'weekly_window') if k in windows]
            ordered_labels.extend(k for k in windows if k not in ordered_labels)
            now_ts = time.time()
            for label in ordered_labels:
                win_data = windows.get(label)
                if not isinstance(win_data, dict) or bool(win_data.get('disabled')):
                    continue
                try:
                    raw_resets = win_data.get('resets_at')
                    if isinstance(raw_resets, bool) or raw_resets is None:
                        resets = None
                    else:
                        resets = float(raw_resets)
                        if not math.isfinite(resets) or resets <= 0:
                            resets = None
                        elif resets.is_integer():
                            resets = int(resets)
                except (ValueError, TypeError):
                    resets = None
                expired = resets is not None and now_ts >= resets
                if not expired and resets is not None:
                    reset = min(reset or resets, resets)
                raw_used = win_data.get('used_pct') if 'used_pct' in win_data else win_data.get('used_percent')
                used = _parse_used_percent(raw_used)
                if used is None:
                    continue
                if expired:
                    used = 0.0
                percentages.append(f'{label}:{used:g}%')
                blocked = not expired and used >= block
                exceeded |= blocked
                if not expired and not blocked and warn_threshold is not None and used >= warn_threshold:
                    warn_items.append((label, used))
            quantitative_known = bool(percentages)
    elif prefix == 'claude':
        card = _claude_card_quota(info, model_slug)
        scheme = card.get('quota_scheme') or scheme
        exceeded = card.get('quota_exceeded', False)
        quantitative_known = card.get('quantitative_quota_known', False)
        if info.get('uses_local_router') or info.get('llm_source') == 'local_router':
            from . import catalog as _catalog
            router_ok = _catalog._probe_router_health(info) if info.get('windows_interop') else _loopback_router_alive(info.get('base_url', ''))
            if not router_ok:
                reason = reason or 'local_router_unavailable'
    from . import catalog as _catalog
    cooldown = None if ignore_cooldown else _catalog._active_quota_record(prefix, info)
    if cooldown:
        exceeded = True
        reset = cooldown.get('cooldown_until') or cooldown.get('cooldown_until_epoch') or cooldown.get('resets_at') or reset
    if exceeded:
        reason = reason or 'quota_exhausted'
    if not info.get('available'):
        reason = reason or 'backend_unavailable'
    if prefix in ('claude', 'dsh') and not info.get('llm_configured'):
        reason = reason or 'credentials_unconfigured'
    label = ('quota_exceeded' if exceeded else 'within_quota' if quantitative_known
             else 'no_local_cooldown (remaining_unknown)')
    summary = f'{scheme}:{label}'
    if percentages and not redact_usage:
        summary += ' ' + ', '.join(percentages)
    if reset is not None:
        summary += f' resets_at={reset}'
    result = {'currently_available': reason is None, 'unavailable_reason': reason,
              'subscription_enabled': enabled, 'quota_scheme': scheme, 'quota_exceeded': bool(exceeded),
              'quota_summary': summary, 'resets_at': reset}
    if warn_items and not exceeded:
        if redact_usage:
            result['quota_warning'] = f'{prefix} 订阅窗口占用接近上限，建议非必要重任务分流至其他可用后端'
        else:
            detail_parts = [
                f'{lbl} 已用 {used_v:g}%（剩余 {max(0.0, round(100.0 - used_v, 1)):g}%）'
                for lbl, used_v in warn_items
            ]
            hint = '建议非必要重任务优先分流至 Codex 或 DSH' if prefix == 'agy' else '建议非必要重任务优先分流至其他可用后端'
            result['quota_warning'] = f'{prefix} 额度紧张：' + '，'.join(detail_parts) + '；' + hint
    if plan_type is not None and not redact_usage:
        result['plan_type'] = plan_type
    if cooldown:
        result['cooldown_until'] = reset
    return result


def _peer_auto_ready(backends, name, *, ignore_cooldown=False, allow_lightweight=False):
    from . import catalog as _catalog
    info = backends.get(name, {})
    if name == 'claude' and info.get('uses_local_router') is True and info.get('router_alive') is False:
        return False
    if (not allow_lightweight and name == 'claude' and info.get('llm_source') != 'local_router'
            and _is_lightweight('claude', info.get('model'))):
        return False
    return bool(_is_subscription_enabled(name, info.get('model'))
                and (ignore_cooldown or not _catalog._active_quota_record(name, info))
                and info.get('available') and (name not in ('claude', 'dsh') or info.get('llm_configured')))


def _isolation_supports_backend(prefix, isolation=''):
    iso = str(isolation or '').strip().lower()
    if iso == 'clean_room':
        return prefix != 'agy'
    if iso == 'hooks_only':
        return prefix not in ('agy', 'dsh')
    return True


def _resolve_role_engine(backends, caller, role_spec, prompt_text='', *, ignore_cooldown=False, isolation=''):
    from . import catalog as _catalog
    role_name = role_spec.split(':', 1)[1].strip().lower()
    roles = _fleet_profile().get('roles')
    role_cfg = roles.get(role_name) if isinstance(roles, dict) else None
    candidates = role_cfg.get('candidates') if isinstance(role_cfg, dict) else None
    if not isinstance(candidates, list) or not candidates:
        raise HarnessError(f'未知或未配置的角色槽位: {role_name!r}（支持 role:math、role:code、role:review、role:fast、role:orchestrator）')
    negated = _catalog._extract_negated_backends(prompt_text)
    caller_backend = {'antigravity': 'agy', 'codex': 'codex', 'claude': 'claude', 'dsh': 'dsh'}.get(resolve_caller(caller))
    parsed = []
    for raw_cand in candidates:
        if not isinstance(raw_cand, str) or ':' not in raw_cand:
            continue
        cand_prefix, _ = _engine_parts(raw_cand)
        if (cand_prefix not in negated
                and _isolation_supports_backend(cand_prefix, isolation)
                and _is_subscription_enabled(cand_prefix)):
            try:
                candidate_profile = _catalog.resolve_execution_profile(backends, raw_cand)
                if (cand_prefix == 'claude' and _catalog._per_backend_role_target(cand_prefix, _engine_parts(raw_cand)[1]) != 'fast'
                        and (_is_lightweight('claude', candidate_profile.get('model'))
                             or not _is_subscription_enabled(cand_prefix, candidate_profile.get('model')))):
                    continue
            except HarnessError:
                continue
            parsed.append((cand_prefix, raw_cand))
    if not parsed:
        if isolation:
            raise HarnessError(f'隔离模式 {isolation} 下角色 {role_name} 无兼容的候选后端，请改用兼容客户端或调整 --isolation')
        raise HarnessError(f'提示词已排除角色 {role_name} 的全部候选后端，请显式指定 --engine/--worker')
    ready_peers = [spec for prefix, spec in parsed if prefix != caller_backend
                   and _peer_auto_ready(backends, prefix, ignore_cooldown=ignore_cooldown, allow_lightweight=(role_name == 'fast'))]
    if ready_peers:
        return ready_peers[0]
    ready_any = [spec for prefix, spec in parsed if _peer_auto_ready(backends, prefix, ignore_cooldown=ignore_cooldown, allow_lightweight=(role_name == 'fast'))]
    if ready_any:
        return ready_any[0]
    avail_any = [spec for prefix, spec in parsed if backends.get(prefix, {}).get('available')
                 and (ignore_cooldown or not _catalog._active_quota_record(prefix, backends[prefix]))]
    if avail_any:
        return avail_any[0]
    if not ignore_cooldown:
        cooled_pair = next(
            ((p, _catalog._active_quota_record(p, backends.get(p, {}))) for p, _ in parsed
             if backends.get(p, {}).get('available') and _catalog._active_quota_record(p, backends.get(p, {}))),
            None,
        ) or next(
            ((p, _catalog._active_quota_record(p, backends.get(p, {}))) for p, _ in parsed
             if _catalog._active_quota_record(p, backends.get(p, {}))),
            None,
        )
        if cooled_pair:
            cooled_p, cooled_rec = cooled_pair
            raise HarnessError('角色候选均不可用或处于配额冷却', 'quota_exhausted', preflight_blocked=True,
                               **_catalog._quota_user_choices(cooled_p, cooled_rec))
    raise HarnessError(f'未发现角色 {role_name} 可用的已安装后端，请先配置对应客户端')


def choose_engine(backends, caller, explicit='', prompt_text='', user_prompt='', *, ignore_cooldown=False, isolation=''):
    from . import catalog as _catalog
    if user_prompt:
        hinted = _catalog._prompt_engine_spec(backends, user_prompt)
        if hinted:
            original = (explicit or '').strip().lower()
            slot = (original.split(':', 1)[1] if original.startswith('role:')
                    else _catalog._per_backend_role_target(*_engine_parts(original)) if original else '')
            backend = _catalog._extract_prompt_backend_hint(user_prompt)
            if backend and not _catalog._extract_prompt_model_hint(user_prompt):
                if slot:
                    hinted = f'{backend}:@{slot}'
                elif explicit and not original.startswith('role:'):
                    orig_prefix, orig_model = _engine_parts(explicit)
                    if orig_prefix == backend and orig_model and orig_model.lower() != 'default' and not orig_model.startswith('@'):
                        hinted = f'{orig_prefix}:{orig_model}'
            explicit = hinted
        prompt_text = user_prompt
    if explicit and explicit.strip().lower().startswith('role:'):
        explicit = _resolve_role_engine(backends, caller, explicit.strip(), prompt_text,
                                        ignore_cooldown=ignore_cooldown, isolation=isolation)
        name, _ = _engine_parts(explicit)
    elif explicit:
        name, model = _engine_parts(explicit)
        explicit = name + ':' + (model or 'default')
    elif hinted := _catalog._extract_prompt_backend_hint(prompt_text):
        name, explicit = hinted, hinted + ':default'
    else:
        fallback_map = _fleet_profile().get('peer_fallback_order')
        default_orders = fallback_map if isinstance(fallback_map, dict) else {
            'antigravity': ['codex', 'claude', 'dsh'],
            'codex': ['agy', 'claude', 'dsh'],
            'claude': ['codex', 'agy', 'dsh'],
            'dsh': ['codex', 'agy', 'claude', 'dsh'],
        }
        order = default_orders.get(resolve_caller(caller))
        if not order:
            raise HarnessError('请指定 --caller，或指定 --engine/--worker/--left（或 role:<math|code|review|fast|orchestrator>）')
        negated = _catalog._extract_negated_backends(prompt_text)
        allowed = [peer for peer in order if peer not in negated
                   and _isolation_supports_backend(peer, isolation)
                   and _is_subscription_enabled(peer, backends.get(peer, {}).get('model'))
                   and (ignore_cooldown or not _catalog._active_quota_record(peer, backends.get(peer, {})))]
        if not allowed:
            cooled = next((peer for peer in order if peer not in negated
                           and _isolation_supports_backend(peer, isolation)
                           and _is_subscription_enabled(peer)
                           and _catalog._active_quota_record(peer, backends.get(peer, {}))), None)
            if cooled:
                raise HarnessError('候选客户端处于配额冷却', 'quota_exhausted', preflight_blocked=True,
                                   **_catalog._quota_user_choices(cooled, _catalog._active_quota_record(cooled, backends[cooled])))
            if isolation:
                raise HarnessError(f'隔离模式 {isolation} 下没有兼容的可用候选后端，请显式指定兼容的 --engine/--worker 或调整 --isolation')
            raise HarnessError('提示词已排除或停用全部候选后端，请显式指定 --engine/--worker')
        ready = next((peer for peer in allowed if _peer_auto_ready(backends, peer, ignore_cooldown=ignore_cooldown)), None)
        if not ready and not ignore_cooldown:
            cooled = next((peer for peer in order if peer not in negated
                           and _isolation_supports_backend(peer, isolation)
                           and _is_subscription_enabled(peer)
                           and backends.get(peer, {}).get('available') and _catalog._active_quota_record(peer, backends[peer])), None)
            if cooled:
                cooldown = _catalog._active_quota_record(cooled, backends[cooled])
                raise HarnessError('候选客户端处于配额冷却', 'quota_exhausted', preflight_blocked=True,
                                   **_catalog._quota_user_choices(cooled, cooldown))
        if not ready:
            caller_backend = {'antigravity': 'agy', 'codex': 'codex', 'claude': 'claude', 'dsh': 'dsh'}.get(resolve_caller(caller))
            if (
                caller_backend
                and caller_backend not in negated
                and _isolation_supports_backend(caller_backend, isolation)
                and _is_subscription_enabled(caller_backend, backends.get(caller_backend, {}).get('model'))
                and (ignore_cooldown or not _catalog._active_quota_record(caller_backend, backends.get(caller_backend, {})))
                and _peer_auto_ready(backends, caller_backend, ignore_cooldown=ignore_cooldown)
            ):
                ready = caller_backend
        name = ready or allowed[0]
        explicit = name + ':default'
    if isolation and not _isolation_supports_backend(name, isolation):
        iso_norm = str(isolation).strip().lower()
        raise HarnessError(
            f'隔离模式 {iso_norm} 不支持后端 {name}',
            'clean_room_violation' if iso_norm == 'clean_room' else 'failed',
        )
    _require_subscription(name, _engine_parts(explicit)[1])
    if not backends.get(name, {}).get('available'):
        raise HarnessError(f'未发现所选后端 {name}，请配置对应运行环境')
    return explicit


_WIN_LINK_REPARSE_TAGS = _uguard._WIN_LINK_REPARSE_TAGS


def _is_link(path, *, st=None):
    if st is not None:
        return _uguard.is_reparse_or_link_stat(st)
    return _uguard.is_reparse_or_link(path)


def _optional_text(path):
    try:
        return Path(path).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        return ''


def _literal_input_path(value):
    path = value.replace('\\', '/') if isinstance(value, str) else ''
    if not path or path.startswith('/') or ntpath.isabs(path) or ntpath.splitdrive(path)[0] or '..' in path.split('/') or '\0' in path:
        raise HarnessError(f'files 必须使用目标目录内的相对路径: {value!r}')
    return posixpath.normpath(path)


def _safe_state_id(value):
    text = str(value or '').strip()
    if not text or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', text):
        raise HarnessError('票据或会话标识符只能含字母、数字、下划线与连字符', 'ticket_invalid')
    return text


def _protect_human_lock_destination(path):
    core = _uguard.get_uguard_core()
    path_fn = getattr(core, 'human_locks_path', None) if core is not None else getattr(_uguard, 'human_locks_path', None)
    if not callable(path_fn):
        raise HarnessError('缺少人工锁路径校验原语', 'blocked')
    expand_fn = getattr(core, '_expand_windows_short_path', None) if core is not None else None
    raw_dir = path_fn().parent
    raw_target = Path(os.path.abspath(path))
    dir_variants = {raw_dir}
    target_variants = {raw_target}
    with contextlib.suppress(OSError):
        dir_variants.add(raw_dir.resolve())
    with contextlib.suppress(OSError):
        target_variants.add(raw_target.resolve())
    if os.name == 'nt' and callable(expand_fn):
        with contextlib.suppress(OSError):
            dir_variants.add(Path(expand_fn(str(raw_dir))))
        with contextlib.suppress(OSError):
            target_variants.add(Path(expand_fn(str(raw_target))))
    if any(t.is_relative_to(d) or d.is_relative_to(t) for d in dir_variants for t in target_variants):
        raise HarnessError('策略目录仅限管理员在代理之外维护', 'blocked', human_lock_reason='protected_policy')


def _atomic_text(path, content):
    raw_path = Path(path).expanduser()
    _protect_human_lock_destination(raw_path)
    try:
        _uguard.atomic_write_text(
            raw_path,
            content,
            mode=0o600,
            newline='\n',
            fsync=True,
            link_check=_is_link,
        )
    except OSError as exc:
        if exc.errno == errno.EINVAL:
            raise HarnessError(f'拒绝通过符号链接写入文件: {exc.filename or raw_path}') from exc
        raise


def _atomic_json(path, value):
    _atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


@contextlib.contextmanager
def _directory_file_lock(directory, lock_id, label='重负载完工记录'):
    directory = Path(directory).expanduser()
    lock_path = directory / ('.' + _safe_state_id(lock_id) + '.lock')
    _protect_human_lock_destination(lock_path)
    try:
        with _uguard.advisory_file_lock(
            lock_path,
            timeout_sec=30.0,
            error_message=f'无法获取{label}文件锁，请稍后重试',
            write_token=False,
            link_check=_is_link,
        ):
            yield
    except OSError as exc:
        if exc.errno == errno.EINVAL:
            raise HarnessError(f'{label}锁路径不可为符号链接或非常规文件: {exc.filename or lock_path}') from exc
        raise
    except TimeoutError as exc:
        raise HarnessError(str(exc)) from exc


_PENDING_TEMP_DIRS = set()
_PENDING_TEMP_LOCK = threading.Lock()


def _sweep_pending_temp_dirs():
    with _PENDING_TEMP_LOCK:
        paths = list(_PENDING_TEMP_DIRS)
        _PENDING_TEMP_DIRS.clear()
    for p in paths:
        with contextlib.suppress(OSError):
            _rmtree_retry(p, ignore_errors=True, retries=2, delay=0.05)


atexit.register(_sweep_pending_temp_dirs)


def _rmtree_retry(path, *, ignore_errors=False, retries=5, delay=0.1):
    target = Path(path)
    if not os.path.lexists(target):
        return

    def _clear_ro(func, item_path, exc_obj):
        with contextlib.suppress(OSError):
            os.chmod(
                item_path,
                stat.S_IWRITE | stat.S_IREAD | (stat.S_IEXEC if os.path.isdir(item_path) else 0),
            )
            func(item_path)
            return
        raise (exc_obj[1] if isinstance(exc_obj, tuple) else exc_obj)

    rm_kwargs = {'onexc': _clear_ro} if sys.version_info >= (3, 12) else {'onerror': _clear_ro}
    last_exc = None
    for attempt in range(max(1, retries)):
        try:
            shutil.rmtree(target, **rm_kwargs)
            with _PENDING_TEMP_LOCK:
                _PENDING_TEMP_DIRS.discard(str(target))
            return
        except FileNotFoundError:
            with _PENDING_TEMP_LOCK:
                _PENDING_TEMP_DIRS.discard(str(target))
            return
        except OSError as exc:
            last_exc = exc
            if attempt + 1 < retries:
                _REAL_SLEEP(delay * (attempt + 1))
    if os.path.lexists(target):
        with _PENDING_TEMP_LOCK:
            _PENDING_TEMP_DIRS.add(str(target))
    if not ignore_errors and last_exc is not None:
        raise last_exc


def _windows_inheritable_user_temp_parent(parent: Path) -> bool:
    """Windows 用户目录内临时父目录保持继承型 DACL，避免 Python 3.13 0o700 OWNER RIGHTS 阻断 Codex 沙箱新建文件回读。"""
    if os.name != 'nt':
        return False
    try:
        if _is_link(parent):
            return False
        resolved_parent = parent.resolve()
        for raw_root in (os.environ.get('USERPROFILE'), os.environ.get('LOCALAPPDATA'), str(Path.home())):
            if not raw_root:
                continue
            root_path = Path(raw_root).expanduser()
            if _is_link(root_path):
                continue
            resolved_root = root_path.resolve()
            if resolved_root.drive and resolved_root != Path(resolved_root.anchor) and resolved_parent.is_relative_to(resolved_root):
                return True
    except (OSError, RuntimeError, ValueError):
        return False
    return False


@contextlib.contextmanager
def _managed_temp_dir(*, prefix='cae-harness-', dir=None, fixed_path=None):
    """在 try/finally 中严格创建与销毁临时目录（支持只读权限清除与 Windows 句柄释放重试）。"""
    if fixed_path is not None:
        temp_path = Path(fixed_path)
        if _is_link(temp_path) or _is_link(temp_path.parent):
            raise OSError(f'拒绝使用符号链接临时目录: {temp_path}')
        if temp_path.exists():
            _rmtree_retry(temp_path)
        if _windows_inheritable_user_temp_parent(temp_path.parent):
            temp_path.mkdir()
        else:
            temp_path.mkdir(mode=0o700)
    else:
        if dir is not None and _is_link(Path(dir)):
            raise OSError(f'拒绝使用符号链接临时父目录: {dir}')
        parent = Path(dir) if dir is not None else Path(tempfile.gettempdir())
        if _windows_inheritable_user_temp_parent(parent):
            for _ in range(256):
                cand = parent / f'{prefix}{secrets.token_hex(6)}'
                try:
                    os.mkdir(cand)
                    temp_path = cand
                    break
                except FileExistsError:
                    continue
            else:
                raise FileExistsError(errno.EEXIST, '无法创建唯一临时目录', str(parent))
        else:
            temp_path = Path(tempfile.mkdtemp(prefix=prefix, dir=dir))
    try:
        yield temp_path
    finally:
        _rmtree_retry(temp_path, ignore_errors=True)


def _ps_literal(text):
    return "'" + text.replace("'", "''") + "'"


_CLEAN_ROOM_ONLY_INSTR_ERROR = (
    '净室目录模式下目标范围仅含代理指令文件（AGENTS.md/CLAUDE.md 等）且已被自动剥离；'
    '若需审查该指令文件本身，请将 --target 直接指向具体单文件'
)


def _stage_wsl_readonly_workspace(target_dir, stage_root, rel_files=None, *, exclude_agent_instructions=False):
    """将只读目标文件镜像到临时目录；清单不能逃出原目标树。"""
    target_dir = target_dir.resolve()
    stage_dir = stage_root / 'workspace'
    stage_dir.mkdir(parents=True, exist_ok=True)
    if rel_files is None:
        from . import engines as _engines
        raw_records = _engines.collect_target_files(target_dir)
        if exclude_agent_instructions:
            records = [
                item for item in raw_records
                if Path(item['rel_path']).name.upper() not in _AGENT_INSTRUCTION_FILENAMES
            ]
            if raw_records and not records:
                raise HarnessError(_CLEAN_ROOM_ONLY_INSTR_ERROR)
        else:
            records = raw_records
    else:
        norm_rels = [_literal_input_path(rel) for rel in rel_files]
        records = []
        explicit_single = len(norm_rels) == 1
        for rel_norm in norm_rels:
            is_instr = posixpath.basename(rel_norm).upper() in _AGENT_INSTRUCTION_FILENAMES
            if exclude_agent_instructions and is_instr and not explicit_single:
                continue
            src = target_dir / rel_norm
            staged_rel = (
                posixpath.join(
                    posixpath.dirname(rel_norm),
                    f'{_STAGED_NEUTRAL_PREFIX}{posixpath.basename(rel_norm)}{_STAGED_NEUTRAL_SUFFIX}',
                )
                if (exclude_agent_instructions and is_instr and explicit_single) else rel_norm
            )
            try:
                src.resolve().relative_to(target_dir)
                # 叶文件正常也可能经过目录链接，逐级检查阻止镜像树外材料。
                ancestors = [src] + list(src.parents)[:len(src.relative_to(target_dir).parts) - 1]
                if any(_is_link(path) for path in ancestors) or not src.is_file():
                    raise HarnessError(f'只读镜像不接受文件或目录链接: {rel_norm}')
                records.append({'path': src, 'rel_path': rel_norm, 'staged_rel_path': staged_rel, 'bytes': src.stat().st_size})
            except (OSError, ValueError) as exc:
                raise HarnessError(f'无法在目标目录内镜像文件: {rel_norm}') from exc
        if exclude_agent_instructions and norm_rels and not records:
            raise HarnessError(_CLEAN_ROOM_ONLY_INSTR_ERROR)
    stage_limit = _max_interop_stage_bytes()
    if sum(item['bytes'] for item in records) > stage_limit:
        limit_mib = max(1, stage_limit // (1024 * 1024))
        raise HarnessError(f'WSL 纯 Linux 路径只读镜像超出 {limit_mib}MB 上限，请缩小 --target 范围或在 WSL 安装原生 codex')
    windows_names = {}
    for item in records:
        effective_rel = item.get('staged_rel_path', item['rel_path'])
        parts = Path(effective_rel).parts
        for index, part in enumerate(parts, 1):
            if (re.search(r'[<>:"|?*\x00-\x1f]', part) or part.endswith((' ', '.'))
                    or re.fullmatch(r'(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', part, re.I)):
                raise HarnessError(f'源文件名无法在 Windows 镜像中无损表示: {item["rel_path"]}')
            spelling = '/'.join(parts[:index])
            key = spelling.casefold()
            if key in windows_names and windows_names[key] != spelling:
                raise HarnessError(f'源路径在 Windows 镜像中发生大小写冲突: {windows_names[key]} / {spelling}')
            windows_names[key] = spelling
    for item in records:
        try:
            item['path'].resolve().relative_to(target_dir)
        except (OSError, ValueError) as exc:
            raise HarnessError(f'镜像源已离开目标目录: {item["rel_path"]}') from exc
        dst = stage_dir / item.get('staged_rel_path', item['rel_path'])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item['path'], dst)
    return stage_dir


_INTEROP_JOB_API = r"""Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Threading;
public static class CaeInteropJob {
    [StructLayout(LayoutKind.Sequential)]
    struct BasicLimits {
        public long ProcessTime, JobTime;
        public uint Flags;
        public UIntPtr MinWorkingSet, MaxWorkingSet;
        public uint ProcessLimit;
        public UIntPtr Affinity;
        public uint Priority, Scheduling;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct ExtendedLimits {
        public BasicLimits Basic;
        public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes;
        public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Accounting {
        public long User, Kernel, PeriodUser, PeriodKernel;
        public uint Faults, Total, Active, Terminated;
    }
    [DllImport("kernel32", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)]
    static extern IntPtr CreateJobObjectW(IntPtr security, string name);
    [DllImport("kernel32", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)]
    static extern IntPtr OpenJobObjectW(uint rights, bool inherit, string name);
    [DllImport("kernel32", SetLastError=true)]
    static extern bool SetInformationJobObject(IntPtr job, int kind, ref ExtendedLimits info, int size);
    [DllImport("kernel32", SetLastError=true)]
    static extern bool QueryInformationJobObject(IntPtr job, int kind, out Accounting info, int size, IntPtr length);
    [DllImport("kernel32", SetLastError=true)]
    static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32", SetLastError=true)]
    static extern bool TerminateJobObject(IntPtr job, uint code);
    [DllImport("kernel32")] static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32")] static extern bool CloseHandle(IntPtr handle);

    public static void Own(string name) {
        IntPtr job = CreateJobObjectW(IntPtr.Zero, name);
        int error = Marshal.GetLastWin32Error();
        if (job == IntPtr.Zero) throw new Win32Exception(error);
        try {
            if (error == 183) throw new InvalidOperationException("Windows job name already exists");
            ExtendedLimits limits = new ExtendedLimits();
            limits.Basic.Flags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if (!SetInformationJobObject(job, 9, ref limits, Marshal.SizeOf(limits))
                || !AssignProcessToJobObject(job, GetCurrentProcess()))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            // The supervisor owns this non-inheritable handle until process exit.
            // Its worker and descendants inherit membership from birth.
        } catch { CloseHandle(job); throw; }
    }
    public static void Reap(string name) {
        IntPtr job = OpenJobObjectW(0x000C, false, name); // QUERY | TERMINATE
        if (job == IntPtr.Zero) {
            int error = Marshal.GetLastWin32Error();
            if (error == 2) return; // The registered job has already closed.
            throw new Win32Exception(error);
        }
        try {
            if (!TerminateJobObject(job, 1)) throw new Win32Exception(Marshal.GetLastWin32Error());
            for (int i=0; i<100; i++) {
                Accounting info;
                if (!QueryInformationJobObject(job, 1, out info, Marshal.SizeOf(typeof(Accounting)), IntPtr.Zero))
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                if (info.Active == 0) return;
                Thread.Sleep(20);
            }
            throw new TimeoutException("Windows job still has active processes");
        } finally { CloseHandle(job); }
    }
}
'@"""


def _interop_job_name(pid_file):
    if not re.fullmatch(r'native-[0-9a-f]{32}\.pid', pid_file.name):
        raise ValueError('无法绑定本次 Windows 监督作业')
    return 'Local\\cae-harness-' + pid_file.stem


def _interop_command(command, work_dir, temp_dir, input_text, codex_home=None, extra_env: dict[str, str] | None = None):
    """Publish readiness only after the supervisor owns a unique Windows job."""
    pid_file = temp_dir / f'native-{uuid.uuid4().hex}.pid'
    if input_text is None:
        writer = [
            '  while ($null -ne ($line = [Console]::ReadLine())) {',
            '    $p.StandardInput.WriteLine($line)',
            '    $p.StandardInput.Flush()', '  }',
        ]
    else:
        prompt_file = temp_dir / 'input.txt'
        prompt_file.write_text(input_text, encoding='utf-8')
        writer = [
            '$inputBytes = [IO.File]::ReadAllBytes(' + _ps_literal(_wsl_path(prompt_file)) + ')',
            '  $p.StandardInput.BaseStream.Write($inputBytes, 0, $inputBytes.Length)',
        ]
    args = subprocess.list2cmdline(command[1:])
    executable = _wsl_path(Path(command[0]))
    if Path(command[0]).suffix.lower() in ('.cmd', '.bat'):
        batch_args = [str(arg).replace('%', '%%') for arg in command[1:]]
        args = '/d /s /c "' + subprocess.list2cmdline([executable, *batch_args]) + '"'
        executable = 'cmd.exe'
    env_lines = ["$info.EnvironmentVariables['CAE_HARNESS_DEPTH'] = '1'"]
    if codex_home:
        env_lines.insert(0, "$info.EnvironmentVariables['CODEX_HOME'] = " + _ps_literal(_wsl_path(Path(codex_home))))
    for key, value in {**(extra_env or {}), **_NONINTERACTIVE_ENV}.items():
        env_lines.append('$info.EnvironmentVariables[' + _ps_literal(key) + '] = ' + _ps_literal(value))
    script = '\n'.join([
        "$ErrorActionPreference='Stop'",
        "$ProgressPreference='SilentlyContinue'",
        '[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)',
        _INTEROP_JOB_API,
        '[CaeInteropJob]::Own(' + _ps_literal(_interop_job_name(pid_file)) + ')',
        '[IO.File]::WriteAllText(' + _ps_literal(_wsl_path(pid_file.with_suffix('.pending'))) + ', [string]$PID)',
        '[IO.File]::Move(' + _ps_literal(_wsl_path(pid_file.with_suffix('.pending'))) + ', ' + _ps_literal(_wsl_path(pid_file)) + ')',
        'if ([IO.File]::Exists(' + _ps_literal(_wsl_path(pid_file.with_suffix('.cancel'))) + ')) { exit 1 }',
        '$info = New-Object System.Diagnostics.ProcessStartInfo',
        '$info.FileName = ' + _ps_literal(executable),
        '$info.Arguments = ' + _ps_literal(args),
        '$info.WorkingDirectory = ' + _ps_literal(_wsl_path(work_dir)),
        '$info.UseShellExecute = $false', '$info.CreateNoWindow = $true',
        '$info.RedirectStandardInput = $true', '$info.RedirectStandardOutput = $true', '$info.RedirectStandardError = $true',
        '$info.StandardOutputEncoding = New-Object System.Text.UTF8Encoding($false)',
        '$info.StandardErrorEncoding = New-Object System.Text.UTF8Encoding($false)',
        *env_lines,
        '$p = New-Object System.Diagnostics.Process', '$p.StartInfo = $info',
        '$exitCode = 1', 'try {',
        '[void]$p.Start()',
        '$output = $p.StandardOutput.BaseStream.CopyToAsync([Console]::OpenStandardOutput())',
        '$errors = $p.StandardError.BaseStream.CopyToAsync([Console]::OpenStandardError())',
        'try {', *writer, '  $p.StandardInput.Close()', '} catch [System.IO.IOException] {}',
        '$p.WaitForExit()', '$output.Wait()', '$errors.Wait()',
        '$exitCode = $p.ExitCode', '} finally {',
        '$p.Dispose()', '}',
        '[IO.File]::WriteAllText(' + _ps_literal(_wsl_path(pid_file.with_suffix('.pending'))) + ', [string]$exitCode)',
        '[IO.File]::Move(' + _ps_literal(_wsl_path(pid_file.with_suffix('.pending'))) + ', ' + _ps_literal(_wsl_path(pid_file.with_suffix('.done'))) + ')',
        'exit $exitCode',
    ])
    encoded = base64.b64encode(script.encode('utf-16le')).decode('ascii')
    return ['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded], pid_file


_facade.wrap_module_functions(globals())



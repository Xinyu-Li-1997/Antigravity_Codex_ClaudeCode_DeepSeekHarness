# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""现役核验器的配置加载、项目识别、错误和原子输出。"""

from __future__ import annotations
import contextlib
import errno
import json
import os
import tempfile
from pathlib import Path
from . import _uguard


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


def _headless_tunables():
    tunables = _fleet_profile().get('runtime_tunables')
    hd = tunables.get('headless_dispatch') if isinstance(tunables, dict) else None
    return hd if isinstance(hd, dict) else {}


GENERAL_PROJECT_CAPABILITIES = (
    'global_rules_R0_R11',
    'lifecycle_hooks',
    'readonly_subagents',
    'cae_harness_discover_models',
    'cae_harness_peer_agent',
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


_AGENT_INSTRUCTION_FILENAMES = frozenset({
    'AGENTS.MD', 'AGENTS.OVERRIDE.MD', 'CLAUDE.MD', 'CLAUDE.LOCAL.MD', 'GEMINI.MD', 'GEMINI.LOCAL.MD',
})


class HarnessError(RuntimeError):
    def __init__(self, message, status='failed', **details):
        super().__init__(message)
        self.status = status
        self.details = details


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


def _is_link(path, *, st=None):
    if st is not None:
        return _uguard.is_reparse_or_link_stat(st)
    return _uguard.is_reparse_or_link(path)


def _optional_text(path):
    try:
        return Path(path).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        return ''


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

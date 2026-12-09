# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.dispatch - 物理门禁循环、全通道确认票据、批处理编排与 CLI 主入口。"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import copy
import datetime
import fnmatch
import functools
import hashlib
import ipaddress
import itertools
import json
import math
import ntpath
import os
import posixpath
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

_REAL_SLEEP = time.sleep
import uuid
from pathlib import Path

from . import _facade, _uguard, worktree
from .catalog import (
    _QuotaBatch,
    _agy_config,
    _agy_families,
    _agy_family_order,
    _agy_slug_tier,
    _can_fallback_agy,
    _capability_matrix,
    _current_catalog,
    _enforce_preflight_quota,
    _exact_model_record,
    _execution_budget,
    _execution_environment,
    _extract_prompt_backend_hint,
    _extract_prompt_model_hint,
    _local_fallback_engine,
    _match_agy_family,
    _model_category,
    _per_backend_role_target,
    _pick_agy_tagged_family,
    _prompt_engine_spec,
    _quota_can_replay,
    _quota_fallback_record,
    _record_quota_exhausted,
    _redact_runtime_secret,
    _refresh_agy_listing,
    _refresh_codex_listing,
    _require_execution_profile,
    _resolve_effective_tier,
    _resolve_explicit_agy_record,
    _tokens_lower,
    _verify_claude_llm_ready,
    _verify_dsh_llm_ready,
    probe_backends,
    resolve_execution_profile,
    select_task_tier,
)
from .config import (
    AUDIT_JSON_SCHEMA,
    CONTEXT_MODE_CHOICES,
    EFFORT_LADDER,
    EXIT_CODES,
    HarnessError,
    ISOLATION_CHOICES,
    OutputParseError,
    PAPER_COMPACT_AUDIT_SCHEMA,
    PAPER_COMPACT_PROMPT_DIRECTIVE,
    PAPER_COMPACT_TASK_SCHEMA,
    PLANE_CHOICES,
    QUOTA_LOCK,
    TASK_JSON_SCHEMA,
    TIER_CHOICES,
    WORKTREE_MODE_CHOICES,
    _AGENT_INSTRUCTION_FILENAMES,
    _CANCELLED,
    _CHILD_SCRUB_SESSION_ENV_VARS,
    _CLEAN_ROOM_ONLY_INSTR_ERROR,
    _GIT_REPO_ENV_VARS,
    _SESSION_ID_ENV_VARS,
    _SESSION_QUOTA_BLOCKED,
    _agy_home,
    _atomic_json,
    _atomic_text,
    _catalog_rules,
    _claude_home,
    _clean_git_env,
    _codex_home,
    _confirmation_tunables,
    _directory_file_lock,
    _dsh_home,
    _engine_parts,
    _find_windows_agy_in_wsl,
    _fleet_profile,
    _headless_tunables,
    _enforce_human_locks,
    _is_link,
    _is_subscription_enabled,
    _literal_input_path,
    _local_command,
    _managed_temp_dir,
    _optional_text,
    _positive_int,
    _protect_human_lock_destination,
    _read_json,
    _require_subscription,
    _resolve_role_engine,
    _safe_state_id,
    _top_level_toml,
    choose_engine,
    detect_workspace_mode,
    emit_event,
    inspect_backend_quota_and_availability,
    resolve_caller,
)
from .engines import (
    _block_contract,
    _TARGET_METRICS_MAX_FILES,
    _audit_engines,
    _audit_estimate,
    _build_audit_prompt,
    _cancel_signal,
    _check_readonly_inline_transport,
    _check_writable_transport,
    _effective_isolation,
    _expand_globstar_variants,
    _inline_readonly_cap_bytes,
    _lookup_inline_line_range,
    _normalize_isolation,
    _normalize_rel_file,
    _reject_resume,
    _resume_blocker,
    _safe_changes_report,
    _scope_matches,
    _scope_patterns,
    _scope_subset_of,
    _snapshot_ignore_dirs_for,
    _strip_leading_dot_slash,
    _validate_isolation,
    _validate_schema,
    _workspace_unchanged,
    changed_files,
    collect_target_files,
    estimate_tokens_from_bytes,
    extract_cli_token_usage,
    invoke_edit_worker,
    invoke_engine,
    invoke_readonly_engine,
    merge_blind_findings,
    read_agentignore_patterns,
    run_process,
    select_audit_plan,
    snapshot_files,
    validate_reference_files,
)
from .grounding import (
    _audit_single_doc_text,
    _build_grounding_anchor,
    _infer_project_anchor_root,
    cmd_check_grounding,
)
from .observability import (
    RunObserver,
    _open_regular_no_link,
    _path_has_unsafe_link,
    _progress_callback,
    _read_json_no_link,
    _safe_stream_segment,
    cmd_status,
    cmd_trace,
    cmd_wait,
)
from .drivers import get_driver
from .read_plan import (
    _suggest_plan_shards,
    _tool_read_budget_limits,
    _tool_read_capacity,
    cmd_cross_check,
    cmd_read_plan,
    micro_shard_readonly_files,
)
from .reconcile import (
    _normalize_obligations,
    _normalize_reconcile_paths,
    _reconcile_git_porcelain,
    _write_reconciliation_artifact,
    build_reconciliation_report,
    capture_reconcile_baseline,
    cmd_reconcile,
)

# ════════════════════════════════════════════════════════════════════════════
# ⑦ 物理门禁循环与五大 CLI 子命令入口
# ════════════════════════════════════════════════════════════════════════════


_AGY_BATCH_LAUNCH_STAGGER_SEC = 1.5
_HEADLESS_CHANNEL = 'cae_harness_headless'
_NATIVE_CLEAN_ROOM_ERROR = (
    '原生子代理与宿主共享会话生态，不支持防伪 clean_room 净室隔离；请改用无头 codex、claude 或 dsh'
)
_NATIVE_EXECUTION_ERROR = (
    '无头 CLI 执行命令不支持 --plane native；请在宿主内直接调用原生子代理或 run_workflow'
)
_NESTED_AGY_ERROR = (
    '当前主会话位于 Antigravity，默认阻断同端嵌套拉起无头 agy CLI；请改用宿主原生 invoke_subagent '
    '或 cae_harness.py read-plan --emit-native-workflow，仅上游驱动回归测试可显式传 --allow-nested-headless-agy'
)
_FOLLOWUP_CLEAN_ROOM_ERROR = 'clean_room 净室回执强制单次无状态隔离，严禁通过 followup 续接旧会话'


def _build_verify_env(base_env=None):
    source = os.environ if base_env is None else base_env
    verify_env = {
        k: v for k, v in source.items()
        if k not in _GIT_REPO_ENV_VARS and k not in _CHILD_SCRUB_SESSION_ENV_VARS
    }
    verify_env['CAE_HARNESS_DEPTH'] = '1'
    return verify_env


def _close_observer_on_error(func):
    @functools.wraps(func)
    def call(args):
        try:
            return func(args)
        except BaseException as exc:
            observer = getattr(args, '_run_observer', None)
            if observer is not None:
                observer.finish(getattr(exc, 'status', 'failed'))
                observer.close()
            raise
    return call


def _run_observed_verification(command, directory, *, timeout, env, observer, client, stream_id, stall_timeout):
    options = {}
    if observer is not None or stall_timeout is not None:
        options['on_line'] = _progress_callback(client, observer=observer, stream_id=stream_id, is_verify=True)
    if stall_timeout is not None:
        options['stall_timeout_sec'] = stall_timeout
    return run_process(command, directory, timeout_sec=timeout, shell=True, env=env, check=False,
                       **_filter_obs_kwargs('run_process', run_process, options))


_VERIFY_BUILD_DIRS = frozenset({
    'build', 'dist', 'target', '.lake', '.julia_depot', 'CMakeFiles', '.zig-cache',
    '.pytest_cache', '.mypy_cache', '.ruff_cache', '__pycache__', '.cache',
})
_VERIFY_LOG_SUFFIXES = ('.log',)
_VERIFY_LOG_NAMES = frozenset({'.coverage', 'coverage.xml', 'junit.xml'})
_VERIFY_LOCKFILE_NAMES = frozenset({
    'manifest.toml', 'cargo.lock', 'lake-manifest.json', 'poetry.lock',
    'uv.lock', 'package-lock.json', 'pnpm-lock.yaml', 'gemfile.lock',
})


def _classify_verify_side_effect(rel_path, *, initial_keys=None, negative=(), fold=False, ephemeral_globs=()):
    """按 C -> B -> A 严格优先级对验收阶段范围外变动做三级分类：
    - 'C'：命中负向禁区、篡改开工前既有文件（含已跟踪构建脚本/测试夹具）或未知源码越界；
    - 'B'：新建未跟踪依赖锁文件（如 Manifest.toml / Cargo.lock），失败时不掩盖主错误，成功时阻断脏树自动合入；
    - 'A'：新建未跟踪任意子目录深度标准构建缓存或新增验证日志，自动忽略不合入主仓。
    """
    norm = str(rel_path or '').replace('\\', '/').lstrip('/')
    if not norm:
        return 'C'
    if negative and _scope_matches(norm, negative, fold):
        return 'C'
    if initial_keys is not None:
        key_norm = norm.casefold() if fold else norm
        if key_norm in initial_keys:
            return 'C'
    base_cf = posixpath.basename(norm).casefold()
    if base_cf in _VERIFY_LOCKFILE_NAMES:
        return 'B'
    parts = [seg for seg in norm.split('/') if seg and seg != '.']
    dir_parts = parts[:-1]
    if fold:
        build_cf = {d.casefold() for d in _VERIFY_BUILD_DIRS}
        if any(seg.casefold() in build_cf for seg in dir_parts):
            return 'A'
    else:
        if any(seg in _VERIFY_BUILD_DIRS for seg in dir_parts):
            return 'A'
    if base_cf in _VERIFY_LOG_NAMES or base_cf.endswith(_VERIFY_LOG_SUFFIXES):
        return 'A'
    safe_globs = [
        str(g).strip() for g in (ephemeral_globs or ())
        if str(g).strip() and str(g).strip() not in ('*', '**', '**/*')
    ]
    if safe_globs and _scope_matches(norm, safe_globs, fold):
        return 'A'
    return 'C'


def _is_verify_build_artifact(rel_path, *, initial_keys=None, negative=(), fold=False):
    """仅放行验收命令生成的未跟踪标准构建/缓存目录产物（支持任意子目录深度）及新增日志/覆盖率文件。"""
    return _classify_verify_side_effect(
        rel_path, initial_keys=initial_keys, negative=negative, fold=fold,
    ) == 'A'


def _cleanup_verify_tier_b_files(exec_root, tier_b_rels, *, initial_keys=None, fold=False):
    """在进入下一轮自动返修前安全清理本轮 verify_cmd 新建的未跟踪 B 类依赖锁文件，防止跨轮脏树污染。"""
    root_p = Path(exec_root)
    cleaned = []
    for rel in (tier_b_rels or ()):
        norm = str(rel or '').replace('\\', '/').lstrip('/')
        if not norm or '..' in norm.split('/'):
            continue
        if initial_keys is not None and (norm.casefold() if fold else norm) in initial_keys:
            continue
        cand = root_p / norm
        try:
            if _path_has_unsafe_link(cand) or _is_link(cand):
                continue
            st = cand.lstat()
            if stat.S_ISREG(st.st_mode):
                cand.unlink()
                cleaned.append(norm)
        except OSError:
            continue
    return cleaned


def _attach_four_status_fields(record, *, readonly=False):
    """在保留顶层 status（100% 兼容 cae-axioms verify-replay）的同时，附加正交四状态字段。"""
    st = str(record.get('status') or 'failed')
    ver_exec = bool(record.get('verification_executed'))
    ver_code = record.get('verify_exit_code')
    ver_to = bool(record.get('verify_timed_out'))
    has_viols = bool(record.get('scope_violations'))
    scope_ver = record.get('scope_verified')

    if st in ('upstream_wave_failed', 'quota_exhausted', 'ticket_invalid', 'cancelled', 'blocked'):
        agent_st = st
    elif st == 'timeout' and not ver_exec:
        agent_st = 'timeout'
    elif st == 'scope_violation' and record.get('scope_check') != 'post_verify_snapshot':
        agent_st = 'scope_violation'
    elif ver_exec or st in ('ok', 'verification_failed', 'verify_dirty_worktree') or record.get('scope_check') == 'post_verify_snapshot':
        agent_st = 'ok'
    else:
        agent_st = st

    if readonly or (not ver_exec and not record.get('verify_cmd')):
        verify_st = 'not_applicable'
    elif not ver_exec:
        verify_st = 'not_executed'
    elif ver_to or (st == 'timeout' and ver_exec):
        verify_st = 'timeout'
    elif ver_code == 0:
        verify_st = 'passed'
    else:
        verify_st = 'failed'

    if scope_ver is False:
        scope_st = 'unverified'
    elif has_viols:
        scope_st = 'violation'
    elif st == 'verify_dirty_worktree':
        scope_st = 'dirty_lockfile'
    else:
        scope_st = 'clean'

    if record.get('isolated_worktree_committed') is True:
        delivery_st = 'committed'
    elif st == 'verify_dirty_worktree':
        delivery_st = 'dirty_worktree_blocked'
    elif st == 'ok':
        delivery_st = 'ok'
    elif record.get('salvaged_patch_file'):
        delivery_st = 'salvaged_draft'
    else:
        delivery_st = 'unmerged_failed'

    record['agent_status'] = agent_st
    record['verify_status'] = verify_st
    record['scope_status'] = scope_st
    record['delivery_outcome'] = delivery_st
    return record


def _mark_uncommitted_worktree_changes(record, iso_changes=None, *, rollback_failed=False, host_residual_changes=None):
    """隔离工作树未提交回宿主仓时，将隔离区改动转存至 uncommitted_worktree_changes 并结算宿主 changed_files。

    当回写回滚失败（rollback_ok=False / rollback_errors 非空 / host_changes_unverified）时，
    严禁清零宿主 changed_files 为 []，防止下游对账将其误判为已核验零改动。
    """
    changes = list(record.get('changed_files') or ()) if iso_changes is None else list(iso_changes or ())
    if changes:
        record['uncommitted_worktree_changes'] = sorted(dict.fromkeys(changes))
    record['isolated_worktree_committed'] = False
    is_rb_failed = bool(
        rollback_failed
        or record.get('rollback_ok') is False
        or bool(record.get('rollback_errors'))
        or record.get('host_changes_unverified') is True
    )
    if is_rb_failed:
        record['host_changes_unverified'] = True
        record['scope_verified'] = False
        record['scope_check'] = 'rollback_failed_unverified'
        residual = (
            host_residual_changes
            if host_residual_changes is not None
            else record.get('host_residual_changes')
        )
        if isinstance(residual, (list, tuple, set)):
            record['host_residual_changes'] = sorted(dict.fromkeys(str(p) for p in residual))
        record['changed_files'] = None
        return
    record['changed_files'] = []


_GATE_SALVAGE_PRECAPTURE_MAX_FILES = 128
_GATE_SALVAGE_PRECAPTURE_MAX_BYTES = 32 * 1024 * 1024


def _copy_gate_patch_file(source, dest):
    fd = _open_regular_no_link(source, os.O_RDONLY)
    with os.fdopen(fd, 'rb') as src:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open('xb') as dst:
            shutil.copyfileobj(src, dst)
        dest.chmod(stat.S_IMODE(os.fstat(src.fileno()).st_mode))


def _gate_patch_relpath(path):
    rel = _literal_input_path(path)
    if rel != path:
        raise OSError(f'无法按原文件名保存隔离工作树补丁: {path!r}')
    return rel


def _gate_patch_bytes(directory):
    env = _clean_git_env()
    env.pop('GIT_CONFIG_PARAMETERS', None)
    env.update(GIT_CEILING_DIRECTORIES=str(directory.parent), GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_COUNT='0', GIT_ATTR_NOSYSTEM='1')
    command = [
        'git', '-c', 'core.quotePath=true', '-c', 'core.attributesFile=patch-attributes',
        'diff', '--no-index', '--no-prefix', '--binary', '--no-renames', '--no-color',
        '--no-ext-diff', '--no-textconv', '--', 'a', 'b',
    ]
    for binary in (False, True):
        if binary:
            # 非 UTF-8 的旧编码文件用 Git 二进制差异保留原始字节。
            (directory / 'patch-attributes').write_bytes(b'* -diff\n')
        diff = subprocess.run(command, cwd=directory, env=env, capture_output=True, timeout=30)
        if diff.returncode not in (0, 1) or diff.stderr:
            raise OSError(f'生成隔离工作树补丁失败: {diff.stderr.decode("utf-8", errors="replace").strip()}')
        try:
            diff.stdout.decode('utf-8')
        except UnicodeDecodeError:
            if binary:
                raise
        else:
            return diff.stdout


def _write_gate_salvage(args, wt, scopes, record, stream_id, directory, capture_error,
                        *, worker_changes, negative):
    baseline = wt.iso_before_snap
    after = {}
    net = _safe_changes_report(
        baseline, wt.iso_root, None, readonly=False, ignore_dirs=wt.ignore_dirs,
        ignore_patterns=wt.ignore_patterns, out_after=after, allow_unreadable=True,
    )
    if net['scope_verified'] is not True:
        raise OSError(net['scope_error'])
    fold = os.name == 'nt' or wt.iso_root.as_posix().startswith('/mnt/')
    initial_keys = {rel.casefold() if fold else rel for rel in baseline}
    raw_out_of_scope = [
        rel for rel in (net.get('changed_files') or ())
        if (scopes and not _scope_matches(rel, scopes, fold))
        or (negative and _scope_matches(rel, negative, fold))
    ]
    non_build_violations = [
        rel for rel in raw_out_of_scope
        if _classify_verify_side_effect(rel, initial_keys=initial_keys, negative=negative, fold=fold) != 'A'
    ]
    if non_build_violations:
        record['salvage_excluded_out_of_scope'] = sorted(dict.fromkeys(non_build_violations))
    unverified_round = bool(
        net.get('unreadable_changed_files') or record.get('scope_error_unreadable')
    )
    worker_keys = {(str(w).casefold() if fold else str(w)) for w in (worker_changes or ())}
    paths = [
        rel for rel in (net.get('changed_files') or ())
        if (not scopes or _scope_matches(rel, scopes, fold))
        and not (negative and _scope_matches(rel, negative, fold))
        and (
            (rel.casefold() if fold else rel) in worker_keys
            or ((not worker_keys or unverified_round) and _classify_verify_side_effect(
                rel, initial_keys=initial_keys, negative=negative, fold=fold,
            ) != 'A')
        )
    ]
    paths = [rel for rel in paths if rel != '.' and not rel.endswith('/')]
    if not paths:
        return
    if capture_error is not None:
        raise OSError(f'无法保存隔离基准: {capture_error}')

    plan_dir = resolve_dispatch_plan_dir(getattr(args, 'plan_dir', None), caller=getattr(args, 'caller', None))
    run_id = _safe_state_id(args._run_id)
    segment = _safe_stream_segment(stream_id)
    if segment != stream_id:
        digest = hashlib.sha256(stream_id.encode('utf-8')).hexdigest()[:16]
        segment = f'{segment[:96]}-{digest}'
    path = plan_dir / 'salvage' / f'{run_id}_{segment}.patch'
    _protect_human_lock_destination(path)
    if _path_has_unsafe_link(path):
        raise OSError(f'拒绝通过符号链接保存隔离工作树补丁: {path}')

    # 只比较起止有净改动且位于授权 write_scope 内的常规文件，单文件跳过符号链接与不可读项，绝不因副产物连坐销毁草稿补丁。
    for side in ('a', 'b'):
        (directory / side).mkdir()
    skipped_unreadable = []
    skipped_symlinks = []
    saved_paths = []
    for rel in paths:
        file_rel = _gate_patch_relpath(rel)
        base_state = baseline.get(rel)
        after_state = after.get(rel)
        if (
            (isinstance(base_state, str) and base_state.startswith('symlink:'))
            or (isinstance(after_state, str) and after_state.startswith('symlink:'))
            or (os.path.lexists(wt.iso_root / file_rel) and _is_link(wt.iso_root / file_rel))
        ):
            skipped_symlinks.append(rel)
            continue
        if (
            (isinstance(base_state, str) and base_state.startswith('unreadable:'))
            or (isinstance(after_state, str) and after_state.startswith('unreadable:'))
        ):
            skipped_unreadable.append(rel)
            continue
        dst_a = directory / 'a' / file_rel
        dst_b = directory / 'b' / file_rel
        try:
            if base_state is not None:
                precaptured = directory / 'baseline' / file_rel
                if precaptured.exists():
                    _copy_gate_patch_file(precaptured, dst_a)
                else:
                    src_expected = wt.src_before_snap.get(rel)
                    if src_expected is None:
                        raise OSError(f'超大规模写范围未预拷文件缺少初始快照基线: {rel}')
                    _copy_gate_patch_file(wt.src_root / file_rel, dst_a)
                    src_fast = isinstance(src_expected, str) and src_expected.startswith('stat:')
                    copied_snap = worktree._snapshot_single_entry(
                        directory / 'a', rel, fast_stat=src_fast, include_fast_digest=(src_expected or '').count(':') >= 5,
                    )
                    if src_fast:
                        exp_parts = str(src_expected).split(':')
                        cop_parts = str(copied_snap or '').split(':')
                        if len(exp_parts) < 2 or len(cop_parts) < 2 or exp_parts[1] != cop_parts[1] or (
                            len(exp_parts) >= 6 and len(cop_parts) >= 6 and exp_parts[5] != cop_parts[5]
                        ):
                            raise OSError(f'超大规模写范围未预拷文件在宿主侧已变化，无法构造精确补丁基线: {rel}')
                    elif copied_snap != src_expected:
                        raise OSError(f'超大规模写范围未预拷文件在宿主侧已变化，无法构造精确补丁基线: {rel}')
            if after_state is not None:
                _copy_gate_patch_file(wt.iso_root / file_rel, dst_b)
            saved_paths.append(rel)
        except PermissionError:
            dst_a.unlink(missing_ok=True)
            dst_b.unlink(missing_ok=True)
            skipped_unreadable.append(rel)
            continue
    if skipped_unreadable:
        record['salvage_skipped_unreadable'] = sorted(dict.fromkeys(skipped_unreadable))
    if skipped_symlinks:
        record['salvage_skipped_symlinks'] = sorted(dict.fromkeys(skipped_symlinks))
    if not saved_paths:
        return
    patch = _gate_patch_bytes(directory)
    if patch:
        _uguard.atomic_write_bytes(path, patch, reject_hardlink=True, link_check=_is_link)
        record['salvaged_patch_file'] = str(path)
        record['salvage_trust'] = 'unverified_draft'
        record['salvaged_files'] = sorted(dict.fromkeys(saved_paths))


@contextlib.contextmanager
def _salvage_uncommitted_gate(args, wt, scopes, record, stream_id='S1', *, worker_changes=None, negative=()):
    if wt is None:
        yield
        return
    directory = capture_error = exc = None
    fold = os.name == 'nt' or wt.iso_root.as_posix().startswith('/mnt/')
    with contextlib.ExitStack() as cleanup:
        try:
            directory = cleanup.enter_context(_managed_temp_dir(prefix='gate-patch-', dir=wt.scratch_root.parent))
            copied_count = 0
            copied_bytes = 0
            for rel, state in wt.iso_before_snap.items():
                if (
                    rel == '.'
                    or rel.endswith('/')
                    or state.startswith(('symlink:', 'unreadable:'))
                ):
                    continue
                if not scopes or _scope_matches(rel, scopes, fold):
                    file_rel = _gate_patch_relpath(rel)
                    src_file = wt.iso_root / file_rel
                    st_size = src_file.lstat().st_size
                    if (copied_count >= _GATE_SALVAGE_PRECAPTURE_MAX_FILES
                            or copied_bytes + st_size > _GATE_SALVAGE_PRECAPTURE_MAX_BYTES):
                        continue
                    with contextlib.suppress(PermissionError):
                        _copy_gate_patch_file(src_file, directory / 'baseline' / file_rel)
                        copied_count += 1
                        copied_bytes += st_size
        except (HarnessError, OSError) as capture_exc:
            capture_error = capture_exc
        try:
            yield
        except BaseException as error:
            exc = error
            raise
        finally:
            details = getattr(exc, 'details', {}) or {}
            scope_state = record.get('scope_verified')
            salvageable_unreadable = (
                record.get('scope_error_unreadable') is True
                or details.get('scope_error_unreadable') is True
                or details.get('unreadable_file') is True
            )
            if (record.get('isolated_worktree_committed') is not True
                    and (scope_state is True or salvageable_unreadable or exc is not None)):
                try:
                    _write_gate_salvage(
                        args, wt, scopes, record, stream_id, directory, capture_error,
                        worker_changes=(worker_changes if worker_changes is not None
                                        else set(record.get('worker_changed_files') or ())),
                        negative=negative,
                    )
                except (HarnessError, OSError, subprocess.SubprocessError, UnicodeError) as salvage_exc:
                    record['salvage_error'] = str(salvage_exc)
                if record.get('salvaged_patch_file') and record.get('delivery_outcome') == 'unmerged_failed':
                    record['delivery_outcome'] = 'salvaged_draft'


_VERIFY_INPUT_NAME = re.compile(
    r'^(?:test|verify|assertions?|conftest)(?:[_.-]|$)|(?:^|[_.-])(?:tests?|[ar]?tol|tolerances?|thresholds?)(?:[_.-]|$)',
    re.I,
)
_VERIFY_INPUT_OPTIONS = frozenset({
    '--config', '--config-file', '--tolerance', '--tolerance-file', '--thresholds', '--threshold-file',
    '--baseline', '--baseline-file', '--rtol-file', '--atol-file', '--start-directory',
})


_VERIFY_ABSOLUTE_PATH = re.compile(
    r"""(?:^|(?<=[\s"'\x60;|&<>(){},:=])|(?<=\s-[A-Za-z]))"""
    r"""(?:(?P<quote>["'])(?P<quoted>(?:[A-Za-z]:[/\\]|/).*?)(?P=quote)"""
    r"""|(?P<bare>(?:[A-Za-z]:[/\\]|/)[^\s"'\x60;|&<>(){},:]*))"""
)


def _check_verify_cmd_portability(verify_cmd: str, root: Path):
    def canonical_path(raw):
        if not raw or raw.startswith(('\\\\', '//')):
            return None
        mounted = re.match(r'^/mnt/([a-z])(?:/(.*))?$', raw, re.IGNORECASE)
        if mounted:
            raw = f'{mounted[1]}:/{mounted[2] or ""}'
        if re.match(r'^[a-zA-Z]:[/\\]', raw):
            return 'windows', ntpath.normpath(raw).replace('\\', '/').casefold().rstrip('/')
        if raw.startswith('/'):
            return 'posix', posixpath.normpath(raw).rstrip('/')
        return None

    if not verify_cmd:
        return
    resolved_root = Path(root).expanduser().resolve()
    anchor_root = next((anc for anc in (resolved_root, *resolved_root.parents) if os.path.lexists(anc / '.git')), resolved_root)
    canon_root = canonical_path(str(anchor_root)) or canonical_path(str(root)) or canonical_path(str(Path(root).absolute()))
    if not canon_root:
        return
    root_type, root_path = canon_root
    hits = []
    for match in _VERIFY_ABSOLUTE_PATH.finditer(verify_cmd):
        candidate = (match['quoted'] or match['bare']).split('::', 1)[0]
        canon_cand = canonical_path(candidate)
        if not canon_cand:
            continue
        path_type, location = canon_cand
        if path_type == root_type and (location == root_path or location.startswith(root_path + '/')):
            if candidate not in hits:
                hits.append(candidate)
    if hits:
        raise HarnessError(
            f'验收命令硬编码了宿主主仓绝对路径（隔离 worktree 中会导致测旧码不测新码）: {hits[0]}',
            'verify_cmd_hardcoded_host_path', hardcoded_paths=hits,
        )


def _protect_verification_inputs(command, directory, scopes):
    """Keep existing, explicitly named acceptance inputs outside the worker's write scope."""
    root = Path(directory).resolve()
    fold = os.name == 'nt' or root.as_posix().startswith('/mnt/')
    conflicts = set()

    def writable(path):
        rel = path.relative_to(root).as_posix()
        return rel if not scopes or _scope_matches(rel, scopes, fold) else None

    def inspect(script, cwd, *, unwrap):
        lexer = shlex.shlex(script, posix=True, punctuation_chars=';&|()<>\n')
        lexer.whitespace = ' \t\r'
        lexer.whitespace_split = True
        if os.name == 'nt':
            lexer.escape = ''
        try:
            words = list(lexer)
        except ValueError:
            return
        for separator, group in itertools.groupby(words, lambda word: bool(word and all(ch in ';&|()<>\n' for ch in word))):
            if separator:
                continue
            argv = list(group)
            names = [ntpath.basename(word).lower().removesuffix('.exe') for word in argv]
            if names[0] in ('cd', 'pushd') and len(argv) > 1:
                path = (cwd / argv[-1]).resolve()
                if path.is_relative_to(root) and path.is_dir():
                    cwd = path
                continue
            if unwrap and names[0] in ('sh', 'bash', 'pwsh', 'powershell', 'cmd'):
                for index, word in enumerate(argv[:-1]):
                    if word.lower() in ('-c', '-lc', '-command', '/c'):
                        inspect(argv[index + 1], cwd, unwrap=False)
                        break
                continue
            pytest = any(name in ('pytest', 'py.test') for name in names)
            unittest = any(name == 'unittest' for name in names)
            option = ''
            for word in argv:
                if word.startswith('-'):
                    option, _, value = word.partition('=')
                    if not value:
                        continue
                else:
                    value = word
                value = value.split('::', 1)[0]
                named_option = (option in _VERIFY_INPUT_OPTIONS or (pytest and option == '-c')
                                or (unittest and option == '-s'))
                option = ''
                if not value or '\0' in value:
                    continue
                raw_path = Path(os.path.abspath(cwd / value))
                path = raw_path.resolve()
                if unittest and not path.exists() and re.fullmatch(r'[\w.]+', value):
                    parts = value.split('.')
                    for end in range(len(parts), 0, -1):
                        module = cwd.joinpath(*parts[:end]).with_suffix('.py')
                        if module.is_file():
                            path = module.resolve()
                            break
                if not (path.is_relative_to(root) or raw_path.is_relative_to(root)):
                    continue
                inside = raw_path if raw_path.is_relative_to(root) else path
                test_dir = any(part.casefold() in ('test', 'tests') for part in inside.relative_to(root).parts)
                if (path.is_file() or _is_link(raw_path)) and (
                    pytest or unittest or named_option or test_dir or _VERIFY_INPUT_NAME.search(inside.name)
                ):
                    for candidate in {path, raw_path}:
                        if candidate.is_relative_to(root) and (rel := writable(candidate)):
                            conflicts.add(rel)
                elif path.is_relative_to(root) and path.is_dir() and (pytest or unittest or test_dir):
                    for base, dirs, files in os.walk(path):
                        dirs[:] = [name for name in dirs if name not in ('.git', '__pycache__', '.venv', 'node_modules')]
                        for name in files:
                            if test_dir or _VERIFY_INPUT_NAME.search(name):
                                if rel := writable(Path(base) / name):
                                    conflicts.add(rel)
                                    break
                        if conflicts:
                            break

    inspect(str(command), root, unwrap=True)
    if conflicts:
        raise HarnessError(
            '验收命令显式引用的现有测试、配置或容差文件不得位于本流的写入范围内',
            'scope_violation', preflight_blocked=True, verification_protected_paths=sorted(conflicts),
        )


def _same_gate_verification_failure(entry, previous):
    if not previous or any(
        row.get('status') != 'verification_failed' or row.get('verification_executed') is not True
        or not isinstance(row.get('verify_output_tail'), str)
        for row in (entry, previous)
    ):
        return False
    code = entry.get('verify_exit_code')
    if code is None or code != previous.get('verify_exit_code'):
        return False
    tails = [
        row['verify_output_tail'].replace('\r\n', '\n').replace('\r', '\n').strip()[-1000:]
        for row in (entry, previous)
    ]
    return tails[0] == tails[1]


_GATE_OUT_OF_SCOPE_REPAIR_NOTICE = (
    '\n若核实报错根因完全位于 write_scope 之外的既有基线文件，且无法在授权范围内消除，'
    "请按阻断契约返回 result.status='blocked'，result.reason='insufficient_write_scope'（即 block_reason='insufficient_write_scope'），"
    '在 result.items 列出根因文件的仓库相对 POSIX 路径，'
    '并在 result.evidence 给出可复核的路径与报错依据。勿在授权文件内做无效试探修改。\n'
)

_VERIFY_CITED_PATH_RE = re.compile(r'[A-Za-z0-9_./\\-]+')
_VERIFY_CITED_EXTS = (
    '.py', '.f90', '.f', '.for', '.c', '.cpp', '.cc', '.h', '.hpp',
    '.jl', '.rs', '.md', '.tex', '.rst', '.json', '.toml', '.yaml', '.yml', '.sh', '.ps1',
)


def _verifier_cited_out_of_scope_contract(verify_output, root, scopes, negative=()):
    """提取上一轮验收输出提及且位于 write_scope 之外（或命中负向范围）的既有常规文件，供返修轮阻断复核。"""
    if not verify_output or (not scopes and not negative):
        return {}
    root_path = Path(root).resolve()
    fold = os.name == 'nt' or root_path.as_posix().startswith('/mnt/')
    candidates = set()
    for raw_tok in _VERIFY_CITED_PATH_RE.findall(str(verify_output)[-8000:]):
        tok = raw_tok.strip('./\\')
        if not tok or len(tok) > 512:
            continue
        if '/' in tok or '\\' in tok:
            parts = [p for p in tok.replace('\\', '/').split('/') if p and p != '.']
            if not parts or '..' in parts:
                continue
            max_tail = min(len(parts), 8)
            for start in range(len(parts) - max_tail, len(parts)):
                candidates.add('/'.join(parts[start:]))
        elif '.' in tok:
            base_parts = tok.split('.')
            if len(base_parts) >= 2 and all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', bp) for bp in base_parts):
                for end in range(len(base_parts), 0, -1):
                    candidates.add('/'.join(base_parts[:end]) + '.py')
            if tok.lower().endswith(_VERIFY_CITED_EXTS):
                candidates.add(tok)
    facts = {}
    for rel_cand in sorted(candidates):
        actual_rel = (
            worktree._find_actual_case_rel(root_path, rel_cand)
            if fold
            else (rel_cand if (root_path / rel_cand).exists() else None)
        )
        if not actual_rel or actual_rel == '.':
            continue
        full_path = root_path / actual_rel
        try:
            if _path_has_unsafe_link(full_path) or not full_path.is_file():
                continue
        except OSError:
            continue
        out_of_scope = bool(scopes and not _scope_matches(actual_rel, scopes, fold))
        in_negative = bool(negative and _scope_matches(actual_rel, negative, fold))
        if out_of_scope or in_negative:
            facts['insufficient_write_scope', actual_rel] = 'verifier_cited_outside_write_scope'
            if fold and rel_cand != actual_rel:
                facts['insufficient_write_scope', rel_cand] = 'verifier_cited_outside_write_scope'
    return facts


def run_physics_gate_loop(target_dir, task_desc, verify_cmd, worker_fn, verify_fn=None, max_rounds=3,
                          caller='caller', timeout_sec=600, write_scope=None, *, verify_base_env=None,
                          negative_scope_files=None, history=None, engine=None, ignore_patterns=None,
                          verify_timeout_sec=None, stream_wall_timeout_sec=None, verify_ephemeral_globs=None):
    if not str(verify_cmd).strip():
        raise HarnessError('--verify-cmd 不能为空白命令')

    cfg_verify_default = _positive_int(_headless_tunables().get('default_verify_timeout_sec')) or 300
    eff_verify_cap = _positive_int(verify_timeout_sec) or min(cfg_verify_default, max(1, int(timeout_sec)))
    eff_wall_cap = _positive_int(stream_wall_timeout_sec)
    loop_started = time.monotonic()

    def _remaining_wall():
        if eff_wall_cap is None:
            return None
        return eff_wall_cap - (time.monotonic() - loop_started)

    def default_verify(command, directory):
        rem = _remaining_wall()
        if rem is not None and rem <= 0:
            raise HarnessError(
                f'门禁总墙钟耗时超出预算 ({eff_wall_cap}s)',
                'timeout',
                timeout_kind='stream_wall_timeout',
                timeout_sec=eff_wall_cap,
                process_started=False,
            )
        v_to = eff_verify_cap if rem is None else max(1, min(eff_verify_cap, int(math.ceil(rem))))
        verify_env = _build_verify_env(verify_base_env)
        result = run_process(command, directory, timeout_sec=v_to, shell=True, env=verify_env, check=False)
        return result.returncode, (result.stdout + '\n' + result.stderr).strip()

    verifier = verify_fn or default_verify
    policy = _enforce_human_locks(engine, writable=True)
    if policy and policy['max_rounds'] is not None:
        max_rounds = min(max_rounds, policy['max_rounds'])
    scopes = _scope_patterns(write_scope or [])
    _protect_verification_inputs(verify_cmd, target_dir, scopes)
    file_only_scopes = {
        s for s in scopes
        if '*' not in s and '?' not in s and '[' not in s and not s.endswith('/')
        and os.path.lexists(Path(target_dir) / s) and (Path(target_dir) / s).is_file()
    }
    neg_scopes = _scope_patterns(negative_scope_files or [])
    fold = os.name == 'nt' or Path(target_dir).expanduser().resolve().as_posix().startswith('/mnt/')
    # Gate 必须记录验收生成的 build 产物，并检查工作代理是否越界修改它们。
    # 其余缓存目录沿用默认排除配置；显式授权的顶层目录重新纳入快照。
    ignored = _snapshot_ignore_dirs_for(scopes, include_build=True)
    if ignore_patterns is None:
        ignore_patterns = read_agentignore_patterns(target_dir)
    worker_changes = set()
    verification_changes = set()
    violations = set()
    verification_scope_violations = set()
    dirty_lockfiles = set()
    scope_check_label = 'post_worker_snapshot'
    history = [] if history is None else history
    status = 'verification_failed'
    last_error = ''
    scope_failure = {}
    fast_stat = None

    def checked_snapshot(phase, round_number=None):
        try:
            return snapshot_files(target_dir, ignore_dirs=ignored, ignore_patterns=ignore_patterns, fast_stat=fast_stat)
        except (HarnessError, OSError) as exc:
            scope_failure.update(scope_error_phase=phase, scope_error=str(exc))
            if round_number is not None:
                scope_failure['scope_error_round'] = round_number
            exc_details = getattr(exc, 'details', {}) or {}
            path = exc_details.get('snapshot_path') or getattr(exc, 'filename', None)
            if path is not None:
                scope_failure['scope_error_path'] = str(path)
            if exc_details.get('unreadable_file'):
                scope_failure['scope_error_unreadable'] = True
            return None

    initial = checked_snapshot('preflight')
    initial_keys = {(k.casefold() if fold else k) for k in initial} if initial is not None else None
    fast_stat = any(isinstance(value, str) and value.startswith('stat:') for value in (initial or {}).values())
    rounds = range(1, max_rounds + 1) if initial is not None else ()
    for number in rounds:
        rem_before_round = _remaining_wall()
        if rem_before_round is not None and rem_before_round <= 0:
            status = 'timeout'
            history.append({
                'round': number,
                'passed': False,
                'status': 'timeout',
                'verify_exit_code': None,
                'verification_executed': False,
                'timeout_kind': 'stream_wall_timeout',
                'timeout_sec': eff_wall_cap,
                'error': f'门禁总墙钟耗时超出预算 ({eff_wall_cap}s)',
            })
            break
        before_worker = initial if number == 1 else checked_snapshot('pre_worker', number)
        if before_worker is None:
            break
        prompt = (f"按授权任务修改当前目录，允许写入范围为 {scopes or '调用方授权的目标工作目录'}。"
                  f'严禁在目标工作目录外创建、修改或删除任何文件或目录（含严禁向目录外执行 git worktree add）。\n'
                  f'{task_desc}\n验收命令为 {verify_cmd}。不得通过放宽验收要求取得通过。'
                  f'Git 提交与推送由当前总控负责。不要调用本编排器或改变其他会话。'
                  + (_GATE_OUT_OF_SCOPE_REPAIR_NOTICE if number >= 2 else '\n')
                  + f'上一轮反馈:\n{last_error[-3500:]}')
        entry = {'round': number, 'passed': False, 'verify_exit_code': None, 'verification_executed': False}
        emit_event('gate_round_started', round=number, caller=caller)
        worker_ok = False
        try:
            _enforce_human_locks(engine, writable=True, round_number=number)
            entry['worker_summary'] = worker_fn(prompt, number)
            worker_ok = True
        except HarnessError as exc:
            status = exc.status
            entry.update(error=str(exc), status=exc.status, **exc.details)
            last_error = str(exc)
        except Exception as exc:
            status = 'failed'
            entry.update(error=str(exc), status='failed')
            last_error = str(exc)
        after_worker = checked_snapshot('post_worker', number)
        if after_worker is None:
            entry.update(scope_verified=False, scope_status='failed', **scope_failure)
            if status == 'blocked':
                entry['status'] = status = 'failed'
                entry.pop('blockage', None)
                entry['error'] = scope_failure['scope_error']
            history.append(entry)
            break
        round_changes = changed_files(before_worker, after_worker)
        entry['scope_verified'] = True
        worker_changes.update(round_changes)
        round_violations = [
            path for path in round_changes
            if (scopes and (
                not _scope_matches(path, scopes, fold)
                or any(
                    (path.casefold() if fold else path).startswith((fo.casefold() if fold else fo) + '/')
                    for fo in file_only_scopes
                )
            )) or (neg_scopes and _scope_matches(path, neg_scopes, fold))
        ]
        violations.update(round_violations)
        entry['worker_changed_files'] = round_changes
        if round_violations:
            status = 'scope_violation'
            entry.update(status=status, scope_violations=round_violations)
            if 'blockage' in entry:
                entry.pop('blockage')
                entry['error'] = '工作代理写入越界'
            worker_ok = False
        if worker_ok:
            verify_timed_out = False
            try:
                _enforce_human_locks(engine, writable=True, round_number=number)
                entry['verification_executed'] = True
                code, output = verifier(verify_cmd, target_dir)
                status = 'ok' if code == 0 else 'verification_failed'
                entry.update(verification_executed=True, verify_exit_code=code, verify_output_tail=output[-2000:],
                             passed=code == 0, status=status)
                last_error = output
            except HarnessError as exc:
                status = exc.status
                verify_timed_out = (exc.status == 'timeout')
                entry.update(error=str(exc), status=exc.status, **exc.details)
                if verify_timed_out:
                    entry['verify_timed_out'] = True
                if 'process_started' in exc.details:
                    entry['verification_executed'] = exc.details['process_started'] is True
                last_error = str(exc)
            except Exception as exc:
                status = 'failed'
                entry.update(error=str(exc), status='failed')
                last_error = str(exc)
            after_verify = checked_snapshot('post_verify', number)
            if after_verify is None:
                entry.update(passed=False, scope_verified=False, scope_status='failed', **scope_failure)
                history.append(entry)
                break
            verify_changes = changed_files(after_worker, after_verify)
            verification_changes.update(verify_changes)
            entry['verification_changed_files'] = verify_changes
            tier_c_viols = []
            tier_b_locks = []
            for path in verify_changes:
                in_authorized = bool(scopes and _scope_matches(path, scopes, fold) and not (neg_scopes and _scope_matches(path, neg_scopes, fold)))
                if not scopes and not (neg_scopes and _scope_matches(path, neg_scopes, fold)):
                    continue
                if in_authorized:
                    continue
                cls = _classify_verify_side_effect(
                    path, initial_keys=initial_keys, negative=neg_scopes,
                    fold=fold, ephemeral_globs=verify_ephemeral_globs,
                )
                if cls == 'C':
                    tier_c_viols.append(path)
                elif cls == 'B':
                    tier_b_locks.append(path)
            if tier_c_viols:
                violations.update(tier_c_viols)
                verification_scope_violations.update(tier_c_viols)
                scope_check_label = 'post_verify_snapshot'
                status = 'scope_violation'
                entry.update(
                    passed=False,
                    status='scope_violation',
                    verification_scope_violations=sorted(tier_c_viols),
                    scope_violations=sorted(set(entry.get('scope_violations') or ()) | set(tier_c_viols)),
                )
            elif status != 'ok':
                if tier_b_locks:
                    entry['verify_side_effects_tier_b'] = sorted(tier_b_locks)
                    if status == 'verification_failed' and number < max_rounds:
                        cleaned_b = _cleanup_verify_tier_b_files(
                            target_dir, tier_b_locks, initial_keys=initial_keys, fold=fold,
                        )
                        if cleaned_b:
                            entry['cleaned_tier_b_files'] = cleaned_b
            elif tier_b_locks:
                dirty_lockfiles.update(tier_b_locks)
                scope_check_label = 'post_verify_snapshot'
                status = 'verify_dirty_worktree'
                entry.update(
                    passed=False,
                    status='verify_dirty_worktree',
                    verify_dirty_lockfiles=sorted(tier_b_locks),
                    error=f'验收命令退出码为 0 但生成了未授权依赖锁文件（{", ".join(sorted(tier_b_locks))}），已阻断脏工作树自动合并',
                )
        previous = history[-1] if history else None
        history.append(entry)
        if status != 'verification_failed' or not entry['verification_executed']:
            break
        prev_verify_substantive = [
            p for p in ((previous or {}).get('verification_changed_files') or ())
            if _classify_verify_side_effect(
                p, initial_keys=initial_keys, negative=neg_scopes,
                fold=fold, ephemeral_globs=verify_ephemeral_globs,
            ) != 'A'
        ]
        if (
            number >= 2
            and not round_changes
            and not prev_verify_substantive
            and _same_gate_verification_failure(entry, previous)
        ):
            entry['verify_stalled_identical_failure'] = True
            break
    final = checked_snapshot('final') if not scope_failure else None
    raw_net_changes = changed_files(initial, final) if final is not None else None
    if raw_net_changes is not None:
        worker_keys = {(p.casefold() if fold else p) for p in worker_changes}
        changes = [
            p for p in raw_net_changes
            if (p.casefold() if fold else p) in worker_keys
            or _classify_verify_side_effect(
                p, initial_keys=initial_keys, negative=neg_scopes,
                fold=fold, ephemeral_globs=verify_ephemeral_globs,
            ) != 'A'
        ]
    else:
        changes = None
    extra_quota = {k: history[-1][k] for k in ('preflight_blocked', 'quota_backend', 'quota_execution_side', 'quota_cooldown',
                                             'quota_fuse_triggered', 'user_confirmation_required', 'user_choices')
                   if history and k in history[-1]} if status == 'quota_exhausted' else {}
    scope_error = {'error': scope_failure['scope_error'], **scope_failure} if scope_failure else {}
    if scope_failure and status not in ('quota_exhausted', 'cancelled', 'timeout', 'scope_violation'):
        if history and history[-1].get('status') == 'blocked':
            history[-1].update(status='failed', scope_verified=False, error=scope_failure['scope_error'])
            history[-1].pop('blockage', None)
        status = 'failed'
    extra_verify_viols = (
        {'verification_scope_violations': sorted(verification_scope_violations)}
        if verification_scope_violations else {}
    )
    extra_dirty_locks = (
        {
            'verify_dirty_lockfiles': sorted(dirty_lockfiles),
            'error': history[-1].get('error') or f'验收生成未授权依赖锁文件：{", ".join(sorted(dirty_lockfiles))}',
        }
        if status == 'verify_dirty_worktree' and dirty_lockfiles else {}
    )
    timeout_details = {}
    blockage = history[-1].get('blockage') if status == 'blocked' and history else None
    if status == 'timeout' and history:
        timeout_details = {k: history[-1][k] for k in (
            'timeout_kind', 'timeout_sec', 'hard_timeout_sec', 'stall_timeout_sec', 'idle_sec', 'verify_timed_out',
        ) if k in history[-1]}
    last_ver_code = history[-1].get('verify_exit_code') if history else None
    out = {'status': status, 'gate_passed': status == 'ok', 'circuit_breaker_triggered': status != 'ok',
           'rounds_used': len(history), 'verify_cmd': verify_cmd, 'history': history,
           'verification_executed': any(item.get('verification_executed') for item in history),
           'verify_exit_code': last_ver_code,
           'caller': caller, 'handoff_to_caller': True, 'changed_files': changes,
           'worker_changed_files': sorted(worker_changes), 'verification_changed_files': sorted(verification_changes),
           'scope_violations': sorted(violations), 'scope_check': 'unverified' if scope_failure else scope_check_label,
           'scope_verified': not scope_failure,
           'scope_notice': '需使用独立任务目录，快照无法区分并发写入来源。验收命令产物按 C->B->A 三级分类，非白名单越界写按 scope_violation 拦截。',
            **extra_verify_viols, **extra_dirty_locks, **extra_quota, **scope_error, **timeout_details,
            **({'verify_stalled_identical_failure': True}
               if history and history[-1].get('verify_stalled_identical_failure') else {}),
            **({'blockage': blockage} if blockage else {})}
    return _attach_four_status_fields(out, readonly=False)


def _args_backends(args, *, refresh_model_cache=None):
    if refresh_model_cache is None:
        refresh_model_cache = not getattr(args, 'dry_run', False)
    return probe_backends(args.codex_input_budget, args.agy_input_budget, getattr(args, 'discover_models', False),
                          refresh_model_cache=refresh_model_cache,
                          refresh_usage=bool(getattr(args, 'refresh_usage', False)),
                          claude_input_budget=args.claude_input_budget, dsh_input_budget=args.dsh_input_budget)


def _target(args):
    target = Path(args.target).expanduser().resolve()
    if not target.exists():
        raise HarnessError(f'目标不存在: {target}')
    return target, target if target.is_dir() else target.parent


def _escape_glob_literal(path):
    return re.sub(r'[*?\[]', lambda match: f'[{match[0]}]', path)


def _output_snapshot_patterns(args, root):
    raw_output = getattr(args, 'output', '')
    if not raw_output:
        return []
    try:
        output = Path(raw_output).expanduser()
        resolved = output.resolve()
        rel = resolved.relative_to(root)
        if rel == Path('.') or resolved.is_dir() or _path_has_unsafe_link(output):
            return []
    except (OSError, RuntimeError, ValueError):
        return []
    args._output_inside_target = True
    # 原子回执写入使用同目录、当前进程号与 UUID 组成的临时文件名。
    temp = rel.with_name(f'.{rel.name}.tmp.{os.getpid()}.').as_posix()
    return [_escape_glob_literal(rel.as_posix()), _escape_glob_literal(temp) + '[0-9a-f]' * 32]


def _dispatch_snapshot_patterns(args, root):
    patterns = [] if getattr(args, 'dry_run', False) else read_agentignore_patterns(root)
    return patterns + _output_snapshot_patterns(args, root)


def _input_envelope(args, target, stream=None):
    stream = stream or {}
    root = target if target.is_dir() else target.parent
    files = stream.get('files', getattr(args, 'files', []))
    negative = stream.get('negative_scope_files', getattr(args, 'negative_scope_file', []))
    contract = stream.get('env_contract', '')
    if not isinstance(files, list) or not isinstance(negative, list) or not isinstance(contract, str):
        raise HarnessError('files 与 negative_scope_files 必须为路径列表，env_contract 必须为字符串')
    negative = _scope_patterns(negative)
    selected = [target.name] if target.is_file() else []
    resolved_root = root.resolve()
    for value in files:
        rel = _literal_input_path(value)
        path = root / rel
        if (not path.is_file() or not path.resolve().is_relative_to(resolved_root)
                or any(_is_link(p) for p in (path, *path.parents) if root in p.parents)):
            raise HarnessError(f'files 仅接受目标目录内无链接的具体文件: {value}')
        selected.append(rel)
    return list(dict.fromkeys(selected)), negative, contract


def _validate_ref_files(raw_ref_files, *, target_dir=None, unredact=False):
    """统一复用 engines.validate_reference_files 校验跨工作区只读参考文件（含 WSL 路径转换、链接与敏感文件拒收、dict 归约与脱敏还原）。"""
    if not raw_ref_files:
        return []
    validated = validate_reference_files(raw_ref_files, target_dir=target_dir, unredact=unredact)
    return [rec['logical_path'] for rec in validated]


def _resolve_ref_records(args, stream=None, *, target_dir=None, unredact=False):
    stream = stream or {}
    if 'ref_files' in stream and stream['ref_files'] is not None:
        raw = stream['ref_files']
    else:
        raw = getattr(args, 'ref_files', []) if args is not None else []
    return validate_reference_files(raw, target_dir=target_dir, unredact=unredact) if raw else []


def _resolve_ref_files(args, stream=None, *, target_dir=None, unredact=False):
    return [r['logical_path'] for r in _resolve_ref_records(args, stream, target_dir=target_dir, unredact=unredact)]


def _input_contract(files, negative, contract):
    return (('\n指定输入文件：' + ', '.join(files)) if files else '') + (
        '\n禁止修改：' + ', '.join(negative) if negative else '') + ('\n环境约定：' + contract if contract else '')


def _task_prompt(kind, caller, target, readonly, scopes, text, boundary):
    location = str(target) + (f'（相对路径: {target.name}）' if target.is_file() else '')
    access = '只读完成任务，正文通过回执返回。' if readonly else f"允许写入范围 {scopes or '调用方授权的目标工作目录'}。"
    polish = ('【润色防幻觉硬约束】严禁新增原稿与任务说明中不存在的陌生学科术语、虚构算例名称（如未在代码中出现的领域词）、'
              '未声明的命令行参数、文件名或无依据的定量数字；仅优化表达清晰度与逻辑结构。\n' if kind == 'polish' else '')
    review = ('【审查分级】仅将具有明确失效或复现链路的实质缺陷标为阻断级，其余细节建议仅作参考记录，不借极端假想反复打回。\n'
              if kind == 'review' else '')
    return (f'任务类型 {kind}。当前总控 {caller}。工作目录为当前目录。任务目标 {location}。\n' + access
            + '严禁在目标工作目录外创建、修改或删除任何文件或目录（含严禁向目录外执行 git worktree add）。'
            + '不要调用本编排器，不要修改其他会话或全局配置。\n' + boundary + '\n' + polish + review + text
            + '\n按给定 JSON Schema 返回正文、证据及未验证事项。')


def _raw_task_body(args):
    if getattr(args, 'task_file', None):
        raw = Path(args.task_file).expanduser().resolve().read_text(encoding='utf-8-sig')
    else:
        raw = getattr(args, 'task', None) or ''
    return raw.strip()


def _task_text(args):
    text = _raw_task_body(args)
    if not text:
        raise HarnessError('任务内容为空')
    return (getattr(args, 'user_prompt', '') + '\n' + text).strip()


def _git_head(root):
    try:
        _r_res = Path(root).expanduser().resolve()
        if not (_facade.is_mock_object(subprocess.run) or _facade.is_mock_object(subprocess.Popen)):
            if not any(os.path.lexists(p / '.git') for p in (_r_res, *_r_res.parents)):
                return None
        result = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'],
                                env=_clean_git_env(), capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _file_effective_bytes(path, rel, file_line_ranges=None):
    """计算显式文件有效字节数：若声明 file_line_ranges，则按真实 1-based 闭区间切片估算字节，否则取 lstat 整文件字节。"""
    path = Path(path)
    try:
        if _is_link(path) or not path.is_file():
            return 0
        full_size = path.lstat().st_size
    except OSError:
        return 0
    line_range = _lookup_inline_line_range(file_line_ranges, rel) if file_line_ranges else None
    if line_range is None:
        return full_size
    start_ln, end_ln = line_range
    try:
        sliced_lines = []
        with path.open('r', encoding='utf-8') as fh:
            for lineno, raw_line in enumerate(fh, 1):
                if '\0' in raw_line:
                    return full_size
                if lineno > end_ln:
                    break
                if lineno >= start_ln:
                    sliced_lines.append(f'{lineno}: {raw_line.rstrip(chr(10)).rstrip(chr(13))}')
        header = f'=== FILE: {rel} (lines {start_ln}-{end_ln}) ===\n'
        body = '\n'.join(sliced_lines) + '\n\n'
        return len((header + body).encode('utf-8'))
    except (OSError, ValueError):
        return full_size


def _line_ranges_cache_token(file_line_ranges):
    if not isinstance(file_line_ranges, dict) or not file_line_ranges:
        return ()
    items = []
    for k, v in file_line_ranges.items():
        if isinstance(v, (list, tuple)) and len(v) == 2 and type(v[0]) is int and type(v[1]) is int:
            items.append((_strip_leading_dot_slash(k), v[0], v[1]))
    return tuple(sorted(items))


def _target_metrics(requested_target, text, *, write_scope=None, cache=None, file_line_ranges=None):
    prompt_tokens = estimate_tokens_from_bytes(len((text or '').encode('utf-8')))
    try:
        target = Path(requested_target).expanduser().resolve()
        if target.is_file():
            size = _file_effective_bytes(target, target.name, file_line_ranges=file_line_ranges)
            return 1, estimate_tokens_from_bytes(size) + prompt_tokens
        scopes = []
        if write_scope:
            raw_scopes = [write_scope] if isinstance(write_scope, str) else list(write_scope)
            scopes = [s.strip().replace('\\', '/') for s in raw_scopes if isinstance(s, str) and s.strip()]
        cache_key = (str(target), tuple(scopes), _line_ranges_cache_token(file_line_ranges))
        if isinstance(cache, dict) and cache_key in cache:
            base_count, base_tokens = cache[cache_key]
            return base_count, base_tokens + prompt_tokens
        # 当可写任务已显式声明具体 write_scope 文件（无通配符）时，按白名单估算，避免对大型算例目录做无关全盘扫描。
        if scopes and all(not any(ch in pat for ch in '*?[') for pat in scopes):
            scoped_count, scoped_tokens, any_resolved = 0, 0, False
            for rel in scopes:
                cand = (target / rel)
                try:
                    resolved_cand = cand.resolve()
                    resolved_cand.relative_to(target)
                except (OSError, ValueError):
                    continue
                if _is_link(cand) or not cand.exists():
                    continue
                any_resolved = True
                if cand.is_file():
                    eff_bytes = _file_effective_bytes(cand, rel, file_line_ranges=file_line_ranges)
                    scoped_tokens += estimate_tokens_from_bytes(eff_bytes)
                    scoped_count += 1
                elif cand.is_dir():
                    sub_recs = collect_target_files(
                        cand, verify_readable=False, respect_agentignore=True, max_files=_TARGET_METRICS_MAX_FILES
                    )
                    scoped_count += len(sub_recs)
                    scoped_tokens += sum(item['tokens'] for item in sub_recs)
            if any_resolved:
                base_count = max(1, scoped_count)
                if isinstance(cache, dict):
                    cache[cache_key] = (base_count, scoped_tokens)
                return base_count, scoped_tokens + prompt_tokens
        # 目录体量估算仅读元数据（lstat），不逐个 open() 文件，并遵循 .agentignore 避免大结果目录拖垮磁盘 I/O。
        records = collect_target_files(
            target, verify_readable=False, respect_agentignore=True, max_files=_TARGET_METRICS_MAX_FILES
        )
        base_count = max(1, len(records))
        base_tokens = sum(item['tokens'] for item in records)
        if isinstance(cache, dict):
            cache[cache_key] = (base_count, base_tokens)
        return base_count, base_tokens + prompt_tokens
    except (HarnessError, OSError):
        return 1, prompt_tokens


def _prepare_execution(backends, specs, batch, *, dry_run=False):
    for spec in specs:
        if spec:
            _enforce_human_locks(spec)
    if dry_run:
        return
    # Check all selected sides before sending even a model-listing request.
    _enforce_preflight_quota(backends, specs, batch=batch)
    for spec in specs:
        if not spec:
            continue
        prefix, model = _engine_parts(spec)
        _require_subscription(prefix, model)
        local_quota = inspect_backend_quota_and_availability(prefix, backends[prefix], model)
        if local_quota['quota_exceeded'] and not batch.retry:
            raise HarnessError('本地额度检查拒绝执行', 'quota_exhausted', quota_backend=prefix, preflight_blocked=True)
        try:
            if prefix == 'claude':
                _verify_claude_llm_ready(backends[prefix], model, batch)
            elif prefix == 'dsh':
                _verify_dsh_llm_ready(backends[prefix])
        except HarnessError as exc:
            exc.details.setdefault('requested_engine', spec)
            exc.details.setdefault('execution_environment', _execution_environment(backends[prefix]))
            raise
    codex_spec = next((spec for spec in specs if spec and _engine_parts(spec)[0] == 'codex'), None)
    if codex_spec and not _current_catalog(backends['codex']):
        try:
            _refresh_codex_listing(backends['codex'], batch)
        except HarnessError as exc:
            exc.details.setdefault('requested_engine', codex_spec)
            exc.details.setdefault('execution_environment', _execution_environment(backends['codex']))
            raise
    agy_spec = next((spec for spec in specs if spec and _engine_parts(spec)[0] == 'agy'), None)
    if not agy_spec:
        return
    info = backends.get('agy', {})
    if not info.get('execution_config_supported', True):
        raise HarnessError('CAE_AGY_HOME 仅用于离线配置探测，执行请使用当前 CLI 的真实用户配置')
    authenticated = info.get('authentication_status') == 'authenticated'
    needs_side_check = _can_fallback_agy(info) and not authenticated and bool(_find_windows_agy_in_wsl())
    if needs_side_check or not _current_catalog(info):
        try:
            backends['agy'] = _refresh_agy_listing(info, batch, refresh_model_cache=True)
        except HarnessError as exc:
            exc.details.setdefault('requested_engine', agy_spec)
            raise
    _enforce_preflight_quota(backends, specs, batch=batch)


def _planned_profile(args, backends, engine, tier, reason, text, kind, estimated_tokens):
    user_prompt = getattr(args, 'user_prompt', '')
    ticket = getattr(args, '_approved_ticket', None)
    explicit_eng = getattr(args, 'engine', '') or getattr(args, 'worker', '') or getattr(args, 'left', '')
    skip_prompt_tier = bool(ticket) and getattr(args, 'tier', 'auto') != 'auto'
    skip_prompt_engine = bool(ticket) and bool(explicit_eng) and not explicit_eng.strip().lower().startswith('role:')
    if user_prompt and not skip_prompt_tier:
        selected, selected_reason = _resolve_effective_tier(args.tier, kind, user_prompt, text, engine)
        if selected_reason.startswith(('user_description_', 'economy_')):
            tier, reason = selected, selected_reason
    if skip_prompt_engine:
        raw_body = _raw_task_body(args)
        ticket_streams = ticket.get('streams') if isinstance(ticket, dict) else ()
        allow_fuzzy = any(
            (s.get('execution_profile') or {}).get('profile_source') == 'prompt_fuzzy_model'
            for s in (ticket_streams or ()) if isinstance(s, dict)
        )
        prof_text = '' if (not allow_fuzzy and _extract_prompt_model_hint(raw_body)) else raw_body
        profile = resolve_execution_profile(backends, engine, tier, prof_text, kind, estimated_tokens)
        if (
            ticket_streams
            and not any((s.get('execution_profile') or {}).get('spec') == profile['spec']
                        for s in ticket_streams if isinstance(s, dict))
            and user_prompt
            and not _extract_prompt_model_hint(user_prompt)
        ):
            alt_prof = resolve_execution_profile(backends, engine, tier, user_prompt or text, kind, estimated_tokens)
            if any((s.get('execution_profile') or {}).get('spec') == alt_prof['spec']
                   for s in ticket_streams if isinstance(s, dict)):
                profile = alt_prof
    else:
        profile = resolve_execution_profile(backends, engine, tier, user_prompt or text, kind, estimated_tokens)
    prefix, _ = _engine_parts(engine)
    profile.update(requested_tier=args.tier, tier_reason=reason,
                   quota_status=backends.get(prefix, {}).get('quota_status', 'unknown_until_called'))
    if (args.tier != 'auto' and prefix == 'agy' and profile['effort_source'] != 'fixed_configuration'
            and profile['declared_effort'] is None and profile['cli_effort'] is None):
        profile['tier_adjustment'] = 'requested_tier_not_applied_no_catalog_declaration'
    return profile


def _profile_payload(profile):
    return {key: profile[key] for key in ('requested_engine', 'requested_tier', 'model', 'reasoning_effort',
                                          'declared_effort', 'effective_effort', 'selected_tier', 'tier_reason',
                                          'profile_source', 'effort_source', 'quota_status')} | {'execution_profile': profile}


def _invoke_gate_round(worker, *args, previous, round_number, isolated, variant_changed=False,
                       gate_references=None, **kwargs):
    """Use the prior round only after a completed, scope-checked verifier failure."""
    invocation = kwargs['receipt']
    resume = None
    if gate_references is not None:
        kwargs['gate_references'] = gate_references
    if previous is not None:
        saved = previous['invocation']
        reason, warning = _resume_blocker(saved)
        if reason == 'agy_background_turn_in_progress':
            _reject_resume(saved.get('provider_session_id'), reason, warning)
        code = previous.get('verify_exit_code')
        if variant_changed:
            reason = 'execution_variant_changed'
        elif round_number > 3:
            reason = 'automatic_resume_limit'
        elif (previous.get('status') != 'verification_failed' or previous.get('verification_executed') is not True
              or type(code) is not int or code <= 0 or code in (126, 127, 9009)):
            reason = 'verification_failure_unconfirmed'
        elif not isolated or previous.get('scope_verified') is not True or previous.get('scope_violations'):
            reason = 'isolated_scope_unconfirmed'
        elif kwargs.get('ephemeral') or not saved.get('persist_session'):
            reason = 'session_persistence_disabled'
        elif (not reason and (saved.get('resumable') is not True or saved.get('invocation_started') is not True
                              or not saved.get('provider_session_id') or not saved.get('session_store_id'))):
            reason = 'session_unavailable'
        if reason:
            invocation['resume_skip_reason'] = reason
        else:
            resume = saved
    invocation['session_start'] = 'warm' if resume else 'cold'
    if not resume:
        return worker(*args, **kwargs)
    try:
        return worker(*args, resume=resume, gate_resume=True, **kwargs)
    except HarnessError as exc:
        if (exc.status != 'session_not_resumable' or exc.details.get('resume_preflight_cold_allowed') is not True
                or invocation.get('launch_attempted')):
            raise
        invocation.clear()
        invocation.update(session_start='cold', resume_fallback_reason=exc.details['resume_blocked_reason'])
        return worker(*args, **kwargs)


def _run_cli_gate(args, root, requested_target, text, caller, engine, backends, scopes, profile, kind, estimated_tokens, batch,
                  *, verify_base_env=None, ref_files=None, worker_extra_env=None, logical_target_dir=None,
                  negative_scope_files=None, observer=None, stream_id='S1', ignore_patterns=None):
    receipts = []
    history = []
    block_contract = _block_contract(text, logical_target_dir or root, scopes, False, negative_scope_files or ())
    current = profile
    prefix, _ = _engine_parts(engine)
    retry_on_failure = (args.tier == 'auto' and profile['tier'] not in ('max', 'ultra')
                        and not profile['tier_reason'].startswith('user_description_'))
    gate_stall = getattr(args, 'stall_timeout', None)
    verify_stall = getattr(args, 'verify_stall_timeout', None)

    def variant_key(selected):
        return (selected['spec'], selected['cli_effort'], selected['capacity']['cli_context_window_tokens'])

    def worker(prompt, number):
        nonlocal current
        if number > getattr(args, '_ticket_round_limit', number):
            raise HarnessError('当前轮次超出票据授权', 'ticket_invalid')
        previous = current
        escalation_blocked_reason = None
        if number == 2 and retry_on_failure:
            candidate = _planned_profile(args, backends, engine, 'max', 'gate_retry_escalated_max', text, kind, estimated_tokens)
            old = previous.get('declared_effort')
            new = candidate.get('declared_effort')
            if (not candidate.get('execution_blocked_reason') and variant_key(candidate) != variant_key(previous)
                    and new in EFFORT_LADDER and (old is None or EFFORT_LADDER.index(new) > EFFORT_LADDER.index(old))):
                ticket_allows_escalation = True
                if getattr(args, '_approved_ticket', None):
                    try:
                        _check_ticket_execution(
                            args, candidate, requested_target, kind, text,
                            write_scope=scopes, verify_cmd=args.verify_cmd, round_number=number,
                        )
                    except HarnessError as exc:
                        if exc.status != 'ticket_invalid':
                            raise
                        ticket_allows_escalation = False
                        escalation_blocked_reason = 'approved_ticket_constraint'
                if ticket_allows_escalation:
                    current = candidate
        invocation = {}
        entry = {'execution_profile': current, 'invocation': invocation, 'variant_changed': variant_key(current) != variant_key(previous)}
        prior_round = {**history[-1], **receipts[-1]} if history else None
        if escalation_blocked_reason:
            entry['escalation_blocked_reason'] = escalation_blocked_reason
        receipts.append(entry)
        extra_kw = {'ref_files': ref_files} if ref_files else {}
        round_contract = dict(block_contract or {})
        if number >= 2 and prior_round:
            prompt_fb_idx = prompt.rfind('上一轮反馈:\n')
            prompt_fb = prompt[prompt_fb_idx + len('上一轮反馈:\n'):] if prompt_fb_idx >= 0 else ''
            combined_verify = '\n'.join(filter(None, (
                prompt_fb,
                prior_round.get('verify_output_tail') or '',
                prior_round.get('error') or '',
            )))
            round_contract.update(_verifier_cited_out_of_scope_contract(
                combined_verify,
                logical_target_dir or root, scopes, negative_scope_files or (),
            ))
        if round_contract:
            extra_kw['block_contract'] = round_contract
        if worker_extra_env is not None:
            extra_kw['extra_env'] = worker_extra_env
        if logical_target_dir is not None:
            extra_kw['logical_target_dir'] = logical_target_dir
        obs_kw = {'round_num': number}
        if observer is not None:
            obs_kw.update(observer=observer, stream_id=stream_id)
        if gate_stall is not None:
            obs_kw['stall_timeout_sec'] = gate_stall
        extra_kw.update(_filter_obs_kwargs('invoke_edit_worker', invoke_edit_worker, obs_kw))
        return _invoke_gate_round(
            invoke_edit_worker, current['spec'], root, prompt, backends, args.timeout, current['cli_effort'], args.retry_quota,
            previous=prior_round, round_number=number, isolated=logical_target_dir is not None,
            variant_changed=entry['variant_changed'], gate_references=gate_references, profile=current, batch=batch,
            receipt=invocation, isolation=getattr(args, 'isolation', ''), stage_files=getattr(args, '_stage_files', None),
            ephemeral=getattr(args, 'ephemeral', False), plan_dir=getattr(args, 'plan_dir', ''),
            caller=getattr(args, 'caller', None), write_scope=scopes, **extra_kw,
        )

    gate_wall_start = time.monotonic()
    gate_kw = {'ignore_patterns': ignore_patterns} if ignore_patterns is not None else {}
    cli_v_timeout = _positive_int(getattr(args, 'verify_timeout', None))
    cli_wall_timeout = _positive_int(getattr(args, 'stream_wall_timeout', None))
    cfg_v_default = _positive_int(_headless_tunables().get('default_verify_timeout_sec')) or 300
    eff_v_timeout = cli_v_timeout or min(cfg_v_default, max(1, int(args.timeout)))
    gate_kw['verify_timeout_sec'] = eff_v_timeout
    if cli_wall_timeout is not None:
        gate_kw['stream_wall_timeout_sec'] = cli_wall_timeout
    if verify_base_env is not None:
        gate_kw['verify_base_env'] = verify_base_env
    if negative_scope_files:
        gate_kw['negative_scope_files'] = negative_scope_files
    if observer is not None or verify_stall is not None:
        def _observed_verify(command, directory):
            v_to = eff_v_timeout
            if cli_wall_timeout is not None:
                rem_wall = cli_wall_timeout - (time.monotonic() - gate_wall_start)
                if rem_wall <= 0:
                    raise HarnessError(
                        f'单流总墙钟超时预算已耗尽 ({cli_wall_timeout}s)',
                        'timeout',
                        finished_reason='stream_wall_timeout',
                    )
                v_to = max(1, min(eff_v_timeout, int(math.ceil(rem_wall))))
            if observer is not None:
                observer.mark_stream_phase(stream_id, 'verifying', summary=f'{stream_id} verify_cmd')
            verify_env = _build_verify_env(verify_base_env)
            res = _run_observed_verification(
                command, directory, timeout=v_to, env=verify_env, observer=observer,
                client=prefix, stream_id=stream_id, stall_timeout=verify_stall,
            )
            if cli_wall_timeout is not None and (time.monotonic() - gate_wall_start) > cli_wall_timeout:
                raise HarnessError(
                    f'单流总墙钟超时预算已耗尽 ({cli_wall_timeout}s)',
                    'timeout',
                    finished_reason='stream_wall_timeout',
                )
            return res.returncode, (res.stdout + '\n' + res.stderr).strip()
        gate_kw['verify_fn'] = _observed_verify
    with contextlib.ExitStack() as ref_cleanup:
        gate_references = {'cleanup': ref_cleanup} if ref_files and prefix == 'codex' else None
        result = run_physics_gate_loop(
            root, f'任务目标 {requested_target}。\n' + text, args.verify_cmd, worker,
            max_rounds=min(args.max_rounds, getattr(args, '_ticket_round_limit', args.max_rounds)),
            caller=caller, timeout_sec=args.timeout, write_scope=scopes, history=history, engine=engine, **gate_kw,
        )
    for entry, receipt in zip(result['history'], receipts):
        entry.update(receipt)
        entry['escalated'] = receipt['variant_changed'] and bool(receipt['invocation'].get('invocation_started'))
    last = next((entry['execution_profile'] for entry in reversed(result['history'])
                 if entry.get('invocation', {}).get('invocation_started')), profile)
    result.update(_profile_payload(last))
    result['quota_status'] = backends.get(prefix, {}).get('quota_status', last['quota_status'])
    return result


def _gate_can_replay(result, before, root, ignore_dirs=None, ignore_patterns=None):
    """第二轮、验收已执行、出现过改动或快照无法核对时，均不可自动重放。"""
    if (before is None or result.get('scope_verified') is not True
            or result.get('changed_files') != [] or result.get('worker_changed_files')
            or result.get('verification_changed_files') or result.get('rounds_used') != 1):
        return False
    entry = result['history'][0]
    if (entry.get('verification_executed') or entry.get('verify_exit_code') is not None
            or not _quota_can_replay(entry, entry.get('invocation', {}))):
        return False
    scope = _safe_changes_report(before, root, [], True, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
    return scope['scope_verified'] and not scope['changed_files']


def _run_gate_with_fallback(args, root, requested_target, text, caller, engine, backends,
                            scopes, profile, kind, estimated_tokens, batch, meta, before,
                            *, worktree_choice, ignore_dirs=None, ignore_patterns=None, ref_files=None,
                            negative_scope_files=None, observer=None, stream_id='S1'):
    use_iso_wt, wt_reason = worktree_choice

    def _execute_in_dir(exec_root, exec_target, replay_before, verify_base_env, logical_root=None):
        obs_gate_kw = {'observer': observer, 'stream_id': stream_id} if observer is not None else {}
        res = _run_cli_gate(args, exec_root, exec_target, text, caller, engine, backends,
                            scopes, profile, kind, estimated_tokens, batch,
                            verify_base_env=verify_base_env, ref_files=ref_files,
                            worker_extra_env=verify_base_env, logical_target_dir=logical_root,
                            negative_scope_files=negative_scope_files, ignore_patterns=ignore_patterns, **obs_gate_kw)
        if (res.get('status') != 'quota_exhausted' or not getattr(args, 'fallback_on_quota', False)
                or getattr(args, '_approved_ticket', None) or 'quota_fallback' in meta
                or not _gate_can_replay(res, replay_before, exec_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)):
            return res
        fallback = _fallback_dispatch_engine(args, caller, engine, backends, text, isolation=getattr(args, 'isolation', ''))
        if not fallback:
            return res
        meta['quota_fallback'] = _quota_fallback_record(engine, fallback, res)
        try:
            _enforce_human_locks(fallback, writable=True)
            _prepare_execution(backends, (fallback,), batch)
            if not _workspace_unchanged(replay_before, exec_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns):
                meta.pop('quota_fallback')
                return res
            selected = _planned_profile(args, backends, fallback, profile['tier'], profile['tier_reason'],
                                         text, kind, estimated_tokens)
            _require_execution_profile(selected)
        except HarnessError as exc:
            # 本侧准备失败时保留原额度回执与门禁历史，便于总控复核两次尝试。
            return {**res, 'status': exc.status, 'error': str(exc), **exc.details}
        meta.update(engine=fallback)
        if 'worker_engine' in meta:
            meta['worker_engine'] = fallback
        meta.update(_profile_payload(selected))
        return _run_cli_gate(args, exec_root, exec_target, text, caller, fallback, backends,
                             scopes, selected, kind, estimated_tokens, batch,
                             verify_base_env=verify_base_env, ref_files=ref_files,
                             worker_extra_env=verify_base_env, logical_target_dir=logical_root,
                             negative_scope_files=negative_scope_files, ignore_patterns=ignore_patterns, **obs_gate_kw)

    if not use_iso_wt:
        return _execute_in_dir(root, requested_target, before, None, None)

    result = {}
    with (
        worktree.create_isolated_worktree(
            root, mode=wt_reason, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns, scopes=scopes,
        ) as wt,
        contextlib.ExitStack() as cleanup,
    ):
        if smoke_cmd := getattr(args, 'smoke_cmd', ''):
            result['smoke_check'] = worktree.run_worktree_smoke_check(
                wt, smoke_cmd, timeout_sec=getattr(args, 'smoke_timeout', 60),
                negative_scope_files=negative_scope_files,
            )
        cleanup.enter_context(_salvage_uncommitted_gate(
            args, wt, scopes, result, stream_id, negative=negative_scope_files or (),
        ))
        iso_target = (wt.iso_root / requested_target.relative_to(root)) if requested_target.is_file() else wt.iso_root
        result.update(_execute_in_dir(wt.iso_root, iso_target, wt.iso_before_snap, wt.tool_env, root))
        for h_entry in result.get('history') or ():
            h_inv = h_entry.get('invocation') if isinstance(h_entry, dict) else None
            if isinstance(h_inv, dict):
                h_inv['target_dir'] = str(root)
                h_inv.setdefault('worktree_exec_dir', str(wt.iso_root))
        result['isolated_worktree'] = True
        result['isolated_worktree_mode'] = wt.mode
        if (
            result.get('status') == 'ok'
            and result.get('gate_passed')
            and result.get('scope_verified')
            and not result.get('scope_violations')
        ):
            try:
                net_allowed = result.get('changed_files') if result.get('changed_files') is not None else (result.get('worker_changed_files') or [])
                commit_res = worktree.commit_isolated_changes(
                    wt, scopes, allowed_paths=net_allowed,
                    engine=result['execution_profile']['spec'], round_number=result['rounds_used'],
                )
            except HarnessError as exc:
                result.update(
                    status=exc.status,
                    gate_passed=False,
                    circuit_breaker_triggered=True,
                    error=str(exc),
                    **exc.details,
                )
                if exc.details.get('human_lock_reason') and result.get('history'):
                    result['history'][-1].update(status=exc.status, succeeded=False, **exc.details)
                _mark_uncommitted_worktree_changes(result)
                return _attach_four_status_fields(result, readonly=False)
            if commit_res.get('committed'):
                committed_files = list(commit_res.get('committed_files', []))
                result['isolated_worktree_committed'] = True
                result['committed_files'] = committed_files
                result['changed_files'] = list(committed_files)
                result['committed_file_digests'] = _committed_file_digests(root, committed_files)
            else:
                sr = commit_res.get('scope_report') or {}
                viols = sorted(set(result.get('scope_violations') or ()) | set(sr.get('scope_violations') or ()))
                result.update(
                    status='scope_violation' if viols else 'failed',
                    gate_passed=False,
                    circuit_breaker_triggered=True,
                    scope_violations=viols,
                )
                _mark_uncommitted_worktree_changes(result)
        else:
            _mark_uncommitted_worktree_changes(result)
        return _attach_four_status_fields(result, readonly=False)


def _print(payload):
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
    return EXIT_CODES.get(payload.get('status', 'ok'), 1)


def _fleet_profile_summary():
    prof = _fleet_profile()
    if not prof:
        return None
    summary = {
        'profile_id': prof.get('profile_id'),
        'evaluated_at': prof.get('evaluated_at'),
        'epoch_primary_client': prof.get('epoch_primary_client'),
        'epoch_primary_policy': prof.get('epoch_primary_policy'),
        'evaluation_policy': prof.get('evaluation_policy'),
        'roles': prof.get('roles'),
        'excluded_or_retiring': prof.get('excluded_or_retiring'),
        'runtime_tunables': prof.get('runtime_tunables'),
    }
    if isinstance(prof.get('native_agent_profiles'), dict):
        summary['native_agent_profiles'] = prof['native_agent_profiles']
    return summary



def _inspection_print(args, payload):
    if getattr(args, 'output', ''):
        _atomic_json(args.output, payload if getattr(args, 'no_redact_output', False) else _redact_public(payload))
    return _print(_redact_public(payload) if getattr(args, 'redact', False) else payload)


def cmd_probe(args):
    refresh = bool(getattr(args, 'discover_models', False))
    backends = _args_backends(args, refresh_model_cache=refresh)
    for prefix, info in backends.items():
        info['subscription_status'] = inspect_backend_quota_and_availability(prefix, info, info.get('model'), redact_usage=True)
    return _inspection_print(args, {'status': 'ok', 'caller': resolve_caller(args.caller),
                   'workspace_mode': detect_workspace_mode(),
                   'fleet_profile': _fleet_profile_summary(),
                   'capability_ledger': _fleet_profile().get('capability_ledger', {}),
                   'subscription_status': _fleet_profile().get('subscription_matrix', {}),
                   'backends': backends})


def cmd_assess(args):
    backends = _args_backends(args, refresh_model_cache=False)
    caller = resolve_caller(args.caller)
    local_backend = {'codex': 'codex', 'antigravity': 'agy', 'claude': 'claude', 'dsh': 'dsh'}.get(caller)
    scenarios = {kind: (kind, '') for kind in ('review', 'direction', 'polish', 'math', 'code', 'audit', 'gate')}
    scenarios['surface_review'] = ('review', '检查注释拼写')
    scenarios['economy_review'] = ('review', '省额度做常规代码审查')
    scenarios['economy_surface_review'] = ('review', '省额度检查注释拼写')
    recommendations = {}
    for name, info in backends.items():
        detected = bool(info.get('detected', info.get('available')))
        info['subscription_status'] = inspect_backend_quota_and_availability(name, info, info.get('model'), redact_usage=True)
        info['caller_relation'] = ('local' if name == local_backend else 'counterpart') if local_backend else 'unspecified'
        info['program_origin'] = ('windows_interop' if info.get('windows_interop') else 'native') if detected else None
        info['execution_environment'] = _execution_environment(info)
        info['capability_matrix'] = _capability_matrix(name, info)
        info['model_metadata_sources'] = {
            'context': 'codex_client_cache_context_fields' if name == 'codex' and any(
                model.get('context_window') or model.get('max_context_window') for model in info.get('models', [])) else
                'dsh_builtin_model_contract' if name == 'dsh' else None,
            'effort': ('codex_client_cache_reasoning_levels' if name == 'codex' and any(
                model.get('supported_efforts') for model in info.get('models', [])) else
                'agy_catalog_slug_suffix' if name == 'agy' and any(
                    _agy_slug_tier(model['slug'])[1] for model in info.get('models', [])) else
                'dsh_builtin_model_contract' if name == 'dsh' else None),
            'runtime_verified': False,
        }
        recommendations[name] = {}
        for scenario, (kind, prompt) in scenarios.items():
            tier, reason = select_task_tier(kind=kind, text=prompt)
            try:
                profile = resolve_execution_profile(backends, name + ':default', tier, prompt, kind=kind)
            except HarnessError as exc:
                profile = {'execution_blocked_reason': str(exc), 'status': exc.status}
            recommendations[name][scenario] = {**profile, 'requested_tier': 'auto', 'tier_reason': reason,
                                                'backend_detected': detected}
    resolved_roles = {}
    roles_cfg = (_fleet_profile().get('roles') or {}) if isinstance(_fleet_profile().get('roles'), dict) else {}
    for role_name in ('orchestrator', 'math', 'code', 'review', 'fast'):
        try:
            role_spec = _resolve_role_engine(backends, caller, f'role:{role_name}')
            cfg_entry = roles_cfg.get(role_name) if isinstance(roles_cfg.get(role_name), dict) else {}
            rec_tier = str(cfg_entry.get('recommended_tier') or '').strip().lower()
            role_tier = (rec_tier if rec_tier in TIER_CHOICES and rec_tier not in ('auto', 'ultra')
                         else ('low' if role_name == 'fast' else 'max'))
            role_kind = 'review' if role_name in ('fast', 'orchestrator') else role_name
            role_prof = resolve_execution_profile(backends, role_spec, role_tier, kind=role_kind)
            resolved_roles[role_name] = {
                'selected_engine': role_spec,
                'model': role_prof['model'],
                'reasoning_effort': role_prof['reasoning_effort'],
                'recommended_tier': role_tier,
                'dynamic_slot': True,
            }
        except HarnessError as exc:
            resolved_roles[role_name] = {'selected_engine': None, 'blocked_reason': str(exc), 'dynamic_slot': True}
    return _inspection_print(args, {'status': 'ok', 'caller': caller, 'workspace_mode': detect_workspace_mode(),
                   'fleet_profile': _fleet_profile_summary(),
                   'capability_ledger': _fleet_profile().get('capability_ledger', {}),
                   'subscription_status': _fleet_profile().get('subscription_matrix', {}),
                   'resolved_roles': resolved_roles,
                   'backends': backends,
                   'recommendations': recommendations,
                   'catalog_discovery_requested': args.discover_models,
                   'runtime_verified': False, 'controls_native_spawn_agent': False,
                   'notice': '能力矩阵和选路基于目录及策略。实际可用性、性能、有效上下文、压缩和委派行为仍需执行验证。'})


def _should_use_paper_compact_schema(
    args, target_path, files, readonly: bool, kind: str, *, stream=None, previous=None,
) -> bool:
    if not readonly or kind not in ('review', 'audit'):
        return False
    if getattr(args, 'full_prose', False):
        return False
    if isinstance(stream, dict) and stream.get('full_prose') is True:
        return False
    if getattr(args, 'compact_findings', False):
        return True
    if isinstance(stream, dict) and stream.get('compact_findings') is True:
        return True
    if isinstance(previous, dict) and 'compact_findings' in previous:
        return bool(previous.get('compact_findings'))
    if target_path is not None:
        tp = Path(target_path)
        if tp.is_file() and tp.suffix.lower() == '.tex':
            return True
    file_list = [str(f).strip() for f in (files or ()) if str(f).strip()]
    if file_list and all(f.lower().endswith('.tex') for f in file_list):
        return True
    return False


def _readonly_input_digest(hashes, reference_records):
    references = [(r['logical_path'], r['sha256']) for r in reference_records]
    payload = json.dumps({'files': hashes, 'references': references}, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _readonly_source_hashes(root_path: Path, files):
    if not files:
        return None
    hashes = {}
    for rel in sorted(dict.fromkeys(str(f) for f in files)):
        try:
            candidate = root_path / rel
            if _path_has_unsafe_link(candidate):
                return None
            fp = candidate.resolve()
            fp.relative_to(root_path.resolve())
            if not fp.is_file():
                return None
            with fp.open('rb') as fh:
                hashes[rel] = hashlib.file_digest(fh, 'sha256').hexdigest()
        except (OSError, RuntimeError, ValueError):
            return None
    return hashes


def _compute_shard_checkpoint_key(root_path: Path, files, file_line_ranges, spec_meta: dict, *, reference_records=()):
    hashes = _readonly_source_hashes(root_path, files)
    if hashes is None:
        return None
    canonical_spec = json.dumps(
        {'inputs': _readonly_input_digest(hashes, reference_records), 'line_ranges': file_line_ranges or {}, 'meta': spec_meta},
        ensure_ascii=False, sort_keys=True, separators=(',', ':'),
    )
    spec_sig = hashlib.sha256(canonical_spec.encode('utf-8')).hexdigest()
    return hashes, spec_sig


def _load_shard_checkpoint(ckpt_file: Path, expected_hashes: dict, expected_sig: str):
    if not ckpt_file.is_file() or _path_has_unsafe_link(ckpt_file):
        return None
    rec = _read_json_no_link(ckpt_file)
    if not isinstance(rec, dict):
        return None
    if rec.get('status') != 'ok' or rec.get('spec_sig') != expected_sig or rec.get('input_sha256') != expected_hashes:
        return None
    if not isinstance(rec.get('result'), dict):
        return None
    return rec


def _save_shard_checkpoint(ckpt_file: Path, record: dict) -> None:
    if _path_has_unsafe_link(ckpt_file.parent) or (os.path.lexists(ckpt_file) and _is_link(ckpt_file)):
        return
    try:
        ckpt_file.parent.mkdir(parents=True, exist_ok=True)
        if _path_has_unsafe_link(ckpt_file.parent):
            return
        _atomic_json(ckpt_file, record)
    except (OSError, HarnessError):
        return


def _expand_auto_micro_shards_for_plan(args, streams, backends):
    if getattr(args, 'allow_monolith', False) or getattr(args, 'allow_over_budget', False):
        return streams
    hd = _headless_tunables()
    micro_cap_tokens = _positive_int(hd.get('auto_micro_shard_tokens')) or 45000
    micro_cap_bytes = (_positive_int(hd.get('auto_micro_shard_kib')) or 140) * 1024
    micro_cap_lines = _positive_int(hd.get('auto_micro_shard_lines')) or 2500
    explicit_auto_shard = bool(getattr(args, 'auto_shard', False))
    min_backend_window = min(
        (
            max(
                _positive_int(m.get('max_context_window')) or _positive_int(m.get('context_window')) or 120000
                for m in (info.get('models') or [{'context_window': 120000}])
            )
            for pfx, info in (backends or {}).items()
            if info.get('available') and (pfx != 'agy' or resolve_caller(args.caller) != 'antigravity' or getattr(args, 'allow_nested_headless_agy', False))
        ),
        default=120000,
    )
    safety_ratio = float(hd.get('input_budget_safety_ratio', 0.9) or 0.9)
    approx_budget_ceil = int(min_backend_window * safety_ratio)
    expanded = []
    for idx_s, raw_st in enumerate(streams, 1):
        if not isinstance(raw_st, dict):
            expanded.append(raw_st)
            continue
        kind = str(raw_st.get('kind') or getattr(args, 'kind', 'review'))
        st_auto = explicit_auto_shard or bool(raw_st.get('auto_shard'))
        if (
            kind not in ('review', 'math')
            or raw_st.get('allow_monolith')
            or raw_st.get('allow_over_budget')
            or isinstance(raw_st.get('file_line_ranges'), dict) and raw_st.get('file_line_ranges')
            or 'execution_profile' in raw_st
        ):
            expanded.append(raw_st)
            continue
        try:
            tgt = Path(raw_st.get('target') or args.target).expanduser().resolve()
        except OSError:
            expanded.append(raw_st)
            continue
        if not tgt.exists():
            expanded.append(raw_st)
            continue
        raw_files = raw_st.get('files') if 'files' in raw_st else getattr(args, 'files', [])
        has_explicit_scope = tgt.is_file() or bool(raw_files)
        if not has_explicit_scope and not st_auto:
            expanded.append(raw_st)
            continue
        try:
            files_norm, _, _ = _input_envelope(args, tgt, raw_st)
        except HarnessError:
            expanded.append(raw_st)
            continue
        root_dir = tgt.parent if tgt.is_file() else tgt
        if not st_auto:
            # 未显式传 --auto-shard 时，仅对“未突破上下文窗口与安全输入总预算、但单流超 45k tokens 或含超大单文件”的巨石流自动微片化；
            # 超出窗口或总安全预算的流继续交 _check_plan_read_budget 触发显式预算阻断契约。
            est_cnt, est_tok = _target_metrics(root_dir, raw_st.get('subtask', ''), write_scope=files_norm or None)
            inline_cap = _inline_readonly_cap_bytes('codex')
            total_raw_b = 0
            for rel_f in (files_norm or ()):
                fp_chk = root_dir / rel_f
                if fp_chk.is_file() and not _is_link(fp_chk):
                    with contextlib.suppress(OSError):
                        total_raw_b += fp_chk.stat().st_size
            if est_tok > approx_budget_ceil or total_raw_b > inline_cap:
                expanded.append(raw_st)
                continue
        micro_shards = micro_shard_readonly_files(
            tgt if (tgt.is_file() and not files_norm) else root_dir,
            files_norm or None,
            max_shard_tokens=micro_cap_tokens,
            max_shard_inlined_bytes=micro_cap_bytes,
            max_single_file_lines=micro_cap_lines,
        )
        if len(micro_shards) <= 1:
            expanded.append(raw_st)
            continue
        base_sid = str(raw_st.get('stream_id') or f'S{idx_s}')
        base_subtask = str(raw_st.get('subtask') or getattr(args, 'workflow_goal', '') or '检查目标')
        total_parts = len(micro_shards)
        for m_sh in micro_shards:
            p_idx = m_sh['shard_index']
            sub_clone = {k: v for k, v in raw_st.items() if k not in ('auto_shard',)}
            sub_clone['stream_id'] = f'{base_sid}_p{p_idx}'
            sub_clone['micro_shard_parent'] = base_sid
            sub_clone['micro_shard_index'] = p_idx
            sub_clone['target'] = str(root_dir)
            sub_clone['files'] = list(m_sh['files'])
            if m_sh['file_line_ranges']:
                sub_clone['file_line_ranges'] = dict(m_sh['file_line_ranges'])
            range_desc = '、'.join(m_sh['headings'][:3]) if m_sh['headings'] else ', '.join(m_sh['files'][:3])
            sub_clone['subtask'] = f'[自动微片 {p_idx}/{total_parts}: {range_desc}] {base_subtask}'
            sub_clone['_auto_micro_shard'] = True
            expanded.append(sub_clone)
    return expanded


@_close_observer_on_error
def cmd_audit(args):
    options = _dispatch_options(args, 'review', execute=True)
    args.isolation = options['isolation']
    _begin_dispatch(args)
    target, root = _target(args)
    snap_patterns = _dispatch_snapshot_patterns(args, root)
    ref_files = _resolve_ref_files(args)
    caller = resolve_caller(args.caller)
    backends = _args_backends(args)
    if getattr(args, 'user_prompt', ''):
        args.focus = args.user_prompt + '\n' + args.focus
        if not (getattr(args, '_approved_ticket', None) and args.left and not args.left.strip().lower().startswith('role:')):
            user_engine = _prompt_engine_spec(backends, args.user_prompt)
            if user_engine:
                original = (args.left or 'role:review').strip().lower()
                slot = (original.split(':', 1)[1] if original.startswith('role:')
                        else _per_backend_role_target(*_engine_parts(original)))
                backend = _extract_prompt_backend_hint(args.user_prompt)
                args.left = (f'{backend}:@{slot}' if slot and backend and not _extract_prompt_model_hint(args.user_prompt)
                             else user_engine)
    raw_audit_iso = _normalize_isolation(getattr(args, 'isolation', ''), clean_room=bool(getattr(args, 'clean_room', False)))
    clean_room = options['clean_room']
    allow_nested = options['allow_nested_headless_agy']
    _check_requested_headless_backend(args.left, args.focus, caller, clean_room, allow_nested)
    if not args.single:
        _check_requested_headless_backend(args.right, args.focus if args.right else '',
                                          caller, clean_room, allow_nested)
    skipped = []
    records = collect_target_files(target, skipped)
    if raw_audit_iso == 'clean_room' and target.is_dir():
        filtered_records = []
        for rec in records:
            if Path(rec['rel_path']).name.upper() in _AGENT_INSTRUCTION_FILENAMES:
                skipped.append({'file': rec['rel_path'], 'reason': 'clean_room_excluded_agent_instruction'})
            else:
                filtered_records.append(rec)
        if records and not filtered_records:
            raise HarnessError(_CLEAN_ROOM_ONLY_INSTR_ERROR, skipped_files=skipped)
        records = filtered_records
    if not records:
        raise HarnessError('目标范围没有可审查文件', skipped_files=skipped)
    total_tokens = sum(item['tokens'] for item in records)
    def select(route_backends):
        return _audit_engines(route_backends, not args.single, args.left, args.right, args.dry_run, caller, args.focus,
                              ignore_cooldown=getattr(args, 'retry_quota', False), isolation=raw_audit_iso)

    try:
        engines = _select_headless_route(select, backends, caller, clean_room, allow_nested)
    except HarnessError as exc:
        if exc.status in ('same_client_headless_nested_blocked', 'clean_room_violation'):
            raise
        if (exc.status != 'quota_exhausted' or not getattr(args, 'fallback_on_quota', False)
                or getattr(args, '_approved_ticket', None)):
            return _dispatch_print(args, {'status': exc.status, 'error': str(exc), **exc.details})
        prefix = exc.details.get('quota_backend') or 'codex'
        fallback = _fallback_dispatch_engine(args, caller, prefix + ':default', backends, args.focus,
                                          clean_room=(raw_audit_iso == 'clean_room'), isolation=raw_audit_iso)
        if not fallback:
            return _dispatch_print(args, {'status': exc.status, 'error': str(exc), **exc.details})
        engines = (fallback, None)
        args._selection_fallback = _quota_fallback_record(prefix + ':default', fallback, exc.details)

    audit_engine_hint = (args.left or (engines[0] or '')) if args.single else ''
    eff_audit_user_prompt = '' if (getattr(args, '_approved_ticket', None) and args.tier != 'auto') else getattr(args, 'user_prompt', '')
    tier, tier_reason = _resolve_effective_tier(args.tier, 'audit', eff_audit_user_prompt, args.focus, audit_engine_hint,
                                                file_count=len(records), estimated_tokens=total_tokens)
    meta = {'caller': caller, 'handoff_to_caller': True, 'requested_tier': args.tier,
            'selected_tier': tier, 'tier_reason': tier_reason, 'target': str(root)}
    if getattr(args, '_selection_fallback', None):
        meta['quota_fallback'] = args._selection_fallback
    batch = _QuotaBatch(args.retry_quota)
    fallback_before = snapshot_files(root, ignore_patterns=snap_patterns) if getattr(args, 'fallback_on_quota', False) and not args.dry_run else None
    try:
        _prepare_execution(backends, engines, batch, dry_run=args.dry_run)
    except HarnessError as exc:
        q_backend = exc.details.get('quota_backend') or ''
        fb_engine = _fallback_dispatch_engine(args, caller, f'{q_backend}:default', backends, args.focus,
                                           clean_room=(raw_audit_iso == 'clean_room'), isolation=raw_audit_iso) if (
            exc.status == 'quota_exhausted' and q_backend and getattr(args, 'fallback_on_quota', False)
            and not getattr(args, '_approved_ticket', None)
            and _workspace_unchanged(fallback_before, root, ignore_patterns=snap_patterns)
        ) else None
        if not fb_engine:
            return _dispatch_print(args, {'status': exc.status, **meta, 'error': str(exc), 'requested_engines': list(engines), **exc.details})
        tripped_spec = next((e for e in engines if e and _engine_parts(e)[0] == q_backend), f'{q_backend}:default')
        kept = [e for e in engines if e and _engine_parts(e)[0] != q_backend]
        if kept and not args.single:
            kept_prefix = _engine_parts(kept[0])[0]
            alt_fb = _fallback_dispatch_engine(
                args, caller, f'{q_backend}:default', backends, args.focus,
                clean_room=(raw_audit_iso == 'clean_room'), isolation=raw_audit_iso,
                exclude_prefixes=(q_backend, kept_prefix),
            )
            if alt_fb:
                engines = (alt_fb, engines[1]) if (engines[0] and _engine_parts(engines[0])[0] == q_backend) else (engines[0], alt_fb)
                meta['quota_fallback'] = _quota_fallback_record(tripped_spec, alt_fb, exc.details)
            else:
                engines = (kept[0], None)
                meta['quota_fallback'] = _quota_fallback_record(tripped_spec, kept[0], exc.details)
        else:
            target_engine = kept[0] if kept else fb_engine
            meta['quota_fallback'] = _quota_fallback_record(tripped_spec, target_engine, exc.details)
            engines = (target_engine, None)
        try:
            _prepare_execution(backends, engines, batch, dry_run=args.dry_run)
            if not _workspace_unchanged(fallback_before, root, ignore_patterns=snap_patterns):
                raise HarnessError('回退预检后工作区发生变化或无法核对，已停止执行')
        except HarnessError as fb_exc:
            return _dispatch_print(args, {'status': fb_exc.status, **meta, 'error': str(fb_exc), 'requested_engines': list(engines), **fb_exc.details})
    profiles = {}
    for side, engine in zip(('left', 'right'), engines):
        if engine:
            prefix, _ = _engine_parts(engine)
            side_iso, _ = _effective_isolation(prefix, raw_audit_iso)
            _validate_isolation(prefix, side_iso, readonly=True)
            estimate = _audit_estimate([record['rel_path'] for record in records], total_tokens, args.focus,
                                       backends[prefix].get('windows_interop', False))
            profiles[side] = _planned_profile(args, backends, engine, tier, tier_reason, args.focus, 'audit', estimate['estimated_tokens'])
    if raw_audit_iso:
        meta['isolation'] = raw_audit_iso
    if ref_files:
        meta['ref_files'] = list(ref_files)
    for profile in profiles.values():
        _check_ticket_execution(args, profile, target, 'review')
    plan = select_audit_plan(total_tokens, records, backends, args.strategy, not args.single, args.left, args.right,
                             args.shard_tokens, args.dry_run, caller, focus=args.focus, profiles=profiles, engines=engines)
    if args.strategy in ('auto', 'sharded') and not getattr(args, 'allow_monolith', False):
        hd_aud = _headless_tunables()
        aud_micro_tok = min(
            int(args.shard_tokens or 120000),
            _positive_int(hd_aud.get('auto_micro_shard_tokens')) or 45000,
        )
        aud_micro_bytes = (_positive_int(hd_aud.get('auto_micro_shard_kib')) or 140) * 1024
        aud_micro_lines = _positive_int(hd_aud.get('auto_micro_shard_lines')) or 2500
        for side_k in ('left_units', 'right_units'):
            orig_units = plan.get(side_k) or []
            if not orig_units:
                continue
            rebuilt_units = []
            next_uid = 1
            for u_item in orig_units:
                sub_micro = micro_shard_readonly_files(
                    root, u_item['files'],
                    max_shard_tokens=aud_micro_tok,
                    max_shard_inlined_bytes=aud_micro_bytes,
                    max_single_file_lines=aud_micro_lines,
                ) if (getattr(args, 'auto_shard', False) or len(u_item['files']) == 1) else []
                if len(sub_micro) > 1:
                    for sm in sub_micro:
                        new_u = dict(u_item)
                        new_u['shard_id'] = next_uid
                        new_u['files'] = list(sm['files'])
                        new_u['tokens'] = sm['estimated_tokens']
                        if sm['file_line_ranges']:
                            new_u['file_line_ranges'] = dict(sm['file_line_ranges'])
                        rebuilt_units.append(new_u)
                        next_uid += 1
                else:
                    new_u = dict(u_item)
                    new_u['shard_id'] = next_uid
                    rebuilt_units.append(new_u)
                    next_uid += 1
            plan[side_k] = rebuilt_units
    use_compact_audit = _should_use_paper_compact_schema(
        args, target, [r['rel_path'] for r in records], True, 'audit',
    )
    audit_schema = PAPER_COMPACT_AUDIT_SCHEMA if use_compact_audit else AUDIT_JSON_SCHEMA
    if use_compact_audit:
        meta['compact_findings'] = True
        plan['compact_findings'] = True
    plan['skipped_files'].extend(skipped)
    plan.update(requested_tier=args.tier, selected_tier=tier, tier_reason=tier_reason)
    if args.dry_run:
        return _dispatch_print(args, {'status': 'ok', 'dry_run': True, 'plan': plan})
    for profile in profiles.values():
        _require_execution_profile(profile)
    base = _git_head(root)
    before = snapshot_files(root, ignore_patterns=snap_patterns)
    args._reconcile_target_root = root
    args._reconcile_baseline = capture_reconcile_baseline(root, ignore_patterns=snap_patterns, pre_snapshot=before)
    tasks = [(side, unit) for side in ('left', 'right') for unit in plan[side + '_units']]
    audit_obs = _make_run_observer(
        args,
        'audit',
        streams_meta=[
            {
                'stream_id': f'{side}-S{unit["shard_id"]}',
                'engine': profiles[side]['spec'],
                'model': profiles[side]['model'],
                'kind': 'audit',
                'readonly': True,
                'timeout': args.timeout,
                'stall_timeout_sec': getattr(args, 'stall_timeout', None),
            }
            for side, unit in tasks
        ],
        target_roots=(root,),
    )
    findings = {'left': [], 'right': []}
    errors, completed = [], []
    max_workers_cfg = _positive_int(_headless_tunables().get('audit_max_workers')) or 4
    parent_facade_id = _facade.current_facade_id()
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers_cfg, max(1, len(tasks)))) as pool:
        futures = {}
        for side, unit in tasks:
            profile = profiles[side]
            receipt = {'compact_findings': True} if use_compact_audit else {}
            sid_label = f'{side}-S{unit["shard_id"]}'
            extra_audit_kw = {'ref_files': ref_files} if ref_files else {}
            if unit.get('file_line_ranges'):
                extra_audit_kw['file_line_ranges'] = unit['file_line_ranges']
            if use_compact_audit:
                extra_audit_kw['schema'] = audit_schema
            obs_kw = {'observer': audit_obs, 'stream_id': sid_label}
            if getattr(args, 'stall_timeout', None) is not None:
                obs_kw['stall_timeout_sec'] = args.stall_timeout
            extra_audit_kw.update(_filter_obs_kwargs('invoke_readonly_engine', invoke_readonly_engine, obs_kw))
            unit_prompt = _build_audit_prompt(unit, args.focus)
            if use_compact_audit:
                unit_prompt += PAPER_COMPACT_PROMPT_DIRECTIVE
            future = pool.submit(_facade.run_in_facade_context, parent_facade_id,
                                 invoke_readonly_engine, profile['spec'], root, unit_prompt,
                                 backends, args.timeout, unit['files'], profile['cli_effort'], args.retry_quota,
                                 profile=profile, batch=batch, receipt=receipt,
                                 inline_readonly=getattr(args, 'inline_readonly', True), ephemeral=getattr(args, 'ephemeral', False),
                                 plan_dir=getattr(args, 'plan_dir', ''),
                                 isolation=raw_audit_iso, **extra_audit_kw)
            futures[future] = side, unit, receipt, sid_label
        for future in concurrent.futures.as_completed(futures):
            side, unit, receipt, sid_label = futures[future]
            profile = profiles[side]
            engine = plan[side + '_engine']
            common = {'side': side, 'engine': engine, 'model': profile['model'],
                      'reasoning_effort': profile['reasoning_effort'], 'shard_id': unit['shard_id'],
                      'planned_files': unit['files'], 'invocation': receipt}
            if unit.get('file_line_ranges'):
                common['file_line_ranges'] = unit['file_line_ranges']
            try:
                result = future.result()
                _validate_schema(result, audit_schema)
                planned = set(unit['files'])
                read = [_normalize_rel_file(path, root) for path in result['read_files']]
                read_paths = set(read)
                unread = [{**item, 'file': _normalize_rel_file(item['file'], root)} for item in result['unread_files']]
                unread_paths = {item['file'] for item in unread}
                if (read_paths | unread_paths) - planned or read_paths & unread_paths:
                    raise OutputParseError('读取覆盖回执与本分片文件范围不一致')
                if len(read_paths) != len(read) or len(unread_paths) != len(unread):
                    raise OutputParseError('读取覆盖回执包含重复路径')
                normalized = [{**item, 'file': _normalize_rel_file(item['file'], root)} for item in result['findings']]
                if {item['file'] for item in normalized} - planned:
                    raise OutputParseError('发现项引用了分片清单之外的文件')
                if any(item['file'] not in read_paths for item in normalized):
                    raise OutputParseError('发现项没有相应的自报已读文件')
                for missing in sorted(planned - read_paths - unread_paths):
                    unread.append({'file': missing, 'reason': 'backend_did_not_report_reading'})
                findings[side].extend(normalized)
                unit_status = 'partial' if unread else 'ok'
                completed.append({**common, 'read_files': read, 'unread_files': unread,
                                  'status': unit_status,
                                  'reading_coverage_verified': False, 'summary': result['summary']})
                audit_obs.mark_stream_finished(sid_label, unit_status)
                emit_event('audit_unit_completed', engine=engine, shard_id=unit['shard_id'])
            except Exception as exc:
                err_st = getattr(exc, 'status', 'failed')
                errors.append({**common, 'status': err_st,
                               'error': str(exc), **getattr(exc, 'details', {})})
                audit_obs.mark_stream_finished(
                    sid_label, err_st,
                    stalled=bool(receipt.get('stalled') or getattr(exc, 'details', {}).get('timeout_kind') == 'stall_no_progress'),
                )
    scope = _safe_changes_report(before, root, [], True, ignore_patterns=snap_patterns)
    for item in (*completed, *errors):
        inv = item.get('invocation')
        if isinstance(inv, dict):
            staged_scope = inv.pop('staged_scope', None)
            if isinstance(staged_scope, dict):
                scope = _merge_staged_scope_report(scope, staged_scope)
    quota_err = next((err for err in errors if err.get('status') == 'quota_exhausted'), None)
    if scope['scope_violations']:
        status = 'scope_violation'
    elif _CANCELLED.is_set():
        status = 'cancelled'
    elif not tasks:
        status = 'partial'
    elif not completed:
        statuses = {error['status'] for error in errors}
        status = 'quota_exhausted' if 'quota_exhausted' in statuses else (next(iter(statuses)) if len(statuses) == 1 else 'failed')
    elif not scope.get('scope_verified', True):
        status = 'failed'
    else:
        status = 'partial' if errors or plan['skipped_files'] or any(unit['unread_files'] for unit in completed) else 'ok'
    scope_error = {}
    if not scope['scope_verified']:
        if status not in ('quota_exhausted', 'cancelled', 'scope_violation'):
            status = 'failed'
        scope_error['error'] = scope['scope_error']
    quota_meta = {k: quota_err[k] for k in ('quota_backend', 'quota_execution_side', 'quota_cooldown',
                                          'quota_fuse_triggered', 'user_confirmation_required', 'user_choices')
                  if quota_err and k in quota_err}
    completed.sort(key=lambda unit: (unit['side'], unit['shard_id']))
    errors.sort(key=lambda unit: (unit['side'], unit['shard_id']))
    merged = merge_blind_findings(findings['left'], findings['right'], plan['left_engine'], plan['right_engine'], root)
    side_delivered = {'left': set(), 'right': set()}
    has_delivery_telemetry = False
    for unit in completed:
        ca = (unit.get('invocation') or {}).get('citation_audit')
        if isinstance(ca, dict) and (ca.get('inlined_files') or ca.get('actual_files_read')):
            has_delivery_telemetry = True
            side_delivered[unit['side']].update(
                _normalize_reconcile_paths(list(ca.get('inlined_files') or []) + list(ca.get('actual_files_read') or []), root)
            )
    all_audit_files = sorted({f for u in (*completed, *errors) for f in (u.get('planned_files') or [])})
    dual_delivered = sorted(side_delivered['left'] & side_delivered['right'])
    single_side = sorted(side_delivered['left'] ^ side_delivered['right'])
    shared_blind = (
        sorted(set(all_audit_files) - (side_delivered['left'] | side_delivered['right']))
        if (has_delivery_telemetry or (not completed and bool(errors)))
        else []
    )
    divergent_cnt = sum(1 for item in merged['consensus_findings'] if item.get('severity_divergent'))
    cross_coverage = {
        'delivery_telemetry_present': has_delivery_telemetry,
        'planned_files_count': len(all_audit_files),
        'dual_delivered_count': len(dual_delivered),
        'single_side_delivered_count': len(single_side),
        'shared_blind_spots': shared_blind,
        'failed_units_count': len(errors),
        'divergent_findings_count': divergent_cnt,
        'summary_line': (
            f"双端实证 {len(dual_delivered)}/{len(all_audit_files)} 份，单端 {len(single_side)} 份，"
            f"失败单元 {len(errors)} 个，双端严重度分歧 {divergent_cnt} 处"
            if has_delivery_telemetry else
            f"计划 {len(all_audit_files)} 份（无底层交付遥测，失败单元 {len(errors)} 个，双端严重度分歧 {divergent_cnt} 处）"
        ),
    }
    return _dispatch_print(args, {'status': status, **meta, 'plan': plan, 'base_commit': base,
                   'completed_units': completed, 'completed_count': sum(unit['status'] == 'ok' for unit in completed),
                   'received_count': len(completed), 'total_units': len(tasks), 'errors': errors,
                   'reading_coverage_verified': False, 'cross_client_coverage': cross_coverage,
                   'consensus_count': len(merged['consensus_findings']), 'single_source_count': len(merged['single_source_findings']),
                   **merged, **scope, **scope_error, **quota_meta,
                   'verification_notice': '当前总控需核实原始文件与证据后采纳发现。'})


@_close_observer_on_error
def cmd_gate(args):
    options = _dispatch_options(args, 'gate', execute=True)
    _begin_dispatch(args)
    if not str(args.verify_cmd).strip():
        raise HarnessError('--verify-cmd 不能为空白命令')
    requested_target, root = _target(args)
    snap_patterns = _dispatch_snapshot_patterns(args, root)
    ref_files = _resolve_ref_files(args, target_dir=root)
    text = _task_text(args)
    backends = _args_backends(args)
    caller = resolve_caller(args.caller)
    try:
        engine = _choose_dispatch_engine(args, backends, caller, args.worker, text)
    except HarnessError as exc:
        if exc.status in ('same_client_headless_nested_blocked', 'clean_room_violation'):
            raise
        return _dispatch_print(args, {'status': exc.status, 'error': str(exc), **exc.details})
    gate_prefix, _ = _engine_parts(engine)
    gate_iso, _ = _effective_isolation(gate_prefix, getattr(args, 'isolation', ''))
    _validate_isolation(gate_prefix, gate_iso, readonly=False)
    scopes = _scope_patterns(args.write_scope)
    _, negative, _ = _input_envelope(args, requested_target)
    if requested_target.is_file() and not scopes:
        scopes = [requested_target.relative_to(root).as_posix()]
    if args.dry_run:
        _protect_verification_inputs(args.verify_cmd, root, scopes)
    file_count, est_tokens = _target_metrics(requested_target, text)
    tier, tier_reason = select_task_tier(args.tier, 'gate', text, file_count, est_tokens, engine=args.worker or engine)
    batch = _QuotaBatch(args.retry_quota)
    meta = {'caller': caller, 'handoff_to_caller': True, 'engine': engine, 'worker_engine': engine,
            'requested_tier': args.tier, 'selected_tier': tier, 'tier_reason': tier_reason,
            'target': str(root), 'requested_target': str(requested_target), 'verification_executed': False,
            'isolation': gate_iso}
    if ref_files:
        meta['ref_files'] = list(ref_files)
    snap_ignored = _snapshot_ignore_dirs_for(scopes, include_build=True)
    fallback_before = (
        snapshot_files(root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns)
        if getattr(args, 'fallback_on_quota', False) and not args.dry_run else None
    )
    try:
        policy = _enforce_human_locks(engine, writable=True)
        _prepare_execution(backends, (engine,), batch, dry_run=args.dry_run)
    except HarnessError as exc:
        fb_engine = _fallback_dispatch_engine(args, caller, engine, backends, text, isolation=getattr(args, 'isolation', '')) if (
            exc.status == 'quota_exhausted' and getattr(args, 'fallback_on_quota', False)
            and not getattr(args, '_approved_ticket', None)
            and _workspace_unchanged(fallback_before, root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns)
        ) else None
        if not fb_engine:
            return _dispatch_print(args, {'status': exc.status, **meta, 'error': str(exc), **exc.details})
        meta['quota_fallback'] = _quota_fallback_record(engine, fb_engine, exc.details)
        engine = fb_engine
        fb_prefix, _ = _engine_parts(engine)
        fb_iso, _ = _effective_isolation(fb_prefix, getattr(args, 'isolation', ''))
        meta.update(engine=engine, worker_engine=engine, isolation=fb_iso)
        try:
            policy = _enforce_human_locks(engine, writable=True)
            _prepare_execution(backends, (engine,), batch, dry_run=args.dry_run)
            if not _workspace_unchanged(fallback_before, root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns):
                raise HarnessError('回退预检后工作区发生变化或无法核对，已停止执行')
        except HarnessError as fb_exc:
            return _dispatch_print(args, {'status': fb_exc.status, **meta, 'error': str(fb_exc), **fb_exc.details})
    profile = _planned_profile(args, backends, engine, tier, tier_reason, text, 'gate', est_tokens)
    _check_ticket_execution(args, profile, requested_target, 'gate', text, write_scope=scopes, verify_cmd=args.verify_cmd)
    prefix, _ = _engine_parts(engine)
    worktree_choice = worktree.should_use_isolated_worktree(
        root, readonly=False, dry_run=args.dry_run, interop=bool(backends.get(prefix, {}).get('windows_interop')),
        worktree_mode=options['worktree'],
    )
    if worktree_choice[0] or options['worktree'] == 'isolated':
        _check_verify_cmd_portability(args.verify_cmd, root)
        if getattr(args, 'smoke_cmd', ''):
            _check_verify_cmd_portability(args.smoke_cmd, root)
    if args.dry_run:
        return _dispatch_print(args, {'status': 'ok', 'dry_run': True, **meta, **_profile_payload(profile),
                       'quota_cooldown': backends.get(prefix, {}).get('quota_cooldown'),
                       'work_dir': str(root), 'verify_cmd': args.verify_cmd, 'write_scope': scopes,
                       'max_rounds': min(args.max_rounds, getattr(args, '_ticket_round_limit', args.max_rounds),
                                         (policy or {}).get('max_rounds') or args.max_rounds)})
    _require_execution_profile(profile)
    base = _git_head(root)
    args._reconcile_target_root = root
    args._reconcile_baseline = capture_reconcile_baseline(
        root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns,
        pre_snapshot=fallback_before, capture_snapshot=False,
    )
    gate_obs = _make_run_observer(
        args,
        'gate',
        streams_meta=[{
            'stream_id': 'S1',
            'engine': profile['spec'],
            'model': profile['model'],
            'kind': 'gate',
            'readonly': False,
            'timeout': args.timeout,
            'stall_timeout_sec': getattr(args, 'stall_timeout', None),
        }],
        target_roots=(root,),
    )
    try:
        result = _run_gate_with_fallback(
            args, root, requested_target, text, caller, engine, backends,
            scopes, profile, 'gate', est_tokens, batch, meta, fallback_before,
            worktree_choice=worktree_choice, negative_scope_files=negative or None,
            ignore_dirs=snap_ignored, ignore_patterns=snap_patterns, ref_files=ref_files or None,
            observer=gate_obs, stream_id='S1',
        )
    except HarnessError as exc:
        gate_obs.mark_stream_finished('S1', exc.status, stalled=exc.details.get('timeout_kind') == 'stall_no_progress')
        return _dispatch_print(args, {'status': exc.status, **meta, 'base_commit': base, 'error': str(exc), **exc.details})
    gate_obs.mark_stream_finished(
        'S1', result.get('status', 'failed'), stalled=result.get('timeout_kind') == 'stall_no_progress',
    )
    return _dispatch_print(args, {**meta, **result, 'base_commit': base})


@_close_observer_on_error
def cmd_task(args):
    options = _dispatch_options(args, args.kind, execute=True)
    args.isolation = options['isolation']
    _begin_dispatch(args)
    if args.kind == 'code' and args.verify_cmd is not None and not str(args.verify_cmd).strip():
        raise HarnessError('--verify-cmd 不能为空白命令')
    requested_target, root = _target(args)
    snap_patterns = _dispatch_snapshot_patterns(args, root)
    text = _task_text(args)
    files, negative, contract = _input_envelope(args, requested_target)
    ref_files = _resolve_ref_files(args)
    args._stage_files = files or None
    boundary = _input_contract(files, negative, contract)
    caller = resolve_caller(args.caller)
    backends = _args_backends(args)
    try:
        engine = _choose_dispatch_engine(args, backends, caller, args.engine, text)
    except HarnessError as exc:
        if exc.status in ('same_client_headless_nested_blocked', 'clean_room_violation'):
            raise
        return _dispatch_print(args, {'status': exc.status, 'error': str(exc), **exc.details})
    scopes = _scope_patterns(args.write_scope)
    readonly = args.kind != 'code'
    if readonly and (scopes or args.verify_cmd):
        raise HarnessError('只读任务不可声明写入范围或验收命令')
    task_prefix, _ = _engine_parts(engine)
    raw_iso_arg = getattr(args, 'isolation', '')
    task_iso, task_iso_explicit = _effective_isolation(task_prefix, raw_iso_arg, clean_room=bool(getattr(args, 'clean_room', False)))
    clean_room = task_iso == 'clean_room'
    _validate_isolation(task_prefix, task_iso, readonly)
    if clean_room and requested_target.is_dir() and not files:
        raw_dir_records = collect_target_files(requested_target)
        if raw_dir_records and all(Path(r['rel_path']).name.upper() in _AGENT_INSTRUCTION_FILENAMES for r in raw_dir_records):
            raise HarnessError(_CLEAN_ROOM_ONLY_INSTR_ERROR)
    rel_single_file = requested_target.relative_to(root).as_posix() if requested_target.is_file() else None
    if not readonly and rel_single_file and not scopes:
        scopes = [rel_single_file]
    if args.dry_run and not readonly and args.verify_cmd:
        _protect_verification_inputs(args.verify_cmd, root, scopes)
    base = _git_head(root)
    if args.base_commit:
        expected = _local_command(['git', '-C', str(root), 'rev-parse', args.base_commit + '^{commit}'])
        if base != expected:
            raise HarnessError('当前 HEAD 与 --base-commit 不一致')
    file_count, est_tokens = _target_metrics(root if files else requested_target, text + boundary, write_scope=files)
    tier, tier_reason = select_task_tier(args.tier, args.kind, text, file_count, est_tokens, engine=args.engine or engine)
    batch = _QuotaBatch(args.retry_quota)
    payload = {'kind': args.kind, 'caller': caller, 'handoff_to_caller': True, 'engine': engine,
               'requested_tier': args.tier, 'selected_tier': tier, 'tier_reason': tier_reason,
               'target': str(root), 'requested_target': str(requested_target), 'base_commit': base,
               'readonly': readonly, 'write_scope': scopes, 'isolation': task_iso}
    if not readonly:
        payload['verification_executed'] = False
    snap_ignored = None if readonly else _snapshot_ignore_dirs_for(scopes, include_build=bool(args.verify_cmd))
    fallback_before = (
        snapshot_files(root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns)
        if getattr(args, 'fallback_on_quota', False) and not args.dry_run else None
    )
    try:
        _enforce_human_locks(engine, writable=not readonly)
        _prepare_execution(backends, (engine,), batch, dry_run=args.dry_run)
    except HarnessError as exc:
        fb_engine = _fallback_dispatch_engine(args, caller, engine, backends, text, clean_room=clean_room,
                                           isolation=task_iso if task_iso_explicit else '') if (
            exc.status == 'quota_exhausted' and getattr(args, 'fallback_on_quota', False)
            and not getattr(args, '_approved_ticket', None)
            and _workspace_unchanged(fallback_before, root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns)
        ) else None
        if not fb_engine:
            return _dispatch_print(args, {'status': exc.status, **payload, 'result': {}, 'changed_files': [], 'scope_violations': [],
                           'error': str(exc), **exc.details})
        payload['quota_fallback'] = _quota_fallback_record(engine, fb_engine, exc.details)
        engine = fb_engine
        fb_prefix, _ = _engine_parts(engine)
        fb_iso, _ = _effective_isolation(fb_prefix, raw_iso_arg, clean_room=clean_room)
        payload.update(engine=engine, isolation=fb_iso)
        try:
            _enforce_human_locks(engine, writable=not readonly)
            _prepare_execution(backends, (engine,), batch, dry_run=args.dry_run)
            if not _workspace_unchanged(fallback_before, root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns):
                raise HarnessError('回退预检后工作区发生变化或无法核对，已停止执行')
        except HarnessError as fb_exc:
            return _dispatch_print(args, {'status': fb_exc.status, **payload, 'result': {}, 'changed_files': [], 'scope_violations': [],
                           'error': str(fb_exc), **fb_exc.details})
    profile = _planned_profile(args, backends, engine, tier, tier_reason, text, args.kind, est_tokens)
    _check_ticket_execution(args, profile, requested_target, args.kind, text, write_scope=scopes, verify_cmd=args.verify_cmd)
    prefix, _ = _engine_parts(engine)
    worktree_choice = worktree.should_use_isolated_worktree(
        root, readonly=readonly, dry_run=args.dry_run, interop=bool(backends.get(prefix, {}).get('windows_interop')),
        worktree_mode=options['worktree'],
    )
    use_iso_wt, wt_reason = worktree_choice
    if not readonly and args.verify_cmd and (use_iso_wt or options['worktree'] == 'isolated'):
        _check_verify_cmd_portability(args.verify_cmd, root)
    payload.update(_profile_payload(profile))
    if args.dry_run:
        return _dispatch_print(args, {'status': 'ok', 'dry_run': True, 'quota_cooldown': backends.get(prefix, {}).get('quota_cooldown'), **payload})
    _require_execution_profile(profile)
    if files:
        payload['planned_files'] = list(files)
    if ref_files:
        payload['ref_files'] = list(ref_files)
    args._reconcile_target_root = root
    if args.kind == 'code' and args.verify_cmd:
        args._reconcile_baseline = capture_reconcile_baseline(
            root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns,
            pre_snapshot=fallback_before, capture_snapshot=False,
        )
        task_gate_obs = _make_run_observer(
            args,
            'task',
            streams_meta=[{
                'stream_id': 'S1',
                'engine': profile['spec'],
                'model': profile['model'],
                'kind': 'code',
                'readonly': False,
                'timeout': args.timeout,
                'stall_timeout_sec': getattr(args, 'stall_timeout', None),
            }],
            target_roots=(root,),
        )
        try:
            result = _run_gate_with_fallback(
                args, root, requested_target, text + boundary, caller, engine, backends,
                scopes, profile, args.kind, est_tokens, batch, payload, fallback_before,
                worktree_choice=worktree_choice,
                ignore_dirs=snap_ignored, ignore_patterns=snap_patterns, ref_files=ref_files or None,
                negative_scope_files=negative or None, observer=task_gate_obs, stream_id='S1',
            )
        except HarnessError as exc:
            task_gate_obs.mark_stream_finished('S1', exc.status, stalled=exc.details.get('timeout_kind') == 'stall_no_progress')
            return _dispatch_print(args, {'status': exc.status, **payload, 'result': {}, 'changed_files': [],
                           'scope_violations': [], 'error': str(exc), **exc.details})
        task_gate_obs.mark_stream_finished(
            'S1', result.get('status', 'failed'), stalled=result.get('timeout_kind') == 'stall_no_progress',
        )
        return _dispatch_print(args, {**payload, **result})
    if not readonly:
        payload['verification_notice'] = '未提供 --verify-cmd，本次代码修改未经宿主机命令实测验证，请总控运行验证后再验收。'
    before = snapshot_files(root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns)
    args._reconcile_baseline = capture_reconcile_baseline(
        root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns, pre_snapshot=before,
    )
    extra_ref_kw = {'ref_files': ref_files} if ref_files else {}
    task_obs = _make_run_observer(
        args,
        'task',
        streams_meta=[{
            'stream_id': 'S1',
            'engine': profile['spec'],
            'model': profile['model'],
            'kind': args.kind,
            'readonly': readonly,
            'timeout': args.timeout,
            'stall_timeout_sec': getattr(args, 'stall_timeout', None),
        }],
        target_roots=(root,),
    )

    use_compact_task = _should_use_paper_compact_schema(
        args, requested_target, args._stage_files, readonly, args.kind,
    )
    task_schema = PAPER_COMPACT_TASK_SCHEMA if use_compact_task else TASK_JSON_SCHEMA
    if use_compact_task:
        payload['compact_findings'] = True

    def _run_task_body(exec_root, exec_target, snap_before, *, wt_env=None, logical_root=None):
        nonlocal engine, prefix
        prompt = _task_prompt(args.kind, caller, exec_target, readonly, scopes, text, boundary)
        if use_compact_task:
            prompt += PAPER_COMPACT_PROMPT_DIRECTIVE
        res_obj, err_obj, st_val, inv_obj = {}, {}, 'ok', ({'compact_findings': True} if use_compact_task else {})
        call_extra_kw = dict(extra_ref_kw)
        block_contract = _block_contract(text, logical_root or exec_root, scopes, readonly, negative)
        if block_contract:
            call_extra_kw['block_contract'] = block_contract
        if wt_env is not None:
            call_extra_kw['extra_env'] = wt_env
        if logical_root is not None:
            call_extra_kw['logical_target_dir'] = logical_root
        if not readonly:
            call_extra_kw['soft_timeout_wrapup'] = False
        obs_kw = {'observer': task_obs, 'stream_id': 'S1'}
        if getattr(args, 'stall_timeout', None) is not None:
            obs_kw['stall_timeout_sec'] = args.stall_timeout
        call_extra_kw.update(_filter_obs_kwargs('invoke_engine', invoke_engine, obs_kw))
        try:
            try:
                res_obj = invoke_engine(profile['spec'], exec_root, prompt, backends, task_schema,
                                        readonly, args.timeout, 'readonly-collaborator', args._stage_files, profile['cli_effort'], args.retry_quota,
                                        profile=profile, batch=batch, receipt=inv_obj, clean_room=clean_room,
                                        isolation=task_iso if task_iso_explicit else '',
                                        inline_readonly=getattr(args, 'inline_readonly', True), ephemeral=getattr(args, 'ephemeral', False),
                                        plan_dir=getattr(args, 'plan_dir', ''), write_scope=scopes, caller=caller,
                                        **call_extra_kw)
                if use_compact_task:
                    inv_obj['compact_findings'] = True
            except HarnessError as exc:
                fb_engine = _fallback_dispatch_engine(args, caller, engine, backends, text, clean_room=clean_room,
                                                   isolation=task_iso if task_iso_explicit else '') if (
                    getattr(exc, 'status', None) == 'quota_exhausted'
                    and getattr(args, 'fallback_on_quota', False)
                    and not getattr(args, '_approved_ticket', None)
                    and 'quota_fallback' not in payload
                    and _quota_can_replay(exc.details, inv_obj)
                    and _workspace_unchanged(snap_before, exec_root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns)
                    and (use_iso_wt or _workspace_unchanged(fallback_before, root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns))
                ) else None
                if not fb_engine or (clean_room and fb_engine.startswith('agy')):
                    raise
                payload['quota_fallback'] = _quota_fallback_record(engine, fb_engine, exc.details)
                _enforce_human_locks(fb_engine, writable=not readonly)
                _prepare_execution(backends, (fb_engine,), batch, dry_run=False)
                if not _workspace_unchanged(snap_before, exec_root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns):
                    payload.pop('quota_fallback')
                    raise
                fb_profile = _planned_profile(args, backends, fb_engine, tier, tier_reason, text, args.kind, est_tokens)
                _require_execution_profile(fb_profile)
                engine = fb_engine
                prefix, _ = _engine_parts(engine)
                fb_iso, _ = _effective_isolation(prefix, raw_iso_arg, clean_room=clean_room)
                payload['engine'] = engine
                payload['isolation'] = fb_iso
                payload.update(_profile_payload(fb_profile))
                inv_obj = {'compact_findings': True} if use_compact_task else {}
                res_obj = invoke_engine(fb_profile['spec'], exec_root, prompt, backends, task_schema,
                                        readonly, args.timeout, 'readonly-collaborator', args._stage_files, fb_profile['cli_effort'], args.retry_quota,
                                        profile=fb_profile, batch=batch, receipt=inv_obj, clean_room=clean_room,
                                        isolation=task_iso if task_iso_explicit else '',
                                        inline_readonly=getattr(args, 'inline_readonly', True), ephemeral=getattr(args, 'ephemeral', False),
                                        plan_dir=getattr(args, 'plan_dir', ''), write_scope=scopes, caller=caller,
                                        **call_extra_kw)
                if use_compact_task:
                    inv_obj['compact_findings'] = True
        except Exception as exc:
            st_val = getattr(exc, 'status', 'failed')
            err_obj = {'error': str(exc), **getattr(exc, 'details', {})}
        return res_obj, err_obj, st_val, inv_obj

    status = 'failed'
    result, error, invocation, scope = {}, {}, {}, {'changed_files': [], 'scope_violations': [], 'scope_verified': True}
    try:
        if use_iso_wt:
            with worktree.create_isolated_worktree(
                root, mode=wt_reason, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns, scopes=scopes,
            ) as wt:
                iso_target = (wt.iso_root / requested_target.relative_to(root)) if requested_target.is_file() else wt.iso_root
                result, error, status, invocation = _run_task_body(
                    wt.iso_root, iso_target, wt.iso_before_snap, wt_env=wt.tool_env, logical_root=root,
                )
                if isinstance(invocation, dict):
                    invocation['target_dir'] = str(root)
                    invocation.setdefault('worktree_exec_dir', str(wt.iso_root))
                scope = _safe_changes_report(
                    wt.iso_before_snap, wt.iso_root, scopes, readonly, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns
                )
                payload['isolated_worktree'] = True
                payload['isolated_worktree_mode'] = wt.mode
                payload['quota_status'] = backends.get(prefix, {}).get('quota_status', payload['quota_status'])
                if not scope.get('scope_verified', True) and status in ('ok', 'blocked'):
                    status = 'failed'
                    error.setdefault('error', scope.get('scope_error') or '工作区快照核对失败')
                elif scope['scope_violations']:
                    status = 'scope_violation'
                if status == 'ok' and scope.get('scope_verified') and not scope.get('scope_violations'):
                    try:
                        commit_res = worktree.commit_isolated_changes(wt, scopes, engine=engine)
                    except HarnessError as exc:
                        status = exc.status
                        error = {'error': str(exc), **exc.details}
                        iso_changes = list(scope.get('changed_files') or ())
                        if iso_changes:
                            payload['uncommitted_worktree_changes'] = sorted(dict.fromkeys(iso_changes))
                        payload['isolated_worktree_committed'] = False
                        scope = dict(scope)
                        rb_failed = (
                            exc.details.get('rollback_ok') is False
                            or bool(exc.details.get('rollback_errors'))
                            or exc.details.get('host_changes_unverified') is True
                        )
                        if rb_failed:
                            payload['host_changes_unverified'] = True
                            if isinstance(exc.details.get('host_residual_changes'), (list, tuple, set)):
                                sorted_residual = sorted(
                                    dict.fromkeys(str(p) for p in exc.details['host_residual_changes'])
                                )
                                payload['host_residual_changes'] = sorted_residual
                                error['host_residual_changes'] = list(sorted_residual)
                            scope['scope_verified'] = False
                            scope['scope_check'] = 'rollback_failed_unverified'
                            scope['changed_files'] = None
                        else:
                            scope['changed_files'] = []
                    else:
                        if commit_res.get('committed'):
                            committed_files = list(commit_res.get('committed_files', []))
                            payload['isolated_worktree_committed'] = True
                            payload['committed_files'] = committed_files
                            scope = dict(commit_res.get('scope_report', scope))
                            scope['changed_files'] = list(committed_files)
                        else:
                            scope = dict(commit_res.get('scope_report', scope))
                            iso_changes = list(scope.get('changed_files') or ())
                            if iso_changes:
                                payload['uncommitted_worktree_changes'] = sorted(dict.fromkeys(iso_changes))
                            payload['isolated_worktree_committed'] = False
                            scope['changed_files'] = []
                            status = 'scope_violation' if scope.get('scope_violations') else 'failed'
                else:
                    iso_changes = list(scope.get('changed_files') or ())
                    if iso_changes:
                        payload['uncommitted_worktree_changes'] = sorted(dict.fromkeys(iso_changes))
                    payload['isolated_worktree_committed'] = False
                    scope = dict(scope)
                    scope['changed_files'] = []
        else:
            result, error, status, invocation = _run_task_body(root, requested_target, before)
            staged_declared = bool(readonly and invocation.get('staged_readonly_workspace'))
            staged_scope = (
                invocation.pop('staged_scope', None)
                if (readonly and (staged_declared or isinstance(invocation.get('staged_scope'), dict)))
                else None
            )
            staged_missing = staged_declared and not isinstance(staged_scope, dict)
            staged_violations = list(staged_scope.get('scope_violations') or ()) if isinstance(staged_scope, dict) else []
            staged_ok = (
                False if staged_missing
                else ((staged_scope.get('scope_verified', False) is True) if isinstance(staged_scope, dict) else True)
            )
            # 始终核对宿主仓快照并与 staged_scope 合并，与 batch/audit/followup 保持一致（不再跳过宿主扫描）。
            scope = _safe_changes_report(
                before, root, scopes, readonly, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns
            )
            if isinstance(staged_scope, dict):
                scope = _merge_staged_scope_report(scope, staged_scope)
            elif staged_missing:
                scope = dict(scope)
                scope['scope_verified'] = False
                scope['scope_check'] = 'staged_scope_missing'
                scope.setdefault('scope_error', '已声明暂存只读工作区但缺少 staged_scope 核验报告')
            if staged_scope and error.get('timeout_salvage'):
                error['timeout_salvage']['changed_files_on_disk'] = _safe_changes_report(before, root, scopes, readonly,
                                                                                      ignore_patterns=snap_patterns)['changed_files']
            # B10-2: 仅当 OS 级只读沙箱已强制启用且暂存区核验无越界时，主目录磁盘并发漂移不误判 scope_violation。
            if (
                readonly
                and invocation.get('os_readonly_enforced') is True
                and scope.get('scope_verified') is True
                and staged_ok
                and not staged_violations
                and scope.get('scope_violations')
            ):
                drift_paths = list(scope['scope_violations'])
                payload['concurrent_unattributed_changes'] = drift_paths
                payload['external_concurrent_changes'] = drift_paths
                payload['concurrent_drift_notice'] = (
                    'OS 级只读沙箱已强制启用且暂存核验无越界，检测到外部并发写入导致的无关变更，已豁免误判 scope_violation。'
                )
                scope['scope_violations'] = []
                scope['changed_files'] = []
                scope['scope_check'] = 'external_concurrent_drift'
            payload['quota_status'] = backends.get(prefix, {}).get('quota_status', payload['quota_status'])
            if not scope.get('scope_verified', True) and status in ('ok', 'blocked'):
                status = 'failed'
                error.setdefault('error', scope.get('scope_error') or '工作区快照核对失败')
            elif scope['scope_violations']:
                status = 'scope_violation'
        if args.kind == 'polish' and status == 'ok' and isinstance(result, dict) and isinstance(result.get('content'), str):
            payload['grounding_audit'] = _compute_polish_grounding_audit(requested_target, result['content'], text)
        if args.kind == 'code' and status == 'ok' and scope.get('scope_verified') and not scope.get('changed_files'):
            payload['no_files_changed'] = True
            payload['no_files_changed_notice'] = '可写编码任务退出码为 0 但磁盘零改动，请核查是否因门禁或前置条件停手。'
    finally:
        task_obs.mark_stream_finished(
            'S1', status,
            stalled=bool(invocation.get('stalled') or error.get('timeout_kind') == 'stall_no_progress'),
        )
    if status != 'blocked' and error.pop('blockage', None) is not None:
        error['error'] = scope.get('scope_error') or '工作区写入范围核验未通过'
    return _dispatch_print(args, {'status': status, **payload, 'invocation': invocation, 'result': result, **error, **scope})


def _compute_polish_grounding_audit(requested_target, polished_content, extra_text=''):
    orig_doc = _optional_text(requested_target) if requested_target.is_file() else ''
    anchor_root = _infer_project_anchor_root(requested_target)
    if requested_target.is_file():
        rel_label = (
            requested_target.relative_to(anchor_root).as_posix()
            if requested_target.is_relative_to(anchor_root) else requested_target.name
        )
        exclude_set = {rel_label} if requested_target.is_relative_to(anchor_root) else set()
    else:
        rel_label = requested_target.name
        exclude_set = set()
    anchor = _build_grounding_anchor(anchor_root, exclude_set, extra_allowed_text=extra_text)
    is_upstream_repo = detect_workspace_mode(anchor_root)['is_upstream_config_repo']
    drift_hits = _audit_single_doc_text(
        rel_label, polished_content, anchor, baseline_text=orig_doc, is_upstream_repo=is_upstream_repo,
    )
    return {
        'ok': not drift_hits,
        'finding_count': len(drift_hits),
        'findings': drift_hits,
    }


def _infer_caller_from_script_path():
    """在未显式传入 caller 且未检测到宿主环境变量时，依据脚本安装根目录识别当前客户端。"""
    try:
        parts = {p.lower() for p in Path(__file__).resolve().parts}
    except OSError:
        return ''
    if '.codex' in parts:
        return 'codex'
    if '.claude' in parts:
        return 'claude'
    if '.dsh' in parts:
        return 'dsh'
    if '.gemini' in parts:
        return 'antigravity'
    return ''


def resolve_dispatch_plan_dir(state_dir=None, caller=None):
    if state_dir:
        raw = Path(state_dir).expanduser()
    elif os.environ.get('CAE_PLAN_STATE_DIR'):
        raw = Path(os.environ['CAE_PLAN_STATE_DIR']).expanduser()
    elif os.environ.get('USER_GUARD_STATE_DIR'):
        raw = Path(os.environ['USER_GUARD_STATE_DIR']).expanduser() / 'dispatch_plans'
    elif os.environ.get('PLUGIN_DATA'):
        raw = Path(os.environ['PLUGIN_DATA']).expanduser() / 'state' / 'dispatch_plans'
    else:
        caller_key = resolve_caller(caller or 'auto')
        if caller_key == 'caller':
            caller_key = _infer_caller_from_script_path() or 'caller'
        if caller_key == 'codex':
            raw = (Path(_codex_home(None)[0]) / 'hooks' / 'state' / 'dispatch_plans').expanduser()
        elif caller_key == 'claude':
            raw = (Path(_claude_home(None)[0]) / 'hooks' / 'state' / 'dispatch_plans').expanduser()
        elif caller_key == 'dsh':
            raw = (Path(_dsh_home(None)[0]) / 'state' / 'dispatch_plans').expanduser()
        elif caller_key == 'antigravity':
            raw = (Path.home() / '.gemini' / 'antigravity' / 'plugin_data' / 'user-guard' / 'state' / 'dispatch_plans').expanduser()
        else:
            raw = (Path.home() / '.cae-harness' / 'state' / 'dispatch_plans').expanduser()
    if _path_has_unsafe_link(raw):
        raise HarnessError(f'拒绝使用符号链接作为票据状态目录: {raw}', 'ticket_invalid')
    _protect_human_lock_destination(raw / 'human_lock_observations')
    return Path(os.path.abspath(raw))


def _caller_session_id(args):
    explicit = str(getattr(args, 'session_id', '') or '').strip()
    if explicit:
        return explicit
    for key in _SESSION_ID_ENV_VARS:
        val = os.environ.get(key, '').strip()
        if val:
            return val
    return ''


def _verify_ticket_session(ticket, args):
    ticket_sid = str((ticket or {}).get('session_id') or '').strip()
    caller_sid = _caller_session_id(args)
    if (
        ticket_sid
        and ticket_sid != 'unknown_session'
        and caller_sid
        and caller_sid != 'unknown_session'
        and ticket_sid != caller_sid
    ):
        raise HarnessError('计划票据所属会话与当前会话不一致', 'ticket_invalid')


def _session_id(args):
    explicit = str(getattr(args, 'session_id', '') or '').strip()
    if explicit:
        return explicit
    approved = str((getattr(args, '_approved_ticket', None) or {}).get('session_id', '') or '').strip()
    if approved:
        return approved
    for key in _SESSION_ID_ENV_VARS:
        val = os.environ.get(key, '').strip()
        if val:
            return val
    return ''


def _clean_plan_streams(streams):
    if not isinstance(streams, list):
        return streams
    return [{k: v for k, v in s.items() if not str(k).startswith('_')} if isinstance(s, dict) else s for s in streams]


def _plan_hash(ticket):
    binding = {key: ticket.get(key) for key in ('streams', 'workflow_bg', 'workflow_goal', 'workflow_impact')}
    binding['streams'] = _clean_plan_streams(binding.get('streams'))
    return hashlib.sha256(json.dumps(binding, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def _load_ticket(ticket_id, plan_dir=None, approved=False, caller=None):
    raw = resolve_dispatch_plan_dir(plan_dir, caller=caller) / (_safe_state_id(ticket_id) + '.json')
    for candidate in (raw, raw.parent):
        if os.path.lexists(candidate) and _is_link(candidate):
            raise HarnessError(f'拒绝读取符号链接计划票据: {candidate}', 'ticket_invalid')
    path = raw.resolve()
    ticket = _read_json(path)
    if not isinstance(ticket, dict) or ticket.get('ticket_id') != ticket_id:
        raise HarnessError('计划票据不存在或格式无效', 'ticket_invalid')
    required_ticket_keys = ('ticket_id', 'status', 'expires_at', 'streams', 'workflow_bg', 'workflow_goal', 'workflow_impact')
    raw_expires = ticket.get('expires_at')
    if (
        any(key not in ticket for key in required_ticket_keys)
        or not isinstance(ticket.get('status'), str)
        or not ticket['status'].strip()
        or isinstance(raw_expires, bool)
        or not isinstance(raw_expires, (int, float))
        or not math.isfinite(raw_expires)
        or not all(isinstance(ticket.get(k), str) for k in ('workflow_bg', 'workflow_goal', 'workflow_impact'))
    ):
        raise HarnessError('计划票据缺少必要字段或格式无效', 'ticket_invalid')
    streams = ticket.get('streams')
    if not isinstance(streams, list) or not streams:
        raise HarnessError('计划票据缺少有效流定义', 'ticket_invalid')
    for stream in streams:
        if not isinstance(stream, dict):
            raise HarnessError('计划票据流条目格式无效', 'ticket_invalid')
        timeout_val = stream.get('timeout')
        if (
            not isinstance(stream.get('stream_id'), str) or not stream['stream_id'].strip()
            or not isinstance(stream.get('target'), str) or not stream['target'].strip()
            or not isinstance(stream.get('kind'), str) or not stream['kind'].strip()
            or not isinstance(stream.get('tier'), str) or not stream['tier'].strip()
            or not isinstance(stream.get('engine'), str) or not stream['engine'].strip()
            or isinstance(timeout_val, bool)
            or not isinstance(timeout_val, (int, float))
            or not math.isfinite(timeout_val)
            or timeout_val <= 0
        ):
            raise HarnessError('计划票据流条目缺少必要字段或格式无效', 'ticket_invalid')
        if 'execution_profile' in stream or (
            approved and stream.get('channel', 'cae_harness_headless') == 'cae_harness_headless'
        ):
            ep = stream.get('execution_profile')
            if not isinstance(ep, dict) or not isinstance(ep.get('spec'), str) or not ep['spec'].strip():
                raise HarnessError('计划票据流条目缺少必要字段或格式无效', 'ticket_invalid')
    expired = time.time() >= float(raw_expires)
    if expired or ticket.get('plan_hash') != _plan_hash(ticket):
        raise HarnessError('计划票据已过期或内容校验失败', 'ticket_invalid')
    if approved and ticket.get('status') != 'APPROVED':
        raise HarnessError('计划票据尚未批准', 'ticket_invalid')
    return ticket


def _merge_staged_scope_report(scope, staged_scope):
    """暂存副本与原工作目录双重核验；任一快照越界或核对失败均不得放行。"""
    both_verified = bool(scope.get('scope_verified') and staged_scope.get('scope_verified'))
    c1, c2 = scope.get('changed_files'), staged_scope.get('changed_files')
    merged_changed = (
        None if (c1 is None or c2 is None) and not (c1 or c2)
        else sorted(set(c1 or []) | set(c2 or []))
    )
    return {
        **staged_scope,
        **scope,
        'scope_verified': both_verified,
        'scope_check': scope.get('scope_check') if not scope.get('scope_verified') else staged_scope.get('scope_check', 'post_execution_snapshot'),
        'changed_files': merged_changed,
        'scope_violations': sorted(set(scope.get('scope_violations') or [])
                                   | set(staged_scope.get('scope_violations') or [])),
    }


def _requests_clean_room(options):
    return (options.get('clean_room') is True or options.get('context_mode') == 'clean_room'
            or str(options.get('isolation') or '').strip().lower() == 'clean_room')


def _dispatch_options(args, kind=None, stream=None, *, execute=False):
    stream = stream or {}
    cli = vars(args)
    context = stream.get('context_mode') or cli.get('context_mode') or ''
    cli_plane = cli.get('plane') or 'auto'
    stream_plane = stream.get('plane') or stream.get('execution_plane') or 'auto'
    plane = stream_plane if stream_plane != 'auto' else cli_plane
    cli_worktree = cli.get('worktree') or 'auto'
    worktree_mode = stream.get('worktree') or stream.get('writable_worktree') or 'auto'
    if cli_worktree != 'auto':
        worktree_mode = cli_worktree
    cli_channel = cli.get('channel') or _HEADLESS_CHANNEL
    channel = stream.get('channel') or cli_channel
    explicit_channel = bool(stream.get('channel') or cli.get('_channel_explicit') or cli_channel != _HEADLESS_CHANNEL)
    if (context not in ('', *CONTEXT_MODE_CHOICES) or cli_plane not in PLANE_CHOICES
            or stream_plane not in PLANE_CHOICES or worktree_mode not in WORKTREE_MODE_CHOICES
            or channel not in _PLAN_CHANNEL_LABELS):
        raise HarnessError('工作流 context_mode、plane、worktree 或 channel 无效', 'spec_invalid')
    if channel == _HEADLESS_CHANNEL and plane == 'native' and not explicit_channel:
        channel = 'native_subagent'
    native = channel != _HEADLESS_CHANNEL
    clean_room = _requests_clean_room(cli) or _requests_clean_room(stream)
    if clean_room:
        for raw_iso in (cli.get('isolation'), stream.get('isolation')):
            norm_iso = str(raw_iso or '').strip().lower()
            if norm_iso and norm_iso != 'clean_room':
                raise HarnessError(f'clean_room 与非净室隔离模式 {norm_iso!r} 冲突', 'clean_room_violation')
        if 'shared' in (cli.get('context_mode'), stream.get('context_mode')):
            raise HarnessError('--context-mode shared 与 clean_room 冲突', 'clean_room_violation')
        if native or 'native' in (cli_plane, stream_plane):
            raise HarnessError(_NATIVE_CLEAN_ROOM_ERROR, 'clean_room_violation')
        if kind in ('code', 'gate') or stream.get('write_scope') or cli.get('write_scope'):
            _validate_isolation('', 'clean_room', readonly=False)
        context = 'clean_room'
    if execute and (cli_plane == 'native' or cli_channel != _HEADLESS_CHANNEL):
        raise HarnessError(_NATIVE_EXECUTION_ERROR, 'plane_incompatible')
    if (cli_plane == 'native' and cli.get('_channel_explicit') and cli_channel == _HEADLESS_CHANNEL
            or cli_plane == 'headless' and cli_channel != _HEADLESS_CHANNEL
            or cli_plane != 'auto' and stream_plane != 'auto' and cli_plane != stream_plane
            or plane == 'native' and not native
            or plane == 'headless' and native):
        raise HarnessError('执行平面与工作流通道冲突', 'plane_incompatible')
    if kind is not None:
        readonly = kind not in ('code', 'gate')
        if readonly and worktree_mode in ('isolated', 'in_place'):
            raise HarnessError('只读任务不支持 isolated 或 in_place 可写工作树模式', 'plane_incompatible')
        if not readonly and worktree_mode == 'none':
            raise HarnessError('可写任务禁止 --worktree none', 'plane_incompatible')
    return {
        'channel': channel, 'plane': 'native' if native else 'headless', 'context_mode': context,
        'worktree': worktree_mode, 'clean_room': clean_room,
        'isolation': 'clean_room' if clean_room else (stream.get('isolation', cli.get('isolation')) or ''),
        'allow_nested_headless_agy': bool(cli.get('allow_nested_headless_agy'))
        or stream.get('allow_nested_headless_agy') is True,
    }


def _nested_agy_blocked(caller, allow_nested):
    return caller == 'antigravity' and not allow_nested


def _check_headless_backend(engine, caller, clean_room, allow_nested):
    if engine and _engine_parts(engine)[0] == 'agy':
        if clean_room:
            _validate_isolation('agy', 'clean_room', readonly=True)
        if _nested_agy_blocked(caller, allow_nested):
            raise HarnessError(_NESTED_AGY_ERROR, 'same_client_headless_nested_blocked')


def _check_requested_headless_backend(explicit, prompt, caller, clean_room, allow_nested):
    if explicit and not explicit.strip().lower().startswith('role:'):
        _check_headless_backend(explicit, caller, clean_room, allow_nested)
    elif hint := _extract_prompt_backend_hint(prompt):
        _check_headless_backend(hint, caller, clean_room, allow_nested)


def _select_headless_route(select, backends, caller, clean_room, allow_nested):
    def check(engines):
        for engine in engines if isinstance(engines, tuple) else (engines,):
            _check_headless_backend(engine, caller, clean_room, allow_nested)

    route_backends = backends
    if 'agy' in backends and _nested_agy_blocked(caller, allow_nested):
        route_backends = {prefix: info for prefix, info in backends.items() if prefix != 'agy'}
    try:
        chosen = select(route_backends)
    except HarnessError:
        if route_backends is not backends:
            # 离线重选仅用于辨认被拦截的同端回退，保留原有异构选路失败原因。
            try:
                fallback = select(backends)
            except HarnessError:
                pass
            else:
                check(fallback)
        raise
    check(chosen)
    return chosen


def _fallback_dispatch_engine(args, caller, engine, backends, text, *, clean_room=False, isolation='',
                              exclude_prefixes=()):
    allow_nested = getattr(args, 'allow_nested_headless_agy', False)
    kwargs = {'clean_room': clean_room, 'isolation': isolation}
    if _nested_agy_blocked(caller, allow_nested) and 'agy' not in exclude_prefixes:
        selected = _local_fallback_engine(caller, engine, backends, text, **kwargs,
                                          exclude_prefixes=(*exclude_prefixes, 'agy'))
        if selected:
            _check_headless_backend(selected, caller, clean_room, allow_nested)
            return selected
    selected = _local_fallback_engine(caller, engine, backends, text, **kwargs, exclude_prefixes=exclude_prefixes)
    _check_headless_backend(selected, caller, clean_room, allow_nested)
    return selected


def _choose_dispatch_engine(args, backends, caller, explicit, text):
    skip_user_prompt = (
        bool(getattr(args, '_approved_ticket', None))
        and bool(explicit)
        and not explicit.strip().lower().startswith('role:')
    )
    eff_user_prompt = '' if skip_user_prompt else getattr(args, 'user_prompt', '')
    eff_iso = _normalize_isolation(getattr(args, 'isolation', ''), clean_room=bool(getattr(args, 'clean_room', False)))
    clean_room = eff_iso == 'clean_room'
    allow_nested = getattr(args, 'allow_nested_headless_agy', False)
    request = _prompt_engine_spec(backends, eff_user_prompt) if eff_user_prompt else None
    _check_requested_headless_backend(request or explicit, eff_user_prompt or text,
                                      caller, clean_room, allow_nested)

    def select(route_backends):
        return choose_engine(route_backends, caller, explicit, text, eff_user_prompt,
                             ignore_cooldown=getattr(args, 'retry_quota', False), isolation=eff_iso)

    try:
        return _select_headless_route(select, backends, caller, clean_room, allow_nested)
    except HarnessError as exc:
        if exc.status != 'quota_exhausted':
            raise
        prefix = exc.details.get('quota_backend')
        if prefix and (getattr(args, 'dry_run', False) or getattr(args, 'retry_quota', False)):
            _check_headless_backend(prefix, caller, clean_room, allow_nested)
            return prefix + ':default'
        if prefix and getattr(args, 'fallback_on_quota', False) and not getattr(args, '_approved_ticket', None):
            fallback = _fallback_dispatch_engine(
                args, caller, prefix + ':default', backends, text,
                clean_room=clean_room,
                isolation=eff_iso,
            )
            if fallback:
                args._selection_fallback = _quota_fallback_record(prefix + ':default', fallback, exc.details)
                return fallback
        raise


def _check_ticket_smoke(smoke_cmd, streams):
    if not isinstance(smoke_cmd, str) or any(
        stream.get('smoke_cmd') is not None and not isinstance(stream['smoke_cmd'], str) for stream in streams
    ):
        raise HarnessError('获批票据的冒烟命令格式无效', 'ticket_invalid')
    requested = (smoke_cmd or '').strip()
    matches = [stream for stream in streams if (stream.get('smoke_cmd') or '').strip() == requested]
    if not matches:
        raise HarnessError('冒烟命令与获批票据不一致', 'ticket_invalid')
    return matches


def _check_ticket_execution(args, profile, target, kind, text=None, *, write_scope=None, verify_cmd=None, round_number=1):
    ticket = getattr(args, '_approved_ticket', None)
    if not ticket:
        return
    resolved_target = Path(target).expanduser().resolve()
    target_root = resolved_target if resolved_target.is_dir() else resolved_target.parent
    matches = [stream for stream in ticket['streams']
               if stream.get('channel', 'cae_harness_headless') == 'cae_harness_headless'
               and Path(stream['target']).resolve() == resolved_target
               and stream['kind'] == kind and stream['execution_profile']['spec'] == profile['spec']
               and stream['tier'] == profile['tier'] and args.timeout <= stream['timeout']]
    if not matches:
        raise HarnessError('执行目标、模型、挡位或超时与获批票据不一致', 'ticket_invalid')
    req_prefix, _ = _engine_parts(profile['spec'])
    req_iso, _ = _effective_isolation(req_prefix, getattr(args, 'isolation', ''),
                                      clean_room=bool(getattr(args, 'clean_room', False)))
    matches = [
        stream for stream in matches
        if ('clean_room' if _requests_clean_room(stream) else
            stream.get('isolation') or ('no_skills' if req_prefix == 'agy' else 'full')) == req_iso
    ]
    if not matches:
        raise HarnessError(f'隔离模式（{req_iso}）与获批票据不一致', 'ticket_invalid')
    requested_input = _input_envelope(args, resolved_target)
    requested_refs = _resolve_ref_files(args, target_dir=target_root)
    matches = [s for s in matches if (req_iso == 'clean_room' or s.get('ephemeral', False) == getattr(args, 'ephemeral', False))
               and _input_envelope(None, resolved_target, s) == requested_input
               and _resolve_ref_files(None, s, target_dir=target_root) == requested_refs]
    if not matches:
        raise HarnessError('输入文件、参考文件、负向范围或会话持久化与获批票据不一致', 'ticket_invalid')
    if kind in ('code', 'gate'):
        worktree_mode = getattr(args, 'worktree', 'auto')
        matches = [s for s in matches if (s.get('worktree') or s.get('writable_worktree') or 'auto') in ('auto', worktree_mode)]
        if not matches:
            raise HarnessError('工作树模式与获批票据不一致', 'ticket_invalid')
    if text is not None:
        accepted_texts = {text.strip()}
        raw_body = _raw_task_body(args)
        if raw_body:
            accepted_texts.add(raw_body)
        matches = [stream for stream in matches if stream.get('subtask', '').strip() in accepted_texts]
        if not matches:
            raise HarnessError('任务内容与获批票据不一致', 'ticket_invalid')
    if write_scope is not None:
        req_scopes = list(write_scope)
        allowed_scopes = [stream.get('write_scope') or [] for stream in matches]
        matches = [
            stream for stream in matches
            if _scope_subset_of(req_scopes, stream.get('write_scope') or [], target_root=target_root)
        ]
        if not matches:
            raise HarnessError(
                f'写入范围与获批票据不一致（当前请求：{req_scopes}；票据允许：{allowed_scopes}）',
                'ticket_invalid', requested_write_scope=req_scopes, approved_write_scopes=allowed_scopes,
            )
    if kind in ('code', 'gate') or verify_cmd is not None:
        req_verify = str(verify_cmd or '').strip()
        allowed_verify = [str(stream.get('verify_cmd') or '').strip() for stream in matches]
        matches = [s for s, cmd in zip(matches, allowed_verify) if cmd == req_verify]
        if not matches:
            raise HarnessError(
                f'验收命令与获批票据不一致（当前请求：{req_verify!r}；票据要求：{allowed_verify}）',
                'ticket_invalid', requested_verify_cmd=req_verify, approved_verify_cmds=allowed_verify,
            )
    matches = _check_ticket_smoke(getattr(args, 'smoke_cmd', ''), matches)
    if kind in ('code', 'gate') or verify_cmd is not None:
        limits = [_positive_int(s.get('max_rounds')) for s in matches]
        if limits and all(limits):
            cap = max(limits)
            if round_number > cap:
                raise HarnessError('当前轮次超出票据授权', 'ticket_invalid')
            args._ticket_round_limit = min(cap, getattr(args, '_ticket_round_limit', cap))


def _filter_obs_kwargs(fn_name, fn_obj, extra_kw):
    """兼容旧单测对 invoke_engine / run_process 的固定签名 mock，仅透传目标可接受的可观测参数。"""
    if not extra_kw:
        return {}
    import inspect
    target_fn = _facade.resolve(fn_name, fn_obj)
    sig_target = target_fn
    se = getattr(target_fn, 'side_effect', None)
    if callable(se) and not isinstance(se, type):
        sig_target = se
    try:
        params = inspect.signature(sig_target).parameters
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    except (TypeError, ValueError):
        params, has_varkw = {}, True
    if has_varkw:
        return dict(extra_kw)
    return {k: v for k, v in extra_kw.items() if k in params}


def _observation_paths_inside_roots(plan_dir, target_roots):
    candidates = [plan_dir]
    with contextlib.suppress(OSError):
        resolved_plan = Path(plan_dir).expanduser().resolve()
        if resolved_plan not in candidates:
            candidates.append(resolved_plan)
    for raw_root in (target_roots or ()):
        if not raw_root:
            continue
        try:
            r = Path(raw_root).expanduser().resolve()
            if r.is_file():
                r = r.parent
            if any(
                cand == r or cand.is_relative_to(r) or (cand / name).is_relative_to(r)
                for cand in candidates
                for name in ('live', 'traces', 'board', 'checkpoints')
            ):
                return True
        except OSError:
            continue
    return False


def _make_run_observer(args, subcommand, streams_meta=(), *, target_roots=()):
    """构造本次派单的旁路可观测器（--dry-run、显式禁用或 plan_dir 位于目标工作区内时返回零写盘空实现）。"""
    run_id = getattr(args, '_run_id', '') or uuid.uuid4().hex
    setattr(args, '_run_id', run_id)
    plan_dir = None
    if not (getattr(args, 'dry_run', False) or os.environ.get('CAE_DISABLE_OBSERVABILITY') == '1'
            or os.environ.get('CAE_HARNESS_DEPTH')):
        with contextlib.suppress(HarnessError, OSError):
            candidate = resolve_dispatch_plan_dir(getattr(args, 'plan_dir', None), caller=getattr(args, 'caller', None))
            if not _observation_paths_inside_roots(candidate, target_roots):
                plan_dir = candidate
    obs = RunObserver(
        run_id,
        plan_dir,
        subcommand=subcommand,
        streams_meta=streams_meta,
        ticket_id=getattr(args, 'ticket', '') or None,
        session_id=_session_id(args) or None,
        enabled=plan_dir is not None,
    )
    setattr(args, '_run_observer', obs)
    return obs


def _controller_lock_state(args, action):
    core = _uguard.get_uguard_core()
    obs_fn = getattr(core, 'human_lock_observation', None) if core is not None else getattr(_uguard, 'human_lock_observation', None)
    if not callable(obs_fn):
        raise HarnessError('人工锁安全原语缺失，请核对安装', 'blocked')
    directory = resolve_dispatch_plan_dir(getattr(args, 'plan_dir', ''), caller=getattr(args, 'caller', None))
    try:
        return obs_fn(directory, _session_id(args), action=action,
                                           expected=getattr(args, 'sync_generation', None))
    except (OSError, ValueError, RecursionError) as exc:
        raise HarnessError(f'人工锁状态无法核验：{exc}', 'blocked', human_lock_reason='invalid_policy_or_observation') from exc


def _notify_controller_locks(args):
    state = _controller_lock_state(args, 'notify')
    if state['notify']:
        args._human_lock_notice = state
        emit_event('human_locks_changed', generation=state['generation'], sync_required=True)


def cmd_human_locks(args):
    """Read the launching host policy. Synchronization only acknowledges the observed generation."""
    metadata = {'scope': 'dispatch_host', 'dsh_native_hooks': False}
    try:
        core = _uguard.get_uguard_core()
        if core is not None and hasattr(core, 'human_locks_path'):
            metadata['path'] = str(core.human_locks_path())
        state = _controller_lock_state(args, 'sync' if args.sync_generation is not None else 'view')
    except HarnessError as exc:
        return _print({'status': exc.status, 'error': str(exc), **metadata, **exc.details})
    return _print({'status': 'ok', **metadata, **state})


def _begin_dispatch(args):
    args._dispatch_started = time.monotonic()
    args._human_lock_notice = None
    args._human_lock_observation_error = None
    args._output_inside_target = False
    if not getattr(args, '_run_id', ''):
        args._run_id = uuid.uuid4().hex
    ticket_id = getattr(args, 'ticket', '')
    if ticket_id:
        ticket = _load_ticket(ticket_id, getattr(args, 'plan_dir', None), approved=True, caller=getattr(args, 'caller', None))
        _verify_ticket_session(ticket, args)
        args._approved_ticket = ticket
    try:
        _notify_controller_locks(args)
    except HarnessError as exc:
        args._human_lock_observation_error = str(exc)


_SECRET_FIELD_KEY_RE = re.compile(
    r'(?i)(?:^|[_-])(?:api[_-]?(?:key|token)|auth[_-]?token|access[_-]?token|refresh[_-]?token|'
    r'id[_-]?token|session[_-]?token|oauth[_-]?token|bearer[_-]?token|private[_-]?key|'
    r'client[_-]?secret|secret(?:[_-]?key)?|password|passwd|passphrase|credential|'
    r'authorization|(?:set[_-]?)?cookie)s?$'
    r'|(?:api|auth|access|refresh|id|session|oauth|bearer|private|secret|client)(?:Key|Token|Secret)s?$'
)
_CGNAT_NETWORK = ipaddress.IPv4Network((0x64400000, 10))


def _redact_secret_leaves(value):
    if isinstance(value, str):
        return '<redacted>' if value else value
    if isinstance(value, list):
        return [_redact_secret_leaves(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_secret_leaves(item) for item in value)
    if isinstance(value, dict):
        return {
            (_redact_public(k) if isinstance(k, str) else k): _redact_secret_leaves(v)
            for k, v in value.items()
            if k not in ('total_cost_usd', 'cost_usd', 'modelUsage', 'plan_type')
        }
    return value


_QUOTA_FIELD_KEY_RE = re.compile(r'(?i)(?:quota|usage|rate.?limit|window|billing|budget|used_pct|remaining_pct)')
_QUOTA_CONTEXT_RE = re.compile(
    r'(?i)(?:quota|usage|5h[_ -]?window|7d[_ -]?window|weekly[_ -]?window|rolling|rate[_ -]?limit|\bused\b|\bremaining\b|'
    r'reset|额度|配额|已用|剩余|余额|窗口|套餐|限额)'
)
_SCIENTIFIC_CONTENT_KEYS = frozenset({
    'content', 'summary', 'evidence', 'unverified', 'findings', 'description',
    'subtask', 'workflow_bg', 'workflow_goal', 'workflow_impact', 'verify_output_tail',
})


def _mask_quota_percentages(text, *, force=False):
    if '%' not in text:
        return text
    if force:
        return re.sub(r'\b\d+(?:\.\d+)?%', '<USAGE>', text)
    if '\n' not in text:
        return re.sub(r'\b\d+(?:\.\d+)?%', '<USAGE>', text) if _QUOTA_CONTEXT_RE.search(text) else text
    return '\n'.join(
        re.sub(r'\b\d+(?:\.\d+)?%', '<USAGE>', line) if ('%' in line and _QUOTA_CONTEXT_RE.search(line)) else line
        for line in text.split('\n')
    )


def _redact_public(value, *, _key='', _in_result_payload=False):
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in ('total_cost_usd', 'cost_usd', 'modelUsage', 'plan_type'):
                continue
            rk = _redact_public(k) if isinstance(k, str) else k
            if isinstance(k, str) and _SECRET_FIELD_KEY_RE.search(k):
                out[rk] = _redact_secret_leaves(v)
            else:
                out[rk] = _redact_public(
                    v,
                    _key=k if isinstance(k, str) else '',
                    _in_result_payload=_in_result_payload or (k == 'result'),
                )
        return out
    if isinstance(value, list):
        return [_redact_public(v, _key=_key, _in_result_payload=_in_result_payload) for v in value]
    if isinstance(value, tuple):
        return tuple(_redact_public(v, _key=_key, _in_result_payload=_in_result_payload) for v in value)
    if not isinstance(value, str):
        return value
    text = _redact_runtime_secret(value)
    temp_raw = tempfile.gettempdir()
    try:
        temp_resolved = str(Path(temp_raw).resolve())
    except OSError:
        temp_resolved = temp_raw
    home_raw = str(Path.home())
    try:
        home_resolved = str(Path.home().resolve())
    except OSError:
        home_resolved = home_raw
    for path, replacement in ((home_raw, '<HOME>'), (home_resolved, '<HOME>'), (temp_raw, '<TEMP>'), (temp_resolved, '<TEMP>')):
        if len(path) > 3:
            for variant in dict.fromkeys((path, path.replace('\\', '/'), path.replace('\\', '\\\\'))):
                text = re.sub(re.escape(variant), lambda _: replacement, text, flags=re.I)
    text = re.sub(
        r'(?i)(?:'
        r'(?:\\{2,}|//)wsl(?:\.localhost|\$)(?:\\+|/)[^\\/\s"\x27\x60\n|()（）\[\]{},;:]+(?:\\+|/)home(?:\\+|/)[^\\/\s"\x27\x60\n|()（）\[\]{},;:]+'
        r'|[A-Z]:(?:\\+|/)Users(?:\\+|/)[^\\/\s"\x27\x60\n|()（）\[\]{},;:]+'
        r'|/mnt/[a-z]/Users/[^\\/\s"\x27\x60\n|()（）\[\]{},;:]+'
        r'|(?<![A-Za-z0-9_.-])/Users/[^\\/\s"\x27\x60\n|()（）\[\]{},;:]+'
        r'|(?<![A-Za-z0-9_.-])/home/[^\\/\s"\x27\x60\n|()（）\[\]{},;:]+'
        r')',
        '<HOME>',
        text,
    )
    def mask_ip(match):
        try:
            address = ipaddress.ip_address(match.group())
            is_priv = address.is_private or (address.version == 4 and address in _CGNAT_NETWORK)
            return '<PRIVATE_IP>' if is_priv else match.group()
        except ValueError:
            return match.group()
    text = re.sub(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])', mask_ip, text)
    text = re.sub(r'(?i)(?<![\w:])(?:f[cd][0-9a-f]{2}:[0-9a-f:]{2,}|fe[89ab][0-9a-f]:[0-9a-f:]{2,})(?![\w:])', mask_ip, text)
    text = re.sub(r'cae-harness-[A-Za-z0-9_-]+', '<STAGING>', text)
    is_quota_key = bool(_key and _QUOTA_FIELD_KEY_RE.search(_key))
    is_scientific_field = _in_result_payload or (_key in _SCIENTIFIC_CONTENT_KEYS)
    if is_quota_key:
        text = _mask_quota_percentages(text, force=True)
    elif not is_scientific_field:
        text = _mask_quota_percentages(text, force=False)
    return text


def _result_streams(payload):
    if isinstance(payload.get('streams'), list):
        return payload['streams']
    if 'completed_units' in payload or 'errors' in payload:
        return list(payload.get('completed_units', [])) + list(payload.get('errors', []))
    if isinstance(payload.get('history'), list):
        return payload['history']
    return [payload]


def _usage_summary(streams):
    keys = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'total_tokens')
    usages = [item.get('token_usage') or item.get('invocation', {}).get('token_usage')
              or extract_cli_token_usage('', '') for item in streams]
    counts = {key: [u[key] for u in usages if type(u.get(key)) is int and u[key] >= 0] for key in keys}
    reported = sum(any(type(usage.get(key)) is int and usage[key] >= 0 for key in keys) for usage in usages)
    return {**{key: sum(values) if values else None for key, values in counts.items()},
            'reported_streams': reported, 'unreported_streams': len(usages) - reported}


def _fold_round_usage(invocations):
    usages = [inv.get('token_usage') for inv in invocations if inv.get('invocation_started') is not False]
    result = _usage_summary([{'token_usage': usage} for usage in usages])
    reported = result.pop('reported_streams')
    unreported = result.pop('unreported_streams')
    if not reported:
        source = 'unreported_by_cli'
    elif any(usage and usage.get('usage_source') == 'cli_partial_on_timeout' for usage in usages):
        source = 'cli_partial_on_timeout'
    else:
        source = 'cli_reported'
    return {**result, 'usage_source': source, 'reported_rounds': reported, 'unreported_rounds': unreported}


def _light_file_limit(cfg, has_explicit_files=False):
    base_limit = int(cfg.get('heavy_max_light_files', 2))
    if not has_explicit_files:
        return base_limit
    raw_explicit = cfg.get('heavy_max_light_explicit_files')
    return int(raw_explicit) if isinstance(raw_explicit, int) and not isinstance(raw_explicit, bool) and raw_explicit > 0 else max(base_limit, 4)


def _is_heavy_streams(streams, switched=False):
    cfg = _confirmation_tunables()
    return bool(switched or len(streams) >= cfg.get('heavy_min_streams', 2) or any(
        stream.get('kind') in ('code', 'gate')
        or stream.get('file_count', 0) > _light_file_limit(cfg, bool(stream.get('files')))
        or stream.get('estimated_tokens', 0) > cfg.get('heavy_max_light_tokens', 24000)
        or stream.get('timeout', 0) > cfg.get('heavy_max_light_timeout_sec', 600) for stream in streams))


def _resolve_reconcile_target_root(args, payload):
    """为派单完工自动机械对账安全定位目标根目录；纯 mock 无目标 batch 不盲扫宿主 CWD。"""
    candidates = []
    explicit_root = getattr(args, '_reconcile_target_root', None)
    if explicit_root:
        candidates.append(explicit_root)
    base_obj = getattr(args, '_reconcile_baseline', None)
    if isinstance(base_obj, dict) and base_obj.get('root'):
        candidates.append(base_obj['root'])
    if isinstance(payload, dict) and payload.get('target'):
        candidates.append(payload['target'])
    if isinstance(payload, dict):
        for st in _result_streams(payload):
            if not isinstance(st, dict):
                continue
            if st.get('target'):
                candidates.append(st['target'])
            inv = st.get('invocation')
            if isinstance(inv, dict) and inv.get('target_dir'):
                candidates.append(inv['target_dir'])
    raw_arg_target = getattr(args, 'target', None)
    cmd = getattr(args, 'subcommand', '')
    if raw_arg_target and not (cmd == 'batch' and str(raw_arg_target).strip() == '.' and not candidates):
        candidates.append(raw_arg_target)
    for raw in candidates:
        try:
            p = Path(str(raw)).expanduser().resolve()
            if p.is_file():
                p = p.parent
            if p.is_dir():
                return p
        except OSError:
            continue
    return None


def _write_explicit_output_receipt(args, payload, target_path=None):
    out_path = target_path if target_path is not None else getattr(args, 'output', '')
    if not out_path:
        return False
    streams = _result_streams(payload)
    public = dict(payload)
    public['sanitized_invocation'] = _redact_public([stream.get('invocation', {}) for stream in streams])
    _atomic_json(out_path, public if getattr(args, 'no_redact_output', False) else _redact_public(public))
    return True


def _is_heavy_dispatch_run(args, payload):
    command = getattr(args, 'subcommand', '')
    heavy = (
        command in ('audit', 'gate', 'batch')
        or getattr(args, 'ticket', '')
        or getattr(args, 'kind', '') == 'code'
        or (command == 'followup' and payload.get('readonly') is False)
    )
    if not heavy and getattr(args, 'target', None):
        explicit_files = list(getattr(args, '_stage_files', None) or getattr(args, 'files', None) or [])
        try:
            prompt_sample = _task_text(args)
        except (HarnessError, OSError, AttributeError, TypeError):
            prompt_sample = getattr(args, 'user_prompt', '') or ''
        try:
            resolved_target = Path(args.target).expanduser().resolve()
            metric_root = resolved_target.parent if explicit_files and resolved_target.is_file() else resolved_target
            count, tokens = _target_metrics(metric_root, prompt_sample, write_scope=explicit_files or None)
        except (HarnessError, OSError):
            count, tokens = 1, estimate_tokens_from_bytes(len((prompt_sample or '').encode('utf-8')))
        heavy = _is_heavy_streams([{'file_count': count, 'estimated_tokens': tokens, 'timeout': args.timeout, 'files': explicit_files}])
    return bool(heavy)


def _build_heavy_completion_streams(payload):
    is_single_gate_history = (
        isinstance(payload.get('history'), list)
        and not isinstance(payload.get('streams'), list)
        and 'completed_units' not in payload
        and 'errors' not in payload
    )
    if is_single_gate_history:
        gate_hist = [h for h in payload['history'] if isinstance(h, dict)]
        last_h = gate_hist[-1] if gate_hist else {}
        top_copy = dict(payload)
        _attach_four_status_fields(top_copy, readonly=False)
        return [{
            'stream_id': str(payload.get('stream_id') or 'S1'),
            'engine': payload.get('engine') or last_h.get('engine'),
            'model': payload.get('model') or last_h.get('model'),
            **({'blockage': payload['blockage']} if payload.get('status') == 'blocked' and payload.get('blockage') else {}),
            'succeeded': payload.get('status') == 'ok',
            'status': str(payload.get('status') or ('ok' if payload.get('gate_passed') else 'failed')),
            'agent_status': top_copy['agent_status'],
            'verify_status': top_copy['verify_status'],
            'scope_status': top_copy['scope_status'],
            'delivery_outcome': top_copy['delivery_outcome'],
            'verify_exit_code': payload.get('verify_exit_code', last_h.get('verify_exit_code')),
            'verify_timed_out': bool(payload.get('verify_timed_out') or last_h.get('verify_timed_out')),
            'salvaged_patch_file': payload.get('salvaged_patch_file'),
            'rounds_used': len(gate_hist),
            'elapsed_sec': payload.get('elapsed_sec') or sum(
                float(h.get('elapsed_sec') or 0.0) for h in gate_hist if isinstance(h.get('elapsed_sec'), (int, float))
            ) or None,
            'token_usage': payload.get('token_usage_summary') or _usage_summary(gate_hist),
        }]
    out = []
    for i, stream in enumerate(_result_streams(payload), 1):
        st_copy = dict(stream) if isinstance(stream, dict) else {}
        st_readonly = st_copy.get('kind') not in ('code', 'gate') if st_copy.get('kind') else bool(payload.get('readonly', True))
        if 'agent_status' not in st_copy or 'verify_status' not in st_copy:
            st_copy.setdefault('status', st_copy.get('status') or ('ok' if st_copy.get('succeeded', payload.get('status') == 'ok') else 'failed'))
            _attach_four_status_fields(st_copy, readonly=st_readonly)
        sid = (
            st_copy.get('stream_id')
            or (f"{st_copy['side']}-S{st_copy['shard_id']}" if st_copy.get('side') and st_copy.get('shard_id') is not None
                else f"S{st_copy['shard_id']}" if st_copy.get('shard_id') is not None
                else f'S{i}')
        )
        out.append({
            'stream_id': sid,
            'engine': st_copy.get('engine') or payload.get('engine'),
            'model': st_copy.get('model') or payload.get('model'),
            **({'blockage': st_copy['blockage']} if st_copy.get('status') == 'blocked' and st_copy.get('blockage') else {}),
            'succeeded': st_copy.get('succeeded', st_copy.get('status') == 'ok'),
            'status': st_copy.get('status') or ('ok' if st_copy.get('succeeded', payload.get('status') == 'ok') else 'failed'),
            'agent_status': st_copy.get('agent_status'),
            'verify_status': st_copy.get('verify_status'),
            'scope_status': st_copy.get('scope_status'),
            'delivery_outcome': st_copy.get('delivery_outcome'),
            'verify_exit_code': st_copy.get('verify_exit_code'),
            'verify_timed_out': bool(st_copy.get('verify_timed_out')),
            'salvaged_patch_file': st_copy.get('salvaged_patch_file'),
            'elapsed_sec': st_copy.get('elapsed_sec'),
            'token_usage': (
                st_copy.get('token_usage')
                or (st_copy.get('invocation') or {}).get('token_usage')
                or extract_cli_token_usage('', '')
            ),
        })
    return out


def _render_compact_bill_markdown(run_id, command, payload, hc_streams, receipt_path, reconcile_saved_md, reconcile_summary):
    overall_status = str(payload.get('status') or 'failed')
    overall_delivery = str(payload.get('delivery_outcome') or ('ok' if overall_status == 'ok' else 'failed'))
    ok_n = sum(1 for s in hc_streams if s.get('succeeded'))
    fail_n = len(hc_streams) - ok_n
    usage = payload.get('token_usage_summary') if isinstance(payload.get('token_usage_summary'), dict) else {}
    total_tok = usage.get('total_tokens')
    in_tok = usage.get('input_tokens')
    out_tok = usage.get('output_tokens')
    tok_text = (
        f'total={total_tok} (input={in_tok}, output={out_tok})'
        if total_tok is not None else '未上报独立 CLI Token'
    )
    lines = [
        f'# 外部无头运行账单 `{run_id}`',
        '',
        f'- **子命令**：`{command or "dispatch"}` | **总体状态**：`{overall_status}` | **交付结果**：`{overall_delivery}`（成功 {ok_n} / 非成功 {fail_n}，共 {len(hc_streams)} 路）',
        f'- **Token 汇总**：{tok_text}',
        f'- **回执文件**：[{Path(receipt_path).name}]({Path(receipt_path).as_uri()})',
    ]
    if reconcile_saved_md:
        lines.append(f'- **机械对账**（{reconcile_summary}）：[{Path(reconcile_saved_md).name}]({Path(reconcile_saved_md).as_uri()})')
    lines.extend([
        '',
        '| 流号 | 引擎与模型 | 顶层状态 | 四维状态 (agent / verify / scope / delivery) | 验证退出码 | Token | 草稿补丁 |',
        '| --- | --- | --- | --- | --- | --- | --- |',
    ])
    for s in hc_streams:
        eng_lbl = f"{s.get('engine') or '?'} ({s.get('model') or 'default'})"
        four = f"{s.get('agent_status') or '?'} / {s.get('verify_status') or '?'} / {s.get('scope_status') or '?'} / {s.get('delivery_outcome') or '?'}"
        v_code = 'timeout' if s.get('verify_timed_out') else (str(s['verify_exit_code']) if s.get('verify_exit_code') is not None else '-')
        s_tok = (s.get('token_usage') or {}).get('total_tokens')
        tok_cell = str(s_tok) if s_tok is not None else '-'
        patch_p = s.get('salvaged_patch_file')
        patch_cell = f'[{Path(patch_p).name}]({Path(patch_p).as_uri()})' if patch_p else '-'
        lines.append(f"| `{s.get('stream_id')}` | `{eng_lbl}` | `{s.get('status')}` | `{four}` | `{v_code}` | `{tok_cell}` | {patch_cell} |")
    lines.append('')
    return '\n'.join(lines)


def persist_run_ledger_artifacts(args, payload):
    """独立持久化重负载回执、机械对账表与紧凑账单卡（与 Stop 钩子解耦，100% 保持 cae-axioms verify-replay 契约）。"""
    if (getattr(args, 'dry_run', False) or os.environ.get('CAE_HARNESS_DEPTH')
            or os.environ.get('CAE_DISABLE_RUN_LEDGER') == '1'):
        return None
    has_sandbox_plan_dir = bool(
        getattr(args, 'plan_dir', None)
        or os.environ.get('CAE_PLAN_STATE_DIR')
        or os.environ.get('USER_GUARD_STATE_DIR')
        or os.environ.get('PLUGIN_DATA')
    )
    if os.environ.get('CAE_DISABLE_HEAVY_COMPLETIONS') == '1' and not has_sandbox_plan_dir and os.environ.get('CAE_FORCE_RUN_LEDGER') != '1':
        return None
    if not _is_heavy_dispatch_run(args, payload):
        return None
    command = getattr(args, 'subcommand', '')
    run_id = getattr(args, '_run_id', '') or uuid.uuid4().hex
    setattr(args, '_run_id', run_id)
    plan_dir_cand = getattr(args, 'plan_dir', None)
    plan_dir = resolve_dispatch_plan_dir(plan_dir_cand, caller=getattr(args, 'caller', None))
    if os.environ.get('CAE_DISABLE_HEAVY_COMPLETIONS') == '1' and os.environ.get('CAE_FORCE_RUN_LEDGER') != '1':
        rec_root_pre = _resolve_reconcile_target_root(args, payload)
        target_roots_check = [r for r in (rec_root_pre, getattr(args, 'target', None), payload.get('target')) if r]
        for _st in _result_streams(payload):
            if isinstance(_st, dict) and _st.get('target'):
                target_roots_check.append(_st['target'])
        if (plan_dir_cand and _observation_paths_inside_roots(Path(plan_dir_cand).expanduser(), target_roots_check)) or _observation_paths_inside_roots(plan_dir, target_roots_check):
            return None
    raw_out = getattr(args, 'output', '')
    if raw_out:
        raw_receipt = Path(raw_out).expanduser()
    else:
        receipts_dir = plan_dir / 'receipts'
        if os.path.lexists(receipts_dir) and _is_link(receipts_dir):
            raise HarnessError(f'拒绝通过符号链接目录写入回执: {receipts_dir}')
        raw_receipt = receipts_dir / f'{run_id}_receipt.json'
    if _path_has_unsafe_link(raw_receipt):
        raise HarnessError(f'拒绝通过符号链接写入回执文件: {raw_receipt}')
    receipt_path = raw_receipt.absolute()
    payload['receipt_file'] = str(receipt_path)
    # 派单完工硬触发：生成纯确定性机械对账表落盘至 plan_dir/reconcile/，不污染目标业务仓库
    reconcile_saved_md = ''
    reconcile_summary = ''
    rec_root = _resolve_reconcile_target_root(args, payload)
    if rec_root is not None:
        rec_dir = plan_dir / 'reconcile'
        if os.path.lexists(rec_dir) and _is_link(rec_dir):
            raise HarnessError(f'拒绝通过符号链接目录写入机械对账表: {rec_dir}')
        rec_ticket = getattr(args, '_approved_ticket', None)
        rec_report = build_reconciliation_report(
            rec_root,
            run_id=run_id,
            subcommand=command or 'dispatch',
            payload=payload,
            baseline=getattr(args, '_reconcile_baseline', None),
            obligations=getattr(args, '_reconcile_obligations', None),
            ticket=rec_ticket if isinstance(rec_ticket, dict) else None,
        )
        rec_md_path = rec_dir / f'{run_id}_reconcile.md'
        reconcile_saved_md = _write_reconciliation_artifact(
            rec_report, rec_md_path, redact=bool(getattr(args, 'redact', False)),
        )
        reconcile_summary = rec_report['summary_line']
        payload['reconciliation'] = {
            'run_id': run_id,
            'report_file': reconcile_saved_md,
            'chat_line': f"机械对账（{reconcile_summary}）：[{Path(reconcile_saved_md).name}]({Path(reconcile_saved_md).as_uri()})",
            'summary_line': reconcile_summary,
            'counts': rec_report['counts'],
            'baseline_source': rec_report['baseline_source'],
            'changes_status': rec_report['changes_status'],
            'alert_count': len(rec_report['alerts']),
            'pending_review_count': len(rec_report['pending_review']),
        }
    hc_streams = _build_heavy_completion_streams(payload)
    bills_dir = plan_dir / 'bills'
    if os.path.lexists(bills_dir) and _is_link(bills_dir):
        raise HarnessError(f'拒绝通过符号链接目录写入账单文件: {bills_dir}')
    bill_path = (bills_dir / f'{run_id}_bill.md').absolute()
    if _path_has_unsafe_link(bill_path):
        raise HarnessError(f'拒绝通过符号链接写入账单文件: {bill_path}')
    bill_md = _render_compact_bill_markdown(
        run_id, command, payload, hc_streams, receipt_path, reconcile_saved_md, reconcile_summary,
    )
    if getattr(args, 'redact', False):
        bill_md = _redact_public(bill_md)
    _uguard.atomic_write_text(bill_path, bill_md, reject_hardlink=True, link_check=_is_link)
    payload['bill_file'] = str(bill_path)
    if raw_out:
        _write_explicit_output_receipt(args, payload, raw_receipt)
        setattr(args, '_explicit_output_written', True)
    else:
        _atomic_json(raw_receipt, _redact_public(payload))
    return {
        'run_id': run_id,
        'command': command,
        'plan_dir': plan_dir,
        'receipt_path': receipt_path,
        'bill_path': bill_path,
        'reconcile_saved_md': reconcile_saved_md,
        'reconcile_summary': reconcile_summary,
        'hc_streams': hc_streams,
    }


def record_heavy_completion_for_stop_hook(args, payload):
    ledger = persist_run_ledger_artifacts(args, payload)
    if (ledger is None
            or os.environ.get('CAE_DISABLE_HEAVY_COMPLETIONS') == '1'
            or os.environ.get('CAE_DISABLE_STOP_COMPLETIONS') == '1'):
        return
    session_id = _session_id(args)
    if not session_id:
        return
    plan_dir = ledger['plan_dir']
    run_id = ledger['run_id']
    command = ledger['command']
    receipt_path = ledger['receipt_path']
    bill_path = ledger['bill_path']
    reconcile_saved_md = ledger['reconcile_saved_md']
    reconcile_summary = ledger['reconcile_summary']
    hc_streams = ledger['hc_streams']
    state_dir = plan_dir.parent
    hc_dir = state_dir / 'heavy_completions'
    if os.path.lexists(hc_dir) and _is_link(hc_dir):
        raise HarnessError(f'拒绝通过符号链接目录写入重负载完工记录: {hc_dir}')
    path = hc_dir / (_safe_state_id(session_id) + '.json')
    if os.path.lexists(path) and _is_link(path):
        raise HarnessError(f'拒绝通过符号链接写入重负载完工记录: {path}')
    token_summary = payload.get('token_usage_summary') or _usage_summary(hc_streams)
    entry = {
        'run_id': run_id,
        'ticket_id': getattr(args, 'ticket', '') or None,
        'completed_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'subcommand': command,
        'receipt_file': str(receipt_path),
        'bill_file': str(bill_path),
        'delivery_outcome': payload.get('delivery_outcome') or ('ok' if payload.get('status') == 'ok' else 'failed'),
        'all_succeeded': payload.get('status') == 'ok',
        'streams': hc_streams,
        'token_usage_summary': token_summary,
        'reported_to_user': False,
        'reprompt_count': 0,
    }
    if reconcile_saved_md:
        entry['reconcile_file'] = reconcile_saved_md
        entry['reconcile_summary'] = reconcile_summary
    with _COMPLETION_LOCK, _heavy_completion_file_lock(hc_dir, session_id):
        if os.path.lexists(path) and _is_link(path):
            raise HarnessError(f'拒绝通过符号链接写入重负载完工记录: {path}')
        if not path.exists():
            entries = []
        else:
            raw_hc = None
            for attempt in range(4):
                try:
                    raw_hc = path.read_text(encoding='utf-8-sig')
                    break
                except PermissionError:
                    if attempt >= 3:
                        raise
                    _REAL_SLEEP(0.01 * (2 ** attempt))
            try:
                entries = json.loads(raw_hc) if raw_hc and raw_hc.strip() else []
            except (ValueError, RecursionError) as exc:
                raise HarnessError(f'重负载完工记录 JSON 已损坏: {path}') from exc
        if not isinstance(entries, list):
            raise HarnessError('重负载完工记录状态格式无效')
        entries.append(entry)
        _atomic_json(path, entries)


def cmd_ack_bill(args):
    """无钩子客户端或人工显式按 run_id 确定性核销重负载账单记录。"""
    target_run = str(getattr(args, 'run_id', '') or '').strip().lower()
    if len(target_run) < 8 or not re.fullmatch(r'[0-9a-f]+', target_run):
        raise HarnessError('--run-id 必须为至少 8 位十六进制运行标识', 'spec_invalid')
    plan_dir = resolve_dispatch_plan_dir(getattr(args, 'plan_dir', None), caller=getattr(args, 'caller', None))
    hc_dir = plan_dir.parent / 'heavy_completions'
    if os.path.lexists(hc_dir) and _is_link(hc_dir):
        raise HarnessError(f'拒绝访问符号链接重负载完工目录: {hc_dir}')
    explicit_sid = _session_id(args)
    candidate_files = []
    if explicit_sid:
        p = hc_dir / (_safe_state_id(explicit_sid) + '.json')
        if p.exists():
            candidate_files.append((explicit_sid, p))
    elif hc_dir.is_dir():
        for p in sorted(hc_dir.glob('*.json')):
            if not p.name.startswith('.') and not _is_link(p):
                candidate_files.append((p.stem, p))
    acked = []
    notes = str(getattr(args, 'notes', '') or '').strip()[:500]
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    for sid_label, path in candidate_files:
        with _COMPLETION_LOCK, _heavy_completion_file_lock(hc_dir, sid_label):
            if os.path.lexists(path) and _is_link(path):
                raise HarnessError(f'拒绝读写符号链接重负载完工记录: {path}')
            if not path.is_file():
                continue
            try:
                entries = json.loads(path.read_text(encoding='utf-8-sig') or '[]')
            except (OSError, ValueError) as exc:
                raise HarnessError(f'无法读取重负载完工记录: {path}') from exc
            if not isinstance(entries, list):
                continue
            changed = False
            for item in entries:
                if not isinstance(item, dict):
                    continue
                rid = str(item.get('run_id') or '').strip().lower()
                if rid == target_run or rid.startswith(target_run):
                    if not item.get('reported_to_user'):
                        item['reported_to_user'] = True
                        item['acked_at'] = now_iso
                        item['ack_source'] = 'cli_ack_bill'
                        if notes:
                            item['ack_notes'] = notes
                        changed = True
                    acked.append(rid)
            if changed:
                _atomic_json(path, entries)
    bill_candidates = []
    bills_dir = plan_dir / 'bills'
    if bills_dir.is_dir() and not _is_link(bills_dir):
        for bp in sorted(bills_dir.glob(f'{target_run}*_bill.md')):
            if not _is_link(bp):
                bill_candidates.append(str(bp))
    if not acked and not bill_candidates:
        raise HarnessError(f'未找到匹配 {target_run} 的待核销重负载账单记录', 'failed')
    return _inspection_print(args, {
        'status': 'ok',
        'requested_run_id': target_run,
        'acked_run_ids': sorted(dict.fromkeys(acked)),
        'bill_files': bill_candidates,
        'acked_at': now_iso,
    })


_COMPLETION_LOCK = threading.Lock()


def _heavy_completion_file_lock(directory, session_id):
    return _directory_file_lock(directory, _safe_state_id(session_id), label='重负载完工记录')


def _plan_dir_lock(plan_dir):
    return _directory_file_lock(plan_dir, 'plan_dir', label='计划票据')


def _dispatch_print(args, payload):
    # Receipt delivery must survive policy damage after an already completed turn.
    if getattr(args, '_dispatch_started', None) is not None:
        try:
            _notify_controller_locks(args)
        except HarnessError as exc:
            payload['human_lock_observation_error'] = str(exc)
    if getattr(args, '_human_lock_notice', None):
        payload['human_lock_notice'] = args._human_lock_notice
    if getattr(args, '_human_lock_observation_error', None):
        payload.setdefault('human_lock_observation_error', args._human_lock_observation_error)
    if getattr(args, '_output_inside_target', False):
        payload.setdefault('preflight_diagnostics', []).append(
            '--output 位于目标目录内，本次工作区快照自动排除该回执文件及其原子写入临时文件。建议将 --output 置于目标仓外。'
        )
    streams = _result_streams(payload)
    for stream in streams:
        stream.setdefault('succeeded', stream.get('status', payload.get('status')) == 'ok')
        invocation = stream.get('invocation', {})
        stream.setdefault('elapsed_sec', invocation.get('elapsed_sec'))
        for key in ('provider_session_id', 'token_usage', 'citation_audit', 'timeout_salvage'):
            if key in invocation:
                stream.setdefault(key, invocation[key])
        salvage = stream.get('timeout_salvage')
        if salvage and salvage.get('changed_files_on_disk') is None:
            salvage['changed_files_on_disk'] = stream.get('worker_changed_files', stream.get('changed_files', payload.get('changed_files')))
    payload.setdefault('elapsed_sec', round(time.monotonic() - getattr(args, '_dispatch_started', time.monotonic()), 6))
    payload['succeeded'] = payload.get('status') == 'ok'
    payload['token_usage_summary'] = _usage_summary([s for s in streams if not s.get('reused_without_rerun')])
    if ticket := getattr(args, '_approved_ticket', None):
        if ticket.get('ticket_id'):
            payload['ticket_id'] = ticket['ticket_id']
        if ticket.get('plan_hash'):
            payload['ticket_plan_hash'] = ticket['plan_hash']
    run_id_val = getattr(args, '_run_id', '')
    if run_id_val:
        payload.setdefault('run_id', run_id_val)
    obs = getattr(args, '_run_observer', None)
    if obs is not None and obs.enabled:
        payload.setdefault('observability', obs.metadata())
    setattr(args, '_explicit_output_written', False)
    record_heavy_completion_for_stop_hook(args, payload)
    if getattr(args, 'output', '') and not getattr(args, '_explicit_output_written', False):
        output_path = Path(args.output).expanduser().absolute()
        payload['receipt_file'] = str(output_path)
        _write_explicit_output_receipt(args, payload, output_path)
    if obs is not None:
        obs.finish(payload.get('status', 'failed'), receipt_file=payload.get('receipt_file'))
        obs.close()
    return _print(_redact_public(payload) if getattr(args, 'redact', False) else payload)


def _read_stream_spec(path):
    value = _read_json(Path(path))
    if not isinstance(value, list) or not value or any(not isinstance(item, dict) for item in value):
        raise HarnessError('--spec-file 必须包含非空工作流对象列表')
    return value


def _validate_wave_dependencies(streams, *, stream_options=None):
    waves = {}
    channels = {}
    for index, stream in enumerate(streams, 1):
        if not isinstance(stream, dict):
            raise HarnessError('工作流条目必须为对象', 'spec_invalid')
        sid = str(stream.get('stream_id') or f'S{index}')
        wave = stream.get('wave', 1)
        if sid in waves or type(wave) is not int:
            raise HarnessError('工作流 stream_id 不可重复，wave 必须为整数', 'spec_invalid', stream_id=sid)
        waves[sid] = wave
        channels[sid] = stream_options[index - 1]['channel'] if stream_options is not None else (
            str(stream.get('channel') or _HEADLESS_CHANNEL).strip() or _HEADLESS_CHANNEL
        )
    for sid, stream in zip(waves, streams):
        if type(stream.get('strict_upstream_root', False)) is not bool:
            raise HarnessError('工作流 strict_upstream_root 必须为布尔值', 'spec_invalid', stream_id=sid)
        if 'depends_on' not in stream:
            continue
        dependencies = stream['depends_on']
        if not isinstance(dependencies, list) or any(not isinstance(dep, str) for dep in dependencies):
            raise HarnessError('工作流 depends_on 必须为字符串列表', 'spec_invalid', stream_id=sid)
        invalid = [dep for dep in dependencies if dep not in waves or waves[dep] >= waves[sid]]
        if invalid:
            raise HarnessError(
                f'流 {sid} 的 depends_on 只能引用更小 wave 的有效流，无法引用 {", ".join(map(repr, invalid))}',
                'spec_invalid', stream_id=sid,
            )
        if channels[sid] == 'cae_harness_headless':
            non_headless = [dep for dep in dependencies if channels.get(dep) != 'cae_harness_headless']
            if non_headless:
                raise HarnessError(
                    f'无头流 {sid} 的 depends_on 不可引用非无头通道流：{", ".join(map(repr, non_headless))}',
                    'spec_invalid', stream_id=sid,
                )


def _stream_write_scopes(scopes):
    # 工作流允许用显式的 "." 声明整目录，转换为既有的全匹配范围。
    if isinstance(scopes, str):
        scopes = [scopes]
    if isinstance(scopes, (list, tuple, set, frozenset)):
        scopes = [
            '**' if isinstance(part, str) and part.strip() == '.' else part
            for scope in scopes for part in (scope.split(',') if isinstance(scope, str) else (scope,))
        ]
    return _scope_patterns(scopes)


_PLAN_CHANNEL_LABELS = {
    'cae_harness_headless': 'cae-harness 跨端无头调用',
    'native_subagent': '同端内部子代理',
    'native_workflow': '同端内部工作流',
    'native_swarm': '同端内部并行代理组',
}


def _native_agent_profile(prefix):
    profiles = _fleet_profile().get('native_agent_profiles')
    if not isinstance(profiles, dict):
        return {}
    key = 'antigravity' if prefix == 'agy' else prefix
    entry = profiles.get(key) or profiles.get(prefix)
    return dict(entry) if isinstance(entry, dict) else {}


def _read_agent_frontmatter_model(path):
    if not path.is_file() or _is_link(path):
        return ''
    text = _optional_text(path)
    match = re.match(r'^---\r?\n(.*?)\r?\n---', text, re.S)
    if not match:
        return ''
    for line in match.group(1).splitlines():
        m = re.match(r'^\s*model\s*:\s*([^\n#]+)', line)
        if m:
            val = m.group(1).strip().strip('"\'')
            return '' if not val or val.lower() == 'inherit' else val
    return ''


def _native_plan_model(prefix, info, requested_model, agent_type=''):
    """只读解析前端继承模型，不经无头后端重新选模。"""
    home = info.get('config_home')
    if not home:
        home_fn = {'codex': _codex_home, 'agy': _agy_home, 'claude': _claude_home, 'dsh': _dsh_home}[prefix]
        home, _ = home_fn(info.get('binary'))
    home = Path(home).expanduser()
    config = _top_level_toml(home / 'config.toml') if prefix == 'codex' else {}
    if requested_model and requested_model != 'inherit':
        return requested_model, requested_model, home, config
    safe_agent = agent_type if isinstance(agent_type, str) and re.fullmatch(r'[A-Za-z0-9._-]+', agent_type) else ''
    agent_model = ''
    if safe_agent and safe_agent != 'self':
        if prefix == 'codex':
            agent_toml = home / 'agents' / f'{safe_agent}.toml'
            if agent_toml.is_file() and not _is_link(agent_toml):
                raw_am = str(_top_level_toml(agent_toml).get('model') or '').strip()
                if raw_am and raw_am.lower() != 'inherit':
                    agent_model = raw_am
        elif prefix == 'claude':
            agent_model = _read_agent_frontmatter_model(home / 'agents' / f'{safe_agent}.md')
        elif prefix == 'agy':
            agent_model = _read_agent_frontmatter_model(home / 'config' / 'plugins' / 'user-guard' / 'agents' / f'{safe_agent}.md')
    if agent_model:
        return agent_model, f'inherit -> {agent_model} (agent:{safe_agent})', home, config
    sub_model = os.environ.get('CLAUDE_CODE_SUBAGENT_MODEL', '').strip() if prefix == 'claude' else ''
    if prefix == 'claude' and not sub_model:
        raw_settings = _read_json(home / 'settings.json')
        settings = raw_settings if isinstance(raw_settings, dict) else {}
        env_map = settings.get('env') if isinstance(settings.get('env'), dict) else {}
        sub_model = str(env_map.get('CLAUDE_CODE_SUBAGENT_MODEL') or '').strip()
    if sub_model.lower() == 'inherit':
        sub_model = ''
    agy_cli_fallback = ''
    if prefix == 'claude':
        model = sub_model or os.environ.get('ANTHROPIC_MODEL', '').strip() or info.get('model')
    elif prefix == 'codex':
        model = config.get('model') or info.get('model')
    elif prefix == 'agy':
        agy_cfg = _agy_config(home)
        model = agy_cfg.get('desktop_model')
        if not model:
            agy_cli_fallback = str(agy_cfg.get('cli_model') or info.get('model') or '').strip()
    elif prefix == 'dsh':
        dsh_native_cfg = _native_agent_profile('dsh')
        model = str(dsh_native_cfg.get('main_model') or '').strip() or info.get('model')
    else:
        model = info.get('model')
    if not model or model == 'inherit':
        model = None
    if model:
        display = 'inherit -> ' + model if sub_model else 'inherit (' + model + ')'
    elif agy_cli_fallback:
        display = f'inherit (跟随当前宿主会话模型；CLI 默认：{agy_cli_fallback})'
    else:
        display = 'inherit (跟随当前前端所选模型)'
    return model, display, home, config


def _native_swarm_worker_model(prefix, info, kind, raw_tier='', parent_model=''):
    """当 native_swarm 配置了编码专长或异构验收模型且当前流未显式锁定模型时，按目录解析对应模型。"""
    native_cfg = _native_agent_profile(prefix)
    worker_family = str(native_cfg.get('swarm_worker_model_family') or '').strip().lower()
    worker_kinds = {str(k).strip().lower() for k in (native_cfg.get('swarm_worker_kinds') or ()) if str(k).strip()}
    verifier_family = str(native_cfg.get('swarm_verifier_model_family') or '').strip().lower()
    verifier_kinds = {str(k).strip().lower() for k in (native_cfg.get('swarm_verifier_kinds') or ()) if str(k).strip()}
    if worker_family and kind in worker_kinds:
        target_family = worker_family
        default_tier = str(native_cfg.get('swarm_worker_tier') or 'high').strip().lower() or 'high'
        role_note = 'native_swarm 编码专长推荐'
        require_heterogeneous_parent = False
    elif verifier_family and kind in verifier_kinds:
        target_family = verifier_family
        default_tier = str(native_cfg.get('swarm_verifier_tier') or 'high').strip().lower() or 'high'
        role_note = 'native_swarm 异构验收推荐'
        require_heterogeneous_parent = True
    else:
        return None, None, None
    target_tier = raw_tier if raw_tier and raw_tier != 'auto' else default_tier
    if prefix == 'agy':
        agy_blocked = {str(t).lower() for t in (_catalog_rules('agy').get('blocked_auto_tokens') or ())}
        native_models = [
            item for item in info.get('models', [])
            if _model_category('agy', item) == 'native'
            and _is_subscription_enabled('agy', item.get('slug', ''))
            and not (_tokens_lower(f"{item.get('slug', '')} {item.get('display_name', '')}") & agy_blocked)
        ]
        if require_heterogeneous_parent:
            parent_text = str(parent_model or '').strip()
            if not parent_text or target_family in _tokens_lower(parent_text):
                return None, None, None
            try:
                parent_rec, _ = _resolve_explicit_agy_record(native_models, parent_text, 'high')
            except HarnessError:
                parent_rec = {}
            if not parent_rec or target_family in _tokens_lower(parent_rec.get('slug', '')):
                return None, None, None
        families = _agy_families(native_models)
        eligible = sorted((name for name in families if _match_agy_family(families[name], target_tier)), key=_agy_family_order)
        chosen = _pick_agy_tagged_family(eligible, [target_family])
        if chosen:
            record = _match_agy_family(families[chosen], target_tier)
            slug = record.get('slug')
            if slug:
                label = record.get('display_name') or slug
                _, resolved_tier = _agy_slug_tier(slug)
                display = f'{slug} ({role_note}；swarm add 传入 model="{label}")'
                return slug, display, resolved_tier or target_tier
    return None, None, None


def _plan_explicit_file_records(target, files, *, file_line_ranges=None):
    if not files:
        return []
    root = target.parent if target.is_file() else target
    records = []
    for rel in files:
        path = root / rel
        size = _file_effective_bytes(path, rel, file_line_ranges=file_line_ranges)
        records.append({'rel_path': rel, 'bytes': size, 'tokens': estimate_tokens_from_bytes(size)})
    return records


_WRITABLE_HEAVY_VERIFY_RE = re.compile(
    r'(?i)(?:\bPkg\s*\.\s*(?:instantiate|update|add|resolve|build)\b'
    r'|\bPkg\s*\.\s*test\s*\(\s*\)'
    r'|\bcargo\s+update\b'
    r'|\bpip(?:3)?\s+install\b'
    r'|\bnpm\s+(?:install|ci)\b'
    r'|\bpnpm\s+install\b)',
)
_TOOLCHAIN_LANG_FAMILIES = {
    '.lean': 'lean',
    '.jl': 'julia',
    '.py': 'python',
    '.rs': 'rust',
    '.c': 'c_cpp',
    '.cc': 'c_cpp',
    '.cpp': 'c_cpp',
    '.cxx': 'c_cpp',
    '.cu': 'cuda',
    '.f90': 'fortran',
    '.f95': 'fortran',
}


def _plan_writable_scope_details(target, write_scope, files):
    """统计可写流授权范围内的存量文件、待新建具体文件及工具链语言族。"""
    root = target.parent if target.is_file() else target
    scopes = _scope_patterns(write_scope)
    fold = os.name == 'nt' or root.as_posix().startswith('/mnt/')
    sizes = {}
    new_paths = set()
    lang_families = set()
    candidates = {root / rel for rel in files or ()}
    directories = set()
    for scope in scopes:
        if any(ch in scope for ch in '*?['):
            directories.add(root)
        else:
            norm_s = scope.rstrip('/')
            if not norm_s or norm_s == '.':
                directories.add(root)
                continue
            path = root / norm_s
            if os.path.lexists(path):
                if path.is_dir() and not _path_has_unsafe_link(path):
                    directories.add(path)
                else:
                    candidates.add(path)
            elif not scope.endswith('/'):
                ext = Path(norm_s).suffix.lower()
                new_paths.add(norm_s.casefold() if fold else norm_s)
                if ext in _TOOLCHAIN_LANG_FAMILIES:
                    lang_families.add(_TOOLCHAIN_LANG_FAMILIES[ext])
    for directory in (root,) if root in directories else sorted(directories):
        candidates.update(row['path'] for row in collect_target_files(
            directory, verify_readable=False, respect_agentignore=True, max_files=_TARGET_METRICS_MAX_FILES,
        ))
    for cand in candidates:
        try:
            if _path_has_unsafe_link(cand):
                continue
            relative = cand.resolve().relative_to(root).as_posix()
            attrs = cand.lstat()
            if stat.S_ISREG(attrs.st_mode) and (not scopes or _scope_matches(relative, scopes, fold)):
                sizes[relative.casefold() if fold else relative] = attrs.st_size
                ext = Path(relative).suffix.lower()
                if ext in _TOOLCHAIN_LANG_FAMILIES:
                    lang_families.add(_TOOLCHAIN_LANG_FAMILIES[ext])
        except (OSError, ValueError):
            continue
    return {
        'existing_files': len(sizes),
        'new_files': len(new_paths),
        'total_files': len(sizes) + len(new_paths),
        'total_bytes': sum(sizes.values()),
        'max_bytes': max(sizes.values(), default=0),
        'toolchain_families': sorted(lang_families),
    }


def _plan_writable_scope_metrics(target, write_scope, files):
    """用授权文件和现有源码清单估算可写流规模。"""
    details = _plan_writable_scope_details(target, write_scope, files)
    return details['existing_files'], details['total_bytes'], details['max_bytes']


def _plan_capacity_assessment(target, files, readonly, channel, inline_readonly, profile, estimated_tokens,
                              *, prefix='', file_line_ranges=None, write_scope=None, verify_cmd=''):
    hd = _headless_tunables()
    capacity = profile.get('capacity', {})
    selected_window = capacity.get('selected_window_tokens')
    input_budget = capacity.get('input_budget_tokens')
    inline_cap_bytes = _inline_readonly_cap_bytes(prefix)
    shard_target = _positive_int(hd.get('default_shard_tokens')) or 120_000
    records = _plan_explicit_file_records(target, files, file_line_ranges=file_line_ranges)
    explicit_scope = bool(records)
    explicit_bytes = sum(rec['bytes'] for rec in records)
    ratio = round(estimated_tokens / selected_window, 4) if selected_window else None
    over_window = bool(explicit_scope and readonly and selected_window and estimated_tokens > selected_window)
    over_budget = bool(explicit_scope and readonly and input_budget and estimated_tokens > input_budget)
    exceeds_inline = bool(explicit_scope and readonly and channel == 'cae_harness_headless'
                          and inline_readonly and explicit_bytes > inline_cap_bytes)
    budget_records = []
    if readonly and channel == 'cae_harness_headless' and (not inline_readonly or exceeds_inline):
        budget_records = records or collect_target_files(
            target, verify_readable=False, respect_agentignore=True, max_files=_TARGET_METRICS_MAX_FILES,
        )
    tool_read = _tool_read_capacity(budget_records, hd, inline_readonly=inline_readonly, inline_cap_bytes=inline_cap_bytes)
    exceeds_tool_read = tool_read['exceeds_tool_read_budget']
    shard_records = budget_records if exceeds_tool_read else records
    shards = (
        _suggest_plan_shards(
            shard_records,
            shard_target,
            input_budget=input_budget,
            inline_cap_bytes=inline_cap_bytes if (channel == 'cae_harness_headless' and inline_readonly) else 0,
            tool_read_limits=_tool_read_budget_limits(hd) if exceeds_tool_read else None,
        )
        if over_window or over_budget or exceeds_inline or exceeds_tool_read
        else []
    )
    warnings = []
    if over_window:
        warnings.append(
            f'显式只读输入估算 {estimated_tokens} tokens 超出声明上下文窗口 {selected_window} tokens'
            f'（占比 {ratio * 100:.1f}%），建议分片或换更大窗口模型'
        )
    elif over_budget:
        warnings.append(
            f'显式只读输入估算 {estimated_tokens} tokens 超出安全输入预算 {input_budget} tokens'
            f'（声明窗口 {selected_window or "未声明"}），建议分片以防中途触发压缩或超时'
        )
    if exceeds_inline:
        warnings.append(
            f'显式只读文件共 {explicit_bytes / 1024:.1f} KiB，超出内联上限 {inline_cap_bytes // 1024} KiB，'
            '超限文件将退回工具分页读取并显著拉长耗时'
        )
    warnings.extend(tool_read.pop('capacity_warnings'))
    writable_granularity_warning = False
    non_resumable_timeout_risk = False
    w_existing, w_new, w_files, w_total_bytes, w_max_bytes = (0, 0, 0, 0, 0)
    w_toolchains = []
    if not readonly:
        w_det = _plan_writable_scope_details(target, write_scope, files)
        w_existing = w_det['existing_files']
        w_new = w_det['new_files']
        w_files = w_det['total_files']
        w_total_bytes = w_det['total_bytes']
        w_max_bytes = w_det['max_bytes']
        w_toolchains = w_det['toolchain_families']
        w_single_warn = (_positive_int(hd.get('writable_warn_single_file_kib')) or 128) * 1024
        w_total_warn = (_positive_int(hd.get('writable_warn_total_kib')) or 256) * 1024
        w_count_warn = _positive_int(hd.get('writable_warn_max_files')) or 4
        if w_max_bytes > w_single_warn or w_total_bytes > w_total_warn or w_files > w_count_warn or w_new >= 2:
            writable_granularity_warning = True
            warnings.append(
                f'可写流目标粒度偏大（共 {w_files} 个目标：存量 {w_existing}、待新建 {w_new}，'
                f'存量总计 {w_total_bytes / 1024:.1f} KiB，单文件最大 {w_max_bytes / 1024:.1f} KiB），'
                '单轮跨端修改易触发长耗时或超时，建议按模块拆分为单目标小流'
            )
        if len(w_toolchains) >= 2:
            writable_granularity_warning = True
            warnings.append(
                f'同一可写流跨多个语言工具链（{", ".join(w_toolchains)}），建议按语言/构建系统拆分为独立流'
            )
        if verify_cmd and _WRITABLE_HEAVY_VERIFY_RE.search(str(verify_cmd)):
            writable_granularity_warning = True
            warnings.append(
                'verify_cmd 含包安装/环境解析或无过滤全量 Pkg.test()，易拉长验证耗时并生成未授权 Manifest.toml 锁文件；'
                '建议在门禁内改用定向快速单测并在合入后运行全量回归'
            )
        if channel == 'cae_harness_headless' and prefix == 'agy' and (w_files >= 2 or w_new >= 1 or w_total_bytes > 64 * 1024):
            non_resumable_timeout_risk = True
            writable_granularity_warning = True
            warnings.append(
                '无头 agy 通道超时后不可续接（resumable: false），向其派发新建文件或多目标可写流存在高额 Token 损毁风险；'
                '重型多轮可写 gate 建议改派可续接外部工兵（如 codex）或拆为单文件极小流'
            )
    return {
        'context_window': selected_window,
        'input_budget_tokens': input_budget,
        'budget_utilization_ratio': ratio,
        'over_input_budget': over_budget,
        'over_context_window': over_window,
        'exceeds_inline_cap': exceeds_inline,
        'writable_granularity_warning': writable_granularity_warning,
        'non_resumable_timeout_risk': non_resumable_timeout_risk,
        'writable_scope_files': w_files,
        'writable_existing_files': w_existing,
        'writable_new_files': w_new,
        'writable_toolchains': w_toolchains,
        'writable_scope_bytes': w_total_bytes,
        'writable_max_file_bytes': w_max_bytes,
        'explicit_bytes': explicit_bytes,
        'inline_cap_bytes': inline_cap_bytes,
        **tool_read,
        'capacity_warnings': warnings,
        'suggested_shards': shards,
    }


_CLIENT_SUPPORTED_NATIVE_CHANNELS = {
    'agy': frozenset({'native_subagent', 'native_workflow', 'native_swarm'}),
    'codex': frozenset({'native_subagent'}),
    'claude': frozenset({'native_subagent'}),
    'dsh': frozenset(),
}

_TOOL_READ_CAPACITY_FIELDS = ('estimated_tool_read_chunks', 'non_inline_bytes', 'exceeds_tool_read_budget')


def _infer_model_family(prefix, model_str=''):
    text = str(model_str or '').strip().lower()
    if 'deepseek' in text or re.search(r'(?:^|[-_:])ds(?:[-_:]|$)', text):
        return 'deepseek'
    if 'gemini' in text or any(tok in text for tok in ('carbon', 'neon', 'hydrogen', 'argon')):
        return 'gemini'
    if text.startswith('gpt') or any(tok in text for tok in ('astra', 'sol', 'terra', 'luna')):
        return 'openai_gpt'
    if any(tok in text for tok in ('claude', 'opus', 'sonnet', 'haiku')):
        return 'anthropic_claude'
    if 'kimi' in text or re.search(r'(?:^|[-_:])k\d', text):
        return 'kimi'
    return {'agy': 'gemini', 'codex': 'openai_gpt', 'dsh': 'deepseek'}.get(prefix, '')


def _plan_stream_details(args, stream, profile, prefix, channel, *, options=None):
    if options is None:
        options = _dispatch_options(args, stream['kind'], {**stream, 'channel': channel})
    native = options['plane'] == 'native'
    readonly = stream['kind'] not in ('code', 'gate')
    scopes = _scope_patterns(stream.get('write_scope', getattr(args, 'write_scope', [])))
    if not readonly and not scopes:
        try:
            tgt = Path(stream['target']).expanduser().resolve()
            if tgt.is_file():
                scopes = [tgt.name]
        except OSError:
            pass
    verify_cmd = stream.get('verify_cmd', getattr(args, 'verify_cmd', '')) or ''
    access = '只读' if readonly else '写入范围：' + (', '.join(scopes) or '未声明') + '；验收命令：' + (verify_cmd or '未声明')
    if native:
        explicit_iso = ''
        effective_iso = 'native_host'
        hooks_active = prefix != 'dsh'
    else:
        iso_mode, iso_explicit = _effective_isolation(prefix, options['isolation'], clean_room=options['clean_room'])
        _validate_isolation(prefix, iso_mode, readonly)
        explicit_iso = iso_mode if iso_explicit else ''
        effective_iso = iso_mode
        hooks_active = prefix != 'dsh' and iso_mode != 'clean_room'
    capacity = profile.get('capacity', {})
    model_val = profile.get('model')
    model_disp = stream.get('model_display') if native else str(model_val or '未声明')
    return {**stream, **options, 'client': prefix,
            'subtask': stream.get('subtask') or getattr(args, 'workflow_goal', '')
                       or getattr(args, 'user_prompt', '') or '检查目标',
            'agent_type': stream.get('agent_type') or getattr(args, 'agent_type', '') or ('self' if native else 'readonly-collaborator'),
            'model': model_val, 'model_display': model_disp,
            'model_family': _infer_model_family(prefix, model_val or model_disp),
            'context_window': capacity.get('selected_window_tokens'),
            'headless': not native, 'isolation': explicit_iso,
            'ephemeral': options['clean_room'] or stream.get('ephemeral', False),
            'effective_isolation': effective_iso, 'hooks_active': hooks_active, 'access_mode': access,
            'write_scope': scopes, 'verify_cmd': verify_cmd,
            'inline_readonly': False if native or not readonly else bool(stream.get('inline_readonly', getattr(args, 'inline_readonly', True))),
            'receipt_location': stream.get('receipt_location') or getattr(args, 'receipt_location', '')
                                or f'执行回执 streams[{stream["stream_id"]}].invocation（执行后生成）'}


def _check_plan_read_budget(cap_assess, *, sid, target, tokens, profile, allow_over_budget):
    if allow_over_budget:
        return
    suggested_shards = cap_assess.get('suggested_shards') or []
    if cap_assess['over_context_window']:
        shard_note = f'（已生成 {len(suggested_shards)} 组建议分片）' if suggested_shards else ''
        raise HarnessError(
            f'流 {sid}（{profile.get("spec")}）显式只读文件估算约 {tokens} tokens，'
            f'超出模型声明上下文窗口 {cap_assess["context_window"]} tokens{shard_note}；'
            '请按 suggested_shards 拆分为多批/多流执行，改用更大窗口引擎，'
            '或仅确认抽查时显式传 --allow-over-budget / allow_over_budget: true',
            'over_context_window',
            stream_id=sid, engine=profile.get('spec'), model=profile.get('model'), estimated_tokens=tokens,
            context_window=cap_assess['context_window'], input_budget_tokens=cap_assess['input_budget_tokens'],
            explicit_bytes=cap_assess['explicit_bytes'], suggested_shards=suggested_shards,
            capacity_warnings=cap_assess['capacity_warnings'], allow_override_flag='--allow-over-budget',
            **{key: cap_assess[key] for key in _TOOL_READ_CAPACITY_FIELDS},
        )
    exceeds_tool_budget = cap_assess.get('exceeds_tool_read_budget', False)
    if cap_assess.get('over_input_budget') or exceeds_tool_budget:
        raise HarnessError(
            f'流 {sid} 超出安全输入预算或工具读取预算，请先生成分片计划',
            'over_input_budget_requires_sharding',
            stream_id=sid, estimated_tokens=tokens, input_budget_tokens=cap_assess['input_budget_tokens'],
            exceeds_tool_read_budget=exceeds_tool_budget, suggested_shards=suggested_shards,
            suggested_read_plan_cmd=f'cae_harness.py read-plan --target "{target}" --emit-spec shards.json',
        )


def _resolve_plan_streams(args, streams, backends):
    stream_options = [
        _dispatch_options(args, stream.get('kind') or args.kind, stream) if isinstance(stream, dict) else {}
        for stream in streams
    ]
    _validate_wave_dependencies(streams, stream_options=stream_options)
    resolved, switched = [], False
    metrics_cache = {}
    explicit_stream_backends = set()
    if len(streams) > 1:
        for item in streams:
            if not isinstance(item, dict):
                continue
            raw_eng = item.get('requested_engine', item.get('engine'))
            if isinstance(raw_eng, str) and raw_eng.strip():
                eng_stripped = raw_eng.strip()
                if not eng_stripped.lower().startswith('role:'):
                    try:
                        eng_prefix, _ = _engine_parts(eng_stripped)
                    except HarnessError:
                        eng_prefix = ''
                    if eng_prefix:
                        explicit_stream_backends.add(eng_prefix)
    heterogeneous_explicit_streams = len(explicit_stream_backends) >= 2
    for index, (original, options) in enumerate(zip(streams, stream_options), 1):
        stream = dict(original)
        stream.pop('suggested_shards', None)
        override_engine = bool(stream.pop('_override_engine', False))
        override_tier = bool(stream.pop('_override_tier', False))
        orig_tier_before_override = stream.pop('_orig_tier', '')
        is_persisted_stream = 'execution_profile' in stream
        for str_field in ('target', 'engine', 'model', 'subtask', 'agent_type'):
            if str_field in stream:
                val = stream[str_field]
                if val is None and str_field == 'model' and is_persisted_stream:
                    continue
                if not isinstance(val, str):
                    raise HarnessError(f'工作流字段 {str_field} 必须为字符串')
        for opt_str_field in ('requested_engine', 'requested_model'):
            if opt_str_field in stream and stream[opt_str_field] is not None and not isinstance(stream[opt_str_field], str):
                raise HarnessError(f'工作流字段 {opt_str_field} 必须为字符串')
        if 'tier' in stream:
            if not isinstance(stream['tier'], str) or (stream['tier'] and stream['tier'] not in TIER_CHOICES):
                raise HarnessError(f'工作流 tier 无效: {stream["tier"]!r}')
        if 'isolation' in stream and stream['isolation'] is not None:
            if not isinstance(stream['isolation'], str) or (stream['isolation'] and stream['isolation'].strip().lower() not in ISOLATION_CHOICES):
                raise HarnessError(f'工作流 isolation 无效: {stream["isolation"]!r}')
        sid = str(stream.get('stream_id') or f'S{index}')
        target = Path(stream.get('target') or args.target).expanduser().resolve()
        if not target.exists():
            raise HarnessError(f'工作流目标不存在: {target}')
        kind = stream.get('kind') or args.kind
        if kind not in ('review', 'math', 'code', 'gate', 'polish', 'direction'):
            raise HarnessError('工作流 kind 无效')
        if 'result_schema' in stream and (kind != 'review' or stream['result_schema'] != 'structured_review'):
            raise HarnessError('result_schema 仅支持 review 流的 structured_review 结构', 'spec_invalid', stream_id=sid)
        if _positive_int(stream.get('timeout', args.timeout)) is None:
            raise HarnessError('工作流 timeout 必须为正整数')
        for opt_to_field in ('verify_timeout', 'verify_stall_timeout', 'stream_wall_timeout', 'smoke_timeout'):
            if opt_to_field in stream and stream[opt_to_field] is not None:
                if _positive_int(stream[opt_to_field]) is None:
                    raise HarnessError(f'工作流 {opt_to_field} 必须为正整数', 'spec_invalid', stream_id=sid)
                stream[opt_to_field] = _positive_int(stream[opt_to_field])
            elif getattr(args, opt_to_field, None) is not None and kind in ('code', 'gate'):
                stream[opt_to_field] = _positive_int(getattr(args, opt_to_field))
        smoke_cmd = stream.get('smoke_cmd', getattr(args, 'smoke_cmd', ''))
        if not isinstance(smoke_cmd, str):
            raise HarnessError('工作流 smoke_cmd 必须为字符串', 'spec_invalid', stream_id=sid)
        if smoke_cmd.strip() or 'smoke_cmd' in stream:
            stream['smoke_cmd'] = smoke_cmd.strip()
        if 'verify_ephemeral_globs' in stream and stream['verify_ephemeral_globs'] is not None:
            raw_ephem = stream['verify_ephemeral_globs']
            if not isinstance(raw_ephem, list) or any(not isinstance(g, str) or not g.strip() for g in raw_ephem):
                raise HarnessError('工作流 verify_ephemeral_globs 必须为非空字符串列表', 'spec_invalid', stream_id=sid)
            cleaned_ephem = []
            for g in raw_ephem:
                gn = g.strip().replace('\\', '/').lstrip('./')
                if not gn or gn in ('*', '**', '**/*', '.') or '..' in gn.split('/') or gn.startswith('/'):
                    raise HarnessError(f'工作流 verify_ephemeral_globs 禁止宽通配或越界路径: {g!r}', 'spec_invalid', stream_id=sid)
                cleaned_ephem.append(gn)
            stream['verify_ephemeral_globs'] = cleaned_ephem
        wave = stream.get('wave', 1)
        ephemeral = stream.get('ephemeral', getattr(args, 'ephemeral', False))
        run_on_upstream_failure = stream.get('run_on_upstream_failure', False)
        allow_over_budget = stream.get('allow_over_budget', False)
        if type(ephemeral) is not bool or type(run_on_upstream_failure) is not bool or type(allow_over_budget) is not bool:
            raise HarnessError('工作流 ephemeral、run_on_upstream_failure 与 allow_over_budget 必须为布尔值')
        allow_over_budget = allow_over_budget or getattr(args, 'allow_over_budget', False)
        if not is_persisted_stream or 'files_explicit' not in stream:
            stream['files_explicit'] = bool(stream.get('files', getattr(args, 'files', [])))
        files, negative, contract = _input_envelope(args, target, stream)
        has_explicit_stream_refs = ('ref_files' in stream and stream['ref_files'] is not None)
        if has_explicit_stream_refs and not isinstance(stream['ref_files'], (list, tuple, str, Path)):
            raise HarnessError(f'工作流 ref_files 必须为路径列表: {stream["ref_files"]!r}', 'invalid_ref_file')
        stream_ref_files = _resolve_ref_files(args, stream)
        stream.update(files=files, negative_scope_files=negative, env_contract=contract,
                      wave=wave, ephemeral=ephemeral, run_on_upstream_failure=run_on_upstream_failure,
                      allow_over_budget=allow_over_budget)
        if stream_ref_files:
            stream['ref_files'] = list(stream_ref_files)
        elif has_explicit_stream_refs:
            # 保留显式声明的空参考列表，防止 batch 二次解析时错误继承全局 --ref-files。
            stream['ref_files'] = []
        elif 'ref_files' in stream:
            stream.pop('ref_files', None)
        channel = options['channel']
        readonly = kind not in ('code', 'gate')
        user_text = getattr(args, 'user_prompt', '')
        text = user_text or stream.get('subtask', '')
        requested = stream.get('requested_engine', stream.get('engine')) or args.engine
        requested_model = stream.get('requested_model', stream.get('model', getattr(args, 'model', ''))) or ''
        stream_write_scope = stream.get('write_scope', getattr(args, 'write_scope', None))
        if kind in ('code', 'gate'):
            stream_write_scope = stream['write_scope'] = _stream_write_scopes(stream_write_scope)
            verify_cmd = stream.get('verify_cmd', getattr(args, 'verify_cmd', ''))
            if stream.get('verify_ephemeral_globs') and negative:
                fold_ephem = os.name == 'nt' or target.as_posix().startswith('/mnt/')
                for eg in stream['verify_ephemeral_globs']:
                    if _scope_matches(eg, negative, fold_ephem) or any(
                        _scope_globs_overlap(eg.casefold() if fold_ephem else eg, ng.casefold() if fold_ephem else ng)
                        for ng in negative
                    ):
                        raise HarnessError(
                            f'工作流 verify_ephemeral_globs ({eg!r}) 不可与 negative_scope_files 重叠',
                            'spec_invalid', stream_id=sid,
                        )
            if verify_cmd:
                plan_root = target if target.is_dir() else target.parent
                if options['worktree'] != 'in_place' and getattr(args, 'subcommand', 'plan') == 'plan':
                    _check_verify_cmd_portability(verify_cmd, plan_root)
                eff_scopes = stream_write_scope
                if target.is_file() and not eff_scopes:
                    eff_scopes = [target.relative_to(plan_root).as_posix()]
                if eff_scopes:
                    _protect_verification_inputs(verify_cmd, plan_root, eff_scopes)
            if stream.get('smoke_cmd') and options['worktree'] != 'in_place' and getattr(args, 'subcommand', 'plan') == 'plan':
                _check_verify_cmd_portability(stream['smoke_cmd'], target if target.is_dir() else target.parent)
        else:
            verify_cmd = ''
        stream_line_ranges = stream.get('file_line_ranges') if isinstance(stream.get('file_line_ranges'), dict) else None
        effective_plan_line_ranges = stream_line_ranges if kind not in ('code', 'gate') else None
        count, tokens = _target_metrics(
            target.parent if files and target.is_file() else target,
            stream.get('subtask', '') + _input_contract(files, negative, contract),
            write_scope=files or (stream_write_scope if kind in ('code', 'gate') else None),
            cache=metrics_cache,
            file_line_ranges=effective_plan_line_ranges,
        )
        if channel != 'cae_harness_headless':
            caller = resolve_caller(stream.get('caller') or args.caller)
            prefix = 'agy' if caller == 'antigravity' else caller
            if prefix not in ('codex', 'agy', 'claude', 'dsh'):
                raise HarnessError('原生通道必须指定或识别 caller 客户端')
            supported_native = _CLIENT_SUPPORTED_NATIVE_CHANNELS.get(prefix, frozenset())
            if channel not in supported_native:
                allowed_txt = (
                    '、'.join(sorted(supported_native))
                    if supported_native
                    else '无标准原生子代理通道（仅 cordis_plugin_bundle 或 cae_harness_headless）'
                )
                raise HarnessError(f'客户端 {prefix} 不支持原生通道 {channel}（该端支持：{allowed_txt}）')
            info = backends.get(prefix, {})
            raw_requested_model = requested_model
            native_agent_type = stream.get('agent_type') or getattr(args, 'agent_type', '') or 'self'
            raw_tier_arg = stream.get('tier') or args.tier
            if override_tier:
                sub_sample = stream.get('subtask', '')
                tier, tier_reason = select_task_tier(
                    raw_tier_arg, kind,
                    '' if sub_sample == user_text else sub_sample, count, tokens,
                )
            else:
                tier, tier_reason = _resolve_effective_tier(raw_tier_arg, kind, user_text, text,
                                                            file_count=count, estimated_tokens=tokens)
            swarm_model, swarm_display, swarm_tier = (None, None, None)
            inh_model, _, home, config = _native_plan_model(prefix, info, 'inherit', agent_type=native_agent_type)
            if (channel == 'native_swarm' and not raw_requested_model
                    and not _extract_prompt_model_hint(user_text)):
                explicit_swarm_tier = (
                    tier if (override_tier or raw_tier_arg not in ('', 'auto')
                             or tier_reason.startswith(('user_description_', 'economy_')))
                    else ''
                )
                if override_tier and raw_tier_arg == 'auto' and not tier_reason.startswith(('user_description_', 'economy_')):
                    explicit_swarm_tier = ''
                swarm_model, swarm_display, swarm_tier = _native_swarm_worker_model(
                    prefix, info, kind, explicit_swarm_tier, parent_model=inh_model or '',
                )
            if swarm_model:
                model, display = swarm_model, swarm_display
                tier = swarm_tier or tier
                requested_model = ''
                profile_source = 'native_swarm_worker_profile'
            else:
                requested_model = raw_requested_model or 'inherit'
                model, display, home, config = _native_plan_model(prefix, info, requested_model, agent_type=native_agent_type)
                profile_source = 'native_frontend_config'
            record = _exact_model_record(info.get('models', []), model) if model else {}
            capacity = _execution_budget(prefix, info, record or {})
            if prefix == 'codex' and model and model == config.get('model'):
                capacity['selected_window_tokens'] = (_positive_int(config.get('model_context_window'))
                                                     or capacity['selected_window_tokens'])
            engine = prefix + ':' + (model or 'default')
            profile = {'spec': engine, 'model': model, 'tier': tier, 'capacity': capacity,
                       'profile_source': profile_source}
            native_cfg = _native_agent_profile(prefix)
            if native_cfg:
                profile['native_agent_profile'] = native_cfg
            quota = inspect_backend_quota_and_availability(prefix, info, model,
                                                            redact_usage=getattr(args, 'redact', False),
                                                            ignore_cooldown=getattr(args, 'retry_quota', False))
            cap_assess = _plan_capacity_assessment(
                target, files, kind not in ('code', 'gate'), channel, False, profile, tokens,
                prefix=prefix, file_line_ranges=effective_plan_line_ranges,
                write_scope=stream_write_scope if kind in ('code', 'gate') else None,
                verify_cmd=verify_cmd,
            )
            if readonly:
                _check_plan_read_budget(cap_assess, sid=sid, target=target, tokens=tokens,
                                        profile=profile, allow_over_budget=allow_over_budget)
            log_dir = home / ('sessions' if prefix == 'codex' else 'projects' if prefix == 'claude' else 'antigravity' if prefix == 'agy' else 'sessions')
            stream_stall_t = _positive_int(stream.get('stall_timeout') or getattr(args, 'stall_timeout', None))
            chosen = {**{k: v for k, v in stream.items() if k != 'quota_warning'},
                      'stream_id': sid, 'target': str(target), 'kind': kind, 'caller': caller,
                      'requested_engine': requested, 'engine': engine, 'tier': tier, 'requested_model': requested_model,
                      'model_display': display, 'timeout': int(stream.get('timeout', args.timeout)),
                      **({'stall_timeout': stream_stall_t} if stream_stall_t else {}),
                      'execution_profile': profile, 'file_count': count, 'estimated_tokens': tokens,
                      'input_budget_tokens': cap_assess['input_budget_tokens'],
                      'budget_utilization_ratio': cap_assess['budget_utilization_ratio'],
                      'over_input_budget': cap_assess['over_input_budget'],
                      'over_context_window': cap_assess['over_context_window'],
                      'exceeds_inline_cap': cap_assess['exceeds_inline_cap'],
                      'writable_granularity_warning': cap_assess['writable_granularity_warning'],
                      'non_resumable_timeout_risk': cap_assess['non_resumable_timeout_risk'],
                      'writable_existing_files': cap_assess['writable_existing_files'],
                      'writable_new_files': cap_assess['writable_new_files'],
                      'explicit_bytes': cap_assess['explicit_bytes'],
                      'inline_cap_bytes': cap_assess['inline_cap_bytes'],
                      'capacity_warnings': cap_assess['capacity_warnings'],
                      **({'suggested_shards': cap_assess['suggested_shards']} if cap_assess['suggested_shards'] else {}),
                      **quota}
            chosen['receipt_location'] = (stream.get('receipt_location') or getattr(args, 'receipt_location', '')
                                          or str(log_dir) + '（具体子代理日志由原生客户端分配）')
            resolved.append(_plan_stream_details(args, chosen, profile, prefix, channel, options=options))
            continue
        locked_tier_model = False
        if override_tier and not override_engine and stream.get('engine'):
            orig_prefix, _ = _engine_parts(stream['engine'])
            orig_model = stream.get('model') or ''
            orig_tier = orig_tier_before_override or (stream.get('execution_profile') or {}).get('tier') or 'max'
            orig_prof_src = (stream.get('execution_profile') or {}).get('profile_source')
            orig_check_text = text
            if orig_prof_src and orig_prof_src != 'prompt_fuzzy_model' and _extract_prompt_model_hint(orig_check_text):
                orig_check_text = stream.get('subtask', '') if not _extract_prompt_model_hint(stream.get('subtask', '')) else ''
            orig_model_still_current = False
            if orig_model:
                try:
                    orig_prof_check = resolve_execution_profile(
                        backends, stream['engine'], orig_tier, orig_check_text, kind, tokens,
                    )
                    orig_model_still_current = (
                        not orig_prof_check.get('execution_blocked_reason')
                        and orig_prof_check.get('model') == orig_model
                    )
                except HarnessError:
                    orig_model_still_current = False
            if orig_model_still_current:
                if orig_prefix == 'agy':
                    cand_family = _agy_slug_tier(orig_model)[0]
                    if cand_family and any(
                        _agy_slug_tier(m.get('slug'))[0] == cand_family
                        for m in backends.get('agy', {}).get('models', [])
                    ):
                        requested = f'agy:{cand_family}'
                        requested_model = ''
                        locked_tier_model = True
                    else:
                        requested_model = orig_model
                        locked_tier_model = True
                else:
                    requested_model = orig_model
                    locked_tier_model = True
        stream_has_explicit_backend = (
            heterogeneous_explicit_streams
            and isinstance(requested, str)
            and bool(requested.strip())
            and not requested.strip().lower().startswith('role:')
        )
        lock_stream_engine = override_engine or locked_tier_model or stream_has_explicit_backend
        eff_user_engine = '' if lock_stream_engine else user_text
        eff_text_engine = (
            (stream.get('subtask', '') if not _extract_prompt_model_hint(stream.get('subtask', '')) else '')
            if (override_engine or locked_tier_model)
            else (stream.get('subtask', '') if stream_has_explicit_backend else text)
        )
        excluded = set()
        last_error = None
        last_over_window_exc = None
        chosen = None
        stream_switched = False
        auto_route = (not _extract_prompt_backend_hint(eff_user_engine) and not _extract_prompt_model_hint(eff_user_engine)
                      and (not requested or requested.startswith('role:')) and not requested_model)
        req_iso_for_route = _normalize_isolation(options['isolation'], clean_room=options['clean_room'])
        caller = resolve_caller(args.caller)
        clean_room = options['clean_room']
        allow_nested = options['allow_nested_headless_agy']
        request = _prompt_engine_spec(backends, eff_user_engine) if eff_user_engine else None
        _check_requested_headless_backend(request or requested, eff_user_engine or eff_text_engine,
                                          caller, clean_room, allow_nested)

        def select(route_backends):
            return choose_engine(route_backends, caller, requested, eff_text_engine, eff_user_engine,
                                 ignore_cooldown=getattr(args, 'retry_quota', False),
                                 isolation=req_iso_for_route if auto_route else '')

        while len(excluded) < len(backends):
            available = {key: info for key, info in backends.items() if key not in excluded}
            engine = ''
            try:
                engine = _select_headless_route(select, available, caller, clean_room, allow_nested)
                model = requested_model
                if model and model != 'inherit' and not _extract_prompt_model_hint(eff_user_engine) and not excluded:
                    engine = _engine_parts(engine)[0] + ':' + model
                if override_tier:
                    sub_sample = stream.get('subtask', '')
                    tier, _ = select_task_tier(
                        stream.get('tier') or args.tier, kind,
                        '' if sub_sample == user_text else sub_sample, count, tokens, engine=engine,
                    )
                else:
                    eff_user_tier = '' if override_engine else user_text
                    eff_text_tier = eff_text_engine if override_engine else text
                    tier, _ = _resolve_effective_tier(stream.get('tier') or args.tier, kind, eff_user_tier, eff_text_tier, engine,
                                                      file_count=count, estimated_tokens=tokens)
                profile = resolve_execution_profile(available, engine, tier, eff_text_engine, kind, tokens)
                _require_execution_profile(profile)
                eff_profile_tier = profile.get('tier') or tier
                prefix, _ = _engine_parts(engine)
                eff_readonly = readonly
                eff_inline_ro = False if (channel != 'cae_harness_headless' or not eff_readonly) else bool(
                    stream.get('inline_readonly', getattr(args, 'inline_readonly', True))
                )
                _check_writable_transport(target if target.is_dir() else target.parent, backends[prefix], eff_readonly)
                _check_readonly_inline_transport(prefix, backends[prefix], eff_readonly, eff_inline_ro)
                stream_iso_mode, _ = _effective_isolation(prefix, options['isolation'], clean_room=clean_room)
                _validate_isolation(prefix, stream_iso_mode, readonly=eff_readonly)
                quota = inspect_backend_quota_and_availability(prefix, backends[prefix], profile['model'],
                                                                redact_usage=getattr(args, 'redact', False),
                                                                ignore_cooldown=getattr(args, 'retry_quota', False))
                if not quota['currently_available']:
                    last_error = quota['unavailable_reason']
                    if not auto_route:
                        raise HarnessError('指定通道不可用：' + str(last_error), last_error, stream_id=sid)
                    excluded.add(prefix)
                    stream_switched = True
                    continue
                cap_assess = _plan_capacity_assessment(
                    target, files, eff_readonly, channel, eff_inline_ro, profile, tokens,
                    prefix=prefix, file_line_ranges=effective_plan_line_ranges,
                    write_scope=stream_write_scope if kind in ('code', 'gate') else None,
                    verify_cmd=verify_cmd,
                )
                if eff_readonly:
                    _check_plan_read_budget(cap_assess, sid=sid, target=target, tokens=tokens,
                                            profile=profile, allow_over_budget=allow_over_budget)
                stream_stall_t = _positive_int(stream.get('stall_timeout') or getattr(args, 'stall_timeout', None))
                use_compact_plan = _should_use_paper_compact_schema(
                    args, target, files, eff_readonly, kind, stream=stream,
                )
                chosen = {**{k: v for k, v in stream.items() if k != 'quota_warning'},
                          'stream_id': sid, 'target': str(target), 'kind': kind,
                          'requested_engine': requested, 'requested_model': requested_model, 'engine': engine, 'tier': eff_profile_tier,
                          'timeout': int(stream.get('timeout') or args.timeout),
                          **({'stall_timeout': stream_stall_t} if stream_stall_t else {}),
                          **({'compact_findings': True} if use_compact_plan else ({'full_prose': True} if getattr(args, 'full_prose', False) else {})),
                          'execution_profile': profile,
                          'file_count': count, 'estimated_tokens': tokens,
                          'input_budget_tokens': cap_assess['input_budget_tokens'],
                          'budget_utilization_ratio': cap_assess['budget_utilization_ratio'],
                          'over_input_budget': cap_assess['over_input_budget'],
                          'over_context_window': cap_assess['over_context_window'],
                          'exceeds_inline_cap': cap_assess['exceeds_inline_cap'],
                          'writable_granularity_warning': cap_assess['writable_granularity_warning'],
                          'non_resumable_timeout_risk': cap_assess['non_resumable_timeout_risk'],
                          'writable_existing_files': cap_assess['writable_existing_files'],
                          'writable_new_files': cap_assess['writable_new_files'],
                          'explicit_bytes': cap_assess['explicit_bytes'],
                          'inline_cap_bytes': cap_assess['inline_cap_bytes'],
                          **{key: cap_assess[key] for key in _TOOL_READ_CAPACITY_FIELDS},
                          'capacity_warnings': cap_assess['capacity_warnings'],
                          **({'suggested_shards': cap_assess['suggested_shards']} if cap_assess['suggested_shards'] else {}),
                          **quota}
                break
            except HarnessError as exc:
                if exc.status in ('same_client_headless_nested_blocked', 'clean_room_violation',
                                  'over_input_budget_requires_sharding'):
                    raise
                last_error = exc.status
                if exc.status == 'over_context_window':
                    last_over_window_exc = exc
                if not auto_route:
                    raise
                if engine:
                    prefix, _ = _engine_parts(engine)
                    if prefix not in excluded:
                        excluded.add(prefix)
                        stream_switched = True
                        continue
                break
        if chosen is None:
            if last_over_window_exc is not None:
                raise last_over_window_exc
            raise HarnessError('二次检查门未找到可用通道', last_error or 'failed', stream_id=sid)
        policy = _enforce_human_locks(engine, writable=kind in ('code', 'gate'), channel=channel)
        if policy and kind == 'gate' and policy['max_rounds'] is not None and _positive_int(chosen.get('max_rounds')):
            chosen['max_rounds'] = min(_positive_int(chosen['max_rounds']), policy['max_rounds'])
        switched |= stream_switched and (not original.get('execution_profile')
                                        or engine != original.get('engine')
                                        or profile['model'] != original.get('model'))
        resolved.append(_plan_stream_details(args, chosen, profile, prefix, channel, options=options))
    return resolved, switched


def _format_card_detail_link(detail_path):
    clean = str(detail_path or '').replace('\r\n', '\n').replace('\r', ' ').replace('\n', ' ').strip()
    if not clean:
        return ''
    name = re.split(r'[/\\]', clean.rstrip('/\\'))[-1] or clean
    if clean.startswith('<'):
        return clean
    posix = clean.replace('\\', '/')
    encoded = (
        posix.replace('%', '%25')
        .replace(' ', '%20')
        .replace('(', '%28')
        .replace(')', '%29')
        .replace('[', '%5B')
        .replace(']', '%5D')
        .replace('#', '%23')
        .replace('?', '%3F')
    )
    if re.match(r'^[A-Za-z]:/', posix):
        uri = 'file:///' + encoded
    elif posix.startswith('//'):
        uri = 'file:' + encoded
    elif posix.startswith('/'):
        uri = 'file://' + encoded
    else:
        return clean
    return f'[{name}]({uri})'


def _render_plan(ticket):
    columns = ['流号', '子任务与范围', '通道', '客户端及子代理类型', '模型名字', '挡位', '上下文窗口',
               '是否无头', '是否净室', '访问模式、写入范围与验收命令', '内联与超时', '当前是否可用',
               '本机配置额度类型与当前状态', '回执或子代理日志位置']
    rows = ['| 流号 | 通道与执行端 | 模型与挡位 | 可用性与额度状态 |',
            '| --- | --- | --- | --- |']
    details = []

    def _clean_text(value):
        return str(value).replace('\r\n', '\n').replace('\r', ' ')

    def _cell(value):
        return _clean_text(value).replace('|', r'\|').replace('\n', ' ')

    def row(values):
        return '| ' + ' | '.join(_cell(value) for value in values) + ' |'

    yes_no = lambda value: '是' if value else '否'
    family_clients = {}
    for stream in ticket['streams']:
        fam = stream.get('model_family') or _infer_model_family(stream.get('client', ''), stream.get('model') or stream.get('model_display') or '')
        if fam and stream.get('client'):
            family_clients.setdefault(fam, set()).add(stream['client'])
    same_family_pairs = [
        f'{fam}（{" + ".join(sorted(clients))}）'
        for fam, clients in sorted(family_clients.items())
        if len(clients) >= 2
    ]
    same_family_warning = (
        '⚠ 跨端同族提示：多路流虽跨客户端但共享同一模型家族 ' + '、'.join(same_family_pairs) + '，不构成异源模型独立复核'
        if same_family_pairs else ''
    )
    if same_family_warning:
        ticket['cross_client_same_family_warning'] = same_family_warning
    else:
        ticket.pop('cross_client_same_family_warning', None)
    for stream in ticket['streams']:
        available = yes_no(stream['currently_available'])
        if stream.get('unavailable_reason'):
            available += '（' + stream['unavailable_reason'] + '）'
        eff_iso = stream.get('effective_isolation') or (
            'native_host' if not stream.get('headless') else (
                'clean_room' if stream['clean_room'] else (
                    stream.get('isolation') or ('no_skills' if stream.get('client') == 'agy' else 'full')
                )
            )
        )
        if not stream.get('headless'):
            clean_room_cell = '否（无生命周期钩子/原生文件沙箱）' if stream.get('client') == 'dsh' else '否'
        elif stream['clean_room']:
            clean_room_cell = '是'
        elif stream.get('client') == 'dsh':
            clean_room_cell = f'否（隔离：{eff_iso}；无生命周期钩子/原生文件沙箱）'
        elif stream.get('isolation') in ('full', 'no_skills', 'hooks_only'):
            clean_room_cell = f'否（隔离：{stream["isolation"]}）'
        elif stream.get('client') == 'agy' and eff_iso == 'no_skills':
            clean_room_cell = '否（隔离：no_skills）'
        else:
            clean_room_cell = '否'
        headless_cell = yes_no(stream['headless'])
        window_cell = str(stream['context_window']) + ' tokens' if stream['context_window'] else '未声明'
        if stream.get('over_context_window') or stream.get('over_input_budget'):
            est_tok = stream.get('estimated_tokens')
            budget_tok = stream.get('input_budget_tokens')
            shard_cnt = len(stream.get('suggested_shards') or ())
            tag = '超声明窗口' if stream.get('over_context_window') else '超安全预算'
            window_cell += f'（估算 {est_tok} / 安全预算 {budget_tok} tokens；⚠ {tag}'
            if shard_cnt:
                window_cell += f'，建议拆 {shard_cnt} 片'
            window_cell += '）'
        inline_cell = '内联：' + yes_no(stream['inline_readonly']) + '；超时：' + str(stream['timeout']) + ' 秒'
        if stream.get('exceeds_inline_cap') and stream.get('explicit_bytes'):
            cap_kib = (stream.get('inline_cap_bytes') or _inline_readonly_cap_bytes(stream.get('client'))) // 1024
            inline_cell += f'（⚠ 显式文件 {stream["explicit_bytes"] / 1024:.1f} KiB > {cap_kib} KiB 内联上限，超限文件将分页读取）'
        values = [stream['stream_id'], stream.get('subtask', '') + '；范围：' + stream['target'],
                  _PLAN_CHANNEL_LABELS[stream['channel']] + ' (' + stream['channel'] + ')',
                  stream['client'] + '；' + stream['agent_type'], stream['model_display'], stream['tier'],
                  window_cell,
                  headless_cell, clean_room_cell, stream['access_mode'],
                  inline_cell,
                  available, stream['quota_scheme'] + '；' + stream['quota_summary'], stream['receipt_location']]
        rows.append(row([values[0], values[2] + '；' + values[3], values[4] + '；' + values[5],
                         values[11] + '；' + values[12]]))
        details += ['', '#### 流 ' + _clean_text(stream['stream_id']).replace('\n', ' ') + '（14 项完整参数明细）', '',
                    '| 序号 | 参数项 | 当前值 |', '| --- | --- | --- |']
        details.extend(row([index, name, value]) for index, (name, value) in enumerate(zip(columns, values), 1))
        if stream.get('quota_warning'):
            details += ['', '**额度预警**：', f'- {_clean_text(stream["quota_warning"])}']
        if stream.get('capacity_warnings'):
            details += ['', '**容量与内联预警**：']
            details.extend(f'- {_clean_text(warn)}' for warn in stream['capacity_warnings'])
        if stream.get('suggested_shards'):
            details += ['', '**建议分片（按单分片预算与内联上限切分）**：']
            for sh in stream['suggested_shards']:
                file_list = ', '.join(_clean_text(f) for f in sh.get('files', []))
                single_flag = '（单文件超安全预算）' if sh.get('exceeds_single_file_budget') else ''
                if sh.get('required_file_segments'):
                    single_flag += f'（单文件须细分，至少 {sh["required_file_segments"]} 段）'
                details.append(
                    f'- 分片 {sh["shard_id"]}（{sh["file_count"]} 文件，约 {sh["estimated_bytes"] / 1024:.1f} KiB / '
                    f'{sh["estimated_tokens"]} tokens{single_flag}）：{file_list}'
                )
    if same_family_warning:
        details += ['', f'**异源独立性提醒**：{same_family_warning}']
    if any(s.get('headless') for s in ticket['streams']):
        details += ['', '**执行模式边界**：外部跨端通道仅支持无头子进程（外部有头由架构排除）；生效隔离与钩子状态见各流明细。']
    overview_markdown = '\n'.join(rows)
    rows.extend(details)
    ledger = ticket.get('capability_ledger', {})
    status = _clean_text(ticket.get('status') or 'PENDING').strip() or 'PENDING'
    tid_clean = _clean_text(ticket['ticket_id']).replace('\n', ' ')
    if status == 'PENDING':
        popup_footer = '\n\n选项：① 批准当前计划（推荐）；② 微调引擎、挡位或超时后批准；③ 暂缓并交接。'
    elif status == 'APPROVED':
        popup_footer = f'\n\n当前状态：已批准（APPROVED），可按票据 {tid_clean} 执行（--ticket {tid_clean}）。'
    elif status == 'HANDED_OFF':
        popup_footer = '\n\n当前状态：已登记交接（HANDED_OFF）；新会话复核后可选：① 批准当前计划；② 微调引擎、挡位或超时后批准；③ 暂缓并交接。'
    else:
        popup_footer = f'\n\n当前状态：{status}。'
    ledger_line = (
        'capability_ledger 离线性能记录更新时间：在线刷新 ' + _clean_text(ledger.get('last_online_refresh_at'))
        + '；本机实测 ' + _clean_text(ledger.get('local_bench_verified_at'))
    )
    markdown = ('工作流背景：' + _clean_text(ticket['workflow_bg']) + '\n\n要做什么：' + _clean_text(ticket['workflow_goal'])
                + '\n\n预计后果：' + _clean_text(ticket['workflow_impact']) + '\n\n' + '\n'.join(rows)
                + '\n\n' + ledger_line
                + popup_footer
                + '\n\n票据：' + tid_clean + '；状态：' + status)
    ticket['human_popup_markdown'] = markdown
    persisted = bool(ticket.get('card_detail_file'))
    detail_link = _format_card_detail_link(ticket.get('card_detail_file') or '') if persisted else ''
    detail_ref = (
        f'\n完整 14 项参数明细：{detail_link}'
        if detail_link
        else '\n完整 14 项参数明细：尚未落盘（如需持久票据与明细链接请加 --save-ticket）'
    )
    same_family_block = (f'\n{same_family_warning}' if same_family_warning else '')
    quota_warnings = list(dict.fromkeys(
        _clean_text(s['quota_warning']).strip()
        for s in ticket['streams']
        if s.get('quota_warning')
    ))
    quota_warn_block = ('\n' + '\n'.join(f'⚠ {w}' for w in quota_warnings)) if quota_warnings else ''
    ticket['compact_summary_card'] = (
        '工作流背景：' + _clean_text(ticket['workflow_bg'])
        + '\n工作流目标：' + _clean_text(ticket['workflow_goal'])
        + '\n预计后果：' + _clean_text(ticket['workflow_impact'])
        + '\n\n' + overview_markdown
        + same_family_block
        + quota_warn_block
        + '\n\n' + ledger_line
        + detail_ref
        + popup_footer
        + '\n\n票据：' + tid_clean + '；状态：' + status
    )
    all_readonly = all(s.get('access_mode') == '只读' for s in ticket['streams'])
    mode_badge = '严格只读' if all_readonly else '含写入范围'
    stream_tags = '、'.join(
        f"{_clean_text(s['stream_id']).strip()} {_clean_text(s['client']).strip()}:{_clean_text(s['model_display']).strip()} ({_clean_text(s['tier']).strip()})"
        for s in ticket['streams']
    )
    unavailable_notes = [
        f"{_clean_text(s['stream_id']).strip()}:{_clean_text(s.get('unavailable_reason') or '不可用').strip()}"
        for s in ticket['streams']
        if not s.get('currently_available')
    ]
    quota_brief = ('不可用：' + '，'.join(unavailable_notes)) if unavailable_notes else '额度均可用'
    if quota_warnings:
        quota_brief += '；⚠ ' + '；'.join(quota_warnings)
    capacity_streams = [
        _clean_text(s['stream_id']).strip()
        for s in ticket['streams']
        if any(s.get(key) for key in ('over_input_budget', 'over_context_window', 'exceeds_inline_cap'))
    ]
    if capacity_streams:
        quota_brief += '；⚠ ' + '、'.join(capacity_streams) + ' 超安全预算或内联上限，见明细'
    paged_streams = [
        _clean_text(s['stream_id']).strip() for s in ticket['streams'] if s.get('exceeds_tool_read_budget')
    ]
    if paged_streams:
        quota_brief += '；⚠ ' + '、'.join(paged_streams) + ' 工具分页读取超预算，见明细'
    granularity_streams = [
        _clean_text(s['stream_id']).strip() for s in ticket['streams'] if s.get('writable_granularity_warning')
    ]
    if granularity_streams:
        quota_brief += '；⚠ ' + '、'.join(granularity_streams) + ' 可写文件粒度偏大，见明细'
    if same_family_warning:
        quota_brief += '；' + same_family_warning
    goal_one_line = re.sub(r'\s+', ' ', _clean_text(ticket['workflow_goal'])).strip()
    if len(goal_one_line) > 140:
        goal_one_line = goal_one_line[:137] + '...'
    if status == 'PENDING':
        action_line = f'**请确认**：回复 **「批准」** 启动；如需调整模型或挡位请直接说明，暂缓请回复「交接」（票据 `{tid_clean}`，状态：`{status}`）。'
    elif status == 'HANDED_OFF':
        action_line = f'**待接续确认**：已交接票据 `{tid_clean}`（状态：`{status}`），回复 **「批准」** 启动，或说明微调要求。'
    elif status == 'APPROVED':
        action_line = f'当前状态：已批准（`{status}`），绑定票据 `{tid_clean}` 执行。'
    else:
        action_line = f'票据：`{tid_clean}`；状态：`{status}`。'
    ticket['chat_brief'] = (
        f'**【待确认派工 · {mode_badge}】** {goal_one_line}（共 {len(ticket["streams"])} 路：{stream_tags}；{quota_brief}）。\n'
        f'- 完整总览与 14 项明细：{detail_link}\n'
        f'- {action_line}'
    ) if (persisted and detail_link) else ticket['compact_summary_card']
    resume_ref = ('\n恢复命令：plan --resume-ticket ' + tid_clean) if persisted else ''
    ticket['handoff_prompt_block'] = ('【新对话提示词】\n请接力以下完整工作流，先读取并复核票据，不要推测缺失内容。\n'
                                      + markdown + resume_ref)
    ticket['compact_handoff_prompt_block'] = (
        '【新对话提示词】\n请接力以下未决重负载工作流，先读取并复核磁盘票据与完整 14 项明细文件，不要推测缺失内容。\n'
        + ticket['compact_summary_card']
        + resume_ref
    ) if persisted else ticket['handoff_prompt_block']


def _compact_plan_stdout_view(ticket):
    """生成精简 stdout 视图：置顶 chat_brief 与 compact_summary_card，省略已落盘的 14 项长表与 execution_profile。"""
    detail_file = str(ticket.get('card_detail_file') or '')
    full_ticket_file = str(Path(detail_file).with_name(f"{ticket['ticket_id']}.json")) if detail_file else ''
    compact_streams = [
        {k: v for k, v in s.items() if k != 'execution_profile'} if isinstance(s, dict) else s
        for s in ticket.get('streams', [])
    ]
    view = {
        'ticket_id': ticket.get('ticket_id'),
        'status': ticket.get('status'),
        'is_heavy': ticket.get('is_heavy'),
        'stdout_view': 'compact',
        'card_detail_file': detail_file,
        'full_ticket_file': full_ticket_file,
        'chat_brief': ticket.get('chat_brief', ''),
        'compact_summary_card': ticket.get('compact_summary_card', ''),
    }
    if ticket.get('status') not in ('APPROVED', 'CANCELLED', 'SUPERSEDED'):
        view['compact_handoff_prompt_block'] = ticket.get('compact_handoff_prompt_block', '')
    for key in (
        'session_id', 'plan_hash', 'created_at', 'expires_at', 'user_prompt',
        'workflow_bg', 'workflow_goal', 'workflow_impact', 'capability_ledger',
        'superseded_ticket_ids',
    ):
        if key in ticket:
            view[key] = ticket[key]
    view['streams'] = compact_streams
    return view


def _supersede_overlapping_pending_tickets(approved_ticket, plan_dir):
    """批准票据后，将同会话、更早创建且通道存在交集的旧 PENDING/HANDED_OFF 票据标记为 SUPERSEDED。"""
    sid = str(approved_ticket.get('session_id') or '').strip()
    if not sid or sid == 'unknown_session':
        return []
    approved_tid = str(approved_ticket.get('ticket_id') or '').strip()
    try:
        approved_created = float(approved_ticket.get('created_at') or 0.0)
    except (TypeError, ValueError):
        approved_created = 0.0
    approved_channels = {
        s.get('channel', 'cae_harness_headless')
        for s in approved_ticket.get('streams', [])
        if isinstance(s, dict)
    }
    if not approved_channels:
        return []
    plan_dir = resolve_dispatch_plan_dir(plan_dir, caller=approved_ticket.get('caller'))
    superseded = []
    for path in sorted(plan_dir.glob('*.json')):
        if _is_link(path) or path.name.startswith('session_'):
            continue
        other = _read_json(path)
        if not isinstance(other, dict):
            continue
        other_tid = str(other.get('ticket_id') or '').strip()
        if (
            not other_tid
            or other_tid == approved_tid
            or path.name != other_tid + '.json'
            or other.get('session_id') != sid
            or other.get('status') not in ('PENDING', 'HANDED_OFF')
        ):
            continue
        try:
            other_created = float(other.get('created_at') or 0.0)
        except (TypeError, ValueError):
            continue
        if approved_created > 0 and other_created > approved_created:
            continue
        other_channels = {
            s.get('channel', 'cae_harness_headless')
            for s in other.get('streams', [])
            if isinstance(s, dict)
        }
        if not (other_channels & approved_channels):
            continue
        try:
            with _directory_file_lock(plan_dir, f'ticket_{other_tid}', label='计划票据'):
                latest = _read_json(path)
                if not isinstance(latest, dict) or latest.get('status') not in ('PENDING', 'HANDED_OFF'):
                    continue
                latest['status'] = 'SUPERSEDED'
                latest['superseded_by'] = approved_tid
                _save_plan(latest, plan_dir)
                superseded.append(other_tid)
        except (HarnessError, OSError):
            continue
    return superseded


def _save_plan(ticket, plan_dir):
    tid = _safe_state_id(ticket.get('ticket_id', ''))
    plan_dir = resolve_dispatch_plan_dir(plan_dir, caller=ticket.get('caller'))
    if isinstance(ticket.get('streams'), list):
        ticket['streams'] = _clean_plan_streams(ticket['streams'])
    ticket['plan_hash'] = _plan_hash(ticket)
    detail_path = plan_dir / (tid + '_card.md')
    ticket_path = plan_dir / (tid + '.json')
    ticket['card_detail_file'] = str(detail_path)
    _render_plan(ticket)
    _atomic_json(ticket_path, ticket)
    _atomic_text(detail_path, ticket['human_popup_markdown'] + '\n')
    session_id = str(ticket.get('session_id') or '').strip()
    if session_id:
        pointer = plan_dir / ('session_' + _safe_state_id(session_id) + '_pending.json')
        if os.path.lexists(pointer) and _is_link(pointer):
            raise HarnessError(f'拒绝操作符号链接会话指针文件: {pointer}', 'ticket_invalid')
        if ticket['status'] in ('APPROVED', 'CANCELLED', 'SUPERSEDED'):
            existing_ptr = _read_json(pointer)
            if isinstance(existing_ptr, dict) and existing_ptr.get('ticket_id') == tid:
                pointer.unlink(missing_ok=True)
        else:
            _atomic_json(pointer, {'ticket_id': tid, 'status': ticket['status'],
                                   'ticket_file': str(ticket_path)})


def cmd_plan(args):
    _dispatch_options(args)
    if getattr(args, 'ticket', ''):
        raise HarnessError(
            'plan 子命令不支持 --ticket；批准票据请用 --approve-ticket <ID>，'
            '恢复查看请用 --resume-ticket <ID>，登记交接请用 --mark-handed-off <ID>，'
            '取消待决票据请用 --cancel-ticket <ID>，按已批准票据执行请改用 batch/gate/task/audit --ticket <ID>',
            'ticket_invalid',
        )
    if getattr(args, 'override_json', '') and not getattr(args, 'approve_ticket', ''):
        raise HarnessError(
            '--override-json 仅可配合 --approve-ticket <ID> 在批准票据时微调 engine/tier/timeout',
            'ticket_invalid',
        )
    plan_dir = resolve_dispatch_plan_dir(args.plan_dir, caller=args.caller)
    cancel_tid = getattr(args, 'cancel_ticket', '')
    ticket_id = args.approve_ticket or args.resume_ticket or args.mark_handed_off or cancel_tid
    if ticket_id:
        with _plan_dir_lock(plan_dir), _directory_file_lock(plan_dir, f'ticket_{ticket_id}', label='计划票据'):
            ticket = _load_ticket(ticket_id, plan_dir, caller=args.caller)
            if args.approve_ticket or args.mark_handed_off or cancel_tid:
                _verify_ticket_session(ticket, args)
            forced = bool(getattr(args, 'force', False))
            if args.resume_ticket and not forced:
                args.user_prompt = ticket.get('user_prompt', '') or args.user_prompt
            else:
                args.user_prompt = args.user_prompt or ticket.get('user_prompt', '')
                ticket['user_prompt'] = args.user_prompt
            if cancel_tid:
                if ticket.get('status') == 'APPROVED' and not forced:
                    raise HarnessError('已批准票据不可直接取消，如需强制取消请传 --force', 'ticket_invalid')
                ticket['status'] = 'CANCELLED'
                _save_plan(ticket, plan_dir)
            elif args.mark_handed_off:
                if ticket.get('status') in ('APPROVED', 'CANCELLED', 'SUPERSEDED') and not forced:
                    raise HarnessError(f'票据当前状态为 {ticket.get("status")}，不可直接转为已交接状态；如需强制交接请传 --force', 'ticket_invalid')
                ticket['status'] = 'HANDED_OFF'
            else:
                if args.approve_ticket and ticket.get('status') in ('CANCELLED', 'SUPERSEDED') and not forced:
                    raise HarnessError(f'终态票据（{ticket.get("status")}）不可直接批准，请重新生成计划或传 --force', 'ticket_invalid')
                orig_streams = copy.deepcopy(ticket['streams'])
                candidate_streams = copy.deepcopy(orig_streams)
                overrides = {}
                if args.approve_ticket and args.override_json:
                    try:
                        overrides = json.loads(args.override_json)
                    except ValueError as exc:
                        raise HarnessError('--override-json 不是合法 JSON', 'ticket_invalid') from exc
                    if not isinstance(overrides, dict):
                        raise HarnessError('--override-json 须按 stream_id 提供对象', 'ticket_invalid')
                    ordered_ids = [stream['stream_id'] for stream in orig_streams]
                    known_ids = set(ordered_ids)
                    unknown_ids = sorted(set(overrides) - known_ids)
                    if unknown_ids:
                        raise HarnessError(
                            f'--override-json 包含未知 stream_id: {", ".join(unknown_ids)}（当前票据可选流号：{", ".join(ordered_ids)}）',
                            'ticket_invalid', unknown_stream_ids=unknown_ids, available_stream_ids=ordered_ids,
                        )
                    valid_tiers = ', '.join(TIER_CHOICES)
                    for sid, raw_ov in overrides.items():
                        if not isinstance(raw_ov, dict):
                            raise HarnessError(f'--override-json[{sid}] 必须为 JSON 对象', 'ticket_invalid')
                        if set(raw_ov) - {'engine', 'tier', 'timeout'}:
                            raise HarnessError('只可微调 engine、tier、timeout', 'ticket_invalid')
                        if 'tier' in raw_ov and (not isinstance(raw_ov['tier'], str) or raw_ov['tier'] not in TIER_CHOICES):
                            raise HarnessError(
                                f'--override-json[{sid}].tier 无效：{raw_ov["tier"]!r}（可选值：{valid_tiers}）',
                                'ticket_invalid',
                            )
                        if 'timeout' in raw_ov and _positive_int(raw_ov['timeout']) is None:
                            raise HarnessError(f'--override-json[{sid}].timeout 必须为正整数', 'ticket_invalid')
                        if 'engine' in raw_ov and (not isinstance(raw_ov['engine'], str) or not raw_ov['engine'].strip()):
                            raise HarnessError(f'--override-json[{sid}].engine 必须为非空字符串', 'ticket_invalid')
                    for orig_stream, stream in zip(orig_streams, candidate_streams):
                        override = dict(overrides.get(stream['stream_id'], {}))
                        if 'engine' in override and stream.get('channel', 'cae_harness_headless') != 'cae_harness_headless':
                            raise HarnessError(
                                f'原生通道流 {stream["stream_id"]} 不支持通过 --override-json 微调 engine',
                                'ticket_invalid',
                            )
                        if 'timeout' in override:
                            override['timeout'] = int(override['timeout'])
                        if 'tier' in override:
                            stream['_orig_tier'] = orig_stream.get('tier') or ''
                        stream.update(override)
                        if 'engine' in override:
                            stream['requested_engine'] = override['engine']
                            stream['requested_model'] = ''
                            stream['_override_engine'] = True
                            if 'tier' not in override:
                                stream['tier'] = 'auto'
                        if 'tier' in override:
                            stream['_override_tier'] = True
                backends = _args_backends(args, refresh_model_cache=False)
                core_fields = ('engine', 'model', 'tier', 'timeout', 'channel', 'context_window',
                               'currently_available', 'unavailable_reason', 'quota_exceeded')
                expected = [{key: stream.get(key) for key in core_fields} for stream in candidate_streams]
                profile_fields = ('spec', 'model', 'reasoning_effort', 'cli_effort')
                expected_profiles = [{key: stream.get('execution_profile', {}).get(key) for key in profile_fields}
                                     for stream in candidate_streams]
                has_engine_override = any(isinstance(ov, dict) and 'engine' in ov for ov in overrides.values())
                try:
                    streams, switched = _resolve_plan_streams(args, candidate_streams, backends)
                except HarnessError as exc:
                    ticket['streams'] = _clean_plan_streams(orig_streams)
                    if (not args.approve_ticket or has_engine_override
                            or exc.status in ('spec_invalid', 'plane_incompatible', 'clean_room_violation',
                                              'same_client_headless_nested_blocked', 'verify_cmd_hardcoded_host_path',
                                              'over_context_window', 'over_input_budget_requires_sharding')
                            or exc.details.get('verification_protected_paths')):
                        raise
                    streams = [dict(stream) for stream in ticket['streams']]
                    for stream in streams:
                        prefix, _ = _engine_parts(stream['engine'])
                        stream.pop('quota_warning', None)
                        stream.update(inspect_backend_quota_and_availability(
                            prefix, backends[prefix], stream.get('model'),
                            redact_usage=getattr(args, 'redact', False),
                            ignore_cooldown=getattr(args, 'retry_quota', False),
                        ))
                    orig_expected = [{key: s.get(key) for key in core_fields} for s in orig_streams]
                    if all(all(stream.get(key) == value for key, value in core.items())
                           for stream, core in zip(streams, orig_expected)):
                        raise
                    switched = True

                def _stream_drifted(orig_s, new_s, core, pcore):
                    ov = overrides.get(orig_s['stream_id'], {}) if (args.approve_ticket and args.override_json) else {}
                    if not (set(ov) & {'engine', 'tier'}):
                        return (
                            any(new_s.get(key) != val for key, val in core.items())
                            or any(new_s.get('execution_profile', {}).get(key) != val for key, val in pcore.items())
                        )
                    if 'engine' in ov:
                        return False
                    # 仅微调 tier：由 _resolve_plan_streams 单源解析；检查通道/可用性及原模型或同族是否外部漂移。
                    if any(new_s.get(k) != orig_s.get(k) for k in ('channel', 'currently_available', 'unavailable_reason', 'quota_exceeded')):
                        return True
                    if orig_s.get('channel', 'cae_harness_headless') != 'cae_harness_headless':
                        return new_s.get('client') != orig_s.get('client')
                    orig_prefix = _engine_parts(orig_s['engine'])[0]
                    new_prefix = _engine_parts(new_s['engine'])[0]
                    if new_prefix != orig_prefix:
                        return True
                    orig_model = orig_s.get('model') or ''
                    new_model = new_s.get('model') or ''
                    if orig_prefix == 'agy' and orig_model and new_model:
                        orig_fam = _agy_slug_tier(orig_model)[0]
                        new_fam = _agy_slug_tier(new_model)[0]
                        if orig_fam and orig_fam == new_fam:
                            return False
                    return bool(orig_model and new_model != orig_model)

                drift = switched or any(
                    _stream_drifted(orig_s, new_s, core, pcore)
                    for orig_s, new_s, core, pcore in zip(orig_streams, streams, expected, expected_profiles)
                )
                if args.approve_ticket:
                    if drift and (ticket.get('status') != 'APPROVED' or forced):
                        ticket.update(streams=streams, status='PENDING', is_heavy=_is_heavy_streams(streams, switched))
                        _save_plan(ticket, plan_dir)
                        raise HarnessError('确认期间通道可用性或选路发生变化，已更新确认单，请重新向用户展示确认', 'ticket_changed')
                    unavail_streams = [stream for stream in streams if not stream.get('currently_available')]
                    if unavail_streams:
                        unavail_desc = '；'.join(
                            f"{s.get('stream_id', '?')}[{s.get('channel', 'cae_harness_headless')}]"
                            f"({s.get('unavailable_reason') or 'unavailable'})"
                            for s in unavail_streams
                        )
                        raise HarnessError(
                            f'二次检查门拒绝批准不可用的工作流：{unavail_desc}',
                            'quota_exhausted' if any(s.get('quota_exceeded') for s in unavail_streams) else 'failed',
                            unavailable_streams=[
                                {
                                    'stream_id': s.get('stream_id'),
                                    'channel': s.get('channel', 'cae_harness_headless'),
                                    'client': s.get('client'),
                                    'unavailable_reason': s.get('unavailable_reason'),
                                }
                                for s in unavail_streams
                            ],
                        )
                    if drift:
                        raise HarnessError('已批准票据在通道漂移时不可静默降级为待决状态，如需重置请传 --force', 'ticket_invalid')
                changed = orig_streams != streams
                if ticket.get('status') == 'APPROVED' and not args.approve_ticket and not forced:
                    spec_fields = ('engine', 'model', 'tier', 'timeout', 'channel', 'context_window')
                    spec_drifted = switched or any(
                        any(stream.get(key) != core.get(key) for key in spec_fields)
                        for stream, core in zip(streams, expected)
                    ) or any(
                        any(stream.get('execution_profile', {}).get(key) != pcore.get(key) for key in profile_fields)
                        for stream, pcore in zip(streams, expected_profiles)
                    )
                    if spec_drifted:
                        raise HarnessError(
                            '已批准票据在恢复复核期间发生引擎、模型或挡位漂移，拒绝静默改写；如需重置为待确认请传 --force',
                            'ticket_changed',
                        )
                    # 仅刷新实时可用性/额度视图供展示，绝不改写磁盘已批票据与 plan_hash。
                    ticket = copy.deepcopy(ticket)
                    ticket['streams'] = streams
                    _render_plan(ticket)
                elif ticket.get('status') in ('CANCELLED', 'SUPERSEDED') and not forced:
                    # 终态票据在只读复核时仅刷新内存展示视图，不静默复活为 PENDING 或覆盖会话指针。
                    ticket = copy.deepcopy(ticket)
                    ticket['streams'] = streams
                    _render_plan(ticket)
                else:
                    ticket['streams'] = streams
                    ticket['is_heavy'] = _is_heavy_streams(streams, switched)
                    if args.approve_ticket:
                        for stream in streams:
                            ep_tier = (stream.get('execution_profile') or {}).get('tier')
                            if ep_tier:
                                stream['tier'] = ep_tier
                        ticket['status'] = 'APPROVED'
                    elif ticket.get('status') == 'APPROVED':
                        if forced and changed:
                            ticket['status'] = 'PENDING'
                    elif ticket.get('status') != 'HANDED_OFF' and changed:
                        ticket['status'] = 'PENDING'
                    _save_plan(ticket, plan_dir)
                    if args.approve_ticket:
                        superseded_ids = _supersede_overlapping_pending_tickets(ticket, plan_dir)
                        if superseded_ids:
                            ticket['superseded_ticket_ids'] = superseded_ids
            if args.mark_handed_off:
                _save_plan(ticket, plan_dir)
    else:
        streams = _read_stream_spec(args.spec_file) if args.spec_file else [{
            'stream_id': 'S1', 'subtask': args.workflow_goal or args.user_prompt or '检查目标',
            'target': args.target, 'kind': args.kind, 'engine': args.engine, 'tier': args.tier, 'timeout': args.timeout,
            'agent_type': args.agent_type, 'model': args.model}]
        plan_backends = _args_backends(args, refresh_model_cache=False)
        streams = _expand_auto_micro_shards_for_plan(args, streams, plan_backends)
        streams, switched = _resolve_plan_streams(args, streams, plan_backends)
        ticket = {'ticket_id': uuid.uuid4().hex, 'status': 'PENDING', 'created_at': time.time(),
                  'expires_at': time.time() + _confirmation_tunables().get('ticket_ttl_sec', 86400),
                  'session_id': _session_id(args), 'workflow_bg': args.workflow_bg,
                  'user_prompt': args.user_prompt,
                  'workflow_goal': args.workflow_goal, 'workflow_impact': args.workflow_impact,
                  'streams': streams, 'is_heavy': _is_heavy_streams(streams, switched),
                  'capability_ledger': _fleet_profile().get('capability_ledger', {})}
        if getattr(args, 'obligations_file', ''):
            raw_ob = _read_json(Path(args.obligations_file).expanduser())
            raw_ob_list = raw_ob.get('obligations') if isinstance(raw_ob, dict) else raw_ob
            ticket['obligations'] = _normalize_obligations(raw_ob_list)
        baseline_heads = {}
        for _st in streams:
            try:
                _tp = Path(str(_st.get('target') or '')).expanduser().resolve()
                _rt = _tp if _tp.is_dir() else _tp.parent
                if _rt.is_dir() and str(_rt) not in baseline_heads:
                    _hd = _git_head(_rt)
                    if _hd:
                        baseline_heads[str(_rt)] = _hd
            except OSError:
                continue
        if baseline_heads:
            ticket['baseline_heads'] = baseline_heads
        ticket['plan_hash'] = _plan_hash(ticket)
        _render_plan(ticket)
        if ticket['is_heavy'] or args.save_ticket:
            with _plan_dir_lock(plan_dir), _directory_file_lock(plan_dir, f'ticket_{ticket["ticket_id"]}', label='计划票据'):
                _save_plan(ticket, plan_dir)
    if args.output:
        _atomic_json(args.output, ticket if args.no_redact_output else _redact_public(ticket))
    stdout_payload = (
        _compact_plan_stdout_view(ticket)
        if ticket.get('card_detail_file') and not getattr(args, 'full_json', False)
        else ticket
    )
    _print(_redact_public(stdout_payload) if args.redact else stdout_payload)
    return 0


def _declared_batch_model(stream):
    prof = stream.get('execution_profile') or {}
    model = stream.get('model') or prof.get('model')
    if model:
        return model
    for raw_spec in (prof.get('spec'), stream.get('engine')):
        if not raw_spec:
            continue
        prefix, cand = _engine_parts(raw_spec)
        cand = cand.strip()
        if cand and cand.casefold() != 'default' and not cand.startswith('@') and not _per_backend_role_target(prefix, cand):
            return cand
    return ''


_SCOPE_GLOB_TOKEN = re.compile(r'\*+|\[!?+\]?+[^]]*\]|.', re.DOTALL)


@functools.lru_cache(maxsize=512)
def _scope_glob_tokens(pattern):
    return tuple('*' if token.startswith('*') else token for token in _SCOPE_GLOB_TOKEN.findall(pattern))


@functools.lru_cache(maxsize=2048)
def _scope_glob_chars_overlap(left, right):
    if left == '*':
        left = '?'
    if right == '*':
        right = '?'
    # fnmatch 字符类的匹配结果只会在类内显式字符或区间端点处变化。
    points = {1}
    for ch in left + right:
        points.update((ord(ch), ord(ch) + 1))
    return any(
        fnmatch.fnmatchcase(chr(code), left) and fnmatch.fnmatchcase(chr(code), right)
        for code in points if 0 < code <= 0x10ffff
    )


def _scope_globs_overlap(left, right):
    """求两个 fnmatch 通配语言的交集，无需枚举文件，亦可覆盖目标尚未创建的情况。"""
    if not any(ch in left for ch in '*?['):
        return fnmatch.fnmatchcase(left, right)
    if not any(ch in right for ch in '*?['):
        return fnmatch.fnmatchcase(right, left)
    a, b = _scope_glob_tokens(left), _scope_glob_tokens(right)
    pending, seen = [(0, 0)], set()
    while pending:
        i, j = pending.pop()
        if (i, j) in seen:
            continue
        seen.add((i, j))
        if i == len(a) and j == len(b):
            return True
        a_token = a[i] if i < len(a) else None
        b_token = b[j] if j < len(b) else None
        if a_token == '*':
            pending.append((i + 1, j))
        if b_token == '*':
            pending.append((i, j + 1))
        if a_token and b_token and _scope_glob_chars_overlap(a_token, b_token):
            pending.append((i + (a_token != '*'), j + (b_token != '*')))
    return False


def _wave_scope_globs(root, base, scopes, *, fold, literal=False):
    relative = root.relative_to(base).as_posix()
    prefix = '' if relative == '.' else _escape_glob_literal(relative.casefold() if fold else relative) + '/'
    if not scopes or (not literal and '.' in scopes):
        return (prefix + '*', prefix[:-1]) if prefix else ('*',)
    patterns = set()
    for scope in scopes:
        pat = scope.casefold() if fold else scope
        if literal:
            patterns.add(_escape_glob_literal(pat))
            continue
        patterns.update(_expand_globstar_variants(pat))
        if pat.endswith('/*'):
            patterns.add(_escape_glob_literal(pat[:-2]))
        if not any(ch in pat for ch in '*?[]'):
            patterns.add(pat + '/*')
    return tuple(prefix + pat for pat in patterns)


def _check_batch_upstream(stream, root, scopes, readonly, succeeded_stream_ids, failed_writes):
    dependencies = stream.get('depends_on')
    if dependencies is not None:
        blocked_ids = [dep for dep in dependencies if dep not in succeeded_stream_ids]
        reason = '前序波次依赖流未成功'
    elif readonly and stream.get('run_on_upstream_failure', False):
        return
    else:
        files = stream.get('files') or ()
        explicit_files = files if stream.get('files_explicit', bool(files)) else ()
        target = Path(stream.get('target') or root).expanduser().resolve()
        strict = bool(stream.get('strict_upstream_root', False))
        if readonly:
            files = explicit_files or ([target.relative_to(root).as_posix()] if target.is_file() else ())
        scope_or_files = () if strict else (files if readonly or not scopes else scopes)
        literal = bool(files and (readonly or not scopes))
        blocked_ids = []
        reason = '同一工作区前序波次的可写流失败'
        for sid, other, other_scopes in failed_writes:
            if root.is_relative_to(other):
                base = other
            elif other.is_relative_to(root):
                base = root
            else:
                continue
            fold = os.name == 'nt' or base.as_posix().startswith('/mnt/')
            cur_globs = list(_wave_scope_globs(root, base, scope_or_files, fold=fold, literal=literal))
            if not readonly and scopes and explicit_files:
                cur_globs.extend(_wave_scope_globs(root, base, explicit_files, fold=fold, literal=True))
            if strict or any(_scope_globs_overlap(left, right) for left, right in itertools.product(
                cur_globs,
                _wave_scope_globs(other, base, other_scopes, fold=fold),
            )):
                blocked_ids.append(sid)
    if blocked_ids:
        blocked_ids = list(dict.fromkeys(blocked_ids))
        raise HarnessError(
            f'{reason}：{", ".join(blocked_ids)}', 'upstream_wave_failed',
            failed_upstream_stream_ids=blocked_ids,
        )


def _host_file_digest(root, rel):
    relative = _literal_input_path(rel.rstrip('/'))
    path = root / relative
    if _path_has_unsafe_link(path, stop_at=root):
        raise OSError(f'回写路径包含符号链接: {rel}')
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if rel.endswith('/') and stat.S_ISDIR(info.st_mode):
        return None
    with os.fdopen(_open_regular_no_link(path, os.O_RDONLY), 'rb') as source:
        before = os.fstat(source.fileno())
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
        after = path.lstat()
        if (not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns
                or before.st_size != after.st_size or _path_has_unsafe_link(path, stop_at=root)):
            raise OSError(f'回写文件在核验期间发生变化: {rel}')
    return digest


def _committed_file_digests(root, paths):
    return {rel: _host_file_digest(root, rel) for rel in paths}


def _retry_scope_snapshot(root, scopes):
    fold = os.name == 'nt' or root.as_posix().startswith('/mnt/')
    snapshot = snapshot_files(root, ignore_dirs=_snapshot_ignore_dirs_for(scopes), ignore_patterns=[], fast_stat=False)
    return {rel: state for rel, state in snapshot.items() if not scopes or _scope_matches(rel, scopes, fold)}


def _batch_selected_stream_ids(raw_streams, all_streams):
    if not raw_streams:
        return None
    selected = {item.strip() for group in raw_streams for item in group.split(',') if item.strip()}
    unknown = sorted(selected - {stream['stream_id'] for stream in all_streams})
    if unknown:
        raise HarnessError(f'--streams 包含未知流 ID：{", ".join(unknown)}', 'spec_invalid', unknown_stream_ids=unknown)
    if not selected:
        raise HarnessError('--streams 至少需要一个流 ID', 'spec_invalid')
    return selected


def _load_batch_retry_receipt(args, reference):
    path = Path(reference).expanduser()
    if _path_has_unsafe_link(path):
        raise HarnessError('拒绝读取符号链接批次回执', 'spec_invalid')
    if not path.is_file():
        receipts = resolve_dispatch_plan_dir(args.plan_dir, caller=args.caller) / 'receipts'
        if _path_has_unsafe_link(receipts):
            raise HarnessError('拒绝通过符号链接目录读取批次回执', 'spec_invalid')
        if not re.fullmatch(r'[\w-]+', reference) or not receipts.is_dir():
            raise HarnessError('未找到前次批次回执', 'not_found')
        path = receipts / f'{reference}_receipt.json'
        if not os.path.lexists(path):
            matches = [entry for entry in receipts.iterdir()
                       if entry.name.startswith(reference) and entry.name.endswith('_receipt.json')
                       and (entry.is_file() or _is_link(entry))]
            if not matches:
                raise HarnessError('未找到前次批次回执', 'not_found')
            if len(matches) != 1:
                raise HarnessError('回执前缀匹配多条批次，请指定完整 run_id 或回执路径', 'spec_invalid')
            path = matches[0]
        if _path_has_unsafe_link(path):
            raise HarnessError('拒绝读取符号链接批次回执', 'spec_invalid')
    receipt = _read_json_no_link(path)
    if (not receipt or not isinstance(receipt.get('run_id'), str) or not receipt['run_id'].strip()
            or not isinstance(receipt.get('streams'), list)):
        raise HarnessError('前次批次回执格式无效', 'spec_invalid')
    return receipt


def _batch_stream_location(stream, default_target=''):
    raw_target = stream.get('target') or default_target
    if not raw_target:
        raise HarnessError('工作流缺少 target 路径', 'spec_invalid')
    target = Path(raw_target).expanduser().resolve()
    return target, target if target.is_dir() else target.parent


def _retry_file_drift(sid, paths):
    raise HarnessError('已成功流的落盘文件或写入范围发生漂移，拒绝免重开票续跑',
                       'retry_baseline_drifted', drifted_stream_id=sid, drifted_files=sorted(set(paths)))


def _check_retry_file_digests(previous, root, scopes, *, ignore_paths=()):
    sid = previous['stream_id']
    reported = set()
    for key in ('committed_files', 'changed_files', 'verification_changed_files'):
        paths = previous.get(key)
        if paths is None:
            continue
        if not isinstance(paths, list) or any(not isinstance(rel, str) or not rel for rel in paths):
            _retry_file_drift(sid, [key])
        reported.update(paths)
    digests = previous.get('committed_file_digests')
    if digests is None:
        if reported:
            _retry_file_drift(sid, reported)
        return set()
    if not isinstance(digests, dict):
        _retry_file_drift(sid, reported or ['committed_file_digests'])
    ignored = set(ignore_paths or ())
    drifted = (reported - digests.keys()) - {p.relative_to(root).as_posix() for p in ignored if p.is_relative_to(root)}
    fold = os.name == 'nt' or root.as_posix().startswith('/mnt/')
    for rel, expected in digests.items():
        if (root / rel.rstrip('/')) in ignored:
            continue
        try:
            if ((scopes and not _scope_matches(rel, scopes, fold)) or _host_file_digest(root, rel) != expected):
                drifted.add(rel)
        except (HarnessError, OSError, ValueError):
            drifted.add(rel)
    if drifted:
        _retry_file_drift(sid, drifted)
    return {root / rel.rstrip('/') for rel in digests}


def _check_retry_zero_change(previous, root, scopes, known_writes):
    sid = previous['stream_id']
    before = previous.get('retry_scope_snapshot')
    if isinstance(before, dict):
        try:
            after = _retry_scope_snapshot(root, scopes)
        except (OSError, HarnessError):
            _retry_file_drift(sid, scopes or ['.'])
        drifted = changed_files(before, after)
    else:
        # 旧回执没有工作区快照，只有 Git 能证明未交付文件仍处于批准基线。
        dirty = _reconcile_git_porcelain(root)
        if dirty is None:
            _retry_file_drift(sid, scopes or ['.'])
        fold = os.name == 'nt' or root.as_posix().startswith('/mnt/')
        drifted = [rel for rel in dirty if not scopes or _scope_matches(rel, scopes, fold)]
    remaining = [rel for rel in drifted if root / rel.rstrip('/') not in known_writes]
    if remaining:
        _retry_file_drift(sid, remaining)


def _prepare_batch_retry(args, headless_streams, selected_ids):
    ticket = getattr(args, '_approved_ticket', None)
    session = _caller_session_id(args)
    if (not ticket or not ticket.get('ticket_id') or not session or session == 'unknown_session'
            or ticket.get('session_id') != session):
        raise HarnessError('--retry-failed 需要同一会话已批准的 --ticket', 'ticket_invalid')
    previous = _load_batch_retry_receipt(args, args.retry_failed)
    reconciliation = previous.get('reconciliation') or {}
    if not isinstance(reconciliation, dict):
        raise HarnessError('前次批次回执的机械对账字段无效', 'spec_invalid')
    prev_tid = previous.get('ticket_id') or reconciliation.get('ticket_id')
    if not prev_tid or prev_tid != ticket['ticket_id'] or (
        reconciliation.get('ticket_id') and reconciliation.get('ticket_id') != ticket['ticket_id']
    ):
        raise HarnessError('前次批次回执缺少票据绑定或与当前获批票据不一致', 'ticket_invalid')
    if previous.get('ticket_plan_hash') and ticket.get('plan_hash') and previous['ticket_plan_hash'] != ticket['plan_hash']:
        raise HarnessError('获批票据的 plan_hash 自前次运行后已发生变更，拒绝免重开票续跑', 'retry_baseline_drifted')

    approved = {stream['stream_id']: stream for stream in headless_streams}
    for sid, stream in approved.items():
        if _path_has_unsafe_link(Path(stream['target']).expanduser()):
            raise HarnessError('获批流的目标路径包含符号链接，拒绝补跑',
                               'retry_baseline_drifted', drifted_stream_id=sid)
    locations = {sid: _batch_stream_location(stream) for sid, stream in approved.items()}
    baseline_heads = ticket.get('baseline_heads') or {}
    previous_heads = previous.get('baseline_heads') or {}
    if not isinstance(baseline_heads, dict) or not isinstance(previous_heads, dict):
        raise HarnessError('仓库 git HEAD 已发生漂移，拒绝免重开票续跑', 'retry_baseline_drifted')
    roots = {root for _, root in locations.values()}
    heads = {root: _git_head(root) for root in roots}

    def previous_path_matches(raw, path):
        return raw == _redact_public(str(path)) or _unredact_local_path(raw).resolve() == path

    previous_base = previous.get('base_commit') or reconciliation.get('base_commit')
    previous_target = previous.get('target')
    for root in roots:
        current = heads[root]
        git_root = next((p for p in (root, *root.parents) if os.path.lexists(p / '.git')), root)
        expected = baseline_heads.get(str(root), baseline_heads.get(str(git_root)))
        recorded_heads = [previous_heads[key] for key in dict.fromkeys(
            (str(root), str(git_root), _redact_public(str(root)), _redact_public(str(git_root)))
        ) if key in previous_heads]
        if previous_base and (
            len(roots) == 1 or (previous_target and previous_path_matches(previous_target, root))
        ):
            recorded_heads.append(previous_base)
        if ((current or expected or recorded_heads or os.path.lexists(git_root / '.git'))
                and (not current or current != expected or any(current != old for old in recorded_heads))):
            raise HarnessError('仓库 git HEAD 已发生漂移，拒绝免重开票续跑', 'retry_baseline_drifted')

    prev_by_id = {}
    known_writes, zero_change_writes = set(), []
    for row in previous['streams']:
        if (not isinstance(row, dict) or not isinstance(row.get('stream_id'), str) or row['stream_id'] in prev_by_id
                or type(row.get('succeeded', False)) is not bool or not isinstance(row.get('invocation', {}), dict)):
            raise HarnessError('前次批次回执流 ID、成功状态或调用记录无效', 'spec_invalid')
        sid = row['stream_id']
        stream = approved.get(sid)
        inv = row.get('invocation') or {}
        if stream is None or any(key in row and row[key] != stream.get(key, default)
                                 for key, default in (('kind', ''), ('engine', ''), ('wave', 1))):
            raise HarnessError('前次回执流定义与获批票据不一致', 'retry_baseline_drifted', drifted_stream_id=sid)
        if 'write_scope' in inv and list(inv.get('write_scope') or ()) != list(_stream_write_scopes(stream.get('write_scope'))):
            raise HarnessError('前次回执流写入范围与获批票据不一致', 'retry_baseline_drifted', drifted_stream_id=sid)
        if 'clean_room' in inv and bool(inv.get('clean_room')) != _requests_clean_room(stream):
            raise HarnessError('前次回执流隔离模式与获批票据不一致', 'retry_baseline_drifted', drifted_stream_id=sid)
        target, root = locations[sid]
        for raw_path, expected in ((row.get('target'), target), (inv.get('target_dir'), root)):
            if raw_path and not previous_path_matches(raw_path, expected):
                raise HarnessError('前次回执流目标与获批票据不一致', 'retry_baseline_drifted', drifted_stream_id=sid)
        if row.get('base_commit') and row['base_commit'] != heads[root]:
            raise HarnessError('仓库 git HEAD 已发生漂移，拒绝免重开票续跑', 'retry_baseline_drifted')
        if row.get('dry_run'):
            raise HarnessError('演练回执无法用于补跑', 'spec_invalid')
        if not row.get('succeeded') and (
            row.get('rollback_ok') is False or row.get('host_changes_unverified') is True
            or row.get('status') == 'host_changes_unverified'
        ):
            raise HarnessError('前次失败流遗留未回滚宿主改动，拒绝免重开票续跑',
                               'retry_baseline_drifted', drifted_stream_id=sid)
        prev_by_id[sid] = row
        if row.get('succeeded') is True and stream['kind'] in ('code', 'gate'):
            scopes = _stream_write_scopes(stream.get('write_scope'))
            verified = _check_retry_file_digests(row, root, scopes)
            if verified:
                known_writes.update(verified)
            else:
                zero_change_writes.append((row, root, scopes))
        elif row.get('succeeded') is True:
            # 票据绑定行段与流约束，HEAD 本身不能证明未提交输入或仓外参考表未变。
            refs = _resolve_ref_records(args, stream, target_dir=root)
            hashes = _readonly_source_hashes(root, stream.get('files'))
            if hashes is None or row.get('readonly_inputs_sha256') != _readonly_input_digest(hashes, refs):
                raise HarnessError('已成功只读流缺少输入摘要或内容发生变化，需要重新审查',
                                   'retry_baseline_drifted', drifted_stream_id=sid)
    for row, root, scopes in zero_change_writes:
        _check_retry_zero_change(row, root, scopes, known_writes)

    pending = [stream for sid, stream in approved.items()
               if (sid not in prev_by_id or not prev_by_id[sid].get('succeeded'))
               and (selected_ids is None or sid in selected_ids)]
    if not pending:
        raise HarnessError('前次批次无待补跑失败流', 'spec_invalid')
    return previous['run_id'], prev_by_id, pending, heads


@_close_observer_on_error
def cmd_batch(args):
    with contextlib.ExitStack() as retry_lock_stack:
        return _cmd_batch_inner(args, retry_lock_stack)


def _cmd_batch_inner(args, retry_lock_stack):
    _dispatch_options(args, execute=True)
    retry_failed = getattr(args, 'retry_failed', '')
    if retry_failed:
        args._run_id = uuid.uuid4().hex
    _begin_dispatch(args)
    ticket = getattr(args, '_approved_ticket', None)
    if retry_failed and not ticket:
        raise HarnessError('--retry-failed 需要同一会话已批准的 --ticket', 'ticket_invalid')
    backends = None
    switched = False
    if ticket:
        all_streams = ticket['streams']
        args.user_prompt = args.user_prompt or ticket.get('user_prompt', '')
    elif args.spec_file:
        all_streams = [{**stream, 'stream_id': str(stream.get('stream_id') or f'S{index}')}
                       for index, stream in enumerate(_read_stream_spec(args.spec_file), 1)]
    else:
        raise HarnessError('batch 需要 --spec-file 或已批准的 --ticket')
    selected_ids = _batch_selected_stream_ids(getattr(args, 'streams', []), all_streams)
    all_options_by_id = {
        str(s.get('stream_id') or f'S{idx}'): _dispatch_options(args, s.get('kind') or args.kind, s, execute=True)
        for idx, s in enumerate(all_streams, 1)
    }
    _validate_wave_dependencies(
        all_streams,
        stream_options=[
            all_options_by_id[str(s.get('stream_id') or f'S{idx}')]
            for idx, s in enumerate(all_streams, 1)
        ],
    )
    selected_streams = all_streams
    if selected_ids is not None and not retry_failed:
        selected_streams = [
            {
                **stream,
                **(
                    {'depends_on': [dep for dep in stream['depends_on'] if dep in selected_ids]}
                    if isinstance(stream.get('depends_on'), list)
                    else {}
                ),
            }
            for stream in all_streams
            if stream['stream_id'] in selected_ids
        ]
    if not ticket:
        backends = _args_backends(args, refresh_model_cache=False)
        selected_streams, switched = _resolve_plan_streams(args, selected_streams, backends)
    options_by_id = {s['stream_id']: _dispatch_options(args, s['kind'], s, execute=True) for s in selected_streams}
    if getattr(args, 'require_light', False) and _is_heavy_streams(selected_streams, switched):
        raise HarnessError(
            '执行前复核已超出轻任务范围，请重新生成计划并取得批准票据',
            'blocked', requires_ticket=True,
        )
    streams = [s for s in selected_streams if options_by_id[s['stream_id']]['plane'] == 'headless']
    native_streams = [s for s in selected_streams if options_by_id[s['stream_id']]['plane'] == 'native']
    if not streams:
        raise HarnessError('原生通道请在 caller 客户端内部执行，batch 仅执行 cae_harness_headless 通道')
    caller_label = resolve_caller(args.caller)
    headless_streams = streams
    previous_run_id, previous_results, baseline_heads = '', {}, {}
    if retry_failed:
        if args.dry_run:
            raise HarnessError('--retry-failed 不支持与 --dry-run 同时使用', 'spec_invalid')
        plan_dir_for_retry = resolve_dispatch_plan_dir(args.plan_dir, caller=args.caller)
        retry_lock_stack.enter_context(
            _directory_file_lock(plan_dir_for_retry, f'retry_{_safe_state_id(retry_failed)}', label='批次失败补跑')
        )
        previous_run_id, previous_results, streams, baseline_heads = _prepare_batch_retry(args, streams, selected_ids)
        if _safe_state_id(previous_run_id) != _safe_state_id(retry_failed):
            retry_lock_stack.enter_context(
                _directory_file_lock(plan_dir_for_retry, f'retry_{_safe_state_id(previous_run_id)}', label='批次失败补跑')
            )
    for stream in streams:
        options = options_by_id[stream['stream_id']]
        _check_headless_backend(stream['engine'], caller_label, options['clean_room'], options['allow_nested_headless_agy'])
        cli_smoke = (getattr(args, 'smoke_cmd', '') or '').strip()
        if ticket and cli_smoke:
            _check_ticket_smoke(cli_smoke, [stream])
    if backends is None:
        backends = _args_backends(args, refresh_model_cache=False)
    limits = _headless_tunables().get('batch_max_workers_per_backend', {})
    blocked, lock = set(), threading.Lock()
    ws_cond, active_ws = threading.Condition(), []
    parent_facade_id = _facade.current_facade_id()

    wave_writable_roots = {}
    locations = {s['stream_id']: _batch_stream_location(s, getattr(args, 'target', '')) for s in streams}
    if not retry_failed and not args.dry_run:
        baseline_heads = {root: _git_head(root) for root in {root for _, root in locations.values()}}
    for _st in streams:
        if _st.get('kind') in ('code', 'gate'):
            _, root = locations[_st['stream_id']]
            wave_writable_roots.setdefault(_st.get('wave', 1), []).append(root)

    def _has_concurrent_writable_peer(wave_num, root_path):
        peers = wave_writable_roots.get(wave_num) or ()
        overlaps = sum(
            1 for r2 in peers
            if root_path == r2 or root_path in r2.parents or r2 in root_path.parents
        )
        return overlaps >= 2

    def _ws_conflicts(r1, s1, fs1, r2, s2, fs2):
        if r1 == r2 and s1 and s2 and not (fs1 or fs2):
            fold = os.name == 'nt' or r1.as_posix().startswith('/mnt/')
            def stem(pattern):
                return re.split(r'[*?\[]', pattern, 1)[0].rpartition('/')[0] if re.search(r'[*?\[]', pattern) else pattern
            return any(not a or not b or _scope_matches(a, [b], fold) or _scope_matches(b, [a], fold)
                       for a, b in itertools.product(map(stem, s1), map(stem, s2)))
        return (s1 is not None or s2 is not None) and (r1 == r2 or r1 in r2.parents or r2 in r1.parents)

    @contextlib.contextmanager
    def _workspace_guard(root, scopes, *, force_serial=False):
        peer_scopes = []
        with ws_cond:
            while any(_ws_conflicts(root, scopes, force_serial, ar, scope, afs) for ar, scope, _, afs in active_ws):
                ws_cond.wait()
            for peer_root, scope, peers, _ in active_ws:
                if root == peer_root and scopes and scope:
                    peers.extend(scopes)
                    peer_scopes.extend(scope)
            token = (root, scopes, peer_scopes, force_serial)
            active_ws.append(token)

        def snapshot_peers():
            with ws_cond:
                return tuple(peer_scopes)

        try:
            yield snapshot_peers
        finally:
            with ws_cond:
                active_ws.remove(token)
                ws_cond.notify_all()

    quota_batch = _QuotaBatch(args.retry_quota)
    succeeded_stream_ids = {sid for sid, row in previous_results.items() if row.get('succeeded') is True}
    failed_writes = []
    retained_results, retained_failed_writes = {}, {}
    for st in headless_streams:
        sid = st['stream_id']
        if sid in previous_results and sid not in locations:
            retained_results[sid] = {
                **previous_results[sid], 'reused_from_run_id': previous_run_id,
                'reused_without_rerun': True, 'elapsed_sec': 0.0,
            }
            if sid not in succeeded_stream_ids and st['kind'] in ('code', 'gate'):
                _, root = _batch_stream_location(st)
                scopes = _stream_write_scopes(st.get('write_scope', []))
                retained_failed_writes.setdefault(st.get('wave', 1), []).append((sid, root, scopes))
    batch_obs = _make_run_observer(
        args,
        'batch',
        streams_meta=[
            {
                'stream_id': s['stream_id'],
                'engine': s.get('engine', ''),
                'model': _declared_batch_model(s),
                'kind': s.get('kind', ''),
                'readonly': s.get('kind') not in ('code', 'gate'),
                'timeout': s.get('timeout', args.timeout),
                'stall_timeout_sec': s.get('stall_timeout') or getattr(args, 'stall_timeout', None),
            }
            for s in streams
        ],
        target_roots=[s.get('target') for s in streams if s.get('target')],
    )
    def run(stream):
        started = time.monotonic()
        engine = stream['engine']
        prefix, _ = _engine_parts(engine)
        invocation = {}
        sid = stream['stream_id']
        options = options_by_id[sid]
        target, root = locations[sid]
        readonly = stream['kind'] not in ('code', 'gate')
        result = {'stream_id': sid, 'kind': stream['kind'], 'engine': engine, 'target': str(target),
                  'wave': stream.get('wave', 1), 'invocation': invocation, 'status': 'failed'}
        if baseline_heads.get(root):
            result['base_commit'] = baseline_heads[root]
        if model := _declared_batch_model(stream):
            result['model'] = model
        all_worker_changed = set()
        try:
            scopes = _stream_write_scopes(stream.get('write_scope', []))
            if not readonly:
                result['_wave_write_scope'] = (root, scopes)
            output_patterns = _output_snapshot_patterns(args, root)
            policy = _enforce_human_locks(engine, writable=not readonly)
            _check_batch_upstream(stream, root, scopes, readonly, succeeded_stream_ids, failed_writes)
            _check_writable_transport(root, backends[prefix], readonly)
            if stream['kind'] == 'gate' and not (stream.get('verify_cmd') or '').strip():
                raise HarnessError('批处理 gate 任务必须声明非空 verify_cmd')
            with lock:
                if prefix in blocked:
                    raise HarnessError('同后端前序任务已触发额度熔断，停止排队流', 'quota_exhausted', queue_aborted=True)
            quota = inspect_backend_quota_and_availability(prefix, backends[prefix], (stream.get('execution_profile') or {}).get('model'),
                                                           ignore_cooldown=args.retry_quota)
            if not quota['currently_available']:
                if quota['quota_exceeded']:
                    with lock:
                        blocked.add(prefix)
                raise HarnessError('批处理二次检查门拒绝执行', quota['unavailable_reason'], preflight_blocked=True)
            text = args.user_prompt or stream.get('subtask', '')
            if ticket:
                if getattr(args, 'ephemeral', False) and not (options['clean_room'] or stream.get('ephemeral')):
                    raise HarnessError('会话持久化选项与获批票据不一致', 'ticket_invalid')
                cli_iso = _normalize_isolation(getattr(args, 'isolation', ''), clean_room=_requests_clean_room(vars(args)))
                if cli_iso:
                    approved_iso, _ = _effective_isolation(prefix, stream.get('isolation', ''), clean_room=_requests_clean_room(stream))
                    if cli_iso != approved_iso:
                        raise HarnessError(f'隔离模式（{cli_iso}）与获批票据（{approved_iso}）不一致', 'ticket_invalid')
                approved_worktree = stream.get('worktree') or stream.get('writable_worktree') or 'auto'
                if approved_worktree not in ('auto', options['worktree']):
                    raise HarnessError('工作树模式与获批票据不一致', 'ticket_invalid')
                cli_refs = _validate_ref_files(getattr(args, 'ref_files', []))
                if cli_refs and cli_refs != _validate_ref_files(stream.get('ref_files') or []):
                    raise HarnessError('参考文件清单与获批票据不一致', 'ticket_invalid')
                tier = stream['tier']
                if stream.get('execution_profile', {}).get('profile_source') != 'prompt_fuzzy_model' and _extract_prompt_model_hint(text):
                    text = stream.get('subtask', '') if not _extract_prompt_model_hint(stream.get('subtask', '')) else ''
            else:
                tier, _ = _resolve_effective_tier(
                    stream['tier'], stream['kind'], args.user_prompt, text, engine,
                    file_count=stream.get('file_count', 1), estimated_tokens=stream.get('estimated_tokens', 0),
                )
            profile = resolve_execution_profile(
                backends, engine, tier, text, stream['kind'],
                estimated_tokens=stream.get('estimated_tokens', 0),
            )
            approved_prof = stream.get('execution_profile') or {}
            if (
                getattr(args, '_approved_ticket', None)
                and profile['spec'] != approved_prof.get('spec')
                and approved_prof.get('profile_source') != 'prompt_fuzzy_model'
            ):
                sub_only = stream.get('subtask', '')
                if _extract_prompt_model_hint(sub_only):
                    sub_only = ''
                if sub_only != text:
                    alt_profile = resolve_execution_profile(
                        backends, engine, tier, sub_only, stream['kind'],
                        estimated_tokens=stream.get('estimated_tokens', 0),
                    )
                    if not alt_profile.get('execution_blocked_reason'):
                        profile = alt_profile
            _require_execution_profile(profile)
            if getattr(args, '_approved_ticket', None) and (
                profile['spec'] != approved_prof.get('spec')
                or profile.get('cli_effort') != approved_prof.get('cli_effort')
            ):
                raise HarnessError('实际模型与获批计划不一致，请重新确认票据', 'ticket_invalid')
            if profile.get('model'):
                result['model'] = profile['model']
            if not target.exists():
                raise HarnessError(f'工作流目标不存在: {target}')
            ref_records = _resolve_ref_records(args, stream, target_dir=root)
            stream_ref_files = [rec['logical_path'] for rec in ref_records]
            if stream_ref_files:
                result['ref_files'] = list(stream_ref_files)
            _validate_isolation(prefix, _effective_isolation(prefix, options['isolation'])[0], readonly)
            interop = bool(backends.get(prefix, {}).get('windows_interop', False))
            use_iso_wt, wt_reason = worktree.should_use_isolated_worktree(
                root, readonly=readonly, dry_run=args.dry_run, interop=interop, worktree_mode=options['worktree'],
            )
            if not readonly and not use_iso_wt and wt_reason == 'not_a_git_repo' and _has_concurrent_writable_peer(stream.get('wave', 1), root):
                # 同波次可写流在非 Git 目录中使用独立副本，避免把并发写入误认为本流交付。
                use_iso_wt, wt_reason = True, 'temp_copy'
            eff_smoke_cmd = (getattr(args, 'smoke_cmd', '') or '').strip() or (stream.get('smoke_cmd') or '').strip()
            if not readonly and stream.get('verify_cmd'):
                if use_iso_wt or options['worktree'] == 'isolated':
                    _check_verify_cmd_portability(stream['verify_cmd'], root)
                _protect_verification_inputs(stream['verify_cmd'], root, scopes)
            if not readonly and eff_smoke_cmd and (use_iso_wt or options['worktree'] == 'isolated'):
                _check_verify_cmd_portability(eff_smoke_cmd, root)
            if args.dry_run:
                result.update(status='ok', dry_run=True)
                return result
            if not readonly and not scopes:
                raise HarnessError('批处理编码任务必须声明 write_scope')
            files, negative, contract = _input_envelope(args, target, stream)
            if files:
                result['planned_files'] = list(files)
            stream_line_ranges = stream.get('file_line_ranges') if isinstance(stream.get('file_line_ranges'), dict) else None
            if stream_line_ranges:
                result['file_line_ranges'] = {str(k): list(v) for k, v in stream_line_ranges.items() if isinstance(v, (list, tuple)) and len(v) == 2}
            is_gate_loop = (not readonly and stream['kind'] == 'gate' and bool(stream.get('verify_cmd')))
            cli_max_rounds = _positive_int(getattr(args, 'max_rounds', None))
            stream_approved_rounds = _positive_int(stream.get('max_rounds'))
            if is_gate_loop and getattr(args, '_approved_ticket', None) and cli_max_rounds is not None:
                approved_cap = stream_approved_rounds or 1
                if cli_max_rounds > approved_cap:
                    raise HarnessError(
                        f'CLI --max-rounds ({cli_max_rounds}) 超出获批票据允许的轮次上限 ({approved_cap})',
                        'ticket_invalid',
                    )
            stream_max_rounds = (
                cli_max_rounds
                or stream_approved_rounds
                or 1
            ) if is_gate_loop else 1
            if policy and policy['max_rounds'] is not None:
                stream_max_rounds = min(stream_max_rounds, policy['max_rounds'])
            force_serial_ws = bool(
                not readonly and not use_iso_wt and wt_reason in (
                    'disabled_by_env', 'disabled_by_profile', 'windows_interop', 'explicit_in_place',
                )
            )
            extra_ref_kw = {'ref_files': stream_ref_files} if stream_ref_files else {}
            with _workspace_guard(root, None if readonly else scopes, force_serial=force_serial_ws) as snapshot_peers:
                snap_ignored = None if readonly else _snapshot_ignore_dirs_for(
                    scopes, include_build=bool((stream.get('verify_cmd') or '').strip())
                )
                snap_patterns = read_agentignore_patterns(root) + output_patterns
                wt_cm = (
                    worktree.create_isolated_worktree(
                        root, mode=wt_reason, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns, scopes=scopes,
                    )
                    if use_iso_wt
                    else contextlib.nullcontext(None)
                )
                with (
                    wt_cm as wt,
                    contextlib.ExitStack() as ref_cleanup,
                ):
                    if wt is not None and eff_smoke_cmd:
                        smoke_timeout = (_positive_int(stream.get('smoke_timeout'))
                                         or getattr(args, 'smoke_timeout', 60))
                        result['smoke_check'] = worktree.run_worktree_smoke_check(
                            wt, eff_smoke_cmd, timeout_sec=smoke_timeout, negative_scope_files=negative,
                        )
                    if is_gate_loop:
                        ref_cleanup.enter_context(_salvage_uncommitted_gate(
                            args, wt, scopes, result, sid, worker_changes=all_worker_changed, negative=negative,
                        ))
                    exec_root = wt.iso_root if wt is not None else root
                    exec_target = (
                        (wt.iso_root / target.relative_to(root)) if target.is_file() else wt.iso_root
                    ) if wt is not None else target
                    verify_env_base = wt.tool_env if wt is not None else None
                    batch_invoke_extra = dict(extra_ref_kw)
                    block_contract = _block_contract(stream.get('subtask', '') + '\n' + contract, root,
                                                     scopes, readonly, negative)
                    if block_contract:
                        batch_invoke_extra['block_contract'] = block_contract
                    if wt is not None:
                        result['isolated_worktree'] = True
                        result['isolated_worktree_mode'] = wt.mode
                        batch_invoke_extra['extra_env'] = wt.tool_env
                        batch_invoke_extra['logical_target_dir'] = root
                    if not readonly:
                        batch_invoke_extra['soft_timeout_wrapup'] = False
                    gate_references = {'cleanup': ref_cleanup} if is_gate_loop and stream_ref_files and prefix == 'codex' else None
                    use_compact_batch = _should_use_paper_compact_schema(
                        args, target, files, readonly, stream['kind'], stream=stream,
                    )
                    batch_schema = PAPER_COMPACT_TASK_SCHEMA if use_compact_batch else TASK_JSON_SCHEMA
                    if stream.get('result_schema') == 'structured_review':
                        batch_schema = PAPER_COMPACT_AUDIT_SCHEMA if use_compact_batch else AUDIT_JSON_SCHEMA
                    if use_compact_batch:
                        result['compact_findings'] = True
                    base_batch_prompt = _task_prompt(
                        stream['kind'], caller_label, exec_target, readonly, scopes,
                        stream.get('subtask', ''), _input_contract(files, negative, contract),
                    )
                    if use_compact_batch:
                        base_batch_prompt += PAPER_COMPACT_PROMPT_DIRECTIVE
                    if stream.get('result_schema') == 'structured_review':
                        base_batch_prompt += '\n按审查结构返回 findings、read_files 与 unread_files，每项发现附原文件、行号与证据。'
                    round_history = []
                    round_invocations = []
                    last_verify_error = ''
                    all_verify_changed = set()
                    all_peer_masked_entries = []
                    owned_claim_entries = []
                    fold = os.name == 'nt' or root.as_posix().startswith('/mnt/')
                    stream_initial_snap = None
                    stream_initial_keys = None
                    stream_fast_stat = None
                    stream_initial_hashes = {}
                    latest_exec_snap = None
                    net_worker_changed = []

                    def _host_snap_lock():
                        return (
                            worktree.worktree_commit_lock(root, label='工作区一致性快照')
                            if wt is None
                            else contextlib.nullcontext()
                        )

                    def _capture_initial_scope_hashes(snap_dict):
                        # 在 fast_stat 模式下为白名单内有界普通文件预采初始 SHA-256，用于多轮 A->B->A 还原核验。
                        hashes = {}
                        total_hashed_bytes = 0
                        for rel_k, val in snap_dict.items():
                            if rel_k == '.' or rel_k.endswith('/') or not isinstance(val, str) or not val.startswith('stat:'):
                                continue
                            if scopes and not _scope_matches(rel_k, scopes, fold):
                                continue
                            if len(hashes) >= 256 or total_hashed_bytes >= 16 * 1024 * 1024:
                                break
                            fpath = exec_root / rel_k
                            try:
                                if _is_link(fpath):
                                    continue
                                st_obj = fpath.lstat()
                                if not stat.S_ISREG(st_obj.st_mode) or st_obj.st_size > 4 * 1024 * 1024:
                                    continue
                                with fpath.open('rb') as fh:
                                    digest = hashlib.file_digest(fh, 'sha256').hexdigest()
                                hashes[rel_k] = (stat.S_IMODE(st_obj.st_mode), digest)
                                total_hashed_bytes += st_obj.st_size
                            except OSError:
                                continue
                        return hashes

                    def _is_restored_fast_stat(rel_path, before_val, after_val):
                        if not (isinstance(before_val, str) and isinstance(after_val, str)):
                            return False
                        if not (before_val.startswith('stat:') and after_val.startswith('stat:')):
                            return False
                        b_parts = before_val.split(':')
                        a_parts = after_val.split(':')
                        if len(b_parts) >= 6 and len(a_parts) >= 6:
                            # stat:size:mtime:ctime:mode:sha256
                            if b_parts[1] == a_parts[1] and b_parts[4] == a_parts[4] and b_parts[5] == a_parts[5]:
                                return True
                        init_meta = stream_initial_hashes.get(rel_path)
                        if init_meta is not None:
                            fpath = exec_root / rel_path
                            try:
                                if not _is_link(fpath):
                                    st_obj = fpath.lstat()
                                    if stat.S_ISREG(st_obj.st_mode):
                                        with fpath.open('rb') as fh:
                                            cur_digest = hashlib.file_digest(fh, 'sha256').hexdigest()
                                        if (stat.S_IMODE(st_obj.st_mode), cur_digest) == init_meta:
                                            return True
                            except OSError:
                                return False
                        return False

                    def _settle_multi_round_net_changes():
                        nonlocal net_worker_changed
                        net_worker_changed = sorted(all_worker_changed)
                        if not (stream_max_rounds > 1 and not readonly and stream_initial_snap is not None):
                            return
                        if result.get('scope_verified') is not True:
                            return
                        final_snap = latest_exec_snap
                        if not isinstance(final_snap, dict):
                            try:
                                with _host_snap_lock():
                                    final_snap = snapshot_files(
                                        exec_root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns,
                                        fast_stat=stream_fast_stat,
                                    )
                            except (HarnessError, OSError) as snap_exc:
                                result['scope_verified'] = False
                                result['scope_check'] = 'unverified'
                                result['changed_files'] = None
                                result.setdefault('scope_error', str(snap_exc))
                                return
                        net_changed = changed_files(stream_initial_snap, final_snap)
                        masked_paths = {entry[0] for entry in all_peer_masked_entries}
                        if masked_paths:
                            net_changed = [p for p in net_changed if p not in masked_paths]
                        if stream_fast_stat:
                            net_changed = [
                                p for p in net_changed
                                if not _is_restored_fast_stat(p, stream_initial_snap.get(p), final_snap.get(p))
                            ]
                        net_worker_changed = sorted(p for p in net_changed if p in all_worker_changed)
                        attributed_paths = (
                            all_worker_changed
                            | set(result.get('verification_scope_violations') or ())
                            | set(result.get('scope_violations') or ())
                        )
                        net_attributed = sorted(p for p in net_changed if p in attributed_paths)
                        result['changed_files'] = net_attributed
                        if result['status'] == 'ok' and not net_attributed:
                            result['no_files_changed'] = True
                            result['no_files_changed_notice'] = '可写门禁流验收通过但起止净改动为空。'

                    agent_timeout = _positive_int(stream.get('timeout')) or int(args.timeout)
                    verify_timeout = (
                        _positive_int(stream.get('verify_timeout'))
                        or _positive_int(getattr(args, 'verify_timeout', None))
                        or min(300, max(1, agent_timeout))
                    )
                    verify_stall_timeout = (
                        _positive_int(stream.get('verify_stall_timeout')) or getattr(args, 'verify_stall_timeout', None)
                    )
                    explicit_stream_wall = (
                        _positive_int(stream.get('stream_wall_timeout'))
                        or _positive_int(getattr(args, 'stream_wall_timeout', None))
                    )
                    if explicit_stream_wall:
                        stream_wall_timeout = explicit_stream_wall
                    elif get_driver(prefix).supports_streaming_stall_watchdog and agent_timeout >= 60:
                        elastic_round_cap = max(
                            agent_timeout,
                            _positive_int(_headless_tunables().get('sliding_max_wall_cap_sec'))
                            or max(1800, agent_timeout * 3),
                        ) + (90 if readonly else 0)
                        stream_wall_timeout = (
                            elastic_round_cap * stream_max_rounds
                            + (verify_timeout * stream_max_rounds if stream.get('verify_cmd') else 0)
                        )
                    else:
                        stream_wall_timeout = (
                            agent_timeout * stream_max_rounds
                            + (verify_timeout * stream_max_rounds if stream.get('verify_cmd') else 0)
                        )
                    ckpt_file = ckpt_hashes = ckpt_sig = None
                    approved_tid = str((getattr(args, '_approved_ticket', None) or {}).get('ticket_id') or getattr(args, 'ticket', '') or '').strip()
                    ckpt_scope_id = _safe_state_id(approved_tid or batch_obs.run_id)
                    if readonly and files:
                        ckpt_key = _compute_shard_checkpoint_key(
                            root, files, stream_line_ranges,
                            {
                                'engine': profile['spec'],
                                'model': profile.get('model') or '',
                                'tier': profile.get('cli_effort') or '',
                                'isolation': options['isolation'],
                                'clean_room': bool(options['clean_room']),
                                'compact_findings': bool(use_compact_batch),
                                'task_prompt': base_batch_prompt,
                                'agent_type': stream.get('agent_type') or 'readonly-collaborator',
                                'schema': batch_schema,
                            },
                            reference_records=ref_records,
                        )
                        if ckpt_key is not None:
                            ckpt_hashes, ckpt_sig = ckpt_key
                            resolved_b_pdir = resolve_dispatch_plan_dir(getattr(args, 'plan_dir', None), caller=getattr(args, 'caller', None))
                            if not _observation_paths_inside_roots(
                                resolved_b_pdir, [s.get('target') for s in streams if s.get('target')],
                            ):
                                ckpt_file = resolved_b_pdir / 'checkpoints' / ckpt_scope_id / f"{_safe_stream_segment(stream['stream_id'])}.json"
                    stream_ephemeral_globs = tuple(stream.get('verify_ephemeral_globs') or ())
                    stream_loop_started = time.monotonic()

                    def _stream_remaining_wall():
                        return stream_wall_timeout - (time.monotonic() - stream_loop_started)

                    try:
                        for round_num in range(1, stream_max_rounds + 1):
                            rem_round = _stream_remaining_wall()
                            if rem_round <= 0:
                                raise HarnessError(
                                    f'流总墙钟耗时超出预算 ({stream_wall_timeout}s)',
                                    'timeout',
                                    timeout_kind='stream_wall_timeout',
                                    timeout_sec=stream_wall_timeout,
                                )
                            round_start = time.monotonic()
                            with _host_snap_lock():
                                before = snapshot_files(
                                    exec_root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns,
                                    fast_stat=stream_fast_stat,
                                )
                            if stream_initial_snap is None:
                                stream_initial_snap = before
                                stream_initial_keys = {
                                    (k.casefold() if fold else k) for k in before
                                }
                                stream_fast_stat = any(
                                    isinstance(val, str) and val.startswith('stat:')
                                    for key, val in before.items()
                                    if key != '.' and not key.endswith('/')
                                )
                                if stream_max_rounds > 1 and not readonly and stream_fast_stat:
                                    stream_initial_hashes = _capture_initial_scope_hashes(before)
                            if round_num > 1:
                                # 进入新一轮返修前清除上轮残留顶层正文与验收字段，防止本轮失败后误导终态。
                                for _stale_k in ('result', 'verification_executed', 'verify_exit_code',
                                                 'verify_output_tail', 'verify_timed_out', 'no_files_changed', 'no_files_changed_notice'):
                                    result.pop(_stale_k, None)
                            round_inv = {} if stream_max_rounds > 1 else invocation
                            round_prompt = (
                                base_batch_prompt
                                if round_num == 1
                                else (
                                    base_batch_prompt
                                    + f"\n\n第 {round_num - 1} 轮验收命令（{stream['verify_cmd']}）未通过，请依据真实报错修复，严禁放宽容差或删改断言：\n"
                                    + last_verify_error[-3500:]
                                    + _GATE_OUT_OF_SCOPE_REPAIR_NOTICE
                                )
                            )
                            round_exc = None
                            round_inv_snapshot = None
                            round_worker_changed = []
                            try:
                                stream_stall = stream.get('stall_timeout') or getattr(args, 'stall_timeout', None)
                                round_obs_kw = {'observer': batch_obs, 'stream_id': stream['stream_id'], 'round_num': round_num}
                                if stream_stall is not None:
                                    round_obs_kw['stall_timeout_sec'] = stream_stall
                                if explicit_stream_wall:
                                    round_obs_kw['max_wall_cap_sec'] = max(1, int(math.ceil(_stream_remaining_wall())))
                                round_invoke_extra = {
                                    **batch_invoke_extra,
                                    **_filter_obs_kwargs('invoke_engine', invoke_engine, round_obs_kw),
                                }
                                if round_num >= 2 and is_gate_loop and last_verify_error:
                                    cited_contract = _verifier_cited_out_of_scope_contract(
                                        last_verify_error, root, scopes, negative,
                                    )
                                    if cited_contract:
                                        merged_contract = dict(batch_invoke_extra.get('block_contract') or {})
                                        merged_contract.update(cited_contract)
                                        round_invoke_extra['block_contract'] = merged_contract
                                cached_ckpt = (
                                    _load_shard_checkpoint(ckpt_file, ckpt_hashes, ckpt_sig)
                                    if (approved_tid and ckpt_file is not None and ckpt_hashes is not None and ckpt_sig)
                                    else None
                                )
                                if cached_ckpt is not None:
                                    round_inv.update(cached_ckpt.get('invocation') or {})
                                    round_inv['checkpoint_resumed'] = True
                                    round_inv['checkpoint_file'] = str(ckpt_file)
                                    result['result'] = cached_ckpt['result']
                                    result['status'] = 'ok'
                                    result['checkpoint_resumed'] = True
                                else:
                                    worker = invoke_engine
                                    if is_gate_loop:
                                        worker = functools.partial(
                                            _invoke_gate_round, worker, previous=round_history[-1] if round_history else None,
                                            round_number=round_num, isolated=wt is not None, gate_references=gate_references,
                                        )
                                    eff_agent_timeout = max(1, min(agent_timeout, int(math.ceil(_stream_remaining_wall()))))
                                    if use_compact_batch:
                                        round_inv['compact_findings'] = True
                                    result['result'] = worker(profile['spec'], exec_root, round_prompt, backends,
                                                                     batch_schema, readonly, eff_agent_timeout,
                                                                     agent=stream.get('agent_type') or 'readonly-collaborator',
                                                                     stage_files=files or None,
                                                                     ephemeral=options['clean_room'] or stream.get('ephemeral', False),
                                                                     plan_dir=getattr(args, 'plan_dir', ''), write_scope=scopes,
                                                                     effort=profile.get('cli_effort'),
                                                                     retry_quota=args.retry_quota,
                                                                     profile=profile, receipt=round_inv, batch=quota_batch,
                                                                      clean_room=options['clean_room'],
                                                                      isolation=options['isolation'],
                                                                     inline_readonly=stream.get('inline_readonly', args.inline_readonly),
                                                                     file_line_ranges=stream_line_ranges,
                                                                     caller=getattr(args, 'caller', None),
                                                                     **round_invoke_extra)
                                    if use_compact_batch:
                                        round_inv['compact_findings'] = True
                                    result['status'] = 'ok'
                            except Exception as _r_exc:
                                round_exc = _r_exc
                                if result.get('status') != 'scope_violation':
                                    result['status'] = getattr(_r_exc, 'status', 'failed')
                            finally:
                                if wt is not None and isinstance(round_inv, dict):
                                    round_inv['target_dir'] = str(root)
                                    round_inv.setdefault('worktree_exec_dir', str(wt.iso_root))
                                if stream_max_rounds > 1:
                                    round_inv_snapshot = dict(round_inv)
                                    round_invocations.append(round_inv_snapshot)
                                    # 从本轮凭据重建顶层 invocation，防止上一轮 argv/returncode 残留污染未启动轮次，仅显式保留累计用量与历史。
                                    latest_inv_meta = {k: v for k, v in round_inv.items() if k != 'token_usage'}
                                    invocation.clear()
                                    invocation.update(latest_inv_meta)
                                    invocation['round_invocations'] = list(round_invocations)
                                    invocation['token_usage'] = _fold_round_usage(round_invocations)
                                else:
                                    round_inv_snapshot = dict(round_inv)
                                scope_after_snap = {}
                                with _host_snap_lock():
                                    scope = _safe_changes_report(
                                        before, exec_root, scopes, readonly, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns,
                                        out_after=scope_after_snap,
                                    )
                                if scope_after_snap:
                                    latest_exec_snap = scope_after_snap
                                round_end = time.monotonic()
                                staged_declared = bool(readonly and invocation.get('staged_readonly_workspace'))
                                staged_scope = invocation.pop('staged_scope', None)
                                if isinstance(round_inv_snapshot, dict):
                                    round_inv_snapshot.pop('staged_scope', None)
                                staged_missing = staged_declared and not isinstance(staged_scope, dict)
                                staged_violations = list(staged_scope.get('scope_violations') or ()) if isinstance(staged_scope, dict) else []
                                staged_ok = (
                                    False if staged_missing
                                    else ((staged_scope.get('scope_verified', False) is True) if isinstance(staged_scope, dict) else True)
                                )
                                if isinstance(staged_scope, dict):
                                    scope = _merge_staged_scope_report(scope, staged_scope)
                                elif staged_missing:
                                    scope = dict(scope)
                                    scope['scope_verified'] = False
                                    scope['scope_check'] = 'staged_scope_missing'
                                    scope.setdefault('scope_error', '已声明暂存只读工作区但缺少 staged_scope 核验报告')
                                cur_peers = () if wt is not None else snapshot_peers()
                                peer_masked = [p for p in (scope.get('scope_violations') or []) if cur_peers and _scope_matches(p, cur_peers, fold)]
                                for field in ('changed_files', 'scope_violations'):
                                    if cur_peers and scope[field] is not None:
                                        scope[field] = [p for p in scope[field] if not _scope_matches(p, cur_peers, fold)]
                                if peer_masked:
                                    for mp in peer_masked:
                                        mp_val = scope_after_snap.get(mp)
                                        if mp_val is None and mp.endswith('/'):
                                            mp_val = scope_after_snap.get(mp.rstrip('/'))
                                        all_peer_masked_entries.append((
                                            mp,
                                            mp_val,
                                            round_start,
                                            round_end,
                                        ))
                                    result['_peer_masked'] = (str(root), fold, list(all_peer_masked_entries))
                                # OS 级强制只读沙箱且快照（含暂存目录）核验无越界时，主目录变动源于外部并发进程，记录而不误判 scope_violation。
                                if (
                                    readonly
                                    and invocation.get('os_readonly_enforced') is True
                                    and scope.get('scope_verified') is True
                                    and staged_ok
                                    and not staged_violations
                                    and scope.get('scope_violations')
                                ):
                                    result['external_concurrent_changes'] = list(scope['scope_violations'])
                                    scope['scope_violations'] = []
                                    scope['changed_files'] = []
                                    scope['scope_check'] = 'external_concurrent_drift'
                                if (
                                    not readonly
                                    and wt is None
                                    and scope.get('scope_verified') is True
                                    and not scope.get('scope_violations')
                                    and round_inv.get('invocation_started') is not False
                                    and isinstance(scope.get('changed_files'), list)
                                    and scope['changed_files']
                                ):
                                    viol_set = set(scope.get('scope_violations') or ())
                                    for cp in scope['changed_files']:
                                        if cp not in viol_set and (not scopes or _scope_matches(cp, scopes, fold)):
                                            cp_val = scope_after_snap.get(cp)
                                            if cp_val is None and cp.endswith('/'):
                                                cp_val = scope_after_snap.get(cp.rstrip('/'))
                                            owned_claim_entries.append((
                                                cp,
                                                cp_val,
                                                round_start,
                                                round_end,
                                            ))
                                    if owned_claim_entries:
                                        result['_owned_claims'] = (str(root), fold, list(owned_claim_entries))
                                if isinstance(scope.get('changed_files'), list):
                                    round_worker_changed = list(scope['changed_files'])
                                    all_worker_changed.update(round_worker_changed)
                                result.update(scope)
                                if scope.get('scope_violations'):
                                    result['status'] = 'scope_violation'
                                elif not scope.get('scope_verified'):
                                    result['status'] = 'failed'
                                elif result['status'] == 'ok' and stream['kind'] == 'code' and not scope.get('changed_files'):
                                    result['no_files_changed'] = True
                                    result['no_files_changed_notice'] = '可写编码流退出码为 0 但磁盘零改动，请核查是否因门禁或前置条件停手。'
                            round_meta = {
                                'round': round_num,
                                'status': result['status'],
                                'model': result.get('model'),
                                'provider_session_id': round_inv_snapshot.get('provider_session_id') if isinstance(round_inv_snapshot, dict) else None,
                                'token_usage': round_inv_snapshot.get('token_usage') if isinstance(round_inv_snapshot, dict) else None,
                                'invocation': round_inv_snapshot,
                                'scope_verified': result.get('scope_verified'),
                                'scope_violations': list(result.get('scope_violations') or []),
                                'worker_changed_files': list(round_worker_changed),
                            }
                            if round_exc is not None:
                                if result['status'] == 'blocked' and getattr(round_exc, 'details', {}).get('blockage'):
                                    round_meta['blockage'] = round_exc.details['blockage']
                                if stream_max_rounds > 1 or stream.get('verify_cmd'):
                                    round_history.append({
                                        **round_meta,
                                        'passed': False,
                                        'verification_executed': False,
                                        'verify_exit_code': None,
                                        'error': str(round_exc),
                                    })
                                    result['rounds_used'] = round_num
                                    result['round_history'] = list(round_history)
                                raise round_exc
                            if result['status'] != 'ok':
                                if stream_max_rounds > 1 or stream.get('verify_cmd'):
                                    round_history.append({
                                        **round_meta,
                                        'passed': False,
                                        'verification_executed': False,
                                        'verify_exit_code': None,
                                    })
                                    result['rounds_used'] = round_num
                                    result['round_history'] = list(round_history)
                                break
                            if readonly and ckpt_hashes is not None:
                                citation = round_inv.get('citation_audit') or {}
                                observed = set(citation.get('actual_files_read') or ()) | set(citation.get('inlined_files') or ())
                                staged_refs = round_inv.get('ref_files') or []
                                bound_names = set(ckpt_hashes) | {r['logical_path'] for r in ref_records}
                                for rec in staged_refs:
                                    bound_names.update(rec.get(k) for k in ('mirror_display', 'mirror_rel_path', 'mirror_path'))
                                refs_match = not staged_refs or (
                                    [(r.get('logical_path'), r.get('sha256')) for r in staged_refs]
                                    == [(r['logical_path'], r['sha256']) for r in ref_records]
                                )
                                if (refs_match and not (observed - bound_names)
                                        and _readonly_source_hashes(root, files) == ckpt_hashes):
                                    result['readonly_inputs_sha256'] = _readonly_input_digest(ckpt_hashes, ref_records)
                                else:
                                    # 缺少读取时的字节凭据，下次须重新运行。
                                    ckpt_file = None
                                    result['readonly_reuse_unavailable'] = True
                            if (
                                readonly
                                and not result.get('checkpoint_resumed')
                                and ckpt_file is not None
                                and ckpt_hashes is not None
                                and ckpt_sig
                                and isinstance(result.get('result'), dict)
                            ):
                                _save_shard_checkpoint(ckpt_file, {
                                    'stream_id': stream['stream_id'],
                                    'status': 'ok',
                                    'input_sha256': ckpt_hashes,
                                    'spec_sig': ckpt_sig,
                                    'result': result['result'],
                                    'invocation': dict(round_inv),
                                })
                                round_inv['checkpoint_file'] = str(ckpt_file)
                                invocation['checkpoint_file'] = str(ckpt_file)
                            if (
                                stream['kind'] == 'polish'
                                and isinstance(result.get('result'), dict)
                                and isinstance(result['result'].get('content'), str)
                            ):
                                result['grounding_audit'] = _compute_polish_grounding_audit(
                                    target, result['result']['content'], stream.get('subtask', '')
                                )
                            if not readonly and stream.get('verify_cmd'):
                                verify_env = _build_verify_env(verify_env_base)
                                with _host_snap_lock():
                                    after_worker_snap = snapshot_files(
                                        exec_root, ignore_dirs=snap_ignored, ignore_patterns=snap_patterns,
                                        fast_stat=stream_fast_stat,
                                    )
                                verify_start = time.monotonic()
                                verify_exc = None
                                verification = None
                                batch_obs.mark_stream_phase(
                                    stream['stream_id'], 'verifying', round_num=round_num,
                                    summary=f'{stream["stream_id"]} verify_cmd round={round_num}',
                                )
                                try:
                                    _enforce_human_locks(profile['spec'], writable=True, round_number=round_num)
                                    rem_verify = _stream_remaining_wall()
                                    if rem_verify <= 0:
                                        raise HarnessError(
                                            f'流总墙钟耗时超出预算 ({stream_wall_timeout}s)，验收命令未能在剩余预算内启动',
                                            'timeout',
                                            timeout_kind='stream_wall_timeout',
                                            timeout_sec=stream_wall_timeout,
                                            process_started=False,
                                        )
                                    eff_verify_to = max(1, min(verify_timeout, int(math.ceil(rem_verify))))
                                    verification = _run_observed_verification(
                                        stream['verify_cmd'], exec_root, timeout=eff_verify_to, env=verify_env,
                                        observer=batch_obs, client=prefix, stream_id=stream['stream_id'],
                                         stall_timeout=verify_stall_timeout,
                                    )
                                except Exception as _v_exc:
                                    verify_exc = _v_exc
                                if verify_exc is None and verification is not None:
                                    verify_full = ((verification.stdout or '') + '\n' + (verification.stderr or '')).strip()
                                    v_exit_code = verification.returncode
                                    v_passed = v_exit_code == 0
                                    verify_started = True
                                else:
                                    v_details = getattr(verify_exc, 'details', {}) or {}
                                    v_out = getattr(verify_exc, '_raw_partial_stdout', None)
                                    if v_out is None:
                                        v_out = v_details.get('partial_stdout', '')
                                    v_err = getattr(verify_exc, '_raw_partial_stderr', None)
                                    if v_err is None:
                                        v_err = v_details.get('partial_stderr', '')
                                    verify_full = '\n'.join(p for p in (str(v_out or '').strip(), str(v_err or '').strip(), str(verify_exc)) if p).strip()
                                    v_exit_code = v_details.get('returncode')
                                    v_passed = False
                                    verify_started = bool(v_details.get('process_started'))
                                result['verification_executed'] = verify_started
                                result['verify_exit_code'] = v_exit_code
                                result['verify_output_tail'] = verify_full[-2000:]
                                result['rounds_used'] = round_num
                                round_entry = {
                                    **round_meta,
                                    'passed': v_passed,
                                    'verification_executed': verify_started,
                                    'verify_exit_code': v_exit_code,
                                    'verify_output_tail': verify_full[-2000:],
                                    'status': (
                                        'ok' if v_passed
                                        else (getattr(verify_exc, 'status', 'failed') if verify_exc is not None else 'verification_failed')
                                    ),
                                }
                                if verify_exc is not None:
                                    round_entry['error'] = str(verify_exc)
                                # W5: 每一轮 verify_cmd 结束后（含异常路径）均执行范围复核（防首轮失败或超时写出越界文件）；
                                # 同时豁免标准构建与测试缓存目录产物（build/dist/target/.pytest_cache 等），不误杀常规构建验收。
                                verify_after_snap = {}
                                with _host_snap_lock():
                                    post_verify_scope = _safe_changes_report(
                                        after_worker_snap, exec_root, scopes, False,
                                        ignore_dirs=snap_ignored, ignore_patterns=snap_patterns,
                                        out_after=verify_after_snap,
                                    )
                                if verify_after_snap:
                                    latest_exec_snap = verify_after_snap
                                verify_end = time.monotonic()
                                v_peers = () if wt is not None else snapshot_peers()
                                v_peer_masked = [
                                    p for p in (post_verify_scope.get('scope_violations') or [])
                                    if v_peers and _scope_matches(p, v_peers, fold)
                                ]
                                for field in ('changed_files', 'scope_violations'):
                                    if v_peers and post_verify_scope[field] is not None:
                                        post_verify_scope[field] = [
                                            p for p in post_verify_scope[field]
                                            if not _scope_matches(p, v_peers, fold)
                                        ]
                                if v_peer_masked:
                                    for mp in v_peer_masked:
                                        mp_val = verify_after_snap.get(mp)
                                        if mp_val is None and mp.endswith('/'):
                                            mp_val = verify_after_snap.get(mp.rstrip('/'))
                                        all_peer_masked_entries.append((
                                            mp,
                                            mp_val,
                                            verify_start,
                                            verify_end,
                                        ))
                                    result['_peer_masked'] = (str(root), fold, list(all_peer_masked_entries))
                                v_changed = post_verify_scope.get('changed_files')
                                if isinstance(v_changed, list):
                                    all_verify_changed.update(v_changed)
                                    round_entry['verification_changed_files'] = list(v_changed)
                                if not post_verify_scope.get('scope_verified', True):
                                    result['scope_verified'] = False
                                    result['scope_check'] = 'post_verify_snapshot'
                                    result['changed_files'] = None
                                    if post_verify_scope.get('scope_error'):
                                        result['scope_error'] = post_verify_scope['scope_error']
                                    if post_verify_scope.get('scope_error_path'):
                                        result['scope_error_path'] = post_verify_scope['scope_error_path']
                                    if post_verify_scope.get('scope_error_unreadable'):
                                        result['scope_error_unreadable'] = True
                                    round_entry['passed'] = False
                                    round_entry['scope_verified'] = False
                                    round_entry['status'] = 'failed'
                                    round_history.append(round_entry)
                                    result['status'] = 'failed'
                                    break
                                v_tier_c = []
                                v_tier_b = []
                                for p in (post_verify_scope.get('scope_violations') or ()):
                                    v_cls = _classify_verify_side_effect(
                                        p, initial_keys=stream_initial_keys, negative=negative,
                                        fold=fold, ephemeral_globs=stream_ephemeral_globs,
                                    )
                                    if v_cls == 'C':
                                        v_tier_c.append(p)
                                    elif v_cls == 'B':
                                        v_tier_b.append(p)
                                if v_tier_c:
                                    result['verification_scope_violations'] = sorted(
                                        set(result.get('verification_scope_violations') or ()) | set(v_tier_c)
                                    )
                                    result['scope_violations'] = sorted(
                                        set(result.get('scope_violations') or ()) | set(v_tier_c)
                                    )
                                    result['changed_files'] = sorted(
                                        set(result.get('changed_files') or ()) | set(v_tier_c)
                                    )
                                    result['scope_check'] = 'post_verify_snapshot'
                                    round_entry['passed'] = False
                                    round_entry['status'] = 'scope_violation'
                                    round_entry['scope_violations'] = v_tier_c
                                    round_entry['verification_scope_violations'] = v_tier_c
                                    round_history.append(round_entry)
                                    result['status'] = 'scope_violation'
                                    break
                                if verify_exc is not None:
                                    v_status = getattr(verify_exc, 'status', 'failed')
                                    if v_status == 'timeout':
                                        round_entry['verify_timed_out'] = True
                                        result['verify_timed_out'] = True
                                    if v_tier_b:
                                        round_entry['verify_side_effects_tier_b'] = sorted(v_tier_b)
                                        result['verify_side_effects_tier_b'] = sorted(
                                            set(result.get('verify_side_effects_tier_b') or ()) | set(v_tier_b)
                                        )
                                    round_history.append(round_entry)
                                    v_det = {
                                        k: v for k, v in (getattr(verify_exc, 'details', {}) or {}).items()
                                        if k not in ('status', 'changed_files', 'scope_verified', 'scope_violations', 'returncode')
                                    }
                                    result['status'] = v_status
                                    result.update(error=str(verify_exc), **v_det)
                                    break
                                previous = round_history[-1] if round_history else None
                                if v_passed:
                                    if v_tier_b:
                                        round_entry['passed'] = False
                                        round_entry['status'] = 'verify_dirty_worktree'
                                        round_entry['verify_dirty_lockfiles'] = sorted(v_tier_b)
                                        round_entry['error'] = (
                                            f'验收命令退出码为 0 但生成了未授权依赖锁文件（{", ".join(sorted(v_tier_b))}），'
                                            '已阻断脏工作树自动合并并保存草稿补丁'
                                        )
                                        round_history.append(round_entry)
                                        result['status'] = 'verify_dirty_worktree'
                                        result['scope_check'] = 'post_verify_snapshot'
                                        result['verify_dirty_lockfiles'] = sorted(v_tier_b)
                                        result['error'] = round_entry['error']
                                        break
                                    round_history.append(round_entry)
                                    result['status'] = 'ok'
                                    break
                                if v_tier_b:
                                    round_entry['verify_side_effects_tier_b'] = sorted(v_tier_b)
                                    result['verify_side_effects_tier_b'] = sorted(
                                        set(result.get('verify_side_effects_tier_b') or ()) | set(v_tier_b)
                                    )
                                    if round_num < stream_max_rounds:
                                        cleaned_b = _cleanup_verify_tier_b_files(
                                            exec_root, v_tier_b, initial_keys=stream_initial_keys, fold=fold,
                                        )
                                        if cleaned_b:
                                            round_entry['cleaned_tier_b_files'] = cleaned_b
                                round_history.append(round_entry)
                                result['status'] = 'verification_failed'
                                last_verify_error = verify_full
                                prev_verify_substantive = [
                                    p for p in ((previous or {}).get('verification_changed_files') or ())
                                    if _classify_verify_side_effect(
                                        p, initial_keys=stream_initial_keys, negative=negative,
                                        fold=fold, ephemeral_globs=stream_ephemeral_globs,
                                    ) != 'A'
                                ]
                                if (round_num >= 2 and is_gate_loop
                                        and not round_worker_changed
                                        and not prev_verify_substantive
                                        and _same_gate_verification_failure(round_entry, previous)):
                                    round_entry['verify_stalled_identical_failure'] = True
                                    result['verify_stalled_identical_failure'] = True
                                    break
                            else:
                                break
                    finally:
                        if stream_max_rounds > 1 and round_history:
                            result['round_history'] = list(round_history)
                        if all_verify_changed:
                            result['verification_changed_files'] = sorted(all_verify_changed)
                        _settle_multi_round_net_changes()
                    if wt is not None:
                        if (
                            result['status'] == 'ok'
                            and result.get('scope_verified')
                            and not result.get('scope_violations')
                        ):
                            commit_paths = net_worker_changed if stream.get('verify_cmd') else None
                            commit_t0 = time.monotonic()
                            commit_res = worktree.commit_isolated_changes(
                                wt, scopes, allowed_paths=commit_paths,
                                engine=profile['spec'], round_number=round_num,
                            )
                            commit_t1 = time.monotonic()
                            if commit_res.get('committed'):
                                committed_files = list(commit_res.get('committed_files', []))
                                result['isolated_worktree_committed'] = True
                                result['committed_files'] = committed_files
                                result['changed_files'] = list(committed_files)
                                result['committed_file_digests'] = _committed_file_digests(root, committed_files)
                                if not committed_files and stream.get('verify_cmd'):
                                    result['no_files_changed'] = True
                                    result.setdefault('no_files_changed_notice', '可写门禁流验收通过但起止净改动为空。')
                                # 混合波次中将成功原子回写到宿主仓的授权路径登记入 _owned_claims，避免同波次共享目录流误背 scope_violation
                                commit_snaps = commit_res.get('committed_snapshots') or {}
                                wt_claim_entries = []
                                for cp in committed_files:
                                    if not scopes or _scope_matches(cp, scopes, fold):
                                        cp_val = (
                                            commit_snaps[cp]
                                            if cp in commit_snaps
                                            else worktree._snapshot_single_entry(root, cp.rstrip('/'))
                                        )
                                        wt_claim_entries.append((
                                            cp,
                                            cp_val,
                                            commit_t0,
                                            commit_t1,
                                        ))
                                if wt_claim_entries:
                                    result['_owned_claims'] = (str(root), fold, wt_claim_entries)
                            else:
                                sr = commit_res.get('scope_report') or {}
                                viols = sorted(
                                    set(result.get('scope_violations') or ()) | set(sr.get('scope_violations') or ())
                                )
                                result['scope_violations'] = viols
                                result['status'] = 'scope_violation' if viols else 'failed'
                                _mark_uncommitted_worktree_changes(
                                    result,
                                    iso_changes=sorted(all_worker_changed | set(result.get('changed_files') or ())),
                                )
                        else:
                            _mark_uncommitted_worktree_changes(
                                result,
                                iso_changes=sorted(all_worker_changed | set(result.get('changed_files') or ())),
                            )
                    if not readonly and result['status'] == 'ok':
                        final_changes = sorted(
                            set(result.get('changed_files') or ())
                            | set(result.get('verification_changed_files') or ())
                        )
                        if wt is None and final_changes:
                            result['committed_file_digests'] = _committed_file_digests(root, final_changes)
                        elif not (result.get('committed_files') or final_changes):
                            result['retry_scope_snapshot'] = _retry_scope_snapshot(root, scopes)
        except Exception as exc:
            status = getattr(exc, 'status', 'failed')
            details = getattr(exc, 'details', {})
            if result['status'] != 'scope_violation' and not (status == 'blocked' and result.get('scope_verified') is False):
                result['status'] = status
            result.update(error=str(exc), **details)
            if status == 'blocked' and result['status'] != 'blocked':
                result.pop('blockage', None)
                result['error'] = result.get('scope_error') or '工作区写入范围核验未通过'
            if result.get('isolated_worktree') and result.get('isolated_worktree_committed') is not True:
                rb_failed = (
                    details.get('rollback_ok') is False
                    or bool(details.get('rollback_errors'))
                    or details.get('host_changes_unverified') is True
                )
                _mark_uncommitted_worktree_changes(
                    result,
                    iso_changes=sorted(all_worker_changed | set(result.get('changed_files') or ())),
                    rollback_failed=rb_failed,
                    host_residual_changes=details.get('host_residual_changes'),
                )
            if status == 'quota_exhausted':
                with lock:
                    blocked.add(prefix)
                if (not args.dry_run and not details.get('quota_cooldown')
                        and not details.get('preflight_blocked') and not details.get('queue_aborted')):
                    _record_quota_exhausted(prefix, backends[prefix], str(exc), batch=quota_batch)
        finally:
            result['succeeded'] = result['status'] == 'ok'
            result['elapsed_sec'] = round(time.monotonic() - started, 6)
            result['token_usage'] = invocation.get('token_usage') or extract_cli_token_usage(prefix, '')
            _attach_four_status_fields(result, readonly=(stream.get('kind') not in ('code', 'gate')))
            batch_obs.mark_stream_finished(
                stream['stream_id'],
                result['status'],
                stalled=bool(invocation.get('stalled') or result.get('timeout_kind') == 'stall_no_progress'),
            )
        return result
    if not args.dry_run:
        primary_root = None
        for _st in streams:
            try:
                _tp = Path(str(_st.get('target') or '')).expanduser().resolve()
                if _tp.exists():
                    primary_root = _tp if _tp.is_dir() else _tp.parent
                    break
            except OSError:
                continue
        if primary_root is not None:
            args._reconcile_target_root = primary_root
            args._reconcile_baseline = capture_reconcile_baseline(
                primary_root, ignore_patterns=_dispatch_snapshot_patterns(args, primary_root),
                capture_snapshot=False,
            )
    waves = {}
    for index, stream in enumerate(streams):
        groups = waves.setdefault(stream.get('wave', 1), {})
        groups.setdefault(_engine_parts(stream['engine'])[0], []).append((index, stream))
    def run_backend(item):
        with _facade.facade_context(parent_facade_id):
            prefix, group = item
            stagger_sec = _facade.resolve('_AGY_BATCH_LAUNCH_STAGGER_SEC', _AGY_BATCH_LAUNCH_STAGGER_SEC)
            stagger = stagger_sec if (prefix == 'agy' and not args.dry_run and len(group) > 1) else 0.0
            stagger_lock = threading.Lock()
            next_launch_at = [0.0]

            def run_paced(stream):
                with _facade.facade_context(parent_facade_id):
                    if stagger > 0.0:
                        delay = 0.0
                        with stagger_lock:
                            now = time.monotonic()
                            if next_launch_at[0] > now:
                                delay = next_launch_at[0] - now
                                next_launch_at[0] += stagger
                            else:
                                next_launch_at[0] = now + stagger
                        if delay > 0.0:
                            time.sleep(delay)
                    return run(stream)

            with concurrent.futures.ThreadPoolExecutor(max_workers=_positive_int(limits.get(prefix)) or 2) as pool:
                return list(zip((index for index, _ in group), pool.map(run_paced, (stream for _, stream in group))))
    results = [None] * len(streams)
    retained_waves = iter(sorted(retained_failed_writes.items()))
    prior_failed = next(retained_waves, None)
    for wave, groups in sorted(waves.items()):
        while prior_failed is not None and prior_failed[0] < wave:
            failed_writes.extend(prior_failed[1])
            prior_failed = next(retained_waves, None)
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(groups)) as pool:
            for group in pool.map(run_backend, groups.items()):
                for index, result in group:
                    results[index] = result
        wave_items = list(itertools.chain.from_iterable(groups.values()))
        # B10-2 / W4:
        # - 隔离工作树流（wt is not None）仅在 succeeded 且原子提交成功后认领已回写授权路径；
        # - 共享目录流（wt is None）禁止未启动、预检/额度/票据失败、越界或零改动流认领；
        # - 认领匹配强制同哈希（m_val == o_val），移除 m_t1 <= o_t1 宽容项，严防越界覆写逃逸。
        _NON_CLAIMABLE_STATUSES = frozenset({
            'scope_violation', 'quota_exhausted', 'ticket_invalid', 'upstream_wave_failed', 'cancelled',
        })
        owned_by_root = {}
        for index, stream in wave_items:
            res_i = results[index]
            owned_meta = res_i.pop('_owned_claims', None)
            if not owned_meta or stream['kind'] not in ('code', 'gate'):
                continue
            if res_i.get('scope_verified') is not True or res_i.get('scope_violations'):
                continue
            if res_i.get('isolated_worktree'):
                if res_i.get('succeeded') is not True or res_i.get('isolated_worktree_committed') is not True:
                    continue
            else:
                inv_i = res_i.get('invocation') if isinstance(res_i.get('invocation'), dict) else {}
                if (
                    res_i.get('status') in _NON_CLAIMABLE_STATUSES
                    or res_i.get('preflight_blocked')
                    or res_i.get('queue_aborted')
                    or inv_i.get('invocation_started') is False
                    or not res_i.get('changed_files')
                ):
                    continue
            o_rkey, o_fold, o_entries = owned_meta
            for o_path, o_val, o_t0, o_t1 in o_entries:
                norm_k = o_path.rstrip('/').casefold() if o_fold else o_path.rstrip('/')
                owned_by_root.setdefault(o_rkey, {}).setdefault(norm_k, []).append(
                    (index, o_val, o_t0, o_t1)
                )
        for index, stream in wave_items:
            masked = results[index].pop('_peer_masked', None)
            if masked:
                rkey, fold, entries = masked
                root_claims = owned_by_root.get(rkey, {})
                unclaimed = []
                for p, m_val, m_t0, m_t1 in entries:
                    norm_p = p.rstrip('/').casefold() if fold else p.rstrip('/')
                    claimants = root_claims.get(norm_p, ())
                    legit_owner = any(
                        owner_idx != index
                        and o_t0 <= m_t1
                        and m_t0 <= o_t1
                        and m_val == o_val
                        for owner_idx, o_val, o_t0, o_t1 in claimants
                    )
                    if not legit_owner:
                        unclaimed.append(p)
                unclaimed = sorted(dict.fromkeys(unclaimed))
                if unclaimed:
                    results[index]['changed_files'] = sorted(set(results[index].get('changed_files') or ()) | set(unclaimed))
                    results[index]['scope_violations'] = sorted(set(results[index].get('scope_violations') or ()) | set(unclaimed))
                    results[index].pop('no_files_changed', None)
                    results[index].pop('no_files_changed_notice', None)
                    results[index].update(status='scope_violation', succeeded=False)
                    _attach_four_status_fields(results[index], readonly=(stream.get('kind') not in ('code', 'gate')))
                    batch_obs.mark_stream_finished(stream['stream_id'], 'scope_violation')
            writable_location = results[index].pop('_wave_write_scope', None)
            if results[index]['succeeded']:
                succeeded_stream_ids.add(stream['stream_id'])
            elif writable_location is not None:
                failed_writes.append((stream['stream_id'], *writable_location))
    if previous_run_id:
        for root_p, expected_h in baseline_heads.items():
            cur_h = _git_head(root_p)
            if (expected_h or cur_h) and cur_h != expected_h:
                raise HarnessError('补跑期间仓库 git HEAD 发生漂移，拒绝合并前次复用结果', 'retry_baseline_drifted')
        newly_touched = set()
        for row in results:
            if row.get('succeeded') is True:
                _, r_root = locations[row['stream_id']]
                for key in ('committed_files', 'changed_files', 'verification_changed_files'):
                    for rel in (row.get(key) or ()):
                        if isinstance(rel, str) and rel:
                            newly_touched.add(r_root / rel.rstrip('/'))
        for st in headless_streams:
            sid = st['stream_id']
            if sid in retained_results and retained_results[sid].get('succeeded') is True and st['kind'] in ('code', 'gate'):
                _, r_root = _batch_stream_location(st)
                r_scopes = _stream_write_scopes(st.get('write_scope'))
                _check_retry_file_digests(retained_results[sid], r_root, r_scopes, ignore_paths=newly_touched)
        merged = {**retained_results, **{row['stream_id']: row for row in results}}
        results = [merged[st['stream_id']] for st in headless_streams if st['stream_id'] in merged]
    total_headless_streams = len(results)
    succeeded_count = sum(1 for s in results if s.get('succeeded'))
    failed_count = total_headless_streams - succeeded_count
    blocked_count = sum(s.get('status') == 'blocked' for s in results)
    all_failed = bool(total_headless_streams > 0 and succeeded_count == 0)
    if total_headless_streams > 0 and succeeded_count == total_headless_streams:
        delivery_outcome = 'ok'
    elif all_failed:
        delivery_outcome = 'failed'
    else:
        delivery_outcome = 'partial'
    batch_final_status = 'ok' if all(s['succeeded'] for s in results) else 'partial'
    if results and blocked_count == total_headless_streams:
        batch_final_status = 'blocked'
    out_payload = {
        'status': batch_final_status,
        'delivery_outcome': delivery_outcome,
        'succeeded_count': succeeded_count,
        'failed_count': failed_count,
        'blocked_count': blocked_count,
        'total_headless_streams': total_headless_streams,
        'all_failed': all_failed,
        'streams': results,
    }
    if previous_run_id:
        out_payload.update(
            retried_from_run_id=previous_run_id,
            reused_stream_ids=[row['stream_id'] for row in results
                               if row['stream_id'] in retained_results and row.get('succeeded') is True],
        )
    if any(s.get('verify_stalled_identical_failure') for s in results):
        out_payload['verify_stalled_identical_failure'] = True
    if native_streams:
        out_payload['skipped_native_streams'] = [
            {
                'stream_id': s.get('stream_id'),
                'channel': s.get('channel'),
                'client': s.get('client'),
                'agent_type': s.get('agent_type'),
                'note': '原生通道须由 caller 客户端内部按获批票据执行，batch 已跳过',
            }
            for s in native_streams
        ]
    return _dispatch_print(args, out_payload)


def _positive_arg(raw):
    value = _positive_int(raw)
    if value is None:
        raise argparse.ArgumentTypeError('必须为正整数')
    return value


def _unredact_local_path(raw):
    text = str(raw or '').replace('<HOME>', str(Path.home())).replace('<TEMP>', tempfile.gettempdir())
    return Path(text) if text else Path()


def _normalize_file_line_ranges(raw_ranges, root_path=None, *, fold=False):
    """规范化文件行段映射，用于续接票据精确匹配与透传。"""
    if not isinstance(raw_ranges, dict):
        return {}
    out = {}
    for rk, rv in raw_ranges.items():
        if not (isinstance(rv, (list, tuple)) and len(rv) == 2):
            continue
        s_raw, e_raw = rv[0], rv[1]
        if isinstance(s_raw, bool) or isinstance(e_raw, bool):
            continue
        try:
            ls, le = int(s_raw), int(e_raw)
        except (TypeError, ValueError):
            continue
        if ls <= 0 or le < ls:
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
        out[norm_k.casefold() if fold else norm_k] = (ls, le)
    return out


def _infer_followup_kind(source, previous):
    for candidate in (previous.get('kind'), source.get('kind')):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip().lower()
    if (
        'side' in previous
        or 'shard_id' in previous
        or 'completed_units' in source
        or 'consensus_findings' in source
        or previous.get('agent_type') == 'readonly-auditor'
    ):
        return 'audit'
    return 'task'


@_close_observer_on_error
def cmd_followup(args):
    if _requests_clean_room(vars(args)):
        raise HarnessError(_FOLLOWUP_CLEAN_ROOM_ERROR, 'clean_room_violation')
    _begin_dispatch(args)
    source = _read_json(_unredact_local_path(args.receipt).expanduser())
    if not isinstance(source, dict):
        raise HarnessError('无法读取原会话回执')
    candidates = []
    source_streams = _result_streams(source)
    clean_room_without_session = False
    for stream in source_streams:
        default_id = f'{stream["side"]}:{stream.get("shard_id")}' if 'side' in stream else f'S{stream.get("round", 1)}'
        alt_id = f'{stream["side"]}-S{stream.get("shard_id")}' if 'side' in stream else ''
        sid = stream.get('stream_id') or default_id
        if args.stream and args.stream not in (str(sid), alt_id):
            continue
        invocation = stream.get('invocation') or {}
        previous = {**stream, **invocation}
        clean_room = (_requests_clean_room(stream) or _requests_clean_room(invocation)
                      or _requests_clean_room(source))
        if previous.get('provider_session_id'):
            candidates.append((previous, clean_room))
        elif clean_room:
            clean_room_without_session = True
    if not candidates and clean_room_without_session:
        raise HarnessError(_FOLLOWUP_CLEAN_ROOM_ERROR, 'clean_room_violation')
    if len(candidates) != 1:
        raise HarnessError('回执中未找到唯一可续接会话，请核对 --stream 和 provider_session_id')
    previous, clean_room = candidates[0]
    salvage = previous.get('timeout_salvage') if isinstance(previous.get('timeout_salvage'), dict) else None
    if salvage is None and len(source_streams) == 1 and isinstance(source.get('timeout_salvage'), dict):
        salvage = source.get('timeout_salvage')
    root = _unredact_local_path(previous.get('target_dir') or source.get('target') or '')
    readonly = previous.get('readonly', source.get('readonly'))
    engine = previous.get('engine') or source.get('engine')
    options = _dispatch_options(args, stream=previous, execute=True)
    if options['plane'] == 'native':
        raise HarnessError(_NATIVE_EXECUTION_ERROR, 'plane_incompatible')
    if isinstance(engine, str):
        _check_headless_backend(engine, resolve_caller(args.caller), False,
                                getattr(args, 'allow_nested_headless_agy', False))
    if not root.is_absolute() or not root.is_dir() or type(readonly) is not bool or not isinstance(engine, str):
        raise HarnessError('回执缺少有效的原工作目录、引擎或读写属性')
    root = root.resolve()
    scopes = _scope_patterns(previous.get('write_scope', source.get('write_scope', [])))
    cli_followup_refs = getattr(args, 'ref_files', None) or []
    if cli_followup_refs:
        followup_ref_files = _validate_ref_files(cli_followup_refs, target_dir=root, unredact=False)
    else:
        raw_prev_refs = previous.get('ref_files') or source.get('ref_files') or []
        followup_ref_files = _validate_ref_files(raw_prev_refs, target_dir=root, unredact=True) if raw_prev_refs else []
    prev_model = (
        previous.get('model')
        or previous.get('actual_model')
        or previous.get('model_requested_to_cli')
        or source.get('model')
    )
    raw_line_ranges = previous.get('file_line_ranges')
    if not isinstance(raw_line_ranges, dict):
        raw_line_ranges = source.get('file_line_ranges') if isinstance(source.get('file_line_ranges'), dict) else None
    prev_line_ranges = (
        {
            str(k): list(v)
            for k, v in raw_line_ranges.items()
            if isinstance(v, (list, tuple)) and len(v) == 2
        }
        if isinstance(raw_line_ranges, dict) else None
    ) or None
    fold = os.name == 'nt' or root.as_posix().startswith('/mnt/')
    prev_norm_ranges = _normalize_file_line_ranges(prev_line_ranges, root, fold=fold)
    ticket = getattr(args, '_approved_ticket', None)
    if ticket:
        prev_prefix, prev_spec_model = _engine_parts(engine)
        prev_eff_model = prev_model or ('' if prev_spec_model in ('', 'default') or prev_spec_model.startswith('@') else prev_spec_model)
        prev_iso, _ = _effective_isolation(
            prev_prefix, previous.get('isolation', ''), clean_room=bool(previous.get('clean_room', False)),
        )

        def _followup_stream_matches(s):
            if s.get('channel', 'cae_harness_headless') != 'cae_harness_headless':
                return False
            st_target = Path(s['target']).resolve()
            if not (st_target == root or (st_target.is_file() and st_target.parent == root)):
                return False
            if (s['kind'] not in ('code', 'gate')) != readonly:
                return False
            if not (readonly or _scope_subset_of(scopes, s.get('write_scope') or [], target_root=root)):
                return False
            if args.timeout > s['timeout']:
                return False
            st_prefix, st_spec_model = _engine_parts(s.get('engine') or '')
            if st_prefix != prev_prefix:
                return False
            st_model = (
                s.get('model')
                or (s.get('execution_profile') or {}).get('model')
                or ('' if st_spec_model in ('', 'default') or st_spec_model.startswith('@') else st_spec_model)
            )
            if st_model and prev_eff_model and st_model != prev_eff_model:
                return False
            st_iso, _ = _effective_isolation(
                st_prefix, s.get('isolation', ''), clean_room=bool(s.get('clean_room', False)),
            )
            if st_iso != prev_iso:
                return False
            st_norm_ranges = _normalize_file_line_ranges(s.get('file_line_ranges'), root, fold=fold)
            if st_norm_ranges != prev_norm_ranges:
                return False
            return _resolve_ref_files(None, s, target_dir=root) == followup_ref_files

        matched = [s for s in ticket['streams'] if _followup_stream_matches(s)]
        if not matched:
            raise HarnessError('续接目标、引擎、模型、隔离模式、参考文件、行段范围、读写范围或超时与获批票据不一致', 'ticket_invalid')
    if clean_room or (salvage and _requests_clean_room(salvage)):
        raise HarnessError(_FOLLOWUP_CLEAN_ROOM_ERROR, 'clean_room_violation')
    blocked, warning = _resume_blocker({**previous, 'timeout_salvage': salvage})
    if blocked:
        _reject_resume(previous.get('provider_session_id'), blocked, warning)
    followup_text = _task_text(args)
    prompt = ('续接原会话，保持其工作目录和输入范围。' +
              ('仅作只读核对。' if readonly else f'允许写入范围 {scopes}。') +
              '\n' + followup_text + '\n按给定 JSON Schema 返回结果。')
    prev_status = str(previous.get('status') or source.get('status') or '').strip().lower()
    was_timeout = prev_status == 'timeout' or bool(salvage)
    explicit_effort = str(getattr(args, 'effort', '') or getattr(args, 'tier', '') or '').strip().lower()
    prev_tier = str(previous.get('tier') or '').strip().lower()
    if explicit_effort and explicit_effort != 'auto':
        followup_tier = explicit_effort
    elif was_timeout and prev_tier in ('auto', 'max', 'xhigh', 'high', ''):
        followup_tier = str(_headless_tunables().get('followup_default_effort') or 'medium').strip().lower()
    else:
        followup_tier = previous.get('tier')
    followup_kind = _infer_followup_kind(source, previous)
    prev_files = previous.get('files') if previous.get('files') is not None else previous.get('planned_files')
    prev_compact_ctx = (
        {'compact_findings': bool(previous.get('compact_findings', source.get('compact_findings')))}
        if ('compact_findings' in previous or (isinstance(source, dict) and 'compact_findings' in source))
        else None
    )
    use_compact_fu = _should_use_paper_compact_schema(
        args, root, prev_files, readonly, followup_kind, previous=prev_compact_ctx,
    )
    if use_compact_fu:
        followup_schema = PAPER_COMPACT_AUDIT_SCHEMA if followup_kind == 'audit' else PAPER_COMPACT_TASK_SCHEMA
        prompt += PAPER_COMPACT_PROMPT_DIRECTIVE
    else:
        followup_schema = AUDIT_JSON_SCHEMA if followup_kind == 'audit' else TASK_JSON_SCHEMA
    invocation, payload = ({'compact_findings': True} if use_compact_fu else {}), {
        'target': str(root),
        'engine': engine,
        'model': prev_model,
        'readonly': readonly,
        'kind': followup_kind,
        **({'compact_findings': True} if use_compact_fu else {}),
    }
    if prev_line_ranges:
        payload['file_line_ranges'] = prev_line_ranges
    if followup_ref_files:
        payload['ref_files'] = list(followup_ref_files)
    try:
        _enforce_human_locks(engine, writable=not readonly)
    except HarnessError as exc:
        return _dispatch_print(args, {**payload, 'status': exc.status, 'error': str(exc), **exc.details,
                                      'changed_files': [], 'scope_verified': True, 'invocation': invocation})
    if args.dry_run:
        return _dispatch_print(args, {**payload, 'status': 'ok', 'dry_run': True, 'followup_tier': followup_tier,
                                      'changed_files': [], 'scope_violations': [], 'scope_verified': True, 'invocation': invocation})
    backends = _args_backends(args, refresh_model_cache=False)
    ignored = None if readonly else _snapshot_ignore_dirs_for(scopes)
    patterns = _dispatch_snapshot_patterns(args, root)
    before = snapshot_files(root, ignore_dirs=ignored, ignore_patterns=patterns)
    args._reconcile_target_root = root
    args._reconcile_baseline = capture_reconcile_baseline(
        root, ignore_dirs=ignored, ignore_patterns=patterns, pre_snapshot=before,
    )
    raw_session_plan_dir = str(previous.get('session_plan_dir') or '').strip()
    state = args.plan_dir or (str(_unredact_local_path(raw_session_plan_dir)) if raw_session_plan_dir else '')
    default_agent = 'readonly-auditor' if followup_kind == 'audit' else 'readonly-collaborator'
    extra_followup_kw = {}
    block_contract = _block_contract(followup_text, root, scopes, readonly)
    if block_contract and followup_schema in (TASK_JSON_SCHEMA, PAPER_COMPACT_TASK_SCHEMA):
        extra_followup_kw['block_contract'] = block_contract
    if prev_line_ranges:
        extra_followup_kw['file_line_ranges'] = prev_line_ranges
    if followup_ref_files:
        extra_followup_kw['ref_files'] = followup_ref_files
    if not readonly:
        extra_followup_kw['soft_timeout_wrapup'] = False
    followup_sid = str(getattr(args, 'stream', '') or previous.get('stream_id') or 'S1')
    followup_obs = _make_run_observer(
        args,
        'followup',
        streams_meta=[{
            'stream_id': followup_sid,
            'engine': engine,
            'model': prev_model or '',
            'kind': followup_kind,
            'readonly': readonly,
            'timeout': args.timeout,
            'stall_timeout_sec': getattr(args, 'stall_timeout', None),
        }],
        target_roots=(root,),
    )
    obs_kw = {'observer': followup_obs, 'stream_id': followup_sid}
    if getattr(args, 'stall_timeout', None) is not None:
        obs_kw['stall_timeout_sec'] = args.stall_timeout
    extra_followup_kw.update(_filter_obs_kwargs('invoke_engine', invoke_engine, obs_kw))
    followup_final_status = 'failed'
    try:
        try:
            payload['result'] = invoke_engine(engine, root, prompt, backends, followup_schema, readonly, args.timeout,
                                              previous.get('agent_type') or default_agent, prev_files,
                                              followup_tier, retry_quota=args.retry_quota, receipt=invocation,
                                              clean_room=bool(previous.get('clean_room', False)),
                                              isolation=previous.get('isolation', ''),
                                              resume=previous, plan_dir=state, write_scope=scopes, inline_readonly=False,
                                              caller=getattr(args, 'caller', None), **extra_followup_kw)
            payload['status'] = 'ok'
        except HarnessError as exc:
            payload.update(status=exc.status, error=str(exc), **exc.details)
        if invocation.get('actual_model') or invocation.get('model_requested_to_cli'):
            payload['model'] = invocation.get('actual_model') or invocation.get('model_requested_to_cli')
        scope = _safe_changes_report(before, root, scopes, readonly, ignore_dirs=ignored, ignore_patterns=patterns)
        staged_declared = bool(readonly and invocation.get('staged_readonly_workspace'))
        staged_scope = invocation.pop('staged_scope', None)
        if isinstance(staged_scope, dict):
            scope = _merge_staged_scope_report(scope, staged_scope)
        elif staged_declared:
            scope = dict(scope)
            scope['scope_verified'] = False
            scope['scope_check'] = 'staged_scope_missing'
            scope.setdefault('scope_error', '已声明暂存只读工作区但缺少 staged_scope 核验报告')
        if scope['scope_violations'] or not scope['scope_verified']:
            payload['status'] = 'scope_violation' if scope['scope_violations'] else 'failed'
            if payload.pop('blockage', None) is not None:
                payload['error'] = scope.get('scope_error') or '工作区写入范围核验未通过'
        followup_final_status = payload.get('status', 'failed')
    finally:
        followup_obs.mark_stream_finished(
            followup_sid,
            followup_final_status,
            stalled=bool(invocation.get('stalled') or payload.get('timeout_kind') == 'stall_no_progress'),
        )
    return _dispatch_print(args, {**payload, **scope, 'invocation': invocation})


class _DispatchChannelAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        namespace._channel_explicit = True


def build_arg_parser():
    hd = _headless_tunables()
    default_shard = int(hd.get('default_shard_tokens') or 120_000)
    default_rounds = int(hd.get('default_gate_max_rounds') or 3)
    default_timeout = int(hd.get('default_timeout_sec') or 600)
    parser = argparse.ArgumentParser(description='Antigravity / Codex / Claude Code / DeepSeek Harness 对等任务与审计编排', allow_abbrev=False)
    sub = parser.add_subparsers(dest='subcommand', required=True)
    locks = sub.add_parser('human-locks', allow_abbrev=False, help='离线查看发起调度的宿主人工硬锁及当前会话同步状态',
                           description='管理员在发起调度的宿主固定系统目录维护 human_locks.json。force_readonly 为布尔值；'
                           'disabled_backends 为 agy、codex、claude、dsh 的列表；disabled_writable_channels 为 '
                           'cae_harness_headless、native_subagent、native_workflow、native_swarm 的列表；'
                           'max_rounds 为每次门禁最大工作轮数。策略及执行检查的程序应受操作系统权限保护。'
                           'DSH 原生工具由文件沙箱和操作系统权限约束。')
    locks.add_argument('--caller', default='auto')
    locks.add_argument('--plan-dir', help='会话观察记录目录')
    locks.add_argument('--session-id', default='')
    locks.add_argument('--sync-generation', help='确认已重新读取指定代次，仅更新会话观察记录')
    probe = sub.add_parser('probe', help='只读探测程序与配置，认证和执行能力分别验证', allow_abbrev=False)
    probe.add_argument('--discover-models', action='store_true', help='显式执行 agy models 与 agy usage 查询并刷新本地目录及额度缓存')
    probe.add_argument('--refresh-usage', action='store_true', help='显式执行 agy usage --json 刷新本地 Antigravity 额度缓存（零模型 Token 消耗）')
    assess = sub.add_parser('assess', help='只读评估程序、目录元数据和任务选路', allow_abbrev=False)
    assess.add_argument('--discover-models', action='store_true', help='显式执行 agy models 查询，结果仅用于本次评估')
    assess.add_argument('--refresh-usage', action='store_true', help='显式执行 agy usage --json 刷新本地 Antigravity 额度缓存')
    grounding = sub.add_parser('check-grounding', help='文档与重写润色阶段的零黑名单确定性事实锚定核验', allow_abbrev=False)
    grounding.add_argument('--target', default='.', help='待核验的文档文件或目录路径')
    grounding.add_argument('--root', default='', help='锚点扫描根目录（省略时按工作区类型自动推断）')
    grounding.add_argument('--mode', choices=['auto', 'software', 'paper'], default='auto',
                           help='核验模式：auto 按文件类型分派（.tex 走 paper，其余走 software）；software 校验代码配置标识符；paper 面向科研论文与专著')
    grounding.add_argument('--base-ref', default='', help='可选 Git 基线引用（如 HEAD），额外拦截改写期间新增的无依据领域短语')
    diff_group = grounding.add_mutually_exclusive_group()
    diff_group.add_argument('--diff-ref', default='', help='可选 Git 引用（如 HEAD），对比改稿前后科学数值与定理环境守恒性')
    diff_group.add_argument('--before', default='', help='可选旧稿文件路径（拒绝符号链接），对比改稿前后科学数值与定理环境守恒性')
    grounding.add_argument('--allow-diff-updates', action='store_true',
                           help='显式放行改稿中主动更新的科学数值或定理环境（仅输出对账单，不在 --strict 下返回非零退出码）')
    grounding.add_argument('--allow-from-file', action='append', default=[], help='额外纳入允许锚点语料的说明或需求文件路径')
    grounding.add_argument('--strict', action='store_true', help='检出任何无依据标识符、缩写、定量数字或举例词干时返回非零退出码')
    grounding.add_argument('--doc-hygiene', action='store_true', help='额外执行通用文档卫生检查：计数与结构一致、补丁长句与斜杠串、跨文档逐字复读及入口页清晰度')
    grounding.add_argument('--hygiene-only', action='store_true', help='仅执行通用文档卫生检查（图件链接、定理证明完整度、计数一致、补丁长句与跨文档复读），跳过源码词法锚定')
    grounding.add_argument('--output', default='', help='可选将核验结果 JSON 写入指定文件路径')
    reconcile = sub.add_parser('reconcile', help='纯确定性离线机械对账表：核对实改与未更新代码/文档、强显式依赖与义务结算', allow_abbrev=False)
    reconcile.add_argument('--target', default='.', help='待对账的仓库或目录路径')
    reconcile.add_argument('--base-ref', default='', help='可选 Git 基线引用（如 HEAD 或提交哈希），用于独立点名核对工作区改动')
    reconcile.add_argument('--baseline-file', default='', help='由 --save-baseline 冻结的开工基线 JSON 路径')
    reconcile.add_argument('--save-baseline', default='', help='仅冻结当前工作区基线并写出至指定 JSON 路径，随后退出')
    reconcile.add_argument('--receipt', default='', help='可选派单回执 JSON 路径，将流终态、只读交付覆盖与引用核验并入对账表')
    reconcile.add_argument('--cross-check', default='', help='可选 cross-check 跨端汇总核对 JSON 路径，将共同盲区与分歧并入机械对账表')
    reconcile.add_argument('--obligations-file', default='', help='可选显式义务清单 JSON 文件路径（逐项核验 read/modify/review/test/final_audit）')
    reconcile.add_argument('--output-md', default='', help='显式指定机械对账 Markdown 输出路径（默认落盘至 plan-dir/reconcile/）')
    reconcile.add_argument('--plan-dir', default='', help='未传 --output-md 时用于存放机械对账表的状态目录路径')
    read_plan = sub.add_parser('read-plan', help='读前尺寸评估与保守层级分片规划：双口径防爆窗、超大单文件行段切分与多端波次编排', allow_abbrev=False)
    read_plan.add_argument('--target', default='.', help='待评估读取的目录或文件路径')
    read_plan.add_argument('--files', action='append', default=[], help='可选显式目标读取文件相对路径（可重复传入）')
    read_plan.add_argument('--shared-files', action='append', default=[], help='每片共享的核心裁定或接口规范文件相对路径（单独核扣内联与 Token 预算）')
    read_plan.add_argument('--core-files', action='append', default=[], help='高风险核心文件相对路径（在 risk-tiered 模式下优先安排跨端独立盲读）')
    read_plan.add_argument('--engines', action='append', default=[], help='参与评估与分片的引擎规格（可逗号分隔或重复传入，如 codex:@review,dsh:@review）')
    read_plan.add_argument('--cross-client-mode', choices=['single', 'risk-tiered', 'all-engines'], default='risk-tiered',
                           help='跨端读取策略：risk-tiered 核心片多端盲读其余分担（默认）；all-engines 全量每端独立读；single 单端分片')
    read_plan.add_argument('--shard-tokens', type=_positive_arg, help='可选覆写单片保守 Token 上限')
    read_plan.add_argument('--max-concurrency', type=_positive_arg, help='可选覆写单波次总并发上限（默认保守为 2 且受每端并发上限约束）')
    read_plan.add_argument('--context-used-tokens', type=int, default=0, help='当前主会话已占用的估算 Token 数，用于核算剩余安全预算')
    read_plan.add_argument('--include-dirs', action='append', default=[], help='显式纳入默认排除的归档或历史目录（如 历史探索）')
    read_plan.add_argument('--focus', default='', help='本轮只读评估关注焦点说明')
    read_plan.add_argument('--clean-room', action='store_true', help='为支持净室的后端在导出工作流中启用 clean_room 隔离')
    read_plan.add_argument('--emit-spec', default='', help='可选导出可直接交 plan --spec-file 审批的纯流数组 JSON 路径')
    read_plan.add_argument('--emit-native-workflow', default='',
                           help='导出带逐流异常隔离和 SHA-256 检查点的原生 run_workflow Python 脚本')
    read_plan.add_argument('--workflow-mode', choices=['sharded', 'heterogeneous-boost'], default='sharded',
                           help='原生工作流拓扑：sharded 纯同端分片（默认）；heterogeneous-boost 同端 Neon 初筛 + 外部 Codex 深究清单 + Neon 对抗复核')
    read_plan.add_argument('--external-receipt', default='',
                           help='配合 --workflow-mode heterogeneous-boost 绑定外部 Codex/DSH 回执 JSON 路径，零 Token 复用初筛检查点并运行跨端核对与对抗复核')
    read_plan.add_argument('--workflow-model', default='flash',
                           help='导出原生工作流中 agent() 使用的同端模型挡位（默认 flash）')
    read_plan.add_argument('--output-md', default='', help='显式指定阅读计划 Markdown 输出路径（默认落盘至 plan-dir/read_plans/）')
    read_plan.add_argument('--plan-dir', default='', help='阅读计划落盘状态目录路径')
    read_plan.add_argument('--session-id', default='', help='可选绑定当前会话标识以在压缩恢复时保留轻量阅读计划指针')
    cross_check = sub.add_parser('cross-check', help='跨端分片读取与独立汇总核对：覆盖矩阵、共同盲区、分歧保全与 R6 回源行号清单', allow_abbrev=False)
    cross_check.add_argument('--target', default='.', help='目标仓库根目录路径')
    cross_check.add_argument('--receipt', action='append', default=[], required=True, help='待汇总核对的派单回执 JSON 路径（支持重复传入多份）')
    cross_check.add_argument('--read-plan', default='', help='可选由 read-plan 生成的计划 JSON 路径，提供分母与跨片依赖边')
    cross_check.add_argument('--obligations-file', default='', help='可选显式义务清单 JSON 路径')
    cross_check.add_argument('--output-md', default='', help='显式指定跨端核对 Markdown 输出路径（默认落盘至 plan-dir/reconcile/）')
    cross_check.add_argument('--plan-dir', default='', help='跨端核对表落盘状态目录路径')
    status_cmd = sub.add_parser('status', allow_abbrev=False, help='纯离线只读查看单次或近期无头派单的实时运行态与双时间戳心跳')
    status_cmd.add_argument('--run-id', default='', help='可选指定单次派单 run_id；省略时列出近期运行态摘要')
    status_cmd.add_argument('--limit', type=_positive_arg, default=20, help='省略 --run-id 时最多返回的运行记录条数')
    status_cmd.add_argument('--plan-dir', default='', help='显式指定运行态与票据状态目录路径')
    trace_cmd = sub.add_parser('trace', allow_abbrev=False, help='纯离线只读分页拉取单次派单脱敏旁路事件轨迹（事件单页上限 64 KiB）')
    trace_cmd.add_argument('--run-id', required=True, help='待拉取轨迹的派单 run_id')
    trace_cmd.add_argument('--stream', default='', help='可选指定流 ID（如 S1、left-S1）；省略时取该 run 首个轨迹文件')
    trace_cmd.add_argument('--types', action='append', default=[], help='可选按事件类型过滤（逗号分隔或重复传入，如 reasoning,tool_call,warning）')
    trace_cmd.add_argument('--offset', type=int, default=0, help='字节分页起始游标（默认 0，衔接上页 next_offset）')
    trace_cmd.add_argument('--limit', type=_positive_arg, default=100, help='单页最多返回的事件条数（同时受 64 KiB 字节上限约束）')
    trace_cmd.add_argument('--plan-dir', default='', help='显式指定轨迹与票据状态目录路径')
    wait_cmd = sub.add_parser('wait', allow_abbrev=False, help='纯离线只读观察等待指定 run_id 的终态（超时仅结束观察）')
    wait_cmd.add_argument('--run-id', required=True, help='待观察等待的派单 run_id')
    wait_cmd.add_argument('--mode', choices=['all', 'any'], default='all', help='all 等待整次派单结算，any 在任一流进入终态时返回')
    wait_cmd.add_argument('--timeout', type=float, default=30.0, help='观察等待最长秒数（默认 30 秒，超时返回 observation_timeout 且不杀任务）')
    wait_cmd.add_argument('--poll-interval', type=float, default=0.5, help='只读轮询间隔秒数（0.05–5.0 秒，兼容 WSL2 /mnt/*）')
    wait_cmd.add_argument('--plan-dir', default='', help='显式指定运行态与票据状态目录路径')
    ack_bill_cmd = sub.add_parser('ack-bill', allow_abbrev=False, help='按 run_id 确定性核销重负载完工账单（供无钩子端或人工显式操作）')
    ack_bill_cmd.add_argument('--run-id', required=True, help='待核销的派单 run_id（完整哈希或至少 8 位十六进制前缀）')
    ack_bill_cmd.add_argument('--session-id', default='', help='可选指定会话标识符；省略时在当前状态目录下检索匹配 run_id')
    ack_bill_cmd.add_argument('--plan-dir', default='', help='显式指定确认票据与完工记录状态目录路径')
    ack_bill_cmd.add_argument('--notes', default='', help='可选核销备注说明')
    plan = sub.add_parser('plan', help='纯离线生成工作流确认票据与交接提示', allow_abbrev=False)
    plan.add_argument('--target', default='.')
    plan.add_argument('--kind', default='review', choices=['review', 'math', 'code', 'gate', 'direction', 'polish'])
    plan.add_argument('--engine', default='')
    plan.add_argument('--agent-type', default='')
    plan.add_argument('--model', default='')
    plan.add_argument('--clean-room', action='store_true')
    plan.add_argument('--write-scope', action='append', default=[])
    plan.add_argument('--verify-cmd', default='')
    plan.add_argument('--receipt-location', default='')
    plan.add_argument('--spec-file', default='', help='多流工作流配置 JSON 文件路径')
    plan.add_argument('--obligations-file', default='', help='可选显式义务清单 JSON 文件路径（随票据落盘并在完工机械对账中逐项结算）')
    plan.add_argument('--workflow-bg', default='', help='工作流背景说明')
    plan.add_argument('--workflow-goal', default='', help='工作流目标说明')
    plan.add_argument('--workflow-impact', default='', help='预计后果与影响范围说明')
    plan.add_argument('--save-ticket', action='store_true', help='即使未达重负载阈值也强制保存票据文件')
    plan.add_argument('--refresh-usage', action='store_true', help='生成票据前显式执行 agy usage --json 刷新本地 Antigravity 额度缓存（默认纯离线读缓存）')
    plan.add_argument('--allow-over-budget', action='store_true', help='允许只读流超过上下文窗口、安全输入预算或工具读预算')
    plan.add_argument('--full-json', action='store_true', help='标准输出保留完整票据 JSON（含 14 项长表与 execution_profile）；默认仅输出精简视图')
    actions = plan.add_mutually_exclusive_group()
    actions.add_argument('--approve-ticket', default='', help='按票据 ID 经二次可用性检查后登记为已批准状态')
    actions.add_argument('--resume-ticket', default='', help='按票据 ID 读取并刷新待决或已交接工作流状态')
    actions.add_argument('--mark-handed-off', default='', help='按票据 ID 将工作流标记为已交接状态')
    actions.add_argument('--cancel-ticket', default='', help='按票据 ID 取消待决或已交接工作流（已批准需加 --force）')
    plan.add_argument('--override-json', default='', help='配合 --approve-ticket 按 stream_id 微调 engine、tier 或 timeout 的 JSON 对象')
    plan.add_argument('--force', action='store_true', help='强制允许对已批准票据执行交接或状态重置')
    batch = sub.add_parser('batch', help='按后端限流执行独立工作流', allow_abbrev=False)
    batch.add_argument('--spec-file', default='', help='待执行的无头工作流列表 JSON 文件路径')
    batch.add_argument('--streams', action='append', default=[], help='仅执行所列流 ID，支持逗号分隔或重复传入')
    batch.add_argument('--retry-failed', default='', help='持原批准票据补跑失败流，传入前次 run_id 或回执 JSON 路径')
    batch.add_argument('--require-light', action='store_true', help='执行前按现行阈值复核，仅允许轻量只读工作流')
    batch.add_argument('--target', default='.', help='默认目标目录或文件路径')
    batch.add_argument('--kind', default='review', choices=['review', 'math', 'code', 'gate', 'direction', 'polish'],
                       help='默认子任务类型（当工作流条目未单独声明 kind 时生效）')
    batch.add_argument('--engine', default='', help='默认后端与模型规格')
    batch.add_argument('--clean-room', action='store_true',
                       help='纯净盲读模式（仅限 codex/cc/dsh 只读任务），等同 --isolation clean_room')
    batch.add_argument('--max-rounds', type=_positive_arg, default=None,
                       help='可选覆写 batch 中 gate 流的返修轮次上限（未声明时默认单轮）')
    audit = sub.add_parser('audit', help='单路或双路文件审计', allow_abbrev=False)
    audit.add_argument('--target', required=True)
    audit.add_argument('--focus', default='')
    audit.add_argument('--strategy', choices=['auto', 'single-pass', 'whole-1m', 'sharded'], default='auto')
    audit.add_argument('--single', action='store_true')
    audit.add_argument('--left', default='', help='左路引擎与模型规格（agy、codex、claude/cc、dsh；支持 role:*、<client>:<role>、精确 slug 或模糊别名）')
    audit.add_argument('--right', default='', help='右路引擎与模型规格（agy、codex、claude/cc、dsh；支持 role:*、<client>:<role>、精确 slug 或模糊别名）')
    audit.add_argument('--shard-tokens', type=_positive_arg, default=default_shard)
    audit.add_argument('--clean-room', action='store_true',
                       help='纯净盲读模式（仅限 codex/cc/dsh 只读审计），等同 --isolation clean_room')
    gate = sub.add_parser('gate', help='修改后运行明确验收命令', allow_abbrev=False)
    gate.add_argument('--target', required=True)
    gate.add_argument('--worker', default='', help='执行引擎与模型规格（agy、codex、claude/cc、dsh；支持 role:*、<client>:<role>、精确 slug 或模糊别名）')
    gate.add_argument('--verify-cmd', required=True)
    gate.add_argument('--clean-room', action='store_true')
    gate.add_argument('--negative-scope-file', action='append', default=[])
    task = sub.add_parser('task', help='通用审查、方向、润色、数学和代码任务', allow_abbrev=False)
    task.add_argument('--target', required=True)
    task.add_argument('--kind', required=True, choices=['review', 'direction', 'polish', 'math', 'code'])
    task.add_argument('--engine', default='', help='后端与模型规格（agy、codex、claude/cc、dsh；支持 role:*、<client>:<role>、精确 slug 或模糊别名）')
    task.add_argument('--base-commit')
    task.add_argument('--verify-cmd')
    task.add_argument('--clean-room', action='store_true',
                      help='纯净盲读模式（仅限 codex/cc/dsh 只读任务）：仅保留底层登录/API 凭据，剥离宿主机全局规则、钩子、全局技能及工作区自动加载的 AGENTS.md/CLAUDE.md')
    followup = sub.add_parser('followup', help='按既有回执续接指定会话', allow_abbrev=False)
    followup.add_argument('--receipt', required=True)
    followup.add_argument('--stream', default='')
    followup.add_argument('--effort', choices=list(EFFORT_LADDER), default='',
                          help='显式覆盖续接挡位（超时回执未指定时默认按配置降挡防再次超时）')
    followup.add_argument('--tier', choices=list(TIER_CHOICES), default='',
                          help='续接挡位策略别名（显式指定时优先生效）')
    for command in (plan, audit):
        shard_grp = command.add_mutually_exclusive_group()
        shard_grp.add_argument('--auto-shard', action='store_true',
                               help='显式对超阈值只读目标自动按结构与行段拆解为原子微片')
        shard_grp.add_argument('--allow-monolith', '--no-auto-shard', dest='allow_monolith', action='store_true',
                               help='关闭只读超阈值目标的自动微片化，保持单流整体发送')
    for command in (task, audit, plan, batch, followup):
        compact_grp = command.add_mutually_exclusive_group()
        compact_grp.add_argument('--compact-findings', action='store_true',
                                 help='强制启用限长禁代写散文的紧凑发现 Schema（审查 .tex 文件时默认自动启用）')
        compact_grp.add_argument('--full-prose', action='store_true',
                                 help='显式关闭 .tex 默认紧凑 Schema，允许完整自由文本回执')
    for command in (task, plan, batch):
        command.add_argument('--files', action='append', default=[])
        command.add_argument('--negative-scope-file', action='append', default=[])
    for command in (task, audit, gate, plan, batch, followup):
        command.add_argument('--context-mode', choices=['', *CONTEXT_MODE_CHOICES], default='')
        command.add_argument('--allow-nested-headless-agy', action='store_true',
                             help='仅上游驱动回归测试可显式放行 Antigravity 内嵌套无头 agy')
        command.add_argument(
            '--ref-files', action='append', default=[],
            help='可选工作区外只读参考文件绝对路径（可重复传入；启动前校验存在且非符号链接）',
        )
    for command in (task, audit, gate, plan, batch):
        command.add_argument('--plane', choices=PLANE_CHOICES, default='auto')
        command.add_argument('--worktree', choices=WORKTREE_MODE_CHOICES, default='auto')
        command.add_argument('--channel', choices=list(_PLAN_CHANNEL_LABELS), default=_HEADLESS_CHANNEL,
                             action=_DispatchChannelAction)
    for command in (gate, task, followup):
        group = command.add_mutually_exclusive_group(required=True)
        group.add_argument('--task', help='任务正文。可逐行声明“必需输入: 相对路径”“必须修改: 相对路径”或“必需环境变量: 名称”；含空格的路径加引号。')
        group.add_argument('--task-file', help='从 UTF-8 文件读取相同格式的任务正文')
    for command in (gate, task):
        command.add_argument('--write-scope', action='append', default=[])
        command.add_argument('--max-rounds', type=_positive_arg, default=default_rounds)
    for command in (gate, plan, batch):
        command.add_argument('--smoke-cmd', default='', help='在隔离工作树中先于模型执行的宿主冒烟命令')
        command.add_argument('--smoke-timeout', type=_positive_arg, default=60, help='冒烟命令墙钟超时秒数')
        command.add_argument('--verify-timeout', type=_positive_arg, default=None,
                             help='独立验收命令超时秒数（省略时默认 min(300, --timeout)）')
        command.add_argument('--stream-wall-timeout', type=_positive_arg, default=None,
                             help='可选单流多轮编码+验证总墙钟硬上限秒数')
    for command in (gate, task, plan, batch):
        command.add_argument('--verify-stall-timeout', type=_positive_arg, default=None,
                             help='验收命令的独立停滞看门狗超时秒数')
    for command in (probe, assess, grounding, reconcile, read_plan, cross_check, status_cmd, trace_cmd, wait_cmd, ack_bill_cmd, audit, gate, task, plan, batch, followup):
        command.add_argument('--caller', choices=['auto', 'codex', 'antigravity', 'claude', 'cc', 'dsh'], default='auto')
        if command not in (grounding, reconcile, cross_check, status_cmd, trace_cmd, wait_cmd, ack_bill_cmd):
            command.add_argument('--codex-input-budget', type=_positive_arg)
            command.add_argument('--agy-input-budget', type=_positive_arg)
            command.add_argument('--claude-input-budget', type=_positive_arg)
            command.add_argument('--dsh-input-budget', type=_positive_arg)
    for command in (audit, gate, task, plan, batch):
        command.add_argument('--tier', choices=list(TIER_CHOICES), default='auto',
                             help='挡位策略：auto 默认按角色槽位或单模型非委派最高挡选路（短润色用 medium、长润色用 high）；仅当用户要求降挡／省额度时切换分级自适应')
        command.add_argument('--fallback-on-quota', action='store_true',
                              help='目标触发额度熔断且未修改工作区时，优先回退发起方，再选择其他已就绪且未冷却的端')
        command.add_argument('--ephemeral', action='store_true', help='关闭本次无头会话的续接')
    for command in (audit, gate, task, plan, batch, followup):
        command.add_argument('--retry-quota', action='store_true',
                             help='用户确认已充值或额度恢复后，忽略本地额度冷却记录重试发起')
        command.add_argument('--timeout', type=_positive_arg, default=default_timeout)
        command.add_argument('--stall-timeout', type=_positive_arg, default=None,
                             help='可选无实质进展停滞看门狗超时秒数（基于 last_progress_at；未传时仅受 --timeout 硬上限约束）')
        command.add_argument('--dry-run', action='store_true')
    for command in (probe, assess, reconcile, read_plan, cross_check, status_cmd, trace_cmd, wait_cmd, ack_bill_cmd, audit, gate, task, plan, batch, followup):
        command.add_argument('--output', default='', help='将结构化结果写入指定 JSON 文件路径（默认自动脱敏）')
        command.add_argument('--no-redact-output', action='store_true', help='写入 --output 文件时保留未脱敏原始路径与统计字段')
        command.add_argument('--redact', action='store_true', help='对标准输出 JSON 启用路径、私网地址、用量比例与敏感键值脱敏')
    for command in (audit, gate, task, plan, batch, followup):
        command.add_argument('--user-prompt', default='', help='传入用户原话以锁定显式点名的后端、模型简称或挡位意图')
        command.add_argument('--session-id', default='', help='绑定当前会话标识符以关联待批票据与完工记录')
        command.add_argument('--plan-dir', default='', help='显式指定确认票据与运行回执状态目录路径')
        ticket_help = (
            '（误用拦截）plan 请改用 --approve-ticket / --resume-ticket / --mark-handed-off'
            if command is plan else '绑定已获批准的确认票据 ID 执行一致性核验'
        )
        command.add_argument('--ticket', default='', help=ticket_help)
    for command in (audit, gate, task, plan, batch):
        command.add_argument('--inline-readonly', action=argparse.BooleanOptionalAction, default=True,
                             help='为只读无头任务自动内联小文件带行号原文')
    for command in (audit, gate, task, plan, batch, read_plan):
        command.add_argument('--isolation', choices=list(ISOLATION_CHOICES), default='',
                             help='隔离级别：full 保留规则/钩子/技能；no_skills 仅剥离全局技能与斜杠命令；hooks_only 保留安全钩子并剥离全局规则/技能（仅 codex/claude）；clean_room 等同 --clean-room（仅只读 codex/claude/dsh）')
    return parser


def main():
    # 作为库被测试导入时不改宿主标准流；编码与取消状态只在 CLI 入口初始化。
    for name in ('stdin', 'stdout', 'stderr'):
        stream = getattr(sys, name, None)
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    _CANCELLED.clear()
    with QUOTA_LOCK:
        _SESSION_QUOTA_BLOCKED.clear()
    args = build_arg_parser().parse_args()
    diagnostics = ('probe', 'assess', 'check-grounding', 'reconcile', 'read-plan', 'cross-check', 'status', 'trace', 'wait', 'human-locks')
    if os.environ.get('CAE_HARNESS_DEPTH', '').strip() not in ('', '0') and (
        args.subcommand not in diagnostics or getattr(args, 'sync_generation', None) is not None
    ):
        sys.exit(_print({'status': 'failed', 'error': '子任务再次调用本编排器会形成递归派工，已拒绝'}))
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, _cancel_signal)
    try:
        handler = {
            'human-locks': cmd_human_locks,
            'probe': cmd_probe,
            'assess': cmd_assess,
            'check-grounding': cmd_check_grounding,
            'reconcile': cmd_reconcile,
            'read-plan': cmd_read_plan,
            'cross-check': cmd_cross_check,
            'status': cmd_status,
            'trace': cmd_trace,
            'wait': cmd_wait,
            'ack-bill': cmd_ack_bill,
            'audit': cmd_audit,
            'gate': cmd_gate,
            'task': cmd_task,
            'plan': cmd_plan,
            'batch': cmd_batch,
            'followup': cmd_followup,
        }[args.subcommand]
        code = handler(args)
    except HarnessError as exc:
        err_payload = {'status': exc.status, 'error': str(exc), 'caller': resolve_caller(args.caller), **exc.details}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        err_payload = {'status': 'failed', 'error': str(exc), 'caller': resolve_caller(args.caller)}
    else:
        sys.exit(code)
    if getattr(args, '_run_id', None):
        err_payload.setdefault('run_id', args._run_id)
    code = _print(_redact_public(err_payload) if getattr(args, 'redact', False) else err_payload)
    sys.exit(code)


_facade.wrap_module_functions(globals())



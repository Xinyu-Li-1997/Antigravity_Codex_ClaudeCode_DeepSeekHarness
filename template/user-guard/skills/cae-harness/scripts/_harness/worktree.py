# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness.worktree - 可写无头流工作树隔离、工具缓存防污与原子回写协议。"""

from __future__ import annotations

import contextlib
import getpass
import hashlib
import ntpath
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import _facade, _uguard
from .config import (
    HarnessError,
    _NONINTERACTIVE_ENV,
    _clean_git_env,
    _directory_file_lock,
    _enforce_human_locks,
    _protect_human_lock_destination,
    _headless_tunables,
    _is_link,
    _managed_temp_dir,
    _rmtree_retry,
)


def _default_worktree_lock_dir() -> Path:
    """返回当前用户私有、非符号链接且归属校验通过的工作树锁目录，杜绝共享 /tmp 预建软链 DoS。"""
    if hasattr(os, 'getuid'):
        uid_or_user = str(os.getuid())
    else:
        raw_user = os.environ.get('USERNAME') or ''
        if not raw_user:
            with contextlib.suppress(Exception):
                raw_user = getpass.getuser() or ''
        uid_or_user = re.sub(r'[^A-Za-z0-9_-]', '_', raw_user).strip('_') or 'user'
    tmp_root = Path(tempfile.gettempdir()).resolve()
    cand = tmp_root / f'cae-harness-wt-locks-{uid_or_user}'

    def _verify_lock_dir(path: Path) -> None:
        st = path.lstat()
        if _is_link(path, st=st) or not stat.S_ISDIR(st.st_mode):
            raise HarnessError(f'工作树锁目录不可为符号链接或非目录: {path}', 'worktree_lock_unsafe')
        if hasattr(os, 'getuid') and st.st_uid != os.getuid():
            raise HarnessError(f'工作树锁目录归属异常: {path}', 'worktree_lock_unsafe')

    if os.path.lexists(cand):
        _verify_lock_dir(cand)
        return cand
    try:
        cand.mkdir(mode=0o700, exist_ok=True)
    except OSError as exc:
        raise HarnessError(f'无法创建用户私有工作树锁目录 {cand}: {exc}', 'worktree_lock_unsafe') from exc
    _verify_lock_dir(cand)
    if os.name == 'posix':
        with contextlib.suppress(OSError):
            os.chmod(cand, 0o700)
    return cand


def _is_case_folding_target(root: Path) -> bool:
    return os.name == 'nt' or root.as_posix().startswith('/mnt/')


def _exact_case_exists(root: Path, rel: str) -> bool:
    """在大小写不敏感文件系统上验证相对路径的每一级拼写均与磁盘条目精确一致。"""
    cur = root
    for part in Path(rel).parts:
        try:
            entries = os.listdir(cur)
        except OSError:
            return False
        if part not in entries:
            return False
        cur = cur / part
    return True


def _find_actual_case_rel(root: Path, rel: str) -> Optional[str]:
    """在大小写不敏感文件系统上查找与 rel 大小写碰撞的实际磁盘相对 POSIX 路径。"""
    cur = root
    actual_parts: List[str] = []
    for part in Path(rel).parts:
        try:
            entries = os.listdir(cur)
        except OSError:
            return None
        if part in entries:
            matched = part
        else:
            folded = part.casefold()
            matched = next((e for e in entries if e.casefold() == folded), None)
            if matched is None:
                return None
        actual_parts.append(matched)
        cur = cur / matched
    return '/'.join(actual_parts)


def detect_git_worktree_info(target_root: Path) -> Optional[Dict[str, Any]]:
    """探测目标目录是否位于具备有效 HEAD 提交的 Git 工作树内。"""
    root = Path(target_root).expanduser().resolve()
    if not root.is_dir():
        return None
    if not (_facade.is_mock_object(subprocess.run) or _facade.is_mock_object(subprocess.Popen)):
        if not any(os.path.lexists(p / '.git') for p in (root, *root.parents)):
            return None
    git_env = _clean_git_env()
    try:
        top_proc = subprocess.run(
            ['git', '-C', str(root), 'rev-parse', '--show-toplevel'],
            env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
        )
        if top_proc.returncode != 0 or not top_proc.stdout.strip():
            return None
        git_top = Path(top_proc.stdout.strip()).resolve()
        if not root.is_relative_to(git_top):
            return None
        head_proc = subprocess.run(
            ['git', '-C', str(git_top), 'rev-parse', '--verify', 'HEAD'],
            env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
        )
        if head_proc.returncode != 0 or not head_proc.stdout.strip():
            return None
        rel_subdir = root.relative_to(git_top)
        return {
            'git_top': git_top,
            'head': head_proc.stdout.strip(),
            'rel_subdir': rel_subdir,
        }
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def build_isolated_tool_env(base_env: Optional[Dict[str, str]], scratch_root: Path) -> Dict[str, str]:
    """为隔离可写流分配独占临时目录与编译/运行时缓存环境，杜绝跨流与宿主目录污染。"""
    env = dict(os.environ if base_env is None else base_env)
    scratch = Path(scratch_root)
    tmp_dir = scratch / 'tmp'
    cache_dir = scratch / 'cache'
    pycache_dir = scratch / 'pycache'
    julia_depot = scratch / 'julia_depot'
    for d in (tmp_dir, cache_dir, pycache_dir, julia_depot):
        d.mkdir(parents=True, exist_ok=True)
    tmp_str = str(tmp_dir)
    env['TMPDIR'] = tmp_str
    env['TEMP'] = tmp_str
    env['TMP'] = tmp_str
    env['XDG_CACHE_HOME'] = str(cache_dir)
    env['PYTHONPYCACHEPREFIX'] = str(pycache_dir)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    existing_julia = env.get('JULIA_DEPOT_PATH', '')
    env['JULIA_DEPOT_PATH'] = f'{julia_depot}{os.pathsep}{existing_julia}' if existing_julia else f'{julia_depot}{os.pathsep}'
    return env


def should_use_isolated_worktree(
    root: Path,
    *,
    readonly: bool,
    dry_run: bool = False,
    interop: bool = False,
    invoke_overridden: Optional[bool] = None,
    run_process_overridden: Optional[bool] = None,
    worktree_mode: str = 'auto',
) -> Tuple[bool, str]:
    """决定当前任务是否启用可写工作树隔离，并返回明确策略原因。"""
    worktree_mode = str(worktree_mode or 'auto').strip().lower()
    if worktree_mode not in ('auto', 'isolated', 'in_place', 'none'):
        raise HarnessError(f'不支持的工作树模式: {worktree_mode!r}', 'plane_incompatible')
    if readonly:
        if worktree_mode in ('isolated', 'in_place'):
            raise HarnessError('只读任务不支持 isolated 或 in_place 可写工作树模式', 'plane_incompatible')
        return False, 'readonly_task'
    if worktree_mode == 'none':
        raise HarnessError('可写任务禁止 --worktree none', 'plane_incompatible')
    if dry_run:
        return False, 'dry_run'
    if worktree_mode == 'in_place':
        return False, 'explicit_in_place'
    raw_env = os.environ.get('CAE_HARNESS_WORKTREE_ISOLATION', '').strip().lower()
    force = raw_env in ('1', 'true', 'on', 'yes', 'force', 'always')
    if worktree_mode == 'isolated':
        if interop and not force:
            raise HarnessError('WSL 跨端 Windows 沙箱不支持强制 isolated 工作树直写', 'plane_incompatible')
        return True, 'git_worktree' if detect_git_worktree_info(root) is not None else 'temp_copy'
    if raw_env in ('0', 'false', 'off', 'no', 'disabled'):
        return False, 'disabled_by_env'
    if not force:
        hd = _headless_tunables()
        if hd.get('writable_worktree_isolation') is False:
            return False, 'disabled_by_profile'
    if invoke_overridden is None:
        invoke_overridden = _facade.is_overridden('invoke_engine') or _facade.is_overridden('invoke_edit_worker')
    if run_process_overridden is None:
        run_process_overridden = _facade.is_overridden('run_process')
    subprocess_mocked = _facade.is_mock_object(subprocess.run) or _facade.is_mock_object(subprocess.Popen)
    if not force and (invoke_overridden or run_process_overridden or subprocess_mocked):
        return False, 'mocked_execution_compat'
    if interop and not force:
        return False, 'windows_interop'
    if detect_git_worktree_info(root) is not None:
        return True, 'git_worktree'
    if force:
        return True, 'temp_copy'
    return False, 'not_a_git_repo'


def _unlink_link_only(path: Path) -> None:
    """仅移除符号链接或 Windows 目录联接点本身，绝不跟随指向目标。"""
    if not os.path.lexists(path) or not _is_link(path):
        return
    try:
        path.unlink()
    except OSError:
        if os.path.lexists(path) and _is_link(path):
            path.rmdir()


def _resolve_commit_lock_root(src_root: Path, git_info: Optional[Dict[str, Any]] = None) -> Path:
    """统一解析工作树原子回写与宿主机快照共享的仓库锁根，避免热路径额外派生 git 进程。"""
    resolved = Path(src_root).expanduser().resolve()
    if isinstance(git_info, dict) and git_info.get('git_top') is not None:
        return Path(git_info['git_top']).resolve()
    for anc in (resolved, *resolved.parents):
        if os.path.lexists(anc / '.git'):
            return anc
    return resolved


_INPROC_COMMIT_LOCKS_GUARD = threading.Lock()
_INPROC_COMMIT_LOCKS: Dict[str, threading.Lock] = {}


@contextlib.contextmanager
def worktree_commit_lock(
    src_root: Path,
    *,
    git_info: Optional[Dict[str, Any]] = None,
    lock_dir: Optional[Path] = None,
    label: str = '隔离工作树原子回写',
):
    """串行化同一仓库根上的工作树原子回写与宿主机目录快照，防止并发流观测到瞬态 .tmp 换名文件或撕裂基线。"""
    resolved = Path(src_root).expanduser().resolve()
    fold = os.name == 'nt' or resolved.as_posix().startswith('/mnt/')
    lock_root = _resolve_commit_lock_root(resolved, git_info=git_info)
    lock_root_key = str(lock_root).casefold() if fold else str(lock_root)
    repo_key = hashlib.sha256(lock_root_key.encode('utf-8')).hexdigest()[:16]
    lock_base = Path(lock_dir) if lock_dir is not None else _default_worktree_lock_dir()
    inproc_key = f'{lock_base.resolve()}:wt_commit_{repo_key}'
    with _INPROC_COMMIT_LOCKS_GUARD:
        tlock = _INPROC_COMMIT_LOCKS.setdefault(inproc_key, threading.Lock())
    with tlock:
        with _directory_file_lock(lock_base, f'wt_commit_{repo_key}', label=label):
            yield


def _overlay_workspace_state(
    src_root: Path,
    dst_root: Path,
    *,
    ignore_dirs: Optional[Iterable[str]] = None,
    ignore_patterns: Optional[List[str]] = None,
    src_snap: Optional[Dict[str, Any]] = None,
    dst_snap: Optional[Dict[str, Any]] = None,
    exclude_subtrees: Iterable[str] = (),
) -> None:
    """将源工作区当前未提交改动（含未跟踪文件与删除）无链接地同步到隔离工作树。"""
    from . import engines as _engines

    if src_snap is None:
        src_snap = _engines.snapshot_files(src_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
    if dst_snap is None:
        dst_snap = _engines.snapshot_files(dst_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
    dst_resolved = dst_root.resolve()

    def _clear_dst_chain(rel_path: str, *, for_dir: bool) -> None:
        parts = [p for p in rel_path.replace('\\', '/').split('/') if p and p != '.']
        if not parts:
            return
        cur = dst_root
        for part in parts[:-1]:
            cur = cur / part
            if os.path.lexists(cur):
                if _is_link(cur):
                    _unlink_link_only(cur)
                elif not cur.is_dir():
                    cur.unlink()
        leaf = dst_root / rel_path
        if os.path.lexists(leaf):
            if _is_link(leaf):
                _unlink_link_only(leaf)
            elif for_dir and not leaf.is_dir():
                leaf.unlink()
            elif not for_dir and leaf.is_dir():
                _rmtree_retry(leaf)

    fold_overlay = _is_case_folding_target(src_root) or _is_case_folding_target(dst_root)
    norm_excluded = tuple(
        (s.rstrip('/').casefold() if fold_overlay else s.rstrip('/'))
        for s in exclude_subtrees if str(s).strip('/')
    )
    all_keys = sorted(set(src_snap) | set(dst_snap))
    for key in all_keys:
        if norm_excluded:
            key_cmp = key.rstrip('/').casefold() if fold_overlay else key.rstrip('/')
            if any(key_cmp == sub or key_cmp.startswith(sub + '/') for sub in norm_excluded):
                continue
        if key.endswith('/'):
            rel_dir = key.rstrip('/')
            if key in src_snap and key not in dst_snap:
                _clear_dst_chain(rel_dir, for_dir=True)
                (dst_root / rel_dir).mkdir(parents=True, exist_ok=True)
            continue
        src_val = src_snap.get(key)
        dst_val = dst_snap.get(key)
        if src_val == dst_val:
            continue
        dst_file = dst_root / key
        if src_val is None:
            if os.path.lexists(dst_file):
                if _is_link(dst_file):
                    with contextlib.suppress(OSError):
                        _unlink_link_only(dst_file)
                elif dst_file.is_file():
                    with contextlib.suppress(OSError):
                        dst_file.unlink()
            continue
        if isinstance(src_val, str) and src_val.startswith('symlink:'):
            continue
        src_file = src_root / key
        if not src_file.is_file() or _is_link(src_file):
            continue
        _clear_dst_chain(key, for_dir=False)
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        if _is_link(dst_file) or not dst_file.parent.resolve().is_relative_to(dst_resolved):
            raise HarnessError(f'隔离工作树覆盖目标存在符号链接或越界: {key}', 'worktree_setup_failed')
        shutil.copy2(src_file, dst_file)


def _copy_non_git_workspace(
    src_root: Path,
    dst_root: Path,
    *,
    ignore_dirs: Optional[Iterable[str]] = None,
    ignore_patterns: Optional[List[str]] = None,
    src_snap: Optional[Dict[str, Any]] = None,
) -> None:
    from . import engines as _engines

    dst_root.mkdir(parents=True, exist_ok=True)
    if src_snap is None:
        src_snap = _engines.snapshot_files(src_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
    for key, val in sorted(src_snap.items()):
        if key.endswith('/'):
            (dst_root / key.rstrip('/')).mkdir(parents=True, exist_ok=True)
            continue
        if isinstance(val, str) and val.startswith('symlink:'):
            continue
        src_file = src_root / key
        if not src_file.is_file() or _is_link(src_file):
            continue
        dst_file = dst_root / key
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)


_GITMODULES_PATH = re.compile(
    r'^[ \t]*path[ \t]*=[ \t]*(?:"((?:[^"\\\r\n]|\\.)*)"|([^"\r\n#;]*?))[ \t]*(?:[#;].*)?$',
    re.IGNORECASE | re.MULTILINE,
)


def inspect_and_prepare_submodules(
    git_top: Path,
    wt_top: Path,
    *,
    src_root: Optional[Path] = None,
    scopes: Optional[Iterable[str]] = None,
    fold: Optional[bool] = None,
) -> List[str]:
    """检查子模块的检出状态与写域，并为隔离树镜像未检出的只读依赖。"""
    if fold is None:
        fold = _is_case_folding_target(git_top) or _is_case_folding_target(wt_top)

    def key(name):
        return name.casefold() if fold else name

    def linked(path, st):
        return _is_link(path, st=st)

    def checked_path(base, rel):
        current = base
        for part in ('', *rel.parts):
            if part:
                if fold:
                    for entry in current.iterdir():
                        if entry.name != part and key(entry.name) == key(part):
                            raise HarnessError(f'Git 子模块路径存在大小写碰撞: {rel}', 'worktree_setup_failed')
                current = current / part
            try:
                st = current.lstat()
            except FileNotFoundError:
                break
            if linked(current, st):
                raise HarnessError(f'Git 子模块路径含符号链接或重解析点: {current}', 'worktree_setup_failed')
            if not stat.S_ISDIR(st.st_mode):
                break
        return base / rel

    def contents(directory):
        return (entry for entry in directory.iterdir() if key(entry.name) != '.git')

    try:
        checked_path(git_top, PurePosixPath('.'))
        configured = []
        modules_file = git_top / '.gitmodules'
        if os.path.lexists(modules_file):
            st = modules_file.lstat()
            if linked(modules_file, st):
                raise HarnessError('.gitmodules 不可为符号链接或重解析点', 'worktree_setup_failed')
            if not stat.S_ISREG(st.st_mode):
                raise HarnessError('.gitmodules 必须为常规文件', 'worktree_setup_failed')
            cfg_res = subprocess.run(
                ['git', '--no-optional-locks', 'config', '--file', str(modules_file),
                 '--null', '--get-regexp', r'^submodule\..*\.path$'],
                env=_clean_git_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=5,
            )
            if cfg_res.returncode not in (0, 1):
                detail = os.fsdecode(cfg_res.stderr).strip()[-400:]
                raise HarnessError(f'无法解析 .gitmodules 配置: {detail}', 'worktree_setup_failed')
            for chunk in cfg_res.stdout.split(b'\0'):
                if b'\n' in chunk:
                    configured.append(os.fsdecode(chunk.partition(b'\n')[2]))

        index = subprocess.run(
            ['git', '--no-optional-locks', '-C', str(git_top), 'ls-files', '--stage', '-z'],
            env=_clean_git_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=5,
        )
        if index.returncode != 0:
            detail = os.fsdecode(index.stderr).strip()[-400:]
            raise HarnessError(f'无法扫描 Git 子模块索引: {detail}', 'worktree_setup_failed')
        gitlinks = (os.fsdecode(entry.partition(b'\t')[2]) for entry in index.stdout.split(b'\0')
                    if entry.startswith(b'160000 '))
        paths = set()
        for raw in (*configured, *gitlinks):
            rel = PurePosixPath(raw.replace('\\', '/'))
            if (not rel.parts or rel.is_absolute() or ntpath.splitdrive(raw)[0] or '\0' in raw
                    or any(part == '..' or key(part) == '.git' for part in rel.parts)
                    or ((os.name == 'nt' or fold) and any(':' in part or part.endswith(('.', ' ')) for part in rel.parts))):
                raise HarnessError(f'无效的 Git 子模块相对路径: {raw!r}', 'worktree_setup_failed')
            paths.add(rel)
        if not paths:
            return []

        from .dispatch import _escape_glob_literal, _scope_globs_overlap
        from .engines import _expand_globstar_variants, _scope_matches, _scope_patterns

        eff_src = (src_root or git_top).resolve()
        src_parts = tuple(key(part) for part in eff_src.parts)
        raw_scopes = [scopes] if isinstance(scopes, str) else list(scopes or ())
        full_repo_scope = any(
            isinstance(item, str) and item.strip().replace('\\', '/').rstrip('/') in ('.', '')
            for item in raw_scopes if isinstance(item, str) and item.strip()
        )
        write_scopes = [] if full_repo_scope else _scope_patterns(raw_scopes)
        scope_globs = {p for scope in write_scopes for p in _expand_globstar_variants(key(scope))}
        mirror_jobs = []
        seen = set()
        for rel in sorted(paths):
            sub_rel = rel.as_posix()
            if key(sub_rel) in seen:
                raise HarnessError(f'Git 子模块路径存在大小写碰撞: {sub_rel}', 'worktree_setup_failed')
            seen.add(key(sub_rel))
            host_sub = checked_path(git_top, rel)
            if not host_sub.is_dir() or next(contents(host_sub), None) is None:
                raise HarnessError(
                    f'宿主仓库存在未检出的空 Git 子模块: {sub_rel}',
                    'uninitialized_git_submodule', submodule=sub_rel,
                )
            host_parts = tuple(key(part) for part in host_sub.resolve().parts)
            overlaps = src_parts[:len(host_parts)] == host_parts
            if not overlaps and host_parts[:len(src_parts)] == src_parts:
                rel_to_src = '/'.join(host_parts[len(src_parts):])
                subtree = _escape_glob_literal(rel_to_src) + '/*'
                overlaps = (not write_scopes or _scope_matches(rel_to_src, write_scopes, fold)
                            or any(_scope_globs_overlap(subtree, scope) for scope in scope_globs))
            if overlaps:
                raise HarnessError(
                    f'隔离工作树不支持将 Git 子模块纳入可写范围: {sub_rel}',
                    'submodule_in_write_scope_unsupported', submodule=sub_rel,
                )
            wt_sub = checked_path(wt_top, rel)
            if not wt_sub.exists() or (wt_sub.is_dir() and next(contents(wt_sub), None) is None):
                mirror_jobs.append((sub_rel, host_sub, wt_sub))
            elif not wt_sub.is_dir():
                raise HarnessError(f'隔离工作树的 Git 子模块路径不是目录: {sub_rel}', 'worktree_setup_failed')

        mirrored = []
        for sub_rel, host_sub, wt_sub in mirror_jobs:
            # 上一份镜像可能已创建与当前路径共用的父目录。
            checked_path(wt_top, PurePosixPath(sub_rel))
            pending = [(host_sub, wt_sub)]
            while pending:
                source, dest = pending.pop()
                dest.mkdir(parents=True, exist_ok=True)
                names = set()
                for entry in contents(source):
                    st = entry.lstat()
                    if linked(entry, st):
                        continue
                    entry_key = key(entry.name)
                    if entry_key in names:
                        raise HarnessError(f'Git 子模块文件存在大小写碰撞: {entry}', 'worktree_setup_failed')
                    names.add(entry_key)
                    target = dest / entry.name
                    if stat.S_ISDIR(st.st_mode):
                        pending.append((entry, target))
                    elif stat.S_ISREG(st.st_mode):
                        shutil.copy2(entry, target, follow_symlinks=False)
            mirrored.append(sub_rel)
        return mirrored
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        raise HarnessError(f'无法检查或镜像 Git 子模块: {exc}', 'worktree_setup_failed') from exc


class IsolatedWorktree:
    """隔离可写工作树上下文对象：持有隔离执行根、独立缓存环境与双基线快照。"""

    def __init__(
        self,
        *,
        src_root: Path,
        iso_root: Path,
        scratch_root: Path,
        mode: str,
        git_info: Optional[Dict[str, Any]],
        wt_top: Path,
        src_before_snap: Dict[str, Any],
        iso_before_snap: Dict[str, Any],
        tool_env: Dict[str, str],
        ignore_dirs: Optional[Iterable[str]],
        ignore_patterns: Optional[List[str]],
        mirrored_submodules: Optional[List[str]] = None,
    ):
        self.src_root = src_root
        self.iso_root = iso_root
        self.scratch_root = scratch_root
        self.mode = mode
        self.git_info = git_info
        self.wt_top = wt_top
        self.src_before_snap = src_before_snap
        self.iso_before_snap = iso_before_snap
        self.tool_env = tool_env
        self.ignore_dirs = ignore_dirs
        self.ignore_patterns = ignore_patterns
        self.mirrored_submodules = list(mirrored_submodules or ())


@contextlib.contextmanager
def create_isolated_worktree(
    root: Path,
    *,
    mode: str = 'git_worktree',
    ignore_dirs: Optional[Iterable[str]] = None,
    ignore_patterns: Optional[List[str]] = None,
    scratch_parent: Optional[Path] = None,
    base_env: Optional[Dict[str, str]] = None,
    lock_dir: Optional[Path] = None,
    scopes: Optional[Iterable[str]] = None,
):
    """创建隔离工作树与独占工具缓存，退出时无论成功/失败/超时均彻底清理绝不留残。"""
    from . import engines as _engines

    src_root = Path(root).expanduser().resolve()
    if ignore_dirs is not None:
        ignore_dirs = tuple(ignore_dirs)
    fold = _is_case_folding_target(src_root)
    git_info = detect_git_worktree_info(src_root) if mode == 'git_worktree' else None
    effective_mode = 'git_worktree' if git_info is not None else 'temp_copy'
    parent_dir = str(scratch_parent) if scratch_parent is not None else None
    git_lock_base = (
        (Path(lock_dir) if lock_dir is not None else _default_worktree_lock_dir())
        if (effective_mode == 'git_worktree' and git_info is not None)
        else None
    )
    if effective_mode == 'git_worktree' and git_info is not None:
        git_top_str = str(git_info['git_top'].resolve())
        git_top_key = git_top_str.casefold() if fold else git_top_str
        git_lock_key = f"wt_git_{hashlib.sha256(git_top_key.encode('utf-8')).hexdigest()[:16]}"
    else:
        git_lock_key = None
    with _managed_temp_dir(prefix='cae-harness-wt-', dir=parent_dir) as wt_base:
        scratch_root = wt_base / 'scratch'
        wt_top = wt_base / f'wt_{uuid.uuid4().hex[:12]}'
        tool_env = build_isolated_tool_env(base_env, scratch_root)
        git_attempted = False
        mirrored_submodules = []
        try:
            if effective_mode == 'git_worktree' and git_info is not None:
                git_env = _clean_git_env()
                with _directory_file_lock(git_lock_base, git_lock_key, label='Git 工作树管理'):
                    git_attempted = True
                    try:
                        add_proc = subprocess.run(
                            ['git', '-C', str(git_info['git_top']), 'worktree', 'add', '--detach', str(wt_top), git_info['head']],
                            env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30,
                        )
                    except (OSError, subprocess.SubprocessError) as exc:
                        raise HarnessError(f'创建隔离 Git worktree 异常: {exc}', 'worktree_setup_failed') from exc
                    if add_proc.returncode != 0:
                        raise HarnessError(
                            f'创建隔离 Git worktree 失败: {(add_proc.stderr or add_proc.stdout).strip()[:400]}',
                            'worktree_setup_failed',
                        )
                rel_sub = git_info['rel_subdir']
                iso_root = (wt_top / rel_sub) if str(rel_sub) not in ('', '.') else wt_top
                iso_root.mkdir(parents=True, exist_ok=True)
                # 私有隔离目录快照在锁外预采，缩短共享仓库提交锁持有时间
                iso_pre_snap = _engines.snapshot_files(iso_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
                with worktree_commit_lock(src_root, git_info=git_info, lock_dir=lock_dir, label='工作区一致性快照'):
                    mirrored_submodules = inspect_and_prepare_submodules(
                        git_info['git_top'], wt_top, src_root=src_root, scopes=scopes, fold=fold,
                    )
                    mirrored_in_root = []
                    rel_sub_parts = () if str(rel_sub) in ('', '.') else PurePosixPath(Path(rel_sub).as_posix()).parts
                    rel_sub_cmp = tuple(p.casefold() if fold else p for p in rel_sub_parts)
                    for sub_rel in mirrored_submodules:
                        sub_parts = PurePosixPath(sub_rel).parts
                        sub_cmp = tuple(p.casefold() if fold else p for p in sub_parts)
                        if len(sub_parts) >= len(rel_sub_parts) and sub_cmp[:len(rel_sub_cmp)] == rel_sub_cmp:
                            tail_rel = '/'.join(sub_parts[len(rel_sub_parts):])
                            if tail_rel:
                                mirrored_in_root.append(tail_rel)
                    src_before_snap = _engines.snapshot_files(src_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
                    _overlay_workspace_state(
                        src_root, iso_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns,
                        src_snap=src_before_snap, dst_snap=iso_pre_snap, exclude_subtrees=mirrored_in_root,
                    )
            else:
                iso_root = wt_top
                with worktree_commit_lock(src_root, git_info=git_info, lock_dir=lock_dir, label='工作区一致性快照'):
                    src_before_snap = _engines.snapshot_files(src_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
                    _copy_non_git_workspace(
                        src_root, iso_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns, src_snap=src_before_snap,
                    )
            iso_before_snap = _engines.snapshot_files(iso_root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns)
            yield IsolatedWorktree(
                src_root=src_root,
                iso_root=iso_root,
                scratch_root=scratch_root,
                mode=effective_mode,
                git_info=git_info,
                wt_top=wt_top,
                src_before_snap=src_before_snap,
                iso_before_snap=iso_before_snap,
                tool_env=tool_env,
                ignore_dirs=ignore_dirs,
                ignore_patterns=ignore_patterns,
                mirrored_submodules=mirrored_submodules,
            )
        finally:
            if git_attempted and git_info is not None:
                git_env = _clean_git_env()

                def _cleanup_git_worktree() -> None:
                    with contextlib.suppress(OSError, subprocess.SubprocessError):
                        subprocess.run(
                            ['git', '-C', str(git_info['git_top']), 'worktree', 'remove', '--force', str(wt_top)],
                            env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15,
                        )
                    # 先彻底移除工作树目录再执行 prune，避免 Windows 文件锁导致 prune 空操作遗留孤儿 .git/worktrees/*
                    _rmtree_retry(wt_top, ignore_errors=True)
                    with contextlib.suppress(OSError, subprocess.SubprocessError):
                        subprocess.run(
                            ['git', '-C', str(git_info['git_top']), 'worktree', 'prune'],
                            env=git_env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
                        )

                try:
                    with _directory_file_lock(git_lock_base, git_lock_key, label='Git 工作树管理'):
                        _cleanup_git_worktree()
                except (HarnessError, OSError):
                    _cleanup_git_worktree()


_SMOKE_BUILD_DIRS = frozenset({
    '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache',
    'build', 'dist', 'target', '.lake', 'CMakeFiles', '.zig-cache',
})
_SMOKE_LOCKFILE_NAMES = frozenset({
    'manifest.toml', 'cargo.lock', 'lake-manifest.json', 'poetry.lock', 'uv.lock',
    'package-lock.json', 'pnpm-lock.yaml', 'gemfile.lock',
})


def run_worktree_smoke_check(
    wt: IsolatedWorktree,
    smoke_cmd: str,
    *,
    timeout_sec: int = 60,
    negative_scope_files: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """执行零 Token 冒烟预检，仅清理命令新建的纯构建缓存与日志。"""
    from . import engines as _engines

    root = wt.iso_root
    baseline = wt.iso_before_snap
    fast_stat = any(state.startswith('stat:') for state in baseline.values() if isinstance(state, str))
    fold = _is_case_folding_target(root)
    build_dirs = {name.casefold() for name in _SMOKE_BUILD_DIRS} if fold else _SMOKE_BUILD_DIRS
    negative = _engines._scope_patterns(negative_scope_files if isinstance(negative_scope_files, str)
                                       else list(negative_scope_files or ()))

    def output_tail(*streams):
        return '\n'.join(s.decode('utf-8', errors='replace') if isinstance(s, bytes) else str(s)
                         for s in streams if s).strip()[-2000:]

    def verify_path(path):
        check_chain = [root]
        if path != root:
            for part in path.relative_to(root).parts:
                check_chain.append(check_chain[-1] / part)
        if any(_is_link(anc) for anc in check_chain):
            rel_s = '.' if path == root else path.relative_to(root).as_posix()
            raise HarnessError(f'冒烟预检路径含符号链接或重解析点: {path}', snapshot_path=rel_s)

    def sample(ignore_dirs, ignore_patterns):
        try:
            verify_path(root)
            return _engines.snapshot_files(
                root, ignore_dirs=ignore_dirs, ignore_patterns=ignore_patterns, fast_stat=fast_stat,
            )
        except (HarnessError, OSError) as exc:
            rel = getattr(exc, 'details', {}).get('snapshot_path', '.')
            raise HarnessError(f'无法核验冒烟预检工作树: {exc}', 'preflight_smoke_failed', dirty_files=[rel]) from exc

    def reject_dirty(paths):
        if paths:
            paths = sorted(paths)
            raise HarnessError(
                f'隔离工作树预检冒烟生成不受允许的变更: {", ".join(paths[:8])}',
                'preflight_smoke_failed', dirty_files=paths,
            )

    # 冒烟采样包括常规围栏忽略的缓存目录，才能区分旧文件与本次新增副产物。
    before = sample({'.git'}, [])
    smoke_env = {**wt.tool_env, **_NONINTERACTIVE_ENV}
    try:
        res = _engines.run_process(
            smoke_cmd, wt.iso_root, timeout_sec=max(1, int(timeout_sec)), shell=True, env=smoke_env, check=False,
        )
    except (HarnessError, OSError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, HarnessError) and exc.status == 'cancelled':
            raise
        details = getattr(exc, 'details', {})
        rc = details.get('returncode', getattr(exc, 'returncode', None))
        tail = output_tail(details.get('partial_stdout', getattr(exc, 'stdout', None)),
                           details.get('partial_stderr', getattr(exc, 'stderr', None))) or output_tail(exc)
        raise HarnessError(f'隔离工作树预检冒烟失败 (exit={rc}): {tail}', 'preflight_smoke_failed',
                           returncode=rc, smoke_output_tail=tail) from exc
    rc = res.returncode
    tail = output_tail(res.stdout, res.stderr)
    if rc != 0:
        raise HarnessError(f'隔离工作树预检冒烟失败 (exit={rc}): {tail}', 'preflight_smoke_failed',
                           returncode=rc, smoke_output_tail=tail)

    after = sample({'.git'}, [])
    dirty = {rel for rel, state in baseline.items() if after.get(rel) != state}
    if getattr(before, 'git_state', None) != getattr(after, 'git_state', None):
        dirty.add('.git')
    added = after.keys() - before.keys()
    for rel in added:
        if _engines._scope_matches(rel, negative, fold) or after[rel].startswith('symlink:'):
            dirty.add(rel)
    for rel in _engines.changed_files(before, after):
        if rel in before:
            dirty.add(rel)
            continue
        parts = rel.rstrip('/').split('/')
        name = parts[-1].casefold()
        dirs = parts if rel.endswith('/') else parts[:-1]
        is_cache = any((part.casefold() if fold else part) in build_dirs for part in dirs)
        is_log = not rel.endswith('/') and (name.endswith('.log') or name == '.coverage')
        if name in _SMOKE_LOCKFILE_NAMES or not (is_cache or is_log):
            dirty.add(rel)
    reject_dirty(dirty)

    for rel in sorted(added, key=lambda p: (p.rstrip('/').count('/'), p), reverse=True):
        path = root / rel.rstrip('/')
        try:
            verify_path(path)
            if path.parent != root:
                verify_path(path.parent)
                with contextlib.suppress(OSError):
                    os.chmod(path.parent, 0o700)
            with contextlib.suppress(OSError):
                os.chmod(path, 0o700 if rel.endswith('/') else 0o600)
            if rel.endswith('/'):
                path.rmdir()
            else:
                path.unlink()
        except (HarnessError, OSError) as exc:
            raise HarnessError(f'无法清理冒烟预检副产物 {rel}: {exc}', 'preflight_smoke_failed',
                               dirty_files=[rel]) from exc
    refreshed = sample(wt.ignore_dirs, wt.ignore_patterns)
    reject_dirty(_engines.changed_files(baseline, refreshed))
    wt.iso_before_snap = refreshed
    return {'passed': True, 'returncode': 0, 'smoke_output_tail': tail}


def _snapshot_single_entry(
    root: Path, rel: str, *, fast_stat: bool = False, include_fast_digest: bool = False, allow_unreadable: bool = False,
) -> Optional[str]:
    """计算单个路径在当前磁盘上的状态指纹（与 engines.snapshot_files 口径一致），用于回写前并发冲突核验。"""
    from . import engines as _engines

    p = root / rel
    try:
        st = p.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    if _is_link(p, st=st):
        return 'symlink:' + os.readlink(p)
    if stat.S_ISDIR(st.st_mode):
        return 'directory:' + str(stat.S_IMODE(st.st_mode))
    if not stat.S_ISREG(st.st_mode):
        return 'special'
    mode = stat.S_IMODE(st.st_mode)
    if fast_stat:
        base = _engines._stat_file_fingerprint(st)
        if not include_fast_digest:
            return base
    try:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
    except PermissionError as exc:
        unreadable = _engines._unreadable_file_fingerprint(exc, st) if allow_unreadable else None
        if unreadable is None:
            raise
        return unreadable
    return f'{base}:{digest}' if fast_stat else f'{digest}:{mode}'


def commit_isolated_changes(
    wt: IsolatedWorktree,
    scopes: List[str],
    *,
    lock_dir: Optional[Path] = None,
    allowed_paths: Optional[Iterable[str]] = None,
    engine: Optional[str] = None,
    round_number: int = 1,
) -> Dict[str, Any]:
    """核验隔离工作树未越界后，在仓库锁内执行冲突检测并原子回写授权变更路径。"""
    from . import engines as _engines

    report = _engines._safe_changes_report(
        wt.iso_before_snap,
        wt.iso_root,
        scopes,
        readonly=False,
        ignore_dirs=wt.ignore_dirs,
        ignore_patterns=wt.ignore_patterns,
        allow_unreadable=True,
    )
    refused = {'committed': False, 'committed_files': [], 'scope_report': report}
    if not report.get('scope_verified') or (allowed_paths is None and report.get('scope_violations')):
        return refused
    if allowed_paths is None:
        changed = list(report.get('changed_files') or ())
    else:
        fold = os.name == 'nt' or wt.src_root.as_posix().startswith('/mnt/')
        file_only_scopes = {
            s for s in scopes
            if '*' not in s and '?' not in s and '[' not in s and not s.endswith('/')
            and os.path.lexists(wt.src_root / s) and (wt.src_root / s).is_file()
        }
        candidate_paths = sorted(dict.fromkeys(str(p) for p in allowed_paths if p))
        for _cp in candidate_paths:
            _cp_norm = str(_cp).replace('\\', '/').rstrip('/')
            if (
                not _cp_norm
                or _cp_norm in ('.', '..')
                or '\0' in _cp_norm
                or _cp_norm.startswith('/')
                or ntpath.isabs(_cp_norm)
                or ntpath.splitdrive(_cp_norm)[0]
                or '..' in _cp_norm.split('/')
            ):
                raise HarnessError(f'隔离工作树变更路径非法或越界: {_cp}', 'scope_violation')
        bad_paths = [
            p for p in candidate_paths
            if scopes and (
                not _engines._scope_matches(p, scopes, fold)
                or any(
                    (p.casefold() if fold else p).startswith((fo.casefold() if fold else fo) + '/')
                    for fo in file_only_scopes
                )
            )
        ]
        if bad_paths:
            return {
                **refused,
                'scope_report': {
                    **report,
                    'scope_violations': sorted(set(report.get('scope_violations') or ()) | set(bad_paths)),
                },
            }
        allowed_keys = {(str(p).rstrip('/').casefold() if fold else str(p).rstrip('/')) for p in candidate_paths}
        changed = [
            str(p) for p in (report.get('changed_files') or ())
            if (str(p).rstrip('/').casefold() if fold else str(p).rstrip('/')) in allowed_keys
        ]
    if report.get('unreadable_changed_files'):
        return refused
    if not changed:
        _enforce_human_locks(engine, writable=True, round_number=round_number)
        return {
            'committed': True,
            'committed_files': [],
            'scope_report': report,
        }

    src_root = wt.src_root.resolve()
    iso_root = wt.iso_root.resolve()
    fold = _is_case_folding_target(src_root)

    def _validate_rel_inside_roots(raw_rel: str) -> Tuple[str, bool, Path, Path]:
        rel_norm = str(raw_rel).replace('\\', '/')
        is_dir_entry = rel_norm.endswith('/')
        rel = rel_norm.rstrip('/')
        if (
            not rel
            or rel in ('.', '..')
            or '\0' in rel
            or rel.startswith('/')
            or ntpath.isabs(rel)
            or ntpath.splitdrive(rel)[0]
            or '..' in rel.split('/')
        ):
            raise HarnessError(f'隔离工作树变更路径非法或越界: {raw_rel}', 'scope_violation')
        iso_path = iso_root / rel
        dst_path = src_root / rel
        _protect_human_lock_destination(dst_path)
        if not Path(os.path.abspath(str(dst_path))).is_relative_to(src_root):
            raise HarnessError(f'隔离工作树回写目标路径越界: {raw_rel}', 'scope_violation')
        if not Path(os.path.abspath(str(iso_path))).is_relative_to(iso_root):
            raise HarnessError(f'隔离工作树源路径越界: {raw_rel}', 'scope_violation')
        for root_bound, leaf_path, label in ((src_root, dst_path, '目标'), (iso_root, iso_path, '隔离源')):
            try:
                if not leaf_path.resolve().is_relative_to(root_bound):
                    raise HarnessError(f'隔离工作树回写路径越界（{label}）: {raw_rel}', 'scope_violation')
            except NotADirectoryError:
                pass
            cur = root_bound
            for part in rel.split('/'):
                cur = cur / part
                try:
                    st_c = cur.lstat()
                except (FileNotFoundError, NotADirectoryError):
                    break
                except OSError as exc:
                    raise HarnessError(f'隔离工作树校验路径失败（{label}）: {raw_rel}: {exc}', 'worktree_commit_error') from exc
                if _is_link(cur, st=st_c):
                    raise HarnessError(f'拒绝通过符号链接路径回写（{label}）: {raw_rel}', 'scope_violation')
        return rel, is_dir_entry, iso_path, dst_path

    def _snap_for_baseline(check_rel: str, baseline_val: Optional[str]) -> Optional[str]:
        if isinstance(baseline_val, str) and baseline_val.startswith('stat:'):
            has_digest = len(baseline_val.split(':')) >= 6
            return _snapshot_single_entry(src_root, check_rel, fast_stat=True, include_fast_digest=has_digest)
        return _snapshot_single_entry(src_root, check_rel)

    def _check_hardlink(path: Path, display_rel: str) -> None:
        if not os.path.lexists(path):
            return
        try:
            st = path.lstat()
        except OSError as exc:
            raise HarnessError(f'隔离工作树回写预检无法访问目标 {display_rel}: {exc}', 'worktree_commit_error') from exc
        if _is_link(path, st=st):
            raise HarnessError(f'拒绝向符号链接路径回写: {display_rel}', 'scope_violation')
        if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
            raise HarnessError(f'拒绝覆写或替换硬链接目标路径: {display_rel}', 'worktree_commit_error')

    with worktree_commit_lock(src_root, git_info=wt.git_info, lock_dir=lock_dir, label='隔离工作树原子回写'):
        # 1. 全量前置校验：规范化路径去重（合并 d 与 d/）、路径边界、链接/硬链拒绝、大小写重命名与并发冲突检测
        parsed_by_rel: Dict[str, Tuple[str, str, Path, Path, bool]] = {}
        deleting_rels: set[str] = set()
        for raw_rel in changed:
            rel, _, iso_path, dst_path = _validate_rel_inside_roots(raw_rel)
            iso_exists = os.path.lexists(iso_path) and (not fold or _exact_case_exists(iso_root, rel))
            if not iso_exists:
                deleting_rels.add(rel)
            if rel not in parsed_by_rel:
                parsed_by_rel[rel] = (raw_rel, rel, iso_path, dst_path, iso_exists)
            elif not str(raw_rel).replace('\\', '/').endswith('/'):
                # 优先保留无尾斜杠规范展示键（例如 d 与 d/ 同现时以 d 为展示名）
                parsed_by_rel[rel] = (raw_rel, rel, iso_path, dst_path, iso_exists)
        parsed_items = list(parsed_by_rel.values())
        deleting_rels_early = {rel for _, rel, _, _, iso_ex in parsed_items if not iso_ex}
        if fold:
            live_by_cf: Dict[str, List[str]] = {}
            dir_by_cf: Dict[str, set[str]] = {}
            for snap_k in wt.src_before_snap:
                base_k = snap_k.rstrip('/')
                if base_k in deleting_rels_early or (base_k + '/') in deleting_rels_early:
                    continue
                if any(base_k.startswith(dr.rstrip('/') + '/') for dr in deleting_rels_early):
                    continue
                parts_k = Path(base_k).parts
                dir_cnt = len(parts_k) if snap_k.endswith('/') else max(0, len(parts_k) - 1)
                for d_i in range(1, dir_cnt + 1):
                    dp_str = '/'.join(parts_k[:d_i])
                    dir_by_cf.setdefault(dp_str.casefold(), set()).add(dp_str)
            for _, rel, iso_p, _, iso_ex in parsed_items:
                if iso_ex:
                    live_by_cf.setdefault(rel.casefold(), []).append(rel)
                    parts_r = Path(rel).parts
                    dir_cnt_r = len(parts_r) if (not _is_link(iso_p) and iso_p.is_dir()) else max(0, len(parts_r) - 1)
                    for d_i in range(1, dir_cnt_r + 1):
                        dp_str = '/'.join(parts_r[:d_i])
                        dir_by_cf.setdefault(dp_str.casefold(), set()).add(dp_str)
            case_collisions = [rels for rels in live_by_cf.values() if len(rels) > 1]
            dir_collisions = [sorted(dset) for dset in dir_by_cf.values() if len(dset) > 1]
            if case_collisions or dir_collisions:
                first_col = case_collisions[0] if case_collisions else dir_collisions[0]
                all_col = sorted({
                    *(r for grp in case_collisions for r in grp),
                    *(d for grp in dir_collisions for d in grp),
                })
                raise HarnessError(
                    f'隔离工作树存在大小写不敏感路径或父目录碰撞，拒绝向目标文件系统回写: {first_col}',
                    'worktree_commit_conflict',
                    conflicting_files=all_col,
                )
        allowed_rel_set = (
            {(r.casefold() if fold else r) for r in parsed_by_rel}
            if allowed_paths is not None
            else None
        )

        conflicts: List[str] = []
        plan_ops: List[Tuple[str, str, Optional[bytes], int]] = []
        planned_keys: set[Tuple[str, str]] = set()
        write_targets: set[str] = set()

        def _add_op(op: str, rel_str: str, data: Optional[bytes], mode: int) -> None:
            k = (op, rel_str)
            if k not in planned_keys:
                planned_keys.add(k)
                plan_ops.append((op, rel_str, data, mode))
            if op == 'write':
                write_targets.add(rel_str)

        def _check_ancestor_file_to_dir(rel_str: str) -> None:
            # 若祖先路径在原树中为普通文件而在隔离树中已替换为目录，预先核验授权与基线再安排先删后建目录
            anc_parts = Path(rel_str).parts[:-1]
            for depth in range(1, len(anc_parts) + 1):
                anc_rel = '/'.join(anc_parts[:depth])
                anc_dst = src_root / anc_rel
                anc_iso = iso_root / anc_rel
                if os.path.lexists(anc_dst) and not _is_link(anc_dst) and anc_dst.is_file() and anc_iso.is_dir():
                    if allowed_rel_set is not None and (anc_rel.casefold() if fold else anc_rel) not in allowed_rel_set:
                        conflicts.append(anc_rel)
                        continue
                    _check_hardlink(anc_dst, anc_rel)
                    anc_base = wt.src_before_snap.get(anc_rel)
                    if _snap_for_baseline(anc_rel, anc_base) != anc_base:
                        conflicts.append(anc_rel)
                    _add_op('delete', anc_rel, None, 0)
                    _add_op('mkdir', anc_rel, None, 0o755)

        for raw_rel, rel, iso_path, dst_path, iso_exists in parsed_items:
            _check_hardlink(dst_path, raw_rel)
            # 冲突检测：区分真实外部并发改动、Windows 大小写重命名与文件<->目录互换
            before_file_val = wt.src_before_snap.get(rel)
            before_dir_val = wt.src_before_snap.get(rel + '/')
            expected_baseline = before_file_val if before_file_val is not None else before_dir_val
            dst_lexists = os.path.lexists(dst_path)
            dst_exact = dst_lexists and (not fold or _exact_case_exists(src_root, rel))
            if fold and dst_lexists and not dst_exact:
                actual_rel = _find_actual_case_rel(src_root, rel)
                if actual_rel is not None and actual_rel in deleting_rels:
                    actual_base = wt.src_before_snap.get(actual_rel)
                    if actual_base is None:
                        actual_base = wt.src_before_snap.get(actual_rel + '/')
                    actual_cur = _snap_for_baseline(actual_rel, actual_base)
                    if actual_cur != actual_base:
                        conflicts.append(raw_rel)
                else:
                    conflicts.append(raw_rel)
            elif not dst_lexists:
                if expected_baseline is not None:
                    conflicts.append(raw_rel)
            else:
                current_val = _snap_for_baseline(rel, expected_baseline)
                if current_val != expected_baseline:
                    conflicts.append(raw_rel)

            if not iso_exists:
                _add_op('delete', rel, None, 0)
            elif iso_path.is_dir():
                _check_ancestor_file_to_dir(rel)
                if dst_exact and dst_path.is_file():
                    _add_op('delete', rel, None, 0)
                _add_op('mkdir', rel, None, 0o755)
            elif iso_path.is_file():
                _check_ancestor_file_to_dir(rel)
                # 若原树目标路径为目录而在隔离树中已替换为文件，逐级预检并安排清空旧目录
                if dst_exact and dst_path.is_dir():
                    _ign_cache_dirs = frozenset({'__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'})
                    for walk_root, walk_dirs, walk_files in os.walk(dst_path, topdown=False):
                        wr = Path(walk_root)
                        rel_parts = wr.relative_to(src_root).parts
                        in_ignored_cache = any(part in _ign_cache_dirs for part in rel_parts)
                        for fname in walk_files:
                            fp = wr / fname
                            frel = fp.relative_to(src_root).as_posix()
                            _check_hardlink(fp, frel)
                            if not in_ignored_cache and not fname.endswith(('.pyc', '.pyo')):
                                if allowed_rel_set is not None and (frel.casefold() if fold else frel) not in allowed_rel_set:
                                    conflicts.append(frel)
                                f_base = wt.src_before_snap.get(frel)
                                if f_base is None or _snap_for_baseline(frel, f_base) != f_base:
                                    conflicts.append(frel)
                            _add_op('delete', frel, None, 0)
                        for dname in walk_dirs:
                            dp = wr / dname
                            if _is_link(dp):
                                raise HarnessError(f'拒绝通过符号链接目录回写: {dp.relative_to(src_root).as_posix()}', 'scope_violation')
                            _add_op('delete', dp.relative_to(src_root).as_posix(), None, 0)
                    _add_op('delete', rel, None, 0)
                st = None
                try:
                    st = iso_path.lstat()
                    mode = stat.S_IMODE(st.st_mode) or 0o600
                    payload_bytes = iso_path.read_bytes()
                except OSError as exc:
                    if (st is not None and stat.S_ISREG(st.st_mode)
                            and _engines._unreadable_file_fingerprint(exc, st) is not None):
                        report['unreadable_changed_files'] = [raw_rel]
                        if not scopes:
                            report['scope_violations'] = [raw_rel]
                        return refused
                    raise HarnessError(f'读取隔离工作树文件失败 {raw_rel}: {exc}', 'worktree_commit_error') from exc
                _add_op('write', rel, payload_bytes, mode)
            else:
                raise HarnessError(f'隔离工作树存在非普通文件/目录项，拒绝回写: {raw_rel}', 'worktree_commit_error')

        if conflicts:
            raise HarnessError(
                f'隔离工作树原子回写冲突：目标路径在执行期间被外部修改或无权覆盖: {", ".join(sorted(dict.fromkeys(conflicts)))}',
                'worktree_commit_conflict',
                conflicting_files=sorted(dict.fromkeys(conflicts)),
            )

        # 2. 预备份所有受影响宿主路径（含写/建目录将新建的缺失祖先目录），保证任一步失败可完整逆序回滚
        filtered_ops = [
            item for item in plan_ops
            if not (item[0] == 'mkdir' and item[1] in write_targets)
        ]
        op_order = {'delete': 0, 'mkdir': 1, 'write': 2}
        ordered_ops = sorted(
            filtered_ops,
            key=lambda item: (op_order[item[0]], -item[1].count('/') if item[0] == 'delete' else item[1].count('/'), item[1]),
        )

        # backup_map: rel -> (orig_kind: 'absent'|'file'|'dir', dst_path, orig_bytes, orig_mode)
        backup_map: Dict[str, Tuple[str, Path, Optional[bytes], int]] = {}

        def _capture_backup(rel_str: str) -> None:
            if rel_str in backup_map:
                return
            p = src_root / rel_str
            p_lexists = os.path.lexists(p)
            p_exact = p_lexists and (not fold or _exact_case_exists(src_root, rel_str))
            if not p_exact:
                backup_map[rel_str] = ('absent', p, None, 0)
                return
            if _is_link(p):
                raise HarnessError(f'拒绝通过符号链接路径回写: {rel_str}', 'scope_violation')
            try:
                st_b = p.lstat()
                if stat.S_ISDIR(st_b.st_mode):
                    backup_map[rel_str] = ('dir', p, None, stat.S_IMODE(st_b.st_mode) or 0o755)
                elif stat.S_ISREG(st_b.st_mode):
                    backup_map[rel_str] = ('file', p, p.read_bytes(), stat.S_IMODE(st_b.st_mode) or 0o600)
                else:
                    raise HarnessError(f'宿主目标为非普通文件/目录，拒绝回写: {rel_str}', 'worktree_commit_error')
            except OSError as exc:
                raise HarnessError(f'预备份宿主目标失败 {rel_str}: {exc}', 'worktree_commit_error') from exc

        for op, rel, _, _ in ordered_ops:
            _capture_backup(rel)
            if op in ('mkdir', 'write'):
                anc_parts = Path(rel).parts[:-1]
                for depth in range(1, len(anc_parts) + 1):
                    _capture_backup('/'.join(anc_parts[:depth]))

        touched_rels: List[str] = []
        touched_seen: set[str] = set()

        def _mark_touched(rel_str: str) -> None:
            if rel_str not in touched_seen:
                touched_seen.add(rel_str)
                touched_rels.append(rel_str)

        def _rollback_touched() -> List[str]:
            rb_errors: List[str] = []
            # Phase R1: 移除原为 absent 或 dir 但已被写成普通文件的路径（兼容大小写折叠父目录）
            for rel_str in reversed(touched_rels):
                orig_kind, p, _, _ = backup_map[rel_str]
                if orig_kind in ('absent', 'dir'):
                    cand_p = p
                    if fold and os.path.lexists(p) and not _exact_case_exists(src_root, rel_str):
                        act_r = _find_actual_case_rel(src_root, rel_str)
                        cand_p = (src_root / act_r) if act_r else p
                    if os.path.lexists(cand_p) and not _is_link(cand_p) and cand_p.is_file():
                        try:
                            if os.name == 'posix' and cand_p.parent.is_dir() and not _is_link(cand_p.parent):
                                with contextlib.suppress(OSError):
                                    os.chmod(cand_p.parent, cand_p.parent.stat().st_mode | 0o700)
                            with contextlib.suppress(OSError):
                                os.chmod(cand_p, stat.S_IWUSR | stat.S_IRUSR)
                            cand_p.unlink()
                        except OSError as rb_exc:
                            rb_errors.append(f'unlink {rel_str}: {rb_exc}')
            # Phase R2: 按深度逆序移除原为 absent 或 file 但已被建为目录的路径
            dirs_to_remove = [
                rel_str for rel_str in touched_rels
                if backup_map[rel_str][0] in ('absent', 'file')
            ]
            for rel_str in sorted(dirs_to_remove, key=lambda r: (-r.count('/'), r)):
                _, p, _, _ = backup_map[rel_str]
                if os.path.lexists(p) and not _is_link(p) and (not fold or _exact_case_exists(src_root, rel_str)) and p.is_dir():
                    try:
                        if os.name == 'posix' and p.parent.is_dir() and not _is_link(p.parent):
                            with contextlib.suppress(OSError):
                                os.chmod(p.parent, p.parent.stat().st_mode | 0o700)
                        with contextlib.suppress(OSError):
                            os.chmod(p, 0o700)
                        p.rmdir()
                    except OSError as rb_exc:
                        rb_errors.append(f'rmdir {rel_str}: {rb_exc}')
            # Phase R3: 按深度正序重建原为 dir 的目录（暂赋可写权限 0o700，确保 R4 可恢复子文件）
            dirs_to_restore = [
                rel_str for rel_str in touched_rels
                if backup_map[rel_str][0] == 'dir'
            ]
            for rel_str in sorted(dirs_to_restore, key=lambda r: (r.count('/'), r)):
                _, p, _, _ = backup_map[rel_str]
                if not (os.path.lexists(p) and (not fold or _exact_case_exists(src_root, rel_str))):
                    try:
                        p.mkdir(parents=True, exist_ok=True)
                    except OSError as rb_exc:
                        rb_errors.append(f'mkdir {rel_str}: {rb_exc}')
                if os.name == 'posix' and os.path.lexists(p) and not _is_link(p) and p.is_dir():
                    with contextlib.suppress(OSError):
                        os.chmod(p, 0o700)
            # Phase R4: 恢复原为 file 的原文件字节与权限
            for rel_str in reversed(touched_rels):
                orig_kind, p, orig_bytes, orig_mode = backup_map[rel_str]
                if orig_kind == 'file' and orig_bytes is not None:
                    try:
                        if os.name == 'posix' and p.parent.is_dir() and not _is_link(p.parent):
                            with contextlib.suppress(OSError):
                                os.chmod(p.parent, p.parent.stat().st_mode | 0o700)
                        _uguard.atomic_write_bytes(
                            p,
                            orig_bytes,
                            mode=orig_mode,
                            fsync=True,
                            reject_hardlink=True,
                            link_check=_is_link,
                        )
                    except OSError as rb_exc:
                        rb_errors.append(f'restore {rel_str}: {rb_exc}')
            # Phase R5: 在所有子文件恢复完毕后，按深度逆序还原目录原始权限（如 0o555 只读目录）
            if os.name == 'posix':
                for rel_str in sorted(dirs_to_restore, key=lambda r: (-r.count('/'), r)):
                    _, p, _, orig_mode = backup_map[rel_str]
                    if orig_mode and os.path.lexists(p) and not _is_link(p) and p.is_dir():
                        try:
                            os.chmod(p, orig_mode)
                        except OSError as rb_exc:
                            rb_errors.append(f'chmod {rel_str}: {rb_exc}')
            return rb_errors

        # 3. 原子回写授权变更路径：统一维护只读目录临时解锁账本，收尾逆序还原仍存活目录原始权限
        unlocked_dirs: Dict[str, int] = {}
        orig_root_mode: Optional[int] = None

        def _unlock_existing_dir(dpath: Path) -> None:
            nonlocal orig_root_mode
            if os.name != 'posix' or not os.path.lexists(dpath) or _is_link(dpath) or not dpath.is_dir():
                return
            if dpath == src_root:
                cur_m = stat.S_IMODE(dpath.stat().st_mode)
                if (cur_m & 0o700) != 0o700:
                    if orig_root_mode is None:
                        orig_root_mode = cur_m
                    with contextlib.suppress(OSError):
                        os.chmod(dpath, cur_m | 0o700)
                return
            if not dpath.is_relative_to(src_root):
                return
            d_rel = dpath.relative_to(src_root).as_posix()
            _capture_backup(d_rel)
            _mark_touched(d_rel)
            orig_m = backup_map[d_rel][3]
            cur_m = stat.S_IMODE(dpath.stat().st_mode)
            if (cur_m & 0o700) != 0o700:
                unlocked_dirs.setdefault(d_rel, orig_m or cur_m)
                with contextlib.suppress(OSError):
                    os.chmod(dpath, cur_m | 0o700)

        def _prune_empty_readonly_tree(root_dir: Path) -> None:
            if not os.path.lexists(root_dir) or _is_link(root_dir) or not root_dir.is_dir():
                return
            for cur_dp, sub_dirs, _ in os.walk(root_dir, topdown=False):
                cp = Path(cur_dp)
                if cp == root_dir or _is_link(cp):
                    continue
                if cp.is_relative_to(src_root):
                    cp_rel = cp.relative_to(src_root).as_posix()
                    if (iso_root / cp_rel).exists():
                        continue
                    _capture_backup(cp_rel)
                    _mark_touched(cp_rel)
                    _unlock_existing_dir(cp.parent)
                    _unlock_existing_dir(cp)
                    with contextlib.suppress(OSError):
                        cp.rmdir()

        committed: List[str] = []
        _enforce_human_locks(engine, writable=True, round_number=round_number)
        try:
            for op, rel, data, mode in ordered_ops:
                dst_path = src_root / rel
                if not dst_path.resolve().is_relative_to(src_root):
                    raise HarnessError(f'隔离工作树回写目标路径越界: {rel}', 'scope_violation')
                if op in ('mkdir', 'write'):
                    anc_parts = Path(rel).parts[:-1]
                    for depth in range(1, len(anc_parts) + 1):
                        anc_rel_d = '/'.join(anc_parts[:depth])
                        _mark_touched(anc_rel_d)
                        _unlock_existing_dir(src_root / anc_rel_d)
                    _unlock_existing_dir(src_root)
                _mark_touched(rel)
                if op == 'delete':
                    if os.path.lexists(dst_path) and not _is_link(dst_path):
                        if not fold or _exact_case_exists(src_root, rel):
                            if dst_path.is_file():
                                _unlock_existing_dir(dst_path.parent)
                                with contextlib.suppress(OSError):
                                    os.chmod(dst_path, stat.S_IWUSR | stat.S_IRUSR)
                                dst_path.unlink()
                                committed.append(rel)
                                anc = dst_path.parent
                                while anc != src_root and anc.is_relative_to(src_root):
                                    anc_rel = anc.relative_to(src_root).as_posix()
                                    if (iso_root / anc_rel).exists():
                                        break
                                    _capture_backup(anc_rel)
                                    _mark_touched(anc_rel)
                                    _unlock_existing_dir(anc.parent)
                                    _unlock_existing_dir(anc)
                                    try:
                                        anc.rmdir()
                                    except OSError:
                                        break
                                    anc = anc.parent
                            elif dst_path.is_dir():
                                _prune_empty_readonly_tree(dst_path)
                                _unlock_existing_dir(dst_path.parent)
                                _unlock_existing_dir(dst_path)
                                if rel in write_targets:
                                    dst_path.rmdir()
                                    committed.append(rel + '/')
                                else:
                                    with contextlib.suppress(OSError):
                                        dst_path.rmdir()
                                        committed.append(rel + '/')
                elif op == 'mkdir':
                    _unlock_existing_dir(dst_path.parent)
                    dst_path.mkdir(parents=True, exist_ok=True)
                    if os.name == 'posix' and mode and (mode & 0o700) != 0o700:
                        unlocked_dirs[rel] = mode
                        with contextlib.suppress(OSError):
                            os.chmod(dst_path, mode | 0o700)
                    committed.append(rel + '/')
                elif op == 'write' and data is not None:
                    _unlock_existing_dir(dst_path.parent)
                    _uguard.atomic_write_bytes(
                        dst_path,
                        data,
                        mode=mode,
                        fsync=True,
                        reject_hardlink=True,
                        link_check=_is_link,
                    )
                    committed.append(rel)
            if os.name == 'posix':
                for d_rel in sorted(unlocked_dirs.keys(), key=lambda r: (-r.count('/'), r)):
                    d_target = src_root / d_rel
                    if os.path.lexists(d_target) and not _is_link(d_target) and d_target.is_dir():
                        os.chmod(d_target, unlocked_dirs[d_rel])
                if orig_root_mode is not None and os.path.lexists(src_root) and not _is_link(src_root):
                    os.chmod(src_root, orig_root_mode)
            committed_unique = sorted(dict.fromkeys(committed))
            committed_snapshots = {
                cp: _snapshot_single_entry(src_root, cp.rstrip('/'), allow_unreadable=True)
                for cp in committed_unique
            }
            unreadable_committed = [
                cp for cp, state in committed_snapshots.items() if _engines._is_unreadable_snapshot(state)
            ]
            if unreadable_committed:
                raise HarnessError(
                    '隔离工作树回写后无法读取宿主文件', 'worktree_commit_error',
                    unreadable_changed_files=unreadable_committed,
                )
        except (OSError, HarnessError) as exc:
            rb_errors = _rollback_touched()
            host_residual = None
            if rb_errors:
                try:
                    before_uses_stat = any(
                        isinstance(val, str) and val.startswith('stat:')
                        for key, val in (wt.src_before_snap or {}).items()
                        if key != '.' and not key.endswith('/')
                    )
                    host_after = _engines.snapshot_files(
                        src_root, ignore_dirs=wt.ignore_dirs, ignore_patterns=wt.ignore_patterns,
                        fast_stat=before_uses_stat,
                    )
                    host_residual = _engines.changed_files(wt.src_before_snap, host_after)
                except (OSError, HarnessError):
                    host_residual = None
            if isinstance(exc, HarnessError):
                exc.details.setdefault('rollback_ok', not rb_errors)
                if rb_errors:
                    exc.details['rollback_errors'] = rb_errors
                    exc.details['host_changes_unverified'] = True
                    if host_residual is not None:
                        exc.details['host_residual_changes'] = host_residual
                raise
            extra_rb = {}
            if rb_errors:
                extra_rb['rollback_errors'] = rb_errors
                extra_rb['host_changes_unverified'] = True
                if host_residual is not None:
                    extra_rb['host_residual_changes'] = host_residual
            raise HarnessError(
                f'隔离工作树原子回写失败: {exc}',
                'worktree_commit_error',
                rollback_ok=not rb_errors,
                **extra_rb,
            ) from exc
        return {
            'committed': True,
            'committed_files': committed_unique,
            'committed_snapshots': committed_snapshots,
            'scope_report': report,
        }


_facade.wrap_module_functions(globals())

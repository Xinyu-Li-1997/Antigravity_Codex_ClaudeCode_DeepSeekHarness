# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Git 工作树、索引、引用和忽略项的快照与回滚。"""

from __future__ import annotations

import contextlib
from collections import deque
import hashlib
import os
import re
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if not __package__ and (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file():
    if str(_SCRIPTS.parent.parent) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    if _exc.__traceback__.tb_next is not None:
        raise
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import core  # type: ignore[no-redef]


_GIT_HASH_MAX_BYTES = 4 * 1024 * 1024
_GIT_HIDDEN_HASH_MAX_BYTES = 256 * 1024 * 1024


def _normalize_git_relpath(raw: str) -> str:
    clean = core.sanitize_surrogates(raw)
    return clean.replace("\\", "/") if os.name == "nt" else clean


def _is_excluded_receipt_relpath(
    rel_path: str, work_rel_prefix: str = "", extra_untracked: frozenset[str] = frozenset(),
) -> bool:
    p = rel_path.replace("\\", "/") if os.name == "nt" else rel_path
    while p.startswith("./"):
        p = p[2:]
    if os.name == "nt":
        p = p.lower()
    if extra_untracked and p in extra_untracked:
        return True
    prefixes = [".agents/subagent_receipts", "state/receipts", ".cae/cloud_status"]
    if work_rel_prefix:
        wp = (work_rel_prefix.replace("\\", "/").lower() if os.name == "nt" else work_rel_prefix).strip("/")
        if wp:
            prefixes.extend((f"{wp}/.agents/subagent_receipts", f"{wp}/state/receipts", f"{wp}/.cae/cloud_status"))
    return any(p == pref or p.startswith(pref + "/") for pref in prefixes)


def _build_own_receipt_exclusions(git_root: Path | None, rdir: Path, stem: str) -> frozenset[str]:
    """当实际 receipt_dir 位于当前 Git 仓库内（例如子目录 --cwd src 指定兄弟目录 --receipt-dir out）时，精确豁免本次未跟踪回执与流日志。"""
    if git_root is None:
        return frozenset()
    try:
        rdir_res = core.strip_win_extended_drive(rdir.resolve())
        groot_res = core.strip_win_extended_drive(git_root.resolve())
        if not rdir_res.is_relative_to(groot_res):
            return frozenset()
        rel_dir = rdir_res.relative_to(groot_res).as_posix()
    except (OSError, ValueError):
        return frozenset()
    pref = "" if rel_dir in ("", ".") else f"{rel_dir}/"
    names = [
        f"{pref}.prune.lock",
        *(f"{pref}{stem}{sfx}" for sfx in (".running.json", ".stream.jsonl", ".md", ".json", ".final.json")),
    ]
    return frozenset(n.lower() if os.name == "nt" else n for n in names)


def _resolve_git_root(cwd: Path) -> Path | None:
    base_cwd = core.strip_win_extended_drive(cwd)
    cand = next(
        (p for p in (base_cwd, *base_cwd.parents) if os.path.lexists(core.win_fs_path(p / ".git"))),
        None,
    )
    if cand is not None:
        return cand
    try:
        top = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_cwd), "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
        if top.returncode == 0 and (top.stdout or "").strip():
            return core.strip_win_extended_drive(Path(top.stdout.strip()).resolve())
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _normalize_allow_write_globs(patterns: list[str] | tuple[str, ...] | None) -> list[str]:
    if not patterns:
        return []
    out: list[str] = []
    for raw in patterns:
        for item in str(raw or "").split(","):
            s = item.strip().replace("\\", "/")
            while s.startswith("./"):
                s = s[2:]
            if not s:
                raise ValueError("--allow-write 不能为空")
            if "\x00" in s or s.startswith("/") or re.match(r"^[A-Za-z]:", s) or ".." in s.split("/"):
                raise ValueError(f"无效的 --allow-write 相对路径白名单模式: {item!r}")
            if s not in out:
                out.append(s)
    return out


def _find_out_of_scope_files(changed_files: list[str] | None, allow_globs: list[str]) -> list[str]:
    if not changed_files or not allow_globs:
        return []
    import fnmatch

    violated: list[str] = []
    def comparable(path: str) -> str:
        return os.path.normcase(path).replace("\\", "/") if os.name == "nt" else path

    patterns = [comparable(pat) for pat in allow_globs]
    for rel in changed_files:
        cmp_rel = comparable(rel.removeprefix("./"))
        matched = False
        for cmp_pat in patterns:
            if fnmatch.fnmatchcase(cmp_rel, cmp_pat) or (cmp_pat.endswith("/**") and cmp_rel.startswith(cmp_pat[:-2])):
                matched = True
                break
        if not matched:
            violated.append(rel)
    return violated


_GitSnapshot = dict[str, tuple[str, int, int, str, int]]
_GitIndexEntries = dict[str, tuple[tuple[str, str, str, str], ...]]


def _git_index_entries(root: Path, work_rel: str = "") -> _GitIndexEntries | None:
    """只读采集 Git 暂存区逐路径条目字典 rel -> ((status_tag, mode, oid, stage), ...)，兼容 unborn HEAD 仓库，异常返回 None。"""
    base_root = core.strip_win_extended_drive(root)
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_root), "ls-files", "-v", "--stage", "-z"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            check=False,
            creationflags=cflags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    grouped: dict[str, list[tuple[str, str, str, str]]] = {}
    for tok in (proc.stdout or b"").split(b"\x00"):
        if not tok:
            continue
        if b"\t" not in tok:
            return None
        meta_raw, path_raw = tok.split(b"\t", 1)
        try:
            parts = meta_raw.decode("ascii").split()
            raw_rel = _normalize_git_relpath(path_raw.decode("utf-8"))
        except UnicodeError:
            return None
        if len(parts) != 4 or not raw_rel or Path(raw_rel).anchor or ".." in Path(raw_rel).parts:
            return None
        grouped.setdefault(raw_rel, []).append((parts[0], parts[1], parts[2].lower(), parts[3]))
    return {rel: tuple(items) for rel, items in grouped.items()}


def _index_identity(root: Path) -> bytes | None:
    """核对候选提交与索引中的受跟踪内容及标志位，不生成 Git 对象（兼容 unborn HEAD 仓库暂存区指纹）。"""
    base_root = core.strip_win_extended_drive(root)
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        ls_proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_root), "ls-files", "-v", "--stage", "-z"],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=False,
            creationflags=cflags,
        )
        if ls_proc.returncode != 0:
            return None
        ls_digest = hashlib.sha256(ls_proc.stdout).digest()
        head_proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_root), "rev-parse", "--verify", "HEAD"],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=False,
            creationflags=cflags,
        )
        if head_proc.returncode == 0:
            diff_proc = subprocess.run(
                ["git", "--no-optional-locks", "-C", str(base_root), "diff", "--cached", "--raw", "--no-abbrev", "-z"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=False,
                creationflags=cflags,
            )
            if diff_proc.returncode != 0:
                return None
            return hashlib.sha256(head_proc.stdout).digest() + hashlib.sha256(diff_proc.stdout).digest() + ls_digest
        hs = _git_head_state(base_root)
        if hs is not None and hs[:2] == (False, ""):
            return hashlib.sha256(b"UNBORN\x00").digest() + ls_digest
        return None
    except (OSError, subprocess.SubprocessError):
        return None


_GitHeadState = tuple[bool, str, str, tuple[tuple[str, tuple[str, str]], ...]]


def _git_refs_map(root: Path) -> dict[str, tuple[str, str]] | None:
    """只读采集全仓 Git 引用映射 {refname: (oid.lower(), symref)}，异常、非法输出或非零退出码返回 None。"""
    base_root = core.strip_win_extended_drive(root)
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_root), "for-each-ref", "--format=%(refname)%00%(objectname)%00%(symref)"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            check=False,
            creationflags=cflags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    refs: dict[str, tuple[str, str]] = {}
    for raw_line in (proc.stdout or b"").split(b"\n"):
        raw_line = raw_line.rstrip(b"\r")
        if not raw_line:
            continue
        parts_b = raw_line.split(b"\x00")
        if len(parts_b) != 3:
            return None
        ref_b, oid_b, sym_b = parts_b
        try:
            refname = ref_b.decode("utf-8")
            oid = oid_b.decode("ascii").strip().lower()
            symref = sym_b.decode("utf-8")
        except UnicodeError:
            return None
        if not refname or not re.fullmatch(r"[0-9a-f]{40,64}", oid):
            return None
        refs[refname] = (oid, symref)
    return refs


def _git_head_state(root: Path) -> _GitHeadState | None:
    """只读采集 Git HEAD 与全仓引用摘要：返回 (has_commit, head_oid, sym_ref, refs_items)，异常或非有效仓库返回 None。"""
    base_root = core.strip_win_extended_drive(root)
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        sym_vals: list[str] = []
        for sym_args in (["symbolic-ref", "--no-recurse", "-q", "HEAD"], ["symbolic-ref", "-q", "HEAD"]):
            sym = subprocess.run(
                ["git", "--no-optional-locks", "-C", str(base_root), *sym_args],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5,
                check=False,
                creationflags=cflags,
            )
            if sym.returncode == 0:
                raw_val = (sym.stdout or b"").rstrip(b"\r\n")
                if not raw_val:
                    return None
                try:
                    val = raw_val.decode("utf-8")
                except UnicodeDecodeError:
                    return None
                sym_vals.append(val)
            elif sym.returncode == 1:
                sym_vals.append("")
            else:
                return None
        direct_sym, resolved_sym = sym_vals
        sym_ref = f"{direct_sym}\x00{resolved_sym}" if direct_sym != resolved_sym else direct_sym
        proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_root), "rev-parse", "--verify", "HEAD"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
            creationflags=cflags,
        )
        oid = (proc.stdout or "").strip()
        if proc.returncode == 0 and re.fullmatch(r"[0-9a-fA-F]{40,64}", oid):
            refs_map = _git_refs_map(base_root)
            if refs_map is None:
                return None
            return (True, oid.lower(), sym_ref, tuple(sorted(refs_map.items())))
        if not direct_sym:
            return None
        chk = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_root), "rev-parse", "--is-inside-work-tree"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
            creationflags=cflags,
        )
        if chk.returncode == 0 and (chk.stdout or "").strip().lower() == "true":
            refs_map = _git_refs_map(base_root)
            if refs_map is None or (resolved_sym and resolved_sym in refs_map) or (direct_sym in refs_map):
                return None
            return (False, "", sym_ref, tuple(sorted(refs_map.items())))
        return None
    except (OSError, subprocess.SubprocessError):
        return None


def _git_paths_changed_since_head(
    root: Path,
    head_before: _GitHeadState | tuple[bool, str],
    head_after: _GitHeadState | tuple[bool, str],
    work_rel: str = "",
) -> list[str] | None:
    """只读采集相对初始 HEAD 的新提交或变更引用提交树差异路径并集（防御提交后工作树还原、分离回退原 HEAD 与 unborn 首提逃逸）。"""
    base_root = core.strip_win_extended_drive(root)
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    refs_before = dict(head_before[3]) if len(head_before) > 3 else {}
    refs_after = head_after[3] if len(head_after) > 3 else ()
    oid0 = head_before[1] if head_before[0] else ""
    target_oids: list[str] = []
    seen_oids: set[str] = set()
    if head_after[0] and head_after[1] and head_after[1] != oid0:
        seen_oids.add(head_after[1])
        target_oids.append(head_after[1])
    for ref_name, ref_val in refs_after:
        ref_oid = ref_val[0] if isinstance(ref_val, tuple) else ref_val
        if refs_before.get(ref_name) != ref_val and ref_oid and ref_oid != oid0 and ref_oid not in seen_oids:
            seen_oids.add(ref_oid)
            target_oids.append(ref_oid)

    cmds: list[tuple[list[str], str]] = []
    if head_before[0]:
        for t_oid in target_oids:
            cmds.append(
                (
                    [
                        "git",
                        "--no-optional-locks",
                        "-C",
                        str(base_root),
                        "diff",
                        "--no-ext-diff",
                        "--name-only",
                        "--no-renames",
                        "-z",
                        oid0,
                        t_oid,
                        "--",
                    ],
                    t_oid,
                )
            )
    else:
        for t_oid in target_oids:
            cmds.append(
                (
                    ["git", "--no-optional-locks", "-C", str(base_root), "ls-tree", "-r", "--name-only", "-z", t_oid],
                    t_oid,
                )
            )

    found: set[str] = set()
    try:
        for cmd, t_oid in cmds:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5,
                check=False,
                creationflags=cflags,
            )
            if proc.returncode != 0:
                if t_oid:
                    tp = subprocess.run(
                        ["git", "--no-optional-locks", "-C", str(base_root), "cat-file", "-t", f"{t_oid}^{{}}"],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=5,
                        check=False,
                        creationflags=cflags,
                    )
                    if tp.returncode == 0 and (tp.stdout or "").strip() == "blob":
                        continue
                return None
            for tok in (proc.stdout or b"").split(b"\x00"):
                if not tok:
                    continue
                try:
                    raw_rel = _normalize_git_relpath(tok.decode("utf-8"))
                except UnicodeError:
                    return None
                if not raw_rel or Path(raw_rel).anchor or ".." in Path(raw_rel).parts:
                    return None
                found.add(raw_rel)
    except (OSError, subprocess.SubprocessError):
        return None
    return sorted(found)


def _capture_dirty_file_backups(
    root: Path,
    snap_before: _GitSnapshot,
) -> dict[str, tuple[bytes, int] | None] | None:
    """只为调用方独占的候选备份。任何已有变更无法复核时，在启动前停止。"""
    backups: dict[str, tuple[bytes, int] | None] = {}
    for rel, (_xy, size, mtime, digest, mode) in snap_before.items():
        path = root / rel
        if not core.is_safe_local_path(path):
            return None
        try:
            st = core.win_fs_path(path).lstat()
            if st.st_size != size or st.st_mtime_ns != mtime or stat.S_IMODE(st.st_mode) != mode or not digest:
                return None
            raw = core.read_bounded_bytes(path, _GIT_HASH_MAX_BYTES)
            if hashlib.sha256(raw).hexdigest() != digest:
                return None
            backups[rel] = raw, stat.S_IMODE(st.st_mode)
        except FileNotFoundError:
            if size != -1 or mtime != -1:
                return None
            backups[rel] = None
        except (OSError, ValueError):
            return None
    return backups


def _clean_hidden_baseline(
    before: _GitSnapshot,
    backups: dict[str, tuple[bytes, int] | None],
    index: _GitIndexEntries | None,
) -> bool:
    """隐藏标志本身不等于脏修改。仅当备份与暂存区普通文件逐字节相符时视为干净。"""
    if index is None:
        return False
    for rel, (status, _, _, digest, _) in before.items():
        entry = index.get(rel, ())
        saved = backups.get(rel)
        if saved is None or len(entry) != 1:
            return False
        flag, mode, oid, stage = entry[0]
        if status != "~" + flag or flag not in ("h", "S", "s") or stage != "0" or mode not in ("100644", "100755"):
            return False
        raw, permissions = saved
        if os.name != "nt" and bool(permissions & stat.S_IXUSR) != (mode == "100755"):
            return False
        if hashlib.sha256(raw).hexdigest() != digest:
            return False
        # Git 对象标识包含类型和长度。只接受与 Git 原始 blob 一致的字节。
        blob = hashlib.new("sha256" if len(oid) == 64 else "sha1", usedforsecurity=False)
        blob.update(f"blob {len(raw)}\0".encode("ascii"))
        blob.update(raw)
        if blob.hexdigest() != oid:
            return False
    return True


def _is_gitignore_relpath(rel: str) -> bool:
    name = _normalize_git_relpath(rel).rsplit("/", 1)[-1]
    return (name.lower() if os.name == "nt" else name) == ".gitignore"


_GIT_IGNORED_EXACT_MAX_BYTES = 32 * 1024 * 1024
_GIT_IGNORED_HASH_BUDGET_BYTES = 8 * 1024 * 1024
_IgnoredBaseline = dict[str, tuple[int, int, int, int, str]]


class _IgnoredEntries(frozenset[str]):
    """携带违规判定时刻被忽略文件基线签名的只读集合（与普通 frozenset 等价比较）。"""

    __slots__ = ("baseline", "baseline_incomplete")
    baseline: _IgnoredBaseline | None
    baseline_incomplete: bool

    def __new__(
        cls,
        items: Any = (),
        *,
        baseline: _IgnoredBaseline | None = None,
        baseline_incomplete: bool = False,
    ) -> _IgnoredEntries:
        obj = super().__new__(cls, items)
        obj.baseline = baseline
        obj.baseline_incomplete = bool(baseline_incomplete)
        return obj


def _git_ignored_entries(
    root: Path,
    work_rel: str = "",
    *,
    excluded_untracked: frozenset[str] = frozenset(),
    capture_baseline: bool = True,
) -> frozenset[str] | None:
    """只读采集启动前精确被忽略的文件集合（排除回执与状态投射目录），枚举失败或超上限返回 None；基线采集遇 OSError 或枚举后文件消失时标记 baseline_incomplete=True。"""
    base_root = core.strip_win_extended_drive(root)
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(base_root), "ls-files", "--others", "-i", "--exclude-standard", "-z"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            check=False,
            creationflags=cflags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    raw_out = proc.stdout or b""
    if proc.returncode != 0 or len(raw_out) > _GIT_IGNORED_EXACT_MAX_BYTES:
        return None
    ig_files: set[str] = set()
    for tok in raw_out.split(b"\x00"):
        if not tok:
            continue
        try:
            raw_rel = _normalize_git_relpath(tok.decode("utf-8"))
        except UnicodeError:
            return None
        while raw_rel.startswith("./"):
            raw_rel = raw_rel[2:]
        clean_rel = raw_rel.rstrip("/")
        if not clean_rel or Path(clean_rel).anchor or ".." in Path(clean_rel).parts:
            return None
        if _is_excluded_receipt_relpath(clean_rel, work_rel, excluded_untracked):
            continue
        ig_files.add(clean_rel)
    entries = frozenset(ig_files)
    if not capture_baseline:
        return _IgnoredEntries(entries, baseline=None, baseline_incomplete=False)
    baseline = _capture_ignored_baseline(base_root, entries)
    incomplete = baseline is None or any(
        (rec := baseline.get(p)) is None or rec[0] < 0 for p in entries
    )
    return _IgnoredEntries(entries, baseline=baseline, baseline_incomplete=incomplete)


def _capture_ignored_baseline(root: Path, ig_files: frozenset[str]) -> _IgnoredBaseline | None:
    """只读采集既有被忽略文件的基线 (size, mtime_ns, mode, ino, sha256) 签名，用于检出只读改写与改名覆盖保护。"""
    if not ig_files:
        return {}
    staged: list[tuple[str, Path, os.stat_result | None]] = []
    for rel in sorted(ig_files):
        path = root / rel
        fs_p = core.win_fs_path(path)
        try:
            st = fs_p.lstat()
        except FileNotFoundError:
            staged.append((rel, path, None))
            continue
        except OSError:
            return None
        staged.append((rel, path, st))
    digests: dict[str, str] = {}
    hashed_bytes = 0
    hash_cands = sorted(
        (
            (int(st.st_size), rel, path)
            for rel, path, st in staged
            if st is not None and stat.S_ISREG(st.st_mode) and 0 <= int(st.st_size) <= _GIT_HASH_MAX_BYTES
        ),
        key=lambda item: (item[0], item[1]),
    )
    for size, rel, path in hash_cands:
        if (hashed_bytes + size) > _GIT_IGNORED_HASH_BUDGET_BYTES:
            break
        if not core.is_reparse_or_link(path) and core.is_safe_local_path(path):
            try:
                digests[rel] = hashlib.sha256(core.read_bounded_bytes(path, _GIT_HASH_MAX_BYTES)).hexdigest()
                hashed_bytes += size
            except (OSError, ValueError):
                return None
    out: _IgnoredBaseline = {}
    for rel, _path, st in staged:
        if st is None:
            out[rel] = (-1, -1, -1, -1, "")
        else:
            out[rel] = (
                int(st.st_size),
                int(st.st_mtime_ns),
                stat.S_IMODE(st.st_mode),
                int(st.st_ino),
                digests.get(rel, ""),
            )
    return out


def _find_modified_ignored_files(
    root: Path, baseline: _IgnoredBaseline, after_ig: frozenset[str],
) -> list[str] | None:
    """在只读模式下核对仍处于被忽略列表中的既有文件是否被原位改写（含 Windows 大小写改名配对）。"""
    if not baseline or not after_ig:
        return []
    pairs: list[tuple[str, str]] = [(rel, rel) for rel in sorted(set(baseline) & set(after_ig))]
    if os.name == "nt":
        rem_base = sorted(set(baseline) - set(after_ig))
        rem_after = sorted(set(after_ig) - set(baseline))
        if rem_base and rem_after:
            base_by_nc: dict[str, list[str]] = {}
            for b_rel in rem_base:
                base_by_nc.setdefault(os.path.normcase(b_rel), []).append(b_rel)
            used_base: set[str] = set()
            for a_rel in rem_after:
                for b_rel in base_by_nc.get(os.path.normcase(a_rel), ()):
                    if b_rel not in used_base and _same_nt_file(root, a_rel, b_rel):
                        used_base.add(b_rel)
                        pairs.append((a_rel, b_rel))
                        break
    modified: list[str] = []
    for cur_rel, base_rel in pairs:
        b_sz, b_mt, b_md, b_ino, b_sha = baseline[base_rel]
        path = root / cur_rel
        fs_p = core.win_fs_path(path)
        try:
            st = fs_p.lstat()
        except FileNotFoundError:
            if b_sz != -1:
                modified.append(cur_rel)
            continue
        except OSError:
            return None
        if (int(st.st_size), int(st.st_mtime_ns), stat.S_IMODE(st.st_mode), int(st.st_ino)) != (b_sz, b_mt, b_md, b_ino):
            modified.append(cur_rel)
            continue
        if b_sha and stat.S_ISREG(st.st_mode) and not core.is_reparse_or_link(path) and 0 <= st.st_size <= _GIT_HASH_MAX_BYTES:
            try:
                cur_sha = hashlib.sha256(core.read_bounded_bytes(path, _GIT_HASH_MAX_BYTES)).hexdigest()
            except (OSError, ValueError):
                return None
            if cur_sha != b_sha:
                modified.append(cur_rel)
    return sorted(modified)


def _directory_baseline(root: Path) -> set[Path] | None:
    """Git 不记录空目录。无法完整枚举时，回滚仅清理文件。"""
    pending = [core.win_fs_path(root)]
    known: set[Path] = set()
    try:
        while pending:
            with os.scandir(pending.pop()) as children:
                for entry in children:
                    if entry.is_dir(follow_symlinks=False):
                        path = Path(entry.path)
                        known.add(core.strip_win_extended_drive(path))
                        if os.path.normcase(entry.name) != ".git" and not core.is_reparse_or_link(path):
                            pending.append(path)
    except OSError:
        return None
    return known


def _cleanup_empty_ancestors(path: Path, stop_root: Path, existing: set[Path] | None = None) -> None:
    if existing is None:
        return
    cur = path.parent
    stop_clean = core.strip_win_extended_drive(stop_root).resolve()
    while True:
        try:
            cur_clean = core.strip_win_extended_drive(cur).resolve()
        except OSError:
            break
        if cur_clean == stop_clean or cur_clean in existing or not cur_clean.is_relative_to(stop_clean):
            break
        fs_cur = core.win_fs_path(cur_clean)
        try:
            if fs_cur.is_dir() and not any(fs_cur.iterdir()):
                fs_cur.rmdir()
                cur = cur.parent
                continue
        except OSError:
            pass
        break


def _same_nt_file(root: Path, rel_a: str, rel_b: str) -> bool:
    if os.name != "nt" or os.path.normcase(rel_a) != os.path.normcase(rel_b):
        return False
    p_a = root / rel_a
    p_b = root / rel_b
    fs_a = core.win_fs_path(p_a)
    fs_b = core.win_fs_path(p_b)
    try:
        return (
            not core.is_reparse_or_link(p_a)
            and not core.is_reparse_or_link(p_b)
            and os.path.lexists(fs_a)
            and os.path.lexists(fs_b)
            and os.path.samefile(fs_a, fs_b)
        )
    except OSError:
        return False


def _diff_git_ignored(
    root: Path,
    before_ig: frozenset[str],
    after_ig: frozenset[str],
) -> tuple[list[str], list[str]]:
    """计算精确被忽略文件差集；禁用 casefold 合并，仅在 Windows 下对 normcase 相同且双侧 lexists+samefile 的同文件配对抵消。"""
    raw_added = sorted(after_ig - before_ig)
    raw_missing = sorted(before_ig - after_ig)
    if os.name != "nt" or not raw_added or not raw_missing:
        return raw_added, raw_missing
    by_nc: dict[str, list[str]] = {}
    for m in raw_missing:
        by_nc.setdefault(os.path.normcase(m), []).append(m)
    matched_added: set[str] = set()
    matched_missing: set[str] = set()
    for a in raw_added:
        for m in by_nc.get(os.path.normcase(a), ()):
            if m not in matched_missing and _same_nt_file(root, a, m):
                matched_added.add(a)
                matched_missing.add(m)
                break
    if not matched_added:
        return raw_added, raw_missing
    return (
        [a for a in raw_added if a not in matched_added],
        [m for m in raw_missing if m not in matched_missing],
    )


def _rollback_changed_files(
    cwd: Path,
    root: Path,
    target_files: list[str],
    before: _GitSnapshot,
    after: _GitSnapshot,
    backups: dict[str, tuple[bytes, int] | None],
    index_identity: bytes,
    *,
    directories_before: set[Path] | None = None,
    expect_full_restore: bool = True,
    all_changed_files: Sequence[str] = (),
    work_rel: str = "",
    ignored_before: frozenset[str] | None = None,
    ignored_current: frozenset[str] | None = None,
    ignored_baseline: _IgnoredBaseline | None = None,
    ignored_current_baseline: _IgnoredBaseline | None = None,
    excluded_untracked: frozenset[str] = frozenset(),
    head_before: _GitHeadState | None = None,
    index_before: _GitIndexEntries | None = None,
    allow_write_globs: Sequence[str] | None = None,
) -> str:
    """回滚越界或违规变更（含彻底清理新建未跟踪文件 ?? 与越界新建 .gitignore，同时保护既有被忽略文件与疑似改名副本）。"""
    target_set = set(target_files)
    shared = not expect_full_restore
    snap_kw = {"excluded_untracked": excluded_untracked} if excluded_untracked else {}
    if shared:
        # 共享树的既有修改没有归属证据。连同本轮新文件一并保留。
        if before and not _clean_hidden_baseline(before, backups, index_before):
            return "preserved_shared_dirty"
        if head_before is not None and _git_head_state(root) != head_before:
            return "not_attempted_shared"
        if ignored_before is not None:
            if ignored_current is None or _git_ignored_entries(root, work_rel, capture_baseline=False, **snap_kw) != ignored_current:
                return "not_attempted_shared"
        # 回滚范围只能来自违规判定时已记录的差异，禁止补扫后扩大删除范围。
        observed = {rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel)}
        if ignored_before is not None and ignored_current is not None:
            observed.update(ignored_current ^ ignored_before)
        if not target_set <= observed or not observed <= set(all_changed_files):
            return "not_attempted_shared"
    if _index_identity(root) != index_identity or _git_worktree_snapshot(cwd, **snap_kw) != after:
        return "not_attempted_shared" if shared else "unavailable"
    unreverted_gitignore = any(_is_gitignore_relpath(p) for p in all_changed_files if p not in target_set)
    if unreverted_gitignore and any(
        rel not in backups and rel in after and after[rel][0] == "??" for rel in target_files
    ):
        return "unavailable"
    ig_files = ignored_before if ignored_before is not None else frozenset()
    ig_by_nc: dict[str, list[str]] = {}
    if os.name == "nt":
        for p in ig_files:
            ig_by_nc.setdefault(os.path.normcase(p), []).append(p)

    def _was_pre_ignored(rel: str) -> bool:
        if rel in ig_files:
            return True
        if os.name == "nt":
            return any(_same_nt_file(root, rel, p) for p in ig_by_nc.get(os.path.normcase(rel), ()))
        return False

    baseline_nc: dict[str, list[str]] = {}
    if os.name == "nt":
        for p in set(before) | {k for k, v in backups.items() if v is not None}:
            baseline_nc.setdefault(os.path.normcase(p), []).append(p)

    def _is_restored_baseline_alias(rel: str) -> bool:
        if rel in before or backups.get(rel) is not None:
            return True
        if os.name == "nt":
            return os.path.normcase(rel) in baseline_nc
        return False

    allow_list = list(allow_write_globs) if allow_write_globs else []
    mutated = False
    blocked_pre_ignored = False
    shared_files: dict[str, tuple[int, ...]] = {}
    ig_base: _IgnoredBaseline | None = (
        ignored_baseline
        if ignored_baseline is not None
        else getattr(ignored_before, "baseline", None)
    )
    ig_base_incomplete = bool(
        (ignored_baseline is None and getattr(ignored_before, "baseline_incomplete", False))
        or (ig_base is not None and any((rec := ig_base.get(p)) is None or rec[0] < 0 for p in ig_files))
    )
    if ig_files and (ig_base is None or ig_base_incomplete or any(p not in ig_base for p in ig_files)):
        return "not_attempted_shared" if shared else "unavailable"
    ig_cur_incomplete = bool(
        ignored_current_baseline is None
        and getattr(ignored_current, "baseline", None) is None
        and getattr(ignored_current, "baseline_incomplete", False)
    )
    ig_cur_base: _IgnoredBaseline | None = (
        ignored_current_baseline
        if ignored_current_baseline is not None
        else (None if ig_cur_incomplete else getattr(ignored_current, "baseline", None))
    )
    check_suspect_rename: Callable[[str], bool] | None = None

    def _signature(st: os.stat_result) -> tuple[int, ...]:
        # 读取内容可能刷新访问时间。只比较文件身份、权限、链接数和写入相关字段。
        return st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns

    def _file_sha256_bounded(target_path: Path, max_b: int) -> str | None:
        fs_t = core.win_fs_path(target_path)
        open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(fs_t, open_flags)
        try:
            fst = os.fstat(fd)
            if not stat.S_ISREG(fst.st_mode) or fst.st_size < 0 or fst.st_size > max_b:
                return None
            h = hashlib.sha256()
            total_r = 0
            while chunk := os.read(fd, 65536):
                total_r += len(chunk)
                if total_r > max_b:
                    return None
                h.update(chunk)
            return h.hexdigest() if total_r == fst.st_size else None
        finally:
            os.close(fd)

    def _violation_new_file_digest(rel: str, cur_snap: _GitSnapshot | None = None) -> str:
        if rel in after and after[rel][3]:
            return after[rel][3]
        if ig_cur_base is not None and rel in ig_cur_base and ig_cur_base[rel][4]:
            return ig_cur_base[rel][4]
        if not shared and cur_snap is not None and rel in cur_snap and cur_snap[rel][3]:
            return cur_snap[rel][3]
        return ""

    def _try_unlink_new_file(rel: str, cur_snap: _GitSnapshot | None, *, check_digest: bool) -> bool:
        nonlocal mutated, blocked_pre_ignored
        if check_suspect_rename is not None and check_suspect_rename(rel):
            blocked_pre_ignored = True
            return False
        if shared:
            if rel not in shared_files:
                return False
            check_digest = True
        path = root / rel
        fs_path = core.win_fs_path(path)
        if not os.path.lexists(fs_path):
            return True
        if not core.is_safe_local_path(path) or core.is_reparse_or_link(path):
            return False
        st = fs_path.lstat()
        if shared and _signature(st) != shared_files[rel]:
            return False
        if not (stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and 0 <= st.st_size <= _GIT_HASH_MAX_BYTES):
            return False
        if check_digest:
            exp_sha = _violation_new_file_digest(rel, cur_snap)
            if not exp_sha:
                return False
            cur_sha = _file_sha256_bounded(path, _GIT_HASH_MAX_BYTES)
            if cur_sha != exp_sha:
                return False
        if shared and _signature(fs_path.lstat()) != shared_files[rel]:
            return False
        fs_path.unlink()
        _cleanup_empty_ancestors(path, root, directories_before)
        mutated = True
        return True

    try:
        for rel in target_files:
            path = root / rel
            if not core.is_safe_local_path(path):
                return "unavailable"
            fs_path = core.win_fs_path(path)
            try:
                st: os.stat_result | None = fs_path.lstat()
            except FileNotFoundError:
                st = None
            if st is not None:
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    return "unavailable"
                if rel in after and (not after[rel][3] or (st.st_size > _GIT_HASH_MAX_BYTES and rel not in backups)):
                    return "unavailable"
                if shared:
                    sig1 = _signature(st)
                    try:
                        if rel in after and after[rel][3]:
                            cap_b = _GIT_HIDDEN_HASH_MAX_BYTES if rel in backups else _GIT_HASH_MAX_BYTES
                            cur_sha = _file_sha256_bounded(path, cap_b)
                            if cur_sha != after[rel][3] or _signature(fs_path.lstat()) != sig1:
                                return "not_attempted_shared"
                        elif rel not in after and rel not in before and rel not in backups:
                            ig_rec = ig_cur_base.get(rel) if ig_cur_base is not None else None
                            if ig_rec is None or ig_rec[0] < 0:
                                return "not_attempted_shared"
                            b_sz, b_mt, b_md, b_ino, b_sha = ig_rec
                            if (int(st.st_size), int(st.st_mtime_ns), stat.S_IMODE(st.st_mode), int(st.st_ino)) != (
                                b_sz, b_mt, b_md, b_ino
                            ):
                                return "not_attempted_shared"
                            if b_sha:
                                cur_sha = _file_sha256_bounded(path, _GIT_HASH_MAX_BYTES)
                                if cur_sha != b_sha or _signature(fs_path.lstat()) != sig1:
                                    return "not_attempted_shared"
                            elif st.st_size <= _GIT_HASH_MAX_BYTES:
                                return "not_attempted_shared"
                    except FileNotFoundError:
                        return "not_attempted_shared"
                    shared_files[rel] = sig1
            elif shared and (
                (rel in after and after[rel][1] >= 0)
                or (rel not in after and rel in before)
                or (ig_cur_base is not None and rel in ig_cur_base)
                or (ignored_current is not None and rel in ignored_current)
            ):
                return "not_attempted_shared"

        # 阶段 1A 前先扫描 ig_files 是否存在已消失或原路径已被新文件顶替的既有被忽略文件，阻断覆盖受跟踪唯一副本
        missing_pre_igs: list[str] = []
        displaced_pre_igs: list[str] = []
        for p in sorted(ig_files):
            p_obj = root / p
            fs_p = core.win_fs_path(p_obj)
            if not os.path.lexists(fs_p):
                if not (os.name == "nt" and any(_same_nt_file(root, p, q) for q in ig_files if q != p)):
                    missing_pre_igs.append(p)
                continue
            b_rec = ig_base.get(p) if ig_base is not None else None
            if b_rec is None or b_rec[0] < 0:
                return "not_attempted_shared" if shared else "unavailable"
            b_sz, b_mt, b_md, b_ino, b_sha = b_rec
            try:
                st_ig = fs_p.lstat()
            except OSError:
                displaced_pre_igs.append(p)
                continue
            if (
                not stat.S_ISREG(st_ig.st_mode)
                or core.is_reparse_or_link(p_obj)
                or (b_ino > 0 and int(st_ig.st_ino) != b_ino)
                or int(st_ig.st_size) != b_sz
            ):
                displaced_pre_igs.append(p)
            elif b_sha:
                try:
                    cur_ig_sha = _file_sha256_bounded(p_obj, _GIT_HASH_MAX_BYTES)
                except OSError:
                    cur_ig_sha = None
                if cur_ig_sha != b_sha:
                    displaced_pre_igs.append(p)
            elif (int(st_ig.st_mtime_ns), stat.S_IMODE(st_ig.st_mode)) != (b_mt, b_md):
                displaced_pre_igs.append(p)
        suspect_pre_igs = sorted(set(missing_pre_igs) | set(displaced_pre_igs))
        pre_ig_missing = bool(missing_pre_igs)
        blocked_tracked_overwrite = False

        def _suspected_renamed_from_missing_ignored(rel_target: str) -> bool:
            if not suspect_pre_igs:
                return False
            t_path = root / rel_target
            fs_t = core.win_fs_path(t_path)
            if not os.path.lexists(fs_t):
                return False
            if ig_base is None:
                return True
            try:
                st_t = fs_t.lstat()
            except OSError:
                return True
            t_sha: str | None = None
            for m_ig in suspect_pre_igs:
                b_rec = ig_base.get(m_ig)
                if b_rec is None or b_rec[0] < 0:
                    return True
                b_sz, _b_mt, _b_md, b_ino, b_sha = b_rec
                if b_ino > 0 and int(st_t.st_ino) == b_ino:
                    return True
                if int(st_t.st_size) == b_sz:
                    if not b_sha:
                        return True
                    if t_sha is None:
                        if st_t.st_size > _GIT_HASH_MAX_BYTES:
                            return True
                        try:
                            t_sha = _file_sha256_bounded(t_path, _GIT_HASH_MAX_BYTES)
                        except OSError:
                            t_sha = None
                        if t_sha is None:
                            return True
                    if t_sha == b_sha:
                        return True
            return False

        check_suspect_rename = _suspected_renamed_from_missing_ignored

        # 阶段 1A：仅恢复 backups 与受跟踪文件，绝不对未跟踪或被忽略文件调用 `git restore`
        untracked_candidates: list[str] = []
        restored_gitignore = False
        for rel in target_files:
            path = root / rel
            fs_path = core.win_fs_path(path)
            if shared:
                current = _signature(fs_path.lstat()) if os.path.lexists(fs_path) else None
                if current != shared_files.get(rel):
                    return "partial_failed" if mutated else "not_attempted_shared"
                if current is not None:
                    exp_d = after[rel][3] if (rel in after and after[rel][3]) else (
                        ig_cur_base[rel][4] if (ig_cur_base is not None and rel in ig_cur_base) else ""
                    )
                    if exp_d:
                        cap_b = _GIT_HIDDEN_HASH_MAX_BYTES if rel in backups else _GIT_HASH_MAX_BYTES
                        cur_sha = _file_sha256_bounded(path, cap_b)
                        if cur_sha != exp_d or _signature(fs_path.lstat()) != current:
                            return "partial_failed" if mutated else "not_attempted_shared"
            if rel in backups and backups[rel] is not None:
                if _suspected_renamed_from_missing_ignored(rel):
                    blocked_tracked_overwrite = True
                    continue
                raw, mode = backups[rel]
                core.atomic_write_bytes(path, raw, reject_hardlink=True)
                fs_path.chmod(mode)
                mutated = True
                if _is_gitignore_relpath(rel):
                    restored_gitignore = True
            elif rel in backups:
                if _suspected_renamed_from_missing_ignored(rel):
                    blocked_tracked_overwrite = True
                    continue
                fs_path.unlink(missing_ok=True)
                _cleanup_empty_ancestors(path, root, directories_before)
                mutated = True
                if _is_gitignore_relpath(rel):
                    restored_gitignore = True
            elif rel in ig_files or _was_pre_ignored(rel):
                if not os.path.lexists(fs_path):
                    pre_ig_missing = True
                elif rel in after and after[rel][0] == "??":
                    untracked_candidates.append(rel)
                elif ig_base is not None and (rel in ig_base or _was_pre_ignored(rel)):
                    blocked_pre_ignored = True
            elif (rel in after and after[rel][0] == "??") or (rel not in before and rel not in after):
                if os.path.lexists(fs_path):
                    untracked_candidates.append(rel)
            else:
                if _suspected_renamed_from_missing_ignored(rel):
                    blocked_tracked_overwrite = True
                    continue
                subprocess.run(
                    ["git", "--no-optional-locks", "--literal-pathspecs", "-C", str(root),
                     "restore", "--worktree", "--", rel],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                mutated = True
                if _is_gitignore_relpath(rel):
                    restored_gitignore = True

        # 阶段 1B 与阶段 2：先检查是否存在已消失的既有被忽略文件（疑似改名时禁删任何新建被忽略文件），否则按序清理越界新建文件
        clean_failed = False
        has_lost_pre_ig = pre_ig_missing
        if untracked_candidates or restored_gitignore or ignored_before is not None:
            cur_snap = _git_worktree_snapshot(cwd, **snap_kw) if restored_gitignore else after
            if cur_snap is None:
                return "partial_failed"
            cur_ig: frozenset[str] | None = None
            seen_igs: set[str] = set()
            while True:
                cur_ig = _git_ignored_entries(root, work_rel, capture_baseline=False, **snap_kw) if ignored_before is not None else None
                if ignored_before is not None and cur_ig is None:
                    return "partial_failed"
                if cur_ig is not None:
                    ig_add_cur, ig_miss_cur = _diff_git_ignored(root, ig_files, cur_ig)
                    if any(not os.path.lexists(core.win_fs_path(root / m)) for m in ig_miss_cur):
                        has_lost_pre_ig = True
                else:
                    ig_add_cur = []
                cand_pool = set(cur_snap) | set(untracked_candidates) | (set() if has_lost_pre_ig else set(ig_add_cur))
                cand_igs = sorted(
                    [
                        r
                        for r in cand_pool
                        if r not in seen_igs
                        and _is_gitignore_relpath(r)
                        and not _is_restored_baseline_alias(r)
                        and not _was_pre_ignored(r)
                        and not has_lost_pre_ig
                        and os.path.lexists(core.win_fs_path(root / r))
                        and (r in target_set or expect_full_restore)
                    ],
                    key=lambda p: (p.count("/"), p),
                )
                if not cand_igs:
                    break
                progressed = False
                for rel in cand_igs:
                    seen_igs.add(rel)
                    if _suspected_renamed_from_missing_ignored(rel):
                        blocked_pre_ignored = True
                        continue
                    if not _try_unlink_new_file(
                        rel,
                        cur_snap,
                        check_digest=(shared or bool(_violation_new_file_digest(rel, cur_snap)) or rel in after or rel in cur_snap),
                    ):
                        clean_failed = True
                        continue
                    restored_gitignore = True
                    cur_snap = _git_worktree_snapshot(cwd, **snap_kw)
                    if cur_snap is None:
                        return "partial_failed"
                    progressed = True
                    break
                if not progressed:
                    break

            if ignored_before is not None:
                cur_ig = _git_ignored_entries(root, work_rel, capture_baseline=False, **snap_kw)
                if cur_ig is None:
                    return "partial_failed"
                if any(not os.path.lexists(core.win_fs_path(root / m)) for m in _diff_git_ignored(root, ig_files, cur_ig)[1]):
                    has_lost_pre_ig = True

            phase2_targets: list[str] = [
                r for r in untracked_candidates if not _is_gitignore_relpath(r) or r not in seen_igs
            ]
            if restored_gitignore and not has_lost_pre_ig:
                phase2_set = set(phase2_targets)
                for rel, state in sorted(cur_snap.items()):
                    if (
                        rel not in phase2_set
                        and not _is_gitignore_relpath(rel)
                        and rel not in before
                        and state[0] == "??"
                        and (expect_full_restore or rel in target_set)
                    ):
                        phase2_targets.append(rel)
                        phase2_set.add(rel)
            for rel in phase2_targets:
                if _is_restored_baseline_alias(rel):
                    continue
                if _was_pre_ignored(rel):
                    if rel in cur_snap and cur_snap[rel][0] == "??":
                        blocked_pre_ignored = True
                    continue
                if has_lost_pre_ig:
                    continue
                if _suspected_renamed_from_missing_ignored(rel):
                    blocked_pre_ignored = True
                    continue
                if not _try_unlink_new_file(
                    rel,
                    cur_snap,
                    check_digest=(shared or bool(_violation_new_file_digest(rel, cur_snap)) or rel in after or rel in cur_snap),
                ):
                    clean_failed = True
            if clean_failed:
                return "partial_failed" if (not shared or mutated) else "not_attempted_shared"
            if blocked_pre_ignored or has_lost_pre_ig or blocked_tracked_overwrite:
                return "partial_failed" if mutated else "unavailable"

        if blocked_tracked_overwrite or blocked_pre_ignored:
            return "partial_failed" if mutated else "unavailable"

        if ignored_before is not None:
            ignored_after = _git_ignored_entries(root, work_rel, capture_baseline=False, **snap_kw)
            if ignored_after is None:
                return "partial_failed"
            added_ig, missing_ig = _diff_git_ignored(root, ig_files, ignored_after)
            if pre_ig_missing or any(not os.path.lexists(core.win_fs_path(root / m)) for m in missing_ig):
                return "partial_failed" if mutated else "unavailable"
            bad_new_ig = added_ig if expect_full_restore else _find_out_of_scope_files(added_ig, allow_list)
            if bad_new_ig:
                for p in bad_new_ig:
                    if _is_restored_baseline_alias(p) or _was_pre_ignored(p) or has_lost_pre_ig:
                        return "partial_failed" if (not shared or mutated) else "not_attempted_shared"
                    if _suspected_renamed_from_missing_ignored(p):
                        blocked_pre_ignored = True
                        continue
                    if not _try_unlink_new_file(
                        p,
                        None,
                        check_digest=(shared or bool(_violation_new_file_digest(p))),
                    ):
                        return "partial_failed" if (not shared or mutated) else "not_attempted_shared"
                if blocked_pre_ignored:
                    return "partial_failed" if mutated else "unavailable"
                ignored_after = _git_ignored_entries(root, work_rel, capture_baseline=False, **snap_kw)
                if ignored_after is None:
                    return "partial_failed"
                rem_ig, missing_ig = _diff_git_ignored(root, ig_files, ignored_after)
                if (expect_full_restore and rem_ig) or _find_out_of_scope_files(rem_ig, allow_list):
                    return "partial_failed"
            for p in missing_ig:
                if (
                    not os.path.lexists(core.win_fs_path(root / p))
                    or expect_full_restore
                    or bool(_find_out_of_scope_files([p], allow_list))
                ):
                    return "partial_failed" if mutated else "unavailable"
    except (OSError, ValueError, subprocess.SubprocessError):
        return "partial_failed"

    restored = _git_worktree_snapshot(cwd, **snap_kw)
    if restored is None or _index_identity(root) != index_identity:
        return "partial_failed"

    def _snap_entry_same(
        b_st: tuple[str, int, int, str, int] | None,
        r_st: tuple[str, int, int, str, int] | None,
    ) -> bool:
        if b_st is None or r_st is None:
            return False
        if b_st[3] and r_st[3]:
            return b_st[:2] + b_st[3:] == r_st[:2] + r_st[3:]
        return b_st == r_st

    if expect_full_restore:
        if restored.keys() != before.keys():
            return "partial_failed"
        check_keys = list(before.keys())
    else:
        for rel in target_files:
            if rel not in before and rel in restored:
                return "partial_failed"
            if rel in before and rel not in restored:
                return "partial_failed"
        residual_diff = sorted(
            p for p in (set(before) | set(restored)) if not _snap_entry_same(before.get(p), restored.get(p))
        )
        if _find_out_of_scope_files(residual_diff, allow_list):
            return "partial_failed"
        check_keys = [rel for rel in target_files if rel in before]

    for rel in check_keys:
        if not _snap_entry_same(before[rel], restored[rel]):
            return "partial_failed"
        if rel in backups and backups[rel] is not None:
            try:
                if stat.S_IMODE(core.win_fs_path(root / rel).lstat().st_mode) != backups[rel][1]:
                    return "partial_failed"
            except OSError:
                return "partial_failed"
    return "rolled_back"


def _git_worktree_snapshot(
    cwd: Path, *, excluded_untracked: frozenset[str] = frozenset(),
) -> _GitSnapshot | None:
    """只读采集 Git 工作树变更指纹 (xy_status, size, mtime_ns, sha256_if_le_4mib, mode)，非 Git 目录返回 None。"""
    base_cwd = core.strip_win_extended_drive(cwd)
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-C",
                str(base_cwd),
                "status",
                "--porcelain=v1",
                "--no-renames",
                "-z",
                "--untracked-files=all",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            check=False,
            creationflags=cflags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None

    git_root = _resolve_git_root(base_cwd)
    if git_root is None:
        return None
    try:
        v_proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(git_root), "ls-files", "-v", "-z"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            check=False,
            creationflags=cflags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if v_proc.returncode != 0:
        return None
    hidden_tags: dict[str, str] = {}
    for v_tok in (v_proc.stdout or b"").split(b"\x00"):
        if not v_tok:
            continue
        if len(v_tok) < 3 or v_tok[1:2] != b" ":
            return None
        v_tag = v_tok[:1].decode("ascii", errors="replace")
        if v_tag == "H":
            continue
        try:
            v_rel = _normalize_git_relpath(v_tok[2:].decode("utf-8"))
        except UnicodeError:
            return None
        if not v_rel or Path(v_rel).anchor or ".." in Path(v_rel).parts:
            return None
        hidden_tags.setdefault(v_rel, v_tag)

    work_rel = ""
    if base_cwd != git_root:
        with contextlib.suppress(ValueError):
            work_rel = base_cwd.relative_to(git_root).as_posix()

    def _stat_digest(raw_rel: str, allow_missing: bool, *, force_hash: bool = False) -> tuple[int, int, str, int] | None:
        file_path = git_root / raw_rel
        fs_file = core.win_fs_path(file_path)
        try:
            st = fs_file.lstat()
        except FileNotFoundError:
            return (-1, -1, "", -1) if allow_missing else None
        except OSError:
            return None
        size = int(st.st_size)
        mtime_ns = int(st.st_mtime_ns)
        sha256_hex = ""
        try:
            if force_hash:
                if (
                    not stat.S_ISREG(st.st_mode)
                    or core.is_reparse_or_link(file_path)
                    or not core.is_safe_local_path(file_path)
                    or size < 0
                    or size > _GIT_HIDDEN_HASH_MAX_BYTES
                ):
                    return None
                open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                fd = os.open(fs_file, open_flags)
                try:
                    fst = os.fstat(fd)
                    if not stat.S_ISREG(fst.st_mode) or not os.path.samestat(fst, st):
                        return None
                    hasher = hashlib.sha256()
                    read_total = 0
                    while True:
                        chunk = os.read(fd, 65536)
                        if not chunk:
                            break
                        read_total += len(chunk)
                        if read_total > _GIT_HIDDEN_HASH_MAX_BYTES:
                            return None
                        hasher.update(chunk)
                finally:
                    os.close(fd)
                if read_total != size:
                    return None
                end_st = fs_file.lstat()
                if (
                    not os.path.samestat(end_st, st)
                    or int(end_st.st_size) != size
                    or int(end_st.st_mtime_ns) != mtime_ns
                    or end_st.st_mode != st.st_mode
                ):
                    return None
                sha256_hex = hasher.hexdigest()
            elif (
                stat.S_ISREG(st.st_mode)
                and not core.is_reparse_or_link(file_path)
                and 0 <= size <= _GIT_HASH_MAX_BYTES
            ):
                sha256_hex = hashlib.sha256(core.read_bounded_bytes(file_path, _GIT_HASH_MAX_BYTES)).hexdigest()
        except (OSError, ValueError):
            return None
        return (size, mtime_ns, sha256_hex, stat.S_IMODE(st.st_mode))

    snap: _GitSnapshot = {}
    # 禁用重命名合并，使源路径的删除和目标路径的新增均接受范围检查。
    for tok in (proc.stdout or b"").split(b"\x00"):
        if not tok:
            continue
        if len(tok) < 4 or tok[2:3] != b" ":
            return None
        xy_status = tok[:2].decode("ascii", errors="replace")
        try:
            raw_rel = _normalize_git_relpath(tok[3:].decode("utf-8"))
        except UnicodeError:
            return None
        if not raw_rel or Path(raw_rel).anchor or ".." in Path(raw_rel).parts:
            return None
        if xy_status == "??" and _is_excluded_receipt_relpath(raw_rel, work_rel, excluded_untracked):
            continue
        is_hidden = raw_rel in hidden_tags
        meta = _stat_digest(raw_rel, ("D" in xy_status) or is_hidden, force_hash=is_hidden)
        if meta is None:
            return None
        snap[raw_rel] = (xy_status, *meta)
    for raw_rel, v_tag in hidden_tags.items():
        if raw_rel in snap or (
            _is_excluded_receipt_relpath(raw_rel, work_rel, excluded_untracked)
            and not os.path.lexists(core.win_fs_path(git_root / raw_rel))
        ):
            continue
        meta = _stat_digest(raw_rel, True, force_hash=True)
        if meta is None:
            return None
        snap[raw_rel] = (f"~{v_tag}", *meta)
    return snap


def _local_state_receipt_dir(cwd: Path) -> Path:
    resolved = core.local_state_receipt_dir(cwd, create=True)
    if resolved is None:
        raise ValueError(f"不安全的本机状态回执目录: {cwd}")
    return resolved


def _receipt_dir(cwd: Path, receipt_dir: Path | str | None = None) -> Path:
    if not receipt_dir:
        return _local_state_receipt_dir(cwd)
    target = core.strip_win_extended_drive(Path(receipt_dir))
    if not core.is_safe_local_path(target):
        raise ValueError(f"不安全的回执目录路径: {target}")
    target = target.expanduser().absolute()
    core.win_fs_path(target).mkdir(mode=0o700, parents=True, exist_ok=True)
    return target


_RECEIPT_STEM_RE = re.compile(
    r"[0-9]{8}_[0-9]{6}_(?:agy|antigravity|codex|claude|dsh|opencode|oc)_[0-9a-f]{8}"
)


def _prune_receipt_dir(rdir: Path, *, shared: bool = False) -> None:
    """正在运行的任务和一小时内更新的文件优先保留，流日志与终态回执分别计限。"""
    del shared
    if not core.is_safe_local_path(rdir):
        return
    root = core.win_fs_path(rdir)
    with contextlib.suppress(TimeoutError, OSError, ValueError), core.advisory_file_lock(
        rdir / ".prune.lock", timeout_sec=0.0, dir_mode=0o700
    ):
        now = time.time()
        streams: list[tuple[float, str, int, Path]] = []
        groups: dict[str, list[tuple[float, str, Path]]] = {}
        for path in root.iterdir():
            name = path.name
            if name.endswith(".running.json") or name == ".prune.lock":
                continue
            suffix = next((s for s in (".stream.jsonl", ".final.json", ".json", ".md") if name.endswith(s)), None)
            if not suffix:
                continue
            stem = name[:-len(suffix)]
            if not _RECEIPT_STEM_RE.fullmatch(stem):
                continue
            try:
                st = path.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or core.is_reparse_or_link(path):
                continue
            if suffix == ".stream.jsonl":
                streams.append((st.st_mtime, stem, st.st_size, path))
            elif not os.path.lexists(root / f"{stem}.running.json"):
                groups.setdefault(stem, []).append((st.st_mtime, suffix, path))

        def discard(stem: str, path: Path) -> bool:
            try:
                if path.lstat().st_mtime >= now - 3600 or os.path.lexists(root / f"{stem}.running.json"):
                    return False
                path.unlink()
                return True
            except OSError:
                return False

        total = sum(item[2] for item in streams)
        for index, (mtime, stem, size, path) in enumerate(sorted(streams)):
            if index < len(streams) - 16 or mtime < now - 7 * 86400 or total > 32 * 1024 * 1024:
                if discard(stem, path):
                    total -= size

        complete_stems = [
            stem for stem, items in groups.items() if any(sfx in (".json", ".final.json") for _, sfx, _ in items)
        ]
        orphan_md_stems = [stem for stem in groups if stem not in set(complete_stems)]
        ordered_complete = sorted(complete_stems, key=lambda stem: (max(t for t, _, _ in groups[stem]), stem))
        for stem in ordered_complete[:-128]:
            if all(t < now - 3600 for t, _, _ in groups[stem]):
                for _, _, path in groups[stem]:
                    discard(stem, path)
        ordered_orphans = sorted(orphan_md_stems, key=lambda stem: (max(t for t, _, _ in groups[stem]), stem))
        for stem in ordered_orphans[:-16]:
            if all(t < now - 3600 for t, _, _ in groups[stem]):
                for _, _, path in groups[stem]:
                    discard(stem, path)


_DETACHED_VERIFY_STREAMS: deque[Any] = deque(maxlen=32)


def _exec_verify_subprocess(
    verify_cmd: str,
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
    out_buf: Any,
    attach_job: Callable[[subprocess.Popen[Any]], None],
    close_job: Callable[[subprocess.Popen[Any] | None], None],
    kill_tree: Callable[[subprocess.Popen[Any]], None],
) -> int:
    """无缓冲二进制管道执行自检子进程，超时或遗留脱离孙进程持有写端时绝不阻塞主线程。"""
    vproc: subprocess.Popen[Any] | None = None
    reader: threading.Thread | None = None
    raw_out: Any = None
    try:
        vproc = subprocess.Popen(
            verify_cmd, shell=True, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=False, bufsize=0,
            start_new_session=(os.name != "nt"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
        attach_job(vproc)
        raw_out = vproc.stdout

        def _drain() -> None:
            if raw_out is None:
                return
            carry = b""
            try:
                while chunk := raw_out.read(4096):
                    parts = ((carry + chunk) if carry else chunk).split(b"\n")
                    carry = parts.pop()
                    for part in parts:
                        out_buf.append(part.decode("utf-8", errors="replace") + "\n")
                    if len(carry) > 8192:
                        out_buf.append(carry.decode("utf-8", errors="replace"))
                        carry = b""
            except (OSError, ValueError):
                pass
            if carry:
                out_buf.append(carry.decode("utf-8", errors="replace"))

        reader = threading.Thread(target=_drain, daemon=True)
        reader.start()
        return vproc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if vproc is not None:
            kill_tree(vproc)
        out_buf.append("verify_cmd timed out\n")
        return 124
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        if vproc is not None and vproc.poll() is None:
            kill_tree(vproc)
        out_buf.append(f"{type(exc).__name__}: {exc}\n")
        return 1
    finally:
        if vproc is not None:
            try:
                if vproc.poll() is None:
                    kill_tree(vproc)
                elif os.name == "posix":
                    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                        os.killpg(vproc.pid, signal.SIGKILL)
            finally:
                close_job(vproc)
                if reader is not None and reader.ident is not None:
                    reader.join(timeout=0.2)
                    if reader.is_alive() and sys.platform == "win32":
                        with contextlib.suppress(Exception):
                            import ctypes
                            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                            h_th = k32.OpenThread(0x0001, False, int(reader.ident))
                            if h_th:
                                try:
                                    k32.CancelSynchronousIo(h_th)
                                finally:
                                    k32.CloseHandle(h_th)
                        reader.join(timeout=0.1)
                if raw_out is not None:
                    if reader is not None and reader.is_alive():
                        vproc.stdout = None
                        _DETACHED_VERIFY_STREAMS.append(raw_out)
                    else:
                        with contextlib.suppress(OSError, ValueError, RuntimeError, BufferError):
                            raw_out.close()

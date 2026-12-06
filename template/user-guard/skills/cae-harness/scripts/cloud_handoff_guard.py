#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""cloud_handoff_guard.py - Gemini 云端沙盒出站交接预检与跨压缩续接盘点工具。

针对 Gemini 云端环境无用户自定义生命周期钩子（no_user_lifecycle_hooks）的运行边界，
提供两项仅依赖 Python 3.11+ 标准库的纯离线确定性子命令：
1. preflight    : 上传 _gemini_handoff/<批次>/ 前校验路径链接、NTFS 命名兼容、编码换行、路径与凭据泄漏，输出 SHA-256 清单与本机合入命令。
2. resume-check : 长会话自动压缩续接或阶段切换时只读扫描 task.md、公理审查单与已下载文件摘要。
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import shlex
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

_WIN_LINK_REPARSE_TAGS = frozenset({
    getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C),
    getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003),
    getattr(stat, "IO_REPARSE_TAG_APPEXECLINK", 0x8000001B),
    0xA000001D,
})
_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,
    0x80000017,
    *(0x9000001A | (i << 12) for i in range(16)),
})


def _fallback_is_reparse_or_link(path: Path) -> bool:
    p = path if isinstance(path, Path) else Path(path)
    try:
        st = p.lstat()
    except OSError:
        return False
    mode = getattr(st, "st_mode", None)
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


def _fallback_sorted_posix_paths(paths: Iterable[Path], root: Path) -> List[Path]:
    root_path = root if isinstance(root, Path) else Path(root)
    return sorted(
        (p if isinstance(p, Path) else Path(p) for p in paths),
        key=lambda p: p.relative_to(root_path).as_posix().encode("utf-8"),
    )


def _sort_posix_strings(items: Iterable[str]) -> List[str]:
    return sorted((s.replace("\\", "/") for s in items), key=lambda s: s.encode("utf-8"))


def _load_uguard_primitives() -> Tuple[Callable[[Path], bool], Callable[[Iterable[Path], Path], List[Path]]]:
    here = Path(__file__).resolve()
    candidates = [here.parent / "_harness" / "uguard_core.py"]
    if len(here.parents) >= 4:
        candidates.append(here.parents[3] / "hooks" / "_lib" / "uguard_core.py")
    cand = next((c for c in candidates if not _fallback_is_reparse_or_link(c) and c.is_file()), candidates[0])
    if not _fallback_is_reparse_or_link(cand) and cand.is_file():
        try:
            spec = importlib.util.spec_from_file_location("_cloud_guard_uguard_core", cand)
            if spec is not None and spec.loader is not None:
                mod = importlib.util.module_from_spec(spec)
                _prev_bc = sys.dont_write_bytecode
                sys.dont_write_bytecode = True
                try:
                    spec.loader.exec_module(mod)
                finally:
                    sys.dont_write_bytecode = _prev_bc
                fn_link = getattr(mod, "is_reparse_or_link", None)
                fn_sort = getattr(mod, "sorted_posix_paths", None)
                if callable(fn_link) and callable(fn_sort):
                    return fn_link, fn_sort
        except Exception:
            pass
    return _fallback_is_reparse_or_link, _fallback_sorted_posix_paths


is_reparse_or_link, sorted_posix_paths = _load_uguard_primitives()

_BATCH_NAME_RE = re.compile(r"^\d{8}_[A-Za-z0-9_\-\u4e00-\u9fff]{1,64}$")
_WIN_ILLEGAL_CHAR_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WIN_RESERVED_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
    | {"COM\u00b9", "COM\u00b2", "COM\u00b3", "LPT\u00b9", "LPT\u00b2", "LPT\u00b3"}
)
_JUNK_DIR_NAMES = frozenset(
    name.casefold()
    for name in (
        ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
        "_gemini_handoff", ".cae_ref_inputs", ".sandbox-secrets", ".venv", "venv", "node_modules", ".lake",
    )
)
_JUNK_FILE_NAMES = frozenset(name.casefold() for name in (".DS_Store", "Thumbs.db", ".git"))
_JUNK_SUFFIXES = (".pyc", ".pyo", ".lock")
_MAX_PREFLIGHT_FILE_BYTES = 64 * 1024 * 1024

_PATH_LEAK_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("cloud_working_dir", re.compile("/" + "working_dir/")),
    ("cloud_artifact_dir", re.compile("artifacts/" + "file_generation/")),
    ("cloud_planner_task", re.compile("artifacts/planner/" + r"task\.md")),
    ("cloud_uploaded_dir", re.compile("user_uploaded_" + "files/")),
    ("windows_user_profile", re.compile(r"[A-Za-z]:(?:[/\\]{1,2})Users(?:[/\\]{1,2})(?![<\[])(?:(?!(?:Public|Default)\b)[A-Za-z0-9._\-]{2,})")),
    ("wsl_unc_host_path", re.compile(r"\\\\wsl(?:\.localhost|\$)\\[^\\\s\"'`<>]+\\(?!tmp(?:[/\\]|$))[^\s\"'`<>]+")),
    (
        "posix_host_home",
        re.compile(
            r"/(?:Users|home)/(?!(?:user|username|ubuntu|debian|runner|root|alice|bob|testuser|example)\b|[<\[])[A-Za-z0-9._\-]{2,}/"
        ),
    ),
)

_TOKEN_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("github_classic_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{36,}\b")),
    ("github_fine_grained_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("gitlab_pat", re.compile(r"\bglpat-[A-Za-z0-9\-_]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("google_oauth_access_token", re.compile(r"\bya29\.[0-9A-Za-z\-_]{20,}\b")),
    ("openai_or_api_secret_key", re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b")),
    ("aws_access_key_id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("aws_sts_session_key_id", re.compile(r"\bASIA[0-9A-Z]{16}\b")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("pem_private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("bearer_authorization_header", re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9\-._~+/]{20,}")),
)

_KV_QUOTED_SECRET_RE = re.compile(
    r"""(?i)(?:["']?(ANTHROPIC_AUTH_TOKEN|ANTHROPIC_API_KEY|DEEPSEEK_API_KEY|OPENAI_API_KEY|GEMINI_API_KEY|GOOGLE_API_KEY|api_key|auth_token|access_token|refresh_token|client_secret|private_key)["']?)\s*[:=]\s*["']([^"'\s]{16,})["']"""
)
_KV_UNQUOTED_ENV_SECRET_RE = re.compile(
    r"""(?i)(?:^|[\s;|&])(?:export\s+|env\s+|set\s+(?:"(?=[A-Za-z_]))?)?(ANTHROPIC_AUTH_TOKEN|ANTHROPIC_API_KEY|DEEPSEEK_API_KEY|OPENAI_API_KEY|GEMINI_API_KEY|GOOGLE_API_KEY)=([^\s#"'`;|&]{16,})"?"""
)
_SAFE_SECRET_PLACEHOLDER_SUBSTRS = (
    "via-router", "placeholder", "example", "dummy", "redacted", "your_", "your-",
    "replace_", "changeme", "test_", "tok_", "fake_", "mock_", "sample_", "none", "null", "empty", "unset",
)


def _is_safe_secret_placeholder(val: str) -> bool:
    v = val.strip()
    if (
        not v
        or any(ch in v for ch in ("<", ">", "[", "]", "{", "}", "$", "%", "\\", "*", "..."))
        or v.startswith(("/", "./", "../", "~/"))
        or "://" in v
    ):
        return True
    low = v.lower()
    if any(tok in low for tok in _SAFE_SECRET_PLACEHOLDER_SUBSTRS):
        return True
    if len(set(v)) <= 3 or re.fullmatch(r"[a-z_]+", v):
        return True
    return False


def _is_forbidden_credential_relpath(rel_path: str) -> Optional[str]:
    rel_low = rel_path.replace("\\", "/").lower()
    fname = rel_low.rsplit("/", 1)[-1]
    if fname == (".e" + "nv") or (
        fname.startswith(".e" + "nv.") and not fname.endswith((".example", ".sample", ".template"))
    ):
        return "严禁在交接包中混入环境密钥文件"
    if fname.endswith((".p" + "em", ".k" + "ey", ".pfx", ".p12")):
        return "严禁在交接包中混入私钥或证书文件"
    if fname == ("au" + "th.json") or (
        "cred" + "entials" in fname and fname.endswith((".json", ".yaml", ".yml"))
    ):
        return "严禁在交接包中混入账户认证凭据文件"
    if rel_low == (".cl" + "aude/settings.json") or rel_low.endswith("/.cl" + "aude/settings.json"):
        return "严禁在交接包中混入本机 settings.json 配置文件"
    if ".bak-before-live-switch-" in fname or fname.startswith("cc-switch.db"):
        return "严禁在交接包中混入含凭据的交换备份或本地数据库文件"
    return None

_AXIOM_REQUIRED_KEYS = frozenset({
    ("schema_" + "version"),
    "profile",
    "current_state",
    "effective_claim",
    ("stage_" + "records"),
})
_RESUME_SKIP_DIRS = frozenset({
    "skills",
    "downloads",
    "_gemini_handoff",
    "handoff_staging",
    "clean_room_packet",
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
})
_TASK_CHECKBOX_RE = re.compile(r"^(\s*)-\s*\[([ xX/])\]\s+(.*\S)\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_STAGE_SEQUENCE: Dict[str, Tuple[str, ...]] = {
    "core": ("L0_WELLFORMED", "L1_ROOT_CONSISTENCY", "L2_CONSTRAINT_ROLE", "L3_EMPIRICAL_EXIT"),
    "cae": ("S0_TYPING", "S1_ROOT_MEASURE", "S2_SYMMETRY_JUMP", "S3_CLOSURE_CONSTRAINT", "S4_LOCAL_SPECTRAL_VV"),
}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mtime_utc_iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file_streaming(path: Path) -> Tuple[str, int]:
    with path.open("rb") as fh:
        digest = hashlib.file_digest(fh, "sha256").hexdigest()
        size_b = fh.tell()
    return digest, size_b


def _has_dotdot_segment(raw: str) -> bool:
    norm = raw.replace("\\", "/")
    return ".." in norm.split("/")


def _check_ancestor_links(target: Path) -> Optional[str]:
    cur = Path(os.path.abspath(os.path.expanduser(str(target))))
    parts = cur.parts
    if not parts:
        return None
    acc = Path(parts[0])
    for part in parts[1:]:
        acc = acc / part
        if os.path.lexists(acc) and is_reparse_or_link(acc):
            return str(acc)
    return None


def _is_same_or_subpath_casefold(candidate: Path, parent: Path) -> bool:
    cand_norm = unicodedata.normalize("NFC", candidate.as_posix()).rstrip("/").casefold()
    par_norm = unicodedata.normalize("NFC", parent.as_posix()).rstrip("/").casefold()
    return cand_norm == par_norm or cand_norm.startswith(par_norm + "/")


def _validate_ntfs_entry_name(name: str) -> Optional[str]:
    if name.startswith("-"):
        return f"禁止使用连字符 '-' 开头的文件名或目录名（避免命令行校验工具误判为标准输入或选项参数）: {name!r}"
    if name.endswith((" ", ".")):
        return f"文件名或目录名含尾随空格或尾随句点（同步至 Windows NTFS 会被静默截断）: {name!r}"
    if _WIN_ILLEGAL_CHAR_RE.search(name):
        return f"包含 Windows NTFS 非法字符、路径分隔符或控制字符: {name!r}"
    stem = unicodedata.normalize("NFC", name).split(".", 1)[0].upper()
    if stem in _WIN_RESERVED_STEMS:
        return f"命中 Windows NTFS 保留设备名: {name!r}"
    return None


def _is_junk_filename(name: str) -> bool:
    folded = name.casefold()
    if folded in _JUNK_FILE_NAMES:
        return True
    if folded.endswith(_JUNK_SUFFIXES):
        return True
    if folded.startswith("diag-lock-"):
        return True
    if ".tmp." in folded or folded.endswith(".tmp"):
        return True
    return False


def _first_cr_line(raw: bytes) -> Tuple[Optional[str], int]:
    idx_crlf = raw.find(b"\r\n")
    idx_cr = raw.find(b"\r")
    if idx_cr < 0:
        return None, 0
    line_no = raw[:idx_cr].count(b"\n") + 1
    if idx_crlf == idx_cr:
        return "CRLF", line_no
    return "CR", line_no


def _scan_text_lines_for_leaks(
    text: str,
    rel_path: str,
    violations: List[Dict[str, Any]],
) -> None:
    for line_no, line in enumerate(text.splitlines(), 1):
        for leak_name, leak_re in _PATH_LEAK_PATTERNS:
            if leak_re.search(line):
                violations.append({
                    "rule": "SANDBOX_OR_HOST_PATH_LEAK",
                    "rel_path": rel_path,
                    "line": line_no,
                    "pattern": leak_name,
                    "detail": f"第 {line_no} 行残留沙盒或宿主机私有路径模式 ({leak_name})",
                })
        for tok_name, tok_re in _TOKEN_PATTERNS:
            if tok_re.search(line):
                violations.append({
                    "rule": "PLAINTEXT_TOKEN_LEAK",
                    "rel_path": rel_path,
                    "line": line_no,
                    "pattern": tok_name,
                    "detail": f"第 {line_no} 行疑似包含明文密钥或令牌 ({tok_name})，已脱敏拦截",
                })
        seen_kv_spans: List[Tuple[int, int]] = []
        for kv_re in (_KV_QUOTED_SECRET_RE, _KV_UNQUOTED_ENV_SECRET_RE):
            for m_kv in kv_re.finditer(line):
                span = m_kv.span()
                if any(not (span[1] <= s0 or span[0] >= s1) for s0, s1 in seen_kv_spans):
                    continue
                if not _is_safe_secret_placeholder(m_kv.group(2)):
                    seen_kv_spans.append(span)
                    violations.append({
                        "rule": "PLAINTEXT_TOKEN_LEAK",
                        "rel_path": rel_path,
                        "line": line_no,
                        "pattern": f"kv_secret:{m_kv.group(1)}",
                        "detail": f"第 {line_no} 行疑似包含明文键值凭据赋值 ({m_kv.group(1)})，已脱敏拦截",
                    })


def run_preflight(args: argparse.Namespace) -> Tuple[int, Dict[str, Any]]:
    violations: List[Dict[str, Any]] = []
    raw_batch = str(args.batch_dir or "").strip()
    if not raw_batch or _has_dotdot_segment(raw_batch):
        violations.append({
            "rule": "UNSAFE_OR_LINKED_PATH",
            "rel_path": raw_batch or ".",
            "detail": "batch_dir 参数为空或包含 '..' 父目录跳转段",
        })
        return 2, {"ok": False, "subcommand": "preflight", "violations": violations}

    linked_anc = _check_ancestor_links(Path(raw_batch))
    if linked_anc is not None:
        violations.append({
            "rule": "UNSAFE_OR_LINKED_PATH",
            "rel_path": ".",
            "detail": f"batch_dir 自身或祖先路径包含符号链接或重解析点: {linked_anc}",
        })
        return 2, {"ok": False, "subcommand": "preflight", "violations": violations}

    batch_dir = Path(os.path.abspath(os.path.expanduser(raw_batch))).resolve()
    if not batch_dir.exists() or not batch_dir.is_dir():
        violations.append({
            "rule": "UNSAFE_OR_LINKED_PATH",
            "rel_path": ".",
            "detail": "batch_dir 目录不存在或不是普通目录",
        })
        return 2, {"ok": False, "subcommand": "preflight", "violations": violations}

    batch_name = str(getattr(args, "batch_name", "") or batch_dir.name).strip()
    if not _BATCH_NAME_RE.match(batch_name):
        violations.append({
            "rule": "INVALID_BATCH_NAME",
            "rel_path": ".",
            "detail": f"批次名称 {batch_name!r} 不符合 YYYYMMDD_<任务简称> 命名约束",
        })

    base_commit = str(getattr(args, "base_commit", "") or "").strip()
    if base_commit and not re.fullmatch(r"[0-9a-fA-F]{7,40}", base_commit):
        violations.append({
            "rule": "INVALID_BASE_COMMIT",
            "rel_path": ".",
            "detail": f"base_commit {base_commit!r} 不是合法的 7-40 位十六进制提交哈希",
        })

    manifest_out_path: Optional[Path] = None
    if args.manifest_out:
        raw_manifest = str(args.manifest_out).strip()
        if _has_dotdot_segment(raw_manifest) or _check_ancestor_links(Path(raw_manifest)) is not None:
            violations.append({
                "rule": "UNSAFE_OR_LINKED_PATH",
                "rel_path": raw_manifest,
                "detail": "manifest_out 路径含 '..' 段或位于符号链接之下",
            })
        else:
            manifest_out_path = Path(os.path.abspath(os.path.expanduser(raw_manifest))).resolve()
            if (
                manifest_out_path == batch_dir
                or manifest_out_path.is_relative_to(batch_dir)
                or _is_same_or_subpath_casefold(manifest_out_path, batch_dir)
            ):
                violations.append({
                    "rule": "MANIFEST_INSIDE_BATCH_FORBIDDEN",
                    "rel_path": ".",
                    "detail": "manifest_out 严禁写入待回传批次目录内部，避免污染本机合入工作树",
                })

    discovered_paths: List[Path] = []

    def _on_walk_error(exc: OSError) -> None:
        bad_name = getattr(exc, "filename", None) or "."
        try:
            rel_bad = Path(bad_name).resolve().relative_to(batch_dir).as_posix()
        except (OSError, ValueError):
            rel_bad = str(bad_name)
        violations.append({
            "rule": "UNSAFE_OR_LINKED_PATH",
            "rel_path": rel_bad,
            "detail": f"无法完整枚举批次子目录（拒绝签发不完整清单）: {exc}",
        })

    for cur_root, dirnames, filenames in os.walk(batch_dir, topdown=True, onerror=_on_walk_error, followlinks=False):
        cur_path = Path(cur_root)
        if cur_path == batch_dir:
            rel_dir = "."
        else:
            try:
                cur_resolved = cur_path.resolve()
                if cur_resolved == batch_dir:
                    cur_path = batch_dir
                    rel_dir = "."
                else:
                    rel_dir = cur_resolved.relative_to(batch_dir).as_posix()
                    cur_path = batch_dir / rel_dir
            except (OSError, ValueError) as walk_exc:
                violations.append({
                    "rule": "UNSAFE_OR_LINKED_PATH",
                    "rel_path": str(cur_path),
                    "detail": f"遍历路径越出批次根目录或无法规范化: {walk_exc}",
                })
                continue

        seen_casefold: Dict[str, str] = {}
        for entry_name in list(dirnames) + list(filenames):
            folded = unicodedata.normalize("NFC", entry_name).casefold()
            prev = seen_casefold.get(folded)
            if prev is not None and prev != entry_name:
                violations.append({
                    "rule": "UNSAFE_OR_LINKED_PATH",
                    "rel_path": f"{rel_dir}/{entry_name}" if rel_dir != "." else entry_name,
                    "detail": f"同目录存在 Unicode NFC 大小写折叠冲突名称: {prev!r} 与 {entry_name!r}",
                })
            else:
                seen_casefold[folded] = entry_name

            ntfs_err = _validate_ntfs_entry_name(entry_name)
            if ntfs_err is not None:
                violations.append({
                    "rule": "UNSAFE_OR_LINKED_PATH",
                    "rel_path": f"{rel_dir}/{entry_name}" if rel_dir != "." else entry_name,
                    "detail": ntfs_err,
                })

        kept_dirs: List[str] = []
        for dname in dirnames:
            dpath = cur_path / dname
            drel = f"{rel_dir}/{dname}" if rel_dir != "." else dname
            if is_reparse_or_link(dpath):
                violations.append({
                    "rule": "UNSAFE_OR_LINKED_PATH",
                    "rel_path": drel,
                    "detail": "待回传目录树内禁止包含符号链接或重解析点子目录",
                })
                continue
            if dname.casefold() in _JUNK_DIR_NAMES or dname.casefold().startswith("diag-lock-"):
                violations.append({
                    "rule": "EMPTY_OR_JUNK_ENTRY",
                    "rel_path": drel,
                    "detail": f"待回传目录树内混入缓存或版本库副产物目录: {dname}",
                })
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        if cur_path != batch_dir and not dirnames and not filenames:
            violations.append({
                "rule": "EMPTY_OR_JUNK_ENTRY",
                "rel_path": rel_dir,
                "detail": "存在不含任何普通文件的空子目录",
            })

        for fname in filenames:
            fpath = cur_path / fname
            frel = f"{rel_dir}/{fname}" if rel_dir != "." else fname
            if is_reparse_or_link(fpath):
                violations.append({
                    "rule": "UNSAFE_OR_LINKED_PATH",
                    "rel_path": frel,
                    "detail": "待回传目录树内禁止包含符号链接文件",
                })
                continue
            try:
                st = os.lstat(fpath)
            except OSError as exc:
                violations.append({
                    "rule": "UNSAFE_OR_LINKED_PATH",
                    "rel_path": frel,
                    "detail": f"无法读取文件元数据: {exc}",
                })
                continue
            if not stat.S_ISREG(st.st_mode):
                violations.append({
                    "rule": "UNSAFE_OR_LINKED_PATH",
                    "rel_path": frel,
                    "detail": "仅允许普通文件，禁止包含管道、套接字或设备节点",
                })
                continue
            if st.st_nlink > 1:
                violations.append({
                    "rule": "UNSAFE_OR_LINKED_PATH",
                    "rel_path": frel,
                    "detail": f"检测到多硬链接文件 (st_nlink={st.st_nlink})",
                })
                continue
            cred_err = _is_forbidden_credential_relpath(frel)
            if cred_err is not None:
                violations.append({
                    "rule": "PLAINTEXT_TOKEN_LEAK",
                    "rel_path": frel,
                    "pattern": "forbidden_credential_file",
                    "detail": f"{cred_err}: {frel}",
                })
                continue
            if st.st_size > _MAX_PREFLIGHT_FILE_BYTES:
                violations.append({
                    "rule": "ENCODING_OR_EOL_VIOLATION",
                    "rel_path": frel,
                    "detail": f"单文件体积 {st.st_size} 字节超过单次预检上限 {_MAX_PREFLIGHT_FILE_BYTES} 字节",
                })
                continue
            if _is_junk_filename(fname):
                violations.append({
                    "rule": "EMPTY_OR_JUNK_ENTRY",
                    "rel_path": frel,
                    "detail": f"混入临时或缓存副产物文件: {fname}",
                })
                continue
            discovered_paths.append(fpath)

    if not discovered_paths:
        violations.append({
            "rule": "EMPTY_OR_JUNK_ENTRY",
            "rel_path": ".",
            "detail": "待回传批次内普通文件总数为 0",
        })

    ordered_paths = sorted_posix_paths(discovered_paths, batch_dir)
    file_entries: List[Dict[str, Any]] = []
    sha256_lines: List[str] = []
    total_bytes = 0
    tree_hasher = hashlib.sha256()

    for fpath in ordered_paths:
        rel_path = fpath.relative_to(batch_dir).as_posix()
        for leak_name, leak_re in _PATH_LEAK_PATTERNS:
            if leak_re.search(rel_path):
                violations.append({
                    "rule": "SANDBOX_OR_HOST_PATH_LEAK",
                    "rel_path": rel_path,
                    "line": 0,
                    "pattern": leak_name,
                    "detail": f"相对路径自身包含受禁路径模式 ({leak_name})",
                })
        raw = fpath.read_bytes()
        size_b = len(raw)
        digest = _sha256_hex(raw)
        total_bytes += size_b
        tree_hasher.update(rel_path.encode("utf-8") + b"\x00" + digest.encode("ascii") + b"\n")

        is_binary = b"\x00" in raw
        if is_binary:
            if not args.allow_binary:
                violations.append({
                    "rule": "ENCODING_OR_EOL_VIOLATION",
                    "rel_path": rel_path,
                    "detail": "检测到含 NUL 字节的二进制文件；若确需回传二进制资产请显式传 --allow-binary",
                })
            else:
                # 即使允许二进制，仍对 ASCII 可见片段扫描路径与凭据泄漏
                ascii_projection = raw.decode("latin-1")
                _scan_text_lines_for_leaks(ascii_projection, rel_path, violations)
        else:
            if raw.startswith(b"\xef\xbb\xbf") and fpath.suffix.lower() != ".ps1":
                violations.append({
                    "rule": "ENCODING_OR_EOL_VIOLATION",
                    "rel_path": rel_path,
                    "line": 1,
                    "detail": "检测到 UTF-8 BOM 头 (EF BB BF)，必须保存为无 BOM UTF-8",
                })
            is_win_script = fpath.suffix.lower() in {".ps1", ".cmd", ".bat"}
            if is_win_script:
                # Windows PowerShell 5.1 / CMD 入口脚本允许纯 CRLF 或纯 LF，但严禁裸 CR 或混合换行
                stripped_crlf = raw.replace(b"\r\n", b"")
                if b"\r" in stripped_crlf:
                    violations.append({
                        "rule": "ENCODING_OR_EOL_VIOLATION",
                        "rel_path": rel_path,
                        "line": 1,
                        "detail": "Windows 脚本检测到裸 CR 回车符",
                    })
                elif b"\r\n" in raw and raw.count(b"\r\n") != raw.count(b"\n"):
                    violations.append({
                        "rule": "ENCODING_OR_EOL_VIOLATION",
                        "rel_path": rel_path,
                        "line": 1,
                        "detail": "Windows 脚本检测到 CRLF 与 LF 混合换行，须保持一致",
                    })
            else:
                eol_kind, eol_line = _first_cr_line(raw)
                if eol_kind is not None:
                    violations.append({
                        "rule": "ENCODING_OR_EOL_VIOLATION",
                        "rel_path": rel_path,
                        "line": eol_line,
                        "detail": f"第 {eol_line} 行检测到 {eol_kind} 回车符，必须统一使用 LF 换行",
                    })
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                violations.append({
                    "rule": "ENCODING_OR_EOL_VIOLATION",
                    "rel_path": rel_path,
                    "byte_offset": exc.start,
                    "detail": f"字节偏移 {exc.start} 处非合法 UTF-8 序列",
                })
                text = ""

            if text:
                _scan_text_lines_for_leaks(text, rel_path, violations)

        file_entries.append({
            "rel_path": rel_path,
            "size_bytes": size_b,
            "sha256": digest,
            "is_binary": is_binary,
        })
        sha256_lines.append(f"{digest}  {rel_path}")

    ok = len(violations) == 0
    handoff_rel = f"_gemini_handoff/{batch_name}"
    quoted_handoff = shlex.quote(handoff_rel)
    checksum_block = "\n".join(sha256_lines)
    rel_list_block = "\n".join(entry["rel_path"] for entry in file_entries)
    tag_seed = tree_hasher.hexdigest()[:12] if file_entries else "000000000000"
    used_lines = set(rel_list_block.splitlines()) | set(checksum_block.splitlines())

    def _safe_eof_tag(prefix: str) -> str:
        cand = f"{prefix}_{tag_seed}"
        while cand in used_lines:
            cand += "_X"
        return cand

    eof_list = _safe_eof_tag("EOF_LIST")
    eof_sha = _safe_eof_tag("EOF_SHA")
    eof_files = _safe_eof_tag("EOF_FILES")
    safe_checksum_block = "\n".join(f"{entry['sha256']}  ./{entry['rel_path']}" for entry in file_entries)
    host_merge_commands = (
        [
            (
                f"(set -euo pipefail\n"
                f"cd {quoted_handoff}\n"
                f"actual_list=$(find . -type f | sed 's|^\\./||' | LC_ALL=C sort)\n"
                f"expected_list=$(cat <<'{eof_list}'\n{rel_list_block}\n{eof_list}\n)\n"
                f"test \"$actual_list\" = \"$expected_list\"\n"
                f"sha256sum -c <<'{eof_sha}'\n{safe_checksum_block}\n{eof_sha}\n"
                f"while IFS= read -r rel; do d=$(dirname -- \"$rel\"); cur=\"../..\"; IFS=/ read -ra _segs <<< \"$d\"; for _s in \"${{_segs[@]}}\"; do [ -z \"$_s\" ] || [ \"$_s\" = \".\" ] && continue; cur=\"$cur/$_s\"; test ! -L \"$cur\"; done; test ! -L \"../../$rel\"; test ! -d \"../../$rel\"; mkdir -p -- \"../../$d\"; cp -f -- \"$rel\" \"../../$rel\"; done <<'{eof_files}'\n{rel_list_block}\n{eof_files}\n)"
            ),
            "git status --short && git diff  # 推荐优先使用上游 install.py --verify-handoff / --apply-handoff 校验合入",
        ]
        if ok
        else []
    )

    result: Dict[str, Any] = {
        "ok": ok,
        "subcommand": "preflight",
        "generated_at_utc": _utc_now_iso(),
        "batch_name": batch_name,
        "batch_dir": str(batch_dir),
        "base_commit": base_commit or None,
        "file_count": len(file_entries),
        "total_bytes": total_bytes,
        "batch_tree_sha256": tree_hasher.hexdigest() if file_entries else "",
        "violations": violations,
        "files": file_entries,
        "sha256sums_lines": sha256_lines,
        "host_merge_shell": "WSL2 / Linux / Git Bash",
        "host_merge_commands": host_merge_commands,
    }

    if ok and manifest_out_path is not None:
        manifest_payload = {**result, "batch_dir": handoff_rel}
        manifest_out_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_out_path.write_text(
            json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    return (0 if ok else 2), result


def _scan_planner_task(workspace: Path, warnings: List[str]) -> Dict[str, Any]:
    task_rel = "/".join(("artifacts", "planner", "task.md"))
    task_path = workspace / task_rel
    if not os.path.lexists(task_path):
        return {
            "exists": False,
            "rel_path": task_rel,
            "completed_count": 0,
            "in_progress_items": [],
            "pending_items": [],
        }
    if is_reparse_or_link(task_path) or not task_path.is_file():
        warnings.append(f"跳过非常规文件或符号链接: {task_rel}")
        return {
            "exists": False,
            "rel_path": task_rel,
            "completed_count": 0,
            "in_progress_items": [],
            "pending_items": [],
        }
    raw = task_path.read_bytes()
    st = task_path.stat()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        warnings.append(f"{task_rel} 非合法 UTF-8 编码，已跳过解析")
        return {
            "exists": True,
            "rel_path": task_rel,
            "sha256": _sha256_hex(raw),
            "mtime_utc": _mtime_utc_iso(st.st_mtime),
            "completed_count": 0,
            "in_progress_items": [],
            "pending_items": [],
        }

    current_section = ""
    completed_count = 0
    in_progress: List[Dict[str, Any]] = []
    pending: List[Dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        m_head = _HEADING_RE.match(line)
        if m_head:
            current_section = m_head.group(2).strip()
            continue
        m_box = _TASK_CHECKBOX_RE.match(line)
        if not m_box:
            continue
        indent_spaces = len(m_box.group(1).expandtabs(2))
        mark = m_box.group(2)
        item_text = m_box.group(3).strip()
        if mark in ("x", "X"):
            completed_count += 1
        elif mark == "/":
            in_progress.append({
                "line": line_no,
                "indent": indent_spaces,
                "section": current_section,
                "text": item_text,
            })
        elif mark == " ":
            pending.append({
                "line": line_no,
                "indent": indent_spaces,
                "section": current_section,
                "text": item_text,
            })

    return {
        "exists": True,
        "rel_path": task_rel,
        "sha256": _sha256_hex(raw),
        "mtime_utc": _mtime_utc_iso(st.st_mtime),
        "completed_count": completed_count,
        "in_progress_items": in_progress,
        "pending_items": pending,
    }


def _infer_next_stage(profile: str, current_state: str, recorded_stages: Sequence[str]) -> Optional[str]:
    if current_state.startswith(("HALT_", "HOLD_", "STRUCTURE_PASSED", "VERIFIED_", "PASSED_ALL_GATES")) or current_state in (
        "REBASED",
        "DOWNGRADED_NEW_CLAIM",
        "DECLARED_UNDETERMINED",
    ):
        return None
    seq = _STAGE_SEQUENCE.get(profile)
    if not seq:
        return None
    done = set(recorded_stages)
    for stg in seq:
        if stg not in done:
            return stg
    return None


def _scan_axiom_cases(workspace: Path, max_files: int, warnings: List[str]) -> List[Dict[str, Any]]:
    cases: List[Tuple[str, Dict[str, Any]]] = []
    json_scanned = 0
    max_bytes = 8 * 1024 * 1024

    for cur_root, dirnames, filenames in os.walk(workspace, topdown=True, followlinks=False):
        cur_path = Path(cur_root)
        kept_dirs: List[str] = []
        for dname in dirnames:
            dpath = cur_path / dname
            if is_reparse_or_link(dpath):
                continue
            if dname in _RESUME_SKIP_DIRS:
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in filenames:
            if not fname.endswith(".json"):
                continue
            if json_scanned >= max_files:
                warnings.append(f"JSON 扫描数量达到上限 {max_files}，后续文件已略过")
                return [item for _, item in sorted(cases, key=lambda pair: pair[0].encode("utf-8"))]
            fpath = cur_path / fname
            if is_reparse_or_link(fpath):
                continue
            try:
                st = os.lstat(fpath)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
                continue
            json_scanned += 1
            rel_path = fpath.relative_to(workspace).as_posix()
            try:
                doc = json.loads(fpath.read_bytes().decode("utf-8"))
            except Exception:
                continue
            if not isinstance(doc, dict) or not _AXIOM_REQUIRED_KEYS.issubset(doc.keys()):
                continue
            if "packet_version" in doc:
                continue

            root_claim = str(doc.get("root_claim") or "")
            recorded_root_hash = str(doc.get(("root_claim_" + "sha256")) or "")
            root_hash_valid = bool(recorded_root_hash) and (_sha256_hex(root_claim.encode("utf-8")) == recorded_root_hash)

            raw_records = doc.get(("stage_" + "records"))
            stage_summaries: List[Dict[str, Any]] = []
            stage_names: List[str] = []
            if isinstance(raw_records, list):
                for rec in raw_records:
                    if isinstance(rec, dict) and isinstance(rec.get("stage"), str):
                        stg_name = rec["stage"]
                        f_status = rec.get("freshness_status", "RECORDED")
                        v_norm = str(rec.get("verdict") or "PASS").strip().upper()
                        if v_norm in ("PASS", "PASSED") and str(f_status).strip().upper() != "STALE_INVALIDATED":
                            stage_names.append(stg_name)
                        stage_summaries.append({
                            "stage": stg_name,
                            "verdict": rec.get("verdict"),
                            "freshness_status": f_status,
                        })
            elif isinstance(raw_records, dict):
                for stg_name, rec in raw_records.items():
                    if isinstance(rec, dict):
                        f_status = rec.get("freshness_status", "RECORDED")
                        v_norm = str(rec.get("verdict") or "PASS").strip().upper()
                        if v_norm in ("PASS", "PASSED") and str(f_status).strip().upper() != "STALE_INVALIDATED":
                            stage_names.append(str(stg_name))
                        stage_summaries.append({
                            "stage": str(stg_name),
                            "verdict": rec.get("verdict"),
                            "freshness_status": f_status,
                        })

            profile_str = str(doc.get("profile") or "")
            cur_state = str(doc.get("current_state") or "")
            cases.append((
                rel_path,
                {
                    "rel_path": rel_path,
                    ("schema_" + "version"): doc.get(("schema_" + "version")),
                    "profile": profile_str,
                    "subject": doc.get("subject"),
                    "updated_at": doc.get("updated_at"),
                    "current_state": cur_state,
                    "next_stage": _infer_next_stage(profile_str, cur_state, stage_names),
                    ("verification_" + "level"): doc.get(("verification_" + "level")),
                    ("t_assertion_" + "level"): doc.get(("t_assertion_" + "level")),
                    ("original_claim_" + "status"): doc.get(("original_claim_" + "status")),
                    ("effective_claim_" + "status"): doc.get(("effective_claim_" + "status")),
                    "root_conflict_stage": doc.get("root_conflict_stage"),
                    "first_conflict_stage": doc.get("first_conflict_stage"),
                    "has_pending_child_tx": bool(doc.get("pending_child_tx")),
                    "root_claim_hash_valid": root_hash_valid,
                    "recorded_stages": stage_summaries,
                },
            ))

    return [item for _, item in sorted(cases, key=lambda pair: pair[0].encode("utf-8"))]


def _scan_downloads(workspace: Path, downloads_rel: str, max_files: int, warnings: List[str]) -> Dict[str, Any]:
    if _has_dotdot_segment(downloads_rel) or Path(downloads_rel).is_absolute() or ":" in downloads_rel:
        warnings.append(f"downloads_dir 参数必须为工作区内不含 '..' 的相对路径，已跳过: {downloads_rel}")
        return {
            "exists": False,
            "dir_rel_path": downloads_rel,
            "file_count": 0,
            "total_bytes": 0,
            "truncated": False,
            "files": [],
        }
    dl_raw = workspace / downloads_rel
    if not os.path.lexists(dl_raw) or is_reparse_or_link(dl_raw) or not dl_raw.is_dir():
        return {
            "exists": False,
            "dir_rel_path": downloads_rel.replace("\\", "/"),
            "file_count": 0,
            "total_bytes": 0,
            "truncated": False,
            "files": [],
        }
    dl_path = dl_raw.resolve()
    if not dl_path.is_relative_to(workspace):
        warnings.append(f"downloads_dir 解析后越出工作区，已跳过: {downloads_rel}")
        return {
            "exists": False,
            "dir_rel_path": downloads_rel.replace("\\", "/"),
            "file_count": 0,
            "total_bytes": 0,
            "truncated": False,
            "files": [],
        }

    found_paths: List[Path] = []
    truncated = False
    for cur_root, dirnames, filenames in os.walk(dl_path, topdown=True, followlinks=False):
        cur_p = Path(cur_root)
        dirnames[:] = [d for d in dirnames if not is_reparse_or_link(cur_p / d)]
        for fname in filenames:
            fpath = cur_p / fname
            if is_reparse_or_link(fpath):
                try:
                    rel_skip = fpath.resolve().relative_to(workspace).as_posix()
                except (OSError, ValueError):
                    rel_skip = fpath.name
                warnings.append(f"downloads 内跳过符号链接: {rel_skip}")
                continue
            try:
                st = os.lstat(fpath)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if len(found_paths) >= max_files:
                truncated = True
                break
            found_paths.append(fpath)
        if truncated:
            break

    files_out: List[Dict[str, Any]] = []
    total_bytes = 0
    for fp in sorted_posix_paths(found_paths, workspace):
        rel_p = fp.relative_to(workspace).as_posix()
        digest, size_b = _sha256_file_streaming(fp)
        st = fp.stat()
        total_bytes += size_b
        files_out.append({
            "rel_path": rel_p,
            "size_bytes": size_b,
            "sha256": digest,
            "mtime_utc": _mtime_utc_iso(st.st_mtime),
        })

    return {
        "exists": True,
        "dir_rel_path": dl_path.relative_to(workspace).as_posix(),
        "file_count": len(files_out),
        "total_bytes": total_bytes,
        "truncated": truncated,
        "files": files_out,
    }


def _scan_staging_batches(workspace: Path) -> List[str]:
    batches: List[str] = []
    candidates = [
        workspace / "_gemini_handoff",
        workspace / "handoff_staging",
        workspace / "/".join(("artifacts", "file_generation", "ttl=63d", "intermediate", "handoff_staging")),
    ]
    for base in candidates:
        if not os.path.lexists(base) or is_reparse_or_link(base) or not base.is_dir():
            continue
        for child in base.iterdir():
            if not is_reparse_or_link(child) and child.is_dir():
                batches.append(child.relative_to(workspace).as_posix())
    return _sort_posix_strings(batches)


def run_resume_check(args: argparse.Namespace) -> Tuple[int, Dict[str, Any]]:
    raw_ws = str(args.workspace or ".").strip()
    if not raw_ws or _has_dotdot_segment(raw_ws) or _check_ancestor_links(Path(raw_ws)) is not None:
        return 2, {
            "ok": False,
            "subcommand": "resume-check",
            "error": f"workspace 路径非法、含 '..' 段或处于符号链接之下: {raw_ws!r}",
        }
    ws = Path(os.path.abspath(os.path.expanduser(raw_ws))).resolve()
    if not ws.exists() or not ws.is_dir():
        return 2, {
            "ok": False,
            "subcommand": "resume-check",
            "error": f"workspace 目录不存在: {raw_ws!r}",
        }

    max_files = max(1, int(args.max_files))
    warnings: List[str] = []
    planner = _scan_planner_task(ws, warnings)
    axiom_cases = _scan_axiom_cases(ws, max_files=max_files, warnings=warnings)
    downloads = _scan_downloads(ws, str(args.downloads_dir or "downloads"), max_files=max_files, warnings=warnings)
    staged_batches = _scan_staging_batches(ws)

    return 0, {
        "ok": True,
        "subcommand": "resume-check",
        ("schema_" + "version"): 1,
        "generated_at_utc": _utc_now_iso(),
        "workspace_root": str(ws),
        "planner_task": planner,
        "axiom_cases": axiom_cases,
        "downloads_summary": downloads,
        "staged_handoff_batches": staged_batches,
        "host_action_reminders": [
            "若压缩前曾派发 invoke_subagent，须先调用 conversations:list(only_return_subagents=true) 核实全部子代理终态。",
            "云端摘要续接不含逐字原话回灌钩子，涉及精确公式、容差或路径参数时须直接回读 downloads/ 或云盘原文件。",
        ],
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cloud_handoff_guard.py",
        description="Gemini 云端沙盒 _gemini_handoff 出站预检与长会话压缩续接只读盘点工具",
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_pre = sub.add_parser("preflight", help="上传 _gemini_handoff/<批次>/ 前执行确定性字节与路径安全预检", allow_abbrev=False)
    p_pre.add_argument("--batch-dir", required=True, help="沙盒内待回传批次目录路径")
    p_pre.add_argument("--batch-name", default="", help="显式指定 YYYYMMDD_<任务简称> 批次名（缺省取目录末级名）")
    p_pre.add_argument("--allow-binary", action="store_true", help="显式允许回传含 NUL 字节的二进制资产并计入哈希清单")
    p_pre.add_argument("--manifest-out", default="", help="将预检 JSON 清单另存至批次目录外侧的指定路径")
    p_pre.add_argument("--base-commit", default="", help="记录该交接批次对应的上游 Git 基准提交哈希")

    p_res = sub.add_parser("resume-check", help="压缩续接或阶段切换时只读盘点沙盒工作区状态", allow_abbrev=False)
    p_res.add_argument("--workspace", default=".", help="沙盒工作区根目录（默认当前目录）")
    p_res.add_argument("--downloads-dir", default="downloads", help="相对工作区的已下载文件目录名（默认 downloads）")
    p_res.add_argument("--max-files", type=int, default=500, help="单类文件最大扫描上限（默认 500）")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        return 0 if code == 0 else 1

    if args.subcommand == "preflight":
        rc, payload = run_preflight(args)
    else:
        rc, payload = run_resume_check(args)

    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

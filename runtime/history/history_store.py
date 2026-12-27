# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""私人历史库的本地暂存、逐设备清单、可读副本与全文检索。"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import contextlib
import datetime as dt
import errno
import fnmatch
import hashlib
from itertools import islice
import json
import ntpath
import os
import posixpath
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import threading
import time
import weakref
from pathlib import Path
from typing import Iterator, NamedTuple

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]


LIBRARY = "科研工作历史"
MARKER = "library.json"
MAX_DOCUMENT = 64 * 1024 * 1024
MAX_PENDING_PACKET = MAX_DOCUMENT * 2 + 1024 * 1024
ANTIGRAVITY_PRODUCTS = ("antigravity", "antigravity-ide", "antigravity-cli")
_HEX = re.compile(r"[0-9a-f]{24}")
_MASK = "[REDACTED]"
PRIVATE_KEY_RE = re.compile(
    r"(?i)-----BEGIN ([A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?)-----"
    r"(?:[^-BbEe]++|-(?!-{2,}\s*(?:BEGIN|END)\s+[A-Z0-9 _-]*PRIVATE KEY)"
    r"|b(?!egin\s+[A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?\s*-{3,})"
    r"|e(?!nd\s+[A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?\s*-{3,}))*?"
    r"-----END \1-----"
)
_PRIVATE_KEY_MARKER_RE = re.compile(
    r"(?i)-{3,}\s*(?:BEGIN|END)\s+[A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?(?:\s*-{3,})?|PRIVATE KEY(?: BLOCK)?\s*-{3,}"
)
_AUTH_BEARER_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])((?:Authorization[ \t]*:[ \t]*)?(?:Bearer|Basic)[ \t]+)"
    r"[A-Za-z0-9._~+/-]{6,}=*(?![A-Za-z0-9_-])"
)
_TOKEN_SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"(?i:(?:sk-proj-|sk-ant-|sk-)[A-Za-z0-9_-]{8,})"
    r"|(?i:(?:gh[pousr]_|github_pat_|glpat-|hf_|xox[baprs]-)[A-Za-z0-9_-]{8,})"
    r"|(?i:ya29\.[A-Za-z0-9._-]{12,})"
    r"|eyJ[A-Za-z0-9_-]{6,}\.eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}=*"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r")(?![A-Za-z0-9_-])"
)
_CLI_FLAG_SECRET_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])(?:"
    r"""sshpass[ \t]+-p[ \t]*(?:"[^"\r\n]*"|'[^'\r\n]*'|[!-~]+)"""
    r"""|--(?:password|passwd|api[_-]?key|secret|token)(?:[ \t]+|=)(?:"[^"\r\n]*"|'[^'\r\n]*'|[!-~]+)"""
    r"""|send(?:[ \t]+--)?[ \t]+(?:"[^"\r\n]*\\r"|'[^'\r\n]*\\r')"""
    r")"
)
_ENV_KV_SECRET_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_.-])"
    r"(['\"]?(?:[A-Za-z0-9_.-]{0,96}?[_.-])?"
    r"(?:api[_-]?key|access[_-]?key(?:[_-]?id)?|secret(?:[_-]?access[_-]?key|[_-]?key)?|"
    r"private[_-]?key|client[_-]?secret|passwd|password|credential|auth[_-]?header|"
    r"auth[_-]?token|access[_-]?token|refresh[_-]?token|session[_-]?id|conversation[_-]?id|"
    r"thread[_-]?id|token|secret)['\"]?[ \t]*[:=][ \t]*)"
    r"(?!\[REDACTED\])"
    r"""(?:"[^"\r\n]*"|'[^'\r\n]*'|[A-Za-z0-9._~+/=-]{4,})"""
    r"(?![A-Za-z0-9_.-])"
)
_LABEL = re.compile(r"[\w][\w .-]{0,59}")
_UUID = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![A-Za-z0-9_-])"
)
_HOME_PREP_STOP = r"(?:in|at|on|to|for|with|from|and|or|of|by|as|is|into|under|vs)"
_HOME_SEG = r"""[^\\/\s`"')\]}>,;]+"""
_HOME_TAIL_ASCII_SEG = r"""[A-Za-z0-9._'-]+"""
_HOME = re.compile(
    rf"(?i)(?:"
    rf"[a-z]:\\+users\\+(?:{_HOME_SEG}(?: (?!{_HOME_PREP_STOP}\b)[a-z\u00c0-\u024f0-9._'-]+){{0,4}}(?=\\)|{_HOME_TAIL_ASCII_SEG})"
    rf"|(?:[a-z]:/+users/+|/mnt/[a-z]/users/|/Users/)(?:{_HOME_SEG}(?: (?!{_HOME_PREP_STOP}\b)[a-z\u00c0-\u024f0-9._'-]+){{0,4}}(?=/)|{_HOME_TAIL_ASCII_SEG})"
    rf"|/home/(?:{_HOME_SEG}(?=/)|{_HOME_TAIL_ASCII_SEG})"
    rf"|[\\/]{{2,4}}wsl(?:\.localhost|\$)[\\/]{{1,2}}{_HOME_SEG}[\\/]{{1,2}}home[\\/]{{1,2}}(?:{_HOME_SEG}(?=[\\/])|{_HOME_TAIL_ASCII_SEG})"
    rf")"
)
_LOCATION = re.compile(
    r"(?i)(?<![0-9.])(?:(?:10|127)(?:\.\d{1,3}){3}"
    r"|(?:192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))(?:\.\d{1,3}){2})(?![0-9.])"
    r"|(?<![0-9a-f:])(?:f[cd][0-9a-f]{2}|fe[89ab][0-9a-f]):[0-9a-f:]+(?![0-9a-f:])"
    r"|(?<![0-9a-f:-])[0-9a-f]{2}([:-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}(?![0-9a-f:-])"
)
# 链接采用 ASCII 环视与可打印 ASCII 主体，防止吞并紧随其后的中日韩正文字符。
_LINK = re.compile(
    r"""(?i)(?<![A-Za-z0-9_.+-])[a-z][a-z0-9+.-]*://[^\s<>()\[\]"'`\u0080-\uffff]+(?:\([^\s()<>"'`\u0080-\uffff]*\)[^\s<>()\[\]"'`\u0080-\uffff]*)*"""
)
_SENSITIVE_FRAGMENT_RE = re.compile(
    r"(?i)#.*(?:token|secret|key|password|passwd|auth|code|state|session|credential|signature|sig|jwt)\s*="
)
_CASE_INSENSITIVE_POSIX_RE = re.compile(r"^(?:/mnt/[a-zA-Z](?:/|$)|//wsl(?:\.localhost|\$)/)", re.I)
_EMAIL = re.compile(
    r"(?i)(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,100}@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,24}"
    r"(?![A-Za-z0-9_-])"
)
_FIELD = re.compile(r"(?i)key|token|secret|password|auth|credential|private|bearer|pass|hash|(?:session|thread|conversation)[_-]?id")


def stream_bounded_lines(
    stream,
    issues: list[str],
    *,
    max_line_bytes: int | None = None,
    max_total_bytes: int | None = None,
):
    """按 LF 有界流式读取字节行；超长单行跳过至行尾并登记 oversize_record，超总上限登记 oversize_session。"""
    line_limit = core.CODEX_META_MAX_LINE_BYTES if max_line_bytes is None else max_line_bytes
    total = 0
    while True:
        line = stream.readline(line_limit + 1)
        if not line:
            return
        total += len(line)
        if max_total_bytes is not None and total > max_total_bytes:
            issues.append("oversize_session")
            return
        if len(line) > line_limit:
            issues.append("oversize_record")
            while line and not line.endswith(b"\n"):
                line = stream.readline(line_limit + 1)
                total += len(line)
                if max_total_bytes is not None and total > max_total_bytes:
                    issues.append("oversize_session")
                    return
            continue
        yield line


def lexical_path_key(raw: str | Path) -> str:
    """生成用于路径排除与项目标识比较的规范词法键（在 Windows 与 WSL 跨盘路径上大小写不敏感）。"""
    val = core.strip_win_extended_drive(Path(raw)) if os.name == "nt" else raw
    text = os.path.normpath(str(val)).replace("\\", "/")
    if os.name == "nt" or _CASE_INSENSITIVE_POSIX_RE.match(text):
        return text.casefold()
    return text


def path_is_relative_to(path: str | Path, base: str | Path) -> bool:
    """词法判断 path 是否位于 base 目录之内，在 Windows 与 WSL /mnt/<drive> 挂载路径上大小写不敏感。"""
    p_str = lexical_path_key(path)
    b_str = lexical_path_key(base)
    if p_str == b_str:
        return True
    p_norm = p_str.rstrip("/")
    b_norm = b_str.rstrip("/")
    if not b_norm:
        return p_str.startswith("/")
    return p_norm == b_norm or p_norm.startswith(b_norm + "/")


def _redact_link(match: re.Match[str]) -> str:
    url = match.group(0)
    if "@" in url or "?" in url or _SENSITIVE_FRAGMENT_RE.search(url):
        return _MASK
    return url


def redact(text: str, identifiers=()) -> str:
    """只导出可见文本。采用 ASCII 字符类环视精准脱敏中日韩毗邻凭据，未闭合私钥块拒绝放行。"""
    text = PRIVATE_KEY_RE.sub(_MASK, text)
    if _PRIVATE_KEY_MARKER_RE.search(text) or "\x00" in text:
        raise ValueError("unsafe_text")
    text.encode("utf8")
    text = _LINK.sub(_redact_link, text)
    text = _AUTH_BEARER_RE.sub(rf"\1{_MASK}", text)
    text = _TOKEN_SECRET_RE.sub(_MASK, text)
    text = _CLI_FLAG_SECRET_RE.sub(_MASK, text)
    text = _ENV_KV_SECRET_RE.sub(rf"\1{_MASK}", text)
    for pattern in (_HOME, _LOCATION, _EMAIL, _UUID):
        text = pattern.sub(_MASK, text)
    ids = [v for v in dict.fromkeys(identifiers) if isinstance(v, str) and v and v in text]
    if ids:
        joined = "|".join(re.escape(v) for v in sorted(ids, key=len, reverse=True))
        text = re.sub(rf"(?<![A-Za-z0-9_-])(?:{joined})(?![A-Za-z0-9_-])", _MASK, text)
    return text


_STOP_ID_LENGTH = 256
_STOP_ID_COUNT = 8
STOP_CWD_LIMIT = 8192
AGY_BRAIN_PLAN_FILES = ("implementation_plan.md", "task.md", "walkthrough.md")
_AGY_TRANSCRIPTS = ("transcript.jsonl", "transcript_full.jsonl")


def stop_mask_key(path):
    p = core.strip_win_extended_drive(Path(path))
    # 与 Codex 无头回退身份一致，归档移动不应解除遮蔽。
    source = p.name if p.name.startswith("rollout-") else str(p.absolute())
    return digest(os.path.normcase(source))


def stop_directories(path: Path, cfg: dict) -> tuple[str, ...]:
    """仅用原件路径核对 Stop 登记，原件移走后仍能复查同一会话的转录与规划附件。"""
    saved = cfg.get("_stop_cwds")
    if not saved:
        return ()
    paths = [path]
    name = path.name.casefold()
    if name in _AGY_TRANSCRIPTS and ".system_generated" in path.parts:
        paths.extend(path.with_name(n) for n in _AGY_TRANSCRIPTS if n != name)
    elif name in AGY_BRAIN_PLAN_FILES and path.parent.parent.name.casefold() == "brain":
        generated = path.parent / ".system_generated"
        paths.extend(folder / n for folder in (generated / "logs", generated) for n in _AGY_TRANSCRIPTS)
    return tuple(dict.fromkeys(cwd for p in paths if (cwd := saved.get(stop_mask_key(p)))))


def _mask_checksum(entries):
    return fingerprint(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("ascii"))


def load_stop_masks(path):
    target = safe_path(path)
    if not os.path.lexists(core.win_fs_path(target)):
        return {}
    payload = read_json(target)
    entries = payload.get("entries")
    if (payload.get("schema") != 1 or not isinstance(entries, dict)
            or payload.get("sha256") != _mask_checksum(entries)):
        raise ValueError("invalid_stop_masks")
    return entries


def mask_stop_ids(text, path, cfg, identifier=""):
    """无头转录的事件标识可能仅在 Stop 中出现。按来源保存单向摘要，不把标识当成会话身份。"""
    masks = cfg.setdefault("_stop_masks", {})
    if not masks and not identifier:
        return text
    key = stop_mask_key(path)
    entries = masks.get(key, {})
    if not isinstance(entries, dict) or len(entries) > _STOP_ID_COUNT or (key in masks and not entries):
        raise ValueError("invalid_stop_masks")
    salt = key.encode("ascii") + b"\0"
    if identifier and not _UUID.fullmatch(identifier):
        proof = fingerprint(salt + identifier.encode("utf8"))
        # 宽度的正号表示单一词元，负号表示含标点。超限为永久拒绝标记，不能仅跳过本轮。
        n = len(identifier)
        width = n if re.fullmatch(r"[A-Za-z0-9_-]+", identifier) else -n
        if proof not in entries:
            if n > _STOP_ID_LENGTH or len(entries) >= _STOP_ID_COUNT:
                entries = {proof: 0}
            else:
                entries[proof] = width
            masks[key] = entries
            # 先持久化脱敏依据，再允许正文进入队列。补扫和回填不改写依据。
            if cfg.get("_mask_path"):
                save(cfg["_mask_path"], {"schema": 1, "entries": masks, "sha256": _mask_checksum(masks)})
        elif entries[proof] != width:
            raise ValueError("invalid_stop_masks")
    if not entries:
        return text
    if not all(re.fullmatch(r"[0-9a-f]{64}", h) and type(n) is int and 0 < abs(n) <= _STOP_ID_LENGTH
               for h, n in entries.items()):
        raise ValueError("invalid_stop_masks")
    # 与 redact 的 ASCII 环视边界一致。只对本次来源用过的长度计算摘要，同长度的多个标识共用一次扫描。
    found = set()
    widths = set(entries.values())
    if any(n > 0 for n in widths):
        for match in re.finditer(r"[A-Za-z0-9_-]+", text):
            if match.end() - match.start() in widths:
                value = match[0]
                if value not in found and fingerprint(salt + value.encode("utf8")) in entries:
                    found.add(value)
    for width in (-n for n in widths if n < 0):
        for match in re.finditer(rf"(?<![A-Za-z0-9_-])(?=(.{{{width}}})(?![A-Za-z0-9_-]))", text, re.DOTALL):
            value = match[1]
            if value not in found and fingerprint(salt + value.encode("utf8")) in entries:
                found.add(value)
    return redact(text, sorted(found, key=len, reverse=True)) if found else text


def _stop_cwds_checksum(entries: dict[str, str], excluded_evicted: bool = False) -> str:
    if excluded_evicted:
        return fingerprint(
            json.dumps(
                {"entries": entries, "excluded_evicted": True},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii")
        )
    return _mask_checksum(entries)


def load_stop_cwds_state(path) -> tuple[dict[str, str], bool]:
    target = safe_path(path)
    if not os.path.lexists(core.win_fs_path(target)):
        return {}, False
    # 这张表同时提供目录排除依据，损坏时按空表补扫可能泄露原已排除的会话。
    payload = read_json(target)
    entries = payload.get("entries")
    raw_evicted = payload.get("excluded_evicted", False)
    if (
        payload.get("schema") != 1
        or type(raw_evicted) is not bool
        or not isinstance(entries, dict)
        or not all(_HEX.fullmatch(k) and isinstance(v, str) and "\x00" not in v
                   and Path(v).is_absolute() for k, v in entries.items())
        or payload.get("sha256") != _stop_cwds_checksum(entries, raw_evicted)
    ):
        raise ValueError("invalid_stop_cwds")
    return entries, raw_evicted


def load_stop_cwds(path) -> dict[str, str]:
    return load_stop_cwds_state(path)[0]


_GLOB_MAGIC_RE = re.compile(r"[*?[]")
_GLOB_RE_CACHE: dict[str, re.Pattern[str]] = {}


def has_glob_magic(pattern: str) -> bool:
    return bool(isinstance(pattern, str) and _GLOB_MAGIC_RE.search(pattern))


def normalize_exclude_rule(raw: str | Path) -> str:
    s = str(raw).strip()
    if not s or "\x00" in s:
        raise ValueError("invalid_exclude_rule")
    if has_glob_magic(s):
        if s.startswith("\\\\?\\") and len(s) >= 6 and s[4].isalpha() and s[5] == ":":
            s = s[4:]
        if s == "~" or s.startswith(("~/", "~\\")):
            s = os.path.expanduser(s)
        return s.replace("\\", "/")
    return str(policy_path(s))


def effective_exclusions(cfg: dict | None) -> tuple[str, ...]:
    if not isinstance(cfg, dict):
        return ()
    combined: list[str] = []
    for key in ("exclude", "exclude_globs"):
        vals = cfg.get(key)
        if isinstance(vals, (list, tuple, set, frozenset)):
            for item in vals:
                if isinstance(item, str) and item.strip():
                    combined.append(item.strip())
    return tuple(dict.fromkeys(combined))


def _canonical_glob_target(raw_path: str | Path) -> tuple[str, str]:
    s = str(core.strip_win_extended_drive(Path(raw_path)) if os.name == "nt" else raw_path).strip()
    s = s.replace("\\", "/")
    if re.match(r"^[A-Za-z]:(?:/|$)", s):
        drv = s[0].lower()
        rest = posixpath.normpath("/" + s[2:].lstrip("/")).lstrip("/")
        canon = f"/__drv__/{drv}" + (f"/{rest.casefold()}" if rest else "")
        return canon, f"{drv}:/{rest.casefold()}".rstrip("/") or f"{drv}:"
    if _CASE_INSENSITIVE_POSIX_RE.match(s) and s.lower().startswith("/mnt/"):
        parts = [p for p in posixpath.normpath(s).split("/") if p]
        if len(parts) >= 2 and len(parts[1]) == 1 and parts[1].isalpha():
            drv = parts[1].lower()
            rest = "/".join(p.casefold() for p in parts[2:])
            canon = f"/__drv__/{drv}" + (f"/{rest}" if rest else "")
            return canon, f"{drv}:/{rest}".rstrip("/") or f"{drv}:"
    norm = posixpath.normpath(s)
    if os.name == "nt":
        norm = norm.casefold()
    return norm, norm


def _compile_exclude_glob(pattern: str) -> re.Pattern[str]:
    cached = _GLOB_RE_CACHE.get(pattern)
    if cached is not None:
        return cached
    norm_pat = pattern.strip().replace("\\", "/")
    case_fold = True
    if re.match(r"^[A-Za-z]:(?:/|$)", norm_pat):
        drv = norm_pat[0].lower()
        tail = norm_pat[2:].lstrip("/")
        norm_pat = f"/__drv__/{drv}" + (f"/{tail}" if tail else "")
    elif norm_pat.lower().startswith("/mnt/") and len(norm_pat) >= 6 and norm_pat[5].isalpha() and (len(norm_pat) == 6 or norm_pat[6] == "/"):
        drv = norm_pat[5].lower()
        tail = norm_pat[6:].lstrip("/")
        norm_pat = f"/__drv__/{drv}" + (f"/{tail}" if tail else "")
    elif os.name != "nt" and not norm_pat.startswith("**"):
        case_fold = False

    anchored = norm_pat.startswith("/")
    raw_segs = [seg for seg in norm_pat.split("/") if seg and seg != "."]
    segs: list[str] = []
    for seg in raw_segs:
        if seg == "**" and segs and segs[-1] == "**":
            continue
        segs.append(seg)

    def _seg_regex(seg: str) -> str:
        inner = fnmatch.translate(seg)
        if inner.endswith(r"\Z"):
            inner = inner[:-2]
        elif inner.endswith("$"):
            inner = inner[:-1]
        if inner.startswith("(?s:") and inner.endswith(")"):
            inner = inner[4:-1]
        return inner.replace(".*", "[^/]*").replace(".", "[^/]") if seg in ("*", "?") else re.sub(r"\.\*", "[^/]*", inner)

    if not segs or segs == ["**"]:
        expr = r"^.*$"
    else:
        idx = 0
        leading_any = False
        trailing_any = False
        if segs[0] == "**":
            leading_any = True
            idx = 1
        end = len(segs)
        if end > idx and segs[end - 1] == "**":
            trailing_any = True
            end -= 1
        core_segs = segs[idx:end]
        if not core_segs:
            expr = r"^.*$"
        else:
            pieces: list[str] = []
            for pos, seg in enumerate(core_segs):
                if seg == "**":
                    pieces.append("(?:.+/)?")
                else:
                    s_re = _seg_regex(seg)
                    if pos > 0 and core_segs[pos - 1] != "**":
                        pieces.append("/" + s_re)
                    else:
                        pieces.append(s_re)
            body = "".join(pieces)
            prefix = r"(?:^|.*/)" if leading_any else (r"^/" if anchored else r"(?:^|.*/)")
            suffix = r"(?:/.*)?$" if trailing_any else r"(?:/.*)?$"
            expr = prefix + body + suffix
    compiled = re.compile(expr, re.I if case_fold else 0)
    if len(_GLOB_RE_CACHE) < 512:
        _GLOB_RE_CACHE[pattern] = compiled
    return compiled


def is_excluded_path(target_path: str | Path, exclusions) -> bool:
    if not exclusions or not target_path:
        return False
    s = str(target_path).strip()
    if not s or "\x00" in s:
        return False
    canon, alt = _canonical_glob_target(s)
    for blocked in exclusions:
        if not isinstance(blocked, str) or not blocked.strip():
            continue
        rule = blocked.strip()
        if has_glob_magic(rule):
            pat = _compile_exclude_glob(rule)
            if pat.search(canon) or (alt != canon and pat.search(alt)):
                return True
        elif path_is_relative_to(s, rule):
            return True
    return False


def is_excluded_cwd(cwd_str: str, exclusions) -> bool:
    return is_excluded_path(cwd_str, exclusions)


def record_stop_cwd(path, cfg: dict, cwd_str: str) -> None:
    if not cwd_str or "\x00" in cwd_str or not cfg.get("_cwd_map_path"):
        return
    norm_cwd = os.path.normpath(str(cwd_str))
    if not Path(norm_cwd).is_absolute():
        return
    map_path = cfg["_cwd_map_path"]
    excluded_evicted = bool(cfg.get("_stop_cwds_excluded_evicted", False))
    if not excluded_evicted and "_stop_cwds_excluded_evicted" not in cfg:
        with contextlib.suppress(OSError, ValueError, RecursionError):
            _, disk_evicted = load_stop_cwds_state(map_path)
            if disk_evicted:
                excluded_evicted = True
                cfg["_stop_cwds_excluded_evicted"] = True
    cwds = cfg.setdefault("_stop_cwds", {})
    exclusions = (
        cfg["exclude"]
        if "exclude" in cfg and isinstance(cfg.get("exclude"), (list, tuple, set, frozenset))
        else None
    )
    is_excl = is_excluded_cwd(norm_cwd, exclusions) if exclusions is not None else False

    def _persist() -> None:
        payload: dict = {
            "schema": 1,
            "entries": cwds,
            "sha256": _stop_cwds_checksum(cwds, excluded_evicted),
        }
        if excluded_evicted:
            payload["excluded_evicted"] = True
        save(map_path, payload)

    key = stop_mask_key(path)
    if key in cwds:
        same_val = cwds.get(key) == norm_cwd
        is_tail = next(reversed(cwds)) == key
        if not is_tail or not same_val:
            cwds.pop(key, None)
            cwds[key] = norm_cwd
        if not same_val or (not is_tail and (is_excl or len(cwds) >= STOP_CWD_LIMIT)):
            _persist()
        return
    if len(cwds) >= STOP_CWD_LIMIT:
        if exclusions is None:
            # 未提供排除规则时不可盲目淘汰旧记录。
            raise ValueError("stop_cwds_full")
        pending_keys = cfg.get("_pending_stop_keys") or ()
        need = len(cwds) - STOP_CWD_LIMIT + 1
        archived_normal = [
            k for k, v in cwds.items()
            if not is_excluded_cwd(v, exclusions) and k not in pending_keys
        ]
        pending_normal = [
            k for k, v in cwds.items()
            if not is_excluded_cwd(v, exclusions) and k in pending_keys
        ]
        evict_candidates = archived_normal + pending_normal
        if len(evict_candidates) >= need:
            for k in evict_candidates[:need]:
                cwds.pop(k, None)
        else:
            for k in evict_candidates:
                cwds.pop(k, None)
            if is_excl:
                rem = len(cwds) - STOP_CWD_LIMIT + 1
                if rem > 0:
                    for k in list(cwds.keys())[:rem]:
                        cwds.pop(k, None)
                    excluded_evicted = True
                    cfg["_stop_cwds_excluded_evicted"] = True
            else:
                if evict_candidates:
                    _persist()
                return
    cwds[key] = norm_cwd
    _persist()


def scrub(obj):
    if isinstance(obj, list):
        return [scrub(x) for x in obj]
    if isinstance(obj, dict):
        clean = {}
        next_number = {}
        for key, value in obj.items():
            name = redact(key)
            if name in clean or (name != key and name in obj):
                # 只使用脱敏后的名称和序号。保留输入中原本就有的同名字段及带序号的字段。
                base = name
                number = next_number.get(base, 2)
                while name in clean or name in obj:
                    name = f"{base} ({number})"
                    number += 1
                next_number[base] = number
            clean[name] = _MASK if _FIELD.search(key) else scrub(value)
        return clean
    return redact(obj) if isinstance(obj, str) else obj


def digest(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:24]


_WIN_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"{p}{n}" for p in ("COM", "LPT") for n in (*"0123456789", "\u00b9", "\u00b2", "\u00b3")),
})


def _is_win_reserved_segment(seg: str) -> bool:
    stem = seg.split(".", 1)[0].rstrip(" ").upper()
    if stem in _WIN_RESERVED_NAMES:
        return True
    isreserved = getattr(ntpath, "isreserved", None)
    return bool(isreserved and isreserved(seg))


def label(value: str) -> str:
    if not isinstance(value, str) or not _LABEL.fullmatch(value) or value != redact(value) or value.endswith((".", " ")):
        raise ValueError("invalid_label")
    if _is_win_reserved_segment(value):
        raise ValueError("reserved_label")
    return value


def safe_path(p: Path) -> Path:
    clean = core.strip_win_extended_drive(p)
    if ".." in clean.parts:
        raise ValueError("unsafe_path")
    p = clean.expanduser().absolute()
    if (".." in p.parts or str(p).startswith(("//", "\\\\")) or
            any(core.is_reparse_or_link(x) for x in (*reversed(p.parents), p))):
        raise ValueError("unsafe_path")
    return p


def policy_path(value: str | Path) -> Path:
    """只作词法归一化，比较禁区时不访问规则中指定的目录。"""
    p = core.strip_win_extended_drive(Path(value))
    return Path(os.path.normpath(p.expanduser().absolute()))


def is_antigravity_scratch(path: Path) -> bool:
    """只匹配会话目录下的临时子树。检查路径组件，不跟随链接或访问来源。"""
    parts = core.strip_win_extended_drive(path).absolute().parts
    for i in range(4, len(parts)):
        if (parts[i].casefold() == "scratch" and parts[i - 2].casefold() == "brain"
                and parts[i - 3].casefold() in ANTIGRAVITY_PRODUCTS
                and parts[i - 4].casefold() == ".gemini"):
            return True
    return False


def is_dsh_headless(path: Path, dsh_home: Path, *, dsh_source=False) -> bool:
    """已知是 DSH 的源文件还可能来自以前指定的客户端目录。"""
    path = core.strip_win_extended_drive(path).absolute()
    dsh_abs = core.strip_win_extended_drive(dsh_home).absolute()
    return any(p.name.casefold() == "headless-sessions"
               and (dsh_source or p.parent.name.casefold() == ".dsh" or p.parent == dsh_abs)
               for p in (path, *path.parents))


def _win_volume_is_virtual(drive_root: str) -> bool:
    """通过 Win32 卷类型与文件系统名称识别远程挂载盘或非本地 NTFS 与 ReFS 虚拟云盘（如 Google DriveFS FAT32）。"""
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        dtype = int(k32.GetDriveTypeW(ctypes.c_wchar_p(drive_root)))
        if dtype in (0, 1):  # DRIVE_UNKNOWN, DRIVE_NO_ROOT_DIR
            return False
        if dtype == 4:  # DRIVE_REMOTE
            return True
        fs_buf = ctypes.create_unicode_buffer(64)
        vol_buf = ctypes.create_unicode_buffer(261)
        ok = k32.GetVolumeInformationW(
            ctypes.c_wchar_p(drive_root),
            vol_buf,
            len(vol_buf),
            None,
            None,
            None,
            fs_buf,
            len(fs_buf),
        )
        if not ok:
            return False
        fs_name = fs_buf.value.strip().upper()
        if fs_name not in ("NTFS", "REFS"):
            return True
        vol_name = vol_buf.value.strip().casefold()
        return any(tok in vol_name for tok in ("google drive", "onedrive", "dropbox", "icloud"))
    except (AttributeError, OSError, ValueError):
        return False


def _posix_mount_is_virtual(target: Path) -> bool:
    """在 POSIX 下通过 /proc/self/mounts 识别 FUSE、DrvFS、9P 或网络云盘挂载点。"""
    best_len = -1
    best_fstype = ""
    target_str = str(target)
    try:
        with open("/proc/self/mounts", "r", encoding="utf-8", errors="replace") as fp:
            for line in fp:
                cols = line.split()
                if len(cols) < 3:
                    continue
                mp = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), cols[1])
                if target_str == mp or target_str.startswith(mp.rstrip("/") + "/") or mp == "/":
                    if len(mp) > best_len:
                        best_len = len(mp)
                        best_fstype = cols[2].lower()
    except OSError:
        return False
    return best_fstype.startswith("fuse") or best_fstype in {
        "drvfs",
        "9p",
        "cifs",
        "smbfs",
        "davfs",
        "vboxsf",
        "vmhgfs",
    }


def _virtual_drive(path: Path) -> bool:
    # DriveFS 经 Windows 盘符、WSL DrvFS 与 Linux FUSE 云盘挂载均可能返回零链接计数或固定挂载权限。
    target = core.strip_win_extended_drive(path).expanduser().absolute()
    if os.name == 'nt':
        if not re.fullmatch(r'[A-Za-z]:', target.drive):
            return False
        return core._is_cloud_sync_path(target) or _win_volume_is_virtual(f"{target.drive}\\")
    if len(target.parts) >= 4 and target.parts[1] == 'mnt' and bool(re.fullmatch('[a-zA-Z]', target.parts[2])):
        return mounted(target)
    return core._is_cloud_sync_path(target) or _posix_mount_is_virtual(target)


def regular(path: Path, *, cloud=False) -> os.stat_result:
    target = safe_path(path)
    st = core.win_fs_path(target).lstat()
    if not stat.S_ISREG(st.st_mode) or (st.st_nlink != 1 and not (
            cloud and st.st_nlink == 0 and st.st_ino and _virtual_drive(target))):
        raise ValueError("unsafe_file")
    return st


def read_bytes(
    path: Path,
    limit: int = MAX_DOCUMENT,
    *,
    max_bytes: int | None = None,
    cloud=False,
) -> bytes:
    effective_limit = limit if max_bytes is None else max_bytes
    target = safe_path(path)
    fs_path = core.win_fs_path(target)
    st = regular(target, cloud=cloud)
    if st.st_size > effective_limit:
        raise ValueError("oversize")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(fs_path, flags), "rb") as f:
        opened = os.fstat(f.fileno())
        if not os.path.samestat(st, opened) or opened.st_nlink != st.st_nlink:
            raise ValueError("source_changed")
        data = f.read(st.st_size + 1)
    after = regular(target, cloud=cloud)
    if (not os.path.samestat(st, after) or len(data) != st.st_size
            or (st.st_size, st.st_mtime_ns, st.st_nlink) != (after.st_size, after.st_mtime_ns, after.st_nlink)):
        raise ValueError("source_changed")
    return data


def read_json(path: Path, *, max_bytes: int = MAX_DOCUMENT, cloud=False) -> dict:
    value = json.loads(read_bytes(path, max_bytes=max_bytes, cloud=cloud).decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("invalid_metadata")
    return value


_JSON_WRITE_LOCK = threading.RLock()


def save(path: Path, data: dict, *, state: Path | None = None, storage: dict | None = None):
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    if path.name == _INDEX_STATE_NAME and len(raw) > _INDEX_STATE_MAX_BYTES:
        raise ValueError("index_state_oversize")
    if storage is not None:
        check_storage_budget(state or path.parent, storage, side=storage.get("_sync_side"),
                             required_bytes=len(raw), scheduled=bool(storage.get("_scheduled")),
                             warnings_out=storage.get("_storage_warnings"))
    _save_local_bytes(path, raw, state=state)


def _save_local_bytes(path: Path, raw: bytes, *, state: Path | None = None):
    """本机状态由 history.lock 串行写入。交付线程共用一个有归属标记的原子写入暂存文件。"""
    target = safe_path(path)
    state = safe_path(state or target.parent)
    if not target.is_relative_to(state):
        raise ValueError("outside_history_state")
    with _JSON_WRITE_LOCK:
        core._ensure_safe_parent(target, dir_mode=0o700)
        purpose = "cae-history-json"
        slot, verified = _validate_managed_slot_dir(
            state, ".json-staging", frozenset({"owner.json", "payload.tmp"}), purpose, "unsafe_staging"
        )
        if verified is None:
            core.win_fs_path(slot).mkdir(mode=0o700)
            marker = {"schema": 1, "purpose": purpose, "state_id": _state_owner_digest(state)}
            core.write_new_bytes(slot / "owner.json", json.dumps(marker).encode(), dir_mode=0o700)
        tmp = slot / "payload.tmp"
        fs_tmp = core.win_fs_path(tmp)
        if verified is not None and "payload.tmp" in verified.members:
            _require_slot_member(slot, verified, "owner.json", "unsafe_staging")
            _require_slot_member(slot, verified, "payload.tmp", "unsafe_staging")
            fs_tmp.unlink()
        fs_target = core.win_fs_path(target)
        old = regular(target) if os.path.lexists(fs_target) else None
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_tmp, flags, 0o600), "wb") as fp:
            fp.write(raw)
            fp.flush()
            os.fsync(fp.fileno())
            written = os.fstat(fp.fileno())
        if not os.path.samestat(written, regular(tmp)):
            raise ValueError("state_file_changed")
        if old is None:
            if os.path.lexists(fs_target):
                raise ValueError("state_file_changed")
        elif not os.path.samestat(old, regular(target)):
            raise ValueError("state_file_changed")
        os.replace(fs_tmp, fs_target)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def state_path(explicit: str | Path | None = None) -> Path:
    """确定本机历史状态根目录的词法路径：--state-dir > CAE_HISTORY_HOME > UGUARD_HISTORY_STATE_DIR > 平台默认。"""
    if explicit is not None and str(explicit).strip():
        return policy_path(explicit)
    for env_key in ("CAE_HISTORY_HOME", "UGUARD_HISTORY_STATE_DIR"):
        override = os.environ.get(env_key, "").strip()
        if override:
            return policy_path(override)
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData/Local")
    else:
        base = Path.home() / ".local/state"
    return policy_path(base / "cae-harness/history")


def mounted(path: Path) -> bool:
    """WSL 的驱动器路径未挂载时，不能用本地目录代替云盘。"""
    if os.name == "posix" and len(path.parts) >= 3 and path.parts[1] == "mnt" and len(path.parts[2]) == 1:
        drive = Path(*path.parts[:3])
        return drive.is_mount()
    return True


def _cloud_atomic_write_bytes(path: Path, data: bytes) -> None:
    """向云盘库目标原子写入字节；兼容虚拟挂载盘 st_nlink==0 与不支持 POSIX chmod 的挂载层，拒绝链接与硬链接。"""
    target = safe_path(path)
    fs_target = core.win_fs_path(target)
    is_cloud_mount = _virtual_drive(target)
    allow_zero = False
    if os.path.lexists(fs_target):
        st = regular(target, cloud=True)
        allow_zero = bool(st.st_nlink == 0 and st.st_ino and is_cloud_mount)
    eff_dir_mode: int | None = 0o700
    if os.name != "nt" and is_cloud_mount:
        fs_parent = core.win_fs_path(target.parent)
        if os.path.lexists(fs_parent):
            try:
                pst = fs_parent.lstat()
                if (
                    stat.S_ISDIR(pst.st_mode)
                    and not stat.S_ISLNK(pst.st_mode)
                    and (not hasattr(os, "getuid") or pst.st_uid == os.getuid())
                    and (pst.st_mode & 0o077) != 0
                ):
                    with contextlib.suppress(OSError):
                        os.chmod(fs_parent, 0o700)
                    if (fs_parent.lstat().st_mode & 0o077) != 0:
                        eff_dir_mode = None
            except OSError:
                pass
    core.atomic_write_bytes(target, data, reject_hardlink=True, allow_zero_nlink=allow_zero, dir_mode=eff_dir_mode)


def diagnose_offline_reason(cfg: dict) -> str:
    """纯只读诊断云盘历史库离线原因，不执行外部挂载、提权或写入操作。"""
    raw_dest = cfg.get("dest")
    if not isinstance(raw_dest, str) or not raw_dest.strip():
        return "destination_missing"
    dest = core.strip_win_extended_drive(Path(raw_dest))
    if (
        os.name == "posix"
        and len(dest.parts) >= 3
        and dest.parts[0] in ("/", "\\")
        and dest.parts[1] == "mnt"
        and len(dest.parts[2]) == 1
        and dest.parts[2].isascii()
        and dest.parts[2].isalpha()
    ):
        drive_root = Path("/mnt") / dest.parts[2]
        try:
            drive_root.lstat()
            is_mounted = drive_root.is_mount()
        except OSError:
            return "wsl_drvfs_unmounted"
        if not is_mounted:
            return "wsl_drvfs_unmounted"
    try:
        st = core.win_fs_path(dest).lstat()
    except FileNotFoundError:
        return "destination_missing"
    except OSError:
        return "destination_unreachable"
    if not stat.S_ISDIR(st.st_mode):
        return "destination_missing"
    try:
        has_marker = core.win_fs_path(dest / LIBRARY / MARKER).exists()
    except OSError:
        return "destination_unreachable"
    if not has_marker:
        return "library_marker_missing"
    return "library_verification_failed"


def enroll(dest: Path, expected: str | None, dry: bool, *, expected_sha256=None) -> str:
    dest = safe_path(dest)
    if not mounted(dest) or not core.win_fs_path(dest).is_dir():
        raise ValueError("missing_destination")
    base = safe_path(dest / LIBRARY)
    marker = base / MARKER
    fs_base = core.win_fs_path(base)
    fs_marker = core.win_fs_path(marker)
    if fs_marker.exists():
        raw = read_bytes(marker, cloud=True)
        if expected_sha256 is not None and fingerprint(raw) != expected_sha256:
            raise ValueError("wrong_library")
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("invalid_metadata")
        key = data.get("library")
        if (data.get("schema") != 1 or not isinstance(key, str) or not _HEX.fullmatch(key)
                or expected and key != expected):
            raise ValueError("wrong_library")
        return key
    if expected_sha256 is not None or expected or fs_base.exists():
        raise ValueError("unrecognized_library")
    key = secrets.token_hex(12)
    if not dry:
        fs_base.mkdir(mode=0o700)
        marker_bytes = (json.dumps({"schema": 1, "library": key}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        _cloud_atomic_write_bytes(marker, marker_bytes)
        readme_text = (
            "# 科研工作历史\n\n按项目、设备、环境、客户端和年月浏览。无明确归属的资料分别列入独立对话和待确认项目。"
            "历史修订留在原记录旁。同步状态仅表示设备已写入或读回了相应文件。\n\n"
            "本目录含逐轮对话和研究资料。请仅在私人空间中使用，不要公开分享。\n"
        )
        _cloud_atomic_write_bytes(base / "README.md", readme_text.encode("utf-8"))
    return key


def check_destination(cfg):
    raw_dest = cfg.get("dest") if isinstance(cfg, dict) else ""
    if not isinstance(raw_dest, str) or not raw_dest.strip():
        return False
    try:
        dest = safe_path(Path(raw_dest))
        return enroll(dest, cfg['library'], True,
                      expected_sha256=cfg.get('library_sha256')) == cfg['library']
    except (ValueError, OSError, RecursionError):
        return False


def checked_write(cfg, rel, data):
    if not check_destination(cfg):
        raise OSError("offline")
    root = safe_path(Path(cfg['dest']) / LIBRARY)
    p = safe_path(root / rel)
    if not p.is_relative_to(root):
        raise ValueError("outside_library")
    for component in reversed(p.parents):
        if component.is_relative_to(root) and component != root:
            core.win_fs_path(component).mkdir(mode=0o700, exist_ok=True)
    if not check_destination(cfg):
        raise OSError("offline")
    # 云盘或模拟目录的可见容量与本机索引卷分别检查。底层服务仍可能在写入时拒绝配额。
    if len(data) >= 1024 * 1024:
        _, free = _volume_capacity_and_free(root, allow_parent_fallback=False)
        if free < len(data) + MIN_LOCAL_FREE_RESERVE:
            raise StorageBudgetError("destination_disk_low")
    _cloud_atomic_write_bytes(p, data)


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def make_path(item):
    kind = item['kind']
    if kind not in ("项目", "独立对话", "待确认项目"):
        raise ValueError("bad_bucket")
    month = item['month']
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])|未知时间", month):
        raise ValueError("bad_month")
    folders = [kind]
    if kind == '独立对话':
        if item.get('project') != 'unassigned':
            raise ValueError("invalid_independent_project")
    else:
        folders.append(label(item['project']))
    folders.extend(label(item[k]) for k in ('device', 'side', 'client'))
    key = label(item["key"])
    if item.get("revision"):
        if not re.fullmatch(r"[0-9a-f]{64}", item["sha256"]):
            raise ValueError("invalid_revision")
        return '/'.join([*folders, month, '历史修订', key + '-' + item["sha256"][:16] + '.md'])
    return '/'.join([*folders, month, key + '.md'])


def pending_paths(state):
    """待交付路径即使与上次在线摘要相同，本轮仍须核对最新正文。"""
    paths = set()
    for file in _pending_files(state):
        try:
            paths.add(make_path(read_json(file, max_bytes=MAX_PENDING_PACKET)["item"]))
        except (TypeError, KeyError, RecursionError) as exc:
            # 路径不全时不能用旧清单跳过采集，否则重读成功的暂存件可能覆盖现行原件。
            raise ValueError("damaged_pending") from exc
    return paths


def _pending_files(state: Path) -> Iterator[Path]:
    """首次入队前可以没有目录。已有目录读取失败时，不能把待交付集合当作空集。"""
    pending = core.win_fs_path(safe_path(state / "pending"))
    try:
        pending.lstat()
    except FileNotFoundError:
        return
    for path in pending.iterdir():
        if path.match("*.json"):
            yield core.strip_win_extended_drive(path)


def pending_count(state: Path, issues: list[str]) -> int:
    """无法核实条数时保留整数字段，调用方须同时报告 pending_unreadable。"""
    try:
        return sum(1 for _ in _pending_files(state))
    except (OSError, ValueError):
        if "pending_unreadable" not in issues:
            issues.append("pending_unreadable")
        return 0


def _next_order(state):
    """在历史库写锁内分配序号，避免时钟回拨、文件时间精度和重复内容改变交付顺序。"""
    clock = safe_path(state / "pending-order.json")
    if core.win_fs_path(clock).exists():
        previous = read_json(clock)["order"]
        if type(previous) is not int or previous < 0:
            raise ValueError("invalid_pending_order")
    else:
        previous = 0
        for file in _pending_files(state):
            try:
                order = read_json(file, max_bytes=MAX_PENDING_PACKET).get("order", core.win_fs_path(file).lstat().st_mtime_ns)
                if type(order) is int:
                    previous = max(previous, order)
            except (OSError, ValueError, TypeError, RecursionError):
                continue
    order = max(time.time_ns(), previous + 1)
    save(clock, {"order": order})
    return order


def _pending_origins(packet):
    """旧记录只区分首个源文件，合并后的其余路径可能是源文件或工作目录。"""
    origins = packet.get("origins", [])
    files = packet.get("source_files", origins[:1] if isinstance(origins, list) else [])
    if (not isinstance(origins, list) or not isinstance(files, list)
            or not all(isinstance(p, str) and p for p in origins)
            or files[:1] != origins[:1] or not all(p in origins for p in files)):
        raise ValueError("damaged_pending")
    return origins, files


def _scratch_source(paths):
    return any(is_antigravity_scratch(Path(os.path.normpath(p))) for p in paths)


def _permitted_origins(packet, exclude, blocked_dsh_home, cfg=None):
    """入队与交付共用同一判据。当前正文相同不能补足旧件缺失的来源证据。"""
    eff_excl = tuple(dict.fromkeys([*(exclude or ()), *effective_exclusions(cfg)]))
    raw, files = _pending_origins(packet)
    if (_scratch_source(files)
            or ("source_files" not in packet and _scratch_source(raw[1:]))
            or (not raw and (eff_excl or blocked_dsh_home is not None
                             or packet["item"]["client"] in ("antigravity", "dsh")))
            or (packet.get("origins_format") != 2 and (eff_excl or blocked_dsh_home is not None))):
        return None
    origins = [Path(os.path.normpath(value)) for value in raw]
    if any(is_excluded_path(p, eff_excl) for p in origins) or any(is_excluded_path(v, eff_excl) for v in raw):
        return None
    # 离线入队后才可能收到 Stop，交付不能只依赖本轮枚举出的原件。
    if eff_excl and cfg and any(is_excluded_path(cwd, eff_excl)
                                for p in origins for cwd in stop_directories(p, cfg)):
        return None
    dsh_files = set()
    if packet["item"]["client"] == "dsh":
        dsh_files.update(files if "source_files" in packet else raw)
    if blocked_dsh_home is not None and any(
            is_dsh_headless(p, blocked_dsh_home, dsh_source=source in dsh_files)
            for p, source in zip(origins, raw)):
        return None
    return origins


EXCLUDED_SEEN_TTL_DAYS = 7
_EXCLUDED_SEEN_REL = Path("state") / "excluded_seen.json"
_SOURCE_STAT_CACHE_REL = Path("state") / "source_stat_cache.json"
_WATERMARKS_REL = Path("state") / "watermarks.json"
_LOCAL_DOCS_REL = Path("state") / "local_docs.json"


def source_path_sha256(path: str | Path) -> str:
    return fingerprint(lexical_path_key(path).encode("utf-8"))


def _parse_iso_utc_safe(raw: object) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        return parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def load_excluded_seen(state: Path, *, now_dt: dt.datetime | None = None) -> dict[str, dict]:
    """读取并按 7 天有效期过滤 state/excluded_seen.json，仅含非内容统计字段。"""
    cur_now = now_dt or dt.datetime.now(dt.timezone.utc)
    target = safe_path(state / _EXCLUDED_SEEN_REL)
    fs_target = core.win_fs_path(target)
    if not os.path.lexists(fs_target):
        return {}
    try:
        payload = read_json(target, max_bytes=4 * 1024 * 1024)
    except (OSError, ValueError, TypeError):
        return {}
    raw_entries = payload.get("entries")
    items = (
        raw_entries.values()
        if isinstance(raw_entries, dict)
        else (raw_entries if isinstance(raw_entries, list) else ())
    )
    active: dict[str, dict] = {}
    for entry in items:
        if not isinstance(entry, dict):
            continue
        psha = entry.get("path_sha256")
        sz = entry.get("size")
        mt = entry.get("mtime_ns")
        exp_raw = entry.get("expires_at")
        exp_dt = _parse_iso_utc_safe(exp_raw)
        if (
            isinstance(psha, str)
            and re.fullmatch(r"[0-9a-f]{64}", psha)
            and type(sz) is int
            and sz >= 0
            and type(mt) is int
            and mt >= 0
            and exp_dt is not None
            and exp_dt > cur_now
        ):
            active[psha] = {
                "path_sha256": psha,
                "size": sz,
                "mtime_ns": mt,
                "expires_at": str(exp_raw),
            }
    return active


def record_excluded_seen_stat(
    state: Path,
    path_sha256: str,
    size: int,
    mtime_ns: int,
    *,
    now_dt: dt.datetime | None = None,
) -> dict:
    """在 state/excluded_seen.json 中原子写入单条排除源的非内容元数据（7 天 TTL，零正文、零明文路径）。"""
    cur_now = now_dt or dt.datetime.now(dt.timezone.utc)
    exp_str = (cur_now + dt.timedelta(days=EXCLUDED_SEEN_TTL_DAYS)).isoformat(timespec="seconds")
    lock_file = safe_path(state / "state" / "excluded_seen.lock")
    target = safe_path(state / _EXCLUDED_SEEN_REL)
    record = {
        "path_sha256": path_sha256,
        "size": max(0, int(size)),
        "mtime_ns": max(0, int(mtime_ns)),
        "expires_at": exp_str,
    }
    with core.advisory_file_lock(lock_file, dir_mode=0o700):
        active = load_excluded_seen(state, now_dt=cur_now)
        active[path_sha256] = record
        core.atomic_write_json(target, {"schema": 1, "entries": active}, reject_hardlink=True, dir_mode=0o700)
    return record


def record_excluded_seen(
    state: Path,
    source_path: str | Path,
    *,
    st: os.stat_result | None = None,
) -> dict:
    psha = source_path_sha256(source_path)
    eff_st = st
    if eff_st is None:
        with contextlib.suppress(OSError, ValueError):
            eff_st = regular(Path(source_path))
    sz = eff_st.st_size if eff_st is not None else 0
    mt = eff_st.st_mtime_ns if eff_st is not None else 0
    return record_excluded_seen_stat(state, psha, sz, mt)


def is_excluded_seen_cached(
    state: Path,
    source_path: str | Path,
    st: os.stat_result,
    *,
    cached_map: dict[str, dict] | None = None,
) -> bool:
    psha = source_path_sha256(source_path)
    table = load_excluded_seen(state) if cached_map is None else cached_map
    hit = table.get(psha)
    return bool(hit and hit.get("size") == st.st_size and hit.get("mtime_ns") == st.st_mtime_ns)


def purge_excluded_pending(
    state: Path,
    exclude=(),
    blocked_dsh_home=None,
    cfg: dict | None = None,
) -> int:
    """立即删除 pending/ 下任何命中排除规则或被拒来源的暂存包，确保 pending/ 零正文残留。"""
    eff_excl = tuple(dict.fromkeys([*(exclude or ()), *effective_exclusions(cfg)]))
    denied_sources = (cfg or {}).get("_denied_sources") or ()
    removed = 0
    for pfile in list(_pending_files(state)):
        should_remove = False
        src_files: list[str] = []
        try:
            pkt = read_json(pfile, max_bytes=MAX_PENDING_PACKET)
            if isinstance(pkt.get("item"), dict):
                raw_origins, src_files = _pending_origins(pkt)
                origins = _permitted_origins(pkt, eff_excl, blocked_dsh_home, cfg)
                if origins is None or any(p in denied_sources for p in origins):
                    should_remove = True
                elif any(is_excluded_path(o, eff_excl) for o in raw_origins):
                    should_remove = True
            else:
                raw_cands = [
                    v
                    for k in ("workspace_path", "workspacePath", "cwd", "project_path", "transcript_path", "path", "file")
                    for v in (pkt.get(k),)
                    if isinstance(v, str) and v.strip()
                ]
                if any(is_excluded_path(v, eff_excl) for v in raw_cands):
                    should_remove = True
                    hint = pkt.get("transcript_path") or pkt.get("file") or pkt.get("path")
                    if isinstance(hint, str) and hint.strip():
                        src_files = [hint.strip()]
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            continue
        if should_remove:
            pstat = None
            with contextlib.suppress(OSError, ValueError):
                pstat = regular(pfile)
            if src_files:
                for sf in src_files:
                    with contextlib.suppress(OSError, ValueError):
                        record_excluded_seen(state, sf, st=pstat)
            elif pstat is not None:
                with contextlib.suppress(OSError, ValueError):
                    record_excluded_seen(state, pfile, st=pstat)
            with contextlib.suppress(OSError, ValueError):
                core.win_fs_path(pfile).unlink()
                removed += 1
    return removed


def load_source_stat_cache(state: Path) -> dict[str, dict]:
    """加载源文件正负双向 stat 缓存。"""
    target = safe_path(state / _SOURCE_STAT_CACHE_REL)
    if not os.path.lexists(core.win_fs_path(target)):
        return {}
    try:
        payload = read_json(target, max_bytes=16 * 1024 * 1024)
    except (OSError, ValueError, TypeError):
        return {}
    entries = payload.get("entries")
    if payload.get("schema") != 1 or not isinstance(entries, dict):
        return {}
    out: dict[str, dict] = {}
    for k, v in entries.items():
        if (
            isinstance(k, str)
            and re.fullmatch(r"[0-9a-f]{64}", k)
            and isinstance(v, dict)
            and v.get("kind") in ("positive", "negative")
            and type(v.get("size")) is int
            and type(v.get("mtime_ns")) is int
        ):
            out[k] = v
    return out


def save_source_stat_cache(state: Path, entries: dict[str, dict]) -> None:
    target = safe_path(state / _SOURCE_STAT_CACHE_REL)
    core.atomic_write_json(target, {"schema": 1, "entries": entries}, reject_hardlink=True, dir_mode=0o700)


def is_negative_stat_cached(cache_map: dict[str, dict], source_path: Path, st: os.stat_result) -> bool:
    psha = source_path_sha256(source_path)
    entry = cache_map.get(psha)
    return bool(
        entry
        and entry.get("kind") == "negative"
        and entry.get("size") == st.st_size
        and entry.get("mtime_ns") == st.st_mtime_ns
    )


def record_negative_stat_cache(
    cache_map: dict[str, dict],
    source_path: Path,
    st: os.stat_result,
    reason: str,
) -> None:
    psha = source_path_sha256(source_path)
    cache_map[psha] = {
        "kind": "negative",
        "path_sha256": psha,
        "size": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "reason": str(reason),
        "updated_at": now(),
    }


def record_positive_stat_cache(
    cache_map: dict[str, dict],
    source_path: Path,
    st: os.stat_result,
    content_sha256: str,
    policy: str,
    documents: dict[str, str],
) -> None:
    psha = source_path_sha256(source_path)
    cache_map[psha] = {
        "kind": "positive",
        "path_sha256": psha,
        "size": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "sha256": content_sha256,
        "policy": policy,
        "documents": dict(documents),
    }


def lookup_positive_stat_cache(
    cache_map: dict[str, dict],
    source_path: Path,
    st: os.stat_result,
    policy: str,
) -> dict | None:
    psha = source_path_sha256(source_path)
    entry = cache_map.get(psha)
    if (
        entry
        and entry.get("kind") == "positive"
        and entry.get("size") == st.st_size
        and entry.get("mtime_ns") == st.st_mtime_ns
        and entry.get("policy") == policy
        and isinstance(entry.get("documents"), dict)
        and entry["documents"]
    ):
        return entry
    return None


def _pending_bytes(state: Path) -> int:
    return sum(regular(path).st_size for path in _pending_files(state))


def _save_pending_packet(target: Path, packet: dict, cfg: dict | None, *, side=None, scheduled=False, warnings_out=None):
    """入队和记录追加前缀共用预算。交付线程串行复检空间、写入并更新本轮累计值。"""
    state = target.parent.parent
    encoded = json.dumps(packet, ensure_ascii=False).encode("utf8")
    if len(encoded) > MAX_PENDING_PACKET:
        raise ValueError("document_oversize")
    with _JSON_WRITE_LOCK:
        used = None
        if cfg is not None or side is not None:
            bound = check_storage_budget(state, cfg, side=side, required_bytes=len(encoded),
                                         scheduled=scheduled, warnings_out=warnings_out)
            if not bound:
                # 未确认宿主卷时，存量只盘点一次。原子替换期间新旧文件并存，重写也计入本轮预算。
                used = (cfg or {}).get("_unbound_pending_bytes")
                if used is None:
                    try:
                        used = _pending_bytes(state)
                    except (OSError, ValueError) as exc:
                        raise StorageBudgetError("host_disk_unknown", "unknown_pending_size") from exc
                    if cfg is not None:
                        cfg["_unbound_pending_bytes"] = used
                if used + len(encoded) > _WSL_SMALL_WRITE_BYTES:
                    raise StorageBudgetError("host_disk_unknown", "pending_write_limit")
        _save_local_bytes(target, encoded, state=state)
        if used is not None and cfg is not None:
            cfg["_unbound_pending_bytes"] = used + len(encoded)


def queue(
    state,
    item,
    text,
    dry,
    *,
    exclude=(),
    blocked_dsh_home=None,
    cfg: dict | None = None,
    side: str | None = None,
    scheduled: bool = False,
    warnings_out: list[str] | None = None,
):
    data = text.encode("utf8")
    if len(data) > MAX_DOCUMENT:
        raise ValueError("document_oversize")
    info = {k: v for k, v in item.items() if k not in ("_sources", "_source_files", "_cwd_candidates")}
    info.update(path=make_path(item), sha256=fingerprint(data))
    origins = item.get("_sources", [])
    raw_source_files = item.get("_source_files")
    source_files = (
        list(raw_source_files)
        if isinstance(raw_source_files, (list, tuple)) and raw_source_files
        else origins[:1]
    )
    packet = {"item": info, "body": text, "origins": origins, "source_files": source_files, "origins_format": 2}
    if _permitted_origins(packet, exclude, blocked_dsh_home, cfg) is None:
        raise ValueError("excluded_source")
    if not dry:
        # 不同来源或工作目录需要独立核对。旧式文件名仍由 flush 遍历，原件不改写。
        pkt_key = digest(info["path"], info["sha256"], origins)
        target = safe_path(state / "pending" / (pkt_key + ".json"))
        old = read_json(target, max_bytes=MAX_PENDING_PACKET) if core.win_fs_path(target).exists() else None
        if old is not None:
            if (old["body"] != text or old["item"] != info or old.get("origins_format") != 2
                    or _pending_origins(old) != (origins, source_files)):
                raise ValueError("damaged_pending")
            if "append_base_bytes" in old:
                packet["append_base_bytes"] = old["append_base_bytes"]
        packet["order"] = _next_order(state)
        _save_pending_packet(target, packet, cfg, side=side, scheduled=scheduled, warnings_out=warnings_out)
    return info


def owner(cfg):
    return label(cfg['device']) + "-" + label(cfg['side'])


def load_ledger(cfg, source, *, required=False):
    root = safe_path(Path(cfg['dest']) / LIBRARY)
    name = safe_path(root / '同步状态' / (source + '.json'))
    if not required and source == owner(cfg) and not core.win_fs_path(name).is_file():
        return {"schema": 1, "library": cfg['library'], "docs": {}, "readback": {}}
    ledger = read_json(name, max_bytes=MAX_DOCUMENT, cloud=True)
    if (ledger.get("schema") != 1 or ledger.get("library") != cfg["library"]
            or not isinstance(ledger.get('docs'), dict) or not isinstance(ledger.get('readback'), dict)):
        raise ValueError("invalid_manifest")
    for rel, item in ledger["docs"].items():
        if (not isinstance(item, dict) or owner(item) != source or rel != item["path"] or make_path(item) != rel
                or not isinstance(item.get("stamp"), str)
                or not isinstance(item.get("project"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])):
            raise ValueError("untrusted_manifest")
    return ledger


def _sources(cfg):
    root = safe_path(Path(cfg['dest']) / LIBRARY / '同步状态')
    fs_root = core.win_fs_path(root)
    return sorted(path.stem for path in fs_root.glob("*.json")) if fs_root.is_dir() else []


def _checkpoint(state, cfg):
    # 不在云盘中登记本机目录。每个来源仅保存上次成功回读的路径及正文摘要。
    return safe_path(state / ("manifest-" + digest(cfg["library"], owner(cfg)) + ".json"))


def _hashes(ledger):
    return {rel: row["sha256"] for rel, row in ledger["docs"].items()}


def _ledger_digest(ledger):
    return fingerprint(json.dumps(ledger, sort_keys=True, ensure_ascii=False).encode())


def _index_preserved(db, cfg, docs):
    """升级时允许正常的追加及有旧版原文可回读的改写，拒绝同路径的内容回退。"""
    root = safe_path(Path(cfg["dest"]) / LIBRARY)
    for path, text in db.execute("SELECT path,body FROM docs WHERE owner=?", (owner(cfg),)):
        row = docs.get(path)
        if row is None:
            return False
        old = text.encode("utf8")
        sha = fingerprint(old)
        if sha == row["sha256"]:
            continue
        raw = read_bytes(root / path, cloud=True)
        if fingerprint(raw) != row["sha256"]:
            return False
        if not raw.startswith(old):
            version = make_path({**row, "revision": True, "sha256": sha})
            if docs.get(version, {}).get("sha256") != sha or read_bytes(root / version, cloud=True) != old:
                return False
    return True


def index_db_path(state: Path) -> Path:
    return safe_path(state / "index" / "history.db")


def resolve_readonly_index_path(state: Path) -> Path:
    primary = index_db_path(state)
    fs_primary = core.win_fs_path(primary)
    if os.path.lexists(fs_primary) or _has_index_sidecar(primary):
        return primary
    legacy = safe_path(state / "index.sqlite3")
    fs_legacy = core.win_fs_path(legacy)
    if os.path.lexists(fs_legacy) or _has_index_sidecar(legacy):
        return legacy
    return primary


def is_local_index_ok(watermarks: dict) -> bool:
    """严格代数水位判定：local_index_ok = (index_gen >= capture_gen and len(dirty_doc_ids) == 0)。"""
    cap_gen = watermarks.get("capture_gen")
    idx_gen = watermarks.get("index_gen")
    dirty = watermarks.get("dirty_doc_ids")
    return (
        type(cap_gen) is int
        and cap_gen >= 0
        and type(idx_gen) is int
        and idx_gen >= 0
        and isinstance(dirty, list)
        and idx_gen >= cap_gen
        and len(dirty) == 0
    )


def load_watermarks(state: Path) -> dict:
    target = safe_path(state / _WATERMARKS_REL)
    if not os.path.lexists(core.win_fs_path(target)):
        return {"schema": 1, "capture_gen": 0, "index_gen": 0, "dirty_doc_ids": []}
    payload = read_json(target, max_bytes=4 * 1024 * 1024)
    cap_gen = payload.get("capture_gen")
    idx_gen = payload.get("index_gen")
    dirty = payload.get("dirty_doc_ids")
    if (
        payload.get("schema") != 1
        or type(cap_gen) is not int
        or cap_gen < 0
        or type(idx_gen) is not int
        or idx_gen < 0
        or not isinstance(dirty, list)
        or not all(isinstance(d, str) and d for d in dirty)
    ):
        raise ValueError("invalid_watermarks")
    return {
        "schema": 1,
        "capture_gen": cap_gen,
        "index_gen": idx_gen,
        "dirty_doc_ids": list(dict.fromkeys(dirty)),
    }


def save_watermarks(state: Path, capture_gen: int, index_gen: int, dirty_doc_ids: list[str]) -> dict:
    if type(capture_gen) is not int or capture_gen < 0 or type(index_gen) is not int or index_gen < 0:
        raise ValueError("invalid_watermarks")
    dedup_dirty = [d for d in dict.fromkeys(dirty_doc_ids) if isinstance(d, str) and d]
    lock_file = safe_path(state / "state" / "watermarks.lock")
    target = safe_path(state / _WATERMARKS_REL)
    payload = {
        "schema": 1,
        "capture_gen": capture_gen,
        "index_gen": index_gen,
        "dirty_doc_ids": dedup_dirty,
        "updated_at": now(),
    }
    with core.advisory_file_lock(lock_file, dir_mode=0o700):
        core.atomic_write_json(target, payload, reject_hardlink=True, dir_mode=0o700)
    return payload


def _can_publish(state, cfg, ledger, issues, *, rebuild_from=None, readonly=False, prior=None):
    """来源由一个环境独占。云盘回退或清单未到齐时，连回读回执也不能覆盖。"""
    index = resolve_readonly_index_path(state)
    if prior is None and (_has_index_sidecar(index) or os.path.lexists(core.win_fs_path(state / _PUBLISH_INTENT_NAME))):
        issues.append("index_recovery_required")
        return False
    checkpoint = _checkpoint(state, cfg)
    fs_checkpoint = core.win_fs_path(checkpoint)
    current = _hashes(ledger)
    present = core.win_fs_path(safe_path(Path(cfg["dest"]) / LIBRARY / "同步状态" / (owner(cfg) + ".json"))).is_file()
    intent = safe_path(checkpoint.with_suffix(".publishing"))
    fs_intent = core.win_fs_path(intent)
    if present and fs_intent.exists() and read_json(intent).get("sha256") == _ledger_digest(ledger):
        # 已写出清单而本机确认中断。只接受与本次拟写内容完全一致的回读。
        if not readonly:
            save(checkpoint, current)
            fs_intent.unlink()
        return True
    if fs_checkpoint.exists():
        previous = read_json(checkpoint)
        if previous == current and present:
            return True
        # 只能在显式全量复查时，从本次重新读到的完整原件恢复丢失的清单。
        # 旧合卷或历史修订无从重建时保留原检查点，等待挂载恢复。
        if (rebuild_from is not None and not present and not current and previous
                and all(rebuild_from.get(p) == sha for p, sha in previous.items())):
            return True
        issues.append("owner_manifest_regressed")
        return False
    if prior is not None:
        if not _index_preserved(prior, cfg, ledger["docs"]):
            issues.append("owner_manifest_regressed")
            return False
    elif present and os.path.lexists(core.win_fs_path(index)):
        try:
            queued_local = pending_paths(state)
        except (OSError, ValueError):
            queued_local = set()
        try:
            db = _open_readonly(index)
        except (sqlite3.Error, OSError, ValueError):
            issues.append("index_recovery_required")
            return False
        try:
            known = [path for path, in db.execute("SELECT path FROM docs WHERE owner=?", (owner(cfg),)) if path not in queued_local]
            kept = all(path in current for path in known)
            if not kept:
                issues.append("owner_manifest_regressed")
                return False
        finally:
            db.close()
    if present and not readonly:
        save(checkpoint, current)
    return True


def _publish(state, cfg, ledger, original):
    source = owner(cfg)
    if load_ledger(cfg, source) != original:
        raise ValueError("owner_manifest_changed")
    ledger["updated"] = now()
    checkpoint = _checkpoint(state, cfg)
    intent = safe_path(checkpoint.with_suffix(".publishing"))
    intended_digest = _ledger_digest(ledger)
    raw = json.dumps(ledger, ensure_ascii=False).encode("utf-8")
    # 只更新回执也可能超出清单读回上限。写入发布意向前核对最终字节数。
    if len(raw) > MAX_DOCUMENT:
        raise ValueError("owner_manifest_oversize")
    save(intent, {"sha256": intended_digest})
    checked_write(cfg, Path("同步状态") / (source + ".json"), raw)
    del raw
    if load_ledger(cfg, source) != ledger:
        raise ValueError("owner_manifest_unconfirmed")
    save(checkpoint, _hashes(ledger))
    core.win_fs_path(intent).unlink()


class _UnconfirmedDocument(ValueError):
    """正文与清单不符，仅允许后续同路径、同摘要的暂存项回证此次交付。"""

    def __init__(self, rel, sha256):
        super().__init__("destination_changed")
        self.document = (rel, sha256)


def _deliver_pending_doc(cfg: dict, root: Path, docs: dict, file: Path, packet: dict, rel: str,
                         *, confirm_only=False) -> tuple[Path, dict, int]:
    """向云盘目标交付单份暂存文档；仅并发不同目标路径，清单状态由主线程汇总更新。"""
    row = packet["item"]
    raw = packet["body"].encode("utf8")
    changes = {}
    content = safe_path(root / rel)
    prev = docs.get(rel)
    if confirm_only or core.win_fs_path(content).exists():
        previous = read_bytes(content, cloud=True)
        if previous == raw:
            # 上次可能在正文写入后、清单发布前中断。须能回证旧正文。
            if prev and prev["sha256"] != row["sha256"]:
                size = packet.get("append_base_bytes")
                if not (type(size) is int and 0 <= size < len(raw)
                        and fingerprint(raw[:size]) == prev["sha256"]):
                    archived = {**prev, "revision": True}
                    version = make_path(archived)
                    old = safe_path(root / version)
                    if not core.win_fs_path(old).exists():
                        raise ValueError("missing_previous_document")
                    if fingerprint(read_bytes(old, cloud=True)) != prev["sha256"]:
                        raise ValueError("revision_changed")
                    changes[version] = {**archived, "path": version}
            return file, {**changes, rel: row}, 0
        if confirm_only:
            raise ValueError("destination_changed")
        previous_sha = fingerprint(previous)
        if not prev or previous_sha != prev["sha256"]:
            raise _UnconfirmedDocument(rel, previous_sha)
        if raw.startswith(previous):
            # 仅在本机记录追加前的长度，恢复时仍须用旧清单摘要核实前缀。
            _save_pending_packet(file, {**packet, "append_base_bytes": len(previous)}, cfg,
                                 side=cfg.get("_sync_side"), scheduled=bool(cfg.get("_scheduled")),
                                 warnings_out=cfg.get("_storage_warnings"))
        else:
            old_record = {**prev, "revision": True}
            version = make_path(old_record)
            old = safe_path(root / version)
            if not core.win_fs_path(old).exists():
                checked_write(cfg, version, previous)
            if read_bytes(old, cloud=True) != previous:
                raise ValueError("revision_changed")
            changes[version] = {**old_record, "path": version}
    elif prev and prev["sha256"] != row["sha256"]:
        # 云端原件暂缺时，不能把改写或可能的追加当作首次写入。
        raise ValueError("missing_previous_document")
    checked_write(cfg, rel, raw)
    if read_bytes(content, cloud=True) != raw:
        raise ValueError("destination_changed")
    changes[rel] = row
    return file, changes, 1


def _apply_project_reclassifications(
    docs: dict,
    moves: dict,
    verified_sources: dict | None,
    observations,
) -> None:
    """仅在本端来源已重新核对且新旧清单摘要均吻合时声明课题归属变更，旧文件原位保留。"""
    for old, move in moves.items():
        row = docs.get(old)
        if not row:
            continue
        if move is None:
            if "reclassified_to" in row:
                docs[old] = {k: v for k, v in row.items() if k != "reclassified_to"}
            continue
        target, proof = move
        if row.get("reclassified_to") == target:
            continue
        if (proof == row["sha256"] and verified_sources and target in verified_sources
                and docs.get(target, {}).get("sha256") == verified_sources[target]):
            docs[old] = {**row, "reclassified_to": target}
            if observations is not None:
                observations["project_reclassified"] += 1
        elif observations is not None:
            observations["project_reclassification_unverified"] += 1


def flush(state, cfg, issues, *, selected=None, verified_sql=None, verified_sources=None, rebuild=False,
          blocked_dsh_home=None, observations=None):
    """先保存本地副本，再向已核实的设备目录写入。任何失败均保留待补数据。"""
    root = safe_path(Path(cfg["dest"]) / LIBRARY)
    src = owner(cfg)
    ledger = load_ledger(cfg, src)
    if not _can_publish(state, cfg, ledger, issues, rebuild_from=verified_sources if rebuild else None):
        return 0
    original = {**ledger, "docs": ledger["docs"].copy()}
    docs = ledger["docs"]
    dirty = []
    written = 0
    invalid = (ValueError, KeyError, OSError, TypeError, RecursionError)
    superseded_sql = []
    files = []
    for file in _pending_files(state):
        try:
            header_pkt = read_json(file, max_bytes=MAX_PENDING_PACKET)
            order = header_pkt.get("order", core.win_fs_path(file).lstat().st_mtime_ns)
            if type(order) is not int or order < 0:
                raise ValueError("invalid_pending_order")
            files.append((order, str(file), file))
            del header_pkt
        except invalid:
            issues.append("pending_or_destination_invalid")
    files.sort(key=lambda entry: (entry[0], entry[1]))

    batch = {}
    failed_groups = set()
    unconfirmed = set()
    staged = set()
    rebuilding = rebuild and "updated" not in original

    def finish():
        count = 0
        for group, pending_write in batch.items():
            try:
                path, changes, n = pending_write.result()
                docs.update(changes)
                staged.update(changes)
                dirty.append(path)
                count += n
            except invalid as exc:
                failed_groups.add(group)
                if isinstance(exc, _UnconfirmedDocument):
                    unconfirmed.add(exc.document)
                if isinstance(exc, StorageBudgetError):
                    issues.append(exc.reason)
                else:
                    issues.append("missing_previous_document" if str(exc) == "missing_previous_document"
                                  else "pending_or_destination_invalid")
        batch.clear()
        return count

    def commit():
        nonlocal original
        if (written and dirty) or ledger != original or "updated" not in original:
            _publish(state, cfg, ledger, original)
            original = {**ledger, "docs": docs.copy()}
        # 写入返回后，云盘仍可能暂时丢失正文或清单。核实本批正文、修订与清单后再移除暂存。
        for rel in staged:
            if fingerprint(read_bytes(root / rel, cloud=True)) != docs[rel]["sha256"]:
                raise ValueError("destination_changed")
        if (dirty or superseded_sql) and (not check_destination(cfg) or load_ledger(cfg, src) != ledger):
            raise ValueError("owner_manifest_unconfirmed")
        for file in dirty:
            regular(file)
            core.win_fs_path(file).unlink()
        dirty.clear()
        staged.clear()

    def _drop_excluded_pending_file(pfile: Path, src_files: list[str] | tuple[str, ...] = ()) -> None:
        for sf in src_files:
            with contextlib.suppress(OSError, ValueError):
                record_excluded_seen(state, sf)
        with contextlib.suppress(OSError, ValueError):
            regular(pfile)
            core.win_fs_path(pfile).unlink()

    eff_exclusions = effective_exclusions(cfg)
    with ThreadPoolExecutor(max_workers=6) as pool:
        volume = 0
        for order, _fname, file in files:
            try:
                packet = read_json(file, max_bytes=MAX_PENDING_PACKET)
                row = packet["item"]
                raw = packet["body"].encode("utf8")
                if len(raw) > MAX_DOCUMENT:
                    raise ValueError("document_oversize")
                rel = make_path(row)
                raw_origins, pkt_src_files = _pending_origins(packet)
                origins = _permitted_origins(packet, eff_exclusions, blocked_dsh_home, cfg)
                if origins is None or any(p in cfg.get("_denied_sources", ()) for p in origins):
                    _drop_excluded_pending_file(file, pkt_src_files)
                    continue
                if selected is not None and rel not in selected:
                    continue
                if cfg.get("_require_origin") and row["client"] in (
                    "antigravity", "codex", "claude", "dsh", "generic", "交接",
                ):
                    if not any(p not in pkt_src_files and Path(p).is_absolute() for p in raw_origins):
                        _drop_excluded_pending_file(file, pkt_src_files)
                        continue
                if cfg.get("_stop_masks") and any(
                        mask_stop_ids(packet["body"], p, cfg) != packet["body"]
                        for p in pkt_src_files):
                    _drop_excluded_pending_file(file, pkt_src_files)
                    continue
                if (row["path"] != rel or owner(row) != src or row["sha256"] != fingerprint(raw)
                        or packet.get("order", core.win_fs_path(file).lstat().st_mtime_ns) != order):
                    raise ValueError("damaged_pending")
                # 转录缺失后，旧暂存的项目归属也须由本次补录独立核实。
                if (row["client"] == "codex" and row["key"].partition("sql-")[2] in cfg.get("_missing_sql_sessions", ())
                        and (verified_sources or {}).get(rel) != row["sha256"]):
                    _drop_excluded_pending_file(file, pkt_src_files)
                    continue
                if (verified_sql is not None and row["client"] == "codex"
                        and any(is_codex_sqlite_name(p.name) for p in origins)
                        and verified_sql.get(rel) != row["sha256"]):
                    if rel in verified_sql:
                        superseded_sql.append((file, rel, row["sha256"]))
                    else:
                        _drop_excluded_pending_file(file, pkt_src_files)
                    continue
                # 同名原件和修订按入队顺序处理。限制在途文档数量和正文总量。
                group = make_path({**row, "revision": False}).casefold()
                if group in batch or rel in staged or len(batch) >= 12 or volume + len(raw) > MAX_DOCUMENT:
                    written += finish()
                    volume = 0
                # 旧版交付失败时保留该路径后续版本，避免下次重试倒退到较早内容。
                if group in failed_groups:
                    if not rebuilding and (rel, row["sha256"]) in unconfirmed:
                        _, changes, _ = _deliver_pending_doc(cfg, root, docs, file, packet, rel,
                                                            confirm_only=True)
                        docs.update(changes)
                        staged.update(changes)
                        unconfirmed.remove((rel, row["sha256"]))
                    continue
            except invalid:
                issues.append("pending_or_destination_invalid")
                continue
            if rel in staged and not rebuilding:
                commit()
            batch[group] = pool.submit(_deliver_pending_doc, cfg, root, docs, file, packet, rel)
            volume += len(raw)
        written += finish()
    if rebuilding and (issues or any(docs.get(path, {}).get("sha256") != sha
                                     for path, sha in (verified_sources or {}).items())):
        issues.append("owner_manifest_incomplete")
        return written
    _apply_project_reclassifications(docs, cfg.get("_moves", {}), verified_sources, observations)
    commit()
    for file, rel, expected in superseded_sql:
        try:
            if docs.get(rel, {}).get("sha256") == verified_sql[rel]:
                old = read_json(file, max_bytes=MAX_PENDING_PACKET)["body"].encode("utf8")
                latest = read_bytes(root / rel, cloud=True)
                if old and fingerprint(old) == expected and fingerprint(latest) == verified_sql[rel] and latest.startswith(old):
                    regular(file)
                    core.win_fs_path(file).unlink()
                    continue
        except (OSError, ValueError, KeyError, TypeError, RecursionError, AttributeError):
            pass
        _drop_excluded_pending_file(file)
    return written


def _generation(ledger):
    return digest(json.dumps(ledger['docs'], ensure_ascii=False, sort_keys=True))


_LEGACY_TMP_DIR_RE = re.compile(r"^tmp[a-z0-9_]{6,20}$", re.I)
_LEGACY_UNREADABLE_RE = re.compile(r"^index-unreadable-[0-9a-f]{12,64}\.sqlite3$", re.I)
_STAGING_DIR_NAME = ".reindex-staging"
_QUARANTINE_DIR_NAME = ".index-quarantine"
_PUBLISH_INTENT_NAME = ".index-publish.json"
_INDEX_STATE_NAME = "index_state.json"
_INDEX_STATE_MAX_BYTES = 64 * 1024
_STAGING_ALLOWED_MEMBERS = frozenset({"owner.json", "index.sqlite3", "index.sqlite3-journal"})
_QUARANTINE_ALLOWED_MEMBERS = frozenset({"owner.json", "index.sqlite3"})
# 本地至少保留四份最大正文的容量，宿主卷另考虑虚拟磁盘分配和其他应用的并发写入。
MIN_LOCAL_FREE_RESERVE = 4 * MAX_DOCUMENT
MIN_WSL_HOST_FREE_RESERVE = 4 * MIN_LOCAL_FREE_RESERVE
_INDEX_CONTROL_BYTES = 16 * 1024 * 1024
_WSL_SMALL_WRITE_BYTES = 64 * 1024 * 1024
READONLY_LOCK_TIMEOUT_MS = 2000
WRITER_LOCK_TIMEOUT_MS = 3000
_WIN_GUARD_OFFSET_HIGH = 0x7FFF0000


class StorageBudgetError(OSError):
    """本地状态卷或 WSL 宿主物理卷空间不足或无法核实承载卷余量时抛出的受控存储预算异常。"""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(errno.ENOSPC, detail or reason)
        self.reason = reason


def _scan_legacy_artifacts(state: Path) -> dict:
    """纯只读扫描状态目录直接子项中的旧版无归属临时索引残留与隔离状态，绝不进入未知子树或删除文件。"""
    fs_state = core.win_fs_path(state)
    orphan_dirs = 0
    unreadable_files = 0
    orphan_bytes = 0
    scan_complete = True
    staging_state = "absent"
    if not os.path.lexists(fs_state) or not fs_state.is_dir():
        return {
            "legacy_orphan_temp_dirs": 0,
            "legacy_unreadable_indexes": 0,
            "legacy_temp_bytes": 0,
            "legacy_scan_complete": True,
            "staging_state": "absent",
        }
    try:
        entries = sorted(fs_state.iterdir(), key=lambda p: p.name)
    except OSError:
        return {
            "legacy_orphan_temp_dirs": 0,
            "legacy_unreadable_indexes": 0,
            "legacy_temp_bytes": 0,
            "legacy_scan_complete": False,
            "staging_state": "unknown",
        }
    for entry in entries:
        name = entry.name
        try:
            st = entry.lstat()
        except OSError:
            scan_complete = False
            continue
        if name == _STAGING_DIR_NAME:
            staging_state = "present" if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode) else "unsafe"
            continue
        if stat.S_ISLNK(st.st_mode):
            continue
        if stat.S_ISREG(st.st_mode) and _LEGACY_UNREADABLE_RE.fullmatch(name):
            unreadable_files += 1
            orphan_bytes += st.st_size
            continue
        if stat.S_ISDIR(st.st_mode) and _LEGACY_TMP_DIR_RE.fullmatch(name):
            clean_dir = core.strip_win_extended_drive(entry)
            if core.is_reparse_or_link(clean_dir):
                continue
            matched_member = False
            for member_name in ("index.sqlite3", "index.sqlite3-journal"):
                mpath = entry / member_name
                if not os.path.lexists(mpath):
                    continue
                try:
                    mst = mpath.lstat()
                except OSError:
                    scan_complete = False
                    continue
                if stat.S_ISREG(mst.st_mode) and not stat.S_ISLNK(mst.st_mode):
                    matched_member = True
                    orphan_bytes += mst.st_size
            if matched_member:
                orphan_dirs += 1
    return {
        "legacy_orphan_temp_dirs": orphan_dirs,
        "legacy_unreadable_indexes": unreadable_files,
        "legacy_temp_bytes": orphan_bytes,
        "legacy_scan_complete": scan_complete,
        "staging_state": staging_state,
    }


def _last_index_progress(state: Path) -> tuple[dict[str, str], dict[str, int], dict[str, int], bool]:
    """正式库暂缺时保留各来源的代次、记录数和正文字节下界。旧进度可能没有统计量。"""
    path = safe_path(state / _INDEX_STATE_NAME)
    if not os.path.lexists(core.win_fs_path(path)):
        return {}, {}, {}, False
    record = read_json(path, max_bytes=_INDEX_STATE_MAX_BYTES)
    generations = record.get("generations", {})
    counts = record.get("document_counts", {})
    sizes = record.get("document_bytes", {})
    if record.get("schema") != 1 or not isinstance(generations, dict):
        raise ValueError("invalid_index_state")
    for stats in (counts, sizes):
        if (not isinstance(stats, dict) or (stats and stats.keys() != generations.keys())
                or any(type(value) is not int or value < 0 for value in stats.values())):
            raise ValueError("invalid_index_state")
    return generations, counts, sizes, record.get("current") is True


def mark_index_pending(state: Path, *, reason: str = "pending") -> None:
    generations, counts, sizes, _ = _last_index_progress(state)
    save(
        state / _INDEX_STATE_NAME,
        {"schema": 1, "current": False, "reason": reason, "updated_at": now(),
         "generations": generations, "document_counts": counts, "document_bytes": sizes},
    )


def mark_index_current(state: Path, *, generations: dict[str, str], document_counts: dict[str, int],
                       document_bytes: dict[str, int]) -> None:
    save(
        state / _INDEX_STATE_NAME,
        {"schema": 1, "current": True, "generations": generations, "document_counts": document_counts,
         "document_bytes": document_bytes, "updated_at": now()},
    )


def _inspect_local_index_health_readonly(state: Path) -> tuple[bool, str | None, dict]:
    """纯只读核验本机代数水位（index_gen >= capture_gen 且 dirty_doc_ids 为空）与 SQLite 索引健康度。"""
    try:
        wm = load_watermarks(state)
    except (OSError, ValueError, TypeError):
        return False, "invalid_watermarks", {"capture_gen": 0, "index_gen": 0, "dirty_doc_ids": []}

    watermark_ok = is_local_index_ok(wm)
    try:
        pub_path = safe_path(state / _PUBLISH_INTENT_NAME)
        if os.path.lexists(core.win_fs_path(pub_path)):
            return False, "index_recovery_required", wm
        index = resolve_readonly_index_path(state)
    except (OSError, ValueError):
        return False, "index_recovery_required", wm

    fs_index = core.win_fs_path(index)
    for ext in ("-journal", "-wal", "-shm"):
        if os.path.lexists(fs_index.with_name(fs_index.name + ext)):
            return False, "index_recovery_required", wm
    if os.path.lexists(fs_index):
        try:
            with contextlib.closing(_open_readonly(index, busy_timeout_ms=0)) as db:
                if db.execute("PRAGMA user_version").fetchone() != (_INDEX_SCHEMA,):
                    return False, "index_update_pending", wm
        except sqlite3.Error as exc:
            return False, _classify_sqlite_error(exc), wm
        except (OSError, ValueError):
            return False, "index_recovery_required", wm
    elif wm["capture_gen"] > 0:
        return False, "index_missing", wm

    if not watermark_ok:
        return False, "index_watermark_behind", wm
    return True, None, wm


def compute_cloud_sync_status(
    cfg: dict | None,
    *,
    online: bool,
    pending_cnt: int,
    cloud_issues: list[str] | set[str] = (),
    remote_generations_behind: bool = False,
) -> str:
    """正交云盘同步状态判定：'ok' | 'unconfigured' | 'pending' | 'error'。"""
    raw_dest = (cfg or {}).get("dest") if isinstance(cfg, dict) else ""
    if not isinstance(raw_dest, str) or not raw_dest.strip():
        return "unconfigured"
    error_codes = {
        "invalid_manifest",
        "owner_manifest_regressed",
        "remote_manifest_regressed",
        "owner_manifest_incomplete",
        "owner_manifest_unconfirmed",
        "owner_manifest_changed",
        "owner_manifest_oversize",
        "pending_or_destination_invalid",
        "missing_previous_document",
        "destination_disk_low",
        "sync_incomplete",
        "unverified_cloud_document",
    }
    if any(code in error_codes for code in cloud_issues):
        return "error"
    if not online or pending_cnt > 0 or "readback_pending" in cloud_issues or remote_generations_behind:
        return "pending"
    return "ok"


def status(state, cfg):
    cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
    online = check_destination(cfg) if cloud_configured else False
    issues = []
    cloud_issues = []
    ack_count = mutual = verified = 0
    sources = []
    others = set()
    has_cloud_docs = False
    generations = {}
    if online:
        sources = _sources(cfg)
        own = owner(cfg)
        alias = cfg.get("alias") or cfg["device"].rpartition("-")[0]
        generation = None
        local_ack = {}
        local = load_ledger(cfg, own)
        if local["docs"]:
            has_cloud_docs = True
        if _can_publish(state, cfg, local, cloud_issues, readonly=True) and own in sources:
            generation = _generation(local)
            generations[own] = generation
            local_ack = local["readback"]
            verified += 1
        for source in sources:
            if source == own:
                continue
            try:
                ledger = load_ledger(cfg, source)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                cloud_issues.append("invalid_manifest")
                continue
            generations[source] = _generation(ledger)
            if local_ack.get(source) != generations[source]:
                cloud_issues.append("readback_pending")
            if ledger["docs"]:
                has_cloud_docs = True
            verified += 1
            entry = next(iter(ledger["docs"].values()), None)
            device = entry["device"] if entry else source.rpartition("-")[0]
            name, _, token = device.rpartition("-")
            if name and name != alias and re.fullmatch("[0-9a-f]{16}", token):
                others.add(name)
            if generation is not None and ledger["readback"].get(own) == generation:
                ack_count += 1
                mutual += local_ack.get(source) == generations[source]
    issues.extend(cloud_issues)
    local_index_ok, index_issue, watermarks = _inspect_local_index_health_readonly(state)
    if index_issue and index_issue not in issues:
        issues.append(index_issue)

    remote_behind = False
    if online and has_cloud_docs:
        try:
            saved_gens, _, _, saved_cur = _last_index_progress(state)
            own_key = owner(cfg)
            remote_gens = {k: v for k, v in generations.items() if k != own_key}
            saved_remote = {k: v for k, v in saved_gens.items() if k != own_key}
            if remote_gens and (not saved_cur or saved_remote != remote_gens):
                remote_behind = True
        except (OSError, ValueError, TypeError):
            remote_behind = True

    capture_issues: list[str] = []
    pending_cnt = pending_count(state, capture_issues)
    local_capture_ok = len(capture_issues) == 0
    for ci in capture_issues:
        if ci not in issues:
            issues.append(ci)
    if online and pending_cnt:
        issues.append("pending_documents")

    cloud_sync_status = compute_cloud_sync_status(
        cfg,
        online=online,
        pending_cnt=pending_cnt,
        cloud_issues=cloud_issues,
        remote_generations_behind=remote_behind,
    )
    legacy = _scan_legacy_artifacts(state)
    warnings = {}
    if legacy["legacy_orphan_temp_dirs"]:
        warnings["legacy_orphan_temp_dirs"] = legacy["legacy_orphan_temp_dirs"]
    if legacy["legacy_unreadable_indexes"]:
        warnings["legacy_unreadable_indexes"] = legacy["legacy_unreadable_indexes"]
    previous = safe_path(state / 'last.json')

    if not local_capture_ok or not local_index_ok or cloud_sync_status == "error":
        top_status = "partial"
    elif cloud_configured and not online:
        top_status = "offline"
    elif issues:
        top_status = "partial"
    else:
        top_status = "ok"

    result = {
        "status": top_status,
        "local_capture_ok": local_capture_ok,
        "local_index_ok": local_index_ok,
        "cloud_sync_status": cloud_sync_status,
        "watermarks": {
            "capture_gen": watermarks["capture_gen"],
            "index_gen": watermarks["index_gen"],
            "dirty_doc_ids": list(watermarks["dirty_doc_ids"]),
        },
        "issues": dict.fromkeys(issues, 1),
        "enabled": cfg.get("enabled", False),
        "device": cfg["device"],
        "side": cfg["side"],
        "devices": len(sources),
        "readback": ack_count,
        "verified_sources": verified,
        "mutual_readback": mutual,
        "other_device_aliases": len(others),
        "cloud_visible": online,
        "pending": pending_cnt,
        "index_current": local_index_ok and not remote_behind and cloud_sync_status != "error",
        "warnings": warnings,
        "storage": legacy,
        "last_sync": read_json(previous) if core.win_fs_path(previous).exists() else {},
    }
    if cloud_configured and not online:
        result["offline_reason"] = diagnose_offline_reason(cfg)
    return result


_INDEX_SCHEMA = 1
SQL_MAX_SNAPSHOT = 512 * 1024 * 1024


def _read_proc_mountinfo() -> str:
    try:
        with open("/proc/self/mountinfo", "r", encoding="utf-8", errors="replace") as fp:
            data = fp.read(256 * 1024 + 1)
            return data if len(data) <= 256 * 1024 else ""
    except OSError:
        return ""


def _unescape_mountinfo_field(raw: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), raw)


def _wsl_mount_table(mountinfo_text: str) -> dict[str, str | None]:
    """保留各层挂载点。仅为可确认的本地 DrvFS 挂载点登记宿主盘符。"""
    found: dict[str, str | None] = {}
    for line in mountinfo_text.splitlines():
        lhs, sep, rhs = line.partition(" - ")
        if not sep:
            continue
        lcols = lhs.split()
        rcols = rhs.split()
        if len(lcols) < 5 or len(rcols) < 2:
            continue
        mount_point = _unescape_mountinfo_field(lcols[4])
        if mount_point in found:
            # 同一目录存在重叠挂载时，不能仅凭记录顺序确定可见层。
            found[mount_point] = None
            continue
        found[mount_point] = None
        fstype = rcols[0].lower()
        source = _unescape_mountinfo_field(rcols[1])
        super_opts = rcols[2] if len(rcols) >= 3 else ""
        is_drvfs = fstype == "drvfs" or (
            fstype == "9p" and (source.lower() == "drvfs" or "aname=drvfs" in super_opts.lower())
        )
        if not is_drvfs:
            continue
        vol_hint = ""
        m_opt = re.search(r"(?:^|[;,])path=([^;,]+)", super_opts, re.I)
        if m_opt:
            vol_hint = _unescape_mountinfo_field(m_opt.group(1)).strip()
        elif source.lower() != "drvfs":
            vol_hint = source.strip()
        if vol_hint.startswith(("\\\\", "//")) and not vol_hint.startswith(("\\\\?\\", "//?/")):
            # 忽略远程 SMB 网络共享，仅纳入宿主本地盘符卷
            continue
        m_drv = re.match(r"^(?:\\\\\?\\)?([A-Za-z]:)", vol_hint)
        if m_drv:
            found[mount_point] = m_drv.group(1).lower()
    return found


def _volume_capacity_and_free(target_path: str | Path, *, allow_parent_fallback: bool = True) -> tuple[int, int]:
    p = core.win_fs_path(Path(target_path))
    if os.path.lexists(p):
        probe = p
    elif allow_parent_fallback:
        probe = p.parent
    else:
        raise FileNotFoundError(f"host_mount_missing: {target_path}")
    usage = shutil.disk_usage(probe)
    return int(usage.total), int(usage.free)


def check_storage_budget(
    state: Path,
    cfg: dict | None,
    *,
    side: str | None = None,
    required_bytes: int,
    is_rebuild: bool = False,
    scheduled: bool = False,
    warnings_out: list[str] | None = None,
) -> bool:
    """校验本机与宿主卷的空间预算。仅在未确认 WSL 承载卷而准许小额写入时返回 False。"""
    req = max(0, int(required_bytes))
    probe_target = state if os.path.lexists(core.win_fs_path(state)) else state.parent
    try:
        _total, local_free = _volume_capacity_and_free(probe_target, allow_parent_fallback=True)
    except OSError as exc:
        raise StorageBudgetError("insufficient_disk_space", str(exc)) from exc
    if local_free < req + MIN_LOCAL_FREE_RESERVE:
        raise StorageBudgetError(
            "insufficient_disk_space",
            f"local_free={local_free} < required={req + MIN_LOCAL_FREE_RESERVE}",
        )

    eff_side = (side or (cfg or {}).get("side") or "").strip().lower()
    if eff_side != "wsl":
        return True
    # 只有最内层挂载点是已确认的 DrvFS 时，来宾可用空间才直接反映该宿主卷的余量。
    state_posix = str(state).replace("\\", "/")
    table = _wsl_mount_table(_read_proc_mountinfo())
    inner = max((mp for mp in table if state_posix == mp or state_posix.startswith(mp.rstrip("/") + "/")),
                key=len, default="")
    if table.get(inner):
        if local_free < req + MIN_WSL_HOST_FREE_RESERVE:
            raise StorageBudgetError("host_disk_low", f"host_free={local_free}")
        return True

    explicit_mount = (
        os.environ.get("UGUARD_HISTORY_HOST_MOUNT", "").strip()
        or str((cfg or {}).get("wsl_host_mount") or "").strip()
    )
    if explicit_mount:
        exp_path = Path(explicit_mount)
        if (not exp_path.is_absolute() or ".." in exp_path.parts or "\x00" in explicit_mount
                or not core.is_safe_local_path(exp_path)):
            raise StorageBudgetError("host_disk_unknown", "unsafe_host_mount")
        fs_exp = core.win_fs_path(exp_path)
        if not os.path.lexists(fs_exp) or not fs_exp.is_dir():
            raise StorageBudgetError("host_disk_unknown", "explicit_host_mount_missing")
        exp_posix = exp_path.as_posix().rstrip("/") or "/"
        if not table.get(exp_posix):
            raise StorageBudgetError("host_disk_unknown", "explicit_host_mount_not_drvfs")
        try:
            _htotal, host_free = _volume_capacity_and_free(explicit_mount, allow_parent_fallback=False)
        except OSError as exc:
            raise StorageBudgetError("host_disk_unknown", str(exc)) from exc
        if host_free < req + MIN_WSL_HOST_FREE_RESERVE:
            raise StorageBudgetError(
                "host_disk_low",
                f"host_free={host_free} < required={req + MIN_WSL_HOST_FREE_RESERVE}",
            )
        return True

    mounts = {volume: mp for mp, volume in table.items() if volume}
    if not mounts:
        if scheduled or is_rebuild or req > _WSL_SMALL_WRITE_BYTES:
            raise StorageBudgetError("host_disk_unknown", "no_drvfs_mounts_visible")
        if warnings_out is not None and "host_disk_unknown" not in warnings_out:
            warnings_out.append("host_disk_unknown")
        return False

    host_frees: list[int] = []
    probe_failed = False
    for mp in mounts.values():
        try:
            _htotal, hfree = _volume_capacity_and_free(mp, allow_parent_fallback=False)
            host_frees.append(hfree)
        except OSError:
            probe_failed = True
            continue
    if host_frees and min(host_frees) < req + MIN_WSL_HOST_FREE_RESERVE:
        raise StorageBudgetError(
            "host_disk_low",
            f"min_host_free={min(host_frees)} < required={req + MIN_WSL_HOST_FREE_RESERVE}",
        )
    # 已挂载卷集合可能不含 VHDX 所在卷。候选卷的最小值只能用于提前拒绝，不能据此确认空间充足。
    if scheduled or req > _WSL_SMALL_WRITE_BYTES or (is_rebuild and (probe_failed or not host_frees)):
        raise StorageBudgetError("host_disk_unknown", "drvfs_stat_failed" if probe_failed else "host_mount_unconfirmed")
    if warnings_out is not None and "host_disk_unknown" not in warnings_out:
        warnings_out.append("host_disk_unknown")
    return False


def _growth_budget_bytes(payload_bytes: int) -> int:
    # 正文、FTS5 内容副本、倒排表、元数据与合并页的工程预算；另以连接级页数限制约束实际增长。
    return _INDEX_CONTROL_BYTES + 8 * payload_bytes


def _cap_page_growth(con: sqlite3.Connection, growth: int) -> None:
    page_size = con.execute("PRAGMA page_size").fetchone()[0]
    pages = con.execute("PRAGMA page_count").fetchone()[0]
    current_max = con.execute("PRAGMA max_page_count").fetchone()[0]
    limit = min(current_max, pages + growth // page_size)
    if con.execute(f"PRAGMA max_page_count={limit}").fetchone()[0] > limit:
        raise StorageBudgetError("insufficient_disk_space", "page_limit_not_applied")


def classify_index_failure(exc: BaseException) -> str:
    if isinstance(exc, StorageBudgetError):
        return exc.reason
    if isinstance(exc, ValueError) and str(exc) in {"unsafe_staging", "unsafe_quarantine", "index_unreadable"}:
        return str(exc)
    if isinstance(exc, sqlite3.Error):
        err_code = getattr(exc, "sqlite_errorcode", None)
        if err_code is not None and (err_code & 0xFF) == getattr(sqlite3, "SQLITE_FULL", 13):
            return "insufficient_disk_space"
        msg = str(exc).lower()
        if "database or disk is full" in msg or "disk full" in msg:
            return "insufficient_disk_space"
        if _classify_sqlite_error(exc) == "index_busy":
            return "index_busy"
        return "index_update_failed"
    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112):
            return "insufficient_disk_space"
        if str(exc) == "offline":
            return "offline"
    return "index_update_failed"


_CODEX_SQLITE_NAME_RE = re.compile(r"^(?:thread_history_\d+\.sqlite|state_\d+\.sqlite|codex\.db)$", re.I)


def is_codex_sqlite_name(name: str) -> bool:
    return bool(isinstance(name, str) and _CODEX_SQLITE_NAME_RE.match(name))


@contextlib.contextmanager
def open_external_sqlite(
    db_path: Path,
    *,
    max_bytes: int | None = None,
    workspace_dir: Path | None = None,
    state: Path | None = None,
    cfg: dict | None = None,
    side: str | None = None,
    scheduled: bool = False,
    in_memory_if_clean: bool = False,
    allow_oversize_readonly: bool = False,
    meta_out: dict | None = None,
    warnings_out: list[str] | None = None,
) -> Iterator[sqlite3.Connection]:
    """经 L0 只读快照原语（或超阈值零写入只读 URI）打开外部客户端 SQLite 会话源，拒绝活动回滚日志。"""
    eff_max = SQL_MAX_SNAPSHOT if max_bytes is None else max_bytes
    target = safe_path(db_path)
    journal = safe_path(target.with_name(target.name + "-journal"))
    fs_journal = core.win_fs_path(journal)
    core._check_sqlite_journal(journal, allow_zero_nlink=False)
    src_stat = regular(target)
    total_src = src_stat.st_size
    wal_cand = target.with_name(target.name + "-wal")
    shm_cand = target.with_name(target.name + "-shm")
    wal_bytes = 0
    has_shm = False
    for extra_cand, is_wal in ((wal_cand, True), (shm_cand, False)):
        if os.path.lexists(core.win_fs_path(extra_cand)):
            sz = regular(extra_cand).st_size
            total_src += sz
            if is_wal:
                wal_bytes = sz
            else:
                has_shm = True
    if total_src > eff_max:
        if not allow_oversize_readonly:
            raise ValueError(f"SQLite 文件超出体积上限 ({eff_max} 字节): {db_path}")
        if meta_out is not None:
            meta_out["oversize"] = True
        if wal_bytes > 0 and not has_shm:
            raise ValueError("sqlite_busy")
        if in_memory_if_clean and wal_bytes > 0:
            raise ValueError("sqlite_preview_requires_snapshot")
        rflags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        rfd = os.open(core.win_fs_path(target), rflags)
        try:
            if not os.path.samestat(src_stat, os.fstat(rfd)):
                raise ValueError("sqlite_source_changed")
            hdr = os.read(rfd, 20)
        finally:
            os.close(rfd)
        is_wal_hdr = len(hdr) >= 20 and 2 in hdr[18:20]
        use_immutable = (is_wal_hdr and not has_shm) or wal_bytes == 0
        uri = target.as_uri() + ("?mode=ro&immutable=1" if use_immutable else "?mode=ro")
        ro_conn: sqlite3.Connection | None = None
        try:
            ro_conn = sqlite3.connect(uri, uri=True, timeout=1.0)
            ro_conn.execute("PRAGMA busy_timeout=1000")
            ro_conn.execute("PRAGMA trusted_schema=OFF")
            ro_conn.execute("PRAGMA query_only=ON")
            ro_conn.execute("PRAGMA temp_store=MEMORY")
            ro_conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DOCUMENT)
            ro_conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            core._check_sqlite_journal(journal, allow_zero_nlink=False)
            yield ro_conn
            core._check_sqlite_journal(journal, allow_zero_nlink=False)
        finally:
            if ro_conn is not None:
                with contextlib.suppress(sqlite3.Error, OSError):
                    ro_conn.close()
        return
    if meta_out is not None:
        meta_out["oversize"] = False
    if in_memory_if_clean:
        # 预演不创建临时目录。SQLite 的内存反序列化不能合并 WAL，不能忽略未回写的提交。
        if wal_bytes or not hasattr(sqlite3.Connection, "deserialize"):
            raise ValueError("sqlite_preview_requires_snapshot")
        wal_before = core._sqlite_stat_sig(wal_cand, optional=True)
        if wal_before and wal_before[2]:
            raise ValueError("sqlite_preview_requires_snapshot")
        raw_db = core.read_bounded_bytes(target, min(src_stat.st_size, eff_max))
        if (core._sqlite_stat_sig(wal_cand, optional=True) != wal_before
                or core._sqlite_stat_sig(target, optional=False) != (src_stat.st_ino, src_stat.st_mtime_ns, src_stat.st_size)
                or os.path.lexists(fs_journal)):
            raise ValueError("sqlite_source_changed")
        if 2 in raw_db[18:20]:
            raise ValueError("sqlite_preview_requires_snapshot")
        with contextlib.closing(sqlite3.connect(":memory:")) as mem_conn:
            mem_conn.deserialize(raw_db)
            del raw_db
            mem_conn.execute("PRAGMA trusted_schema=OFF")
            mem_conn.execute("PRAGMA query_only=ON")
            mem_conn.execute("PRAGMA temp_store=MEMORY")
            mem_conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DOCUMENT)
            if mem_conn.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise ValueError("sqlite_integrity")
            yield mem_conn
        return
    if state is not None:
        check_storage_budget(
            state,
            cfg,
            side=side,
            required_bytes=total_src,
            is_rebuild=False,
            scheduled=scheduled,
            warnings_out=warnings_out,
        )
    # 复制期间源文件变化的重试由 L0 统一处理，避免两层重试反复复制整个数据库。
    with core.readonly_sqlite_snapshot(target, max_bytes=total_src, workspace_dir=workspace_dir) as conn:
        core._check_sqlite_journal(journal, allow_zero_nlink=False)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DOCUMENT)
        if conn.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
            raise ValueError("sqlite_integrity")
        yield conn


def _ensure_doc_meta_schema(con: sqlite3.Connection) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS doc_meta (
        path TEXT PRIMARY KEY, logical_key TEXT, first_ts TEXT, last_ts TEXT,
        user_turns INTEGER, is_subagent_no_user INTEGER, turn_stamps TEXT,
        cwd_prefixes TEXT DEFAULT '[]')""")
    cols = {r[1] for r in con.execute('PRAGMA table_info("doc_meta")')}
    if "cwd_prefixes" not in cols:
        con.execute("ALTER TABLE doc_meta ADD COLUMN cwd_prefixes TEXT DEFAULT '[]'")


def _new_database(con):
    con.execute("""CREATE TABLE IF NOT EXISTS docs (
        path TEXT PRIMARY KEY, project TEXT, device TEXT, client TEXT, stamp TEXT,
        revision INTEGER, signature TEXT, owner TEXT, body TEXT)""")
    _ensure_doc_meta_schema(con)
    con.execute(f"PRAGMA user_version={_INDEX_SCHEMA}")
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(body, tokenize='trigram')")
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if not ("no such module" in msg and "fts5" in msg):
            raise


def _make_sqlite_busy_error() -> sqlite3.OperationalError:
    err = sqlite3.OperationalError("database is locked")
    err.sqlite_errorcode = getattr(sqlite3, "SQLITE_BUSY", 5)
    return err


def _try_lock_fd_once(fd: int, *, exclusive: bool) -> bool:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt

        class _OVERLAPPED(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.c_void_p),
                ("InternalHigh", ctypes.c_void_p),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.LockFileEx.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(_OVERLAPPED),
        ]
        k32.LockFileEx.restype = wintypes.BOOL
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
        ov = _OVERLAPPED(0, 0, 0, _WIN_GUARD_OFFSET_HIGH, None)
        flags = 0x00000001 | (0x00000002 if exclusive else 0)
        if k32.LockFileEx(handle, flags, 0, 1, 0, ctypes.byref(ov)):
            return True
        last_err = ctypes.get_last_error()
        if last_err in (33, 5, 32):
            return False
        raise OSError(errno.EACCES, f"LockFileEx failed: winerror={last_err}")
    import fcntl

    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return False
        raise


def _unlock_fd(fd: int) -> None:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt

        class _OVERLAPPED(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.c_void_p),
                ("InternalHigh", ctypes.c_void_p),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        with contextlib.suppress(OSError, ValueError):
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.UnlockFileEx.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.POINTER(_OVERLAPPED),
            ]
            k32.UnlockFileEx.restype = wintypes.BOOL
            handle = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
            ov = _OVERLAPPED(0, 0, 0, _WIN_GUARD_OFFSET_HIGH, None)
            k32.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(ov))
    else:
        import fcntl

        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)


def _acquire_fd_lock(fd: int, *, exclusive: bool, timeout_ms: int) -> None:
    deadline = time.monotonic() + max(0.0, timeout_ms / 1000.0)
    while True:
        if _try_lock_fd_once(fd, exclusive=exclusive):
            return
        if time.monotonic() >= deadline:
            raise _make_sqlite_busy_error()
        time.sleep(0.01)


def _unlock_and_close_fd(fd: int) -> None:
    try:
        _unlock_fd(fd)
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def _lock_index(index: Path, *, exclusive: bool, timeout_ms: int) -> int:
    """Windows 锁定索引高偏移区间。POSIX 锁定状态目录，避免 DrvFS 整文件锁与 SQLite 冲突。"""
    target = safe_path(index)
    st = regular(target)
    if os.name == "nt":
        guard = core.win_fs_path(target)
        flags = (os.O_RDWR if exclusive else os.O_RDONLY) | os.O_BINARY
    else:
        guard = target.parent
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(guard, flags)
    try:
        _acquire_fd_lock(fd, exclusive=exclusive, timeout_ms=timeout_ms)
        if not os.path.samestat(guard.lstat(), os.fstat(fd)) or not os.path.samestat(st, regular(target)):
            raise sqlite3.DatabaseError("index_changed_during_lock")
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextlib.contextmanager
def _exclusive_index_lock(index: Path, *, timeout_ms: int = WRITER_LOCK_TIMEOUT_MS) -> Iterator[None]:
    fd = _lock_index(index, exclusive=True, timeout_ms=timeout_ms)
    try:
        yield
    finally:
        _unlock_and_close_fd(fd)


class _GuardedReadonlyConnection(sqlite3.Connection):
    """绑定正式索引共享读锁全生命周期的只读 SQLite 连接，关闭连接后方释放操作系统共享锁。"""

    _guard_fd: int | None = None

    def _release_guard(self) -> None:
        fd = self._guard_fd
        if fd is not None:
            self._guard_fd = None
            _unlock_and_close_fd(fd)

    def close(self) -> None:
        super().close()
        self._release_guard()

    def __del__(self) -> None:
        with contextlib.suppress(BaseException):
            self._release_guard()


def _open_index_writer(index: Path) -> sqlite3.Connection:
    """在已持有排他协调锁前提下打开 DELETE 回滚日志模式的正式索引写连接。"""
    target = safe_path(index)
    fs_index = core.win_fs_path(target)
    before = regular(target)
    for ext in ("-wal", "-shm"):
        if os.path.lexists(fs_index.with_name(fs_index.name + ext)):
            raise sqlite3.DatabaseError("wal_sidecar_rejected")
    rflags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(fs_index, rflags)
    try:
        if not os.path.samestat(before, os.fstat(fd)):
            raise sqlite3.DatabaseError("index_changed_before_writer_open")
        hdr = os.read(fd, 100)
    finally:
        os.close(fd)
    if len(hdr) < 100 or hdr[:16] != b"SQLite format 3\x00":
        raise sqlite3.DatabaseError("invalid_sqlite_header")
    if hdr[18] == 2 or hdr[19] == 2:
        raise sqlite3.DatabaseError("wal_mode_index_rejected")
    con = sqlite3.connect(target.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=WRITER_LOCK_TIMEOUT_MS / 1000.0)
    try:
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA synchronous=FULL")
        con.execute("PRAGMA temp_store=MEMORY")
        mode_row = con.execute("PRAGMA journal_mode=DELETE").fetchone()
        if not mode_row or str(mode_row[0]).lower() != "delete":
            raise sqlite3.DatabaseError("unexpected_journal_mode")
    except BaseException:
        con.close()
        raise
    return con


def _same_project_copy(con, row, target):
    """必须同源、同键、同一正文。后续追加只接受从完整发言标题开始的新段落。"""
    if (row.get("revision") or target.get("revision") or row["kind"] != "项目"
            or row["project"] == target["project"]
            or make_path({**row, "project": target["project"]}) != target["path"]):
        return False
    pair = []
    for item in (row, target):
        found = con.execute("SELECT body FROM docs WHERE path=?", (item["path"],)).fetchone()
        if not found or fingerprint(found[0].encode("utf8")) != item["sha256"]:
            return False
        title, sep, rest = found[0].partition("\n\n")
        label = f"项目 `{item['project']}`　"
        if not sep or not rest.startswith(label):
            return False
        pair.append(title + sep + rest[len(label):])
    old, new = pair
    if old == new:
        return True
    return bool(old.endswith("\n") and new.startswith(old) and re.match(
        r"\n## (?:时间未知|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:[+-]\d\d:\d\d)?)"
        r"　(?:用户|助手|子代理输入|子代理回执|执行摘要)\n\n(?=\S)", new[len(old):]))


def _index_reclassifications(con, docs, *, owner_name: str | None = None, probe=False):
    """逐边回读后还须到达可见的现行终点。环路、缺件、异文及其上游一律保持可见；仅更新实际变化的修订位。"""
    resolved = {}
    desired_revs: dict[str, int] = {}
    for path, row in docs.items():
        if row.get("revision"):
            continue
        if "reclassified_to" not in row:
            desired_revs[path] = 0
            continue
        trail = set()
        current = path
        while current not in resolved and current not in trail:
            here = docs[current]
            if "reclassified_to" not in here:
                resolved[current] = True
                break
            trail.add(current)
            target = here["reclassified_to"]
            if not isinstance(target, str) or target not in docs or not _same_project_copy(con, here, docs[target]):
                break
            current = target
        for name in trail:
            resolved[name] = resolved.get(current, False)
        # 2 表示可重新核对的项目旧副本，1 保留给原有历史修订。
        desired_revs[path] = 2 if resolved[path] else 0
    if owner_name is not None:
        existing_revs = dict(
            con.execute("SELECT path, revision FROM docs WHERE owner=? AND revision IN (0, 2)", (owner_name,)).fetchall()
        )
    else:
        existing_revs = dict(con.execute("SELECT path, revision FROM docs WHERE revision IN (0, 2)").fetchall())
    for path, cur_rev in existing_revs.items():
        target_rev = desired_revs.get(path, 0 if cur_rev == 2 else cur_rev)
        if cur_rev != target_rev:
            if probe:
                return True
            con.execute("UPDATE docs SET revision=? WHERE path=?", (target_rev, path))
    return False


def _remote_body_preserved(db, rowid, raw, root, revisions):
    """接收端可能错过若干次追加。新正文或同一文档的已核实修订须保留上次读到的全文。"""
    previous, = db.execute("SELECT body FROM docs WHERE rowid=?", (rowid,)).fetchone()
    old = previous.encode("utf8")
    if raw.startswith(old):
        return True
    for version in revisions:
        data = read_bytes(root / version["path"], cloud=True)
        if data.startswith(old) and fingerprint(data) == version["sha256"]:
            return True
    return False


def _index_records(con):
    return {p: (rowid, sign, name) for p, rowid, sign, name in
            con.execute("SELECT path,rowid,signature,owner FROM docs")}


def _update_database(con, cfg, root, issues, force, *, state, probe=False, prior=None, budget_checker=None):
    # 变动或新增的记录须完整核验。某条记录暂缺时保留上次已核验内容。
    source = owner(cfg)
    has_meta_table = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone()
    )
    if probe and not has_meta_table:
        return None
    if not probe:
        _ensure_doc_meta_schema(con)
    elif not bool(
        {r[1] for r in con.execute('PRAGMA table_info("doc_meta")')} >= {"cwd_prefixes"}
    ):
        return None
    local_docs_lookup = load_local_docs(state)
    previous_db, known = prior if prior is not None else (con, _index_records(con))
    generations = {}
    document_counts = {}
    document_bytes = {}
    names = set(_sources(cfg))
    old_sources = {name for _, _, name in known.values()}
    # 已核验但尚无正文的设备不会出现在 docs 中，显式重建也不签发回执。
    confirmed, confirmed_counts, confirmed_bytes, was_current = _last_index_progress(state)
    old_sources.update(confirmed)
    if source not in names and os.path.lexists(core.win_fs_path(_checkpoint(state, cfg))):
        old_sources.add(source)
    if old_sources - names:
        issues.append("unavailable_manifest")
        if force:
            return {}, {}, {}
    have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
    readback = {}
    for name in sorted(names, key=lambda key: (key != source, key)):
        try:
            ledger = load_ledger(cfg, name, required=True)
        except (ValueError, TypeError, KeyError, OSError, RecursionError):
            issues.append("invalid_manifest")
            continue
        if name == source:
            readback = ledger["readback"]
            if readback.keys() - names and "unavailable_manifest" not in issues:
                issues.append("unavailable_manifest")
                if force:
                    return {}, {}, {}
            if not _can_publish(state, cfg, ledger, issues, readonly=True, prior=previous_db):
                continue
        docs = ledger["docs"]
        if len(docs) < confirmed_counts.get(name, 0):
            # 清单只增不删。正式库丢失或损坏时，仍能识别退回非空子集的清单。
            issues.append("remote_manifest_regressed" if name != source else "owner_manifest_regressed")
            continue
        if not docs:
            # 即使旧库不可读，先前的非空代次仍可证实该来源不应退回空清单。
            empty = _generation(ledger)
            if confirmed.get(name, empty) != empty or readback.get(name, empty) != empty:
                issues.append("remote_manifest_regressed" if name != source else "owner_manifest_regressed")
                continue
        previous = {p for p, (_, _, s) in known.items() if s == name}
        if name == source:
            with contextlib.suppress(OSError, ValueError):
                previous = previous - pending_paths(state)
        complete = previous.issubset(docs)
        if not complete:
            issues.append("partial_manifest")
        revisions = {}
        if previous and name != source and not probe:
            for item in docs.values():
                if item.get("revision"):
                    rel = make_path({**item, "revision": False})
                    revisions.setdefault(rel, []).append(item)

        def prefetch(pair):
            rel, row = pair
            try:
                p = root / rel
                st = regular(p, cloud=True)
                signature = digest(json.dumps(row, sort_keys=True), st.st_size, st.st_mtime_ns,
                                   st.st_ctime_ns, st.st_ino, st.st_dev)
                old = known.get(rel)
                raw = None
                if (not probe and st.st_size <= 1024 * 1024 and
                        (not old or force or old[1] != signature)):
                    raw = read_bytes(p, limit=1024 * 1024, cloud=True)
                return rel, row, signature, raw, st.st_size
            except (OSError, ValueError, TypeError, RecursionError, KeyError):
                return rel, row, None, None, 0

        # 文件系统读回可并行。数据库始终由单一线程按清单顺序更新。
        longest = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            source_rows = iter(docs.items())
            while group := list(islice(source_rows, 12)):
                if not probe and budget_checker is not None:
                    budget_checker()
                for rel, row, signature, raw, size in pool.map(prefetch, group):
                    try:
                        if not signature:
                            raise ValueError("missing_cloud_document")
                        # 同一路径复用已有修订时，总字节数可能下降。现行正文及其修订的最大长度不会因此缩减。
                        path = make_path({**row, "revision": False}) if row.get("revision") else rel
                        longest[path] = max(longest.get(path, 0), size)
                        old = known.get(rel)
                        if old and not force and old[1] == signature:
                            continue
                        if probe:
                            return None
                        if raw is None:
                            raw = read_bytes(root / rel, cloud=True)
                        if len(raw) != size or fingerprint(raw) != row["sha256"]:
                            raise ValueError("unverified_cloud_document")
                        if (old and name != source and old[1] != signature
                                and not _remote_body_preserved(previous_db, old[0], raw, root, revisions.get(rel, ()))):
                            issues.append("remote_manifest_regressed")
                            complete = False
                            continue
                        body = raw.decode("utf8")
                        rev_int = int(bool(row.get("revision")))
                        loc_prefixes = (local_docs_lookup.get(rel) or {}).get("cwd_prefixes") or ()
                        meta_row = _extract_doc_meta_row(
                            rel, row["project"], row["device"], row["client"], row["stamp"], rev_int, body,
                            cwd_prefixes=loc_prefixes,
                        )
                    except (OSError, ValueError, TypeError, RecursionError, KeyError):
                        issues.append("unverified_cloud_document")
                        complete = False
                        continue

                    if old and prior is None:
                        old_rowid = old[0]
                        prev_row = con.execute(
                            "SELECT project,device,client,stamp,revision,owner,body FROM docs WHERE rowid=?",
                            (old_rowid,),
                        ).fetchone()
                        if (prev_row and prev_row[4] == 2 and not rev_int
                                and "reclassified_to" in row and prev_row[6] == body):
                            rev_int = 2
                        if (
                            prev_row is not None
                            and prev_row
                            == (row["project"], row["device"], row["client"], row["stamp"], rev_int, name, body)
                        ):
                            con.execute("UPDATE docs SET signature=? WHERE rowid=?", (signature, old_rowid))
                            con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?)", meta_row)
                        else:
                            body_changed = prev_row is None or prev_row[6] != body
                            con.execute(
                                "UPDATE docs SET project=?,device=?,client=?,stamp=?,revision=?,signature=?,owner=?,body=? WHERE rowid=?",
                                (row["project"], row["device"], row["client"], row["stamp"], rev_int, signature, name, body, old_rowid),
                            )
                            con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?)", meta_row)
                            if have_fts and body_changed:
                                con.execute("DELETE FROM words WHERE rowid=?", (old_rowid,))
                                con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (old_rowid, body))
                    else:
                        cursor = con.execute(
                            "INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)",
                            (rel, row["project"], row["device"], row["client"], row["stamp"], rev_int, signature, name, body),
                        )
                        con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?)", meta_row)
                        if have_fts:
                            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (cursor.lastrowid, body))
        if complete:
            byte_floor = sum(longest.values())
            if (name != source and len(previous) < confirmed_counts.get(name, 0)
                    and byte_floor < confirmed_bytes.get(name, 0)):
                issues.append("remote_manifest_regressed")
                continue
            if not probe or not was_current:
                if _index_reclassifications(con, docs, owner_name=name, probe=probe):
                    return None
            generations[name] = _generation(ledger)
            document_counts[name] = len(docs)
            document_bytes[name] = byte_floor
    if probe:
        missing_one = con.execute(
            "SELECT 1 FROM docs d LEFT JOIN doc_meta m ON d.path=m.path WHERE m.path IS NULL LIMIT 1"
        ).fetchone()
        if missing_one is not None:
            return None
    else:
        last_path = ""
        while True:
            rows_batch = con.execute(
                "SELECT d.path, d.project, d.device, d.client, d.stamp, d.revision, d.rowid "
                "FROM docs d LEFT JOIN doc_meta m ON d.path=m.path "
                "WHERE m.path IS NULL AND d.path > ? ORDER BY d.path LIMIT 64",
                (last_path,),
            ).fetchall()
            if not rows_batch:
                break
            if budget_checker is not None:
                budget_checker()
            for mrow in rows_batch:
                is_hist_rev = 1 if mrow[5] == 1 else 0
                body, = con.execute("SELECT body FROM docs WHERE rowid=?", (mrow[6],)).fetchone()
                loc_prefixes = (local_docs_lookup.get(mrow[0]) or {}).get("cwd_prefixes") or ()
                con.execute(
                    "INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?)",
                    _extract_doc_meta_row(*mrow[:5], is_hist_rev, body, cwd_prefixes=loc_prefixes),
                )
                last_path = mrow[0]
    return generations, document_counts, document_bytes


def publish_readback(state, cfg, ack, issues):
    """仅在完整索引及其代次均已提交后，确认本机读到的其他设备清单。"""
    src = owner(cfg)
    ledger = load_ledger(cfg, src)
    if ledger["readback"] != ack and _can_publish(state, cfg, ledger, issues):
        _publish(state, cfg, {**ledger, "readback": ack}, ledger)


def _state_owner_digest(state: Path) -> str:
    return digest("history-state", os.path.normcase(str(safe_path(state))))


class _VerifiedSlot(NamedTuple):
    directory: os.stat_result
    members: dict[str, os.stat_result]


def _validate_managed_slot_dir(
    state: Path,
    slot_name: str,
    allowed_members: frozenset[str],
    purpose: str,
    error_code: str,
    *,
    expected_library: str = "",
) -> tuple[Path, _VerifiedSlot | None]:
    """核验受管目录的归属，记录目录和成员的文件身份，拒绝链接及未登记成员。"""
    safe_state = safe_path(state)
    slot = core.strip_win_extended_drive(safe_state / slot_name)
    fs_slot = core.win_fs_path(slot)
    if not os.path.lexists(fs_slot):
        return slot, None
    st = fs_slot.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or core.is_reparse_or_link(slot):
        raise ValueError(error_code)
    if os.name != "nt" and hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise ValueError(error_code)
    members = list(fs_slot.iterdir())
    names = {m.name for m in members}
    if "owner.json" not in names or not names.issubset(allowed_members):
        raise ValueError(error_code)
    identities = {}
    for member in members:
        clean_m = core.strip_win_extended_drive(member)
        if core.is_reparse_or_link(clean_m):
            raise ValueError(error_code)
        try:
            identities[member.name] = regular(clean_m)
        except (OSError, ValueError):
            raise ValueError(error_code) from None
    try:
        owner_meta = read_json(slot / "owner.json", max_bytes=16384)
    except (OSError, ValueError, TypeError):
        raise ValueError(error_code) from None
    rec_lib = str(owner_meta.get("library") or "")
    if (
        owner_meta.get("schema") != 1
        or owner_meta.get("purpose") != purpose
        or owner_meta.get("state_id") != _state_owner_digest(safe_state)
        or rec_lib != expected_library
    ):
        raise ValueError(error_code)
    return slot, _VerifiedSlot(st, identities)


def _require_slot_member(slot: Path, verified: _VerifiedSlot, name: str, error_code: str) -> None:
    """再次核对目录和指定成员，原先不存在的文件也不能被同名文件替换。"""
    try:
        if not os.path.samestat(verified.directory, core.win_fs_path(slot).lstat()) or core.is_reparse_or_link(slot):
            raise ValueError(error_code)
        member = slot / name
        expected = verified.members.get(name)
        if expected is None:
            if os.path.lexists(core.win_fs_path(member)):
                raise ValueError(error_code)
        elif core.is_reparse_or_link(member) or not os.path.samestat(expected, regular(member)):
            raise ValueError(error_code)
    except (OSError, ValueError):
        raise ValueError(error_code) from None


def _clear_verified_slot_dir(slot: Path, verified: _VerifiedSlot, error_code: str, *, remove_dir: bool) -> None:
    fs_slot = core.win_fs_path(slot)
    _require_slot_member(slot, verified, "owner.json", error_code)
    if {path.name for path in fs_slot.iterdir()} != verified.members.keys():
        raise ValueError(error_code)
    for name in sorted(verified.members, key=lambda s: (s == "owner.json", s)):
        if name == "owner.json" and not remove_dir:
            continue
        _require_slot_member(slot, verified, name, error_code)
        (fs_slot / name).unlink()
    if remove_dir:
        if not os.path.samestat(verified.directory, fs_slot.lstat()):
            raise ValueError(error_code)
        fs_slot.rmdir()


def _recover_or_prepare_staging(state: Path, cfg: dict | None, *, prepare: bool) -> Path:
    exp_lib = str((cfg or {}).get("library") or "")
    slot, verified = _validate_managed_slot_dir(
        state,
        _STAGING_DIR_NAME,
        _STAGING_ALLOWED_MEMBERS,
        "cae-history-reindex",
        "unsafe_staging",
        expected_library=exp_lib,
    )
    if verified is not None:
        _clear_verified_slot_dir(slot, verified, "unsafe_staging", remove_dir=not prepare)
    if prepare:
        fs_slot = core.win_fs_path(slot)
        if verified is None:
            fs_slot.mkdir(mode=0o700, parents=True, exist_ok=False)
        elif os.name != "nt":
            with contextlib.suppress(OSError):
                os.chmod(fs_slot, 0o700)
        owner_payload = {
            "schema": 1,
            "purpose": "cae-history-reindex",
            "state_id": _state_owner_digest(state),
            "library": exp_lib,
            "operation_id": secrets.token_hex(8),
            "created_at": now(),
        }
        save(slot / "owner.json", owner_payload, state=state)
    return slot


def _quarantine_corrupt_index(state: Path, cfg: dict | None, index: Path) -> Path:
    exp_lib = str((cfg or {}).get("library") or "")
    slot, verified = _validate_managed_slot_dir(
        state,
        _QUARANTINE_DIR_NAME,
        _QUARANTINE_ALLOWED_MEMBERS,
        "cae-history-quarantine",
        "unsafe_quarantine",
        expected_library=exp_lib,
    )
    fs_slot = core.win_fs_path(slot)
    if verified is None:
        fs_slot.mkdir(mode=0o700, parents=True, exist_ok=False)
        verified = _VerifiedSlot(fs_slot.lstat(), {})
    _require_slot_member(slot, verified, "owner.json", "unsafe_quarantine")
    owner_payload = {
        "schema": 1,
        "purpose": "cae-history-quarantine",
        "state_id": _state_owner_digest(state),
        "library": exp_lib,
        "quarantined_at": now(),
    }
    save(slot / "owner.json", owner_payload, state=state)
    q_target = slot / "index.sqlite3"
    fs_q = core.win_fs_path(q_target)
    regular(index)
    _require_slot_member(slot, verified, "index.sqlite3", "unsafe_quarantine")
    os.replace(core.win_fs_path(index), fs_q)
    return q_target


def _replace_with_bounded_retry(src: Path, dst: Path) -> None:
    core._ensure_safe_parent(dst, dir_mode=0o700)
    fs_src = core.win_fs_path(src)
    fs_dst = core.win_fs_path(dst)
    delays = (0.02, 0.05, 0.12, 0.0)
    for idx_d, delay in enumerate(delays):
        try:
            os.replace(fs_src, fs_dst)
            return
        except PermissionError as exc:
            if (
                os.name == "nt"
                and getattr(exc, "winerror", None) in (5, 32)
                and idx_d + 1 < len(delays)
            ):
                time.sleep(delay)
                continue
            raise


def _has_index_sidecar(index: Path) -> bool:
    fs = core.win_fs_path(index)
    return any(os.path.lexists(fs.with_name(fs.name + suffix)) for suffix in ("-journal", "-wal", "-shm"))


def _index_identity(index: Path) -> list[int]:
    st = regular(index)
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def _require_index_identity(index: Path, expected: list[int] | None) -> None:
    actual = _index_identity(index) if os.path.lexists(core.win_fs_path(index)) else None
    if actual != expected:
        raise sqlite3.DatabaseError("index_changed_during_update")


def _reject_if_wal_state(index: Path) -> None:
    """若正式索引路径存在 -wal/-shm 旁文件或自身处于 WAL 文件头模式，封闭拒绝以防遗留 WAL 污染新库。"""
    target = safe_path(index)
    fs_index = core.win_fs_path(target)
    for ext in ("-wal", "-shm"):
        if os.path.lexists(fs_index.with_name(fs_index.name + ext)):
            raise sqlite3.DatabaseError("wal_sidecar_rejected")
    if os.path.lexists(fs_index):
        before = regular(target)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(fs_index, flags)
        try:
            if not os.path.samestat(before, os.fstat(fd)):
                raise sqlite3.DatabaseError("index_changed_during_verify")
            hdr = os.read(fd, 100)
            if hdr.startswith(b"SQLite format 3\x00") and 2 in hdr[18:20]:
                raise sqlite3.DatabaseError("wal_mode_index_rejected")
        finally:
            os.close(fd)


def recover_index_state(
    state: Path,
    cfg: dict | None,
    issues: list[str] | None = None,
    *,
    side: str | None = None,
    scheduled: bool = False,
    strict_staging: bool = False,
) -> None:
    """在持有 history.lock 写锁后、任何不可变读取前，恢复中断发布、回收本模块受管暂存并回滚正式库热日志。"""
    safe_state = safe_path(state)
    if not os.path.lexists(core.win_fs_path(safe_state)):
        return
    core.clean_sqlite_snapshot_workspace(safe_state / ".ext-sqlite-snap")

    index = index_db_path(safe_state)
    fs_index = core.win_fs_path(index)
    pub_intent = safe_path(safe_state / _PUBLISH_INTENT_NAME)
    fs_intent = core.win_fs_path(pub_intent)
    exp_lib = str((cfg or {}).get("library") or "")

    try:
        _reject_if_wal_state(index)
    except sqlite3.DatabaseError:
        if strict_staging:
            raise
        if issues is not None and "index_unreadable" not in issues:
            issues.append("index_unreadable")
        return

    if os.path.lexists(fs_intent):
        regular(pub_intent)
        intent_meta = read_json(pub_intent, max_bytes=16384)
        rec_lib = str(intent_meta.get("library") or "")
        if (
            intent_meta.get("schema") != 1
            or intent_meta.get("purpose") != "cae-history-index-publish"
            or intent_meta.get("state_id") != _state_owner_digest(safe_state)
            or rec_lib != exp_lib
            or intent_meta.get("phase") != "quarantining"
            or _has_index_sidecar(index)
        ):
            raise ValueError("index_unreadable")
        old_file = intent_meta.get("old_file")
        if not os.path.lexists(fs_index) or _index_identity(index) != old_file:
            q_slot, q_exists = _validate_managed_slot_dir(
                safe_state,
                _QUARANTINE_DIR_NAME,
                _QUARANTINE_ALLOWED_MEMBERS,
                "cae-history-quarantine",
                "unsafe_quarantine",
                expected_library=exp_lib,
            )
            q_db = q_slot / "index.sqlite3"
            if not q_exists or not os.path.lexists(core.win_fs_path(q_db)) or _index_identity(q_db) != old_file:
                raise ValueError("unsafe_quarantine")
            if not os.path.lexists(fs_index):
                _replace_with_bounded_retry(q_db, index)
        fs_intent.unlink()

    try:
        _recover_or_prepare_staging(safe_state, cfg, prepare=False)
    except ValueError as exc:
        if strict_staging:
            raise
        if issues is not None and str(exc) not in issues:
            issues.append(str(exc))

    fs_journal = fs_index.with_name(fs_index.name + "-journal")
    if os.path.lexists(fs_journal):
        if not os.path.lexists(fs_index):
            raise sqlite3.DatabaseError("orphan_index_sidecar")
        jst = regular(index.with_name(index.name + "-journal"))
        check_storage_budget(
            safe_state,
            cfg,
            side=side,
            required_bytes=jst.st_size + 4 * 1024 * 1024,
            is_rebuild=False,
            scheduled=scheduled,
        )
        with _exclusive_index_lock(index):
            journal = index.with_name(index.name + "-journal")
            if not os.path.samestat(jst, regular(journal)):
                raise sqlite3.DatabaseError("index_journal_changed")
            con = _open_index_writer(index)
            try:
                # SQLite 首次读取时先完成热日志回滚。未刷出脏页的中断可能仍留下冷日志。
                if con.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                    raise sqlite3.DatabaseError("recovered_index_corrupt")
                if os.path.lexists(fs_journal):
                    # 只让 SQLite 在排他事务内复用并收尾同一日志，不按日志头判断或手动删除。
                    con.execute("BEGIN EXCLUSIVE")
                    if not os.path.samestat(jst, regular(journal)):
                        raise sqlite3.DatabaseError("index_journal_changed")
                    version, = con.execute("PRAGMA user_version").fetchone()
                    con.execute(f"PRAGMA user_version={version}")
                    con.execute("ROLLBACK")
            finally:
                con.close()
        if os.path.lexists(fs_journal):
            raise sqlite3.DatabaseError("hot_journal_not_cleared")


def _estimate_cloud_payload_bytes(
    cfg: dict,
    root: Path,
    *,
    existing_conn: sqlite3.Connection | None = None,
) -> int:
    """流式统计云盘待写入或全量重建涉及的 Markdown 字节规模，不把全文加载至内存。"""
    known_sigs: dict[str, str] = {}
    if existing_conn is not None:
        known_sigs = {
            p: sig for p, sig in existing_conn.execute("SELECT path, signature FROM docs")
        }
    total_bytes = 0
    for name in _sources(cfg):
        try:
            ledger = load_ledger(cfg, name)
        except (ValueError, TypeError, KeyError, OSError, RecursionError):
            continue
        for rel, row in ledger["docs"].items():
            try:
                st = regular(root / rel, cloud=True)
            except (OSError, ValueError):
                continue
            if existing_conn is not None:
                sig = digest(
                    json.dumps(row, sort_keys=True),
                    st.st_size,
                    st.st_mtime_ns,
                    st.st_ctime_ns,
                    st.st_ino,
                    st.st_dev,
                )
                if known_sigs.get(rel) == sig:
                    continue
                if rel in known_sigs:
                    old = existing_conn.execute("SELECT LENGTH(CAST(body AS BLOB)) FROM docs WHERE path=?", (rel,)).fetchone()
                    total_bytes += old[0]
            total_bytes += st.st_size
    if existing_conn is not None:
        has_meta = bool(
            existing_conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone()
        )
        if not has_meta:
            row_sum = existing_conn.execute(
                "SELECT COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) FROM docs"
            ).fetchone()
            total_bytes += int(row_sum[0] or 0)
    return total_bytes


def load_local_docs(state: Path) -> dict[str, dict]:
    target = safe_path(state / _LOCAL_DOCS_REL)
    if not os.path.lexists(core.win_fs_path(target)):
        return {}
    try:
        payload = read_json(target, max_bytes=MAX_DOCUMENT)
    except (OSError, ValueError, TypeError):
        return {}
    docs = payload.get("docs")
    return dict(docs) if (payload.get("schema") == 1 and isinstance(docs, dict)) else {}


def save_local_docs(state: Path, docs: dict[str, dict]) -> None:
    target = safe_path(state / _LOCAL_DOCS_REL)
    core.atomic_write_json(target, {"schema": 1, "docs": docs}, reject_hardlink=True, dir_mode=0o700)


def ensure_local_index_db(state: Path) -> Path:
    """确保本机 index/history.db 存在且初始化为 DELETE 回滚日志模式的 FTS5 索引库。"""
    db_path = index_db_path(state)
    fs_db = core.win_fs_path(db_path)
    if os.path.lexists(fs_db):
        _reject_if_wal_state(db_path)
        return db_path
    core._ensure_safe_parent(db_path, dir_mode=0o700)
    tmp_db = db_path.with_name(f".init-{secrets.token_hex(6)}.db")
    fs_tmp = core.win_fs_path(tmp_db)
    core.write_new_bytes(tmp_db, b"", dir_mode=0o700)
    try:
        con = sqlite3.connect(tmp_db.as_uri() + "?mode=rw", uri=True)
        try:
            con.execute("PRAGMA trusted_schema=OFF")
            con.execute("PRAGMA journal_mode=DELETE")
            con.execute("PRAGMA synchronous=FULL")
            con.execute("PRAGMA temp_store=MEMORY")
            _new_database(con)
            con.commit()
        finally:
            con.close()
        if not os.path.lexists(fs_db):
            _replace_with_bounded_retry(tmp_db, db_path)
    finally:
        if os.path.lexists(fs_tmp):
            with contextlib.suppress(OSError):
                fs_tmp.unlink()
    return db_path


def ensure_state_layout(state: Path) -> None:
    """确保本机状态目录五项核心受审结构（pending/、archive/、excluded_seen.json、watermarks.json、index/history.db）就绪。"""
    safe_state = safe_path(state)
    for sub in ("pending", "archive", "state", "index"):
        dpath = safe_path(safe_state / sub)
        core.win_fs_path(dpath).mkdir(mode=0o700, parents=True, exist_ok=True)
    wm_path = safe_path(safe_state / _WATERMARKS_REL)
    if not os.path.lexists(core.win_fs_path(wm_path)):
        save_watermarks(safe_state, 0, 0, [])
    excl_path = safe_path(safe_state / _EXCLUDED_SEEN_REL)
    if not os.path.lexists(core.win_fs_path(excl_path)):
        lock_file = safe_path(safe_state / "state" / "excluded_seen.lock")
        with core.advisory_file_lock(lock_file, dir_mode=0o700):
            if not os.path.lexists(core.win_fs_path(excl_path)):
                core.atomic_write_json(excl_path, {"schema": 1, "entries": {}}, reject_hardlink=True, dir_mode=0o700)
    ensure_local_index_db(safe_state)


def store_local_archive_doc(
    state: Path,
    cfg: dict | None,
    doc_id: str,
    item: dict,
    body: str,
) -> tuple[dict, bool]:
    """将已脱敏可见对话归档写入本机 archive/ 与 local_docs.json，返回 (元数据记录, 是否发生新增或内容更新)。"""
    raw = body.encode("utf-8")
    if len(raw) > MAX_DOCUMENT:
        raise ValueError("document_oversize")
    sha = fingerprint(raw)
    archive_file = safe_path(state / "archive" / doc_id)
    archive_root = safe_path(state / "archive")
    if not archive_file.is_relative_to(archive_root):
        raise ValueError("outside_local_archive")
    cwd_cands = item.get("_cwd_candidates") or ()
    prefix_tokens = compute_cwd_prefix_tokens(cwd_cands)
    own_name = owner(cfg) if (isinstance(cfg, dict) and cfg.get("device") and cfg.get("side")) else "local-host"
    clean_info = {
        "path": doc_id,
        "project": str(item.get("project") or "unassigned"),
        "device": str(item.get("device") or (cfg or {}).get("device") or "local"),
        "side": str(item.get("side") or (cfg or {}).get("side") or "win"),
        "client": str(item.get("client") or "codex"),
        "stamp": str(item.get("stamp") or ""),
        "month": str(item.get("month") or "未知时间"),
        "key": str(item.get("key") or _path_session_key(doc_id) or doc_id),
        "revision": bool(item.get("revision", False)),
        "sha256": sha,
        "owner": own_name,
        "cwd_prefixes": prefix_tokens,
    }
    if item.get("kind"):
        clean_info["kind"] = item["kind"]

    docs_map = load_local_docs(state)
    prev = docs_map.get(doc_id)
    fs_arch = core.win_fs_path(archive_file)
    if (
        prev is not None
        and prev.get("sha256") == sha
        and prev.get("cwd_prefixes") == prefix_tokens
        and os.path.lexists(fs_arch)
    ):
        return clean_info, False

    if (
        prev is not None
        and prev.get("sha256") != sha
        and not clean_info["revision"]
        and os.path.lexists(fs_arch)
        and clean_info.get("kind") in ("项目", "独立对话", "待确认项目")
    ):
        with contextlib.suppress(OSError, ValueError):
            prev_bytes = read_bytes(archive_file)
            if not raw.startswith(prev_bytes) and fingerprint(prev_bytes) == prev.get("sha256"):
                rev_item = {**prev, "revision": True, "sha256": prev["sha256"]}
                rev_rel = make_path(rev_item)
                rev_target = safe_path(state / "archive" / rev_rel)
                if rev_target.is_relative_to(archive_root) and not os.path.lexists(core.win_fs_path(rev_target)):
                    core.atomic_write_bytes(rev_target, prev_bytes, reject_hardlink=True, dir_mode=0o700)
                docs_map[rev_rel] = {**rev_item, "path": rev_rel}

    core.atomic_write_bytes(archive_file, raw, reject_hardlink=True, dir_mode=0o700)
    docs_map[doc_id] = clean_info
    save_local_docs(state, docs_map)
    return clean_info, True


def _upsert_doc_into_conn(con: sqlite3.Connection, doc_id: str, rec: dict, body: str, *, have_fts: bool) -> None:
    rev_int = int(bool(rec.get("revision")))
    sig = digest(doc_id, rec.get("sha256", ""), rec.get("stamp", ""), rev_int)
    own_name = str(rec.get("owner") or "local-host")
    cwd_prefixes = rec.get("cwd_prefixes") or ()
    meta_row = _extract_doc_meta_row(
        doc_id,
        str(rec.get("project") or "unassigned"),
        str(rec.get("device") or "local"),
        str(rec.get("client") or "codex"),
        str(rec.get("stamp") or ""),
        rev_int,
        body,
        cwd_prefixes=cwd_prefixes,
    )
    old = con.execute("SELECT rowid, body FROM docs WHERE path=?", (doc_id,)).fetchone()
    if old is not None:
        old_rowid, old_body = old
        body_changed = old_body != body
        con.execute(
            "UPDATE docs SET project=?,device=?,client=?,stamp=?,revision=?,signature=?,owner=?,body=? WHERE rowid=?",
            (
                str(rec.get("project") or "unassigned"),
                str(rec.get("device") or "local"),
                str(rec.get("client") or "codex"),
                str(rec.get("stamp") or ""),
                rev_int,
                sig,
                own_name,
                body,
                old_rowid,
            ),
        )
        con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?)", meta_row)
        if have_fts and body_changed:
            con.execute("DELETE FROM words WHERE rowid=?", (old_rowid,))
            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (old_rowid, body))
    else:
        cur = con.execute(
            "INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)",
            (
                doc_id,
                str(rec.get("project") or "unassigned"),
                str(rec.get("device") or "local"),
                str(rec.get("client") or "codex"),
                str(rec.get("stamp") or ""),
                rev_int,
                sig,
                own_name,
                body,
            ),
        )
        con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?)", meta_row)
        if have_fts:
            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (cur.lastrowid, body))


def upsert_index_single_or_batch(
    state: Path,
    records: list[tuple[str, dict, str]],
    *,
    lock_timeout_ms: int = 400,
) -> None:
    """对本机 index/history.db 执行受排他锁保护的单文档或批量 UPSERT（含 FTS5 词表同步）。"""
    if not records:
        ensure_local_index_db(state)
        return
    db_path = ensure_local_index_db(state)
    with _exclusive_index_lock(db_path, timeout_ms=lock_timeout_ms):
        con = _open_index_writer(db_path)
        try:
            con.execute("BEGIN IMMEDIATE")
            _ensure_doc_meta_schema(con)
            have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
            for doc_id, rec, body in records:
                _upsert_doc_into_conn(con, doc_id, rec, body, have_fts=have_fts)
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                with contextlib.suppress(sqlite3.Error):
                    con.execute("ROLLBACK")
            raise
        finally:
            con.close()


def _load_records_for_doc_ids(state: Path, doc_ids: list[str], fallback_map: dict[str, tuple[dict, str]] | None = None) -> list[tuple[str, dict, str]]:
    docs_map = load_local_docs(state)
    archive_root = safe_path(state / "archive")
    loaded: list[tuple[str, dict, str]] = []
    for did in doc_ids:
        if fallback_map and did in fallback_map:
            rec, body = fallback_map[did]
            loaded.append((did, rec, body))
            continue
        rec = docs_map.get(did)
        arch_file = safe_path(archive_root / did)
        if not arch_file.is_relative_to(archive_root) or not os.path.lexists(core.win_fs_path(arch_file)):
            if rec is None:
                continue
            raise ValueError("missing_local_archive_doc")
        body = read_bytes(arch_file).decode("utf-8")
        if rec is None:
            rec = {
                "path": did,
                "project": "unassigned",
                "device": "local",
                "client": "codex",
                "stamp": "",
                "revision": False,
                "sha256": fingerprint(body.encode("utf-8")),
                "owner": "local-host",
                "cwd_prefixes": [],
            }
        loaded.append((did, rec, body))
    return loaded


def record_capture_and_upsert(
    state: Path,
    cfg: dict | None,
    doc_id: str,
    item: dict,
    body: str,
    *,
    force_capture_advance: bool = False,
    lock_timeout_ms: int = 400,
) -> dict:
    """采集文档写入本机 archive/ 后立即对 index/history.db 执行单文档 UPSERT；遇 SQLITE_BUSY 如实标记 dirty_doc_ids。"""
    rec, changed = store_local_archive_doc(state, cfg, doc_id, item, body)
    wm = load_watermarks(state)
    if changed or force_capture_advance:
        new_capture_gen = wm["capture_gen"] + 1
        target_ids = list(dict.fromkeys([*wm["dirty_doc_ids"], doc_id]))
    else:
        new_capture_gen = wm["capture_gen"]
        target_ids = list(dict.fromkeys(wm["dirty_doc_ids"]))

    if not target_ids and wm["index_gen"] >= new_capture_gen:
        ensure_local_index_db(state)
        return {
            "capture_gen": wm["capture_gen"],
            "index_gen": wm["index_gen"],
            "dirty_doc_ids": [],
            "local_capture_ok": True,
            "local_index_ok": True,
            "changed": False,
        }

    try:
        batch = _load_records_for_doc_ids(state, target_ids, fallback_map={doc_id: (rec, body)})
        upsert_index_single_or_batch(state, batch, lock_timeout_ms=lock_timeout_ms)
        saved_wm = save_watermarks(state, new_capture_gen, new_capture_gen, [])
        return {
            "capture_gen": saved_wm["capture_gen"],
            "index_gen": saved_wm["index_gen"],
            "dirty_doc_ids": list(saved_wm["dirty_doc_ids"]),
            "local_capture_ok": True,
            "local_index_ok": is_local_index_ok(saved_wm),
            "changed": changed,
        }
    except (sqlite3.Error, OSError, ValueError) as exc:
        err_reason = classify_index_failure(exc)
        saved_wm = save_watermarks(state, new_capture_gen, wm["index_gen"], target_ids)
        return {
            "capture_gen": saved_wm["capture_gen"],
            "index_gen": saved_wm["index_gen"],
            "dirty_doc_ids": list(saved_wm["dirty_doc_ids"]),
            "local_capture_ok": True,
            "local_index_ok": is_local_index_ok(saved_wm),
            "changed": changed,
            "index_error": err_reason,
        }


def drain_dirty_index_docs(
    state: Path,
    cfg: dict | None = None,
    *,
    lock_timeout_ms: int = WRITER_LOCK_TIMEOUT_MS,
) -> dict:
    """重放排空 state/watermarks.json 中的 dirty_doc_ids 并将 index_gen 追平 capture_gen。"""
    wm = load_watermarks(state)
    dirty = list(wm["dirty_doc_ids"])
    if not dirty and wm["index_gen"] >= wm["capture_gen"]:
        ensure_local_index_db(state)
        return {
            "capture_gen": wm["capture_gen"],
            "index_gen": wm["index_gen"],
            "dirty_doc_ids": [],
            "local_capture_ok": True,
            "local_index_ok": True,
        }
    try:
        batch = _load_records_for_doc_ids(state, dirty)
        upsert_index_single_or_batch(state, batch, lock_timeout_ms=lock_timeout_ms)
        saved_wm = save_watermarks(state, wm["capture_gen"], wm["capture_gen"], [])
        return {
            "capture_gen": saved_wm["capture_gen"],
            "index_gen": saved_wm["index_gen"],
            "dirty_doc_ids": [],
            "local_capture_ok": True,
            "local_index_ok": is_local_index_ok(saved_wm),
        }
    except (sqlite3.Error, OSError, ValueError) as exc:
        return {
            "capture_gen": wm["capture_gen"],
            "index_gen": wm["index_gen"],
            "dirty_doc_ids": dirty,
            "local_capture_ok": True,
            "local_index_ok": False,
            "index_error": classify_index_failure(exc),
        }


def reindex(
    state,
    cfg,
    issues,
    *,
    force=False,
    side: str | None = None,
    scheduled: bool = False,
    warnings_out: list[str] | None = None,
):
    """核验本机归档与云盘各设备清单：增量采用排他锁 SQLite 原地事务，强制重建采用唯一受管暂存目录。"""
    index = index_db_path(state)
    fs_index = core.win_fs_path(index)
    cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
    online = check_destination(cfg) if cloud_configured else False
    if cloud_configured and not online:
        # 即使云盘离线，先排空本机已采集的 dirty_doc_ids，再按离线状态报告云端未同步
        drain_dirty_index_docs(state, cfg)
        raise OSError("offline")
    if not cloud_configured:
        recover_index_state(state, cfg, issues, side=side, scheduled=scheduled, strict_staging=True)
        local_map = load_local_docs(state)
        all_ids = list(local_map.keys())
        if force or not os.path.lexists(fs_index):
            staging_dir = _recover_or_prepare_staging(state, cfg, prepare=True)
            new_db = staging_dir / "index.sqlite3"
            core.write_new_bytes(new_db, b"", dir_mode=0o700)
            con = sqlite3.connect(new_db.as_uri() + "?mode=rw", uri=True)
            try:
                con.execute("PRAGMA trusted_schema=OFF")
                con.execute("PRAGMA journal_mode=DELETE")
                con.execute("PRAGMA synchronous=FULL")
                con.execute("PRAGMA temp_store=MEMORY")
                _new_database(con)
                have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
                for did, rec, body in _load_records_for_doc_ids(state, all_ids):
                    _upsert_doc_into_conn(con, did, rec, body, have_fts=have_fts)
                count = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
                con.commit()
            finally:
                con.close()
            _, verified = _validate_managed_slot_dir(
                state, _STAGING_DIR_NAME, _STAGING_ALLOWED_MEMBERS, "cae-history-reindex",
                "unsafe_staging", expected_library=str(cfg.get("library") or ""),
            )
            assert verified is not None
            _replace_with_bounded_retry(new_db, index)
            del verified.members["index.sqlite3"]
            _clear_verified_slot_dir(staging_dir, verified, "unsafe_staging", remove_dir=True)
        else:
            batch = _load_records_for_doc_ids(state, all_ids)
            upsert_index_single_or_batch(state, batch)
            with contextlib.closing(_open_readonly(index)) as ro_db:
                count = ro_db.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        wm = load_watermarks(state)
        save_watermarks(state, wm["capture_gen"], wm["capture_gen"], [])
        return count, {}, {}, {}

    recover_index_state(state, cfg, issues, side=side, scheduled=scheduled, strict_staging=True)
    root = safe_path(Path(cfg["dest"]) / LIBRARY)
    original = _index_identity(index) if os.path.lexists(fs_index) else None

    def check_space(size: int, *, rebuild: bool) -> None:
        check_storage_budget(state, cfg, side=side, required_bytes=size, is_rebuild=rebuild,
                             scheduled=scheduled, warnings_out=warnings_out)

    wm_before = load_watermarks(state)
    has_dirty_local = bool(wm_before["dirty_doc_ids"]) or wm_before["index_gen"] < wm_before["capture_gen"]

    can_incremental = False
    existing_size = original[2] if original is not None else 0
    delta_bytes = 0
    if original is not None and not force:
        before = _open_readonly(index)
        try:
            _require_index_identity(index, original)
            if before.execute("PRAGMA user_version").fetchone()[0] == _INDEX_SCHEMA:
                can_incremental = True
                if not has_dirty_local and before.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone():
                    local_issues: list[str] = []
                    progress = _update_database(before, cfg, root, local_issues, False, state=state, probe=True)
                    if progress is not None:
                        doc_cnt = before.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
                        issues.extend(local_issues)
                        return doc_cnt, *progress
                delta_bytes = _estimate_cloud_payload_bytes(cfg, root, existing_conn=before)
        finally:
            before.close()

    if can_incremental and not force:
        growth = _growth_budget_bytes(delta_bytes)
        check_space(growth + (5 * existing_size + 3) // 4, rebuild=False)
        tx_issues: list[str] = []
        with _exclusive_index_lock(index):
            _require_index_identity(index, original)
            con = _open_index_writer(index)
            try:
                _cap_page_growth(con, growth)
                con.execute("BEGIN IMMEDIATE")
                _ensure_doc_meta_schema(con)
                have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
                if wm_before["dirty_doc_ids"]:
                    for did, rec, body in _load_records_for_doc_ids(state, wm_before["dirty_doc_ids"]):
                        _upsert_doc_into_conn(con, did, rec, body, have_fts=have_fts)
                generations, document_counts, document_bytes = _update_database(
                    con,
                    cfg,
                    root,
                    tx_issues,
                    False,
                    state=state,
                    prior=None,
                    budget_checker=lambda: check_space(_INDEX_CONTROL_BYTES, rebuild=False),
                )
                count = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
                check_space(_INDEX_CONTROL_BYTES, rebuild=False)
                con.execute("COMMIT")
            except BaseException:
                if con.in_transaction:
                    with contextlib.suppress(sqlite3.Error):
                        con.execute("ROLLBACK")
                raise
            finally:
                con.close()
        issues.extend(tx_issues)
        if not tx_issues:
            wm_cur = load_watermarks(state)
            save_watermarks(state, wm_cur["capture_gen"], wm_cur["capture_gen"], [])
        return count, generations, document_counts, document_bytes

    cloud_bytes = _estimate_cloud_payload_bytes(cfg, root, existing_conn=None)
    reb_budget = max((5 * existing_size + 1) // 2, _growth_budget_bytes(cloud_bytes))
    check_space(reb_budget, rebuild=True)

    staging_dir = _recover_or_prepare_staging(state, cfg, prepare=True)
    new_db = staging_dir / "index.sqlite3"
    core.write_new_bytes(new_db, b"", dir_mode=0o700)
    created = regular(new_db)
    con = sqlite3.connect(new_db.as_uri() + "?mode=rw", uri=True)
    before = prior = None
    preserve = False
    reb_issues: list[str] = []
    try:
        _require_index_identity(index, original)
        if original is not None:
            try:
                before = _open_readonly(index)
                preserve = before.execute("PRAGMA user_version").fetchone()[0] != _INDEX_SCHEMA
                prior = before, _index_records(before)
            except sqlite3.DatabaseError as exc:
                code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
                if not force or not (code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
                                     or str(exc) == "invalid_sqlite_header"):
                    raise
                preserve = True
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA journal_mode=DELETE")
        con.execute("PRAGMA synchronous=FULL")
        con.execute("PRAGMA temp_store=MEMORY")
        _cap_page_growth(con, reb_budget)
        _new_database(con)
        generations, document_counts, document_bytes = _update_database(
            con,
            cfg,
            root,
            reb_issues,
            True,
            state=state,
            prior=prior,
            budget_checker=lambda: check_space(_INDEX_CONTROL_BYTES, rebuild=True),
        )
        if not reb_issues:
            have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
            local_map = load_local_docs(state)
            if local_map:
                existing_paths = {r[0] for r in con.execute("SELECT path FROM docs")}
                missing_local_ids = [did for did in local_map if did not in existing_paths]
                for did, rec, body in _load_records_for_doc_ids(state, missing_local_ids):
                    _upsert_doc_into_conn(con, did, rec, body, have_fts=have_fts)
        if reb_issues:
            con.rollback()
            count = len(prior[1]) if prior is not None else 0
        else:
            count = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
            check_space(_INDEX_CONTROL_BYTES, rebuild=True)
            con.commit()
            if con.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise sqlite3.DatabaseError("staged_index_corrupt")
        staged = _index_identity(new_db)
    finally:
        if before is not None:
            before.close()
        con.close()

    check_space(_INDEX_CONTROL_BYTES, rebuild=True)
    _require_index_identity(index, original)
    _require_index_identity(new_db, staged)
    if not os.path.samestat(created, regular(new_db)):
        raise ValueError("unsafe_staging")
    _, verified = _validate_managed_slot_dir(state, _STAGING_DIR_NAME, _STAGING_ALLOWED_MEMBERS, "cae-history-reindex",
                                            "unsafe_staging", expected_library=cfg["library"])
    if (verified is None or "index.sqlite3" not in verified.members
            or not os.path.samestat(created, verified.members["index.sqlite3"])):
        raise ValueError("unsafe_staging")
    if _has_index_sidecar(new_db) or _has_index_sidecar(index):
        raise sqlite3.DatabaseError("index_sidecar_remaining")
    if reb_issues:
        _clear_verified_slot_dir(staging_dir, verified, "unsafe_staging", remove_dir=True)
        issues.extend(reb_issues)
        return count, {}, {}, {}

    pub_intent = safe_path(state / _PUBLISH_INTENT_NAME)
    quarantined_path: Path | None = None
    if original is not None:
        with _exclusive_index_lock(index):
            _require_index_identity(index, original)
            if _has_index_sidecar(index):
                raise sqlite3.DatabaseError("target_sidecar_present")
        if preserve:
            save(
                pub_intent,
                {
                    "schema": 1,
                    "purpose": "cae-history-index-publish",
                    "state_id": _state_owner_digest(state),
                    "library": str((cfg or {}).get("library") or ""),
                    "phase": "quarantining",
                    "at": now(),
                    "old_file": original,
                },
            )
            _require_index_identity(index, original)
            quarantined_path = _quarantine_corrupt_index(state, cfg, index)
    try:
        _require_index_identity(index, None if quarantined_path is not None else original)
        _require_slot_member(staging_dir, verified, "index.sqlite3", "unsafe_staging")
        _replace_with_bounded_retry(new_db, index)
    except OSError:
        if quarantined_path is not None and not os.path.lexists(fs_index) and os.path.lexists(core.win_fs_path(quarantined_path)):
            with contextlib.suppress(OSError):
                _replace_with_bounded_retry(quarantined_path, index)
        if os.path.lexists(fs_index) and os.path.lexists(core.win_fs_path(pub_intent)):
            with contextlib.suppress(OSError):
                core.win_fs_path(pub_intent).unlink()
        raise
    if os.path.lexists(core.win_fs_path(pub_intent)):
        core.win_fs_path(pub_intent).unlink()
    del verified.members["index.sqlite3"]
    _clear_verified_slot_dir(staging_dir, verified, "unsafe_staging", remove_dir=True)
    wm_cur = load_watermarks(state)
    save_watermarks(state, wm_cur["capture_gen"], wm_cur["capture_gen"], [])
    return count, generations, document_counts, document_bytes


def search(state, args):
    index = resolve_readonly_index_path(state)
    fs_index = core.win_fs_path(index)
    if not args.query.strip() or "\x00" in args.query or not 1 <= args.limit <= 500:
        raise ValueError("invalid_query")
    if not os.path.lexists(fs_index):
        if _has_index_sidecar(index):
            raise sqlite3.DatabaseError("orphan_index_sidecar")
        return []
    for value in (args.since, args.until):
        if value and dt.date.fromisoformat(value).isoformat() != value:
            raise ValueError("invalid_dates")
    if args.since and args.until and args.until < args.since:
        raise ValueError("invalid_dates")
    conn = _open_readonly(index)
    try:
        clauses = ["instr(lower(body),lower(?))>0"]
        values = [args.query]
        if not args.include_revisions:
            clauses.append("revision=0")
        if len(args.query) >= 3 and conn.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone():
            clauses.append("rowid IN (SELECT rowid FROM words WHERE words MATCH ?)")
            values.append('"' + args.query.replace('"', '""') + '"')
        if args.project:
            clauses.append("project IN (?,?)")
            values.extend([args.project, args.project + "-" + digest("alias", args.project)])
        if args.device:
            clauses.append("(device=? OR (substr(device,1,length(device)-17)=? AND substr(device,-17,1)='-' "
                           "AND substr(device,-16) NOT GLOB '*[^0-9a-f]*'))")
            values.extend([args.device, args.device])
        if args.client:
            clauses.append("client=?")
            values.append(_CLIENT_ALIASES.get(args.client, args.client))
        for cmp, value in [('>=', args.since), ('<=', args.until)]:
            if value:
                clauses.append("stamp!='' AND substr(stamp,1,10)" + cmp + "?")
                values.append(value)
        values.append(args.limit)
        rows = conn.execute("SELECT path,project,device,client,stamp FROM docs WHERE " +
                          " AND ".join(clauses) + " ORDER BY stamp DESC,path LIMIT ?", values)
        items = []
        for row in rows:
            rel_path, proj_id, device, client, stamp = row
            if not all(isinstance(v, str) for v in (rel_path, proj_id, device, client, stamp)):
                raise sqlite3.DatabaseError("corrupt_index_row_types")
            if not _validate_index_row_identity(rel_path, proj_id, device, client):
                raise sqlite3.DatabaseError("corrupt_index_identity")
            items.append(dict(zip(('path', 'project', 'device', 'client', 'time'), row)))
        return items
    finally:
        conn.close()


SINCE_MAX_LIMIT = 200
SINCE_TURN_MAX_CHARS = 600
SINCE_SESSION_MAX_TURNS = 6
SINCE_TOTAL_EXCERPT_BUDGET = 24000
_CHAT_CLIENTS = ("codex", "claude", "antigravity", "dsh", "opencode")
_CLIENT_ALIASES = {"oc": "opencode"}
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TZ_OFFSET_PART = r"(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)"
_ISO_TZ_DT_RE = re.compile(
    rf"^(\d{{4}}-\d{{2}}-\d{{2}})[T ](\d{{2}}:\d{{2}}:\d{{2}})(?:\.(\d{{1,9}}))?({_TZ_OFFSET_PART})$"
)
_ISO_NAIVE_DT_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?$"
)
_CONTROLLED_TURN_RE = re.compile(
    rf"^##[ \t\u3000]+(时间未知|\d{{4}}-\d{{2}}-\d{{2}}(?:[T ]\d{{2}}:\d{{2}}:\d{{2}}(?:\.\d{{1,9}})?(?:{_TZ_OFFSET_PART})?)?)"
    r"[ \t\u3000]+(用户|助手|子代理回执|子代理输入|执行摘要)[ \t\u3000]*$"
)
_ESCAPED_TURN_LINE_RE = re.compile(
    rf"^(\\*)##[ \t\u3000]+(时间未知|\d{{4}}-\d{{2}}-\d{{2}}(?:[T ]\d{{2}}:\d{{2}}:\d{{2}}(?:\.\d{{1,9}})?(?:{_TZ_OFFSET_PART})?)?)"
    r"[ \t\u3000]+(用户|助手|子代理回执|子代理输入|执行摘要)[ \t\u3000]*$"
)
_BRANCH_LINE_RE = re.compile(r"^分支 `[^`]*`[ \t]*$")
_ESCAPED_BRANCH_LINE_RE = re.compile(r"^\\*分支 `[^`]*`[ \t]*$")
_LONG_BLOB_RE = re.compile(r"(?:[A-Za-z0-9+/=_-]{128,}|[0-9a-fA-F]{128,})")
_H1_SESSION_KEY_RE = re.compile(r"^#[ \t]+\S+[ \t]+(?:子代理)?会话[ \t]+([A-Za-z0-9_-]+)[ \t]*$")
_MONTH_SEGMENT_RE = re.compile(r"^(?:\d{4}-(?:0[1-9]|1[0-2])|未知时间)$")


def escape_turn_text(text: str) -> str:
    """对正文内与受控轮次标题或首行分支标记同形的行执行可逆转义，仅按 LF 断行。"""
    if "##" not in text and "分支 `" not in text and "\r" not in text:
        return text
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    changed = normalized != text
    first_non_blank_seen = False
    for idx, line in enumerate(lines):
        if _ESCAPED_TURN_LINE_RE.match(line):
            lines[idx] = "\\" + line
            changed = True
            first_non_blank_seen = True
        elif not first_non_blank_seen and line.strip():
            first_non_blank_seen = True
            if _ESCAPED_BRANCH_LINE_RE.match(line):
                lines[idx] = "\\" + line
                changed = True
    return "\n".join(lines) if changed else text


def unescape_turn_text(text: str) -> str:
    """逆向还原由 escape_turn_text 转义的受控标题与首行分支前缀。"""
    if "\\##" not in text and "\\分支 `" not in text:
        return text
    lines = text.split("\n")
    changed = False
    first_non_blank_seen = False
    for idx, line in enumerate(lines):
        if line.startswith("\\") and _ESCAPED_TURN_LINE_RE.match(line):
            lines[idx] = line[1:]
            changed = True
            first_non_blank_seen = True
        elif not first_non_blank_seen and line.strip():
            first_non_blank_seen = True
            if line.startswith("\\") and _ESCAPED_BRANCH_LINE_RE.match(line):
                lines[idx] = line[1:]
                changed = True
    return "\n".join(lines) if changed else text


def _verify_clean_readonly_sqlite(index: Path) -> os.stat_result:
    """核验索引为无活动 WAL 或日志旁文件且非 WAL 文件头的独立快照，防止只读查询触发旁文件创建。"""
    target = safe_path(index)
    fs_index = core.win_fs_path(target)
    before = regular(target)
    for ext in ("-wal", "-shm", "-journal"):
        sidecar = fs_index.with_name(fs_index.name + ext)
        if os.path.lexists(sidecar):
            raise sqlite3.DatabaseError("wal_or_journal_sidecar_present")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(fs_index, flags)
    try:
        if not os.path.samestat(before, os.fstat(fd)):
            raise sqlite3.DatabaseError("index_changed_during_verify")
        hdr = os.read(fd, 100)
    finally:
        os.close(fd)
    if len(hdr) < 100 or hdr[:16] != b"SQLite format 3\x00":
        raise sqlite3.DatabaseError("invalid_sqlite_header")
    if hdr[18] == 2 or hdr[19] == 2:
        raise sqlite3.DatabaseError("wal_mode_index_rejected")
    return before


def _open_readonly(index: Path, *, busy_timeout_ms: int = 2000) -> sqlite3.Connection:
    """先施加共享读锁并验证独立非 WAL 快照，再以不可变只读 URI 打开本机检索库，严格零写入、零旁文件创建。"""
    target = safe_path(index)
    eff_timeout = min(max(0, int(busy_timeout_ms)), max(0, int(READONLY_LOCK_TIMEOUT_MS)))
    rfd = _lock_index(target, exclusive=False, timeout_ms=eff_timeout)
    db: sqlite3.Connection | None = None
    try:
        before = _verify_clean_readonly_sqlite(target)
        db = sqlite3.connect(
            target.as_uri() + "?mode=ro&immutable=1",
            uri=True,
            timeout=max(0.05, eff_timeout / 1000.0),
            factory=_GuardedReadonlyConnection,
        )
        after = _verify_clean_readonly_sqlite(target)
        if not os.path.samestat(before, after) or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise sqlite3.DatabaseError("index_changed_during_open")
        db.execute(f"PRAGMA busy_timeout={int(eff_timeout)}")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        if isinstance(db, _GuardedReadonlyConnection):
            db._guard_fd = rfd
        else:
            weakref.finalize(db, _unlock_and_close_fd, rfd)
        return db
    except BaseException:
        if db is not None:
            with contextlib.suppress(BaseException):
                db.close()
        _unlock_and_close_fd(rfd)
        raise


def _classify_sqlite_error(exc: BaseException) -> str:
    err_code = getattr(exc, "sqlite_errorcode", None)
    busy_codes = {getattr(sqlite3, "SQLITE_BUSY", 5), getattr(sqlite3, "SQLITE_LOCKED", 6)}
    if err_code is not None:
        return "index_busy" if (err_code & 0xFF) in busy_codes else "index_unreadable"
    msg = str(exc).lower()
    if "database is locked" in msg or "database table is locked" in msg:
        return "index_busy"
    return "index_unreadable"


def _parse_iso_with_frac(
    date_part: str,
    time_part: str,
    frac_part: str | None,
    tz_part: str | None,
    *,
    strict_precision: bool = False,
) -> dt.datetime:
    if frac_part and len(frac_part) > 6 and frac_part[6:].strip("0"):
        if strict_precision:
            raise ValueError("invalid_dates")
    frac = f".{frac_part[:6].ljust(6, '0')}" if frac_part else ""
    tz = "+00:00" if tz_part in ("Z", "z") else (tz_part or "")
    try:
        parsed = dt.datetime.fromisoformat(f"{date_part}T{time_part}{frac}{tz}")
        if parsed.tzinfo is not None:
            return parsed.astimezone(dt.timezone.utc)
        return parsed.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid_dates") from exc


def _parse_cli_instant(raw: str, *, end_of_day: bool = False) -> dt.datetime:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        raise ValueError("invalid_dates")
    if _ISO_DATE_RE.fullmatch(text):
        try:
            day = dt.date.fromisoformat(text)
            base = dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc)
            return base + dt.timedelta(days=1) if end_of_day else base
        except (ValueError, OverflowError) as exc:
            raise ValueError("invalid_dates") from exc
    match = _ISO_TZ_DT_RE.fullmatch(text)
    if match:
        return _parse_iso_with_frac(
            match.group(1), match.group(2), match.group(3), match.group(4), strict_precision=True
        )
    raise ValueError("invalid_dates")


def parse_since_window(after_raw: str | None, until_raw: str | None = None) -> tuple[dt.datetime, dt.datetime | None]:
    """解析 since 时间窗口为 UTC 半开区间 [after, until)；非法、空值、溢出或倒置日期一律报错。"""
    if not isinstance(after_raw, str) or not after_raw.strip():
        raise ValueError("invalid_dates")
    after_dt = _parse_cli_instant(after_raw, end_of_day=False)
    if until_raw is None:
        until_dt = None
    else:
        if not isinstance(until_raw, str) or not until_raw.strip():
            raise ValueError("invalid_dates")
        until_dt = _parse_cli_instant(until_raw, end_of_day=True)
    if until_dt is not None and until_dt <= after_dt:
        raise ValueError("invalid_dates")
    return after_dt, until_dt


def _encode_since_cursor(activity_dt: dt.datetime, latest_path: str, filter_fp: str) -> str:
    payload = json.dumps(
        {"v": 1, "t": activity_dt.isoformat(), "p": latest_path, "f": filter_fp},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_since_cursor(raw_cursor: object) -> tuple[dt.datetime, str, str]:
    if not isinstance(raw_cursor, str) or not raw_cursor.strip():
        raise ValueError("invalid_cursor")
    token = raw_cursor.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", token):
        raise ValueError("invalid_cursor")
    pad = "=" * ((4 - len(token) % 4) % 4)
    try:
        decoded = base64.urlsafe_b64decode((token + pad).encode("ascii")).decode("utf-8")
        obj = json.loads(decoded)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("invalid_cursor") from exc
    if (
        not isinstance(obj, dict)
        or obj.get("v") != 1
        or not isinstance(obj.get("t"), str)
        or not isinstance(obj.get("p"), str)
        or not isinstance(obj.get("f"), str)
        or not _is_valid_archive_rel_path(obj["p"])
        or not _HEX.fullmatch(obj["f"])
    ):
        raise ValueError("invalid_cursor")
    dt_val, _ = _parse_record_timestamp(obj["t"])
    if dt_val is None:
        raise ValueError("invalid_cursor")
    return dt_val, obj["p"], obj["f"]


def validate_since_args(args) -> tuple[dt.datetime, dt.datetime | None]:
    after_dt, until_dt = parse_since_window(getattr(args, "after", None), getattr(args, "until", None))
    limit = getattr(args, "limit", 30)
    if type(limit) is not int or not (1 <= limit <= SINCE_MAX_LIMIT):
        raise ValueError("invalid_limit")
    client = getattr(args, "client", None)
    if client is not None:
        if not isinstance(client, str) or not client.strip():
            raise ValueError("invalid_client")
        norm_client = _CLIENT_ALIASES.get(client, client)
        if norm_client not in _CHAT_CLIENTS:
            raise ValueError("invalid_client")
    project_arg = getattr(args, "project", None)
    if project_arg is not None:
        if not isinstance(project_arg, str) or not project_arg.strip():
            raise ValueError("invalid_project")
    cwd = getattr(args, "cwd", None)
    if cwd is not None:
        if not isinstance(cwd, str) or not cwd.strip():
            raise ValueError("invalid_cwd")
        _cross_side_path_parts(cwd)
    cursor_raw = getattr(args, "cursor", None)
    if cursor_raw is not None:
        _decode_since_cursor(cursor_raw)
    return after_dt, until_dt


def _parse_record_timestamp(raw: str) -> tuple[dt.datetime | None, bool]:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text or text == "时间未知":
        return None, False
    try:
        if _ISO_DATE_RE.fullmatch(text):
            day = dt.date.fromisoformat(text)
            return dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc), True
        m_tz = _ISO_TZ_DT_RE.fullmatch(text)
        if m_tz:
            return _parse_iso_with_frac(m_tz.group(1), m_tz.group(2), m_tz.group(3), m_tz.group(4)), False
        m_naive = _ISO_NAIVE_DT_RE.fullmatch(text)
        if m_naive:
            return _parse_iso_with_frac(m_naive.group(1), m_naive.group(2), m_naive.group(3), None), True
    except (ValueError, OverflowError):
        return None, False
    return None, False


def _cross_side_path_parts(raw: str) -> tuple[str, tuple[str, ...]]:
    """纯词法归一化目录路径组件，跨匹配 Windows 盘符与 WSL /mnt/<drive> 而不访问文件系统。"""
    if not isinstance(raw, str):
        raise ValueError("invalid_cwd")
    text = raw.strip()
    if not text or "\x00" in text:
        raise ValueError("invalid_cwd")
    if text.startswith("\\\\?\\"):
        m_ext = re.match(r"^\\\\\?\\([A-Za-z]:\\.*)$", text)
        if not m_ext or ".." in m_ext.group(1).replace("/", "\\").split("\\"):
            raise ValueError("invalid_cwd")
        text = m_ext.group(1)
    if text.startswith(("\\\\", "//")):
        raise ValueError("invalid_cwd")
    if re.match(r"^[A-Za-z]:(?![/\\]|$)", text):
        raise ValueError("invalid_cwd")
    if re.match(r"^[A-Za-z]:(?:[/\\]|$)", text):
        drive = text[0].lower()
        rest = text[2:].replace("\\", "/")
        norm = posixpath.normpath("/" + rest.lstrip("/"))
        parts = tuple(p.lower() for p in norm.split("/") if p)
        return "drv", (drive, *parts)
    if text.startswith("/"):
        norm = posixpath.normpath(text.replace("\\", "/"))
        raw_parts = tuple(p for p in norm.split("/") if p)
        if (len(raw_parts) >= 2 and raw_parts[0] == "mnt"
                and len(raw_parts[1]) == 1 and raw_parts[1].isascii() and raw_parts[1].isalpha()):
            drive = raw_parts[1].lower()
            rest_parts = tuple(p.lower() for p in raw_parts[2:])
            return "drv", (drive, *rest_parts)
        return "posix", raw_parts
    if text == "~" or text.startswith(("~/", "~\\")):
        expanded = os.path.expanduser(text)
        if expanded == text:
            raise ValueError("invalid_cwd")
        return _cross_side_path_parts(expanded)
    return _cross_side_path_parts(os.path.join(os.getcwd(), text))


def cwd_prefix_token(raw: str | Path) -> str:
    kind, parts = _cross_side_path_parts(str(raw))
    return digest("cwd-prefix", kind, *parts)


def compute_cwd_prefix_tokens(paths) -> list[str]:
    tokens: list[str] = []
    seen: set[str] = set()
    for raw in paths or ():
        if not isinstance(raw, (str, Path)):
            continue
        s = str(raw).strip()
        if not s or "\x00" in s or s.startswith("legacy:"):
            continue
        try:
            kind, parts = _cross_side_path_parts(s)
        except ValueError:
            continue
        for depth in range(1, len(parts) + 1):
            tok = digest("cwd-prefix", kind, *parts[:depth])
            if tok not in seen:
                seen.add(tok)
                tokens.append(tok)
    return tokens


def _resolve_cwd_project(cwd_raw: str, projects: dict[str, str]) -> tuple[str, str] | None:
    target_kind, target_parts = _cross_side_path_parts(cwd_raw)
    best_depth = -1
    best_aliases: set[str] = set()
    for root_raw, alias in projects.items():
        if not isinstance(root_raw, str) or not isinstance(alias, str) or not alias:
            continue
        try:
            cand_kind, cand_parts = _cross_side_path_parts(root_raw)
        except ValueError:
            continue
        if cand_kind != target_kind or len(cand_parts) > len(target_parts):
            continue
        if target_parts[:len(cand_parts)] == cand_parts:
            depth = len(cand_parts)
            if depth > best_depth:
                best_depth = depth
                best_aliases = {alias}
            elif depth == best_depth:
                best_aliases.add(alias)
    if not best_aliases:
        return None
    if len(best_aliases) > 1:
        raise ValueError("ambiguous_project_mapping")
    chosen = next(iter(best_aliases))
    return chosen, chosen + "-" + digest("alias", chosen)


def _is_valid_archive_rel_path(rel_path: object) -> bool:
    """输出前独立校验归档相对路径，拒绝绝对路径、冒号盘符、保留设备名、反斜杠、非法月份与目录穿越。"""
    if not isinstance(rel_path, str) or not rel_path or "\x00" in rel_path:
        return False
    if "\\" in rel_path or ":" in rel_path or rel_path.startswith("/"):
        return False
    if not rel_path.endswith(".md"):
        return False
    parts = rel_path.split("/")
    for seg in parts:
        if (
            not seg
            or seg in (".", "..")
            or seg.endswith((".", " "))
            or any(ord(ch) < 32 for ch in seg)
            or _is_win_reserved_segment(seg)
        ):
            return False
    bucket = parts[0]
    if bucket not in ("项目", "独立对话", "待确认项目"):
        return False
    is_rev = len(parts) >= 2 and parts[-2] == "历史修订"
    expected_len = (6 if bucket == "独立对话" else 7) + (1 if is_rev else 0)
    if len(parts) != expected_len:
        return False
    month_idx = -3 if is_rev else -2
    return bool(_MONTH_SEGMENT_RE.fullmatch(parts[month_idx]))


def _validate_index_row_identity(rel_path: str, proj_id: str, device: str, client: str) -> bool:
    """独立校验索引行中的项目、设备、客户端标识并与归档相对路径组件交叉核对。"""
    if not _is_valid_archive_rel_path(rel_path):
        return False
    try:
        label(device)
        label(client)
    except ValueError:
        return False
    parts = rel_path.split("/")
    if parts[0] == "独立对话":
        return proj_id == "unassigned" and parts[1] == device and parts[3] == client
    try:
        label(proj_id)
    except ValueError:
        return False
    return parts[1] == proj_id and parts[2] == device and parts[4] == client


def _path_session_key(rel_path: str) -> str:
    stem = rel_path.rsplit("/", 1)[-1].removesuffix(".md")
    stem = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", stem)
    if stem.startswith("sql-") and len(stem) > 4:
        stem = stem[4:]
    return stem


def _parse_session_turns(body: str, *, include_text: bool = True) -> list[dict]:
    """严格单遍 O(n) 按 LF 解析受控轮次，跳过空轮次，仅剥离后接空行与正文的元数据分支行。"""
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    turns: list[dict] = []
    cur_meta: dict | None = None
    buf: list[str] = []

    def _flush() -> None:
        nonlocal cur_meta, buf
        if cur_meta is None:
            return
        start = 0
        end = len(buf)
        while start < end and not buf[start].strip():
            start += 1
        while end > start and not buf[end - 1].strip():
            end -= 1
        if (
            start + 2 < end
            and _BRANCH_LINE_RE.fullmatch(buf[start])
            and buf[start + 1] == ""
        ):
            start += 2
            while start < end and not buf[start].strip():
                start += 1
        if start < end:
            if include_text:
                cur_meta["text"] = unescape_turn_text("\n".join(buf[start:end]))
            turns.append(cur_meta)
        cur_meta = None
        buf = []

    for line in lines:
        match = _CONTROLLED_TURN_RE.match(line)
        if match:
            _flush()
            stamp_dt, assumed = _parse_record_timestamp(match.group(1))
            cur_meta = {
                "raw_stamp": match.group(1),
                "role": match.group(2),
                "dt": stamp_dt,
                "assumed_utc": assumed,
            }
        elif cur_meta is not None:
            buf.append(line)
    _flush()
    return turns


def _logical_session_key(rel_path: str, proj_id: str, device: str, client: str, revision: int, first_line: str) -> tuple:
    """按受控文件名与 H1 会话摘要交叉核对后聚合跨日分卷；历史修订保持独立条目。"""
    if revision:
        return ("rev", rel_path)
    path_key = _path_session_key(rel_path)
    if not path_key:
        raise sqlite3.DatabaseError("corrupt_index_session_key")
    m = _H1_SESSION_KEY_RE.match(first_line.strip())
    if m and m.group(1) != path_key:
        raise sqlite3.DatabaseError("corrupt_index_session_key")
    return ("sess", proj_id, device, client, path_key)


def _extract_doc_meta_row(
    rel_path: str,
    proj_id: str,
    device: str,
    client: str,
    stamp: str,
    revision: int,
    body: str,
    cwd_prefixes: list[str] | tuple[str, ...] = (),
) -> tuple[str, str, str, str, int, int, str, str]:
    """在索引建库期提取轻量元数据行（含规范化工作目录前缀摘要），供 since 第一遍零正文扫描直接聚合。"""
    doc_dt, _ = _parse_record_timestamp(stamp)
    parsed_turns = _parse_session_turns(body, include_text=False)
    user_turn_count = sum(1 for t in parsed_turns if t["role"] == "用户")
    first_line = body.replace("\r\n", "\n").replace("\r", "\n").partition("\n")[0]
    is_subagent_no_user = 1 if ("子代理会话" in first_line and user_turn_count == 0) else 0
    all_dts = [d for d in (doc_dt, *(t["dt"] for t in parsed_turns)) if d is not None]
    first_ts = min(all_dts).isoformat() if all_dts else ""
    last_ts = max(all_dts).isoformat() if all_dts else ""
    lkey = _logical_session_key(rel_path, proj_id, device, client, revision, first_line)
    turn_stamps = [
        [
            t["dt"].isoformat() if t["dt"] is not None else "",
            1 if t["role"] == "用户" else 0,
            1 if t["assumed_utc"] else 0,
        ]
        for t in parsed_turns
    ]
    clean_prefixes = [p for p in dict.fromkeys(cwd_prefixes) if isinstance(p, str) and _HEX.fullmatch(p)]
    return (
        rel_path,
        json.dumps(list(lkey), ensure_ascii=False, separators=(",", ":")),
        first_ts,
        last_ts,
        user_turn_count,
        is_subagent_no_user,
        json.dumps(turn_stamps, ensure_ascii=False, separators=(",", ":")),
        json.dumps(clean_prefixes, ensure_ascii=False, separators=(",", ":")),
    )


def _decode_doc_meta_fields(
    rel_path: str,
    proj_id: str,
    device: str,
    client: str,
    revision: int,
    m_lkey: object,
    m_user_turns: object,
    m_subagent: object,
    m_turn_stamps: object,
) -> tuple[tuple, int, bool, list[tuple[dt.datetime | None, bool, bool]]]:
    """严格反序列化并校验 doc_meta 持久化元数据。"""
    if (
        not isinstance(m_lkey, str)
        or type(m_user_turns) is not int
        or m_user_turns < 0
        or type(m_subagent) is not int
        or m_subagent not in (0, 1)
        or not isinstance(m_turn_stamps, str)
    ):
        raise sqlite3.DatabaseError("corrupt_index_meta")
    parsed_key = json.loads(m_lkey)
    if not isinstance(parsed_key, list) or not all(isinstance(part, str) for part in parsed_key):
        raise sqlite3.DatabaseError("corrupt_index_meta")
    path_key = _path_session_key(rel_path)
    if revision:
        if not (
            (len(parsed_key) == 2 and parsed_key[0] == "rev" and parsed_key[1] == rel_path)
            or (
                len(parsed_key) == 5
                and parsed_key[0] == "sess"
                and (parsed_key[1], parsed_key[2], parsed_key[3], parsed_key[4]) == (proj_id, device, client, path_key)
                and bool(path_key)
            )
        ):
            raise sqlite3.DatabaseError("corrupt_index_meta")
        lkey: tuple = ("rev", rel_path)
    else:
        if not (
            len(parsed_key) == 5
            and parsed_key[0] == "sess"
            and (parsed_key[1], parsed_key[2], parsed_key[3], parsed_key[4]) == (proj_id, device, client, path_key)
            and bool(path_key)
        ):
            raise sqlite3.DatabaseError("corrupt_index_meta")
        lkey = tuple(parsed_key)

    parsed_stamps = json.loads(m_turn_stamps)
    if not isinstance(parsed_stamps, list):
        raise sqlite3.DatabaseError("corrupt_index_meta")
    turns_meta: list[tuple[dt.datetime | None, bool, bool]] = []
    counted_users = 0
    for item in parsed_stamps:
        if (
            not isinstance(item, list)
            or len(item) != 3
            or not isinstance(item[0], str)
            or type(item[1]) is not int
            or item[1] not in (0, 1)
            or type(item[2]) is not int
            or item[2] not in (0, 1)
        ):
            raise sqlite3.DatabaseError("corrupt_index_meta")
        if item[0]:
            tdt, _ = _parse_record_timestamp(item[0])
            if tdt is None:
                raise sqlite3.DatabaseError("corrupt_index_meta")
        else:
            tdt = None
        is_user = bool(item[1])
        if is_user:
            counted_users += 1
        turns_meta.append((tdt, is_user, bool(item[2])))
    if counted_users != m_user_turns:
        raise sqlite3.DatabaseError("corrupt_index_meta")
    return lkey, m_user_turns, bool(m_subagent), turns_meta


def _format_turn_excerpt(text: str, max_chars: int = SINCE_TURN_MAX_CHARS) -> tuple[str, int, bool, int]:
    orig_len = len(text)
    raw_cleaned = re.sub(r"\n{3,}", "\n\n", text).strip()
    folded, blobs_folded = _LONG_BLOB_RE.subn("[FOLDED_BLOB]", raw_cleaned)
    if len(folded) <= max_chars:
        return folded, orig_len, (blobs_folded > 0 and len(folded) < len(raw_cleaned)), blobs_folded
    sep = "\n…\n"
    avail = max(2, max_chars - len(sep))
    head_len = max(1, int(avail * 0.7))
    tail_len = max(1, avail - head_len)
    head = folded[:head_len].rstrip()
    tail = folded[-tail_len:].lstrip()
    excerpt = f"{head}{sep}{tail}"
    if len(excerpt) > max_chars:
        excerpt = excerpt[: max_chars - 1].rstrip() + "…"
    return excerpt, orig_len, True, blobs_folded


def _since_empty_response(status_code: str, reason: str, window: dict, filters_meta: dict,
                          filtered_stats: dict | None = None, notes: list[str] | None = None,
                          *, total_matched: int = 0) -> dict:
    return {
        "status": status_code,
        "reason": reason,
        "source": "local_index",
        "window": window,
        "filters": filters_meta,
        "count": 0,
        "total_matched": total_matched,
        "omitted_sessions": 0,
        "truncated": False,
        "next_cursor": None,
        "filtered_stats": filtered_stats or {
            "revisions_skipped": 0,
            "non_chat_skipped": 0,
            "subagent_without_user_turns": 0,
        },
        "notes": notes or [],
        "items": [],
    }


def _resolve_since_filters(cfg: dict, args) -> tuple[list[str], str, str, dict]:
    """解析 since 子命令的项目、未登记目录前缀与客户端过滤条件（无 cwd_unmatched 阻断）。"""
    raw_cwd = getattr(args, "cwd", None)
    raw_project = getattr(args, "project", None)
    raw_client = getattr(args, "client", None)
    cwd_raw = raw_cwd.strip() if isinstance(raw_cwd, str) else ""
    project_arg = raw_project.strip() if isinstance(raw_project, str) else ""
    client_arg = raw_client.strip() if isinstance(raw_client, str) else ""
    client_arg = _CLIENT_ALIASES.get(client_arg, client_arg)
    include_revisions = bool(getattr(args, "include_revisions", False))
    with_user_turns = bool(getattr(args, "with_user_turns", False))

    project_candidates: list[str] = []
    resolved_project = ""
    unreg_cwd_token = ""
    unreg_case_id = ""
    if cwd_raw:
        matched = _resolve_cwd_project(cwd_raw, cfg.get("projects") or {})
        if project_arg:
            if matched is not None and project_arg not in matched:
                raise ValueError("project_cwd_conflict")
            if matched is not None:
                resolved_project = matched[1]
                project_candidates = [matched[1]]
            else:
                raise ValueError("project_cwd_conflict")
        elif matched is not None:
            resolved_project = matched[1]
            project_candidates = [matched[1]]
        else:
            unreg_cwd_token = cwd_prefix_token(cwd_raw)
            if isinstance(cfg.get("device"), str) and isinstance(cfg.get("side"), str):
                norm_cwd = Path(os.path.normpath(os.path.expanduser(cwd_raw)))
                unreg_case_id = "case-" + digest(cfg["device"], cfg["side"], lexical_path_key(norm_cwd))
    elif project_arg:
        resolved_project = project_arg
        project_candidates = [project_arg, project_arg + "-" + digest("alias", project_arg)]

    filters_meta = {
        "project": resolved_project,
        "cwd": cwd_raw,
        "client": client_arg,
        "include_revisions": include_revisions,
        "with_user_turns": with_user_turns,
    }
    return project_candidates, unreg_cwd_token, unreg_case_id, filters_meta


def _scan_since_sessions(
    conn: sqlite3.Connection,
    project_candidates: list[str],
    unreg_cwd_token: str,
    unreg_case_id: str,
    client_arg: str,
    include_revisions: bool,
    in_window,
) -> tuple[dict[tuple, dict], dict[str, int], set[str]]:
    """第一遍仅扫描持久化 doc_meta 聚合逻辑会话（旧无表索引自动只读回退），不提前读取全部正文。"""
    filtered_stats = {
        "revisions_skipped": 0,
        "non_chat_skipped": 0,
        "subagent_without_user_turns": 0,
    }
    notes_set: set[str] = set()
    sessions_map: dict[tuple, dict] = {}
    has_meta = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone()
    )
    has_cwd_prefixes_col = False
    if has_meta:
        meta_cols = {r[1] for r in conn.execute('PRAGMA table_info("doc_meta")')}
        has_cwd_prefixes_col = "cwd_prefixes" in meta_cols

    clauses: list[str] = []
    values: list = []
    if project_candidates:
        placeholders = ",".join("?" for _ in project_candidates)
        col = "d.project" if has_meta else "project"
        clauses.append(f"{col} IN ({placeholders})")
        values.extend(project_candidates)
    if client_arg:
        col = "d.client" if has_meta else "client"
        clauses.append(f"{col}=?")
        values.append(client_arg)

    if has_meta:
        cwd_sel = ",m.cwd_prefixes" if has_cwd_prefixes_col else ""
        sql = (
            "SELECT d.path,d.project,d.device,d.client,d.stamp,d.revision,"
            f"m.logical_key,m.user_turns,m.is_subagent_no_user,m.turn_stamps{cwd_sel} "
            "FROM docs d LEFT JOIN doc_meta m ON d.path=m.path"
        )
    else:
        sql = "SELECT path,project,device,client,stamp,revision,body FROM docs"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)

    expected_meta_len = 11 if has_cwd_prefixes_col else 10
    for row in conn.execute(sql, values):
        m_cwd_prefixes_raw: object = "[]"
        if has_meta:
            if len(row) != expected_meta_len:
                raise sqlite3.DatabaseError("corrupt_index_schema")
            rel_path, proj_id, device, client, stamp, revision, m_lkey, m_user_turns, m_subagent, m_turn_stamps = row[:10]
            if has_cwd_prefixes_col and row[10] is not None:
                m_cwd_prefixes_raw = row[10]
            if not all(isinstance(v, str) for v in (rel_path, proj_id, device, client, stamp)):
                raise sqlite3.DatabaseError("corrupt_index_row_types")
        else:
            if len(row) != 7:
                raise sqlite3.DatabaseError("corrupt_index_schema")
            rel_path, proj_id, device, client, stamp, revision, raw_body = row
            if not all(isinstance(v, str) for v in (rel_path, proj_id, device, client, stamp, raw_body)):
                raise sqlite3.DatabaseError("corrupt_index_row_types")
        if type(revision) is not int or revision not in (0, 1, 2):
            raise sqlite3.DatabaseError("corrupt_index_revision")
        if not _validate_index_row_identity(rel_path, proj_id, device, client):
            raise sqlite3.DatabaseError("corrupt_index_path")

        row_cwd_prefixes: list[str] = []
        if has_meta and has_cwd_prefixes_col:
            if not isinstance(m_cwd_prefixes_raw, str):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            parsed_pfxs = json.loads(m_cwd_prefixes_raw) if m_cwd_prefixes_raw else []
            if not isinstance(parsed_pfxs, list) or not all(isinstance(x, str) for x in parsed_pfxs):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            row_cwd_prefixes = parsed_pfxs

        if unreg_cwd_token:
            if unreg_cwd_token not in row_cwd_prefixes and not (unreg_case_id and proj_id == unreg_case_id):
                continue

        if not include_revisions and revision:
            filtered_stats["revisions_skipped"] += 1
            continue
        if not client_arg and client not in _CHAT_CLIENTS:
            filtered_stats["non_chat_skipped"] += 1
            continue

        doc_dt, doc_assumed = _parse_record_timestamp(stamp)
        if has_meta and m_lkey is not None:
            lkey, vol_user_count, is_subagent_no_user, turns_meta = _decode_doc_meta_fields(
                rel_path, proj_id, device, client, revision, m_lkey, m_user_turns, m_subagent, m_turn_stamps
            )
        else:
            if has_meta:
                fetched = conn.execute("SELECT body FROM docs WHERE path=?", (rel_path,)).fetchone()
                if not fetched or not isinstance(fetched[0], str):
                    raise sqlite3.DatabaseError("corrupt_index_row_types")
                body_text = fetched[0]
            else:
                body_text = raw_body
            parsed_turns = _parse_session_turns(body_text, include_text=False)
            turns_meta = [
                (t["dt"], t["role"] == "用户", bool(t["assumed_utc"]))
                for t in parsed_turns
            ]
            vol_user_count = sum(1 for _, is_u, _ in turns_meta if is_u)
            first_line = body_text.replace("\r\n", "\n").replace("\r", "\n").partition("\n")[0]
            is_subagent_no_user = "子代理会话" in first_line and vol_user_count == 0
            lkey = _logical_session_key(rel_path, proj_id, device, client, revision, first_line)

        if is_subagent_no_user:
            filtered_stats["subagent_without_user_turns"] += 1
            continue

        all_dts = [d for d in (doc_dt, *(tdt for tdt, _, _ in turns_meta)) if d is not None]
        in_window_dts = [d for d in all_dts if in_window(d)]
        vol_assumed = doc_assumed or any(assumed for _, _, assumed in turns_meta)
        vol_first = min(all_dts) if all_dts else None
        vol_last = max(all_dts) if all_dts else None
        vol_act = max(in_window_dts) if in_window_dts else None
        in_win_user_count = sum(
            1 for tdt, is_user, _ in turns_meta
            if is_user and (
                (tdt is not None and in_window(tdt))
                or (tdt is None and doc_dt is not None and in_window(doc_dt))
            )
        )
        vol_entry = (
            0 if vol_first is None else 1,
            vol_first if vol_first is not None else dt.datetime.min.replace(tzinfo=dt.timezone.utc),
            rel_path,
            doc_dt,
            vol_user_count,
            in_win_user_count > 0,
        )

        agg = sessions_map.get(lkey)
        if agg is None:
            sessions_map[lkey] = {
                "project": proj_id,
                "device": device,
                "client": client,
                "revision": revision,
                "first_dt": vol_first,
                "last_dt": vol_last,
                "activity_dt": vol_act,
                "has_in_window": bool(in_window_dts),
                "has_assumed": vol_assumed,
                "user_turn_count": vol_user_count,
                "in_window_user_turn_count": in_win_user_count,
                "volumes": [vol_entry],
            }
        else:
            if vol_first is not None and (agg["first_dt"] is None or vol_first < agg["first_dt"]):
                agg["first_dt"] = vol_first
            if vol_last is not None and (agg["last_dt"] is None or vol_last > agg["last_dt"]):
                agg["last_dt"] = vol_last
            if vol_act is not None and (agg["activity_dt"] is None or vol_act > agg["activity_dt"]):
                agg["activity_dt"] = vol_act
            if in_window_dts:
                agg["has_in_window"] = True
            if vol_assumed:
                agg["has_assumed"] = True
            agg["user_turn_count"] += vol_user_count
            agg["in_window_user_turn_count"] += in_win_user_count
            agg["volumes"].append(vol_entry)

    return sessions_map, filtered_stats, notes_set


def _render_since_user_turns(
    conn: sqlite3.Connection,
    agg: dict,
    in_window,
    remaining_budget: int,
) -> tuple[list[dict], int, bool, int, bool]:
    """第二遍仅对选中的逻辑会话中含窗口内用户发言的分卷按路径回读正文并执行预算摘录。"""
    in_win_users: list[dict] = []
    running_idx = 0
    for _, _, vpath, vdoc_dt, vol_user_count, vol_has_in_win_users in agg["volumes"]:
        if not vol_has_in_win_users:
            running_idx += vol_user_count
            continue
        fetched = conn.execute("SELECT body FROM docs WHERE path=?", (vpath,)).fetchone()
        if not fetched or not isinstance(fetched[0], str):
            raise sqlite3.DatabaseError("corrupt_index_body_refetch")
        vturns = [t for t in _parse_session_turns(fetched[0], include_text=True) if t["role"] == "用户"]
        for turn in vturns:
            running_idx += 1
            tdt = turn["dt"]
            if (tdt is not None and in_window(tdt)) or (
                tdt is None and vdoc_dt is not None and in_window(vdoc_dt)
            ):
                in_win_users.append({
                    "index": running_idx,
                    "time": tdt.isoformat() if tdt is not None else (vdoc_dt.isoformat() if vdoc_dt is not None else ""),
                    "text": turn["text"],
                })

    if len(in_win_users) > SINCE_SESSION_MAX_TURNS:
        picked = [in_win_users[0], *in_win_users[-(SINCE_SESSION_MAX_TURNS - 1):]]
        omitted_turns = len(in_win_users) - len(picked)
        item_truncated = True
    else:
        picked = in_win_users
        omitted_turns = 0
        item_truncated = False

    budget_exhausted = False
    rendered_turns: list[dict] = []
    for turn in picked:
        excerpt, orig_len, turn_trunc, blobs_folded = _format_turn_excerpt(
            turn["text"], SINCE_TURN_MAX_CHARS
        )
        if remaining_budget <= 0:
            omitted_turns += 1
            item_truncated = True
            budget_exhausted = True
            continue
        if len(excerpt) > remaining_budget:
            if remaining_budget >= 80:
                excerpt = excerpt[: remaining_budget - 1].rstrip() + "…"
                turn_trunc = True
                item_truncated = True
                budget_exhausted = True
                remaining_budget = 0
            else:
                omitted_turns += 1
                item_truncated = True
                budget_exhausted = True
                remaining_budget = 0
                continue
        else:
            remaining_budget -= len(excerpt)
        if turn_trunc or blobs_folded > 0:
            item_truncated = True
        turn_obj = {
            "index": turn["index"],
            "time": turn["time"],
            "source_kind": "ask_user_card" if turn["text"].lstrip().startswith("【提问卡选择】") else "user",
            "excerpt": excerpt,
            "chars_original": orig_len,
            "chars_kept": len(excerpt),
            "truncated": turn_trunc,
        }
        if blobs_folded > 0:
            turn_obj["blobs_folded"] = blobs_folded
        rendered_turns.append(turn_obj)
    return rendered_turns, omitted_turns, item_truncated, remaining_budget, budget_exhausted


def since(state: Path, cfg: dict, args) -> dict:
    """纯只读按时间窗口最新优先（时间戳降序）提取本机历史索引增量会话、预算摘录与确定性游标分页。"""
    after_dt, until_dt = validate_since_args(args)
    window = {
        "after": after_dt.isoformat(),
        "until": until_dt.isoformat() if until_dt is not None else None,
        "queried_at": now(),
    }
    project_candidates, unreg_cwd_token, unreg_case_id, filters_meta = _resolve_since_filters(cfg, args)
    filter_fp = digest(
        "since-v2",
        after_dt.isoformat(),
        until_dt.isoformat() if until_dt is not None else "",
        project_candidates,
        unreg_cwd_token,
        filters_meta["client"],
        filters_meta["include_revisions"],
    )
    cursor_raw = getattr(args, "cursor", None)
    cursor_bound: tuple[dt.datetime, str] | None = None
    if cursor_raw is not None:
        c_dt, c_path, c_fp = _decode_since_cursor(cursor_raw)
        if c_fp != filter_fp:
            raise ValueError("invalid_cursor")
        cursor_bound = (c_dt, c_path)

    try:
        index = resolve_readonly_index_path(state)
    except (OSError, ValueError):
        return _since_empty_response("index_unreadable", "index_unreadable", window, filters_meta)

    if not os.path.lexists(core.win_fs_path(index)):
        if _has_index_sidecar(index):
            return _since_empty_response("index_unreadable", "index_unreadable", window, filters_meta)
        return _since_empty_response("index_missing", "index_missing", window, filters_meta)

    def _in_window(stamp_dt: dt.datetime) -> bool:
        return stamp_dt >= after_dt and (until_dt is None or stamp_dt < until_dt)

    filtered_stats = {
        "revisions_skipped": 0,
        "non_chat_skipped": 0,
        "subagent_without_user_turns": 0,
    }
    conn: sqlite3.Connection | None = None
    try:
        conn = _open_readonly(index, busy_timeout_ms=2000)
        sessions_map, filtered_stats, notes_set = _scan_since_sessions(
            conn,
            project_candidates,
            unreg_cwd_token,
            unreg_case_id,
            filters_meta["client"],
            filters_meta["include_revisions"],
            _in_window,
        )
        matched_aggs = [agg for agg in sessions_map.values() if agg["has_in_window"]]
        total_matched = len(matched_aggs)
        if total_matched == 0:
            return _since_empty_response(
                "no_match", "no_match", window, filters_meta, filtered_stats, sorted(notes_set)
            )

        ordered_sessions: list[tuple[dt.datetime, str, dict]] = []
        for agg in matched_aggs:
            if agg["has_assumed"]:
                notes_set.add("assumed_utc")
            agg["volumes"].sort(key=lambda item: (item[0], item[1], item[2]))
            ordered_sessions.append((agg["activity_dt"], agg["volumes"][-1][2], agg))
        # 最新会话优先（活动时间戳降序，最新分卷路径降序消歧）
        ordered_sessions.sort(key=lambda row: (row[0], row[1]), reverse=True)

        if cursor_bound is not None:
            candidates = [row for row in ordered_sessions if (row[0], row[1]) < cursor_bound]
        else:
            candidates = ordered_sessions

        if not candidates:
            return _since_empty_response(
                "no_match", "no_match", window, filters_meta, filtered_stats, sorted(notes_set),
                total_matched=total_matched,
            )

        budget_exhausted = False
        any_item_truncated = False
        remaining_budget = SINCE_TOTAL_EXCERPT_BUDGET
        items: list[dict] = []

        for act_dt, latest_path, agg in candidates:
            if len(items) >= args.limit:
                break
            entry: dict = {
                "path": latest_path,
                "paths": [v[2] for v in agg["volumes"]],
                "project": agg["project"],
                "device": agg["device"],
                "client": agg["client"],
                "time": act_dt.isoformat(),
                "first_time": agg["first_dt"].isoformat(),
                "last_time": agg["last_dt"].isoformat(),
                "revision": agg["revision"],
                "user_turn_count": agg["user_turn_count"],
                "in_window_user_turn_count": agg["in_window_user_turn_count"],
            }
            if filters_meta["with_user_turns"]:
                rendered_turns, omitted_turns, item_trunc, new_budget, hit_budget = _render_since_user_turns(
                    conn, agg, _in_window, remaining_budget
                )
                if hit_budget and len(items) >= 1:
                    budget_exhausted = True
                    break
                remaining_budget = new_budget
                if hit_budget:
                    budget_exhausted = True
                if item_trunc:
                    any_item_truncated = True
                entry["user_turns"] = rendered_turns
                entry["omitted_turns"] = omitted_turns
                entry["truncated"] = item_trunc
            items.append(entry)

        omitted_sessions = max(0, len(candidates) - len(items))
        has_more = omitted_sessions > 0
        next_cursor = (
            _encode_since_cursor(candidates[len(items) - 1][0], candidates[len(items) - 1][1], filter_fp)
            if (has_more and items)
            else None
        )
        top_truncated = bool(has_more or any_item_truncated)
        if budget_exhausted:
            notes_set.add("response_budget_reached")

        return {
            "status": "ok",
            "source": "local_index",
            "window": window,
            "filters": filters_meta,
            "count": len(items),
            "total_matched": total_matched,
            "omitted_sessions": omitted_sessions,
            "truncated": top_truncated,
            "next_cursor": next_cursor,
            "filtered_stats": filtered_stats,
            "notes": sorted(notes_set),
            "items": items,
        }
    except (sqlite3.Error, OSError, ValueError, TypeError, UnicodeError) as exc:
        code = _classify_sqlite_error(exc) if isinstance(exc, sqlite3.OperationalError) else "index_unreadable"
        return _since_empty_response(code, code, window, filters_meta, filtered_stats)
    finally:
        if conn is not None:
            conn.close()

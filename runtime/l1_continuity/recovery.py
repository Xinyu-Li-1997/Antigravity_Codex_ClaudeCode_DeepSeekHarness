# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""会话原话增量记录、课题基准加载与压缩后静默上下文恢复。"""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import re
import stat
import sys
import threading
import weakref
from pathlib import Path
from typing import Any, Iterator

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.l1_continuity import transcript
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core, transcript  # type: ignore[no-redef]

DEFAULT_TOTAL_BUDGET = 8000
DEFAULT_ITEM_BUDGET = 1400
DEFAULT_ANCHOR_BUDGET = 2048
STOP_RECONCILE_TOOL_THRESHOLD = 20
CONTEXT_TOKEN_ADVISORY_THRESHOLD = 360_000
TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD = 400
SESSION_HEALTH_MARKER = "<!-- user-guard:session-health -->"
REDACTED_SECRET_TOKEN = "<REDACTED_SECRET>"
_CURSOR_PERSIST_STRIDE = 16384
_CONSTRAINT_HINT_RE = re.compile(r"(?:不要|严禁|禁止|必须|务必|别|注意|一并|所有|全部|不是|不能|不得|？|\?)")
_PEM_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN"
    + r"(?: [A-Z0-9]+)* PRIVATE KEY-----[\s\S]*?(?:-----END"
    + r"(?: [A-Z0-9]+)* PRIVATE KEY-----|\Z)"
)
_STD_SECRET_TOKEN_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9_.-])sk-[A-Za-z0-9_-]{16,}"
    r"|(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9_]{20,}"
    r"|(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{20,}"
    r"|(?<![A-Za-z0-9_])AIza[A-Za-z0-9_-]{20,}"
    r"|(?<![A-Za-z0-9_])AKIA[A-Z0-9]{16,32}(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])ya29\.[A-Za-z0-9_-][A-Za-z0-9_.-]{14,}[A-Za-z0-9_-]"
    r")"
)
_URL_USERINFO_PASS_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]{1,15}://[^/\s:@\"'`<>]+:)"
    r"(?!<REDACTED_SECRET>@)([^\s\"'`<>/#?]+)"
    r"(@[A-Za-z0-9.\[\]-]+)"
)
_PASSWD_KV_RE = re.compile(
    r"((?:[\"']?(?:密码|口令)|(?<![A-Za-z0-9_])[\"']?(?:password|passwd))(?![A-Za-z0-9_])[\"']?"
    r"[ \t]*(?:[：:]|=(?!=))[ \t]*)"
    r"(?!<REDACTED_SECRET>|[\"']<REDACTED_SECRET>[\"'])"
    r"(\"[^\"\r\n]*\"|'[^'\r\n]*'|[A-Za-z_][A-Za-z0-9_.]*\([^()\r\n]*\)|[^\s\"',;})\]>，。；！？、]+)",
    re.I,
)
_CODE_COLON_KEYWORDS = frozenset({
    "str", "bytes", "int", "float", "bool", "list", "dict", "set", "tuple",
    "any", "none", "optional[str]", "pass", "return", "break", "continue", "raise", "...",
})
_GENERIC_TYPE_BASES = frozenset({"list", "dict", "set", "tuple", "optional"})
_RECEIPT_STEM_RE = re.compile(r"^\d{8}_\d{6}_([A-Za-z0-9_-]+)_([A-Za-z0-9_-]+)$")
_HELD_PHASE_LOCKS = threading.local()
_PHASE_THREAD_LOCKS_GUARD = threading.Lock()
_PHASE_THREAD_LOCKS: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()


_CLI_PASSWD_ARG_RE = re.compile(
    r"((?:\bsshpass[ \t]+-p|(?<![A-Za-z0-9_-])--(?:password|passwd|api[_-]?key|secret|token))[ \t]+)"
    r"(?!<REDACTED_SECRET>|[\"']<REDACTED_SECRET>[\"'])"
    r"(\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s\"',;})\]>]+)",
    re.I,
)
_EXPECT_SEND_PASS_RE = re.compile(
    r"(\bsend(?:[ \t]+--)?[ \t]+)"
    r"(\"[^\"\r\n]*\\r\"|'[^'\r\n]*\\r')",
    re.I,
)
_REVIEW_VETO_SUMMARY_RE = re.compile(
    r"(?:暂不建议封版|不建议封版|审查否决|阻断放行|VERDICT:\s*REJECT\b|未通过审查)",
    re.I,
)
_REVIEW_NEEDS_EVIDENCE_RE = re.compile(r"(?:VERDICT:\s*NEEDS_EVIDENCE\b|待补证据)", re.I)


def _get_handoff() -> Any:
    try:
        from runtime.l1_continuity import handoff as _handoff
    except ModuleNotFoundError as _exc:
        if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
            raise
        from _lib import handoff as _handoff  # type: ignore[no-redef]
    return _handoff


def mask_sensitive_user_text(text: str) -> str:
    """对用户文本中的高置信度私钥块、标准 API 令牌、URL 口令段、命令行口令参数与显式口令键值做窄域掩码。"""
    if not isinstance(text, str) or not text:
        return ""
    out = _PEM_KEY_BLOCK_RE.sub(REDACTED_SECRET_TOKEN, text)
    out = _URL_USERINFO_PASS_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}\3", out)
    out = _STD_SECRET_TOKEN_RE.sub(REDACTED_SECRET_TOKEN, out)
    out = _CLI_PASSWD_ARG_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}", out)
    out = _EXPECT_SEND_PASS_RE.sub(rf'\1"{REDACTED_SECRET_TOKEN}\\r"', out)

    def _replace_kv(match: re.Match[str]) -> str:
        prefix, raw_val = match.group(1), match.group(2)
        tail = ""
        while raw_val and (
            raw_val[-1] in ",;"
            or (raw_val[-1] == "}" and "{" not in raw_val)
            or (raw_val[-1] == "]" and "[" not in raw_val)
            or (raw_val[-1] == ")" and "(" not in raw_val)
        ):
            tail = raw_val[-1] + tail
            raw_val = raw_val[:-1]
        if not raw_val:
            return match.group(0)
        if len(raw_val) >= 2 and raw_val[0] in ('"', "'") and raw_val[-1] == raw_val[0]:
            qch = raw_val[0]
            inner = raw_val[1:-1]
            if not inner or inner == REDACTED_SECRET_TOKEN:
                return match.group(0)
            return f"{prefix}{qch}{REDACTED_SECRET_TOKEN}{qch}{tail}"
        if "(" in raw_val and raw_val.endswith(")"):
            return match.group(0)
        low_val = raw_val.strip().lower()
        if ":" in prefix and (
            low_val in _CODE_COLON_KEYWORDS or low_val.split("[", 1)[0] in _GENERIC_TYPE_BASES
        ):
            return match.group(0)
        return f"{prefix}{REDACTED_SECRET_TOKEN}{tail}"

    return _PASSWD_KV_RE.sub(_replace_kv, out)


def _clip(text: str, limit: int, ratio: float = 0.55) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    marker = " …[中段已折叠]… "
    if limit <= len(marker) + 2:
        return text[: max(0, limit - 1)] + "…"
    room = limit - len(marker)
    head = max(1, min(room - 1, int(room * ratio)))
    return text[:head] + marker + text[-(room - head) :]


def _user_words_file(state_dir: Path, session_id: str) -> Path:
    return state_dir / "user-words" / f"{session_id}.jsonl"


def _read_last_recorded_user_word(path: Path) -> str | None:
    """在文件锁内读取原话文件末尾最后一条记录；单行超 16KB 或结构异常时返回 None 触发全量回退。"""
    try:
        fs_path = core.win_fs_path(core.strip_win_extended_drive(path).expanduser().absolute())
        st = fs_path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            return None
        if st.st_size == 0:
            return ""
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_path, flags), "rb") as fp:
            if not os.path.samestat(os.fstat(fp.fileno()), st):
                return None
            tail_len = min(st.st_size, 16384)
            fp.seek(st.st_size - tail_len)
            chunk = fp.read(tail_len)
        lines = [ln for ln in chunk.split(b"\n") if ln.strip()]
        if not lines:
            return ""
        if tail_len < st.st_size and len(lines) == 1 and not chunk.startswith(b"\n"):
            return None
        row = json.loads(lines[-1].decode("utf-8", errors="replace"))
        if isinstance(row, dict) and isinstance(row.get("content"), str):
            return row["content"]
    except (OSError, ValueError):
        return None
    return None


def append_user_prompt(state_dir: Path, session_id: str, text: str) -> bool:
    """带锁尾部去重并单行追加本会话用户原话，连续重复内容自动跳过。"""
    cleaned = mask_sensitive_user_text(transcript.clean_user_text(text))
    if not cleaned or not transcript.valid_session_id(session_id):
        return False
    target = core.strip_win_extended_drive(_user_words_file(state_dir, session_id)).expanduser().absolute()
    fs_target = core.win_fs_path(target)
    lock_file = state_dir / "user-words" / f".{session_id}.lock"
    with core.advisory_file_lock(lock_file, timeout_sec=1.5, dir_mode=0o700):
        entry_line = (
            json.dumps(
                {
                    "content": cleaned,
                    "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        if core.is_safe_local_path(target) and fs_target.is_file():
            last_content = _read_last_recorded_user_word(target)
            if last_content is None:
                existing = load_recorded_user_words(state_dir, session_id)
                last_content = existing[-1].get("content", "") if existing else ""
            if last_content == cleaned:
                return False
            try:
                st = fs_target.lstat()
                if stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
                    need_nl = False
                    rflags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                    if st.st_size > 0:
                        with os.fdopen(os.open(fs_target, rflags), "rb") as rfp:
                            rfp.seek(st.st_size - 1)
                            need_nl = rfp.read(1) != b"\n"
                    aflags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                    fd = os.open(fs_target, aflags)
                    with os.fdopen(fd, "wb") as fp:
                        if os.path.samestat(os.fstat(fp.fileno()), st):
                            raw_append = (b"\n" if need_nl else b"") + core.sanitize_surrogates(entry_line).encode("utf-8")
                            fp.write(raw_append)
                            fp.flush()
                            return True
            except OSError:
                pass
            existing = load_recorded_user_words(state_dir, session_id)
            if existing and existing[-1].get("content") == cleaned:
                return False
            lines = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in existing) + entry_line
            core.atomic_write_text(target, lines, reject_hardlink=True, dir_mode=0o700)
            return True
        core.atomic_write_text(target, entry_line, reject_hardlink=True, dir_mode=0o700)
    return True


def load_recorded_user_words(state_dir: Path, session_id: str) -> list[dict[str, str]]:
    if not transcript.valid_session_id(session_id):
        return []
    path = core.strip_win_extended_drive(_user_words_file(state_dir, session_id)).expanduser().absolute()
    fs_path = core.win_fs_path(path)
    if not (core.is_safe_local_path(path) and fs_path.is_file()):
        return []
    records: list[dict[str, str]] = []
    try:
        with fs_path.open("rb") as fp:
            for _s, _e, raw, _c in core.iter_jsonl_lf_lines(fp):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("content"), str) and row["content"].strip():
                    records.append({"content": row["content"], "timestamp": str(row.get("timestamp") or "")})
    except OSError:
        return []
    return records


def load_project_anchors(cwd: Path, max_chars: int = DEFAULT_ANCHOR_BUDGET) -> str:
    """读取课题基准声明 `.cae/project_anchors.md` 或根目录 `project_anchors.md`（max_chars 为规范化正文字符容量）。"""
    base_cwd = core.strip_win_extended_drive(cwd).expanduser().absolute()
    prefix = "### 课题基准声明\n\n"
    for rel in (".cae/project_anchors.md", "project_anchors.md"):
        cand = base_cwd / rel
        if core.is_safe_local_path(cand) and core.win_fs_path(cand).is_file():
            try:
                text = (
                    core.read_bounded_bytes(
                        cand,
                        262144,
                        allow_zero_nlink=core._is_cloud_sync_path(cand),
                    )
                    .decode("utf-8-sig", errors="replace")
                    .replace("\r\n", "\n")
                    .replace("\r", "\n")
                    .strip()
                )
                if text and max_chars > 0:
                    return prefix + _clip(text, max_chars)
            except (OSError, ValueError):
                continue
    return ""


def _is_pid_alive(pid: Any) -> bool:
    """跨平台只读检测进程 PID 是否仍在运行（不向目标进程发送控制信号）。"""
    if type(pid) is not int or pid <= 0 or pid > 0x7FFFFFFF:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_proc = kernel32.OpenProcess
        open_proc.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        open_proc.restype = wintypes.HANDLE
        get_exit = kernel32.GetExitCodeProcess
        get_exit.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        get_exit.restype = wintypes.BOOL
        close_h = kernel32.CloseHandle
        close_h.argtypes = (wintypes.HANDLE,)
        close_h.restype = wintypes.BOOL

        handle = open_proc(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD(0)
            if not get_exit(handle, ctypes.byref(code)):
                return False
            return int(code.value) == 259
        finally:
            close_h(handle)

    proc_status = Path(f"/proc/{pid}/status")
    with contextlib.suppress(OSError):
        for ln in proc_status.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("State:"):
                return "\tZ" not in ln and " Z " not in ln
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _classify_receipt_status(data: dict[str, Any], raw_summary: str) -> str:
    verdict = str(data.get("verdict") or "").strip().lower()
    rev_tok = str(data.get("review_decision_token") or "").strip().upper()
    code = data.get("exit_code")
    vcode = data.get("verify_exit_code")
    if verdict == "rejected_scope_violation":
        return "越界已拒绝"
    if verdict == "rejected_timeout_dirty":
        return "超时修改已回滚"
    if verdict in ("rejected_verify_failed",) or (type(vcode) is int and vcode != 0):
        if type(vcode) is int and vcode != 0:
            if type(code) is int and code not in (0, vcode) and str(data.get("error_code") or "") != "verify_failed":
                return f"退出码 {code}, 自检失败 rc={vcode}"
            return f"自检失败 rc={vcode}"
        return "自检失败"
    if (
        verdict in ("review_rejected", "vetoed", "rejected")
        or rev_tok == "REJECT"
        or (code == 0 and _REVIEW_VETO_SUMMARY_RE.search(raw_summary))
    ):
        return "审查否决"
    if (
        verdict == "needs_evidence"
        or rev_tok == "NEEDS_EVIDENCE"
        or (code == 0 and _REVIEW_NEEDS_EVIDENCE_RE.search(raw_summary))
    ):
        return "待补证据"
    if verdict == "review_approved" or rev_tok == "APPROVE":
        return "审查通过"
    if code == 0:
        return "成功"
    return f"退出码 {code}" if type(code) is int else "未知"


def _local_state_receipt_dir(base_cwd: Path) -> Path | None:
    norm_key = os.path.normcase(os.path.normpath(str(base_cwd))).replace("\\", "/")
    slug = hashlib.sha256(norm_key.encode("utf-8", errors="replace")).hexdigest()[:16]
    override = os.environ.get("UGUARD_RECEIPT_STATE_DIR")
    if override:
        root = core.strip_win_extended_drive(Path(override)).expanduser().absolute()
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        root = core.strip_win_extended_drive(Path(os.environ["LOCALAPPDATA"]) / "cae-harness" / "receipts").absolute()
    else:
        root = core.strip_win_extended_drive(Path.home() / ".local" / "state" / "cae-harness" / "receipts").absolute()
    cand = root / slug
    return cand if core.is_safe_local_path(cand) else None


def collect_recent_receipts(cwd: Path, max_items: int = 5, max_chars: int = 1600) -> str:
    """读取最近子代理回执摘要（含运行中占位回执、损坏或超限回退流日志及结构化审查结论诊断）。"""
    base_cwd = core.strip_win_extended_drive(cwd).expanduser().absolute()
    json_files: list[Path] = []
    stream_map: dict[str, tuple[str, Path]] = {}
    seen_json: set[str] = set()
    stream_suffix = ".stream.jsonl"
    cand_dirs: list[Path] = [base_cwd / ".agents/subagent_receipts", base_cwd / "state/receipts", base_cwd / ".cae/cloud_status"]
    local_rdir = _local_state_receipt_dir(base_cwd)
    if local_rdir is not None:
        cand_dirs.insert(0, local_rdir)
    for rdir in cand_dirs:
        fs_rdir = core.win_fs_path(rdir)
        if not (core.is_safe_local_path(rdir) and fs_rdir.is_dir()):
            continue
        try:
            for entry in fs_rdir.iterdir():
                clean_entry = core.strip_win_extended_drive(entry)
                if not (core.is_safe_local_path(clean_entry) and core.win_fs_path(clean_entry).is_file()):
                    continue
                low_name = clean_entry.name.lower()
                if low_name.endswith(".json"):
                    norm_stem = clean_entry.name[:-5]
                    for sfx in (".final", ".running", "_finished", "_started"):
                        if norm_stem.lower().endswith(sfx):
                            norm_stem = norm_stem[: -len(sfx)]
                            break
                    dedup_key = f"{os.path.normcase(norm_stem)}::{low_name}"
                    if dedup_key not in seen_json:
                        seen_json.add(dedup_key)
                        json_files.append(clean_entry)
                elif low_name.endswith(stream_suffix):
                    base_raw = clean_entry.name[: -len(stream_suffix)]
                    base_key = os.path.normcase(base_raw)
                    if base_raw and base_key not in stream_map:
                        stream_map[base_key] = (base_raw, clean_entry)
        except OSError:
            continue

    def _safe_mtime_path(p: Path) -> float:
        try:
            return core.win_fs_path(p).stat().st_mtime
        except OSError:
            return 0.0

    # 对同一运行标识优先采用终态文件（.final / _finished / 普通 .json），遮蔽对应 .running / _started 占位文件
    parsed_entries: dict[str, tuple[float, str]] = {}
    valid_json_bases: set[str] = set()
    invalid_json_bases: set[str] = set()

    def _json_priority(p: Path) -> tuple[int, float]:
        ln = p.name.lower()
        if ln.endswith((".final.json", "_finished.json")):
            rank = 3
        elif ln.endswith((".running.json", "_started.json")):
            rank = 1
        else:
            rank = 2
        return (rank, _safe_mtime_path(p))

    for fp in sorted(json_files, key=_json_priority, reverse=True):
        stem_clean = fp.name[:-5]
        for sfx in (".final", ".running", "_finished", "_started"):
            if stem_clean.lower().endswith(sfx):
                stem_clean = stem_clean[: -len(sfx)]
                break
        if stem_clean.lower().startswith("receipt_"):
            stem_clean = stem_clean[8:]
        base_key = os.path.normcase(stem_clean)
        if base_key in valid_json_bases:
            continue
        try:
            data = json.loads(
                core.read_bounded_bytes(
                    fp,
                    65536,
                    allow_zero_nlink=core._is_cloud_sync_path(fp),
                ).decode("utf-8-sig")
            )
        except (OSError, ValueError):
            invalid_json_bases.add(base_key)
            continue
        if not isinstance(data, dict):
            invalid_json_bases.add(base_key)
            continue
        valid_json_bases.add(base_key)
        target = str(data.get("target") or "subagent")
        rid = str(data.get("receipt_id") or stem_clean)
        raw_status = str(data.get("status") or "").strip().lower()
        if raw_status in ("running", "started"):
            pid = data.get("pid")
            status = "运行中" if _is_pid_alive(pid) else "中断未完成"
            raw_summary = str(data.get("summary") or "").strip() or (
                f"pid={pid}" if type(pid) is int else "未写入终态回执"
            )
        else:
            raw_summary = str(data.get("summary") or data.get("error_detail") or "").strip()
            status = _classify_receipt_status(data, raw_summary)
        summary = _clip(mask_sensitive_user_text(raw_summary).replace("\n", " "), 240)
        parsed_entries[base_key] = (_safe_mtime_path(fp), f"- [{target}] {rid} ({status}): {summary}")

    for base_key, (base_raw, sfp) in stream_map.items():
        if base_key in valid_json_bases:
            continue
        m_stem = _RECEIPT_STEM_RE.match(base_raw)
        target = m_stem.group(1) if m_stem else "subagent"
        rid = m_stem.group(2) if m_stem else base_raw
        reason = "回执超限或损坏，回退流日志" if base_key in invalid_json_bases else "中断无终态回执"
        parsed_entries[base_key] = (_safe_mtime_path(sfp), f"- [{target}] {rid} ({reason}): 流日志 {sfp.name}")

    if not parsed_entries:
        return ""
    ordered = sorted(parsed_entries.values(), key=lambda kv: kv[0], reverse=True)
    lines: list[str] = ["### 近期子代理回执"]
    used = len(lines[0])
    for _mt, item in ordered[:max_items]:
        if used + len(item) + 1 > max_chars:
            break
        lines.append(item)
        used += len(item) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


def _format_user_window(records: list[dict[str, str]], limit: int) -> str:
    """高信噪比历轮用户原话窗口：先折叠长转贴、跳过低信号短句抢占，优先完整保留全部实质指令与否定约束。"""
    if not records:
        return ""
    title = "### 本会话用户原话\n"
    gap = "\n…[已略过低信号短句或超长历史]…\n"
    n = len(records)
    condensed = [
        transcript.condense_user_instruction(mask_sensitive_user_text(str(r.get("content") or "")))
        for r in records
    ]
    substantive = [i for i in range(n) if (condensed[i] and not transcript.is_low_signal_ping(condensed[i])) or i == n - 1]
    if not substantive:
        substantive = list(range(n))

    room = max(96, limit - len(title) - len(gap) * 2)
    must_keep: list[int] = [substantive[0]]
    if substantive[-1] != substantive[0]:
        must_keep.append(substantive[-1])

    middle = [i for i in reversed(substantive) if i not in must_keep]
    constraint_mid = [i for i in middle if _CONSTRAINT_HINT_RE.search(condensed[i])]
    other_mid = [i for i in middle if i not in constraint_mid]
    low_pings = [i for i in reversed(range(n)) if i not in substantive]
    priority_order = must_keep + constraint_mid + other_mid + low_pings

    per_item_cap = min(DEFAULT_ITEM_BUDGET, max(120, room // max(1, min(len(substantive), 14))))

    def _render_turn(idx: int, cap: int) -> str:
        hdr = f"\n#### 轮次 {idx + 1}\n"
        body_cap = max(24, cap - len(hdr))
        return hdr + _clip(condensed[idx], body_cap)

    chosen: dict[int, str] = {}
    used = 0
    for idx in priority_order:
        blk = _render_turn(idx, per_item_cap)
        if idx in must_keep or used + len(blk) <= room:
            chosen[idx] = blk
            used += len(blk)
        elif room - used >= 48 and idx in substantive:
            # 对关键实质轮次宁可紧缩展示，也避免因预算紧缩而被整段省略
            shrunk = _render_turn(idx, room - used)
            if used + len(shrunk) <= room:
                chosen[idx] = shrunk
                used += len(shrunk)

    ordered = sorted(chosen.keys())
    parts: list[str] = [title]
    prev = -1
    for idx in ordered:
        if prev >= 0 and idx > prev + 1:
            parts.append(gap)
        parts.append(chosen[idx])
        prev = idx
    return "".join(parts)[:limit]


def resolve_user_words(payload: dict[str, Any], *, client: str, state_dir: Path) -> list[dict[str, str]]:
    """按优先级收集本会话用户原话：转录文件 → 本地增量记录 → Codex 只读 SQLite 快照，并补齐截断前历史与未刷入尾项。"""
    sid = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or payload.get("thread_id") or "").strip()
    tp_raw = payload.get("transcript_path") or payload.get("transcriptPath") or payload.get("transcript")
    records: list[dict[str, str]] = []
    if isinstance(tp_raw, str) and tp_raw.strip():
        records = [
            {**r, "content": mask_sensitive_user_text(str(r.get("content") or ""))}
            for r in transcript.extract_user_words_from_jsonl(Path(tp_raw).expanduser(), sid)
        ]
    recorded = [
        {**r, "content": mask_sensitive_user_text(str(r.get("content") or ""))}
        for r in (load_recorded_user_words(state_dir, sid) if sid else [])
    ]
    submitted = mask_sensitive_user_text(transcript.clean_user_text(transcript.submitted_user_text(payload)))

    if not records and recorded:
        records = list(recorded)
    elif records and recorded:
        rec_contents = [str(r.get("content") or "") for r in recorded]
        tp_contents = [str(r.get("content") or "") for r in records]
        best_idx: int | None = None
        best_overlap = 0
        for idx in range(len(rec_contents) - 1, -1, -1):
            overlap = min(len(tp_contents), len(rec_contents) - idx)
            if overlap > best_overlap and rec_contents[idx : idx + overlap] == tp_contents[:overlap]:
                best_overlap = overlap
                best_idx = idx
        if best_idx is not None:
            records = [*recorded[:best_idx], *records, *recorded[best_idx + len(tp_contents) :]]
        else:
            hist_source = recorded[:-1] if submitted and rec_contents[-1] == submitted else recorded
            tp_set = set(tp_contents)
            prefix = [r for r in hist_source if str(r.get("content") or "") not in tp_set]
            records = [*prefix, *records]
            if not submitted and recorded[-1].get("content") not in {r.get("content") for r in records}:
                records = [*records, recorded[-1]]

    if not records and client == "codex" and sid:
        records = [
            {**r, "content": mask_sensitive_user_text(str(r.get("content") or ""))}
            for r in transcript.extract_codex_sqlite_user_words(sid)
        ]

    if submitted:
        ts = recorded[-1].get("timestamp", "") if recorded and recorded[-1].get("content") == submitted else ""
        if not records or records[-1].get("content") != submitted:
            records = [*records, {"content": submitted, "timestamp": ts}]
    return records


def _extract_session_id(payload: dict[str, Any]) -> str:
    return str(
        payload.get("session_id")
        or payload.get("sessionId")
        or payload.get("conversationId")
        or payload.get("thread_id")
        or ""
    ).strip()


def _resolve_session_activity(
    payload: dict[str, Any],
    state_dir: Path,
    _activity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(_activity, dict):
        return _activity
    sid = _extract_session_id(payload)
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    if not (isinstance(tp_raw, str) and tp_raw.strip()):
        return {}
    tp_path = core.strip_win_extended_drive(Path(tp_raw)).expanduser().absolute()
    if not (core.is_safe_local_path(tp_path) and core.win_fs_path(tp_path).is_file()):
        return {}
    st = load_phase_anchor_state(state_dir, sid, str(tp_path))
    prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
    return transcript.inspect_turn_activity(tp_path, sid, prev_cursor=prev_cursor, _path_verified=True)


def _build_session_health_advisory(
    state_dir: Path,
    sid: str,
    act: dict[str, Any],
    *,
    include_compactions: bool,
) -> str:
    handoff_mod = _get_handoff()
    mode, compact_limit = handoff_mod.load_handoff_policy(state_dir)
    if mode == "off":
        return ""
    tokens = int(act.get("latest_context_tokens", 0))
    total_steps = int(act.get("total_tool_steps", 0))
    reasons: list[str] = []
    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD:
        reasons.append(f"单步上下文占用 {tokens} tokens（阈值 {CONTEXT_TOKEN_ADVISORY_THRESHOLD}）")
    if total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        reasons.append(f"累计工具步数 {total_steps} 步（阈值 {TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD}）")
    if include_compactions:
        compactions = max(handoff_mod.get_compaction_count(state_dir, sid), int(act.get("checkpoint_count", 0)))
        if compact_limit > 0 and compactions >= compact_limit:
            reasons.append(f"已压缩 {compactions} 次（阈值 {compact_limit}）")
    if not reasons:
        return ""
    return (
        f"{SESSION_HEALTH_MARKER}\n"
        f"【user-guard 会话健康度提示】当前会话{'、'.join(reasons)}，长上下文后段注意力可能衰减；"
        "建议在本阶段收尾后将已确认结论与否决支线整理写入 `.cae/project_anchors.md` 并适时整理交接摘要开启新会话。"
    )


def build_recovery_context(
    cwd: Path,
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    max_total_chars: int = DEFAULT_TOTAL_BUDGET,
    _activity: dict[str, Any] | None = None,
    _suppress_health: bool | None = None,
) -> str:
    """拼装压缩或续接恢复上下文（总长度刚性受限）。"""
    sid = _extract_session_id(payload)
    records = resolve_user_words(payload, client=client, state_dir=state_dir)
    anchors = load_project_anchors(cwd, max_chars=min(DEFAULT_ANCHOR_BUDGET, max(512, max_total_chars // 3)))
    receipts = collect_recent_receipts(cwd, max_chars=min(1600, max_total_chars // 4))
    act = _resolve_session_activity(payload, state_dir, _activity)
    if _suppress_health is None:
        tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
        tp_key = (
            str(core.strip_win_extended_drive(Path(tp_raw)).expanduser().absolute())
            if isinstance(tp_raw, str) and tp_raw.strip()
            else ""
        )
        _suppress_health = bool(
            load_phase_anchor_state(state_dir, sid, tp_key).get("saturation_advisory_emitted", False)
        )
    health_note = (
        ""
        if _suppress_health
        else _build_session_health_advisory(state_dir, sid, act, include_compactions=True)
    )
    used = len(anchors) + len(receipts) + len(health_note) + 96
    words_block = _format_user_window(records, max(512, max_total_chars - used)) if records else ""
    sections = [s for s in (anchors, words_block, receipts) if s]
    if not sections:
        return ""
    if health_note:
        sections.append(health_note)
    header = "<!-- user-guard:recovery -->\n以下为自动恢复的本会话上下文摘要（关键决定与代码仍以原文件为准）：\n\n"
    return (header + "\n\n".join(sections))[:max_total_chars]


def _resolve_cwd(payload: dict[str, Any]) -> Path:
    raw = payload.get("cwd") or payload.get("workspace") or os.getcwd()
    return Path(str(raw)).expanduser()


def _agy_inject(text: str) -> dict[str, Any]:
    if not text:
        return {"injectSteps": []}
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}


def _phase_anchor_file(state_dir: Path, sid: str, transcript_path: Any = "") -> Path:
    return state_dir / "phase_anchor" / f"{transcript.safe_session_key(sid, transcript_path)}.json"


def _phase_anchor_lock_file(state_dir: Path, sid: str, transcript_path: Any = "") -> Path:
    return state_dir / "phase_anchor" / f".{transcript.safe_session_key(sid, transcript_path)}.lock"


@contextlib.contextmanager
def phase_anchor_lock(state_dir: Path, sid: str, transcript_path: Any = "") -> Iterator[None]:
    """保护阶段状态文件读改写临界区，支持同线程重入并防止跨线程或跨进程并发覆盖。"""
    if not sid and not str(transcript_path or "").strip():
        yield
        return
    lock_file = _phase_anchor_lock_file(state_dir, sid, transcript_path)
    lock_key = os.path.normcase(str(core.strip_win_extended_drive(lock_file).expanduser().absolute()))
    with _PHASE_THREAD_LOCKS_GUARD:
        tlock = _PHASE_THREAD_LOCKS.get(lock_key)
        if tlock is None:
            tlock = threading.RLock()
            _PHASE_THREAD_LOCKS[lock_key] = tlock
    with tlock:
        held: set[str] | None = getattr(_HELD_PHASE_LOCKS, "keys", None)
        if held is None:
            held = set()
            _HELD_PHASE_LOCKS.keys = held
        if lock_key in held:
            yield
            return
        with contextlib.ExitStack() as stack:
            stack.enter_context(core.advisory_file_lock(lock_file, timeout_sec=1.5, dir_mode=0o700))
            held.add(lock_key)
            try:
                yield
            finally:
                held.discard(lock_key)


def load_phase_anchor_state(state_dir: Path, sid: str, transcript_path: Any = "") -> dict[str, Any]:
    """读取本会话阶段收尾注入与增量游标状态（缺省或损坏时返回安全初值）。"""
    default: dict[str, Any] = {
        "last_checkpoint_step": -1,
        "last_plan_review_step": -1,
        "last_checklist_completed_seq": -1,
        "last_injected_user_turn": 0,
        "last_injected_tool_steps": 0,
        "anchors_injected": False,
        "saturation_advisory_emitted": False,
        "last_recorded_prompt_digest": "",
        "cursor": None,
    }
    if not sid and not str(transcript_path or "").strip():
        return default
    path = core.strip_win_extended_drive(_phase_anchor_file(state_dir, sid, transcript_path)).expanduser().absolute()
    if core.is_safe_local_path(path) and core.win_fs_path(path).is_file():
        try:
            saved = json.loads(core.read_bounded_bytes(path, 32768).decode("utf-8-sig"))
            if isinstance(saved, dict):
                return {**default, **saved}
        except (OSError, ValueError):
            pass
    # 兼容读取旧版 compaction/{sid}.json 以防升级首轮重复注入同一 CHECKPOINT
    if sid:
        legacy_cp = core.strip_win_extended_drive(
            state_dir / "compaction" / f"{transcript.safe_session_key(sid)}.json"
        ).expanduser().absolute()
        if core.is_safe_local_path(legacy_cp) and core.win_fs_path(legacy_cp).is_file():
            try:
                saved = json.loads(core.read_bounded_bytes(legacy_cp, 16384).decode("utf-8-sig"))
                if isinstance(saved, dict) and type(saved.get("lastInjectedCheckpointStep")) is int:
                    default["last_checkpoint_step"] = saved["lastInjectedCheckpointStep"]
            except (OSError, ValueError):
                pass
    return default


def _cursor_snapshot(act: dict[str, Any]) -> dict[str, Any]:
    return {
        "scan_offset": int(act.get("scan_offset", 0)),
        "user_turn_count": int(act.get("user_turn_count", 0)),
        "substantive_user_turns": int(act.get("substantive_user_turns", 0)),
        "turn_tool_steps": int(act.get("turn_tool_steps", 0)),
        "total_tool_steps": int(act.get("total_tool_steps", 0)),
        "checkpoint_count": int(act.get("checkpoint_count", 0)),
        "latest_context_tokens": int(act.get("latest_context_tokens", 0)),
        "latest_plan_review_step": int(act.get("latest_plan_review_step", -1)),
        "latest_checkpoint_step": int(act.get("latest_checkpoint_step", -1)),
        "checklist_seen_in_turn": bool(act.get("checklist_seen_in_turn", False)),
        "checklist_in_progress": bool(act.get("checklist_in_progress", False)),
        "checklist_completed_seq": int(act.get("checklist_completed_seq", -1)),
        "plan_mode_requested": bool(act.get("plan_mode_requested", False)),
        "turn_has_write_or_exit": bool(act.get("turn_has_write_or_exit", False)),
        "turn_is_readonly_plan": bool(act.get("turn_is_readonly_plan", False)),
        "turn_launched_async_orchestration": bool(act.get("turn_launched_async_orchestration", False)),
        "last_user_digest": str(act.get("last_user_digest") or ""),
        "seen_user_step_keys": list(act.get("seen_user_step_keys") or []),
        "pending_card": act.get("pending_card"),
        "file_id": str(act.get("file_id") or ""),
        "mtime_ns": int(act.get("mtime_ns", 0)),
        "ctime_ns": int(act.get("ctime_ns", 0)),
        "boundary_digest": str(act.get("boundary_digest") or ""),
    }


def save_phase_anchor_state(state_dir: Path, sid: str, state: dict[str, Any], transcript_path: Any = "") -> None:
    if not sid and not str(transcript_path or "").strip():
        return
    try:
        with phase_anchor_lock(state_dir, sid, transcript_path):
            core.atomic_write_json(
                _phase_anchor_file(state_dir, sid, transcript_path),
                state,
                reject_hardlink=True,
                dir_mode=0o700,
            )
    except (TimeoutError, OSError):
        pass


def build_phase_reconcile_context(
    cwd: Path,
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    max_total_chars: int = 1800,
    _activity: dict[str, Any] | None = None,
    _suppress_health: bool | None = None,
) -> str:
    """构造清单完成或收尾前的紧凑用户历轮指令与课题基准核对清单。"""
    sid = _extract_session_id(payload)
    records = resolve_user_words(payload, client=client, state_dir=state_dir)
    anchors = load_project_anchors(cwd, max_chars=min(450, max_total_chars // 4))
    act = _resolve_session_activity(payload, state_dir, _activity)
    if _suppress_health is None:
        tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
        tp_key = (
            str(core.strip_win_extended_drive(Path(tp_raw)).expanduser().absolute())
            if isinstance(tp_raw, str) and tp_raw.strip()
            else ""
        )
        _suppress_health = bool(load_phase_anchor_state(state_dir, sid, tp_key).get("saturation_advisory_emitted", False))
    health_note = (
        ""
        if _suppress_health
        else _build_session_health_advisory(state_dir, sid, act, include_compactions=True)
    )
    footer = (
        "当前阶段清单或工具执行已收尾。输出最终汇报或提请决策前，须逐条回对上方本会话用户历轮指令与约束"
        "（含已采集的子代理审查要点），确认无曲解、无漏项。"
    )
    header = "<!-- user-guard:phase-reanchor -->\n"
    reserved = len(header) + len(anchors) + len(footer) + len(health_note) + 24
    words_block = _format_user_window(records, max(256, max_total_chars - reserved)) if records else ""
    if not words_block and not anchors:
        return ""
    sections = [s for s in (anchors, words_block, footer, health_note) if s]
    return (header + "\n\n".join(sections))[:max_total_chars]


def handle_prompt_submit(payload: dict[str, Any], *, client: str, state_dir: Path) -> dict[str, Any]:
    """记录用户输入；在压缩恢复、阶段审查、首次课题基准或首次越过长会话衰减阈值时单次注入。"""
    if transcript.is_subagent_payload(payload):
        return _agy_inject("") if client == "antigravity" else {}
    sid = _extract_session_id(payload)
    prompt = transcript.submitted_user_text(payload)
    inv_num = payload.get("invocationNum")
    is_agy_followup = client == "antigravity" and type(inv_num) is int and inv_num > 0

    cwd = _resolve_cwd(payload)
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    tp_path = (
        core.strip_win_extended_drive(Path(tp_raw)).expanduser().absolute()
        if isinstance(tp_raw, str) and tp_raw.strip()
        else None
    )
    tp_verified = bool(
        tp_path is not None and core.is_safe_local_path(tp_path) and core.win_fs_path(tp_path).is_file()
    )
    tp_key_source = str(tp_path) if tp_verified else ""

    try:
        with phase_anchor_lock(state_dir, sid, tp_key_source):
            st = load_phase_anchor_state(state_dir, sid, tp_key_source)
            prompt_digest_updated = False
            agy_interjection = False
            if sid and prompt:
                masked_prompt = mask_sensitive_user_text(prompt)
                prompt_digest = hashlib.sha256(masked_prompt.encode("utf-8", errors="replace")).hexdigest()
                prev_prompt_digest = str(st.get("last_recorded_prompt_digest") or "")
                uw_target = core.strip_win_extended_drive(_user_words_file(state_dir, sid)).expanduser().absolute()
                if is_agy_followup and not prev_prompt_digest:
                    if core.is_safe_local_path(uw_target) and core.win_fs_path(uw_target).is_file():
                        last_disk_word = _read_last_recorded_user_word(uw_target)
                        if last_disk_word is None:
                            existing_words = load_recorded_user_words(state_dir, sid)
                            last_disk_word = existing_words[-1].get("content", "") if existing_words else ""
                        if last_disk_word:
                            prev_prompt_digest = hashlib.sha256(
                                mask_sensitive_user_text(last_disk_word).encode("utf-8", errors="replace")
                            ).hexdigest()
                should_record = (not is_agy_followup) or (
                    bool(prev_prompt_digest) and prompt_digest != prev_prompt_digest
                )
                if should_record and masked_prompt and transcript.valid_session_id(sid):
                    if is_agy_followup:
                        agy_interjection = True
                    try:
                        wrote = append_user_prompt(state_dir, sid, masked_prompt)
                        on_disk = wrote
                        if not on_disk and core.is_safe_local_path(uw_target) and core.win_fs_path(uw_target).is_file():
                            tail_word = _read_last_recorded_user_word(uw_target)
                            if tail_word is None:
                                existing_words = load_recorded_user_words(state_dir, sid)
                                tail_word = existing_words[-1].get("content", "") if existing_words else ""
                            on_disk = tail_word == masked_prompt
                        if on_disk and prompt_digest != str(st.get("last_recorded_prompt_digest") or ""):
                            st["last_recorded_prompt_digest"] = prompt_digest
                            prompt_digest_updated = True
                    except (TimeoutError, OSError):
                        pass

            prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
            cursor_migrated = isinstance(prev_cursor, dict) and not all(
                k in prev_cursor for k in ("total_tool_steps", "checkpoint_count", "latest_context_tokens")
            )
            prev_offset = int(prev_cursor.get("scan_offset", 0)) if prev_cursor else 0
            prev_turn = int(prev_cursor.get("user_turn_count", 0)) if prev_cursor else 0
            truncated = False

            if tp_verified and tp_path is not None:
                act = transcript.inspect_turn_activity(tp_path, sid, prev_cursor=prev_cursor, _path_verified=True)
                if act.get("cursor_reset"):
                    truncated = True
                    st["last_checkpoint_step"] = -1
                    st["last_plan_review_step"] = -1
                    st["last_checklist_completed_seq"] = -1
                    st["last_injected_user_turn"] = 0
                    st["last_injected_tool_steps"] = 0
                    if not sid:
                        st["saturation_advisory_emitted"] = False
                st["cursor"] = _cursor_snapshot(act)
            else:
                act = {
                    "user_turn_count": 0,
                    "substantive_user_turns": 0,
                    "turn_tool_steps": 0,
                    "total_tool_steps": 0,
                    "checkpoint_count": 0,
                    "latest_context_tokens": 0,
                    "latest_plan_review_step": -1,
                    "latest_checkpoint_step": -1,
                    "checklist_seen_in_turn": False,
                    "checklist_in_progress": False,
                    "checklist_completed_seq": -1,
                    "file_size": 0,
                    "scan_offset": 0,
                    "last_user_digest": "",
                }

            # 1. Antigravity 新压缩 CHECKPOINT：同步递增压缩计数并完整恢复上下文
            if client == "antigravity" and tp_verified:
                latest_cp = int(act.get("latest_checkpoint_step", -1))
                if latest_cp > int(st.get("last_checkpoint_step", -1)):
                    if sid:
                        _get_handoff().record_compaction(state_dir, sid)
                    ctx = build_recovery_context(
                        cwd,
                        payload,
                        client=client,
                        state_dir=state_dir,
                        max_total_chars=7600,
                        _activity=act,
                        _suppress_health=bool(st.get("saturation_advisory_emitted", False)),
                    )
                    st.update({
                        "last_checkpoint_step": latest_cp,
                        "last_plan_review_step": max(int(st.get("last_plan_review_step", -1)), int(act["latest_plan_review_step"])),
                        "last_checklist_completed_seq": max(
                            int(st.get("last_checklist_completed_seq", -1)),
                            int(act["checklist_completed_seq"]),
                        ),
                        "last_injected_user_turn": act["user_turn_count"],
                        "last_injected_tool_steps": act["turn_tool_steps"],
                        "anchors_injected": True,
                        **(
                            {"saturation_advisory_emitted": True}
                            if SESSION_HEALTH_MARKER in ctx
                            else {}
                        ),
                    })
                    save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                    return _agy_inject(ctx)

            # 2. Antigravity 任务清单全部完成或 [plan review] 回到规划审查：收尾前单次核对注入（执行中途不打扰）
            if client == "antigravity" and act["substantive_user_turns"] >= 1:
                new_checklist_done = (
                    not act["checklist_in_progress"]
                    and int(act["checklist_completed_seq"]) > int(st.get("last_checklist_completed_seq", -1))
                )
                new_review = int(act["latest_plan_review_step"]) > int(st.get("last_plan_review_step", -1))
                if new_checklist_done or new_review:
                    digest = build_phase_reconcile_context(
                        cwd,
                        payload,
                        client=client,
                        state_dir=state_dir,
                        max_total_chars=1800,
                        _activity=act,
                        _suppress_health=bool(st.get("saturation_advisory_emitted", False)),
                    )
                    if digest:
                        st.update({
                            "last_plan_review_step": max(int(st.get("last_plan_review_step", -1)), int(act["latest_plan_review_step"])),
                            "last_checklist_completed_seq": max(
                                int(st.get("last_checklist_completed_seq", -1)),
                                int(act["checklist_completed_seq"]),
                            ),
                            "last_injected_user_turn": act["user_turn_count"],
                            "last_injected_tool_steps": act["turn_tool_steps"],
                            "anchors_injected": True,
                            **(
                                {"saturation_advisory_emitted": True}
                                if SESSION_HEALTH_MARKER in digest
                                else {}
                            ),
                        })
                        save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                        return _agy_inject(digest)

            saturation_note = ""
            if (not is_agy_followup or agy_interjection) and not st.get("saturation_advisory_emitted", False):
                saturation_note = _build_session_health_advisory(state_dir, sid, act, include_compactions=False)

            # 3. 首次注入课题基准声明（若同时首次跨越长会话阈值则一并附带尾部健康度提示）
            anchors = load_project_anchors(cwd)
            if anchors and not st.get("anchors_injected"):
                st["anchors_injected"] = True
                injected_text = anchors
                if saturation_note:
                    st["saturation_advisory_emitted"] = True
                    injected_text = f"{anchors}\n\n{saturation_note}"
                save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                if client == "antigravity":
                    return _agy_inject(injected_text)
                return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": injected_text}}

            # 4. 新用户轮次首次跨越单步上下文或累计工具步数阈值：单会话单次尾部提示，后续常规轮次恢复零注入
            if saturation_note:
                st["saturation_advisory_emitted"] = True
                save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                if client == "antigravity":
                    return _agy_inject(saturation_note)
                return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": saturation_note}}

            # 增量推进游标或最新记录原话摘要（大文件按步长或轮次变化持久化，避免每步重复全量扫描）
            if (sid or tp_key_source) and (
                prompt_digest_updated
                or (
                    tp_verified
                    and (
                        truncated
                        or cursor_migrated
                        or act["user_turn_count"] != prev_turn
                        or int(act["scan_offset"]) - prev_offset >= _CURSOR_PERSIST_STRIDE
                    )
                )
            ):
                save_phase_anchor_state(state_dir, sid, st, tp_key_source)
    except (TimeoutError, OSError):
        return _agy_inject("") if client == "antigravity" else {}

    return _agy_inject("") if client == "antigravity" else {}


def handle_session_start(payload: dict[str, Any], *, client: str, state_dir: Path) -> dict[str, Any]:
    """SessionStart：压缩或续接时静默恢复原话与课题基准，正常恢复绝不写 UI systemMessage。"""
    if transcript.is_subagent_payload(payload):
        return _agy_inject("") if client == "antigravity" else {}
    cwd = _resolve_cwd(payload)
    source = str(payload.get("source") or "").casefold()
    is_recovery = source in ("compact", "resume", "compaction", "restore") or bool(payload.get("isCompaction"))
    budget = 7600 if client == "antigravity" else DEFAULT_TOTAL_BUDGET
    ctx = build_recovery_context(cwd, payload, client=client, state_dir=state_dir, max_total_chars=budget) if is_recovery else load_project_anchors(cwd)
    if not ctx:
        return _agy_inject("") if client == "antigravity" else {}

    sid = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or payload.get("thread_id") or "").strip()
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    tp_path = (
        core.strip_win_extended_drive(Path(tp_raw)).expanduser().absolute()
        if isinstance(tp_raw, str) and tp_raw.strip()
        else None
    )
    tp_verified = bool(
        tp_path is not None and core.is_safe_local_path(tp_path) and core.win_fs_path(tp_path).is_file()
    )
    tp_key_source = str(tp_path) if tp_verified else ""
    has_anchors_in_ctx = "### 课题基准声明\n" in ctx
    has_health_in_ctx = SESSION_HEALTH_MARKER in ctx
    if (has_anchors_in_ctx or has_health_in_ctx) and (sid or tp_key_source):
        try:
            with phase_anchor_lock(state_dir, sid, tp_key_source):
                st = load_phase_anchor_state(state_dir, sid, tp_key_source)
                dirty = False
                if has_anchors_in_ctx and not st.get("anchors_injected"):
                    st["anchors_injected"] = True
                    dirty = True
                if has_health_in_ctx and not st.get("saturation_advisory_emitted"):
                    st["saturation_advisory_emitted"] = True
                    dirty = True
                if dirty:
                    save_phase_anchor_state(state_dir, sid, st, tp_key_source)
        except (TimeoutError, OSError, ValueError):
            pass
    if client == "codex" and is_recovery and transcript.valid_session_id(sid):
        try:
            core.atomic_write_text(state_dir / "recovery-context" / f"{sid}.md", ctx, reject_hardlink=True, dir_mode=0o700)
        except (OSError, ValueError):
            pass

    if client == "antigravity":
        return _agy_inject(ctx)
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ctx}}

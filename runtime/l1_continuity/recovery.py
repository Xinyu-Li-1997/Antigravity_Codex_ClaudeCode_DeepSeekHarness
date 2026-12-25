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
_PHASE_STATE_BYTES = 64 * 1024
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
_LEGACY_VETO_SUMMARY_RE = re.compile(r"(?:暂不建议封版|不建议封版|审查否决|阻断放行|未通过审查)")
_LEGACY_NEEDS_EVIDENCE_RE = re.compile(r"待补证据")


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


def _session_file(path: Path) -> Path:
    """沿用旧文件名，仅在 Windows 同名异大小写冲突时另取独立路径。"""
    if os.name != "nt" or not core.is_safe_local_path(path.parent):
        return path
    separate = path.with_name("~" + hashlib.sha256(path.name.encode()).hexdigest() + path.suffix)
    if core.win_fs_path(separate).exists():
        return separate
    fs = core.win_fs_path(path)
    if fs.exists() and core.is_safe_local_path(path) and fs.resolve().name != path.name:
        return separate
    return path


def _user_words_file(state_dir: Path, session_id: str) -> Path:
    return _session_file(state_dir / "user-words" / f"{session_id}.jsonl")


def _read_last_recorded_user_word(path: Path, turn_key: str = "") -> str | None:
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
        if turn_key:
            for raw in reversed(lines):
                if turn_key.encode() not in raw:
                    continue
                item = json.loads(raw)
                if isinstance(item, dict) and item.get("turn_key") == turn_key:
                    return item.get("content")
            return ""
        row = json.loads(lines[-1].decode("utf-8", errors="replace"))
        if isinstance(row, dict) and isinstance(row.get("content"), str):
            return row["content"]
    except (OSError, ValueError, RecursionError):
        return None
    return None


def append_user_prompt(state_dir: Path, session_id: str, text: str, *, turn_key: str = "") -> bool:
    """首次独占创建，已有日志只追加；不同轮次同文凭 turn_key 保留。"""
    cleaned = mask_sensitive_user_text(transcript.clean_user_text(text))
    if not cleaned or not transcript.valid_session_id(session_id):
        return False
    lock_file = state_dir / "user-words" / f".{session_id}.lock"
    with core.advisory_file_lock(lock_file, timeout_sec=1.5, dir_mode=0o700):
        target = core.strip_win_extended_drive(_user_words_file(state_dir, session_id)).expanduser().absolute()
        fs_target = core.win_fs_path(target)
        entry: dict[str, str] = {
            "content": cleaned,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        }
        if turn_key:
            entry["turn_key"] = turn_key
        line = core.sanitize_surrogates(json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
        if len(line) > core.CODEX_META_MAX_LINE_BYTES:
            raise ValueError("本轮原话超出可读记录上限")
        if not core.is_safe_local_path(target):
            raise ValueError("原话文件路径不安全")
        try:
            st = fs_target.lstat()
        except FileNotFoundError:
            core.write_new_bytes(target, line, dir_mode=0o700)
            return True
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("原话文件须为独立普通文件")
        last = _read_last_recorded_user_word(target, turn_key)
        if last is None:
            records = load_recorded_user_words(state_dir, session_id)
            last = next(
                (item["content"] for item in reversed(records) if not turn_key or item.get("turn_key") == turn_key),
                "",
            )
        if last == cleaned:
            return False
        flags = os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_target, flags), "r+b") as fp:
            opened = os.fstat(fp.fileno())
            if not os.path.samestat(st, opened) or opened.st_nlink != 1 or opened.st_size != st.st_size:
                raise ValueError("追加前原话文件已变化")
            if st.st_size:
                fp.seek(-1, os.SEEK_END)
                if fp.read(1) != b"\n":
                    line = b"\n" + line
            if fp.write(line) != len(line):
                raise OSError("原话追加不完整")
            fp.flush()
    return True


def load_recorded_user_words(state_dir: Path, session_id: str) -> list[dict[str, str]]:
    if not transcript.valid_session_id(session_id):
        return []
    path = core.strip_win_extended_drive(_user_words_file(state_dir, session_id)).expanduser().absolute()
    fs_path = core.win_fs_path(path)
    if not (core.is_safe_local_path(path) and fs_path.is_file()):
        return []
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    try:
        with fs_path.open("rb") as fp:
            for _s, _e, raw, _c in core.iter_jsonl_lf_lines(fp):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if isinstance(row, dict) and isinstance(row.get("content"), str) and row["content"].strip():
                    item: dict[str, str] = {
                        "content": row["content"],
                        "timestamp": str(row.get("timestamp") or ""),
                    }
                    if isinstance(row.get("turn_key"), str) and re.fullmatch("[0-9a-f]{64}", row["turn_key"]):
                        item["turn_key"] = row["turn_key"]
                        identity = (item["turn_key"], item["content"])
                        if identity in seen:
                            continue
                        seen.add(identity)
                    records.append(item)
    except OSError:
        return []
    return records


def _prevent_frontmatter_setext_h2(text: str) -> str:
    """在拼接标题前缀后为首段 YAML frontmatter 闭合 --- 上方补空行，防止紧贴元数据行被误解析为 Setext 二级标题。"""
    lines = text.split("\n")
    if len(lines) < 3 or lines[0].strip() != "---":
        return text
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            if lines[idx - 1].strip():
                lines.insert(idx, "")
            return "\n".join(lines)
        if lines[idx].lstrip().startswith("# ") and ":" not in lines[idx]:
            break
    return text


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
                    return prefix + _prevent_frontmatter_setext_h2(_clip(text, max_chars))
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
    """分列调用失败、技术裁定、自检和回滚，不从退出码推定采用结果。"""
    verdict = str(data.get("verdict") or "").strip().lower()
    rev_tok = str(data.get("review_decision_token") or "").strip().upper()
    error = data.get("error_code")
    code = data.get("exit_code")
    process_code = data.get("process_exit_code")
    vcode = data.get("verify_exit_code")
    states = []
    if verdict == "rejected_scope_violation" or data.get("scope_violation"):
        states.append("越界已拒绝")
    if (
        data.get("timed_out") is True or verdict in ("rejected_timeout_dirty", "rejected_timeout")
        or error == "timeout" or ("timed_out" not in data and code == 124)
    ):
        states.append("超时")
    if type(code) is not int:
        states.append("退出码未知")
    elif code:
        states.append(f"退出码 {code}")
    elif process_code is not None and (type(process_code) is not int or process_code != 0):
        states.append("进程异常")
    elif error or verdict in ("failed_process", "stopped_quota_or_auth"):
        states.append("调用失败")
    if data.get("cleanup_status") in ("failed", "missing_conversation_id", "missing_session_id", "pending"):
        states.append("清理未确认")
    if type(vcode) is int and vcode != 0:
        states.append(f"自检失败 rc={vcode}")
    elif verdict == "rejected_verify_failed":
        states.append("自检失败")
    elif (data.get("verify_cmd") or vcode is not None) and type(vcode) is not int:
        states.append("自检结果未知")
    rollback = data.get("rollback_status")
    if rollback == "rolled_back":
        states.append("已回滚")
    elif rollback == "not_attempted_shared":
        states.append("共享目录未回滚")
    elif rollback == "partial_failed":
        states.append("回滚未完成")
    elif rollback not in ("not_required", None):
        states.append("回滚未确认")
    # 采用 L0 确定性末行 VERDICT 单源解析，绝不因前文提及“原文/样例/暂不建议封版”误吞或翻盘正式裁定。
    text = str(data.get("final_text") or raw_summary)
    parsed_tok = core.parse_terminal_verdict(text)
    explicit = data.get("review_decision_explicit")
    if explicit is None:
        if parsed_tok is not None and not rev_tok:
            rev_tok = parsed_tok
        explicit = parsed_tok == "APPROVE" if rev_tok == "APPROVE" else (parsed_tok is not None)
    use_legacy_summary = (
        "review_decision_explicit" not in data
        and parsed_tok is None
        and not verdict
        and rev_tok not in ("APPROVE", "REJECT", "NEEDS_EVIDENCE")
    )
    if (
        verdict in ("review_rejected", "vetoed", "rejected")
        or rev_tok == "REJECT"
        or (use_legacy_summary and _LEGACY_VETO_SUMMARY_RE.search(raw_summary))
    ):
        states.append("审查否决")
    elif (
        verdict == "needs_evidence"
        or rev_tok == "NEEDS_EVIDENCE"
        or (use_legacy_summary and _LEGACY_NEEDS_EVIDENCE_RE.search(raw_summary))
    ):
        states.append("待补证据")
    if states:
        base_status = "，".join(states)
    elif rev_tok == "APPROVE" and explicit is True and verdict in ("", "review_approved"):
        base_status = "审查通过"
    elif verdict in ("verified_pending_review", "accepted_verified") and vcode == 0:
        base_status = "自检通过，待审查"
    elif verdict in ("pending_review", "accepted_pending_review"):
        base_status = "待审查"
    else:
        base_status = "调用完成，未裁定"
    if bool(data.get("compaction_detected", False)) and not raw_summary.lstrip().startswith("[COMPACTED"):
        return f"{base_status}，含内部有损压缩"
    return base_status


def _local_state_receipt_dir(base_cwd: Path) -> Path | None:
    return core.local_state_receipt_dir(base_cwd)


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
        if ln.endswith(".final.json"):
            rank = 4
        elif ln.endswith((".running.json", "_started.json")):
            rank = 1
        elif ln.endswith("_finished.json"):
            rank = 2
        else:
            rank = 3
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
    """预算足够时保留原文；预算不足时优先保住尾轮与关键约束，省略与来源说明计入总长。"""
    if not records or limit <= 0:
        return ""
    title = "### 本会话用户原话\n"
    if any(r.get("order_uncertain") for r in records):
        title += "跨来源时序待核。同文可能来自不同轮次，请回查原记录，不据排列推定授权。\n"
    bodies = [mask_sensitive_user_text(r["content"]) for r in records]
    headers: list[str] = []
    questions: dict[int, str] = {}
    for i, row in enumerate(records, 1):
        source = row.get("source", "")
        headers.append(f"\n#### 轮次 {i}" + (f"（{source}）" if source else "") + "\n")
        if row.get("question"):
            questions[i - 1] = "题目（仅供核对） " + mask_sensitive_user_text(row["question"]) + "\n"
    room = limit - len(title)
    if sum(map(len, headers)) + sum(map(len, bodies)) + sum(map(len, questions.values())) <= room:
        return title + "".join(h + questions.get(i, "") + bodies[i] for i, h in enumerate(headers))

    for i, question in questions.items():
        if len(question) > room // 3:
            question = _clip(question, room // 4) + "（题干不完整，须回查）\n"
        headers[i] += question
    note = "原话有省略，请回查完整记录。\n"
    if room < len(note) + len(headers[-1]) + 16:
        return "原话不完整，须回查原记录。"[:limit]
    room -= len(note)
    gap = "\n…[已省略]…\n"
    last = len(records) - 1
    main = [i for i, b in enumerate(bodies) if i != last and not transcript.is_low_signal_ping(b)]
    priority = [last, *main[:1]]
    priority.extend(
        i for i in reversed(main[1:]) if _CONSTRAINT_HINT_RE.search(bodies[i]) or records[i].get("source") == "提问卡"
    )
    priority.extend(reversed(main[1:]))
    priority.extend(reversed(range(last)))
    cap = min(DEFAULT_ITEM_BUDGET, max(120, room // min(14, len(main) + 1)))
    chosen: dict[int, str] = {}
    for i in dict.fromkeys(priority):
        available = room - len(headers[i]) - (len(gap) if chosen else 0)
        if available < 16:
            continue
        size = min(available, cap)
        if i == last:
            size = available if len(bodies[i]) <= available else max(size, available // 2)
        body = bodies[i]
        if len(body) > size:
            body = transcript.condense_user_instruction(body)
        chosen[i] = headers[i] + _clip(body, size)
        room -= len(chosen[i]) + (len(gap) if len(chosen) > 1 else 0)

    parts = [title, note]
    prev = -1
    for i in sorted(chosen):
        if prev >= 0 and i > prev + 1:
            parts.append(gap)
        parts.append(chosen[i])
        prev = i
    return "".join(parts)


def _merge_user_words(local: list[dict[str, str]], rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """按两份记录中的相对顺序对齐；跨来源无精确轮次键时标注时序待核。"""
    from difflib import SequenceMatcher

    keyed = {r["content"] for r in local if r.get("turn_key")} & {r["content"] for r in rows if r.get("turn_key")}

    def key(row: dict[str, str], origin: str) -> tuple[str, str, str]:
        text = row["content"]
        turn = row.get("turn_key", "") if text in keyed else ""
        separate = not turn and (REDACTED_SECRET_TOKEN in text or row.get("source") == "提问卡")
        return (turn, text, origin if separate else "")

    left = [key(r, "本地") for r in local]
    right = [key(r, "转录") for r in rows]
    merged: list[dict[str, str]] = []
    for op, a, b, c, d in SequenceMatcher(None, left, right).get_opcodes():
        if op == "equal":
            merged.extend({**r, "source": "两处同文"} for r in rows[c:d])
        else:
            merged.extend({**r, "source": "本地"} for r in local[a:b])
            merged.extend({**r, "source": r.get("source", "转录")} for r in rows[c:d])
    if merged and (left != right or any(not k[0] for k in left)):
        merged[0]["order_uncertain"] = "1"
    return merged


def _is_initial_prompt_submission_event(payload: dict[str, Any]) -> bool:
    """仅 UserPromptSubmit 或 PreInvocation(invocationNum==0) 视为当前用户提交事件，严禁 Stop 等事件混入助手回复。"""
    raw_inv = payload.get("invocationNum", 0)
    if isinstance(raw_inv, bool):
        inv_num = 1
    else:
        try:
            inv_num = int(raw_inv or 0)
        except (TypeError, ValueError):
            inv_num = 1
    event = str(payload.get("hook_event_name") or payload.get("hookEventName") or payload.get("event") or "").strip()
    if event == "UserPromptSubmit":
        return True
    if event == "PreInvocation":
        return inv_num == 0
    if event:
        return False
    if any(k in payload for k in ("source", "terminationReason", "stop_hook_active", "continuationActive")):
        return False
    return "prompt" in payload and inv_num == 0


def resolve_user_words(
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    submitted: str | None = None,
) -> list[dict[str, str]]:
    """合并转录、本地记录与 Codex .jsonl.zst/SQLite 只读回退，仅补入已确证的当前用户提交。"""
    sid = transcript._declared_session(payload)
    if sid is None:
        return []
    tp_raw = payload.get("transcript_path") or payload.get("transcriptPath") or payload.get("transcript")
    tp_path: Path | None = None
    records: list[dict[str, str]] = []
    if isinstance(tp_raw, str) and tp_raw.strip():
        tp_path = Path(tp_raw).expanduser()
        records = transcript.extract_user_words_from_jsonl(tp_path, sid)
        for record in records:
            record["content"] = mask_sensitive_user_text(record["content"])
            if "question" in record:
                record["question"] = mask_sensitive_user_text(record["question"])
    recorded = [
        {**r, "content": mask_sensitive_user_text(str(r.get("content") or ""))}
        for r in (load_recorded_user_words(state_dir, sid) if sid else [])
    ]
    if client == "codex" and tp_path is not None and sid:
        prior_raw = transcript.extract_codex_prior_shard_user_words(tp_path, sid)
        if prior_raw:
            prior_masked = [
                {
                    **r,
                    "content": mask_sensitive_user_text(str(r.get("content") or "")),
                    **(
                        {"question": mask_sensitive_user_text(str(r["question"]))}
                        if "question" in r
                        else {}
                    ),
                }
                for r in prior_raw
            ]
            rec_iter = iter(r["content"] for r in recorded)
            prior_covered = all(any(p["content"] == x for x in rec_iter) for p in prior_masked)
            if not prior_covered:
                records = transcript.merge_codex_shard_user_words(prior_masked, records)
    if submitted is None:
        submitted = transcript.submitted_user_text(payload) if _is_initial_prompt_submission_event(payload) else ""
    submitted = mask_sensitive_user_text(submitted)
    turn_key = transcript.user_turn_key(payload) if submitted else ""

    def current(item: dict[str, str]) -> bool:
        return item["content"] == submitted and (not turn_key or item.get("turn_key") == turn_key)

    if not records and not recorded and client == "codex" and sid:
        rollout_words = transcript.extract_codex_rollout_user_words(sid)
        if rollout_words:
            records = [
                {**r, "content": mask_sensitive_user_text(str(r.get("content") or ""))}
                for r in rollout_words
            ]
        else:
            records = [
                {**r, "content": mask_sensitive_user_text(str(r.get("content") or ""))}
                for r in transcript.extract_codex_sqlite_user_words(sid)
            ]

    stamp = ""
    if turn_key and (any(map(current, recorded[:-1])) or any(map(current, records[:-1]))):
        submitted = ""
    if submitted and recorded and current(recorded[-1]):
        if any(r["content"] == submitted and (not turn_key or not r.get("turn_key")) for r in records[:-1]):
            submitted = ""
        else:
            stamp = recorded.pop()["timestamp"]
    if recorded:
        records = _merge_user_words(recorded, records) if records else recorded

    if submitted:
        if records and current(records[-1]):
            records[-1]["source"] = "本轮提交"
        else:
            records.append({"content": submitted, "timestamp": stamp, "source": "本轮提交", "turn_key": turn_key})
    return records


def _extract_session_id(payload: dict[str, Any]) -> str:
    return transcript._declared_session(payload) or ""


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


def _build_agy_user_markdown_health(
    state_dir: Path,
    sid: str,
    act: dict[str, Any],
    st: dict[str, Any],
) -> str:
    """生成仅面向人类 UI 渲染的 Antigravity 分级健康提醒（每新增一次达标压缩均分级递进，模型上下文 0 Token 干扰）。"""
    handoff_mod = _get_handoff()
    mode, compact_limit = handoff_mod.load_handoff_policy(state_dir)
    if mode == "off":
        return ""
    tokens = int(act.get("latest_context_tokens", 0))
    total_steps = int(act.get("total_tool_steps", 0))
    compactions = max(handoff_mod.get_compaction_count(state_dir, sid), int(act.get("checkpoint_count", 0)))
    prev_compacted_adv = int(st.get("last_health_advisory_compaction", 0))

    compaction_trigger = compact_limit > 0 and compactions >= compact_limit and compactions > prev_compacted_adv
    saturation_trigger = (
        not bool(st.get("saturation_advisory_emitted", False))
        and (tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD or total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD)
    )
    if not (compaction_trigger or saturation_trigger):
        return ""

    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD or total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        st["saturation_advisory_emitted"] = True
    if compaction_trigger:
        st["last_health_advisory_compaction"] = compactions
        st["saturation_advisory_emitted"] = True

    reasons: list[str] = []
    if tokens >= CONTEXT_TOKEN_ADVISORY_THRESHOLD:
        reasons.append(f"单步上下文占用 {tokens} tokens（阈值 {CONTEXT_TOKEN_ADVISORY_THRESHOLD}）")
    if total_steps >= TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD:
        reasons.append(f"累计工具步数 {total_steps} 步（阈值 {TOTAL_TOOL_STEPS_ADVISORY_THRESHOLD}）")
    if compact_limit > 0 and compactions >= compact_limit:
        reasons.append(f"已压缩 {compactions} 次（阈值 {compact_limit}）")

    if compact_limit > 0 and compactions >= compact_limit + 2:
        prefix = "**【user-guard 会话健康度三级预警（高频压缩）】**"
        advice = "早期多轮推理细节已历经多次有损折叠，强烈建议立即将定稿结论固化至 `.cae/project_anchors.md` 并开启新会话。"
    elif compact_limit > 0 and compactions == compact_limit + 1:
        prefix = "**【user-guard 会话健康度二级提醒（多次压缩）】**"
        advice = "上下文已连续多次压缩，后段注意力与细节保持度进一步下降，建议尽快收尾当前子项、更新 `.cae/project_anchors.md` 并交接新会话。"
    else:
        prefix = "**【user-guard 会话健康度提示】**"
        advice = "长上下文后段注意力可能衰减，建议在本阶段收尾后将已确认结论与否决支线整理写入 `.cae/project_anchors.md` 并适时整理交接摘要开启新会话。"
    return f"{prefix} 当前会话{'、'.join(reasons)}；{advice}"


def _compose_context(
    limit: int,
    header: str,
    records: list[dict[str, str]],
    anchors: str,
    *notes: str,
) -> str:
    """在同一预算内优先保住用户原话和来源说明，其他区段只完整加入。"""
    if limit <= 0:
        return ""
    if records and limit < len(header) + 160:
        return _format_user_window(records, limit)
    room = limit - len(header)
    reserved = min(room, 256) if records else 0
    kept: list[str] = []
    for part in (anchors, *notes):
        cost = len(part) + (2 if records or any(kept) else 0)
        if part and cost <= room - reserved:
            kept.append(part)
            room -= cost
        else:
            kept.append("")
    if records:
        kept.insert(1, _format_user_window(records, room))
    body = "\n\n".join(s for s in kept if s)
    return header + body if body else ""


def build_recovery_context(
    cwd: Path,
    payload: dict[str, Any],
    *,
    client: str,
    state_dir: Path,
    max_total_chars: int = DEFAULT_TOTAL_BUDGET,
    _activity: dict[str, Any] | None = None,
    _suppress_health: bool | None = None,
    _submitted: str | None = None,
) -> str:
    """拼装压缩或续接恢复上下文（总长度刚性受限；Antigravity 模型侧恒抑制健康警告以保持 0 Token 干扰）。"""
    sid = _extract_session_id(payload)
    records = resolve_user_words(payload, client=client, state_dir=state_dir, submitted=_submitted)
    anchors = load_project_anchors(cwd, max_chars=min(DEFAULT_ANCHOR_BUDGET, max(512, max_total_chars // 3)))
    receipts = collect_recent_receipts(cwd, max_chars=min(1600, max_total_chars // 4))
    act = _resolve_session_activity(payload, state_dir, _activity)
    if client == "antigravity":
        _suppress_health = True
    elif _suppress_health is None:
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
    if not (records or anchors or receipts):
        return ""
    header = "<!-- user-guard:recovery -->\n以下为恢复记录。请核对原话、适用范围及后续撤销，摘要和回执不产生新授权。\n\n"
    return _compose_context(max_total_chars, header, records, anchors, receipts, health_note)


def _resolve_cwd(payload: dict[str, Any]) -> Path:
    raw = payload.get("cwd") or payload.get("workspace") or os.getcwd()
    return Path(str(raw)).expanduser()


def _agy_inject(text: str, *, user_markdown: str = "") -> dict[str, Any]:
    """组装 Antigravity injectSteps；当 text 为空串但存在 user_markdown 时严格保留步骤供人类 UI 渲染。"""
    if not text and not user_markdown:
        return {"injectSteps": []}
    msg: dict[str, Any] = {"systemMessage": text}
    if user_markdown:
        msg["metadata"] = {"user_markdown": user_markdown}
    return {"injectSteps": [{"systemMessage": msg}]}


def _phase_anchor_file(state_dir: Path, sid: str, transcript_path: Any = "") -> Path:
    return _session_file(state_dir / "phase_anchor" / f"{transcript.safe_session_key(sid, transcript_path)}.json")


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
        "last_health_advisory_compaction": 0,
        "last_recorded_prompt_digest": "",
        "last_recorded_turn_key": "",
        "cursor": None,
    }
    if not sid and not str(transcript_path or "").strip():
        return default
    path = core.strip_win_extended_drive(_phase_anchor_file(state_dir, sid, transcript_path)).expanduser().absolute()
    if core.is_safe_local_path(path) and core.win_fs_path(path).is_file():
        try:
            saved = json.loads(core.read_bounded_bytes(path, _PHASE_STATE_BYTES).decode("utf-8-sig"))
            if isinstance(saved, dict):
                for field, initial in default.items():
                    if initial is not None and type(saved.get(field)) is not type(initial):
                        saved[field] = initial
                cursor = saved.get("cursor")
                if not isinstance(cursor, dict) or any(
                    key in cursor and type(cursor[key]) is not type(value)
                    for key, value in _cursor_snapshot({}).items()
                    if value is not None
                ):
                    saved["cursor"] = None
                return {**default, **saved}
        except (OSError, ValueError, RecursionError):
            pass
    # 兼容读取旧版 compaction/{sid}.json 以防升级首轮重复注入同一 CHECKPOINT
    if sid:
        legacy_cp = core.strip_win_extended_drive(
            _session_file(state_dir / "compaction" / f"{transcript.safe_session_key(sid)}.json")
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
        "pending_card_session": act.get("pending_card_session", ""),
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

            def encode(data: dict[str, Any]) -> bytes:
                return core.sanitize_surrogates(
                    json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                ).encode("utf-8")

            raw = encode(state)
            if len(raw) > _PHASE_STATE_BYTES:
                raw = encode({**state, "cursor": None})
            if len(raw) <= _PHASE_STATE_BYTES:
                core.atomic_write_bytes(
                    _phase_anchor_file(state_dir, sid, transcript_path),
                    raw,
                    reject_hardlink=True,
                    dir_mode=0o700,
                )
    except (TimeoutError, OSError, ValueError, RecursionError):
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
    _submitted: str | None = None,
) -> str:
    """构造重度回合 Stop 收尾前的紧凑用户历轮指令与课题基准核对清单。"""
    sid = _extract_session_id(payload)
    records = resolve_user_words(payload, client=client, state_dir=state_dir, submitted=_submitted)
    anchors = load_project_anchors(cwd, max_chars=min(450, max_total_chars // 4))
    act = _resolve_session_activity(payload, state_dir, _activity)
    if client == "antigravity":
        _suppress_health = True
    elif _suppress_health is None:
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
        "收尾前，请逐条核对用户原话、适用范围、未决事项和后续撤销。"
        "单独复核子代理意见。摘要、引文和技术判断均不产生新授权。"
    )
    header = "<!-- user-guard:phase-reanchor -->\n"
    if not records and not anchors:
        return ""
    return _compose_context(max_total_chars, header, records, anchors, footer, health_note)


def check_agy_followup_fast_path(payload: dict[str, Any], state_dir: Path) -> bool:
    """判定 Antigravity PreInvocation(invocationNum!=0) 是否可走零注入快路径（同时保留用户排队插话记录）。

    返回 True 表示当前轨迹无未处理的 CHECKPOINT 压缩，调用方可直接返回 {"injectSteps": []}；
    返回 False 表示续步中途发生了新的 CHECKPOINT 压缩，需进入 handle_prompt_submit 执行恢复注入。
    """
    if transcript.is_subagent_payload(payload):
        return True
    sid = _extract_session_id(payload)
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    tp_path = transcript.resolve_transcript_target(Path(tp_raw)) if isinstance(tp_raw, str) and tp_raw.strip() else None
    tp_key_source = str(tp_path) if tp_path is not None else ""

    # 1. 若用户在工具续步等待期间发出了显式排队新插话（仅当已有前序原话摘要且显式 prompt 变化时），轻量记录保留
    raw_explicit_prompt = payload.get("prompt") or payload.get("userPrompt") or payload.get("user_prompt")
    if sid and isinstance(raw_explicit_prompt, (str, list)) and raw_explicit_prompt and transcript.valid_session_id(sid):
        cleaned_interj = transcript.submitted_user_text({"prompt": raw_explicit_prompt})
        masked_interj = mask_sensitive_user_text(cleaned_interj)
        if masked_interj:
            with contextlib.suppress(TimeoutError, OSError, ValueError):
                with phase_anchor_lock(state_dir, sid, tp_key_source):
                    st_q = load_phase_anchor_state(state_dir, sid, tp_key_source)
                    prev_digest = str(st_q.get("last_recorded_prompt_digest") or "")
                    uw_target = core.strip_win_extended_drive(_user_words_file(state_dir, sid)).expanduser().absolute()
                    if not prev_digest and core.is_safe_local_path(uw_target) and core.win_fs_path(uw_target).is_file():
                        last_disk = _read_last_recorded_user_word(uw_target)
                        if last_disk is None:
                            ex_words = load_recorded_user_words(state_dir, sid)
                            last_disk = ex_words[-1].get("content", "") if ex_words else ""
                        if last_disk:
                            prev_digest = hashlib.sha256(
                                mask_sensitive_user_text(last_disk).encode("utf-8", errors="replace")
                            ).hexdigest()
                    cur_digest = hashlib.sha256(masked_interj.encode("utf-8", errors="replace")).hexdigest()
                    turn_key = transcript.user_turn_key(payload)
                    prev_key = str(st_q.get("last_recorded_turn_key") or "")
                    if (turn_key and prev_key and turn_key != prev_key) or (prev_digest and cur_digest != prev_digest):
                        if append_user_prompt(state_dir, sid, masked_interj, turn_key=turn_key):
                            st_q["last_recorded_prompt_digest"] = cur_digest
                            st_q["last_recorded_turn_key"] = turn_key
                            save_phase_anchor_state(state_dir, sid, st_q, tp_key_source)

    # 2. 轻量增量探测轨迹尾部是否出现未恢复的 CHECKPOINT
    if tp_path is None or transcript._is_zstd_transcript(tp_path):
        return True
    try:
        fs_tp = core.win_fs_path(tp_path)
        file_size = fs_tp.stat().st_size
        if file_size <= 0:
            return True
        st = load_phase_anchor_state(state_dir, sid, tp_key_source)
        last_cp = int(st.get("last_checkpoint_step", -1))
        prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
        start_off = 0
        if isinstance(prev_cursor, dict):
            c_off = prev_cursor.get("scan_offset")
            if type(c_off) is int and 0 < c_off <= file_size:
                start_off = c_off
        if start_off == file_size:
            return True
        with fs_tp.open("rb") as fp:
            if start_off > 0:
                if _boundary_digest_matches(fp, start_off, str(prev_cursor.get("boundary_digest") or "")):
                    fp.seek(start_off)
                else:
                    start_off = 0
                    fp.seek(0)
            else:
                fp.seek(0)
            chunk_size = 256 * 1024
            overlap = b""
            found_cp = False
            while True:
                chunk = fp.read(chunk_size)
                if not chunk:
                    break
                if b"checkpoint" in (overlap + chunk).lower():
                    found_cp = True
                    break
                overlap = chunk[-16:]
            if not found_cp:
                return True
            fp.seek(start_off)
            for _s, _e, raw_line, complete in core.iter_jsonl_lf_lines(fp, start_offset=start_off):
                if not complete:
                    break
                if b"checkpoint" not in raw_line.lower():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict) or not transcript._same_session(row, sid):
                    continue
                kind_u = str(row.get("type") or "").strip().upper()
                if kind_u in ("CHECKPOINT", "CORTEX_STEP_TYPE_CHECKPOINT"):
                    try:
                        cp_step = int(row.get("step_index", -1))
                    except (TypeError, ValueError):
                        cp_step = -1
                    if cp_step < 0 or cp_step > last_cp:
                        return False
    except OSError:
        return True
    return True


def _boundary_digest_matches(fp: Any, end: int, expected: str) -> bool:
    if not expected or end <= 0:
        return False
    return transcript._boundary_digest(fp, end) == expected


def handle_prompt_submit(payload: dict[str, Any], *, client: str, state_dir: Path) -> dict[str, Any]:
    """记录用户输入；L1 上下文注入严格收敛为首次课题基准声明与真实压缩后的单次上下文恢复。"""
    if transcript.is_subagent_payload(payload):
        return _agy_inject("") if client == "antigravity" else {}
    sid = _extract_session_id(payload)
    raw_inv = payload.get("invocationNum", 0)
    if isinstance(raw_inv, bool):
        inv_num = 1
    else:
        try:
            inv_num = int(raw_inv or 0)
        except (TypeError, ValueError):
            inv_num = 0
    is_agy_followup = client == "antigravity" and inv_num != 0
    prompt = transcript.submitted_user_text(payload) if not is_agy_followup else ""

    cwd = _resolve_cwd(payload)
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    tp_path = transcript.resolve_transcript_target(Path(tp_raw)) if isinstance(tp_raw, str) and tp_raw.strip() else None
    tp_verified = tp_path is not None
    tp_key_source = str(tp_path) if tp_verified else ""

    try:
        with phase_anchor_lock(state_dir, sid, tp_key_source):
            st = load_phase_anchor_state(state_dir, sid, tp_key_source)
            prompt_digest_updated = False
            if sid and prompt:
                masked_prompt = mask_sensitive_user_text(prompt)
                turn_key = transcript.user_turn_key(payload)
                prev_key = str(st.get("last_recorded_turn_key") or "")
                prompt_digest = hashlib.sha256(masked_prompt.encode("utf-8", errors="replace")).hexdigest()
                if masked_prompt and transcript.valid_session_id(sid):
                    try:
                        wrote = append_user_prompt(state_dir, sid, masked_prompt, turn_key=turn_key)
                        on_disk = wrote
                        uw_target = core.strip_win_extended_drive(_user_words_file(state_dir, sid)).expanduser().absolute()
                        if not on_disk and core.is_safe_local_path(uw_target) and core.win_fs_path(uw_target).is_file():
                            tail_word = _read_last_recorded_user_word(uw_target)
                            if tail_word is None:
                                existing_words = load_recorded_user_words(state_dir, sid)
                                tail_word = existing_words[-1].get("content", "") if existing_words else ""
                            on_disk = tail_word == masked_prompt
                        if on_disk and (
                            turn_key != prev_key or prompt_digest != str(st.get("last_recorded_prompt_digest") or "")
                        ):
                            st["last_recorded_prompt_digest"] = prompt_digest
                            st["last_recorded_turn_key"] = turn_key
                            prompt_digest_updated = True
                    except (TimeoutError, OSError, ValueError):
                        pass

            submitted = prompt if not is_agy_followup else ""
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
                        st["last_health_advisory_compaction"] = 0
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

            # 1. Antigravity 新压缩 CHECKPOINT：同步递增压缩计数，单次恢复上下文并在 user_markdown 输出分级健康提醒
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
                        _suppress_health=True,
                        _submitted=submitted,
                    )
                    health_md = _build_agy_user_markdown_health(state_dir, sid, act, st)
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
                    })
                    save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                    return _agy_inject(ctx, user_markdown=health_md)

            if is_agy_followup:
                if (sid or tp_key_source) and tp_verified and (
                    truncated or cursor_migrated or int(act["scan_offset"]) - prev_offset >= _CURSOR_PERSIST_STRIDE
                ):
                    save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                return _agy_inject("")

            # 2. 首次注入课题基准声明（Antigravity 若同时越过健康阈值，健康提醒仅置入 metadata.user_markdown）
            anchors = load_project_anchors(cwd)
            if anchors and not st.get("anchors_injected"):
                st["anchors_injected"] = True
                if client == "antigravity":
                    health_md = _build_agy_user_markdown_health(state_dir, sid, act, st)
                    save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                    return _agy_inject(anchors, user_markdown=health_md)
                saturation_note = ""
                if not st.get("saturation_advisory_emitted", False):
                    saturation_note = _build_session_health_advisory(state_dir, sid, act, include_compactions=False)
                injected_text = anchors
                if saturation_note:
                    st["saturation_advisory_emitted"] = True
                    injected_text = f"{anchors}\n\n{saturation_note}"
                save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": injected_text}}

            # 3. 长会话健康提醒：Antigravity 写入 metadata.user_markdown 且模型文本置空（0 Token 干扰）
            if client == "antigravity":
                health_md = _build_agy_user_markdown_health(state_dir, sid, act, st)
                if health_md:
                    save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                    return _agy_inject("", user_markdown=health_md)
            elif not st.get("saturation_advisory_emitted", False):
                saturation_note = _build_session_health_advisory(state_dir, sid, act, include_compactions=False)
                if saturation_note:
                    st["saturation_advisory_emitted"] = True
                    save_phase_anchor_state(state_dir, sid, st, tp_key_source)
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
    """SessionStart：压缩或续接时静默恢复原话与课题基准，正常新会话仅按需首次注入课题基准。"""
    if transcript.is_subagent_payload(payload):
        return _agy_inject("") if client == "antigravity" else {}
    cwd = _resolve_cwd(payload)
    source = str(payload.get("source") or "").casefold()
    is_recovery = source in ("compact", "resume", "compaction", "restore") or bool(payload.get("isCompaction"))
    budget = 7600 if client == "antigravity" else DEFAULT_TOTAL_BUDGET
    ctx = (
        build_recovery_context(
            cwd,
            payload,
            client=client,
            state_dir=state_dir,
            max_total_chars=budget,
            _submitted="",
        )
        if is_recovery
        else load_project_anchors(cwd)
    )
    sid = _extract_session_id(payload)
    tp_raw = payload.get("transcriptPath") or payload.get("transcript_path") or payload.get("transcript")
    tp_path = transcript.resolve_transcript_target(Path(tp_raw)) if isinstance(tp_raw, str) and tp_raw.strip() else None
    tp_verified = tp_path is not None
    tp_key_source = str(tp_path) if tp_verified else ""

    agy_health_md = ""
    if client == "antigravity" and is_recovery and (sid or tp_key_source):
        with contextlib.suppress(TimeoutError, OSError, ValueError):
            with phase_anchor_lock(state_dir, sid, tp_key_source):
                st = load_phase_anchor_state(state_dir, sid, tp_key_source)
                act = _resolve_session_activity(payload, state_dir)
                agy_health_md = _build_agy_user_markdown_health(state_dir, sid, act, st)
                if agy_health_md:
                    save_phase_anchor_state(state_dir, sid, st, tp_key_source)

    if not ctx and not agy_health_md:
        return _agy_inject("") if client == "antigravity" else {}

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
            with phase_anchor_lock(state_dir, sid, tp_key_source):
                core.atomic_write_text(
                    _session_file(state_dir / "recovery-context" / f"{sid}.md"),
                    ctx,
                    reject_hardlink=True,
                    dir_mode=0o700,
                )
        except (OSError, ValueError):
            pass

    if client == "antigravity":
        return _agy_inject(ctx, user_markdown=agy_health_md)
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ctx}}

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
transcript_adapter.py - 四端生命周期钩子统一单源轨迹读取与会话核验层（仅依赖 Python 3.11+ 标准库）。

职责边界（严格单向下沉，仅依赖同级 uguard_core.py，零反向依赖上层钩子）：
1. 文件物理身份与稳定性快照：`FileSnapshot`、`stat_snapshot`、`fstat_snapshot`、`stat_signature_list`；
2. 严格 LF (0x0A) 分帧的 JSONL 增量扫描与尾窗读取：`read_jsonl_incremental`、`read_jsonl_tail_window`、
   `read_jsonl_head_tail_records`（复用 `uguard_core.iter_jsonl_lf_lines` / `decode_jsonl_line` /
   `read_bounded_first_line`，保留未闭合半行偏移，严格区分坏行与暂时不可读）；
3. 字段类型漂移防御归一化：`normalize_text_content`、`normalize_content_blocks`（安全处理 `content: None`、
   列表、嵌套块与非字符串值）；
4. 跨端会话身份核验：`verify_claude_transcript_session`、`verify_agy_transcript_session`；
5. 轻量化进程内单事件轨迹缓存（按规范路径 + 文件物理快照键入，文件任一字节/mtime/inode 变更即自动失效）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

try:
    from . import uguard_core as _core
except ImportError:
    import uguard_core as _core  # type: ignore[no-redef]

DEFAULT_TAIL_WINDOW_BYTES = 262144
DEFAULT_IDENTITY_WINDOW_BYTES = 65536
_MAX_SESSION_SCAN_LINE_BYTES = 16 * 1024 * 1024
_CACHE_MAX_ENTRIES = 64
_RAW_CLAUDE_SID_RE = re.compile(rb'"session(?:Id|_id)"\s*:\s*"([^"\\]{1,256})"')

iter_jsonl_lf_lines = _core.iter_jsonl_lf_lines
decode_jsonl_line = _core.decode_jsonl_line
read_bounded_first_line = _core.read_bounded_first_line
is_reparse_or_link = _core.is_reparse_or_link

_GENERIC_NON_SESSION_DIR_NAMES = frozenset({
    "logs",
    "log",
    "state",
    "tmp",
    "temp",
    "sessions",
    "archived_sessions",
    "projects",
    "brain",
    "hooks",
    "user-words",
    "handoff",
    ".system_generated",
})
_AGY_BRAIN_PARENT_NAMES = frozenset({"brain", "agy-brain", "antigravity-brain"})


class FileSnapshot(NamedTuple):
    """文件物理身份与内容快照 (st_dev, st_ino, st_size, st_mtime_ns)。"""

    dev: int
    ino: int
    size: int
    mtime_ns: int

    def as_list(self) -> List[int]:
        return [self.dev, self.ino, self.size, self.mtime_ns]

    def dev_ino(self) -> List[int]:
        return [self.dev, self.ino]


class JsonlRecord(NamedTuple):
    """单条完整 JSONL 字典记录及其字节偏移跨度。"""

    offset: int
    end_offset: int
    raw_bytes_len: int
    entry: Dict[str, Any]


@dataclass
class IncrementalScanResult:
    """增量 LF 分帧扫描结果：区分有效记录、确认坏行、未闭合半行与 I/O 瞬态不可读。"""

    records: List[JsonlRecord] = field(default_factory=list)
    new_offset: int = 0
    bad_lines: int = 0
    partial_tail: bool = False
    read_error: Optional[str] = None
    before_stat: Optional[FileSnapshot] = None
    after_stat: Optional[FileSnapshot] = None
    sha256: str = ""
    tail_bytes: bytes = b""
    complete_lines: int = 0


@dataclass
class TailWindowResult:
    """尾部窗口 LF 分帧读取结果。"""

    records: List[Dict[str, Any]] = field(default_factory=list)
    bad_lines: int = 0
    partial_tail: bool = False
    truncated_head: bool = False
    file_size: int = 0
    snapshot: Optional[FileSnapshot] = None
    read_error: Optional[str] = None


class SessionVerificationResult(NamedTuple):
    """会话轨迹绑定核验结果。"""

    ok: bool
    bound: bool
    mismatch: bool
    reason: str
    observed_ids: Tuple[str, ...] = ()


# 轻量化进程内有界 LRU 缓存，避免单事件内多次打开并重复扫描同一未变轨迹。
_TAIL_WINDOW_CACHE: "OrderedDict[Tuple[Any, ...], TailWindowResult]" = OrderedDict()
_HEAD_TAIL_CACHE: "OrderedDict[Tuple[Any, ...], List[Dict[str, Any]]]" = OrderedDict()
_CLAUDE_SESSION_CACHE: "OrderedDict[Tuple[Any, ...], Tuple[bool, str]]" = OrderedDict()
_AGY_SESSION_CACHE: "OrderedDict[Tuple[Any, ...], SessionVerificationResult]" = OrderedDict()


def _cache_get(cache: "OrderedDict[Tuple[Any, ...], Any]", key: Tuple[Any, ...]) -> Any:
    if key in cache:
        cache.move_to_end(key)
        return cache[key]
    return None


def _cache_put(cache: "OrderedDict[Tuple[Any, ...], Any]", key: Tuple[Any, ...], value: Any) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > _CACHE_MAX_ENTRIES:
        cache.popitem(last=False)


def canonical_path_key(path: Path) -> str:
    p = path if isinstance(path, Path) else Path(path)
    try:
        resolved = str(p.resolve())
    except (OSError, RuntimeError, ValueError):
        resolved = os.path.abspath(str(p))
    return resolved.casefold() if os.name == "nt" else resolved


def snapshot_from_stat(st: os.stat_result) -> FileSnapshot:
    return FileSnapshot(int(st.st_dev), int(st.st_ino), int(st.st_size), int(st.st_mtime_ns))


def stat_snapshot(path: Path) -> Optional[FileSnapshot]:
    p = path if isinstance(path, Path) else Path(path)
    try:
        return snapshot_from_stat(p.stat())
    except OSError:
        return None


def fstat_snapshot(fd: int) -> FileSnapshot:
    return snapshot_from_stat(os.fstat(fd))


def stat_signature_list(path: Path) -> List[int]:
    snap = stat_snapshot(path)
    return snap.as_list() if snap is not None else []


def normalize_text_content(
    raw: Any,
    *,
    joiner: str = "\n",
    include_dict: bool = True,
    _depth: int = 0,
) -> str:
    """防御性提取文本正文，安全应对 content 为 None、list、嵌套 dict 或非字符串字段漂移。"""
    if raw is None or isinstance(raw, bool) or _depth > 8:
        return ""
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, list):
        parts: List[str] = []
        for item in raw:
            if isinstance(item, str):
                stripped = item.strip()
                if stripped:
                    parts.append(stripped)
            elif isinstance(item, dict):
                extracted = ""
                for key in ("text", "output_text", "content"):
                    val = item.get(key)
                    if isinstance(val, str) and val.strip():
                        extracted = val.strip()
                        break
                    if isinstance(val, (list, dict)):
                        nested = normalize_text_content(
                            val, joiner=joiner, include_dict=True, _depth=_depth + 1
                        )
                        if nested:
                            extracted = nested
                            break
                if extracted:
                    parts.append(extracted)
            elif isinstance(item, list):
                nested = normalize_text_content(
                    item, joiner=joiner, include_dict=include_dict, _depth=_depth + 1
                )
                if nested:
                    parts.append(nested)
        return joiner.join(parts).strip()
    if include_dict and isinstance(raw, dict):
        for key in ("text", "output_text", "content", "message", "output", "result"):
            val = raw.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, (list, dict)):
                nested = normalize_text_content(
                    val, joiner=joiner, include_dict=True, _depth=_depth + 1
                )
                if nested:
                    return nested
    return ""


def normalize_content_blocks(raw: Any, *, wrap_strings: bool = False) -> List[Dict[str, Any]]:
    """将可能漂移为 None / str / list 的 content 归一化为字典块列表，永不抛 TypeError。"""
    if raw is None:
        return []
    if isinstance(raw, list):
        out: List[Dict[str, Any]] = []
        for item in raw:
            if isinstance(item, dict):
                out.append(item)
            elif wrap_strings and isinstance(item, str) and item:
                out.append({"type": "text", "text": item})
        return out
    if wrap_strings and isinstance(raw, str) and raw:
        return [{"type": "text", "text": raw}]
    if isinstance(raw, dict):
        return [raw]
    return []


def extract_claude_record_session_ids(entry: Any) -> Tuple[str, ...]:
    """扫描 Claude 轨迹顶层记录声明的全部 sessionId / session_id 别名（去重保序）。"""
    if not isinstance(entry, dict):
        return ()
    found: List[str] = []
    for key in ("sessionId", "session_id"):
        val = entry.get(key)
        if isinstance(val, str):
            cleaned = val.strip()
            if cleaned and cleaned not in found:
                found.append(cleaned)
    return tuple(found)


def extract_claude_record_session_id(entry: Any) -> str:
    """提取 Claude 轨迹顶层记录声明的 sessionId / session_id；同记录别名冲突时返回非合法冲突哨兵。"""
    ids = extract_claude_record_session_ids(entry)
    if not ids:
        return ""
    if len(ids) == 1:
        return ids[0]
    return f"<conflict:{'|'.join(ids)}>"


def extract_agy_record_session_ids(entry: Any) -> Tuple[str, ...]:
    """扫描 Antigravity 轨迹记录顶层与 metadata 声明的全部 conversationId / sessionId 别名（去重保序）。"""
    if not isinstance(entry, dict):
        return ()
    found: List[str] = []
    for key in ("conversationId", "conversation_id", "sessionId", "session_id"):
        val = entry.get(key)
        if isinstance(val, str):
            cleaned = val.strip()
            if cleaned and cleaned not in found:
                found.append(cleaned)
    meta = entry.get("metadata")
    if isinstance(meta, dict):
        for key in ("conversationId", "conversation_id", "sessionId", "session_id"):
            val = meta.get(key)
            if isinstance(val, str):
                cleaned = val.strip()
                if cleaned and cleaned not in found:
                    found.append(cleaned)
    return tuple(found)


def extract_agy_record_session_id(entry: Any) -> str:
    """提取 Antigravity 轨迹记录声明的 conversationId / sessionId；同记录别名冲突时返回非合法冲突哨兵。"""
    ids = extract_agy_record_session_ids(entry)
    if not ids:
        return ""
    if len(ids) == 1:
        return ids[0]
    return f"<conflict:{'|'.join(ids)}>"


def iter_lf_jsonl_records(
    raw_bytes: bytes,
    *,
    require_dict: bool = True,
    allow_unterminated_last: bool = False,
) -> Tuple[List[Dict[str, Any]], int, bool]:
    """
    严格按 0x0A (LF) 切分原始字节并解码 JSONL。
    返回 (records, bad_lines, partial_tail)；区分确认坏行与末尾未闭合半行。
    """
    if not raw_bytes:
        return [], 0, False
    ends_with_lf = raw_bytes.endswith(b"\n")
    lines = list(iter_jsonl_lf_lines(raw_bytes))
    records: List[Dict[str, Any]] = []
    bad_lines = 0
    partial_tail = False
    last_idx = len(lines) - 1
    for idx, raw_line in enumerate(lines):
        if not raw_line.strip():
            continue
        is_unterminated = (idx == last_idx) and not ends_with_lf
        try:
            parsed = json.loads(decode_jsonl_line(raw_line))
        except (ValueError, RecursionError):
            if is_unterminated:
                partial_tail = True
            else:
                bad_lines += 1
            continue
        if is_unterminated and not allow_unterminated_last:
            # 即使末尾无 LF 的片段碰巧能被解析，调用方要求严格 LF 终止时亦视作未定稿尾行。
            partial_tail = True
            continue
        if require_dict and not isinstance(parsed, dict):
            bad_lines += 1
            continue
        records.append(parsed)
    return records, bad_lines, partial_tail


def read_jsonl_incremental(
    path: Path,
    offset: int = 0,
    *,
    max_bytes: Optional[int] = None,
    anchor_bytes: int = 128,
    prior_tail: bytes = b"",
    compute_sha256: bool = False,
    stop_at_initial_size: bool = False,
    require_dict: bool = True,
    on_record: Optional[Callable[[JsonlRecord], None]] = None,
) -> IncrementalScanResult:
    """
    严格按 LF (0x0A) 增量扫描 JSONL 文件：
    - 末尾未闭合且不可解析的半行绝不推进 new_offset，并置 partial_tail=True；
    - 完整 LF 终止的坏行计入 bad_lines 并推进偏移，与 OSError (read_error) 严格区分；
    - 读取中途抛 OSError 时仍保留此前已解析的 records 与已推进的 new_offset。
    """
    p = path if isinstance(path, Path) else Path(path)
    start_offset = max(0, int(offset))
    result = IncrementalScanResult(
        new_offset=start_offset,
        tail_bytes=prior_tail[-anchor_bytes:] if anchor_bytes > 0 else b"",
    )
    digest = hashlib.sha256() if compute_sha256 else None
    try:
        with open(p, "rb") as stream:
            before = fstat_snapshot(stream.fileno())
            result.before_stat = before
            max_end = (start_offset + max(0, int(max_bytes))) if max_bytes is not None else None
            if stop_at_initial_size:
                limit_end: Optional[int] = before.size
                if max_end is not None:
                    limit_end = min(limit_end, max_end)
            elif max_end is not None:
                limit_end = max_end
            else:
                limit_end = None

            if start_offset > 0:
                stream.seek(start_offset)

            while True:
                row_offset = stream.tell()
                if limit_end is not None:
                    remaining = limit_end - row_offset
                    if remaining <= 0:
                        break
                    raw_line = stream.readline(remaining)
                else:
                    raw_line = stream.readline()
                if not raw_line:
                    break
                # 在 max_bytes 边界处若未读到 LF，绝不于行中推进游标或解析截断片段。
                if max_end is not None and not raw_line.endswith(b"\n") and row_offset + len(raw_line) >= max_end:
                    result.partial_tail = True
                    break
                if not raw_line.strip():
                    if not raw_line.endswith(b"\n"):
                        result.partial_tail = True
                        break
                    next_off = stream.tell()
                    result.new_offset = next_off
                    result.complete_lines += 1
                    if digest is not None:
                        digest.update(raw_line)
                    if anchor_bytes > 0:
                        result.tail_bytes = (result.tail_bytes + raw_line)[-anchor_bytes:]
                    continue
                try:
                    parsed = json.loads(decode_jsonl_line(raw_line))
                except (ValueError, RecursionError):
                    if not raw_line.endswith(b"\n"):
                        result.partial_tail = True
                        break
                    result.bad_lines += 1
                    result.complete_lines += 1
                    next_off = stream.tell()
                    result.new_offset = next_off
                    if digest is not None:
                        digest.update(raw_line)
                    if anchor_bytes > 0:
                        result.tail_bytes = (result.tail_bytes + raw_line)[-anchor_bytes:]
                    continue
                next_off = stream.tell()
                result.new_offset = next_off
                result.complete_lines += 1
                if digest is not None:
                    digest.update(raw_line)
                if anchor_bytes > 0:
                    result.tail_bytes = (result.tail_bytes + raw_line)[-anchor_bytes:]
                if require_dict and not isinstance(parsed, dict):
                    result.bad_lines += 1
                    continue
                rec = JsonlRecord(row_offset, next_off, len(raw_line), parsed)
                result.records.append(rec)
                if on_record is not None:
                    on_record(rec)
            result.after_stat = fstat_snapshot(stream.fileno())
    except OSError as exc:
        result.read_error = str(exc)
    if digest is not None:
        result.sha256 = digest.hexdigest()
    return result


def read_jsonl_tail_window(
    path: Path,
    window_bytes: int = DEFAULT_TAIL_WINDOW_BYTES,
    *,
    use_cache: bool = True,
    require_dict: bool = True,
) -> TailWindowResult:
    """
    有界读取 JSONL 尾部窗口并严格按 LF (0x0A) 分帧解析。
    超过 window_bytes 时自动丢弃窗口左端被劈断的首半行；缓存以文件物理快照为键。
    """
    p = path if isinstance(path, Path) else Path(path)
    win = max(1024, int(window_bytes))
    snap = stat_snapshot(p)
    if snap is None:
        return TailWindowResult(read_error="file_unavailable")
    cache_key = (canonical_path_key(p), snap, win, bool(require_dict))
    if use_cache:
        cached = _cache_get(_TAIL_WINDOW_CACHE, cache_key)
        if cached is not None:
            return cached

    try:
        with open(p, "rb") as stream:
            opened = fstat_snapshot(stream.fileno())
            size = opened.size
            truncated_head = size > win
            if truncated_head:
                start_pos = size - win
                stream.seek(start_pos - 1)
                prefix_and_raw = stream.read(win + 1)
                if not prefix_and_raw:
                    raw = b""
                else:
                    prev_byte = prefix_and_raw[:1]
                    raw = prefix_and_raw[1:]
                    if prev_byte != b"\n":
                        nl = raw.find(b"\n")
                        if nl == -1:
                            after = fstat_snapshot(stream.fileno())
                            res = TailWindowResult(
                                records=[],
                                bad_lines=0,
                                partial_tail=True,
                                truncated_head=True,
                                file_size=size,
                                snapshot=opened,
                            )
                            if use_cache and opened == snap and after == snap:
                                _cache_put(_TAIL_WINDOW_CACHE, cache_key, res)
                            return res
                        raw = raw[nl + 1 :]
            else:
                raw = stream.read(size)
            after = fstat_snapshot(stream.fileno())
    except OSError as exc:
        return TailWindowResult(read_error=str(exc), snapshot=snap)

    records, bad_lines, partial_tail = iter_lf_jsonl_records(
        raw, require_dict=require_dict, allow_unterminated_last=True
    )
    res = TailWindowResult(
        records=records,
        bad_lines=bad_lines,
        partial_tail=partial_tail,
        truncated_head=truncated_head,
        file_size=size,
        snapshot=opened,
    )
    if use_cache and opened == snap and after == snap:
        _cache_put(_TAIL_WINDOW_CACHE, cache_key, res)
    return res


def _read_jsonl_head_tail_records_with_stat(
    path: Path,
    *,
    head_bytes: int = DEFAULT_IDENTITY_WINDOW_BYTES,
    tail_bytes: int = DEFAULT_IDENTITY_WINDOW_BYTES,
    use_cache: bool = True,
) -> Tuple[List[Dict[str, Any]], Optional[str], Optional[FileSnapshot]]:
    p = path if isinstance(path, Path) else Path(path)
    h_cap = max(4096, int(head_bytes))
    t_cap = max(4096, int(tail_bytes))
    snap = stat_snapshot(p)
    if snap is None:
        return [], "file_unavailable", None
    cache_key = (canonical_path_key(p), snap, h_cap, t_cap)
    if use_cache:
        cached = _cache_get(_HEAD_TAIL_CACHE, cache_key)
        if cached is not None:
            return cached, None, snap

    try:
        with open(p, "rb") as stream:
            opened = fstat_snapshot(stream.fileno())
            size = opened.size
            if size <= h_cap + t_cap:
                raw = stream.read(size)
                records, _, _ = iter_lf_jsonl_records(
                    raw, require_dict=True, allow_unterminated_last=True
                )
            else:
                head_raw = stream.read(h_cap)
                last_nl = head_raw.rfind(b"\n")
                if last_nl != -1:
                    head_records, _, _ = iter_lf_jsonl_records(
                        head_raw[: last_nl + 1], require_dict=True, allow_unterminated_last=False
                    )
                else:
                    # 首行超过 head_bytes 时退化为有界首行流式读取
                    first_line, too_long = read_bounded_first_line(p)
                    if not too_long and first_line:
                        head_records, _, _ = iter_lf_jsonl_records(
                            first_line, require_dict=True, allow_unterminated_last=True
                        )
                    else:
                        head_records = []

                tail_start = size - t_cap
                stream.seek(tail_start - 1)
                tail_probe = stream.read(t_cap + 1)
                if tail_probe:
                    prev_byte = tail_probe[:1]
                    tail_raw = tail_probe[1:]
                    if prev_byte == b"\n":
                        tail_records, _, _ = iter_lf_jsonl_records(
                            tail_raw, require_dict=True, allow_unterminated_last=True
                        )
                    else:
                        first_nl = tail_raw.find(b"\n")
                        if first_nl != -1:
                            tail_records, _, _ = iter_lf_jsonl_records(
                                tail_raw[first_nl + 1 :], require_dict=True, allow_unterminated_last=True
                            )
                        else:
                            tail_records = []
                else:
                    tail_records = []
                records = head_records + tail_records
            after = fstat_snapshot(stream.fileno())
    except OSError as exc:
        return [], str(exc), None

    stable_snap = opened if opened == after else None
    if use_cache and stable_snap is not None and stable_snap == snap:
        _cache_put(_HEAD_TAIL_CACHE, cache_key, records)
    return records, None, stable_snap


def read_jsonl_head_tail_records(
    path: Path,
    *,
    head_bytes: int = DEFAULT_IDENTITY_WINDOW_BYTES,
    tail_bytes: int = DEFAULT_IDENTITY_WINDOW_BYTES,
    use_cache: bool = True,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """
    读取轨迹头部与尾部有界窗口内的全部合法 JSON 字典记录（严格按 LF 分帧），
    用于零全盘开销的会话身份核验与元信息探查。
    """
    records, read_err, _ = _read_jsonl_head_tail_records_with_stat(
        path, head_bytes=head_bytes, tail_bytes=tail_bytes, use_cache=use_cache
    )
    return records, read_err


def _claude_projects_stem_mismatch(p: Path, sid: str) -> bool:
    """检查标准 Claude `projects/<proj>/<stem>.jsonl` 布局下的文件名是否与 expected_sid 冲突（Windows 大小写不敏感）。"""
    parts = p.parts
    if len(parts) >= 3 and parts[-3].casefold() == "projects" and p.suffix.casefold() == ".jsonl":
        if os.name == "nt":
            return p.stem.casefold() != sid.casefold()
        return p.stem != sid
    return False


def _claude_path_is_session_bound(p: Path, sid: str) -> bool:
    """判断路径是否位于标准 Claude `projects/<proj>/<sid>.jsonl` 布局且无符号链接/重解析点。"""
    if not sid or is_reparse_or_link(p):
        return False
    parts = p.parts
    if len(parts) >= 3 and parts[-3].casefold() == "projects" and p.suffix.casefold() == ".jsonl":
        stem_ok = (p.stem.casefold() == sid.casefold()) if os.name == "nt" else (p.stem == sid)
        if not stem_ok:
            return False
        if is_reparse_or_link(p.parent) or is_reparse_or_link(p.parent.parent):
            return False
        return True
    return False


def verify_claude_transcript_session(
    path: Path,
    expected_sid: str,
    *,
    use_cache: bool = True,
    require_session_anchor: bool = True,
) -> Tuple[bool, str]:
    """
    核验显式或自动发现的 Claude 轨迹文件是否属于 expected_sid：
    1. 严格拒绝符号链接与 Windows 重解析点（封堵同名软链 sid_A.jsonl -> sid_B.jsonl）；
    2. 对标准 Claude `projects/<proj>/<stem>.jsonl` 布局无条件核验文件名 stem 与 expected_sid 一致（Windows 大小写不敏感）；
    3. 按 LF 流式全量扫描文件（零 >128 KiB 采样盲区），任一记录声明异会话或冲突的 sessionId/session_id 别名即坚决拒止；
    4. 当 require_session_anchor=True 时，非标准显式路径若全文件无任何匹配的 sessionId 锚点亦按未绑定拒止；
    5. 仅在 fstat 前后一致且等于缓存前 stat 快照时写入缓存。
    """
    sid = str(expected_sid or "").strip()
    if not sid:
        return False, "缺少合法 session_id"
    p = path if isinstance(path, Path) else Path(path)
    if is_reparse_or_link(p):
        return False, "Claude 轨迹路径不得为符号链接或重解析点"
    snap = stat_snapshot(p)
    if snap is None:
        return False, "未找到 Claude 会话轨迹文件"
    if _claude_projects_stem_mismatch(p, sid):
        return False, f"Claude 轨迹文件名与 session_id 不匹配（期望 {sid}，实际 {p.stem}）"

    cache_key = (canonical_path_key(p), snap, sid, bool(require_session_anchor))
    if use_cache:
        cached = _cache_get(_CLAUDE_SESSION_CACHE, cache_key)
        if cached is not None:
            return cached

    def _finish(result: Tuple[bool, str], opened: Optional[FileSnapshot], after: Optional[FileSnapshot]) -> Tuple[bool, str]:
        if use_cache and opened is not None and after is not None and opened == snap and after == snap:
            _cache_put(_CLAUDE_SESSION_CACHE, cache_key, result)
        return result

    saw_matching_sid = False
    try:
        with open(p, "rb") as stream:
            opened = fstat_snapshot(stream.fileno())
            while True:
                raw_line = stream.readline(_MAX_SESSION_SCAN_LINE_BYTES)
                if not raw_line:
                    break
                if len(raw_line) >= _MAX_SESSION_SCAN_LINE_BYTES and not raw_line.endswith(b"\n"):
                    # 超长单行按有界块排空至 LF，同时扫描跨块 sessionId 标记；若含不可解析的 sessionId 字段则 fail-closed
                    saw_sid_hint = (
                        b"sessionId" in raw_line or b"session_id" in raw_line or b"\\u" in raw_line
                    )
                    tail_overlap = raw_line[-32:]
                    while True:
                        chunk = stream.readline(262144)
                        if not chunk:
                            break
                        window = tail_overlap + chunk
                        if not saw_sid_hint and (
                            b"sessionId" in window or b"session_id" in window or b"\\u" in window
                        ):
                            saw_sid_hint = True
                        tail_overlap = chunk[-32:]
                        if chunk.endswith(b"\n"):
                            break
                    if saw_sid_hint:
                        after = fstat_snapshot(stream.fileno())
                        return _finish((False, "Claude 轨迹含超长未核验的 sessionId 记录"), opened, after)
                    continue

                if b"sessionId" not in raw_line and b"session_id" not in raw_line and b"\\u" not in raw_line:
                    continue
                try:
                    entry = json.loads(decode_jsonl_line(raw_line))
                except (ValueError, RecursionError):
                    # 损坏完整行若仍携带显式异会话 sessionId 字面量则拒止
                    if raw_line.endswith(b"\n"):
                        for m in _RAW_CLAUDE_SID_RE.finditer(raw_line):
                            cand_sid = m.group(1).decode("utf-8", errors="ignore").strip()
                            if cand_sid and cand_sid != sid:
                                after = fstat_snapshot(stream.fileno())
                                return _finish(
                                    (False, f"Claude 轨迹 sessionId 不匹配（期望 {sid}，实际 {cand_sid}）"),
                                    opened,
                                    after,
                                )
                    continue
                rec_sids = extract_claude_record_session_ids(entry)
                if len(rec_sids) > 1:
                    after = fstat_snapshot(stream.fileno())
                    return _finish(
                        (False, f"Claude 轨迹单条记录存在冲突 sessionId 别名（期望 {sid}，实际 {', '.join(rec_sids)}）"),
                        opened,
                        after,
                    )
                if rec_sids:
                    if rec_sids[0] != sid:
                        after = fstat_snapshot(stream.fileno())
                        return _finish(
                            (False, f"Claude 轨迹 sessionId 不匹配（期望 {sid}，实际 {rec_sids[0]}）"),
                            opened,
                            after,
                        )
                    if raw_line.endswith(b"\n"):
                        saw_matching_sid = True
            after = fstat_snapshot(stream.fileno())
    except OSError as exc:
        return False, f"无法读取 Claude 轨迹进行会话核验（{exc}）"

    if require_session_anchor and not saw_matching_sid and not _claude_path_is_session_bound(p, sid):
        return _finish(
            (False, f"Claude 非标准轨迹路径缺少匹配的 sessionId 锚点（期望 {sid}）"),
            opened,
            after,
        )

    return _finish((True, ""), opened, after)


def _agy_path_is_session_bound(path: Path, conversation_id: str) -> bool:
    """判断 Antigravity 轨迹路径是否处于绑定当前 conversation_id 的非链接目录结构中。"""
    cid = str(conversation_id or "").strip()
    if not cid:
        return False
    p = path if isinstance(path, Path) else Path(path)
    if is_reparse_or_link(p):
        return False
    abs_p = Path(os.path.abspath(str(p)))
    parts = abs_p.parts
    if len(parts) < 2:
        return False
    cmp_cid = cid.casefold() if os.name == "nt" else cid

    matched_idx = -1
    for idx in range(len(parts) - 2, -1, -1):
        comp = parts[idx].casefold() if os.name == "nt" else parts[idx]
        if comp != cmp_cid:
            continue
        # 检查从该会话目录向下直到轨迹父目录均不含符号链接/重解析点
        cur = Path(*parts[: idx + 1])
        link_found = is_reparse_or_link(cur)
        if not link_found:
            for sub_idx in range(idx + 1, len(parts) - 1):
                cur = cur / parts[sub_idx]
                if is_reparse_or_link(cur):
                    link_found = True
                    break
        if link_found:
            continue
        # 1) <...>/<cid>/.system_generated/.../transcript*.jsonl（标准 Antigravity 布局）
        if idx + 1 < len(parts) - 1 and parts[idx + 1].casefold() == ".system_generated":
            matched_idx = idx
            break
        # 2) <...>/brain/<cid>/.../transcript*.jsonl（或 agy-brain / antigravity-brain）
        if idx > 0 and parts[idx - 1].casefold() in _AGY_BRAIN_PARENT_NAMES:
            matched_idx = idx
            break
        # 3) 直接以合法会话 ID 命名的专属目录 <...>/<cid>/transcript*.jsonl
        if idx == len(parts) - 2 and len(cid) >= 4 and cid.casefold() not in _GENERIC_NON_SESSION_DIR_NAMES:
            matched_idx = idx
            break
    return matched_idx >= 0


def verify_agy_transcript_session(
    path: Path,
    conversation_id: str,
    *,
    use_cache: bool = True,
) -> SessionVerificationResult:
    """
    核验 Antigravity 轨迹文件是否可证实绑定至 conversation_id（供物理文件身份替换后的连续性判定）：
    1. 拒绝符号链接/重解析点；
    2. 若轨迹记录自身声明了顶层 conversationId/sessionId 且与期望不一致 -> mismatch=True, bound=False；
    3. 若轨迹记录显式声明一致的 conversationId/sessionId，或路径处于无链接的会话绑定目录结构中 -> bound=True；
    4. 通用非绑定路径且文件内未声明会话 ID -> ok=True, bound=False（换 inode 时按未证实绑定保守留旧档）。
    """
    cid = str(conversation_id or "").strip()
    p = path if isinstance(path, Path) else Path(path)
    if not cid:
        return SessionVerificationResult(False, False, False, "缺少合法 conversationId")
    if is_reparse_or_link(p):
        return SessionVerificationResult(False, False, True, "轨迹路径为符号链接或重解析点")
    snap = stat_snapshot(p)
    if snap is None:
        return SessionVerificationResult(False, False, False, "轨迹文件不可读取")

    cache_key = (canonical_path_key(p), snap, cid)
    if use_cache:
        cached = _cache_get(_AGY_SESSION_CACHE, cache_key)
        if cached is not None:
            return cached

    records, read_err, opened_snap = _read_jsonl_head_tail_records_with_stat(p, use_cache=use_cache)
    if read_err is not None:
        return SessionVerificationResult(False, False, False, f"读取轨迹核验会话绑定失败（{read_err}）")
    can_cache = bool(use_cache and opened_snap is not None and opened_snap == snap)

    observed: List[str] = []
    for rec in records:
        rec_cids = extract_agy_record_session_ids(rec)
        if not rec_cids:
            continue
        for rec_cid in rec_cids:
            if rec_cid not in observed:
                observed.append(rec_cid)
        if len(rec_cids) > 1:
            res = SessionVerificationResult(
                ok=False,
                bound=False,
                mismatch=True,
                reason=f"轨迹单条记录存在冲突会话标识（期望 {cid}，实际 {', '.join(rec_cids)}）",
                observed_ids=tuple(observed),
            )
            if can_cache:
                _cache_put(_AGY_SESSION_CACHE, cache_key, res)
            return res
        rec_cid = rec_cids[0]
        if rec_cid != cid:
            res = SessionVerificationResult(
                ok=False,
                bound=False,
                mismatch=True,
                reason=f"轨迹会话标识不匹配（期望 {cid}，实际 {rec_cid}）",
                observed_ids=tuple(observed),
            )
            if can_cache:
                _cache_put(_AGY_SESSION_CACHE, cache_key, res)
            return res

    if observed:
        res = SessionVerificationResult(
            ok=True,
            bound=True,
            mismatch=False,
            reason="",
            observed_ids=tuple(observed),
        )
        if can_cache:
            _cache_put(_AGY_SESSION_CACHE, cache_key, res)
        return res

    if _agy_path_is_session_bound(p, cid):
        res = SessionVerificationResult(
            ok=True,
            bound=True,
            mismatch=False,
            reason="",
            observed_ids=(),
        )
        if can_cache:
            _cache_put(_AGY_SESSION_CACHE, cache_key, res)
        return res

    res = SessionVerificationResult(
        ok=True,
        bound=False,
        mismatch=False,
        reason="轨迹文件已替换",
        observed_ids=(),
    )
    if can_cache:
        _cache_put(_AGY_SESSION_CACHE, cache_key, res)
    return res


_INJECTED_TEXT = re.compile(
    r"<(ide_opened_file|ide_selection|ide_diagnostics|system-reminder|task-notification|"
    r"local-command-(?:stdout|stderr|caveat)|environment_context|codex_internal_context|"
    r"subagent_notification|turn_aborted)\b[^>]*>.*?</\1\s*>", re.I | re.S)
_SLASH_FIELD = re.compile(r"<command-(name|args|message)>(.*?)</command-\1>", re.I | re.S)
_USER_ROLES = {"user", "human", "user_input", "usermessage", "user_message"}


def _clean_human_text(text: str) -> str:
    """只去掉宿主包装和独占消息的回显，保留正文中被引用的标签。"""
    text = text.strip()
    if text.startswith("# AGENTS.md instructions for ") and "<INSTRUCTIONS>" in text:
        return ""
    if re.match(r"^\[Message\][^\n]*sender=[^\n]*content=", text):
        return ""
    if "<" in text:
        # 标签块之间若夹有正文，只允许剥离首尾连续的注入块。
        spans = [m.span() for m in _INJECTED_TEXT.finditer(text)]
        left, right = 0, len(text)
        for start, end in spans:
            if text[left:start].strip():
                break
            left = end
        for start, end in reversed(spans):
            if text[end:right].strip():
                break
            right = start
        text = text[left:right].strip()
        if text.startswith("<command-") and not _SLASH_FIELD.sub("", text).strip():
            fields = {k.lower(): v.strip() for k, v in _SLASH_FIELD.findall(text)}
            text = (fields.get("name", "") + " " + fields.get("args", "")).strip()
    return text


def _human_content(raw: Any) -> str:
    """仅接受可见的用户文本块。嵌套工具结果中的 text 不属于用户原话。"""
    parts = []
    for block in normalize_content_blocks(raw, wrap_strings=True):
        if (block.get("type") not in (None, "text", "input_text")
                or block.get("role", "user") not in ("user", "human")
                or block.get("isSidechain") or block.get("isMeta")):
            continue
        value = block.get("text", block.get("content"))
        if isinstance(value, str):
            cleaned = _clean_human_text(value)
            if cleaned:
                parts.append(cleaned)
    return "\n".join(parts)


def human_record_text(item: Dict[str, Any]) -> str:
    """JSONL、SQLite 和增量记录共用同一来源规则。"""
    if item.get("isSidechain") or item.get("isMeta") or item.get("isCompactSummary"):
        return ""
    kind = item.get("type")
    if kind in ("response_item", "event_msg"):
        body = item.get("payload")
        if not isinstance(body, dict):
            return ""
        if kind == "event_msg" and body.get("type") != "user_message":
            return ""
        return human_record_text(body) if body.get("type") not in ("response_item", "event_msg") else ""
    if kind == "USER_INPUT" and item.get("source") not in (None, "USER_EXPLICIT"):
        return ""
    if str(item.get("role") or kind or "").lower() not in _USER_ROLES:
        return ""
    if kind and str(kind).lower() not in _USER_ROLES | {"message"}:
        return ""
    meta = item.get("internal_chat_message_metadata_passthrough")
    if isinstance(meta, dict) and "content_item_metadata" in meta:
        origins = meta["content_item_metadata"]
        raw = item.get("content")
        if not isinstance(raw, list) or not isinstance(origins, list) or len(raw) != len(origins):
            return ""
        return _human_content([
            block for block, origin in zip(raw, origins)
            if isinstance(origin, dict) and isinstance(origin.get("provenance"), dict)
            and origin["provenance"].get("type") == "user"
        ])
    body = item.get("message")
    if isinstance(body, dict):
        if body.get("role", "user") not in ("user", "human") or body.get("isSidechain") or body.get("isMeta"):
            return ""
        return _human_content(body.get("content", body.get("text")))
    return _human_content(item.get("content", item.get("text", item.get("prompt", body))))


def matches_transcript_session(item: Dict[str, Any], session_id: str) -> bool:
    """会话头冲突时丢弃整份转录。逐条声明其他会话的记录仅跳过该行。"""
    if not session_id:
        return True
    body = item.get("payload")
    if item.get("type") == "session_meta" and isinstance(body,dict) and body.get("id") not in (None, session_id):
        raise ValueError("会话头与当前标识不同")
    return all(sid == session_id for sid in extract_agy_record_session_ids(item))


def read_transcript_user_words(path: Path, session_id: str = "") -> List[Dict[str, Any]]:
    """按显式会话标识筛选。Codex 的 event_msg 仅用于缺失 response_item 时的恢复。"""
    records, event_messages = [], []
    has_provenance = False
    try:
        with path.open("r",encoding="utf-8-sig",errors="replace") as f:
            for line in f:
                try:
                    item = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(item, dict):
                    continue
                if not matches_transcript_session(item, session_id):
                    continue
                body = item.get("payload")
                if item.get("type") == "response_item" and isinstance(body,dict) and body.get("role") == "user":
                    meta = body.get("internal_chat_message_metadata_passthrough")
                    if isinstance(meta,dict) and "content_item_metadata" in meta:
                        has_provenance = True
                text = human_record_text(item)
                if text:
                    target = event_messages if item.get("type") == "event_msg" else records
                    target.append({"role":"user","content":text,"timestamp":item.get("timestamp") or ""})
    except (OSError, ValueError):
        return []
    return records if records or has_provenance else event_messages


def read_codex_sqlite_user_words(
    db_path: Path,
    session_id: str = "",
) -> List[Dict[str, Any]]:
    """从 Codex 本地 SQLite 数据库（如 ~/.codex/codex.db 或 thread_history_1.sqlite）读取用户对话记录。

    兼容 schema：
    - thread_items 表 (thread_id, turn_id, item_json, item_type, created_at_ms)
    - messages 表 (role, content, timestamp, session_id)
    - user_prompts / prompts 表 (prompt, timestamp)
    """
    p = Path(db_path) if isinstance(db_path, (str, Path)) else None
    if not p or not p.is_file():
        return []

    import sqlite3

    records: List[Dict[str, Any]] = []
    conn = None
    try:
        conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)

        cur = conn.cursor()

        # 1. 尝试 thread_items 表 (Codex 架构)
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='thread_items'")
        if cur.fetchone():
            cur.execute("PRAGMA table_info(thread_items)")
            col_names = [col[1] for col in cur.fetchall()]
            has_thread_id = "thread_id" in col_names
            order_clause = ""
            if "rollout_ordinal" in col_names and "created_at_ms" in col_names:
                order_clause = "ORDER BY rollout_ordinal ASC, created_at_ms ASC"
            elif "created_at_ms" in col_names:
                order_clause = "ORDER BY created_at_ms ASC"

            query = f"SELECT item_json, item_type FROM thread_items {order_clause}"
            params: Tuple[Any, ...] = ()
            if session_id and has_thread_id:
                query = f"SELECT item_json, item_type FROM thread_items WHERE thread_id = ? {order_clause}"
                params = (session_id,)

            rows = cur.execute(query, params) if not session_id or has_thread_id else ()

            for item_json_raw, item_type in rows:
                itype = str(item_type or "").lower()
                parsed_item = {}
                if isinstance(item_json_raw, str) and item_json_raw.strip():
                    try:
                        parsed_item = json.loads(item_json_raw)
                    except Exception:
                        continue
                elif isinstance(item_json_raw, dict):
                    parsed_item = item_json_raw

                if not isinstance(parsed_item,dict):
                    continue
                p_type = str(parsed_item.get("type") or "").lower()
                p_role = str(parsed_item.get("role") or "").lower()
                is_user = (
                    itype in ("usermessage", "user_message", "user")
                    or p_type in ("usermessage", "user_message", "user_input")
                    or p_role in ("user", "human")
                )
                if is_user:
                    cleaned = human_record_text({"role":"user", **parsed_item})
                    if cleaned:
                        records.append({
                            "role": "user",
                            "content": cleaned,
                            "timestamp": str(parsed_item.get("timestamp") or ""),
                        })

            if records:
                return records

        # 2. 尝试 messages 表 (通用 SQLite 会话表)
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='messages'")
        if cur.fetchone():
            cur.execute("PRAGMA table_info(messages)")
            cols = {col[1] for col in cur.fetchall()}
            role_col = "role" if "role" in cols else ("sender" if "sender" in cols else None)
            content_col = "content" if "content" in cols else ("text" if "text" in cols else ("body" if "body" in cols else None))
            if role_col and content_col and (not session_id or "session_id" in cols):
                if "session_id" in cols and session_id:
                    cur.execute(f"SELECT {role_col}, {content_col} FROM messages WHERE session_id = ?", (session_id,))
                else:
                    cur.execute(f"SELECT {role_col}, {content_col} FROM messages")
                for r_val, c_val in cur.fetchall():
                    if str(r_val or "").lower() in ("user", "human"):
                        cleaned = _human_content(c_val)
                        if cleaned:
                            records.append({"role": "user", "content": cleaned, "timestamp": ""})
                if records:
                    return records

        # 3. 尝试 user_prompts 表
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('user_prompts', 'prompts')")
        row_t = cur.fetchone()
        if row_t:
            tname = row_t[0]
            cur.execute(f"PRAGMA table_info({tname})")
            cols = {col[1] for col in cur.fetchall()}
            p_col = "prompt" if "prompt" in cols else ("content" if "content" in cols else "text")
            scope = next((k for k in ("thread_id","session_id") if k in cols), None)
            if session_id and not scope:
                return []
            if session_id:
                cur.execute(f"SELECT {p_col} FROM {tname} WHERE {scope} = ?",(session_id,))
            else:
                cur.execute(f"SELECT {p_col} FROM {tname}")
            for (p_val,) in cur.fetchall():
                cleaned = _human_content(p_val)
                if cleaned:
                    records.append({"role": "user", "content": cleaned, "timestamp": ""})
            if records:
                return records
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    return records


def recover_codex_session_user_words(
    session_id: str,
    codex_home: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """在无直接 transcript_path 时，从 Codex 本地 SQLite 或 sessions/rollout 回溯用户原话。"""
    sid = str(session_id or "").strip()
    if not re.fullmatch(r"[\w.-]{1,128}",sid) or ".." in sid:
        return []
    home = codex_home
    if home is None:
        env_home = os.environ.get("CODEX_HOME")
        home = Path(env_home) if env_home else Path.home() / ".codex"
    if not home.is_dir():
        return []

    # 1. 优先探测本地 SQLite 数据库
    sqlite_candidates = [
        home / "codex.db",
        home / "thread_history_1.sqlite",
        home / "state_5.sqlite",
    ]
    for db_path in sqlite_candidates:
        if db_path.is_file():
            records = read_codex_sqlite_user_words(db_path, sid)
            if records:
                return records

    # 2. 检索 sessions 目录下的 rollout-*.jsonl 会话记录
    sessions_dir = home / "sessions"
    if sessions_dir.is_dir():
        pattern = f"*-{sid}.jsonl"
        try:
            candidates = sorted(sessions_dir.rglob(pattern), key=lambda p: p.stat().st_mtime if p.is_file() else 0, reverse=True)
            for cand in candidates[:5]:
                if is_reparse_or_link(cand):
                    continue
                records = read_transcript_user_words(cand, sid)
                if records:
                    return records
        except OSError:
            pass

    return []


def append_incremental_user_prompt(
    state_dir: Path,
    session_id: str,
    prompt: str,
    timestamp: str = "",
) -> None:
    """增量持久化 UserPromptSubmit 提交的用户原话，供后续无 transcript 时快速回溯。"""
    sid = str(session_id or "").strip()
    p_text = str(prompt or "").strip()
    if not sid or not p_text:
        return
    st_p = Path(state_dir) if isinstance(state_dir, (str, Path)) else None
    if not st_p:
        return
    ts = timestamp or ""
    if not ts:
        import datetime
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
    record = {"role": "user", "content": p_text, "timestamp": ts}
    try:
        st_p.mkdir(parents=True, exist_ok=True)
        target_f = st_p / f"{sid}_user_prompts.jsonl"
        with open(target_f, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_incremental_user_prompts(
    state_dir: Path,
    session_id: str,
) -> List[Dict[str, Any]]:
    """读取 UserPromptSubmit 增量记录的用户原话。"""
    sid = str(session_id or "").strip()
    if not sid:
        return []
    st_p = Path(state_dir) if isinstance(state_dir, (str, Path)) else None
    if not st_p or not st_p.is_dir():
        return []
    target_files = [
        st_p / f"{sid}_user_prompts.jsonl",
        st_p / f"{sid}_prompts.jsonl",
        st_p / "user-words" / f"{sid}.jsonl",
    ]
    records: List[Dict[str, Any]] = []
    for tf in target_files:
        if tf.is_file():
            try:
                with open(tf, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            item = json.loads(line)
                            if isinstance(item, dict):
                                if any(other != sid for other in extract_agy_record_session_ids(item)):
                                    continue
                                c = human_record_text({"role":"user", **item})
                                if c:
                                    records.append({
                                        "role": "user",
                                        "content": c,
                                        "timestamp": str(item.get("timestamp") or ""),
                                    })
                        except Exception:
                            continue
                if records:
                    return records
            except OSError:
                continue
    return records

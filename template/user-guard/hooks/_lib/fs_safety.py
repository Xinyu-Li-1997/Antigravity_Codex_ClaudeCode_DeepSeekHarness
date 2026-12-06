# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
fs_safety.py - Shared filesystem safety, atomic I/O, bounded JSONL reading, and session lock primitives.
Thin backward-compatible facade delegating all underlying implementations to sibling uguard_core.py.
Pure Python standard library only.
"""

import re
from pathlib import Path
from typing import Any, Iterator

try:
    from . import uguard_core as _core
except ImportError:
    import uguard_core as _core  # type: ignore[no-redef]

CODEX_META_HEAD_BYTES = _core.CODEX_META_HEAD_BYTES
CODEX_META_MAX_LINE_BYTES = _core.CODEX_META_MAX_LINE_BYTES
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

_IO_REPARSE_TAG_SYMLINK = _core._IO_REPARSE_TAG_SYMLINK
_IO_REPARSE_TAG_MOUNT_POINT = _core._IO_REPARSE_TAG_MOUNT_POINT

iter_jsonl_lf_lines = _core.iter_jsonl_lf_lines
decode_jsonl_line = _core.decode_jsonl_line
read_bounded_first_line = _core.read_bounded_first_line
is_reparse_or_link = _core.is_reparse_or_link
_unlock_and_close_fd = _core._unlock_and_close_fd
atomic_write_bytes = _core.atomic_write_bytes
atomic_write_text = _core.atomic_write_text
sanitize_surrogates = _core.sanitize_surrogates
atomic_write_json = _core.atomic_write_json
advisory_file_lock = _core.advisory_file_lock
try_unlink_unheld_lock = _core.try_unlink_unheld_lock
resolve_local_lock_root = _core.resolve_local_lock_root
is_cloud_sync_sensitive_lock_path = _core.is_cloud_sync_sensitive_lock_path
resolve_effective_lock_path = _core.resolve_effective_lock_path


def valid_session_id(session_id: Any) -> bool:
    return isinstance(session_id, str) and bool(_SESSION_ID_RE.fullmatch(session_id))


def session_state_lock(state_dir: Path, session_id: str, timeout_sec: float = 1.5) -> Iterator[None]:
    """串行化同会话状态事务。锁文件作为稳定锚点，进程退出由内核释放锁。"""
    if not valid_session_id(session_id):
        raise ValueError("会话标识缺失或不合法")
    return _core.advisory_file_lock(
        state_dir / f".{session_id}.lock",
        timeout_sec=timeout_sec,
        error_message="未取得会话状态锁，本次未更新状态",
    )

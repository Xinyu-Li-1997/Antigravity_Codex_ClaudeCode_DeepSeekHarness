# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""会话来源枚举、分片合并、停止事件与批量增量采集。"""
from __future__ import annotations

import collections
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.history import history_store as store
    from runtime.history import history_sanitize as sanitize
    from runtime.history import history_sources as session_sources
    from runtime.history import history_query as query
    from runtime.history import transcript_events as card_events
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    _here = str(Path(__file__).resolve().parent)
    if _here not in sys.path:
        sys.path.insert(0, _here)
    import core
    import history_store as store
    import history_sanitize as sanitize
    import history_sources as session_sources
    import history_query as query
    import transcript_events as card_events


_STOP_ID_LENGTH = 256


_STOP_ID_COUNT = 8


def load_stop_masks(path):
    target = sanitize.safe_path(path)
    if not os.path.lexists(core.win_fs_path(target)):
        return {}
    payload = store.read_json(target)
    entries = payload.get("entries")
    if (payload.get("schema") != 1 or not isinstance(entries, dict)
            or payload.get("sha256") != store._mask_checksum(entries)):
        raise ValueError("invalid_stop_masks")
    return entries


def mask_stop_ids(text, path, cfg, identifier=""):
    """无头转录的事件标识可能仅在 Stop 中出现。按来源保存单向摘要，不把标识当成会话身份。"""
    masks = cfg.setdefault("_stop_masks", {})
    if not masks and not identifier:
        return text
    key = store.stop_mask_key(path)
    entries = masks.get(key, {})
    if not isinstance(entries, dict) or len(entries) > _STOP_ID_COUNT or (key in masks and not entries):
        raise ValueError("invalid_stop_masks")
    salt = key.encode("ascii") + b"\0"
    if identifier and not sanitize._UUID.fullmatch(identifier):
        proof = store.fingerprint(salt + identifier.encode("utf8"))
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
                store.save(cfg["_mask_path"], {"schema": 1, "entries": masks, "sha256": store._mask_checksum(masks)})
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
                if value not in found and store.fingerprint(salt + value.encode("utf8")) in entries:
                    found.add(value)
    for width in (-n for n in widths if n < 0):
        for match in re.finditer(rf"(?<![A-Za-z0-9_-])(?=(.{{{width}}})(?![A-Za-z0-9_-]))", text, re.DOTALL):
            value = match[1]
            if value not in found and store.fingerprint(salt + value.encode("utf8")) in entries:
                found.add(value)
    return sanitize.redact(text, sorted(found, key=len, reverse=True)) if found else text


def load_stop_cwds(path) -> dict[str, str]:
    return store.load_stop_cwds_state(path)[0]


EXCLUDED_SEEN_TTL_DAYS = 7


def record_excluded_seen_stat(
    state: Path,
    path_sha256: str,
    size: int,
    mtime_ns: int,
    *,
    now_dt: dt.datetime | None = None,
) -> dict:
    """在 `state/excluded_seen.json` 中原子写入单条排除源的非内容元数据（7 天 TTL，零正文、零明文路径）。"""
    cur_now = now_dt or dt.datetime.now(dt.timezone.utc)
    exp_str = (cur_now + dt.timedelta(days=EXCLUDED_SEEN_TTL_DAYS)).isoformat(timespec="seconds")
    lock_file = sanitize.safe_path(state / "state" / "excluded_seen.lock")
    target = sanitize.safe_path(state / store._EXCLUDED_SEEN_REL)
    record = {
        "path_sha256": path_sha256,
        "size": max(0, int(size)),
        "mtime_ns": max(0, int(mtime_ns)),
        "expires_at": exp_str,
    }
    with core.advisory_file_lock(lock_file, dir_mode=0o700):
        active = store.load_excluded_seen(state, now_dt=cur_now)
        active[path_sha256] = record
        core.atomic_write_json(target, {"schema": 1, "entries": active}, reject_hardlink=True, dir_mode=0o700)
    return record


def record_excluded_seen(
    state: Path,
    source_path: str | Path,
    *,
    st: os.stat_result | None = None,
) -> dict:
    psha = store.source_path_sha256(source_path)
    eff_st = st
    if eff_st is None:
        with contextlib.suppress(OSError, ValueError):
            eff_st = store.regular(Path(source_path))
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
    psha = store.source_path_sha256(source_path)
    table = store.load_excluded_seen(state) if cached_map is None else cached_map
    hit = table.get(psha)
    return bool(hit and hit.get("size") == st.st_size and hit.get("mtime_ns") == st.st_mtime_ns)


def _cached_exclusion(cfg, exclusions, stats):
    """Stop 和批量采集按同一组来源核对排除记录，命中时不刷新有效期。"""
    state = cfg.get("_state_dir")
    if not exclusions or not isinstance(state, Path):
        return False
    entries = cfg.get("_excluded_seen_map")
    if not isinstance(entries, dict):
        entries = store.load_excluded_seen(state)
    if not any(is_excluded_seen_cached(state, p, st, cached_map=entries) for p, st in stats.items()):
        return False
    cfg["_saw_excluded"] = True
    cfg.setdefault("_denied_sources", set()).update(stats)
    return True


def record_positive_stat_cache(
    cache_map: dict[str, dict],
    source_path: Path,
    st: os.stat_result,
    content_sha256: str,
    policy: str,
    documents: dict[str, str],
) -> None:
    psha = store.source_path_sha256(source_path)
    cache_map[psha] = {
        "kind": "positive",
        "path_sha256": psha,
        "size": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "ctime_ns": int(st.st_ctime_ns),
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
    psha = store.source_path_sha256(source_path)
    entry = cache_map.get(psha)
    if (
        entry
        and entry.get("kind") == "positive"
        and entry.get("size") == st.st_size
        and entry.get("mtime_ns") == st.st_mtime_ns
        and entry.get("ctime_ns") == st.st_ctime_ns
        and entry.get("policy") == policy
        and isinstance(entry.get("documents"), dict)
        and entry["documents"]
    ):
        return entry
    return None


def _legacy(src, cfg, issues):
    if not isinstance(src, (str, Path)) or not str(src).strip() or "\x00" in str(src):
        raise ValueError("invalid_legacy_source")
    src = sanitize.policy_path(src)
    if session_sources.private_session_tree(src) or sanitize.is_excluded_path(src, sanitize.effective_exclusions(cfg)):
        raise ValueError("excluded_source")
    source = sanitize.safe_path(src)
    if not core.win_fs_path(source).is_dir():
        raise ValueError("missing_legacy")
    for path in session_sources._walk(source, cfg, issues):
        if path.parent.name.lower() != 'conversations' or path.suffix.lower() != '.md':
            continue
        try:
            original = store.read_bytes(path, cloud=True).decode("utf-8-sig")
            lines = original.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            title = lines[0] if original else ""
            if not title.startswith(("# 会话对话提纯:", "# 会话记录 ")):
                issues.append('unknown_legacy')
                continue
            sid = title.split(':', 1)[-1].strip()
            key = sanitize.digest("legacy", str(path.relative_to(source)), sid, sanitize.digest(str(source)))
            item = session_sources._item(cfg, {"cwd": "legacy:" + sanitize.digest(str(source)), "file": str(path)}, "legacy", key)
            text = "# 旧版会话（来源与项目待确认）\n\n" + '\n'.join(lines[1:]) + '\n'
            yield item, sanitize.redact(sanitize.safe_message(text, issues), [sid, path.stem])
        except session_sources._SAFE_FAILURES:
            issues.append("unreadable_legacy")


def _load_codex_threads_index(
    codex_dir: Path,
    cfg: dict,
    issues: list[str] | None = None,
) -> tuple[dict[str, dict], dict[str, str], dict[str, str]]:
    """从 state_*.sqlite（及含 threads 表的库）只读提取线程工作目录与 <sid>_<epoch_id> 分片关联表。"""
    threads_meta: dict[str, dict] = {}
    epoch_to_sid: dict[str, str] = {}
    path_to_sid: dict[str, str] = {}
    codex_dir = sanitize.policy_path(codex_dir)
    if session_sources.private_session_tree(codex_dir):
        return threads_meta, epoch_to_sid, path_to_sid
    ext_state = cfg.get("_ext_snap_state")
    ext_ws = (ext_state / ".ext-sqlite-snap") if isinstance(ext_state, Path) else None
    eff_excl = sanitize.effective_exclusions(cfg)
    disc_issues: list[str] = []
    discovered = query._discover_codex_sqlite_files(codex_dir, disc_issues)
    if disc_issues:
        cfg["_codex_state_unverified"] = True
        if issues is not None:
            for di in disc_issues:
                if di not in issues:
                    issues.append(di)
    for db in discovered:
        if not query.is_codex_sqlite_name(db.name):
            continue
        paths = [db.with_name(db.name + ext) for ext in ("", "-wal", "-shm", "-journal")]
        if any(sanitize.is_excluded_path(p, eff_excl) for p in paths):
            continue
        try:
            if not os.path.lexists(core.win_fs_path(sanitize.safe_path(db))):
                continue
            with store.open_external_sqlite(
                db,
                workspace_dir=ext_ws,
                state=ext_state,
                cfg=cfg,
                side=cfg.get("_sync_side") or cfg.get("side"),
                scheduled=bool(cfg.get("_scheduled", False)),
                in_memory_if_clean=bool(cfg.get("_ext_dry", False)),
                allow_oversize_readonly=True,
                warnings_out=cfg.get("_storage_warnings"),
            ) as con:
                query._read_threads_table_into(con, threads_meta, epoch_to_sid, path_to_sid)
        except store.StorageBudgetError:
            cfg["_codex_state_unverified"] = True
            continue
        except session_sources._SAFE_FAILURES as exc:
            cfg["_codex_state_unverified"] = True
            if issues is not None:
                code = session_sources._classify_external_sqlite_issue(exc)
                if code not in issues:
                    issues.append(code)
            continue
    return threads_meta, epoch_to_sid, path_to_sid


def _sql_documents(
    con,
    db,
    cfg,
    issues,
    seen,
    *,
    is_oversize=False,
    threads_meta: dict[str, dict] | None = None,
    epoch_to_sid: dict[str, str] | None = None,
):
    restricted = session_sources._restricted_sql(cfg)
    claimed = set()
    journal_path = db.with_name(db.name + "-journal") if is_oversize else None
    for table, keys, sid_col, order in query._sql_layouts(con, db, issues, is_oversize=is_oversize):
        for raw_sid in query._iter_distinct_sql_sids(con, table, sid_col, is_oversize=is_oversize):
            if not sanitize._text(raw_sid):
                issues.append("invalid_sqlite_session")
                continue
            # 按会话选择最高优先级的表。已屏蔽或读取失败的会话不能由旧表补回。
            if raw_sid in claimed:
                continue
            claimed.add(raw_sid)
            logical_sid = (epoch_to_sid or {}).get(raw_sid, raw_sid)
            raw_identity = sanitize.digest("codex", raw_sid)
            logical_identity = sanitize.digest("codex", logical_sid)
            if (raw_identity in seen and seen[raw_identity] is None) or (
                logical_identity in seen and seen[logical_identity] is None
            ):
                continue
            tmeta = (threads_meta or {}).get(raw_sid) or (threads_meta or {}).get(logical_sid) or {}
            eff_excl_sql = sanitize.effective_exclusions(cfg)
            if tmeta.get("cwd") and session_sources._denied_cwd([tmeta["cwd"]], eff_excl_sql):
                continue
            if tmeta.get("subagent") or tmeta.get("invalid_source"):
                continue
            reference = seen.get(raw_identity) if raw_identity in seen else seen.get(logical_identity)
            if eff_excl_sql and cfg.get("_codex_state_unverified"):
                continue
            # 仅有已屏蔽回显的转录不提供课题归属，不能扩大有排除规则时的可读范围。
            if restricted and (reference is None or not reference.get("scope")):
                issues.append("sql_unmapped_omitted")
                continue
            echoes = card_events.UserEchoes()
            rows = session_sources._sql_rows(
                con,
                table,
                keys,
                sid_col,
                order,
                raw_sid,
                issues,
                echoes=echoes,
                logical_sid=logical_sid,
                is_oversize=is_oversize,
                journal_path=journal_path,
            )
            try:
                yield from session_sources._sql_group(
                    rows,
                    logical_sid,
                    db,
                    cfg,
                    issues,
                    reference,
                    echoes=echoes,
                    thread_hint=tmeta,
                )
            except session_sources._SAFE_FAILURES as error:
                if is_oversize and isinstance(error, ValueError) and (
                    "回滚日志" in str(error) or str(error) == "sqlite_pending_journal"
                ):
                    raise
                # 局部异常不能中断其他会话，也不在公开报告中附带敏感的 SQLite 内容。
                cause = str(error)
                issues.append("sqlite_" + cause if cause in {"unsafe_text", "oversize_session",
                                                           "invalid_directory", "project_mismatch"} else
                              "unreadable_sqlite_session")


def _sql_sessions(codex, cfg, issues, seen=None, *, threads_index=None):
    """经 L0 只读快照（或超阈值受限只读 URI 游标）读取 Codex 已提交消息，不在源库创建日志、索引或锁。"""
    codex = sanitize.policy_path(codex)
    if session_sources.private_session_tree(codex):
        return
    if threads_index is not None:
        threads_meta, epoch_to_sid, _ = threads_index
    else:
        threads_meta, epoch_to_sid, _ = _load_codex_threads_index(codex, cfg, issues)
    eff_excl = sanitize.effective_exclusions(cfg)
    for db in query._discover_codex_sqlite_files(codex, issues):
        paths = [db.with_name(db.name + ext) for ext in ("", "-wal", "-shm", "-journal")]
        if any(sanitize.is_excluded_path(p, eff_excl) for p in paths):
            continue
        try:
            if not os.path.lexists(core.win_fs_path(sanitize.safe_path(db))):
                continue
            ext_state = cfg.get("_ext_snap_state")
            ext_ws = (ext_state / ".ext-sqlite-snap") if isinstance(ext_state, Path) else None
            open_meta: dict = {}
            with store.open_external_sqlite(
                db,
                workspace_dir=ext_ws,
                state=ext_state,
                cfg=cfg,
                side=cfg.get("_sync_side") or cfg.get("side"),
                scheduled=bool(cfg.get("_scheduled", False)),
                in_memory_if_clean=bool(cfg.get("_ext_dry", False)),
                allow_oversize_readonly=True,
                meta_out=open_meta,
                warnings_out=cfg.get("_storage_warnings"),
            ) as con:
                query._read_threads_table_into(con, threads_meta, epoch_to_sid, {})
                yield from _sql_documents(
                    con,
                    db,
                    cfg,
                    issues,
                    seen or {},
                    is_oversize=bool(open_meta.get("oversize")),
                    threads_meta=threads_meta,
                    epoch_to_sid=epoch_to_sid,
                )
        except store.StorageBudgetError:
            raise
        except session_sources._SAFE_FAILURES as error:
            code = session_sources._classify_external_sqlite_issue(error)
            if code not in issues:
                issues.append(code)


def _has_existing_archive_doc(
    rel: str,
    cfg: dict,
    available: dict | None = None,
    claimed: dict | None = None,
) -> bool:
    if rel in (cfg.get("_local_docs_map") or {}):
        return True
    if available and rel in available:
        return True
    if rel in (cfg.get("_prior_docs") or {}):
        return True
    if claimed and rel in claimed:
        return True
    state_dir = cfg.get("_state_dir")
    if isinstance(state_dir, Path):
        with contextlib.suppress(OSError, ValueError):
            arch_root = sanitize.safe_path(state_dir / "archive")
            arch_p = sanitize.safe_path(arch_root / rel)
            if arch_p.is_relative_to(arch_root) and os.path.lexists(core.win_fs_path(arch_p)):
                return True
    return False


def _opencode_sessions(data_dir, cfg, issues, *, include_meta: bool = False):
    """经 L0 只读快照原语增量读取 OpenCode v2.6.5 会话库（opencode.db）。"""
    data_dir = sanitize.policy_path(data_dir)
    if session_sources.private_session_tree(data_dir):
        return
    eff_excl = sanitize.effective_exclusions(cfg)
    db = data_dir / "opencode.db"
    paths = [db.with_name(db.name + ext) for ext in ("", "-wal", "-shm", "-journal")]
    if any(sanitize.is_excluded_path(p, eff_excl) for p in paths):
        return
    try:
        if not os.path.lexists(core.win_fs_path(sanitize.safe_path(db))):
            return
        ext_state = cfg.get("_ext_snap_state")
        ext_ws = (ext_state / ".ext-sqlite-snap") if isinstance(ext_state, Path) else None
        with store.open_external_sqlite(
            db,
            workspace_dir=ext_ws,
            state=ext_state,
            cfg=cfg,
            side=cfg.get("_sync_side") or cfg.get("side"),
            scheduled=bool(cfg.get("_scheduled", False)),
            in_memory_if_clean=bool(cfg.get("_ext_dry", False)),
            warnings_out=cfg.get("_storage_warnings"),
        ) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")}
            q = core.quote_sqlite_ident
            required = {"session_v2", "session_message", "session_part"}
            if not required.issubset(tables):
                # 未初始化的库可能只有空表。任一会话表已有记录时，缺表意味着无法确认采集完整。
                if any(con.execute(f"SELECT 1 FROM {q(t)} LIMIT 1").fetchone() for t in required & tables):
                    issues.append("unsupported_sqlite")
                return
            project_worktrees: dict[str, str] = {}
            if "project" in tables:
                proj_cols = {r[1] for r in con.execute(f"PRAGMA table_info({q('project')})")}
                if {"id", "worktree"}.issubset(proj_cols):
                    for pid, wt in con.execute(f"SELECT {q('id')}, {q('worktree')} FROM {q('project')}"):
                        pid_s = sanitize._text(pid)
                        wt_s = sanitize._text(wt).strip()
                        if pid_s and wt_s:
                            project_worktrees[pid_s] = wt_s

            scols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_v2')})")}
            mcols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_message')})")}
            pcols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_part')})")}
            if (
                "id" not in scols
                or not {"id", "session_id", "data"}.issubset(mcols)
                or not {"message_id", "session_id", "data"}.issubset(pcols)
            ):
                issues.append("unsupported_sqlite")
                return

            # 缺少会话行时无法确认目录和可见性。只核对标识，不读取无归属记录的正文。
            for table in ("session_message", "session_part"):
                if con.execute(
                    f"SELECT 1 FROM {q(table)} WHERE session_id IS NULL OR session_id COLLATE BINARY "
                    "NOT IN (SELECT id FROM session_v2 WHERE id IS NOT NULL) LIMIT 1"
                ).fetchone():
                    issues.append("sqlite_orphan_session")
                    break

            sess_want = [
                c for c in ("id", "project_id", "parent_id", "directory", "time_created", "time_updated", "time_archived")
                if c in scols
            ]
            sess_order = (
                f"COALESCE({q('time_created')}, 0) ASC, rowid ASC"
                if "time_created" in scols
                else "rowid ASC"
            )
            sess_rows = con.execute(
                f"SELECT {','.join(q(c) for c in sess_want)} FROM {q('session_v2')} ORDER BY {sess_order}"
            ).fetchall()

            for srow in sess_rows:
                srec = dict(zip(sess_want, srow))
                sid = sanitize._text(srec.get("id"))
                if not sid.strip():
                    continue
                if sanitize._text(srec.get("parent_id")):
                    continue
                if session_sources._opencode_is_archived(srec.get("time_archived")):
                    continue
                proj_id = sanitize._text(srec.get("project_id"))
                raw_dir = sanitize._text(srec.get("directory")).strip()
                worktree = project_worktrees.get(proj_id, "")
                if "\x00" in raw_dir or "\x00" in worktree:
                    issues.append("sqlite_invalid_directory")
                    continue
                if raw_dir in ("/", "\\"):
                    raw_dir = ""
                if worktree in ("/", "\\"):
                    worktree = ""
                candidate_dirs = [d for d in (raw_dir, worktree) if d]
                if session_sources._denied_cwd(candidate_dirs, eff_excl):
                    continue
                chosen_dir = raw_dir or worktree
                sess_stamp = sanitize._time(srec.get("time_created") or srec.get("time_updated"))
                meta = {"sid": sid, "file": str(db)}
                if sess_stamp:
                    meta["stamp"] = sess_stamp
                if chosen_dir:
                    meta["cwd"] = chosen_dir
                    meta["_directories"] = {os.path.normpath(d): None for d in candidate_dirs}
                    chosen_norm = Path(os.path.normpath(chosen_dir))
                    if chosen_norm.is_absolute():
                        matched_root = session_sources._match_project(chosen_norm, cfg["projects"])
                        if matched_root is not None:
                            meta["_project_root"] = matched_root
                sess_issue_start = len(issues)
                try:
                    events = session_sources._opencode_extract_session_events(
                        con, sid, mcols, pcols, sess_stamp, issues, meta=meta, exclusions=eff_excl
                    )
                    if meta.get("_denied") or session_sources._denied_cwd([meta.get("cwd")], eff_excl):
                        continue
                    if not meta.get("_project_root") and meta.get("cwd"):
                        cwd_norm = Path(os.path.normpath(meta["cwd"]))
                        if cwd_norm.is_absolute():
                            matched_root = session_sources._match_project(cwd_norm, cfg["projects"])
                            if matched_root is not None:
                                meta["_project_root"] = matched_root
                    if not events:
                        issues.append("no_visible_turns")
                        continue
                    data: dict[str, list[tuple[str, str, str, str]]] = {}
                    size = 0
                    day = ""
                    for ev in events:
                        size += len(ev[1].encode("utf8")) + 128
                        if size > sanitize.MAX_DOCUMENT:
                            raise ValueError("oversize_session")
                        day = ev[2][:10] or day or sess_stamp[:10]
                        data.setdefault(day, []).append(ev)
                    extra_ids = (proj_id,) if len(proj_id) >= 12 else ()
                    meta["_clean"] = len(issues) == sess_issue_start
                    for ev_day, day_events in data.items():
                        item, doc = session_sources.session_doc(
                            cfg,
                            {**meta, "stamp": day_events[0][2] or ev_day or sess_stamp},
                            "opencode",
                            day_events,
                            sid,
                            extra_ids=extra_ids,
                        )
                        if ev_day:
                            item["key"] = ev_day + "-" + item["key"]
                        if not meta["_clean"] and _has_existing_archive_doc(store.make_path(item), cfg):
                            continue
                        if include_meta:
                            yield item, doc, meta
                        else:
                            yield item, doc
                except session_sources._SAFE_FAILURES as error:
                    cause = str(error)
                    issues.append(
                        "sqlite_" + cause
                        if cause in {"unsafe_text", "oversize_session", "invalid_directory", "project_mismatch",
                                     "orphan_text_part", "unresolved_message"}
                        else "unreadable_sqlite_session"
                    )
    except store.StorageBudgetError:
        raise
    except session_sources._SAFE_FAILURES as error:
        issues.append(session_sources._classify_external_sqlite_issue(error))


def _probe_agy_transcript_visibility(target_path: Path, eff_excl) -> tuple[bool, bool, bool, bool]:
    """有界解析 Antigravity 转录，返回 (文件结构合法, 是否命中排除, 是否含可见事件, 是否含可见用户消息)。"""
    if not core.is_safe_local_path(target_path):
        return False, False, False, False
    try:
        target = sanitize.safe_path(target_path)
        fs_target = core.win_fs_path(target)
        st = store.regular(target)
        if st.st_size <= 0 or st.st_size > sanitize.MAX_DOCUMENT:
            return False, False, False, False
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        max_line = core.CODEX_META_MAX_LINE_BYTES
        rows: list[dict] = []
        total = 0
        with session_sources._open_binary(fs_target, flags) as fp:
            if not os.path.samestat(st, os.fstat(fp.fileno())):
                return False, False, False, False
            while True:
                chunk = fp.readline(max_line + 1)
                if not chunk:
                    break
                total += len(chunk)
                if len(chunk) > max_line or total > sanitize.MAX_DOCUMENT:
                    return False, False, False, False
                if not chunk.strip():
                    continue
                obj = json.loads(chunk.decode("utf-8", errors="replace"))
                if not isinstance(obj, dict):
                    if not rows:
                        return False, False, False, False
                    continue
                rows.append(obj)
        if not rows:
            return False, False, False, False
        probe_meta: dict = {}
        probe_issues: list[str] = []
        has_visible = False
        has_user = False
        for role, body, *_ in session_sources.parse(rows, probe_meta, probe_issues, exclusions=eff_excl):
            if body:
                has_visible = True
                if role == "user":
                    has_user = True
        return True, bool(probe_meta.get("_denied")), has_visible, has_user
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return False, False, False, False


def _is_valid_agy_full_transcript(
    full_path: Path,
    *,
    cfg: dict | None = None,
    sibling_compact: Path | None = None,
) -> bool:
    """校验 Antigravity `transcript_full.jsonl` 合法且含可见消息，避免缺少可见或用户消息的完整转录覆盖含用户消息的紧凑转录。"""
    eff_excl = sanitize.effective_exclusions(cfg)
    ok, denied, has_vis, has_user = _probe_agy_transcript_visibility(full_path, eff_excl)
    if not ok:
        return False
    if denied:
        return True
    if not has_vis:
        return False
    if not has_user:
        sib = sibling_compact if sibling_compact is not None else full_path.with_name("transcript.jsonl")
        sib_ok, sib_denied, _, sib_has_user = _probe_agy_transcript_visibility(sib, eff_excl)
        if sib_ok and not sib_denied and sib_has_user:
            return False
    return True


def _transcript_name_allowed(path: Path, root: Path, client: str) -> bool:
    name = path.name.casefold()
    if not name.endswith(session_sources._EXTENSIONS) or name.endswith("_user_prompts.jsonl") or name == "journal.jsonl":
        return False
    if client == "antigravity" and "/brain/" in root.as_posix().casefold() + "/":
        return name.startswith("transcript")
    return (not name.endswith(".json") or os.path.normcase(root.name) == "conversations"
            or name.startswith(("session", "sess-", "sess_", "rollout-", "conversation", "transcript")))


def _transcripts(cfg, issues, *, swarm_dirs=None):
    eff_excl = sanitize.effective_exclusions(cfg)
    folders = session_sources.roots()
    headless = next((p.parent / "headless-sessions" for client, p in folders
                     if client == "dsh" and p.name == "sessions"), None)
    if headless and cfg.get("include_dsh_headless"):
        folders.append(("dsh", headless))
    elif headless and not sanitize.is_excluded_path(headless, eff_excl):
        try:
            if core.win_fs_path(sanitize.safe_path(headless)).is_dir():
                issues.append("dsh_headless_not_selected")
        except (OSError, ValueError):
            issues.append("dsh_headless_not_selected")
    for p in cfg['projects']:
        project_root = Path(p)
        for name, sub in [('generic', 'sessions'), ('generic', 'transcripts'), ('codex', '.codex/sessions'),
                         ('codex', '.codex/archived_sessions'), ('claude', '.claude/projects'),
                         ('dsh', '.dsh/sessions'), ('antigravity', '.gemini/antigravity/brain')]:
            folders.append((name, project_root / sub))
    seen = set()
    for client, root in folders:
        selected = client == "dsh" and root == headless and cfg.get("include_dsh_headless")
        for path in session_sources._walk(root, cfg, issues, allow_headless=selected):
            if path in seen:
                continue
            seen.add(path)
            fname = path.name.casefold()
            if (swarm_dirs is not None and client == "antigravity" and os.path.normcase(root.name) == "brain"
                    and os.path.normcase(path.parent.name) == "swarm"
                    and os.path.normcase(path.parent.parent.name) == ".system_generated"
                    and fname in ("board.jsonl", "plan.json") and path.parents[3] == root):
                swarm_dirs.add(path.parent)
                continue
            if root == headless and not session_sources._DSH_TRANSCRIPT.fullmatch(fname):
                continue
            if fname.endswith(('.pb', '.bin')):
                # 部分历史安装同时保留二进制和可见文本。两者内容不作等价断言。
                alternate = False
                if (client == 'antigravity' and root.name == 'conversations'
                        and re.fullmatch(r'[A-Za-z0-9_-]+', path.stem)):
                    directory = root.parent / "brain" / path.stem / ".system_generated"
                    if not sanitize.is_excluded_path(directory, eff_excl):
                        alternate = any(
                            f.name.casefold() in ("transcript.jsonl", "transcript_full.jsonl")
                            and core.win_fs_path(f).is_file()
                            and not core.is_reparse_or_link(f)
                            for f in session_sources._walk(directory, cfg, issues)
                        )
                issues.append("binary_with_transcript" if alternate else "unsupported_binary")
                continue
            if not _transcript_name_allowed(path, root, client):
                continue
            if client == 'antigravity' and '/brain/' in root.as_posix().casefold() + '/':
                if fname == 'transcript.jsonl':
                    sibling_full = path.with_name('transcript_full.jsonl')
                    if (
                        not sanitize.is_excluded_path(sibling_full.absolute(), eff_excl)
                        and _is_valid_agy_full_transcript(sibling_full, cfg=cfg, sibling_compact=path)
                    ):
                        continue
                elif fname == 'transcript_full.jsonl':
                    sibling_compact = path.with_name('transcript.jsonl')
                    has_sib = False
                    with contextlib.suppress(OSError):
                        has_sib = core.is_safe_local_path(sibling_compact) and core.win_fs_path(sibling_compact).is_file()
                    if has_sib and not _is_valid_agy_full_transcript(path, cfg=cfg, sibling_compact=sibling_compact):
                        continue
            yield client, path, {}


def _session(path, cfg, client, decompress, meta, issues, expected_sid=''):
    eff_excl = sanitize.effective_exclusions(cfg)
    meta["file"] = str(path)
    meta["_project_root"] = session_sources._match_project(path, cfg["projects"])
    headless = sanitize.path_is_relative_to(path.absolute(), session_sources._dsh_home() / "headless-sessions")
    if headless and (not cfg.get("include_dsh_headless") or client != "dsh"
                     or not session_sources._DSH_TRANSCRIPT.fullmatch(path.name)):
        return
    parts = tuple(map(os.path.normcase, path.parts))
    if path.name.lower().startswith('agent-') or 'subagents' in parts:
        meta.update(subagent=True, child=sanitize.digest(path.stem))
    if '.system_generated' in parts:
        meta.setdefault('sid', path.parts[parts.index('.system_generated')-1])
    elif client == 'dsh' and path.name.startswith('session.') and path.parent.name not in ('sessions', 'headless-sessions'):
        meta.setdefault('sid', path.parent.name)
    sessions = {}
    day = ""
    size = 0
    observed = set()

    def records():
        for row in session_sources.read_events(path, decompress, issues):
            # 只区分已知的运行记录和未知结构，不保存原文。
            if isinstance(row, dict):
                kind = sanitize._text(row.get("type"))
                if len(observed) < 128:
                    observed.add(kind)
                if headless:
                    # 仅采集 DSH 持久化事件；在过滤前先完成 `working-directory/change` 等事件的目录排除与会话归属校验。
                    dirs = session_sources._event_directories(row)
                    if session_sources._denied_cwd(dirs, eff_excl):
                        meta["_denied"] = True
                    for directory in dirs:
                        if sanitize._text(directory):
                            meta.setdefault("_directories", {})[os.path.normpath(directory)] = None
                            meta.setdefault("cwd", sanitize._text(directory))
                    if kind == "session":
                        header_id = sanitize._text(row.get("id"))
                        if header_id and meta.setdefault("sid", header_id) != header_id:
                            raise ValueError("mixed_session")
                    elif kind not in session_sources._DSH_VISIBLE:
                        try:
                            d_sid = card_events.declared_session_id(row)
                        except ValueError:
                            issues.append("mixed_session")
                            continue
                        if d_sid and meta.setdefault("sid", d_sid) != d_sid:
                            issues.append("mixed_session")
                        continue
            yield row

    for event in session_sources.parse(records(), meta, issues, exclusions=eff_excl):
        size += len(event[1].encode('utf8')) + 128
        if size > sanitize.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        day = event[2][:10] or day or meta.get('stamp', '')[:10]
        sessions.setdefault(day, []).append(event)
    if (cfg.get("_require_origin") and not meta.get("_project_root")
            and not any(Path(p).is_absolute() for p in meta.get("_directories", ()))):
        meta["_denied"] = True
    if meta.get("_denied"):
        # 旧暂存可能没有记录嵌套的目录字段，按本次复查的原件路径补充排除。
        cfg.setdefault("_denied_sources", set()).add(Path(os.path.normpath(path)))
    if client == "codex" and meta.get("sid") and (sessions or meta.get("_echoes")):
        meta["_sql_seen"] = session_sources._sql_seen(meta, cfg, sessions)
    if not sessions:
        if expected_sid and not meta.get("sid") and not meta.get("_denied"):
            mask_stop_ids("", path, cfg, expected_sid)
        known = {
            "claude": {
                "started", "launched", "result", "failed", "ai-title", "api-request",
                "api-request-blob", "api-request-route", "api-request-shape", "atis-latch",
                "attachment", "call-started", "cost-state", "file-history-delta",
                "file-history-snapshot", "last-prompt", "mode", "queue-operation",
                "summary", "system", "tools-used",
            },
            "antigravity": {"SYSTEM_MESSAGE", "PLANNER_RESPONSE", "GENERIC", "CHECKPOINT", "ERROR_MESSAGE"},
            "dsh": {
                "session", "action-cards/decision", "agent-preset/selected", "agent/inbox/spliced",
                "approval/asked", "approval/decided", "approval/policy", "assistant/attempt",
                "assistant/message", "command/done", "command/run", "compaction/end",
                "compaction/prune", "compaction/start", "compaction/summary", "deliverables/presented",
                "developer/message", "feedback/message-delete", "feedback/message-put", "feedback/record",
                "goal/change", "hook/invoked", "hook/result", "image/offload",
                "job/registered", "job/settled", "llm/retry", "llm/retry-started",
                "model/selection", "permission/preset", "plan/mode", "request/context",
                "request/header", "sandbox/mode", "schedule/change", "session-log-deepseek/delivery-accepted",
                "session/end-seed", "session/title", "session/title-llm-request", "step/end",
                "step/start", "subagent/catalog", "subagent/descriptor", "subagent/model-selection-policy",
                "system/message", "team/member", "team/message/delivered", "team/message/queued",
                "team/mode", "team/task", "todo/write", "tool-workflow/agent-end",
                "tool-workflow/agent-start", "tool-workflow/run-end", "tool-workflow/run-start", "tool/call",
                "tool/ptc-dispatch", "tool/ptc-dispatch-start", "tool/result", "turn/end",
                "turn/start", "user/message", "web/deepseek-search-llm-request", "working-directory/change",
                "workspace-root/change", "workspace/changes",
            },
            "codex": {
                "session_meta", "response_item", "event_msg", "turn_context",
                "compacted", "token_usage_record", "world_state", "inter_agent_communication_metadata",
            },
        }
        if meta.get("_denied") or session_sources._denied_cwd([meta.get("cwd")], eff_excl):
            return None
        if observed and observed <= known.get(client, set()):
            issues.append("no_visible_turns")
        else:
            issues.append('empty_or_unrecognized')
        return None
    if expected_sid and meta.get('sid') and expected_sid != meta['sid']:
        issues.append('session_mismatch')
        return None
    if meta.get("_denied") or session_sources._denied_cwd([meta.get('cwd')], eff_excl):
        return None
    fallback = sanitize.digest(os.path.normcase(str(path)))
    if client == 'codex' and path.name.startswith('rollout-'):
        fallback = path.name
    raw_stem = path.stem
    stem_id = (
        raw_stem
        if len(raw_stem) >= 12
        and raw_stem.casefold() not in ("transcript", "transcript_full")
        and not session_sources._DSH_TRANSCRIPT.fullmatch(path.name)
        and not session_sources._DSH_TRANSCRIPT.fullmatch(raw_stem)
        else ""
    )
    for day, events in sessions.items():
        metadata = {**meta, "stamp": events[0][2] or day}
        item, doc = session_sources.session_doc(cfg, metadata, client, events, fallback, extra_ids=(stem_id,) if stem_id else ())
        if day:
            item["key"] = day + "-" + item["key"]
        yield item, mask_stop_ids(doc, path, cfg, expected_sid if not meta.get("sid") else "")


def _project_moves(cfg, meta, item, text, previous):
    """仅同一路径的旧缓存能证明归属变更。按旧项目重算整份正文摘要，不能只看会话键。"""
    if item.get("revision") or item.get("kind") != "项目" or "_moves" not in cfg:
        return
    root = meta.get("_project_root")
    if not root:
        # 全局转录的存放路径不能证明课题归属。须有明确会话和一致的绝对工作目录证据。
        directories = meta.get("_directories") or {}
        if not meta.get("sid") or not directories or any(not Path(p).is_absolute() for p in directories):
            return
        matches = {session_sources._match_project(p, cfg["projects"]) for p in directories}
        if len(matches) != 1 or None in matches:
            return
        root = matches.pop()
        alias = cfg["projects"][root]
        if item["project"] != alias + "-" + sanitize.digest("alias", alias):
            return
    for parent, name in cfg["projects"].items():
        if parent == root or not sanitize.path_is_relative_to(root, parent):
            continue
        old_project = name + "-" + sanitize.digest("alias", name)
        if old_project == item["project"]:
            continue
        old = store.make_path({**item, "project": old_project})
        proof = previous.get(old)
        if proof:
            body = text.replace(f"项目 `{item['project']}`", f"项目 `{old_project}`", 1)
            if store.fingerprint(body.encode("utf8")) != proof:
                proof = None
        proposal = (store.make_path(item), proof)
        moves = cfg["_moves"]
        moves[old] = proposal if moves.get(old, proposal) == proposal else None


def _agy_brain_session_dir(path: Path, client: str) -> Path | None:
    parts = tuple(map(os.path.normcase, path.parts))
    if client != "antigravity" or ".system_generated" not in parts:
        return None
    idx = parts.index(".system_generated")
    if idx < 2:
        return None
    bdir = Path(*path.parts[:idx])
    if bdir.parent.name.casefold() != "brain":
        return None
    return bdir


def _agy_brain_plan_stat_sig(path: Path, cfg: dict, client: str) -> list:
    eff_excl = sanitize.effective_exclusions(cfg)
    bdir = _agy_brain_session_dir(path, client)
    if bdir is None or sanitize.is_excluded_path(bdir, eff_excl):
        return []
    sigs = []
    for pname in store.AGY_BRAIN_PLAN_FILES:
        cand = bdir / pname
        if sanitize.is_excluded_path(cand, eff_excl):
            continue
        try:
            if core.is_safe_local_path(cand) and not core.is_reparse_or_link(cand):
                st = core.win_fs_path(cand).lstat()
                if stat.S_ISREG(st.st_mode) and 0 < st.st_size <= core.CODEX_META_MAX_LINE_BYTES:
                    sigs.append([pname, st.st_size, st.st_mtime_ns, st.st_ctime_ns])
        except OSError:
            continue
    return sigs


def _swarm_text(text, suffix, exclusions, *, origins=None):
    """逐条核对看板内容，统一剥离 is_hidden 与 thinking 等内部字段，仅按 LF 切分 JSONL 行。"""
    omitted = object()
    denied = False

    def visible(obj):
        nonlocal denied
        if isinstance(obj, list):
            kept = [v for item in obj if (v := visible(item)) is not omitted]
            return kept if kept or not obj else omitted
        if not isinstance(obj, dict):
            return obj
        paths = (*session_sources._event_directories(obj), *session_sources._agy_tool_paths(obj))
        if session_sources._denied_cwd(paths, exclusions):
            denied = True
            return omitted
        if (
            card_events.hidden(obj)
            or session_sources._is_hidden_finish_meta_obj(obj)
            or card_events.kind(obj) in ("generic", "tool_result")
        ):
            return omitted
        if origins is not None:
            origins.update(dict.fromkeys(p for p in paths if sanitize._text(p)))
        cleaned = {
            k: v
            for k, item in obj.items()
            if str(k).casefold() not in sanitize._FINISH_INTERNAL_KEYS
            and (v := visible(item)) is not omitted
        }
        return cleaned if (cleaned or not obj) else omitted

    lines = [ln.rstrip("\r") for ln in text.split("\n")] if suffix.casefold() == ".jsonl" else [text]
    result = []
    for line in lines:
        if not line.strip():
            continue
        doc = visible(json.loads(line))
        if denied:
            return ""
        if doc is omitted:
            continue
        result.append(json.dumps(sanitize.scrub(doc), ensure_ascii=False))
    return "\n".join(result)


def _agy_brain_plan_docs(path: Path, cfg: dict, client: str, meta: dict, issues: list[str]):
    eff_excl = sanitize.effective_exclusions(cfg)
    bdir = _agy_brain_session_dir(path, client)
    if bdir is None or sanitize.is_excluded_path(bdir, eff_excl):
        return
    sid = meta.get("sid") or bdir.name
    for pname in store.AGY_BRAIN_PLAN_FILES:
        cand = bdir / pname
        if os.path.normcase(path.parent.name) == "swarm" and cand.parent != path.parent:
            continue
        if sanitize.is_excluded_path(cand, eff_excl):
            continue
        try:
            if not core.is_safe_local_path(cand):
                continue
            try:
                core.win_fs_path(cand).lstat()
            except FileNotFoundError:
                continue
            if core.is_reparse_or_link(cand):
                continue
            fs_cand = core.win_fs_path(sanitize.safe_path(cand))
            if not fs_cand.is_file():
                continue
            raw_txt = store.read_bytes(cand, core.CODEX_META_MAX_LINE_BYTES).decode("utf-8-sig", errors="replace").strip()
            if not raw_txt:
                continue
            plan_meta = {**meta, "file": str(cand)}
            if os.path.normcase(cand.parent.name) == "swarm":
                origins = dict(meta.get("_tool_sources", {}))
                raw_txt = _swarm_text(raw_txt, cand.suffix, eff_excl, origins=origins)
                plan_meta["_tool_sources"] = origins
            clean_txt = sanitize.safe_message(raw_txt, issues)
            if not clean_txt.strip():
                continue
            key = sanitize.digest("交接", "antigravity-brain", sid, pname)
            item = session_sources._item(cfg, plan_meta, "交接", key)
            body = f"# 交接 {key}\n\n## Antigravity 规划附件 `{pname}`\n\n{clean_txt}\n"
            yield item, sanitize.redact(body, [sid, bdir.name])
        except session_sources._SAFE_FAILURES:
            issues.append("unreadable_project_document")


def _codex_plan_docs(codex_home, cfg, issues):
    folder = sanitize.policy_path(codex_home / "plans")
    eff_excl = sanitize.effective_exclusions(cfg)
    sys_paths = [cfg.get("_state_dir") or store.state_path()]
    if isinstance(cfg.get("dest"), str) and cfg["dest"].strip():
        sys_paths.append(sanitize.policy_path(cfg["dest"]) / store.LIBRARY)

    def _plan_excluded(p: Path) -> bool:
        absp = p.absolute()
        return (
            session_sources.private_session_tree(absp)
            or sanitize.is_excluded_path(absp, eff_excl)
            or any(sanitize.path_is_relative_to(absp, x) for x in sys_paths)
        )

    if _plan_excluded(folder):
        return
    try:
        safe_folder = sanitize.safe_path(folder)
        fs_folder = core.win_fs_path(safe_folder)
        if not os.path.lexists(fs_folder) or not fs_folder.is_dir():
            return
        entries = sorted(fs_folder.iterdir(), key=lambda e: e.name)
    except (OSError, ValueError):
        issues.append("unreadable_directory")
        return
    for entry in entries:
        path = core.strip_win_extended_drive(entry)
        if path.suffix.casefold() != ".md" or _plan_excluded(path) or core.is_reparse_or_link(path):
            continue
        try:
            if not core.win_fs_path(path).is_file():
                continue
            text = store.read_bytes(path, core.CODEX_META_MAX_LINE_BYTES).decode("utf-8-sig").strip()
            text = sanitize.safe_message(sanitize.clean(text, issues), issues)
            if not text.strip():
                continue
            key = sanitize.digest("交接", "codex-plans", path.name)
            item = session_sources._item(cfg, {"file": str(path)}, "交接", key)
            yield item, sanitize.redact(f"# 交接 {key}\n\n## Codex 规划\n\n{text}\n")
        except session_sources._SAFE_FAILURES:
            issues.append("unreadable_project_document")


def _probe_codex_rollout_header(path: Path, decompress) -> dict:
    """有界读取 Codex rollout 首行元数据（同时支持 `.jsonl` 与 `.jsonl.zst` 或 `.jsonl.zstd`），不整文件解压。"""
    info = {
        "sid": "",
        "base_tid": "",
        "ordinal": 0,
        "meta_ts": "",
        "has_history_base": False,
    }
    try:
        suffix = path.suffix.casefold()
        if suffix in (".zst", ".zstd"):
            probe_issues: list[str] = []
            gen = decompress(path, probe_issues)
            try:
                first_raw = next(gen, None)
            finally:
                gen.close()
        else:
            first_raw = core.read_bounded_first_line(path)
        if not first_raw or not first_raw.strip():
            return info
        obj = json.loads(first_raw)
        if not isinstance(obj, dict) or obj.get("type") != "session_meta":
            return info
        pay = session_sources._mapping(obj.get("payload"))
        info["sid"] = sanitize._text(pay.get("id")).strip()
        if type(obj.get("ordinal")) is int and obj["ordinal"] >= 0:
            info["ordinal"] = obj["ordinal"]
        info["meta_ts"] = sanitize._time(pay.get("timestamp") or obj.get("timestamp"))
        hbase = session_sources._mapping(pay.get("history_base"))
        if hbase:
            info["has_history_base"] = True
            info["base_tid"] = sanitize._text(hbase.get("thread_id")).strip()
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        pass
    return info


def _codex_shard_utc_sort_key(meta_ts: str, rollout_ts: str) -> tuple[int, str]:
    for raw in (meta_ts, rollout_ts):
        s = sanitize._text(raw).strip()
        if not s:
            continue
        norm = re.sub(r"^(\d{4}-\d{2}-\d{2}T\d{2})-(\d{2})-(\d{2})", r"\1:\2:\3", s)
        norm = norm.replace("Z", "+00:00").replace("z", "+00:00")
        try:
            parsed = dt.datetime.fromisoformat(norm)
            utc_dt = parsed.astimezone(dt.timezone.utc) if parsed.tzinfo is not None else parsed.replace(tzinfo=dt.timezone.utc)
            return 0, utc_dt.isoformat()
        except (ValueError, OverflowError):
            continue
    return 1, meta_ts or rollout_ts


def _group_codex_rollout_shards(
    raw_items: list[tuple[str, Path, dict]],
    decompress,
    path_to_sid: dict[str, str],
    epoch_to_sid: dict[str, str],
) -> list[list[dict]]:
    """将扫描到的转录按单文件或同逻辑会话 Codex 多分片序列分组，保留同 stem 副本独立冲突校验。"""
    codex_indices = [
        idx for idx, (client, path, _) in enumerate(raw_items)
        if client == "codex" and query._parse_codex_rollout_stem(path.name) is not None
    ]
    if len(codex_indices) < 2 and not any("_" in raw_items[i][1].name for i in codex_indices):
        return [[{"client": c, "path": p, "meta": m, "epoch_id": "", "logical_sid": ""}] for c, p, m in raw_items]

    probed: dict[int, dict] = {}
    known_sids: set[str] = set(path_to_sid.values()) | set(epoch_to_sid.values())
    for idx in codex_indices:
        _, path, _ = raw_items[idx]
        parsed_name = query._parse_codex_rollout_stem(path.name)
        assert parsed_name is not None
        stem, rollout_ts, rest = parsed_name
        hdr = _probe_codex_rollout_header(path, decompress)
        norm_p = os.path.normcase(str(path.absolute()))
        logical_sid = hdr["sid"] or path_to_sid.get(norm_p) or ""
        if logical_sid:
            known_sids.add(logical_sid)
        probed[idx] = {
            "stem": stem,
            "rollout_ts": rollout_ts,
            "rest": rest,
            "hdr": hdr,
            "logical_sid": logical_sid,
            "epoch_id": "",
        }

    for idx, info in probed.items():
        rest = info["rest"]
        logical_sid = info["logical_sid"]
        hdr_sid = info["hdr"]["sid"]
        resolved_sid = ""
        resolved_ep = ""
        if logical_sid:
            ep = query._extract_epoch_for_sid(rest, logical_sid)
            if ep:
                resolved_sid, resolved_ep = logical_sid, ep
        if not resolved_ep and "_" in rest:
            for cand_sid in sorted(known_sids, key=len, reverse=True):
                ep = query._extract_epoch_for_sid(rest, cand_sid)
                if ep and (not logical_sid or logical_sid in (cand_sid, ep, f"{cand_sid}_{ep}")):
                    resolved_sid, resolved_ep = cand_sid, ep
                    break
            if not resolved_ep:
                cand_sid, _, ep = rest.partition("_")
                if (
                    query._CODEX_SID_TOKEN_RE.fullmatch(cand_sid)
                    and query._CODEX_SID_TOKEN_RE.fullmatch(ep)
                    and (not hdr_sid or hdr_sid in (cand_sid, ep, f"{cand_sid}_{ep}"))
                    and (not logical_sid or logical_sid in (cand_sid, ep, f"{cand_sid}_{ep}"))
                ):
                    resolved_sid, resolved_ep = cand_sid, ep
        if resolved_ep:
            info["logical_sid"] = resolved_sid
            info["epoch_id"] = resolved_ep
            known_sids.add(resolved_sid)
            epoch_to_sid.setdefault(resolved_ep, resolved_sid)
        elif logical_sid in epoch_to_sid:
            parent_sid = epoch_to_sid[logical_sid]
            info["epoch_id"] = logical_sid
            info["logical_sid"] = parent_sid

    by_sid: dict[str, list[int]] = {}
    for idx, info in probed.items():
        if info["logical_sid"]:
            by_sid.setdefault(info["logical_sid"], []).append(idx)

    grouped_first_idx: dict[int, list[dict]] = {}
    consumed: set[int] = set()
    for logical_sid, idx_list in by_sid.items():
        primary_by_stem: dict[str, int] = {}
        duplicate_indices: list[int] = []
        for idx in idx_list:
            stem_key = probed[idx]["stem"].casefold()
            if stem_key not in primary_by_stem:
                primary_by_stem[stem_key] = idx
            else:
                duplicate_indices.append(idx)
        distinct_indices = list(primary_by_stem.values())
        if len(distinct_indices) < 2 and not any(probed[i]["epoch_id"] for i in distinct_indices):
            continue
        distinct_indices.sort(
            key=lambda i: (
                _codex_shard_utc_sort_key(probed[i]["hdr"]["meta_ts"], probed[i]["rollout_ts"]),
                probed[i]["hdr"]["ordinal"],
                1 if (probed[i]["epoch_id"] or probed[i]["hdr"]["has_history_base"]) else 0,
                probed[i]["rollout_ts"],
                raw_items[i][1].name,
            )
        )
        anchor = min(distinct_indices)
        grouped_first_idx[anchor] = [
            {
                "client": "codex",
                "path": raw_items[i][1],
                "meta": raw_items[i][2],
                "epoch_id": probed[i]["epoch_id"],
                "logical_sid": logical_sid,
            }
            for i in distinct_indices
        ]
        consumed.update(distinct_indices)

    batches: list[list[dict]] = []
    for idx, (client, path, meta) in enumerate(raw_items):
        if idx in grouped_first_idx:
            batches.append(grouped_first_idx[idx])
        elif idx not in consumed:
            p_info = probed.get(idx)
            batches.append([
                {
                    "client": client,
                    "path": path,
                    "meta": meta,
                    "epoch_id": p_info["epoch_id"] if p_info else "",
                    "logical_sid": p_info["logical_sid"] if p_info else "",
                }
            ])
    return batches


def _rewrite_codex_epoch_row_ids(row: dict, aliases: tuple[str, ...], logical_sid: str) -> dict:
    """将重跑分片内部携带的 epoch_id 或 <sid>_<epoch_id> 会话字段统一映射回逻辑主会话 sid。"""
    return card_events.rewrite_session_aliases(row, aliases, logical_sid)


def _codex_merged_session(shards: list[dict], cfg: dict, decompress, meta: dict, issues: list[str], expected_sid: str = ""):
    """按分片时间与事件序去重拼接同一 Codex 逻辑会话的多份 rollout 分片，产出单一现役归档。"""
    logical_sid = shards[0]["logical_sid"]
    paths = [s["path"] for s in shards]
    meta["sid"] = logical_sid
    meta["file"] = str(paths[0])
    meta["_files"] = [str(p) for p in paths]
    for p in paths:
        matched_root = session_sources._match_project(p, cfg["projects"])
        if matched_root and not meta.get("_project_root"):
            meta["_project_root"] = matched_root

    sessions: dict[str, list[tuple[str, str, str, str]]] = {}
    day = ""
    size = 0
    observed: set[str] = set()
    emitted_counts: collections.Counter[tuple[str, str, str, str]] = collections.Counter()
    epoch_ids: list[str] = []
    shared_echoes = card_events.UserEchoes()

    for shard in shards:
        s_path: Path = shard["path"]
        ep_id: str = shard["epoch_id"]
        if ep_id and ep_id not in epoch_ids:
            epoch_ids.append(ep_id)
        s_meta: dict = {"sid": logical_sid}
        ep_aliases = (ep_id, f"{logical_sid}_{ep_id}") if ep_id else ()

        def shard_records(cur_path=s_path, aliases=ep_aliases):
            for row in session_sources.read_events(cur_path, decompress, issues):
                if isinstance(row, dict):
                    kind = sanitize._text(row.get("type"))
                    if len(observed) < 128:
                        observed.add(kind)
                    if aliases:
                        row = _rewrite_codex_epoch_row_ids(row, aliases, logical_sid)
                yield row

        remaining_overlap = emitted_counts.copy()
        in_untimed_prefix = bool(emitted_counts)
        shard_emitted: list[tuple[str, str, str, str]] = []
        eff_excl = sanitize.effective_exclusions(cfg)
        for event in session_sources.parse(
            shard_records(), s_meta, issues, exclusions=eff_excl, echoes=shared_echoes
        ):
            role, body, stamp, branch = event
            ev_sig = (role, body, stamp, branch)
            if stamp:
                if remaining_overlap[ev_sig] > 0:
                    remaining_overlap[ev_sig] -= 1
                    continue
                in_untimed_prefix = False
            else:
                if in_untimed_prefix and remaining_overlap[ev_sig] > 0:
                    remaining_overlap[ev_sig] -= 1
                    continue
                in_untimed_prefix = False
            size += len(body.encode("utf8")) + 128
            if size > sanitize.MAX_DOCUMENT:
                raise ValueError("oversize_session")
            day = stamp[:10] or day or s_meta.get("stamp", "")[:10] or meta.get("stamp", "")[:10]
            sessions.setdefault(day, []).append(event)
            shard_emitted.append(ev_sig)
        for ev_sig in shard_emitted:
            emitted_counts[ev_sig] += 1

        if s_meta.get("_denied"):
            meta["_denied"] = True
        for d in s_meta.get("_directories", ()):
            meta.setdefault("_directories", {})[d] = None
        if s_meta.get("_tool_paths"):
            meta.setdefault("_tool_sources", {}).update(s_meta["_tool_sources"])
            seen_tp = meta.setdefault("_tool_paths", [])
            if len(seen_tp) < 128:
                seen_tp.extend(s_meta["_tool_paths"][: 128 - len(seen_tp)])
        if s_meta.get("_echoes"):
            meta.setdefault("_echoes", set()).update(s_meta["_echoes"])
        for mkey in ("cwd", "remote", "parent", "stamp"):
            if s_meta.get(mkey):
                meta.setdefault(mkey, s_meta[mkey])
        if s_meta.get("branch"):
            meta["branch"] = s_meta["branch"]
        if s_meta.get("subagent"):
            meta["subagent"] = True

    if (cfg.get("_require_origin") and not meta.get("_project_root")
            and not any(Path(p).is_absolute() for p in meta.get("_directories", ()))):
        meta["_denied"] = True
    if meta.get("_denied"):
        denied_set = cfg.setdefault("_denied_sources", set())
        for p in paths:
            denied_set.add(Path(os.path.normpath(p)))
    meta["_epoch_ids"] = epoch_ids
    if logical_sid and (sessions or meta.get("_echoes")):
        base_seen = session_sources._sql_seen(meta, cfg, sessions)
        meta["_sql_seen"] = base_seen
        meta["_sql_seen_epochs"] = [
            {**base_seen, "id": sanitize.digest("codex", ep)}
            for ep in epoch_ids
        ]
    if not sessions:
        known_codex = {
            "session_meta", "response_item", "event_msg", "turn_context",
            "compacted", "token_usage_record", "world_state", "inter_agent_communication_metadata",
        }
        if observed and observed <= known_codex:
            issues.append("no_visible_turns")
        else:
            issues.append("empty_or_unrecognized")
        return
    valid_expected = {logical_sid, *epoch_ids, *(f"{logical_sid}_{ep}" for ep in epoch_ids)}
    if expected_sid and logical_sid and expected_sid not in valid_expected:
        issues.append("session_mismatch")
        return
    if meta.get("_denied") or session_sources._denied_cwd([meta.get("cwd")], sanitize.effective_exclusions(cfg)):
        return
    extra_stems = tuple(
        p.stem for p in paths if len(p.stem) >= 12
    ) + tuple(epoch_ids)
    for ev_day, day_events in sessions.items():
        metadata = {**meta, "stamp": day_events[0][2] or ev_day}
        item, doc = session_sources.session_doc(cfg, metadata, "codex", day_events, paths[0].name, extra_ids=extra_stems)
        if ev_day:
            item["key"] = ev_day + "-" + item["key"]
        masked = doc
        for idx_p, p in enumerate(paths):
            masked = mask_stop_ids(masked, p, cfg, expected_sid if (idx_p == 0 and not logical_sid) else "")
        yield item, masked


def _find_codex_sibling_shards_for_stop(path: Path, sid: str, cfg: dict, issues: list[str], decompress) -> list[dict] | None:
    """在 on-stop 快速采集中定位同一 Codex 会话的相邻分片，防止单分片回写覆盖已合并主会话。"""
    parsed = query._parse_codex_rollout_stem(path.name)
    if parsed is None:
        return None
    _, _, rest = parsed
    hdr = _probe_codex_rollout_header(path, decompress)
    candidate_sids: set[str] = set()
    for raw_tok in (hdr["sid"], sid, rest):
        tok = sanitize._text(raw_tok).strip()
        if not tok:
            continue
        if len(tok) >= 8:
            candidate_sids.add(tok)
        if "_" in tok:
            prefix = tok.split("_", 1)[0].strip()
            if len(prefix) >= 8:
                candidate_sids.add(prefix)
    if hdr["base_tid"] and (rest == hdr["base_tid"] or rest.startswith(hdr["base_tid"] + "_")):
        candidate_sids.add(hdr["base_tid"])
    if not candidate_sids:
        return None
    candidates: list[tuple[str, Path, dict]] = []
    seen_p: set[Path] = set()
    codex_roots = [r for c, r in session_sources.roots() if c == "codex"] + [
        Path(p) / sub for p in cfg["projects"] for sub in (".codex/sessions", ".codex/archived_sessions")
    ]
    for croot in codex_roots:
        for cand in session_sources._walk(croot, cfg, issues):
            if cand in seen_p or not _transcript_name_allowed(cand, croot, "codex"):
                continue
            if cand != path and not any(bs in cand.name for bs in candidate_sids):
                continue
            seen_p.add(cand)
            candidates.append(("codex", cand, {}))
    if path not in seen_p:
        candidates.append(("codex", path, {}))
    for batch in _group_codex_rollout_shards(candidates, decompress, {}, {}):
        if (len(batch) > 1 or batch[0]["epoch_id"]) and any(s["path"] == path for s in batch):
            return batch
    return None


_NEGATIVE_STAT_ISSUE_CODES = store.NEGATIVE_STAT_REASONS


def _cache_invalid_source(cfg, path, st, problems):
    """只缓存由文件内容确定的失败。未读完的源文件下次仍须重试。"""
    cache = cfg.get("_source_stat_cache")
    if (isinstance(cache, dict) and st is not None and problems
            and all(code in _NEGATIVE_STAT_ISSUE_CODES for code in problems)):
        store.record_negative_stat_cache(cache, path, st, problems[0])
        cfg["_stat_cache_dirty"] = True


def _extract_excluded_dirs(meta: dict | None, eff_excl, extra=()) -> list[str]:
    if not eff_excl:
        return []
    cands: list[str] = []
    for x in extra:
        if isinstance(x, (str, Path)) and str(x).strip():
            cands.append(str(x).strip())
    if isinstance(meta, dict):
        if isinstance(meta.get("cwd"), str) and meta["cwd"].strip():
            cands.append(meta["cwd"].strip())
        for k in ("_directories", "_tool_sources"):
            for d in meta.get(k) or ():
                if isinstance(d, str) and d.strip():
                    cands.append(d.strip())
    return [d for d in dict.fromkeys(cands) if sanitize.is_excluded_path(d, eff_excl)]


def _record_persist_issue(issues: list[str] | None) -> None:
    if isinstance(issues, list) and "state_persist_failed" not in issues:
        issues.append("state_persist_failed")


def _mark_excluded_file(
    cfg: dict,
    path: Path,
    *,
    st: os.stat_result | None = None,
    denied_dirs=(),
    issues: list[str] | None = None,
) -> None:
    cfg["_saw_excluded"] = True
    denied_set = cfg.setdefault("_denied_sources", set())
    norm_path = Path(os.path.normpath(path))
    denied_set.add(norm_path)
    sibling_paths: list[Path] = [path]
    brain = _agy_brain_session_dir(path, "antigravity")
    if brain is not None:
        for pname in store.AGY_BRAIN_PLAN_FILES:
            bp = Path(os.path.normpath(brain / pname))
            denied_set.add(bp)
            sibling_paths.append(bp)
        for folder in (brain / ".system_generated" / "logs", brain / ".system_generated"):
            for tname in ("transcript.jsonl", "transcript_full.jsonl"):
                tp = Path(os.path.normpath(folder / tname))
                denied_set.add(tp)
                if tp != norm_path:
                    sibling_paths.append(tp)
    state_obj = cfg.get("_state_dir")
    if isinstance(state_obj, Path) and not cfg.get("_ext_dry"):
        eff_excl = sanitize.effective_exclusions(cfg)
        for d in denied_dirs:
            if isinstance(d, (str, Path)) and str(d).strip() and (not eff_excl or sanitize.is_excluded_path(d, eff_excl)):
                try:
                    store.record_stop_cwd(path, cfg, str(d))
                except (OSError, ValueError):
                    _record_persist_issue(issues)
                break
        excl_map = cfg.get("_excluded_seen_map")
        for idx_p, sp in enumerate(sibling_paths):
            try:
                eff_st = st if idx_p == 0 else None
                if idx_p > 0:
                    try:
                        core.win_fs_path(sp).lstat()
                    except FileNotFoundError:
                        continue
                    sanitize.safe_path(sp)
                rec = record_excluded_seen(state_obj, sp, st=eff_st)
                if isinstance(excl_map, dict):
                    excl_map[rec["path_sha256"]] = rec
            except (OSError, ValueError):
                _record_persist_issue(issues)


def _stop_documents(cfg: dict, issues: list[str], decompress, stop: tuple):
    """处理 on-stop 钩子触发的单会话快速增量采集与同项目轻量文档更新。"""
    path_raw, cwd_raw, client, sid = stop
    path = sanitize.policy_path(path_raw) if (path_raw is not None and str(path_raw).strip()) else None
    cwd = sanitize.policy_path(cwd_raw) if (cwd_raw is not None and str(cwd_raw).strip()) else None
    eff_excl = sanitize.effective_exclusions(cfg)
    stat_cache = cfg.get("_source_stat_cache")
    selected = (path and client == "dsh" and cfg.get("include_dsh_headless")
                and session_sources._DSH_TRANSCRIPT.fullmatch(path.name))

    if path is not None and not session_sources.private_session_tree(path, allow_headless=selected):
        if sanitize.is_excluded_path(path.absolute(), eff_excl):
            _mark_excluded_file(cfg, path, denied_dirs=(path.absolute(), *( [cwd] if cwd is not None else [] )), issues=issues)
            return
        if cwd is not None and session_sources._denied_cwd([str(cwd)], eff_excl):
            _mark_excluded_file(cfg, path, denied_dirs=[str(cwd)], issues=issues)
            return
        if client == "antigravity" and path.name.casefold() == "transcript.jsonl":
            sibling_full = path.with_name("transcript_full.jsonl")
            if (
                not sanitize.is_excluded_path(sibling_full.absolute(), eff_excl)
                and _is_valid_agy_full_transcript(sibling_full, cfg=cfg, sibling_compact=path)
            ):
                path = sibling_full
        roots = [r for _, r in session_sources.roots()]
        if selected:
            roots.append(session_sources._dsh_home() / "headless-sessions")
        roots.extend(Path(x) / sub for x in cfg["projects"] for sub in
                     ("sessions", "transcripts", ".codex/sessions", ".codex/archived_sessions",
                      ".claude/projects", ".dsh/sessions", ".gemini/antigravity/brain"))
        allowed = any(sanitize.path_is_relative_to(path.absolute(), r.absolute())
                      and _transcript_name_allowed(path, r, client) for r in roots)
        brain = _agy_brain_session_dir(path, client)
        if not allowed:
            issues.append("unregistered_source")
        elif brain is not None and sid and brain.name != sid:
            issues.append("session_mismatch")
        elif cfg.get("_stop_cwd_issue") == "invalid_stop_cwds" and store.stop_mask_key(path) not in cfg["_stop_cwds"]:
            issues.append("invalid_stop_cwds")
        elif session_sources._denied_cwd(store.stop_directories(path, cfg), eff_excl):
            _mark_excluded_file(cfg, path, denied_dirs=store.stop_directories(path, cfg), issues=issues)
            return
        else:
            try:
                path_st = store.regular(path)
            except session_sources._SAFE_FAILURES:
                issues.append("unreadable_transcript")
                path_st = None
            if path_st is not None:
                if _cached_exclusion(cfg, eff_excl, {path: path_st}):
                    _mark_excluded_file(cfg, path, st=path_st, issues=issues)
                    return
                if isinstance(stat_cache, dict) and store.is_negative_stat_cached(stat_cache, path, path_st):
                    return
                codex_shards = (
                    _find_codex_sibling_shards_for_stop(path, sid, cfg, issues, decompress)
                    if client == "codex"
                    else None
                )
                shard_paths = [s["path"] for s in codex_shards] if codex_shards else [path]
                # 先核对整个分片组，超限延迟和正常入库都不能改写已禁入的 Stop 归属。
                stop_dirs = {sp: store.stop_directories(sp, cfg) for sp in shard_paths}
                if any(session_sources._denied_cwd(dirs, eff_excl) for dirs in stop_dirs.values()):
                    all_sdirs = [d for dirs in stop_dirs.values() for d in dirs]
                    for sp in shard_paths:
                        _mark_excluded_file(cfg, sp, st=path_st if sp == path else None, denied_dirs=all_sdirs, issues=issues)
                    return
                if cfg.get("_stop_cwd_issue") == "invalid_stop_cwds" and not all(stop_dirs.values()):
                    issues.append("invalid_stop_cwds")
                    return
                try:
                    stats = {sp: store.regular(sp) for sp in shard_paths}
                    if codex_shards and _cached_exclusion(cfg, eff_excl, stats):
                        return
                    total_stop_bytes = sum(st.st_size for st in stats.values())
                except session_sources._SAFE_FAILURES:
                    issues.append("unreadable_transcript")
                    total_stop_bytes = -1
                if total_stop_bytes > core.CODEX_META_MAX_LINE_BYTES:
                    for sp in shard_paths:
                        try:
                            mask_stop_ids("", sp, cfg, sid if sp == path else "")
                            if cwd is not None:
                                store.record_stop_cwd(sp, cfg, str(cwd))
                        except (OSError, ValueError):
                            _record_persist_issue(issues)
                    issues.append("deferred_to_sync")
                elif total_stop_bytes >= 0:
                    start_len = len(issues)
                    try:
                        meta = {"_directories": {str(cwd): None}} if cwd is not None else {}
                        for dirs in stop_dirs.values():
                            meta.setdefault("_directories", {}).update(dict.fromkeys(dirs))
                        doc_iter = (
                            _codex_merged_session(codex_shards, cfg, decompress, meta, issues, sid)
                            if codex_shards
                            else _session(path, cfg, client, decompress, meta, issues, sid)
                        )
                        documents = list(doc_iter or ())
                        if meta.get("_denied") or session_sources._denied_cwd([meta.get("cwd")], eff_excl):
                            ex_dirs = _extract_excluded_dirs(meta, eff_excl, [cwd] if cwd is not None else ())
                            for sp in shard_paths:
                                _mark_excluded_file(cfg, sp, st=path_st if sp == path else None, denied_dirs=ex_dirs, issues=issues)
                            return
                        if documents:
                            if cwd is not None:
                                for sp in shard_paths:
                                    try:
                                        store.record_stop_cwd(sp, cfg, str(cwd))
                                    except (OSError, ValueError):
                                        _record_persist_issue(issues)
                            yield from documents
                            yield from _agy_brain_plan_docs(path, cfg, client, meta, issues)
                        elif not codex_shards:
                            _cache_invalid_source(cfg, path, path_st, issues[start_len:])
                    except session_sources._SAFE_FAILURES as exc:
                        err_code = str(exc)
                        if isinstance(exc, ValueError) and err_code == "oversize_session" and cwd is not None:
                            for sp in shard_paths:
                                try:
                                    store.record_stop_cwd(sp, cfg, str(cwd))
                                except (OSError, ValueError):
                                    _record_persist_issue(issues)
                        issues.append("unreadable_transcript")
                        if isinstance(exc, ValueError) and not codex_shards:
                            _cache_invalid_source(cfg, path, path_st, [err_code])
    if cwd is not None and not session_sources._denied_cwd([str(cwd)], eff_excl):
        matched_cwd = session_sources._match_project(cwd, cfg["projects"])
        if matched_cwd is not None:
            yield from session_sources._project_docs(Path(matched_cwd), cfg, issues, small=True)


def _documents(cfg, issues, decompress, legacy=None, stop=None, *, cache, available):
    if legacy is not None:
        yield from _legacy(legacy, cfg, issues)
        return
    if stop is not None:
        yield from _stop_documents(cfg, issues, decompress, stop)
        return
    # 数量较大的会话依次处理，不将整台设备的原文汇集在内存中。
    eff_excl = sanitize.effective_exclusions(cfg)
    stat_cache = cfg.get("_source_stat_cache")
    local_docs_map = cfg.get("_local_docs_map") or {}
    is_full = bool(cfg.get("_full_scan", False))
    is_online = bool(cfg.get("_cloud_online", False))
    claimed = {}
    sql_seen = {}
    inputs = sorted(cfg["projects"].items()), sorted(eff_excl)
    policy = sanitize.digest("visibility-v16", *inputs)
    if cfg.get("_require_origin"):
        policy = sanitize.digest(policy, "explicit-origin")
    prior = cfg.get("_prior_cache", cache)
    present = set()
    codex_home = session_sources.roots()[0][1].parent
    threads_meta, epoch_to_sid, path_to_sid = _load_codex_threads_index(codex_home, cfg, issues)
    codex_state_unverified = bool(eff_excl and cfg.get("_codex_state_unverified"))
    swarm_dirs = set()
    raw_transcripts = list(_transcripts(cfg, issues, swarm_dirs=swarm_dirs))
    # 有转录时只能由通过隐私核对的会话带出附件，不能绕过会话排除规则。
    for client, path, _ in raw_transcripts:
        if brain := _agy_brain_session_dir(path, client):
            swarm_dirs.discard(brain / ".system_generated/swarm")
    if not eff_excl and not cfg.get("_require_origin"):
        for folder in sorted(swarm_dirs):
            yield from _agy_brain_plan_docs(folder / "board.jsonl", cfg, "antigravity", {}, issues)
    yield from _codex_plan_docs(codex_home, cfg, issues)
    grouped_batches = _group_codex_rollout_shards(raw_transcripts, decompress, path_to_sid, epoch_to_sid)

    unmapped_exclusion = False
    for batch in grouped_batches:
        if len(batch) == 1 and not batch[0]["epoch_id"]:
            client = batch[0]["client"]
            path = batch[0]["path"]
            meta = batch[0]["meta"]
            before = None
            try:
                key = sanitize.digest(client, os.path.normcase(str(path.absolute())))
                present.add(key)
                before = store.regular(path)
                if _cached_exclusion(cfg, eff_excl, {path: before}):
                    _mark_excluded_file(cfg, path, st=before, issues=issues)
                    if client == "codex":
                        sid = batch[0]["logical_sid"] or path_to_sid.get(os.path.normcase(str(path.absolute())))
                        if sid:
                            sql_seen[sanitize.digest("codex", sid)] = None
                        else:
                            unmapped_exclusion = True
                    continue
                if client == "codex":
                    hint_sid = batch[0]["logical_sid"] or path_to_sid.get(os.path.normcase(str(path.absolute())))
                    tmeta_hint = threads_meta.get(hint_sid) if hint_sid else None
                    if tmeta_hint and tmeta_hint.get("cwd"):
                        if session_sources._denied_cwd([tmeta_hint["cwd"]], eff_excl):
                            _mark_excluded_file(cfg, path, st=before, denied_dirs=[tmeta_hint["cwd"]], issues=issues)
                            sql_seen[sanitize.digest("codex", hint_sid)] = None
                            continue
                        meta.setdefault("_directories", {})[os.path.normpath(tmeta_hint["cwd"])] = None
                if not is_full and isinstance(stat_cache, dict) and store.is_negative_stat_cached(stat_cache, path, before):
                    continue
                stop_dirs = store.stop_directories(path, cfg)
                if session_sources._denied_cwd(stop_dirs, eff_excl):
                    meta["_denied"] = True
                    _mark_excluded_file(cfg, path, st=before, denied_dirs=stop_dirs, issues=issues)
                    # Codex 还要按会话标识阻止同源数据库副本补投。
                    if client != "codex":
                        continue
                for directory in stop_dirs:
                    meta.setdefault("_directories", {})[os.path.normpath(directory)] = None
                plan_sigs = _agy_brain_plan_stat_sig(path, cfg, client)
                stat_sig = [before.st_size, before.st_mtime_ns, before.st_ctime_ns]
                prev = cache.get(key, {})
                masking = cfg.get("_stop_masks", {}).get(store.stop_mask_key(path))
                visible = policy
                if masking is not None:
                    visible = sanitize.digest(visible, masking)
                context = sanitize.digest(stop_dirs, plan_sigs) if stop_dirs or plan_sigs else None
                pos_key_policy = sanitize.digest(visible, context or "")
                pos_hit = (
                    lookup_positive_stat_cache(stat_cache, path, before, pos_key_policy)
                    if (not is_full and isinstance(stat_cache, dict) and client != "codex")
                    else None
                )
                if (
                    pos_hit is not None
                    and all(local_docs_map.get(k, {}).get("sha256") == v for k, v in pos_hit["documents"].items())
                    and (not is_online or all(available.get(k, {}).get("sha256") == v for k, v in pos_hit["documents"].items()))
                ):
                    claimed.update(pos_hit["documents"])
                    continue
                if prev.get("stat") == stat_sig and isinstance(prev.get("sha256"), str):
                    fingerprint = prev["sha256"]
                elif pos_hit is not None and isinstance(pos_hit.get("sha256"), str):
                    fingerprint = pos_hit["sha256"]
                else:
                    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                    with session_sources._open_binary(core.win_fs_path(path), flags) as raw:
                        if not os.path.samestat(before, os.fstat(raw.fileno())):
                            raise ValueError("source_changed")
                        h_src = hashlib.file_digest(raw, "sha256")
                    fingerprint = h_src.hexdigest()
                if (not meta.get("_denied") and prev.get("sha256") == fingerprint and prev.get("documents")
                        and prev.get("context") == context
                        and prev.get("policy") == visible and (client != "codex" or "sql_seen" in prev)
                        and all(available.get(k, {}).get("sha256") == v for k, v in prev["documents"].items())):
                    if prev.get("stat") != stat_sig:
                        cache[key] = {**prev, "stat": stat_sig}
                    claimed.update(prev["documents"])
                    if client == "codex":
                        session_sources._sql_merge(sql_seen, prev["sql_seen"])
                    continue
                start = len(issues)
                documents = {}
                session_docs = list(_session(path, cfg, client, decompress, meta, issues) or ())
                after = store.regular(path)
                if stat_sig != [after.st_size, after.st_mtime_ns, after.st_ctime_ns]:
                    raise ValueError("source_changed")
                if meta.get("_denied") or session_sources._denied_cwd([meta.get("cwd")], eff_excl):
                    ex_dirs = _extract_excluded_dirs(meta, eff_excl, stop_dirs)
                    _mark_excluded_file(cfg, path, st=after, denied_dirs=ex_dirs, issues=issues)
                    if isinstance(stat_cache, dict):
                        psha = store.source_path_sha256(path)
                        if psha in stat_cache:
                            stat_cache.pop(psha, None)
                            cfg["_stat_cache_dirty"] = True
                elif client == "codex" and meta.get("sid") and session_sources._denied_cwd(
                    [(threads_meta.get(meta["sid"]) or {}).get("cwd")], eff_excl
                ):
                    tcwd = (threads_meta.get(meta["sid"]) or {}).get("cwd")
                    meta["_denied"] = True
                    session_docs = []
                    _mark_excluded_file(cfg, path, st=after, denied_dirs=[tcwd] if tcwd else (), issues=issues)
                elif client == "codex" and codex_state_unverified:
                    continue
                elif session_docs:
                    session_docs.extend(_agy_brain_plan_docs(path, cfg, client, meta, issues))
                else:
                    _cache_invalid_source(cfg, path, after, issues[start:])
                for item, text in session_docs:
                    rel = store.make_path(item)
                    checksum = store.fingerprint(text.encode("utf8"))
                    if rel in claimed:
                        if checksum == claimed[rel]:
                            documents[rel] = checksum
                            continue
                        # 当前目录优先。已有同标识不同正文时，保留后读到的归档副本。
                        item = {**item, "revision": True, "sha256": checksum}
                        rel = store.make_path(item)
                    documents[rel] = checksum
                    claimed[rel] = checksum
                    old = prior.get(key, {})
                    if len(issues) == start:
                        _project_moves(cfg, meta, item, text,
                                       old.get("documents", {}) if old.get("sha256") == fingerprint else {})
                    yield item, text
                if client == "codex" and meta.get("sid"):
                    if meta.get("_denied") or session_sources._denied_cwd([meta.get("cwd")], eff_excl):
                        sql_seen[sanitize.digest("codex", meta["sid"])] = None
                    else:
                        session_sources._sql_merge(sql_seen, meta.get("_sql_seen"))
                if documents and len(issues) == start:
                    cache[key] = {"sha256": fingerprint, "stat": stat_sig, "documents": documents, "policy": visible}
                    if context:
                        cache[key]["context"] = context
                    if client == "codex":
                        cache[key]["sql_seen"] = meta.get("_sql_seen")
                    if isinstance(stat_cache, dict):
                        record_positive_stat_cache(stat_cache, path, after, fingerprint, pos_key_policy, documents)
                        cfg["_stat_cache_dirty"] = True
            except session_sources._SAFE_FAILURES as exc:
                issues.append("unreadable_transcript")
                if isinstance(exc, ValueError):
                    _cache_invalid_source(cfg, path, before, [str(exc)])
            continue

        # 同一逻辑会话的 Codex 多分片（或带 _<epoch_id> 续接分片）合并归档
        try:
            shard_states: list[dict] = []
            all_stop_dirs: list[str] = []
            maskings: list = []
            meta = {}
            stats = {shard["path"]: store.regular(shard["path"]) for shard in batch}
            if _cached_exclusion(cfg, eff_excl, stats):
                for shard in batch:
                    for identity in (shard["logical_sid"], shard["epoch_id"]):
                        if identity:
                            sql_seen[sanitize.digest("codex", identity)] = None
                continue
            for shard in batch:
                s_path = shard["path"]
                s_key = sanitize.digest("codex", os.path.normcase(str(s_path.absolute())))
                present.add(s_key)
                s_before = stats[s_path]
                s_stops = store.stop_directories(s_path, cfg)
                if session_sources._denied_cwd(s_stops, eff_excl):
                    meta["_denied"] = True
                    _mark_excluded_file(cfg, s_path, st=s_before, denied_dirs=s_stops, issues=issues)
                for id_cand in (shard["logical_sid"], shard["epoch_id"]):
                    th = threads_meta.get(id_cand) if id_cand else None
                    if th and th.get("cwd"):
                        if session_sources._denied_cwd([th["cwd"]], eff_excl):
                            meta["_denied"] = True
                            _mark_excluded_file(cfg, s_path, st=s_before, denied_dirs=[th["cwd"]], issues=issues)
                        else:
                            meta.setdefault("_directories", {})[os.path.normpath(th["cwd"])] = None
                for directory in s_stops:
                    if directory not in all_stop_dirs:
                        all_stop_dirs.append(directory)
                    meta.setdefault("_directories", {})[os.path.normpath(directory)] = None
                s_stat = [s_before.st_size, s_before.st_mtime_ns, s_before.st_ctime_ns]
                s_prev = cache.get(s_key, {})
                if s_prev.get("stat") == s_stat and isinstance(s_prev.get("sha256"), str):
                    s_fp = s_prev["sha256"]
                else:
                    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                    with session_sources._open_binary(core.win_fs_path(s_path), flags) as raw:
                        if not os.path.samestat(s_before, os.fstat(raw.fileno())):
                            raise ValueError("source_changed")
                        s_fp = hashlib.file_digest(raw, "sha256").hexdigest()
                m_entry = cfg.get("_stop_masks", {}).get(store.stop_mask_key(s_path))
                if m_entry is not None:
                    maskings.append((s_key, m_entry))
                shard_states.append({
                    "shard": shard,
                    "path": s_path,
                    "key": s_key,
                    "before": s_before,
                    "stat": s_stat,
                    "fp": s_fp,
                    "prev": s_prev,
                })

            visible = sanitize.digest(policy, maskings) if maskings else policy
            group_context = sanitize.digest(
                "codex-shards-v2", batch[0]["logical_sid"],
                [(ss["key"], ss["fp"], ss["shard"]["epoch_id"]) for ss in shard_states],
                tuple(all_stop_dirs),
            )
            first_prev = shard_states[0]["prev"]
            if (
                not meta.get("_denied")
                and first_prev.get("documents")
                and all(
                    ss["prev"].get("sha256") == ss["fp"]
                    and ss["prev"].get("context") == group_context
                    and ss["prev"].get("policy") == visible
                    and "sql_seen" in ss["prev"]
                    and ss["prev"].get("documents") == first_prev["documents"]
                    for ss in shard_states
                )
                and all(available.get(k, {}).get("sha256") == v for k, v in first_prev["documents"].items())
            ):
                for ss in shard_states:
                    if ss["prev"].get("stat") != ss["stat"]:
                        cache[ss["key"]] = {**ss["prev"], "stat": ss["stat"]}
                    saved = ss["prev"]["sql_seen"]
                    session_sources._sql_merge(sql_seen, saved)
                    ep = ss["shard"]["epoch_id"]
                    if ep and saved:
                        session_sources._sql_merge(sql_seen, {**saved, "id": sanitize.digest("codex", ep)})
                claimed.update(first_prev["documents"])
                continue

            start = len(issues)
            documents = {}
            session_docs = list(_codex_merged_session(batch, cfg, decompress, meta, issues) or ())
            ex_shard_dirs = _extract_excluded_dirs(meta, eff_excl, all_stop_dirs)
            for ss in shard_states:
                after = store.regular(ss["path"])
                if ss["stat"] != [after.st_size, after.st_mtime_ns, after.st_ctime_ns]:
                    raise ValueError("source_changed")
                if meta.get("_denied") or session_sources._denied_cwd([meta.get("cwd")], eff_excl):
                    _mark_excluded_file(cfg, ss["path"], st=after, denied_dirs=ex_shard_dirs, issues=issues)
            if codex_state_unverified and not meta.get("_denied"):
                continue
            for item, text in session_docs:
                rel = store.make_path(item)
                checksum = store.fingerprint(text.encode("utf8"))
                if rel in claimed:
                    if checksum == claimed[rel]:
                        documents[rel] = checksum
                        continue
                    item = {**item, "revision": True, "sha256": checksum}
                    rel = store.make_path(item)
                documents[rel] = checksum
                claimed[rel] = checksum
                old = prior.get(shard_states[0]["key"], {})
                if len(issues) == start:
                    _project_moves(cfg, meta, item, text, old.get("documents", {}))
                yield item, text

            logical_sid = meta.get("sid", "")
            epoch_ids = meta.get("_epoch_ids") or []
            if logical_sid:
                if meta.get("_denied") or session_sources._denied_cwd([meta.get("cwd")], eff_excl):
                    sql_seen[sanitize.digest("codex", logical_sid)] = None
                    for ep in epoch_ids:
                        sql_seen[sanitize.digest("codex", ep)] = None
                else:
                    session_sources._sql_merge(sql_seen, meta.get("_sql_seen"))
                    for ep_seen in meta.get("_sql_seen_epochs") or ():
                        session_sources._sql_merge(sql_seen, ep_seen)
            if documents and len(issues) == start:
                base_sql_seen = meta.get("_sql_seen")
                for ss in shard_states:
                    cache[ss["key"]] = {
                        "sha256": ss["fp"],
                        "stat": ss["stat"],
                        "documents": documents,
                        "policy": visible,
                        "context": group_context,
                        "sql_seen": base_sql_seen,
                    }
                    if ep := ss["shard"]["epoch_id"]:
                        cache[ss["key"]]["sql_epoch_id"] = sanitize.digest("codex", ep)
        except session_sources._SAFE_FAILURES:
            issues.append("unreadable_transcript")
    oc_sessions_docs: dict[str, dict[str, str]] = {}
    for item, text, oc_meta in _opencode_sessions(session_sources._opencode_data_dir(), cfg, issues, include_meta=True):
        rel = store.make_path(item)
        checksum = store.fingerprint(text.encode("utf8"))
        sid = oc_meta.get("sid", "")
        oc_key = sanitize.digest("opencode-db", sid) if sid else ""
        if oc_key:
            present.add(oc_key)
        if not oc_meta.get("_clean", True) and _has_existing_archive_doc(rel, cfg, available=available, claimed=claimed):
            existing_sha = (
                local_docs_map.get(rel, {}).get("sha256")
                or available.get(rel, {}).get("sha256")
                or (cfg.get("_prior_docs") or {}).get(rel, {}).get("sha256")
            )
            if existing_sha:
                claimed.setdefault(rel, existing_sha)
            continue
        if rel in claimed:
            if checksum == claimed[rel]:
                if oc_key and oc_meta.get("_clean"):
                    oc_sessions_docs.setdefault(oc_key, {})[rel] = checksum
                continue
            item = {**item, "revision": True, "sha256": checksum}
            rel = store.make_path(item)
        claimed[rel] = checksum
        if oc_key and oc_meta.get("_clean"):
            oc_sessions_docs.setdefault(oc_key, {})[rel] = checksum
            old_docs = prior.get(oc_key, {}).get("documents", {})
            _project_moves(cfg, oc_meta, item, text, old_docs)
        yield item, text
    for oc_key, docs_map in oc_sessions_docs.items():
        if docs_map:
            cache[oc_key] = {"documents": docs_map, "policy": policy}
    # 仍有独立现役来源的父项目文档不能按旧副本处理。
    if "_moves" in cfg:
        for old in claimed:
            if old in cfg["_moves"] or "reclassified_to" in available.get(old, {}):
                cfg["_moves"][old] = None
    # 已删除本地转录时，仍可用本机先前验证过的发言摘要去重，不读取已排除的来源。
    if not eff_excl:
        old_policies = {
            sanitize.digest(label, *inputs)
            for label in (
                "visibility-v6",
                "visibility-v7",
                "visibility-v8",
                "visibility-v9",
                "visibility-v10",
                "visibility-v11",
                "visibility-v12",
                "visibility-v13",
                "visibility-v14",
                "visibility-v15",
            )
        }
        previous_docs = cfg.get("_prior_docs", available)
        for key, saved in prior.items():
            old = saved.get("sql_seen")
            if (key not in present and old
                    and (saved.get("policy") == policy or saved.get("policy") in old_policies)
                    and saved.get("documents")
                    and all(previous_docs.get(k, {}).get("sha256") == v for k, v in saved["documents"].items())):
                # 旧归属不再可靠，只使用可回证的发言计数。新增数据库消息自行判定归属。
                identities = [old["id"]]
                epoch = saved.get("sql_epoch_id")
                if isinstance(epoch, str) and store._HEX.fullmatch(epoch):
                    identities.append(epoch)
                for identity in identities:
                    if identity not in sql_seen:
                        session_sources._sql_merge(sql_seen, {
                            **old, "id": identity, "scope": None,
                            "_previous_scope": old["scope"], "_previous_docs": previous_docs,
                        })
                        cache[key] = saved
    for item, text in _sql_sessions(
        codex_home,
        {**cfg, "_unmapped_exclusion": True} if unmapped_exclusion else cfg,
        issues,
        sql_seen,
        threads_index=(threads_meta, epoch_to_sid, path_to_sid),
    ):
        rel = store.make_path(item)
        legacy = store.make_path({**item, "key": item["key"].replace("sql-", "", 1)})
        if (rel not in available and available.get(legacy, {}).get("sha256") == store.fingerprint(text.encode())):
            continue
        if rel not in claimed:
            yield item, text
    for root in cfg["projects"]:
        yield from session_sources._project_docs(Path(root), cfg, issues)

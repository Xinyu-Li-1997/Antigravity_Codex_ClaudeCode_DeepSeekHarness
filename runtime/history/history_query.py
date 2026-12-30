# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Codex 数据库布局、索引重建、全文检索与会话游标。"""
from __future__ import annotations

import base64
from collections import Counter, defaultdict
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path, PureWindowsPath

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.history import history_store as store
    from runtime.history import history_sanitize as sanitize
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
    import transcript_events as card_events


def checked_write(cfg, rel, data):
    if not store.check_destination(cfg):
        raise OSError("offline")
    root = sanitize.safe_path(Path(cfg['dest']) / store.LIBRARY)
    p = sanitize.safe_path(root / rel)
    if not p.is_relative_to(root):
        raise ValueError("outside_library")
    for component in reversed(p.parents):
        if component.is_relative_to(root) and component != root:
            core.win_fs_path(component).mkdir(mode=0o700, exist_ok=True)
    if not store.check_destination(cfg):
        raise OSError("offline")
    # 云盘或模拟目录的可见容量与本机索引卷分别检查。底层服务仍可能在写入时拒绝配额。
    if len(data) >= 1024 * 1024:
        _, free = store._volume_capacity_and_free(root, allow_parent_fallback=False)
        if free < len(data) + store.MIN_LOCAL_FREE_RESERVE:
            raise store.StorageBudgetError("destination_disk_low")
    store._cloud_atomic_write_bytes(p, data)


def _publish(state, cfg, ledger, original):
    source = store.owner(cfg)
    if store.load_ledger(cfg, source) != original:
        raise ValueError("owner_manifest_changed")
    ledger["updated"] = store.now()
    checkpoint = store._checkpoint(state, cfg)
    intent = sanitize.safe_path(checkpoint.with_suffix(".publishing"))
    intended_digest = store._ledger_digest(ledger)
    raw = json.dumps(ledger, ensure_ascii=False).encode("utf-8")
    # 只更新回执也可能超出清单读回上限。写入发布意向前核对最终字节数。
    if len(raw) > sanitize.MAX_DOCUMENT:
        raise ValueError("owner_manifest_oversize")
    store.save(intent, {"sha256": intended_digest})
    checked_write(cfg, Path("同步状态") / (source + ".json"), raw)
    del raw
    if store.load_ledger(cfg, source) != ledger:
        raise ValueError("owner_manifest_unconfirmed")
    store.save(checkpoint, store._hashes(ledger))
    core.win_fs_path(intent).unlink()


_QUARANTINE_DIR_NAME = ".index-quarantine"


_STAGING_ALLOWED_MEMBERS = frozenset({"owner.json", "index.sqlite3", "index.sqlite3-journal"})


_QUARANTINE_ALLOWED_MEMBERS = frozenset({"owner.json", "index.sqlite3"})


_INDEX_CONTROL_BYTES = 16 * 1024 * 1024


def mark_index_pending(state: Path, *, reason: str = "pending") -> None:
    generations, counts, sizes, _ = store._last_index_progress(state)
    store.save(
        state / store._INDEX_STATE_NAME,
        {"schema": 1, "current": False, "reason": reason, "updated_at": store.now(),
         "generations": generations, "document_counts": counts, "document_bytes": sizes},
    )


def mark_index_current(state: Path, *, generations: dict[str, str], document_counts: dict[str, int],
                       document_bytes: dict[str, int]) -> None:
    store.save(
        state / store._INDEX_STATE_NAME,
        {"schema": 1, "current": True, "generations": generations, "document_counts": document_counts,
         "document_bytes": document_bytes, "updated_at": store.now()},
    )


def _growth_budget_bytes(payload_bytes: int) -> int:
    # 正文、FTS5 内容副本、倒排表、元数据与合并页的工程预算；另以连接级页数限制约束实际增长。
    return _INDEX_CONTROL_BYTES + 8 * payload_bytes


def _cap_page_growth(con: sqlite3.Connection, growth: int) -> None:
    page_size = con.execute("PRAGMA page_size").fetchone()[0]
    pages = con.execute("PRAGMA page_count").fetchone()[0]
    current_max = con.execute("PRAGMA max_page_count").fetchone()[0]
    limit = min(current_max, pages + growth // page_size)
    if con.execute(f"PRAGMA max_page_count={limit}").fetchone()[0] > limit:
        raise store.StorageBudgetError("insufficient_disk_space", "page_limit_not_applied")


_CODEX_SQLITE_NAME_RE = re.compile(r"^(?:thread_history_\d+\.sqlite|state_\d+\.sqlite|codex\.db)$", re.I)


def is_codex_sqlite_name(name: str) -> bool:
    return bool(isinstance(name, str) and _CODEX_SQLITE_NAME_RE.match(name))


def _same_project_copy(con, row, target):
    """必须同源、同键、同一正文。后续追加只接受从完整发言标题开始的新段落。"""
    if (row.get("revision") or target.get("revision") or row["kind"] != "项目"
            or row["project"] == target["project"]
            or store.make_path({**row, "project": target["project"]}) != target["path"]):
        return False
    pair = []
    for item in (row, target):
        found = con.execute("SELECT body FROM docs WHERE path=?", (item["path"],)).fetchone()
        if not found or store.fingerprint(found[0].encode("utf8")) != item["sha256"]:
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
        data = store.read_bytes(root / version["path"], cloud=True)
        if data.startswith(old) and store.fingerprint(data) == version["sha256"]:
            return True
    return False


def _index_records(con):
    return {p: (rowid, sign, name) for p, rowid, sign, name in
            con.execute("SELECT path,rowid,signature,owner FROM docs")}


def _update_database(con, cfg, root, issues, force, *, state, probe=False, prior=None, budget_checker=None):
    # 变动或新增的记录须完整核验。某条记录暂缺时保留上次已核验内容。
    source = store.owner(cfg)
    has_meta_table = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone()
    )
    if probe and not has_meta_table:
        return None
    if not probe:
        store._ensure_doc_meta_schema(con)
    elif not bool(
        {r[1] for r in con.execute('PRAGMA table_info("doc_meta")')} >= {"cwd_prefixes", "parent_key"}
    ):
        return None
    local_docs_lookup = store.load_local_docs(state)
    wm = store.load_watermarks(state)
    store._require_local_coverage(local_docs_lookup, wm)
    protected = store.pending_paths(state).union(wm["dirty_doc_ids"])
    if wm["index_gen"] < wm["capture_gen"] and not wm["dirty_doc_ids"]:
        protected.update(local_docs_lookup)
    previous_db, known = prior if prior is not None else (con, _index_records(con))
    generations = {}
    document_counts = {}
    document_bytes = {}
    names = set(store._sources(cfg))
    old_sources = {name for _, _, name in known.values()}
    # 已核验但尚无正文的设备不会出现在 docs 中，显式重建也不签发回执。
    confirmed, confirmed_counts, confirmed_bytes, was_current = store._last_index_progress(state)
    old_sources.update(confirmed)
    if source not in names and os.path.lexists(core.win_fs_path(store._checkpoint(state, cfg))):
        old_sources.add(source)
    if old_sources - names:
        issues.append("unavailable_manifest")
        if force:
            return {}, {}, {}
    have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
    readback = {}
    for name in sorted(names, key=lambda key: (key != source, key)):
        try:
            ledger = store.load_ledger(cfg, name, required=True)
        except (ValueError, TypeError, KeyError, OSError, RecursionError):
            issues.append("invalid_manifest")
            continue
        if name == source:
            readback = ledger["readback"]
            if readback.keys() - names and "unavailable_manifest" not in issues:
                issues.append("unavailable_manifest")
                if force:
                    return {}, {}, {}
            if not store._can_publish(state, cfg, ledger, issues, readonly=True, prior=previous_db):
                continue
        docs = ledger["docs"]
        if len(docs) < confirmed_counts.get(name, 0):
            # 清单只增不删。正式库丢失或损坏时，仍能识别退回非空子集的清单。
            issues.append("remote_manifest_regressed" if name != source else "owner_manifest_regressed")
            continue
        if not docs:
            # 即使旧库不可读，先前的非空代次仍可证实该来源不应退回空清单。
            empty = store._generation(ledger)
            if confirmed.get(name, empty) != empty or readback.get(name, empty) != empty:
                issues.append("remote_manifest_regressed" if name != source else "owner_manifest_regressed")
                continue
        previous = {p for p, (_, _, s) in known.items() if s == name}
        if name == source:
            previous -= protected
        complete = previous.issubset(docs)
        if not complete:
            issues.append("partial_manifest")
        revisions = {}
        if previous and name != source and not probe:
            for item in docs.values():
                if item.get("revision"):
                    rel = store.make_path({**item, "revision": False})
                    revisions.setdefault(rel, []).append(item)

        def prefetch(pair):
            rel, row = pair
            try:
                p = root / rel
                st = store.regular(p, cloud=True)
                signature = sanitize.digest(json.dumps(row, sort_keys=True), st.st_size, st.st_mtime_ns,
                                   st.st_ctime_ns, st.st_ino, st.st_dev)
                old = known.get(rel)
                raw = None
                if (not probe and st.st_size <= 1024 * 1024 and
                        (not old or force or old[1] != signature)):
                    raw = store.read_bytes(p, limit=1024 * 1024, cloud=True)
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
                        path = store.make_path({**row, "revision": False}) if row.get("revision") else rel
                        longest[path] = max(longest.get(path, 0), size)
                        old = known.get(rel)
                        keep_local = name == source and rel in protected
                        if old and not force and old[1] == signature and not keep_local:
                            continue
                        if probe:
                            return None
                        if raw is None:
                            raw = store.read_bytes(root / rel, cloud=True)
                        if len(raw) != size or store.fingerprint(raw) != row["sha256"]:
                            raise ValueError("unverified_cloud_document")
                        if keep_local:
                            rec = local_docs_lookup.get(rel)
                            if rec is None:
                                raise ValueError("missing_local_archive_doc")
                            if rec["sha256"] != row["sha256"]:
                                body = store._local_body(state, rel, rec)
                                store._upsert_doc_into_conn(con, rel, rec, body, have_fts=have_fts)
                                continue
                        if (old and name != source and old[1] != signature
                                and not _remote_body_preserved(previous_db, old[0], raw, root, revisions.get(rel, ()))):
                            issues.append("remote_manifest_regressed")
                            complete = False
                            continue
                        body = raw.decode("utf8")
                        rev_int = int(bool(row.get("revision")))
                        loc_prefixes = (local_docs_lookup.get(rel) or {}).get("cwd_prefixes") or ()
                        meta_row = store._extract_doc_meta_row(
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
                            con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?,?)", meta_row)
                        else:
                            body_changed = prev_row is None or prev_row[6] != body
                            con.execute(
                                "UPDATE docs SET project=?,device=?,client=?,stamp=?,revision=?,signature=?,owner=?,body=? WHERE rowid=?",
                                (row["project"], row["device"], row["client"], row["stamp"], rev_int, signature, name, body, old_rowid),
                            )
                            con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?,?)", meta_row)
                            if have_fts and body_changed:
                                con.execute("DELETE FROM words WHERE rowid=?", (old_rowid,))
                                con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (old_rowid, body))
                    else:
                        cursor = con.execute(
                            "INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)",
                            (rel, row["project"], row["device"], row["client"], row["stamp"], rev_int, signature, name, body),
                        )
                        con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?,?)", meta_row)
                        if have_fts:
                            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (cursor.lastrowid, body))
        if complete:
            byte_floor = sum(longest.values())
            if name != source and byte_floor < confirmed_bytes.get(name, 0):
                issues.append("remote_manifest_regressed")
                continue
            if not probe or not was_current:
                if _index_reclassifications(con, docs, owner_name=name, probe=probe):
                    return None
            generations[name] = store._generation(ledger)
            document_counts[name] = len(docs)
            document_bytes[name] = byte_floor
    if probe:
        missing_one = con.execute(
            "SELECT 1 FROM docs d LEFT JOIN doc_meta m ON d.path=m.path WHERE m.parent_key IS NULL LIMIT 1"
        ).fetchone()
        if missing_one is not None:
            return None
    else:
        last_path = ""
        while True:
            rows_batch = con.execute(
                "SELECT d.path, d.project, d.device, d.client, d.stamp, d.revision, d.rowid "
                "FROM docs d LEFT JOIN doc_meta m ON d.path=m.path "
                "WHERE m.parent_key IS NULL AND d.path > ? ORDER BY d.path LIMIT 64",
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
                    "INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?,?)",
                    store._extract_doc_meta_row(*mrow[:5], is_hist_rev, body, cwd_prefixes=loc_prefixes),
                )
                last_path = mrow[0]
    return generations, document_counts, document_bytes


def publish_readback(state, cfg, ack, issues):
    """仅在完整索引及其代次均已提交后，确认本机读到的其他设备清单。"""
    src = store.owner(cfg)
    ledger = store.load_ledger(cfg, src)
    if ledger["readback"] != ack and store._can_publish(state, cfg, ledger, issues):
        _publish(state, cfg, {**ledger, "readback": ack}, ledger)


def _clear_verified_slot_dir(slot: Path, verified: store._VerifiedSlot, error_code: str, *, remove_dir: bool) -> None:
    fs_slot = core.win_fs_path(slot)
    store._require_slot_member(slot, verified, "owner.json", error_code)
    if {path.name for path in fs_slot.iterdir()} != verified.members.keys():
        raise ValueError(error_code)
    for name in sorted(verified.members, key=lambda s: (s == "owner.json", s)):
        if name == "owner.json" and not remove_dir:
            continue
        store._require_slot_member(slot, verified, name, error_code)
        (fs_slot / name).unlink()
    if remove_dir:
        if not os.path.samestat(verified.directory, fs_slot.lstat()):
            raise ValueError(error_code)
        fs_slot.rmdir()


def _recover_or_prepare_staging(state: Path, cfg: dict | None, *, prepare: bool) -> Path:
    exp_lib = str((cfg or {}).get("library") or "")
    slot, verified = store._validate_managed_slot_dir(
        state,
        store._STAGING_DIR_NAME,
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
            "state_id": store._state_owner_digest(state),
            "library": exp_lib,
            "operation_id": secrets.token_hex(8),
            "created_at": store.now(),
        }
        store.save(slot / "owner.json", owner_payload, state=state)
    return slot


def _quarantine_corrupt_index(state: Path, cfg: dict | None, index: Path) -> Path:
    exp_lib = str((cfg or {}).get("library") or "")
    slot, verified = store._validate_managed_slot_dir(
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
        verified = store._VerifiedSlot(fs_slot.lstat(), {})
    store._require_slot_member(slot, verified, "owner.json", "unsafe_quarantine")
    owner_payload = {
        "schema": 1,
        "purpose": "cae-history-quarantine",
        "state_id": store._state_owner_digest(state),
        "library": exp_lib,
        "quarantined_at": store.now(),
    }
    store.save(slot / "owner.json", owner_payload, state=state)
    q_target = slot / "index.sqlite3"
    fs_q = core.win_fs_path(q_target)
    store.regular(index)
    store._require_slot_member(slot, verified, "index.sqlite3", "unsafe_quarantine")
    os.replace(core.win_fs_path(index), fs_q)
    return q_target


def _index_identity(index: Path) -> list[int]:
    st = store.regular(index)
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def _require_index_identity(index: Path, expected: list[int] | None) -> None:
    actual = _index_identity(index) if os.path.lexists(core.win_fs_path(index)) else None
    if actual != expected:
        raise sqlite3.DatabaseError("index_changed_during_update")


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
    safe_state = sanitize.safe_path(state)
    if not os.path.lexists(core.win_fs_path(safe_state)):
        return
    core.clean_sqlite_snapshot_workspace(safe_state / ".ext-sqlite-snap")

    index = store.index_db_path(safe_state)
    fs_index = core.win_fs_path(index)
    pub_intent = sanitize.safe_path(safe_state / store._PUBLISH_INTENT_NAME)
    fs_intent = core.win_fs_path(pub_intent)
    exp_lib = str((cfg or {}).get("library") or "")
    store._heal_index_hardlink_partners(safe_state, expected_library=exp_lib, clean_orphan_init=True)

    try:
        store._reject_if_wal_state(index)
    except sqlite3.DatabaseError:
        if strict_staging:
            raise
        if issues is not None and "index_unreadable" not in issues:
            issues.append("index_unreadable")
        return

    if os.path.lexists(fs_intent):
        store.regular(pub_intent)
        intent_meta = store.read_json(pub_intent, max_bytes=16384)
        rec_lib = str(intent_meta.get("library") or "")
        if (
            intent_meta.get("schema") != 1
            or intent_meta.get("purpose") != "cae-history-index-publish"
            or intent_meta.get("state_id") != store._state_owner_digest(safe_state)
            or rec_lib != exp_lib
            or intent_meta.get("phase") != "quarantining"
            or store._has_index_sidecar(index)
        ):
            raise ValueError("index_unreadable")
        old_file = intent_meta.get("old_file")
        if not os.path.lexists(fs_index) or _index_identity(index) != old_file:
            q_slot, q_exists = store._validate_managed_slot_dir(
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
                store._replace_with_bounded_retry(q_db, index)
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
        jst = store.regular(index.with_name(index.name + "-journal"))
        store.check_storage_budget(
            safe_state,
            cfg,
            side=side,
            required_bytes=jst.st_size + 4 * 1024 * 1024,
            is_rebuild=False,
            scheduled=scheduled,
        )
        with store._exclusive_index_lock(index):
            journal = index.with_name(index.name + "-journal")
            if not os.path.samestat(jst, store.regular(journal)):
                raise sqlite3.DatabaseError("index_journal_changed")
            con = store._open_index_writer(index)
            try:
                # SQLite 首次读取时先完成热日志回滚。未刷出脏页的中断可能仍留下冷日志。
                if con.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                    raise sqlite3.DatabaseError("recovered_index_corrupt")
                if os.path.lexists(fs_journal):
                    # 只让 SQLite 在排他事务内复用并收尾同一日志，不按日志头判断或手动删除。
                    con.execute("BEGIN EXCLUSIVE")
                    if not os.path.samestat(jst, store.regular(journal)):
                        raise sqlite3.DatabaseError("index_journal_changed")
                    version, = con.execute("PRAGMA user_version").fetchone()
                    con.execute(f"PRAGMA user_version={version}")
                    con.execute("ROLLBACK")
            finally:
                con.close()
        if os.path.lexists(fs_journal):
            raise sqlite3.DatabaseError("hot_journal_not_cleared")


def _estimate_local_archive_bytes(state: Path, doc_ids) -> int:
    archive_root = sanitize.safe_path(state / "archive")
    total = 0
    for did in doc_ids:
        with contextlib.suppress(OSError, ValueError):
            p = sanitize.safe_path(archive_root / did)
            if p.is_relative_to(archive_root):
                total += store.regular(p).st_size
    return total


def _estimate_cloud_payload_bytes(
    cfg: dict,
    root: Path,
    *,
    state: Path | None = None,
    existing_conn: sqlite3.Connection | None = None,
) -> int:
    """流式统计云盘及待合并本机归档涉及的 Markdown 字节规模，不把全文加载至内存。"""
    known_sigs: dict[str, str] = {}
    if existing_conn is not None:
        known_sigs = {
            p: sig for p, sig in existing_conn.execute("SELECT path, signature FROM docs")
        }
    total_bytes = 0
    cloud_sizes: dict[str, int] = {}
    for name in store._sources(cfg):
        try:
            ledger = store.load_ledger(cfg, name)
        except (ValueError, TypeError, KeyError, OSError, RecursionError):
            continue
        for rel, row in ledger["docs"].items():
            try:
                st = store.regular(root / rel, cloud=True)
            except (OSError, ValueError):
                continue
            cloud_sizes[rel] = max(cloud_sizes.get(rel, 0), st.st_size)
            if existing_conn is not None:
                sig = sanitize.digest(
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
    if state is not None:
        with contextlib.suppress(OSError, ValueError):
            local_map = store.load_local_docs(state)
            archive_root = sanitize.safe_path(state / "archive")
            if existing_conn is None:
                for did in local_map:
                    with contextlib.suppress(OSError, ValueError):
                        p = sanitize.safe_path(archive_root / did)
                        if p.is_relative_to(archive_root):
                            lsz = store.regular(p).st_size
                            if did not in cloud_sizes:
                                total_bytes += lsz
                            elif lsz > cloud_sizes[did]:
                                total_bytes += lsz - cloud_sizes[did]
            else:
                wm = store.load_watermarks(state)
                dirty_ids = wm["dirty_doc_ids"] or (
                    list(local_map) if wm["index_gen"] < wm["capture_gen"] else []
                )
                for did in dirty_ids:
                    with contextlib.suppress(OSError, ValueError):
                        p = sanitize.safe_path(archive_root / did)
                        if p.is_relative_to(archive_root):
                            total_bytes += store.regular(p).st_size
                        if did in known_sigs:
                            old = existing_conn.execute(
                                "SELECT LENGTH(CAST(body AS BLOB)) FROM docs WHERE path=?", (did,)
                            ).fetchone()
                            if old:
                                total_bytes += int(old[0] or 0)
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


def ensure_state_layout(state: Path) -> None:
    """确保本机状态目录五项核心受审结构（`pending/`、`archive/`、`excluded_seen.json`、`watermarks.json`、`index/history.db`）就绪。"""
    safe_state = sanitize.safe_path(state)
    for sub in ("pending", "archive", "state", "index"):
        dpath = sanitize.safe_path(safe_state / sub)
        core.win_fs_path(dpath).mkdir(mode=0o700, parents=True, exist_ok=True)
    wm_path = sanitize.safe_path(safe_state / store._WATERMARKS_REL)
    if not os.path.lexists(core.win_fs_path(wm_path)):
        store.save_watermarks(safe_state, 0, 0, [])
    excl_path = sanitize.safe_path(safe_state / store._EXCLUDED_SEEN_REL)
    if not os.path.lexists(core.win_fs_path(excl_path)):
        lock_file = sanitize.safe_path(safe_state / "state" / "excluded_seen.lock")
        with core.advisory_file_lock(lock_file, dir_mode=0o700):
            if not os.path.lexists(core.win_fs_path(excl_path)):
                core.atomic_write_json(excl_path, {"schema": 1, "entries": {}}, reject_hardlink=True, dir_mode=0o700)
    store.ensure_local_index_db(safe_state)


def _publish_staged_index(new_db, index, staged, original, verified):
    def verify():
        _require_index_identity(index, original)
        _require_index_identity(new_db, staged)
        store._require_slot_member(new_db.parent, verified, "index.sqlite3", "unsafe_staging")
        if store._has_index_sidecar(new_db) or store._has_index_sidecar(index):
            raise sqlite3.DatabaseError("index_sidecar_remaining")

    if original is None:
        verify()
        store._publish_new_index(new_db, index)
        return
    with store._exclusive_index_lock(index):
        verify()
        if os.name != "nt":
            store._replace_with_bounded_retry(new_db, index, verify=verify)
            return
    # Windows 必须先关闭正式库锁句柄。仍持有 history.lock，每次重试前均复核两个文件。
    store._replace_with_bounded_retry(new_db, index, verify=verify)


def _finish_local_replay(state: Path, wm: dict) -> None:
    if store.load_watermarks(state) != wm:
        raise ValueError("watermarks_changed")
    store.save_watermarks(state, wm["capture_gen"], wm["capture_gen"], [])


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
    index = store.index_db_path(state)
    fs_index = core.win_fs_path(index)
    cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
    online = store.check_destination(cfg) if cloud_configured else False
    if cloud_configured and not online:
        # 即使云盘离线，先排空本机已采集的 dirty_doc_ids，再按离线状态报告云端未同步
        store.drain_dirty_index_docs(state, cfg)
        raise OSError("offline")
    def check_space(size: int, *, rebuild: bool) -> None:
        store.check_storage_budget(
            state, cfg, side=side, required_bytes=size, is_rebuild=rebuild,
            scheduled=scheduled, warnings_out=warnings_out,
        )

    if not cloud_configured:
        recover_index_state(state, cfg, issues, side=side, scheduled=scheduled, strict_staging=True)
        local_map = store.load_local_docs(state)
        wm = store.load_watermarks(state)
        if wm["dirty_doc_ids"]:
            cleaned_dirty, _, dirty_removed = store._reconcile_dirty_docs(
                state, local_map, wm["dirty_doc_ids"], persist=True
            )
            if dirty_removed:
                eff_cap = wm["index_gen"] if (not cleaned_dirty and not local_map) else wm["capture_gen"]
                wm = store.save_watermarks(state, eff_cap, wm["index_gen"], cleaned_dirty)
        store._require_local_coverage(local_map, wm)
        all_ids = list(local_map)
        local_bytes = _estimate_local_archive_bytes(state, all_ids)
        original = _index_identity(index) if os.path.lexists(fs_index) else None
        existing_size = original[2] if original is not None else 0
        if force or original is None:
            reb_budget = max((5 * existing_size + 1) // 2, _growth_budget_bytes(local_bytes))
            check_space(reb_budget, rebuild=True)
            staging_dir = _recover_or_prepare_staging(state, cfg, prepare=True)
            new_db = staging_dir / "index.sqlite3"
            core.write_new_bytes(new_db, b"", dir_mode=0o700)
            created = store.regular(new_db)
            con = sqlite3.connect(new_db.as_uri() + "?mode=rw", uri=True)
            try:
                con.execute("PRAGMA trusted_schema=OFF")
                con.execute("PRAGMA journal_mode=DELETE")
                con.execute("PRAGMA synchronous=FULL")
                con.execute("PRAGMA temp_store=MEMORY")
                _cap_page_growth(con, reb_budget)
                store._new_database(con)
                have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
                for did, rec in local_map.items():
                    store._upsert_doc_into_conn(con, did, rec, store._local_body(state, did, rec), have_fts=have_fts)
                count = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
                check_space(_INDEX_CONTROL_BYTES, rebuild=True)
                con.commit()
                if con.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                    raise sqlite3.DatabaseError("staged_index_corrupt")
                staged = _index_identity(new_db)
            finally:
                con.close()
            check_space(_INDEX_CONTROL_BYTES, rebuild=True)
            _, verified = store._validate_managed_slot_dir(
                state, store._STAGING_DIR_NAME, _STAGING_ALLOWED_MEMBERS, "cae-history-reindex",
                "unsafe_staging", expected_library=str(cfg.get("library") or ""),
            )
            if verified is None or not os.path.samestat(created, store.regular(new_db)):
                raise ValueError("unsafe_staging")
            _publish_staged_index(new_db, index, staged, original, verified)
            del verified.members["index.sqlite3"]
            _clear_verified_slot_dir(staging_dir, verified, "unsafe_staging", remove_dir=True)
        else:
            growth = _growth_budget_bytes(local_bytes)
            check_space(growth + (5 * existing_size + 3) // 4, rebuild=False)
            batch = store._load_records_for_doc_ids(state, all_ids)
            store.upsert_index_single_or_batch(state, batch)
            with contextlib.closing(store._open_readonly(index)) as ro_db:
                count = ro_db.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        _finish_local_replay(state, wm)
        return count, {}, {}, {}

    recover_index_state(state, cfg, issues, side=side, scheduled=scheduled, strict_staging=True)
    root = sanitize.safe_path(Path(cfg["dest"]) / store.LIBRARY)
    original = _index_identity(index) if os.path.lexists(fs_index) else None

    wm_before = store.load_watermarks(state)
    has_dirty_local = bool(wm_before["dirty_doc_ids"]) or wm_before["index_gen"] < wm_before["capture_gen"]

    can_incremental = False
    existing_size = original[2] if original is not None else 0
    delta_bytes = 0
    if original is not None and not force:
        before = store._open_readonly(index)
        try:
            _require_index_identity(index, original)
            if before.execute("PRAGMA user_version").fetchone()[0] == store._INDEX_SCHEMA:
                can_incremental = True
                if not has_dirty_local and before.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone():
                    local_issues: list[str] = []
                    progress = _update_database(before, cfg, root, local_issues, False, state=state, probe=True)
                    if progress is not None:
                        doc_cnt = before.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
                        issues.extend(local_issues)
                        return doc_cnt, *progress
                delta_bytes = _estimate_cloud_payload_bytes(cfg, root, state=state, existing_conn=before)
        finally:
            before.close()

    if can_incremental and not force:
        growth = _growth_budget_bytes(delta_bytes)
        check_space(growth + (5 * existing_size + 3) // 4, rebuild=False)
        tx_issues: list[str] = []
        with store._exclusive_index_lock(index):
            _require_index_identity(index, original)
            con = store._open_index_writer(index)
            try:
                _cap_page_growth(con, growth)
                con.execute("BEGIN IMMEDIATE")
                store._ensure_doc_meta_schema(con)
                have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
                if has_dirty_local:
                    ids = wm_before["dirty_doc_ids"] or list(store.load_local_docs(state))
                    for did, rec, body in store._load_records_for_doc_ids(state, ids):
                        store._upsert_doc_into_conn(con, did, rec, body, have_fts=have_fts)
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
                if tx_issues:
                    con.execute("ROLLBACK")
                    generations, document_counts, document_bytes = {}, {}, {}
                else:
                    check_space(_INDEX_CONTROL_BYTES, rebuild=False)
                    con.execute("COMMIT")
                count = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
            except BaseException:
                if con.in_transaction:
                    with contextlib.suppress(sqlite3.Error):
                        con.execute("ROLLBACK")
                raise
            finally:
                con.close()
        issues.extend(tx_issues)
        if not tx_issues:
            _finish_local_replay(state, wm_before)
        return count, generations, document_counts, document_bytes

    cloud_bytes = _estimate_cloud_payload_bytes(cfg, root, state=state, existing_conn=None)
    reb_budget = max((5 * existing_size + 1) // 2, _growth_budget_bytes(cloud_bytes))
    check_space(reb_budget, rebuild=True)

    staging_dir = _recover_or_prepare_staging(state, cfg, prepare=True)
    new_db = staging_dir / "index.sqlite3"
    core.write_new_bytes(new_db, b"", dir_mode=0o700)
    created = store.regular(new_db)
    con = sqlite3.connect(new_db.as_uri() + "?mode=rw", uri=True)
    before = prior = None
    preserve = False
    reb_issues: list[str] = []
    try:
        _require_index_identity(index, original)
        if original is not None:
            try:
                before = store._open_readonly(index)
                preserve = before.execute("PRAGMA user_version").fetchone()[0] != store._INDEX_SCHEMA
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
        store._new_database(con)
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
            local_map = store.load_local_docs(state)
            existing_paths = {r[0] for r in con.execute("SELECT path FROM docs")}
            for did, rec in local_map.items():
                body = store._local_body(state, did, rec)
                if did not in existing_paths:
                    store._upsert_doc_into_conn(con, did, rec, body, have_fts=have_fts)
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
    if not os.path.samestat(created, store.regular(new_db)):
        raise ValueError("unsafe_staging")
    _, verified = store._validate_managed_slot_dir(state, store._STAGING_DIR_NAME, _STAGING_ALLOWED_MEMBERS, "cae-history-reindex",
                                            "unsafe_staging", expected_library=cfg["library"])
    if (verified is None or "index.sqlite3" not in verified.members
            or not os.path.samestat(created, verified.members["index.sqlite3"])):
        raise ValueError("unsafe_staging")
    if store._has_index_sidecar(new_db) or store._has_index_sidecar(index):
        raise sqlite3.DatabaseError("index_sidecar_remaining")
    if reb_issues:
        _clear_verified_slot_dir(staging_dir, verified, "unsafe_staging", remove_dir=True)
        issues.extend(reb_issues)
        return count, {}, {}, {}

    pub_intent = sanitize.safe_path(state / store._PUBLISH_INTENT_NAME)
    quarantined_path: Path | None = None
    if original is not None and preserve:
        with store._exclusive_index_lock(index):
            _require_index_identity(index, original)
            if store._has_index_sidecar(index):
                raise sqlite3.DatabaseError("target_sidecar_present")
        store.save(
            pub_intent,
            {
                "schema": 1,
                "purpose": "cae-history-index-publish",
                "state_id": store._state_owner_digest(state),
                "library": str((cfg or {}).get("library") or ""),
                "phase": "quarantining",
                "at": store.now(),
                "old_file": original,
            },
        )
        _require_index_identity(index, original)
        quarantined_path = _quarantine_corrupt_index(state, cfg, index)
    try:
        target_id = None if quarantined_path is not None else original
        _publish_staged_index(new_db, index, staged, target_id, verified)
    except OSError:
        if quarantined_path is not None and not os.path.lexists(fs_index) and os.path.lexists(core.win_fs_path(quarantined_path)):
            with contextlib.suppress(OSError):
                store._replace_with_bounded_retry(quarantined_path, index)
        if os.path.lexists(fs_index) and os.path.lexists(core.win_fs_path(pub_intent)):
            with contextlib.suppress(OSError):
                core.win_fs_path(pub_intent).unlink()
        raise
    if os.path.lexists(core.win_fs_path(pub_intent)):
        core.win_fs_path(pub_intent).unlink()
    del verified.members["index.sqlite3"]
    _clear_verified_slot_dir(staging_dir, verified, "unsafe_staging", remove_dir=True)
    _finish_local_replay(state, wm_before)
    return count, generations, document_counts, document_bytes


def validate_search_args(args) -> None:
    query_str = getattr(args, "query", None)
    limit = getattr(args, "limit", 20)
    if (
        not isinstance(query_str, str)
        or not query_str.strip()
        or "\x00" in query_str
        or type(limit) is not int
        or not (1 <= limit <= 500)
    ):
        raise ValueError("invalid_query")
    since_val = getattr(args, "since", "") or ""
    until_val = getattr(args, "until", "") or ""
    for value in (since_val, until_val):
        if value:
            if not isinstance(value, str):
                raise ValueError("invalid_dates")
            try:
                if dt.date.fromisoformat(value).isoformat() != value:
                    raise ValueError("invalid_dates")
            except ValueError as exc:
                raise ValueError("invalid_dates") from exc
    if since_val and until_val and until_val < since_val:
        raise ValueError("invalid_dates")


def search(state, args):
    validate_search_args(args)
    index = store.resolve_readonly_index_path(state)
    fs_index = core.win_fs_path(index)
    if not os.path.lexists(fs_index):
        if store._has_index_sidecar(index):
            raise sqlite3.DatabaseError("orphan_index_sidecar")
        return []
    conn = store._open_readonly(index)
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
            values.extend([args.project, args.project + "-" + sanitize.digest("alias", args.project)])
        if args.device:
            clauses.append("(device=? OR (substr(device,1,length(device)-17)=? AND substr(device,-17,1)='-' "
                           "AND substr(device,-16) NOT GLOB '*[^0-9a-f]*'))")
            values.extend([args.device, args.device])
        if args.client:
            clauses.append("client=?")
            values.append(store._CLIENT_ALIASES.get(args.client, args.client))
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


_LONG_BLOB_RE = re.compile(r"(?:[A-Za-z0-9+/=_-]{128,}|[0-9a-fA-F]{128,})")


_MONTH_SEGMENT_RE = re.compile(r"^(?:\d{4}-(?:0[1-9]|1[0-2])|未知时间)$")


def _parse_cli_instant(raw: str, *, end_of_day: bool = False) -> dt.datetime:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        raise ValueError("invalid_dates")
    if sanitize._ISO_DATE_RE.fullmatch(text):
        try:
            day = dt.date.fromisoformat(text)
            base = dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc)
            return base + dt.timedelta(days=1) if end_of_day else base
        except (ValueError, OverflowError) as exc:
            raise ValueError("invalid_dates") from exc
    match = sanitize._ISO_TZ_DT_RE.fullmatch(text)
    if match:
        return sanitize._parse_iso_with_frac(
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


def _compute_since_snapshot_fp(conn: sqlite3.Connection) -> str:
    h = hashlib.sha256(b"since-snap-v3\0")
    docs_cols = {r[1] for r in conn.execute('PRAGMA table_info("docs")')}
    has_sig_col = "signature" in docs_cols
    has_meta = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone()
    )
    has_lkey_col = False
    has_cwd_col = False
    has_parent_col = False
    if has_meta:
        meta_cols = {r[1] for r in conn.execute('PRAGMA table_info("doc_meta")')}
        has_lkey_col = "logical_key" in meta_cols
        has_cwd_col = "cwd_prefixes" in meta_cols
        has_parent_col = "parent_key" in meta_cols
    if has_meta:
        sig_sel = "d.signature" if has_sig_col else "''"
        lkey_sel = ",m.logical_key" if has_lkey_col else ",NULL"
        cwd_sel = ",m.cwd_prefixes" if has_cwd_col else ",NULL"
        parent_sel = ",m.parent_key" if has_parent_col else ",NULL"
        sql = (
            f"SELECT d.rowid,d.path,d.project,d.device,d.client,d.revision,d.stamp,{sig_sel},d.body,"
            f"m.path IS NOT NULL,m.user_turns,m.is_subagent_no_user,m.turn_stamps{lkey_sel}{cwd_sel}{parent_sel} "
            "FROM docs d LEFT JOIN doc_meta m ON d.path=m.path"
        )
    else:
        sig_sel = "signature" if has_sig_col else "''"
        sql = (
            f"SELECT rowid,path,project,device,client,revision,stamp,{sig_sel},body,"
            "0,NULL,NULL,NULL,NULL,NULL,NULL FROM docs"
        )
    dt_min = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    staged_rows: list[tuple[tuple[int, dt.datetime, str, int], tuple]] = []
    for raw_row in conn.execute(sql):
        rowid, rel_path, _proj, _dev, _client, _rev, stamp, _sig, body, m_present, _m_ut, _m_sub, m_stamps = raw_row[:13]
        p_str = str(rel_path or "")
        body_s = str(body or "")
        doc_dt, _ = sanitize._parse_record_timestamp(str(stamp or ""))
        dts: list[dt.datetime] = [doc_dt] if doc_dt is not None else []
        if has_meta and m_present and m_stamps is not None:
            if not isinstance(m_stamps, str):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            try:
                parsed_st = json.loads(m_stamps)
            except (ValueError, RecursionError) as exc:
                raise sqlite3.DatabaseError("corrupt_index_meta") from exc
            if not isinstance(parsed_st, list):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            for it in parsed_st:
                if isinstance(it, list) and it and isinstance(it[0], str) and it[0]:
                    tdt, _ = sanitize._parse_record_timestamp(it[0])
                    if tdt is not None:
                        dts.append(tdt)
        else:
            for turn in sanitize._parse_session_turns(body_s, include_text=False):
                if turn["dt"] is not None:
                    dts.append(turn["dt"])
        max_dt = max(dts) if dts else None
        sort_key = (1 if max_dt is not None else 0, max_dt or dt_min, p_str, int(rowid or 0))
        staged_rows.append((sort_key, raw_row))
    staged_rows.sort(key=lambda pair: pair[0], reverse=True)

    for _, (
        rowid,
        rel_path,
        proj,
        dev,
        client,
        rev,
        stamp,
        sig,
        body,
        m_present,
        m_uturns,
        m_sub,
        m_stamps,
        m_lkey,
        m_cwd_raw,
        m_parent,
    ) in staged_rows:
        p_str = str(rel_path or "")
        sig_s = str(sig or "")
        body_s = str(body or "")
        first_line = body_s.replace("\r\n", "\n").replace("\r", "\n").partition("\n")[0]
        turns_body = body_s.split("\n\n", 2)[-1]
        bsha = hashlib.sha256(
            f"{first_line}\0{turns_body}".encode("utf-8", errors="surrogatepass")
        ).hexdigest()
        norm_lkey = ""
        if has_meta and has_lkey_col and m_present and m_lkey is not None:
            if not isinstance(m_lkey, str):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            try:
                parsed_lk = json.loads(m_lkey)
            except (ValueError, RecursionError) as exc:
                raise sqlite3.DatabaseError("corrupt_index_meta") from exc
            if not isinstance(parsed_lk, list):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            norm_lkey = json.dumps(parsed_lk, ensure_ascii=False, separators=(",", ":"))
        norm_pfxs = ""
        if has_meta and has_cwd_col and m_present and m_cwd_raw is not None:
            if not isinstance(m_cwd_raw, str):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            try:
                parsed_pfxs = json.loads(m_cwd_raw) if m_cwd_raw else []
            except (ValueError, RecursionError) as exc:
                raise sqlite3.DatabaseError("corrupt_index_meta") from exc
            if not isinstance(parsed_pfxs, list) or not all(isinstance(x, str) for x in parsed_pfxs):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            norm_pfxs = ",".join(sorted(set(parsed_pfxs)))
        h.update(
            (
                f"{rowid}\t{p_str}\t{proj}\t{dev}\t{client}\t{rev}\t{stamp}\t{sig_s}\t{bsha}\t"
                f"{int(bool(m_present))}\t{norm_lkey}\t{m_uturns}\t{m_sub}\t{m_stamps}\t{norm_pfxs}\t{m_parent}\n"
            ).encode("utf-8", errors="surrogatepass")
        )
    if has_meta:
        mcnt, mmax = conn.execute("SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM doc_meta").fetchone()
        h.update(f"meta:{mcnt}:{mmax}\n".encode("ascii"))
    return h.hexdigest()[:24]


def _encode_since_cursor(activity_dt: dt.datetime, latest_path: str, filter_fp: str, snap_fp: str) -> str:
    payload = json.dumps(
        {"v": 1, "t": activity_dt.isoformat(), "p": latest_path, "f": filter_fp, "s": snap_fp},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_since_cursor(raw_cursor: object) -> tuple[dt.datetime, str, str, str]:
    if not isinstance(raw_cursor, str) or not raw_cursor.strip():
        raise ValueError("invalid_cursor")
    token = raw_cursor.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", token):
        raise ValueError("invalid_cursor")
    pad = "=" * ((4 - len(token) % 4) % 4)
    try:
        decoded = base64.urlsafe_b64decode((token + pad).encode("ascii")).decode("utf-8")
        obj = json.loads(decoded)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("invalid_cursor") from exc
    if (
        not isinstance(obj, dict)
        or obj.get("v") != 1
        or not isinstance(obj.get("t"), str)
        or not isinstance(obj.get("p"), str)
        or not isinstance(obj.get("f"), str)
        or not isinstance(obj.get("s"), str)
        or not _is_valid_archive_rel_path(obj["p"])
        or not store._HEX.fullmatch(obj["f"])
        or not store._HEX.fullmatch(obj["s"])
    ):
        raise ValueError("invalid_cursor")
    dt_val, _ = sanitize._parse_record_timestamp(obj["t"])
    if dt_val is None:
        raise ValueError("invalid_cursor")
    return dt_val, obj["p"], obj["f"], obj["s"]


def validate_since_args(args) -> tuple[dt.datetime, dt.datetime | None]:
    after_dt, until_dt = parse_since_window(getattr(args, "after", None), getattr(args, "until", None))
    limit = getattr(args, "limit", 30)
    if type(limit) is not int or not (1 <= limit <= SINCE_MAX_LIMIT):
        raise ValueError("invalid_limit")
    client = getattr(args, "client", None)
    if client is not None:
        if not isinstance(client, str) or not client.strip():
            raise ValueError("invalid_client")
        norm_client = store._CLIENT_ALIASES.get(client, client)
        if norm_client not in store._CHAT_CLIENTS:
            raise ValueError("invalid_client")
    project_arg = getattr(args, "project", None)
    if project_arg is not None:
        if not isinstance(project_arg, str) or not project_arg.strip():
            raise ValueError("invalid_project")
    cwd = getattr(args, "cwd", None)
    if cwd is not None:
        if not isinstance(cwd, str) or not cwd.strip() or re.fullmatch("[a-zA-Z]:", cwd.strip()):
            raise ValueError("invalid_cwd")
        sanitize._cross_side_path_parts(cwd)
    cursor_raw = getattr(args, "cursor", None)
    if cursor_raw is not None:
        _decode_since_cursor(cursor_raw)
    return after_dt, until_dt


def _resolve_cwd_project_with_depth(cwd_raw: str, projects: dict[str, str]) -> tuple[str, str, bool] | None:
    if re.fullmatch("[a-zA-Z]:", cwd_raw.strip()):
        raise ValueError("invalid_cwd")
    target_kind, target_parts = sanitize._cross_side_path_parts(cwd_raw)
    best_depth = -1
    best_aliases: set[str] = set()
    for root_raw, alias in projects.items():
        if (not isinstance(root_raw, str) or re.fullmatch("[a-zA-Z]:", root_raw.strip())
                or not isinstance(alias, str) or not alias):
            continue
        try:
            cand_kind, cand_parts = sanitize._cross_side_path_parts(root_raw)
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
    return chosen, chosen + "-" + sanitize.digest("alias", chosen), len(target_parts) > best_depth


def _resolve_cwd_project(cwd_raw: str, projects: dict[str, str]) -> tuple[str, str] | None:
    matched = _resolve_cwd_project_with_depth(cwd_raw, projects)
    return (matched[0], matched[1]) if matched is not None else None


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
            or sanitize._is_win_reserved_segment(seg)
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
        sanitize.label(device)
        sanitize.label(client)
    except ValueError:
        return False
    parts = rel_path.split("/")
    if parts[0] == "独立对话":
        return proj_id == "unassigned" and parts[1] == device and parts[3] == client
    try:
        sanitize.label(proj_id)
    except ValueError:
        return False
    return parts[1] == proj_id and parts[2] == device and parts[4] == client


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
    path_key = store._path_session_key(rel_path)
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
            tdt, _ = sanitize._parse_record_timestamp(item[0])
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
    client_arg = store._CLIENT_ALIASES.get(client_arg, client_arg)
    include_revisions = bool(getattr(args, "include_revisions", False))
    with_user_turns = bool(getattr(args, "with_user_turns", False))

    project_candidates: list[str] = []
    resolved_project = ""
    unreg_cwd_token = ""
    unreg_case_id = ""
    if cwd_raw:
        matched = _resolve_cwd_project_with_depth(cwd_raw, cfg.get("projects") or {})
        if project_arg:
            if matched is not None and project_arg not in (matched[0], matched[1]):
                raise ValueError("project_cwd_conflict")
            if matched is not None:
                resolved_project = matched[1]
                project_candidates = [matched[1]]
                if matched[2]:
                    unreg_cwd_token = sanitize.cwd_prefix_token(cwd_raw)
            else:
                raise ValueError("project_cwd_conflict")
        elif matched is not None:
            resolved_project = matched[1]
            project_candidates = [matched[1]]
            if matched[2]:
                unreg_cwd_token = sanitize.cwd_prefix_token(cwd_raw)
        else:
            unreg_cwd_token = sanitize.cwd_prefix_token(cwd_raw)
            if isinstance(cfg.get("device"), str) and isinstance(cfg.get("side"), str):
                norm_cwd = Path(os.path.normpath(os.path.expanduser(cwd_raw)))
                unreg_case_id = "case-" + sanitize.digest(cfg["device"], cfg["side"], sanitize.lexical_path_key(norm_cwd))
    elif project_arg:
        resolved_project = project_arg
        project_candidates = [project_arg, project_arg + "-" + sanitize.digest("alias", project_arg)]

    filters_meta = {
        "project": resolved_project,
        "cwd": cwd_raw,
        "client": client_arg,
        "include_revisions": include_revisions,
        "with_user_turns": with_user_turns,
    }
    return project_candidates, unreg_cwd_token, unreg_case_id, filters_meta


def _user_turn_signatures(body):
    return Counter(
        (turn["dt"] or turn["raw_stamp"], store.fingerprint(turn["text"].encode("utf-8")))
        for turn in sanitize._parse_session_turns(body) if turn["role"] == "用户"
    )


class _ParentTurns:
    """按设备和客户端核对显式父链。父卷可能在检索时间窗或当前项目以外。"""

    def __init__(self, conn):
        self.conn = conn
        self.paths = None
        self.signatures = {}

    def body(self, path):
        row = self.conn.execute("SELECT body FROM docs WHERE path=?", (path,)).fetchone()
        if not row or not isinstance(row[0], str):
            raise sqlite3.DatabaseError("corrupt_index_body_refetch")
        return row[0]

    def inherited_only(self, path, client, device, parent):
        # 旧库没有父链列，按需核对卷首。找不到父卷时不能推定发言来自父会话。
        body = None
        if parent is None:
            body = self.body(path)
            parent = store._parent_key(body)
        if not parent or parent == store._path_session_key(path):
            return False
        if not isinstance(parent, str) or not store._HEX.fullmatch(parent):
            raise sqlite3.DatabaseError("corrupt_index_meta")
        if self.paths is None:
            self.paths = defaultdict(list)
            for p, c, d in self.conn.execute("SELECT path,client,device FROM docs WHERE revision=0"):
                if isinstance(p, str):
                    self.paths[c, d, store._path_session_key(p)].append(p)
        key = client, device, parent
        if key not in self.signatures:
            turns = Counter()
            for p in self.paths.get(key, ()):
                turns.update(_user_turn_signatures(self.body(p)))
            self.signatures[key] = turns
        if not self.signatures[key]:
            return False
        child = _user_turn_signatures(body if body is not None else self.body(path))
        return bool(child) and child <= self.signatures[key]


def _scan_since_sessions(
    conn: sqlite3.Connection,
    project_candidates: list[str],
    unreg_cwd_token: str,
    unreg_case_id: str,
    client_arg: str,
    include_revisions: bool,
    in_window,
    with_user_turns=False,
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
    parents = _ParentTurns(conn) if with_user_turns else None
    has_parent_col = False
    if has_meta:
        meta_cols = {r[1] for r in conn.execute('PRAGMA table_info("doc_meta")')}
        has_cwd_prefixes_col = "cwd_prefixes" in meta_cols
        has_parent_col = "parent_key" in meta_cols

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
        parent_sel = ",m.parent_key" if has_parent_col else ""
        sql = (
            "SELECT d.path,d.project,d.device,d.client,d.stamp,d.revision,"
            f"m.logical_key,m.user_turns,m.is_subagent_no_user,m.turn_stamps{cwd_sel}{parent_sel} "
            "FROM docs d LEFT JOIN doc_meta m ON d.path=m.path"
        )
    else:
        sql = "SELECT path,project,device,client,stamp,revision,body FROM docs"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)

    expected_meta_len = 10 + has_cwd_prefixes_col + has_parent_col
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
            try:
                parsed_pfxs = json.loads(m_cwd_prefixes_raw) if m_cwd_prefixes_raw else []
            except (ValueError, RecursionError) as exc:
                raise sqlite3.DatabaseError("corrupt_index_meta") from exc
            if not isinstance(parsed_pfxs, list) or not all(isinstance(x, str) for x in parsed_pfxs):
                raise sqlite3.DatabaseError("corrupt_index_meta")
            row_cwd_prefixes = parsed_pfxs

        if unreg_cwd_token:
            if unreg_cwd_token not in row_cwd_prefixes and not (unreg_case_id and proj_id == unreg_case_id):
                continue

        if not include_revisions and revision:
            filtered_stats["revisions_skipped"] += 1
            continue
        if not client_arg and client not in store._CHAT_CLIENTS:
            filtered_stats["non_chat_skipped"] += 1
            continue

        doc_dt, doc_assumed = sanitize._parse_record_timestamp(stamp)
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
            parsed_turns = sanitize._parse_session_turns(body_text, include_text=False)
            turns_meta = [
                (t["dt"], t["role"] == "用户", bool(t["assumed_utc"]))
                for t in parsed_turns
            ]
            vol_user_count = sum(1 for _, is_u, _ in turns_meta if is_u)
            first_line = body_text.replace("\r\n", "\n").replace("\r", "\n").partition("\n")[0]
            is_subagent_no_user = "子代理会话" in first_line and vol_user_count == 0
            lkey = store._logical_session_key(rel_path, proj_id, device, client, revision, first_line)

        if parents and vol_user_count:
            parent = row[-1] if has_parent_col else None
            if not has_meta or m_lkey is None:
                parent = store._parent_key(body_text)
            if parent != "" and parents.inherited_only(rel_path, client, device, parent):
                filtered_stats["subagent_without_user_turns"] += 1
                continue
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
        user_stamps = [
            tdt if tdt is not None else doc_dt
            for tdt, is_user, _ in turns_meta
            if is_user
        ]
        vol_entry = (
            0 if vol_first is None else 1,
            vol_first if vol_first is not None else dt.datetime.min.replace(tzinfo=dt.timezone.utc),
            rel_path,
            doc_dt,
            vol_user_count,
            in_win_user_count > 0,
            user_stamps,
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
    """第二遍仅对选中的逻辑会话中含窗口内用户发言的分卷按路径回读正文，按真实时间戳归并排序后执行预算摘录。"""
    dt_min = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    all_user_slots: list[tuple[int, dt.datetime, int, int]] = []
    for vol_ord, vol in enumerate(agg["volumes"]):
        user_stamps = vol[6]
        for u_ord, u_dt in enumerate(user_stamps):
            all_user_slots.append((0 if u_dt is None else 1, u_dt or dt_min, vol_ord, u_ord))
    all_user_slots.sort()
    global_idx_map = {
        (vol_ord, u_ord): rank
        for rank, (_, _, vol_ord, u_ord) in enumerate(all_user_slots, start=1)
    }

    raw_in_win: list[tuple[tuple[int, dt.datetime, int, int], dict]] = []
    for vol_ord, (_, _, vpath, vdoc_dt, _vol_user_count, vol_has_in_win_users, _) in enumerate(agg["volumes"]):
        if not vol_has_in_win_users:
            continue
        fetched = conn.execute("SELECT body FROM docs WHERE path=?", (vpath,)).fetchone()
        if not fetched or not isinstance(fetched[0], str):
            raise sqlite3.DatabaseError("corrupt_index_body_refetch")
        vturns = [t for t in sanitize._parse_session_turns(fetched[0], include_text=True) if t["role"] == "用户"]
        for u_ord, turn in enumerate(vturns):
            tdt = turn["dt"]
            eff_dt = tdt if tdt is not None else vdoc_dt
            if (tdt is not None and in_window(tdt)) or (
                tdt is None and vdoc_dt is not None and in_window(vdoc_dt)
            ):
                sort_key = (0 if eff_dt is None else 1, eff_dt or dt_min, vol_ord, u_ord)
                raw_in_win.append((
                    sort_key,
                    {
                        "index": global_idx_map.get((vol_ord, u_ord), u_ord + 1),
                        "time": eff_dt.isoformat() if eff_dt is not None else "",
                        "text": turn["text"],
                    },
                ))
    raw_in_win.sort(key=lambda pair: pair[0])
    in_win_users = [item for _, item in raw_in_win]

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
        "queried_at": store.now(),
    }
    project_candidates, unreg_cwd_token, unreg_case_id, filters_meta = _resolve_since_filters(cfg, args)
    raw_cwd_arg = str(getattr(args, "cwd", "") or "").strip()
    cwd_form = "win_drv" if re.match(r"^[A-Za-z]:", raw_cwd_arg) else ("explicit" if raw_cwd_arg else "")
    filter_fp = sanitize.digest(
        "since-v3",
        after_dt.isoformat(),
        until_dt.isoformat() if until_dt is not None else "",
        project_candidates,
        unreg_cwd_token,
        cwd_form,
        filters_meta["client"],
        filters_meta["include_revisions"],
        filters_meta["with_user_turns"],
    )
    cursor_raw = getattr(args, "cursor", None)
    cursor_bound: tuple[dt.datetime, str] | None = None
    cursor_snap: str | None = None
    if cursor_raw is not None:
        c_dt, c_path, c_fp, c_snap = _decode_since_cursor(cursor_raw)
        if c_fp != filter_fp:
            raise ValueError("invalid_cursor")
        cursor_bound = (c_dt, c_path)
        cursor_snap = c_snap

    try:
        index = store.resolve_readonly_index_path(state)
    except (OSError, ValueError):
        return _since_empty_response("index_unreadable", "index_unreadable", window, filters_meta)

    if not os.path.lexists(core.win_fs_path(index)):
        if store._has_index_sidecar(index):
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
        conn = store._open_readonly(index, busy_timeout_ms=2000)
        snap_fp = _compute_since_snapshot_fp(conn)
        if cursor_snap is not None and cursor_snap != snap_fp:
            raise ValueError("stale_cursor_index_changed")
        sessions_map, filtered_stats, notes_set = _scan_since_sessions(
            conn,
            project_candidates,
            unreg_cwd_token,
            unreg_case_id,
            filters_meta["client"],
            filters_meta["include_revisions"],
            _in_window,
            with_user_turns=filters_meta["with_user_turns"],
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
        remaining_budget = store.SINCE_TOTAL_EXCERPT_BUDGET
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
            _encode_since_cursor(candidates[len(items) - 1][0], candidates[len(items) - 1][1], filter_fp, snap_fp)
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
    except (sqlite3.Error, OSError, ValueError, TypeError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, ValueError) and str(exc) in ("invalid_cursor", "stale_cursor_index_changed"):
            raise
        code = store._classify_sqlite_error(exc) if isinstance(exc, sqlite3.OperationalError) else "index_unreadable"
        return _since_empty_response(code, code, window, filters_meta, filtered_stats)
    finally:
        if conn is not None:
            conn.close()


_CODEX_ROLLOUT_NAME_RE = re.compile(
    r"^rollout-(\d{4}-\d{2}-\d{2}(?:T\d{2}-\d{2}-\d{2}(?:\.\d+)?)?)-(.+)$",
    re.I,
)


_CODEX_ROLLOUT_SUFFIXES = (".jsonl.zst", ".jsonl.zstd", ".jsonl", ".zst", ".zstd")


_CODEX_SID_TOKEN_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.-]{7,127}$")


_CODEX_STATE_DB_RE = re.compile(r"^state_(\d+)\.sqlite$", re.I)


_CODEX_HISTORY_DB_RE = re.compile(r"^thread_history_(\d+)\.sqlite$", re.I)


def _strip_rollout_suffix(name: str) -> str | None:
    low = name.casefold()
    for sfx in _CODEX_ROLLOUT_SUFFIXES:
        if low.endswith(sfx):
            return name[: -len(sfx)]
    return None


def _parse_codex_rollout_stem(name: str) -> tuple[str, str, str] | None:
    """解析 Codex rollout 文件名，返回 (不含扩展名的完整 stem, rollout 时间戳串, 会话或分片尾段)。"""
    stem = _strip_rollout_suffix(name)
    if not stem or not stem.casefold().startswith("rollout-"):
        return None
    m = _CODEX_ROLLOUT_NAME_RE.match(stem)
    if m:
        return stem, m.group(1), m.group(2)
    return stem, "", stem[len("rollout-"):]


def _extract_epoch_for_sid(rest: str, base_sid: str) -> str:
    if base_sid and rest.startswith(base_sid + "_"):
        ep = rest[len(base_sid) + 1 :]
        return ep.strip() if ep and ep.strip() == ep else ""
    return ""


def _clean_db_fs_path_str(raw) -> str:
    s = sanitize._text(raw).strip()
    if not s or "\x00" in s:
        return ""
    if s.startswith("\\\\?\\") and re.match(r"^[A-Za-z]:\\", s[4:]) and ".." not in PureWindowsPath(s).parts:
        s = s[4:]
    return str(core.strip_win_extended_drive(Path(s)))


def _discover_codex_sqlite_files(codex_dir: Path, issues: list[str] | None = None) -> list[Path]:
    """按版本号降序发现会话与状态库，兼容顶层和 sqlite 子目录的 codex.db；捕获单根目录权限错误不中断他端。"""
    fs_dir = core.win_fs_path(codex_dir)
    hist_dbs: list[tuple[int, Path]] = []
    state_dbs: list[tuple[int, Path]] = []
    try:
        entries = list(fs_dir.iterdir())
    except FileNotFoundError:
        return []
    except OSError:
        if issues is not None and "unreadable_directory" not in issues:
            issues.append("unreadable_directory")
        return []
    legacy_db: Path | None = None
    for entry in entries:
        clean = core.strip_win_extended_drive(entry)
        m_hist = _CODEX_HISTORY_DB_RE.match(clean.name)
        if m_hist:
            hist_dbs.append((int(m_hist.group(1), 10), clean))
            continue
        m_st = _CODEX_STATE_DB_RE.match(clean.name)
        if m_st:
            state_dbs.append((int(m_st.group(1), 10), clean))
            continue
        if clean.name.casefold() == "codex.db":
            legacy_db = clean
    hist_dbs.sort(key=lambda pair: pair[0], reverse=True)
    state_dbs.sort(key=lambda pair: pair[0], reverse=True)
    found = [p for _, p in hist_dbs]
    nested = codex_dir / "sqlite" / "codex.db"
    try:
        if core.is_safe_local_path(nested) and core.win_fs_path(nested).is_file():
            found.append(nested)
    except OSError:
        if issues is not None and "unreadable_directory" not in issues:
            issues.append("unreadable_directory")
    if legacy_db is not None:
        found.append(legacy_db)
    found.extend(p for _, p in state_dbs)
    return found


def _read_threads_table_into(con, threads_meta: dict[str, dict], epoch_to_sid: dict[str, str], path_to_sid: dict[str, str]) -> None:
    q = core.quote_sqlite_ident
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")}
    if "threads" not in tables:
        return
    tcols = {r[1] for r in con.execute(f"PRAGMA table_info({q('threads')})")}
    if "id" not in tcols:
        return
    want = [
        c for c in (
            "id", "rollout_path", "cwd", "workspace_path", "project_path",
            "git_branch", "git_origin_url", "thread_source", "source",
        )
        if c in tcols
    ]
    for row in con.execute(f"SELECT {','.join(q(c) for c in want)} FROM {q('threads')}"):
        rec = dict(zip(want, row))
        tid = sanitize._text(rec.get("id")).strip()
        if not tid:
            continue
        cwd_clean = _clean_db_fs_path_str(rec.get("cwd") or rec.get("workspace_path") or rec.get("project_path"))
        rpath_clean = _clean_db_fs_path_str(rec.get("rollout_path"))
        info = threads_meta.setdefault(tid, {"sid": tid})
        if cwd_clean:
            info.setdefault("cwd", cwd_clean)
        branch = sanitize._text(rec.get("git_branch")).strip()
        if branch:
            info.setdefault("branch", branch)
        remote = sanitize._text(rec.get("git_origin_url")).strip()
        if remote:
            info.setdefault("remote", remote)
        for field in ("thread_source", "source"):
            source = sanitize._text(rec.get(field)).strip()
            if source.startswith(("{", '"')):
                try:
                    source = json.loads(source)
                except (ValueError, RecursionError):
                    # 无法判定线程来源时不把该线程的数据库副本归为真人对话。
                    info["invalid_source"] = True
                    continue
            if card_events.agent_source(source):
                info["subagent"] = True
        if rpath_clean:
            rp = Path(os.path.normpath(rpath_clean))
            path_to_sid.setdefault(os.path.normcase(str(rp)), tid)
            for zext in (".zst", ".zstd"):
                path_to_sid.setdefault(os.path.normcase(str(rp) + zext), tid)
            parsed_stem = _parse_codex_rollout_stem(PureWindowsPath(rpath_clean).name)
            if parsed_stem is not None:
                ep = _extract_epoch_for_sid(parsed_stem[2], tid)
                if ep:
                    epoch_to_sid.setdefault(ep, tid)
                    threads_meta.setdefault(ep, info)


def _sql_table_indexed_lead_cols(con, table: str, info_rows: list) -> set[str]:
    q = core.quote_sqlite_ident
    # INTEGER PRIMARY KEY 可直接按 rowid 定位。其余主键也必须核对实际索引排序规则。
    indexed: set[str] = set()
    has_pk_index = False
    for idx_row in con.execute(f"PRAGMA index_list({q(table)})"):
        if len(idx_row) >= 5 and idx_row[4]:
            continue
        if idx_row[3] == "pk":
            has_pk_index = True
        idx_name = idx_row[1]
        if not isinstance(idx_name, str) or not idx_name:
            continue
        idx_cols = list(con.execute(f"PRAGMA index_xinfo({q(idx_name)})"))
        if idx_cols and isinstance(idx_cols[0][2], str) and idx_cols[0][4].upper() == "BINARY":
            indexed.add(idx_cols[0][2])
    if not has_pk_index:
        indexed.update(r[1] for r in info_rows if r[5] == 1 and r[2].upper() == "INTEGER")
    return indexed


def _sql_layouts(con, db, issues, *, is_oversize=False):
    """恢复与归档共用表优先级、会话键和列白名单。不从视图或虚拟表取正文。"""
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")}
    candidates = ("thread_items", "messages", "user_prompts", "prompts")
    if not tables.intersection(candidates) and "threads" not in tables:
        issues.append("unsupported_sqlite")
    q = core.quote_sqlite_ident
    for table in candidates:
        if table not in tables:
            continue
        info_rows = list(con.execute(f"PRAGMA table_info({q(table)})"))
        columns = {r[1] for r in info_rows}
        sid_col = next((x for x in ("thread_id", "session_id") if x in columns), None)
        has_prompt = table in ("user_prompts", "prompts") and columns.intersection({"prompt", "content", "text"})
        plain = columns.intersection({"role", "sender"}) and columns.intersection({"content", "text", "body"})
        if not sid_col or not ("item_json" in columns or plain or has_prompt):
            issues.append("unsupported_sqlite")
            continue
        if is_oversize and sid_col not in _sql_table_indexed_lead_cols(con, table, info_rows):
            issues.append("sqlite_oversize")
            continue
        keys = [k for k in ("item_json", "item_type", "role", "sender", "content", "prompt", "text", "body",
                            "cwd", "project_path", "workspacePath", "workspace_path",
                            "created_at_ms", "timestamp", "session_id", "thread_id",
                            "hidden", "isHidden", "isMeta", "isCompactSummary", "isSidechain", "thought", "visible",
                            "visibility", "channel", "source", "author") if k in columns]
        keys.extend(k for k in card_events.UserEchoes.sql_fields if k in columns and k not in keys)
        order_cols = [q(k) for k in ("rollout_ordinal", "created_at_ms", "timestamp") if k in columns]
        if is_oversize and order_cols:
            order = order_cols[0]
        else:
            if not order_cols and con.execute("SELECT wr FROM pragma_table_list WHERE schema='main' AND name=?", (table,)).fetchone()[0]:
                order_cols = [q(r[1]) for r in sorted(info_rows, key=lambda r: r[5]) if r[5]]
            order = ",".join(order_cols) or "rowid"
        yield table, keys, sid_col, order


def _iter_distinct_sql_sids(con, table: str, sid_col: str, *, is_oversize: bool):
    q = core.quote_sqlite_ident
    if not is_oversize:
        for (sid,) in con.execute(f"SELECT DISTINCT {q(sid_col)} COLLATE BINARY FROM {q(table)}"):
            yield sid
        return
    if con.execute(
        f"SELECT 1 FROM {q(table)} WHERE {q(sid_col)} IS NULL OR {q(sid_col)} COLLATE BINARY = '' LIMIT 1"
    ).fetchone():
        yield ""
    last_sid = ""
    step_sql = (
        f"SELECT {q(sid_col)} FROM {q(table)} "
        f"WHERE {q(sid_col)} IS NOT NULL AND {q(sid_col)} COLLATE BINARY > ? "
        f"ORDER BY {q(sid_col)} COLLATE BINARY ASC LIMIT 1"
    )
    while True:
        row = con.execute(step_sql, (last_sid,)).fetchone()
        if row is None:
            break
        cur_sid = row[0]
        yield cur_sid
        if not isinstance(cur_sid, str) or cur_sid <= last_sid:
            break
        last_sid = cur_sid

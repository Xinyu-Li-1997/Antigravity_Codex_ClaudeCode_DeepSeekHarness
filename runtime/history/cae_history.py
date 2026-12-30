#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""独立轻量的私人历史库命令行入口（Python 3.14 标准库内置 zstd 与本机 SQLite FTS5）。"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from compression import zstd
from pathlib import Path
from typing import Iterator

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file() and str(_SCRIPTS.parent.parent) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.history import history_core, history_schedule, history_store
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]
    import history_core  # type: ignore[no-redef]
    import history_schedule  # type: ignore[no-redef]
    import history_store  # type: ignore[no-redef]

core.ensure_utf8_stdio()


def _detect_side() -> str:
    if os.name == "nt":
        return "win"
    if os.environ.get("WSL_DISTRO_NAME") or "microsoft" in (os.uname().release.lower() if hasattr(os, "uname") else ""):
        return "wsl"
    return "linux"


def decompress_zstd_lines(path: Path, issues: list[str]) -> Iterator[bytes]:
    """使用 Python 3.14 标准库 compression.zstd 流式解压，强制单文档体积上限防压缩炸弹。"""
    yielded = False
    start_len = len(issues)
    try:
        target = history_store.safe_path(path)
        st = history_store.regular(target)
        fs_path = core.win_fs_path(target)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_path, flags), "rb") as raw_fp:
            opened = os.fstat(raw_fp.fileno())
            if not os.path.samestat(st, opened) or opened.st_nlink != st.st_nlink:
                raise ValueError("source_changed")
            with zstd.open(raw_fp, "rb") as stream:
                for line in history_store.stream_bounded_lines(
                    stream,
                    issues,
                    max_line_bytes=core.CODEX_META_MAX_LINE_BYTES,
                    max_total_bytes=history_store.MAX_DOCUMENT,
                ):
                    yielded = True
                    yield line
    except (OSError, ValueError, EOFError, zstd.ZstdError) as exc:
        issues.append("unreadable_compressed")
        if yielded:
            raise ValueError("unreadable_compressed") from exc
        return
    if yielded and "oversize_session" in issues[start_len:]:
        raise ValueError("oversize_session")


def _normalize_since_client(value: str) -> str:
    return history_store._CLIENT_ALIASES.get(value, value)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="私人科研工作历史库（本机归档索引与可选云盘跨设备同步）")
    p.add_argument("--state-dir", action="append", default=None, help="覆盖本机历史状态根目录（优先于 CAE_HISTORY_HOME）")
    sub = p.add_subparsers(dest="action", required=True)

    p_init = sub.add_parser("init", help="接入或创建私人历史库并首次回填")
    p_init.add_argument("--dest", default="", help="私人历史库云盘上级目录（首次省略仅启用本机归档；已配置云盘后再次 init 省略则保留既有云盘）")
    p_init.add_argument("--device", default="local", help="本机设备别名")
    p_init.add_argument("--project", action="append", default=[], help="课题映射 alias=path，可重复")
    p_init.add_argument("--exclude", action="append", default=[], help="排除路径或 glob 规则，可重复")
    p_init.add_argument("--expect-library-sha256", default=None, help="已有库的 library.json SHA-256")
    p_init.add_argument("--include-dsh-headless", action=argparse.BooleanOptionalAction, default=None)
    p_init.add_argument("--dry-run", action="store_true")

    p_sync = sub.add_parser("sync", help="增量采集同步与补建待更新索引")
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.add_argument("--scheduled", action="store_true", help="定时补扫入口（启用间隔冷却保护）")
    p_sync.add_argument("--interval-minutes", type=int, default=None, help="定时补扫间隔分钟数（1 至 1439）")
    p_sync.add_argument("--daily", default=None, help="每日定时补扫时刻 HH:MM")

    p_bf = sub.add_parser("backfill", help="全量复查回填")
    p_bf.add_argument("--dry-run", action="store_true")

    p_imp = sub.add_parser("import-legacy", help="只读导入旧镜像目录")
    p_imp.add_argument("--source", required=True)
    p_imp.add_argument("--dry-run", action="store_true")

    p_status = sub.add_parser("status", help="查看本机归档、检索索引与云盘同步状态、批次序号及最近同步摘要")
    p_reindex = sub.add_parser("reindex", help="重建本机全文检索索引")
    p_disable = sub.add_parser("disable", help="暂停自动与手动写入采集（保留既有本机索引只读 status、search、since 可用）")

    p_search = sub.add_parser("search", help="检索本机历史索引")
    p_search.add_argument("query")
    p_search.add_argument("--project", default="")
    p_search.add_argument("--device", default="")
    p_search.add_argument("--client", default="")
    p_search.add_argument("--since", default="")
    p_search.add_argument("--until", default="")
    p_search.add_argument("--limit", type=int, default=20)
    p_search.add_argument("--include-revisions", action="store_true")

    p_since = sub.add_parser("since", help="只读按时间窗口最新优先提取多端对话记录与游标分页摘要")
    p_since.add_argument("--after", required=True, help="起始时间（含），支持 YYYY-MM-DD 或带时区 ISO-8601 时间戳")
    p_since.add_argument("--until", default=None, help="截止时间（可选），YYYY-MM-DD 按含当日处理，时间戳按半开区间处理")
    p_since.add_argument("--project", default=None, help="按项目别名或完整项目标识筛选")
    p_since.add_argument("--cwd", default=None, help="按课题目录规范化路径前缀匹配（支持未登记目录及跨侧路径）")
    p_since.add_argument(
        "--client",
        default=None,
        type=_normalize_since_client,
        choices=history_store._CHAT_CLIENTS,
        help="按客户端筛选（支持 opencode 及短别名 oc）",
    )
    p_since.add_argument("--limit", type=int, default=30, help="单页返回会话上限（1 至 200，默认 30）")
    p_since.add_argument("--cursor", default=None, help="分页游标（传入上一页 next_cursor 继续向早期会话翻页）")
    p_since.add_argument("--with-user-turns", action="store_true", help="提取每条会话在时间窗口内的有界用户发言摘要")
    p_since.add_argument("--include-revisions", action="store_true", help="包含历史修订与已重分类旧副本")

    p_sched = sub.add_parser("schedule", help="管理定时补扫任务")
    p_sched.add_argument("op", choices=("status", "install", "remove"))
    p_sched.add_argument("--interval-minutes", type=int, default=None)
    p_sched.add_argument("--daily", default=None)
    p_sched.add_argument("--resume", action="store_true", help="显式恢复已暂停的受管定时补扫任务")
    p_sched.add_argument("--dry-run", action="store_true")

    p_stop = sub.add_parser("on-stop", help="内部入口：会话结束钩子即时归档与单文档索引更新")
    p_stop.add_argument("--client", required=True)
    p_stop.add_argument("--session-id", default="")
    p_stop.add_argument("--cwd", required=True)
    p_stop.add_argument("--transcript-path", "--transcript", dest="transcript_path", default="")

    for sp in (p_init, p_sync, p_bf, p_imp, p_status, p_reindex, p_disable, p_search, p_since, p_sched, p_stop):
        sp.add_argument("--state-dir", dest="_sub_state_dir", action="append", default=None, help=argparse.SUPPRESS)
    return p


def _host_default_state_path() -> Path:
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData/Local")
    else:
        base = Path.home() / ".local/state"
    return history_store.policy_path(base / "cae-harness/history")


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cli_dirs = [*(getattr(args, "state_dir", None) or ()), *(getattr(args, "_sub_state_dir", None) or ())]
    raw_explicit_dirs = [v.strip() for v in cli_dirs if v.strip()]
    explicit_state = raw_explicit_dirs[-1] if raw_explicit_dirs else None
    args.state_dir = explicit_state
    args._sub_state_dir = None
    if args.action == "schedule":
        sched_sources = list(cli_dirs)
        for env_key in ("CAE_HISTORY_HOME", "UGUARD_HISTORY_STATE_DIR"):
            if env_key in os.environ:
                sched_sources.append(os.environ[env_key])
        try:
            default_key = history_store.lexical_path_key(_host_default_state_path())
            is_default = all(
                bool(val.strip())
                and history_store.lexical_path_key(history_store.policy_path(val.strip())) == default_key
                for val in sched_sources
            )
        except (ValueError, OSError):
            is_default = False
        if not is_default:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "ValueError",
                        "reason": "schedule 子命令管理宿主机全局定时任务，不支持非默认 --state-dir 或状态目录环境变量重定向",
                    },
                    ensure_ascii=False,
                )
            )
            return 2
        sched_kw = {"state_dir": explicit_state} if explicit_state is not None else {}
        return history_schedule.schedule_history(
            args.op,
            Path(__file__).resolve(),
            dry_run=args.dry_run,
            interval_minutes=args.interval_minutes,
            daily=args.daily,
            resume=args.resume,
            **sched_kw,
        )
    if any(not v.strip() for v in cli_dirs):
        print(json.dumps({"ok": False, "status": "error", "error": "invalid_state_dir"}, ensure_ascii=False))
        return 2
    if args.action == "on-stop":
        raw_tp = (args.transcript_path or "").strip()
        tp = Path(raw_tp) if raw_tp else None
        raw_cwd = (args.cwd or "").strip()
        cwd_path = Path(raw_cwd) if raw_cwd else None
        try:
            res = history_core.on_stop(
                tp,
                cwd_path,
                args.client,
                args.session_id,
                decompress_zstd_lines,
                state_dir=explicit_state,
            )
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False))
            return 2
        if res is not None:
            print(json.dumps(res, ensure_ascii=False))
        return 0

    try:
        res = history_core.run(args, _detect_side(), decompress_zstd_lines, state_dir=explicit_state)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("status") in ("ok", "no_match", "skipped", "disabled", "offline", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())

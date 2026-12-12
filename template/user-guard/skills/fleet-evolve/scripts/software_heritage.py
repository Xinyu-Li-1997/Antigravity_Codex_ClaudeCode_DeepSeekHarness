# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""只读核对 Zenodo 软件快照在 Software Heritage 中的收录情况。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import io
import json
import re
import stat
import time
from typing import NamedTuple
import urllib.error
import urllib.request
import zipfile
import zlib

_API = "https://archive.softwareheritage.org/api/1/"
_SHA = r"[0-9a-f]{40}"
_MAX_DIRECTORIES = 256
_MAX_JSON = 4 * 1024 * 1024
_NETWORK_BUDGET = 24 * 1024 * 1024
_DEADLINE = 180
_WORKERS = 3


def _require(condition):
    if not condition:
        raise ValueError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _read(kind, oid, deadline, budget):
    # 路由和标识均经过约束。绝不跟随响应中的 URL 或携带发布账户凭据。
    _require(kind in {"snapshot", "release", "directory"} and re.fullmatch(_SHA, oid))
    url = f"{_API}{kind}/{oid}/"
    request = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": "cae-release-evidence"})
    timeout = min(20, deadline - time.monotonic())
    if timeout <= 0:
        raise TimeoutError
    with urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
        if response.geturl() != url or response.headers.get_content_type() != "application/json":
            raise OSError
        limit = min(budget, _MAX_JSON + 1)
        _require(limit > 0)
        data = response.read(limit)
    if time.monotonic() > deadline:
        raise TimeoutError
    _require(len(data) < limit)
    return data


def _object(kind, data):
    raw = kind + b" " + str(len(data)).encode() + b"\0" + data
    return hashlib.sha1(raw, usedforsecurity=False).hexdigest()


class _Entry(NamedTuple):
    mode: int
    target: str
    size: int | None = None
    sha256: str | None = None


def _manifest(data, root):
    """从原始 ZIP 字节构造目录索引。保留发布包中的换行和可执行位。"""
    tree = {}
    names = set()
    directories = 1
    files = 0
    _require(isinstance(data, bytes) and len(data) <= 64 * 1024 * 1024)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        rows = archive.infolist()
        _require(len(rows) <= 10000 and sum(r.file_size for r in rows) <= 128 * 1024 * 1024)
        for row in rows:
            name = row.filename.removesuffix("/")
            parts = name.split("/")
            mode = row.external_attr >> 16
            _require(row.orig_filename == row.filename and parts[0] == root and len(parts) <= 64
                     and name.casefold() not in names and "\\" not in name and ":" not in name
                     and all(p and not p.endswith((".", " ")) for p in parts)
                     and stat.S_IFMT(mode) in (0, stat.S_IFDIR if row.is_dir() else stat.S_IFREG))
            names.add(name.casefold())
            node = tree
            for part in (parts if row.is_dir() else parts[:-1]):
                if part not in node:
                    directories += 1
                    _require(directories <= _MAX_DIRECTORIES)
                    node[part] = {}
                node = node[part]
                _require(isinstance(node, dict))
            if row.is_dir():
                _require(row.file_size == 0)
                continue
            _require(len(parts) > 1 and parts[-1] not in node)
            raw = archive.read(row)
            node[parts[-1]] = _Entry(0o100755 if mode & 0o111 else 0o100644,
                                     _object(b"blob", raw), len(raw), hashlib.sha256(raw).hexdigest())
            files += 1
    _require(files > 0)
    index = {}

    def build(node):
        entries = {}
        chunks = []
        # Git 树按文件名字节排序，子目录名末尾视作带有一个斜线。
        for name in sorted(node, key=lambda n: n.encode() + (b"/" if isinstance(node[n], dict) else b"")):
            item = node[name]
            entry = _Entry(0o40000, build(item)) if isinstance(item, dict) else item
            entries[name] = entry
            chunks.append(b"%o %s\0" % (entry.mode, name.encode()) + bytes.fromhex(entry.target))
        oid = _object(b"tree", b"".join(chunks))
        _require(index.setdefault(oid, entries) == entries)
        return oid

    return build(tree), index, files


def _compare(rows, expected):
    _require(isinstance(rows, list) and len(rows) == len(expected))
    seen = set()
    for row in rows:
        name = row["name"]
        _require(name in expected and name not in seen)
        seen.add(name)
        entry = expected[name]
        _require(row["target"] == entry.target and type(row["perms"]) is int and row["perms"] == entry.mode)
        if entry.size is None:
            _require(row["type"] == "dir")
        else:
            _require(row["type"] == "file" and type(row["length"]) is int and row["length"] == entry.size
                     and row["checksums"]["sha1_git"] == entry.target
                     and row["checksums"]["sha256"] == entry.sha256)


def _verify(swhid, data, conceptdoi, tag_object):
    _require(re.fullmatch(r"10\.5281/zenodo\.[1-9][0-9]{0,15}", conceptdoi)
             and re.fullmatch(_SHA, tag_object))
    match = re.fullmatch(
        rf"swh:1:dir:({_SHA});origin=https://doi\.org/{re.escape(conceptdoi)};"
        rf"visit=swh:1:snp:({_SHA});anchor=swh:1:rel:({_SHA});path=([A-Za-z0-9_-]{{1,200}}-{tag_object[:7]})",
        swhid)
    _require(match)
    directory, snapshot, release, root = match.groups()
    tree, index, count = _manifest(data, root)
    _require(tree == directory)

    deadline = time.monotonic() + _DEADLINE
    remaining = _NETWORK_BUDGET

    def parse(raw):
        nonlocal remaining
        remaining -= len(raw)
        _require(remaining >= 0)
        return json.loads(raw, object_pairs_hook=_unique)

    visit = parse(_read("snapshot", snapshot, deadline, remaining))
    _require(visit["id"] == snapshot and isinstance(visit["branches"], dict)
             and any(isinstance(v, dict) and v.get("target_type") == "release" and v.get("target") == release
                     for v in visit["branches"].values()))
    anchor = parse(_read("release", release, deadline, remaining))
    _require(anchor["id"] == release and anchor["target_type"] == "directory" and anchor["target"] == tree)
    # 只查询由已核 ZIP 算出的目录。即使响应构造循环，也不会遍历任意外部目录。
    ids = list(index)
    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        for pos in range(0, len(ids), _WORKERS):
            group = ids[pos:pos + _WORKERS]
            budget = remaining // len(group)
            replies = pool.map(lambda oid: _read("directory", oid, deadline, budget), group)
            for oid, raw in zip(group, replies):
                _compare(parse(raw), index[oid])
    return dict(status="verified", swhid=swhid, source="zenodo", compared_to="archive",
                verified_files=count, checks=["path", "size", "sha1_git", "sha256"])


def verify_deposit(swhid, data: bytes, *, conceptdoi: str, tag_object: str) -> dict:
    """核验单版存档，缺失与网络异常不推断为已收录。失败只返回类别。"""
    if swhid is None or swhid == "":
        return {"status": "pending"}
    try:
        return _verify(swhid, data, conceptdoi, tag_object)
    except urllib.error.HTTPError as error:
        error.close()
        status = {"status": "pending" if error.code == 404 else "unavailable"}
        if error.code == 429:
            # 只传递服务方给出的等待秒数，不输出限流响应正文和请求上下文。
            delay = (error.headers or {}).get("Retry-After", "")
            if isinstance(delay, str) and re.fullmatch("[0-9]{1,7}", delay):
                status["retry_after_seconds"] = int(delay)
        return status
    except (OSError, http.client.HTTPException):
        return {"status": "unavailable"}
    except (KeyError, TypeError, ValueError, RuntimeError, OverflowError, EOFError, zipfile.BadZipFile, zlib.error):
        return {"status": "mismatch"}

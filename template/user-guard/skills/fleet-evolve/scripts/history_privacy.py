# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""只读核对 Git 引用可达的邮箱风险，单版检查仅代表所选文件树。"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import unicodedata
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cae-harness/scripts"))
from release_privacy import _DOMAINS, _EMAIL, PUBLIC_BOT_EMAILS, private_identity

_MARKERS = (b"@", b"%40", b"&#", b"&commat;", b"\xef\xbc\xa0", b"\\u0040")
_REF_LIMIT = 20000
_OBJECT_LIMIT = 250000
_OBJECT_BYTES = 32 * 1024 * 1024
_TOTAL_BYTES = 2 * 1024 ** 3


def _require(value):
    if not value:
        raise ValueError("incomplete history")


def _private(raw, *, identity=False):
    """按常见文本写法识别邮箱，保留 GitHub 隐私地址、测试域名及公开机器人地址。"""
    if identity and private_identity(raw):
        return True
    if not any(x in raw for x in _MARKERS):
        return False
    for line in io.BytesIO(raw):
        if not any(x in line for x in _MARKERS):
            continue
        _require(len(line) <= 2 * 1024 * 1024)
        text = line.decode("utf8", "replace").replace("\\u0040", "@")
        text = unicodedata.normalize("NFKC", html.unescape(unquote(text)))
        text = text.translate({0x200B: None, 0xFEFF: None})
        if any(m[1].lower() not in _DOMAINS and m[0].lower() not in PUBLIC_BOT_EMAILS for m in _EMAIL.finditer(text)):
            return True
    return False


class _Repository:
    """只读本地对象，不允许 Git 为缺失的对象向远端发起请求。"""

    def __init__(self, repo):
        _require(not str(repo).startswith(("//", "\\\\")))
        self.path = Path(repo).resolve(strict=True)
        _require(not str(self.path).startswith(("//", "\\\\")))
        self.command = ["git", "--no-replace-objects", "--no-optional-locks", "-c",
                        "core.commitGraph=false", "-C", str(self.path)]
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1")
        self.algorithm = self.run("rev-parse", "--show-object-format").decode("ascii")
        _require(self.algorithm in {"sha1", "sha256"})
        self.width = hashlib.new(self.algorithm).digest_size

    def run(self, *args):
        result = subprocess.run([*self.command, *args], env=self.env, timeout=45,
                                stdin=subprocess.DEVNULL, capture_output=True, check=True)
        _require(not result.stderr)
        return result.stdout.rstrip(b"\n")

    def refs(self, scope):
        _require(self.run("rev-parse", "--is-shallow-repository") == b"false")
        grafts = self.run("rev-parse", "--git-path", "info/grafts").decode()
        _require(not (self.path / grafts).exists())
        _require(not self.run("for-each-ref", "--count=1", "refs/replace/"))
        args = ["for-each-ref", "--format=%(objectname) %(refname)", f"--count={_REF_LIMIT + 1}"]
        if scope == "main":
            args += ["--merged=HEAD", "refs/tags"]
        lines = self.run(*args).splitlines()
        _require(len(lines) <= _REF_LIMIT)
        mapping = {}
        for line in lines:
            obj, name = line.split(b" ", 1)
            mapping[name] = obj
        mapping[self.run("rev-parse", "--symbolic-full-name", "HEAD")] = self.run(
            "rev-parse", "--verify", "HEAD^{commit}")
        return mapping

    def object_data(self, batch, oid):
        _require(len(oid) == self.width * 2 and re.fullmatch(rb"[a-f0-9]+", oid))
        batch.stdin.write(oid + b"\n")
        batch.stdin.flush()
        actual, kind, length = batch.stdout.readline(128).split()
        size = int(length)
        _require(actual == oid and 0 <= size <= _OBJECT_BYTES)
        data = batch.stdout.read(size)
        _require(len(data) == size and batch.stdout.read(1) == b"\n")
        # 直接核对原始对象，避免替换、截断或损坏的内容产生通过结论。
        digest = hashlib.new(self.algorithm, kind + b" " + length + b"\0")
        digest.update(data)
        _require(digest.hexdigest().encode() == oid)
        return kind, data

    def entries(self, data):
        offset = 0
        while offset < len(data):
            sep = data.index(b"\0", offset)
            mode, name = data[offset:sep].split(b" ", 1)
            # 外部子模块对象无法由本仓证明，遇到后报告检查不完整。
            _require(name and mode in (b"40000", b"100644", b"100755", b"120000"))
            offset = sep + 1 + self.width
            _require(offset <= len(data))
            yield name, data[sep + 1:offset].hex().encode()

    def walk(self, batch, roots, counts, findings, *, snapshot=False):
        """沿公开提交记录中的原始父对象遍历，每个可达对象只读取一次。"""
        seen, commits = set(), set()
        todo = set(roots)
        total = 0
        prefix = "snapshot_" if snapshot else ""
        while todo:
            oid = todo.pop()
            if oid in seen:
                continue
            seen.add(oid)
            _require(len(seen) <= _OBJECT_LIMIT)
            kind, data = self.object_data(batch, oid)
            total += len(data)
            _require(total <= _TOTAL_BYTES)
            if kind == b"blob":
                counts[prefix + "blobs"] += 1
                findings[prefix + "blobs"] += int(_private(data))
            elif kind == b"tree":
                counts[prefix + "trees"] += 1
                flagged = False
                for name, target in self.entries(data):
                    flagged |= _private(name)
                    todo.add(target)
                    _require(len(todo) <= _OBJECT_LIMIT)
                findings[prefix + "trees"] += int(flagged)
            else:
                _require(not snapshot and kind in (b"tag", b"commit"))
                header, sep, body = data.partition(b"\n\n")
                _require(sep)
                flagged = _private(body)
                fields = header.split(b"\n")
                if kind == b"commit":
                    counts["commits"] += 1
                    commits.add(oid)
                    _require(fields[0].startswith(b"tree "))
                    todo.add(fields[0][5:])
                    todo.update(s[7:] for s in fields if s.startswith(b"parent "))
                else:
                    counts["tag_objects"] += 1
                    _require(fields[0].startswith(b"object "))
                    todo.add(fields[0][7:])
                for field in fields:
                    key, _, value = field.partition(b" ")
                    if key in (b"author", b"committer", b"tagger", b"tag"):
                        findings[key.decode()] += int(_private(value, identity=key != b"tag"))
                    elif key not in (b"tree", b"parent", b"object"):
                        flagged |= _private(field)
                findings["messages"] += int(flagged)
        return commits

    def tree(self, ref, refs, commits):
        if re.fullmatch(r"V\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?", ref, re.ASCII):
            oid = refs[("refs/tags/" + ref).encode()].decode()
            commit = self.run("rev-parse", "--verify", oid + "^{commit}")
        else:
            commit = ref.encode("ascii")
        _require(commit in commits)
        return self.run("rev-parse", "--verify", commit.decode() + "^{tree}")


def check(repo, scope="all", snapshot=None):
    _require(scope in ("all", "main"))
    db = _Repository(repo)
    refs = db.refs(scope)
    counts = dict(commits=0, tag_objects=0, tags=sum(k.startswith(b"refs/tags/") for k in refs),
                  trees=0, blobs=0, snapshot_trees=0, snapshot_blobs=0)
    findings = dict(author=0, committer=0, tagger=0, tag=0, messages=0,
                    refs=sum(_private(k) for k in refs), trees=0, blobs=0)
    with subprocess.Popen([*db.command, "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=db.env) as batch:
        timeout = threading.Timer(180, batch.kill)
        timeout.start()
        try:
            commits = db.walk(batch, refs.values(), counts, findings)
            history_ok = not any(findings.values())
            snapshot_ok = None
            if snapshot is not None:
                tree = db.tree(snapshot, refs, commits)
                findings.update(snapshot_trees=0, snapshot_blobs=0)
                db.walk(batch, [tree], counts, findings, snapshot=True)
                snapshot_ok = not (findings["snapshot_trees"] or findings["snapshot_blobs"])
            batch.stdin.close()
            _require(batch.wait(timeout=5) == 0)
        finally:
            timeout.cancel()
            if batch.poll() is None:
                batch.kill()
    _require(db.refs(scope) == refs)
    return dict(ok=history_ok if snapshot is None else snapshot_ok, complete=True,
                scope=scope, history_ok=history_ok, full_history_ok=scope == "all" and history_ok,
                snapshot_ok=snapshot_ok, counts=counts, findings=findings)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid arguments")


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--scope", choices=("all", "main"), default="all")
    parser.add_argument("--snapshot", help="只按指定完整提交或版本标签的文件树确定退出码")
    try:
        result = check(**vars(parser.parse_args(argv)))
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError):
        print(json.dumps(dict(ok=False, complete=False, history_ok=False, full_history_ok=False,
                              snapshot_ok=None, category="incomplete_history")))
        return 2
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

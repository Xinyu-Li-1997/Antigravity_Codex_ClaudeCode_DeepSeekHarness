# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""为已核验的 Zenodo 归档申请和验证 RFC 3161 时间戳。仅 request 会联网。"""
from __future__ import annotations

import argparse
import hashlib
import json
import http.client
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[5]
CA = ROOT / ".timestamps/V1.0.0/freetsa-cacert.pem"
CA_DIGEST = "2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438"
SERVICE = "https://freetsa.org/tsr"


def _local(value):
    if str(value).startswith(("//", "\\\\")):
        raise ValueError
    path = Path(value).absolute()
    for item in (path, *path.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise ValueError
    if ".." in path.parts:
        raise ValueError
    return path.resolve()


def _read(value, limit=1024 * 1024):
    path = _local(value)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= limit:
        raise ValueError
    return path.read_bytes()


def _trusted_ca():
    # 仓库快照可能共享只读文件。始终用已固定摘要的同一组字节验签。
    ca = _local(CA)
    if not ca.is_file() or ca.stat().st_size > 65536:
        raise ValueError("invalid trust anchor")
    data = ca.read_bytes()
    if hashlib.sha256(data).hexdigest() != CA_DIGEST:
        raise ValueError("timestamp authority mismatch")
    return data


def _openssl(*args):
    result = subprocess.run(["openssl", "ts", *args], capture_output=True, timeout=30,
                            stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError("openssl verification failed")
    return result.stdout


def verify_timestamp(data: bytes, folder: Path) -> dict:
    digest = hashlib.sha256(data).hexdigest()
    root = _local(folder)
    query, response = _read(root/"request.tsq"), _read(root/"response.tsr")
    authority = _trusted_ca()
    with tempfile.TemporaryDirectory() as td:
        q, r = Path(td)/"query", Path(td)/"response"
        q.write_bytes(query)
        r.write_bytes(response)
        trusted = Path(td)/"trusted.pem"
        trusted.write_bytes(authority)
        args = ["-in", str(r), "-CAfile", str(trusted)]
        # 核验签名、证书链、原始请求中的随机数及压缩包的实际摘要。
        _openssl("-verify", "-queryfile", str(q), *args)
        _openssl("-verify", "-digest", digest, *args)
        info = _openssl("-reply", "-in", str(r), "-text").decode("utf-8", "replace")
        if not re.search(r"(?im)^Hash Algorithm:\s*sha256\s*$", info):
            raise ValueError("timestamp digest mismatch")
        if not re.search(r"(?im)^Nonce:\s*0x[0-9a-f]+\s*$", info):
            raise ValueError("missing nonce")
    return dict(ok=True, status="verified", sha256=digest,
                request_sha256=hashlib.sha256(query).hexdigest(),
                response_sha256=hashlib.sha256(response).hexdigest(), ca_sha256=CA_DIGEST)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(query):
    request = urllib.request.Request(SERVICE, data=query, headers={
        "Content-Type": "application/timestamp-query", "Accept": "application/timestamp-reply",
        "User-Agent": "cae-release-evidence"})
    with urllib.request.build_opener(_NoRedirect()).open(request, timeout=45) as response:
        if response.headers.get_content_type() != "application/timestamp-reply":
            raise ValueError("timestamp content type")
        data = response.read(1024 * 1024 + 1)
        if not 0 < len(data) <= 1024 * 1024:
            raise ValueError
        return data


def request_timestamp(archive: Path, directory: Path):
    path, folder = _local(archive), _local(directory)
    if folder.is_relative_to(ROOT) or folder.exists() or path.suffix != ".zip":
        raise ValueError("unsafe destination")
    data = _read(path, 64 * 1024 * 1024)
    verification = json.loads(_read(path.with_suffix(".json")))
    meta = verification["zenodo"]
    sha = hashlib.sha256(data).hexdigest()
    if not (verification["immutable"] is True and verification["signatures_verified"] is True
            and meta["conceptdoi"] == "10.5281/zenodo.24293507"
            and meta["doi"] == "10.5281/zenodo." + str(meta["record_id"])
            and path.stem == f'{verification["tag"]}-{meta["record_id"]}'
            and meta["sha256"] == sha and meta["size"] == len(data)):
        raise ValueError("unverified archive")
    _trusted_ca()
    query = _openssl("-query", "-digest", sha, "-sha256", "-cert")
    # 只提交本机刚生成的查询，不接受从文件或网络传入的查询。
    reply = _post(query)
    with tempfile.TemporaryDirectory(dir=folder.parent) as td:
        temp = Path(td)
        (temp/"request.tsq").write_bytes(query)
        (temp/"response.tsr").write_bytes(reply)
        report = verify_timestamp(data, temp)
        (temp/"verified.json").write_text(json.dumps(report, sort_keys=True) + "\n", encoding="utf8")
        folder.mkdir(mode=0o700)
        for name in ("request.tsq", "response.tsr", "verified.json"):
            with (folder/name).open("xb") as stream:
                stream.write((temp/name).read_bytes())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("request", "verify"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--timestamp-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "request":
            report = request_timestamp(args.archive, args.timestamp_dir)
        else:
            report = verify_timestamp(_read(args.archive, 64 * 1024 * 1024), args.timestamp_dir)
        print(json.dumps(report))
        return 0
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, http.client.HTTPException, subprocess.SubprocessError):
        print(json.dumps({"ok": False, "status": "timestamp_not_verified"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""为已核验的 Zenodo 归档申请和验证 RFC 3161 时间戳。仅 request 会联网。"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
from pathlib import Path
import re
import ssl
import stat
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[5]
CA = ROOT / ".timestamps/V1.0.0/freetsa-cacert.pem"
CA_DIGEST = "2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438"
SERVICE = "https://freetsa.org/tsr"
SERVICES = {"freetsa": SERVICE, "sectigo": "https://timestamp.sectigo.com/rfc3161"}
SECTIGO_CA_NAME = "USERTrust_RSA_Certification_Authority.pem"
# USERTrust RSA Certification Authority 和 Sectigo Public Time Stamping Signer R37。
# 证书轮换须独立核对 DER 指纹，禁止从响应或本地报告中自动登记签名者。
SECTIGO_CA_DIGEST = "e793c9b02fd8aa13e21c31228accb08119643b749c898964b1746d46c3d4cbd2"
SECTIGO_SIGNER_DIGEST = "d14751ba71cd8883e560166406cf62cd229a5fe91e308d301976feb23ea90156"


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


def _certificate_der(path):
    """仅接受单张证书，禁止在固定信任根后追加其他受信任证书。"""
    match = re.fullmatch(
        rb"-----BEGIN CERTIFICATE-----\s+([a-zA-Z0-9+/=\s]+)-----END CERTIFICATE-----",
        _read(path, 65536).strip())
    if not match:
        raise ValueError("expected a single certificate")
    return base64.b64decode(b"".join(match[1].split()), validate=True)


def _authority(tsa, folder=None):
    if tsa == "freetsa":
        return _trusted_ca()
    if tsa != "sectigo":
        raise ValueError("unknown timestamp authority")
    if folder is not None:
        path = folder / SECTIGO_CA_NAME
        try:
            path.lstat()
        except FileNotFoundError:
            pass
        else:
            der = _certificate_der(path)
            if hashlib.sha256(der).hexdigest() != SECTIGO_CA_DIGEST:
                raise ValueError("timestamp authority mismatch")
            return ssl.DER_cert_to_PEM_cert(der).encode("ascii")
    # 仅用系统信任库查找这一枚根证书。命令行校验只接收核对后的单张证书。
    for der in ssl.create_default_context().get_ca_certs(binary_form=True):
        if hashlib.sha256(der).hexdigest() == SECTIGO_CA_DIGEST:
            return ssl.DER_cert_to_PEM_cert(der).encode("ascii")
    raise ValueError("missing timestamp authority")


def _openssl(*args):
    result = subprocess.run(["openssl", "ts", *args], capture_output=True, timeout=30,
                            stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError("openssl verification failed")
    return result.stdout


def _nonce(info):
    """检查 OpenSSL 输出中唯一的摘要算法与随机数，分别用于请求和响应。"""
    hashes = re.findall(rb"(?im)^Hash Algorithm:(.*)$", info)
    values = re.findall(rb"(?im)^Nonce:(.*)$", info)
    if len(hashes) != 1 or hashes[0].strip().lower() != b"sha256":
        raise ValueError("timestamp digest mismatch")
    if len(values) != 1 or not re.fullmatch(rb"0x[0-9a-fA-F]+", values[0].strip()):
        raise ValueError("invalid timestamp nonce")
    return int(values[0], 16)


def _verify_sectigo(response, trusted):
    # 从通过验签的 CMS 取出实际签名者。响应附带证书的次序与签名者无关。
    token = _openssl("-reply", "-in", str(response), "-token_out")
    signer = trusted.with_name("signer.pem")
    result = subprocess.run(
        ["openssl", "cms", "-verify", "-binary", "-inform", "DER", "-purpose", "timestampsign",
         "-no-CApath", "-no-CAstore", "-CAfile", str(trusted), "-signer", str(signer)],
        input=token, capture_output=True, timeout=30)
    if result.returncode or hashlib.sha256(_certificate_der(signer)).hexdigest() != SECTIGO_SIGNER_DIGEST:
        raise ValueError("untrusted timestamp signer")


def verify_timestamp(data: bytes, folder: Path, *, tsa="freetsa") -> dict:
    digest = hashlib.sha256(data).hexdigest()
    root = _local(folder)
    query, response = _read(root/"request.tsq"), _read(root/"response.tsr")
    authority = _authority(tsa, root)
    with tempfile.TemporaryDirectory() as td:
        q, r = Path(td)/"query", Path(td)/"response"
        q.write_bytes(query)
        r.write_bytes(response)
        trusted = Path(td)/"trusted.pem"
        trusted.write_bytes(authority)
        args = ["-in", str(r), "-CAfile", str(trusted)]
        # OpenSSL 的验签入口会忽略尾随数据。要求整个文件严格对应这一份 DER 对象。
        if (_openssl("-query", "-in", str(q)) != query or
                _openssl("-reply", "-in", str(r)) != response):
            raise ValueError("timestamp encoding mismatch")
        # 核验签名、证书链、原始请求中的随机数及压缩包的实际摘要。
        _openssl("-verify", "-queryfile", str(q), *args)
        _openssl("-verify", "-digest", digest, *args)
        nonce = _nonce(_openssl("-query", "-in", str(q), "-text"))
        if nonce != _nonce(_openssl("-reply", "-in", str(r), "-text")):
            raise ValueError("timestamp nonce mismatch")
        if tsa == "sectigo":
            _verify_sectigo(r, trusted)
    report = dict(ok=True, status="verified", sha256=digest,
                  request_sha256=hashlib.sha256(query).hexdigest(),
                  response_sha256=hashlib.sha256(response).hexdigest(), ca_sha256=CA_DIGEST)
    if tsa == "sectigo":
        report.update(tsa=tsa, signer_sha256=SECTIGO_SIGNER_DIGEST, ca_sha256=SECTIGO_CA_DIGEST)
    return report


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(query, *, tsa="freetsa"):
    request = urllib.request.Request(SERVICES[tsa], data=query, headers={
        "Content-Type": "application/timestamp-query", "Accept": "application/timestamp-reply",
        "User-Agent": "cae-release-evidence"})
    with urllib.request.build_opener(_NoRedirect()).open(request, timeout=45) as response:
        if response.headers.get_content_type() != "application/timestamp-reply":
            raise ValueError("timestamp content type")
        data = response.read(1024 * 1024 + 1)
        if not 0 < len(data) <= 1024 * 1024:
            raise ValueError
        return data


def request_timestamp(archive: Path, directory: Path, *, tsa="freetsa"):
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
    authority = _authority(tsa)
    query = _openssl("-query", "-digest", sha, "-sha256", "-cert")
    with tempfile.TemporaryDirectory(dir=folder.parent) as td:
        temp = Path(td)
        names = ["request.tsq", "response.tsr", "verified.json"]
        if tsa == "sectigo":
            (temp/SECTIGO_CA_NAME).write_bytes(authority)
            names.insert(0, SECTIGO_CA_NAME)
        (temp/"request.tsq").write_bytes(query)
        _nonce(_openssl("-query", "-in", str(temp/"request.tsq"), "-text"))
        # 只提交本机刚生成的查询。任一服务失败时不切换收件方。
        reply = _post(query) if tsa == "freetsa" else _post(query, tsa=tsa)
        (temp/"response.tsr").write_bytes(reply)
        report = verify_timestamp(data, temp, tsa=tsa)
        (temp/"verified.json").write_text(json.dumps(report, sort_keys=True) + "\n", encoding="utf8")
        folder.mkdir(mode=0o700)
        for name in names:
            with (folder/name).open("xb") as stream:
                stream.write((temp/name).read_bytes())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("request", "verify"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--timestamp-dir", type=Path, required=True)
    parser.add_argument("--tsa", choices=tuple(SERVICES), default="freetsa", help="时间戳机构，默认 freetsa")
    args = parser.parse_args(argv)
    try:
        if args.action == "request":
            report = request_timestamp(args.archive, args.timestamp_dir, tsa=args.tsa)
        else:
            report = verify_timestamp(_read(args.archive, 64 * 1024 * 1024), args.timestamp_dir, tsa=args.tsa)
        print(json.dumps(report))
        return 0
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, http.client.HTTPException, subprocess.SubprocessError):
        print(json.dumps({"ok": False, "status": "timestamp_not_verified"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())

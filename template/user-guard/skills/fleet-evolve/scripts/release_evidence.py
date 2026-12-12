#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""核对正式发布及 Zenodo 归档。仅 collect 向指定仓外目录保存取证结果。"""
from __future__ import annotations

import argparse
from datetime import datetime
from fnmatch import fnmatchcase
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parents[1] / "cae-harness" / "scripts"
sys.path[:0] = [str(HERE), str(HARNESS)]
import release_gate as gate
from release_privacy import git, scan_file, scan_metadata, scan_text, snapshot

PROJECT = "Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness"
CONCEPT = "10.5281/zenodo.24293507"
GITHUB = "https://api.github.com/repos/" + PROJECT
ZENODO = "https://zenodo.org/api/records/"
MAX_ZIP = 64 * 1024 * 1024
MAX_TREE = 128 * 1024 * 1024


class EvidenceError(ValueError):
    """保存固定类别，错误报告不包含输入原文、路径或外部服务的响应体。"""


def _require(condition, category):
    if not condition:
        raise EvidenceError(category)


def _positive(value):
    return type(value) is int and value > 0


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _read(url, limit=4 * 1024 * 1024):
    headers = {"User-Agent": "cae-release-evidence"}
    if url.startswith(GITHUB + "/"):
        headers["Accept"] = "application/vnd.github+json"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
        token = os.environ.get("GH_TOKEN", "").strip()
        if token:
            headers["Authorization"] = "Bearer " + token
    else:
        _require(url.startswith(ZENODO), "unexpected_service")
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.build_opener(_NoRedirect()).open(request, timeout=45) as response:
        data = response.read(limit + 1)
    _require(len(data) <= limit, "response_too_large")
    return data


def _document(url):
    obj = json.loads(_read(url))
    _require(isinstance(obj, dict), "invalid_response")
    return obj


def _objects(repo, tag):
    ref = "refs/tags/" + tag
    raw = git(repo, "rev-parse", ref, ref + "^{commit}", ref + "^{tree}")
    tag_object, commit, tree = raw.decode("ascii").splitlines()
    _require(all(re.fullmatch("[0-9a-f]{40}", x) for x in (tag_object, commit, tree)),
             "invalid_git_objects")
    _require(not gate.verify_release_signatures(repo, commit, tag, tag_object),
             "untrusted_release_signature")
    _require(not scan_metadata(repo, commit) and not scan_metadata(repo, tag_object, tag=True),
             "privacy_check_failed")
    return tag_object, commit, tree


def _utc(text):
    _require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", text),
             "invalid_utc")
    return datetime.fromisoformat(text)


def _ci(commit, branch, published):
    run, jobs = gate.fetch_workflow_jobs(*PROJECT.split("/"), commit, branch, "ci.yml")
    _require(run["path"] == ".github/workflows/ci.yml" and run["head_branch"] == branch and
             all(_positive(run[k]) for k in ("run_id", "workflow_id", "run_attempt")), "wrong_workflow")
    expected = set(gate.DEFAULT_REQUIRED_MATRIX_JOBS)
    _require(len(jobs) == len(expected) and {job["name"] for job in jobs} == expected,
             "wrong_matrix")
    records = []
    for job in sorted(jobs, key=lambda row: row["name"]):
        _require(job["run_id"] == run["run_id"] and job["head_sha"] == commit and
                 _positive(job["id"]) and _positive(job["run_attempt"]) and
                 job["run_attempt"] <= run["run_attempt"] and job["status"] == "completed" and
                 job["conclusion"] == "success" and _utc(job["completed_at"]) <= published,
                 "wrong_job_evidence")
        records.append({k: job[k] for k in ("name", "id", "run_attempt", "completed_at", "conclusion")})
    return dict(run_id=run["run_id"], attempt=run["run_attempt"], workflow_id=run["workflow_id"],
                ref=branch, commit=commit, conclusion="success", jobs=records)


def _github(tag, tag_object, commit, tree):
    ref = _document(GITHUB + "/git/ref/tags/" + tag)
    _require(ref["ref"] == "refs/tags/" + tag and ref["object"]["type"] == "tag" and
             ref["object"]["sha"] == tag_object, "remote_tag_mismatch")
    signed = _document(GITHUB + "/git/tags/" + tag_object)
    _require(signed["sha"] == tag_object and signed["tag"] == tag and
             signed["object"]["type"] == "commit" and signed["object"]["sha"] == commit and
             signed["verification"]["verified"] is True, "remote_tag_unverified")
    revision = _document(GITHUB + "/commits/" + commit)
    _require(revision["sha"] == commit and revision["commit"]["tree"]["sha"] == tree and
             revision["commit"]["verification"]["verified"] is True, "remote_commit_unverified")
    release = _document(GITHUB + "/releases/tags/" + tag)
    _require(release["tag_name"] == tag and release["target_commitish"] == commit and
             _positive(release["id"]) and release["immutable"] is True and
             release["draft"] is False and release["prerelease"] is False, "release_mismatch")
    published = _utc(release["published_at"])
    for key in ("name", "body"):
        _require(isinstance(release[key], str) and release[key].strip(), "missing_release_notes")
        _require(not scan_text("release." + key, release[key]), "privacy_check_failed")
    main, tagged = _ci(commit, "main", published), _ci(commit, tag, published)
    _require(main["run_id"] != tagged["run_id"] and main["workflow_id"] == tagged["workflow_id"] and
             len({j["id"] for j in main["jobs"] + tagged["jobs"]}) == 2 * len(main["jobs"]),
             "mixed_workflows")
    return dict(release_id=release["id"], immutable=True, published_at=release["published_at"],
                notes_sha256=_sha(_json_bytes([release["name"], release["body"]])),
                main=main, tag_run=tagged)


def _zenodo(tag, record):
    url = ZENODO + record
    doc = _document(url)
    doi = "10.5281/zenodo." + record
    _require(str(doc["id"]) == record and doc["metadata"]["version"] == tag and
             doc["doi"] == doi and doc["conceptdoi"] == CONCEPT and doi != CONCEPT,
             "wrong_doi_or_version")
    key = PROJECT + "-" + tag + ".zip"
    _require(isinstance(doc["files"], list) and len(doc["files"]) == 1, "wrong_artifact_count")
    file = doc["files"][0]
    download = url + "/files/" + key + "/content"
    _require(file["key"] == key and file["links"]["self"] == download and
             _positive(file["size"]) and file["size"] <= MAX_ZIP, "wrong_zenodo_file")
    data = _read(download, MAX_ZIP)
    method, _, digest = file["checksum"].partition(":")
    _require(len(data) == file["size"] and method in ("md5", "sha256") and
             hashlib.new(method, data, usedforsecurity=False).hexdigest() == digest,
             "zenodo_checksum_mismatch")
    deposit = doc.get("swh")
    _require(deposit is None or isinstance(deposit, dict), "swh_mismatch")
    swhid = deposit.get("swhid") if deposit is not None else None
    _require(swhid is None or isinstance(swhid, str), "swh_mismatch")
    return dict(record_id=int(record), doi=doi, conceptdoi=CONCEPT, size=len(data),
                checksum=file["checksum"], sha256=_sha(data)), data, swhid


def _allows_crlf(path, blobs):
    if path != "install.ps1":
        return False
    # 只接受此仓当前的根目录规则。遇到后续匹配的覆盖项须重新审查。
    rules = blobs.get(".gitattributes", b"").decode("utf-8").splitlines()
    for line in reversed(rules):
        fields = line.split()
        if fields and fnmatchcase(path, fields[0].lstrip("/")):
            return fields == ["*.ps1", "text", "eol=crlf"]
    return False


def _archive(data, tag_object, blobs):
    """只在内存中核对完整 ZIP。根目录绑定签名标签对象，无需解压到磁盘。"""
    prefix = PROJECT.replace("/", "-") + "-" + tag_object[:7]
    dirs = {""} | {str(p) for name in blobs for p in Path(name).parents if str(p) != "."}
    dirs = {s.replace("\\", "/") for s in dirs}
    seen, git_hashes, zip_hashes, crlf = set(), {}, {}, []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        _require(not scan_file("zip.comment", archive.comment), "privacy_check_failed")
        entries = archive.infolist()
        _require(len(entries) <= len(blobs) + len(dirs) and
                 sum(row.file_size for row in entries) <= MAX_TREE, "unsupported_zip_size")
        for row in entries:
            # ZIP 的本地头和中央目录各自含有 extra 字段。仅接受 Git 使用的
            # 扩展修改时间，避免未知的归档工具写入账户或其他私人元数据。
            head = data[row.header_offset:row.header_offset + 30]
            _require(len(head) == 30 and head[:4] == b"PK\x03\x04", "unsafe_zip_entry")
            start = row.header_offset + 30 + int.from_bytes(head[26:28], "little")
            extra_size = int.from_bytes(head[28:30], "little")
            _require(extra_size == len(row.extra) and data[start:start + extra_size] == row.extra
                     and (not row.extra or (len(row.extra) == 9 and row.extra[:5] == b"UT\x05\x00\x01")),
                     "privacy_check_failed")
            if row.comment:
                _require(not scan_file("entry.comment", row.comment), "privacy_check_failed")
            name = row.filename.removesuffix("/")
            root, _, path = name.partition("/")
            mode = stat.S_IFMT(row.external_attr >> 16)
            _require(root == prefix and name.casefold() not in seen and
                     row.orig_filename == row.filename and "\\" not in name and ":" not in name and
                     all(part and not part.endswith((".", " ")) for part in name.split("/")) and
                     mode in (0, stat.S_IFDIR if row.is_dir() else stat.S_IFREG), "unsafe_zip_entry")
            seen.add(name.casefold())
            if row.is_dir():
                _require(path in dirs and not row.file_size, "unexpected_zip_directory")
                continue
            _require(path in blobs, "unexpected_zip_file")
            raw = archive.read(row)
            original = blobs[path]
            git_hashes[path], zip_hashes[path] = _sha(original), _sha(raw)
            if raw != original:
                _require(_allows_crlf(path, blobs) and
                         b"\r" not in original and raw == original.replace(b"\n", b"\r\n"),
                         "archive_drift")
                crlf.append(dict(path=path, git_sha256=git_hashes[path], zip_sha256=zip_hashes[path]))
            _require(not scan_file(path, raw), "privacy_check_failed")
    _require(git_hashes.keys() == blobs.keys(), "missing_zip_file")
    return dict(files=len(git_hashes), git_manifest_sha256=_sha(_json_bytes(git_hashes)),
                zip_manifest_sha256=_sha(_json_bytes(zip_hashes)), crlf=crlf)


def _timestamp(data, directory, tsa="freetsa"):
    from archive_tsa import verify_timestamp
    try:
        result = (verify_timestamp(data, directory) if tsa == "freetsa"
                  else verify_timestamp(data, directory, tsa=tsa))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise EvidenceError("timestamp_failed") from exc
    _require(result["ok"] is True and result["status"] == "verified" and result["sha256"] == _sha(data),
             "timestamp_failed")
    stamp = dict(status="verified", sha256=result["sha256"])
    required = ("request_sha256", "response_sha256", "ca_sha256")
    if tsa == "sectigo":
        required += ("signer_sha256",)
        _require(result.get("tsa") == tsa and all(k in result for k in required), "timestamp_failed")
        stamp["tsa"] = tsa
    for key in required:
        if key in result:
            _require(re.fullmatch("[0-9a-f]{64}", result[key]), "timestamp_failed")
            stamp[key] = result[key]
    return stamp


def verify(repo, tag, record):
    _require(re.fullmatch(r"V[0-9]+\.[0-9]+\.[0-9]+", tag) and re.fullmatch(r"[1-9][0-9]{0,15}", record),
             "invalid_identifier")
    _require(not scan_text("identifier", tag + "\n" + record), "privacy_check_failed")
    tag_object, commit, tree = _objects(repo, tag)
    github = _github(tag, tag_object, commit, tree)
    zenodo, data, swhid = _zenodo(tag, record)
    archive = _archive(data, tag_object, dict(snapshot(repo, tree)))
    report = dict(repository=PROJECT, tag=tag, tag_object=tag_object, commit=commit, tree=tree,
                  signatures_verified=True, **github, zenodo=zenodo, archive=archive)
    # 只在原始 ZIP 与 Git 一致后查询已有存档。未公布标识时不向 SWH 发请求。
    if swhid is None:
        deposit = {"status": "pending"}
    else:
        from software_heritage import verify_deposit
        deposit = verify_deposit(swhid, data, conceptdoi=CONCEPT, tag_object=tag_object)
        _require(deposit.get("status") in ("verified", "pending", "unavailable"), "swh_mismatch")
        if deposit["status"] == "verified":
            _require(deposit["swhid"] == swhid and deposit["verified_files"] == archive["files"],
                     "swh_mismatch")
    return report, data, deposit


def _local(value):
    _require(value and not str(value).replace("\\", "/").startswith("//"), "unsafe_path")
    path = Path(value).expanduser().absolute()
    _require(".." not in path.parts and not any(gate._is_link(item) for item in (path, *path.parents)),
             "unsafe_path")
    return path.resolve()


def _store(folder, repo, report, data, stamp, deposit):
    """已验证的同一制品重复取证时复用相同字节，不覆盖旧档或经链接写入。"""
    _require(not folder.is_relative_to(repo) and not folder.is_relative_to(HERE.parents[4]),
             "output_inside_repository")
    _require(_local(folder) == folder, "unsafe_path")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stem = report["tag"] + "-" + str(report["zenodo"]["record_id"])
    files = {".zip": data, ".json": _json_bytes(report)}
    # 历史报告的字节保持稳定，延迟收录时仅增加一份独立凭证。
    if deposit["status"] == "verified":
        files[".swh.json"] = _json_bytes(dict(**deposit, tag=report["tag"], commit=report["commit"],
                                              doi=report["zenodo"]["doi"], archive_sha256=_sha(data)))
    if stamp["status"] == "verified":
        suffix = ".sectigo.timestamp.json" if stamp.get("tsa") == "sectigo" else ".timestamp.json"
        files[suffix] = _json_bytes(stamp)
    pending = {}
    for suffix, payload in files.items():
        path = folder / (stem + suffix)
        _require(not gate._is_link(path), "unsafe_path")
        if path.exists():
            info = path.lstat()
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
                     info.st_size == len(payload) and path.read_bytes() == payload, "evidence_conflict")
        else:
            pending[path] = payload
    for path, payload in pending.items():
        fd, name = tempfile.mkstemp(dir=folder, prefix=".evidence-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(name, path)
        finally:
            os.unlink(name)
    return "saved" if pending else "unchanged"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise EvidenceError("invalid_arguments")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["history"]:
        from history_privacy import main as history
        return history(args[1:])
    if args[:1] == ["audit"]:
        from release_audit import main as audit
        return audit(args[1:])
    parser = _Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("audit", help="核对公开资产与来源声明")
    commands.add_parser("history", help="只读检查 Git 历史邮箱及单版传播范围")
    for cmd in ("verify", "collect"):
        sub = commands.add_parser(cmd, allow_abbrev=False)
        sub.add_argument("--repo", default=".")
        sub.add_argument("--tag", required=True)
        sub.add_argument("--record", required=True, help="Zenodo 版本记录编号")
        sub.add_argument("--timestamp-dir", help="可选的 RFC 3161 凭证目录")
        sub.add_argument("--tsa", choices=("freetsa", "sectigo"), help="核验指定签发机构，默认 freetsa")
        sub.add_argument("--require-swh", action="store_true", help="尚未收录或暂不可核时返回 3")
        if cmd == "collect":
            sub.add_argument("--output", required=True, help="仓库之外的本地证据目录")
    try:
        ns = parser.parse_args(args)
        _require(ns.tsa is None or ns.timestamp_dir, "invalid_arguments")
        root = _local(ns.repo)
        report, data, deposit = verify(root, ns.tag, ns.record)
        if ns.require_swh and deposit["status"] != "verified":
            print(json.dumps(dict(ok=False, category="swh_" + deposit["status"],
                                  software_heritage=deposit)))
            return 3
        stamp = (_timestamp(data, _local(ns.timestamp_dir), ns.tsa or "freetsa")
                 if ns.timestamp_dir else {"status": "not_checked"})
        storage = (_store(_local(ns.output), root, report, data, stamp, deposit)
                   if ns.command == "collect" else "read_only")
        print(json.dumps(dict(ok=True, **report, timestamp=stamp, software_heritage=deposit,
                              storage=storage), ensure_ascii=False))
        return 0
    except EvidenceError as exc:
        category = str(exc)
    except urllib.error.HTTPError as exc:
        category = "record_unavailable" if exc.code == 404 else "service_error"
    except gate.WorkflowGateError:
        category = "workflow_not_verified"
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, EOFError,
            subprocess.SubprocessError, http.client.HTTPException, zipfile.BadZipFile, zlib.error):
        category = "verification_failed"
    print(json.dumps(dict(ok=False, category=category)))
    return {"invalid_arguments": 2, "invalid_identifier": 2, "record_unavailable": 3}.get(category, 1)


if __name__ == "__main__":
    raise SystemExit(main())

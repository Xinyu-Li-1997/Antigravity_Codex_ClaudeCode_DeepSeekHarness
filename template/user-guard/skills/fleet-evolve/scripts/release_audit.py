# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""从 Git 索引或指定提交检查发布资料，不读取工作区私有配置。"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cae-harness/scripts"))
from release_privacy import git, private_identity, scan_file, scan_metadata, scan_text, snapshot, violation


def dco(author: str, message: str) -> bool:
    """由 Git 识别消息末尾的尾注，按原始作者身份完全匹配。"""
    if not re.fullmatch(r"[^\r\n<>]+ <[a-zA-Z0-9_.+-]+@users\.noreply\.github\.com>", author):
        return False
    trailers = git(Path(__file__).parent, "interpret-trailers", "--parse", raw=message.encode())
    for line in trailers.decode().splitlines():
        name, sep, value = line.partition(":")
        if sep and name.lower() == "signed-off-by" and value.strip() == author:
            return True
    return False


def asset_errors(policy, name, data):
    exception = policy["excluded_from_project_license"].get(name)
    if exception:
        valid = hashlib.sha256(data).hexdigest() == exception["sha256"]
    elif name == "NOTICE":
        valid = b"Xinyu Li (Xinyu-Li-1997)" in data and b"Copyright" in data
    elif name.endswith(tuple(policy["source_extensions"])):
        head = b"\n".join(data.splitlines()[:6])
        valid = bool(re.search(rb"Copyright\s+20\d\d", head)) and b"SPDX-License-Identifier: Apache-2.0" in head
    else:
        valid = name in policy["project_files"]
    return [] if valid else [violation("asset_license", name)]


def history_errors(ledger, files=None):
    def positive(v):
        return type(v) is int and v > 0

    def invalid():
        return [violation("history_mismatch", ".timestamps/release-evidence.json")]

    try:
        rows = ledger["versions"]
        # 固定首次核齐的历史证据，后续发布只追加。任何勘误须单独评审。
        baseline = json.dumps(rows[:47], sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(baseline).hexdigest() != "c63b3adf2f36d524785039e493e14a0792ef7a3ef39813bddd5f10bf83ef6ef2":
            return invalid()
        latest = json.dumps(rows[:48], sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(latest).hexdigest() != "ea1183c926764a9f277fd3a097b7a648ca9e8d95c509b5b68ad87f42e7913f83":
            return invalid()
        if (ledger["through"] != rows[-1]["tag"] or len({r["tag"] for r in rows}) != len(rows)
                or ledger["workflow"] != ".github/workflows/ci.yml"
                or ledger["repository"] != "Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness"):
            return invalid()
        for row in rows:
            if not all(re.fullmatch("[a-f0-9]{40}", row[k]) for k in ("commit", "tree", "tag_object")):
                return invalid()
            if not re.fullmatch(r"V\d+\.\d+\.\d+", row["tag"]):
                return invalid()
            if row["release_id"] is not None:
                if not positive(row["release_id"]) or type(row["immutable"]) is not bool:
                    return invalid()
                datetime.datetime.strptime(row["published_at"], "%Y-%m-%dT%H:%M:%SZ")
            for job in (row["main"], row["tag_run"]):
                if job is not None and not (positive(job["run_id"]) and positive(job["attempt"])
                                             and job["conclusion"] in {"success", "failure", "cancelled"}):
                    return invalid()
            a = row["archive"]
            if a is not None and not (re.fullmatch(r"10\.5281/zenodo\.\d+", a["doi"])
                                      and re.fullmatch("[a-f0-9]{64}", a["sha256"])
                                      and positive(a["size"]) and positive(a["file_count"])
                                      and not (a["added"] or a["missing"] or a["changed"])):
                return invalid()
            if "software_heritage" in row:
                swh = row["software_heritage"]
                path = ledger["repository"].replace("/", "-") + "-" + row["tag_object"][:7]
                pattern = (r"swh:1:dir:[a-f0-9]{40};origin=https://doi\.org/10\.5281/zenodo\.24293507;"
                           r"visit=swh:1:snp:[a-f0-9]{40};anchor=swh:1:rel:[a-f0-9]{40};path=" + re.escape(path))
                if (not a or not row["release_id"] or not re.fullmatch(pattern, swh["swhid"])
                        or swh["source"] != "zenodo" or swh["compared_to"] != "archive"
                        or not positive(swh["verified_files"]) or swh["verified_files"] != a["file_count"]
                        or swh["checks"] != ["path", "size", "sha1_git", "sha256"]):
                    return invalid()
            stamp = row.get("timestamp")
            if stamp is not None:
                if (not a or not row["release_id"] or stamp["tsa"] not in {"freetsa", "sectigo"}
                        or stamp["archive_sha256"] != a["sha256"]
                        or datetime.datetime.strptime(stamp["issued_at"], "%Y-%m-%dT%H:%M:%SZ")
                        < datetime.datetime.strptime(row["published_at"], "%Y-%m-%dT%H:%M:%SZ")):
                    return invalid()
                for name in ("request.tsq", "response.tsr"):
                    digest = stamp[name.split(".")[0] + "_sha256"]
                    if not re.fullmatch("[a-f0-9]{64}", digest):
                        return invalid()
                    if files is not None:
                        raw = files[f".timestamps/{row['tag']}/{name}"]
                        if hashlib.sha256(raw).hexdigest() != digest:
                            return invalid()
    except (KeyError, ValueError, TypeError, IndexError):
        return invalid()
    return []


def audit_files(files):
    issues = []
    policy = json.loads(files["asset-licenses.json"])
    if (policy["schema"] != 1 or policy["project_license"] != "Apache-2.0" or policy["attribution"] != "NOTICE"
            or policy["source_extensions"] != [".py", ".lean", ".ps1", ".sh"]
            or policy["excluded_from_project_license"]["LICENSE"]["sha256"]
            != "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"):
        issues.append(violation("policy", "asset-licenses.json"))
    inventory = policy["project_files"] + list(policy["excluded_from_project_license"]) + ["NOTICE"]
    if len(inventory) != len(set(inventory)) or set(inventory) != {
            n for n in files if not n.endswith(tuple(policy["source_extensions"]))}:
        issues.append(violation("inventory_mismatch", "asset-licenses.json"))
    for name, data in files.items():
        problems = scan_file(name, data)
        issues.extend(problems or asset_errors(policy, name, data))
    issues.extend(history_errors(json.loads(files[".timestamps/release-evidence.json"]), files))
    if ".zenodo.json" in files or not all(b"10.5281/zenodo.24293507" in files[n]
                                         for n in ("README.md", "CITATION.cff")):
        issues.append(violation("citation_metadata", "CITATION.cff"))
    return issues


def audit_range(repo, base, head, *, require_dco):
    for oid in (base, head):
        if not re.fullmatch("[0-9a-f]{40}", oid):
            raise ValueError("object id")
    changes = git(repo, "rev-list", base + ".." + head).decode().splitlines()
    if not changes or len(changes) > 2048:
        raise ValueError("missing or excessive range")
    issues = []
    # 中间提交里的泄露即使在最后一笔删除，仍能从公开 Git 历史读到。
    seen = set()
    for sha in changes:
        issues.extend(scan_metadata(repo, sha))
        for name, data in snapshot(repo, sha, seen=seen):
            issues.extend(scan_file(name, data))
        if require_dco:
            author, msg = git(repo, "show", "-s", "--format=%an <%ae>%x00%B", sha).decode().split("\0", 1)
            if not dco(author, msg):
                issues.append(violation("missing_author_signoff", "commit"))
    return issues


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--ref", default=":", help="默认检查暂存区，或指定 HEAD、完整提交")
    parser.add_argument("--base", help="新增提交范围的基线 SHA")
    parser.add_argument("--require-dco", action="store_true")
    parser.add_argument("--message-file", action="append", default=[], help="额外检查拟用提交、标签或发布说明")
    args = parser.parse_args(argv)
    try:
        repo = Path(args.repo).resolve(strict=True)
        if args.ref not in (":", "HEAD") and not re.fullmatch("[a-f0-9]{40}", args.ref):
            raise ValueError("invalid reference")
        if (args.require_dco and not args.base) or (args.base and args.ref == ":"):
            raise ValueError("missing range")
        ref = args.ref
        if ref != ":":
            ref = git(repo, "rev-parse", "--verify", ref + "^{commit}").decode().strip()
        files = dict(snapshot(repo, ref))
        issues = audit_files(files)
        if args.base:
            issues += audit_range(repo, args.base, ref, require_dco=args.require_dco)
        elif ref != ":":
            issues += scan_metadata(repo, ref)
        else:
            for ident in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
                raw = git(repo, "var", ident).rstrip(b"\n")
                if private_identity(raw):
                    issues.append(violation("email", ident))
                else:
                    issues += scan_text(ident, raw.decode())
        for i, item in enumerate(args.message_file):
            text = sys.stdin.read() if item == "-" else Path(item).read_text(encoding="utf-8-sig")
            issues += scan_text(f"message/{i}", text)
        print(json.dumps({"ok": not issues, "files": len(files), "violations": issues}, ensure_ascii=False))
        return 1 if issues else 0
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
        print(json.dumps({"ok": False, "category": "incomplete_audit"}))
        return 2


if __name__ == "__main__":
    sys.exit(main())

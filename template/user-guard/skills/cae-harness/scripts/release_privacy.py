# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""发布前只读检查。只报告位置与类别，任何命中均不返回匹配正文。"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import unicodedata
from pathlib import Path
from urllib.parse import unquote

CSC_DIGESTS = frozenset({
    "08c814e60e0ad98a390a755deee563523ed310f4d75ac9762c8616f0c0630ed0",
    "b464e7f83b2b8d067ddc7911875d4ab8ada7042b5a3db5269cd5c74b7af0d139",
})
_TEST = "tests/test_e2e_integration.py"
_DISCLOSURE = re.compile(r"\d{12}|留金选\[\d{4}\]\d+号")
_HOME = re.compile(r"(?:[A-Za-z]:|/mnt/[a-z])?[/\\]{1,2}(?:home|users)[/\\]{1,2}([\w.-]+)", re.I)
_PLACEHOLDERS = set("... user username yourname example alice bob charlie public default test mock fixture guest sample runner developer".split())
_EMAIL = re.compile(r"[\w.+-]{1,100}@([a-z0-9.-]+\.[a-z]{2,})\b", re.I | re.ASCII)
_DOMAINS = {"example.com", "example.org", "example.net", "example.invalid", "users.noreply.github.com", "noreply.github.com"}
PUBLIC_BOT_EMAILS = frozenset("noreply" + "@" + host for host in ("github.com", "anthropic.com"))
_PRIVATE = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\..*)?|fleet_profile\.local\.json|\.credentials\.ya?ml|\.ssh|"
    r"\.(?:codex|claude|gemini|dsh)|\.cae|\.agents|cc-switch\.db|id_(?:rsa|ed25519)|"
    r"[^/]*(?:合同|协议原件|发票|账单|任务书|\.pfx|\.key|\.p12|\.sqlite3?|\.jsonl))(?:/|$)"
)
_PATTERNS = {
    "credential": re.compile(
        r"(?:\b(?:sk-|hf_|glpat-)[A-Za-z0-9_-]{20,}|\bAIza[\w-]{30,}|"
        r"\b(?:gh[pousr]_\w{24,}|github_pat_\w{32,}|AKIA[A-Z0-9]{16})|"
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----|https?://[^/\s:@]+:[^/\s@]+@|"
        r"(?i:\b(?:access_token|refresh_token|api[_-]?key|password|private_key|client_secret|auth_token|id_token|token)"
        r"['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9_.+-]{20,}(?![A-Za-z0-9_.+(-])|Bearer\s+[\w.-]{24,}))"),
    "private_network": re.compile(
        r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))"
        r"(?:\.\d{1,3}){2}\b|(?i:\b(?:fd[0-9a-f]{2}|fe80):[0-9a-f:]{2,}\b)"),
    "contact": re.compile(r"(?<![\w.])1[3-9]\d{9}(?![\w.])|(?:\+\d{1,3}[- ])\d{2,4}[- ]\d{3,4}[- ]\d{4}\b|"
                          r"(?i:(?:家庭住址|住址|通信地址|联系电话|手机号|手机号码|身份证号|passport number|phone number)\s*[:=]\s*\S+)"),
    "identity": re.compile(r"(?<![\da-fA-F])\d{6}(?:19|20)\d{9}[\dXx](?![\da-fA-F])|"
                           r"(?:学号|工号|证件号|护照号)\s*[:=]?\s*[`'\"]?[a-zA-Z0-9-]{6,}"),
    "fingerprint": re.compile(
        r"(?i:\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b|"
        r"\b(?:hostname|computername|serial_number|device_id)[\"']?\s*[:=]\s*[\"']?[\w.-]*-[\w.-]+|"
        r"\b(?:RTX|GTX|OMEN|Core i[3579]-|Xeon)\s*[A-Za-z]?\d{2,5}[a-z]?\b|"
        r"\b(?:[a-f\d]{2}:){5}[a-f\d]{2}\b)"),
}


def violation(category, item):
    return {"category": category, "item": item, "reason": "请在本机核查，未输出原文"}


def _categories(text):
    found = {kind for kind, pattern in _PATTERNS.items() if pattern.search(text)}
    if any(m[1].lower() not in _DOMAINS and m[0].lower() not in PUBLIC_BOT_EMAILS
           for m in _EMAIL.finditer(text)):
        found.add("email")
    if any(m[1].lower() not in _PLACEHOLDERS for m in _HOME.finditer(text)):
        found.add("home_directory")
    return found


def _digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def _scan_csc(name, source):
    """只豁免首页致谢和既有两项等值断言中的原始字串。"""
    seen = set()
    section = False
    for line in source.splitlines():
        if name == "README.md" and line.startswith("#"):
            section = line == "### 1. 资助致谢"
        if name == _TEST and line.startswith("    def "):
            section = line == "    def test_45_workspace_mode_guard_grounding_gate_and_csc_funding(self) -> None:"
        for match in _DISCLOSURE.finditer(line):
            val = match[0]
            digest = _digest(val)
            if digest not in CSC_DIGESTS:
                continue
            label = "学号" if val.isdigit() else "批准文号"
            allowed = ((name == "README.md" and "国家留学基金管理委员会" in line
                        and f"{label} `{val}`" in line) or
                       (name == _TEST and line == f'        self.assertIn("{val}", readme_text)'))
            if not (section and allowed) or digest in seen:
                return False
            seen.add(digest)
    return name not in {"README.md", _TEST} or seen == CSC_DIGESTS


def scan_text(location: str, text: str) -> list[dict]:
    name = unicodedata.normalize("NFKC", unquote(location)).replace("\\", "/")
    if (_PRIVATE.search(name) or _categories(name) or any(ord(c) < 32 for c in name)
            or not _scan_csc("", name) or name.startswith("/") or re.match("^[A-Za-z]:", name)):
        return [violation("private_filename", "file-" + _digest(location)[:12])]
    # 使用统一字符形式核对正文中的路径与标识。
    content = unicodedata.normalize("NFKC", text).translate({0x200B: None, 0xFEFF: None})
    if re.search(r"%[0-9A-Fa-f]{2}", content):
        content = unquote(content, errors="replace")
    issues = []
    if not _scan_csc(name, content) or (name in {"README.md", _TEST} and not _scan_csc(name, text)):
        issues.append(violation("funding_identifier", name))
    if name == "README.md":
        content = _DISCLOSURE.sub(lambda m: "" if _digest(m[0]) in CSC_DIGESTS else m[0], content)
    # 旧测试的两行合成反例按路径和完整行摘要核对，改动或复制不继承例外。
    fixture = {
        "tests/test_claude_and_router_offline.py": "d3288d71161e815cf4cc90cf8ec2d09ad78fc1c39a4e4e6cae5b343b1f580a02",
        "tests/test_v60_challenge_probes_offline.py": "4e808297a3d6e6e24152fccf870e996fbd6543ca679016506d8b90fde208e926",
    }.get(name)
    if fixture:
        for line in content.splitlines():
            if _digest(line) == fixture:
                content = content.replace(line, "", 1)
                break
    for kind in sorted(_categories(content)):
        issues.append(violation(kind, name))
    return issues


def private_identity(raw: bytes) -> bool:
    """署名可含单段本地域名，不能只依赖检测普通文本的邮箱模式。"""
    match = re.fullmatch(rb".* <([^<>]*)> -?\d+ [+-]\d{4}", raw)
    if not match:
        raise ValueError("invalid Git identity")
    addr = match[1].decode("utf-8", "replace").lower()
    if addr in PUBLIC_BOT_EMAILS:
        return False
    email = _EMAIL.fullmatch(addr)
    return not email or email[1] not in _DOMAINS


def git(repo, *args, raw=None):
    args = ["git", "--no-replace-objects", "--no-optional-locks", "-C", str(repo), *args]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # 仅查询拟用署名时保留 Git 的显式身份覆盖，绝不继承目录、索引和命令配置。
    if args[-2:] in (["var", "GIT_AUTHOR_IDENT"], ["var", "GIT_COMMITTER_IDENT"]):
        for who in ("AUTHOR", "COMMITTER"):
            for key in ("NAME", "EMAIL"):
                var = f"GIT_{who}_{key}"
                if var in os.environ:
                    env[var] = os.environ[var]
    return subprocess.run(args, input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env=env, timeout=45, check=True).stdout


def snapshot(repo: Path, ref: str, *, seen=None):
    """检查索引或不可变对象，拒绝链接、子模块、冲突及截断对象。"""
    index = ref == ":"
    rows = git(repo, "ls-files", "--stage", "-z") if index else git(repo, "ls-tree", "-rz", ref)
    if not rows:
        return
    objects = []
    for row in rows.rstrip(b"\0").split(b"\0"):
        attrs, name = row.split(b"\t", 1)
        mode, a, b = attrs.split()
        if mode not in (b"100644", b"100755") or (b != b"0" if index else a != b"blob"):
            raise ValueError("unsafe tree")
        entry = (name.decode("utf8"), a if index else b)
        if seen is not None:
            if entry in seen:
                continue
            seen.add(entry)
        objects.append(entry)
    if len(objects) > 10000:
        raise ValueError("object count")
    query = b"".join(obj + b"\n" for _, obj in objects)
    sizes = git(repo, "cat-file", "--batch-check=%(objectsize)", raw=query).splitlines()
    if sum(map(int, sizes)) > 64 * 1024 * 1024:
        raise ValueError("tree size")
    import io
    out = io.BytesIO(git(repo, "cat-file", "--batch", raw=query))
    for name, obj in objects:
        actual, kind, size = out.readline().split()
        data = out.read(int(size))
        if actual != obj or kind != b"blob" or len(data) != int(size) or out.read(1) != b"\n":
            raise ValueError("invalid blob")
        yield name, data


def scan_file(name, data):
    try:
        return scan_text(name, data.decode("latin1" if name.endswith((".tsq", ".tsr")) else "utf-8-sig"))
    except UnicodeError:
        return [violation("undecodable", "file-" + _digest(name)[:12])]


def scan_metadata(repo, sha, tag=False):
    kind = "tag" if tag else "commit"
    body = git(repo, "cat-file", kind, sha).decode()
    header, message = body.split("\n\n", 1)
    location = kind
    # 仅排除签名本体。commit 的 gpgsig 各续行都有缩进。
    header = re.sub(r"(?m)^gpgsig(?:-sha256)? [^\n]*(?:\n [^\n]*)*", "", header)
    for field in header.splitlines():
        key, _, identity = field.partition(" ")
        if key in {"author", "committer", "tagger"} and private_identity(identity.encode("utf-8")):
            return [violation("email", location)]
    return scan_text(location, header + "\n\n" + message)


def audit_release(repo, head_sha, tag, stage):
    try:
        issues = scan_metadata(repo, head_sha)
        for name, data in snapshot(repo, head_sha):
            issues.extend(scan_file(name, data))
        if stage in ("push_tag", "release_create"):
            obj = git(repo, "rev-parse", "--verify", "refs/tags/" + tag).decode().strip()
            issues.extend(scan_metadata(repo, obj, tag=True))
        return issues
    except (ValueError, OSError, subprocess.SubprocessError):
        return [violation("privacy_check_incomplete", "git")]

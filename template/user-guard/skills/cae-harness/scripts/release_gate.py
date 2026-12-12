#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""release_gate.py - 确定性发版与标签不可变硬门禁（纯 Python 3.11+ 标准库）。

打标签或发布 Release 前强制核验：
1. 本地 Git 工作树干净且未处于 merge/rebase/cherry-pick 半态；
2. 上游正式发版核对三处版本、两处日期、公开内容和外部信任文件认可的 SSH 签名。
3. 创建阶段检查标签未占用，推送和发布阶段核对既有本地与远端标签对象及其直接目标；
4. 本地 HEAD 提交哈希与远端目标分支 refs/heads/<branch> 精确一致；
5. 远端 GitHub Actions 在该精确 HEAD SHA 下所有必选跨平台矩阵作业已完成且全部 conclusion == "success"
   正式创建上游 Release 时另查标签 push 工作流。每次只在同一运行内补齐重跑作业。
"""

from __future__ import annotations

import argparse
from datetime import date
import json
import os
import re
import runpy
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_REQUIRED_MATRIX_JOBS: Tuple[str, ...] = (
    "Verify (ubuntu-latest, Python 3.11)",
    "Verify (ubuntu-latest, Python 3.12)",
    "Verify (ubuntu-latest, Python 3.13)",
    "Verify (windows-latest, Python 3.11)",
    "Verify (windows-latest, Python 3.12)",
    "Verify (windows-latest, Python 3.13)",
)

_GIT_HALF_STATE_MARKERS = ("MERGE_HEAD", "REBASE_HEAD", "rebase-apply", "rebase-merge", "CHERRY_PICK_HEAD", "BISECT_LOG")


def _is_link(path: Path) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(isinstance(attrs, int) and (attrs & reparse_flag))


def _clean_git_env() -> Dict[str, str]:
    env = dict(os.environ)
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        env.pop(k, None)
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", LC_ALL="C")
    return env


def _run_git(repo: Path, args: Sequence[str], *, timeout: int = 20) -> Tuple[int, str, str]:
    proc = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.quotepath=false", "-C", str(repo), *args],
        env=_clean_git_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def parse_github_owner_repo(remote_url: str) -> Optional[Tuple[str, str]]:
    """从 HTTPS 或 SSH GitHub 远端 URL 提取 (owner, repo)。"""
    raw = (remote_url or "").strip()
    m = re.match(r"^(?:https?://github\.com/|git@github\.com:|ssh://git@github\.com/)([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", raw, re.I)
    if not m:
        return None
    return m.group(1), m.group(2)


def _parse_next_link(link_header: str) -> Optional[str]:
    if not link_header:
        return None
    for part in link_header.split(","):
        segs = [s.strip() for s in part.split(";")]
        if len(segs) >= 2 and segs[0].startswith("<") and segs[0].endswith(">"):
            if any(s.lower() == 'rel="next"' for s in segs[1:]):
                return segs[0][1:-1]
    return None


def _github_json(url: str, timeout: int):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "user-guard-release-gate",
               "X-GitHub-Api-Version": "2022-11-28"}
    req = urllib.request.Request(url, headers=headers)
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if token:
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if hasattr(resp, "geturl") and resp.geturl() != url:
            raise ValueError("GitHub API 响应地址已改变")
        return json.load(resp), _parse_next_link(resp.headers.get("Link") or "")


def _github_pages(url: str, key: str, *, timeout: int):
    rows = []
    endpoint = urllib.parse.urlsplit(url)
    seen = set()
    expected_count = None
    while url:
        page = urllib.parse.urlsplit(url)
        if (url in seen or len(seen) >= 20 or page.scheme != "https" or page.netloc != "api.github.com"
                or page.path != endpoint.path):
            raise ValueError("GitHub API 分页不完整或端点改变")
        seen.add(url)
        doc, url = _github_json(url, timeout)
        items = doc.get(key) if isinstance(doc, dict) else None
        count = doc.get("total_count") if isinstance(doc, dict) else None
        if not isinstance(items, list) or not all(isinstance(x, dict) for x in items) or type(count) is not int:
            raise ValueError(f"无效的 GitHub {key} 分页数据")
        if expected_count is not None and expected_count != count:
            raise ValueError(f"读取 {key} 时记录数发生变化")
        expected_count = count
        rows.extend(items)
    if len(rows) != expected_count:
        raise ValueError(f"GitHub {key} 未读完所有记录")
    return rows


def _aggregate_latest_check_runs(check_runs, expected_sha):
    """仅在同一工作流运行内按作业名取最新尝试，兼容旧离线夹具。"""
    latest = {}
    mismatches = []
    run_id = max((int(row.get("run_id") or 0) for row in check_runs), default=0)
    for row in check_runs:
        if int(row.get("run_id") or 0) != run_id:
            continue
        name = str(row.get("name") or "").strip()
        if not name or row.get("head_sha") != expected_sha:
            mismatches.append(name or "<unnamed>")
            continue
        rank = (int(row.get("run_attempt") or 1), int(row.get("id") or 0))
        if name not in latest or rank > latest[name][0]:
            latest[name] = (rank, row)
    return {name: item[1] for name, item in latest.items()}, mismatches


class WorkflowGateError(ValueError):
    def __init__(self, category: str, message: str):
        super().__init__(message)
        self.category = category


def fetch_workflow_jobs(owner: str, repo_name: str, head_sha: str, branch: str, workflow: str, *, timeout: int = 20):
    """核验指定仓库、工作流、分支和 SHA 的最新 push 运行，并读取该运行内的完整作业集。"""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.ya?ml", workflow):
        raise ValueError("workflow 必须是 .github/workflows 下的工作流文件名")
    slug = f"{owner}/{repo_name}"
    api = "https://api.github.com/repos/" + "/".join(urllib.parse.quote(x, safe="") for x in (owner, repo_name))
    query = urllib.parse.urlencode({"branch": branch, "head_sha": head_sha, "event": "push", "per_page": 100})
    url = f"{api}/actions/workflows/{workflow}/runs?{query}"
    path = f".github/workflows/{workflow}"

    def identity(row):
        if (not isinstance(row, dict) or row.get("head_sha") != head_sha or row.get("head_branch") != branch
                or row.get("event") != "push" or row.get("path") != path
                or not isinstance(row.get("repository"), dict)
                or str(row["repository"].get("full_name", "")).casefold() != slug.casefold()
                or any(type(row.get(k)) is not int or row[k] < 1
                       for k in ("id", "workflow_id", "run_number", "run_attempt"))):
            raise ValueError("GitHub Actions 运行与仓库、工作流、分支或提交不一致")
        return row["run_number"], row["id"], row["run_attempt"], row["workflow_id"]

    def newest_run():
        runs = _github_pages(url, "workflow_runs", timeout=timeout)
        if not runs and re.fullmatch(r"[Vv]\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", branch):
            # 有些端点的 branch 查询仅检索分支。按 SHA 查询后仍须逐项核对准确标签。
            params = urllib.parse.urlencode({"head_sha": head_sha, "event": "push", "per_page": 100})
            all_runs = _github_pages(f"{api}/actions/workflows/{workflow}/runs?{params}",
                                     "workflow_runs", timeout=timeout)
            runs = [row for row in all_runs if row.get("head_branch") == branch]
        if not runs:
            raise WorkflowGateError("no_ci_runs_found", "找不到该工作流在目标分支和 SHA 的 push 运行")
        run = max(runs, key=identity)
        if run.get("status") != "completed":
            raise WorkflowGateError("ci_job_pending", f"工作流 {run['id']} 尚未完成")
        if run.get("conclusion") != "success":
            raise WorkflowGateError("ci_job_not_green", f"工作流 {run['id']} 未通过")
        return run

    run = newest_run()
    rid, attempt = run["id"], run["run_attempt"]
    if attempt > 20:
        raise ValueError("重跑次数超出完整历史读取上限")
    latest = {}
    for att in range(attempt, 0, -1):
        jobs = _github_pages(f"{api}/actions/runs/{rid}/attempts/{att}/jobs?per_page=100", "jobs", timeout=timeout)
        if not jobs and att == attempt:
            raise ValueError("缺少最新尝试的作业记录")
        names = set()
        for row in jobs:
            name = row.get("name")
            if (row.get("run_id") != rid or row.get("head_sha") != head_sha
                    or row.get("run_attempt", att) != att or not isinstance(name, str)
                    or not name.strip() or name in names):
                raise ValueError("作业不属于选定运行或同一尝试内作业名称不唯一")
            names.add(name)
            latest.setdefault(name, {**row, "run_attempt": att})
    if identity(newest_run()) != identity(run):
        raise ValueError("读取作业期间工作流运行发生变化")
    return {"run_id": rid, "run_attempt": attempt, "workflow_id": run["workflow_id"],
            "path": path, "head_branch": branch}, list(latest.values())


def verify_release_signatures(repo: Path, head_sha: str, tag: str, tag_object: Optional[str] = None):
    """验证提交与附注标签。只认独立维护的 SSH 信任文件，不采纳仓库内签名者设置。"""
    def error(category, item, reason):
        return [{"category": category, "item": item, "reason": reason}]

    raw = os.environ.get("UGUARD_RELEASE_SIGNERS")
    if not raw:
        rc, raw, _ = _run_git(repo, ["config", "--global", "--no-includes", "--path", "--get",
                                     "gpg.ssh.allowedSignersFile"])
        if rc or not raw:
            return error("signers_missing", "allowedSigners", "未设置独立的发布签名信任文件")
    try:
        path = Path(raw)
        if (not path.is_absolute() or raw.startswith(("//", "\\\\")) or ".." in path.parts
                or any(_is_link(p) for p in (path, *path.parents))
                or path.resolve(strict=True).is_relative_to(repo.resolve())
                or not path.is_file() or path.stat().st_nlink != 1):
            return error("signers_unsafe", "allowedSigners", "信任文件须为仓库外的独立本地文件")
    except (RuntimeError, OSError, ValueError):
        return error("signers_unsafe", "allowedSigners", "无法读取独立的发布签名信任文件")

    # 不能从待核仓库接收替代验签程序或较低的信任等级。
    verify = ["-c", "gpg.ssh.program=ssh-keygen", "-c", "gpg.minTrustLevel=fully",
              "-c", "gpg.ssh.allowedSignersFile=" + str(path)]
    targets = [("commit", head_sha)]
    if tag_object is not None:
        targets.append(("tag", tag_object))
    for kind, obj in targets:
        if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", obj):
            return error(kind + "_invalid", kind, "Git 对象标识不合法")
        rc, actual, _ = _run_git(repo, ["cat-file", "-t", obj])
        if rc or actual != kind:
            return error("tag_not_annotated" if kind == "tag" else "commit_invalid", kind, "Git 对象类型不符")
        rc, raw_object, _ = _run_git(repo, ["cat-file", kind, obj])
        if rc:
            return error(kind + "_invalid", kind, "无法读取待验签的 Git 对象")
        header, _, body = raw_object.partition("\n\n")
        if kind == "tag":
            if header.splitlines()[:3] != ["object " + head_sha, "type commit", "tag " + tag]:
                return error("tag_binding", kind, "附注标签的内部名称或直接目标与批准版本不符")
            signed = (re.findall(r"(?m)^-----BEGIN (.+?)-----$", body) == ["SSH SIGNATURE"]
                      and body.endswith("-----END SSH SIGNATURE-----"))
        else:
            signed = re.findall(r"(?m)^gpgsig (.*)$", header) == ["-----BEGIN SSH SIGNATURE-----"]
        if not signed:
            return error(kind + "_unsigned", kind, "缺少唯一的 SSH 签名")
        rc, _, err = _run_git(repo, [*verify, "verify-" + kind, obj])
        if rc:
            if "No principal matched" in err:
                return error(kind + "_untrusted", kind, "签名者未获发布信任")
            return error(kind + "_invalid", kind, "无法验证 SSH 签名")
    return []


def _audit_release(repo, head, tag, stage):
    """隔离模式下只加载发布入口同目录的受管检查器，禁止按当前工作目录搜索。"""
    path = Path(__file__).absolute().with_name("release_privacy.py")
    if any(_is_link(p) for p in (path, *path.parents)) or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("发布脱敏模块缺失或路径不安全")
    return runpy.run_path(str(path))["audit_release"](repo, head, tag, stage)


def _check_upstream_version_anchors(repo: Path, expected_version: str, *, formal=False,
                                    head_sha="") -> List[Dict[str, str]]:
    """在上游配置仓库中强制核对全部 3 处版本真源一致；通用仓库仅核对实际存在的标准版本文件。"""
    violations: List[Dict[str, str]] = []
    plugin_p = repo / "template" / "user-guard" / "plugin.json"
    is_upstream = (repo / "install.py").is_file() and plugin_p.is_file()

    def read_anchor(path):
        local = path.read_text(encoding="utf-8-sig")
        if formal and head_sha:
            # 即使 Git 索引设置了 assume-unchanged，也须核对实际发布的提交。
            rel = path.relative_to(repo).as_posix()
            rc, committed, _ = _run_git(repo, ["cat-file", "blob", head_sha + ":" + rel])
            if rc or committed.lstrip("\ufeff") != local.strip():
                violations.append({"category": "version_file_mismatch", "item": rel,
                                   "reason": "版本文件与发布提交不一致"})
        return local

    found_versions: Dict[str, str] = {}
    changelog = citation = ""
    if plugin_p.is_file():
        if _is_link(plugin_p):
            violations.append({"category": "unsafe_version_file", "item": "template/user-guard/plugin.json", "reason": "版本文件为符号链接"})
        else:
            p_doc = json.loads(read_anchor(plugin_p))
            if not isinstance(p_doc, dict):
                raise ValueError("无效的插件版本元数据")
            found_versions["plugin.json"] = str(p_doc.get("version") or "").strip()

    cl_p = repo / "CHANGELOG.md"
    if cl_p.is_file() and not _is_link(cl_p):
        changelog = read_anchor(cl_p)
        m_cl = re.search(r"(?m)^## \[([^\]]+)\]", changelog)
        found_versions["CHANGELOG.md"] = m_cl.group(1).strip() if m_cl else ""
    elif is_upstream:
        violations.append({"category": "missing_version_anchor", "item": "CHANGELOG.md", "reason": "缺少 CHANGELOG.md"})

    cff_p = repo / "CITATION.cff"
    if cff_p.is_file() and not _is_link(cff_p):
        citation = read_anchor(cff_p)
        m_cf = re.search(r'(?m)^version\s*:\s*["\']?([^"\'\r\n#]+)["\']?', citation)
        found_versions["CITATION.cff"] = m_cf.group(1).strip() if m_cf else ""
    elif is_upstream:
        violations.append({"category": "missing_version_anchor", "item": "CITATION.cff", "reason": "缺少 CITATION.cff"})

    if formal and is_upstream:
        if len(re.findall(r"(?m)^version[ \t]*:", citation)) != 1:
            violations.append({"category": "ambiguous_version", "item": "CITATION.cff",
                               "reason": "引用元数据必须有且仅有一个顶层版本号"})
        dates = re.findall(r"(?m)^date-released[ \t]*:[ \t]*(.*)$", citation)
        headings = re.findall(r"(?m)^## \[" + re.escape(expected_version) + r"\](.*)$", changelog)
        d = re.fullmatch(r"""(["']?)(\d{4}-\d{2}-\d{2})\1""", dates[0].strip()) if len(dates) == 1 else None
        try:
            if not d or date.fromisoformat(d[2]).isoformat() != d[2] or headings != [" - " + d[2]]:
                raise ValueError
        except ValueError:
            violations.append({"category": "release_date_mismatch", "item": "date-released",
                               "reason": "正式发布日期缺失、重复、无效或与更新日志不一致"})

    for src_name, ver in found_versions.items():
        if ver != expected_version:
            violations.append({
                "category": "version_mismatch",
                "item": src_name,
                "reason": f"{src_name} 版本号与目标发版版本不一致",
            })
    return violations


def evaluate_release_gate(
    repo_dir: Path,
    *,
    tag: str,
    remote: str = "origin",
    branch: str = "main",
    required_jobs: Optional[Sequence[str]] = None,
    api_json_file: str = "",
    stage: str = "tag_create",
    workflow: str = "ci.yml",
) -> Dict[str, Any]:
    """执行确定性发版门禁全项检查。"""
    violations: List[Dict[str, str]] = []

    def fail(cat: str, item: str, reason: str) -> None:
        violations.append({"category": cat, "item": item, "reason": reason})

    if _is_link(repo_dir) or not repo_dir.is_dir():
        raise ValueError(f"仓库目录不存在或为符号链接: {repo_dir}")
    repo = repo_dir.resolve()

    clean_tag = str(tag or "").strip()
    m_tag = re.fullmatch(r"[Vv](\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)", clean_tag)
    if not m_tag:
        raise ValueError(f"目标标签格式必须为 VX.Y.Z（当前: {clean_tag!r}）")
    expected_version = m_tag.group(1)
    is_upstream = (repo / "install.py").is_file() and (repo / "template" / "user-guard" / "plugin.json").is_file()
    if stage not in ("tag_create", "push_tag", "release_create") or (is_upstream and workflow != "ci.yml"):
        raise ValueError("发布阶段或上游可信 CI 工作流无效")
    fixture_mode = bool(api_json_file and os.environ.get("RELEASE_GATE_ALLOW_FIXTURE") == "1")
    formal = is_upstream and not fixture_mode
    if api_json_file and not fixture_mode:
        fail("fixture_forbidden_in_production", "--api-json-file", "正式发版严禁使用离线夹具放行")
    if formal and (remote != "origin" or branch != "main"):
        raise ValueError("上游正式发布仅支持 origin/main")
    if is_upstream and not clean_tag.startswith("V"):
        fail("tag_prefix_case", clean_tag, "本仓库历史发版标签统一使用大写前缀 'V'（如 V5.0.0）")

    # 1. 工作树干净与 Git 半态检查
    rc_git_dir, git_dir_out, _ = _run_git(repo, ["rev-parse", "--git-dir"])
    if rc_git_dir != 0 or not git_dir_out:
        raise ValueError(f"目标目录不是有效的 Git 仓库: {repo}")
    git_dir_p = (repo / git_dir_out).resolve()
    for marker in _GIT_HALF_STATE_MARKERS:
        if (git_dir_p / marker).exists():
            fail("git_in_progress_state", marker, f"仓库处于未完成的 {marker} 半态，禁止发版")

    rc_st, st_out, _ = _run_git(repo, ["status", "--porcelain=v1", "-uall"])
    if rc_st != 0:
        fail("git_status_error", "git status", "无法读取 Git 状态")
    elif st_out:
        fail("dirty_worktree", "git status", "本地工作树存在未提交或未跟踪改动，发版前必须完全干净")

    rc_br, cur_branch, _ = _run_git(repo, ["symbolic-ref", "--short", "-q", "HEAD"])
    if rc_br != 0 or cur_branch != branch:
        fail("wrong_branch", "HEAD", "当前分支与指定发布分支不一致")

    # 2. 本地 HEAD 与版本真源一致性核对
    rc_head, head_sha, _ = _run_git(repo, ["rev-parse", "--verify", "HEAD^{commit}"])
    if rc_head != 0 or not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        fail("invalid_head", "HEAD", "无法解析本地 HEAD 40 位提交哈希")
        head_sha = ""
    violations.extend(_check_upstream_version_anchors(repo, expected_version, formal=formal, head_sha=head_sha))

    # 3. 本地标签查重（大小写不敏感）、验签和脱敏
    rc_ltags, ltags_out, _ = _run_git(repo, ["tag", "-l"])
    local_tag_object = None
    local_tags = [t for t in ltags_out.splitlines() if t.casefold() == clean_tag.casefold()]
    if rc_ltags:
        fail("local_tags_unavailable", clean_tag, "无法核对本地标签")
    elif stage == "tag_create":
        if local_tags:
            fail("local_tag_exists", clean_tag, "目标标签在本地已存在（严禁移动或重打已发标签）")
    elif local_tags != [clean_tag]:
        fail("local_tag_mismatch", clean_tag, "缺少精确匹配的唯一标签")
    else:
        ref = "refs/tags/" + clean_tag
        rc_obj, obj, _ = _run_git(repo, ["rev-parse", "--verify", ref])
        rc_commit, commit, _ = _run_git(repo, ["rev-parse", "--verify", ref + "^{commit}"])
        if rc_obj or rc_commit or not re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", obj) or commit != head_sha:
            fail("local_tag_mismatch", clean_tag, "本地标签对象没有指向批准提交")
        else:
            local_tag_object = obj

    signature = {}
    privacy_checked = False
    if formal and head_sha and not violations:
        signed_errors = verify_release_signatures(repo, head_sha, clean_tag, local_tag_object)
        violations.extend(signed_errors)
        if not signed_errors:
            signature = {"commit": True, "tag": True if local_tag_object else None}
        try:
            findings = _audit_release(repo, head_sha, clean_tag, stage)
            if not isinstance(findings, list):
                raise ValueError
            violations.extend(findings)
            privacy_checked = not findings
        except (OSError, ValueError, KeyError, TypeError, ImportError, RuntimeError, subprocess.SubprocessError):
            fail("privacy_check_failed", "release_privacy.py", "无法完成正式发布的脱敏检查")

    # 4. 本地上游检查未通过时不向任何远端发送请求。
    network_ready = not formal or not violations
    remote_branch_sha = ""
    remote_tag_object = None
    if network_ready and (not fixture_mode or os.environ.get("RELEASE_GATE_SKIP_REMOTE_GIT") != "1"):
        try:
            rc_rem, rem_out, _ = _run_git(repo, ["ls-remote", "--refs", remote], timeout=25)
        except subprocess.TimeoutExpired:
            rc_rem, rem_out = 1, ""
        if rc_rem != 0:
            fail("remote_unreachable", "git ls-remote", "无法连接远端核验分支与标签")
        else:
            target_ref = f"refs/heads/{branch}"
            for line in rem_out.splitlines():
                parts = line.split()
                if len(parts) != 2:
                    continue
                sha_tok, ref_tok = parts[0].strip(), parts[1].strip()
                if ref_tok == target_ref:
                    remote_branch_sha = sha_tok
                if formal and ref_tok == "refs/heads/" + clean_tag:
                    fail("ambiguous_release_ref", clean_tag, "存在同名远端分支，无法独立确认标签工作流")
                if ref_tok.startswith("refs/tags/"):
                    rtag = ref_tok[len("refs/tags/") :]
                    if rtag.endswith("^{}"):
                        rtag = rtag[:-3]
                    if rtag.casefold() == clean_tag.casefold():
                        if stage != "release_create" or rtag != clean_tag or remote_tag_object is not None:
                            fail("remote_tag_exists", rtag, "远端已有标签或存在大小写冲突")
                        remote_tag_object = sha_tok
            if stage == "release_create" and (not remote_tag_object or remote_tag_object != local_tag_object):
                fail("remote_tag_mismatch", clean_tag, "远端标签对象与本地不一致")
            if not remote_branch_sha:
                fail("remote_branch_missing", f"{remote}/{branch}", f"远端未找到分支 refs/heads/{branch}")
            elif head_sha and remote_branch_sha != head_sha:
                fail(
                    "head_not_pushed_or_diverged",
                    f"local={head_sha[:12]} != remote={remote_branch_sha[:12]}",
                    f"本地 HEAD 与远端 {remote}/{branch} 提交不一致；请先推送分支并等待该精确 SHA 的远端 CI 跑绿后再打标",
                )

    # 5. 远端跨平台 CI 必选矩阵全绿核验（任何 custom --required-jobs 在上游仓中只增不减默认 6 格矩阵）
    req_set = list(DEFAULT_REQUIRED_MATRIX_JOBS) if is_upstream else []
    for extra_j in (required_jobs or ()):
        ej = str(extra_j).strip()
        if ej and ej not in req_set:
            req_set.append(ej)

    def inspect_jobs(check_runs, ref):
        summary = {}
        if not check_runs:
            fail("no_ci_runs_found", ref, "指定提交与引用没有 CI 作业")
            return summary
        latest_map, sha_mismatches = _aggregate_latest_check_runs(check_runs, head_sha)
        if sha_mismatches:
            fail("ci_sha_mismatch", ref, "作业提交与本地 HEAD 不匹配或作业名称缺失")
        for jname, jrun in sorted(latest_map.items()):
            st = str(jrun.get("status") or "").lower()
            concl = str(jrun.get("conclusion") or "").lower()
            summary[jname] = {"status": st, "conclusion": concl or None}
            if st != "completed":
                fail("ci_job_pending", ref, "远端 CI 作业尚未完成")
            elif concl != "success":
                fail("ci_job_not_green", ref, "远端 CI 作业未通过")
        for req_job in req_set:
            if req_job not in latest_map:
                fail("missing_required_ci_job", ref, "缺少必选跨平台矩阵 CI 作业记录")
        return summary

    workflows: Dict[str, Dict[str, Any]] = {}
    job_summaries: Dict[str, Dict[str, Any]] = {}
    if fixture_mode:
        fp = Path(api_json_file).expanduser()
        if _is_link(fp) or not fp.is_file():
            fail("invalid_fixture_file", "--api-json-file", "测试夹具文件不存在或为符号链接")
        else:
            fdoc = json.loads(fp.read_text(encoding="utf-8-sig"))
            raw_list = fdoc.get("check_runs") if isinstance(fdoc, dict) else fdoc
            if isinstance(raw_list, list):
                job_summaries[branch] = inspect_jobs([r for r in raw_list if isinstance(r, dict)], branch)
            else:
                fail("invalid_fixture_payload", "--api-json-file", "夹具缺少 check_runs 列表")
    elif head_sha and network_ready:
        rc_url, rem_url, _ = _run_git(repo, ["remote", "get-url", remote])
        parsed_gh = parse_github_owner_repo(rem_url) if rc_url == 0 else None
        if not parsed_gh:
            fail("unsupported_remote_url", "git remote", "无法从远端 URL 解析 GitHub owner/repo 以核验在线 CI")
        else:
            refs = [branch, clean_tag] if formal and stage == "release_create" else [branch]
            for target in refs:
                try:
                    run, jobs = fetch_workflow_jobs(*parsed_gh, head_sha, target, workflow)
                    if formal and (run.get("head_branch") != target or any(row.get("run_id") != run["run_id"] for row in jobs)):
                        raise ValueError
                    workflows[target] = run
                    job_summaries[target] = inspect_jobs(jobs, target)
                except WorkflowGateError as exc:
                    fail(exc.category, target, str(exc))
                except (KeyError, ValueError, TypeError):
                    fail("ci_evidence_invalid", target, "工作流或作业证据不完整")
                except (urllib.error.URLError, TimeoutError, OSError):
                    fail("ci_api_unavailable", target, "无法查询 GitHub Actions，离线或限流时停止发布")
            if len(workflows) == 2:
                main_run, tag_run = workflows[branch], workflows[clean_tag]
                if (main_run["run_id"] == tag_run["run_id"]
                        or main_run["workflow_id"] != tag_run["workflow_id"]):
                    fail("ci_evidence_invalid", clean_tag, "主干与标签需要同一工作流的两次独立运行")

    return {
        "ok": len(violations) == 0,
        "production_release_ready": len(violations) == 0 and not fixture_mode,
        "fixture_mode": fixture_mode,
        "repo": str(repo),
        "tag": clean_tag,
        "stage": stage,
        "signature": signature,
        "privacy_checked": privacy_checked,
        "workflow": workflows.get(branch, {}),
        "tag_workflow": workflows.get(clean_tag, {}),
        "local_tag_object": local_tag_object,
        "remote_tag_object": remote_tag_object,
        "expected_version": expected_version,
        "branch": branch,
        "remote": remote,
        "head_sha": head_sha or None,
        "remote_branch_sha": remote_branch_sha or None,
        "required_jobs": req_set,
        "observed_jobs": job_summaries.get(branch, {}),
        "tag_observed_jobs": job_summaries.get(clean_tag, {}),
        "violation_count": len(violations),
        "violations": violations,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="远端跨平台 CI 全绿与不可变标签发版硬门禁")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    proposal = sub.add_parser("propose", help="打印供 Codex 主会话原样展示的操作提案，仅读取当前仓库")
    proposal.add_argument("--repo", default=".", help="Git 仓库根目录")
    proposal.add_argument("--tag", required=True, help="本次发布的精确标签")

    p_chk = sub.add_parser("check", help="打标发版前核验本地干净、版本一致、远端对齐与全矩阵 CI 绿灯")
    p_chk.add_argument("--repo", default=".", help="Git 仓库根目录")
    p_chk.add_argument("--tag", required=True, help="拟创建的目标发版标签（如 V5.0.0）")
    p_chk.add_argument("--remote", default="origin", help="远端名称（默认 origin）")
    p_chk.add_argument("--branch", default="main", help="主干发布分支名（默认 main）")
    p_chk.add_argument("--required-job", action="append", dest="required_jobs", default=[], help="附加必选 CI 作业名")
    p_chk.add_argument("--api-json-file", default="", help="仅限测试模式 (RELEASE_GATE_ALLOW_FIXTURE=1) 注入 check-runs JSON")
    p_chk.add_argument("--workflow", default="ci.yml", help="目标 push 工作流文件名，上游固定 ci.yml")
    p_chk.add_argument("--stage", choices=("tag_create", "push_tag", "release_create"), default="tag_create")
    p_chk.add_argument("--prepare-hook", action="store_true", help="用已安装的 Codex 脚本生成短时生产回执（python -I）")

    args = parser.parse_args(argv)
    try:
        if args.subcommand == "propose":
            hook_dir = Path(__file__).resolve().parents[3] / "hooks"
            if (not sys.flags.isolated or any(_is_link(p) for p in (hook_dir, *hook_dir.parents, hook_dir / "_lib"))
                    or any(_is_link(p) or not p.is_file() for p in
                           (hook_dir / "_lib" / n for n in ("__init__.py","action_grants.py","grant_git.py","uguard_core.py")))):
                raise ValueError("请用 python -I 从完整源码或已安装的 Codex 技能直接运行 release_gate.py propose")
            sys.path.insert(0,str(hook_dir))
            from _lib import action_grants, grant_git
            print(action_grants.release_proposal(Path(args.repo),args.tag,git=grant_git))
            return 0
        if args.prepare_hook:
            home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").absolute()
            expected = home / "skills/cae-harness/scripts/release_gate.py"
            hook_lib = home / "hooks/_lib"
            trusted_modules = [hook_lib / name for name in
                               ("__init__.py", "grant_git.py", "action_grants.py", "uguard_core.py")]
            if (not sys.flags.isolated or Path(__file__).absolute() != expected or args.api_json_file
                    or args.remote != "origin" or args.branch != "main" or args.workflow != "ci.yml"
                    or any(_is_link(p) for p in (expected, *expected.parents, hook_lib, hook_lib.parent))
                    or any(_is_link(p) or not p.is_file() for p in trusted_modules)):
                raise ValueError("--prepare-hook 仅支持已安装的 Codex 生产脚本，以 python -I 针对 origin/main/ci.yml 执行")
            sys.dont_write_bytecode = True
            sys.path.insert(0, str(home / "hooks"))
            from _lib import grant_git
            scope = grant_git.git_scope(Path(args.repo).absolute())
            if not scope:
                raise ValueError("无法绑定仓库、HEAD 与唯一 origin")
        report = evaluate_release_gate(
            Path(args.repo).expanduser(),
            tag=args.tag,
            remote=args.remote,
            branch=args.branch,
            required_jobs=args.required_jobs,
            api_json_file=args.api_json_file,
            workflow=args.workflow, stage=args.stage,
        )
        if args.prepare_hook and report["ok"]:
            if grant_git.git_scope(Path(args.repo).absolute()) != scope:
                raise ValueError("预检期间仓库或远端已改变")
            grant_git._save_preflight(scope, report)
    except (OSError, ValueError, subprocess.SubprocessError, ImportError, RuntimeError) as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": type(exc).__name__}, ensure_ascii=False) + "\n")
        return 2

    # 绝对目录只用于本机回执绑定，不随命令行报告导出。
    report["repo"] = "."
    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

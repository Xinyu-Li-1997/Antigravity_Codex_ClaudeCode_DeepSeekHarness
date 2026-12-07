#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""release_gate.py - 确定性发版与标签不可变硬门禁（纯 Python 3.11+ 标准库）。

打标签或发布 Release 前强制核验：
1. 本地 Git 工作树干净且未处于 merge/rebase/cherry-pick 半态；
2. plugin.json、CHANGELOG.md、CITATION.cff 与（上游仓存在时）路由器脚本四处版本号严格一致且匹配目标标签；
3. 目标标签在本地与远端（大小写不敏感，剥离 ^{}）均尚未占用；
4. 本地 HEAD 提交哈希与远端目标分支 refs/heads/<branch> 精确一致；
5. 远端 GitHub Actions 在该精确 HEAD SHA 下所有必选跨平台矩阵作业已完成且全部 conclusion == "success"
   （支持完整分页与按最新 run_attempt 聚合；断网、限流、存在在途或失败作业一律 fail-closed 返回非零）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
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

_GIT_HALF_STATE_MARKERS = ("MERGE_HEAD", "REBASE_HEAD", "REBASE-APPLY", "REBASE-MERGE", "CHERRY_PICK_HEAD", "BISECT_LOG")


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
    env["GIT_TERMINAL_PROMPT"] = "0"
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


def fetch_github_check_runs(owner: str, repo_name: str, head_sha: str, *, timeout: int = 20) -> List[Dict[str, Any]]:
    """分页拉取 GitHub 指定 commit SHA 的全部 check-runs；任何网络/HTTP 异常均抛出以触发 fail-closed。"""
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "user-guard-release-gate/5.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    q_owner = urllib.parse.quote(owner, safe="")
    q_repo = urllib.parse.quote(repo_name, safe="")
    q_sha = urllib.parse.quote(head_sha, safe="")
    url: Optional[str] = f"https://api.github.com/repos/{q_owner}/{q_repo}/commits/{q_sha}/check-runs?per_page=100"
    all_runs: List[Dict[str, Any]] = []
    pages = 0
    while url and pages < 20:
        pages += 1
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            doc = json.loads(body)
            runs = doc.get("check_runs") if isinstance(doc, dict) else None
            if not isinstance(runs, list):
                raise ValueError("GitHub check-runs API 响应缺少 check_runs 列表")
            all_runs.extend(r for r in runs if isinstance(r, dict))
            url = _parse_next_link(resp.headers.get("Link") or "")
    return all_runs


def _aggregate_latest_check_runs(check_runs: Sequence[Dict[str, Any]], expected_sha: str) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """按作业名聚合最新一次尝试（优先更高 run_attempt / 更新 id），并校验 head_sha 一致性。"""
    latest: Dict[str, Tuple[Tuple[int, str, int], Dict[str, Any]]] = {}
    sha_mismatches: List[str] = []
    for run in check_runs:
        name = str(run.get("name") or "").strip()
        if not name:
            continue
        r_sha = str(run.get("head_sha") or "").strip().lower()
        if r_sha and expected_sha and r_sha != expected_sha.lower():
            sha_mismatches.append(f"{name}:{r_sha[:12]}")
            continue
        details_url = str(run.get("details_url") or run.get("html_url") or "")
        m_att = re.search(r"/attempts/(\d+)", details_url)
        attempt = int(m_att.group(1)) if m_att else int(run.get("run_attempt") or 1)
        started = str(run.get("started_at") or run.get("completed_at") or "")
        rid = int(run.get("id") or 0)
        rank = (attempt, started, rid)
        prev = latest.get(name)
        if prev is None or rank >= prev[0]:
            latest[name] = (rank, run)
    return {k: v[1] for k, v in latest.items()}, sha_mismatches


def _check_upstream_version_anchors(repo: Path, expected_version: str) -> List[Dict[str, str]]:
    """在上游配置仓库中强制核对全部 4 处版本真源一致；通用仓库仅核对实际存在的标准版本文件。"""
    violations: List[Dict[str, str]] = []
    plugin_p = repo / "template" / "user-guard" / "plugin.json"
    is_upstream = (repo / "install.py").is_file() and plugin_p.is_file()

    found_versions: Dict[str, str] = {}
    if plugin_p.is_file():
        if _is_link(plugin_p):
            violations.append({"category": "unsafe_version_file", "item": "template/user-guard/plugin.json", "reason": "版本文件为符号链接"})
        else:
            p_doc = json.loads(plugin_p.read_text(encoding="utf-8-sig"))
            found_versions["plugin.json"] = str(p_doc.get("version") or "").strip()

    cl_p = repo / "CHANGELOG.md"
    if cl_p.is_file() and not _is_link(cl_p):
        m_cl = re.search(r"(?m)^## \[([^\]]+)\]", cl_p.read_text(encoding="utf-8-sig"))
        found_versions["CHANGELOG.md"] = m_cl.group(1).strip() if m_cl else ""
    elif is_upstream:
        violations.append({"category": "missing_version_anchor", "item": "CHANGELOG.md", "reason": "缺少 CHANGELOG.md"})

    cff_p = repo / "CITATION.cff"
    if cff_p.is_file() and not _is_link(cff_p):
        m_cf = re.search(r'(?m)^version\s*:\s*["\']?([^"\'\r\n#]+)["\']?', cff_p.read_text(encoding="utf-8-sig"))
        found_versions["CITATION.cff"] = m_cf.group(1).strip() if m_cf else ""
    elif is_upstream:
        violations.append({"category": "missing_version_anchor", "item": "CITATION.cff", "reason": "缺少 CITATION.cff"})

    router_sh = repo / "template" / "claude" / "router" / "update-cc-switch-wsl.sh"
    if is_upstream:
        if not router_sh.is_file() or _is_link(router_sh):
            violations.append({
                "category": "missing_version_anchor",
                "item": "template/claude/router/update-cc-switch-wsl.sh",
                "reason": "上游仓库缺少第 4 处版本锚点 update-cc-switch-wsl.sh",
            })
        else:
            sh_txt = router_sh.read_text(encoding="utf-8-sig")
            m_sh = re.search(r"\bV(\d+\.\d+\.\d+)\b", sh_txt)
            found_versions["update-cc-switch-wsl.sh"] = m_sh.group(1).strip() if m_sh else ""

    for src_name, ver in found_versions.items():
        if ver != expected_version:
            violations.append({
                "category": "version_mismatch",
                "item": src_name,
                "reason": f"{src_name} 版本号 ({ver!r}) 与目标发版版本 ({expected_version!r}) 不一致",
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

    rc_st, st_out, st_err = _run_git(repo, ["status", "--porcelain=v1", "-uall"])
    if rc_st != 0:
        fail("git_status_error", "git status", st_err or "无法读取 Git 状态")
    elif st_out:
        dirty_preview = ", ".join(line.strip() for line in st_out.splitlines()[:5])
        fail("dirty_worktree", dirty_preview, "本地工作树存在未提交或未跟踪改动，发版前必须完全干净")

    rc_br, cur_branch, _ = _run_git(repo, ["symbolic-ref", "--short", "-q", "HEAD"])
    if rc_br != 0 or cur_branch != branch:
        fail("wrong_branch", cur_branch or "DETACHED_HEAD", f"当前分支必须为 {branch!r}（实测: {cur_branch or 'DETACHED_HEAD'!r}）")

    # 2. 版本真源一致性核对
    violations.extend(_check_upstream_version_anchors(repo, expected_version))

    # 3. 本地 HEAD 与本地标签查重（大小写不敏感）
    rc_head, head_sha, _ = _run_git(repo, ["rev-parse", "--verify", "HEAD^{commit}"])
    if rc_head != 0 or not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        fail("invalid_head", "HEAD", "无法解析本地 HEAD 40 位提交哈希")
        head_sha = ""

    rc_ltags, ltags_out, _ = _run_git(repo, ["tag", "-l"])
    if rc_ltags == 0 and ltags_out:
        for existing_lt in ltags_out.splitlines():
            if existing_lt.strip().casefold() == clean_tag.casefold():
                fail("local_tag_exists", existing_lt.strip(), "目标标签在本地已存在（严禁移动或重打已发标签）")

    # 4. 远端分支精确对齐与远端标签查重
    fixture_mode = False
    if api_json_file:
        if os.environ.get("RELEASE_GATE_ALLOW_FIXTURE") != "1":
            fail(
                "fixture_forbidden_in_production",
                "--api-json-file",
                "正式发版严禁使用离线夹具放行（仅离线单测显式设置 RELEASE_GATE_ALLOW_FIXTURE=1 时允许）",
            )
        else:
            fixture_mode = True

    remote_branch_sha = ""
    if not fixture_mode or os.environ.get("RELEASE_GATE_SKIP_REMOTE_GIT") != "1":
        try:
            rc_rem, rem_out, rem_err = _run_git(repo, ["ls-remote", "--refs", remote], timeout=25)
        except subprocess.TimeoutExpired:
            rc_rem, rem_out, rem_err = 1, "", "git ls-remote 连接远端超时"
        if rc_rem != 0:
            fail("remote_unreachable", remote, f"无法连接远端 {remote!r} 核验分支与标签: {rem_err}")
        else:
            target_ref = f"refs/heads/{branch}"
            for line in rem_out.splitlines():
                parts = line.split()
                if len(parts) != 2:
                    continue
                sha_tok, ref_tok = parts[0].strip(), parts[1].strip()
                if ref_tok == target_ref:
                    remote_branch_sha = sha_tok
                if ref_tok.startswith("refs/tags/"):
                    rtag = ref_tok[len("refs/tags/") :]
                    if rtag.endswith("^{}"):
                        rtag = rtag[:-3]
                    if rtag.casefold() == clean_tag.casefold():
                        fail("remote_tag_exists", rtag, "目标标签在远端仓库已存在（严禁移动或覆盖远端标签）")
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

    check_runs: List[Dict[str, Any]] = []
    ci_checked = False
    if fixture_mode:
        fp = Path(api_json_file).expanduser()
        if _is_link(fp) or not fp.is_file():
            fail("invalid_fixture_file", api_json_file, "测试夹具文件不存在或为符号链接")
        else:
            fdoc = json.loads(fp.read_text(encoding="utf-8-sig"))
            raw_list = fdoc.get("check_runs") if isinstance(fdoc, dict) else fdoc
            if isinstance(raw_list, list):
                check_runs = [r for r in raw_list if isinstance(r, dict)]
                ci_checked = True
            else:
                fail("invalid_fixture_payload", api_json_file, "夹具缺少 check_runs 列表")
    elif head_sha:
        rc_url, rem_url, _ = _run_git(repo, ["remote", "get-url", remote])
        parsed_gh = parse_github_owner_repo(rem_url) if rc_url == 0 else None
        if not parsed_gh:
            fail("unsupported_remote_url", rem_url or remote, "无法从远端 URL 解析 GitHub owner/repo 以核验在线 CI")
        else:
            try:
                check_runs = fetch_github_check_runs(parsed_gh[0], parsed_gh[1], head_sha)
                ci_checked = True
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                fail("ci_api_unavailable", head_sha[:12], f"在线查询 GitHub Actions check-runs 失败（离线或限流严格拒绝放行）: {exc}")

    job_summaries: Dict[str, Dict[str, Any]] = {}
    if ci_checked and head_sha:
        if not check_runs:
            fail("no_ci_runs_found", head_sha[:12], "远端尚未针对当前 HEAD 提交产生任何 CI check-run")
        else:
            latest_map, sha_mismatches = _aggregate_latest_check_runs(check_runs, head_sha)
            if sha_mismatches:
                fail("ci_sha_mismatch", ", ".join(sha_mismatches[:4]), "返回的 check-run head_sha 与本地 HEAD 不匹配")
            for jname, jrun in sorted(latest_map.items()):
                st = str(jrun.get("status") or "").lower()
                concl = str(jrun.get("conclusion") or "").lower()
                job_summaries[jname] = {"status": st, "conclusion": concl or None}
                if st != "completed":
                    fail("ci_job_pending", jname, f"远端 CI 作业尚未完成 (status={st!r})")
                elif concl != "success":
                    fail("ci_job_not_green", jname, f"远端 CI 作业未通过 (conclusion={concl!r})")
            for req_job in req_set:
                if req_job not in latest_map:
                    fail("missing_required_ci_job", req_job, "缺少必选跨平台矩阵 CI 作业记录")

    return {
        "ok": len(violations) == 0,
        "production_release_ready": len(violations) == 0 and not fixture_mode,
        "fixture_mode": fixture_mode,
        "repo": str(repo),
        "tag": clean_tag,
        "expected_version": expected_version,
        "branch": branch,
        "remote": remote,
        "head_sha": head_sha or None,
        "remote_branch_sha": remote_branch_sha or None,
        "required_jobs": req_set,
        "observed_jobs": job_summaries,
        "violation_count": len(violations),
        "violations": violations,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="远端跨平台 CI 全绿与不可变标签发版硬门禁")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_chk = sub.add_parser("check", help="打标发版前核验本地干净、版本一致、远端对齐与全矩阵 CI 绿灯")
    p_chk.add_argument("--repo", default=".", help="Git 仓库根目录")
    p_chk.add_argument("--tag", required=True, help="拟创建的目标发版标签（如 V5.0.0）")
    p_chk.add_argument("--remote", default="origin", help="远端名称（默认 origin）")
    p_chk.add_argument("--branch", default="main", help="主干发布分支名（默认 main）")
    p_chk.add_argument("--required-job", action="append", dest="required_jobs", default=[], help="附加必选 CI 作业名")
    p_chk.add_argument("--api-json-file", default="", help="仅限测试模式 (RELEASE_GATE_ALLOW_FIXTURE=1) 注入 check-runs JSON")

    args = parser.parse_args(argv)
    try:
        report = evaluate_release_gate(
            Path(args.repo).expanduser(),
            tag=args.tag,
            remote=args.remote,
            branch=args.branch,
            required_jobs=args.required_jobs,
            api_json_file=args.api_json_file,
        )
    except (OSError, ValueError) as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) + "\n")
        return 2

    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

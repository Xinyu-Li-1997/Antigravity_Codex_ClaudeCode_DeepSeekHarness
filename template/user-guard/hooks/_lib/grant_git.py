# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""核对会话授权所指的 Git 仓库、对象和发布阶段。"""

import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .uguard_core import is_reparse_or_link


_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_GITHUB = re.compile(r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)"
                     r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?", re.I)


def _git(repo, *args, timeout=3):
    proc = subprocess.run(
        ["git", "--no-pager", "--no-optional-locks", "-C", str(repo), *args],
        cwd=Path(__file__).resolve().parent, stdin=subprocess.DEVNULL,
        capture_output=True, encoding="utf-8", errors="strict", timeout=timeout,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
    )
    return proc.returncode, proc.stdout.rstrip("\r\n"), proc.stderr


def _origin_url(repo):
    endpoints = []
    for flags in (["--push", "--all"], ["--all"]):
        rc, url, _ = _git(repo, "remote", "get-url", *flags, "origin")
        if rc or not url or len(url.splitlines()) != 1:
            return None
        endpoints.append(url)
    return endpoints[0] if endpoints[0] == endpoints[1] else None


def git_scope(cwd):
    """从宿主当前目录读取唯一的 origin 和 HEAD，账本只保留端点摘要。"""
    if not isinstance(cwd, (str, Path)) or not Path(cwd).is_absolute() or str(cwd).startswith(("//", "\\\\")):
        return None
    if any(os.environ.get(key) for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                                           "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE")):
        return None
    try:
        rc, value, _ = _git(cwd, "rev-parse", "--show-toplevel", "--absolute-git-dir", "HEAD^{commit}")
        if rc or len(value.splitlines()) != 3:
            return None
        root, git_dir, head = value.splitlines()
        if not _SHA.fullmatch(head) or not all(Path(p).is_absolute() for p in (root, git_dir)):
            return None
        endpoint = _origin_url(root)
        if endpoint is None:
            return None
        return {"repo": str(Path(root).resolve(strict=True)), "git_dir": str(Path(git_dir).resolve(strict=True)),
                "origin": hashlib.sha256(endpoint.encode("utf-8")).hexdigest(), "head": head}
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return None


def _push_config_safe(repo, no_follow_tags):
    # 命令只有一个 refspec，仍需排除可增加其他推送目标的仓库配置。
    rc, lines, _ = _git(repo, "config", "--get-regexp",
                        r"^(remote\.origin\.(mirror|push|receivepack|vcs)|push\.(followtags|recursesubmodules|pushoption)|submodule\.recurse)$")
    if rc == 1 and not lines:
        return True
    if rc != 0:
        return False
    for line in lines.splitlines():
        key, _, value = line.partition(" ")
        if key == "push.followtags" and no_follow_tags:
            continue
        if key in {"remote.origin.mirror", "push.followtags", "submodule.recurse", "push.recursesubmodules"}:
            if value.lower() in {"false", "no", "off", "0"} or (key == "push.recursesubmodules" and value == "check"):
                continue
        return False
    return True


def _exact_source(repo, source, ref, head):
    if source == "HEAD" or source == head:
        return True
    prefix = "refs/tags/" if ref.startswith("refs/tags/") else "refs/heads/"
    expected = source if source.startswith("refs/") else prefix + source
    rc, resolved, err = _git(repo, "rev-parse", "--symbolic-full-name", "--verify", "--end-of-options", source)
    if rc or err.strip() or resolved != expected:
        return False
    rc, target, _ = _git(repo, "rev-parse", "--verify", "--end-of-options", resolved + "^{commit}")
    return rc == 0 and target == head


_RECEIPT_TTL = 120


def local_tag_object(scope, ref):
    if not scope or not ref.startswith("refs/tags/"):
        return None
    try:
        rc, obj, _ = _git(scope["repo"], "rev-parse", "--verify", "--end-of-options", ref)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return None
    return obj if not rc and _SHA.fullmatch(obj) else None


def _receipt_root():
    return Path(__file__).resolve().parents[1] / "state" / "release-preflights"


def _receipt_path(scope, tag, stage):
    binding = json.dumps([scope, tag, stage], ensure_ascii=True, sort_keys=True).encode("ascii")
    return _receipt_root() / (hashlib.sha256(binding).hexdigest() + ".json")


def _valid_report(scope, report, tag, stage, obj):
    if not isinstance(report, dict):
        return False
    workflow = report.get("workflow")
    if (not isinstance(workflow, dict) or workflow.get("path") != ".github/workflows/ci.yml"
            or not all(type(workflow.get(k)) is int and workflow[k] > 0
                       for k in ("workflow_id", "run_id", "run_attempt"))):
        return False
    if stage == "tag_create":
        if obj is not None:
            return False
    elif stage not in ("push_tag", "release_create") or not isinstance(obj, str) or not _SHA.fullmatch(obj):
        return False
    repo = Path(scope["repo"])
    if (repo / "install.py").is_file() and (repo / "template/user-guard/plugin.json").is_file():
        signatures = report.get("signature")
        if (not isinstance(signatures, dict) or signatures.get("commit") is not True
                or report.get("privacy_checked") is not True or workflow.get("head_branch") != "main"
                or (stage != "tag_create" and signatures.get("tag") is not True)):
            return False
        if stage == "release_create":
            tagged = report.get("tag_workflow")
            if (not isinstance(tagged, dict) or tagged.get("path") != workflow["path"]
                    or tagged.get("head_branch") != tag
                    or tagged.get("workflow_id") != workflow["workflow_id"]
                    or tagged.get("run_id") == workflow["run_id"]
                    or not all(type(tagged.get(k)) is int and tagged[k] > 0
                               for k in ("workflow_id", "run_id", "run_attempt"))):
                return False
    return (report.get("ok") is True and report.get("production_release_ready") is True
            and report.get("fixture_mode") is False and report.get("stage") == stage
            and report.get("local_tag_object") == obj
            and report.get("remote_tag_object") == (obj if stage == "release_create" else None)
            and report.get("remote") == "origin" and report.get("branch") == "main" and report.get("tag") == tag
            and report.get("repo") == scope["repo"]
            and report.get("head_sha") == report.get("remote_branch_sha") == scope["head"])


def _save_preflight(scope, report, *, now=None):
    from .action_grants import _save_grants
    tag, stage = report["tag"], report["stage"]
    if not _valid_report(scope, report, tag, stage, report.get("local_tag_object")):
        raise ValueError("预检回执未通过生产身份、工作流或对象校验")
    from .action_grants import _session_lock
    path = _receipt_path(scope, tag, stage)
    with _session_lock(path.parent, path.stem):
        _save_grants(path, [{"scope":scope, "created":time.time() if now is None else now, "report":report}])


def _cached_preflight(scope, tag, stage, obj, *, now=None, not_before=0):
    from .action_grants import _read_grants
    try:
        rows = _read_grants(_receipt_path(scope, tag, stage))
        if len(rows) != 1 or rows[0].get("scope") != scope:
            return False
        formed = rows[0]["created"]
        age = (time.time() if now is None else now) - formed
        return (math.isfinite(formed) and not_before <= formed and 0 <= age < _RECEIPT_TTL
                and _valid_report(scope, rows[0]["report"], tag, stage, obj))
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        return False


def _take_preflight(scope, tag, stage, obj, *, not_before):
    from .action_grants import _session_lock
    path = _receipt_path(scope, tag, stage)
    if not path.is_file():
        return False
    with _session_lock(path.parent, path.stem):
        if not _cached_preflight(scope, tag, stage, obj, not_before=not_before):
            return False
        path.unlink()
        return True


def _production_gate(scope, tag, stage="tag_create", obj=None, not_before=0):
    # 从当前安装的钩子定位配套技能，绝不在用户课题目录搜索同名脚本。
    package = Path(__file__).resolve().parents[2]
    script = package / "skills" / "cae-harness" / "scripts" / "release_gate.py"
    if not script.is_file() or any(is_reparse_or_link(p) for p in (script, *script.parents)):
        return False
    if _take_preflight(scope, tag, stage, obj, not_before=not_before):
        repo = scope["repo"]
        if (_git(repo, "symbolic-ref", "--short", "-q", "HEAD")[:2] != (0, "main")
                or _git(repo, "status", "--porcelain=v1", "-uall")[:2] != (0, "")):
            return False
        if any((Path(scope["git_dir"]) / marker).exists() for marker in
               ("MERGE_HEAD", "REBASE_HEAD", "rebase-apply", "rebase-merge", "CHERRY_PICK_HEAD", "BISECT_LOG")):
            return False
        if stage == "tag_create":
            if _git(repo, "tag", "-l", "--ignore-case", tag)[:2] != (0, ""):
                return False
            rc, refs, _ = _git(repo, "ls-remote", "--refs", "origin", "refs/heads/main", "refs/tags/*", timeout=5)
            return rc == 0 and (scope["head"] + "\trefs/heads/main") in refs.splitlines() and not any(
                line.partition("\t")[2].casefold() == ("refs/tags/" + tag).casefold() for line in refs.splitlines())
        return True
    # 钩子只消费显式生产预检结果。缺失、过期或已用时须重新预检。
    return False


def _remote_tag_ready(scope, ref, *, published, expected_object=None):
    repo = scope["repo"]
    rc, local_object, _ = _git(repo, "rev-parse", "--verify", "--end-of-options", ref)
    if rc or not _SHA.fullmatch(local_object) or (expected_object and local_object != expected_object):
        return False
    rc, local_commit, _ = _git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
    if rc or local_commit != scope["head"]:
        return False
    rc, value, _ = _git(repo, "ls-remote", "origin", "refs/heads/main", "refs/tags/*", timeout=5)
    if rc:
        return False
    refs = {}
    for line in value.splitlines():
        sha, sep, name = line.partition("\t")
        if not sep or not _SHA.fullmatch(sha) or name in refs:
            return False
        refs[name] = sha
    if refs.get("refs/heads/main") != scope["head"]:
        return False
    tags = [name for name in refs if name.casefold() == ref.casefold()]
    if published:
        return tags == [ref] and refs[ref] == local_object and refs.get(ref + "^{}", local_object) == local_commit
    return not tags


def _gh_destination(repo, requested):
    url = _origin_url(repo)
    match = _GITHUB.fullmatch(url or "")
    if not match:
        return False
    slug = match[1].casefold()
    requested = requested.casefold()
    return requested == "github.com/" + slug or (
        requested == slug and os.environ.get("GH_HOST", "github.com").casefold() == "github.com"
    )


def _committed_notes(scope, cwd, notes):
    repo = Path(scope["repo"])
    path = Path(cwd) / notes
    if ".." in path.parts or not path.is_relative_to(repo) or not path.is_file():
        return False
    if any(is_reparse_or_link(p) for p in (path, *path.parents)) or path.stat().st_nlink != 1:
        return False
    name = path.relative_to(repo).as_posix()
    rc, entry, _ = _git(repo, "ls-tree", "-z", scope["head"], "--", ":(literal)" + name)
    metadata, _, filename = entry.partition("\t")
    words = metadata.split()
    if rc or filename != name + "\0" or len(words) != 3 or words[0] not in {"100644", "100755"} or words[1] != "blob":
        return False
    rc, blob, _ = _git(repo, "hash-object", "--no-filters", "--", name)
    return rc == 0 and blob == words[2]


def release_precondition(scope, action):
    """已取得该仓库对应的授权后，复核一次当前发布阶段，不轮询 CI。"""
    repo, head = scope["repo"], scope["head"]
    kind, ref = action["kind"], action["ref"]
    try:
        if _git(repo, "check-ref-format", ref)[0] != 0:
            return False
        if kind in {"push_branch", "push_tag"}:
            if not _push_config_safe(repo, action["no_follow_tags"]):
                return False
            if not _exact_source(repo, action["source"], ref, head):
                return False
        if kind == "push_branch":
            return True
        if not _GITHUB.fullmatch(_origin_url(repo) or ""):
            return False
        if kind == "tag_create":
            return _production_gate(scope, ref.removeprefix("refs/tags/"), not_before=action.get("resume_after", 0))
        obj = local_tag_object(scope, ref)
        if action.get("local_tag_object") and action["local_tag_object"] != obj:
            return False
        if not _production_gate(
                scope, ref.removeprefix("refs/tags/"), kind, obj, action.get("resume_after", 0)):
            return False
        if kind == "release_create":
            if not _gh_destination(repo, action["repo_arg"]):
                return False
            if action.get("notes_file") and not _committed_notes(scope, action["cwd"], action["notes_file"]):
                return False
        return kind in {"push_tag", "release_create"} and _remote_tag_ready(
            scope, ref, published=kind == "release_create", expected_object=obj)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
        return False

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Release CI provenance, receipt freshness, and one-use recovery."""
from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "template/user-guard/skills/cae-harness/scripts"))
sys.path.insert(0, str(ROOT / "template/user-guard/hooks"))
import release_gate as gate
from _lib import grant_git


class ReleaseProvenanceTests(unittest.TestCase):
    sha = "1" * 40

    def run_row(self, rid, attempt=1, status="completed", conclusion="success"):
        return dict(id=rid, workflow_id=7, run_number=rid, run_attempt=attempt,
                    path=".github/workflows/ci.yml", head_sha=self.sha, head_branch="main",
                    event="push", repository={"full_name": "fixture/repo"}, status=status, conclusion=conclusion)

    def job(self, name, rid, attempt, result="success"):
        return dict(name=name, id=rid*10+attempt, run_id=rid, run_attempt=attempt,
                    head_sha=self.sha, status="completed", conclusion=result)

    def fetch(self, runs, jobs, refreshed=None):
        query_count = 0
        def respond(req, **kwargs):
            nonlocal query_count
            if "/actions/workflows/ci.yml/runs?" in req.full_url:
                query_count += 1
                page = [*runs[:-1], refreshed] if query_count > 1 and refreshed else runs
                payload = {"workflow_runs": page, "total_count": len(page)}
            elif "/actions/runs/102/attempts/" in req.full_url:
                att = int(req.full_url.split("/attempts/")[1].split("/")[0])
                page = [j for j in jobs if j.get("endpoint_attempt", j.get("run_attempt")) == att]
                payload = {"jobs": page, "total_count": len(page)}
            else:
                self.fail(req.full_url)
            res = io.BytesIO(json.dumps(payload).encode())
            res.headers = {}
            return res
        with patch.object(gate.urllib.request, "urlopen", side_effect=respond):
            return gate.fetch_workflow_jobs("fixture", "repo", self.sha, "main", "ci.yml")

    def test_old_run_does_not_outvote_newer_failed_or_queued_run(self):
        first = self.run_row(101, 2)
        for current in (self.run_row(102, conclusion="failure"), self.run_row(102,status="queued",conclusion=None)):
            with self.subTest(current=current["status"]):
                with self.assertRaises(ValueError) as blocked:
                    self.fetch([first, current], [])
                self.assertEqual(blocked.exception.category,
                                 "ci_job_pending" if current["status"] == "queued" else "ci_job_not_green")

    def test_plain_fixture_aggregation_cannot_mix_different_runs(self):
        old = self.job("linux",101,2)
        new = self.job("linux",102,1,"failure")
        latest, _ = gate._aggregate_latest_check_runs([old,new,self.job("windows",101,2)], self.sha)
        self.assertEqual(set(latest), {"linux"})
        self.assertEqual(latest["linux"]["conclusion"], "failure")

    def test_one_successful_workflow_attempt_keeps_only_its_own_proven_jobs(self):
        run = self.run_row(102, 2)
        linux = self.job("linux",102,1)
        linux["endpoint_attempt"] = linux.pop("run_attempt")
        jobs = [linux,self.job("windows",102,1,"failure"),self.job("windows",102,2)]
        info, latest = self.fetch([self.run_row(101,3),run], jobs)
        self.assertEqual((info["run_id"], info["run_attempt"]), (102,2))
        self.assertEqual({j["name"]: j["run_attempt"] for j in latest}, {"linux":1, "windows":2})
        for anomaly in (self.job("extra",101,1), {**jobs[0],"head_sha":"2"*40},
                        {**self.job("extra",102,3),"endpoint_attempt":2}):
            with self.subTest(anomaly=anomaly), self.assertRaises(ValueError):
                self.fetch([run], [*jobs, anomaly])
        with self.assertRaises(ValueError):
            self.fetch([run], jobs, refreshed=self.run_row(102,3,status="queued",conclusion=None))

    def test_incomplete_pages_do_not_produce_a_partial_pass(self):
        url = "https://api.github.com/repos/fixture/repo/actions/runs/102/jobs?per_page=100"
        def next_page(req, **kwargs):
            resp = io.BytesIO(b'{"total_count":10000,"jobs":[]}')
            resp.headers = {"Link": '<'+url+'&page=2>; rel="next"'}
            return resp
        with patch.object(gate.urllib.request, "urlopen", side_effect=next_page), self.assertRaises(ValueError):
            gate._github_pages(url, "jobs", timeout=1)

    def test_gate_checks_objects_for_each_stage_without_writing_refs(self):
        tag = "V1.2.3"
        ref = "refs/tags/" + tag
        obj = "a" * 40
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            state = {"local": None, "remote": None, "peeled": self.sha}
            def git(repo, args, **kwargs):
                if args[0] == "status": return 0, "", ""
                if args[0] == "symbolic-ref": return 0, "main", ""
                if args == ["rev-parse", "--git-dir"]: return 0, ".git", ""
                if args[-1] == "HEAD^{commit}": return 0, self.sha, ""
                if args[-1] == ref: return 0, state["local"], ""
                if args[-1] == ref + "^{commit}": return 0, state["peeled"], ""
                if args[0] == "tag": return 0, tag if state["local"] else "", ""
                if args[0] == "ls-remote":
                    rows = [self.sha + "\trefs/heads/main"]
                    if state["remote"]: rows.append(state["remote"] + "\t" + ref)
                    return 0, "\n".join(rows), ""
                if args[0] == "remote": return 0, "https://github.com/fixture/repo.git", ""
                self.fail(args)
            with patch.object(gate, "_run_git", side_effect=git), patch.object(
                    gate, "fetch_workflow_jobs", return_value=({"run_id":102}, [self.job("ok",102,1)])):
                def ready(stage):
                    return gate.evaluate_release_gate(root, tag=tag, stage=stage)["production_release_ready"]
                self.assertTrue(ready("tag_create"))
                self.assertFalse(ready("push_tag"))
                state["local"] = obj
                self.assertFalse(ready("tag_create"))
                self.assertTrue(ready("push_tag"))
                self.assertFalse(ready("release_create"))
                state["remote"] = obj
                self.assertFalse(ready("push_tag"))
                self.assertTrue(ready("release_create"))
                state["remote"] = "c" * 40
                self.assertFalse(ready("release_create"))
                state["remote"], state["peeled"] = obj, "d" * 40
                self.assertFalse(ready("release_create"))


class TrustedReleaseReceiptTests(unittest.TestCase):
    def test_new_turn_binds_existing_object_and_can_retry_consumed_step_once(self):
        if __package__:
            from . import test_codex_action_authorization_offline as auth_tests
        else:
            import test_codex_action_authorization_offline as auth_tests
        c = auth_tests.CodexActionAuthorizationTests()
        try:
            c.setUp()
            prompt = "授权发布 V5.1.1"
            create, push, publish = c.release_commands
            c.prompt(prompt)
            self.assertEqual(c.pre(create), {})
            subprocess.run(["git","-C",str(c.project),"update-ref","refs/tags/V5.1.1","HEAD"],check=True)
            self.assertEqual(c.pre(push), {})
            c.assert_denied(c.pre(push))
            # 模拟远端收到推送、客户端没有收到响应；新的授权可接续 Release。
            c.prompt(prompt)
            self.assertEqual(c.pre(publish), {})
            c.assert_denied(c.pre(publish))
            c.prompt(prompt)
            with patch.object(grant_git, "local_tag_object", return_value="e" * 40):
                c.assert_denied(c.pre(publish))
            c.prompt("撤回授权")
            c.assert_denied(c.pre(publish))
            c.prompt(prompt)
            self.assertEqual(c.pre(push), {})
            c.assert_denied(c.pre(push))
        finally:
            c.doCleanups()

    def test_receipt_rejects_expired_changed_scope_object_and_fixture(self):
        scope = dict(repo="repo",git_dir="git",origin="origin_digest",head="1"*40)
        tag = "V1.2.3"
        report = dict(ok=True, production_release_ready=True, fixture_mode=False, tag=tag, stage="push_tag",
                      branch="main", remote="origin", head_sha=scope["head"], repo=scope["repo"],
                      remote_branch_sha=scope["head"], local_tag_object="a"*40, remote_tag_object=None,
                      workflow={"run_id":102,"run_attempt":2,"workflow_id":7,"path":".github/workflows/ci.yml"})
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            with patch.object(grant_git, "_receipt_root", return_value=state):
                grant_git._save_preflight(scope, report, now=1000)
                check = grant_git._cached_preflight
                self.assertTrue(check(scope, tag, "push_tag","a"*40, now=1001))
                self.assertFalse(check(scope, tag, "push_tag","b"*40, now=1001))
                self.assertFalse(check({**scope,"origin":"different"}, tag, "push_tag","a"*40, now=1001))
                self.assertFalse(check(scope, tag, "push_tag","a"*40, now=2000))
                self.assertFalse(check(scope, tag, "release_create","a"*40, now=1001))
                self.assertFalse(check(scope, tag, "push_tag","a"*40, now=999))
                self.assertFalse(check(scope, tag, "push_tag","a"*40, now=1001, not_before=1001))
                with self.assertRaises(ValueError):
                    grant_git._save_preflight(scope, {**report,"fixture_mode":True}, now=1002)

    def test_fresh_receipt_avoids_slow_ci_and_rechecks_branch_and_tag(self):
        with tempfile.TemporaryDirectory() as td:
            state = Path(td).resolve()
            scope = dict(repo=str(state), git_dir=str(state / ".git"), origin="bound", head="a" * 40)
            tag = "V1.2.3"
            report = dict(ok=True, production_release_ready=True, fixture_mode=False,
                          repo=scope["repo"], remote="origin", branch="main", tag=tag, stage="tag_create",
                          local_tag_object=None, remote_tag_object=None, head_sha=scope["head"],
                          remote_branch_sha=scope["head"], workflow=dict(workflow_id=7, run_id=8, run_attempt=1,
                                                                       path=".github/workflows/ci.yml"))
            lines = [scope["head"] + "\trefs/heads/main"]
            answers = {"symbolic-ref": "main", "status": "", "tag": ""}
            checked = []
            def git(repo, *args, **kwargs):
                checked.append(args[0])
                return 0, "\n".join(lines) if args[0] == "ls-remote" else answers[args[0]], ""
            def prepare():
                checked.clear()
                grant_git._save_preflight(scope, report, now=time.time())
                self.assertTrue(grant_git._cached_preflight(scope, tag, "tag_create", None))
            with patch.object(grant_git, "_receipt_root", return_value=state), \
                 patch.object(grant_git, "_git", side_effect=git), \
                 patch.object(grant_git.subprocess, "run", side_effect=AssertionError("unexpected CI query")):
                prepare()
                self.assertTrue(grant_git._production_gate(scope, tag))
                self.assertFalse(grant_git._cached_preflight(scope, tag, "tag_create", None))
                self.assertFalse(grant_git._production_gate(scope, tag))
                lines.append("c" * 40 + "\trefs/tags/v1.2.3")
                prepare()
                self.assertFalse(grant_git._production_gate(scope, tag))
                self.assertIn("ls-remote", checked)
                lines.clear()
                prepare()
                self.assertFalse(grant_git._production_gate(scope, tag))
                self.assertIn("ls-remote", checked)
                lines.append(scope["head"] + "\trefs/heads/main")
                answers["status"] = " M README.md"
                prepare()
                self.assertFalse(grant_git._production_gate(scope, tag))
                self.assertIn("status", checked)
                self.assertNotIn("ls-remote", checked)
                answers.update({"status": "", "symbolic-ref": "other"})
                prepare()
                self.assertFalse(grant_git._production_gate(scope, tag))
                self.assertIn("symbolic-ref", checked)
                self.assertNotIn("ls-remote", checked)

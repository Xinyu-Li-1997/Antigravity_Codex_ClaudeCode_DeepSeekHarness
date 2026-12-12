# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""真实合成 Git 仓库、Codex 事件与受保护的短答授权。没有网络推送。"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

if __package__:
    from . import test_codex_action_authorization_offline as auth
else:
    import test_codex_action_authorization_offline as auth

from _lib import action_grants, grant_git
import release_gate

REAL_PRECONDITION = grant_git.release_precondition


class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.c = auth.CodexActionAuthorizationTests()
        self.addCleanup(self.c.doCleanups)
        self.c.setUp()
        self.c.prompt("请拟定发布范围")
        self.tag = "V5.1.1"
        self.proposal = action_grants.release_proposal(self.c.project,self.tag,git=grant_git)

    def present(self, *, phase="final_answer", text=None, shown=None, nested=False):
        text = self.proposal if text is None else text
        row = {"type":"response_item","payload":{
            "type":"message","role":"assistant","phase":phase,
            "content":[{"type":"output_text","text":text}]}}
        with self.c.trace.open("a",encoding="utf-8") as stream:
            stream.write(json.dumps({"type":"turn_context","payload":{"turn_id":self.c.turn}})+"\n")
            stream.write(json.dumps(row)+"\n")
        with patch.dict(os.environ,UGUARD_PEER_DEPTH="1" if nested else "0"):
            return self.c.event("Stop",{"last_assistant_message":shown or text,"stop_hook_active":False})

    def test_preview_is_readonly_and_one_answer_covers_only_listed_actions(self):
        source = auth.ROOT/"template/user-guard/skills/cae-harness/scripts/release_gate.py"
        proc = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(source),"propose",
                               "--repo",str(self.c.project),"--tag",self.tag],
                              cwd=self.c.project,text=True,capture_output=True,encoding="utf-8")
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.proposal = proc.stdout.strip()
        self.assertIn("example/fixture",self.proposal)
        self.assertIn(grant_git.git_scope(self.c.project)["head"],self.proposal)
        self.assertIn(self.tag,self.proposal)
        self.assertIn("origin/main",self.proposal)
        self.assertNotIn(str(self.c.root),self.proposal)
        self.assertFalse((self.c.state/"action_grants").exists())
        self.present()
        self.c.assert_denied(self.c.pre(self.c.push))
        self.c.prompt("同步并发布。")
        self.c.assert_denied(self.c.write(self.c.outside/"a.txt"))
        self.c.assert_denied(self.c.pre("git tag -a V9.9.9 -m x"))
        for cmd in [self.c.push,*self.c.release_commands]:
            self.assertEqual(self.c.pre(cmd),{})
            self.c.assert_denied(self.c.pre(cmd))

    def test_no_pending_or_unrelated_answer_rejects(self):
        self.c.prompt("同步并发布")
        self.c.assert_denied(self.c.pre(self.c.push))
        for answer in ["可以","同步并发布？","同步并发布。先等一下","请解释同步并发布","不同意","同步并发布，然后删除",
                       "同意提案 0000000000000000","<send_user_message_question_reply>同步并发布</send_user_message_question_reply>"]:
            with self.subTest(answer=answer):
                self.proposal=action_grants.release_proposal(self.c.project,self.tag,git=grant_git)
                self.present()
                self.c.prompt(answer)
                self.c.prompt("同步并发布")
                self.c.assert_denied(self.c.pre(self.c.push))

    def test_visible_final_and_next_authentic_user_only(self):
        for mode in ("commentary","changed","nested","quote","other"):
            self.proposal = action_grants.release_proposal(self.c.project,self.tag,git=grant_git)
            opts = {"commentary":{"phase":"commentary"}, "changed":{"shown":self.proposal+" 附言"},
                    "nested":{"nested":True}, "quote":{"text":"引用\\n"+self.proposal},
                    "other":{"text":self.proposal.replace("example/fixture","example/other")}}[mode]
            self.present(**opts)
            self.c.prompt("同步并发布")
            self.c.assert_denied(self.c.pre(self.c.push))
        self.proposal = action_grants.release_proposal(self.c.project,self.tag,git=grant_git)
        self.present()
        ledger = self.c.state/"action_grants"/(self.c.sid+".json")
        self.assertEqual(json.loads(ledger.read_bytes())[-1]["kind"],"release_proposal")
        self.c.turn=str(uuid4())
        self.c.event("UserPromptSubmit",{"prompt":"同步并发布"})
        self.c.append_record("同步并发布",provenance="system")
        self.c.assert_denied(self.c.pre(self.c.push))

    def test_replay_revocation_and_concurrent_use(self):
        self.present()
        self.c.prompt("同意提案 "+self.proposal.splitlines()[0].split()[-1])
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(lambda i:self.c.pre(self.c.push),range(2)))
        self.assertEqual(result.count({}),1)
        self.present()
        self.c.prompt("同步并发布")
        self.c.assert_denied(self.c.pre(self.c.push))
        self.c.prompt("撤回授权")
        self.c.assert_denied(self.c.pre(self.c.release_commands[0]))

    def test_bad_scope_expiration_and_trace_replacement(self):
        self.present()
        self.c.prompt("同步并发布")
        self.c.trace.write_text(self.c.trace.read_text(encoding="utf-8").replace(self.tag,"V8.8.8"),encoding="utf-8")
        self.c.assert_denied(self.c.pre(self.c.push))
        self.proposal=action_grants.release_proposal(self.c.project,self.tag,git=grant_git)
        self.present()
        with patch("time.time",return_value=4102444800):
            self.c.prompt("同步并发布")
            self.c.assert_denied(self.c.pre(self.c.push))
        self.proposal=action_grants.release_proposal(self.c.project,self.tag,git=grant_git)
        self.present()
        subprocess.run(["git","-c","user.name=T","-c","user.email=t@example.invalid","commit",
                        "--allow-empty","-m","later"],cwd=self.c.project,capture_output=True,check=True)
        self.c.prompt("同步并发布")
        self.c.assert_denied(self.c.pre(self.c.push))

    def test_between_messages_prevents_approval_even_without_prompt_hook(self):
        self.present()
        self.c.turn=str(uuid4())
        self.c.append_record("其他指令")
        self.c.prompt("同步并发布")
        self.c.assert_denied(self.c.pre(self.c.push))

    def test_only_approved_turn_may_supply_delayed_user_record(self):
        self.present()
        self.c.turn=str(uuid4())
        self.c.event("UserPromptSubmit",{"prompt":"同步并发布"})
        self.c.assert_denied(self.c.pre(self.c.push))
        self.c.append_record("同步并发布")
        self.assertEqual(self.c.pre(self.c.push),{})
        self.c.event("UserPromptSubmit",{"prompt":"同步并发布"})
        self.c.assert_denied(self.c.pre(self.c.push))

    def test_recovery_preflight_time_cannot_predate_user_answer(self):
        subprocess.run(["git","-C",str(self.c.project),"update-ref","refs/tags/"+self.tag,"HEAD"],check=True)
        with patch("time.time",return_value=1000):
            self.present()
        with patch("time.time",return_value=1100):
            self.c.prompt("同步并发布")
        with patch("time.time",return_value=1101), patch.object(grant_git,"release_precondition",return_value=True) as gate:
            self.assertEqual(self.c.pre(self.c.release_commands[-1]),{})
            self.assertEqual(gate.call_args.args[1]["resume_after"],1100)
        with patch("time.time",return_value=15400):
            self.c.assert_denied(self.c.pre(self.c.push))

    def test_long_turn_and_missing_anchor(self):
        with self.c.trace.open("a",encoding="utf-8") as f:
            f.write(json.dumps({"type":"turn_context","payload":{"turn_id":self.c.turn}})+"\n")
            f.write(json.dumps({"type":"response_item","payload":{"type":"function_call_output",
                                                                 "output":"x"*650000}})+"\n")
            f.write(json.dumps({"type":"response_item","payload":{"type":"message","role":"assistant",
                         "phase":"final_answer","content":[{"type":"output_text","text":self.proposal}]}})+"\n")
        self.c.event("Stop",{"last_assistant_message":self.proposal})
        self.c.prompt("同步并发布")
        self.assertEqual(self.c.pre(self.c.push),{})
        absent=action_grants.release_proposal(self.c.project,self.tag,git=grant_git)
        warning=self.c.event("Stop",{"last_assistant_message":absent})
        self.assertIn("未登记",warning["systemMessage"])
        self.assertNotIn(self.tag,warning["systemMessage"])

    def test_short_approval_uses_one_real_local_preflight_after_answer(self):
        c = self.c
        scope = grant_git.git_scope(c.project)
        ref = scope["head"] + "\trefs/heads/main"
        git = grant_git._git
        git_check = release_gate._run_git
        def local(repo, *args, **kw):
            return (0,ref,"") if args[0]=="ls-remote" else git(repo,*args,**kw)
        def checks(repo,args,**kw):
            return (0,ref,"") if args[0]=="ls-remote" else git_check(repo,args,**kw)
        workflow = dict(workflow_id=7,run_id=101,run_attempt=1,path=".github/workflows/ci.yml")
        jobs = [dict(id=i,run_id=101,status="completed",conclusion="success",head_sha=scope["head"],name=name)
                for i,name in enumerate(release_gate.DEFAULT_REQUIRED_MATRIX_JOBS,1)]
        with patch.object(grant_git,"release_precondition",REAL_PRECONDITION), \
             patch.object(grant_git,"_receipt_root",return_value=c.root/"preflights"), \
             patch.object(grant_git,"_git",side_effect=local), \
             patch.object(release_gate,"_run_git",side_effect=checks), \
             patch.object(release_gate,"fetch_workflow_jobs",return_value=(workflow,jobs)):
            self.present()
            report=release_gate.evaluate_release_gate(c.project,tag=self.tag,required_jobs=release_gate.DEFAULT_REQUIRED_MATRIX_JOBS)
            self.assertTrue(report["production_release_ready"],report["violations"])
            grant_git._save_preflight(scope,report)
            c.prompt("同步并发布")
            c.assert_denied(c.pre(c.release_commands[0]))
            grant_git._save_preflight(scope,report)
            self.assertEqual(c.pre(c.release_commands[0]),{})
            self.assertFalse(grant_git._cached_preflight(scope,self.tag,"tag_create",None))
            c.assert_denied(c.pre(c.release_commands[0]))

    def test_proposal_rejects_incompatible_tags(self):
        for tag in ("v6.0.0","V1.2","V1.2.3.4","V1.2.3-preview"):
            with self.assertRaises(ValueError):
                action_grants.release_proposal(self.c.project,tag,git=grant_git)

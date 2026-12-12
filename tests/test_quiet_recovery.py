# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""通过真实单入口、合成会话验证可见告警与模型上下文隔离。"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = Path(os.environ.get("USER_GUARD_INSTALLED_DIR") or ROOT/"template/user-guard")/"hooks"


class QuietRecovery(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.home / "project"
        self.state = self.home / "state"
        self.transcript = self.home / "session.jsonl"
        self.anchors = self.project / ".cae/project_anchors.md"
        self.anchors.parent.mkdir(parents=True)
        self.anchors.write_text("## 现役数据批次\nANCHOR_PRIVATE\n", encoding="utf-8")
        self.receipts = self.project / ".agents/subagent_receipts"
        self.receipts.mkdir(parents=True)
        (self.receipts/"sample.json").write_text(json.dumps({
            "summary":"RECEIPT_PRIVATE","exit_code":0,"target":"test"}),encoding="utf-8")
        self.session = "offline-session"
        self.env = {k:v for k,v in os.environ.items() if not k.startswith(
            ("USER_GUARD_", "UGUARD_", "CAE_", "CLAUDE_", "CODEX_", "PLUGIN_", "GEMINI_"))}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), CODEX_HOME=str(self.home/".codex"),
                        CLAUDE_CONFIG_DIR=str(self.home/".claude"),PLUGIN_DATA=str(self.home/"agy"))
        self.transcript.write_text(json.dumps({"role":"user","content":"A"*6000+"USER_PRIVATE"})+"\n",
                                   encoding="utf-8")

    def invoke(self, client, event, *, env=None, sid=None, **extra):
        payload = dict(cwd=str(self.project), transcript_path=str(self.transcript),
                       session_id=sid or self.session, hook_event_name=event, **extra)
        installed = os.environ.get("USER_GUARD_INSTALLED_" + client.upper() + "_DIR")
        hooks = Path(installed)/"hooks" if installed and client in ("codex","claude") else HOOKS
        p = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(hooks/"uguard_hook.py"),
                            "--client",client,"--event",event,"--state-dir",str(self.state),
                            "--log-dir",str(self.home/"logs")],input=json.dumps(payload),
                           text=True,encoding="utf-8",env=env or self.env,cwd=self.project,
                           capture_output=True,timeout=20)
        self.assertEqual(p.returncode,0,p.stderr[:160])
        result = json.loads(p.stdout or "{}")
        visible = str(result.get("systemMessage","")) + p.stderr
        self.assertNotIn("PRIVATE",visible)
        self.assertNotIn("三源压缩记忆恢复",visible)
        self.assertLessEqual(len(visible),160)
        return result

    def test_native_compact_and_resume_deliver_text_only_to_session_start(self):
        for client in ("codex","claude"):
            for trigger in ("manual","auto"):
                with self.subTest(client=client,trigger=trigger):
                    out = self.invoke(client,"PostCompact",trigger=trigger)
                    self.assertEqual(out,{})
                    record = json.loads((self.state/"handoff"/(self.session+".json")).read_bytes())
                    self.assertEqual((record["client"],record["event"]),(client,"PostCompact"))
            for source in ("compact","resume"):
                with self.subTest(client=client,source=source):
                    out = self.invoke(client,"SessionStart",source=source)
                    self.assertEqual(set(out),{"hookSpecificOutput"})
                    hso = out["hookSpecificOutput"]
                    self.assertEqual(hso["hookEventName"],"SessionStart")
                    ctx = hso["additionalContext"]
                    for token in ("USER_PRIVATE","ANCHOR_PRIVATE","RECEIPT_PRIVATE"):
                        self.assertEqual(ctx.count(token),1)
                    self.assertLessEqual(len(ctx),8000)
                    self.assertNotIn("PRIVATE",(self.home/"logs/session-context.jsonl").read_text("utf-8"))

    def test_startup_and_peer_do_not_display_or_replay_local_history(self):
        for client in ("claude","codex"):
            out = self.invoke(client,"SessionStart",source="startup")
            self.assertNotIn("systemMessage",out)
            self.assertIn("ANCHOR_PRIVATE",out["hookSpecificOutput"]["additionalContext"])
            for event in ("SessionStart","PostCompact"):
                self.assertEqual(self.invoke(client,event,source="compact",
                                             env={**self.env,"UGUARD_PEER_DEPTH":"1"}),{})

    def test_antigravity_preserves_native_injection_without_ui_warning(self):
        for event in ("SessionStart","PreInvocation"):
            out = self.invoke("antigravity",event,conversationId="ag-local",source="compact")
            self.assertEqual(set(out),{"injectSteps"})
            text = out["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("USER_PRIVATE",text)
            self.assertIn("ANCHOR_PRIVATE",text)
            self.assertIn("RECEIPT_PRIVATE",text)

    def test_invalid_antigravity_id_does_not_expose_data_or_escape_state_root(self):
        out = self.invoke("antigravity", "PreInvocation", conversationId="../escape")
        self.assertEqual(set(out), {"injectSteps"})
        self.assertIn("标识无效", out["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertFalse((self.home/"escape_compaction.json").exists())

    def test_missing_evidence_is_brief_and_incremental_history_suppresses_warning(self):
        self.transcript.write_text('{"type":"session_meta"}\n',encoding="utf-8")
        out = self.invoke("codex","PostCompact",trigger="auto")
        self.assertEqual(set(out),{"systemMessage"})
        self.assertIn("用户原话",out["systemMessage"])
        self.invoke("codex","UserPromptSubmit",prompt="USER_PRIVATE")
        self.assertEqual(self.invoke("codex","PostCompact",trigger="manual"),{})
        out = self.invoke("codex","SessionStart",source="compact")
        self.assertIn("USER_PRIVATE",out["hookSpecificOutput"]["additionalContext"])

    def test_unwritable_handoff_retains_context_and_reports_failure_without_details(self):
        self.state.mkdir()
        (self.state/"handoff").write_text("PRIVATE",encoding="utf-8")
        out = self.invoke("codex","SessionStart",source="resume")
        self.assertIn("失败",out["systemMessage"])
        self.assertIn("USER_PRIVATE",out["hookSpecificOutput"]["additionalContext"])

    def test_invalid_id_cannot_write_outside_handoff_and_overwrite_policy(self):
        folder = self.state/"handoff"
        folder.mkdir(parents=True)
        policy = folder/"policy.json"
        policy.write_bytes(b'{"mode":"advisory"}')
        for sid in ("../escape","policy"):
            result = self.invoke("codex","PostCompact",sid=sid)
            self.assertIn("systemMessage",result)
            self.assertFalse((self.state/"escape.json").exists())
            self.assertEqual(policy.read_bytes(),b'{"mode":"advisory"}')

    def test_native_formats_and_no_cross_client_fallback(self):
        # 真实使用的各端消息外形。标记不应在 UI、其他会话或其他客户端中出现。
        for client, event in (
            ("claude",{"type":"user","message":{"role":"user","content":[{"type":"text","text":"USER_PRIVATE"}]}}),
            ("codex",{"type":"response_item","payload":{"role":"user","content":[{"type":"input_text","text":"USER_PRIVATE"}]}}),
            ("antigravity",{"type":"USER_INPUT","source":"USER_EXPLICIT","content":"USER_PRIVATE"}),
        ):
            self.transcript.write_text(json.dumps(event)+"\n",encoding="utf-8")
            out = self.invoke(client,"SessionStart",source="compact")
            self.assertNotIn("systemMessage",out)
            self.assertIn("USER_PRIVATE",json.dumps(out))
        folder = self.home/".codex/sessions"
        folder.mkdir(parents=True)
        (folder/("rollout-"+self.session+".jsonl")).write_bytes(self.transcript.read_bytes())
        self.transcript.unlink()
        for client in ("claude","antigravity"):
            out = self.invoke(client,"SessionStart",source="compact")
            self.assertNotIn("USER_PRIVATE",json.dumps(out))

    def test_failed_copy_does_not_discard_model_context(self):
        self.state.mkdir()
        (self.state/"session-context").write_text("PRIVATE",encoding="utf-8")
        out = self.invoke("codex","SessionStart",source="resume")
        self.assertIn("失败",out["systemMessage"])
        self.assertIn("USER_PRIVATE",out["hookSpecificOutput"]["additionalContext"])

    def test_dsh_receives_skills_without_external_hook(self):
        dsh = self.home/".dsh"
        subprocess.run([sys.executable,"-B","-X","utf8",str(ROOT/"install.py"),"--app","dsh",
                        "--dsh-home",str(dsh),"--no-zotero","--skip-test","--yes"],cwd=ROOT,
                       env=self.env,capture_output=True,check=True,timeout=45)
        self.assertTrue((dsh/"skills/cae-harness/scripts/cae_harness.py").is_file())
        self.assertFalse((dsh/"hooks.json").exists())
        self.assertFalse((dsh/"hooks").exists())
        self.assertFalse(list(dsh.rglob("uguard_hook.py")))
        self.assertFalse((dsh/".credentials.yaml").exists())

    def context(self, client="claude", **fields):
        out = self.invoke(client, "SessionStart", source="compact", **fields)
        self.assertNotIn("systemMessage", out)
        if client == "antigravity":
            return out["injectSteps"][0]["systemMessage"]["systemMessage"]
        return out["hookSpecificOutput"]["additionalContext"]

    def write_events(self, rows):
        self.transcript.write_text("".join(json.dumps(r) + "\n" for r in rows),encoding="utf-8")

    def test_claude_keeps_only_human_text_in_mixed_blocks(self):
        def user(content, **fields):
            return {"type":"user","message":{"role":"user","content":content},**fields}
        self.write_events([
            user("NOT_HUMAN_SIDE", isSidechain=True), user("NOT_HUMAN_META", isMeta=True),
            user("<local-command-stdout>NOT_HUMAN_LOCAL</local-command-stdout>"),
            user("<command-name>/review</command-name><command-args>case.py</command-args>"),
            user([{"type":"tool_result","content":[{"type":"text","text":"NOT_HUMAN_TOOL"}]},
                  {"type":"text","text":"<ide_selection>NOT_HUMAN_IDE</ide_selection>FIRST"},
                  {"type":"text","text":"SECOND<system-reminder>NOT_HUMAN_SYSTEM</system-reminder>"},
                  {"type":"thinking","text":"NOT_HUMAN_THOUGHT"}]),
        ])
        section = self.context().split("---")[0]
        self.assertNotIn("NOT_HUMAN",section)
        self.assertIn("/review case.py",section)
        self.assertIn("FIRST\nSECOND",section)
        self.assertEqual(section.count("#### 轮次 "),2)

    def test_codex_preserves_only_user_provenance_and_ignores_synthetic_fallback(self):
        def row(labels):
            return {"type":"response_item","payload":{"role":"user","type":"message",
                    "content":[{"type":"input_text","text":"GEN_NOTE"},{"type":"input_text","text":"HUMAN_NOTE"}],
                    "internal_chat_message_metadata_passthrough":{
                        "content_item_metadata":[{"provenance":{"type":x}} for x in labels]}}}
        self.write_events([row(["system","user"]), row(["user"])])
        ctx = self.context("codex").split("---")[0]
        self.assertNotIn("GEN_NOTE",ctx)
        self.assertEqual(ctx.count("HUMAN_NOTE"),1)
        self.write_events([row(["system","system"]),
                           {"type":"event_msg","payload":{"type":"user_message","message":"GEN_NOTE"}}])
        self.assertNotIn("GEN_NOTE",self.context("codex").split("---")[0])

    def test_agent_message_is_not_a_user_instruction(self):
        self.write_events([
            {"type":"USER_INPUT","source":"USER_EXPLICIT","content":"REAL_USER"},
            {"type":"USER_INPUT","source":"SYSTEM","content":"SYSTEM_ONLY"},
            {"type":"USER_INPUT","content":"[Message] sender=reader content=AGENT_ONLY"},
        ])
        ctx = self.context("antigravity")
        self.assertNotIn("SYSTEM_ONLY",ctx)
        self.assertIn("REAL_USER",ctx.split("---")[0])
        self.assertNotIn("AGENT_ONLY",ctx.split("---")[0])
        self.assertIn("AGENT_ONLY",ctx.split("### 子代理执行摘要")[-1])

    def test_first_two_and_latest_turns_survive_overflow_and_archive_recovery(self):
        self.write_events([{"role":"user","content":"HEAD_"+str(i)+"Z"*5200+"END_"+str(i)}
                           for i in range(20)])
        for client in ("claude","codex","archive"):
            if client == "archive":
                self.transcript.unlink()
            with self.subTest(source=client):
                ctx = self.context("codex" if client=="archive" else client)
                self.assertLessEqual(len(ctx),8000)
                for token in ("HEAD_0","HEAD_1Z","END_19","ANCHOR_PRIVATE","RECEIPT_PRIVATE"):
                    self.assertIn(token,ctx)
                self.assertNotIn("HEAD_12",ctx)

    def test_profile_overlay_bounds_each_source_and_prioritizes_recent_evidence(self):
        overlay = self.home/"fleet_profile.local.json"
        overlay.write_text(json.dumps({"runtime_tunables":{"compaction_recovery":{"per_client":{
            "codex":{"inline_total_chars":1800,"inline_user_item_chars":180,
                     "inline_guaranteed_head_turns":3,"inline_subagent_item_chars":150,
                     "recent_subagent_returns":2,"recent_subagent_window":3,
                     "priority_subagent_keywords":["solver"]}}}}}),encoding="utf-8")
        self.env["CAE_FLEET_PROFILE_LOCAL"]=str(overlay)
        self.write_events([{"role":"user","content":"BEGIN_"+str(i)+"X"*500+"TAIL_"+str(i)}
                           for i in range(12)])
        for i, (name, text) in enumerate((("solver","MOST_RECENT_OUTSIDE"+"Y"*300),
                                          ("solver","PROOF"+"Y"*500+"PROOF_END"),
                                          ("other","ONLY_STATUS"), ("other","MOST_RECENT_INSIDE"))):
            path = self.receipts/(str(i)+".json")
            path.write_text(json.dumps({"target":name,"summary":text}),encoding="utf-8")
            os.utime(path,(2000000000+i,2000000000+i))
        ctx = self.context("codex")
        self.assertLessEqual(len(ctx),1800)
        for token in ("BEGIN_0","BEGIN_1X","BEGIN_2","TAIL_11","ANCHOR_PRIVATE",
                      "PROOF","PROOF_END","MOST_RECENT_INSIDE","未知"):
            self.assertIn(token,ctx)
        for token in ("X"*181,"Y"*151,"ONLY_STATUS","MOST_RECENT_OUTSIDE","RECEIPT_PRIVATE"):
            self.assertNotIn(token,ctx)

    def test_codex_fallbacks_require_exact_session_and_user_content(self):
        self.transcript.unlink()
        root = self.home/".codex"
        sessions = root/"sessions"
        sessions.mkdir(parents=True)
        db = sqlite3.connect(root/"codex.db")
        try:
            db.execute("CREATE TABLE thread_items(thread_id TEXT, item_json TEXT, item_type TEXT)")
            db.execute("INSERT INTO thread_items VALUES (?,?,?)",
                       ("not-"+self.session,json.dumps({"content":"FOREIGN_SESSION"}),"userMessage"))
            db.commit()
        finally:
            db.close()
        trail = sessions/("rollout-"+self.session+".jsonl")
        trail.write_text(json.dumps({"type":"response_item","payload":{"role":"user","content":[
            {"type":"tool_result","content":"TOOL_ONLY"},{"type":"input_text","text":"USER_ONLY"}
        ]}})+"\n",encoding="utf-8")
        ctx = self.context("codex")
        self.assertNotIn("FOREIGN_SESSION",ctx)
        self.assertNotIn("TOOL_ONLY",ctx)
        self.assertIn("USER_ONLY",ctx)

    def test_incremental_only_keeps_boundaries_without_tool_reclassification(self):
        self.transcript.unlink()
        store = self.state/"session-context"
        store.mkdir(parents=True)
        archive = store/(self.session+"_user_prompts.jsonl")
        rows = [{"role":"user","content":"ORIGINAL"},{"role":"user","content":"SECOND"},
                {"role":"assistant","content":"NOT_HUMAN"},
                {"role":"user","content":"X"*4800+"LATEST"}]
        archive.write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf-8")
        ctx = self.context()
        self.assertIn("ORIGINAL",ctx)
        self.assertIn("SECOND",ctx)
        self.assertIn("LATEST",ctx)
        self.assertNotIn("NOT_HUMAN",ctx)

    def test_tight_budget_reserves_all_three_sources(self):
        overlay = self.home/"fleet_profile.local.json"
        self.env["CAE_FLEET_PROFILE_LOCAL"] = str(overlay)
        self.write_events([{"role":"user","content":token+"X"*5000+"END_"+token}
                           for token in ("ONE","TWO","THREE","FOUR")])
        for budget in (512,14000):
            with self.subTest(budget=budget):
                overlay.write_text(json.dumps({"runtime_tunables":{"compaction_recovery":{"per_client":{
                    "codex":{"inline_total_chars":budget,"inline_user_item_chars":14000}
                }}}}),encoding="utf-8")
                ctx = self.context("codex")
                self.assertLessEqual(len(ctx),min(8000,budget))
                for token in ("ONE","TWO","END_FOUR","ANCHOR_PRIVATE","RECEIPT_PRIVATE"):
                    self.assertIn(token,ctx)

    def test_incremental_submit_cannot_promote_tool_or_meta_messages(self):
        self.transcript.unlink()
        self.invoke("claude","UserPromptSubmit",isMeta=True,prompt="NOT_HUMAN")
        self.invoke("claude","UserPromptSubmit",prompt=[
            {"type":"tool_result","content":"NOT_HUMAN"},
            {"type":"text","text":"ONLY_USER"}])
        ctx = self.context()
        self.assertNotIn("NOT_HUMAN", ctx)
        self.assertIn("ONLY_USER", ctx)

    def test_mismatched_transcript_cannot_inject_assistant_or_subagent_summaries(self):
        for client in ("codex", "claude", "antigravity"):
            with self.subTest(client=client):
                fields = {} if client=="codex" else {"conversationId":"other", "sessionId":"other"}
                rows = [{"type":"session_meta","payload":{"id":"other"}}] if client=="codex" else []
                rows.extend([{"role":"user","content":"FOREIGN_REQUEST",**fields},
                             {"role":"assistant","content":"FOREIGN_RESULT",**fields},
                             {"type":"USER_INPUT","content":"[Message] sender=agent content=FOREIGN_AGENT",**fields}])
                self.write_events(rows)
                self.assertNotIn("FOREIGN_", self.context(client))

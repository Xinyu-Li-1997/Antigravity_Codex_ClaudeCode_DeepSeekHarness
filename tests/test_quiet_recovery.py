# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""通过真实单入口、合成会话验证可见告警与模型上下文隔离。"""
import json
import os
from pathlib import Path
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

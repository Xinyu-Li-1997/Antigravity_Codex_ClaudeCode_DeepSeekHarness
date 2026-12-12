# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""实际分发、跨端执行和科研结果的回归契约。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "template/user-guard/skills/cae-harness/scripts"
HOOKS = ROOT / "template/user-guard/hooks"
sys.path[:0] = [str(SCRIPTS), str(HOOKS), str(ROOT)]
import coverage_gate as cv
from _harness import grounding
import peer_agent
from _lib import sync_mirror
import session_context_loader


class ScientificContracts(unittest.TestCase):
    def test_numeric_sign_and_unit(self):
        for old, new, ok in (
            (r"$u=- 3$", r"$u=+ 3$", False),
            (r"$u=- 3$", r"$u=-3$", True),
            (r"$p=12\,\mathrm{Pa}$", r"$p=12\,\mathrm{kPa}$", False),
            (r"$p=12000\,\mathrm{Pa}$", r"$p=12\,\mathrm{kPa}$", True),
            ("12 MPa", "12 GPa", False), ("12 K", "12 J", False),
            ("12 kg/m^3", "12 kg/m^2", False), ("12 m/s", "12 mm/s", False),
            (r"$p=1\,\mathrm{Pa}\,\mathrm{s}$", r"$p=1\,\mathrm{Pa}$", False),
            (r"$u=-\qty{3}{\metre}$", r"$u=+\qty{3}{\metre}$", False),
            ("$E=2g$", "$E=0.002kg$", False),
            ("1 Pa s", "1 Pa", False), ("1 kJ", "1000 J", True),
            (r"$v=1\,\mathrm{mystery}$", r"$v=1\,\mathrm{other}$", False),
        ):
            with self.subTest(old=old, new=new):
                report, _ = grounding._compare_tex_conservation("fixture.tex", old, new)
                self.assertEqual(report["numbers_conserved"], ok, report)

    def test_lock_types_and_lineage(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            files = {"a.csv":b"1,2\n","b.csv":b"3,4\n","raw.dat":b"5\n"}
            for rel, data in files.items():
                (root / rel).write_bytes(data)
            spec = dict(cases=["c"], methods=["m"], global_artifacts=["a.csv","b.csv"],
                        active_batch_id="current", lineage_manifest="batch.json")
            locked = cv.canonical_spec_sha256(spec)
            def ref(name):
                return dict(path=name,sha256=hashlib.sha256(files[name]).hexdigest())
            def check(upstream):
                records = {name:dict(sha256=ref(name)["sha256"], upstream_inputs=[up])
                           for name,up in zip(spec["global_artifacts"], upstream)}
                (root/"batch.json").write_text(json.dumps(dict(batch_id="current",artifacts=records)))
                return cv.evaluate_coverage(root,spec,require_lock=True,expected_spec_sha256=locked)
            self.assertTrue(check([ref("raw.dat"),ref("a.csv")])["ok"])
            for bad in ([ref("a.csv"),ref("raw.dat")], [ref("b.csv"),ref("a.csv")],
                        ["raw.dat",ref("raw.dat")],[dict(path="raw.dat"),ref("raw.dat")]):
                with self.subTest(bad=bad):
                    self.assertFalse(check(bad)["ok"])
            self.assertNotEqual(cv.canonical_spec_sha256(dict(spec,lineage_manifest="other.json")),locked)

            check([ref("b.csv"),ref("a.csv")])
            partial = dict(spec,global_artifacts=["a.csv"])
            report = cv.evaluate_coverage(root,partial)
            self.assertIn("lineage_cycle", [r["category"] for r in report["violations"]])
            self.assertEqual(report["verified_artifact_count"],0)

    def test_typed_options(self):
        spec = dict(cases=["c"], methods=["m"], global_artifacts=["a.csv"])
        for key in ("allow_nonfinite","require_upstream_lineage"):
            self.assertTrue(cv._coverage_requirements({**spec,key:"false"})[-1])


class RuntimeContracts(unittest.TestCase):
    def test_privacy(self):
        card = {"apiBaseUrl":"https://example.invalid/?token=SYNTHETIC_ONLY"}
        self.assertNotIn("SYNTHETIC_ONLY", str(sync_mirror._deep_sanitize_dict(card)))
        turns = [{"user":"token=SYNTHETIC_ONLY", "assistant":"ok"}]
        self.assertNotIn("SYNTHETIC_ONLY", sync_mirror.format_turns_to_markdown(turns,"sample","fixture"))

    def test_receipt_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)/".agents/subagent_receipts"
            dest.mkdir(parents=True)
            (dest/"demo.json").write_text('{"summary":"test"}')
            rows = session_context_loader._collect_subagent_receipt_summaries(Path(td))
            self.assertNotIn("成功", str(rows))
            self.assertIn("未知",str(rows))

    def test_cannot_promise_clean_dsh_web(self):
        with tempfile.TemporaryDirectory() as td:
            cmd = [sys.executable,"-B",str(SCRIPTS/"peer_agent.py"),"--cwd",td,"--target","dsh",
                   "--preset","clean","--headed","--prompt","task","--dry-run"]
            p = subprocess.run(cmd, capture_output=True, timeout=20)
            self.assertEqual(p.returncode,2,p.stdout)

    def test_posix_parent_group_untouched(self):
        with mock.patch.object(sys,"platform","linux"), mock.patch.object(os,"getpgid",return_value=101,create=True), \
                mock.patch.object(os,"killpg",create=True) as group, mock.patch.object(os,"kill"):
            peer_agent.terminate_process_tree(202)
            group.assert_not_called()

    def test_no_cleanup_of_unowned_install(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td)/"project"
            target.mkdir()
            note = target/"notes.md"
            note.write_bytes(b"private")
            args = [sys.executable,"-B",str(ROOT/"install.py"),"--app","antigravity",
                    "--target-dir",str(target),"--no-zotero","--skip-test","--yes"]
            p = subprocess.run(args,capture_output=True,timeout=60)
            self.assertNotEqual(p.returncode,0)
            self.assertEqual(note.read_bytes(),b"private")
            self.assertEqual(list(target.iterdir()),[note])


class InstalledBehavior(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root/"home"
        self.home.mkdir()
        self.project = self.root/"project"
        self.project.mkdir()
        self.env = {**os.environ,"HOME":str(self.home),"USERPROFILE":str(self.home),
                    "CAE_FLEET_PROFILE_LOCAL":str(self.root/"missing"),"UGUARD_CLOUD_SYNC_DIR":"",
                    "CODEX_HOME":str(self.home/".codex"), "CLAUDE_CONFIG_DIR":str(self.home/".claude")}

    def invoke(self,*args,ok=True,cwd=None):
        proc = subprocess.run([sys.executable,"-B","-X","utf8", *map(str,args)],
                              cwd=cwd or self.project, env=self.env, capture_output=True,
                              text=True,encoding="utf-8",timeout=90)
        if ok:
            self.assertEqual(proc.returncode,0,proc.stderr)
        else:
            self.assertNotEqual(proc.returncode,0)
        return proc.stdout

    def test_standalone_skill_mirror_and_upgrade(self):
        dsh = self.home/".dsh"
        args = [ROOT/"install.py","--app","dsh","--dsh-home",dsh,"--skip-test","--no-zotero","--yes"]
        self.invoke(*args)
        skill = dsh/"skills/cae-harness"
        cli = skill/"scripts/cae_harness.py"
        out = self.root/"output"
        self.assertEqual(json.loads(self.invoke(cli,"sync-mirror","--json"))["status"],"skipped")
        self.invoke(cli,"sync-mirror","--dest",out,"--dry-run")
        self.assertFalse(out.exists())
        (self.project/"project_anchors.md").write_text("velocity\n")
        data = json.loads(self.invoke(cli,"sync-mirror","--dest",out))
        self.assertEqual(data["project_files_count"],1)
        self.assertEqual(len(list(out.rglob("project_anchors.md"))),2)
        for cmd in ("peer-agent","coverage-gate","release-gate","check-grounding","plan","task"):
            self.invoke(cli,cmd,"--help")
        extra = skill/"old.txt"
        extra.write_bytes(b"personal")
        obsolete = skill/"scripts/old.py"
        obsolete.write_bytes(b"retired")
        own = skill/".user-guard-owned.json"
        doc = json.loads(own.read_bytes())
        doc["files"]["scripts/old.py"] = hashlib.sha256(obsolete.read_bytes()).hexdigest()
        own.write_text(json.dumps(doc))
        self.invoke(*args)
        self.assertFalse(obsolete.exists())
        self.assertEqual(extra.read_bytes(),b"personal")
        doc["files"]["../outside"] = "0"*64
        own.write_text(json.dumps(doc))
        self.invoke(*args,ok=False)
        doc["files"].pop("../outside")
        own.write_text(json.dumps(doc))
        cli.write_bytes(b"local edit")
        self.invoke(*args,"--uninstall")
        self.assertEqual(cli.read_bytes(),b"local edit")
        self.assertEqual(extra.read_bytes(),b"personal")

    def test_project_export_scope_and_atomic_failure(self):
        dest = self.root/"cloud"
        with mock.patch.object(Path,"home",return_value=self.home), \
             mock.patch.object(sync_mirror,"export_cc_switch_plate",side_effect=AssertionError):
            secret = self.home/".codex/sessions"
            secret.mkdir(parents=True)
            (secret/"elsewhere.jsonl").write_text('{"role":"user","content":"OUTSIDE_PROJECT"}\n')
            home_result = sync_mirror.sync_mirror_batch(self.home,dest,"device")
            self.assertEqual(home_result["conversations_count"],0)
            for name in ("one","two"):
                project = self.root/name
                project.mkdir()
                (project/"project_anchors.md").write_text(name+"\napi_key=PRIVATE_SENTINEL\n")
                data = sync_mirror.sync_mirror_batch(project,dest,"device",full=True)
                self.assertEqual(data["conversations_count"],0)
            docs = list(dest.glob("mirrors/device/*/*/project/project_anchors.md"))
            self.assertEqual({f.read_text().splitlines()[0] for f in docs},{"one","two"})
            self.assertTrue(all("PRIVATE_SENTINEL" not in f.read_text() for f in docs))
            old = docs[0].read_bytes()
            with mock.patch.object(sync_mirror._core,"atomic_write_text",side_effect=OSError):
                with self.assertRaises(OSError):
                    sync_mirror._safe_write_text(docs[0],"replace")
            self.assertEqual(docs[0].read_bytes(),old)
            with self.assertRaises(ValueError):
                sync_mirror.sync_mirror_batch(project,dest,"../foreign")

    def test_documented_coverage_pipeline(self):
        import re
        text = (ROOT/"docs/workflow-guide.md").read_text(encoding="utf-8")
        spec = re.search(r"```json\n(.+?)\n```",text,re.S)[1]
        code = re.search(r"```python\n(.+?)\n```",text,re.S)[1]
        (self.project/"coverage_spec.json").write_text(spec,encoding="utf-8")
        tool = SCRIPTS/"coverage_gate.py"
        self.invoke(tool,"lock-spec","--spec","coverage_spec.json","--output",".cae/coverage.lock.json")
        cfg = json.loads(spec)
        batch = cfg["active_batch_id"]
        for name in ("data","results"):
            (self.project/name/batch).mkdir(parents=True)
        for i,case in enumerate(cfg["cases"]):
            for j,method in enumerate(cfg["methods"]):
                raw = self.project/"data"/batch/(case+"_"+method+".csv")
                raw.write_text(f"{i},{j}\n")
                plot = self.project/cfg["cell_artifacts"][0].format(case=case,method=method)
                plot.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="80">'
                                f'<line x1="5" y1="{5+i}" x2="90" y2="{50+j}" stroke="black"/></svg>')
        (self.project/cfg["global_artifacts"][0]).write_text("n,error\n1,2\n")
        self.invoke("-c",code)
        report=json.loads(self.invoke(tool,"check","--target",".","--spec","coverage_spec.json",
                                     "--lock-file",".cae/coverage.lock.json","--require-lock"))
        self.assertEqual(report["verified_artifact_count"],5)

    @unittest.skipUnless(os.name == "posix","POSIX real process group")
    def test_posix_timeout_preserves_parent(self):
        script = "import time;time.sleep(60)"
        # 测试进程单独成组；即使驱动回归也不会向测试框架发信号。
        runner = ("import sys,os;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
                  "import peer_agent as peer; "
                  "peer.resolve_target_binary=lambda target:sys.executable;"
                  "peer.build_command=lambda *a,**k:[sys.executable,'-c',sys.argv[2]];"
                  "code,doc=peer.run_peer_agent('codex','check',cwd=os.getcwd(),timeout=0.5);"
                  "assert code==124,doc;print('parent-ok')")
        p=subprocess.run([sys.executable,"-B","-c",runner,str(SCRIPTS),script],cwd=self.project,
                         capture_output=True,timeout=10,start_new_session=True,env=self.env)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertIn(b"parent-ok",p.stdout)

    def test_preserve_unowned_shared_files(self):
        for client,ext in (("codex","toml"),("claude","md")):
            root = self.home / ("."+client)
            items = [root/"hooks/state/personal.md",root/"hooks/logs/custom.log",
                     root/"hooks/_lib/uguard_core.py",root/"hooks/status_guard.py",
                     root/("agents/peer-agy."+ext)]
            for f in items:
                f.parent.mkdir(exist_ok=True, parents=True)
                f.write_bytes(b"custom")
            self.invoke(ROOT/"install.py","--uninstall","--app",client,"--"+client+"-home",root,"--yes")
            for f in items:
                self.assertEqual(f.read_bytes(),b"custom")

    def test_legacy_backup_reinstall(self):
        target = self.home/"plugins/user-guard"
        args = [ROOT/"install.py","--app","antigravity","--target-dir",target,"--skip-test","--no-zotero","--yes"]
        self.invoke(*args)
        (target/".user-guard-owned.json").unlink()
        (target/"README.md").write_bytes(b"local-v1")
        (target/"notes.txt").write_bytes(b"personal")
        self.invoke(*args)
        self.invoke(*args,"--uninstall")
        self.invoke(*args,"--uninstall")
        self.invoke(*args)
        self.assertEqual((target/"notes.txt").read_bytes(),b"personal")
        backup = target/".user-guard-backup"/hashlib.sha256(b"local-v1").hexdigest()/"README.md"
        self.assertEqual(backup.read_bytes(),b"local-v1")

    def test_replay_event_order(self):
        import packet_review as review
        start = {"type":"thread.started","thread_id":"fixture"}
        body = {"type":"item.completed","item":{"type":"agent_message","text":"{}"}}
        end = {"type":"turn.completed"}
        init = {"type":"system","subtype":"init","session_id":"independent"}
        result = {"type":"result","subtype":"success","session_id":"independent","result":"{}"}
        encode = lambda seq: "\n".join(map(json.dumps,seq))
        self.assertEqual(review._result("claude",encode([init,result]))[0],"independent")
        for engine,stream in (("codex",[start,end,body]), ("codex",[start,body,end,body]),
                              ("claude",[init,result,init]),("claude",[init,init,result])):
            with self.assertRaises(ValueError):
                review._result(engine,encode(stream))

    def test_complete_manifest_and_imports(self):
        import runpy
        import importlib
        state = runpy.run_path(str(ROOT/"template/user-guard/skills/fleet-evolve/scripts/fleet_state.py"))
        covered = set(state["_collect_core_manifest_paths"](ROOT))
        if (ROOT/".git").exists():
            listed = subprocess.check_output(["git","ls-files","--cached","--others","--exclude-standard","-z"],
                                             cwd=ROOT,env=dict(os.environ)).decode().split("\0")
            current = {f for f in listed if f and (ROOT/f).is_file()}
            self.assertEqual(current,covered)
        import _harness
        for name in _harness.SUBMODULES:
            module = importlib.import_module("_harness."+name)
            self.assertEqual(Path(module.__file__).resolve(),(SCRIPTS/"_harness"/(name+".py")).resolve())
        versions = json.loads((ROOT/".timestamps/release-evidence.json").read_bytes())["versions"]
        self.assertEqual(len({r["tag"] for r in versions}),len(versions))
        for entry in versions:
            self.assertRegex(entry["commit"],r"^[0-9a-f]{40}$")

# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""手动全量入口的覆盖、跨侧边界、隐私与版本来源。"""
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
FLEET = ROOT / "template/user-guard/skills/fleet-evolve/scripts"
HARNESS = ROOT / "template/user-guard/skills/cae-harness/scripts"
sys.path[:0] = [str(FLEET), str(HARNESS)]
try:
    import fleet_scan as scan
finally:
    del sys.path[:2]


class FullScan(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.object(Path, "home", return_value=self.home))
        stack.enter_context(patch.dict(scan.os.environ, {
            'HOME':str(self.home), 'USERPROFILE':str(self.home),
            'SystemRoot':scan.os.environ.get('SystemRoot','')}, clear=True))
        self.api = SimpleNamespace(
            _is_wsl=lambda:False,
            detect_installed_apps=Mock(return_value={c: {"cli_candidates": [], "private":"SECRET"}
                                                       for c in scan.CLIENTS}),
            audit_upgrade_status=Mock(return_value={"summary": {"all_aligned":True,
                                              "evaluated_clients":list(scan.CLIENTS)},
                                              "claude":{"model_mapping":"SECRET"}}),
            _read_desktop_app_version=Mock(return_value=None))
        stack.enter_context(patch.object(scan, "discover_installed_models", return_value={
            "clients":{"claude":{"models":[{"slug":"SECRET","evidence":"client_config"}]}}}))
        stack.enter_context(patch.object(scan, "_sdks", return_value=[
            scan._entry(c, "sdk", h, "not_found", "python_metadata" if h=="python" else "global_package")
            for c,h in (("claude","python"), ("claude","npm"), ("codex","npm"), ("antigravity","python"))]))
        self.network = stack.enter_context(patch("surface_releases._lookup", side_effect=AssertionError))
        self.run_command = stack.enter_context(patch.object(scan, "_run", side_effect=AssertionError))

    def test_four_clients_and_editor_grid_even_on_an_empty_host(self):
        out = scan.scan(ROOT, self.api, offline=True, local_only=True)
        self.assertTrue(out["summary"]["inventory_complete"])
        self.assertTrue(out["summary"]["needs_review"])
        self.assertFalse(out["online"])
        self.assertNotIn("SECRET", json.dumps(out))
        self.assertNotIn(str(self.home), json.dumps(out))
        self.assertEqual(list(self.home.iterdir()), [])
        self.network.assert_not_called()
        self.run_command.assert_not_called()
        self.api.detect_installed_apps.assert_called_once_with(verify_cli=True, local_only=True)
        env, = out["environments"]
        for c in ("antigravity","codex","claude","dsh"):
            rows = [r for r in env["rows"] if r["client"] == c]
            self.assertTrue({"cli","app","models","plugins","managed"} <= {r["surface"] for r in rows})
            self.assertTrue({"vscode","vscode_server","jetbrains","cursor","antigravity_ide"} <=
                            {r["host"] for r in rows if r["surface"] == "extension"})
        self.assertEqual(env["coverage"]["reported"], env["coverage"]["expected"])
        self.assertFalse(any(r.get("comparison") == "current" for r in env["rows"]))

    def test_missing_surface_cannot_be_hidden_by_aligned_audit_or_duplicate(self):
        env = scan._local(ROOT, self.api, "linux")
        env["rows"] = [r for r in env["rows"] if r["surface"] != "ide"]
        env["rows"].append(env["rows"][0])
        with patch.object(scan, "_local", return_value=env):
            result = scan.scan(ROOT, self.api, offline=True, local_only=True)
        self.assertFalse(result["summary"]["inventory_complete"])
        self.assertEqual(env["coverage"]["missing"], ["antigravity.ide.linux"])

    def test_peer_reclassification_drops_provisional_comparisons(self):
        old = scan._entry("antigravity", "ide_server", "wsl", "installed", "product",
                          "1.0.0", build_hash="past")
        current = scan._entry("antigravity", "ide_server", "wsl", "installed", "product",
                              "2.0.0", build_hash="live")
        env = {"system":"wsl","rows":[old,current]}
        win = {"system":"windows","rows":[scan._entry("antigravity", "ide", "windows", "installed",
                                                       "product","2.0.0",build_hash="live")]}
        scan._assess(env, {}, {})
        self.assertEqual(old["comparison"],"unknown")
        scan._match_ide([win,env])
        scan._assess(env, {}, {})
        self.assertEqual(old["status"],"cached")
        self.assertNotIn("comparison",old)
        self.assertEqual(current["windows_ide"],"build_matched")

    def test_argv_wrapper_and_app_are_one_installation(self):
        binary = self.home / "opt" / "antigravity" / "antigravity"
        wrapper = self.home / "bin" / "antigravity"
        for path in (binary,wrapper):
            path.parent.mkdir(parents=True)
        binary.write_bytes(b"package")
        wrapper.write_bytes(b"#!/bin/sh\nexec " + bytes(binary) + b" --option\n")
        rows = scan.local_inventory(self.home,system="linux",environ={},
                                    app_paths={"antigravity":[binary,wrapper]},read_version=lambda p:"2.0.0")
        self.assertEqual(len([r for r in rows if r["client"]=="antigravity" and r["surface"]=="app"]),1)

    def test_partial_peer_is_reported_without_forwarding_raw_output(self):
        with patch.object(scan, "_sides", return_value=[
                ("wsl",None,"stopped"), ("wsl",["wsl.exe"],None)]):
            self.run_command.side_effect = ["private-output"]
            result = scan.scan(ROOT, self.api, offline=True, local_only=False)
        self.assertEqual(len(result["summary"]["incomplete_environments"]),2)
        self.assertEqual(result["environments"][1]["errors"], ["stopped"])
        self.assertNotIn("private-output",json.dumps(result))
        self.assertEqual(self.run_command.call_args.args[0][-3:], ["--full-scan","--offline","--local-only"])

    def _merged(self, peer):
        self.run_command.side_effect = [json.dumps(peer)]
        with patch.object(scan, "_sides", return_value=[("wsl", ["wsl.exe"], None)]):
            return scan.scan(ROOT,self.api,offline=True,local_only=False)

    def _peer_fixture(self):
        env = scan._local(ROOT, self.api, "wsl")
        env["architecture"] = "arm64"
        cli = next(r for r in env["rows"] if r["surface"]=="cli" and r["client"]=="codex")
        cli.update(version="2.0.0",status="installed",candidates=[
            dict(version="1.0.0",source="path",status="ok",distribution="standalone",selected=False)])
        return {"schema":1, "scope":"local", "online":False, "environments":[env],
                "summary":{"inventory_complete":True}},env,cli

    def test_peer_projection_scrubs_extra_fields_and_recomputes_coverage(self):
        peer, env, cli = self._peer_fixture()
        for obj in (peer,env,env["audit"],env["trust"],cli,cli["candidates"][0]):
            obj["private"] = "PRIVATE_MARKER"
        cli["release_key"] = "PRIVATE_MARKER"
        cli["candidates"][0]["vs_selected"] = "PRIVATE_MARKER"
        env["coverage"] = {"expected":1,"reported":1,"missing":["PRIVATE_MARKER"]}
        result = self._merged(peer)
        self.assertNotIn("PRIVATE_MARKER",json.dumps(result))
        side = result["environments"][1]
        self.assertEqual(side["architecture"],"arm64")
        self.assertEqual(side["coverage"],result["environments"][0]["coverage"])
        self.assertTrue(result["summary"]["inventory_complete"])
        cx = next(r for r in side["rows"] if r["surface"]=="cli" and r["client"]=="codex")
        self.assertEqual(cx["candidates"][0]["vs_selected"],"update_available")

    def test_bad_peer_does_not_abort_other_environments(self):
        for bad in ("candidate","row_key","summary","evidence","candidate_source","count","audit","trust","version"):
            with self.subTest(bad=bad):
                peer,env,cli=self._peer_fixture()
                if bad=="candidate":
                    cli["candidates"]=[None]
                elif bad=="row_key":
                    cli["host"]=["PRIVATE_MARKER"]
                elif bad=="summary":
                    peer["summary"]=None
                elif bad=="evidence":
                    env["rows"].append(scan._entry("codex","models","wsl","observed","discover_models",
                                                   by_evidence={"PRIVATE_MARKER":1}))
                elif bad=="candidate_source":
                    cli["candidates"][0]["source"]="PRIVATE_MARKER"
                elif bad=="count":
                    env["trust"]["managed_count"]=True
                elif bad=="audit":
                    env["audit"]["recommended_actions"]=[{"path":"PRIVATE_MARKER"}]
                elif bad=="trust":
                    env["trust"]=[None]
                else:
                    cli["version"]="1.2.3-PRIVATE_MARKER"
                result = self._merged(peer)
                self.assertNotIn("PRIVATE_MARKER",json.dumps(result))
                first,second=result["environments"]
                self.assertEqual(first["coverage"]["missing"],[])
                self.assertEqual(second["errors"],["invalid_peer_report"])
                self.assertFalse(result["summary"]["inventory_complete"])

    def test_unmatched_old_ide_is_a_conflict_unless_matching_build_exists(self):
        for matched in (True,False):
            with self.subTest(matched=matched):
                windows=scan._local(ROOT,self.api,"windows")
                windows["rows"].append(scan._entry("antigravity","ide","windows","installed","ide_product",
                                                   "2.0.0",build_hash="a"*16))
                peer,env,_=self._peer_fixture()
                for version in (["1.0.0","2.0.0"] if matched else ["1.0.0"]):
                    env["rows"].append(scan._entry("antigravity","ide_server","wsl","installed",
                                                  "ide_server_product",version,build_hash="a"*16))
                with patch.object(scan,"_local",return_value=windows):
                    result=self._merged(peer)
                self.assertEqual("wsl-2.antigravity.ide_server.wsl" in result["summary"]["conflicts"],not matched)

    def test_partial_peer_and_msix_candidates(self):
        peer,env,cli = self._peer_fixture()
        cli.update(selected_source="msix", selection="partial")
        cli["candidates"].append({"source":"msix","status":"unknown_version","version":None,
                                  "distribution":"msix_bundled","selected":False})
        cli["candidates"].append({"source":"local","status":"ok","version":"1.0.0-alpha.4.1"})
        env["errors"].append("audit_read_error")
        peer["summary"]["inventory_complete"]=False
        failed = subprocess.CalledProcessError(2,["probe"],output=json.dumps(peer))
        self.run_command.side_effect=[failed]
        side = scan._peer("wsl",["probe"],None)
        self.assertEqual(side["errors"],["audit_read_error","partial_peer_scan"])
        self.assertEqual(side["architecture"],"arm64")
        selected = next(r for r in side["rows"] if r.get("selected_source")=="msix")
        self.assertEqual(selected["candidates"][1]["status"],"unknown_version")
        self.assertEqual(selected["candidates"][2]["version"],"1.0.0-alpha.4.1")

    def test_bundled_dsh_uses_selected_desktop_channel(self):
        app = self.home/"chosen/DeepSeek Harness.exe"
        cli = app.parent/"resources/runtime/cli/bin/dsh.cmd"
        self.api.detect_installed_apps.return_value["dsh"].update(
            native_binary=str(cli), native_desktop_binary=str(app))
        inventory = [scan._entry("dsh","app","windows","installed","desktop_metadata",
                                 "1.0.0", release_channel="nightly")]
        with patch.object(scan,"local_inventory",return_value=inventory), \
                patch.object(scan,"_dsh_channel",return_value="stable") as channel:
            env=scan._local(ROOT,self.api,"windows")
        channel.assert_called_once_with(app)
        chosen=next(r for r in env["rows"] if r["surface"]=="cli" and r["client"]=="dsh")
        self.assertEqual(chosen["release_channel"],"stable")
        self.assertTrue(chosen["bundled"])

    def test_user_metadata_without_site_activation(self):
        root = self.home/"user-site"
        folder = root/"claude_agent_sdk-0.2.30.dist-info"
        folder.mkdir(parents=True)
        (root/"should-not-execute.pth").write_text("import sys; sys.exit(1)\n", encoding="utf-8")
        before = sys.path.copy()
        with patch("site.getusersitepackages",return_value=str(root)):
            path = folder/"METADATA"
            path.write_bytes(b"Name: wrong-package\nVersion: 9.9.9\n")
            self.assertIsNone(scan._user_sdk_version("claude-agent-sdk", self.home))
            path.write_bytes(b"Name: claude-agent-sdk\nVersion: 0.2.30\n")
            self.assertEqual(scan._user_sdk_version("claude-agent-sdk", self.home),"0.2.30")
        self.assertEqual(sys.path,before)

    def test_probe_running_only_and_keep_each_distribution(self):
        self.api._wsl_distro_list = Mock(side_effect=[["A", "B", "C"], ["B","C"]])
        self.run_command.side_effect = ["/mnt/c/repo/install.py"] * 2
        from pathlib import PureWindowsPath
        with patch.object(Path, "is_file", return_value=True):
            sides = list(scan._sides(PureWindowsPath("C:/repo"), self.api, "windows"))
        self.assertEqual(sides[0], ("wsl",None,"stopped"))
        self.assertEqual([s[1][2] for s in sides[1:]], ["B","C"])
        self.assertEqual(self.run_command.call_count,2)

    def test_cross_side_build_and_channel_binding(self):
        row = scan._entry
        win = {"system":"windows", "rows":[
            row("antigravity","ide","windows","installed","product","2.0.0",build_hash="one"),
            row("shared","extension_host","vscode","installed","product","1.0.0",build_hash="editor"),
            row("codex","app","windows","installed","pe","2.0.12345",package_version="2.0.12.0"),
            row("dsh","app","windows","installed","feed","2.0.0",release_channel="stable"),
            row("dsh","cli","windows","installed","client_binary","2.0.0",candidates=[],
                release_channel="stable",bundled=True),
            row("claude","extension","vscode","installed","index","2.0.0",
                extension_id="anthropic.claude-code",pinned=True),
        ]}
        wsl = {"system":"wsl", "rows":[
            row("antigravity","ide_server","wsl","installed","server","2.0.0",build_hash="one"),
            row("antigravity","ide_server","wsl","installed","server","2.0.0",build_hash="other"),
            row("antigravity","ide_launcher","wsl","interop","windows_path"),
            row("shared","extension_host","vscode_server","installed","product","1.0.0",build_hash="prior"),
        ]}
        scan._match_ide([win, wsl])
        rows = wsl["rows"]
        self.assertEqual(rows[0]["windows_ide"], "build_matched")
        self.assertEqual(rows[1]["windows_ide"], "build_mismatch")
        self.assertEqual(rows[2]["provider_version"], "2.0.0")
        self.assertEqual(rows[3]["windows_editor"], "different_build")
        refs = {"codex.app:windows":"2.0.12.0","dsh.app:windows:stable":"2.0.0","dsh.cli":"1.0.0",
                "extension:anthropic.claude-code:windows":"2.1.0"}
        catalog = {key:{"version":v, "status":"verified"} for key,v in refs.items()}
        scan._assess(win, catalog, {})
        self.assertEqual([r["comparison"] for r in win["rows"][2:]],
                         ["current","current","current","update_available"])

    def test_windows_bundle_identity_survives_projection_without_paths(self):
        import runpy
        project = runpy.run_path(str(ROOT/"install.py"))["_cli_candidate_summary"]
        for rel,expected in (("WindowsApps/Codex/app/resources/codex.exe","msix_bundled"),
                             ("OpenAI/Codex/bin/hidden/codex.exe","desktop_managed"),
                             ("codex-package/bin/codex.exe","standalone")):
            path = str(self.home / "private-marker" / rel)
            summary = project("codex", {"path":path,"version":"1.0.0"}, path)
            self.assertNotIn("private-marker",json.dumps(summary))
            self.assertEqual(summary["distribution"],expected)
            self.assertTrue(summary["selected"])

    def test_running_daemon_does_not_inherit_package_version(self):
        self.run_command.side_effect = [json.dumps({"status":"running","managedCodexVersion":"2.0.0",
                                                   "appServerVersion":"1.0.0","socketPath":"SECRET"})]
        row = scan._daemon("codex","linux")
        self.assertEqual(row["version"],"1.0.0")
        self.assertNotIn("SECRET",json.dumps(row))

    def test_mixed_scan_and_write_requests_are_rejected_before_discovery(self):
        for flags in (["--full-scan","--yes"],["--full-scan","--uninstall"],["--full-scan","--app","all"],
                      ["--offline"],["--local-only"],["--full-sc"]):
            with self.subTest(flags=flags):
                proc = subprocess.run([sys.executable,"-B","-X","utf8",str(ROOT/"install.py"),*flags],
                                      cwd=self.home,capture_output=True)
                self.assertEqual(proc.returncode,2)
                self.assertIn(b"usage:",proc.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_document_modes_and_unsupported_headed_skills(self):
        for mode, expected in (("software",0),("doc",0),("axioms",2)):
            proc = subprocess.run([sys.executable,"-B","-X","utf8",str(HARNESS/"cae_harness.py"),
                                   "check-grounding","--target",str(ROOT/"README.md"),"--mode",mode],
                                  cwd=ROOT,capture_output=True)
            self.assertEqual(proc.returncode,expected,proc.stderr)
            if not expected:
                self.assertEqual(json.loads(proc.stdout)["mode"],"software")
            else:
                self.assertIn(b"axiom_gate.py",proc.stderr)
        proc = subprocess.run([sys.executable,"-B","-X","utf8",str(HARNESS/"peer_agent.py"),
                               "--target","agy","--headed","--no-skills","--prompt","test","--dry-run"],
                              cwd=self.home,capture_output=True)
        self.assertEqual(proc.returncode,2)
        self.assertFalse((self.home/".agents").exists())

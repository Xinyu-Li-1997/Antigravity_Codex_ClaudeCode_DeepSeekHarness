# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""只用合成目录核验桌面应用、服务器、守护进程和编辑器扩展。"""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / "template/user-guard/skills/fleet-evolve/scripts"
sys.path.insert(0, str(SCRIPTS))
from surface_inventory import CLIENT_SURFACES, EXTENSION_HOSTS, local_inventory


class TestSurfaceInventory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / "fake-user"
        self.home.mkdir()
        self.env = {"APPDATA":str(self.home / "roaming"), "LOCALAPPDATA":str(self.home / "local"),
                    "ProgramFiles":str(self.root / "apps")}
        self.apps = {}
        self.launch = self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError))

    def put(self, name, doc=None):
        path = self.home / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(json.dumps(doc) if doc is not None else "fixture", encoding="utf-8")
        return path

    def scan(self, system="wsl", callback=lambda path:"9.0.0"):
        def snapshot():
            return {f.relative_to(self.root): (f.lstat().st_mtime_ns, f.lstat().st_size)
                    for f in self.root.rglob("*")}
        before = snapshot()
        result = local_inventory(self.home, system=system, environ=self.env,
                                 app_paths=self.apps, read_version=callback)
        self.assertEqual(snapshot(), before)
        self.launch.assert_not_called()
        rendered = json.dumps(result)
        for private in ("fake-user", "PRIVATE_SENTINEL", "a"*40, "b"*40):
            self.assertNotIn(private, rendered)
        for row in result:
            self.assertIn(row["status"], {"installed","cached","incompatible","not_found","unknown"})
            self.assertTrue({"client","surface","host","status","version","source"} <= row.keys())
        return result

    def test_complete_even_when_absent(self):
        rows = self.scan()
        for client, surfaces in CLIENT_SURFACES.items():
            own = [row for row in rows if row["client"] == client]
            self.assertEqual(set(surfaces), {row["surface"] for row in own})
            self.assertEqual(set(EXTENSION_HOSTS), {row["host"] for row in own if row["surface"] == "extension"})
        self.assertFalse(any(row["status"] == "installed" for row in rows))

    def test_ide_uses_product_not_editor_kernel_and_compares_build(self):
        self.put("local/Programs/antigravity/Antigravity.exe")
        self.put("local/Programs/Antigravity IDE/Antigravity IDE.exe")
        meta = dict(applicationName="antigravity-ide", ideVersion="2.40.0", version="1.107.0", commit="a"*40)
        self.put("local/Programs/Antigravity IDE/resources/app/product.json", meta)
        for v, commit in (("2.40.0", "a"*40), ("2.40.0", "b"*40), ("2.30.0", "a"*40)):
            server = f".antigravity-ide-server/bin/{v}-{commit}/"
            self.put(server+"product.json",dict(meta,ideVersion=v,commit=commit))
            self.put(server+"bin/antigravity-ide-server")
        self.put(".antigravity-server/bin/2.29.1/language_server")
        self.put(".antigravity-hub-server/bin/2.40.0/language_server")
        rows = [r for r in self.scan("windows") if r["client"] == "antigravity"]
        ide = next(r for r in rows if r["surface"]=="ide")
        self.assertEqual(ide["version"], "2.40.0")
        self.assertEqual(ide["build_hash"], hashlib.sha256(b"a"*40).hexdigest()[:16])
        self.assertIn(("app","9.0.0"), [(r["surface"],r["version"]) for r in rows])
        self.assertCountEqual([(r["status"],r["version"]) for r in rows if r["surface"]=="ide_server"],
                              [("installed","2.40.0"),("incompatible","2.40.0"),("cached","2.30.0")])
        self.assertCountEqual([(r["status"],r["version"]) for r in rows if r["surface"]=="app_server"],
                              [("installed","2.40.0"),("cached","2.29.1")])

    def test_daemon_selection_is_not_highest_cache(self):
        packages = self.home / ".codex/packages/app-server-daemon"
        for v in ("0.101.0","0.102.0"):
            prefix = packages / "releases" / f"{v}-x86_64-unknown-linux-gnu"
            self.put(prefix / "codex-package.json", {"version":v, "entrypoint":"bin/codex"})
            self.put(prefix / "bin/codex")
        current = packages / "current"
        try:
            current.symlink_to("releases/0.101.0-x86_64-unknown-linux-gnu", target_is_directory=True)
        except OSError:
            self.put(current / "codex-package.json", {"version":"0.101.0"})
            self.put(current / "bin/codex")
        own = [r for r in self.scan() if r["surface"]=="daemon"]
        self.assertEqual([r["version"] for r in own if r["status"]=="installed"], ["0.101.0"])
        self.assertIn("0.102.0", [r["version"] for r in own if r["status"]=="cached"])

    def test_registered_and_cached_extensions_are_separate(self):
        root = ".vscode-server/extensions/"
        key = "anthropic.claude-code"
        for v in ("1.0.0","2.0.0"):
            self.put(root+key+"-"+v+"/package.json",{"publisher":"Anthropic","name":"claude-code","version":v})
        self.put(root+"extensions.json",[{"identifier":{"id":key},"version":"2.0.0",
            "relativeLocation":key+"-2.0.0", "metadata":{"targetPlatform":"linux-x64",
                                                      "pinned":True, "isPreReleaseVersion":False}}])
        self.put(".vscode/extensions/openai.chatgpt-1.0.0/package.json",
                 {"publisher":"impostor","name":"chatgpt","version":"1.0.0"})
        self.put(".vscode/extensions/dsh-third-party/package.json",
                 {"name":"deepseek-harness","publisher":"third-party","version":"1.0.0"})
        rows = self.scan()
        own = [r for r in rows if r["client"]=="claude" and r["host"]=="vscode_server"]
        active = next(r for r in own if r["registered"])
        self.assertIs(active["pinned"], True)
        self.assertIs(active["prerelease"], False)
        self.assertEqual({(r["version"],r["status"],r["registered"]) for r in own},
                         {("1.0.0","cached",False),("2.0.0","installed",True)})
        self.assertFalse(any(r["host"]=="vscode" and r["status"]=="installed" for r in rows))
        self.assertTrue(any(r["host"]=="vscode_server" and r["status"]=="incompatible"
                            for r in self.scan("windows")))

    def test_insiders_portable_and_jetbrains(self):
        self.env["VSCODE_PORTABLE"] = str(self.home/"portable/data")
        for folder in ("portable/data", ".vscode-server-insiders"):
            key = "google.google-antigravity"
            self.put(f"{folder}/extensions/{key}-1.2.3/package.json",
                     dict(publisher="google", name="google-antigravity",version="1.2.3"))
            self.put(f"{folder}/extensions/extensions.json",
                     [{"identifier":{"id":key},"version":"1.2.3","relativeLocation":key+"-1.2.3"}])
        lib = self.home/".local/share/JetBrains/Idea/plugins/claude/lib"
        lib.mkdir(parents=True)
        with zipfile.ZipFile(lib/"plugin.jar","w") as jar:
            jar.writestr("META-INF/plugin.xml",
                         "<idea-plugin><id>com.anthropic.code.plugin</id><version>1.2.0</version></idea-plugin>")
        installed = {r["host"] for r in self.scan() if r["status"]=="installed"}
        self.assertEqual(installed, {"vscode_portable", "vscode_insiders_server", "jetbrains"})

    def test_broken_metadata_and_untrusted_locations(self):
        self.put(".vscode/extensions/extensions.json", [{
            "identifier":{"id":"openai.chatgpt"}, "version":"1.2.0",
            "location":{"path":"//PRIVATE_SENTINEL/share/extension"}}])
        self.put(".antigravity-ide-server/bin/stale/product.json",
                 {"version":"1.107.0","applicationName":"antigravity-ide"})
        self.apps["claude"] = ["//PRIVATE_SENTINEL/share/Claude.exe"]
        rows = self.scan(callback=lambda path:self.fail("不得查阅越界候选"))
        self.assertFalse(any(r["status"]=="installed" for r in rows))
        self.assertIn("unknown", {r["status"] for r in rows if r["host"]=="vscode" and r["client"]=="codex"})
        self.assertTrue(all(r["version"] is None for r in rows if r["surface"]=="ide_server"))

    def test_vscode_host_nested_product_and_server_pairing(self):
        root = self.home/"apps/Microsoft VS Code"
        self.env["ProgramFiles"] = str(root.parent)
        self.put(root/"Code.exe")
        manifest = root/"Code.VisualElementsManifest.xml"
        manifest.write_text('<Application><VisualElements Square150x150Logo="aaaaaaaaaa/resources/app/image.png"/></Application>')
        for c,v in (("a","1.150.0"),("b","1.149.0")):
            self.put(root/(c*10)/"resources/app/product.json", {"applicationName":"code","version":v,"commit":c*40})
        self.put(root/"data/extensions/openai.chatgpt-1.0.0/package.json",
                 {"publisher":"openai", "name":"chatgpt", "version":"1.0.0"})
        windows = self.scan("windows")
        self.assertTrue(any(r["host"]=="vscode_portable" and r["extension_id"]=="openai.chatgpt"
                            and r["status"]=="cached" for r in windows))
        host = [r for r in windows if r["surface"]=="extension_host" and r["host"]=="vscode"]
        self.assertCountEqual([(r["version"],r["status"]) for r in host],
                              [("1.150.0","installed"), ("1.149.0","cached")])
        for folder,commit in ((".vscode-server/bin/"+"b"*40, "b"),
                              (".vscode-server/cli/servers/Stable-"+"a"*40+"/server","a")):
            self.put(folder+"/product.json",{"version":"1.149.0" if commit=="b" else "1.150.0",
                                             "applicationName":"code","commit":commit*40})
            self.put(folder+"/bin/code-server")
        server = [r for r in self.scan() if r["surface"]=="extension_host" and r["host"]=="vscode_server"]
        self.assertEqual({r["build_hash"] for r in server},{r["build_hash"] for r in host})

    def test_junction_prefix_must_not_authorize_external_paths(self):
        import surface_inventory as inventory
        self.assertEqual(inventory._link_text(r"\\?\C:\sandbox\releases\child"),
                         r"C:\sandbox\releases\child")
        for raw in (r"\\server\share\child",r"\\?\UNC\server\share\child", r"\\.\C:\device"):
            self.assertIsNone(inventory._link_text(raw))

    def test_msix_identity_is_separate_from_application_version(self):
        app = self.put("package/app/Codex.exe")
        self.apps["codex"] = [app]
        meta = app.parent.parent/"AppxManifest.xml"
        for name, expected in (("OpenAI.Codex", "26.1209.2770.0"), ("unrelated", None)):
            with self.subTest(name=name):
                meta.write_text('<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">'
                                f'<Identity Name="{name}" Version="26.1209.2770.0"/></Package>', encoding="utf-8")
                row = next(r for r in self.scan("windows") if r["client"]=="codex" and r["surface"]=="app")
                self.assertEqual(row["version"],"9.0.0")
                self.assertEqual(row.get("package_version"), expected)

    def test_dsh_channel_is_bound_to_official_feed(self):
        exe = self.put("dsh/DeepSeek Harness.exe")
        self.apps["dsh"] = [exe]
        update = exe.parent / "resources/app-update.yml"
        update.parent.mkdir()
        url = "https://download.deepseek.com/dsh-desk/feeds/win-x64/"
        for content, expected in (
            (f"provider: generic\nurl: {url}\nchannel: nightly\n", "nightly"),
            (f'url: "{url}"\nchannel: stable\n', "stable"),
            (f"url: {url}\nchannel: stable\npublisherName:\n  - CN=Publisher\n", "stable"),
            (f"url: {url}?PRIVATE_SENTINEL\nchannel: stable\n", None),
            (f"url: {url}\nurl: https://example.invalid/\nchannel: stable\n", None),
            (f"url: {url}\nchannel: nightly\nchannel: stable\n", None),
            (f"url: {url}\nchannel: testing\n", None),
        ):
            with self.subTest(expected=expected):
                update.write_text(content, encoding="utf-8")
                row = next(r for r in self.scan("windows") if r["client"]=="dsh" and r["surface"]=="app")
                self.assertEqual(row.get("release_channel"), expected)

    def test_external_daemon_pointer_is_not_selected(self):
        (self.home/".codex/packages/app-server-daemon/releases").mkdir(parents=True)
        outside = self.root/"external"
        self.put(outside/"codex-package.json", {"version":"99.0.0"})
        self.put(outside/"bin/codex")
        with patch.object(Path, "readlink", return_value=outside):
            daemon = [r for r in self.scan() if r["surface"]=="daemon"]
        self.assertEqual([(r["status"],r["version"]) for r in daemon],[("unknown",None)])

    def test_invalid_registry_and_obsolete_packages_are_not_active(self):
        root = self.home/".cursor/extensions"
        key = "openai.chatgpt"
        name = f"{key}-1.2.3"
        self.put(root/name/"package.json", {"publisher":"openai", "name":"chatgpt", "version":"1.2.3"})
        self.put(root/"extensions.json")
        def cursor(client):
            return next(r for r in self.scan() if r["client"]==client and r["host"]=="cursor")
        self.assertEqual(cursor("codex")["status"],"unknown")
        self.assertEqual(cursor("claude")["status"],"unknown")
        self.put(root/"extensions.json", [{"identifier":{"id":key},"version":"1.2.3","relativeLocation":name}])
        self.put(root/".obsolete", {name:True})
        self.assertEqual(cursor("codex")["status"],"cached")
        self.assertFalse(cursor("codex")["registered"])

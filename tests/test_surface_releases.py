# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""隔离验证各载体的公开来源、版本排序和不联网约束。"""
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile


SCRIPT = (Path(__file__).resolve().parents[1] /
          "template/user-guard/skills/fleet-evolve/scripts/surface_releases.py")
spec = importlib.util.spec_from_file_location("test_surface_catalog", SCRIPT)
releases = importlib.util.module_from_spec(spec)
spec.loader.exec_module(releases)


class ReleaseCatalogTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(releases.platform,"machine",return_value="AMD64"))

    def test_version_order(self):
        for current, target, expected in (
            ("1.10", "1.9.9", "newer_than_snapshot"),
            ("1.0.261130.0", "1.0.261201.0", "update_available"),
            ("26.1209.22210.0", "26.1209.22210", "current"),
            ("v2.1.0+build1", "2.1.0+build2", "current"),
            ("0.2.2-rc.5", "0.2.2-rc.11", "update_available"),
            ("0.2.2-rc.5", "0.2.2", "update_available"),
            ("0.2.2-rc5", "0.2.2-rc.5", "current"),
            ("2.4.1", "2.4.1-preview.3", "newer_than_snapshot"),
            ("2.4.1-alpha.2", "2.4.1-beta.1", "update_available"),
            (None, "1.0.0", "unknown"),
            ("0.4.1-invalid...", "0.4.1", "unknown"),
            ("", "1.2.3", "unknown"),
            ("3.2.1.4.5", "3.2.1", "unknown"),
            ("app 3.5.8", "3.5.8", "unknown"),
            ("9" * 5000 + ".0", "3.5.8", "unknown"),
        ):
            with self.subTest(current=current,target=target):
                self.assertEqual(releases.compare_versions(current,target),expected)

    def test_offline_never_connects(self):
        with patch.object(releases, "_fetch", side_effect=AssertionError):
            data = releases.release_catalog(online=False,systems={"windows","wsl"},extensions={"openai.chatgpt"})
        self.assertTrue({"antigravity.app","antigravity.ide","antigravity.cli:windows","antigravity.cli:wsl",
                         "dsh.app","dsh.web","claude.plugins","codex.daemon","codex.app",
                         "extension:openai.chatgpt"}.issubset(data))
        for row in data.values():
            self.assertIsNone(row["version"])
            self.assertEqual(row["status"],"manual")

    @staticmethod
    def response(url):
        if url == releases._GOOGLE:
            return (
                "<h2>Antigravity App</h2><a>v2.40.0</a>"
                "<h2>Antigravity CLI</h2><a>v1.5.16</a>"
                "<h3>Visual Studio Code</h3><a>v1.14.0</a>"
                "<h3>Visual Studio</h3><span>v1.0.261130.0</span>"
                "<h3>JetBrains</h3><span>v1.5.0</span>"
                "<h3>Zed</h3><span>v1.5.0</span>"
                "<h3>Xcode</h3><span>v1.5.0</span>"
                "<h3>Eclipse</h3><span>v1.2.1</span>"
                "<h3>Antigravity IDE (standalone)</h3><a>v2.10.0</a>"
                "<h2>Antigravity SDK</h2><a>v0.1.24</a>"
            )
        if url == releases._AGY_CLI["windows"]:
            return json.dumps({"version":"1.5.30", "url":"https://example.invalid", "sha512":"1"*128})
        if url == releases._AGY_CLI["wsl"]:
            return json.dumps({"version":"1.5.31", "sha512":"2"*128})
        if url in releases._AGY_ARM.values():
            return json.dumps({"version":"1.5.29", "sha512":"3"*128})
        if url == releases._DSH:
            return json.dumps({"name":"@deepseek-ai/dsh","version":"0.2.2-rc.5"})
        if url in releases._NPM_URLS.values():
            name = next(releases._NPM[k] for k,v in releases._NPM_URLS.items() if url == v)
            return json.dumps({"name":name,"version":"1.0.2"})
        if url == releases._PYPI:
            return json.dumps({"info":{"name":"claude-agent-sdk","version":"0.2.1"}})
        if url in releases._DSH_FEEDS.values():
            return "version: 0.3.0-rc.1\nstagingPercentage: 30\n"
        if url in releases._MSIX.values():
            arch = next(k for k,v in releases._MSIX.items() if v == url)
            return f'<Package><Identity Name="OpenAI.Codex" Version="26.1209.2770.0" ProcessorArchitecture="{arch}"/></Package>'
        if url == releases._MARKETPLACE:
            return json.dumps({"results":[{"extensions":[
                {"publisher":{"publisherName":"OpenAI"}, "extensionName":"chatgpt", "versions":[
                    {"version":"5.4.2","properties":[]},
                    {"version":"5.4.3","properties":[{"key":"Microsoft.VisualStudio.Code.PreRelease","value":"true"}]},
                    {"version":"5.3.9","properties":[]}]},
                {"publisher":{"publisherName":"other"}, "extensionName":"claude-code",
                 "versions":[{"version":"7.9.9","properties":[]}]}
            ]}]})
        tags = {"codex.cli":"rust-v0.177.3", "claude.cli":"v2.1.346","claude.cc_switch":"v4.0.52"}
        name = next(key for key,value in releases._GITHUB.items() if url == value)
        return json.dumps({"tag_name":tags[name],"draft":False,"prerelease":False})

    def test_distinct_sources_and_local_cache(self):
        with patch.object(releases,"_fetch",side_effect=self.response) as fetch:
            options = dict(online=True, systems={"windows","wsl","linux"},
                           extensions={"openai.chatgpt","anthropic.claude-code","google.google-antigravity",
                                       "private.custom","https://example.invalid"})
            data = releases.release_catalog(**options)
            urls = [call.args[0] for call in fetch.call_args_list]
            self.assertEqual(set(urls), releases._SOURCES)
            self.assertEqual(len(urls),len(set(urls)))
            releases.release_catalog(**options)
            self.assertEqual(fetch.call_count,2*len(urls))
        for key, expected in {
            "antigravity.app":"2.40.0","antigravity.ide":"2.10.0","antigravity.sdk":"0.1.24",
            "antigravity.cli:windows":"1.5.30","antigravity.cli:wsl":"1.5.31",
            "antigravity.extension:visual_studio":"1.0.261130.0","antigravity.extension:eclipse":"1.2.1",
            "antigravity.extension:jetbrains":"1.5.0","antigravity.extension:zed":"1.5.0",
            "antigravity.extension:xcode":"1.5.0","codex.cli":"0.177.3","claude.cli":"2.1.346",
            "claude.cc_switch":"4.0.52","dsh.cli":"0.2.2-rc.5","extension:openai.chatgpt":"5.4.2",
            "codex.sdk:npm":"1.0.2","claude.sdk:npm":"1.0.2","claude.sdk:python":"0.2.1",
            "codex.app:windows":"26.1209.2770.0","dsh.app:windows:stable":"0.3.0-rc.1",
            "extension:openai.chatgpt:windows":"5.4.2","extension:openai.chatgpt:wsl":"5.4.2",
            "extension:google.google-antigravity":"1.14.0",
        }.items():
            self.assertEqual(data[key]["status"],"verified",key)
            self.assertEqual(data[key]["version"],expected,key)
        self.assertEqual(data["antigravity.cli"]["status"],"unknown")
        self.assertEqual(data["extension:anthropic.claude-code"]["status"],"unknown")
        for key in ("extension:private.custom","antigravity.ide_server","antigravity.app_server",
                    "codex.daemon","codex.app","dsh.app","dsh.web","claude.plugins"):
            self.assertEqual(data[key]["status"],"manual",key)
        self.assertNotIn("example.invalid",json.dumps(data))
        self.assertEqual(data["dsh.app:windows:stable"]["staging_percentage"],30)

    def test_failures_and_ambiguous_sources(self):
        for response in (TimeoutError(),"<html>v999.0.0</html>",'{"tag_name":"v1.0.0","prerelease":true}',
                         '{"name":"other","version":"2.0.0"}'):
            with patch.object(releases,"_fetch",side_effect=[response]*len(releases._SOURCES)):
                data = releases.release_catalog(online=True, systems={"windows"},extensions={"openai.chatgpt"})
            self.assertTrue(all(r["version"] is None for r in data.values()))
            self.assertEqual(data["codex.cli"]["status"],"unknown")
            self.assertEqual(data["dsh.app"]["status"],"manual")
        self.assertIsNone(releases._cli_version('{"version":"1.2.3","sha512":"invalid"}'))

    def test_platform_release_differs_from_numeric_preview(self):
        def fixture(url):
            if url != releases._MARKETPLACE:
                return self.response(url)
            data = json.loads(self.response(url))
            rows = data["results"][0]["extensions"][0]["versions"]
            rows[0]["targetPlatform"] = "win32-x64"
            rows[1]["targetPlatform"] = "linux-x64"
            rows[2]["targetPlatform"] = "linux-x64"
            rows.append({"version":"9.9.9","targetPlatform":"darwin-arm64","properties":[]})
            return json.dumps(data)
        with patch.object(releases, "_fetch", side_effect=fixture):
            data = releases.release_catalog(online=True, systems={"windows","wsl"}, extensions={"openai.chatgpt"})
        self.assertEqual(data["extension:openai.chatgpt:windows"]["version"],"5.4.2")
        self.assertEqual(data["extension:openai.chatgpt:wsl"]["version"],"5.3.9")
        self.assertEqual(data["extension:openai.chatgpt"]["status"],"unknown")

    def test_arm64_no_cross_arch_selection(self):
        def fixture(url):
            if url != releases._MARKETPLACE:
                return self.response(url)
            doc = json.loads(self.response(url))
            doc["results"][0]["extensions"][0]["versions"] = [
                {"version":"9.0.0","targetPlatform":"win32-x64","properties":[]},
                {"version":"8.1.4","targetPlatform":"win32-arm64","properties":[]},
                {"version":"7.0.0","targetPlatform":"linux-x64","properties":[]}]
            return json.dumps(doc)
        with patch.object(releases,"_fetch",side_effect=fixture):
            data = releases.release_catalog(online=True,systems={"windows:arm64","wsl:x64"},extensions={"openai.chatgpt"})
        self.assertEqual(data["antigravity.cli:windows"]["version"],"1.5.29")
        self.assertEqual(data["antigravity.cli:wsl"]["version"],"1.5.31")
        self.assertEqual(data["codex.app:windows"]["target_arch"],"arm64")
        self.assertEqual(data["dsh.app:windows:stable"]["status"],"manual")
        self.assertIsNone(data["dsh.app:windows:stable"]["version"])
        self.assertEqual(data["extension:openai.chatgpt:windows"]["version"],"8.1.4")
        self.assertEqual(data["extension:openai.chatgpt:wsl"]["version"],"7.0.0")

    def test_msix_reads_only_manifest_and_checks_arch(self):
        source = releases._MSIX["x64"]
        stream = io.BytesIO()
        with zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("AppxManifest.xml",self.response(source))
        data = stream.getvalue()
        with patch.object(releases,"_public_bytes",side_effect=lambda url,offset:data if offset==-1 else data[offset:]) as read:
            self.assertEqual(releases._lookup(source),"26.1209.2770.0")
            self.assertEqual(read.call_count,2)
            self.assertIsNone(releases._lookup(releases._MSIX["arm64"]))
        with patch.object(releases,"_public_bytes",return_value=b"invalid"):
            self.assertIsNone(releases._lookup(source))
        with patch.object(releases,"build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.geturl.return_value = source
            self.assertIsNone(releases._lookup(source))
            response.read.assert_not_called()

    def test_fixed_request_and_response_limits(self):
        with patch.object(releases,"build_opener") as make:
            with self.assertRaises(ValueError):
                releases._fetch("https://example.invalid/version")
            make.assert_not_called()
            client = make.return_value
            for response_url,size in (("https://example.invalid",42),(releases._DSH,releases._LIMIT+1)):
                response = io.BytesIO(b"x"*size)
                response.status = 200
                response.geturl = lambda: response_url
                client.open.return_value = response
                with self.assertRaises(ValueError):
                    releases._fetch(releases._DSH)
                self.assertTrue(response.closed)
            response = io.BytesIO(b"{}")
            response.status = 200
            response.geturl = lambda: releases._MARKETPLACE
            client.open.return_value = response
            releases._fetch(releases._MARKETPLACE)
            request = client.open.call_args.args[0]
            self.assertTrue(client.open.call_args.kwargs["timeout"] > 0)
            self.assertFalse({"authorization","cookie","proxy-authorization"} &
                             {k.lower() for k,v in request.header_items()})
            query = json.loads(request.data)
            self.assertEqual(set(releases._EXTENSIONS),{v["value"] for v in query["filters"][0]["criteria"]})
            self.assertEqual(query["flags"],0x10011)
            self.assertIsNone(releases._NoRedirect().redirect_request(None))


if __name__ == "__main__":
    unittest.main()

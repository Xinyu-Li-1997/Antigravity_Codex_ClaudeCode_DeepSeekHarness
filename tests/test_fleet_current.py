# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""客户端版本证据、模型可用性和本地偏好。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import install


class FleetSelectionTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.profile = json.loads((ROOT/"template/user-guard/skills/cae-harness/fleet_profile.json").read_bytes())
        self.enterContext(patch.object(install,"_load_fleet_profile",return_value=self.profile))
        self.base = self.profile["native_agent_profiles"]["codex"]["main_model"]

    def test_catalog_order_and_hidden_models(self):
        old = {"slug":"gpt-6.2-sol", "supported_efforts":["low","high","max"]}
        newer = {"slug":"gpt-6.3-astra", "supported_efforts":["low","max","ultra","persistent"]}
        future = {"slug":"gpt-6.4-astra","visibility":"hide","supported_efforts":["low"]}
        self.assertEqual(self.base,newer["slug"])
        self.assertEqual(install._model_efforts(newer),["low","max"])
        self.assertIn("persistent",install._model_all_supported_efforts(newer))
        cache = self.home/"models_cache.json"
        for order in ([old,newer,future],[future,newer,old]):
            cache.write_text(json.dumps({"models":order}))
            editor = install.CodexConfig(self.home/"config.toml")
            install._apply_codex_frontier_max(editor,cache,overwrite=True)
            self.assertEqual(editor.data["model"],newer["slug"])
            self.assertEqual(editor.data["model_reasoning_effort"],"max")
        cache.write_text(json.dumps({"models":[old]}))
        with self.assertRaisesRegex(ValueError,"目录"):
            install._apply_codex_frontier_max(install.CodexConfig(self.home/"config.toml"),cache,overwrite=True)

    def test_explicit_defaults_are_untouched(self):
        path = self.home/"config.toml"
        path.write_text('model = "custom"\nmodel_reasoning_effort = "high"\nmodel_context_window = 4096\n')
        editor = install.CodexConfig(path)
        old = dict(editor.data)
        install._apply_codex_frontier_max(editor,self.home/"absent",overwrite=False)
        self.assertEqual(editor.data,old)

    def test_release_vs_observation(self):
        for raw,expected in [("0.177.1","update_available"),("0.177.3","current"),
                             ("0.178.0","newer_than_snapshot"),(None,"unknown"),
                             ("0.177.3-alpha.1","update_available")]:
            self.assertEqual(install._release_comparison(raw,"0.177.3"),expected)
        self.assertEqual(install._release_comparison("0.2.2-rc.10","0.2.2-rc.5"),"newer_than_snapshot")
        self.assertEqual(install._release_comparison("0.2.2","0.2.2-rc.5"),"newer_than_snapshot")

    def test_discovery_does_not_leak_candidate_paths(self):
        fake = {"version":"0.177.3","status":"ok","path":str(self.home/"new/codex.exe"),
                "candidates":[{"source":"path","path":str(self.home/"new/codex.exe"),
                               "version":"0.177.3","status":"ok"}]}
        info = {"codex":{"native_binary":"old","native_installed":True}}
        with patch.object(install,"_client_resolver",return_value=lambda *a,**kw:fake):
            install._select_installed_cli(info)
        self.assertEqual(info["codex"]["native_binary"],fake["path"])
        self.assertNotIn("path",info["codex"]["cli_candidates"][0])
        self.assertEqual(install._audit_cli(info["codex"])["version"],"0.177.3")

    def test_active_families(self):
        rules = self.profile["client_catalog_rules"]
        self.assertTrue(all(v["prefer_latest"] for v in rules.values()))
        self.assertEqual(rules["dsh"]["default_model"],rules["dsh"]["alias_map"]["deepseek"])
        models = [{"slug":"gemini-4-carbon-high","display_name":"Carbon"},
                  {"slug":"gemini-4-neon-xhigh","display_name":"Neon"}]
        self.assertEqual(install._select_agy_frontier_max_label(models),"Neon")
        self.assertEqual(self.profile["native_agent_profiles"]["claude"]["main_model"],
                         rules["claude"]["alias_map"]["kimi"])

    def test_shared_cards_are_current_on_every_host(self):
        spec = json.loads((ROOT / "template/_shared/agents_spec.json").read_bytes())
        for directory in ("codex","claude","user-guard"):
            cards = list((ROOT/"template"/directory/"agents").glob("peer-*"))
            self.assertEqual(len(cards),3)
            own = "agy" if directory=="user-guard" else directory
            self.assertNotIn("peer-"+own,{p.stem for p in cards})
            for path in cards:
                body = path.read_text(encoding="utf-8")
                for invariant in spec["agents"][path.stem]["core_invariants"]:
                    self.assertIn(invariant,body,path.name)

    def test_eligibility_is_consistent(self):
        items = [{"slug":"gpt-6.3-astra"}]
        for key,value in (("enabled",False),("visibility","hide"),("retired",True),
                          ("deprecated",True),("reserved",True),("auto_select",False)):
            with self.subTest(key=key):
                model = install._preferred_codex(items + [{"slug":"gpt-7-astra",key:value}],["astra"],True)
                self.assertEqual(model["slug"],items[0]["slug"])
        self.assertEqual(install._select_agy_frontier_max_label([
            {"slug":"gemini-4-neon-high","display_name":"old"},
            {"slug":"gemini-5-carbon-high","display_name":"new"}]), "new")

    def test_no_stale_hook_evidence(self):
        info = {"dsh":{"native_installed":True,"native_binary":"old","hard_hooks_supported":True}}
        choice = dict(path=None,version=None,candidates=[],status="unverified")
        with patch.object(install,"_client_resolver",return_value=lambda *a,**kw:choice):
            install._select_installed_cli(info)
        self.assertFalse(info["dsh"]["hard_hooks_supported"])
        self.assertEqual(info["dsh"]["evidence_state"],"unknown_not_probed")

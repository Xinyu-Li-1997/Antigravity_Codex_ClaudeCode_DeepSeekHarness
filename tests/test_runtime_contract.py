# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受管配置按功能验证。历史参数不得重新混入当前调度策略。"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT/"template/user-guard/hooks"
PROFILE = HOOKS.parent/"skills/cae-harness/fleet_profile.json"
sys.path[:0] = [str(ROOT), str(HOOKS)]
try:
    import install
    import status_guard
    import user_words
finally:
    del sys.path[:2]


class RuntimeContract(unittest.TestCase):
    def test_public_settings_only_declare_current_behaviors(self):
        profile = json.loads(PROFILE.read_bytes())
        rt = profile["runtime_tunables"]
        self.assertEqual(set(rt), {"cloud_sync_dir","machine_tag","compaction_recovery",
                                   "handoff_thresholds","loop_guards","headless_dispatch"})
        self.assertEqual(set(rt["loop_guards"]), {"hook_safety","status_guard"})
        self.assertEqual(set(rt["loop_guards"]["status_guard"]),{"deny_read_paths","deny_write_paths"})
        self.assertEqual(set(rt["headless_dispatch"]), {"grounding_max_anchor_file_mib","grounding_excluded_dirs",
                                                        "fleet_state_ttl_sec","router"})
        self.assertEqual(set(rt["headless_dispatch"]["router"]), {"port","wsl_port","timeout_sec"})
        cr = rt["compaction_recovery"]
        self.assertEqual(set(rt["handoff_thresholds"]),{"claude","codex"})
        for thresholds in rt["handoff_thresholds"].values():
            self.assertEqual(set(thresholds),{"default_mode","default_compact_limit"})
        self.assertEqual(set(cr["per_client"]),set(profile["symmetric_master_clients"])-{"dsh"})
        for name in cr["per_client"]:
            with patch.object(user_words,"load_fleet_profile",return_value=profile):
                policy = user_words.get_compaction_tunables(name)
            self.assertSetEqual(set(cr["defaults"]),set(policy))
            self.assertEqual(policy,{**cr["defaults"],**cr["per_client"][name]})

    def test_audit_budget_cap_and_no_dsh_injection(self):
        profile = json.loads(PROFILE.read_bytes())
        cr = profile["runtime_tunables"]["compaction_recovery"]
        cr["per_client"]["codex"]["inline_total_chars"]=16000
        meta=install._build_adaptive_meta_summary(profile,{},{},{},repo_root=ROOT)
        self.assertEqual(meta["codex"]["adaptive_inline_total_chars"],8000)
        self.assertIsNone(meta["dsh"]["adaptive_inline_total_chars"])
        self.assertEqual(meta["dsh"]["recovery_mode"],"native_only")

    def test_explicit_limits_do_not_grow_with_a_larger_model_window(self):
        profile=json.loads(PROFILE.read_bytes())
        cr=profile["runtime_tunables"]["compaction_recovery"]
        cr["per_client"]["codex"].update(inline_total_chars=512,inline_user_item_chars=130)
        with patch.object(user_words,"load_fleet_profile",return_value=profile):
            policy=user_words.get_compaction_tunables("codex",explicit_window=2000000,effort="high")
        self.assertLessEqual(policy["inline_total_chars"],512)
        self.assertLessEqual(policy["inline_user_item_chars"],130)
        cx={"model_context_window":2000000,"model_reasoning_effort":"high"}
        meta=install._build_adaptive_meta_summary(profile,{},cx,{},repo_root=ROOT)
        self.assertEqual(meta["codex"]["adaptive_inline_total_chars"], policy["inline_total_chars"])

    def test_profile_and_session_deny_lists_are_additive(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve()
            state=root/"state"
            state.mkdir()
            (state/"example_deny_paths.json").write_text(json.dumps({"deny_read_paths":[str(root/"session")]}))
            cfg={"loop_guards":{"status_guard":{"deny_read_paths":[str(root/"profile")],
                                                 "deny_write_paths":[str(root/"readonly")]}}}
            def perform(path,tool="Read"):
                return status_guard.evaluate_tool_invocation(tool,{"file_path":str(root/path)},cwd=str(root),
                                                             state_dir=state,session_id="example")["decision"]
            with patch.object(user_words,"get_runtime_tunables",return_value=cfg):
                for location in ("session","profile"):
                    self.assertEqual(perform(location),"deny")
                    self.assertEqual(perform(location,"Write"),"deny")
                self.assertEqual(perform("readonly"),"allow")
                self.assertEqual(perform("readonly","Write"),"deny")
                self.assertEqual(perform("other"),"allow")
                cfg["loop_guards"]["status_guard"]["deny_read_paths"]="not_a_list"
                self.assertEqual(perform("other"),"deny")

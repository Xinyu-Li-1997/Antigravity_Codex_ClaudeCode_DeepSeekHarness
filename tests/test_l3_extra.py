# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L3 探测无全局竞态、渲染单遍替换、部署残留恢复、无头子命令帮助拆分及总纲模块命名与单层目录约束反例单测。"""
from __future__ import annotations
import ast, hashlib, json, os, shutil, subprocess, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l3_meta import charter_check, charter_hygiene, deploy, evolve, evolve_help, probe, render

PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset()


def _targets(base: Path) -> deploy.ClientTargets:
    return deploy.ClientTargets(base / "agy/plugins/user-guard", base / "codex", base / "claude", base / "dsh", base / "opencode")


class TestL3ExtraCounterexamples(unittest.TestCase):
    def setUp(self) -> None:
        td = Path(tempfile.gettempdir())
        pre = set(td.glob("cae-sbx-bak-*"))
        self.addCleanup(lambda: [shutil.rmtree(p, ignore_errors=True) for p in set(td.glob("cae-sbx-bak-*")) - pre])

    def test_probe_safe_which_no_global_env_mutation_and_render_guards(self) -> None:
        with tempfile.TemporaryDirectory(prefix="t-l3x-probe-") as tmp:
            root = Path(tmp).resolve()
            cwd_dir, safe_dir = root / "cwd_bin", root / "safe_bin"
            cwd_dir.mkdir()
            safe_dir.mkdir()
            ext = ".exe" if os.name == "nt" else ""
            for folder in (cwd_dir, safe_dir):
                exe = folder / f"demo_cli{ext}"
                exe.write_bytes(b"MZ" if os.name == "nt" else b"#!/bin/sh\n")
                if os.name != "nt":
                    exe.chmod(0o755)
            raw_path = os.pathsep.join([".", str(cwd_dir), str(safe_dir)])
            env_snap = os.environ.get("PATH")
            with mock.patch.object(Path, "cwd", return_value=cwd_dir), mock.patch.dict(os.environ, {"PATH": raw_path, "PATHEXT": ".COM;.EXE;.BAT;.CMD"}):
                with ThreadPoolExecutor(max_workers=6) as pool:
                    hits = list(pool.map(lambda _: probe.safe_which("demo_cli"), range(18)))
                self.assertEqual(os.environ["PATH"], raw_path)
            self.assertEqual(os.environ.get("PATH"), env_snap)
            self.assertTrue(all(h and Path(h).parent.resolve() == safe_dir.resolve() for h in hits))

            with mock.patch.object(probe.catalog, "discover_fleet", return_value={"clients": {"claude": {"cc_switch": {"db_present": False, "active_card": "", "active_model": "", "cards": []}}}}), mock.patch.object(probe, "detect_zotero_mcp", return_value=None):
                self.assertTrue({"antigravity", "codex", "claude", "dsh", "opencode", "cc_switch", "zotero_mcp"} <= probe.probe_apps().keys())
            hdir = root / "hooks"
            hdir.mkdir()
            (hdir / "user_words.py").write_text("# user custom hook\n", encoding="utf-8")
            self.assertTrue(render._managed_command(f'"/opt/py/bin/python3.14t" "{(hdir / "uguard_hook.py").as_posix()}" --event Stop', hdir))
            self.assertTrue(render._managed_command('python3.14 -Xutf8 -B "hooks/uguard_hook.py"', hdir) and not any(
                render._managed_command(f'python3.14 {opt} "hooks/uguard_hook.py"', hdir) for opt in ('-c"print(42)"', '-Bc"print(42)"', '-m"json.tool"', "-")))
            self.assertFalse(render._managed_command("python3.14 user_words.py", hdir) or render._managed_command(f'python3.14 "{(hdir / "user_words.py").as_posix()}"', hdir) or any(render._managed_command(f'python3.14 "hooks/uguard_hook.py" {op} python local.py', hdir) for op in ("&&", "||", ";", "|")))
            self.assertTrue(not render._managed_command('python -X "$(printf utf && printf 8)" hooks/uguard_hook.py', hdir) and not render._managed_command('python -X "`printf utf8`" hooks/uguard_hook.py', hdir) and render._managed_command("python -X '$(printf utf8)' hooks/uguard_hook.py", hdir))
            (hdir / "user_words.py").unlink()
            self.assertFalse(render._managed_command(f'python3.14 "{(hdir / "user_words.py").as_posix()}"', hdir))
            (hdir / "user_words.py").write_text("# user custom hook\n", encoding="utf-8")
            self.assertTrue(render._managed_command(f'python3.14 "{(hdir / "user_words.py").as_posix()}"', hdir, managed_hook_scripts=frozenset({"user_words.py"})))
            self.assertTrue(render._managed_command(f'python3.14 "{(hdir / "status_guard.py").as_posix()}"', hdir, extra_script_names=frozenset({"status_guard.py"})) and not render._managed_command('python3.14 "/home/u/.claude/hooks/status_guard.py"', hdir, managed_hook_scripts=frozenset({"uguard_hook.py"}), extra_script_names=frozenset({"status_guard.py"})))

            hooks_win = render.render_hooks_json("codex", "D:/Py%APPDATA%314/python3.14t.exe", root, platform_name="windows")
            win_cmd = hooks_win["hooks"]["SessionStart"][0]["hooks"][0]["command"]
            self.assertTrue(render._WIN_CMD_PCT_ESCAPE in win_cmd and render._managed_command(win_cmd, hdir))
            ps_q = render._powershell_double_quote_arg('a“b”c%PATH%')
            self.assertTrue("`“" in ps_q and "`”" in ps_q)

            ctx = render.make_render_context("codex", python_exe="python3.14", client_home=root / "{{AXIOMS_CMD}}", platform_name="posix")
            self.assertIn("{{AXIOMS_CMD}}/skills", render.render_text("P={{SKILLS_DIR}}", ctx))
            for bad_tpl in ("<!-- @client:, -->x<!-- @/client -->", "run {{PEER-CMD}}"):
                self.assertRaises(ValueError, render.render_text, bad_tpl, ctx)
            self.assertEqual(render.render_text("<!-- @platform:win32 -->W<!-- @/platform -->", render.make_render_context("codex", python_exe="python3.14", client_home=root, platform_name="windows")), "W\n")

            prov_k, prov_def = "deepseek", render._OPENCODE_RETIRED_DEFAULTS["providers"]["deepseek"]
            ret_paths = [p for p in render._collect_all_leaf_paths(render._OPENCODE_RETIRED_DEFAULTS) if p[:2] == ["providers", prov_k]]
            prev_own = json.dumps({"schema": 1, "created_file": False, "added_paths": ret_paths, "added_plugin": False, "preserved_empty": [["providers", prov_k, "models"]]})
            oc_empty_models = json.dumps({"providers": {prov_k: {**{k: v for k, v in prov_def.items() if k != "models"}, "models": {}}}})
            merged_oc2, new_own2_raw = render.build_opencode_ownership(oc_empty_models, prev_own)
            self.assertTrue(["providers", prov_k, "models"] not in json.loads(new_own2_raw).get("preserved_empty", []) and "providers" not in json.loads(merged_oc2))

            base_spec = json.loads((REPO_ROOT / "template/_shared/agents_spec.json").read_text(encoding="utf-8"))
            for cli_t, mut_fn in (
                ("antigravity", lambda s: s["agents"]["readonly-clean"]["antigravity"].__setitem__("tools", "read_file")),
                ("claude", lambda s: s["agents"]["readonly-clean"]["claude"].update({"tools": ["Read"], "disallowedTools": [*s["agents"]["readonly-clean"]["claude"]["disallowedTools"], "Read"]})),
                ("codex", lambda s: s["agents"]["readonly-clean"]["codex"]["features"].__setitem__("shell_tool", True)),
            ):
                bad_spec = json.loads(json.dumps(base_spec))
                mut_fn(bad_spec)
                spec_p = root / "bad_spec.json"
                spec_p.write_text(json.dumps(bad_spec), encoding="utf-8")
                self.assertRaises(ValueError, render.render_agent_cards, spec_p, cli_t)

            rules_tpl = (REPO_ROOT / "template/rules/global_rules.tmpl").read_text(encoding="utf-8")
            agy_only_toks = ("define_subagent", "EnableWriteTools=true", "EnableSubagentTools=false")
            rendered_count = 0
            for cli_r in deploy.ALL_CLIENTS:
                for plat_r in ("windows", "posix"):
                    for ro_r in (False, True):
                        rendered_count += 1
                        r_txt = render.render_client_rules(
                            rules_tpl,
                            render.make_render_context(cli_r, python_exe="python3.14", client_home=root / cli_r, platform_name=plat_r, runtime_only=ro_r),
                        )
                        self.assertLessEqual(len(r_txt.encode("utf-8")), 2160, f"{cli_r}/{plat_r}/ro={ro_r}")
                        self.assertIn("子代理严禁再派生", r_txt)
                        for tok_a in agy_only_toks:
                            if cli_r == "antigravity":
                                self.assertIn(tok_a, r_txt)
                            else:
                                self.assertNotIn(tok_a, r_txt)
            self.assertEqual(rendered_count, 20)

    def test_deploy_bundled_fixture_agy_residue_manifestless_and_broken_pipe(self) -> None:
        with tempfile.TemporaryDirectory(prefix="t-l3x-deploy-") as tmp:
            root = Path(tmp).resolve()
            targets = _targets(root)
            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["codex", "antigravity"], no_zotero=True)
            self.assertIn(targets.codex / "skills/cae-interop/fixtures/stream_and_r6_attacks.json", plan.writes)

            local_prof = targets.antigravity / "skills/cae-interop/fleet_profile.local.json"
            local_prof.parent.mkdir(parents=True, exist_ok=True)
            local_prof.write_text('{"schema":2}\n', encoding="utf-8")
            (targets.antigravity / ".cae-session-state").mkdir(exist_ok=True)
            re_plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], runtime_only=True, no_zotero=True)
            with mock.patch.object(sys.stderr, "write", side_effect=BrokenPipeError("closed")):
                res_apply = deploy.apply_plan(re_plan, sandbox=True)
            self.assertTrue(res_apply["ok"] and local_prof.is_file())

            stale_v7 = targets.antigravity / "skills/cae-writing/LICENSE"
            stale_v7.parent.mkdir(parents=True, exist_ok=True)
            stale_v7.write_bytes((REPO_ROOT / "LICENSE").read_bytes())
            user_skill = targets.antigravity / "skills/custom-user-tool/weights.bin"
            user_skill.parent.mkdir(parents=True, exist_ok=True)
            user_skill.write_bytes(b"U" * 64)
            real_lstat = os.lstat
            with mock.patch("os.lstat", side_effect=lambda p: mock.Mock(st_mode=0o100644, st_size=40 * 1024 * 1024, st_nlink=1) if Path(p).name == "weights.bin" else real_lstat(p)):
                rt_plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], runtime_only=True, no_zotero=True)
            self.assertTrue(stale_v7 in rt_plan.retire_files and user_skill not in rt_plan.retire_files)

            t2 = _targets(root / "no_mf")
            t2.codex.mkdir(parents=True)
            (t2.codex / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": 'python3.14 "~/.claude/hooks/status_guard.py"'}, {"type": "command", "command": f'python3.14 "{(t2.codex / "hooks/status_guard.py").as_posix()}"'}]}]}}), encoding="utf-8")
            foreign_json = t2.codex / ".custom-tool.json"
            foreign_json.write_text('{"created_file": true, "note": "user"}\n', encoding="utf-8")
            agy_cfg = t2.antigravity.parent.parent / "config.json"
            agy_cfg.parent.mkdir(parents=True, exist_ok=True)
            agy_cfg.write_text('{"plugins":{"user-guard":{"enabled":true,"userPinned":"yes"}}}\n', encoding="utf-8")
            (t2.antigravity / "plugin.json").parent.mkdir(parents=True, exist_ok=True)
            (t2.antigravity / "plugin.json").write_text('{"name":"user-guard"}\n', encoding="utf-8")
            deploy.uninstall_clients(REPO_ROOT, t2, clients=["codex", "antigravity"])
            self.assertTrue(foreign_json.is_file() and [h["command"] for h in json.loads((t2.codex / "hooks.json").read_text(encoding="utf-8"))["hooks"]["Stop"][0]["hooks"]] == ['python3.14 "~/.claude/hooks/status_guard.py"'])
            self.assertEqual(json.loads(agy_cfg.read_text(encoding="utf-8"))["plugins"]["user-guard"], {"userPinned": "yes"})

            mig_src, mig_dst = root / "mig_src.json", root / "mig_dst.json"
            mig_src.write_bytes(b'{"a":1}\n')
            m_plan = deploy.DeployPlan(writes={}, migrations=[(mig_src, mig_dst)], retire_files=[mig_src])
            with mock.patch.object(deploy, "_read_file", side_effect=lambda p: b'{"a":1}\n' if p == mig_src else (None if not mig_dst.exists() else b"corrupt")):
                self.assertRaises((ValueError, RuntimeError), deploy.apply_plan, m_plan, sandbox=True)
            self.assertTrue(mig_src.is_file())
            fake_agy = root / "fake_agy_logs"
            (fake_agy / "hooks").mkdir(parents=True)
            (fake_agy / "hooks/logs").write_text("x", encoding="utf-8")
            self.assertFalse(deploy._is_agy_retained_residue_only(fake_agy))
            self.assertRaises(ValueError, deploy._verify_antigravity_target_ownership, fake_agy)
            (fake_agy / "hooks/logs").unlink()
            (fake_agy / "hooks/logs").mkdir()
            self.assertTrue(deploy._is_agy_retained_residue_only(fake_agy))
            cap_agy = root / "cap_agy"
            (cap_agy / "Skills/cae-interop").mkdir(parents=True)
            (cap_agy / "Hooks/state").mkdir(parents=True)
            (cap_agy / "Skills/cae-interop/fleet_profile.local.json").write_text("{}\n", encoding="utf-8")
            self.assertTrue(deploy._is_agy_retained_residue_only(cap_agy))
            real_scandir = os.scandir
            with mock.patch("os.scandir", side_effect=lambda p: (_ for _ in ()).throw(PermissionError("denied")) if Path(p).name == "cae-interop" else real_scandir(p)): self.assertFalse(deploy._is_agy_retained_residue_only(cap_agy))
            (cap_agy / "Skills/cae-interop/extra.txt").write_text("x", encoding="utf-8")
            self.assertFalse(deploy._is_agy_retained_residue_only(cap_agy))

    def test_evolve_help_split_subcommands_removed_and_evolve_recommendations(self) -> None:
        fleet = {"clients": {"opencode": {"installed": True, "cli_path": "opencode"}, "codex": {"installed": True, "cli_path": "codex"}}}
        empty_sub = evolve.audit_client_adaptation(REPO_ROOT, fleet, {}, help_overrides={
            "opencode": {"top": "Usage: opencode [options]\nCommands:\n  run  headless\nOptions:\n  --standalone\n  --auto\n", "sub": ""},
            "codex": {"top": "Usage: codex -a <p>\nCommands:\n  exec\n", "sub": "Usage: codex exec --json -s <m> --skip-git-repo-check -C <d> -m <m> --effort <e> --no-subagents --enable <f> -c <k> --disable <f> --ephemeral --ignore-user-config --web-search <w> --no-read-memories --ignore-rules\n"},
        })
        self.assertFalse(empty_sub["ok"] or empty_sub["clients"]["opencode"]["cli_inspected"])
        self.assertTrue({"-s", "-C", "-m", "--enable", "-c", "--disable"} <= set(empty_sub["clients"]["codex"]["missing_required_flags"]))
        bleed_top = "Usage: opencode [options]\nOptions:\n  --standalone\nCommands:\n  run  headless\n  session --auto  manage\n"
        self.assertNotIn("--auto", evolve_help._scan_help_declarations(bleed_top)[1])
        self.assertIn("--auto", evolve.audit_client_adaptation(REPO_ROOT, fleet, {}, help_overrides={"opencode": {"top": bleed_top, "sub": "--format --archived --model --agent"}})["clients"]["opencode"]["missing_required_flags"])
        wrong_place = evolve.audit_client_adaptation(
            REPO_ROOT, {"clients": {"opencode": {"installed": True, "cli_path": "opencode"}}}, {},
            help_overrides={"opencode": {"top": "Usage: opencode --mode=run --standalone --auto --format --archived --model --agent\n", "sub": "Usage: opencode run [options]\nOptions:\n  --model <m>\n"}},
        )
        self.assertTrue({"run", "--agent"} <= set(wrong_place["clients"]["opencode"]["missing_required_flags"]))

        help_sample = "Usage: tool [options]\nOptions:\n  -x, --old-opt  legacy [deprecated]\n    Examples:\n      tool --fake-in-example\n  --kept-opt  valid (not deprecated; non-deprecated)\nDeprecated options:\n  --dep-sec-opt  use --kept-opt\nRemoved options:\n  --gone-flag  removed\nNotes:\nOther CLI note:\n  --note-fake  ignored\n"
        _, d_flags, _, r_toks, _ = evolve_help._scan_help_declarations(help_sample)
        dep_flags = {f for d in evolve_help._detect_deprecated_flags_in_help(help_sample, ("-x", "--old-opt", "--kept-opt", "--dep-sec-opt")) for f in d["flags"]}
        self.assertTrue({"-x", "--old-opt", "--dep-sec-opt"} == dep_flags and "--gone-flag" in r_toks and "--note-fake" not in d_flags)
        self.assertTrue("--kept-opt" in d_flags and "--fake-in-example" not in d_flags and evolve.audit_client_adaptation(REPO_ROOT, {"clients": {"dsh": {"installed": True, "cli_path": "dsh"}}}, {}, help_overrides={"dsh": {"top": "Usage: dsh [--profile P] [--patch F]\n", "sub": "Usage: dsh --profile headless [--permission-mode M] [--json] [--approval-policy P]\n"}})["ok"])
        _, ex_fl, oc_cm, _, _ = evolve_help._scan_help_declarations("Usage: opencode [options]\nCommands:\n  opencode run [message..]  Run\nExamples:\ncodex exec \\\n  --json\nOptions:\n  --ephemeral  ok\n")
        self.assertTrue("run" in oc_cm and "--ephemeral" in ex_fl and "--json" not in ex_fl and not evolve_help._help_declares_required("Usage: codex exec [OPTIONS]\n       codex exec resume\n         --json\n", "--json", cli_prog="codex", expected_subcmd_path=("exec",)))
        p_note = "Notes for users:\n  intro\n\n  --fake-note  skip\nOptions:\n  --json  Include deprecated fields; emit when a session is removed.\n"
        self.assertTrue(evolve_help._parse_usage_line_path("Usage: codex -C exec --json", active_progs={"codex"}, expected_subcmd_path=("exec",))[1] == () and evolve_help._parse_usage_line_path("Usage: codex -C exec exec --json", active_progs={"codex"}, expected_subcmd_path=("exec",))[1] == ("exec",) and evolve_help._scan_help_declarations(p_note)[1:4] == ({"--json"}, set(), set()) and evolve_help._detect_deprecated_flags_in_help(p_note, ("--json",)) == [])
        u_n, u_t, u_d = evolve.audit_client_adaptation(REPO_ROOT, {"clients": {"opencode": {"installed": True, "cli_path": "opencode"}}}, {}, help_overrides={"opencode": {"top": "Usage: opencode --standalone --auto\nCommands:\n  run\n", "sub": "Usage: opencode run\nOptions:\n  --archived\n  --model <M>\n  --agent <A>\nUsage notes:\n  --format <F>  Deprecated.\n  --readonly  Test.\nUsage examples:\n  opencode run --format json\n"}}), evolve.audit_client_adaptation(REPO_ROOT, {"clients": {"opencode": {"installed": True, "cli_path": "opencode"}}}, {}, help_overrides={"opencode": {"top": "Usage: opencode [OPTIONS]\n       opencode --standalone run [OPTIONS]\nOptions:\n  --standalone  ok\n    Notes:\n      --standalone <MODE>  legacy\n  --auto  ok\n", "sub": "Usage: opencode run --format <FORMAT>\nOptions:\n  --format <FORMAT>\n  --archived\n  --model <M>\n  --agent <A>\n"}}), evolve.audit_client_adaptation(REPO_ROOT, {"clients": {"dsh": {"installed": True, "cli_path": "dsh"}}}, {}, help_overrides={"dsh": {"top": "Usage: dsh [--profile P] [--patch F]\n", "sub": "Options:\n  --json  This option will be removed in a future release.\n  --permission-mode <M>  To be removed.\n  --approval-policy <P>  Scheduled for removal.\n"}})
        self.assertTrue((not u_n["ok"]) and u_n["clients"]["opencode"]["missing_required_flags"] == ["--format"] and not u_n["new_capability_signals"] and not u_n["deprecated_flag_signals"] and u_t["ok"] and u_d["ok"] and {f for it in u_d["clients"]["dsh"]["deprecated_flags"] for f in it["flags"]} == {"--json", "--permission-mode", "--approval-policy"} and not evolve_help._help_declares_required("Options:\n  --json  This option has been removed.\n", "--json"))

        lags = evolve_help._compute_cross_side_version_lags({
            "dsh.desktop": {"installed": "0.4.0"}, "wsl:dsh.desktop": {"installed": "0.3.9"},
            "opencode.desktop": {"installed": "2.7.0"}, "wsl:opencode.desktop": {"installed": "2.6.9"},
        })
        self.assertEqual({x["carrier"] for x in lags}, {"dsh.desktop", "opencode.desktop"})

        rec = evolve.build_llm_recommendations(
            {"clients": {
                "codex": {"discovery_completeness": "complete", "live_cli_models": ["gpt-6.3-astra"], "models": [{"slug": "gpt-retired", "source": "local_catalog"}]},
                "opencode": {"discovery_completeness": "complete", "live_cli_models": ["openai/gpt-new"], "models": [{"slug": "openai/gpt-new", "source": "live_cli"}]},
            }},
            {"model_families": {
                "gpt-6.3-astra": {"clients": ["codex"], "effective_net_window_tokens": 922000},
                "gpt-retired": {"clients": ["codex"], "effective_net_window_tokens": 200000},
            }}, offline=True,
        )
        self.assertEqual(([x["slug"] for x in rec["stale_profile_models"]], rec["unregistered_local_models"]),
                         (["gpt-retired"], [{"client": "opencode", "slug": "openai/gpt-new", "source": "live_cli"}]))

        ag_audit = evolve.audit_agent_configs(
            {"clients": {"agy": {"api_override_active": True, "api_override_sources": "non-list-str"}}}, {}, {"model_families": {}},
            local_codex_cfg={}, local_dsh_prof={},
            peer_envs=[{"system": "wsl", "agent_config_warnings": [{"client": c, "code": f"{c}_warn", "detail": "d"} for c in ("antigravity", "codex", "claude", "dsh", "opencode")]}],
        )
        self.assertEqual({w["client"] for w in ag_audit["warnings"] if w.get("side") == "wsl"}, {"antigravity", "codex", "claude", "dsh", "opencode"})
        with mock.patch.object(evolve.os, "name", "nt"), mock.patch.object(probe, "safe_which", return_value="wsl"), mock.patch.object(
            subprocess, "run", return_value=subprocess.CompletedProcess([], 0, '{"environments":[{"system":"wsl","ok":true}],"upgrade_audit":{},"adaptation_audit":{"ok":true},"agent_config_audit":{}}', ""),
        ) as m_run:
            evolve._scan_wsl_peer(REPO_ROOT, app="all", runtime_only=False, no_zotero=True)
            self.assertEqual(m_run.call_args.kwargs["timeout"], 90)

    def test_charter_ast_links_svg_pem_and_changelog_guards(self) -> None:
        self.assertFalse(charter_check._has_deployed_dual_import_fallback(ast.parse(
            "try:\n    from runtime.l0_core import core\nexcept ModuleNotFoundError as core:\n    import core\n"
        )))
        self.assertTrue(charter_check._has_deployed_dual_import_fallback(ast.parse("try:\n from runtime.l0_core import core\nexcept ModuleNotFoundError:\n import core\n try:\n  pass\n except ValueError:\n  pass\n")) and charter_check._has_deployed_dual_import_fallback(ast.parse("try:\n from runtime.l0_core import core\nexcept ModuleNotFoundError:\n import core\n try:\n  raise ValueError\n except* ValueError:\n  pass\n while True:\n  break\n")))
        self.assertFalse(charter_check._has_deployed_dual_import_fallback(ast.parse(
            "try:\n from runtime.l0_core import core\nexcept ModuleNotFoundError:\n import core\n try:\n  raise ValueError\n except ValueError as core:\n  pass\n"
        )))
        self.assertFalse(any(charter_check._has_deployed_dual_import_fallback(ast.parse(f"def f():\n try:\n  from runtime.l0_core import core\n except ImportError:\n  import core\n  {st}\n")) for st in ("raise", "return", "sys.exit(1)", "raise SystemExit(1)", "try:\n   raise SystemExit(1)\n  except ValueError:\n   pass", "if True:\n   try:\n    sys.exit(1)\n   except Exception:\n    pass", "try:\n   raise ImportError\n  except ModuleNotFoundError:\n   pass", "match 0:\n   case core:\n    pass", "while True:\n   pass", "try:\n   if True or sys.exit(1):\n    raise ImportError\n  except SystemExit:\n   pass", "try:\n   if False and sys.exit(1):\n    pass\n   raise ImportError\n  except SystemExit:\n   pass", "try:\n   raise ExceptionGroup('e', [ValueError(), ImportError()])\n  except* ValueError:\n   pass", "match 0:\n   case _ if False:\n    pass\n   case _:\n    raise ImportError")))
        self.assertTrue(charter_check._has_deployed_dual_import_fallback(ast.parse("try:\n from runtime.l0_core import core\nexcept ImportError:\n import core\n def helper():\n  core = 1\n class C:\n  core = 1\n _f = lambda core=0: (core := 1)\n try:\n  raise ExceptionGroup('e', [ValueError()])\n except* Exception:\n  pass\n")) and charter_hygiene.extract_markdown_link_targets('[![x](p(a(b)).svg)](o.md "x\\\n\ny") [k](<a\\(b\\).md>)') == (["p(a(b)).svg", "a(b).md"], []))
        with tempfile.TemporaryDirectory(prefix="t-l3x-charter-") as tmp:
            repo = Path(tmp).resolve()
            for lyr in ("l0_core", "l1_continuity", "history", "l2_interop", "axioms", "l3_meta"):
                (repo / "runtime" / lyr).mkdir(parents=True)
            (repo / "runtime/l0_core/core.py").write_text("import sys\nsys.dont_write_bytecode = True\n", encoding="utf-8")
            (repo / "runtime/l2_interop/bad.py").write_text(
                "import sys\nsys.dont_write_bytecode = True\ntry:\n    from runtime.l2_interop import core\nexcept ImportError:\n    from _lib import core\n", encoding="utf-8",
            )
            (repo / "runtime/l3_meta/broken.py").write_text("def broken(:\n", encoding="utf-8")
            (repo / "runtime/l3_meta/flat_sub.py").write_text("import sys\nsys.dont_write_bytecode = True\nimport runtime.l0_core.core.extra\n", encoding="utf-8")
            (repo / "runtime/l3_meta/bad_utf8.py").write_bytes(b"\xff\xfe\x00")
            (repo / "install.py").write_text("import sys\nsys.dont_write_bytecode = True\nfrom runtime.l2_interop import core\n", encoding="utf-8")
            ast_issues = "\n".join(charter_check._check_one_way_ast_layers(repo)["issues"])
            for expected_tok in ("runtime/l2_interop/bad.py 误从 runtime.l2_interop 导入", "install.py 误从 runtime.l2_interop 导入", "禁止导入 _lib", "Python 语法错误", "禁止将平铺模块 runtime.l0_core.core", "UTF-8 解码失败"):
                self.assertIn(expected_tok, ast_issues)
            with mock.patch.object(deploy, "build_install_plan", side_effect=lambda _r, tgts, **_: ((tgts.antigravity.parent.parent / "config.json").unlink(), deploy.DeployPlan())[1]), mock.patch.object(deploy, "apply_plan", return_value={"ok": True}):
                self.assertIn("删除或修改了宿主机 config.json", "\n".join(charter_check._check_sandbox_deploy_and_detached_selftests(REPO_ROOT)))
            self.assertFalse(charter_hygiene._has_exact_flag_pair("python uguard_hook.py --event SessionStartExtra", "--event", "SessionStart"))

            drepo = Path(tmp).resolve() / "docs_repo"
            (drepo / "docs/assets").mkdir(parents=True)
            (drepo / "docs/fw").mkdir(parents=True)
            for vb_bad, svg_n in (("10, , 2, 5", "docs/assets/runtime-architecture-panorama.svg"), ("0 0 1_0 5", "docs/assets/axiom-machine-panorama.svg"), ("0 0 １0 5", "docs/fw/fw.svg")):
                (drepo / svg_n).write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb_bad}"><style>rect{{fill:url(//evil.example/bg)}}</style><rect width="10" height="10"/></svg>\n', encoding="utf-8",
                )
            (drepo / "AGENTS.md").write_text('标题一\n===\n<!--\n## 注释标题\n注释Setext\n===\n-->\n<a data-id="dfake" id="real_a"></a>\n<a title=\'id="ghost"\' id="real_q"></a>\n<a title="a > b" id="real_gt"></a>\n`假锚点 <a id="fake"></a>`\n    <a id="ind4"></a>\n\t<a id="indtab"></a>\n[断引用][missing_ref] ![坏图](no_img.png) [![外图](inner_miss.svg)](outer_miss.md) ![双括](p(a(b)).png) [括链](a(b).md) [空链]( missing123.md ) [坏锚](#fake) [注锚](#注释标题) [数锚](#dfake) [鬼锚](#ghost) [缩锚1](#ind4) [缩锚2](#indtab) [好锚](#标题一) [真锚](#real_a) [引锚](#real_q) [大锚](#real_gt)\n', encoding="utf-8")
            doc_issues = "\n".join(charter_hygiene._check_docs_links_and_svgs(drepo)["issues"])
            self.assertTrue(all(tok in doc_issues for tok in ("missing_ref", "no_img.png", "inner_miss.svg", "outer_miss.md", "p(a(b)).png", "a(b).md", "missing123.md", "#fake", "#注释标题", "#dfake", "#ghost", "#ind4", "#indtab", "SVG 缺少有效 viewBox [docs/assets/runtime-architecture-panorama.svg]", "SVG viewBox 含非数值项 [docs/assets/axiom-machine-panorama.svg]", "SVG viewBox 含非数值项 [docs/fw/fw.svg]", "SVG 禁止包含外链或脚本协议引用 (CSS url() 或 @import) [docs/assets/runtime-architecture-panorama.svg]", "SVG 禁止包含外链或脚本协议引用 (CSS url() 或 @import) [docs/assets/axiom-machine-panorama.svg]", "SVG 禁止包含外链或脚本协议引用 (CSS url() 或 @import) [docs/fw/fw.svg]")) and all(ok_a not in doc_issues for ok_a in ("#标题一", "#real_a", "#real_q", "#real_gt")) and charter_hygiene._collect_md_anchors_from_text('<a title=\'id="ghost"\' id="real"></a>\n<a title="a > b" id="real2"></a>') == {"real", "real2"})
            dep_iss: list[str] = []; charter_check._check_deployed_markdown_links("AGENTS.md", "# H\n[a](#bad_f) [b](skills/s.md#bad_s)\n", {"AGENTS.md": b"", "skills/s.md": b"# Ok\n"}, "codex/posix/full", {}, dep_iss); self.assertEqual(len(dep_iss), 2)
            self.assertEqual(charter_hygiene.extract_markdown_link_targets("[![图](p(a(b)).svg)](\n\no.md)\n[ref]:\n  page.md\n[x][ref]\n"), (["page.md", "p(a(b)).svg", "page.md"], []))

            vrepo = Path(tmp).resolve() / "ver_repo"
            (vrepo / "template/user-guard").mkdir(parents=True)
            (vrepo / "tests/fixtures").mkdir(parents=True)
            (vrepo / "CHARTER.md").write_text("# C\n", encoding="utf-8")
            (vrepo / "VERSION").write_text("8.1.0\n", encoding="utf-8")
            (vrepo / "template/user-guard/plugin.json").write_text('{"name":"user-guard","version":"8.1.0"}\n', encoding="utf-8")
            (vrepo / "CHANGELOG.md").write_text(f"```md\n## [8.1.0]\n```\n<!--\n## [8.1.0]\n## [6.4.0]\n-->\n<!-- -->## [8.1.0]\n## [8.0.0]\n{charter_hygiene._STAGGERED_C0_BANNED[0]}\n## [6.4.0]\n", encoding="utf-8")
            (vrepo / "CITATION.cff").write_text('version: "8.1.0"\nversion: "8.0.0"\n', encoding="utf-8")
            (vrepo / "ext.txt").write_bytes(b"e\n")
            (vrepo / "asset-licenses.json").write_text(json.dumps({
                "project_files": ["CHARTER.md", "VERSION", "CHANGELOG.md", "CITATION.cff", "template/user-guard/plugin.json", "asset-licenses.json", "ext.txt"],
                "excluded_from_project_license": {"ext.txt": {"sha256": hashlib.sha256(b"e\n").hexdigest()}},
            }), encoding="utf-8")
            v_issues = "\n".join(charter_hygiene._check_version_and_asset_manifest(vrepo)["issues"])
            self.assertTrue(all(vtok in v_issues for vtok in ("CHANGELOG.md 最新版本节", "重复", "交集")))
            self.assertIn("CHANGELOG.md 现役节", "\n".join(charter_hygiene._check_terminology_and_retired_residue(vrepo)["issues"]))

            pem_body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7" * 4
            beg, end = "-----BEGIN " + "PRIVATE KEY-----", "-----END " + "PRIVATE KEY-----"
            (vrepo / "tests/fixtures/leak.json").write_text(f'{{"k":"{beg}\\n{pem_body}\\n{end}","p":"/home/alice，与 /mnt/c/Users/bob。"}}\n', encoding="utf-8")
            p_res = charter_hygiene._check_privacy_and_redaction(vrepo)
            self.assertTrue(not p_res["ok"] and all(pt in "\n".join(p_res["issues"]) for pt in ("private_key_block", "unix_user_path", "wsl_mnt_windows_user_path")))

    def test_shell_proc_subst_evolve_help_five_closures_ast_fallback_and_cm_title(self) -> None:
        # 1. render.py 与 probe.py: 引号外进程替换识别及 POSIX 侧原路径与解析目标跨侧包装器排除
        with tempfile.TemporaryDirectory(prefix="t-l3x-procsub-") as tmp:
            hdir = Path(tmp).resolve() / "hooks"
            hdir.mkdir()
            managed_cmd = f'python3.14 "{(hdir / "uguard_hook.py").as_posix()}" --client claude --event Stop'
            self.assertTrue(render._managed_command(managed_cmd, hdir))
            for sfx in ("2> >(tee -a log)", "< <(printf x)", "> out.log", "< in.txt"):
                chained = f"{managed_cmd} {sfx}"
                self.assertTrue(render._has_unquoted_shell_chain(chained) and not render._managed_command(chained, hdir), sfx)
            for quoted_lit in ('python3.14 "hooks/uguard_hook.py" --arg "<literal>"', "python3.14 'hooks/uguard_hook.py' --arg '>(not_subst)'"):
                self.assertFalse(render._has_unquoted_shell_chain(quoted_lit), quoted_lit)
            proc_sub_cmd = f"{managed_cmd} 2> >(tee -a log)"
            raw_settings = json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": managed_cmd}, {"type": "command", "command": proc_sub_cmd}]}]}})
            desired = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": f"{managed_cmd} --v2"}]}]}}
            merged_cmds = [e["command"] for g in json.loads(render.merge_settings_hooks(raw_settings, desired, hooks_dir=hdir))["hooks"]["Stop"] for e in g["hooks"]]
            self.assertTrue(proc_sub_cmd in merged_cmds and f"{managed_cmd} --v2" in merged_cmds and managed_cmd not in merged_cmds)
            stripped_cmds = [e["command"] for g in json.loads(render.merge_settings_hooks(raw_settings, {}, remove_only=True, hooks_dir=hdir))["hooks"]["Stop"] for e in g["hooks"]]
            self.assertEqual(stripped_cmds, [proc_sub_cmd])
            zdir = Path(tmp).resolve() / "zotero_posix"
            zdir.mkdir()
            alias_no_ext = zdir / "zotero-mcp"
            alias_no_ext.write_text("#!/bin/sh\n", encoding="utf-8")
            for sfx in (".exe", ".cmd", ".bat", ".ps1"):
                win_wrap = zdir / f"zotero-mcp{sfx}"
                win_wrap.write_bytes(b"MZ")
                self.assertTrue(probe._is_cross_side_zotero_path(win_wrap, is_windows=False), sfx)
                with mock.patch.object(Path, "resolve", return_value=win_wrap), mock.patch("os.path.realpath", return_value=str(win_wrap)):
                    self.assertTrue(probe._is_cross_side_zotero_path(alias_no_ext, is_windows=False), sfx)
            with mock.patch.object(Path, "resolve", return_value=Path("/mnt/c/Tools/zotero-mcp")), mock.patch("os.path.realpath", return_value="/mnt/c/Tools/zotero-mcp"):
                self.assertTrue(probe._is_cross_side_zotero_path(alias_no_ext, is_windows=False))
            self.assertFalse(probe._is_cross_side_zotero_path(alias_no_ext, is_windows=False))

        # 2. evolve_help.py: 帮助文本五项解析规则核验
        cx_fleet = {"clients": {"codex": {"installed": True, "cli_path": "codex"}}}
        cx_top = "Usage: codex -a <P> -s <M> -C <D> -m <M> --enable <F> -c <K> --disable <F>\nCommands:\n  exec\n"
        cx_sub_base_opts = (
            "  -s <M>\n  -C <D>\n  -m <M>\n  --enable <F>\n  -c <K>\n  --ephemeral\n  --skip-git-repo-check\n"
            "  --effort <E>\n  --no-subagents\n  --disable <F>\n  --ignore-user-config\n  --web-search <W>\n  --no-read-memories\n  --ignore-rules\n"
        )
        nested_notes_sub = "Usage: codex exec [OPTIONS]\nOptions:\n" + cx_sub_base_opts + "Notes:\n  Examples:\n    codex review\n  Options:\n    --json  Deprecated.\n    --no-skills  Skip.\n"
        res_nested = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": nested_notes_sub}})
        self.assertEqual((res_nested["ok"], res_nested["clients"]["codex"]["missing_required_flags"], res_nested["deprecated_flag_signals"], res_nested["new_capability_signals"]), (False, ["--json"], [], []))
        for p_hdr in ("Migration guide:", "Troubleshooting:", "Caveats:", "See also:", "Environment:", "Configuration:"):
            r_ph = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": f"Usage: codex exec [OPTIONS]\nOptions:\n{cx_sub_base_opts}{p_hdr}\n  --json  Use --format json instead.\n  --no-skills  Skip.\n"}})
            self.assertEqual((r_ph["ok"], r_ph["clients"]["codex"]["missing_required_flags"], r_ph["new_capability_signals"]), (False, ["--json"], []), p_hdr)
        for rem_line in ("Deprecated in v1.0. Removed in v2.0.", "This flag was deprecated in 1.0.0 and removed in 2.0.0.", "Deprecated in v1.2.3, removed in v2.0.0."):
            res_rem = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": f"Usage: codex exec [OPTIONS]\nOptions:\n  --json  {rem_line}\n{cx_sub_base_opts}"}})
            self.assertEqual((res_rem["ok"], res_rem["clients"]["codex"]["missing_required_flags"], res_rem["clients"]["codex"]["deprecated_flags"][0]["flags"]), (False, ["--json"], ["--json"]))
        trans_ok_sub = "Usage: codex exec [OPTIONS]\nOptions:\n  --json  Removed the need for manual setup.\n  -m<MODEL>  Choose model.\n  -s[MODE]  Removed support for legacy driver.\n" + cx_sub_base_opts.replace("  -m <M>\n", "").replace("  -s <M>\n", "")
        res_trans_ok = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": trans_ok_sub}})
        self.assertEqual((res_trans_ok["ok"], res_trans_ok["deprecated_flag_signals"]), (True, []))

        oc_fleet = {"clients": {"opencode": {"installed": True, "cli_path": "opencode"}}}
        oc_sub_valid = "Usage: opencode run [OPTIONS]\nOptions:\n  --format <F>\n  --archived\n  --model <M>\n  --agent <A>\n"
        oc_top_bleed = "Usage: opencode [OPTIONS] [COMMAND]\nCommands:\n  run  Run a task.\nOptions:\n  --auto  Automatic mode.\nUsage: opencode run [OPTIONS]\nOptions:\n  --standalone  Start separately.\n"
        res_top_bleed = evolve.audit_client_adaptation(REPO_ROOT, oc_fleet, {}, help_overrides={"opencode": {"top": oc_top_bleed, "sub": oc_sub_valid}})
        self.assertEqual((res_top_bleed["ok"], res_top_bleed["clients"]["opencode"]["missing_required_flags"]), (False, ["--standalone"]))
        for ex_hdr in ("Examples of usage:", "Example commands:", "Usage examples:"):
            oc_ex_top = f"Usage: opencode [OPTIONS] [COMMAND]\nCommands:\n  run  Run.\nOptions:\n  --auto  Auto.\n{ex_hdr}\n  --standalone --auto --hooks\n"
            res_ex = evolve.audit_client_adaptation(REPO_ROOT, oc_fleet, {}, help_overrides={"opencode": {"top": oc_ex_top, "sub": oc_sub_valid}})
            self.assertEqual((res_ex["ok"], res_ex["clients"]["opencode"]["missing_required_flags"], res_ex["new_capability_signals"]), (False, ["--standalone"], []), ex_hdr)

        res_wrong_sub = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": "Usage: codex review [OPTIONS]\nOptions:\n  --json  Output JSON.\n" + cx_sub_base_opts}})
        self.assertTrue((not res_wrong_sub["ok"]) and (not res_wrong_sub["clients"]["codex"]["cli_inspected"]) and "--json" in res_wrong_sub["clients"]["codex"]["missing_required_flags"])
        multi_usage_ok = "Usage: codex exec [OPTIONS]\n       codex exec resume [OPTIONS]\nOptions:\n  --json  Output JSON.\n" + cx_sub_base_opts
        res_multi_ok = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": multi_usage_ok}})
        self.assertTrue(res_multi_ok["ok"] and res_multi_ok["clients"]["codex"]["cli_inspected"])

        for attached_opt in ("-C<DIR>", "-C[DIR]", "-C=DIR"):
            u_line = f"Usage: codex {attached_opt} exec --json"
            self.assertEqual(evolve_help._parse_usage_line_path(u_line, active_progs={"codex"}, expected_subcmd_path=("exec",))[1], ("exec",))
            self.assertTrue(evolve_help._help_declares_required(u_line, "--json", cli_prog="codex", expected_subcmd_path=("exec",)))
        for mid_opt in ("-m<MODEL>", "--enable <F>"):
            self.assertEqual(evolve_help._parse_usage_line_path(f"Usage: codex exec {mid_opt} resume [--json]", active_progs={"codex"}, expected_subcmd_path=("exec",))[1], ("exec", "resume"))
        res_mid_resume = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": "Usage: codex exec [OPTIONS]\nOptions:\n" + cx_sub_base_opts.replace("  -m <M>\n", "") + "Usage: codex exec -m<MODEL> resume [--json]\n"}})
        self.assertEqual((res_mid_resume["ok"], res_mid_resume["clients"]["codex"]["missing_required_flags"]), (False, ["--json"]))
        res_no_top_leak = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": "Usage: codex -C<DIR> -s[MODE] -m=MODEL --enable <F> -c <K> --disable <F> exec -a <P>\n", "sub": multi_usage_ok}})
        self.assertEqual((res_no_top_leak["ok"], res_no_top_leak["clients"]["codex"]["missing_required_flags"]), (False, ["-a"]))
        for hdr in ("Removed Options:", "Removed Flags:", "Removed options:\n  Output options:"):
            res_rem_nd = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": f"Usage: codex exec [OPTIONS]\nOptions:\n{cx_sub_base_opts}{hdr}\n    --json  Use --format instead\n"}})
            self.assertEqual((res_rem_nd["ok"], res_rem_nd["clients"]["codex"]["missing_required_flags"], res_rem_nd["clients"]["codex"]["deprecated_flags"]), (False, ["--json"], [{"flags": ["--json"], "detail": "Use --format instead"}]))
        res_dep_nest = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": f"Usage: codex exec [OPTIONS]\nOptions:\n{cx_sub_base_opts}Deprecated options:\n  Output options:\n    --json  Use --format instead\n"}})
        self.assertEqual((res_dep_nest["ok"], res_dep_nest["clients"]["codex"]["deprecated_flags"]), (True, [{"flags": ["--json"], "detail": "Use --format instead"}]))
        whether_sub = "Usage: codex exec [OPTIONS]\nOptions:\n  --json  Report whether the command is removed.\n  --ephemeral  Check if this option is removed.\n" + cx_sub_base_opts.replace("  --ephemeral\n", "")
        res_whether = evolve.audit_client_adaptation(REPO_ROOT, cx_fleet, {}, help_overrides={"codex": {"top": cx_top, "sub": whether_sub}})
        self.assertEqual((res_whether["ok"], res_whether["deprecated_flag_signals"]), (True, []))
        self.assertTrue((not evolve_help._help_declares_required("Usage: codex resume --json\nOptions:\n  --json  Resume.\nUsage: codex exec\nOptions:\n  -s <M>\n", "--json", cli_prog="codex", expected_subcmd_path=("exec",))) and evolve_help._scan_help_declarations("Usage: codex exec [OPTIONS]\nRemoved options:\n  Usage: codex exec --old-opt\n  Usage: codex exec oldsub --sub-opt\n", cli_prog="codex", expected_subcmd_path=("exec",))[:4] == (["Usage: codex exec [OPTIONS]"], set(), set(), {"--old-opt"}) and (not evolve_help._help_declares_required("Usage: codex exec [--json]\nRemoved options:\n  Usage: codex exec --json\n", "--json", cli_prog="codex", expected_subcmd_path=("exec",))) and all(evolve_help._help_declares_required(f"Options:\n  --json  {d}\n", "--json") and not evolve_help._detect_deprecated_flags_in_help(f"Options:\n  --json  {d}\n", ("--json",)) for d in ("Replaces --old (deprecated in v1.2.3; removed in v2.0.0).", "Replaces --old; [removed in v2.0.0].", "Replaces --old; REMOVED.", "Replaces --old; it was removed in v2.0.0.")) and evolve_help._parse_usage_line_path("Usage: codex -m<MODEL NAME> exec [OPTIONS]", active_progs={"codex"}, expected_subcmd_path=("exec",))[1] == ("exec",) and evolve_help._help_declares_required("Usage: codex -m<MODEL NAME> exec [OPTIONS]\n", "exec", cli_prog="codex", expected_subcmd_path=()))

        # 3. charter_check.py: 嵌套作用域词法预扫描、Python 3.14 延迟求值、BoolOp 短路与 TryStar (except*) 正反例
        def _fb_ok(body_code: str, *, in_fn: bool = False, pre_import_code: str = "") -> bool:
            pre_ind = "\n".join(f"    {ln}" for ln in pre_import_code.splitlines() if ln.strip())
            ind_body = "\n".join(f"    {ln}" for ln in body_code.splitlines() if ln.strip())
            src = f"try:\n    from runtime.l0_core import core\nexcept ImportError:\n{f'{pre_ind}\n' if pre_ind else ''}    import core\n{ind_body}\n"
            if in_fn: src = "def outer():\n" + "\n".join(f"    {ln}" for ln in src.splitlines()) + "\n"
            compile(src, "<fb-snippet>", "exec")
            return charter_check._has_deployed_dual_import_fallback(ast.parse(src))

        for bad_snippet in (
            "def helper(x=sys.exit(1)):\n    pass", "def helper(x=(core := 1)):\n    pass", "def helper(x: int = (core := 1)):\n    pass",
            "@((core := lambda f: f))\ndef helper():\n    pass", "@(sys.exit(1) or (lambda f: f))\ndef helper():\n    pass", "def helper():\n    global core\n    core = 1",
            "def helper():\n    if False:\n        global core\n    core = 1", "class C:\n    sys.exit(1)", "class C:\n    global core\n    core = 1", "class C:\n    if False:\n        global core\n    core = 1",
            "_xs = [(core := 1) for _ in (1,)]", "_tp = tuple((core := 1) for _ in (1,))", "_ge = (1 for _ in sys.exit(1))", "for _ in (1,):\n    pass\nelse:\n    core = 1",
            "tuple(True and ((core := 1) for _ in (1,)))", "tuple(False or ((core := 1) for _ in (1,)))", "tuple(False or ((sys.exit(1)) for _ in (1,)))",
            "try:\n    raise ExceptionGroup('g', {ValueError()})\nexcept* ValueError:\n    pass", "try:\n    try:\n        raise ExceptionGroup('g', [ValueError(), TypeError()])\n    except* ValueError:\n        pass\n    finally:\n        raise\nexcept ImportError:\n    pass",
            "if core or sys.exit(1):\n    raise ImportError", "if core and sys.exit(1):\n    pass\nelse:\n    raise ImportError", "if not (core or sys.exit(1)):\n    pass\nelse:\n    raise ImportError",
            "try:\n    raise ExceptionGroup('e', [ValueError(), ImportError()])\nexcept* ValueError:\n    raise\nexcept* Exception:\n    pass", "try:\n    raise ValueError()\nexcept* ValueError:\n    pass\nexcept* ExceptionGroup:\n    pass",
            "try:\n    try:\n        raise ExceptionGroup('e', [ValueError()])\n    except* ValueError:\n        raise KeyError()\nexcept ExceptionGroup:\n    pass", "try:\n    try:\n        raise ExceptionGroup('e', [TypeError()])\n    except* TypeError:\n        raise\nexcept TypeError:\n    pass",
            "try:\n    raise ValueError()\nexcept* (ValueError, ExceptionGroup):\n    pass", "try:\n    raise ValueError()\nexcept* BaseExceptionGroup:\n    pass",
            "try:\n    pass\nexcept KeyError:\n    pass\nelse:\n    raise ValueError\nfinally:\n    try:\n        raise\n    except ValueError as core:\n        pass", "for _ in (x for x in ()):\n    break\nelse:\n    core = 1", "for _ in ((x for x in ()) or (1,)):\n    break\nelse:\n    core = 1", "try:\n    raise ExceptionGroup('g', [()])\nexcept ExceptionGroup:\n    pass", "try:\n    raise ExceptionGroup('g', [()])\nexcept ValueError as core:\n    pass", "try:\n    tuple((core := (ExceptionGroup('g', []) for _ in (1,))) or ())\nexcept ValueError:\n    pass", "try:\n    tuple(True and (core := (ExceptionGroup('g', []) for _ in (1,))))\nexcept ValueError:\n    pass", "try:\n    try:\n        raise\n    except ModuleNotFoundError as core:\n        pass\nexcept ImportError:\n    pass", "class C:\n    global core\n    try:\n        raise\n    except ImportError as core:\n        pass",
        ):
            self.assertFalse(_fb_ok(bad_snippet), bad_snippet)
        self.assertFalse(_fb_ok("class C:\n    nonlocal core\n    core = 1", in_fn=True) or _fb_ok("def f():\n    for _ in (1,):\n        pass\n    else:\n        nonlocal core\n        core = 1\nf()", in_fn=True))
        self.assertFalse(_fb_ok("class C:\n    if False:\n        nonlocal core\n    core = 1", in_fn=True) or _fb_ok("clobber()", in_fn=True, pre_import_code="def clobber():\n    nonlocal core\n    core = 1"))
        for good_snippet in (
            "_a = [core for core in (1,)]", "_b = {core for core in (1,)}", "_c = {core: core for core in (1,)}", "(core): int", "_d = tuple(core for core in (1,))",
            "_e = True or (core := 1)", "_f = False and (core := 1)", "_g = core or sys.exit(1) or (core := 1)", "_h = core and sys.exit(1) and (core := 1)",
            "def helper(x: sys.exit(1)) -> sys.exit(1):\n    pass", "def helper[T: sys.exit(1) = sys.exit(1)]():\n    pass", "class C[T: sys.exit(1) = sys.exit(1)]:\n    pass",
            "_gen1 = (sys.exit(1) for _ in (1,))", "_gen2 = ((core := 1) for _ in (1,))", "try:\n    raise ExceptionGroup('e', [ValueError()])\nexcept* ValueError:\n    pass",
            "try:\n    raise ValueError()\nexcept* TypeError as core:\n    pass\nexcept* ValueError:\n    pass", "try:\n    raise ValueError()\nexcept TypeError as core:\n    pass\nexcept ValueError:\n    pass",
            "try:\n    raise ExceptionGroup('e', [ValueError(), ImportError()])\nexcept* ValueError:\n    pass\nexcept* ImportError:\n    pass", "try:\n    try:\n        raise ExceptionGroup('e', [TypeError()])\n    except* TypeError:\n        raise\nexcept ExceptionGroup:\n    pass",
            "try:\n    try:\n        raise ExceptionGroup('e', [ValueError()])\n    except* ValueError:\n        raise KeyError()\nexcept KeyError:\n    pass",
        ):
            self.assertTrue(_fb_ok(good_snippet), good_snippet)
        self.assertTrue(_fb_ok("reader()", in_fn=True, pre_import_code="def reader():\n    nonlocal core\n    return core") and _fb_ok("def inner():\n    global core\n    core = 1\ninner()", in_fn=True) and _fb_ok("def middle():\n    def inner():\n        nonlocal core\n        core = 1\n    core = 0\n    inner()\nmiddle()", in_fn=True))
        self.assertTrue((not charter_check._has_deployed_dual_import_fallback(ast.parse("def outer():\n core = None\n class C:\n  nonlocal core\n  try:\n   from runtime.l0_core import core\n  except ImportError:\n   import core\n   def clobber():\n    nonlocal core\n    core = 1\n   clobber()\n"))) and _fb_ok("try:\n    (core): int\nexcept TypeError as core:\n    pass", in_fn=True) and _fb_ok("if (x for x in ()):\n    pass\nelse:\n    core = 1"))

        # 4. charter_hygiene.py: CommonMark 0.31.2 第 6.3 节圆括号标题与引用式跨行转义标题
        for md_in, exp_out in (
            ("[![fig](image.svg)](manual.md (a(b)c))", (["image.svg"], [])),
            (r"[![fig](image.svg)](manual.md (a\(b\)c))", (["image.svg", "manual.md"], [])),
            ("[x][d]\n\n[d]: doc.md (part \\(A\\)\nB)\n", (["doc.md", "doc.md"], [])),
            ('[x][d2]\n\n[d2]: quote.md "line \\"1\\"\nline 2"\n', (["quote.md", "quote.md"], [])),
            ("[x][d3]\n\n[d3]: bad.md (part A\n\npart B)\n", ([], ["d3"])),
        ):
            self.assertEqual(charter_hygiene.extract_markdown_link_targets(md_in), exp_out, md_in)

    def test_evolve_help_multiword_angle_placeholder_and_redeclared_semicolon_subject(self) -> None:
        usage_placeholder = "Usage: opencode [OPTIONS] <command to run locally>"
        self.assertFalse(evolve_help._help_has_token(usage_placeholder, "run", cli_prog="opencode"))
        self.assertFalse(
            evolve_help._help_declares_required(
                f"{usage_placeholder}\nOptions:\n  -m, --model <M>\n",
                "run",
                cli_prog="opencode",
                expected_subcmd_path=(),
            )
        )
        self.assertTrue(
            evolve_help._help_has_token(
                "Usage: codex -m <model> exec [OPTIONS]",
                "exec",
                cli_prog="codex",
            )
        )

        removed_help = "Options:\n  --json  Use --format instead; --json was removed in 2.0.\n"
        self.assertTrue(
            evolve_help._desc_has_lifecycle_predicate(
                ["Use --format instead; --json was removed in 2.0."],
                ["--json"],
                removed_only=True,
            )
        )
        self.assertFalse(evolve_help._help_declares_required(removed_help, "--json"))
        self.assertEqual(
            evolve_help._detect_deprecated_flags_in_help(removed_help, ("--json",)),
            [{"flags": ["--json"], "detail": "Use --format instead; --json was removed in 2.0."}],
        )
        other_removed_help = "Options:\n  --json  Use --format instead; --old-json was removed in 2.0.\n"
        self.assertTrue(evolve_help._help_declares_required(other_removed_help, "--json"))
        self.assertEqual(evolve_help._detect_deprecated_flags_in_help(other_removed_help, ("--json",)), [])
        agy_go_flag_help = "Usage of agy.exe:\n  --no-server   Run embedded server\n  --input-format   Input format\n"
        self.assertTrue(evolve_help._help_declares_required(agy_go_flag_help, "--no-server", cli_prog="agy", expected_subcmd_path=()))
        self.assertTrue(evolve_help._help_declares_required(agy_go_flag_help.replace("agy.exe:", "agy:"), "--input-format", cli_prog="agy", expected_subcmd_path=()))


if __name__ == "__main__":
    unittest.main()

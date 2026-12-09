#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Offline regression tests for the 4 Codex/Astra self-lock fixes."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from unittest import mock


if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ


def _find_repo_or_stage_root() -> Path:
    here = Path(__file__).resolve()
    return here.parents[1]


STAGE_ROOT = _find_repo_or_stage_root()


class CodexSelfLockFixesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_codex_selflock_"))

    def tearDown(self) -> None:
        for dirpath, dirnames, filenames in os.walk(self.tmp, topdown=False):
            dp = Path(dirpath)
            try:
                os.chmod(dp, 0o700)
            except OSError:
                pass
            for fn in filenames:
                try:
                    os.chmod(dp / fn, 0o600)
                except OSError:
                    pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _load_drivers_module(self):
        drv_path = STAGE_ROOT / "template/user-guard/skills/cae-harness/scripts/_harness/drivers.py"
        pkg_dir = drv_path.parent
        # Ensure sibling modules exist from either STAGE_ROOT or cloud skill fallback
        spec = importlib.util.spec_from_file_location("_test_harness_drivers", drv_path)
        self.assertIsNotNone(spec)
        # Load via full cae_harness package in a temporary copy
        harness_copy = self.tmp / "harness_pkg"
        fallback_scripts = Path(os.environ.get("CAE_CLOUD_SKILL_HARNESS_SCRIPTS", ""))
        if (STAGE_ROOT / "template/user-guard/skills/cae-harness/scripts/cae_harness.py").is_file():
            shutil.copytree(STAGE_ROOT / "template/user-guard/skills/cae-harness/scripts", harness_copy)
        elif fallback_scripts.is_dir():
            shutil.copytree(fallback_scripts, harness_copy)
            shutil.copy2(drv_path, harness_copy / "_harness" / "drivers.py")
        else:
            self.skipTest("cae_harness scripts package not present in isolated tree")
        entry = harness_copy / "cae_harness.py"
        mod_spec = importlib.util.spec_from_file_location("_cae_harness_selflock_test", entry)
        mod = importlib.util.module_from_spec(mod_spec)
        assert mod_spec and mod_spec.loader
        mod_spec.loader.exec_module(mod)
        pkg_name = mod._HARNESS_PKG_NAME
        return sys.modules[f"{pkg_name}.drivers"]

    def _load_status_guard_module(self):
        sg_path = STAGE_ROOT / "template/user-guard/hooks/status_guard.py"
        hooks_copy = self.tmp / "hooks_pkg"
        fallback_hooks = Path(os.environ.get("CAE_STAGE_HOOKS_DIR", ""))
        if (STAGE_ROOT / "template/user-guard/hooks/handoff_gate.py").is_file():
            shutil.copytree(STAGE_ROOT / "template/user-guard/hooks", hooks_copy)
        elif fallback_hooks.is_dir():
            shutil.copytree(fallback_hooks, hooks_copy)
            shutil.copy2(sg_path, hooks_copy / "status_guard.py")
        else:
            self.skipTest("hooks sibling modules not present in isolated tree")
        sys.path.insert(0, str(hooks_copy))
        try:
            spec = importlib.util.spec_from_file_location("_status_guard_selflock_test", hooks_copy / "status_guard.py")
            mod = importlib.util.module_from_spec(spec)
            assert spec and spec.loader
            spec.loader.exec_module(mod)
            return mod
        finally:
            sys.path.pop(0)

    def _load_axiom_gate_dir(self) -> Path:
        case_src = STAGE_ROOT / "template/user-guard/skills/cae-axioms/scripts/_axiom_lib/case.py"
        ax_copy = self.tmp / "axiom_pkg"
        fallback_ax = Path(os.environ.get("CAE_CLOUD_SKILL_AXIOM_DIR", ""))
        if (STAGE_ROOT / "template/user-guard/skills/cae-axioms/scripts/axiom_gate.py").is_file():
            shutil.copytree(STAGE_ROOT / "template/user-guard/skills/cae-axioms", ax_copy)
        elif fallback_ax.is_dir():
            shutil.copytree(fallback_ax, ax_copy)
            shutil.copy2(case_src, ax_copy / "scripts" / "_axiom_lib" / "case.py")
        else:
            self.skipTest("cae-axioms package not present in isolated tree")
        return ax_copy

    def test_drivers_codex_package_and_clean_room_boundary_notice(self) -> None:
        entry = STAGE_ROOT / "template/user-guard/skills/cae-harness/scripts/cae_harness.py"
        mod_spec = importlib.util.spec_from_file_location("_cae_harness_selflock_check", entry)
        mod = importlib.util.module_from_spec(mod_spec)
        assert mod_spec and mod_spec.loader
        mod_spec.loader.exec_module(mod)
        if not hasattr(mod, '_HARNESS_PKG_NAME'):
            self.skipTest("_HARNESS_PKG_NAME retired in V6.0.0")
        drv_mod = self._load_drivers_module()
        drv = drv_mod.CodexDriver()
        pkg_info = {"binary": "C:/Users/<USER>/.local/share/codex-package/bin/codex.exe", "windows_interop": False}
        msix_info = {"binary": "C:/Program Files/WindowsApps/OpenAI.Codex_1.0/app/resources/codex.exe", "windows_interop": False}
        linux_info = {"binary": "/usr/local/bin/codex", "windows_interop": False}

        # _is_appcontainer_or_interop_codex keeps strict AppContainer/interop semantics
        self.assertFalse(drv_mod._is_appcontainer_or_interop_codex(pkg_info))
        self.assertTrue(drv_mod._is_appcontainer_or_interop_codex(msix_info))
        self.assertTrue(drv_mod._is_windows_sandbox_codex(pkg_info))

        # Both clean_room=True and clean_room=False on Windows Codex receive the sandbox boundary notice
        decorated_cr = drv.decorate_prompt("audit task", info=pkg_info, readonly=True, clean_room=True, resume=False)
        self.assertIn("[Windows Codex 只读沙箱边界]", decorated_cr)
        self.assertIn("Wsl/E_ACCESSDENIED", decorated_cr)

        # Resume turn and native Linux binary remain untouched
        self.assertEqual(
            drv.decorate_prompt("wrapup", info=msix_info, readonly=True, clean_room=True, resume=True),
            "wrapup",
        )
        self.assertEqual(
            drv.decorate_prompt("audit task", info=linux_info, readonly=True, clean_room=True, resume=False),
            "audit task",
        )

    def test_status_guard_multi_client_skill_roots_and_readonly_subagent_whitelist(self) -> None:
        sg = self._load_status_guard_module()
        fake_home = self.tmp / "fake_home"
        codex_gate = fake_home / ".codex" / "skills" / "cae-axioms" / "scripts" / "axiom_gate.py"
        claude_harness = fake_home / ".claude" / "skills" / "cae-harness" / "scripts" / "cae_harness.py"
        dsh_guard = fake_home / ".dsh" / "skills" / "cae-harness" / "scripts" / "cloud_handoff_guard.py"
        untrusted_script = self.tmp / "workspace" / "evil.py"

        for p in (codex_gate, claude_harness, dsh_guard, untrusted_script):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8")

        with mock.patch.object(Path, "home", return_value=fake_home):
            self.assertTrue(sg._is_trusted_readonly_skill_root(codex_gate))
            self.assertTrue(sg._is_trusted_readonly_skill_root(claude_harness))
            self.assertTrue(sg._is_trusted_readonly_skill_root(dsh_guard))
            self.assertFalse(sg._is_trusted_readonly_skill_root(untrusted_script))

            # Allowed read-only skill commands pass
            self.assertIsNone(
                sg._detect_readonly_subagent_command_mutation(
                    f'python3 -B -X utf8 "{codex_gate}" check-lean --profile cae',
                    str(self.tmp),
                )
            )
            self.assertIsNone(
                sg._detect_readonly_subagent_command_mutation(
                    f'python3 -B -X utf8 "{codex_gate}" report --case case.json',
                    str(self.tmp),
                )
            )
            self.assertIsNone(
                sg._detect_readonly_subagent_command_mutation(
                    f'python3 -B -X utf8 "{claude_harness}" check-grounding --target . --strict --doc-hygiene',
                    str(self.tmp),
                )
            )
            self.assertIsNone(
                sg._detect_readonly_subagent_command_mutation(
                    f'python3 -B -X utf8 "{dsh_guard}" resume-check --workspace .',
                    str(self.tmp),
                )
            )

            # Mutating or gadget flags on trusted scripts are strictly denied
            for blocked_cmd in (
                f'python3 "{codex_gate}" init --case c.json --project-root . --subject x',
                f'python3 "{codex_gate}" advance --case c.json --stage L0_WELLFORMED --payload p.json',
                f'python3 "{codex_gate}" report --case c.json --output-md out.md',
                f'python3 "{codex_gate}" report --case c.json --allow-probe-exec',
                f'python3 "{codex_gate}" check-lean --run-lean --lean-cmd /bin/sh',
                f'python3 "{claude_harness}" check-grounding --target . --output out.json',
                f'python3 "{claude_harness}" task --target . --task hi',
                f'python3 "{dsh_guard}" preflight --batch-dir .',
                f'python3 "{untrusted_script}" check-lean',
            ):
                hit = sg._detect_readonly_subagent_command_mutation(blocked_cmd, str(self.tmp))
                self.assertIsNotNone(hit, f"Expected deny for: {blocked_cmd}")

    def test_axiom_gate_report_succeeds_in_readonly_sandbox_and_rejects_drift(self) -> None:
        ax_dir = self._load_axiom_gate_dir()
        gate_py = ax_dir / "scripts" / "axiom_gate.py"
        spec = importlib.util.spec_from_file_location("_axiom_gate_selflock_test", gate_py)
        gate_mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(gate_mod)

        proj = self.tmp / "proj"
        cases_dir = proj / "cases"
        cases_dir.mkdir(parents=True, exist_ok=True)
        anchor = proj / "anchor.md"
        anchor.write_text("line1\nline2\n", encoding="utf-8")
        case_file = cases_dir / "c1.json"

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = gate_mod.main([
                "init", "--profile", "core", "--case", str(case_file),
                "--project-root", str(proj), "--subject", "readonly report test",
            ])
        self.assertEqual(rc, 0)
        # Remove the .lock file created during init so report cannot reuse an existing writable file
        lock_file = cases_dir / ".c1.json.lock"
        lock_file.unlink(missing_ok=True)

        # 1) Simulate OS read-only sandbox via CAE_HARNESS_OS_SANDBOX=read-only + 0o555 directory
        os.chmod(cases_dir, 0o555)
        try:
            with patch_environ({"CAE_HARNESS_OS_SANDBOX": "read-only"}):
                out_ro = io.StringIO()
                with redirect_stdout(out_ro):
                    rc_rep = gate_mod.main(["report", "--case", str(case_file)])
                self.assertEqual(rc_rep, 0)
                payload = json.loads(out_ro.getvalue())
                self.assertEqual(payload["freshness"], "CURRENT")
                self.assertFalse(lock_file.exists())

            # 2) Exercise lock-denial fallback with POSIX permissions or an OS-open denial fixture.
            real_open = os.open

            def deny_case_lock(path, flags, *args, **kwargs):
                if Path(path) == lock_file:
                    raise PermissionError("read-only case directory")
                return real_open(path, flags, *args, **kwargs)

            permission_fixture = (
                mock.patch.object(os, "open", side_effect=deny_case_lock)
                if os.name == "nt" or os.geteuid() == 0
                else nullcontext()
            )
            with permission_fixture, patch_environ({
                "CAE_HARNESS_OS_SANDBOX": "", "CAE_HARNESS_READONLY": "",
            }):
                out_perm = io.StringIO()
                with redirect_stdout(out_perm):
                    rc_perm = gate_mod.main(["report", "--case", str(case_file)])
                self.assertEqual(rc_perm, 0)
                self.assertEqual(json.loads(out_perm.getvalue())["freshness"], "CURRENT")
                self.assertFalse(lock_file.exists())

            # 3) Tampered claim hash still fails closed in read-only mode
            os.chmod(cases_dir, 0o700)
            tampered = json.loads(case_file.read_text("utf-8"))
            tampered["effective_claim"] = "tampered claim"
            case_file.write_text(json.dumps(tampered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.chmod(cases_dir, 0o555)
            with patch_environ({"CAE_HARNESS_OS_SANDBOX": "read-only"}):
                err_out = io.StringIO()
                with redirect_stdout(err_out):
                    rc_bad = gate_mod.main(["report", "--case", str(case_file)])
                self.assertEqual(rc_bad, 2)
                self.assertIn("PREMISE_DRIFT_INVALIDATED", err_out.getvalue())
        finally:
            os.chmod(cases_dir, 0o700)


if __name__ == "__main__":
    unittest.main()

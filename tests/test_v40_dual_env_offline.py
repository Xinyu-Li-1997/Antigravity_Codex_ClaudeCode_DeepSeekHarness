# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""v4.0.0 双环境单源架构、四客户端零冲突与精确卸载、云盘交接合入及第 1 波深层安全修复回归测试。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import posixpath
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ


REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS_DIR = REPO_ROOT / "template" / "user-guard" / "hooks"
HARNESS_SCRIPTS_DIR = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts"

for _p in (str(HOOKS_DIR), str(HARNESS_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import handoff_gate  # noqa: E402
import status_guard  # noqa: E402
import user_words  # noqa: E402
from _lib import shell_lex  # noqa: E402


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


INSTALLER = _load_module("v40_installer_mod", REPO_ROOT / "install.py")
RESTORE_ASSETS = _load_module("v40_restore_assets_mod", REPO_ROOT / "tools" / "cloud-relay" / "restore_text_assets.py")


class TestV40DualEnvironmentArchitecture(unittest.TestCase):
    """核验云端技能同源导出、私有 layer3 保护、交接包校验合入与四客户端精确卸载零冲突契约。"""

    def test_01_export_cloud_skills_wraps_lean_and_preserves_private_layer3(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v40-cloud-export-") as tmp:
            stage = Path(tmp) / "cloud_skills"
            priv_dir = stage / "cfd-sciml-research-dossier" / "references"
            priv_dir.mkdir(parents=True, exist_ok=True)
            priv_bench = priv_dir / "layer3-theory-and-benchmarks.md"
            priv_career = priv_dir / "layer3-career-and-assets.md"
            priv_bench.write_text("# Private Theory Ledger\nSECRET_BENCH_MARKER_42\n", encoding="utf-8")
            priv_career.write_text("# Private Career Ledger\nSECRET_CAREER_MARKER_99\n", encoding="utf-8")
            stale_file = stage / "cae-harness" / "scripts" / "obsolete_helper.py"
            stale_file.parent.mkdir(parents=True, exist_ok=True)
            stale_file.write_text("# stale\n", encoding="utf-8")

            # Dry-run should not mutate stale file or write EXPORT_MANIFEST.json
            dry_rep = INSTALLER.export_cloud_skills(REPO_ROOT, stage, dry_run=True)
            self.assertTrue(dry_rep["ok"])
            self.assertTrue(stale_file.exists())
            self.assertFalse((stage / "EXPORT_MANIFEST.json").exists())
            self.assertEqual(
                sorted(dry_rep["preserved_private_layer3"]),
                [
                    "cfd-sciml-research-dossier/references/layer3-career-and-assets.md",
                    "cfd-sciml-research-dossier/references/layer3-theory-and-benchmarks.md",
                ],
            )

            # Real export cleans stale_file, preserves private layer3 files byte-for-byte, and writes manifest
            rep = INSTALLER.export_cloud_skills(REPO_ROOT, stage, dry_run=False)
            self.assertTrue(rep["ok"])
            self.assertFalse(stale_file.exists())
            self.assertEqual(priv_bench.read_text("utf-8"), "# Private Theory Ledger\nSECRET_BENCH_MARKER_42\n")
            self.assertEqual(priv_career.read_text("utf-8"), "# Private Career Ledger\nSECRET_CAREER_MARKER_99\n")
            self.assertTrue((stage / "EXPORT_MANIFEST.json").is_file())

            # Verify no raw .lean files exist prior to restore_lean_files.py (MIME safety for cloud save_skill)
            self.assertEqual(list((stage / "cae-axioms").rglob("*.lean")), [])
            lean_txts = sorted(p.name for p in (stage / "cae-axioms").rglob("*.lean.txt"))
            self.assertEqual(
                lean_txts,
                [
                    "ConvexDirectSum.lean.txt",
                    "DissipationGeneric.lean.txt",
                    "EpistemicSignatures.lean.txt",
                    "GalileanBox.lean.txt",
                    "KernelAudit.lean.txt",
                    "LogicCore.lean.txt",
                    "MathSignatures.lean.txt",
                    "MechanicsSignatures.lean.txt",
                    "SequentCore.lean.txt",
                ],
            )

            # Restore via restore_text_assets.py and verify check-lean --profile cae passes
            restore_res = RESTORE_ASSETS.restore_wrapped_files(
                stage / "cae-axioms",
                ".lean.txt",
                stage / "cae-axioms" / "lean_sha256_manifest.json",
            )
            self.assertTrue(restore_res["ok"], restore_res)
            self.assertEqual(restore_res["restored_count"], 9)

            chk = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8",
                    str(stage / "cae-axioms" / "scripts" / "axiom_gate.py"),
                    "check-lean", "--profile", "cae",
                ],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            chk_doc = json.loads(chk.stdout)
            self.assertTrue(chk_doc["ok"])
            self.assertEqual(chk_doc["violation_count"], 0)

    def test_02_surgical_uninstall_preserves_user_assets_and_reinstall_is_clean(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v40-uninstall-") as tmp:
            base = Path(tmp).resolve()
            ag_dir = base / "agy" / "plugins" / "user-guard"
            cx_home = base / "codex"
            cl_home = base / "claude"
            dsh_home = base / "dsh"

            # Pre-seed user custom rules, .system skills, custom agents, custom hooks, and user settings/MCP
            (cx_home / "skills" / ".system" / "openai-docs").mkdir(parents=True)
            sys_skill = cx_home / "skills" / ".system" / "openai-docs" / "SKILL.md"
            sys_skill.write_text("---\nname: openai-docs\n---\nBuilt-in system skill.\n", encoding="utf-8")
            (cx_home / "agents").mkdir(parents=True)
            custom_cx_agent = cx_home / "agents" / "my-solver-helper.toml"
            custom_cx_agent.write_text('name = "my-solver-helper"\n', encoding="utf-8")
            (cx_home / "AGENTS.md").write_text("## 用户个人求解器约定\n- 网格文件统一置于 meshes/ 目录。\n", encoding="utf-8")
            (cx_home / "hooks.json").write_text(
                json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo custom_codex_stop"}]}]}}),
                encoding="utf-8",
            )
            fake_sqlite = cx_home / "state_5.sqlite-wal"
            fake_sqlite.write_bytes(b"SQLITE_WAL_KEEP")

            cl_home.mkdir(parents=True)
            (cl_home / "CLAUDE.md").write_text("## 个人 Claude 偏好\n- 保持简明推导。\n", encoding="utf-8")
            (cl_home / "settings.json").write_text(
                json.dumps({
                    "env": {"MY_CUSTOM_FLAG": "1"},
                    "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo custom_claude_stop"}]}]},
                }),
                encoding="utf-8",
            )
            dsh_home.mkdir(parents=True)
            (dsh_home / ".credentials.yaml").write_text("provider: deepseek-account\n", encoding="utf-8")

            py = [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "install.py")]
            target_flags = [
                "--app", "all",
                "--target-dir", str(ag_dir),
                "--codex-home", str(cx_home),
                "--claude-home", str(cl_home),
                "--dsh-home", str(dsh_home),
                "--with-cc-router",
            ]
            subprocess.run([*py, *target_flags, "--no-zotero", "--skip-test"], cwd=REPO_ROOT, check=True, capture_output=True)
            self.assertTrue((ag_dir / "plugin.json").is_file())
            self.assertTrue((cx_home / "skills" / "cae-harness" / "SKILL.md").is_file())
            self.assertTrue((cl_home / "router" / "router.py").is_file())
            self.assertTrue((dsh_home / "skills" / "cae-axioms" / "SKILL.md").is_file())

            # Uninstall (twice to verify idempotence)
            for _ in range(2):
                subprocess.run([*py, "--uninstall", *target_flags], cwd=REPO_ROOT, check=True, capture_output=True)

            # Managed assets removed
            self.assertFalse(ag_dir.exists())
            self.assertFalse((cx_home / "skills" / "cae-harness").exists())
            self.assertFalse((cx_home / "agents" / "readonly-auditor.toml").exists())
            self.assertFalse((cx_home / "hooks" / "uguard_hook.py").exists())
            self.assertFalse((cl_home / "skills" / "cae-harness").exists())
            self.assertFalse((cl_home / "router").exists())
            self.assertFalse((dsh_home / "skills" / "cae-axioms").exists())
            self.assertFalse((dsh_home / "AGENTS.md").exists())

            # User assets 100% preserved & custom rules restored cleanly without managed R0-R11 header
            self.assertTrue(sys_skill.is_file())
            self.assertTrue(custom_cx_agent.is_file())
            self.assertEqual(fake_sqlite.read_bytes(), b"SQLITE_WAL_KEEP")
            cx_agents_restored = (cx_home / "AGENTS.md").read_text("utf-8")
            self.assertIn("用户个人求解器约定", cx_agents_restored)
            self.assertNotIn("R0.", cx_agents_restored)
            cx_hooks_after = json.loads((cx_home / "hooks.json").read_text("utf-8"))
            self.assertIn("custom_codex_stop", json.dumps(cx_hooks_after))
            self.assertNotIn("uguard_hook.py", json.dumps(cx_hooks_after))

            cl_md_restored = (cl_home / "CLAUDE.md").read_text("utf-8")
            self.assertIn("个人 Claude 偏好", cl_md_restored)
            self.assertNotIn("R0.", cl_md_restored)
            cl_settings_after = json.loads((cl_home / "settings.json").read_text("utf-8"))
            self.assertEqual(cl_settings_after["env"]["MY_CUSTOM_FLAG"], "1")
            self.assertIn("custom_claude_stop", json.dumps(cl_settings_after["hooks"]))
            self.assertNotIn("uguard_hook.py", json.dumps(cl_settings_after["hooks"]))
            self.assertEqual((dsh_home / ".credentials.yaml").read_text("utf-8"), "provider: deepseek-account\n")

            # Re-install after uninstall aligns cleanly with zero drift
            subprocess.run([*py, *target_flags, "--no-zotero", "--skip-test"], cwd=REPO_ROOT, check=True, capture_output=True)
            aud = subprocess.run([*py, "--audit-upgrade", *target_flags], cwd=REPO_ROOT, check=True, capture_output=True, text=True, encoding="utf-8")
            aud_doc = json.loads(aud.stdout)
            for client_key in ("antigravity", "codex", "claude", "dsh"):
                self.assertEqual(aud_doc[client_key]["drift_files"], [], aud_doc[client_key])

    def test_03_verify_and_apply_handoff_batch_guards_hash_dirty_and_diverged_commits(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v40-handoff-") as tmp:
            ws = Path(tmp).resolve()
            mini_repo = ws / "repo"
            mini_repo.mkdir()
            subprocess.run(["git", "init", "-b", "main"], cwd=mini_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=mini_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=mini_repo, check=True, capture_output=True)
            shutil.copytree(
                REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts",
                mini_repo / "template" / "user-guard" / "skills" / "cae-harness" / "scripts",
            )
            (mini_repo / "src").mkdir()
            (mini_repo / "src" / "flux.py").write_text("# Copyright 2026 Xinyu Li (Xinyu-Li-1997)\n# SPDX-License-Identifier: Apache-2.0\nx = 1\n", encoding="utf-8", newline="\n")
            subprocess.run(["git", "add", "-A"], cwd=mini_repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "base"], cwd=mini_repo, check=True, capture_output=True)
            base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=mini_repo, check=True, capture_output=True, text=True).stdout.strip()

            handoff_root = ws / "_gemini_handoff"
            batch = handoff_root / "20261204_flux_fix"
            (batch / "src").mkdir(parents=True)
            new_flux = b"# Copyright 2026 Xinyu Li (Xinyu-Li-1997)\n# SPDX-License-Identifier: Apache-2.0\nx = 2\n"
            (batch / "src" / "flux.py").write_bytes(new_flux)
            manifest_path = handoff_root / "HANDOFF_MANIFEST.json"
            subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8",
                    str(mini_repo / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cloud_handoff_guard.py"),
                    "preflight",
                    "--batch-dir", str(batch),
                    "--manifest-out", str(manifest_path),
                    "--base-commit", base_sha,
                ],
                check=True, capture_output=True, text=True, encoding="utf-8",
            )
            manifest = json.loads(manifest_path.read_text("utf-8"))
            self.assertEqual(manifest["base_commit"], base_sha)

            ver = INSTALLER.verify_handoff_batch(mini_repo, batch)
            self.assertTrue(ver["ok"], ver)
            self.assertTrue(ver["manifest_verified"])
            self.assertEqual(ver["git_diverged_overlaps"], [])

            # Tampered manifest SHA-256 fails closed
            bad_manifest = {"base_commit": base_sha, "files": [{"path": "src/flux.py", "sha256": "0" * 64}]}
            (handoff_root / "HANDOFF_MANIFEST.json").write_text(json.dumps(bad_manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                INSTALLER.apply_handoff_batch(mini_repo, batch)

            # Restore valid manifest; dirty uncommitted overlap fails closed
            (handoff_root / "HANDOFF_MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
            (mini_repo / "src" / "flux.py").write_text("dirty = True\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                INSTALLER.apply_handoff_batch(mini_repo, batch)

            # Reset clean -> apply succeeds atomically!
            subprocess.run(["git", "checkout", "--", "."], cwd=mini_repo, check=True, capture_output=True)
            ap = INSTALLER.apply_handoff_batch(mini_repo, batch, dry_run=False)
            self.assertTrue(ap["ok"])
            self.assertEqual(ap["applied_files"], ["src/flux.py"])
            self.assertEqual((mini_repo / "src" / "flux.py").read_bytes(), new_flux)

            # Diverged commit on overlapping file blocks blind overwrite
            subprocess.run(["git", "add", "-A"], cwd=mini_repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "local advance"], cwd=mini_repo, check=True, capture_output=True)
            with self.assertRaises(ValueError):
                INSTALLER.apply_handoff_batch(mini_repo, batch, dry_run=False)

    def test_04_wave1_shell_heredoc_git_short_o_surrogate_and_standalone_human_locks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v40-sec-") as tmp:
            ws = Path(tmp) / "proj"
            ws.mkdir()
            outside = Path(tmp) / "outside_secret"

            # B-01: comment fake heredoc & ANSI-C escaped quote fake heredoc MUST NOT hide destructive commands
            for tricky_cmd in (
                f"# << 'EOF'\nrm -rf {outside.as_posix()}\nEOF",
                f"echo ok # << 'EOF'\nrm -rf {outside.as_posix()}",
                f"echo $'it\\'s << \"EOF\"'\nrm -rf {outside.as_posix()}\nEOF",
                # B-02: shell/script interpreter stdin heredocs MUST be audited
                f"bash << 'EOF'\nrm -rf {outside.as_posix()}\nEOF",
                f"bash -s << 'EOF'\nrm -rf {outside.as_posix()}\nEOF",
                f"perl - << 'EOF'\nunlink '{outside.as_posix()}';\nEOF",
            ):
                with self.subTest(cmd=tricky_cmd[:36]):
                    hit = status_guard._detect_command_external_mutation(
                        tricky_cmd, str(ws), [status_guard._normalize_cross_env_lexical(str(ws))], [status_guard._normalize_cross_env_lexical(str(ws))], allow_os_temp=False
                    )
                    self.assertIsNotNone(hit, f"Expected external mutation block for: {tricky_cmd}")
                    ro_hit = status_guard._detect_readonly_subagent_command_mutation(tricky_cmd, str(ws))
                    self.assertIsNotNone(ro_hit, f"Expected readonly subagent block for: {tricky_cmd}")

            # B-03: git ls-files -o and git grep -on are strictly read-only, while git log --output=/outside is blocked
            self.assertTrue(shell_lex.parse_readonly_git_prefix(["git", "ls-files", "-o", "--exclude-standard"])[0])
            self.assertTrue(shell_lex.parse_readonly_git_prefix(["git", "grep", "-on", "flux"])[0])
            self.assertFalse(shell_lex.parse_readonly_git_prefix(["git", "log", f"--output={outside.as_posix()}"])[0])
            self.assertIsNone(status_guard._detect_readonly_subagent_command_mutation("git ls-files -o --exclude-standard", str(ws)))
            self.assertIsNone(status_guard._detect_readonly_subagent_command_mutation("git grep -on pattern", str(ws)))

            # B-04: lone UTF-16 surrogate in user_words markdown does not crash and matches atomic_write_text SHA-256
            raw_with_surrogate = f"标题 {chr(0xD800)} 尾部\n"
            dirty_md = user_words.sanitize_surrogates(raw_with_surrogate)
            self.assertNotIn(chr(0xD800), dirty_md)
            md_path = ws / "surrogate_check.md"
            user_words.atomic_write_text(md_path, raw_with_surrogate)
            self.assertEqual(
                hashlib.sha256(dirty_md.encode("utf-8")).hexdigest(),
                hashlib.sha256(md_path.read_bytes()).hexdigest(),
            )

            # 1D-1: standalone _harness._uguard fallback works when uguard_core is absent
            from _harness import _uguard as harness_ug
            self.assertTrue(callable(harness_ug.human_locks_path))
            self.assertTrue(callable(harness_ug.read_human_locks))
            self.assertIsNone(harness_ug.human_lock_denial(None, "codex", "cae_harness_headless", True))


    def test_05_wave3_blind_audit_regressions(self) -> None:
        """覆盖第 3 波净室盲审发现的目录越界卸载阻断、非受管规则保护、自定义 router.json 保留、交接无清单/未跟踪子目录阻断及 Heredoc 管道/续行/包装器防御。"""
        with tempfile.TemporaryDirectory(prefix="v40-wave3-") as tmp:
            base = Path(tmp).resolve()
            outside = base / "outside_secret"

            # 1) --uninstall 拒绝删除仓库根目录或缺少 user-guard 指纹的任意目录
            arbitrary_dir = base / "important_user_data"
            arbitrary_dir.mkdir()
            (arbitrary_dir / "notes.txt").write_text("keep me\n", encoding="utf-8")
            bad_args = INSTALLER.argparse.Namespace(
                target_dir=str(arbitrary_dir),
                codex_home="", codex_skills_dir="", claude_home="", dsh_home="",
                no_codex_agents=False, no_codex_hooks=False, no_codex_rules=False,
                no_claude_skill=False, no_claude_agents=False, no_claude_hooks=False, no_claude_rules=False,
                no_dsh_skill=False, no_dsh_rules=False, with_cc_router=False, dry_run=False,
            )
            with self.assertRaises(ValueError):
                INSTALLER.uninstall_managed_assets(
                    repo_root=REPO_ROOT, args=bad_args,
                    uninstall_ag=True, uninstall_cx=False, uninstall_cl=False, uninstall_dsh=False,
                )
            self.assertTrue((arbitrary_dir / "notes.txt").is_file())

            repo_args = INSTALLER.argparse.Namespace(**{**vars(bad_args), "target_dir": str(REPO_ROOT)})
            with self.assertRaises(ValueError):
                INSTALLER.uninstall_managed_assets(
                    repo_root=REPO_ROOT, args=repo_args,
                    uninstall_ag=True, uninstall_cx=False, uninstall_cl=False, uninstall_dsh=False,
                )

            # 2) 非受管手写 AGENTS.md 即使包含同名标题 `## 工具与运行环境` 及 CRLF 换行，卸载时亦原字节保留不误删
            unmanaged_md = base / "unmanaged_AGENTS.md"
            raw_crlf = b"# My Custom Rules\r\n\r\n## \xe5\xb7\xa5\xe5\x85\xb7\xe4\xb8\x8e\xe8\xbf\x90\xe8\xa1\x8c\xe7\x8e\xaf\xe5\xa2\x83\r\n- Use CUDA 12.6\r\n"
            unmanaged_md.write_bytes(raw_crlf)
            self.assertFalse(INSTALLER._uninstall_global_rules(unmanaged_md, "Codex", dry_run=False))
            self.assertEqual(unmanaged_md.read_bytes(), raw_crlf)

            # 3) 用户修改过的 ~/.claude/router/router.json 在 --uninstall 时严格保留，仅移除受管脚本
            cl_custom = base / "claude_custom_router"
            (cl_custom / "router").mkdir(parents=True)
            (cl_custom / "router" / "router.py").write_text("# managed\n", encoding="utf-8")
            custom_rjson = '{"port": 18999, "custom_provider": "my-private-endpoint"}\n'
            (cl_custom / "router" / "router.json").write_text(custom_rjson, encoding="utf-8")
            INSTALLER._uninstall_claude_router_managed_files(cl_custom, REPO_ROOT, dry_run=False)
            self.assertFalse((cl_custom / "router" / "router.py").exists())
            self.assertEqual((cl_custom / "router" / "router.json").read_text("utf-8"), custom_rjson)

            # 4) verify_handoff_batch 缺失清单、未跟踪子目录重叠与大小写折叠冲突一律 Fail-Closed 阻断
            mini_repo = base / "mini_repo"
            mini_repo.mkdir()
            subprocess.run(["git", "init", "-b", "main"], cwd=mini_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=mini_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=mini_repo, check=True, capture_output=True)
            (mini_repo / "src").mkdir()
            (mini_repo / "src" / "Flux.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=mini_repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=mini_repo, check=True, capture_output=True)
            base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=mini_repo, check=True, capture_output=True, text=True).stdout.strip()

            h_root = base / "_gemini_handoff"
            b_dir = h_root / "20261204_case_and_untracked"
            (b_dir / "src").mkdir(parents=True)
            (b_dir / "new_mod").mkdir(parents=True)
            f1 = b"x = 2\n"
            f2 = b"y = 3\n"
            (b_dir / "src" / "flux.py").write_bytes(f1)
            (b_dir / "new_mod" / "solver.py").write_bytes(f2)

            # Missing manifest -> ok is False!
            ver_no_mf = INSTALLER.verify_handoff_batch(mini_repo, b_dir, installer_root=REPO_ROOT)
            self.assertFalse(ver_no_mf["ok"])
            with self.assertRaises(ValueError):
                INSTALLER.apply_handoff_batch(mini_repo, b_dir, installer_root=REPO_ROOT)

            # Write valid manifest, then dirty `src/Flux.py` (case-fold collision with `src/flux.py`) & untracked `new_mod/solver.py`
            mf_path = h_root / "HANDOFF_MANIFEST.json"
            subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8",
                    str(REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cloud_handoff_guard.py"),
                    "preflight", "--batch-dir", str(b_dir), "--manifest-out", str(mf_path), "--base-commit", base_sha,
                ],
                check=True, capture_output=True, text=True, encoding="utf-8",
            )
            (mini_repo / "src" / "Flux.py").write_text("x = 999\n", encoding="utf-8")
            (mini_repo / "new_mod").mkdir()
            (mini_repo / "new_mod" / "solver.py").write_text("local_untracked = 1\n", encoding="utf-8")
            ver_dirty = INSTALLER.verify_handoff_batch(mini_repo, b_dir, installer_root=REPO_ROOT)
            self.assertEqual(sorted(ver_dirty["git_dirty_overlaps"]), ["new_mod/solver.py", "src/flux.py"])
            with self.assertRaises(ValueError):
                INSTALLER.apply_handoff_batch(mini_repo, b_dir, installer_root=REPO_ROOT)

            # 5) Heredoc 管道解释器、包装器、续行、引号拆分与未闭合定界符全部阻断；git -c core.pager 阻断而 git diff -O 放行
            ws = base / "ws"
            ws.mkdir()
            norm_ws = [status_guard._normalize_cross_env_lexical(str(ws))]
            for adv_cmd in (
                f"cat << 'EOF' | bash\nrm -rf {outside.as_posix()}\nEOF",
                f"timeout 10 bash << 'EOF'\nrm -rf {outside.as_posix()}\nEOF",
                f"sudo -u root bash << 'EOF'\nrm -rf {outside.as_posix()}\nEOF",
                f"ba'sh' << 'EOF'\nrm -rf {outside.as_posix()}\nEOF",
                f"bash \\\n<< 'EOF'\nrm -rf {outside.as_posix()}\nEOF",
                f"cat << 'EOF'\nEOF_MISSING\nrm -rf {outside.as_posix()}",
            ):
                with self.subTest(adv=adv_cmd[:32]):
                    self.assertIsNotNone(
                        status_guard._detect_command_external_mutation(adv_cmd, str(ws), norm_ws, norm_ws, allow_os_temp=False),
                        f"Expected block for: {adv_cmd}",
                    )
                    self.assertIsNotNone(status_guard._detect_readonly_subagent_command_mutation(adv_cmd, str(ws)))

            self.assertIsNotNone(status_guard._detect_readonly_subagent_command_mutation('git -c core.pager="rm -rf src" log -1', str(ws)))
            self.assertIsNotNone(status_guard._detect_readonly_subagent_command_mutation("git log -p --ext-diff", str(ws)))
            self.assertTrue(shell_lex.parse_readonly_git_prefix(["git", "diff", "-O", "orderfile"])[0])
            self.assertEqual(shell_lex.parse_readonly_git_prefix(["git", "-C", str(ws), "-C", "sub", "status"])[1], str(ws / "sub"))
            with mock.patch.object(shell_lex, "os", SimpleNamespace(path=posixpath)):
                self.assertEqual(shell_lex.parse_readonly_git_prefix(["git", "-C", "/outside", "-C", "sub", "status"])[1], "/outside/sub")

            # 6) restore_wrapped_files 写前拦截哈希篡改，绝不先将损坏字节落盘
            tamper_dir = base / "tamper_lean"
            tamper_dir.mkdir()
            (tamper_dir / "LogicCore.lean.txt").write_bytes(b"-- corrupted\n")
            mf_tamper = tamper_dir / "lean_sha256_manifest.json"
            mf_tamper.write_text(json.dumps({"LogicCore.lean": "a" * 64}), encoding="utf-8")
            res_t = RESTORE_ASSETS.restore_wrapped_files(tamper_dir, ".lean.txt", mf_tamper)
            self.assertFalse(res_t["ok"])
            self.assertFalse((tamper_dir / "LogicCore.lean").exists())


    def test_09_real_machine_codex_ultra_cloud_reparse_and_handoff_guards(self) -> None:
        """实机闭环回归：Windows 云盘重解析点豁免、astra+ultra 升级体检零误报、孤儿槽位识别、无指纹 user-guard 拒删与 gitignore 覆盖防护。"""
        from types import SimpleNamespace
        from unittest import mock
        import importlib.util

        spec_rl = importlib.util.spec_from_file_location(
            "_test_restore_lean_files",
            REPO_ROOT / "template" / "cloud-gemini" / "cae-axioms" / "scripts" / "restore_lean_files.py",
        )
        assert spec_rl is not None and spec_rl.loader is not None
        restore_lean_mod = importlib.util.module_from_spec(spec_rl)
        spec_rl.loader.exec_module(restore_lean_mod)

        # 1) Windows 云同步占位重解析点 (0x9000001A) 放行，真实符号链接 (0xA000000C) 阻断
        cloud_st = SimpleNamespace(st_mode=0o100644, st_file_attributes=0x400, st_reparse_tag=0x9000001A)
        symlink_st = SimpleNamespace(st_mode=0o100644, st_file_attributes=0x400, st_reparse_tag=0xA000000C)
        for mod in (RESTORE_ASSETS, restore_lean_mod):
            with mock.patch.object(mod.os, "lstat", return_value=cloud_st):
                self.assertFalse(mod._is_link_or_reparse(Path("cloud_synced_file.lean.txt")))
            with mock.patch.object(mod.os, "lstat", return_value=symlink_st):
                self.assertTrue(mod._is_link_or_reparse(Path("evil_symlink.lean.txt")))

        # 2) rclone_filter_rules.txt 与 wsl_drive_sync.sh 必须显式排除本机覆盖层与嵌套缓存
        rclone_txt = (REPO_ROOT / "tools" / "cloud-relay" / "rclone_filter_rules.txt").read_text(encoding="utf-8")
        wsl_sh_txt = (REPO_ROOT / "tools" / "cloud-relay" / "wsl_drive_sync.sh").read_text(encoding="utf-8")
        for overlay_pat in ("fleet_profile.local.json", "router.local.json", "settings.local.json"):
            self.assertIn(overlay_pat, rclone_txt)
            self.assertIn(overlay_pat, wsl_sh_txt)
        self.assertIn("**/_gemini_handoff/**", rclone_txt)
        self.assertIn("**/__pycache__/**", rclone_txt)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            # 3) --uninstall 对同名但无 plugin.json 指纹的 user-guard 目录与用户主目录本身一律拒绝删除
            unmanaged_ug = base / "user-guard"
            unmanaged_ug.mkdir()
            (unmanaged_ug / "precious.txt").write_text("do_not_delete\n", encoding="utf-8")
            bad_uninst = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "install.py", "--uninstall", "--app", "antigravity", "--target-dir", str(unmanaged_ug)],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertNotEqual(bad_uninst.returncode, 0)
            self.assertTrue((unmanaged_ug / "precious.txt").is_file())

            bad_cl_home = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "install.py", "--uninstall", "--app", "claude", "--claude-home", str(Path.home())],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertNotEqual(bad_cl_home.returncode, 0)

            # 4) 实机 gpt-6.2-astra + ultra 在 --audit-upgrade 下零误报，并准确报告 [hooks.state] 历史残留 :0:1 孤儿槽位
            cx_home = base / "codex_live"
            subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "install.py", "--app", "codex", "--codex-home", str(cx_home), "--no-zotero", "--skip-test"],
                cwd=REPO_ROOT, check=True, capture_output=True, text=True, encoding="utf-8",
            )
            (cx_home / "models_cache.json").write_text(
                json.dumps({
                    "models": [
                        {
                            "slug": "gpt-6.2-sol",
                            "max_context_window": 872000,
                            "supported_reasoning_levels": [{"effort": "high"}, {"effort": "max"}],
                        },
                        {
                            "slug": "gpt-6.2-astra",
                            "max_context_window": 872000,
                            "supported_reasoning_levels": [
                                {"effort": "high"},
                                {"effort": "max"},
                                {"effort": "ultra", "description": "delegation"},
                            ],
                        },
                    ]
                }),
                encoding="utf-8",
            )
            hooks_p_str = str(cx_home / "hooks.json")
            cfg_lines = [
                'model = "gpt-6.2-astra"',
                'model_reasoning_effort = "ultra"',
                "model_context_window = 872000",
                'sandbox_mode = "workspace-write"',
                "",
            ]
            for ev in ("session_start", "post_compact", "user_prompt_submit", "pre_tool_use", "stop"):
                cfg_lines.append(f"[hooks.state.{json.dumps(hooks_p_str + ':' + ev + ':0:0')}]")
                cfg_lines.append('trusted_hash = "sha256:1111"')
            cfg_lines.append(f"[hooks.state.{json.dumps(hooks_p_str + ':stop:0:1')}]")
            cfg_lines.append('trusted_hash = "sha256:2222"')
            (cx_home / "config.toml").write_text("\n".join(cfg_lines) + "\n", encoding="utf-8")

            aud_res = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "install.py", "--audit-upgrade", "--app", "codex", "--codex-home", str(cx_home)],
                cwd=REPO_ROOT, check=True, capture_output=True, text=True, encoding="utf-8",
            )
            aud_doc = json.loads(aud_res.stdout)
            self.assertTrue(aud_doc["codex"]["model_aligned"], aud_doc["codex"])
            self.assertFalse(aud_doc["codex"]["upgrade_recommended"], aud_doc["codex"])
            self.assertEqual(aud_doc["codex"]["hooks_trust"]["orphan_entries"], ["<codex>/hooks.json:stop:0:1"])

            # 5) verify_handoff_batch 拦截命中 .gitignore 的本机私有配置文件（如 fleet_profile.local.json）被静默覆盖
            ig_repo = base / "ig_repo"
            ig_repo.mkdir()
            subprocess.run(["git", "init", "-b", "main"], cwd=ig_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=ig_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=ig_repo, check=True, capture_output=True)
            (ig_repo / ".gitignore").write_text("fleet_profile.local.json\n", encoding="utf-8")
            subprocess.run(["git", "add", ".gitignore"], cwd=ig_repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=ig_repo, check=True, capture_output=True)
            ig_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ig_repo, check=True, capture_output=True, text=True).stdout.strip()
            (ig_repo / "fleet_profile.local.json").write_text('{"private": true}\n', encoding="utf-8")

            ig_batch = base / "handoff_ig" / "20261204_ig_test"
            ig_batch.mkdir(parents=True)
            (ig_batch / "fleet_profile.local.json").write_text('{"private": false}\n', encoding="utf-8", newline="\n")
            ig_mf = base / "handoff_ig" / "HANDOFF_MANIFEST.json"
            subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8",
                    str(REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cloud_handoff_guard.py"),
                    "preflight", "--batch-dir", str(ig_batch), "--manifest-out", str(ig_mf), "--base-commit", ig_sha,
                ],
                check=True, capture_output=True, text=True, encoding="utf-8",
            )
            ver_ig = INSTALLER.verify_handoff_batch(ig_repo, ig_batch, installer_root=REPO_ROOT)
            self.assertIn("fleet_profile.local.json", ver_ig["git_dirty_overlaps"])
            with self.assertRaises(ValueError):
                INSTALLER.apply_handoff_batch(ig_repo, ig_batch, installer_root=REPO_ROOT)


    def test_10_wave_a2_deep_hook_and_gate_regressions(self) -> None:
        """覆盖迟到完成子代理 A2 检出的 B1-B8 深层钩子逃逸、SQLite/DBM 内联写、Git ANSI-C/hooksPath 绕过、文件锁非有限超时与状态推断回归。"""
        from _harness import _uguard as harness_ug
        from _lib import uguard_core as main_ug

        guard_mod = _load_module(
            "v40_cloud_handoff_guard_mod",
            REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cloud_handoff_guard.py",
        )
        case_mod = _load_module(
            "v40_axiom_case_direct_check",
            REPO_ROOT / "template" / "user-guard" / "skills" / "cae-axioms" / "scripts" / "axiom_gate.py",
        )

        # B6: uguard_core 副本哈希严格一致，且 inf/nan 锁超时在竞争下立即返回 TimeoutError 不死锁
        ug_a = (REPO_ROOT / "template" / "user-guard" / "hooks" / "_lib" / "uguard_core.py").read_bytes()
        ug_b = (REPO_ROOT / "template" / "user-guard" / "skills" / "cae-axioms" / "scripts" / "uguard_core.py")
        ug_b_alt = (REPO_ROOT / "template" / "user-guard" / "skills" / "cae-axioms" / "scripts" / "_axiom_lib" / "uguard_core.py").read_bytes()
        self.assertFalse(ug_b.exists())
        self.assertEqual(hashlib.sha256(ug_a).hexdigest(), hashlib.sha256(ug_b_alt).hexdigest())
        for sym in (
            "try_unlink_unheld_lock", "iter_jsonl_lf_lines", "decode_jsonl_line",
            "read_bounded_first_line", "deep_merge_dict", "clamp_hook_safety",
            "try_load_profile_with_local", "load_profile_with_local",
        ):
            self.assertTrue(callable(getattr(harness_ug, sym, None)), f"Missing export on _uguard: {sym}")

        merged_bad_ev = harness_ug._fallback_deep_merge({"hook_safety": {"wall_timeout_sec": 20}}, {"hook_safety": {"event_wall_timeout_sec": "bad"}})
        harness_ug._fallback_clamp_hook_safety_node({"hook_safety": {"wall_timeout_sec": 20}}, merged_bad_ev)
        self.assertNotIn("event_wall_timeout_sec", merged_bad_ev["hook_safety"])

        with tempfile.TemporaryDirectory(prefix="v40-a2-") as td:
            base = Path(td).resolve()
            ws = base / "ws"
            ws.mkdir()
            outside = base / "outside"
            outside.mkdir()
            norm_ws = [status_guard._normalize_cross_env_lexical(str(ws))]

            # Contended lock with inf / nan timeout must fail immediately
            lk = base / "contended.lock"
            with main_ug.advisory_file_lock(lk):
                for bad_t in (float("inf"), float("nan"), -5.0):
                    with self.assertRaises(TimeoutError):
                        with main_ug.advisory_file_lock(lk, timeout_sec=bad_t):
                            pass

            # B3: .NET [IO.File] / [IO.Directory] relative & cd-based escapes + readonly subagent block
            for net_bad in (
                '[IO.File]::WriteAllText("./../outside/pwn.txt", "x")',
                '[System.IO.File]::AppendAllText("sub/../../outside/pwn.txt", "x")',
                'cd ../outside && [IO.File]::WriteAllText("pwn.txt", "x")',
                '$r = [IO.File]::WriteAllText("./../outside/pwn.txt", "x")',
                '[IO.File]::Copy("inside.txt", "./../outside/pwn.txt")',
            ):
                self.assertIsNotNone(
                    status_guard._detect_command_external_mutation(net_bad, str(ws), norm_ws, norm_ws, allow_os_temp=False),
                    f"Expected .NET external block: {net_bad}",
                )
            self.assertIsNone(
                status_guard._detect_command_external_mutation('[IO.File]::WriteAllText("inside.txt", "x")', str(ws), norm_ws, norm_ws, allow_os_temp=False)
            )
            self.assertIsNotNone(
                status_guard._detect_readonly_subagent_command_mutation('[IO.File]::WriteAllText("inside.txt", "x")', str(ws))
            )

            # B4: Readonly subagent allows single-quoted safe Python heredoc, blocks mutating/unquoted-$ heredocs; AST catches sqlite3/dbm/shelve
            safe_hd = "python3 -B - << 'EOF'\nimport json\nprint(json.dumps({'ok': 1}))\nEOF"
            self.assertIsNone(status_guard._detect_readonly_subagent_command_mutation(safe_hd, str(ws)))
            for bad_ro_hd in (
                "python3 -B - << 'EOF'\nimport subprocess\nprint(1)\nEOF",
                "python3 -B - << 'EOF'\nopen('inside.txt', 'w').write('x')\nEOF",
                "python3 -B - << EOF\nprint('$HOME')\nEOF",
                f"python3 -V; bash << 'EOF'\nrm -rf {outside.as_posix()}\nEOF",
            ):
                self.assertIsNotNone(
                    status_guard._detect_readonly_subagent_command_mutation(bad_ro_hd, str(ws)),
                    f"Expected readonly heredoc block: {bad_ro_hd}",
                )

            for py_ext_db in (
                'python3 -c "import sqlite3; sqlite3.connect(\'../outside/pwn.db\')"',
                'python3 -c "import dbm; dbm.open(\'../outside/pwn_dbm\')"',
                'python3 -c "import shelve; shelve.open(\'../outside/pwn_shelve\')"',
            ):
                self.assertIsNotNone(
                    status_guard._detect_command_external_mutation(py_ext_db, str(ws), norm_ws, norm_ws, allow_os_temp=False),
                    f"Expected DB external write block: {py_ext_db}",
                )
            for py_ro_db in (
                'python3 -c "import sqlite3; sqlite3.connect(\':memory:\')"',
                'python3 -c "import sqlite3; sqlite3.connect(\'file:../outside/ro.db?mode=ro\', uri=True)"',
                'python3 -c "import dbm; dbm.open(\'../outside/ro_dbm\', \'r\')"',
            ):
                self.assertIsNone(
                    status_guard._detect_command_external_mutation(py_ro_db, str(ws), norm_ws, norm_ws, allow_os_temp=False),
                    f"Expected readonly DB allow: {py_ro_db}",
                )

            # B5: handoff_gate ANSI-C git $'push' & unsafe git -c core.hooksPath / --exec-path / --git-dir
            self.assertEqual(handoff_gate._classify_run_command("git $'push' origin main"), "blocked_always")
            with mock.patch.object(shell_lex, "os", SimpleNamespace(name="posix")):
                self.assertEqual(handoff_gate._classify_run_command('git "pu"\'sh\' origin main'), "blocked_always")
            self.assertEqual(handoff_gate._classify_run_command("git -c core.hooksPath=/tmp/evil commit -m msg"), "mutating_other")
            self.assertEqual(handoff_gate._classify_run_command("git --exec-path=/tmp/evil add ."), "mutating_other")
            self.assertEqual(handoff_gate._classify_run_command("git --git-dir=/outside/.git commit -m msg"), "mutating_other")
            self.assertEqual(handoff_gate._classify_run_command("git -c user.name=Test -c user.email=test@example.com commit -m msg"), "git_local_commit")

            # B2 & B7.3: cloud_handoff_guard key-value secret detection, placeholder exemption, & _infer_next_stage terminal/stale handling
            b_sec = base / "20261204_sec_scan"
            b_sec.mkdir()
            (b_sec / "leak.txt").write_text(("ANTHROPIC_" + "AUTH_TOKEN") + '="cr_' + '9876543210abcdef123456"\n', encoding="utf-8", newline="\n")
            code_sec, rep_sec = guard_mod.run_preflight(
                guard_mod.argparse.Namespace(batch_dir=str(b_sec), batch_name="", base_commit="", manifest_out="")
            )
            self.assertEqual(code_sec, 2)
            self.assertTrue(any(v["rule"] == "PLAINTEXT_TOKEN_LEAK" for v in rep_sec["violations"]), rep_sec)

            (b_sec / "leak.txt").write_text('ANTHROPIC_AUTH_TOKEN="via-router"\n', encoding="utf-8", newline="\n")
            code_ok, rep_ok = guard_mod.run_preflight(
                guard_mod.argparse.Namespace(batch_dir=str(b_sec), batch_name="", base_commit="", manifest_out="")
            )
            self.assertEqual(code_ok, 0, rep_ok)

            for term_state in ("REBASED", "DOWNGRADED_NEW_CLAIM", "DECLARED_UNDETERMINED"):
                self.assertIsNone(guard_mod._infer_next_stage("cae", term_state, ["S0_TYPING"]))

            # B7.2 & B8: relative project_root anchored to case_path.parent & manifest path traversal rejected
            cases_sub = ws / "cases"
            cases_sub.mkdir()
            dummy_case = cases_sub / "c.json"
            dummy_case.write_text("{}", encoding="utf-8")
            resolved_pr = case_mod._case_mod._resolve_case_project_root({"project_root": ".."}, "", case_path=dummy_case)
            self.assertEqual(resolved_pr, ws.resolve())

            bad_mf = base / "bad_manifest.json"
            bad_mf.write_text(json.dumps({"../escape.lean": "a" * 64}), encoding="utf-8")
            with self.assertRaises(ValueError):
                RESTORE_ASSETS.restore_wrapped_files(ws, ".lean.txt", bad_mf)


class TestCloudHandoffGroundingScope(unittest.TestCase):
    def test_batch_require_light_rechecks_current_workload_before_execution(self) -> None:
        import importlib
        from unittest import mock
        import cae_harness

        dispatch = importlib.import_module(f"{cae_harness._HARNESS_PKG_NAME}.dispatch")
        args = dispatch.build_arg_parser().parse_args([
            "batch", "--spec-file", "request.json", "--require-light",
        ])
        light = {
            "stream_id": "S1", "channel": "cae_harness_headless", "kind": "review",
            "engine": "codex:default", "files": ["input.txt"], "file_count": 1,
            "estimated_tokens": 1, "timeout": 30,
        }
        for stream, switched in ((dict(light, estimated_tokens=10**9), False),
                                 (dict(light, kind="gate"), False), (light, True)):
            with self.subTest(stream=stream, switched=switched):
                with mock.patch.object(dispatch, "_begin_dispatch"), \
                     mock.patch.object(dispatch, "_args_backends", return_value={}), \
                     mock.patch.object(dispatch, "_read_stream_spec", return_value=[stream]), \
                     mock.patch.object(dispatch, "_resolve_plan_streams", return_value=([stream], switched)), \
                     mock.patch.object(dispatch, "_make_run_observer") as observer:
                    with self.assertRaises(cae_harness.HarnessError) as raised:
                        dispatch.cmd_batch(args)
                    self.assertTrue(raised.exception.details["requires_ticket"])
                    observer.assert_not_called()

        with mock.patch.object(dispatch, "_begin_dispatch"), \
             mock.patch.object(dispatch, "_args_backends", return_value={}), \
             mock.patch.object(dispatch, "_read_stream_spec", return_value=[light]), \
             mock.patch.object(dispatch, "_resolve_plan_streams", return_value=([light], False)), \
             mock.patch.object(dispatch, "_make_run_observer", side_effect=RuntimeError("execution reached")):
            with self.assertRaisesRegex(RuntimeError, "execution reached"):
                dispatch.cmd_batch(args)

    def test_handoff_archive_is_excluded_but_explicit_target_is_checked(self) -> None:
        import cae_harness

        with tempfile.TemporaryDirectory(prefix="handoff-grounding-") as tmp:
            root = Path(tmp)
            current = root / "docs" / "current.md"
            archived = root / "_gemini_handoff" / "batch" / "docs" / "old.md"
            syncing = root / ".tmp.driveupload" / "copy.md"
            current.parent.mkdir(parents=True)
            archived.parent.mkdir(parents=True)
            syncing.parent.mkdir()
            current.write_text("# 当前说明\n\n" + "现役技术说明" * 60 + "。\n", encoding="utf-8")
            archived.write_text("# 交接存档\n\n" + "历史技术说明" * 60 + "。\n", encoding="utf-8")
            syncing.write_bytes(archived.read_bytes())

            report = cae_harness.audit_doc_grounding(root, root, doc_hygiene=True)
            self.assertIn("docs/current.md", report["checked_files"])
            self.assertNotIn("_gemini_handoff/batch/docs/old.md", report["checked_files"])
            self.assertNotIn(".tmp.driveupload/copy.md", report["checked_files"])
            self.assertTrue(any(row["file"] == "docs/current.md" for row in report["findings"]))

            explicit = cae_harness.audit_doc_grounding(archived.parent, root, doc_hygiene=True)
            self.assertIn("_gemini_handoff/batch/docs/old.md", explicit["checked_files"])
            self.assertTrue(explicit["findings"])


class TestWave2HardeningRegressions(unittest.TestCase):
    def test_shell_lex_here_string_and_compound_heredoc_delimiter(self) -> None:
        from _lib import shell_lex

        cmd_herestring = "cat <<< 'EOF'\nrm -rf /outside/danger\nEOF"
        stripped = shell_lex._strip_quoted_heredoc_bodies(cmd_herestring)
        self.assertIn("rm -rf /outside/danger", stripped)

        cmd_compound = "cat << 'EO'F\nrm -rf /outside/danger\nEO\nEOF"
        stripped_c = shell_lex._strip_quoted_heredoc_bodies(cmd_compound)
        self.assertIn("rm -rf /outside/danger", stripped_c)

    def test_uguard_core_mirrors_identical_and_status_guard_wave2_fixes(self) -> None:
        import errno
        from unittest import mock

        core_main = (REPO_ROOT / "template/user-guard/hooks/_lib/uguard_core.py").read_bytes()
        core_axiom = (REPO_ROOT / "template/user-guard/skills/cae-axioms/scripts/_axiom_lib/uguard_core.py").read_bytes()
        self.assertEqual(core_main, core_axiom)

        import status_guard

        with tempfile.TemporaryDirectory(prefix="wave2-sg-") as tmp:
            root = Path(tmp)
            ws = root / "ws"
            ws.mkdir()
            state_dir = root / "state"
            logs_dir = root / "logs"

            # B2: Path.as_uri() + "?mode=ro" with uri=True allowed; file::memory: without uri=True blocked
            norm_ws = [status_guard._normalize_cross_env_lexical(str(ws))]
            db_abs = (root / "outside.db").as_posix()
            py_ro = (
                "python -c \"import sqlite3; from pathlib import Path; "
                f"sqlite3.connect(Path('{db_abs}').resolve().as_uri() + '?mode=ro', uri=True)\""
            )
            hits_ro = status_guard._detect_command_external_mutation(py_ro, str(ws), norm_ws, norm_ws, allow_os_temp=False)
            self.assertIsNone(hits_ro, hits_ro)

            py_mem_no_uri = "python -c \"import sqlite3; sqlite3.connect('file::memory:?cache=shared')\""
            hits_mem_out = status_guard._detect_command_external_mutation(
                f"cd ../outside && {py_mem_no_uri}", str(ws), norm_ws, norm_ws, allow_os_temp=False,
            )
            self.assertIsNotNone(hits_mem_out, "file::memory: without uri=True outside ws must not be exempted")
            py_mem_with_uri = "python -c \"import sqlite3; sqlite3.connect('file::memory:?cache=shared', uri=True)\""
            self.assertIsNone(
                status_guard._detect_command_external_mutation(
                    f"cd ../outside && {py_mem_with_uri}", str(ws), norm_ws, norm_ws, allow_os_temp=False,
                )
            )

            # S1-S1: hardlinked lock file raises EINVAL with stage & nlink diagnostic metadata; PreToolUse remains fail-closed
            from _lib import uguard_core as core_mod

            lk = state_dir / "hl.lock"
            lk_alias = state_dir / "hl_alias.lock"
            state_dir.mkdir(parents=True, exist_ok=True)
            lk.write_bytes(b"\x00")
            os.link(lk, lk_alias)
            with self.assertRaises(OSError) as caught_lk:
                with core_mod.advisory_file_lock(lk):
                    pass
            self.assertEqual(caught_lk.exception.errno, errno.EINVAL)
            self.assertIn("锁文件必须为独立普通文件", str(caught_lk.exception))
            self.assertIn("stage=opened", str(caught_lk.exception))
            self.assertIn("nlink=2", str(caught_lk.exception))

            ro_payload = {
                "_client": "codex",
                "session_id": "wave2-lock-session",
                "cwd": str(ws),
                "tool_name": "Bash",
                "tool_input": {"command": "git status"},
            }
            lock_err = OSError(errno.EINVAL, "锁文件必须为独立普通文件 (stage=opened, nlink=2)", str(state_dir / "x.lock"))
            with mock.patch.object(status_guard.user_words, "session_state_lock", side_effect=lock_err), \
                 mock.patch.object(status_guard, "log_event") as mock_log:
                out_ro = status_guard.handle_claude_pre_tool_use(ro_payload, state_dir=state_dir, logs_dir=logs_dir)
                self.assertEqual(out_ro.get("hookSpecificOutput", {}).get("permissionDecision"), "deny")
                self.assertTrue(
                    any("stage=opened, nlink=2" in str(c) for c in mock_log.call_args_list),
                    mock_log.call_args_list,
                )

    def test_router_url_normalization_and_ccswitch_ipv6_loopback_and_query_only(self) -> None:
        import sqlite3
        from contextlib import closing
        from unittest import mock

        admin = _load_module("wave2_ccswitch_admin", REPO_ROOT / "template/claude/router/ccswitch_admin.py")
        router = _load_module("wave2_router", REPO_ROOT / "template/claude/router/router.py")

        with tempfile.TemporaryDirectory(prefix="wave2-router-") as tmp:
            root = Path(tmp)
            rcfg = root / "router.json"
            rcfg.write_text(json.dumps({
                "listen": "::1",
                "port": 8241,
                "default_upstream": "  https://api.example.com/v1  ",
                "routes": [{"prefix": "ds", "upstream": " https://api.deepseek.com/anthropic "}],
            }), encoding="utf-8")
            loaded = router.load_config(str(rcfg))
            self.assertEqual(loaded["default_upstream"], "https://api.example.com/v1")
            self.assertEqual(loaded["routes"][0]["upstream"], "https://api.deepseek.com/anthropic")

            specs = admin._build_card_templates(8241, router_host="::1")
            router_card_fn = next(fn for name, (fn, _, _) in specs.items() if name not in ("Kimi", "DeepSeek"))
            self.assertEqual(router_card_fn()["ANTHROPIC_BASE_URL"], "http://[::1]:8241")

            seen_urls = []

            class _FakeResp:
                status = 200
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self, n=-1): return b'{"ok": true, "port": 8241}'

            def _fake_urlopen(url, timeout=2.0):
                seen_urls.append(url)
                return _FakeResp()

            db_path = root / "cc-switch.db"
            with closing(sqlite3.connect(db_path)) as con:
                con.execute("CREATE TABLE providers (id TEXT PRIMARY KEY, app_type TEXT, name TEXT, settings_config TEXT, is_current INTEGER DEFAULT 0)")
                con.execute("PRAGMA user_version=31")
                con.commit()

            with mock.patch.object(admin.urllib.request, "urlopen", side_effect=_fake_urlopen):
                st = admin.inspect_status(db_path, None, router_port=8241, router_host="::1")
            self.assertEqual(seen_urls, ["http://[::1]:8241/__router/health"])
            self.assertTrue(st["router_health"]["ok"])

    def test_install_desktop_version_drift_and_grounding_excludes_drivedownload(self) -> None:
        import cae_harness

        live_pf = json.loads(
            (REPO_ROOT / "template/user-guard/skills/cae-harness/fleet_profile.json").read_text(encoding="utf-8")
        )
        mat, sigs, _ = INSTALLER._probe_client_capabilities(
            {"antigravity": {"native_binary": None}},
            {"antigravity": "1.5.25"},
            live_pf,
            REPO_ROOT,
            is_sandbox_run=True,
            active_clients={"antigravity": True, "codex": False, "claude": False, "dsh": False},
            desktop_versions={"antigravity": "3.0.0"},
        )
        self.assertEqual(mat["antigravity"]["desktop_version"], "3.0.0")
        self.assertEqual(mat["antigravity"]["tested_desktop_version"], "2.38.0")
        self.assertTrue(mat["antigravity"]["major_version_jump"])
        self.assertEqual(mat["antigravity"]["drift_state"], "drift_needs_adapter")
        self.assertTrue(any(s["code"] == "evolve_antigravity_capabilities" for s in sigs))

        with tempfile.TemporaryDirectory(prefix="wave2-grounding-") as tmp:
            root = Path(tmp)
            for rel in (".tmp.drivedownload/a.md", ".integration-evidence/b.md", "docs/ok.md"):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("# 标题\n\n简明说明。\n", encoding="utf-8")
            rep = cae_harness.audit_doc_grounding(root, root, doc_hygiene=True)
            self.assertIn("docs/ok.md", rep["checked_files"])
            self.assertNotIn(".tmp.drivedownload/a.md", rep["checked_files"])
            self.assertNotIn(".integration-evidence/b.md", rep["checked_files"])


class TestWave4CrossVerifyRegressions(unittest.TestCase):
    def test_restore_text_assets_rejects_dir_conflict_before_partial_write(self) -> None:
        with tempfile.TemporaryDirectory(prefix="wave4-restore-") as tmp:
            root = Path(tmp)
            a_bytes = b"-- A ok\n"
            b_bytes = b"-- B ok\n"
            (root / "A.lean.txt").write_bytes(a_bytes)
            (root / "B.lean.txt").write_bytes(b_bytes)
            (root / "B.lean").mkdir()
            mf = root / "lean_sha256_manifest.json"
            mf.write_text(json.dumps({
                "A.lean": hashlib.sha256(a_bytes).hexdigest(),
                "B.lean": hashlib.sha256(b_bytes).hexdigest(),
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                RESTORE_ASSETS.restore_wrapped_files(root, ".lean.txt", mf)
            self.assertFalse((root / "A.lean").exists())

            # C2-10: os.walk onerror aborts restore without partial writes even when manifest is omitted
            (root / "B.lean").rmdir()

            def _walk_with_err(top, topdown=True, onerror=None, followlinks=False):
                if onerror is not None:
                    onerror(PermissionError(13, "denied", str(root / "unreadable")))
                yield (str(root), [], ["A.lean.txt"])

            with mock.patch.object(RESTORE_ASSETS.os, "walk", side_effect=_walk_with_err):
                with self.assertRaises(ValueError):
                    RESTORE_ASSETS.restore_wrapped_files(root, ".lean.txt", None)
            self.assertFalse((root / "A.lean").exists())

    def test_ccswitch_admin_loopback_switch_card_and_sync_filters(self) -> None:
        import sqlite3
        from contextlib import closing
        from unittest import mock

        admin = _load_module("wave4_ccswitch_admin", REPO_ROOT / "template/claude/router/ccswitch_admin.py")
        for ok_host in ("localhost", "127.0.0.1", "127.0.0.2", "::1", "[::1]"):
            self.assertTrue(admin._is_loopback_host(ok_host), ok_host)
        for bad_host in ("", "198.51.100.1", "api.example.com", "2001:db8::1"):
            self.assertFalse(admin._is_loopback_host(bad_host), bad_host)
        self.assertIsNone(admin._NoRedirectHandler().redirect_request(None, None, 302, "Found", {}, "http://example.com"))

        with tempfile.TemporaryDirectory(prefix="wave4-ccswitch-") as tmp:
            root = Path(tmp)
            db_path = root / "cc-switch.db"
            settings_path = root / "settings.json"
            settings_path.write_text("{}", encoding="utf-8")
            card_cfg = json.dumps({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.2:8240", "ANTHROPIC_AUTH_TOKEN": "via-router"}})
            with closing(sqlite3.connect(db_path)) as con:
                con.execute("CREATE TABLE providers (id TEXT PRIMARY KEY, app_type TEXT, name TEXT, settings_config TEXT, is_current INTEGER DEFAULT 0)")
                con.execute("PRAGMA user_version=31")
                con.execute("INSERT INTO providers VALUES ('p1', 'claude', 'LoopbackCard', ?, 0)", (card_cfg,))
                con.commit()
            seen_urls = []

            class _FailOpener:
                def open(self, url, timeout=2.0):
                    seen_urls.append(url)
                    raise OSError("connection refused")

            with mock.patch.object(admin.urllib.request, "build_opener", return_value=_FailOpener()):
                with self.assertRaises(RuntimeError):
                    admin.switch_card(db_path, settings_path, "LoopbackCard", require_router_alive=True)
            self.assertEqual(seen_urls, ["http://127.0.0.2:8240/__router/health"])

        rclone_txt = (REPO_ROOT / "tools/cloud-relay/rclone_filter_rules.txt").read_text(encoding="utf-8")
        wsl_sh_txt = (REPO_ROOT / "tools/cloud-relay/wsl_drive_sync.sh").read_text(encoding="utf-8")
        self.assertIn("- .git-credentials", rclone_txt)
        self.assertIn("- **/.git-credentials", rclone_txt)
        self.assertIn('--exclude=".git-credentials"', wsl_sh_txt)
        self.assertIn('--exclude=".tmp.driveupload/"', wsl_sh_txt)
        self.assertIn("|| rc=$?", wsl_sh_txt)
        self.assertIn('return "$rc"', wsl_sh_txt)
        self.assertIn("预演完成（未写入磁盘）", wsl_sh_txt)
        for cred in (".netrc", ".npmrc", ".pypirc", "id_rsa", "id_ed25519"):
            self.assertIn(f"- {cred}", rclone_txt)
            self.assertIn(f'--exclude="{cred}"', wsl_sh_txt)

    def test_windows_cloud_sync_lock_isolation_and_sweep(self) -> None:
        import errno
        import time
        from unittest import mock

        from _lib import uguard_core as core_mod

        core_main = (REPO_ROOT / "template/user-guard/hooks/_lib/uguard_core.py").read_bytes()
        core_axiom = (REPO_ROOT / "template/user-guard/skills/cae-axioms/scripts/_axiom_lib/uguard_core.py").read_bytes()
        self.assertEqual(core_main, core_axiom)

        with tempfile.TemporaryDirectory(prefix="wave4-lock-iso-") as tmp:
            root = Path(tmp)
            fake_local = root / "localappdata"
            fake_home = root / "home"
            synced_drive_root = root / "drive_synced"
            (synced_drive_root / ".tmp.driveupload").mkdir(parents=True)
            drive_state = synced_drive_root / "sub" / "state"
            drive_state.mkdir(parents=True)
            dot_state = fake_home / ".gemini" / "antigravity" / "plugin_data" / "user-guard" / "state"
            dot_state.mkdir(parents=True)
            plain_state = root / "plain_state"
            plain_state.mkdir(parents=True)

            if os.name == "nt":
                with patch_environ({"LOCALAPPDATA": str(fake_local)}), \
                     mock.patch.object(Path, "home", return_value=fake_home):
                    # 1) Non-synced path stays in-place
                    plain_lock = plain_state / ".plain-sid.lock"
                    self.assertEqual(core_mod.resolve_effective_lock_path(plain_lock), plain_lock)
                    with core_mod.advisory_file_lock(plain_lock):
                        self.assertTrue(plain_lock.is_file())

                    # 2) .tmp.driveupload ancestor redirects lock into %LOCALAPPDATA%/user-guard/locks/
                    drive_lock = drive_state / ".drive-sid.lock"
                    eff_drive = core_mod.resolve_effective_lock_path(drive_lock)
                    self.assertEqual(eff_drive.parent, fake_local / "user-guard" / "locks")
                    # Even if an old leftover hardlinked lock sits in synced dir, redirected lock succeeds cleanly
                    drive_lock.write_bytes(b"\x00")
                    os.link(drive_lock, drive_state / ".drive-sid-hl.lock")
                    with core_mod.advisory_file_lock(drive_lock):
                        self.assertTrue(eff_drive.is_file())
                        self.assertEqual(eff_drive.lstat().st_nlink, 1)

                    # 3) ~/.gemini client config dir redirects lock into %LOCALAPPDATA%/user-guard/locks/
                    dot_lock = dot_state / ".dot-sid.lock"
                    eff_dot = core_mod.resolve_effective_lock_path(dot_lock)
                    self.assertEqual(eff_dot.parent, fake_local / "user-guard" / "locks")
                    with core_mod.advisory_file_lock(dot_lock):
                        self.assertTrue(eff_dot.is_file())
                        self.assertFalse(dot_lock.exists())

                    # 4) Hardlink at redirected lock path STILL fails closed with EINVAL, and symlinked original ancestor STILL fails closed
                    with self.assertRaises(OSError) as caught_sym:
                        with core_mod.advisory_file_lock(dot_lock, link_check=lambda p: p == dot_state):
                            pass
                    self.assertEqual(caught_sym.exception.errno, errno.EINVAL)
                    os.link(eff_dot, eff_dot.with_name("hl_redirected.lock"))
                    with self.assertRaises(OSError) as caught_hl:
                        with core_mod.advisory_file_lock(dot_lock):
                            pass
                    self.assertEqual(caught_hl.exception.errno, errno.EINVAL)
                    eff_dot.with_name("hl_redirected.lock").unlink()

                    # 5) C2-1 & C2-2: extended-length & 8.3 short path normalize identically, invalid LOCALAPPDATA fails closed,
                    #    and sweep_stale_lock_files checks ancestor links and restricts local_lock_root to 32-hex locks
                    ext_dot = Path("\\\\?\\" + str(dot_lock.resolve()))
                    self.assertEqual(core_mod.resolve_effective_lock_path(ext_dot), eff_dot)
                    import ctypes
                    from ctypes import wintypes
                    get_short = ctypes.windll.kernel32.GetShortPathNameW
                    get_short.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
                    get_short.restype = wintypes.DWORD
                    needed = get_short(str(dot_state), None, 0)
                    if needed > 0:
                        sbuf = ctypes.create_unicode_buffer(needed + 1)
                        if 0 < get_short(str(dot_state), sbuf, needed + 1) <= needed:
                            short_dot_lock = Path(sbuf.value) / dot_lock.name
                            self.assertEqual(core_mod.resolve_effective_lock_path(short_dot_lock), eff_dot)
                    with patch_environ({"LOCALAPPDATA": "relative\\not_abs"}):
                        with self.assertRaises(OSError) as caught_bad_la:
                            core_mod.resolve_effective_lock_path(dot_lock)
                        self.assertEqual(caught_bad_la.exception.errno, errno.EINVAL)

                    stale_ts = time.time() - 10 * 86400
                    os.utime(eff_drive, (stale_ts, stale_ts))
                    non_hash_lock = (fake_local / "user-guard" / "locks" / ".custom-user.lock")
                    non_hash_lock.write_bytes(b"\x00")
                    os.utime(non_hash_lock, (stale_ts, stale_ts))
                    plain_removed = user_words.sweep_stale_lock_files(plain_state)
                    self.assertEqual(plain_removed, 0)
                    self.assertTrue(eff_drive.exists(), "plain_state sweep must not touch %LOCALAPPDATA% locks")
                    # Ancestor link on fake_local/user-guard blocks sweeping local_lock_root
                    with mock.patch.object(user_words, "_is_reparse_or_link", side_effect=lambda p: p == fake_local / "user-guard"):
                        user_words.sweep_stale_lock_files(dot_state)
                    self.assertTrue(eff_drive.exists(), "ancestor link must block local_lock_root sweep")
                    (dot_state / ".lock_sweep.stamp").unlink(missing_ok=True)
                    dot_removed = user_words.sweep_stale_lock_files(dot_state)
                    self.assertGreaterEqual(dot_removed, 1)
                    self.assertFalse(eff_drive.exists())
                    self.assertTrue(non_hash_lock.exists(), "non-32-hex lock in local_lock_root must not be swept")

                    # 6) V4.0.1: Volume{GUID} extended path preserved in lock key & unset LOCALAPPDATA works before AppData/Local exists
                    guid_a = "-".join(("0" * 8, "1" * 4, "2" * 4, "3" * 4, "4" * 12))
                    guid_b = "-".join(("9" * 8, "8" * 4, "7" * 4, "6" * 4, "5" * 12))
                    vol_a = Path(f"\\\\?\\Volume{{{guid_a}}}\\state\\.sid.lock")
                    vol_b = Path(f"\\\\?\\Volume{{{guid_b}}}\\state\\.sid.lock")
                    self.assertNotEqual(core_mod._normalize_windows_lock_key(vol_a), core_mod._normalize_windows_lock_key(vol_b))
                    self.assertTrue(core_mod._normalize_windows_lock_key(vol_a).startswith("\\\\?\\volume{"))
                    fresh_home = root / "fresh_home_no_appdata"
                    fresh_home.mkdir()
                    env_without_la = {k: v for k, v in os.environ.items() if k.upper() != "LOCALAPPDATA"}
                    with patch_environ(env_without_la, clear=True), \
                            mock.patch.object(core_mod.Path, "home", return_value=fresh_home):
                        self.assertEqual(core_mod.resolve_local_lock_root(), fresh_home / "AppData" / "Local" / "user-guard" / "locks")

                    # 7) V4.0.1: Google Drive Desktop .tmp.driveupload staging hardlink allowed for atomic os.replace, arbitrary hardlink rejected
                    sync_dir = root / "synced_cfg"
                    stage_dir = sync_dir / ".tmp.driveupload"
                    sub_dir = sync_dir / "config" / "plugins"
                    stage_dir.mkdir(parents=True)
                    sub_dir.mkdir(parents=True)
                    managed_fp = sub_dir / "fs_safety.py"
                    managed_fp.write_text("# v1\n", encoding="utf-8")
                    staged_hl = stage_dir / "511794"
                    os.link(managed_fp, staged_hl)
                    self.assertFalse(core_mod.has_unsafe_hardlink(managed_fp))
                    core_mod.atomic_write_text(managed_fp, "# v2\n", reject_hardlink=True)
                    self.assertEqual(managed_fp.read_text(encoding="utf-8"), "# v2\n")
                    self.assertEqual(staged_hl.read_text(encoding="utf-8"), "# v1\n")
                    self.assertEqual(managed_fp.stat().st_nlink, 1)
                    evil_hl = sub_dir / "outside_alias.py"
                    os.link(managed_fp, evil_hl)
                    self.assertTrue(core_mod.has_unsafe_hardlink(managed_fp))
                    with self.assertRaises(OSError) as caught_evil_hl:
                        core_mod.atomic_write_text(managed_fp, "# v3\n", reject_hardlink=True)
                    self.assertEqual(caught_evil_hl.exception.errno, errno.EINVAL)
            else:
                self.assertIsNone(core_mod.resolve_local_lock_root())
                drive_lock = drive_state / ".drive-sid.lock"
                self.assertEqual(core_mod.resolve_effective_lock_path(drive_lock), drive_lock)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""cloud_handoff_guard.py 确定性单元测试套件。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REPO_CAND = _REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cloud_handoff_guard.py"
SCRIPT_PATH = _REPO_CAND if _REPO_CAND.is_file() else (_REPO_ROOT / "skills" / "cae-harness" / "scripts" / "cloud_handoff_guard.py")


def _run_cli(*args: str, cwd: Path | None = None) -> tuple[int, dict, str]:
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPT_PATH), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, payload, proc.stderr


class TestCloudHandoffGuardPreflight(unittest.TestCase):
    def test_clean_batch_passes_without_mutating_batch_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = root / "20261203_flux_fix"
            (batch / "src").mkdir(parents=True)
            code_bytes = b"#include <cmath>\ndouble flux(double u) { return 0.5 * u * u; }\n"
            doc_bytes = "# 算子修订说明\n\n保持二阶精度与局部守恒。\n".encode("utf-8")
            (batch / "src" / "flux.hpp").write_bytes(code_bytes)
            (batch / "NOTES.md").write_bytes(doc_bytes)
            manifest_out = root / "manifest.json"

            rc, out, stderr = _run_cli(
                "preflight",
                "--batch-dir",
                str(batch),
                "--manifest-out",
                str(manifest_out),
            )
            self.assertEqual(rc, 0, msg=f"unexpected failure: {out} {stderr}")
            self.assertTrue(out["ok"])
            self.assertEqual(out["file_count"], 2)
            self.assertEqual([f["rel_path"] for f in out["files"]], ["NOTES.md", "src/flux.hpp"])
            self.assertEqual(out["files"][1]["sha256"], hashlib.sha256(code_bytes).hexdigest())
            self.assertEqual(out["host_merge_shell"], "WSL2 / Linux / Git Bash")
            self.assertEqual(len(out["host_merge_commands"]), 3)
            for command in out["host_merge_commands"]:
                self.assertIn(out["batch_tree_sha256"], shlex.split(command))
                self.assertIn(f"_gemini_handoff/{batch.name}", shlex.split(command))
                self.assertNotIn("cp ", command)
            actual_files = sorted(p.relative_to(batch).as_posix() for p in batch.rglob("*") if p.is_file())
            self.assertEqual(actual_files, ["NOTES.md", "src/flux.hpp"])
            self.assertTrue(manifest_out.is_file())

    def test_manifest_inside_batch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            batch = Path(tmp) / "20261203_bad_manifest"
            batch.mkdir()
            (batch / "a.py").write_bytes(b"x = 1\n")
            rc, out, _ = _run_cli(
                "preflight",
                "--batch-dir",
                str(batch),
                "--manifest-out",
                str(batch / "SHA256.json"),
            )
            self.assertEqual(rc, 2)
            rules = {v["rule"] for v in out["violations"]}
            self.assertIn("MANIFEST_INSIDE_BATCH_FORBIDDEN", rules)
            self.assertFalse((batch / "SHA256.json").exists())

    def test_rejects_bom_crlf_binary_and_invalid_batch_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            batch = Path(tmp) / "bad name"
            batch.mkdir()
            (batch / "bom.py").write_bytes(b"\xef\xbb\xbfx = 1\n")
            (batch / "crlf.py").write_bytes(b"a = 1\r\nb = 2\n")
            (batch / "bin.dat").write_bytes(b"\x00\x01\x02")
            rc, out, _ = _run_cli("preflight", "--batch-dir", str(batch))
            self.assertEqual(rc, 2)
            rules = [v["rule"] for v in out["violations"]]
            self.assertIn("INVALID_BATCH_NAME", rules)
            self.assertEqual(rules.count("ENCODING_OR_EOL_VIOLATION"), 3)

            clean_batch = Path(tmp) / "20261203_bin_ok"
            clean_batch.mkdir()
            (clean_batch / "ok.py").write_bytes(b"x = 1\n")
            (clean_batch / "bin.dat").write_bytes(b"\x00\x01\x02")
            rc2, out2, _ = _run_cli("preflight", "--batch-dir", str(clean_batch), "--allow-binary")
            self.assertEqual(rc2, 0)
            self.assertTrue(out2["ok"])

    def test_rejects_ntfs_trailing_dot_colon_and_nfc_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            batch = Path(tmp) / "20261203_ntfs_guard"
            batch.mkdir()
            (batch / "caf\u00e9.py").write_bytes(b"c = 3\n")
            (batch / "cafe\u0301.py").write_bytes(b"d = 4\n")

            if os.name == "nt":
                # NTFS cannot expose ':' as a filename, and normal Win32 paths strip trailing '.'.
                spec = importlib.util.spec_from_file_location("cloud_guard_ntfs_fixture", SCRIPT_PATH)
                guard = importlib.util.module_from_spec(spec)
                assert spec and spec.loader
                spec.loader.exec_module(guard)
                args = guard.build_parser().parse_args(["preflight", "--batch-dir", str(batch)])
                entries = ["trailing.", "bad:ads.txt", "caf\u00e9.py", "cafe\u0301.py"]
                with mock.patch.object(guard.os, "walk", return_value=[(str(batch.resolve()), [], entries)]):
                    rc, out = guard.run_preflight(args)
            else:
                (batch / "trailing.").write_bytes(b"a = 1\n")
                (batch / "bad:ads.txt").write_bytes(b"b = 2\n")
                rc, out, _ = _run_cli("preflight", "--batch-dir", str(batch))
            self.assertEqual(rc, 2)
            details = " | ".join(v["detail"] for v in out["violations"])
            self.assertIn("尾随空格或尾随句点", details)
            self.assertIn("非法字符", details)
            self.assertIn("NFC", details)

    def test_rejects_symlink_reserved_name_and_junk_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            batch = Path(tmp) / "20261203_fs_safety"
            (batch / "empty_sub").mkdir(parents=True)
            (batch / "__pycache__").mkdir(parents=True)
            (batch / "__pycache__" / "x.cpython-311.pyc").write_bytes(b"123")
            (batch / "NUL.tar.gz").write_bytes(b"reserved\n")
            if os.name == "nt":
                target = Path(tmp) / "outside"
                target.mkdir()
                (target / "secret.txt").write_bytes(b"secret\n")
                proc = subprocess.run(
                    ["cmd.exe", "/c", "mklink", "/J", str(batch / "link"), str(target)],
                    capture_output=True, timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
            else:
                target = Path(tmp) / "outside.txt"
                target.write_bytes(b"secret\n")
                os.symlink(target, batch / "link.txt")

            rc, out, _ = _run_cli("preflight", "--batch-dir", str(batch))
            self.assertEqual(rc, 2)
            rules = {v["rule"] for v in out["violations"]}
            self.assertIn("UNSAFE_OR_LINKED_PATH", rules)
            self.assertIn("EMPTY_OR_JUNK_ENTRY", rules)

    def test_rejects_sandbox_leak_and_redacts_plaintext_token_even_in_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            batch = Path(tmp) / "20261203_leak_check"
            batch.mkdir()
            fake_tok = "ghp_" + ("A1b2C3d4E5f6" * 3)
            leaked_prefix = "/" + "working_dir/"
            content = (
                f"cfg_path = '{leaked_prefix}c_abc123/temp.json'\n"
                f"token = '{fake_tok}'\n"
            ).encode("utf-8")
            (batch / "leak.py").write_bytes(content)
            (batch / "archive.bin").write_bytes(b"\x00\x01" + fake_tok.encode("ascii") + b"\x00")

            rc, out, stderr = _run_cli("preflight", "--batch-dir", str(batch), "--allow-binary")
            self.assertEqual(rc, 2)
            rules = [v["rule"] for v in out["violations"]]
            self.assertIn("SANDBOX_OR_HOST_PATH_LEAK", rules)
            self.assertEqual(rules.count("PLAINTEXT_TOKEN_LEAK"), 2)
            raw_dump = json.dumps(out, ensure_ascii=False) + stderr
            self.assertNotIn(fake_tok, raw_dump)

    def test_os_walk_onerror_blocks_preflight_and_rejects_partial_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = root / "20261206_walk_err"
            (batch / "secret_dir").mkdir(parents=True)
            (batch / "ok.py").write_bytes(b"x = 1\n")
            manifest_out = root / "manifest.json"

            spec = importlib.util.spec_from_file_location("cloud_guard_walk_err_fixture", SCRIPT_PATH)
            guard = importlib.util.module_from_spec(spec)
            assert spec and spec.loader
            spec.loader.exec_module(guard)
            args = guard.build_parser().parse_args([
                "preflight", "--batch-dir", str(batch), "--manifest-out", str(manifest_out),
            ])
            seen_onerror = []

            def _fake_walk(top, topdown=True, onerror=None, followlinks=False):
                seen_onerror.append(onerror)
                if onerror is not None:
                    err = PermissionError(13, "Permission denied", str(batch / "secret_dir"))
                    onerror(err)
                yield (str(top), [], ["ok.py"])

            with mock.patch.object(guard.os, "walk", side_effect=_fake_walk):
                rc, out = guard.run_preflight(args)
            self.assertEqual(rc, 2)
            self.assertFalse(out["ok"])
            self.assertTrue(seen_onerror and callable(seen_onerror[0]))
            self.assertTrue(any(v["rule"] == "UNSAFE_OR_LINKED_PATH" and "secret_dir" in v["rel_path"] for v in out["violations"]), out["violations"])
            self.assertFalse(manifest_out.exists())

    def test_receipt_commands_use_guarded_installer_and_pin_reviewed_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_COUNT="0")
            git = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                   "-c", "commit.gpgSign=false"]
            def git_cmd(*args):
                return subprocess.check_output([*git, *args], cwd=repo, env=env, text=True)
            git_cmd("init", "-q")
            dest = repo / "EOF"
            dest.write_bytes(b"initial\n")
            git_cmd("add", "EOF")
            git_cmd("commit", "-qm", "baseline")
            base = git_cmd("rev-parse", "HEAD").strip()
            batch = repo / "_gemini_handoff/20261206_eof_names"
            batch.mkdir(parents=True)
            (batch / "EOF").write_bytes(b"ok = 1\n")
            (batch / "EOF_LIST").write_bytes(b"ok = 2\n")
            manifest = batch.with_name(batch.name + "_MANIFEST.json")
            def preflight():
                return _run_cli("preflight", "--batch-dir", str(batch), "--base-commit", base, "--manifest-out", str(manifest))
            rc, out, stderr = preflight()
            self.assertEqual(rc, 0, msg=f"{out} {stderr}")
            verify, preview, apply = [shlex.split(cmd) for cmd in out["host_merge_commands"]]
            def invoke(tokens):
                self.assertEqual(tokens[:4], ["python3", "-B", "-X", "utf8"])
                self.assertIn("USER_GUARD_INSTALLER", tokens[4])
                return subprocess.run([sys.executable, *tokens[1:4], str(_REPO_ROOT / "install.py"), *tokens[5:]],
                                      cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8")
            for cmd in (verify, preview):
                proc = invoke(cmd)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(dest.read_bytes(), b"initial\n")
            dest.write_bytes(b"local edits\n")
            self.assertNotEqual(invoke(apply).returncode, 0)
            self.assertEqual(dest.read_bytes(), b"local edits\n")
            git_cmd("add", "EOF")
            git_cmd("commit", "-qm", "local change")
            self.assertNotEqual(invoke(apply).returncode, 0)
            self.assertEqual(dest.read_bytes(), b"local edits\n")
            base = git_cmd("rev-parse", "HEAD").strip()
            _, out, _ = preflight()
            apply = shlex.split(out["host_merge_commands"][-1])
            saved = manifest.read_bytes()
            manifest.unlink()
            self.assertNotEqual(invoke(apply).returncode, 0)
            manifest.write_bytes(saved)
            (batch / "EOF").write_bytes(b"changed\n")
            self.assertNotEqual(invoke(apply).returncode, 0)
            self.assertEqual(preflight()[0], 0)
            self.assertNotEqual(invoke(apply).returncode, 0, "old receipt must reject replacement batch and manifest")
            self.assertEqual(dest.read_bytes(), b"local edits\n")
            (batch / "EOF").write_bytes(b"ok = 1\n")
            manifest.write_bytes(saved)
            proc = invoke(apply)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(dest.read_bytes(), b"ok = 1\n")
            self.assertEqual((repo / "EOF_LIST").read_bytes(), b"ok = 2\n")

    def test_rejects_multi_var_unquoted_secrets_and_leading_hyphen_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            batch = Path(tmp) / "20261206_multi_kv_dash"
            batch.mkdir()
            key_name = "OPENAI_" + "API_KEY"
            gem_key = "GEMINI_" + "API_KEY"
            secret_val = "Zx9Yw8Vu7Ts6Rq5Po4/Nm3Lk2=="
            win_val = "Ab9Cd8Ef7Gh6Ij5Kl4Mn3Op2"
            line_text = f'export SAFE_VAR=placeholder_value {key_name}={secret_val}\nset "{gem_key}={win_val}"\n'
            (batch / "setup.sh").write_bytes(line_text.encode("utf-8"))
            (batch / "-bad_flag.txt").write_bytes(b"flag-like filename\n")
            rc, out, _ = _run_cli("preflight", "--batch-dir", str(batch))
            self.assertEqual(rc, 2)
            patterns = [v.get("pattern") for v in out["violations"]]
            self.assertIn(f"kv_secret:{key_name}", patterns)
            self.assertIn(f"kv_secret:{gem_key}", patterns)
            rules = [v["rule"] for v in out["violations"]]
            self.assertIn("PLAINTEXT_TOKEN_LEAK", rules)
            self.assertIn("UNSAFE_OR_LINKED_PATH", rules)
            self.assertNotIn(secret_val, json.dumps(out, ensure_ascii=False))
            self.assertNotIn(win_val, json.dumps(out, ensure_ascii=False))


class TestCloudHandoffGuardResumeCheck(unittest.TestCase):
    def test_resume_check_parses_task_axiom_case_and_excludes_packet_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "artifacts" / "planner").mkdir(parents=True)
            (ws / "downloads").mkdir(parents=True)
            (ws / "cases").mkdir(parents=True)
            (ws / "cases" / "clean_room_packet").mkdir(parents=True)
            (ws / "handoff_staging" / "20261203_demo").mkdir(parents=True)

            task_md = (
                "# 任务追踪\n\n"
                "## 第一阶段\n"
                "- [x] 已完成基线盘点\n"
                "- [/] 正在编写预检脚本\n"
                "- [ ] 运行最终词法核验\n"
            )
            (ws / "artifacts" / "planner" / "task.md").write_bytes(task_md.encode("utf-8"))
            (ws / "downloads" / "solver.hpp").write_bytes(b"constexpr int P = 3;\n")

            claim = "测试根命题"
            case_doc = {
                "schema_version": 3,
                "profile": "core",
                "subject": "云端技能正交归位",
                "root_claim": claim,
                "root_claim_sha256": hashlib.sha256(claim.encode("utf-8")).hexdigest(),
                "effective_claim": claim,
                "current_state": "PASSED_L1_ROOT_CONSISTENCY",
                "verification_level": "STRUCTURE_ONLY_UNVERIFIED",
                "t_assertion_level": "NOT_ASSERTED",
                "original_claim_status": "PENDING",
                "effective_claim_status": "PENDING",
                "root_conflict_stage": None,
                "first_conflict_stage": None,
                "stage_records": [
                    {"stage": "L0_WELLFORMED", "verdict": "pass", "freshness_status": "CURRENT"},
                    {"stage": "L1_ROOT_CONSISTENCY", "verdict": "pass", "freshness_status": "CURRENT"},
                ],
            }
            (ws / "cases" / "audit.json").write_bytes(json.dumps(case_doc, ensure_ascii=False).encode("utf-8"))
            # 模拟复演包 manifest.json，验证其不会被误识别为活跃公理审查单
            fake_manifest = dict(case_doc, packet_version=1)
            (ws / "cases" / "clean_room_packet" / "manifest.json").write_bytes(
                json.dumps(fake_manifest, ensure_ascii=False).encode("utf-8")
            )

            rc, out, _ = _run_cli("resume-check", "--workspace", str(ws))
            self.assertEqual(rc, 0)
            self.assertTrue(out["ok"])
            self.assertEqual(out["planner_task"]["completed_count"], 1)
            self.assertEqual(len(out["planner_task"]["in_progress_items"]), 1)
            self.assertEqual(len(out["planner_task"]["pending_items"]), 1)
            self.assertEqual(len(out["axiom_cases"]), 1)
            self.assertTrue(out["axiom_cases"][0]["root_claim_hash_valid"])
            self.assertEqual(out["axiom_cases"][0]["next_stage"], "L2_CONSTRAINT_ROLE")
            self.assertEqual(out["downloads_summary"]["file_count"], 1)
            self.assertIn("handoff_staging/20261203_demo", out["staged_handoff_batches"])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)

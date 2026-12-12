# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""公开资料、历史凭证和贡献来源的独立回归。"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "template/user-guard/skills"
sys.path[:0] = [str(SKILLS / n / "scripts") for n in ("cae-harness", "fleet-evolve")]
import release_privacy as privacy
import release_audit as audit


class PublicationTests(unittest.TestCase):
    def test_disclosures_only_in_approved_context(self):
        for name, anchor in (("README.md", "### 1. 资助致谢"),
                             ("tests/test_e2e_integration.py", "    def test_45_workspace_mode_guard_grounding_gate_and_csc_funding")):
            source = (ROOT / name).read_text(encoding="utf8")
            self.assertEqual([], privacy.scan_text(name, source))
            items = [v for v in re.findall(r"\d{12}|留金选\[\d{4}\]\d+号", source)
                     if hashlib.sha256(v.encode()).hexdigest() in privacy.CSC_DIGESTS]
            self.assertEqual(len(items), 2)
            for token in items:
                for origin in ("notes", "git/message", "docs/readme.md", token):
                    violations = privacy.scan_text(origin, token)
                    self.assertTrue(violations)
                    self.assertNotIn(token, json.dumps(violations, ensure_ascii=False))
                self.assertTrue(privacy.scan_text(name, source + "\n" + token))
                self.assertTrue(privacy.scan_text(name, source.replace(anchor, "other")))

    def test_no_values_in_diagnostics(self):
        for value in (
            "hidden" + "@" + "lab.invalid", "C:" + "/Users/" + "personal/path",
            "ghp_" + "q" * 36, "10." + "14.25.33", "13" + "8" + "7" * 8,
            "RTX " + "7890", "住址" + "：某路某号", "身份证号" + " = " + "5" * 18,
            "hostname=" + "lab-internal", "api_key=" + "q" * 35,
            "-----BEGIN " + "OPENSSH PRIVATE KEY-----", "12345678-" + "1234-" * 3 + "9" * 12,
        ):
            for location, sample in (("review.md", value), (value, "plain text")):
                found = privacy.scan_text(location, sample)
                self.assertTrue(found, value[:2])
                self.assertNotIn(value, json.dumps(found, ensure_ascii=False))
        self.assertFalse(privacy.scan_text("notes", "paper@example.com"))
        self.assertTrue(privacy.scan_text("fleet_profile.local.json", "{}"))

    def test_known_platform_identities_are_exact_and_do_not_grant_dco(self):
        for domain in ("github.com", "anthropic.com"):
            mail = "noreply" + "@" + domain
            raw = f"Bot <{mail}> 1 +0000"
            self.assertFalse(privacy.private_identity(raw.encode()))
            self.assertFalse(privacy.scan_text("identity", raw))
            self.assertTrue(privacy.scan_text("identity", "other" + mail))
            self.assertFalse(audit.dco(f"Bot <{mail}>", f"note\n\nSigned-off-by: Bot <{mail}>"))

    def test_swh_history_must_match_the_recorded_snapshot(self):
        ledger = json.loads((ROOT/".timestamps/release-evidence.json").read_bytes())
        row = ledger["versions"][47]
        record = row.pop("software_heritage")
        self.assertTrue(audit.history_errors(ledger))
        row["software_heritage"] = record
        self.assertFalse(audit.history_errors(ledger))
        future = json.loads(json.dumps(row))
        future["tag"], future["plugin_version"] = "V99.0.0", "99.0.0"
        ledger["versions"].append(future)
        ledger["through"] = future["tag"]
        self.assertFalse(audit.history_errors(ledger))
        for changes in ({"verified_files": 0}, {"checks": ["path"]}, {"source": "other"},
                        {"swhid": record["swhid"].replace("doi.org", "example.com")},
                        {"swhid": record["swhid"][:-7] + "0000000"}):
            future["software_heritage"] = {**record, **changes}
            self.assertTrue(audit.history_errors(ledger))

    def test_dco_requires_author_trailer(self):
        mail = "author" + "@users.noreply." + "github.com"
        signer = f"Author <{mail}>"
        line = "Signed-off-by: " + signer
        self.assertTrue(audit.dco(signer, "title\n\n" + line + "\n"))
        for body in ("no trailer", "title\n" + line, line + "\n\ntrailing comment",
                     "title\n\n" + line.replace("Author", "Someone"), "title\n\n" + line + " extra"):
            self.assertFalse(audit.dco(signer, body))
        self.assertFalse(audit.dco("Author <user@example.com>", "title\n\nSigned-off-by: Author <user@example.com>"))

    def test_current_assets_and_history(self):
        policy = json.loads((ROOT / "asset-licenses.json").read_bytes())
        ledger = json.loads((ROOT / ".timestamps/release-evidence.json").read_bytes())
        self.assertEqual([], audit.history_errors(ledger))
        self.assertIn("10.5281/zenodo.24293507", (ROOT/"README.md").read_text(encoding="utf-8"))
        self.assertIn("10.5281/zenodo.24293507", (ROOT/"CITATION.cff").read_text(encoding="utf-8"))
        for name in ("LICENSE", "NOTICE", "docs/research-ip-checklist.md", "install.ps1", ".timestamps/V1.0.0/freetsa-cacert.pem"):
            self.assertFalse(audit.asset_errors(policy, name, (ROOT/name).read_bytes()))
        self.assertTrue(audit.asset_errors(policy, "unknown/new.bin", b"?"))
        self.assertTrue(audit.asset_errors(policy, "LICENSE", b"bad"))
        self.assertTrue(audit.asset_errors(policy, "new.py", b"pass"))
        self.assertTrue(audit.asset_errors(policy, ".timestamps/V1.0.0/freetsa-cacert.pem", b"x"))
        for field in ("commit", "tag_object", "tree", "published_at"):
            bad = json.loads(json.dumps(ledger))
            bad["versions"][-1][field] = "invalid"
            self.assertTrue(audit.history_errors(bad))
        ledger["versions"][0]["tag_run"] = {}
        self.assertTrue(audit.history_errors(ledger))

    def test_archived_timestamp_binds_the_original_artifact(self):
        ledger = json.loads((ROOT/".timestamps/release-evidence.json").read_bytes())
        release = next(r for r in ledger["versions"] if r["tag"] == "V6.1.3")
        record = release["timestamp"]
        self.assertEqual(record["tsa"], "sectigo")
        self.assertEqual(record["archive_sha256"], release["archive"]["sha256"])
        self.assertEqual(release["archive"]["doi"], "10.5281/zenodo.25132555")
        policy = json.loads((ROOT/"asset-licenses.json").read_bytes())
        for name in ("request.tsq", "response.tsr"):
            rel = ".timestamps/" + release["tag"] + "/" + name
            data = (ROOT/rel).read_bytes()
            self.assertFalse(audit.asset_errors(policy, rel, data))
            self.assertTrue(audit.asset_errors(policy, rel, data + b"corrupt"))
            self.assertEqual(hashlib.sha256(data).hexdigest(), record[name.split(".")[0]+"_sha256"])
        self.assertTrue(audit.history_errors(ledger, {}))
        record_files = {rel: (ROOT / rel).read_bytes() for rel in policy["excluded_from_project_license"]}
        self.assertFalse(audit.history_errors(ledger, record_files))
        record_files[".timestamps/V6.1.3/request.tsq"] += b"corrupt"
        self.assertTrue(audit.history_errors(ledger, record_files))
        for field, value in (("tsa", "other"), ("issued_at", "2000-01-01T00:00:00Z"),
                             ("archive_sha256", "1"*64), ("request_sha256", "")):
            with self.subTest(field=field):
                bad = json.loads(json.dumps(ledger))
                r = next(r for r in bad["versions"] if r["tag"] == "V6.1.3")
                r["timestamp"][field] = value
                self.assertTrue(audit.history_errors(bad))

    def test_timestamps_fail_closed(self):
        import archive_tsa as tsa
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = root / "stamp"
            archive = root / "V1.2.3-43.zip"
            archive.write_bytes(b"abc")
            meta = dict(immutable=True, signatures_verified=True, tag="V1.2.3", zenodo={
                "conceptdoi": "10.5281/zenodo.24293507", "doi": "10.5281/zenodo.43",
                "record_id": 43, "sha256": "0"*64, "size": 3})
            archive.with_suffix(".json").write_text(json.dumps(meta))
            with patch.object(tsa, "_post") as api, self.assertRaises(ValueError):
                tsa.request_timestamp(archive, d)
            api.assert_not_called()
            meta["zenodo"]["sha256"] = hashlib.sha256(b"abc").hexdigest()
            archive.with_suffix(".json").write_text(json.dumps(meta))

            def openssl(operation, *args):
                if operation in ("-query", "-reply") and args[0] == "-in" and len(args) == 2:
                    return Path(args[1]).read_bytes()
                if operation == "-query":
                    if args[0] == "-in":
                        return b"Hash Algorithm: sha256\nNonce: 0xAF\n"
                    self.assertEqual(args[1], meta["zenodo"]["sha256"])
                    return b"query"
                if operation == "-verify" and args[0] == "-digest":
                    if args[1] != meta["zenodo"]["sha256"]:
                        raise ValueError
                return b"Hash Algorithm: sha256\nNonce: 0xAF\n"

            with patch.object(tsa, "_openssl", side_effect=openssl), patch.object(
                    tsa, "_post", return_value=b"reply") as api:
                self.assertTrue(tsa.request_timestamp(archive, d)["ok"])
                self.assertTrue(tsa.verify_timestamp(b"abc", d)["ok"])
                with self.assertRaises(ValueError):
                    tsa.verify_timestamp(b"other", d)
                with self.assertRaises(ValueError):
                    tsa.request_timestamp(archive, d)
                api.assert_called_once_with(b"query")
                with patch.object(tsa, "_openssl", return_value=b"Hash Algorithm: sha256"):
                    with self.assertRaises(ValueError):
                        tsa.verify_timestamp(b"abc", d)
                with patch.object(tsa, "CA", archive):
                    with self.assertRaises(ValueError):
                        tsa.verify_timestamp(b"abc", d)

    def test_staged_bytes_and_every_new_commit(self):
        import os
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mail = "author" + "@users.noreply." + "github.com"
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_AUTHOR_NAME": "Author", "GIT_COMMITTER_NAME": "Author",
                   "GIT_AUTHOR_EMAIL": mail, "GIT_COMMITTER_EMAIL": mail}

            def run(*args):
                return subprocess.check_output(["git", *args], cwd=root, env=env, stderr=subprocess.DEVNULL).decode().strip()
            run("init", "-b", "main")
            run("commit", "--allow-empty", "-m", "initial")
            base = run("rev-parse", "HEAD")
            file = root / "sample.md"
            file.write_text("someone" + "@lab." + "invalid")
            run("add", "sample.md")
            file.write_text("redacted")
            self.assertTrue(privacy.scan_file(*next(privacy.snapshot(root, ":"))))
            run("add", "sample.md")
            run("commit", "-m", "missing")
            second = run("rev-parse", "HEAD")
            run("commit", "--allow-empty", "-s", "-m", "signed off")
            tip = run("rev-parse", "HEAD")
            self.assertFalse(audit.audit_range(root, second, tip, require_dco=True))
            self.assertEqual([r["category"] for r in audit.audit_range(root, base, tip, require_dco=True)],
                             ["missing_author_signoff"])
            self.assertFalse(audit.audit_range(root, base, tip, require_dco=False))
            file.write_text("private" + "@lab." + "invalid")
            run("commit", "-a", "-s", "-m", "intermediate")
            run("rm", "sample.md")
            run("commit", "-s", "-m", "remove")
            file.write_text("other")
            run("add", "sample.md")
            run("commit", "-s", "-m", "replace")
            issues = audit.audit_range(root, tip, run("rev-parse", "HEAD"), require_dco=True)
            self.assertIn("email", [r["category"] for r in issues])

    def test_local_identity_and_metadata_reports_are_private(self):
        import os
        from unittest.mock import patch
        from contextlib import redirect_stdout
        if __package__:
            from ._fixture_environment import patch_environ
        else:
            from _fixture_environment import patch_environ
        import io
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            def run(*args):
                return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL).decode().strip()
            anonymous = "author" + "@users.noreply." + "github.com"
            env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_AUTHOR_NAME": "Author", "GIT_COMMITTER_NAME": "Author",
                   "GIT_AUTHOR_EMAIL": anonymous, "GIT_COMMITTER_EMAIL": anonymous}
            with patch_environ(env):
                run("init", "-b", "main")
                run("config", "user.name", "Author")
                run("config", "user.email", anonymous)
                run("commit", "--allow-empty", "-m", "first")
                base = run("rev-parse", "HEAD")
                private = "unlisted" + "@" + "local"
                with patch_environ({"GIT_AUTHOR_EMAIL": private}), patch.object(
                        audit, "audit_files", return_value=[]):
                    stdout = io.StringIO()
                    with redirect_stdout(stdout):
                        self.assertEqual(1, audit.main(["--repo", str(root)]))
                    self.assertNotIn(private, stdout.getvalue())
                    self.assertIn("email", stdout.getvalue())
                    run("commit", "--allow-empty", "-m", "second")
                head = run("rev-parse", "HEAD")
                findings = audit.audit_range(root, base, head, require_dco=False)
                self.assertIn("email", [r["category"] for r in findings])
                self.assertNotIn(private, json.dumps(findings))
                self.assertNotIn(head[:7], json.dumps(findings))

    def test_existing_assets_match_manifest(self):
        import runpy
        fleet = runpy.run_path(str(SKILLS/"fleet-evolve/scripts/fleet_state.py"))
        files = {name: (ROOT/name).read_bytes() for name in fleet["_collect_core_manifest_paths"](ROOT)}
        # 官方许可文本在 Git 中使用 LF。
        files["LICENSE"] = files["LICENSE"].replace(b"\r\n", b"\n")
        self.assertEqual([], audit.audit_files(files))
        files["assets/new.md"] = b"new"
        self.assertIn("inventory_mismatch", [r["category"] for r in audit.audit_files(files)])

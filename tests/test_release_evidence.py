# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""从真实命令入口验证模拟的 GitHub、Zenodo 与可信时间戳证据。"""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from unittest.mock import Mock, patch

if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "template/user-guard/skills/fleet-evolve/scripts"))
import release_evidence as evidence


class EvidenceTests(unittest.TestCase):
    tag = "V1.2.3"
    obj, commit, tree = "1"*40, "2"*40, "3"*40
    record = "1234"

    def package(self, files, comment=b""):
        output = io.BytesIO()
        root = evidence.PROJECT.replace("/", "-") + "-" + self.obj[:7] + "/"
        with zipfile.ZipFile(output, "w") as archive:
            archive.comment = comment
            archive.writestr(root, b"")
            for name, data in files:
                archive.writestr(root + name, data)
        return output.getvalue()

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.dest = self.tmp / "evidence"
        self.blobs = {".gitattributes": b"*.ps1 text eol=crlf\n", "install.ps1": b"one\ntwo\n",
                      "docs/input.md": b"plain text"}
        self.files = {**self.blobs, "install.ps1": b"one\r\ntwo\r\n"}
        self.data = self.package(self.files.items())
        key = evidence.PROJECT + "-" + self.tag + ".zip"
        record = evidence.ZENODO + self.record
        self.download = record + "/files/" + key + "/content"
        self.file = dict(key=key, links={"self": self.download}, size=len(self.data),
                         checksum="sha256:" + evidence._sha(self.data))
        self.doc = dict(id=int(self.record), metadata={"version": self.tag}, files=[self.file],
                        doi="10.5281/zenodo." + self.record, conceptdoi=evidence.CONCEPT)
        self.release = dict(tag_name=self.tag, target_commitish=self.commit, id=42, immutable=True,
                            draft=False, prerelease=False, published_at="2026-01-02T00:00:00Z",
                            name="Release", body="Notes")
        self.signed = dict(sha=self.obj, tag=self.tag, verification={"verified": True},
                           object={"type": "commit", "sha": self.commit})
        self.revision = dict(sha=self.commit, commit={"tree": {"sha": self.tree}, "verification": {"verified": True}})
        gh = evidence.GITHUB
        self.documents = {
            gh + "/git/ref/tags/" + self.tag: dict(ref="refs/tags/" + self.tag, object={"type": "tag", "sha": self.obj}),
            gh + "/git/tags/" + self.obj: self.signed,
            gh + "/commits/" + self.commit: self.revision,
            gh + "/releases/tags/" + self.tag: self.release,
            record: self.doc,
        }
        self.runs = {}
        for rid, branch in enumerate(("main", self.tag), 1):
            run = dict(run_id=rid, workflow_id=4, run_attempt=1, head_branch=branch,
                       path=".github/workflows/ci.yml")
            jobs = [dict(id=rid*100+i, name=name, run_id=rid, run_attempt=1, head_sha=self.commit,
                         status="completed", conclusion="success", completed_at="2026-01-01T23:55:00Z")
                    for i, name in enumerate(evidence.gate.DEFAULT_REQUIRED_MATRIX_JOBS)]
            self.runs[branch] = (run, jobs)
        self.enterContext(patch.object(evidence, "_document", side_effect=self.documents.__getitem__))
        self.enterContext(patch.object(evidence, "_read", return_value=self.data))
        self.enterContext(patch.object(evidence, "snapshot", return_value=self.blobs.items()))
        self.enterContext(patch.object(evidence, "git", return_value=f"{self.obj}\n{self.commit}\n{self.tree}\n".encode()))
        self.enterContext(patch.object(evidence, "scan_metadata", return_value=[]))
        self.signatures = self.enterContext(patch.object(evidence.gate, "verify_release_signatures", return_value=[]))
        self.enterContext(patch.object(evidence.gate, "fetch_workflow_jobs",
                                       side_effect=lambda o, r, sha, ref, wf: self.runs[ref]))
        self.tsa = Mock()
        self.enterContext(patch.dict(sys.modules, archive_tsa=self.tsa))

    def cli(self, *extra, collect=False, expected=0):
        args = ["collect", "--output", str(self.dest)] if collect else ["verify"]
        args += ["--repo", str(self.repo), "--tag", self.tag, "--record", self.record, *extra]
        out = io.StringIO()
        with redirect_stdout(out):
            code = evidence.main(args)
        self.assertEqual(expected, code, out.getvalue()[:100])
        self.assertNotIn(str(self.tmp), out.getvalue())
        report = json.loads(out.getvalue())
        self.assertIs(report["ok"], not expected)
        return report

    def test_independent_verification_and_idempotent_collection(self):
        result = self.cli()
        self.assertEqual(result["storage"], "read_only")
        self.assertEqual(result["timestamp"]["status"], "not_checked")
        self.assertFalse(self.dest.exists())
        self.signatures.assert_called_once_with(self.repo, self.commit, self.tag, self.obj)
        self.assertEqual(result["archive"]["files"], len(self.blobs))
        delta, = result["archive"]["crlf"]
        self.assertNotEqual(delta["git_sha256"], delta["zip_sha256"])
        self.assertEqual(self.cli(collect=True)["storage"], "saved")
        before = {p: p.read_bytes() for p in self.dest.iterdir()}
        self.assertEqual(len(before), 2)
        self.assertEqual(self.cli(collect=True)["storage"], "unchanged")
        self.assertEqual(before, {p: p.read_bytes() for p in self.dest.iterdir()})
        self.release["body"] = "Replaced"
        self.assertEqual(self.cli(collect=True, expected=1)["category"], "evidence_conflict")
        self.assertEqual(before, {p: p.read_bytes() for p in self.dest.iterdir()})

    def test_swh_is_separate_evidence_and_can_arrive_later(self):
        base = self.cli(collect=True)
        self.assertEqual(base["software_heritage"], {"status": "pending"})
        old = {p: p.read_bytes() for p in self.dest.iterdir()}
        self.assertEqual(self.cli("--require-swh", expected=3)["category"], "swh_pending")
        self.doc["swh"] = {"swhid": "swh:1:dir:" + "3"*40}
        verified = dict(status="verified", swhid=self.doc["swh"]["swhid"], source="zenodo",
                        compared_to="archive", verified_files=len(self.blobs),
                        checks=["path", "size", "sha1_git", "sha256"])
        with patch("software_heritage.verify_deposit", return_value=verified) as check:
            report = self.cli("--require-swh", collect=True)
            check.assert_called_once_with(verified["swhid"], self.data, conceptdoi=evidence.CONCEPT,
                                          tag_object=self.obj)
            self.assertEqual(report["software_heritage"], verified)
            self.assertEqual(report["storage"], "saved")
            self.assertEqual(self.cli(collect=True)["storage"], "unchanged")
            receipt = self.dest / "V1.2.3-1234.swh.json"
            saved = json.loads(receipt.read_bytes())
            self.assertEqual(saved["archive_sha256"], evidence._sha(self.data))
            self.assertEqual(saved["swhid"], verified["swhid"])
            self.assertEqual(old, {p: p.read_bytes() for p in old})
            receipt.write_bytes(b"changed")
            self.assertEqual(self.cli(collect=True, expected=1)["category"], "evidence_conflict")
            self.assertEqual(receipt.read_bytes(), b"changed")

    def test_swh_outage_is_explicit_and_mismatch_blocks_writes(self):
        self.doc["swh"] = {"swhid": "swh:1:dir:" + "3"*40}
        with patch("software_heritage.verify_deposit", return_value={"status": "unavailable"}) as check:
            self.assertEqual(self.cli()["software_heritage"], {"status": "unavailable"})
            self.assertEqual(self.cli("--require-swh", collect=True, expected=3)["category"], "swh_unavailable")
            check.return_value = {"status": "unavailable", "retry_after_seconds": 240}
            limited = self.cli("--require-swh", collect=True, expected=3)
            self.assertEqual(limited["software_heritage"], check.return_value)
            check.return_value = {"status": "mismatch"}
            self.assertEqual(self.cli(collect=True, expected=1)["category"], "swh_mismatch")
        for bad in ([], "invalid", {"swhid": 1}):
            self.doc["swh"] = bad
            self.assertEqual(self.cli(collect=True, expected=1)["category"], "swh_mismatch")
        self.assertFalse(self.dest.exists())

    def test_bad_tag_release_signature_or_ci_cannot_create_files(self):
        run, jobs = self.runs[self.tag]
        for target, changes in (
            (self.signed, {"tag": "V4.0.0"}), (self.signed["verification"], {"verified": False}),
            (self.revision["commit"]["tree"], {"sha": "0"*40}), (self.release, {"immutable": False}),
            (self.release, {"target_commitish": "main"}), (run, {"head_branch": "main"}),
            (run, {"run_id": 1}), (jobs[0], {"head_sha": "0"*40}), (jobs[0], {"conclusion": "failure"}),
            (jobs[0], {"completed_at": "2026-01-02T00:01:00Z"}),
            (jobs[0], {"run_attempt": 3}), (jobs[0], {"id": 100}), (jobs[0], {"name": jobs[1]["name"]}),
        ):
            with self.subTest(changes=changes), patch.dict(target, changes):
                self.cli(collect=True, expected=1)
        self.signatures.return_value = [{"category": "untrusted"}]
        self.cli(collect=True, expected=1)
        self.assertFalse(self.dest.exists())

    def test_missing_record_is_pending_and_not_a_successful_archive(self):
        missing = urllib.error.HTTPError("https://example.com", 404, "Missing", {}, None)
        with patch.object(evidence, "_document", side_effect=missing):
            self.assertEqual(self.cli(collect=True, expected=3)["category"], "record_unavailable")
        self.assertFalse(self.dest.exists())
        for target, changes in (
            (self.doc, {"id": 1235}), (self.doc, {"metadata": {"version": "V9.9.9"}}),
            (self.doc, {"doi": evidence.CONCEPT}), (self.doc, {"conceptdoi": self.doc["doi"]}),
            (self.doc, {"files": [self.file, self.file]}), (self.file, {"size": 1}),
            (self.file, {"links": {"self": "https://example.com"}}), (self.file, {"checksum": "md5:0"}),
        ):
            with self.subTest(key=next(iter(changes))), patch.dict(target, changes):
                self.cli(collect=True, expected=1)
        self.assertFalse(self.dest.exists())

    def test_archive_must_match_each_byte_and_path(self):
        for change in (
            {"install.ps1": b"one\r\ntwo\n"}, {"docs/input.md": b"changed"}, {"../unsafe": b""},
            {"docs/INPUT.md": b"copy"}, {"extra.md": b""},
        ):
            with self.subTest(key=next(iter(change))), self.assertRaises(evidence.EvidenceError):
                evidence._archive(self.package({**self.files, **change}.items()), self.obj, self.blobs)
        for items in ([("install.ps1", b"one\r\ntwo\r\n")], [], [("README.md", b"x")]):
            with self.assertRaises(evidence.EvidenceError):
                evidence._archive(self.package(items), self.obj, self.blobs)
        with self.assertRaises(evidence.EvidenceError):
            evidence._archive(self.data, "a"*40, self.blobs)
        with self.assertRaises(evidence.EvidenceError):
            evidence._archive(self.data.replace(b"docs/input", b"docs\\input"), self.obj, self.blobs)
        raw = {**self.blobs, ".gitattributes": b""}
        with self.assertRaises(evidence.EvidenceError):
            evidence._archive(self.package({**raw, **{"install.ps1": self.files["install.ps1"]}}.items()), self.obj, raw)
        attrs = self.blobs[".gitattributes"] + b"install.ps1 -text\n"
        self.assertFalse(evidence._allows_crlf("install.ps1", {".gitattributes": attrs}))

    def test_timestamp_mismatch_and_failure_do_not_save_false_receipts(self):
        args = ["--timestamp-dir", str(self.tmp)]
        verify = self.tsa.verify_timestamp
        verify.side_effect = ValueError("unsafe detail")
        self.assertEqual(self.cli(*args, collect=True, expected=1)["category"], "timestamp_failed")
        verify.side_effect = None
        verify.return_value = dict(ok=True, status="verified", sha256="a"*64)
        self.cli(*args, collect=True, expected=1)
        self.assertFalse(self.dest.exists())
        verify.return_value = dict(ok=True, status="verified", sha256=evidence._sha(self.data),
                                   response_sha256="b"*64)
        self.assertEqual(self.cli(*args, collect=True)["timestamp"]["status"], "verified")
        verify.assert_called_with(self.data, self.tmp)
        self.assertEqual(len(list(self.dest.iterdir())), 3)
        verify.return_value["response_sha256"] = "c"*64
        self.assertEqual(self.cli(*args, collect=True, expected=1)["category"], "evidence_conflict")

    def test_select_tsa_explicitly_and_keep_receipts_separate(self):
        self.cli("--tsa", "sectigo", expected=2)
        self.cli("--tsa", "other", "--timestamp-dir", str(self.tmp), expected=2)
        evidence._document.assert_not_called()
        args = ["--timestamp-dir", str(self.tmp)]
        verify = self.tsa.verify_timestamp
        original = dict(ok=True, status="verified", sha256=evidence._sha(self.data),
                        ca_sha256="a"*64, request_sha256="b"*64, response_sha256="c"*64)
        verify.return_value = dict(original)
        self.cli(*args, collect=True)
        first, = self.dest.glob("*.timestamp.json")
        initial = first.read_bytes()
        both = [*args, "--tsa", "sectigo"]
        self.assertEqual(self.cli(*both, collect=True, expected=1)["category"], "timestamp_failed")
        verify.return_value = dict(original, tsa="sectigo", signer_sha256="d"*64)
        result = self.cli(*both, collect=True)
        verify.assert_called_with(self.data, self.tmp, tsa="sectigo")
        self.assertEqual(result["timestamp"]["tsa"], "sectigo")
        self.assertEqual(result["timestamp"]["signer_sha256"], "d"*64)
        self.assertEqual(self.cli(*both, collect=True)["storage"], "unchanged")
        self.assertEqual(len(list(self.dest.glob("*.timestamp.json"))), 2)
        self.assertTrue((self.dest/"V1.2.3-1234.sectigo.timestamp.json").is_file())
        self.assertEqual(first.read_bytes(), initial)
        verify.return_value["tsa"] = "freetsa"
        self.cli(*both, expected=1)
        verify.return_value = dict(original, tsa="sectigo", signer_sha256="invalid")
        self.cli(*both, expected=1)

    def test_zip_extra_fields_must_not_leak_an_address(self):
        import struct
        root = evidence.PROJECT.replace("/", "-") + "-" + self.obj[:7] + "/"
        raw = ("hidden" + "@" + "private.invalid").encode()
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as source:
            row = zipfile.ZipInfo(root + "manual.md")
            row.extra = struct.pack("<HH", 0x5555, len(raw)) + raw
            source.writestr(row, b"public")
        with self.assertRaisesRegex(evidence.EvidenceError, "privacy_check_failed"):
            evidence._archive(out.getvalue(), self.obj, {"manual.md": b"public"})

    def test_privacy_checks_notes_and_zip_without_disclosing_findings(self):
        sensitive = "hidden" + "@" + "private.invalid"
        for field in ("name", "body"):
            with patch.dict(self.release, {field: sensitive}):
                result = self.cli(expected=1)
                self.assertEqual(result, dict(ok=False, category="privacy_check_failed"))
        for name, raw in (("note.md", sensitive.encode()), (sensitive, b"file")):
            with self.assertRaisesRegex(evidence.EvidenceError, "privacy_check_failed"):
                evidence._archive(self.package([(name, raw)]), self.obj, {name: raw})
        with self.assertRaisesRegex(evidence.EvidenceError, "privacy_check_failed"):
            evidence._archive(self.package(self.files.items(), sensitive.encode()), self.obj, self.blobs)

    def test_malformed_or_private_identifiers_are_not_sent(self):
        self.cli("--record", "invalid", expected=2)
        self.cli("--record", "13" + "8"*9, expected=1)
        self.cli("--tag", "V1.2.3\nextra", expected=2)
        evidence._document.assert_not_called()

    def test_respects_repository_boundary_and_refuses_hardlink(self):
        self.dest = self.repo / "new"
        self.assertEqual(self.cli(collect=True, expected=1)["category"], "output_inside_repository")
        self.assertFalse(self.dest.exists())
        self.dest = self.tmp / "external"
        self.cli(collect=True)
        source, = self.dest.glob("*.json")
        os.link(source, self.tmp / "other")
        self.assertEqual(self.cli(collect=True, expected=1)["category"], "evidence_conflict")


class DownloadPolicyTests(unittest.TestCase):
    def test_github_token_only_for_canonical_api_without_redirects(self):
        opener = Mock()
        opener.open.side_effect = [io.BytesIO(b"ok"), io.BytesIO(b"zip")]
        with patch_environ({"GH_TOKEN": "fake"}), patch.object(
                evidence.urllib.request, "build_opener", return_value=opener) as builder:
            evidence._read(evidence.GITHUB + "/releases")
            evidence._read(evidence.ZENODO + "1234")
            with self.assertRaises(evidence.EvidenceError):
                evidence._read("https://example.com/unexpected")
        self.assertIsInstance(builder.call_args.args[0], evidence._NoRedirect)
        requests = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual(requests[0].get_header("Authorization"), "Bearer fake")
        self.assertIsNone(requests[1].get_header("Authorization"))
        self.assertIsNone(evidence._NoRedirect().redirect_request(None))

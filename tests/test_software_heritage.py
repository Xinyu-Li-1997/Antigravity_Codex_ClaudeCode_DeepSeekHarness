# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""在离线环境核对 Zenodo 软件存档、目录对象和失败状态。"""
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest
import urllib.error
import zipfile
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "template/user-guard/skills/fleet-evolve/scripts"))
import software_heritage as swh


def oid(kind, data):
    return hashlib.sha1(kind + b" " + str(len(data)).encode() + b"\0" + data).hexdigest()


def directory(entries):
    return oid(b"tree", b"".join(mode + b" " + name + b"\0" + bytes.fromhex(target)
                               for mode, name, target in entries))


class Response(io.BytesIO):
    def __init__(self, url, payload, mime="application/json"):
        super().__init__(payload)
        self.headers = Mock()
        self.headers.get_content_type.return_value = mime
        self.geturl = lambda: url


class DepositTests(unittest.TestCase):
    tag = "a" * 40
    folder = "example-project-aaaaaaa"
    doi = "10.5281/zenodo.24321000"
    snap = "b" * 40
    rel = "c" * 40
    base = "https://archive.softwareheritage.org/api/1/"

    def package(self, mapping):
        file = io.BytesIO()
        with zipfile.ZipFile(file, "w") as z:
            for name, payload in mapping.items():
                z.writestr(self.folder + "/" + name, payload)
        return file.getvalue()

    def setUp(self):
        raw = b"source\r\n"
        self.zip = self.package({"x/c": raw, "x.txt": b""})
        blob, empty = oid(b"blob", raw), oid(b"blob", b"")
        self.child = directory([(b"100644", b"c", blob)])
        self.tree = directory([(b"100644", b"x.txt", empty), (b"40000", b"x", self.child)])
        self.root = directory([(b"40000", self.folder.encode(), self.tree)])
        self.id = (f"swh:1:dir:{self.root};origin=https://doi.org/{self.doi};"
                   f"visit=swh:1:snp:{self.snap};anchor=swh:1:rel:{self.rel};path={self.folder}")
        self.file = dict(type="file", name="c", target=blob, perms=0o100644, length=len(raw),
                         checksums=dict(sha1_git=blob, sha256=hashlib.sha256(raw).hexdigest()))
        self.entries = [dict(type="dir", name="x", target=self.child, perms=0o40000),
                        dict(type="file", name="x.txt", target=empty, perms=0o100644, length=0,
                             checksums=dict(sha1_git=empty, sha256=hashlib.sha256(b"").hexdigest()))]
        self.release = dict(id=self.rel, target_type="directory", target=self.root)
        self.snapshot = dict(id=self.snap, branches={
            "HEAD": dict(target_type="alias", target="deposit/1"),
            "deposit/1": dict(target_type="release", target=self.rel)})
        self.docs = {
            f"snapshot/{self.snap}/": self.snapshot,
            f"release/{self.rel}/": self.release,
            f"directory/{self.root}/": [dict(name=self.folder, type="dir", target=self.tree, perms=0o40000)],
            f"directory/{self.tree}/": self.entries,
            f"directory/{self.child}/": [self.file],
        }
        self.opener = Mock()
        self.opener.open.side_effect = self.read
        self.builder = self.enterContext(patch.object(swh.urllib.request, "build_opener", return_value=self.opener))

    def read(self, request, timeout):
        self.assertTrue(request.full_url.startswith(self.base))
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertFalse(any(k.lower() in {"authorization", "cookie", "proxy-authorization"}
                             for k, v in request.header_items()))
        self.assertGreater(timeout, 0)
        payload = self.docs[request.full_url[len(self.base):]]
        return Response(request.full_url, json.dumps(payload).encode())

    def verify(self, **options):
        return swh.verify_deposit(options.get("swhid", self.id), options.get("data", self.zip),
                                  conceptdoi=options.get("conceptdoi", self.doi),
                                  tag_object=options.get("tag", self.tag))

    def test_verification_visits_real_objects_and_uses_no_credentials(self):
        self.file["target_url"] = "https://untrusted.invalid/ignored"
        self.assertEqual(self.verify(), dict(status="verified", swhid=self.id, source="zenodo",
                                             compared_to="archive", verified_files=2,
                                             checks=["path", "size", "sha1_git", "sha256"]))
        got = [call.args[0].full_url[len(self.base):] for call in self.opener.open.call_args_list]
        self.assertCountEqual(got, self.docs)
        self.assertIsNone(swh._NoRedirect().redirect_request(None))

    def test_missing_or_foreign_metadata_makes_no_request(self):
        for value in (None, ""):
            self.assertEqual(self.verify(swhid=value), {"status": "pending"})
        for bad in (False, {}, self.id.replace(self.doi, "10.5281/zenodo.1234"),
                    self.id.replace("doi.org", "example.org"), self.id.replace(self.snap, "badpath"),
                    self.id + "\n", self.id + ";path=more", self.id.replace("path=", "path=../"),
                    self.id.replace(self.root, "0"*40), self.id.replace("swh:1:dir", "swh:1:rev")):
            self.assertEqual(self.verify(swhid=bad), {"status": "mismatch"})
        for args in (dict(conceptdoi=None), dict(tag="9"*40), dict(data=b"not a zip"),
                     dict(data=self.package({"../x": b"x"})), dict(data=self.package({"x/c": b"changed"}))):
            self.assertEqual(self.verify(**args), {"status": "mismatch"})
        self.opener.open.assert_not_called()

    def test_unrelated_snapshots_and_malformed_directories(self):
        for obj, changes in (
            (self.snapshot, {"id": self.rel}), (self.snapshot, {"branches": {}}),
            (self.snapshot["branches"]["deposit/1"], {"target_type": "revision"}),
            (self.snapshot["branches"]["deposit/1"], {"target": self.snap}),
            (self.release, {"id": self.snap}), (self.release, {"target_type": "revision"}),
            (self.release, {"target": self.tree}), (self.entries[0], {"type": "file"}),
            (self.entries[0], {"target": self.root}), (self.file, {"name": "other"}),
            (self.file, {"type": "rev"}), (self.file, {"length": len(b"source\n")}),
            (self.file, {"length": True}), (self.file, {"target": self.rel}),
            (self.file, {"perms": 0o120000}), (self.file, {"checksums": {}}),
            (self.file["checksums"], {"sha1_git": self.rel}),
            (self.file["checksums"], {"sha256": "0"*64}),
        ):
            with self.subTest(changes=changes), patch.dict(obj, changes):
                self.assertEqual(self.verify(), {"status": "mismatch"})
        for rows in (self.entries[1:], self.entries * 2, [], {}):
            with patch.dict(self.docs, {f"directory/{self.tree}/": rows}):
                self.assertEqual(self.verify(), {"status": "mismatch"})

    def test_throttled_read_exposes_only_a_numeric_wait_and_does_not_retry(self):
        for value in ("240", "private", "3.5", "-1", "1"*20):
            self.opener.open.reset_mock()
            self.opener.open.side_effect = urllib.error.HTTPError(
                "secret", 429, "private", {"Retry-After": value}, None)
            expected = {"status": "unavailable"}
            if value == "240":
                expected["retry_after_seconds"] = 240
            self.assertEqual(self.verify(), expected)
            self.opener.open.assert_called_once()

    def test_transport_limits_fail_closed_without_raw_error_details(self):
        for code, status in ((404, "pending"), (301, "unavailable"), (403, "unavailable"),
                             (429, "unavailable"), (503, "unavailable")):
            self.opener.open.side_effect = urllib.error.HTTPError("hidden", code, "private", {}, None)
            self.assertEqual(self.verify(), {"status": status})
        self.opener.open.side_effect = TimeoutError("non-public endpoint")
        self.assertEqual(self.verify(), {"status": "unavailable"})
        self.opener.open.side_effect = lambda req, timeout: Response(req.full_url, b"login", "text/html")
        self.assertEqual(self.verify(), {"status": "unavailable"})
        self.opener.open.side_effect = lambda req, timeout: Response("https://example.com/", b"{}")
        self.assertEqual(self.verify(), {"status": "unavailable"})
        self.opener.open.side_effect = lambda req, timeout: Response(req.full_url, b'{"id":0,"id":1}')
        self.assertEqual(self.verify(), {"status": "mismatch"})
        self.opener.open.side_effect = self.read
        with patch.object(swh, "_MAX_DIRECTORIES", 1):
            self.assertEqual(self.verify(), {"status": "mismatch"})
        with patch.object(swh, "_MAX_JSON", 2):
            self.assertEqual(self.verify(), {"status": "mismatch"})
        with patch.object(swh, "_NETWORK_BUDGET", 2):
            self.assertEqual(self.verify(), {"status": "mismatch"})
        with patch.object(swh, "_DEADLINE", 0):
            self.assertEqual(self.verify(), {"status": "unavailable"})

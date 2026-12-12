# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""时间戳机构的显式选择、信任根、实际签名者与请求绑定。"""

import contextlib
import hashlib
import io
import json
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "template/user-guard/skills/fleet-evolve/scripts"))
import archive_tsa as tsa


def pem(der):
    return ssl.DER_cert_to_PEM_cert(der).encode("ascii")


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.archive = self.root / "V1.2.3-43.zip"
        self.data = b"sample release"
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.archive.write_bytes(self.data)
        record = dict(immutable=True, signatures_verified=True, tag="V1.2.3", zenodo={
            "conceptdoi": "10.5281/zenodo.24293507", "record_id": 43,
            "doi": "10.5281/zenodo.43", "sha256": self.digest, "size": len(self.data)})
        self.archive.with_suffix(".json").write_text(json.dumps(record))
        self.dir = self.root / "stamp"
        self.ca = b"fixture root"
        self.leaf = b"fixture authorized leaf"
        self.signers = pem(self.leaf)
        self.query = self.reply = b"Hash Algorithm: sha256\nNonce: 0xAD\n"
        self.checked = []
        self.enterContext(patch.object(tsa, "SECTIGO_CA_DIGEST", hashlib.sha256(self.ca).hexdigest()))
        self.enterContext(patch.object(tsa, "SECTIGO_SIGNER_DIGEST", hashlib.sha256(self.leaf).hexdigest()))
        self.store = self.enterContext(patch.object(ssl, "create_default_context"))
        self.store.return_value.get_ca_certs.return_value = [b"other", self.ca]
        self.enterContext(patch.object(tsa, "_openssl", side_effect=self.openssl))
        self.cms = self.enterContext(patch.object(tsa.subprocess, "run", side_effect=self.verify_cms))
        self.api = self.enterContext(patch.object(tsa.urllib.request, "build_opener"))
        self.response = self.api.return_value.open.return_value.__enter__.return_value
        self.response.headers.get_content_type.return_value = "application/timestamp-reply"
        self.response.read.return_value = b"reply"

    def openssl(self, op, *args):
        if op == "-query":
            if args[0] == "-in":
                return self.query if "-text" in args else b"query"
            self.assertEqual(args, ("-digest", self.digest, "-sha256", "-cert"))
            return b"query"
        if op == "-reply":
            if "-token_out" in args:
                return b"timestamp CMS"
            return self.reply if "-text" in args else b"reply"
        self.assertEqual(op, "-verify")
        self.checked.append(args[0])
        if args[0] == "-queryfile":
            self.assertEqual(Path(args[1]).read_bytes(), b"query")
        elif args[0] == "-digest" and args[1] != self.digest:
            raise ValueError

    def verify_cms(self, cmd, **kwargs):
        self.assertEqual(cmd[:3], ["openssl", "cms", "-verify"])
        self.assertEqual(kwargs["input"], b"timestamp CMS")
        self.assertIn("-no-CApath", cmd)
        self.assertIn("-no-CAstore", cmd)
        self.assertEqual(cmd[cmd.index("-purpose") + 1], "timestampsign")
        self.assertFalse(set(cmd) & {"-noverify", "-no_check_time", "-nosigs", "-no_content_verify"})
        self.assertEqual(Path(cmd[cmd.index("-CAfile") + 1]).read_bytes(), pem(self.ca))
        Path(cmd[cmd.index("-signer") + 1]).write_bytes(self.signers)
        return subprocess.CompletedProcess(cmd, 0)

    def request(self):
        return tsa.request_timestamp(self.archive, self.dir, tsa="sectigo")

    def verify(self):
        return tsa.verify_timestamp(self.data, self.dir, tsa="sectigo")

    def test_explicit_choice_pins_both_certificates(self):
        report = self.request()
        self.assertEqual(report["tsa"], "sectigo")
        self.assertEqual(report["ca_sha256"], hashlib.sha256(self.ca).hexdigest())
        self.assertEqual(report["signer_sha256"], hashlib.sha256(self.leaf).hexdigest())
        request = self.api.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://timestamp.sectigo.com/rfc3161")
        self.assertEqual(request.data, b"query")
        self.assertEqual(self.checked, ["-queryfile", "-digest"])
        self.store.reset_mock()
        self.assertEqual((self.dir / tsa.SECTIGO_CA_NAME).read_bytes(), pem(self.ca))
        self.assertEqual(self.verify(), report)
        self.store.assert_not_called()
        (self.dir / tsa.SECTIGO_CA_NAME).unlink()
        self.assertEqual(self.verify(), report)
        self.store.assert_called_once()
        self.api.return_value.open.assert_called_once()

    def test_invalid_supplied_anchor_never_uses_system_fallback(self):
        self.request()
        self.store.reset_mock()
        for raw in (b"", pem(b"wrong"), pem(self.ca) + pem(b"other"), b"prefix" + pem(self.ca)):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                (self.dir / tsa.SECTIGO_CA_NAME).write_bytes(raw)
                self.verify()
        self.store.assert_not_called()

    def test_linked_or_missing_anchor_does_not_bypass_pin(self):
        self.request()
        path = self.dir / tsa.SECTIGO_CA_NAME
        (self.root / "alias").hardlink_to(path)
        self.store.reset_mock()
        with self.assertRaises(ValueError):
            self.verify()
        self.store.assert_not_called()
        path.unlink()
        self.store.return_value.get_ca_certs.return_value = [b"unexpected"]
        with self.assertRaises(ValueError):
            self.verify()

    def test_signer_is_authenticated_from_verified_cms(self):
        self.request()
        for content in (pem(b"other"), pem(self.leaf) + pem(b"other"), b""):
            self.signers = content
            with self.subTest(size=len(content)), self.assertRaises(ValueError):
                self.verify()
        self.signers = pem(self.leaf)
        self.cms.side_effect = None
        self.cms.return_value = subprocess.CompletedProcess([], 4)
        with self.assertRaises(ValueError):
            self.verify()

    def test_trailing_bytes_are_not_part_of_the_signed_timestamp(self):
        self.request()
        for name in ("request.tsq", "response.tsr"):
            path = self.dir / name
            original = path.read_bytes()
            path.write_bytes(original + b"\0")
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.verify()
            path.write_bytes(original)

    def test_query_and_reply_each_require_unique_sha256_and_matching_nonce(self):
        self.request()
        good = self.query
        for field in ("query", "reply"):
            for bad in (b"Nonce: 0xAD", b"Hash Algorithm: sha256", good.replace(b"sha256", b"sha1"),
                        good.replace(b"0xAD", b"unspecified"), good.replace(b"0xAD", b"0x00"),
                        good + b"Nonce: 0xAD", good + b"Hash Algorithm: sha256"):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    setattr(self, field, bad)
                    self.verify()
                setattr(self, field, good)
        with self.assertRaises(ValueError):
            tsa.verify_timestamp(b"altered", self.dir, tsa="sectigo")

    def test_explicit_failure_and_unknown_service_never_fall_back(self):
        for name in ("custom", "SECTIGO", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                tsa.request_timestamp(self.archive, self.dir, tsa=name)
        self.api.assert_not_called()
        self.response.headers.get_content_type.return_value = "text/html"
        with self.assertRaises(ValueError):
            self.request()
        self.api.return_value.open.assert_called_once()
        self.assertFalse(self.dir.exists())

    def test_default_is_freetsa_and_cli_accepts_approved_choice(self):
        tsa.request_timestamp(self.archive, self.dir)
        self.assertEqual(self.api.return_value.open.call_args.args[0].full_url, "https://freetsa.org/tsr")
        self.store.assert_not_called()
        self.cms.assert_not_called()
        path = self.root / "sectigo"
        for command in ("request", "verify"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = tsa.main([command, "--archive", str(self.archive), "--timestamp-dir", str(path),
                                   "--tsa", "sectigo"])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(out.getvalue())["tsa"], "sectigo")

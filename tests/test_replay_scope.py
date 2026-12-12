# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""用合成外端进程核对独立复演的只读请求、双目录快照和证据边界。"""

from argparse import Namespace
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "template/user-guard/skills/cae-harness/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import packet_review as review
finally:
    sys.path.pop(0)


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


class ReplayScopeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.packet, self.ledger = root / "packet", root / "ledger"
        (self.packet / "blobs").mkdir(parents=True)
        data = b"synthetic input\r\n"
        block = hashlib.sha256(data).hexdigest()
        (self.packet / "blobs" / block).write_bytes(data)
        manifest = {"packet_version": 1, "covered_stages": ["first"],
                    "artifacts": [{"blob_sha256": block}]}
        self.sha = digest(manifest)
        raw = json.dumps({**manifest, "packet_sha256": self.sha}, indent=2).encode("utf-8")
        (self.packet / "manifest.json").write_bytes(raw)
        self.expected = {"manifest.json": hashlib.sha256(raw).hexdigest(),
                         "blobs": None, "blobs/" + block: block}
        self.enterContext(patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0"}))
        self.enterContext(patch.object(review.peer_agent, "_resolve_request",
                                       return_value=("fixture-model", "high", "catalog_cache")))
        self.enterContext(patch.object(review.peer_agent, "resolve_target_binary", return_value=sys.executable))

    def plan(self, engine):
        args = dict(target=str(self.packet), harness_plan_dir=str(self.ledger), engine=engine,
                    generator_session_id="generator")
        preview = review.run(Namespace(command="plan", approve_sha256=None, **args))
        self.assertEqual(preview["packet_sha256"], self.sha)
        ticket = review.run(Namespace(command="plan", approve_sha256=self.sha, **args))
        return Namespace(command="task", ticket_id=ticket["ticket_id"], **args)

    def task(self, args, action=""):
        # 只替换外部客户端。独立子进程从实际隔离副本读取清单，由生产入口签发回执。
        script = """
from pathlib import Path
import json
m = json.loads(Path("manifest.json").read_bytes())
%s
content = json.dumps({"packet_sha256": m["packet_sha256"], "stage_verdicts": {
    "first":{"verdict":"consistent","rationale":"fixture review"}}})
if %r == "codex":
    print(json.dumps(dict(type="thread.started", thread_id="reviewer")))
    print(json.dumps(dict(type="item.completed", item=dict(type="agent_message", text=content))))
    print(json.dumps(dict(type="turn.completed")))
else:
    print(json.dumps(dict(type="system", subtype="init", session_id="reviewer")))
    print(json.dumps(dict(type="result", subtype="success", session_id="reviewer", result=content)))
""" % (action, args.engine)
        with patch.object(review.peer_agent, "build_command",
                          return_value=[sys.executable, "-I", "-B", "-X", "utf8", "-c", script]) as build:
            result = review.run(args)
        self.assertIs(build.call_args.kwargs["readonly"], True)
        self.assertIs(build.call_args.kwargs["skills"], False)
        return result

    def test_snapshots_are_reproducible_and_reconciled_for_each_engine(self):
        for engine in ("codex", "claude"):
            with self.subTest(engine=engine):
                result = self.task(self.plan(engine))
                receipt = json.loads(Path(result["receipt"]).read_bytes())
                self.assertTrue(receipt["readonly"])
                self.assertTrue(receipt["scope_verified"])
                self.assertEqual(receipt["changed_files"], [])
                self.assertEqual(receipt["snapshot"], self.expected)
                scope = receipt["scope_evidence"]
                self.assertEqual(scope["method"], "before_after_tree_sha256")
                self.assertIs(scope["readonly_requested"], True)
                self.assertIs(scope["snapshots_match"], True)
                self.assertIsNone(scope["intermediate_writes_observed"])
                self.assertIsNone(scope["out_of_scope_reads_observed"])
                for tree in ("packet", "stage"):
                    self.assertEqual(scope[tree]["before_sha256"], digest(self.expected))
                    self.assertEqual(scope[tree]["after_sha256"], digest(self.expected))
                md = self.ledger / "reconcile" / (result["run_id"] + "_reconcile.md")
                report = md.read_text(encoding="utf-8")
                self.assertIn("packet_sha256=" + self.sha, report)
                self.assertIn("未监测", report)
                self.assertEqual(json.loads(report.split("~~~json\n")[1].split("\n~~~")[0])["scope_evidence"],
                                 scope)

    def test_changes_in_either_tree_reject_receipt_and_consume_attempt(self):
        for target in ("stage", "packet"):
            with self.subTest(target=target):
                args = self.plan("codex")
                action = ('Path("new").mkdir()' if target == "stage" else
                          f'Path({str(self.packet / "manifest.json")!r}).write_bytes(b"changed")')
                with self.assertRaisesRegex(ValueError, "文件树有变化"):
                    self.task(args, action)
                self.assertTrue((self.ledger / (args.ticket_id + ".used")).is_file())
                self.assertFalse((self.ledger / "receipts").exists())
                self.assertFalse((self.ledger / "reconcile").exists())

    def test_copy_divergence_refuses_to_start(self):
        args = self.plan("codex")
        snapshot = review._snapshot

        def capture(root):
            actual = snapshot(root)
            if root != self.packet:
                actual["extra"] = None
            return actual

        with patch.object(review, "_snapshot", side_effect=capture), \
             patch.object(review, "_review_process", return_value="") as start:
            with self.assertRaisesRegex(ValueError, "隔离副本"):
                review.run(args)
            start.assert_not_called()
        self.assertFalse((self.ledger / "receipts").exists())

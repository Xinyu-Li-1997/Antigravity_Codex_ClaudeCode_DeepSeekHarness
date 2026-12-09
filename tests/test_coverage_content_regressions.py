# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Content, denominator and renderer provenance checks through the coverage gate."""

import contextlib
import hashlib
import importlib.util
import io
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "template/user-guard/skills/cae-harness/scripts/coverage_gate.py"
SPEC = importlib.util.spec_from_file_location("coverage_content_tested", SCRIPT)
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)


def png(width, height, depth, color, rows, palette=None, transparency=None):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, 0)
    chunks = [chunk(b"IHDR", header)]
    if palette is not None:
        chunks.append(chunk(b"PLTE", palette))
    if transparency is not None:
        chunks.append(chunk(b"tRNS", transparency))
    chunks.extend([chunk(b"IDAT", zlib.compress(b"".join(rows))), chunk(b"IEND", b"")])
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunks)


def small_pdf(content=None):
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"]
    page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100]"
    objects.append(page + (b" /Contents 4 0 R" if content is not None else b"") + b" >>")
    if content is not None:
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    result = b"%PDF-1.4\n"
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result += b"%d 0 obj\n" % index + obj + b"\nendobj\n"
    xref = len(result)
    result += b"xref\n0 %d\n0000000000 65535 f \n" % (len(offsets) + 1)
    for offset in offsets:
        result += b"%010d 00000 n \n" % offset
    return result + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets) + 1, xref)


class CoverageContentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def check(self, files, **fields):
        for name, data in files.items():
            (self.root / name).write_bytes(data)
        spec = {"cases": ["case"], "methods": ["method"], "global_artifacts": list(files), **fields}
        return GATE.evaluate_coverage(self.root, spec)

    def command(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = GATE.main(list(argv))
        return rc, json.loads(out.getvalue())

    def test_empty_contract_rejected_at_lock_and_check_without_replacing_lock(self):
        lock = self.root / "lock.json"
        spec = self.root / "spec.json"
        lock.write_text("baseline", encoding="utf-8")
        for extra in ({"global_artifacts": [" "]}, {"methods": []},
                      {"global_artifacts": []}, {"global_artifacts": "wrong.dat"}):
            with self.subTest(extra=extra):
                obj = {"cases": ["a"], "methods": ["m"], "global_artifacts": ["valid.dat"], **extra}
                spec.write_text(json.dumps(obj), encoding="utf-8")
                rc, report = self.command("lock-spec", "--spec", str(spec), "--output", str(lock))
                self.assertNotEqual(rc, 0)
                self.assertFalse(report["ok"])
                self.assertEqual(lock.read_text(encoding="utf-8"), "baseline")
                rc, report = self.command("check", "--target", str(self.root), "--spec", str(spec))
                self.assertNotEqual(rc, 0)
                self.assertFalse(report["ok"])
        self.assertTrue(self.check({"valid.dat": b"1 2\n"})["ok"])

    def test_packed_samples_transparency_and_sparse_lines(self):
        white = png(8, 8, 1, 0, [b"\x00\xff"] * 8)
        padded = png(3, 3, 2, 0, [b"\x00\xfd", b"\x00\xfe", b"\x00\xff"])
        transparent = png(4, 2, 8, 6, [b"\x00" + bytes([10, 10, 10, 0, 200, 0, 100, 0]) * 2] * 2)
        palette = png(8, 2, 1, 3, [b"\x00\xa5"] * 2, b"\0\0\0\xff\xff\xff", b"\0\xff")
        transparent16 = png(2, 2, 16, 4, [b"\0" + bytes.fromhex("00100000ffff0000")] * 2)
        rows = [b"\0" + b"\xff" * 512] * 4
        rows[1] = b"\0" + b"\xff" * 3 + b"\x00" + b"\xff" * 508
        sparse = png(512, 4, 8, 0, rows)
        report = self.check({"one.png": white, "pad.png": padded, "alpha.png": transparent,
                             "palette.png": palette, "alpha16.png": transparent16, "data.png": sparse})
        self.assertFalse(report["ok"])
        self.assertEqual(report["verified_artifact_count"], 1, report)
        self.assertEqual(report["failed_artifact_count"], 5)
        self.assertEqual(report["pending_artifact_count"], 0)
        self.assertNotIn("data.png", {v["item"] for v in report["violations"]})

    def test_blank_pdf_unknown_vector_and_simple_visible_svg(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">{}</svg>'
        report = self.check({
            "blank.pdf": small_pdf(),
            "plot.pdf": small_pdf(b"0 0 0 rg 10 10 20 20 re f"),
            "curve.svg": svg.format('<line x1="3" x2="90" y1="3" y2="50" stroke="black"/>').encode(),
            "complex.svg": svg.format('<g opacity="0"><path d="M0,0L20,30"/></g>').encode(),
        })
        self.assertFalse(report["ok"])
        self.assertEqual(report["verified_artifact_count"], 1)
        self.assertEqual(report["expected_artifact_count"],
                         sum(report[key] for key in ("verified_artifact_count", "failed_artifact_count", "pending_artifact_count")))
        self.assertIn("plot.pdf", {v["item"] for v in report["violations"] if v["category"] == "visibility_pending"})
        self.assertIn("blank.pdf", {v["item"] for v in report["violations"] if v["category"] == "corrupt_or_empty_artifact"})

    def test_json_results_tabular_contracts_and_fortran_numbers(self):
        files = {"empty.json": b'{"schema_version": 1, "results":[]}',
                 "meta.json": b'{"state":{"x":[]},"version":1}',
                 "result.json": b'{"state":{"x":[4.2]},"version":1}',
                 "head.csv": b"step,0.25,0.5\n", "labels.csv": b"sample,1,2\n",
                 "data.dat": b"1.D+0 -2d-9\n", "data.csv": b"1,2\n", "overflow.dat": b"1D9999\n"}
        contracts = {"meta.json": {"json_pointer": "/state/x"}, "result.json": {"json_pointer": "/state/x"},
                     "head.csv": {"header": True}, "labels.csv": {"header": False}}
        report = self.check(files, data_contracts=contracts)
        bad = {v["item"] for v in report["violations"]}
        self.assertEqual(bad, {"empty.json", "meta.json", "head.csv", "overflow.dat"}, report)
        self.assertEqual(report["verified_artifact_count"], 4)
        self.assertFalse(self.check({"head.csv": files["head.csv"]})["ok"])
        spec = {"cases": ["a"], "methods": ["b"], "global_artifacts": ["head.csv"]}
        self.assertNotEqual(GATE.canonical_spec_sha256(spec), GATE.canonical_spec_sha256(
            {**spec, "data_contracts": {"head.csv": {"header": True}}}))

    def test_optional_rendering_records_original_and_rendered_bytes(self):
        try:
            import pypdfium2
            from PIL import Image
        except ImportError:
            self.skipTest("需要显式可选 PDFium 与 Pillow 后端")
        files = {"drawn.pdf": small_pdf(b"0 0 0 rg 10 10 20 20 re f"),
                 "white.pdf": small_pdf(b"1 1 1 rg 10 10 20 20 re f")}
        for color in ("white", "visible"):
            picture = Image.new("RGB", (16, 16), "white")
            if color == "visible":
                picture.putpixel((8, 8), (0, 0, 0))
            buf = io.BytesIO()
            picture.save(buf, format="JPEG")
            files[color + ".jpg"] = buf.getvalue()
        before = self.check(files)
        self.assertEqual(before["verified_artifact_count"], 0)
        self.assertEqual(before["pending_artifact_count"], 4)
        spec = self.root / "spec.json"
        spec.write_text(json.dumps({"cases": ["a"], "methods": ["m"], "global_artifacts": list(files)}), encoding="utf-8")
        rc, report = self.command("check", "--spec", str(spec), "--target", str(self.root), "--render-images")
        self.assertNotEqual(rc, 0)
        self.assertEqual((report["verified_artifact_count"], report["failed_artifact_count"], report["pending_artifact_count"]),
                         (2, 2, 0))
        for name, original in files.items():
            r = report["render_evidence"][name]
            self.assertEqual(r["source_sha256"], hashlib.sha256(original).hexdigest())
            self.assertTrue(r["tool_version"])
            self.assertTrue(r["parameters"])
            self.assertRegex(r["pages"][0]["pixel_sha256"], "^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()

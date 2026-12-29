# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""零学科纯形式元逻辑核验（Lean 4.36.0）、证书格、仓外五项指纹锁、Expr 层匿名化、活档案与静态全貌 SVG 单元测试。"""
from __future__ import annotations
import ast
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.axioms import anchor_audit, cae_axioms, meta_audit, panorama
AXIOMS_CLI = REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py"
SKILL_ROOT = REPO_ROOT / "template" / "skills" / "cae-axioms"
KERNEL_LEAN = SKILL_ROOT / "lean" / "KernelMetaAudit.lean"
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "axioms"

def _make_valid_anchor_text(
    *,
    header: str = "---\nactive_batch_id: BATCH-2026-12-A\nlast_reorganized_at: 2026-12-15T18:00:00Z\n---",
    sec1: str = ("- 考察三维有界域中 L^2 与 H^1 范数下的变分极小值原理问题（参见 §2.3 与式(3.1)）。\n" "- 选用有限控制体广延量可加假设；界面交换通量与本构形式保留为待定项。"),
    sec2: str = (
        "- 现役批次：`BATCH-2026-12-A`，主规范见 [课题规范](../docs/spec.md#top) 与 [中文说明](../docs/%E8%AF%B4%E6%98%8E.md)。\n"
        "- 断言 3 维空间中的范数非负，空间格式采用 4 阶多项式（第 2 节，2D/3D，rtol=1e-8）。"
    ),
    sec3: str = (
        "- 局部坐标选图仅属于本层表示约定，不代表上位母理论存在障碍。\n"
        "> ## 引用块内伪标题不应破坏四节结构\n\n"
        "<!--\n## 多行注释内伪标题不应破坏四节结构\n-->\n\n"
        "```text\n## 围栏代码块内伪标题不应破坏四节结构\n```"
    ),
    sec4: str = "- 支线 R1（已否决）：弯曲约束流形上直接采用线性外推导致偏移，待提纯为通用反例。",
    headings: tuple[str, str, str, str] = anchor_audit.REQUIRED_ANCHOR_HEADINGS,
) -> str:
    return "\n".join([
        header,
        "",
        "# 示例课题基准文件",
        "",
        f"## {headings[0]}",
        sec1,
        "",
        f"## {headings[1]}",
        sec2,
        "",
        f"## {headings[2]}",
        sec3,
        "",
        f"## {headings[3]}",
        sec4,
        "",
    ])

class TestAxiomInputs(unittest.TestCase):
    def test_document_tokens_and_readonly_fallback(self):
        spec = (SKILL_ROOT / "references/formal-audit-spec.md").read_text(encoding="utf-8")
        skill = (SKILL_ROOT / "SKILL.md").read_bytes()
        for token in ("I1", "PROVED", "REFUTED"):
            stripped = re.sub(rf"\b{token}\b", "", spec, flags=re.ASCII)
            with self.subTest(token=token), mock.patch.object(core, "read_bounded_bytes", side_effect=[stripped.encode(), skill]), \
                    mock.patch.object(meta_audit, "ensure_compiled_auditor", return_value={"ok": False}):
                errors = cae_axioms.verify_skill_bundle(SKILL_ROOT)["errors"]
                self.assertTrue(any(e.get("invariant", e.get("status")) == token for e in errors))
        with mock.patch.object(cae_axioms, "detect_upstream_repo_root", return_value=None), \
                mock.patch.object(tempfile, "gettempdir", return_value=str(REPO_ROOT)), mock.patch.object(Path, "mkdir") as mkdir:
            out = cae_axioms.default_panorama_svg_output(create=False)
            self.assertEqual(panorama.export_or_check_panorama_svg(out, check=True)["reason"], "missing_file")
            mkdir.assert_not_called()

    def test_manifest_and_target_types(self):
        for raw in (b"{", b'{"cases":[null]}', b'{"cases":[{}]}', b'{"cases":[{"files":null}]}'):
            with self.subTest(raw=raw), mock.patch.object(core, "read_bounded_bytes", return_value=raw):
                self.assertFalse(cae_axioms._verify_static_fixtures_manifest(FIXTURES_DIR, KERNEL_LEAN)["ok"])
        for target in (True, False, None, 0, [], {}):
            with self.subTest(target=target):
                raw = json.dumps({"target": target}).encode()
                self.assertFalse(meta_audit._parse_axiom_lock_config(Path(), raw_bytes=raw)[0])
        with mock.patch.dict(os.environ, UGUARD_AXIOM_STATE_DIR=str(REPO_ROOT / ".cae/state")):
            with self.assertRaises(ValueError):
                meta_audit.resolve_axiom_locks_dir(project_root=REPO_ROOT)

    def test_anchor_reference_boundaries(self):
        base = "BATCH-2026-12-A [文](../README.md)\n"
        for code, parts in (
            ("CODE_LINE_CITATION", dict(sec1="[依据][fn]", sec3="正文\n[fn]: ../install.py#L1-L5")),
            ("EMPTY_SECTION", dict(sec3="[id]: ../README.md")),
            ("VOLATILE_COUNT", dict(sec2=base + "| 通过数 |\n| --- |\n| 5 |")),
            ("LINK_NOT_FILE", dict(sec2=base + "[文](../README.md/)")),
            ("LINK_NOT_FILE", dict(sec2=base + "[文](../README.md%2F)")),
            ("", dict(sec2=base + r"[站](HTTPS://example.org) [文](..\README.md) [文](<..\README.md>)")),
        ):
            raw = _make_valid_anchor_text(**parts).encode()
            with self.subTest(parts=parts), mock.patch.object(core, "read_bounded_bytes", return_value=raw), \
                    mock.patch.object(Path, "exists", return_value=True), mock.patch.object(Path, "is_file", return_value=True):
                path = REPO_ROOT / (".CAE" if os.name == "nt" else ".cae") / "project_anchors.md"
                rep = anchor_audit.audit_project_anchors(path)
                if code:
                    self.assertTrue(any(v["code"].endswith(code) for v in rep["violations"]), rep)
                else:
                    self.assertTrue(rep["ok"], rep)
                    self.assertIn(r"..\README.md", rep["checked_links"])

    def test_auditor_rejects_failed_process_and_invalid_evidence(self):
        tc = dict(lean_executable="lean", lean_bin_dir="", lean_sysroot="", lean_libdir="")
        aud = dict(ok=True, toolchain=tc, cache_dir=Path(), runner_cmd=["lean"], auditor_sha256="x")
        scan = dict(ok=True, rejected=False)
        proof = dict(scan, slots=dict(consistent=True, proved=True), has_delta=False, t0_ok=False,
                     delta_conjunct_count=0, delta_t1_verified=[], used_axioms=[], exempt_nd_fields=[])
        for phase, changes in ((0, {}), (3, {}), (-1, dict(slots=dict(consistent="false", proved="false"))),
                               (-1, dict(delta_conjunct_count=None)), (-1, dict(has_delta="false"))):
            steps = [(subprocess.CompletedProcess([], int(i == phase), json.dumps(obj), ""), "")
                     for i, obj in enumerate((scan, {}, {}, proof | changes))]
            with self.subTest(phase=phase, changes=changes), mock.patch.object(meta_audit, "_run_subprocess", side_effect=steps), \
                    mock.patch.object(meta_audit, "_auditor_use"), \
                    mock.patch.object(tempfile, "TemporaryDirectory") as tmp, mock.patch.object(core, "atomic_write_bytes"), \
                    mock.patch.object(meta_audit, "verify_project_lock", return_value=dict(ok=True, lock_status="UNPINNED_DRAFT")):
                tmp.return_value.__enter__.return_value = "."
                rep = meta_audit.audit_claim(claim_path=KERNEL_LEAN, axioms_path=KERNEL_LEAN, _precompiled_aud=aud)
                self.assertFalse(rep["ok"], rep)
                self.assertTrue(rep["rejected"])


class TestZeroDomainAxiomEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._state_tmp = tempfile.TemporaryDirectory(prefix="test-uguard-axiom-state-")
        self._env_patch = mock.patch.dict(os.environ, {"UGUARD_AXIOM_STATE_DIR": self._state_tmp.name}, clear=False)
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._state_tmp.cleanup()

    def _subproc_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["UGUARD_AXIOM_STATE_DIR"] = self._state_tmp.name
        return env

    def test_ast_import_boundary_only_l0_core(self) -> None:
        forbidden_roots = {"l1_continuity", "history", "l2_interop", "l3_meta", "lexicon_core", "lexicon_engine", "case_audit", "sequent_engine"}
        axioms_pkg = REPO_ROOT / "runtime" / "axioms"
        py_files = sorted(axioms_pkg.glob("*.py"))
        self.assertGreaterEqual(len(py_files), 4)
        for py_file in py_files:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        parts = set(alias.name.split("."))
                        self.assertFalse(parts & forbidden_roots, f"{py_file.name} 非法导入 {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    mod_parts = set((node.module or "").split("."))
                    imported_names = {a.name for a in node.names}
                    self.assertFalse((mod_parts | imported_names) & forbidden_roots, f"{py_file.name} 非法导入 {node.module}")

    def test_verify_and_full_21_fixture_replay(self) -> None:
        v_proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "verify"],
            cwd=REPO_ROOT,
            env=self._subproc_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertEqual(v_proc.returncode, 0, v_proc.stdout + v_proc.stderr)
        v_json = json.loads(v_proc.stdout)
        self.assertTrue(v_json["ok"], v_json)
        self.assertTrue(v_json["auditor_self_check"])
        self.assertLessEqual(v_json["skill_description_length"], 240)
        self.assertEqual(v_json["errors"], [])
        st_proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "audit-lean"],
            cwd=REPO_ROOT,
            env=self._subproc_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(st_proc.returncode, 0, st_proc.stdout + st_proc.stderr)
        st_json = json.loads(st_proc.stdout)
        self.assertTrue(st_json["ok"])
        self.assertEqual(st_json["total_cases"], 23)
        run_proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "audit-lean", "--run-lean"],
            cwd=REPO_ROOT,
            env=self._subproc_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=240,
        )
        self.assertEqual(run_proc.returncode, 0, run_proc.stdout + run_proc.stderr)
        run_json = json.loads(run_proc.stdout)
        self.assertTrue(run_json["ok"], run_json.get("failures"))
        self.assertEqual(run_json["total_cases"], 23)
        self.assertEqual(run_json["passed_cases"], 23)
        self.assertTrue(run_json["anonymize_roundtrip_ok"])
        self.assertTrue(run_json["forged_olean_blocked"])
        self.assertEqual(run_json["failures"], [])

    def test_kernel_alarm_all_five_contradiction_combinations_and_lattice_edges(self) -> None:
        base_slots = {
            "inconsistent": False,
            "consistent": False,
            "proved": False,
            "refuted": False,
            "model_pos": False,
            "model_neg": False,
            "cond_proof": False,
            "delta_nec": False,
            "delta_t2": False,
            "delta_t3": False,
        }
        def _eval(
            overrides: dict[str, bool],
            *,
            has_delta: bool = False,
            t0_ok: bool = True,
            m: int = 1,
            t1: list[bool] | None = None,
            lock_status: str = "UNPINNED_DRAFT",
            assume_consistent: bool = False,
        ) -> dict[str, object]:
            s = dict(base_slots)
            s.update(overrides)
            return meta_audit.evaluate_certificate_lattice(
                rejected=False,
                lock_status=lock_status,
                assume_consistent=assume_consistent,
                slots=s,
                has_delta=has_delta,
                t0_ok=t0_ok,
                delta_conjunct_count=m if has_delta else 0,
                delta_t1_verified=(t1 if t1 is not None else ([False] * m)) if has_delta else [],
                echoed_definitions={"delta_expanded": "c.x1 = c.x2"},
            )
        # ① I && any_exist
        for ex_override, hd, t1_list in (
            ({"inconsistent": True, "consistent": True}, False, []),
            ({"inconsistent": True, "model_pos": True}, False, []),
            ({"inconsistent": True, "delta_t2": True}, True, [False]),
            ({"inconsistent": True}, True, [True]),
        ):
            r1 = _eval(ex_override, has_delta=hd, t1=t1_list)
            self.assertEqual(r1["claim_status"], "KERNEL_ALARM")
            self.assertIsNone(r1["delta_status"])
            self.assertIn("I_AND_EXISTENTIAL_MODEL", r1["alarm_reasons"])
        # ② (P && N) && any_exist
        r2 = _eval({"proved": True, "refuted": True, "consistent": True})
        self.assertEqual(r2["claim_status"], "KERNEL_ALARM")
        self.assertIsNone(r2["delta_status"])
        self.assertIn("PROVED_AND_REFUTED_WITH_MODEL", r2["alarm_reasons"])
        # ③ P && (M- || any_T1)
        for ov, hd, t1_list in (({"proved": True, "model_neg": True}, False, []), ({"proved": True}, True, [True])):
            r3 = _eval(ov, has_delta=hd, t1=t1_list)
            self.assertEqual(r3["claim_status"], "KERNEL_ALARM")
            self.assertIsNone(r3["delta_status"])
            self.assertIn("PROVED_AND_COUNTERMODEL", r3["alarm_reasons"])
        # ④ N && (M+ || T3 || (cond_proof && T2))
        for ov, hd in (
            ({"refuted": True, "model_pos": True}, False),
            ({"refuted": True, "delta_t3": True}, True),
            ({"refuted": True, "cond_proof": True, "delta_t2": True}, True),
        ):
            r4 = _eval(ov, has_delta=hd, t1=[False])
            self.assertEqual(r4["claim_status"], "KERNEL_ALARM")
            self.assertIsNone(r4["delta_status"])
            self.assertIn("REFUTED_AND_POSITIVE_MODEL", r4["alarm_reasons"])
        # ⑤ delta_nec && T3
        r5 = _eval({"delta_nec": True, "delta_t3": True}, has_delta=True, t1=[False])
        self.assertEqual(r5["claim_status"], "KERNEL_ALARM")
        self.assertIsNone(r5["delta_status"])
        self.assertIn("DELTA_NEC_AND_DELTA_T3", r5["alarm_reasons"])
        # 非警报格节点与逻辑导出闭包校验
        self.assertEqual(_eval({"proved": True, "refuted": True})["claim_status"], "PREMISES_INCONSISTENT")
        self.assertEqual(_eval({"refuted": True, "consistent": True})["claim_status"], "REFUTED")
        self.assertEqual(_eval({"refuted": True}, lock_status="LOCKED_VERIFIED", assume_consistent=True)["claim_status"], "REFUTED_RELATIVE")
        self.assertEqual(_eval({"proved": True})["claim_status"], "OPEN")
        self.assertEqual(_eval({"model_neg": True})["claim_status"], "NOT_ENTAILED")
        self.assertEqual(_eval({"model_pos": True})["claim_status"], "NOT_REFUTED")
        indep_from_delta = _eval({"cond_proof": True, "delta_t2": True}, has_delta=True, m=1, t1=[True])
        self.assertEqual(indep_from_delta["claim_status"], "INDEPENDENT")
        self.assertEqual(indep_from_delta["delta_status"], "UNWITNESSED")
        self.assertTrue(any("UNWITNESSED" in msg for msg in indep_from_delta["disclosure"]))
        rej_delta = _eval({"model_pos": True, "model_neg": True, "cond_proof": True}, has_delta=True, t0_ok=False)
        self.assertEqual(rej_delta["claim_status"], "INDEPENDENT")
        self.assertEqual(rej_delta["delta_status"], "REJECTED")

    def test_zero_config_unpinned_draft_audit_claim_and_t0_rejection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-draft-empty-") as tmp:
            tdir = Path(tmp)
            self.assertFalse((tdir / ".cae").exists())
            ax_src = (
                "import Init\n\n"
                "structure Ctx where\n  X : Type\n  x0 : X\n\n"
                "def Gamma (c : Ctx) : Prop := c.x0 = c.x0\n\n"
                "def φ_main (c : Ctx) : Prop := c.x0 = c.x0\n"
            )
            cl_src = (
                "import Init\nimport ProjectAxioms\n\nnamespace Claim\n\n"
                "theorem consistent : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c :=\n"
                "  ⟨{ X := Bool, x0 := true }, ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩, rfl⟩⟩\n\n"
                "theorem proved : ∀ (c : Ctx), Gamma c → φ_main c := fun _ h => h\n\n"
                "end Claim\n"
            )
            ax_file = tdir / "draft_ax.lean"
            cl_file = tdir / "draft_cl.lean"
            ax_file.write_text(ax_src, encoding="utf-8")
            cl_file.write_text(cl_src, encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI),
                    "audit-claim", "--axioms", str(ax_file), "--claim", str(cl_file), "--target", "φ_main",
                ],
                cwd=tdir,
                env=self._subproc_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            rep = json.loads(proc.stdout)
            self.assertFalse(rep["rejected"])
            self.assertEqual(rep["lock_status"], "UNPINNED_DRAFT")
            self.assertEqual(rep["claim_status"], "PROVED")
            self.assertIsNone(rep["delta_status"])
            self.assertIn("structure Ctx where", rep["echoed_definitions"]["Ctx"])
            self.assertIn("def Gamma (c : Ctx) : Prop := c.x0 = c.x0", rep["echoed_definitions"]["Gamma"])
            self.assertIn("def φ_main (c : Ctx) : Prop := c.x0 = c.x0", rep["echoed_definitions"]["phi"])
            # T0 实机拦截：Claim.delta 直接引用 Gamma 时 delta_status 必须判为 REJECTED
            cl_bad_t0 = tdir / "bad_t0_claim.lean"
            cl_bad_t0.write_text(
                "import Init\nimport ProjectAxioms\n\nnamespace Claim\n"
                "def delta (c : Ctx) : Prop := Gamma c\n"
                "theorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → φ_main c := fun _ h _ => h\n"
                "end Claim\n",
                encoding="utf-8",
            )
            t0_rep = meta_audit.audit_claim(axioms_path=ax_file, claim_path=cl_bad_t0, target="φ_main", kernel_lean_path=KERNEL_LEAN)
            self.assertFalse(t0_rep["rejected"])
            self.assertFalse(t0_rep["t0_ok"])
            self.assertEqual(t0_rep["delta_status"], "REJECTED")
            # 未加锁目录启用 --require-lock 立即返回 LOCK_BROKEN 与退出码 1
            req_proc = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI),
                    "audit-claim", "--axioms", str(ax_file), "--claim", str(cl_file),
                    "--target", "φ_main", "--require-lock",
                ],
                cwd=tdir,
                env=self._subproc_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(req_proc.returncode, 1)
            req_rep = json.loads(req_proc.stdout)
            self.assertTrue(req_rep["rejected"])
            self.assertEqual(req_rep["rejection_code"], "MISSING_PROJECT_LOCK")
            self.assertEqual(req_rep["claim_status"], "LOCK_BROKEN")

    def test_lock_project_noninteractive_guard_and_five_fingerprint_tamper_matrix(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-lock-proj-") as tmp:
            proj = Path(tmp) / "project"
            (proj / ".cae").mkdir(parents=True)
            ax_path = proj / ".cae" / "project_axioms.lean"
            cfg_path = proj / ".cae" / "axiom_lock.json"
            anchors_path = proj / ".cae" / "project_anchors.md"
            claim_path = proj / "ClaimRel.lean"
            ax_path.write_text(
                "import Init\n\nstructure Ctx where\n  X : Type\n  x0 : X\n\n"
                "def Gamma (c : Ctx) : Prop := c.x0 = c.x0\n"
                "def phi (c : Ctx) : Prop := c.x0 = c.x0\n",
                encoding="utf-8",
            )
            cfg_path.write_text(
                json.dumps(
                    {"schema_version": "1.0", "target": "phi", "assume_consistent": True, "exempt_nd_fields": []},
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            anchors_path.write_text("# 初始课题活档案 v1\n", encoding="utf-8")
            claim_path.write_text(
                "import Init\nimport ProjectAxioms\n\nnamespace Claim\n"
                "theorem proved : ∀ (c : Ctx), Gamma c → phi c := fun _ h => h\n"
                "end Claim\n",
                encoding="utf-8",
            )
            # 1) 子进程非交互调用 lock-project：第一行守卫立即返回退出码 2，零挂起（< 3s）
            t0 = time.perf_counter()
            non_tty = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "lock-project", "--project-root", str(proj)],
                cwd=proj,
                env=self._subproc_env(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
            )
            elapsed = time.perf_counter() - t0
            self.assertEqual(non_tty.returncode, 2, non_tty.stdout + non_tty.stderr)
            self.assertLess(elapsed, 3.0)
            self.assertIn("TTY", non_tty.stderr)
            # 2) 错误随机挑战码被拒绝（退出码 2），不生成仓外锁
            bad_lock = meta_audit._lock_project_impl(proj, kernel_lean_path=KERNEL_LEAN, tty_io=lambda _ch: "00000000")
            self.assertFalse(bad_lock["ok"])
            self.assertEqual(bad_lock["exit_code"], 2)
            # 3) 模拟正确回复 8 位随机挑战码完成加锁 -> PROVED_RELATIVE 生效
            seen_challenges: list[str] = []
            def _echo_challenge(ch: str) -> str:
                seen_challenges.append(ch)
                return f"  {ch}\n"
            good_lock = meta_audit._lock_project_impl(proj, kernel_lean_path=KERNEL_LEAN, tty_io=_echo_challenge)
            self.assertTrue(good_lock["ok"], good_lock)
            self.assertEqual(len(seen_challenges), 1)
            self.assertEqual(len(seen_challenges[0]), 8)
            lock_file = Path(good_lock["lock_file"])
            self.assertTrue(lock_file.is_file())
            resolved_state = core.strip_win_extended_drive(Path(self._state_tmp.name).resolve())
            resolved_lock = core.strip_win_extended_drive(lock_file.resolve())
            self.assertTrue(resolved_lock.is_relative_to(resolved_state), f"{resolved_lock} not under {resolved_state}")
            if os.name == "nt":
                sbuf = ctypes.create_unicode_buffer(512)
                slen = ctypes.windll.kernel32.GetShortPathNameW(self._state_tmp.name, sbuf, len(sbuf))
                if 0 < slen < len(sbuf) and sbuf.value and sbuf.value != self._state_tmp.name:
                    with mock.patch.dict(os.environ, {"UGUARD_AXIOM_STATE_DIR": sbuf.value}, clear=False):
                        short_lock = meta_audit.resolve_axiom_locks_dir(create=False) / lock_file.name
                        self.assertTrue(short_lock.is_file())
                        self.assertTrue(
                            core.strip_win_extended_drive(short_lock.resolve()).is_relative_to(
                                core.strip_win_extended_drive(Path(sbuf.value).resolve())
                            )
                        )
            rel_rep = meta_audit.audit_claim(claim_path=claim_path, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN)
            self.assertFalse(rel_rep["rejected"])
            self.assertEqual(rel_rep["lock_status"], "LOCKED_VERIFIED")
            self.assertEqual(rel_rep["claim_status"], "PROVED_RELATIVE")
            # 4) 修改或删除 .cae/project_anchors.md 绝不打碎公理锁
            anchors_path.write_text("# 大幅改写后的课题活档案 v2\n新增批次说明与指针\n", encoding="utf-8")
            after_anchor_edit = meta_audit.audit_claim(claim_path=claim_path, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN)
            self.assertEqual(after_anchor_edit["lock_status"], "LOCKED_VERIFIED")
            self.assertEqual(after_anchor_edit["claim_status"], "PROVED_RELATIVE")
            # 5) 逐项篡改五项受保护指纹中的每一项，均立即触发 LOCK_BROKEN
            orig_ax_bytes = ax_path.read_bytes()
            ax_path.write_bytes(orig_ax_bytes + b"\n-- tampered\n")
            t_ax = meta_audit.audit_claim(claim_path=claim_path, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN)
            self.assertEqual(t_ax["claim_status"], "LOCK_BROKEN")
            self.assertIn("project_axioms_sha256", t_ax["mismatched_fields"])
            ax_path.write_bytes(orig_ax_bytes)
            orig_cfg_bytes = cfg_path.read_bytes()
            cfg_path.write_bytes(orig_cfg_bytes + b" ")
            t_cfg = meta_audit.audit_claim(claim_path=claim_path, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN)
            self.assertEqual(t_cfg["claim_status"], "LOCK_BROKEN")
            self.assertIn("axiom_lock_config_sha256", t_cfg["mismatched_fields"])
            cfg_path.write_bytes(orig_cfg_bytes)
            orig_lock_json = json.loads(lock_file.read_text(encoding="utf-8"))
            lock_file.write_text(json.dumps(dict(orig_lock_json, workspace_id="other")), encoding="utf-8")
            wrong = meta_audit.audit_claim(claim_path=claim_path, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN)
            self.assertIn("workspace_id", wrong["mismatched_fields"])
            for fp_key in ("kernel_meta_audit_sha256", "meta_audit_py_sha256", "lean_binary_sha256"):
                mut_lock = json.loads(json.dumps(orig_lock_json))
                mut_lock["fingerprints"][fp_key] = "0" * 64
                lock_file.write_text(json.dumps(mut_lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                t_fp = meta_audit.audit_claim(claim_path=claim_path, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN)
                self.assertTrue(t_fp["rejected"], fp_key)
                self.assertEqual(t_fp["claim_status"], "LOCK_BROKEN", fp_key)
                self.assertEqual(t_fp["rejection_code"], "LOCK_FINGERPRINT_MISMATCH", fp_key)
                self.assertIn(fp_key, t_fp["mismatched_fields"])
            lock_file.write_text(json.dumps(orig_lock_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            # 6) 伪造非 4.36.0 Lean 版本号被严格拒绝
            for fake_ver in ("Lean (version 4.19.0, fake)", "Lean (version 4.36.0-rc1, fake)", "Lean (version 14.36.0, fake)"):
                fake_lean = Path(tmp) / ("fake_lean.cmd" if os.name == "nt" else "fake_lean")
                if os.name == "nt":
                    fake_lean.write_text(f"@echo {fake_ver}\r\n", encoding="utf-8")
                else:
                    fake_lean.write_text(f"#!/bin/sh\necho '{fake_ver}'\n", encoding="utf-8")
                    fake_lean.chmod(0o755)
                bad_ver = meta_audit.audit_claim(axioms_path=ax_path, claim_path=claim_path, lean_cmd=str(fake_lean), kernel_lean_path=KERNEL_LEAN)
                self.assertTrue(bad_ver["rejected"])
                self.assertEqual(bad_ver["rejection_code"], "INVALID_LEAN_VERSION")
                self.assertEqual(bad_ver["claim_status"], "LOCK_BROKEN")

    def test_anonymize_pos05_init_guard_cli_and_roundtrip(self) -> None:
        pos05_dir = FIXTURES_DIR / "cases" / "pos_05_anonymize_init_guard"
        with tempfile.TemporaryDirectory(prefix="test-anon-cli-") as tmp:
            crlf_in = Path(tmp) / "crlf_in"
            crlf_in.mkdir()
            for fname in ("ProjectAxioms.lean", "Claim.lean"):
                lf_txt = (pos05_dir / fname).read_bytes().decode("utf-8").replace("\r\n", "\n")
                (crlf_in / fname).write_bytes(lf_txt.replace("\n", "\r\n").encode("utf-8"))
            out_dir = Path(tmp) / "anon_out"
            proc = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI),
                    "anonymize",
                    "--axioms", str(crlf_in / "ProjectAxioms.lean"),
                    "--claim", str(crlf_in / "Claim.lean"),
                    "--output-dir", str(out_dir),
                ],
                cwd=REPO_ROOT,
                env=self._subproc_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            res = json.loads(proc.stdout)
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["roundtrip_verified"])
            self.assertEqual(res["renamed_count"], 6)
            self.assertIn("Claim.Prod", res["const_map"])
            anon_ax = (out_dir / "ProjectAxioms.lean").read_text(encoding="utf-8")
            anon_cl = (out_dir / "Claim.lean").read_text(encoding="utf-8")
            self.assertIn("Option Bool", anon_ax)
            self.assertIn("Option.some", anon_ax)
            self.assertIn("Nat.zero", anon_ax)
            self.assertNotIn("aux_witness_opt", anon_cl)
            self.assertNotIn("aux_zero", anon_cl)
            self.assertNotRegex(anon_cl, r"\btheorem\s+Prod\b")
            self.assertIn("_root_.Option.some", anon_cl)
            self.assertIn("_root_.Nat.zero", anon_cl)
            reaudit = meta_audit.audit_claim(
                axioms_path=out_dir / "ProjectAxioms.lean",
                claim_path=out_dir / "Claim.lean",
                kernel_lean_path=KERNEL_LEAN,
            )
            self.assertFalse(reaudit["rejected"])
            self.assertEqual(reaudit["claim_status"], "PROVED")

    def test_formal_audit_spec_neutral_relation_example_compiles(self) -> None:
        blocks = re.findall(r"```lean\n([\s\S]*?)```", (SKILL_ROOT / "references" / "formal-audit-spec.md").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(blocks), 2)
        self.assertTrue("structure Ctx where" in blocks[0] and "R : X → X → Prop" in blocks[0] and "namespace Claim" in blocks[1])
        with tempfile.TemporaryDirectory(prefix="test-spec-rel-") as tmp:
            ax_f, cl_f = Path(tmp) / "ProjectAxioms.lean", Path(tmp) / "Claim.lean"
            ax_f.write_text(blocks[0], encoding="utf-8")
            cl_f.write_text(blocks[1], encoding="utf-8")
            rep = meta_audit.audit_claim(axioms_path=ax_f, claim_path=cl_f, kernel_lean_path=KERNEL_LEAN)
        self.assertEqual((rep["rejected"], rep["claim_status"], rep["delta_status"]), (False, "INDEPENDENT", "STRICT_SUFFICIENT"), rep)

    def test_audit_anchors_and_deterministic_panorama_svg(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-anchors-svg-") as tmp:
            outer = Path(tmp)
            (outer / "secret.txt").write_text("outside", encoding="utf-8")
            repo = outer / "repo"
            (repo / "docs").mkdir(parents=True)
            (repo / "docs" / "spec.md").write_text("# 规范\n", encoding="utf-8")
            (repo / "docs" / "说明.md").write_text("# 说明\n", encoding="utf-8")
            (repo / ".cae").mkdir()
            anchors = repo / ".cae" / "project_anchors.md"
            anchors.write_text(_make_valid_anchor_text(), encoding="utf-8")
            ok_proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "audit-anchors", "--file", str(anchors), "--repo-root", str(repo)],
                cwd=REPO_ROOT,
                env=self._subproc_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            self.assertEqual(ok_proc.returncode, 0, ok_proc.stdout + ok_proc.stderr)
            ok_rep = json.loads(ok_proc.stdout)
            self.assertTrue(ok_rep["ok"], ok_rep["violations"])
            self.assertEqual(ok_rep["checked_links"], ["../docs/spec.md#top", "../docs/%E8%AF%B4%E6%98%8E.md"])
            legacy_anc = repo / ".cae" / "legacy_anchors.md"
            legacy_anc.write_text(_make_valid_anchor_text(headings=anchor_audit.LEGACY_ANCHOR_HEADINGS), encoding="utf-8")
            self.assertTrue(anchor_audit.audit_project_anchors(legacy_anc, repo_root=repo)["ok"])
            # 验证 core.parse_project_anchors 钩子存在时优先调用
            called_hook: list[str] = []
            with mock.patch.object(core, "parse_project_anchors", side_effect=lambda txt: called_hook.append(txt[:12]) or {}, create=True):
                hook_rep = anchor_audit.audit_project_anchors(anchors, repo_root=repo)
            self.assertTrue(hook_rep["ok"])
            self.assertEqual(len(called_hook), 1)
            # 强制提取并校验 docs/workflow-guide.md 官方四节空白模板（禁止条件跳过）
            wg_path = REPO_ROOT / "docs" / "workflow-guide.md"
            self.assertTrue(wg_path.is_file(), "缺少 docs/workflow-guide.md")
            m_tpl = re.search(r"```markdown\n(---\nactive_batch_id:[\s\S]*?)```", wg_path.read_text(encoding="utf-8-sig"))
            self.assertIsNotNone(m_tpl, "docs/workflow-guide.md 缺少标准四节课题基准模板代码块")
            assert m_tpl is not None
            tpl_repo = outer / "tpl_repo"
            (tpl_repo / ".cae").mkdir(parents=True)
            tpl_body = m_tpl.group(1)
            parsed_tpl = core.parse_project_anchors(tpl_body)
            self.assertEqual(tuple(parsed_tpl["h2_headings"]), core.REQUIRED_ANCHOR_HEADINGS)
            self.assertEqual(parsed_tpl["heading_set_kind"], "required")
            for lm in re.finditer(r"\]\((\.\./[^)#\s]+)", tpl_body):
                stub = (tpl_repo / ".cae" / lm.group(1)).resolve()
                stub.parent.mkdir(parents=True, exist_ok=True)
                stub.write_text("# stub\n", encoding="utf-8")
            tpl_anc = tpl_repo / ".cae" / "project_anchors.md"
            tpl_anc.write_text(tpl_body, encoding="utf-8")
            tpl_audit_res = anchor_audit.audit_project_anchors(tpl_anc, repo_root=tpl_repo)
            self.assertTrue(tpl_audit_res["ok"], tpl_audit_res["violations"])
            # 规范数学术语（前提极小性、极小充分条件、极小模型、极小子集）零误判与 ATX 闭合井号一致性核验
            extremum_terms_anc = repo / ".cae" / "extremum_guard_anchors.md"
            extremum_txt = _make_valid_anchor_text(
                sec1="- 核验补充前提极小性、极小充分条件、极小模型与极小子集性质。"
            ).replace(f"## {core.REQUIRED_ANCHOR_HEADINGS[0]}", f"## {core.REQUIRED_ANCHOR_HEADINGS[0]} ###  ")
            extremum_terms_anc.write_text(extremum_txt, encoding="utf-8")
            ext_rep = anchor_audit.audit_project_anchors(extremum_terms_anc, repo_root=repo)
            self.assertTrue(ext_rep["ok"], ext_rep["violations"])
            self.assertEqual(core.parse_project_anchors(extremum_txt)["heading_set_kind"], "required")
            # 空二级标题（## 或 ## ###）与二级标题之后穿插一级标题（# H）拦截
            for empty_h2 in ("\n##\n", "\n##   ###  \n"):
                bad_empty_anc = repo / ".cae" / "bad_empty_h2.md"
                bad_empty_anc.write_text(_make_valid_anchor_text() + empty_h2, encoding="utf-8")
                empty_rep = anchor_audit.audit_project_anchors(bad_empty_anc, repo_root=repo)
                self.assertFalse(empty_rep["ok"])
                self.assertIn("ANCHOR_SECTION_STRUCTURE_INVALID", {v["code"] for v in empty_rep["violations"]})
            late_h1_anc = repo / ".cae" / "bad_late_h1.md"
            late_h1_txt = _make_valid_anchor_text().replace("# 课题基准文件\n\n", "").replace(
                f"## {core.REQUIRED_ANCHOR_HEADINGS[1]}\n",
                f"## {core.REQUIRED_ANCHOR_HEADINGS[1]}\n# 穿插一级标题\n",
            )
            late_h1_anc.write_text(late_h1_txt, encoding="utf-8")
            late_h1_rep = anchor_audit.audit_project_anchors(late_h1_anc, repo_root=repo)
            self.assertFalse(late_h1_rep["ok"])
            self.assertIn("ANCHOR_H1_AFTER_H2", {v["code"] for v in late_h1_rep["violations"]})
            # 关键违规回归核验
            def _codes(txt: str) -> set[str]:
                p = repo / ".cae" / "bad_anchors.md"
                p.write_text(txt, encoding="utf-8")
                r = anchor_audit.audit_project_anchors(p, repo_root=repo)
                self.assertFalse(r["ok"])
                return {str(v["code"]) for v in r["violations"]}
            self.assertIn("ANCHOR_MISSING_FRONTMATTER", _codes(_make_valid_anchor_text(header="active_batch_id: B1")))
            self.assertIn(
                "ANCHOR_INVALID_METADATA_VALUE",
                _codes(_make_valid_anchor_text(header="---\nactive_batch_id: BATCH-2026-12-A\nlast_reorganized_at: 2026-02-30T00:00:00Z\n---")),
            )
            self.assertIn("ANCHOR_SECTION_STRUCTURE_INVALID", _codes(_make_valid_anchor_text(sec4="- 否决\n\n## 五、附加节\n- x")))
            req_h, leg_h = anchor_audit.REQUIRED_ANCHOR_HEADINGS, anchor_audit.LEGACY_ANCHOR_HEADINGS
            for mixed_h in ((req_h[0], leg_h[1], req_h[2], req_h[3]), (leg_h[0], req_h[1], leg_h[2], leg_h[3])):
                self.assertIn("ANCHOR_SECTION_STRUCTURE_INVALID", _codes(_make_valid_anchor_text(headings=mixed_h)))
            for bad_carrier in ("- 核心载体取 Int。", "- 抽象类型为 Bool。", "- 模型域采用 Nat。", "- 通用载体限定为整数。"):
                self.assertIn("ANCHOR_SEC1_CONCRETE_CARRIER", _codes(_make_valid_anchor_text(sec1=bad_carrier)))
            self.assertIn("ANCHOR_SEC1_CODE_LINE_CITATION", _codes(_make_valid_anchor_text(sec1="- 参见 src/solver.py:42。")))
            self.assertIn("ANCHOR_SEC1_CLI_COMMAND", _codes(_make_valid_anchor_text(sec1="- 执行 python run.py 复现。")))
            self.assertIn("ANCHOR_SEC2_LINK_ESCAPES_ROOT", _codes(_make_valid_anchor_text(sec2="- `BATCH-2026-12-A` [越界](../../secret.txt)。")))
            self.assertIn("ANCHOR_SEC2_NO_FILE_POINTER", _codes(_make_valid_anchor_text(sec2="- 现役批次：`BATCH-2026-12-A`，无链接。")))
            self.assertIn(
                "ANCHOR_SEC2_VOLATILE_COUNT",
                _codes(_make_valid_anchor_text(sec2="- `BATCH-2026-12-A` [规范](../docs/spec.md)，128 个单元测试通过。")),
            )
            leak_codes = _codes(_make_valid_anchor_text(sec3="- 约定。\n<!-- /tmp/a.dat TODO 唯一真源 -->"))
            self.assertTrue({"ANCHOR_LOCAL_ABSOLUTE_PATH", "ANCHOR_UNRESOLVED_PLACEHOLDER", "ANCHOR_BANNED_TERM"}.issubset(leak_codes))
            outside = outer / "outside.md"
            outside.write_text(_make_valid_anchor_text(), encoding="utf-8")
            out_rep = anchor_audit.audit_project_anchors(outside, repo_root=repo)
            self.assertEqual([v["code"] for v in out_rep["violations"]], ["ANCHOR_FILE_OUTSIDE_REPO_ROOT"])
            # 静态结构 SVG 确定性导出与 --check 校验
            svg_path = outer / "test-panorama.svg"
            miss_chk = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "export-panorama", "--output", str(svg_path), "--check"],
                cwd=REPO_ROOT,
                env=self._subproc_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            self.assertEqual(miss_chk.returncode, 1)
            exp_proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "export-panorama", "--output", str(svg_path)],
                cwd=REPO_ROOT,
                env=self._subproc_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            self.assertEqual(exp_proc.returncode, 0, exp_proc.stdout + exp_proc.stderr)
            svg_text = svg_path.read_text(encoding="utf-8")
            self.assertEqual(svg_text, panorama.render_panorama_svg())
            root_el = ET.fromstring(svg_text)
            vb = [float(x) for x in (root_el.attrib.get("viewBox") or "").split()]
            self.assertEqual(len(vb), 4)
            self.assertGreater(vb[2], 0.0)
            self.assertGreater(vb[3], 0.0)
            for el in root_el.iter():
                if el.tag.endswith("text") and el.text is not None:
                    self.assertEqual(el.text, el.text.lstrip(), f"<text> 含前导空白: {el.text!r}")
            ok_chk = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "export-panorama", "--output", str(svg_path), "--check"],
                cwd=REPO_ROOT,
                env=self._subproc_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            self.assertEqual(ok_chk.returncode, 0, ok_chk.stdout + ok_chk.stderr)
            svg_path.write_text(svg_text.replace("4.36.0", "4.36.0-drift"), encoding="utf-8")
            drift_chk = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(AXIOMS_CLI), "export-panorama", "--output", str(svg_path), "--check"],
                cwd=REPO_ROOT,
                env=self._subproc_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            self.assertEqual(drift_chk.returncode, 1)

    def test_t1_b1_1_lock_toctou_and_compiler_trust_axioms(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-t1-b1-1-") as tmp:
            with self.subTest("C1_lock_toctou"):
                proj = Path(tmp) / "proj"
                (proj / ".cae").mkdir(parents=True)
                ax_p, cfg_p, cl_p = proj / ".cae" / "project_axioms.lean", proj / ".cae" / "axiom_lock.json", proj / "Claim.lean"
                orig_ax = b"import Init\nstructure Ctx where\n  X : Type\n  x0 : X\ndef Gamma (c : Ctx) : Prop := c.x0 = c.x0\ndef phi (_c : Ctx) : Prop := False\n"
                tamp_ax = orig_ax.replace(b"False", b"True")
                ax_p.write_bytes(orig_ax)
                cfg_p.write_text('{"schema_version":"1.0","target":"phi","assume_consistent":true,"exempt_nd_fields":[]}\n', encoding="utf-8")
                cl_p.write_text("import Init\nimport ProjectAxioms\nnamespace Claim\ntheorem proved : ∀ (c : Ctx), Gamma c → phi c := fun _ _ => True.intro\nend Claim\n", encoding="utf-8")
                self.assertTrue(meta_audit._lock_project_impl(proj, kernel_lean_path=KERNEL_LEAN, tty_io=lambda ch: ch)["ok"])
                real_read, ax_resolved, ax_reads = meta_audit.core.read_bounded_bytes, core.strip_win_extended_drive(ax_p.resolve()), 0
                def _toctou_read(path: Path, max_bytes: int) -> bytes:
                    nonlocal ax_reads
                    if core.strip_win_extended_drive(Path(path).resolve()) == ax_resolved:
                        ax_reads += 1
                        return orig_ax if ax_reads == 1 else tamp_ax
                    return real_read(path, max_bytes)
                with mock.patch.object(meta_audit.core, "read_bounded_bytes", side_effect=_toctou_read):
                    toctou_rep = meta_audit.audit_claim(claim_path=cl_p, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN)
                self.assertTrue(ax_reads == 1 or toctou_rep["claim_status"] == "LOCK_BROKEN", (ax_reads, toctou_rep))
                self.assertTrue(toctou_rep["rejected"], toctou_rep)
                self.assertNotEqual((toctou_rep["lock_status"], toctou_rep["claim_status"]), ("LOCKED_VERIFIED", "PROVED_RELATIVE"))
            with self.subTest("C2_compiler_trust_axioms"):
                nd_ax, nd_cl = Path(tmp) / "NdAx.lean", Path(tmp) / "NdCl.lean"
                nd_ax.write_text("import Init\nstructure Ctx where\n  X : Type\n  x0 : X\ndef Gamma (c : Ctx) : Prop := c.x0 = c.x0\ndef phi (_c : Ctx) : Prop := 10 + 20 = 30\n", encoding="utf-8")
                nd_cl.write_text("import Init\nimport ProjectAxioms\nnamespace Claim\ntheorem aux : 10 + 20 = 30 := by native_decide\ntheorem proved : ∀ (c : Ctx), Gamma c → phi c := fun _ _ => aux\nend Claim\n", encoding="utf-8")
                nd_rep = meta_audit.audit_claim(axioms_path=nd_ax, claim_path=nd_cl, kernel_lean_path=KERNEL_LEAN)
                self.assertTrue(nd_rep["rejected"] and nd_rep["rejection_code"] == "FORBIDDEN_EXTRA_AXIOM", nd_rep)
                k_src = KERNEL_LEAN.read_text(encoding="utf-8")
                self.assertIn("Lean.ofReduceBool", k_src)
                self.assertIn("Lean.trustCompiler", k_src)
            with self.subTest("C3_bundled_delta_unwitnessed_and_valid"):
                c3a_ax, c3a_cl, c3b_cl = Path(tmp) / "C3aAx.lean", Path(tmp) / "C3aCl.lean", Path(tmp) / "C3bCl.lean"
                c3a_ax.write_text(
                    "import Init\nstructure Ctx where\n  X : Type\n  x0 : X\n  x1 : X\n  x2 : X\n  x3 : X\n"
                    "def Gamma (c : Ctx) : Prop := c.x0 = c.x1\ndef phi (c : Ctx) : Prop := c.x0 = c.x2 ∨ c.x0 = c.x3\n",
                    encoding="utf-8",
                )
                c3a_cl.write_text(
                    "import Init\nimport ProjectAxioms\ndef ND (c : Ctx) : Prop := ∃ (a b : c.X), a ≠ b\n"
                    "def aux (c : Ctx) : Prop := (c.x1 = c.x2) ∧ (c.x0 = c.x0)\nnamespace Claim\ndef delta : Ctx → Prop := aux\n"
                    "theorem model_pos : ∃ (c : Ctx), ND c ∧ Gamma c ∧ phi c := ⟨{ X := Bool, x0 := true, x1 := true, x2 := true, x3 := true }, ⟨true, false, Bool.noConfusion⟩, rfl, Or.inl rfl⟩\n"
                    "theorem model_neg : ∃ (c : Ctx), ND c ∧ Gamma c ∧ ¬ phi c := ⟨{ X := Bool, x0 := true, x1 := true, x2 := false, x3 := false }, ⟨true, false, Bool.noConfusion⟩, rfl, fun h => Or.elim h Bool.noConfusion Bool.noConfusion⟩\n"
                    "theorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → phi c := fun _ hg hd => Or.inl (Eq.trans hg hd.1)\n"
                    "theorem delta_t1_1 : ∃ (c : Ctx), ND c ∧ Gamma c ∧ (c.x0 = c.x0) ∧ ¬ phi c := ⟨{ X := Bool, x0 := true, x1 := true, x2 := false, x3 := false }, ⟨true, false, Bool.noConfusion⟩, rfl, rfl, fun h => Or.elim h Bool.noConfusion Bool.noConfusion⟩\n"
                    "theorem delta_t2 : ∃ (c : Ctx), ND c ∧ Gamma c ∧ Claim.delta c := ⟨{ X := Bool, x0 := true, x1 := true, x2 := true, x3 := true }, ⟨true, false, Bool.noConfusion⟩, rfl, ⟨rfl, rfl⟩⟩\n"
                    "theorem delta_t3 : ∃ (c : Ctx), ND c ∧ Gamma c ∧ phi c ∧ ¬ Claim.delta c := ⟨{ X := Bool, x0 := true, x1 := true, x2 := false, x3 := true }, ⟨true, false, Bool.noConfusion⟩, rfl, Or.inr rfl, fun hd => Bool.noConfusion hd.1⟩\nend Claim\n",
                    encoding="utf-8",
                )
                r3a = meta_audit.audit_claim(axioms_path=c3a_ax, claim_path=c3a_cl, kernel_lean_path=KERNEL_LEAN)
                self.assertEqual((r3a["rejected"], r3a["delta_conjunct_count"], r3a["claim_status"], r3a["delta_status"]), (False, 2, "INDEPENDENT", "UNWITNESSED"), r3a)
                pos02_dir = REPO_ROOT / "tests" / "fixtures" / "axioms" / "cases" / "pos_02_independent_strict_delta"
                pos02_cl = (pos02_dir / "Claim.lean").read_text(encoding="utf-8").replace(
                    "namespace Claim", "def aux1 (c : Ctx) : Prop := (c.x1 = c.x2) ∧ (c.x2 = c.x3)\nnamespace Claim", 1
                ).replace("def delta (c : Ctx) : Prop := (c.x1 = c.x2) ∧ (c.x2 = c.x3)", "def delta : Ctx → Prop := aux1", 1)
                c3b_cl.write_text(pos02_cl, encoding="utf-8")
                r3b = meta_audit.audit_claim(axioms_path=pos02_dir / "ProjectAxioms.lean", claim_path=c3b_cl, kernel_lean_path=KERNEL_LEAN)
                self.assertEqual((r3b["rejected"], r3b["delta_conjunct_count"], r3b["claim_status"], r3b["delta_status"]), (False, 2, "INDEPENDENT", "STRICT_SUFFICIENT"), r3b)
            with self.subTest("C4_whnf_delta_id_and_let"):
                for tag, rhs in (("id", "id (aux c)"), ("let", "let h : Prop := aux c; h")):
                    (Path(tmp) / f"w_{tag}.lean").write_text(c3a_cl.read_text(encoding="utf-8").replace("def delta : Ctx → Prop := aux", f"def delta (c : Ctx) : Prop := {rhs}", 1), encoding="utf-8")
                    w_rep = meta_audit.audit_claim(axioms_path=c3a_ax, claim_path=Path(tmp) / f"w_{tag}.lean", kernel_lean_path=KERNEL_LEAN)
                    self.assertEqual((w_rep["rejected"], w_rep.get("delta_conjunct_count"), w_rep.get("delta_status")), (False, 2, "UNWITNESSED"), w_rep)
            with self.subTest("C5_cfg_and_auditor_single_read"):
                cfg_res, kma_res, orig_cfg, counts = core.strip_win_extended_drive(cfg_p.resolve()), core.strip_win_extended_drive(KERNEL_LEAN.resolve()), cfg_p.read_bytes(), {}
                def _single_read(path: Path, max_bytes: int) -> bytes:
                    rp = core.strip_win_extended_drive(Path(path).resolve())
                    counts[rp] = counts.get(rp, 0) + 1
                    return b"{corrupt" if (rp == cfg_res and counts[rp] > 1) else (orig_cfg if rp == cfg_res else real_read(path, max_bytes))
                with mock.patch.object(meta_audit.core, "read_bounded_bytes", side_effect=_single_read):
                    s_rep = meta_audit.audit_claim(claim_path=cl_p, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN)
                self.assertEqual((counts.get(cfg_res), counts.get(kma_res), s_rep["lock_status"]), (1, 1, "LOCKED_VERIFIED"), (counts, s_rep))
            with self.subTest("C6_lock_target_and_gamma_alias"):
                cl_self, amb_ax = proj / "ClaimSelf.lean", Path(tmp) / "AmbAx.lean"
                cl_self.write_text("import Init\nimport ProjectAxioms\nnamespace Claim\ntheorem proved : ∀ (c : Ctx), Gamma c → Gamma c := fun _ h => h\nend Claim\n", encoding="utf-8")
                amb_ax.write_text("import Init\nstructure Ctx where\n  X : Type\ndef Gamma (_c : Ctx) : Prop := True\ndef Γ (_c : Ctx) : Prop := True\ndef phi (_c : Ctx) : Prop := True\n", encoding="utf-8")
                ov_rep = meta_audit.audit_claim(claim_path=cl_self, project_root=proj, target="Gamma", require_lock=True, kernel_lean_path=KERNEL_LEAN)
                self.assertEqual((ov_rep["rejected"], ov_rep["rejection_code"], ov_rep["claim_status"], ov_rep["lock_status"]), (True, "LOCK_TARGET_MISMATCH", "LOCK_BROKEN", "LOCK_BROKEN"), ov_rep)
                self.assertEqual(meta_audit.audit_claim(axioms_path=nd_ax, claim_path=cl_self, target="Gamma", kernel_lean_path=KERNEL_LEAN)["rejection_code"], "MISSING_OR_INVALID_TARGET")
                self.assertEqual(meta_audit.audit_claim(axioms_path=amb_ax, claim_path=cl_self, kernel_lean_path=KERNEL_LEAN)["rejection_code"], "MISSING_OR_INVALID_GAMMA")
            with self.subTest("C7_namespace_echo_isolation"):
                ns_ax, ns_cl = Path(tmp) / "NsAx.lean", Path(tmp) / "NsCl.lean"
                ns_ax.write_text("import Init\nstructure Ctx where\n  X : Type\n  x0 : X\ndef Gamma (c : Ctx) : Prop := c.x0 = c.x0\ndef phi (c : Ctx) : Prop := c.x0 = c.x0\nnamespace Fake\ndef Gamma (_c : Ctx) : Prop := False\ndef phi (_c : Ctx) : Prop := False\nend Fake\n", encoding="utf-8")
                ns_cl.write_text("import Init\nimport ProjectAxioms\ndef Claim.delta (c : Ctx) : Prop := c.x0 = c.x0\nnamespace Fake\ndef delta (_c : Ctx) : Prop := False\nend Fake\n", encoding="utf-8")
                ns_echo = meta_audit.audit_claim(axioms_path=ns_ax, claim_path=ns_cl, kernel_lean_path=KERNEL_LEAN)["echoed_definitions"]
                self.assertTrue("c.x0 = c.x0" in ns_echo["Gamma"] and "False" not in ns_echo["Gamma"] and "False" not in ns_echo["phi"] and "def Claim.delta" in ns_echo["delta"], ns_echo)
            with self.subTest("C8_b1_1_blind_review_five_edges"):
                sec_ax, bad_end, priv_ax, prot_cl, ig1_cl, ig2_cl, ov_cl, b4096, b4097 = (Path(tmp) / n for n in ("Sec.lean", "End.lean", "Priv.lean", "Prot.lean", "Ig1.lean", "Ig2.lean", "Ov.lean", "B6.lean", "B7.lean"))
                sec_txt = "import Init\nstructure Ctx where\n  X : Type\n  x0 : X\nnamespace Fake\nsection A.B\ndef p (c : Ctx) : Prop := c.x0 = c.x0\nend A.B\ndef Gamma (_c : Ctx) : Prop := False\nend Fake\ndef Gamma (c : Ctx) : Prop := c.x0 = c.x0\ndef phi (c : Ctx) : Prop := c.x0 = c.x0\n"
                sec_ax.write_text(sec_txt, encoding="utf-8"); bad_end.write_text(sec_txt.replace("end A.B", "end B.A", 1), encoding="utf-8"); sec_rep = meta_audit.audit_claim(axioms_path=sec_ax, claim_path=ns_cl, kernel_lean_path=KERNEL_LEAN)
                self.assertEqual((sec_rep["rejected"], "c.x0 = c.x0" in sec_rep["echoed_definitions"]["Gamma"], "False" in sec_rep["echoed_definitions"]["Gamma"], meta_audit.audit_claim(axioms_path=bad_end, claim_path=ns_cl, kernel_lean_path=KERNEL_LEAN)["rejection_code"]), (False, True, False, "PARSE_ERROR"))
                priv_ax.write_text("import Init\nstructure Ctx where\n  X : Type\nprivate def Gamma (_c : Ctx) : Prop := True\ndef Gamma (_c : Ctx) : Prop := False\ndef phi (_c : Ctx) : Prop := False\n", encoding="utf-8")
                prot_cl.write_text("import Init\nimport ProjectAxioms\nnamespace Claim\nprotected theorem proved : ∀ (c : Ctx), Gamma c → phi c := fun _ h => h\nend Claim\n", encoding="utf-8")
                self.assertEqual((meta_audit.audit_claim(axioms_path=priv_ax, claim_path=ns_cl, kernel_lean_path=KERNEL_LEAN)["rejection_code"], meta_audit.audit_claim(axioms_path=ns_ax, claim_path=prot_cl, kernel_lean_path=KERNEL_LEAN)["rejection_code"]), ("FORBIDDEN_DECL_ATTRIBUTE", "FORBIDDEN_DECL_ATTRIBUTE"))
                for p, pre, rhs in ((ig1_cl, "def ig (_ : Prop) : Prop := True\n", "ig (phi c)"), (ig2_cl, "def w (c : Ctx) : Prop := (fun (_ : Prop) => True) (phi c)\n", "w c"), (ov_cl, "def c200 (c : Ctx) : Prop := " + " ∧ ".join(["(c.x0 = c.x0)"] * 200) + "\n", "c200 c ∧ c200 c ∧ c200 c")):
                    p.write_text(f"import Init\nimport ProjectAxioms\n{pre}namespace Claim\ndef delta (c : Ctx) : Prop := {rhs}\ntheorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → phi c := fun _ h _ => h\nend Claim\n", encoding="utf-8")
                self.assertEqual([(r["t0_ok"], r["t0_reason"], r["delta_status"]) for r in (meta_audit.audit_claim(axioms_path=ns_ax, claim_path=p, kernel_lean_path=KERNEL_LEAN) for p in (ig1_cl, ig2_cl, ov_cl))], [(False, "DELTA_REFERENCES_GAMMA_OR_TARGET", "REJECTED"), (False, "DELTA_REFERENCES_GAMMA_OR_TARGET", "REJECTED"), (False, "DELTA_EXPANSION_BOUND_EXCEEDED", "REJECTED")])
                c4096 = "import Init\nimport ProjectAxioms\nopen Nat\n" + ("section S end S " * 2046) + "\nnamespace Claim\ntheorem proved : ∀ (c : Ctx), Gamma c → phi c := fun _ h => h\nend Claim\n"; b4096.write_text(c4096, encoding="utf-8"); b4097.write_text(c4096.replace("open Nat\n", "open Nat\nopen Nat\n", 1), encoding="utf-8")
                self.assertEqual((meta_audit.audit_claim(axioms_path=ns_ax, claim_path=b4096, kernel_lean_path=KERNEL_LEAN)["rejected"], meta_audit.audit_claim(axioms_path=ns_ax, claim_path=b4097, kernel_lean_path=KERNEL_LEAN)["rejection_code"]), (False, "COMMAND_BUDGET_EXCEEDED"))
                nd_res, f_seen = core.strip_win_extended_drive(nd_ax.resolve()), []
                with mock.patch.object(meta_audit.core, "read_bounded_bytes", side_effect=lambda p, m: (_ for _ in ()).throw(OSError("io")) if (core.strip_win_extended_drive(Path(p).resolve()) in (ax_resolved, nd_res) and (f_seen.append(core.strip_win_extended_drive(Path(p).resolve())) or f_seen.count(f_seen[-1]) == 1)) else real_read(p, m)):
                    r_lk, r_nl = meta_audit.audit_claim(claim_path=cl_p, project_root=proj, require_lock=True, kernel_lean_path=KERNEL_LEAN), meta_audit.audit_claim(axioms_path=nd_ax, claim_path=cl_p, require_lock=True, kernel_lean_path=KERNEL_LEAN)
                self.assertEqual((f_seen.count(ax_resolved), r_lk["rejection_code"], r_lk["lock_status"], r_nl["rejection_code"], r_nl["lock_status"]), (1, "SOURCE_READ_FAILED", "LOCK_BROKEN", "MISSING_PROJECT_LOCK", "LOCK_BROKEN"))
            with self.subTest("C9_t0_indirect_beta_discard_and_lock_single_read"):
                ig3_cl, ig4_cl, lk_cnt = Path(tmp) / "Ig3.lean", Path(tmp) / "Ig4.lean", {}; ig3_cl.write_text("import Init\nimport ProjectAxioms\ndef ig (_ q : Prop) : Prop := q\ndef a (c : Ctx) : Prop := phi c\ndef b (c : Ctx) : Prop := a c\nnamespace Claim\ndef delta (c : Ctx) : Prop := ig (b c) (c.x1 = c.x2)\ntheorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → phi c := fun _ hg hd => Or.inl (Eq.trans hg hd)\nend Claim\n", encoding="utf-8"); ig4_cl.write_text(ig3_cl.read_text(encoding="utf-8").replace("def a (c : Ctx) : Prop := phi c", "theorem th : True := trivial\ndef a (_c : Ctx) : Prop := let _ := th; True"), encoding="utf-8")
                def _lk_read(p: Path, m: int) -> bytes:
                    rp = core.strip_win_extended_drive(Path(p).resolve()); lk_cnt[rp] = lk_cnt.get(rp, 0) + 1; return b"@@@" if (rp in (kma_res, ax_resolved, cfg_res) and lk_cnt[rp] > 1) else real_read(p, m)
                with mock.patch.object(meta_audit.core, "read_bounded_bytes", side_effect=_lk_read):
                    lk_rep = meta_audit._lock_project_impl(proj, kernel_lean_path=KERNEL_LEAN, tty_io=lambda ch: ch)
                self.assertEqual(([(r["t0_ok"], r["t0_reason"], r["delta_status"]) for p in (ig3_cl, ig4_cl) for r in (meta_audit.audit_claim(axioms_path=c3a_ax, claim_path=p, kernel_lean_path=KERNEL_LEAN),)], (lk_rep["ok"], lk_cnt.get(kma_res), lk_cnt.get(ax_resolved), lk_cnt.get(cfg_res), "StagedAxioms.lean" in {p.name for p in lk_cnt})), ([(False, "DELTA_REFERENCES_GAMMA_OR_TARGET", "REJECTED"), (False, "DELTA_CONTAINS_NON_INIT_CONSTANT", "REJECTED")], (True, 1, 1, 1, False)))

if __name__ == "__main__":
    unittest.main()

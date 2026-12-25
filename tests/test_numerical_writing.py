# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""零脚本两级构造性计算验证规范（cae-numerical）与据实技术学术写作规范（cae-writing）独立单元测试套件。"""
from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l3_meta import charter_check, deploy, render

NUMERICAL_SKILL_DIR = REPO_ROOT / "template" / "skills" / "cae-numerical"
WRITING_SKILL_DIR = REPO_ROOT / "template" / "skills" / "cae-writing"
AXIOMS_SKILL_DIR = REPO_ROOT / "template" / "skills" / "cae-axioms"
VERIFICATION_BASELINE_MD = NUMERICAL_SKILL_DIR / "references" / "verification-baseline.md"

_RETIRED_PSEUDO_ENUMS: tuple[str, ...] = (
    "viscous_c0_" + "steep_layer",
    "inviscid_bv_" + "singular_surface",
    "NEEDS_PREMISE_" + "SELECTION",
    "DEGENERATE_SPAN_" + "NEEDS_SCALE",
    "post_step_clip_count" + " == 0",
    "grid_convergence_" + "only",
    "cross_operator_discrepancy_" + "bounded",
)


class TestNumericalAndWritingSpecifications(unittest.TestCase):
    def test_retired_numerical_runtime_and_fixtures_completely_absent(self) -> None:
        self.assertFalse((REPO_ROOT / "runtime" / "numerical").exists())
        self.assertFalse((REPO_ROOT / "tests" / "fixtures" / "numerical").exists())
        self.assertFalse((NUMERICAL_SKILL_DIR / "scripts").exists())
        self.assertFalse((NUMERICAL_SKILL_DIR / "references" / "vv-reference-and-premises.md").exists())
        self.assertTrue(VERIFICATION_BASELINE_MD.is_file())

    def test_skill_descriptions_under_240_chars_and_20_combo_deployed_rendering(self) -> None:
        neg_re = re.compile(r"(?:勿加载|切勿加载|严禁加载|无需加载|无需启用|不用于|不适用|勿在|Don't use|Do not use)")
        for skill_dir in (AXIOMS_SKILL_DIR, NUMERICAL_SKILL_DIR, WRITING_SKILL_DIR):
            skill_md = skill_dir / "SKILL.md"
            raw = skill_md.read_text(encoding="utf-8")
            desc = charter_check._extract_skill_frontmatter_description(raw)
            self.assertIsNotNone(desc, f"{skill_md} 缺少有效 YAML description")
            assert desc is not None
            self.assertLessEqual(len(desc), 240, f"{skill_dir.name} description 超出 240 字符: {len(desc)}")
            self.assertRegex(desc, neg_re, f"{skill_dir.name} description 缺少显式负向触发边界")

        # 校验 5 客户端 × 2 平台 × 2 部署模式（20 组合）渲染完整性与内部相对链接可解析性
        for runtime_only in (False, True):
            for plat in ("windows", "posix"):
                base = Path("D:/sim_ug") if plat == "windows" else Path("/opt/sim_ug")
                py_sim = "D:/Python314/python.exe" if plat == "windows" else "/opt/py314/bin/python3.14"
                sim_targets = deploy.ClientTargets(
                    antigravity=base / "agy" / "plugins" / "user-guard",
                    codex=base / "codex",
                    claude=base / "claude",
                    dsh=base / "dsh",
                    opencode=base / "opencode",
                )
                plan = deploy.build_install_plan(
                    REPO_ROOT,
                    sim_targets,
                    clients=list(deploy.ALL_CLIENTS),
                    python_exe=py_sim,
                    runtime_only=runtime_only,
                    no_zotero=True,
                    target_platform=plat,
                )
                for client in deploy.ALL_CLIENTS:
                    croot = getattr(sim_targets, client)
                    cfiles = {
                        p.relative_to(croot).as_posix(): raw
                        for p, raw in plan.writes.items()
                        if p.is_relative_to(croot)
                    }
                    num_rels = sorted(r for r in cfiles if r.startswith("skills/cae-numerical/"))
                    wrt_rels = sorted(r for r in cfiles if r.startswith("skills/cae-writing/"))
                    if runtime_only:
                        self.assertEqual(num_rels, [], f"{client}/{plat}/runtime_only 不得分发 cae-numerical")
                        self.assertEqual(wrt_rels, [], f"{client}/{plat}/runtime_only 不得分发 cae-writing")
                        continue

                    self.assertEqual(
                        num_rels,
                        [
                            "skills/cae-numerical/LICENSE",
                            "skills/cae-numerical/NOTICE",
                            "skills/cae-numerical/SKILL.md",
                            "skills/cae-numerical/references/verification-baseline.md",
                        ],
                        f"{client}/{plat}/full cae-numerical 打包集合异常",
                    )
                    self.assertGreaterEqual(len(wrt_rels), 9)
                    for rel in (*num_rels, *wrt_rels):
                        if not rel.endswith(".md"):
                            continue
                        txt = cfiles[rel].decode("utf-8")
                        self.assertIsNone(render._LEFTOVER_DIRECTIVE_RE.search(txt), f"{client}/{plat}/{rel}")
                        self.assertIsNone(render._LEFTOVER_PLACEHOLDER_RE.search(txt), f"{client}/{plat}/{rel}")
                        in_fence = False
                        parent_parts = list(Path(rel).parent.parts)
                        for md_ln in txt.splitlines():
                            if md_ln.strip().startswith(("```", "~~~")):
                                in_fence = not in_fence
                                continue
                            if in_fence:
                                continue
                            for m_lnk in charter_check._MD_INLINE_OR_CODE_RE.finditer(md_ln):
                                lnk_target = m_lnk.group(1) or m_lnk.group(2)
                                if not lnk_target or lnk_target.startswith(("http://", "https://", "mailto:", "file://", "conversation://", "#")):
                                    continue
                                path_raw, _, frag_raw = lnk_target.partition("#")
                                path_part = unquote(path_raw)
                                resolved_rel = rel
                                if path_part:
                                    norm_parts = list(parent_parts)
                                    for seg in path_part.split("/"):
                                        if not seg or seg == ".":
                                            continue
                                        if seg == "..":
                                            norm_parts.pop()
                                        else:
                                            norm_parts.append(seg)
                                    resolved_rel = "/".join(norm_parts)
                                    self.assertIn(
                                        resolved_rel,
                                        cfiles,
                                        f"分发态内部链接不可解析 ({client}/{plat}/{rel}) -> {lnk_target}",
                                    )
                                if frag_raw and resolved_rel.endswith(".md"):
                                    target_txt = cfiles[resolved_rel].decode("utf-8")
                                    dep_slugs = {
                                        charter_check._gfm_heading_slug(ln.lstrip("#").strip())
                                        for ln in target_txt.splitlines()
                                        if ln.startswith("#")
                                    }
                                    for am in re.finditer(r'<a\s+[^>]*?(?:id|name)="([^"]+)"', target_txt):
                                        dep_slugs.add(am.group(1).strip().lower())
                                    self.assertIn(
                                        unquote(frag_raw).strip().lower(),
                                        dep_slugs,
                                        f"分发态章节片段标识不可解析 ({client}/{plat}/{rel}) -> {lnk_target}",
                                    )

    def test_verification_baseline_two_tier_ordering_and_mathematical_rigor(self) -> None:
        txt = VERIFICATION_BASELINE_MD.read_text(encoding="utf-8")
        tier1_pos = txt.index("## 一、第一级：普适原问题终验、证据定界与全周期资源计量底线")
        tier2_pos = txt.index("## 二、第二级：按原问题实际附加数学结构条件触发的专项检验")
        self.assertLess(tier1_pos, tier2_pos, "verification-baseline.md 必须先陈述第一级普适底线、再陈述第二级附加结构检验")

        required_elements = (
            "Classical.choice",
            "IEEE 754",
            "未缩放原问题",
            r"d_L = u_{\mathrm{ref}} - u_L",
            r"\tau_\ell = (u_\ell - u_L) - d_L",
            r"\|u_\ell - u_L\| - \eta",
            r"\|q_{\mathrm{ref}} - q_0\|_w",
            r"T_{\mathrm{offline}}",
            r"T_{\mathrm{online}}",
            "N^*",
            "留出集",
            "最坏值",
            r"g_i(u) - \Delta_i^2 = 0",
            "LICQ",
            "充分约束规范",
            r"\sigma_{\min}(\tilde{G}_{\mathcal{A}_\varepsilon})",
            r"\sigma_{\max}(\tilde{G}_{\mathcal{A}_\varepsilon})",
            "f(u) = -u^2",
            "f(x, y) = x - y^2",
            "A = A^{\\mathsf{T}}",
            "S^{(k)}",
            "LDL^{\\mathsf{T}}",
            "H D + (H D)^{\\mathsf{T}} = B",
            r"\det \mathcal{J}(s_{k-1}) \cdot \det \mathcal{J}(s_k) < 0",
            r"\sup_{0 < h \le h_0}",
            r"u_{0,\alpha}",
            r"s_{0,\alpha}",
            r"\ell_\nu > 0",
            r"\ell_\nu \to 0^+",
        )
        for token in required_elements:
            self.assertIn(token, txt, f"verification-baseline.md 缺少关键数学判据或最小反例: {token}")

        for pseudo in _RETIRED_PSEUDO_ENUMS:
            self.assertNotIn(pseudo, txt, f"verification-baseline.md 残留已退役伪枚举标识符: {pseudo}")
        self.assertIsNone(render._LEFTOVER_PLACEHOLDER_RE.search(txt))

    def test_cae_writing_inbound_anchors_method_family_and_evidence_hierarchy(self) -> None:
        prose_txt = (WRITING_SKILL_DIR / "references" / "prose-baseline.md").read_text(encoding="utf-8")
        self.assertIn("方法族", prose_txt, "prose-baseline.md 应正面保留计算数学标准术语“方法族”说明")
        self.assertIn(
            "顶层概览与通用模板先陈述普适逻辑主线，不越级罗列具体学科名录与局部机制清单",
            prose_txt,
        )
        for line in prose_txt.splitlines():
            stripped = line.lstrip()
            if stripped.startswith("|") and stripped.count("|") >= 3:
                first_col = stripped.split("|")[1].strip()
                self.assertNotIn("方法族", first_col, "prose-baseline.md 禁用左栏不得封禁“方法族”")

        writing_skill_txt = (WRITING_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## 五项实战写作与数值评测准则", writing_skill_txt)
        self.assertIn("## 审写分离工作流与双轨核验", writing_skill_txt)
        self.assertIn("active_batch_id", writing_skill_txt)

        retired_tokens = (".lexlock.json", "cae_axioms.py slice", "audit-doc", "check-ir", "export-packet", *_RETIRED_PSEUDO_ENUMS)
        all_writing_mds = sorted(WRITING_SKILL_DIR.rglob("*.md"))
        self.assertEqual(len(all_writing_mds), 7)
        inbound_count = 0
        for md in all_writing_mds:
            txt = md.read_text(encoding="utf-8")
            rel = md.relative_to(REPO_ROOT).as_posix()
            for rtok in retired_tokens:
                self.assertNotIn(rtok, txt, f"{rel} 残留已退役标记: {rtok}")
            inbound_count += txt.count("../SKILL.md#五项实战写作与数值评测准则")
            inbound_count += txt.count("../SKILL.md#审写分离工作流与双轨核验")
        self.assertGreaterEqual(inbound_count, 15, f"体裁参考手册入站锚点引用计数异常: {inbound_count}")

        for ref_name in ("formal-report.md", "journal-en.md", "journal-zh.md", "monograph.md", "presubmission-and-rebuttal.md"):
            rtxt = (WRITING_SKILL_DIR / "references" / ref_name).read_text(encoding="utf-8")
            self.assertIn("../../cae-numerical/references/verification-baseline.md", rtxt, ref_name)
            self.assertIn("active_batch_id", rtxt, ref_name)

    def test_links_encoding_lf_and_terminology_hygiene_of_owned_files(self) -> None:
        owned_files = [
            *sorted(NUMERICAL_SKILL_DIR.rglob("*.md")),
            *sorted(WRITING_SKILL_DIR.rglob("*.md")),
            Path(__file__).resolve(),
        ]
        for path in owned_files:
            raw = path.read_bytes()
            rel = path.relative_to(REPO_ROOT).as_posix()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"{rel} 含 UTF-8 BOM")
            self.assertNotIn(b"\r", raw, f"{rel} 含 CR/CRLF 行尾")
            txt = raw.decode("utf-8")
            for label, pat in charter_check._PRIVACY_PATTERNS:
                self.assertIsNone(pat.search(txt), f"{rel} 命中隐私正则 {label}")
            if rel != "template/skills/cae-writing/references/prose-baseline.md" and not rel.startswith("tests/"):
                for word in charter_check._STAGGERED_C0_BANNED:
                    self.assertNotIn(word, txt, f"{rel} 命中禁用术语 {word}")
                for rtok in charter_check._RETIRED_TOKENS:
                    self.assertNotIn(rtok.lower(), txt.lower(), f"{rel} 命中已退役模块名 {rtok}")
        for md in [*sorted(NUMERICAL_SKILL_DIR.rglob("*.md")), *sorted(WRITING_SKILL_DIR.rglob("*.md"))]:
            rel = md.relative_to(REPO_ROOT).as_posix()
            txt = md.read_text(encoding="utf-8")
            in_fence = False
            for line in txt.splitlines():
                if line.strip().startswith(("```", "~~~")):
                    in_fence = not in_fence
                    continue
                if in_fence:
                    continue
                for m in charter_check._MD_INLINE_OR_CODE_RE.finditer(line):
                    raw_target = m.group(1) or m.group(2)
                    if not raw_target or raw_target.startswith(("http://", "https://", "mailto:", "file://", "conversation://")):
                        continue
                    path_part, _, frag = raw_target.partition("#")
                    resolved = (md.parent / unquote(path_part)).resolve() if path_part else md.resolve()
                    self.assertTrue(resolved.exists(), f"断裂链接 [{rel}] -> {raw_target}")
                    if frag and resolved.suffix.lower() == ".md":
                        anchors = charter_check._collect_md_anchors(resolved)
                        self.assertIn(unquote(frag).strip().lower(), anchors, f"断裂章节锚点 [{rel}] -> {raw_target}")


if __name__ == "__main__":
    unittest.main()

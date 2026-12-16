# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""受控术语词表结构摘要、上下位防污染、案例库、课题活档案审计及 Lean 4.36.0 内核重放单元测试。"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.axioms import cae_axioms, lexicon_engine, panorama

SKILL_ROOT = REPO_ROOT / "template" / "skills" / "cae-axioms"
LEXICON_DIR = SKILL_ROOT / "lexicon"
CASES_PATH = SKILL_ROOT / "cases" / "cases.jsonl"
LEAN_DIR = SKILL_ROOT / "lean"


def _make_valid_anchor_text(
    *,
    header: str = "---\nactive_batch_id: BATCH-2026-12-A\nlast_reorganized_at: 2026-12-15T18:00:00Z\n---",
    sec1: str = (
        "- 考察三维空间中 L^2 与 H^1 范数下的变分极小值原理问题（参见 §2.3 与式(3.1)）。\n"
        "- 选用有限区域广延量可加假设；界面交换通量与本构形式保留为待定项。\n"
        "- 会议约定时间 12:30 仅作记录示例，比值 1:2 与公式 Eq:1 不应误报为代码行号。"
    ),
    sec2: str = (
        "- 现役批次：`BATCH-2026-12-A`，主规范见 [课题规范](../docs/spec.md#top) 与 [中文说明](../docs/%E8%AF%B4%E6%98%8E.md)。\n"
        "- 断言 3 维空间中的范数非负，空间格式采用 4 阶多项式（第 2 节，2D/3D，rtol=1e-8，参考 CAE-L1-0001）。\n"
        "- 参考标准页面 https://example.org/docs 与行内代码 `[忽略链接](../docs/not_real.md)`。"
    ),
    sec3: str = (
        "- 局部坐标选图仅属于本层表示约定，不代表上位母理论存在障碍。\n"
        "> ## 引用块内伪标题不应破坏四节结构\n\n"
        "<!--\n## 多行注释内伪标题不应破坏四节结构\n-->\n\n"
        "```text\n## 围栏代码块内伪标题不应破坏四节结构\n```"
    ),
    sec4: str = "- 支线 R1（已否决）：弯曲约束流形上直接采用线性外推导致偏移，待提纯为通用反例。",
) -> str:
    return "\n".join([
        header,
        "",
        "# 示例课题活档案",
        "",
        "## 一、上位问题与核心建模假设",
        sec1,
        "",
        "## 二、现役数据批次与单源指针",
        sec2,
        "",
        "## 三、下位实现约定与表示边界",
        sec3,
        "",
        "## 四、已否决支线与待提纯反例",
        sec4,
        "",
    ])


class TestAxiomsLexiconAndLean(unittest.TestCase):
    def test_seed_lexicon_merkle_dag_and_closed_segmentation(self) -> None:
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        self.assertEqual(state["errors"], [])
        self.assertEqual(state["concept_count"], 42)
        self.assertEqual(state["active_count"], 38)
        self.assertEqual(state["rejected_count"], 4)
        self.assertIn("守恒", state["polysemy_terms"])
        self.assertIn("稳定", state["polysemy_terms"])

        by_name = {n["name_zh"]: n for n in state["nodes"]}
        closure = state["closure"]

        # L0 零具体算术载体，除 L1.Int 外全部有效概念对 L1.Int 零传递依赖
        int_cid = by_name["整数"]["cid"]
        for node in state["nodes"]:
            if node["layer"] == "L0":
                self.assertNotEqual(node["lean_binding"], "")
                self.assertFalse(node["lean_binding"].startswith("int_"), node)
            if node["cat"] != "X" and node["cid"] != int_cid:
                self.assertNotIn(int_cid, closure[node["cid"]]["upstream_cids"], node["name_zh"])

        # A-P0-01: L1.Region 仅导出 AbstractRegion，严禁引用 L2H PositiveVolumeRegion
        gen_lean = lexicon_engine.render_generated_lean(LEXICON_DIR)
        region_cid = by_name["空间区域"]["cid"]
        self.assertIn(f"abbrev Concept_{region_cid} (Pt : Type) : Type := CaeAxioms.Core.AbstractRegion Pt", gen_lean)
        self.assertNotIn(f"Concept_{region_cid} (V : Type)", gen_lean)

        # 离散解误差上界完全属于 L1 纯数学结论，零物理假设依赖
        err_cid = by_name["离散解误差上界"]["cid"]
        self.assertEqual(closure[err_cid]["inherited_hypotheses"], [])
        self.assertEqual(closure[err_cid]["inherited_unspecified"], [])

        # 相邻控制体界面通量抵消传递继承 2 条 H 假设与全部 3 项待定项
        flux_cid = by_name["相邻控制体界面通量抵消"]["cid"]
        self.assertEqual(
            {state["by_cid"][h]["name_zh"] for h in closure[flux_cid]["inherited_hypotheses"]},
            {"有限区域广延量可加假设", "正质量伽利略变换不变性假设"},
        )
        self.assertEqual(
            set(closure[flux_cid]["inherited_unspecified"]),
            {"界面交换通量表达式", "内部源项表达式", "界面应力与热流本构关系"},
        )

        # A-P0-02 & A-NEW-17 & A-P1-01: 受控定义与参数签名严格对齐 Lean 形式化陈述
        coercive = by_name["泛函误差强制转换条件"]
        self.assertEqual(
            [(p["name"], state["by_cid"][p["type_cid"]]["name_zh"]) for p in coercive["params"]],
            [("D", "集合"), ("phi", "泛函"), ("err", "泛函"), ("g", "映射"), ("u0", "状态"), ("u1", "状态")],
        )
        self.assertIn("u0属于D且u1属于D", coercive["def_zh"])
        self.assertIn("对任意u属于D满足u处err小于等于u处phi处g", coercive["def_zh"])

        antisym = by_name["反对称对偶项求和抵消恒等式"]
        self.assertEqual([p["name"] for p in antisym["params"]], ["a1", "a2", "f", "nf"])
        self.assertIn("f与nf之和与零元相等", antisym["def_zh"])
        self.assertIn("a1与f之和与a2与nf之和之和与a1与a2之和相等", antisym["def_zh"])

        m2o = by_name["多对一映射不可区分性"]
        self.assertEqual([p["name"] for p in m2o["params"]], ["f", "t", "p", "a", "b"])
        self.assertIn("a处t成立且非b处t成立", m2o["def_zh"])

        ma = by_name["同源有损表征多代理合取不可分性"]
        self.assertEqual([p["name"] for p in ma["params"]], ["I", "f", "P"])
        self.assertIn("存在q满足对任意x", ma["def_zh"])

        dq = by_name["复合假设观测失配归因非唯一性"]
        self.assertEqual([p["name"] for p in dq["params"]], ["B", "U", "S", "p", "c", "o"])
        self.assertIn("当u处U成立且a处S成立时u与a处p与o处c成立", dq["def_zh"])
        self.assertIn("若非u与a处p与o处c成立则u处U与a处S不同时成立", dq["def_zh"])

        # A-P0-03: 相变界面法向动量平衡假设显式编码 j*j、r2 加法逆元 nr2、密度差 dr 与括号化乘积平衡，且定理继承 3 条 H 假设
        phase_hyp = by_name["相变界面法向动量平衡假设"]
        self.assertIn("r2与nr2之和与零元相等", phase_hyp["def_zh"])
        self.assertIn("j与j之m与j2相等", phase_hyp["def_zh"])
        self.assertIn("p1与r2之m与j2与dr之m相等", phase_hyp["def_zh"])
        phase_cid = by_name["相变界面法向动量跳跃条件"]["cid"]
        self.assertEqual(
            {state["by_cid"][h]["name_zh"] for h in closure[phase_cid]["inherited_hypotheses"]},
            {"有限区域广延量可加假设", "正质量伽利略变换不变性假设", "相变界面法向动量平衡假设"},
        )

        # 篡改上游参数、循环偏序与非法 rank 类型（P2-03 不抛异常）
        with tempfile.TemporaryDirectory(prefix="test-axioms-tamper-") as tmp:
            tdir = Path(tmp)
            shutil.copy2(LEXICON_DIR / "grammar_core.json", tdir / "grammar_core.json")
            nodes = lexicon_engine.load_concepts_raw(LEXICON_DIR)

            # 1) 篡改某概念的 params 但保持旧 cid -> CID_HASH_MISMATCH
            mutated = json.loads(json.dumps(nodes))
            for n in mutated:
                if n["name_zh"] == "度量":
                    n["params"] = n["params"][:1]
                    break
            (tdir / "concepts.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in mutated) + "\n",
                encoding="utf-8",
            )
            bad_hash = lexicon_engine.verify_lexicon(tdir)
            self.assertFalse(bad_hash["ok"])
            self.assertTrue(any(e["code"] == "CID_HASH_MISMATCH" for e in bad_hash["errors"]), bad_hash["errors"])

            # 2) 同层后序引用（循环偏序）与未收录字词
            cyc = json.loads(json.dumps(nodes))
            l1_err_cid = by_name["离散解误差上界"]["cid"]
            for n in cyc:
                if n["name_zh"] == "泛函单步不增":
                    n["conditions"] = [l1_err_cid]
                    n["def_zh"] = "给定phi出现未收录词汇"
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
                    break
            (tdir / "concepts.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in cyc) + "\n",
                encoding="utf-8",
            )
            bad_cyc = lexicon_engine.verify_lexicon(tdir)
            self.assertFalse(bad_cyc["ok"])
            codes = {e["code"] for e in bad_cyc["errors"]}
            self.assertIn("DEPENDENCY_ORDER_VIOLATION", codes)
            self.assertIn("UNCLOSED_DEF_SEGMENT", codes)

            # 3) 非法字符串 rank 返回结构化错误而非抛出 ValueError (P2-03)
            bad_rank = json.loads(json.dumps(nodes))
            bad_rank[0]["rank"] = "bad"
            (tdir / "concepts.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in bad_rank) + "\n",
                encoding="utf-8",
            )
            res_rank = lexicon_engine.verify_lexicon(tdir)
            self.assertFalse(res_rank["ok"])
            self.assertIn("INVALID_RANK", {e["code"] for e in res_rank["errors"]})

    def test_l0_concrete_carrier_pollution_and_strict_binding_registry(self) -> None:
        nodes = lexicon_engine.load_concepts_raw(LEXICON_DIR)
        by_name = {n["name_zh"]: n for n in nodes}
        int_cid = by_name["整数"]["cid"]

        with tempfile.TemporaryDirectory(prefix="test-axioms-carrier-") as tmp:
            tdir = Path(tmp)
            shutil.copy2(LEXICON_DIR / "grammar_core.json", tdir / "grammar_core.json")

            def _write_and_verify(mut: list[dict[str, object]]) -> dict[str, object]:
                (tdir / "concepts.jsonl").write_text(
                    "\n".join(json.dumps(x, ensure_ascii=False) for x in mut) + "\n",
                    encoding="utf-8",
                )
                return lexicon_engine.verify_lexicon(tdir)

            # 1) L0 绑定 int_eq 触发 L0_CONCRETE_CARRIER_POLLUTION 与 UNKNOWN_LEAN_BINDING
            mut1 = json.loads(json.dumps(nodes))
            for n in mut1:
                if n["name_zh"] == "相等":
                    n["lean_binding"] = "int_eq"
                    break
            res1 = _write_and_verify(mut1)
            self.assertFalse(res1["ok"])
            codes1 = {e["code"] for e in res1["errors"]}
            self.assertIn("L0_CONCRETE_CARRIER_POLLUTION", codes1)
            self.assertIn("UNKNOWN_LEAN_BINDING", codes1)
            with self.assertRaises(ValueError):
                lexicon_engine.render_generated_lean(tdir)

            # 2) A-P1-06: 跨类与同签名四对绑定语义互换（L26↔27, L30↔31, L7↔8, L34↔36）均拦截
            swap_pairs = (
                ("相等", "div_free", "全称量词论域反变性", "thm_full_lifecycle_cost"),
                ("有限区域广延量可加假设", "hyp_galilean", "正质量伽利略变换不变性假设", "hyp_additive_region"),
                ("不可压缩流动简化假设", "hyp_measurable_eos", "可测状态方程与输运符号假设", "hyp_incompressible"),
                ("蕴涵", "poly_undetermined", "语义待定状态", "poly_entails"),
                ("多对一映射不可区分性", "thm_multi_agent_repr", "同源有损表征多代理合取不可分性", "thm_many_to_one"),
            )
            for name_a, bind_a, name_b, bind_b in swap_pairs:
                mut_swap = json.loads(json.dumps(nodes))
                for n in mut_swap:
                    if n["name_zh"] == name_a:
                        n["lean_binding"] = bind_a
                    elif n["name_zh"] == name_b:
                        n["lean_binding"] = bind_b
                res_swap = _write_and_verify(mut_swap)
                self.assertFalse(res_swap["ok"], (name_a, name_b))
                self.assertIn("LEAN_BINDING_SPEC_MISMATCH", {e["code"] for e in res_swap["errors"]}, (name_a, name_b))

            # 2b) A3-P0-01: 参数类型漂移（err.type_cid 改回度量）与受控结论反转（即使重算 CID）均被硬拦截
            metric_cid = by_name["度量"]["cid"]
            mut_ptype = json.loads(json.dumps(nodes))
            for n in mut_ptype:
                if n["name_zh"] == "泛函误差强制转换条件":
                    for p in n["params"]:
                        if p["name"] == "err":
                            p["type_cid"] = metric_cid
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
                    break
            res_ptype = _write_and_verify(mut_ptype)
            self.assertFalse(res_ptype["ok"])
            ptype_codes = {e["code"] for e in res_ptype["errors"]}
            self.assertIn("LEAN_BINDING_PARAM_TYPE_MISMATCH", ptype_codes)
            self.assertIn("LEAN_BINDING_STRUCTURE_MISMATCH", ptype_codes)

            mut_flip = json.loads(json.dumps(nodes))
            grammar_obj = lexicon_engine.load_grammar_core(LEXICON_DIR)
            for n in mut_flip:
                if n["name_zh"] == "泛函误差强制转换条件":
                    n["def_zh"] = n["def_zh"].replace("则u1处err小于等于u0处phi处g", "则u0处phi处g小于等于u1处err")
                    prior_map = {
                        o["name_zh"]: o["cid"]
                        for o in mut_flip
                        if o["cat"] != "X" and lexicon_engine.is_allowed_dependency(grammar_obj, n["layer"], n["rank"], o["layer"], o["rank"])
                    }
                    seg_toks, seg_err = lexicon_engine.segment_definition(n["def_zh"], n, prior_map, grammar_obj)
                    self.assertIsNone(seg_err)
                    n["def_tokens"] = seg_toks
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
                    break
            res_flip = _write_and_verify(mut_flip)
            self.assertFalse(res_flip["ok"])
            self.assertIn("LEAN_BINDING_STRUCTURE_MISMATCH", {e["code"] for e in res_flip["errors"]})

            # 2c) A3-P0-04: 缺失 cid/name_zh 或非数组 params=1 返回结构化错误而非 KeyError/TypeError
            for bad_mut_fn in (
                lambda row: row.pop("cid", None),
                lambda row: row.pop("name_zh", None),
                lambda row: row.__setitem__("params", 1),
            ):
                mut_bad = json.loads(json.dumps(nodes))
                bad_mut_fn(mut_bad[0])
                res_bad = _write_and_verify(mut_bad)
                self.assertFalse(res_bad["ok"])
                self.assertIn("INVALID_FIELD_TYPE", {e["code"] for e in res_bad["errors"]})

            # 3) A-P1-07: L1.Int 空白伪装与移至 L2H 均被拦截；L2E 原始概念 P 被拦截
            mut_disguise = json.loads(json.dumps(nodes))
            for n in mut_disguise:
                if n["name_zh"] == "整数":
                    n["seed_key"] = " L1.Int "
                    n["layer"] = "L2H"
                    n["rank"] = 99
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
                    break
            res_dis = _write_and_verify(mut_disguise)
            self.assertFalse(res_dis["ok"])
            dis_codes = {e["code"] for e in res_dis["errors"]}
            self.assertIn("INVALID_FIELD_WHITESPACE", dis_codes)
            self.assertIn("CATEGORY_LAYER_FORBIDDEN", dis_codes)

            # 4) 非 L1.Int 概念引用整数载体触发 CONCRETE_CARRIER_POLLUTION
            mut2 = json.loads(json.dumps(nodes))
            for n in mut2:
                if n["name_zh"] == "反对称对偶项求和抵消恒等式":
                    n["params"][0]["type_cid"] = int_cid
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
                    break
            res2 = _write_and_verify(mut2)
            self.assertFalse(res2["ok"])
            self.assertIn("CONCRETE_CARRIER_POLLUTION", {e["code"] for e in res2["errors"]})

            # 5) 未知 lean_binding 覆盖 P/D、H、T 绝不静默退化
            for target_name in ("集合", "有限区域广延量可加假设", "离散解误差上界"):
                mut3 = json.loads(json.dumps(nodes))
                for n in mut3:
                    if n["name_zh"] == target_name:
                        n["lean_binding"] = "unknown_binding_xyz"
                        break
                res3 = _write_and_verify(mut3)
                self.assertFalse(res3["ok"])
                self.assertIn("UNKNOWN_LEAN_BINDING", {e["code"] for e in res3["errors"]})
                with self.assertRaises(ValueError):
                    lexicon_engine.render_generated_lean(tdir)

            # 6) A-P1-08: 语法核心表注入非法层级名、删去 L3、破坏偏序或清空 L2H/L2E 分支隔离均直接报错
            orig_gram = json.loads((LEXICON_DIR / "grammar_core.json").read_text(encoding="utf-8"))
            gram_mutations = []
            g_inj = json.loads(json.dumps(orig_gram))
            g_inj["layers_order"]["L0 -/\naxiom evil : False"] = 0
            gram_mutations.append(g_inj)
            g_no_l3 = json.loads(json.dumps(orig_gram))
            del g_no_l3["layers_order"]["L3"]
            gram_mutations.append(g_no_l3)
            g_bad_ord = json.loads(json.dumps(orig_gram))
            g_bad_ord["layers_order"]["L0"] = 5
            gram_mutations.append(g_bad_ord)
            g_no_iso = json.loads(json.dumps(orig_gram))
            g_no_iso["disjoint_sibling_layers"] = []
            gram_mutations.append(g_no_iso)
            for bad_gram in gram_mutations:
                (tdir / "grammar_core.json").write_text(json.dumps(bad_gram, ensure_ascii=False), encoding="utf-8")
                with self.assertRaises(ValueError):
                    lexicon_engine.load_grammar_core(tdir)

    def test_upstream_l3_pollution_in_lexicon_and_cases(self) -> None:
        # A-P1-09 & A3-P0-02: CJK 相邻批次/提交哈希、URL 后紧邻中文或标点、/data/ 与 /srv/ 绝对路径、.ts 路径与非数组字符串字段均被检出，独立 https:// 不误报
        self.assertTrue(lexicon_engine._detect_upstream_l3_pollution("见batch-20260101结果"))
        self.assertTrue(lexicon_engine._detect_upstream_l3_pollution("参考https://example.org/spec，见batch-20261215结果"))
        self.assertTrue(lexicon_engine._detect_upstream_l3_pollution("参考https://example.org/spec，batch-20261215"))
        self.assertTrue(lexicon_engine._detect_upstream_l3_pollution("/data/run/file.dat"))
        self.assertTrue(lexicon_engine._detect_upstream_l3_pollution("/srv/project/runs/mesh.bin"))
        self.assertTrue(lexicon_engine._detect_upstream_l3_pollution("commit deadbeef已更新"))
        self.assertTrue(lexicon_engine._detect_upstream_l3_pollution("见 src/solver.ts 实现"))
        self.assertEqual(lexicon_engine._detect_upstream_l3_pollution("参考 https://example.org/spec?a=1&b=2#top"), [])

        nodes = lexicon_engine.load_concepts_raw(LEXICON_DIR)
        base_cases = [json.loads(line) for line in CASES_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
        with tempfile.TemporaryDirectory(prefix="test-axioms-l3-pollute-") as tmp:
            tdir = Path(tmp)
            shutil.copy2(LEXICON_DIR / "grammar_core.json", tdir / "grammar_core.json")

            mut_nodes = json.loads(json.dumps(nodes))
            for n in mut_nodes:
                if n["name_zh"] == "泛函单步不增":
                    n["non_sequitur"] = ["src/solver.py:42"]
                    break
            (tdir / "concepts.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in mut_nodes) + "\n",
                encoding="utf-8",
            )
            res_lex = lexicon_engine.verify_lexicon(tdir)
            self.assertFalse(res_lex["ok"])
            self.assertIn("UPSTREAM_L3_POLLUTION", {e["code"] for e in res_lex["errors"]})

            # A3-P0-02: aliases/non_sequitur 设为裸字符串 "batch-20261215" 不得退化为逐字遍历
            mut_str_alias = json.loads(json.dumps(nodes))
            mut_str_alias[0]["aliases"] = "batch-20261215"
            (tdir / "concepts.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in mut_str_alias) + "\n",
                encoding="utf-8",
            )
            res_str_alias = lexicon_engine.verify_lexicon(tdir)
            self.assertFalse(res_str_alias["ok"])
            str_codes = {e["code"] for e in res_str_alias["errors"]}
            self.assertIn("INVALID_FIELD_TYPE", str_codes)
            self.assertIn("UPSTREAM_L3_POLLUTION", str_codes)

            bad_cases = json.loads(json.dumps(base_cases))
            bad_cases[0]["provenance"] = "来自实验批次 batch_20261215_01 与 C:/demo/run.py"
            cpath = tdir / "cases.jsonl"
            cpath.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in bad_cases) + "\n",
                encoding="utf-8",
            )
            res_case = lexicon_engine.verify_cases(LEXICON_DIR, cpath, lean_dir=LEAN_DIR, include_local=False)
            self.assertFalse(res_case["ok"])
            self.assertIn("UPSTREAM_L3_POLLUTION", {e["code"] for e in res_case["errors"]})

    def test_positive_prose_audit_and_required_params(self) -> None:
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}
        prose = "合并相邻控制体时可获得分块收支抵消；配合离散逆稳定与相容截断界即可确保离散误差受控。"

        def span_of(substr: str) -> list[int]:
            idx = prose.index(substr)
            return [idx, idx + len(substr)]

        with tempfile.TemporaryDirectory(prefix="test-axioms-pos-") as tmp:
            doc = Path(tmp) / "draft.md"
            doc.write_text(prose, encoding="utf-8")
            doc_sha = hashlib.sha256(doc.read_bytes()).hexdigest()
            lock = Path(tmp) / "draft.lexlock.json"
            lock.write_text(
                json.dumps(
                    {
                        "doc_sha256": doc_sha,
                        "scope": {
                            "params": {
                                "K": "有限控制区域 Omega",
                                "d": "离散 L2 度量",
                                "g": "零点保零的单调增益映射",
                                "r": "局部截断残差",
                                "e": "离散解误差",
                                "b": "给定误差上界",
                            },
                            "hypotheses": [
                                by_name["有限区域广延量可加假设"],
                                by_name["正质量伽利略变换不变性假设"],
                            ],
                        },
                        "bindings": [
                            {"span": span_of("分块收支抵消"), "surface": "分块收支抵消", "cid": by_name["相邻控制体界面通量抵消"]},
                            {"span": span_of("离散逆稳定"), "surface": "离散逆稳定", "cid": by_name["离散算子逆有界性"]},
                            {"span": span_of("相容截断界"), "surface": "相容截断界", "cid": by_name["局部截断残差界"]},
                            {"span": span_of("离散误差受控"), "surface": "离散误差受控", "cid": by_name["离散解误差上界"]},
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            report = lexicon_engine.audit_document(LEXICON_DIR, doc, lock)
            self.assertTrue(report["ok"], report["violations"])
            self.assertEqual(report["violation_count"], 0)
            self.assertEqual(
                {h["name_zh"] for h in report["used_hypotheses"]},
                {"有限区域广延量可加假设", "正质量伽利略变换不变性假设"},
            )
            self.assertEqual(
                set(report["inherited_unspecified"]),
                {"界面交换通量表达式", "内部源项表达式", "界面应力与热流本构关系"},
            )
            err_entry = next(r for r in report["resolved"] if r["name_zh"] == "离散解误差上界")
            self.assertEqual(err_entry["inherited_hypotheses"], [])
            self.assertIn("## 前提假设与待定项核对表", report["audit_table_md"])

            # A-P1-18: 未提供参数、None/空串或空容器 []/{} 均报 MISSING_REQUIRED_PARAM，而数值 0 视为合法非空参数
            bare_doc = Path(tmp) / "bare.md"
            bare_doc.write_text("讨论相等与离散解误差上界。", encoding="utf-8")
            bare_rep = lexicon_engine.audit_document(LEXICON_DIR, bare_doc, None)
            self.assertFalse(bare_rep["ok"])
            self.assertIn("MISSING_REQUIRED_PARAM", {v["code"] for v in bare_rep["violations"]})

            empty_val_lock = Path(tmp) / "empty_val.lexlock.json"
            empty_val_lock.write_text(
                json.dumps({
                    "doc_sha256": hashlib.sha256(bare_doc.read_bytes()).hexdigest(),
                    "scope": {"params": {"a": [], "b": {}, "d": "  ", "g": [""], "e": 0}},
                    "bindings": [],
                }),
                encoding="utf-8",
            )
            empty_rep = lexicon_engine.audit_document(LEXICON_DIR, bare_doc, empty_val_lock)
            self.assertFalse(empty_rep["ok"])
            missing_params = {v["param"] for v in empty_rep["violations"] if v["code"] == "MISSING_REQUIRED_PARAM"}
            self.assertTrue({"a", "b", "d", "g"}.issubset(missing_params), missing_params)
            self.assertNotIn("e", missing_params)

    def test_negative_textbook_sentence_catches_all_nine_violations(self) -> None:
        bad_prose = "在低速下，显然可由母方程推出不可压缩无散规定与守恒，满足热力学熵非负且残差足够小即稳定。"
        with tempfile.TemporaryDirectory(prefix="test-axioms-neg-") as tmp:
            doc = Path(tmp) / "bad.md"
            doc.write_text(bad_prose, encoding="utf-8")
            report = lexicon_engine.audit_document(LEXICON_DIR, doc, None)
            self.assertFalse(report["ok"])
            self.assertEqual(report["violation_count"], 9, report["violations"])

            by_code: dict[str, list[dict[str, object]]] = {}
            for v in report["violations"]:
                by_code.setdefault(str(v["code"]), []).append(v)

            self.assertEqual(
                {v["term"] for v in by_code.get("BANNED_DEGREE_MODIFIER", [])},
                {"低速", "显然", "足够小"},
            )
            self.assertEqual(len(by_code.get("MISSING_REQUIRED_PREPOSITION_SLOT", [])), 1)
            self.assertEqual(by_code["MISSING_REQUIRED_PREPOSITION_SLOT"][0]["prep"], "IN_REGION")
            self.assertEqual(len(by_code.get("UNDECLARED_HYPOTHESIS", [])), 1)
            self.assertEqual(by_code["UNDECLARED_HYPOTHESIS"][0]["hypothesis_name"], "不可压缩流动简化假设")
            self.assertEqual(len(by_code.get("ILLEGAL_HYPOTHESIS_DERIVATION", [])), 1)
            self.assertEqual({v["term"] for v in by_code.get("REJECTED_CONCEPT_X", [])}, {"热力学熵"})
            self.assertEqual({v["term"] for v in by_code.get("UNDISAMBIGUATED_POLYSEMY", [])}, {"守恒", "稳定"})

    def test_omitted_polysemous_binding_and_slice_validation(self) -> None:
        sliced = lexicon_engine.slice_lexicon(
            LEXICON_DIR,
            "讨论相邻控制体界面通量抵消与热力学熵",
            cases_path=CASES_PATH,
            lean_dir=LEAN_DIR,
        )
        self.assertTrue(sliced["ok"], sliced)
        self.assertGreaterEqual(sliced["subgraph_count"], 5)
        self.assertEqual(sliced["rejected_hits"][0]["name_zh"], "热力学熵")
        self.assertIn("CAE-L2H-0003", {c["case_id"] for c in sliced["matched_cases"]})

        # A-P1-14: slice 对存在失效记录的 cases.local.jsonl 必须返回 ok=False 而非静默采纳
        with tempfile.TemporaryDirectory(prefix="test-axioms-slice-bad-") as tmp:
            tdir = Path(tmp)
            shutil.copy2(CASES_PATH, tdir / "cases.jsonl")
            (tdir / "cases.local.jsonl").write_text(
                json.dumps({
                    "schema": 1,
                    "case_id": "CAE-L1-0001",  # 重复 ID
                    "layer": "L1",
                    "kind": "positive",
                    "title": "坏本地记录",
                    "claim": "来自 src/bad.py",
                    "concept_cids": ["h_000000000000"],
                    "lean_theorems": ["CaeAxioms.Core.nonexistent"],
                    "missing_premises": [],
                    "repair": "",
                    "depends_on_cases": [],
                    "provenance": "local",
                }, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            bad_slice = lexicon_engine.slice_lexicon(
                LEXICON_DIR, "泛函单步不增", cases_path=tdir / "cases.jsonl", lean_dir=LEAN_DIR
            )
            self.assertFalse(bad_slice["ok"])
            self.assertTrue(bad_slice["errors"])

            # A-P1-14: 显式缺失 --cases 或缺失同级 lean/ 目录时 slice 必须 fail-closed 返回退出码 1
            missing_cases_slice = lexicon_engine.slice_lexicon(
                LEXICON_DIR, "泛函单步不增", cases_path=tdir / "no_such_cases.jsonl", lean_dir=LEAN_DIR
            )
            self.assertFalse(missing_cases_slice["ok"])
            self.assertIn("MISSING_CASES_FILE", {e["code"] for e in missing_cases_slice["errors"]})

            cli_miss_cases = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/axioms/cae_axioms.py"),
                 "slice", "--lexicon-dir", str(LEXICON_DIR), "--cases", str(tdir / "no_such_cases.jsonl"), "--query", "泛函单步不增"],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(cli_miss_cases.returncode, 1, cli_miss_cases.stdout + cli_miss_cases.stderr)

            iso_no_lean = tdir / "iso_slice_no_lean"
            shutil.copytree(LEXICON_DIR, iso_no_lean / "lexicon")
            shutil.copytree(SKILL_ROOT / "cases", iso_no_lean / "cases")
            cli_no_lean = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/axioms/cae_axioms.py"),
                 "slice", "--lexicon-dir", str(iso_no_lean / "lexicon"), "--query", "泛函单步不增"],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(cli_no_lean.returncode, 1, cli_no_lean.stdout + cli_no_lean.stderr)

            # A3-P0-05: 非法 UTF-8 的 Lean 源文件使 slice 与 verify-cases 返回结构化退出码 1（不抛 UnicodeDecodeError）
            bad_utf8_lean = iso_no_lean / "lean"
            bad_utf8_lean.mkdir()
            (bad_utf8_lean / "CoreSignatures.lean").write_bytes(b"\xff")
            cli_bad_lean = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/axioms/cae_axioms.py"),
                 "slice", "--lexicon-dir", str(iso_no_lean / "lexicon"), "--query", "泛函"],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(cli_bad_lean.returncode, 1, cli_bad_lean.stdout + cli_bad_lean.stderr)
            self.assertIn("INVALID_LEAN_SOURCE", {e["code"] for e in json.loads(cli_bad_lean.stdout)["errors"]})

        with tempfile.TemporaryDirectory(prefix="test-axioms-omit-") as tmp:
            doc = Path(tmp) / "omit.md"
            doc.write_text("该格式保持稳定并满足守恒。", encoding="utf-8")
            lock = Path(tmp) / "omit.lexlock.json"
            lock.write_text(
                json.dumps({"doc_sha256": hashlib.sha256(doc.read_bytes()).hexdigest(), "scope": {}, "bindings": []}),
                encoding="utf-8",
            )
            report = lexicon_engine.audit_document(LEXICON_DIR, doc, lock)
            self.assertFalse(report["ok"])
            poly_terms = {v["term"] for v in report["violations"] if v["code"] == "UNDISAMBIGUATED_POLYSEMY"}
            self.assertEqual(poly_terms, {"稳定", "守恒"})

    def test_cases_library_isolation_layers_local_pool_duplicates_and_extractor(self) -> None:
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        cid_of = {n["name_zh"]: n["cid"] for n in state["nodes"]}

        # P2-05: 基线计数测试显式隔离本地池
        res = lexicon_engine.verify_cases(LEXICON_DIR, CASES_PATH, lean_dir=LEAN_DIR, include_local=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["case_count"], 29)
        self.assertEqual(res["by_layer"], {"L0": 4, "L1": 10, "L2H": 6, "L2E": 9})
        self.assertEqual(res["warnings"], [])

        # 验证“熵稳定”不再作为无黏熵条件的整词拒绝别名（防止误伤离散二次熵耗散），同时保留“无黏熵条件”拒绝
        self.assertNotIn("熵稳定", state["rejected_surface_index"])
        self.assertIn("无黏熵条件", state["rejected_surface_index"])

        # P2-01, P2-3 & A-P0-03: CAE-L2E-0004 不含标定分离 CID；CAE-L1-0008 使用泛函而非二元度量；CAE-L2H-0006 绑定二次通量区分见证；CAE-L1-0010 绑定逐网格界不推网格族一致收敛反例
        by_case_id = {r["case_id"]: r for r in res["cases"]}
        self.assertNotIn(cid_of["标定数据与确认数据分离条件"], by_case_id["CAE-L2E-0004"]["concept_cids"])
        self.assertIn(cid_of["泛函"], by_case_id["CAE-L1-0008"]["concept_cids"])
        self.assertNotIn(cid_of["度量"], by_case_id["CAE-L1-0008"]["concept_cids"])
        self.assertIn(
            "CaeAxioms.Core.phase_change_pressure_jump_squared_flux_witness",
            by_case_id["CAE-L2H-0006"]["lean_theorems"],
        )
        self.assertIn(
            "CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence",
            by_case_id["CAE-L1-0010"]["lean_theorems"],
        )

        # B-P1-09 / P2-03: SKILL.md 遵循 sync -> status -> since 顺序并要求同步就绪且非截断方可推进水位
        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertLess(skill_md.index("{{HISTORY_CMD}} sync"), skill_md.index("{{HISTORY_CMD}} status"))
        self.assertLess(skill_md.index("{{HISTORY_CMD}} status"), skill_md.index("{{HISTORY_CMD}} since"))
        self.assertIn("status=ok", skill_md)

        base_rows = [json.loads(line) for line in CASES_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
        with tempfile.TemporaryDirectory(prefix="test-axioms-cases-bad-") as tmp:
            tdir = Path(tmp)
            tpath = tdir / "cases.jsonl"

            def _run_mutated(rows: list[dict[str, object]], *, lean_dir: Path | None = LEAN_DIR) -> dict[str, object]:
                tpath.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
                return lexicon_engine.verify_cases(LEXICON_DIR, tpath, lean_dir=lean_dir, include_local=False)

            # 1) 循环依赖
            cyc_rows = json.loads(json.dumps(base_rows))
            for r in cyc_rows:
                if r["case_id"] == "CAE-L1-0001":
                    r["depends_on_cases"] = ["CAE-L1-0002"]
            self.assertIn("CASE_DEPENDENCY_CYCLE", {str(e["code"]) for e in _run_mutated(cyc_rows)["errors"]})

            # 2) 动态查 CID：未知 CID、跨分支引用、未知定理、L0 越级绑定 L2H 定理 (A-P1-11)、L1 案例引用 L1.Int
            bad_rows = json.loads(json.dumps(base_rows))
            for r in bad_rows:
                if r["case_id"] == "CAE-L0-0001":
                    r["layer"] = "L0 "
                    r["depends_on_cases"] = ["CAE-L1-0001"]
                    r["lean_theorems"] = ["CaeAxioms.Core.phase_change_blocks_zero_pressure_jump"]
                elif r["case_id"] == "CAE-L1-0001":
                    r["concept_cids"] = ["h_000000000000", cid_of["有限区域广延量可加假设"], cid_of["整数"]]
                    r["lean_theorems"] = ["CaeAxioms.Core.nonexistent_theorem"]
                elif r["case_id"] == "CAE-L2H-0001":
                    r["concept_cids"] = [cid_of["多对一映射不可区分性"]]
            bad_codes = {str(e["code"]) for e in _run_mutated(bad_rows)["errors"]}
            for exp_code in (
                "INVALID_FIELD_WHITESPACE",
                "CASE_DEPENDENCY_LAYER_VIOLATION",
                "CASE_THEOREM_LAYER_VIOLATION",
                "UNKNOWN_CASE_CONCEPT_CID",
                "CASE_CONCEPT_LAYER_VIOLATION",
                "CONCRETE_CARRIER_POLLUTION",
                "UNKNOWN_CASE_LEAN_THEOREM",
            ):
                self.assertIn(exp_code, bad_codes, bad_codes)

            # 3) A-P1-10: 公共基线严禁包含 L3 记录或依赖本地记录
            l3_base = json.loads(json.dumps(base_rows))
            l3_base.append({
                "schema": 1,
                "case_id": "CAE-L3-0001",
                "layer": "L3",
                "kind": "positive",
                "title": "非法混入基线的 L3",
                "claim": "课题内部记录",
                "concept_cids": [cid_of["泛函单步不增"]],
                "lean_theorems": ["CaeAxioms.Core.sublevel_step_intro"],
                "missing_premises": [],
                "repair": "",
                "depends_on_cases": [],
                "provenance": "local",
            })
            self.assertIn("BASELINE_L3_FORBIDDEN", {str(e["code"]) for e in _run_mutated(l3_base)["errors"]})

            # 3b) P2-2: 零字节空 cases.jsonl 基线必须 fail-closed
            empty_cpath = tdir / "empty_cases.jsonl"
            empty_cpath.write_text("", encoding="utf-8")
            empty_res = lexicon_engine.verify_cases(LEXICON_DIR, empty_cpath, lean_dir=LEAN_DIR, include_local=False)
            self.assertFalse(empty_res["ok"])
            self.assertIn("EMPTY_CASES_BASELINE", {str(e["code"]) for e in empty_res["errors"]})

            # 4) A-P1-13: 缺失 lean/ 目录时 cae_axioms.py verify 必须失败（除非显式 --lexicon-only）
            iso_skill = tdir / "iso_skill"
            shutil.copytree(LEXICON_DIR, iso_skill / "lexicon")
            shutil.copytree(SKILL_ROOT / "cases", iso_skill / "cases")
            v_fail = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/axioms/cae_axioms.py"),
                 "verify", "--lexicon-dir", str(iso_skill / "lexicon")],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(v_fail.returncode, 1, v_fail.stdout + v_fail.stderr)
            v_lex_only = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/axioms/cae_axioms.py"),
                 "verify", "--lexicon-dir", str(iso_skill / "lexicon"), "--lexicon-only"],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(v_lex_only.returncode, 0, v_lex_only.stdout + v_lex_only.stderr)

            # 5) 联合核验本地池 + 跨文件重复 ID 不触发冗余元组告警 (P2-02) + 公共基线不得依赖本地记录 (A-P1-10)
            dep_local_base = json.loads(json.dumps(base_rows))
            dep_local_base[4]["depends_on_cases"] = ["CAE-L1-0098"]
            tpath.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in dep_local_base) + "\n", encoding="utf-8")
            local_path = tdir / "cases.local.jsonl"
            local_path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in [
                    {
                        "schema": 1, "case_id": "CAE-L1-0098", "layer": "L1", "kind": "positive",
                        "title": "本地抽象候选", "claim": "验证基线依赖本地池被拒。",
                        "concept_cids": [cid_of["泛函单步不增"]],
                        "lean_theorems": ["CaeAxioms.Core.sublevel_step_intro"],
                        "missing_premises": [], "repair": "", "depends_on_cases": [], "provenance": "local",
                    },
                    base_rows[0],  # 跨文件完全重复 ID + claim
                ]) + "\n",
                encoding="utf-8",
            )
            co_bad = lexicon_engine.verify_cases(LEXICON_DIR, tpath, lean_dir=LEAN_DIR)
            self.assertFalse(co_bad["ok"])
            co_codes = {str(e["code"]) for e in co_bad["errors"]}
            self.assertIn("BASELINE_DEPENDS_ON_LOCAL_CASE", co_codes)
            self.assertIn("DUPLICATE_CASE_ID", co_codes)
            self.assertIn("DUPLICATE_CASE_SIGNATURE", co_codes)
            self.assertEqual(co_bad["warnings"], [])  # 重复 ID/claim 不应额外发元组告警

            # 6) P2-02: f(x) vs fx、P vs p 以及小数点 1.2 vs 12 均保留区分；P2-03: depends_on_cases=1 与 1200 长链不崩溃
            self.assertNotEqual(lexicon_engine._normalize_claim_key("f(x)"), lexicon_engine._normalize_claim_key("fx"))
            self.assertNotEqual(lexicon_engine._normalize_claim_key("P 成立"), lexicon_engine._normalize_claim_key("p 成立"))
            self.assertNotEqual(lexicon_engine._normalize_claim_key("x = 1.2"), lexicon_engine._normalize_claim_key("x = 12"))
            self.assertEqual(lexicon_engine._normalize_claim_key("x = 1.2."), lexicon_engine._normalize_claim_key("x = 1.2"))
            bad_dep_type = json.loads(json.dumps(base_rows))
            bad_dep_type[0]["depends_on_cases"] = 1
            self.assertIn("INVALID_CASE_DEPENDS", {str(e["code"]) for e in _run_mutated(bad_dep_type)["errors"]})

            chain_rows = [
                {
                    "schema": 1,
                    "case_id": f"CAE-L1-{i:04d}",
                    "layer": "L1",
                    "kind": "positive",
                    "title": f"链条节点 {i}",
                    "claim": f"第 {i} 号无环依赖链节点独立陈述。",
                    "concept_cids": [cid_of["泛函单步不增"]],
                    "lean_theorems": ["CaeAxioms.Core.sublevel_step_intro"],
                    "missing_premises": [],
                    "repair": "",
                    "depends_on_cases": [f"CAE-L1-{i - 1:04d}"] if i > 1 else [],
                    "provenance": "迭代深度测试",
                }
                for i in range(1, 1205)
            ]
            chain_out = _run_mutated(chain_rows)
            self.assertTrue(chain_out["ok"], chain_out["errors"][:3])

            # 7) A-P1-11 & A-P1-12: Lean 提取器跨注释保持 private 可见性，且未在层级登记表登记的公开定理被硬拒
            mock_lean = tdir / "mock_lean"
            mock_lean.mkdir()
            (mock_lean / "CoreSignatures.lean").write_text(
                "\n".join([
                    "namespace N",
                    "section S",
                    "private",
                    "theorem hidden_priv : True := trivial",
                    "private",
                    "-- explanation",
                    "theorem hidden_after_comment : True := trivial",
                    "private",
                    "/-- doc comment -/",
                    "theorem hidden_after_doc : True := trivial",
                    'def s : String := "\ntheorem ghost_in_str : True := trivial\n"',
                    "end S",
                    "theorem Foo.bar : True := trivial",
                    "theorem abc' : True := trivial",
                    "end N",
                    "namespace CaeAxioms.Core",
                    "theorem unregistered_extra : True := trivial",
                    "end CaeAxioms.Core",
                ]),
                encoding="utf-8",
            )
            extracted = lexicon_engine.extract_lean_public_theorems(mock_lean)
            self.assertIn("N.Foo.bar", extracted)
            self.assertIn("N.abc'", extracted)
            self.assertNotIn("N.hidden_priv", extracted)
            self.assertNotIn("N.hidden_after_comment", extracted)
            self.assertNotIn("N.hidden_after_doc", extracted)
            self.assertNotIn("N.ghost_in_str", extracted)
            self.assertIn("CaeAxioms.Core.unregistered_extra", extracted)

            unreg_rows = [json.loads(json.dumps(base_rows[0]))]
            unreg_rows[0]["lean_theorems"] = ["CaeAxioms.Core.unregistered_extra"]
            unreg_res = _run_mutated(unreg_rows, lean_dir=mock_lean)
            self.assertFalse(unreg_res["ok"])
            self.assertIn("UNREGISTERED_CASE_LEAN_THEOREM", {str(e["code"]) for e in unreg_res["errors"]})

    def test_audit_project_anchors_valid_and_false_positive_guards(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-anchors-ok-") as tmp:
            repo = Path(tmp)
            (repo / "docs").mkdir()
            (repo / "docs" / "spec.md").write_text("# 课题单源规范\n", encoding="utf-8")
            (repo / "docs" / "说明.md").write_text("# 中文说明\n", encoding="utf-8")
            (repo / ".cae").mkdir()
            anchors = repo / ".cae" / "project_anchors.md"
            anchors.write_text(_make_valid_anchor_text(), encoding="utf-8")

            res = lexicon_engine.audit_project_anchors(anchors, repo_root=repo, lexicon_dir=LEXICON_DIR)
            self.assertTrue(res["ok"], res["violations"])
            self.assertEqual(res["violation_count"], 0)
            self.assertEqual(res["checked_links"], ["../docs/spec.md#top", "../docs/%E8%AF%B4%E6%98%8E.md"])

            proc = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8",
                    str(REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py"),
                    "audit-anchors", "--file", str(anchors), "--repo-root", str(repo),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(json.loads(proc.stdout)["ok"])

            # 回归校验 docs/workflow-guide.md 官方四节模板原样通过 audit-anchors（A-P1-24 / P2-05）
            wg_text = (REPO_ROOT / "docs" / "workflow-guide.md").read_text(encoding="utf-8-sig")
            import re as _re
            m_tpl = _re.search(r"```markdown\n(---\nactive_batch_id:[\s\S]*?)```", wg_text)
            self.assertIsNotNone(m_tpl, "docs/workflow-guide.md 缺少标准四节模板")
            tpl_body = m_tpl.group(1) if m_tpl else ""
            tpl_repo = Path(tmp) / "official_tpl_repo"
            (tpl_repo / ".cae").mkdir(parents=True)
            for lm in _re.finditer(r"\]\((\.\./[^)#\s]+)", tpl_body):
                target_stub = (tpl_repo / ".cae" / lm.group(1)).resolve()
                target_stub.parent.mkdir(parents=True, exist_ok=True)
                target_stub.write_text("# stub\n", encoding="utf-8")
            tpl_anchor = tpl_repo / ".cae" / "project_anchors.md"
            tpl_anchor.write_text(tpl_body, encoding="utf-8")
            tpl_res = lexicon_engine.audit_project_anchors(tpl_anchor, repo_root=tpl_repo, lexicon_dir=LEXICON_DIR)
            self.assertTrue(tpl_res["ok"], tpl_res["violations"])
            self.assertEqual(tpl_res["violation_count"], 0)

    def test_audit_project_anchors_isolated_single_violation_regressions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-anchors-iso-") as tmp:
            outer = Path(tmp)
            (outer / "secret.txt").write_text("outside", encoding="utf-8")
            repo = outer / "project_repo"
            (repo / "docs").mkdir(parents=True)
            (repo / "docs" / "spec.md").write_text("# spec\n", encoding="utf-8")
            (repo / "docs" / "说明.md").write_text("# cn\n", encoding="utf-8")
            (repo / ".cae").mkdir()

            def _audit_case(text: str, fname: str = "project_anchors.md") -> set[str]:
                p = repo / ".cae" / fname
                p.write_text(text, encoding="utf-8")
                out = lexicon_engine.audit_project_anchors(p, repo_root=repo, lexicon_dir=LEXICON_DIR)
                self.assertFalse(out["ok"], f"Expected failure for {fname}")
                return {str(v["code"]) for v in out["violations"]}

            # A-P1-19: 非法时区分钟、无时区时间与纯日期均被拒绝
            for bad_ts in ("2026-12-15T18:00:00+08:60", "2026-12-15T18:00:00-03:99", "2026-12-15T18:00:00", "2026-12-15", "2026-02-30T00:00:00Z"):
                codes = _audit_case(_make_valid_anchor_text(header=f"---\nactive_batch_id: BATCH-2026-12-A\nlast_reorganized_at: {bad_ts}\n---"))
                self.assertIn("ANCHOR_INVALID_METADATA_VALUE", codes, bad_ts)

            # A-P1-20: 缺失起止 ---、正文外泄元数据、额外头部键、非标量 []、B1 匹配 B10/#B1/B1.1 均被拒绝
            self.assertIn("ANCHOR_MISSING_FRONTMATTER", _audit_case(
                _make_valid_anchor_text(header="active_batch_id: BATCH-2026-12-A\nlast_reorganized_at: 2026-12-15T18:00:00Z")
            ))
            out_meta_codes = _audit_case(
                _make_valid_anchor_text(header="---\nactive_batch_id: BATCH-2026-12-A\n---\nlast_reorganized_at: 2026-12-15T18:00:00Z")
            )
            self.assertIn("ANCHOR_METADATA_OUTSIDE_FRONTMATTER", out_meta_codes)
            self.assertIn("ANCHOR_MISSING_METADATA", out_meta_codes)
            self.assertIn("ANCHOR_UNKNOWN_METADATA_KEY", _audit_case(
                _make_valid_anchor_text(header="---\nactive_batch_id: BATCH-2026-12-A\nlast_reorganized_at: 2026-12-15T18:00:00Z\nextra: 1\n---")
            ))
            self.assertIn("ANCHOR_INVALID_METADATA_VALUE", _audit_case(
                _make_valid_anchor_text(header="---\nactive_batch_id: []\nlast_reorganized_at: 2026-12-15T18:00:00Z\n---")
            ))
            for bad_b2 in (
                "- 现役批次：`B10`，见 [规范](../docs/spec.md)。",
                "- 现役批次：`B10`，见 [old](../docs/spec.md#B1)。",
                "- 现役批次：`B1.1`，见 [规范](../docs/spec.md)。",
                "- 现役批次 B10 [规范][B1]\n\n[B1]: ../docs/spec.md",
                "- 现役批次 B10 [规范](../docs/spec.md) #B1",
            ):
                self.assertIn("ANCHOR_BATCH_ID_NOT_IN_SEC2", _audit_case(
                    _make_valid_anchor_text(
                        header="---\nactive_batch_id: B1\nlast_reorganized_at: 2026-12-15T18:00:00Z\n---",
                        sec2=bad_b2,
                    )
                ), bad_b2)

            # A-P1-21: 长围栏 ~~~~ 嵌套 ~~~、两空格缩进第五节标题与行内代码 `<!--` 企图隐藏第五节均被拦截
            long_fence_sec2 = (
                "- 现役批次：`BATCH-2026-12-A`，见 [规范](../docs/spec.md)。\n"
                "~~~~\n~~~\n~~~~\n"
                "- [隐藏越界](../../secret.txt)"
            )
            self.assertIn("ANCHOR_SEC2_LINK_ESCAPES_ROOT", _audit_case(_make_valid_anchor_text(sec2=long_fence_sec2)))
            self.assertIn("ANCHOR_SECTION_STRUCTURE_INVALID", _audit_case(
                _make_valid_anchor_text(sec4="- 已否决。\n\n  ## 五、隐蔽附加节\n- 内容")
            ))
            self.assertIn("ANCHOR_SECTION_STRUCTURE_INVALID", _audit_case(
                _make_valid_anchor_text(sec3="- 正常。\n- 代码 `<!--` 中的符号。\n## 五、越界\n<!-- -->")
            ))

            # A-P1-22: 单引号/括号标题链接、跨行内联链接、尖括号链接、引用式/简写引用式越界与双反引号伪指针均被拦截
            for bad_link_line in (
                "- 现役批次：`BATCH-2026-12-A`，[规范](../docs/spec.md)，[逃逸](../../secret.txt 'title')",
                "- 现役批次：`BATCH-2026-12-A`，[规范](../docs/spec.md)，[补充](../../secret.txt (title))",
                "- 现役批次：`BATCH-2026-12-A`，[规范](../docs/spec.md)，[补充](\n../../secret.txt\n)",
                "- 现役批次：`BATCH-2026-12-A`，[规范](../docs/spec.md)，[逃逸](<../../secret.txt>)",
                "- 现役批次：`BATCH-2026-12-A`，[规范](../docs/spec.md)，[逃逸][r]\n\n[r]: ../../secret.txt",
            ):
                self.assertIn("ANCHOR_SEC2_LINK_ESCAPES_ROOT", _audit_case(_make_valid_anchor_text(sec2=bad_link_line)), bad_link_line)
            self.assertIn("ANCHOR_SEC2_LINK_ESCAPES_ROOT", _audit_case(
                _make_valid_anchor_text(
                    sec2="- 现役批次：`BATCH-2026-12-A`，[规范](../docs/spec.md)，[hidden]。",
                    sec4="- 已否决。\n\n[hidden]: ../../secret.txt",
                )
            ))
            self.assertIn("ANCHOR_SEC2_NO_FILE_POINTER", _audit_case(
                _make_valid_anchor_text(sec2="- 现役批次：`BATCH-2026-12-A`，行内伪链接 ``[伪指针](../docs/spec.md)``。")
            ))
            # A3-P0-07: 4 空格/Tab 缩进代码块内的链接不得充当唯一有效文件指针
            for ind_code_sec2 in (
                "BATCH-2026-12-A\n\n    [规范](../docs/spec.md)",
                "BATCH-2026-12-A\n\n\t[规范](../docs/spec.md)",
            ):
                self.assertIn("ANCHOR_SEC2_NO_FILE_POINTER", _audit_case(_make_valid_anchor_text(sec2=ind_code_sec2)), ind_code_sec2)
            self.assertIn("ANCHOR_SEC2_LINK_NOT_FILE", _audit_case(
                _make_valid_anchor_text(sec2="- 现役批次：`BATCH-2026-12-A`，仅目录 [当前](.)。")
            ))
            self.assertIn("ANCHOR_SEC2_NO_FILE_POINTER", _audit_case(
                _make_valid_anchor_text(sec2="- 现役批次：`BATCH-2026-12-A`，暂无任何相对文件链接。")
            ))

            # A-P1-23: 活档案位于 repo_root 外时直接拒绝，不读取内容
            outside_anchor = outer / "outside_anchor.md"
            outside_anchor.write_text(_make_valid_anchor_text(), encoding="utf-8")
            out_res = lexicon_engine.audit_project_anchors(outside_anchor, repo_root=repo, lexicon_dir=LEXICON_DIR)
            self.assertFalse(out_res["ok"])
            self.assertEqual([v["code"] for v in out_res["violations"]], ["ANCHOR_FILE_OUTSIDE_REPO_ROOT"])

            # A-P1-24: 第一节中文句号 CLI、./solver --tol、CJK 紧邻路径、glob、中文具体载体均被拦截
            for bad_cli in ("- 执行：python run.py 复现。", "- 执行。python run.py", "- 使用 ./solver --tol=1e-6 运行。"):
                self.assertIn("ANCHOR_SEC1_CLI_COMMAND", _audit_case(_make_valid_anchor_text(sec1=bad_cli)), bad_cli)
            for bad_path in ("- 见求解器.py:42 与 src/solver.py。", "- 参考src/solver.py实现。", "- 覆盖 src/*.py 模块。"):
                self.assertIn("ANCHOR_SEC1_CODE_LINE_CITATION", _audit_case(_make_valid_anchor_text(sec1=bad_path)), bad_path)
            for bad_carrier in ("- 所有上位载体限定为 Int 或 Bool。", "- 所有上位载体限定为整数。"):
                self.assertIn("ANCHOR_SEC1_CONCRETE_CARRIER", _audit_case(_make_valid_anchor_text(sec1=bad_carrier)), bad_carrier)

            # A-P1-25a, A-P1-25b & P2-1: 易老化计数（含正文强调标记）、加粗表格数字、头部注释/HTML 注释/围栏内绝对路径与 TODO 均被拦截
            for bad_cnt in (
                "123 个单元测试通过", "断言条数为 123", "tests: 12", "加速比 6.2 倍",
                "断言 12 条", "累计完成123个单元测试", "测试通过 123 项", "加速比 6.2×",
                "测试通过 **89** 项", "加速比 **6.2×**",
            ):
                self.assertIn("ANCHOR_SEC2_VOLATILE_COUNT", _audit_case(
                    _make_valid_anchor_text(sec2=f"- 现役批次：`BATCH-2026-12-A`，见 [规范](../docs/spec.md)，{bad_cnt}。")
                ), bad_cnt)
            self.assertIn("ANCHOR_SEC2_VOLATILE_COUNT", _audit_case(
                _make_valid_anchor_text(sec2="- 现役批次：`BATCH-2026-12-A`，见 [规范](../docs/spec.md)。\n\n| 指标 | 数值 |\n| --- | --- |\n| 单元测试 | 89 |")
            ))
            self.assertIn("ANCHOR_SEC2_VOLATILE_COUNT", _audit_case(
                _make_valid_anchor_text(sec2="- 现役批次：`BATCH-2026-12-A`，见 [规范](../docs/spec.md)。\n\n| 测试数 | 备注 |\n| --- | --- |\n| **89** | 批次 |")
            ))
            # 正向防误报：多位数维数（32 维）不误判为易老化断言计数
            pos_32d = repo / ".cae" / "pos_32d.md"
            pos_32d.write_text(
                _make_valid_anchor_text(sec2="- 现役批次：`BATCH-2026-12-A`，断言 32 维空间范数非负，见 [规范](../docs/spec.md)。"),
                encoding="utf-8",
            )
            self.assertTrue(lexicon_engine.audit_project_anchors(pos_32d, repo_root=repo, lexicon_dir=LEXICON_DIR)["ok"])

            fence_leak_codes = _audit_case(
                _make_valid_anchor_text(sec3="- 本层约定。\n\n```text\n/data/run/file.dat\nTODO: fix\n```")
            )
            self.assertIn("ANCHOR_LOCAL_ABSOLUTE_PATH", fence_leak_codes)
            self.assertIn("ANCHOR_UNRESOLVED_PLACEHOLDER", fence_leak_codes)
            fm_leak_codes = _audit_case(
                _make_valid_anchor_text(header="---\n# /tmp/path.txt TODO\nactive_batch_id: BATCH-2026-12-A\nlast_reorganized_at: 2026-12-15T18:00:00Z\n---")
            )
            self.assertIn("ANCHOR_LOCAL_ABSOLUTE_PATH", fm_leak_codes)
            self.assertIn("ANCHOR_UNRESOLVED_PLACEHOLDER", fm_leak_codes)
            html_leak_codes = _audit_case(
                _make_valid_anchor_text(sec3="- 正常。\n<!-- /tmp/s.dat TODO \u5b88\u536b -->")
            )
            self.assertIn("ANCHOR_LOCAL_ABSOLUTE_PATH", html_leak_codes)
            self.assertIn("ANCHOR_UNRESOLVED_PLACEHOLDER", html_leak_codes)
            self.assertIn("ANCHOR_BANNED_TERM", html_leak_codes)
            self.assertIn("ANCHOR_STACKED_PATCH_HEADING", _audit_case(
                _make_valid_anchor_text(sec3="- 本层约定。\n\n### 补充更新\n- 碎片。")
            ))

    def test_lean_version_mismatch_and_malformed_kernel_json_rejected(self) -> None:
        # A-P1-17: 拒绝候选版本、扩展版本与错误版本
        with tempfile.TemporaryDirectory(prefix="test-lean-ver-") as tmp:
            for fake_ver in (
                "Lean (version 4.19.0, fake)",
                "Lean (version 14.36.0, fake)",
                "Lean (version 4.36.0-rc1, fake)",
                "Lean (version 4.36.0-rc1), expected 4.36.0",
                "expected version 4.36.0, Lean (version 4.36.0-rc1)",
                "Lean (version 4.36.0.1, fake)",
            ):
                fake_lean = Path(tmp) / ("fake_lean.cmd" if os.name == "nt" else "fake_lean")
                if os.name == "nt":
                    fake_lean.write_text(f"@echo {fake_ver}\r\n", encoding="utf-8")
                else:
                    fake_lean.write_text(f"#!/bin/sh\necho '{fake_ver}'\n", encoding="utf-8")
                    fake_lean.chmod(0o755)
                res = cae_axioms.run_lean_kernel_audit(LEAN_DIR, LEXICON_DIR, run_lean=True, lean_cmd=str(fake_lean))
                self.assertFalse(res["ok"], fake_ver)
                self.assertIn("4.36.0", res["error"])

        # A-P1-17: 拒绝非法与自相矛盾的 KernelAudit JSON 结构（含 extern_decls/sorryAx/缺失 vacuous_decls/计数不符）
        def _valid_mod(name: str) -> dict[str, object]:
            imps = ["Init"] if name == "CoreSignatures" else ["Init", "CoreSignatures"]
            return {
                "mode": "audit", "ok": True, "module": name,
                "header_imports": imps, "header_errors": [], "module_imports": imps,
                "imports_match": True, "imports_allowed": True,
                "constant_count": 10, "theorem_count": 1, "theorem_names": ["t1"],
                "replay_ok": True, "replay_error": "",
                "axiom_decls": [], "opaque_decls": [], "unsafe_decls": [],
                "implemented_by_decls": [], "extern_decls": [], "csimp_decls": [],
                "init_decls": [], "implicit_binder_decls": [], "vacuous_decls": [],
                "all_axioms": ["propext"], "inductives": ["S"], "nonempty_targets": ["S:t1"],
            }

        good_report = {"mode": "audit-batch", "ok": True, "modules": [_valid_mod("CoreSignatures"), _valid_mod("GeneratedLexicon")]}
        self.assertEqual(cae_axioms._validate_kernel_audit_report(good_report), (True, ""))

        contradictory_cases = []
        for field_name, bad_val in (
            ("extern_decls", ["unapproved"]),
            ("all_axioms", ["sorryAx"]),
            ("theorem_count", 2),
            ("header_errors", ["err"]),
            ("nonempty_targets", []),
        ):
            r = json.loads(json.dumps(good_report))
            r["modules"][0][field_name] = bad_val
            contradictory_cases.append(r)
        r_no_vac = json.loads(json.dumps(good_report))
        del r_no_vac["modules"][0]["vacuous_decls"]
        contradictory_cases.append(r_no_vac)
        # A3-P0-03: 拒绝虚假 Nonempty 见证定理名（不存在于 theorem_names 或空见证名）
        for bad_targets in (["S:ghost"], ["S:"], ["S"]):
            r_ghost = json.loads(json.dumps(good_report))
            r_ghost["modules"][0]["theorem_count"] = 0
            r_ghost["modules"][0]["theorem_names"] = []
            r_ghost["modules"][0]["nonempty_targets"] = bad_targets
            contradictory_cases.append(r_ghost)

        for bad_payload in (
            [],
            {"mode": "audit-batch", "ok": "false", "modules": []},
            {"mode": "audit-batch", "ok": True, "modules": []},
            {"mode": "audit-batch", "ok": True, "modules": [{"module": "CoreSignatures", "ok": False}]},
            *contradictory_cases,
        ):
            ok_schema, _ = cae_axioms._validate_kernel_audit_report(bad_payload)
            self.assertFalse(ok_schema, bad_payload)

    def test_real_lean_436_kernel_audit_and_hardened_rejections(self) -> None:
        static_res = cae_axioms.run_lean_kernel_audit(LEAN_DIR, LEXICON_DIR, run_lean=False)
        self.assertTrue(static_res["ok"], static_res)

        lean_exe = cae_axioms.find_lean_executable()
        self.assertIsNotNone(lean_exe, "测试环境必须安装固定版本 Lean 4.36.0 编译器")

        live_res = cae_axioms.run_lean_kernel_audit(LEAN_DIR, LEXICON_DIR, run_lean=True, lean_cmd=lean_exe or "")
        self.assertTrue(live_res["ok"], live_res)
        self.assertEqual(live_res["audit_returncode"], 0)
        self.assertIn("4.36.0", live_res["lean_version"])
        mods_by_name = {m["module"]: m for m in live_res["kernel_report"]["modules"]}
        self.assertEqual(mods_by_name["CoreSignatures"]["theorem_count"], 47)
        self.assertEqual(mods_by_name["GeneratedLexicon"]["theorem_count"], 17)
        # A-P1-11: CoreSignatures 全部公开定理 100% 登记于 CORE_THEOREM_LAYERS
        self.assertEqual(
            set(mods_by_name["CoreSignatures"]["theorem_names"]),
            set(lexicon_engine.CORE_THEOREM_LAYERS.keys()),
        )
        self.assertIn(
            "CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence",
            mods_by_name["CoreSignatures"]["theorem_names"],
        )
        self.assertIn(
            "CaeAxioms.Core.phase_change_pressure_jump_squared_flux_witness",
            mods_by_name["CoreSignatures"]["theorem_names"],
        )
        for mod in live_res["kernel_report"]["modules"]:
            self.assertTrue(mod["ok"], mod)
            self.assertTrue(mod["replay_ok"], mod)
            self.assertTrue(mod["imports_allowed"], mod)
            self.assertEqual(mod["axiom_decls"], [], mod)
            self.assertEqual(mod["implicit_binder_decls"], [], mod)
            self.assertEqual(mod["vacuous_decls"], [], mod)
            leaked_proofs = [t for t in mod["theorem_names"] if "._proof_" in t or ".proof_" in t]
            self.assertEqual(leaked_proofs, [], leaked_proofs)

        # 加固后的 KernelAudit.lean 对七类绕过手段全部返回退出码 2
        libdir = subprocess.check_output([str(lean_exe), "--print-libdir"], text=True, encoding="utf-8").strip()
        with tempfile.TemporaryDirectory(prefix="test-lean-hardened-") as tmp:
            tdir = Path(tmp)
            shutil.copy2(LEAN_DIR / "KernelAudit.lean", tdir / "KernelAudit.lean")
            env = dict(os.environ)
            lean_bin_dir = str(Path(str(lean_exe)).resolve().parent)
            env["PATH"] = f"{lean_bin_dir}{os.pathsep}{env.get('PATH', '')}"
            env["LEAN_PATH"] = f"{tdir}{os.pathsep}{libdir}"

            def _compile_and_audit(mod_name: str, source: str) -> tuple[int, dict[str, object]]:
                lean_file = tdir / f"{mod_name}.lean"
                lean_file.write_text(source, encoding="utf-8")
                comp = subprocess.run(
                    [str(lean_exe), "-o", str(tdir / f"{mod_name}.olean"), str(lean_file)],
                    cwd=tdir, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
                )
                self.assertEqual(comp.returncode, 0, comp.stdout + comp.stderr)
                audit = subprocess.run(
                    [str(lean_exe), "--run", str(tdir / "KernelAudit.lean"), "audit", mod_name, str(lean_file)],
                    cwd=tdir, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
                )
                return audit.returncode, json.loads(audit.stdout.strip())

            # 1) 定理隐式参数 {α : Type}
            rc_a, out_a = _compile_and_audit(
                "BadImplicit",
                "set_option autoImplicit false\ntheorem bad_implicit {α : Type} (x : α) (y : α) (h : x = y) : y = x := Eq.symm h\n",
            )
            self.assertEqual(rc_a, 2, out_a)
            self.assertIn("bad_implicit", out_a["implicit_binder_decls"])

            # 2) structure 字段内部隐式参数 (.ctorInfo)
            rc_b, out_b = _compile_and_audit(
                "BadStructField",
                "\n".join([
                    "set_option autoImplicit false",
                    "structure BadField (α : Type) where",
                    "  f : ∀ {x : α}, x = x",
                    "theorem badField_nonempty : Nonempty (BadField Int) := ⟨{ f := rfl }⟩",
                    "",
                ]),
            )
            self.assertEqual(rc_b, 2, out_b)
            self.assertIn("BadField.mk", out_b["implicit_binder_decls"])

            # 3) app 内部隐式参数
            rc_c, out_c = _compile_and_audit(
                "BadAppImplicit",
                "set_option autoImplicit false\ntheorem bad_app_implicit : Nonempty (∀ {x : Prop}, x → x) := ⟨fun h => h⟩\n",
            )
            self.assertEqual(rc_c, 2, out_c)
            self.assertIn("bad_app_implicit", out_c["implicit_binder_decls"])

            # 4) A-P1-15: def 定义体 (d.value) 藏匿隐式参数
            rc_d, out_d = _compile_and_audit(
                "BadDefValueImplicit",
                "set_option autoImplicit false\ndef sneaky_prop : Prop := ∀ {x : Prop}, x → x\n",
            )
            self.assertEqual(rc_d, 2, out_d)
            self.assertIn("sneaky_prop", out_d["implicit_binder_decls"])

            # 5) A-P1-16: 反身等式 x = x 与 False ∧ P 退化定理被拦截
            rc_v1, out_v1 = _compile_and_audit(
                "BadReflVacuous",
                "set_option autoImplicit false\ntheorem bad_refl (x : Int) : x = x := rfl\n",
            )
            self.assertEqual(rc_v1, 2, out_v1)
            self.assertIn("bad_refl", out_v1["vacuous_decls"])

            rc_v2, out_v2 = _compile_and_audit(
                "BadFalseAndVacuous",
                "set_option autoImplicit false\ntheorem bad_false_and (P : Prop) (Q : Prop) (h : False ∧ P) : Q := False.elim h.1\n",
            )
            self.assertEqual(rc_v2, 2, out_v2)
            self.assertIn("bad_false_and", out_v2["vacuous_decls"])

            rc_v3, out_v3 = _compile_and_audit(
                "BadConjContraVacuous",
                "set_option autoImplicit false\ntheorem bad_conj_contra (P : Prop) (Q : Prop) (h : P ∧ ¬ P) : Q := False.elim (h.2 h.1)\n",
            )
            self.assertEqual(rc_v3, 2, out_v3)
            self.assertIn("bad_conj_contra", out_v3["vacuous_decls"])

            rc_v4, out_v4 = _compile_and_audit(
                "BadNestedConjContra",
                "set_option autoImplicit false\ntheorem bad_nested_contra (P : Prop) (Q : Prop) (R : Prop) (h : (P ∧ Q) ∧ ¬ (P ∧ Q)) : R := False.elim (h.2 h.1)\n",
            )
            self.assertEqual(rc_v4, 2, out_v4)
            self.assertIn("bad_nested_contra", out_v4["vacuous_decls"])

            # 6) private theorem 不能充当公开 structure 的 Nonempty 见证
            rc_p, out_p = _compile_and_audit(
                "BadPrivateNonempty",
                "\n".join([
                    "set_option autoImplicit false",
                    "structure PrivOnly where",
                    "  val : Int",
                    "private theorem priv_witness : Nonempty PrivOnly := ⟨{ val := 0 }⟩",
                    "",
                ]),
            )
            self.assertEqual(rc_p, 2, out_p)
            self.assertEqual(out_p["nonempty_targets"], [])

            # 7) 未授权模块导入 (import Lean) 被导入白名单拦截
            rc_e, out_e = _compile_and_audit(
                "BadImport",
                "\n".join([
                    "import Lean",
                    "set_option autoImplicit false",
                    "theorem ok_thm (x : Int) (y : Int) (h : x = y) : y = x := Eq.symm h",
                    "",
                ]),
            )
            self.assertEqual(rc_e, 2, out_e)
            self.assertFalse(out_e["imports_allowed"])

    def test_export_panorama_single_source_and_drift_detection(self) -> None:
        payload = panorama.build_panorama_payload(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        s = payload["summary"]
        self.assertEqual(s["concept_count"], 42)
        self.assertEqual(s["active_count"], 38)
        self.assertEqual(s["rejected_count"], 4)
        self.assertEqual(s["total_theorem_count"], 64)
        self.assertEqual(s["core_theorem_count"], 47)
        self.assertEqual(s["generated_theorem_count"], 17)
        self.assertEqual(s["total_structure_count"], 16)
        self.assertEqual(s["core_structure_count"], 11)
        self.assertEqual(s["generated_structure_count"], 5)
        self.assertEqual(s["case_count"], 29)
        self.assertEqual(s["int_dependent_count"], 0)

        extracted_thms = {t["qualified_name"] for t in payload["theorems"]}
        self.assertEqual(extracted_thms, lexicon_engine.extract_lean_public_theorems(LEAN_DIR))

        rendered = panorama.render_panorama_html(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        for c in payload["concepts"]:
            self.assertIn(c["cid"], rendered)
        for cs in payload["cases"]:
            self.assertIn(cs["case_id"], rendered)
        import re as _re
        self.assertIsNone(
            _re.search(r"<(?:script|link|img|iframe)\b[^>]*\b(?:src|href)\s*=\s*['\"]https?://", rendered, _re.I),
            "单源离线全貌 HTML 不得包含外部网络资源链接",
        )
        self.assertNotIn(str(REPO_ROOT), rendered)

        cli_path = str(REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py")
        check_repo = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(check_repo.returncode, 0, check_repo.stdout + check_repo.stderr)
        self.assertTrue(json.loads(check_repo.stdout)["ok"])

        # --check 与 --include-local 禁止联用，必须返回退出码 2
        bad_combo = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check", "--include-local"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(bad_combo.returncode, 2, bad_combo.stdout + bad_combo.stderr)

        # 沙箱副本验证漂移拦截与本地 cases.local.jsonl 导出
        with tempfile.TemporaryDirectory(prefix="test-pano-") as tmp:
            tdir = Path(tmp)
            lex_copy = tdir / "lexicon"
            cases_copy = tdir / "cases"
            lean_copy = tdir / "lean"
            shutil.copytree(LEXICON_DIR, lex_copy)
            shutil.copytree(CASES_PATH.parent, cases_copy)
            shutil.copytree(LEAN_DIR, lean_copy)
            out_html = tdir / "panorama.html"

            p_gen = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(out_html),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_gen.returncode, 0, p_gen.stdout + p_gen.stderr)
            self.assertTrue(out_html.is_file())

            p_ok = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(out_html),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)

            # 1) 篡改输出 HTML 内容必须被 --check 拦截
            out_html.write_text(out_html.read_text(encoding="utf-8") + "<!-- drift -->\n", encoding="utf-8")
            p_html_drift = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(out_html),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_html_drift.returncode, 1, p_html_drift.stdout + p_html_drift.stderr)

            # 恢复 HTML 后篡改 cases.jsonl 标题但未重导出，--check 同样必须拦截
            subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(out_html),
                ],
                cwd=REPO_ROOT, check=True, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            rows = [json.loads(ln) for ln in (cases_copy / "cases.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
            rows[0]["title"] = rows[0]["title"] + "（已修改未重导出）"
            (cases_copy / "cases.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                encoding="utf-8",
            )
            p_src_drift = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(out_html),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_src_drift.returncode, 1, p_src_drift.stdout + p_src_drift.stderr)

            # 2) --include-local 可将合法本地案例纳入离线视图导出
            shutil.copy2(CASES_PATH, cases_copy / "cases.jsonl")
            local_case = {
                "schema": 1,
                "case_id": "CAE-L3-9001",
                "layer": "L3",
                "kind": "positive",
                "title": "本地课题边界测试样例",
                "claim": "局部课题离散边界约束仅用于下位实现层记录，不反向改写上位抽象假设。",
                "concept_cids": [payload["concepts"][0]["cid"]],
                "lean_theorems": ["CaeAxioms.Core.subordinate_conjunction_refutation_scope"],
                "missing_premises": [],
                "repair": "",
                "depends_on_cases": [],
                "provenance": "单元测试构造",
            }
            (cases_copy / "cases.local.jsonl").write_text(json.dumps(local_case, ensure_ascii=False) + "\n", encoding="utf-8")
            local_out = tdir / "panorama_local.html"
            p_loc = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--include-local",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(local_out),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_loc.returncode, 0, p_loc.stdout + p_loc.stderr)
            self.assertIn("CAE-L3-9001", local_out.read_text(encoding="utf-8"))

            # 3) 同源极简结构 SVG 导出、XML 合法性与漂移拦截校验
            import xml.etree.ElementTree as _ET
            rendered_svg = panorama.render_panorama_svg(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
            svg_root = _ET.fromstring(rendered_svg)
            self.assertIn(svg_root.tag, ("svg", "{http://www.w3.org/2000/svg}svg"))
            self.assertIn("42 概念", rendered_svg)
            self.assertIn("64 定理", rendered_svg)
            self.assertNotRegex(rendered_svg, r"<text\b[^>]*>[ \t]+\S")

            out_svg = tdir / "panorama.svg"
            p_svg_gen = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(out_svg),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_svg_gen.returncode, 0, p_svg_gen.stdout + p_svg_gen.stderr)
            p_svg_ok = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(out_svg),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_svg_ok.returncode, 0, p_svg_ok.stdout + p_svg_ok.stderr)
            out_svg.write_text(out_svg.read_text(encoding="utf-8") + "<!-- drift -->\n", encoding="utf-8")
            p_svg_bad = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama", "--check",
                    "--lexicon-dir", str(lex_copy),
                    "--cases", str(cases_copy / "cases.jsonl"),
                    "--lean-dir", str(lean_copy),
                    "--output", str(out_svg),
                ],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_svg_bad.returncode, 1, p_svg_bad.stdout + p_svg_bad.stderr)


if __name__ == "__main__":
    unittest.main()

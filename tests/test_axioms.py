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

from runtime.axioms import cae_axioms, lexicon_engine, panorama, sequent_engine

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
        "- 断言 3 维空间中的范数非负，空间格式采用 4 阶多项式（第 2 节，2D/3D，rtol=1e-8，参考 CAE-AX-0016）。\n"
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
        self.assertEqual(state["concept_count"], 125)
        self.assertEqual(state["active_count"], 125)
        self.assertNotIn("rejected_count", state)
        self.assertEqual(state["max_topo_depth"], 7)
        self.assertEqual(len(state["mutex_hypotheses"]), 4)
        self.assertEqual(len(state["epistemic_gaps"]), 3)
        self.assertEqual(len(state["proven_non_entailments"]), 3)
        self.assertIn("守恒", state["polysemy_terms"])
        self.assertIn("稳定", state["polysemy_terms"])

        by_name = {n["name_zh"]: n for n in state["nodes"]}
        closure = state["closure"]

        # 共享纵向演绎链完整连通，全部概念均为纯正 P/D/T/H 且无旧 layer/rank 字段
        for node in state["nodes"]:
            self.assertNotIn("layer", node)
            self.assertNotIn("rank", node)
            self.assertIn(node["cat"], {"P", "D", "T", "H"})
            self.assertNotEqual(node.get("seed_key"), "Core.Int")
            self.assertNotIn("isolated_dogma", node.get("facets") or [])
        self.assertIn(by_name["异类量词次序单向蕴涵"]["cid"], by_name["索引族一致逆稳定收敛界定理"]["conditions"])
        self.assertIn(by_name["检验子空间残差正交"]["cid"], by_name["常数检验模态局部守恒定理"]["conditions"])
        self.assertIn(by_name["检验子空间残差正交"]["cid"], by_name["分片边界跳跃配对恒等式"]["conditions"])
        self.assertIn(by_name["检验子空间残差正交"]["cid"], by_name["逼近子空间最佳误差下界定理"]["conditions"])
        self.assertIn(by_name["算子复合交换子余项"]["cid"], by_name["步后算子分裂不动点偏移定理"]["conditions"])

        # 纯逻辑根零具体算术载体，词表不收录 Core.Int，且全部 11 个非离散载体上游扇区零反向依赖离散载体
        self.assertNotIn("整数", by_name)
        for node in state["nodes"]:
            if node["facets"] == ["logic_identifiability"]:
                self.assertNotEqual(node["lean_binding"], "")
                self.assertFalse(node["lean_binding"].startswith("int_"), node)
            if set(node["facets"]).issubset(lexicon_engine.UPSTREAM_NON_CARRIER_FACETS):
                for up_cid in closure[node["cid"]]["upstream_cids"]:
                    up_facets = set(state["by_cid"][up_cid]["facets"])
                    self.assertFalse(up_facets & lexicon_engine.DISCRETE_CARRIER_FACETS, (node["name_zh"], state["by_cid"][up_cid]["name_zh"]))

        # 抽象点集区域仅导出宇宙多态 AbstractRegion，严禁引用 PositiveVolumeRegion
        gen_lean = lexicon_engine.render_generated_lean(LEXICON_DIR)
        region_cid = by_name["抽象点集区域"]["cid"]
        self.assertIn(f"abbrev Concept_{region_cid} (Pt : Type u0) : Type u0 := CaeAxioms.Core.AbstractRegion Pt", gen_lean)
        self.assertNotIn(f"Concept_{region_cid} (V : Type", gen_lean)

        # 离散解误差上界完全属于纯数学结论，零物理假设依赖
        err_cid = by_name["离散解误差上界"]["cid"]
        self.assertEqual(closure[err_cid]["inherited_hypotheses"], [])
        self.assertEqual(closure[err_cid]["inherited_unspecified"], [])

        # 相邻控制体界面通量抵消彻底去除伽利略伪依赖，仅传递继承正体积控制区域与不交剖分广延量可加 2 条假设与 3 项待定项
        flux_cid = by_name["相邻控制体界面通量抵消"]["cid"]
        flux_hyps = {state["by_cid"][h]["name_zh"] for h in closure[flux_cid]["inherited_hypotheses"]}
        self.assertEqual(
            flux_hyps,
            {"正体积有限控制区域假设", "不交剖分控制体广延量可加平衡假设"},
        )
        self.assertNotIn("正质量伽利略平行轴变换假设", flux_hyps)
        self.assertEqual(
            set(closure[flux_cid]["inherited_unspecified"]),
            {"控制区域几何形状与边界正则性", "界面交换通量表达式", "内部源项表达式"},
        )

        # 同源有损表征多检验器不可分定理直接依赖纯逻辑根扇区的商映射母定理
        mc_cid = by_name["同源有损表征多检验器不可分定理"]["cid"]
        self.assertEqual(by_name["商映射拉回分解"]["facets"], ["logic_identifiability"])
        self.assertEqual(by_name["商映射拉回合取封闭性"]["facets"], ["logic_identifiability"])
        self.assertEqual(by_name["多对一同像不可区分性"]["facets"], ["logic_identifiability"])
        self.assertIn(by_name["商映射拉回合取封闭性"]["cid"], closure[mc_cid]["upstream_cids"])

        # 网格求积载体延迟至深层 Z=5 才出现，严禁早绑
        self.assertGreaterEqual(closure[by_name["正权离散求积载体假设"]["cid"]]["topo_depth"], 5)
        self.assertGreaterEqual(closure[by_name["连续错开参考空间同残差投影对照定理"]["cid"]]["topo_depth"], 5)

        # 运动奇异面通量跃度平衡假设保留显式界面源项端口，无界面源压力跳跃定理继承该母假设
        jump_cid = by_name["无界面源非零质量通量压力跳跃定理"]["cid"]
        self.assertEqual(
            {state["by_cid"][h]["name_zh"] for h in closure[jump_cid]["inherited_hypotheses"]},
            {"运动奇异面通量跃度平衡假设"},
        )

        # 篡改上游参数、声明式 lean_sig、悬空参数/约束变元、循环偏序与非法 rank 类型（不抛异常）
        with tempfile.TemporaryDirectory(prefix="test-axioms-tamper-") as tmp:
            tdir = Path(tmp)
            shutil.copy2(LEXICON_DIR / "grammar_core.json", tdir / "grammar_core.json")
            nodes = lexicon_engine.load_concepts_raw(LEXICON_DIR)

            # 1) 篡改 params 或 lean_sig 但保持旧 cid -> CID_HASH_MISMATCH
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

            mut_sig = json.loads(json.dumps(nodes))
            for n in mut_sig:
                if n["name_zh"] == "相等":
                    n["lean_sig"]["body"] = "b = a"
                    break
            (tdir / "concepts.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in mut_sig) + "\n",
                encoding="utf-8",
            )
            bad_sig_hash = lexicon_engine.verify_lexicon(tdir)
            self.assertFalse(bad_sig_hash["ok"])
            self.assertIn("CID_HASH_MISMATCH", {e["code"] for e in bad_sig_hash["errors"]})

            # 2) 悬空参数 UNUSED_CONCEPT_PARAM 与脱节约束变元 DANGLING_BOUND_VAR 拦截
            mut_unused = json.loads(json.dumps(nodes))
            for n in mut_unused:
                if n["name_zh"] == "泛函单步不增":
                    n["params"].append({"name": "z_extra", "type_cid": by_name["状态"]["cid"], "prep": ""})
                    n["bound_vars"] = ["v_dangling"]
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
                    break
            (tdir / "concepts.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in mut_unused) + "\n",
                encoding="utf-8",
            )
            res_unused = lexicon_engine.verify_lexicon(tdir)
            self.assertFalse(res_unused["ok"])
            unused_codes = {e["code"] for e in res_unused["errors"]}
            self.assertIn("UNUSED_CONCEPT_PARAM", unused_codes)
            self.assertIn("DANGLING_BOUND_VAR", unused_codes)

            # 3) 同层后序引用（循环偏序）与未收录字词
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

            # 4) 注入已废除旧 layer / rank 字段被显式拦截
            bad_legacy = json.loads(json.dumps(nodes))
            bad_legacy[0]["layer"] = "L0"
            bad_legacy[0]["rank"] = 0
            (tdir / "concepts.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in bad_legacy) + "\n",
                encoding="utf-8",
            )
            res_legacy = lexicon_engine.verify_lexicon(tdir)
            self.assertFalse(res_legacy["ok"])
            self.assertIn("FORBIDDEN_LEGACY_LAYER_FIELD", {e["code"] for e in res_legacy["errors"]})

    def test_l0_concrete_carrier_pollution_and_strict_binding_registry(self) -> None:
        nodes = lexicon_engine.load_concepts_raw(LEXICON_DIR)
        by_name = {n["name_zh"]: n for n in nodes}

        with tempfile.TemporaryDirectory(prefix="test-axioms-carrier-") as tmp:
            tdir = Path(tmp)
            shutil.copy2(LEXICON_DIR / "grammar_core.json", tdir / "grammar_core.json")

            def _write_and_verify(mut: list[dict[str, object]]) -> dict[str, object]:
                (tdir / "concepts.jsonl").write_text(
                    "\n".join(json.dumps(x, ensure_ascii=False) for x in mut) + "\n",
                    encoding="utf-8",
                )
                return lexicon_engine.verify_lexicon(tdir)

            # 1) 纯逻辑根绑定 int_eq 与 lean_sig 混入 Int/Nat/Bool 触发 LOGIC_ROOT_CARRIER_POLLUTION
            mut1 = json.loads(json.dumps(nodes))
            for n in mut1:
                if n["name_zh"] == "相等":
                    n["lean_binding"] = "int_eq"
                    n["lean_sig"]["binders"] = [{"name": "a", "type": "Int"}, {"name": "b", "type": "Int"}]
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
                    break
            res1 = _write_and_verify(mut1)
            self.assertFalse(res1["ok"])
            self.assertIn("LOGIC_ROOT_CARRIER_POLLUTION", {e["code"] for e in res1["errors"]})
            with self.assertRaises(ValueError):
                lexicon_engine.render_generated_lean(tdir)

            # 2) 声明式 lean_sig 校验：类别错配、隐式参数、重复绑定、缺失 lean_sig 与定理假设依赖错配
            mut_sig_err = json.loads(json.dumps(nodes))
            for n in mut_sig_err:
                if n["name_zh"] == "相等":
                    n["lean_sig"]["kind"] = "theorem"
                    n["lean_sig"]["binders"][0]["type"] = "{α : Type}"
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
                elif n["name_zh"] == "子集包含":
                    n["lean_binding"] = by_name["集合不相交"]["lean_binding"]
                elif n["name_zh"] == "相邻控制体界面通量抵消":
                    n["conditions"] = []
                    n["cid"] = lexicon_engine.compute_concept_cid(n)
            res_sig_err = _write_and_verify(mut_sig_err)
            self.assertFalse(res_sig_err["ok"])
            sig_codes = {e["code"] for e in res_sig_err["errors"]}
            self.assertIn("LEAN_SIG_KIND_MISMATCH", sig_codes)
            self.assertIn("LEAN_SIG_IMPLICIT_BINDER", sig_codes)
            self.assertIn("DUPLICATE_LEAN_BINDING", sig_codes)
            self.assertIn("THEOREM_HYPOTHESIS_ROLE_MISMATCH", sig_codes)

            # 2c) 缺失 cid/name_zh 或非数组 params=1 返回结构化错误而非 KeyError/TypeError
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

            # 3) 注入已退役 X 类别、isolated_dogma 扇区、Core.Int 具体载体与空白伪装均被拦截
            mut_disguise = json.loads(json.dumps(nodes))
            bad_x_node = json.loads(json.dumps(mut_disguise[0]))
            bad_x_node["name_zh"] = "非法隔离词样例"
            bad_x_node["cat"] = "X"
            bad_x_node["facets"] = ["isolated_dogma"]
            bad_x_node["seed_key"] = " Core.Int "
            bad_x_node["cid"] = lexicon_engine.compute_concept_cid(bad_x_node)
            mut_disguise.append(bad_x_node)
            res_dis = _write_and_verify(mut_disguise)
            self.assertFalse(res_dis["ok"])
            dis_codes = {e["code"] for e in res_dis["errors"]}
            self.assertIn("INVALID_FIELD_WHITESPACE", dis_codes)
            self.assertIn("INVALID_CATEGORY", dis_codes)
            self.assertIn("INVALID_FACETS", dis_codes)

            # 4) 词表收录具体整数载体 seed_key="Core.Int" 触发 CONCRETE_CARRIER_POLLUTION
            mut2 = json.loads(json.dumps(nodes))
            bad_int = json.loads(json.dumps(mut2[0]))
            bad_int["name_zh"] = "非法具体整数节点"
            bad_int["seed_key"] = "Core.Int"
            bad_int["cid"] = lexicon_engine.compute_concept_cid(bad_int)
            mut2.append(bad_int)
            res2 = _write_and_verify(mut2)
            self.assertFalse(res2["ok"])
            self.assertIn("CONCRETE_CARRIER_POLLUTION", {e["code"] for e in res2["errors"]})

            # 5) 缺少 lean_sig 绝不静默退化
            for target_name in ("集合", "不交剖分控制体广延量可加平衡假设", "离散解误差上界"):
                mut3 = json.loads(json.dumps(nodes))
                for n in mut3:
                    if n["name_zh"] == target_name:
                        n.pop("lean_sig", None)
                        break
                res3 = _write_and_verify(mut3)
                self.assertFalse(res3["ok"])
                self.assertIn("INVALID_LEAN_SIG", {e["code"] for e in res3["errors"]})
                with self.assertRaises(ValueError):
                    lexicon_engine.render_generated_lean(tdir)

            # 6) 语法核心表 v2 破坏 schema、删去逻辑根扇区或注入非法扇区名均直接报错
            orig_gram = json.loads((LEXICON_DIR / "grammar_core.json").read_text(encoding="utf-8"))
            gram_mutations = []
            g_bad_schema = json.loads(json.dumps(orig_gram))
            g_bad_schema["schema"] = "cae_grammar_core_v1"
            gram_mutations.append(g_bad_schema)
            g_bad_root = json.loads(json.dumps(orig_gram))
            g_bad_root["logic_root_facet"] = "algebra_operator"
            gram_mutations.append(g_bad_root)
            g_miss_fac = json.loads(json.dumps(orig_gram))
            del g_miss_fac["facets_catalog"]["relativity_spacetime"]
            gram_mutations.append(g_miss_fac)
            g_miss_tl = json.loads(json.dumps(orig_gram))
            del g_miss_tl["throughlines_catalog"]["knowability"]
            gram_mutations.append(g_miss_tl)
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
                                "K1": "左控制区域 Omega1",
                                "K2": "右控制区域 Omega2",
                                "b1": "左区域外边界通量",
                                "b2": "右区域外边界通量",
                                "Q": "广延量泛函",
                                "d": "离散 L2 度量",
                                "g": "零点保零的单调增益映射",
                                "r": "局部截断残差",
                                "u": "数值解状态",
                                "u0": "目标基准状态",
                                "b": "给定误差上界",
                            },
                            "hypotheses": [
                                by_name["正体积有限控制区域假设"],
                                by_name["不交剖分控制体广延量可加平衡假设"],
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
            used_hyp_names = {h["name_zh"] for h in report["used_hypotheses"]}
            self.assertEqual(
                used_hyp_names,
                {"正体积有限控制区域假设", "不交剖分控制体广延量可加平衡假设"},
            )
            self.assertNotIn("正质量伽利略平行轴变换假设", used_hyp_names)
            self.assertEqual(
                set(report["inherited_unspecified"]),
                {"控制区域几何形状与边界正则性", "界面交换通量表达式", "内部源项表达式"},
            )
            err_entry = next(r for r in report["resolved"] if r["name_zh"] == "离散解误差上界")
            self.assertEqual(err_entry["inherited_hypotheses"], [])
            self.assertIn("## 前提假设与待定项核对表", report["audit_table_md"])

            # 反例三级作用域越权与未内核重放却宣称已证均被拦截
            scope_lock = Path(tmp) / "scope_bad.lexlock.json"
            scope_lock.write_text(
                json.dumps({
                    "doc_sha256": doc_sha,
                    "scope": {
                        "params": {
                            "K1": "Omega1", "K2": "Omega2", "b1": "b1", "b2": "b2", "Q": "Q",
                            "d": "L2", "g": "g", "r": "r", "u": "u", "u0": "u0", "b": "b",
                        },
                        "hypotheses": [
                            by_name["正体积有限控制区域假设"],
                            by_name["不交剖分控制体广延量可加平衡假设"],
                        ],
                    },
                    "bindings": [
                        {"span": span_of("分块收支抵消"), "surface": "分块收支抵消", "cid": by_name["相邻控制体界面通量抵消"]},
                        {"span": span_of("离散逆稳定"), "surface": "离散逆稳定", "cid": by_name["离散算子逆有界性"]},
                        {"span": span_of("相容截断界"), "surface": "相容截断界", "cid": by_name["局部截断残差界"]},
                        {"span": span_of("离散误差受控"), "surface": "离散误差受控", "cid": by_name["离散解误差上界"]},
                    ],
                    "counterexamples": [
                        {"label": "ce1", "scope": "intermediate_lemma", "claims_target_refutation": True},
                    ],
                    "formal_claims": [
                        {"label": "fc1", "verification_status": "AST_ONLY", "claimed_proved": True},
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            scope_rep = lexicon_engine.audit_document(LEXICON_DIR, doc, scope_lock)
            self.assertFalse(scope_rep["ok"])
            sc_codes = {v["code"] for v in scope_rep["violations"]}
            self.assertIn("INVALID_COUNTERMODEL_SCOPE_ESCALATION", sc_codes)
            self.assertIn("UNVERIFIED_FORMAL_PROOF_CLAIM", sc_codes)

            # 未提供参数、None/空串或空容器 []/{} 均报 MISSING_REQUIRED_PARAM，而数值 0 视为合法非空参数
            bare_doc = Path(tmp) / "bare.md"
            bare_doc.write_text("讨论相等与离散解误差上界。", encoding="utf-8")
            bare_rep = lexicon_engine.audit_document(LEXICON_DIR, bare_doc, None)
            self.assertFalse(bare_rep["ok"])
            self.assertIn("MISSING_REQUIRED_PARAM", {v["code"] for v in bare_rep["violations"]})

            empty_val_lock = Path(tmp) / "empty_val.lexlock.json"
            empty_val_lock.write_text(
                json.dumps({
                    "doc_sha256": hashlib.sha256(bare_doc.read_bytes()).hexdigest(),
                    "scope": {"params": {"a": [], "b": {}, "d": "  ", "g": [""], "u": 0, "u0": 0}},
                    "bindings": [],
                }),
                encoding="utf-8",
            )
            empty_rep = lexicon_engine.audit_document(LEXICON_DIR, bare_doc, empty_val_lock)
            self.assertFalse(empty_rep["ok"])
            missing_params = {v["param"] for v in empty_rep["violations"] if v["code"] == "MISSING_REQUIRED_PARAM"}
            self.assertTrue({"a", "b", "d", "g"}.issubset(missing_params), missing_params)
            self.assertNotIn("u", missing_params)

    def test_negative_textbook_sentence_catches_all_nine_violations(self) -> None:
        bad_prose = "在低速下，显然可由母方程推出不可压缩假设与守恒，满足热力学熵非负且残差足够小即稳定。"
        with tempfile.TemporaryDirectory(prefix="test-axioms-neg-") as tmp:
            doc = Path(tmp) / "bad.md"
            doc.write_text(bad_prose, encoding="utf-8")
            report = lexicon_engine.audit_document(LEXICON_DIR, doc, None)
            self.assertFalse(report["ok"])

            by_code: dict[str, list[dict[str, object]]] = {}
            for v in report["violations"]:
                by_code.setdefault(str(v["code"]), []).append(v)

            self.assertEqual(
                {v["term"] for v in by_code.get("BANNED_DEGREE_MODIFIER", [])},
                {"低速", "显然", "足够小"},
            )
            self.assertEqual(len(by_code.get("MISSING_REQUIRED_PREPOSITION_SLOT", [])), 1)
            self.assertEqual(by_code["MISSING_REQUIRED_PREPOSITION_SLOT"][0]["prep"], "IN_REGION")
            self.assertEqual(
                {v["hypothesis_name"] for v in by_code.get("UNDECLARED_HYPOTHESIS", [])},
                {"正体积有限控制区域假设", "受限定连续介质约化子模型假设"},
            )
            self.assertEqual(len(by_code.get("ILLEGAL_HYPOTHESIS_DERIVATION", [])), 1)
            self.assertEqual({v["term"] for v in by_code.get("UNDISAMBIGUATED_POLYSEMY", [])}, {"守恒", "稳定"})

    def test_omitted_polysemous_binding_and_slice_validation(self) -> None:
        # P1-14: 分词去后缀容错与案例命中概念闭包回填
        sliced = lexicon_engine.slice_lexicon(
            LEXICON_DIR,
            "相邻控制体界面通量抵消与非平衡态函数",
            cases_path=CASES_PATH,
            lean_dir=LEAN_DIR,
        )
        self.assertTrue(sliced["ok"], sliced)
        self.assertGreaterEqual(sliced["subgraph_count"], 5)
        self.assertIn("CAE-AX-0047", {c["case_id"] for c in sliced["matched_cases"]})
        self.assertGreaterEqual(len(sliced.get("backfilled_from_cases") or []), 1)

        # A-P1-14: slice 对存在失效记录的 cases.local.jsonl 必须返回 ok=False 而非静默采纳
        with tempfile.TemporaryDirectory(prefix="test-axioms-slice-bad-") as tmp:
            tdir = Path(tmp)
            shutil.copy2(CASES_PATH, tdir / "cases.jsonl")
            (tdir / "cases.local.jsonl").write_text(
                json.dumps({
                    "schema": 1,
                    "case_id": "CAE-AX-0016",  # 重复 ID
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

        # 基线计数测试显式隔离本地池（Schema v2 五元十分册共 135 条，零警告）
        res = lexicon_engine.verify_cases(LEXICON_DIR, CASES_PATH, lean_dir=LEAN_DIR, include_local=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["case_count"], 135)
        self.assertEqual(len(res["by_facet"]), 13)
        self.assertEqual(len(res["by_throughline"]), 4)
        self.assertEqual(
            res["by_kind"],
            {"positive": 41, "counterexample": 38, "fallacy": 38, "paradox": 14, "carrier_erratum": 4},
        )
        self.assertEqual(len(res["by_pack"]), 10)
        self.assertEqual(len(res["by_axis"]), 13)
        self.assertEqual(res["warnings"], [])

        # 多维 slice 过滤与 export-cases --check 验证
        paradox_slice = lexicon_engine.slice_lexicon(
            LEXICON_DIR, "", cases_path=CASES_PATH, lean_dir=LEAN_DIR, kind_filter="paradox", limit=20
        )
        self.assertTrue(paradox_slice["ok"], paradox_slice)
        self.assertEqual(len(paradox_slice["matched_cases"]), 14)
        axis_slice = lexicon_engine.slice_lexicon(
            LEXICON_DIR, "", cases_path=CASES_PATH, lean_dir=LEAN_DIR, axis_filter="limit_exchange", limit=5
        )
        self.assertTrue(axis_slice["ok"])
        self.assertEqual([c["case_id"] for c in axis_slice["matched_cases"]], ["CAE-AX-0057"])

        exp_cases_chk = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/axioms/cae_axioms.py"), "export-cases", "--check"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(exp_cases_chk.returncode, 0, exp_cases_chk.stdout + exp_cases_chk.stderr)

        by_case_id = {r["case_id"]: r for r in res["cases"]}
        self.assertIn("CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump", by_case_id["CAE-AX-0050"]["lean_theorems"])
        self.assertIn("CaeAxioms.Core.per_index_bound_not_uniform_family_convergence", by_case_id["CAE-AX-0038"]["lean_theorems"])

        # SKILL.md 遵循 sync -> status -> since 顺序并要求同步就绪且非截断方可推进水位
        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertLess(skill_md.index("{{HISTORY_CMD}} sync"), skill_md.index("{{HISTORY_CMD}} status"))
        self.assertLess(skill_md.index("{{HISTORY_CMD}} status"), skill_md.index("{{HISTORY_CMD}} since"))
        self.assertIn("cwd_unmatched", skill_md)
        self.assertIn("任一命令状态非 `ok`", skill_md)
        self.assertIn("`truncated: true`", skill_md)
        self.assertIn("严禁推进 `last_reorganized_at`", skill_md)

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
                if r["case_id"] == "CAE-AX-0016":
                    r["depends_on_cases"] = ["CAE-AX-0017"]
                elif r["case_id"] == "CAE-AX-0017":
                    r["depends_on_cases"] = ["CAE-AX-0016"]
            self.assertIn("CASE_DEPENDENCY_CYCLE", {str(e["code"]) for e in _run_mutated(cyc_rows)["errors"]})

            # 2) 动态查 CID：旧 layer 字段、未知 CID、互斥爆炸前提同案共现、引用整数载体、未知定理与 Schema v2 五元字段校验
            bad_rows = json.loads(json.dumps(base_rows))
            for r in bad_rows:
                if r["case_id"] == "CAE-AX-0001":
                    r["case_id"] = "CAE-AX-0001 "
                    r["layer"] = "L0"
                elif r["case_id"] == "CAE-AX-0002":
                    r["countermodel_scope"] = "invalid_scope"
                elif r["case_id"] == "CAE-AX-0007":
                    r["failure_locus"] = "invalid_locus"
                elif r["case_id"] == "CAE-AX-0008":
                    r["paradox_anatomy"]["resolution_axis"] = "invalid_axis"
                elif r["case_id"] == "CAE-AX-0013":
                    r["target_truth_impact"] = "refutes_target"
                elif r["case_id"] == "CAE-AX-0016":
                    r["concept_cids"] = [
                        "h_000000000000",
                        cid_of["动态时空度规曲率响应假设"],
                        cid_of["正质量伽利略平行轴变换假设"],
                    ]
                    r["lean_theorems"] = ["CaeAxioms.Core.nonexistent_theorem"]
                    r["verification_status"] = "AST_ONLY"
            bad_codes = {str(e["code"]) for e in _run_mutated(bad_rows)["errors"]}
            for exp_code in (
                "INVALID_FIELD_WHITESPACE",
                "FORBIDDEN_LEGACY_CASE_LAYER",
                "INVALID_COUNTERMODEL_SCOPE",
                "INVALID_FAILURE_LOCUS",
                "INVALID_RESOLUTION_AXIS",
                "CARRIER_ERRATUM_MUST_BE_TRUTH_INDEPENDENT",
                "BASELINE_REQUIRES_KERNEL_VERIFIED",
                "UNKNOWN_CASE_CONCEPT_CID",
                "CASE_HYPOTHESIS_CONTRADICTION",
                "UNKNOWN_CASE_LEAN_THEOREM",
            ):
                self.assertIn(exp_code, bad_codes, bad_codes)

            # 3) 公共基线严禁使用旧 CAE-L3-* 编号与 schema:1 记录
            legacy_base = json.loads(json.dumps(base_rows))
            legacy_base.append({
                "schema": 1,
                "case_id": "CAE-L3-0001",
                "kind": "positive",
                "title": "非法混入基线的旧格式记录",
                "claim": "课题内部记录",
                "concept_cids": [cid_of["泛函单步不增"]],
                "lean_theorems": ["CaeAxioms.Core.sublevel_step_intro"],
                "missing_premises": [],
                "repair": "",
                "depends_on_cases": [],
                "provenance": "local",
            })
            leg_codes = {str(e["code"]) for e in _run_mutated(legacy_base)["errors"]}
            self.assertIn("INVALID_CASE_SCHEMA", leg_codes)
            self.assertIn("INVALID_CASE_ID", leg_codes)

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
            dep_local_base[4]["depends_on_cases"] = ["CAE-AX-9098"]
            tpath.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in dep_local_base) + "\n", encoding="utf-8")
            local_path = tdir / "cases.local.jsonl"
            local_path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in [
                    {
                        "schema": 1, "case_id": "CAE-AX-9098", "kind": "positive",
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
                    "schema": 2,
                    "case_id": f"CAE-AX-{i:04d}",
                    "kind": "positive",
                    "mechanism_pack": "manifold_and_convergence",
                    "verification_status": "KERNEL_VERIFIED",
                    "title": f"链条节点 {i}",
                    "claim": f"第 {i} 号无环依赖链节点独立陈述。",
                    "concept_cids": [cid_of["泛函单步不增"]],
                    "lean_theorems": ["CaeAxioms.Core.sublevel_step_intro"],
                    "missing_premises": [],
                    "repair": "",
                    "depends_on_cases": [f"CAE-AX-{i - 1:04d}"] if i > 1 else [],
                    "provenance": "迭代深度测试",
                }
                for i in range(1, 1205)
            ]
            chain_out = _run_mutated(chain_rows)
            self.assertTrue(chain_out["ok"], chain_out["errors"][:3])

            # 7) Lean 提取器跨注释保持 private 可见性，且未在扇区登记表登记的公开定理被硬拒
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
            self.assertIn("CORE_THEOREM_FACET_UNREGISTERED", {str(e["code"]) for e in unreg_res["errors"]})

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

        # 拒绝非法与自相矛盾的 KernelAudit JSON 结构（含三模块、dead_struct_fields、unused_premise_decls、decl_used_constants）
        def _valid_mod(name: str) -> dict[str, object]:
            if name == "CoreSignatures":
                imps = ["Init"]
            elif name == "GeneratedLexicon":
                imps = ["Init", "CoreSignatures"]
            else:
                imps = ["Init", "CoreSignatures", "GeneratedLexicon"]
            return {
                "mode": "audit", "ok": True, "module": name,
                "header_imports": imps, "header_errors": [], "module_imports": imps,
                "imports_match": True, "imports_allowed": True,
                "constant_count": 10, "theorem_count": 1, "theorem_names": ["t1"],
                "replay_ok": True, "replay_error": "",
                "axiom_decls": [], "opaque_decls": [], "unsafe_decls": [],
                "implemented_by_decls": [], "extern_decls": [], "csimp_decls": [],
                "init_decls": [], "implicit_binder_decls": [], "vacuous_decls": [],
                "dead_struct_fields": [], "unused_premise_decls": [], "decl_used_constants": {},
                "all_axioms": ["propext"], "inductives": ["S"], "nonempty_targets": ["S:t1"],
            }

        good_report = {
            "mode": "audit-batch",
            "ok": True,
            "modules": [_valid_mod("CoreSignatures"), _valid_mod("GeneratedLexicon"), _valid_mod("CaseWitnesses")],
        }
        self.assertEqual(cae_axioms._validate_kernel_audit_report(good_report), (True, ""))

        contradictory_cases = []
        for field_name, bad_val in (
            ("extern_decls", ["unapproved"]),
            ("dead_struct_fields", ["S.dead"]),
            ("unused_premise_decls", ["T:h"]),
            ("decl_used_constants", "not_a_dict"),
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
        r_missing_wit = json.loads(json.dumps(good_report))
        r_missing_wit["modules"] = r_missing_wit["modules"][:2]
        contradictory_cases.append(r_missing_wit)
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
        self.assertEqual(mods_by_name["CoreSignatures"]["theorem_count"], 193)
        self.assertEqual(mods_by_name["GeneratedLexicon"]["theorem_count"], 90)
        self.assertEqual(mods_by_name["CaseWitnesses"]["theorem_count"], 66)
        self.assertTrue(live_res["dependency_alignment"]["ok"], live_res["dependency_alignment"])
        self.assertEqual(live_res["dependency_alignment"]["checked_declarations"], 125)
        # 无层号防倒灌负向回归：纯逻辑根引用非逻辑声明、物理公设倒灌有限机器/离散载体均须被拦截
        mutated_report = json.loads(json.dumps(live_res["kernel_report"]))
        for m in mutated_report["modules"]:
            if m.get("module") == "CoreSignatures":
                m["decl_used_constants"]["CaeAxioms.Core.Entails"] = list(
                    m["decl_used_constants"].get("CaeAxioms.Core.Entails", [])
                ) + ["CaeAxioms.Core.AbstractRegion"]
                m["decl_used_constants"]["CaeAxioms.Core.DynamicalSpacetimeMetricHyp"] = list(
                    m["decl_used_constants"].get("CaeAxioms.Core.DynamicalSpacetimeMetricHyp", [])
                ) + ["CaeAxioms.Core.PositiveQuadratureCarrierHyp"]
        sub_align = lexicon_engine.verify_lean_dependency_alignment(LEXICON_DIR, mutated_report, LEAN_DIR)
        self.assertFalse(sub_align["ok"])
        sub_codes = {str(e.get("code")) for e in sub_align["errors"]}
        self.assertIn("LOGIC_ROOT_CORE_DEPENDENCY_VIOLATION", sub_codes, sub_align)
        self.assertIn("CORE_ANTI_BACKFLOW_VIOLATION", sub_codes, sub_align)
        # CoreSignatures 全部公开定理 100% 登记于 CORE_DECL_FACETS
        self.assertTrue(
            set(mods_by_name["CoreSignatures"]["theorem_names"]).issubset(set(lexicon_engine.CORE_DECL_FACETS.keys()))
        )
        self.assertIn(
            "CaeAxioms.Core.incompatible_hypotheses_explode",
            mods_by_name["CoreSignatures"]["theorem_names"],
        )
        self.assertIn(
            "CaeAxioms.Core.staggered_c0_reference_exposes_jump_and_decomposes_finest_shift",
            mods_by_name["CoreSignatures"]["theorem_names"],
        )
        self.assertIn(
            "CaeAxioms.Core.per_index_bound_not_uniform_family_convergence",
            mods_by_name["CoreSignatures"]["theorem_names"],
        )
        self.assertIn(
            "CaeAxioms.Core.piecewise_telescoping_jump_identity",
            mods_by_name["CoreSignatures"]["theorem_names"],
        )
        self.assertIn(
            "CaeAxioms.Core.tangent_step_drifts_off_curved_manifold",
            mods_by_name["CoreSignatures"]["theorem_names"],
        )
        self.assertIn(
            "CaeAxioms.Witnesses.scalar_sum_obs_collapses_component_fiber",
            mods_by_name["CaseWitnesses"]["theorem_names"],
        )
        self.assertIn(
            "CaeAxioms.Core.amortized_n_query_cost_bounds",
            mods_by_name["CoreSignatures"]["theorem_names"],
        )
        for mod in live_res["kernel_report"]["modules"]:
            self.assertTrue(mod["ok"], mod)
            self.assertTrue(mod["replay_ok"], mod)
            self.assertTrue(mod["imports_allowed"], mod)
            self.assertEqual(mod["axiom_decls"], [], mod)
            self.assertEqual(mod["implicit_binder_decls"], [], mod)
            self.assertEqual(mod["vacuous_decls"], [], mod)
            self.assertEqual(mod["dead_struct_fields"], [], mod)
            self.assertEqual(mod["unused_premise_decls"], [], mod)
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

            # 8) 结构体孤立死字段 (dead_struct_fields) 与公开定理未使用前提 (unused_premise_decls) 被内核 Meta 检查拦截
            rc_dead, out_dead = _compile_and_audit(
                "BadDeadField",
                "\n".join([
                    "set_option autoImplicit false",
                    "structure DeadStruct where",
                    "  used : Int",
                    "  dead : Int",
                    "  h_used : used = 0",
                    "theorem deadStruct_nonempty : Nonempty DeadStruct := ⟨{ used := 0, dead := 1, h_used := rfl }⟩",
                    "",
                ]),
            )
            self.assertEqual(rc_dead, 2, out_dead)
            self.assertTrue(any("dead" in d for d in out_dead["dead_struct_fields"]), out_dead)

            rc_up, out_up = _compile_and_audit(
                "BadUnusedPremise",
                "\n".join([
                    "set_option autoImplicit false",
                    "theorem bad_unused (x : Int) (y : Int) (h_used : x = y) (h_extra : y = 0) : y = x := Eq.symm h_used",
                    "",
                ]),
            )
            self.assertEqual(rc_up, 2, out_up)
            self.assertTrue(any("bad_unused" in d for d in out_up["unused_premise_decls"]), out_up)

            # 8b) 加固绕过防线：eq_ 前缀用户定理、纯 Prop 未使用前提、仅由 x = x 恒真命题字段引用的死字段均被拦截
            rc_eq_bypass, out_eq_bypass = _compile_and_audit(
                "BadEqPrefixBypass",
                "\n".join([
                    "set_option autoImplicit false",
                    "theorem eq_bypass (x : Int) : x = x := rfl",
                    "",
                ]),
            )
            self.assertEqual(rc_eq_bypass, 2, out_eq_bypass)
            self.assertIn("eq_bypass", out_eq_bypass["vacuous_decls"])

            rc_up_prop, out_up_prop = _compile_and_audit(
                "BadUnusedPropPremise",
                "\n".join([
                    "set_option autoImplicit false",
                    "theorem bad_unused_prop (P : Prop) (Q : Prop) (hp : P) (hq : Q) : Q := hq",
                    "",
                ]),
            )
            self.assertEqual(rc_up_prop, 2, out_up_prop)
            self.assertTrue(any("bad_unused_prop" in d for d in out_up_prop["unused_premise_decls"]), out_up_prop)

            rc_dead_triv, out_dead_triv = _compile_and_audit(
                "BadDeadTrivialProp",
                "\n".join([
                    "set_option autoImplicit false",
                    "structure DeadTriv where",
                    "  live : Int",
                    "  dead : Int",
                    "  h_live : live = 0",
                    "  h_triv : dead = dead",
                    "theorem deadTriv_nonempty : Nonempty DeadTriv := ⟨{ live := 0, dead := 1, h_live := rfl, h_triv := rfl }⟩",
                    "",
                ]),
            )
            self.assertEqual(rc_dead_triv, 2, out_dead_triv)
            self.assertTrue(any("dead" in d for d in out_dead_triv["dead_struct_fields"]), out_dead_triv)

            # 8c) V6.3.1: 拦截 P -> P 脊柱空洞重言定理，并统计公开声明算术载体供 L0 纯洁性校验使用
            rc_taut, out_taut = _compile_and_audit(
                "BadVacuousSpine",
                "\n".join([
                    "set_option autoImplicit false",
                    "theorem bad_spine_taut (P : Prop) (hp : P) : P := hp",
                    "",
                ]),
            )
            self.assertEqual(rc_taut, 2, out_taut)
            self.assertIn("bad_spine_taut", out_taut["vacuous_decls"])

            rc_arith, out_arith = _compile_and_audit(
                "HasArithCarrier",
                "\n".join([
                    "set_option autoImplicit false",
                    "theorem uses_int_carrier (x : Int) (h : x = 1) : x + 1 = 2 := by omega",
                    "",
                ]),
            )
            self.assertEqual(rc_arith, 0, out_arith)
            self.assertIn("Int", out_arith["decl_used_arith_carriers"].get("uses_int_carrier", []))

            # 9) --target 拒绝覆盖审计器 KernelAudit（大小写不敏感）并验证合法外部模块完整审计
            for reserved_mod in ("KernelAudit", "kernelaudit", "coresignatures"):
                bad_ext = cae_axioms.run_lean_kernel_audit(
                    LEAN_DIR,
                    LEXICON_DIR,
                    run_lean=False,
                    extra_targets=[(reserved_mod, LEAN_DIR / "CaseWitnesses.lean")],
                )
                self.assertFalse(bad_ext["ok"], reserved_mod)

            ext_file = tdir / "ExternalCheck.lean"
            ext_file.write_text(
                "\n".join([
                    "import CoreSignatures",
                    "set_option autoImplicit false",
                    "theorem ext_domain_shrink (α : Type) (A : α → Prop) (B : α → Prop) (P : α → Prop)",
                    "    (hSub : CaeAxioms.Core.Subset α A B) (hB : ∀ (x : α), B x → P x) :",
                    "    ∀ (x : α), A x → P x :=",
                    "  CaeAxioms.Core.forall_domain_antitone α A B P hSub hB",
                    "",
                ]),
                encoding="utf-8",
            )
            ext_res = cae_axioms.run_lean_kernel_audit(
                LEAN_DIR,
                LEXICON_DIR,
                run_lean=True,
                lean_cmd=lean_exe or "",
                extra_targets=[("ExternalCheck", ext_file)],
            )
            self.assertTrue(ext_res["ok"], ext_res)
            self.assertIn("ExternalCheck", ext_res["target_modules"])

    def test_verify_column_and_redaction_denylist(self) -> None:
        col_dir = REPO_ROOT / "docs" / "axiom-column"
        col_res = lexicon_engine.verify_column_articles(col_dir, LEXICON_DIR, CASES_PATH, LEAN_DIR)
        self.assertTrue(col_res["ok"], col_res["errors"])
        self.assertEqual(col_res["article_count"], 10)
        by_id = lexicon_engine.slice_lexicon(LEXICON_DIR, "CAE-AX-0019", cases_path=CASES_PATH, lean_dir=LEAN_DIR)
        self.assertEqual([c["case_id"] for c in by_id["matched_cases"]], ["CAE-AX-0019"])

        with tempfile.TemporaryDirectory(prefix="test-col-redact-") as tmp:
            tdir = Path(tmp)
            tcol = tdir / "col"
            shutil.copytree(col_dir, tcol)
            denylist = tdir / "deny.json"
            denylist.write_text(
                json.dumps({
                    "exact_terms": ["SECRET_PROJECT_TOKEN"],
                    "case_insensitive_terms": ["InternalDraftName"],
                    "regex_patterns": [r"CONFIDENTIAL-\d{4}"],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            self.assertTrue(
                lexicon_engine.verify_column_articles(tcol, LEXICON_DIR, CASES_PATH, LEAN_DIR, denylist_path=denylist)["ok"]
            )
            target_md = tcol / "00-index-and-methodology.md"
            target_md.write_text(
                target_md.read_text(encoding="utf-8") + "\n泄漏测试 SECRET_PROJECT_TOKEN 与 https://drive.google.com/file/d/abc\n",
                encoding="utf-8",
            )
            bad_col = lexicon_engine.verify_column_articles(tcol, LEXICON_DIR, CASES_PATH, LEAN_DIR, denylist_path=denylist)
            self.assertFalse(bad_col["ok"])
            bad_codes = {e["code"] for e in bad_col["errors"]}
            self.assertIn("REDACTION_DENYLIST_EXACT", bad_codes)
            self.assertIn("REDACTION_DRIVE_URL", bad_codes)

    def test_column_case_classification_scope_and_full_coverage(self) -> None:
        public = REPO_ROOT / "docs" / "axiom-column"
        cases = {row["case_id"]: row for row in map(json.loads, CASES_PATH.read_text(encoding="utf-8").splitlines())}
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "column"
            shutil.copytree(public, docs)
            result = lexicon_engine.verify_column_articles(docs, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["case_row_count"], len(cases))
            self.assertEqual(result["case_row_count"], 135)
            # 每一行均需校验类别和专属字段，即使编号与页首元数据都有效。
            observed = set()
            for path in sorted(docs.glob("*.md")):
                lines = path.read_text(encoding="utf-8").splitlines()
                for i, line in enumerate(lines):
                    if not line.startswith("| `CAE-"):
                        continue
                    parts = line.split("|", 4)
                    case_id = parts[1].strip(" `")
                    row = cases[case_id]
                    self.assertNotIn(case_id, observed)
                    observed.add(case_id)
                    self.assertEqual(parts[2].strip(" `"), row["kind"])
                    tag = (row.get("countermodel_scope") or row.get("failure_locus")
                           or row.get("paradox_anatomy", {}).get("resolution_axis") or row.get("erratum_kind") or "—")
                    self.assertEqual(parts[3].strip(" `"), tag)
                    parts[2:4] = [" `wrong` ", " `wrong` "]
                    lines[i] = "|".join(parts)
                path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.assertEqual(set(cases), observed)
            bad = lexicon_engine.verify_column_articles(docs, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            self.assertFalse(bad["ok"])
            for code in ("COLUMN_CASE_KIND_MISMATCH", "COLUMN_CASE_SCOPE_MISMATCH"):
                self.assertEqual({e["case_id"] for e in bad["errors"] if e["code"] == code}, observed)
            first = next(docs.glob("01-*.md"))
            lines = first.read_text(encoding="utf-8").splitlines()
            indexes = [i for i, line in enumerate(lines) if line.startswith("| `CAE-")]
            lines[indexes[0]] = lines[indexes[1]]
            first.write_text("\n".join(lines) + "\n", encoding="utf-8")
            bad = lexicon_engine.verify_column_articles(docs, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            self.assertTrue({"COLUMN_MISSING_CASE_ROW", "COLUMN_DUPLICATE_CASE_ROW"} <= {e["code"] for e in bad["errors"]})

        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "column"
            shutil.copytree(public, docs)
            target = next(docs.glob("01-*.md"))
            lines = target.read_text(encoding="utf-8").splitlines()
            idx = next(i for i, line in enumerate(lines) if line.startswith("| `CAE-"))
            lines[idx] = lines[idx] + " 额外列 |"
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            invalid = lexicon_engine.verify_column_articles(docs, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            self.assertTrue(any(e["code"] == "COLUMN_INVALID_CASE_ROW" for e in invalid["errors"]), invalid)

        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "column"
            shutil.copytree(public, docs)
            doc = next(docs.glob("01-*.md"))
            text = doc.read_text(encoding="utf-8")
            text = text.replace("  - quantifiers_and_roles\n", "", 1)
            sample = next(row for row in cases.values() if row["mechanism_pack"] == "quantifiers_and_roles")
            theorem = sample["lean_theorems"][0]
            text = text.replace(f"  - {theorem}\n", "", 1)
            doc.write_text(text, encoding="utf-8")
            missing = lexicon_engine.verify_column_articles(docs, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            codes = {e["code"] for e in missing["errors"]}
            self.assertIn("COLUMN_CASE_MECHANISM_MISSING", codes)
            self.assertIn("COLUMN_CASE_THEOREM_MISSING", codes)

    def test_export_panorama_single_source_and_drift_detection(self) -> None:
        payload = panorama.build_panorama_payload(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        s = payload["summary"]
        self.assertEqual(payload["schema"], "cae_axiom_panorama_3d_v3")
        self.assertEqual(s["concept_count"], 125)
        self.assertEqual(s["active_count"], 125)
        self.assertNotIn("rejected_count", s)
        self.assertNotIn("rejected_nodes", payload)
        self.assertEqual(s["facet_count"], 13)
        self.assertEqual(s["throughline_count"], 4)
        self.assertEqual(s["logic_edge_count"] + s["param_edge_count"], s["edge_count"])
        self.assertEqual(s["mutex_count"], 4)
        self.assertEqual(s["gap_count"], 3)
        self.assertEqual(s["non_entailment_count"], 3)
        self.assertEqual(s["lean_theorem_count"], 349)
        self.assertEqual(s["lean_struct_count"], 78)
        self.assertEqual(s["case_count"], 135)
        self.assertEqual(len(payload["presets"]), 10)
        self.assertGreaterEqual(sum(1 for c in payload["nodes"] if c["aliases"]), 70)
        self.assertGreaterEqual(sum(1 for c in payload["nodes"] if c["disambiguation"]), 5)

        extracted_thms = {
            t["name"] for m in payload["lean"]["modules"] for t in m["theorems"]
        }
        self.assertEqual(extracted_thms, lexicon_engine.extract_lean_public_theorems(LEAN_DIR))

        rendered = panorama.render_panorama_html(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        self.assertIn("collapsedDownCones", rendered)
        self.assertIn("collapsedUpCones", rendered)
        self.assertIn("btn-reset-view", rendered)
        self.assertIn("chk-show-param-edges", rendered)
        self.assertIn("chk-show-nonent", rendered)
        self.assertIn("collapsedFacets: new Set(DATA.facets.map(f => f.id))", rendered)
        # 使用说明卡片、顶栏按钮与 #q= / #pair= 定位链接
        for token in (
            'id="btn-help"',
            'id="help-overlay"',
            'id="chk-help-dismiss"',
            "function applyLocationHash()",
            "function focusPair(startCid, endCid)",
            "function runSearch(rawQuery)",
            'key === "q"',
            'key === "pair"',
            '"hashchange"',
            "if (!applyLocationHash() && !helpDismissed()) openHelp();",
            'href="../axiom-machine-guide.md"',
        ):
            self.assertIn(token, rendered)
        self.assertIn("btn.onclick = () => focusPair(pr.start_cid, pr.end_cid);", rendered)
        self.assertTrue((REPO_ROOT / "docs" / "axiom-machine-guide.md").is_file())
        self.assertNotIn("rejected-list", rendered)
        for c in payload["nodes"]:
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
                "case_id": "CAE-AX-9001",
                "kind": "positive",
                "title": "本地课题边界测试样例",
                "claim": "局部课题离散边界约束仅用于下位实现记录，不反向改写上位抽象假设。",
                "concept_cids": [payload["nodes"][0]["cid"]],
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
            self.assertIn("CAE-AX-9001", local_out.read_text(encoding="utf-8"))

            # 3) 同源极简结构 SVG 导出、XML 合法性与漂移拦截校验
            import xml.etree.ElementTree as _ET
            rendered_svg = panorama.render_panorama_svg(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
            svg_root = _ET.fromstring(rendered_svg)
            self.assertIn(svg_root.tag, ("svg", "{http://www.w3.org/2000/svg}svg"))
            self.assertIn("125 现役概念", rendered_svg)
            self.assertIn("349 公开定理", rendered_svg)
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

    def test_wave5_hardening_regressions(self) -> None:
        # 1. 双向 verify_lean_dependency_alignment 拦截未声明 Core 引用与跨层引用
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"])
        gen_used: dict[str, list[str]] = {}
        for node in state["nodes"]:
            cat = node.get("cat")
            cid = node["cid"]
            dname = (
                f"CaeAxioms.Generated.Concept_{cid}"
                if cat in ("P", "D")
                else (f"CaeAxioms.Generated.Hyp_{cid}" if cat == "H" else f"CaeAxioms.Generated.thm_{cid}")
            )
            refs = list((node.get("lean_sig") or {}).get("core_refs") or [])
            if cat == "T":
                for c in node.get("conditions") or []:
                    if state["by_cid"].get(c, {}).get("cat") == "H":
                        refs.append(f"CaeAxioms.Generated.Hyp_{c}")
            gen_used[dname] = refs

        # 注入一条未声明的高层 Core 引用到首个纯逻辑根概念
        l0_first = next(n for n in state["nodes"] if n["facets"] == ["logic_identifiability"] and n["cat"] == "P")
        bad_gen_used = {k: list(v) for k, v in gen_used.items()}
        bad_gen_used[f"CaeAxioms.Generated.Concept_{l0_first['cid']}"].append("CaeAxioms.Core.PositiveVolumeRegion")
        bad_report = {
            "mode": "audit-batch",
            "ok": True,
            "modules": [
                {
                    "module": "CoreSignatures",
                    "decl_used_constants": {
                        "CaeAxioms.Core.Entails": ["CaeAxioms.Core.PositiveVolumeRegion"],
                    },
                },
                {
                    "module": "GeneratedLexicon",
                    "decl_used_constants": bad_gen_used,
                },
            ],
        }
        align_res = lexicon_engine.verify_lean_dependency_alignment(LEXICON_DIR, bad_report, lean_dir=LEAN_DIR)
        self.assertFalse(align_res["ok"])
        align_codes = {e["code"] for e in align_res["errors"]}
        self.assertIn("LOGIC_ROOT_CORE_DEPENDENCY_VIOLATION", align_codes)
        self.assertIn("KERNEL_UNDECLARED_CORE_REF", align_codes)

        # 1b. 生成声明扇区越界：不注入 CoreSignatures 内部违规，单独验证 GeneratedLexicon 分支拦截
        carrier_core_decl = next(
            k for k, v in sorted(lexicon_engine.CORE_DECL_FACETS.items())
            if v in lexicon_engine.DISCRETE_CARRIER_FACETS
        )
        upstream_node = next(
            n for n in state["nodes"]
            if (n.get("facets") or [""])[0] == "algebra_operator" and n["cat"] in ("P", "D")
        )
        facet_gen_used = {k: list(v) for k, v in gen_used.items()}
        facet_gen_used[f"CaeAxioms.Generated.Concept_{l0_first['cid']}"].append("CaeAxioms.Core.PositiveVolumeRegion")
        facet_gen_used[f"CaeAxioms.Generated.Concept_{upstream_node['cid']}"].append(carrier_core_decl)
        facet_report = {
            "mode": "audit-batch",
            "ok": True,
            "modules": [{"module": "GeneratedLexicon", "decl_used_constants": facet_gen_used}],
        }
        facet_res = lexicon_engine.verify_lean_dependency_alignment(LEXICON_DIR, facet_report, lean_dir=LEAN_DIR)
        self.assertFalse(facet_res["ok"])
        facet_errs = [e for e in facet_res["errors"] if e["code"] == "KERNEL_CORE_REF_FACET_VIOLATION"]
        self.assertTrue(
            any(e["cid"] == l0_first["cid"] and e["rule"] == "logic_root" for e in facet_errs), facet_res["errors"]
        )
        self.assertTrue(
            any(e["cid"] == upstream_node["cid"] and e["rule"] == "anti_backflow" and e["used_core"] == carrier_core_decl
                for e in facet_errs),
            facet_res["errors"],
        )
        self.assertNotIn("LOGIC_ROOT_CORE_DEPENDENCY_VIOLATION", {e["code"] for e in facet_res["errors"]})
        clean_report = {
            "mode": "audit-batch",
            "ok": True,
            "modules": [{"module": "GeneratedLexicon", "decl_used_constants": gen_used}],
        }
        clean_res = lexicon_engine.verify_lean_dependency_alignment(LEXICON_DIR, clean_report, lean_dir=LEAN_DIR)
        self.assertNotIn("KERNEL_CORE_REF_FACET_VIOLATION", {e["code"] for e in clean_res["errors"]})

        # 2. audit_document 对缺失显式 lexlock、空 doc_sha256、非 H scope.hypotheses 与损坏结构严格失效关闭
        with tempfile.TemporaryDirectory(prefix="test-audit-doc-hard-") as tmp:
            tdir = Path(tmp)
            doc_p = tdir / "draft.md"
            doc_p.write_text("讨论映射与集合的基本性质。\n", encoding="utf-8")
            missing_lock = tdir / "missing.lexlock.json"
            res_miss = lexicon_engine.audit_document(LEXICON_DIR, doc_p, missing_lock)
            self.assertFalse(res_miss["ok"])
            self.assertEqual([v["code"] for v in res_miss["violations"]], ["LEXLOCK_NOT_FOUND"])

            bad_json_lock = tdir / "bad.lexlock.json"
            bad_json_lock.write_text("{not-json", encoding="utf-8")
            res_badj = lexicon_engine.audit_document(LEXICON_DIR, doc_p, bad_json_lock)
            self.assertFalse(res_badj["ok"])
            self.assertEqual([v["code"] for v in res_badj["violations"]], ["INVALID_LEXLOCK_JSON"])

            mal_lock = tdir / "mal.lexlock.json"
            mal_lock.write_text(
                json.dumps({
                    "scope": {"hypotheses": ["集合", "不存在的假设"]},
                    "bindings": ["not_a_dict", {"span": [2, 4], "surface": "映射", "cid": "h_000000000000"}],
                    "counterexamples": "not_a_list",
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            res_mal = lexicon_engine.audit_document(LEXICON_DIR, doc_p, mal_lock)
            self.assertFalse(res_mal["ok"])
            mal_codes = {v["code"] for v in res_mal["violations"]}
            self.assertIn("MISSING_DOC_SHA256", mal_codes)
            self.assertIn("INVALID_SCOPE_HYPOTHESIS_REF", mal_codes)
            self.assertIn("INVALID_LEXLOCK_FIELD", mal_codes)
            self.assertIn("INVALID_BINDING_CID", mal_codes)

        # 3. verify_column_articles 拦截正文未登记定理/案例、未知 Lean 符号、YAML 类型混写与层级覆盖缺口
        col_dir = REPO_ROOT / "docs" / "axiom-column"
        with tempfile.TemporaryDirectory(prefix="test-col-hard-") as tmp:
            tcol = Path(tmp) / "col"
            shutil.copytree(col_dir, tcol)
            md0 = tcol / "01-quantifiers-roles-and-hierarchy.md"
            orig_txt = md0.read_text(encoding="utf-8")
            tampered = orig_txt.replace("article_id: \"CAE-COL-01\"", "article_id: [\"CAE-COL-01\"]") + (
                "\n正文漏登引用 `CaeAxioms.Core.discrete_error_upper_bound`、"
                "`CaeAxioms.Core.DomainOperatorKernel` 与 `CAE-AX-0035`。\n"
            )
            md0.write_text(tampered, encoding="utf-8")
            cres = lexicon_engine.verify_column_articles(tcol, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            self.assertFalse(cres["ok"])
            ccodes = {e["code"] for e in cres["errors"]}
            self.assertIn("COLUMN_FRONTMATTER_ERROR", ccodes)
            self.assertIn("COLUMN_UNLISTED_BODY_THEOREM", ccodes)
            self.assertIn("COLUMN_UNKNOWN_BODY_LEAN_SYMBOL", ccodes)
            self.assertIn("COLUMN_UNLISTED_BODY_CASE_ID", ccodes)

        # 4. panorama 载荷准确纳入 13 个学科扇区、4 组互斥前提、3 处认识论断口与 3 处已证非蕴涵
        payload = panorama.build_panorama_payload(LEXICON_DIR, CASES_PATH, LEAN_DIR, include_local=False)
        self.assertEqual(len(payload["facets"]), 13)
        self.assertEqual(len(payload["mutex_hypotheses"]), 4)
        self.assertEqual(len(payload["epistemic_gaps"]), 3)
        self.assertEqual(len(payload["proven_non_entailments"]), 3)

    def test_installed_skill_upstream_detection_and_cli_error_json(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-axioms-inst-") as tmp:
            tdir = Path(tmp).resolve()
            sim_skill = tdir / "installed_copy" / "skills" / "cae-axioms"
            (sim_skill / "scripts").mkdir(parents=True)
            for src in (
                REPO_ROOT / "runtime" / "l0_core" / "core.py",
                REPO_ROOT / "runtime" / "axioms" / "lexicon_engine.py",
                REPO_ROOT / "runtime" / "axioms" / "sequent_engine.py",
                REPO_ROOT / "runtime" / "axioms" / "panorama.py",
                REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py",
            ):
                shutil.copy2(src, sim_skill / "scripts" / src.name)
            shutil.copytree(LEXICON_DIR, sim_skill / "lexicon")
            (sim_skill / "cases").mkdir(parents=True)
            shutil.copy2(CASES_PATH, sim_skill / "cases" / "cases.jsonl")
            shutil.copytree(LEAN_DIR, sim_skill / "lean")

            sim_cli = str(sim_skill / "scripts" / "cae_axioms.py")
            # 1. 在上游仓库根目录及子目录运行已分发脚本，均应自动定位上游 packs 与 docs/axiom-column
            for run_cwd in (REPO_ROOT, REPO_ROOT / "docs"):
                p_exp_ok = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", sim_cli, "export-cases", "--check"],
                    cwd=run_cwd, capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(p_exp_ok.returncode, 0, f"{run_cwd}: {p_exp_ok.stdout}{p_exp_ok.stderr}")
                self.assertTrue(json.loads(p_exp_ok.stdout)["ok"])

            p_col_ok = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", sim_cli, "verify-column"],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_col_ok.returncode, 0, p_col_ok.stdout + p_col_ok.stderr)
            self.assertTrue(json.loads(p_col_ok.stdout)["ok"])

            # 1b. 在上游仓库启用 --include-local 却未指定仓外 --output 时必须拒绝，防止私人案例写入公开全貌视图
            p_loc_guard = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", sim_cli, "export-panorama", "--include-local"],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_loc_guard.returncode, 2, p_loc_guard.stdout + p_loc_guard.stderr)
            self.assertFalse(json.loads(p_loc_guard.stdout)["ok"])

            # 1c. Schema v2 五元专属字段严格互斥：给 positive 案例附加 paradox_anatomy 必须报错
            bad_excl_path = tdir / "bad_excl_cases.jsonl"
            sample_cases = [json.loads(ln) for ln in CASES_PATH.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
            pos_case = next(r for r in sample_cases if r.get("kind") == "positive")
            mutated_pos = dict(pos_case)
            mutated_pos["paradox_anatomy"] = {"thesis_a": "x"}
            bad_excl_path.write_text(json.dumps(mutated_pos, ensure_ascii=False) + "\n", encoding="utf-8")
            excl_res = lexicon_engine.verify_cases(LEXICON_DIR, bad_excl_path, lean_dir=LEAN_DIR, include_local=False)
            self.assertFalse(excl_res["ok"])
            self.assertIn("FORBIDDEN_KIND_EXCLUSIVE_FIELD", {str(e["code"]) for e in excl_res["errors"]})

            # 2. 在非上游空目录运行已分发脚本，应返回结构化 JSON 错误并退出 1
            empty_cwd = tdir / "empty_project"
            empty_cwd.mkdir()
            p_exp_miss = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", sim_cli, "export-cases", "--check"],
                cwd=empty_cwd, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_exp_miss.returncode, 1, p_exp_miss.stdout + p_exp_miss.stderr)
            self.assertFalse(json.loads(p_exp_miss.stdout)["ok"])

            p_col_miss = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", sim_cli, "verify-column"],
                cwd=empty_cwd, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_col_miss.returncode, 1, p_col_miss.stdout + p_col_miss.stderr)
            self.assertFalse(json.loads(p_col_miss.stdout)["ok"])

            # 3. slice 缺筛选项返回退出码 2；export-lean 缺失目录返回结构化 JSON（无 Python 堆栈）
            p_slice_err = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", sim_cli, "slice"],
                cwd=empty_cwd, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_slice_err.returncode, 2, p_slice_err.stdout + p_slice_err.stderr)
            self.assertFalse(json.loads(p_slice_err.stdout)["ok"])

            p_lean_err = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", sim_cli, "export-lean", "--lexicon-dir", str(tdir / "no_lex")],
                cwd=empty_cwd, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_lean_err.returncode, 1, p_lean_err.stdout + p_lean_err.stderr)
            self.assertEqual(p_lean_err.stderr.strip(), "")
            self.assertFalse(json.loads(p_lean_err.stdout)["ok"])

            # 4. 已分发脚本在仓库外空目录执行 check-ir --self-test 应完整通过 9 项自测
            p_ir_self = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", sim_cli, "check-ir", "--self-test"],
                cwd=empty_cwd, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_ir_self.returncode, 0, p_ir_self.stdout + p_ir_self.stderr)
            ir_self_data = json.loads(p_ir_self.stdout)
            self.assertTrue(ir_self_data["ok"], ir_self_data)
            self.assertEqual(ir_self_data["cases_passed"], 9)

    def test_v631_lexicon_audit_doc_anchors_column_and_panorama_guards(self) -> None:
        # 1. verify_lexicon 拦截无参数 G3 与 G1/G4 概念节点
        with tempfile.TemporaryDirectory(prefix="test-v631-lex-") as tmp:
            tdir = Path(tmp).resolve()
            lex_copy = tdir / "lexicon"
            shutil.copytree(LEXICON_DIR, lex_copy)
            cpath = lex_copy / "concepts.jsonl"
            orig_rows = [json.loads(l) for l in cpath.read_text(encoding="utf-8").splitlines() if l.strip()]

            # 无参数 G3 须被拦截
            mut_g3 = json.loads(json.dumps(orig_rows))
            for r in mut_g3:
                if r.get("gclass") == "G3":
                    r["params"] = []
                    break
            cpath.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in mut_g3) + "\n", encoding="utf-8")
            res_g3 = lexicon_engine.verify_lexicon(lex_copy)
            self.assertFalse(res_g3["ok"])
            self.assertTrue(any(e.get("code") == "G3_REQUIRES_EXPLICIT_PARAMS" for e in res_g3["errors"]), res_g3["errors"])

            # G1 概念节点须被拦截
            mut_g1 = json.loads(json.dumps(orig_rows))
            mut_g1[0]["gclass"] = "G1"
            cpath.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in mut_g1) + "\n", encoding="utf-8")
            res_g1 = lexicon_engine.verify_lexicon(lex_copy)
            self.assertFalse(res_g1["ok"])
            self.assertTrue(any(e.get("code") == "INVALID_CONCEPT_GCLASS" for e in res_g1["errors"]), res_g1["errors"])

        # 2. 纯逻辑根内核算术载体污染校验 (LOGIC_ROOT_KERNEL_ARITH_POLLUTION)
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        gen_used_stub = {}
        for node in state["nodes"]:
            cat = node.get("cat")
            cid = node["cid"]
            dname = (
                f"CaeAxioms.Generated.Concept_{cid}"
                if cat in ("P", "D")
                else (f"CaeAxioms.Generated.Hyp_{cid}" if cat == "H" else f"CaeAxioms.Generated.thm_{cid}")
            )
            gen_used_stub[dname] = list((node.get("lean_sig") or {}).get("core_refs") or [])
        fake_report = {
            "modules": [
                {
                    "module": "CoreSignatures",
                    "decl_used_constants": {},
                    "decl_used_arith_carriers": {"CaeAxioms.Core.forall_domain_antitone": ["Int"]},
                },
                {
                    "module": "GeneratedLexicon",
                    "decl_used_constants": gen_used_stub,
                    "decl_used_arith_carriers": {},
                },
            ]
        }
        arith_res = lexicon_engine.verify_lean_dependency_alignment(LEXICON_DIR, fake_report, LEAN_DIR)
        self.assertFalse(arith_res["ok"])
        self.assertTrue(any(e.get("code") == "LOGIC_ROOT_KERNEL_ARITH_POLLUTION" for e in arith_res["errors"]), arith_res["errors"])

        # 3. audit_document: 豁免 $...$ 数学公式与数学极值专名、豁免否定推演句式，并拦截 ORPHAN_LEXLOCK_BINDING
        by_name = {n["name_zh"]: n for n in state["nodes"]}
        h_pos_vol = by_name["正体积有限控制区域假设"]["cid"]
        g2_node = next(n for n in state["nodes"] if n.get("gclass") == "G2" and n.get("cat") == "P")
        doc_txt = f"由最大模原理与公式 $\\text{{极大}}$ 可知，不可由上式推出正体积有限控制区域假设；此处提及{g2_node['name_zh']}。"
        orphan_start = doc_txt.index(g2_node["name_zh"])
        orphan_end = orphan_start + len(g2_node["name_zh"])
        lock_obj = {
            "scope": {"hypotheses": [h_pos_vol], "params": {"K": "domain", "V": "vol_dom", "v_min": "1"}},
            "bindings": [{"span": [orphan_start, orphan_end], "surface": g2_node["name_zh"], "cid": g2_node["cid"]}],
        }
        with tempfile.TemporaryDirectory(prefix="test-v631-doc-") as tmp_doc:
            t_doc = Path(tmp_doc).resolve()
            dp = t_doc / "doc.md"
            lp = t_doc / "doc.lexlock.json"
            dp.write_text(doc_txt, encoding="utf-8")
            lp.write_text(json.dumps(lock_obj, ensure_ascii=False), encoding="utf-8")
            doc_res = lexicon_engine.audit_document(LEXICON_DIR, dp, lp)
        v_codes = {v["code"] for v in doc_res["violations"]}
        self.assertNotIn("BANNED_DEGREE_MODIFIER", v_codes, doc_res["violations"])
        self.assertNotIn("ILLEGAL_HYPOTHESIS_DERIVATION", v_codes, doc_res["violations"])
        self.assertIn("ORPHAN_LEXLOCK_BINDING", v_codes, doc_res["violations"])

        # 4. audit_project_anchors 拦截第二节混引第四节退役批次 (ANCHOR_SEC2_MIXES_RETIRED_BATCH)
        with tempfile.TemporaryDirectory(prefix="test-v631-anchor-") as tmp:
            proj = Path(tmp).resolve()
            (proj / "docs").mkdir()
            (proj / "docs" / "spec.md").write_text("active\n", encoding="utf-8")
            (proj / "docs" / "old.md").write_text("old\n", encoding="utf-8")
            (proj / ".cae").mkdir()
            anchor_file = proj / ".cae" / "project_anchors.md"
            anchor_file.write_text(
                "---\n"
                "active_batch_id: batch-2026-12-17-r2\n"
                "last_reorganized_at: 2026-12-17T08:00:00Z\n"
                "---\n\n"
                "# 课题活档案基准\n\n"
                "## 一、上位问题与核心建模假设\n"
                "- 有界域上满足显式边值条件与一致稳定误差上界。\n\n"
                "## 二、现役数据批次与单源指针\n"
                "- 现役数据批次：`batch-2026-12-17-r2`，参考旧批 `batch-2026-12-01-r1` 见 [说明](../docs/spec.md)。\n\n"
                "## 三、下位实现约定与表示边界\n"
                "- 局部参考坐标与显式推进。\n\n"
                "## 四、已否决支线与待提纯反例\n"
                "- [已否决] 退役批次 `batch-2026-12-01-r1`：证据见 [旧记录](../docs/old.md)。\n",
                encoding="utf-8",
            )
            anc_res = lexicon_engine.audit_project_anchors(anchor_file, proj, LEXICON_DIR)
            self.assertFalse(anc_res["ok"])
            self.assertTrue(any(v["code"] == "ANCHOR_SEC2_MIXES_RETIRED_BATCH" for v in anc_res["violations"]), anc_res["violations"])

        # 5. verify_column_articles: 支持表格单元格中转义 \|，拦截畸形案例编号与头部孤立 case_ids
        with tempfile.TemporaryDirectory(prefix="test-v631-col-") as tmp:
            col_copy = Path(tmp).resolve() / "col"
            shutil.copytree(REPO_ROOT / "docs" / "axiom-column", col_copy)
            f01 = col_copy / "01-quantifiers-roles-and-hierarchy.md"
            txt01 = f01.read_text(encoding="utf-8")
            # 单元格内合法转义 \| 不得导致列数误拆
            txt01_esc = txt01.replace("`CaeAxioms.Core.forall_domain_antitone` |", r"`CaeAxioms.Core.forall_domain_antitone`（形如 $A \| B$） |", 1)
            f01.write_text(txt01_esc, encoding="utf-8")
            res_esc = lexicon_engine.verify_column_articles(col_copy, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            self.assertTrue(res_esc["ok"], res_esc["errors"])

            # 注入畸形案例编号 CAE-AX-001（仅 3 位数字）与头部孤立 case_id CAE-AX-0071
            txt01_bad = txt01.replace("  - CAE-AX-0015\n", "  - CAE-AX-0015\n  - CAE-AX-0071\n", 1) + "\n注：误写编号 CAE-AX-001。\n"
            f01.write_text(txt01_bad, encoding="utf-8")
            res_bad_col = lexicon_engine.verify_column_articles(col_copy, LEXICON_DIR, CASES_PATH, LEAN_DIR)
            self.assertFalse(res_bad_col["ok"])
            bad_col_codes = {e["code"] for e in res_bad_col["errors"]}
            self.assertIn("COLUMN_MALFORMED_CASE_ID", bad_col_codes, res_bad_col["errors"])
            self.assertIn("COLUMN_ORPHAN_FRONTMATTER_CASE_ID", bad_col_codes, res_bad_col["errors"])

        # 6. export-panorama --include-local 拦截上游配置仓库内任意输出路径
        cli_path = str(REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py")
        p_in_repo = subprocess.run(
            [
                sys.executable, "-B", "-X", "utf8", cli_path, "export-panorama",
                "--include-local", "--output", str(REPO_ROOT / ".cae" / "forbidden_local_panorama.html"),
            ],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(p_in_repo.returncode, 2, p_in_repo.stdout + p_in_repo.stderr)
        self.assertIn("禁止写入上游仓库目录内任何路径", json.loads(p_in_repo.stdout).get("error", ""))

    def test_v640_first_principles_3d_dag_explosion_gaps_and_c0_reference(self) -> None:
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        self.assertEqual(state["concept_count"], 125)
        self.assertEqual(state["active_count"], 125)
        self.assertNotIn("rejected_count", state)
        self.assertEqual(state["max_topo_depth"], 7)
        self.assertEqual(len(state["mutex_hypotheses"]), 4)
        self.assertEqual(len(state["epistemic_gaps"]), 3)
        self.assertEqual(len(state["proven_non_entailments"]), 3)

        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}
        gr_cid = by_name["动态时空度规曲率响应假设"]
        gal_cid = by_name["正质量伽利略平行轴变换假设"]
        qm_cid = by_name["量子非对易投影测量反作用假设"]
        c0_cid = by_name["连续错开参考空间同残差投影对照定理"]
        dom_cid = by_name["集合"]
        carrier_cid = by_name["正权离散求积载体假设"]
        gr_thm_cid = by_name["有源动态度规偏离平直背景定理"]
        smooth_qv_cid = by_name["光滑有界变差零二次变差路径假设"]
        brownian_qv_cid = by_name["布朗粗糙路径非零二次变差假设"]
        bilinear_metric_cid = by_name["双线性度规张量"]
        riemann_cid = by_name["黎曼正定度规零锥排除定理"]
        add_grp_cid = by_name["可消去交换加法群"]
        synth_cid = by_name["预层斯托克斯与连续错开参考汇合定理"]
        marginal_cid = by_name["有限维边缘投影测度同像不可分定理"]
        ito_cid = by_name["布朗非零二次变差伊藤二阶修正定理"]

        # 1. C0 连续错开参考空间节点具备高单向拓扑深度与跨扇区依赖（依赖逻辑根、代数与求积载体）
        self.assertGreaterEqual(state["closure"][c0_cid]["topo_depth"], 5)
        self.assertIn(dom_cid, state["closure"][c0_cid]["upstream_cids"])

        # 2. analyze_pair_paths 四态分离：无矛盾多路径 / 认识论不完备断口 / 已证数学非蕴涵 / 互斥爆炸原理冲突
        res_ok = lexicon_engine.analyze_pair_paths(state, dom_cid, c0_cid)
        self.assertEqual(res_ok["status"], "CONSISTENT_MULTI_PATH", res_ok)
        self.assertGreaterEqual(len(res_ok["consistent_paths"]), 1)
        self.assertEqual(res_ok["joint_conflicts"], [])

        res_gap = lexicon_engine.analyze_pair_paths(state, gr_cid, qm_cid)
        self.assertEqual(res_gap["status"], "EPISTEMIC_INCOMPLETENESS_GAP", res_gap)
        self.assertEqual(res_gap["consistent_paths"], [])
        self.assertEqual(res_gap["joint_conflicts"], [])
        self.assertGreaterEqual(len(res_gap["epistemic_gaps"]), 1)

        res_boom = lexicon_engine.analyze_pair_paths(state, gr_cid, gal_cid)
        self.assertEqual(res_boom["status"], "CONTRADICTION_EXPLOSION", res_boom)
        self.assertGreaterEqual(len(res_boom["joint_conflicts"]), 1)

        # 2b. 第 13 扇区与预层/斯托克斯/黎曼分岔四态路径验证（含已证非蕴涵优先返回）
        res_sde_boom = lexicon_engine.analyze_pair_paths(state, smooth_qv_cid, brownian_qv_cid)
        self.assertEqual(res_sde_boom["status"], "CONTRADICTION_EXPLOSION", res_sde_boom)
        self.assertGreaterEqual(len(res_sde_boom["joint_conflicts"]), 1)

        res_riemann = lexicon_engine.analyze_pair_paths(state, bilinear_metric_cid, riemann_cid)
        self.assertEqual(res_riemann["status"], "CONSISTENT_MULTI_PATH", res_riemann)
        self.assertGreaterEqual(len(res_riemann["consistent_paths"]), 1)
        self.assertEqual(res_riemann["joint_conflicts"], [])

        res_synth = lexicon_engine.analyze_pair_paths(state, add_grp_cid, synth_cid)
        self.assertEqual(res_synth["status"], "CONSISTENT_MULTI_PATH", res_synth)
        self.assertGreaterEqual(len(res_synth["consistent_paths"]), 2)
        self.assertEqual(res_synth["joint_conflicts"], [])

        res_sde_nonent = lexicon_engine.analyze_pair_paths(state, marginal_cid, ito_cid)
        self.assertEqual(res_sde_nonent["status"], "PROVEN_NON_ENTAILMENT", res_sde_nonent)
        self.assertEqual(res_sde_nonent["consistent_paths"], [])
        self.assertEqual(res_sde_nonent["joint_conflicts"], [])
        self.assertGreaterEqual(len(res_sde_nonent["proven_non_entailments"]), 1)

        # 2c. P1-15: verify_reference_manuals 静态核验通过且拦截虚构 Lean 符号
        ref_ok = lexicon_engine.verify_reference_manuals(SKILL_ROOT / "references", LEXICON_DIR, LEAN_DIR)
        self.assertTrue(ref_ok["ok"], ref_ok["errors"])
        self.assertEqual(ref_ok["file_count"], 4)
        self.assertGreaterEqual(ref_ok["checked_symbols"], 100)
        with tempfile.TemporaryDirectory(prefix="test-v640-refs-") as tmp_ref:
            rcopy = Path(tmp_ref) / "refs"
            shutil.copytree(SKILL_ROOT / "references", rcopy)
            first_ref = sorted(rcopy.glob("*.md"))[0]
            first_ref.write_text(
                first_ref.read_text(encoding="utf-8") + "\n虚构符号 `CaeAxioms.Core.nonexistent_ref_thm`。\n",
                encoding="utf-8",
            )
            ref_bad = lexicon_engine.verify_reference_manuals(rcopy, LEXICON_DIR, LEAN_DIR)
            self.assertFalse(ref_bad["ok"])
            self.assertTrue(any(e.get("code") == "REFERENCE_UNKNOWN_LEAN_SYMBOL" for e in ref_bad["errors"]), ref_bad["errors"])

        # 3. 防倒灌规则（物理 H 依赖离散求积载体或有限计算机器 -> ANTI_BACKFLOW_VIOLATION）、
        #    同链互斥假设（CHAIN_HYPOTHESIS_CONTRADICTION）与断口混淆拦截（EPISTEMIC_GAP_CONFLATED_WITH_MUTEX）
        with tempfile.TemporaryDirectory(prefix="test-v640-dag-") as tmp:
            td = Path(tmp)
            lex_copy = td / "lexicon"
            shutil.copytree(LEXICON_DIR, lex_copy)
            c_path = lex_copy / "concepts.jsonl"
            g_path = lex_copy / "grammar_core.json"

            lines = [json.loads(ln) for ln in c_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            by_cid_raw = {n["cid"]: n for n in lines}

            bad_h = json.loads(json.dumps(by_cid_raw[gr_cid]))
            bad_h["name_zh"] = "测试倒灌物理假设"
            bad_h["aliases"] = []
            bad_h["conditions"] = list(bad_h.get("conditions") or []) + [carrier_cid]
            bad_h["cid"] = lexicon_engine.compute_concept_cid(bad_h)

            bad_t = json.loads(json.dumps(by_cid_raw[gr_thm_cid]))
            bad_t["name_zh"] = "测试爆炸冲突命题"
            bad_t["aliases"] = []
            bad_t["conditions"] = [gr_cid, gal_cid]
            bad_t["cid"] = lexicon_engine.compute_concept_cid(bad_t)

            # 3b. 11 扇区全域防倒灌：纯数学代数算子 T 节点依赖离散载体同样触发 ANTI_BACKFLOW_VIOLATION
            bad_math_t = json.loads(json.dumps(by_cid_raw[by_name["反对称对偶项求和抵消恒等式"]]))
            bad_math_t["name_zh"] = "测试倒灌纯数学定理"
            bad_math_t["aliases"] = []
            bad_math_t["conditions"] = list(bad_math_t.get("conditions") or []) + [carrier_cid]
            bad_math_t["cid"] = lexicon_engine.compute_concept_cid(bad_math_t)

            c_path.write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in [*lines, bad_h, bad_t, bad_math_t]) + "\n",
                encoding="utf-8",
            )
            g_obj = json.loads(g_path.read_text(encoding="utf-8"))
            g_obj["epistemic_gaps"].append({
                "from_cid": gr_cid,
                "to_cid": gal_cid,
                "title_zh": "非法混同爆炸与断口",
                "missing_bridge_zh": "测试拦截",
            })
            g_obj["epistemic_gaps"].append({
                "from_cid": dom_cid,
                "to_cid": c0_cid,
                "title_zh": "非法标记已连通对为断口",
                "missing_bridge_zh": "测试拦截",
            })
            g_path.write_text(json.dumps(g_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            bad_res = lexicon_engine.verify_lexicon(lex_copy)
            bad_codes = {e["code"] for e in bad_res["errors"]}
            self.assertFalse(bad_res["ok"])
            backflow_names = {
                e.get("name_zh") for e in bad_res["errors"] if e["code"] == "ANTI_BACKFLOW_VIOLATION"
            }
            self.assertIn("测试倒灌物理假设", backflow_names, bad_res["errors"])
            self.assertIn("测试倒灌纯数学定理", backflow_names, bad_res["errors"])
            self.assertIn("CHAIN_HYPOTHESIS_CONTRADICTION", bad_codes, bad_res["errors"])
            self.assertIn("EPISTEMIC_GAP_CONFLATED_WITH_MUTEX", bad_codes, bad_res["errors"])
            self.assertIn("EPISTEMIC_GAP_ALREADY_CONNECTED", bad_codes, bad_res["errors"])

            # 4. audit-doc 与 verify-cases 同时检测互斥爆炸前提
            doc_f = td / "conflict_doc.md"
            doc_f.write_text(
                "本文同时引入动态时空度规曲率响应假设与正质量伽利略平行轴变换假设。\n",
                encoding="utf-8",
            )
            aud = lexicon_engine.audit_document(LEXICON_DIR, doc_f, None)
            self.assertFalse(aud["ok"], aud)
            self.assertIn(
                "CHAIN_HYPOTHESIS_CONTRADICTION",
                {v["code"] for v in aud["violations"]},
                aud["violations"],
            )

            base_case_line = next(
                ln for ln in CASES_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()
            )
            bad_case = json.loads(base_case_line)
            bad_case["case_id"] = "CAE-AX-9999"
            bad_case["title"] = "互斥前提污染案例"
            bad_case["concept_cids"] = [gr_cid, gal_cid]
            bad_case["depends_on_cases"] = []
            bad_cases_f = td / "bad_cases.jsonl"
            bad_cases_f.write_text(json.dumps(bad_case, ensure_ascii=False) + "\n", encoding="utf-8")
            cres = lexicon_engine.verify_cases(LEXICON_DIR, bad_cases_f, lean_dir=LEAN_DIR, include_local=False)
            self.assertFalse(cres["ok"], cres)
            self.assertIn("CASE_HYPOTHESIS_CONTRADICTION", {e["code"] for e in cres["errors"]}, cres["errors"])

    def test_v640_logic_root_registry_and_core_facet_negative_guards(self) -> None:
        """纯逻辑根隔离、互斥与已证非蕴涵登记表、Core 扇区登记及语法核心表旧字段的失败判据。"""
        state = lexicon_engine.verify_lexicon(LEXICON_DIR)
        self.assertTrue(state["ok"], state["errors"])
        by_name = {n["name_zh"]: n["cid"] for n in state["nodes"]}
        gr_cid = by_name["动态时空度规曲率响应假设"]
        gal_cid = by_name["正质量伽利略平行轴变换假设"]
        dom_cid = by_name["集合"]
        c0_cid = by_name["连续错开参考空间同残差投影对照定理"]
        lroot_p = next(n for n in state["nodes"] if n["facets"] == ["logic_identifiability"] and n["cat"] == "P")
        alg_node = next(n for n in state["nodes"] if (n.get("facets") or [""])[0] == "algebra_operator")
        non_h_cid = lroot_p["cid"]

        with tempfile.TemporaryDirectory(prefix="test-v640-neg-") as tmp:
            td = Path(tmp)
            lex_copy = td / "lexicon"
            shutil.copytree(LEXICON_DIR, lex_copy)
            c_path = lex_copy / "concepts.jsonl"
            g_path = lex_copy / "grammar_core.json"
            lines = [json.loads(ln) for ln in c_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            by_cid_raw = {n["cid"]: n for n in lines}

            # 纯逻辑根概念依赖非逻辑根概念
            leak = json.loads(json.dumps(by_cid_raw[lroot_p["cid"]]))
            leak["name_zh"] = "测试逻辑根越界概念"
            leak["aliases"] = []
            leak["conditions"] = list(leak.get("conditions") or []) + [alg_node["cid"]]
            leak["cid"] = lexicon_engine.compute_concept_cid(leak)
            # 纯逻辑根扇区登记 H 类假设
            lroot_h = json.loads(json.dumps(by_cid_raw[lroot_p["cid"]]))
            lroot_h["name_zh"] = "测试逻辑根假设"
            lroot_h["aliases"] = []
            lroot_h["cat"] = "H"
            lroot_h["cid"] = lexicon_engine.compute_concept_cid(lroot_h)
            c_path.write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in [*lines, leak, lroot_h]) + "\n",
                encoding="utf-8",
            )

            g_obj = json.loads(g_path.read_text(encoding="utf-8"))
            first_gap = g_obj["epistemic_gaps"][0]
            g_obj["proven_non_entailments"].extend([
                {"from_cid": gr_cid, "to_cid": gal_cid, "title_zh": "混同互斥", "missing_bridge_zh": "测试"},
                {"from_cid": first_gap["from_cid"], "to_cid": first_gap["to_cid"], "title_zh": "与断口重叠", "missing_bridge_zh": "测试"},
                {"from_cid": dom_cid, "to_cid": c0_cid, "title_zh": "已连通", "missing_bridge_zh": "测试"},
            ])
            g_obj["mutex_hypotheses"].extend([
                {"cid_a": gr_cid, "cid_b": non_h_cid, "reason_zh": "非 H 类"},
                {"cid_a": gr_cid, "cid_b": gal_cid, "reason_zh": ""},
                {"cid_a": gr_cid, "cid_b": "h_000000000000", "reason_zh": "未知"},
            ])
            g_path.write_text(json.dumps(g_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            bad = lexicon_engine.verify_lexicon(lex_copy)
            self.assertFalse(bad["ok"])
            errs = bad["errors"]
            codes = {e["code"] for e in errs}
            self.assertTrue(
                any(e["code"] == "LOGIC_ROOT_NON_LOGIC_DEPENDENCY" and e.get("name_zh") == "测试逻辑根越界概念" for e in errs),
                errs,
            )
            self.assertTrue(
                any(e["code"] == "HYPOTHESIS_FORBIDDEN_IN_LOGIC_ROOT" and e.get("name_zh") == "测试逻辑根假设" for e in errs),
                errs,
            )
            for code in (
                "PROVEN_NON_ENTAILMENT_CONFLATED_WITH_MUTEX",
                "PROVEN_NON_ENTAILMENT_OVERLAPS_GAP",
                "PROVEN_NON_ENTAILMENT_ALREADY_CONNECTED",
                "MUTEX_HYPOTHESIS_REQUIRES_CAT_H",
                "MUTEX_HYPOTHESIS_MISSING_REASON",
                "UNKNOWN_MUTEX_HYPOTHESIS_CID",
            ):
                self.assertIn(code, codes, errs)

            # 语法核心表残留旧层号字段或注入非法扇区键均直接拒绝
            base_g = json.loads((LEXICON_DIR / "grammar_core.json").read_text(encoding="utf-8"))
            g_layers = json.loads(json.dumps(base_g))
            g_layers["layers_order"] = {"L0": 0}
            g_path.write_text(json.dumps(g_layers, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "layers_order"):
                lexicon_engine.load_grammar_core(lex_copy)
            g_extra = json.loads(json.dumps(base_g))
            g_extra["facets_catalog"]["x -/\naxiom evil"] = {"title_zh": "注入", "sector_index": 99, "color": "#000000"}
            g_path.write_text(json.dumps(g_extra, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "facets_catalog"):
                lexicon_engine.load_grammar_core(lex_copy)

            # CoreSignatures 声明与扇区登记表双向一致：未登记与过期登记均报错
            lean_copy = td / "lean"
            shutil.copytree(LEAN_DIR, lean_copy)
            core_f = lean_copy / "CoreSignatures.lean"
            core_text = core_f.read_text(encoding="utf-8")
            end_marker = "end CaeAxioms.Core"
            self.assertIn(end_marker, core_text)
            core_f.write_text(
                core_text.replace(end_marker, "theorem unregistered_probe_decl : True := trivial\n\n" + end_marker, 1),
                encoding="utf-8",
            )
            stale_key = "stale_probe_registered_decl"
            original_facets = lexicon_engine.CORE_DECL_FACETS
            patched = dict(original_facets)
            patched[stale_key] = "algebra_operator"
            lexicon_engine.CORE_DECL_FACETS = patched
            try:
                reg_res = lexicon_engine.verify_lean_dependency_alignment(
                    LEXICON_DIR,
                    {"mode": "audit-batch", "ok": True, "modules": [{"module": "GeneratedLexicon", "decl_used_constants": {}}]},
                    lean_dir=lean_copy,
                )
            finally:
                lexicon_engine.CORE_DECL_FACETS = original_facets
            reg_errs = reg_res["errors"]
            self.assertTrue(
                any(e["code"] == "UNREGISTERED_CORE_FACET" and "unregistered_probe_decl" in str(e.get("decl")) for e in reg_errs),
                reg_errs,
            )
            self.assertTrue(
                any(e["code"] == "STALE_CORE_FACET" and e.get("decl") == stale_key for e in reg_errs),
                reg_errs,
            )


class TestSequentEngineAndPacket(unittest.TestCase):
    """覆盖带类型相继式演算核、定义域限定前提、保守定义、词表桥接、声明有限模型、Lean 4.36.0 对象绑定与保真包导出。"""

    def _base_mp_ir(self) -> dict[str, object]:
        return {
            "schema": "typed_sequent_dag_ir_v1",
            "logic_root_only": True,
            "sorts": [{"name": "Elem"}],
            "operators": [
                {"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                {"name": "Q", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
            ],
            "claimed_premises": [
                {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]},
                {
                    "context": [{"var": "x", "sort": "Elem"}],
                    "formula": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]],
                },
            ],
            "steps": [
                {"id": "p1", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                {"id": "p2", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]], "source": "open_premise"},
                {
                    "id": "s_mp",
                    "context": [{"var": "x", "sort": "Elem"}],
                    "inputs": [
                        ["app", "P", [["var", "x"]]],
                        ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]],
                    ],
                    "output": ["app", "Q", [["var", "x"]]],
                    "source": "standard_sig",
                    "rule": "modus_ponens",
                    "input_steps": ["p1", "p2"],
                },
            ],
            "target_step_id": "s_mp",
        }

    def test_distinct_open_premises_and_replay_evidence(self) -> None:
        ir = self._base_mp_ir()
        result = sequent_engine.evaluate_sequent_ir(ir, REPO_ROOT)
        self.assertTrue(result["ok"])
        self.assertFalse(result["lean_signature_verified"])
        self.assertEqual(result["verdict"], "GRAPH_TYPECHECKED_UNCOMPILED")
        missing = sequent_engine.evaluate_sequent_ir(ir, REPO_ROOT, run_lean=True)
        self.assertEqual(missing["error_code"], "LEAN_RUNNER_REQUIRED")
        static = sequent_engine.evaluate_sequent_ir(ir, REPO_ROOT, run_lean=True,
                                                   lean_runner=lambda **kw: {"ok": True, "lean_executed": False})
        self.assertFalse(static["ok"])
        self.assertFalse(static["lean_signature_verified"])
        steps = ir["steps"]
        first = ["forall", "u", "Elem", None, ["app", "P", ["u"]]]
        alpha = ["forall", "v", "Elem", None, ["app", "P", ["v"]]]
        steps[0].update(output=first)
        steps[1].update(output=alpha)
        steps[2].update(rule="and_intro", inputs=[first, alpha], output=["and", first, alpha])
        ir["claimed_premises"] = []
        missing = sequent_engine.evaluate_sequent_ir(ir, REPO_ROOT)
        self.assertEqual(missing["verdict"], "PREMISE_DEFICIT_DETERMINED")
        self.assertEqual(missing["deficit_count"], 1)
        self.assertEqual(missing["deficit"][0]["step_ids"], ["p1", "p2"])
        self.assertEqual(len(missing["downgraded_sequent"]["augmented_premises"]), 1)
        self.assertIn("p1、p2", sequent_engine.render_markdown_report(missing))
        ir["claimed_premises"] = [{"context": [], "formula": alpha}]
        self.assertEqual(sequent_engine.evaluate_sequent_ir(ir, REPO_ROOT)["deficit_count"], 0)
        ir["claimed_premises"] = []
        steps[1]["output"] = ["app", "P", ["x"]]
        steps[2].update(inputs=[first, steps[1]["output"]], output=["and", first, steps[1]["output"]])
        self.assertEqual(sequent_engine.evaluate_sequent_ir(ir, REPO_ROOT)["deficit_count"], 2)

    def test_every_standard_rule_with_valid_and_invalid_conclusion(self) -> None:
        def ctx(*names):
            return [{"var": name, "sort": "A"} for name in names]

        def app(name, var):
            return ["app", name, [var]]

        def quantify(kind, body, guard=None):
            return [kind, "u", "A", guard, body]

        def standard(name, inputs, output, refs, context, **kwargs):
            return dict(id="target", source="standard_sig", rule=name, inputs=inputs, output=output,
                        input_steps=refs, context=context, **kwargs)

        base = dict(schema="typed_sequent_dag_ir_v1", logic_root_only=True, sorts=[{"name": "A"}],
                    operators=[dict(name=k, params=ctx("x"), ret_sort="Prop") for k in ("P", "Q", "G")],
                    target_step_id="target")
        a, b, c = (app("P", var) for var in ("x", "y", "z"))
        d, e = ["eq", "x", "y"], ["eq", "y", "z"]
        p, q, g = (app(name, "u") for name in ("P", "Q", "G"))
        cases = [
            ("id", [a], a),
            ("and_intro", [a, b], ["and", a, b]),
            ("and_elim_left", [["and", a, b]], a),
            ("and_elim_right", [["and", a, b]], b),
            ("or_intro_left", [a], ["or", a, b]),
            ("or_intro_right", [b], ["or", a, b]),
            ("modus_ponens", [a, ["imp", a, b]], b),
            ("imp_trans", [["imp", a, b], ["imp", b, c]], ["imp", a, c]),
            ("contrapositive", [["imp", a, b]], ["imp", ["not", b], ["not", a]]),
            ("iff_elim_mp", [a, ["iff", a, b]], b),
            ("iff_elim_mpr", [b, ["iff", a, b]], a),
            ("iff_intro", [["imp", a, b], ["imp", b, a]], ["iff", a, b]),
            ("eq_refl", [], ["eq", "x", "x"]),
            ("eq_symm", [d], ["eq", "y", "x"]),
            ("eq_trans", [d, e], ["eq", "x", "z"]),
            ("eq_subst", [d, a], b, dict(schema_var="v", schema_pattern=app("P", "v"))),
            ("forall_elim", [quantify("forall", p)], a, dict(witness_term="x")),
            ("exists_intro", [a], quantify("exists", p), dict(witness_term="x")),
            ("forall_to_exists_inhabited", [quantify("forall", p), quantify("exists", g)], quantify("exists", p)),
        ]
        for rule in ("forall_domain_narrow", "forall_guard_narrow"):
            cases.append((rule, [quantify("forall", ["imp", g, q]), quantify("forall", p, q)],
                          quantify("forall", p, g)))
        context = ctx("x", "y", "z")
        samples = {}
        for rule, inputs, out, *options in cases:
            upstream = [dict(id=f"h{i}", context=context, output=v, source="open_premise")
                        for i, v in enumerate(inputs)]
            target = standard(rule, inputs, out, [h["id"] for h in upstream], context, **(options[0] if options else {}))
            samples[rule] = dict(**base, claimed_premises=[dict(context=context, formula=v) for v in inputs],
                                 steps=[*upstream, target])
        samples["forall_intro"] = dict(**base, steps=[
            {**standard("eq_refl", [], ["eq", "x", "x"], [], ctx("x")), "id": "h"},
            standard("forall_intro", [], quantify("forall", ["eq", "u", "u"]), ["h"], []),
        ])
        unique = quantify("exists_unique", ["eq", "u", "x"])
        samples["def_spec_intro"] = dict(
            **base, definitions=[dict(kind="function", name="F", params=ctx("x"), ret_sort="A", result_var="u",
                                     spec_body=["eq", "u", "x"], uniqueness_step_id="h")],
            claimed_premises=[dict(context=ctx("x"), formula=unique)],
            steps=[dict(id="h", context=ctx("x"), output=unique, source="open_premise"),
                   standard("def_spec_intro", [], ["eq", app("F", "x"), "x"], ["h"], ctx("x"),
                            def_name="F", def_args=["x"])],
        )
        self.assertEqual(set(samples), sequent_engine._STANDARD_RULES)
        for rule, sample in samples.items():
            with self.subTest(rule=rule):
                valid = sequent_engine.evaluate_sequent_ir(sample, REPO_ROOT)
                self.assertTrue(valid["ok"], valid)
                self.assertEqual(valid["verdict"], "GRAPH_TYPECHECKED_UNCOMPILED")
                self.assertFalse(valid["lean_signature_verified"])
                target = sample["steps"][-1]
                target["output"] = ["not", target["output"]]
                invalid = sequent_engine.evaluate_sequent_ir(sample, REPO_ROOT)
                self.assertFalse(invalid["ok"], invalid)
                self.assertTrue(any(g["kind"] == "RULE_PORT_MISMATCH" for g in invalid["unbridged_gaps"]), invalid)

    def test_guarded_quantifier_rule_branches(self) -> None:
        def ctx(*names):
            return [{"var": name, "sort": "A"} for name in names]

        def app(name, var):
            return ["app", name, [var]]

        def quantify(kind, body, guard=None):
            return [kind, "u", "A", guard, body]

        def standard(name, inputs, output, refs, context, **kwargs):
            return dict(id="target", source="standard_sig", rule=name, inputs=inputs, output=output,
                        input_steps=refs, context=context, **kwargs)

        base = dict(schema="typed_sequent_dag_ir_v1", logic_root_only=True, sorts=[{"name": "A"}],
                    operators=[dict(name=k, params=ctx("x"), ret_sort="Prop") for k in ("P", "Q", "G")],
                    target_step_id="target")
        px, gx = app("P", "x"), app("G", "x")
        forall_g = quantify("forall", app("P", "u"), app("G", "u"))
        exists_g = quantify("exists", app("P", "u"), app("G", "u"))
        exists_gx = quantify("exists", app("G", "u"))
        context = ctx("x")
        cases = {
            "forall_elim": standard("forall_elim", [forall_g, gx], px, ["h0", "h1"], context,
                                    witness_term="x"),
            "exists_intro": standard("exists_intro", [gx, px], exists_g, ["h0", "h1"], context,
                                     witness_term="x"),
            "forall_to_exists_inhabited": standard("forall_to_exists_inhabited", [forall_g, exists_gx],
                                                    exists_g, ["h0", "h1"], []),
        }
        for rule, target in cases.items():
            with self.subTest(rule=rule):
                upstream = [dict(id=f"h{i}", context=target["context"], output=v, source="open_premise")
                            for i, v in enumerate(target["inputs"])]
                sample = dict(**base, claimed_premises=[dict(context=target["context"], formula=v) for v in target["inputs"]],
                              steps=[*upstream, target])
                valid = sequent_engine.evaluate_sequent_ir(sample, REPO_ROOT)
                self.assertTrue(valid["ok"], valid)
                self.assertFalse(valid["lean_signature_verified"])
                target["output"] = ["not", target["output"]]
                invalid = sequent_engine.evaluate_sequent_ir(sample, REPO_ROOT)
                self.assertFalse(invalid["ok"], invalid)
                self.assertTrue(any(g["kind"] == "RULE_PORT_MISMATCH" for g in invalid["unbridged_gaps"]), invalid)

    def test_strict_json_rejects_bom_duplicate_keys_and_nonfinite(self) -> None:
        with self.assertRaises(sequent_engine.SequentError) as cm_bom:
            sequent_engine.load_strict_json(b"\xef\xbb\xbf{}")
        self.assertEqual(cm_bom.exception.code, "BOM_REJECTED")

        with self.assertRaises(sequent_engine.SequentError) as cm_dup:
            sequent_engine.load_strict_json(b'{"a": 1, "a": 2}')
        self.assertEqual(cm_dup.exception.code, "DUPLICATE_JSON_KEY")

        for tok in (b'{"a": NaN}', b'{"a": Infinity}', b'{"a": -Infinity}', b'{"a": 1e999}', b'{"a": -1e999}'):
            with self.assertRaises(sequent_engine.SequentError) as cm_nf:
                sequent_engine.load_strict_json(tok)
            self.assertEqual(cm_nf.exception.code, "NON_FINITE_NUMBER")

    def test_domain_conditions_alias_duplicate_and_missing_check(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-seq-dc-") as tmp:
            proj = Path(tmp).resolve()
            # 1) 旧键 guards 缺失前提 -> MISSING_DOMAIN_CONDITION
            ir_legacy = {
                "schema": "typed_sequent_dag_ir_v1",
                "pure_math_only": True,
                "sorts": [{"name": "Num"}],
                "operators": [
                    {"name": "NonZero", "params": [{"var": "b", "sort": "Num"}], "ret_sort": "Prop"},
                    {"name": "Inv", "params": [{"var": "b", "sort": "Num"}], "ret_sort": "Num", "guards": [["app", "NonZero", [["var", "b"]]]]},
                ],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "s_refl",
                        "context": [{"var": "b", "sort": "Num"}],
                        "inputs": [],
                        "output": ["eq", ["app", "Inv", [["var", "b"]]], ["app", "Inv", [["var", "b"]]]],
                        "source": "standard_sig",
                        "rule": "eq_refl",
                        "input_steps": [],
                    },
                ],
                "target_step_id": "s_refl",
            }
            r_miss = sequent_engine.evaluate_sequent_ir(ir_legacy, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_miss["error_code"], "MISSING_DOMAIN_CONDITION")

            # 改由前提携带 NonZero(b) -> 兼容 guards 键并合法通过
            ir_ok_guards = {
                "schema": "typed_sequent_dag_ir_v1",
                "pure_math_only": True,
                "sorts": [{"name": "Num"}],
                "operators": [
                    {"name": "NonZero", "params": [{"var": "b", "sort": "Num"}], "ret_sort": "Prop"},
                    {"name": "Inv", "params": [{"var": "b", "sort": "Num"}], "ret_sort": "Num", "guards": [["app", "NonZero", [["var", "b"]]]]},
                    {"name": "Positive", "params": [{"var": "x", "sort": "Num"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [{"var": "b", "sort": "Num"}], "formula": ["and", ["app", "NonZero", [["var", "b"]]], ["app", "Positive", [["app", "Inv", [["var", "b"]]]]]]},
                ],
                "steps": [
                    {
                        "id": "p_and",
                        "context": [{"var": "b", "sort": "Num"}],
                        "inputs": [],
                        "output": ["and", ["app", "NonZero", [["var", "b"]]], ["app", "Positive", [["app", "Inv", [["var", "b"]]]]]],
                        "source": "open_premise",
                    },
                    {
                        "id": "s_pos",
                        "context": [{"var": "b", "sort": "Num"}],
                        "inputs": [["and", ["app", "NonZero", [["var", "b"]]], ["app", "Positive", [["app", "Inv", [["var", "b"]]]]]]],
                        "output": ["app", "Positive", [["app", "Inv", [["var", "b"]]]]],
                        "source": "standard_sig",
                        "rule": "and_elim_right",
                        "input_steps": ["p_and"],
                    },
                ],
                "target_step_id": "s_pos",
            }
            r_ok = sequent_engine.evaluate_sequent_ir(ir_ok_guards, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertTrue(r_ok["ok"], r_ok)

            # 2) 同对象同时声明 domain_conditions 与 guards 必须拒绝
            ir_dup = json.loads(json.dumps(ir_ok_guards))
            ir_dup["operators"][1]["domain_conditions"] = [["app", "NonZero", [["var", "b"]]]]
            r_dup = sequent_engine.evaluate_sequent_ir(ir_dup, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_dup["error_code"], "DUPLICATE_DOMAIN_CONDITION_KEY")

    def test_conservative_defs_rules_port_mismatch_and_concept_cids(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-seq-rules-") as tmp:
            proj = Path(tmp).resolve()
            # 1) 循环保守谓词定义被阻断
            ir_cyc = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [],
                "definitions": [
                    {"kind": "predicate", "name": "D1", "params": [{"var": "x", "sort": "Elem"}], "body": ["app", "D2", [["var", "x"]]]},
                    {"kind": "predicate", "name": "D2", "params": [{"var": "x", "sort": "Elem"}], "body": ["app", "D1", [["var", "x"]]]},
                ],
                "claimed_premises": [],
                "steps": [
                    {"id": "p", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "D1", [["var", "x"]]], "source": "open_premise"},
                ],
                "target_step_id": "p",
            }
            r_cyc = sequent_engine.evaluate_sequent_ir(ir_cyc, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_cyc["error_code"], "CYCLIC_CONSERVATIVE_DEF")

            # 2) 保守函数缺少 exists_unique 唯一性步骤 -> MISSING_UNIQUENESS_PROOF
            ir_fn = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "R", "params": [{"var": "x", "sort": "Elem"}, {"var": "y", "sort": "Elem"}], "ret_sort": "Prop"}],
                "definitions": [
                    {
                        "kind": "function",
                        "name": "Pick",
                        "params": [{"var": "x", "sort": "Elem"}],
                        "ret_sort": "Elem",
                        "result_var": "y",
                        "spec_body": ["app", "R", [["var", "x"], ["var", "y"]]],
                        "uniqueness_step_id": "u_bad",
                    }
                ],
                "claimed_premises": [],
                "steps": [
                    {"id": "u_bad", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "R", [["var", "x"], ["var", "x"]]], "source": "open_premise"},
                    {
                        "id": "s_spec",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["app", "R", [["var", "x"], ["app", "Pick", [["var", "x"]]]]],
                        "source": "standard_sig",
                        "rule": "def_spec_intro",
                        "def_name": "Pick",
                        "def_args": [["var", "x"]],
                        "input_steps": ["u_bad"],
                    },
                ],
                "target_step_id": "s_spec",
            }
            r_fn = sequent_engine.evaluate_sequent_ir(ir_fn, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_fn["error_code"], "MISSING_UNIQUENESS_PROOF")

            # 3) forall_intro 特征变量非新鲜被拒；端口失配被拒
            ir_eig = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"}],
                "claimed_premises": [{"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]}],
                "steps": [
                    {"id": "p", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {
                        "id": "s_all",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [["app", "P", [["var", "x"]]]],
                        "output": ["forall", "x", "Elem", None, ["app", "P", [["var", "x"]]]],
                        "source": "standard_sig",
                        "rule": "forall_intro",
                        "input_steps": ["p"],
                    },
                ],
                "target_step_id": "s_all",
            }
            r_eig = sequent_engine.evaluate_sequent_ir(ir_eig, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertFalse(r_eig["ok"])
            self.assertEqual(r_eig["verdict"], "ILL_FORMED_GRAPH")

            ir_port = self._base_mp_ir()
            ir_port["steps"][2]["input_steps"] = ["p1"]  # type: ignore[index]
            r_port = sequent_engine.evaluate_sequent_ir(ir_port, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_port["error_code"], "PORT_ARITY_MISMATCH")

            # 4) concept_cids 未知 CID、纯逻辑根/纯数学越界与已废除 layer_scope 拦截
            lex_state = lexicon_engine.verify_lexicon(LEXICON_DIR)
            by_name_all = {n["name_zh"]: n["cid"] for n in lex_state["nodes"]}
            hyp_cont_cid = by_name_all["受限定连续介质约化子模型假设"]
            gr_cid = by_name_all["动态时空度规曲率响应假设"]
            gal_cid = by_name_all["正质量伽利略平行轴变换假设"]
            carrier_cid = by_name_all["正权离散求积载体假设"]
            superacc_cid = by_name_all["整数格点精确超累加顺序无关定理"]

            r_unk = sequent_engine.evaluate_sequent_ir({**self._base_mp_ir(), "concept_cids": ["h_000000000000"]}, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_unk["error_code"], "UNKNOWN_CONCEPT_CID")

            r_lroot = sequent_engine.evaluate_sequent_ir({**self._base_mp_ir(), "concept_cids": [carrier_cid]}, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_lroot["error_code"], "LOGIC_ROOT_CARRIER_LEAK")
            alg_cid = next(
                n["cid"] for n in lex_state["nodes"]
                if (n.get("facets") or [""])[0] == "algebra_operator"
            )
            r_lroot_alg = sequent_engine.evaluate_sequent_ir({**self._base_mp_ir(), "concept_cids": [alg_cid]}, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_lroot_alg["error_code"], "LOGIC_ROOT_CARRIER_LEAK")

            ir_free = {k: v for k, v in self._base_mp_ir().items() if k != "logic_root_only"}
            r_pm = sequent_engine.evaluate_sequent_ir({**ir_free, "pure_math_only": True, "concept_cids": [hyp_cont_cid]}, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_pm["error_code"], "PURE_MATH_HYPOTHESIS_LEAK")

            r_legacy = sequent_engine.evaluate_sequent_ir({**ir_free, "layer_scope": ["L0"]}, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_legacy["error_code"], "INVALID_SCHEMA")

            # 5) 同链互斥假设强制触发爆炸原理（CHAIN_HYPOTHESIS_CONTRADICTION）；相容假设经 allowed_hypotheses 放行
            r_boom = sequent_engine.evaluate_sequent_ir(
                {**ir_free, "concept_cids": [gr_cid, gal_cid]},
                proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_boom["error_code"], "CHAIN_HYPOTHESIS_CONTRADICTION")

            r_undec = sequent_engine.evaluate_sequent_ir(
                {**ir_free, "allowed_hypotheses": [gr_cid], "concept_cids": [hyp_cont_cid]},
                proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_undec["error_code"], "UNDECLARED_HYPOTHESIS_CONE")

            r_allowed = sequent_engine.evaluate_sequent_ir(
                {
                    **ir_free,
                    "allowed_hypotheses": list(lex_state["closure"][hyp_cont_cid]["inherited_hypotheses"]),
                    "concept_cids": [hyp_cont_cid, superacc_cid],
                },
                proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(r_allowed["ok"], r_allowed)

            # 6) 非字符串 source/rule（如 []）不得抛未捕获 TypeError，须返回 INVALID_STEP
            ir_bad_src = {**self._base_mp_ir(), "steps": [{"id": "t", "context": [], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": []}], "target_step_id": "t"}
            r_bad_src = sequent_engine.evaluate_sequent_ir(ir_bad_src, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_bad_src["verdict"], "ILL_FORMED_GRAPH")
            self.assertEqual(r_bad_src["error_code"], "INVALID_STEP")
            ir_bad_rule = {**self._base_mp_ir(), "steps": [{"id": "t", "context": [], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "standard_sig", "rule": []}], "target_step_id": "t"}
            r_bad_rule = sequent_engine.evaluate_sequent_ir(ir_bad_rule, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_bad_rule["verdict"], "ILL_FORMED_GRAPH")
            self.assertEqual(r_bad_rule["error_code"], "INVALID_STEP")

            # 7) 未编译 object_proof 的自由变元不可被 forall_intro 越权泛化为 ∀x P(x)
            ir_uncomp_gen = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"}],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "p_uncomp",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["app", "P", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": [],
                        "proof": {"kind": "builtin_lean_theorem", "theorem": "CaeAxioms.Core.forall_domain_antitone"},
                    },
                    {
                        "id": "t_gen",
                        "context": [],
                        "inputs": [],
                        "output": ["forall", "x", "Elem", None, ["app", "P", [["var", "x"]]]],
                        "source": "standard_sig",
                        "rule": "forall_intro",
                        "input_steps": ["p_uncomp"],
                    },
                ],
                "target_step_id": "t_gen",
            }
            r_ug = sequent_engine.evaluate_sequent_ir(ir_uncomp_gen, proj, run_lean=False, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_ug["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertTrue(
                any(g.get("step_id") == "t_gen" and g.get("kind") == "RULE_PORT_MISMATCH" for g in r_ug["unbridged_gaps"]),
                r_ug,
            )

    def test_finite_model_scopes_vacuous_verified_and_untrusted_script(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-seq-fm-") as tmp:
            proj = Path(tmp).resolve()
            # 1) REFUTED_DEPENDENCY（中间步骤被反例证伪）与 open_premise_guard 隔离
            ir_dep = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "B"}],
                "operators": [
                    {"name": "A", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"},
                    {"name": "M", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"},
                    {"name": "C", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [{"context": [{"var": "x", "sort": "B"}], "formula": ["app", "A", [["var", "x"]]]}],
                "steps": [
                    {"id": "p_a", "context": [{"var": "x", "sort": "B"}], "inputs": [], "output": ["app", "A", [["var", "x"]]], "source": "open_premise"},
                    {"id": "s_mid", "context": [{"var": "x", "sort": "B"}], "inputs": [["app", "A", [["var", "x"]]]], "output": ["app", "M", [["var", "x"]]], "source": "standard_sig", "rule": "id", "input_steps": ["p_a"]},
                    {"id": "s_tgt", "context": [{"var": "x", "sort": "B"}], "inputs": [["app", "M", [["var", "x"]]]], "output": ["app", "C", [["var", "x"]]], "source": "standard_sig", "rule": "id", "input_steps": ["s_mid"]},
                ],
                "target_step_id": "s_tgt",
                "refutation_probes": [
                    {
                        "target_step_id": "s_mid",
                        "finite_model": {
                            "domains": {"B": [0]},
                            "operators": {
                                "A": {"table": [{"args": [0], "value": True}]},
                                "M": {"table": [{"args": [0], "value": False}]},
                                "C": {"table": [{"args": [0], "value": True}]},
                            },
                        },
                        "assignment": {"x": 0},
                    }
                ],
            }
            r_dep = sequent_engine.evaluate_sequent_ir(ir_dep, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_dep["verdict"], "REFUTED_DEPENDENCY")
            self.assertIn("s_mid", r_dep["countermodel_scope"]["intermediate_steps"])
            self.assertFalse(r_dep["countermodel_scope"]["target_countermodel_found"])

            # 2) open_premise_guard：针对 open_premise 的反模型仅界定前提边界，绝不反驳合法条件推导 P(x) ⊢ P(x)
            ir_op = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "B"}],
                "operators": [{"name": "A", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"}],
                "claimed_premises": [{"context": [{"var": "x", "sort": "B"}], "formula": ["app", "A", [["var", "x"]]]}],
                "steps": [
                    {"id": "p_a", "context": [{"var": "x", "sort": "B"}], "inputs": [], "output": ["app", "A", [["var", "x"]]], "source": "open_premise"},
                    {"id": "s_id_ok", "context": [{"var": "x", "sort": "B"}], "inputs": [["app", "A", [["var", "x"]]]], "output": ["app", "A", [["var", "x"]]], "source": "standard_sig", "rule": "id", "input_steps": ["p_a"]},
                ],
                "target_step_id": "s_id_ok",
                "refutation_probes": [
                    {
                        "target_step_id": "p_a",
                        "finite_model": {
                            "domains": {"B": [0, 1]},
                            "operators": {
                                "A": {"table": [{"args": [0], "value": False}, {"args": [1], "value": True}]},
                            },
                        },
                        "assignment": {"x": 0},
                    }
                ],
            }
            r_op = sequent_engine.evaluate_sequent_ir(ir_op, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertTrue(r_op["ok"], r_op)
            self.assertEqual(r_op["verdict"], "GRAPH_TYPECHECKED_UNCOMPILED")
            self.assertIn("p_a", r_op["countermodel_scope"]["open_premise_steps"])
            self.assertEqual(r_op["affected_downstream_steps"], [])

            # 3) VACUOUS_FINITE_CLAIM vs VERIFIED_IN_FINITE_MODEL（严格标注 scope=declared_finite_model）
            ir_vac = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "B"}],
                "operators": [
                    {"name": "A", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [{"context": [{"var": "x", "sort": "B"}], "formula": ["app", "A", [["var", "x"]]]}],
                "steps": [
                    {"id": "p_a", "context": [{"var": "x", "sort": "B"}], "inputs": [], "output": ["app", "A", [["var", "x"]]], "source": "open_premise"},
                    {"id": "s_id", "context": [{"var": "x", "sort": "B"}], "inputs": [["app", "A", [["var", "x"]]]], "output": ["app", "A", [["var", "x"]]], "source": "standard_sig", "rule": "id", "input_steps": ["p_a"]},
                ],
                "target_step_id": "s_id",
                "finite_model": {
                    "domains": {"B": [0]},
                    "operators": {
                        "A": {"table": [{"args": [0], "value": False}]},
                    },
                },
            }
            r_vac = sequent_engine.evaluate_sequent_ir(ir_vac, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_vac["verdict"], "VACUOUS_FINITE_CLAIM")

            ir_fm_base = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "B"}],
                "operators": [
                    {"name": "A", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"},
                    {"name": "C", "params": [{"var": "x", "sort": "B"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [{"context": [{"var": "x", "sort": "B"}], "formula": ["app", "A", [["var", "x"]]]}],
                "steps": [
                    {"id": "p_a", "context": [{"var": "x", "sort": "B"}], "inputs": [], "output": ["app", "A", [["var", "x"]]], "source": "open_premise"},
                    {
                        "id": "s_ac",
                        "context": [{"var": "x", "sort": "B"}],
                        "inputs": [["app", "A", [["var", "x"]]]],
                        "output": ["app", "C", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": ["p_a"],
                        "proof": {"kind": "finite_model"},
                    },
                ],
                "target_step_id": "s_ac",
            }
            ir_ver = {
                **ir_fm_base,
                "finite_model": {
                    "domains": {"B": [0, 1]},
                    "operators": {
                        "A": {"table": [{"args": [0], "value": True}, {"args": [1], "value": False}]},
                        "C": {"table": [{"args": [0], "value": True}, {"args": [1], "value": True}]},
                    },
                },
            }
            r_ver = sequent_engine.evaluate_sequent_ir(ir_ver, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertTrue(r_ver["ok"], r_ver)
            self.assertEqual(r_ver["verdict"], "VERIFIED_IN_FINITE_MODEL")
            self.assertEqual(r_ver["finite_model_checks"]["s_ac"]["scope"], "declared_finite_model")

            # 4) 外部脚本探针不执行且记为 UNTRUSTED_SCRIPT_PROOF 断口
            ir_script = json.loads(json.dumps(ir_fm_base))
            ir_script["steps"][1]["proof"] = {"kind": "finite_exhaustive_probe", "script": "bad.py"}
            r_script = sequent_engine.evaluate_sequent_ir(ir_script, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertEqual(r_script["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertTrue(any(g["kind"] == "UNTRUSTED_SCRIPT_PROOF" for g in r_script["unbridged_gaps"]))

    def test_real_lean_builtin_and_file_proof_bindings_and_layer_scope(self) -> None:
        lean_exe = cae_axioms.find_lean_executable()
        self.assertIsNotNone(lean_exe, "测试环境必须安装固定版本 Lean 4.36.0 编译器")

        def _lean_runner(*, run_lean: bool = False, extra_targets: list[tuple[str, Path]] | None = None) -> dict[str, object]:
            return cae_axioms.run_lean_kernel_audit(
                LEAN_DIR, LEXICON_DIR, run_lean=run_lean, lean_cmd=lean_exe or "",
                extra_targets=extra_targets,
            )

        with tempfile.TemporaryDirectory(prefix="test-seq-lean-") as tmp:
            proj = Path(tmp).resolve()
            # 1) builtin_lean_theorem：真实 Lean 4.36.0 内核重放 forall_domain_antitone -> KERNEL_VERIFIED
            f_sub = ["forall", "x", "Alpha", None, ["imp", ["app", "A", [["var", "x"]]], ["app", "B", [["var", "x"]]]]]
            f_all_b = ["forall", "x", "Alpha", None, ["imp", ["app", "B", [["var", "x"]]], ["app", "P", [["var", "x"]]]]]
            f_all_a = ["forall", "x", "Alpha", None, ["imp", ["app", "A", [["var", "x"]]], ["app", "P", [["var", "x"]]]]]
            ir_builtin = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Alpha"}],
                "operators": [
                    {"name": "A", "params": [{"var": "x", "sort": "Alpha"}], "ret_sort": "Prop"},
                    {"name": "B", "params": [{"var": "x", "sort": "Alpha"}], "ret_sort": "Prop"},
                    {"name": "P", "params": [{"var": "x", "sort": "Alpha"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [], "formula": f_sub},
                    {"context": [], "formula": f_all_b},
                ],
                "steps": [
                    {"id": "p_sub", "context": [], "inputs": [], "output": f_sub, "source": "open_premise"},
                    {"id": "p_b", "context": [], "inputs": [], "output": f_all_b, "source": "open_premise"},
                    {
                        "id": "t_anti",
                        "context": [],
                        "inputs": [f_sub, f_all_b],
                        "output": f_all_a,
                        "source": "object_proof",
                        "input_steps": ["p_sub", "p_b"],
                        "proof": {"kind": "builtin_lean_theorem", "theorem": "CaeAxioms.Core.forall_domain_antitone"},
                    },
                ],
                "target_step_id": "t_anti",
            }
            r_bi = sequent_engine.evaluate_sequent_ir(
                ir_builtin, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(r_bi["ok"], r_bi)
            self.assertEqual(r_bi["verdict"], "KERNEL_VERIFIED")
            self.assertTrue(r_bi["lean_signature_verified"])
            self.assertEqual(r_bi["lean_object_bindings"]["t_anti"]["builtin_theorem_facet"], "logic_identifiability")

            # 2) lean_file：带 exists_unique 的宇宙多态显式圆括号定理 -> KERNEL_VERIFIED
            proof_ok = proj / "UserProofOk.lean"
            proof_ok.write_text(
                "\n".join([
                    "set_option autoImplicit false",
                    "theorem user_unique_id.{u} (Elem : Type u) (x : Elem) :",
                    "    ∃ (y : Elem), y = x ∧ ∀ (y' : Elem), y' = x → y' = y := by",
                    "  refine ⟨x, rfl, ?_⟩",
                    "  intro y' hy'",
                    "  exact hy'",
                    "",
                ]),
                encoding="utf-8",
            )
            ir_eu = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "s_eu",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["exists_unique", "y", "Elem", None, ["eq", ["var", "y"], ["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": [],
                        "proof": {"kind": "lean_file", "file": "UserProofOk.lean", "theorem": "user_unique_id"},
                    }
                ],
                "target_step_id": "s_eu",
            }
            r_eu = sequent_engine.evaluate_sequent_ir(
                ir_eu, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(r_eu["ok"], r_eu)
            self.assertEqual(r_eu["verdict"], "KERNEL_VERIFIED")
            self.assertTrue(r_eu["lean_signature_verified"])

            # 3) lean_file 在 logic_root_only 下通过 open CaeAxioms.Core 偷引物理输运定理 -> 内核常量校验拦截 LOGIC_ROOT_CARRIER_LEAK
            proof_sneak = proj / "SneakLayer.lean"
            proof_sneak.write_text(
                "\n".join([
                    "import CoreSignatures",
                    "set_option autoImplicit false",
                    "open CaeAxioms.Core",
                    "theorem sneak_l0.{u} (Elem : Type u) (x : Elem) :",
                    "    ∃ (y : Elem), y = x ∧ ∀ (y' : Elem), y' = x → y' = y := by",
                    "  have _h := semidefiniteTransportHyp_nonempty",
                    "  refine ⟨x, rfl, ?_⟩",
                    "  intro y' hy'",
                    "  exact hy'",
                    "",
                ]),
                encoding="utf-8",
            )
            ir_sneak = json.loads(json.dumps(ir_eu))
            ir_sneak["steps"][0]["proof"] = {"kind": "lean_file", "file": "SneakLayer.lean", "theorem": "sneak_l0"}
            r_sneak = sequent_engine.evaluate_sequent_ir(
                ir_sneak, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_sneak["error_code"], "LOGIC_ROOT_CARRIER_LEAK")

            # 4) lean_file 类型失配 -> UNVERIFIED_OBJECT_PROOF；伪冒内置模块名 -> BUILTIN_MODULE_SUBSTITUTION_BLOCKED
            proof_bad_type = proj / "WrongType.lean"
            proof_bad_type.write_text("set_option autoImplicit false\ntheorem wrong_thm (P : Prop) (h : P) : P := h\n", encoding="utf-8")
            ir_wt = json.loads(json.dumps(ir_eu))
            ir_wt["steps"][0]["proof"] = {"kind": "lean_file", "file": "WrongType.lean", "theorem": "wrong_thm"}
            r_wt = sequent_engine.evaluate_sequent_ir(
                ir_wt, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_wt["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertTrue(any(g["kind"] == "UNVERIFIED_OBJECT_PROOF" for g in r_wt["unbridged_gaps"]))

            fake_core = proj / "CoreSignatures.lean"
            fake_core.write_text("set_option autoImplicit false\ntheorem t (P : Prop) (h : P) : P := h\n", encoding="utf-8")
            ir_sub = json.loads(json.dumps(ir_eu))
            ir_sub["steps"][0]["proof"] = {"kind": "lean_file", "file": "CoreSignatures.lean", "theorem": "t"}
            r_sub = sequent_engine.evaluate_sequent_ir(
                ir_sub, proj, run_lean=False, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertEqual(r_sub["error_code"], "BUILTIN_MODULE_SUBSTITUTION_BLOCKED")

    def test_cli_check_ir_output_md_and_export_packet_guards(self) -> None:
        cli_path = str(REPO_ROOT / "runtime" / "axioms" / "cae_axioms.py")
        with tempfile.TemporaryDirectory(prefix="test-seq-cli-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            (proj / "paper.md").write_text("若 P(x) 且 P(x) -> Q(x)，则 Q(x)。\n", encoding="utf-8")
            ir_data = {**self._base_mp_ir(), "source_files": ["paper.md"]}
            ir_file = root / "claim.ir.json"
            ir_file.write_text(json.dumps(ir_data, ensure_ascii=False, indent=2), encoding="utf-8")

            # 1) check-ir --output-md 禁止覆盖输入 IR
            p_ov = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "check-ir", "--ir", str(ir_file), "--project-root", str(proj), "--output-md", str(ir_file)],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_ov.returncode, 1, p_ov.stdout + p_ov.stderr)
            self.assertEqual(json.loads(p_ov.stdout)["error_code"], "OUTPUT_OVERLAPS_INPUT")

            # 2) check-ir --output-md 正常生成报告
            out_md = root / "report.md"
            p_ok = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "check-ir", "--ir", str(ir_file), "--project-root", str(proj), "--output-md", str(out_md)],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)
            self.assertTrue(out_md.is_file())
            self.assertIn("GRAPH_TYPECHECKED_UNCOMPILED", out_md.read_text(encoding="utf-8"))

            # 3) export-packet 拒绝落入项目目录内与非空目标目录
            p_in_proj = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "export-packet", "--ir", str(ir_file), "--project-root", str(proj), "--output-dir", str(proj / "pkt")],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_in_proj.returncode, 1, p_in_proj.stdout + p_in_proj.stderr)
            self.assertEqual(json.loads(p_in_proj.stdout)["error_code"], "PACKET_OVERLAPS_PROJECT")

            non_empty = root / "non_empty"
            non_empty.mkdir()
            (non_empty / "junk.txt").write_text("x", encoding="utf-8")
            p_ne = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "export-packet", "--ir", str(ir_file), "--project-root", str(proj), "--output-dir", str(non_empty)],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_ne.returncode, 1, p_ne.stdout + p_ne.stderr)
            self.assertEqual(json.loads(p_ne.stdout)["error_code"], "NON_EMPTY_PACKET_DIR")

            # 4) 合法净室导出：剥离内核结论并校验 manifest SHA-256
            pkt_dir = root / "clean_pkt"
            p_pkt = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", cli_path, "export-packet", "--ir", str(ir_file), "--project-root", str(proj), "--output-dir", str(pkt_dir)],
                cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(p_pkt.returncode, 0, p_pkt.stdout + p_pkt.stderr)
            pkt_res = json.loads(p_pkt.stdout)
            self.assertTrue(pkt_res["ok"], pkt_res)
            manifest = json.loads((pkt_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema"], "sequent_faithfulness_packet_v1")
            self.assertEqual(len(manifest["source_blobs"]), 1)
            self.assertNotIn("verdict", (pkt_dir / "ir_public_view.json").read_text(encoding="utf-8"))

    def test_v631_finite_domain_precondition_lean_adapter_and_multistep_dag_kernel_verified(self) -> None:
        lean_exe = cae_axioms.find_lean_executable()
        self.assertIsNotNone(lean_exe, "测试环境必须安装固定版本 Lean 4.36.0 编译器")

        def _lean_runner(*, run_lean: bool = False, extra_targets: list[tuple[str, Path]] | None = None) -> dict[str, object]:
            return cae_axioms.run_lean_kernel_audit(
                LEAN_DIR, LEXICON_DIR, run_lean=run_lean, lean_cmd=lean_exe or "",
                extra_targets=extra_targets,
            )

        with tempfile.TemporaryDirectory(prefix="test-seq-v631-") as tmp:
            proj = Path(tmp).resolve()

            # 1. 有限模型定义域前置未满足时严禁静默吞没：端到端 IR 报告 finite_domain_violation，零赤字汇总输出 FINITE_DOMAIN_PRECONDITION_VIOLATED
            ir_fd_viol = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [
                    {"name": "D", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                    {
                        "name": "F",
                        "params": [{"var": "x", "sort": "Elem"}],
                        "ret_sort": "Prop",
                        "domain_conditions": [["app", "D", [["var", "x"]]]],
                    },
                ],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "s_d",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["app", "D", [["var", "x"]]],
                        "source": "object_proof",
                        "proof": {"kind": "builtin_lean_theorem", "theorem": "CaeAxioms.Core.forall_domain_antitone"},
                    },
                    {
                        "id": "s_imp",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [],
                        "output": ["imp", ["app", "D", [["var", "x"]]], ["app", "F", [["var", "x"]]]],
                        "source": "object_proof",
                        "proof": {"kind": "finite_model"},
                    },
                    {
                        "id": "s1",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [
                            ["app", "D", [["var", "x"]]],
                            ["imp", ["app", "D", [["var", "x"]]], ["app", "F", [["var", "x"]]]],
                        ],
                        "output": ["app", "F", [["var", "x"]]],
                        "source": "standard_sig",
                        "rule": "modus_ponens",
                        "input_steps": ["s_d", "s_imp"],
                    },
                ],
                "target_step_id": "s1",
                "finite_model": {
                    "domains": {"Elem": ["a"]},
                    "operators": {
                        "D": {"table": [{"args": ["a"], "value": False}]},
                        "F": {"table": [{"args": ["a"], "value": True}]},
                    },
                },
            }
            res_fd = sequent_engine.evaluate_sequent_ir(ir_fd_viol, proj, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR)
            self.assertFalse(res_fd["ok"], res_fd)
            self.assertEqual((res_fd.get("finite_domain_violation") or {}).get("code"), "UNSATISFIED_FINITE_DOMAIN_CONDITION", res_fd)

            zero_deficit_rec = {
                "ctx": {"x": "Elem"},
                "sorts": ["Elem"],
                "operators": {
                    "D": {"param_vars": ["x"], "arg_sorts": ["Elem"], "ret_sort": "Prop", "expanded_domain_conditions": []},
                    "F": {
                        "param_vars": ["x"],
                        "arg_sorts": ["Elem"],
                        "ret_sort": "Prop",
                        "expanded_domain_conditions": [["app", "D", [["var", "x"]]]],
                    },
                },
                "in_exps": [],
                "in_dbs": [],
                "out_exp": ["app", "F", [["var", "x"]]],
                "used_funcs": set(),
                "deps": set(),
                "finite_model": ir_fd_viol["finite_model"],
            }
            sum_fd = sequent_engine._summarize_result("s1", {"s1": zero_deficit_rec}, ["s1"], {}, [], {}, [], [], False, "sha256_stub")
            self.assertFalse(sum_fd["ok"], sum_fd)
            self.assertEqual(sum_fd["verdict"], "FINITE_DOMAIN_PRECONDITION_VIOLATED", sum_fd)
            self.assertEqual((sum_fd.get("finite_domain_violation") or {}).get("code"), "UNSATISFIED_FINITE_DOMAIN_CONDITION", sum_fd)

            # 2. 多步 standard_sig DAG (s1: P -> Q via MP; s2: Q -> R via MP) 组合编译至 Lean 4.36.0 达成 KERNEL_VERIFIED
            ir_multi_std = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [
                    {"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                    {"name": "Q", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                    {"name": "R", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]},
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]]},
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["imp", ["app", "Q", [["var", "x"]]], ["app", "R", [["var", "x"]]]]},
                ],
                "steps": [
                    {"id": "p1", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {"id": "p2", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]], "source": "open_premise"},
                    {"id": "p3", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["imp", ["app", "Q", [["var", "x"]]], ["app", "R", [["var", "x"]]]], "source": "open_premise"},
                    {
                        "id": "s1",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [
                            ["app", "P", [["var", "x"]]],
                            ["imp", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]]],
                        ],
                        "output": ["app", "Q", [["var", "x"]]],
                        "source": "standard_sig",
                        "rule": "modus_ponens",
                        "input_steps": ["p1", "p2"],
                    },
                    {
                        "id": "s2",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [
                            ["app", "Q", [["var", "x"]]],
                            ["imp", ["app", "Q", [["var", "x"]]], ["app", "R", [["var", "x"]]]],
                        ],
                        "output": ["app", "R", [["var", "x"]]],
                        "source": "standard_sig",
                        "rule": "modus_ponens",
                        "input_steps": ["s1", "p3"],
                    },
                ],
                "target_step_id": "s2",
            }
            res_multi = sequent_engine.evaluate_sequent_ir(
                ir_multi_std, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(res_multi["ok"], res_multi)
            self.assertEqual(res_multi["verdict"], "KERNEL_VERIFIED", res_multi)

            # 3. 结构体构造 lean_adapter (CarrierErratumSpec -> carrier_erratum_not_refutes_target) + 后续 standard_sig 混合多步 DAG 达成 KERNEL_VERIFIED
            f_true = ["exists", "m", "M", None, ["and", ["app", "E", [["var", "m"]]], ["app", "T", [["var", "m"]]]]]
            f_false = ["exists", "m", "M", None, ["and", ["app", "E", [["var", "m"]]], ["not", ["app", "T", [["var", "m"]]]]]]
            f_not_pos = ["not", ["forall", "m", "M", None, ["imp", ["app", "E", [["var", "m"]]], ["app", "T", [["var", "m"]]]]]]
            f_not_neg = ["not", ["forall", "m", "M", None, ["imp", ["app", "E", [["var", "m"]]], ["not", ["app", "T", [["var", "m"]]]]]]]
            f_undet = ["and", f_not_pos, f_not_neg]
            ir_mixed = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "M"}],
                "operators": [
                    {"name": "E", "params": [{"var": "m", "sort": "M"}], "ret_sort": "Prop"},
                    {"name": "T", "params": [{"var": "m", "sort": "M"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [], "formula": f_true},
                    {"context": [], "formula": f_false},
                ],
                "steps": [
                    {"id": "p_true", "context": [], "inputs": [], "output": f_true, "source": "open_premise"},
                    {"id": "p_false", "context": [], "inputs": [], "output": f_false, "source": "open_premise"},
                    {
                        "id": "s_core",
                        "context": [],
                        "inputs": [f_true, f_false],
                        "output": f_undet,
                        "source": "object_proof",
                        "proof": {
                            "kind": "builtin_lean_theorem",
                            "theorem": "CaeAxioms.Core.carrier_erratum_not_refutes_target",
                            "lean_adapter": "fun h0 h1 => {theorem} {sort:M} { hasErratum := {op:E}, targetHolds := {op:T}, erratum_and_true := h0, erratum_and_false := h1 }",
                        },
                        "input_steps": ["p_true", "p_false"],
                    },
                    {
                        "id": "s_elim",
                        "context": [],
                        "inputs": [f_undet],
                        "output": f_not_pos,
                        "source": "standard_sig",
                        "rule": "and_elim_left",
                        "input_steps": ["s_core"],
                    },
                ],
                "target_step_id": "s_elim",
            }
            res_mixed = sequent_engine.evaluate_sequent_ir(
                ir_mixed, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(res_mixed["ok"], res_mixed)
            self.assertEqual(res_mixed["verdict"], "KERNEL_VERIFIED", res_mixed)

            # 4. 3 元 and_intro 与见证变元仅在目标语境/witness_term 出现的 exists_intro 均须编译达成 KERNEL_VERIFIED
            ir_and3 = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [
                    {"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                    {"name": "Q", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                    {"name": "R", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]},
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "Q", [["var", "x"]]]},
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "R", [["var", "x"]]]},
                ],
                "steps": [
                    {"id": "p1", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {"id": "p2", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "Q", [["var", "x"]]], "source": "open_premise"},
                    {"id": "p3", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "R", [["var", "x"]]], "source": "open_premise"},
                    {
                        "id": "s_and3",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [
                            ["app", "P", [["var", "x"]]],
                            ["app", "Q", [["var", "x"]]],
                            ["app", "R", [["var", "x"]]],
                        ],
                        "output": ["and", ["app", "P", [["var", "x"]]], ["app", "Q", [["var", "x"]]], ["app", "R", [["var", "x"]]]],
                        "source": "standard_sig",
                        "rule": "and_intro",
                        "input_steps": ["p1", "p2", "p3"],
                    },
                ],
                "target_step_id": "s_and3",
            }
            res_and3 = sequent_engine.evaluate_sequent_ir(
                ir_and3, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(res_and3["ok"], res_and3)
            self.assertEqual(res_and3["verdict"], "KERNEL_VERIFIED", res_and3)

            ir_ex_wit = {
                "schema": "typed_sequent_dag_ir_v1",
                "logic_root_only": True,
                "sorts": [{"name": "Elem"}],
                "operators": [{"name": "P", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop"}],
                "claimed_premises": [
                    {"context": [{"var": "x", "sort": "Elem"}], "formula": ["app", "P", [["var", "x"]]]},
                ],
                "steps": [
                    {"id": "p_x", "context": [{"var": "x", "sort": "Elem"}], "inputs": [], "output": ["app", "P", [["var", "x"]]], "source": "open_premise"},
                    {
                        "id": "s_ex",
                        "context": [{"var": "x", "sort": "Elem"}],
                        "inputs": [["app", "P", [["var", "x"]]]],
                        "output": ["exists", "u", "Elem", None, ["app", "P", [["var", "u"]]]],
                        "source": "standard_sig",
                        "rule": "exists_intro",
                        "witness_term": ["var", "x"],
                        "input_steps": ["p_x"],
                    },
                ],
                "target_step_id": "s_ex",
            }
            res_ex_wit = sequent_engine.evaluate_sequent_ir(
                ir_ex_wit, proj, run_lean=True, lean_runner=_lean_runner, lean_dir=LEAN_DIR, lexicon_dir=LEXICON_DIR,
            )
            self.assertTrue(res_ex_wit["ok"], res_ex_wit)
            self.assertEqual(res_ex_wit["verdict"], "KERNEL_VERIFIED", res_ex_wit)


if __name__ == "__main__":
    unittest.main()
